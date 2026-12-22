"""Local-first learning analytics, adaptive practice and spaced revision for JARVIS.

All learner records stay in the JARVIS Application Support directory. The module
has no network access and never calls a model; it stores evidence and computes
transparent progress indicators from the learner's recorded work.
"""
from __future__ import annotations

import math
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core.app_paths import app_data_dir

DB_PATH = app_data_dir() / "memory" / "study_engine.sqlite3"
_SCHEMA_VERSION = 8


def _now():
    return datetime.now().astimezone()


def _iso(value=None):
    return (value or _now()).isoformat(timespec="seconds")


def _parse_dt(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return _now()


def _connect(path=None):
    db = Path(path or DB_PATH)
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db), timeout=8.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=8000")
    conn.execute("PRAGMA journal_mode=WAL")
    _initialize(conn)
    return conn


@contextmanager
def _db(path=None):
    conn = _connect(path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _initialize(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS study_meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS subjects (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL COLLATE NOCASE UNIQUE,
        created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS topics (
        id INTEGER PRIMARY KEY,
        subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
        parent_id INTEGER REFERENCES topics(id) ON DELETE SET NULL,
        name TEXT NOT NULL COLLATE NOCASE,
        source TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        last_studied TEXT,
        attempts INTEGER NOT NULL DEFAULT 0,
        correct INTEGER NOT NULL DEFAULT 0,
        mastery REAL NOT NULL DEFAULT 0,
        UNIQUE(subject_id, parent_id, name)
    );
    CREATE TABLE IF NOT EXISTS attempts (
        id INTEGER PRIMARY KEY,
        topic_id INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
        is_correct INTEGER NOT NULL CHECK(is_correct IN (0,1)),
        difficulty INTEGER NOT NULL DEFAULT 3 CHECK(difficulty BETWEEN 1 AND 5),
        confidence INTEGER CHECK(confidence IS NULL OR confidence BETWEEN 1 AND 5),
        error_type TEXT NOT NULL DEFAULT '',
        question TEXT NOT NULL DEFAULT '',
        explanation TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        session_id INTEGER REFERENCES sessions(id) ON DELETE SET NULL
    );
    CREATE TABLE IF NOT EXISTS reviews (
        id INTEGER PRIMARY KEY,
        topic_id INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
        due_at TEXT NOT NULL,
        interval_days REAL NOT NULL DEFAULT 0,
        ease REAL NOT NULL DEFAULT 2.5,
        repetitions INTEGER NOT NULL DEFAULT 0,
        last_quality INTEGER,
        updated_at TEXT NOT NULL,
        UNIQUE(topic_id)
    );
    CREATE TABLE IF NOT EXISTS review_history (
        id INTEGER PRIMARY KEY,
        topic_id INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
        quality INTEGER NOT NULL CHECK(quality BETWEEN 0 AND 5),
        previous_due_at TEXT,
        next_due_at TEXT NOT NULL,
        interval_days REAL NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS sessions (
        id INTEGER PRIMARY KEY,
        subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
        topic_id INTEGER REFERENCES topics(id) ON DELETE SET NULL,
        goal TEXT NOT NULL DEFAULT '',
        notes TEXT NOT NULL DEFAULT '',
        started_at TEXT NOT NULL,
        ended_at TEXT,
        planned_minutes INTEGER NOT NULL DEFAULT 0,
        actual_minutes INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS session_questions (
        id INTEGER PRIMARY KEY,
        session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
        question_id TEXT NOT NULL,
        position INTEGER NOT NULL,
        assigned_at TEXT NOT NULL,
        answered_at TEXT,
        is_correct INTEGER CHECK(is_correct IS NULL OR is_correct IN (0,1)),
        UNIQUE(session_id, question_id),
        UNIQUE(session_id, position)
    );
    CREATE TABLE IF NOT EXISTS subject_attempts (
        id INTEGER PRIMARY KEY,
        session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
        subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
        question_id TEXT NOT NULL,
        is_correct INTEGER NOT NULL CHECK(is_correct IN (0,1)),
        difficulty INTEGER NOT NULL DEFAULT 3 CHECK(difficulty BETWEEN 1 AND 5),
        confidence INTEGER CHECK(confidence IS NULL OR confidence BETWEEN 1 AND 5),
        explanation TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        UNIQUE(session_id, question_id)
    );
    CREATE TABLE IF NOT EXISTS remediations (
        id INTEGER PRIMARY KEY,
        attempt_id INTEGER UNIQUE REFERENCES attempts(id) ON DELETE CASCADE,
        subject_attempt_id INTEGER UNIQUE REFERENCES subject_attempts(id) ON DELETE CASCADE,
        subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
        topic_id INTEGER REFERENCES topics(id) ON DELETE SET NULL,
        question_id TEXT NOT NULL,
        question_text TEXT NOT NULL DEFAULT '',
        selected_answer TEXT NOT NULL DEFAULT '',
        correct_answer TEXT NOT NULL DEFAULT '',
        official_explanation TEXT NOT NULL DEFAULT '',
        difficulty TEXT NOT NULL DEFAULT 'medium',
        source_url TEXT NOT NULL DEFAULT '',
        answer_source_url TEXT NOT NULL DEFAULT '',
        error_type TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'pending'
            CHECK(status IN ('pending','in_progress','awaiting_followup','reinforced','needs_more_practice')),
        followup_session_id INTEGER REFERENCES sessions(id) ON DELETE SET NULL,
        followup_question_id TEXT NOT NULL DEFAULT '',
        lesson_result TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        started_at TEXT,
        completed_at TEXT,
        CHECK((attempt_id IS NOT NULL AND subject_attempt_id IS NULL)
           OR (attempt_id IS NULL AND subject_attempt_id IS NOT NULL))
    );
    CREATE TABLE IF NOT EXISTS study_materials (
        id INTEGER PRIMARY KEY,
        title TEXT NOT NULL,
        path TEXT NOT NULL,
        file_name TEXT NOT NULL,
        file_type TEXT NOT NULL,
        size_bytes INTEGER NOT NULL,
        sha256 TEXT NOT NULL,
        subject_id INTEGER REFERENCES subjects(id) ON DELETE SET NULL,
        topic_id INTEGER REFERENCES topics(id) ON DELETE SET NULL,
        source TEXT NOT NULL DEFAULT '',
        review_status TEXT NOT NULL DEFAULT 'reference_only'
            CHECK(review_status IN ('reference_only','verified_by_user')),
        created_at TEXT NOT NULL,
        last_checked_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS study_material_chunks (
        id INTEGER PRIMARY KEY,
        material_id INTEGER NOT NULL REFERENCES study_materials(id) ON DELETE CASCADE,
        chunk_index INTEGER NOT NULL,
        location TEXT NOT NULL DEFAULT '',
        body TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE(material_id, chunk_index)
    );
    CREATE VIRTUAL TABLE IF NOT EXISTS study_material_fts USING fts5(
        material_id UNINDEXED, title, location, body,
        tokenize='unicode61 remove_diacritics 2'
    );
    CREATE TABLE IF NOT EXISTS learning_paths (
        id INTEGER PRIMARY KEY,
        session_id INTEGER NOT NULL UNIQUE REFERENCES sessions(id) ON DELETE CASCADE,
        subject TEXT NOT NULL,
        topic TEXT NOT NULL,
        topic_scope TEXT NOT NULL DEFAULT 'topic' CHECK(topic_scope IN ('topic','subject')),
        material_id INTEGER REFERENCES study_materials(id) ON DELETE SET NULL,
        lesson_status TEXT NOT NULL DEFAULT 'not_generated',
        summary_path TEXT NOT NULL DEFAULT '',
        summary_status TEXT NOT NULL DEFAULT 'not_generated',
        flashcards_path TEXT NOT NULL DEFAULT '',
        flashcards_status TEXT NOT NULL DEFAULT 'not_generated',
        question_count INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        finished_at TEXT
    );
    CREATE UNIQUE INDEX IF NOT EXISTS idx_topics_root_unique ON topics(subject_id,name COLLATE NOCASE) WHERE parent_id IS NULL;
    CREATE INDEX IF NOT EXISTS idx_topics_subject ON topics(subject_id);
    CREATE INDEX IF NOT EXISTS idx_attempts_topic_date ON attempts(topic_id, created_at DESC);
    CREATE INDEX IF NOT EXISTS idx_reviews_due ON reviews(due_at);
    CREATE INDEX IF NOT EXISTS idx_review_history_topic ON review_history(topic_id,created_at DESC);
    CREATE INDEX IF NOT EXISTS idx_sessions_start ON sessions(started_at DESC);
    """)
    # Version 2 makes confidence nullable: a visual quiz click does not reveal
    # how certain the learner felt, and the engine must not fabricate it.
    columns = {row[1]: row for row in conn.execute("PRAGMA table_info(attempts)")}
    if "confidence" in columns and int(columns["confidence"][3]) == 1:
        conn.execute("ALTER TABLE attempts RENAME TO attempts_legacy_confidence")
        conn.execute("""CREATE TABLE attempts (
            id INTEGER PRIMARY KEY,
            topic_id INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
            is_correct INTEGER NOT NULL CHECK(is_correct IN (0,1)),
            difficulty INTEGER NOT NULL DEFAULT 3 CHECK(difficulty BETWEEN 1 AND 5),
            confidence INTEGER CHECK(confidence IS NULL OR confidence BETWEEN 1 AND 5),
            error_type TEXT NOT NULL DEFAULT '',
            question TEXT NOT NULL DEFAULT '',
            explanation TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )""")
        conn.execute("""INSERT INTO attempts(id,topic_id,is_correct,difficulty,confidence,
            error_type,question,explanation,source,created_at)
            SELECT id,topic_id,is_correct,difficulty,confidence,error_type,question,
            explanation,source,created_at FROM attempts_legacy_confidence""")
        conn.execute("DROP TABLE attempts_legacy_confidence")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_attempts_topic_date ON attempts(topic_id,created_at DESC)")
    attempt_columns = {row[1] for row in conn.execute("PRAGMA table_info(attempts)")}
    if "session_id" not in attempt_columns:
        conn.execute("ALTER TABLE attempts ADD COLUMN session_id INTEGER REFERENCES sessions(id) ON DELETE SET NULL")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_attempts_session ON attempts(session_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_subject_attempts_subject_date ON subject_attempts(subject_id,created_at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_subject_attempts_session ON subject_attempts(session_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_session_questions_session ON session_questions(session_id,position)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_remediations_status_date ON remediations(status,created_at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_remediations_subject_topic ON remediations(subject_id,topic_id,created_at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_study_materials_subject ON study_materials(subject_id,created_at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_study_materials_hash ON study_materials(sha256)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_study_material_chunks_material ON study_material_chunks(material_id,chunk_index)")
    learning_path_columns = {row[1] for row in conn.execute("PRAGMA table_info(learning_paths)")}
    if "topic_scope" not in learning_path_columns:
        conn.execute("ALTER TABLE learning_paths ADD COLUMN topic_scope TEXT NOT NULL DEFAULT 'topic' CHECK(topic_scope IN ('topic','subject'))")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_learning_paths_status ON learning_paths(finished_at,created_at DESC)")
    conn.execute(
        "INSERT OR REPLACE INTO study_meta(key,value) VALUES('schema_version',?)",
        (str(_SCHEMA_VERSION),),
    )
    conn.commit()


def _subject(conn, name):
    name = " ".join(str(name or "").split()).strip()[:100]
    if not name:
        raise ValueError("Informe a matéria.")
    conn.execute("INSERT OR IGNORE INTO subjects(name,created_at) VALUES(?,?)", (name, _iso()))
    return conn.execute("SELECT * FROM subjects WHERE name=? COLLATE NOCASE", (name,)).fetchone()


def _topic(conn, subject, topic, source="", parent=None):
    subject_row = _subject(conn, subject)
    topic_name = " ".join(str(topic or "").split()).strip()[:160]
    if not topic_name:
        raise ValueError("Informe o assunto.")
    parent_id = None
    if parent:
        parent_row = conn.execute(
            "SELECT id FROM topics WHERE subject_id=? AND name=? COLLATE NOCASE",
            (subject_row["id"], str(parent).strip()),
        ).fetchone()
        if not parent_row:
            raise ValueError("O assunto-pai não existe nessa matéria. Cadastre-o primeiro.")
        parent_id = parent_row["id"]
    existing = conn.execute(
        "SELECT * FROM topics WHERE subject_id=? AND parent_id IS ? AND name=? COLLATE NOCASE",
        (subject_row["id"], parent_id, topic_name),
    ).fetchone()
    if existing:
        return existing
    conn.execute(
        """INSERT INTO topics(subject_id,parent_id,name,source,created_at)
           VALUES(?,?,?,?,?)""",
        (subject_row["id"], parent_id, topic_name, str(source or "")[:300], _iso()),
    )
    return conn.execute(
        """SELECT * FROM topics WHERE subject_id=? AND parent_id IS ? AND name=? COLLATE NOCASE""",
        (subject_row["id"], parent_id, topic_name),
    ).fetchone()


def _wilson_lower(correct, total, z=1.28):
    if total <= 0:
        return 0.0
    p = correct / total
    denom = 1 + z * z / total
    centre = p + z * z / (2 * total)
    margin = z * math.sqrt((p * (1 - p) + z * z / (4 * total)) / total)
    return max(0.0, min(1.0, (centre - margin) / denom))


def _refresh_topic(conn, topic_id):
    rows = conn.execute(
        "SELECT is_correct FROM attempts WHERE topic_id=? ORDER BY created_at DESC,id DESC LIMIT 20",
        (topic_id,),
    ).fetchall()
    total = len(rows)
    correct = sum(int(row["is_correct"]) for row in rows)
    mastery = round(_wilson_lower(correct, total) * 100, 1) if total else 0.0
    last = conn.execute(
        "SELECT MAX(created_at) AS latest,COUNT(*) AS n,SUM(is_correct) AS c FROM attempts WHERE topic_id=?",
        (topic_id,),
    ).fetchone()
    conn.execute(
        "UPDATE topics SET attempts=?,correct=?,mastery=?,last_studied=? WHERE id=?",
        (int(last["n"] or 0), int(last["c"] or 0), mastery, last["latest"], topic_id),
    )
    return mastery, int(last["n"] or 0), int(last["c"] or 0)


def _schedule(conn, topic_id, quality):
    quality = max(0, min(5, int(quality)))
    row = conn.execute("SELECT * FROM reviews WHERE topic_id=?", (topic_id,)).fetchone()
    ease = float(row["ease"]) if row else 2.5
    reps = int(row["repetitions"]) if row else 0
    interval = float(row["interval_days"]) if row else 0.0
    if quality < 3:
        reps, interval = 0, 1.0
    else:
        if reps == 0:
            interval = 1.0
        elif reps == 1:
            interval = 6.0
        else:
            interval = max(1.0, interval * ease)
        reps += 1
    ease = max(1.3, ease + (0.1 - (5-quality) * (0.08 + (5-quality) * 0.02)))
    now = _now()
    due = now + timedelta(days=interval)
    conn.execute(
        """INSERT INTO reviews(topic_id,due_at,interval_days,ease,repetitions,last_quality,updated_at)
           VALUES(?,?,?,?,?,?,?)
           ON CONFLICT(topic_id) DO UPDATE SET due_at=excluded.due_at,
           interval_days=excluded.interval_days,ease=excluded.ease,
           repetitions=excluded.repetitions,last_quality=excluded.last_quality,
           updated_at=excluded.updated_at""",
        (topic_id, due.isoformat(timespec="seconds"), interval, ease, reps, quality, _iso(now)),
    )
    return due, interval


def add_topic(subject, topic, source="", parent=None, db_path=None):
    with _db(db_path) as conn:
        row = _topic(conn, subject, topic, source, parent)
        return {"topic_id": row["id"], "subject": subject, "topic": row["name"],
                "created_at": row["created_at"]}



def import_topics(subject, topics, source="", db_path=None):
    """Import a bounded syllabus list; accepts one topic per line or semicolon."""
    import re
    raw_items = topics if isinstance(topics, (list, tuple)) else re.split(r"[\n;]+", str(topics or ""))
    clean = []
    seen = set()
    for item in raw_items:
        value = " ".join(str(item or "").split()).strip()
        value = re.sub(r"^(?:[-*•]+|\d+[.)-])\s*", "", value)
        if value and value.casefold() not in seen:
            clean.append(value[:160])
            seen.add(value.casefold())
        if len(clean) >= 100:
            break
    if not clean:
        raise ValueError("Informe pelo menos um assunto, um por linha ou separado por ponto e vírgula.")
    added, existing = [], []
    with _db(db_path) as conn:
        subject_row = _subject(conn, subject)
        for name in clean:
            prior = conn.execute(
                "SELECT id FROM topics WHERE subject_id=? AND parent_id IS NULL AND name=? COLLATE NOCASE",
                (subject_row["id"], name),
            ).fetchone()
            row = _topic(conn, subject, name, source)
            (existing if prior else added).append(row["name"])
    return {"subject": subject_row["name"], "added": added,
            "already_present": existing, "added_count": len(added),
            "existing_count": len(existing)}


def register_session_questions(session_id, question_ids, db_path=None):
    """Persist the exact Rank Estudos items assigned to a session, in order."""
    context = get_session_context(session_id, db_path=db_path)
    if not context["active"]:
        raise ValueError("A sessão já foi encerrada.")
    ids = []
    for value in question_ids or []:
        question_id = " ".join(str(value or "").split())[:160]
        if question_id and question_id not in ids:
            ids.append(question_id)
        if len(ids) >= 20:
            break
    if not ids:
        raise ValueError("Informe pelo menos uma questão para a sessão.")
    with _db(db_path) as conn:
        existing = conn.execute("SELECT COUNT(*) FROM session_questions WHERE session_id=?",
                                (int(session_id),)).fetchone()[0]
        if existing:
            raise ValueError("A sessão já possui questões atribuídas.")
        stamp = _iso()
        conn.executemany(
            "INSERT INTO session_questions(session_id,question_id,position,assigned_at) VALUES(?,?,?,?)",
            [(int(session_id), qid, index, stamp) for index, qid in enumerate(ids, 1)],
        )
        return {"session_id": int(session_id), "question_ids": ids, "total": len(ids)}


def create_learning_path(session_id, subject, topic, material_id=None,
                         lesson_status="not_generated", summary_path="",
                         summary_status="not_generated", flashcards_path="",
                         flashcards_status="not_generated", db_path=None):
    """Attach the teaching artifacts and Rank questions to one tracked session."""
    context = get_session_context(session_id, db_path=db_path)
    if not context["active"]:
        raise ValueError("Não é possível vincular um fluxo a uma sessão encerrada.")
    if str(context["subject"]).casefold() != str(subject).casefold():
        raise ValueError("A matéria do fluxo não corresponde à sessão.")
    session_topic = str(context.get("topic") or "")
    requested_topic = str(topic or "")
    if session_topic and session_topic.casefold() != requested_topic.casefold():
        raise ValueError("O assunto do fluxo não corresponde à sessão.")
    topic_scope = "topic" if session_topic else "subject"
    allowed = {
        "lesson": {"not_generated", "shown", "unavailable"},
        "summary": {"not_generated", "saved", "failed"},
        "flashcards": {"not_generated", "exported", "synced", "sync_failed", "failed"},
    }
    if lesson_status not in allowed["lesson"]:
        raise ValueError("Status de aula inválido.")
    if summary_status not in allowed["summary"]:
        raise ValueError("Status de resumo inválido.")
    if flashcards_status not in allowed["flashcards"]:
        raise ValueError("Status de flashcards inválido.")
    with _db(db_path) as conn:
        question_count = conn.execute(
            "SELECT COUNT(*) FROM session_questions WHERE session_id=?", (int(session_id),)
        ).fetchone()[0]
        if question_count < 1:
            raise ValueError("O fluxo precisa ter pelo menos uma questão atribuída.")
        if material_id is not None:
            material = conn.execute(
                "SELECT id FROM study_materials WHERE id=?", (int(material_id),)
            ).fetchone()
            if not material:
                raise ValueError("O material vinculado não existe na biblioteca.")
        cur = conn.execute(
            """INSERT INTO learning_paths(
                   session_id,subject,topic,topic_scope,material_id,lesson_status,summary_path,
                   summary_status,flashcards_path,flashcards_status,question_count,created_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (int(session_id), str(subject)[:100], requested_topic[:160], topic_scope,
             int(material_id) if material_id is not None else None,
             lesson_status, str(summary_path or "")[:2000], summary_status,
             str(flashcards_path or "")[:2000], flashcards_status,
             int(question_count), _iso()),
        )
        return {"learning_path_id": cur.lastrowid, "session_id": int(session_id),
                "question_count": int(question_count), "lesson_status": lesson_status,
                "summary_status": summary_status, "flashcards_status": flashcards_status}


def get_learning_path(session_id, db_path=None):
    with _db(db_path) as conn:
        row = conn.execute(
            """SELECT lp.*,se.started_at,se.ended_at,se.goal,se.planned_minutes,
                      (SELECT COUNT(*) FROM session_questions q
                       WHERE q.session_id=lp.session_id AND q.answered_at IS NOT NULL) AS answered_count,
                      (SELECT SUM(is_correct) FROM session_questions q
                       WHERE q.session_id=lp.session_id AND q.answered_at IS NOT NULL) AS correct_count
               FROM learning_paths lp JOIN sessions se ON se.id=lp.session_id
               WHERE lp.session_id=?""", (int(session_id),)
        ).fetchone()
        return dict(row) if row else None


def get_remediation_origin_session(remediation_id, db_path=None):
    """Find the original practice session that produced a remediation entry."""
    with _db(db_path) as conn:
        row = conn.execute(
            """SELECT COALESCE(a.session_id,sa.session_id) AS session_id
               FROM remediations r
               LEFT JOIN attempts a ON a.id=r.attempt_id
               LEFT JOIN subject_attempts sa ON sa.id=r.subject_attempt_id
               WHERE r.id=?""", (int(remediation_id),)
        ).fetchone()
        return int(row["session_id"]) if row and row["session_id"] is not None else None


def unresolved_remediations_for_session(session_id, db_path=None):
    """Return wrong-answer recovery items that still block normal path progression."""
    with _db(db_path) as conn:
        rows = conn.execute(
            """SELECT r.id AS remediation_id,r.question_id,r.status
               FROM remediations r
               LEFT JOIN attempts a ON a.id=r.attempt_id
               LEFT JOIN subject_attempts sa ON sa.id=r.subject_attempt_id
               WHERE COALESCE(a.session_id,sa.session_id)=?
                 AND r.status IN ('pending','in_progress','awaiting_followup','needs_more_practice')
               ORDER BY r.created_at,r.id""",
            (int(session_id),),
        ).fetchall()
        return [dict(row) for row in rows]


def next_learning_question(session_id, db_path=None):
    """Return the next unanswered question ID in the order assigned at session start."""
    with _db(db_path) as conn:
        row = conn.execute(
            """SELECT question_id,position FROM session_questions
               WHERE session_id=? AND answered_at IS NULL ORDER BY position LIMIT 1""",
            (int(session_id),),
        ).fetchone()
        return dict(row) if row else None


def get_session_question(session_id, question_id, db_path=None):
    with _db(db_path) as conn:
        row = conn.execute(
            """SELECT question_id,position,assigned_at,answered_at,is_correct
               FROM session_questions WHERE session_id=? AND question_id=?""",
            (int(session_id), str(question_id)),
        ).fetchone()
        return dict(row) if row else None


def _mark_session_question(conn, session_id, question_id, correct):
    cur = conn.execute(
        """UPDATE session_questions SET answered_at=?,is_correct=?
           WHERE session_id=? AND question_id=? AND answered_at IS NULL""",
        (_iso(), int(bool(correct)), int(session_id), str(question_id)),
    )
    if not cur.rowcount:
        raise ValueError("A questão não pertence à sessão ou já foi respondida.")


def record_attempt(subject, topic, correct, difficulty=3, confidence=None,
                   error_type="", question="", explanation="", source="", session_id=None,
                   db_path=None):
    session_question_id = ""
    if session_id is not None:
        context = get_session_context(session_id, db_path=db_path)
        if not context["active"]:
            raise ValueError("A sessão já foi encerrada.")
        if str(context.get("subject") or "").casefold() != str(subject or "").casefold():
            raise ValueError("A matéria não corresponde à sessão.")
        if str(context.get("topic") or "").casefold() != str(topic or "").casefold():
            raise ValueError("O assunto não corresponde à sessão.")
        raw_question = str(question or "")
        if raw_question.startswith("Rank Estudos "):
            session_question_id = raw_question[len("Rank Estudos "):].strip()
            assigned = get_session_question(session_id, session_question_id, db_path=db_path)
            if not assigned:
                raise ValueError("A questão não foi atribuída a esta sessão.")
            if assigned.get("answered_at"):
                raise ValueError("Esta questão já foi respondida nesta sessão.")
    with _db(db_path) as conn:
        row = _topic(conn, subject, topic, source)
        difficulty = max(1, min(5, int(difficulty)))
        confidence = None if confidence is None else max(1, min(5, int(confidence)))
        stamp = _iso()
        cur = conn.execute(
            """INSERT INTO attempts(topic_id,is_correct,difficulty,confidence,error_type,
               question,explanation,source,created_at,session_id) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (row["id"], int(bool(correct)), difficulty, confidence,
             str(error_type or "")[:80], str(question or "")[:1200],
             str(explanation or "")[:2000], str(source or "")[:300], stamp,
             int(session_id) if session_id is not None else None),
        )
        if session_id is not None and session_question_id:
            _mark_session_question(conn, session_id, session_question_id, correct)
        mastery, total, hits = _refresh_topic(conn, row["id"])
        quality = (1 if not correct else
                   5 if confidence is not None and confidence >= 4 else
                   4 if confidence == 3 else 3)
        due, interval = _schedule(conn, row["id"], quality)
        return {"attempt_id": cur.lastrowid, "subject": subject, "topic": row["name"],
                "correct": bool(correct), "attempts": total, "correct_total": hits,
                "mastery": mastery, "review_due": due.isoformat(timespec="seconds"),
                "review_interval_days": interval, "error_type": error_type or ""}


def record_subject_attempt(session_id, subject, question_id, correct, difficulty=3,
                           confidence=None, explanation="", source="", db_path=None):
    """Record a question under a subject only, without inventing a syllabus topic.

    A session and question ID make the operation idempotent: resubmitting the same
    question in the same session cannot inflate the score.
    """
    context = get_session_context(session_id, db_path=db_path)
    if not context["active"]:
        raise ValueError("A sessão já foi encerrada.")
    if context.get("topic"):
        raise ValueError("Esta sessão possui um assunto específico; use record_attempt.")
    if str(context.get("subject") or "").casefold() != str(subject or "").casefold():
        raise ValueError("A matéria não corresponde à sessão.")
    question_id = " ".join(str(question_id or "").split())[:160]
    if not question_id:
        raise ValueError("Informe o identificador da questão.")
    difficulty = max(1, min(5, int(difficulty)))
    confidence = None if confidence is None else max(1, min(5, int(confidence)))
    assigned = get_session_question(session_id, question_id, db_path=db_path)
    if not assigned:
        raise ValueError("A questão não foi atribuída a esta sessão.")
    if assigned.get("answered_at"):
        raise ValueError("Esta questão já foi respondida nesta sessão.")
    with _db(db_path) as conn:
        subject_row = _subject(conn, subject)
        stamp = _iso()
        inserted = conn.execute(
            """INSERT OR IGNORE INTO subject_attempts
               (session_id,subject_id,question_id,is_correct,difficulty,confidence,
                explanation,source,created_at) VALUES(?,?,?,?,?,?,?,?,?)""",
            (int(session_id), subject_row["id"], question_id, int(bool(correct)),
             difficulty, confidence, str(explanation or "")[:2000],
             str(source or "")[:300], stamp),
        )
        row = conn.execute(
            """SELECT is_correct FROM subject_attempts
               WHERE session_id=? AND question_id=?""",
            (int(session_id), question_id),
        ).fetchone()
        totals = conn.execute(
            """SELECT COUNT(*) AS attempts,COALESCE(SUM(is_correct),0) AS hits
               FROM subject_attempts WHERE session_id=?""", (int(session_id),)
        ).fetchone()
        recorded = bool(inserted.rowcount)
        if recorded:
            _mark_session_question(conn, session_id, question_id, correct)
        n, hits = int(totals["attempts"]), int(totals["hits"])
        return {"recorded": recorded, "already_recorded": not recorded,
                "attempt_id": inserted.lastrowid if recorded else None,
                "subject": subject_row["name"], "question_id": question_id,
                "correct": bool(row["is_correct"]), "attempts": n,
                "correct_total": hits, "accuracy": round(100.0 * hits / n, 1) if n else 0.0}


def recent_subject_question_ids(subject, limit=100, db_path=None):
    """Recent Rank Estudos IDs already attempted in a subject, across its topics."""
    with _db(db_path) as conn:
        row = conn.execute("SELECT id FROM subjects WHERE name=? COLLATE NOCASE",
                           (str(subject or ""),)).fetchone()
        if not row:
            return []
        rows = conn.execute(
            """SELECT question,created_at FROM attempts a JOIN topics t ON t.id=a.topic_id
               WHERE t.subject_id=? AND question LIKE 'Rank Estudos %'
               UNION ALL
               SELECT 'Rank Estudos ' || question_id AS question,created_at
               FROM subject_attempts WHERE subject_id=?
               ORDER BY created_at DESC LIMIT ?""",
            (row["id"], row["id"], max(1, min(200, int(limit)))),
        ).fetchall()
        prefix = "Rank Estudos "
        return [str(r["question"])[len(prefix):] for r in rows
                if str(r["question"] or "").startswith(prefix)]


def create_remediation(*, question_id, question_text, selected_answer, correct_answer,
                       official_explanation, difficulty="medium", source_url="",
                       answer_source_url="", attempt_id=None, subject_attempt_id=None,
                       subject=None, topic=None, error_type="", db_path=None):
    """Queue focused teaching after a verified wrong answer; never infer why it happened."""
    if bool(attempt_id) == bool(subject_attempt_id):
        raise ValueError("Vincule a remediação a exatamente uma tentativa registrada.")
    question_id = " ".join(str(question_id or "").split())[:160]
    if not question_id:
        raise ValueError("A questão precisa ter um identificador.")
    with _db(db_path) as conn:
        if attempt_id is not None:
            row = conn.execute(
                """SELECT a.id,a.is_correct,a.question,t.id AS topic_id,t.name AS topic,
                          s.id AS subject_id,s.name AS subject
                   FROM attempts a JOIN topics t ON t.id=a.topic_id
                   JOIN subjects s ON s.id=t.subject_id WHERE a.id=?""",
                (int(attempt_id),),
            ).fetchone()
            if not row or bool(row["is_correct"]):
                raise ValueError("A remediação exige uma tentativa incorreta existente.")
            if not str(row["question"] or "").endswith(question_id):
                raise ValueError("O identificador da questão não corresponde à tentativa.")
            subject_id, topic_id = row["subject_id"], row["topic_id"]
            subject_name, topic_name = row["subject"], row["topic"]
            subject_attempt_id = None
        else:
            row = conn.execute(
                """SELECT sa.id,sa.is_correct,sa.question_id,s.id AS subject_id,s.name AS subject
                   FROM subject_attempts sa JOIN subjects s ON s.id=sa.subject_id WHERE sa.id=?""",
                (int(subject_attempt_id),),
            ).fetchone()
            if not row or bool(row["is_correct"]):
                raise ValueError("A remediação exige uma tentativa incorreta existente.")
            if row["question_id"] != question_id:
                raise ValueError("O identificador da questão não corresponde à tentativa.")
            subject_id, topic_id = row["subject_id"], None
            subject_name, topic_name = row["subject"], ""
            attempt_id = None
        cur = conn.execute(
            """INSERT INTO remediations
               (attempt_id,subject_attempt_id,subject_id,topic_id,question_id,question_text,
                selected_answer,correct_answer,official_explanation,difficulty,source_url,
                answer_source_url,error_type,status,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,'pending',?)""",
            (int(attempt_id) if attempt_id is not None else None,
             int(subject_attempt_id) if subject_attempt_id is not None else None,
             subject_id, topic_id, question_id, str(question_text or "")[:16000],
             str(selected_answer or "")[:1].upper(), str(correct_answer or "")[:1].upper(),
             str(official_explanation or "")[:4000], str(difficulty or "medium")[:20],
             str(source_url or "")[:1000], str(answer_source_url or "")[:1000],
             str(error_type or "")[:80], _iso()),
        )
        return {"remediation_id": cur.lastrowid, "subject": subject_name,
                "topic": topic_name, "question_id": question_id, "status": "pending"}


def list_remediations(status="pending", limit=10, db_path=None):
    allowed = {"pending", "in_progress", "awaiting_followup", "reinforced", "needs_more_practice"}
    state = str(status or "pending").strip().lower()
    with _db(db_path) as conn:
        sql = """SELECT r.id AS remediation_id,r.question_id,r.status,r.created_at,
                        r.started_at,r.completed_at,r.followup_session_id,r.followup_question_id,
                        r.error_type,s.name AS subject,t.name AS topic
                 FROM remediations r JOIN subjects s ON s.id=r.subject_id
                 LEFT JOIN topics t ON t.id=r.topic_id"""
        args = []
        if state != "all":
            if state not in allowed:
                raise ValueError("Status de remediação inválido.")
            sql += " WHERE r.status=?"
            args.append(state)
        sql += " ORDER BY r.created_at DESC,r.id DESC LIMIT ?"
        args.append(max(1, min(50, int(limit))))
        return [dict(row) for row in conn.execute(sql, args).fetchall()]


def get_remediation(remediation_id=None, db_path=None):
    with _db(db_path) as conn:
        if remediation_id is None:
            row = conn.execute(
                """SELECT r.*,s.name AS subject,t.name AS topic
                   FROM remediations r JOIN subjects s ON s.id=r.subject_id
                   LEFT JOIN topics t ON t.id=r.topic_id
                   WHERE r.status='pending' ORDER BY r.created_at ASC,r.id ASC LIMIT 1"""
            ).fetchone()
        else:
            row = conn.execute(
                """SELECT r.*,s.name AS subject,t.name AS topic
                   FROM remediations r JOIN subjects s ON s.id=r.subject_id
                   LEFT JOIN topics t ON t.id=r.topic_id WHERE r.id=?""",
                (int(remediation_id),),
            ).fetchone()
        return dict(row) if row else None


def begin_remediation(remediation_id=None, db_path=None):
    with _db(db_path) as conn:
        if remediation_id is None:
            row = conn.execute(
                "SELECT id FROM remediations WHERE status='pending' ORDER BY created_at ASC,id ASC LIMIT 1"
            ).fetchone()
        else:
            row = conn.execute("SELECT id FROM remediations WHERE id=?", (int(remediation_id),)).fetchone()
        if not row:
            raise ValueError("Não há remediação pendente com esse identificador.")
        cur = conn.execute(
            """UPDATE remediations SET status='in_progress',started_at=COALESCE(started_at,?)
               WHERE id=? AND status IN ('pending','awaiting_followup')""",
            (_iso(), int(row["id"])),
        )
        if not cur.rowcount:
            raise ValueError("Essa remediação já está em andamento ou foi concluída.")
    return get_remediation(int(row["id"]), db_path=db_path)


def set_remediation_followup(remediation_id, session_id, question_id, lesson_result="", db_path=None):
    context = get_session_context(session_id, db_path=db_path)
    if not context["active"]:
        raise ValueError("A sessão de reforço precisa estar ativa.")
    question_id = " ".join(str(question_id or "").split())[:160]
    if not get_session_question(session_id, question_id, db_path=db_path):
        raise ValueError("A questão de reforço não foi atribuída à sessão.")
    with _db(db_path) as conn:
        row = conn.execute("SELECT status,subject_id,topic_id FROM remediations WHERE id=?",
                           (int(remediation_id),)).fetchone()
        if not row or row["status"] != "in_progress":
            raise ValueError("A remediação não está em andamento.")
        subject_row = conn.execute("SELECT name FROM subjects WHERE id=?", (row["subject_id"],)).fetchone()
        if not subject_row or str(context.get("subject") or "").casefold() != str(subject_row["name"]).casefold():
            raise ValueError("A matéria da sessão não corresponde à remediação.")
        topic_row = conn.execute("SELECT name FROM topics WHERE id=?", (row["topic_id"],)).fetchone() if row["topic_id"] else None
        expected_topic = topic_row["name"] if topic_row else ""
        actual_topic = str(context.get("topic") or "").casefold()
        if actual_topic and actual_topic != str(expected_topic or "").casefold():
            raise ValueError("O assunto da sessão não corresponde à remediação.")
        conn.execute(
            """UPDATE remediations SET status='in_progress',followup_session_id=?,
               followup_question_id=?,lesson_result=? WHERE id=?""",
            (int(session_id), question_id, str(lesson_result or "")[:500], int(remediation_id)),
        )
    return get_remediation(remediation_id, db_path=db_path)


def defer_remediation(remediation_id, lesson_result="", db_path=None):
    with _db(db_path) as conn:
        cur = conn.execute(
            """UPDATE remediations SET status='pending',followup_session_id=NULL,
               followup_question_id='',lesson_result=? WHERE id=? AND status='in_progress'""",
            (str(lesson_result or "")[:500], int(remediation_id)),
        )
        if not cur.rowcount:
            raise ValueError("Não foi possível devolver a remediação à fila pendente.")
    return get_remediation(remediation_id, db_path=db_path)


def resolve_remediation(remediation_id, session_id, question_id, correct, db_path=None):
    with _db(db_path) as conn:
        row = conn.execute("SELECT * FROM remediations WHERE id=?", (int(remediation_id),)).fetchone()
        if not row:
            raise ValueError("Remediação não encontrada.")
        if row["status"] != "in_progress":
            raise ValueError("A remediação não está aguardando essa resposta.")
        if int(row["followup_session_id"] or 0) != int(session_id):
            raise ValueError("A sessão não corresponde ao exercício de reforço.")
        if row["followup_question_id"] != str(question_id):
            raise ValueError("A questão não corresponde ao exercício de reforço.")
        assigned = get_session_question(session_id, question_id, db_path=db_path)
        if not assigned or not assigned.get("answered_at"):
            raise ValueError("A resposta do exercício de reforço ainda não foi registrada.")
        state = "reinforced" if bool(correct) else "needs_more_practice"
        conn.execute(
            "UPDATE remediations SET status=?,completed_at=? WHERE id=?",
            (state, _iso(), int(remediation_id)),
        )
        return {"remediation_id": int(remediation_id), "status": state,
                "reinforced": bool(correct)}


def record_review(topic_id, quality, db_path=None):
    quality = max(0, min(5, int(quality)))
    with _db(db_path) as conn:
        row = conn.execute(
            """SELECT t.id,t.name,s.name AS subject FROM topics t
               JOIN subjects s ON s.id=t.subject_id WHERE t.id=?""", (int(topic_id),)
        ).fetchone()
        if not row:
            raise ValueError("Revisão não encontrada.")
        previous = conn.execute("SELECT due_at FROM reviews WHERE topic_id=?", (row["id"],)).fetchone()
        due, interval = _schedule(conn, row["id"], quality)
        conn.execute(
            """INSERT INTO review_history(topic_id,quality,previous_due_at,next_due_at,interval_days,created_at)
               VALUES(?,?,?,?,?,?)""",
            (row["id"], quality, previous["due_at"] if previous else None,
             due.isoformat(timespec="seconds"), interval, _iso()),
        )
        return {"subject": row["subject"], "topic": row["name"], "quality": quality,
                "next_review": due.isoformat(timespec="seconds"), "interval_days": interval}


def due_reviews(limit=12, db_path=None):
    now = _iso()
    with _db(db_path) as conn:
        rows = conn.execute(
            """SELECT r.id AS review_id,r.due_at,r.interval_days,r.repetitions,
                      t.id AS topic_id,t.name AS topic,t.mastery,t.attempts,
                      s.name AS subject
               FROM reviews r JOIN topics t ON t.id=r.topic_id
               JOIN subjects s ON s.id=t.subject_id
               WHERE r.due_at<=? ORDER BY r.due_at ASC,t.mastery ASC LIMIT ?""",
            (now, max(1, min(50, int(limit)))),
        ).fetchall()
        return [dict(row) for row in rows]


def dashboard(db_path=None):
    with _db(db_path) as conn:
        subjects = conn.execute(
            """SELECT s.name,COALESCE(ts.topics,0) AS topics,
                      ts.avg_mastery,
                      COALESCE(ts.attempts,0)+COALESCE(sa.attempts,0) AS attempts,
                      COALESCE(ts.correct,0)+COALESCE(sa.correct,0) AS correct_answers,
                      COALESCE(sa.attempts,0) AS general_attempts,
                      CASE WHEN COALESCE(ts.attempts,0)+COALESCE(sa.attempts,0)>0
                           THEN ROUND(100.0*(COALESCE(ts.correct,0)+COALESCE(sa.correct,0))/
                             (COALESCE(ts.attempts,0)+COALESCE(sa.attempts,0)),1)
                           ELSE NULL END AS accuracy
               FROM subjects s
               LEFT JOIN (
                   SELECT subject_id,COUNT(*) AS topics,
                          ROUND(AVG(NULLIF(mastery,0)),1) AS avg_mastery,
                          SUM(attempts) AS attempts,SUM(correct) AS correct
                   FROM topics GROUP BY subject_id
               ) ts ON ts.subject_id=s.id
               LEFT JOIN (
                   SELECT subject_id,COUNT(*) AS attempts,SUM(is_correct) AS correct
                   FROM subject_attempts GROUP BY subject_id
               ) sa ON sa.subject_id=s.id
               ORDER BY s.name"""
        ).fetchall()
        due = conn.execute("SELECT COUNT(*) FROM reviews WHERE due_at<=?", (_iso(),)).fetchone()[0]
        today = _now().date().isoformat()
        studied = conn.execute(
            "SELECT (SELECT COUNT(*) FROM attempts WHERE substr(created_at,1,10)=?) + "
            "(SELECT COUNT(*) FROM subject_attempts WHERE substr(created_at,1,10)=?)",
            (today, today),
        ).fetchone()[0]
        sessions = conn.execute(
            """SELECT COUNT(*) AS n,COALESCE(SUM(actual_minutes),0) AS mins
               FROM sessions WHERE substr(started_at,1,10)=? AND ended_at IS NOT NULL""",
            (today,),
        ).fetchone()
        reviews_done = conn.execute(
            "SELECT COUNT(*) FROM review_history WHERE substr(created_at,1,10)=?", (today,)
        ).fetchone()[0]
        pending_remediations = conn.execute(
            "SELECT COUNT(*) FROM remediations WHERE status='pending'"
        ).fetchone()[0]
        active_remediations = conn.execute(
            "SELECT COUNT(*) FROM remediations WHERE status='in_progress'"
        ).fetchone()[0]
        weakest = conn.execute(
            """SELECT s.name AS subject,t.name AS topic,t.mastery,t.attempts
               FROM topics t JOIN subjects s ON s.id=t.subject_id
               WHERE t.attempts>0 ORDER BY t.mastery ASC,t.last_studied ASC LIMIT 5"""
        ).fetchall()
        now_dt = _now()
        recent_start = _iso(now_dt - timedelta(days=7))
        previous_start = _iso(now_dt - timedelta(days=14))
        topic_trends = conn.execute(
            """SELECT s.name AS subject,t.name AS topic,
                      SUM(CASE WHEN a.created_at>=? THEN 1 ELSE 0 END) AS recent_attempts,
                      SUM(CASE WHEN a.created_at>=? THEN a.is_correct ELSE 0 END) AS recent_correct,
                      SUM(CASE WHEN a.created_at<? AND a.created_at>=? THEN 1 ELSE 0 END) AS previous_attempts,
                      SUM(CASE WHEN a.created_at<? AND a.created_at>=? THEN a.is_correct ELSE 0 END) AS previous_correct
               FROM attempts a JOIN topics t ON t.id=a.topic_id
               JOIN subjects s ON s.id=t.subject_id
               WHERE a.created_at>=? GROUP BY t.id
               HAVING recent_attempts>0
               ORDER BY recent_attempts DESC,t.mastery ASC LIMIT 8""",
            (recent_start, recent_start, recent_start, previous_start,
             recent_start, previous_start, previous_start),
        ).fetchall()
        trends = []
        for row in topic_trends:
            item = dict(row)
            item["recent_accuracy"] = round(100.0 * item["recent_correct"] / item["recent_attempts"], 1)
            item["previous_accuracy"] = (
                round(100.0 * item["previous_correct"] / item["previous_attempts"], 1)
                if item["previous_attempts"] else None
            )
            item["accuracy_delta"] = (
                round(item["recent_accuracy"] - item["previous_accuracy"], 1)
                if item["previous_accuracy"] is not None else None
            )
            trends.append(item)
        activity = conn.execute(
            """SELECT day,COUNT(*) AS attempts,SUM(is_correct) AS correct
               FROM (
                   SELECT substr(created_at,1,10) AS day,is_correct FROM attempts WHERE created_at>=?
                   UNION ALL
                   SELECT substr(created_at,1,10) AS day,is_correct FROM subject_attempts WHERE created_at>=?
               ) GROUP BY day ORDER BY day""",
            (recent_start, recent_start),
        ).fetchall()
        total_topics = conn.execute("SELECT COUNT(*) FROM topics").fetchone()[0]
        completed_simulados = conn.execute(
            "SELECT COUNT(*) FROM sessions WHERE ended_at IS NOT NULL AND goal LIKE 'Simulado%'"
        ).fetchone()[0]
        today_simulados = conn.execute(
            "SELECT COUNT(*) FROM sessions WHERE substr(started_at,1,10)=? AND goal LIKE 'Simulado%'",
            (today,),
        ).fetchone()[0]
        active_learning_paths = conn.execute(
            "SELECT COUNT(*) FROM learning_paths WHERE finished_at IS NULL"
        ).fetchone()[0]
        completed_learning_paths = conn.execute(
            "SELECT COUNT(*) FROM learning_paths WHERE finished_at IS NOT NULL"
        ).fetchone()[0]
        return {"subjects": [dict(r) for r in subjects], "due_reviews": int(due),
                "attempts_today": int(studied), "reviews_today": int(reviews_done),
                "pending_remediations": int(pending_remediations),
                "active_remediations": int(active_remediations),
                "sessions_today": int(sessions["n"]),
                "minutes_today": int(sessions["mins"]), "topics_total": int(total_topics),
                "weakest_topics": [dict(r) for r in weakest],
                "topic_trends": trends, "activity_7d": [dict(r) for r in activity],
                "simulados_total": int(completed_simulados), "simulados_today": int(today_simulados),
                "active_learning_paths": int(active_learning_paths),
                "completed_learning_paths": int(completed_learning_paths)}


def list_topics(subject=None, db_path=None):
    with _db(db_path) as conn:
        sql = """SELECT s.name AS subject,t.id,t.name,t.parent_id,t.source,t.attempts,
                        t.correct,t.mastery,t.last_studied
                 FROM topics t JOIN subjects s ON s.id=t.subject_id"""
        args = []
        if subject:
            sql += " WHERE s.name=? COLLATE NOCASE"
            args.append(subject)
        sql += " ORDER BY s.name,t.parent_id,t.name"
        return [dict(r) for r in conn.execute(sql, args).fetchall()]


def start_session(subject, topic="", goal="", planned_minutes=0, db_path=None):
    with _db(db_path) as conn:
        s = _subject(conn, subject)
        topic_id = None
        if topic:
            topic_id = _topic(conn, subject, topic)["id"]
        cur = conn.execute(
            """INSERT INTO sessions(subject_id,topic_id,goal,planned_minutes,started_at)
               VALUES(?,?,?,?,?)""",
            (s["id"], topic_id, str(goal or "")[:500],
             max(0, min(720, int(planned_minutes or 0))), _iso()),
        )
        return {"session_id": cur.lastrowid, "subject": subject, "topic": topic,
                "started_at": _iso()}


def get_session_context(session_id, db_path=None):
    """Return the persisted subject/topic for a session; never infer its curriculum."""
    with _db(db_path) as conn:
        row = conn.execute(
            """SELECT se.id AS session_id,se.goal,se.started_at,se.ended_at,
                      sub.name AS subject,t.name AS topic
               FROM sessions se JOIN subjects sub ON sub.id=se.subject_id
               LEFT JOIN topics t ON t.id=se.topic_id WHERE se.id=?""",
            (int(session_id),),
        ).fetchone()
        if not row:
            raise ValueError("Sessão inexistente.")
        result = dict(row)
        result["active"] = not bool(result.get("ended_at"))
        return result


def recent_question_ids(subject, topic, limit=40, db_path=None):
    """Question IDs already attempted in this exact topic, newest first."""
    with _db(db_path) as conn:
        row = conn.execute(
            """SELECT t.id FROM topics t JOIN subjects s ON s.id=t.subject_id
               WHERE s.name=? COLLATE NOCASE AND t.name=? COLLATE NOCASE""",
            (str(subject or ""), str(topic or "")),
        ).fetchone()
        if not row:
            return []
        rows = conn.execute(
            "SELECT question FROM attempts WHERE topic_id=? AND question LIKE 'Rank Estudos %' "
            "ORDER BY created_at DESC,id DESC LIMIT ?",
            (row["id"], max(1, min(100, int(limit)))),
        ).fetchall()
        prefix = "Rank Estudos "
        return [str(r["question"])[len(prefix):] for r in rows
                if str(r["question"] or "").startswith(prefix)]


def finish_session(session_id, actual_minutes, notes="", db_path=None):
    with _db(db_path) as conn:
        cur = conn.execute(
            """UPDATE sessions SET ended_at=?,actual_minutes=?,notes=?
               WHERE id=? AND ended_at IS NULL""",
            (_iso(), max(0, min(1440, int(actual_minutes))), str(notes or "")[:2000],
             int(session_id)),
        )
        if not cur.rowcount:
            raise ValueError("Sessão inexistente ou já encerrada.")
        conn.execute(
            "UPDATE learning_paths SET finished_at=? WHERE session_id=? AND finished_at IS NULL",
            (_iso(), int(session_id)),
        )
        # A reinforcement question left unanswered when a session is closed
        # returns to the pending queue; it is never scored as incorrect or mastered.
        conn.execute(
            """UPDATE remediations SET status='pending',followup_session_id=NULL,
               followup_question_id='' WHERE followup_session_id=? AND status='in_progress'
               AND NOT EXISTS (
                   SELECT 1 FROM session_questions q
                   WHERE q.session_id=? AND q.question_id=remediations.followup_question_id
                     AND q.answered_at IS NOT NULL
               )""",
            (int(session_id), int(session_id)),
        )
        row = conn.execute(
            """SELECT s.goal,sub.name AS subject,t.name AS topic
               FROM sessions s JOIN subjects sub ON sub.id=s.subject_id
               LEFT JOIN topics t ON t.id=s.topic_id WHERE s.id=?""",
            (int(session_id),),
        ).fetchone()
        assigned = conn.execute(
            """SELECT COUNT(*) AS total,
                      SUM(CASE WHEN answered_at IS NOT NULL THEN 1 ELSE 0 END) AS answered,
                      SUM(CASE WHEN is_correct=1 THEN 1 ELSE 0 END) AS hits,
                      SUM(CASE WHEN is_correct=0 THEN 1 ELSE 0 END) AS misses
               FROM session_questions WHERE session_id=?""", (int(session_id),)
        ).fetchone()
        assigned_total = int(assigned["total"] or 0)
        if assigned_total:
            total = int(assigned["answered"] or 0)
            hits = int(assigned["hits"] or 0)
            misses = int(assigned["misses"] or 0)
            blanks = assigned_total - total
        else:
            scored = conn.execute(
                """SELECT COUNT(*) AS n,COALESCE(SUM(is_correct),0) AS hits
                   FROM (SELECT is_correct FROM attempts WHERE session_id=?
                         UNION ALL SELECT is_correct FROM subject_attempts WHERE session_id=?)""",
                (int(session_id), int(session_id)),
            ).fetchone()
            total, hits = int(scored["n"]), int(scored["hits"])
            misses, blanks = total - hits, 0
        return {"session_id": int(session_id), "subject": row["subject"],
                "topic": row["topic"] or "", "goal": row["goal"],
                "actual_minutes": max(0, min(1440, int(actual_minutes))),
                "questions_total": assigned_total, "attempts": total,
                "correct_total": hits, "incorrect_total": misses,
                "unanswered_total": blanks,
                "accuracy": round(100.0 * hits / total, 1) if total else None}



def next_practice(db_path=None):
    """Choose one evidence-based target: pending error remediation, overdue review, weak topic, then untested topic."""
    remediation = get_remediation(db_path=db_path)
    if remediation:
        return {
            "subject": remediation["subject"], "topic": remediation.get("topic") or "",
            "remediation_id": remediation["id"], "question_id": remediation["question_id"],
            "mastery": None, "attempts": 0, "difficulty": 1,
            "reason": "reforço didático pendente após uma resposta incorreta",
        }
    due = due_reviews(limit=1, db_path=db_path)
    if due:
        row = due[0]
        reason = "revisão espaçada vencida"
    else:
        topics = list_topics(db_path=db_path)
        practiced = sorted(
            [t for t in topics if t["attempts"] > 0],
            key=lambda t: (t["mastery"], t["last_studied"] or ""),
        )
        if practiced:
            row = practiced[0]
            reason = "menor indicador de domínio entre os assuntos avaliados"
        else:
            untested = [t for t in topics if t["attempts"] == 0]
            if not untested:
                return None
            row = untested[0]
            reason = "assunto cadastrado ainda sem diagnóstico"
    mastery = float(row.get("mastery") or 0)
    attempts = int(row.get("attempts") or 0)
    if attempts < 3 or mastery < 25:
        difficulty = 2
    elif mastery < 50:
        difficulty = 3
    elif mastery < 80:
        difficulty = 4
    else:
        difficulty = 5
    return {
        "subject": row["subject"], "topic": row["topic"] if "topic" in row else row["name"],
        "topic_id": row["topic_id"] if "topic_id" in row else row["id"],
        "mastery": round(mastery, 1), "attempts": attempts,
        "difficulty": difficulty, "reason": reason,
    }


def study_plan(limit=8, db_path=None):
    due = due_reviews(limit=50, db_path=db_path)
    topics = list_topics(db_path=db_path)
    pending = due[:max(1, min(20, int(limit)))]
    weakest = sorted(
        [t for t in topics if t["attempts"] > 0],
        key=lambda t: (t["mastery"], t["last_studied"] or ""),
    )
    new_topics = [t for t in topics if t["attempts"] == 0]
    remediations = list_remediations("pending", limit=max(1, min(20, int(limit))), db_path=db_path)
    return {"remediations": remediations, "reviews": pending,
            "weakest": weakest[:3], "untested": new_topics[:3],
            "message": ("Priorize reforços após erros; depois faça revisões vencidas e pratique os assuntos com menor domínio."
                        if remediations or pending or weakest else
                        "Cadastre suas matérias e assuntos para iniciar um diagnóstico real.")}



def record_visual_quiz(payload):
    """Persist a clicked quiz answer only when it carries explicit study metadata.

    Generic visual quizzes remain conversational. A lesson must deliberately
    identify its subject and topic before its answer can enter the learner's
    permanent study history.
    """
    data = dict(payload or {})
    subject = " ".join(str(data.get("subject") or "").split())
    topic = " ".join(str(data.get("topic") or "").split())
    correct = data.get("correct")
    if not subject or not topic or not isinstance(correct, bool):
        return {"recorded": False, "reason": "missing_study_metadata_or_verified_answer"}
    from core.authorization import authorize
    action_class, decision = authorize(
        "study_engine", {"action": "record_attempt"}, source="visual_quiz")
    if decision != "allow":
        return {"recorded": False, "reason": "study_recording_not_authorized",
                "decision": decision, "action_class": action_class}
    result = record_attempt(
        subject, topic, correct,
        difficulty=data.get("difficulty", 3), confidence=None,
        question=data.get("question", ""),
        explanation=data.get("explanation", ""),
        source=data.get("source") or "JARVIS visual lesson",
    )
    result["recorded"] = True
    return result


def register_material(path, title="", subject="", topic="", source="",
                      verified_by_user=False, db_path=None):
    """Register metadata for a user-selected local study file; never copies or executes it."""
    import hashlib
    from pathlib import Path
    raw = Path(str(path or "")).expanduser()
    if raw.is_symlink():
        raise ValueError("Arquivos por link simbólico não são aceitos.")
    resolved = raw.resolve(strict=True)
    if not resolved.is_file():
        raise ValueError("Selecione um arquivo regular.")
    allowed = {".pdf", ".docx", ".txt", ".md", ".pptx", ".xlsx", ".csv", ".png",
               ".jpg", ".jpeg", ".webp"}
    suffix = resolved.suffix.lower()
    if suffix not in allowed:
        raise ValueError("Tipo não permitido para a biblioteca de estudos.")
    size = resolved.stat().st_size
    if size <= 0 or size > 50 * 1024 * 1024:
        raise ValueError("O arquivo deve ter entre 1 byte e 50 MB.")
    digest = hashlib.sha256()
    with resolved.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    sha = digest.hexdigest()
    stamp = _iso()
    with _db(db_path) as conn:
        subject_row = _subject(conn, subject) if subject else None
        topic_row = _topic(conn, subject, topic, source) if subject and topic else None
        if topic and not subject:
            raise ValueError("Informe a matéria junto com o assunto.")
        cur = conn.execute(
            """INSERT INTO study_materials
               (title,path,file_name,file_type,size_bytes,sha256,subject_id,topic_id,
                source,review_status,created_at,last_checked_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (" ".join(str(title or resolved.stem).split())[:180], str(resolved),
             resolved.name[:255], suffix.lstrip("."), size, sha,
             subject_row["id"] if subject_row else None,
             topic_row["id"] if topic_row else None,
             str(source or "")[:300],
             "verified_by_user" if verified_by_user else "reference_only",
             stamp, stamp),
        )
        return {"material_id": cur.lastrowid, "title": " ".join(str(title or resolved.stem).split())[:180],
                "file_name": resolved.name, "file_type": suffix.lstrip("."), "size_bytes": size,
                "sha256": sha, "subject": subject_row["name"] if subject_row else "",
                "topic": topic_row["name"] if topic_row else "",
                "review_status": "verified_by_user" if verified_by_user else "reference_only"}


def list_materials(subject=None, limit=50, db_path=None):
    with _db(db_path) as conn:
        sql = """SELECT m.id,m.title,m.file_name,m.file_type,m.size_bytes,m.sha256,
                        m.source,m.review_status,m.created_at,s.name AS subject,t.name AS topic,
                        m.path,(SELECT COUNT(*) FROM study_material_chunks c
                                WHERE c.material_id=m.id) AS indexed_chunks
                 FROM study_materials m
                 LEFT JOIN subjects s ON s.id=m.subject_id
                 LEFT JOIN topics t ON t.id=m.topic_id"""
        args = []
        if subject:
            sql += " WHERE s.name=? COLLATE NOCASE"
            args.append(str(subject))
        sql += " ORDER BY m.created_at DESC,m.id DESC LIMIT ?"
        args.append(max(1, min(100, int(limit))))
        return [dict(row) for row in conn.execute(sql, args).fetchall()]


def status(db_path=None):
    path = Path(db_path or DB_PATH)
    if not path.exists():
        return {"exists": False, "integrity": "not_initialized", "topics": 0,
                "attempts": 0, "subject_attempts": 0, "materials": 0,
                "material_chunks": 0, "indexed_materials": 0,
                "learning_paths": 0, "active_learning_paths": 0,
                "remediations": 0, "pending_remediations": 0}
    with _db(path) as conn:
        integrity = conn.execute("PRAGMA quick_check").fetchone()[0]
        topics = conn.execute("SELECT COUNT(*) FROM topics").fetchone()[0]
        attempts = conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
        materials = conn.execute("SELECT COUNT(*) FROM study_materials").fetchone()[0]
        material_chunks = conn.execute("SELECT COUNT(*) FROM study_material_chunks").fetchone()[0]
        indexed_materials = conn.execute("SELECT COUNT(DISTINCT material_id) FROM study_material_chunks").fetchone()[0]
        subject_attempts = conn.execute("SELECT COUNT(*) FROM subject_attempts").fetchone()[0]
        remediations = conn.execute("SELECT COUNT(*) FROM remediations").fetchone()[0]
        pending_remediations = conn.execute("SELECT COUNT(*) FROM remediations WHERE status='pending'").fetchone()[0]
        learning_paths = conn.execute("SELECT COUNT(*) FROM learning_paths").fetchone()[0]
        active_learning_paths = conn.execute("SELECT COUNT(*) FROM learning_paths WHERE finished_at IS NULL").fetchone()[0]
        return {"exists": True, "integrity": integrity, "topics": topics,
                "attempts": attempts, "subject_attempts": subject_attempts,
                "materials": materials, "material_chunks": material_chunks,
                "indexed_materials": indexed_materials,
                "learning_paths": learning_paths, "active_learning_paths": active_learning_paths,
                "remediations": remediations, "pending_remediations": pending_remediations}
