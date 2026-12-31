# -*- mode: python ; coding: utf-8 -*-
# gestion_erp_pos.spec — Build PyInstaller ALLÉGÉ dédié aux terminaux de Caisse Tactile (POS)
# Exclut pgserver (PostgreSQL embarqué), pandas, openpyxl, TEJ, fiscalité, comptabilité & paie.
# Build : pyinstaller --clean --noconfirm gestion_erp_pos.spec

from pathlib import Path

PROJECT = Path(SPECPATH)
icon_path = PROJECT / "assets" / "icon.ico"
icon_arg = str(icon_path) if icon_path.exists() else None

datas = []
for folder in ("assets", "fonts", "locales"):
    p = PROJECT / folder
    if p.exists():
        datas.append((str(p), folder))
if (PROJECT / "qt.conf").exists():
    datas.append((str(PROJECT / "qt.conf"), "."))

hiddenimports = [
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "PySide6.QtNetwork",
    "sqlalchemy",
    "sqlalchemy.dialects.postgresql",
    "sqlalchemy.dialects.sqlite",
    "psycopg2",
    "bcrypt",
    "cryptography.fernet",
    "reportlab.pdfgen",
    "reportlab.platypus",
    "models",
    "database_pg",
    "config_manager",
    "compat_bridge",
    "permissions_manager",
    "login_users_qt",
    "pos_offline_manager",
    "pos_caisse_dialog_qt",
    "caisse_liquidite_engine",
    "commercial_engine",
    "numerotation_engine",
    "tarifs_promotions_engine",
    "stock_production_engine",
    "theme_qt",
    "msgbox_qt",
]

excludes = [
    "pgserver",
    "pandas",
    "numpy",
    "scipy",
    "matplotlib",
    "openpyxl",
    "tkinter",
    "pytest",
    "export_tej",
    "comptabilite_engine",
    "comptabilite_dialog_qt",
    "compta_avance_engine",
    "compta_avance_dialogs_qt",
    "paie_engine",
    "paie_dialog_qt",
    "paie_avance_engine",
    "paie_avance_dialogs_qt",
    "recouvrement_engine",
    "recouvrement_dialog_qt",
]

a = Analysis(
    ["pos_standalone_main.py"],
    pathex=[str(PROJECT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="GestionERP_POS",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    icon=icon_arg,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    name="GestionERP_POS",
)
