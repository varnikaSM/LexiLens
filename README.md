# LexiLens

Local-first Chrome Manifest V3 extension and FastAPI backend for context-aware word lookups, part-of-speech-filtered definitions, bookmark highlighting, `chrome.tts` pronunciation, and scheduled email digests/quizzes.

## Features

* **Context-aware lookups:** Uses spaCy (`en_core_web_sm`) to resolve lemmas and parts of speech from the surrounding paragraph, filtering dictionary/WordNet senses and caching by context hash in SQLite (`words.db`).
* **Optional LLM disambiguation:** Supports zero-LLM baseline mode as well as optional context notes and sense grounding via local Ollama or an OpenAI-compatible API. Ollama model is not supported yet. 
* **Extension UX:** Highlight words in essays for an inline card, toggle bookmarks with live page highlighting, replay pronunciation via `chrome.tts`, and manage saved words from the popup.
* **Scheduled review:** APScheduler jobs for daily bookmarked-word digests and weekly masked-context quizzes (plus WhatsApp-style summary formatting).

## Repository Structure

```text
LexiLens/
├── README.md
├── .gitignore
├── backend/
│   ├── .env.example
│   ├── requirements.txt
│   ├── app.py
│   ├── DB.py
│   ├── lookup.py
│   └── mailer.py
└── extension/
    ├── manifest.json
    ├── background.js
    ├── content.js
    ├── popup.html
    └── styles.css
```

## Download & Use

### 1. Download the Project

Choose either option:

* **Clone with Git (recommended):**

  ```bash
  git clone https://github.com/varnikaSM/LexiLens.git
  cd LexiLens
  ```
* **Download ZIP:** On the GitHub repository page, click **Code -> Download ZIP**, extract it, and open a terminal inside the `LexiLens` folder.

### 2. Set Up the Backend (FastAPI + spaCy + SQLite)

1. Go into the backend directory and create a virtual environment:

   ```bash
   cd backend
   python -m venv venv
   ```
2. Activate the virtual environment:
   * **Windows (PowerShell):** `.\venv\Scripts\Activate.ps1`
   * **macOS / Linux:** `source venv/bin/activate`
3. Install Python dependencies and download the spaCy English model:

   ```bash
   pip install -r requirements.txt
   python -m spacy download en_core_web_sm
   ```
4. Create your local environment file from the template:
   * **Windows (PowerShell):** `Copy-Item .env.example .env`
   * **macOS / Linux:** `cp .env.example .env`
5. Edit `.env` for your setup:
   * **Zero-LLM / POS-only baseline:** Keep `ENABLE_LLM_CONTEXT=false`.
   * **Optional email digests & quizzes:** Fill in `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, and `DIGEST_TO_EMAIL` (for Gmail, use an App Password).
6. Start the backend server:

   ```bash
   uvicorn app:app --reload --port 8000
   ```

   Verify it is up by opening `http://127.0.0.1:8000/health` (you should see `{"status":"ok","service":"LexiLens"}`).

### 3. Load the Chrome Extension

1. Open Chrome and go to `chrome://extensions`.
2. Turn on **Developer mode** (top right).
3. Click **Load unpacked** and select the `extension/` folder inside `LexiLens`.
4. If you self-host the backend somewhere other than `http://127.0.0.1:8000`, update `API_BASE` in `extension/content.js` and the matching host permission in `extension/manifest.json`, then click **Reload** on the extension card.

### 4. How to Use It While Reading

* **Look up a word in context:** Highlight any word on an article or essay page to open the LexiLens card. It uses the surrounding paragraph to detect the part of speech and lemma, and caches results in `backend/words.db` by context hash.
* **Pronunciation:** Click **Audio** on the card to hear the word via `chrome.tts`.
* **Bookmark & highlight:** Click **Save** to bookmark the lemma in SQLite so it highlights on future visits.
* **Review saved words:** Open the extension popup to browse saved words, or query the API directly:
  * `GET http://127.0.0.1:8000/words` — recent lookups
  * `GET http://127.0.0.1:8000/bookmarks` — bookmarked lemmas
* **Digests & quizzes:** Scheduled jobs run automatically via APScheduler using `TZ`, `QUIZ_DAY`, and `QUIZ_TIME`. To test immediately:

  ```bash
  curl -X POST http://127.0.0.1:8000/digest/send
  curl -X POST http://127.0.0.1:8000/quiz/send
  ```
