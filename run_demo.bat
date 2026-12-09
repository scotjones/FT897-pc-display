@echo off
cd /d "%~dp0"
py ft897_display.py --demo
if errorlevel 1 pause
