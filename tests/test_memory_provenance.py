import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from memory import memory_manager as mm


class MemoryProvenanceTests(unittest.TestCase):
    def _path(self, folder):
        return Path(folder) / "long_term.json"

    def test_default_update_records_assistant_inference_and_capture_time(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                mm.update_memory({"preferences": {"study_style": {"value": "practical"}}})
                entry = mm.load_memory()["preferences"]["study_style"]

        self.assertEqual(entry["provenance"]["source"], "assistant_inferred")
        self.assertEqual(entry["provenance"]["confidence"], 0.50)
        self.assertTrue(entry["provenance"]["captured_at"])
        self.assertNotIn("verified_at", entry["provenance"])

    def test_legacy_entry_is_unknown_without_rewriting_the_old_record(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self._path(folder)
            original = {
                "identity": {"city": {"value": "Piedade", "updated": "2026-01-01"}},
                "preferences": {}, "projects": {}, "relationships": {},
                "wishes": {}, "notes": {}, "sessions": [],
            }
            path.write_text(json.dumps(original), encoding="utf-8")
            with patch.object(mm, "MEMORY_PATH", path):
                entry = mm.load_memory()["identity"]["city"]
                provenance = mm._entry_provenance(entry)
                stored = json.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(provenance["source"], "legacy_unknown")
        self.assertIsNone(provenance["confidence"])
        self.assertNotIn("provenance", stored["identity"]["city"])

    def test_low_trust_update_cannot_replace_user_confirmed_fact(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                mm.save_memory_item("identity", "city", "Piedade", source="user_confirmed")
                mm.update_memory({"identity": {"city": {"value": "Campinas"}}})
                memory = mm.load_memory()

        self.assertEqual(memory["identity"]["city"]["value"], "Piedade")
        self.assertEqual(
            memory["identity"]["city"]["provenance"]["source"], "user_confirmed"
        )

    def test_lower_trust_save_is_blocked_even_with_overwrite_flag(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                mm.save_memory_item("identity", "city", "Piedade", source="user_confirmed")
                result = mm.save_memory_item(
                    "identity", "city", "Campinas",
                    confirm_overwrite=True, source="conversation_extracted",
                )
                value = mm.load_memory()["identity"]["city"]["value"]

        self.assertEqual(result["status"], "conflict")
        self.assertTrue(result["protected"])
        self.assertEqual(value, "Piedade")

    def test_same_fact_from_user_confirmation_upgrades_legacy_provenance(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                mm.update_memory({"identity": {"city": {"value": "Piedade"}}})
                result = mm.save_memory_item(
                    "identity", "city", "Piedade", source="user_confirmed"
                )
                entry = mm.load_memory()["identity"]["city"]

        self.assertEqual(result["status"], "saved")
        self.assertTrue(result["provenance_upgraded"])
        self.assertEqual(entry["provenance"]["source"], "user_confirmed")
        self.assertTrue(entry["provenance"]["verified_at"])

    def test_explicit_conversation_correction_can_replace_prior_confirmation(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                mm.save_memory_item("identity", "city", "Piedade", source="user_confirmed")
                result = mm.save_memory_item(
                    "identity", "city", "Campinas",
                    confirm_overwrite=True, source="conversation_corrected",
                )
                entry = mm.load_memory()["identity"]["city"]

        self.assertEqual(result["status"], "saved")
        self.assertEqual(entry["value"], "Campinas")
        self.assertEqual(entry["provenance"]["source"], "conversation_corrected")
        self.assertTrue(entry["provenance"]["verified_at"])

    def test_imported_note_is_marked_as_user_imported(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                result = mm.import_memory_text("Background", "I am learning Python.")
                entry = mm.load_memory()["notes"]["imported_background_01"]

        self.assertEqual(result["status"], "saved")
        self.assertEqual(entry["provenance"]["source"], "user_imported")
        self.assertEqual(entry["provenance"]["confidence"], 0.70)

    def test_prompt_and_recall_include_provenance_hints(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                mm.save_memory_item(
                    "preferences", "study_style", "Prefers practical examples",
                    source="conversation_extracted",
                )
                memory = mm.load_memory()
                prompt = mm.format_memory_for_prompt(memory)
                recalled = mm.search_memory("practical examples")

        self.assertIn("source: from-user-conversation", prompt)
        self.assertIn("source: from-user-conversation", recalled)

    def test_memory_panel_exposes_source_confidence_and_verification(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                mm.save_memory_item(
                    "identity", "city", "Piedade", source="user_confirmed"
                )
                rows = mm.all_entries_for_ui()

        city = next(row for row in rows if row["key"] == "city")
        self.assertEqual(city["source"], "user_confirmed")
        self.assertEqual(city["confidence"], 0.98)
        self.assertEqual(city["confidence_label"], "high")
        self.assertTrue(city["verified_at"])

    def test_stored_confidence_cannot_override_the_source_profile(self):
        entry = {
            "value": "tentative",
            "provenance": {
                "source": "assistant_inferred",
                "confidence": 1.0,
                "captured_at": "2026-12-17T00:00:00-03:00",
            },
        }
        provenance = mm._entry_provenance(entry)
        self.assertEqual(provenance["confidence"], 0.50)

    def test_unknown_provenance_value_falls_back_to_legacy_unknown(self):
        provenance = mm._entry_provenance({
            "value": "old value",
            "provenance": {"source": "model_claimed_confirmed", "confidence": 1.0},
        })
        self.assertEqual(provenance["source"], "legacy_unknown")
        self.assertIsNone(provenance["confidence"])


if __name__ == "__main__":
    unittest.main()
