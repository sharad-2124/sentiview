const API = "http://localhost:8000";

const SERVER_DOWN =
  "Sentiview is unavailable right now. Please try again in a moment.";

async function call(path, method) {
  const r = await fetch(`${API}${path}`, { method });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.detail || `Server error ${r.status}`);
  return body;
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  let p;
  if (msg.type === "start") {
    p = call(`/jobs?url=${encodeURIComponent(msg.url)}`, "POST");
  } else if (msg.type === "status") {
    p = call(`/jobs/${encodeURIComponent(msg.id)}`, "GET");
  } else {
    return;
  }
  p.then((data) => sendResponse({ ok: true, data })).catch((e) => {
    const down = e.message === "Failed to fetch";
    // Developer hint stays in the service-worker console, not in the user's panel.
    if (down) console.warn("[Sentiview] Backend unreachable. Start it with: uvicorn server:app --port 8000");
    sendResponse({ ok: false, error: down ? SERVER_DOWN : e.message, retry: true });
  });
  return true; // async response
});
