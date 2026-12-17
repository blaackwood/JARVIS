import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from memory import memory_manager as mm


NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)


class MemoryTemporalValidityTests(unittest.TestCase):
    def _path(self, folder):
        return Path(folder) / "long_term.json"

    def _entry(self, source="conversation_extracted", days_ago=10, verified=False):
        provenance = {
            "source": source,
            "confidence": mm._SOURCE_PROFILES[source]["confidence"],
            "captured_at": (NOW - timedelta(days=days_ago)).isoformat(),
        }
        if verified:
            provenance["verified_at"] = (NOW - timedelta(days=days_ago)).isoformat()
        return {
            "value": "A durable memory value",
            "updated": (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%d"),
            "provenance": provenance,
        }

    def test_project_facts_are_reviewed_sooner_than_preferences(self):
        project = mm.memory_freshness(
            self._entry(days_ago=100), "projects", "jarvis", now=NOW
        )
        preference = mm.memory_freshness(
            self._entry(days_ago=100), "preferences", "study_style", now=NOW
        )

        self.assertEqual(project["status"], "review_due")
        self.assertTrue(project["is_due"])
        self.assertEqual(preference["status"], "recent")
        self.assertFalse(preference["is_due"])

    def test_very_old_project_fact_is_marked_overdue(self):
        freshness = mm.memory_freshness(
            self._entry(days_ago=181), "projects", "jarvis", now=NOW
        )
        self.assertEqual(freshness["status"], "overdue")
        self.assertIn("verify", freshness["freshness_label"].lower())

    def test_imported_fact_needs_verification_even_when_imported_today(self):
        freshness = mm.memory_freshness(
            self._entry(source="user_imported", days_ago=0),
            "notes",
            "imported_background",
            now=NOW,
        )
        self.assertEqual(freshness["status"], "review_due")
        self.assertEqual(freshness["freshness_label"], "Imported · verify content")

    def test_invalid_verification_timestamp_falls_back_but_import_still_needs_review(self):
        entry = self._entry(source="user_imported", days_ago=0, verified=False)
        entry["provenance"]["verified_at"] = "not-a-timestamp"
        freshness = mm.memory_freshness(
            entry, "notes", "imported_fact", now=NOW
        )

        self.assertEqual(freshness["reference_kind"], "captured")
        self.assertEqual(freshness["status"], "review_due")
        self.assertTrue(freshness["is_due"])

    def test_malformed_verification_date_is_not_described_as_user_confirmed(self):
        entry = self._entry(source="user_imported", days_ago=0, verified=False)
        entry["provenance"]["verified_at"] = "not-a-timestamp"
        entry["provenance"]["verification_source"] = "user_confirmed"
        hint = mm._provenance_hint(entry)

        self.assertIn("may be dated", hint)
        self.assertNotIn("later user-confirmed", hint)

    def test_provenance_upgrade_keeps_original_capture_date(self):
        original_capture = "2025-01-05T10:30:00+00:00"
        with tempfile.TemporaryDirectory() as folder:
            path = self._path(folder)
            original = {
                "identity": {"city": {
                    "value": "Piedade",
                    "updated": "2025-01-05",
                    "provenance": {
                        "source": "assistant_inferred",
                        "confidence": 0.50,
                        "captured_at": original_capture,
                    },
                }},
                "preferences": {}, "projects": {}, "relationships": {},
                "wishes": {}, "notes": {}, "sessions": [],
            }
            path.write_text(json.dumps(original), encoding="utf-8")
            with patch.object(mm, "MEMORY_PATH", path):
                result = mm.save_memory_item(
                    "identity", "city", "Piedade", source="user_confirmed"
                )
                entry = mm.load_memory()["identity"]["city"]

        self.assertEqual(result["status"], "saved")
        self.assertEqual(entry["provenance"]["captured_at"], original_capture)
        self.assertTrue(entry["provenance"]["verified_at"])

    def test_explicit_verification_refreshes_age_without_changing_value_or_origin(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self._path(folder)
            original = {
                "identity": {}, "preferences": {}, "projects": {},
                "relationships": {}, "wishes": {},
                "notes": {"old_fact": self._entry(source="user_imported", days_ago=500)},
                "sessions": [],
            }
            path.write_text(json.dumps(original), encoding="utf-8")
            with patch.object(mm, "MEMORY_PATH", path):
                before = mm.load_memory()["notes"]["old_fact"]
                result = mm.confirm_memory_item(
                    "notes", "old_fact", expected_value="A durable memory value"
                )
                after = mm.load_memory()["notes"]["old_fact"]
                freshness = mm.memory_freshness(
                    after, "notes", "old_fact", now=datetime.now().astimezone()
                )

        self.assertEqual(result["status"], "verified")
        self.assertEqual(after["value"], before["value"])
        self.assertEqual(
            after["provenance"]["source"], "user_imported"
        )
        self.assertEqual(
            after["provenance"]["verification_source"], "user_confirmed"
        )
        self.assertTrue(after["provenance"]["verified_at"])
        self.assertEqual(freshness["status"], "verified_recent")

    def test_later_confirmation_preserves_origin_and_is_reported(self):
        entry = self._entry(source="user_imported", days_ago=500, verified=True)
        entry["provenance"]["verification_source"] = "user_confirmed"
        hint = mm._provenance_hint(entry)

        self.assertIn("user-imported", hint)
        self.assertIn("later user-confirmed", hint)
        self.assertNotIn("may be dated", hint)

    def test_verification_refuses_a_stale_ui_value_after_concurrent_change(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                mm.update_memory({
                    "projects": {"jarvis": {"value": "Old project status"}},
                })
                mm.update_memory({
                    "projects": {"jarvis": {"value": "New project status"}},
                }, _source="conversation_corrected")
                result = mm.confirm_memory_item(
                    "projects", "jarvis", expected_value="Old project status"
                )
                current = mm.load_memory()["projects"]["jarvis"]["value"]

        self.assertEqual(result["status"], "conflict")
        self.assertEqual(current, "New project status")

    def test_undated_legacy_fact_is_marked_for_review(self):
        freshness = mm.memory_freshness(
            {"value": "Old fact"}, "identity", "city", now=NOW
        )
        self.assertEqual(freshness["status"], "undated")
        self.assertTrue(freshness["is_due"])

    def test_prompt_warns_when_project_context_is_outdated(self):
        memory = {
            "identity": {}, "preferences": {},
            "projects": {"jarvis": self._entry(days_ago=181)},
            "relationships": {}, "wishes": {}, "notes": {}, "sessions": [],
        }
        with patch.object(mm, "MEMORY_PATH", Path("unused")):
            prompt = mm.format_memory_for_prompt(memory)

        self.assertIn("freshness: overdue", prompt)
        self.assertIn("last checked/recorded", prompt)

    def test_ui_rows_expose_freshness_and_verification_fields(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self._path(folder)
            original = {
                "identity": {}, "preferences": {},
                "projects": {"jarvis": self._entry(days_ago=181)},
                "relationships": {}, "wishes": {}, "notes": {}, "sessions": [],
            }
            path.write_text(json.dumps(original), encoding="utf-8")
            with patch.object(mm, "MEMORY_PATH", path):
                rows = mm.all_entries_for_ui()

        project = next(row for row in rows if row["key"] == "jarvis")
        self.assertEqual(project["freshness_status"], "overdue")
        self.assertEqual(project["freshness_label"], "Overdue · verify")
        self.assertTrue(project["is_due"])
        self.assertEqual(project["reference_kind"], "captured")

    def test_session_summaries_are_always_historical_not_review_due(self):
        freshness = mm.memory_freshness(
            {"summary": "A previous session"}, "sessions", "session_1", now=NOW
        )
        self.assertEqual(freshness["status"], "historical")
        self.assertFalse(freshness["is_due"])


if __name__ == "__main__":
    unittest.main()
