import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from memory import memory_manager as mm


class MemoryAtomicStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "long_term.json"
        self.patch = patch.object(mm, "MEMORY_PATH", self.path)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def _fact(self, value):
        return {
            "identity": {"name": {"value": value}},
            "preferences": {}, "projects": {}, "relationships": {},
            "wishes": {}, "notes": {}, "sessions": [],
        }

    def test_each_save_keeps_the_previous_valid_memory_as_backup(self):
        first = self._fact("First")
        second = self._fact("Second")
        mm.save_memory(first)
        mm.save_memory(second)

        backup = self.path.with_suffix(".json.bak")
        self.assertTrue(backup.exists())
        self.assertEqual(json.loads(backup.read_text(encoding="utf-8"))["identity"]["name"]["value"], "First")
        self.assertEqual(mm.load_memory()["identity"]["name"]["value"], "Second")

    def test_corrupt_primary_is_restored_from_last_good_backup(self):
        mm.save_memory(self._fact("First"))
        mm.save_memory(self._fact("Second"))
        self.path.write_text("{ truncated json", encoding="utf-8")

        recovered = mm.load_memory()

        self.assertEqual(recovered["identity"]["name"]["value"], "First")
        self.assertEqual(
            json.loads(self.path.read_text(encoding="utf-8"))["identity"]["name"]["value"],
            "First",
        )

    def test_failed_atomic_replace_keeps_the_previous_primary_intact(self):
        mm.save_memory(self._fact("Stable"))
        with patch.object(mm.os, "replace", side_effect=OSError("simulated disk error")):
            with self.assertRaises(OSError):
                mm.save_memory(self._fact("Uncommitted"))

        self.assertEqual(
            json.loads(self.path.read_text(encoding="utf-8"))["identity"]["name"]["value"],
            "Stable",
        )
        self.assertFalse(list(self.path.parent.glob("*.tmp")))

    def test_missing_primary_is_restored_from_backup(self):
        mm.save_memory(self._fact("First"))
        mm.save_memory(self._fact("Second"))
        self.path.unlink()

        recovered = mm.load_memory()

        self.assertEqual(recovered["identity"]["name"]["value"], "First")
        self.assertTrue(self.path.exists())



    def test_wrong_typed_sections_are_quarantined_repaired_and_backed_up(self):
        original = {
            "identity": "not-an-object",
            "preferences": {"tone": {"value": "calm"}},
            "projects": ["legacy project fragment"],
            "relationships": {},
            "wishes": {},
            "notes": {},
            "sessions": {"summary": "legacy session fragment"},
            "monitors": ["invalid monitor shape"],
            "extension_data": {"preserve": True},
        }
        self.path.write_text(json.dumps(original, ensure_ascii=False), encoding="utf-8")

        memory = mm.load_memory()

        self.assertEqual(memory["identity"], {})
        self.assertEqual(memory["projects"], {})
        self.assertEqual(memory["sessions"], [])
        self.assertEqual(memory["monitors"], {})
        self.assertEqual(memory["preferences"]["tone"]["value"], "calm")
        self.assertEqual(memory["extension_data"], {"preserve": True})
        prompt = mm.format_memory_for_prompt(memory)
        self.assertIn("calm", prompt)

        quarantine_path = self.path.with_suffix(".quarantine.json")
        self.assertTrue(quarantine_path.exists())
        quarantine = json.loads(quarantine_path.read_text(encoding="utf-8"))
        recovered = {item["section"]: item["value"] for item in quarantine["items"]}
        self.assertEqual(recovered["identity"], "not-an-object")
        self.assertEqual(recovered["projects"], ["legacy project fragment"])
        self.assertEqual(recovered["sessions"], {"summary": "legacy session fragment"})
        self.assertEqual(recovered["monitors"], ["invalid monitor shape"])

        backup = self.path.with_suffix(".json.bak")
        self.assertEqual(json.loads(backup.read_text(encoding="utf-8")), original)
        primary = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(primary["identity"], {})
        self.assertEqual(primary["extension_data"], {"preserve": True})

    def test_quarantine_failure_never_replaces_malformed_primary(self):
        original = {
            "identity": "keep this exact value",
            "preferences": {}, "projects": {}, "relationships": {},
            "wishes": {}, "notes": {}, "sessions": [],
        }
        original_bytes = json.dumps(original).encode("utf-8")
        self.path.write_bytes(original_bytes)

        with patch.object(mm, "_atomic_write_bytes", side_effect=OSError("disk unavailable")):
            memory = mm.load_memory()
            self.assertEqual(memory["identity"], {})
            self.assertIn("_quarantine_pending", memory)
            self.assertEqual(self.path.read_bytes(), original_bytes)

            with self.assertRaises(OSError):
                mm.save_memory(memory)

        self.assertEqual(self.path.read_bytes(), original_bytes)
        self.assertFalse(self.path.with_suffix(".quarantine.json").exists())

    def test_corrupt_primary_bytes_are_preserved_before_a_future_save(self):
        corrupt = b'{"identity": "unterminated'
        self.path.write_bytes(corrupt)

        mm.save_memory(self._fact("Recovered"))

        preserved = list(self.path.parent.glob("long_term.corrupt-*.json"))
        self.assertEqual(len(preserved), 1)
        self.assertEqual(preserved[0].read_bytes(), corrupt)
        self.assertEqual(
            json.loads(self.path.read_text(encoding="utf-8"))["identity"]["name"]["value"],
            "Recovered",
        )

    def test_non_object_primary_is_preserved_before_a_future_save(self):
        original = json.dumps(["legacy root payload", {"do_not_drop": True}]).encode("utf-8")
        self.path.write_bytes(original)

        mm.save_memory(self._fact("Recovered root"))

        preserved = list(self.path.parent.glob("long_term.corrupt-*.json"))
        self.assertEqual(len(preserved), 1)
        self.assertEqual(preserved[0].read_bytes(), original)
        self.assertEqual(
            json.loads(self.path.read_text(encoding="utf-8"))["identity"]["name"]["value"],
            "Recovered root",
        )

    def test_quarantine_is_deduplicated_when_the_same_malformed_store_reappears(self):
        original = {
            "identity": "same broken section",
            "preferences": {}, "projects": {}, "relationships": {},
            "wishes": {}, "notes": {}, "sessions": [],
        }
        original_bytes = json.dumps(original).encode("utf-8")
        self.path.write_bytes(original_bytes)
        mm.load_memory()
        quarantine_path = self.path.with_suffix(".quarantine.json")
        first = json.loads(quarantine_path.read_text(encoding="utf-8"))
        self.path.write_bytes(original_bytes)

        mm.load_memory()

        second = json.loads(quarantine_path.read_text(encoding="utf-8"))
        self.assertEqual(len(first["items"]), 1)
        self.assertEqual(len(second["items"]), 1)
        self.assertEqual(second["items"][0]["value"], "same broken section")





    def test_direct_save_quarantines_wrong_typed_existing_primary_before_replace(self):
        original = {
            "identity": ["legacy identity data"],
            "preferences": {}, "projects": {}, "relationships": {},
            "wishes": {}, "notes": {}, "sessions": [],
        }
        self.path.write_text(json.dumps(original), encoding="utf-8")

        mm.save_memory(self._fact("New valid memory"))

        quarantine = json.loads(
            self.path.with_suffix(".quarantine.json").read_text(encoding="utf-8")
        )
        self.assertEqual(quarantine["items"][0]["section"], "identity")
        self.assertEqual(quarantine["items"][0]["value"], ["legacy identity data"])
        backup = json.loads(
            self.path.with_suffix(".json.bak").read_text(encoding="utf-8")
        )
        self.assertEqual(backup, original)
        primary = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(primary["identity"]["name"]["value"], "New valid memory")

    def test_backup_failure_prevents_replacing_the_only_valid_primary(self):
        mm.save_memory(self._fact("Stable primary"))
        original = self.path.read_bytes()
        backup = self.path.with_suffix(".json.bak")
        real_atomic_write = mm._atomic_write_bytes

        def fail_backup(path, payload):
            if Path(path) == backup:
                raise OSError("backup volume unavailable")
            return real_atomic_write(path, payload)

        with patch.object(mm, "_atomic_write_bytes", side_effect=fail_backup):
            with self.assertRaises(OSError):
                mm.save_memory(self._fact("Must not replace stable primary"))

        self.assertEqual(self.path.read_bytes(), original)



    def test_damaged_quarantine_sidecar_is_preserved_and_new_sidecar_is_created(self):
        original = {
            "identity": "preserve malformed fact",
            "preferences": {}, "projects": {}, "relationships": {},
            "wishes": {}, "notes": {}, "sessions": [],
        }
        self.path.write_text(json.dumps(original), encoding="utf-8")
        quarantine_path = self.path.with_suffix(".quarantine.json")
        damaged_quarantine = b'{"items": ['
        quarantine_path.write_bytes(damaged_quarantine)

        memory = mm.load_memory()

        self.assertEqual(memory["identity"], {})
        self.assertEqual(quarantine_path.read_bytes(), damaged_quarantine)
        alternatives = list(self.path.parent.glob("long_term.quarantine-*.json"))
        self.assertEqual(len(alternatives), 1)
        recovered = json.loads(alternatives[0].read_text(encoding="utf-8"))
        self.assertEqual(recovered["items"][0]["value"], "preserve malformed fact")
        self.assertTrue(self.path.exists())

    def test_briefing_updates_also_rotate_atomic_backup(self):
        mm.save_memory(self._fact("Before briefing"))
        mm.save_session_summary("A session summary.")
        result = mm.get_last_session_for_briefing()
        backup = self.path.with_suffix(".json.bak")

        self.assertTrue(backup.exists())
        previous_session = json.loads(backup.read_text(encoding="utf-8"))["sessions"][0]
        self.assertEqual(previous_session["summary"], "A session summary.")
        self.assertNotIn("briefed_at", previous_session)
        self.assertEqual(result["summary"], "A session summary.")
        self.assertTrue(result.get("briefed_at"))
        self.assertTrue(mm.load_memory()["sessions"][0].get("briefed_at"))


if __name__ == "__main__":
    unittest.main()
