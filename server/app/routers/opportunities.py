import json
import math
import threading
import time
import uuid
from datetime import date, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from ..access import (
    can_view_opportunity,
    can_write_opportunity,
    team_member_ids,
)
from ..auth import current_user
from ..config import EVIDENCE_DIR, FINAL_STAGE, MAX_EVIDENCE_MB, STAGES, TIERS
from ..database import SessionLocal, get_db
from ..models import (Customer, FumengOrderRef, FumengProduct, Opportunity,
                      OpportunityEvidence, OpportunityLog, User)
from ..schemas import (AdvanceIn, AmountIn, ApprovalIn, EvidenceNoteIn, LifecycleIn,
                       MergeOppIn, MergeUndoIn,
                       OpportunityCreateIn, OrderCreateIn, PaymentIn, PoolIn, ReopenIn,
                       StageCorrectIn, WonAtIn)
from ..serializers import (attribution_staff, customer_full, customer_payload,
                           evidence_payload, staff_at)
from ..services import (fumeng_mail, fumeng_openapi, opportunity_merge, quality_ai,
                        whatsapp)
from ..utils import audit, days_since, now_iso

router = APIRouter(prefix="/api/opportunities", tags=["opportunities"])
evidence_router = APIRouter(prefix="/api/evidence", tags=["evidence"])

ALLOWED_MIME = {"image/jpeg", "image/png", "image/webp", "image/gif", "image/svg+xml", "image/bmp"}


def _get_opp(db: Session, oid: int) -> Opportunity:
    opp = db.get(Opportunity, oid)
    if not opp or opp.customer.is_deleted:
        raise HTTPException(status_code=404, detail="商机不存在")
    return opp


def _write_access(user: User, opp: Opportunity):
    if user.role == "admin":
        raise HTTPException(status_code=403, detail="管理员为只读角色")
    if not can_write_opportunity(user, opp):
        raise HTTPException(status_code=403, detail="只能操作本人负责的商机")


def _add_log(db: Session, opp: Opportunity, type_: str, stage: str, text: str, user: User):
    db.add(OpportunityLog(opportunity_id=opp.id, type=type_, stage=stage, text=text,
                          operator_id=user.id, at=now_iso()))


@router.get("")
def list_opportunities(scope: str = "mine", stage: str = "", owner: str = "", status: str = "",
                       user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = (db.query(Opportunity).join(Customer)
         .filter(Customer.is_deleted.is_(False), Customer.origin == "auto"))
    # 已付款商机：客户已转交给现任时，现任列表要能看到前任的成交卡（只读、不计分）
    paid = or_(Opportunity.status == "won", Opportunity.stage == "客户付款")
    if user.role == "admin":
        pass
    elif user.role == "leader":
        if scope == "mine":
            q = q.filter(or_(Opportunity.owner_id == user.id,
                             and_(paid, Customer.owner_id == user.id)))
        else:
            ids = team_member_ids(db, user.team_id) or [user.id]
            q = q.filter(or_(Opportunity.owner_id.in_(ids),
                             and_(paid, Customer.owner_id.in_(ids))))
    else:
        q = q.filter(or_(Opportunity.owner_id == user.id,
                         and_(paid, Customer.owner_id == user.id)))
    if stage:
        q = q.filter(Opportunity.stage == stage)
    if status:
        q = q.filter(Opportunity.status == status)
    if owner:
        target = db.query(User).filter(User.username == owner.lower()).first()
        if target:
            q = q.filter(Opportunity.owner_id == target.id)
    # D 级（无商机）不进看板；数据库保留，评级回升后自动恢复
    q = q.filter(func.coalesce(Opportunity.rating, "") != "D")
    rows = q.order_by(Opportunity.updated_at.desc(), Opportunity.id.desc()).all()
    cache = {}

    def cur_staff_id(owner_user):
        if not owner_user:
            return None
        if owner_user.id not in cache:
            s = staff_at(db, owner_user.username, date.today().isoformat(), fallback_last=True)
            cache[owner_user.id] = s.id if s else None
        return cache[owner_user.id]

    return [customer_payload(o.customer, o, cur_staff_id(o.customer.owner)) for o in rows]


@router.get("/{oid}")
def get_opportunity(oid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    opp = _get_opp(db, oid)
    if not can_view_opportunity(user, opp):
        raise HTTPException(status_code=403, detail="无权查看该商机")
    cust_owner = opp.customer.owner
    staff = (staff_at(db, cust_owner.username, date.today().isoformat(), fallback_last=True)
             if cust_owner else None)
    return customer_payload(opp.customer, opp, staff.id if staff else None)


@router.get("/{oid}/quality-analysis")
def quality_analysis(oid: int, refresh: int = 0,
                     user: User = Depends(current_user), db: Session = Depends(get_db)):
    """管理员四维沟通质量分析：按当前阶段对应的流程分析（报价/PI/付款），不打分。"""
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="仅管理员可查看 AI 沟通质量分析")
    opp = _get_opp(db, oid)
    customer = opp.customer
    try:
        data = quality_ai.analyze(db, opp, customer, refresh=bool(refresh))
    except quality_ai.opportunity_ai.AIError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "opportunityId": opp.id,
        "company": customer.company,
        "owner": opp.owner.name if opp.owner else "",
        "stage": opp.stage,
        "flow": data.get("flow") or "",
        "flowLabel": data.get("flowLabel") or opp.stage,
        "available": bool(data.get("available")),
        "reason": data.get("reason") or "",
        "from": data.get("from") or "",
        "to": data.get("to") or "",
        "note": data.get("note") or "",
        "cached": bool(data.get("cached")),
        "generatedAt": data.get("generatedAt") or "",
        "scope": data.get("scope") or {},
        "dimensions": data.get("dimensions") or [],
        "conclusion": data.get("conclusion") or "",
        "priority": data.get("priority") or [],
    }


@router.get("/{oid}/whatsapp")
def opportunity_whatsapp(oid: int, number: str = "", user: User = Depends(current_user),
                         db: Session = Depends(get_db)):
    """商机监控 · WhatsApp 聊天内容：业务员与该客户的会话流水（客户在左、我方在右）。

    number 为空或 all 时展示该客户名下全部号码；传具体号码时只看该号码。
    """
    opp = _get_opp(db, oid)
    if not can_view_opportunity(user, opp):
        raise HTTPException(status_code=403, detail="无权查看该商机聊天记录")
    customer = opp.customer
    # 以客户档案负责人为准（商机负责人可能滞后于档案所属人）
    owner = customer.owner or opp.owner

    from ..services import customer_pipeline

    wa_list = customer_pipeline.wa_numbers(db, customer)
    numbers = {x["full"] or x["tail"] for x in wa_list}

    # 业务员名下我方 WhatsApp 账号：先组织架构，空则用消息里的账号显示名反查（如 Eric）
    accounts = whatsapp.owner_accounts(db, owner.fumeng_ct_id if owner else "")
    if not accounts and owner:
        accounts = whatsapp.accounts_by_english(db, owner.english_name or "")
    owner_label = _account_labels(db, accounts)
    if not numbers:
        return {"items": [], "count": 0, "ownerWa": accounts[0] if accounts else "",
                "ownerAccount": owner_label, "numbers": [], "waNumbers": [], "matchBy": "",
                "demo": False, "number": "",
                "hint": "该客户没有可匹配的 WhatsApp 号码（请先在客户档案维护 WhatsApp/手机号）"}

    from ..models import WaMessage

    tails = [x["tail"] for x in wa_list]
    wanted = whatsapp.digits(number)[-9:] if number and number not in ("all", "") else ""
    if wanted:
        tails = [wanted]
    conds = [WaMessage.cust_wa.like("%" + t) for t in tails]
    base = db.query(WaMessage).filter(or_(*conds))

    # 该号码下所有我方账号显示名（用于判断归属）
    all_accs = sorted({a for (a,) in base.with_entities(WaMessage.acc_name).distinct() if a})

    # 客户归属以孚盟档案负责人为准，WhatsApp 号为多人共用：按客户号码取全部往来消息，
    # 不再按负责人账号(contact_wa)过滤，避免共用号下同一客户的消息被漏掉。
    rows = base.order_by(WaMessage.msg_time.desc()).limit(600).all()
    rows.reverse()

    cust_id = str(customer.external_id or "").strip()
    match_by = "number"
    is_demo = bool(rows) and all(str(r.code).startswith("DEMO-") for r in rows)

    if not rows:
        _wa_kick_sync(db)

    items = [{
        "id": r.code,
        "side": "in" if r.receive_flag == 1 else "out",
        "name": (r.push_name or customer.contact or "客户") if r.receive_flag == 1
                else (owner.name if owner else "我方"),
        "account": r.acc_name or "",
        "time": datetime.fromtimestamp(r.msg_time / 1000).strftime("%Y-%m-%d %H:%M:%S")
                if r.msg_time else "",
        "type": r.msg_type or "",
        "text": r.content or "",
        "demo": str(r.code).startswith("DEMO-"),
    } for r in rows]
    hint = ""
    if not items and not accounts:
        hint = "负责人尚未绑定 WhatsApp 账号，请在「用户与权限」里为该业务员同步孚盟业务员ID"
    elif not items:
        hint = "该业务员与该客户暂无 WhatsApp 会话（同步中，稍后自动刷新）"
    elif len(all_accs) > 1:
        hint = (f"该客户号码在多个 WhatsApp 身份下有会话（{'、'.join(all_accs)}），已全部展示；"
                f"客户归属以孚盟档案负责人（{owner.name}）为准")
    return {"items": items, "count": len(items), "ownerWa": accounts[0] if accounts else "",
            "ownerAccount": owner_label, "ownerName": owner.name if owner else "",
            "numbers": sorted(numbers), "waNumbers": wa_list, "number": wanted,
            "hint": hint, "matchBy": match_by, "demo": is_demo}


_WA_SYNC_STATE = {"at": 0.0, "running": False}


def _account_labels(db: Session, accounts: list[str]) -> str:
    """取账号在会话里的显示名（只看该账号最近的消息，避免全表聚合）。"""
    from ..models import WaMessage

    if not accounts:
        return ""
    rows = (db.query(WaMessage.acc_name)
            .filter(WaMessage.contact_wa.in_(accounts), WaMessage.acc_name != "")
            .order_by(WaMessage.msg_time.desc()).limit(300).all())
    names = []
    for (name,) in rows:
        if name and name not in names:
            names.append(name)
    return ", ".join(names)


def _wa_kick_sync(db: Session) -> None:
    """打开卡片发现本地无会话时，后台补拉一次最近 24h（30 天历史由启动回补负责）。"""
    now = time.time()
    if _WA_SYNC_STATE["running"] or now - _WA_SYNC_STATE["at"] < 600:
        return
    _WA_SYNC_STATE.update({"at": now, "running": True})

    def run():
        session = SessionLocal()
        try:
            whatsapp.sync_recent(session, 24)
        except Exception:  # noqa: BLE001
            pass
        finally:
            session.close()
            _WA_SYNC_STATE["running"] = False

    threading.Thread(target=run, daemon=True).start()


@router.get("/{oid}/mails")
def opportunity_mails(oid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """商机监控 · 邮件内容：只返回客户回复的邮件（客户名称/邮箱/时间/完整正文）。"""
    opp = _get_opp(db, oid)
    if not can_view_opportunity(user, opp):
        raise HTTPException(status_code=403, detail="无权查看该商机邮件")
    data = fumeng_mail.mails_for(db, opp, opp.customer)
    return {
        "items": data["items"],
        "count": len(data["items"]),
        "error": data["error"],
        "mailbox": (opp.owner.email if opp.owner else "") or "",
    }


@router.post("")
def create_opportunity(body: OpportunityCreateIn, user: User = Depends(current_user),
                       db: Session = Depends(get_db)):
    if user.role == "admin":
        raise HTTPException(status_code=403, detail="管理员不能创建商机")
    if not body.confirm:
        raise HTTPException(status_code=400, detail="请先确认 AI 分析结果并二次确认")
    if body.stage not in STAGES:
        raise HTTPException(status_code=400, detail="初始阶段不合法")
    if body.tier not in TIERS:
        raise HTTPException(status_code=400, detail="成交周期不合法")
    note = (body.oppNote or "").strip()
    if not note:
        raise HTTPException(status_code=400, detail="请填写商机说明")

    now = now_iso()
    manual_customer = not body.customerId
    if body.customerId:
        customer = db.query(Customer).filter(Customer.id == body.customerId,
                                             Customer.is_deleted.is_(False)).first()
        if not customer:
            raise HTTPException(status_code=404, detail="客户不存在")
        if customer.owner_id != user.id or customer.status not in ("customer", "won"):
            raise HTTPException(status_code=400, detail="该客户当前不可创建商机")
        # 已成交客户允许再建新周期商机卡（旧成交卡保留，不覆盖）
        if any(o.status == "opp" for o in customer.opportunities):
            raise HTTPException(status_code=400, detail="该客户已有进行中的商机，请勿重复创建")
    else:
        company = (body.company or "").strip()
        if not company:
            raise HTTPException(status_code=400, detail="请填写公司名称")
        email = (body.email or "").strip().lower()
        if email:
            exists = db.query(Customer).filter(Customer.email == email,
                                               Customer.is_deleted.is_(False)).first()
            if exists:
                raise HTTPException(status_code=400, detail="该邮箱已存在客户档案，请从客户管理转入")
        customer = Customer(
            company=company,
            country=(body.country or "").strip(),
            industry=(body.industry or "").strip(),
            contact=(body.contact or "").strip(),
            email=email,
            website=(body.website or "").strip(),
            source=(body.source or "").strip(),
            owner_id=user.id,
            team_id=user.team_id,
            status="customer",
            created_at=now,
            dispatched_at=now,
            updated_at=now,
        )
        db.add(customer)
        db.flush()

    needs_approval = False  # 审批流程已取消：所有角色直接生效
    won = body.stage == FINAL_STAGE
    # 老客户（有孚盟历史订单）评级统一为 A，仅新客户使用 A/B/C/D 评级
    rating = "A" if customer.customer_kind == "old" else (body.rating or "")
    opp_owner_id = user.id if user.role == "member" else (customer.owner_id or user.id)
    opp_owner = db.get(User, opp_owner_id)
    st = attribution_staff(db, customer)
    opp = Opportunity(
        customer_id=customer.id,
        # 成员建单归自己；管理员/主管代建时默认归客户档案负责人
        owner_id=opp_owner_id,
        credit_staff_id=st.id if st else None,
        credit_since=date.today().isoformat(),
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
        customer_created=manual_customer,
        created_at=now,
        updated_at=now,
    )
    db.add(opp)
    db.flush()
    customer.status = "pending" if needs_approval else opp.status
    customer.match = body.match or 0
    customer.rating = rating
    customer.updated_at = now
    action = "提交新建商机审批" if needs_approval else "新建商机"
    log_text = (f"{action} · 阶段：{body.stage} · 成交周期 {body.tier} 天 · "
                f"AI 评估：行业匹配度 {body.match or 0} / {body.rating or '—'} 级 · 说明：{note}")
    _add_log(db, opp, "transfer", body.stage, log_text, user)
    audit(db, user.username, "opportunity.create", customer.company, "", log_text)
    db.commit()
    db.expire_all()
    return customer_full(customer)


def _approval_target(db: Session, oid: int, user: User) -> Opportunity:
    opp = _get_opp(db, oid)
    if user.role != "leader":
        raise HTTPException(status_code=403, detail="仅组长可审批商机")
    if opp.approval_status != "pending":
        raise HTTPException(status_code=400, detail="该商机不在待审批状态")
    owner = opp.owner
    if not owner or owner.team_id != user.team_id:
        raise HTTPException(status_code=403, detail="只能审批本组成员提交的商机")
    return opp


@router.post("/{oid}/approve")
def approve_opportunity(oid: int, body: ApprovalIn, user: User = Depends(current_user),
                        db: Session = Depends(get_db)):
    opp = _approval_target(db, oid, user)
    # 组员提交了孚盟订单草稿：组长点「通过」的这一刻才真正向孚盟下单
    if opp.order_payload and opp.fumeng_order_status == "pending":
        try:
            payload = json.loads(opp.order_payload)
        except ValueError:
            payload = None
        if payload:
            _submit_order(db, opp, opp.owner, payload, opp.pending_reason or "组长审批通过")
            db.commit()
            db.expire_all()
            return customer_full(opp.customer)
    now = now_iso()
    opp.approval_status = "approved"
    opp.approval_by = user.id
    opp.approval_at = now
    opp.approval_note = (body.note or "").strip()

    # 阶段推进审批：pending_stage 非空，说明是组员申请推进阶段
    if opp.pending_stage:
        next_stage = opp.pending_stage
        opp.stage = next_stage
        opp.stage_at = now
        opp.updated_at = now
        opp.pending_stage = ""
        opp.pending_reason = ""
        text = f"组长 {user.name} 审批通过，商机推进至「{next_stage}」"
        if opp.approval_note:
            text += f" · 备注：{opp.approval_note}"
        _add_log(db, opp, "approve", next_stage, text, user)
        # 如推进到最终阶段则成交
        if next_stage == FINAL_STAGE:
            opp.status = "won"
            opp.won_at = now
            opp.alert_closed = True
            opp.customer.status = "won"
            _add_log(db, opp, "won", next_stage, "客户付款完成，商机赢单", user)
        audit(db, user.username, "opportunity.approve_advance", opp.customer.company, "",
              f"推进至 {next_stage}")
    else:
        # 新建/转入商机审批通过：才开始成交周期计时
        opp.lifecycle_start = now
        opp.stage_at = now
        opp.updated_at = now
        opp.customer.status = opp.status
        opp.customer.updated_at = now
        text = f"组长 {user.name} 审批通过，商机转入「{opp.stage}」"
        if opp.approval_note:
            text += f" · 备注：{opp.approval_note}"
        _add_log(db, opp, "approve", opp.stage, text, user)
        audit(db, user.username, "opportunity.approve", opp.customer.company, "", text)
    db.commit()
    db.expire_all()
    return customer_full(opp.customer)


@router.post("/{oid}/reject")
def reject_opportunity(oid: int, body: ApprovalIn, user: User = Depends(current_user),
                       db: Session = Depends(get_db)):
    opp = _approval_target(db, oid, user)
    customer = opp.customer
    note = (body.note or "").strip()

    # 订单草稿驳回：保留商机与客户付款阶段，只清掉草稿
    if opp.order_payload and opp.fumeng_order_status == "pending":
        opp.approval_status = "approved"
        opp.order_payload = ""
        opp.fumeng_order_status = ""
        opp.pending_reason = ""
        opp.updated_at = now_iso()
        _add_log(db, opp, "reject", opp.stage,
                 f"组长 {user.name} 驳回了孚盟订单草稿" + (f" · 备注：{note}" if note else ""), user)
        audit(db, user.username, "opportunity.order_reject", customer.company, "", note or "驳回订单草稿")
        db.commit()
        return {"ok": True, "stageRejected": True}

    # 阶段推进审批驳回：保留商机、保留当前阶段，只清掉待推进标记
    if opp.pending_stage:
        opp.approval_status = "approved"
        opp.pending_stage = ""
        opp.pending_reason = ""
        opp.updated_at = now_iso()
        _add_log(db, opp, "reject", opp.stage,
                 f"组长 {user.name} 驳回阶段推进申请（原申请至「{opp.pending_stage}」后清除）"
                 + (f" · 备注：{note}" if note else ""), user)
        audit(db, user.username, "opportunity.reject_advance", customer.company, "",
              f"驳回推进至 {opp.pending_stage}" if opp.pending_stage else "驳回阶段推进")
        db.commit()
        return {"ok": True, "stageRejected": True}

    # 新建/转入商机审批驳回：按原逻辑
    customer_id = customer.id
    created_with_opp = bool(opp.customer_created)
    for ev in list(opp.evidence):
        try:
            (EVIDENCE_DIR / ev.path).unlink(missing_ok=True)
        except OSError:
            pass
    db.delete(opp)
    if created_with_opp:
        customer.is_deleted = True
    else:
        customer.status = "customer"
        customer.match = 0
        customer.rating = ""
    customer.updated_at = now_iso()
    audit(db, user.username, "opportunity.reject", customer.company, "", note or "审批驳回")
    db.commit()
    return {"ok": True, "customerId": customer_id, "customerRemoved": created_with_opp}


@router.post("/{oid}/evidence")
async def upload_evidence(oid: int, file: UploadFile = File(...), stage: str = Form(""),
                          user: User = Depends(current_user), db: Session = Depends(get_db)):
    opp = _get_opp(db, oid)
    _write_access(user, opp)
    if opp.status not in ("opp", "won"):
        raise HTTPException(status_code=400, detail="仅推进中或已成交的商机可上传证据")
    target_stage = (stage or opp.stage).strip()
    if target_stage != opp.stage:
        # 宽容处理：业务员上传的图片统一归档到商机当前阶段，避免因阶段传参不一致误报
        target_stage = opp.stage
    mime = (file.content_type or "").lower()
    if mime not in ALLOWED_MIME:
        raise HTTPException(status_code=400, detail="仅支持图片文件（jpg/png/webp/gif/svg/bmp）")

    limit = MAX_EVIDENCE_MB * 1024 * 1024
    content = await file.read(limit + 1)
    if len(content) > limit:
        raise HTTPException(status_code=400, detail=f"单张图片不能超过 {MAX_EVIDENCE_MB}MB")
    if not content:
        raise HTTPException(status_code=400, detail="文件为空")

    original = Path(file.filename or "evidence").name
    ext = Path(original).suffix.lower() or ".jpg"
    stored = f"{uuid.uuid4().hex}{ext}"
    folder = EVIDENCE_DIR / str(opp.id) / opp.stage
    folder.mkdir(parents=True, exist_ok=True)
    (folder / stored).write_bytes(content)

    now = now_iso()
    ev = OpportunityEvidence(
        opportunity_id=opp.id,
        stage=opp.stage,
        filename=original,
        stored_name=stored,
        path=f"{opp.id}/{opp.stage}/{stored}",
        mime=mime,
        size=len(content),
        uploader_id=user.id,
        at=now,
    )
    db.add(ev)
    opp.updated_at = now
    opp.customer.updated_at = now
    _add_log(db, opp, "evidence", opp.stage, f"上传「{opp.stage}」阶段证据：{original}", user)
    audit(db, user.username, "opportunity.evidence", opp.customer.company, "", original)
    db.commit()
    db.refresh(ev)
    return evidence_payload(ev)


@router.post("/{oid}/advance")
def advance(oid: int, body: AdvanceIn, user: User = Depends(current_user),
            db: Session = Depends(get_db)):
    opp = _get_opp(db, oid)
    _write_access(user, opp)
    if opp.status != "opp":
        raise HTTPException(status_code=400, detail="仅推进中的商机可进入下一阶段")
    reason = (body.reason or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="请填写进入下一阶段的原因")
    idx = STAGES.index(opp.stage) if opp.stage in STAGES else -1
    if idx < 0 or idx >= len(STAGES) - 1:
        raise HTTPException(status_code=400, detail="已进入最终阶段")

    next_stage = STAGES[idx + 1]
    now = now_iso()

    # 取消组长审批：所有角色直接推进（阶段推进已改为 AI 判定，此接口仅保留兼容）
    opp.stage = next_stage
    opp.stage_at = now
    opp.updated_at = now
    opp.customer.updated_at = now
    _add_log(db, opp, "advance", next_stage, f"进入下一阶段：{next_stage} · 原因：{reason}", user)
    if next_stage == FINAL_STAGE:
        opp.status = "won"
        opp.won_at = now
        opp.alert_closed = True
        opp.customer.status = "won"
        _add_log(db, opp, "won", next_stage, "客户付款完成，商机赢单", user)
    audit(db, user.username, "opportunity.advance", opp.customer.company, "", f"{opp.stage} <- {reason}")
    db.commit()
    db.expire_all()
    return customer_full(opp.customer)


@router.get("/{oid}/ai-note")
def ai_note(oid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """重新激活时由 AI 生成商机说明（返回后业务员可编辑）。"""
    opp = _get_opp(db, oid)
    if not can_view_opportunity(user, opp):
        raise HTTPException(status_code=403, detail="无权查看该商机")
    from ..services import automation, opportunity_ai

    customer = opp.customer
    messages = automation._wa_messages(db, customer, 0, 30)
    mails = fumeng_mail.mails_for_customer(cust_id=customer.external_id or "",
                                           email=customer.email or "", limit=3)
    try:
        result = opportunity_ai.detect({
            "company": customer.company or "", "country": customer.country or "",
            "industry": customer.industry or "", "email": customer.email or "",
            "whatsapp": customer.whatsapp or "", "contact": customer.contact or "",
            "archiveStatus": customer.archive_status or "pending",
            "custCode": customer.fumeng_cust_code or "",
        }, mails, messages)
    except opportunity_ai.AIError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"note": result.get("note") or result.get("reason") or "",
            "level": result.get("level") or "", "score": result.get("score") or 0}


@router.post("/{oid}/amount")
def set_amount(oid: int, body: AmountIn, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    """业务员填写商机金额（USD）：仅客户付款阶段可填，并记录填写时间。"""
    opp = _get_opp(db, oid)
    _write_access(user, opp)
    if opp.stage != FINAL_STAGE:
        raise HTTPException(status_code=400, detail="仅「客户付款」阶段的商机可填写商机金额")
    try:
        amount = float(body.amount or 0)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="商机金额必须是数字")
    if amount < 0:
        raise HTTPException(status_code=400, detail="商机金额不能为负数")
    if amount > 1_000_000_000:
        raise HTTPException(status_code=400, detail="商机金额过大，请检查")
    now = now_iso()
    opp.amount = round(amount, 2)
    opp.amount_at = now if amount > 0 else ""
    opp.updated_at = now
    opp.customer.updated_at = now
    audit(db, user.username, "opportunity.amount", opp.customer.company, "",
          f"商机金额：{opp.amount}")
    db.commit()
    return customer_full(opp.customer)


@router.post("/{oid}/won-at")
def set_won_at(oid: int, body: WonAtIn, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    """业务员人工修改成交时间（不得晚于今天），并写操作留痕。"""
    opp = _get_opp(db, oid)
    _write_access(user, opp)
    if not (opp.status == "won" or opp.stage == FINAL_STAGE):
        raise HTTPException(status_code=400, detail="仅「客户付款」阶段的商机可修改成交时间")
    raw = (body.wonAt or "").strip()
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=400, detail="成交时间格式不正确，应为 YYYY-MM-DD")
    day = dt.strftime("%Y-%m-%d")
    if day > date.today().isoformat():
        raise HTTPException(status_code=400, detail="成交时间不能晚于今天")
    old = opp.won_at or ""
    now = now_iso()
    opp.won_at = day if len(raw) <= 10 else dt.isoformat(timespec="seconds")
    opp.updated_at = now
    opp.customer.updated_at = now
    note = (body.reason or "").strip()
    text = f"人工修改成交时间：{old or '—'} → {opp.won_at}"
    if note:
        text += f"（原因：{note}）"
    db.add(OpportunityLog(opportunity_id=opp.id, type="manual", stage=opp.stage,
                          text=text, operator_id=user.id, at=now))
    audit(db, user.username, "opportunity.won_at", opp.customer.company, "", text)
    db.commit()
    return customer_full(opp.customer)


@router.post("/{oid}/merge")
def merge_opportunities(oid: int, body: MergeOppIn, user: User = Depends(current_user),
                        db: Session = Depends(get_db)):
    """业务员手动合并自己名下、同公司/同域名的多张商机卡（30 天内可撤销）。"""
    try:
        res = opportunity_merge.merge(db, user, oid, body.ids, body.reason or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    db.expire_all()
    opp = db.get(Opportunity, oid)
    return {"ok": True, "mergeId": res["mergeId"], "merged": res["merged"],
            "customer": customer_full(opp.customer)}


@router.get("/{oid}/merges")
def merge_history(oid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    opp = _get_opp(db, oid)
    if not can_view_opportunity(user, opp):
        raise HTTPException(status_code=403, detail="无权查看该商机")
    return {"merges": opportunity_merge.list_merges(db, opp)}


@router.post("/{oid}/merge/undo")
def undo_merge(oid: int, body: MergeUndoIn, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    try:
        opportunity_merge.undo(db, user, body.mergeId)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    db.expire_all()
    opp = db.get(Opportunity, oid)
    return {"ok": True, "customer": customer_full(opp.customer)}


@router.post("/{oid}/payment-status")
def set_payment_status(oid: int, body: PaymentIn, user: User = Depends(current_user),
                       db: Session = Depends(get_db)):
    """业务员确认付款状态：标记已付款会自动推进到「客户付款」。"""
    opp = _get_opp(db, oid)
    _write_access(user, opp)
    if opp.status == "pool":
        raise HTTPException(status_code=400, detail="丢单池中的商机不可修改付款状态")
    now = now_iso()
    reason = (body.reason or "").strip()
    if body.paid:
        if opp.payment_status != "paid":
            opp.payment_status = "paid"
            opp.payment_at = now
            opp.updated_at = now
            opp.customer.updated_at = now
            if opp.stage != FINAL_STAGE:
                opp.stage = FINAL_STAGE
                opp.stage_at = now
                opp.status = "won"
                opp.won_at = now
                opp.alert_closed = True
                opp.customer.status = "won"
                _add_log(db, opp, "payment", FINAL_STAGE,
                         f"业务员确认已付款，商机进入「客户付款」· 说明：{reason or '无'}", user)
                _add_log(db, opp, "won", FINAL_STAGE, "客户付款完成，商机赢单", user)
            else:
                _add_log(db, opp, "payment", FINAL_STAGE,
                         f"业务员确认已付款 · 说明：{reason or '无'}", user)
            audit(db, user.username, "opportunity.payment_paid", opp.customer.company, "", reason)
    else:
        if opp.stage == FINAL_STAGE or opp.status == "won":
            raise HTTPException(status_code=400,
                                detail="已进入客户付款阶段，如需退回请使用「修正阶段」")
        opp.payment_status = "unpaid"
        opp.payment_at = ""
        opp.updated_at = now
        opp.customer.updated_at = now
        _add_log(db, opp, "payment", opp.stage, "业务员标记为「未付款」", user)
    db.commit()
    db.expire_all()
    return customer_full(opp.customer)


@router.post("/{oid}/stage")
def correct_stage(oid: int, body: StageCorrectIn, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    """业务员人工修正阶段（AI 判错时）：填原因、留痕，并重置 AI 水位。"""
    opp = _get_opp(db, oid)
    _write_access(user, opp)
    stage = (body.stage or "").strip()
    if stage not in STAGES:
        raise HTTPException(status_code=400, detail="阶段不合法")
    reason = (body.reason or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="请填写修正原因")
    old = opp.stage
    if old == stage:
        return customer_full(opp.customer)
    now = now_iso()
    opp.stage = stage
    opp.stage_at = now
    opp.manual_stage_at = now  # 人工修正后 4 天内 AI 不自动改回
    opp.updated_at = now
    opp.customer.updated_at = now
    if opp.status == "won" and stage != FINAL_STAGE:
        opp.status = "opp"
        opp.won_at = None
        opp.customer.status = "opp"
        opp.payment_status = "unpaid"
        opp.payment_at = ""
    elif stage == FINAL_STAGE and opp.status != "won":
        opp.status = "won"
        opp.won_at = now
        opp.alert_closed = True
        opp.customer.status = "won"
        opp.payment_status = "paid"
        opp.payment_at = now
    _add_log(db, opp, "stage_correct", stage,
             f"人工修正阶段：{old} → {stage} · 原因：{reason}", user)
    audit(db, user.username, "opportunity.stage_correct", opp.customer.company,
          old, f"{stage} ({reason})")
    from ..models import AiWatermark

    wm = db.get(AiWatermark, opp.customer_id)
    if wm is None:
        wm = AiWatermark(customer_id=opp.customer_id, last_wa_time=0, last_mail_time=0,
                         updated_at=now)
        db.add(wm)
    wm.last_wa_time = int(time.time() * 1000)
    wm.updated_at = now
    db.commit()
    db.expire_all()
    return customer_full(opp.customer)


@router.post("/{oid}/lifecycle")
def set_lifecycle(oid: int, body: LifecycleIn, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    """业务员可修改成交周期，每个商机最多修改 4 次。"""
    opp = _get_opp(db, oid)
    _write_access(user, opp)
    if opp.status not in ("opp", "won"):
        raise HTTPException(status_code=400, detail="丢单池中的商机不可修改成交周期")
    changes = max(int(opp.lifecycle_changes or 0), 1 if opp.lifecycle_modified else 0)
    if changes >= 4:
        raise HTTPException(status_code=400, detail="该商机的成交周期已修改 4 次，不能再修改")
    if int(body.tier) not in TIERS:
        raise HTTPException(status_code=400, detail="成交周期不合法")
    old = opp.tier
    if int(body.tier) == old:
        raise HTTPException(status_code=400, detail="新的成交周期与当前相同")
    opp.tier = int(body.tier)
    opp.lifecycle_modified = True
    opp.lifecycle_changes = changes + 1
    opp.updated_at = now_iso()
    _add_log(db, opp, "lifecycle", opp.stage,
             f"成交周期 {old} 天 → {body.tier} 天（第 {changes + 1}/4 次）"
             f" · 原因：{body.reason or '业务员调整'}", user)
    audit(db, user.username, "opportunity.lifecycle", opp.customer.company,
          str(old), str(body.tier))
    db.commit()
    db.expire_all()
    return customer_full(opp.customer)


@router.post("/{oid}/order")
def create_order(oid: int, body: OrderCreateIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    """客户付款阶段登记孚盟订单：直接调用孚盟「新增销售订单」接口。"""
    opp = _get_opp(db, oid)
    _write_access(user, opp)
    if opp.stage != "客户付款":
        raise HTTPException(status_code=400, detail="仅「客户付款」阶段的商机可登记孚盟订单")
    reason = (body.reason or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="请填写登记订单的原因")

    payload = _order_payload(opp, user, body, db)
    result = _submit_order(db, opp, user, payload, reason)
    db.commit()
    db.expire_all()
    return {"ok": True, "pending": False, "order": result}


def _order_payload(opp: Opportunity, user: User, body: OrderCreateIn,
                   db: Session | None = None) -> dict:
    customer, owner = opp.customer, opp.owner
    src = dict(body.bill or {})
    # 客户ID：允许表单里重新选择孚盟客户；未选时用商机关联的客户档案
    cust_id = str(src.get("custId") or "").strip() or (customer.external_id or "").strip()
    if not cust_id or cust_id.startswith("ai:"):
        raise HTTPException(status_code=400,
                            detail="请先选择孚盟客户（客户名称），该客户还没有孚盟客户档案")
    if not owner or not owner.fumeng_ct_id or not owner.fumeng_dept_key:
        raise HTTPException(status_code=400,
                            detail=f"业务员「{owner.name if owner else '—'}」尚未绑定孚盟账号，请管理员在用户与权限里点「同步孚盟业务员ID」")
    if not body.items:
        raise HTTPException(status_code=400, detail="请至少填写一行商品明细")
    for idx, it in enumerate(body.items, 1):
        if not it.spuId and not it.spuCode:
            raise HTTPException(status_code=400, detail=f"第 {idx} 行缺少商品")
        if not it.saleQty or it.saleQty <= 0:
            raise HTTPException(status_code=400, detail=f"第 {idx} 行数量必须大于 0")
        if it.salePrice is None or it.salePrice < 0:
            raise HTTPException(status_code=400, detail=f"第 {idx} 行单价不合法")

    ts = now_iso().replace("-", "").replace(":", "").replace("T", "").replace("Z", "")
    third_party = f"KULON-{opp.id}-{ts[:14]}"
    bill = {
        "billCode": f"KL-{opp.id}-{ts[:12]}",
        "custId": cust_id,
        "custName": customer.company or "",
        "ownerCtId": owner.fumeng_ct_id,
        "ownerDeptKey": owner.fumeng_dept_key,
        "saleCtId": owner.fumeng_ct_id,
        "custOwner": owner.fumeng_ct_id,
        "thirdPartyId": third_party,
        "billTitle": (src.get("billTitle") or "").strip(),
        "custOrderCode": (src.get("custOrderCode") or "").strip(),
        "orderDate": (src.get("orderDate") or "").strip(),
        "deliveryDate": (src.get("deliveryDate") or "").strip(),
        "cur": (src.get("cur") or "USD").strip(),
        "remarks": (src.get("remarks") or "").strip(),
    }
    for key in ("tradeMode", "transMode", "payTerms", "startPort", "arrivePort",
                "ownerCtId", "ownerDeptKey", "saleCtId", "custOwner"):
        val = str(bill.get(key) or src.get(key) or "").strip()
        if val.isdigit():
            bill[key] = int(val)
    for key in ("orderDate", "deliveryDate"):
        if bill[key] and len(bill[key]) <= 10:
            bill[key] = bill[key] + " 00:00:00"
    if not bill["orderDate"]:
        raise HTTPException(status_code=400, detail="请填写合同日期")
    if not bill["deliveryDate"]:
        raise HTTPException(status_code=400, detail="请填写约定交货时间")

    # 孚盟单据必填的派生字段：约定交货时间=customstr8；客户名称/客户代码/国家必须由调用方补齐
    try:
        archive = fumeng_openapi.customer_profile(cust_id)
        defaults = fumeng_openapi.order_field_defaults(cust_id, owner.fumeng_ct_id)
    except fumeng_openapi.FumengError:
        archive, defaults = {}, {}
    cust_name = (src.get("custName") or "").strip() or archive.get("custName") or customer.company or ""
    cust_code = (src.get("custCode") or "").strip() or archive.get("custCode") or ""
    country_raw = str(src.get("countryid") or "").strip() or str(archive.get("countryId") or "")
    if cust_name:
        bill["custName"] = cust_name
    if cust_code:
        bill["custCode"] = cust_code
        bill["customstr2"] = cust_code
    if country_raw.isdigit() and int(country_raw) > 0:
        bill["countryid"] = int(country_raw)
    if archive.get("contId"):
        bill["contid"] = archive["contId"]
    if archive.get("custAddr"):
        bill["custAddr"] = archive["custAddr"]
    if archive.get("mailAddress"):
        bill["mailAddress"] = archive["mailAddress"]
    if archive.get("custShortName"):
        bill["customstr5"] = archive["custShortName"]
    if str(archive.get("ownerCtId") or "").isdigit():
        bill["custOwner"] = int(archive["ownerCtId"])
    bill.update({k: v for k, v in defaults.items() if v})
    # 业务主体公司 + 汇率：从最近订单带出（本账套固定为「杭州科龙电子有限公司」）
    try:
        for row in fumeng_openapi.recent_orders():
            export_company = str(row.get("exportCompany") or "").strip()
            if export_company:
                bill["exportCompany"] = export_company
                break
    except fumeng_openapi.FumengError:
        pass
    try:
        rates = fumeng_openapi.exchange_rates()
    except fumeng_openapi.FumengError:
        rates = {}
    if rates:
        bill.update(rates)
    for rate_key in ("usdExRate", "cnyExRate"):
        val = str(src.get(rate_key) or "").strip()
        if val:
            try:
                bill[rate_key] = float(val)
            except ValueError:
                pass
    bill["customstr8"] = bill["deliveryDate"][:10]
    if not bill.get("customstr5"):
        # 新客户没有历史订单可反查简码时，用公司名首字母兜底
        initials = "".join(w[0] for w in (customer.company or "").split() if w[:1].isalnum())
        bill["customstr5"] = (initials[:3] or (customer.company or "CUS")[:3]).upper()
    if not bill.get("customstr1"):
        raise HTTPException(status_code=400,
                            detail=f"业务员「{owner.name}」在孚盟还没有历史订单，取不到员工编号，暂时无法自动下单")
    if not bill.get("custCode"):
        raise HTTPException(status_code=400,
                            detail="客户代码为空：该客户在孚盟没有客户档案，请在表单中填写「客户代码」")
    if not bill.get("countryid"):
        raise HTTPException(status_code=400, detail="国家为空：请在表单中选择「国家」")

    items = []
    for it in body.items:
        row = {
            "spuId": int(it.spuId) if str(it.spuId).isdigit() else it.spuId,
            "spuCode": it.spuCode.strip(),
            "spuName": it.spuName.strip(),
            "spuSpec": it.spuSpec.strip(),
            "saleQty": it.saleQty,
            "salePrice": it.salePrice,
        }
        row["unit"] = int(it.unit) if str(it.unit).isdigit() else 17
        # 产品品牌：孚盟明细必填的自定义字段 customint1，未选默认 1（明纬）
        row["customint1"] = int(it.brandId) if str(it.brandId).isdigit() else 1
        if it.remarks.strip():
            row["remarks"] = it.remarks.strip()[:200]
        # 商品行展示字段（HS Code / 毛净重 / 体积 / 箱数 / 图片 / 中英文名）从商品档案带出
        raw = {}
        if db is not None:
            prod = db.get(FumengProduct, str(it.spuId))
            if prod and prod.raw:
                try:
                    raw = json.loads(prod.raw)
                except ValueError:
                    raw = {}
        for src_key, dst_key in (("hsCode", "hsCode"), ("hsName", "hsName"),
                                 ("enHsName", "enHsName"), ("ciqCode", "ciqCode"),
                                 ("enSpuName", "enSpuName"), ("imagesId", "imagesId"),
                                 ("category", "category"), ("spuSpec", "spuSpec"),
                                 # 界面「产品名称」列绑定的是明细自定义字段 customstr1（如“开关电源”）
                                 ("customstr1", "customstr1"),
                                 ("customdecimal1", "customdecimal1"),   # 单个体积
                                 ("customdecimal2", "customdecimal2")):  # 单个毛重
            val = raw.get(src_key)
            if val not in (None, ""):
                row[dst_key] = val
        qty = float(it.saleQty or 0)
        row["totAmt"] = round(qty * float(it.salePrice or 0), 2)
        # 箱规/重量：界面上可编辑，前端传了就用前端的，否则用商品档案
        unit_gw = float(it.unitGW or raw.get("unitGW") or 0)
        unit_nw = float(raw.get("unitNW") or 0)
        unit_vol = float(it.unitVol or raw.get("unitVol") or 0)
        unit_qty = float(it.unitQty or raw.get("unitQty") or 0)
        box_qty = 0
        if it.boxQty and it.boxQty > 0:
            box_qty = int(it.boxQty)
            row["boxQty"] = box_qty
            if unit_qty:
                row["unitQty"] = unit_qty
        elif unit_qty and qty:
            row["unitQty"] = unit_qty
            # 箱数 = 数量 ÷ 单箱数量，向上取整（避免出现 0 箱）
            box_qty = int(math.ceil(qty / unit_qty))
            row["boxQty"] = box_qty
        # 毛净重/体积按「每箱 × 箱数」计算（与孚盟界面口径一致）
        base_qty = box_qty or qty
        if unit_gw:
            row["unitGW"] = unit_gw
            row["GW"] = round(unit_gw * base_qty, 3)
        if unit_nw:
            row["unitNW"] = unit_nw
            row["NW"] = round(unit_nw * base_qty, 3)
        if unit_vol:
            row["unitVol"] = unit_vol
            row["volume"] = round(unit_vol * base_qty, 4)
        # 单个毛重 / 单个体积（可编辑，缺省按单箱值 ÷ 单箱数量推算）
        gross_per = float(it.grossPer or 0) or (unit_gw / unit_qty if unit_qty else 0)
        volume_per = float(it.volumePer or 0) or (unit_vol / unit_qty if unit_qty else 0)
        if gross_per:
            row["customdecimal2"] = round(gross_per, 3)
        if volume_per:
            row["customdecimal1"] = round(volume_per, 6)
        items.append(row)
    # 表头合计：必须与明细一致，否则孚盟报「统计异常」
    bill["qtyAmt"] = round(sum(float(r.get("saleQty") or 0) for r in items), 2)
    bill["totProdAmt"] = round(sum(float(r.get("totAmt") or 0) for r in items), 2)
    bill["totOrderAmt"] = bill["totProdAmt"]
    bill["totGw"] = round(sum(float(r.get("GW") or 0) for r in items), 3)
    bill["totNw"] = round(sum(float(r.get("NW") or 0) for r in items), 3)
    bill["totVol"] = round(sum(float(r.get("volume") or 0) for r in items), 4)
    bill["totBoxQty"] = sum(int(r.get("boxQty") or 0) for r in items)
    return {"bill": bill, "items": items, "reason": (body.reason or "").strip()}


def _submit_order(db: Session, opp: Opportunity, user: User, payload: dict, reason: str) -> dict:
    """真正调用孚盟下单；成功才推进阶段，失败保留在客户付款并回报错误。"""
    now = now_iso()
    try:
        created = fumeng_openapi.create_order(payload["bill"], payload["items"])
    except fumeng_openapi.FumengError as exc:
        opp.fumeng_order_status = "failed"
        opp.updated_at = now
        _add_log(db, opp, "order_failed", opp.stage, f"孚盟下单失败：{exc}", user)
        db.commit()
        raise HTTPException(status_code=400, detail=f"孚盟下单失败：{exc}")

    bill_code = ""
    master_key = str(created.get("keyId") or created.get("key_id") or "")
    snap = None
    if master_key:
        try:
            snap = fumeng_openapi.order_snapshot(master_key=master_key)
            bill_code = str((snap or {}).get("billCode") or "").strip()
        except fumeng_openapi.FumengError:
            snap = None
    opp.fumeng_bill_code = bill_code[:80]
    opp.fumeng_master_key = master_key[:80]
    opp.fumeng_order_at = now
    opp.fumeng_order_status = "success"
    opp.order_payload = json.dumps(payload, ensure_ascii=False)
    opp.stage = FINAL_STAGE
    opp.stage_at = now
    opp.status = "won"
    opp.won_at = now
    opp.alert_closed = True
    opp.payment_status = "paid"
    opp.payment_at = now
    opp.approval_status = "approved"
    opp.pending_stage = ""
    opp.pending_reason = ""
    opp.updated_at = now
    opp.customer.status = "won"
    opp.customer.updated_at = now
    _add_log(db, opp, "order", FINAL_STAGE,
             f"客户付款阶段已登记孚盟订单：{bill_code or master_key} · 原因：{reason}", user)
    _add_log(db, opp, "won", FINAL_STAGE, "客户付款完成，商机赢单", user)
    audit(db, user.username, "opportunity.order", opp.customer.company, "",
          f"billCode={bill_code}")
    db.flush()

    # 抓一张订单快照，方便「孚盟订单」视图直接展示
    if snap:
        opp.fumeng_order_json = json.dumps(snap, ensure_ascii=False)
    else:
        try:
            snap = fumeng_openapi.order_snapshot(bill_code=bill_code, master_key=master_key)
            opp.fumeng_order_json = json.dumps(snap, ensure_ascii=False)
        except fumeng_openapi.FumengError:
            pass
    return {"billCode": bill_code, "masterKey": master_key}


@router.get("/{oid}/fumeng-order")
def get_fumeng_order(oid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    opp = _get_opp(db, oid)
    if not can_view_opportunity(user, opp):
        raise HTTPException(status_code=403, detail="无权查看该商机订单")
    if opp.fumeng_order_json:
        try:
            cached = json.loads(opp.fumeng_order_json)
        except ValueError:
            cached = None
        # 旧快照没有新字段（产品名称/品牌/HS/毛重等）时自动重新拉取
        items = (cached or {}).get("items") or []
        if cached and (not items or "productName" in items[0]):
            return {"status": opp.fumeng_order_status, "snapshot": cached}
    if opp.fumeng_bill_code or opp.fumeng_master_key:
        snap = _refresh_snapshot(db, opp)
        return {"status": opp.fumeng_order_status, "snapshot": snap}
    # 业务员直接在孚盟建单、没走本系统登记：客户付款阶段回退取该客户在孚盟的最新一笔订单
    if opp.stage == FINAL_STAGE or opp.status == "won":
        bill = _latest_order_bill(db, opp.customer)
        if bill:
            try:
                snap = fumeng_openapi.order_snapshot(bill_code=bill)
            except fumeng_openapi.FumengError:
                snap = None
            return {"status": "fumeng", "snapshot": snap, "source": "fumeng_index"}
    return {"status": "", "snapshot": None}


@router.post("/{oid}/fumeng-order/refresh")
def refresh_fumeng_order(oid: int, user: User = Depends(current_user),
                         db: Session = Depends(get_db)):
    opp = _get_opp(db, oid)
    if not can_view_opportunity(user, opp):
        raise HTTPException(status_code=403, detail="无权查看该商机订单")
    snap = _refresh_snapshot(db, opp)
    return {"status": opp.fumeng_order_status, "snapshot": snap}


@router.get("/{oid}/history-orders")
def history_orders(oid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """客户历史订单：有订单=老客户，无订单=新客户（数据来自本地孚盟订单索引）。"""
    opp = _get_opp(db, oid)
    if not can_view_opportunity(user, opp):
        raise HTTPException(status_code=403, detail="无权查看该客户历史订单")
    c = opp.customer
    conds = []
    if c.external_id:
        conds.append(FumengOrderRef.cust_id == str(c.external_id))
    if c.fumeng_cust_code:
        conds.append(FumengOrderRef.cust_code == c.fumeng_cust_code)
    base = None
    if conds:
        base = db.query(FumengOrderRef).filter(or_(*conds), FumengOrderRef.is_ignored.is_(False))
        total = base.count()
    else:
        total = 0
    if not total and c.company:
        base = db.query(FumengOrderRef).filter(
            func.lower(FumengOrderRef.cust_name) == c.company.strip().lower(),
            FumengOrderRef.is_ignored.is_(False))
        total = base.count()
    rows = base.order_by(FumengOrderRef.order_date.desc()).limit(50).all() if base else []
    kind = "old" if total else "new"
    if c.customer_kind != kind:
        c.customer_kind = kind
        db.commit()
    return {
        "kind": kind,
        "total": total,
        "orders": [{
            "billCode": r.bill_code,
            "orderDate": (r.order_date or "")[:10],
            "amount": r.amount or "",
            "goods": (r.goods_desc or "")[:120],
        } for r in rows],
    }


@router.get("/{oid}/actions")
def opportunity_actions(oid: int, user: User = Depends(current_user),
                        db: Session = Depends(get_db)):
    """KulonTool 报价 / PI 动作核对：该客户是否已有对应动作、依据与阶段提示。"""
    from ..services import pi_actions

    opp = _get_opp(db, oid)
    if not can_view_opportunity(user, opp):
        raise HTTPException(status_code=403, detail="无权查看该商机动作记录")
    c = opp.customer
    code = (c.fumeng_cust_code or "").strip()
    name = c.company or ""

    def pack(module: str):
        row, how = pi_actions.find_action(db, module, code, name)
        if not row:
            return None
        return {"docNo": row.doc_no or "", "date": (row.created_at or "")[:10],
                "employee": row.employee_name or "", "amount": row.total_amount or 0,
                "currency": row.currency or "", "match": how}

    quote, pi = pack("quotation"), pack("pi")
    idx = STAGES.index(opp.stage) if opp.stage in STAGES else -1
    advice, warn = "", ""
    if pi and idx < STAGES.index("PI制作"):
        advice = "查到 PI 记录，可推进到「PI制作」"
    elif quote and idx < STAGES.index("报价方案"):
        advice = "查到报价记录，可推进到「报价方案」"
    if idx >= STAGES.index("报价方案") and not quote:
        warn = f"当前阶段为「{opp.stage}」，但 KulonTool 未查到报价记录（可能是人工修正或聊天关键词判定）"
    if idx >= STAGES.index("PI制作") and not pi:
        warn = f"当前阶段为「{opp.stage}」，但 KulonTool 未查到 PI 记录（可能是人工修正或聊天关键词判定）"
    return {"custCode": code, "quote": quote, "pi": pi, "advice": advice, "warn": warn}


def _latest_order_bill(db: Session, customer: Customer) -> str:
    """取客户在孚盟订单索引里的最新订单号（兼容业务员直接在孚盟建单的情况）。"""
    conds = []
    if customer.external_id:
        conds.append(FumengOrderRef.cust_id == str(customer.external_id))
    if customer.fumeng_cust_code:
        conds.append(FumengOrderRef.cust_code == customer.fumeng_cust_code)
    if conds:
        row = (db.query(FumengOrderRef)
               .filter(or_(*conds), FumengOrderRef.is_ignored.is_(False))
               .order_by(FumengOrderRef.order_date.desc()).first())
        if row and row.bill_code:
            return row.bill_code
    if customer.company:
        row = (db.query(FumengOrderRef)
               .filter(func.lower(FumengOrderRef.cust_name) == customer.company.strip().lower(),
                       FumengOrderRef.is_ignored.is_(False))
               .order_by(FumengOrderRef.order_date.desc()).first())
        if row and row.bill_code:
            return row.bill_code
    return ""


def _refresh_snapshot(db: Session, opp: Opportunity) -> dict:
    bill_code = opp.fumeng_bill_code or ""
    master_key = opp.fumeng_master_key or ""
    registered = bool(bill_code or master_key)
    if not registered:
        # 未登记：仅客户付款阶段按客户在孚盟的最新订单刷新
        if opp.stage != FINAL_STAGE and opp.status != "won":
            raise HTTPException(status_code=400, detail="仅客户付款阶段可读取孚盟最新订单")
        bill_code = _latest_order_bill(db, opp.customer)
        if not bill_code:
            raise HTTPException(status_code=400, detail="该客户在孚盟暂无可读取的销售订单")
    try:
        snap = fumeng_openapi.order_snapshot(bill_code=bill_code, master_key=master_key)
    except fumeng_openapi.FumengError as exc:
        raise HTTPException(status_code=400, detail=f"从孚盟读取订单失败：{exc}")
    if registered:
        opp.fumeng_order_json = json.dumps(snap, ensure_ascii=False)
        db.commit()
    return snap


@router.post("/{oid}/pool")
def to_pool(oid: int, body: PoolIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    opp = _get_opp(db, oid)
    _write_access(user, opp)
    if opp.status != "opp":
        raise HTTPException(status_code=400, detail="仅推进中的商机可转入丢单池")
    reason = (body.reason or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="请填写转入维护原因")
    now = now_iso()
    opp.status = "pool"
    opp.stage = ""
    opp.pool_reason = reason
    opp.pool_at = now
    opp.alert_closed = True
    opp.updated_at = now
    opp.customer.status = "pool"
    opp.customer.updated_at = now
    _add_log(db, opp, "pool", "—", f"转入丢单池 · 原因：{reason}", user)
    audit(db, user.username, "opportunity.pool", opp.customer.company, "", reason)
    db.commit()
    db.expire_all()
    return customer_full(opp.customer)


@router.post("/{oid}/reopen")
def reopen(oid: int, body: ReopenIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    opp = _get_opp(db, oid)
    _write_access(user, opp)
    # 丢单池商机 + 逾期（推进中且超过成交周期）商机都允许重新激活
    is_pool = opp.status == "pool"
    is_overdue_opp = (opp.status == "opp" and opp.tier > 0
                      and days_since(opp.lifecycle_start) > opp.tier)
    if not (is_pool or is_overdue_opp):
        raise HTTPException(status_code=400, detail="仅丢单池或逾期商机可重新激活")
    if body.tier not in TIERS:
        raise HTTPException(status_code=400, detail="成交周期不合法")
    target_stage = (body.stage or "需求讨论").strip()
    if target_stage not in STAGES:
        raise HTTPException(status_code=400, detail="阶段不合法")

    for ev in list(opp.evidence):
        path = EVIDENCE_DIR / ev.path
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    opp.evidence.clear()
    opp.logs.clear()

    now = now_iso()
    opp.status = "opp"
    opp.stage = target_stage
    opp.tier = body.tier
    opp.lifecycle_start = now
    opp.stage_at = now
    opp.opp_note = (body.oppNote or "").strip()
    opp.lifecycle_reason = body.lifecycleReason or ""
    opp.pool_reason = ""
    opp.pool_at = None
    opp.won_at = None
    opp.match = 0
    opp.rating = ""
    opp.alert_closed = False
    opp.updated_at = now
    opp.customer.status = "opp"
    opp.customer.match = 0
    opp.customer.rating = ""
    opp.customer.updated_at = now
    db.flush()
    _add_log(db, opp, "reopen", target_stage,
             f"从丢单池重新激活，进入{target_stage}，成交周期 {body.tier} 天", user)
    audit(db, user.username, "opportunity.reopen", opp.customer.company, "", f"stage={target_stage} tier={body.tier}")
    db.commit()
    db.expire_all()
    return customer_full(opp.customer)


@router.post("/{oid}/alert-close")
def close_alert(oid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    opp = _get_opp(db, oid)
    _write_access(user, opp)
    opp.alert_closed = True
    opp.updated_at = now_iso()
    db.commit()
    db.expire_all()
    return customer_full(opp.customer)


@router.delete("/{oid}")
def delete_opportunity(oid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    opp = _get_opp(db, oid)
    _write_access(user, opp)
    customer = opp.customer
    for ev in list(opp.evidence):
        try:
            (EVIDENCE_DIR / ev.path).unlink(missing_ok=True)
        except OSError:
            pass
    db.delete(opp)
    customer.status = "customer"
    customer.match = 0
    customer.rating = ""
    customer.updated_at = now_iso()
    audit(db, user.username, "opportunity.delete", customer.company)
    db.commit()
    return {"ok": True, "customerId": customer.id}


@evidence_router.get("/{eid}/file")
def evidence_file(eid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ev = db.get(OpportunityEvidence, eid)
    if not ev:
        raise HTTPException(status_code=404, detail="证据不存在")
    opp = ev.opportunity
    if not can_view_opportunity(user, opp):
        raise HTTPException(status_code=403, detail="无权查看该证据")
    path = (EVIDENCE_DIR / ev.path).resolve()
    if not str(path).startswith(str(EVIDENCE_DIR.resolve())) or not path.exists():
        raise HTTPException(status_code=404, detail="证据文件不存在")
    return FileResponse(path, media_type=ev.mime or "application/octet-stream", filename=ev.filename)


@evidence_router.put("/{eid}/note")
def update_evidence_note(eid: int, body: EvidenceNoteIn,
                         user: User = Depends(current_user), db: Session = Depends(get_db)):
    ev = db.get(OpportunityEvidence, eid)
    if not ev:
        raise HTTPException(status_code=404, detail="证据不存在")
    opp = ev.opportunity
    if not can_write_opportunity(user, opp):
        raise HTTPException(status_code=403, detail="只能为本人的商机补充图片说明")
    ev.note = (body.note or "").strip()[:300]
    opp.updated_at = now_iso()
    db.commit()
    db.refresh(ev)
    return evidence_payload(ev)
