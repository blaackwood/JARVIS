import unittest
from unittest.mock import patch

from core import rank_estudos_questions as bank
from core import study_engine
from actions.study_engine import study_engine_action


class RankEstudosCatalogTests(unittest.TestCase):
    def setUp(self):
        self.data = {
            "version": 2,
            "questions": [
                {"id": "q-reviewed", "subjects": ["portugues"], "boardName": "Fuvest",
                 "examId": "fuvest-2026", "year": 2026, "phase": "1ª fase", "number": 1,
                 "difficulty": "medium", "text": "Texto da questão\n(A) Uma\n(B) Duas",
                 "options": ["A", "B", "C", "D", "E"], "answer": "B",
                 "explanation": "A alternativa B preserva o sentido.", "source": "https://example.org/prova.pdf",
                 "contentReview": {"status": "reviewed"}},
                {"id": "q-pending", "subjects": ["portugues"], "boardName": "Fuvest",
                 "year": 2026, "text": "Pendente", "answer": "A",
                 "contentReview": {"status": "pending"}},
                {"id": "q-annulled", "subjects": ["portugues"], "boardName": "Fuvest",
                 "year": 2026, "text": "Anulada", "answer": "A", "annulled": True,
                 "contentReview": {"status": "reviewed"}},
            ]
        }

    def test_default_returns_only_reviewed_non_annulled(self):
        with patch.object(bank, "_load_catalog", return_value=(self.data, False, 0)):
            result = bank.get_questions(subject="português", board="fuvest", year=2026, limit=10)
        self.assertEqual(result["total_catalog_questions"], 3)
        self.assertEqual(result["matching_questions"], 1)
        self.assertEqual(result["questions"][0]["question_id"], "q-reviewed")
        self.assertEqual(result["questions"][0]["subject"], ["Português"])
        self.assertNotIn("answer", result["questions"][0])

    def test_pending_requires_explicit_opt_in(self):
        with patch.object(bank, "_load_catalog", return_value=(self.data, False, 0)):
            result = bank.get_questions(include_unreviewed=True, limit=10)
        self.assertEqual(result["matching_questions"], 2)

    def test_answer_key_checked_and_explanation_returned(self):
        with patch.object(bank, "_load_catalog", return_value=(self.data, False, 0)):
            bank._BY_ID.clear()
            result = bank.check_answer("q-reviewed", "b")
        self.assertTrue(result["correct"])
        self.assertEqual(result["correct_answer"], "B")
        self.assertIn("preserva", result["explanation"])
        self.assertEqual(result["subject"], "Português")

    def test_invalid_answer_rejected(self):
        with patch.object(bank, "_load_catalog", return_value=(self.data, False, 0)):
            with self.assertRaises(ValueError):
                bank.check_answer("q-reviewed", "F")

    def test_submit_answer_saves_only_explicit_topic_and_no_invented_confidence(self):
        saved = {}
        def record(subject, topic, correct, **kwargs):
            saved.update(subject=subject, topic=topic, correct=correct, **kwargs)
            return {"attempt_id": 1, "subject": subject, "topic": topic, "correct_total": 1,
                    "attempts": 1, "mastery": 35.0, "review_due": "2026-12-19T09:00:00"}
        with patch.object(bank, "_load_catalog", return_value=(self.data, False, 0)), \
             patch.object(study_engine, "record_attempt", side_effect=record), \
             patch.object(study_engine, "create_remediation", return_value={"remediation_id": 7}):
            bank._BY_ID.clear()
            result = study_engine_action({"action": "submit_answer", "question_id": "q-reviewed",
                                          "answer": "A", "topic": "Interpretação textual"})
        self.assertIn("INCORRETA", result)
        self.assertEqual(saved["subject"], "Português")
        self.assertEqual(saved["topic"], "Interpretação textual")
        self.assertFalse(saved["correct"])
        self.assertIsNone(saved["confidence"])
        self.assertEqual(saved["source"], "Rank Estudos: https://example.org/prova.pdf")

    def test_submit_answer_without_topic_does_not_create_progress_record(self):
        with patch.object(bank, "_load_catalog", return_value=(self.data, False, 0)), \
             patch.object(study_engine, "record_attempt") as record:
            bank._BY_ID.clear()
            result = study_engine_action({"action": "submit_answer", "question_id": "q-reviewed", "answer": "B"})
        self.assertIn("Não registrei no histórico", result)
        record.assert_not_called()


if __name__ == "__main__":
    unittest.main()
