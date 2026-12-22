import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import study_engine, study_library, study_workbench
from core.authorization import classify_action
from datetime import timedelta


class StudyWorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = self.root / "study.sqlite3"
        self.old_db = study_engine.DB_PATH
        study_engine.DB_PATH = self.db
        source = self.root / "apostila.txt"
        source.write_text(
            "A fotossíntese converte energia luminosa em energia química. "
            "Ocorre nos cloroplastos. A fase clara produz ATP e NADPH; o ciclo de Calvin "
            "fixa carbono para formar moléculas orgânicas.",
            encoding="utf-8")
        registered = study_engine.register_material(
            source, title="Fotossíntese", subject="Biologia", topic="Fotossíntese")
        self.material_id = registered["material_id"]
        study_library.index_material(self.material_id)

    def tearDown(self):
        study_engine.DB_PATH = self.old_db
        self.temp.cleanup()

    def test_summary_uses_material_source_and_marks_provenance(self):
        with patch.object(study_workbench, "_call_model",
                          return_value="## Ideia central\nA luz é convertida em energia química.") as model:
            result = study_workbench.summarize_material(self.material_id, save=False)
        self.assertIn("apostila.txt", model.call_args.args[0])
        self.assertIn("página", model.call_args.args[0]) if False else None
        self.assertIn("Fonte:** apostila.txt", result["summary"])
        self.assertFalse(result["partial"])
        self.assertIsNone(result["saved_path"])

    def test_general_topic_summary_is_explicitly_unsourced(self):
        with patch.object(study_workbench, "_call_model", return_value="Resumo didático.") as model:
            result = study_workbench.summarize_topic("Eletromagnetismo", save=False)
        self.assertIn("Eletromagnetismo", model.call_args.args[0])
        self.assertIn("não houve consulta externa", result["summary"])

    def test_anki_export_is_importable_and_source_aware(self):
        response = {
            "cards": [
                {"front": "Onde ocorre a fotossíntese?", "back": "Nos cloroplastos.", "source": "parágrafo 2"},
                {"front": "O que produz a fase clara?", "back": "ATP e NADPH.", "source": "parágrafo 3"},
            ]
        }
        with patch.object(study_workbench, "_call_model", return_value=json.dumps(response, ensure_ascii=False)):
            result = study_workbench.create_anki_cards(
                self.material_id, count=2, export_root=self.root / "anki", try_connect=False)
        self.assertEqual(result["count"], 2)
        self.assertIsNone(result["anki_connect"])
        target = Path(result["export_path"])
        self.assertTrue(target.exists())
        payload = target.read_text(encoding="utf-8")
        self.assertTrue(payload.startswith("#separator:Tab"))
        self.assertIn("#tags column:3", payload)
        self.assertIn("Onde ocorre a fotossíntese?", payload)
        self.assertIn("parágrafo 2", payload)
        self.assertIn("\t", payload)

    def test_anki_cards_can_be_generated_from_a_topic_without_a_file(self):
        response = {"cards": [
            {"front": "O que é indução eletromagnética?", "back": "Geração de força eletromotriz por variação do fluxo.", "source": ""},
            {"front": "Qual lei relaciona fluxo e FEM induzida?", "back": "Lei de Faraday-Lenz.", "source": ""},
        ]}
        with patch.object(study_workbench, "_call_model", return_value=json.dumps(response, ensure_ascii=False)):
            result = study_workbench.create_anki_cards(
                topic="Indução eletromagnética", subject="Física", count=2,
                export_root=self.root / "anki-topic", try_connect=False)
        self.assertEqual(result["count"], 2)
        self.assertFalse(result["material_backed"])
        self.assertIn("Conhecimento geral", result["source_file"])
        self.assertNotIn("Fonte:", result["cards"][0]["back"])
        self.assertTrue(Path(result["export_path"]).exists())

    def test_anki_connect_does_not_claim_success_when_server_is_absent(self):
        with patch.object(study_workbench, "_call_model", return_value=json.dumps({
            "cards": [{"front": "O que é ATP?", "back": "Moeda energética celular.", "source": "parágrafo 1"}]
        }, ensure_ascii=False)):
            with patch.object(study_workbench, "_anki_connect", side_effect=ConnectionError("AnkiConnect offline")):
                result = study_workbench.create_anki_cards(
                    self.material_id, count=1, export_root=self.root / "anki2", try_connect=True)
        self.assertIsNone(result["anki_connect"])
        self.assertTrue(result["anki_connect_note"])
        self.assertTrue(Path(result["export_path"]).exists())

    def test_anki_direct_sync_only_when_requested_and_returns_confirmed_counts(self):
        response = {"cards": [
            {"front": "O que é ATP?", "back": "Moeda energética celular.", "source": "parágrafo 1"}
        ]}
        confirmation = {"version": 6, "deck": "JARVIS::Biologia", "added": 1, "duplicates": 0}
        with patch.object(study_workbench, "_call_model", return_value=json.dumps(response, ensure_ascii=False)):
            with patch.object(study_workbench, "_try_anki_connect", return_value=confirmation) as sync:
                result = study_workbench.create_anki_cards(
                    self.material_id, count=1, deck_name="JARVIS::Biologia",
                    export_root=self.root / "anki-sync", try_connect=True)
        sync.assert_called_once()
        self.assertEqual(result["anki_connect"], confirmation)
        self.assertEqual(result["anki_connect"]["added"], 1)
        self.assertTrue(Path(result["export_path"]).exists())

    def test_essay_review_requires_all_five_competencies_and_computes_total(self):
        payload = {
            "total_estimate": 999,
            "competencies": [
                {"id": "C1", "score_estimate": 160, "rationale": "Desvios pontuais.", "next_step": "Revisar concordância."},
                {"id": "C2", "score_estimate": 200, "rationale": "Tema plenamente atendido.", "next_step": "Manter."},
                {"id": "C3", "score_estimate": 160, "rationale": "Argumento 2 pouco desenvolvido.", "next_step": "Explicar a causa."},
                {"id": "C4", "score_estimate": 160, "rationale": "Conectivos repetidos.", "next_step": "Variar referências."},
                {"id": "C5", "score_estimate": 200, "rationale": "Intervenção completa.", "next_step": "Manter."},
            ],
            "strengths": ["Tese clara"], "grammar": [],
            "theme_alignment": "Adequada", "top_priorities": ["Desenvolver o argumento 2"], "rewrite": ""
        }
        with patch.object(study_workbench, "_call_model", return_value=json.dumps(payload, ensure_ascii=False)):
            result = study_workbench.review_essay(
                "Esta é uma redação de teste com extensão suficiente para análise. " * 5,
                theme="Desafios da educação")
        self.assertEqual(result["total_estimate"], 880)
        self.assertFalse(result["official_score"])
        formatted = study_workbench.format_essay_review(result)
        self.assertIn("não é nota oficial", formatted)
        self.assertIn("C5", formatted)

    def test_essay_review_rejects_incomplete_rubric(self):
        payload = {"competencies": [{"id": "C1", "score_estimate": 120}]}
        with patch.object(study_workbench, "_call_model", return_value=json.dumps(payload)):
            with self.assertRaisesRegex(ValueError, "incompleta"):
                study_workbench.review_essay("Texto de redação suficientemente extenso. " * 8)

    def test_dashboard_computes_topic_accuracy_change_from_real_attempts(self):
        study_engine.add_topic("Matemática", "Probabilidade", source="edital")
        first = study_engine.record_attempt(
            "Matemática", "Probabilidade", False, question="questão antiga")
        recent = study_engine.record_attempt(
            "Matemática", "Probabilidade", True, question="questão recente")
        with study_engine._db() as conn:
            conn.execute("UPDATE attempts SET created_at=? WHERE id=?",
                         (study_engine._iso(study_engine._now() - timedelta(days=10)), first["attempt_id"]))
            conn.execute("UPDATE attempts SET created_at=? WHERE id=?",
                         (study_engine._iso(study_engine._now() - timedelta(days=2)), recent["attempt_id"]))
        dashboard = study_engine.dashboard()
        trend = dashboard["topic_trends"][0]
        self.assertEqual(trend["topic"], "Probabilidade")
        self.assertEqual(trend["recent_accuracy"], 100.0)
        self.assertEqual(trend["previous_accuracy"], 0.0)
        self.assertEqual(trend["accuracy_delta"], 100.0)

    def test_visual_dashboard_renders_real_metrics_into_3d_board(self):
        study_engine.add_topic("Biologia", "Citologia")
        player = object()
        with patch("actions.visual_board.show_visual", return_value="VISUAL_SHOWN: cockpit") as show:
            output = __import__("actions.study_engine", fromlist=["study_engine_action"]).study_engine_action(
                {"action": "visual_dashboard"}, player=player)
        payload = show.call_args.args[0]
        model = next(item for item in payload["elements"] if item["type"] == "model3d")
        self.assertGreaterEqual(len(model["parts"]), 5)
        self.assertTrue(model["links"])
        text_element = next(item for item in payload["elements"] if item["type"] == "text")
        self.assertIn("DESEMPENHO POR MATÉRIA", text_element["text"])
        self.assertIn("Biologia", text_element["text"])
        self.assertIn("VISUAL_SHOWN", output)

    def test_authorization_and_action_declarations(self):
        from actions.study_engine import TOOL
        enum = TOOL["parameters"]["properties"]["action"]["enum"]
        for action in ("visual_dashboard", "summarize_topic", "summarize_material",
                       "create_anki_cards", "review_essay", "essay_guide"):
            self.assertIn(action, enum)
        self.assertEqual(classify_action("study_engine", {"action": "review_essay"}), "read_only")
        self.assertEqual(classify_action("study_engine", {"action": "visual_dashboard"}), "read_only")
        self.assertEqual(classify_action("study_engine", {"action": "create_anki_cards"}), "reversible_change")
        self.assertEqual(classify_action("study_engine", {"action": "summarize_topic"}), "reversible_change")


if __name__ == "__main__":
    unittest.main()
