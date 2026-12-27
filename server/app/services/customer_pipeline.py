"""客户聚合：把孚盟邮件与 WhatsApp 消息归并成客户卡片。

身份优先级：孚盟 custId → 邮箱 → WhatsApp 号码 → 邮箱域名（排除公共邮箱）。
未建档客户标记 archive_status=pending；孚盟建档后自动补全并改为 archived。
"""
import logging
import re
from datetime import date, datetime, timedelta

from sqlalchemy import func, or_

from ..models import (AuditLog, Customer, CustomerIdentity, CustomerWhatsappNumber,
                      FumengCustomer, Opportunity, User, WaMessage)
from ..serializers import attribution_staff, first_chat_day
from ..services import fumeng_mail, noise, whatsapp
from ..utils import now_iso

log = logging.getLogger("kulon.customer")

FREE_MAIL = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "qq.com",
             "163.com", "126.com", "aol.com", "icloud.com", "mail.ru", "yandex.com",
             "protonmail.com", "gmx.com", "web.de", "live.com"}


def digits(value) -> str:
    return re.sub(r"\D", "", str(value or ""))


def mail_domain(email: str) -> str:
    text = (email or "").strip().lower()
    if "@" not in text:
        return ""
    dom = text.split("@", 1)[1]
    return "" if dom in FREE_MAIL else dom


def add_wa_number(db, customer, wa, display_name: str = "", last_msg_at: str = ""):
    """登记客户名下的 WhatsApp 号码（同公司多联系人时保留全部号码）。"""
    tail = digits(wa)[-9:]
    if not tail or not customer or not customer.id:
        return None
    row = (db.query(CustomerWhatsappNumber)
           .filter(CustomerWhatsappNumber.customer_id == customer.id,
                   CustomerWhatsappNumber.wa_tail == tail).first())
    if row is None:
        row = CustomerWhatsappNumber(customer_id=customer.id, wa_tail=tail,
                                     wa_full=digits(wa)[:40] or tail,
                                     display_name=(display_name or "")[:120],
                                     last_msg_at=last_msg_at or "",
                                     created_at=now_iso())
        db.add(row)
        db.flush()
        return row
    if display_name and display_name != row.display_name:
        row.display_name = display_name[:120]
    if last_msg_at and last_msg_at > (row.last_msg_at or ""):
        row.last_msg_at = last_msg_at
    return row


def wa_numbers(db, customer) -> list[dict]:
    """客户名下所有 WhatsApp 号码：多号码表 + 客户档案 WhatsApp/电话。"""
    out, tails = [], set()
    if customer is None:
        return out
    rows = (db.query(CustomerWhatsappNumber)
            .filter(CustomerWhatsappNumber.customer_id == customer.id)
            .order_by(CustomerWhatsappNumber.id).all())
    for r in rows:
        if r.wa_tail and r.wa_tail not in tails:
            tails.add(r.wa_tail)
            out.append({"full": r.wa_full or r.wa_tail, "tail": r.wa_tail,
                        "name": r.display_name or "", "last": r.last_msg_at or ""})
    for val in (customer.whatsapp, customer.phone):
        t = digits(val)[-9:]
        if t and t not in tails:
            tails.add(t)
            out.append({"full": digits(val), "tail": t, "name": "", "last": ""})
    return out


def wa_tails(db, customer) -> list[str]:
    return [x["tail"] for x in wa_numbers(db, customer)]


def _iso(ms: int) -> str:
    if not ms:
        return ""
    try:
        return datetime.fromtimestamp(ms / 1000).isoformat(timespec="seconds")
    except (OSError, ValueError, OverflowError):
        return ""


def find_archive(db, cust_id: str = "", email: str = "", wa: str = "") -> FumengCustomer | None:
    if cust_id:
        arc = db.get(FumengCustomer, str(cust_id))
        if arc:
            return arc
    if email:
        arc = (db.query(FumengCustomer)
               .filter(func.lower(FumengCustomer.mail) == email.lower()).first())
        if arc:
            return arc
    tail = digits(wa)[-9:]
    if tail:
        arc = (db.query(FumengCustomer)
               .filter(or_(FumengCustomer.whatsapp.like("%" + tail),
                           FumengCustomer.mobile.like("%" + tail),
                           FumengCustomer.tel.like("%" + tail))).first())
        if arc:
            return arc
    return None


def _identity_customer(db, kind: str, value: str) -> Customer | None:
    if not value:
        return None
    row = (db.query(CustomerIdentity)
           .filter(CustomerIdentity.kind == kind,
                   CustomerIdentity.value == str(value)[:200]).first())
    if not row:
        return None
    return db.get(Customer, row.customer_id)


def _pick_email_card(db, email: str, tail: str) -> Customer | None:
    """同邮箱可能对应同公司多个联系人（多张卡）：优先号码能对上的那张。

    号码对不上任何一张卡时返回 None —— 交由调用方新建「另一联系人」的卡，
    不再因为邮箱相同就把不同 WhatsApp 号合并到一张卡上。
    """
    ids = [r.customer_id for r in db.query(CustomerIdentity)
           .filter(CustomerIdentity.kind == "email",
                   CustomerIdentity.value == email).all()]
    rows = (db.query(Customer)
            .filter(Customer.id.in_(ids), Customer.is_deleted.is_(False)).all() if ids else [])
    if not rows:
        row = (db.query(Customer)
               .filter(func.lower(Customer.email) == email,
                       Customer.is_deleted.is_(False)).first())
        rows = [row] if row else []
    if not rows:
        return None
    if not tail:
        return rows[0]
    for c in rows:
        if tail in wa_tails(db, c):
            return c
    for c in rows:
        if not wa_tails(db, c):
            return c
    return None


def _add_identity(db, customer_id: int, kind: str, value: str) -> None:
    value = str(value or "").strip()
    if not value:
        return
    cache = getattr(db, "_ident_cache", None)
    if cache is None:
        cache = set()
        setattr(db, "_ident_cache", cache)
    key = (customer_id, kind, value[:200])
    if key in cache:
        return
    exists = (db.query(CustomerIdentity)
              .filter(CustomerIdentity.customer_id == customer_id,
                      CustomerIdentity.kind == kind,
                      CustomerIdentity.value == value[:200]).first())
    if exists:
        cache.add(key)
        return
    cache.add(key)
    db.add(CustomerIdentity(customer_id=customer_id, kind=kind,
                            value=value[:200], created_at=now_iso()))


def _owner_by_email(db, email: str) -> User | None:
    text = (email or "").strip().lower()
    if not text:
        return None
    return db.query(User).filter(func.lower(User.email) == text).first()


def _wa_owner_map(db) -> dict:
    out = {}
    users = db.query(User).filter(User.role.in_(("member", "leader"))).all()
    for u in users:
        try:
            accounts = whatsapp.owner_accounts(db, u.fumeng_ct_id or "")
            if not accounts:
                accounts = whatsapp.accounts_by_english(db, u.english_name or "")
        except Exception:  # noqa: BLE001
            accounts = []
        for acct in accounts:
            out.setdefault(acct, u)
    return out


def _users_by_ct(db) -> dict:
    """孚盟所属人 ctId → 系统用户；用于按孚盟档案回写负责人。"""
    return {str(u.fumeng_ct_id).strip(): u
            for u in db.query(User).filter(User.fumeng_ct_id.isnot(None), User.fumeng_ct_id != "").all()}


def _sync_opp_owner(db, customer: Customer) -> None:
    """客户负责人变化后同步商机卡归属。

    - 进行中商机：直接跟随客户现任负责人；
    - 已成交/丢单：卡片归属人若是「业绩人本人的在职账号」则保留原卡；
      否则（原业务员离职/停用、或卡挂在不相干账号下）转给客户现任负责人。
      业绩 credit_staff_id 不变，「历史成交 · 原业务员」标签照常显示。
    """
    from ..models import Opportunity
    from ..serializers import account_departed

    if not customer.id or not customer.owner_id:
        return
    now = now_iso()
    db.query(Opportunity).filter(
        Opportunity.customer_id == customer.id,
        Opportunity.status == "opp",
        Opportunity.owner_id != customer.owner_id,
    ).update({"owner_id": customer.owner_id, "updated_at": now},
             synchronize_session=False)
    new_owner = customer.owner
    if new_owner is None or account_departed(db, new_owner.username):
        return  # 现任也离职：不动，等人工处理
    rows = (db.query(Opportunity)
            .filter(Opportunity.customer_id == customer.id,
                    Opportunity.status.in_(("won", "pool")),
                    Opportunity.owner_id != customer.owner_id).all())
    for opp in rows:
        card_owner = db.get(User, opp.owner_id) if opp.owner_id else None
        credit = opp.credit_staff
        same_account = bool(card_owner and credit and credit.account == card_owner.username)
        if same_account and not account_departed(db, card_owner.username):
            continue  # 原成交人本人在职：卡片留在原账号
        opp.owner_id = customer.owner_id
        opp.updated_at = now


def _apply_archive(db, customer: Customer, arc: FumengCustomer,
                   users_by_ct: dict | None = None) -> None:
    if not arc:
        return
    customer.external_id = arc.cust_id
    customer.archive_status = "archived"
    if arc.cust_name:
        customer.company = arc.cust_name
        customer.industry_source = customer.industry_source or "fumeng"
    customer.fumeng_cust_code = arc.cust_code or customer.fumeng_cust_code
    customer.fumeng_cust_short = arc.cust_short or customer.fumeng_cust_short
    if arc.country_name:
        customer.country = arc.country_name
    if arc.cont_name:
        customer.contact = arc.cont_name
    if arc.mail and not (customer.email or "").strip():
        # 档案邮箱可能是逗号分隔的多个地址；只取主地址，且不覆盖已有邮箱
        customer.email = arc.mail.split(",")[0].strip()
    if arc.cust_addr:
        customer.cust_addr = arc.cust_addr
    wa = digits(arc.whatsapp) or digits(arc.mobile) or digits(arc.tel)
    if wa and not digits(customer.whatsapp):
        customer.whatsapp = wa
    if users_by_ct and arc.owner_ct:
        owner = users_by_ct.get(str(arc.owner_ct).strip())
        if owner and customer.owner_id != owner.id:
            old = db.get(User, customer.owner_id) if customer.owner_id else None
            customer.owner_id, customer.team_id = owner.id, owner.team_id
            customer.last_ai_at = ""  # 归属变更插队：下一轮立即重新判定是否新建复购卡
            db.add(AuditLog(operator="系统", action="owner.sync", target=customer.company,
                            before_value=(old.name if old else "未分配"),
                            after_value=owner.name, at=now_iso()))
            _sync_opp_owner(db, customer)
            try:
                from . import automation as _automation
                _automation.kick()
            except Exception:  # noqa: BLE001
                pass


def _create_customer(db, *, company: str, email: str = "", wa: str = "",
                     contact: str = "", owner: User | None = None,
                     cust_id: str = "", arc: FumengCustomer | None = None,
                     users_by_ct: dict | None = None) -> Customer:
    from ..models import FumengOrderRef

    now = now_iso()
    code = (arc.cust_code if arc else "") or ""
    has_order = False
    if cust_id:
        has_order = db.query(FumengOrderRef.bill_code).filter(
            FumengOrderRef.cust_id == str(cust_id)).first() is not None
    if not has_order and code:
        has_order = db.query(FumengOrderRef.bill_code).filter(
            FumengOrderRef.cust_code == code).first() is not None
    company = (company or "").strip()
    if (not company or company.isdigit()) and arc and (arc.cust_name or "").strip():
        company = arc.cust_name.strip()
    if not company or company.isdigit():
        tail = digits(wa)[-4:]
        company = f"未命名客户 · 尾号{tail}" if tail else "未命名客户"
    customer = Customer(
        company=company[:200],
        email=(email or "")[:160],
        whatsapp=digits(wa)[:80],
        phone="",
        contact=(contact or "")[:120],
        source="孚盟",
        origin="auto",
        archive_status="archived" if (cust_id or arc) else "pending",
        customer_kind="old" if has_order else "new",
        status="customer",
        owner_id=owner.id if owner else None,
        team_id=owner.team_id if owner else None,
        created_at=now,
        updated_at=now,
    )
    db.add(customer)
    db.flush()
    if arc:
        _apply_archive(db, customer, arc, users_by_ct)
    if cust_id:
        customer.external_id = str(cust_id)
    return customer


def _resolve(db, *, email: str = "", wa: str = "", cust_id: str = "",
             company: str = "", contact: str = "", owner: User | None = None,
             users_by_ct: dict | None = None) -> Customer:
    tail = digits(wa)[-9:]
    email = (email or "").strip().lower()

    customer = None
    # 号码是主身份：同一 WhatsApp 号 → 同一张卡；
    # 不同号码 / 不同联系人各建一张卡（同公司多联系人由业务员手动合并），
    # 同 custId、同域名只用于补全档案字段，不再用于自动合并。
    if tail:
        customer = _identity_customer(db, "wa", tail)
    if customer is None and tail:
        customer = (db.query(Customer)
                    .filter(Customer.whatsapp.like("%" + tail),
                            Customer.is_deleted.is_(False)).first())
    if customer is None and tail:
        # 同公司多联系人时号码可能不是主档号：以多号码登记表为准
        row = (db.query(CustomerWhatsappNumber)
               .filter(CustomerWhatsappNumber.wa_tail == tail).first())
        if row:
            card = db.get(Customer, row.customer_id)
            if card is not None and not card.is_deleted:
                customer = card
    if customer is None and email:
        customer = _pick_email_card(db, email, tail)
    # 既无邮箱也无号码时（极少数脏数据）按 custId 兜底，避免每次同步重复建档
    if customer is None and cust_id and not email and not tail:
        customer = _identity_customer(db, "custId", cust_id)
    if customer is None and cust_id and not email and not tail:
        customer = db.query(Customer).filter(Customer.external_id == str(cust_id)).first()

    arc = find_archive(db, cust_id=cust_id, email=email, wa=wa)
    if customer is None:
        company = company or (arc.cust_name if arc else "") or ""
        customer = _create_customer(db, company=company, email=email, wa=wa,
                                    contact=contact, owner=owner,
                                    cust_id=cust_id or (arc.cust_id if arc else ""), arc=arc,
                                    users_by_ct=users_by_ct)
        if owner and not customer.owner_id:
            customer.owner_id, customer.team_id = owner.id, owner.team_id
    else:
        if customer.origin != "auto":
            customer.origin = "auto"  # 有新沟通的存量客户转为可见
        if owner and not customer.owner_id:
            customer.owner_id, customer.team_id = owner.id, owner.team_id
        if arc:
            _apply_archive(db, customer, arc, users_by_ct)
        if email and not customer.email:
            customer.email = email[:160]
        if tail and not digits(customer.whatsapp):
            customer.whatsapp = digits(wa)[:80]
        if contact and not customer.contact:
            customer.contact = contact[:120]
        customer.updated_at = now_iso()

    if customer.external_id:
        _add_identity(db, customer.id, "custId", customer.external_id)
    if customer.email:
        _add_identity(db, customer.id, "email", customer.email)
        dom2 = mail_domain(customer.email)
        if dom2:
            _add_identity(db, customer.id, "domain", dom2)
    tail2 = digits(customer.whatsapp)[-9:]
    if tail2:
        _add_identity(db, customer.id, "wa", tail2)
    if wa:
        # 同公司多联系人的号码全部保留，供聊天按号码筛选
        add_wa_number(db, customer, wa, display_name=(contact or "")[:120])
    return customer


def _wa_cust_id_map(db, rows) -> dict:
    """按业务员账号批量查客户 WhatsApp 号 → 孚盟 custId（queryWhatsappContacts）。

    孚盟客户档案主档登记的 WhatsApp 号，与聊天里实际联系的号可能不一致（如主档
    97466415749、聊天号 97477551067），此时靠 WhatsApp 尾号匹配档案会失败。该接口
    能精确返回聊天号对应的 custId，用于关联档案并按「所属人」纠正负责人。
    """
    from collections import defaultdict

    by_acct: dict[str, set] = defaultdict(set)
    for r in rows:
        acct = digits(r.contact_wa)
        num = digits(r.cust_wa)
        if acct and num:
            by_acct[acct].add(num)
    out: dict[tuple[str, str], str] = {}
    for acct, nums in by_acct.items():
        uniq = sorted(nums)
        try:
            data = whatsapp.contacts(acct, uniq) or []
        except Exception:  # noqa: BLE001
            continue
        for d in data:
            num = digits(d.get("custContactWhatsapp"))
            cid = str(d.get("custId") or "").strip()
            if num and cid:
                out[(acct, num)] = cid
    return out


def _cust_id_by_wa(db, customer: Customer) -> str:
    """用 WhatsApp 联系人接口反查客户的孚盟 custId（处理主档号与聊天号不一致）。"""
    num = digits(customer.whatsapp)
    if not num:
        return ""
    accounts: list[str] = []
    if customer.owner_id:
        owner = db.get(User, customer.owner_id)
        if owner:
            accounts = whatsapp.owner_accounts(db, owner.fumeng_ct_id or "")
    if not accounts:
        u = (db.query(User)
             .filter(User.fumeng_ct_id.isnot(None), User.fumeng_ct_id != "")
             .first())
        if u:
            accounts = whatsapp.owner_accounts(db, u.fumeng_ct_id or "")
    for acct in accounts:
        try:
            data = whatsapp.contacts(acct, [num]) or []
        except Exception:  # noqa: BLE001
            continue
        for d in data:
            cid = str(d.get("custId") or "").strip()
            if cid:
                return cid
    return ""


def ingest(db, days: int = 3) -> dict:
    """把最近 N 天的客户来信与客户 WhatsApp 消息归并成客户。"""
    since = int((datetime.now() - timedelta(days=days)).timestamp() * 1000)
    stats = {"mails": 0, "wa": 0, "customers": 0}

    mails = fumeng_mail.inbound_since(since, limit=800)
    wa_owners = _wa_owner_map(db)
    users_by_ct = _users_by_ct(db)
    touched = set()
    noise_skipped = 0
    for m in mails:
        if noise.is_noise_mail(m.get("fromAddr") or "", m.get("fromName") or "",
                               m.get("subject") or ""):
            noise_skipped += 1
            continue
        owner = _owner_by_email(db, m.get("mailAddress") or "")
        # 邮件本身不带号码：用孚盟档案主号参与「号码优先」匹配，
        # 避免同公司新联系人邮箱各建一张卡、又把同一主号写进去造成同号多卡
        arc_hint = find_archive(db, cust_id=m.get("custId") or "")
        wa_hint = digits((arc_hint.whatsapp if arc_hint else "") or "")
        customer = _resolve(
            db,
            email=m.get("fromAddr") or "",
            wa=wa_hint,
            cust_id=m.get("custId") or "",
            company=m.get("custName") or m.get("fromName") or "",
            contact=m.get("fromName") or "",
            owner=owner,
            users_by_ct=users_by_ct,
        )
        customer.last_mail_at = _iso(m.get("sentTime") or 0) or customer.last_mail_at
        stats["mails"] += 1
        touched.add(customer.id)

    rows = (db.query(WaMessage)
            .filter(WaMessage.receive_flag == 1,
                    WaMessage.delete_flag == 0,
                    WaMessage.msg_time > since,
                    WaMessage.content != "")
            .order_by(WaMessage.msg_time.asc()).limit(2000).all())
    wa_cust_ids = _wa_cust_id_map(db, rows)
    for r in rows:
        owner = wa_owners.get(r.contact_wa)
        cust_id = wa_cust_ids.get((digits(r.contact_wa), digits(r.cust_wa)), "")
        customer = _resolve(
            db,
            wa=r.cust_wa,
            cust_id=cust_id,
            contact=r.push_name or "",
            company=r.push_name or "",
            owner=owner,
            users_by_ct=users_by_ct,
        )
        wa_iso = _iso(r.msg_time)
        # 只向前推进：批量同步会打乱处理顺序，不能把最新聊天时间回退成旧值
        if wa_iso and wa_iso > (customer.last_wa_at or ""):
            customer.last_wa_at = wa_iso
        stats["wa"] += 1
        touched.add(customer.id)

    if touched:
        db.query(Customer).filter(Customer.id.in_(list(touched))).update(
            {"updated_at": now_iso()}, synchronize_session=False)
    db.commit()
    stats["customers"] = len(touched)
    stats["noise"] = noise_skipped
    return stats


def sync_archive_status(db, limit: int = 500) -> dict:
    """把「待建档」客户与孚盟档案重新匹配；建档后补全信息（含负责人）。"""
    rows = (db.query(Customer)
            .filter(Customer.origin == "auto", Customer.archive_status == "pending")
            .order_by(Customer.updated_at.desc()).limit(limit).all())
    users_by_ct = _users_by_ct(db)
    fixed = 0
    for c in rows:
        arc = find_archive(db, email=c.email or "", wa=c.whatsapp or "")
        if not arc:
            # 主档 WhatsApp 号与聊天号不一致时，用联系人接口反查 custId 再精确匹配
            cid = _cust_id_by_wa(db, c)
            if cid:
                arc = find_archive(db, cust_id=cid)
        if arc:
            _apply_archive(db, c, arc, users_by_ct)
            c.updated_at = now_iso()
            fixed += 1
    db.commit()
    return {"scanned": len(rows), "archived": fixed}


def reconcile_archived(db, limit: int = 800) -> dict:
    """已建档客户与孚盟档案对账：编号/简码/国家/联系人/邮箱/地址/WhatsApp/所属人有变化就回写。"""
    rows = (db.query(Customer)
            .filter(Customer.origin == "auto", Customer.archive_status == "archived",
                    Customer.external_id.isnot(None), Customer.external_id != "")
            .order_by(Customer.updated_at.asc()).limit(limit).all())
    if not rows:
        return {"scanned": 0, "updated": 0, "ownerChanged": 0}
    ids = [c.external_id for c in rows]
    arcs = {a.cust_id: a for a in db.query(FumengCustomer).filter(FumengCustomer.cust_id.in_(ids)).all()}
    users_by_ct = _users_by_ct(db)
    updated = owners = 0
    for c in rows:
        arc = arcs.get(c.external_id)
        if not arc:
            continue

        def snap():
            return (c.company or "", c.fumeng_cust_code or "", c.fumeng_cust_short or "",
                    c.country or "", c.contact or "", c.email or "", c.cust_addr or "",
                    digits(c.whatsapp), c.owner_id)

        before = snap()
        _apply_archive(db, c, arc, users_by_ct)
        after = snap()
        if before == after:
            continue
        c.updated_at = now_iso()
        updated += 1
        if before[8] != after[8]:
            owners += 1
            # 归属变更审计与插队已在 _apply_archive 内统一处理
            # 客户归属以孚盟档案负责人为准：未付款商机随客户一起转给现任（已付款业绩锁定不转）
            if after[8]:
                st = attribution_staff(db, c)
                for op in db.query(Opportunity).filter(Opportunity.customer_id == c.id,
                                                       Opportunity.status == "opp").all():
                    if st and op.credit_staff_id != st.id:
                        op.prev_credit_staff_id = op.credit_staff_id
                        op.credit_since = (first_chat_day(db, c, st.joined_at or "")
                                           or date.today().isoformat())
                        op.credit_staff_id = st.id
    db.commit()
    return {"scanned": len(rows), "updated": updated, "ownerChanged": owners}
