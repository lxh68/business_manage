from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..access import (
    active_opportunity,
    can_transfer,
    can_view_customer,
    visible_customer_query,
)
from ..auth import current_user
from ..config import FINAL_STAGE, STAGES, TIERS
from ..database import get_db
from ..models import Customer, Opportunity, OpportunityLog, User
from ..schemas import BatchDispatchIn, CustomerCreateIn, CustomerUpdateIn, DispatchIn, TransferIn
from ..serializers import customer_full
from ..utils import audit, now_iso

router = APIRouter(prefix="/api/customers", tags=["customers"])


def _get_customer(db: Session, cid: int) -> Customer:
    customer = db.query(Customer).filter(Customer.id == cid, Customer.is_deleted.is_(False)).first()
    if not customer:
        raise HTTPException(status_code=404, detail="客户不存在")
    return customer


@router.get("")
def list_customers(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = (visible_customer_query(db, user)
            .filter(Customer.origin == "auto")
            .order_by(Customer.created_at.desc(), Customer.id.desc()).all())
    return [customer_full(c) for c in rows]


@router.get("/{cid}")
def get_customer(cid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    customer = _get_customer(db, cid)
    if not can_view_customer(user, customer):
        raise HTTPException(status_code=403, detail="无权查看该客户")
    return customer_full(customer)


def _can_edit_customer(user: User, customer: Customer) -> bool:
    if user.role == "admin":
        return False
    if customer.owner_id == user.id:
        return True
    return (user.role == "leader" and customer.owner_id is None
            and customer.status == "unassigned"
            and customer.team_id is not None and customer.team_id == user.team_id)


@router.put("/{cid}")
def update_customer(cid: int, body: CustomerUpdateIn, user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    customer = _get_customer(db, cid)
    if not _can_edit_customer(user, customer):
        raise HTTPException(status_code=403, detail="仅客户负责人或本组组长可编辑")
    before = f"{customer.company}"
    for field in ("company", "country", "industry", "contact", "email", "website",
                  "phone", "whatsapp", "linkedin", "source"):
        value = getattr(body, field)
        if value is not None:
            setattr(customer, field, value.strip())
    if body.custCode is not None:
        customer.fumeng_cust_code = body.custCode.strip()
    if body.custAddr is not None:
        customer.cust_addr = body.custAddr.strip()
    if not customer.company:
        raise HTTPException(status_code=400, detail="公司名称不能为空")
    customer.updated_at = now_iso()
    audit(db, user.username, "customer.update", customer.company, before, customer.company)
    db.commit()
    return customer_full(customer)


@router.post("")
def create_customer(body: CustomerCreateIn, user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    if user.role == "admin":
        raise HTTPException(status_code=403, detail="管理员为只读角色，不可创建客户")
    email = (body.email or "").strip().lower()
    if not email:
        raise HTTPException(status_code=400, detail="邮箱为必填项")
    if not body.company.strip():
        raise HTTPException(status_code=400, detail="公司名称不能为空")
    # 邮箱去重
    exists = db.query(Customer).filter(Customer.email == email, Customer.is_deleted.is_(False)).first()
    if exists:
        raise HTTPException(status_code=400, detail="该邮箱已存在客户档案")
    now = now_iso()
    team_id = user.team_id
    customer = Customer(
        company=body.company.strip(),
        country=body.country.strip(),
        area=body.area.strip(),
        industry=body.industry.strip(),
        contact=body.contact.strip(),
        email=email,
        website=body.website.strip(),
        phone=body.phone.strip(),
        owner_id=user.id,
        team_id=team_id,
        status="customer",
        source="手动录入",
        created_at=now,
        updated_at=now,
    )
    db.add(customer)
    db.commit()
    db.refresh(customer)
    audit(db, user.username, "customer.create", customer.company, "", f"邮箱 {email}")
    return customer_full(customer)


@router.delete("/{cid}")
def delete_customer(cid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    raise HTTPException(status_code=400, detail="客户由孚盟邮件/WhatsApp 自动识别，不允许删除；不再跟进请转入丢单池")


def _validate_dispatch(db: Session, user: User, customer: Customer, owner_username: str) -> User:
    if user.role != "leader":
        raise HTTPException(status_code=403, detail="仅组长可派发客户")
    if customer.owner_id is not None or customer.status != "unassigned":
        raise HTTPException(status_code=400, detail=f"客户「{customer.company}」已派发或已转入商机")
    owner = db.query(User).filter(User.username == (owner_username or "").strip().lower()).first()
    if not owner or owner.status != "active" or owner.role != "member":
        raise HTTPException(status_code=400, detail="请选择有效的组员")
    if user.team_id and owner.team_id != user.team_id:
        raise HTTPException(status_code=400, detail="只能派发给本组成员")
    return owner


@router.post("/{cid}/dispatch")
def dispatch(cid: int, body: DispatchIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    customer = _get_customer(db, cid)
    owner = _validate_dispatch(db, user, customer, body.ownerUsername)
    now = now_iso()
    customer.owner_id = owner.id
    customer.team_id = owner.team_id
    customer.status = "customer"
    customer.dispatched_at = now
    customer.dispatch_note = body.note or ""
    customer.updated_at = now
    audit(db, user.username, "customer.dispatch", customer.company, "", f"-> {owner.username}")
    db.commit()
    return customer_full(customer)


@router.post("/batch-dispatch")
def batch_dispatch(body: BatchDispatchIn, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    if user.role != "leader":
        raise HTTPException(status_code=403, detail="仅组长可派发客户")
    if not body.ids:
        raise HTTPException(status_code=400, detail="请选择客户")
    customers = [_get_customer(db, cid) for cid in body.ids]
    owner = None
    for customer in customers:
        owner = _validate_dispatch(db, user, customer, body.ownerUsername)
    now = now_iso()
    for customer in customers:
        customer.owner_id = owner.id
        customer.team_id = owner.team_id
        customer.status = "customer"
        customer.dispatched_at = now
        customer.dispatch_note = body.note or ""
        customer.updated_at = now
    audit(db, user.username, "customer.batch_dispatch", f"{len(customers)} customers", "",
          f"-> {owner.username}")
    db.commit()
    return {"ok": True, "count": len(customers), "ownerName": owner.name}


@router.post("/{cid}/transfer")
def transfer(cid: int, body: TransferIn, user: User = Depends(current_user),
             db: Session = Depends(get_db)):
    customer = _get_customer(db, cid)
    if not can_transfer(user, customer):
        raise HTTPException(status_code=403, detail="该客户当前不可转入商机")
    if not body.confirm:
        raise HTTPException(status_code=400, detail="请先确认 AI 分析结果并二次确认")
    if body.stage not in STAGES:
        raise HTTPException(status_code=400, detail="商机阶段不合法")
    if body.tier not in TIERS:
        raise HTTPException(status_code=400, detail="成交周期不合法")
    note = (body.oppNote or "").strip()
    if not note:
        raise HTTPException(status_code=400, detail="请填写商机说明")
    if active_opportunity(customer):
        raise HTTPException(status_code=400, detail="该客户已存在商机，请勿重复转入")

    now = now_iso()
    if customer.owner_id is None:
        customer.owner_id = user.id
        customer.team_id = user.team_id
        customer.dispatched_at = now
    needs_approval = False  # 审批流程已取消：所有角色直接生效
    won = body.stage == FINAL_STAGE
    # 老客户（有孚盟历史订单）评级统一为 A，仅新客户使用 A/B/C/D 评级
    rating = "A" if customer.customer_kind == "old" else (body.rating or "")
    opp = Opportunity(
        customer_id=customer.id,
        # 成员建单归自己；管理员/主管代建时默认归客户档案负责人
        owner_id=(user.id if user.role == "member" else (customer.owner_id or user.id)),
        stage=body.stage,
        tier=body.tier,
        status="won" if won else "opp",
        lifecycle_start=now,
        stage_at=now,
        opp_note=note,
        lifecycle_reason=body.lifecycleReason or "",
        match=body.match or 0,
        rating=rating,
        won_at=now if won else None,
        approval_status="pending" if needs_approval else "approved",
        created_at=now,
        updated_at=now,
    )
    db.add(opp)
    db.flush()
    customer.status = "pending" if needs_approval else opp.status
    customer.match = body.match or 0
    customer.rating = rating
    customer.updated_at = now
    action = "提交转入商机审批" if needs_approval else "转入商机"
    log_text = (f"{action} · 阶段：{body.stage} · 成交周期 {body.tier} 天 · "
                f"{body.lifecycleReason or '—'} · AI 评估：行业匹配度 {body.match or 0} / "
                f"{body.rating or '—'} 级 · 商机说明：{note}")
    db.add(OpportunityLog(opportunity_id=opp.id, type="transfer", stage=body.stage, text=log_text,
                          operator_id=user.id, at=now))
    audit(db, user.username, "opportunity.transfer", customer.company, "", log_text)
    db.commit()
    db.expire_all()
    return customer_full(customer)
