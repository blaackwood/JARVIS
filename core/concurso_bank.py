"""Banco local de questoes de CONCURSO (funciona offline) e metas de concurso.

- As questoes ficam so neste Mac: memory/study/concurso_questions.json.
- Entram por importacao de arquivo (JSON/CSV) do proprio usuario ou por cadastro individual.
- Questao gerada por IA fica marcada como tal e nunca e tratada como oficial.
- Nunca inventa gabarito: item sem gabarito valido e rejeitado.
- Encaixa nas mesmas funcoes do Rank Estudos (get_questions / get_question_by_id / check_answer).
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import tempfile
import threading
import unicodedata
from datetime import date, datetime, timezone
from pathlib import Path

from core.app_paths import app_data_dir

_LOCK = threading.RLock()
MAX_BYTES = 12 * 1024 * 1024
MAX_QUESTIONS = 30000
_CE_TRUE = {"C", "CERTO", "CERTA", "CORRETO", "V", "VERDADEIRO", "TRUE"}
_CE_FALSE = {"E", "ERRADO", "ERRADA", "INCORRETO", "F", "FALSO", "FALSE"}
_ANNUL = {"ANULADA", "ANULADO", "X", "NULA", "NULO"}


def _dir():
    return app_data_dir() / "memory" / "study"


def _bank_path():
    return _dir() / "concurso_questions.json"


def _exams_path():
    return _dir() / "concursos.json"


def _norm(value):
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def _key(value):
    return _norm(value).replace(" ", "_")


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _isL(v):
    return bool(v) and len(v) == 1 and v in "ABCDE"


# ------------------------------------------------------------------ questoes
def _alts(raw_row, nk):
    raw = None
    for n in ("alternativas", "opcoes", "options", "choices", "alternatives"):
        if nk.get(n) not in (None, ""):
            raw = nk[n]
            break
    out = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            L = str(k).strip().strip(".)").upper()[:1]
            if _isL(L) and str(v).strip():
                out[L] = str(v).strip()
    elif isinstance(raw, list):
        for i, v in enumerate(raw[:5]):
            if isinstance(v, dict):
                L = str(v.get("letra") or v.get("letter") or "ABCDE"[i]).strip().upper()[:1]
                t = v.get("texto") or v.get("text") or ""
            else:
                m = re.match(r"^\s*\(?([A-Ea-e])[\)\.\-:]\s*(.*)$", str(v), re.S)
                L, t = (m.group(1).upper(), m.group(2)) if m else ("ABCDE"[i], str(v))
            if _isL(L) and str(t).strip():
                out[L] = str(t).strip()
    elif isinstance(raw, str) and raw.strip():
        parts = re.split(r"(?m)^\s*\(?([A-Ea-e])[\)\.]\s+", raw)
        for i in range(1, len(parts) - 1, 2):
            if parts[i + 1].strip():
                out[parts[i].upper()] = parts[i + 1].strip()
    if not out:
        for L in "ABCDE":
            for pre in ("alternativa_", "opcao_", "alt_", ""):
                v = nk.get(pre + L.lower())
                if v not in (None, "") and str(v).strip():
                    out[L] = str(v).strip()
                    break
    return out


def _clean(row, origem="importada"):
    if not isinstance(row, dict):
        raise ValueError("item não é um objeto")
    nk = {_key(k): v for k, v in row.items()}

    def pick(*names):
        for n in names:
            v = nk.get(n)
            if v not in (None, "") and str(v).strip():
                return str(v).strip()
        return ""

    enun = pick("enunciado", "texto", "pergunta", "questao", "text", "question", "assertiva", "item")
    if len(enun) < 10:
        raise ValueError("enunciado ausente ou curto demais")
    alts = _alts(row, nk)
    if len(alts) == 1:
        raise ValueError("alternativas incompletas")
    gab_n = _norm(pick("gabarito", "resposta", "answer", "resposta_correta", "correta", "gabarito_oficial")).upper()
    if not gab_n:
        raise ValueError("sem gabarito (não invento gabarito)")
    tipo = "multipla" if len(alts) >= 2 else "certo_errado"
    annulled = gab_n in _ANNUL
    gab = ""
    if not annulled:
        if tipo == "multipla":
            if gab_n not in alts:
                raise ValueError("gabarito %r não corresponde a nenhuma alternativa" % gab_n)
            gab = gab_n
        elif gab_n in _CE_TRUE:
            gab = "C"
        elif gab_n in _CE_FALSE:
            gab = "E"
        else:
            raise ValueError("gabarito inválido para certo/errado: %r" % gab_n)
    ano = None
    m = re.search(r"(19|20)\d\d", pick("ano", "year"))
    if m:
        ano = int(m.group(0))
    dif = _norm(pick("dificuldade", "difficulty", "nivel"))
    if dif in ("facil", "easy", "1", "2"):
        dif = "easy"
    elif dif in ("dificil", "hard", "4", "5"):
        dif = "hard"
    else:
        dif = "medium"
    banca = pick("banca", "board", "organizadora")
    org = "ia" if (origem == "ia" or _norm(pick("origem")) == "ia") else "importada"
    ident = _norm(banca + " " + str(ano or "") + " " + enun + " " + " ".join("%s%s" % (k, alts[k]) for k in sorted(alts)))
    return {
        "id": "local:" + hashlib.sha1(ident.encode("utf-8")).hexdigest()[:12],
        "banca": banca[:80], "orgao": pick("orgao", "instituicao", "concurso")[:120],
        "cargo": pick("cargo", "carreira")[:120], "ano": ano,
        "materia": (pick("materia", "disciplina", "subject", "area") or "Geral")[:80],
        "topico": pick("topico", "assunto", "tema", "topic")[:120],
        "tipo": tipo, "enunciado": enun[:12000], "alternativas": alts, "gabarito": gab,
        "annulled": annulled, "comentario": pick("comentario", "explicacao", "explanation", "justificativa")[:6000],
        "fonte": pick("fonte", "source", "link", "url")[:300], "dificuldade": dif, "origem": org,
        "added_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def add_questions(rows, origem="importada"):
    with _LOCK:
        bank = _read_json(_bank_path(), {"questions": []})
        qs = bank.get("questions") if isinstance(bank, dict) else []
        qs = qs if isinstance(qs, list) else []
        ids = {q.get("id") for q in qs}
        added = dup = 0
        rejected = []
        for n, row in enumerate(rows, 1):
            try:
                q = _clean(row, origem)
            except ValueError as exc:
                rejected.append("item %d: %s" % (n, exc))
                continue
            if q["id"] in ids:
                dup += 1
                continue
            if len(qs) >= MAX_QUESTIONS:
                rejected.append("limite do banco atingido")
                break
            qs.append(q)
            ids.add(q["id"])
            added += 1
        if added:
            _write_json(_bank_path(), {"version": 1, "questions": qs})
    return {"added": added, "duplicates": dup, "rejected": len(rejected), "reasons": rejected[:6], "total": len(qs)}


def import_file(path, origem="importada"):
    p = Path(str(path)).expanduser()
    if not p.is_file():
        raise ValueError("Arquivo não encontrado.")
    if p.stat().st_size > MAX_BYTES:
        raise ValueError("Arquivo grande demais (limite de 12 MB).")
    ext = p.suffix.lower()
    text = p.read_text(encoding="utf-8-sig", errors="replace")
    if ext == ".json":
        data = json.loads(text)
        if isinstance(data, dict):
            data = data.get("questions") or data.get("questoes") or data.get("items") or []
        rows = data
    elif ext == ".jsonl":
        rows = [json.loads(ln) for ln in text.splitlines() if ln.strip()]
    elif ext in (".csv", ".tsv"):
        head = text.splitlines()[0] if text.strip() else ""
        delim = max((";", ",", "\t"), key=head.count)
        rows = list(csv.DictReader(io.StringIO(text), delimiter=delim))
    else:
        raise ValueError("Formato não suportado: use JSON, JSONL, CSV ou TSV.")
    if not isinstance(rows, list) or not rows:
        raise ValueError("Não encontrei questões no arquivo.")
    if len(rows) > MAX_QUESTIONS:
        raise ValueError("Questões demais no arquivo (máximo %d)." % MAX_QUESTIONS)
    return add_questions(rows, origem)


def _all():
    bank = _read_json(_bank_path(), {"questions": []})
    qs = bank.get("questions") if isinstance(bank, dict) else []
    return qs if isinstance(qs, list) else []


def render(q):
    t = q["enunciado"]
    if q["tipo"] == "multipla":
        t += "\n\n" + "\n".join("%s) %s" % (L, q["alternativas"][L]) for L in "ABCDE" if L in q["alternativas"])
    else:
        t += "\n\nJulgue o item acima: CERTO ou ERRADO."
    return t


def public(q):
    exam = " — ".join(x for x in (q.get("orgao"), str(q["ano"]) if q.get("ano") else "") if x) or "Concurso"
    ce = q["tipo"] == "certo_errado"
    return {
        "question_id": q["id"], "exam": exam, "board": q.get("banca") or "Concurso", "year": q.get("ano"),
        "phase": q.get("cargo") or "", "number": "s/n", "subject": [q.get("materia") or "Geral"],
        "difficulty": q.get("dificuldade", "medium"), "text": render(q)[:16000], "image_url": "",
        "context_images": [], "source_url": q.get("fonte", ""), "answer_source_url": q.get("fonte", ""),
        "review_status": ("gerada_por_ia_sem_conferencia_oficial" if q.get("origem") == "ia"
                          else "importada_pelo_usuario"),
        "type": q["tipo"], "topic": q.get("topico", ""),
        "answer_format": "Responda CERTO ou ERRADO." if ce else "Responda A, B, C, D ou E.",
    }


def search(subject="", board="", year=None, difficulty="", query="", exclude_ids=None):
    sn, bn, dn, qn = _norm(subject), _norm(board), _norm(difficulty), _norm(query)
    try:
        yn = int(year) if year not in (None, "") else None
    except (TypeError, ValueError):
        yn = None
    excl = {str(x) for x in (exclude_ids or [])}
    out = []
    for q in _all():
        if not isinstance(q, dict) or q.get("annulled") or q.get("id") in excl:
            continue
        if sn:
            m = _norm(q.get("materia"))
            if not (sn in m or (m and m in sn)):
                continue
        if bn and bn not in ("concurso", "concursos"):
            if bn not in _norm(" ".join([q.get("banca", ""), q.get("orgao", ""), q.get("cargo", "")])):
                continue
        if yn is not None and q.get("ano") != yn:
            continue
        if dn and dn not in _norm(q.get("dificuldade")):
            continue
        if qn:
            hay = _norm(" ".join([q.get("enunciado", ""), q.get("materia", ""), q.get("topico", ""), q.get("orgao", "")]))
            if not all(t in hay for t in qn.split()):
                continue
        out.append(q)
    return out


def get(question_id):
    for q in _all():
        if q.get("id") == str(question_id):
            return q
    raise ValueError("Questão não encontrada no banco local de concursos.")


def get_public(question_id):
    q = get(question_id)
    if q.get("annulled"):
        raise ValueError("Esta questão está anulada e não pode gerar reforço.")
    return public(q)


def check_answer(question_id, answer):
    q = get(question_id)
    if q.get("annulled"):
        raise ValueError("Esta questão está anulada e não será pontuada.")
    raw = _norm(answer).upper()
    if q["tipo"] == "multipla":
        m = re.fullmatch(r"(?:ALTERNATIVA|LETRA|OPCAO)?\s*([A-E])", raw)
        if not m or m.group(1) not in q["alternativas"]:
            raise ValueError("Informe uma alternativa entre " + ", ".join(sorted(q["alternativas"])) + ".")
        sub = m.group(1)
        sub_d, cor_d = sub, q["gabarito"]
    else:
        if raw in _CE_TRUE:
            sub = "C"
        elif raw in _CE_FALSE:
            sub = "E"
        else:
            raise ValueError("Responda CERTO ou ERRADO.")
        sub_d = "CERTO" if sub == "C" else "ERRADO"
        cor_d = "CERTO" if q["gabarito"] == "C" else "ERRADO"
    expl = q.get("comentario", "")
    if q.get("origem") == "ia":
        expl = "[Questão gerada por IA, sem conferência oficial; confirme o gabarito.] " + expl
    mat = q.get("materia") or "Geral"
    return {
        "question_id": q["id"], "question_text": render(q)[:16000], "submitted": sub_d,
        "correct": sub == q["gabarito"], "correct_answer": cor_d, "explanation": expl,
        "explanation_source": q.get("fonte", ""), "subject": mat, "subjects": [mat],
        "difficulty": q.get("dificuldade", "medium"), "source_url": q.get("fonte", ""),
        "answer_source_url": q.get("fonte", ""), "cache_stale": False, "type": q["tipo"],
    }


def bank_status():
    qs = [q for q in _all() if isinstance(q, dict)]
    by = {}
    for q in qs:
        k = q.get("materia") or "Geral"
        by[k] = by.get(k, 0) + 1
    bancas = {}
    for q in qs:
        k = q.get("banca") or "sem banca"
        bancas[k] = bancas.get(k, 0) + 1
    return {"total": len(qs), "ia": sum(1 for q in qs if q.get("origem") == "ia"),
            "certo_errado": sum(1 for q in qs if q.get("tipo") == "certo_errado"),
            "anuladas": sum(1 for q in qs if q.get("annulled")), "materias": by, "bancas": bancas}


# -------------------------------------------------------------------- concursos
def _parse_date(v):
    v = str(v or "").strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            pass
    raise ValueError("Data inválida. Use AAAA-MM-DD ou DD/MM/AAAA.")


def _parse_subjects(raw):
    if isinstance(raw, (list, tuple)):
        items = [str(x) for x in raw]
    else:
        s = str(raw or "")
        items = re.split(r"[;\n]+", s) if (";" in s or "\n" in s) else s.split(",")
    out = []
    for it in items:
        it = it.strip()
        if not it:
            continue
        name, _, w = it.rpartition(":")
        if name and re.fullmatch(r"\s*\d+([.,]\d+)?\s*", w):
            weight = max(0.5, min(10.0, float(w.replace(",", "."))))
        else:
            name, weight = it, 1.0
        out.append({"name": name.strip()[:80], "weight": weight})
    return out[:40]


def set_exam(nome, banca="", cargo="", data_prova="", materias="", horas_semana=None):
    nome = str(nome or "").strip()[:120]
    if not nome:
        raise ValueError("Informe o nome do concurso.")
    d = _parse_date(data_prova) if str(data_prova or "").strip() else None
    subs = _parse_subjects(materias)
    try:
        hs = float(horas_semana) if horas_semana not in (None, "") else None
    except (TypeError, ValueError):
        raise ValueError("Horas por semana precisa ser numérico.")
    with _LOCK:
        data = _read_json(_exams_path(), {"exams": []})
        exams = data.get("exams") if isinstance(data, dict) else []
        exams = exams if isinstance(exams, list) else []
        rec = {"nome": nome, "banca": str(banca or "")[:80], "cargo": str(cargo or "")[:120],
               "data_prova": d.isoformat() if d else "", "materias": subs, "horas_semana": hs}
        for i, e in enumerate(exams):
            if _norm(e.get("nome")) == _norm(nome):
                if not subs:
                    rec["materias"] = e.get("materias", [])
                exams[i] = rec
                break
        else:
            exams.append(rec)
        _write_json(_exams_path(), {"exams": exams})
    return rec


def list_exams():
    data = _read_json(_exams_path(), {"exams": []})
    ex = data.get("exams") if isinstance(data, dict) else []
    return ex if isinstance(ex, list) else []


def _pick_exam(nome=""):
    exams = list_exams()
    if not exams:
        return None
    if nome:
        n = _norm(nome)
        for e in exams:
            if n in _norm(e.get("nome")):
                return e
        return None
    today = date.today()
    fut = []
    for e in exams:
        try:
            if e.get("data_prova") and date.fromisoformat(e["data_prova"]) >= today:
                fut.append((e["data_prova"], e))
        except ValueError:
            pass
    return min(fut, key=lambda x: x[0])[1] if fut else exams[0]


def _db_path():
    from core import study_engine
    return study_engine.DB_PATH


def _subject_stats(db_path):
    import sqlite3
    out = {}
    p = Path(str(db_path))
    if not p.exists():
        return out
    con = sqlite3.connect("file:%s?mode=ro" % p, uri=True, timeout=5)
    try:
        now = datetime.now(timezone.utc)
        for sid, name in con.execute("select id, name from subjects").fetchall():
            n_top, avg_m, att, cor = con.execute(
                "select count(*), avg(case when attempts>0 then mastery end), coalesce(sum(attempts),0), "
                "coalesce(sum(correct),0) from topics where subject_id=?", (sid,)).fetchone()
            due = 0
            for (d_at,) in con.execute(
                    "select r.due_at from reviews r join topics t on t.id=r.topic_id where t.subject_id=?", (sid,)):
                try:
                    dt = datetime.fromisoformat(str(d_at))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    if dt <= now:
                        due += 1
                except ValueError:
                    pass
            out[_norm(name)] = {"name": name, "topics": n_top, "mastery": avg_m, "attempts": att,
                                "correct": cor, "due": due}
    finally:
        con.close()
    return out


def _match_stat(stats, name):
    n = _norm(name)
    for k, v in stats.items():
        if n in k or (k and k in n):
            return v
    return None


def exam_status(nome="", db_path=None):
    e = _pick_exam(nome)
    if e is None:
        return {"text": "Nenhum concurso cadastrado. Use set_exam com nome, banca, cargo, data da prova e matérias com peso."}
    stats = _subject_stats(db_path or _db_path())
    today = date.today()
    days = None
    if e.get("data_prova"):
        days = (date.fromisoformat(e["data_prova"]) - today).days
    rows = []
    for s in e.get("materias", []):
        st = _match_stat(stats, s["name"])
        m = st["mastery"] if st and st["mastery"] is not None else None
        gap = (100.0 - (m if m is not None else 0.0)) / 100.0
        rows.append({"name": s["name"], "weight": s["weight"], "mastery": m, "due": st["due"] if st else 0,
                     "attempts": st["attempts"] if st else 0, "correct": st["correct"] if st else 0,
                     "topics": st["topics"] if st else 0, "prio": s["weight"] * gap,
                     "bank": len(search(subject=s["name"]))})
    rows.sort(key=lambda r: -r["prio"])
    head = "CONCURSO: %s" % e["nome"]
    extra = ", ".join(x for x in (e.get("banca"), e.get("cargo")) if x)
    if extra:
        head += " (%s)" % extra
    if days is None:
        head += " — sem data de prova cadastrada"
    elif days < 0:
        head += " — a data da prova (%s) já passou" % e["data_prova"]
    elif days == 0:
        head += " — a prova é HOJE"
    else:
        head += " — faltam %d dias (%s)" % (days, e["data_prova"])
    lines = [head]
    if not rows:
        lines.append("Nenhuma matéria cadastrada. Informe as matérias com peso, por exemplo: Português:3; Direito Constitucional:2.")
    tot = sum(r["prio"] for r in rows) or 1.0
    hs = e.get("horas_semana")
    for r in rows:
        dom = "sem diagnóstico" if r["mastery"] is None else "%.0f%%" % r["mastery"]
        seg = "• %s — domínio %s · peso %g · %d/%d acertos · %d revisão(ões) vencida(s) · %d questão(ões) no banco local" % (
            r["name"], dom, r["weight"], r["correct"], r["attempts"], r["due"], r["bank"])
        if hs:
            seg += " · sugestão %.1f h/semana" % (hs * r["prio"] / tot)
        lines.append(seg)
    if rows:
        lines.append("Prioridade agora (peso × lacuna de domínio): " + ", ".join(r["name"] for r in rows[:3]) + ".")
        if any(r["mastery"] is None for r in rows):
            lines.append("Matérias 'sem diagnóstico' ainda não têm tentativas registradas; faça questões para medir.")
    return {"text": "\n".join(lines), "exam": e, "days": days, "rows": rows}


def brief(db_path=None):
    """Resumo barato para a interface: revisoes vencidas e dias para a prova."""
    out = {"due": 0, "exam": None, "days": None}
    try:
        stats = _subject_stats(db_path or _db_path())
        out["due"] = sum(v["due"] for v in stats.values())
    except Exception:
        pass
    try:
        e = _pick_exam("")
        if e and e.get("data_prova"):
            d = (date.fromisoformat(e["data_prova"]) - date.today()).days
            if d >= 0:
                out["exam"], out["days"] = e["nome"], d
    except Exception:
        pass
    return out
