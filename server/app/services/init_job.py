"""历史数据初始化：WhatsApp 补 90 天 → 客户聚合 → 批量 AI 识别（A/B 先建商机，C 后建）。"""
import json
import logging
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from ..config import DATA_DIR
from ..database import SessionLocal
from ..models import Customer, Opportunity, OpportunityLog
from ..services import (customer_pipeline, fumeng_mail, noise, opportunity_ai,
                        whatsapp)
from ..utils import now_iso

log = logging.getLogger("kulon.init")

STATE_FILE = Path(DATA_DIR) / "init_state.json"
BATCH = 8
_LOCK = threading.Lock()
_PAUSE = threading.Event()
_THREAD = None
_TARGET_IDS: list[int] = []
_C_RESULTS: list[tuple[int, dict]] = []

_STATE = {
    "status": "idle",      # idle / running / paused / done / error
    "phase": "",           # wa / ingest / ab / c / done
    "total": 0,
    "done": 0,
    "created": 0,
    "ab": 0,
    "c": 0,
    "skipped": 0,
    "errors": 0,
    "cursor": 0,
    "message": "",
    "startedAt": "",
    "finishedAt": "",
}


def _load():
    try:
        raw = json.loads(STATE_FILE.read_text("utf-8"))
        for k in _STATE:
            if k in raw:
                _STATE[k] = raw[k]
        if _STATE["status"] == "running":
            _STATE["status"] = "paused"
            _STATE["message"] = "服务重启，初始化已暂停，可重新开始"
    except (OSError, ValueError):
        pass


def _save():
    try:
        STATE_FILE.write_text(json.dumps(_STATE, ensure_ascii=False), "utf-8")
    except OSError:
        pass


def status() -> dict:
    with _LOCK:
        out = dict(_STATE)
    out["running"] = bool(_THREAD and _THREAD.is_alive())
    return out


def start() -> dict:
    global _THREAD
    with _LOCK:
        if _THREAD and _THREAD.is_alive():
            return dict(_STATE)
        if _STATE["status"] == "done":
            _STATE.update({"status": "idle", "phase": "", "done": 0, "created": 0,
                           "ab": 0, "c": 0, "skipped": 0, "errors": 0, "cursor": 0,
                           "total": 0})
            _TARGET_IDS.clear()
            _C_RESULTS.clear()
        _PAUSE.clear()
        _STATE["status"] = "running"
        _STATE["message"] = "正在启动…"
        if not _STATE["startedAt"] or _STATE["status"] == "idle":
            _STATE["startedAt"] = now_iso()
        _STATE["finishedAt"] = ""
        _save()
        _THREAD = threading.Thread(target=_worker, name="init-job", daemon=True)
        _THREAD.start()
    return status()


def pause() -> dict:
    _PAUSE.set()
    with _LOCK:
        if _STATE["status"] == "running":
            _STATE["status"] = "paused"
            _STATE["message"] = "已暂停，当前批次结束后停止"
            _save()
    return status()


def _ms(iso: str) -> int:
    if not iso:
        return 0
    try:
        return int(datetime.fromisoformat(iso).timestamp() * 1000)
    except ValueError:
        return 0


def _batch_input(db, customers: list[Customer]) -> list[dict]:
    from . import automation

    since = int((datetime.now() - timedelta(days=90)).timestamp() * 1000)
    items = []
    for c in customers:
        thread = fumeng_mail.recent_thread(cust_id=c.external_id or "",
                                           email=c.email or "", limit=15)
        thread = [m for m in thread
                  if m.get("from") != "customer"
                  or not noise.is_auto_reply((m.get("subject") or "") + " "
                                             + (m.get("body") or ""))]
        try:
            msgs = automation._wa_messages(db, c, since=since, limit=200)
        except Exception:  # noqa: BLE001
            msgs = []
        mail_summary = " | ".join(
            f"{m.get('time','')} [{'客户' if m.get('from') == 'customer' else '我方'}] "
            f"{m.get('subject','')}: {(m.get('body') or '')[:120]}"
            for m in thread)
        chat_summary = " | ".join(
            f"{m.get('time','')} {m.get('from')}: {(m.get('text') or '')[:100]}"
            for m in msgs)
        wa_in = sum(1 for m in msgs if m.get("from") == "customer")
        wa_out = sum(1 for m in msgs if m.get("from") == "salesperson")
        mail_in = sum(1 for m in thread if m.get("from") == "customer")
        mail_out = sum(1 for m in thread if m.get("from") == "salesperson")
        items.append({
            "company": c.company or "",
            "country": c.country or "",
            "industry": c.industry or "",
            "archive": "已建档" if c.archive_status == "archived" else "待建档",
            "mailSummary": mail_summary,
            "chatSummary": chat_summary,
            # 双向互动 + 客户证据足够，才允许 AI 判定商机
            "hasContent": (wa_in >= 2 and wa_out >= 1) or (mail_in >= 1 and mail_out >= 1),
        })
    return items


def _create_opp(db, customer: Customer, result: dict) -> bool:
    from .automation import INDUSTRY_CN

    if not customer.owner_id:
        return False
    now = now_iso()
    level = str(result.get("level") or "").upper()
    if level not in ("A", "B", "C"):
        return False
    if customer.customer_kind == "old":
        level = "A"  # 老客户（有孚盟历史订单）商机评级统一为 A
    opp = Opportunity(
        customer_id=customer.id, owner_id=customer.owner_id,
        stage="需求讨论", tier=3, status="opp",
        lifecycle_start=now, stage_at=now,
        opp_note=(result.get("note") or result.get("reason") or "")[:2000],
        lifecycle_reason="AI识别为商机且按系统默认成交周期3天决定",
        match=int(result.get("score") or 0),
        rating=level,
        approval_status="approved",
        created_at=now, updated_at=now,
    )
    db.add(opp)
    db.flush()
    customer.status = "opp"
    customer.match = opp.match
    customer.rating = level
    customer.last_ai_at = now
    key = str(result.get("industryKey") or "")
    if key and not (customer.industry or "").strip():
        customer.industry_key = key
        customer.industry = INDUSTRY_CN.get(key, key)
        customer.industry_source = "ai"
    db.add(OpportunityLog(opportunity_id=opp.id, type="ai", stage="需求讨论",
                          text=f"AI 识别为 {level} 级商机：{opp.opp_note}"[:2000],
                          operator_id=None, at=now))
    return True


def _targets(db) -> list[int]:
    sub = db.query(Opportunity.customer_id)
    rows = (db.query(Customer)
            .filter(Customer.origin == "auto", Customer.is_deleted.is_(False),
                    Customer.owner_id.isnot(None), ~Customer.id.in_(sub))
            .order_by(Customer.last_wa_at.desc(), Customer.last_mail_at.desc(),
                      Customer.id.desc()).all())
    return [c.id for c in rows if not noise.is_noise_customer(c.email or "", c.company or "")]


def _worker():
    from . import automation

    db = SessionLocal()
    prev_ai = automation.enabled()
    automation.set_enabled(False)  # 初始化期间暂停日常 AI 循环，避免重复建商机
    try:
        # 1. WhatsApp 补到 90 天
        if _STATE["phase"] in ("", "wa"):
            _STATE["phase"] = "wa"
            _STATE["message"] = "正在补抓 WhatsApp 最近 90 天…"
            _save()
            try:
                res = whatsapp.sync_days(db, 90)
                _STATE["message"] = f"WhatsApp 已补抓 {res.get('new', 0)} 条新消息"
            except Exception as exc:  # noqa: BLE001
                _STATE["errors"] += 1
                log.warning("WhatsApp 90 天补抓失败：%s", exc)
            _save()

        # 2. 聚合近 90 天邮件 / 聊天
        if not _PAUSE.is_set():
            _STATE["phase"] = "ingest"
            _STATE["message"] = "正在聚合近 90 天客户数据…"
            _save()
            try:
                customer_pipeline.ingest(db, days=90)
            except Exception as exc:  # noqa: BLE001
                _STATE["errors"] += 1
                log.warning("90 天客户聚合失败：%s", exc)
            _save()

        # 3. 目标客户
        if not _TARGET_IDS and not _PAUSE.is_set():
            _TARGET_IDS[:] = _targets(db)
            _STATE["total"] = len(_TARGET_IDS)
            _STATE["message"] = f"待识别客户 {len(_TARGET_IDS)} 个"
            _save()

        # 4. A/B 优先识别（C 结果先缓存，最后统一建卡）
        _STATE["phase"] = "ab"
        while _STATE["cursor"] < len(_TARGET_IDS):
            if _PAUSE.is_set():
                _STATE["status"] = "paused"
                _STATE["message"] = "已暂停，进度已保存"
                _save()
                return
            ids = _TARGET_IDS[_STATE["cursor"]:_STATE["cursor"] + BATCH]
            rows = db.query(Customer).filter(Customer.id.in_(ids)).all()
            by_id = {c.id: c for c in rows}
            ordered = [by_id[i] for i in ids if i in by_id]
            if not ordered:
                _STATE["cursor"] += len(ids)
                continue
            items = _batch_input(db, ordered)
            results = opportunity_ai.detect_batch(items, batch_size=BATCH)
            for c, r, it in zip(ordered, results, items):
                if not it.get("hasContent"):
                    _STATE["skipped"] += 1
                    continue
                if not r:
                    _STATE["skipped"] += 1
                    continue
                level = r.get("level")
                if level in ("A", "B"):
                    if _create_opp(db, c, r):
                        _STATE["created"] += 1
                        _STATE["ab"] += 1
                    else:
                        _STATE["skipped"] += 1
                elif level == "C":
                    _C_RESULTS.append((c.id, r))
                else:
                    _STATE["skipped"] += 1
            db.commit()
            _STATE["cursor"] += len(ids)
            _STATE["done"] = _STATE["cursor"]
            _STATE["message"] = (f"已识别 {_STATE['done']}/{_STATE['total']}，"
                                 f"新增商机 {_STATE['created']}")
            _save()

        # 5. C 级建卡（不再调用 AI）
        _STATE["phase"] = "c"
        _STATE["message"] = f"正在为 {len(_C_RESULTS)} 个 C 级客户建商机…"
        _save()
        for cid, r in _C_RESULTS:
            if _PAUSE.is_set():
                _STATE["status"] = "paused"
                _save()
                return
            c = db.get(Customer, cid)
            if c and _create_opp(db, c, r):
                _STATE["created"] += 1
                _STATE["c"] += 1
        db.commit()

        _STATE["phase"] = "done"
        _STATE["status"] = "done"
        _STATE["finishedAt"] = now_iso()
        _STATE["message"] = (f"完成：识别 {_STATE['total']} 个客户，新增商机 {_STATE['created']} 个"
                             f"（A/B {_STATE['ab']}，C {_STATE['c']}）")
        _save()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        _STATE["status"] = "error"
        _STATE["message"] = f"初始化失败：{exc}"
        _STATE["errors"] += 1
        log.warning("初始化失败：%s", exc)
        _save()
    finally:
        db.close()
        automation.set_enabled(prev_ai)


_load()
