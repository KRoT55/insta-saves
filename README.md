# insta-saves

A personal library of Instagram links, collected from Telegram.

Send a link to the bot → it stores the link in SQLite with a folder → you browse previews on a local site.

## Run

Python 3.12+.

```powershell
cd insta-saves
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

Put a `BOT_TOKEN` from [@BotFather](https://t.me/BotFather) in `.env`.

Double-click `start.bat` in this folder. It starts the bot, the site, and a browser at http://127.0.0.1:8000. Close the window and the process stops.

The same thing by hand, as two processes:

```powershell
python -m app.bot
python -m app.web
```

## Use

1. Create a bot in BotFather and put the token in `.env`.
2. Run `python -m app.bot` and, if you want the site, `python -m app.web`.
3. The bot keyboard has “Choose folder”, “Folders”, and “Recent”. New folder: “Choose folder” → “New folder” → send the name as one message.
4. Forward posts from Telegram Saved Messages. The bot replies on each message: saved, or nothing saved. It accepts:
   - one link
   - several links in one message
   - a burst of separate forwards
   - an album, answered once
5. Filter by folder on the site.

## Bot

- Reads Instagram URLs from text, captions, and Telegram entities.
- Buttons: “Choose folder”, “Folders”, “Recent”.
- A message can include `folder: travel` or a `#travel` line.
- `/folder`, `/folders`, and `/list` answer too.

## Notes

- Personal, local project.
- Previews use the official Instagram embed. A private or deleted post stays as a link.
- Database: `data/saves.sqlite3`.
