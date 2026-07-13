#!/usr/bin/env python3
"""CLI Telegram Remote Control — control a headless `<cli> serve` session from Telegram.

Works with OpenCode and any API-compatible fork (e.g. MiMo) that exposes the
same session-based HTTP API (`POST /session`, `GET /session/{id}/message`,
`POST /session/{id}/prompt_async`, ...). See README.md for configuration.
"""

import logging
import asyncio
import os
import uuid
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

import aiohttp
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import CommandStart, Command
from aiogram.enums import ParseMode

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
ALLOWED_USERS = [int(x) for x in os.environ.get("ALLOWED_USERS", "").split(",") if x.strip()]
SERVER = os.environ.get("CLI_SERVER", "http://localhost:4096")
WORK_DIR = os.environ.get("CLI_WORK_DIR", os.getcwd())

CLI_BIN = os.environ.get("CLI_BIN", "opencode")
MODEL_ID = os.environ.get("MODEL_ID", "deepseek-v4-flash-free")
MODEL_PROVIDER = os.environ.get("MODEL_PROVIDER", "opencode")

# Some forks expose a convenience "/api" prefix on the session-collection
# endpoints (create/list), others only expose the bare "/session" path.
# Per-item endpoints (/session/{id}/...) are unprefixed on every fork tested.
API_PREFIX = os.environ.get("API_PREFIX", "/api")

# Only show models whose id contains this substring in /model and /setmodel.
# Empty = show everything the CLI reports.
MODEL_FILTER = os.environ.get("MODEL_FILTER", "")

BOT_DIR = Path(__file__).parent
UPLOAD_DIR = BOT_DIR / "uploads"
LOG_DIR = BOT_DIR / "logs"


def attach_command(session_id: str) -> str:
    return f"{CLI_BIN} attach {SERVER} -s {session_id}"

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_EXT = {".txt", ".md", ".py", ".js", ".ts", ".json", ".yaml", ".yml", ".toml",
    ".xml", ".html", ".css", ".sh", ".sql", ".csv", ".log", ".cfg", ".ini",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".mp3", ".wav", ".ogg", ".m4a",
    ".pdf", ".docx", ".xlsx", ".zip", ".tar", ".gz"}

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(), logging.FileHandler(LOG_DIR / "bot.log")])
log = logging.getLogger("cli-bot")

bot = Bot(token=TOKEN)
dp = Dispatcher()

SESSION_ID: str | None = None


# ==================== API ====================

async def api_get(path: str) -> dict | list | None:
    async with aiohttp.ClientSession() as s:
        async with s.get(f"{SERVER}{path}", timeout=aiohttp.ClientTimeout(total=30)) as r:
            if r.status == 200:
                return await r.json()
            log.warning(f"API GET {path} -> {r.status}")
            return None


async def api_post(path: str, body: dict | None = None) -> dict | None:
    async with aiohttp.ClientSession() as s:
        async with s.post(f"{SERVER}{path}", json=body or {},
                          timeout=aiohttp.ClientTimeout(total=30)) as r:
            if r.status in (200, 201, 204):
                try:
                    return await r.json()
                except Exception:
                    return {}
            log.warning(f"API POST {path} -> {r.status}: {(await r.text())[:200]}")
            return None


async def api_delete(path: str) -> bool:
    async with aiohttp.ClientSession() as s:
        async with s.delete(f"{SERVER}{path}", timeout=aiohttp.ClientTimeout(total=30)) as r:
            return r.status in (200, 204)


async def close_session(session_id: str) -> None:
    if not session_id or session_id == "ses_unknown":
        return
    if await api_delete(f"/session/{session_id}"):
        log.info(f"Closed old session: {session_id}")
    else:
        log.warning(f"Failed to close old session: {session_id}")


async def prime_model(session_id: str) -> None:
    """Fire a no-op prompt so the session's model is set in history before any
    real message. Without this, attaching to a brand-new session shows the
    CLI's own global default model (from its config file) instead of the one
    configured here, until the first real exchange happens."""
    await api_post(f"/session/{session_id}/prompt_async", {
        "messageID": f"msg_{uuid.uuid4().hex[:12]}",
        "model": {"modelID": MODEL_ID, "providerID": MODEL_PROVIDER},
        "agent": "build",
        "parts": [{"id": f"prt_{uuid.uuid4().hex[:8]}", "type": "text", "text": "."}]
    })


async def create_session() -> str:
    """Create a brand new session."""
    global SESSION_ID
    result = await api_post(f"{API_PREFIX}/session", {
        "model": {"id": MODEL_ID, "providerID": MODEL_PROVIDER},
        "agent": "build"
    })
    if isinstance(result, dict) and "data" in result:
        SESSION_ID = result["data"]["id"]
    elif isinstance(result, dict) and "id" in result:
        SESSION_ID = result["id"]
    else:
        log.error(f"Failed to create session: {result}")
        SESSION_ID = "ses_unknown"
        return SESSION_ID
    log.info(f"Created new session: {SESSION_ID}")
    await prime_model(SESSION_ID)
    return SESSION_ID


async def discover_session() -> str:
    """Find the latest active session, or create a new one."""
    global SESSION_ID
    data = await api_get(f"{API_PREFIX}/session")
    sessions_list = []
    if isinstance(data, dict) and "data" in data:
        sessions_list = data["data"]
    elif isinstance(data, list):
        sessions_list = data

    if sessions_list:
        latest = max(sessions_list, key=lambda s: s.get("time", {}).get("updated", 0))
        SESSION_ID = latest["id"]
        log.info(f"Using existing session: {SESSION_ID}")
        return SESSION_ID

    return await create_session()


async def ensure_session(user_id: int) -> str:
    if SESSION_ID is None:
        return await discover_session()
    return SESSION_ID


async def count_assistant_messages(session_id: str) -> int:
    messages = await api_get(f"/session/{session_id}/message")
    if not messages or not isinstance(messages, list):
        return 0
    return sum(1 for m in messages
               if m.get("info", {}).get("role") == "assistant"
               and m.get("info", {}).get("finish") == "stop")


async def send_prompt(session_id: str, text: str, file_content: str | None = None) -> str:
    msg_id = f"msg_{uuid.uuid4().hex[:12]}"
    parts = [{"id": f"prt_{uuid.uuid4().hex[:8]}", "type": "text", "text": text}]

    if file_content:
        parts.append({"id": f"prt_{uuid.uuid4().hex[:8]}", "type": "text", "text": file_content})

    body = {
        "messageID": msg_id,
        "model": {"modelID": MODEL_ID, "providerID": MODEL_PROVIDER},
        "agent": "build",
        "parts": parts
    }

    before_count = await count_assistant_messages(session_id)

    result = await api_post(f"/session/{session_id}/prompt_async", body)
    if result is None:
        return f"Error: failed to send prompt to {CLI_BIN}"

    return await wait_for_response(session_id, before_count)


async def wait_for_response(session_id: str, before_count: int, timeout: int = 300) -> str:
    loop = asyncio.get_running_loop()
    start = loop.time()

    while loop.time() - start < timeout:
        await asyncio.sleep(3)

        messages = await api_get(f"/session/{session_id}/message")
        if not messages or not isinstance(messages, list):
            continue

        done_msgs = [m for m in messages
                     if m.get("info", {}).get("role") == "assistant"
                     and m.get("info", {}).get("finish") == "stop"]

        if len(done_msgs) <= before_count:
            continue

        newest = done_msgs[-1]
        text_parts = [p.get("text", "") for p in newest.get("parts", [])
                      if p.get("type") == "text"]

        if text_parts:
            return "\n".join(text_parts)

    return f"Timed out waiting for {CLI_BIN} response."


async def abort_session(session_id: str) -> None:
    await api_post(f"/session/{session_id}/abort")


# ==================== HELPERS ====================

def is_allowed(msg) -> bool:
    return not ALLOWED_USERS or msg.from_user.id in ALLOWED_USERS


async def send_long(msg, text: str, parse_mode=None) -> None:
    if len(text) <= 4000:
        try:
            await msg.answer(text, parse_mode=parse_mode)
        except Exception:
            await msg.answer(text)
        return
    while text:
        chunk = text[:4000] if len(text) <= 4000 else text[:text.rfind("\n", 0, 4000) or 4000]
        try:
            await msg.answer(chunk, parse_mode=parse_mode)
        except Exception:
            await msg.answer(chunk)
        text = text[len(chunk):].lstrip("\n")


async def run_cli_cmd(cmd: str) -> str:
    proc = await asyncio.create_subprocess_shell(
        cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE
    )
    stdout, stderr = await proc.communicate()
    output = stdout.decode() + stderr.decode()
    return output.strip()


async def get_available_models() -> list[dict]:
    output = await run_cli_cmd(f"{CLI_BIN} models 2>&1")
    models = []
    for line in output.split("\n"):
        line = line.strip()
        if not line or "/" not in line:
            continue
        provider, model_id = line.split("/", 1)
        if MODEL_FILTER and MODEL_FILTER not in model_id:
            continue
        models.append({"provider": provider, "id": model_id})
    return models


# ==================== COMMANDS ====================

@dp.message(CommandStart())
async def cmd_start(message: types.Message):
    if not is_allowed(message):
        return await message.answer("Access denied.")
    global SESSION_ID
    if SESSION_ID:
        await close_session(SESSION_ID)
    sid = await create_session()
    await message.answer(
        "**CLI Remote Control**\n\n"
        f"_CLI:_ `{CLI_BIN}`\n"
        f"_Session:_ `{sid[:24]}...`\n"
        f"_Model:_ `{MODEL_ID}`\n\n"
        "Send text, files, photos, or voice.\n\n"
        "**Commands:**\n"
        "/new — fresh session\n"
        "/status — server & session status\n"
        "/model — pick a model (buttons)\n"
        "/setmodel <name> — switch model by name\n"
        "/kill — stop current task\n"
        "/cost — usage stats",
        parse_mode=ParseMode.MARKDOWN)
    await message.answer(f"`{attach_command(sid)}`", parse_mode=ParseMode.MARKDOWN)


@dp.message(Command("new"))
async def cmd_new(message: types.Message):
    if not is_allowed(message):
        return
    global SESSION_ID
    if SESSION_ID:
        await close_session(SESSION_ID)
    sid = await create_session()
    if sid and sid != "ses_unknown":
        await message.answer(f"New session created: `{sid[:24]}...`", parse_mode=ParseMode.MARKDOWN)
        await message.answer(f"`{attach_command(sid)}`", parse_mode=ParseMode.MARKDOWN)
    else:
        await message.answer("Failed to create new session.")


@dp.message(Command("status"))
async def cmd_status(message: types.Message):
    if not is_allowed(message):
        return
    health = await api_get(f"{API_PREFIX}/session")
    status = "Active" if health is not None else "Down"
    await message.answer(
        f"**Server:** {status}\n"
        f"**Endpoint:** {SERVER}\n"
        f"**Session:** `{SESSION_ID or 'none'}`\n"
        f"**Model:** `{MODEL_ID}`",
        parse_mode=ParseMode.MARKDOWN)


def _model_keyboard(models: list[dict]) -> types.InlineKeyboardMarkup:
    return types.InlineKeyboardMarkup(inline_keyboard=[
        [types.InlineKeyboardButton(
            text=f"{'✅ ' if m['id'] == MODEL_ID else ''}{m['provider']}/{m['id']}",
            callback_data=f"setmodel:{m['provider']}/{m['id']}")]
        for m in models
    ])


@dp.message(Command("model"))
async def cmd_model(message: types.Message):
    if not is_allowed(message):
        return
    models = await get_available_models()
    if not models:
        return await message.answer(f"No models reported by `{CLI_BIN} models`.", parse_mode=ParseMode.MARKDOWN)
    await message.answer(
        f"**Current model:** `{MODEL_ID}`\n\nTap a model to switch:",
        parse_mode=ParseMode.MARKDOWN, reply_markup=_model_keyboard(models))


@dp.callback_query(F.data.startswith("setmodel:"))
async def cb_setmodel(callback: types.CallbackQuery):
    if not is_allowed(callback):
        return await callback.answer("Access denied.", show_alert=True)
    global MODEL_ID, MODEL_PROVIDER
    name = callback.data.split(":", 1)[1]
    models = await get_available_models()
    for m in models:
        if f"{m['provider']}/{m['id']}" == name:
            MODEL_ID = m["id"]
            MODEL_PROVIDER = m["provider"]
            await callback.answer(f"Model: {MODEL_ID}")
            await callback.message.edit_text(
                f"**Current model:** `{MODEL_ID}`\n\nTap a model to switch:",
                parse_mode=ParseMode.MARKDOWN, reply_markup=_model_keyboard(models))
            return
    await callback.answer("Model not found.", show_alert=True)


@dp.message(Command("setmodel"))
async def cmd_setmodel(message: types.Message):
    if not is_allowed(message):
        return
    global MODEL_ID, MODEL_PROVIDER
    args = message.text.strip().split(maxsplit=1)
    if len(args) < 2:
        models = await get_available_models()
        lines = ["Usage: `/setmodel <name>`\n", "**Available models:**"]
        for m in models:
            lines.append(f"`{m['id']}` — {m['provider']}")
        await message.answer("\n".join(lines), parse_mode=ParseMode.MARKDOWN)
        return

    name = args[1].strip()
    models = await get_available_models()

    for m in models:
        if m["id"] == name or f"{m['provider']}/{m['id']}" == name:
            MODEL_ID = m["id"]
            MODEL_PROVIDER = m["provider"]
            await message.answer(f"Model set to `{MODEL_ID}`", parse_mode=ParseMode.MARKDOWN)
            return

    await message.answer(f"Model `{name}` not found.", parse_mode=ParseMode.MARKDOWN)


@dp.message(Command("kill"))
async def cmd_kill(message: types.Message):
    if not is_allowed(message):
        return
    sid = SESSION_ID
    if sid:
        await abort_session(sid)
        await message.answer("Task stopped.")
    else:
        await message.answer("No active session.")


@dp.message(Command("cost"))
async def cmd_cost(message: types.Message):
    if not is_allowed(message):
        return
    data = await api_get(f"{API_PREFIX}/session")
    sessions_list = []
    if isinstance(data, dict) and "data" in data:
        sessions_list = data["data"]
    elif isinstance(data, list):
        sessions_list = data

    if sessions_list:
        total_cost = sum(s.get("cost", 0) for s in sessions_list)
        total_tokens = sum(
            s.get("tokens", {}).get("input", 0) + s.get("tokens", {}).get("output", 0)
            for s in sessions_list
        )
        await message.answer(
            f"**Sessions:** {len(sessions_list)}\n"
            f"**Total cost:** {total_cost}\n"
            f"**Total tokens:** {total_tokens:,}",
            parse_mode=ParseMode.MARKDOWN)
    else:
        await message.answer("No session data.")


# === DOCUMENTS ===
@dp.message(F.document)
async def handle_doc(message: types.Message):
    if not is_allowed(message):
        return await message.answer("Access denied.")
    fn = message.document.file_name or "unknown"
    if Path(fn).suffix.lower() not in ALLOWED_EXT:
        return await message.answer(f"`{fn}` not supported.", parse_mode=ParseMode.MARKDOWN)

    st = await message.answer(f"Uploading `{fn}`...", parse_mode=ParseMode.MARKDOWN)
    fi = await bot.get_file(message.document.file_id)
    fp = UPLOAD_DIR / fn
    await bot.download_file(fi.file_path, fp)

    try:
        content = fp.read_text(errors="replace")[:50000]
        file_block = f"\n\n--- File: {fn} ({fp.stat().st_size} bytes) ---\n```\n{content}\n```"
    except Exception:
        file_block = f"\n\n--- File: {fn} ({fp.stat().st_size} bytes, binary) ---"

    caption = message.caption or f"Analyze this file ({fn}): summarize its content, purpose, and key points."
    await st.edit_text(f"Processing `{fn}`...", parse_mode=ParseMode.MARKDOWN)

    try:
        sid = await ensure_session(message.from_user.id)
        response = await send_prompt(sid, caption, file_block)
        await st.delete()
        await send_long(message, f"**Result for `{fn}`:**\n\n{response}")
    except Exception as e:
        await st.edit_text(f"Error: {e}")


# === PHOTOS ===
@dp.message(F.photo)
async def handle_photo(message: types.Message):
    if not is_allowed(message):
        return await message.answer("Access denied.")
    st = await message.answer("Processing photo...")
    fi = await bot.get_file(message.photo[-1].file_id)
    fp = UPLOAD_DIR / f"photo_{message.photo[-1].file_id}.jpg"
    await bot.download_file(fi.file_path, fp)

    caption = message.caption or "Analyze this image"
    await st.edit_text("Processing...")

    try:
        sid = await ensure_session(message.from_user.id)
        response = await send_prompt(sid, f"{caption}\n\n[Photo saved to: {fp}]")
        await st.delete()
        await send_long(message, f"**Photo:**\n\n{response}")
    except Exception as e:
        await st.edit_text(f"Error: {e}")


# === VOICE ===
@dp.message(F.voice)
async def handle_voice(message: types.Message):
    if not is_allowed(message):
        return await message.answer("Access denied.")
    st = await message.answer("Transcribing...")
    fi = await bot.get_file(message.voice.file_id)
    fp = UPLOAD_DIR / f"voice_{message.voice.file_id}.ogg"
    await bot.download_file(fi.file_path, fp)

    try:
        sid = await ensure_session(message.from_user.id)
        response = await send_prompt(sid, f"Transcribe this voice message.\n[File: {fp}]")
        await st.delete()
        await send_long(message, f"**Transcription:**\n\n{response}")
    except Exception as e:
        await st.edit_text(f"Error: {e}")


# === AUDIO ===
@dp.message(F.audio)
async def handle_audio(message: types.Message):
    if not is_allowed(message):
        return await message.answer("Access denied.")
    st = await message.answer("Processing audio...")
    fi = await bot.get_file(message.audio.file_id)
    fn = message.audio.file_name or f"audio_{message.audio.file_id}.mp3"
    fp = UPLOAD_DIR / fn
    await bot.download_file(fi.file_path, fp)

    try:
        sid = await ensure_session(message.from_user.id)
        response = await send_prompt(sid, f"Transcribe this audio file.\n[File: {fp}]")
        await st.delete()
        await send_long(message, f"**Audio:**\n\n{response}")
    except Exception as e:
        await st.edit_text(f"Error: {e}")


# === TEXT ===
@dp.message(F.text)
async def handle_text(message: types.Message):
    if not is_allowed(message):
        return await message.answer("Access denied.")
    user_msg = message.text.strip()
    if not user_msg:
        return

    st = await message.answer("Executing...")
    try:
        sid = await ensure_session(message.from_user.id)
        response = await send_prompt(sid, user_msg)
        await st.delete()
        await send_long(message, response or "Done (no output).")
    except Exception as e:
        await st.edit_text(f"Error: {e}")


async def main():
    if not TOKEN:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set. Copy .env.example to .env and fill it in.")
    log.info(f"Bot starting. CLI: {CLI_BIN}, Allowed: {ALLOWED_USERS or 'ALL'}, Server: {SERVER}")
    await discover_session()
    log.info(f"Active session: {SESSION_ID}")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
