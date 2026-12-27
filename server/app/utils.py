from datetime import datetime, timezone

from .models import AuditLog


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def days_since(iso: str | None) -> int:
    if not iso:
        return 0
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return 0
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return max(0, int((datetime.now(timezone.utc) - dt).total_seconds() // 86400))


def days_between(start_iso: str | None, end_iso: str | None) -> int:
    """两个时间点之间的整天天数（end - start），解析失败按 0 处理。"""
    if not start_iso or not end_iso:
        return 0
    try:
        a = datetime.fromisoformat(start_iso.replace("Z", "+00:00"))
        b = datetime.fromisoformat(end_iso.replace("Z", "+00:00"))
    except ValueError:
        return 0
    if a.tzinfo is None:
        a = a.replace(tzinfo=timezone.utc)
    if b.tzinfo is None:
        b = b.replace(tzinfo=timezone.utc)
    return max(0, int((b - a).total_seconds() // 86400))


def source_label(source: str | None) -> str:
    raw = (source or "").strip()
    low = raw.lower()
    if "孚盟" in raw:
        return "孚盟老客户"
    if "ai" in low or "获客" in raw:
        return "AI获客"
    return raw or "未知"


def audit(db, operator: str | None, action: str, target: str = "", before_value: str = "", after_value: str = ""):
    db.add(AuditLog(
        operator=operator or "",
        action=action,
        target=str(target)[:120],
        before_value=before_value[:2000] if before_value else "",
        after_value=after_value[:2000] if after_value else "",
        at=now_iso(),
    ))
