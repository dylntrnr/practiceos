# The desktop watcher

The [browser extension](../extension/README.md) learns from the practice's web apps. The desktop watcher does the
same for programs installed on the computer: an older EMR, Word, Outlook, the practice-management program. While
staff work in an app that is on the list, it writes down what they do as short steps (which window, which button,
which field got which value) and sends them to the practice's own practiceOS server. practiceOS learns the jobs
from these steps.

It reads what the computer already tells screen readers (the "accessibility" information every app publishes).
It does not record video or keystrokes. Screenshots are off unless the practice turns them on.

The steps contain patient information. They go only to the server address it is started with, and nowhere else.

## What is recorded

Only in apps on the list, and only while it is not paused:

| Step     | When                                                       | What is kept                                          |
|----------|------------------------------------------------------------|-------------------------------------------------------|
| `nav`    | an app or one of its windows comes to the front            | the app's name and the window's title                 |
| `click`  | a button or menu item is pressed                           | the button's or menu item's name, e.g. "Save"         |
| `input`  | you change a field and then move to another field          | the field's label and what is in it (up to 200 characters) |
| `submit` | you press OK, Save, Submit (or similar) in a dialog or a window where you filled fields | each field's label and value from that window |

Each step also has the time, the app (written like `app:Microsoft Word`) and where in the app it happened (like
`/Patient Chart/Insurance`: the window, then the tab or section).

A field is recorded once, when you leave it, with what it ended up holding, not letter by letter.

## What is never recorded

- Apps that are not on the list. Nothing at all is recorded until an app is added.
- Anything while it is paused.
- Password fields. The watcher does not even read them: no label, no value, nothing.
- The value of any field whose label or name contains: pass, pwd, ssn, social, card, cvv, cvc, otp, token or
  secret. Only the label is kept, and the value is sent as `[not recorded]`. This is the same rule as the
  browser extension.
- Keystrokes, mouse movement, and where on the screen you clicked.
- The rest of the screen: only the field you changed or the button you pressed. (Unless screenshots are turned
  on, see below.)

## Starting it

On the computer staff use (IT usually sets this up to start at login):

```
python3 -m practiceos.watch_desktop --server https://pos.practice.lan --token TOKEN --device frontdesk
```

- `--server`: the practiceOS server (default `http://127.0.0.1:8740`, the same computer).
- `--token`: any staff token, e.g. one made with `pos staff add`. Nothing is sent without one. You can set
  `POS_WATCH_TOKEN` instead, so the token isn't visible in the list of running programs.
- `--device`: who uses this computer. It is sent with every batch.
- `--dry-run`: print the steps on the screen instead of sending them. Good for checking what would be recorded.
- `--check`: say whether the watcher can run on this computer, and what it still needs.

Steps are sent in batches of up to 200 about every 10 seconds. If the server can't be reached they are kept and
sent later (at most 5,000; the oldest go first). When the watcher stops with steps still unsent, it keeps them in
`records/watch_desktop.queue.jsonl` and sends them the next time it starts.

## Choosing the apps (the list)

The list is in `records/watch_desktop.json` in the practiceOS folder on that computer (usually
`~/.practiceos/records/watch_desktop.json`). It starts empty. To add or remove an app:

```
python3 -m practiceos.watch_desktop --allow "ModMed EMA"
python3 -m practiceos.watch_desktop --allow "Microsoft Word"
python3 -m practiceos.watch_desktop --disallow "Microsoft Word"
python3 -m practiceos.watch_desktop --apps          shows the list, screenshots and pause
```

or edit the file:

```json
{
  "apps": ["ModMed EMA", "Microsoft Word"],
  "screenshots": false,
  "screenshot_window_only": false
}
```

The watcher notices changes to the file by itself; no restart is needed. Names are not case-sensitive. Use the
name the app shows:

- **Mac:** the name in the menu bar next to the Apple menu (e.g. `Microsoft Word`). The app's ID also works
  (e.g. `com.microsoft.Word`).
- **Windows:** the name in Task Manager's **Processes** tab (e.g. `Microsoft Word`), or the program file from
  the **Details** tab (e.g. `WINWORD.EXE`), which always works.
- **Linux:** the window's class: run `xprop WM_CLASS` and click the window; either of the two names works.

Only add the apps used for practice work. Leave out email unless the practice has decided to learn from it, and
then tell staff.

## Pausing

```
python3 -m practiceos.watch_desktop --pause 60      pause for an hour
python3 -m practiceos.watch_desktop --pause 0       pause until resumed
python3 -m practiceos.watch_desktop --resume
```

A pause is a file, `records/watch_desktop.pause`, next to the list. While it exists, nothing is recorded. If it is
empty, the pause lasts until the file is deleted; if it holds a time, the pause ends then. A desktop shortcut that
creates or deletes this file works just as well as the commands. A field you were in when the pause started is
not recorded.

Unlike the browser extension, the desktop watcher shows no badge on screen. Tell staff it is running (see the
[notice to staff](compliance/watcher-notice.md)) and how to pause it.

## Screenshots (off by default)

With `"screenshots": true` in the file, the watcher also takes a screenshot each time a button is pressed or a
form is submitted, and at no other time. Screenshots:

- are saved on this computer only, in `records/observed/shots/`, readable only by this user;
- are never sent to the server; only the file's location is sent with the step (as `screenshot`);
- show the whole screen, or only the window in front with `"screenshot_window_only": true`. Use this when other
  windows (email, personal browsing) may be open;
- will contain patient information. Treat that folder like any other patient record and include it in the
  practice's retention and deletion plan.

They are taken with the computer's own tool: `screencapture` on Mac, PowerShell on Windows, ImageMagick `import`
or `gnome-screenshot` on Linux.

## Permissions, per computer

### Mac

1. Install the helper: `pip3 install pyobjc-framework-ApplicationServices pyobjc-framework-Cocoa pyobjc-framework-Quartz`.
2. Start the watcher once. macOS asks to allow **Accessibility**. If it doesn't, or you said no: open
   **System Settings → Privacy & Security → Accessibility**, click **+**, add the program that runs the watcher
   (Terminal, iTerm, or the `python3` it runs with), and turn it on. Then start the watcher again.
   `--check` says whether the permission is there.
3. To see button clicks, some macOS versions also want the same program under **Input Monitoring**. Without it,
   windows and fields are still recorded; clicks are not.
4. For screenshots, also turn it on under **Screen Recording**. Without it, screenshots show only the desktop
   background.

On a Mac, a button pressed with the keyboard (Return or Space) is not seen as a click; one clicked with the
mouse, and menu items however chosen, are.

### Windows

1. Install the helper: `pip install comtypes` (or `pip install uiautomation`, which includes it).
2. No permission prompt. The watcher must run as the same user as the apps, and not as administrator unless the
   apps are too (Windows hides administrator apps from normal programs).

### Linux

1. Best: install AT-SPI for Python (`sudo apt install python3-pyatspi` on Debian and Ubuntu) and make sure
   accessibility is on: `gsettings set org.gnome.desktop.interface toolkit-accessibility true`. Qt apps may also
   need `QT_ACCESSIBILITY=1`; Java apps need the Java ATK bridge.
2. Without that, the watcher falls back to `xdotool` or `xprop` (`sudo apt install xdotool`). It then records
   only which window is in front (`nav` steps), not clicks or fields. This works on X11 only, not native Wayland
   apps.

## For IT

- The watcher is a single Python file using only the standard library; the OS helpers above are optional and it
  tells you plainly which one is missing.
- `--records DIR` uses another folder for the list, the pause file, unsent steps and screenshots.
- `--backend mac|windows|atspi|xprop` forces one way of watching; the default picks by operating system.
- It writes nothing to the screen except short status lines, and never prints field values (except with
  `--dry-run`, where printing them is the point).
