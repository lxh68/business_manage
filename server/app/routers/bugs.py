import json
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ..auth import current_user, require_admin
from ..config import EVIDENCE_DIR, MAX_EVIDENCE_MB
from ..database import get_db
from ..models import BugReport, User
from ..utils import now_iso

router = APIRouter(prefix="/api/bugs", tags=["bugs"])

BUG_DIR = EVIDENCE_DIR / "bug_reports"
BUG_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_MIME = {"image/jpeg", "image/png", "image/webp", "image/gif", "image/bmp"}


def _payload(row: BugReport) -> dict:
    try:
        images = json.loads(row.images or "[]")
    except Exception:  # noqa: BLE001
        images = []
    return {
        "id": row.id,
        "userName": row.user_name or "—",
        "content": row.content or "",
        "images": ["/api/bugs/image/" + str(name) for name in images],
        "status": row.status or "open",
        "reply": row.reply or "",
        "createdAt": row.created_at or "",
        "updatedAt": row.updated_at or "",
    }


@router.post("")
async def create_bug(content: str = Form(""), files: list[UploadFile] = File(default=[]),
                     user: User = Depends(current_user), db: Session = Depends(get_db)):
    text = (content or "").strip()
    files = [f for f in (files or []) if f and f.filename]
    if not text and not files:
        raise HTTPException(status_code=400, detail="请填写问题描述或上传截图")
    if len(files) > 6:
        raise HTTPException(status_code=400, detail="最多上传 6 张截图")
    if len(text) > 4000:
        raise HTTPException(status_code=400, detail="问题描述请控制在 4000 字以内")
    saved = []
    for f in files:
        if f.content_type not in ALLOWED_MIME:
            raise HTTPException(status_code=400, detail="只支持 JPG / PNG / WEBP / GIF / BMP 图片")
        raw = await f.read()
        if len(raw) > MAX_EVIDENCE_MB * 1024 * 1024:
            raise HTTPException(status_code=400, detail=f"单张图片不能超过 {MAX_EVIDENCE_MB}MB")
        ext = Path(f.filename or "").suffix.lower()
        if ext not in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"):
            ext = ".png"
        name = uuid.uuid4().hex + ext
        (BUG_DIR / name).write_bytes(raw)
        saved.append(name)
    now = now_iso()
    row = BugReport(user_id=user.id, user_name=user.name or user.username, content=text,
                    images=json.dumps(saved, ensure_ascii=False), status="open",
                    created_at=now, updated_at=now)
    db.add(row)
    db.commit()
    return {"ok": True, "bug": _payload(row)}


@router.get("")
def list_bugs(status: str = "", user: User = Depends(require_admin),
              db: Session = Depends(get_db)):
    q = db.query(BugReport)
    if status in ("open", "fixed"):
        q = q.filter(BugReport.status == status)
    rows = q.order_by(BugReport.created_at.desc(), BugReport.id.desc()).limit(300).all()
    open_count = db.query(BugReport).filter(BugReport.status == "open").count()
    return {"items": [_payload(r) for r in rows], "openCount": open_count}


@router.post("/{bid}/status")
def update_bug_status(bid: int, body: dict, user: User = Depends(require_admin),
                      db: Session = Depends(get_db)):
    row = db.get(BugReport, bid)
    if not row:
        raise HTTPException(status_code=404, detail="反馈不存在")
    status = str(body.get("status") or "").strip()
    if status not in ("open", "fixed"):
        raise HTTPException(status_code=400, detail="状态不合法")
    row.status = status
    if "reply" in body:
        row.reply = str(body.get("reply") or "").strip()[:2000]
    row.updated_at = now_iso()
    db.commit()
    return {"ok": True, "bug": _payload(row)}


@router.get("/image/{name}")
def bug_image(name: str, user: User = Depends(current_user)):
    path = (BUG_DIR / name).resolve()
    if not str(path).startswith(str(BUG_DIR.resolve())) or not path.exists():
        raise HTTPException(status_code=404, detail="图片不存在")
    return FileResponse(path)
