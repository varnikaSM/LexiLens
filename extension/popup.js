const API_BASE = "http://127.0.0.1:8000";

const statusEl = document.getElementById("status");
const toggleEl = document.getElementById("toggle-highlight");
const msgEl = document.getElementById("msg");
const listEl = document.getElementById("recent-words");

function setMsg(text) {
  msgEl.textContent = text;
}

async function checkHealth() {
  try {
    const res = await fetch(`${API_BASE}/health`);
    if (res.ok) {
      statusEl.textContent = "online";
      statusEl.className = "status ok";
      return true;
    }
  } catch (_) {}
  statusEl.textContent = "offline";
  statusEl.className = "status err";
  return false;
}

async function loadRecentWords() {
  try {
    const res = await fetch(`${API_BASE}/words?limit=8`);
    if (!res.ok) return;
    const data = await res.json();
    const words = data.words || [];
    listEl.innerHTML = words
      .map((w) => {
        const badge = w.bookmarked ? `<span class="badge">★</span>` : "";
        const meaning = (w.meaning || "").split("|")[0].trim();
        return `<li><span class="word">${w.raw_word || w.lemma}</span>${badge} — ${meaning}</li>`;
      })
      .join("");
  } catch (_) {}
}

toggleEl.addEventListener("change", async () => {
  await chrome.storage.local.set({ highlightEnabled: toggleEl.checked });
  setMsg(toggleEl.checked ? "Highlighting enabled (refresh tab)." : "Highlighting paused.");
});

document.getElementById("send-digest").addEventListener("click", async () => {
  setMsg("Sending digest...");
  try {
    const res = await fetch(`${API_BASE}/digest/send`, { method: "POST" });
    const data = await res.json();
    if (data.whatsapp_preview) {
      navigator.clipboard?.writeText(data.whatsapp_preview).catch(() => {});
    }
    setMsg(data.sent ? "Digest sent (WhatsApp summary copied)." : data.reason || "Nothing sent.");
  } catch (_) {
    setMsg("Could not reach backend.");
  }
});

document.getElementById("send-quiz").addEventListener("click", async () => {
  setMsg("Sending weekly quiz...");
  try {
    const res = await fetch(`${API_BASE}/quiz/send`, { method: "POST" });
    const data = await res.json();
    setMsg(data.sent ? "Quiz email sent." : data.reason || "Nothing sent.");
  } catch (_) {
    setMsg("Could not reach backend.");
  }
});

(async () => {
  const { highlightEnabled = true } = await chrome.storage.local.get({ highlightEnabled: true });
  toggleEl.checked = highlightEnabled;
  const ok = await checkHealth();
  if (ok) await loadRecentWords();
})();
