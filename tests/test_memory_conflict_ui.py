import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT / "gui" / "holo_workspace.py"


class MemoryConflictUiTests(unittest.TestCase):
    def test_conflict_tool_has_safe_operation_specific_authorization(self):
        from core.authorization import classify_action

        self.assertEqual(
            classify_action("review_memory_conflicts", {"action": "list"}),
            "read_only",
        )
        self.assertEqual(
            classify_action("review_memory_conflicts", {"action": "scan"}),
            "read_only",
        )
        for action in ("accept_new", "keep_existing", "dismiss"):
            with self.subTest(action=action):
                self.assertEqual(
                    classify_action("review_memory_conflicts", {"action": action}),
                    "reversible_change",
                )
        self.assertEqual(
            classify_action("review_memory_conflicts", {"action": "delete_all"}),
            "unknown_high_impact",
        )

    def test_primary_memory_workspace_exposes_conflict_review_controls(self):
        source = WORKSPACE.read_text(encoding="utf-8")
        self.assertIn('"REVIEW CONFLICTS"', source)
        self.assertIn('"SCAN DISAGREEMENTS"', source)
        self.assertIn("self._review_memory_conflicts(update_conflict_status)", source)
        self.assertIn("self._scan_memory_disagreements", source)

    def test_conflict_review_requires_an_explicit_choice(self):
        source = WORKSPACE.read_text(encoding="utf-8")
        self.assertIn('"USE PROPOSED"', source)
        self.assertIn('"KEEP SAVED"', source)
        self.assertIn('"DISMISS"', source)
        self.assertIn('"CANCEL"', source)
        self.assertIn("expected_existing_value=existing", source)
        self.assertIn('{"stale", "stale_review_context"}', source)

    def test_disagreement_scan_is_presented_as_non_destructive(self):
        source = WORKSPACE.read_text(encoding="utf-8")
        self.assertIn("find_memory_conflict_candidates(scan_limit=250)", source)
        self.assertIn("No fact was changed, merged or deleted.", source)

    def test_memory_workspace_exposes_integrity_diagnostics(self):
        source = WORKSPACE.read_text(encoding="utf-8")
        self.assertIn('"CHECK MEMORY HEALTH"', source)
        self.assertIn("self._show_memory_health()", source)
        self.assertIn("get_memory_health_report", source)
        self.assertIn("does not display the contents", source)


if __name__ == "__main__":
    unittest.main()
