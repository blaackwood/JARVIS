import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from actions.study_engine import study_engine_action
from core import rank_estudos_questions, study_engine
from core.authorization import classify_action


class StudyTutorFlowTests(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".sqlite3")
        os.close(fd)
        os.unlink(self.path)
        self.old_path = study_engine.DB_PATH
        study_engine.DB_PATH = Path(self.path)

    def tearDown(self):
        study_engine.DB_PATH = self.old_path
        for suffix in ("", "-wal", "-shm"):
            try:
                os.unlink(self.path + suffix)
            except OSError:
                pass

    def _question(self):
        return {"question_id": "rank-q-100", "exam": "ENEM", "board": "ENEM",
                "year": 2025, "phase": "1º dia", "number": 12,
                "subject": ["Matemática"], "difficulty": "medium",
                "text": "Enunciado original\n(A) opção A\n(B) opção B\n(C) opção C\n(D) opção D\n(E) opção E",
                "source_url": "https://example.org/prova.pdf",
                "answer_source_url": "https://example.org/gabarito.pdf",
                "image_url": "", "context_images": []}

    def test_start_practice_opens_session_and_returns_question_without_answer(self):
        with patch.object(rank_estudos_questions, "get_questions", return_value={
            "questions": [self._question()], "matching_questions": 1
        }) as search:
            result = study_engine_action({"action": "start_practice", "subject": "Matemática",
                                          "topic": "Porcentagem", "board": "ENEM",
                                          "planned_minutes": 25})
        self.assertIn("SESSÃO DE PRÁTICA INICIADA", result)
        self.assertIn("QUESTÃO ID: rank-q-100", result)
        self.assertIn("(E) opção E", result)
        self.assertNotIn("gabarito: A", result)
        self.assertNotIn("https://example.org/gabarito.pdf", result)
        self.assertEqual(search.call_args.kwargs["subject"], "Matemática")
        self.assertEqual(search.call_args.kwargs["query"], "Porcentagem")
        sessions = study_engine.dashboard()
        self.assertEqual(sessions["subjects"][0]["topics"], 1)
        self.assertEqual(study_engine.status()["attempts"], 0)

    def test_start_practice_avoids_question_ids_previously_attempted_in_topic(self):
        study_engine.record_attempt("Matemática", "Porcentagem", True,
                                     question="Rank Estudos rank-q-100")
        with patch.object(rank_estudos_questions, "get_questions", return_value={
            "questions": [self._question()], "matching_questions": 1
        }) as search:
            study_engine_action({"action": "start_practice", "subject": "Matemática",
                                 "topic": "Porcentagem"})
        self.assertIn("rank-q-100", search.call_args.kwargs["exclude_ids"])

    def test_get_questions_hides_answer_key_url_until_submission(self):
        with patch.object(rank_estudos_questions, "get_questions", return_value={
            "source": "Rank Estudos", "catalog_version": 2,
            "total_catalog_questions": 1, "matching_questions": 1,
            "returned": 1, "offset": 0, "next_offset": None,
            "cache_stale": False, "review_policy": "AI-reviewed",
            "questions": [self._question()],
        }):
            output = study_engine_action({"action": "get_questions", "subject": "Matemática", "limit": 1})
        self.assertIn("ID: rank-q-100", output)
        self.assertIn("https://example.org/prova.pdf", output)
        self.assertNotIn("gabarito.pdf", output)

    def test_start_practice_question_id_is_registered_to_session(self):
        with patch.object(rank_estudos_questions, "get_questions", return_value={
            "questions": [self._question()], "matching_questions": 1
        }):
            output = study_engine_action({"action": "start_practice", "subject": "Matemática",
                                          "topic": "Porcentagem"})
        import re
        session_id = int(re.search(r"Sessão: (\d+)", output).group(1))
        assigned = study_engine.get_session_question(session_id, "rank-q-100")
        self.assertIsNotNone(assigned)
        self.assertIsNone(assigned["answered_at"])

    def test_answer_uses_topic_from_session_and_records_source(self):
        session = study_engine.start_session("Matemática", "Porcentagem", "Prática", 20)
        study_engine.register_session_questions(session["session_id"], ["rank-q-100"])
        checked = {"question_id": "rank-q-100", "submitted": "B", "correct": True,
                   "correct_answer": "B", "explanation": "Aplicação correta da proporção.",
                   "explanation_source": "", "subject": "Matemática",
                   "subjects": ["Matemática"], "difficulty": "medium",
                   "source_url": "https://example.org/prova.pdf",
                   "answer_source_url": "https://example.org/gabarito.pdf", "cache_stale": False}
        with patch.object(rank_estudos_questions, "check_answer", return_value=checked):
            result = study_engine_action({"action": "submit_answer", "question_id": "rank-q-100",
                                          "answer": "B", "session_id": session["session_id"]})
        self.assertIn("CORRETA", result)
        topics = study_engine.list_topics("Matemática")
        topic = next(row for row in topics if row["name"] == "Porcentagem")
        self.assertEqual(topic["attempts"], 1)
        self.assertEqual(study_engine.recent_question_ids("Matemática", "Porcentagem"), ["rank-q-100"])

    def test_answer_rejects_subject_mismatch_in_session(self):
        session = study_engine.start_session("Matemática", "Porcentagem", "Prática", 20)
        study_engine.register_session_questions(session["session_id"], ["rank-q-100"])
        checked = {"question_id": "rank-q-100", "submitted": "B", "correct": True,
                   "correct_answer": "B", "explanation": "", "explanation_source": "",
                   "subject": "Física", "subjects": ["Física"], "difficulty": "medium",
                   "source_url": "", "answer_source_url": "", "cache_stale": False}
        with patch.object(rank_estudos_questions, "check_answer", return_value=checked):
            result = study_engine_action({"action": "submit_answer", "question_id": "rank-q-100",
                                          "answer": "B", "session_id": session["session_id"]})
        self.assertIn("não corresponde à matéria", result)
        self.assertEqual(study_engine.status()["attempts"], 0)

    def test_answer_rejects_closed_session_without_recording(self):
        session = study_engine.start_session("Matemática", "Porcentagem", "Prática", 20)
        study_engine.register_session_questions(session["session_id"], ["rank-q-100"])
        study_engine.finish_session(session["session_id"], 10)
        with patch.object(rank_estudos_questions, "check_answer", return_value={
            "question_id": "rank-q-100", "submitted": "A", "correct": True,
            "correct_answer": "A", "explanation": "", "explanation_source": "",
            "subject": "Matemática", "subjects": ["Matemática"], "difficulty": "medium",
            "source_url": "", "answer_source_url": "", "cache_stale": False
        }):
            result = study_engine_action({"action": "submit_answer", "question_id": "rank-q-100",
                                          "answer": "A", "session_id": session["session_id"]})
        self.assertIn("já foi encerrada", result)
        self.assertEqual(study_engine.status()["attempts"], 0)


    def test_subject_only_attempt_is_separate_and_idempotent(self):
        session = study_engine.start_session("Matemática", "", "Simulado ENEM", 30)
        study_engine.register_session_questions(session["session_id"], ["rank-q-100"])
        first = study_engine.record_subject_attempt(session["session_id"], "Matemática",
                                                     "rank-q-100", True)
        self.assertTrue(first["recorded"])
        with self.assertRaises(ValueError):
            study_engine.record_subject_attempt(session["session_id"], "Matemática",
                                                 "rank-q-100", False)
        self.assertEqual(study_engine.status()["attempts"], 0)
        self.assertEqual(study_engine.status()["subject_attempts"], 1)
        dashboard = study_engine.dashboard()
        self.assertEqual(dashboard["subjects"][0]["attempts"], 1)
        self.assertEqual(dashboard["subjects"][0]["general_attempts"], 1)
        self.assertEqual(dashboard["subjects"][0]["correct_answers"], 1)
        self.assertEqual(dashboard["subjects"][0]["accuracy"], 100.0)
        self.assertEqual(dashboard["weakest_topics"], [])

    def test_finished_simulation_returns_score(self):
        session = study_engine.start_session("Matemática", "", "Simulado ENEM", 30)
        study_engine.register_session_questions(session["session_id"], ["q1", "q2"])
        study_engine.record_subject_attempt(session["session_id"], "Matemática", "q1", True)
        study_engine.record_subject_attempt(session["session_id"], "Matemática", "q2", False)
        summary = study_engine.finish_session(session["session_id"], 25)
        self.assertEqual(summary["attempts"], 2)
        self.assertEqual(summary["correct_total"], 1)
        self.assertEqual(summary["incorrect_total"], 1)
        self.assertEqual(summary["accuracy"], 50.0)
        self.assertEqual(summary["questions_total"], 2)
        self.assertEqual(summary["unanswered_total"], 0)
        dashboard = study_engine.dashboard()
        self.assertEqual(dashboard["subjects"][0]["correct_answers"], 1)
        self.assertEqual(dashboard["subjects"][0]["accuracy"], 50.0)

    def test_start_simulado_returns_questions_without_answer_key_url(self):
        q1, q2 = self._question(), self._question()
        q1["question_id"] = "rank-q-100"
        q2["question_id"] = "rank-q-101"
        q2["number"] = 13
        result = {"questions": [q1, q2], "matching_questions": 2}
        with patch.object(rank_estudos_questions, "get_questions", return_value=result) as search:
            output = study_engine_action({"action": "start_simulado", "subject": "Matemática",
                                          "board": "ENEM", "count": 2})
        self.assertIn("SIMULADO INICIADO", output)
        self.assertIn("QUESTÃO 1 DE 2", output)
        self.assertIn("QUESTÃO 2 DE 2", output)
        self.assertNotIn("gabarito.pdf", output)
        self.assertEqual(search.call_args.kwargs["limit"], 2)
        self.assertEqual(study_engine.dashboard()["sessions_today"], 0)
        self.assertEqual(len(study_engine.list_topics("Matemática")), 0)
        active = study_engine.list_topics("Matemática")
        self.assertEqual(active, [])

    def test_submit_answer_in_subject_only_session_and_finish_score(self):
        session_text = study_engine_action({"action": "start_session", "subject": "Matemática",
                                            "goal": "Simulado", "planned_minutes": 20})
        session_id = int(session_text.split("ID ", 1)[1].split(";", 1)[0])
        study_engine.register_session_questions(session_id, ["rank-q-100"])
        checked = {"question_id": "rank-q-100", "submitted": "B", "correct": True,
                   "correct_answer": "B", "explanation": "Correto.", "explanation_source": "",
                   "subject": "Matemática", "subjects": ["Matemática"], "difficulty": "medium",
                   "source_url": "https://example.org/prova.pdf",
                   "answer_source_url": "https://example.org/gabarito.pdf", "cache_stale": False}
        with patch.object(rank_estudos_questions, "check_answer", return_value=checked):
            result = study_engine_action({"action": "submit_answer", "question_id": "rank-q-100",
                                          "answer": "B", "session_id": session_id})
        self.assertIn("Desempenho geral de Matemática", result)
        self.assertEqual(study_engine.status()["subject_attempts"], 1)
        ended = study_engine_action({"action": "finish_session", "session_id": session_id,
                                     "actual_minutes": 18})
        self.assertIn("1/1 respondidas", ended)
        self.assertIn("1 acerto(s)", ended)

    def test_session_rejects_unassigned_question_and_reports_blanks(self):
        session = study_engine.start_session("Matemática", "", "Simulado", 20)
        study_engine.register_session_questions(session["session_id"], ["q1", "q2"])
        with self.assertRaises(ValueError):
            study_engine.record_subject_attempt(session["session_id"], "Matemática", "q3", True)
        summary = study_engine.finish_session(session["session_id"], 12)
        self.assertEqual(summary["questions_total"], 2)
        self.assertEqual(summary["attempts"], 0)
        self.assertEqual(summary["unanswered_total"], 2)
        self.assertIsNone(summary["accuracy"])

    def test_session_question_cannot_be_scored_twice(self):
        session = study_engine.start_session("Matemática", "", "Simulado", 20)
        study_engine.register_session_questions(session["session_id"], ["q1"])
        study_engine.record_subject_attempt(session["session_id"], "Matemática", "q1", True)
        with self.assertRaises(ValueError):
            study_engine.record_subject_attempt(session["session_id"], "Matemática", "q1", False)

    def test_authorization(self):
        self.assertEqual(classify_action("study_engine", {"action": "start_practice"}), "reversible_change")


if __name__ == "__main__":
    unittest.main()
