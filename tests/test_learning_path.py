import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from actions.study_engine import study_engine_action
from core import learning_path, rank_estudos_questions, study_engine
from core.authorization import classify_action


def question(qid, number):
    return {
        "question_id": qid, "board": "ENEM", "exam": "ENEM",
        "year": 2021, "phase": "1º dia", "number": number,
        "subject": ["Matemática"], "difficulty": "medium",
        "text": "Questão de probabilidade {0}.\n(A) 1/2\n(B) 1/3\n(C) 1/4\n(D) 1/5".format(number),
        "source_url": "https://example.org/prova.pdf",
        "answer_source_url": "https://example.org/gabarito.pdf",
        "image_url": "", "context_images": [],
        "review_status": "ai_reviewed_no_independent_human_review",
    }


def checked(qid, correct):
    return {
        "question_id": qid, "question_text": "Questão de probabilidade.",
        "submitted": "B" if correct else "A", "correct": correct,
        "correct_answer": "B", "explanation": "Use a definição de probabilidade.",
        "explanation_source": "", "subject": "Matemática",
        "subjects": ["Matemática"], "difficulty": "medium",
        "source_url": "https://example.org/prova.pdf",
        "answer_source_url": "https://example.org/gabarito.pdf",
        "cache_stale": False,
    }


class LearningPathTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "study.sqlite3"
        self.old_db = study_engine.DB_PATH
        study_engine.DB_PATH = self.db
        self.questions = [question("rank-lp-1", 1), question("rank-lp-2", 2), question("rank-lp-3", 3)]

    def tearDown(self):
        study_engine.DB_PATH = self.old_db
        self.temp.cleanup()

    def _start(self, questions=None, exact=True, sync_to_anki=False, deck_name="", cards_result=None):
        selected = questions or self.questions[:2]
        def search(**kwargs):
            if kwargs.get("query") and exact:
                return {"questions": selected, "cache_stale": False}
            if not kwargs.get("query") and not exact:
                return {"questions": selected, "cache_stale": False}
            if not kwargs.get("query") and exact:
                return {"questions": selected, "cache_stale": False}
            return {"questions": [], "cache_stale": False}
        cards_payload = dict(cards_result or {
            "count": 4, "requested_count": 4, "export_path": "/tmp/cartoes.txt",
            "material_backed": False,
        })
        if sync_to_anki and cards_result is None:
            cards_payload["anki_connect"] = {
                "version": 6, "deck": deck_name or "JARVIS::Matemática",
                "added": 4, "duplicates": 0,
            }
        patches = [
            patch("core.learning_path._make_lesson",
                  return_value=("shown", "PRESENTATION_SHOWN: aula teste")),
            patch("core.learning_path.study_workbench.summarize_topic",
                  return_value={"saved_path": "/tmp/resumo.md", "summary": "Resumo de teste.", "partial": False}),
            patch("core.learning_path.study_workbench.create_anki_cards",
                  return_value=cards_payload),
            patch.object(rank_estudos_questions, "get_questions", side_effect=search),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        output = learning_path.start(
            "Matemática", "Probabilidade", question_count=len(selected), card_count=4,
            planned_minutes=30, sync_to_anki=sync_to_anki, deck_name=deck_name)
        with study_engine._db() as conn:
            session_id = conn.execute("SELECT session_id FROM learning_paths ORDER BY id DESC LIMIT 1").fetchone()[0]
        return output, session_id

    def test_start_creates_one_persistent_path_with_all_artifacts_and_rank_items(self):
        output, session_id = self._start()
        path = study_engine.get_learning_path(session_id)
        context = study_engine.get_session_context(session_id)
        self.assertIn("TRILHA DE APRENDIZAGEM INICIADA", output)
        self.assertIn("Resumo produzido e salvo", output)
        self.assertIn("/tmp/cartoes.txt", output)
        self.assertIn("rank-lp-1", output)
        self.assertEqual(path["subject"], "Matemática")
        self.assertEqual(path["topic"], "Probabilidade")
        self.assertEqual(path["topic_scope"], "topic")
        self.assertEqual(path["question_count"], 2)
        self.assertEqual(path["lesson_status"], "shown")
        self.assertEqual(path["summary_status"], "saved")
        self.assertEqual(path["flashcards_status"], "exported")
        self.assertTrue(context["active"])
        self.assertEqual(study_engine.next_learning_question(session_id)["question_id"], "rank-lp-1")

    def test_learning_path_syncs_cards_only_when_explicitly_requested(self):
        self._start(sync_to_anki=True, deck_name="Vestibular::Matemática")
        card_call = __import__("core.learning_path", fromlist=["study_workbench"]).study_workbench.create_anki_cards
        self.assertTrue(card_call.call_args.kwargs["try_connect"])
        self.assertEqual(card_call.call_args.kwargs["deck_name"], "Vestibular::Matemática")
        with study_engine._db() as conn:
            row = conn.execute("SELECT flashcards_status FROM learning_paths").fetchone()
        self.assertEqual(row[0], "synced")

    def test_requested_anki_sync_failure_is_recorded_as_failed_not_synced(self):
        output, session_id = self._start(
            sync_to_anki=True,
            cards_result={
                "count": 4, "requested_count": 4, "export_path": "/tmp/cartoes.txt",
                "material_backed": False, "anki_connect": None,
                "anki_connect_note": "API indisponível",
            },
        )
        path = study_engine.get_learning_path(session_id)
        self.assertEqual(path["flashcards_status"], "sync_failed")
        self.assertIn("sincronização direta falhou", output)

    def test_subject_only_catalog_fallback_does_not_fabricate_topic_mastery(self):
        output, session_id = self._start(exact=False)
        path = study_engine.get_learning_path(session_id)
        context = study_engine.get_session_context(session_id)
        self.assertIn("somente matéria", output)
        self.assertEqual(path["topic"], "Probabilidade")
        self.assertEqual(path["topic_scope"], "subject")
        self.assertEqual(context.get("topic") or "", "")

    def test_correct_answer_automatically_returns_next_question(self):
        _, session_id = self._start()
        with patch.object(rank_estudos_questions, "check_answer", return_value=checked("rank-lp-1", True)):
            with patch.object(rank_estudos_questions, "get_question_by_id",
                              return_value=self.questions[1]):
                output = study_engine_action({
                    "action": "submit_answer", "question_id": "rank-lp-1",
                    "answer": "B", "session_id": session_id,
                })
        self.assertIn("RESPOSTA: CORRETA", output)
        self.assertIn("CONTINUIDADE AUTOMÁTICA DA TRILHA", output)
        self.assertIn("rank-lp-2", output)
        self.assertEqual(study_engine.next_learning_question(session_id)["question_id"], "rank-lp-2")

    def test_wrong_answer_pauses_normal_queue_and_remediation_can_resume_it(self):
        _, session_id = self._start()
        with patch.object(rank_estudos_questions, "check_answer", return_value=checked("rank-lp-1", False)):
            wrong_output = study_engine_action({
                "action": "submit_answer", "question_id": "rank-lp-1",
                "answer": "A", "session_id": session_id,
            })
        self.assertIn("REMEDIAÇÃO PENDENTE", wrong_output)
        self.assertNotIn("CONTINUIDADE AUTOMÁTICA", wrong_output)
        self.assertEqual(study_engine.next_learning_question(session_id)["question_id"], "rank-lp-2")
        self.assertIn("TRILHA PAUSADA", learning_path.next_question(session_id))

        remediation = study_engine.list_remediations("pending")[0]
        study_engine.begin_remediation(remediation["remediation_id"])
        followup = study_engine.start_session("Matemática", "Probabilidade", "Reforço", 10)
        study_engine.register_session_questions(followup["session_id"], ["rank-followup"])
        study_engine.set_remediation_followup(
            remediation["remediation_id"], followup["session_id"],
            "rank-followup", "PRESENTATION_SHOWN: aula de reforço")
        with patch.object(rank_estudos_questions, "check_answer",
                          return_value=checked("rank-followup", True)):
            with patch.object(rank_estudos_questions, "get_question_by_id",
                              return_value=self.questions[1]):
                output = study_engine_action({
                    "action": "submit_answer", "question_id": "rank-followup",
                    "answer": "B", "session_id": followup["session_id"],
                    "remediation_id": remediation["remediation_id"],
                })
        self.assertIn("Reforço respondido corretamente", output)
        self.assertIn("CONTINUIDADE AUTOMÁTICA DA TRILHA", output)
        self.assertIn("rank-lp-2", output)
        self.assertEqual(study_engine.get_remediation(remediation["remediation_id"])["status"], "reinforced")

    def test_rank_unavailable_returns_partial_artifacts_without_opening_a_session(self):
        patches = [
            patch("core.learning_path._make_lesson", return_value=("shown", "PRESENTATION_SHOWN")),
            patch("core.learning_path.study_workbench.summarize_topic",
                  return_value={"saved_path": "/tmp/resumo.md", "summary": "Resumo.", "partial": False}),
            patch("core.learning_path.study_workbench.create_anki_cards",
                  return_value={"count": 3, "requested_count": 3, "export_path": "/tmp/anki.txt",
                                "material_backed": False}),
            patch.object(rank_estudos_questions, "get_questions",
                         side_effect=RuntimeError("catálogo indisponível")),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        output = learning_path.start("Matemática", "Probabilidade", question_count=2, card_count=3)
        self.assertIn("Rank Estudos ficou indisponível", output)
        self.assertIn("/tmp/resumo.md", output)
        self.assertIn("/tmp/anki.txt", output)
        self.assertEqual(study_engine.status()["active_learning_paths"], 0)

    def test_finish_path_records_elapsed_or_supplied_time_and_closes_path(self):
        _, session_id = self._start()
        result = learning_path.finish(session_id, actual_minutes=24, notes="Aula e prática concluídas.")
        self.assertEqual(result["result"]["actual_minutes"], 24)
        self.assertEqual(result["result"]["questions_total"], 2)
        self.assertEqual(result["result"]["unanswered_total"], 2)
        self.assertTrue(result["path"]["finished_at"])
        self.assertFalse(study_engine.get_session_context(session_id)["active"])

    def test_action_dispatch_starts_and_finishes_the_integrated_path(self):
        with patch("core.learning_path.start", return_value="TRILHA DE APRENDIZAGEM INICIADA") as start:
            output = study_engine_action({
                "action": "start_learning_path", "subject": "Matemática",
                "topic": "Probabilidade", "question_count": 2, "card_count": 5,
            }, player=object(), speak=object())
        self.assertIn("TRILHA DE APRENDIZAGEM INICIADA", output)
        self.assertEqual(start.call_args.kwargs["question_count"], 2)
        self.assertEqual(start.call_args.kwargs["card_count"], 5)
        self.assertIsNotNone(start.call_args.kwargs["player"])

        _, session_id = self._start()
        finished = study_engine_action({
            "action": "finish_learning_path", "session_id": session_id,
            "actual_minutes": 17, "notes": "Concluí o ciclo.",
        })
        self.assertIn("TRILHA DE APRENDIZAGEM ENCERRADA", finished)
        self.assertIn("17 minuto(s)", finished)
        self.assertFalse(study_engine.get_session_context(session_id)["active"])

    def test_continue_and_status_actions_return_the_same_tracked_path(self):
        _, session_id = self._start()
        with patch.object(rank_estudos_questions, "get_question_by_id",
                          return_value=self.questions[0]):
            next_output = study_engine_action({
                "action": "continue_learning_path", "session_id": session_id})
        status_output = study_engine_action({
            "action": "learning_path_status", "session_id": session_id})
        self.assertIn("rank-lp-1", next_output)
        self.assertIn("em andamento", status_output)
        self.assertIn("0/2", status_output)

    def test_action_authorization_and_schema(self):
        from actions.study_engine import TOOL
        enum = TOOL["parameters"]["properties"]["action"]["enum"]
        for name in ("start_learning_path", "continue_learning_path",
                     "finish_learning_path", "learning_path_status"):
            self.assertIn(name, enum)
        self.assertEqual(classify_action("study_engine", {"action": "start_learning_path"}), "reversible_change")
        self.assertEqual(classify_action("study_engine", {"action": "finish_learning_path"}), "reversible_change")
        self.assertEqual(classify_action("study_engine", {"action": "learning_path_status"}), "read_only")


if __name__ == "__main__":
    unittest.main()
