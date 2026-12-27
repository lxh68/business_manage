#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
孚盟登录助手 v2（真实 Chrome，零自动化特征）
============================================
原理：不再用自动化框架打开登录页（Playwright 的浏览器特征会被腾讯验证码
识别为机器人，导致"人工验证失败"）。本脚本直接启动你电脑上**真实的 Chrome**
（带独立配置目录），你在里面正常登录（该滑验证码就滑），关掉窗口即完成。
登录态保存在 fm_login_profile/，之后同步程序无头复用，不触发验证码。

用法
----
1. 编辑 credentials.json（本脚本仅用它读取 profile 目录名，不再自动填密码）
2. 运行： python fumeng_login.py
3. 在弹出的真实 Chrome 里登录孚盟，然后关闭该窗口
4. 脚本自动验证登录态并提示下一步
"""

import json
import subprocess
import sys
from pathlib import Path

CFG = "credentials.json"

CHROME_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    str(Path.home() / "AppData/Local/Google/Chrome/Application/chrome.exe"),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def find_browser():
    for p in CHROME_CANDIDATES:
        if Path(p).exists():
            return p
    return None


def main():
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    cfg = json.loads(Path(CFG).read_text(encoding="utf-8"))
    profile = cfg.get("profile", "fm_login_profile")
    home = cfg.get("url", "https://www.fumamx.com/")
    browser = find_browser()
    if not browser:
        raise SystemExit("未找到 Chrome/Edge，请安装后再运行")

    print(f"浏览器: {browser}")
    print(f"配置目录: {profile}/  （登录态保存在这里，同步程序会复用）")
    print("正在打开真实 Chrome 窗口 ...")
    print(">>> 在窗口里正常登录孚盟（验证码该滑就滑），登录成功后关闭窗口 <<<\n")

    proc = subprocess.Popen([browser, f"--user-data-dir={Path(profile).resolve()}",
                             "--no-first-run", "--no-default-browser-check", home])
    proc.wait()  # 等用户关闭窗口

    # 关窗后用无头模式快速验证登录态
    print("\n窗口已关闭，验证登录态 ...")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(profile, channel="chrome", headless=True)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(home, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(6000)
        auth = page.evaluate("localStorage.getItem('auth')")
        company = page.evaluate("localStorage.getItem('company')")
        ctx.close()

    if auth and company:
        Path("login_ok.json").write_text(
            json.dumps({"at": int(__import__("time").time())}), encoding="utf-8")
        print("✅ 登录态有效！之后运行同步（全自动，无需再复制 cURL）：")
        print("   python fumeng_sync.py --sync --loop 600 --browser")
        print("\n令牌过期时（程序会提示）：重新运行 python fumeng_login.py 即可")
    else:
        try:
            Path("login_ok.json").unlink()
        except OSError:
            pass
        print("❌ 未检测到登录态。可能未登录成功，请重新运行本脚本再登录一次。")


if __name__ == "__main__":
    main()
