# -*- coding: utf-8 -*-
"""
build_all_versions.py — Compile GestionDeclarations avec Nuitka (standalone)
et génère les installeurs Inno Setup (Output/) + les paquets Velopack (Releases/) :
  1. Version Complète :
     - Inno Setup : Output/GestionDeclarations_Setup_Full.exe
     - Velopack   : Releases/GestionDeclarations-win-Setup.exe (+ .nupkg, releases.win.json)
  2. Version Essai 60 jours :
     - Inno Setup : Output/GestionDeclarations_Setup_Trial_60J.exe
     - Velopack   : Releases_Trial/GestionDeclarations-Trial-win-Setup.exe (+ .nupkg, releases.win.json)

Options CLI :
  python build_all_versions.py                -> compile Complet + Essai (Inno Setup + Velopack)
  python build_all_versions.py --full-only    -> compile uniquement la version complète (Inno + Velopack)
  python build_all_versions.py --trial-only   -> compile uniquement la version d'essai (Inno + Velopack)
  python build_all_versions.py --velopack-only -> empaquette avec Velopack sans recompiler Nuitka
  python build_all_versions.py --no-inno      -> ignore Inno Setup (Velopack uniquement, sans Portable.zip)
  python build_all_versions.py --no-velopack  -> ignore Velopack (Inno Setup uniquement)
  python build_all_versions.py --lto          -> active LTO MSVC (plus lent au link, désactivé par défaut)
  python build_all_versions.py --verbose      -> affiche les logs détaillés SCons (--show-scons)
  python build_all_versions.py --clean-cache  -> purge aussi le cache C Nuitka/clcache avant build
  python build_all_versions.py --check-only   -> vérifie fichiers/modules, cache, ISCC et vpk sans compiler
"""
from __future__ import annotations

import os
import py_compile
import re
import shutil
import subprocess
import sys
import time
import zipfile

from constants import APP_ID, APP_ORG, APP_VERSION

_ver_base = APP_VERSION.split("-", 1)[0]
APP_VERSION_4 = f"{_ver_base}.0" if _ver_base.count(".") == 2 else _ver_base
STARTUP_FILE = "startup_fix_qt.py"
INNO_SCRIPT = "installer.iss"
ISCC_CANDIDATES = [
    r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    r"C:\Program Files\Inno Setup 6\ISCC.exe",
]
EXE_NAME = "GestionDeclarations.exe"
DIST_FOLDER = os.path.join("dist_nuitka", "GestionDeclarations.dist")
NUITKA_CACHE_DIR = os.path.abspath(os.path.join("dist_nuitka", "nuitka_cache"))
VELOPACK_STAGE_DIR = os.path.join("dist_nuitka", "velopack_stage")
VELOPACK_OUT_DIR = "Releases"


def _dir_stats(path: str) -> tuple[int, float]:
    """Retourne (nombre_fichiers, taille_Mo) d'un dossier de cache."""
    if not os.path.isdir(path):
        return 0, 0.0
    count = 0
    total_bytes = 0
    for root, _dirs, files in os.walk(path):
        for fname in files:
            count += 1
            try:
                total_bytes += os.path.getsize(os.path.join(root, fname))
            except OSError:
                pass
    return count, total_bytes / (1024 * 1024)


def configure_compilation_cache(clean_cache: bool = False) -> tuple[dict[str, str], str, str]:
    """Prépare l'environnement Nuitka/clcache pour réutiliser les objets C compilés."""
    cache_root = os.path.abspath(os.environ.get("NUITKA_CACHE_DIR") or NUITKA_CACHE_DIR)
    clcache_dir = os.path.abspath(os.environ.get("CLCACHE_DIR") or os.path.join(cache_root, "clcache"))

    if clean_cache and os.path.exists(cache_root):
        shutil.rmtree(cache_root, ignore_errors=True)

    os.makedirs(cache_root, exist_ok=True)
    os.makedirs(clcache_dir, exist_ok=True)

    env = dict(os.environ)
    env.pop("CLCACHE_DISABLE", None)
    env["PYTHONUNBUFFERED"] = "1"
    env["NUITKA_CACHE_DIR"] = cache_root
    env["CLCACHE_DIR"] = clcache_dir
    env["CLCACHE_BASEDIR"] = os.path.abspath(".")
    env["CLCACHE_HARDLINK"] = "1"
    env.setdefault("NUITKA_CLCACHE_MAX_AGE_DAYS", "60")
    return env, cache_root, clcache_dir


def find_iscc() -> str | None:
    """Localise ISCC.exe (Inno Setup 6)."""
    for cand in ISCC_CANDIDATES:
        if os.path.exists(cand):
            return cand
    return shutil.which("ISCC.exe") or shutil.which("iscc")


def find_vpk() -> str | None:
    """Localise l'outil CLI Velopack (`vpk`)."""
    found = shutil.which("vpk") or shutil.which("vpk.exe")
    if found:
        return found
    dotnet_tools = os.path.join(os.path.expanduser("~"), ".dotnet", "tools", "vpk.exe")
    return dotnet_tools if os.path.exists(dotnet_tools) else None


def preflight_check(require_inno: bool = True) -> None:
    """Vérifie la présence des ressources critiques et la syntaxe avant compilation."""
    required_paths = [
        STARTUP_FILE,
        "qt.conf",
        "GUIDE_UTILISATION.md",
        os.path.join("assets", "icon.ico"),
        os.path.join("locales", "ar.json"),
        os.path.join("locales", "en.json"),
        os.path.join("locales", "GUIDE_UTILISATION_ar.md"),
        os.path.join("locales", "GUIDE_UTILISATION_en.md"),
        "templates",
    ]
    if require_inno:
        required_paths.append(INNO_SCRIPT)
    missing = [p for p in required_paths if not os.path.exists(p)]
    if missing:
        raise FileNotFoundError(f"Fichiers/dossiers requis manquants : {', '.join(missing)}")

    critical_py = [
        "startup_fix_qt.py", "app_qt.py", "models.py", "database_pg.py",
        "tiers_dialogs_qt.py", "paie_engine.py", "paie_dialog_qt.py",
        "cnss_trimestrielle_dialog_qt.py", "irpp_is_acomptes_dialog_qt.py",
        "export_tej.py", "tej_dashboard_dialog_qt.py", "tej_loyers_dialog_qt.py",
        "import_factures_simple_qt.py", "cloture_annuelle_dialog_qt.py",
        "settings_qt.py", "config_manager.py", "updater_qt.py", "feedback_dialog_qt.py",
        "paie_pdf_qt.py", "permissions_manager.py",
        "pg_service_manager.py", "db_connection_dialog_qt.py", "db_setup_qt.py",
        "reglement_groupe_dialog_qt.py", "affectation_rs_tiers_dialog_qt.py",
        "import_paie_excel.py",
    ]
    for fpy in critical_py:
        py_compile.compile(fpy, doraise=True)
    print(f">> Pré-vérification OK (v{APP_VERSION}, ressources + syntaxe valides).")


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


def build_version(
    is_trial: bool = False,
    iscc_path: str | None = None,
    clean_cache: bool = False,
    build_inno: bool = True,
    build_velopack: bool = True,
    enable_lto: bool = False,
    verbose_scons: bool = False,
) -> dict[str, str | None]:
    """Construit une version (complète ou essai) avec Nuitka, Inno Setup et/ou Velopack."""
    label = "VERSION ESSAI (60 Jours)" if is_trial else "VERSION COMPLÈTE"
    print("\n" + "=" * 60)
    print(f" DÉMARRAGE DE LA COMPILATION NUITKA v{APP_VERSION} : {label}")
    print("=" * 60 + "\n")

    set_trial_mode(is_trial)

    # 1. Nettoyage ciblé : conserver startup_fix_qt.build et nuitka_cache (clcache/bytecode) sauf --clean-cache
    os.makedirs("dist_nuitka", exist_ok=True)
    folders_to_clean = [DIST_FOLDER, os.path.join("dist_nuitka", "startup_fix_qt.dist")]
    if clean_cache:
        folders_to_clean.append(os.path.join("dist_nuitka", "startup_fix_qt.build"))
    for folder in folders_to_clean:
        if os.path.exists(folder):
            shutil.rmtree(folder, ignore_errors=True)

    nuitka_env, cache_root, clcache_dir = configure_compilation_cache(clean_cache=clean_cache)
    cached_files, cached_mb = _dir_stats(clcache_dir)
    lto_mode = "yes" if enable_lto else "no"
    print(
        f">> Cache compilation ACTIF : {cache_root}\n"
        f"   clcache={clcache_dir} ({cached_files} fichiers, {cached_mb:.1f} Mo, hardlink=ON, LTO={lto_mode})"
    )

    # 2. Commande Nuitka (standalone pour Inno Setup, optimisée sans pandas.tests)
    print(">> Étape 1 : Compilation Nuitka (standalone)...")
    jobs_count = max(1, os.cpu_count() or 4)
    nuitka_cmd = [
        sys.executable, "-m", "nuitka",
        "--msvc=latest",
        "--standalone",
        f"--jobs={jobs_count}",
        f"--lto={lto_mode}",
        "--show-progress",
        "--assume-yes-for-downloads",
        "--enable-plugin=pyside6",
        "--include-module=PySide6.QtPrintSupport",
        "--windows-console-mode=disable",
        "--windows-icon-from-ico=assets/icon.ico",
        f"--windows-file-version={APP_VERSION_4}",
        f"--windows-product-version={APP_VERSION_4}",
        "--windows-product-name=GestionDeclarations",
        "--include-package=sqlalchemy.dialects.postgresql",
        "--include-package=sqlalchemy.dialects.sqlite",
        "--include-package=pgserver",
        "--include-package=psycopg2",
        "--include-package=cryptography",
        "--include-package=pypdf",
        "--include-package=fitz",
        "--include-package=pymupdf",
        "--include-package=tabs_qt",
        # Exclure les modules Qt6 inutilisés (l'app utilise uniquement QtCore, QtGui, QtWidgets, QtPrintSupport, QtPdf)
        "--nofollow-import-to=PySide6.QtWebEngineCore",
        "--nofollow-import-to=PySide6.QtWebEngineWidgets",
        "--nofollow-import-to=PySide6.QtWebEngineQuick",
        "--nofollow-import-to=PySide6.QtQml",
        "--nofollow-import-to=PySide6.QtQuick",
        "--nofollow-import-to=PySide6.QtQuickWidgets",
        "--nofollow-import-to=PySide6.QtMultimedia",
        "--nofollow-import-to=PySide6.QtMultimediaWidgets",
        "--nofollow-import-to=PySide6.Qt3DCore",
        "--nofollow-import-to=PySide6.Qt3DRender",
        "--nofollow-import-to=PySide6.QtCharts",
        "--nofollow-import-to=PySide6.QtDataVisualization",
        "--nofollow-import-to=PySide6.QtDesigner",
        "--nofollow-import-to=PySide6.QtBluetooth",
        "--nofollow-import-to=PySide6.QtNfc",
        "--nofollow-import-to=PySide6.QtPositioning",
        "--nofollow-import-to=PySide6.QtSensors",
        "--nofollow-import-to=PySide6.QtSerialPort",
        "--nofollow-import-to=PySide6.QtSql",
        "--nofollow-import-to=PySide6.QtTest",
        "--nofollow-import-to=*.tests",
        "--nofollow-import-to=*.testing",
        "--nofollow-import-to=pandas.tests",
        "--nofollow-import-to=sqlalchemy.testing",
        "--nofollow-import-to=pytest",
        "--nofollow-import-to=pytestqt",
        "--nofollow-import-to=unittest",
        "--nofollow-import-to=tkinter",
        "--nofollow-import-to=matplotlib",
        "--nofollow-import-to=scipy",
        "--nofollow-import-to=pyarrow",
        "--nofollow-import-to=IPython",
        "--nofollow-import-to=jupyter",
        "--nofollow-import-to=notebook",
        "--nofollow-import-to=sphinx",
        "--nofollow-import-to=docutils",
        "--nofollow-import-to=Cython",
        "--nofollow-import-to=setuptools",
        "--nofollow-import-to=pip",
        "--nofollow-import-to=wheel",
        # Accélération majeure : les bibliothèques tierces sont intégrées en bytecode (.pyc)
        # tandis que tout le code métier de l'application reste compilé nativement en C.
        "--noinclude-custom-mode=pandas:bytecode",
        "--noinclude-custom-mode=numpy:bytecode",
        "--noinclude-custom-mode=sqlalchemy:bytecode",
        "--noinclude-custom-mode=openpyxl:bytecode",
        "--noinclude-custom-mode=et_xmlfile:bytecode",
        "--noinclude-custom-mode=reportlab:bytecode",
        "--noinclude-custom-mode=pypdf:bytecode",
        "--noinclude-custom-mode=PIL:bytecode",
        "--noinclude-custom-mode=cryptography:bytecode",
        "--noinclude-custom-mode=cffi:bytecode",
        "--noinclude-custom-mode=pycparser:bytecode",
        "--noinclude-custom-mode=dateutil:bytecode",
        "--noinclude-custom-mode=pytz:bytecode",
        "--noinclude-custom-mode=tzdata:bytecode",
        "--noinclude-custom-mode=fitz:bytecode",
        "--noinclude-custom-mode=pymupdf:bytecode",
        "--noinclude-custom-mode=pgserver:bytecode",
        "--noinclude-custom-mode=psycopg2:bytecode",
        "--noinclude-custom-mode=bcrypt:bytecode",
        "--noinclude-custom-mode=psutil:bytecode",
        "--noinclude-custom-mode=velopack:bytecode",
        "--noinclude-custom-mode=arabic_reshaper:bytecode",
        "--noinclude-custom-mode=bidi:bytecode",
        "--noinclude-custom-mode=urllib3:bytecode",
        "--noinclude-custom-mode=requests:bytecode",
        "--noinclude-custom-mode=charset_normalizer:bytecode",
        "--noinclude-custom-mode=certifi:bytecode",
        "--noinclude-custom-mode=idna:bytecode",
        "--noinclude-custom-mode=packaging:bytecode",
        "--noinclude-custom-mode=greenlet:bytecode",
        "--noinclude-custom-mode=typing_extensions:bytecode",
        "--noinclude-custom-mode=lxml:bytecode",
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
        "--include-module=tej_dashboard_dialog_qt",
        "--include-module=tej_loyers_dialog_qt",
        "--include-module=import_tej_qt",
        "--include-module=import_factures_simple_qt",
        "--include-module=cloture_annuelle_dialog_qt",
        "--include-module=paie_engine",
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
        "--include-module=grilles_salaires_dialog_qt",
        "--include-module=conges_absences_dialog_qt",
        "--include-module=cnss_trimestrielle_dialog_qt",
        "--include-module=import_paie_excel",
        "--include-module=tunisia_municipalities",
        "--include-module=audit_journal",
        "--include-module=audit_journal_dialog_qt",
        "--include-module=ui_components_qt",
        "--include-module=dashboard_annuel_dialog_qt",
        "--include-module=recherche_globale_dialog_qt",
        "--include-module=societe_backup_manager",
        "--include-module=calculatrice_qt",
        "--include-module=db_setup_qt",
        "--include-module=db_connection_dialog_qt",
        "--include-module=pg_service_manager",
        "--include-module=pdf_coords_editor_qt",
        "--include-module=ui_studio_manager",
        "--include-module=ui_studio_dialog_qt",
        "--include-module=beneficiaires_qt",
        "--include-module=settings_qt",
        "--include-module=logs_about_qt",
        "--include-module=users_management_qt",
        "--include-module=permissions_manager",
        "--include-package=modules.cheque_printer",
        "--include-module=updater_qt",
        "--include-module=feedback_dialog_qt",
        "--include-module=paie_pdf_qt",
        "--include-module=documents_salaries_pdf",
        "--include-module=affectation_rs_tiers_dialog_qt",
        "--include-module=reglement_groupe_dialog_qt",
        "--include-module=utils_fiscal",
        "--include-module=utils_math",
        "--noinclude-pytest-mode=nofollow",
        "--noinclude-setuptools-mode=nofollow",
        "--noinclude-unittest-mode=nofollow",
        "--noinclude-pydoc-mode=nofollow",
        "--noinclude-IPython-mode=nofollow",
        "--noinclude-dask-mode=nofollow",
        "--noinclude-numba-mode=nofollow",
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

    if verbose_scons:
        nuitka_cmd.insert(3, "--show-scons")
    if clean_cache:
        nuitka_cmd.insert(3, "--clean-cache=all")

    result = subprocess.run(nuitka_cmd, env=nuitka_env)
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

    out_inno: str | None = None
    out_vpk: str | None = None
    inno_source_dir = DIST_FOLDER

    # 3. Empaquetage Velopack AVANT Inno Setup (pour que l'installeur Inno installe
    #    directement l'arborescence Velopack : Update.exe + stub + current/ + sq.version)
    if build_velopack:
        out_dir = "Releases_Trial" if is_trial else VELOPACK_OUT_DIR
        pack_id = f"{APP_ID}-Trial" if is_trial else APP_ID
        pack_title = "GestionDeclarations (Essai 60J)" if is_trial else "GestionDeclarations"
        out_vpk = pack_velopack(
            pack_dir=DIST_FOLDER,
            version=APP_VERSION,
            output_dir=out_dir,
            pack_id=pack_id,
            pack_title=pack_title,
            no_portable=(not build_inno),
        )
        if build_inno:
            inno_source_dir = prepare_velopack_stage_for_inno(
                releases_dir=out_dir,
                pack_id=pack_id,
                stage_dir=VELOPACK_STAGE_DIR,
            )

    # 4. Inno Setup (empaquette l'arborescence Velopack préparée ci-dessus)
    if build_inno:
        if not iscc_path:
            raise RuntimeError(f"Inno Setup 6 (ISCC.exe) introuvable : {ISCC_CANDIDATES}")
        print(f"\n>> Étape 3 : Inno Setup (Création de l'installeur depuis {inno_source_dir})...")
        os.makedirs("Output", exist_ok=True)
        base_filename = "GestionDeclarations_Setup_Trial_60J" if is_trial else "GestionDeclarations_Setup_Full"
        trial_flag = "1" if is_trial else "0"

        cmd = [
            iscc_path,
            "/OOutput",
            f"/F{base_filename}",
            f"/DIsTrial={trial_flag}",
            f"/DAppVersion={APP_VERSION}",
            f"/DSourceDir={inno_source_dir}",
            INNO_SCRIPT,
        ]
        result = subprocess.run(cmd)
        if result.returncode != 0:
            raise RuntimeError(f"La création de l'installeur Inno Setup a échoué ({label}).")

        out_inno = os.path.join("Output", f"{base_filename}.exe")
        size_mb = os.path.getsize(out_inno) / (1024 * 1024) if os.path.exists(out_inno) else 0.0
        print(f"\n[SUCCÈS] Inno Setup + Velopack ({label}) -> {out_inno} ({size_mb:.1f} Mo)\n")

    return {"inno": out_inno, "velopack": out_vpk}


def prepare_velopack_stage_for_inno(
    releases_dir: str,
    pack_id: str,
    stage_dir: str = VELOPACK_STAGE_DIR,
) -> str:
    """Extrait l'archive Portable Velopack générée par `vpk pack` dans `stage_dir`,
    retire le marqueur `.portable` et vérifie la présence de `Update.exe`, du stub
    et de `current/sq.version` afin qu'Inno Setup installe une vraie app Velopack."""
    portable_zip = os.path.join(releases_dir, f"{pack_id}-win-Portable.zip")
    if not os.path.exists(portable_zip):
        raise FileNotFoundError(
            f"Archive Velopack introuvable pour Inno Setup : {portable_zip}"
        )

    print(f">> Étape 2.5 : Préparation arborescence Velopack pour Inno Setup ({stage_dir})...")
    if os.path.exists(stage_dir):
        shutil.rmtree(stage_dir, ignore_errors=True)
    os.makedirs(stage_dir, exist_ok=True)

    with zipfile.ZipFile(portable_zip, "r") as zf:
        zf.extractall(stage_dir)

    portable_marker = os.path.join(stage_dir, ".portable")
    if os.path.exists(portable_marker):
        os.remove(portable_marker)

    required = [
        os.path.join(stage_dir, "Update.exe"),
        os.path.join(stage_dir, EXE_NAME),
        os.path.join(stage_dir, "current", "sq.version"),
        os.path.join(stage_dir, "current", EXE_NAME),
    ]
    missing = [p for p in required if not os.path.exists(p)]
    if missing:
        raise RuntimeError(
            f"Arborescence Velopack incomplète dans {stage_dir} : {', '.join(missing)}"
        )
    print(f"   Arborescence Velopack prête : Update.exe + {EXE_NAME} + current/sq.version")
    return stage_dir


def pack_velopack(
    pack_dir: str = DIST_FOLDER,
    version: str = APP_VERSION,
    output_dir: str = VELOPACK_OUT_DIR,
    pack_id: str = APP_ID,
    pack_title: str = "GestionDeclarations",
    no_portable: bool = False,
) -> str:
    """Empaquète un dossier compilé (`--standalone`/`--onedir`) avec Velopack (`vpk pack`)."""
    vpk = find_vpk()
    if not vpk:
        raise RuntimeError(
            "Outil CLI Velopack (`vpk`) introuvable. "
            "Installez le SDK .NET puis exécutez : "
            "dotnet tool install -g vpk --add-source https://api.nuget.org/v3/index.json"
        )
    if not os.path.exists(os.path.join(pack_dir, EXE_NAME)):
        raise FileNotFoundError(f"Exécutable introuvable dans {pack_dir} : {EXE_NAME}")

    os.makedirs(output_dir, exist_ok=True)
    cmd = [
        vpk, "pack",
        "--packId", pack_id,
        "--packVersion", version,
        "--packDir", pack_dir,
        "--mainExe", EXE_NAME,
        "--packTitle", pack_title,
        "--packAuthors", APP_ORG,
        "--icon", os.path.join("assets", "icon.ico"),
        "--outputDir", output_dir,
    ]
    if no_portable:
        cmd.append("--noPortable")
    print(f"\n>> Étape Velopack ({pack_title}) : vpk pack...")
    print("   " + " ".join(cmd))
    res = subprocess.run(cmd)
    if res.returncode != 0:
        raise RuntimeError("L'empaquetage Velopack (`vpk pack`) a échoué.")
    print(f"[SUCCÈS] Paquets Velopack générés dans {output_dir}/\n")
    return output_dir


if __name__ == "__main__":
    t0 = time.time()
    args = set(sys.argv[1:])
    do_velopack_only = "--velopack-only" in args
    do_full = "--trial-only" not in args and not do_velopack_only
    do_trial = "--full-only" not in args and not do_velopack_only
    do_inno = "--no-inno" not in args and not do_velopack_only
    do_velopack = "--no-velopack" not in args
    enable_lto = "--lto" in args
    verbose_scons = "--verbose" in args
    clean_cache = "--clean-cache" in args
    check_only = "--check-only" in args
    try:
        preflight_check(require_inno=do_inno)
        iscc = find_iscc()
        vpk = find_vpk()
        if check_only:
            cache_root = os.path.abspath(os.environ.get("NUITKA_CACHE_DIR") or NUITKA_CACHE_DIR)
            clcache_dir = os.path.abspath(os.environ.get("CLCACHE_DIR") or os.path.join(cache_root, "clcache"))
            n_files, n_mb = _dir_stats(clcache_dir)
            print(f">> Cache compilation Nuitka  : {cache_root} (clcache: {n_files} fichiers, {n_mb:.1f} Mo)")
            print(f">> ISCC détecté (Inno Setup 6) : {iscc or 'NON TROUVÉ'}")
            print(f">> Velopack CLI (vpk)        : {vpk or 'NON TROUVÉ'}")
            sys.exit(0)

        if do_inno and not iscc:
            raise RuntimeError(
                f"Inno Setup 6 (ISCC.exe) introuvable : {ISCC_CANDIDATES}\n"
                "(Utilisez --no-inno pour compiler uniquement avec Velopack.)"
            )
        if do_velopack and not vpk:
            raise RuntimeError(
                "Outil CLI Velopack (`vpk`) introuvable. Installez-le avec :\n"
                "  dotnet tool install -g vpk --add-source https://api.nuget.org/v3/index.json\n"
                "(Utilisez --no-velopack pour générer uniquement Inno Setup.)"
            )

        res_full: dict[str, str | None] = {}
        res_trial: dict[str, str | None] = {}
        out_vpk_only: str | None = None

        if do_velopack_only:
            pack_dir = DIST_FOLDER
            if not os.path.exists(pack_dir) and os.path.exists(os.path.join("dist", "GestionDeclarations")):
                pack_dir = os.path.join("dist", "GestionDeclarations")
            out_vpk_only = pack_velopack(pack_dir=pack_dir, version=APP_VERSION)
        else:
            if do_full:
                res_full = build_version(
                    is_trial=False,
                    iscc_path=iscc,
                    clean_cache=clean_cache,
                    build_inno=do_inno,
                    build_velopack=do_velopack,
                    enable_lto=enable_lto,
                    verbose_scons=verbose_scons,
                )
            if do_trial:
                res_trial = build_version(
                    is_trial=True,
                    iscc_path=iscc,
                    clean_cache=False,
                    build_inno=do_inno,
                    build_velopack=do_velopack,
                    enable_lto=enable_lto,
                    verbose_scons=verbose_scons,
                )

        elapsed = (time.time() - t0) / 60.0
        print("\n" + "=" * 60)
        print(f" OPÉRATION TERMINÉE en {elapsed:.1f} min !")
        if res_full.get("inno"):
            print(f"   1. Complet Inno     : {res_full['inno']}")
        if res_full.get("velopack"):
            print(f"   2. Complet Velopack : {res_full['velopack']}/")
        if res_trial.get("inno"):
            print(f"   3. Essai Inno       : {res_trial['inno']}")
        if res_trial.get("velopack"):
            print(f"   4. Essai Velopack   : {res_trial['velopack']}/")
        if out_vpk_only:
            print(f"   Velopack uniquement : {out_vpk_only}/")
        print("=" * 60 + "\n")
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"\n[ERREUR FATALE] {e}")
        sys.exit(1)
    finally:
        if not check_only:
            set_trial_mode(False)
