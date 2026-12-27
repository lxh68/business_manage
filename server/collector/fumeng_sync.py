#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
孚盟邮 邮件同步器（正式版）
================================
把全公司业务员邮箱的邮件同步到本地 SQLite，供商机管理系统读取。

接口（均由 2026-11-26 录制确认）
  GET /pcapi/v2/mails/search?from=&size=&folder=   -> data.totalNum + data.list[]
  GET /pcapi/Mails/home/getMailCurrent?mId=&type=details -> data.htmlContent（完整正文）
  GET /pcapi/SystemSet/mail/accounts?type=all      -> 全部邮箱账号
  GET /pcapi/Mails/home/mailsMailboxesGet          -> 文件夹树

folder 取值 = boxId：0 待处理 / 1 收件箱 / 2 已发件箱 / 3 发件箱 / 6 草稿 / 4 回收站 / 5 垃圾邮件

用法
----
  1) 首次：确认能连通
     python fumeng_sync.py curl.txt --test

  2) 全量/增量同步（默认 待处理+收件箱+已发件箱）
     python fumeng_sync.py curl.txt --sync
     python fumeng_sync.py curl.txt --sync --folders 0,1,2 --days 30

  3) 只同步元数据、不取正文（速度快，用于验证）
     python fumeng_sync.py curl.txt --sync --no-body

  4) 导出给商机管理系统
     python fumeng_sync.py --export --out outbox/

  5) 查看账号与业务员映射
     python fumeng_sync.py curl.txt --accounts
     python fumeng_sync.py --people

依赖：pip install requests brotli
"""

import argparse
import json
import re
import sqlite3
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit, parse_qsl, urlencode

import requests

from fumeng_probe import parse_curl
from fumeng_collect import unwrap, html_to_text

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

DB_PATH = str((Path(__file__).resolve().parent.parent / "data" / "fumeng_mail.db"))
PEOPLE_PATH = str(Path(__file__).resolve().parent / "salespeople.json")

# ---------------------------------------------------------------- 业务员映射
DEFAULT_PEOPLE = [
    ("张尹伊", "amanda@kulon.com"),
    ("杨亮", "brown@kulon.com"),
    ("余洁", "carla@kulon.com"),
    ("罗祖荣", "chloe@kulon.com"),
    ("周正", "eric@kulon.com"),
    ("沙鑫", "monica@kulon.com"),
    ("夏祥和", "rick@kulon.com"),
    ("胡毅", "charles@kulon.com"),
    ("何萱", "alice@kulon.com"),
    ("秦骏茹", "helen@kulon.com"),
    ("杨辰颢", "andrew@kulon.com"),
    ("范智豪", "alen.k@kulon.com"),   # 孚盟实际账号为 allen.k@kulon.com，见下方别名
    ("亚洲D0", "brown@kulon.com"),
]


def load_people():
    """读取/生成 姓名-邮箱 映射。同一邮箱可对应多人（如 brown 由两人共用）"""
    p = Path(PEOPLE_PATH)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    data = [{"name": n, "mailAddress": m} for n, m in DEFAULT_PEOPLE]
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def people_index(people):
    """邮箱 -> 姓名列表（支持 aliases 别名，处理拼写差异）"""
    idx = {}
    for it in people:
        for addr in [it.get("mailAddress")] + list(it.get("aliases") or []):
            if addr:
                idx.setdefault(addr.lower(), []).append(it["name"])
    return idx


# ---------------------------------------------------------------- 数据库
SCHEMA = """
CREATE TABLE IF NOT EXISTS mails (
    mId           TEXT PRIMARY KEY,
    mailAddress   TEXT,            -- 归属业务员邮箱（孚盟返回的真实归属）
    salespeople   TEXT,            -- 姓名，多个用逗号分隔
    subject       TEXT,
    fromName      TEXT,
    fromAddr      TEXT,
    toAddr        TEXT,
    sentTime      INTEGER,         -- 毫秒时间戳，排序/增量用
    sentDate      TEXT,
    folder        TEXT,            -- 所在文件夹 boxId
    hasAttach     INTEGER DEFAULT 0,
    size          INTEGER,
    abstractText  TEXT,
    bodyHtml      TEXT,            -- 完整正文 HTML（getMailCurrent type=details）
    bodyText      TEXT,            -- 纯文本版
    custId        TEXT,
    custName      TEXT,
    custOwnerId   TEXT,
    whatsapp      TEXT,
    msgId         TEXT,
    rawList       TEXT,            -- 列表接口原始 JSON
    bodyFetchedAt INTEGER,
    fetchCtId     TEXT,            -- 抓到这封邮件时使用的归属人 ctId（取正文要用）
    createdAt     INTEGER
);
CREATE INDEX IF NOT EXISTS idx_mail_time  ON mails(sentTime DESC);
CREATE INDEX IF NOT EXISTS idx_mail_addr  ON mails(mailAddress);
CREATE INDEX IF NOT EXISTS idx_mail_body  ON mails(bodyFetchedAt);
CREATE TABLE IF NOT EXISTS sync_state (
    folder   TEXT PRIMARY KEY,
    lastRun  INTEGER,
    maxSent  INTEGER,
    total    INTEGER,
    lastFull INTEGER
);
CREATE TABLE IF NOT EXISTS mailboxes (
    accountId   TEXT PRIMARY KEY,
    mailAddress TEXT,
    updatedAt   INTEGER
);
"""


def db_open(path=None):
    conn = sqlite3.connect(path or DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(sync_state)").fetchall()}
    if "lastFull" not in cols:
        conn.execute("ALTER TABLE sync_state ADD COLUMN lastFull INTEGER")
        conn.commit()
    mcols = {r["name"] for r in conn.execute("PRAGMA table_info(mails)").fetchall()}
    if "fetchCtId" not in mcols:
        conn.execute("ALTER TABLE mails ADD COLUMN fetchCtId TEXT")
        conn.commit()
    return conn


# ---------------------------------------------------------------- 客户端
class Fumeng:
    def __init__(self, curl_file, delay=0.8):
        req = parse_curl(Path(curl_file).read_text(encoding="utf-8", errors="replace"))
        sp = urlsplit(req["url"])
        self.origin = f"{sp.scheme}://{sp.netloc}"
        idx = sp.path.find("/pcapi/")
        self.api_root = sp.path[: idx + len("/pcapi")] if idx >= 0 else "/pcapi"
        self.base = dict(parse_qsl(sp.query, keep_blank_values=True))
        for k in ("mId", "type", "from", "size", "folder", "page", "pageSize", "_@#time"):
            self.base.pop(k, None)
        self.delay = delay
        self.s = requests.Session()
        self.s.headers.update(req["headers"])
        self.s.headers["Accept"] = "application/json, text/plain, */*"
        try:
            import brotli  # noqa: F401
            self.s.headers["Accept-Encoding"] = "gzip, deflate, br"
        except ImportError:
            self.s.headers["Accept-Encoding"] = "gzip, deflate"
        self.last = 0.0

    def get(self, path, **params):
        gap = self.delay - (time.time() - self.last)
        if gap > 0:
            time.sleep(gap)
        q = dict(self.base)
        q.update({k: v for k, v in params.items() if v is not None})
        q["_@#time"] = str(int(time.time() * 1000))
        url = f"{self.origin}{self.api_root}/{path.lstrip('/')}?{urlencode(q)}"
        for attempt in range(3):
            r = self.s.get(url, timeout=30)
            self.last = time.time()
            try:
                d = unwrap(r.json())
            except ValueError:
                raise SystemExit(f"返回不是 JSON（HTTP {r.status_code}）:\n{r.text[:300]}")
            code = str(d.get("code"))
            if code in ("-2", "-1") and "令牌" in str(d.get("msg") or ""):
                raise SystemExit(
                    "\n[登录已过期] 孚盟返回：" + str(d.get("msg")) + "\n"
                    "解决：浏览器打开孚盟并登录 → F12 → Network → 任意 /pcapi/ 请求 →\n"
                    "      右键 Copy → Copy as cURL (bash) → 覆盖 curl.txt 后重新运行。\n")
            if code == "0":
                return d
            if attempt == 2:
                return d
            time.sleep(1.5)
        return d

    def search(self, folder, frm=0, size=200, mailAddress=None, ctid=None):
        d = self.get("v2/mails/search", **{"from": frm, "size": size, "folder": folder,
                                           "mailAddress": mailAddress, "ctid": ctid})
        data = d.get("data") or {}
        return (data.get("list") or [], int(data.get("totalNum") or 0))

    def detail(self, mid, ctid=None):
        return self.get("Mails/home/getMailCurrent", mId=mid, type="details", ctid=ctid)

    def folders(self):
        d = self.get("Mails/home/mailsMailboxesGet")
        return d.get("data") or []

    def accounts(self):
        d = self.get("SystemSet/mail/accounts", type="all", pageN=1, pageSize=100000000, keywords="")
        data = d.get("data") or {}
        return data.get("mailAccountsInfo") or []

    def personnels(self):
        """人员清单：realName/ctId/mailAddressList —— 业务员邮箱归属映射"""
        return self.get("Mails/home/GetPersonnels").get("data") or []

    def mailbox_map(self):
        """{邮箱小写: {mailAddress, owners:[{ctId,name}], firstCtId}}
        同一邮箱挂多个归属人时，不同 ctId 看到的邮件集合不同，必须逐个都查一遍再按 mId 合并去重。
        实测 andrew@kulon.com：西区VIP1(11546994) 查全 0，杨辰颢(7506458) 能查到 574 封。
        """
        out = {}
        for pe in self.personnels():
            for m in pe.get("mailAddressList") or []:
                ma = (m.get("mailAddress") or "").strip()
                if not ma:
                    continue
                e = out.setdefault(ma.lower(), {"mailAddress": ma, "owners": [], "firstCtId": None})
                if any(o.get("ctId") == pe.get("ctId") for o in e["owners"]):
                    continue
                e["owners"].append({"ctId": pe.get("ctId"), "name": pe.get("realName")})
                if e["firstCtId"] is None:
                    e["firstCtId"] = pe.get("ctId")
        return out




# ---------------------------------------------------------------- 浏览器模式
class FumengBrowser:
    """浏览器模式：复用已登录的 Chrome 配置，在页面内直接调接口（无需 curl.txt）。
    需先运行 fumeng_login.py 完成登录。"""

    def __init__(self, profile="fm_login_profile", headless=True, delay=0.8):
        from playwright.sync_api import sync_playwright
        self.delay = delay
        self.last = 0.0
        self._pw = sync_playwright().start()
        self._ctx = self._pw.chromium.launch_persistent_context(
            profile, channel="chrome", headless=headless,
            args=["--disable-blink-features=AutomationControlled"])
        self._page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        self._page.goto("https://www.fumamx.com/#/main/mail/home/index",
                        wait_until="domcontentloaded", timeout=60000)
        self._page.wait_for_timeout(6000)
        self._load_tokens()
        self._closed = False

    def _ls(self, key):
        raw = self._page.evaluate("localStorage.getItem(%s)" % json.dumps(key))
        if not raw:
            return {}
        try:
            return json.loads(raw.replace("'", '"'))
        except Exception:
            return {}

    def _load_tokens(self):
        comp, auth = self._ls("company"), self._ls("auth")
        def val(obj):
            if isinstance(obj, str):
                try:
                    obj = json.loads(obj.replace("'", '"'))
                except Exception:
                    obj = {}
            return (obj or {}).get("value") or ""
        A, I = val(comp.get("accessToken")), val(auth.get("accessToken"))
        cid = str(comp.get("cId") or "")
        if not A or not I:
            raise SystemExit("[未登录] 请先运行: python fumeng_login.py 完成登录后重试")
        self.base = {"accessToken": A, "individualAccessToken": I,
                     "_filterCompanyId": cid, "event_source": "MX",
                     "operating_terminal": "pc_网页端", "languageForMX5": "zh-cn",
                     "isV5": "true", "isV5AndNewMail": "false",
                     "isNewArchCompany": "true"}

    def get(self, path, **params):
        gap = self.delay - (time.time() - self.last)
        if gap > 0:
            time.sleep(gap)
        q = dict(self.base)
        q.update({k: v for k, v in params.items() if v is not None})
        q["_@#time"] = str(int(time.time() * 1000))
        url = "https://www.fumamx.com/pcapi/%s?%s" % (path.lstrip("/"), urlencode(q))
        raw = self._page.evaluate(
            'fetch("%s",{headers:{"x-requested-with":"XMLHttpRequest"}}).then(r=>r.text())' % url)
        self.last = time.time()
        try:
            d = unwrap(json.loads(raw))
        except Exception:
            raise SystemExit("返回不是 JSON: %s" % str(raw)[:200])
        code = str(d.get("code"))
        if code in ("-2", "-1") and "令牌" in str(d.get("msg") or ""):
            raise SystemExit("\n[登录已过期] 请运行: python fumeng_login.py 重新登录后重试\n")
        return d

    def search(self, folder, frm=0, size=200, mailAddress=None, ctid=None):
        d = self.get("v2/mails/search", **{"from": frm, "size": size, "folder": folder,
                                           "mailAddress": mailAddress, "ctid": ctid})
        data = d.get("data") or {}
        return (data.get("list") or [], int(data.get("totalNum") or 0))

    def detail(self, mid, ctid=None):
        return self.get("Mails/home/getMailCurrent", mId=mid, type="details", ctid=ctid)

    def folders(self):
        return self.get("Mails/home/mailsMailboxesGet").get("data") or []

    def accounts(self):
        d = self.get("SystemSet/mail/accounts", type="all", pageN=1,
                     pageSize=100000000, keywords="")
        return (d.get("data") or {}).get("mailAccountsInfo") or []

    def personnels(self):
        """人员清单：realName/ctId/mailAddressList —— 业务员邮箱归属映射"""
        return self.get("Mails/home/GetPersonnels").get("data") or []

    def mailbox_map(self):
        """{邮箱小写: {mailAddress, owners:[{ctId,name}], firstCtId}}
        同一邮箱挂多个归属人时，不同 ctId 看到的邮件集合不同，必须逐个都查一遍再按 mId 合并去重。
        实测 andrew@kulon.com：西区VIP1(11546994) 查全 0，杨辰颢(7506458) 能查到 574 封。
        """
        out = {}
        for pe in self.personnels():
            for m in pe.get("mailAddressList") or []:
                ma = (m.get("mailAddress") or "").strip()
                if not ma:
                    continue
                e = out.setdefault(ma.lower(), {"mailAddress": ma, "owners": [], "firstCtId": None})
                if any(o.get("ctId") == pe.get("ctId") for o in e["owners"]):
                    continue
                e["owners"].append({"ctId": pe.get("ctId"), "name": pe.get("realName")})
                if e["firstCtId"] is None:
                    e["firstCtId"] = pe.get("ctId")
        return out

    def close(self):
        if not self._closed:
            self._closed = True
            try:
                self._ctx.close()
                self._pw.stop()
            except Exception:
                pass


# ---------------------------------------------------------------- 解析
def first(d, *names, default=None):
    for n in names:
        if isinstance(d, dict) and d.get(n) not in (None, "", []):
            return d[n]
    return default


def addr_of(items):
    """[{address,personal}] -> 'personal <address>' 拼接"""
    out = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        a = it.get("address") or it.get("mailAddress")
        p = it.get("personal") or it.get("name")
        if a:
            out.append(f"{p} <{a}>" if p else a)
    return "; ".join(out)


def row_to_record(row, folder):
    """列表接口的一行 -> 入库字段"""
    fx = (row.get("fromEx") or [{}])[0] if isinstance(row.get("fromEx"), list) else {}
    rec = {
        "mId": str(first(row, "mId", "mailId", default="")),
        "mailAddress": first(row, "mailAddress", default=""),
        "subject": first(row, "subject", "mailTitle", default=""),
        "fromName": fx.get("personal") or fx.get("contName") or first(row, "fromName", default=""),
        "fromAddr": fx.get("address") or first(row, "from", "fromAddress", default=""),
        "toAddr": addr_of(row.get("recipients")),
        "sentTime": int(first(row, "longSentDate", "sentTime", "sentDate", default=0) or 0),
        "sentDate": first(row, "sentDate", default=""),
        "folder": str(folder),
        "hasAttach": 1 if row.get("containAttachment") else 0,
        "size": int(first(row, "size", default=0) or 0),
        "abstractText": first(row, "abstractText", default=""),
        "msgId": first(row, "messageId", default=""),
        "custId": str(fx.get("custId") or ""),
        "custName": fx.get("custName") or fx.get("custShortName") or "",
        "custOwnerId": str(fx.get("custOwnerId") or ""),
        "whatsapp": fx.get("realwhatsapp") or "",
    }
    return rec


def detail_to_body(detail):
    """从详情返回体取正文（实测字段：data.htmlContent）"""
    data = detail.get("data")
    if isinstance(data, list) and data:
        data = data[0]
    if not isinstance(data, dict):
        return "", "", {}
    html = first(data, "htmlContent", "htmlBody", "content", "mailContent", default="")
    if not isinstance(html, str):
        html = ""
    text = html_to_text(html) if html else (first(data, "abstractText", default="") or "")
    extra = {
        "sentDate": first(data, "sentDate", default=""),
        "subject": first(data, "subject", default=""),
        "fromAddr": first(data, "from", "fromAddress", default=""),
        "fromName": first(data, "fromName", default=""),
    }
    return html, text, extra


# ---------------------------------------------------------------- 命令
def upsert_rows(conn, rows, folder, pidx, fetch_ctid=None):
    now = int(time.time() * 1000)
    new = 0
    for row in rows:
        rec = row_to_record(row, folder)
        if not rec["mId"]:
            continue
        names = pidx.get((rec["mailAddress"] or "").lower(), [])
        rec["salespeople"] = ",".join(names)
        cur = conn.execute("SELECT mId FROM mails WHERE mId=?", (rec["mId"],))
        if cur.fetchone():
            conn.execute(
                """UPDATE mails SET mailAddress=?, salespeople=?, subject=?, fromName=?, fromAddr=?,
                   toAddr=?, sentTime=?, sentDate=?, folder=?, hasAttach=?, size=?, abstractText=?,
                   msgId=?, custId=?, custName=?, custOwnerId=?, whatsapp=?, rawList=?,
                   fetchCtId=COALESCE(?, fetchCtId)
                   WHERE mId=?""",
                (rec["mailAddress"], rec["salespeople"], rec["subject"], rec["fromName"],
                 rec["fromAddr"], rec["toAddr"], rec["sentTime"], rec["sentDate"], rec["folder"],
                 rec["hasAttach"], rec["size"], rec["abstractText"], rec["msgId"], rec["custId"],
                 rec["custName"], rec["custOwnerId"], rec["whatsapp"],
                 json.dumps(row, ensure_ascii=False), fetch_ctid, rec["mId"]))
        else:
            new += 1
            conn.execute(
                """INSERT INTO mails (mId, mailAddress, salespeople, subject, fromName, fromAddr,
                   toAddr, sentTime, sentDate, folder, hasAttach, size, abstractText, msgId,
                   custId, custName, custOwnerId, whatsapp, rawList, fetchCtId, createdAt)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (rec["mId"], rec["mailAddress"], rec["salespeople"], rec["subject"], rec["fromName"],
                 rec["fromAddr"], rec["toAddr"], rec["sentTime"], rec["sentDate"], rec["folder"],
                 rec["hasAttach"], rec["size"], rec["abstractText"], rec["msgId"], rec["custId"],
                 rec["custName"], rec["custOwnerId"], rec["whatsapp"],
                 json.dumps(row, ensure_ascii=False), fetch_ctid, now))
    conn.commit()
    return new


def cmd_test(fm, args):
    rows, total = fm.search(args.folders[0], 0, 5)
    print(f"连通正常 | folder={args.folders[0]} totalNum={total} 本次返回 {len(rows)} 条\n")
    for r in rows:
        print(f"  [{r.get('sentDate')}] {r.get('mailAddress'):<22} {str(r.get('subject'))[:44]}")
    if rows:
        mid = rows[0].get("mId")
        d = fm.detail(mid)
        html, text, extra = detail_to_body(d)
        print(f"\n详情测试 mId={mid} | 正文 HTML {len(html)} 字符 | 纯文本 {len(text)} 字符")
        print("正文预览：", text[:160].replace("\n", " "))


def cmd_accounts(fm, args):
    accs = fm.accounts()
    print(f"邮箱账号 {len(accs)} 个：")
    pidx = people_index(load_people())
    for a in accs:
        addr = a.get("mailAddress") or ""
        names = ",".join(pidx.get(addr.lower(), [])) or "-"
        print(f"  {a.get('accountId'):<10} {addr:<26} {names}")
    conn = db_open(DB_PATH)
    now = int(time.time() * 1000)
    for a in accs:
        conn.execute("INSERT OR REPLACE INTO mailboxes(accountId,mailAddress,updatedAt) VALUES(?,?,?)",
                     (str(a.get("accountId")), a.get("mailAddress"), now))
    conn.commit()
    print(f"\n已写入 {DB_PATH} 的 mailboxes 表")


def cmd_sync(fm, args):
    conn = db_open(DB_PATH)
    pidx = people_index(load_people())
    cutoff = int((time.time() - args.days * 86400) * 1000) if args.days else 0
    grand_new = grand_body = 0

    # 目标列表：默认=[登录人邮箱]；--mailboxes=全部业务员邮箱 × 全部归属人 ctId
    targets = [(None, None)]
    mbmap = {}
    if getattr(args, "mailboxes", False) and hasattr(fm, "mailbox_map"):
        mbmap = fm.mailbox_map()
        # ★ 同一邮箱挂多个归属人时，不同 ctId 看到的邮件不同，必须逐个都查，按 mId 合并去重
        targets = [(v["mailAddress"], o.get("ctId"))
                   for v in mbmap.values() for o in (v.get("owners") or [{"ctId": None}])]
        owners_n = sum(len((v.get("owners") or [])) for v in mbmap.values())
        print(f"按邮箱同步：{len(mbmap)} 个邮箱 × {owners_n} 个归属人 = {len(targets)} 个查询目标")

    for mailAddress, mb_ctid in targets:
        if mailAddress:
            print(f"\n=== {mailAddress} (ctId={mb_ctid}) " + "=" * 30)
        for folder in args.folders:
            # 每个归属人 ctId 独立水位，否则别人先跑完会把水位抬高导致漏抓
            state_key = f"{mailAddress or ''}#c{mb_ctid or ''}#f{folder}"
            prev = conn.execute(
                "SELECT maxSent, lastFull FROM sync_state WHERE folder=?", (state_key,)).fetchone()
            prev_max = int(prev["maxSent"] or 0) if prev else 0
            last_full = int(prev["lastFull"] or 0) if prev else 0
            now_ms = int(time.time() * 1000)
            full = bool(getattr(args, "full", False)) or not prev_max or \
                (now_ms - last_full) > int(args.full_reconcile_hours) * 3600 * 1000
            print(f"\n=== folder={folder}  模式={'全量对账' if full else '增量(水位 %s)' % prev_max} ===")
            frm, size, total, got, new, batch_max = 0, args.size, 0, 0, 0, 0
            while True:
                rows, total = fm.search(folder, frm, size, mailAddress=mailAddress, ctid=mb_ctid)
                if not rows:
                    break
                if mailAddress:
                    expected = mailAddress.strip().lower()
                    matched = [r for r in rows
                               if str(r.get("mailAddress") or "").strip().lower() == expected]
                    if len(matched) != len(rows):
                        print(f"  ⚠ 归属校验：跳过 {len(rows) - len(matched)} 条非 {mailAddress} 的邮件")
                    rows = matched
                    if not rows:
                        break
                new += upsert_rows(conn, rows, folder, pidx, fetch_ctid=mb_ctid)
                got += len(rows)
                oldest = min((int(r.get("longSentDate") or 0) for r in rows), default=0)
                batch_max = max(batch_max, max((int(r.get("longSentDate") or 0) for r in rows), default=0))
                print(f"  from={frm:<5} 收 {len(rows):<4} 累计 {got}/{total}  新增 {new}  最早 {oldest}")
                if got >= total or len(rows) < size:
                    break
                if cutoff and oldest and oldest < cutoff:
                    print(f"  已超出 {args.days} 天窗口，停止翻页")
                    break
                if not full and prev_max and oldest and oldest <= prev_max:
                    print(f"  已到达增量水位 {prev_max}，停止翻页")
                    break
                frm += size
            grand_new += new
            max_sent = max(prev_max, batch_max)
            new_last_full = now_ms if full else (last_full or now_ms)
            conn.execute(
                "INSERT OR REPLACE INTO sync_state(folder,lastRun,maxSent,total,lastFull) "
                "VALUES(?,?,?,?,?)",
                (state_key, now_ms, max_sent, total, new_last_full))
            conn.commit()

    if not args.no_body:
        where = ["bodyFetchedAt IS NULL"]
        params = []
        if args.folders:
            where.append("folder IN (%s)" % ",".join("?" * len(args.folders)))
            params += [str(f) for f in args.folders]
        if cutoff:
            where.append("sentTime >= ?")
            params.append(cutoff)
        sql = (f"SELECT mId, mailAddress, fetchCtId FROM mails WHERE {' AND '.join(where)} "
               "ORDER BY sentTime DESC LIMIT ?")
        params.append(args.max_body)
        todo = [(r["mId"], r["mailAddress"], r["fetchCtId"]) for r in conn.execute(sql, params)]
        print(f"\n待取正文 {len(todo)} 封（上限 {args.max_body}）")

        def ctid_candidates(maddr, cached):
            """取正文可尝试的 ctId：优先入库时用的，其次该邮箱的全部归属人。"""
            out = []
            if cached:
                out.append(cached)
            for o in (mbmap.get((maddr or "").lower()) or {}).get("owners") or []:
                if o.get("ctId") and o["ctId"] not in out:
                    out.append(o["ctId"])
            if not out:
                out.append((mbmap.get((maddr or "").lower()) or {}).get("firstCtId"))
            return out

        for i, (mid, maddr, cached_ctid) in enumerate(todo, 1):
            last_err = None
            done = False
            for ctid in ctid_candidates(maddr, cached_ctid):
                try:
                    d = fm.detail(mid, ctid=ctid)
                    html, text, extra = detail_to_body(d)
                    if not html and not text and ctid is not None:
                        # ctId 不对时详情可能返回空，换下一个归属人再试
                        continue
                    conn.execute(
                        """UPDATE mails SET bodyHtml=?, bodyText=?, bodyFetchedAt=?,
                           sentDate=COALESCE(NULLIF(sentDate,''),?), subject=CASE WHEN subject='' THEN ? ELSE subject END
                           WHERE mId=?""",
                        (html, text, int(time.time() * 1000), extra.get("sentDate"),
                         extra.get("subject"), mid))
                    if i % 10 == 0 or i == len(todo):
                        conn.commit()
                        print(f"  正文 {i}/{len(todo)}  最近 {mid} {len(text)} 字符")
                    grand_body += 1
                    done = True
                    break
                except SystemExit:
                    conn.commit()
                    raise
                except Exception as e:  # noqa: BLE001
                    last_err = e
                    continue
            if not done:
                print(f"  ! {mid} 取正文失败: {type(last_err).__name__} {last_err}")
        conn.commit()

    print(f"\n完成：新增邮件 {grand_new} 封，取到正文 {grand_body} 封")
    print(f"数据库：{Path(DB_PATH).resolve()}")
    stat = conn.execute("SELECT mailAddress, COUNT(*) c, SUM(bodyFetchedAt IS NOT NULL) b "
                        "FROM mails GROUP BY mailAddress ORDER BY c DESC").fetchall()
    print("\n按业务员邮箱统计（总数 / 已有正文）：")
    for r in stat:
        names = ",".join(pidx.get((r["mailAddress"] or "").lower(), [])) or "-"
        print(f"  {r['mailAddress'] or '(空)':<26} {r['c']:>5} / {r['b'] or 0:<5}  {names}")
    conn.close()


def cmd_export(args):
    conn = db_open(DB_PATH)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    pidx = people_index(load_people())
    rows = conn.execute(
        """SELECT * FROM mails WHERE bodyFetchedAt IS NOT NULL
           ORDER BY mailAddress, sentTime DESC""").fetchall()
    buckets = {}
    for r in rows:
        buckets.setdefault(r["mailAddress"] or "unknown", []).append({
            "mId": r["mId"],
            "subject": r["subject"],
            "from": {"name": r["fromName"], "address": r["fromAddr"]},
            "to": r["toAddr"],
            "sentDate": r["sentDate"],
            "sentTime": r["sentTime"],
            "folder": r["folder"],
            "hasAttachment": bool(r["hasAttach"]),
            "customer": {"custId": r["custId"], "name": r["custName"],
                         "ownerId": r["custOwnerId"], "whatsapp": r["whatsapp"]},
            "salespeople": [x for x in (r["salespeople"] or "").split(",") if x],
            "bodyText": r["bodyText"],
            "bodyHtml": r["bodyHtml"],
        })
    index = []
    for addr, mails in buckets.items():
        safe = re.sub(r"[^a-zA-Z0-9_.@-]+", "_", addr)
        path = out / f"{safe}.json"
        payload = {"mailAddress": addr,
                   "salespeople": pidx.get(addr.lower(), []),
                   "count": len(mails), "mails": mails}
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        index.append({"mailAddress": addr, "salespeople": pidx.get(addr.lower(), []),
                      "count": len(mails), "file": path.name})
        print(f"  {addr:<26} {len(mails):>4} 封 -> {path.name}")
    (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n共 {len(rows)} 封，{len(buckets)} 个邮箱，已导出到 {out.resolve()}")
    conn.close()


def cmd_people(args):
    people = load_people()
    pidx = people_index(people)
    print(f"业务员映射（{PEOPLE_PATH}）：")
    for it in people:
        print(f"  {it['name']:<8} {it['mailAddress']}")
    dup = {k: v for k, v in pidx.items() if len(v) > 1}
    if dup:
        print("\n共用邮箱：")
        for k, v in dup.items():
            print(f"  {k} <- {'、'.join(v)}")


# ---------------------------------------------------------------- 入口
def parse_folders(s):
    return [int(x) for x in str(s).replace(" ", "").split(",") if x != ""]


def main():
    global DB_PATH
    ap = argparse.ArgumentParser(description="孚盟邮 邮件同步器")
    ap.add_argument("curl_file", nargs="?", default="curl.txt", help="F12 复制的 cURL 保存的文件")
    ap.add_argument("--test", action="store_true", help="只测连通性，打印 5 封")
    ap.add_argument("--accounts", action="store_true", help="列出全部邮箱账号")
    ap.add_argument("--sync", action="store_true", help="执行同步（列表 + 正文）")
    ap.add_argument("--mailboxes", action="store_true",
                    help="按全部业务员邮箱逐个同步（浏览器模式；mails/search 过滤邮箱必须带归属人 ctId）")
    ap.add_argument("--export", action="store_true", help="导出 JSON 给商机管理系统")
    ap.add_argument("--people", action="store_true", help="查看业务员映射")
    ap.add_argument("--folders", default="0,1,2", help="要同步的文件夹 boxId，默认 0,1,2")
    ap.add_argument("--size", type=int, default=200, help="每页条数")
    ap.add_argument("--days", type=int, default=0, help="只处理最近 N 天的邮件，0=不限")
    ap.add_argument("--full", action="store_true", help="强制全量对账（忽略增量水位）")
    ap.add_argument("--full-reconcile-hours", type=int, default=24,
                    help="超过 N 小时自动做一次全量对账，默认 24")
    ap.add_argument("--max-body", type=int, default=200, help="单轮最多取多少封正文")
    ap.add_argument("--no-body", action="store_true", help="只同步元数据，不取正文")
    ap.add_argument("--delay", type=float, default=0.8, help="请求间隔秒")
    ap.add_argument("--browser", action="store_true",
                    help="浏览器模式：复用已登录配置（先跑 fumeng_login.py）")
    ap.add_argument("--profile", default="fm_login_profile", help="浏览器配置目录")
    ap.add_argument("--headed", action="store_true", help="浏览器模式显示窗口（调试用）")
    ap.add_argument("--db", default=DB_PATH, help="SQLite 路径")
    ap.add_argument("--out", default="outbox", help="导出目录")
    ap.add_argument("--loop", type=int, default=0,
                    help="轮询模式：每 N 秒自动同步+导出一次，0=只跑一次")
    args = ap.parse_args()
    DB_PATH = args.db

    if args.people:
        cmd_people(args)
        return
    # --export 单独用时只导出；与 --sync 同用时在同步完成后自动导出
    if args.export and not args.sync:
        cmd_export(args)
        return

    if args.browser:
        fm = FumengBrowser(profile=args.profile, headless=not args.headed, delay=args.delay)
    else:
        fm = Fumeng(args.curl_file, delay=args.delay)
    if args.test:
        cmd_test(fm, args)
    elif args.accounts:
        cmd_accounts(fm, args)
    elif args.sync:
        args.folders = parse_folders(args.folders)
        if args.loop > 0:
            round_no = 0
            while True:
                round_no += 1
                print(f"\n{'='*56}\n第 {round_no} 轮  {time.strftime('%Y-%m-%d %H:%M:%S')}\n{'='*56}")
                try:
                    cmd_sync(fm, args)
                    cmd_export(args)
                except SystemExit as e:
                    print(e)
                    if args.browser:
                        # 浏览器模式的令牌与登录会话绑定；失效后继续空转会一直报错，
                        # 删除登录标记并退出，让后台状态显示「未登录」，等人工重新登录。
                        try:
                            Path("login_ok.json").unlink()
                        except OSError:
                            pass
                        print("[登录已过期] 已停止轮询，请重新登录孚盟后再启动采集。")
                        break
                    print(f"令牌失效，{args.loop} 秒后重试（请更新 curl.txt）")
                except Exception as e:
                    print(f"本轮异常：{type(e).__name__} {e}")
                print(f"\n等待 {args.loop} 秒进入下一轮 ...")
                time.sleep(args.loop)
        else:
            cmd_sync(fm, args)
            if args.export:
                cmd_export(args)
            if hasattr(fm, "close"):
                fm.close()
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
