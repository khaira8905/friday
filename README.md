# Friday

A personal desktop agent for Windows. You talk to it (by voice, keyboard or from your phone) and it does the
clicking and typing for you: opens apps, browses, reads and drafts email, sends messages, finds research papers,
tracks university deadlines. It asks before anything risky, and it can never change its own rules.

> **Status:** built and used on my own laptop since October 2026. Windows 10/11 only.
> Setup and every command are in [docs/USAGE.md](docs/USAGE.md).

![Friday demo (animated walkthrough): Friday asks before it sends a WhatsApp message, checks Amizone attendance, sets a reminder from the phone, and answers a spoken question](assets/demo.gif)

Full demo video (64 s: an animated walkthrough of WhatsApp, voice notes, email, Amizone, phone control and voice,
then 12 s of real screen recording): [assets/friday-demo.mp4](assets/friday-demo.mp4)

---

## What it can do

| Area | Examples |
|---|---|
| **Desktop** | "open VS Code", "close Spotify", drag a box on the screen and ask about it, dictate into any text box |
| **Web** | searches, opens and reads pages in its own browser profile, fills forms (never passwords or payments) |
| **Email** | "summarise my inbox", "find mail from my professor this week", "draft a reply…" (Gmail API, OAuth) |
| **Messages** | WhatsApp, Telegram and email to saved contacts, including voice notes it synthesises from text |
| **Research** | finds papers on arXiv and Semantic Scholar, downloads and summarises them, cites real links only |
| **University** | a Chrome extension hands Amizone pages (attendance, marks, timetable, assignments) to Friday, which alerts on deadlines, attendance below 75 % and new marks |
| **Phone remote** | a private Telegram bot: status, open/close apps, files, screenshots, all PIN-protected |
| **Routines & schedules** | record a browser routine once and replay it; "every Monday at 8 am, find new GNN papers" |

It understands **English, Hindi and Hinglish**.

## How it works

```
 voice (Whisper) ─┐
 keyboard / orb ──┼─▶  core  ──▶  brain  ──▶  tool call  ──▶  gate  ──▶  tool
 Telegram ────────┘               │                          │
                                  │                          ├─ policy tier (auto / confirm / never)
              Claude · Gemini · local model (Ollama)         ├─ approval card (exact payload, Approve / Edit / Reject)
                                                             └─ append-only audit log
```

- **Four brain modes**, switched only by the user: Claude (via the official CLI), Gemini (free tier),
  a local model through Ollama, and Offline. The local mode refuses to load a model unless enough RAM is free.
- **Every tool call goes through one gate.** Each tool has a tier in `config/policy.yaml`. Code can raise a tier for
  a call but never lower it, and unknown tools are denied.
- **Plans:** a multi-step command shows one approval card listing exactly which risky steps it covers.
- **Voice:** faster-whisper for speech-to-text, Kokoro (ONNX) for speech, an optional wake word.
- **UI:** an animated orb that shows what Friday is doing, plus a panel with Chat, Inbox, Approvals, Memory and
  Settings, built on its own design system ([DESIGN.md](DESIGN.md)).

## Safety model

Building an agent that controls a real computer is mostly a security problem. The rules Friday cannot break:

- **It can't modify itself.** Its own folder, config and logs are deny zones for every tool. Paths are resolved
  with `realpath`, so symlinks and junctions can't get around this.
- **Permissions are changed only by the user.** A separate one-shot helper, started from the panel with the
  user's PIN, writes `policy.yaml`. Friday has no tool that can reach it.
- **Some things are never automated:** passwords, OTPs, CAPTCHAs, payments, permanent deletes. Those screens
  are handed back to the user.
- **Untrusted content stays untrusted.** Text from web pages, emails and files is wrapped and marked as data. An
  action triggered by that content always asks, even if the user set the action to automatic.
- **Secrets never enter prompts or logs.** They live in Windows Credential Manager. Tools receive only a secret's
  *name*.
- **The local server binds to 127.0.0.1 only**, checks Host and Origin before any token, and sends no CORS
  headers. A test loads a hostile web page against it.
- **Memory is scanned on every write.** Anything that looks like an injected instruction or a credential is
  quarantined until the user releases it.
- **A kill switch** (Ctrl+Shift+F12, "stop", or `/stop` on Telegram) cancels everything at once.

## Engineering

- **~26,000 lines of Python**, **700+ tests** across 76 test files, including permission-layer, hostile-page and
  live streaming tests.
- Idle memory kept under 300 MB (`python -m friday.ramcheck`).
- Built in phases since October 2026; every change is a commit, so any change can be reverted.

**Stack:** Python 3.12 · Playwright · pywebview · pywinauto · faster-whisper · Kokoro TTS (ONNX Runtime) ·
OpenVINO · Ollama · Gmail API · Telegram Bot API · keyring · pytest

## Repository layout

```
friday/        source: core, gate, policy, brains, tools, UI, voice, Gmail, Telegram
config/        the user's policy and settings
extension/     the Amizone browser extension and its native-messaging host
routines/      recorded browser routines
tests/         pytest suite
docs/          setup and usage guide
```

## Run it

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m pytest -q        # run the tests
.venv\Scripts\pythonw -m friday           # start Friday
```

Full setup (Gmail, Telegram, the Amizone extension, start at logon) is in [docs/USAGE.md](docs/USAGE.md).

---

© 2026 Gurjashan Singh Khaira. All rights reserved. The code is published for viewing; please ask before reusing it.
