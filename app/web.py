from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from app.preview import THUMBS

from app.config import WEB_HOST, WEB_PORT
from app.db import Store

ROOT = Path(__file__).resolve().parent.parent
templates = Jinja2Templates(directory=str(ROOT / "templates"))
store = Store()

app = FastAPI(title="insta-saves", docs_url=None, redoc_url=None)


class MoveIn(BaseModel):
    id: int
    folder: str


class MoveManyIn(BaseModel):
    ids: list[int]
    folder: str


@app.get("/", response_class=HTMLResponse)
async def index(request: Request, folder: str | None = None, view: str = "video") -> HTMLResponse:
    folders = await store.list_folders()
    saves = await store.list_saves(folder=folder or None, limit=200)
    if view not in {"video", "text"}:
        view = "video"
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "saves": saves,
            "folders": folders,
            "active_folder": folder or "",
            "total": len(saves),
            "view": view,
        },
    )


@app.post("/move")
async def move(body: MoveIn) -> dict[str, str | int]:
    folder = body.folder.strip()
    if not folder:
        raise HTTPException(status_code=400, detail="Folder is required")
    save = await store.move_save(body.id, folder)
    if save is None:
        raise HTTPException(status_code=404, detail="Save not found")
    return {"ok": True, "id": save.id, "folder": save.folder}


@app.post("/move-many")
async def move_many(body: MoveManyIn) -> dict[str, str | int]:
    folder = body.folder.strip()
    ids = list(dict.fromkeys(body.ids))
    if not ids:
        raise HTTPException(status_code=400, detail="Nothing selected")
    if not folder:
        raise HTTPException(status_code=400, detail="Folder is required")
    moved = 0
    target = folder
    for save_id in ids:
        save = await store.move_save(save_id, folder)
        if save is None:
            continue
        moved += 1
        target = save.folder
    if moved == 0:
        raise HTTPException(status_code=404, detail="Saves not found")
    return {"ok": True, "moved": moved, "folder": target}


THUMBS.mkdir(parents=True, exist_ok=True)
app.mount("/thumbs", StaticFiles(directory=str(THUMBS)), name="thumbs")


def main() -> None:
    import uvicorn

    uvicorn.run("app.web:app", host=WEB_HOST, port=WEB_PORT, reload=False)


if __name__ == "__main__":
    main()
