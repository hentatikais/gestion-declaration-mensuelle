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

# Fonts / assets
for folder in ['assets', 'fonts', 'resources']:
    p = PROJECT / folder
    if p.exists():
        datas.append((str(p), folder))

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
    'achat_facture_dialog_qt',
    'vente_facture_dialog_qt',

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
    exclude_binaries=True,    # COLLECT mode = dossier (plus stable que onefile)
    name='GestionDeclarations_v5',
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
    name='GestionDeclarations_v5',
)
