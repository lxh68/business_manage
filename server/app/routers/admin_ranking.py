"""管理员商机战力榜：按自然月统计各业务员商机转化率、商机总金额与商机总分。

商机转化率口径：当月处于「客户付款」阶段的商机数 ÷ 30（分母固定 30）。
商机总金额口径：按业务员实际填写金额的月份归属（amount_at），同一笔只算一次。
商机总分口径：需求讨论 1 分、报价方案 2 分、PI制作 3 分、客户付款 4 分，逐商机累加。
数据每晚 00:00 由后台线程生成快照落盘，页面优先读快照；也可手动刷新。
"""
import json
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..auth import require_admin
from ..config import DATA_DIR
from ..database import get_db
from ..models import Customer, Opportunity, Staff, Team, User
from ..serializers import group_label

router = APIRouter(prefix="/api/admin/ranking", tags=["admin-ranking"])

STAGE_SCORE = {"需求讨论": 1, "报价方案": 2, "PI制作": 3, "客户付款": 4}
SNAPSHOT_FILE = Path(DATA_DIR) / "ranking_snapshot.json"


def _month_range(month: str) -> tuple[str, str]:
    """把 2026-11 这类月份转成 [月初, 下月初) 的字符串区间。"""
    try:
        year, mon = int(month[:4]), int(month[5:7])
    except (TypeError, ValueError):
        now = datetime.now()
        year, mon = now.year, now.month
    start = f"{year:04d}-{mon:02d}-01"
    end = f"{year + 1:04d}-01-01" if mon == 12 else f"{year:04d}-{mon + 1:02d}-01"
    return start, end


def _prev_month(month: str) -> str:
    try:
        year, mon = int(month[:4]), int(month[5:7])
    except (TypeError, ValueError):
        return ""
    mon -= 1
    if mon == 0:
        year, mon = year - 1, 12
    return f"{year:04d}-{mon:02d}"


def build_ranking(db: Session, month: str) -> dict:
    """实时计算某月战力榜（快照任务与手动刷新都复用）。

    业绩归属按「人员档案 staff」而非账号：账号可复用，人员按入职/离职时间段区分。
    · 已付款商机：只在付款月计 won + 客户付款(4分) + 商机总数；金额按「填写金额时间」
      所在月份计入（同一笔只算一次），永久锁定归属人。
    · 未付款商机：从「接手月(创建月与人员入职月取较晚)」逐月顺延到当月，每月计
      商机总数 + 当前阶段分值；未付款不计金额。
    """
    month = (month or "").strip() or datetime.now().strftime("%Y-%m")
    today_month = datetime.now().strftime("%Y-%m")

    month_rows = (db.query(func.substr(Opportunity.created_at, 1, 7))
                  .join(Customer, Customer.id == Opportunity.customer_id)
                  .filter(Customer.is_deleted.is_(False), Customer.origin == "auto",
                          Opportunity.created_at.isnot(None), Opportunity.created_at != "")
                  .distinct().all())
    months = sorted({str(r[0]) for r in month_rows if r[0] and len(str(r[0])) == 7},
                    reverse=True)[:12]
    if month not in months:
        months.insert(0, month)

    staff_rows = db.query(Staff).all()
    stats = {s.id: {"staffId": s.id, "name": s.name, "region": s.region or "",
                    "account": s.account or "",
                    "total": 0, "won": 0, "amount": 0.0, "score": 0, "missing": 0}
             for s in staff_rows}

    opps = (db.query(Opportunity)
            .join(Customer, Customer.id == Opportunity.customer_id)
            .filter(Customer.is_deleted.is_(False), Customer.origin == "auto")
            .all())

    for opp in opps:
        sid = opp.credit_staff_id
        if not sid or sid not in stats:
            continue
        item = stats[sid]
        staff = next((s for s in staff_rows if s.id == sid), None)
        if opp.stage == "客户付款" or opp.status == "won":
            won_month = (opp.won_at or opp.stage_at or opp.created_at or "")[:7]
            if won_month == month:
                item["total"] += 1
                item["won"] += 1
                item["score"] += STAGE_SCORE.get(opp.stage, 0)
            # 金额只看填写金额时间所在月份；旧数据没有填写时间时退回付款月
            amt = float(opp.amount or 0)
            amt_month = (opp.amount_at or opp.won_at or opp.stage_at or "")[:7]
            if amt > 0:
                if amt_month == month:
                    item["amount"] += amt
            elif won_month == month:
                item["missing"] += 1
        else:
            # 当前归属人从「接手月」开始算（接手月 = max(创建月, 归属生效月, 入职月)）
            created_m = (opp.created_at or opp.lifecycle_start or "")[:7]
            since_m = (opp.credit_since or "")[:7]
            start_month = max([m for m in (created_m, since_m) if m] or [""])
            if staff and staff.joined_at:
                sm = staff.joined_at[:7]
                if not start_month or sm > start_month:
                    start_month = sm
            end_month = (staff.left_at or "")[:7] if staff else ""
            if (start_month and start_month <= month <= today_month
                    and (not end_month or month <= end_month)):
                item["total"] += 1
                item["score"] += STAGE_SCORE.get(opp.stage, 0)
            # 转交前的月份仍归原归属人，不追溯给新人
            prev_id = opp.prev_credit_staff_id
            if prev_id and prev_id in stats and since_m and month != since_m:
                pitem = stats[prev_id]
                pstaff = next((s for s in staff_rows if s.id == prev_id), None)
                pstart = created_m
                if pstaff and pstaff.joined_at:
                    pm = pstaff.joined_at[:7]
                    if not pstart or pm > pstart:
                        pstart = pm
                pend = _prev_month(since_m)
                if pstaff and pstaff.left_at:
                    lm = pstaff.left_at[:7]
                    if not pend or lm < pend:
                        pend = lm
                if (pstart and pstart <= month <= today_month
                        and (not pend or month <= pend)):
                    pitem["total"] += 1
                    pitem["score"] += STAGE_SCORE.get(opp.stage, 0)

    items = [i for i in stats.values() if i["total"] > 0 or i["won"] > 0]
    for item in items:
        item["amount"] = round(item["amount"], 2)
        # 转化率固定分母 30：处于客户付款的商机数 ÷ 30
        item["rate"] = round(item["won"] * 100.0 / 30, 1)
    by_rate = sorted(items, key=lambda x: (-x["rate"], -x["won"], -x["amount"]))
    by_amount = sorted(items, key=lambda x: (-x["amount"], -x["won"]))
    by_score = sorted(items, key=lambda x: (-x["score"], -x["rate"], -x["amount"]))
    return {
        "month": month,
        "months": months,
        "items": by_rate,
        "byRate": by_rate,
        "byAmount": by_amount,
        "byScore": by_score,
        "total": sum(i["total"] for i in items),
        "won": sum(i["won"] for i in items),
        "amount": round(sum(i["amount"] for i in items), 2),
        "score": sum(i["score"] for i in items),
        "missing": sum(i["missing"] for i in items),
        "updatedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def save_snapshot(db: Session, months: list[str]) -> dict:
    """把若干月份的战力榜写入快照文件，页面优先读取。"""
    data = {"savedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "months": {}}
    for month in months:
        data["months"][month] = build_ranking(db, month)
    try:
        SNAPSHOT_FILE.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    except OSError:
        pass
    return data


def _load_snapshot() -> dict:
    try:
        return json.loads(SNAPSHOT_FILE.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


@router.get("")
def ranking(month: str = "", refresh: bool = False,
            user: User = Depends(require_admin), db: Session = Depends(get_db)):
    month = (month or "").strip() or datetime.now().strftime("%Y-%m")
    if not refresh:
        snap = _load_snapshot()
        cached = (snap.get("months") or {}).get(month)
        if cached:
            return cached
    return build_ranking(db, month)


@router.post("/refresh")
def refresh(month: str = "", user: User = Depends(require_admin),
            db: Session = Depends(get_db)):
    """手动刷新：重算当月并写快照。"""
    month = (month or "").strip() or datetime.now().strftime("%Y-%m")
    data = build_ranking(db, month)
    snap = _load_snapshot()
    months = snap.get("months") or {}
    months[month] = data
    try:
        SNAPSHOT_FILE.write_text(json.dumps({
            "savedAt": data["updatedAt"], "months": months}, ensure_ascii=False), "utf-8")
    except OSError:
        pass
    return data
