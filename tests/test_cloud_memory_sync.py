import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.cloud import CloudState, Runtime
from memory import memory_manager as mm
from memory import project_memory as pm


class CloudMemoryReplicaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="jarvis-memory-replica-")
        root = Path(self.temp.name)
        self._memory_patch = patch.object(mm, "MEMORY_PATH", root / "memory" / "long_term.json")
        self._projects_patch = patch.object(pm, "PROJECTS_DIR", root / "memory" / "projects")
        self._memory_patch.start()
        self._projects_patch.start()
        self.addCleanup(self._projects_patch.stop)
        self.addCleanup(self._memory_patch.stop)
        self.addCleanup(self.temp.cleanup)
        mm.save_memory(mm._empty_memory())
        self.runtime = Runtime.__new__(Runtime)
        self.runtime.state = CloudState(root / "cloud_state")

    def _memory(self):
        return mm.load_memory()

    def test_empty_second_device_cannot_erase_first_devices_memory(self):
        mac = self._memory()
        mac["identity"]["name"] = {"value": "Gabriel", "updated": "2026-12-23",
                                   "provenance": {"source": "user_confirmed"}}
        seeded = self.runtime.sync_memory_replica("mac-device-00000001", mac, [])
        self.assertEqual(seeded["memory"]["identity"]["name"]["value"], "Gabriel")
        windows = self.runtime.sync_memory_replica("win-device-00000002", self._memory(), [])
        self.assertEqual(windows["memory"]["identity"]["name"]["value"], "Gabriel")
        self.assertEqual(self._memory()["identity"]["name"]["value"], "Gabriel")

    def test_new_fact_propagates_between_devices_without_replaying_stale_snapshot(self):
        mac = self._memory()
        mac["identity"]["name"] = {"value": "Gabriel", "updated": "2026-12-23",
                                   "provenance": {"source": "user_confirmed"}}
        self.runtime.sync_memory_replica("mac-device-00000001", mac, [])
        windows_first = self.runtime.sync_memory_replica("win-device-00000002", self._memory(), [])
        windows_baseline = windows_first["memory"]
        mac["preferences"]["study_style"] = {
            "value": "theory plus many questions", "updated": "2026-12-23",
            "provenance": {"source": "user_confirmed"},
        }
        self.runtime.sync_memory_replica("mac-device-00000001", mac, [])
        windows_next = self.runtime.sync_memory_replica("win-device-00000002", windows_baseline, [])
        self.assertEqual(windows_next["memory"]["preferences"]["study_style"]["value"],
                         "theory plus many questions")

    def test_concurrent_edits_create_reviewable_conflict_instead_of_overwrite(self):
        mac = self._memory()
        mac["identity"]["city"] = {"value": "Piedade", "updated": "2026-12-23",
                                   "provenance": {"source": "user_confirmed"}}
        self.runtime.sync_memory_replica("mac-device-00000001", mac, [])
        windows_first = self.runtime.sync_memory_replica("win-device-00000002", self._memory(), [])
        windows_baseline = windows_first["memory"]
        mac["identity"]["city"] = {"value": "Sorocaba", "updated": "2026-12-23",
                                   "provenance": {"source": "conversation_corrected"}}
        self.runtime.sync_memory_replica("mac-device-00000001", mac, [])
        windows_baseline["identity"]["city"] = {
            "value": "Campinas", "updated": "2026-12-23",
            "provenance": {"source": "conversation_corrected"},
        }
        result = self.runtime.sync_memory_replica("win-device-00000002", windows_baseline, [])
        self.assertEqual(result["memory"]["identity"]["city"]["value"], "Sorocaba")
        pending = [c for c in result["memory"]["conflicts"] if c.get("status") == "pending"]
        self.assertTrue(any(c.get("proposed_value") == "Campinas" for c in pending))

    def test_project_notes_are_merged_and_returned_to_other_device(self):
        mac_projects = [{
            "name": "Rank Estudos", "status": "Active",
            "decisions": ["Keep the study room free"], "blockers": [],
            "next_steps": ["Finish the question bank"], "notes": [],
        }]
        self.runtime.sync_memory_replica("mac-device-00000001", self._memory(), mac_projects)
        windows_first = self.runtime.sync_memory_replica("win-device-00000002", self._memory(), [])
        windows_projects = windows_first["projects"]
        self.assertEqual(windows_projects[0]["name"], "Rank Estudos")
        mac_projects[0]["next_steps"].append("Add cross-device sync")
        self.runtime.sync_memory_replica("mac-device-00000001", self._memory(), mac_projects)
        windows_next = self.runtime.sync_memory_replica(
            "win-device-00000002", windows_first["memory"], windows_projects
        )
        row = next(p for p in windows_next["projects"] if p["name"] == "Rank Estudos")
        self.assertIn("Add cross-device sync", row["next_steps"])


    def test_conflict_resolution_propagates_to_the_other_device(self):
        mac = self._memory()
        mac["identity"]["city"] = {"value": "Piedade", "updated": "2026-12-23",
                                   "provenance": {"source": "user_confirmed"}}
        self.runtime.sync_memory_replica("mac-device-00000001", mac, [])
        windows_first = self.runtime.sync_memory_replica("win-device-00000002", self._memory(), [])

        mac["identity"]["city"] = {"value": "Sorocaba", "updated": "2026-12-23",
                                   "provenance": {"source": "conversation_corrected"}}
        self.runtime.sync_memory_replica("mac-device-00000001", mac, [])
        windows_local = windows_first["memory"]
        windows_local["identity"]["city"] = {
            "value": "Campinas", "updated": "2026-12-23",
            "provenance": {"source": "conversation_corrected"},
        }
        windows_conflict = self.runtime.sync_memory_replica(
            "win-device-00000002", windows_local, []
        )
        pending = next(c for c in windows_conflict["memory"]["conflicts"] if c.get("status") == "pending")

        mac_catches_up = self.runtime.sync_memory_replica(
            "mac-device-00000001", mac, []
        )
        local_resolution = mac_catches_up["memory"]
        conflict = next(c for c in local_resolution["conflicts"] if c.get("id") == pending["id"])
        conflict["status"] = "accepted_new"
        self.runtime.sync_memory_replica("mac-device-00000001", local_resolution, [])

        windows_catches_up = self.runtime.sync_memory_replica(
            "win-device-00000002", windows_conflict["memory"], []
        )
        resolved = next(c for c in windows_catches_up["memory"]["conflicts"]
                        if c.get("id") == pending["id"])
        self.assertEqual(resolved["status"], "accepted_new")


class DesktopMemorySyncTests(unittest.TestCase):
    def test_desktop_sync_uses_private_pair_and_persists_server_snapshot(self):
        from unittest.mock import Mock
        from plugins import cloud_agent
        from memory import config_manager as cm
        local_memory = {"identity": {"name": {"value": "Mac user"}}}
        remote_memory = {"identity": {"name": {"value": "Mac user"}},
                         "preferences": {"theme": {"value": "dark"}}}
        remote_project = {"name": "Rank Estudos", "status": "Active",
                          "decisions": ["Keep it free"], "blockers": [],
                          "next_steps": ["Finish tests"], "notes": []}
        client = Mock()
        client.request.side_effect = [
            {"server": "jarvis-cloud", "memory_sync_version": 1},
            {"ok": True, "memory": remote_memory, "projects": [remote_project]},
        ]
        with (
            patch.object(cloud_agent, "_pair_code", return_value="private-pair"),
            patch.object(cloud_agent, "_client", return_value=client),
            patch.object(cm, "get_plugin_config", return_value={}),
            patch.object(cm, "save_plugin_config") as save_config,
            patch.object(mm, "load_memory", return_value=local_memory),
            patch.object(mm, "save_memory") as save_memory,
            patch.object(pm, "list_projects", return_value=[]),
            patch.object(pm, "update_project") as save_project,
        ):
            ok, detail = cloud_agent.sync_memory_snapshot()

        self.assertTrue(ok, detail)
        self.assertEqual(client.request.call_args_list[0].args[:2], ("POST", "hello"))
        call = client.request.call_args_list[1]
        self.assertEqual(call.args[:2], ("POST", "memory_sync"))
        self.assertRegex(call.args[2]["device_id"], r"^[a-f0-9]{32}$")
        self.assertEqual(call.args[2]["memory"], local_memory)
        save_config.assert_called_once()
        self.assertEqual(save_config.call_args.args[1]["memory_device_id"], call.args[2]["device_id"])
        save_memory.assert_called_once_with(remote_memory)
        save_project.assert_called_once()
        self.assertIn("project memory synchronized", detail)


if __name__ == "__main__":
    unittest.main()
