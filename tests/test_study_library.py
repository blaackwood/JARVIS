import tempfile
import unittest
import zipfile
from pathlib import Path

from core import study_engine, study_library
from core.authorization import classify_action
from actions.study_engine import TOOL


class StudyLibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = self.root / "study.sqlite3"

    def tearDown(self):
        self.temp.cleanup()

    def _register(self, filename, data, subject="Biologia"):
        path = self.root / filename
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        result = study_engine.register_material(
            path, subject=subject, source="material de teste", db_path=self.db)
        return result["material_id"], path

    def test_text_index_is_searchable_and_returns_exact_source(self):
        material_id, _ = self._register(
            "biologia.md",
            "# Respiração celular\nAs mitocôndrias produzem ATP durante a respiração celular. "
            "A membrana interna forma cristas e abriga a cadeia transportadora de elétrons.")
        status = study_library.search_library("mitocôndrias ATP", db_path=self.db)
        self.assertEqual(status["count"], 0)

        indexed = study_library.index_material(material_id, db_path=self.db)
        self.assertGreater(indexed["chunks"], 0)
        found = study_library.search_library("mitocôndrias ATP", db_path=self.db)
        self.assertEqual(found["count"], 1)
        row = found["results"][0]
        self.assertEqual(row["file_name"], "biologia.md")
        self.assertEqual(row["location"], "documento")
        self.assertIn("biologia.md — documento", row["citation"])
        self.assertIn("referência não verificada", row["verification_note"])
        self.assertTrue(row["excerpt"])

    def test_index_rejects_a_file_changed_after_registration(self):
        material_id, path = self._register("anotacoes.txt", "Primeiro conteúdo sobre citologia.")
        path.write_text("Conteúdo substituído depois do cadastro.", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "mudou"):
            study_library.index_material(material_id, db_path=self.db)
        self.assertEqual(study_library.material_index_status(material_id, self.db)[0]["indexed_chunks"], 0)

    def test_image_material_is_not_silently_treated_as_text(self):
        material_id, _ = self._register("figura.png", b"\x89PNG\r\n\x1a\nconteudo", subject="")
        with self.assertRaisesRegex(ValueError, "OCR"):
            study_library.index_material(material_id, db_path=self.db)

    def test_docx_pptx_and_xlsx_extract_text(self):
        docx_path = self.root / "aula.docx"
        with zipfile.ZipFile(docx_path, "w") as archive:
            archive.writestr(
                "word/document.xml",
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body><w:p><w:r><w:t>DNA armazena informação genética</w:t></w:r></w:p></w:body></w:document>')
        docx_id = study_engine.register_material(docx_path, subject="Biologia", db_path=self.db)["material_id"]

        pptx_path = self.root / "aula.pptx"
        with zipfile.ZipFile(pptx_path, "w") as archive:
            archive.writestr(
                "ppt/slides/slide1.xml",
                '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                '<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>Seleção natural e adaptação</a:t>'
                '</a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>')
        pptx_id = study_engine.register_material(pptx_path, subject="Biologia", db_path=self.db)["material_id"]

        xlsx_path = self.root / "dados.xlsx"
        with zipfile.ZipFile(xlsx_path, "w") as archive:
            archive.writestr(
                "xl/workbook.xml",
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                '<sheets><sheet name="Experimento" sheetId="1" r:id="rId1"/></sheets></workbook>')
            archive.writestr(
                "xl/_rels/workbook.xml.rels",
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Target="worksheets/sheet1.xml" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/>'
                '</Relationships>')
            archive.writestr(
                "xl/worksheets/sheet1.xml",
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                '<sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>Taxa fotossintética</t></is></c>'
                '<c r="B1"><v>3.6</v></c></row></sheetData></worksheet>')
        xlsx_id = study_engine.register_material(xlsx_path, subject="Biologia", db_path=self.db)["material_id"]

        for material_id in (docx_id, pptx_id, xlsx_id):
            self.assertGreater(study_library.index_material(material_id, db_path=self.db)["chunks"], 0)

        self.assertGreater(study_library.search_library("informação genética", db_path=self.db)["count"], 0)
        self.assertGreater(study_library.search_library("seleção natural", db_path=self.db)["count"], 0)
        self.assertGreater(study_library.search_library("fotossintética 3.6", db_path=self.db)["count"], 0)

    def test_actions_are_registered_with_safe_authorization(self):
        enum = TOOL["parameters"]["properties"]["action"]["enum"]
        self.assertIn("index_material", enum)
        self.assertIn("search_library", enum)
        self.assertEqual(classify_action("study_engine", {"action": "search_library"}), "read_only")
        self.assertEqual(classify_action("study_engine", {"action": "index_material"}), "reversible_change")

    def test_action_handler_indexes_searches_and_lists_library(self):
        old_db = study_engine.DB_PATH
        try:
            study_engine.DB_PATH = self.db
            path = self.root / "historia.txt"
            path.write_text("A Revolução Industrial transformou a produção e a urbanização.", encoding="utf-8")
            registered = study_engine.register_material(
                path, title="Revolução Industrial", subject="História")
            indexed = __import__("actions.study_engine", fromlist=["study_engine_action"]).study_engine_action(
                {"action": "index_material", "material_id": registered["material_id"]})
            self.assertIn("INDEXAÇÃO CONCLUÍDA", indexed)
            searched = __import__("actions.study_engine", fromlist=["study_engine_action"]).study_engine_action(
                {"action": "search_library", "query": "Revolução Industrial"})
            self.assertIn("historia.txt", searched)
            self.assertIn("documento", searched)
            listed = __import__("actions.study_engine", fromlist=["study_engine_action"]).study_engine_action(
                {"action": "list_materials"})
            self.assertIn("Revolução Industrial", listed)
            self.assertIn("trechos indexados", listed)
        finally:
            study_engine.DB_PATH = old_db

    def test_subject_filter_and_status(self):
        bio_id, _ = self._register("bio.txt", "Mitocôndria e ATP.")
        phys_id, _ = self._register("fisica.txt", "Velocidade média e aceleração.", subject="Física")
        study_library.index_material(bio_id, db_path=self.db)
        study_library.index_material(phys_id, db_path=self.db)
        self.assertEqual(study_library.search_library("ATP", subject="Biologia", db_path=self.db)["count"], 1)
        self.assertEqual(study_library.search_library("ATP", subject="Física", db_path=self.db)["count"], 0)
        self.assertEqual(len(study_library.material_index_status(db_path=self.db)), 2)
        status = study_engine.status(self.db)
        self.assertEqual(status["indexed_materials"], 2)
        self.assertGreaterEqual(status["material_chunks"], 2)


if __name__ == "__main__":
    unittest.main()
