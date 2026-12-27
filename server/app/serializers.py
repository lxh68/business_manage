from .access import active_opportunity
import re
from datetime import datetime

from sqlalchemy import func

from .dicts import INDUSTRY_WEIGHT, match_industry
from .models import Customer, Opportunity, Staff, User, WaMessage
from .utils import days_between, days_since, source_label


REGION_GROUP = {
    "南美洲": "南美组", "北美区": "北美组", "东澳区": "东澳组",
    "中非区": "中非组", "欧洲区": "欧洲组", "亚洲区": "亚洲组",
    "全区域": "全区域",
}


def group_label(region: str = "", team_region: str = "", team_name: str = "") -> str:
    """按区域生成组名（欧洲区→欧洲组）；未设置区域时退回组名。"""
    if team_region:
        return team_region
    for part in (region or "").replace("，", ",").replace("、", ",").split(","):
        part = part.strip()
        if part in REGION_GROUP:
            return REGION_GROUP[part]
    return team_name or ""


def group_short(label: str) -> str:
    """客户卡片展示用：南美组 → 南美（去掉“组”字）。"""
    text = (label or "").strip()
    return text[:-1] if text.endswith("组") and len(text) > 1 else text


def staff_at(db, account: str, date: str, fallback_last: bool = False):
    """给定账号与日期，返回该时点在职的人员档案（无匹配返回 None）。

    账号可复用：同一账号不同时间段对应不同人，按 [joined_at, left_at] 闭区间命中
    （离职日当天仍算在职）。fallback_last=True 时，若账号当日已无在职人员（原任离职、
    账号无人继承），回退到该账号最近一条档案，用于把遗留业绩挂到离职人员名下。
    """
    acc = (account or "").strip()
    day = (date or "")[:10]
    if not acc or not day:
        return None
    from sqlalchemy import or_
    row = (db.query(Staff)
           .filter(Staff.account == acc,
                   Staff.joined_at <= day,
                   or_(Staff.left_at == "", Staff.left_at >= day))
           .order_by(Staff.joined_at.desc())
           .first())
    if row or not fallback_last:
        return row
    return (db.query(Staff).filter(Staff.account == acc)
            .order_by(Staff.joined_at.desc()).first())


def account_departed(db, account: str) -> bool:
    """账号当前没有在职持有人（原任离职且无人继承）→ True；无人员档案的账号返回 False。"""
    acc = (account or "").strip()
    if not acc:
        return False
    if db.query(Staff.id).filter(Staff.account == acc).first() is None:
        return False
    return staff_at(db, acc, datetime.now().strftime("%Y-%m-%d")) is None


def chat_day(db, customer) -> str:
    """客户最后一条 WhatsApp 消息的日期（本地时区），用于按聊天时间判定归属。"""
    digits = re.sub(r"\D", "", customer.whatsapp or "")
    if not digits:
        return ""
    tail = digits[-9:]
    ms = (db.query(func.max(WaMessage.msg_time))
          .filter(WaMessage.cust_wa.like(f"%{tail}")).scalar())
    if not ms:
        return ""
    return datetime.fromtimestamp(int(ms) / 1000).strftime("%Y-%m-%d")


def first_chat_day(db, customer, since_day: str) -> str:
    """某人在职期间与该客户的第一次聊天日期（用于确定业绩归属生效月份）。"""
    digits = re.sub(r"\D", "", customer.whatsapp or "")
    if not digits or not since_day:
        return ""
    tail = digits[-9:]
    try:
        start_ms = int(datetime.strptime(since_day[:10], "%Y-%m-%d").timestamp() * 1000)
    except ValueError:
        return ""
    ms = (db.query(func.min(WaMessage.msg_time))
          .filter(WaMessage.cust_wa.like(f"%{tail}"), WaMessage.msg_time >= start_ms)
          .scalar())
    if not ms:
        return ""
    return datetime.fromtimestamp(int(ms) / 1000).strftime("%Y-%m-%d")


def attribution_staff(db, customer, fallback_day: str = ""):
    """按客户最后聊天时间匹配当时在职的人；无聊天时退回创建时间。

    客户归属以「聊天发生时谁在职」为准：账号被新人继承后，只要客户没有新聊天，
    仍归前任；新人聊过之后才转给新人（新商机卡）。
    """
    owner = customer.owner
    if not owner:
        return None
    day = (chat_day(db, customer) or (fallback_day or "")[:10]
           or datetime.now().strftime("%Y-%m-%d"))
    return staff_at(db, owner.username, day, fallback_last=True)


def staff_payload(s) -> dict:
    return {
        "id": s.id,
        "name": s.name,
        "account": s.account,
        "region": s.region or "",
        "joinedAt": s.joined_at or "",
        "leftAt": s.left_at or "",
        "active": not s.left_at,
    }


def user_payload(user: User) -> dict:
    team_name = user.team.name if user.team else "—"
    team_region = (user.team.region or "") if user.team else ""
    group = (user.group_name or "").strip() or group_label(user.region or "", team_region, team_name)
    return {
        "id": user.id,
        "username": user.username,
        "name": user.name,
        "short": (user.name or user.username)[:1],
        "role": user.role,
        "region": user.region or "",
        "department": user.department or "未分配",
        "account": user.username,
        "englishName": user.english_name or "",
        "email": user.email or "",
        "fumengCtId": user.fumeng_ct_id or "",
        "fumengDeptKey": user.fumeng_dept_key or "",
        "team": team_name,
        "teamRegion": team_region,
        "group": group,
        "groupShort": group_short(group),
        "teamId": user.team_id,
        "status": user.status,
        "joinedAt": user.joined_at or "",
        "leftAt": user.left_at or "",
    }


def team_payload(team) -> dict:
    return {
        "id": team.id,
        "name": team.name,
        "region": getattr(team, "region", "") or "",
        "leaderId": team.leader.id if team.leader else None,
        "leaderName": team.leader.name if team.leader else "",
        "status": team.status,
    }


def log_payload(log) -> dict:
    return {
        "id": log.id,
        "type": log.type,
        "stage": log.stage or "",
        "text": log.text or "",
        "at": log.at,
        "by": log.operator.username if log.operator else "",
        "byName": log.operator.name if log.operator else "系统",
    }


def evidence_payload(ev) -> dict:
    url = f"/api/evidence/{ev.id}/file"
    return {
        "id": ev.id,
        "stage": ev.stage,
        "name": ev.filename,
        "at": ev.at,
        "by": ev.uploader.username if ev.uploader else "",
        "byName": ev.uploader.name if ev.uploader else "",
        "url": url,
        "dataUrl": url,
        "size": ev.size,
        "note": (ev.note or ""),
    }


def customer_payload(customer: Customer, opp: Opportunity | None = None,
                     current_staff_id: int | None = None) -> dict:
    industry_name = match_industry(customer.industry or "", customer.industry_key or "")
    paid = bool(opp and (opp.status == "won" or opp.stage == "客户付款"))
    # 历史成交卡：已付款商机，但业绩归属人不是客户当前负责人（账号继承/客户转交后的旧卡）
    historical = bool(paid and current_staff_id and opp.credit_staff_id
                      and opp.credit_staff_id != current_staff_id)
    # 成交周期：进入客户付款（赢单）后停止计时，只保留完成时所用的天数
    done_at = (opp.won_at or opp.stage_at) if paid and opp else ""
    if opp and opp.lifecycle_start:
        if done_at:
            day = max(1, days_between(opp.lifecycle_start, done_at) + 1)
        else:
            day = days_since(opp.lifecycle_start) + 1
    else:
        day = 0
    tier = opp.tier if opp else 0
    over = max(0, day - tier) if tier else 0
    is_opp = bool(opp and opp.status == "opp")
    last_contact = customer.last_interaction_at or (opp.updated_at if opp else customer.updated_at)

    return {
        "id": customer.id,
        "externalId": customer.external_id or "",
        "company": customer.company or "",
        "country": customer.country or "",
        "area": customer.area or "",
        "region": customer.area or "",
        "industry": customer.industry or "",
        "industryKey": customer.industry_key or "",
        "industryProfile": industry_name,
        "industryWeight": INDUSTRY_WEIGHT.get(industry_name, 40),
        "contact": customer.contact or "",
        "email": customer.email or "",
        "website": customer.website or "",
        "phone": customer.phone or "",
        "whatsapp": customer.whatsapp or "",
        "custCode": customer.fumeng_cust_code or "",
        "custShort": customer.fumeng_cust_short or "",
        "custAddr": customer.cust_addr or "",
        "archiveStatus": customer.archive_status or "",
        "customerKind": customer.customer_kind or "",
        "origin": customer.origin or "",
        "lastMailAt": customer.last_mail_at or "",
        "lastWaAt": customer.last_wa_at or "",
        "lastActiveAt": max(customer.last_mail_at or "", customer.last_wa_at or ""),
        "linkedin": customer.linkedin or "",
        "source": source_label(customer.source),
        "ownerId": customer.owner_id,
        "ownerName": customer.owner.name if customer.owner else "—",
        "teamId": customer.team_id,
        # 卡片状态以商机为准：同一客户可同时存在旧成交卡和新周期卡
        "status": opp.status if opp else customer.status,
        "opportunityId": opp.id if opp else None,
        "stage": opp.stage if opp else "",
        "tier": tier,
        "lifecycleStart": opp.lifecycle_start if opp else None,
        "stageAt": opp.stage_at if opp else None,
        "oppNote": opp.opp_note if opp else "",
        "lifecycleReason": opp.lifecycle_reason if opp else "",
        "match": (opp.match if opp and opp.match else customer.match) or 0,
        "rating": (opp.rating if opp and opp.rating else customer.rating) or "",
        "amount": float(opp.amount or 0) if opp else 0,
        # 填写金额时间：新数据有 amount_at；历史数据缺失时退回 updated_at，避免显示空白
        "amountAt": ((opp.amount_at or (opp.updated_at if float(opp.amount or 0) > 0 else "")) or "")
        if opp else "",
        "paymentStatus": (opp.payment_status or "unpaid") if opp else "unpaid",
        "paymentAt": (opp.payment_at or "") if opp else "",
        "lifecycleChanges": int(opp.lifecycle_changes or 0) if opp else 0,
        "lifecycleLeft": max(0, 4 - int(opp.lifecycle_changes or 0)) if opp else 4,
        "creditStaffId": opp.credit_staff_id if opp else None,
        "creditStaffName": (opp.credit_staff.name if opp and opp.credit_staff else "") or "",
        "creditRegion": ((opp.credit_staff.region if opp and opp.credit_staff else "")
                         or (customer.owner.region if customer.owner else "")
                         or (customer.area or "")),
        "isHistorical": historical,
        "lifecycleModified": bool(opp.lifecycle_modified) if opp else False,
        "poolReason": opp.pool_reason if opp else "",
        "poolAt": opp.pool_at if opp else None,
        "wonAt": opp.won_at if opp else None,
        "approvalStatus": (opp.approval_status if opp else ""),
        "approvalNote": (opp.approval_note if opp else "") or "",
        "approvalAt": opp.approval_at if opp else None,
        "pendingStage": (opp.pending_stage if opp else "") or "",
        "pendingReason": (opp.pending_reason if opp else "") or "",
        "pendingApproval": bool(opp and opp.approval_status == "pending"),
        "stagePending": bool(opp and opp.pending_stage),
        "customerCreated": bool(opp.customer_created) if opp else False,
        "overdueFlag": bool(is_opp and over > 0),
        "overdueDays": over if is_opp else 0,
        "alertClosed": bool(opp.alert_closed) if opp else False,
        "fumengBillCode": (opp.fumeng_bill_code if opp else "") or "",
        "fumengOrderStatus": (opp.fumeng_order_status if opp else "") or "",
        "fumengOrderAt": opp.fumeng_order_at if opp else "",
        "aiStageConfidence": (opp.ai_stage_confidence if opp else "") or "",
        "aiStageReason": (opp.ai_stage_reason if opp else "") or "",
        "aiStageAt": opp.ai_stage_at if opp else "",
        "day": day,
        "createdAt": customer.created_at,
        "updatedAt": (opp.updated_at if opp else customer.updated_at),
        "lastContactAt": last_contact,
        "dispatchedAt": customer.dispatched_at,
        "dispatchNote": customer.dispatch_note or "",
        "openCount": customer.open_count or 0,
        "clickCount": customer.click_count or 0,
        "log": [log_payload(x) for x in opp.logs] if opp else [],
        "evidence": [evidence_payload(x) for x in opp.evidence] if opp else [],
    }


def customer_full(customer: Customer) -> dict:
    return customer_payload(customer, active_opportunity(customer))