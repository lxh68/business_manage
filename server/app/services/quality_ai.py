"""管理员四维沟通质量分析（仅管理员手动触发，不打分）。

按三个流程分别分析：
- 报价方案：从最初消息到「推进到报价方案」的证据消息（含）；
- PI制作：从上一流程证据消息之后开始，到「推进到 PI制作」的证据消息（含）；
- 客户付款：从上一流程证据消息之后开始，到「推进到客户付款」的证据消息（含）。

每个流程输出专业性/友好性/及时性/客户反馈四个维度的观察结论、原文证据、改进建议，
以及综合结论与优先改进项。同一商机同一流程 24 小时内复用结果。
"""
import hashlib
import json
import threading
import time
from datetime import datetime
from pathlib import Path

from sqlalchemy import or_

from ..config import DATA_DIR
from ..models import (AiJudgement, Customer, Opportunity, OpportunityLog,
                      WaMessage)
from . import fumeng_mail, opportunity_ai, whatsapp

CACHE_FILE = Path(DATA_DIR) / "quality_analysis.json"
CACHE_TTL = 24 * 3600
MSG_LIMIT = 80
MAIL_LIMIT = 3
_CACHE_LOCK = threading.Lock()

FLOWS = [
    {"key": "quote", "stage": "报价方案", "label": "报价方案"},
    {"key": "pi", "stage": "PI制作", "label": "PI制作"},
    {"key": "pay", "stage": "客户付款", "label": "客户付款"},
]
FLOW_KEYS = [f["key"] for f in FLOWS]

DIMENSIONS = [
    ("professional", "专业性"),
    ("friendly", "友好性"),
    ("timely", "及时性"),
    ("feedback", "客户反馈"),
]
# 模型有时用中文名或英文近义词做 key，归一化时全部兼容
DIM_ALIASES = {
    "professional": ("professional", "profession", "professionalism", "专业", "专业性", "专业度"),
    "friendly": ("friendly", "friendliness", "friend", "友好", "友好性", "友好度", "亲和力"),
    "timely": ("timely", "timeliness", "time", "及时", "及时性", "响应速度", "响应及时性"),
    "feedback": ("feedback", "customer_feedback", "customer", "客户反馈", "客户回应", "客户反应"),
}

SYSTEM = """你是 KULON 的外贸销售管理教练。请根据业务员与客户在「本流程」内的一对一沟通记录，从四个维度做诊断：
1. 专业性：产品型号/参数/认证/报价/PI/交期/付款条件是否准确完整；是否主动确认需求；面对异议是否给出方案而不是只回“OK”。
2. 友好性：称呼、问候、结束语、语气、耐心、共情；是否过度催促或冷淡；是否使用客户的语言。
3. 及时性：客户提问后的回复间隔、最长未回复时长、跟进频率。判定标准：客户消息在 10 分钟内回复即为及时；若全部及时，直接给正面结论（例如“客户提问均在 10 分钟内回复，及时性好”），不要留空。
4. 客户反馈：客户是否主动提问、补充信息、要报价、要 PI、谈付款；是否出现拒绝、投诉、比价、长期沉默；客户的问题是否被解决。

要求：
- 必须输出 4 组扁平字段：professional_* / friendly_* / timely_* / feedback_*，每组都要有 summary，一个都不能少。
- 只分析本流程范围内的沟通，不要引用流程之外的信息。
- 即使某维度证据较少，也要基于现有消息给出结论，不能留空。
- 不打分、不评级，只给观察结论 + 原文证据 + 改进建议。
- 每个维度 1~2 句结论；quotes 1~3 条，写成“时间 谁：原文”（可截断）；suggestions 1~3 条。
- 中文输出，客户原话可保留原文语言；语言精简，不要复述大段聊天。
- 只输出一个扁平 JSON 对象，不要嵌套、不要任何解释文字。
"""

SCHEMA = """{
  "professional_summary": "观察结论",
  "professional_quotes": ["2026-11-30 23:57 业务员：原文"],
  "professional_suggestions": ["改进建议"],
  "friendly_summary": "", "friendly_quotes": [""], "friendly_suggestions": [""],
  "timely_summary": "", "timely_quotes": [""], "timely_suggestions": [""],
  "feedback_summary": "", "feedback_quotes": [""], "feedback_suggestions": [""],
  "conclusion": "综合结论（120 字以内）",
  "priority": ["优先改进项 1", "优先改进项 2"]
}"""

REPAIR_SYSTEM = "你是 KULON 的沟通分析补全助手。只补齐请求的维度，只输出扁平 JSON，不要解释。"
REPAIR = """上一次输出缺少以下维度：{names}。
请只补齐这些字段（扁平 JSON，不要嵌套）：{fields}
只输出 JSON，不要解释。"""


def _ms(iso: str) -> int:
    if not iso:
        return 0
    try:
        d = datetime.fromisoformat(str(iso).strip().replace("Z", "+00:00"))
    except ValueError:
        return 0
    try:
        return int(d.timestamp() * 1000)
    except (OSError, OverflowError, ValueError):
        return 0


def _load_cache() -> dict:
    try:
        raw = json.loads(CACHE_FILE.read_text("utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_cache(rows: dict) -> None:
    try:
        CACHE_FILE.write_text(json.dumps(rows, ensure_ascii=False), "utf-8")
    except OSError:
        pass


def _evidence(rows) -> list:
    out = []
    for ev in rows or []:
        if not isinstance(ev, dict):
            continue
        quote = str(ev.get("quote") or "").strip()
        if not quote:
            continue
        out.append({
            "who": str(ev.get("who") or "")[:8],
            "time": str(ev.get("time") or "")[:20],
            "quote": quote[:300],
        })
    return out[:3]


def _pick_dim(data: dict, key: str) -> dict:
    aliases = DIM_ALIASES.get(key, (key,))
    for alias in aliases:
        if isinstance(data.get(alias), dict):
            return data[alias]
    for d in (data.get("dimensions") or []):
        if not isinstance(d, dict):
            continue
        raw_key = str(d.get("key") or "").strip().lower()
        raw_name = str(d.get("name") or "").strip()
        if raw_key in aliases or raw_name in aliases:
            return d
    return {}


def _quote_obj(text) -> dict:
    s = str(text or "").strip()
    if not s:
        return {}
    for sep in ("：", ":"):
        if sep in s:
            head, body = s.split(sep, 1)
            parts = head.split()
            who = parts[-1] if parts else ""
            tm = head[:-len(who)].strip() if who else head.strip()
            return {"who": who[:8], "time": tm[:20], "quote": body.strip()[:300]}
    return {"who": "", "time": "", "quote": s[:300]}


def _normalize(data: dict) -> dict:
    dimensions = []
    for key, name in DIMENSIONS:
        flat = data.get(f"{key}_summary")
        if isinstance(flat, str) and flat.strip():
            quotes = data.get(f"{key}_quotes") or data.get(f"{key}_evidence") or []
            suggestions = data.get(f"{key}_suggestions") or []
            dimensions.append({
                "key": key,
                "name": name,
                "summary": flat.strip()[:600],
                "evidence": [q for q in (_quote_obj(x) for x in quotes[:3]) if q],
                "suggestions": [str(s)[:200] for s in suggestions if str(s).strip()][:3],
            })
            continue
        d = _pick_dim(data, key)
        dimensions.append({
            "key": key,
            "name": name,
            "summary": str(d.get("summary") or d.get("conclusion") or "")[:600],
            "evidence": _evidence(d.get("evidence")),
            "suggestions": [str(s)[:200] for s in (d.get("suggestions") or []) if str(s).strip()][:3],
        })
    priority = [str(p)[:200] for p in (data.get("priority") or []) if str(p).strip()][:3]
    return {
        "dimensions": dimensions,
        "conclusion": str(data.get("conclusion") or "")[:800],
        "priority": priority,
    }


def flow_for_stage(stage: str) -> str:
    """当前阶段对应要分析的流程；需求讨论阶段还没有可分析的推进流程。"""
    for f in FLOWS:
        if f["stage"] == stage:
            return f["key"]
    return ""


def _stage_marks(db, opp: Opportunity) -> dict:
    """各阶段首次进入时间（毫秒）与推进依据：AI 判定记录 + 推进/人工修正日志。"""
    stage_names = [f["stage"] for f in FLOWS]
    marks = {}
    rows = (db.query(AiJudgement)
            .filter(AiJudgement.opportunity_id == opp.id, AiJudgement.kind == "stage",
                    AiJudgement.applied.is_(True))
            .order_by(AiJudgement.created_at.asc()).all())
    for r in rows:
        ms = _ms(r.created_at or "")
        if ms and r.stage in stage_names and r.stage not in marks:
            marks[r.stage] = {"ms": ms, "text": (r.reason or "")[:200]}

    logs = (db.query(OpportunityLog)
            .filter(OpportunityLog.opportunity_id == opp.id,
                    OpportunityLog.stage.in_(stage_names))
            .order_by(OpportunityLog.at.asc()).all())
    for r in logs:
        text = r.text or ""
        if not (text.startswith("AI 推进到「") or text.startswith("人工修正阶段")):
            continue
        ms = _ms(r.at or "")
        if not ms or r.stage not in stage_names:
            continue
        cur = marks.get(r.stage)
        if not cur or ms < cur["ms"]:
            marks[r.stage] = {"ms": ms, "text": text[:200]}

    # 老数据没有推进记录时，用当前阶段的 stage_at 兜底
    cur = _ms(opp.stage_at or "")
    if opp.stage in stage_names and opp.stage not in marks and cur:
        marks[opp.stage] = {"ms": cur, "text": (opp.ai_stage_reason or "")[:200]}
    return marks


def _flow_scope(marks: dict, index: int, opp: Opportunity) -> tuple[int, int, str, str]:
    """返回（起始毫秒, 截止毫秒, 不可用原因, 兜底说明）。截止含证据消息，下一流程从其之后开始。"""
    end = marks.get(FLOWS[index]["stage"]) or {}
    if not end.get("ms"):
        return 0, 0, f"该商机尚未推进到「{FLOWS[index]['label']}」", ""
    if index == 0:
        return 0, end["ms"], "", ""
    start = marks.get(FLOWS[index - 1]["stage"]) or {}
    if start.get("ms"):
        return start["ms"], end["ms"], "", ""
    # 老数据缺少上一阶段推进记录：退到更早的已知节点；都没有就从最早消息开始
    earlier = [m["ms"] for m in marks.values() if 0 < m["ms"] < end["ms"]]
    start_ms = max(earlier) if earlier else 0
    note = f"未找到「{FLOWS[index - 1]['label']}」推进记录，已从较早节点开始分析"
    return start_ms, end["ms"], "", note


def _flow_messages(db, customer: Customer, start_ms: int, end_ms: int) -> list:
    from . import customer_pipeline

    tails = customer_pipeline.wa_tails(db, customer)
    if not tails:
        return []
    conds = [WaMessage.cust_wa.like("%" + t) for t in tails]
    rows = (db.query(WaMessage)
            .filter(or_(*conds), WaMessage.msg_time > start_ms, WaMessage.msg_time <= end_ms)
            .order_by(WaMessage.msg_time.desc()).limit(MSG_LIMIT).all())
    rows.reverse()
    return [{
        "code": r.code,
        "ms": r.msg_time,
        "time": time.strftime("%Y-%m-%d %H:%M", time.localtime((r.msg_time or 0) / 1000)),
        "from": "customer" if r.receive_flag == 1 else "salesperson",
        "text": r.content or "",
        "acc": r.acc_name or "",
    } for r in rows]


def _flow_mails(customer: Customer, start_ms: int, end_ms: int) -> list:
    try:
        thread = fumeng_mail.recent_thread(cust_id=customer.external_id or "",
                                           email=customer.email or "", limit=MAIL_LIMIT * 4)
    except Exception:  # noqa: BLE001
        return []
    out = [m for m in thread
           if m.get("from") == "customer" and start_ms < int(m.get("ms") or 0) <= end_ms]
    return out[:MAIL_LIMIT]


def analyze(db, opp: Opportunity, customer: Customer, flow: str = "",
            refresh: bool = False) -> dict:
    """生成（或复用缓存）当前阶段对应流程的四维分析结果。"""
    if not flow:
        flow = flow_for_stage(opp.stage)
    if flow not in FLOW_KEYS:
        return {"available": False,
                "reason": "当前处于需求讨论阶段，尚未形成可分析的推进流程",
                "flow": "", "flowLabel": opp.stage, "from": "", "to": "",
                "note": "", "scope": {}}
    index = FLOW_KEYS.index(flow)
    marks = _stage_marks(db, opp)
    start_ms, end_ms, reason, note = _flow_scope(marks, index, opp)
    meta = {
        "flow": FLOWS[index]["key"],
        "flowLabel": FLOWS[index]["label"],
        "from": time.strftime("%Y-%m-%d %H:%M", time.localtime(start_ms / 1000)) if start_ms else "",
        "to": time.strftime("%Y-%m-%d %H:%M", time.localtime(end_ms / 1000)) if end_ms else "",
        "note": note,
    }
    if not end_ms:
        return {"available": False, "reason": reason, "scope": {}, **meta}

    messages = _flow_messages(db, customer, start_ms, end_ms)
    mails = _flow_mails(customer, start_ms, end_ms)
    if not messages and not mails and start_ms > 0:
        # 阶段是从动作/单据推进的，晚于最后一条聊天：退回该阶段截止前的全部记录
        start_ms = 0
        messages = _flow_messages(db, customer, 0, end_ms)
        mails = _flow_mails(customer, 0, end_ms)
        meta["from"] = ""
        meta["note"] = "本流程区间内没有聊天记录，已按该阶段截止前的全部记录分析"
    meta["scope"] = {"messages": len(messages), "mails": len(mails)}
    if not messages and not mails:
        return {"available": False, "reason": "该流程内没有可分析的聊天或邮件记录", **meta}

    digest = hashlib.sha1(json.dumps(
        {"b": [start_ms, end_ms],
         "m": [(x["code"], x["ms"]) for x in messages],
         "e": [(x.get("ms"), x.get("subject")) for x in mails]},
        ensure_ascii=False).encode("utf-8")).hexdigest()
    cache_key = f"{opp.id}:{flow}"
    cache = _load_cache()
    hit = cache.get(cache_key) or {}
    if (not refresh and hit.get("hash") == digest
            and time.time() - float(hit.get("at") or 0) < CACHE_TTL):
        return {"available": True, "cached": True, "generatedAt": hit.get("generatedAt") or "",
                **(hit.get("data") or {}), **meta}

    owner = opp.owner.name if opp.owner else (customer.owner.name if customer.owner else "未分配")
    parts = [
        "## 客户与本流程",
        json.dumps({
            "company": customer.company or "",
            "country": customer.country or "",
            "contact": customer.contact or "",
            "owner": owner,
            "flow": FLOWS[index]["label"],
            "from": meta["from"] or "最早记录",
            "to": meta["to"],
            "stage_evidence": (marks.get(FLOWS[index]["stage"]) or {}).get("text", ""),
            "note": (opp.opp_note or "")[:200],
        }, ensure_ascii=False),
    ]
    if mails:
        parts.append("## 本流程客户邮件")
        for m in mails:
            parts.append(f"- {m.get('time','')} | {m.get('subject','')}\n{(m.get('body') or '')[:500]}")
    parts.append("## 本流程 WhatsApp 对话（customer=客户，salesperson=业务员）")
    for m in messages:
        parts.append(f"- {m.get('time','')} | {m.get('from','')} | {(m.get('text') or '')[:200]}")

    raw = opportunity_ai._chat(SYSTEM + "\n" + SCHEMA, "\n".join(parts), max_tokens=2200)
    try:
        data = _normalize(opportunity_ai._parse_json(raw))
    except opportunity_ai.AIError:
        # 模型偶尔输出思考过程而不是 JSON：带提示重试一次
        raw = opportunity_ai._chat(
            SYSTEM + "\n上一次输出不是合法 JSON。请严格只输出一个 JSON 对象，不要任何思考过程。\n" + SCHEMA,
            "\n".join(parts), max_tokens=2200)
        data = _normalize(opportunity_ai._parse_json(raw))
    # 模型偶尔漏维度：只补缺失维度，避免整段重跑
    missing = [d["key"] for d in (data.get("dimensions") or []) if not d.get("summary")]
    if missing:
        names = "、".join(name for key, name in DIMENSIONS if key in missing)
        fields = "、".join(f"{k}_summary / {k}_quotes / {k}_suggestions" for k in missing)
        try:
            fix = opportunity_ai._chat(
                REPAIR_SYSTEM + "\n" + REPAIR.format(names=names, fields=fields),
                "\n".join(parts), max_tokens=1000)
            fixed = _normalize(opportunity_ai._parse_json(fix))
            by_key = {d["key"]: d for d in (fixed.get("dimensions") or [])}
            for i, d in enumerate(data["dimensions"]):
                if not d.get("summary") and by_key.get(d["key"], {}).get("summary"):
                    data["dimensions"][i] = by_key[d["key"]]
        except opportunity_ai.AIError:
            pass
    generated = time.strftime("%Y-%m-%d %H:%M")
    with _CACHE_LOCK:
        cache = _load_cache()
        cache[cache_key] = {"at": time.time(), "hash": digest, "generatedAt": generated, "data": data}
        if len(cache) > 500:
            for old in sorted(cache, key=lambda k: float(cache[k].get("at") or 0))[:-400]:
                cache.pop(old, None)
        _save_cache(cache)
    return {"available": True, "cached": False, "generatedAt": generated, **data, **meta}
