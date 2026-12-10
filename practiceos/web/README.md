# practiceOS staff web app

`index.html` is the whole app: one file, inline CSS and vanilla JS, no external scripts, fonts or analytics.
Serve it as-is. It calls the API with **relative** URLs (`api/jobs`), so it works at `/` or under a prefix
such as `/p/smith-eye/`. Serve the page at a URL ending in `/` (redirect `/p/smith-eye` to `/p/smith-eye/`),
otherwise relative URLs resolve one level up.

## Login

Open `…/?t=<token>` once. The page stores the token in localStorage, removes `t` from the URL and sends
`Authorization: Bearer <token>` on every request. A 401 from any endpoint clears the token and shows
"Ask your practice admin for your login link". "Sign out" clears it too.

## API it expects (JSON, relative to the page)

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `api/me` | | `{id, name, role: "physician"\|"staff", practice}` |
| GET | `api/jobs` | | `[{job, title, about, stage, accuracy: {graded, correct, rate}, observed_7d, next: {stage, ready, needs: [str]}, gate: {ok, why}}]` |
| POST | `api/jobs/{job}/stage` | `{stage}` | the updated job (physician only; up or back one step) |
| GET | `api/queue` | | `[{id, job, at, summary, detail, patient}]` |
| POST | `api/queue/{id}` | `{action: "approve"\|"reject", note}` | `{ok, result}` |
| GET | `api/shadow` | | `[{id, job, at, summary, detail, patient}]` |
| POST | `api/shadow/{id}` | `{correct: bool, note}` | `{ok}` |
| GET | `api/specs` | | `[{page, job, status: "draft"\|"approved"\|"changed since approval", passed, failed, errors: [str], body}]` |
| POST | `api/specs/approve` | `{page}` | `{ok}` (physician only) |
| GET | `api/setup` | | `{done, steps: [{id, title, done, help, fields: [{name, label, secret, value}], upload}]}` |
| POST | `api/setup` | `{id, values: {name: value}}` | same shape as GET |
| POST | `api/setup/upload?id=<step id>` | raw CSV, `Content-Type: text/csv` | same shape as GET |
| POST | `api/chat` | `{message}` | `{answer}` (markdown; may take up to 120 s, the page waits 180 s) |
| GET | `api/activity` | | `[{at, text}]`, newest first |

Details the page relies on:

- **Status codes.** 401 means "not signed in" (login screen). Any other non-2xx is shown inline next to the
  thing the person clicked. A 2xx body with `ok: false` also counts as a failure.
- **Error messages.** Send `{"error": {"message": "..."}}` or `{"error": "..."}`; the text is shown to staff, so
  write it for them. Without one the page falls back to plain text per status (403 "Only the physician can do
  this.", 404 "not there any more", 409 "someone else already handled this", 5xx "try again").
- **Ids** in queue and shadow must stay stable between polls: Today refreshes every 30 s and keeps the cards
  a person is typing in.
- **`at`** may be ISO 8601 or epoch seconds or milliseconds.
- **`patient`** may be a string or an object with `name`. **`detail`** may be a markdown string or a flat object.
- **`accuracy`**: the page shows `correct of graded` and computes the percent itself; `rate` is not used.
- **Secrets in setup.** Secret fields are never prefilled (don't send their values at all). A blank secret
  field is left out of `values`, meaning "keep the saved one".
- **`role`** is checked in the UI only to hide buttons and the Setup tab; the server must enforce it.
- Setup appears first after login for the physician when `done` is false. Staff do not see the Setup tab.
- Chat is one request at a time per page and the conversation lives only in page memory.
