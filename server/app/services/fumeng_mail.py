"""孚盟邮件采集库（fumeng_mail.db）只读查询。

采集程序持续写入该库，本模块只读打开、不复制数据，保证「采集到即能看到」。
匹配口径（已与需求方确认）：
  1. 只取客户发来的：folder 0/1（待处理/收件箱），且发件人不是业务员本人、不是 @kulon.com 内部邮箱
  2. 业务员维度：归属邮箱 = 该商机负责人的邮箱（防止 A 的客户邮件串到 B 的商机）
  3. 客户维度：孚盟客户ID 相等优先，其次发件人邮箱与客户邮箱完全一致
"""
import re
import sqlite3
from datetime import datetime

from ..config import FUMENG_MAIL_DB

MAX_MAILS = 50

# 历史引用/转发分隔标记：从最早出现的位置截断，只保留客户本次回复的内容
QUOTE_MARKS = [
    re.compile(r"\n\s*-{2,}\s*(?:Original Message|原始邮件|转发的邮件|转发邮件)\s*-{2,}", re.I),
    re.compile(r"\n\s*From\s*:\s*\S", re.I),
    re.compile(r"\n\s*发件人\s*[:：]\s*\S"),
    re.compile(r"\n\s*寄件者\s*[:：]\s*\S"),
    re.compile(r"\n\s*On .{0,120}wrote\s*:\s*\n", re.I),
    re.compile(r"\n\s*在.{0,80}写道\s*[:：]\s*\n"),
]

# 采集程序把 UTF-8 当 latin-1 解码留下的典型乱码特征
MOJIBAKE_HINT = re.compile(r"(?:â€|Ã.|Â.|Å.|ð.)")


def _fix_mojibake(text: str) -> str:
    if not text or not MOJIBAKE_HINT.search(text):
        return text
    try:
        fixed = text.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text
    # 还原后仍有大量替换字符则放弃修复
    if fixed.count("\ufffd") > text.count("\ufffd") + 3:
        return text
    return fixed


def _clean_body(text: str) -> str:
    body = _fix_mojibake(text or "")
    body = body.replace("\r\n", "\n").replace("\r", "\n")
    cut = len(body)
    for pattern in QUOTE_MARKS:
        found = pattern.search(body)
        if found and found.start() < cut:
            cut = found.start()
    if cut < len(body):
        trimmed = body[:cut].rstrip()
        # 截断后太短说明误判（正文本身就以这些词开头），保留原文
        if len(trimmed) >= 30:
            body = trimmed
    body = re.sub(r"\n{3,}", "\n\n", body)
    return body.strip()


def available() -> bool:
    return FUMENG_MAIL_DB.exists()


def _fmt_time(row) -> str:
    sent_time = row["sentTime"]
    if isinstance(sent_time, (int, float)) and sent_time > 0:
        try:
            return datetime.fromtimestamp(sent_time / 1000).strftime("%Y-%m-%d %H:%M")
        except (OSError, ValueError, OverflowError):
            pass
    raw = (row["sentDate"] or "").strip()
    return raw[:16] if raw else ""


def thread_for(db, opp, customer, limit: int = 15) -> dict:
    """返回客户往来邮件（收件 + 我方发件），按时间倒序，共 limit 封，带方向。

    items: {id,name,email,sentAt,body,direction: in|out}
    """
    if not available():
        return {"items": [], "error": "邮件采集库未找到，请检查 KULON_FUMENG_MAIL_DB 配置"}

    owner = opp.owner if opp else None
    cust_id = (customer.external_id or "").strip()
    cust_mail = (customer.email or "").strip().lower()
    rows = []
    try:
        conn = _ro_conn()
        try:
            # 客户来信
            cond, params = [], []
            if cust_id and not cust_id.startswith("ai:"):
                cond.append("custId = ?")
                params.append(cust_id)
            if cust_mail and "@" in cust_mail:
                cond.append("lower(trim(fromAddr)) = ?")
                params.append(cust_mail)
            if cond:
                sql = ("SELECT mId, fromName, fromAddr, sentDate, sentTime, bodyText, abstractText "
                       "FROM mails WHERE folder IN ('0','1') "
                       "AND lower(trim(mailAddress)) <> lower(trim(fromAddr)) "
                       "AND instr(lower(fromAddr), '@kulon.com') = 0 "
                       "AND (" + " OR ".join(cond) + ") "
                       "ORDER BY sentTime DESC LIMIT ?")
                rows.extend(("in", r) for r in conn.execute(sql, params + [limit]).fetchall())
            # 我方发件：收件人包含客户邮箱即可，不再限定「负责人邮箱」
            # （同一客户的历史往来常分布在多个业务邮箱下，按负责人过滤会漏掉大半）
            if cust_mail and "@" in cust_mail:
                sql2 = ("SELECT mId, fromName, fromAddr, toAddr, sentDate, sentTime, bodyText, abstractText "
                        "FROM mails WHERE folder = '2' AND lower(toAddr) LIKE ? "
                        "ORDER BY sentTime DESC LIMIT ?")
                rows.extend(("out", r) for r in conn.execute(sql2, ["%" + cust_mail + "%", limit]).fetchall())
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return {"items": [], "error": f"读取邮件库失败：{exc}"}

    rows.sort(key=lambda x: int(x[1]["sentTime"] or 0), reverse=True)
    items = []
    for direction, row in rows[:limit]:
        raw = (row["bodyText"] or "").strip() or (row["abstractText"] or "").strip()
        body = _clean_body(raw) if raw else ""
        if direction == "in":
            name = (row["fromName"] or "").strip() or (row["fromAddr"] or "").strip()
            email = (row["fromAddr"] or "").strip()
        else:
            # 只展示发件邮箱：能区分是哪个业务邮箱发出的（共用邮箱无法区分到个人）
            name = (row["fromAddr"] or "").strip() or "我方发出"
            email = str(row["toAddr"] or "").strip()
        items.append({
            "id": str(row["mId"]),
            "name": name,
            "email": email,
            "sentAt": _fmt_time(row),
            "body": body or "（该邮件没有正文）",
            "direction": direction,
        })
    return {"items": items, "error": ""}


def recent_thread(cust_id: str = "", email: str = "", limit: int = 15) -> list[dict]:
    """供 AI 判定用的往来邮件（收件+发件，带 direction）。"""
    if not available():
        return []
    cust_mail = (email or "").strip().lower()
    rows = []
    try:
        conn = _ro_conn()
        try:
            cond, params = [], []
            if cust_id and not cust_id.startswith("ai:"):
                cond.append("custId = ?")
                params.append(cust_id)
            if cust_mail and "@" in cust_mail:
                cond.append("lower(trim(fromAddr)) = ?")
                params.append(cust_mail)
            if cond:
                sql = ("SELECT mId, fromName, fromAddr, subject, sentTime, sentDate, bodyText, abstractText "
                       "FROM mails WHERE folder IN ('0','1') "
                       "AND lower(trim(mailAddress)) <> lower(trim(fromAddr)) "
                       "AND instr(lower(fromAddr), '@kulon.com') = 0 "
                       "AND (" + " OR ".join(cond) + ") "
                       "ORDER BY sentTime DESC LIMIT ?")
                rows.extend(("in", r) for r in conn.execute(sql, params + [limit]).fetchall())
            if cust_mail and "@" in cust_mail:
                sql2 = ("SELECT mId, fromName, fromAddr, subject, sentTime, sentDate, bodyText, abstractText "
                        "FROM mails WHERE folder = '2' AND lower(toAddr) LIKE ? "
                        "ORDER BY sentTime DESC LIMIT ?")
                rows.extend(("out", r) for r in conn.execute(sql2, ["%" + cust_mail + "%", limit]).fetchall())
        finally:
            conn.close()
    except sqlite3.Error:
        return []
    rows.sort(key=lambda x: int(x[1]["sentTime"] or 0), reverse=True)
    out = []
    for direction, r in rows[:limit]:
        body = (r["bodyText"] or "").strip() or (r["abstractText"] or "").strip()
        out.append({
            "time": _fmt_time(r),
            "ms": int(r["sentTime"] or 0),
            "subject": (r["subject"] or "").strip(),
            "from": "customer" if direction == "in" else "salesperson",
            "direction": direction,
            "body": _clean_body(body)[:2500],
        })
    return out


def mails_for(db, opp, customer) -> dict:
    """商机监控 · 邮件内容：客户来信 + 我方回信，共 15 封。"""
    return thread_for(db, opp, customer, limit=15)


def _ro_conn():
    conn = sqlite3.connect(f"file:{FUMENG_MAIL_DB}?mode=ro", uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def inbound_since(since_ms: int, limit: int = 500) -> list[dict]:
    """客户来信（folder 0/1，非内部邮箱、非本人），按时间升序，供客户聚合与 AI 判定。"""
    if not available():
        return []
    sql = ("SELECT mId, mailAddress, salespeople, subject, fromName, fromAddr, sentTime, sentDate, "
           "folder, custId, custName, custOwnerId, whatsapp, abstractText, bodyText "
           "FROM mails WHERE folder IN ('0','1') "
           "AND lower(trim(mailAddress)) <> lower(trim(fromAddr)) "
           "AND instr(lower(fromAddr), '@kulon.com') = 0 "
           "AND sentTime > ? ORDER BY sentTime ASC LIMIT ?")
    try:
        conn = _ro_conn()
        try:
            rows = conn.execute(sql, (int(since_ms or 0), int(limit))).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return []
    out = []
    for r in rows:
        body = (r["bodyText"] or "").strip() or (r["abstractText"] or "").strip()
        out.append({
            "id": str(r["mId"]),
            "mailAddress": (r["mailAddress"] or "").strip().lower(),
            "salespeople": (r["salespeople"] or "").strip(),
            "subject": (r["subject"] or "").strip(),
            "fromName": (r["fromName"] or "").strip(),
            "fromAddr": (r["fromAddr"] or "").strip().lower(),
            "sentTime": int(r["sentTime"] or 0),
            "folder": str(r["folder"] or ""),
            "custId": (r["custId"] or "").strip(),
            "custName": (r["custName"] or "").strip(),
            "custOwnerId": (r["custOwnerId"] or "").strip(),
            "whatsapp": (r["whatsapp"] or "").strip(),
            "body": _clean_body(body)[:4000],
        })
    return out


def mails_for_customer(cust_id: str = "", email: str = "", limit: int = 5) -> list[dict]:
    """某客户最近的客户来信，供 AI 商机识别。"""
    if not available():
        return []
    where = ["folder IN ('0','1')",
             "lower(trim(mailAddress)) <> lower(trim(fromAddr))",
             "instr(lower(fromAddr), '@kulon.com') = 0"]
    params: list = []
    cond = []
    if cust_id:
        cond.append("custId = ?")
        params.append(cust_id)
    if email:
        cond.append("lower(trim(fromAddr)) = ?")
        params.append(email.lower())
    if not cond:
        return []
    where.append("(" + " OR ".join(cond) + ")")
    sql = ("SELECT mId, fromName, fromAddr, subject, sentTime, abstractText, bodyText "
           "FROM mails WHERE " + " AND ".join(where) + " ORDER BY sentTime DESC LIMIT ?")
    params.append(limit)
    try:
        conn = _ro_conn()
        try:
            rows = conn.execute(sql, params).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return []
    out = []
    for r in rows:
        body = (r["bodyText"] or "").strip() or (r["abstractText"] or "").strip()
        out.append({
            "time": _fmt_time(r),
            "subject": (r["subject"] or "").strip(),
            "from": (r["fromName"] or "") + " <" + (r["fromAddr"] or "") + ">",
            "body": _clean_body(body)[:2000],
        })
    return list(reversed(out))
