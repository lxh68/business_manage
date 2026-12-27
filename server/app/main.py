import faulthandler
import logging
import os
import sys
import threading
import time
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import DATA_DIR, FUMENG_ENABLED, FUMENG_SYNC_HOURS, STATIC_DIR
from .database import Base, SessionLocal, engine, ensure_columns
from .routers import (admin_pool, admin_ranking, ai, auth_router, automation_admin,
                      bugs, customers, fulmeng, fumeng_data, opportunities, public_push,
                      sync, users)
from .seed import seed_all

log = logging.getLogger("kulon")
_FATAL_LOG = None  # faulthandler 输出句柄，必须保持引用，否则会被回收导致不写盘


def _setup_logging() -> None:
    """日志同时落盘到 data/server.log，进程异常退出后仍能回溯现场。"""
    fmt = logging.Formatter("%(asctime)s %(levelname)s [%(threadName)s] %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if any(getattr(h, "_kulon_file", False) for h in root.handlers):
        return
    fh = RotatingFileHandler(DATA_DIR / "server.log", maxBytes=10 * 1024 * 1024,
                             backupCount=5, encoding="utf-8")
    fh.setFormatter(fmt)
    fh._kulon_file = True
    root.addHandler(fh)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    root.addHandler(sh)
    # uvicorn 自带 logger 默认不向 root 传播，单独挂同一个文件句柄
    # （uvicorn.error 会向上传播到 uvicorn，故只挂父级，避免重复写入）
    for name in ("uvicorn", "uvicorn.access"):
        logging.getLogger(name).addHandler(fh)


def _install_crash_hooks() -> None:
    """把主线程/子线程未捕获异常、C 层致命错误也写进日志，避免只剩静默退出。"""
    global _FATAL_LOG

    def _main_hook(exc_type, exc, tb):
        log.critical("主线程未捕获异常，进程即将退出", exc_info=(exc_type, exc, tb))
        sys.__excepthook__(exc_type, exc, tb)

    def _thread_hook(args):
        log.critical("线程 %s 未捕获异常", getattr(args.thread, "name", "?"),
                     exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = _main_hook
    threading.excepthook = _thread_hook
    try:
        _FATAL_LOG = open(DATA_DIR / "server_fatal.log", "a", buffering=1, encoding="utf-8")
        faulthandler.enable(file=_FATAL_LOG)
    except OSError:
        pass


_setup_logging()
_install_crash_hooks()


def _fumeng_sync_loop(hours: int) -> None:
    """后台定时同步孚盟商品档案与客户档案（商品改价/客户改代码、国家都靠它刷新）。"""
    from .services import automation, automation_config, customer_pipeline, fumeng_openapi, whatsapp

    time.sleep(300)  # 启动后先等 5 分钟，避开启动高峰
    while True:
        interval = max(1, int(automation_config.get("fumeng_sync", "interval_hours"))) * 3600
        db = SessionLocal()
        try:
            res = fumeng_openapi.sync_products(db) if automation.flag_on("products") else {}
            arc = (fumeng_openapi.sync_customer_archive(db)
                   if automation.flag_on("archive") else {})
            rec = (customer_pipeline.reconcile_archived(db)
                   if automation.flag_on("archive") else {})
            filled = fumeng_openapi.sync_customer_ids(db)
            wa_filled = (fumeng_openapi.sync_whatsapp_numbers(db)
                         if automation.flag_on("backfill") else {})
            if automation.flag_on("rates"):
                fumeng_openapi.exchange_rates(refresh=True)
            acc = whatsapp.refresh_owner_accounts(db)
            order_res = fumeng_openapi.sync_orders(db)
            log.info("孚盟档案定时同步完成：商品 %s 条，客户档案 %s 条，已建档对账 %s 条（负责人变更 %s），补齐客户ID %s 个，回填 WhatsApp 号 %s 个，订单索引 %s 条，业务员WA账号 %s 个",
                     res.get("products"), arc.get("total"),
                     rec.get("updated"), rec.get("ownerChanged"),
                     len(filled.get("matched") or []), wa_filled.get("filled"),
                     order_res.get("total"), acc.get("updated"))
        except Exception as exc:  # noqa: BLE001
            log.warning("孚盟档案定时同步失败：%s", exc)
        finally:
            db.close()
        time.sleep(interval)


def _archive_status_loop() -> None:
    """定期把「待建档」客户与本地孚盟档案重新匹配，建档后自动补全。"""
    from .services import automation, automation_config, customer_pipeline

    time.sleep(600)
    while True:
        if automation.flag_on("archive_status"):
            db = SessionLocal()
            try:
                res = customer_pipeline.sync_archive_status(db)
                if res.get("archived"):
                    log.info("客户建档状态：扫描 %s，已建档 %s", res.get("scanned"), res.get("archived"))
            except Exception as exc:  # noqa: BLE001
                log.warning("客户建档状态检查失败：%s", exc)
            finally:
                db.close()
        time.sleep(max(60, int(automation_config.get("archive_status", "interval"))))


def _wa_sync_loop() -> None:
    """库里不足 25 天时回补 30 天；之后每 10 分钟拉一次最近 24h（按消息 code 去重）。"""
    from sqlalchemy import func

    from .models import WaMessage
    from .services import automation, automation_config, whatsapp

    time.sleep(120)
    if automation.flag_on("wa"):
        db = SessionLocal()
        try:
            oldest = db.query(func.min(WaMessage.msg_time)).scalar()
            days = None if not oldest else (time.time() - oldest / 1000) / 86400
            if days is None or days < 25:
                res = whatsapp.sync_days(db, 30)
                log.info("WhatsApp 历史聊天回补：拉取 %s 条，新增 %s 条", res.get("got"), res.get("new"))
        except Exception as exc:  # noqa: BLE001
            log.warning("WhatsApp 历史聊天回补失败：%s", exc)
        finally:
            db.close()

    # 断档回补：last_new_at=最后一次新增时间，last_backfill_at=上次定期回补时间
    last_new_at = time.time()
    last_backfill_at = time.time()
    while True:
        if automation.flag_on("wa"):
            cfg = automation_config.load()["wa"]
            interval = int(cfg["interval"])
            recent_hours = int(cfg["recent_hours"])
            backfill_hours = int(cfg["backfill_hours"])
            gap_hours = int(cfg["gap_hours"])
            db = SessionLocal()
            try:
                res = whatsapp.sync_recent(db, recent_hours)
                now = time.time()
                if res.get("new"):
                    last_new_at = now
                    log.info("WhatsApp 聊天同步：新增 %s 条", res.get("new"))
                # 断档检测优先：接口正常但超过阈值无新增，立即回补最近 3 天
                if now - last_new_at > gap_hours * 3600:
                    gap = int(now - last_new_at)
                    last_new_at = now
                    last_backfill_at = now
                    log.warning("WhatsApp 疑似断档 %s 秒无新增，触发回补最近 3 天", gap)
                    res2 = whatsapp.sync_days(db, 3)
                    log.info("WhatsApp 断档回补：拉取 %s 条，新增 %s 条",
                             res2.get("got"), res2.get("new"))
                # 定期回补：每 N 小时补最近 2 天，防止窗口滑过后漏抓（幂等，靠 code 去重）
                elif now - last_backfill_at > backfill_hours * 3600:
                    last_backfill_at = now
                    res2 = whatsapp.sync_days(db, 2)
                    log.info("WhatsApp 定期回补：拉取 %s 条，新增 %s 条",
                             res2.get("got"), res2.get("new"))
            except Exception as exc:  # noqa: BLE001
                log.warning("WhatsApp 聊天同步失败：%s", exc)
            finally:
                db.close()
        else:
            interval = 600
        time.sleep(interval)

def _auto_pool_loop() -> None:
    """每天 03:00 把成交周期超过 60 天的进行中商机自动转入丢单池。"""
    from .access import auto_pool_expired

    while True:
        lt = time.localtime()
        target = time.mktime((lt.tm_year, lt.tm_mon,
                              lt.tm_mday + (0 if lt.tm_hour < 3 else 1),
                              3, 0, 10, 0, 0, -1))
        time.sleep(max(60, target - time.time()))
        db = SessionLocal()
        try:
            auto_pool_expired(db)
        except Exception as exc:  # noqa: BLE001
            log.warning("成交周期自动转丢单池失败：%s", exc)
        finally:
            db.close()


def _ranking_snapshot_loop() -> None:
    """每晚 00:00 生成商机战力榜快照（上月 + 当月），页面直接读快照。"""
    from .routers import admin_ranking

    while True:
        now = time.localtime()
        nxt = time.mktime((now.tm_year, now.tm_mon, now.tm_mday + 1, 0, 0, 10,
                           0, 0, -1))
        time.sleep(max(60, nxt - time.time()))
        db = SessionLocal()
        try:
            lt = time.localtime()
            cur_month = time.strftime("%Y-%m", lt)
            prev_year, prev_mon = (lt.tm_year - 1, 12) if lt.tm_mon == 1 else (lt.tm_year, lt.tm_mon - 1)
            prev_month = f"{prev_year:04d}-{prev_mon:02d}"
            admin_ranking.save_snapshot(db, sorted({cur_month, prev_month}))
            log.info("商机战力榜快照已更新：%s / %s", prev_month, cur_month)
        except Exception as exc:  # noqa: BLE001
            log.warning("商机战力榜快照失败：%s", exc)
        finally:
            db.close()


def _pi_sync_loop() -> None:
    """每 10 分钟同步 KulonTool 的 PI 制作记录（PI 阶段判定的客观依据）。"""
    from .services import pi_actions

    time.sleep(60)
    while True:
        db = SessionLocal()
        try:
            res = pi_actions.sync(db)
            if res.get("saved"):
                log.info("PI 记录同步：%s 条（%s 起）", res.get("saved"), res.get("since"))
            elif res.get("error"):
                log.warning("PI 记录同步失败：%s", res.get("error"))
        except Exception as exc:  # noqa: BLE001
            log.warning("PI 记录同步异常：%s", exc)
        finally:
            db.close()
        time.sleep(max(300, int(os.getenv("KULONTOOL_INTERVAL", "600"))))


def _warm_fumeng() -> None:
    """启动后把孚盟客户档案落到本地表（下单表单秒查，第一笔订单不再等全量翻页）。"""
    from .services import fumeng_openapi, whatsapp

    time.sleep(3)
    db = SessionLocal()
    try:
        res = fumeng_openapi.sync_customer_archive(db)
        log.info("客户档案本地缓存完成：共 %s 条（新增 %s，更新 %s）",
                 res.get("total"), res.get("added"), res.get("updated"))
    except Exception as exc:  # noqa: BLE001
        log.warning("客户档案本地缓存失败：%s", exc)
    try:
        acc = whatsapp.refresh_owner_accounts(db)
        log.info("业务员 WhatsApp 账号解析完成：更新 %s 个", acc.get("updated"))
    except Exception as exc:  # noqa: BLE001
        log.warning("业务员 WhatsApp 账号解析失败：%s", exc)
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    log.info("服务启动：pid=%s，日志目录 %s", os.getpid(), DATA_DIR)
    Base.metadata.create_all(engine)
    ensure_columns()
    db = SessionLocal()
    try:
        seed_all(db)
    finally:
        db.close()
    if FUMENG_ENABLED:
        from .services import automation, mail_collector

        threading.Thread(target=_warm_fumeng, name="fumeng-warm", daemon=True).start()
        threading.Thread(target=_fumeng_sync_loop, args=(FUMENG_SYNC_HOURS,),
                         name="fumeng-sync", daemon=True).start()
        threading.Thread(target=_wa_sync_loop, name="wa-sync", daemon=True).start()
        threading.Thread(target=_archive_status_loop, name="archive-status", daemon=True).start()
        threading.Thread(target=mail_collector.init, name="mail-collector", daemon=True).start()
        threading.Thread(target=automation.automation_loop, name="ai-automation", daemon=True).start()
        threading.Thread(target=_ranking_snapshot_loop, name="ranking-snapshot", daemon=True).start()
        threading.Thread(target=_auto_pool_loop, name="auto-pool", daemon=True).start()
        threading.Thread(target=_pi_sync_loop, name="pi-sync", daemon=True).start()
        threading.Thread(target=automation.review_loop, name="ai-review", daemon=True).start()
    yield
    log.info("服务开始关闭：pid=%s", os.getpid())
    try:
        from .services import mail_collector

        mail_collector.stop()
    except Exception:  # noqa: BLE001
        pass


app = FastAPI(title="KULON 商机管理系统", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router.router)
app.include_router(customers.router)
app.include_router(opportunities.router)
app.include_router(opportunities.evidence_router)
app.include_router(users.router)
app.include_router(ai.router)
app.include_router(sync.router)
# n8n 客户推送已下线（客户来源统一改为孚盟邮件 + WhatsApp）
# app.include_router(public_push.router)
app.include_router(fulmeng.router)
app.include_router(fumeng_data.router)
app.include_router(fumeng_data.admin_router)
app.include_router(admin_pool.router)
app.include_router(admin_ranking.router)
app.include_router(automation_admin.router)
app.include_router(bugs.router)


@app.get("/api/health")
def health():
    return {"ok": True, "service": "kulon-opportunity"}


@app.get("/")
@app.get("/customers")
@app.get("/follow")
@app.get("/users")
@app.get("/客户管理")
@app.get("/商机跟进")
@app.get("/用户与权限")
def index():
    return FileResponse(STATIC_DIR / "index.html")


if STATIC_DIR.exists():
    app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
