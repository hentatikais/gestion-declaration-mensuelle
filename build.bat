@echo off
REM ─────────────────────────────────────────────────────────────────────────
REM build.bat — Build PyInstaller de GestionDeclarations
REM Usage : double-clic ou  build.bat [--debug]
REM ─────────────────────────────────────────────────────────────────────────

setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo.
echo ═══════════════════════════════════════════════════════
echo   GestionDeclarations — Build PyInstaller
echo ═══════════════════════════════════════════════════════
echo.

REM ── Vérification Python ─────────────────────────────────────────────────
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERREUR] Python introuvable dans le PATH.
    pause
    exit /b 1
)
for /f "tokens=*" %%i in ('python --version 2^>^&1') do echo Python : %%i

REM ── Vérification PyInstaller ─────────────────────────────────────────────
python -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
    echo [INFO] Installation de PyInstaller...
    pip install pyinstaller
)

REM ── Vérification PySide6 ────────────────────────────────────────────────
python -c "import PySide6" >nul 2>&1
if errorlevel 1 (
    echo [INFO] Installation de PySide6...
    pip install PySide6
)

REM ── Nettoyage build précédent ────────────────────────────────────────────
echo [1/4] Nettoyage...
if exist "dist\GestionDeclarations" (
    rmdir /s /q "dist\GestionDeclarations"
)
if exist "build\GestionDeclarations" (
    rmdir /s /q "build\GestionDeclarations"
)

REM ── Création dossier hooks custom (si absent) ────────────────────────────
if not exist "_pyinstaller_hooks" mkdir "_pyinstaller_hooks"

REM ── Test rapide avant build ──────────────────────────────────────────────
echo [2/4] Test syntaxe...
python -c "import ast; [ast.parse(open(f, encoding='utf-8').read()) for f in ['startup_fix_qt.py','app_qt.py','compat_bridge.py','base_dialog_qt.py']]"
if errorlevel 1 (
    echo [ERREUR] Erreur de syntaxe detectee. Build annule.
    pause
    exit /b 1
)
echo        OK

REM ── Build ────────────────────────────────────────────────────────────────
echo [3/4] Build PyInstaller...
if "%1"=="--debug" (
    python -m PyInstaller gestion_declarations.spec --clean --log-level=DEBUG
) else (
    python -m PyInstaller gestion_declarations.spec --clean --log-level=WARN
)

if errorlevel 1 (
    echo.
    echo [ERREUR] Le build a echoue. Consultez les logs ci-dessus.
    pause
    exit /b 1
)

REM ── Vérification du résultat ─────────────────────────────────────────────
echo [4/4] Verification...
if not exist "dist\GestionDeclarations\GestionDeclarations.exe" (
    echo [ERREUR] L'executable n'a pas ete genere.
    pause
    exit /b 1
)

REM ── Taille du build ──────────────────────────────────────────────────────
for /f "tokens=3" %%a in ('dir /s "dist\GestionDeclarations" ^| findstr "File(s)"') do (
    set SIZE=%%a
)
echo.
echo ═══════════════════════════════════════════════════════
echo   Build REUSSI !
echo   Executable : dist\GestionDeclarations\GestionDeclarations.exe
echo ═══════════════════════════════════════════════════════
echo.

REM ── Ouvrir le dossier dist ───────────────────────────────────────────────
set /p OPEN="Ouvrir le dossier dist ? (o/n) : "
if /i "!OPEN!"=="o" explorer "dist\GestionDeclarations"

endlocal
pause
