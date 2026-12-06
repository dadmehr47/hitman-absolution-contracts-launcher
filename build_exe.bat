@echo off
cd /d "%~dp0"
pip install pyinstaller pillow
pyinstaller --onefile --windowed --name Hitman.Absolution.Contracts --icon icon.ico --add-data "metadata.json;." --add-data "background.jpg;." --add-data "leaderboard_bg.jpg;." --add-data "icon.ico;." launcher.py
echo.
echo Done. Your program is dist\Hitman.Absolution.Contracts.exe
pause
