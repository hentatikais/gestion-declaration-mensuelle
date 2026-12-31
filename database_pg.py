#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""
database_pg.py
==============
DatabaseManager PostgreSQL embarque via pgserver.
Remplace database.py (SQLite) avec une interface identique.

Installation :
    pip install pgserver psycopg2-binary sqlalchemy

Usage :
    # Dans gui_app.py, remplacer :
    #   from database import DatabaseManager
    # par :
    #   from database_pg import DatabaseManager
"""

import os
import atexit
import platform
import threading
import subprocess
import shutil
import sys
import logging as _logging
from pathlib import Path
from typing import Optional, Any

_boot_log = _logging.getLogger("database_pg.boot")

# ── Fix pgserver sous Nuitka ──────────────────────────────────────────────────
def _setup_pgserver_nuitka() -> None:
    """
    Sous Nuitka standalone, pgserver._commands.POSTGRES_BIN_PATH est calculé via
    Path(__file__).parent / 'pginstall' / 'bin' — invalide dans un bundle Nuitka.

    Séquence :
      1. Localiser pginstall/bin/postgres.exe dans le .dist (copié par build_nuitka.py)
      2. Si premier lancement : copier pginstall/ vers APPDATA (installation silencieuse)
      3. Monkey-patcher pgserver._commands.POSTGRES_BIN_PATH AVANT tout usage
    """
    if not getattr(sys, "frozen", False):
        return  # mode dev : __file__ est valide

    try:
        import pgserver
    except ImportError:
        return

    if platform.system() == "Windows":
        import multiprocessing
        multiprocessing.freeze_support()

    appdata  = Path(os.environ.get("APPDATA", Path.home()))
    dest_bin = appdata / "GestionDeclarations" / "pgserver" / "pginstall" / "bin"

    # ── Étape 1 : copier pginstall/ vers APPDATA si absent ───────────────────
    if not (dest_bin / "postgres.exe").exists():
        exe_dir = Path(sys.executable).parent
        # Essayer chemin Nuitka/Dev, puis chemin PyInstaller (_internal)
        src = exe_dir / "pgserver" / "pginstall"
        if not src.exists():
            src = exe_dir / "_internal" / "pgserver" / "pginstall"
            
        if not src.exists():
            raise RuntimeError(
                f"[WinError 3] Le chemin d'accès spécifié est introuvable: '{src / 'bin'}'\n\n"
                "Les binaires PostgreSQL sont absents de la distribution.\n"
                "Relancez build_nuitka.py ou PyInstaller pour régénérer l'installation."
            )
        dest_root = dest_bin.parent          # …/pgserver/pginstall
        dest_root.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copytree(str(src), str(dest_root))
            _boot_log.info(f"pginstall copié : {src} → {dest_root}")
        except Exception as e:
            shutil.rmtree(str(dest_root), ignore_errors=True)
            raise RuntimeError(f"Échec copie pginstall vers APPDATA : {e}") from e

    # ── Étape 2 : monkey-patch POSTGRES_BIN_PATH avant tout usage ────────────
    # pgserver._commands.POSTGRES_BIN_PATH est figé à l'import via Path(__file__).parent
    # On le remplace et on recrée toutes les fonctions de commande (pg_ctl, initdb…)
    import pgserver._commands as _cmds
    _cmds.POSTGRES_BIN_PATH = dest_bin

    # Reconstruire les wrappers de commandes avec le bon chemin
    _cmds.__all__.clear()
    for exe_path in sorted(dest_bin.iterdir()):
        if exe_path.is_file() and exe_path.suffix in (".exe", ""):
            fn_name = exe_path.stem          # pg_ctl.exe → pg_ctl
            setattr(_cmds, fn_name, _cmds.create_command_function(exe_path.name))
            _cmds.__all__.append(fn_name)

    # Propager dans postgres_server si déjà importé
    try:
        import pgserver.postgres_server as _ps
        _ps.POSTGRES_BIN_PATH = dest_bin
        for _sym in ("pg_ctl", "initdb", "pg_dump"):
            if hasattr(_cmds, _sym):
                setattr(_ps, _sym, getattr(_cmds, _sym))
    except Exception as e:
        _boot_log.warning(f"_setup_pgserver_nuitka patch: {e}")

    _boot_log.info(f"pgserver patché → {dest_bin}")


_setup_pgserver_nuitka()

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import logging as _logging
try:
    from logger import app_logger as logger  # type: ignore[import-not-found]
except ImportError:
    logger = _logging.getLogger("database_pg")
    if not logger.handlers and not _logging.getLogger().handlers:
        logger.addHandler(_logging.StreamHandler())


# ── Dossier persistant ──────────────────────────────────────────────────────
from config_manager import APP_DIR

PG_DATA  = APP_DIR / "pgdata"          # repertoire de donnees PostgreSQL
DB_NAME  = "declarations"              # nom de la base


# ── Singleton pgserver ──────────────────────────────────────────────────────
_pg_server   = None
_pg_atexit_stop_pg0: Any = None
_pg_lock     = threading.Lock()
_pg_service_mode = False  # True si PostgreSQL tourne via le service Windows (ne pas l'arrêter à la fermeture)


def _kill_stale_postgres() -> None:
    """Tue les processus postgres zombies et supprime les fichiers verrous.

    Appele systematiquement AVANT chaque tentative de demarrage pg_ctl.
    Garantit qu un crash ou redemarrage brutal n empeche pas le relancement.
    """
    import subprocess
    import time

    if platform.system() == "Windows":
        # Tuer uniquement le processus PostgreSQL lié à notre PG_DATA (via postmaster.pid)
        pid_file = PG_DATA / "postmaster.pid"
        stale_pid: Optional[int] = None
        if pid_file.exists():
            try:
                first_line = pid_file.read_text(encoding="utf-8", errors="ignore").splitlines()[0].strip()
                if first_line.isdigit():
                    stale_pid = int(first_line)
            except Exception:
                stale_pid = None
        if stale_pid is not None and stale_pid > 0:
            result = subprocess.run(
                ["taskkill", "/F", "/PID", str(stale_pid), "/T"],
                capture_output=True, creationflags=0x08000000
            )
            if result.returncode == 0:
                logger.info(f"Processus postgres.exe orphelin (PID {stale_pid}) arrêté via taskkill.")
                time.sleep(1.5)

    # Supprimer les fichiers verrous qui bloquent pg_ctl start
    for fname in ("postmaster.pid", "postmaster.opts"):
        p = PG_DATA / fname
        if p.exists():
            try:
                p.unlink()
                logger.info(f"Verrou supprime : {fname}")
            except Exception as e:
                logger.warning(f"Impossible supprimer {fname}: {e}")

    # Le dossier "log" de pgdata est un repertoire, pas un fichier - ne pas supprimer
    log_p = PG_DATA / "log"
    if log_p.exists() and log_p.is_file():
        try:
            log_p.unlink()
            logger.info("Fichier log supprime.")
        except Exception as e:
            logger.warning(f"Impossible supprimer log: {e}")


def _optimize_pgconf(pgdata: Path) -> None:
    """
    Injecte des parametres PostgreSQL pour demarrage/arret rapides.
    Applique uniquement si PG_VERSION existe (apres initdb).
    Ne touche pas aux parametres reseau (listen_addresses, port).
    """
    conf_file = pgdata / "postgresql.conf"
    if not conf_file.exists():
        return
    try:
        content = conf_file.read_text(encoding="utf-8")
        if "# GD_PERF_V3" in content:
            return
        
        import re
        # Commenter toute definition existante des parametres qu on va optimiser
        keys = [
            "max_connections", "shared_buffers", "fsync", "synchronous_commit",
            "full_page_writes", "wal_level", "autovacuum",
            "max_wal_senders", "wal_writer_delay", "commit_delay",
        ]
        for k in keys:
            pattern = rf'^\s*{k}\s*=.*$'
            content = re.sub(pattern, rf'# {k} = (overridden by GD)', content, flags=re.MULTILINE)

        perf_params = """
# GD_PERF_V3 - Parametres fiabilite & performance GestionDeclarations
fsync = on                         # durabilite disque (protection coupure courant)
synchronous_commit = on            # integrite transactionnelle garantie
full_page_writes = on              # protection contre pages partiellement ecrites
wal_level = replica                # compatible outils standard
checkpoint_completion_target = 0.9
shared_buffers = 32MB              # reduit (app locale)
work_mem = 4MB
maintenance_work_mem = 32MB
max_connections = 100              # marge pour tabs/threads
autovacuum = on                    # entretien automatique des tables/index
"""
        conf_file.write_text(content + "\n" + perf_params, encoding="utf-8")
        logger.info("postgresql.conf optimise (V3 - durabilite activee, 100 connections).")
    except Exception as e:
        logger.warning(f"_optimize_pgconf: {e}")



def _pg_startupinfo():
    """Retourne un STARTUPINFO Windows caché, ou None sur Linux/macOS."""
    try:
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = subprocess.SW_HIDE
        return si
    except AttributeError:
        return None


def _pg_initdb(ps, pgdata: Path) -> None:
    """Initialise le cluster PostgreSQL via initdb si PG_VERSION est absent.

    Args:
        ps:     module pgserver.postgres_server (pour POSTGRES_BIN_PATH)
        pgdata: répertoire de données PostgreSQL
    Raises:
        FileNotFoundError: initdb introuvable
        RuntimeError:      initdb a retourné un code non-nul
    """
    if (pgdata / "PG_VERSION").exists():
        return  # déjà initialisé

    logger.info("pgdata absent ou non initialisé → initdb")
    initdb_path = ps.POSTGRES_BIN_PATH / "initdb.exe"
    if not initdb_path.exists():
        initdb_path = ps.POSTGRES_BIN_PATH / "initdb"
    if not initdb_path.exists():
        raise FileNotFoundError(f"initdb introuvable dans {ps.POSTGRES_BIN_PATH}")

    si = _pg_startupinfo()
    _run_kwargs_initdb: dict = {"timeout": 120, "capture_output": True}
    if si:
        _run_kwargs_initdb["startupinfo"] = si
    initdb_proc = subprocess.run(
        [str(initdb_path), "-D", str(pgdata),
         "--encoding=UTF8", "--auth=trust", "-U", "postgres"],
        **_run_kwargs_initdb,
    )
    proc = initdb_proc
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace")
        raise RuntimeError(f"initdb échoué (rc={proc.returncode}): {err}")
    logger.info("initdb terminé — cluster PostgreSQL initialisé")
    _optimize_pgconf(pgdata)


def _pg_run_start(pg_ctl_path: Path, pgdata: Path,
                  si, max_wait: int = 90) -> None:
    """Lance pg_ctl start dans un thread et attend postmaster.pid.

    Args:
        pg_ctl_path: chemin vers pg_ctl[.exe]
        pgdata:      répertoire de données
        si:          STARTUPINFO Windows (ou None)
        max_wait:    secondes max d'attente
    Raises:
        RuntimeError:  pg_ctl a retourné une erreur
        TimeoutError:  postmaster.pid non apparu dans le délai
    """
    import time as _time, threading
    pid_file    = pgdata / "postmaster.pid"
    start_error: list[str | None] = [None]

    def _thread():
        try:
            _run_kwargs_start: dict = {"timeout": 70, "capture_output": True}
            if si:
                _run_kwargs_start["startupinfo"] = si
            proc = subprocess.run(
                [str(pg_ctl_path), "start", "-D", str(pgdata), "-w", "-t", "60"],
                **_run_kwargs_start,
            )
            if proc.returncode != 0:
                start_error[0] = (
                    f"pg_ctl failed (rc={proc.returncode}): "
                    f"{proc.stderr.decode('utf-8', errors='replace')}"
                )
        except subprocess.TimeoutExpired:
            start_error[0] = "pg_ctl start timeout after 70s"
        except Exception as e:
            start_error[0] = str(e)

    threading.Thread(target=_thread, daemon=True).start()

    t0, ready = _time.time(), False
    while _time.time() - t0 < max_wait:
        _time.sleep(1)
        if pid_file.exists():
            ready = True
        if start_error[0]:
            raise RuntimeError(start_error[0])
        if ready:
            _time.sleep(2)
            break

    if not ready:
        raise TimeoutError(f"PostgreSQL n'a pas démarré après {max_wait}s")



def _pg_atexit_stop() -> None:
    """Arrêt forcé pgserver à la fermeture de l'application (atexit).

    Tente pg_ctl stop -m fast, puis kill via psutil si nécessaire.
    """
    if _pg_service_mode:
        return  # PostgreSQL est géré par le service Windows : ne jamais l'arrêter ici
    try:
        logger.info("pgserver : arrêt en cours (atexit)...")
    except Exception:
        pass  # logger peut être fermé à l'atexit
    try:
        import pgserver._commands as _cmds
        pg_ctl = _cmds.POSTGRES_BIN_PATH / "pg_ctl.exe"
        if not pg_ctl.exists():
            pg_ctl = _cmds.POSTGRES_BIN_PATH / "pg_ctl"
        if pg_ctl.exists():
            si = _pg_startupinfo()
            _pg_stop(pg_ctl, PG_DATA, si, timeout=10)
    except Exception as e:
        logger.debug(f"pg_ctl stop (atexit): {e}")
    # Fallback : kill direct via psutil
    try:
        import psutil as _psutil  # type: ignore[import-untyped]
        pgdata_str = str(PG_DATA)
        for proc in _psutil.process_iter(attrs=["name", "cmdline"]):
            try:
                name    = (proc.info.get("name") or "").lower()
                cmdline = " ".join(proc.info.get("cmdline") or [])
                if "postgres" in name and pgdata_str in cmdline:
                    proc.kill()
            except (_psutil.NoSuchProcess, _psutil.AccessDenied):
                pass
    except Exception as e:
        logger.debug(f"pgserver psutil kill (atexit): {e}")
    try:
        pid = PG_DATA / "postmaster.pid"
        if pid.exists():
            pid.unlink()
    except OSError as e:
        logger.debug(f"pgserver pid_file (atexit): {e}")


def _pg_stop(pg_ctl_path: Path, pgdata: Path, si, timeout: int = 35) -> None:
    """Arrête PostgreSQL via pg_ctl stop -m fast.

    Args:
        pg_ctl_path: chemin vers pg_ctl[.exe]
        pgdata:      répertoire de données
        si:          STARTUPINFO Windows (ou None)
        timeout:     secondes max d'attente
    """
    subprocess.run(
        [str(pg_ctl_path), "stop", "-D", str(pgdata),
         "-m", "fast", "-w", "-t", str(max(1, timeout - 5))],
        timeout=timeout,
        capture_output=True,
        **({"startupinfo": si} if si else {}),
    )
    logger.info("PostgreSQL arrêté")


DEFAULT_PG_NETWORK_ROLE = "gd_client"
# Sous-réseaux autorisés par défaut en mode serveur (pas de 0.0.0.0/0 ni ::/0) :
# - 100.64.0.0/10        : Tailscale IPv4 (CGNAT)
# - fd7a:115c:a1e0::/48  : Tailscale IPv6 (MagicDNS)
# - 26.0.0.0/8           : Radmin VPN
# - 192.168.0.0/16, 10.0.0.0/8, 172.16.0.0/12 : LAN / Wi-Fi privé (RFC 1918)
# Surchargeable dans settings.json via "pg_allowed_cidrs": ["100.64.0.0/10", ...]
DEFAULT_PG_ALLOWED_CIDRS: tuple[str, ...] = (
    "100.64.0.0/10",
    "fd7a:115c:a1e0::/48",
    "26.0.0.0/8",
    "192.168.0.0/16",
    "10.0.0.0/8",
    "172.16.0.0/12",
)


def _load_settings_dict() -> dict:
    """Lit settings.json de manière tolérante (retourne {} si absent ou invalide)."""
    import json
    settings_path = APP_DIR / "settings.json"
    try:
        if settings_path.exists():
            data = json.loads(settings_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception as e:
        logger.debug(f"_load_settings_dict: lecture impossible ({e})")
    return {}


def _get_network_pg_role() -> str:
    """Retourne le nom du rôle PostgreSQL non super-utilisateur dédié aux postes distants."""
    import re
    raw = str(_load_settings_dict().get("db_network_user", DEFAULT_PG_NETWORK_ROLE) or "").strip()
    if re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", raw) and raw != "postgres":
        return raw
    if raw and raw != DEFAULT_PG_NETWORK_ROLE:
        logger.warning(
            f"db_network_user invalide ou interdit ('{raw}') — utilisation du rôle '{DEFAULT_PG_NETWORK_ROLE}'."
        )
    return DEFAULT_PG_NETWORK_ROLE


def _get_allowed_pg_cidrs() -> list[str]:
    """Retourne la liste validée des plages CIDR autorisées dans pg_hba.conf."""
    import ipaddress
    cfg = _load_settings_dict()
    raw_list = cfg.get("pg_allowed_cidrs")
    candidates = raw_list if isinstance(raw_list, list) and raw_list else list(DEFAULT_PG_ALLOWED_CIDRS)
    valid: list[str] = []
    for item in candidates:
        s = str(item).strip()
        if not s:
            continue
        try:
            net = ipaddress.ip_network(s, strict=False)
            norm = str(net)
            if norm not in valid:
                valid.append(norm)
        except ValueError:
            logger.warning(f"pg_allowed_cidrs : plage CIDR ignorée (invalide) : {s!r}")
    if "100.64.0.0/10" in valid and "fd7a:115c:a1e0::/48" not in valid:
        valid.insert(valid.index("100.64.0.0/10") + 1, "fd7a:115c:a1e0::/48")
    return valid or list(DEFAULT_PG_ALLOWED_CIDRS)


def _write_pg_hba_network_rules(
    pgdata: Path,
    dbname: str = DB_NAME,
    role: Optional[str] = None,
    cidrs: Optional[list[str]] = None,
) -> list[str]:
    """Écrit (ou met à jour) les règles réseau dans pg_hba.conf de manière idempotente.

    Remplace tout ancien bloc `# GD_NETWORK_AUTH` (y compris les anciennes règles
    ouvertes `0.0.0.0/0` et `::/0`) par des règles restreintes à `dbname`, `role`
    (non super-utilisateur) et aux sous-réseaux `cidrs` en `scram-sha-256`.
    """
    hba = pgdata / "pg_hba.conf"
    if not hba.exists():
        return []

    target_role = role or _get_network_pg_role()
    target_cidrs = cidrs if cidrs is not None else _get_allowed_pg_cidrs()
    lines = hba.read_text(encoding="utf-8").splitlines()

    # Supprimer un éventuel ancien bloc (# GD_NETWORK_AUTH_START..END ou format historique)
    cleaned: list[str] = []
    i = 0
    in_delimited = False
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped == "# GD_NETWORK_AUTH_START":
            in_delimited = True
            i += 1
            continue
        if in_delimited:
            if stripped == "# GD_NETWORK_AUTH_END":
                in_delimited = False
            i += 1
            continue
        if stripped.startswith("# GD_NETWORK_AUTH"):
            # Ancien format : commentaire + lignes 0.0.0.0/0 et ::/0 juste après
            i += 1
            while i < len(lines):
                nxt = lines[i].strip()
                if nxt.startswith("host") and ("0.0.0.0/0" in nxt or "::/0" in nxt):
                    i += 1
                else:
                    break
            continue
        cleaned.append(line)
        i += 1

    # Retirer les lignes vides en fin de fichier avant d'ajouter le bloc propre
    while cleaned and not cleaned[-1].strip():
        cleaned.pop()

    block = [
        "",
        "# GD_NETWORK_AUTH_START",
        f"# GD_NETWORK_AUTH — connexions distantes (mode serveur) : rôle '{target_role}' sur '{dbname}'",
    ]
    for cidr in target_cidrs:
        block.append(f"host    {dbname:<15} {target_role:<15} {cidr:<23} scram-sha-256")
    block.append("# GD_NETWORK_AUTH_END")

    hba.write_text("\n".join(cleaned + block) + "\n", encoding="utf-8")
    logger.info(
        f"pg_hba.conf : accès distant limité au rôle '{target_role}' sur '{dbname}' "
        f"({len(target_cidrs)} sous-réseaux : {', '.join(target_cidrs)})."
    )
    return target_cidrs


def _ensure_network_role(conn, role: str, password: str, dbname: str = DB_NAME) -> None:
    """Crée ou met à jour le rôle dédié non super-utilisateur pour les postes distants."""
    cur = conn.cursor()
    try:
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,))
        exists = cur.fetchone() is not None
        if exists:
            cur.execute(
                f'ALTER ROLE "{role}" WITH NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT LOGIN PASSWORD %s',
                (password,),
            )
        else:
            cur.execute(
                f'CREATE ROLE "{role}" WITH NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT LOGIN PASSWORD %s',
                (password,),
            )
        # Accorder CONNECT si la base existe déjà (sinon fait dans _grant_network_role_table_privileges)
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (dbname,))
        if cur.fetchone() is not None:
            cur.execute(f'GRANT CONNECT ON DATABASE "{dbname}" TO "{role}"')
        logger.info(f"Rôle réseau non super-utilisateur '{role}' configuré (base '{dbname}').")
    finally:
        cur.close()


def _grant_network_role_table_privileges(engine, dbname: str = DB_NAME) -> None:
    """Accorde au rôle réseau dédié les droits CRUD sur le schéma public de la base cible."""
    role = _get_network_pg_role()
    stmts = [
        f'GRANT CONNECT ON DATABASE "{dbname}" TO "{role}"',
        f'GRANT USAGE ON SCHEMA public TO "{role}"',
        f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO "{role}"',
        f'GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO "{role}"',
        f'ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO "{role}"',
        f'ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO "{role}"',
    ]
    try:
        with engine.begin() as conn:
            for stmt in stmts:
                conn.execute(text(stmt))
        logger.info(f"Privilèges CRUD accordés au rôle '{role}' sur '{dbname}.public'.")
    except Exception as e:
        logger.warning(f"Attribution des privilèges au rôle '{role}' incomplète : {e}")


def _secure_network_access(pgdata: Path, candidate_ports: tuple = (5432,)) -> str:
    """
    🔒 Sécurise l'accès réseau à PostgreSQL avant d'autoriser les connexions
    distantes (mode serveur) :
    - applique le mot de passe fort sur 'postgres' (réservé au local 127.0.0.1),
    - crée/met à jour le rôle dédié non super-utilisateur (par défaut 'gd_client')
      limité à la base 'declarations',
    - écrit dans pg_hba.conf uniquement les sous-réseaux CIDR autorisés en
      scram-sha-256 pour ce rôle dédié (aucune règle 0.0.0.0/0 ni ::/0).

    Échoue silencieusement (log warning) sans bloquer le démarrage.
    Retourne le mot de passe réseau (généré/mémorisé via config_manager).
    """
    import config_manager
    pw = config_manager.get_or_create_pg_network_password()
    net_role = _get_network_pg_role()

    try:
        _write_pg_hba_network_rules(pgdata, dbname=DB_NAME, role=net_role)
    except Exception as e:
        logger.warning(f"_secure_network_access: pg_hba.conf non modifie : {e}")

    try:
        conf = pgdata / "postgresql.conf"
        if conf.exists():
            content = conf.read_text(encoding="utf-8")
            if "# GD_PASSWORD_ENC" not in content:
                content += "\n# GD_PASSWORD_ENC\npassword_encryption = scram-sha-256\n"
                conf.write_text(content, encoding="utf-8")
    except Exception as e:
        logger.warning(f"_secure_network_access: password_encryption non configure : {e}")

    import psycopg2  # type: ignore[import-untyped]
    connected = False
    for port in dict.fromkeys(candidate_ports):  # dédoublonne en gardant l'ordre
        try:
            conn = psycopg2.connect(host="127.0.0.1", port=port, dbname="postgres",
                                     user="postgres", password="", connect_timeout=5)
            conn.autocommit = True
            cur = conn.cursor()
            cur.execute("ALTER USER postgres WITH PASSWORD %s", (pw,))
            cur.close()
            _ensure_network_role(conn, net_role, pw, dbname=DB_NAME)
            cur = conn.cursor()
            cur.execute("SELECT pg_reload_conf()")
            cur.close()
            conn.close()
            logger.info(
                f"Mot de passe reseau applique (postgres local + role distant '{net_role}', port {port})."
            )
            connected = True
            break
        except Exception as e:
            logger.debug(f"_secure_network_access: port {port} indisponible : {e}")

    if not connected:
        logger.warning(
            "_secure_network_access: impossible de se connecter pour definir le "
            "mot de passe reseau (ports essayes : " + str(candidate_ports) + "). "
            "L'ecoute reseau restera potentiellement non protegee par mot de passe."
        )
        return pw

    return pw


def _start_pgserver(listen_all: bool = False):  # -> MockServer
    """Démarre (ou récupère) le serveur PostgreSQL embarqué.

    Délègue à trois sous-fonctions ou utilise pg0-embedded en fallback.
    """
    global _pg_server, _pg_service_mode
    with _pg_lock:
        if _pg_server is not None:
            return _pg_server

        # ── Port cible (mode serveur uniquement) ─────────────────────────
        _server_port = 5432
        if listen_all:
            try:
                import json as _json
                _sf = APP_DIR / "settings.json"
                if _sf.exists():
                    _server_port = int(
                        _json.loads(_sf.read_text(encoding="utf-8"))
                        .get("db_server_port", 5432)
                    )
            except Exception:
                pass

        # ── Tentative d'import de pgserver ───────────────────────────────
        _ps = None
        has_pgserver = False
        try:
            import pgserver.postgres_server as _ps
            has_pgserver = True
        except ImportError:
            pass

        # ── Objet serveur commun ────────────────────────────────────────
        class MockServer:
            """Représente le serveur PostgreSQL démarré (port + URI)."""
            def __init__(self, port: int, password: str = "", pg_obj=None):
                self._gd_server_port = port
                self._gd_password = password
                self._pg_obj = pg_obj
            def get_uri(self, user: str) -> str:
                """Retourne uri."""
                pw_part = f":{self._gd_password}" if self._gd_password else ""
                return f"postgresql://{user}{pw_part}@localhost:{self._gd_server_port}/declarations"

        # ── Service Windows PostgreSQL installé : se connecter sans lancer pg_ctl ──
        try:
            import pg_service_manager as _svc
            _svc_state = _svc.service_status() if _svc.is_supported() else _svc.STATUS_NOT_INSTALLED
        except Exception as _svc_e:
            logger.debug(f"Service PostgreSQL : détection impossible ({_svc_e})")
            _svc = None
            _svc_state = "NOT_INSTALLED"
        if _svc is not None and _svc_state not in (_svc.STATUS_NOT_INSTALLED, _svc.STATUS_UNKNOWN):
            svc_port = _svc.get_service_port()
            if _svc_state != _svc.STATUS_RUNNING:
                logger.info(f"Service {_svc.SERVICE_NAME} non démarré ({_svc_state}) → démarrage...")
                ok_start, msg_start = _svc.start_service(timeout=40)
                if not ok_start:
                    raise RuntimeError(
                        f"Le service Windows PostgreSQL « {_svc.SERVICE_NAME} » n'a pas pu être démarré : "
                        f"{msg_start}\nDémarrez-le depuis services.msc ou désinstallez-le dans "
                        f"Paramètres → Connexion base de données."
                    )
            elif not _svc.wait_for_port(svc_port, timeout=30):
                raise RuntimeError(f"Le service PostgreSQL ne répond pas sur le port {svc_port}.")

            svc_password = ""
            if listen_all:
                svc_password = _secure_network_access(PG_DATA, candidate_ports=(svc_port,))
            srv = MockServer(svc_port, password=svc_password)
            _pg_server = srv
            _pg_service_mode = True
            logger.info(f"PostgreSQL fourni par le service Windows {_svc.SERVICE_NAME} (port {svc_port}).")
            return srv

        if has_pgserver and _ps is not None:
            # --- Chemin standard pgserver ---
            PG_DATA.mkdir(parents=True, exist_ok=True)
            logger.info(f"Démarrage pgserver (pgdata={PG_DATA}) ...")

            pg_ctl_path = _ps.POSTGRES_BIN_PATH / "pg_ctl.exe"
            if not pg_ctl_path.exists():
                pg_ctl_path = _ps.POSTGRES_BIN_PATH / "pg_ctl"
            if not pg_ctl_path.exists():
                raise FileNotFoundError(f"pg_ctl introuvable dans {_ps.POSTGRES_BIN_PATH}")

            si = _pg_startupinfo()

            # Nettoyage préventif
            _kill_stale_postgres()

            # Initialisation cluster si nécessaire
            _pg_initdb(_ps, PG_DATA)

            # Configuration AVANT le démarrage unique (évite start -> stop -> restart !)
            _optimize_pgconf(PG_DATA)
            target_port = _server_port if listen_all else 5432
            _configure_pg_for_mode(PG_DATA, listen_all=listen_all, port=target_port)

            if listen_all:
                # Pré-configurer pg_hba.conf (sous-réseaux autorisés + rôle dédié) et password_encryption avant le start unique
                try:
                    _write_pg_hba_network_rules(PG_DATA, dbname=DB_NAME)
                    _conf = PG_DATA / "postgresql.conf"
                    if _conf.exists():
                        _cc = _conf.read_text(encoding="utf-8")
                        if "# GD_PASSWORD_ENC" not in _cc:
                            _cc += "\n# GD_PASSWORD_ENC\npassword_encryption = scram-sha-256\n"
                            _conf.write_text(_cc, encoding="utf-8")
                except Exception as _pre_e:
                    logger.warning(f"Pré-configuration réseau PG : {_pre_e}")

            # Démarrage UNIQUE sur le bon port et avec la bonne config
            logger.info(f"Lancement pg_ctl start (port={target_port}, listen_all={listen_all})...")
            _pg_run_start(pg_ctl_path, PG_DATA, si)

            pg_network_password = ""
            if listen_all:
                # Applique le mot de passe réseau sur le rôle postgres (sans redémarrer le serveur)
                pg_network_password = _secure_network_access(PG_DATA, candidate_ports=(target_port, 5432))

            srv = MockServer(target_port, password=pg_network_password)
            logger.info(f"PostgreSQL (pgserver) démarré en une seule passe sur le port {srv._gd_server_port}")

            _pg_server = srv
            atexit.register(_pg_atexit_stop)
            return srv
        else:
            # --- Fallback pg0-embedded (pour Python 3.14) ---
            try:
                import pg0  # type: ignore[import-not-found]
            except ImportError:
                raise RuntimeError(
                    "Aucun moteur PostgreSQL embarqué n'est disponible.\n"
                    "Veuillez installer pgserver ou pg0-embedded : pip install pg0-embedded psycopg2-binary"
                )

            PG_DATA.mkdir(parents=True, exist_ok=True)
            logger.info(f"Démarrage pg0-embedded (pgdata={PG_DATA}) ...")

            # Nettoyage préventif
            _kill_stale_postgres()

            # Options de configuration PostgreSQL via pg0
            pg0_config = {}
            if listen_all:
                pg0_config["listen_addresses"] = "*"
            else:
                pg0_config["listen_addresses"] = "localhost"

            # Identique à _optimize_pgconf (durabilité activée)
            pg0_config.update({
                "fsync": "on",
                "synchronous_commit": "on",
                "full_page_writes": "on",
                "checkpoint_completion_target": "0.9",
                "shared_buffers": "32MB",
                "work_mem": "4MB",
                "maintenance_work_mem": "32MB",
                "max_connections": "100",
                "autovacuum": "on",
            })

            pg = pg0.Pg0(
                name="declarations",
                port=_server_port,
                username="postgres",
                password="postgres",  # non-vide pour éviter les bugs initdb Windows
                database=DB_NAME,
                data_dir=str(PG_DATA),
                config=pg0_config,
            )
            try:
                pg.start()
            except Exception as e:
                pg_version_file = PG_DATA / "PG_VERSION"
                if pg_version_file.exists():
                    try:
                        v = pg_version_file.read_text(encoding="utf-8").strip()
                        if v != "18":
                            raise RuntimeError(
                                f"Version de base de données incompatible.\n"
                                f"Le dossier '{PG_DATA}' a été initialisé avec PostgreSQL {v}, "
                                f"mais cette version de l'application (Python 3.14) utilise PostgreSQL 18.\n\n"
                                f"Solutions :\n"
                                f"  1. Exécutez l'application avec Python 3.12 (recommandé pour conserver vos données)\n"
                                f"  2. Supprimez ou renommez le dossier '{PG_DATA}' pour en créer un nouveau"
                            ) from e
                    except RuntimeError:
                        raise
                    except Exception:
                        pass
                raise

            pg_net_pwd = "postgres"
            if listen_all:
                try:
                    pg_net_pwd = _secure_network_access(PG_DATA, candidate_ports=(_server_port, 5432)) or "postgres"
                except Exception as _hba_e:
                    logger.warning(f"pg0 _secure_network_access: {_hba_e}")

            srv = MockServer(_server_port, password=pg_net_pwd, pg_obj=pg)
            logger.info(f"PostgreSQL (pg0) démarré sur le port {srv._gd_server_port}")

            # Stop function for pg0 at exit (également exposée au niveau module pour updater_qt)
            def _stop_pg0_instance():
                try:
                    logger.info("pg0 : arrêt en cours...")
                    pg.stop()
                except Exception as e:
                    logger.debug(f"pg0 stop: {e}")

            global _pg_atexit_stop_pg0
            _pg_atexit_stop_pg0 = _stop_pg0_instance
            _pg_server = srv
            atexit.register(_stop_pg0_instance)
            return srv


def _ensure_db(srv, dbname: str) -> None:
    """Cree la base de donnees si elle n'existe pas encore."""
    import time
    
    max_retries = 5
    retry_delay = 2  # secondes
    
    for attempt in range(max_retries):
        try:
            import psycopg2  # type: ignore[import-untyped]
            from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT  # type: ignore[import-untyped]

            # Se connecter a la base systeme 'postgres'
            effective_port = getattr(srv, "_gd_server_port", None)
            pw = getattr(srv, "_gd_password", "")
            if effective_port:
                conn = psycopg2.connect(
                    host="127.0.0.1", port=effective_port,
                    dbname="postgres", user="postgres", password=pw
                )
            else:
                conn = psycopg2.connect(srv.get_uri("postgres"))
            conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
            cur = conn.cursor()
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (dbname,))
            if not cur.fetchone():
                # Utiliser quote_ident pour éviter toute injection SQL
                from psycopg2 import sql as _sql  # type: ignore[import-untyped]
                cur.execute(
                    _sql.SQL('CREATE DATABASE {}').format(_sql.Identifier(dbname))
                )
                logger.info(f"Base '{dbname}' creee.")
            else:
                logger.info(f"Base '{dbname}' deja existante.")
            cur.close()
            conn.close()
            return  # Succes
        except Exception as e:
            if attempt < max_retries - 1:
                logger.warning(f"_ensure_db: tentative {attempt+1} echouee ({e}), retry dans {retry_delay}s...")
                time.sleep(retry_delay)
            else:
                logger.warning(f"_ensure_db: echec apres {max_retries} tentatives - {e}")
                raise


def _build_dsn(srv, dbname: str) -> str:
    """Construit le DSN SQLAlchemy+psycopg2 a partir de l'URI pgserver."""
    # Après un restart (mode serveur), le port effectif est stocké dans srv
    effective_port = getattr(srv, "_gd_server_port", None)
    pw = getattr(srv, "_gd_password", "")
    pw_part = f":{pw}" if pw else ""
    if effective_port:
        return (f"postgresql+psycopg2://postgres{pw_part}@127.0.0.1:{effective_port}"
                f"/{dbname}")
    raw_uri = srv.get_uri(dbname)
    # pgserver retourne :
    #   socket : postgresql://postgres:@/declarations?host=/path/to/pgdata
    #   TCP    : postgresql://postgres:@localhost:PORT/declarations
    #   PARFOIS: postgresql://postgres:@*:PORT/declarations  ← PROBLÈME
    # Remplacer '*' par '127.0.0.1' pour SQLAlchemy
    if 'postgres:@*' in raw_uri or 'postgres:@/*' in raw_uri:
        raw_uri = raw_uri.replace('postgres:@*', 'postgres:@127.0.0.1')
        raw_uri = raw_uri.replace('postgres:@/*', 'postgres:@127.0.0.1/')
    # SQLAlchemy veut le driver explicite
    return raw_uri.replace("postgresql://", "postgresql+psycopg2://", 1)


def _mask_dsn(dsn: str) -> str:
    """Masque systématiquement le mot de passe dans une URI/DSN avant tout log."""
    import re
    return re.sub(r"(://[^:/@\s]+:)([^@\s]*)(@)", r"\1****\3", dsn or "")


def _configure_pg_for_mode(pgdata: Path, listen_all: bool,
                           port: int = 5432) -> None:
    """
    Configure postgresql.conf AVANT le démarrage pgserver.
    - listen_all=True  : listen_addresses='*' + port fixe (mode serveur)
    - listen_all=False : listen_addresses='localhost' (mode autonome)
    Doit être appelé après initdb mais avant get_server.
    """
    conf_file = pgdata / "postgresql.conf"
    if not conf_file.exists():
        logger.warning("postgresql.conf introuvable — configuration ignorée")
        return
    try:
        lines = conf_file.read_text(encoding="utf-8").splitlines()
        new_lines = []
        found_listen = found_port = False
        for line in lines:
            s = line.strip()
            if s.startswith("listen_addresses"):
                val = "'*'" if listen_all else "'127.0.0.1'"
                new_lines.append(f"listen_addresses = {val}    # GestionDeclarations")
                found_listen = True
            elif s.startswith("port") and not s.startswith("port_"):
                if listen_all:
                    new_lines.append(f"port = {port}    # GestionDeclarations")
                    found_port = True
                else:
                    new_lines.append(line)  # port dynamique en mode autonome
            else:
                new_lines.append(line)

        if not found_listen:
            val = "'*'" if listen_all else "'127.0.0.1'"
            new_lines.append(f"listen_addresses = {val}    # GestionDeclarations")
        if listen_all and not found_port:
            new_lines.append(f"port = {port}    # GestionDeclarations")

        conf_file.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
        logger.info(
            f"postgresql.conf : listen_addresses={'*' if listen_all else '127.0.0.1'}"
            + (f", port={port}" if listen_all else "")
        )
        if listen_all:
            logger.info(
                f"Mode serveur réseau actif (listen_addresses='*', port={port}, "
                f"rôle distant='{_get_network_pg_role()}', sous-réseaux={_get_allowed_pg_cidrs()})."
            )
    except Exception as e:
        logger.error(f"Erreur configuration postgresql.conf : {e}")


# ── DatabaseManager ─────────────────────────────────────────────────────────
class DatabaseManager:  # noqa: SIM115
    # Class-level engine/session cache shared across instances
    _engine_cache: dict = {}
    _session_cache: dict = {}
    """
    Interface capable de gérer PostgreSQL (via pgserver) ou SQLite.

    Parametres
    ----------
    db_path : str
        Chemin du fichier SQLite (si db_type='sqlite').
    dbname : str
        Nom de la base PostgreSQL.
    db_mode : str
        "autonome" | "serveur" | "client" (PostgreSQL uniquement).
    db_type : str
        "postgres" | "sqlite"
    """

    def __init__(self, db_path: str = "declarations.db", dbname: str = DB_NAME, 
                 db_mode: str = "autonome", db_type: str = "postgres"):
        self.db_path = db_path
        self.dbname  = dbname
        self.db_mode = db_mode
        self.db_type = db_type

        self.engine  = None
        self.Session = None

        # --- Singleton Engine Cache (already declared as class vars above) ---
        
        # Clé unique pour la configuration
        self._cache_key = (db_type, db_mode, db_path, dbname)

        self._tables_created = False
        self._srv = None
        self.last_generated_admin_password: Optional[str] = None
        self.last_admin_notice_path: Optional[Path] = None

        if self.db_type == "sqlite":
            self._init_engine_sqlite()
        elif self.db_mode == "client":
            self._init_engine_client()
        else:
            self._srv = _start_pgserver(listen_all=(db_mode == "serveur"))
            _ensure_db(self._srv, self.dbname)
            self._init_engine_postgres()

    # ── Initialisation SQLite ───────────────────────────────────────────────
    def _init_engine_sqlite(self) -> None:
        """Initialise l'engine SQLAlchemy pour SQLite."""
        from sqlalchemy import event
        from sqlalchemy.pool import QueuePool
        
        dsn = f"sqlite:///{self.db_path}"
        logger.info(f"Mode SQLite — connexion : {self.db_path}")

        # Configure QueuePool with larger size to handle concurrent tab loading
        self.engine = create_engine(
            dsn, 
            echo=False,
            poolclass=QueuePool,
            pool_size=50,  # Increased from default 5
            max_overflow=100,  # Allow up to 100 overflow connections
            pool_timeout=30,  # Wait up to 30 seconds for a connection
            pool_recycle=3600,  # Recycle connections every hour
            connect_args={"check_same_thread": False},  # Allow multiple threads
        )

        # Activer les clés étrangères et optimisations SQLite (WAL, cache mémoire)
        @event.listens_for(self.engine, "connect")
        def set_sqlite_pragma(dbapi_connection, connection_record):
            """Définit sqlite pragma pour haute performance et intégrité."""
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA cache_size=-64000")  # 64 Mo de cache RAM
            cursor.close()

        self.Session = sessionmaker(
            bind=self.engine,
            expire_on_commit=False,
            autoflush=True,
        )
        try:
            from audit_journal import install_audit_listeners
            install_audit_listeners(self.Session)
        except Exception as _ae:
            logger.warning(f"install_audit_listeners: {_ae}")
        logger.info("Connexion SQLite OK.")

    # ── Initialisation engine client (Postgres réseau) ──────────────────────
    def _init_engine_client(self) -> None:
        import json
        settings_path = APP_DIR / "settings.json"
        host = "127.0.0.1"
        port = 5432
        user = _get_network_pg_role()
        password = ""
        try:
            if settings_path.exists():
                cfg = json.loads(settings_path.read_text(encoding="utf-8"))
                host = cfg.get("db_server_host", host)
                port = int(cfg.get("db_server_port", port))
                user = str(cfg.get("db_user", user) or user).strip()
                # 🔒 Mot de passe réseau (obligatoire dès que le serveur distant
                # exige une authentification scram-sha-256 — cf. _secure_network_access).
                # Supporte aussi bien une valeur chiffrée ('enc:...') qu'une
                # valeur en clair (saisie manuelle directe dans settings.json).
                import config_manager
                password = config_manager.decrypt_secret(cfg.get("db_password", ""))
        except Exception as e:
            logger.warning(f"Note : impossible de lire settings.json, usage défauts {host}:{port} ({e})")

        from urllib.parse import quote_plus
        pw_part = f":{quote_plus(password)}" if password else ":"
        dsn = f"postgresql+psycopg2://{quote_plus(user)}{pw_part}@{host}:{port}/{self.dbname}?connect_timeout=10"
        logger.info(f"Mode client Postgres — connexion : {user}@{host}:{port}/{self.dbname}")
        self.engine = create_engine(
            dsn, echo=False, pool_size=40, max_overflow=80,
            pool_pre_ping=True, pool_recycle=1800, pool_timeout=45,
            pool_reset_on_return='rollback',
        )
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False, autoflush=True)
        try:
            from audit_journal import install_audit_listeners
            install_audit_listeners(self.Session)
        except Exception as _ae:
            logger.warning(f"install_audit_listeners: {_ae}")
        with self.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        logger.info("Connexion client PostgreSQL OK.")

    # ── Initialisation engine Postgres (Local) ──────────────────────────────
    def _init_engine_postgres(self) -> None:
        
        if self._cache_key in DatabaseManager._engine_cache:
            self.engine = DatabaseManager._engine_cache[self._cache_key]
            self.Session = DatabaseManager._session_cache[self._cache_key]
            logger.info("Récupération de l'engine PostgreSQL depuis le cache.")
            return

        dsn = _build_dsn(self._srv, self.dbname)
        logger.info(f"DSN SQLAlchemy : {_mask_dsn(dsn)}")
        
        # Large pool to handle all concurrent tab loads at startup
        self.engine = create_engine(
            dsn, echo=False,
            pool_size=20,       # Compatible avec max_connections=100
            max_overflow=30,    # Pic max 50 connexions (< 100)
            pool_pre_ping=True,
            pool_recycle=300,   # Recycle every 5 minutes
            pool_timeout=30,
            pool_reset_on_return='rollback',
            connect_args={
                "keepalives": 1, "keepalives_idle": 30,
                "keepalives_interval": 10, "keepalives_count": 5,
                "connect_timeout": 30,
            },
        )
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False, autoflush=True)
        try:
            from audit_journal import install_audit_listeners
            install_audit_listeners(self.Session)
        except Exception as _ae:
            logger.warning(f"install_audit_listeners: {_ae}")
        
        # Stockage dans le cache
        DatabaseManager._engine_cache[self._cache_key] = self.engine
        DatabaseManager._session_cache[self._cache_key] = self.Session

        with self.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        logger.info("Connexion PostgreSQL OK (Nouvel engine).")


    # ── Gestion des tables ──────────────────────────────────────────────────
    def create_tables(self) -> bool:
        """Crée ou vérifie les tables, puis applique les migrations DDL nécessaires."""
        try:
            from models import Base
            Base.metadata.create_all(self.engine)
            logger.info(f"Tables creees / verifiees ({self.db_type}).")
            self._tables_created = True
            self._migrate_new_columns()
            self._create_default_admin()
            if self.db_type == "postgres" and self.db_mode == "serveur":
                _grant_network_role_table_privileges(self.engine, self.dbname)
            return True
        except Exception as e:
            logger.error(f"Erreur creation tables : {e}")
            return False

    def _migrate_new_columns(self) -> None:
        """Ajoute les colonnes manquantes pour la base existante.

        Utilise engine.connect() directement (pas get_session) pour éviter
        toute récursion avec ensure_tables_created().
        SQLite : chaque ALTER TABLE dans sa propre connexion autocommit.
        PostgreSQL : ADD COLUMN IF NOT EXISTS, idempotent.
        """
        if self.engine is None:
            return

        try:
            from models import tiers_societes
            tiers_societes.create(self.engine, checkfirst=True)
        except Exception as e:
            logger.debug(f"tiers_societes check/create: {e}")

        from sqlalchemy import text as _text, inspect as _inspect
        migrations = [
            # (table, colonne, définition DDL)
            ("factures_achat", "type_facture",        "VARCHAR(20) DEFAULT 'Normal'"),
            ("factures_vente", "type_facture",        "VARCHAR(20) DEFAULT 'Normal'"),
            ("factures_achat", "is_exonere",           "BOOLEAN DEFAULT FALSE"),
            ("factures_achat", "is_suspension",          "BOOLEAN DEFAULT FALSE"),
            ("factures_achat", "is_non_assujetti",       "BOOLEAN DEFAULT TRUE"),
            ("tva",            "achats_exoneres_base",   "FLOAT DEFAULT 0"),
            ("tva",            "achats_suspension_base", "FLOAT DEFAULT 0"),
            ("tva",            "achats_non_assujetti_base", "FLOAT DEFAULT 0"),
            ("tva",            "base_non_deductible_total", "FLOAT DEFAULT 0"),
            ("tva",            "tva_non_deductible_total",   "FLOAT DEFAULT 0"),
            ("factures_achat", "tva_7_non_ded",              "BOOLEAN DEFAULT FALSE"),
            # Ventes spéciales
            ("factures_vente", "type_vente",                 "VARCHAR(20) DEFAULT 'normale'"),
            ("factures_vente", "base_vente_sp",              "FLOAT DEFAULT 0"),
            ("factures_vente", "tva_vente_sp",               "FLOAT DEFAULT 0"),
            # TVA — totaux ventes spéciales
            ("tva", "ventes_export_base",                    "FLOAT DEFAULT 0"),
            ("tva", "ventes_export_tva",                     "FLOAT DEFAULT 0"),
            ("tva", "ventes_quai_base",                      "FLOAT DEFAULT 0"),
            ("tva", "ventes_quai_tva",                       "FLOAT DEFAULT 0"),
            ("tva", "ventes_suspension_base",                "FLOAT DEFAULT 0"),
            ("tva", "ventes_suspension_tva",                 "FLOAT DEFAULT 0"),
            ("factures_achat", "tva_13_non_ded",            "BOOLEAN DEFAULT FALSE"),
            ("factures_achat", "tva_19_non_ded",            "BOOLEAN DEFAULT FALSE"),
            # TFP — Avance sur formation (crédit formation)
            ("tfp",            "avance_formation",           "FLOAT DEFAULT 0"),
            # ── Isolation tiers par société (nullable pour compatibilité) ──
            ("tiers",          "societe_id",                 "INTEGER"),
            # TVA par défaut fournisseur (taux et régime)
            ("tiers",          "tva_defaut_taux",            "FLOAT"),
            ("tiers",          "tva_defaut_regime",          "VARCHAR(30)"),
            # Retenue à la source par défaut fournisseur
            ("tiers",          "rs_applicable",              "BOOLEAN DEFAULT FALSE"),
            ("tiers",          "rs_defaut_taux",             "FLOAT"),
            ("tiers",          "rs_defaut_code",             "INTEGER"),
            ("tiers",          "compte_tiers",               "VARCHAR(50)"),
            ("tiers",          "comptes_tiers_par_societe",  "TEXT"),
            ("tej_submission_log", "xml_content",            "TEXT"),
            ("autres_taxes_ca",    "charge_entreprise",      "BOOLEAN DEFAULT FALSE"),
            ("etats_resultat_annuels", "produits_financiers",     "DOUBLE PRECISION DEFAULT 0"),
            ("etats_resultat_annuels", "dotations_provisions",    "DOUBLE PRECISION DEFAULT 0"),
            ("etats_resultat_annuels", "reprises_provisions",     "DOUBLE PRECISION DEFAULT 0"),
            ("etats_resultat_annuels", "plus_values_cession",     "DOUBLE PRECISION DEFAULT 0"),
            ("etats_resultat_annuels", "impot_societes_manuel",   "DOUBLE PRECISION DEFAULT 0"),
            ("etats_resultat_annuels", "reintegrer_especes_5000", "BOOLEAN DEFAULT TRUE"),
            ("etats_resultat_annuels", "ard_reportables",         "DOUBLE PRECISION DEFAULT 0"),
            ("immobilisations",        "prix_cession",            "DOUBLE PRECISION DEFAULT 0"),
            # Spécificités PP / PM et Matricule Fiscal (Remarques 12, 13, 14)
            ("tiers",          "type_personne",              "VARCHAR(10) DEFAULT 'PM'"),
            ("tiers",          "date_naissance",             "DATE"),
            ("tiers",          "mf_code_tva",                "VARCHAR(5)"),
            ("tiers",          "mf_categorie",               "VARCHAR(5)"),
            ("tiers",          "mf_etablissement",           "VARCHAR(5) DEFAULT '000'"),
            # Rapprochement TEJ persistant
            ("factures_achat", "is_rapproche_tej",           "BOOLEAN DEFAULT FALSE"),
            ("factures_achat", "rapprochement_decl_id",      "INTEGER"),
            ("factures_achat", "retenue_detail_id",          "INTEGER"),
            ("retenue_details","facture_achat_id",           "INTEGER"),
            # Traçabilité certificats TEJ (référence, statut Annulé/Rectifié)
            ("retenue_details","ref_tej",                    "VARCHAR(100)"),
            ("retenue_details","num_cert",                   "VARCHAR(50)"),
            ("retenue_details","date_creation",              "VARCHAR(20)"),
            ("retenue_details","date_paiement",              "VARCHAR(20)"),
            ("retenue_details","statut_tej",                 "VARCHAR(20) DEFAULT 'Actif'"),
            ("retenue_details","contrat_location_id",        "INTEGER"),
            # Contrats de location : Périodicité et Début des augmentations
            ("contrats_location","periodicite_augmentation", "VARCHAR(30) DEFAULT 'Annuelle'"),
            ("contrats_location","date_debut_augmentation",  "VARCHAR(20)"),
            # ── 🔒 Sécurité : changement de mot de passe forcé ──
            ("users",          "must_change_password",       "BOOLEAN DEFAULT FALSE"),
            ("users",          "reset_code",                 "VARCHAR(10)"),
            ("users",          "reset_code_expires",         "TIMESTAMP"),
            ("users",          "failed_login_attempts",      "INTEGER DEFAULT 0"),
            ("users",          "locked_until",               "TIMESTAMP"),
            # Remarque 9 : rattachement facture à la marge N-1 (+ affectation partielle %)
            ("factures_achat", "is_facture_n1",              "BOOLEAN DEFAULT FALSE"),
            ("factures_vente", "is_facture_n1",              "BOOLEAN DEFAULT FALSE"),
            ("factures_achat", "pourcentage_n1",             "FLOAT DEFAULT 100"),
            ("factures_vente", "pourcentage_n1",             "FLOAT DEFAULT 100"),
            # Sprint 1 : Notes libres sur déclaration
            ("declarations_mensuelles", "notes",             "TEXT"),
            ("declarations_mensuelles", "tej_draft_state_json", "TEXT"),
            # Sprint 2 : Suivi des règlements factures achat & vente
            ("factures_achat", "date_echeance",              "DATE"),
            ("factures_achat", "montant_paye",               "FLOAT DEFAULT 0"),
            ("factures_achat", "date_paiement",              "DATE"),
            ("factures_achat", "mode_paiement",              "VARCHAR(30)"),
            ("factures_achat", "reference_paiement",         "VARCHAR(100)"),
            ("factures_vente", "date_echeance",              "DATE"),
            ("factures_vente", "montant_paye",               "FLOAT DEFAULT 0"),
            ("factures_vente", "date_paiement",              "DATE"),
            ("factures_vente", "mode_paiement",              "VARCHAR(30)"),
            ("factures_vente", "reference_paiement",         "VARCHAR(100)"),
            # Nature du dossier société : 'PM' (Personne Morale) ou 'PP' (Personne Physique)
            ("societes",       "nature_dossier",             "VARCHAR(10) DEFAULT 'PM'"),
            ("societes",       "teledeclaration",            "BOOLEAN DEFAULT TRUE"),
            ("societes",       "affiliation_cnss",           "VARCHAR(50)"),
            ("societes",       "representant_legal",         "VARCHAR(200)"),
            ("societes",       "qualite_representant",       "VARCHAR(100)"),
            ("tiers",          "cnss_immat_json",            "TEXT"),
            ("tiers",          "categorie_salarie",          "VARCHAR(60)"),
            ("tiers",          "echelon_salarie",            "VARCHAR(30)"),
            ("tiers",          "grille_salaire_id",          "INTEGER"),
            ("tiers",          "date_dernier_echelon",       "DATE"),
            ("tiers",          "droit_conge_mensuel",        "FLOAT DEFAULT 1.5"),
            ("tiers",          "solde_conge_initial",        "FLOAT DEFAULT 0"),
            ("tiers",          "date_solde_conge_initial",   "DATE"),
            ("paies_mensuelles", "jours_absences_payees",    "FLOAT DEFAULT 0"),
            ("paies_mensuelles", "montant_conges",           "FLOAT DEFAULT 0"),
            ("paies_mensuelles", "montant_absences_payees",  "FLOAT DEFAULT 0"),
            ("paies_mensuelles", "solde_conge_anterieur",    "FLOAT DEFAULT 0"),
            ("paies_mensuelles", "conge_acquis_mois",        "FLOAT DEFAULT 0"),
            ("paies_mensuelles", "solde_conge_restant",      "FLOAT DEFAULT 0"),
            ("grilles_salaires",        "duree_avancement_mois", "INTEGER DEFAULT 24"),
            ("grilles_salaires",        "mode_remuneration",     "VARCHAR(20) DEFAULT 'MENSUEL'"),
            ("grilles_salaires_lignes", "duree_mois_echelon",    "INTEGER"),
            ("baremes_primes",          "regimes_json",          "TEXT"),
            ("baremes_primes",          "grille_salaire_id",     "INTEGER"),
            ("baremes_primes",          "convention",            "VARCHAR(150)"),
            ("taxes_municipales", "tcl_ca_export",           "FLOAT DEFAULT 0"),
            ("taxes_municipales", "tcl_repartition",         "TEXT"),
            # Paramètres Paie & Imposition par dossier (CNSS, AT & Barème IRPP)
            ("societes",       "taux_cnss_salarie",          "FLOAT DEFAULT 9.18"),
            ("societes",       "taux_cnss_patronale",        "FLOAT DEFAULT 16.57"),
            ("societes",       "taux_accident_travail",      "FLOAT DEFAULT 0"),
            ("societes",       "bareme_irpp_json",           "TEXT"),
            ("societes",       "tcl_repartition_defaut",     "TEXT"),
            ("societes",       "convention_collective",      "VARCHAR(150)"),
            ("societes",       "grille_salaire_id",          "INTEGER"),
            ("societes",       "paie_regime_horaire",        "VARCHAR(10)"),
            ("societes",       "paie_mode_calendrier",       "VARCHAR(20)"),
            ("societes",       "paie_irpp_cumulatif",        "BOOLEAN"),
            # Droits d'accès granulaires par utilisateur (dossiers, onglets, modules, lecture seule)
            ("users",          "permissions_json",           "TEXT"),
            # Coordonnées bancaires Tiers (impression chèques / traites / virements)
            ("tiers",          "rib",                        "VARCHAR(64)"),
            ("tiers",          "banque_beneficiaire",        "VARCHAR(120)"),
            ("tiers",          "type_achat_defaut",          "VARCHAR(50)"),
            # Paie mensuelle : CNSS patronale, salaire de base, primes & abattements IRPP
            ("paies_mensuelles", "taux_cnss_patronale",      "FLOAT DEFAULT 17.07"),
            ("paies_mensuelles", "cnss_patronale",           "FLOAT DEFAULT 0"),
            ("paies_mensuelles", "salaire_base",             "FLOAT DEFAULT 0"),
            ("paies_mensuelles", "mode_remuneration",        "VARCHAR(20) DEFAULT 'MENSUEL'"),
            ("paies_mensuelles", "taux_unitaire",            "FLOAT DEFAULT 0"),
            ("paies_mensuelles", "heures_travaillees",       "FLOAT DEFAULT 0"),
            ("paies_mensuelles", "base_jours",               "FLOAT DEFAULT 26"),
            ("paies_mensuelles", "jours_travailles",         "FLOAT DEFAULT 26"),
            ("paies_mensuelles", "jours_feries",             "FLOAT DEFAULT 0"),
            ("paies_mensuelles", "jours_conges",             "FLOAT DEFAULT 0"),
            ("paies_mensuelles", "heures_sup",               "FLOAT DEFAULT 0"),
            ("paies_mensuelles", "montant_heures_sup",       "FLOAT DEFAULT 0"),
            ("paies_mensuelles", "type_paie",                "VARCHAR(30) DEFAULT 'MENSUEL'"),
            ("paies_mensuelles", "prime_transport",          "FLOAT DEFAULT 0"),
            ("paies_mensuelles", "prime_presence",           "FLOAT DEFAULT 0"),
            ("paies_mensuelles", "prime_rendement",          "FLOAT DEFAULT 0"),
            ("paies_mensuelles", "prime_anciennete",         "FLOAT DEFAULT 0"),
            ("paies_mensuelles", "autres_primes",            "FLOAT DEFAULT 0"),
            ("paies_mensuelles", "nb_enfants_etudiants",     "INTEGER DEFAULT 0"),
            ("paies_mensuelles", "nb_enfants_handicapes",    "INTEGER DEFAULT 0"),
            ("paies_mensuelles", "parents_charge",           "INTEGER DEFAULT 0"),
            ("paies_mensuelles", "autres_deductions_irpp",   "FLOAT DEFAULT 0"),
            ("paies_mensuelles", "est_cloturee",             "BOOLEAN DEFAULT FALSE"),
            ("paies_mensuelles", "date_cloture",             "TIMESTAMP"),
            # Fiche Tiers Salarié : champs spécifiques Paie & abattements IRPP
            ("tiers",          "salarie_societe_id",         "INTEGER"),
            ("tiers",          "matricule_cnss",             "VARCHAR(30)"),
            ("tiers",          "poste_salarie",              "VARCHAR(100)"),
            ("tiers",          "date_entree",                "DATE"),
            ("tiers",          "salarie_actif",              "BOOLEAN DEFAULT TRUE"),
            ("tiers",          "date_sortie",                "DATE"),
            ("tiers",          "mode_remuneration",          "VARCHAR(20) DEFAULT 'MENSUEL'"),
            ("tiers",          "salaire_base",               "FLOAT DEFAULT 0"),
            ("tiers",          "prime_transport",            "FLOAT DEFAULT 0"),
            ("tiers",          "prime_presence",             "FLOAT DEFAULT 0"),
            ("tiers",          "prime_rendement",            "FLOAT DEFAULT 0"),
            ("tiers",          "prime_anciennete",           "FLOAT DEFAULT 0"),
            ("tiers",          "autres_primes",              "FLOAT DEFAULT 0"),
            ("tiers",          "chef_famille",               "BOOLEAN DEFAULT FALSE"),
            ("tiers",          "nb_enfants_charge",          "INTEGER DEFAULT 0"),
            ("tiers",          "nb_enfants_etudiants",       "INTEGER DEFAULT 0"),
            ("tiers",          "nb_enfants_handicapes",      "INTEGER DEFAULT 0"),
            ("tiers",          "parents_charge",             "INTEGER DEFAULT 0"),
            ("tiers",          "autres_deductions_irpp",     "FLOAT DEFAULT 0"),
            # Fiche Tiers multi-rôles (Fournisseur / Client / Salarié cumulables)
            ("tiers",          "is_fournisseur",             "BOOLEAN DEFAULT FALSE"),
            ("tiers",          "is_client",                  "BOOLEAN DEFAULT FALSE"),
            ("tiers",          "is_salarie",                 "BOOLEAN DEFAULT FALSE"),
            ("tiers",          "is_bailleur",                "BOOLEAN DEFAULT FALSE"),
            # IRPP / IS & Acomptes Provisionnels enrichis
            ("declarations_irpp_is", "nb_enfants_etudiants",  "INTEGER DEFAULT 0"),
            ("declarations_irpp_is", "nb_enfants_handicapes", "INTEGER DEFAULT 0"),
            ("declarations_irpp_is", "parents_charge",        "INTEGER DEFAULT 0"),
            ("declarations_irpp_is", "dispense_1ere_annee",   "BOOLEAN DEFAULT FALSE"),
            ("declarations_irpp_is", "acompte_1_rs",          "FLOAT DEFAULT 0"),
            ("declarations_irpp_is", "acompte_1_ref",         "VARCHAR(50)"),
            ("declarations_irpp_is", "acompte_2_rs",          "FLOAT DEFAULT 0"),
            ("declarations_irpp_is", "acompte_2_ref",         "VARCHAR(50)"),
            ("declarations_irpp_is", "acompte_3_rs",          "FLOAT DEFAULT 0"),
            ("declarations_irpp_is", "acompte_3_ref",         "VARCHAR(50)"),
            ("declarations_irpp_is", "rev_salaires_brut",     "FLOAT DEFAULT 0"),
            ("declarations_irpp_is", "rev_fonciers_brut",     "FLOAT DEFAULT 0"),
            ("declarations_irpp_is", "rev_pensions_brut",     "FLOAT DEFAULT 0"),
            ("declarations_irpp_is", "rev_capitaux_mob",      "FLOAT DEFAULT 0"),
            ("declarations_irpp_is", "rev_autres_hors_act",   "FLOAT DEFAULT 0"),
            ("declarations_irpp_is", "is_produits_fonciers",  "FLOAT DEFAULT 0"),
            ("declarations_irpp_is", "is_produits_financiers", "FLOAT DEFAULT 0"),
            ("declarations_irpp_is", "is_dividendes_exoneres", "FLOAT DEFAULT 0"),
            ("declarations_irpp_is", "is_produits_inclus_benefice", "BOOLEAN DEFAULT FALSE"),
            ("contrats_location", "sens_contrat", "VARCHAR(20) DEFAULT 'CHARGE'"),
            ("contrats_location", "soumis_tva", "BOOLEAN DEFAULT FALSE"),
            ("contrats_location", "taux_tva", "FLOAT DEFAULT 19.0"),
            ("dossiers_recouvrement", "traites_impayees_json", "TEXT"),
            ("dossiers_recouvrement", "cheques_impayes_json", "TEXT"),
            ("dossiers_recouvrement", "paiements_json", "TEXT"),
            ("dossiers_recouvrement", "echeancier_json", "TEXT"),
            ("dossiers_recouvrement", "remises_accordees", "FLOAT DEFAULT 0.0"),
            ("dossiers_recouvrement", "suivi_physique_json", "TEXT"),
            ("dossiers_recouvrement", "remises_caisse_json", "TEXT"),
            ("dossiers_recouvrement", "audit_log_json", "TEXT"),
            # Pack Gestion Commerciale, Stock, Valorisation & Suspensions TVA/FODEC
            ("familles_articles", "methode_valorisation_defaut", "VARCHAR(12) DEFAULT 'CMUP'"),
            ("articles", "famille_id", "INTEGER"),
            ("articles", "sous_famille_id", "INTEGER"),
            ("articles", "description_detaillee", "TEXT"),
            ("articles", "image_path", "VARCHAR(500)"),
            ("articles", "marque", "VARCHAR(100)"),
            ("articles", "emplacement_depot", "VARCHAR(80)"),
            ("articles", "poids_kg", "FLOAT DEFAULT 0.0"),
            ("articles", "conditionnement_colis", "FLOAT DEFAULT 1.0"),
            ("articles", "garantie_mois", "INTEGER DEFAULT 0"),
            ("articles", "notes_internes", "TEXT"),
            ("articles", "methode_valorisation", "VARCHAR(12) DEFAULT 'CMUP'"),
            ("documents_commerciaux", "date_expiration_suspension", "VARCHAR(20)"),
            ("documents_commerciaux", "suspension_tiers_id", "INTEGER"),
            ("documents_commerciaux", "suspend_tva", "BOOLEAN DEFAULT FALSE"),
            ("documents_commerciaux", "suspend_fodec", "BOOLEAN DEFAULT FALSE"),
            ("lignes_documents_commerciaux", "pieces_jointes_json", "TEXT"),
            ("lignes_remises_banque", "dossier_recouvrement_id", "INTEGER"),
            ("documents_commerciaux", "depot_id", "INTEGER"),
            ("documents_commerciaux", "commercial_id", "INTEGER"),
            ("documents_commerciaux", "date_livraison_souhaitee", "VARCHAR(20)"),
            ("documents_commerciaux", "date_livraison_planifiee", "VARCHAR(20)"),
            ("documents_commerciaux", "date_livraison_effective", "VARCHAR(20)"),
            ("documents_commerciaux", "chauffeur_nom", "VARCHAR(120)"),
            ("documents_commerciaux", "camion_immatriculation", "VARCHAR(60)"),
            ("documents_commerciaux", "adresse_livraison", "VARCHAR(300)"),
            ("tiers", "commercial_id", "INTEGER"),
            ("tiers", "plafond_credit", "DOUBLE PRECISION DEFAULT 0.0"),
            ("societes", "pct_acompte_min_production", "DOUBLE PRECISION DEFAULT 30.0"),
            ("societes", "exiger_paiement_integral_livraison", "BOOLEAN DEFAULT TRUE"),
            ("societes", "facture_template_json", "TEXT"),
            ("demandes_derogation_prod", "type_derogation", "VARCHAR(32) DEFAULT 'LANCEMENT_PRODUCTION'"),
        ]
        # Cache des colonnes existantes par table pour ne migrer et ne logger en INFO
        # que les colonnes réellement ajoutées (supprime le bruit DDL à chaque démarrage)
        assert self.engine is not None
        insp = _inspect(self.engine)
        cols_cache: dict[str, set[str]] = {}
        applied_count = 0
        for table, col, col_def in migrations:
            try:
                if table not in cols_cache:
                    try:
                        cols_cache[table] = {c["name"].lower() for c in insp.get_columns(table)}
                    except Exception:
                        cols_cache[table] = set()
                if col.lower() in cols_cache[table]:
                    logger.debug(f"Migration DDL déjà présente : {table}.{col}")
                    continue

                if self.db_type == "postgres":
                    with self.engine.connect() as conn:
                        conn.execute(_text(
                            f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col} {col_def}"
                        ))
                        conn.commit()
                else:
                    raw = self.engine.raw_connection()
                    try:
                        raw.isolation_level = None  # autocommit
                        raw.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")
                    finally:
                        raw.close()
                cols_cache[table].add(col.lower())
                applied_count += 1
                logger.info(f"Migration DDL appliquée : {table}.{col}")
            except Exception as e:
                err = str(e).lower()
                if "already exists" not in err and "duplicate column" not in err:
                    logger.warning(f"Migration DDL {table}.{col} : {e}")

        # Synchronisation automatique de sécurité : toute colonne déclarée dans models.Base.metadata
        # mais absente d'une table existante est ajoutée automatiquement (évite UndefinedColumn).
        try:
            from models import Base as _ModelsBase
            existing_tables = {t.lower() for t in insp.get_table_names()}
            for tbl_name, tbl in _ModelsBase.metadata.tables.items():
                if tbl_name.lower() not in existing_tables:
                    continue
                if tbl_name not in cols_cache:
                    try:
                        cols_cache[tbl_name] = {c["name"].lower() for c in insp.get_columns(tbl_name)}
                    except Exception:
                        cols_cache[tbl_name] = set()
                for col_obj in tbl.columns:
                    c_name = col_obj.name
                    if c_name.lower() in cols_cache[tbl_name]:
                        continue
                    try:
                        ddl_type = col_obj.type.compile(dialect=self.engine.dialect)
                        default_clause = ""
                        col_def_obj = col_obj.default
                        if col_def_obj is not None and not callable(getattr(col_def_obj, "arg", None)):
                            val = getattr(col_def_obj, "arg", None)
                            if isinstance(val, bool):
                                default_clause = (
                                    f" DEFAULT {'TRUE' if val else 'FALSE'}"
                                    if self.db_type == "postgres"
                                    else f" DEFAULT {1 if val else 0}"
                                )
                            elif isinstance(val, (int, float)):
                                default_clause = f" DEFAULT {val}"
                            elif isinstance(val, str):
                                esc = val.replace("'", "''")
                                default_clause = f" DEFAULT '{esc}'"
                        if self.db_type == "postgres":
                            with self.engine.connect() as conn:
                                conn.execute(_text(
                                    f'ALTER TABLE "{tbl_name}" ADD COLUMN IF NOT EXISTS "{c_name}" {ddl_type}{default_clause}'
                                ))
                                conn.commit()
                        else:
                            raw = self.engine.raw_connection()
                            try:
                                raw.isolation_level = None
                                raw.execute(
                                    f'ALTER TABLE "{tbl_name}" ADD COLUMN "{c_name}" {ddl_type}{default_clause}'
                                )
                            finally:
                                raw.close()
                        cols_cache[tbl_name].add(c_name.lower())
                        applied_count += 1
                        logger.info(
                            f"Migration DDL auto-sync appliquée : {tbl_name}.{c_name} ({ddl_type}{default_clause})"
                        )
                    except Exception as e_auto:
                        err_auto = str(e_auto).lower()
                        if "already exists" not in err_auto and "duplicate column" not in err_auto:
                            logger.warning(f"Migration DDL auto-sync {tbl_name}.{c_name} : {e_auto}")
        except Exception as e_sync:
            logger.debug(f"Auto-sync colonnes metadata : {e_sync}")

        if applied_count == 0:
            logger.debug("Vérification DDL terminée : schéma déjà à jour.")

        # Normalisation des valeurs d'énumération legacy dans tiers (ex: 'Fournisseur' -> 'FOURNISSEUR')
        try:
            assert self.engine is not None
            with self.engine.connect() as conn:
                conn.execute(_text(
                    "UPDATE tiers SET is_fournisseur = TRUE WHERE UPPER(CAST(type_tiers AS TEXT)) IN ('FOURNISSEUR') AND (is_fournisseur IS NULL OR is_fournisseur = FALSE)"
                ))
                conn.execute(_text(
                    "UPDATE tiers SET is_client = TRUE WHERE UPPER(CAST(type_tiers AS TEXT)) IN ('CLIENT') AND (is_client IS NULL OR is_client = FALSE)"
                ))
                conn.execute(_text(
                    "UPDATE tiers SET is_salarie = TRUE WHERE UPPER(CAST(type_tiers AS TEXT)) IN ('SALARIE', 'SALARIÉ') AND (is_salarie IS NULL OR is_salarie = FALSE)"
                ))
                conn.execute(_text(
                    "UPDATE tiers SET is_bailleur = TRUE WHERE (UPPER(CAST(type_tiers AS TEXT)) IN ('BAILLEUR') OR rs_defaut_code IN (1, 4, 5, 11)) AND (is_bailleur IS NULL OR is_bailleur = FALSE)"
                ))
                conn.execute(_text(
                    "UPDATE tiers SET salarie_societe_id = societe_id WHERE (UPPER(CAST(type_tiers AS TEXT)) IN ('SALARIE', 'SALARIÉ') OR is_salarie = TRUE) AND salarie_societe_id IS NULL AND societe_id IS NOT NULL"
                ))
                conn.commit()
        except Exception as e:
            logger.debug(f"Backfill rôles tiers : {e}")
        try:
            assert self.engine is not None
            with self.engine.connect() as conn:
                conn.execute(_text("UPDATE tiers SET type_tiers = 'FOURNISSEUR' WHERE type_tiers = 'Fournisseur' OR LOWER(type_tiers) = 'fournisseur'"))
                conn.execute(_text("UPDATE tiers SET type_tiers = 'CLIENT' WHERE type_tiers = 'Client' OR LOWER(type_tiers) = 'client'"))
                conn.execute(_text("UPDATE tiers SET type_tiers = 'SALARIE' WHERE type_tiers = 'Salarié' OR LOWER(type_tiers) IN ('salarie', 'salarié')"))
                conn.execute(_text("UPDATE tiers SET type_tiers = 'AUTRE' WHERE type_tiers = 'Autre' OR LOWER(type_tiers) = 'autre'"))
                conn.commit()
        except Exception as e:
            logger.debug(f"Harmonisation type_tiers (ignore si table inexistante) : {e}")

        # Rattrapage idempotent des anciens dépôts TEJ confirmés :
        # propage ref_tej / statut_tej sur les RetenueDetail hors salaires (codes != 1, 2, 3)
        try:
            self._backfill_confirmed_tej_deposits()
        except Exception as e:
            logger.debug(f"Backfill anciens dépôts TEJ : {e}")

    def _backfill_confirmed_tej_deposits(self) -> int:
        """Rattrape automatiquement les anciens dépôts TEJ déjà confirmés (Accusé PDF ou N° Confirmation)
        dont les RetenueDetail hors salaires n'avaient pas encore reçu ref_tej."""
        from constants import RS_CODES_SALAIRES_HORS_TEJ
        from export_tej import marquer_retenues_deposees_tej
        from models import RetenueDetail, TejSubmissionLog

        session = self.get_session()
        if session is None:
            return 0
        total_updated = 0
        try:
            confirmed_logs = (
                session.query(TejSubmissionLog)
                .filter(
                    TejSubmissionLog.declaration_id.isnot(None),
                    TejSubmissionLog.statut.in_(["Déposé sur TEJ", "Confirmé"]),
                    TejSubmissionLog.confirmation_num.isnot(None),
                )
                .order_by(TejSubmissionLog.date_soumission.asc(), TejSubmissionLog.id.asc())
                .all()
            )
            if not confirmed_logs:
                return 0

            # Ne traiter que les déclarations ayant au moins une RetenueDetail active hors salaires sans ref_tej
            decl_ids_with_logs = {lg.declaration_id for lg in confirmed_logs if lg.declaration_id is not None}
            pending_rds = (
                session.query(RetenueDetail.declaration_id)
                .filter(
                    RetenueDetail.declaration_id.in_(decl_ids_with_logs),
                    (RetenueDetail.code_retenue.is_(None))
                    | (RetenueDetail.code_retenue.notin_(list(RS_CODES_SALAIRES_HORS_TEJ))),
                    (RetenueDetail.statut_tej.is_(None)) | (RetenueDetail.statut_tej != "Annulé"),
                    (RetenueDetail.ref_tej.is_(None)) | (RetenueDetail.ref_tej == ""),
                )
                .all()
            )
            pending_decl_ids = {row[0] for row in pending_rds}

            for lg in confirmed_logs:
                if lg.declaration_id not in pending_decl_ids:
                    continue
                conf = (getattr(lg, "confirmation_num", None) or "").strip()
                if not conf:
                    continue
                notes_lg = (getattr(lg, "notes", None) or "").strip()
                xml_lg = (getattr(lg, "xml_content", None) or "").strip()
                fp_lg = (getattr(lg, "filepath", None) or "").strip()
                # Ne jamais backfiller aveuglément un import direct plateforme TEJ (chaque certificat
                # importé possède déjà son propre ref_tej ; les autres lignes comme les loyers n'ont pas été déposées)
                if notes_lg == "Importé directement depuis la plateforme TEJ" and not xml_lg and not fp_lg:
                    continue
                n_upd = marquer_retenues_deposees_tej(
                    session,
                    lg.declaration_id,
                    conf,
                    xml_content=xml_lg,
                    filepath=fp_lg,
                )
                total_updated += n_upd

            # Auto-nettoyage des lignes (ex. loyers) marquées à tort par l'ancien backfill aveugle
            # sur un dépôt "Importé directement depuis la plateforme TEJ" (où chaque cert importé a un UUID unique)
            for lg in confirmed_logs:
                notes_lg = (getattr(lg, "notes", None) or "").strip()
                conf = (getattr(lg, "confirmation_num", None) or "").strip()
                if notes_lg != "Importé directement depuis la plateforme TEJ" or not conf or lg.declaration_id is None:
                    continue
                same_conf_rds = (
                    session.query(RetenueDetail)
                    .filter(
                        RetenueDetail.declaration_id == lg.declaration_id,
                        RetenueDetail.ref_tej == conf,
                    )
                    .order_by(RetenueDetail.id.asc())
                    .all()
                )
                if len(same_conf_rds) > 1:
                    # 1 seul certificat importé (non loyer) peut légitimement porter first_ref == conf ;
                    # nettoyer les loyers et les autres lignes ajoutées en trop.
                    kept_owner = False
                    for rd_sc in same_conf_rds:
                        num_u = (getattr(rd_sc, "num_cert", None) or "").strip().upper()
                        is_loyer_rd = (getattr(rd_sc, "code_retenue", None) in (4, 5, 11)) or num_u.startswith("LOYER")
                        if is_loyer_rd:
                            rd_sc.ref_tej = None
                            total_updated += 1
                        elif not kept_owner:
                            kept_owner = True
                        else:
                            rd_sc.ref_tej = None
                            total_updated += 1
                elif len(same_conf_rds) == 0 and lg.nb_certificats and lg.total_rs:
                    # Si le 1er certificat (propriétaire légitime de conf) avait été nettoyé par erreur,
                    # le restaurer uniquement par correspondance exacte du montant RS manquant.
                    all_decl_rds = [
                        r for r in session.query(RetenueDetail).filter_by(declaration_id=lg.declaration_id).all()
                        if (getattr(r, "statut_tej", "Actif") or "Actif") != "Annulé"
                        and getattr(r, "code_retenue", None) not in RS_CODES_SALAIRES_HORS_TEJ
                    ]
                    with_ref = [r for r in all_decl_rds if (getattr(r, "ref_tej", None) or "").strip()]
                    without_ref = [
                        r for r in all_decl_rds
                        if not (getattr(r, "ref_tej", None) or "").strip()
                        and not (getattr(r, "code_retenue", None) in (4, 5, 11))
                        and not (getattr(r, "num_cert", None) or "").strip().upper().startswith("LOYER")
                    ]
                    if len(with_ref) == int(lg.nb_certificats) - 1:
                        diff_rs = round(float(lg.total_rs) - sum(float(r.montant_retenue or 0.0) for r in with_ref), 3)
                        matches = [r for r in without_ref if abs(float(r.montant_retenue or 0.0) - diff_rs) <= 0.02]
                        if len(matches) == 1:
                            matches[0].ref_tej = conf
                            total_updated += 1

            # Sécurité : s'assurer qu'aucune RS sur salaires (codes 1, 2, 3) ne porte un ref_tej de dépôt TEJ
            conf_nums = {
                (getattr(lg, "confirmation_num", None) or "").strip()
                for lg in confirmed_logs
                if (getattr(lg, "confirmation_num", None) or "").strip()
            }
            if conf_nums:
                sal_rds = (
                    session.query(RetenueDetail)
                    .filter(
                        RetenueDetail.code_retenue.in_(list(RS_CODES_SALAIRES_HORS_TEJ)),
                        RetenueDetail.ref_tej.in_(list(conf_nums)),
                    )
                    .all()
                )
                for rd_s in sal_rds:
                    rd_s.ref_tej = None
                    total_updated += 1

            if total_updated > 0:
                session.commit()
                logger.info(
                    f"Backfill TEJ : {total_updated} retenue(s) d'anciens dépôts confirmés marquée(s) « Déposé sur TEJ »."
                )
            else:
                session.rollback()
        except Exception as e:
            session.rollback()
            logger.debug(f"_backfill_confirmed_tej_deposits : {e}")
        finally:
            session.close()
        return total_updated

    def _create_default_admin(self) -> None:
        try:
            from models import User
            import secrets, string
            session = self.get_session()
            if session is None: return
            if session.query(User).count() == 0:
                # 🔒 Mot de passe aléatoire fort (jamais de mot de passe par défaut
                # connu/devinable) + changement obligatoire à la 1re connexion.
                alphabet = string.ascii_letters + string.digits + "!@#$%&*"
                temp_password = ''.join(secrets.choice(alphabet) for _ in range(14))
                admin = User(username="admin", email="admin@local.com",
                             nom="Admin", prenom="System", is_admin=True, is_active=True,
                             must_change_password=True)
                admin.set_password(temp_password)
                session.add(admin)
                session.commit()
                logger.warning(
                    "Compte admin par defaut cree avec un mot de passe ALEATOIRE "
                    "(changement obligatoire a la 1re connexion)."
                )
                # Mémorise en mémoire (jamais dans les logs) pour affichage unique dans LoginDialog
                self.last_generated_admin_password = temp_password
                self.last_admin_notice_path = None

                # Écriture dans APP_DIR avec dossier de repli automatique en cas de PermissionError
                notice_content = (
                    "=== GestionDeclarations - Premiere connexion ===\n\n"
                    "Identifiant : admin\n"
                    f"Mot de passe temporaire : {temp_password}\n\n"
                    "Ce mot de passe doit etre change a la premiere connexion.\n"
                    "Supprimez ce fichier une fois connecte.\n"
                )
                import tempfile
                candidates = [
                    APP_DIR / "PREMIERE_CONNEXION_ADMIN.txt",
                    Path(tempfile.gettempdir()) / "GestionDeclarations" / "PREMIERE_CONNEXION_ADMIN.txt",
                ]
                last_err = None
                for notice in candidates:
                    try:
                        notice.parent.mkdir(parents=True, exist_ok=True)
                        notice.write_text(notice_content, encoding="utf-8")
                        self.last_admin_notice_path = notice
                        logger.info(f"Fichier de premiere connexion cree : {notice}")
                        break
                    except OSError as e:
                        last_err = e
                if self.last_admin_notice_path is None:
                    logger.warning(
                        f"Impossible d'ecrire le fichier de premiere connexion ({last_err}) — "
                        "le mot de passe sera affiche dans la boite de dialogue de connexion."
                    )
            session.close()
        except Exception as e:
            logger.error(f"Erreur admin : {e}")

    def ensure_tables_created(self) -> bool:
        """Crée les tables si elles n'existent pas encore."""
        if not self._tables_created:
            return self.create_tables()
        return True

    def merge_tiers(self, keep_id: int, delete_id: int, session=None) -> dict:
        """Fusionne deux tiers : enrichit keep_id avec les champs non vides de delete_id,
        réassigne toutes les FK vers keep_id, puis supprime delete_id.

        Args:
            keep_id   : ID du tiers à conserver (le "gagnant")
            delete_id : ID du tiers doublon à supprimer
            session   : Session SQLAlchemy optionnelle (si déjà dans une transaction)

        Returns:
            dict avec les clés 'factures_achat', 'factures_vente', 'retenues'
            indiquant le nombre d'enregistrements réassignés.
        """
        if keep_id == delete_id:
            raise ValueError("Les deux tiers doivent être différents.")

        from models import Tiers, FactureAchat, FactureVente, RetenueDetail
        own_session = False
        if session is None:
            session = self.get_session()
            own_session = True
        if session is None:
            raise RuntimeError("Impossible d'obtenir une session DB.")
        try:
            keep   = session.query(Tiers).filter_by(id=keep_id).first()
            delete = session.query(Tiers).filter_by(id=delete_id).first()
            if not keep:
                raise ValueError(f"Tiers {keep_id} introuvable.")
            if not delete:
                raise ValueError(f"Tiers {delete_id} introuvable.")

            # Enrichir keep avec les champs non vides de delete
            attrs_to_copy = [
                'cin', 'compte_tiers', 'telephone', 'email', 'adresse',
                'tva_defaut_taux', 'tva_defaut_regime', 'rs_applicable',
                'rs_defaut_taux', 'rs_defaut_code', 'notes'
            ]
            for attr in attrs_to_copy:
                keep_val = getattr(keep, attr, None)
                del_val = getattr(delete, attr, None)
                if (keep_val is None or keep_val == "") and (del_val is not None and del_val != ""):
                    setattr(keep, attr, del_val)
                elif attr == 'notes' and keep_val and del_val and str(del_val) not in str(keep_val):
                    keep.notes = f"{keep_val} | {del_val}"

            k_mf = (keep.identifiant_fiscal or "").strip()
            d_mf = (delete.identifiant_fiscal or "").strip()
            if not k_mf and d_mf:
                keep.identifiant_fiscal = d_mf
            elif k_mf and d_mf and len(d_mf) > len(k_mf):
                keep.identifiant_fiscal = d_mf

            if getattr(keep, 'societe_id', None) is None and getattr(delete, 'societe_id', None) is not None:
                keep.societe_id = delete.societe_id

            # Réassigner les factures d'achat
            fa = session.query(FactureAchat).filter_by(
                fournisseur_tiers_id=delete_id).all()
            for f in fa:
                f.fournisseur_tiers_id = keep_id
            count_fa = len(fa)

            # Réassigner les factures de vente
            fv = session.query(FactureVente).filter_by(
                client_tiers_id=delete_id).all()
            for f in fv:
                f.client_tiers_id = keep_id
            count_fv = len(fv)

            # Réassigner les retenues
            rd = session.query(RetenueDetail).filter_by(
                tiers_id=delete_id).all()
            for r in rd:
                r.tiers_id = keep_id
            count_rd = len(rd)

            # Réassigner contrats de location, paies, augmentations, congés, moyens de paiement et associations dossiers
            from models import (
                AugmentationSalariale,
                CongeAbsence,
                ContratLocation,
                CpDocument,
                CpEchelonnement,
                PaieMensuelle,
                associate_tiers_to_societe,
            )
            for c_loc in session.query(ContratLocation).filter_by(bailleur_tiers_id=delete_id).all():
                c_loc.bailleur_tiers_id = keep_id
            for pm in session.query(PaieMensuelle).filter_by(tiers_id=delete_id).all():
                pm.tiers_id = keep_id
            for aug in session.query(AugmentationSalariale).filter_by(tiers_id=delete_id).all():
                aug.tiers_id = keep_id
            for cg in session.query(CongeAbsence).filter_by(tiers_id=delete_id).all():
                cg.tiers_id = keep_id
            for cpd in session.query(CpDocument).filter_by(tiers_id=delete_id).all():
                cpd.tiers_id = keep_id
            for cpe in session.query(CpEchelonnement).filter_by(tiers_id=delete_id).all():
                cpe.tiers_id = keep_id
            for soc_a in list(getattr(delete, "societes_associees", None) or []):
                associate_tiers_to_societe(session, keep, soc_a.id)
            if getattr(delete, "societe_id", None) is not None:
                associate_tiers_to_societe(session, keep, delete.societe_id)
            session.flush()

            # Supprimer le doublon
            session.delete(delete)
            if own_session:
                session.commit()

            result = {
                'factures_achat': count_fa,
                'factures_vente': count_fv,
                'retenues':       count_rd,
            }
            logger.info(
                f"Fusion tiers {delete_id}→{keep_id} : "
                f"{count_fa} fact.achat, {count_fv} fact.vente, {count_rd} retenues."
            )
            return result
        except Exception:
            if own_session:
                session.rollback()
            raise
        finally:
            if own_session:
                session.close()

    def find_duplicate_tiers_clusters(self, societe_id: Optional[int] = None,
                                      type_tiers: Optional[Any] = None,
                                      session=None) -> list[dict]:
        """Détecte les groupes (clusters) de tiers doublons par MF racine, CIN ou Nom.

        Returns:
            list de dicts [{'keep': Tiers, 'duplicates': [Tiers, ...]}]
        """
        import re, unicodedata
        from difflib import SequenceMatcher
        from collections import defaultdict
        from models import Tiers, FactureAchat, FactureVente, RetenueDetail, _norm_tiers_mf_root

        def norm_mf(val: str | None) -> str:
            if not val:
                return ""
            return re.sub(r"[^A-Z0-9]", "", val.upper())

        def norm_mf_root(val: str | None) -> str:
            return _norm_tiers_mf_root(val)

        def norm_cin(val: str | None) -> str:
            if not val:
                return ""
            digits = re.sub(r"\D", "", val)
            return digits.zfill(8) if len(digits) in (7, 8) else digits

        def norm_name(val: str | None) -> str:
            if not val:
                return ""
            s = unicodedata.normalize("NFKD", val).encode("ascii", "ignore").decode("utf-8")
            s = re.sub(r"[^a-zA-Z0-9]", "", s).lower()
            return s

        LEGAL_WORDS = {
            "ste", "societe", "sarl", "suarl", "sa", "snc", "ets",
            "etablissement", "etablissements", "entreprise", "entreprises",
            "cabinet", "groupe", "cie", "compagnie", "international", "tunisie"
        }
        LEGAL_STRIP_WORDS = {
            "ste", "societe", "sarl", "suarl", "sa", "snc", "ets",
            "etablissement", "etablissements", "entreprise", "entreprises"
        }

        def norm_name_core(val: str | None) -> str:
            """Normalise le nom en retirant les formes juridiques (STE, SARL, SUARL, ETS...)."""
            if not val:
                return ""
            s = unicodedata.normalize("NFKD", val).encode("ascii", "ignore").decode("utf-8").lower()
            tokens = [tok for tok in re.split(r"[^a-z0-9]+", s) if tok]
            core_tokens = [tok for tok in tokens if tok not in LEGAL_STRIP_WORDS]
            core = "".join(core_tokens)
            return core if len(core) >= 4 else "".join(tokens)

        def _compatible_ids(t1, t2) -> bool:
            """Retourne False si les deux tiers ont des MF ou CIN explicitement différents."""
            mf1, mf2 = norm_mf_root(t1.identifiant_fiscal), norm_mf_root(t2.identifiant_fiscal)
            if mf1 and mf2 and mf1[:7] != mf2[:7]:
                return False
            c1, c2 = norm_cin(t1.cin), norm_cin(t2.cin)
            if len(c1) == 8 and len(c2) == 8 and c1 != c2:
                return False
            return True

        generic_names = {
            "beneficiaire", "fournisseur", "client", "inconnu", "divers",
            "tiers", "salarie", "personnel", "comptant", "passager", "anonyme"
        }

        own_session = False
        if session is None:
            session = self.get_session()
            own_session = True
        if session is None:
            return []

        try:
            q = session.query(Tiers)
            if societe_id is not None:
                q = q.filter((Tiers.societe_id == societe_id) | (Tiers.societe_id == None))
            if type_tiers is not None:
                q = q.filter(Tiers.type_tiers == type_tiers)
            tiers_list = q.all()

            parent = {t.id: t.id for t in tiers_list}
            def find(i):
                if parent[i] == i:
                    return i
                parent[i] = find(parent[i])
                return parent[i]

            def union(i, j):
                root_i, root_j = find(i), find(j)
                if root_i != root_j:
                    parent[root_i] = root_j

            # Indexation par MF racine, CIN et Nom cœur normalisé
            mf_map = defaultdict(list)
            cin_map = defaultdict(list)
            name_map = defaultdict(list)
            core_entries: list[tuple[Any, str]] = []

            for t in tiers_list:
                nmf = norm_mf(t.identifiant_fiscal)
                rmf = norm_mf_root(t.identifiant_fiscal)
                if nmf and nmf.isdigit() and len(nmf) in (7, 8):
                    # Si l'IF est purement numérique de 7-8 chiffres, c'est probablement un CIN saisi dans IF
                    cin_map[nmf.zfill(8)].append(t)
                elif rmf:
                    mf_map[rmf].append(t)

                ncin = norm_cin(t.cin)
                if ncin and len(ncin) == 8:
                    cin_map[ncin].append(t)

                nname = norm_name(t.nom)
                ncore = norm_name_core(t.nom)
                if nname and len(nname) >= 4 and nname not in generic_names and ncore not in generic_names:
                    name_map[ncore].append(t)
                    if len(ncore) >= 6:
                        core_entries.append((t, ncore))

            # 1. Union par MF racine (8 car.)
            for root_mf, sub in mf_map.items():
                for other in sub[1:]:
                    union(sub[0].id, other.id)

            # 2. Union par CIN (8 chiffres, inclut CIN saisi dans MF)
            for cin, sub in cin_map.items():
                for other in sub[1:]:
                    union(sub[0].id, other.id)

            # 3. Union par Nom cœur normalisé (inclut Global <-> Société si même périmètre et IDs compatibles)
            for name_core, sub in name_map.items():
                if len(sub) < 2:
                    continue
                for idx_a in range(len(sub)):
                    for idx_b in range(idx_a + 1, len(sub)):
                        ta, tb = sub[idx_a], sub[idx_b]
                        same_scope = (
                            ta.societe_id == tb.societe_id
                            or ta.societe_id is None
                            or tb.societe_id is None
                        )
                        if same_scope and _compatible_ids(ta, tb):
                            union(ta.id, tb.id)

            # 4. Union par similarité forte de nom (>= 0.90) sur même périmètre et IDs compatibles
            #    (ex: "INDUSTRIE ALIMENTAIRE" vs "INDUSTRIES ALIMENTAIRES", fautes de frappe légères)
            n_core = len(core_entries)
            if n_core <= 1500:
                for i in range(n_core):
                    ta, ca = core_entries[i]
                    len_a = len(ca)
                    for j in range(i + 1, n_core):
                        tb, cb = core_entries[j]
                        if find(ta.id) == find(tb.id):
                            continue
                        if abs(len_a - len(cb)) > max(2, int(max(len_a, len(cb)) * 0.15)):
                            continue
                        same_scope = (
                            ta.societe_id == tb.societe_id
                            or ta.societe_id is None
                            or tb.societe_id is None
                        )
                        if not same_scope or not _compatible_ids(ta, tb):
                            continue
                        if SequenceMatcher(None, ca, cb).ratio() >= 0.90:
                            union(ta.id, tb.id)

            clusters_by_root = defaultdict(list)
            for t in tiers_list:
                clusters_by_root[find(t.id)].append(t)

            results = []
            for root_id, clus in clusters_by_root.items():
                if len(clus) <= 1:
                    continue

                def score(t):
                    nmf = norm_mf(t.identifiant_fiscal)
                    ncin = norm_cin(t.cin)
                    sc = 0
                    if len(nmf) > 8: sc += 100
                    elif len(nmf) >= 7: sc += 50
                    if len(ncin) == 8: sc += 30
                    for attr in ['compte_tiers', 'telephone', 'email', 'adresse', 'notes']:
                        if getattr(t, attr, None): sc += 2
                    fa_c = session.query(FactureAchat).filter_by(fournisseur_tiers_id=t.id).count()
                    fv_c = session.query(FactureVente).filter_by(client_tiers_id=t.id).count()
                    rd_c = session.query(RetenueDetail).filter_by(tiers_id=t.id).count()
                    sc += (fa_c + fv_c + rd_c) * 5
                    return (sc, -t.id)

                clus.sort(key=score, reverse=True)
                keep = clus[0]
                duplicates = clus[1:]
                results.append({
                    "keep": keep,
                    "duplicates": duplicates
                })
            return results
        finally:
            if own_session:
                session.close()

    def merge_all_duplicate_tiers(self, societe_id: Optional[int] = None,
                                  type_tiers: Optional[Any] = None) -> dict:
        """Détecte et fusionne automatiquement tous les doublons de tiers."""
        session = self.get_session()
        if session is None:
            raise RuntimeError("Impossible d'obtenir une session DB.")
        try:
            clusters = self.find_duplicate_tiers_clusters(
                societe_id=societe_id, type_tiers=type_tiers, session=session)
            total_fa = 0
            total_fv = 0
            total_rd = 0
            total_del = 0
            details = []
            for c in clusters:
                keep = c["keep"]
                for dup in c["duplicates"]:
                    res = self.merge_tiers(keep.id, dup.id, session=session)
                    total_fa += res['factures_achat']
                    total_fv += res['factures_vente']
                    total_rd += res['retenues']
                    total_del += 1
                    details.append({
                        "keep_id": keep.id,
                        "keep_nom": keep.nom,
                        "delete_id": dup.id,
                        "delete_nom": dup.nom,
                        **res
                    })
            session.commit()
            return {
                "clusters_count": len(clusters),
                "deleted_count": total_del,
                "factures_achat": total_fa,
                "factures_vente": total_fv,
                "retenues": total_rd,
                "details": details
            }
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def reindex_tiers_ids(self) -> dict:
        """Comble les creux dans les IDs de la table `tiers` (renumérotation 1..N)
        de façon atomique et compatible SQLite + PostgreSQL, en mettant à jour
        les 5 tables à clé étrangère vers `tiers.id` et la séquence auto-incrémentée.
        """
        from models import Tiers
        from sqlalchemy import text as _text

        if self.engine is None:
            raise RuntimeError("Engine DB non initialisé.")

        # Colonnes métier de la table tiers hors 'id'
        col_names = [c.name for c in Tiers.__table__.columns if c.name != "id"]
        cols_csv = ", ".join(col_names)
        from sqlalchemy import inspect as _sa_inspect
        existing_tables = set(_sa_inspect(self.engine).get_table_names())
        all_fk_updates = [
            ("tiers_societes", "tiers_id"),
            ("retenue_details", "tiers_id"),
            ("contrats_location", "bailleur_tiers_id"),
            ("factures_achat", "fournisseur_tiers_id"),
            ("factures_vente", "client_tiers_id"),
            ("paies_mensuelles", "tiers_id"),
            ("augmentations_salariales", "tiers_id"),
            ("conges_absences", "tiers_id"),
            ("cp_echelonnements", "tiers_id"),
            ("cp_documents", "tiers_id"),
        ]
        fk_updates = [(tbl, col) for tbl, col in all_fk_updates if tbl in existing_tables]

        with self.engine.begin() as conn:
            rows = conn.execute(_text("SELECT id FROM tiers ORDER BY id ASC")).fetchall()
            old_ids = [int(r[0]) for r in rows]
            n = len(old_ids)
            if n == 0:
                if self.db_type == "postgres":
                    conn.execute(_text("SELECT setval(pg_get_serial_sequence('tiers', 'id'), 1, false)"))
                else:
                    try:
                        conn.execute(_text("DELETE FROM sqlite_sequence WHERE name = 'tiers'"))
                    except Exception:
                        pass
                return {"total_tiers": 0, "reindexed": 0, "next_id": 1}

            mapping = [(old_id, idx + 1) for idx, old_id in enumerate(old_ids)]
            changed = [(old_id, new_id) for old_id, new_id in mapping if old_id != new_id]

            if changed:
                max_id = max(old_ids)
                offset = max_id + 10_000

                # Étape 1 : cloner les lignes concernées vers old_id + offset, réassigner les 5 FK, supprimer les anciens IDs
                for old_id, _ in changed:
                    tmp_id = old_id + offset
                    conn.execute(
                        _text(f"INSERT INTO tiers (id, {cols_csv}) SELECT :tmp_id, {cols_csv} FROM tiers WHERE id = :old_id"),
                        {"tmp_id": tmp_id, "old_id": old_id},
                    )
                    for tbl, col in fk_updates:
                        conn.execute(
                            _text(f"UPDATE {tbl} SET {col} = :tmp_id WHERE {col} = :old_id"),
                            {"tmp_id": tmp_id, "old_id": old_id},
                        )
                    conn.execute(_text("DELETE FROM tiers WHERE id = :old_id"), {"old_id": old_id})

                # Étape 2 : déplacer de old_id + offset vers new_id (1..N) et réassigner les 5 FK
                for old_id, new_id in changed:
                    tmp_id = old_id + offset
                    conn.execute(
                        _text(f"INSERT INTO tiers (id, {cols_csv}) SELECT :new_id, {cols_csv} FROM tiers WHERE id = :tmp_id"),
                        {"new_id": new_id, "tmp_id": tmp_id},
                    )
                    for tbl, col in fk_updates:
                        conn.execute(
                            _text(f"UPDATE {tbl} SET {col} = :new_id WHERE {col} = :tmp_id"),
                            {"new_id": new_id, "tmp_id": tmp_id},
                        )
                    conn.execute(_text("DELETE FROM tiers WHERE id = :tmp_id"), {"tmp_id": tmp_id})

            # Étape 3 : réinitialiser la séquence auto-incrémentée à N
            if self.db_type == "postgres":
                conn.execute(
                    _text("SELECT setval(pg_get_serial_sequence('tiers', 'id'), :max_n, true)"),
                    {"max_n": n},
                )
            else:
                try:
                    updated_seq = conn.execute(
                        _text("UPDATE sqlite_sequence SET seq = :max_n WHERE name = 'tiers'"),
                        {"max_n": n},
                    )
                    if updated_seq.rowcount == 0:
                        conn.execute(
                            _text("INSERT INTO sqlite_sequence (name, seq) VALUES ('tiers', :max_n)"),
                            {"max_n": n},
                        )
                except Exception:
                    pass

        # Étape 4 : remapper primes_salaries dans paie_config.json (clé = str(tiers_id))
        if changed:
            try:
                from config_manager import get_paie_config, save_paie_config
                pcfg = get_paie_config()
                ps_map = pcfg.get("primes_salaries")
                if isinstance(ps_map, dict) and ps_map:
                    id_map_str = {str(o): str(nw) for o, nw in changed}
                    new_ps_map = {id_map_str.get(k, k): v for k, v in ps_map.items()}
                    if new_ps_map != ps_map:
                        pcfg["primes_salaries"] = new_ps_map
                        save_paie_config(pcfg)
            except Exception as _pe:
                logger.warning(f"reindex_tiers_ids remap primes_salaries: {_pe}")

        return {"total_tiers": n, "reindexed": len(changed), "next_id": n + 1}

    def prepare_next_month_declaration(self, current_decl_id: int) -> dict:
        """Crée la déclaration spontanée du mois suivant à partir de `current_decl_id` :
        - Copie `tax_selection`, `code_acte`, `numero_etablissement_secondaire`
        - Reporte automatiquement le crédit de TVA dans `TVA.report_mois_precedent`
        - Synchronise les retenues loyers depuis les contrats actifs
        """
        from models import DeclarationMensuelle, TVA, TypeDeclaration, StatutDeclaration

        session = self.get_session()
        if session is None:
            raise RuntimeError("Impossible d'obtenir une session DB.")

        try:
            cur = session.get(DeclarationMensuelle, current_decl_id)
            if not cur:
                raise ValueError(f"Déclaration #{current_decl_id} introuvable.")

            next_m = 1 if cur.mois == 12 else cur.mois + 1
            next_y = cur.annee + 1 if cur.mois == 12 else cur.annee

            existing = (
                session.query(DeclarationMensuelle)
                .filter_by(
                    societe_id=cur.societe_id,
                    mois=next_m,
                    annee=next_y,
                    type_declaration=TypeDeclaration.SPONTANEE,
                    numero_rectification=0,
                )
                .first()
            )
            if existing:
                return {
                    "already_exists": True,
                    "declaration_id": existing.id,
                    "mois": next_m,
                    "annee": next_y,
                    "tva_report": 0.0,
                    "loyers_ajoutes": 0,
                }

            # Calcul du crédit de TVA à reporter depuis le mois courant
            credit_tva = 0.0
            cur_tva = session.query(TVA).filter_by(declaration_id=cur.id).first()
            if cur_tva:
                base_ded = float(cur_tva.total_tva_deductible or 0.0) + float(cur_tva.report_mois_precedent or 0.0)
                coll = float(cur_tva.total_tva_collectee or 0.0)
                if base_ded > coll:
                    credit_tva = round(base_ded - coll, 3)

            new_decl = DeclarationMensuelle(
                societe_id=cur.societe_id,
                mois=next_m,
                annee=next_y,
                code_acte=cur.code_acte,
                numero_etablissement_secondaire=cur.numero_etablissement_secondaire,
                tax_selection=cur.tax_selection,
                type_declaration=TypeDeclaration.SPONTANEE,
                statut=StatutDeclaration.BROUILLON,
                numero_rectification=0,
            )
            session.add(new_decl)
            session.flush()

            if credit_tva > 0.0:
                session.add(TVA(declaration_id=new_decl.id, report_mois_precedent=credit_tva))
                session.flush()

            loyers_ajoutes = 0
            try:
                from contrats_location_dialog_qt import synchroniser_retenues_loyers
                sync_res = synchroniser_retenues_loyers(session, new_decl.id)
                loyers_ajoutes = int(sync_res.get("nb_contrats", 0) or sync_res.get("ajoutes", 0) or 0)
            except Exception as e:
                logger.warning(f"prepare_next_month_declaration sync loyers: {e}")

            session.commit()
            return {
                "already_exists": False,
                "declaration_id": new_decl.id,
                "mois": next_m,
                "annee": next_y,
                "tva_report": credit_tva,
                "loyers_ajoutes": loyers_ajoutes,
            }
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def check_tiers_deletable(self, tiers_id: int, session=None) -> tuple[bool, str, dict]:
        """Vérifie si un tiers peut être supprimé (aucun contrat de location ni facture liée, fournisseur ou client).

        Args:
            tiers_id: ID du tiers
            session: Session SQLAlchemy existante optionnelle

        Returns:
            (can_delete, reason, counts_dict)
        """
        from models import (
            AugmentationSalariale,
            CongeAbsence,
            ContratLocation,
            CpDocument,
            CpEchelonnement,
            FactureAchat,
            FactureVente,
            PaieMensuelle,
            RetenueDetail,
            Tiers,
        )
        from sqlalchemy import func
        own_session = False
        if session is None:
            session = self.get_session()
            own_session = True
        if session is None:
            raise RuntimeError("Impossible d'obtenir une session DB.")

        try:
            tiers = session.query(Tiers).filter_by(id=tiers_id).first()
            nom_tier = (tiers.nom or "").strip() if tiers else ""

            # 1. Factures d'achat / fournisseur (liées par ID ou par nom exact)
            nb_fa = session.query(FactureAchat).filter_by(fournisseur_tiers_id=tiers_id).count()
            if nom_tier:
                nb_fa_nom = session.query(FactureAchat).filter(
                    FactureAchat.fournisseur_tiers_id.is_(None),
                    func.lower(func.trim(FactureAchat.fournisseur)) == nom_tier.lower()
                ).count()
                nb_fa += nb_fa_nom

            # 2. Factures de vente / client (liées par ID ou par nom exact)
            nb_fv = session.query(FactureVente).filter_by(client_tiers_id=tiers_id).count()
            if nom_tier:
                nb_fv_nom = session.query(FactureVente).filter(
                    FactureVente.client_tiers_id.is_(None),
                    func.lower(func.trim(FactureVente.client)) == nom_tier.lower()
                ).count()
                nb_fv += nb_fv_nom

            # 3. Contrats de location (bailleur)
            nb_cl = session.query(ContratLocation).filter_by(bailleur_tiers_id=tiers_id).count()

            # 4. Retenues à la source
            nb_rd = session.query(RetenueDetail).filter_by(tiers_id=tiers_id).count()

            # 5. Paie, RH et Moyens de paiement
            nb_paie = session.query(PaieMensuelle).filter_by(tiers_id=tiers_id).count()
            nb_aug = session.query(AugmentationSalariale).filter_by(tiers_id=tiers_id).count()
            nb_cong = session.query(CongeAbsence).filter_by(tiers_id=tiers_id).count()
            nb_cp_doc = session.query(CpDocument).filter_by(tiers_id=tiers_id).count()
            nb_cp_ech = session.query(CpEchelonnement).filter_by(tiers_id=tiers_id).count()

            counts = {
                "factures_achat": nb_fa,
                "factures_vente": nb_fv,
                "contrats_location": nb_cl,
                "retenues": nb_rd,
                "paies": nb_paie,
                "augmentations": nb_aug,
                "conges": nb_cong,
                "paiements_cheques": nb_cp_doc + nb_cp_ech,
            }

            total_links = nb_fa + nb_fv + nb_cl + nb_rd + nb_paie + nb_aug + nb_cong + nb_cp_doc + nb_cp_ech
            if total_links == 0:
                return True, "", counts

            reasons = []
            if nb_fv > 0:
                reasons.append(f"• {nb_fv} facture(s) client (vente)")
            if nb_fa > 0:
                reasons.append(f"• {nb_fa} facture(s) fournisseur (achat)")
            if nb_cl > 0:
                reasons.append(f"• {nb_cl} contrat(s) de location")
            if nb_rd > 0:
                reasons.append(f"• {nb_rd} ligne(s) de retenue à la source")
            if nb_paie > 0:
                reasons.append(f"• {nb_paie} fiche(s) de paie")
            if nb_aug > 0:
                reasons.append(f"• {nb_aug} augmentation(s) salariale(s)")
            if nb_cong > 0:
                reasons.append(f"• {nb_cong} congé(s) / absence(s)")
            if (nb_cp_doc + nb_cp_ech) > 0:
                reasons.append(f"• {nb_cp_doc + nb_cp_ech} document(s) / échelonnement(s) de paiement")

            return False, "\n".join(reasons), counts
        finally:
            if own_session:
                session.close()

    def delete_tiers(self, tiers_id: int, session=None) -> bool:
        """Supprime un tiers s'il n'a ni factures ni contrat de location ni retenues liées.

        Args:
            tiers_id: ID du tiers à supprimer
            session: Session SQLAlchemy existante optionnelle

        Returns:
            True si la suppression a réussi.
        Raises:
            ValueError si le tiers n'existe pas ou est lié à des factures/contrats.
        """
        from models import Tiers
        own_session = False
        if session is None:
            session = self.get_session()
            own_session = True
        if session is None:
            raise RuntimeError("Impossible d'obtenir une session DB.")

        try:
            can_del, reason, counts = self.check_tiers_deletable(tiers_id, session=session)
            if not can_del:
                raise ValueError(
                    f"Impossible de supprimer le tiers ID {tiers_id} car il est lié à :\n{reason}"
                )

            tiers = session.query(Tiers).filter_by(id=tiers_id).first()
            if not tiers:
                raise ValueError(f"Tiers ID {tiers_id} introuvable.")

            # Nettoyer d'éventuelles associations multi-sociétés
            if hasattr(tiers, 'societes_associees'):
                tiers.societes_associees.clear()

            session.delete(tiers)
            if own_session:
                session.commit()
            logger.info(f"Tiers ID {tiers_id} supprimé avec succès.")
            return True
        except Exception:
            if own_session:
                session.rollback()
            raise
        finally:
            if own_session:
                session.close()

    def get_session(self):
        """Retourne session."""
        try:
            self.ensure_tables_created()
            assert self.Session is not None
            return self.Session()
        except Exception as e:
            logger.error(f"Erreur session : {e}")
            return None

    def check_connection(self) -> bool:
        """Vérifie que la connexion à la base de données est active."""
        try:
            if self.engine is None:
                return False
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return True
        except Exception as e:
            logger.error(f"Erreur connexion : {e}")
            return False

    def init_db(self) -> bool:
        """Initialise les tables de la base de données."""
        return self.create_tables()

    def drop_tables(self) -> bool:
        """Supprime toutes les tables (opération irréversible)."""
        try:
            from models import Base
            Base.metadata.drop_all(self.engine)
            self._tables_created = False
            return True
        except Exception as e:
            logger.error(f"Erreur drop tables : {e}")
            return False

    @property
    def dsn(self) -> str:
        """Retourne la chaîne de connexion DSN pour cet engine."""
        if self.db_type == "sqlite":
            return f"sqlite:///{self.db_path}"
        if self.db_mode == "client":
            assert self.engine is not None
            return str(self.engine.url)
        return _build_dsn(self._srv, self.dbname)

    # ── Gestion des utilisateurs ──────────────────────────────────────────
    # 🔒 Paramètres anti brute-force
    MAX_FAILED_ATTEMPTS = 5
    LOCKOUT_MINUTES = 15

    def authenticate_user(self, username: str, password: str):
        """
        Authentifie un utilisateur par username + mot de passe.
        Retourne l'objet User si valide et actif, sinon None.
        Met à jour last_login en cas de succès.

        🔒 Protection anti brute-force : après 5 échecs consécutifs, le compte
        est verrouillé 15 minutes (même avec le bon mot de passe ensuite).
        Utiliser get_lockout_message(username) pour afficher un message
        explicite à l'utilisateur après un échec de authenticate_user().
        """
        from models import User
        from datetime import datetime, timedelta
        session = self.get_session()
        if session is None:
            return None
        try:
            user = session.query(User).filter_by(
                username=username, is_active=True
            ).first()
            if not user:
                return None

            # Compte actuellement verrouillé ?
            if user.locked_until and user.locked_until > datetime.now():
                return None

            if user.check_password(password):
                user.failed_login_attempts = 0
                user.locked_until = None
                user.last_login = datetime.now()
                session.commit()
                session.expunge(user)  # détacher de la session pour usage hors contexte
                return user

            # Échec : incrémenter le compteur, verrouiller si seuil atteint
            user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
            if user.failed_login_attempts >= self.MAX_FAILED_ATTEMPTS:
                user.locked_until = datetime.now() + timedelta(minutes=self.LOCKOUT_MINUTES)
                logger.warning(
                    f"Compte '{username}' verrouille {self.LOCKOUT_MINUTES} min "
                    f"apres {user.failed_login_attempts} echecs.")
            session.commit()
            return None
        except Exception as e:
            logger.error(f"Erreur authenticate_user : {e}")
            return None
        finally:
            session.close()

    def get_lockout_message(self, username: str) -> str | None:
        """
        À appeler après un échec de authenticate_user() pour savoir si le
        compte est verrouillé (et combien de temps il reste), afin d'afficher
        un message précis à l'utilisateur. Retourne None si le compte n'est
        pas verrouillé (échec simple de mot de passe).
        """
        from models import User
        from datetime import datetime
        session = self.get_session()
        if session is None:
            return None
        try:
            user = session.query(User).filter_by(username=username).first()
            if not user or not user.locked_until or user.locked_until <= datetime.now():
                return None
            remaining = int((user.locked_until - datetime.now()).total_seconds() // 60) + 1
            return (
                f"Compte temporairement verrouillé suite à plusieurs échecs de connexion.\n"
                f"Réessayez dans environ {remaining} minute(s)."
            )
        except Exception as e:
            logger.error(f"Erreur get_lockout_message : {e}")
            return None
        finally:
            session.close()

    def get_all_users(self) -> list:
        """Retourne la liste de tous les utilisateurs."""
        from models import User
        session = self.get_session()
        if session is None:
            return []
        try:
            users = session.query(User).order_by(User.username).all()
            session.expunge_all()
            return users
        except Exception as e:
            logger.error(f"Erreur get_all_users : {e}")
            return []
        finally:
            session.close()

    def create_user(self, username: str, password: str, email: str,
                    nom: str = "", prenom: str = "", is_admin: bool = False,
                    permissions_json: str | None = None) -> tuple:
        """
        Crée un nouvel utilisateur.
        Retourne (True, user) ou (False, message_erreur).
        """
        from models import User, Societe
        session = self.get_session()
        if session is None:
            return False, "Impossible d'ouvrir une session."
        try:
            if not password or len(password.strip()) < 8:
                return False, "Le mot de passe doit contenir au moins 8 caractères."
            # Vérification unicité
            if session.query(User).filter_by(username=username).first():
                return False, f"L'identifiant '{username}' est déjà utilisé."
            if email and session.query(User).filter_by(email=email).first():
                return False, f"L'adresse email '{email}' est déjà utilisée."

            user = User(
                username=username,
                email=email or f"{username}@local.com",
                nom=nom,
                prenom=prenom,
                is_admin=is_admin,
                is_active=True,
                permissions_json=permissions_json,
            )
            user.set_password(password)
            if permissions_json and not is_admin:
                from permissions_manager import parse_permissions_json
                perms = parse_permissions_json(permissions_json)
                if not perms["all_societes"] and perms["societe_ids"]:
                    user.societes = session.query(Societe).filter(
                        Societe.id.in_(perms["societe_ids"])
                    ).all()
            session.add(user)
            session.commit()
            session.expunge(user)
            logger.info(f"Utilisateur créé : {username}")
            return True, user
        except Exception as e:
            session.rollback()
            logger.error(f"Erreur create_user : {e}")
            return False, str(e)
        finally:
            session.close()

    def update_user(self, user_id: int, nom: str | None = None, prenom: str | None = None,
                    email: str | None = None, is_admin: bool | None = None,
                    new_password: str | None = None,
                    permissions_json: str | None = None) -> tuple:
        """
        Met à jour les informations d'un utilisateur.
        Retourne (True, "") ou (False, message_erreur).
        """
        from models import User, Societe
        session = self.get_session()
        if session is None:
            return False, "Impossible d'ouvrir une session."
        try:
            user = session.query(User).filter_by(id=user_id).first()
            if not user:
                return False, f"Utilisateur ID {user_id} introuvable."
            if nom is not None:
                user.nom = nom
            if prenom is not None:
                user.prenom = prenom
            if email is not None:
                email_clean = email.strip()
                if email_clean:
                    dup_em = (
                        session.query(User)
                        .filter(User.email == email_clean, User.id != user.id)
                        .first()
                    )
                    if dup_em is not None:
                        return False, f"L'adresse email '{email_clean}' est déjà utilisée."
                user.email = email_clean or user.email
            if is_admin is not None:
                if user.is_admin and not is_admin:
                    other_admins = (
                        session.query(User)
                        .filter(User.is_admin == True, User.is_active == True, User.id != user.id)
                        .count()
                    )
                    if other_admins == 0:
                        return False, "Impossible de retirer le rôle administrateur au dernier administrateur actif."
                user.is_admin = is_admin
            if new_password:
                if len(new_password.strip()) < 8:
                    return False, "Le nouveau mot de passe doit contenir au moins 8 caractères."
                user.set_password(new_password)
            if permissions_json is not None:
                user.permissions_json = permissions_json
                from permissions_manager import parse_permissions_json
                perms = parse_permissions_json(permissions_json)
                if user.is_admin or perms["all_societes"]:
                    user.societes = []
                else:
                    user.societes = session.query(Societe).filter(
                        Societe.id.in_(perms["societe_ids"])
                    ).all() if perms["societe_ids"] else []
            session.commit()
            return True, ""
        except Exception as e:
            session.rollback()
            logger.error(f"Erreur update_user : {e}")
            return False, str(e)
        finally:
            session.close()

    def toggle_user_active(self, user_id: int) -> tuple:
        """Active ou désactive un utilisateur. Retourne (True, nouvel_état) ou (False, erreur)."""
        from models import User
        session = self.get_session()
        if session is None:
            return False, "Session indisponible."
        try:
            user = session.query(User).filter_by(id=user_id).first()
            if not user:
                return False, f"Utilisateur ID {user_id} introuvable."
            if user.is_active and user.is_admin:
                other_admins = (
                    session.query(User)
                    .filter(User.is_admin == True, User.is_active == True, User.id != user.id)
                    .count()
                )
                if other_admins == 0:
                    return False, "Impossible de désactiver le dernier administrateur actif."
            user.is_active = not user.is_active
            session.commit()
            return True, user.is_active
        except Exception as e:
            session.rollback()
            logger.error(f"Erreur toggle_user_active : {e}")
            return False, str(e)
        finally:
            session.close()

    def request_password_reset_code(self, email: str) -> tuple:
        """
        🔒 ÉTAPE 1 du réinit mot de passe — génère un code de vérification à
        6 chiffres, valable 15 minutes, et l'envoie PAR EMAIL UNIQUEMENT.

        ⚠️ Le code n'est JAMAIS affiché/retourné à l'appelant : sans accès à
        la boîte email associée au compte, impossible de continuer. Si aucun
        serveur SMTP n'est configuré, la demande est refusée (on ne révèle
        rien localement, contrairement à l'ancien comportement).

        Retourne (True, "") si le code a été envoyé, (False, message) sinon.
        Le message ne confirme jamais explicitement si l'email existe en base
        (évite l'énumération de comptes).
        """
        import secrets
        from datetime import datetime, timedelta
        from models import User

        GENERIC_OK = (True, "Si un compte existe pour cet email, un code de "
                            "vérification vient d'être envoyé.")

        # Vérifier la configuration SMTP AVANT d'interroger l'existence du compte (anti-énumération)
        cfg_smtp = _load_settings_dict()
        smtp_block = cfg_smtp.get("smtp") if isinstance(cfg_smtp.get("smtp"), dict) else {}
        has_smtp = bool(
            (smtp_block.get("host") and smtp_block.get("user"))
            or (cfg_smtp.get("smtp_host") and cfg_smtp.get("smtp_user"))
        )
        if not has_smtp:
            return False, (
                "Aucun serveur email n'est configuré sur cette installation.\n"
                "Contactez votre administrateur pour réinitialiser votre mot de passe."
            )

        session = self.get_session()
        if session is None:
            return False, "Impossible d'ouvrir une session."
        try:
            user = session.query(User).filter_by(email=email, is_active=True).first()
            if not user:
                # ⚠️ Réponse IDENTIQUE que l'email existe ou non, pour ne pas
                # permettre à un attaquant de découvrir quels emails sont valides.
                return GENERIC_OK

            code = f"{secrets.randbelow(1_000_000):06d}"
            user.reset_code = code
            user.reset_code_expires = datetime.now() + timedelta(minutes=15)
            session.commit()
            if not hasattr(self, "_reset_otp_attempts"):
                self._reset_otp_attempts = {}
            self._reset_otp_attempts.pop((email or "").strip().lower(), None)

            email_sent = self._send_reset_code_email(email, user.username, code)
            if not email_sent:
                user.reset_code = None
                user.reset_code_expires = None
                session.commit()
                return False, (
                    "Impossible d'envoyer l'email de vérification (erreur SMTP).\n"
                    "Contactez votre administrateur pour réinitialiser votre mot de passe."
                )
            return GENERIC_OK
        except Exception as e:
            session.rollback()
            logger.error(f"Erreur request_password_reset_code : {e}")
            return False, "Une erreur est survenue."
        finally:
            session.close()

    def confirm_password_reset(self, email: str, code: str, new_password: str) -> tuple:
        """
        🔒 ÉTAPE 2 du réinit mot de passe — vérifie le code reçu par email et
        applique le NOUVEAU mot de passe choisi par l'utilisateur (jamais un
        mot de passe généré par le serveur).

        Retourne (True, "") si succès, (False, message_erreur) sinon.
        """
        from datetime import datetime
        import secrets
        from models import User

        if len(new_password or "") < 8:
            return False, "Le mot de passe doit contenir au moins 8 caractères."

        session = self.get_session()
        if session is None:
            return False, "Impossible d'ouvrir une session."
        try:
            user = session.query(User).filter_by(email=email, is_active=True).first()
            if not user or not user.reset_code or not user.reset_code_expires:
                return False, "Code invalide ou expiré."
            if user.reset_code_expires < datetime.now():
                user.reset_code = None
                user.reset_code_expires = None
                session.commit()
                return False, "Ce code a expiré. Veuillez en demander un nouveau."
            code_str = (user.reset_code or "")
            email_key = (email or "").strip().lower()
            if not hasattr(self, "_reset_otp_attempts"):
                self._reset_otp_attempts = {}
            if not secrets.compare_digest(code_str, code):
                attempts = self._reset_otp_attempts.get(email_key, 0) + 1
                self._reset_otp_attempts[email_key] = attempts
                if attempts >= 5:
                    user.reset_code = None
                    user.reset_code_expires = None
                    session.commit()
                    self._reset_otp_attempts.pop(email_key, None)
                    return False, "Trop de tentatives invalides. Ce code a été annulé ; veuillez en demander un nouveau."
                return False, "Code invalide ou expiré."

            self._reset_otp_attempts.pop(email_key, None)

            user.set_password(new_password)
            user.reset_code = None
            user.reset_code_expires = None
            user.must_change_password = False
            user.failed_login_attempts = 0
            user.locked_until = None
            session.commit()
            logger.info(f"Mot de passe réinitialisé (avec vérification email) pour {user.username}")
            return True, ""
        except Exception as e:
            session.rollback()
            logger.error(f"Erreur confirm_password_reset : {e}")
            return False, "Une erreur est survenue."
        finally:
            session.close()

    def _send_reset_code_email(self, to_email: str, username: str, code: str) -> bool:
        """
        Envoie le code de vérification à 6 chiffres par SMTP.
        Lit la config SMTP de settings.json.
        Retourne True si envoi réussi, False sinon (sans lever d'exception).
        """
        import smtplib
        import json as _json
        from email.mime.text import MIMEText
        from email.mime.multipart import MIMEMultipart

        try:
            settings_path = APP_DIR / "settings.json"
            if not settings_path.exists():
                return False
            cfg = _json.loads(settings_path.read_text(encoding="utf-8"))
            smtp_cfg = cfg.get("smtp", {})
            host     = smtp_cfg.get("host", "")
            port     = int(smtp_cfg.get("port", 587))
            user     = smtp_cfg.get("user", "")
            import config_manager
            password = config_manager.decrypt_secret(smtp_cfg.get("password", ""))  # 🔒 supporte les valeurs chiffrées ('enc:...')
            sender   = smtp_cfg.get("from", user)

            if not host or not user:
                logger.info("SMTP non configuré — pas d'envoi email.")
                return False

            msg = MIMEMultipart("alternative")
            msg["Subject"] = "GestionDeclarations — Code de vérification"
            msg["From"]    = sender
            msg["To"]      = to_email

            body = (
                f"Bonjour {username},\n\n"
                f"Voici votre code de vérification pour réinitialiser votre mot de passe :\n\n"
                f"    {code}\n\n"
                "Ce code est valable 15 minutes. Si vous n'êtes pas à l'origine de\n"
                "cette demande, ignorez cet email — votre mot de passe actuel reste valide.\n\n"
                "— Équipe GestionDeclarations"
            )
            msg.attach(MIMEText(body, "plain", "utf-8"))

            with smtplib.SMTP(host, port, timeout=10) as server:
                server.ehlo()
                server.starttls()
                server.login(user, password)
                server.sendmail(sender, to_email, msg.as_string())

            logger.info(f"Email code de verification envoye a {to_email}")
            return True

        except Exception as e:
            logger.warning(f"Envoi email code echoue : {e}")
            return False
