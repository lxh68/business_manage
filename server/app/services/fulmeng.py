"""可开发客户池：组长按本组区域领取，全库去重并补足数量。"""
import random
import threading

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import REGIONS, UNASSIGNED_REGION, normalize_regions
from ..models import Customer, User
from ..utils import now_iso
from . import dedupe

_claim_lock = threading.Lock()


def team_regions(db: Session, leader: User) -> list[str]:
    """本组有效区域：
    - 组长 region 含「全区域」→ 从 6 个普通区域随机选 3 个
    - 其他组长 → 组长区域优先，其后为组员区域；未分区不参与领取。
    区域支持逗号分隔多选（如「欧洲区,北美区」）。
    """
    leader_regions = normalize_regions(leader.region)
    if "全区域" in leader_regions:
        pool = list(REGIONS)  # 6 个普通区域
        pick_n = min(3, len(pool))
        return random.sample(pool, pick_n)

    out: list[str] = []
    for r in leader_regions:
        if r and r != UNASSIGNED_REGION and r != "全区域" and r not in out:
            out.append(r)

    if leader.team_id:
        members = db.query(User).filter(
            User.team_id == leader.team_id, User.status == "active", User.id != leader.id
        ).order_by(User.id).all()
        for u in members:
            for r in normalize_regions(u.region):
                if r and r != UNASSIGNED_REGION and r != "全区域" and r not in out:
                    out.append(r)
    return out


def stock_for_regions(db: Session, regions: list[str]) -> list[dict]:
    rows = (db.query(Customer.area, func.count(Customer.id))
            .filter(Customer.pool_state == "available", Customer.is_deleted.is_(False),
                    Customer.area.in_(regions))
            .group_by(Customer.area).all())
    counts = {area: count for area, count in rows}
    return [{"region": r, "available": counts.get(r, 0)} for r in regions]


def all_stock(db: Session) -> list[dict]:
    rows = (db.query(Customer.area, func.count(Customer.id))
            .filter(Customer.pool_state == "available", Customer.is_deleted.is_(False))
            .group_by(Customer.area).all())
    return [{"region": area or UNASSIGNED_REGION, "available": count} for area, count in rows]


def _taken_keys(db: Session) -> tuple[set[str], set[str], set[str]]:
    """已分配/已存在客户的去重键（不含可开发池中待领取的客户）。"""
    emails: set[str] = set()
    companies: set[str] = set()
    sites: set[str] = set()
    rows = (db.query(Customer.email, Customer.company, Customer.website)
            .filter(Customer.is_deleted.is_(False),
                    Customer.pool_state.in_(("", "duplicate"))).all())
    for email, company, website in rows:
        e, c, domains = dedupe.keys(email, company, website)
        if e:
            emails.add(e)
        if c:
            companies.add(c)
        for d in domains:
            sites.add(d)
    return emails, companies, sites


def claim(db: Session, leader: User, counts: dict[str, int]) -> dict:
    """按区域领取；遇到重复跳过并继续补足，返回领取与缺口。"""
    with _claim_lock:
        taken_emails, taken_companies, taken_sites = _taken_keys(db)
        claimed_emails: set[str] = set()
        claimed_companies: set[str] = set()
        claimed_sites: set[str] = set()
        now = now_iso()
        claimed_ids: list[int] = []
        detail: list[dict] = []

        for region, want in counts.items():
            want = max(0, int(want))
            got = 0
            duplicates = 0
            candidates = (db.query(Customer)
                          .filter(Customer.pool_state == "available",
                                  Customer.is_deleted.is_(False),
                                  Customer.area == region)
                          .order_by(Customer.id).all())
            for cand in candidates:
                if got >= want:
                    break
                email_key, company_key, domains = dedupe.keys(
                    cand.email, cand.company, cand.website)
                dup = (dedupe.is_duplicate(email_key, company_key, domains,
                                           taken_emails, taken_companies, taken_sites)
                       or dedupe.is_duplicate(email_key, company_key, domains,
                                              claimed_emails, claimed_companies, claimed_sites))
                if dup:
                    cand.pool_state = "duplicate"
                    cand.updated_at = now
                    duplicates += 1
                    continue
                cand.pool_state = ""
                cand.status = "unassigned"
                cand.owner_id = None
                cand.team_id = leader.team_id
                cand.claimed_at = now
                cand.claimed_team_id = leader.team_id
                cand.updated_at = now
                if email_key:
                    claimed_emails.add(email_key)
                if company_key:
                    claimed_companies.add(company_key)
                for d in domains:
                    claimed_sites.add(d)
                claimed_ids.append(cand.id)
                got += 1
            detail.append({
                "region": region,
                "requested": want,
                "claimed": got,
                "shortfall": max(0, want - got),
                "duplicates": duplicates,
            })

        db.commit()
        return {
            "ok": True,
            "claimed": len(claimed_ids),
            "ids": claimed_ids,
            "detail": detail,
            "stock": stock_for_regions(db, list(counts.keys())),
        }


def list_pool(db: Session, region: str = "", q: str = "", page: int = 1,
              page_size: int = 50) -> tuple[list[dict], int]:
    query = db.query(Customer).filter(Customer.pool_state == "available",
                                      Customer.is_deleted.is_(False))
    if region:
        query = query.filter(Customer.area == region)
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(Customer.company.like(like) | Customer.email.like(like))
    total = query.count()
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    rows = (query.order_by(Customer.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    return [{
        "id": c.id,
        "company": c.company or "",
        "email": c.email or "",
        "contact": c.contact or "",
        "country": c.country or "",
        "website": c.website or "",
        "phone": c.phone or "",
        "region": c.area or UNASSIGNED_REGION,
        "source": c.source or "",
        "pushedAt": c.pushed_at or "",
    } for c in rows], total
