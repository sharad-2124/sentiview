(() => {
  const COLORS = { Positive: "#2e9e5b", Neutral: "#8a94a6", Negative: "#d9483b" };
  let currentVideo = null;

  const POS_KEY = "sentiview-pos";
  const COLLAPSE_KEY = "sentiview-collapsed";

  function applyPos(el, left, top) {
    left = Math.min(Math.max(0, left), window.innerWidth - 60);
    top = Math.min(Math.max(0, top), window.innerHeight - 40);
    el.style.left = left + "px";
    el.style.top = top + "px";
    el.style.right = "auto";
  }

  function enableDrag(el) {
    el.addEventListener("pointerdown", (e) => {
      if (!e.target.closest(".sv-head") || e.target.closest(".sv-btn")) return;
      const r = el.getBoundingClientRect();
      const dx = e.clientX - r.left, dy = e.clientY - r.top;
      el.classList.add("sv-dragging");
      el.setPointerCapture(e.pointerId);
      const move = (ev) => applyPos(el, ev.clientX - dx, ev.clientY - dy);
      const up = () => {
        el.classList.remove("sv-dragging");
        el.removeEventListener("pointermove", move);
        el.removeEventListener("pointerup", up);
        const b = el.getBoundingClientRect();
        localStorage.setItem(POS_KEY, JSON.stringify({ left: b.left, top: b.top }));
      };
      el.addEventListener("pointermove", move);
      el.addEventListener("pointerup", up);
      e.preventDefault();
    });

    // Buttons via delegation (header is re-rendered on every update)
    el.addEventListener("click", (e) => {
      if (e.target.closest(".sv-close")) el.remove();
      const tab = e.target.closest(".sv-tab");
      if (tab) { mode = tab.dataset.mode; if (lastData) render(lastData); }
      if (e.target.closest(".sv-collapse")) {
        const c = el.classList.toggle("sv-collapsed");
        localStorage.setItem(COLLAPSE_KEY, c ? "1" : "0");
        el.querySelector(".sv-collapse").textContent = c ? "▢" : "–";
      }
    });
  }

  function panel() {
    let el = document.getElementById("sentiview-panel");
    if (!el) {
      el = document.createElement("div");
      el.id = "sentiview-panel";
      if (localStorage.getItem(COLLAPSE_KEY) === "1") el.classList.add("sv-collapsed");
      try {
        const pos = JSON.parse(localStorage.getItem(POS_KEY));
        if (pos) applyPos(el, pos.left, pos.top);
      } catch (_) {}
      enableDrag(el);
      document.body.appendChild(el);
    }
    return el;
  }

  function remove() {
    document.getElementById("sentiview-panel")?.remove();
  }

  function frame(inner) {
    panel().innerHTML = `
      <div class="sv-head" title="Drag to move">
        <b>📊 Sentiview</b>
        <span>
          <span class="sv-btn sv-collapse" title="Collapse / expand">${panel().classList.contains("sv-collapsed") ? "▢" : "–"}</span>
          <span class="sv-btn sv-close" title="Close">✕</span>
        </span>
      </div>
      <div class="sv-body">${inner}</div>`;
  }

  const LANG_NAMES = { en: "English", hi: "Hindi", mr: "Marathi", hinglish: "Hinglish", "mr-roman": "Marathi (Roman)", other: "Other" };
  let mode = "raw";      // "raw" | "weighted"
  let lastData = null;

  function render(d) {
    lastData = d;
    const weighted = mode === "weighted";
    const dist = (weighted ? d.weighted_distribution : d.sentiment_distribution) || {};
    const rows = ["Positive", "Neutral", "Negative"].map((k) => {
      const pct = dist[k] ?? 0;
      const n = d.raw_counts[k] ?? 0;
      return `<div class="sv-row">
        <div class="sv-label"><span>${k}</span><span>${pct}%${weighted ? "" : ` (${n})`}</span></div>
        <div class="sv-bar"><div style="width:${pct}%;background:${COLORS[k]}"></div></div>
      </div>`;
    });
    const tabs = `<div class="sv-tabs">
      <span class="sv-tab ${weighted ? "" : "on"}" data-mode="raw">By comments</span>
      <span class="sv-tab ${weighted ? "on" : ""}" data-mode="weighted" title="Comments with more likes count more">By likes</span>
    </div>`;
    const langs = Object.entries(d.languages || {})
      .sort((a, b) => b[1] - a[1]).slice(0, 4)
      .map(([k, v]) => `${LANG_NAMES[k] || k} ${Math.round(v)}%`).join(" · ");
    const total = d.video_total_comments ? ` of ${d.video_total_comments.toLocaleString()}` : "";
    const extra = d.irrelevant ? `<br>${d.irrelevant} spam/irrelevant excluded` : "";
    frame(`${tabs}${rows.join("")}
      ${langs ? `<div class="sv-langs">${langs}</div>` : ""}
      <div class="sv-foot">${d.analyzed}${total} comments analyzed (top by relevance)${extra}<br>
      Estimate · avg confidence ${Math.round((d.avg_confidence || 0) * 100)}%</div>`);
  }

  function run() {
    if (location.pathname !== "/watch") {
      currentVideo = null;
      return remove();
    }
    const id = new URLSearchParams(location.search).get("v");
    if (!id || id === currentVideo) return;
    currentVideo = id;

    frame(`<div class="sv-msg">Analyzing comments…<br>(takes about a minute)</div>`);
    chrome.runtime.sendMessage({ type: "analyze", url: location.href }, (res) => {
      if (id !== currentVideo) return; // user navigated away
      if (chrome.runtime.lastError || !res) {
        return frame(`<div class="sv-msg sv-err">${chrome.runtime.lastError?.message || "No response"}</div>`);
      }
      res.ok ? render(res.data) : frame(`<div class="sv-msg sv-err">${res.error}</div>`);
    });
  }

  // YouTube is a single-page app: this event fires on every in-site navigation.
  document.addEventListener("yt-navigate-finish", run);
  run();
})();
