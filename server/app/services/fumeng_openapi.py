"""孚盟开放平台客户端（销售订单 / 商品档案）。

只用标准库 urllib，避免额外依赖。功能：
  · 令牌换取与磁盘缓存（约 2 小时有效）
  · 销售订单列表 / 订单详情（structId=1 表头，2 商品清单）
  · 新增销售订单 add_one
  · 商品档案同步（bill-server / NewPP001）
  · 业务员孚盟ID反查 + 枚举字典反查（靠订单详情的 _convert 中文/英文对照）

实测要点（2026-11-26）：
  · 商品档案必须走 bill-server/pure/get_page_list，open-platform-server 会返回 1059
  · tradeMode/transMode/payTerms/startPort/unit 都是数字字典码，不是 "FOB" 这类字符串
  · 订单详情 _convert.custOwner 能翻出业务员中文名，用于自动绑定用户
"""
import json
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from ..config import (DB_PATH, FUMENG_CRED, FUMENG_CRED_FALLBACK,
                      FUMENG_TOKEN_CACHE)
from ..utils import now_iso

BASE = "https://opengw.fumamx.com"
EP = {
    "token": "/auth-server/open/acquire_token",
    "add": "/bill-server/pure/add_one",
    "detail": "/open-platform-server/pure/get_detail_info",
    "page": "/bill-server/pure/get_page_list",
}

MODULE_PRODUCT = "NewPP001"
MODULE_ORDER = "NewSC002"
MODULE_CUSTOMER = "NewBF001"   # 客户档案（实测：3825 条，key_id 即订单里的 custId，billCode 为客户编号）

DICT_KINDS = ("tradeMode", "transMode", "payTerms", "startPort", "arrivePort", "unit", "cur")


class FumengError(Exception):
    """孚盟接口异常，message 直接面向业务员展示。"""


def _cred() -> tuple[str, str]:
    for path in (FUMENG_CRED, FUMENG_CRED_FALLBACK):
        if not path or not Path(path).exists():
            continue
        try:
            cfg = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        node = cfg.get("openapi") or cfg
        app_id, secret = node.get("appId"), node.get("appSecret")
        if app_id and secret:
            return app_id, secret
    raise FumengError("未找到孚盟开放平台凭据（appId / appSecret）")


def _post(path: str, body: dict, token: str = "", timeout: int = 30) -> dict:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("accessToken", token)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise FumengError("__401__")
        raise FumengError(f"孚盟接口 HTTP {exc.code}：{str(exc.reason)[:120]}")
    except urllib.error.URLError as exc:
        raise FumengError(f"无法连接孚盟开放平台：{str(exc.reason)[:120]}")
    try:
        return json.loads(raw, strict=False)
    except ValueError:
        raise FumengError(f"孚盟返回非 JSON：{raw[:160]}")


def token(force: bool = False) -> str:
    app_id, secret = _cred()
    if not force and Path(FUMENG_TOKEN_CACHE).exists():
        try:
            cache = json.loads(Path(FUMENG_TOKEN_CACHE).read_text(encoding="utf-8"))
            if cache.get("appId") == app_id and float(cache.get("expire") or 0) > time.time() + 60:
                return cache["accessToken"]
        except (OSError, ValueError, KeyError):
            pass
    data = _post(EP["token"], {"appId": app_id, "appSecret": secret})
    if str(data.get("code")) != "0":
        raise FumengError(f"获取孚盟令牌失败：{data.get('msg') or data}")
    node = data.get("data") or {}
    if isinstance(node, list):
        node = node[0] if node else {}
    access = node.get("accessToken") or ""
    if not access:
        raise FumengError("孚盟未返回 accessToken")
    expire = node.get("expireTime")
    expire_ts = 0.0
    if isinstance(expire, (int, float)):
        expire_ts = float(expire) / (1000 if expire > 1e11 else 1)
    elif isinstance(expire, str) and expire:
        try:
            expire_ts = time.mktime(time.strptime(expire[:19], "%Y-%m-%d %H:%M:%S"))
        except ValueError:
            expire_ts = 0.0
    Path(FUMENG_TOKEN_CACHE).parent.mkdir(parents=True, exist_ok=True)
    Path(FUMENG_TOKEN_CACHE).write_text(json.dumps({
        "appId": app_id, "accessToken": access,
        "companyId": node.get("companyId") or 0,
        "expire": expire_ts or (time.time() + 3600),
        "savedAt": now_iso(),
    }), encoding="utf-8")
    return access


def company_id() -> int:
    """企业ID（cid）：下单信封必传，取自令牌响应的 companyId。"""
    token()
    for _ in range(2):
        try:
            cache = json.loads(Path(FUMENG_TOKEN_CACHE).read_text(encoding="utf-8"))
            cid = int(cache.get("companyId") or 0)
        except (OSError, ValueError, KeyError):
            cid = 0
        if cid:
            return cid
        token(force=True)
    raise FumengError("孚盟令牌未返回企业ID（companyId），无法下单")


def _connect_with_retry(path: str, body: dict, tok: str, timeout: int, tries: int = 3) -> dict:
    """孚盟网关偶发连接超时，做有限重试，避免一次网络抖动就让下单失败。"""
    last = None
    for attempt in range(tries):
        try:
            return _post(path, body, tok, timeout)
        except FumengError as exc:
            last = exc
            if "无法连接" not in str(exc):
                raise
            time.sleep(2 * (attempt + 1))
    raise last


def _call(ep: str, body: dict, timeout: int = 30) -> dict:
    try:
        data = _connect_with_retry(EP[ep], body, token(), timeout)
    except FumengError as exc:
        # 令牌可能被其它调用刷新导致失效：强制换新令牌重试一次
        if str(exc) != "__401__":
            raise
        data = _connect_with_retry(EP[ep], body, token(force=True), timeout)
    if str(data.get("code")) in ("-2",) or "令牌" in str(data.get("msg") or ""):
        data = _connect_with_retry(EP[ep], body, token(force=True), timeout)
    if str(data.get("code")) != "0":
        msg = str(data.get("msg") or "").strip()
        if not msg:
            node = data.get("message")
            if isinstance(node, dict):
                msg = str(node.get("errorMessage") or "").strip()
        if not msg:
            msg = f"孚盟返回 code={data.get('code')}"
        if str(data.get("code")) == "1059":
            msg = "孚盟开放平台未开通该操作权限（1059 无权限）：请到开放平台 → 权限管理，勾选「销售订单」的查询与新建后重试"
        raise FumengError(msg)
    return data


# ------------------------------------------------------------------ 订单
def list_orders(size: int = 200) -> list[dict]:
    data = _call("page", {"moduleCode": MODULE_ORDER,
                          "page": {"from": 0, "size": size},
                          "withoutRight": True}, timeout=40)
    node = data.get("data") or {}
    return node.get("list") or node.get("rows") or []


def order_detail(bill_code: str = "", master_key: str = "", struct_id: int = 1) -> dict | list:
    body = {"moduleCode": MODULE_ORDER, "structId": struct_id}
    if master_key:
        body["masterKeyId"] = str(master_key)
    elif bill_code:
        body["billCode"] = bill_code
    else:
        raise FumengError("查询订单需要 billCode 或 masterKeyId")
    data = _call("detail", body)
    node = data.get("data")
    if isinstance(node, dict) and "list" in node:
        node = node["list"]
    return node if node is not None else {}


def _wrap_bill(bill: dict) -> dict:
    """孚盟 add_one 的 bill 每个字段要求是 [{value: 字符串}] 结构（实测：直接传字符串会反序列化失败）。"""
    out = {}
    for key, val in bill.items():
        if val is None or val == "":
            continue
        out[key] = [{"value": str(val)}]
    return out


ENVELOPE_EMPTY_BLOCKS = ("6", "11", "12", "17", "21", "1009")


_RATE_CACHE = {"at": 0.0, "data": {}}
_RATE_CACHE_FILE = DB_PATH.parent / "fumeng_rates.json"
_RATE_REFRESHING = {"on": False}


def _read_rate_cache():
    try:
        raw = json.loads(_RATE_CACHE_FILE.read_text("utf-8"))
        return float(raw.get("at") or 0), (raw.get("data") or {})
    except (OSError, ValueError):
        return 0.0, {}


def _write_rate_cache(data: dict) -> None:
    try:
        _RATE_CACHE_FILE.write_text(
            json.dumps({"at": time.time(), "data": data}, ensure_ascii=False), "utf-8")
    except OSError:
        pass


def _fetch_rates() -> dict:
    out = {}
    try:
        for row in recent_orders():
            bill_code = row.get("billCode") or ""
            if not bill_code:
                continue
            detail = order_detail(bill_code=bill_code, struct_id=1)
            if isinstance(detail, list):
                detail = detail[0] if detail else {}
            usd = detail.get("usdExRate")
            cny = detail.get("cnyExRate")
            if usd not in (None, "", 0, 0.0) and cny not in (None, "", 0, 0.0):
                out = {"usdExRate": usd, "cnyExRate": cny}
                break
    except FumengError:
        out = {}
    return out


def _refresh_rates_async() -> None:
    if _RATE_REFRESHING["on"]:
        return
    _RATE_REFRESHING["on"] = True

    def run():
        try:
            exchange_rates(refresh=True)
        finally:
            _RATE_REFRESHING["on"] = False

    threading.Thread(target=run, name="rate-refresh", daemon=True).start()


def exchange_rates(refresh: bool = False) -> dict:
    """美元汇率 / 本币汇率（订单详情反查）。

    表单只读内存/磁盘缓存，不再因缓存过期而阻塞；过期后由后台线程刷新。
    """
    if not refresh:
        if _RATE_CACHE["data"] and time.time() - _RATE_CACHE["at"] < 600:
            return _RATE_CACHE["data"]
        at, data = _read_rate_cache()
        if data:
            _RATE_CACHE.update({"at": at, "data": data})
            if time.time() - at > 6 * 3600:
                _refresh_rates_async()
            return data
    out = _fetch_rates()
    if out:
        _RATE_CACHE.update({"at": time.time(), "data": out})
        _write_rate_cache(out)
    return out


def create_order(header: dict, items: list[dict], payments: list[dict] | None = None) -> dict:
    """新增销售订单：必须用分块信封（bill: {1:表头, 2:商品, 9:收款计划,...}）。

    实测（2026-11-27）：扁平结构 {bill:{字段}, "2":[...]} 在 bill-server 会报
    「系统异常」空指针；改成分块信封后即可进入必填项校验。
    """
    blocks = {"1": [header], "2": [], "9": [], **{k: [] for k in ENVELOPE_EMPTY_BLOCKS}}
    for idx, it in enumerate(items, 1):
        row = {k: v for k, v in it.items() if v not in (None, "")}
        row.setdefault("rowId", f"row_{idx}")
        blocks["2"].append(row)
    for idx, pay in enumerate(payments or [], 1):
        row = {k: v for k, v in pay.items() if v not in (None, "")}
        row.setdefault("rowId", f"pay_{idx}")
        blocks["9"].append(row)

    body = {
        "bill": blocks,
        "moduleCode": MODULE_ORDER,
        "cid": company_id(),
        "moduleProcessGroupVo": {},
        "submitApprovalRequest": {"autoOperatorFlag": True,
                                  "moduleCode": MODULE_ORDER, "optCode": "otNew"},
    }
    data = _call("add", body, timeout=60)
    node = data.get("data")
    if isinstance(node, list):
        node = node[0] if node else {}
    return node if isinstance(node, dict) else {"keyId": node}


def order_snapshot(bill_code: str = "", master_key: str = "") -> dict:
    """拉表头 + 商品明细，整理成前端可直接渲染的结构。"""
    header = order_detail(bill_code=bill_code, master_key=master_key, struct_id=1)
    if isinstance(header, list):
        header = header[0] if header else {}
    items = order_detail(bill_code=bill_code, master_key=master_key, struct_id=2)
    if isinstance(items, dict):
        items = [items] if items else []
    conv = header.get("_convert") or {}

    def pick(key):
        return conv.get(key) or header.get(key) or ""

    rows = []
    for idx, it in enumerate(items or [], 1):
        ic = it.get("_convert") or {}
        rows.append({
            "no": idx,
            "spuCode": it.get("spuCode") or ic.get("spuCode_2") or "",
            "spuName": it.get("spuName") or ic.get("spuName_2") or "",
            # 界面「产品名称」= 明细 customstr1（如“开关电源”）；品牌 = customint1 字典名
            "productName": ic.get("customstr1") or it.get("customstr1") or ic.get("hsName") or "",
            "brand": ic.get("customint1") or "",
            "spuSpec": it.get("spuSpec") or "",
            "qty": it.get("saleQty") if it.get("saleQty") is not None else ic.get("saleQty_2", ""),
            "unit": ic.get("unit") or "",
            "price": it.get("salePrice") if it.get("salePrice") is not None else ic.get("salePrice_2", ""),
            "amount": it.get("totAmt") if it.get("totAmt") is not None else ic.get("totAmt_2", ""),
            "hsCode": it.get("hsCode") or "",
            "gw": it.get("GW") if it.get("GW") is not None else "",
            "volume": it.get("volume") if it.get("volume") is not None else "",
            "boxQty": it.get("boxQty") if it.get("boxQty") is not None else "",
            "unitVol": it.get("unitVol") if it.get("unitVol") is not None else "",
            "remarks": it.get("remarks") or "",
        })

    return {
        "billCode": header.get("billCode") or bill_code,
        "masterKey": header.get("key_id") or master_key,
        "header": {
            "客户": header.get("custName") or "",
            "客户编号": header.get("custCode") or "",
            "国家": pick("countryid"),
            "合同日期": pick("orderDate"),
            "约定交货期": pick("deliveryDate"),
            "订单摘要": pick("billTitle"),
            "客户PO": header.get("custOrderCode") or "",
            "交易条款": pick("tradeMode"),
            "结算币种": pick("cur"),
            "运输方式": pick("transMode"),
            "收款约定": pick("payTerms"),
            "起运港": pick("startPort"),
            "目的港": pick("arrivePort"),
            "所属人": pick("custOwner"),
            "客户特殊要求": header.get("remarks") or "",
            "合同总金额": header.get("totOrderAmt") or "",
            "审批状态": pick("auditState"),
        },
        "items": rows,
        "fetchedAt": now_iso(),
    }


# ------------------------------------------------------------------ 商品 / 字典 / 业务员
def products(max_pages: int = 60) -> list[dict]:
    out, frm = [], 0
    for _ in range(max_pages):
        data = _call("page", {"moduleCode": MODULE_PRODUCT,
                              "page": {"from": frm, "size": 200},
                              "withoutRight": True}, timeout=40)
        node = data.get("data") or {}
        rows = node.get("list") or node.get("rows") or []
        total = int(node.get("totalNum") or node.get("total") or 0)
        out.extend(rows)
        if not rows or (total and len(out) >= total):
            break
        frm += 200
    return out


def sync_products(db) -> dict:
    from ..models import FumengProduct

    rows = products()
    now = now_iso()
    for row in rows:
        spu_id = str(row.get("key_id") or row.get("spuId") or "").strip()
        if not spu_id:
            continue
        obj = db.get(FumengProduct, spu_id) or FumengProduct(spu_id=spu_id)
        obj.spu_code = (row.get("billCode") or "")[:80]
        obj.spu_name = (row.get("spuName") or "")[:200]
        obj.en_name = (row.get("enSpuName") or "")[:200]
        obj.spu_spec = ""
        obj.unit = str(row.get("unit") or "")[:20]
        price = row.get("recentSalesPriceUsd") or 0
        obj.sale_price = f"{float(price):.2f}" if price else ""
        obj.category = str(row.get("category") or "")[:60]
        obj.raw = json.dumps(row, ensure_ascii=False)[:8000]
        obj.synced_at = now
        db.merge(obj)
    db.commit()
    return {"products": len(rows), "syncedAt": now}


# ------------------------------------------------------------------ 客户档案
_CUST_CACHE = {"at": 0.0, "rows": []}
_ORDER_CACHE = {"at": 0.0, "rows": []}


def recent_orders(use_cache: bool = True) -> list[dict]:
    """最近订单（缓存 10 分钟），用于反查「员工编号 / 客户简码」这类单据级默认值。"""
    if use_cache and _ORDER_CACHE["rows"] and time.time() - _ORDER_CACHE["at"] < 600:
        return _ORDER_CACHE["rows"]
    rows = list_orders(800)
    _ORDER_CACHE.update({"at": time.time(), "rows": rows})
    return rows


def order_field_defaults(cust_id: str, owner_ct_id: str) -> dict:
    """孚盟销售订单必填但不在客户档案里的自定义字段，用历史订单反推。

    customstr1 = 员工编号（按所属人），customstr5 = 客户简码（按客户）。
    """
    out: dict[str, str] = {}
    for row in recent_orders():
        if "customstr5" not in out and str(row.get("custId")) == str(cust_id):
            val = str(row.get("customstr5") or "").strip()
            if val:
                out["customstr5"] = val
        if "customstr1" not in out and str(row.get("ownerCtId")) == str(owner_ct_id):
            val = str(row.get("customstr1") or "").strip()
            if val:
                out["customstr1"] = val
        if len(out) == 2:
            break
    return out


def customer_archive(cust_id: str) -> dict:
    """按客户ID取孚盟客户档案，用于带出客户代码 / 国家 / 联系人。"""
    key = str(cust_id or "").strip()
    if not key:
        return {}
    for row in customers():
        if str(row.get("key_id")) == key:
            return row
    return {}


def search_customers(keyword: str = "", size: int = 30) -> list[dict]:
    """客户下拉搜索：优先用孚盟 quickSelection，失败时退回本地全量过滤。"""
    kw = (keyword or "").strip()
    size = max(1, min(int(size or 30), 100))
    body = {"moduleCode": MODULE_CUSTOMER,
            "page": {"from": 0, "size": size},
            "withoutRight": True}
    if kw:
        body["quickSelection"] = {"fieldValue": kw}
    try:
        data = _call("page", body, timeout=40)
        rows = (data.get("data") or {}).get("list") or []
    except FumengError:
        rows = []
    if not rows:
        k = kw.lower()
        rows = [r for r in customers()
                if not k or k in str(r.get("custName") or "").lower()
                or k in str(r.get("billCode") or "").lower()][:size]
    out = []
    for row in rows:
        conv = row.get("_convert") or {}
        out.append({
            "custId": str(row.get("key_id") or ""),
            "custName": str(row.get("custName") or ""),
            "custCode": str(row.get("billCode") or ""),
            "custShortName": str(row.get("custShortName") or ""),
            "countryId": int(row.get("countryId") or 0),
            "countryName": str(conv.get("countryId") or ""),
            "countryCode": str(row.get("nationalFlag") or row.get("customstr4") or ""),
        })
    return out


def customer_profile(cust_id: str) -> dict:
    """把客户档案转成下单表头需要的客户字段（含中文国家名，供前端展示）。"""
    row = customer_archive(cust_id)
    if not row:
        return {}
    conv = row.get("_convert") or {}
    return {
        "custId": str(row.get("key_id") or ""),
        "custName": str(row.get("custName") or ""),
        "custCode": str(row.get("billCode") or ""),
        "custShortName": str(row.get("custShortName") or ""),
        "countryId": int(row.get("countryId") or 0),
        "countryName": str(conv.get("countryId") or ""),
        "countryCode": str(row.get("nationalFlag") or row.get("customstr4") or ""),
        "contId": str(row.get("contId") or ""),
        "contName": str(row.get("contName") or ""),
        "mailAddress": str(row.get("mailAddress") or ""),
        "custAddr": str(row.get("custAddr") or ""),
        "ownerCtId": str(row.get("ownerCtId") or ""),
    }


_CUST_LOCK = threading.Lock()


def customers(size: int = 200, max_pages: int = 40, use_cache: bool = True) -> list[dict]:
    """拉全量客户档案；进程内缓存 10 分钟，并发请求只加载一次。"""
    if use_cache and _CUST_CACHE["rows"] and time.time() - _CUST_CACHE["at"] < 600:
        return _CUST_CACHE["rows"]
    with _CUST_LOCK:
        if _CUST_CACHE["rows"] and time.time() - _CUST_CACHE["at"] < 600:
            return _CUST_CACHE["rows"]
        out, frm = [], 0
        for _ in range(max_pages):
            data = _call("page", {"moduleCode": MODULE_CUSTOMER,
                                  "page": {"from": frm, "size": size},
                                  "withoutRight": True}, timeout=40)
            node = data.get("data") or {}
            rows = node.get("list") or []
            total = int(node.get("totalNum") or 0)
            out.extend(rows)
            if not rows or (total and len(out) >= total):
                break
            frm += size
        _CUST_CACHE.update({"at": time.time(), "rows": out})
        return out


def warm_customer_cache() -> None:
    """启动后台预热客户档案缓存，避免第一笔订单表单等待全量翻页。"""
    try:
        customers()
    except Exception:  # noqa: BLE001
        pass


def sync_customer_archive(db) -> dict:
    """把孚盟全量客户档案落到本地表 fumeng_customers（下单表单秒查，不再实时调接口）。"""
    from ..models import FumengCustomer

    rows = customers()
    now = now_iso()
    existing = {c.cust_id: c for c in db.query(FumengCustomer).all()}
    added = updated = 0
    for r in rows:
        cid = cust_id_of(r)
        if not cid:
            continue
        conv = r.get("_convert") or {}
        obj = existing.get(cid)
        if obj is None:
            obj = FumengCustomer(cust_id=cid)
            db.add(obj)
            added += 1
        else:
            updated += 1
        obj.cust_name = str(r.get("custName") or "")[:200]
        obj.cust_code = str(r.get("billCode") or "").strip()[:80]
        obj.cust_short = str(r.get("custShortName") or "").strip()[:120]
        obj.country_id = int(r.get("countryId") or 0)
        obj.country_name = str(conv.get("countryId") or "")[:80]
        obj.mail = str(r.get("mailAddress") or "").strip()[:160]
        obj.owner_ct = str(r.get("ownerCtId") or "").strip()[:40]
        obj.cust_addr = str(r.get("custAddr") or "").strip()[:300]
        for key in ("whatsapp", "mobile", "tel"):
            raw = re.sub(r"\D", "", str(r.get(key) or ""))
            setattr(obj, key, raw[:40])
        obj.cont_name = str(r.get("contName") or "").strip()[:120]
        obj.synced_at = now
    db.commit()
    return {"total": len(rows), "added": added, "updated": updated, "syncedAt": now}


def archive_rows(db) -> list[dict]:
    """本地客户档案表转成和孚盟接口一致的结构，供其他同步逻辑复用。"""
    from ..models import FumengCustomer

    rows = db.query(FumengCustomer).all()
    return [{
        "key_id": r.cust_id,
        "custName": r.cust_name,
        "billCode": r.cust_code,
        "custShortName": r.cust_short,
        "countryId": r.country_id,
        "mailAddress": r.mail,
        "ownerCtId": r.owner_ct,
        "custAddr": r.cust_addr,
        "whatsapp": r.whatsapp,
        "mobile": r.mobile,
        "tel": r.tel,
        "contName": r.cont_name,
        "_convert": {"countryId": r.country_name},
    } for r in rows]


def sync_whatsapp_numbers(db) -> dict:
    """把孚盟客户档案的 WhatsApp 号 / 客户编号 / 客户简码回填到本地（仅填空值）。

    目的：客户卡片和下单表单直接用本地数据，不再实时请求孚盟档案。
    """
    from ..models import Customer

    rows = archive_rows(db) or customers()
    by_id = {str(r.get("key_id") or ""): r for r in rows}
    filled = 0
    coded = 0
    for c in db.query(Customer).filter(Customer.external_id != "").all():
        row = by_id.get(str(c.external_id or "").strip())
        if not row:
            continue
        if not (c.whatsapp or "").strip():
            num = ""
            for key in ("whatsapp", "mobile", "tel"):
                d = re.sub(r"\D", "", str(row.get(key) or ""))
                if 8 <= len(d) <= 15:
                    num = d
                    break
            if num:
                c.whatsapp = num
                filled += 1
        if not (c.fumeng_cust_code or "").strip():
            code = str(row.get("billCode") or "").strip()
            if code:
                c.fumeng_cust_code = code[:80]
                coded += 1
        if not (c.fumeng_cust_short or "").strip():
            short = str(row.get("custShortName") or "").strip()
            if short:
                c.fumeng_cust_short = short[:120]
    db.commit()
    return {"filled": filled, "coded": coded}


def cust_id_of(row: dict) -> str:
    return str(row.get("key_id") or "").strip()


def sync_orders(db, size: int = 5000) -> dict:
    """把孚盟销售订单索引落到本地 fumeng_orders，并刷新客户的新/老客户状态。"""
    from ..models import FumengOrderRef

    rows = list_orders(size)
    now = now_iso()
    existing = {o.bill_code: o for o in db.query(FumengOrderRef).all()}
    added = updated = 0
    for r in rows:
        code = str(r.get("billCode") or "").strip()
        if not code:
            continue
        obj = existing.get(code)
        if obj is None:
            obj = FumengOrderRef(bill_code=code)
            db.add(obj)
            added += 1
        else:
            updated += 1
        obj.cust_id = str(r.get("custId") or "").strip()[:80]
        obj.cust_code = str(r.get("custCode") or "").strip()[:80]
        obj.cust_name = str(r.get("custName") or "")[:200]
        obj.order_date = str(r.get("orderDate") or r.get("createDate") or "")[:40]
        obj.owner_ct = str(r.get("ownerCtId") or "")[:40]
        amount = r.get("totOrderAmt") or r.get("actualAmt") or r.get("qtyAmt") or ""
        obj.amount = str(amount)[:40]
        obj.goods_desc = str(r.get("goodsDesc") or "")[:400]
        obj.synced_at = now
    db.commit()
    marked = mark_customer_kind(db)
    return {"total": len(rows), "added": added, "updated": updated, "marked": marked}


def mark_customer_kind(db) -> dict:
    """按本地订单索引刷新客户状态：有历史订单=old（老客户），否则=new（新客户）。"""
    from ..models import Customer, FumengOrderRef

    ids = {str(r[0]) for r in db.query(FumengOrderRef.cust_id)
           .filter(FumengOrderRef.is_ignored.is_(False)).distinct().all() if r[0]}
    codes = {str(r[0]) for r in db.query(FumengOrderRef.cust_code)
             .filter(FumengOrderRef.is_ignored.is_(False)).distinct().all() if r[0]}
    changed = 0
    for c in db.query(Customer).filter(Customer.origin == "auto").all():
        old = ((c.external_id and str(c.external_id) in ids)
               or (c.fumeng_cust_code and str(c.fumeng_cust_code) in codes))
        kind = "old" if old else "new"
        if c.customer_kind != kind:
            c.customer_kind = kind
            changed += 1
        if old and c.rating != "A":
            c.rating = "A"  # 老客户评级统一为 A，仅新客户参与 A/B/C/D 评级
            changed += 1
        if old:
            for opp in c.opportunities:
                if opp.rating != "A":
                    opp.rating = "A"
                    changed += 1
    db.commit()
    return {"changed": changed}


def find_customer(email: str = "", code: str = "", name: str = "") -> dict:
    """按邮箱 → 客户编号 → 客户名称依次匹配孚盟客户档案。"""
    rows = customers()
    mail = (email or "").strip().lower()
    code = (code or "").strip().upper()
    name = (name or "").strip().lower()
    if mail:
        for row in rows:
            if str(row.get("mailAddress") or "").strip().lower() == mail:
                return row
    if code:
        for row in rows:
            if str(row.get("billCode") or "").strip().upper() == code:
                return row
    if name:
        for row in rows:
            if str(row.get("custName") or "").strip().lower() == name:
                return row
    return {}


def sync_customer_ids(db) -> dict:
    """给我方客户补齐孚盟客户ID（external_id）：邮箱全等优先，其次公司名全等。"""
    from sqlalchemy import or_

    from ..models import Customer

    rows = archive_rows(db) or customers()
    by_mail: dict[str, str] = {}
    by_name: dict[str, str] = {}
    for row in rows:
        key = cust_id_of(row)
        if not key:
            continue
        mail = str(row.get("mailAddress") or "").strip().lower()
        if mail:
            by_mail.setdefault(mail, key)
        name = str(row.get("custName") or "").strip().lower()
        if name:
            by_name.setdefault(name, key)

    targets = (db.query(Customer)
               .filter(or_(Customer.external_id.is_(None), Customer.external_id == "",
                           Customer.external_id.like("ai:%")))
               .all())
    matched, missing = [], []
    for c in targets:
        key = (by_mail.get((c.email or "").strip().lower())
               or by_name.get((c.company or "").strip().lower()))
        if key:
            c.external_id = key
            matched.append({"id": c.id, "company": c.company, "email": c.email, "custId": key})
        else:
            missing.append({"id": c.id, "company": c.company, "email": c.email})
    db.commit()
    return {"scanned": len(rows), "matched": matched,
            "missing": missing[:50], "missingCount": len(missing)}


def sync_dict_and_people(db) -> dict:
    """用最近订单反查：业务员 ctId/deptKey + 枚举字典（码 ↔ 名称）。

    取样策略（控制接口调用次数）：
      · 每个 ownerCtId 取 1 张订单 → 反查业务员中文名（同名多账号时取订单量最多的）
      · 每个 tradeMode / transMode / cur 取值各取 1 张订单 → 反查码值名称
    """
    from collections import Counter

    from ..models import FumengDict, User

    orders = list_orders(500)
    pair_count: Counter = Counter()
    samples: dict[str, str] = {}
    for row in orders:
        ct_id = str(row.get("ownerCtId") or "").strip()
        if ct_id:
            pair_count[(ct_id, str(row.get("ownerDeptKey") or "").strip())] += 1
            samples.setdefault("ct:" + ct_id, row.get("billCode") or "")
        for kind in ("tradeMode", "transMode", "cur"):
            code = str(row.get(kind) or "").strip()
            if code:
                samples.setdefault(f"{kind}:{code}", row.get("billCode") or "")

    dicts: dict[str, dict[str, str]] = {k: {} for k in DICT_KINDS}
    dicts["brand"] = {}   # 产品品牌：明细自定义字段 customint1（1=明纬 2=金升阳 7=西门子）
    ct_name: dict[str, str] = {}
    errors = 0
    for bill_code in {v for v in samples.values() if v}:
        try:
            detail = order_detail(bill_code=bill_code, struct_id=1)
            if isinstance(detail, list):
                detail = detail[0] if detail else {}
            conv = detail.get("_convert") or {}
            ct_id = str(detail.get("ownerCtId") or "").strip()
            name = (conv.get("custOwner") or "").strip()
            if ct_id and name:
                ct_name[ct_id] = name
            for kind in DICT_KINDS:
                code = str(detail.get(kind) or "").strip()
                label = str(conv.get(kind) or "").strip()
                if code and label:
                    dicts[kind][code] = label
        except FumengError:
            errors += 1

    # 计量单位码值：取一张订单的商品行补充
    sample_code = next((v for v in samples.values() if v), "")
    if sample_code:
        try:
            items = order_detail(bill_code=sample_code, struct_id=2)
            if isinstance(items, dict):
                items = [items]
            for it in items or []:
                ic = it.get("_convert") or {}
                code = str(it.get("unit") or "").strip()
                label = str(ic.get("unit") or "").strip()
                if code and label:
                    dicts["unit"][code] = label
        except FumengError:
            errors += 1

    # 产品品牌码值：扫最近若干订单的商品行（最多 12 张，够覆盖常用品牌）
    for bill_code in [o.get("billCode") for o in orders[:12] if o.get("billCode")]:
        try:
            rows = order_detail(bill_code=bill_code, struct_id=2)
            if isinstance(rows, dict):
                rows = [rows]
            for it in rows or []:
                ic = it.get("_convert") or {}
                code = str(it.get("customint1") or "").strip()
                label = str(ic.get("customint1") or "").strip()
                if code and label:
                    dicts["brand"][code] = label
        except FumengError:
            errors += 1
        if len(dicts["brand"]) >= 5:
            break

    now = now_iso()
    dict_count = 0
    for kind, mapping in dicts.items():
        for code, label in mapping.items():
            obj = db.query(FumengDict).filter(FumengDict.kind == kind, FumengDict.code == code).first()
            if not obj:
                obj = FumengDict(kind=kind, code=code)
                db.add(obj)
            obj.label = label[:120]
            obj.synced_at = now
            dict_count += 1
    db.commit()

    # 同一个中文名可能有多个孚盟账号：优先取「正常部门Key（820xxx）」且订单量最多的那组
    def _score(item: tuple) -> tuple:
        _ct, dept, count = item
        return (1 if str(dept).startswith("820") else 0, count)

    best: dict[str, tuple] = {}
    for (ct_id, dept_key), count in pair_count.items():
        name = ct_name.get(ct_id)
        if not name:
            continue
        cand = (ct_id, dept_key, count)
        cur = best.get(name)
        if not cur or _score(cand) > _score(cur):
            best[name] = cand

    matched, unmatched, multi = [], [], []
    for name, (ct_id, dept_key, count) in best.items():
        user = db.query(User).filter(User.name == name).first()
        if not user:
            unmatched.append(name)
            continue
        user.fumeng_ct_id = ct_id[:40]
        user.fumeng_dept_key = dept_key[:40]
        matched.append({"username": user.username, "name": name, "ctId": ct_id,
                        "deptKey": dept_key, "orders": count})
    for name, (ct_id, dept_key, count) in best.items():
        ids = {c for (c, _d), n in pair_count.items() if ct_name.get(c) == name}
        if len(ids) > 1:
            multi.append({"name": name, "chosen": ct_id, "all": sorted(ids)})
    db.commit()

    return {"ordersScanned": len(orders), "matched": matched, "unmatched": sorted(set(unmatched)),
            "multiAccount": multi, "dictEntries": dict_count, "errors": errors, "syncedAt": now}
