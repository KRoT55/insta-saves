from __future__ import annotations

import asyncio
import re
from html import unescape
from pathlib import Path
from urllib.request import Request, urlopen

from app.config import DATABASE_PATH
from app.db import Store

ROOT = DATABASE_PATH.parent
THUMBS = ROOT / "thumbs"
_gate = asyncio.Semaphore(2)


def fetch_preview(url: str) -> tuple[bytes | None, str]:
    """Public embed page only: still frame and caption. No video, no login."""
    embed = url.split("?")[0].rstrip("/") + "/embed/"
    req = Request(embed, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(req, timeout=20) as response:
        html = response.read().decode("utf-8", "replace")
    image = _download_image(html, embed)
    return image, _caption(html)


def _download_image(html: str, referer: str) -> bytes | None:
    match = re.search(r'class="EmbeddedMediaImage"[^>]*src="([^"]+)"', html)
    if not match:
        return None
    src = unescape(match.group(1))
    req = Request(src, headers={"User-Agent": "Mozilla/5.0", "Referer": referer})
    with urlopen(req, timeout=20) as response:
        data = response.read()
    if len(data) < 1000:
        return None
    return data


def _caption(html: str) -> str:
    marker = 'edge_media_to_caption'
    start = html.find(marker)
    if start < 0:
        return ""
    key = '\\"text\\":\\"'
    index = html.find(key, start)
    if index < 0:
        return ""
    index += len(key)
    chars: list[str] = []
    while index < len(html):
        if html.startswith('\\"', index):
            break
        if html.startswith("\\\\", index):
            chars.append("\\")
            index += 2
            continue
        if html.startswith("\\n", index):
            chars.append("\n")
            index += 2
            continue
        if html.startswith("\\u", index) and index + 6 <= len(html):
            chars.append(chr(int(html[index + 2 : index + 6], 16)))
            index += 6
            continue
        chars.append(html[index])
        index += 1
    return "".join(chars).strip()


def _ext(data: bytes) -> str:
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return ".jpg"


async def store_preview(store: Store, save_id: int, url: str) -> bool:
    async with _gate:
        try:
            image, caption = await asyncio.to_thread(fetch_preview, url)
        except Exception:
            return False
    name = ""
    if image:
        THUMBS.mkdir(parents=True, exist_ok=True)
        name = f"{save_id}{_ext(image)}"
        Path(THUMBS / name).write_bytes(image)
    if not image and not caption:
        return False
    await store.set_preview(save_id, caption, name)
    return bool(image)


async def fill_missing() -> tuple[int, int]:
    store = Store()
    saves = await store.list_saves(limit=500)
    filled = 0
    for item in saves:
        if item.thumb and item.caption:
            continue
        if await store_preview(store, item.id, item.url):
            filled += 1
        await asyncio.sleep(0.3)
    return filled, len(saves)


if __name__ == "__main__":
    done, total = asyncio.run(fill_missing())
    print(f"filled {done} of {total}")
