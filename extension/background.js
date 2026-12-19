chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg?.type !== "SPEAK_WORD" || !msg.word) return false;

  chrome.tts.stop();
  chrome.tts.speak(String(msg.word), {
    lang: "en-US",
    rate: 0.95,
    onEvent(event) {
      if (event.type === "error") {
        console.error("LexiLens chrome.tts error:", event.errorMessage);
      }
    },
  });

  sendResponse({ ok: true });
  return false;
});
