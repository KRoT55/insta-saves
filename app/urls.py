from __future__ import annotations

import re
from typing import Iterable

INSTAGRAM_RE = re.compile(
    r"https?://(?:www\.)?(?:instagram\.com|instagr\.am)/[^\s<>]+",
    re.IGNORECASE,
)


def extract_instagram_urls(text: str) -> list[str]:
    if not text:
        return []
    found: list[str] = []
    seen: set[str] = set()
    for match in INSTAGRAM_RE.finditer(text):
        url = _clean_url(match.group(0))
        key = url.rstrip("/").lower()
        if key not in seen:
            seen.add(key)
            found.append(url)
    return found


def extract_from_entities(text: str | None, entities: Iterable | None) -> list[str]:
    """Pull Instagram URLs from Telegram entities (plain url + text_link)."""
    if not text or not entities:
        return []
    found: list[str] = []
    seen: set[str] = set()
    for ent in entities:
        url = None
        ent_type = getattr(ent, "type", None)
        if hasattr(ent_type, "value"):
            ent_type = ent_type.value
        ent_type = str(ent_type)
        if ent_type == "url":
            url = text[ent.offset : ent.offset + ent.length]
        elif ent_type == "text_link":
            url = getattr(ent, "url", None)
        if not url:
            continue
        for item in extract_instagram_urls(url):
            key = item.rstrip("/").lower()
            if key not in seen:
                seen.add(key)
                found.append(item)
    return found


def collect_message_urls(message) -> list[str]:
    chunks: list[str] = []
    text = message.text or message.caption or ""
    chunks.extend(extract_instagram_urls(text))
    chunks.extend(extract_from_entities(message.text, message.entities))
    chunks.extend(extract_from_entities(message.caption, message.caption_entities))

    # Rare: external reply / quote may carry the original link.
    for attr in ("reply_to_message", "external_reply"):
        related = getattr(message, attr, None)
        if not related:
            continue
        related_text = getattr(related, "text", None) or getattr(related, "caption", None) or ""
        chunks.extend(extract_instagram_urls(related_text))
        chunks.extend(
            extract_from_entities(
                getattr(related, "text", None),
                getattr(related, "entities", None),
            )
        )
        chunks.extend(
            extract_from_entities(
                getattr(related, "caption", None),
                getattr(related, "caption_entities", None),
            )
        )

    found: list[str] = []
    seen: set[str] = set()
    for url in chunks:
        key = url.rstrip("/").lower()
        if key not in seen:
            seen.add(key)
            found.append(url)
    return found


def guess_folder_from_text(text: str) -> str | None:
    """Allow `folder: travel` or `#travel` on its own line."""
    for line in (text or "").splitlines():
        line = line.strip()
        if line.lower().startswith("folder:"):
            name = line.split(":", 1)[1].strip().lstrip("#")
            return name or None
        if re.fullmatch(r"#[\w\-]+", line, flags=re.UNICODE):
            return line[1:]
    return None


def _clean_url(url: str) -> str:
    return url.rstrip(").,]}>\"'")
