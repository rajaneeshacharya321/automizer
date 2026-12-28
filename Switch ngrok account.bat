@echo off
cd /d "%~dp0pcbridge"
.venv\Scripts\python.exe switch_ngrok.py
pause
