from pathlib import Path

from dotenv import load_dotenv
import os

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
WEB_HOST = os.getenv("WEB_HOST", "127.0.0.1")
WEB_PORT = int(os.getenv("WEB_PORT", "8000"))
DATABASE_PATH = Path(os.getenv("DATABASE_PATH", ROOT / "data" / "saves.sqlite3"))
DEFAULT_FOLDER = os.getenv("DEFAULT_FOLDER", "inbox").strip() or "inbox"
