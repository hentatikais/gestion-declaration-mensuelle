@echo off
REM ─────────────────────────────────────────────────────────────────────────
REM build_installer.bat — Build PyInstaller et Inno Setup pour GestionDeclarations
REM ─────────────────────────────────────────────────────────────────────────
setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo.
echo ═══════════════════════════════════════════════════════
echo   GestionDeclarations — Build Complet (Installer)
echo ═══════════════════════════════════════════════════════
echo.

REM ── Check PyInstaller Output ────────────────────────────────────────────
if exist "dist\GestionDeclarations\GestionDeclarations.exe" (
    echo [INFO] PyInstaller semble avoir deja reussi.
    set /p REBUILD="Refaire la compilation PyInstaller ? (o/n, defaut=n) : "
    if /i "!REBUILD!"=="o" set DO_PYINSTALLER=1
) else (
    set DO_PYINSTALLER=1
)

REM ── 1. Dépendances ──────────────────────────────────────────────────────
if defined DO_PYINSTALLER (
    echo [1/3] Installation des dependances...
    python -m pip install -r requirements_qt.txt
    if errorlevel 1 (
        echo [ERREUR] Impossible d'installer les dependances.
        pause
        exit /b 1
    )

    REM ── 2. PyInstaller ──────────────────────────────────────────────────────
    echo [2/3] Compilation PyInstaller...
    python -m PyInstaller gestion_declarations.spec --clean --noconfirm
    if errorlevel 1 (
        echo.
        echo [ERREUR] La compilation PyInstaller a echoue.
        pause
        exit /b 1
    )
) else (
    echo [1/3] Installation des dependances... SKIPPED
    echo [2/3] Compilation PyInstaller... SKIPPED
)

REM ── 3. Inno Setup ───────────────────────────────────────────────────────
echo [3/3] Creation de l'installateur Inno Setup...

set "ISCC_PATH=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"

REM Verification simple sans bloc IF parent pour eviter les problemes de parentheses
dir "%ISCC_PATH%" >nul 2>&1
if errorlevel 1 (
    echo [ERREUR] Inno Setup (ISCC.exe) introuvable.
    echo Veuillez l'installer ou modifier le chemin dans ce script.
    pause
    exit /b 1
)

"%ISCC_PATH%" installer.iss
if errorlevel 1 (
    echo.
    echo [ERREUR] La creation de l'installateur a echoue.
    pause
    exit /b 1
)

echo.
echo ═══════════════════════════════════════════════════════
echo   BUILD TERMINE AVEC SUCCES !
echo   Dossier Dist :  dist\GestionDeclarations
echo   Installateur :  Output\GestionDeclarations_Setup.exe
echo ═══════════════════════════════════════════════════════
echo.

pause
