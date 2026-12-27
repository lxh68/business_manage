from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..database import get_db
from ..services import push

router = APIRouter(prefix="/api/public", tags=["public"])

RECEIVE_PATH = "/api/public/developable-customers"


@router.post("/developable-customers")
async def receive_developable_customers(request: Request, db: Session = Depends(get_db)):
    """KULON 营销平台每 7 天推送一次；200 即视为成功。"""
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="请求体必须是合法 JSON")
    try:
        result = push.receive_batch(db, payload, request.client.host if request.client else "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return result


@router.get("/developable-customers")
def receive_probe():
    """给推送方做连通性检查，不返回业务数据。"""
    return {
        "ok": True,
        "service": "KULON 商机管理系统",
        "method": "POST",
        "path": RECEIVE_PATH,
        "message": "接收端点在线，请使用 POST + application/json 推送 customers 数组",
    }
