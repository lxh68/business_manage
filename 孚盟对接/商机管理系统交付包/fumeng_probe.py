#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
孚盟邮 (fumamx.com) 接口探针 —— 看清任意接口返回了哪些字段

用法
----
1. 浏览器 F12 -> Network -> 选中目标请求
2. 右键 -> Copy -> **Copy as cURL (bash)**
3. 粘贴到项目目录的 curl.txt
4. 运行:  python fumeng_probe.py curl.txt

可选参数
--------
  --param mId=921231914   覆盖 URL 里的某个 query 参数(可写多次)
  --raw                   额外把完整 JSON 打到屏幕
  --save-dir out          原始响应保存目录

依赖
----
  pip install requests brotli
"""

import argparse
import json
import re
import shlex
import sys
from datetime import datetime
from pathlib import Path

try:
    import requests
except ImportError:
    sys.exit("缺少依赖，请先执行: pip install requests brotli")

# Windows 控制台默认 gbk，中文/特殊字符容易炸，这里强制 utf-8
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# --------------------------------------------------------------------------
# 1. 解析 Copy as cURL (bash) 文本
# --------------------------------------------------------------------------
FLAG_WITH_ARG = {
    "-H", "--header",
    "-X", "--request",
    "-b", "--cookie",
    "-d", "--data", "--data-raw", "--data-binary", "--data-urlencode",
    "-A", "--user-agent",
    "-e", "--referer",
    "--url",
}
FLAG_NO_ARG = {
    "--compressed", "-s", "--silent", "-S", "--show-error",
    "-k", "--insecure", "-L", "--location", "-i", "--include",
    "-g", "--globoff", "--http1.1", "--http2",
}


# HTTP/2 伪头，DevTools 面板里会显示，但绝不能当普通请求头发出去
PSEUDO_HEADERS = {
    "authority", "method", "path", "scheme", "priority",
    ":authority", ":method", ":path", ":scheme",
    "content-length",  # 改了参数后长度就不对了，交给 requests 自己算
}
# 统一大小写，避免 accept / Accept 两个同名头同时发出
CANON = {
    "accept": "Accept",
    "accept-encoding": "Accept-Encoding",
    "accept-language": "Accept-Language",
    "content-type": "Content-Type",
    "cookie": "Cookie",
    "origin": "Origin",
    "referer": "Referer",
    "user-agent": "User-Agent",
    "x-requested-with": "X-Requested-With",
    "x-trace-id": "X-Trace-Id",
    "x-request-id": "X-Request-Id",
    "authorization": "Authorization",
}


def canonical(h: dict) -> dict:
    out = {}
    for k, v in h.items():
        lk = k.strip().lower().lstrip(":")
        if lk in PSEUDO_HEADERS:
            continue
        out[CANON.get(lk, k.strip())] = v
    return out


def parse_curl(text: str) -> dict:
    """把 curl 命令拆成 url / method / headers / cookie / data"""
    text = text.strip()
    # cmd.exe 的续行符 ^  与 bash 的反斜杠续行
    text = text.replace("\\\r\n", " ").replace("\\\n", " ")
    text = text.replace("^\r\n", " ").replace("^\n", " ")
    text = re.sub(r"\s+", " ", text)

    m = re.search(r"\bcurl\b(.*)", text, re.S | re.I)
    if not m:
        raise SystemExit("没找到 curl 命令，请确认复制的是 'Copy as cURL (bash)'")

    body = m.group(1)
    # Windows 下若被包成 curl.exe / 单引号形式，统一处理
    try:
        tokens = shlex.split(body, posix=True)
    except ValueError:
        tokens = body.replace("'", "").split()

    url, method, data = None, None, None
    headers, cookie_str = {}, None

    i = 0
    while i < len(tokens):
        tok = tokens[i]
        low = tok.lower()

        if low in ("-h", "--header"):
            i += 1
            if i < len(tokens):
                k, _, v = tokens[i].partition(":")
                if k:
                    headers[k.strip()] = v.strip()
        elif low in ("-x", "--request"):
            i += 1
            if i < len(tokens):
                method = tokens[i].upper()
        elif low in ("-b", "--cookie"):
            i += 1
            if i < len(tokens):
                cookie_str = tokens[i]
        elif low in ("-d", "--data", "--data-raw", "--data-binary", "--data-urlencode"):
            i += 1
            if i < len(tokens):
                data = tokens[i]
        elif low in ("-a", "--user-agent"):
            i += 1
            if i < len(tokens):
                headers["User-Agent"] = tokens[i]
        elif low in ("-e", "--referer"):
            i += 1
            if i < len(tokens):
                headers["Referer"] = tokens[i]
        elif low == "--url":
            i += 1
            if i < len(tokens):
                url = tokens[i]
        elif low.startswith("http://") or low.startswith("https://"):
            url = tok
        elif tok.startswith("-"):
            pass  # 忽略其余开关
        i += 1

    if not url:
        raise SystemExit("解析失败：没取到 URL")

    if cookie_str:
        headers["Cookie"] = cookie_str

    method = method or ("POST" if data else "GET")
    return {"url": url, "method": method, "headers": canonical(headers), "data": data}


# --------------------------------------------------------------------------
# 2. 结构树输出
# --------------------------------------------------------------------------
MAX_STR = 100
MAX_ITEMS = 3
MAX_DEPTH = 6


def _short(s: str) -> str:
    s = s.replace("\n", "\\n").replace("\r", "")
    if len(s) > MAX_STR:
        return f"{s[:MAX_STR]}... (len={len(s)})"
    return s


def describe(obj, name: str, depth: int = 0, lines: list = None) -> list:
    lines = [] if lines is None else lines
    pad = "    " * depth

    if isinstance(obj, dict):
        lines.append(f"{pad}{name} {{dict, {len(obj)}}}")
        for k, v in obj.items():
            describe(v, str(k), depth + 1, lines)
        lines.append(f"{pad}}}")
    elif isinstance(obj, list):
        lines.append(f"{pad}{name} [list, {len(obj)}]")
        for idx, v in enumerate(obj[:MAX_ITEMS]):
            describe(v, f"[{idx}]", depth + 1, lines)
        if len(obj) > MAX_ITEMS:
            lines.append(f"{pad}    ... 其余 {len(obj) - MAX_ITEMS} 项省略")
        lines.append(f"{pad}]")
    elif isinstance(obj, str):
        lines.append(f"{pad}{name} : str = {_short(obj)!r}")
    elif isinstance(obj, bool):
        lines.append(f"{pad}{name} : bool = {obj}")
    elif obj is None:
        lines.append(f"{pad}{name} : null")
    else:
        lines.append(f"{pad}{name} : {type(obj).__name__} = {obj}")

    if depth == 0:
        return lines
    return lines


def iter_leaves(obj, path=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from iter_leaves(v, f"{path}.{k}" if path else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:MAX_ITEMS]):
            yield from iter_leaves(v, f"{path}[{i}]")
    else:
        yield path, obj


KEY_HINTS = {
    "主题": ("subject", "title", "mailname", "mailsubject", "mailtitle"),
    "发件人": ("from", "sender", "senduser", "sendname", "fromaddr", "frommail", "fromname"),
    "收件人": ("to", "touser", "receiver", "toaddr", "tomail", "toname"),
    "抄送": ("cc", "ccuser", "ccaddr"),
    "时间": ("date", "sendtime", "createtime", "mailtime", "receivedtime", "updatetime"),
    "正文": ("content", "body", "html", "mailcontent", "mailbody", "text"),
    "附件": ("attach", "attachment", "files", "filelist", "annex"),
}


def guess_fields(data) -> None:
    leaves = list(iter_leaves(data))
    print("\n" + "=" * 66)
    print("可能的关键字段（按关键字猜测，供建表参考）")
    print("=" * 66)
    hit_any = False
    for label, keys in KEY_HINTS.items():
        hits = []
        for path, val in leaves:
            tail = path.split(".")[-1].split("[")[0].lower()
            if any(tail == k or tail.endswith(k) for k in keys):
                v = val if not isinstance(val, str) else _short(val)
                hits.append((path, v))
        if hits:
            hit_any = True
            print(f"\n[{label}]")
            for path, val in hits[:12]:
                print(f"  {path} = {val!r}")
    if not hit_any:
        print("  未匹配到常见命名，请直接看上面的结构树。")


# --------------------------------------------------------------------------
# 3. 主流程
# --------------------------------------------------------------------------
def apply_params(url: str, pairs) -> str:
    from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
    if not pairs:
        return url
    sp = urlsplit(url)
    q = dict(parse_qsl(sp.query, keep_blank_values=True))
    for p in pairs:
        k, _, v = p.partition("=")
        q[k] = v
    return urlunsplit((sp.scheme, sp.netloc, sp.path, urlencode(q), sp.fragment))


def main():
    ap = argparse.ArgumentParser(description="孚盟邮接口探针")
    ap.add_argument("curl_file", nargs="?", default="curl.txt", help="curl 文本文件，默认 curl.txt")
    ap.add_argument("--param", action="append", default=[], help="覆盖 query 参数，如 --param mId=123")
    ap.add_argument("--raw", action="store_true", help="打印完整 JSON")
    ap.add_argument("--save-dir", default="out", help="原始响应保存目录")
    ap.add_argument("--timeout", type=int, default=30)
    args = ap.parse_args()

    path = Path(args.curl_file)
    if not path.exists():
        raise SystemExit(f"找不到 {path.resolve()}\n请把 Copy as cURL (bash) 的内容粘贴保存到该文件。")
    req = parse_curl(path.read_text(encoding="utf-8", errors="replace"))

    url = apply_params(req["url"], args.param)
    headers = dict(req["headers"])

    # br 解压需要 brotli；zstd 一律去掉，urllib3 默认解不了，会拿到乱码
    try:
        import brotli  # noqa: F401
        headers["Accept-Encoding"] = "gzip, deflate, br"
    except ImportError:
        headers["Accept-Encoding"] = "gzip, deflate"
        print("[提示] 未安装 brotli，已降级为 gzip/deflate。如需支持 br: pip install brotli\n")

    headers.setdefault("Accept", "application/json, text/plain, */*")

    print("=" * 66)
    print(f"请求  {req['method']}  {url[:120]}{'...' if len(url) > 120 else ''}")
    print("=" * 66)

    t0 = datetime.now()
    try:
        resp = requests.request(
            req["method"], url,
            headers=headers,
            data=req["data"],
            timeout=args.timeout,
        )
    except requests.RequestException as exc:
        raise SystemExit(f"请求失败: {exc}")

    cost = (datetime.now() - t0).total_seconds() * 1000
    print(f"状态: {resp.status_code} {resp.reason}   耗时 {cost:.0f}ms   "
          f"字节 {len(resp.content)}")
    print(f"类型: {resp.headers.get('Content-Type')}")

    for h in ("X-Request-Id", "X-Trace-Id", "X-Powered-By"):
        if resp.headers.get(h):
            print(f"{h}: {resp.headers[h]}")

    if resp.status_code != 200:
        print("\n----- 响应片段 -----")
        print(resp.text[:800])
        print("\n[排查] 401/403 多为 token 过期或 cookie 失效，"
              "重新在浏览器里打开一封邮件，再 Copy as cURL 一次。")

    # 保存原始响应
    save_dir = Path(args.save_dir)
    save_dir.mkdir(parents=True, exist_ok=True)
    ep = re.sub(r"[^a-zA-Z0-9]+", "_", url.split("?")[0].rstrip("/").split("/")[-1]) or "resp"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    raw_path = save_dir / f"{stamp}_{ep}.json"

    text = resp.text
    try:
        data = resp.json()
    except ValueError:
        raw_path = raw_path.with_suffix(".txt")
        raw_path.write_text(text, encoding="utf-8")
        print(f"\n[非 JSON 响应] 已保存: {raw_path.resolve()}")
        print(text[:1200])
        return

    raw_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n" + "=" * 66)
    print("返回结构")
    print("=" * 66)
    if args.raw:
        print(json.dumps(data, ensure_ascii=False, indent=2)[:8000])
    else:
        print("\n".join(describe(data, "root")))

    guess_fields(data)

    print("\n原始响应已保存: " + str(raw_path.resolve()))


if __name__ == "__main__":
    main()
