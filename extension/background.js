// practiceOS Watcher: background service worker.
// Queues events from the content script in chrome.storage.local and sends them in batches to the practice's
// own practiceOS server (POST {server}/v1/observe). Nothing goes anywhere else.
"use strict";

const DEFAULTS = { server: "http://localhost:8740", token: "", staff: "", sites: [], pausedUntil: 0 };
const QUEUE_CAP = 5000;
const BATCH = 200;
const FLUSH_AT = 50;
const FLUSH_DELAY_MS = 10 * 1000;
const FETCH_TIMEOUT_MS = 20 * 1000;
const KINDS = new Set(["nav", "click", "input", "submit"]);

// ---------- settings ----------

async function getSettings() {
  return chrome.storage.local.get(DEFAULTS);
}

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

function hostOf(url) {
  try {
    const u = new URL(url);
    return u.protocol === "http:" || u.protocol === "https:" ? u.hostname : "";
  } catch (_) {
    return "";
  }
}

function observeUrl(server) {
  const base = String(server || "").trim().replace(/\/+$/, "");
  const u = new URL(base + "/v1/observe"); // throws on a malformed server URL
  if (u.protocol !== "http:" && u.protocol !== "https:") throw new Error("server must start with http:// or https://");
  return u.href;
}

// Settings pushed by IT through Chrome policy (3rdparty extension policy) win over local ones.
async function applyManaged() {
  let managed = {};
  try {
    managed = await chrome.storage.managed.get(null);
  } catch (_) {
    managed = {};
  }
  const keys = ["server", "token", "staff", "sites"].filter((k) => managed[k] !== undefined);
  const patch = { managedKeys: keys };
  for (const k of keys) patch[k] = managed[k];
  await chrome.storage.local.set(patch);
}

async function ensureDefaults() {
  const have = await chrome.storage.local.get(null);
  const patch = {};
  for (const [k, v] of Object.entries(DEFAULTS)) if (have[k] === undefined) patch[k] = v;
  if (have.queue === undefined) Object.assign(patch, { queue: [], queueCount: 0 });
  if (Object.keys(patch).length) await chrome.storage.local.set(patch);
}

// ---------- queue (all reads/writes of the queue go through one lock) ----------

let chain = Promise.resolve();
function locked(fn) {
  const p = chain.then(fn, fn);
  chain = p.catch(() => {});
  return p;
}

function newId() {
  return (self.crypto && crypto.randomUUID) ? crypto.randomUUID() : Date.now() + "-" + Math.random();
}

function enqueue(event) {
  return locked(async () => {
    const { queue = [] } = await chrome.storage.local.get({ queue: [] });
    queue.push({ id: newId(), event });
    if (queue.length > QUEUE_CAP) queue.splice(0, queue.length - QUEUE_CAP); // drop oldest
    await chrome.storage.local.set({ queue, queueCount: queue.length });
    return queue.length;
  });
}

function peek(n) {
  return locked(async () => {
    const { queue = [] } = await chrome.storage.local.get({ queue: [] });
    return queue.slice(0, n);
  });
}

function removeIds(ids) {
  const gone = new Set(ids);
  return locked(async () => {
    const { queue = [] } = await chrome.storage.local.get({ queue: [] });
    const rest = queue.filter((q) => !gone.has(q.id));
    await chrome.storage.local.set({ queue: rest, queueCount: rest.length });
    return rest.length;
  });
}

// ---------- sending ----------

async function post(settings, events) {
  const url = observeUrl(settings.server);
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), FETCH_TIMEOUT_MS);
  try {
    const res = await fetch(url, {
      method: "POST",
      headers: { "content-type": "application/json", authorization: "Bearer " + settings.token },
      body: JSON.stringify({ device: settings.staff, events }),
      signal: ctrl.signal,
      credentials: "omit",
      cache: "no-store",
    });
    return { ok: res.ok, status: res.status };
  } finally {
    clearTimeout(timer);
  }
}

function describeError(e) {
  if (e && e.name === "AbortError") return "The server did not answer in time.";
  if (e instanceof TypeError) return "Could not reach the server. Is it running, and is the address right?";
  return (e && e.message) || String(e);
}

function describeStatus(status) {
  if (status === 401 || status === 403) return "The server refused the token (HTTP " + status + "). Check the token in Settings.";
  if (status === 404) return "The server does not accept observations at /v1/observe (HTTP 404).";
  return "The server answered HTTP " + status + ".";
}

let flushing = false;
let flushTimer = null;

async function flush() {
  if (flushing) return;
  flushing = true;
  if (flushTimer) clearTimeout(flushTimer);
  flushTimer = null;
  try {
    for (;;) {
      const settings = await getSettings();
      const batch = await peek(BATCH);
      if (!batch.length) break;
      if (!settings.token) {
        await chrome.storage.local.set({ lastError: { at: Date.now(), message: "Not set up yet: add the server token in Settings." } });
        break;
      }
      let result;
      try {
        result = await post(settings, batch.map((q) => q.event));
      } catch (e) {
        await chrome.storage.local.set({ lastError: { at: Date.now(), message: describeError(e) } });
        break;
      }
      if (!result.ok) {
        await chrome.storage.local.set({ lastError: { at: Date.now(), message: describeStatus(result.status) } });
        break;
      }
      await removeIds(batch.map((q) => q.id));
      await chrome.storage.local.set({ lastSync: Date.now(), lastError: null });
      if (batch.length < BATCH) break;
    }
  } finally {
    flushing = false;
  }
}

function scheduleFlush() {
  if (flushTimer) return;
  flushTimer = setTimeout(() => {
    flushTimer = null;
    flush();
  }, FLUSH_DELAY_MS);
}

// ---------- event intake ----------

const str = (v, n) => (v == null ? null : String(v).slice(0, n));

function cleanEvent(e) {
  if (!e || typeof e !== "object" || !KINDS.has(e.kind)) return null;
  let fields = null;
  if (e.kind === "submit" && e.fields && typeof e.fields === "object") {
    fields = {};
    for (const [k, v] of Object.entries(e.fields).slice(0, 100)) fields[String(k).slice(0, 80)] = str(v, 200);
  }
  const at = new Date(e.at);
  return {
    at: isNaN(at) ? new Date().toISOString() : at.toISOString(),
    kind: e.kind,
    host: str(e.host, 255),
    path: str(e.path, 1000),
    title: str(e.title, 200),
    label: str(e.label, 80),
    value: str(e.value, 200),
    fields,
  };
}

async function acceptEvent(raw, sender) {
  // Defense in depth: only keep events from a content script on a watched, unpaused site, whose host matches
  // the frame that sent it.
  if (!sender.tab || sender.id !== chrome.runtime.id) return;
  const settings = await getSettings();
  if (settings.pausedUntil > Date.now()) return;
  const frameHost = hostOf(sender.url);
  if (!isWatchedHost(frameHost, settings.sites)) return;
  const event = cleanEvent(raw);
  if (!event || event.host !== frameHost) return;
  const count = await enqueue(event);
  if (count >= FLUSH_AT) flush();
  else scheduleFlush();
}

async function injectHistoryHook(sender) {
  if (!sender.tab || sender.tab.id == null) return;
  try {
    await chrome.scripting.executeScript({
      target: { tabId: sender.tab.id, frameIds: [sender.frameId || 0] },
      files: ["pagehook.js"],
      world: "MAIN",
      injectImmediately: true,
    });
  } catch (_) {
    // Frame went away, or Chrome forbids scripting there. Page loads and back/forward are still recorded.
  }
}

async function sendTestEvent() {
  const settings = await getSettings();
  if (!settings.token) return { ok: false, message: "Add the server token first." };
  const event = {
    at: new Date().toISOString(),
    kind: "nav",
    host: "practiceos-watcher.test",
    path: "/test",
    title: "practiceOS Watcher test event",
    label: null,
    value: null,
    fields: null,
  };
  try {
    const r = await post(settings, [event]);
    if (r.ok) {
      await chrome.storage.local.set({ lastSync: Date.now(), lastError: null });
      return { ok: true, message: "It worked: the server accepted a test event (HTTP " + r.status + ")." };
    }
    return { ok: false, message: describeStatus(r.status) };
  } catch (e) {
    return { ok: false, message: describeError(e) };
  }
}

const fromExtensionPage = (sender) =>
  sender.id === chrome.runtime.id && !sender.tab && String(sender.url || "").startsWith(chrome.runtime.getURL(""));

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || typeof msg !== "object") return;
  if (msg.type === "event") {
    acceptEvent(msg.event, sender).catch(() => {});
    return;
  }
  if (msg.type === "watching") {
    (async () => {
      const settings = await getSettings();
      const frameHost = hostOf(sender.url);
      const ok = isWatchedHost(frameHost, settings.sites) && !(settings.pausedUntil > Date.now());
      if (ok) await injectHistoryHook(sender);
      const topWatched = !!(sender.tab && isWatchedHost(hostOf(sender.tab.url), settings.sites));
      sendResponse({ topWatched });
    })().catch(() => sendResponse({ topWatched: false }));
    return true;
  }
  if (msg.type === "test" && fromExtensionPage(sender)) {
    sendTestEvent().then(sendResponse);
    return true;
  }
  if (msg.type === "flush" && fromExtensionPage(sender)) {
    flush().then(() => sendResponse({ done: true }));
    return true;
  }
});

// ---------- badge ----------

async function updateBadge(tabId, url, settings) {
  settings = settings || (await getSettings());
  const watched = isWatchedHost(hostOf(url), settings.sites);
  const paused = settings.pausedUntil > Date.now();
  let text = "";
  let color = "#d93025";
  if (watched && !paused) text = "REC";
  else if (watched && paused) {
    text = "II";
    color = "#6b7280";
  }
  try {
    await chrome.action.setBadgeText({ tabId, text });
    if (text) {
      await chrome.action.setBadgeBackgroundColor({ tabId, color });
      if (chrome.action.setBadgeTextColor) await chrome.action.setBadgeTextColor({ tabId, color: "#ffffff" });
    }
  } catch (_) {
    // Tab closed meanwhile.
  }
}

async function refreshAllBadges() {
  const settings = await getSettings();
  const tabs = await chrome.tabs.query({});
  await Promise.all(tabs.map((t) => updateBadge(t.id, t.url, settings)));
}

chrome.tabs.onUpdated.addListener((tabId, info, tab) => {
  if (info.url || info.status) updateBadge(tabId, tab.url);
});
chrome.tabs.onActivated.addListener(({ tabId }) => {
  chrome.tabs.get(tabId).then((t) => updateBadge(tabId, t.url)).catch(() => {});
});

chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "managed") {
    applyManaged();
    return;
  }
  if (area !== "local") return;
  if ("sites" in changes || "pausedUntil" in changes) refreshAllBadges();
  if ("pausedUntil" in changes) {
    const until = Number(changes.pausedUntil.newValue) || 0;
    if (until > Date.now()) chrome.alarms.create("resume", { when: until + 1000 });
    else chrome.alarms.clear("resume");
  }
  if ("token" in changes || "server" in changes) scheduleFlush();
});

// ---------- timers ----------

// Chrome's minimum alarm period is 30 s; the 10 s timer in scheduleFlush covers the common case while the
// worker is awake, and the alarm is the backstop.
function ensureAlarm() {
  chrome.alarms.get("flush", (a) => {
    if (!a) chrome.alarms.create("flush", { periodInMinutes: 0.5 });
  });
}

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "flush") flush();
  if (alarm.name === "resume") refreshAllBadges();
});

async function startup() {
  await ensureDefaults();
  await applyManaged();
  ensureAlarm();
  await refreshAllBadges();
}

chrome.runtime.onInstalled.addListener((details) => {
  startup().then(() => {
    if (details.reason === "install") chrome.runtime.openOptionsPage();
  });
});
chrome.runtime.onStartup.addListener(() => {
  startup();
});
ensureAlarm();
