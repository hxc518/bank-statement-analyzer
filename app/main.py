from __future__ import annotations

import os
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("APP_DATA_DIR", BASE_DIR / "data")).resolve()
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "app.sqlite3"
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
ALLOWED_TYPES = {"application/pdf": ".pdf", "image/jpeg": ".jpg", "image/png": ".png"}

DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
app = FastAPI(title="银行对账单分析器", version="0.1.0")
app.mount("/static", StaticFiles(directory=BASE_DIR / "app" / "static"), name="static")


def get_db() -> sqlite3.Connection:
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db() -> None:
    with closing(get_db()) as db:
        db.execute(
            """CREATE TABLE IF NOT EXISTS uploads (
                id TEXT PRIMARY KEY,
                original_name TEXT NOT NULL,
                stored_name TEXT NOT NULL,
                content_type TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT '待识别',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        db.commit()


init_db()


@app.get("/")
def home() -> FileResponse:
    return FileResponse(BASE_DIR / "app" / "static" / "index.html")


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": app.version}


@app.get("/api/uploads")
def list_uploads() -> list[dict[str, object]]:
    with closing(get_db()) as db:
        rows = db.execute(
            "SELECT id, original_name, content_type, size_bytes, status, created_at "
            "FROM uploads ORDER BY created_at DESC"
        ).fetchall()
    return [dict(row) for row in rows]


@app.post("/api/uploads")
async def upload_statement(file: UploadFile = File(...)) -> dict[str, object]:
    content_type = file.content_type or ""
    if content_type not in ALLOWED_TYPES:
        raise HTTPException(status_code=415, detail="仅支持 PDF、JPG、PNG 文件")

    upload_id = str(uuid.uuid4())
    stored_name = upload_id + ALLOWED_TYPES[content_type]
    destination = UPLOAD_DIR / stored_name
    size = 0
    try:
        with destination.open("wb") as output:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="文件不能超过 15 MB")
                output.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await file.close()

    original_name = Path(file.filename or "未命名文件").name
    with closing(get_db()) as db:
        db.execute(
            "INSERT INTO uploads (id, original_name, stored_name, content_type, size_bytes) "
            "VALUES (?, ?, ?, ?, ?)",
            (upload_id, original_name, stored_name, content_type, size),
        )
        db.commit()
    return {
        "id": upload_id,
        "filename": original_name,
        "size_bytes": size,
        "status": "已上传，待接入 OCR 识别",
    }
