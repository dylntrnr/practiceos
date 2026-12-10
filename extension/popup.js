"use strict";

const $ = (id) => document.getElementById(id);
const HOUR = 60 * 60 * 1000;
let host = "";

function normalizeSite(s) {
  s = String(s || "").trim().toLowerCase();
  s = s.replace(/^[a-z]+:\/\//, "").replace(/[/?#].*$/, "").replace(/:\d+$/, "");
  return s.replace(/^\*\./, "").replace(/\.$/, "");
}

// The list entry that covers this host (the host itself or a parent domain), or "".
function matchingSite(h, sites) {
  h = String(h || "").toLowerCase();
  if (!h) return "";
  return (sites || []).find((raw) => {
    const s = normalizeSite(raw);
    return s && (h === s || h.endsWith("." + s));
  }) || "";
}

function when(ms) {
  if (!ms) return "Never";
  const d = new Date(ms);
  const sameDay = d.toDateString() === new Date().toDateString();
  const time = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return sameDay ? "Today " + time : d.toLocaleDateString() + " " + time;
}

async function currentHost() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  try {
    const u = new URL(tab && tab.url);
    return u.protocol === "http:" || u.protocol === "https:" ? u.hostname : "";
  } catch (_) {
    return "";
  }
}

async function render() {
  const s = await chrome.storage.local.get({
    sites: [], pausedUntil: 0, queueCount: 0, lastSync: 0, lastError: null, managedKeys: [], token: "",
  });
  const paused = s.pausedUntil > Date.now();
  const site = matchingSite(host, s.sites);
  const sitesLocked = (s.managedKeys || []).includes("sites");

  const watch = $("watch");
  const pause = $("pause");
  if (!host) {
    $("headline").textContent = "Nothing to learn on this page.";
    $("detail").textContent = "practiceOS only watches websites you add.";
    $("dot").className = "dot";
    watch.hidden = true;
  } else if (site) {
    $("headline").textContent = paused ? "Paused on " : "Learning from ";
    const b = document.createElement("span");
    b.className = "host";
    b.textContent = host;
    $("headline").appendChild(b);
    $("detail").textContent = paused
      ? "Nothing is recorded until " + new Date(s.pausedUntil).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) + "."
      : "Your clicks and typing here help practiceOS learn the job. Passwords and card numbers are never recorded.";
    $("dot").className = paused ? "dot" : "dot on";
    watch.hidden = false;
    watch.className = "";
    watch.textContent = "Stop watching this site";
    watch.disabled = sitesLocked;
    watch.title = sitesLocked ? "Your IT team manages the site list." : "";
  } else {
    $("headline").textContent = "Not watching ";
    const b = document.createElement("span");
    b.className = "host";
    b.textContent = host;
    $("headline").appendChild(b);
    $("detail").textContent = "Nothing on this site is recorded.";
    $("dot").className = "dot";
    watch.hidden = false;
    watch.className = "primary";
    watch.textContent = "Watch this site";
    watch.disabled = sitesLocked;
    watch.title = sitesLocked ? "Your IT team manages the site list." : "";
  }

  pause.hidden = !paused && !(s.sites || []).length;
  pause.textContent = paused ? "Resume" : "Pause 1 hour";

  $("queued").textContent = s.queueCount === 1 ? "1 step" : s.queueCount + " steps";
  $("lastSync").textContent = when(s.lastSync);
  const err = s.lastError && s.lastError.message;
  $("lastError").textContent = err || "None";
  $("lastError").className = err ? "err" : "";
}

$("watch").addEventListener("click", async () => {
  const { sites = [] } = await chrome.storage.local.get({ sites: [] });
  const site = matchingSite(host, sites);
  const next = site ? sites.filter((x) => x !== site) : sites.concat([host]);
  await chrome.storage.local.set({ sites: next });
});

$("pause").addEventListener("click", async () => {
  const { pausedUntil = 0 } = await chrome.storage.local.get({ pausedUntil: 0 });
  await chrome.storage.local.set({ pausedUntil: pausedUntil > Date.now() ? 0 : Date.now() + HOUR });
});

$("sendNow").addEventListener("click", async (e) => {
  e.preventDefault();
  $("sendNow").textContent = "Sending…";
  try {
    await chrome.runtime.sendMessage({ type: "flush" });
  } catch (_) {}
  $("sendNow").textContent = "Send now";
});

$("settings").addEventListener("click", (e) => {
  e.preventDefault();
  chrome.runtime.openOptionsPage();
});

chrome.storage.onChanged.addListener((_, area) => {
  if (area === "local") render();
});

currentHost().then((h) => {
  host = h;
  render();
});
