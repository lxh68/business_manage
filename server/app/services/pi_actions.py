"""KulonTool 报价单 / PI 制作动作查询。

用途：业务员在 KulonTool 保存报价单或 PI 时会落一条客观记录；本模块把记录同步到本地
doc_records，供「报价方案」「PI 制作」阶段判定使用（有动作即视为已完成该动作）。

TLS：服务端证书由公司内部根 CA 签发（kulon-pilot-ca.pem），这里显式指定 CA 做校验，
用于确认连接的是公司真实服务，不是用于加密业务数据。
"""
import json
import logging
import ssl
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from ..config import (DATA_DIR, KULONTOOL_BASE, KULONTOOL_CA, KULONTOOL_ENABLED,
                      KULONTOOL_PASSWORD, KULONTOOL_USER)
from ..utils import now_iso

log = logging.getLogger("kulon.piaction")

TOKEN_FILE = Path(DATA_DIR) / "kulontool_token.json"
MODULE_PATH = {
    "quotation": "/api/work-analytics/modules/quotation/records",
    "pi": "/api/work-analytics/modules/pi/records",
}
CLIENT_VERSION = "3.1.6"
_TOKEN = {"value": "", "expire": 0.0}


class PiError(Exception):
    pass


def _ssl_ctx():
    try:
        return ssl.create_default_context(cafile=str(Path(KULONTOOL_CA)))
    except (OSError, ssl.SSLError) as exc:
        log.warning("加载 KulonTool CA 失败（%s）：%s", KULONTOOL_CA, exc)
        return ssl.create_default_context()


def _post(body: dict, token: str = "") -> dict:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(KULONTOOL_BASE + "/v1/call", data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=20, context=_ssl_ctx()) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")[:300]
        raise PiError(f"KulonTool HTTP {exc.code}：{raw}")
    except urllib.error.URLError as exc:
        raise PiError(f"无法连接 KulonTool：{str(exc.reason)[:120]}")


def _get(path: str, token: str) -> dict:
    req = urllib.request.Request(KULONTOOL_BASE + path, method="GET")
    req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=25, context=_ssl_ctx()) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")[:300]
        raise PiError(f"KulonTool HTTP {exc.code}：{raw}")
    except urllib.error.URLError as exc:
        raise PiError(f"无法连接 KulonTool：{str(exc.reason)[:120]}")


def token(force: bool = False) -> str:
    if not force and _TOKEN["value"] and _TOKEN["expire"] > time.time() + 120:
        return _TOKEN["value"]
    if not force and TOKEN_FILE.exists():
        try:
            raw = json.loads(TOKEN_FILE.read_text("utf-8"))
            if float(raw.get("expire") or 0) > time.time() + 120:
                _TOKEN.update({"value": raw.get("token") or "", "expire": float(raw["expire"])})
                return _TOKEN["value"]
        except (OSError, ValueError, KeyError):
            pass
    data = _post({"operation": "login", "body": {
        "username": KULONTOOL_USER, "password": KULONTOOL_PASSWORD,
        # 必须是纯数字三段格式；带字母会报 400 storage「功能目录不可用」
        "client_version": CLIENT_VERSION}})
    if not data.get("ok"):
        raise PiError(f"KulonTool 登录失败：{data.get('message') or data.get('code')}")
    node = data.get("result") or {}
    tok = node.get("token") or ""
    if not tok:
        raise PiError("KulonTool 未返回 token")
    expire = time.time() + 8 * 3600 - 300
    _TOKEN.update({"value": tok, "expire": expire})
    try:
        TOKEN_FILE.write_text(json.dumps({"token": tok, "expire": expire,
                                          "savedAt": now_iso()}), "utf-8")
    except OSError:
        pass
    return tok


def records(module: str = "pi", start_date: str = "", end_date: str = "",
            page_size: int = 200) -> list[dict]:
    """拉取某模块（quotation / pi）的记录，自动翻页（最多 50 页）。"""
    path = MODULE_PATH.get(module)
    if not path:
        raise PiError(f"未知模块：{module}")
    out: list[dict] = []
    page = 1
    while page <= 50:
        qs = f"?page={page}&page_size={page_size}&sort_order=desc"
        if start_date:
            qs += "&start_date=" + start_date
        if end_date:
            qs += "&end_date=" + end_date
        try:
            data = _get(path + qs, token())
        except PiError as exc:
            # token 被服务端提前失效时强制重登一次
            if "401" not in str(exc):
                raise
            data = _get(path + qs, token(force=True))
        node = data.get("data") or {}
        items = node.get("items") or []
        out.extend(items)
        total = int((node.get("pagination") or {}).get("total") or 0)
        if not items or len(out) >= total:
            break
        page += 1
    return out


def sync(db, days: int = 60) -> dict:
    """把最近 N 天的报价单与 PI 记录写入本地 doc_records。"""
    from ..models import DocRecord

    if not KULONTOOL_ENABLED:
        return {"enabled": False, "saved": 0}
    start = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    result = {"modules": {}, "error": ""}
    for module in ("quotation", "pi"):
        try:
            rows = records(module, start_date=start)
        except PiError as exc:
            result["error"] = str(exc)[:200]
            result["modules"][module] = {"saved": 0, "error": str(exc)[:200]}
            log.warning("%s 记录同步失败：%s", module, exc)
            continue
        saved = 0
        now = now_iso()
        for r in rows:
            rid = str(r.get("record_id") or r.get("doc_id") or "").strip()
            if not rid:
                continue
            uid = f"{module}:{rid}"
            obj = db.get(DocRecord, uid) or DocRecord(uid=uid)
            obj.module = module
            obj.record_id = rid
            obj.doc_no = str(r.get("doc_no") or "")[:120]
            obj.employee_id = str(r.get("employee_id") or "")[:40]
            obj.employee_name = str(r.get("employee_name") or "")[:80]
            obj.customer_id = str(r.get("customer_id") or "")[:80]
            obj.customer_name = str(r.get("customer_name") or "")[:200]
            # KulonTool 后续会新增 bill_code（孚盟客户编号）；有则优先用它精确匹配
            obj.bill_code = str(r.get("bill_code") or r.get("cust_code") or "")[:80]
            try:
                obj.total_amount = float(r.get("total_amount") or 0)
            except (TypeError, ValueError):
                obj.total_amount = 0
            obj.currency = str(r.get("currency") or "")[:16]
            obj.created_at = str(r.get("created_at") or "")[:40]
            obj.updated_at = str(r.get("updated_at") or "")[:40]
            obj.raw = json.dumps(r, ensure_ascii=False)[:4000]
            obj.synced_at = now
            db.merge(obj)
            saved += 1
        db.commit()
        result["modules"][module] = {"saved": saved, "scanned": len(rows)}
    return result


def _norm_name(text: str) -> str:
    return "".join(ch for ch in str(text or "").lower() if ch.isalnum())


def find_action(db, module: str, cust_code: str = "", cust_name: str = ""):
    """返回该客户在某模块的匹配记录与匹配方式（无匹配返回 (None, "")）。

    匹配顺序：bill_code 编号精确 → customer_id 精确 → 公司名包含/相似度 ≥ 0.85。
    """
    from ..models import DocRecord

    code = (cust_code or "").strip()
    rows = db.query(DocRecord).filter(DocRecord.module == module).all()
    if code:
        for r in rows:
            if str(r.bill_code or "").strip() == code:
                return r, "bill_code"
        for r in rows:
            if str(r.customer_id or "").strip() == code:
                return r, "customer_id"
    best, best_score = None, 0.0
    if cust_name:
        import difflib
        target = _norm_name(cust_name)
        for r in rows:
            other = _norm_name(r.customer_name or "")
            if not other:
                continue
            score = difflib.SequenceMatcher(None, other, target).ratio()
            if other in target or target in other:
                score = max(score, 0.95)
            if score > best_score:
                best, best_score = r, score
    if best is not None and best_score >= 0.85:
        return best, "company_name"
    return None, ""


def has_action(db, module: str, cust_code: str = "", cust_name: str = "") -> bool:
    """该客户是否已有某类动作记录（报价单 / PI）。"""
    row, _ = find_action(db, module, cust_code, cust_name)
    return row is not None


def has_pi(db, cust_code: str, cust_name: str = "") -> bool:
    return has_action(db, "pi", cust_code, cust_name)


def has_quote(db, cust_code: str, cust_name: str = "") -> bool:
    return has_action(db, "quotation", cust_code, cust_name)
