import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from memory import memory_manager as mm


class MemoryHealthReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "long_term.json"
        self.patch = patch.object(mm, "MEMORY_PATH", self.path)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def _fact(self, value="Private user fact"):
        return {
            "identity": {"name": {"value": value, "updated": "2026-12-17"}},
            "preferences": {}, "projects": {}, "relationships": {},
            "wishes": {}, "notes": {}, "sessions": [], "conflicts": [],
        }

    def test_report_counts_storage_and_backup_without_exposing_fact_values(self):
        mm.save_memory(self._fact())
        mm.save_memory(self._fact("Another private fact"))

        report = mm.get_memory_health_report()
        serialized = json.dumps(report, ensure_ascii=False)

        self.assertTrue(report["primary_valid"])
        self.assertTrue(report["backup_exists"])
        self.assertTrue(report["backup_valid"])
        self.assertEqual(report["fact_count"], 1)
        self.assertEqual(report["category_counts"]["identity"], 1)
        self.assertEqual(report["session_count"], 0)
        self.assertNotIn("Private user fact", serialized)
        self.assertNotIn("Another private fact", serialized)

    def test_report_detects_malformed_sections_without_repairing_or_exposing_content(self):
        broken = self._fact()
        broken["identity"] = "legacy malformed private payload"
        self.path.write_text(json.dumps(broken), encoding="utf-8")
        original = self.path.read_bytes()

        report = mm.get_memory_health_report()
        serialized = json.dumps(report, ensure_ascii=False)

        self.assertTrue(report["primary_valid"])
        self.assertFalse(report["primary_schema_valid"])
        self.assertEqual(report["primary_malformed_sections"], 1)
        self.assertEqual(report["quarantine_files"], 0)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertNotIn("legacy malformed private payload", serialized)

        mm.load_memory()
        repaired_report = mm.get_memory_health_report()
        self.assertTrue(repaired_report["primary_schema_valid"])
        self.assertEqual(repaired_report["quarantine_records"], 1)

    def test_report_warns_about_damaged_quarantine_sidecar(self):
        mm.save_memory(self._fact())
        quarantine = self.path.with_suffix(".quarantine.json")
        quarantine.write_text('{"items": [', encoding="utf-8")

        report = mm.get_memory_health_report()

        self.assertEqual(report["damaged_quarantine_files"], 1)
        self.assertEqual(report["status"], "warning")
        self.assertTrue(any("quarantine" in item.lower() for item in report["warnings"]))

    def test_health_report_does_not_rewrite_a_valid_store(self):
        mm.save_memory(self._fact())
        before = self.path.read_bytes()

        mm.get_memory_health_report()

        self.assertEqual(self.path.read_bytes(), before)

    def test_new_empty_store_is_not_classified_as_corruption(self):
        report = mm.get_memory_health_report()

        self.assertFalse(report["primary_exists"])
        self.assertEqual(report["status"], "review_recommended")
        self.assertFalse(self.path.exists())
        self.assertFalse(any("not a valid JSON object" in note for note in report["warnings"]))

    def test_corrupt_primary_and_recovery_are_reported_without_side_effects(self):
        mm.save_memory(self._fact("First snapshot"))
        mm.save_memory(self._fact("Second snapshot"))
        corrupt = b'{"identity": [broken'
        self.path.write_bytes(corrupt)

        before_recovery = mm.get_memory_health_report()

        self.assertFalse(before_recovery["primary_valid"])
        self.assertTrue(before_recovery["backup_valid"])
        self.assertEqual(before_recovery["corrupt_recovery_files"], 0)
        self.assertEqual(self.path.read_bytes(), corrupt)

        mm.load_memory()
        after_recovery = mm.get_memory_health_report()
        self.assertTrue(after_recovery["primary_valid"])
        self.assertTrue(after_recovery["backup_valid"])
        self.assertEqual(after_recovery["corrupt_recovery_files"], 1)
        self.assertTrue(any("preserved for recovery" in note for note in after_recovery["warnings"]))

    def test_report_includes_pending_conflict_count(self):
        mm.save_memory_item("identity", "city", "Piedade", source="user_confirmed")
        mm.save_memory_item("identity", "city", "Campinas", source="conversation_extracted")

        report = mm.get_memory_health_report()

        self.assertEqual(report["pending_conflicts"], 1)
        self.assertIn("Conflicting proposals are waiting for an explicit decision.", report["warnings"])


if __name__ == "__main__":
    unittest.main()
