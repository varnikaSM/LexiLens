const API_BASE = "http://127.0.0.1:8000";
let activeCard = null;
let currentData = null;

function removeCard() {
  if (activeCard) {
    activeCard.remove();
    activeCard = null;
  }
}

function getContextParagraph(selection) {
  const anchor = selection.anchorNode;
  if (!anchor) return "";
  const el = anchor.nodeType === Node.ELEMENT_NODE ? anchor : anchor.parentElement;
  const para = el ? el.closest("p, article, blockquote, section, li, div") : null;
  return (para ? para.innerText : "").replace(/\s+/g, " ").trim().slice(0, 600);
}

function positionCard(card, rect) {
  const pad = 12;
  const cardRect = card.getBoundingClientRect();
  let top = rect.bottom + 8;
  let left = rect.left;

  if (top + cardRect.height > window.innerHeight - pad) {
    top = Math.max(pad, rect.top - cardRect.height - 8);
  }
  if (left + cardRect.width > window.innerWidth - pad) {
    left = Math.max(pad, window.innerWidth - cardRect.width - pad);
  }
  if (left < pad) left = pad;

  card.style.top = `${top}px`;
  card.style.left = `${left}px`;
}

function renderCard(data, rect, loading = false) {
  removeCard();
  currentData = data;

  const card = document.createElement("div");
  card.id = "lexilens-card";

  const wordLabel = data?.raw_word || data?.lemma || "Word";
  const isBookmarked = Boolean(data?.bookmarked);
  const syns = Array.isArray(data?.synonyms) && data.synonyms.length
    ? `Synonyms: ${data.synonyms.slice(0, 6).join(", ")}`
    : "";
  const note = data?.context_note ? `In context: ${data.context_note}` : "";

  card.innerHTML = `
    <div class="ll-header">
      <span class="ll-word">${escapeHtml(wordLabel)}</span>
      <div class="ll-actions">
        <button type="button" id="ll-audio">Audio</button>
        <button type="button" id="ll-bookmark">${isBookmarked ? "Saved" : "Save"}</button>
        <button type="button" id="ll-close">✕</button>
      </div>
    </div>
    <div class="ll-meaning">${loading ? "Looking up meaning..." : escapeHtml(data?.meaning || "No definition found.")}</div>
    <div class="ll-meta">${[syns, note].filter(Boolean).map(escapeHtml).join(" · ")}</div>
  `;

  document.body.appendChild(card);
  activeCard = card;
  positionCard(card, rect);

  card.querySelector("#ll-close")?.addEventListener("click", (e) => {
    e.stopPropagation();
    removeCard();
  });

  card.querySelector("#ll-audio")?.addEventListener("click", (e) => {
    e.stopPropagation();
    e.preventDefault();
    console.error("LexiLens Audio clicked", { word: wordLabel, audio_url: data?.audio_url });

    try {
      chrome.runtime.sendMessage({ type: "SPEAK_WORD", word: wordLabel }, (resp) => {
        console.error("LexiLens sendMessage callback", {
          resp,
          lastError: chrome.runtime.lastError?.message || null,
        });
        if (chrome.runtime.lastError && "speechSynthesis" in window) {
          window.speechSynthesis.cancel();
          const utter = new SpeechSynthesisUtterance(wordLabel);
          utter.lang = "en-US";
          utter.rate = 0.95;
          window.speechSynthesis.speak(utter);
        }
      });
    } catch (err) {
      console.error("LexiLens sendMessage threw:", err);
      if ("speechSynthesis" in window) {
        window.speechSynthesis.cancel();
        const utter = new SpeechSynthesisUtterance(wordLabel);
        utter.lang = "en-US";
        utter.rate = 0.95;
        window.speechSynthesis.speak(utter);
      }
    }
  });

  card.querySelector("#ll-bookmark")?.addEventListener("click", async (e) => {
    e.stopPropagation();
    if (!currentData?.lemma) return;
    const nextState = !currentData.bookmarked;
    try {
      const res = await fetch(`${API_BASE}/bookmark`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lemma: currentData.lemma, bookmarked: nextState }),
      });
      if (res.ok) {
        currentData = await res.json();
        const btn = card.querySelector("#ll-bookmark");
        if (btn) btn.textContent = currentData.bookmarked ? "Saved" : "Save";
      }
    } catch (_) {}
  });
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

async function lookupSelection(word, contextParagraph, rect) {
  renderCard({ raw_word: word, meaning: "Looking up..." }, rect, true);
  try {
    const res = await fetch(`${API_BASE}/lookup`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        word,
        context_paragraph: contextParagraph,
        source_url: window.location.href,
      }),
    });
    if (!res.ok) {
      renderCard({ raw_word: word, meaning: "Backend lookup failed." }, rect);
      return;
    }
    const data = await res.json();
    renderCard(data, rect);
  } catch (_) {
    renderCard(
      { raw_word: word, meaning: "Local backend offline (127.0.0.1:8000)." },
      rect
    );
  }
}

document.addEventListener("mouseup", (e) => {
  if (activeCard && activeCard.contains(e.target)) return;

  const sel = window.getSelection();
  const text = sel ? sel.toString().trim() : "";
  if (!text || text.length > 40 || /\s+/.test(text)) return;
  if (!/^[a-zA-Z-]+$/.test(text)) return;

  const range = sel.getRangeAt(0);
  const rect = range.getBoundingClientRect();
  if (!rect || (rect.width === 0 && rect.height === 0)) return;

  const contextParagraph = getContextParagraph(sel);
  lookupSelection(text, contextParagraph, rect);
});

document.addEventListener("mousedown", (e) => {
  if (activeCard && !activeCard.contains(e.target)) {
    removeCard();
  }
});

async function highlightBookmarkedWords() {
  const { highlightEnabled = true } = await chrome.storage.local.get({
    highlightEnabled: true,
  });
  if (!highlightEnabled) return;

  let lemmas = [];
  try {
    const res = await fetch(`${API_BASE}/bookmarks`);
    if (!res.ok) return;
    const json = await res.json();
    lemmas = Array.isArray(json.lemmas) ? json.lemmas : [];
  } catch (_) {
    return;
  }
  if (!lemmas.length) return;

  const escaped = lemmas.map((l) => l.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const regex = new RegExp(`\\b(${escaped.join("|")})[a-z]*\\b`, "gi");

  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      const parent = node.parentElement;
      if (!parent) return NodeFilter.FILTER_REJECT;
      if (
        parent.closest(
          "#lexilens-card, script, style, textarea, input, noscript, .lexilens-highlight"
        )
      ) {
        return NodeFilter.FILTER_REJECT;
      }
      return node.nodeValue && regex.test(node.nodeValue)
        ? NodeFilter.FILTER_ACCEPT
        : NodeFilter.FILTER_SKIP;
    },
  });

  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);

  for (const node of nodes.slice(0, 200)) {
    regex.lastIndex = 0;
    const text = node.nodeValue;
    let lastIndex = 0;
    const frag = document.createDocumentFragment();
    let match;

    while ((match = regex.exec(text)) !== null) {
      if (match.index > lastIndex) {
        frag.appendChild(document.createTextNode(text.slice(lastIndex, match.index)));
      }
      const span = document.createElement("span");
      span.className = "lexilens-highlight";
      span.textContent = match[0];
      span.title = "Bookmarked in LexiLens — click for meaning";
      span.addEventListener("click", (ev) => {
        ev.stopPropagation();
        lookupSelection(match[0], getContextParagraph({ anchorNode: span }), span.getBoundingClientRect());
      });
      frag.appendChild(span);
      lastIndex = regex.lastIndex;
    }

    if (lastIndex < text.length) {
      frag.appendChild(document.createTextNode(text.slice(lastIndex)));
    }
    node.parentNode?.replaceChild(frag, node);
  }
}

highlightBookmarkedWords();
