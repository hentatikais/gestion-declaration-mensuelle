# -*- coding: utf-8 -*-
"""
pg_service_manager.py
=====================
Gestion du **service Windows PostgreSQL** pour le serveur PostgreSQL embarqué
(pgserver) de GestionDeclarations.

Quand le service est installé, PostgreSQL démarre avec Windows (compte
`NT AUTHORITY\\NetworkService`), indépendamment de l'application :
- l'application ne lance plus / n'arrête plus elle-même `pg_ctl` ;
- en mode serveur réseau, les postes clients peuvent se connecter même si
  l'application n'est pas ouverte sur le serveur.

Les opérations d'installation / désinstallation nécessitent les droits
administrateur (invite UAC). Le démarrage / l'arrêt sont autorisés aux
utilisateurs interactifs grâce au descripteur de sécurité appliqué au service.
"""
from __future__ import annotations

import json
import logging
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Optional

import config_manager
from config_manager import APP_DIR

logger = logging.getLogger(__name__)

SERVICE_NAME = "GestionDeclarationsPG"
SERVICE_DISPLAY = "GestionDeclarations - PostgreSQL"
SERVICE_ACCOUNT = r"NT AUTHORITY\NetworkService"
NETWORK_SERVICE_SID = "*S-1-5-20"
PG_DATA = APP_DIR / "pgdata"
STABLE_PGINSTALL = APP_DIR / "pgserver" / "pginstall"

# SDDL par défaut d'un service + droits Démarrer/Arrêter (RP/WP/DT) pour les utilisateurs interactifs (IU)
_SERVICE_SDDL = (
    "D:(A;;CCLCSWRPWPDTLOCRRC;;;SY)"
    "(A;;CCDCLCSWRPWPDTLOCRSDRCWDWO;;;BA)"
    "(A;;CCLCSWRPWPDTLOCRRC;;;IU)"
    "(A;;CCLCSWLOCRRC;;;SU)"
)

_NO_WINDOW = 0x08000000

STATUS_NOT_INSTALLED = "NOT_INSTALLED"
STATUS_RUNNING = "RUNNING"
STATUS_STOPPED = "STOPPED"
STATUS_PENDING = "PENDING"
STATUS_UNKNOWN = "UNKNOWN"

STATUS_LABELS = {
    STATUS_NOT_INSTALLED: "Non installé",
    STATUS_RUNNING: "Installé — en cours d'exécution",
    STATUS_STOPPED: "Installé — arrêté",
    STATUS_PENDING: "Installé — démarrage / arrêt en cours…",
    STATUS_UNKNOWN: "État inconnu",
}


# ─────────────────────────────────────────────────────────────────────────────
# Utilitaires
# ─────────────────────────────────────────────────────────────────────────────

def is_supported() -> bool:
    """Le service n'est géré que sous Windows."""
    return platform.system() == "Windows"


def _run(cmd: list[str], timeout: int = 30) -> subprocess.CompletedProcess:
    kwargs: dict = {"capture_output": True, "timeout": timeout}
    if is_supported():
        kwargs["creationflags"] = _NO_WINDOW
    return subprocess.run(cmd, **kwargs)


def _decode(raw: bytes) -> str:
    for enc in ("cp850", "cp1252", "utf-8"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", errors="replace")


def wait_for_port(port: int, host: str = "127.0.0.1", timeout: float = 30.0) -> bool:
    """Attend qu'un port TCP accepte les connexions."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with socket.create_connection((host, port), timeout=1.5):
                return True
        except OSError:
            time.sleep(0.7)
    return False


def _load_settings() -> dict:
    import json
    p = config_manager.APP_DIR / "settings.json"
    try:
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _update_settings(**values) -> None:
    import json
    p = config_manager.APP_DIR / "settings.json"
    cfg = _load_settings()
    cfg.update(values)
    config_manager.APP_DIR.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg, indent=4), encoding="utf-8")


def get_service_port() -> int:
    """Port TCP sur lequel écoute le service (mémorisé à l'installation)."""
    cfg = _load_settings()
    try:
        return int(cfg.get("pg_service_port") or 5432)
    except (TypeError, ValueError):
        return 5432


# ─────────────────────────────────────────────────────────────────────────────
# État du service
# ─────────────────────────────────────────────────────────────────────────────

def service_status() -> str:
    """Retourne l'état du service (`RUNNING`, `STOPPED`, `PENDING`, `NOT_INSTALLED`, `UNKNOWN`)."""
    if not is_supported():
        return STATUS_NOT_INSTALLED
    try:
        proc = _run(["sc", "query", SERVICE_NAME], timeout=10)
    except Exception as e:
        logger.debug(f"service_status: {e}")
        return STATUS_UNKNOWN
    out = _decode(proc.stdout or b"") + _decode(proc.stderr or b"")
    if proc.returncode == 1060 or "1060" in out:
        return STATUS_NOT_INSTALLED
    # La sortie de `sc` est localisée ("STATE"/"ÉTAT") mais le code et le mot-clé anglais restent
    m = re.search(r":\s*(\d)\s+([A-Z_]+)", out)
    if m:
        code = m.group(1)
        if code == "4":
            return STATUS_RUNNING
        if code == "1":
            return STATUS_STOPPED
        return STATUS_PENDING
    if "RUNNING" in out:
        return STATUS_RUNNING
    if "STOPPED" in out:
        return STATUS_STOPPED
    return STATUS_UNKNOWN


def is_service_installed() -> bool:
    return service_status() not in (STATUS_NOT_INSTALLED, STATUS_UNKNOWN)


# ─────────────────────────────────────────────────────────────────────────────
# Binaires PostgreSQL (copie stable hors du dossier de l'application)
# ─────────────────────────────────────────────────────────────────────────────

def _bin_exe(bin_dir: Path, name: str) -> Path:
    p = bin_dir / f"{name}.exe"
    return p if p.exists() else bin_dir / name


def ensure_stable_binaries() -> Path:
    """Garantit une copie des binaires PostgreSQL dans %APPDATA% et retourne le dossier `bin`.

    Le service ne doit pas pointer vers le dossier de l'application (remplacé à chaque
    mise à jour Velopack), mais vers une copie stable propre au profil.
    """
    bin_dir = STABLE_PGINSTALL / "bin"
    if _bin_exe(bin_dir, "pg_ctl").exists():
        return bin_dir

    src: Optional[Path] = None
    try:
        import pgserver  # type: ignore[import-not-found]
        cand = Path(pgserver.__file__).resolve().parent / "pginstall"
        if (cand / "bin").exists():
            src = cand
    except Exception:
        pass
    if src is None:
        try:
            import pgserver.postgres_server as _ps  # type: ignore[import-not-found]
            cand = Path(_ps.POSTGRES_BIN_PATH).resolve().parent
            if (cand / "bin").exists():
                src = cand
        except Exception:
            pass
    if src is None:
        raise FileNotFoundError("Binaires PostgreSQL (pgserver/pginstall) introuvables.")

    STABLE_PGINSTALL.parent.mkdir(parents=True, exist_ok=True)
    if STABLE_PGINSTALL.exists():
        shutil.rmtree(STABLE_PGINSTALL, ignore_errors=True)
    shutil.copytree(str(src), str(STABLE_PGINSTALL))
    logger.info(f"Binaires PostgreSQL copiés : {src} → {STABLE_PGINSTALL}")
    return bin_dir


# ─────────────────────────────────────────────────────────────────────────────
# Exécution élevée (UAC) sans cmd.exe / script %TEMP%
# ─────────────────────────────────────────────────────────────────────────────

def is_user_admin() -> bool:
    """Retourne True si le processus courant possède déjà les privilèges administrateur."""
    if not is_supported():
        return False
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
    except Exception:
        return False


def _run_step(cmd: list[str], logs: list[str], label: str, timeout: int = 120) -> int:
    logs.append(f"=== {label} ===")
    logs.append("Commande : " + " ".join(cmd))
    try:
        proc = _run(cmd, timeout=timeout)
        out = (_decode(proc.stdout or b"") + "\n" + _decode(proc.stderr or b"")).strip()
        if out:
            logs.append(out)
        logs.append(f"Code retour : {proc.returncode}")
        return proc.returncode
    except Exception as e:
        logs.append(f"Erreur d'exécution : {e}")
        return 1


def _execute_task_dict(task: dict[str, Any]) -> tuple[int, str]:
    """Exécute réellement les commandes Windows d'administration du service PostgreSQL."""
    action = str(task.get("action") or "")
    svc = str(task.get("service_name") or SERVICE_NAME)
    logs: list[str] = []

    if action == "install":
        pg_ctl = str(task["pg_ctl"])
        pgdata = str(task["pgdata"])
        pginstall = str(task["pginstall"])
        account = str(task.get("service_account") or SERVICE_ACCOUNT)
        sddl = str(task.get("sddl") or _SERVICE_SDDL)

        _run_step(
            ["icacls", pgdata, "/grant", f"{NETWORK_SERVICE_SID}:(OI)(CI)F", "/T", "/C", "/Q"],
            logs, "[1/5] Droits NetworkService sur pgdata",
        )
        _run_step(
            ["icacls", pginstall, "/grant", f"{NETWORK_SERVICE_SID}:(OI)(CI)RX", "/T", "/C", "/Q"],
            logs, "[1/5] Droits NetworkService sur pginstall",
        )
        rc = _run_step(
            [pg_ctl, "register", "-N", svc, "-U", account, "-D", pgdata, "-S", "auto", "-w"],
            logs, "[2/5] Enregistrement du service (pg_ctl register)",
        )
        if rc != 0:
            return 2, "\n".join(logs)

        _run_step(
            ["sc", "description", svc, "PostgreSQL embarque de GestionDeclarations"],
            logs, "[3/5] Description du service",
        )
        _run_step(
            ["sc", "failure", svc, "reset=", "86400", "actions=", "restart/5000/restart/10000/restart/30000"],
            logs, "[3/5] Récupération automatique sur incident",
        )
        _run_step(
            ["sc", "sdset", svc, sddl],
            logs, "[4/5] Droits démarrage/arrêt utilisateurs interactifs",
        )
        rc_start = _run_step(["net", "start", svc], logs, "[5/5] Démarrage du service")
        if rc_start != 0:
            return 3, "\n".join(logs)
        return 0, "\n".join(logs)

    if action == "uninstall":
        _run_step(["net", "stop", svc], logs, "[1/2] Arrêt du service")
        rc = _run_step(["sc", "delete", svc], logs, "[2/2] Suppression du service")
        return (0 if rc == 0 else 2), "\n".join(logs)

    if action == "start":
        rc = _run_step(["net", "start", svc], logs, "Démarrage du service")
        return (0 if rc == 0 else rc), "\n".join(logs)

    if action == "stop":
        rc = _run_step(["net", "stop", svc], logs, "Arrêt du service")
        return (0 if rc in (0, 2) else rc), "\n".join(logs)

    return 1, f"Action inconnue : {action}"


def run_elevated_task_cli(task_json_path: str) -> int:
    """Point d'entrée exécuté dans le processus élevé UAC (`--pg-service-elevated`)."""
    p = Path(task_json_path)
    task = json.loads(p.read_text(encoding="utf-8"))
    code, log_text = _execute_task_dict(task)
    log_path = task.get("log_file")
    exit_path = task.get("exit_file")
    if log_path:
        try:
            Path(log_path).write_text(log_text, encoding="utf-8")
        except Exception:
            pass
    if exit_path:
        try:
            Path(exit_path).write_text(str(code), encoding="utf-8")
        except Exception:
            pass
    return code


def _write_manual_script(task: dict[str, Any]) -> Path:
    """Génère un script `.cmd` autonome à lancer manuellement en Administrateur en cas de blocage UAC/AV."""
    action = str(task.get("action") or "")
    svc = str(task.get("service_name") or SERVICE_NAME)
    lines = ["@echo off", "chcp 65001 >nul"]
    if action == "install":
        pg_ctl = str(task["pg_ctl"])
        pgdata = str(task["pgdata"])
        pginstall = str(task["pginstall"])
        account = str(task.get("service_account") or SERVICE_ACCOUNT)
        sddl = str(task.get("sddl") or _SERVICE_SDDL)
        lines += [
            f'icacls "{pgdata}" /grant "{NETWORK_SERVICE_SID}:(OI)(CI)F" /T /C /Q',
            f'icacls "{pginstall}" /grant "{NETWORK_SERVICE_SID}:(OI)(CI)RX" /T /C /Q',
            f'"{pg_ctl}" register -N "{svc}" -U "{account}" -D "{pgdata}" -S auto -w',
            f'sc description "{svc}" "PostgreSQL embarque de GestionDeclarations"',
            f'sc failure "{svc}" reset= 86400 actions= restart/5000/restart/10000/restart/30000',
            f'sc sdset "{svc}" "{sddl}"',
            f'net start "{svc}"',
        ]
    elif action == "uninstall":
        lines += [
            f'net stop "{svc}"',
            f'sc delete "{svc}"',
        ]
    elif action == "start":
        lines.append(f'net start "{svc}"')
    elif action == "stop":
        lines.append(f'net stop "{svc}"')
    lines.append("pause")

    dest_dir = STABLE_PGINSTALL.parent
    dest_dir.mkdir(parents=True, exist_ok=True)
    script_path = dest_dir / "pg_service_admin.cmd"
    script_path.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    return script_path


def _pick_elevation_target(task_file: Path) -> tuple[str, str, str, int]:
    """Retourne `(lpFile, lpParameters, lpDirectory, nShow)` sans passer par `cmd.exe`."""
    exe = Path(sys.executable).resolve()
    if getattr(sys, "frozen", False):
        return str(exe), f'--pg-service-elevated "{task_file}"', str(exe.parent), 1  # SW_SHOWNORMAL (GUI EXE sans console)

    pythonw = exe.parent / "pythonw.exe"
    if pythonw.exists():
        target = pythonw
        n_show = 1  # SW_SHOWNORMAL sans fenêtre console
    else:
        target = exe
        n_show = 0  # SW_HIDE pour python.exe
    script = Path(__file__).resolve()
    return str(target), f'"{script}" --pg-service-elevated "{task_file}"', str(target.parent), n_show


def _run_elevated_task(task: dict[str, Any], timeout: int = 180) -> tuple[int, str]:
    """Exécute la tâche d'administration service (direct si déjà admin, sinon via UAC sur notre exécutable)."""
    if is_user_admin():
        return _execute_task_dict(task)

    import ctypes
    from ctypes import wintypes

    work_dir = config_manager.APP_DIR / "pgserver" / "_elevated"
    work_dir.mkdir(parents=True, exist_ok=True)
    uid = uuid.uuid4().hex[:10]
    task_file = work_dir / f"task_{uid}.json"
    log_file = work_dir / f"log_{uid}.txt"
    exit_file = work_dir / f"exit_{uid}.txt"

    payload = dict(task)
    payload["log_file"] = str(log_file)
    payload["exit_file"] = str(exit_file)
    task_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    lp_file, lp_params, lp_dir, n_show = _pick_elevation_target(task_file)

    class SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("fMask", ctypes.c_ulong),
            ("hwnd", wintypes.HWND),
            ("lpVerb", wintypes.LPCWSTR),
            ("lpFile", wintypes.LPCWSTR),
            ("lpParameters", wintypes.LPCWSTR),
            ("lpDirectory", wintypes.LPCWSTR),
            ("nShow", ctypes.c_int),
            ("hInstApp", wintypes.HINSTANCE),
            ("lpIDList", ctypes.c_void_p),
            ("lpClass", wintypes.LPCWSTR),
            ("hkeyClass", wintypes.HKEY),
            ("dwHotKey", wintypes.DWORD),
            ("hIconOrMonitor", wintypes.HANDLE),
            ("hProcess", wintypes.HANDLE),
        ]

    SEE_MASK_NOCLOSEPROCESS = 0x00000040
    SEE_MASK_NOASYNC = 0x00000100
    SEE_MASK_FLAG_NO_UI = 0x00000400

    sei = SHELLEXECUTEINFOW()
    sei.cbSize = ctypes.sizeof(sei)
    sei.fMask = SEE_MASK_NOCLOSEPROCESS | SEE_MASK_NOASYNC | SEE_MASK_FLAG_NO_UI
    sei.lpVerb = "runas"
    sei.lpFile = lp_file
    sei.lpParameters = lp_params
    sei.lpDirectory = lp_dir
    sei.nShow = n_show

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(SHELLEXECUTEINFOW)]
    shell32.ShellExecuteExW.restype = wintypes.BOOL

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    ole32 = ctypes.windll.ole32  # type: ignore[attr-defined]
    com_rc = ole32.CoInitializeEx(None, 0x2 | 0x4)  # COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE
    try:
        if not shell32.ShellExecuteExW(ctypes.byref(sei)):
            err = ctypes.get_last_error() or 1
            for f in (task_file, log_file, exit_file):
                f.unlink(missing_ok=True)
            if err == 1223:
                return 1223, "Élévation administrateur refusée par l'utilisateur."
            fallback = _write_manual_script(task)
            return -err, (
                f"Élévation administrateur bloquée par Windows ou l'antivirus (code {err}).\n\n"
                f"Script prêt généré : {fallback}\n"
                "Faites un clic droit sur ce fichier → « Exécuter en tant qu'administrateur », "
                "puis cliquez sur « ↻ »."
            )

        if sei.hProcess:
            kernel32.WaitForSingleObject(sei.hProcess, timeout * 1000)
            proc_code = wintypes.DWORD(1)
            kernel32.GetExitCodeProcess(sei.hProcess, ctypes.byref(proc_code))
            kernel32.CloseHandle(sei.hProcess)
            code = proc_code.value
        else:
            code = 1
    finally:
        if com_rc in (0, 1):
            ole32.CoUninitialize()

    log = ""
    try:
        if exit_file.exists():
            code = int(exit_file.read_text(encoding="utf-8").strip())
    except Exception:
        pass
    try:
        if log_file.exists():
            log = log_file.read_text(encoding="utf-8", errors="replace")
    except Exception:
        pass
    for f in (task_file, log_file, exit_file):
        try:
            f.unlink(missing_ok=True)
        except Exception:
            pass
    return code, log


# ─────────────────────────────────────────────────────────────────────────────
# Arrêt de l'instance embarquée lancée par l'application
# ─────────────────────────────────────────────────────────────────────────────

def stop_embedded_instance() -> None:
    """Libère les connexions et arrête l'instance PostgreSQL lancée par l'application."""
    try:
        import database_pg
        for engine in list(database_pg.DatabaseManager._engine_cache.values()):
            try:
                engine.dispose()
            except Exception:
                pass
        database_pg.DatabaseManager._engine_cache.clear()
        database_pg.DatabaseManager._session_cache.clear()
        if not getattr(database_pg, "_pg_service_mode", False):
            database_pg._pg_atexit_stop()
        database_pg._pg_server = None
    except Exception as e:
        logger.debug(f"stop_embedded_instance: {e}")


# ─────────────────────────────────────────────────────────────────────────────
# Installation / désinstallation / pilotage
# ─────────────────────────────────────────────────────────────────────────────

def prepare_data_dir(listen_all: bool, port: int) -> None:
    """Initialise si nécessaire le cluster et applique la configuration réseau du mode choisi."""
    import database_pg as dbp

    bin_dir = ensure_stable_binaries()
    PG_DATA.mkdir(parents=True, exist_ok=True)
    if not (PG_DATA / "PG_VERSION").exists():
        class _PsShim:
            POSTGRES_BIN_PATH = bin_dir
        dbp._pg_initdb(_PsShim, PG_DATA)
    dbp._optimize_pgconf(PG_DATA)
    dbp._configure_pg_for_mode(PG_DATA, listen_all=listen_all, port=port)
    _force_port(port)
    if listen_all:
        try:
            dbp._write_pg_hba_network_rules(PG_DATA, dbname=dbp.DB_NAME)
        except Exception as e:
            logger.warning(f"prepare_data_dir: pg_hba.conf : {e}")


def _force_port(port: int) -> None:
    """Fixe explicitement `port = N` dans postgresql.conf (port connu du service)."""
    conf = PG_DATA / "postgresql.conf"
    if not conf.exists():
        return
    lines = conf.read_text(encoding="utf-8").splitlines()
    out, found = [], False
    for line in lines:
        s = line.strip()
        if s.startswith("port") and not s.startswith("port_") and "=" in s:
            out.append(f"port = {port}    # GestionDeclarations")
            found = True
        else:
            out.append(line)
    if not found:
        out.append(f"port = {port}    # GestionDeclarations")
    conf.write_text("\n".join(out) + "\n", encoding="utf-8")


def install_service(listen_all: bool = False, port: int = 5432) -> tuple[bool, str]:
    """Installe et démarre le service Windows PostgreSQL (élévation UAC requise)."""
    if not is_supported():
        return False, "Le service PostgreSQL n'est disponible que sous Windows."
    if is_service_installed():
        return True, "Le service est déjà installé."

    try:
        stop_embedded_instance()
        prepare_data_dir(listen_all=listen_all, port=port)
        bin_dir = ensure_stable_binaries()
    except Exception as e:
        logger.error(f"install_service (préparation): {e}", exc_info=True)
        return False, f"Préparation impossible : {e}"

    pg_ctl = str(_bin_exe(bin_dir, "pg_ctl"))
    task: dict[str, Any] = {
        "action": "install",
        "service_name": SERVICE_NAME,
        "service_account": SERVICE_ACCOUNT,
        "pg_ctl": pg_ctl,
        "pgdata": str(PG_DATA),
        "pginstall": str(STABLE_PGINSTALL),
        "sddl": _SERVICE_SDDL,
    }
    code, log = _run_elevated_task(task)
    if code < 0:
        return False, log
    if code == 1223:
        return False, "Installation annulée : l'élévation administrateur a été refusée."
    if code == 2:
        return False, f"Échec de l'enregistrement du service (pg_ctl register).\n\n{log}"
    if code == 3:
        _update_settings(pg_service_installed=True, pg_service_port=port)
        return False, f"Service installé mais non démarré.\n\n{log}"
    if code != 0:
        return False, f"Échec de l'installation (code {code}).\n\n{log}"

    _update_settings(pg_service_installed=True, pg_service_port=port)
    if not wait_for_port(port, timeout=30):
        return True, f"Service installé, mais le port {port} ne répond pas encore."
    logger.info(f"Service {SERVICE_NAME} installé et démarré (port {port}).")
    return True, f"Service « {SERVICE_NAME} » installé et démarré (port {port})."


def uninstall_service() -> tuple[bool, str]:
    """Arrête et supprime le service Windows PostgreSQL (élévation UAC requise)."""
    if not is_supported():
        return False, "Non disponible sur ce système."
    if not is_service_installed():
        _update_settings(pg_service_installed=False)
        return True, "Le service n'est pas installé."
    try:
        stop_embedded_instance()
    except Exception:
        pass
    code, log = _run_elevated_task({"action": "uninstall", "service_name": SERVICE_NAME})
    if code < 0:
        return False, log
    if code == 1223:
        return False, "Désinstallation annulée : l'élévation administrateur a été refusée."
    if code != 0:
        return False, f"Échec de la suppression du service (code {code}).\n\n{log}"
    _update_settings(pg_service_installed=False)
    # Supprimer d'éventuels verrous laissés par l'arrêt du service
    try:
        pid = PG_DATA / "postmaster.pid"
        if pid.exists() and not wait_for_port(get_service_port(), timeout=1):
            pid.unlink()
    except Exception:
        pass
    return True, f"Service « {SERVICE_NAME} » supprimé."


def start_service(timeout: float = 30.0) -> tuple[bool, str]:
    """Démarre le service (sans élévation grâce au SDDL ; repli UAC sinon)."""
    st = service_status()
    if st == STATUS_NOT_INSTALLED:
        return False, "Service non installé."
    if st == STATUS_RUNNING:
        return True, "Service déjà démarré."
    proc = _run(["sc", "start", SERVICE_NAME], timeout=20)
    if proc.returncode not in (0, 1056):  # 1056 = déjà démarré
        code, log = _run_elevated_task({"action": "start", "service_name": SERVICE_NAME})
        if code < 0:
            return False, log
        if code == 1223:
            return False, "Démarrage annulé : l'élévation administrateur a été refusée."
        if code not in (0, 2):
            return False, f"Démarrage impossible (code {code}).\n{log}"
    if wait_for_port(get_service_port(), timeout=timeout):
        return True, "Service démarré."
    return False, "Le service ne répond pas après démarrage."


def stop_service() -> tuple[bool, str]:
    """Arrête le service (sans élévation grâce au SDDL ; repli UAC sinon)."""
    st = service_status()
    if st == STATUS_NOT_INSTALLED:
        return False, "Service non installé."
    if st == STATUS_STOPPED:
        return True, "Service déjà arrêté."
    proc = _run(["sc", "stop", SERVICE_NAME], timeout=20)
    if proc.returncode not in (0, 1062):  # 1062 = non démarré
        code, log = _run_elevated_task({"action": "stop", "service_name": SERVICE_NAME})
        if code < 0:
            return False, log
        if code == 1223:
            return False, "Arrêt annulé : l'élévation administrateur a été refusée."
        if code != 0:
            return False, f"Arrêt impossible (code {code}).\n{log}"
    for _ in range(30):
        if service_status() == STATUS_STOPPED:
            return True, "Service arrêté."
        time.sleep(1)
    return False, "Le service ne s'est pas arrêté dans le délai imparti."


def reconfigure_service(listen_all: bool, port: int) -> tuple[bool, str]:
    """Applique un changement de mode (local / réseau) ou de port puis redémarre le service."""
    if not is_service_installed():
        return False, "Service non installé."
    ok, msg = stop_service()
    if not ok:
        return False, msg
    try:
        prepare_data_dir(listen_all=listen_all, port=port)
    except Exception as e:
        return False, f"Reconfiguration impossible : {e}"
    _update_settings(pg_service_port=port)
    return start_service()


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--pg-service-elevated":
        raise SystemExit(run_elevated_task_cli(sys.argv[2]))
