@echo off
title Sims 4 Viewer - Build Public NSIS Installer

echo ============================================
echo   Sims 4 Viewer - PUBLIC NSIS Installer Build
echo ============================================
echo.

:: Step 1: Switch Edition to Public
echo [1/3] Setting project edition to PUBLIC...
node scripts/set-edition.js public nsis
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Failed to set edition to public!
    pause
    exit /b 1
)
echo.

:: Step 2: Build SIMS4VIEWERZS.exe via PyInstaller
echo [2/3] Building SIMS4VIEWERZS.exe via scripts/build-server.js...
node scripts/build-server.js
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo [ERROR] Server build failed!
    pause
    exit /b 1
)

if not exist "SIMS4VIEWERZS\SIMS4VIEWERZS.exe" (
    echo.
    echo [ERROR] SIMS4VIEWERZS\SIMS4VIEWERZS.exe not found after PyInstaller!
    pause
    exit /b 1
)
echo [OK] SIMS4VIEWERZS\SIMS4VIEWERZS.exe built successfully.
echo.

:: Step 3: Build Electron NSIS Installer
echo [3/3] Building Electron NSIS Installer (Public)...
set "NEED_NPM_INSTALL=0"
if not exist "node_modules\electron" set "NEED_NPM_INSTALL=1"
if not exist "node_modules\font-list" set "NEED_NPM_INSTALL=1"
if "%NEED_NPM_INSTALL%"=="1" (
    echo [INFO] Installing Node.js dependencies via npm install...
    call npm install
    if %ERRORLEVEL% NEQ 0 (
        echo.
        echo [ERROR] npm install failed!
        pause
        exit /b 1
    )
)
call npx electron-builder build --win nsis --x64
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo [ERROR] Electron Builder (nsis) failed!
    pause
    exit /b 1
)

echo.
echo ============================================
echo   PUBLIC NSIS BUILD COMPLETE!
echo   Output: dist\Sims 4 Viewer Setup *-public.exe
echo ============================================
echo.
pause
