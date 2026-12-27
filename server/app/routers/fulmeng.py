"""组长从本地「可开发客户池」按区域领取客户。"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..auth import current_user
from ..config import DEFAULT_PER_REGION
from ..database import get_db
from ..models import User
from ..schemas import FulmengFetchIn
from ..services import fulmeng
from ..utils import audit

router = APIRouter(prefix="/api/fulmeng", tags=["fulmeng"])


def _leader(user: User) -> None:
    if user.role != "leader":
        raise HTTPException(status_code=403, detail="仅组长可领取客户")
    if not user.team_id:
        raise HTTPException(status_code=400, detail="当前组长尚未分配组，请管理员先配置")


def _regions(db: Session, user: User) -> list[str]:
    regions = fulmeng.team_regions(db, user)
    if not regions:
        raise HTTPException(status_code=400, detail="本组尚未配置区域，请管理员为组长和组员配置区域")
    return regions


@router.get("/overview")
def overview(user: User = Depends(current_user), db: Session = Depends(get_db)):
    _leader(user)
    regions = _regions(db, user)
    rows = fulmeng.stock_for_regions(db, regions)
    return {
        "provider": "local",
        "defaultPerRegion": DEFAULT_PER_REGION,
        "regions": rows,
        "totalAvailable": sum(r["available"] for r in rows),
    }


@router.post("/fetch")
def fetch(body: FulmengFetchIn, user: User = Depends(current_user),
          db: Session = Depends(get_db)):
    _leader(user)
    regions = _regions(db, user)
    counts: dict[str, int] = {}
    for region in regions:
        try:
            n = int(body.counts.get(region, 0))
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail=f"「{region}」数量不合法")
        if n < 0 or n > 200:
            raise HTTPException(status_code=400, detail=f"「{region}」单次数量需在 0-200 之间")
        if n:
            counts[region] = n
    if not counts:
        raise HTTPException(status_code=400, detail="请至少为一个区域设置领取数量")

    audit(db, user.username, "developable.claim", f"team={user.team_id}", "", str(counts))
    db.commit()
    result = fulmeng.claim(db, user, counts)
    result["regions"] = regions
    return result
