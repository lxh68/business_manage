"""管理员维护可开发客户池（修正未分区等资料）。"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..auth import require_admin
from ..config import normalize_region
from ..database import get_db
from ..models import Customer, User
from ..schemas import PoolCustomerUpdateIn
from ..services import fulmeng
from ..utils import audit, now_iso

router = APIRouter(prefix="/api/admin/pool", tags=["admin-pool"])


@router.get("")
def list_pool(region: str = "", q: str = "", page: int = 1, pageSize: int = 50,
              user: User = Depends(require_admin), db: Session = Depends(get_db)):
    items, total = fulmeng.list_pool(db, region=region, q=q, page=page, page_size=pageSize)
    return {
        "stock": fulmeng.all_stock(db),
        "items": items,
        "total": total,
        "page": max(1, page),
        "pageSize": max(1, min(pageSize, 100)),
    }


@router.patch("/{cid}")
def update_pool(cid: int, body: PoolCustomerUpdateIn,
                user: User = Depends(require_admin), db: Session = Depends(get_db)):
    customer = db.get(Customer, cid)
    if not customer or customer.is_deleted:
        raise HTTPException(status_code=404, detail="客户不存在")
    if customer.pool_state != "available":
        raise HTTPException(status_code=400, detail="仅可编辑可开发池中待领取的客户")

    if body.email is not None:
        email = body.email.strip().lower()
        if email and "@" not in email:
            raise HTTPException(status_code=400, detail="邮箱格式不正确")
        if email:
            exists = (db.query(Customer)
                      .filter(Customer.email == email, Customer.id != customer.id,
                              Customer.is_deleted.is_(False)).first())
            if exists:
                raise HTTPException(status_code=400, detail="该邮箱已被其他客户使用")
        customer.email = email
    if body.company is not None:
        customer.company = body.company.strip() or customer.company
    if body.contact is not None:
        customer.contact = body.contact.strip()
    if body.website is not None:
        customer.website = body.website.strip()
    if body.country is not None:
        customer.country = body.country.strip()
    if body.area is not None:
        region = normalize_region(body.area) or "未分区"
        if region != (customer.area or ""):
            customer.area_locked = True
        customer.area = region

    customer.updated_at = now_iso()
    audit(db, user.username, "pool.update", customer.company, "", f"area={customer.area}")
    db.commit()
    return {
        "ok": True,
        "item": {
            "id": customer.id,
            "company": customer.company or "",
            "email": customer.email or "",
            "country": customer.country or "",
            "region": customer.area or "未分区",
            "website": customer.website or "",
            "contact": customer.contact or "",
            "source": customer.source or "",
            "pushedAt": customer.pushed_at or "",
        },
    }
