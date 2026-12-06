@echo off
setlocal
cd /d "%~dp0"
python fpc-arm\build_demo.py
exit /b %errorlevel%
