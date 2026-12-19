import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).parent / "words.db"


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _context_hash(context_paragraph: str, pos: str = "") -> str:
    norm = " ".join((context_paragraph or "").lower().split())
    payload = f"{pos.lower().strip()}|{norm[:400]}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _ensure_columns(conn: sqlite3.Connection):
    existing_cols = {
        row["name"] for row in conn.execute("PRAGMA table_info(words)").fetchall()
    }
    migrations = {
        "pos": "ALTER TABLE words ADD COLUMN pos TEXT DEFAULT ''",
        "context_note": "ALTER TABLE words ADD COLUMN context_note TEXT DEFAULT ''",
        "context_hash": "ALTER TABLE words ADD COLUMN context_hash TEXT DEFAULT ''",
    }
    for col, sql in migrations.items():
        if col not in existing_cols:
            conn.execute(sql)


def init_db():
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS words (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                lemma TEXT UNIQUE NOT NULL,
                raw_word TEXT NOT NULL,
                pos TEXT DEFAULT '',
                meaning TEXT DEFAULT '',
                synonyms TEXT DEFAULT '[]',
                examples TEXT DEFAULT '[]',
                context_paragraph TEXT DEFAULT '',
                context_note TEXT DEFAULT '',
                context_hash TEXT DEFAULT '',
                source_url TEXT DEFAULT '',
                audio_url TEXT DEFAULT '',
                bookmarked INTEGER DEFAULT 0,
                lookup_count INTEGER DEFAULT 1,
                created_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL
            )
            """
        )
        _ensure_columns(conn)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS digest_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                word_id INTEGER NOT NULL,
                digest_type TEXT NOT NULL,
                sent_at TEXT NOT NULL,
                FOREIGN KEY (word_id) REFERENCES words (id)
            )
            """
        )
        conn.commit()


def upsert_word(
    lemma: str,
    raw_word: str,
    pos: str = "",
    meaning: str = "",
    synonyms: list[str] | None = None,
    examples: list[str] | None = None,
    context_paragraph: str = "",
    context_note: str = "",
    source_url: str = "",
    audio_url: str = "",
) -> dict:
    now = datetime.now().isoformat(timespec="seconds")
    syn_json = json.dumps(synonyms or [])
    ex_json = json.dumps(examples or [])
    ctx_clean = (context_paragraph or "").strip()
    note_clean = (context_note or "").strip()
    ctx_hash = _context_hash(ctx_clean, pos)

    with get_conn() as conn:
        existing = conn.execute(
            "SELECT * FROM words WHERE lemma = ?", (lemma,)
        ).fetchone()

        if existing:
            prev_hash = existing["context_hash"] or ""
            context_changed = bool(ctx_clean) and (ctx_hash != prev_hash)
            should_refresh_sense = context_changed or (
                not (existing["meaning"] or "").strip() and bool(meaning)
            )

            next_raw_word = raw_word if context_changed else (existing["raw_word"] or raw_word)
            next_pos = pos if should_refresh_sense and pos else (existing["pos"] or pos)
            next_meaning = meaning if should_refresh_sense and meaning else (existing["meaning"] or "")
            next_synonyms = syn_json if should_refresh_sense and synonyms else (existing["synonyms"] or "[]")
            next_examples = ex_json if should_refresh_sense and examples else (existing["examples"] or "[]")
            next_audio = audio_url or (existing["audio_url"] or "")
            next_note = note_clean if note_clean else (existing["context_note"] or "")
            next_hash = ctx_hash if ctx_clean else prev_hash

            conn.execute(
                """
                UPDATE words
                SET raw_word = ?,
                    pos = ?,
                    meaning = ?,
                    synonyms = ?,
                    examples = ?,
                    context_paragraph = COALESCE(NULLIF(?, ''), context_paragraph),
                    context_note = ?,
                    context_hash = ?,
                    source_url = COALESCE(NULLIF(?, ''), source_url),
                    audio_url = ?,
                    lookup_count = lookup_count + 1,
                    last_seen_at = ?
                WHERE lemma = ?
                """,
                (
                    next_raw_word,
                    next_pos,
                    next_meaning,
                    next_synonyms,
                    next_examples,
                    ctx_clean,
                    next_note,
                    next_hash,
                    source_url,
                    next_audio,
                    now,
                    lemma,
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO words (
                    lemma, raw_word, pos, meaning, synonyms, examples,
                    context_paragraph, context_note, context_hash,
                    source_url, audio_url, created_at, last_seen_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lemma,
                    raw_word,
                    pos,
                    meaning,
                    syn_json,
                    ex_json,
                    ctx_clean,
                    note_clean,
                    ctx_hash,
                    source_url,
                    audio_url,
                    now,
                    now,
                ),
            )
        conn.commit()

        row = conn.execute(
            "SELECT * FROM words WHERE lemma = ?", (lemma,)
        ).fetchone()
        return _row_to_dict(row)


def set_bookmark(lemma: str, bookmarked: bool = True) -> dict | None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE words SET bookmarked = ? WHERE lemma = ?",
            (1 if bookmarked else 0, lemma),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM words WHERE lemma = ?", (lemma,)
        ).fetchone()
        return _row_to_dict(row) if row else None


def get_bookmarked_lemmas() -> list[str]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT lemma FROM words WHERE bookmarked = 1 ORDER BY lemma"
        ).fetchall()
        return [r["lemma"] for r in rows]


def get_pending_digest_words() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT w.*
            FROM words w
            WHERE w.bookmarked = 1
              AND NOT EXISTS (
                  SELECT 1 FROM digest_log d
                  WHERE d.word_id = w.id AND d.digest_type = 'daily'
              )
            ORDER BY w.last_seen_at DESC
            """
        ).fetchall()
        return [_row_to_dict(r) for r in rows]


def mark_digest_sent(word_ids: list[int], digest_type: str = "daily"):
    now = datetime.now().isoformat(timespec="seconds")
    with get_conn() as conn:
        conn.executemany(
            "INSERT INTO digest_log (word_id, digest_type, sent_at) VALUES (?, ?, ?)",
            [(wid, digest_type, now) for wid in word_ids],
        )
        conn.commit()


def get_tricky_words_for_quiz(limit: int = 10) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT * FROM words
            WHERE lookup_count >= 2 OR bookmarked = 1
            ORDER BY lookup_count DESC, last_seen_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [_row_to_dict(r) for r in rows]


def _row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["synonyms"] = json.loads(d.get("synonyms") or "[]")
    d["examples"] = json.loads(d.get("examples") or "[]")
    d["bookmarked"] = bool(d.get("bookmarked"))
    return d


if __name__ == "__main__":
    init_db()
    print(f"Database initialized at {DB_PATH}")
