import os
from contextlib import asynccontextmanager
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from apscheduler.schedulers.background import BackgroundScheduler

import DB as db
from lookup import lookup_word
from mailer import send_daily_digest, send_weekly_quiz, format_whatsapp_summary

load_dotenv(Path(__file__).parent / ".env")

scheduler = BackgroundScheduler(timezone=os.getenv("TZ", "Asia/Kolkata"))


def run_daily_digest_job(pending: list[dict] | None = None):
    words = pending if pending is not None else db.get_pending_digest_words()
    if not words:
        return {"sent": False, "reason": "No pending bookmarked words."}
    result = send_daily_digest(words)
    if result.get("sent"):
        db.mark_digest_sent([w["id"] for w in words], digest_type="daily")
    return result


def run_weekly_quiz_job():
    if os.getenv("ENABLE_WEEKLY_QUIZ", "true").lower() != "true":
        return {"sent": False, "reason": "Weekly quiz disabled."}
    words = db.get_tricky_words_for_quiz(limit=10)
    if not words:
        return {"sent": False, "reason": "No tricky words yet."}
    return send_weekly_quiz(words)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    scheduler.add_job(
        run_daily_digest_job,
        trigger="cron",
        hour=23,
        minute=59,
        id="daily_digest",
        replace_existing=True,
    )
    quiz_day = os.getenv("QUIZ_DAY", "sun").strip().lower()
    quiz_hour, quiz_minute = 23, 59
    quiz_time = os.getenv("QUIZ_TIME", "23:59").strip()
    if ":" in quiz_time:
        parts = quiz_time.split(":", 1)
        try:
            quiz_hour = int(parts[0])
            quiz_minute = int(parts[1])
        except ValueError:
            pass

    scheduler.add_job(
        run_weekly_quiz_job,
        trigger="cron",
        day_of_week=quiz_day,
        hour=quiz_hour,
        minute=quiz_minute,
        id="weekly_quiz",
        replace_existing=True,
    )
    scheduler.start()
    try:
        yield
    finally:
        scheduler.shutdown(wait=False)


app = FastAPI(title="LexiLens Local Backend", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class LookupRequest(BaseModel):
    word: str
    context_paragraph: str = ""
    source_url: str = ""


class BookmarkRequest(BaseModel):
    lemma: str
    bookmarked: bool = True


@app.get("/health")
def health():
    return {"status": "ok", "service": "LexiLens"}


@app.post("/lookup")
def post_lookup(req: LookupRequest):
    raw_word = req.word.strip()
    if not raw_word:
        raise HTTPException(status_code=400, detail="Word is required.")

    info = lookup_word(raw_word, req.context_paragraph)
    saved = db.upsert_word(
        lemma=info["lemma"],
        raw_word=info["raw_word"],
        pos=info.get("pos", ""),
        meaning=info["meaning"],
        synonyms=info["synonyms"],
        examples=info["examples"],
        context_paragraph=req.context_paragraph.strip(),
        context_note=info.get("context_note", ""),
        source_url=req.source_url.strip(),
        audio_url=info["audio_url"],
    )
    saved["context_note"] = info.get("context_note") or saved.get("context_note", "")
    saved["pos"] = info.get("pos") or saved.get("pos", "")
    saved["source"] = info["source"]
    return saved


@app.post("/bookmark")
def post_bookmark(req: BookmarkRequest):
    lemma = req.lemma.strip().lower()
    if not lemma:
        raise HTTPException(status_code=400, detail="Lemma is required.")
    updated = db.set_bookmark(lemma, req.bookmarked)
    if not updated:
        raise HTTPException(status_code=404, detail="Word not found. Look it up first.")
    return updated


@app.get("/bookmarks")
def get_bookmarks():
    return {"lemmas": db.get_bookmarked_lemmas()}


@app.get("/words")
def list_words(limit: int = 50):
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM words ORDER BY last_seen_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return {"words": [db._row_to_dict(r) for r in rows]}


@app.post("/digest/send")
def trigger_daily_digest():
    pending = db.get_pending_digest_words()
    result = run_daily_digest_job(pending=pending)
    result["whatsapp_preview"] = format_whatsapp_summary(pending)
    return result


@app.post("/quiz/send")
def trigger_weekly_quiz():
    return run_weekly_quiz_job()
