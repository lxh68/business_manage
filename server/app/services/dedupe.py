"""客户去重键：邮箱、企业名称、公司官网域名，任一相同即视为重复。"""
import re
from urllib.parse import urlparse

LEGAL_SUFFIXES = {
    "gmbh", "ltd", "limited", "llc", "inc", "incorporated", "corp", "corporation",
    "co", "company", "sa", "srl", "bv", "nv", "ag", "oy", "ab", "as", "spa",
    "pte", "pty", "plc", "kg", "ug", "sarl", "llp", "lp", "group",
}


def norm_email(value) -> str:
    return str(value or "").strip().lower()


def norm_company(value) -> str:
    text = str(value or "").strip().lower()
    if not text:
        return ""
    text = re.sub(r"[^\w\s]", " ", text)
    tokens = [t for t in text.split() if t]
    while tokens and tokens[-1] in LEGAL_SUFFIXES:
        tokens.pop()
    return "".join(tokens)


def website_domains(value) -> list[str]:
    out: list[str] = []
    for part in re.split(r"[,;\s]+", str(value or "")):
        part = part.strip()
        if not part:
            continue
        low = part.lower()
        # 官网字段里常混入 LinkedIn，不能作为企业官网去重键
        if "linkedin.com" in low or "facebook.com" in low:
            continue
        if "://" not in part:
            part = "http://" + part
        try:
            host = urlparse(part).netloc.lower()
        except ValueError:
            continue
        host = host.split(":")[0]
        if host.startswith("www."):
            host = host[4:]
        if host and "." in host and host not in out:
            out.append(host)
    return out


def keys(email, company, website) -> tuple[str, str, list[str]]:
    return norm_email(email), norm_company(company), website_domains(website)


def is_duplicate(email_key: str, company_key: str, domains: list[str],
                 emails: set[str], companies: set[str], sites: set[str]) -> bool:
    if email_key and email_key in emails:
        return True
    if company_key and company_key in companies:
        return True
    for domain in domains:
        if domain in sites:
            return True
    return False
