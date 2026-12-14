# practiceOS and doxy.me (telehealth)

A first doxy.me app, "practiceOS", that puts practiceOS's approvals in the provider's doxy.me dashboard and tells
practiceOS who is in the waiting room and when a visit ends. Prototype, built and run on a doxy.me Blitz Box
(dev stack) on 2026-12-11. Example data only: the practiceOS side was `pos demo` (synthetic patients) and the
doxy.me side a seeded test provider with a patient named "Example Patient".

## What a doxy.me app can do

An app is an iframe the doxy.me page embeds. It talks to the page only through the extensions toolkit
(`@doxyme/extensions-toolkit`, `-toolkit-react`) and only through the capabilities its `manifest.json` declares.
It never sees the host's DOM or API. Sources below are paths in doxyme-core unless they say otherwise.

| What | Capability | Notes and source |
|---|---|---|
| A panel on the provider dashboard | `dashboard-applet` | No visit, so no Hotpot data. Mounted only while the dashboard page is shown, so it hears nothing while the provider is in a call. `apps/extensions/docs/build_an_extension/configure_capabilities/22_dashboard_applet.md`; mounted by `apps/frontend/layout/account/dashboard/dashboardLayout.tsx` |
| Other surfaces | `call-frame-applet` (in-call panel, provider opens it), `post-call-applet` (after a call), `page-applet`, `modal-applet`, `overlay-applet`, `config-applet` (Settings → Apps; the app owns persistence) | Table "Which applet" in `apps/extensions/AGENTS.md`. `headless-applet` is being removed and a new declaration fails a test |
| Who is in the provider's room | `multiplayer-room` | `participant-list`, `joined`, `departed` events. The host fills it from the realtime members of the room that are not offline (`apps/frontend/hooks/useExtensions/useExtensionsMultiplayer/useExtensionsMultiplayerRoom.ts`), so a patient who checks in appears. The payload has an opaque id and, if declared, username, avatar, invite id, IP; no role and no waiting/in-call status (`libs/extensions/common/src/specs/capabilities/multiplayer/multiplayer.ts`). Mounted app-wide in `apps/frontend/components/extensions/extensionsMain/extensionsInitCapabilities.tsx` |
| Call lifecycle | `app-events` | `provider-joined`, `provider-left`, `session-ended`, `leave-postcall`, each with the Vonage `sessionId`. `.../configure_capabilities/26_app_events.md` |
| Which visits are in the call | `visit` (+ `extension-token` for Hotpot) | Joins and leaves of Hotpot Visits; not presence. `.../33_visit.md` |
| Facts about the user | `receive-context` | role, username, clinicId, tenantId, **personalRoomUrl** (provider only), locale, theme, subscription, userId, sessionId, patient IP, features, permissions. `.../11_receive_context.md` |
| The clinic's members | `receive-tenant-context` | `users` roster. `.../31_receive_tenant_context.md` |
| Auth to the app's own backend | `app-token` | A 5-minute JWT from the host: provider id, tenant id, manifest name, app permissions and features; a patient JWT on the patient side. `.../02_app_token.md` |
| Other | `notification`, `alert-banner`, `play-sound`, `storage` (in-memory only), `feature-flag`, `file-service`, `photo-capture`, `media-control`, `video-frames`, `audio-frames`, `transcription`, `sip`, `backend` (POSTs selected events to a URL, provider side only) | One page each under `.../configure_capabilities/`; the spec of each is `libs/extensions/common/src/specs/capabilities/<name>/` |

What it does **not** offer, as far as the code shows:

- **No check-in, intake-form or waiting-room event of its own.** Arrival is only visible as a room participant
  joining (`multiplayer-room`). Nothing says "checked in" vs "in a call", and another provider in a shared clinic
  room would look the same.
- **No messaging or patient-invite API.** The dashboard's Invite and Copy link buttons are host UI; no capability
  sends a text, email or invite. An app learns the room link (`personalRoomUrl`) and must send it itself.
- **No server-side webhooks for apps.** Everything above reaches the browser tab of a signed-in provider. With
  the dashboard closed, nothing is sent.
- **Manifests are registered by doxy.me.** "The manifest is registered in the Extensions Registry before an
  extension can be used. Ask the engineer to register it" (`apps/extensions/AGENTS.md`, Building an extension).
  Outside production a provider can sideload an app with
  `…/account/dashboard#sideloadExtension=<app base URL>;<encodeURIComponent(manifest JSON)>` (the template's
  README). That README says sideloading is off in production; `apps/extensions/docs/extension-architecture.md`
  (Local development and sideloading) says a production sideload lasts only for the browser session. Either way
  it is a developer tool, not how a practice would install the app.

## What was built, and where

The app is its own git repository, made by `blitz smiley-panna-cotta app create practiceos` from the template
`doxyme/cooks/blitz-app-template`:

    /srv/blitz/workstreams/smiley-panna-cotta/apps/practiceos     (branch main, no remote yet)

It is not copied into this repository: blitz runs an app only from its own repo (a root `manifest.json`, a
`dev` script, `bun.lock`). **It exists only on the Blitz Box `smiley-panna-cotta` so far.** A box stopped for
14 days is deleted, so give it a GitLab project and push it (`git remote add origin …; git push -u origin main`).

| File | What |
|---|---|
| `manifest.json` | `dashboard-applet` and `post-call-applet` (both `autoAttachFor: tenant`), `receive-context` (role, personalRoomUrl, sessionId), `multiplayer-room` (id only, no names) |
| `src/App.tsx` | The dashboard panel: Needs your OK (Approve/Reject), Was I right? (Right/Wrong), the waiting room, Settings |
| `src/PostCall.tsx` | Sends `visit-ended` when the post-call screen opens |
| `src/pos.ts` | practiceOS client, settings, and the event → watcher-event mapping |
| `src/waitTracker.ts` | Join/leave times and the "waited longer than N minutes" rule |
| `vite.config.ts` | Proxies `<base>pos/…` to `POS_PROXY_TARGET` (default `http://127.0.0.1:8740`) |
| `scripts/pos-cors.ts` | A small CORS front for `pos serve`, for a deployment without the Vite proxy |
| `tests/` | 9 tests under `bun test` (API calls, event shapes, wait rule) |

What it calls on practiceOS (`practiceos/serve.py`), with a staff token as Bearer:

- `GET /api/queue`, `GET /api/shadow` every 30 s; `POST /api/queue/<id>` `{"action":"approve"|"reject"}`;
  `POST /api/shadow/<id>` `{"correct":true|false}`.
- `POST /v1/observe` `{"device":"doxy.me","events":[…]}`. `observe.add_watch` keeps only the kinds `nav`,
  `click`, `input`, `submit`, so every telehealth event is a `nav` on host `doxy.me`, its name in `label` and
  `fields.event`:

| Event | `path` | `fields` |
|---|---|---|
| A patient joins the room | `/telehealth/waiting-room/joined` | `participant` (12-hex hash of the realtime id), `already_waiting` if present when the dashboard opened |
| Waited ≥ N minutes (once per stay) | `/telehealth/waiting-room/waited-long` | `participant`, `waited_min`, `threshold_min` |
| Left the room | `/telehealth/waiting-room/left` | `participant`, `waited_min` |
| Visit ended | `/telehealth/visit/ended` | `session` (Vonage session id) |
| Room link | `/telehealth/settings/room-link` | `setting: room_link`, `room_link` |

No patient name is sent: the app declares only `id` for room participants and hashes it.

### The room link as a setting

`message.py` fills templates from `skills/patient-outreach/settings.json` (`fill = {…, **s, …}` in `send`), so a
key there becomes a template field. To let outreach texts carry the telehealth link:

```json
{ "room_link": "https://doxy.me/yourroom" }
```

in `~/.practiceos/skills/patient-outreach/settings.json`, then `{room_link}` in a template, e.g. a
`telehealth-reminder` template in `templates.md`. The app's Settings → "Send to practiceOS" sends the provider's
`personalRoomUrl` as the `room-link` event above, so the agent sees it in `records/observed/` and can propose the
settings change; serve.py has no endpoint that writes skill settings, so a person or the agent still makes the edit.

## How to run it

On the box (or any machine with blitz and a doxy.me core checkout):

```
POS_HOME=<a demo home> pos demo                        # synthetic practice
pos staff add appdemo "doxy.me app" --role staff       # the token goes in the app's Settings
POS_HOME=<same> pos serve 8740                         # 127.0.0.1:8740
blitz smiley-panna-cotta up --dev                      # the app runs under /ext-practiceos/ with its proxy
blitz smiley-panna-cotta seed solo                     # a test provider; sign in from the control UI
```

Then open the dashboard with the sideload hash:
`https://smiley-panna-cotta.blitz.box:20100/account/dashboard#sideloadExtension=https://smiley-panna-cotta.blitz.box:20100/ext-practiceos/;<encoded manifest.json>`,
open Settings in the panel and paste the token. URLs are reachable on the tailnet only.

The proxy needs the Vite dev server (`up --dev`). In built mode blitz serves the app's `dist/` itself and answers
`/ext-practiceos/pos/…` with 404, so the panel cannot reach practiceOS there.

## What was verified (on the box, 2026-12-11)

Driven with Playwright against the box's own doxy.me stack (master, dev mode), the app sideloaded into the
provider dashboard:

- The panel renders in the dashboard and lists practiceOS's queue and shadow items through the proxy.
- Approve on a queued text: practiceOS recorded `approved` then `done` (demo SMS, nothing left the machine).
  Right on a shadow item: recorded `graded, correct`.
- A patient checking in at the room's check-in page: `patient-joined` reached `/v1/observe` within a second,
  `waited-long` after the threshold (set to 1 minute), `patient-left` when the patient's tab closed. Each landed
  in `records/observed/watch-<day>.jsonl`.
- Start video call, then End call: the post-call applet opened and `visit-ended` arrived with the session id.
- "Send to practiceOS" in Settings sent the provider's `personalRoomUrl` as a `room-link` event.
- `bun run validate` (typecheck, lint, 9 tests) passes.

## What is untested or known to be rough

- **Staging2.** Not loaded there. This box's workstream has a core stack, so blitz sideloads into the box's own
  frontend rather than Staging2 (`urls.appsSideloaded` exists only for an app-only workstream, and a box keeps one
  workstream). It should work from a tailnet browser signed in to Staging2 by opening
  `https://doxy-staging2.me/v2/account/dashboard#sideloadExtension=https://smiley-panna-cotta.blitz.box:20100/ext-practiceos/;<encoded manifest>`
  while the box runs `up --dev`; nobody has tried it.
- **CORS.** `pos serve` answers no `OPTIONS`, so a browser on another origin cannot call it. The Vite proxy and
  `scripts/pos-cors.ts` work around it. The real fix is in practiceOS: answer preflight for configured origins.
- **Token storage.** The staff token sits in the app origin's `localStorage` on the provider's computer. Under
  blitz the app shares doxy.me's origin (`/ext-practiceos/`), so the host page could read it. A hosted app on
  its own origin, or the host's `app-token` verified by practiceOS, should replace this.
- **Who counts as waiting.** `multiplayer-room` has no role or status: another provider in a shared clinic room
  counts as a "patient", and a patient already in a call is still "in the room". Times start when the dashboard
  opened for anyone already there.
- **Only while the dashboard is open.** No dashboard tab, no events. While the provider is in a call the
  dashboard applet is unmounted, so a patient who leaves during a call produces no `patient-left`. The post-call
  applet only fires if the provider reaches the post-call screen.
- **Group calls, clinics with several rooms, phone (SIP) patients, patients on the patient-side app**: not tried.
- **practiceOS side.** Nothing in practiceOS reads these events yet beyond `learn-from-watching`; no job,
  template or calendar event uses them. The practiceOS repo was changing while this was tested (a trust store
  for approvals); approvals were re-tested on the new code.
- **Template bug found:** under `blitz up --dev` the front proxy answers `/ext-<slug>/manifest.json` with raw
  JSON, so the template's `import manifest from '../manifest.json'` fails and the applet renders blank. The app
  avoids it (see `src/main.tsx`); the template `doxyme/cooks/blitz-app-template` has the same problem.

## After the visit (the first doxy.me job), 2026-12-14

The app's main panel is now **After the visit**: every video visit that ends becomes a card with what to bill, and
no-shows become a card with the follow-up. Code: `practiceos/visits.py` (practiceOS side) and `src/AfterVisit.tsx` in the app repository (below).

How it works:

- **Visit length without any panel open.** The manifest declares `app-events` and a `backend` capability whose
  `filter` is `app-events:provider-joined`, `provider-left` and `session-ended`. doxy.me's host then POSTs each of
  those from the provider's browser to `<practiceOS>/v1/doxy/<practice key>` (`pos visits key`), whatever page the
  provider is on. practiceOS sums the joined → left/ended segments: the minutes in the call, pauses excluded.
  Body: `{"runtimeId","type","payload":{"sessionId"}}` (`libs/extensions/bridge/src/runtimes/backend/backendRuntime.ts`).
- **The card.** The call is matched to the appointment nearest its start (within 45 minutes; else the card asks who
  it was). Code from the minutes (`sessions.py code`: 90791 intake; 90832/90834/90837 at 16/38/53 minutes; family
  90846/90847; under 16 minutes not billable), modifier 95 and POS 10 for video, claim if in network, superbill if
  out, then the practice's own rules. The card shows on the dashboard and on the post-call screen.
- **Edits become rules**, scoped to the payer and kind (and the code it would have been, for a code change).
- **Every decision is a test.** `records/decisions/after-visit.jsonl` keeps kind, minutes, telehealth, network and
  payer type, never a name, phone or note. `pos visits check` (and "n/n checks pass" on the panel) replays them all
  against today's rules; a new rule that contradicts past decisions shows up there.
- **Autopilot** is offered after `offer_at` cards in a row were sent without an edit (7 in the demo). On autopilot a
  card is sent as it is made, one in `spot_every` (10) still waits, any undo turns it off, and a visit with nothing to
  bill is never sent.
- **Groundwork for a shared collection:** `pos visits pool` counts what this practice could contribute, by kind,
  network and payer type. Nothing is sent; `visits.share_rules` in config.json is off and has no UI.
- **CORS:** `pos serve` now answers preflight for origins in `cors_origins` (config.json) or `POS_CORS_ORIGINS`.
- **Demo:** `pos demo --pack therapy` makes Willow Street Counseling: 6 synthetic clients, today's video visits
  around now (one already a no-show), a week of past visits with one correction (a Cigna claim rule).
  `POS_TIME_SCALE=60` makes each second of a call count as a minute, for demos only.

Verified on the box (dev stack, master), driven by Playwright with two browsers (provider, client), real doxy.me
calls: the backend capability delivered all four events; a 56-second call at ×60 became "54 min → 90837-95, claim"
on the post-call screen; Submit; autopilot offered at 7; a second call (45 min, Cigna out of network) was billed by
itself as 90834-95 claim through the learned rule; checks 9/9. A launch video was cut from that run (not in this repository). Tests: `tests/test_visits.py` (11), the app's `bun run validate` (12).

Not done or rough:

- The practice key in the backend URL is the only auth on `/v1/doxy/`. `isAuthRequired` with the host's app token,
  verified by practiceOS, should replace it once the manifest is registered.
- Matching by appointment time is a guess when two clients are booked close together; the card can be re-pointed.
- Claims and superbills go to `records/outbox/` (demo). No clearinghouse or email is connected.
- Payer rules (POS 02 vs 10, modifier 95 vs GT/none) differ by payer and year; the defaults are a starting point
  for the clinician to correct, not billing advice.
- The app needs `blitz up --dev` on the box (its Vite proxy reaches `pos serve`).

The app repository is still only on the box (`/srv/blitz/workstreams/smiley-panna-cotta/apps/practiceos`, branch
`main`, no remote). It uses doxy.me's internal packages and template, so it belongs in a private doxy.me GitLab
project, not in this public repository; push it there before the box is deleted (14 days stopped).

## Next steps for deeper integration

1. **Make it a real app.** A GitLab project for the repo, a hosted build on its own origin, the manifest
   registered by a doxy.me engineer, and installation per clinic. Replace the pasted staff token with the
   host's `app-token` JWT, verified by practiceOS (a new auth path in serve.py: per-tenant mapping from the
   token's `identity.tenantId` to a practice), and add CORS to serve.py for the app's origin.
2. **Telehealth as a practiceOS job.** Add `telehealth` (or extend `patient-outreach`) with templates that use
   `{room_link}`, a `room_link` key in settings, and events in `observe` with their own kind instead of `nav`.
3. **Pre-visit links.** The night-before and morning-of reminder for video visits: a template with the room
   link and the check-in URL (`<room>/-/check-in`), sent through `message.py` under `kit.act`, so it climbs the
   ladder like any text. Visit type (video vs office) has to come from the EMR's Appointment
   (`serviceType` or the location), which the `emr` skill would need to read.
4. **Waiting-room nudges.** A calendar event or a small rule on `waited-long`: at shadow, predict "tell the
   provider" or "text the patient we're running late"; at draft, queue it. Patients waiting are known only by
   a hash today; tying one to a chart needs the patient's identity, which the app should not send without
   minimum-necessary review. Options: match the check-in name to today's video appointments inside the app,
   or have doxy.me's invite carry an appointment reference.
5. **Telehealth billing rules** in `skills/billing-mind/` (payer rules and visit types), checked against current
   CMS and each payer's policy before use, as rules change year to year:
   - Place of service **02** (telehealth, patient not at home) and **10** (telehealth in the patient's home),
     instead of the office POS 11. Medicare and many commercial payers pay POS 10 differently from POS 02.
   - Modifier **95** (synchronous audio-video) where the payer requires it; some want it with POS 02/10, some
     with the in-person POS, some not at all. Audio-only is modifier 93 (or FQ for some programs).
   - A visit-type → CPT row for video visits, and an `estimate.py` check that a code is on the payer's telehealth
     list; the visit-ended event (with the session id) is the signal that a telehealth claim is due.
   - Eye care caveat: most of this practice's codes (920xx exams, imaging) are not telehealth-eligible; video
     visits are likely limited to E/M follow-ups and triage. Encode that in the specs first, as decision tables
     the physician approves, before any claim logic acts.
