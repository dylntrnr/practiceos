"use strict";

const $ = (id) => document.getElementById(id);
const DEFAULTS = { server: "http://localhost:8740", token: "", staff: "", sites: [], managedKeys: [] };

function normalizeSite(s) {
  s = String(s || "").trim().toLowerCase();
  s = s.replace(/^[a-z]+:\/\//, "").replace(/[/?#].*$/, "").replace(/:\d+$/, "");
  return s.replace(/^\*\./, "").replace(/\.$/, "");
}

function parseSites(text) {
  const out = [];
  for (const line of String(text).split(/[\n,]+/)) {
    const s = normalizeSite(line);
    if (s && !out.includes(s)) out.push(s);
  }
  return out;
}

function checkServer(value) {
  let u;
  try {
    u = new URL(value);
  } catch (_) {
    return { ok: false, message: "The server address doesn't look right. Example: http://localhost:8740" };
  }
  if (u.protocol !== "http:" && u.protocol !== "https:") {
    return { ok: false, message: "The server address must start with http:// or https://" };
  }
  const local = ["localhost", "127.0.0.1", "[::1]"].includes(u.hostname);
  return { ok: true, insecure: u.protocol === "http:" && !local };
}

function show(message, kind) {
  $("status").textContent = message;
  $("status").className = kind || "";
}

async function load() {
  const s = await chrome.storage.local.get(DEFAULTS);
  $("server").value = s.server;
  $("token").value = s.token;
  $("staff").value = s.staff;
  $("sites").value = (s.sites || []).join("\n");
  const managed = s.managedKeys || [];
  for (const k of managed) if ($(k)) $(k).disabled = true;
  $("managed").hidden = !managed.length;
  updateWarn();
}

function updateWarn() {
  const c = checkServer($("server").value.trim());
  $("httpWarn").hidden = !(c.ok && c.insecure);
}

async function save() {
  const server = $("server").value.trim().replace(/\/+$/, "") || DEFAULTS.server;
  const c = checkServer(server);
  if (!c.ok) {
    show(c.message, "bad");
    return false;
  }
  const { managedKeys = [] } = await chrome.storage.local.get({ managedKeys: [] });
  const patch = {
    server,
    token: $("token").value.trim(),
    staff: $("staff").value.trim(),
    sites: parseSites($("sites").value),
  };
  for (const k of managedKeys) delete patch[k];
  await chrome.storage.local.set(patch);
  $("server").value = server;
  if (patch.sites) $("sites").value = patch.sites.join("\n");
  show("Saved.", "ok");
  return true;
}

$("server").addEventListener("input", updateWarn);

$("form").addEventListener("submit", (e) => {
  e.preventDefault();
  save();
});

$("test").addEventListener("click", async () => {
  if (!(await save())) return;
  show("Sending a test event…");
  try {
    const r = await chrome.runtime.sendMessage({ type: "test" });
    show((r && r.message) || "No answer.", r && r.ok ? "ok" : "bad");
  } catch (e) {
    show("Could not send: " + ((e && e.message) || e), "bad");
  }
});

load();
