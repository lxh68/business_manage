"""自动化流水线：客户聚合 → AI 商机识别 → AI 阶段推进。

线程每 5 分钟跑一轮；每轮最多处理 N 个客户，避免 AI 费用失控。
"""
import hashlib
import json
import logging
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import func, or_

from ..config import DATA_DIR, DEEPSEEK_API_KEY, FINAL_STAGE, STAGES
from ..database import SessionLocal
from ..models import (AiJudgement, AiWatermark, Customer, FumengOrderRef,
                      Opportunity, OpportunityLog, WaMessage)
from ..serializers import attribution_staff, first_chat_day, staff_at
from ..services import fumeng_mail, noise, opportunity_ai, whatsapp
from ..services import customer_pipeline
from ..utils import now_iso

log = logging.getLogger("kulon.automation")

STAGE_NEXT = {"需求讨论": "报价方案", "报价方案": "PI制作", "PI制作": "客户付款"}
INDUSTRY_CN = {
    "military-defense": "军工国防",
    "medical-instruments": "医疗器械",
    "signage-display": "标识与显示",
    "road-public-lighting": "道路与公共照明",
    "landscape-architectural-lighting": "景观与建筑照明",
    "indoor-commercial-lighting": "室内商业照明",
    "other-led": "其他 LED 应用",
    "solar-power": "光伏与太阳能",
    "new-energy-vehicles": "新能源汽车",
    "telecom": "通信与传输",
    "security-surveillance": "安防监控",
    "smart-building-home-automation": "智能楼宇与家居",
    "test-measurement": "测试与测量仪器",
    "machine-automation": "机械设备自动化",
    "system-integrators": "系统集成商",
    "industrial-automation": "工业自动化",
    "other-industry": "其他行业",
}
CONFIDENCE_MIN = 0.60


def _ai_cfg() -> dict:
    try:
        from . import automation_config
        return automation_config.load().get("ai", {})
    except (OSError, ValueError):
        return {}


def _threshold() -> float:
    """置信度门槛：管理员可在「自动设置」里调整，默认 0.60。"""
    try:
        return float(_ai_cfg().get("threshold", CONFIDENCE_MIN))
    except (TypeError, ValueError):
        return CONFIDENCE_MIN
MAX_PER_CYCLE = 20
# AI 自动分析固定时点：09:00–24:00 每 90 分钟一轮（默认）
AI_DAY_START_MIN = 9 * 60
AI_DAY_END_MIN = 24 * 60
AI_DEFAULT_INTERVAL = 90 * 60
# PI / 报价 相关明确词（用于「没有对应动作时」的聊天兜底判定）
PI_WORDS = re.compile(
    r"(proforma|proforma\s+invoice|形式发票|发票|\bPI\b|pi\s*(no|number|invoice))",
    re.I)
QUOTE_WORDS = re.compile(
    r"(quotation|quote|quoting|price\s*list|pricelist|\bprice\b|pricing|报价|单价|价格)",
    re.I)
# 付款/交易性词：仅 PI制作阶段 + 进入 PI 起 45 天内可用于推进「客户付款」
PAY_WORDS = re.compile(
    r"(付款|已付|付了|付清|打款|转账|汇款|电汇|水单|定金|尾款|"
    r"payment|paid|bank\s*transfer|wire\s*transfer|remittance|\bTT\b|deposit|"
    r"how\s*to\s*pay|payment\s*method|"
    r"shipped|dispatched|packed|ready\s*for\s*pick\s*up|picked\s*up|collected|forwarder|"
    r"货物已备|备好|备齐|已打包|已发出|已发货|已提货|来取货|货代|安排发货|"
    r"CIPL|CI\s*&\s*PL|CI\+PL|packing\s*list|装箱单)",
    re.I)
PI_PAY_WINDOW_MS = 45 * 86400 * 1000   # PI制作阶段付款窗口：从进入 PI 当天起 45 天
MANUAL_LOCK_MS = 4 * 86400 * 1000      # 人工修正阶段后 4 天内 AI 不自动改回
# 采购信号：老客户建商机必须命中至少一项（型号/参数/数量/价格/PO/样品/交期/替换供应商）
PURCHASE_SIGNAL = re.compile(
    r"(型号|规格|参数|功率|电压|电流|数量|"
    r"(\d{1,6}\s*(pcs|pieces|units?|sets?|k|台|个|只|套))|(qty|quantity|moq)|"
    r"价格|报价|单价|price|quote|quotation|"
    r"\bPI\b|proforma|invoice|\bPO\b|purchase\s*order|订单|合同|"
    r"样品|sample|试单|trial|"
    r"交期|货期|lead\s*time|delivery|发货|"
    r"替换|替代|replace|alternative|换供应商|切换供应商)", re.I)
MODEL_SIGNAL = re.compile(
    r"\b(?:LRS|RSP|HRP|MSP|CSP|ERP|SE|HDR|NDR|MDR|XDR|SDR|EDR|DRP|DRS|DRC|DRDN|DRH|"
    r"HLG|ELG|XLG|HBG|HVG|HVGC|XBG|NPF|LPF|LPV|PWM|LCM|PLC|PLN|LDH|PCD|XLC|XLN|LDDS|"
    r"GST|GSM|APC|APV|IRM|MPM|MFM|EPP|EPS|MPS|PMP|RPS|LOP|"
    r"SD|RSD|RSDW|DDR|DDRH|WDR|NTS|NPB|TS|SPV|SPU|SPAN|DUPS|DPU|DBU|DBUF|KNX)"
    r"\s*[-–]?\s*\d+", re.I)
# 复购信号：关单后客户再次询价/给型号数量/要 PI/PO/样品/替换供应商。
# 故意不含「订单/delivery/发货/invoice」等售后常用词，避免催货、物流咨询被误判成新商机。
REPEAT_SIGNAL = re.compile(
    r"(型号|规格|参数|功率|电压|电流|"
    r"(\d{1,6}\s*(pcs|pieces|units?|sets?|k|台|个|只|套))|(qty|quantity|moq)|"
    r"价格|报价|单价|price|quote|quotation|"
    r"\bPI\b|proforma|\bPO\b|purchase\s*order|新订单|new\s*order|下单|"
    r"样品|sample|试单|trial|"
    r"替换|替代|replace|alternative|换供应商|切换供应商)", re.I)
_LOCK = threading.Lock()
_KICK_TS = 0.0
_STATE = {"last_at": 0.0, "last_result": {}, "running": False}
STATE_FILE = Path(DATA_DIR) / "automation_state.json"
FLAGS_FILE = Path(DATA_DIR) / "automation_flags.json"
FLAG_KEYS = ("wa", "archive", "products", "rates", "backfill", "archive_status")
_ENABLED = {"on": True}
_FLAGS = {k: True for k in FLAG_KEYS}


def _load_enabled():
    try:
        raw = json.loads(STATE_FILE.read_text("utf-8"))
        _ENABLED["on"] = bool(raw.get("enabled", True))
    except (OSError, ValueError):
        pass


def enabled() -> bool:
    return _ENABLED["on"]


def set_enabled(value: bool) -> bool:
    _ENABLED["on"] = bool(value)
    try:
        STATE_FILE.write_text(json.dumps({"enabled": _ENABLED["on"]}), "utf-8")
    except OSError:
        pass
    return _ENABLED["on"]


_load_enabled()


def _load_flags():
    try:
        raw = json.loads(FLAGS_FILE.read_text("utf-8"))
        for k in FLAG_KEYS:
            if k in raw:
                _FLAGS[k] = bool(raw[k])
    except (OSError, ValueError):
        pass


def flag_on(key: str) -> bool:
    return bool(_FLAGS.get(key, True))


def set_flag(key: str, value: bool) -> bool:
    if key in FLAG_KEYS:
        _FLAGS[key] = bool(value)
        try:
            FLAGS_FILE.write_text(json.dumps(_FLAGS, ensure_ascii=False), "utf-8")
        except OSError:
            pass
    return bool(_FLAGS.get(key, True))


_load_flags()


def _ms(iso: str) -> int:
    if not iso:
        return 0
    try:
        return int(datetime.fromisoformat(iso).timestamp() * 1000)
    except ValueError:
        return 0


def _accounts(db, customer: Customer) -> list:
    owner = customer.owner
    if not owner:
        return []
    accounts = whatsapp.owner_accounts(db, owner.fumeng_ct_id or "")
    if not accounts:
        accounts = whatsapp.accounts_by_english(db, owner.english_name or "")
    return accounts


def _wa_messages(db, customer: Customer, since: int = 0, limit: int = 30) -> list:
    tails = customer_pipeline.wa_tails(db, customer)
    if not tails:
        return []

    # 客户归属以孚盟档案负责人为准，WhatsApp 号为多人共用：按客户名下全部号码取往来消息，
    # 不再按负责人账号(contact_wa)过滤，避免共用号下同一客户的消息被漏掉。
    q = (db.query(WaMessage)
         .filter(or_(*[WaMessage.cust_wa.like("%" + t) for t in tails]),
                 WaMessage.delete_flag == 0,
                 WaMessage.content != ""))
    if since:
        q = q.filter(WaMessage.msg_time > since)
    rows = q.order_by(WaMessage.msg_time.asc()).limit(limit).all()
    return [{
        "code": r.code,
        "time": datetime.fromtimestamp(r.msg_time / 1000).strftime("%Y-%m-%d %H:%M:%S"),
        "from": "customer" if r.receive_flag == 1 else "salesperson",
        "text": r.content or "",
        "ms": r.msg_time,
    } for r in rows]


def _wa_messages_recent(db, customer: Customer, since: int = 0, limit: int = 30) -> list:
    """取最近 N 条消息（含新消息），用于「历史 30 条 + 最新消息」的上下文判断。"""
    tails = customer_pipeline.wa_tails(db, customer)
    if not tails:
        return []
    q = (db.query(WaMessage)
         .filter(or_(*[WaMessage.cust_wa.like("%" + t) for t in tails]),
                 WaMessage.delete_flag == 0,
                 WaMessage.content != ""))
    if since:
        q = q.filter(WaMessage.msg_time >= since)
    rows = q.order_by(WaMessage.msg_time.desc()).limit(limit).all()
    rows.reverse()
    return [{
        "code": r.code,
        "time": datetime.fromtimestamp(r.msg_time / 1000).strftime("%Y-%m-%d %H:%M:%S"),
        "from": "customer" if r.receive_flag == 1 else "salesperson",
        "text": r.content or "",
        "ms": r.msg_time,
    } for r in rows]


def _pi_customer_mails(customer: Customer, since_ms: int, limit: int = 3) -> list:
    """PI 阶段付款判定用：进入 PI制作后客户回复的邮件（最多 3 封，新的在前）。"""
    try:
        thread = fumeng_mail.recent_thread(cust_id=customer.external_id or "",
                                           email=customer.email or "", limit=limit * 4)
    except Exception:  # noqa: BLE001
        return []
    mails = [m for m in thread
             if m.get("from") == "customer" and int(m.get("ms") or 0) >= since_ms]
    return mails[:limit]


def _purchase_signal(messages: list, mails: list) -> bool:
    """老客户是否出现明确采购信号（只看客户发言，不看业务员自说自话）。"""
    for m in messages or []:
        if m.get("from") != "customer":
            continue
        text = str(m.get("text") or "")
        if PURCHASE_SIGNAL.search(text) or MODEL_SIGNAL.search(text):
            return True
    for m in mails or []:
        if m.get("from") != "customer":
            continue
        blob = str(m.get("subject") or "") + " " + str(m.get("body") or "")
        if noise.is_auto_reply(blob):
            continue
        if PURCHASE_SIGNAL.search(blob) or MODEL_SIGNAL.search(blob):
            return True
    return False


def _customer_dict(c: Customer) -> dict:
    return {
        "company": c.company or "",
        "country": c.country or "",
        "industry": c.industry or "",
        "email": c.email or "",
        "whatsapp": c.whatsapp or "",
        "contact": c.contact or "",
        "archiveStatus": c.archive_status or "pending",
        "custCode": c.fumeng_cust_code or "",
    }


def _hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()


def _save_judgement(db, *, customer, opp, kind, result, evidence, model, applied):
    db.add(AiJudgement(
        customer_id=customer.id,
        opportunity_id=opp.id if opp else None,
        kind=kind,
        model=model,
        score=int(result.get("score") or 0),
        level=str(result.get("level") or "")[:4],
        stage=str(result.get("stage") or "")[:20],
        confidence=str(result.get("confidence") if result.get("confidence") is not None else "")[:10],
        reason=str(result.get("reason") or "")[:2000],
        evidence=json.dumps(evidence, ensure_ascii=False)[:4000],
        input_hash=_hash(json.dumps(evidence, ensure_ascii=False))[:64],
        applied=bool(applied),
        created_at=now_iso(),
    ))


def _log_opp(db, opp, text, stage=None):
    db.add(OpportunityLog(opportunity_id=opp.id, type="ai", stage=stage or opp.stage,
                          text=text[:2000], operator_id=None, at=now_iso()))


def _enrich_opp(db, customer: Customer, opp: Opportunity, messages: list) -> bool:
    """给缺少商机说明/评级的商机补 AI 内容；最多尝试 2 次，避免无新消息时反复调用。"""
    if (opp.opp_note or "").strip() and (opp.rating or "").strip():
        return False
    if (opp.enrich_tries or 0) >= 2:
        return False
    opp.enrich_tries = (opp.enrich_tries or 0) + 1
    mails = fumeng_mail.mails_for_customer(cust_id=customer.external_id or "",
                                           email=customer.email or "", limit=5)
    db.commit()  # 释放写锁
    result = opportunity_ai.detect(_customer_dict(customer), mails, messages)
    changed = False
    if not (opp.opp_note or "").strip():
        note = result.get("note") or result.get("reason") or ""
        if note:
            opp.opp_note = note
            changed = True
    if not (opp.rating or "").strip():
        level = str(result.get("level") or "").upper()
        if level in ("A", "B", "C"):
            opp.rating = "A" if customer.customer_kind == "old" else level
            changed = True
    if not (opp.match or 0):
        opp.match = int(result.get("score") or 0)
    key = str(result.get("industryKey") or "")
    if key and not (customer.industry or "").strip():
        customer.industry_key = key
        customer.industry = INDUSTRY_CN.get(key, key)
        customer.industry_source = "ai"
    _save_judgement(db, customer=customer, opp=opp, kind="enrich", result=result,
                    evidence={"level": result.get("level"), "signals": result.get("signals")},
                    model="deepseek-flash", applied=changed)
    if changed:
        _log_opp(db, opp, f"AI 补全商机说明/评级：{result.get('reason', '')}")
    customer.last_ai_at = now_iso()
    return changed


def _repeat_signal(messages: list) -> bool:
    """关单后客户是否再次表达采购意向（只看客户发言；催货/物流/售后不算）。"""
    for m in messages or []:
        if m.get("from") != "customer":
            continue
        text = str(m.get("text") or "")
        if REPEAT_SIGNAL.search(text) or MODEL_SIGNAL.search(text):
            return True
    return False


def _attach_order(db, opp: Opportunity, order, customer: Customer) -> None:
    """把成交后的新订单挂到聊天建出的复购卡上：补金额/订单号，并以订单日确认成交。"""
    day = (order.order_date or "")[:10]
    now = now_iso()
    opp.fumeng_bill_code = (order.bill_code or "")[:80]
    opp.fumeng_order_at = (order.order_date or "")[:40]
    opp.fumeng_order_status = "fumeng"
    if float(order.amount or 0) > 0:
        opp.amount = float(order.amount)
        opp.amount_at = now
    if day:
        at = f"{day}T00:00:00Z"
        opp.stage = FINAL_STAGE
        opp.stage_at = at
        opp.status = "won"
        opp.won_at = at
        opp.alert_closed = True
        opp.payment_status = "paid"
        opp.payment_at = at
        customer.status = "won"
    opp.updated_at = now
    _log_opp(db, opp, f"成交后新订单 {order.bill_code}（{day}）确认成交，金额 {order.amount or 0}",
             FINAL_STAGE)


def _new_order_after(db, customer: Customer, closed_day: str):
    """关单后该客户在孚盟新下的订单（订单日期晚于关单日，且未挂到任何商机卡）。"""
    q = db.query(FumengOrderRef).filter(FumengOrderRef.is_ignored.is_(False))
    conds = []
    if customer.external_id:
        conds.append(FumengOrderRef.cust_id == str(customer.external_id))
    if customer.fumeng_cust_code:
        conds.append(FumengOrderRef.cust_code == customer.fumeng_cust_code)
    if conds:
        q = q.filter(or_(*conds))
    elif customer.company:
        q = q.filter(func.lower(FumengOrderRef.cust_name) == customer.company.strip().lower())
    else:
        return None
    linked = {row[0] for row in db.query(Opportunity.fumeng_bill_code)
              .filter(Opportunity.customer_id == customer.id).all() if row[0]}
    for row in q.order_by(FumengOrderRef.order_date.desc()).limit(30).all():
        day = (row.order_date or "")[:10]
        if day and day > closed_day and (row.bill_code or "") not in linked:
            return row
    return None


def _create_order_cycle(db, customer: Customer, order) -> Opportunity | None:
    """成交后新订单直接建复购卡：已付款/赢单，业绩归订单日该账号的在职人。"""
    day = (order.order_date or "")[:10]
    if not day:
        return None
    now = now_iso()
    st = (staff_at(db, customer.owner.username, day, fallback_last=True)
          if customer.owner else None)
    at = f"{day}T00:00:00Z"
    opp = Opportunity(
        customer_id=customer.id, owner_id=customer.owner_id,
        credit_staff_id=st.id if st else None, credit_since=day,
        stage=FINAL_STAGE, tier=3, status="won",
        lifecycle_start=at, stage_at=at, won_at=at, alert_closed=True,
        amount=float(order.amount or 0), amount_at=now,
        payment_status="paid", payment_at=at,
        fumeng_bill_code=(order.bill_code or "")[:80],
        fumeng_order_at=(order.order_date or "")[:40], fumeng_order_status="fumeng",
        opp_note=f"成交后新订单 {order.bill_code}（{day}），自动建立复购商机卡",
        approval_status="approved", created_at=now, updated_at=now,
    )
    db.add(opp)
    db.flush()
    customer.status = "won"
    customer.updated_at = now
    _log_opp(db, opp, f"检测到成交后新订单 {order.bill_code}（{day}），自动建立复购商机卡",
             FINAL_STAGE)
    return opp


def _kw(result: dict, messages: list, pattern) -> bool:
    """聊天/证据里是否出现指定关键词。"""
    blobs = []
    for ev in result.get("evidence") or []:
        if isinstance(ev, dict):
            blobs.append(str(ev.get("quote") or ""))
    for m in messages or []:
        blobs.append(str(m.get("text") or ""))
    return any(pattern.search(b) for b in blobs if b)


def _evidence_time(evidence, messages: list, mails: list | None = None) -> str:
    """取证据消息/邮件的真实时间（UTC ISO），作为阶段时间与成交时间。"""
    codes = {str(e.get("code") or "") for e in (evidence or []) if isinstance(e, dict)}
    ms_list = [int(m.get("ms") or 0) for m in (messages or [])
               if str(m.get("code") or "") in codes]
    if not ms_list:
        ms_list = [int(m.get("ms") or 0) for m in (mails or [])
                   if str(m.get("code") or "") in codes]
    if not ms_list:
        cust = [int(m.get("ms") or 0) for m in (messages or [])
                if m.get("from") == "customer" and int(m.get("ms") or 0)]
        ms_list = cust[-1:]
    ms = max([x for x in ms_list if x] or [0])
    if not ms:
        return ""
    try:
        return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat(timespec="seconds")
    except (OSError, ValueError, OverflowError):
        return ""


def _apply_stage_gate(db, customer: Customer, opp: Opportunity, target: str,
                      result: dict, messages: list, mails: list | None = None) -> tuple[str, str]:
    """阶段硬性门槛（报价方案 / PI制作 / 客户付款）：

    · 有 KulonTool 报价动作 → 可判报价方案；有 PI 动作 → 可判 PI制作（即使聊天没提）
    · 无对应动作 → 聊天必须明确出现对应关键词，否则封顶在上一阶段
    """
    from . import pi_actions

    code = customer.fumeng_cust_code or ""
    name = customer.company or ""
    try:
        has_pi = pi_actions.has_pi(db, code, name)
        has_quote = pi_actions.has_quote(db, code, name)
    except Exception:  # noqa: BLE001
        has_pi = has_quote = False
    if has_pi:
        has_quote = True  # PI 必然由报价或直接制作，报价阶段成立

    # 有动作时允许直接提升到对应阶段
    if target in STAGES:
        idx = STAGES.index(target)
        if has_pi and idx < STAGES.index("PI制作"):
            return "PI制作", "KulonTool 已有 PI 制作动作"
        if has_quote and idx < STAGES.index("报价方案"):
            return "报价方案", "KulonTool 已有报价单动作"

    def _cap(stage_name: str, why: str) -> tuple[str, str]:
        cap_idx = STAGES.index(stage_name)
        cur_idx = STAGES.index(opp.stage)
        if cur_idx < cap_idx:
            return stage_name, why
        return opp.stage, why

    # 客户付款：报价方案 / PI制作阶段均可凭付款或先款后货证据推进
    # PI制作阶段用进入 PI 起的 45 天窗口；报价方案阶段用最近 45 天
    if target == "客户付款":
        if opp.stage not in ("报价方案", "PI制作"):
            return opp.stage, "仅报价方案/PI制作阶段可凭付款证据推进；当前阶段请由业务员手动确认付款"
        if opp.stage == "PI制作":
            pi_start = _ms(opp.stage_at or "") or (int(time.time() * 1000) - PI_PAY_WINDOW_MS)
        else:
            pi_start = int(time.time() * 1000) - PI_PAY_WINDOW_MS
        # 付款证据不得早于本周期起点，避免把上一单的付款记录当成本单付款
        cycle_start = _ms(opp.lifecycle_start or opp.created_at or "")
        if cycle_start:
            pi_start = max(pi_start, cycle_start)
        recent = [m for m in (messages or []) if int(m.get("ms") or 0) >= pi_start]
        hit = _kw(result, recent, PAY_WORDS)
        if not hit:
            for m in (mails or []):
                if m.get("from") != "customer" or int(m.get("ms") or 0) < pi_start:
                    continue
                if PAY_WORDS.search((m.get("subject") or "") + " " + (m.get("body") or "")):
                    hit = True
                    break
        if not hit:
            return opp.stage, "最近 45 天的聊天/邮件未出现明确付款或先款后货信息"
        return FINAL_STAGE, "报价方案/PI制作阶段且窗口内出现付款或先款后货证据"

    if target in ("PI制作", "客户付款"):
        if not has_pi and not _kw(result, messages, PI_WORDS):
            return _cap("报价方案", "无 PI 动作且聊天未明确提及 PI，封顶报价方案")
        if not has_quote and not _kw(result, messages, QUOTE_WORDS):
            return _cap("需求讨论", "无报价动作且聊天未提及报价，封顶需求讨论")
        return target, ("KulonTool PI 动作" if has_pi else "聊天明确提及 PI")
    if target == "报价方案":
        if not has_quote and not _kw(result, messages, QUOTE_WORDS):
            return _cap("需求讨论", "无报价动作且聊天未提及报价，封顶需求讨论")
        return target, ("KulonTool 报价动作" if has_quote else "聊天明确提及报价")
    return target, ""


def _process_customer(db, customer: Customer) -> str:
    wm = db.get(AiWatermark, customer.id)
    if wm is None:
        wm = AiWatermark(customer_id=customer.id, last_wa_time=0, last_mail_time=0,
                         updated_at=now_iso())
        db.add(wm)
        db.flush()

    last_comm = max(_ms(customer.last_wa_at or ""), _ms(customer.last_mail_at or ""))
    last_done = max(wm.last_wa_time or 0, wm.last_mail_time or 0)
    if last_comm and last_comm <= last_done:
        customer.last_ai_at = now_iso()
        return "skip"

    opp = (db.query(Opportunity)
           .filter(Opportunity.customer_id == customer.id)
           .order_by(Opportunity.id.desc()).first())
    # 复购：关单后客户再次询价/给型号数量/要 PI 或 PO/样品/替换供应商，或直接下了新订单，
    # 即开启新商机周期，不再要求必须超过 10 天；催货/物流/售后不建卡。
    cycle_since = 0
    order_signal = None
    repeat_signal = False
    if opp is not None and opp.status in ("won", "pool"):
        closed = _ms(opp.won_at or opp.pool_at or opp.updated_at or "")
        if closed and last_comm > closed:
            closed_day = datetime.fromtimestamp(closed / 1000).strftime("%Y-%m-%d")
            order_signal = _new_order_after(db, customer, closed_day)
            after = _wa_messages(db, customer, since=closed, limit=200)
            repeat_signal = _repeat_signal(after)
            if order_signal is not None or repeat_signal:
                cycle_since = closed
                opp = None
                wm.last_wa_time = 0
                wm.last_mail_time = 0

    # 只有订单、没有可分析的复购聊天：直接用订单兜底建卡（业绩归订单日归属人）
    if opp is None and order_signal is not None and not repeat_signal:
        if _create_order_cycle(db, customer, order_signal) is not None:
            customer.last_ai_at = now_iso()
            wm.last_wa_time = _ms(customer.last_wa_at or "")
            wm.last_mail_time = _ms(customer.last_mail_at or "") or wm.last_mail_time
            wm.updated_at = now_iso()
            return "detected"

    # 未付款商机：业绩归客户当前负责人账号的在职人（按账号，不看区域/WhatsApp 接入人）
    if opp is not None and opp.status == "opp":
        owner_user = customer.owner or opp.owner
        cur = (staff_at(db, owner_user.username, date.today().isoformat(), fallback_last=True)
               if owner_user else None)
        if cur and cur.id != opp.credit_staff_id:
            opp.prev_credit_staff_id = opp.credit_staff_id
            opp.credit_since = (first_chat_day(db, customer, cur.joined_at or "")
                                or datetime.now().strftime("%Y-%m-%d"))
            opp.credit_staff_id = cur.id

    # 已进入客户付款 / 已赢单：停止自动分析，付款后的沟通不再推进阶段
    if opp is not None and (opp.status == "won" or opp.stage == FINAL_STAGE):
        if (wm.last_wa_time or 0) < _ms(customer.last_wa_at or ""):
            wm.last_wa_time = _ms(customer.last_wa_at or "")
        if (wm.last_mail_time or 0) < _ms(customer.last_mail_at or ""):
            wm.last_mail_time = _ms(customer.last_mail_at or "")
        customer.last_ai_at = now_iso()
        wm.updated_at = now_iso()
        return "won_stop"

    # 业务员人工修正阶段后 N 天内，AI 不自动改回；之后有新消息才恢复自动判断
    if opp is not None and (opp.manual_stage_at or ""):
        corrected = _ms(opp.manual_stage_at) or 0
        lock_ms = int(_ai_cfg().get("lock_days", 4) or 4) * 86400 * 1000
        if corrected and int(time.time() * 1000) - corrected < lock_ms:
            if (wm.last_wa_time or 0) < _ms(customer.last_wa_at or ""):
                wm.last_wa_time = _ms(customer.last_wa_at or "")
            if (wm.last_mail_time or 0) < _ms(customer.last_mail_at or ""):
                wm.last_mail_time = _ms(customer.last_mail_at or "")
            customer.last_ai_at = now_iso()
            wm.updated_at = now_iso()
            return "manual_lock"

    pay_mails = None
    if opp is None:
        # 识别窗口：新客户看最近 60 天；老客户看最近 30 天（复购再看关单日之后）
        window_days = 30 if customer.customer_kind == "old" else 60
        since_detect = max(cycle_since, int(time.time() * 1000) - window_days * 86400 * 1000)
        messages = _wa_messages_recent(db, customer, since=since_detect, limit=200)
    elif opp.stage == "PI制作":
        # PI 阶段：从进入 PI制作那一刻起 N 天窗口（最多 M 条）+ 最近 K 封客户邮件
        pi_days = int(_ai_cfg().get("pi_window_days", 45) or 45)
        pi_max = int(_ai_cfg().get("pi_max_msgs", 80) or 80)
        pi_start = _ms(opp.stage_at or "") or int(time.time() * 1000)
        if int(time.time() * 1000) - pi_start > pi_days * 86400 * 1000:
            if (wm.last_wa_time or 0) < _ms(customer.last_wa_at or ""):
                wm.last_wa_time = _ms(customer.last_wa_at or "")
            wm.last_mail_time = _ms(customer.last_mail_at or "") or wm.last_mail_time
            customer.last_ai_at = now_iso()
            wm.updated_at = now_iso()
            return "pi_window_expired"
        messages = _wa_messages_recent(db, customer, since=pi_start, limit=pi_max)
        pay_mails = _pi_customer_mails(customer, pi_start,
                                       int(_ai_cfg().get("mails", 3) or 3))
    else:
        # 其他阶段：本周期内的最近 N 条消息（窗口不早于本周期起点）
        messages = _wa_messages_recent(
            db, customer, since=_ms(opp.lifecycle_start or opp.created_at or ""),
            limit=int(_ai_cfg().get("window", 30) or 30))

    # 只有「客户有新消息 / 新邮件」才调用 AI；我方单独发消息不触发，避免白烧 Token
    new_customer = any(m.get("from") == "customer"
                       and int(m.get("ms") or 0) > (wm.last_wa_time or 0)
                       for m in messages)
    new_mail = (_ms(customer.last_mail_at or "") or 0) > (wm.last_mail_time or 0)
    if not (new_customer or new_mail):
        if messages:
            wm.last_wa_time = max(wm.last_wa_time or 0, max(m["ms"] for m in messages))
        wm.last_mail_time = _ms(customer.last_mail_at or "") or wm.last_mail_time
        customer.last_ai_at = now_iso()
        wm.updated_at = now_iso()
        return "no_customer_msg"

    if opp is None:
        if not customer.owner_id:
            customer.last_ai_at = now_iso()
            wm.updated_at = now_iso()
            return "no_owner"
        thread = fumeng_mail.recent_thread(cust_id=customer.external_id or "",
                                           email=customer.email or "", limit=15)
        # 自动回复/休假/营销模板不算采购意向
        real_mails = [m for m in thread
                      if m.get("from") != "customer"
                      or not noise.is_auto_reply((m.get("subject") or "") + " "
                                                 + (m.get("body") or ""))]
        wa_in = sum(1 for m in messages if m.get("from") == "customer")
        wa_out = sum(1 for m in messages if m.get("from") == "salesperson")
        mail_in = sum(1 for m in real_mails if m.get("from") == "customer")
        mail_out = sum(1 for m in real_mails if m.get("from") == "salesperson")
        # 双向互动硬门槛：客户有发言 + 我方有回应（任一渠道），且客户证据至少 2 条
        two_way = (wa_in >= 2 and wa_out >= 1) or (mail_in >= 1 and mail_out >= 1)
        if not two_way:
            customer.last_ai_at = now_iso()
            if messages:
                wm.last_wa_time = max(m["ms"] for m in messages)
            wm.updated_at = now_iso()
            return "no_twoway"
        db.commit()  # AI 调用前释放 SQLite 写锁，避免阻塞其它同步
        result = opportunity_ai.detect(_customer_dict(customer), real_mails, messages)
        db.flush()
        applied = False
        is_old = customer.customer_kind == "old"
        # 老客户硬门槛：本轮必须出现采购信号，纯寒暄/祝福不建商机
        signal_ok = _purchase_signal(messages, real_mails) if is_old else True
        if result.get("level") in ("A", "B", "C") and signal_ok:
            now = now_iso()
            st = attribution_staff(db, customer)
            # 建卡直接采用 AI 判断的最高阶段（允许跳级）；「客户付款」建卡时不上，最高封顶到 PI制作
            ai_stage = str(result.get("stage") or "").strip()
            if ai_stage == "客户付款":
                init_stage = "PI制作"
            elif ai_stage in STAGES[:3]:
                init_stage = ai_stage
            else:
                init_stage = "需求讨论"
            opp = Opportunity(
                customer_id=customer.id, owner_id=customer.owner_id,
                credit_staff_id=st.id if st else None,
                credit_since=datetime.now().strftime("%Y-%m-%d"),
                stage=init_stage, tier=3, status="opp",
                lifecycle_start=now, stage_at=now,
                opp_note=result.get("note") or result.get("reason") or "",
                lifecycle_reason="AI 识别为商机",
                match=int(result.get("score") or 0),
                rating=("A" if customer.customer_kind == "old"
                        else str(result.get("level") or "")[:4]),
                approval_status="approved",
                created_at=now, updated_at=now,
            )
            db.add(opp)
            db.flush()
            customer.status = "opp"
            applied = True
        if is_old and not signal_ok:
            result["reason"] = ("老客户本轮只有寒暄/问候，未出现型号、数量、价格、PO、样品、交期等采购信号，"
                                "不建商机；已记为一次“已联系”。原判定：" + str(result.get("reason") or ""))
        _save_judgement(db, customer=customer, opp=opp, kind=("social" if is_old and not signal_ok else "detect"),
                        result=result,
                        evidence={"level": result.get("level"), "signals": result.get("signals"),
                                  "missingInfo": result.get("missingInfo"),
                                  "purchaseSignal": signal_ok},
                        model="deepseek-flash", applied=applied)
        if applied:
            _log_opp(db, opp, f"AI 识别为 {result.get('level')} 级商机：{result.get('reason','')}")
            key = str(result.get("industryKey") or "")
            if key and not (customer.industry or "").strip():
                customer.industry_key = key
                customer.industry = INDUSTRY_CN.get(key, key)
                customer.industry_source = "ai"
        # 聊天优先建卡成功后，再把成交后的新订单挂到这张卡上（补金额/订单号/成交时间）
        if applied and order_signal is not None:
            _attach_order(db, opp, order_signal, customer)
        elif not applied and order_signal is not None:
            # 聊天没有判出商机，但客户确实下了新订单 → 用订单兜底，避免漏单
            if _create_order_cycle(db, customer, order_signal) is not None:
                customer.last_ai_at = now_iso()
        customer.last_ai_at = now_iso()
    elif opp.status == "opp" and opp.stage in STAGE_NEXT:
        if not messages and not pay_mails:
            wm.updated_at = now_iso()
            return "no_new_msg"
        if messages:
            _enrich_opp(db, customer, opp, messages)
        db.commit()  # AI 调用前释放 SQLite 写锁
        result = opportunity_ai.advance(opp.stage, messages, pay_mails)
        target = str(result.get("stage") or "")
        conf = float(result.get("confidence") or 0)
        # 报价/PI 阶段必须有客观依据：KulonTool 动作 或 聊天明确关键词
        target, gate = _apply_stage_gate(db, customer, opp, target, result, messages, pay_mails)
        cur_idx = STAGES.index(opp.stage)
        target_idx = STAGES.index(target) if target in STAGES else -1
        applied = (conf >= _threshold()
                   and (bool(result.get("evidence")) or bool(pay_mails))
                   and target_idx > cur_idx)
        reason = str(result.get("reason") or "")
        if gate:
            reason = f"{reason}（PI 门槛：{gate}）"
        _save_judgement(db, customer=customer, opp=opp, kind="stage", result=result,
                        evidence={"target": target, "evidence": result.get("evidence")},
                        model="deepseek-flash", applied=applied)
        if applied:
            # 允许跳级：聊天证据到哪个阶段就直接进入哪个阶段，不再逐级补位
            now = now_iso()
            # 阶段时间以证据消息/邮件时间为准，AI 判定时刻另存 ai_stage_at
            stage_time = _evidence_time(result.get("evidence"), messages, pay_mails) or now
            # 证据时间不得早于本周期起点：AI 若引用了上一周期的旧消息，按本次判定时刻记录
            cycle_start_iso = opp.lifecycle_start or opp.created_at or ""
            if cycle_start_iso and _ms(stage_time) and _ms(stage_time) < _ms(cycle_start_iso):
                stage_time = now
            opp.stage = target
            opp.stage_at = stage_time
            opp.updated_at = now
            opp.ai_stage_confidence = str(conf)[:10]
            opp.ai_stage_reason = reason[:2000]
            opp.ai_stage_evidence = json.dumps(result.get("evidence"), ensure_ascii=False)[:4000]
            opp.ai_stage_at = now
            _log_opp(db, opp, f"AI 推进到「{target}」：{reason}", target)
            if target == FINAL_STAGE:
                # 成交业绩归「成交时该账号的持有人」，按成交时间判定，不看区域/接入人
                credit_day = (stage_time or now)[:10]
                owner_user = customer.owner or opp.owner
                st = (staff_at(db, owner_user.username, credit_day, fallback_last=True)
                      if owner_user else None)
                if st:
                    opp.credit_staff_id = st.id
                    opp.credit_since = credit_day
                opp.status = "won"
                opp.won_at = stage_time
                opp.alert_closed = True
                customer.status = "won"
                _log_opp(db, opp, "客户付款完成，商机赢单", target)
        customer.last_ai_at = now_iso()
    elif messages:
        _enrich_opp(db, customer, opp, messages)

    # 已分析过的消息直接推进水位：下一轮只处理更新的消息，绝不回看旧消息
    if messages:
        wm.last_wa_time = max(wm.last_wa_time or 0, max(m["ms"] for m in messages))
    wm.last_mail_time = _ms(customer.last_mail_at or "") or wm.last_mail_time
    wm.updated_at = now_iso()
    return "done"


def review_bc(limit: int = 120) -> dict:
    """每日评级复查：对进行中的 B/C 商机按最新证据重新评级（不删除数据）。"""
    if not enabled() or not DEEPSEEK_API_KEY:
        return {"skipped": True}
    db = SessionLocal()
    stats = {"scanned": 0, "changed": 0, "to_d": 0, "errors": 0}
    try:
        rows = (db.query(Opportunity, Customer)
                .join(Customer, Customer.id == Opportunity.customer_id)
                .filter(Opportunity.status == "opp",
                        Opportunity.stage.in_(("需求讨论", "报价方案")),
                        Opportunity.rating.in_(("B", "C")),
                        Customer.customer_kind != "old")
                .order_by(Opportunity.updated_at.asc()).limit(limit).all())
        since = int(time.time() * 1000) - 60 * 86400 * 1000
        for opp, c in rows:
            stats["scanned"] += 1
            messages = _wa_messages(db, c, since=since, limit=200)
            thread = fumeng_mail.recent_thread(cust_id=c.external_id or "",
                                               email=c.email or "", limit=15)
            real = [m for m in thread
                    if m.get("from") != "customer"
                    or not noise.is_auto_reply((m.get("subject") or "") + " "
                                               + (m.get("body") or ""))]
            wa_in = sum(1 for m in messages if m.get("from") == "customer")
            wa_out = sum(1 for m in messages if m.get("from") == "salesperson")
            mail_in = sum(1 for m in real if m.get("from") == "customer")
            mail_out = sum(1 for m in real if m.get("from") == "salesperson")
            if not ((wa_in >= 2 and wa_out >= 1) or (mail_in >= 1 and mail_out >= 1)):
                continue
            try:
                db.commit()
                res = opportunity_ai.detect(_customer_dict(c), real, messages)
            except opportunity_ai.AIError as exc:
                db.rollback()
                stats["errors"] += 1
                log.warning("评级复查失败 customer=%s: %s", c.id, exc)
                continue
            level = str(res.get("level") or "").upper()[:1]
            if level not in ("A", "B", "C", "D"):
                continue
            if level != (opp.rating or ""):
                old = opp.rating or ""
                opp.rating = level
                opp.updated_at = now_iso()
                _log_opp(db, opp, f"评级复查：{old} → {level}。{res.get('reason','')}")
                stats["changed"] += 1
                if level == "D":
                    stats["to_d"] += 1
            db.commit()
    finally:
        db.close()
    log.info("评级复查完成：%s", stats)
    return stats


def review_loop() -> None:
    """每天 03:00 复查一次 B/C 商机评级。"""
    time.sleep(180)
    while True:
        nxt = time.localtime()
        target = time.mktime((nxt.tm_year, nxt.tm_mon, nxt.tm_mday + 1, 3, 0, 0, 0, 0, -1))
        time.sleep(max(60, target - time.time()))
        try:
            review_bc()
        except Exception as exc:  # noqa: BLE001
            log.warning("评级复查循环失败：%s", exc)


def run_cycle(limit: int = MAX_PER_CYCLE) -> dict:
    if not enabled():
        return {"skipped": "AI 自动化已停用"}
    if not DEEPSEEK_API_KEY:
        return {"error": "未配置 DEEPSEEK_API_KEY"}
    if not _LOCK.acquire(blocking=False):
        return {"skipped": "上一轮仍在运行"}
    db = SessionLocal()
    stats = {"customers": 0, "detected": 0, "advanced": 0, "errors": 0,
             "ingest": {}, "startedAt": now_iso()}
    try:
        auto_count = db.query(Customer).filter(Customer.origin == "auto").count()
        stats["ingest"] = customer_pipeline.ingest(db, days=30 if auto_count == 0 else 3)
        rows = (db.query(Customer)
                .filter(Customer.origin == "auto", Customer.is_deleted.is_(False))
                .order_by(Customer.last_ai_at.asc(), Customer.id.asc())
                .limit(limit).all())
        for c in rows:
            try:
                opp_before = (db.query(Opportunity)
                              .filter(Opportunity.customer_id == c.id)
                              .order_by(Opportunity.id.desc()).first())
                stage_before = opp_before.stage if opp_before else ""
                state = _process_customer(db, c)
                db.commit()
                if state == "done":
                    stats["customers"] += 1
                    opp_after = (db.query(Opportunity)
                                 .filter(Opportunity.customer_id == c.id)
                                 .order_by(Opportunity.id.desc()).first())
                    if opp_before is None and opp_after is not None:
                        stats["detected"] += 1
                    elif opp_after is not None and opp_after.stage != stage_before:
                        stats["advanced"] += 1
            except opportunity_ai.AIError as exc:
                db.rollback()
                stats["errors"] += 1
                log.warning("AI 判定失败 customer=%s: %s", c.id, exc)
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                stats["errors"] += 1
                log.warning("自动化异常 customer=%s: %s", c.id, exc)
        stats["finishedAt"] = now_iso()
    finally:
        db.close()
        _LOCK.release()
        _STATE.update({"last_at": time.time(), "last_result": stats})
    return stats


def kick(delay: float = 3.0) -> None:
    """归属变更后立即触发一轮分析；上一轮未结束或 2 分钟内已触发过时自动跳过。"""
    global _KICK_TS
    now = time.time()
    if now - _KICK_TS < 120:
        return
    _KICK_TS = now

    def _run():
        time.sleep(delay)
        try:
            run_cycle()
        except Exception as exc:  # noqa: BLE001
            log.warning("立即分析失败：%s", exc)

    threading.Thread(target=_run, daemon=True).start()


def last_result() -> dict:
    return dict(_STATE["last_result"])


def _ai_interval() -> int:
    """AI 循环间隔（秒）：默认 90 分钟，可在管理员「自动化」页调整。"""
    try:
        from . import automation_config
        return max(30, int(automation_config.get("ai", "interval") or AI_DEFAULT_INTERVAL))
    except Exception:  # noqa: BLE001
        return AI_DEFAULT_INTERVAL


def _next_slot_ts(now: float | None = None, interval: int | None = None) -> float:
    """下一个 AI 分析时点：09:00–24:00 内按间隔对齐（24:00 视为次日 00:00）。"""
    now = time.time() if now is None else now
    step = max(30, int(interval or _ai_interval()))
    day = datetime.fromtimestamp(now).date()
    start = AI_DAY_START_MIN * 60
    end = AI_DAY_END_MIN * 60
    for offset in (0, 1):
        base = datetime(day.year, day.month, day.day) + timedelta(days=offset)
        sec = start
        while sec <= end:
            ts = (base + timedelta(seconds=sec)).timestamp()
            if ts > now + 1:
                return ts
            sec += step
    return now + step


def automation_loop() -> None:
    time.sleep(90)
    while True:
        now = time.time()
        nxt = _next_slot_ts(now)
        time.sleep(max(5, nxt - now))
        try:
            res = run_cycle()
            if res.get("customers"):
                log.info("AI 自动化：处理 %s 个客户，新增商机 %s，阶段推进 %s",
                         res.get("customers"), res.get("detected"), res.get("advanced"))
        except Exception as exc:  # noqa: BLE001
            log.warning("AI 自动化循环失败：%s", exc)
