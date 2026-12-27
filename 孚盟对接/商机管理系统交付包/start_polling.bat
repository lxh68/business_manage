@echo off
chcp 65001 >nul
cd /d %~dp0
echo ============================================
echo  孚盟邮件轮询同步（每 600 秒一轮）
echo  令牌过期时会提示，届时先运行:
echo    python fumeng_login.py
echo  然后重新启动本脚本
echo ============================================
python fumeng_sync.py --sync --loop 600 --browser --folders 0,1,2 --export --out outbox
pause
