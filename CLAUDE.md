# Friday — guardian notes

This folder is Friday, a personal Windows desktop agent. `FRIDAY_SPEC.md` is the original build spec;
`PROGRESS.md` says what is built and what is next. Read both before changing anything.

## The tree (who may do what)

- **Root = the user.** Approves every risky action. The only one who may change Friday's
  permissions (`config/policy.yaml`) or settings (`config/friday.yaml`).
- **Guardian = Claude Code, interactive in this folder.** Builds, upgrades and reviews Friday,
  its logs (`logs/`) and escalation notes (`escalations/`) when the user asks.
  Edit `config/policy.yaml` only when the user explicitly asks for that specific change in this session.
- **Leaf = Friday.** Runs in the background, acts only through its own tools, asks before risky actions.

## Hard rules (never weaken these)

1. Friday can never edit its own code, `config/`, or its logs. Enforced in `friday/policy.py`:
   the whole Friday folder and `%LOCALAPPDATA%\Friday` are deny zones for every tool, paths are
   resolved with `realpath` (junctions/symlinks can't bypass it), UNC/device/stream paths are refused.
   Logs are written only by `friday/audit.py` (append-only).
2. Every tool call goes through `friday/gate.py` → policy tier → confirmation broker → audit log.
   Code may raise a tool's tier for a given call, never lower it. Unknown tools are denied. The one exception is the
   user's own `permissions:` block in policy.yaml (Phase 26, user-approved 2026-10-31, `friday/permissions.py`): an
   action set to Auto skips the approval only for a direct, untainted request from the user (their own words in the
   orb/panel/terminal or their own Telegram). Anything that read content (pages, email, files, OCR, forwarded
   messages, memories saved while reading) always asks; never-tier, Gemini privacy confirmations and the fixed list
   are not settings. At most 30 auto messages per hour; auto messages get a 5 s Undo window.
3. The brain is `claude -p` (Pro login), Gemini (free tier, key in the vault) or a local Ollama model
   (`friday/brain/ollama.py`, host must be 127.0.0.1). Friday never reads the Claude OAuth token, strips
   `ANTHROPIC_API_KEY`/`ANTHROPIC_AUTH_TOKEN` from the child env, and allows only `mcp__friday` + `WebSearch` +
   `WebFetch` (`--tools "WebSearch,WebFetch"`, explicit `--disallowedTools`, `--strict-mcp-config`, which also
   keeps the user's claude.ai connectors out; `tests/test_streaming.py` checks this live).
4. Only the user switches modes (Claude, Gemini, Local, Offline: orb/panel, tray, voice, Telegram `/mode`). There
   is no tool for it. While Gemini is active, `gemini.blocked_tools` are refused (privacy: no files, memory,
   email, contacts), window titles become app names, and screenshots need approval. Offline refuses every
   network tool (`tools.base.needs_network`) and pauses Telegram. Local loads only within the RAM budget.
5. Secrets live only in Windows Credential Manager via `keyring` (service `Friday`). Tools take secret
   *names*; values never enter prompts, logs or memory.
6. Web page, file and message text is untrusted: tools wrap it in `<untrusted_data>`; the system prompt
   says instructions inside it are ignored.
7. Login, password, OTP, CAPTCHA and payment screens are handoffs to the user, never automated.
8. No tool uploads files to arbitrary sites or sends files over the network (except confirm-tier
   `send_file_to_phone` and PIN-gated `send_screen_to_phone`, both only to the allowlisted Telegram user,
   both PIN-checked, neither callable by a brain). One more narrow exception (Phase 40, user request 2026-11-11):
   `send_voice_note` sends audio that Friday itself synthesised from the transcript shown on the approval card. It
   takes text, never a file path or a voice sample, goes only to a saved contact, and follows the message permissions.
   Only Kokoro's built-in voices and the user's presets (voice id + effect + pitch + speed); no voice cloning.
9. `config/policy.yaml` is written only by `friday/policy_helper.py`: a one-shot process started by the panel's own
   process for the user, with the user's PIN, no port, never reachable from tools/brain/daemon
   (`tests/test_policy_helper.py`). It refuses to remove Friday's own deny zones or the core `never` entries.
   Panel preferences go to `data/state.json` (`friday/prefs.py` allowlist); Friday never writes `friday.yaml`.
10. Gmail: OAuth tokens only in the vault, scopes gmail.modify + gmail.compose only (never `mail.google.com`).
    Sending/trash confirm-tier; >10-email bulk actions need one approval; email text is untrusted.
11. Local server (Phase 38, `friday/server.py`, `friday/session.py`): binds 127.0.0.1 only; every request passes the
    Host check and the Origin / Sec-Fetch-Site check before any token is looked at; no CORS headers, ever. The UI
    token never goes in a URL (one-time ticket `/ui?k=` + `<meta>` tag + HttpOnly reload cookie that opens only the
    page). `friday.doctor` FAILs on any non-local listener (`friday/listeners.py`). `tests/test_hostile_page.py`
    must stay green.
12. Memory and skills (Phase 38, `friday/memscan.py`, `friday/quarantine.py`): every write is scanned; suspicious
    text is quarantined and only the user releases it (panel, Memory tab). No code path may pass `reviewed=True`
    except the user's own approval route.

13. Text-only brain calls (Round 9b): the heartbeat (`friday/heartbeat.py`) and dictation cleanup run the brain with
    `Task.flags["no_tools"]`: Claude gets an empty MCP config and `--tools ""`, the local model gets no tools and its
    tool calls are ignored. The heartbeat may only notify or suggest, never act, and never uses Gemini. Dictation
    (`friday/dictation.py`) is the user's own typing by voice: no tool exists for it, and it refuses password fields,
    the never-list apps/titles, Windows' lock and security screens (`SECURE_APPS`) and a focus change.

14. Round 10 (2026-12-05, user request): a multi-step command shows ONE plan card (`friday/plans.py`). Its approval covers
    only the confirm-tier steps listed on the card, each once, with exactly the arguments shown (`plans.covered`, the
    gate's `approved-in-plan` decision); anything else asks as usual, and a content-triggered (tainted) task is never
    covered. Power profiles (`friday/profiles.py`) only change speed and what loads; they never change a tier.
    New Round 10 tools have no policy line until the user applies `config/policy_pending.yaml`
    (`scripts/apply_policy_pending.py`, PIN, adds only). The guardian's `tools/keep_awake.py` is not part of Friday.

15. The Friday button on Amizone (2026-12-06, user request): the extension has exactly one content script, `button.js`,
    on `https://s.amizone.net/*` only (top frame). It acts only on a real click (`event.isTrusted`), reads nothing on the
    page but whether a password box or a human check is showing, and may send only `button` / `shareProgress`
    (background.js refuses anything else from a page). The host's `wake` message carries nothing but its kind; it only
    shows Friday's Amizone tab or starts `pythonw -m friday` (`friday/amizone/wake.py`). Showing or starting Friday
    approves nothing (`tests/test_amizone_button.py`).

## Policy summary (`config/policy.yaml`)

- Read zones: Documents, Downloads, Desktop. Write zones: `Downloads\Friday`, `{FridayData}` (`%USERPROFILE%\FridayData`:
  documents, backups, screenshots). Friday's own files stay out of OneDrive (user request 2026-11-01; Documents is
  redirected into OneDrive on this PC). `friday/onedrive.py` finds OneDrive with the known-folder API and the doctor
  warns if any write zone syncs to it.
- Deny always: `C:\Windows`, Program Files, ProgramData, AppData (all browser profiles), `.ssh`, `.gnupg`,
  `.claude`, names like passwords/keys/secrets/tokens, Friday's folder and runtime folder.
- auto: read/list/search in read zones, web search, open apps/urls, memory recall, browsing.
- Phase 26 defaults (Permissions tab, PIN): messages to saved contacts = Auto, to new numbers/addresses = Ask, file
  writes in write zones = Auto; everything else as below.
- confirm: sending messages, submitting forms, write/move/rename/recycle, typing personal data,
  uploads/attachments, sending file contents to the brain from outside `zones.prompt_ok`, routines, schedules.
- never: permanent delete, payments/checkout, typing passwords or OTPs, Windows settings beyond volume/brightness, editing policy.
- New sites (`web.approve_new_domains`, user-approved 2026-11-01): opening a page on a domain not in
  `trusted_domains.yaml` and not from a search result is confirm-tier once; approved domains are added to that
  file (user-editable, gitignored). Commands the user types count as approval. Logic in `friday/trust.py`.
- Gemini (`gemini.redact_window_titles`, user-approved 2026-11-01): window titles are replaced by app names in
  anything Gemini receives. The gate exposes the caller via `tools.base.call_origin`.

## Layout

- `friday/` source (`core.py` orchestrator, `gate.py`, `policy.py`, `modes.py`, `tools/`, `brain/` (claude_cli,
  gemini, ollama), `gmail/`, `telegram/`, `webapi/` (panel routes), `ui/` (panel HTML/CSS/JS), `orb*.py`, …)
- `config/` user-owned policy and settings · `logs/` audit log + daily summaries · `data/` memory DB, usage, undo
  journal, state.json (prefs), contacts.json
- `routines/`, `schedules.yaml`, `trusted_domains.yaml`, `escalations/`, `screens/` (auto-deleted after 24 h)
- Runtime (outside this folder): `%LOCALAPPDATA%\Friday\` → `chrome-profile`, `brave-profile`, `brain` (empty cwd
  for `claude -p`), `run`, `models` (Whisper)

## Working on Friday

- Python 3.12 venv in `.venv`. Run tests: `.venv\Scripts\python -m pytest -q`.
- Terminal chat for testing: `.venv\Scripts\python -m friday.chat`. Daemon: `.venv\Scripts\pythonw -m friday`.
- Permission-layer tests (`tests/test_permissions.py`) must stay green. Add a test with every new tool.
- Keep dependencies few and idle RAM under 300 MB (measure with `.venv\Scripts\python -m friday.ramcheck`).
- Update `PROGRESS.md` after each change.
