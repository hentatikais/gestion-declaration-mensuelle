# -*- coding: utf-8 -*-
"""
build_all_versions.py — Compile GestionDeclarations v0.9.1 avec Nuitka (standalone)
et génère les 2 installeurs Inno Setup dans Output/ :
  1. Output/GestionDeclarations_Setup_Full.exe        (Version complète)
  2. Output/GestionDeclarations_Setup_Trial_60J.exe   (Version d'essai 60 jours)

Options CLI :
  python build_all_versions.py              -> compile Complet + Essai
  python build_all_versions.py --full-only  -> compile uniquement la version complète
  python build_all_versions.py --trial-only -> compile uniquement la version d'essai
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time

APP_VERSION = "0.9.1"
APP_VERSION_4 = "0.9.1.0"
STARTUP_FILE = "startup_fix_qt.py"
INNO_SCRIPT = "installer.iss"
ISCC_PATH = r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
EXE_NAME = "GestionDeclarations.exe"
DIST_FOLDER = os.path.join("dist_nuitka", "GestionDeclarations.dist")


def set_trial_mode(enabled: bool) -> None:
    """Configure le mode essai de l'application dans startup_fix_qt.py."""
    with open(STARTUP_FILE, "r", encoding="utf-8") as f:
        content = f.read()

    target = f"IS_TRIAL_VERSION = {'True' if enabled else 'False'}"
    new_content, n = re.subn(
        r"^IS_TRIAL_VERSION\s*=\s*(True|False)",
        target,
        content,
        count=1,
        flags=re.MULTILINE,
    )
    if n == 0:
        raise RuntimeError(f"Marqueur IS_TRIAL_VERSION introuvable dans {STARTUP_FILE}")

    with open(STARTUP_FILE, "w", encoding="utf-8") as f:
        f.write(new_content)


def build_version(is_trial: bool) -> str:
    """Construit une version (complète ou essai) avec Nuitka + Inno Setup."""
    label = "VERSION ESSAI (60 Jours)" if is_trial else "VERSION COMPLÈTE"
    print("\n" + "=" * 60)
    print(f" DÉMARRAGE DE LA COMPILATION NUITKA : {label}")
    print("=" * 60 + "\n")

    set_trial_mode(is_trial)

    # 1. Nettoyage ciblé : conserver startup_fix_qt.build (cache C/clcache)
    #    pour que la 2e compilation (Essai) réutilise les .obj et termine en ~1 min !
    os.makedirs("dist_nuitka", exist_ok=True)
    for folder in (DIST_FOLDER, os.path.join("dist_nuitka", "startup_fix_qt.dist")):
        if os.path.exists(folder):
            shutil.rmtree(folder, ignore_errors=True)

    # 2. Commande Nuitka (standalone pour Inno Setup, optimisée sans pandas.tests)
    print(">> Étape 1 : Compilation Nuitka (standalone)...")
    nuitka_cmd = [
        sys.executable, "-m", "nuitka",
        "--msvc=latest",
        "--standalone",
        "--assume-yes-for-downloads",
        "--enable-plugin=pyside6",
        "--windows-console-mode=disable",
        "--windows-icon-from-ico=assets/icon.ico",
        f"--windows-file-version={APP_VERSION_4}",
        f"--windows-product-version={APP_VERSION_4}",
        "--windows-product-name=GestionDeclarations",
        "--include-package=sqlalchemy.dialects.postgresql",
        "--include-package=sqlalchemy.dialects.sqlite",
        "--include-package=pgserver",
        "--include-package=psycopg2",
        "--include-package=tabs_qt",
        "--nofollow-import-to=pandas.tests",
        "--nofollow-import-to=sqlalchemy.testing",
        "--nofollow-import-to=pytest",
        "--nofollow-import-to=unittest",
        "--nofollow-import-to=tkinter",
        "--include-module=models",
        "--include-module=database_pg",
        "--include-module=app_qt",
        "--include-module=startup_fix_qt",
        "--include-module=compat_bridge",
        "--include-module=base_dialog_qt",
        "--include-module=login_users_qt",
        "--include-module=theme_qt",
        "--include-module=msgbox_qt",
        "--include-module=constants",
        "--include-module=config_manager",
        "--include-module=i18n",
        "--include-module=performance_qt",
        "--include-module=workflow_dialogs_qt",
        "--include-module=export_reports_qt",
        "--include-module=export_tej",
        "--include-module=import_tej_qt",
        "--include-module=pdf_generator",
        "--include-module=export_pdf",
        "--include-module=dec_employeur_pdf",
        "--include-module=retenues_etat_pdf",
        "--include-module=retenues_etat_dialog_qt",
        "--include-module=import_excel",
        "--include-module=tiers_dialogs_qt",
        "--include-module=tiers_factures_widget_qt",
        "--include-module=achat_facture_dialog_qt",
        "--include-module=vente_facture_dialog_qt",
        "--include-module=contrats_location_dialog_qt",
        "--include-module=marge_detail_dialog_qt",
        "--include-module=factures_sans_tiers_dialog_qt",
        "--include-module=echeances_fiscales_dialog_qt",
        "--include-module=etat_resultat_dialog_qt",
        "--include-module=immobilisations_dialog_qt",
        "--include-module=charges_diverses_dialog_qt",
        "--include-module=irpp_is_acomptes_dialog_qt",
        "--include-module=paie_dialog_qt",
        "--include-module=dashboard_annuel_dialog_qt",
        "--include-module=recherche_globale_dialog_qt",
        "--include-module=societe_backup_manager",
        "--include-module=calculatrice_qt",
        "--include-module=db_setup_qt",
        "--include-module=pdf_coords_editor_qt",
        "--include-module=beneficiaires_qt",
        "--include-module=settings_qt",
        "--include-module=logs_about_qt",
        "--include-module=users_management_qt",
        "--include-module=utils_fiscal",
        "--include-module=utils_math",
        "--noinclude-pytest-mode=nofollow",
        "--include-data-dir=assets=assets",
        "--include-data-dir=locales=locales",
        "--include-data-dir=templates=templates",
        "--include-data-dir=resources=resources",
        "--include-data-files=qt.conf=qt.conf",
        "--include-data-files=GUIDE_UTILISATION.md=GUIDE_UTILISATION.md",
        "--output-dir=dist_nuitka",
        f"--output-filename={EXE_NAME}",
        STARTUP_FILE,
    ]

    result = subprocess.run(nuitka_cmd)
    if result.returncode != 0:
        raise RuntimeError(f"La compilation Nuitka a échoué ({label}).")

    print(">> Étape 1.5 : Post-traitement (Renommage dist + copie PostgreSQL pginstall)...")
    old_folder = os.path.join("dist_nuitka", "startup_fix_qt.dist")
    if os.path.exists(old_folder):
        if os.path.exists(DIST_FOLDER):
            shutil.rmtree(DIST_FOLDER, ignore_errors=True)
        for attempt in range(3):
            try:
                os.rename(old_folder, DIST_FOLDER)
                break
            except PermissionError:
                if attempt == 2:
                    raise
                time.sleep(1.5)

    if not os.path.exists(DIST_FOLDER):
        raise RuntimeError(f"Dossier compilé introuvable : {DIST_FOLDER}")
    exe_path = os.path.join(DIST_FOLDER, EXE_NAME)
    if not os.path.exists(exe_path):
        raise RuntimeError(f"Exécutable compilé introuvable : {exe_path}")

    # Copie PostgreSQL embarqué (pginstall)
    import pgserver
    pg_src = os.path.join(os.path.dirname(pgserver.__file__), "pginstall")
    pg_dest = os.path.join(DIST_FOLDER, "pgserver", "pginstall")
    os.makedirs(os.path.dirname(pg_dest), exist_ok=True)
    if os.path.exists(pg_dest):
        shutil.rmtree(pg_dest)
    shutil.copytree(pg_src, pg_dest)
    print(f"   pginstall copié -> {pg_dest}")

    # 3. Inno Setup
    print("\n>> Étape 2 : Inno Setup (Création de l'installeur)...")
    os.makedirs("Output", exist_ok=True)
    base_filename = "GestionDeclarations_Setup_Trial_60J" if is_trial else "GestionDeclarations_Setup_Full"
    trial_flag = "1" if is_trial else "0"

    cmd = [
        ISCC_PATH,
        "/OOutput",
        f"/F{base_filename}",
        f"/DIsTrial={trial_flag}",
        INNO_SCRIPT,
    ]
    result = subprocess.run(cmd)
    if result.returncode != 0:
        raise RuntimeError(f"La création de l'installeur Inno Setup a échoué ({label}).")

    out_exe = os.path.join("Output", f"{base_filename}.exe")
    size_mb = os.path.getsize(out_exe) / (1024 * 1024) if os.path.exists(out_exe) else 0.0
    print(f"\n[SUCCÈS] {label} -> {out_exe} ({size_mb:.1f} Mo)\n")
    return out_exe


if __name__ == "__main__":
    t0 = time.time()
    args = set(sys.argv[1:])
    do_full = "--trial-only" not in args
    do_trial = "--full-only" not in args
    try:
        if not os.path.exists(ISCC_PATH):
            print(f"ERREUR: Inno Setup 6 introuvable : {ISCC_PATH}")
            sys.exit(1)

        out_full = build_version(is_trial=False) if do_full else None
        out_trial = build_version(is_trial=True) if do_trial else None

        elapsed = (time.time() - t0) / 60.0
        print("\n" + "=" * 60)
        print(f" OPÉRATION TERMINÉE en {elapsed:.1f} min !")
        if out_full:
            print(f"   1. Complet : {out_full}")
        if out_trial:
            print(f"   2. Essai   : {out_trial}")
        print("=" * 60 + "\n")
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"\n[ERREUR FATALE] {e}")
        sys.exit(1)
    finally:
        set_trial_mode(False)
