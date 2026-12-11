# practiceOS Watcher (Chrome extension)

The watcher runs on the practice's front-desk computers. While staff work in the practice's web apps (the EMR,
payer portals, the fax site), it records what they do as short structured steps (which page, which button,
which field got which value) and sends them to the practice's own practiceOS server. practiceOS learns the jobs
from these steps. It does not record video, screenshots, or keystrokes.

The steps contain patient information (PHI). They go only to the server address set in the extension's
settings, and nowhere else. The extension has no analytics and loads nothing from the internet.

## Install (one computer)

1. Copy this `extension/` folder to the computer.
2. Open Chrome and go to `chrome://extensions`.
3. Turn on **Developer mode** (top right).
4. Click **Load unpacked** and choose the `extension/` folder.
5. Pin the extension (puzzle-piece icon → pin "practiceOS Watcher") so the badge is visible.

The settings page opens by itself after the first install.

## Using it on this computer

If practiceOS runs on this same computer (the desktop app, [docs/desktop.md](../docs/desktop.md)), keep the default server address `http://127.0.0.1:8740` and paste the token shown on the web app's **Setup** screen under "Watcher extension".

## Set up

On the server, make a token for the desk (any staff token works, e.g. one from `pos staff add`), and make
sure `pos serve` is reachable from the front-desk computer (it listens on 127.0.0.1 unless started with
`--host`; put TLS in front of it when it is on another machine).

Then in the extension's **Settings** (popup → Settings, or right-click the icon → Options):

- **Server address**: e.g. `https://pos.practice.lan` (default `http://127.0.0.1:8740`).
- **Server token**: the token from above. Nothing is sent until a token is set.
- **Who uses this computer**: e.g. `frontdesk`. It is sent as `device` with every batch.
- **Sites to learn from**: one hostname per line, e.g. `emr.example.com`. Subdomains are included
  (`example.com` also covers `portal.example.com`). The list is empty after install, so the extension
  watches nothing until a site is added. Staff can also add the current site with **Watch this site** in the
  popup.

Click **Send test event**: it saves, then sends one test step and shows whether the server accepted it.

## What staff see

- A small pill in the bottom-right corner of every watched page: "practiceOS is learning from this page ·
  pause". Clicking it pauses watching everywhere for one hour.
- The toolbar badge: **REC** (red) on tabs of a watched site, **II** on a watched site while paused, nothing
  elsewhere.
- The popup: whether this site is watched, **Watch this site / Stop watching this site**, **Pause 1 hour /
  Resume**, how many steps are waiting to be sent, when they were last sent, and the last problem, if any.

## What is recorded

Only on watched sites, only while not paused:

| kind     | when                                                                  | what                                                           |
|----------|-----------------------------------------------------------------------|----------------------------------------------------------------|
| `nav`    | page load, and URL changes inside single-page apps (pushState, back/forward, hash routes) | page path and title                      |
| `click`  | clicks on buttons, links, `[role=button]`, submit/button inputs       | the button's text (aria-label, text, value or title; 80 chars) |
| `input`  | a field is changed (input, select, textarea)                          | the field's label and its new value (200 chars)                |
| `submit` | a form is submitted                                                   | every field's label and value (hidden fields skipped)          |

Each step also has the time, the hostname, the path and the page title. The path is the URL path (plus a
`#/route` for hash-routed apps); query strings are left out because they often carry login tokens.

## What is never recorded

- Anything on sites that aren't on the list, and anything while paused.
- Passwords and other secrets. For these fields only the label is kept, and the value is
  `"[not recorded]"`:
  - `input type=password`;
  - fields whose `autocomplete` contains `cc-` (card details), `one-time-code`, `current-password` or
    `new-password`;
  - fields whose name, id, label, aria-label or placeholder matches
    `pass|pwd|ssn|social|card|cvv|cvc|otp|token|secret`.
- Hidden form fields (they hold things like session tokens).
- Mouse movement, scrolling, keystrokes, screenshots, page content that wasn't clicked or typed.
- Clicks on the extension's own pill.
- Nothing is written to the browser console.

## Where data goes

Steps wait in the extension's local storage (at most 5,000; the oldest are dropped beyond that) and are sent
in batches of up to 200 to `{server}/v1/observe` about every 10 seconds, or as soon as 50 are waiting (Chrome
may stretch the timer to 30 seconds when the browser is idle). On success they are deleted from the computer;
on failure they stay and the popup shows the problem.

```
POST {server}/v1/observe
content-type: application/json
authorization: Bearer {token}

{
  "device": "frontdesk",
  "events": [
    {"at": "2026-12-10T15:04:05.123Z", "kind": "nav",    "host": "emr.example.com", "path": "/patients/search",
     "title": "Patient search", "label": null, "value": null, "fields": null},
    {"at": "2026-12-10T15:04:09.871Z", "kind": "input",  "host": "emr.example.com", "path": "/patients/search",
     "title": "Patient search", "label": "Last name", "value": "Rivera", "fields": null},
    {"at": "2026-12-10T15:04:11.002Z", "kind": "click",  "host": "emr.example.com", "path": "/patients/search",
     "title": "Patient search", "label": "Search", "value": null, "fields": null},
    {"at": "2026-12-10T15:06:40.410Z", "kind": "submit", "host": "emr.example.com", "path": "/login",
     "title": "Sign in", "label": "login", "value": null,
     "fields": {"Username": "frontdesk1", "Password": "[not recorded]"}}
  ]
}
```

## Why the extension asks for these permissions

- **`<all_urls>` host access.** Two reasons. (1) The server is self-hosted at an address only the practice
  knows (localhost, a LAN name, its own domain), so the extension can't list it in advance. (2) The watched
  sites are chosen by the practice after install. The content script loads on every page but immediately
  checks the site list and does nothing on a site that isn't on it. Chrome shows this as "Read and change all
  your data on all websites"; in practice the extension reads only allowlisted sites and talks only to the
  configured server.
- **storage / unlimitedStorage**: settings and the queue of unsent steps (unlimited so a long server outage
  doesn't hit Chrome's 10 MB cap before the 5,000-step cap).
- **alarms**: the periodic send.
- **scripting**: on watched pages only, adds a tiny hook (`pagehook.js`) to notice URL changes made by
  single-page apps. It reads and sends nothing itself.

## For IT: managed install

**Install for every desk with policy.** Chrome can force-install only a packed extension with an update URL
(or a Chrome Web Store listing; an unlisted or private listing is fine):

1. Pack it: `chrome://extensions` → **Pack extension** → choose this folder. Keep the `.pem` key safe; it
   fixes the extension ID. Use the same key for every update.
2. Host `practiceos-watcher.crx` and an update manifest on an internal web server:

   ```xml
   <?xml version='1.0' encoding='UTF-8'?>
   <gupdate xmlns='http://www.google.com/update2/response' protocol='2.0'>
     <app appid='EXTENSION_ID'>
       <updatecheck codebase='https://it.practice.lan/practiceos-watcher.crx' version='0.1.0' />
     </app>
   </gupdate>
   ```

3. Set the `ExtensionInstallForcelist` policy to `EXTENSION_ID;https://it.practice.lan/updates.xml`
   (Windows: Group Policy, Google Chrome → Extensions; macOS: a configuration profile for `com.google.Chrome`;
   Linux: a JSON file in `/etc/opt/chrome/policies/managed/`). On Windows and macOS, Chrome only accepts
   off-store force-installs on domain-joined or MDM-managed machines.

**Preconfigure settings with policy.** The extension reads Chrome's managed storage (schema in
`managed_schema.json`). Values set there override local settings and are greyed out on the settings page.
Set them under the `3rdparty` → `extensions` → `EXTENSION_ID` policy, e.g. on Linux
`/etc/opt/chrome/policies/managed/practiceos-watcher.json`:

```json
{
  "3rdparty": {
    "extensions": {
      "EXTENSION_ID": {
        "server": "https://pos.practice.lan",
        "token": "TOKEN_FOR_THIS_DESK",
        "staff": "frontdesk",
        "sites": ["emr.example.com", "portal.payer.com", "fax.example.net"]
      }
    }
  }
}
```

On Windows the same keys go under
`HKLM\Software\Policies\Google\Chrome\3rdparty\extensions\EXTENSION_ID\policy`. Check `chrome://policy` to
see what Chrome picked up.

Because the token is a per-desk secret, prefer one token per computer, so a lost or retired machine can be
revoked on the server alone.

## Files

- `manifest.json`: Manifest V3.
- `background.js`: service worker; queue, sending, badge, managed settings.
- `content.js`: runs on pages; records steps on watched sites and shows the pill.
- `pagehook.js`: injected into watched pages only, to see single-page-app URL changes.
- `popup.html`, `popup.js`: the toolbar popup.
- `options.html`, `options.js`: the settings page.
- `managed_schema.json`: settings IT can set through policy.
- `icons/`: toolbar icons.
