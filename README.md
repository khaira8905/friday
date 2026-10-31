# Friday

Friday is your personal Windows desktop agent. It runs in the background, does the clicking and typing for
you, and asks before anything risky. You are the root: only you change its permissions
(`config/policy.yaml`) and settings (`config/friday.yaml`). Claude Code in this folder is its guardian.

All commands below are typed in **PowerShell**, starting in the Friday folder:

```powershell
cd C:\Users\GURJASHAN\Friday
```

## Run

| What | Command |
|---|---|
| Start Friday (no window; orb + tray icon appear) | `.venv\Scripts\pythonw -m friday` |
| Quit a running Friday cleanly (same as tray → Quit) | `.venv\Scripts\python -m friday.quit` |
| Chat in the terminal instead (for testing) | `.venv\Scripts\python -m friday.chat` |
| Check its memory use | `.venv\Scripts\python -m friday.ramcheck` |
| Run the tests | `.venv\Scripts\python -m pytest -q` |

Friday runs once per login; starting it again does nothing if it is already running.

**Talking to Friday:** click the orb (bottom right) to open the chat panel, press **Ctrl+Alt+F** to talk,
press **Ctrl+Alt+S** and drag a box to ask about part of the screen, or text it from Telegram (see below).
English, Hindi and Hinglish all work.

## Pause, stop, quit

- **Pause / Resume:** tray icon → Pause, or say/type "pause" / "resume". Paused Friday does nothing on its own.
- **Kill switch:** **Ctrl+Shift+F12**, tray → Kill, "stop", "ruko", or `/stop` on Telegram. It cancels the
  current task, rejects pending approvals, closes Friday's Chrome and stops any brain call.
- **Quit:** tray icon → Quit Friday.
- **Approvals:** every risky action shows the exact payload with Approve / Edit / Reject (in the panel, or as
  buttons on Telegram for phone and scheduled tasks). Nothing risky happens without you.

## Start at logon (optional)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_startup.ps1     # turn on
powershell -ExecutionPolicy Bypass -File scripts\uninstall_startup.ps1   # turn off
```

It registers a normal-rights Task Scheduler task that starts Friday 30 s after you log on. It never wakes the
laptop or changes sleep settings.

## Brains

- **Claude** (default) uses your Claude Pro login through the official `claude` CLI. Friday never reads your
  login token. Usage per day is in the panel.
- **Gemini** (free tier). Put a key in the vault once:
  `.venv\Scripts\python -m friday.vault set gemini_key` (key from https://aistudio.google.com/apikey).
  Then say "switch to Gemini" (or tray → Brain). While Gemini is active, Friday sends it no files, memories
  or personal folders, asks before sending any screenshot, and shows it app names ("Chrome") instead of
  window titles. "switch to Claude" switches back. Only you can switch; Friday may suggest it, never do it.

## New websites

When Friday wants to open a page on a site it hasn't been to before (and the link didn't come from a search
result), it asks you once. Approved sites go into `trusted_domains.yaml` in this folder; delete a line to make
Friday ask again. Sites you open yourself ("open example.com") count as approved.

## Secrets vault

Secrets live only in Windows Credential Manager (service "Friday"):

```powershell
.venv\Scripts\python -m friday.vault list
.venv\Scripts\python -m friday.vault set NAME      # asks for the value, hidden
.venv\Scripts\python -m friday.vault delete NAME
```

## Phone remote (Telegram)

1. Run the wizard and follow it (it walks you through @BotFather, finds your user ID from your first
   message and sets a 4-digit PIN):
   `.venv\Scripts\python -m friday.telegram.setup`
2. Restart Friday. Send `/help` to your bot.

Commands: `/status` `/usage` `/stop` `/pause` `/resume` `/brain claude|gemini` · `/apps` `/open <app>`
`/close <app>` (asks first) `/files <folder>` `/lock` · `/screen <PIN>` · `/get <PIN> <full path>` (asks first).
Anything else is a normal request. Only your Telegram account is obeyed; others are ignored and logged.
Five wrong PINs lock the remote until you unlock it on the laptop: tray → **Unlock phone remote**, or
`.venv\Scripts\python -m friday.telegram unlock`. Check with `.venv\Scripts\python -m friday.telegram status`.
Friday uses long polling (no open ports). If the laptop sleeps, nothing runs.

### Full live control: Chrome Remote Desktop (free)

Friday's remote is for quick tasks. For seeing and driving the whole desktop from your phone:

1. On the laptop, open Chrome (your normal profile, not Friday's) and go to https://remotedesktop.google.com/access .
2. Sign in with your Google account, click **Set up remote access**, download and install the host
   (this one needs admin approval; it's Google's installer).
3. Give the computer a name and choose a **PIN of at least 6 digits** (different from Friday's PIN).
4. On your phone, install **Chrome Remote Desktop** (Play Store / App Store), sign in with the same account,
   tap the laptop, enter the PIN.
5. To turn it off: remotedesktop.google.com/access → trash icon next to the laptop, or uninstall
   "Chrome Remote Desktop Host" from Windows Settings → Apps.

The laptop must be awake. Windows sleep settings stay as you set them; Friday never changes them.

## WhatsApp, routines, schedules, research

- **WhatsApp:** the first `send_whatsapp` shows WhatsApp Web in Friday's Chrome; scan the QR code once.
  Every message needs your approval; at most 20 a day.
- **Routines:** "record routine NAME at https://…", do the task, "stop recording". "run routine NAME".
  Files in `routines/` (Amizone routines stop before the final submit).
- **Schedules:** "every Monday at 8 am, find new GNN papers" → Friday proposes it, you approve. Stored in
  `schedules.yaml` (you can edit it). Approvals inside scheduled tasks wait for you.
- **Research:** "find papers on X", "download the first one", "summarise it". Papers go to
  `Downloads\Friday\papers`; every citation is a real link from arXiv or Semantic Scholar.

## Logs and escalations

- `logs/actions.jsonl` — every tool call (append-only; secrets masked). `logs/daily/` — one summary per day.
- `logs/daemon.log` — startup messages and crashes.
- `escalations/` — a note whenever Friday fails a task twice or a request falls outside policy. Bring these to
  Claude Code in this folder ("review my escalations").

## Update Friday

Friday changes only when you ask Claude Code (the guardian) in this folder. Afterwards:

```powershell
.venv\Scripts\python -m pip install -r requirements.txt   # if dependencies changed
.venv\Scripts\python -m pytest -q                          # should all pass
```

Then quit Friday (tray → Quit, or `.venv\Scripts\python -m friday.quit`) and start it again. Every change is a git commit, so `git log` shows what
changed and `git revert <commit>` undoes one.

## If something breaks

1. **Kill switch** (Ctrl+Shift+F12). If that doesn't respond: tray → Quit.
2. **Not responding at all:** `Get-Process pythonw | Stop-Process` (this stops every pythonw, including
   Friday's helpers), then start Friday again.
3. **Won't start:** read the end of `logs\daemon.log`. Run `.venv\Scripts\python -m friday.chat` to see errors
   in the terminal.
4. **Tests fail after a change:** `git status` / `git diff`; `git stash` or `git checkout -- <file>` to go back.
5. **Broken settings:** `git checkout -- config\policy.yaml config\friday.yaml` restores the committed versions.
6. **Stuck state** (wrong brain, odd counters): quit Friday, rename `data\state.json` to `state.old.json`, start
   again. Memories (`data\memory.db`) and the vault are separate and stay.
7. **Broken venv:** delete `.venv`, then
   `py -3.12 -m venv .venv` and `.venv\Scripts\python -m pip install -r requirements.txt`.
8. Still stuck: open Claude Code in this folder and describe what happened; it will read the logs.

## Uninstall

1. Quit Friday (tray → Quit) and run `scripts\uninstall_startup.ps1` if you turned on logon start.
2. Delete secrets: `.venv\Scripts\python -m friday.vault list`, then `… vault delete NAME` for each
   (or Windows Credential Manager → Windows Credentials → entries for "Friday").
3. Delete the Telegram bot if you made one: @BotFather → `/deletebot`.
4. Delete `%LOCALAPPDATA%\Friday` (Friday's Chrome profile, Whisper model, runtime files).
5. Delete this folder. Your own files in `Downloads\Friday` and `Documents\Friday` stay unless you delete them.

## What Friday may never do

Edit its own code, config or logs · permanently delete files · pay or open checkout pages · type passwords,
OTPs or card numbers (it hands those screens to you) · change Windows settings beyond volume and brightness ·
upload files anywhere (the only exception: `/get` and `/screen` to your own Telegram, PIN-gated) · touch
`C:\Windows`, Program Files, AppData, browser profiles, `.ssh` or anything named like passwords/keys/secrets.
See `config/policy.yaml` for the full rules.
