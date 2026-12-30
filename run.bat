@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist "venv\Scripts\python.exe" (
    echo [INFO] প্রথমবার রান করছেন—অটোমেটিক সেটআপ শুরু হচ্ছে...
    call setup.bat
)

if not exist "voice_cache" mkdir "voice_cache"
if not exist "models" mkdir "models"
if not exist "logs" mkdir "logs"

call venv\Scripts\activate.bat
python jarvis_hud.py
pause