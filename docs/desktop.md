# practiceOS on your own computer

practiceOS can run on your own Mac, Windows PC or Linux computer, the one you work on every day. You install it
once. After that it starts by itself when you log in and runs quietly in the background. It watches how you
work, and over time it takes jobs off your hands.

**Your data stays on your computer.** Your records, settings and everything practiceOS learns are stored in a
folder on this computer. The only thing that goes out is each request to the AI model, and practiceOS sends no
patient or client information to it until you have signed a Business Associate Agreement (BAA) with the
model provider.

## Before you start: turn on disk encryption

practiceOS keeps patient or client records on this computer, so its disk must be encrypted. If the computer is
lost or stolen, encryption keeps those records unreadable. It is free and built in. Check it now:

**Mac (FileVault)**
1. Open the Apple menu, then **System Settings**, then **Privacy & Security**.
2. Scroll down to **FileVault**. It should say **FileVault is turned on**.
3. If it is off, click **Turn On** and follow the steps. Keep the recovery key somewhere safe, away from the Mac.

**Windows (BitLocker or Device encryption)**
1. Open **Start**, then **Settings**, then **Privacy & security**, then **Device encryption**. It should be **On**.
2. If there is no **Device encryption** page, search the Start menu for **Manage BitLocker**. Drive **C:** should
   say **BitLocker on**. If it is off, click **Turn on BitLocker**. This may need your IT person.
3. Windows Home on some computers has neither. Then ask your IT person, or upgrade to Windows Pro, before you
   put real records on this computer.

**Linux**
Encryption is chosen when Linux is installed ("Encrypt the new installation" or LUKS). If you are not sure,
ask whoever set up the computer. You can also open the **Disks** app: an encrypted disk shows a
**LUKS** partition.

## Install

The installer asks two things: the practice's name, and your name. It needs no admin password. If Python 3.10
or newer is missing, it tells you exactly what to install, and you run it again afterwards.

### Mac

1. Open **Terminal** (press Command and Space, type `Terminal`, press Return).
2. Paste this line and press Return:

   ```
   curl -fsSL https://raw.githubusercontent.com/dylntrnr/practiceos/main/desktop/install-mac.sh | bash
   ```
3. Answer the two questions. practiceOS opens in your web browser when it is done.

macOS may show a notice that a **background item was added**. That is practiceOS. Leave it allowed.

### Windows

1. Click **Start**, type `PowerShell`, and press Enter.
2. Paste this line and press Enter:

   ```
   powershell -ExecutionPolicy Bypass -NoProfile -Command "irm https://raw.githubusercontent.com/dylntrnr/practiceos/main/desktop/install-windows.ps1 | iex"
   ```
3. Answer the two questions. practiceOS opens in your web browser when it is done.

### Linux

1. Open a terminal.
2. Paste this line and press Enter:

   ```
   curl -fsSL https://raw.githubusercontent.com/dylntrnr/practiceos/main/desktop/install-linux.sh | bash
   ```
3. Answer the two questions. practiceOS opens in your web browser when it is done.

Running the installer again later updates practiceOS. It keeps your data and your login.

## Opening practiceOS

- **Mac:** open **practiceOS** from the **Applications** folder in your home folder (in Finder, choose
  **Go**, then **Home**, then **Applications**). You can drag it to the Dock.
- **Windows:** click **Start** and choose **practiceOS**.
- **Linux:** choose **practiceOS** from your applications menu.

It opens in your web browser, already logged in as you. The address is `http://127.0.0.1:8740`. That address
only works on this computer: nobody else on the network can reach it.

The first time, the **Setup** screen walks you through the rest: the AI model and its BAA, your fee schedule,
the systems you use, and the watcher.

## The watcher: letting practiceOS see how you work

practiceOS learns from the browser extension, **practiceOS Watcher**. To set it up on this computer:

1. Install the extension in Chrome (see [extension/README.md](../extension/README.md)).
2. Open its **Settings**. Leave the server address as `http://127.0.0.1:8740`.
3. Paste the token shown on practiceOS's **Setup** screen, under the watcher step.
4. On each site you want it to learn from (your records system, insurance portals, the fax site), click
   **Watch this site**.

It shows a red **REC** badge while it learns, and you can pause it at any time.

## What runs in the background

Two small programs start when you log in and stop when you log out or shut down:

| Program | What it does |
|---|---|
| **practiceOS server** | The app you open in your browser. It listens only on this computer. |
| **practiceOS scheduler** | Background work, once a minute: new faxes, tomorrow's insurance checks and estimates, follow-ups. It does nothing (and costs nothing) when there is nothing to do. |

How they are started:

- **Mac:** two items in your account's login items (in **System Settings**, **General**, **Login Items &
  Extensions**, they show under **Allow in the Background**).
- **Windows:** two tasks in **Task Scheduler** named **practiceOS Server** and **practiceOS Scheduler** (or, on
  computers where Task Scheduler is locked down, two entries in **Task Manager**, **Startup apps**).
- **Linux:** two user services (`practiceos-server` and `practiceos-scheduler`), or two entries in your
  desktop's **Startup Applications**.

The computer must be on and you must be logged in for the background work to happen. If the computer sleeps
overnight, the work waits until it wakes.

## Stopping and uninstalling

**To pause it for a while**, switch off the two practiceOS items in the places listed just above. Switch them
on again, or log out and back in, to resume.

**To check that it is running**, or **to uninstall it**, paste one line into Terminal (Mac and Linux) or
PowerShell (Windows).

Mac and Linux:

```
cd ~/practiceos-app && python3 -m practiceos.desktop status
cd ~/practiceos-app && python3 -m practiceos.desktop uninstall
```

Windows:

```
cd ~\practiceos-app; py -3 -m practiceos.desktop status
cd ~\practiceos-app; py -3 -m practiceos.desktop uninstall
```

(Use `python` instead of `py -3` if `py` is not found.)

Uninstalling stops both programs and removes the login items and the practiceOS app or menu entry. It does
**not** delete your data, and it says where your data is. To remove that too, delete the folder yourself
(below), after keeping a copy if you may need the records later. You can also delete the `practiceos-app`
folder, which holds only practiceOS's code.

## Where your data lives

| | Mac and Linux | Windows |
|---|---|---|
| Your data: records, settings, what it learned | `~/.practiceos` (a hidden folder in your home folder) | `C:\Users\<you>\.practiceos` |
| practiceOS's code | `~/practiceos-app` | `C:\Users\<you>\practiceos-app` |

Inside the data folder, `records/` and `inbox/` hold patient or client information. Only your account can
open them. Your login for the app is kept in `records/server/desktop-owner.token`. Treat it like a password.

**Backups.** Make sure your computer's backup (Time Machine on a Mac, or your practice's backup service)
includes the `.practiceos` folder. On Windows, File History does not include it unless you add it. Keep backups
encrypted too: they hold the same records.

## If something is wrong

- **The browser says it cannot connect.** Wait half a minute after logging in, then open practiceOS again.
  Opening it from the Applications folder, Start menu or applications menu starts it if it was stopped.
- **Run `status`** (above). Every line says `ok` or `NO`. The two programs keep logs in the data folder's
  `records/` folder: `desktop-server.log` and `scheduler.log`.
- **Run the installer again.** It repairs the login items and keeps your data and login.

## Known limit on Windows
The agent runs its commands through `bash`. On Windows that needs Git for Windows (Git Bash) or WSL installed and
on the PATH; the server and scheduler start without it, but the agent's jobs fail until it's there.
