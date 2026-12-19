import os
import re
import smtplib
from email.message import EmailMessage
from html import escape


def _smtp_config() -> dict:
    return {
        "host": os.getenv("SMTP_HOST", "smtp.gmail.com").strip(),
        "port": int(os.getenv("SMTP_PORT", "587")),
        "user": os.getenv("SMTP_USER", "").strip(),
        "password": os.getenv("SMTP_PASS", "").strip(),
        "to_email": os.getenv("DIGEST_TO_EMAIL", "").strip(),
    }


def _send_email(subject: str, text_body: str, html_body: str) -> dict:
    cfg = _smtp_config()
    if not (cfg["user"] and cfg["password"] and cfg["to_email"]):
        return {
            "sent": False,
            "reason": "Missing SMTP_USER, SMTP_PASS, or DIGEST_TO_EMAIL in .env",
        }

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg["user"]
    msg["To"] = cfg["to_email"]
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    with smtplib.SMTP(cfg["host"], cfg["port"], timeout=15) as server:
        server.starttls()
        server.login(cfg["user"], cfg["password"])
        server.send_message(msg)

    return {"sent": True, "to": cfg["to_email"]}


def send_daily_digest(words: list[dict]) -> dict:
    if not words:
        return {"sent": False, "reason": "No pending bookmarked words to send."}

    text_lines = ["LexiLens — Daily Bookmarked Words", "=" * 34, ""]
    html_items = []

    for w in words:
        word = w.get("raw_word") or w.get("lemma") or ""
        meaning = w.get("meaning") or ""
        syns = ", ".join(w.get("synonyms") or [])
        ctx = w.get("context_paragraph") or ""
        src = w.get("source_url") or ""

        text_lines.append(f"- {word}: {meaning}")
        if syns:
            text_lines.append(f"  Synonyms: {syns}")
        if ctx:
            text_lines.append(f"  Context: {ctx}")
        if src:
            text_lines.append(f"  Source: {src}")
        text_lines.append("")

        html_items.append(
            f"<li style='margin-bottom:14px;'>"
            f"<strong>{escape(word)}</strong> — {escape(meaning)}"
            + (f"<br><small><b>Synonyms:</b> {escape(syns)}</small>" if syns else "")
            + (f"<br><small><b>Context:</b> <i>{escape(ctx)}</i></small>" if ctx else "")
            + (f"<br><small><a href='{escape(src)}'>Source</a></small>" if src else "")
            + "</li>"
        )

    subject = f"LexiLens Daily Digest ({len(words)} word{'s' if len(words) != 1 else ''})"
    html_body = (
        "<h2>LexiLens Daily Digest</h2>"
        f"<ul>{''.join(html_items)}</ul>"
    )
    return _send_email(subject, "\n".join(text_lines), html_body)


def _mask_word_in_context(word: str, lemma: str, paragraph: str) -> str:
    if not paragraph:
        return ""
    targets = {t.lower() for t in (word, lemma) if t}
    pattern = re.compile(
        r"\b(" + "|".join(re.escape(t) for t in sorted(targets, key=len, reverse=True)) + r")[a-z]*\b",
        re.IGNORECASE,
    )
    masked = pattern.sub("_____", paragraph)
    return masked if "_____" in masked else f"{paragraph}  (Target: _____)"


def send_weekly_quiz(words: list[dict]) -> dict:
    if not words:
        return {"sent": False, "reason": "Not enough words for a weekly quiz."}

    questions_text = []
    answers_text = []
    questions_html = []
    answers_html = []

    for idx, w in enumerate(words, start=1):
        word = w.get("raw_word") or w.get("lemma") or ""
        lemma = w.get("lemma") or word
        meaning = w.get("meaning") or ""
        ctx = w.get("context_paragraph") or ""

        prompt = _mask_word_in_context(word, lemma, ctx) or f"Clue: {meaning}"
        questions_text.append(f"{idx}. {prompt}")
        answers_text.append(f"{idx}. {word} ({lemma}) — {meaning}")

        questions_html.append(f"<li style='margin-bottom:10px;'>{escape(prompt)}</li>")
        answers_html.append(
            f"<li style='margin-bottom:6px;'><strong>{escape(word)}</strong> "
            f"— {escape(meaning)}</li>"
        )

    subject = f"LexiLens Weekly Tricky Words Quiz ({len(words)} questions)"
    text_body = (
        "LexiLens — Weekly Tricky Words Quiz\n"
        + "=" * 36
        + "\n\n"
        + "\n".join(questions_text)
        + "\n\n"
        + "-" * 36
        + "\nAnswer Key (scroll down)\n"
        + "-" * 36
        + "\n"
        + "\n".join(answers_text)
    )
    html_body = (
        "<h2>LexiLens Weekly Tricky Words Quiz</h2>"
        f"<ol>{''.join(questions_html)}</ol>"
        "<hr style='margin:48px 0;'>"
        "<h3>Answer Key</h3>"
        f"<ol>{''.join(answers_html)}</ol>"
    )
    return _send_email(subject, text_body, html_body)


def format_whatsapp_summary(words: list[dict]) -> str:
    if not words:
        return "LexiLens: No new bookmarked words today."
    lines = [f"LexiLens Digest ({len(words)} words):"]
    for w in words[:10]:
        word = w.get("raw_word") or w.get("lemma") or ""
        meaning = (w.get("meaning") or "").split("|")[0].strip()
        lines.append(f"• {word}: {meaning}")
    return "\n".join(lines)
