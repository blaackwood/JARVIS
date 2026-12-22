import unittest

from visual_novo.hud_text import clean_display_text


class HudAnswerCleaningTests(unittest.TestCase):
    def test_removes_paragraph_locator_from_answer(self):
        self.assertEqual(
            clean_display_text("O que é ATP?\n\nMoeda energética celular. · parágrafo 1"),
            "O que é ATP?\n\nMoeda energética celular.",
        )

    def test_removes_other_extraction_locators(self):
        self.assertEqual(clean_display_text("Resposta · página 4"), "Resposta")
        self.assertEqual(clean_display_text("Resposta — slide 2"), "Resposta")

    def test_preserves_normal_text_and_non_trailing_mentions(self):
        text = "O primeiro parágrafo explica o conceito.\nA ATP é uma molécula celular."
        self.assertEqual(clean_display_text(text), text)

    def test_preserves_plain_answer_and_line_breaks(self):
        text = "Definição\n\nA energia fica armazenada em ligações químicas."
        self.assertEqual(clean_display_text(text), text)


if __name__ == "__main__":
    unittest.main()
