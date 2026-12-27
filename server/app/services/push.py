"""接收 n8n 推送的「可开发客户」，形成组长可领取的客户池。

契约：POST /api/public/developable-customers
- 无鉴权（内网程序对程序）
- 按 batchId 幂等，按 email upsert
- mode=full 为全量快照：未出现在本批次的未领取客户标记为 expired
- 已领取/已分配客户只更新资料，不退回池子
"""
import hashlib
import json

from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import MAX_PUSH_CUSTOMERS, UNASSIGNED_REGION, normalize_region
from ..models import Customer, PushBatch
from ..utils import now_iso
from .dedupe import norm_email


def stock_by_region(db: Session) -> list[dict]:
    rows = (db.query(Customer.area, func.count(Customer.id))
            .filter(Customer.pool_state == "available", Customer.is_deleted.is_(False))
            .group_by(Customer.area).all())
    out = [{"region": (area or UNASSIGNED_REGION), "available": count} for area, count in rows]
    out.sort(key=lambda x: (x["region"] != UNASSIGNED_REGION, x["region"]))
    return out


def _norm_source(value) -> str:
    text = str(value or "").strip()
    if "孚盟" in text:
        return "孚盟"
    if "ai" in text.lower():
        return "AI获客"
    return "未知" if text else ""


def _hash_item(item: dict, source: str, area: str) -> str:
    payload = {
        "company": str(item.get("companyName") or ""),
        "contact": str(item.get("contactName") or ""),
        "country": str(item.get("country") or ""),
        "website": str(item.get("website") or ""),
        "phone": str(item.get("phone") or ""),
        "linkedin": str(item.get("linkedin") or ""),
        "industryKey": str(item.get("industryKey") or ""),
        "industryLabel": str(item.get("industryLabel") or ""),
        "source": source,
        "customerId": str(item.get("customerId") or ""),
        "openCount": int(item.get("openCount") or 0),
        "clickCount": int(item.get("clickCount") or 0),
        "lastInteractionAt": str(item.get("lastInteractionAt") or ""),
        "area": area,
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _upsert(db: Session, item: dict, batch_id: str, mode: str) -> str:
    email = norm_email(item.get("email"))
    if not email or "@" not in email:
        return "skipped"
    customer = db.query(Customer).filter(Customer.email == email,
                                         Customer.is_deleted.is_(False)).first()
    now = now_iso()
    area = normalize_region(item.get("area") or item.get("region") or "")
    source = _norm_source(item.get("customerSource"))
    if customer:
        effective_area = ((customer.area if customer.area_locked else area)
                          or customer.area or UNASSIGNED_REGION)
    else:
        effective_area = area or UNASSIGNED_REGION
    new_hash = _hash_item(item, source, effective_area)
    # 增量推送：内容未变化直接跳过，避免重复写库
    if customer and customer.content_hash == new_hash:
        if customer.pool_state == "available":
            if mode == "incremental" or customer.pool_batch == batch_id:
                return "unchanged"
            customer.pool_batch = batch_id
            customer.pushed_at = now
            return "unchanged"
        if customer.pool_state == "":
            return "unchanged"
    created = False
    if not customer:
        customer = Customer(email=email, created_at=now, status="unassigned",
                            source=source, team_id=None, pool_state="available",
                            pool_batch=batch_id, pushed_at=now,
                            content_hash=new_hash,
                            area=area or UNASSIGNED_REGION)
        db.add(customer)
        db.flush()
        created = True
    elif (customer.pool_state == "expired" and customer.status == "unassigned"
          and customer.owner_id is None and customer.team_id is None):
        # 重新出现在可开发客户中的客户恢复为可领取
        customer.pool_state = "available"

    in_pool = customer.pool_state == "available"
    customer.external_id = item.get("customerId") or customer.external_id
    customer.company = item.get("companyName") or customer.company or email
    customer.country = item.get("country") or customer.country or ""
    customer.contact = item.get("contactName") or customer.contact or ""
    customer.website = item.get("website") or customer.website or ""
    customer.phone = item.get("phone") or customer.phone or ""
    customer.linkedin = item.get("linkedin") or customer.linkedin or ""
    customer.industry_key = item.get("industryKey") or customer.industry_key or ""
    customer.industry = item.get("industryLabel") or customer.industry or ""
    customer.source = source or customer.source or ""
    customer.open_count = int(item.get("openCount") or 0)
    customer.click_count = int(item.get("clickCount") or 0)
    customer.last_interaction_at = item.get("lastInteractionAt") or customer.last_interaction_at
    if in_pool:
        if not customer.area_locked:
            customer.area = area or customer.area or UNASSIGNED_REGION
        customer.pushed_at = now
        customer.pool_batch = batch_id
    customer.content_hash = new_hash
    customer.updated_at = now
    return "created" if created else "updated"


def receive_batch(db: Session, payload: dict, source_ip: str = "") -> dict:
    if not isinstance(payload, dict):
        raise ValueError("请求体必须是 JSON 对象")
    batch_id = str(payload.get("batchId") or "").strip()
    if not batch_id:
        raise ValueError("缺少 batchId")
    if len(batch_id) > 80:
        raise ValueError("batchId 过长")
    customers = payload.get("customers")
    if not isinstance(customers, list):
        raise ValueError("customers 必须是数组")
    if len(customers) > MAX_PUSH_CUSTOMERS:
        raise ValueError(f"单批 customers 不能超过 {MAX_PUSH_CUSTOMERS} 条")

    mode = str(payload.get("mode") or payload.get("pushMode") or "incremental").strip().lower()
    if mode not in ("full", "incremental"):
        mode = "incremental"

    exists = db.get(PushBatch, batch_id)
    if exists:
        return {
            "ok": True,
            "batchId": batch_id,
            "received": 0,
            "duplicate": True,
            "message": "批次已处理，未重复入库",
            "stock": stock_by_region(db),
        }

    counts = {"created": 0, "updated": 0, "skipped": 0, "unchanged": 0}
    seen_emails: set[str] = set()
    for item in customers:
        if not isinstance(item, dict):
            counts["skipped"] += 1
            continue
        email = norm_email(item.get("email"))
        if email in seen_emails:
            counts["skipped"] += 1
            continue
        seen_emails.add(email)
        counts[_upsert(db, item, batch_id, mode)] += 1

    expired = 0
    if mode == "full":
        # Session 关闭了 autoflush，必须先落库再判断“本批次未出现”的客户
        db.flush()
        expired = (db.query(Customer)
                   .filter(Customer.pool_state == "available",
                           Customer.is_deleted.is_(False),
                           or_(Customer.pool_batch != batch_id,
                               Customer.pool_batch.is_(None)))
                   .update({Customer.pool_state: "expired"}, synchronize_session=False))

    total = payload.get("total")
    if not isinstance(total, int):
        total = len(customers)
    db.add(PushBatch(
        batch_id=batch_id,
        pushed_at=str(payload.get("pushedAt") or ""),
        push_mode=mode,
        threshold=int(payload.get("threshold") or 1),
        total=total,
        received=len(customers),
        created_count=counts["created"],
        updated_count=counts["updated"],
        skipped_count=counts["skipped"],
        expired_count=expired,
        unchanged_count=counts["unchanged"],
        source_ip=source_ip[:60],
        created_at=now_iso(),
    ))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return {
            "ok": True,
            "batchId": batch_id,
            "received": 0,
            "duplicate": True,
            "message": "批次已处理，未重复入库",
            "stock": stock_by_region(db),
        }
    return {
        "ok": True,
        "batchId": batch_id,
        "mode": mode,
        "received": len(customers),
        "created": counts["created"],
        "updated": counts["updated"],
        "skipped": counts["skipped"],
        "unchanged": counts["unchanged"],
        "expired": expired,
        "duplicate": False,
        "stock": stock_by_region(db),
    }


def status(db: Session) -> dict:
    total_batches = db.query(func.count(PushBatch.batch_id)).scalar() or 0
    last = db.query(PushBatch).order_by(PushBatch.created_at.desc()).limit(20).all()
    return {
        "receiveUrl": "/api/public/developable-customers",
        "totalBatches": total_batches,
        "totalReceived": db.query(func.coalesce(func.sum(PushBatch.received), 0)).scalar() or 0,
        "lastPushAt": last[0].pushed_at if last else "",
        "stock": stock_by_region(db),
        "batches": [{
            "batchId": b.batch_id,
            "pushedAt": b.pushed_at,
            "mode": b.push_mode,
            "total": b.total,
            "received": b.received,
            "created": b.created_count,
            "updated": b.updated_count,
            "skipped": b.skipped_count,
            "unchanged": b.unchanged_count,
            "expired": b.expired_count,
            "receivedAt": b.created_at,
            "sourceIp": b.source_ip,
        } for b in last],
    }
