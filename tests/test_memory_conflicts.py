import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from actions.memory_conflicts import TOOL as MEMORY_CONFLICT_TOOL
from memory import memory_manager as mm


class MemoryConflictTests(unittest.TestCase):
    def _path(self, folder):
        return Path(folder) / "long_term.json"

    def _create_conflict(self, folder):
        with patch.object(mm, "MEMORY_PATH", self._path(folder)):
            mm.save_memory_item("identity", "city", "Piedade", source="user_confirmed")
            result = mm.save_memory_item(
                "identity", "city", "Campinas", source="conversation_extracted"
            )
        return result

    def test_rejected_conflicting_write_is_persisted_without_replacing_fact(self):
        with tempfile.TemporaryDirectory() as folder:
            result = self._create_conflict(folder)
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                current = mm.load_memory()["identity"]["city"]["value"]
                review = mm.list_memory_conflicts()

        self.assertEqual(result["status"], "conflict")
        self.assertTrue(result["conflict_id"].startswith("conf-"))
        self.assertEqual(current, "Piedade")
        self.assertEqual(review["pending"], 1)
        self.assertEqual(review["conflicts"][0]["proposed_value"], "Campinas")

    def test_repeated_conflict_is_deduplicated(self):
        with tempfile.TemporaryDirectory() as folder:
            first = self._create_conflict(folder)
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                second = mm.save_memory_item(
                    "identity", "city", "Campinas", source="conversation_extracted"
                )
                review = mm.list_memory_conflicts()

        self.assertEqual(first["conflict_id"], second["conflict_id"])
        self.assertEqual(review["pending"], 1)

    def test_accept_new_requires_a_stored_pending_conflict_and_marks_correction(self):
        with tempfile.TemporaryDirectory() as folder:
            result = self._create_conflict(folder)
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                resolved = mm.resolve_memory_conflict(result["conflict_id"], "accept_new")
                entry = mm.load_memory()["identity"]["city"]
                pending = mm.list_memory_conflicts()

        self.assertEqual(resolved["status"], "accepted_new")
        self.assertEqual(entry["value"], "Campinas")
        self.assertEqual(entry["provenance"]["source"], "conversation_corrected")
        self.assertEqual(pending["pending"], 0)

    def test_keep_existing_closes_proposal_without_modifying_fact(self):
        with tempfile.TemporaryDirectory() as folder:
            result = self._create_conflict(folder)
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                resolved = mm.resolve_memory_conflict(result["conflict_id"], "keep_existing")
                entry = mm.load_memory()["identity"]["city"]

        self.assertEqual(resolved["status"], "kept_existing")
        self.assertEqual(entry["value"], "Piedade")
        self.assertEqual(entry["provenance"]["source"], "user_confirmed")

    def test_stale_conflict_cannot_overwrite_a_newer_fact(self):
        with tempfile.TemporaryDirectory() as folder:
            result = self._create_conflict(folder)
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                mm.update_memory(
                    {"identity": {"city": {"value": "Sorocaba"}}},
                    _source="conversation_corrected",
                )
                resolved = mm.resolve_memory_conflict(result["conflict_id"], "accept_new")
                entry = mm.load_memory()["identity"]["city"]

        self.assertEqual(resolved["status"], "stale")
        self.assertEqual(entry["value"], "Sorocaba")

    def test_confirmed_overwrite_closes_matching_pending_proposal(self):
        with tempfile.TemporaryDirectory() as folder:
            result = self._create_conflict(folder)
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                mm.save_memory_item(
                    "identity", "city", "Campinas", confirm_overwrite=True,
                    source="conversation_corrected",
                )
                review = mm.list_memory_conflicts()
                history = mm.list_memory_conflicts(include_resolved=True)

        self.assertEqual(result["status"], "conflict")
        self.assertEqual(review["pending"], 0)
        self.assertEqual(history["conflicts"][0]["status"], "accepted_new")

    def test_identity_scan_flags_different_values_for_same_attribute_across_categories(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                mm.update_memory({
                    "identity": {"city": {"value": "Piedade"}},
                    "notes": {"city": {"value": "Campinas"}},
                })
                before = self._path(folder).read_bytes()
                report = mm.find_memory_conflict_candidates()
                after = self._path(folder).read_bytes()

        self.assertEqual(report["total_candidates"], 1)
        self.assertEqual(report["candidates"][0]["kind"], "identity_attribute_disagreement")
        self.assertEqual(before, after)

    def test_prompt_marks_pending_conflicts_as_unresolved(self):
        with tempfile.TemporaryDirectory() as folder:
            self._create_conflict(folder)
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                prompt = mm.format_memory_for_prompt(mm.load_memory())

        self.assertIn("UNRESOLVED MEMORY CONFLICTS", prompt)
        self.assertIn("stored='Piedade'", prompt)
        self.assertIn("proposed='Campinas'", prompt)
        self.assertIn("Never choose between them automatically", prompt)

    def test_invalid_resolution_choice_does_not_change_conflict(self):
        with tempfile.TemporaryDirectory() as folder:
            result = self._create_conflict(folder)
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                rejected = mm.resolve_memory_conflict(result["conflict_id"], "choose_new")
                review = mm.list_memory_conflicts()

        self.assertEqual(rejected["status"], "invalid_decision")
        self.assertEqual(review["pending"], 1)

    def test_mismatched_review_value_cannot_authorize_replacement(self):
        with tempfile.TemporaryDirectory() as folder:
            result = self._create_conflict(folder)
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                rejected = mm.resolve_memory_conflict(
                    result["conflict_id"], "accept_new",
                    expected_existing_value="A stale screen value",
                )
                entry = mm.load_memory()["identity"]["city"]
                review = mm.list_memory_conflicts()

        self.assertEqual(rejected["status"], "stale_review_context")
        self.assertEqual(entry["value"], "Piedade")
        self.assertEqual(review["pending"], 1)

    def test_same_conflict_after_resolution_gets_a_new_review_id(self):
        with tempfile.TemporaryDirectory() as folder:
            first = self._create_conflict(folder)
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                mm.resolve_memory_conflict(first["conflict_id"], "keep_existing")
                second = mm.save_memory_item(
                    "identity", "city", "Campinas", source="conversation_extracted"
                )
                review = mm.list_memory_conflicts()

        self.assertNotEqual(first["conflict_id"], second["conflict_id"])
        self.assertEqual(review["pending"], 1)

    def test_discovered_action_schema_and_handler_return_review_results(self):
        self.assertEqual(MEMORY_CONFLICT_TOOL["name"], "review_memory_conflicts")
        self.assertTrue(callable(MEMORY_CONFLICT_TOOL["handler"]))
        with tempfile.TemporaryDirectory() as folder:
            self._create_conflict(folder)
            with patch.object(mm, "MEMORY_PATH", self._path(folder)):
                result = MEMORY_CONFLICT_TOOL["handler"]({"action": "list"})
        payload = json.loads(result)
        self.assertEqual(payload["pending"], 1)
        self.assertEqual(payload["conflicts"][0]["proposed_value"], "Campinas")


if __name__ == "__main__":
    unittest.main()
