@echo off
cd /d "%~dp0"
title Link Start Fishing Macro - Launching...

:: Check if Python is installed
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not installed or not added to PATH.
    echo Please install Python 3.10+ from https://www.python.org/downloads/ and check "Add Python to PATH".
    pause
    exit /b 1
)

:: Auto-create config.json from config.example.json on first run
if not exist "config.json" (
    if exist "config.example.json" (
        copy /y "config.example.json" "config.json" >nul
        echo [INFO] Created default config.json from config.example.json
    )
)

:: Auto-create virtual environment and install dependencies on first run
if not exist ".venv\Scripts\python.exe" (
    echo [SETUP] First-time setup: creating virtual environment and installing dependencies...
    python -m venv .venv
    ".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
    ".venv\Scripts\pip.exe" install -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] Failed to install dependencies.
        pause
        exit /b 1
    )
)

:: Launch the macro
".venv\Scripts\python.exe" main.py
if errorlevel 1 (
    echo.
    echo [ERROR] Macro exited with an error.
    pause
)
