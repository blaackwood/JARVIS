"""Local, source-preserving text index for the user's Study Library.

No network, model calls, code execution, OCR guesses, or question-bank copies.
"""
from __future__ import annotations

import csv
import hashlib
import io
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from core import study_engine

_MAX_ARCHIVE_UNCOMPRESSED = 120 * 1024 * 1024
_MAX_ARCHIVE_FILES = 10000
_MAX_XML_BYTES = 20 * 1024 * 1024
_MAX_EXTRACTED_CHARS = 2_000_000
_MAX_CHUNKS = 2500
_CHUNK_CHARS = 1400
_CHUNK_OVERLAP = 180


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _registered_material(material_id, db_path=None):
    with study_engine._db(db_path) as conn:
        row = conn.execute(
            """SELECT m.*,s.name AS subject,t.name AS topic
               FROM study_materials m
               LEFT JOIN subjects s ON s.id=m.subject_id
               LEFT JOIN topics t ON t.id=m.topic_id
               WHERE m.id=?""", (int(material_id),)
        ).fetchone()
    if not row:
        raise ValueError("Material não encontrado na Biblioteca de Estudos.")
    item = dict(row)
    raw = Path(item["path"]).expanduser()
    if raw.is_symlink():
        raise ValueError("O material agora aponta para um link simbólico; indexação recusada.")
    path = raw.resolve(strict=True)
    if not path.is_file() or str(path) != item["path"]:
        raise ValueError("O caminho registrado não corresponde mais ao arquivo original.")
    stat = path.stat()
    if stat.st_size != int(item["size_bytes"]) or stat.st_size <= 0 or stat.st_size > 50 * 1024 * 1024:
        raise ValueError("O arquivo mudou de tamanho desde o cadastro; cadastre-o novamente.")
    if _sha256(path) != item["sha256"]:
        raise ValueError("O conteúdo mudou desde o cadastro; cadastre novamente antes de indexar.")
    return item, path


def _read_text(path):
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1", errors="replace")


def _zip_open(path):
    archive = zipfile.ZipFile(path, "r")
    infos = archive.infolist()
    if len(infos) > _MAX_ARCHIVE_FILES:
        archive.close()
        raise ValueError("Arquivo Office recusado: quantidade excessiva de itens compactados.")
    total = sum(info.file_size for info in infos)
    if total > _MAX_ARCHIVE_UNCOMPRESSED:
        archive.close()
        raise ValueError("Arquivo Office recusado: conteúdo descompactado excede o limite de segurança.")
    for info in infos:
        if info.file_size > _MAX_XML_BYTES or (info.compress_size and info.file_size / info.compress_size > 500):
            archive.close()
            raise ValueError("Arquivo Office recusado: item interno excede os limites de segurança.")
    return archive


def _xml(archive, name):
    try:
        info = archive.getinfo(name)
    except KeyError:
        return None
    if info.file_size > _MAX_XML_BYTES:
        raise ValueError("Seção interna muito grande para indexação segura.")
    return ET.fromstring(archive.read(name))


def _extract_docx(path):
    segments = []
    with _zip_open(path) as archive:
        root = _xml(archive, "word/document.xml")
        if root is None:
            return segments
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        for index, paragraph in enumerate(root.iter(ns + "p"), 1):
            value = "".join(node.text or "" for node in paragraph.iter(ns + "t")).strip()
            if value:
                segments.append(("parágrafo " + str(index), value))
    return segments


def _extract_pptx(path):
    segments = []
    with _zip_open(path) as archive:
        names = [name for name in archive.namelist()
                 if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)]
        names.sort(key=lambda value: int(re.search(r"slide(\d+)", value).group(1)))
        ns = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
        for name in names:
            slide_number = int(re.search(r"slide(\d+)", name).group(1))
            root = _xml(archive, name)
            paragraphs = []
            if root is not None:
                for paragraph in root.iter(ns + "p"):
                    text = "".join(node.text or "" for node in paragraph.iter(ns + "t")).strip()
                    if text:
                        paragraphs.append(text)
            if paragraphs:
                segments.append(("slide " + str(slide_number), "\n".join(paragraphs)))
    return segments


def _extract_xlsx(path):
    segments = []
    with _zip_open(path) as archive:
        shared = []
        shared_root = _xml(archive, "xl/sharedStrings.xml")
        if shared_root is not None:
            ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
            for item in shared_root.iter(ns + "si"):
                shared.append("".join(node.text or "" for node in item.iter(ns + "t")))
        workbook = _xml(archive, "xl/workbook.xml")
        relationships = _xml(archive, "xl/_rels/workbook.xml.rels")
        rel_targets = {}
        if relationships is not None:
            for relation in relationships:
                rel_targets[relation.attrib.get("Id")] = relation.attrib.get("Target", "")
        sheet_names = {}
        if workbook is not None:
            ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
            rel_ns = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
            for sheet in workbook.iter(ns + "sheet"):
                rid = sheet.attrib.get(rel_ns + "id")
                target = rel_targets.get(rid, "")
                if target:
                    full = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("xl", target))
                    sheet_names[full] = sheet.attrib.get("name") or "Planilha"
        sheet_paths = [name for name in archive.namelist()
                       if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name)]
        sheet_paths.sort(key=lambda value: int(re.search(r"sheet(\d+)", value).group(1)))
        ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        for sheet_number, name in enumerate(sheet_paths, 1):
            root = _xml(archive, name)
            if root is None:
                continue
            title = sheet_names.get(name, "Planilha " + str(sheet_number))
            rows = []
            for row in root.iter(ns + "row"):
                cells = []
                for cell in row:
                    if cell.tag != ns + "c":
                        continue
                    cell_type = cell.attrib.get("t", "")
                    coord = cell.attrib.get("r", "")
                    value_node = cell.find(ns + "v")
                    value = value_node.text if value_node is not None else ""
                    if cell_type == "s" and value:
                        try:
                            value = shared[int(value)]
                        except (ValueError, IndexError):
                            value = ""
                    elif cell_type == "inlineStr":
                        value = "".join(node.text or "" for node in cell.iter(ns + "t"))
                    if value not in (None, ""):
                        cells.append((coord + ": " if coord else "") + str(value))
                if cells:
                    rows.append(" | ".join(cells))
            if rows:
                segments.append(("planilha " + title, "\n".join(rows)))
    return segments


def _extract_csv(path):
    raw = _read_text(path)
    sample = raw[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = []
    for index, row in enumerate(csv.reader(io.StringIO(raw), dialect), 1):
        fields = [str(value).strip() for value in row]
        if any(fields):
            rows.append("linha " + str(index) + ": " + " | ".join(fields))
        if sum(len(value) for value in rows) >= _MAX_EXTRACTED_CHARS:
            break
    return [("CSV", "\n".join(rows))] if rows else []


def _extract_pdf(path):
    segments = []
    try:
        import pypdfium2 as pdfium
        document = pdfium.PdfDocument(str(path))
        try:
            page_count = min(len(document), 1000)
            for index in range(page_count):
                page = document[index]
                text_page = page.get_textpage()
                try:
                    value = text_page.get_text_range() or ""
                finally:
                    text_page.close()
                    page.close()
                if value.strip():
                    segments.append(("página " + str(index + 1), value))
        finally:
            document.close()
    except ImportError:
        try:
            from pdfminer.high_level import extract_text
            value = extract_text(str(path), maxpages=1000) or ""
            if value.strip():
                for index, page_text in enumerate(value.split("\f"), 1):
                    if page_text.strip():
                        segments.append(("página " + str(index), page_text))
        except ImportError:
            raise ValueError("O leitor PDF não está disponível no ambiente do JARVIS.")
    if not segments:
        raise ValueError("Nenhum texto selecionável foi encontrado. O PDF pode ser digitalizado; use OCR no Processador de Arquivos e indexe o TXT resultante.")
    return segments


def _extract_segments(path, file_type):
    if file_type in {"txt", "md"}:
        text = _read_text(path)
        return [("documento", text)] if text.strip() else []
    if file_type == "csv":
        return _extract_csv(path)
    if file_type == "docx":
        return _extract_docx(path)
    if file_type == "pptx":
        return _extract_pptx(path)
    if file_type == "xlsx":
        return _extract_xlsx(path)
    if file_type == "pdf":
        return _extract_pdf(path)
    if file_type in {"png", "jpg", "jpeg", "webp"}:
        raise ValueError("Imagens ainda não são indexadas automaticamente. Use OCR/extração no Processador de Arquivos e cadastre o texto resultante.")
    raise ValueError("Este tipo de arquivo não possui extração textual habilitada.")


def _make_chunks(segments):
    chunks = []
    total_chars = 0
    for location, text in segments:
        text = re.sub(r"[\t\r ]+", " ", str(text or ""))
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        if not text:
            continue
        available = _MAX_EXTRACTED_CHARS - total_chars
        if available <= 0:
            break
        text = text[:available]
        start = 0
        while start < len(text) and len(chunks) < _MAX_CHUNKS:
            end = min(len(text), start + _CHUNK_CHARS)
            if end < len(text):
                boundary = text.rfind(" ", start + int(_CHUNK_CHARS * 0.65), end)
                if boundary > start:
                    end = boundary
            piece = text[start:end].strip()
            if piece:
                chunks.append({"location": location[:100], "body": piece})
                total_chars += len(piece)
            if end >= len(text):
                break
            start = max(start + 1, end - _CHUNK_OVERLAP)
    return chunks


def index_material(material_id, db_path=None):
    """Extract and index one registered file after rechecking its original SHA-256."""
    item, path = _registered_material(material_id, db_path)
    segments = _extract_segments(path, item["file_type"].lower())
    chunks = _make_chunks(segments)
    if not chunks:
        raise ValueError("O arquivo não contém texto útil para indexação.")
    with study_engine._db(db_path) as conn:
        old_ids = [row[0] for row in conn.execute(
            "SELECT id FROM study_material_chunks WHERE material_id=?", (int(material_id),)
        ).fetchall()]
        for chunk_id in old_ids:
            conn.execute("DELETE FROM study_material_fts WHERE rowid=?", (chunk_id,))
        conn.execute("DELETE FROM study_material_chunks WHERE material_id=?", (int(material_id),))
        for index, chunk in enumerate(chunks, 1):
            cur = conn.execute(
                """INSERT INTO study_material_chunks(material_id,chunk_index,location,body,created_at)
                   VALUES(?,?,?,?,?)""",
                (int(material_id), index, chunk["location"], chunk["body"], study_engine._iso()),
            )
            conn.execute(
                "INSERT INTO study_material_fts(rowid,material_id,title,location,body) VALUES(?,?,?,?,?)",
                (cur.lastrowid, int(material_id), item["title"], chunk["location"], chunk["body"]),
            )
    return {"material_id": int(material_id), "title": item["title"],
            "chunks": len(chunks), "characters": sum(len(x["body"]) for x in chunks),
            "sha256": item["sha256"], "review_status": item["review_status"]}


def search_library(query, subject=None, limit=6, db_path=None):
    """Search only indexed local materials and return excerpts with precise provenance."""
    query = " ".join(str(query or "").split())[:500]
    terms = []
    for term in re.findall(r"[\wÀ-ÖØ-öø-ÿ]{2,}", query, flags=re.UNICODE):
        key = term.casefold()
        if key not in terms:
            terms.append(key)
        if len(terms) >= 12:
            break
    if not terms:
        raise ValueError("Informe pelo menos uma palavra de busca.")
    match = " OR ".join('"' + term.replace('"', '') + '"' for term in terms)
    limit = max(1, min(12, int(limit)))
    sql = """SELECT m.id AS material_id,m.title,m.file_name,m.file_type,m.review_status,
                    m.source,m.sha256,c.location,
                    snippet(study_material_fts,3,'[',']','…',22) AS excerpt,
                    bm25(study_material_fts) AS score
             FROM study_material_fts
             JOIN study_material_chunks c ON c.id=study_material_fts.rowid
             JOIN study_materials m ON m.id=c.material_id
             LEFT JOIN subjects s ON s.id=m.subject_id
             WHERE study_material_fts MATCH ?"""
    args = [match]
    if subject:
        sql += " AND s.name=? COLLATE NOCASE"
        args.append(str(subject).strip())
    sql += " ORDER BY score LIMIT ?"
    args.append(limit)
    with study_engine._db(db_path) as conn:
        rows = [dict(row) for row in conn.execute(sql, args).fetchall()]
    for row in rows:
        row["citation"] = "{0} — {1}".format(row["file_name"], row["location"])
        row["verification_note"] = (
            "material marcado pelo usuário como verificado"
            if row["review_status"] == "verified_by_user"
            else "referência não verificada pelo usuário"
        )
    return {"query": query, "count": len(rows), "results": rows}


def material_index_status(material_id=None, db_path=None):
    sql = """SELECT m.id,m.title,m.file_name,m.file_type,
                    COUNT(c.id) AS indexed_chunks
             FROM study_materials m
             LEFT JOIN study_material_chunks c ON c.material_id=m.id"""
    args = []
    if material_id is not None:
        sql += " WHERE m.id=?"
        args.append(int(material_id))
    sql += " GROUP BY m.id ORDER BY m.created_at DESC,m.id DESC"
    with study_engine._db(db_path) as conn:
        return [dict(row) for row in conn.execute(sql, args).fetchall()]
