"""后台「自动设置」：所有定时/触发任务的状态、启停与立即运行。"""
import threading
import time
from datetime import datetime

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..auth import require_admin, current_user
from ..database import get_db
from ..models import (Customer, FumengCustomer, FumengDict, FumengProduct, User,
                      WaMessage)
from ..services import (automation, automation_config, customer_pipeline,
                        fumeng_openapi, init_job, mail_collector, opportunity_ai,
                        whatsapp)
from ..utils import now_iso

router = APIRouter(prefix="/api/admin/automation", tags=["automation"])


class ToggleIn(BaseModel):
    enabled: bool


def _fmt(ms: int) -> str:
    if not ms:
        return ""
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ms / 1000))
    except (OSError, ValueError):
        return ""


def _mail_job() -> dict:
    st = mail_collector.status()
    db = st.get("db") or {}
    mail_cfg = automation_config.load().get("mail", {})
    if not st.get("enabled"):
        status = "paused"
        message = "已暂停（开关关闭），已抓数据保留"
    elif not st.get("loggedIn"):
        status = "not_logged_in"
        message = "未登录：点「打开登录窗口」登录孚盟，登录成功后自动开始采集"
    elif st.get("running"):
        status = "running"
        message = f"运行中（{st.get('mode') or 'loop'}）"
    elif st.get("lastError"):
        status = "error"
        message = st["lastError"]
    else:
        status = "stopped"
        message = "已停止"
    return {
        "key": "mail",
        "name": "邮件采集（16 个业务员邮箱）",
        "description": "按 GetPersonnels 的邮箱→归属人 ctId 抓取全部业务员邮件；列表增量 + 正文补抓；"
                       "每 24 小时全量对账一次。需要先登录孚盟。",
        "endpoint": "孚盟 pcapi：GetPersonnels / v2/mails/search / getMailCurrent",
        "interval": int(mail_cfg.get("interval", 300)),
        "enabled": st.get("enabled"),
        "status": status,
        "lastRun": st.get("lastBeat"),
        "lastMessage": message,
        "detail": {
            "运行": st.get("running"), "PID": st.get("pid"),
            "邮件总数": db.get("mails"), "邮箱数": db.get("mailboxes"),
            "最新邮件": db.get("latest"), "待补正文": db.get("body_pending"),
            "登录状态": "已登录" if st.get("loggedIn") else "未登录",
        },
        "returnSample": '{"got": 120, "new": 8, "mailboxes": 16, "latest": "2026-11-29 10:20:00"}',
        "canToggle": True,
        "canRun": True,
        "log": st.get("log", "")[-1500:],
    }


def _init_job() -> dict:
    st = init_job.status()
    status_map = {"idle": "paused", "running": "running", "paused": "paused",
                  "done": "done", "error": "error"}
    phase_cn = {"wa": "补 WhatsApp 90 天", "ingest": "聚合客户",
                "ab": "AI 识别 A/B", "c": "创建 C 级商机", "done": "已完成"}
    total = st.get("total") or 0
    done = st.get("done") or 0
    return {
        "key": "init",
        "name": "历史数据初始化（近 90 天）",
        "description": "WhatsApp 补 90 天 → 聚合客户 → 批量 AI 识别；A/B 先建商机，C 级最后建。"
                       "开启开关开始，关闭开关暂停，进度可续跑。",
        "endpoint": "本地任务（WhatsApp + DeepSeek 批量识别）",
        "interval": 0,
        "enabled": st.get("status") == "running",
        "status": status_map.get(st.get("status"), "paused"),
        "lastRun": st.get("finishedAt") or st.get("startedAt") or "",
        "lastMessage": st.get("message") or "",
        "detail": {
            "阶段": phase_cn.get(st.get("phase"), "—"),
            "进度": f"{done}/{total}",
            "新增商机": st.get("created", 0),
            "A/B": st.get("ab", 0),
            "C": st.get("c", 0),
            "跳过": st.get("skipped", 0),
            "错误": st.get("errors", 0),
        },
        "returnSample": '{"total": 120, "created": 95, "ab": 40, "c": 55}',
        "canToggle": True,
        "canRun": True,
    }


def _db_job(db: Session) -> list[dict]:
    now = time.time()
    mail_st = mail_collector.status()
    mail_stats = mail_collector.db_stats()
    if not mail_st.get("loggedIn"):
        body_status, body_msg = "not_logged_in", "邮件采集未登录，正文补抓暂停"
    elif mail_st.get("running"):
        body_status, body_msg = "running", "运行中，跟随邮件采集进程"
    elif mail_st.get("lastError"):
        body_status, body_msg = "error", mail_st["lastError"]
    else:
        body_status, body_msg = "stopped", "采集进程未运行"
    wa_total = db.query(WaMessage).count()
    wa_latest = db.query(func.max(WaMessage.msg_time)).scalar() or 0
    wa_24 = db.query(WaMessage).filter(WaMessage.msg_time > (now - 86400) * 1000).count()
    prod = db.query(FumengProduct).count()
    prod_at = db.query(func.max(FumengProduct.synced_at)).scalar() or ""
    arc = db.query(FumengCustomer).count()
    arc_at = db.query(func.max(FumengCustomer.synced_at)).scalar() or ""
    coded = db.query(Customer).filter(Customer.fumeng_cust_code != "").count()
    pending = db.query(Customer).filter(Customer.origin == "auto",
                                      Customer.archive_status == "pending").count()
    bound = db.query(User).filter(User.fumeng_ct_id != "").count()
    members = db.query(User).filter(User.role.in_(("member", "leader")),
                                    User.status == "active").count()
    dicts = db.query(FumengDict).count()
    rates = fumeng_openapi.exchange_rates()
    ai_last = automation.last_result()
    ai_interval = int(automation_config.load().get("ai", {}).get("interval", 5400))
    ai_usage = opportunity_ai.usage_today()
    ai_cost = {"调用次数": ai_usage.get("calls", 0),
               "今日token": ai_usage.get("prompt", 0) + ai_usage.get("completion", 0),
               "今日费用(元)": round(float(ai_usage.get("cost") or 0), 3)}

    mail_cfg = automation_config.load().get("mail", {})
    mail_body_interval = int(mail_cfg.get("interval", 300))
    body_max = int(mail_cfg.get("body_max", 200))
    body_days = int(mail_cfg.get("body_days", 90))

    def job(key, name, desc, endpoint, interval, enabled, status, last, msg, detail, sample,
            can_toggle=False, can_run=False):
        return {"key": key, "name": name, "description": desc, "endpoint": endpoint,
                "interval": interval, "enabled": enabled, "status": status,
                "lastRun": last, "lastMessage": msg, "detail": detail,
                "returnSample": sample, "canToggle": can_toggle, "canRun": can_run}

    return [
        job("mail_body", "邮件正文补抓",
            "只抓 bodyFetchedAt 为空的邮件正文，每轮上限 "
            f"{body_max} 封、只处理最近 {body_days} 天；与邮件采集共用同一个孚盟登录和轮询进程"
            "（开关同时控制列表采集）。",
            "pcapi getMailCurrent", mail_body_interval, mail_st.get("enabled"), body_status,
            mail_st.get("lastBeat") or "",
            body_msg + ("" if mail_st.get("loggedIn") else " · 点「打开登录窗口」登录孚盟后自动开始"),
            {"待补正文": mail_stats.get("body_pending", 0),
             "每轮上限": body_max, "处理天数": body_days,
             "登录状态": "已登录" if mail_st.get("loggedIn") else "未登录"},
            '{"fetched": 12}', can_toggle=True, can_run=True),
        job("wa", "WhatsApp 聊天采集", "拉取业务员与客户的一对一聊天，按消息 code 去重入库。",
            "queryWhatsappChatRecord", 600, automation.flag_on("wa"),
            "running" if automation.flag_on("wa") else "paused", _fmt(wa_latest),
            f"最新消息 {_fmt(wa_latest) or '—'}",
            {"消息总数": wa_total, "近24h": wa_24}, '{"got": 358, "new": 7}', can_toggle=True),
        job("wa_contacts", "WhatsApp 联系人校验", "用 custId 校验客户号码归属，10 分钟缓存。",
            "queryWhatsappContacts", 0, True, "by_request", "", "按需调用",
            {}, '{"custId": "647664946307825664", "custName": "BK Group"}'),
        job("archive", "孚盟客户档案同步", "全量客户档案落到本地 fumeng_customers，供表单秒查与建档判断。",
            "NewBF001 get_page_list", 43200, automation.flag_on("archive"),
            "running" if automation.flag_on("archive") else "paused", arc_at,
            f"共 {arc} 条", {"档案数": arc}, '{"total": 3829, "added": 0, "updated": 3829}',
            can_toggle=True),
        job("products", "孚盟商品档案同步", "全量商品档案落到本地 fumeng_products。",
            "NewPP001 get_page_list", 43200, automation.flag_on("products"),
            "running" if automation.flag_on("products") else "paused", prod_at,
            f"共 {prod} 条", {"商品数": prod}, '{"products": 10831}', can_toggle=True),
        job("rates", "汇率刷新", "从最近订单详情取美元/本币汇率，表单只读缓存。",
            "订单详情 usdExRate/cnyExRate", 43200, automation.flag_on("rates"),
            "running" if automation.flag_on("rates") else "paused", "",
            f"USD={rates.get('usdExRate','—')} CNY={rates.get('cnyExRate','—')}",
            dict(rates), '{"usdExRate": 1.0, "cnyExRate": 6.6}', can_toggle=True),
        job("backfill", "客户编号/WhatsApp 回填", "把孚盟档案里的客户编号、简码、WhatsApp 号回填到本地客户。",
            "本地档案表", 43200, automation.flag_on("backfill"),
            "running" if automation.flag_on("backfill") else "paused", "", f"已回填编号 {coded} 个",
            {"已回填": coded}, '{"filled": 0, "coded": 504}', can_toggle=True),
        job("people", "业务员孚盟ID/字典", "从最近订单反查业务员 ctId 与枚举字典。",
            "订单详情 ownerCtId/_convert", 43200, True, "by_request", "",
            f"已绑定 {bound}/{members} 人，字典 {dicts} 条",
            {"已绑定": bound, "总人数": members, "字典": dicts},
            '{"matched": [{"name": "周正", "ctId": "7205336"}]}', can_run=True),
        job("org", "组织架构同步", "获取部门树与业务员手机号（当前接口返回空数组）。",
            "getAllOrganizationStructure", 43200, True, "warning", "",
            "接口当前返回空，已用账号显示名兜底", {"返回条数": 0}, '{"data": []}'),
        job("ai_detect", "AI 商机识别",
            "客户有新 WhatsApp 消息或新邮件才触发；新客户看最近 60 天、老客户 30 天消息 + 最近 3 封客户邮件；"
            "置信度门槛 0.60；A/B/C 建商机，D 不建。",
            "DeepSeek chat/completions (deepseek-flash)", ai_interval, automation.enabled(),
            "running" if automation.enabled() else "paused",
            ai_last.get("finishedAt") or ai_last.get("startedAt") or "",
            f"上轮：处理 {ai_last.get('customers', 0)} 个客户，新增商机 {ai_last.get('detected', 0)}",
            dict({k: ai_last.get(k) for k in ("customers", "detected", "advanced", "errors")},
                 **ai_cost),
            '{"level": "A", "score": 85, "reason": "..."}', can_toggle=True),
        job("ai_stage", "AI 阶段推进",
            "报价方案 / PI制作均可凭付款或先款后货证据推进；普通阶段最近 30 条消息；"
            "PI 阶段从进入 PI 起 45 天、最多 80 条 + 最近 3 封客户邮件；置信度 ≥0.60；"
            "人工修正后 4 天内不自动改回。",
            "DeepSeek chat/completions (deepseek-flash)", ai_interval, automation.enabled(),
            "running" if automation.enabled() else "paused",
            ai_last.get("finishedAt") or "",
            f"上轮推进 {ai_last.get('advanced', 0)} 个商机",
            dict(ai_cost),
            '{"stage": "报价方案", "confidence": 0.86}', can_toggle=True),
        job("ai_quality", "AI 四维沟通分析",
            "管理员点客户卡右上角蜗牛手动触发；只分析当前阶段对应的一段流程；"
            "结论不打分，含观察、原文证据、改进建议；结果缓存 24 小时。",
            "DeepSeek chat/completions (deepseek-flash)", 0, True, "by_request",
            "", "按需调用，缓存 24 小时", {"消息上限": 60, "邮件": 3},
            '{"dimensions": {"professional": "...", "friendly": "..."}}'),
        job("archive_status", "客户建档状态检查", "检查待建档客户是否已在孚盟建档，建档后自动补全。",
            "本地 fumeng_customers", 1800, automation.flag_on("archive_status"),
            "running" if automation.flag_on("archive_status") else "paused", "",
            f"待建档 {pending} 个", {"待建档": pending}, '{"scanned": 10, "archived": 2}',
            can_toggle=True),
        job("n8n", "n8n 客户推送", "旧客户来源，已下线；客户来源统一改为孚盟。",
            "原 /api/public 推送接口", 0, False, "disabled", "", "已停用（新规则不再使用）",
            {}, "{}"),
    ]


@router.get("")
def list_jobs(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    return {"jobs": [_mail_job(), _init_job()] + _db_job(db),
            "config": automation_config.meta()}


@router.get("/config")
def get_config(_: User = Depends(require_admin)):
    return automation_config.meta()


@router.post("/config")
def set_config(body: dict = Body(...), _: User = Depends(require_admin)):
    saved = automation_config.save(body or {})
    # 邮件采集间隔/正文参数改动后自动重启采集进程，下一轮即按新参数运行
    if isinstance(body, dict) and "mail" in body:
        try:
            st = mail_collector.status()
            if st.get("running") and st.get("enabled"):
                mail_collector.stop()
                mail_collector.start(force=True)
        except Exception:  # noqa: BLE001
            pass
    return {"ok": True, "config": saved}


@router.post("/mail/login")
def mail_login(_: User = Depends(require_admin)):
    mail_collector.start_login()
    return {"ok": True, "message": "已打开 Chrome 登录窗口，请登录孚盟并关闭窗口"}


@router.post("/opportunities/reset-lifecycle")
def reset_lifecycle(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """把全部进行中商机的成交周期重置：从第 1 天开始、默认 3 天周期。"""
    from ..models import Opportunity as Opp

    now = now_iso()
    count = (db.query(Opp)
             .filter(Opp.status == "opp")
             .update({"lifecycle_start": now, "tier": 3, "lifecycle_modified": False,
                      "updated_at": now}, synchronize_session=False))
    db.commit()
    return {"ok": True, "count": count}


@router.post("/{key}/toggle")
def toggle_job(key: str, body: ToggleIn, _: User = Depends(require_admin),
               db: Session = Depends(get_db)):
    if key in ("mail", "mail_body"):
        mail_collector.set_enabled(body.enabled)
        return {"ok": True, "job": _mail_job()}
    if key == "init":
        if body.enabled:
            init_job.start()
        else:
            init_job.pause()
        return {"ok": True, "job": _init_job()}
    if key in ("ai_detect", "ai_stage"):
        automation.set_enabled(body.enabled)
        return {"ok": True}
    if key in automation.FLAG_KEYS:
        automation.set_flag(key, body.enabled)
        return {"ok": True}
    raise HTTPException(status_code=400, detail="该任务不支持停用")


@router.post("/{key}/run")
def run_job(key: str, _: User = Depends(require_admin), db: Session = Depends(get_db)):
    if key in ("mail", "mail_body"):
        st = mail_collector.status()
        if not st.get("loggedIn"):
            mail_collector.start_login()
            return {"ok": True, "message": "尚未登录孚盟，已打开登录窗口；登录成功后会自动开始采集"}
        mail_collector.run_once()
        return {"ok": True, "message": "已开始单次采集（列表 + 正文补抓），完成后自动恢复轮询"}
    if key == "init":
        init_job.start()
        return {"ok": True, "message": "历史数据初始化已开始"}
    if key == "ai_detect":
        threading.Thread(target=automation.run_cycle, name="ai-run", daemon=True).start()
        return {"ok": True, "message": "AI 商机识别已开始"}
    if key == "ai_stage":
        threading.Thread(target=automation.run_cycle, name="ai-run-stage", daemon=True).start()
        return {"ok": True, "message": "AI 阶段判定已开始"}
    if key == "wa":
        res = whatsapp.sync_recent(db, 24)
        return {"ok": True, "result": res}
    if key == "archive":
        return {"ok": True, "result": fumeng_openapi.sync_customer_archive(db)}
    if key == "products":
        return {"ok": True, "result": fumeng_openapi.sync_products(db)}
    if key == "rates":
        return {"ok": True, "result": fumeng_openapi.exchange_rates(refresh=True)}
    if key == "backfill":
        return {"ok": True, "result": fumeng_openapi.sync_whatsapp_numbers(db)}
    if key == "archive_status":
        return {"ok": True, "result": customer_pipeline.sync_archive_status(db)}
    if key == "people":
        return {"ok": True, "result": fumeng_openapi.sync_dict_and_people(db)}
    raise HTTPException(status_code=400, detail="该任务不支持手动运行")
