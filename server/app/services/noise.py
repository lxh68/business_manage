"""系统通知/营销类发件人识别：这类邮件不建客户、不进商机。"""

# 明显的系统通知域名（整域命中）
NOISE_DOMAINS = {
    "alibaba.com", "notice.alibaba.com", "email.alibaba.com", "service.alibaba.com",
    "aliyun.com", "mailsupport.aliyun.com", "tradeindia.com", "rfis.tradeindia.com",
    "dhl.com", "dnb.com", "made-in-china.com", "1688.com", "globalsources.com",
    "facebookmail.com", "linkedin.com", "google.com", "paypal.com", "stripe.com",
}

# 通用系统地址前缀（任何域名都过滤）
NOISE_LOCAL_PARTS = {
    "no-reply", "noreply", "do-not-reply", "donotreply", "mailer-daemon",
    "postmaster", "notification", "notifications", "notify", "newsletter",
    "bounce", "bounces", "abuse",
}

# 客户名/主题里出现的系统通知特征
NOISE_NAME_HINTS = (
    "tradeindia", "alibaba", "阿里邮箱", "阿里巴巴", "dhl", "邓白氏",
    "notification", "newsletter", "no-reply", "noreply",
)


def _domain(addr: str) -> str:
    addr = (addr or "").strip().lower()
    return addr.rsplit("@", 1)[1] if "@" in addr else ""


def is_noise_mail(addr: str = "", name: str = "", subject: str = "") -> bool:
    addr = (addr or "").strip().lower()
    local, _, _dom = addr.partition("@")
    dom = _domain(addr)
    if local in NOISE_LOCAL_PARTS:
        return True
    if dom in NOISE_DOMAINS:
        return True
    blob = f"{name or ''} {subject or ''}".lower()
    if any(h in blob for h in NOISE_NAME_HINTS):
        # 只拦“通知/营销”类名称，客户公司名里含 Alibaba 等极少见
        return True
    return False


def is_noise_customer(email: str = "", company: str = "") -> bool:
    if is_noise_mail(addr=email, name=company):
        return True
    blob = (company or "").strip().lower()
    return blob in {"tradeindia", "alibaba", "阿里邮箱", "dhl"}


# 自动回复 / 休假 / 退订 / 营销模板：这类内容不构成任何采购意向
AUTO_REPLY_HINTS = (
    "out of office", "out of the office", "auto reply", "auto-reply", "automatic reply",
    "autoreply", "on annual leave", "on leave", "away from the office", "will return on",
    "currently unavailable", "unsubscribe", "newsletter", "do not reply",
    "自动回复", "休假", "出差中", "不在办公室", "退订",
)


def is_auto_reply(text: str = "") -> bool:
    blob = (text or "").strip().lower()
    if not blob:
        return True
    return any(h in blob for h in AUTO_REPLY_HINTS)
