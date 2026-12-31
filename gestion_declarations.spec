# gestion_declarations.spec
# ─────────────────────────────────────────────────────────────────────────────
# PyInstaller spec pour GestionDeclarations (PySide6 + PostgreSQL embarqué)
# Build :  pyinstaller gestion_declarations.spec
# ─────────────────────────────────────────────────────────────────────────────

import sys
import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

# ── Chemins ──────────────────────────────────────────────────────────────────
PROJECT = Path(SPECPATH)          # dossier du .spec = dossier du projet

# ── Données à embarquer ───────────────────────────────────────────────────────
datas = []

# Fichiers de config / ressources du projet
for pattern in ['*.json', '*.cfg', '*.ini', '*.toml']:
    for f in PROJECT.glob(pattern):
        datas.append((str(f), '.'))

# Icône (si elle existe)
icon_path = PROJECT / 'assets' / 'icon.ico'
icon_arg  = str(icon_path) if icon_path.exists() else None

# pgserver : binaires PostgreSQL embarqués
try:
    import pgserver
    pg_pkg = Path(pgserver.__file__).parent
    datas += collect_data_files('pgserver', includes=['**/*'])
except ImportError:
    pass

# Fonts / assets / locales (traductions AR & EN)
for folder in ['assets', 'fonts', 'resources', 'locales']:
    p = PROJECT / folder
    if p.exists():
        datas.append((str(p), folder))

# Guide d'utilisation intégré (F1) & qt.conf
for extra_file in ['GUIDE_UTILISATION.md', 'qt.conf']:
    ef = PROJECT / extra_file
    if ef.exists():
        datas.append((str(ef), '.'))

# Templates PDF
templates = PROJECT / 'templates'
if templates.exists():
    datas.append((str(templates), 'templates'))

# Dossier tabs_qt (modules Python)
tabs_qt = PROJECT / 'tabs_qt'
if tabs_qt.exists():
    datas.append((str(tabs_qt), 'tabs_qt'))

# Dossier dialogs_qt
dialogs_qt = PROJECT / 'dialogs_qt'
if dialogs_qt.exists():
    datas.append((str(dialogs_qt), 'dialogs_qt'))

# ── Imports cachés ────────────────────────────────────────────────────────────
hiddenimports = [
    # PySide6
    'PySide6.QtCore',
    'PySide6.QtGui',
    'PySide6.QtWidgets',
    'PySide6.QtNetwork',
    'PySide6.QtSql',
    'PySide6.QtPrintSupport',

    # SQLAlchemy + PostgreSQL
    'sqlalchemy',
    'sqlalchemy.dialects.postgresql',
    'sqlalchemy.dialects.sqlite',
    'sqlalchemy.orm',
    'sqlalchemy.ext.declarative',
    'psycopg2',

    # pgserver
    'pgserver',

    # Données
    'pandas',
    'openpyxl',
    'openpyxl.styles',
    'openpyxl.utils',

    # PDF
    'reportlab',
    'reportlab.pdfgen',
    'reportlab.pdfbase',
    'reportlab.pdfbase.ttfonts',
    'reportlab.lib',
    'reportlab.lib.colors',
    'reportlab.lib.pagesizes',
    'reportlab.platypus',
    'pypdf',

    # Projet
    'bcrypt',
    'cryptography',
    'cryptography.fernet',
    'models',
    'database_pg',
    'compat_bridge',
    'base_dialog_qt',
    'app_qt',
    'constants',
    'config_manager',
    'login_users_qt',
    'workflow_dialogs_qt',
    'tiers_dialogs_qt',
    'tiers_factures_widget_qt',
    'achat_facture_dialog_qt',
    'vente_facture_dialog_qt',
    'contrats_location_dialog_qt',
    'marge_detail_dialog_qt',
    'factures_sans_tiers_dialog_qt',
    'echeances_fiscales_dialog_qt',
    'etat_resultat_dialog_qt',
    'immobilisations_dialog_qt',
    'charges_diverses_dialog_qt',
    'irpp_is_acomptes_dialog_qt',
    'paie_engine',
    'paie_dialog_qt',
    'paie_pdf_qt',
    'import_paie_excel',
    'grilles_salaires_dialog_qt',
    'conges_absences_dialog_qt',
    'cnss_trimestrielle_dialog_qt',
    'documents_salaries_pdf',
    'dec_employeur_pdf',
    'retenues_etat_dialog_qt',
    'retenues_etat_pdf',
    'dashboard_annuel_dialog_qt',
    'cloture_annuelle_dialog_qt',
    'recherche_globale_dialog_qt',
    'export_tej',
    'tej_dashboard_dialog_qt',
    'tej_loyers_dialog_qt',
    'import_tej_qt',
    'import_factures_simple_qt',
    'societe_backup_manager',
    'settings_qt',
    'logs_about_qt',
    'users_management_qt',
    'permissions_manager',
    'audit_journal',
    'audit_journal_dialog_qt',
    'feedback_dialog_qt',
    'tunisia_municipalities',
    'modules.cheque_printer',
    'updater_qt',
    'pg_service_manager',
    'db_setup_qt',
    'db_connection_dialog_qt',
    'affectation_rs_tiers_dialog_qt',
    'reglement_groupe_dialog_qt',
    'utils_fiscal',
    'utils_math',
    'ui_studio_manager',
    'ui_studio_dialog_qt',
    'i18n',
    'module_launchers_qt',
    'packs_manager',
    'commercial_engine',
    'commercial_pdf_qt',
    'commercial_dialog_qt',
    'commercial_avance_engine',
    'commercial_avance_dialogs_qt',
    'stock_production_engine',
    'numerotation_engine',
    'tarifs_promotions_engine',
    'remise_banque_engine',
    'caisse_liquidite_engine',
    'pos_offline_manager',
    'pos_caisse_dialog_qt',
    'depots_caisses_dialogs_qt',
    'document_scanner_qt',
    'comptabilite_engine',
    'comptabilite_pdf_qt',
    'comptabilite_dialog_qt',
    'compta_avance_engine',
    'compta_avance_dialogs_qt',
    'paie_avance_engine',
    'paie_avance_dialogs_qt',
    'sage100_finitions_engine',
    'sage100_finitions_dialogs_qt',
    'create_module_shortcuts',

    # tabs_qt
    'tabs_qt.societes_tab_qt',
    'tabs_qt.retenue_source_tab_qt',
    'tabs_qt.tfp_foprolos_tab_qt',
    'tabs_qt.droit_conso_tab_qt',
    'tabs_qt.tva_tab_qt',
    'tabs_qt.autres_taxes_tab_qt',
    'tabs_qt.factures_tab_qt',
    'tabs_qt.recap_tab_qt',
    'tabs_qt.taxes_municipales_tab_qt',
    'tabs_qt.workflow_bar_qt',

    # Divers stdlib
    'email',
    'email.mime',
    'email.mime.text',
    'json',
    'logging',
    'logging.handlers',
    'pathlib',
    'contextlib',
    'enum',
]

# Sous-modules complets
hiddenimports += collect_submodules('sqlalchemy')
hiddenimports += collect_submodules('pgserver')
hiddenimports += collect_submodules('openpyxl')
hiddenimports += collect_submodules('reportlab')
try:
    hiddenimports += collect_submodules('bcrypt')
except Exception:
    pass
try:
    import velopack  # noqa: F401
    hiddenimports += collect_submodules('velopack')
    datas += collect_data_files('velopack', includes=['**/*'])
except Exception:
    pass

# ── Exclusions (réduire la taille) ────────────────────────────────────────────
excludes = [
    'tkinter',
    'ttkbootstrap',
    '_tkinter',
    'matplotlib',
    'scipy',
    # numpy retiré des excludes — pandas l'utilise
    'IPython',
    'jupyter',
    'notebook',
    'pytest',
    'PyQt5',
    'PyQt6',
    'wx',
    'gi',
]

# ── Analysis ──────────────────────────────────────────────────────────────────
a = Analysis(
    [str(PROJECT / 'startup_fix_qt.py')],
    pathex=[str(PROJECT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[str(PROJECT / '_pyinstaller_hooks')],  # hooks custom si besoin
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=None,
    noarchive=False,
)

# ── PYZ ───────────────────────────────────────────────────────────────────────
pyz = PYZ(a.pure, a.zipped_data, cipher=None)

# ── EXE ───────────────────────────────────────────────────────────────────────
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,    # COLLECT mode = dossier (plus stable que onefile, requis par Velopack)
    name='GestionDeclarations',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,                # Désactivé pour stabilité (évite 0xc0000005)
    upx_exclude=[],
    console=False,            # Pas de fenêtre console en production
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon_arg,
    version=str(PROJECT / 'version_info.txt') if (PROJECT / 'version_info.txt').exists() else None,
)

# ── COLLECT ───────────────────────────────────────────────────────────────────
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,                # Désactivé pour stabilité (évite 0xc0000005)
    name='GestionDeclarations',
)
