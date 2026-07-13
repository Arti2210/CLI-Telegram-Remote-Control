<div align="center">

# 🤖 CLI Telegram Remote Control

### Control a headless CLI coding agent session from your phone

<br/>

<img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python">
<img src="https://img.shields.io/badge/aiogram-3.x-2CA5E0?style=for-the-badge&logo=telegram&logoColor=white" alt="aiogram">
<img src="https://img.shields.io/badge/License-MIT-blue?style=for-the-badge" alt="License">
<img src="https://img.shields.io/badge/Status-Stable-brightgreen?style=for-the-badge" alt="Status">

[Features](#-features) · [How it works](#-how-it-works) · [Quick start](#-quick-start) · [Configuration](#%EF%B8%8F-configuration) · [Commands](#-commands) · [systemd](#-running-as-a-systemd-service) · [Compatibility](#-compatibility) · [Українська](#-українською)

</div>

---

## 🎯 What is this

A small, dependency-light Telegram bot that sits in front of a headless `<cli> serve` process
(OpenCode, MiMo, or any API-compatible fork) and lets you drive a real coding-agent session from
Telegram — send it text, files, photos, or voice messages, get its replies back, and switch models
with a tap. When you're back at a terminal, the bot hands you a ready-to-paste command to attach
directly to the exact session it's been running.

No custom backend, no database, no cloud dependency beyond Telegram itself and your own CLI server.

## ✨ Features

- **Full remote control** of a running `<cli> serve` instance over its HTTP session API
- **Any input type** — text, documents, photos, voice notes, and audio files all get relayed into
  the live session and the response is sent back to you
- **`/model` with real buttons** — an inline keyboard lists available models; tapping one switches
  it immediately, no retyping model names (`/setmodel <name>` still works for scripting/muscle memory)
- **No session pile-up** — `/start` and `/new` close the previous session before opening a new one,
  so you never end up with a dozen abandoned sessions on your server
- **Two-message `/start`** — a status card, followed by a ready-to-paste
  `<cli> attach <server> -s <session-id>` command so you can jump into the exact same session from
  a terminal whenever you want
- **Correct model from the first message** — new sessions are "primed" so they carry your
  configured model in their history immediately, instead of silently falling back to whatever
  model the CLI's own global config defaults to
- **Access-controlled** — restrict usage to specific Telegram user IDs

## 🏗 How it works

```
┌──────────┐     Telegram Bot API     ┌─────────┐     HTTP (localhost)     ┌────────────────┐
│ Telegram │ ◄──────────────────────► │ bot.py  │ ◄──────────────────────► │ <cli> serve    │
│  (you)   │                          │(aiogram)│                          │ (OpenCode/MiMo)│
└──────────┘                          └─────────┘                          └───────┬────────┘
                                                                                    │
                                                                       ┌────────────▼───────────┐
                                                                       │ <cli> attach <server>   │
                                                                       │ -s <session-id>         │
                                                                       │ (live TUI from a shell) │
                                                                       └─────────────────────────┘
```

The bot never runs the CLI directly — it only talks to the HTTP API that `<cli> serve` exposes, the
same API a terminal `attach` session uses. That means a session started from Telegram and one
attached from a terminal are the *same* session, sharing the same history.

## 📋 Requirements

- Python 3.10+
- A running `<cli> serve` instance reachable from wherever the bot runs (OpenCode, MiMo, or another
  API-compatible fork — see [Compatibility](#-compatibility))
- A Telegram bot token — create one by messaging **[@BotFather](https://t.me/BotFather)**
  (`/newbot`, follow the prompts)
- Your own numeric Telegram user ID — get it from **[@userinfobot](https://t.me/userinfobot)** — to
  restrict who can use the bot

## 🚀 Quick start

```bash
git clone https://github.com/Arti2210/CLI-Telegram-Remote-Control.git
cd CLI-Telegram-Remote-Control
./install.sh
```

Then:

```bash
# 1. Edit .env with your bot token, allowed user ID(s), and CLI settings
nano .env

# 2. Start your CLI server (pick any free port)
opencode serve --port 4096

# 3. Run the bot
./.venv/bin/python bot.py
```

Message your bot on Telegram with `/start` — it opens a session and replies with the `attach`
command for that exact session.

## ⚙️ Configuration

All configuration lives in `.env` (copy `.env.example` to start). Every variable:

| Variable | Default | Description |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | *(required)* | Token from @BotFather |
| `ALLOWED_USERS` | *(empty = anyone)* | Comma-separated Telegram numeric user IDs allowed to use the bot |
| `CLI_SERVER` | `http://localhost:4096` | Base URL of your running `<cli> serve` instance |
| `CLI_WORK_DIR` | current directory | Shown in `/status`; informational only |
| `CLI_BIN` | `opencode` | CLI binary name — used for the printed `attach` command and `<CLI_BIN> models` |
| `MODEL_ID` | `deepseek-v4-flash-free` | Default model id sent with every prompt |
| `MODEL_PROVIDER` | `opencode` | Default model provider sent with every prompt |
| `API_PREFIX` | `/api` | Prefix used by the session-collection endpoints, see [Compatibility](#-compatibility) |
| `MODEL_FILTER` | *(empty = no filter)* | Only show models whose id contains this substring in `/model` |

## 💬 Commands

| Command | Effect |
|---|---|
| `/start` | Closes any previous session, opens a fresh one, sends status + `attach` command |
| `/new` | Same as `/start` but skips the intro text — just a fresh session |
| `/status` | Server reachability, current session id, current model |
| `/model` | Inline keyboard of available models — tap one to switch |
| `/setmodel <name>` | Switch model by typing its id (no arguments = lists available models) |
| `/kill` | Aborts whatever the current session is doing |
| `/cost` | Session count and total token usage across all sessions on the server |

Sending plain text, a document, a photo, a voice note, or an audio file all forward the content into
the active session and reply with the agent's response once it's done.

## 🖥 Running as a systemd service

```bash
sudo cp systemd/cli-telegram-bot.service.example /etc/systemd/system/cli-telegram-bot.service
sudo nano /etc/systemd/system/cli-telegram-bot.service   # fill in User= and the two absolute paths
sudo systemctl daemon-reload
sudo systemctl enable --now cli-telegram-bot.service
sudo systemctl status cli-telegram-bot.service
```

## 🔌 Compatibility

This bot talks to the same session API that `<cli> serve` exposes for terminal `attach` sessions.
It was built and tested against two forks that share (almost) the same API surface:

| Fork | `CLI_BIN` | `API_PREFIX` | Notes |
|---|---|---|---|
| OpenCode | `opencode` | `/api` | `/api/session` alias available for create/list |
| MiMo | `mimo` | *(empty)* | Only the bare `/session` path is exposed, no `/api` alias |

Both expose the per-session endpoints (`/session/{id}/message`, `/session/{id}/prompt_async`,
`/session/{id}/abort`, `/session/{id}`) unprefixed either way — only the session **collection**
endpoints (create/list) differ, hence the single `API_PREFIX` knob. If you get this running against
another fork, see [CONTRIBUTING.md](CONTRIBUTING.md).

## 🔐 Security notes

- `.env` is gitignored by default — never commit it
- `ALLOWED_USERS` is your only access control; set it, don't leave it open on anything reachable
  beyond your own testing
- The bot itself has no other authentication layer — treat `CLI_SERVER` as trusted localhost/LAN
  traffic, don't expose it to the public internet without a reverse proxy and auth in front of it

## 📜 License

MIT — see [LICENSE](LICENSE).

---

## 🇺🇦 Українською

**CLI Telegram Remote Control** — легкий Telegram-бот для дистанційного керування headless-сесією
CLI coding-агента (OpenCode, MiMo чи будь-який сумісний форк) прямо з телефону: текст, файли, фото,
голосові — все летить у живу сесію, відповідь повертається в чат. `/model` показує кнопки моделей —
натиснув і перемкнув, без набору назви руками. Кожен `/start`/`/new` спершу закриває стару сесію,
щоб вони не накопичувались на сервері, і одразу дає готову команду `attach`, щоб підключитись до
тієї самої сесії з термінала.

Встановлення: `git clone` → `./install.sh` → відредагувати `.env` (токен від **@BotFather**, свій
Telegram ID від **@userinfobot**) → запустити `<cli> serve` → запустити бота.

---

<div align="center">
<sub>Built by <a href="https://github.com/Arti2210">Arti2210</a></sub>
</div>
