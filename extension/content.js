// practiceOS Watcher: content script.
// Runs on every page but does nothing unless this frame's hostname is on the watch list and watching is not
// paused. When active it records what staff do (navigation, clicks, field changes, form submits) as small
// structured events and hands them to the background worker. It never logs values to the console.
(() => {
  "use strict";
  if (window.__practiceosWatcher) return; // injected twice (e.g. after an extension reload): keep the first
  window.__practiceosWatcher = true;

  const NAV_EVENT = "practiceos-locationchange"; // dispatched by pagehook.js in the page's own world
  const SENSITIVE_RE = /pass|pwd|ssn|social|card|cvv|cvc|otp|token|secret/i;
  const SENSITIVE_AUTOCOMPLETE_RE = /cc-|one-time-code|current-password|new-password/i;
  const NOT_RECORDED = "[not recorded]";
  const CLICKABLE = 'button, a, [role="button"], input[type="submit"], input[type="button"]';
  const MAX_FIELDS = 100;

  let settings = { sites: [], pausedUntil: 0 };
  let active = false;
  let lastHref = null;
  let pillHost = null;
  let pillTimer = null;
  let resumeTimer = null;

  // ---------- helpers ----------

  const norm = (s) => String(s == null ? "" : s).replace(/\s+/g, " ").trim();
  const clip = (s, n) => {
    const t = norm(s);
    return t.length > n ? t.slice(0, n) : t;
  };

  function normalizeSite(s) {
    s = String(s || "").trim().toLowerCase();
    s = s.replace(/^[a-z]+:\/\//, "").replace(/[/?#].*$/, "").replace(/:\d+$/, "");
    return s.replace(/^\*\./, "").replace(/\.$/, "");
  }

  function isWatchedHost(host, sites) {
    host = String(host || "").toLowerCase();
    if (!host) return false;
    return (sites || []).some((raw) => {
      const s = normalizeSite(raw);
      return s && (host === s || host.endsWith("." + s));
    });
  }

  // pathname, plus a hash route (#/patients/12) for hash-routed apps. Query strings and other hashes are
  // left out: they often carry tokens.
  function currentPath() {
    let path = location.pathname || "/";
    const h = location.hash || "";
    if (/^#!?\//.test(h)) {
      const route = h.split("?")[0];
      if (!/[=&]/.test(route)) path += route;
    }
    return path;
  }

  function baseEvent(kind) {
    return {
      at: new Date().toISOString(),
      kind,
      host: location.hostname,
      path: currentPath(),
      title: clip(document.title, 200),
      label: null,
      value: null,
      fields: null,
    };
  }

  function send(event) {
    if (!active) return;
    try {
      const p = chrome.runtime.sendMessage({ type: "event", event });
      if (p && p.catch) p.catch(() => {});
    } catch (_) {
      // Extension was reloaded or removed: this script is orphaned. Stop quietly.
      deactivate();
    }
  }

  function firstElement(e) {
    const path = e.composedPath ? e.composedPath() : [];
    for (const n of path) if (n instanceof Element) return n;
    return e.target instanceof Element ? e.target : null;
  }

  function fromOurPill(e) {
    if (!pillHost) return false;
    const path = e.composedPath ? e.composedPath() : [];
    return path.includes(pillHost) || e.target === pillHost;
  }

  // ---------- labels and sensitivity ----------

  function textWithoutControls(labelEl) {
    const copy = labelEl.cloneNode(true);
    copy.querySelectorAll("input, select, textarea, button").forEach((n) => n.remove());
    return copy.textContent;
  }

  function fieldLabel(el) {
    let t = "";
    if (el.id) {
      try {
        const root = el.getRootNode && el.getRootNode();
        const scope = root && root.querySelector ? root : document;
        const l = scope.querySelector('label[for="' + CSS.escape(el.id) + '"]');
        if (l) t = textWithoutControls(l);
      } catch (_) {}
    }
    if (!norm(t)) {
      const l = el.closest("label");
      if (l) t = textWithoutControls(l);
    }
    if (!norm(t)) t = el.getAttribute("aria-label") || "";
    if (!norm(t)) {
      const ids = (el.getAttribute("aria-labelledby") || "").split(/\s+/).filter(Boolean);
      t = ids.map((id) => (document.getElementById(id) || {}).textContent || "").join(" ");
    }
    if (!norm(t)) t = el.getAttribute("placeholder") || "";
    if (!norm(t)) t = el.getAttribute("name") || "";
    return clip(t, 80);
  }

  function isSensitive(el, label) {
    const type = (el.getAttribute("type") || el.type || "").toLowerCase();
    if (type === "password") return true;
    if (SENSITIVE_AUTOCOMPLETE_RE.test(el.getAttribute("autocomplete") || "")) return true;
    return [el.getAttribute("name"), el.id, label, el.getAttribute("aria-label"), el.getAttribute("placeholder")]
      .some((s) => s && SENSITIVE_RE.test(s));
  }

  function fieldValue(el) {
    if (el.tagName === "SELECT") {
      return Array.from(el.selectedOptions || []).map((o) => norm(o.text) || o.value).join(", ");
    }
    const type = (el.type || "").toLowerCase();
    if (type === "checkbox") return el.checked ? "checked" : "unchecked";
    if (type === "radio") return el.checked ? el.value || "selected" : "unselected";
    if (type === "file") return Array.from(el.files || []).map((f) => f.name).join(", ");
    return el.value;
  }

  function recordableField(el) {
    if (!(el instanceof Element)) return false;
    if (!["INPUT", "SELECT", "TEXTAREA"].includes(el.tagName)) return false;
    const type = (el.type || "").toLowerCase();
    return !["hidden", "submit", "button", "reset", "image"].includes(type);
  }

  // ---------- capture ----------

  function onClick(e) {
    if (!active || fromOurPill(e)) return;
    const start = firstElement(e);
    const el = start && start.closest(CLICKABLE);
    if (!el) return;
    if (el.tagName === "INPUT" && isSensitive(el, "")) return;
    const ev = baseEvent("click");
    ev.label = clip(el.getAttribute("aria-label") || el.innerText || el.value || el.getAttribute("title") || "", 80);
    send(ev);
  }

  function onChange(e) {
    if (!active || fromOurPill(e)) return;
    const el = firstElement(e);
    if (!recordableField(el)) return;
    const ev = baseEvent("input");
    ev.label = fieldLabel(el);
    ev.value = isSensitive(el, ev.label) ? NOT_RECORDED : clip(fieldValue(el), 200);
    send(ev);
  }

  function onSubmit(e) {
    if (!active) return;
    const form = firstElement(e);
    if (!form || form.tagName !== "FORM") return;
    const fields = {};
    let n = 0;
    for (const el of Array.from(form.elements || [])) {
      if (n >= MAX_FIELDS) break;
      if (!recordableField(el)) continue;
      const type = (el.type || "").toLowerCase();
      if (type === "radio" && !el.checked) continue;
      let label = fieldLabel(el) || "field";
      const value = isSensitive(el, label) ? NOT_RECORDED : clip(fieldValue(el), 200);
      if (label in fields) {
        let i = 2;
        while (label + " (" + i + ")" in fields) i++;
        label = label + " (" + i + ")";
      }
      fields[label] = value;
      n++;
    }
    const ev = baseEvent("submit");
    ev.label = clip(form.getAttribute("aria-label") || form.getAttribute("name") || form.id || "", 80) || null;
    ev.fields = fields;
    send(ev);
  }

  function recordNav() {
    if (!active) return;
    const href = location.origin + currentPath();
    if (href === lastHref) return;
    lastHref = href;
    // Let SPAs update document.title after the route change.
    setTimeout(() => send(baseEvent("nav")), 300);
  }

  document.addEventListener("click", onClick, true);
  document.addEventListener("change", onChange, true);
  document.addEventListener("submit", onSubmit, true);
  window.addEventListener("popstate", recordNav);
  window.addEventListener("hashchange", recordNav);
  window.addEventListener(NAV_EVENT, recordNav);

  // ---------- consent pill ----------

  function pauseOneHour() {
    try {
      chrome.storage.local.set({ pausedUntil: Date.now() + 60 * 60 * 1000 });
    } catch (_) {}
  }

  function showPill() {
    if (pillHost) {
      if (!pillHost.isConnected) document.documentElement.appendChild(pillHost);
      return;
    }
    pillHost = document.createElement("practiceos-pill");
    pillHost.setAttribute(
      "style",
      "all: initial !important; position: fixed !important; right: 12px !important; bottom: 12px !important;" +
        " z-index: 2147483647 !important; display: block !important; width: auto !important; height: auto !important;"
    );
    const root = pillHost.attachShadow({ mode: "closed" });
    root.innerHTML =
      "<style>" +
      "button{all:initial;box-sizing:border-box;display:inline-flex;align-items:center;gap:6px;cursor:pointer;" +
      "font:12px/1.2 system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;color:#fff;background:rgba(40,40,46,.82);" +
      "padding:5px 10px;border-radius:999px;box-shadow:0 1px 4px rgba(0,0,0,.25);opacity:.8;transition:opacity .15s}" +
      "button:hover,button:focus-visible{opacity:1;outline:2px solid #e5484d;outline-offset:1px}" +
      ".dot{width:7px;height:7px;border-radius:50%;background:#e5484d;flex:none}" +
      "u{text-underline-offset:2px}" +
      "</style>" +
      '<button type="button" title="Click to pause for 1 hour">' +
      '<span class="dot"></span><span>practiceOS is learning from this page · <u>pause</u></span></button>';
    root.querySelector("button").addEventListener("click", (e) => {
      e.preventDefault();
      e.stopPropagation();
      pauseOneHour();
    });
    document.documentElement.appendChild(pillHost);
    // Some apps rewrite the whole document; put the pill back if it disappears.
    pillTimer = setInterval(() => {
      if (pillHost && !pillHost.isConnected) document.documentElement.appendChild(pillHost);
    }, 3000);
  }

  function hidePill() {
    if (pillTimer) clearInterval(pillTimer);
    pillTimer = null;
    if (pillHost) pillHost.remove();
    pillHost = null;
  }

  // ---------- on / off ----------

  function activate() {
    active = true;
    lastHref = null;
    let reply = null;
    try {
      reply = chrome.runtime.sendMessage({ type: "watching" });
    } catch (_) {
      active = false;
      return;
    }
    const isTop = window.top === window;
    Promise.resolve(reply)
      .then((r) => {
        // Show the pill in the top page, or in a watched frame whose top page is not itself watched.
        if (active && (isTop || !(r && r.topWatched))) showPill();
      })
      .catch(() => {
        if (active && isTop) showPill();
      });
    recordNav();
  }

  function deactivate() {
    active = false;
    hidePill();
  }

  function evaluate() {
    if (resumeTimer) clearTimeout(resumeTimer);
    resumeTimer = null;
    const web = location.protocol === "http:" || location.protocol === "https:";
    const watched = web && isWatchedHost(location.hostname, settings.sites);
    const pausedUntil = Number(settings.pausedUntil) || 0;
    const paused = pausedUntil > Date.now();
    const shouldRun = watched && !paused;
    if (shouldRun && !active) activate();
    else if (!shouldRun && active) deactivate();
    if (watched && paused) {
      resumeTimer = setTimeout(evaluate, Math.min(pausedUntil - Date.now() + 500, 2147483000));
    }
  }

  try {
    chrome.storage.local.get({ sites: [], pausedUntil: 0 }, (got) => {
      settings = { sites: got.sites || [], pausedUntil: got.pausedUntil || 0 };
      evaluate();
    });
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area !== "local") return;
      if (!("sites" in changes) && !("pausedUntil" in changes)) return;
      if ("sites" in changes) settings.sites = changes.sites.newValue || [];
      if ("pausedUntil" in changes) settings.pausedUntil = changes.pausedUntil.newValue || 0;
      evaluate();
    });
  } catch (_) {}
})();
