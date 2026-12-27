#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
孚盟邮 邮件采集器

三种用法
--------
1) 探路：先确认字段结构
   python fumeng_collect.py curl.txt --accounts          # 有哪些邮箱账号（业务员）
   python fumeng_collect.py curl.txt --list              # 列表接口返回什么字段
   python fumeng_collect.py curl.txt --detail 921231914  # 一封详情/正文结构

2) 抓一个业务员的全部邮件
   python fumeng_collect.py curl.txt --all --fold 930261

3) 只抓最新几封（做增量同步用）
   python fumeng_collect.py curl.txt --latest 5

依赖：pip install requests brotli
"""

import argparse
import csv
import html
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

import requests

from fumeng_probe import parse_curl          # 复用已验证过的 curl 解析

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# ---------------------------------------------------------------- 通用工具
def unwrap(obj, depth=0):
    """孚盟很多字段是"字符串化的 JSON"（如 customerList），这里递归解开"""
    if depth > 6:
        return obj
    if isinstance(obj, dict):
        return {k: unwrap(v, depth + 1) for k, v in obj.items()}
    if isinstance(obj, list):
        return [unwrap(v, depth + 1) for v in obj]
    if isinstance(obj, str):
        s = obj.strip()
        if len(s) > 1 and s[0] in "[{" and s[-1] in "]}":
            try:
                return unwrap(json.loads(s), depth + 1)
            except Exception:
                return obj
    return obj


def walk(obj, path=""):
    """遍历所有叶子，产出 (路径, 值)"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from walk(v, f"{path}.{k}" if path else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from walk(v, f"{path}[{i}]")
    else:
        yield path, obj


def walk_nodes(obj, path=""):
    """遍历所有节点（含数组/字典本身），找列表要用这个"""
    yield path, obj
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from walk_nodes(v, f"{path}.{k}" if path else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from walk_nodes(v, f"{path}[{i}]")


TAG_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.S | re.I)


def html_to_text(s: str) -> str:
    s = TAG_RE.sub(" ", s)
    s = re.sub(r"<br\s*/?>|</p>|</div>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t\u00a0]+", " ", s)
    return re.sub(r"\n{3,}", "\n\n", s).strip()


# ----------------------------------------------------- 从返回体里认字段
ID_KEYS = ("mId", "mailId", "mailid", "msgId", "id")

BODY_KEYS = (
    # htmlContent 是 2026-11-26 实测验证的正文字段（getMailCurrent type=details）
    "htmlContent", "htmlBody", "mailContent", "content", "body",
    "plainText", "textContent", "abstractText",   # abstractText 是摘要，权重最低
)


def find_mail_rows(data):
    """找出最像"邮件列表"的那个数组，返回 (rows, 路径)"""
    best, best_path, best_score = [], "", 0
    for path, val in walk_nodes(data):
        if not (isinstance(val, list) and val and isinstance(val[0], dict)):
            continue
        keys = {str(k).lower() for k in val[0].keys()}
        score = 0
        if keys & {"mid", "mailid", "msgid"}:
            score += 3
        if keys & {"subject", "title", "mailtitle"}:
            score += 2
        if keys & {"sendtime", "senddate", "receivetime"}:
            score += 2
        if score > best_score or (score == best_score and len(val) > len(best)):
            best, best_path, best_score = val, path, score
    return (best, best_path) if best_score >= 3 else ([], "")


def pick_id(row: dict):
    """从一行列表记录里取邮件/会话 ID"""
    low = {str(k).lower(): k for k in row}
    for want in ("mid", "mailid", "msgid"):
        if want in low:
            return row[low[want]]
    for k in row:
        if str(k).lower().endswith("id") and isinstance(row[k], (int, str)):
            return row[k]
    return None


def extract_body(detail):
    """从详情返回体里挑正文。返回 (最佳路径, 文本, 候选清单)"""
    cands = []
    for path, val in walk(detail):
        if not isinstance(val, str) or len(val) < 30:
            continue
        tail = path.rsplit(".", 1)[-1].split("[")[0]
        score = 0
        for i, k in enumerate(BODY_KEYS):
            if tail.lower() == k.lower():
                score = 100 - i * 6           # 名字越靠前分越高
                break
        if "<" in val and ">" in val:
            score += 3                        # 像 HTML
        cands.append({"score": score, "len": len(val), "path": path,
                      "raw": val, "text": html_to_text(val) if score > 0 else val[:200]})
    if not cands:
        return None, "", []
    cands.sort(key=lambda c: (-c["score"], -c["len"]))
    top = cands[0]
    return top["path"], top["raw"], cands[:8]


# ---------------------------------------------------------------- 客户端
class Fumeng:
    def __init__(self, curl_file, delay=1.0):
        req = parse_curl(Path(curl_file).read_text(encoding="utf-8", errors="replace"))
        sp = urlsplit(req["url"])
        self.origin = f"{sp.scheme}://{sp.netloc}"
        # /pcapi/ 之前的部分就是 API 根
        idx = sp.path.find("/pcapi/")
        self.api_root = sp.path[: idx + len("/pcapi")] if idx >= 0 else "/pcapi"
        self.base = dict(parse_qsl(sp.query, keep_blank_values=True))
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
        """path 形如 'Mails/home/getMaillist'"""
        gap = self.delay - (time.time() - self.last)
        if gap > 0:
            time.sleep(gap)
        q = dict(self.base)
        q.pop("mId", None)
        q.update({k: v for k, v in params.items() if v is not None})
        q["_@#time"] = str(int(time.time() * 1000))
        url = f"{self.origin}{self.api_root}/{path}?{urlencode(q)}"
        r = self.s.get(url, timeout=30)
        self.last = time.time()
        try:
            return unwrap(r.json()), r
        except ValueError:
            raise SystemExit(f"返回不是 JSON（{r.status_code}）:\n{r.text[:500]}")

    def list_page(self, page=1, page_size=50, fold=None, extra=None):
        p = {"page": page, "pageSize": page_size}
        if fold is not None:
            p["foldId"] = fold
        if extra:
            p.update(extra)
        return self.get("Mails/home/getMaillist", **p)

    def detail(self, mid):
        return self.get("Mails/home/getMailCurrent", mId=mid, type="details")


# ---------------------------------------------------------------- 各模式
def color(s):
    return s


def show_struct(data, title):
    print(f"\n=== {title} ===")
    print("顶层字段:", list(data.keys()) if isinstance(data, dict) else type(data).__name__)
    rows, path = find_mail_rows(data)
    if rows:
        print(f"列表位置: {path}   共 {len(rows)} 条")
        print(f"单条字段: {sorted(rows[0].keys())}")
        print(f"首条预览: {json.dumps(rows[0], ensure_ascii=False)[:400]}")
    else:
        print("没找到明显的邮件数组，前 1200 字符：")
        print(json.dumps(data, ensure_ascii=False)[:1200])


def mode_accounts(fm):
    """邮箱账号列表（= 业务员账号）。oneToOne/accounts 已实测验证"""
    for path in ("mailServer/mail-server/mails/oneToOne/accounts",
                 "Mails/home/mailsMailboxesGet",
                 "Mails/home/GetNumberAccounts"):
        try:
            data, r = fm.get(path)
        except SystemExit as e:
            print(f"[跳过] {path}: {e}")
            continue
        if r.status_code != 200 or data.get("code") not in (0, "0", None):
            print(f"[跳过] {path}: code={data.get('code')} msg={data.get('msg')}")
            continue
        print(f"\n=== {path} 命中 ===")
        print(json.dumps(data, ensure_ascii=False)[:1500])
        return
    print("候选接口都没通。请在孚盟界面点左上角邮箱下拉框切换账号，"
          "同时用 fumeng_capture.py 录制，看切换时多出哪个请求。")


def mode_list(fm, pages, fold):
    for page in range(1, pages + 1):
        data, r = fm.list_page(page, 50, fold)
        print(f"\n----- page={page}  HTTP {r.status_code} -----")
        show_struct(data, f"getMaillist page={page}")
        rows, _ = find_mail_rows(data)
        if not rows:
            break


def mode_folds(fm):
    """列出所有邮件文件夹的真实 id（getMaillist/search 需要的就是它）"""
    data, r = fm.get("Mails/home/mailsMailboxesGet")
    boxes = data.get("data") if isinstance(data, dict) else None
    if not isinstance(boxes, list) or not boxes:
        print("未取到文件夹，原始返回：")
        print(json.dumps(data, ensure_ascii=False)[:1200])
        return
    print(f"{'id':<12} {'boxId':<6} 名称")
    for b in boxes:
        print(f"{b.get('id'):<12} {b.get('boxId'):<6} {b.get('boxName')}")
        for c in b.get("child") or []:
            print(f"{c.get('id'):<12} {c.get('boxId'):<6}   └ {c.get('boxName')}")
    print("\n用法：python fumeng_collect.py curl.txt --all --fold <上面的id>")


def mode_detail(fm, mid):
    data, r = fm.detail(mid)
    print(f"HTTP {r.status_code}")
    print("\n=== 全部字段 ===")
    for p, v in walk(data):
        if isinstance(v, str) and len(v) > 60:
            print(f"  {p} : str(len={len(v)})")
        else:
            print(f"  {p} : {v!r}"[:160])
    path, raw, cands = extract_body(data)
    print("\n=== 正文候选 ===")
    for c in cands:
        print(f"  分{c['score']:>3} 长{c['len']:>6}  {c['path']}")
    if raw:
        print(f"\n=== 采用 {path} 的纯文本预览（前 800 字）===")
        print(html_to_text(raw)[:800])


def collect(fm, fold, max_pages, limit, out_dir, only_latest=False):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    all_rows, seen = [], set()

    for page in range(1, max_pages + 1):
        data, r = fm.list_page(page, 50, fold)
        if r.status_code != 200:
            print(f"page={page} 失败 HTTP {r.status_code}")
            break
        rows, path = find_mail_rows(data)
        if not rows:
            print(f"page={page} 没解析出邮件数组，结构如下：")
            show_struct(data, "getMaillist")
            break
        new = 0
        for row in rows:
            mid = pick_id(row)
            if mid is None or mid in seen:
                continue
            seen.add(mid)
            all_rows.append(row)
            new += 1
        print(f"page={page} 拿到 {len(rows)} 条，新增 {new} 条，累计 {len(all_rows)}")
        if only_latest or new == 0 or len(rows) < 50:
            break
        if limit and len(all_rows) >= limit:
            all_rows = all_rows[:limit]
            break

    if limit:
        all_rows = all_rows[:limit]
    print(f"\n共 {len(all_rows)} 封，开始取正文 ...")

    records = []
    for i, row in enumerate(all_rows, 1):
        mid = pick_id(row)
        subj = row.get("subject") or row.get("title") or row.get("mailTitle") or ""
        try:
            det, _ = fm.detail(mid)
        except SystemExit as e:
            print(f"  [{i}/{len(all_rows)}] {mid} 失败: {e}")
            continue
        (out / f"{mid}.json").write_text(
            json.dumps(det, ensure_ascii=False, indent=2), encoding="utf-8")
        bpath, braw, _ = extract_body(det)
        records.append({
            "mId": mid,
            "subject": subj,
            "sendTime": row.get("sendTime") or row.get("sendDate") or "",
            "fromName": row.get("fromName") or row.get("senderName") or "",
            "fromMail": row.get("fromMail") or row.get("senderMail") or "",
            "bodyPath": bpath or "",
            "bodyText": html_to_text(braw) if braw else "",
        })
        print(f"  [{i}/{len(all_rows)}] {mid}  {str(subj)[:36]:<36} 正文{len(records[-1]['bodyText'])}字")

    if records:
        csv_path = out / f"mails_{datetime.now():%Y%m%d_%H%M}.csv"
        with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(records[0].keys()))
            w.writeheader()
            w.writerows(records)
        print(f"\n已导出 {len(records)} 封 -> {csv_path.resolve()}")
        print(f"原始 JSON -> {(out).resolve()}")


def main():
    ap = argparse.ArgumentParser(description="孚盟邮件采集器")
    ap.add_argument("curl_file", nargs="?", default="curl.txt")
    ap.add_argument("--accounts", action="store_true", help="邮箱账号列表（多业务员）")
    ap.add_argument("--folds", action="store_true", help="列出全部文件夹 id（配合 --fold 用）")
    ap.add_argument("--list", action="store_true", help="看列表接口结构")
    ap.add_argument("--detail", help="看某封邮件详情，传 mId")
    ap.add_argument("--all", action="store_true", help="抓全部邮件")
    ap.add_argument("--latest", type=int, default=0, help="只抓最新 N 封")
    ap.add_argument("--fold", type=int, default=None, help="文件夹 foldId")
    ap.add_argument("--max-pages", type=int, default=50)
    ap.add_argument("--act", default=None,
                    help="指定账号参数，如 --act 12345（切换业务员用）")
    ap.add_argument("--out", default="mails")
    ap.add_argument("--delay", type=float, default=1.0, help="每次请求间隔秒数，别设太小")
    args = ap.parse_args()

    if not Path(args.curl_file).exists():
        raise SystemExit(f"找不到 {args.curl_file}，先在里面放一份 Copy as cURL (bash) 的内容")

    fm = Fumeng(args.curl_file, args.delay)
    extra = {}
    if args.act:
        for k in ("accountId", "actId", "userId", "mailAccountId"):
            extra[k] = args.act
    if extra:
        fm.base.update(extra)
        print(f"[账号参数] {extra}")

    if args.accounts:
        mode_accounts(fm)
    elif args.folds:
        mode_folds(fm)
    elif args.list:
        mode_list(fm, 1, args.fold)
    elif args.detail:
        mode_detail(fm, args.detail)
    elif args.all or args.latest:
        collect(fm, args.fold, args.max_pages, args.latest, args.out,
                only_latest=bool(args.latest))
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
