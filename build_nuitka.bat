@echo off
REM ─────────────────────────────────────────────────────────────────────────
REM build_nuitka.bat — Compilation GestionDeclarations avec Nuitka
REM ─────────────────────────────────────────────────────────────────────────

setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo.
echo ═══════════════════════════════════════════════════════
echo   GestionDeclarations — Build Nuitka (Standalone)
echo ═══════════════════════════════════════════════════════
echo.

REM ── Vérification Python ──────────────────────────────────────────────────
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERREUR] Python introuvable. Assurez-vous qu'il est dans le PATH.
    pause
    exit /b 1
)
for /f "tokens=*" %%i in ('python --version 2^>^&1') do echo Python : %%i

REM ── Vérification Nuitka ──────────────────────────────────────────────────
python -m nuitka --version >nul 2>&1
if errorlevel 1 (
    echo [INFO] Installation de Nuitka...
    pip install nuitka
)
for /f "tokens=*" %%i in ('python -m nuitka --version 2^>^&1') do echo Nuitka : %%i

REM ── Vérification dépendances critiques ───────────────────────────────────
echo.
echo [0/6] Vérification des dépendances...
python -c "import PySide6, sqlalchemy, pgserver, psycopg2, pandas, openpyxl, reportlab, pypdf" >nul 2>&1
if errorlevel 1 (
    echo [ERREUR] Dépendances manquantes. Lancez : pip install -r requirements_qt.txt
    pause
    exit /b 1
)
python -c "import bcrypt" >nul 2>&1
if errorlevel 1 (
    echo [AVERTISSEMENT] bcrypt non installe - les mots de passe utiliseront SHA-256
    echo Pour installer : pip install bcrypt
)
echo        OK

REM ── Dossiers de sortie ───────────────────────────────────────────────────
set OUTPUT_DIR=dist_nuitka
set MAIN_FILE=startup_fix_qt.py
set EXE_NAME=GestionDeclarations

REM ── Nettoyage ────────────────────────────────────────────────────────────
echo [1/6] Nettoyage des anciens builds...
if exist "%OUTPUT_DIR%" rmdir /s /q "%OUTPUT_DIR%"
mkdir "%OUTPUT_DIR%"

REM ── Test syntaxe rapide ───────────────────────────────────────────────────
echo [2/6] Vérification syntaxe...
python -c "import ast,os;[ast.parse(open(f,encoding='utf-8').read()) for f in ['startup_fix_qt.py','app_qt.py','models.py','database_pg.py','login_users_qt.py']]"
if errorlevel 1 (
    echo [ERREUR] Erreur de syntaxe. Build annulé.
    pause
    exit /b 1
)
echo        OK

REM ── Compilation Nuitka ───────────────────────────────────────────────────
echo [3/6] Compilation Nuitka (peut prendre plusieurs minutes)...
echo.

python -m nuitka ^
    --standalone ^
    --assume-yes-for-downloads ^
    --enable-plugin=pyside6 ^
    --windows-console-mode=disable ^
    --windows-icon-from-ico=assets/icon.ico ^
    --windows-file-version=0.9.1.0 ^
    --windows-product-version=0.9.1.0 ^
    --windows-product-name="GestionDeclarations" ^
    --include-package=sqlalchemy.dialects.postgresql ^
    --include-package=sqlalchemy.dialects.sqlite ^
    --include-package=pgserver ^
    --include-package=psycopg2 ^
    --include-package=tabs_qt ^
    --nofollow-import-to=pandas.tests ^
    --nofollow-import-to=sqlalchemy.testing ^
    --nofollow-import-to=pytest ^
    --nofollow-import-to=unittest ^
    --nofollow-import-to=tkinter ^
    --include-module=models ^
    --include-module=database_pg ^
    --include-module=app_qt ^
    --include-module=startup_fix_qt ^
    --include-module=compat_bridge ^
    --include-module=base_dialog_qt ^
    --include-module=login_users_qt ^
    --include-module=theme_qt ^
    --include-module=msgbox_qt ^
    --include-module=constants ^
    --include-module=config_manager ^
    --include-module=i18n ^
    --include-module=performance_qt ^
    --include-module=workflow_dialogs_qt ^
    --include-module=export_reports_qt ^
    --include-module=export_tej ^
    --include-module=import_tej_qt ^
    --include-module=pdf_generator ^
    --include-module=export_pdf ^
    --include-module=dec_employeur_pdf ^
    --include-module=retenues_etat_pdf ^
    --include-module=retenues_etat_dialog_qt ^
    --include-module=import_excel ^
    --include-module=tiers_dialogs_qt ^
    --include-module=tiers_factures_widget_qt ^
    --include-module=achat_facture_dialog_qt ^
    --include-module=vente_facture_dialog_qt ^
    --include-module=contrats_location_dialog_qt ^
    --include-module=marge_detail_dialog_qt ^
    --include-module=factures_sans_tiers_dialog_qt ^
    --include-module=echeances_fiscales_dialog_qt ^
    --include-module=etat_resultat_dialog_qt ^
    --include-module=immobilisations_dialog_qt ^
    --include-module=charges_diverses_dialog_qt ^
    --include-module=irpp_is_acomptes_dialog_qt ^
    --include-module=paie_dialog_qt ^
    --include-module=dashboard_annuel_dialog_qt ^
    --include-module=recherche_globale_dialog_qt ^
    --include-module=societe_backup_manager ^
    --include-module=calculatrice_qt ^
    --include-module=db_setup_qt ^
    --include-module=pdf_coords_editor_qt ^
    --include-module=beneficiaires_qt ^
    --include-module=settings_qt ^
    --include-module=logs_about_qt ^
    --include-module=users_management_qt ^
    --include-module=utils_fiscal ^
    --include-module=utils_math ^
    --noinclude-pytest-mode=nofollow ^
    --include-data-dir=assets=assets ^
    --include-data-dir=locales=locales ^
    --include-data-dir=tabs_qt=tabs_qt ^
    --include-data-dir=templates=templates ^
    --include-data-dir=resources=resources ^
    --include-data-files=qt.conf=qt.conf ^
    --include-data-files=GUIDE_UTILISATION.md=GUIDE_UTILISATION.md ^
    --output-dir="%OUTPUT_DIR%" ^
    --output-filename="%EXE_NAME%" ^
    "%MAIN_FILE%"

if errorlevel 1 (
    echo.
    echo [ERREUR] La compilation Nuitka a echoue.
    pause
    exit /b 1
)

REM ── Post-traitement : bcrypt DLL ─────────────────────────────────────────
echo.
echo [4/6] Vérification bcrypt...
python -c "import bcrypt; print(bcrypt.__file__)" >nul 2>&1
if not errorlevel 1 (
    echo        bcrypt détecté - inclus automatiquement via --follow-imports
) else (
    echo        bcrypt absent - SHA-256 sera utilisé en fallback
)

REM ── Post-traitement : PostgreSQL (pginstall) ─────────────────────────────
echo [5/6] Extraction des binaires PostgreSQL embarqués...

for /f "delims=" %%i in ('python -c "import pgserver,os;print(os.path.join(os.path.dirname(pgserver.__file__),'pginstall'))"') do set PG_INSTALL_SRC=%%i

if not exist "!PG_INSTALL_SRC!" (
    echo [ERREUR] Dossier pginstall introuvable dans !PG_INSTALL_SRC!
    pause
    exit /b 1
)

REM ── Normaliser le dossier .dist pour installer.iss ───────────────────────
set DIST_DIR=%OUTPUT_DIR%\%EXE_NAME%.dist
if exist "%OUTPUT_DIR%\startup_fix_qt.dist" (
    if exist "%DIST_DIR%" rmdir /s /q "%DIST_DIR%"
    ren "%OUTPUT_DIR%\startup_fix_qt.dist" "%EXE_NAME%.dist"
)
if not exist "%DIST_DIR%" (
    echo [ERREUR] Dossier de sortie Nuitka introuvable : %DIST_DIR%
    pause
    exit /b 1
)

REM Copier pginstall dans le dossier standalone (attendu par database_pg.py et installer.iss)
mkdir "%DIST_DIR%\pgserver\pginstall" 2>nul
xcopy /E /I /Y "!PG_INSTALL_SRC!" "%DIST_DIR%\pgserver\pginstall" >nul
echo        pginstall copié vers %DIST_DIR%\pgserver\pginstall

REM ── Finalisation ─────────────────────────────────────────────────────────
echo [6/6] Finalisation...
echo.
echo ═══════════════════════════════════════════════════════
echo   Build REUSSI !
echo   Dossier    : %DIST_DIR%\
echo   Executable : %DIST_DIR%\%EXE_NAME%.exe
echo   PostgreSQL : %DIST_DIR%\pgserver\pginstall\
echo.
echo   Prêt pour Inno Setup : ISCC.exe installer.iss
echo ═══════════════════════════════════════════════════════
echo.

set /p OPEN="Ouvrir le dossier de sortie ? (o/n) : "
if /i "!OPEN!"=="o" explorer "%OUTPUT_DIR%"

endlocal
pause
