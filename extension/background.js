const API = "http://localhost:8000";

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg.type !== "analyze") return;
  fetch(`${API}/analyze?url=${encodeURIComponent(msg.url)}`)
    .then(async (r) => {
      const body = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(body.detail || `Server error ${r.status}`);
      sendResponse({ ok: true, data: body });
    })
    .catch((e) =>
      sendResponse({
        ok: false,
        error: e.message === "Failed to fetch"
          ? "Sentiview server not running. Start it: uvicorn server:app --port 8000"
          : e.message,
      })
    );
  return true; // async response
});
