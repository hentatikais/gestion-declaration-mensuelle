# -*- coding: utf-8 -*-
from __future__ import annotations
import os
import subprocess
import time
import sys
import shutil

STARTUP_FILE = "startup_fix_qt.py"
INNO_SCRIPT = "installer.iss"
ISCC_PATH = r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"

def set_trial_mode(enabled):
    """Configure le mode essai de l'application."""
    with open(STARTUP_FILE, "r", encoding="utf-8") as f:
        content = f.read()
    
    if enabled:
        content = content.replace("IS_TRIAL_VERSION = False", "IS_TRIAL_VERSION = True")
    else:
        content = content.replace("IS_TRIAL_VERSION = True", "IS_TRIAL_VERSION = False")
        
    with open(STARTUP_FILE, "w", encoding="utf-8") as f:
        f.write(content)

def build_version(is_trial):
    """Construit une version de l'application."""
    print("\n" + "="*50)
    print(f" DÉMARRAGE DE LA COMPILATION NUITKA : {'VERSION ESSAI (60 Jours)' if is_trial else 'VERSION COMPLÈTE'}")
    print("="*50 + "\n")
    
    set_trial_mode(is_trial)
    
    # 1. Nettoyage
    if os.path.exists("dist_nuitka"):
        print(">> Nettoyage de dist_nuitka...")
        shutil.rmtree("dist_nuitka", ignore_errors=True)
    os.makedirs("dist_nuitka", exist_ok=True)
    
    # 2. Command Nuitka
    print(">> Étape 1 : Compilation Nuitka (Ceci prend plusieurs minutes...)")
    nuitka_cmd = [
        sys.executable, "-m", "nuitka",
        "--msvc=latest",         # Forcer l'utilisation de Microsoft Visual C++
        "--standalone",
        "--enable-plugin=pyside6",
        "--windows-console-mode=disable",
        "--windows-icon-from-ico=assets/icon.ico",
        "--follow-imports",
        "--include-package=sqlalchemy",
        "--include-package=sqlalchemy.dialects.postgresql",
        "--include-package=sqlalchemy.dialects.sqlite",
        "--include-package=sqlalchemy.orm",
        "--include-package=pgserver",
        "--include-package=psycopg2",
        "--include-package=pandas",
        "--include-package=openpyxl",
        "--include-package=reportlab",
        "--include-package=pypdf",
        "--include-package=tabs_qt",
        "--include-module=models",
        "--include-module=database_pg",
        "--include-module=app_qt",
        "--include-module=startup_fix_qt",
        "--include-module=compat_bridge",
        "--include-module=base_dialog_qt",
        "--include-module=login_users_qt",
        "--include-module=theme_qt",
        "--include-module=config_manager",
        "--include-module=performance_qt",
        "--include-module=workflow_dialogs_qt",
        "--include-module=workflow_bar_qt",
        "--include-module=export_reports_qt",
        "--include-module=pdf_generator",
        "--include-module=export_pdf",
        "--include-module=dec_employeur_pdf",
        "--include-module=retenues_etat_pdf",
        "--include-module=import_excel",
        "--include-module=tiers_dialogs_qt",
        "--include-module=achat_facture_dialog_qt",
        "--include-module=vente_facture_dialog_qt",
        "--include-module=beneficiaires_qt",
        "--include-module=settings_qt",
        "--include-module=logs_about_qt",
        "--include-module=users_management_qt",
        "--noinclude-pytest-mode=nofollow",
        "--include-data-dir=templates=templates",
        # "--include-data-dir=tabs_qt=tabs_qt",  # Retiré car le dossier ne contient que des fichiers code (.py)
        # "--include-data-dir=resources=resources", # Retiré car le dossier est actuellement vide
        "--include-data-files=qt.conf=qt.conf",
        "--output-dir=dist_nuitka",
        "--output-filename=GestionDeclarations_v5.exe",
        STARTUP_FILE
    ]
    
    result = subprocess.run(nuitka_cmd)
    if result.returncode != 0:
        raise RuntimeError("La compilation Nuitka a échoué.")
        
    print(">> Étape 1.5 : Post-traitement (Recopie du répertoire pginstall)...")
    
    # Renommer le dossier si besoin pour coller à l'attente de installer.iss
    nuitka_dist_folder = os.path.join("dist_nuitka", "GestionDeclarations_v5.dist")
    old_folder = os.path.join("dist_nuitka", "startup_fix_qt.dist")
    
    if os.path.exists(old_folder):
        os.rename(old_folder, nuitka_dist_folder)
        
    if not os.path.exists(nuitka_dist_folder):
        raise RuntimeError(f"Le dossier compilé {nuitka_dist_folder} n'a pas été trouvé après Nuitka.")
        
    # Copie PostgreSQL
    try:
        import pgserver
        pg_src = os.path.join(os.path.dirname(pgserver.__file__), "pginstall")
        pg_dest = os.path.join(nuitka_dist_folder, "pgserver", "pginstall")
        if not os.path.exists(os.path.dirname(pg_dest)):
            os.makedirs(os.path.dirname(pg_dest), exist_ok=True)
        if os.path.exists(pg_dest):
            shutil.rmtree(pg_dest)
        shutil.copytree(pg_src, pg_dest)
    except Exception as e:
        print(f"Erreur mineure pendant la copie de PostgreSQL: {e}")
        
    # Copie de l'icône dans dist_nuitka pour que Inno Setup la trouve lors du raccourci
    # (Bien que l'icône soit déjà dans assets\icon.ico qu'InnoSetup attrape via Source:)
    
    # 3. Inno Setup
    print("\n>> Étape 2 : Inno Setup (Création de l'installeur)")
    base_filename = "GestionDeclarations_Setup_Trial_60J" if is_trial else "GestionDeclarations_Setup_Full"
    trial_flag = "1" if is_trial else "0"
    
    cmd = [
        ISCC_PATH,
        '/OOutput',
        f'/F{base_filename}',
        f'/DIsTrial={trial_flag}',
        INNO_SCRIPT
    ]
    result = subprocess.run(cmd)
    if result.returncode != 0:
        raise RuntimeError("La création de l'installeur Inno Setup a échoué.")
        
    print(f"\n[SUCCÈS] Version {'Essai' if is_trial else 'Complète'} packagée avec succès !\n")

if __name__ == "__main__":
    try:
        if not os.path.exists(ISCC_PATH):
            print(f"ERREUR: Inno Setup n'a pas été trouvé à l'emplacement : {ISCC_PATH}")
            print("Veuillez vérifier l'installation d'Inno Setup 6.")
            sys.exit(1)
            
        print(">> Vérification des dépendances...")
        subprocess.run([sys.executable, "-m", "pip", "install", "--upgrade", "nuitka"], check=False)
        subprocess.run([sys.executable, "-m", "pip", "install", "-r", "requirements_qt.txt"], check=False)
        
        # Le build complet
        build_version(is_trial=False)
        
        # Le build essai
        build_version(is_trial=True)
        
        print("\n" + "="*50)
        print(" OPÉRATION TERMINÉE ! Les deux installeurs sont prêts.")
        print(" Dossier de destination : Output/")
        print("="*50 + "\n")
        
        time.sleep(3)
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"\n[ERREUR FATALE] {e}")
        time.sleep(5)
    finally:
        set_trial_mode(False)
