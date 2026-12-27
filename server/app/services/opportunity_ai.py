"""商机 AI 判定：商机识别 + 阶段推进（DeepSeek）。

- 识别：按《商机判断准则》输出 level/score/signals/reason/note
- 阶段：只按 WhatsApp 文本，输出 stage/confidence/evidence/reason
所有调用失败都抛 AIError，由流水线记录异常并下轮重试。
"""
import json
import logging
import re
import threading
from datetime import date
from pathlib import Path

import httpx

from ..config import (DATA_DIR, DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL, DEEPSEEK_MODEL,
                      DEEPSEEK_TIMEOUT)

log = logging.getLogger("kulon.oppai")

RULES_PATH = Path(__file__).resolve().parent.parent / "prompts" / "opportunity_rules.md"
USAGE_FILE = Path(DATA_DIR) / "ai_usage.json"
_USAGE_LOCK = threading.Lock()
# DeepSeek 公开单价（元/百万 token），仅用于估算，实际以账单为准
PRICE_INPUT_MISS = 2.0
PRICE_INPUT_HIT = 0.5
PRICE_OUTPUT = 8.0
DETECT_SCHEMA = """
只输出一个 JSON 对象，不要解释，字段如下：
{
  "level": "A|B|C|D",
  "score": 0,
  "industryKey": "17 类行业英文 key，无法判断用 other-industry",
  "signals": {
    "models": [], "quantity": 0, "quantityText": "",
    "timeline": "", "application": "", "certifications": [], "negativeSignals": []
  },
  "missingInfo": [],
  "nextAction": "reply_quote|ask_details|nurture|manual_review|archive",
  "reason": "判定理由（中文，80 字以内，引用客户原话）",
  "note": "商机说明（中文，2~3 句：客户是谁、要什么、为什么是商机）"
}
"""

STAGE_SCHEMA = """
只输出一个 JSON 对象，不要解释，字段如下：
{
  "stage": "报价方案|PI制作|客户付款",
  "confidence": 0.0,
  "evidence": [{"code": "消息code", "quote": "原文片段", "time": "时间", "from": "customer|salesperson"}],
  "reason": "中文，说明这句话为什么满足该阶段"
}
"""

STAGE_RULES = """你是外贸电源行业的销售助理。根据业务员与客户的 WhatsApp 一对一聊天，判断客户当前已经达到的最高商机阶段。
阶段顺序：需求讨论 → 报价方案 → PI制作 → 客户付款（客户付款=赢单，没有录入订单阶段）。
规则：
1. 只看与本次采购相关的对话，忽略问候、闲聊、行业行情、别人的价格、历史订单售后。
2. 允许业务员或客户任一方触发：
   - 提到报价/价格/单价/报价单/quote/quotation/price/price list/offer/how much 等 → 报价方案
   - 提到 PI/proforma invoice/形式发票/开票/做PI 等且指向本笔交易 → PI制作（CI/PL、CIPL 不算 PI）
   - 出现以下任一证据且指向本笔交易 → 客户付款：
     A 已付款：已付款/已付/付清/打款/转账/水单/定金已付/尾款已付、paid/payment done/payment received/TT sent/wire transfer/remittance/deposit paid
     B 客户主动询问付款方式：怎么付款/如何付款/付款方式/发我收款账号、how to pay/how to payment/payment method/send bank details
     C 先款后货（能备货、发货或让客户提货，说明款已到）：货物已备好/已备齐/已打包/已发出/已发货/已提货/来取货/货代已联系/安排发货、goods ready/prepared/packed/shipped/dispatched/ready for pickup/picked up/collected/forwarder
     D 单据：CIPL、CI & PL、CI+PL、commercial invoice + packing list、商业发票+装箱单
3. 判断"聊天记录支持的最高阶段"，不要被当前阶段限制：客户直接要求做 PI 就判 PI制作；已出现发货/提货/CI&PL 等先款后货证据就直接判客户付款（允许跳过 PI制作）。
4. 以下不提高阶段：业务员单方面催款且客户未回应；历史订单的售后发票；单纯问价、要折扣、比价。
5. 证据必须是聊天原文，confidence 低于 0.6 时不要给推进结论。
6. 多语言（英语/西语/葡语/印尼语/泰语/越南语）都要理解，不要只看中文关键词。
"""


class AIError(Exception):
    pass


def _rules_text() -> str:
    try:
        return RULES_PATH.read_text("utf-8")
    except OSError:
        return ""


def _empty_usage() -> dict:
    return {"date": date.today().isoformat(), "calls": 0, "prompt": 0, "completion": 0,
            "miss": 0, "hit": 0, "cost": 0.0}


def _record_usage(usage: dict) -> None:
    """累计当日 AI 用量与预估费用，供后台显示。"""
    if not usage:
        return
    prompt = int(usage.get("prompt_tokens") or 0)
    completion = int(usage.get("completion_tokens") or 0)
    hit = int(usage.get("prompt_cache_hit_tokens") or 0)
    miss = int(usage.get("prompt_cache_miss_tokens") or max(0, prompt - hit))
    cost = (miss * PRICE_INPUT_MISS + hit * PRICE_INPUT_HIT
            + completion * PRICE_OUTPUT) / 1_000_000
    today = date.today().isoformat()
    with _USAGE_LOCK:
        try:
            raw = json.loads(USAGE_FILE.read_text("utf-8"))
        except (OSError, ValueError):
            raw = {}
        if raw.get("date") != today:
            raw = _empty_usage()
        raw["calls"] += 1
        raw["prompt"] += prompt
        raw["completion"] += completion
        raw["miss"] += miss
        raw["hit"] += hit
        raw["cost"] = round(float(raw.get("cost") or 0) + cost, 4)
        try:
            USAGE_FILE.write_text(json.dumps(raw, ensure_ascii=False), "utf-8")
        except OSError:
            pass


def usage_today() -> dict:
    try:
        raw = json.loads(USAGE_FILE.read_text("utf-8"))
    except (OSError, ValueError):
        raw = {}
    if raw.get("date") != date.today().isoformat():
        return _empty_usage()
    return raw


def _chat(system: str, user: str, max_tokens: int = 1200) -> str:
    if not DEEPSEEK_API_KEY:
        raise AIError("未配置 DEEPSEEK_API_KEY")
    payload = {
        "model": DEEPSEEK_MODEL,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
        "temperature": 0.1,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
    }
    last_err = ""
    for attempt in (1, 2):
        try:
            r = httpx.post(f"{DEEPSEEK_BASE_URL}/chat/completions",
                           headers={"Authorization": f"Bearer {DEEPSEEK_API_KEY}"},
                           json=payload, timeout=DEEPSEEK_TIMEOUT)
            if r.status_code >= 400 and attempt == 1:
                payload.pop("response_format", None)  # 模型不支持 json_object 时重试
                last_err = f"HTTP {r.status_code}: {r.text[:200]}"
                continue
            r.raise_for_status()
            data = r.json()
            _record_usage(data.get("usage") or {})
            msg = (data.get("choices") or [{}])[0].get("message", {}) or {}
            content = msg.get("content") or ""
            if not content.strip():
                content = msg.get("reasoning_content") or ""
            return content
        except (httpx.ConnectError, httpx.ConnectTimeout):
            last_err = "AI 服务连接失败（DNS/网络异常），请检查本机网络、代理或 VPN 后重试"
        except (httpx.HTTPError, ValueError) as exc:
            last_err = f"{type(exc).__name__}: {exc}"
    raise AIError(last_err or "DeepSeek 调用失败")


def _parse_json(text: str) -> dict:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        return json.loads(raw)
    except ValueError:
        pass
    start, end = raw.find("{"), raw.rfind("}")
    if start >= 0 and end > start:
        try:
            return json.loads(raw[start:end + 1])
        except ValueError:
            pass
    raise AIError(f"AI 返回不是合法 JSON：{raw[:200]}")


def detect(customer: dict, mails: list[dict], messages: list[dict]) -> dict:
    """商机识别。customer/mails/messages 均为已脱敏的纯数据。"""
    system = ("你是 KULON 的外贸商机分析师。严格按下面的《商机判断准则》判断客户是否有真实商机。\n\n"
              + _rules_text() + "\n\n" + DETECT_SCHEMA)
    parts = ["## 客户信息", json.dumps(customer, ensure_ascii=False)]
    if mails:
        parts.append("## 最近客户邮件")
        for m in mails[-3:]:
            parts.append(f"- {m.get('time','')} | {m.get('subject','')}\n{m.get('body','')[:700]}")
    if messages:
        parts.append("## 最近 WhatsApp 对话（customer=客户，salesperson=业务员）")
        for m in messages[-30:]:
            parts.append(f"- {m.get('time','')} | {m.get('from','')} | {m.get('text','')[:300]}")
    result = _parse_json(_chat(system, "\n".join(parts), max_tokens=1200))
    level = str(result.get("level") or "D").upper()
    if level not in ("A", "B", "C", "D"):
        level = "D"
    result["level"] = level
    result["score"] = int(result.get("score") or 0)
    result["note"] = str(result.get("note") or result.get("reason") or "")[:300]
    result["reason"] = str(result.get("reason") or "")[:300]
    return result


def advance(current_stage: str, messages: list[dict], mails: list[dict] | None = None) -> dict:
    """阶段推进：结合最近消息（必要时含客户邮件）判断目标阶段。"""
    system = STAGE_RULES + "\n" + STAGE_SCHEMA
    parts = [f"当前阶段：{current_stage}", "## 聊天记录"]
    for m in messages[-80:]:
        parts.append(f"- code={m.get('code','')} | {m.get('time','')} | {m.get('from','')} | {m.get('text','')[:300]}")
    if mails:
        parts.append("## 最近客户邮件")
        for m in mails[-3:]:
            parts.append(f"- {m.get('time','')} | {m.get('subject','')}\n{m.get('body','')[:700]}")
    body = "\n".join(parts)
    try:
        result = _parse_json(_chat(system, body, max_tokens=3000))
    except AIError:
        # 模型偶发返回思考过程或输出被截断：补一句强约束重试一次
        result = _parse_json(_chat(
            system + "\n只输出 JSON 对象本身，不要输出任何思考过程、解释或多余文字。",
            body, max_tokens=3000))
    try:
        result["confidence"] = float(result.get("confidence") or 0)
    except (TypeError, ValueError):
        result["confidence"] = 0.0
    result["reason"] = str(result.get("reason") or "")[:300]
    return result


BATCH_SCHEMA = """
输入是多个客户。只输出一个 JSON 对象，格式：
{"results":[{"i":0,"level":"A|B|C|D","score":0,"industryKey":"17 类行业英文 key",
"reason":"判定理由（中文，60 字以内）","note":"商机说明（中文，2~3 句）"}]}
要求：
1. 每个输入序号 i 必须返回一条，不能合并、不能漏。
2. 判断标准与《商机判断准则》完全一致；没有真实采购意图的给 D。
3. 不要输出任何解释文字。
"""


def _clip(text, n: int) -> str:
    s = str(text or "").strip().replace("\n", " ")
    return s if len(s) <= n else s[:n] + "…"


def detect_batch(items: list[dict], batch_size: int = 8) -> list[dict]:
    """批量商机识别：一次请求判多个客户，共用同一份规则提示词，降低重复 token。

    items: [{company,country,industry,archive,mailSummary,chatSummary}, ...]
    返回与 items 等长的结果列表；某批失败时该批结果为空 dict，由调用方计为跳过。
    """
    out: list[dict] = []
    system = ("你是 KULON 的外贸商机分析师。严格按下面的《商机判断准则》逐个判断客户。\n\n"
              + _rules_text() + "\n\n" + BATCH_SCHEMA)
    for start in range(0, len(items), batch_size):
        chunk = items[start:start + batch_size]
        parts = [f"共有 {len(chunk)} 个客户，请逐个判断。"]
        for idx, it in enumerate(chunk):
            parts.append(
                f"\n### 客户 {idx}\n"
                f"公司：{_clip(it.get('company'), 80)}\n"
                f"国家：{_clip(it.get('country'), 40)}\n"
                f"行业：{_clip(it.get('industry'), 60)}\n"
                f"建档：{_clip(it.get('archive'), 10)}\n"
                f"邮件摘要：{_clip(it.get('mailSummary'), 700) or '无'}\n"
                f"WhatsApp 摘要：{_clip(it.get('chatSummary'), 900) or '无'}"
            )
        try:
            raw = _chat(system, "\n".join(parts), max_tokens=4000)
            data = _parse_json(raw)
        except AIError as exc:
            log.warning("批量识别失败（%s 个客户）：%s", len(chunk), exc)
            out.extend([{} for _ in chunk])
            continue
        rows = data.get("results") or []
        by_i = {}
        for r in rows:
            try:
                by_i[int(r.get("i"))] = r
            except (TypeError, ValueError):
                continue
        for idx in range(len(chunk)):
            r = by_i.get(idx) or {}
            level = str(r.get("level") or "").upper()
            if level not in ("A", "B", "C", "D"):
                level = "D"
            out.append({
                "level": level,
                "score": int(r.get("score") or 0),
                "industryKey": str(r.get("industryKey") or "other-industry"),
                "reason": str(r.get("reason") or "")[:600],
                "note": str(r.get("note") or r.get("reason") or "")[:600],
            })
    return out
