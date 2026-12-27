"""自动化任务可调参数（间隔、回补阈值等）。

存 data/automation_config.json；所有循环每次迭代前读取，改完下一轮即生效。
"""
import json
import threading
from pathlib import Path

from ..config import DATA_DIR

CONFIG_FILE = Path(DATA_DIR) / "automation_config.json"
_LOCK = threading.RLock()

# 字段说明会直接透传到前端，便于界面展示
DEFAULTS = {
    "wa": {
        "interval": 600,           # WhatsApp 常规抓取间隔（秒）
        "recent_hours": 24,        # 每次抓最近 N 小时
        "backfill_hours": 6,       # 定期回补间隔（小时），回补最近 2 天
        "gap_hours": 3,            # 断档判定阈值（小时），超过则立即回补 3 天
    },
    "mail": {
        "interval": 300,           # 邮件采集轮询间隔（秒）
        "body_max": 200,           # 每轮正文补抓上限（封）
        "body_days": 90,           # 正文补抓只处理最近 N 天
    },
    "fumeng_sync": {
        "interval_hours": 12,      # 孚盟档案/商品/订单定时同步间隔（小时）
    },
    "archive_status": {
        "interval": 1800,          # 客户建档状态检查间隔（秒）
    },
    "ai": {
        "interval": 5400,          # AI 商机识别/阶段推进：09:00–24:00 内按此间隔运行（默认 90 分钟）
        "start_hour": 9,           # 每日开始小时
        "end_hour": 24,            # 每日结束小时
        "batch": 20,               # 每轮最多处理客户数
        "window": 30,              # 普通阶段消息条数
        "pi_window_days": 45,      # PI 阶段时间窗口（天）
        "pi_max_msgs": 80,         # PI 阶段最多消息条数
        "mails": 3,                # 参与分析的客户邮件数
        "threshold": 0.6,          # 置信度门槛
        "lock_days": 4,            # 人工修正后锁天数
        "quality_cache_hours": 24,  # 四维分析缓存小时
        "quality_msgs": 60,        # 四维分析消息条数
    },
}

# 中文标签，前端直接展示
LABELS = {
    "wa": {
        "interval": "抓取间隔(秒)", "recent_hours": "抓取最近(小时)",
        "backfill_hours": "定期回补间隔(小时)", "gap_hours": "断档阈值(小时)",
    },
    "mail": {
        "interval": "采集/正文补抓间隔(秒)", "body_max": "正文每轮上限(封)",
        "body_days": "正文补抓天数",
    },
    "fumeng_sync": {"interval_hours": "同步间隔(小时)"},
    "archive_status": {"interval": "检查间隔(秒)"},
    "ai": {
        "interval": "循环间隔(秒，09:00–24:00 内按此间隔运行)",
        "start_hour": "每日开始小时", "end_hour": "每日结束小时",
        "batch": "每轮最多客户数", "window": "普通阶段消息条数",
        "pi_window_days": "PI 阶段窗口(天)", "pi_max_msgs": "PI 阶段最多消息条数",
        "mails": "参与分析的客户邮件数", "threshold": "置信度门槛(0~1)",
        "lock_days": "人工修正后锁定(天)", "quality_cache_hours": "四维分析缓存(小时)",
        "quality_msgs": "四维分析消息条数",
    },
}


def load() -> dict:
    with _LOCK:
        cfg = json.loads(json.dumps(DEFAULTS))
        try:
            raw = json.loads(CONFIG_FILE.read_text("utf-8"))
            for section, kv in raw.items():
                if isinstance(kv, dict) and section in cfg:
                    for k, v in kv.items():
                        if k in cfg[section]:
                            cfg[section][k] = v
        except (OSError, ValueError):
            pass
    return cfg


def get(section: str, key: str):
    cfg = load()
    return cfg.get(section, {}).get(key)


def save(new_cfg: dict) -> dict:
    """合并写入：只接受已知 section/key，非法值忽略。"""
    with _LOCK:
        cfg = load()
        for section, kv in (new_cfg or {}).items():
            if section not in cfg or not isinstance(kv, dict):
                continue
            for k, v in kv.items():
                if k not in cfg[section]:
                    continue
                try:
                    if isinstance(cfg[section][k], float):
                        cfg[section][k] = round(float(v), 3)
                    else:
                        cfg[section][k] = int(v)
                except (TypeError, ValueError):
                    continue
        try:
            CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), "utf-8")
        except OSError:
            pass
    return cfg


def meta() -> dict:
    """返回 {section: {key: {label, value}}} 供前端渲染。"""
    cfg = load()
    out = {}
    for section, kv in cfg.items():
        out[section] = {}
        for k, v in kv.items():
            out[section][k] = {"label": LABELS.get(section, {}).get(k, k), "value": v}
    return out
