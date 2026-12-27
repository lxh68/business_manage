"""客户质量分析：DeepSeek 模型 + 本地四维规则兜底。

评分口径（无人工画像时使用行业推断的典型画像，仅用于评分，不写回档案）：
  行业匹配 50% + 产品线 25% + 企业类型 15% + 应用场景 10%
再叠加：资料完整度、邮件打开/点击互动、客户来源、确定性微扰。
评级：>=85 A，>=72 B，其余 C；工业自动化/医疗等按行业上限封顶。
"""
import hashlib
import html
import json
import logging
import threading
import time
from pathlib import Path

import httpx

from ..config import (
    AI_PROVIDER,
    DATA_DIR,
    DEEPSEEK_API_KEY,
    DEEPSEEK_BASE_URL,
    DEEPSEEK_MODEL,
    DEEPSEEK_TIMEOUT,
)
from ..dicts import (
    APPLICATION_SCENARIOS,
    COMPANY_TYPES,
    COMPANY_TYPE_WEIGHT,
    INDUSTRY_RATING_CAP,
    INDUSTRY_WEIGHT,
    PRODUCT_WEIGHT,
    SCENARIO_WEIGHT,
    TARGET_INDUSTRIES,
    TARGET_PRODUCTS,
    infer_profile,
    match_industry,
)

log = logging.getLogger("kulon.ai")


def _best_product_score(products: list[str]) -> tuple[int, str]:
    best, name = 0, ""
    for item in products or []:
        text = str(item).strip()
        if not text:
            continue
        score = PRODUCT_WEIGHT.get(text)
        if score is None:
            for key, val in PRODUCT_WEIGHT.items():
                if key in text or text in key:
                    score = val
                    text = key
                    break
        if score and score > best:
            best, name = score, text
    return best, name


def _scenario_score(scenarios: list[str]) -> tuple[int, str]:
    best, name = 0, ""
    for item in scenarios or []:
        text = str(item).strip()
        score = SCENARIO_WEIGHT.get(text)
        if score and score > best:
            best, name = score, text
    return best, name


def _jitter(*parts: str) -> int:
    h = 0
    for ch in "|".join(parts):
        h = (h * 31 + ord(ch)) % 9973
    return h % 5 - 2


def analyze_rules(data: dict) -> dict:
    industry_raw = data.get("industry") or ""
    industry_key = data.get("industryKey") or data.get("industry_key") or ""
    industry_name = match_industry(industry_raw, industry_key)

    inferred = infer_profile(industry_name)
    products = data.get("products") or inferred["products"]
    company_type = data.get("companyType") or data.get("company_type") or inferred["company_type"]
    scenarios = data.get("scenarios") or inferred["scenarios"]
    inferred_used = not (data.get("products") or data.get("companyType") or data.get("company_type"))

    industry_score = INDUSTRY_WEIGHT.get(industry_name, 40)
    product_score, product_name = _best_product_score(products)
    if not product_score:
        product_score = 40
    type_score = COMPANY_TYPE_WEIGHT.get(company_type, 70)
    scenario_score, scenario_name = _scenario_score(scenarios)
    if not scenario_score:
        scenario_score = 50

    base = industry_score * 0.50 + product_score * 0.25 + type_score * 0.15 + scenario_score * 0.10

    # 资料完整度（最多 +4）
    completeness = 0
    email = (data.get("email") or "").strip()
    domain = email.split("@")[1] if "@" in email else ""
    if domain and "." in domain:
        completeness += 1
    if data.get("website"):
        completeness += 1
    if data.get("contact"):
        completeness += 1
    if data.get("phone") or data.get("linkedin"):
        completeness += 1

    # 邮件互动（打开/点击，最多 +3）
    opens = int(data.get("openCount") or data.get("open_count") or 0)
    clicks = int(data.get("clickCount") or data.get("click_count") or 0)
    engagement = min(3, (1 if opens > 0 else 0) + min(2, clicks))

    source = (data.get("source") or "").lower()
    source_bonus = 3 if "孚盟" in source else 0

    # 没有人工画像时，四维中的产品/类型/场景均为行业推断，整体下调置信度
    inferred_penalty = 8 if inferred_used else 0

    jitter = _jitter(data.get("company") or "", email, industry_name)
    match = round(base + completeness + engagement + source_bonus - inferred_penalty + jitter)
    cap = INDUSTRY_RATING_CAP.get(industry_name, 90)
    if match > cap:
        match = cap - ((_jitter(email, "cap") + 2) % 3)
    match = max(28, match)

    if match >= 85:
        rating, rating_text = "A", "A 级 · 高潜客户，建议优先跟进"
    elif match >= 72:
        rating, rating_text = "B", "B 级 · 中等潜力，按标准节奏推进"
    else:
        rating, rating_text = "C", "C 级 · 潜力有限，建议控制投入"

    inferred_note = "（按行业典型画像推断）" if inferred_used else ""
    lines = [
        f"行业匹配：客户属于「{industry_name}」，与 KULON 电源产品线匹配度 <b>{industry_score}%</b>"
        + (f"，原始行业「{industry_raw}」" if industry_raw and industry_raw != industry_name else ""),
        f"产品线：客户经营「{product_name or '未识别'}」，配套采购价值 <b>{product_score}</b> / 100{inferred_note}",
        f"企业类型：「{company_type}」，与上游电源厂的渠道匹配 <b>{type_score}</b> / 100{inferred_note}",
        f"应用场景：「{scenario_name or '未识别'}」，场景匹配 <b>{scenario_score}</b> / 100{inferred_note}",
        f"互动与资料：邮件打开 {opens} 次 / 点击 {clicks} 次，资料完整度 <b>{completeness} / 4</b>",
        f"综合判断：行业匹配度 <b>{match}</b>，客户评级 <b>{rating} 级</b>",
        "风险提示：首次报价前确认终端用户、预算区间与决策链，避免仅凭互动次数判断采购意向",
    ]

    return {
        "match": match,
        "rating": rating,
        "ratingText": rating_text,
        "ind": industry_score,
        "scale": type_score,
        "quality": completeness * 25,
        "products": products,
        "companyType": company_type,
        "scenarios": scenarios,
        "dimensions": {
            "industry": industry_score,
            "product": product_score,
            "companyType": type_score,
            "scenario": scenario_score,
            "engagement": engagement,
            "completeness": completeness,
        },
        "industry": industry_name,
        "lines": lines,
        "provider": "rules-v1",
    }


def _rating(match: int) -> tuple[str, str]:
    if match >= 85:
        return "A", "A 级 · 高潜客户，建议优先跟进"
    if match >= 72:
        return "B", "B 级 · 中等潜力，按标准节奏推进"
    return "C", "C 级 · 潜力有限，建议控制投入"


def _int_score(value, fallback: int) -> int:
    try:
        return max(0, min(100, int(value)))
    except (TypeError, ValueError):
        return fallback


def _deepseek(data: dict, baseline: dict) -> dict:
    industry_name = baseline["industry"]
    customer = {
        "company": data.get("company") or "",
        "country": data.get("country") or "",
        "industry": data.get("industry") or "",
        "industryKey": data.get("industryKey") or data.get("industry_key") or "",
        "contact": data.get("contact") or "",
        "email": data.get("email") or "",
        "website": data.get("website") or "",
        "source": data.get("source") or "",
        "openCount": int(data.get("openCount") or 0),
        "clickCount": int(data.get("clickCount") or 0),
    }
    prompt = (
        "你是 KULON 电源产品线（明伟 MEAN WELL / 金升阳 MORNSUN / 英飞特 Inventronics）的海外客户评估助手。\n"
        "按四个维度评估客户质量，并只输出一个 JSON 对象。\n"
        f"目标行业（必须选一个）：{json.dumps(TARGET_INDUSTRIES, ensure_ascii=False)}\n"
        f"企业类型（必须选一个）：{json.dumps(COMPANY_TYPES, ensure_ascii=False)}\n"
        f"目标产品线（可多选 1-3 个）：{json.dumps(TARGET_PRODUCTS, ensure_ascii=False)}\n"
        f"应用场景（可多选 1-2 个）：{json.dumps(APPLICATION_SCENARIOS, ensure_ascii=False)}\n"
        "评分参考：照明全系/LED电源/开关电源/电源配件为高质量；工业自动化/医疗对接金升阳模块线为中高质量；"
        "纯太阳能/万用表等成品渠道酌情降低。\n"
        "输出字段：match(0-100整数)、industry(字符串)、products(数组)、companyType(字符串)、"
        "scenarios(数组)、scores{industry,product,companyType,scenario}(0-100整数)、"
        "summary(80字以内中文结论)、risk(60字以内中文风险提示)。\n"
        f"客户数据：{json.dumps(customer, ensure_ascii=False)}\n"
        "只输出 JSON，不要解释。"
    )
    resp = httpx.post(
        f"{DEEPSEEK_BASE_URL}/chat/completions",
        headers={"Authorization": f"Bearer {DEEPSEEK_API_KEY}", "Content-Type": "application/json"},
        json={
            "model": DEEPSEEK_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"},
            "temperature": 0.2,
            "max_tokens": 700,
        },
        timeout=DEEPSEEK_TIMEOUT,
    )
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"]
    obj = json.loads(content)

    match = _int_score(obj.get("match"), baseline["match"])
    cap = INDUSTRY_RATING_CAP.get(industry_name, 90)
    if match > cap:
        match = cap - ((_jitter(customer["email"], "cap") + 2) % 3)
    match = max(28, match)
    rating, rating_text = _rating(match)

    scores = obj.get("scores") or {}
    dims = baseline["dimensions"]
    industry_score = _int_score(scores.get("industry"), dims["industry"])
    product_score = _int_score(scores.get("product"), dims["product"])
    type_score = _int_score(scores.get("companyType"), dims["companyType"])
    scenario_score = _int_score(scores.get("scenario"), dims["scenario"])

    products = [str(x)[:40] for x in (obj.get("products") or []) if str(x).strip()][:3]
    scenarios = [str(x)[:40] for x in (obj.get("scenarios") or []) if str(x).strip()][:2]
    if not products:
        products = baseline["products"]
    if not scenarios:
        scenarios = baseline["scenarios"]
    company_type = str(obj.get("companyType") or baseline["companyType"])[:20]
    industry_out = str(obj.get("industry") or industry_name)
    if industry_out not in TARGET_INDUSTRIES:
        industry_out = industry_name

    summary = html.escape(str(obj.get("summary") or ""))[:160]
    risk = html.escape(str(obj.get("risk") or ""))[:140]
    lines = [
        f"行业匹配：客户属于「{html.escape(industry_out)}」，AI 判断匹配度 <b>{industry_score}</b> / 100",
        f"产品线：{html.escape('、'.join(products))}，配套采购价值 <b>{product_score}</b> / 100",
        f"企业类型：{html.escape(company_type)}，渠道匹配 <b>{type_score}</b> / 100",
        f"应用场景：{html.escape('、'.join(scenarios))}，场景匹配 <b>{scenario_score}</b> / 100",
        f"互动与资料：邮件打开 {customer['openCount']} 次 / 点击 {customer['clickCount']} 次，"
        f"资料完整度 <b>{dims['completeness']} / 4</b>",
        f"综合判断：行业匹配度 <b>{match}</b>，客户评级 <b>{rating} 级</b>",
    ]
    if summary:
        lines.append("AI 结论：" + summary)
    if risk:
        lines.append("风险提示：" + risk)

    return {
        "match": match,
        "rating": rating,
        "ratingText": rating_text,
        "ind": industry_score,
        "scale": type_score,
        "quality": dims["completeness"] * 25,
        "products": products,
        "companyType": company_type,
        "scenarios": scenarios,
        "dimensions": {
            "industry": industry_score,
            "product": product_score,
            "companyType": type_score,
            "scenario": scenario_score,
            "engagement": dims["engagement"],
            "completeness": dims["completeness"],
        },
        "industry": industry_out,
        "lines": lines,
        "provider": DEEPSEEK_MODEL,
    }


def analyze(data: dict) -> dict:
    baseline = analyze_rules(data)
    if AI_PROVIDER != "deepseek" or not DEEPSEEK_API_KEY:
        return baseline
    try:
        return _deepseek(data, baseline)
    except Exception as exc:  # noqa: BLE001
        log.warning("DeepSeek 调用失败，回退本地规则：%s", type(exc).__name__)
        return baseline


# 手动「AI 分析」缓存：同一客户、相同关键资料 24 小时内复用结果，避免重复点击扣费
CACHE_FILE = Path(DATA_DIR) / "customer_analysis_cache.json"
CACHE_TTL = 24 * 3600
_CACHE_LOCK = threading.Lock()
_CACHE_KEYS = ("company", "country", "industry", "industryKey", "contact", "email", "website",
               "phone", "linkedin", "source", "products", "companyType", "scenarios",
               "openCount", "clickCount")


def _cache_key(data: dict) -> str:
    blob = json.dumps({k: data.get(k) for k in _CACHE_KEYS},
                      ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(blob.encode("utf-8", "replace")).hexdigest()


def _load_cache() -> dict:
    try:
        raw = json.loads(CACHE_FILE.read_text("utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def analyze_cached(data: dict) -> dict:
    """带 24 小时缓存的手动分析：资料未变化时直接返回上次结果。"""
    key = _cache_key(data)
    with _CACHE_LOCK:
        hit = _load_cache().get(key) or {}
    if hit.get("result") and time.time() - float(hit.get("at") or 0) < CACHE_TTL:
        return hit["result"]
    result = analyze(data)
    with _CACHE_LOCK:
        cache = _load_cache()
        cache[key] = {"at": time.time(), "result": result}
        if len(cache) > 500:
            for old in sorted(cache, key=lambda k: float(cache[k].get("at") or 0))[:-400]:
                cache.pop(old, None)
        try:
            CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False), "utf-8")
        except OSError:
            pass
    return result
