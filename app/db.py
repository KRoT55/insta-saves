from __future__ import annotations

import re
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncIterator

import aiosqlite

from app.config import DATABASE_PATH, DEFAULT_FOLDER


@dataclass
class Save:
    id: int
    url: str
    folder: str
    note: str
    created_at: str
    tg_user_id: int | None
    caption: str = ""
    thumb: str = ""


class Store:
    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path or DATABASE_PATH)

    @asynccontextmanager
    async def _db(self) -> AsyncIterator[aiosqlite.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("PRAGMA foreign_keys = ON")
            await self._migrate(db)
            yield db

    async def _migrate(self, db: aiosqlite.Connection) -> None:
        await db.executescript(
            """
            CREATE TABLE IF NOT EXISTS saves (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT NOT NULL,
                folder TEXT NOT NULL DEFAULT 'inbox',
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                tg_user_id INTEGER
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_saves_url_folder
                ON saves (url, folder);
            CREATE INDEX IF NOT EXISTS idx_saves_folder ON saves (folder);
            CREATE INDEX IF NOT EXISTS idx_saves_created ON saves (created_at DESC);

            CREATE TABLE IF NOT EXISTS user_state (
                tg_user_id INTEGER PRIMARY KEY,
                current_folder TEXT NOT NULL
            );
            """
        )
        cols = {
            row["name"]
            for row in await (await db.execute("PRAGMA table_info(saves)")).fetchall()
        }
        if "caption" not in cols:
            await db.execute("ALTER TABLE saves ADD COLUMN caption TEXT NOT NULL DEFAULT ''")
        if "thumb" not in cols:
            await db.execute("ALTER TABLE saves ADD COLUMN thumb TEXT NOT NULL DEFAULT ''")
        await db.commit()

    async def get_current_folder(self, tg_user_id: int) -> str:
        async with self._db() as db:
            cur = await db.execute(
                "SELECT current_folder FROM user_state WHERE tg_user_id = ?",
                (tg_user_id,),
            )
            row = await cur.fetchone()
            return row["current_folder"] if row else DEFAULT_FOLDER

    async def set_current_folder(self, tg_user_id: int, folder: str) -> str:
        folder = normalize_folder(folder)
        async with self._db() as db:
            await db.execute(
                """
                INSERT INTO user_state (tg_user_id, current_folder)
                VALUES (?, ?)
                ON CONFLICT(tg_user_id) DO UPDATE SET current_folder = excluded.current_folder
                """,
                (tg_user_id, folder),
            )
            await db.commit()
        return folder

    async def add_save(
        self,
        url: str,
        folder: str | None = None,
        note: str = "",
        tg_user_id: int | None = None,
    ) -> tuple[Save, bool]:
        folder = normalize_folder(folder or DEFAULT_FOLDER)
        created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        async with self._db() as db:
            try:
                cur = await db.execute(
                    """
                    INSERT INTO saves (url, folder, note, created_at, tg_user_id)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (url, folder, note.strip(), created_at, tg_user_id),
                )
                await db.commit()
                save = Save(
                    id=cur.lastrowid or 0,
                    url=url,
                    folder=folder,
                    note=note.strip(),
                    created_at=created_at,
                    tg_user_id=tg_user_id,
                )
                return save, True
            except aiosqlite.IntegrityError:
                cur = await db.execute(
                    "SELECT * FROM saves WHERE url = ? AND folder = ?",
                    (url, folder),
                )
                row = await cur.fetchone()
                return _row_to_save(row), False

    async def list_saves(self, folder: str | None = None, limit: int = 200) -> list[Save]:
        async with self._db() as db:
            if folder:
                cur = await db.execute(
                    """
                    SELECT * FROM saves
                    WHERE folder = ?
                    ORDER BY created_at DESC, id DESC
                    LIMIT ?
                    """,
                    (normalize_folder(folder), limit),
                )
            else:
                cur = await db.execute(
                    """
                    SELECT * FROM saves
                    ORDER BY created_at DESC, id DESC
                    LIMIT ?
                    """,
                    (limit,),
                )
            rows = await cur.fetchall()
            return [_row_to_save(row) for row in rows]

    async def list_folders(self) -> list[tuple[str, int]]:
        async with self._db() as db:
            cur = await db.execute(
                """
                SELECT folder, COUNT(*) AS cnt
                FROM saves
                GROUP BY folder
                ORDER BY folder COLLATE NOCASE
                """
            )
            rows = await cur.fetchall()
            return [(row["folder"], int(row["cnt"])) for row in rows]

    async def move_save(self, save_id: int, folder: str) -> Save | None:
        folder = normalize_folder(folder)
        async with self._db() as db:
            cur = await db.execute("SELECT * FROM saves WHERE id = ?", (save_id,))
            row = await cur.fetchone()
            if row is None:
                return None
            if row["folder"] == folder:
                return _row_to_save(row)
            try:
                await db.execute(
                    "UPDATE saves SET folder = ? WHERE id = ?",
                    (folder, save_id),
                )
                await db.commit()
            except aiosqlite.IntegrityError:
                await db.rollback()
                await db.execute("DELETE FROM saves WHERE id = ?", (save_id,))
                await db.commit()
                cur = await db.execute(
                    "SELECT * FROM saves WHERE url = ? AND folder = ?",
                    (row["url"], folder),
                )
                kept = await cur.fetchone()
                return _row_to_save(kept) if kept else None
            cur = await db.execute("SELECT * FROM saves WHERE id = ?", (save_id,))
            moved = await cur.fetchone()
            return _row_to_save(moved) if moved else None

    async def set_preview(self, save_id: int, caption: str, thumb: str) -> None:
        async with self._db() as db:
            await db.execute(
                "UPDATE saves SET caption = ?, thumb = ? WHERE id = ?",
                (caption.strip(), thumb, save_id),
            )
            await db.commit()


def normalize_folder(name: str) -> str:
    cleaned = re.sub(
        r"[^\w\-]+",
        "-",
        (name or "").strip().lower().lstrip("#"),
        flags=re.UNICODE,
    ).strip("-")
    return cleaned or DEFAULT_FOLDER


def _row_to_save(row: aiosqlite.Row) -> Save:
    return Save(
        id=row["id"],
        url=row["url"],
        folder=row["folder"],
        note=row["note"] or "",
        created_at=row["created_at"],
        tg_user_id=row["tg_user_id"],
        caption=row["caption"] or "" if "caption" in row.keys() else "",
        thumb=row["thumb"] or "" if "thumb" in row.keys() else "",
    )
