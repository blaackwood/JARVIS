"""Regression tests for the local JARVIS Study Engine (python -m unittest)."""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from core import study_engine
from core.authorization import classify_action


class StudyEngineTests(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".sqlite3")
        os.close(fd)
        os.unlink(self.path)

    def tearDown(self):
        for suffix in ("", "-wal", "-shm"):
            try:
                os.unlink(self.path + suffix)
            except OSError:
                pass

    def test_topics_are_idempotent(self):
        first = study_engine.add_topic("Matemática", "Porcentagem", db_path=self.path)
        second = study_engine.add_topic("Matemática", "Porcentagem", db_path=self.path)
        self.assertEqual(first["topic_id"], second["topic_id"])
        self.assertEqual(len(study_engine.list_topics(db_path=self.path)), 1)

    def test_syllabus_import_is_bounded_and_deduplicated(self):
        result = study_engine.import_topics(
            "Física", "1. Cinemática\n- Dinâmica\nCinemática; Termologia", "Edital", db_path=self.path)
        self.assertEqual(result["added_count"], 3)
        again = study_engine.import_topics(
            "Física", "Cinemática; Óptica", "Edital", db_path=self.path)
        self.assertEqual(again["added_count"], 1)
        self.assertEqual(again["existing_count"], 1)
        self.assertEqual(len(study_engine.list_topics("Física", db_path=self.path)), 4)

    def test_attempts_update_mastery_and_revision(self):
        result = study_engine.record_attempt(
            "Matemática", "Regra de três", False, confidence=2,
            error_type="interpretation", db_path=self.path)
        self.assertFalse(result["correct"])
        self.assertEqual(result["review_interval_days"], 1.0)
        result = study_engine.record_attempt(
            "Matemática", "Regra de três", True, confidence=4, db_path=self.path)
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["correct_total"], 1)
        self.assertGreaterEqual(result["mastery"], 0)
        self.assertLessEqual(result["mastery"], 100)

    def test_next_practice_selects_untested_curriculum_topic(self):
        study_engine.add_topic("Química", "Ligações químicas", db_path=self.path)
        target = study_engine.next_practice(db_path=self.path)
        self.assertEqual(target["subject"], "Química")
        self.assertEqual(target["topic"], "Ligações químicas")
        self.assertEqual(target["reason"], "assunto cadastrado ainda sem diagnóstico")
        self.assertEqual(target["difficulty"], 2)

    def test_completed_review_is_auditable_and_rescheduled(self):
        topic = study_engine.add_topic("Biologia", "Citologia", db_path=self.path)
        attempt = study_engine.record_attempt(
            "Biologia", "Citologia", False, db_path=self.path)
        result = study_engine.record_review(topic["topic_id"], 5, db_path=self.path)
        self.assertEqual(result["quality"], 5)
        self.assertGreaterEqual(result["interval_days"], 1)
        dashboard = study_engine.dashboard(db_path=self.path)
        self.assertEqual(dashboard["reviews_today"], 1)

    def test_session_lifecycle(self):
        session = study_engine.start_session(
            "História", "Brasil Colônia", "Revisar período colonial", 40,
            db_path=self.path)
        ended = study_engine.finish_session(
            session["session_id"], 35, "Revisão e questões", db_path=self.path)
        self.assertEqual(ended["actual_minutes"], 35)
        with self.assertRaises(ValueError):
            study_engine.finish_session(session["session_id"], 35, db_path=self.path)

    def test_authorization_classification(self):
        self.assertEqual(classify_action("study_engine", {"action": "dashboard"}), "read_only")
        self.assertEqual(classify_action("study_engine", {"action": "record_attempt"}), "reversible_change")
        self.assertEqual(classify_action("study_engine", {"action": "import_topics"}), "reversible_change")
        self.assertEqual(classify_action("study_engine", {"action": "register_material"}), "reversible_change")
        self.assertEqual(classify_action("study_engine", {"action": "list_materials"}), "read_only")
        self.assertEqual(classify_action("study_engine", {"action": "unknown"}), "unknown_high_impact")

    def test_material_library_registers_hash_and_keeps_reference_status(self):
        with tempfile.TemporaryDirectory() as folder:
            file_path = Path(folder) / "apostila.pdf"
            file_path.write_bytes(b"%PDF-1.4\\nconteudo de teste")
            result = study_engine.register_material(
                file_path, subject="Matemática", topic="Funções",
                source="Upload do usuário", db_path=self.path)
            self.assertEqual(result["review_status"], "reference_only")
            self.assertEqual(result["subject"], "Matemática")
            rows = study_engine.list_materials("Matemática", db_path=self.path)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["file_name"], "apostila.pdf")
            self.assertEqual(len(rows[0]["sha256"]), 64)
            self.assertEqual(study_engine.status(self.path)["materials"], 1)

    def test_material_library_rejects_symlinks_and_unsupported_files(self):
        with tempfile.TemporaryDirectory() as folder:
            original = Path(folder) / "notes.txt"
            original.write_text("conteúdo")
            link = Path(folder) / "linked.txt"
            link.symlink_to(original)
            with self.assertRaises(ValueError):
                study_engine.register_material(link, db_path=self.path)
            bad = Path(folder) / "binary.exe"
            bad.write_bytes(b"not allowed")
            with self.assertRaises(ValueError):
                study_engine.register_material(bad, db_path=self.path)

    def test_database_integrity(self):
        study_engine.add_topic("Português", "Interpretação", db_path=self.path)
        self.assertEqual(study_engine.status(self.path)["integrity"], "ok")

    def test_visual_quiz_records_only_verified_tagged_answers(self):
        old_path = study_engine.DB_PATH
        try:
            study_engine.DB_PATH = Path(self.path)
            ignored = study_engine.record_visual_quiz({
                "correct": True, "question": "Q sem metadados"
            })
            self.assertFalse(ignored["recorded"])
            result = study_engine.record_visual_quiz({
                "subject": "Matemática", "topic": "Porcentagem",
                "correct": True, "difficulty": 4, "question": "Q1",
                "source": "Aula holográfica"
            })
            self.assertTrue(result["recorded"])
            self.assertEqual(result["attempts"], 1)
            with sqlite3.connect(self.path) as conn:
                confidence = conn.execute("SELECT confidence FROM attempts").fetchone()[0]
            self.assertIsNone(confidence)
        finally:
            study_engine.DB_PATH = old_path

    def test_lesson_compiler_appends_final_interactive_quiz(self):
        from core.lesson_layout import compile_lesson
        lesson = compile_lesson({
            "title": "Ciclo da água", "archetype": "cycle",
            "beats": [
                {"say": "A água evapora.", "add": [{"id": "water", "label": "Água", "role": "flow", "place": "center"}]},
                {"say": "O vapor condensa.", "add": [{"id": "cloud", "label": "Nuvem", "role": "body", "place": "above", "of": "water"}]},
                {"say": "A chuva devolve a água.", "add": [{"id": "rain", "label": "Chuva", "role": "flow", "place": "below", "of": "cloud"}]},
            ],
            "quiz": {"question": "Qual processo forma as nuvens?", "options": [
                "Evaporação", "Condensação", "Infiltração", "Combustão"],
                "answer": "B", "explanation": "O vapor esfria e se condensa.",
                "study_subject": "Ciências", "study_topic": "Ciclo da água",
                "study_difficulty": 2}
        })
        self.assertIsNotNone(lesson)
        quizzes = [e for b in lesson["beats"] for e in b["elements"] if e["type"] == "quiz"]
        self.assertEqual(len(quizzes), 1)
        self.assertEqual(quizzes[0]["study_subject"], "Ciências")
        self.assertEqual(quizzes[0]["study_topic"], "Ciclo da água")

    def test_visual_quiz_metadata_survives_normalization(self):
        from core.visual_board import normalize_visual_payload
        payload = normalize_visual_payload({"title": "Teste", "elements": [{
            "type": "quiz", "title": "Questão", "text": "Quanto é 2+2?",
            "options": ["3", "4"], "answer": "B",
            "study_subject": "Matemática", "study_topic": "Aritmética",
            "study_source": "Aula", "study_difficulty": 2
        }]})
        quiz = payload["elements"][0]
        self.assertEqual(quiz["study_subject"], "Matemática")
        self.assertEqual(quiz["study_topic"], "Aritmética")
        self.assertEqual(quiz["study_difficulty"], 2)


if __name__ == "__main__":
    unittest.main()
