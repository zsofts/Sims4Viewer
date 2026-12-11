@echo off
title Sims 4 Viewer - Build Public Portable

echo ============================================
echo   Sims 4 Viewer - PUBLIC Portable Build
echo ============================================
echo.

:: Step 1: Switch Edition to Public
echo [1/3] Setting project edition to PUBLIC...
node scripts/set-edition.js public portable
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

:: Step 3: Build Electron Portable (ZIP)
echo [3/3] Building Electron Portable ZIP (Public)...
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
call npx electron-builder build --win zip --x64
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo [ERROR] Electron Builder (zip) failed!
    pause
    exit /b 1
)

echo.
echo ============================================
echo   PUBLIC PORTABLE BUILD COMPLETE!
echo   Output: dist\Sims 4 Viewer-*-public-portable.zip
echo ============================================
echo.
pause
