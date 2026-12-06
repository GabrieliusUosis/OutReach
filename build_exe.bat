@echo off
setlocal
cd /d "%~dp0"

echo ==================================================
echo   Building standalone OutReach.exe (PyInstaller)
echo ==================================================
echo.

REM Prefer Python 3.12 / 3.13 (best PyInstaller wheel compatibility), fallback to default python
set "PY_CMD="
py -3.12 --version >nul 2>&1 && set "PY_CMD=py -3.12"
if not defined PY_CMD (
    py -3.13 --version >nul 2>&1 && set "PY_CMD=py -3.13"
)
if not defined PY_CMD (
    python --version >nul 2>&1 && set "PY_CMD=python"
)
if not defined PY_CMD (
    echo [ERR] Python not found. Install Python 3.12+ from https://www.python.org/downloads/
    pause
    exit /b 1
)

echo Using: %PY_CMD%
%PY_CMD% --version

%PY_CMD% -c "import PyInstaller" >nul 2>&1
if errorlevel 1 (
    echo Installing PyInstaller...
    %PY_CMD% -m pip install --upgrade pyinstaller
    if errorlevel 1 (
        echo [ERR] Failed to install PyInstaller.
        pause
        exit /b 1
    )
)

echo.
echo Building dist\OutReach.exe (your private .env, recruiters.csv, and PDFs are NOT bundled)...
%PY_CMD% -m PyInstaller --clean --noconfirm OutReach.spec
if errorlevel 1 (
    echo.
    echo [ERR] PyInstaller build failed.
    pause
    exit /b 1
)

echo.
echo [OK] Build complete: "%~dp0dist\OutReach.exe"
echo      You can copy OutReach.exe into any empty folder and double-click it!
pause
