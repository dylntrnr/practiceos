---
name: screen
description: Acting in an app that has no API, through the screen: take a screenshot, look at it, run a short plan of clicks and keys under the job's stage.
---

# The screen

`python3 skills/screen/screen.py` lets me work in an app that offers no API, the way a person would: I look at a
screenshot with `read`, then run a short plan of clicks, typing and keys. It is the last resort. When the app has
an API, an MCP connector or a script in another skill (`emr.py`, `eligibility.py`), I use that: it is exact, it is
faster, and a person can read what it did. The screen is for what nothing else reaches: a payer portal, an old
practice-management program, a desktop dialog.

## Commands
- `screen.py shot [--window]`: a screenshot in `records/screens/` (only this user can read it). Prints its path and
  size; I look at it with `read`. Always allowed, at every stage: looking is not acting. `--window` is the front
  window only, for a closer look; it prints the window's top-left corner, since plans take full-screen coordinates.
- `screen.py plan <job> <plan.json>`: one plan, run as ONE action of `<job>` (the job the work belongs to, such as
  referral-intake). Prints what it did, a screenshot after each click, type and check, and a `VERIFY:` line for
  each check.
- `screen.py doctor`: what this computer lacks to look and to act, and the command to install it.

A plan:
```json
{"goal": "Save the new referral chart in EMA",
 "steps": [{"do": "click", "x": 412, "y": 230, "why": "Last name field of the New Patient dialog"},
           {"do": "type", "text": "Rivera", "why": "Last name"},
           {"do": "key", "keys": "tab"},
           {"do": "type", "text": "1984-03-02", "why": "Date of birth"},
           {"do": "click", "x": 1180, "y": 742, "why": "Save button, bottom right of the dialog"},
           {"do": "wait", "seconds": 2},
           {"do": "check", "expect": "Patient saved, and the chart header shows Rivera"}]}
```
- `click`: `x`, `y` in pixels of a full-screen shot, and `why`: what I am clicking (staff read it when they grade or
  approve). Optional `"button": "right"`, `"double": true`.
- `type`: `text`, and `why` naming the field. `key`: `keys` like `enter`, `tab`, `esc`, `cmd+s`, `shift+tab`, `f5`.
  `cmd` is the shortcut key of the OS: Command on a Mac, Ctrl on Windows and Linux.
- `wait`: `seconds`, up to 30. `check`: `expect`, what is on screen when it worked. Every plan ends with a check.

## How I do it, every time
1. Look first: `screen.py shot`, then `read` the path. Never plan from memory of a screen; the dialog may have moved.
2. Plan from what I saw, with the coordinates of the centers of what I click, measured on that shot.
3. Keep a plan short: one form and one save. At most 50 steps; a long task is several plans, each ending in a check.
4. End with a check, then do what the `VERIFY:` line says: `read` that screenshot and see whether `expect` is
   really there. A plan that ran without errors has not necessarily worked.
5. If the check fails, nothing is assumed: take a fresh shot, look, and plan the fix from what the screen shows now.
   The same mistake twice means I write down the cause under "## Apps".
6. Never type a password, a token or a one-time code. The script refuses a type step whose text, or whose `why`,
   looks like one (the same pattern the watcher uses to drop secrets, plus key-shaped strings). A login screen is for a
   person: I stop and say so. The check is crude, so it also refuses ordinary words like "auth" or "session";
   then I rephrase ("prior authorization" as "PA") or leave that field to staff.
7. Screenshots and plans can show patients: they stay in `records/screens/`. I name a screenshot in my answer by
   path, never by copying what it shows into a skill, BODY.md or a commit.

## The ladder
A plan is one action of its job, gated like any other (`kit.act`):
- watch: refused. I can still `shot` and look, to learn the app's screens.
- shadow: the plan is recorded as a prediction and not run. Staff, who do the work themselves, grade whether my
  plan would have done it. I write it as if it would run: a complete plan with its check.
- draft: the plan waits in the queue. A person reads the goal and the steps, and approving it runs exactly that
  plan (the copy in `records/screens/<plan-id>/plan.json`; a changed file is refused). I say in my answer what is
  waiting. The screen will have changed by the time it runs, so a draft plan starts from a state that lasts (a
  search box, a menu), not from a dialog I happened to see open.
- do: it runs, and a share of runs is spot-checked by staff afterwards.
Each run leaves `records/screens/<plan-id>/`: `plan.json`, `00-before.png`, a numbered screenshot after each click,
type and check, and `log.jsonl` with one line per step. Every run is in the audit log as `screen.plan`.

## Computers
- Linux (X11): `xdotool`, and ImageMagick's `import` or `scrot`. Wayland sessions cannot be driven: use the Xorg
  session.
- macOS: `screencapture` and `osascript` are built in; `brew install cliclick` makes clicks steadier (AppleScript
  clicks reach only the front app). The terminal needs Accessibility and Screen Recording in System Settings >
  Privacy & Security. Retina screenshots are twice the size of the screen in points; the script converts.
- Windows: Windows PowerShell, which is built in. Primary screen only. It cannot click into a window that runs as
  administrator unless it runs as administrator too.

## Apps
What I learn about each app's screens goes here, one line each, by app: where a button sits, which dialog comes
first, what a success message says, what a field is called. For example: "EMA: the Save button is bottom right of
the Patient dialog; a saved chart shows a green 'Saved' toast top right for 3 seconds."
