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


if __name__ == "__main__":
    unittest.main()
