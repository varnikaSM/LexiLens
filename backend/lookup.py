import json
import os
import re
import nltk
import requests
from nltk.corpus import wordnet as wn
from nltk.stem import WordNetLemmatizer

_lemmatizer = WordNetLemmatizer()
_wordnet_ready = False
_spacy_nlp = None
_spacy_checked = False

_SPACY_TO_WN = {
    "VERB": wn.VERB,
    "AUX": wn.VERB,
    "NOUN": wn.NOUN,
    "PROPN": wn.NOUN,
    "ADJ": wn.ADJ,
    "ADV": wn.ADV,
}

_SPACY_TO_DICT_POS = {
    "VERB": {"verb"},
    "AUX": {"verb"},
    "NOUN": {"noun"},
    "PROPN": {"noun", "proper noun"},
    "ADJ": {"adjective"},
    "ADV": {"adverb"},
}


def _ensure_wordnet():
    global _wordnet_ready
    if _wordnet_ready:
        return
    try:
        wn.synsets("reading")
        _wordnet_ready = True
    except LookupError:
        nltk.download("wordnet", quiet=True)
        nltk.download("omw-1.4", quiet=True)
        _wordnet_ready = True


def _get_spacy():
    global _spacy_nlp, _spacy_checked
    if _spacy_checked:
        return _spacy_nlp
    _spacy_checked = True
    try:
        import spacy

        model_name = os.getenv("SPACY_MODEL", "en_core_web_sm").strip()
        _spacy_nlp = spacy.load(model_name)
    except Exception:
        _spacy_nlp = None
    return _spacy_nlp


def _analyze_syntax(word: str, paragraph: str) -> tuple[str, str]:
    """Return (lemma, spacy_pos) using spaCy when available, else WordNet fallback."""
    cleaned = re.sub(r"[^a-zA-Z-]", "", word).strip().lower()
    if not cleaned:
        return "", ""

    nlp = _get_spacy()
    if nlp is not None and paragraph:
        doc = nlp(paragraph[:800])
        target = next((t for t in doc if t.text.lower() == cleaned), None)
        if target is None:
            target = next(
                (t for t in doc if t.lemma_.lower() == cleaned or cleaned in t.text.lower()),
                None,
            )
        if target is not None:
            pos = target.pos_
            lemma = (target.lemma_ or cleaned).lower().strip()
            if lemma in {"-pron-", ""}:
                lemma = cleaned
            return lemma, pos

    _ensure_wordnet()
    ctx = (paragraph or "").lower()
    pos_hint = "NOUN"
    if cleaned.endswith("ing") and len(cleaned) > 4:
        if re.search(
            rf"\b(is|are|was|were|be|been|being|kept|stopped|started)\s+{re.escape(cleaned)}\b",
            ctx,
        ) or re.search(rf"\b{re.escape(cleaned)}\s+[a-z']+", ctx):
            pos_hint = "VERB"
    wn_pos = _SPACY_TO_WN.get(pos_hint, wn.NOUN)
    lemma = _lemmatizer.lemmatize(cleaned, pos=wn_pos)
    return lemma or cleaned, pos_hint


def _clean_synonyms(candidates: list[str], word: str, lemma: str, limit: int = 6) -> list[str]:
    blocked = {word.lower(), lemma.lower()}
    noise_prefixes = ("be", "un", "non", "anti")
    out: list[str] = []
    seen: set[str] = set()

    for cand in candidates:
        item = re.sub(r"\s+", " ", (cand or "").replace("_", " ")).strip().lower()
        if not item or item in blocked or item in seen:
            continue
        if len(item) <= 2 or not re.fullmatch(r"[a-z][a-z -]{1,28}", item):
            continue
        # Drop obscure archaic/prefixed noise unless it's the only option
        if item.startswith(noise_prefixes) and len(item) > 8 and len(out) >= 2:
            continue
        seen.add(item)
        out.append(item)
        if len(out) >= limit:
            break
    return out


def _merge_unique(target: list[str], candidates: list[str], limit: int = 8) -> list[str]:
    seen = {item.lower() for item in target}
    for cand in candidates:
        cleaned = (cand or "").strip()
        if not cleaned:
            continue
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            target.append(cleaned)
        if len(target) >= limit:
            break
    return target


def _lookup_free_dictionary(word: str, target_pos: str = "") -> dict | None:
    url = f"https://api.dictionaryapi.dev/api/v2/entries/en/{word}"
    try:
        resp = requests.get(url, timeout=5)
        if resp.status_code != 200:
            return None
        data = resp.json()
        if not isinstance(data, list) or not data:
            return None

        allowed_pos = _SPACY_TO_DICT_POS.get(target_pos, set())
        audio_url = ""
        matched_meanings: list[str] = []
        fallback_meanings: list[str] = []
        matched_syns: list[str] = []
        fallback_syns: list[str] = []
        examples: list[str] = []

        for entry in data:
            if not audio_url:
                for phon in entry.get("phonetics", []):
                    audio = (phon.get("audio") or "").strip()
                    if audio:
                        audio_url = audio
                        break

            for m in entry.get("meanings", []):
                pos_label = (m.get("partOfSpeech") or "").strip().lower()
                is_match = bool(allowed_pos and pos_label in allowed_pos)

                defs = []
                for d in m.get("definitions", []):
                    defn = (d.get("definition") or "").strip()
                    if defn:
                        defs.append(f"({pos_label}) {defn}" if pos_label else defn)
                    ex = (d.get("example") or "").strip()
                    if ex and ex not in examples and len(examples) < 3:
                        examples.append(ex)
                    if is_match:
                        _merge_unique(matched_syns, d.get("synonyms", []), limit=10)
                    else:
                        _merge_unique(fallback_syns, d.get("synonyms", []), limit=10)

                if is_match:
                    _merge_unique(matched_syns, m.get("synonyms", []), limit=10)
                    for item in defs:
                        if len(matched_meanings) < 3:
                            matched_meanings.append(item)
                else:
                    _merge_unique(fallback_syns, m.get("synonyms", []), limit=10)
                    for item in defs:
                        if len(fallback_meanings) < 3:
                            fallback_meanings.append(item)

        meanings_out = matched_meanings or fallback_meanings
        if not meanings_out:
            return None

        syns_out = matched_syns if matched_meanings else (matched_syns + fallback_syns)

        return {
            "meaning": " | ".join(meanings_out),
            "synonyms": syns_out,
            "examples": examples,
            "audio_url": audio_url,
            "source": "dictionaryapi",
        }
    except requests.RequestException:
        return None


def _lookup_wordnet_fallback(lemma: str, target_pos: str = "") -> dict:
    _ensure_wordnet()
    wn_pos = _SPACY_TO_WN.get(target_pos)
    synsets = wn.synsets(lemma, pos=wn_pos) if wn_pos else wn.synsets(lemma)
    if not synsets and wn_pos:
        synsets = wn.synsets(lemma)

    if not synsets:
        return {
            "meaning": "No definition found in local WordNet or dictionary API.",
            "synonyms": [],
            "examples": [],
            "audio_url": "",
            "source": "none",
        }

    meanings = []
    synonyms: list[str] = []
    examples = []

    for syn in synsets[:3]:
        pos = syn.pos()
        defn = syn.definition().strip()
        if defn:
            meanings.append(f"({pos}) {defn}")
        for ex in syn.examples()[:1]:
            if ex not in examples:
                examples.append(ex)
        syn_words = [
            lem.name().replace("_", " ")
            for lem in syn.lemmas()
            if lem.name().replace("_", " ").lower() != lemma
        ]
        _merge_unique(synonyms, syn_words, limit=10)

    return {
        "meaning": " | ".join(meanings),
        "synonyms": synonyms,
        "examples": examples[:3],
        "audio_url": "",
        "source": "wordnet",
    }


def _lookup_datamuse_synonyms(word: str, limit: int = 8) -> list[str]:
    try:
        resp = requests.get(
            "https://api.datamuse.com/words",
            params={"rel_syn": word, "max": limit},
            timeout=4,
        )
        if resp.status_code != 200:
            return []
        return [
            item.get("word", "").strip()
            for item in resp.json()
            if item.get("word")
        ]
    except requests.RequestException:
        return []


def _parse_json_object(raw: str) -> dict:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.DOTALL).strip()
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _llm_contextualize(
    word: str,
    lemma: str,
    pos: str,
    meaning: str,
    paragraph: str,
    synonyms: list[str],
) -> dict:
    """Supports local Ollama first, with optional OpenAI-compatible fallback."""
    if os.getenv("ENABLE_LLM_CONTEXT", "false").lower() != "true" or not paragraph:
        return {}

    ollama_url = os.getenv("OLLAMA_BASE_URL", "[http://127.0.0.1:11434](http://127.0.0.1:11434)").strip()
    ollama_model = os.getenv("OLLAMA_MODEL", "").strip()

    system_prompt = (
        "You are a concise reading-comprehension assistant. Given a target word, "
        "its part of speech, dictionary candidates, and a paragraph, respond ONLY with "
        'JSON: {"meaning": "...", "context_note": "...", "synonyms": ["..."]}. '
        "Keep meaning grounded in the word's actual role in the paragraph and "
        "context_note to one short sentence."
    )
    user_prompt = (
        f"Word: {word}\n"
        f"Lemma: {lemma}\n"
        f"POS: {pos}\n"
        f"Candidate meaning: {meaning}\n"
        f"Candidate synonyms: {', '.join(synonyms[:6])}\n"
        f"Paragraph: {paragraph[:600]}"
    )

    # 1. Local Ollama
    if ollama_model:
        try:
            resp = requests.post(
                f"{ollama_url.rstrip('/')}/api/generate",
                json={
                    "model": ollama_model,
                    "system": system_prompt,
                    "prompt": user_prompt,
                    "format": "json",
                    "stream": False,
                    "options": {"temperature": 0.2},
                },
                timeout=12,
            )
            if resp.status_code == 200:
                parsed = _parse_json_object(resp.json().get("response", ""))
                if parsed:
                    parsed["_provider"] = f"ollama:{ollama_model}"
                    return parsed
        except requests.RequestException:
            pass

    # 2. Optional OpenAI-compatible endpoint
    api_key = os.getenv("OPENAI_COMPAT_API_KEY", "").strip()
    base_url = os.getenv("OPENAI_COMPAT_BASE_URL", "").strip()
    model = os.getenv("OPENAI_COMPAT_MODEL", "").strip()
    if api_key and base_url and model:
        try:
            resp = requests.post(
                f"{base_url.rstrip('/')}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "temperature": 0.2,
                    "max_tokens": 180,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
                timeout=10,
            )
            if resp.status_code == 200:
                content = (
                    resp.json()
                    .get("choices", [{}])[0]
                    .get("message", {})
                    .get("content", "")
                )
                parsed = _parse_json_object(content)
                if parsed:
                    parsed["_provider"] = f"openai_compat:{model}"
                    return parsed
        except requests.RequestException:
            pass

    return {}


def lookup_word(raw_word: str, context_paragraph: str = "") -> dict:
    raw_clean = raw_word.strip()
    lemma, pos = _analyze_syntax(raw_clean, context_paragraph)
    lemma = lemma or raw_clean.lower()

    result = _lookup_free_dictionary(lemma, target_pos=pos)
    if not result and lemma != raw_clean.lower():
        result = _lookup_free_dictionary(raw_clean.lower(), target_pos=pos)
    if not result:
        result = _lookup_wordnet_fallback(lemma, target_pos=pos)

    synonyms = list(result["synonyms"])
    source = result["source"]

    if len(synonyms) < 3:
        wn_backup = _lookup_wordnet_fallback(lemma, target_pos=pos)
        _merge_unique(synonyms, wn_backup["synonyms"], limit=10)

    if len(synonyms) < 3:
        dm_syns = _lookup_datamuse_synonyms(lemma, limit=8)
        if dm_syns:
            _merge_unique(synonyms, dm_syns, limit=10)
            if source == "none":
                source = "datamuse"

    cleaned_syns = _clean_synonyms(synonyms, raw_clean, lemma, limit=6)
    meaning = result["meaning"]
    context_note = ""

    llm_out = _llm_contextualize(
        word=raw_clean,
        lemma=lemma,
        pos=pos,
        meaning=meaning,
        paragraph=context_paragraph,
        synonyms=cleaned_syns,
    )
    if llm_out:
        if isinstance(llm_out.get("meaning"), str) and llm_out["meaning"].strip():
            meaning = llm_out["meaning"].strip()
        if isinstance(llm_out.get("context_note"), str):
            context_note = llm_out["context_note"].strip()
        if isinstance(llm_out.get("synonyms"), list):
            llm_syns = _clean_synonyms(
                [str(x) for x in llm_out["synonyms"]], raw_clean, lemma, limit=6
            )
            if llm_syns:
                cleaned_syns = llm_syns
        source = f"{source}+{llm_out.get('_provider', 'llm')}"

    return {
        "lemma": lemma,
        "raw_word": raw_clean,
        "pos": pos,
        "meaning": meaning,
        "synonyms": cleaned_syns,
        "examples": result["examples"],
        "audio_url": result["audio_url"],
        "context_note": context_note,
        "source": source,
    }


if __name__ == "__main__":
    sample = lookup_word(
        "treating",
        "Rather than treating Heaven's Gate as a bizarre anomaly, the essay examines its rituals.",
    )
    print(sample)
