"""WhatsApp 聊天记录：孚盟开放平台同步 + 按客户/业务员归类。

数据源（2026-11-27 文档）：
  · 聊天记录  POST /bill-server/pure/queryWhatsappChatRecord
  · 联系人    POST /open-platform-server/pure/queryWhatsappContacts
  · 组织架构  GET  /bill-server/pure/getAllOrganizationStructure

时效：孚盟接口支持任意 ≤24h 时间窗，本系统每 10 分钟拉最近 24h，按消息 code 去重。
"""
import json
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from ..config import FUMENG_CRED, FUMENG_CRED_FALLBACK
from ..utils import now_iso
from . import fumeng_openapi as fm

CHAT_PATH = "/bill-server/pure/queryWhatsappChatRecord"
CONTACT_PATH = "/open-platform-server/pure/queryWhatsappContacts"
ORG_PATH = "/bill-server/pure/getAllOrganizationStructure"

_ORG_CACHE = {"at": 0.0, "map": {}}
_SYNC_LOCK = threading.Lock()   # 启动回补与定时轮询互斥，避免并发写库冲突


def digits(value) -> str:
    return re.sub(r"\D", "", str(value or ""))


def api_post(path: str, body: dict, timeout: int = 60):
    """带令牌的 POST，返回 data；令牌失效自动换新重试一次。"""
    try:
        data = fm._connect_with_retry(path, body, fm.token(), timeout)
    except fm.FumengError as exc:
        if str(exc) != "__401__":
            raise
        data = fm._connect_with_retry(path, body, fm.token(force=True), timeout)
    if str(data.get("code")) != "0":
        msg = str(data.get("msg") or (data.get("message") or {}).get("errorMessage") or "")
        raise fm.FumengError(msg or f"孚盟返回 code={data.get('code')}")
    return data.get("data")


def org_map(use_cache: bool = True) -> dict:
    """ctId -> {name, mobile, wa}；业务员 WhatsApp 号规则：11 位且 1 开头 → 前缀 86。"""
    # 组织架构接口可能返回空（无 contactList），空结果也要缓存，否则每次请求都外呼孚盟
    if use_cache and _ORG_CACHE["at"] and time.time() - _ORG_CACHE["at"] < 600:
        return _ORG_CACHE["map"]
    url_path = ORG_PATH
    data = None
    try:
        import urllib.request
        req = urllib.request.Request(fm.BASE + url_path, method="GET")
        req.add_header("accessToken", fm.token())
        with urllib.request.urlopen(req, timeout=40) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception as exc:  # noqa: BLE001
        raise fm.FumengError(f"获取组织架构失败：{str(exc)[:120]}")
    if str(data.get("code")) != "0":
        raise fm.FumengError(str(data.get("msg") or "组织架构接口返回异常"))

    out: dict[str, dict] = {}

    def walk(nodes):
        for dept in nodes or []:
            for ct in dept.get("contactList") or []:
                ct_id = str(ct.get("ctId") or "").strip()
                mobile = str(ct.get("mobile") or "").strip()
                wa = ("86" + mobile) if (len(mobile) == 11 and mobile.startswith("1")) else mobile
                if ct_id:
                    out[ct_id] = {"name": ct.get("realName") or ct.get("userName") or "",
                                  "mobile": mobile, "wa": digits(wa)}
            walk(dept.get("childList") or [])

    walk(data.get("data") or [])
    _ORG_CACHE.update({"at": time.time(), "map": out})
    return out


def owner_wa(ct_id: str) -> str:
    try:
        return org_map().get(str(ct_id or ""), {}).get("wa", "")
    except fm.FumengError:
        return ""


_ACCOUNT_MAP_CACHE = {"at": 0.0, "map": {}}


def account_map(db) -> dict:
    """从已同步消息里推断「我方账号 -> 账号显示名」（组织架构接口常为空，用消息里的 accId 兜底）。"""
    from ..models import WaMessage
    from sqlalchemy import func

    now = time.time()
    if _ACCOUNT_MAP_CACHE["map"] and now - _ACCOUNT_MAP_CACHE["at"] < 600:
        return _ACCOUNT_MAP_CACHE["map"]
    rows = (db.query(WaMessage.contact_wa, WaMessage.acc_name, func.count())
            .filter(WaMessage.acc_name != "")
            .group_by(WaMessage.contact_wa, WaMessage.acc_name).all())
    best: dict[str, tuple[str, int]] = {}
    for wa, name, cnt in rows:
        cur = best.get(wa)
        if cur is None or cnt > cur[1]:
            best[wa] = (name, cnt)
    out = {wa: val[0] for wa, val in best.items()}
    _ACCOUNT_MAP_CACHE.update({"at": now, "map": out})
    return out


def _norm_name(name: str) -> str:
    import re as _re
    parts = [p for p in _re.split(r"[^A-Za-z]+", str(name or "").lower()) if p]
    return parts[0] if parts else ""


def accounts_by_english(db, english_name: str) -> list:
    """按业务员英文名匹配我方 WhatsApp 账号（未绑定孚盟 ctId 时兜底，如 Brown）。"""
    en = _norm_name(english_name or "")
    if not en:
        return []
    import difflib
    out = []
    for acc_wa, name in account_map(db).items():
        token = _norm_name(name)
        if not token:
            continue
        if token == en or token.startswith(en) or en.startswith(token):
            out.append(acc_wa)
        elif difflib.SequenceMatcher(None, token, en).ratio() >= 0.8:
            out.append(acc_wa)
    return out


def owner_accounts(db, ct_id: str) -> list:
    """业务员（孚盟 ctId）对应的我方 WhatsApp 账号列表。

    只读本地：优先用户表上后台解析好的 wa_accounts，其次已缓存的组织架构，
    最后按英文名匹配消息里的账号显示名。请求路径不再外呼孚盟，避免对方接口慢导致聊天打不开。
    """
    ct_id = str(ct_id or "").strip()
    if not ct_id:
        return []
    from ..models import User

    user = db.query(User).filter(User.fumeng_ct_id == ct_id).first()
    if not user:
        return []
    saved = [a for a in str(user.wa_accounts or "").replace(" ", "").split(",") if a]
    if saved:
        return saved
    wa = (_ORG_CACHE["map"].get(ct_id) or {}).get("wa", "") if _ORG_CACHE["map"] else ""
    if wa:
        return [wa]
    return accounts_by_english(db, user.english_name or "")


def refresh_owner_accounts(db) -> dict:
    """后台把「业务员 -> WhatsApp 账号」解析结果写回用户表（组织架构优先，英文名兜底）。"""
    from ..models import User

    try:
        mapping = org_map()
    except fm.FumengError:
        mapping = {}
    updated = 0
    for user in db.query(User).filter(User.fumeng_ct_id.isnot(None),
                                       User.fumeng_ct_id != "").all():
        ct = str(user.fumeng_ct_id).strip()
        accs = []
        wa = (mapping.get(ct) or {}).get("wa", "")
        if wa:
            accs = [wa]
        elif user.english_name:
            accs = accounts_by_english(db, user.english_name)
        if not accs:
            continue
        text = ",".join(accs)
        if text != (user.wa_accounts or ""):
            user.wa_accounts = text
            updated += 1
    db.commit()
    return {"updated": updated, "org": len(mapping)}


_CONTACT_CACHE: dict = {}


def contacts(account: str, numbers) -> list:
    """查询业务员账号下这些号码对应的孚盟客户档案（10 分钟缓存，用于 custId 精确校验）。"""
    acct = digits(account)
    nums = sorted({digits(n) for n in (numbers or []) if digits(n)})
    if not acct or not nums:
        return []
    key = (acct, tuple(nums))
    ent = _CONTACT_CACHE.get(key)
    if ent and time.time() - ent[0] < 600:
        return ent[1]
    data = api_post(CONTACT_PATH, {"contactWhatsapp": acct,
                                   "custContactWhatsappList": nums[:1000]}, timeout=10) or []
    if len(_CONTACT_CACHE) > 500:
        _CONTACT_CACHE.clear()
    _CONTACT_CACHE[key] = (time.time(), data)
    return data


def _msg_ts(row: dict) -> int:
    message = row.get("message") or {}
    mm = message.get("message") or {}
    ts = mm.get("messageTimestamp") or row.get("messageTime") or 0
    try:
        ts = int(float(ts))
    except (TypeError, ValueError):
        ts = 0
    if ts and ts < 10 ** 11:     # 秒级
        ts *= 1000
    if not mm.get("messageTimestamp") and ts:
        ts -= 8 * 3600 * 1000    # 兜底字段按北京时间存成 UTC，回退 8 小时
    return ts


PLACEHOLDERS = {
    "imageMessage": "[图片]",
    "videoMessage": "[视频]",
    "audioMessage": "[语音]",
    "documentMessage": "[文件]",
    "stickerMessage": "[表情]",
    "locationMessage": "[位置]",
    "contactMessage": "[名片]",
    "templateMessage": "[模板消息]",
    "extendedTextMessage": "[引用消息]",
}


def _text(row: dict) -> str:
    message = row.get("message") or {}
    mm = message.get("message") or {}
    for key in ("conversation", "text", "textContent"):
        val = mm.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    content = str(row.get("content") or "").strip()
    if content:
        return content
    return PLACEHOLDERS.get(str(row.get("messageType") or ""), "")


def _upsert(db, rows) -> int:
    from ..models import WaMessage

    new = 0
    pending: dict = {}  # 同一批里 code 可能重复，先按 batch 去重，避免 UNIQUE 冲突
    for row in rows:
        code = str(row.get("code") or "").strip()
        if not code:
            continue
        if int(row.get("deleteFlag") or 0) == 1:
            continue
        msg_type = str(row.get("messageType") or "")
        if msg_type == "sessionReceptionMessage":
            continue
        if str(row.get("roomId") or "").strip():
            continue  # 群聊消息不进入「业务员-客户」一对一会话
        contact = digits(row.get("contactWhatsapp"))
        cust = digits(row.get("custContactWhatsapp"))
        if not contact or not cust:
            continue
        obj = pending.get(code) or db.get(WaMessage, code)
        if obj is None:
            obj = WaMessage(code=code)
            db.add(obj)
            new += 1
        pending[code] = obj
        obj.session_id = f"{cust}_{contact}"
        obj.contact_wa = contact
        obj.cust_wa = cust
        obj.receive_flag = int(row.get("receiveFlag") or 0)
        obj.msg_type = msg_type[:40]
        obj.content = _text(row)[:4000]
        obj.msg_time = _msg_ts(row)
        message = row.get("message") or {}
        name = (message.get("pushName")
                or ((message.get("chat") or {}).get("displayName")) or "")
        obj.push_name = str(name)[:120]
        acc = message.get("accId") or {}
        obj.acc_name = str(acc.get("displayName") or "")[:120]
        obj.delete_flag = int(row.get("deleteFlag") or 0)
        obj.synced_at = now_iso()
    db.commit()
    return new


def sync_window(db, start: datetime, end: datetime) -> dict:
    """同步一个 ≤24h 的窗口（自动翻页）。"""
    got, new, pages = 0, 0, 0
    cursor = ""
    while True:
        body = {
            "startTime": start.strftime("%Y-%m-%d %H:%M:%S"),
            "endTime": end.strftime("%Y-%m-%d %H:%M:%S"),
            "searchSize": 500,
        }
        if cursor:
            body["searchAfterValue"] = cursor
        data = api_post(CHAT_PATH, body)
        rows = (data or {}).get("chatRecordVos") or []
        got += len(rows)
        new += _upsert(db, rows)
        pages += 1
        cursor = (data or {}).get("searchAfterValue") or ""
        if not cursor or not rows or pages > 200:
            break
    return {"got": got, "new": new, "pages": pages}


def sync_recent(db, hours: int = 24) -> dict:
    end = datetime.now()
    start = end - timedelta(hours=hours)
    with _SYNC_LOCK:
        return sync_window(db, start, end)


def sync_days(db, days: int = 3) -> dict:
    """按自然日回补（每窗一天，避免超过 24h 限制）。"""
    total = {"got": 0, "new": 0, "pages": 0}
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    with _SYNC_LOCK:
        for i in range(days, 0, -1):
            start = today - timedelta(days=i)
            end = start + timedelta(hours=23, minutes=59, seconds=59)
            res = sync_window(db, start, end)
            for key in total:
                total[key] += res[key]
            time.sleep(0.3)
    return total
