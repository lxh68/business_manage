"""孚盟邮件采集常驻进程管理。

- 首次需人工运行 collector/fumeng_login.py 登录（滑块），登录态存 collector/fm_login_profile
- 服务启动后自动拉起 fumeng_sync.py --browser --sync --mailboxes --loop N
- 进程退出自动重启；后台可暂停/恢复/立即运行一次
- 同一时间只允许一个采集进程（孚盟单点登录会互踢）
"""
import json
import logging
import os
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

from ..config import (DATA_DIR, FUMENG_MAIL_DB, MAIL_COLLECTOR_ENABLED,
                      MAIL_COLLECTOR_INTERVAL)

log = logging.getLogger("kulon.mail")

COLLECTOR_DIR = Path(__file__).resolve().parents[2] / "collector"
SCRIPT = COLLECTOR_DIR / "fumeng_sync.py"
PROFILE = COLLECTOR_DIR / "fm_login_profile"
LOGIN_OK = COLLECTOR_DIR / "login_ok.json"
LOG_FILE = DATA_DIR / "mail_collector.log"
STATE_FILE = DATA_DIR / "mail_collector_state.json"
PID_FILE = DATA_DIR / "mail_collector.pid"

_LOCK = threading.Lock()
_STATE = {
    "proc": None,
    "enabled": MAIL_COLLECTOR_ENABLED,
    "started_at": 0.0,
    "last_exit_at": 0.0,
    "last_error": "",
    "mode": "",            # loop / once
    "monitor": None,
    "once_thread": None,
    "login": None,
    "last_prompt_at": 0.0,  # 上次自动弹登录窗的时间，避免弹窗风暴
}


def _load_state():
    try:
        raw = json.loads(STATE_FILE.read_text("utf-8"))
        _STATE["enabled"] = bool(raw.get("enabled", MAIL_COLLECTOR_ENABLED))
    except (OSError, ValueError):
        pass


def _save_state():
    try:
        STATE_FILE.write_text(json.dumps({"enabled": _STATE["enabled"]}), "utf-8")
    except OSError:
        pass


def _pid_alive(pid: int) -> bool:
    if not pid:
        return False
    try:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                             capture_output=True, text=True, timeout=10)
        return str(pid) in (out.stdout or "")
    except (OSError, subprocess.SubprocessError):
        return False


def _kill_tree(pid: int) -> None:
    if not pid:
        return
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                       capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        pass


def _tail(n: int = 40) -> str:
    try:
        with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
        return "".join(lines[-n:])
    except OSError:
        return ""


def _rotate_log():
    try:
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 5 * 1024 * 1024:
            LOG_FILE.replace(LOG_FILE.with_suffix(".log.1"))
    except OSError:
        pass


def _spawn(loop: bool) -> subprocess.Popen:
    _rotate_log()
    from . import automation_config

    mail_cfg = automation_config.load().get("mail", {})
    interval = int(mail_cfg.get("interval", 300))
    body_max = int(mail_cfg.get("body_max", 200))
    body_days = int(mail_cfg.get("body_days", 90))
    args = [sys.executable, str(SCRIPT), "--browser", "--sync", "--mailboxes",
            "--db", str(FUMENG_MAIL_DB), "--folders", "0,1,2",
            "--full-reconcile-hours", "24", "--days", str(body_days),
            "--max-body", str(body_max), "--delay", "0.8"]
    if loop:
        args += ["--loop", str(interval)]
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    creation = 0
    if os.name == "nt":
        creation = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    out = open(LOG_FILE, "a", encoding="utf-8", errors="replace")
    out.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} 启动采集 "
              f"{'轮询' if loop else '单次'} =====\n")
    out.flush()
    proc = subprocess.Popen(args, cwd=str(COLLECTOR_DIR), stdout=out,
                            stderr=subprocess.STDOUT, env=env, creationflags=creation)
    try:
        PID_FILE.write_text(str(proc.pid), "utf-8")
    except OSError:
        pass
    return proc


def logged_in() -> bool:
    """只有登录脚本验证通过并写入 login_ok.json 才算已登录。

    Chrome 配置目录只要打开过窗口就会生成文件，不能用来判断登录态。
    """
    return LOGIN_OK.exists() and PROFILE.exists()


def start_login() -> dict:
    """打开真实 Chrome 登录窗口（人工拖滑块），登录后自动关窗并恢复采集。"""
    proc = _STATE.get("login")
    if proc and proc.poll() is None:
        return status()
    args = [sys.executable, str(COLLECTOR_DIR / "fumeng_login.py")]
    out = open(LOG_FILE, "a", encoding="utf-8", errors="replace")
    out.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} 打开孚盟登录窗口 =====\n")
    out.flush()
    proc = subprocess.Popen(args, cwd=str(COLLECTOR_DIR), stdout=out,
                            stderr=subprocess.STDOUT,
                            env=dict(os.environ, PYTHONIOENCODING="utf-8",
                                     PYTHONUNBUFFERED="1"))
    _STATE["login"] = proc

    def waiter():
        try:
            proc.wait()
        finally:
            _STATE["login"] = None
            _STATE["last_error"] = ""
            if _STATE["enabled"]:
                start(force=True)

    threading.Thread(target=waiter, name="mail-login-wait", daemon=True).start()
    return status()


def start(force: bool = False) -> dict:
    """启动轮询（已运行则跳过）。"""
    with _LOCK:
        if not _STATE["enabled"] and not force:
            return status()
        proc = _STATE["proc"]
        if proc and proc.poll() is None:
            return status()
        if not SCRIPT.exists():
            _STATE["last_error"] = "采集脚本不存在"
            return status()
        if not logged_in():
            _STATE["last_error"] = "未登录：请先运行 collector/fumeng_login.py"
            _STATE["mode"] = ""
            return status()
        try:
            _STATE["proc"] = _spawn(loop=True)
            _STATE["started_at"] = time.time()
            _STATE["last_error"] = ""
            _STATE["mode"] = "loop"
            log.info("邮件采集进程已启动 pid=%s", _STATE["proc"].pid)
        except Exception as exc:  # noqa: BLE001
            _STATE["last_error"] = str(exc)[:300]
            log.warning("邮件采集启动失败：%s", exc)
        return status()


def stop() -> dict:
    with _LOCK:
        proc = _STATE["proc"]
        if proc and proc.poll() is None:
            _kill_tree(proc.pid)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
        _STATE["proc"] = None
        _STATE["mode"] = ""
        try:
            PID_FILE.unlink(missing_ok=True)
        except OSError:
            pass
        return status()


def set_enabled(value: bool) -> dict:
    _STATE["enabled"] = bool(value)
    _save_state()
    if value:
        start(force=True)
    else:
        stop()
    return status()


def run_once() -> dict:
    """立即运行一次：先停轮询，单次同步后恢复轮询。"""
    if _STATE["once_thread"] and _STATE["once_thread"].is_alive():
        return status()
    enabled = _STATE["enabled"]
    stop()

    def worker():
        try:
            if not logged_in():
                _STATE["last_error"] = "未登录：请先运行 collector/fumeng_login.py"
                return
            _STATE["mode"] = "once"
            proc = _spawn(loop=False)
            _STATE["proc"] = proc
            proc.wait()
            _STATE["last_exit_at"] = time.time()
        except Exception as exc:  # noqa: BLE001
            _STATE["last_error"] = str(exc)[:300]
        finally:
            _STATE["proc"] = None
            _STATE["mode"] = ""
            if enabled and _STATE["enabled"]:
                start(force=True)

    _STATE["once_thread"] = threading.Thread(target=worker, name="mail-once", daemon=True)
    _STATE["once_thread"].start()
    return status()


def _prompt_login() -> None:
    """登录过期后自动弹一次登录窗（带冷却，避免反复弹）。"""
    now = time.time()
    if now - _STATE.get("last_prompt_at", 0.0) < 1800:
        return
    _STATE["last_prompt_at"] = now
    _STATE["last_error"] = "登录已过期：已自动打开登录窗口，请登录孚盟"
    start_login()


def _monitor_loop():
    time.sleep(10)
    while True:
        try:
            login = _STATE.get("login")
            if login and login.poll() is None:
                time.sleep(5)
                continue
            if _STATE["enabled"] and _STATE["mode"] in ("", "loop"):
                proc = _STATE["proc"]
                if proc and proc.poll() is not None:
                    _STATE["last_exit_at"] = time.time()
                    code = proc.returncode
                    tail = _tail(12)
                    if "登录已过期" in tail or "未登录" in tail:
                        _STATE["mode"] = ""
                        try:
                            LOGIN_OK.unlink(missing_ok=True)
                        except OSError:
                            pass
                        _prompt_login()
                    else:
                        _STATE["last_error"] = f"采集进程退出(code={code})"
                        time.sleep(30)
                        start(force=True)
                elif not proc and logged_in():
                    start(force=True)
        except Exception as exc:  # noqa: BLE001
            log.warning("邮件采集监控异常：%s", exc)
        time.sleep(30)


def init() -> None:
    """服务启动时调用：读取开关、清理孤儿进程、启动轮询与监控。"""
    _load_state()
    try:
        old = int(PID_FILE.read_text("utf-8").strip() or 0)
        if old and _pid_alive(old):
            _kill_tree(old)
    except (OSError, ValueError):
        pass
    if _STATE["monitor"] is None:
        _STATE["monitor"] = threading.Thread(target=_monitor_loop, name="mail-monitor", daemon=True)
        _STATE["monitor"].start()
    if _STATE["enabled"]:
        start(force=True)


def db_stats() -> dict:
    out = {"exists": FUMENG_MAIL_DB.exists(), "mails": 0, "mailboxes": 0,
           "latest": "", "last_run": 0, "body_pending": 0}
    if not out["exists"]:
        return out
    try:
        conn = sqlite3.connect(f"file:{FUMENG_MAIL_DB}?mode=ro", uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        try:
            out["mails"] = conn.execute("SELECT COUNT(*) c FROM mails").fetchone()["c"]
            out["mailboxes"] = conn.execute(
                "SELECT COUNT(DISTINCT lower(mailAddress)) c FROM mails "
                "WHERE mailAddress IS NOT NULL AND mailAddress<>''").fetchone()["c"]
            row = conn.execute("SELECT MAX(sentTime) m FROM mails").fetchone()
            ts = int(row["m"] or 0)
            if ts:
                out["latest"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts / 1000))
            row = conn.execute("SELECT MAX(lastRun) m FROM sync_state").fetchone()
            out["last_run"] = int(row["m"] or 0)
            out["body_pending"] = conn.execute(
                "SELECT COUNT(*) c FROM mails WHERE bodyFetchedAt IS NULL AND sentTime >= ?",
                (int((time.time() - 90 * 86400) * 1000),)).fetchone()["c"]
        finally:
            conn.close()
    except sqlite3.Error:
        pass
    return out


def status() -> dict:
    proc = _STATE["proc"]
    running = bool(proc and proc.poll() is None)
    pid = proc.pid if running else 0
    stats = db_stats()
    last_run = stats["last_run"]
    heartbeat = (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(last_run / 1000))
                 if last_run else "")
    return {
        "enabled": _STATE["enabled"],
        "running": running,
        "pid": pid,
        "mode": _STATE["mode"],
        "loggedIn": logged_in(),
        "loginRunning": bool(_STATE.get("login") and _STATE["login"].poll() is None),
        "startedAt": (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(_STATE["started_at"]))
                      if _STATE["started_at"] else ""),
        "lastBeat": heartbeat,
        "lastError": _STATE["last_error"],
        "db": stats,
        "log": _tail(20),
    }
