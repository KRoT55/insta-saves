from __future__ import annotations

import asyncio
import hashlib
import logging
import sys
from dataclasses import dataclass, field

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

from app.config import BOT_TOKEN, DEFAULT_FOLDER
from app.db import Store
from app.preview import store_preview
from app.urls import collect_message_urls, extract_instagram_urls, guess_folder_from_text

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("insta-saves.bot")

store = Store()
dp = Dispatcher(storage=MemoryStorage())

BTN_FOLDER = "Choose folder"
BTN_FOLDERS = "Folders"
BTN_RECENT = "Recent"
BTN_NEW_FOLDER = "New folder"

BUTTON_LABELS = {BTN_FOLDER, BTN_FOLDERS, BTN_RECENT}

HELP = (
    "Forward Instagram posts from Saved here, one at a time or in a batch.\n"
    "The bot pulls every link from the text, caption, or preview.\n\n"
    f"Default folder: #{DEFAULT_FOLDER}\n\n"
    "Buttons at the bottom:\n"
    f"• {BTN_FOLDER} — current folder and picker\n"
    f"• {BTN_FOLDERS} — folder list with counts\n"
    f"• {BTN_RECENT} — recent saves\n\n"
    "In a message you can add `folder: travel` or a `#travel` line\n\n"
    "made by KRoT55 · github.com/KRoT55"
)


class FolderStates(StatesGroup):
    waiting_name = State()


@dataclass
class AlbumBuffer:
    messages: list[Message] = field(default_factory=list)
    task: asyncio.Task | None = None


# media_group_id -> buffer (an album of several attachments counts as one message)
_albums: dict[str, AlbumBuffer] = {}
# short token -> folder name, when the name does not fit in 64 bytes of callback_data
_folder_tokens: dict[str, str] = {}


def reply_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_FOLDER)],
            [KeyboardButton(text=BTN_FOLDERS), KeyboardButton(text=BTN_RECENT)],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


def is_forward(message: Message) -> bool:
    return bool(message.forward_date or message.forward_origin)


def is_menu_press(message: Message) -> bool:
    # Forwarded text or an album caption with the same words is not a button press.
    if message.media_group_id or is_forward(message):
        return False
    return (message.text or "") in BUTTON_LABELS


def empty_status(message: Message) -> str:
    if is_forward(message):
        return "Nothing saved: the forwarded message has no Instagram link."
    return (
        "Nothing saved: no Instagram link found.\n"
        "Forward a post or paste https://www.instagram.com/..."
    )


def clip_label(text: str, limit: int = 64) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def folder_callback(name: str) -> str:
    data = f"set_folder:{name}"
    if len(data.encode("utf-8")) <= 64:
        return data
    token = hashlib.sha256(name.encode("utf-8")).hexdigest()[:16]
    _folder_tokens[token] = name
    return f"set_id:{token}"


def folder_from_callback(data: str) -> str | None:
    if data.startswith("set_folder:"):
        return data.removeprefix("set_folder:") or None
    if data.startswith("set_id:"):
        return _folder_tokens.get(data.removeprefix("set_id:"))
    return None


async def answer(message: Message, text: str) -> None:
    await message.answer(text, reply_markup=reply_kb())


def folder_picker_kb(folders: list[tuple[str, int]], current: str) -> InlineKeyboardMarkup:
    ordered = [(current, 0)] + [(name, count) for name, count in folders if name != current]
    counts = {name: count for name, count in folders}
    if current in counts:
        ordered[0] = (current, counts[current])
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for name, count in ordered:
        mark = "✓ " if name == current else ""
        row.append(
            InlineKeyboardButton(
                text=clip_label(f"{mark}#{name} ({count})"),
                callback_data=folder_callback(name),
            )
        )
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton(text=BTN_NEW_FOLDER, callback_data="new_folder")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def send_folder_picker(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else 0
    current = await store.get_current_folder(user_id)
    folders = list(await store.list_folders())
    await message.answer(
        f"Current folder: #{current}\nPick a folder or create a new one:",
        reply_markup=folder_picker_kb(folders, current),
    )


async def send_folders_list(message: Message) -> None:
    folders = await store.list_folders()
    if not folders:
        await answer(message, "No folders yet. Send the first link.")
        return
    lines = [f"#{name} — {count}" for name, count in folders]
    await answer(message, "Folders:\n" + "\n".join(lines))


async def send_recent(message: Message, folder: str | None = None) -> None:
    saves = await store.list_saves(folder=folder, limit=15)
    if not saves:
        await answer(message, "Empty.")
        return
    lines = []
    for item in saves:
        note = f" — {item.note}" if item.note else ""
        lines.append(f"#{item.folder} · {item.url}{note}")
    title = f"Folder #{folder}:" if folder else "Recent:"
    await answer(message, title + "\n" + "\n".join(lines))


@dp.message(Command("start"))
@dp.message(Command("help"))
async def cmd_help(message: Message, state: FSMContext) -> None:
    await state.clear()
    folder = await store.get_current_folder(message.from_user.id)
    await answer(message, f"{HELP}\n\nCurrent folder: #{folder}")


@dp.message(Command("folder"))
async def cmd_folder(message: Message, command: CommandObject, state: FSMContext) -> None:
    await state.clear()
    if not command.args:
        await send_folder_picker(message)
        return
    folder = await store.set_current_folder(message.from_user.id, command.args)
    await answer(message, f"OK, saving to #{folder} from now on")


@dp.message(Command("folders"))
async def cmd_folders(message: Message, state: FSMContext) -> None:
    await state.clear()
    await send_folders_list(message)


@dp.message(Command("list"))
async def cmd_list(message: Message, command: CommandObject, state: FSMContext) -> None:
    await state.clear()
    folder = command.args.strip() if command.args else None
    await send_recent(message, folder=folder)


@dp.message(F.func(is_menu_press))
async def on_menu(message: Message, state: FSMContext) -> None:
    await state.clear()
    text = message.text or ""
    if text == BTN_FOLDER:
        await send_folder_picker(message)
        return
    if text == BTN_FOLDERS:
        await send_folders_list(message)
        return
    if text == BTN_RECENT:
        await send_recent(message)


@dp.callback_query(F.data.startswith("set_folder:"))
@dp.callback_query(F.data.startswith("set_id:"))
async def on_set_folder(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    raw = folder_from_callback(callback.data or "")
    if not raw:
        await callback.answer("This list is stale, open the folder picker again")
        return
    user_id = callback.from_user.id if callback.from_user else 0
    folder = await store.set_current_folder(user_id, raw)
    await callback.answer(f"Folder #{folder}")
    if callback.message:
        await callback.message.answer(
            f"OK, saving to #{folder} from now on",
            reply_markup=reply_kb(),
        )


@dp.callback_query(F.data == "new_folder")
async def on_new_folder(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(FolderStates.waiting_name)
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            "Send the new folder name in one message.",
            reply_markup=reply_kb(),
        )


@dp.callback_query()
async def on_unknown_callback(callback: CallbackQuery) -> None:
    await callback.answer("This button is stale")


@dp.message(FolderStates.waiting_name)
async def on_folder_name(message: Message, state: FSMContext) -> None:
    if is_forward(message) or collect_message_urls(message):
        await state.clear()
        if message.media_group_id:
            await _buffer_album(message)
            return
        await _process_messages([message], reply_to=message)
        return

    raw = (message.text or message.caption or "").strip()
    if not raw:
        await answer(message, "Send the folder name as text, for example: travel")
        return

    user_id = message.from_user.id if message.from_user else 0
    folder = await store.set_current_folder(user_id, raw)
    await state.clear()
    await answer(message, f"OK, saving to #{folder} from now on")


@dp.message(F.text | F.caption | F.photo | F.video | F.animation | F.document)
async def save_links(message: Message) -> None:
    # Album: wait for the other parts, then reply once.
    if message.media_group_id:
        await _buffer_album(message)
        return
    await _process_messages([message], reply_to=message)


@dp.message()
async def fallback(message: Message) -> None:
    if message.media_group_id:
        await _buffer_album(message)
        return
    await answer(message, empty_status(message))


async def _buffer_album(message: Message) -> None:
    key = f"{message.chat.id}:{message.media_group_id}"
    buf = _albums.get(key)
    if buf is None:
        buf = AlbumBuffer()
        _albums[key] = buf
    buf.messages.append(message)
    if buf.task and not buf.task.done():
        buf.task.cancel()

    async def flush() -> None:
        await asyncio.sleep(0.8)
        packed = _albums.pop(key, None)
        if not packed or not packed.messages:
            return
        # Reply to the first message in the album.
        await _process_messages(packed.messages, reply_to=packed.messages[0])

    buf.task = asyncio.create_task(flush())


async def _process_messages(messages: list[Message], reply_to: Message) -> None:
    user_id = reply_to.from_user.id if reply_to.from_user else 0
    urls: list[str] = []
    texts: list[str] = []
    for msg in messages:
        urls.extend(collect_message_urls(msg))
        piece = msg.text or msg.caption or ""
        if piece:
            texts.append(piece)

    uniq: list[str] = []
    seen: set[str] = set()
    for url in urls:
        key = url.rstrip("/").lower()
        if key not in seen:
            seen.add(key)
            uniq.append(url)

    if not uniq:
        await answer(reply_to, empty_status(reply_to))
        return

    joined = "\n".join(texts)
    folder_hint = guess_folder_from_text(joined)
    folder = folder_hint or await store.get_current_folder(user_id)
    if folder_hint:
        await store.set_current_folder(user_id, folder)

    note_lines = []
    for line in joined.splitlines():
        stripped = line.strip()
        if not stripped or stripped in BUTTON_LABELS or stripped == BTN_NEW_FOLDER:
            continue
        if extract_instagram_urls(stripped):
            continue
        if stripped.lower().startswith("folder:") or (
            stripped.startswith("#") and " " not in stripped
        ):
            continue
        note_lines.append(stripped)
    note = "\n".join(note_lines)

    saved = 0
    duplicates = 0
    lines: list[str] = []
    for url in uniq:
        save, created = await store.add_save(
            url=url,
            folder=folder,
            note=note,
            tg_user_id=user_id,
        )
        if created:
            saved += 1
            mark = "+"
        else:
            duplicates += 1
            mark = "="
        if not save.thumb:
            asyncio.create_task(store_preview(store, save.id, save.url))
        lines.append(f"{mark} #{save.folder} · {save.url}")

    summary = f"Done: {saved} new, {duplicates} already saved, folder #{folder}"
    body = summary + "\n" + "\n".join(lines)
    if len(body) > 3500:
        body = summary + f"\n({len(uniq)} links, list truncated)"
    await answer(reply_to, body)


async def main() -> None:
    if not BOT_TOKEN:
        logger.error("BOT_TOKEN is empty. Copy .env.example to .env and paste the token.")
        sys.exit(1)
    bot = Bot(BOT_TOKEN)
    logger.info("Bot started")
    logger.info("made by KRoT55 · github.com/KRoT55")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
