"""Read-only question retrieval from the user's public Rank Estudos catalog.

The question bank remains hosted by Rank Estudos. This module keeps only a short-lived
in-memory cache; it never copies the bank into JARVIS's persistent Study Engine DB.
"""
from __future__ import annotations

import json
import re
import threading
import time
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

CATALOG_URL = "https://rankestudos.netlify.app/training/vestibular-questions.json"
TRUSTED_HOST = "rankestudos.netlify.app"
MAX_BYTES = 25 * 1024 * 1024
CACHE_TTL = 15 * 60
STALE_TTL = 24 * 60 * 60
_LOCK = threading.RLock()
_CACHE = {"data": None, "etag": "", "fetched_at": 0.0}
_BY_ID = {}


def _norm(value):
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def _trusted_url(url):
    parsed = urlparse(url)
    return parsed.scheme == "https" and parsed.hostname == TRUSTED_HOST


def _load_catalog(force=False):
    now = time.time()
    with _LOCK:
        data = _CACHE["data"]
        age = now - _CACHE["fetched_at"] if data is not None else float("inf")
        if data is not None and age < CACHE_TTL and not force:
            return data, False, age

        headers = {"Accept": "application/json", "User-Agent": "JARVIS-Study/1.0"}
        if data is not None and _CACHE["etag"]:
            headers["If-None-Match"] = _CACHE["etag"]
        req = Request(CATALOG_URL, headers=headers, method="GET")
        try:
            with urlopen(req, timeout=20) as response:
                final_url = response.geturl()
                if not _trusted_url(final_url):
                    raise ValueError("O catálogo redirecionou para um domínio não autorizado.")
                raw = response.read(MAX_BYTES + 1)
                if len(raw) > MAX_BYTES:
                    raise ValueError("O catálogo excede o limite de tamanho permitido.")
                parsed = json.loads(raw.decode("utf-8"))
                if not isinstance(parsed, dict) or not isinstance(parsed.get("questions"), list):
                    raise ValueError("Formato inesperado do catálogo do Rank Estudos.")
                if len(parsed["questions"]) > 10000:
                    raise ValueError("Quantidade de questões fora do limite de segurança.")
                by_id = {}
                for item in parsed["questions"]:
                    if isinstance(item, dict) and isinstance(item.get("id"), str):
                        by_id[item["id"]] = item
                if not by_id:
                    raise ValueError("O catálogo não contém questões identificáveis.")
                _CACHE.update(data=parsed, etag=response.headers.get("ETag", ""),
                              fetched_at=now)
                _BY_ID.clear()
                _BY_ID.update(by_id)
                return parsed, False, 0.0
        except HTTPError as exc:
            if exc.code == 304 and data is not None:
                _CACHE["fetched_at"] = now
                return data, False, 0.0
            if data is not None and age < STALE_TTL:
                return data, True, age
            raise RuntimeError("Rank Estudos respondeu HTTP " + str(exc.code)) from exc
        except (URLError, TimeoutError, OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
            if data is not None and age < STALE_TTL:
                return data, True, age
            if isinstance(exc, ValueError):
                raise
            raise RuntimeError("Não foi possível consultar o catálogo do Rank Estudos: " +
                               type(exc).__name__) from exc


def _question_subjects(item):
    values = item.get("subjects")
    if isinstance(values, list) and values:
        return [str(v) for v in values if v]
    return [str(item.get("subject") or "")]


def _display_subject(value):
    labels = {
        "portugues": "Português", "matematica": "Matemática", "matemática": "Matemática",
        "biologia": "Biologia", "fisica": "Física", "física": "Física",
        "quimica": "Química", "química": "Química", "historia": "História",
        "história": "História", "geografia": "Geografia", "filosofia": "Filosofia",
        "sociologia": "Sociologia", "ingles": "Inglês", "inglês": "Inglês",
        "literatura": "Literatura", "redacao": "Redação", "redação": "Redação",
    }
    raw = str(value or "").strip()
    return labels.get(raw.casefold(), raw[:1].upper() + raw[1:])


def _reviewed(item):
    return (isinstance(item.get("contentReview"), dict)
            and item["contentReview"].get("status") == "reviewed")


def _external_key(item):
    """Item sem revisão pedagógica, mas com gabarito A-E e fonte do gabarito, válido e não anulado."""
    status = (item.get("contentReview") or {}).get("status") if isinstance(item.get("contentReview"), dict) else None
    return (status is None
            and str(item.get("answer") or "").strip().upper() in ("A", "B", "C", "D", "E")
            and bool(str(item.get("answerSource") or "").strip())
            and not item.get("hidden") and item.get("releaseApproved") is not False
            and item.get("annulled") is not True)


def _servable(item):
    return _reviewed(item) or _external_key(item)


def _absolute_asset(path):
    if not path:
        return ""
    value = str(path).strip()
    if value.startswith("https://") and urlparse(value).hostname == TRUSTED_HOST:
        return value
    if value.startswith("/") or "://" in value or value.startswith("//"):
        return ""
    return "https://" + TRUSTED_HOST + "/" + value.lstrip("./")


def _public_question(item):
    board = item.get("boardName") or item.get("board") or item.get("examId") or "Vestibular"
    exam = item.get("title") or item.get("examId") or board
    return {
        "question_id": item["id"],
        "exam": str(exam),
        "board": str(board),
        "year": item.get("year"),
        "phase": item.get("phase") or item.get("day") or "",
        "number": item.get("number"),
        "subject": [_display_subject(v) for v in _question_subjects(item)],
        "difficulty": item.get("difficulty") or "not_classified",
        "text": str(item.get("text") or "")[:16000],
        "image_url": _absolute_asset(item.get("image")),
        "context_images": [
            _absolute_asset(row.get("image")) for row in (item.get("contextPages") or [])
            if isinstance(row, dict) and _absolute_asset(row.get("image"))
        ][:8],
        "source_url": item.get("source") or "",
        "answer_source_url": item.get("answerSource") or "",
        "review_status": ("ai_reviewed_no_independent_human_review" if _reviewed(item) else "gabarito_fonte_externa_sem_revisao"),
    }


def get_questions(subject="", board="", year=None, difficulty="", query="",
                  limit=5, offset=0, exclude_ids=None, include_unreviewed=False):
    data, stale, age = _load_catalog()
    rows = data["questions"]
    subject_n, board_n = _norm(subject), _norm(board)
    difficulty_n, query_n = _norm(difficulty), _norm(query)
    try:
        year_n = int(year) if year not in (None, "") else None
    except (TypeError, ValueError):
        raise ValueError("O ano precisa ser numérico.")
    try:
        offset_n = max(0, int(offset or 0))
        limit_n = max(1, min(10, int(limit or 5)))
    except (TypeError, ValueError):
        raise ValueError("Limite ou deslocamento inválido.")
    excluded = {str(x) for x in (exclude_ids or [])}
    matches = []
    for item in rows:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            continue
        if item.get("annulled") is True or item["id"] in excluded:
            continue
        if not include_unreviewed and not _servable(item):
            continue
        subjects = _question_subjects(item)
        if subject_n and not any(subject_n in _norm(x) or _norm(x) in subject_n for x in subjects):
            continue
        board_value = _norm(" ".join(str(item.get(k) or "") for k in ("board", "boardName", "examId", "title")))
        if board_n and board_n not in board_value:
            continue
        if year_n is not None and item.get("year") != year_n:
            continue
        if difficulty_n and difficulty_n not in _norm(item.get("difficulty")):
            continue
        if query_n:
            searchable = _norm(" ".join([
                str(item.get("text") or ""), str(item.get("boardName") or ""),
                str(item.get("examId") or ""), " ".join(subjects)
            ]))
            if not all(term in searchable for term in query_n.split()):
                continue
        matches.append(item)
    selected = matches[offset_n:offset_n + limit_n]
    return {
        "source": "Rank Estudos",
        "catalog_url": CATALOG_URL,
        "catalog_version": data.get("version"),
        "total_catalog_questions": len(rows),
        "matching_questions": len(matches),
        "returned": len(selected),
        "offset": offset_n,
        "next_offset": offset_n + len(selected) if offset_n + len(selected) < len(matches) else None,
        "cache_stale": stale,
        "cache_age_seconds": int(age) if stale else 0,
        "review_policy": ("Questões revisadas (revisão pedagógica por IA, não humana independente) e questões sem revisão "
                          "que têm gabarito com fonte externa registrada; estas últimas vêm marcadas, sem explicação oficial.") if not include_unreviewed else
                         "Inclui itens sem revisão ou pendentes; confira antes de usar.",
        "questions": [_public_question(item) for item in selected],
    }


def get_question_by_id(question_id, include_unreviewed=False):
    """Return one complete public question by ID, without exposing its answer key."""
    data, stale, age = _load_catalog()
    item = _BY_ID.get(str(question_id))
    if item is None:
        item = next((q for q in data["questions"]
                     if isinstance(q, dict) and q.get("id") == str(question_id)), None)
    if item is None:
        raise ValueError("Questão não encontrada no catálogo atual.")
    if item.get("annulled") is True:
        raise ValueError("Esta questão está anulada e não pode gerar reforço.")
    if not include_unreviewed and not _servable(item):
        raise ValueError("A questão não possui revisão pedagógica no catálogo.")
    result = _public_question(item)
    result["cache_stale"] = stale
    result["cache_age_seconds"] = int(age) if stale else 0
    return result


def check_answer(question_id, answer):
    data, stale, age = _load_catalog()
    item = _BY_ID.get(str(question_id))
    if item is None:
        item = next((q for q in data["questions"]
                     if isinstance(q, dict) and q.get("id") == str(question_id)), None)
    if item is None:
        raise ValueError("Questão não encontrada no catálogo atual.")
    if item.get("annulled") is True:
        raise ValueError("Esta questão está anulada e não será pontuada.")
    correct = str(item.get("answer") or "").strip().upper()
    submitted = str(answer or "").strip().upper()
    if submitted not in {"A", "B", "C", "D", "E"}:
        raise ValueError("Informe uma alternativa entre A e E.")
    if not correct:
        raise ValueError("Esta questão não tem gabarito disponível no catálogo.")
    subjects = _question_subjects(item)
    return {
        "question_id": str(question_id),
        "question_text": str(item.get("text") or "")[:16000],
        "submitted": submitted,
        "correct": submitted == correct,
        "correct_answer": correct,
        "explanation": str(item.get("explanation") or ""),
        "explanation_source": item.get("explanationSource") or "",
        "subject": _display_subject(subjects[0]) if subjects else "Geral",
        "subjects": [_display_subject(v) for v in subjects],
        "difficulty": item.get("difficulty") or "medium",
        "source_url": item.get("source") or "",
        "answer_source_url": item.get("answerSource") or "",
        "cache_stale": stale,
    }


# ---------------------------------------------------------------------------
# Integracao com o banco local de concursos (core/concurso_bank.py).
# Questoes locais tem id "local:..." e funcionam offline.
# ---------------------------------------------------------------------------
_rank_get_questions = get_questions
_rank_get_question_by_id = get_question_by_id
_rank_check_answer = check_answer


def _local():
    try:
        from core import concurso_bank
        return concurso_bank
    except Exception:
        return None


def get_questions(subject="", board="", year=None, difficulty="", query="",
                  limit=5, offset=0, exclude_ids=None, include_unreviewed=False):
    cb = _local()
    local = []
    if cb is not None:
        try:
            local = cb.search(subject, board, year, difficulty, query, exclude_ids)
        except Exception:
            local = []
    if not local:
        return _rank_get_questions(subject, board, year, difficulty, query, limit, offset,
                                   exclude_ids, include_unreviewed)
    try:
        limit_n = max(1, min(10, int(limit or 5)))
        offset_n = max(0, int(offset or 0))
    except (TypeError, ValueError):
        raise ValueError("Limite ou deslocamento inválido.")
    total_local = len(local)
    take = local[offset_n:offset_n + limit_n]
    need = limit_n - len(take)
    remote, offline = None, False
    try:
        remote = _rank_get_questions(subject, board, year, difficulty, query, max(need, 1),
                                     max(0, offset_n - total_local), exclude_ids, include_unreviewed)
    except Exception:
        offline = True
    rq = remote["questions"][:need] if (remote and need > 0) else []
    remote_total = remote["matching_questions"] if remote else 0
    out = dict(remote) if remote else {"catalog_url": "", "catalog_version": None,
                                       "total_catalog_questions": 0, "cache_stale": False,
                                       "cache_age_seconds": 0}
    questions = [cb.public(q) for q in take] + rq
    total = total_local + remote_total
    out.update(
        source="Banco local de concursos + Rank Estudos", matching_questions=total,
        returned=len(questions), offset=offset_n, questions=questions,
        next_offset=offset_n + len(questions) if offset_n + len(questions) < total else None,
        review_policy=("Itens do banco local: importados por você ou gerados por IA (marcados como tal; "
                       "confira o gabarito dos de IA). Itens do Rank Estudos: revisão pedagógica por IA."
                       + (" Catálogo online indisponível agora; usei só o banco local." if offline else "")))
    return out


def get_question_by_id(question_id, include_unreviewed=False):
    if str(question_id).startswith("local:"):
        cb = _local()
        if cb is None:
            raise ValueError("Banco local de concursos indisponível.")
        return cb.get_public(question_id)
    return _rank_get_question_by_id(question_id, include_unreviewed)


def check_answer(question_id, answer):
    if str(question_id).startswith("local:"):
        cb = _local()
        if cb is None:
            raise ValueError("Banco local de concursos indisponível.")
        return cb.check_answer(question_id, answer)
    return _rank_check_answer(question_id, answer)
