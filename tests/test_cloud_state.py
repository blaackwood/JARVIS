import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import cloud_state


class CloudStateTests(unittest.TestCase):
    def test_collect_excludes_credentials_and_machine_bound_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = {
                "assistant_name": "JARVIS",
                "hud_style": "core",
                "input_device": "Built-in Microphone",
                "output_device": "Mac Speakers",
                "plugin_config": {"cloud_agent": {
                    "worker_url": "https://jarvis.example.workers.dev",
                    "worker_token": "DO_NOT_SYNC", "memory_device_id": "DEVICE_LOCAL"
                }},
                "providers": {"creds": {"openai@main": {
                    "api_key": "DO_NOT_SYNC_EITHER", "model": "gpt"
                }}}
            }
            (root / "config").mkdir()
            (root / "config" / "api_keys.json").write_text(json.dumps(config), encoding="utf-8")
            (root / "memory").mkdir()
            (root / "memory" / "routines.json").write_text(json.dumps({
                "version": 1, "seeded": True, "quiet_hours": "23:00-07:00",
                "routines": [
                    {"id": "r1", "name": "Morning", "kind": "say", "text": "Good morning"},
                    {"id": "r2", "name": "Reminder", "source": "reminder",
                     "options": {"jarvis_reminder": {"scheduler_id": "OS_ONLY"}}}
                ]
            }), encoding="utf-8")
            agents = root / "agents"
            agents.mkdir()
            (agents / "study_coach.md").write_text(
                "Use the saved rubric. API key: NEVER_SYNC_THIS", encoding="utf-8"
            )
            (root / "config" / "jarvis.ico").write_bytes(b"custom-icon")
            tasks = root / "memory" / "tasks"
            tasks.mkdir()
            (tasks / "t1.json").write_text(json.dumps({
                "id": "t1", "status": "paused", "result": "Authorization: Bearer abcdefghijklmnopqrstuvwxyz",
                "api_key": "HIDDEN"
            }), encoding="utf-8")
            with patch.object(cloud_state, "app_data_dir", return_value=root):
                snapshot = cloud_state.collect_app_state()
            self.assertEqual(snapshot["settings"]["assistant_name"], "JARVIS")
            self.assertNotIn("input_device", snapshot["settings"])
            self.assertIn("plugin_config", snapshot["settings"])
            self.assertEqual(
                snapshot["settings"]["plugin_config"]["cloud_agent"]["worker_url"],
                "https://jarvis.example.workers.dev"
            )
            self.assertNotIn("worker_token", json.dumps(snapshot))
            self.assertNotIn("memory_device_id", json.dumps(snapshot))
            self.assertNotIn("api_key", json.dumps(snapshot))
            self.assertEqual(list(snapshot["routines"]["items"]), ["routine:r1"])
            self.assertNotIn("OS_ONLY", json.dumps(snapshot))
            self.assertIn("agents/study_coach.md", snapshot["files"])
            self.assertIn("config/jarvis.ico", snapshot["files"])
            agent_text = gzip.decompress(
                __import__("base64").b64decode(snapshot["files"]["agents/study_coach.md"]["data"])
            ).decode()
            self.assertNotIn("NEVER_SYNC_THIS", agent_text)
            task_payload = snapshot["tasks"]["t1.json"]
            unpacked = gzip.decompress(__import__("base64").b64decode(task_payload["data"])).decode()
            self.assertNotIn("abcdefghijklmnopqrstuvwxyz", unpacked)
            self.assertNotIn("HIDDEN", unpacked)

    def test_apply_preserves_local_credentials_and_imports_routines_and_tasks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_path = root / "config" / "api_keys.json"
            config_path.parent.mkdir()
            config_path.write_text(json.dumps({
                "assistant_name": "Local name",
                "plugin_config": {"cloud_agent": {"worker_token": "LOCAL_SECRET"}},
                "input_device": "Local microphone"
            }), encoding="utf-8")
            memory = root / "memory"
            (memory / "tasks").mkdir(parents=True)
            (memory / "routines.json").write_text(json.dumps({
                "version": 1, "quiet_hours": "", "seeded": True,
                "routines": [{"id": "rem1", "source": "reminder",
                              "options": {"jarvis_reminder": {"scheduler_id": "LOCAL_OS"}}}]
            }), encoding="utf-8")
            task_raw = json.dumps({"id": "t1", "status": "paused"}).encode()
            import base64
            encoded = {"encoding": "gzip+base64",
                       "data": base64.b64encode(gzip.compress(task_raw)).decode()}
            state = {
                "version": 1,
                "settings": {"assistant_name": "Cloud name", "hud_style": "core"},
                "routines": {"meta": {"quiet_hours": "22:00-06:00"}, "items": {
                    "routine:r2": {"id": "r2", "name": "Evening", "kind": "say", "text": "Good night"}
                }},
                "tasks": {"t1.json": encoded},
                "history": [{"timestamp": "2026-12-23T12:00:00Z", "session_id": "s1",
                             "speaker": "user", "text": "hello"}],
                "files": {
                    "agents/study_coach.md": cloud_state._compressed_file(
                        b"Shared study coach instructions"
                    ),
                    "config/jarvis.ico": cloud_state._compressed_file(b"shared-custom-icon"),
                }
            }
            local_routines_hash = cloud_state._canonical_hash(
                json.loads((memory / "routines.json").read_text(encoding="utf-8"))
            )
            base_state = {
                "settings": {"assistant_name": "Local name"},
                "routines": {"source_hash": local_routines_hash},
                "tasks": {},
                "files": {},
            }
            with patch.object(cloud_state, "app_data_dir", return_value=root):
                changed = cloud_state.apply_app_state(state, base_state=base_state)
            saved = json.loads(config_path.read_text(encoding="utf-8"))
            routines = json.loads((memory / "routines.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["assistant_name"], "Cloud name")
            self.assertEqual(saved["plugin_config"]["cloud_agent"]["worker_token"], "LOCAL_SECRET")
            self.assertEqual(saved["input_device"], "Local microphone")
            self.assertEqual({r["id"] for r in routines["routines"]}, {"rem1", "r2"})
            self.assertEqual((memory / "tasks" / "t1.json").read_bytes(), task_raw)
            self.assertEqual((root / "agents" / "study_coach.md").read_text(), "Shared study coach instructions")
            self.assertEqual((root / "config" / "jarvis.ico").read_bytes(), b"shared-custom-icon")
            self.assertEqual(changed["tasks"], 1)
            self.assertEqual(changed["files"], 2)
            history = (memory / "conversations" / "history.jsonl").read_text(encoding="utf-8")
            self.assertIn("hello", history)


    def test_agent_file_deletions_propagate_without_erasing_inflight_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            agents = root / "agents"
            agents.mkdir()
            target = agents / "general.md"
            target.write_text("original prompt", encoding="utf-8")
            with patch.object(cloud_state, "app_data_dir", return_value=root):
                baseline = cloud_state.collect_app_state()
                remote = json.loads(json.dumps(baseline))
                remote["files"].pop("agents/general.md")
                target.write_text("local edit in flight", encoding="utf-8")
                cloud_state.apply_app_state(remote, base_state=baseline)
                self.assertTrue(target.exists())
                target.write_text("original prompt", encoding="utf-8")
                cloud_state.apply_app_state(remote, base_state=baseline)
                self.assertFalse(target.exists())


    def test_study_database_sync_uses_consistent_snapshot_and_keeps_inflight_local_writes(self):
        import sqlite3

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            memory = root / "memory"
            memory.mkdir()
            db_path = memory / "study_engine.sqlite3"

            def seed(path, rows):
                with sqlite3.connect(path) as conn:
                    conn.execute("CREATE TABLE progress (id INTEGER PRIMARY KEY, topic TEXT)")
                    conn.executemany("INSERT INTO progress(topic) VALUES (?)", [(x,) for x in rows])
                    conn.commit()

            seed(db_path, ["base"])
            with patch.object(cloud_state, "app_data_dir", return_value=root):
                baseline = cloud_state.collect_app_state()
                remote_db = root / "remote.sqlite3"
                seed(remote_db, ["base", "remote"])
                remote_raw = cloud_state._sqlite_snapshot(remote_db)
                remote_state = json.loads(json.dumps(baseline))
                remote_state["files"]["memory/study_engine.sqlite3"] = cloud_state._compressed_file(remote_raw)

                with sqlite3.connect(db_path) as conn:
                    conn.execute("INSERT INTO progress(topic) VALUES ('local-inflight')")
                    conn.commit()
                cloud_state.apply_app_state(remote_state, base_state=baseline)
                with sqlite3.connect(db_path) as conn:
                    rows = [x[0] for x in conn.execute("SELECT topic FROM progress ORDER BY id")]
                self.assertEqual(rows, ["base", "local-inflight"])

                cloud_state._restore_sqlite_snapshot(
                    db_path, cloud_state._decode_file(baseline["files"]["memory/study_engine.sqlite3"])
                )
                cloud_state.apply_app_state(remote_state, base_state=baseline)
                with sqlite3.connect(db_path) as conn:
                    rows = [x[0] for x in conn.execute("SELECT topic FROM progress ORDER BY id")]
                self.assertEqual(rows, ["base", "remote"])

if __name__ == "__main__":
    unittest.main()
