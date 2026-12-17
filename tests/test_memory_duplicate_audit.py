import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from memory import memory_manager as mm


class MemoryDuplicateAuditTests(unittest.TestCase):
    def _path(self, folder):
        return Path(folder) / "long_term.json"

    def test_exact_duplicate_is_reported_across_categories(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self._path(folder)
            with patch.object(mm, "MEMORY_PATH", path):
                mm.update_memory({
                    "preferences": {"favorite_food": {"value": "Pizza"}},
                    "notes": {"food_note": {"value": "pizza"}},
                })
                report = mm.find_memory_duplicate_candidates()

        self.assertEqual(report["total_candidates"], 1)
        candidate = report["candidates"][0]
        self.assertEqual(candidate["kind"], "exact")
        self.assertEqual(candidate["similarity"], 1.0)
        self.assertEqual(
            {candidate["left"]["key"], candidate["right"]["key"]},
            {"favorite_food", "food_note"},
        )

    def test_near_duplicate_is_reported_only_for_long_values(self):
        first = "Prefers studying mathematics every morning before breakfast"
        second = "Prefers studying matematics every morning before breakfast"
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                mm.update_memory({
                    "preferences": {"study_routine": {"value": first}},
                    "notes": {"routine_note": {"value": second}},
                })
                report = mm.find_memory_duplicate_candidates()

        self.assertEqual(report["total_candidates"], 1)
        self.assertEqual(report["candidates"][0]["kind"], "near")
        self.assertGreaterEqual(report["candidates"][0]["similarity"], 0.96)

    def test_short_different_values_are_not_near_duplicate_candidates(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                mm.update_memory({
                    "preferences": {"short_a": {"value": "yes"}},
                    "notes": {"short_b": {"value": "yet"}},
                })
                report = mm.find_memory_duplicate_candidates()

        self.assertEqual(report["total_candidates"], 0)

    def test_audit_is_non_destructive(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self._path(folder)
            with patch.object(mm, "MEMORY_PATH", path):
                mm.update_memory({
                    "preferences": {"favorite_food": {"value": "Pizza"}},
                    "notes": {"food_note": {"value": "pizza"}},
                })
                before = path.read_bytes()
                mm.find_memory_duplicate_candidates()
                after = path.read_bytes()

        self.assertEqual(before, after)
        stored = json.loads(after.decode("utf-8"))
        self.assertEqual(stored["preferences"]["favorite_food"]["value"], "Pizza")
        self.assertEqual(stored["notes"]["food_note"]["value"], "pizza")

    def test_scan_limit_reports_when_older_entries_were_omitted(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                mm.update_memory({
                    "identity": {"city": {"value": "Piedade"}},
                    "preferences": {"tone": {"value": "concise"}},
                    "projects": {"assistant": {"value": "Building a desktop assistant"}},
                })
                report = mm.find_memory_duplicate_candidates(scan_limit=2)

        self.assertEqual(report["total_entries"], 3)
        self.assertEqual(report["scanned_entries"], 2)
        self.assertTrue(report["truncated"])

    def test_session_summaries_are_not_compared_with_durable_facts(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                mm.update_memory({
                    "notes": {"summary_fact": {"value": "The project uses a local memory store"}},
                })
                memory = mm.load_memory()
                memory["sessions"] = [{
                    "date": "2026-12-17",
                    "summary": "The project uses a local memory store",
                }]
                mm.save_memory(memory)
                report = mm.find_memory_duplicate_candidates()

        self.assertEqual(report["total_candidates"], 0)


if __name__ == "__main__":
    unittest.main()
