#!/usr/bin/env bash
# Sets up the bot: virtualenv, dependencies, .env scaffold, working dirs.
set -euo pipefail
cd "$(dirname "$0")"

echo "==> Creating virtual environment (.venv)"
python3 -m venv .venv
./.venv/bin/pip install --upgrade pip -q
./.venv/bin/pip install -r requirements.txt -q

if [ ! -f .env ]; then
  cp .env.example .env
  echo "==> Created .env from .env.example"
else
  echo "==> .env already exists, leaving it untouched"
fi

mkdir -p uploads logs

echo
echo "Setup complete. Next steps:"
echo "  1. Edit .env -- set TELEGRAM_BOT_TOKEN, ALLOWED_USERS, CLI_SERVER, CLI_BIN."
echo "  2. Make sure your CLI server is running, e.g.: opencode serve --port 4096"
echo "  3. Test it:  ./.venv/bin/python bot.py"
echo "  4. Optional systemd service: see systemd/cli-telegram-bot.service.example"
