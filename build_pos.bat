@echo off
REM Build allégé dédié aux terminaux Caisse Tactile (GestionERP_POS.exe)
REM Sans PostgreSQL embarqué (pgserver) — mode client réseau + cache SQLite hors-ligne
echo =====================================================================
echo   Build GestionERP_POS.exe (Terminal Caisse Tactile Allege)
echo =====================================================================
pyinstaller --clean --noconfirm gestion_erp_pos.spec
if %ERRORLEVEL% NEQ 0 (
    echo [ERREUR] Echec de la compilation GestionERP_POS.exe
    exit /b 1
)
echo [OK] Build termine : dist\GestionERP_POS\GestionERP_POS.exe
