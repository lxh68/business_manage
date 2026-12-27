"""孚盟开放平台客户端（订单 / 商品档案）

与 fumeng_sync.py（网页接口抓邮件）完全独立：
本文件走官方开放平台，用 AppId + AppSecret 换 accessToken，不依赖浏览器登录态。

接口来源：孚盟MX开发文档
  POST /auth-server/open/acquire_token           获取 accessToken
  POST /open-platform-server/pure/add_one        新增单据（销售订单 moduleCode=NewSC002）
  POST /open-platform-server/pure/get_detail_info 单据详情
  POST /open-platform-server/pure/get_page_list   单据列表（商品档案 moduleCode=NewPP001）
  POST /bill-server/pure/get_page_list            销售订单列表

用法：
  python fumeng_openapi.py --token                          # 验证凭据，打印令牌与过期时间
  python fumeng_openapi.py --products                      # 拉商品档案 -> products.json + products.db
  python fumeng_openapi.py --orders --limit 20             # 看最近 20 张订单（结构参考）
  python fumeng_openapi.py --order-detail <masterKeyId>    # 看一张订单的完整 JSON（含商品明细）
  python fumeng_openapi.py --add-order order.json --dry-run  # 校验请求体，不真正提交
  python fumeng_openapi.py --add-order order.json          # 真正下单
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path

import requests

BASE = "https://opengw.fumamx.com"

EP = {
    "token": "/auth-server/open/acquire_token",
    "add": "/open-platform-server/pure/add_one",
    "detail": "/open-platform-server/pure/get_detail_info",
    "list": "/open-platform-server/pure/get_page_list",
    "bill_list": "/bill-server/pure/get_page_list",
}

MODULE_PRODUCT = "NewPP001"   # 商品档案
MODULE_ORDER = "NewSC002"     # 销售订单

TOKEN_CACHE = Path("openapi_token.json")
CRED_FILE = Path("credentials.json")


# ------------------------------------------------------------------ 基础
def load_cred(path=CRED_FILE) -> tuple[str, str]:
    """从 credentials.json 读 appId/appSecret，兼容顶层或 openapi 子对象"""
    if not Path(path).exists():
        raise SystemExit(f"找不到 {path}，请先填写 appId / appSecret")
    cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    node = cfg.get("openapi") or cfg
    app_id = node.get("appId") or ""
    app_secret = node.get("appSecret") or ""
    if not app_id or not app_secret or app_secret.startswith("请"):
        raise SystemExit(
            "credentials.json 里的 openapi.appId / appSecret 未填写。\n"
            "appSecret 在孚盟 5.0 开放平台 → 应用详情 → 配置信息 里点眼睛查看。")
    return app_id, app_secret


def post(path: str, body: dict, token: str | None = None, timeout=30) -> dict:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["accessToken"] = token
    url = BASE + path
    r = requests.post(url, json=body, headers=headers, timeout=timeout)
    try:
        return r.json()
    except ValueError:
        return {"code": "-1", "msg": f"非 JSON 响应 HTTP {r.status_code}: {r.text[:200]}"}


class OpenApi:
    def __init__(self, app_id: str, app_secret: str, delay: float = 0.4):
        self.app_id, self.app_secret, self.delay = app_id, app_secret, delay
        self._token = ""
        self._expire = 0.0
        self._last = 0.0

    # ---------------- 令牌
    def token(self, force=False) -> str:
        if not force and self._token and time.time() < self._expire:
            return self._token
        # 磁盘缓存（跨进程复用，减少调用次数）
        if not force and TOKEN_CACHE.exists():
            try:
                c = json.loads(TOKEN_CACHE.read_text(encoding="utf-8"))
                if c.get("appId") == self.app_id and c.get("expire", 0) > time.time() + 60:
                    self._token, self._expire = c["accessToken"], c["expire"]
                    return self._token
            except Exception:
                pass
        d = post(EP["token"], {"appId": self.app_id, "appSecret": self.app_secret})
        if str(d.get("code")) != "0":
            raise SystemExit(f"获取令牌失败：{d.get('msg') or d}")
        data = d.get("data") or {}
        if isinstance(data, list):
            data = data[0] if data else {}
        tok = data.get("accessToken") or ""
        if not tok:
            raise SystemExit(f"返回里没有 accessToken：{json.dumps(d, ensure_ascii=False)[:300]}")
        exp = data.get("expireTime")
        # expireTime 可能是 'yyyy-MM-dd HH:mm:ss' 或毫秒时间戳
        expire_ts = 0.0
        if isinstance(exp, (int, float)):
            expire_ts = float(exp) / (1000 if exp > 1e11 else 1)
        elif isinstance(exp, str) and exp:
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
                try:
                    expire_ts = time.mktime(time.strptime(exp[:19], fmt))
                    break
                except ValueError:
                    continue
        self._token = tok
        self._expire = expire_ts or (time.time() + 3600)
        TOKEN_CACHE.write_text(json.dumps({
            "appId": self.app_id, "accessToken": tok,
            "expire": self._expire, "expireText": exp,
            "savedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        return tok

    # ---------------- 通用调用
    def call(self, key: str, body: dict) -> dict:
        gap = self.delay - (time.time() - self._last)
        if gap > 0:
            time.sleep(gap)
        d = post(EP[key], body, token=self.token())
        self._last = time.time()
        code = str(d.get("code"))
        if code == "-2" or "令牌" in str(d.get("msg") or ""):
            d = post(EP[key], body, token=self.token(force=True))
            self._last = time.time()
            code = str(d.get("code"))
        if code != "0":
            print(f"[接口返回异常] {key}: {d.get('msg')} | {json.dumps(d, ensure_ascii=False)[:300]}")
        return d

    # ---------------- 体检：令牌 + 两个模块的权限
    def check(self) -> dict:
        out = {"令牌": {
            "appId": self.app_id,
            "accessToken": self.token(force=True),
            "过期时间": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self._expire)),
        }}
        for name, code in (("商品档案", MODULE_PRODUCT), ("销售订单", MODULE_ORDER)):
            d = post(EP["list"], {"moduleCode": code,
                                  "page": {"from": 0, "size": 1},
                                  "withoutRight": True}, token=self.token())
            c = str(d.get("code"))
            if c == "0":
                out[name] = {"可用": True,
                             "样例条数": len(((d.get("data") or {}).get("rows") or []))}
            elif c == "1059":
                out[name] = {"可用": False, "code": c,
                             "原因": "开放平台未勾选该模块权限（SecurityAspect 拦截）"}
            elif c == "-1001":
                out[name] = {"可用": False, "code": c, "原因": "模块号不存在"}
            else:
                out[name] = {"可用": False, "code": c,
                             "原因": str(d.get("msg") or "")[:120]}
        return out

    # ---------------- 商品档案
    def products(self, page_size=200, max_pages=50) -> list[dict]:
        """分页拉全部商品档案。列表接口是 from/size 偏移式。"""
        out, frm, page = [], 0, 0
        while page < max_pages:
            d = self.call("list", {
                "moduleCode": MODULE_PRODUCT,
                "page": {"from": frm, "size": page_size},
                "withoutRight": True,
            })
            data = d.get("data") or {}
            rows = data.get("rows") or data.get("list") or []
            total = data.get("total") or data.get("totalNum") or 0
            out.extend(rows)
            page += 1
            frm += page_size
            if not rows or (total and len(out) >= int(total)):
                break
        return out

    def orders(self, limit=20, page_size=None) -> list[dict]:
        size = page_size or max(limit, 20)
        d = self.call("bill_list", {
            "moduleCode": MODULE_ORDER,
            "page": {"from": 0, "size": size},
            "withoutRight": True,
            "orderBy": {"desc": "desc", "realFieldName": "createDate"},
        })
        data = d.get("data") or {}
        rows = data.get("rows") or data.get("list") or []
        return rows[:limit]

    def order_detail(self, master_key_id=None, bill_code=None) -> dict:
        body = {}
        if master_key_id:
            body["masterKeyId"] = str(master_key_id)
        elif bill_code:
            body["billCode"] = bill_code
        else:
            raise SystemExit("需要 masterKeyId 或 billCode")
        return self.call("detail", body)

    def create_order(self, bill: dict, items: list[dict], payments=None, dry_run=False) -> dict:
        """组装 add_one 请求体。
        bill  : 表头字段（见文档），商品明细放 items。
        items : 商品清单，每条建议含 spuId/spuCode、skuId/skuCode、saleQty、salePrice
        """
        body = {"moduleCode": MODULE_ORDER, "optCode": "otNew", "bill": bill, "2": items}
        if payments:
            body["1"] = payments
        if dry_run:
            print("[dry-run] 请求体如下（未提交）：")
            print(json.dumps(body, ensure_ascii=False, indent=2))
            return {"code": "dry-run"}
        return self.call("add", body)


# ------------------------------------------------------------------ 落库
PRODUCT_DDL = """
CREATE TABLE IF NOT EXISTS products (
    spuId       TEXT PRIMARY KEY,
    spuCode     TEXT,
    spuName     TEXT,
    spuSpec     TEXT,
    category    TEXT,
    unit        TEXT,
    skuId       TEXT,
    skuCode     TEXT,
    salePrice   TEXT,
    raw         TEXT,
    syncedAt    TEXT
);
"""


def save_products(rows: list[dict], json_out="products.json", db="fumeng_products.db"):
    Path(json_out).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    conn = sqlite3.connect(db)
    conn.execute(PRODUCT_DDL)
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    n = 0
    for r in rows:
        spu = r.get("spuId") or r.get("masterId") or r.get("id")
        conn.execute(
            "INSERT OR REPLACE INTO products VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (str(spu), r.get("spuCode") or r.get("code"), r.get("spuName") or r.get("name"),
             r.get("spuSpec") or r.get("spec"), r.get("category"), str(r.get("unit") or ""),
             str(r.get("skuId") or ""), r.get("skuCode") or "", str(r.get("salePrice") or ""),
             json.dumps(r, ensure_ascii=False), now))
        n += 1
    conn.commit()
    conn.close()
    print(f"商品档案已保存：{json_out}（{len(rows)} 条） / {db}（写入 {n} 条）")


# ------------------------------------------------------------------ CLI
def main():
    ap = argparse.ArgumentParser(description="孚盟开放平台客户端")
    ap.add_argument("--cred", default=str(CRED_FILE), help="凭据文件")
    ap.add_argument("--token", action="store_true", help="验证凭据并打印令牌")
    ap.add_argument("--check", action="store_true", help="体检：令牌 + 商品/订单接口权限")
    ap.add_argument("--products", action="store_true", help="同步商品档案")
    ap.add_argument("--orders", action="store_true", help="查询最近订单")
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--order-detail", help="订单详情（masterKeyId）")
    ap.add_argument("--add-order", help="新增订单（JSON 文件：{bill:{}, items:[], payments:[]}）")
    ap.add_argument("--dry-run", action="store_true", help="只打印请求体不提交")
    ap.add_argument("--out", default="products.json")
    ap.add_argument("--db", default="fumeng_products.db")
    args = ap.parse_args()

    # dry-run 只校验请求体，不需要凭据
    if args.add_order and args.dry_run:
        spec = json.loads(Path(args.add_order).read_text(encoding="utf-8"))
        bill = spec.get("bill") or {}
        items = spec.get("items") or spec.get("2") or []
        payments = spec.get("payments") or spec.get("1")
        body = {"moduleCode": MODULE_ORDER, "optCode": "otNew", "bill": bill, "2": items}
        if payments:
            body["1"] = payments
        problems = []
        if not bill.get("custId"):
            problems.append("bill.custId 缺失（客户ID必填）")
        if not bill.get("ownerCtId") or not bill.get("ownerDeptKey"):
            problems.append("bill.ownerCtId / ownerDeptKey 缺失（接口要求必传）")
        if not items:
            problems.append("商品明细为空")
        for i, it in enumerate(items, 1):
            if not it.get("spuId") and not it.get("spuCode"):
                problems.append(f"第{i}行缺少 spuId/spuCode")
            if it.get("saleQty") in (None, ""):
                problems.append(f"第{i}行缺少 saleQty")
            if it.get("salePrice") in (None, ""):
                problems.append(f"第{i}行缺少 salePrice")
        print("[dry-run] 请求体：")
        print(json.dumps(body, ensure_ascii=False, indent=2))
        print("\n[校验结果] " + ("通过，字段齐全" if not problems else "存在问题："))
        for p in problems:
            print("  ! " + p)
        return

    app_id, app_secret = load_cred(args.cred)
    api = OpenApi(app_id, app_secret)

    if args.token:
        tok = api.token(force=True)
        print(f"appId        : {app_id}")
        print(f"accessToken  : {tok}")
        print(f"过期时间     : {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(api._expire))}")
        return

    if args.check:
        print(json.dumps(api.check(), ensure_ascii=False, indent=2))
        return

    if args.products:
        rows = api.products()
        if not rows:
            print("未取到商品。可能原因：权限管理里未勾选「商品档案」，或该企业无商品数据。")
            print("原始返回示例：", json.dumps(rows[:2], ensure_ascii=False))
            return
        print(f"取到 {len(rows)} 个商品，首条字段：{sorted(rows[0].keys())}")
        print("样例：", json.dumps(rows[0], ensure_ascii=False)[:400])
        save_products(rows, args.out, args.db)
        return

    if args.orders:
        rows = api.orders(args.limit)
        print(f"取到 {len(rows)} 张订单")
        for r in rows:
            print(f"  {r.get('billCode') or r.get('code')} | {r.get('custName')} | "
                  f"{r.get('orderDate') or r.get('createDate')} | {r.get('totOrderAmt')}")
        if rows:
            print("\n首条完整字段：")
            print(json.dumps(rows[0], ensure_ascii=False, indent=2)[:2000])
        return

    if args.order_detail:
        d = api.order_detail(master_key_id=args.order_detail)
        print(json.dumps(d, ensure_ascii=False, indent=2)[:6000])
        Path("order_sample.json").write_text(
            json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        print("\n已保存 order_sample.json")
        return

    if args.add_order:
        spec = json.loads(Path(args.add_order).read_text(encoding="utf-8"))
        bill = spec.get("bill") or {}
        items = spec.get("items") or spec.get("2") or []
        payments = spec.get("payments") or spec.get("1")
        if not items:
            raise SystemExit("order.json 里 items 为空：下单必须有商品明细")
        d = api.create_order(bill, items, payments, dry_run=args.dry_run)
        print(json.dumps(d, ensure_ascii=False, indent=2))
        return

    ap.print_help()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
