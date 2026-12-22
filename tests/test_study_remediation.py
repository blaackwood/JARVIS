import os
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from actions.study_engine import study_engine_action
from core import rank_estudos_questions, study_engine, study_library
from core.authorization import classify_action


class StudyRemediationTests(unittest.TestCase):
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

    def _question(self, question_id="rank-new"):
        return {
            "question_id": question_id, "exam": "ENEM", "board": "ENEM",
            "year": 2025, "phase": "1º dia", "number": 25,
            "subject": ["Matemática"], "difficulty": "easy",
            "text": "Uma situação de reforço.\\n(A) 1\\n(B) 2\\n(C) 3\\n(D) 4\\n(E) 5",
            "source_url": "https://example.org/prova.pdf",
            "answer_source_url": "https://example.org/gabarito.pdf",
            "image_url": "", "context_images": [],
        }

    def _wrong_topic_attempt(self):
        attempt = study_engine.record_attempt(
            "Matemática", "Probabilidade", False, difficulty=3,
            question="Rank Estudos rank-old", explanation="A chance complementar deve ser considerada.",
            source="Rank Estudos: https://example.org/original.pdf")
        return study_engine.create_remediation(
            attempt_id=attempt["attempt_id"], subject="Matemática", topic="Probabilidade",
            question_id="rank-old", question_text="Enunciado original sobre probabilidade.",
            selected_answer="A", correct_answer="C",
            official_explanation="Use o complemento da probabilidade de nenhum acerto.",
            difficulty="medium", source_url="https://example.org/original.pdf",
            answer_source_url="https://example.org/key.pdf")

    def test_wrong_answer_creates_persistent_pending_remediation(self):
        session = study_engine.start_session("Matemática", "Probabilidade", "Prática", 15)
        study_engine.register_session_questions(session["session_id"], ["rank-old"])
        checked = {
            "question_id": "rank-old", "question_text": "Enunciado original sobre probabilidade.",
            "submitted": "A", "correct": False, "correct_answer": "C",
            "explanation": "Use o complemento da probabilidade de nenhum acerto.",
            "explanation_source": "", "subject": "Matemática", "subjects": ["Matemática"],
            "difficulty": "medium", "source_url": "https://example.org/original.pdf",
            "answer_source_url": "https://example.org/key.pdf", "cache_stale": False,
        }
        with patch.object(rank_estudos_questions, "check_answer", return_value=checked):
            output = study_engine_action({"action": "submit_answer", "question_id": "rank-old",
                                          "answer": "A", "session_id": session["session_id"]})
        self.assertIn("REMEDIAÇÃO PENDENTE", output)
        rows = study_engine.list_remediations("pending")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["question_id"], "rank-old")
        full = study_engine.get_remediation(rows[0]["remediation_id"])
        self.assertEqual(full["error_type"], "")  # No psychological cause was invented.
        self.assertEqual(full["selected_answer"], "A")
        self.assertEqual(full["correct_answer"], "C")

    def test_correct_answer_does_not_create_remediation(self):
        session = study_engine.start_session("Matemática", "Probabilidade", "Prática", 15)
        study_engine.register_session_questions(session["session_id"], ["rank-right"])
        checked = {
            "question_id": "rank-right", "question_text": "Enunciado correto.",
            "submitted": "C", "correct": True, "correct_answer": "C",
            "explanation": "Correto.", "explanation_source": "",
            "subject": "Matemática", "subjects": ["Matemática"], "difficulty": "medium",
            "source_url": "", "answer_source_url": "", "cache_stale": False,
        }
        with patch.object(rank_estudos_questions, "check_answer", return_value=checked):
            output = study_engine_action({"action": "submit_answer", "question_id": "rank-right",
                                          "answer": "C", "session_id": session["session_id"]})
        self.assertIn("CORRETA", output)
        self.assertEqual(study_engine.list_remediations("all"), [])

    def test_remediation_builds_3d_lesson_and_links_new_question(self):
        queued = self._wrong_topic_attempt()
        fake_lesson = {"title": "Probabilidade", "beats": [{"say": "Entenda o complemento.", "elements": [{"type": "model3d"}]}]}
        visual_module = types.ModuleType("actions.present_visual_lesson")
        visual_module.present_visual_lesson = unittest.mock.Mock(
            return_value="PRESENTATION_SHOWN: 6 generated beats displayed.")
        with patch("core.lesson_director.generate_lesson", return_value=fake_lesson) as generate:
            with patch.dict(sys.modules, {"actions.present_visual_lesson": visual_module}):
                with patch.object(rank_estudos_questions, "get_questions",
                                  return_value={"questions": [self._question("rank-reinforce")]}) as search:
                    output = study_engine_action({"action": "start_remediation", "remediation_id": queued["remediation_id"]}, player=object())
        present = visual_module.present_visual_lesson
        self.assertIn("PRESENTATION_SHOWN", output)
        self.assertIn("REMEDIAÇÃO DIDÁTICA ABERTA", output)
        self.assertIn("rank-reinforce", output)
        self.assertNotIn("gabarito.pdf", output)
        generate.assert_called_once()
        present.assert_called_once()
        self.assertIn("rank-old", search.call_args.kwargs["exclude_ids"])
        rem = study_engine.get_remediation(queued["remediation_id"])
        self.assertEqual(rem["status"], "in_progress")
        self.assertEqual(rem["followup_question_id"], "rank-reinforce")
        self.assertTrue(rem["followup_session_id"])

        checked = {
            "question_id": "rank-reinforce", "question_text": "Uma situação de reforço.",
            "submitted": "B", "correct": True, "correct_answer": "B",
            "explanation": "Boa aplicação do complemento.", "explanation_source": "",
            "subject": "Matemática", "subjects": ["Matemática"], "difficulty": "easy",
            "source_url": "https://example.org/prova.pdf", "answer_source_url": "https://example.org/gabarito.pdf",
            "cache_stale": False,
        }
        with patch.object(rank_estudos_questions, "check_answer", return_value=checked):
            result = study_engine_action({
                "action": "submit_answer", "question_id": "rank-reinforce", "answer": "B",
                "session_id": rem["followup_session_id"], "remediation_id": queued["remediation_id"],
            })
        self.assertIn("Reforço respondido corretamente", result)
        self.assertEqual(study_engine.get_remediation(queued["remediation_id"])["status"], "reinforced")
        self.assertEqual(study_engine.status()["remediations"], 1)

    def test_remediation_uses_indexed_material_as_secondary_lesson_context(self):
        queued = self._wrong_topic_attempt()
        source = Path(self.path).parent / "apoio_probabilidade.txt"
        source.write_text(
            "Probabilidade é a medida da chance de um evento. "
            "O evento complementar tem probabilidade igual a um menos a probabilidade do evento.",
            encoding="utf-8")
        material = study_engine.register_material(
            source, title="Resumo de Probabilidade", subject="Matemática", topic="Probabilidade")
        study_library.index_material(material["material_id"])
        fake_lesson = {"title": "Probabilidade", "beats": [
            {"say": "Entenda o evento complementar.", "elements": [{"type": "model3d"}]}]}
        visual_module = types.ModuleType("actions.present_visual_lesson")
        visual_module.present_visual_lesson = unittest.mock.Mock(return_value="PRESENTATION_SHOWN: aula pronta")
        with patch("core.lesson_director.generate_lesson", return_value=fake_lesson) as generate:
            with patch.dict(sys.modules, {"actions.present_visual_lesson": visual_module}):
                with patch.object(rank_estudos_questions, "get_questions",
                                  return_value={"questions": [self._question("rank-with-library")]}):
                    output = study_engine_action(
                        {"action": "start_remediation", "remediation_id": queued["remediation_id"]},
                        player=object())
        lesson_context = generate.call_args.args[1]
        self.assertIn("EXPLICAÇÃO OFICIAL", lesson_context)
        self.assertIn("TRECHOS DE MATERIAIS LOCAIS", lesson_context)
        self.assertIn("evento complementar", lesson_context)
        self.assertIn("apoio_probabilidade.txt", output)
        self.assertIn("referência não verificada", lesson_context)

    def test_incorrect_reinforcement_remains_flagged_for_more_practice(self):
        queued = self._wrong_topic_attempt()
        fake_lesson = {"title": "Probabilidade", "beats": [{"say": "Entenda o complemento.", "elements": [{"type": "model3d"}]}]}
        visual_module = types.ModuleType("actions.present_visual_lesson")
        visual_module.present_visual_lesson = unittest.mock.Mock(return_value="PRESENTATION_SHOWN: ok")
        with patch("core.lesson_director.generate_lesson", return_value=fake_lesson):
            with patch.dict(sys.modules, {"actions.present_visual_lesson": visual_module}):
                with patch.object(rank_estudos_questions, "get_questions",
                                  return_value={"questions": [self._question("rank-reinforce")]}):
                    study_engine_action({"action": "start_remediation", "remediation_id": queued["remediation_id"]}, player=object())
        rem = study_engine.get_remediation(queued["remediation_id"])
        checked = {
            "question_id": "rank-reinforce", "question_text": "Uma situação de reforço.",
            "submitted": "A", "correct": False, "correct_answer": "B",
            "explanation": "Ainda é necessário rever o complemento.", "explanation_source": "",
            "subject": "Matemática", "subjects": ["Matemática"], "difficulty": "easy",
            "source_url": "", "answer_source_url": "", "cache_stale": False,
        }
        with patch.object(rank_estudos_questions, "check_answer", return_value=checked):
            result = study_engine_action({
                "action": "submit_answer", "question_id": "rank-reinforce", "answer": "A",
                "session_id": rem["followup_session_id"], "remediation_id": queued["remediation_id"],
            })
        self.assertIn("ainda apresentou dificuldade", result)
        self.assertEqual(study_engine.get_remediation(queued["remediation_id"])["status"], "needs_more_practice")
        self.assertEqual(len(study_engine.list_remediations("pending")), 1)  # A new incorrect attempt queues a new cycle.

    def test_subject_only_wrong_answer_queues_without_fabricating_topic(self):
        session = study_engine.start_session("Matemática", "", "Simulado", 15)
        study_engine.register_session_questions(session["session_id"], ["rank-general"])
        checked = {
            "question_id": "rank-general", "question_text": "Enunciado de matemática.",
            "submitted": "A", "correct": False, "correct_answer": "D",
            "explanation": "A interpretação correta usa a razão.", "explanation_source": "",
            "subject": "Matemática", "subjects": ["Matemática"], "difficulty": "medium",
            "source_url": "", "answer_source_url": "", "cache_stale": False,
        }
        with patch.object(rank_estudos_questions, "check_answer", return_value=checked):
            output = study_engine_action({"action": "submit_answer", "question_id": "rank-general",
                                          "answer": "A", "session_id": session["session_id"]})
        self.assertIn("REMEDIAÇÃO PENDENTE", output)
        rem = study_engine.get_remediation(study_engine.list_remediations("pending")[0]["remediation_id"])
        self.assertIsNone(rem["topic_id"])
        self.assertEqual(rem["subject"], "Matemática")

    def test_no_new_question_defers_remediation_without_reusing_original(self):
        queued = self._wrong_topic_attempt()
        fake_lesson = {"title": "Probabilidade", "beats": [{"say": "Entenda.", "elements": [{"type": "model3d"}]}]}
        visual_module = types.ModuleType("actions.present_visual_lesson")
        visual_module.present_visual_lesson = unittest.mock.Mock(return_value="PRESENTATION_SHOWN: ok")
        with patch("core.lesson_director.generate_lesson", return_value=fake_lesson):
            with patch.dict(sys.modules, {"actions.present_visual_lesson": visual_module}):
                with patch.object(rank_estudos_questions, "get_questions", return_value={"questions": []}):
                    output = study_engine_action({"action": "start_remediation", "remediation_id": queued["remediation_id"]}, player=object())
        self.assertIn("continua pendente", output)
        self.assertEqual(study_engine.get_remediation(queued["remediation_id"])["status"], "pending")

    def test_closing_unanswered_followup_returns_remediation_to_pending(self):
        queued = self._wrong_topic_attempt()
        session = study_engine.start_session("Matemática", "Probabilidade", "Reforço", 12)
        study_engine.register_session_questions(session["session_id"], ["rank-reinforce"])
        study_engine.begin_remediation(queued["remediation_id"])
        study_engine.set_remediation_followup(
            queued["remediation_id"], session["session_id"], "rank-reinforce", "Aula exibida.")
        study_engine.finish_session(session["session_id"], 0, "Sessão encerrada sem responder")
        rem = study_engine.get_remediation(queued["remediation_id"])
        self.assertEqual(rem["status"], "pending")
        self.assertIsNone(rem["followup_session_id"])
        self.assertEqual(rem["followup_question_id"], "")
        self.assertIsNone(study_engine.get_session_question(session["session_id"], "rank-reinforce")["answered_at"])

    def test_practice_subject_fallback_does_not_update_requested_topic(self):
        q = self._question("rank-general-practice")
        with patch.object(rank_estudos_questions, "get_questions", side_effect=[
            {"questions": [], "matching_questions": 0},
            {"questions": [q], "matching_questions": 1},
        ]):
            output = study_engine_action({"action": "start_practice", "subject": "Matemática",
                                          "topic": "Geometria"})
        session_id = int(re.search(r"Sessão: (\d+)", output).group(1))
        context = study_engine.get_session_context(session_id)
        self.assertFalse(context["topic"])
        self.assertIn("somente matéria", output)

    def test_simulado_subject_fallback_does_not_update_requested_topic(self):
        q1, q2 = self._question("rank-sim-1"), self._question("rank-sim-2")
        with patch.object(rank_estudos_questions, "get_questions", side_effect=[
            {"questions": [q1], "matching_questions": 1},
            {"questions": [q1, q2], "matching_questions": 2},
        ]):
            output = study_engine_action({"action": "start_simulado", "subject": "Matemática",
                                          "topic": "Geometria", "count": 2})
        session_id = int(re.search(r"Sessão: (\d+)", output).group(1))
        self.assertFalse(study_engine.get_session_context(session_id)["topic"])
        self.assertIn("somente matéria", output)

    def test_remediation_subject_fallback_does_not_update_original_topic(self):
        queued = self._wrong_topic_attempt()
        fake_lesson = {"title": "Probabilidade", "beats": [{"say": "Entenda o complemento.", "elements": [{"type": "model3d"}]}]}
        q = self._question("rank-general-reinforcement")
        visual_module = types.ModuleType("actions.present_visual_lesson")
        visual_module.present_visual_lesson = unittest.mock.Mock(return_value="PRESENTATION_SHOWN: ok")
        with patch("core.lesson_director.generate_lesson", return_value=fake_lesson):
            with patch.dict(sys.modules, {"actions.present_visual_lesson": visual_module}):
                with patch.object(rank_estudos_questions, "get_questions", side_effect=[
                    {"questions": []}, {"questions": [q]},
                ]):
                    output = study_engine_action({"action": "start_remediation", "remediation_id": queued["remediation_id"]}, player=object())
        rem = study_engine.get_remediation(queued["remediation_id"])
        self.assertFalse(study_engine.get_session_context(rem["followup_session_id"])["topic"])
        self.assertIn("somente matéria", output)
        checked = {
            "question_id": "rank-general-reinforcement", "question_text": "Reforço geral.",
            "submitted": "B", "correct": True, "correct_answer": "B",
            "explanation": "Correto.", "explanation_source": "",
            "subject": "Matemática", "subjects": ["Matemática"], "difficulty": "easy",
            "source_url": "", "answer_source_url": "", "cache_stale": False,
        }
        with patch.object(rank_estudos_questions, "check_answer", return_value=checked):
            result = study_engine_action({
                "action": "submit_answer", "question_id": "rank-general-reinforcement", "answer": "B",
                "session_id": rem["followup_session_id"], "remediation_id": queued["remediation_id"],
            })
        self.assertIn("Reforço respondido corretamente", result)
        topic = next(row for row in study_engine.list_topics("Matemática") if row["name"] == "Probabilidade")
        self.assertEqual(topic["attempts"], 1)  # only the original wrong attempt is topic-specific
        self.assertEqual(study_engine.status()["subject_attempts"], 1)

    def test_pending_remediation_is_first_adaptive_target_and_appears_in_plan(self):
        queued = self._wrong_topic_attempt()
        target = study_engine.next_practice()
        self.assertEqual(target["remediation_id"], queued["remediation_id"])
        self.assertEqual(target["reason"], "reforço didático pendente após uma resposta incorreta")
        plan = study_engine.study_plan()
        self.assertEqual(plan["remediations"][0]["remediation_id"], queued["remediation_id"])
        dashboard = study_engine.dashboard()
        self.assertEqual(dashboard["pending_remediations"], 1)
        with patch("actions.study_engine._start_remediation", return_value="AUTO_REMEDIATION_STARTED") as run:
            output = study_engine_action({"action": "start_practice"}, player=object())
        self.assertEqual(output, "AUTO_REMEDIATION_STARTED")
        run.assert_called_once_with({"remediation_id": queued["remediation_id"]}, player=unittest.mock.ANY, speak=None)

    def test_authorization_and_status(self):
        self.assertEqual(classify_action("study_engine", {"action": "start_remediation"}), "reversible_change")
        self.assertEqual(classify_action("study_engine", {"action": "remediation_status"}), "read_only")
        self.assertEqual(study_engine.status()["remediations"], 0)


if __name__ == "__main__":
    unittest.main()
