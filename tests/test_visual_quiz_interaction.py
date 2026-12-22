import unittest
from unittest.mock import patch

from gui.quiz_answers import resolve_quiz_answer
from core import study_workbench
from actions.study_engine import study_engine_action
from core.authorization import classify_action


class VisualQuizInteractionTests(unittest.TestCase):
    def setUp(self):
        self.options = [
            "Probabilidade de 1/2",
            "Probabilidade de 1/3",
            "Probabilidade de 1/4",
            "Probabilidade de 1/5",
        ]

    def test_letters_and_spoken_alternatives_map_to_indices(self):
        self.assertEqual(resolve_quiz_answer("B", self.options), 1)
        self.assertEqual(resolve_quiz_answer("alternativa C", self.options), 2)
        self.assertEqual(resolve_quiz_answer("opção D", self.options), 3)
        self.assertEqual(resolve_quiz_answer("segunda opção", self.options), 1)
        self.assertEqual(resolve_quiz_answer("4", self.options), 3)

    def test_exact_option_text_maps_without_guessing(self):
        self.assertEqual(resolve_quiz_answer("Probabilidade de 1/3", self.options), 1)

    def test_ambiguous_or_out_of_range_answer_is_rejected(self):
        self.assertIsNone(resolve_quiz_answer("", self.options))
        self.assertIsNone(resolve_quiz_answer("quinta alternativa", self.options))
        self.assertIsNone(resolve_quiz_answer("talvez a segunda ou terceira", self.options))

    def test_voice_action_uses_the_visible_board_and_returns_feedback(self):
        class FakePlayer:
            def __init__(self):
                self.received = None

            def submit_visual_quiz_answer(self, answer):
                self.received = answer
                return {
                    "status": "submitted",
                    "correct": False,
                    "choice": "Probabilidade de 1/3",
                    "answer": "A",
                    "question": "Uma moeda honesta é lançada.",
                    "explanation": "Os dois resultados são equiprováveis.",
                }

        player = FakePlayer()
        output = study_engine_action(
            {"action": "answer_visual_quiz", "answer": "alternativa B"},
            player=player,
        )
        self.assertEqual(player.received, "alternativa B")
        self.assertIn("RESPOSTA FALADA REGISTRADA: incorreta", output)
        self.assertIn("Os dois resultados", output)
        self.assertEqual(
            classify_action("study_engine", {"action": "answer_visual_quiz"}),
            "reversible_change",
        )

    def test_voice_action_does_not_guess_when_no_board_is_connected(self):
        output = study_engine_action(
            {"action": "answer_visual_quiz", "answer": "B"},
            player=None,
        )
        self.assertIn("Não há uma interface holográfica conectada", output)

    def test_spoken_lesson_navigation_supports_next_previous_and_live(self):
        class FakePlayer:
            def __init__(self):
                self.directions = []

            def control_visual_lesson(self, direction):
                self.directions.append(direction)
                if direction == "next":
                    return {"status": "changed", "direction": "next",
                            "index": 3, "total": 7, "caption": "Aplicação prática"}
                if direction == "previous":
                    return {"status": "changed", "direction": "previous",
                            "index": 2, "total": 7, "caption": "Exemplo guiado"}
                return {"status": "live"}

        player = FakePlayer()
        next_output = study_engine_action(
            {"action": "control_visual_lesson", "direction": "next"}, player=player)
        previous_output = study_engine_action(
            {"action": "control_visual_lesson", "direction": "previous"}, player=player)
        live_output = study_engine_action(
            {"action": "control_visual_lesson", "direction": "live"}, player=player)
        self.assertIn("etapa 3/7", next_output)
        self.assertIn("Aplicação prática", next_output)
        self.assertIn("etapa 2/7", previous_output)
        self.assertIn("Retomando a aula ao vivo", live_output)
        self.assertEqual(player.directions, ["next", "previous", "live"])
        self.assertEqual(
            classify_action("study_engine", {"action": "control_visual_lesson"}),
            "read_only",
        )


class AnkiBridgeTests(unittest.TestCase):
    def test_status_is_read_only_and_reports_existing_profile(self):
        def reply(action, params=None):
            return {
                "version": 6,
                "deckNames": ["Vestibular", "Vestibular::Matemática"],
                "modelNames": ["Básico", "Omissão de Palavras"],
                "modelFieldNames": ["Frente", "Verso"],
            }[action]

        with patch.object(study_workbench, "_anki_connect", side_effect=reply) as api:
            result = study_workbench.anki_status("Vestibular::Matemática")
        self.assertTrue(result["connected"])
        self.assertEqual(result["version"], 6)
        self.assertEqual(result["deck_count"], 2)
        self.assertEqual(result["model"], "Básico")
        self.assertTrue(result["basic_fields_ready"])
        self.assertTrue(result["requested_deck_exists"])
        self.assertEqual(
            [call.args[0] for call in api.call_args_list],
            ["version", "deckNames", "modelNames", "modelFieldNames"],
        )
        self.assertEqual(
            classify_action("study_engine", {"action": "anki_status"}),
            "read_only",
        )


if __name__ == "__main__":
    unittest.main()
