from sqlalchemy import or_
from sqlalchemy.orm import Session

from .models import Customer, Opportunity, User
from .utils import days_since, now_iso


def team_member_ids(db: Session, team_id: int | None) -> list[int]:
    if not team_id:
        return []
    rows = db.query(User.id).filter(User.team_id == team_id, User.status == "active").all()
    return [r[0] for r in rows]


def can_view_customer(user: User, customer: Customer) -> bool:
    if customer.pool_state:
        return False
    if user.role == "admin":
        return True
    if customer.owner_id == user.id:
        return True
    if user.role == "leader" and customer.owner_id is None:
        return (customer.status == "unassigned" and customer.team_id is not None
                and customer.team_id == user.team_id)
    return False


def can_transfer(user: User, customer: Customer) -> bool:
    if user.role == "admin" or customer.is_deleted or customer.pool_state:
        return False
    if customer.status not in ("customer", "unassigned"):
        return False
    if customer.owner_id == user.id:
        return True
    if user.role == "leader" and customer.owner_id is None:
        return (customer.status == "unassigned" and customer.team_id is not None
                and customer.team_id == user.team_id)
    return False


def can_write_opportunity(user: User, opp: Opportunity) -> bool:
    if user.role not in ("leader", "member"):
        return False
    if opp.owner_id == user.id:
        return True
    # 已付款商机：业绩归原成交人，但卡片的操作（如修改成交时间）归客户现任负责人
    paid = opp.status == "won" or opp.stage == "客户付款"
    return bool(paid and opp.customer and opp.customer.owner_id == user.id)


def can_view_opportunity(user: User, opp: Opportunity) -> bool:
    if user.role == "admin":
        return True
    if opp.owner_id == user.id:
        return True
    paid = opp.status in ("won",) or opp.stage == "客户付款"
    # 已付款商机跟随客户归属：客户转交给现任后，现任可查看前任的成交卡（只读、不计分）
    if paid and opp.customer and opp.customer.owner_id == user.id:
        return True
    if user.role == "leader":
        owner = opp.owner
        if owner and owner.team_id and owner.team_id == user.team_id:
            return True
        cust_owner = opp.customer.owner if opp.customer else None
        return bool(paid and cust_owner and cust_owner.team_id == user.team_id)
    return False


def visible_customer_query(db: Session, user: User):
    # 可开发池客户只在管理员「可开发客户池」中维护，不混入业务客户列表
    q = db.query(Customer).filter(Customer.is_deleted.is_(False), Customer.pool_state == "")
    if user.role == "admin":
        return q
    if user.role == "leader":
        return q.filter(or_(
            Customer.owner_id == user.id,
            (Customer.owner_id.is_(None)) & (Customer.status == "unassigned") &
            (Customer.team_id == user.team_id),
        ))
    return q.filter(Customer.owner_id == user.id)


def active_opportunity(customer: Customer) -> Opportunity | None:
    rows = [o for o in customer.opportunities if o.status in ("opp", "won", "pool")]
    rows.sort(key=lambda o: o.id, reverse=True)
    return rows[0] if rows else None


def auto_pool_expired(db: Session) -> None:
    """成交周期超过 60 天自动进入丢单池（沿用 V3 口径）。"""
    changed = False
    rows = (db.query(Opportunity).join(Customer)
            .filter(Opportunity.status == "opp", Customer.is_deleted.is_(False)).all())
    for opp in rows:
        if days_since(opp.lifecycle_start) >= 60:
            now = now_iso()
            opp.status = "pool"
            opp.pool_reason = "成交周期 60 天结束，自动进入丢单池"
            opp.pool_at = now
            opp.updated_at = now
            opp.customer.status = "pool"
            opp.customer.updated_at = now
            db.add(_log(opp, "pool", "—", "成交周期 60 天结束，自动进入丢单池", opp.owner_id, now))
            changed = True
    if changed:
        db.commit()


def _log(opp, type_, stage, text, operator_id, at):
    from .models import OpportunityLog
    return OpportunityLog(opportunity_id=opp.id, type=type_, stage=stage, text=text,
                          operator_id=operator_id, at=at)
