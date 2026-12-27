"""KULON 商机系统守护进程（看门狗）。

uvicorn 自身没有自愈能力：进程一挂，8000 端口就消失，只能等人工重启。
本脚本是 uvicorn 的父进程，负责：

1. 拉起 uvicorn 子进程；子进程退出后自动重启（退避 3s → 60s，稳定 5 分钟后重置）
2. 子进程还活着但 /api/health 连续 3 次不通时，判定为假死，强杀后重启
3. 退出码、存活时长、重启原因写入 data/supervisor.log
4. uvicorn 的 stdout/stderr 追加写入 data/console.log（崩溃 traceback 就在这里）

启动方式：start-hidden.vbs（开机自启）/ start.bat 均改为先起本脚本。
"""
import logging
import os
import socket
import subprocess
import sys
import time
import urllib.request
from logging.handlers import RotatingFileHandler
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
HOST = "0.0.0.0"
PORT = 8000
HEALTH_URL = f"http://127.0.0.1:{PORT}/api/health"
CONSOLE_LOG = DATA_DIR / "console.log"
SUPERVISOR_LOG = DATA_DIR / "supervisor.log"
LOCK_FILE = DATA_DIR / "supervisor.lock"

BACKOFF = [3, 5, 10, 20, 30, 60]   # 连续崩溃时的重启间隔（秒）
STABLE_SECONDS = 300               # 存活超过该时长视为稳定，重置退避
HEALTH_INTERVAL = 60               # 健康检查间隔（秒）
HEALTH_GRACE = 90                  # 启动后多久才开始健康检查（秒）
HEALTH_MAX_FAILS = 3               # 连续失败几次判定假死

log = logging.getLogger("kulon.supervisor")


def _setup_logging() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    fh = RotatingFileHandler(SUPERVISOR_LOG, maxBytes=5 * 1024 * 1024,
                             backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    log.setLevel(logging.INFO)
    log.addHandler(fh)
    log.addHandler(sh)
    log.propagate = False


def _pid_alive(pid: int) -> bool:
    if not pid:
        return False
    try:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                             capture_output=True, text=True, timeout=10)
        return str(pid) in (out.stdout or "")
    except (OSError, subprocess.SubprocessError):
        return False


def _port_busy() -> bool:
    """8000 已被占用说明已有实例在跑，本进程不再重复启动。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(2)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def _acquire_lock() -> bool:
    try:
        old = int(LOCK_FILE.read_text("utf-8").strip() or 0)
        if old and old != os.getpid() and _pid_alive(old):
            return False
    except (OSError, ValueError):
        pass
    try:
        LOCK_FILE.write_text(str(os.getpid()), "utf-8")
    except OSError:
        pass
    return True


def _release_lock() -> None:
    try:
        if LOCK_FILE.exists() and LOCK_FILE.read_text("utf-8").strip() == str(os.getpid()):
            LOCK_FILE.unlink(missing_ok=True)
    except (OSError, ValueError):
        pass


def _rotate_console() -> None:
    try:
        if CONSOLE_LOG.exists() and CONSOLE_LOG.stat().st_size > 20 * 1024 * 1024:
            CONSOLE_LOG.replace(CONSOLE_LOG.with_suffix(".log.1"))
    except OSError:
        pass


def _spawn() -> subprocess.Popen:
    _rotate_console()
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    creation = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    out = open(CONSOLE_LOG, "a", encoding="utf-8", errors="replace")
    out.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} 启动 uvicorn =====\n")
    out.flush()
    return subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app",
         "--host", HOST, "--port", str(PORT)],
        cwd=str(BASE_DIR), env=env, stdout=out, stderr=subprocess.STDOUT,
        creationflags=creation,
    )


def _kill_tree(pid: int) -> None:
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                       capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        pass


def _healthy() -> bool:
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=5) as resp:
            return resp.status == 200
    except Exception:  # noqa: BLE001  连接失败/超时都算不健康
        return False


def main() -> int:
    _setup_logging()
    if not _acquire_lock():
        log.info("已有守护进程在运行，本进程退出")
        return 0
    if _port_busy():
        log.info("端口 %s 已被占用，判定服务已在运行，本进程退出", PORT)
        _release_lock()
        return 0

    log.info("守护进程启动：pid=%s，服务端口 %s", os.getpid(), PORT)
    delay_idx = 0
    child = None
    try:
        while True:
            child = _spawn()
            started = time.time()
            log.info("uvicorn 已启动：pid=%s", child.pid)

            fails = 0
            next_health = started + HEALTH_GRACE
            rc = None
            while True:
                rc = child.poll()
                if rc is not None:
                    break
                now = time.time()
                if now >= next_health:
                    if _healthy():
                        fails = 0
                    else:
                        fails += 1
                        log.warning("健康检查失败 %s/%s", fails, HEALTH_MAX_FAILS)
                        if fails >= HEALTH_MAX_FAILS:
                            log.error("连续 %s 次健康检查失败，判定假死，强制重启", fails)
                            _kill_tree(child.pid)
                            try:
                                child.wait(timeout=15)
                            except subprocess.TimeoutExpired:
                                pass
                            rc = "假死"
                            break
                    next_health = now + HEALTH_INTERVAL
                time.sleep(2)

            uptime = time.time() - started
            log.warning("uvicorn 已退出：rc=%s，存活 %.0f 秒", rc, uptime)
            if uptime >= STABLE_SECONDS:
                delay_idx = 0
            wait = BACKOFF[min(delay_idx, len(BACKOFF) - 1)]
            delay_idx += 1
            log.info("%s 秒后重启服务", wait)
            time.sleep(wait)
    except KeyboardInterrupt:
        log.info("收到中断信号，停止服务")
    finally:
        if child is not None and child.poll() is None:
            _kill_tree(child.pid)
        _release_lock()
    return 0


if __name__ == "__main__":
    sys.exit(main())
