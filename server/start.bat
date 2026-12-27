@echo off
title KULON Opportunity Server
cd /d "%~dp0"
"%~dp0..\.venv\Scripts\python.exe" supervisor.py
pause
