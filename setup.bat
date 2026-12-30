@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ==================================================
echo   JARVIS Mark XIII - Automatic Project Setup
echo ==================================================
echo.

:: ১. Python চেক করা
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python পাওয়া যায়নি! আগে Python 3.10+ ইনস্টল করে PATH-এ যুক্ত করুন।
    pause
    exit /b 1
)

:: ২. প্রয়োজনীয় ফোল্ডারগুলো অটোমেটিক তৈরি করা
echo [1/4] Creating required folders...
if not exist "voice_cache" mkdir "voice_cache"
if not exist "models" mkdir "models"
if not exist "logs" mkdir "logs"

:: ৩. ভার্চুয়াল এনভায়রনমেন্ট তৈরি করা
echo [2/4] Setting up virtual environment (venv)...
if not exist "venv" (
    python -m venv venv
)

:: ৪. লাইব্রেরি ইনস্টল করা
echo [3/4] Installing dependencies from requirements.txt...
call venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt

:: ৫. .env ফাইল অটোমেটিক তৈরি করা
echo [4/4] Checking .env configuration...
if not exist ".env" (
    if exist ".env.example" (
        copy ".env.example" ".env" >nul
        echo [INFO] .env ফাইল তৈরি হয়েছে! নোটপ্যাডে .env খুলে আপনার OPENROUTER_API_KEY বসান।
    )
)

echo.
echo ==================================================
echo   Setup Complete!
echo   1. .env ফাইলে আপনার OPENROUTER_API_KEY বসান
echo   2. তারপর run.bat ডাবল-ক্লিক করে JARVIS চালু করুন!
echo ==================================================
echo   (প্রথমবার চালানোর সময় Whisper ও Wake-Word মডেল নিজেই ডাউনলোড হয়ে যাবে)
echo.
pause