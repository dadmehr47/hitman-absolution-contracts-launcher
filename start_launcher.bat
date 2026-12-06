@echo off
cd /d "%~dp0"
pip install pillow --quiet
python launcher.py
pause
