@echo off
REM ─────────────────────────────────────────────────────────────────────────
REM build_velopack.bat — Compile (--onedir) et génère le package Velopack
REM Produit dans Releases\ :
REM   - GestionDeclarations-win-Setup.exe
REM   - GestionDeclarations-<version>-full.nupkg (+ delta si historique présent)
REM   - releases.win.json
REM ─────────────────────────────────────────────────────────────────────────
setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo.
echo ===============================================================
echo   GestionDeclarations — Build & Package Velopack
echo ===============================================================
echo.

for /f "tokens=*" %%v in ('python -c "from constants import APP_VERSION; print(APP_VERSION)"') do set "APP_VER=%%v"
if "%APP_VER%"=="" set "APP_VER=0.9.2"
echo Version detectee : %APP_VER%

REM ── 1. Verification CLI Velopack (vpk) ───────────────────────────────────
where vpk >nul 2>&1
if errorlevel 1 (
    echo [INFO] CLI Velopack 'vpk' introuvable. Installation via dotnet tool...
    dotnet tool install -g vpk
    if errorlevel 1 (
        echo [ERREUR] Impossible d'installer vpk. Verifiez que le SDK .NET 8+ est installe.
        pause
        exit /b 1
    )
)

REM ── 2. Compilation PyInstaller (--onedir requis par Velopack) ───────────
echo.
echo [1/2] Compilation PyInstaller (--onedir)...
python -m PyInstaller gestion_declarations.spec --clean --noconfirm
if errorlevel 1 (
    echo [ERREUR] Echec de la compilation PyInstaller.
    pause
    exit /b 1
)

if not exist "dist\GestionDeclarations\GestionDeclarations.exe" (
    echo [ERREUR] Executable introuvable : dist\GestionDeclarations\GestionDeclarations.exe
    pause
    exit /b 1
)

REM ── 3. Packaging Velopack ────────────────────────────────────────────────
echo.
echo [2/2] Generation du package Velopack dans Releases\ ...
if not exist "Releases" mkdir "Releases"

vpk pack ^
    --packId GestionDeclarations ^
    --packVersion %APP_VER% ^
    --packDir dist\GestionDeclarations ^
    --mainExe GestionDeclarations.exe ^
    --packTitle "GestionDeclarations" ^
    --packAuthors "CinqEtoiles" ^
    --icon assets\icon.ico ^
    --outputDir Releases

if errorlevel 1 (
    echo [ERREUR] Echec de vpk pack.
    pause
    exit /b 1
)

echo.
echo ===============================================================
echo   BUILD VELOPACK TERMINE AVEC SUCCES !
echo   Dossier de sortie : Releases\
echo ===============================================================
dir /b Releases
echo.
pause
