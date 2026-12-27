import os
import re
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, "1" if default else "0").strip().lower() in ("1", "true", "yes", "on")


def _data_dir() -> Path:
    """KULON_DATA_DIR 相对路径统一基于 BASE_DIR（server/）解析，避免 cwd 不同导致数据库分裂。"""
    raw = os.getenv("KULON_DATA_DIR", "")
    if not raw:
        return (BASE_DIR / "data").resolve()
    p = Path(raw)
    if not p.is_absolute():
        p = BASE_DIR / p
    return p.resolve()


DATA_DIR = _data_dir()
DB_PATH = DATA_DIR / "kulon.db"
EVIDENCE_DIR = DATA_DIR / "evidence"

STATIC_DIR = (BASE_DIR.parent / "kulon-opportunity-sj").resolve()

TICKET_SECRET = os.getenv("KULON_TICKET_SECRET", "dev-secret-change-me-32bytes-minimum-0001")
SESSION_SECRET = os.getenv("KULON_SESSION_SECRET", "dev-session-secret-change-me-0002")
SESSION_TTL = _int("KULON_SESSION_TTL", 8 * 3600)
SESSION_COOKIE_SECURE = _bool("KULON_COOKIE_SECURE", False)
DEV_AUTH = _bool("KULON_DEV_AUTH", True)
SEED_DEMO = _bool("KULON_SEED_DEMO", True)

# 管理员后台独立登录（不内嵌 KulonTool）
ADMIN_USERNAME = os.getenv("KULON_ADMIN_USERNAME", "admin").strip().lower()
ADMIN_PASSWORD = os.getenv("KULON_ADMIN_PASSWORD", "").strip()

AI_PROVIDER = os.getenv("KULON_AI_PROVIDER", "deepseek").strip().lower()
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip()
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-flash").strip()
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/")
DEEPSEEK_TIMEOUT = _int("DEEPSEEK_TIMEOUT", 25)

MAX_EVIDENCE_MB = _int("KULON_MAX_EVIDENCE_MB", 15)

# KulonTool 受控服务（PI 制作动作查询）
KULONTOOL_BASE = os.getenv("KULONTOOL_BASE", "https://192.168.2.150:9443").rstrip("/")
KULONTOOL_USER = os.getenv("KULONTOOL_USER", "Admin").strip()
KULONTOOL_PASSWORD = os.getenv("KULONTOOL_PASSWORD", "LiverNo780127@").strip()
KULONTOOL_CA = os.getenv("KULONTOOL_CA", str(BASE_DIR.parent / "kulon-pilot-ca.pem")).strip()
KULONTOOL_ENABLED = _bool("KULONTOOL_ENABLED", True)
KULONTOOL_INTERVAL = _int("KULONTOOL_INTERVAL", 600)

# 孚盟对接：邮件采集库（只读）、开放平台凭据
FUMENG_MAIL_DB = Path(
    os.getenv("KULON_FUMENG_MAIL_DB") or (DATA_DIR / "fumeng_mail.db")
).resolve()
FUMENG_CRED = Path(
    os.getenv("KULON_FUMENG_CRED")
    or (BASE_DIR / "config" / "fumeng.json")
).resolve()
FUMENG_CRED_FALLBACK = (BASE_DIR.parent / "孚盟对接" / "商机管理系统交付包" / "credentials.json").resolve()
FUMENG_TOKEN_CACHE = DB_PATH.parent / "fumeng_token.json"
FUMENG_ENABLED = _bool("KULON_FUMENG_ENABLED", True)
# 孚盟邮件采集常驻进程（server/collector/fumeng_sync.py --mailboxes --loop）
MAIL_COLLECTOR_ENABLED = _bool("KULON_MAIL_COLLECTOR", True)
MAIL_COLLECTOR_INTERVAL = _int("KULON_MAIL_COLLECTOR_INTERVAL", 300)
# 孚盟档案（商品 / 客户）定时同步间隔，默认 12 小时
FUMENG_SYNC_HOURS = _int("KULON_FUMENG_SYNC_HOURS", 12)

# 可开发客户：n8n 推送入池，组长按区域领取
DEFAULT_PER_REGION = _int("KULON_DEFAULT_PER_REGION", 15)
MAX_PUSH_CUSTOMERS = _int("KULON_MAX_PUSH_CUSTOMERS", 2000)
TICKET_REPLAY_TTL = _int("KULON_TICKET_REPLAY_TTL", 300)

REGIONS = ["南美洲", "北美区", "东澳区", "中非区", "欧洲区", "亚洲区"]
UNASSIGNED_REGION = "未分区"
ALL_REGIONS = REGIONS + [UNASSIGNED_REGION, "全区域"]
REGION_ALIASES = {
    "南美": "南美洲", "南美洲": "南美洲",
    "北美": "北美区", "北美区": "北美区",
    "东澳": "东澳区", "东澳区": "东澳区",
    "中非": "中非区", "中非区": "中非区",
    "欧洲": "欧洲区", "欧洲区": "欧洲区",
    "亚洲": "亚洲区", "亚洲区": "亚洲区",
    "东南亚": "亚洲区", "中东": "亚洲区", "东亚": "亚洲区", "南亚": "亚洲区",
    "未分区": "未分区", "其他": "未分区",
}


def normalize_region(value) -> str:
    """把历史/外部区域名统一为 7 个大区；空值保持为空，未知值归入未分区。"""
    text = str(value or "").strip()
    if not text:
        return ""
    if text in ALL_REGIONS:
        return text
    for key, target in REGION_ALIASES.items():
        if key in text:
            return target
    return UNASSIGNED_REGION


def normalize_regions(value) -> list[str]:
    """把可能含逗号/顿号/空格的「多区域」字符串拆分为标准化区域列表（去重、去空、去全区域）。"""
    text = str(value or "").strip()
    if not text:
        return []
    out: list[str] = []
    for part in re.split(r"[,，、;；\s]+", text):
        r = normalize_region(part)
        if r and r not in out:
            out.append(r)
    return out

STAGES = ["需求讨论", "报价方案", "PI制作", "客户付款"]
TIERS = [3, 7, 10, 15, 30, 60]
FINAL_STAGE = STAGES[-1]

DATA_DIR.mkdir(parents=True, exist_ok=True)
EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
