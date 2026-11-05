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
| Start Friday in a terminal, panel in your browser (click the orb to open it; Ctrl+C or close the window to quit) | double-click `start.bat` |
| Quit a running Friday cleanly (same as tray → Quit) | `.venv\Scripts\python -m friday.quit` |
| Chat in the terminal instead (for testing) | `.venv\Scripts\python -m friday.chat` |
| Check its memory use | `.venv\Scripts\python -m friday.ramcheck` |
| Run the tests | `.venv\Scripts\python -m pytest -q` |

Friday runs once per login; starting it again does nothing if it is already running.

**Talking to Friday:** click the orb (bottom right) to open the panel, double-click it (or **Ctrl+Alt+F**) to
talk, press **Ctrl+Alt+S** and drag a box to ask about part of the screen, drop a file on the orb to ask about
it, or text it from Telegram (see below). English, Hindi and Hinglish all work.

## The orb and the panel

- **Orb:** its look shows what Friday is doing (breathing = idle, waveform = listening, swirl = thinking, pulses =
  speaking, amber with a number = waiting for your approval, orbiting dot = working in the browser, red flash =
  error, grey = paused). The small letter is the mode (G Gemini, L Local, O Offline). Drag it anywhere; it snaps
  to the screen edge and remembers where you left it. Right-click for quick actions. It stops animating when
  hidden, on battery saver, or when Windows animations are off. Tray → Hide/Show orb.
- **Panel:** tabs for Chat, Approvals, Mode, Mail, Messages, Files, Memory, Routines, Logs, Settings,
  Permissions and Ask guardian. **Ctrl+K** opens the command palette, **Alt+1…0** jumps to a tab, **Esc** closes.
  The ▭ button switches to a compact mini mode.
- **Permissions tab:** shows policy.yaml in plain words. To change it, edit the text and enter your 4-digit PIN; a
  separate helper writes the file (Friday itself can't), keeps `policy.yaml.bak`, and refuses changes that would
  let Friday touch its own folder. Set or change the PIN with `.venv\Scripts\python -m friday.telegram.pin set`.
- **Ask guardian:** type what you want changed in Friday's code; it opens Windows Terminal with Claude Code in
  this folder and your request filled in.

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

## Modes (only you switch: panel Mode tab, orb right-click, tray → Mode, "switch to local", Telegram `/mode`)

- **Online: Claude** (default) uses your Claude Pro login through the official `claude` CLI. Friday never reads
  your login token. Usage per day is in the panel.
- **Online: Gemini** (free tier). Put a key in the vault once:
  `.venv\Scripts\python -m friday.vault set gemini_key` (key from https://aistudio.google.com/apikey).
  While Gemini is active, Friday sends it no files, memories, email or contacts, asks before sending any
  screenshot, and shows it app names ("Chrome") instead of window titles.
- **Local** runs a model on this laptop with Ollama (already installed here). Default model `lfm3:1.7b`
  (download it once: `ollama pull lfm3:1.7b`). Nothing leaves the laptop through the brain; web tools still work.
  RAM budget (default 4 GB) is a slider in the Mode tab: Friday refuses to load the model unless free RAM is at
  least budget + 1.5 GB, caps the context to fit, and the model unloads after 3 idle minutes. Another model:
  set `local.model` in `config/friday.yaml` (e.g. `qwen3.5:2b` with a 6 GB budget).
- **Offline** uses the local model and blocks everything that needs the internet (browser, research, Gmail,
  WhatsApp, Telegram). Quick commands always work.
- Friday may suggest switching (e.g. to Claude when the local model fails twice), never does it on its own.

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

## Gmail

1. Run the wizard: `.venv\Scripts\python -m friday.gmail.setup`. It shows the Google Cloud steps (your own free
   project + "Desktop app" OAuth client), stores the client and, after you sign in, the refresh token in Windows
   Credential Manager. Tip from the wizard: set the consent screen to "In production" so sign-in doesn't expire
   every 7 days.
2. Restart Friday and ask "summarise my inbox", "find mail from my professor this week", "draft a reply…".

Friday asks only for read/label/archive/Trash and compose/send access, never the permission that could delete mail
permanently. Sending and Trash always ask you (showing To, Cc, subject and the whole text); actions on more than
10 emails ask once with the count and a sample. Email never goes to Gemini. Remove access any time at
https://myaccount.google.com/permissions.

## Messages and contacts

"Tell Ansh I'm late on WhatsApp", "email my professor that I'll submit tomorrow", "message Riya on Telegram".
Friday uses the channel you name (or asks), finds the person in your contacts (panel → Messages; Friday asks
before adding anyone) and shows the exact text for approval. Telegram only lets the bot write to people who have
sent it a message once.

## Brave

Friday can use Brave as well as Chrome, each with its own separate profile (never your normal browser profiles).
Say "…in Brave" for one task, or set the default browser in Settings. If Brave isn't installed Friday says so.

## Amizone: the "Friday for Amizone" extension (Chrome or Brave)

This is the main way your Amizone data gets to Friday. You log in to Amizone yourself in your normal browser. The
extension reads the pages you have open and hands them to Friday on this laptop. It can only see s.amizone.net, makes
no network calls of its own and never reads cookies, passwords or form fields.

1. Open `chrome://extensions` (in Brave: `brave://extensions`) and turn on **Developer mode** (top right).
2. Click **Load unpacked** and choose the folder `C:\Users\GURJASHAN\Friday\extension\amizone`.
3. Click the puzzle-piece icon in the toolbar and **pin** "Friday for Amizone".
4. In a terminal in the Friday folder, run:
   ```
   .venv\Scripts\python -m friday.amizone.extension_setup
   ```
   This registers Friday's small helper for Chrome and Brave, for your Windows user only (no admin needed). Only
   this extension may use it. Its ID is `ijljgnokpoaognkhlldapkafooflikji`, fixed by the manifest's key. If
   chrome://extensions shows a different ID, run the command again with `--id <that ID>`.
5. Log in at https://s.amizone.net, click the Friday icon, then click **Send all**. It opens Attendance, My Courses,
   Results, Time table and Assignments in that tab, one every few seconds, and sends each one.
   **Send this page to Friday** sends just the page you're on. A small "new" badge means Friday found changes.

Friday stores the data in the same place and keeps the same history as before, and sends the usual alerts: deadlines,
attendance below 80 % or 75 %, and new marks. The panel's Amizone tab has a **Data from** switch.
**Extension only** turns off the background scraper, so no Amizone password has to be saved. To remove one that is
saved: `.venv\Scripts\python -m friday.amizone.setup --forget`. To remove the helper:
`.venv\Scripts\python -m friday.amizone.extension_setup --remove`.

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
5. Delete this folder. Your own files in `Downloads\Friday` and `%USERPROFILE%\FridayData` stay unless you delete them.

## What Friday may never do

Edit its own code, config or logs · permanently delete files · pay or open checkout pages · type passwords,
OTPs or card numbers (it hands those screens to you) · change Windows settings beyond volume and brightness ·
upload files anywhere (the only exception: `/get` and `/screen` to your own Telegram, PIN-gated) · touch
`C:\Windows`, Program Files, AppData, browser profiles, `.ssh` or anything named like passwords/keys/secrets.
See `config/policy.yaml` for the full rules.
