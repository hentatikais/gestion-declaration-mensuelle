# -*- coding: utf-8 -*-
"""
updater_qt.py
=============
Intégration des mises à jour automatiques via **Velopack** (GitHub Releases) :
- Initialisation au démarrage (`init_velopack_app`) avant Qt / DB pour traiter
  les hooks Velopack (`--veloapp-install`, `--veloapp-updated`, etc.) et
  appliquer silencieusement une mise à jour déjà téléchargée.
- Vérification asynchrone en arrière-plan (`UpdateCheckThread`) sans bloquer
  le démarrage ni figer l'interface.
- Dialogue interactif (`UpdateDialogQt`) avec barre de progression,
  téléchargement (`download_updates`) et redémarrage propre après arrêt de
  PostgreSQL embarqué (`apply_updates_and_restart`).

Dépendance optionnelle : `pip install velopack`
Si `velopack` n'est pas installé (mode développement) ou si l'application n'a
pas été installée via le setup Velopack, toutes les fonctions se dégradent
proprement sans lever d'erreur bloquante.
"""
from __future__ import annotations

import logging
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from constants import APP_ID, APP_VERSION, GITHUB_REPO_URL
from msgbox_qt import styled_critical, styled_info, styled_warning
from theme_qt import COLORS

logger = logging.getLogger(__name__)


@dataclass
class UpdateCheckResult:
    """Résultat structuré d'une vérification de mise à jour Velopack."""

    available: bool = False
    current_version: str = APP_VERSION
    target_version: Optional[str] = None
    release_notes: str = ""
    update_info: Any = None
    is_installed: bool = False
    velopack_available: bool = False
    error: Optional[str] = None


def is_velopack_available() -> bool:
    """Retourne True si le paquet Python `velopack` est importable."""
    try:
        import velopack  # type: ignore[import-not-found]  # noqa: F401
        return True
    except ImportError:
        return False


def _default_allow_prereleases() -> bool:
    """Active par défaut la détection des pré-versions si l'application installée est elle-même en alpha/beta/rc."""
    v = (APP_VERSION or "").lower()
    return any(tag in v for tag in ("-alpha", "-beta", "-rc"))


def get_update_settings() -> dict[str, Any]:
    """Lit les préférences de mise à jour depuis `app_state.json` (avec valeurs par défaut)."""
    default_pre = _default_allow_prereleases()
    defaults: dict[str, Any] = {
        "auto_check_updates": True,
        "update_source_url": GITHUB_REPO_URL,
        "update_prereleases": default_pre,
        "update_channel": "",
        "update_github_token": "",
        "update_github_token_encrypted": False,
    }
    try:
        from config_manager import decrypt_secret, get_app_config
        cfg = get_app_config()
        raw_tok = str(cfg.get("update_github_token") or "").strip()
        dec_tok = decrypt_secret(raw_tok) if raw_tok else ""
        return {
            "auto_check_updates": bool(cfg.get("auto_check_updates", True)),
            "update_source_url": str(cfg.get("update_source_url") or GITHUB_REPO_URL).strip(),
            "update_prereleases": bool(cfg.get("update_prereleases", default_pre)),
            "update_channel": str(cfg.get("update_channel") or "").strip(),
            "update_github_token": dec_tok.strip(),
            "update_github_token_encrypted": raw_tok.startswith("enc:") and bool(dec_tok),
        }
    except Exception as e:
        logger.debug(f"get_update_settings: {e}")
        return defaults


def save_update_settings(
    auto_check: Optional[bool] = None,
    source_url: Optional[str] = None,
    prereleases: Optional[bool] = None,
    channel: Optional[str] = None,
    github_token: Optional[str] = None,
) -> None:
    """Persiste les préférences de mise à jour dans `app_state.json` (jeton chiffré)."""
    try:
        from config_manager import encrypt_secret, get_app_config, save_app_config
        cfg = get_app_config()
        if auto_check is not None:
            cfg["auto_check_updates"] = auto_check
        if source_url is not None:
            cfg["update_source_url"] = source_url.strip() or GITHUB_REPO_URL
        if prereleases is not None:
            cfg["update_prereleases"] = prereleases
        if channel is not None:
            cfg["update_channel"] = channel.strip()
        if github_token is not None:
            tok_clean = github_token.strip()
            cfg["update_github_token"] = encrypt_secret(tok_clean) if tok_clean else ""
        save_app_config(cfg)
    except Exception as e:
        logger.warning(f"save_update_settings: {e}")


def _resolve_github_token() -> Optional[str]:
    """Résout le jeton GitHub depuis l'environnement, `app_state.json` ou `github_token.txt`."""
    env_tok = (os.environ.get("GD_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()
    if env_tok:
        return env_tok

    cfg_tok = (get_update_settings().get("update_github_token") or "").strip()
    if cfg_tok:
        return cfg_tok

    candidates: list[Path] = []
    try:
        from config_manager import APP_DIR
        candidates.append(APP_DIR / "github_token.txt")
    except Exception:
        pass
    try:
        candidates.append(Path(sys.executable).resolve().parent / "github_token.txt")
        candidates.append(Path(__file__).resolve().parent / "github_token.txt")
    except Exception:
        pass

    for path in candidates:
        try:
            if path.is_file():
                tok = path.read_text(encoding="utf-8").strip()
                if tok:
                    return tok
        except Exception:
            pass
    return None


def init_velopack_app() -> bool:
    """Initialise le runtime Velopack au tout début de `__main__`.

    Traite les hooks d'installation/désinstallation/mise à jour Velopack
    (et quitte le processus si lancé en mode hook) et applique les mises à jour
    en attente au démarrage (`set_auto_apply_on_startup(True)`).

    Retourne True si `velopack` est disponible et initialisé, False sinon.
    """
    if "PYTEST_CURRENT_TEST" in os.environ:
        return False
    # En mode développement (lancé via python.exe hors installation Velopack),
    # ne pas invoquer velopack.App().run() sauf si un hook --veloapp-* est passé
    # ou si un manifeste Velopack (sq.version) existe à côté de l'exécutable.
    has_velo_arg = any(a.startswith("--veloapp-") for a in sys.argv[1:])
    exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    has_manifest = (
        os.path.exists(os.path.join(exe_dir, "sq.version"))
        or os.path.exists(os.path.join(os.path.dirname(exe_dir), "Update.exe"))
    )
    if not (has_velo_arg or has_manifest):
        return False
    try:
        import velopack  # type: ignore[import-not-found]
    except ImportError:
        return False

    try:
        builder = velopack.App()
        if hasattr(builder, "set_auto_apply_on_startup"):
            builder = builder.set_auto_apply_on_startup(True)
        builder.run()
        return True
    except SystemExit:
        raise
    except Exception as e:
        logger.debug(f"init_velopack_app: {e}")
        return False


def _build_source(source_url: Optional[str] = None, prereleases: Optional[bool] = None):
    """Construit la source Velopack (`GithubSource` si URL GitHub, sinon URL/HttpSource)."""
    import velopack  # type: ignore[import-not-found]

    settings = get_update_settings()
    url = (source_url or settings["update_source_url"] or GITHUB_REPO_URL).strip()
    pre = settings["update_prereleases"] if prereleases is None else prereleases
    token = _resolve_github_token()

    if "github.com/" in url.lower() and hasattr(velopack, "GithubSource"):
        try:
            return velopack.GithubSource(url, token, pre)
        except TypeError:
            return velopack.GithubSource(url)
    return url


def _create_update_manager(source_url: Optional[str] = None, prereleases: Optional[bool] = None):
    """Instancie `velopack.UpdateManager` avec gestion d'options/canal éventuels."""
    import velopack  # type: ignore[import-not-found]

    src = _build_source(source_url=source_url, prereleases=prereleases)
    channel = get_update_settings().get("update_channel", "")
    if channel and hasattr(velopack, "UpdateOptions"):
        try:
            opts = velopack.UpdateOptions(
                AllowVersionDowngrade=False,
                MaximumDeltasBeforeFallback=10,
                ExplicitChannel=channel,
            )
            return velopack.UpdateManager(src, opts)
        except Exception:
            pass
    return velopack.UpdateManager(src)


def is_velopack_installed() -> bool:
    """Retourne True si l'application tourne dans une installation Velopack active."""
    if not is_velopack_available():
        return False
    try:
        mgr = _create_update_manager()
        if hasattr(mgr, "is_installed"):
            return bool(mgr.is_installed)
        if hasattr(mgr, "get_is_installed"):
            return bool(mgr.get_is_installed())
        if hasattr(mgr, "current_version"):
            return bool(mgr.current_version)
        return False
    except Exception:
        return False


def get_installed_version() -> str:
    """Retourne la version Velopack installée si disponible, sinon `APP_VERSION`."""
    if is_velopack_available():
        try:
            mgr = _create_update_manager()
            for attr in ("current_version", "get_current_version"):
                v = getattr(mgr, attr, None)
                if callable(v):
                    v = v()
                if v:
                    return str(v)
        except Exception:
            pass
    return APP_VERSION


def _extract_release_metadata(update_info: Any) -> tuple[Optional[str], str]:
    """Extrait `(version, notes_html_ou_texte)` d'un objet `UpdateInfo` Velopack."""
    if update_info is None:
        return None, ""
    rel = (
        getattr(update_info, "TargetFullRelease", None)
        or getattr(update_info, "target_full_release", None)
    )
    if rel is None:
        return None, ""
    ver = getattr(rel, "Version", None) or getattr(rel, "version", None)
    notes = (
        getattr(rel, "NotesMarkdown", None)
        or getattr(rel, "notes_markdown", None)
        or getattr(rel, "NotesHTML", None)
        or getattr(rel, "notes_html", None)
        or ""
    )
    return (str(ver) if ver else None), str(notes or "")


def check_for_updates(
    source_url: Optional[str] = None,
    prereleases: Optional[bool] = None,
) -> UpdateCheckResult:
    """Vérifie de manière sûre s'il existe une nouvelle version sur GitHub Releases."""
    if not is_velopack_available():
        return UpdateCheckResult(
            available=False,
            current_version=APP_VERSION,
            is_installed=False,
            velopack_available=False,
            error="Le module Python 'velopack' n'est pas installé dans cet environnement.",
        )

    try:
        mgr = _create_update_manager(source_url=source_url, prereleases=prereleases)
        cur_ver = get_installed_version()
        installed = True
        if hasattr(mgr, "is_installed"):
            installed = bool(mgr.is_installed)
        elif hasattr(mgr, "get_is_installed"):
            installed = bool(mgr.get_is_installed())

        if not installed:
            return UpdateCheckResult(
                available=False,
                current_version=cur_ver,
                is_installed=False,
                velopack_available=True,
                error=(
                    "Application exécutée hors installation Velopack "
                    "(mode développement ou exécutable portable non installé via Setup)."
                ),
            )

        info = mgr.check_for_updates()
        if not info:
            return UpdateCheckResult(
                available=False,
                current_version=cur_ver,
                is_installed=True,
                velopack_available=True,
            )

        target_ver, notes = _extract_release_metadata(info)
        return UpdateCheckResult(
            available=True,
            current_version=cur_ver,
            target_version=target_ver,
            release_notes=notes,
            update_info=info,
            is_installed=True,
            velopack_available=True,
        )
    except Exception as e:
        logger.info(f"check_for_updates: {e}")
        return UpdateCheckResult(
            available=False,
            current_version=get_installed_version(),
            is_installed=is_velopack_installed(),
            velopack_available=True,
            error=str(e),
        )


def stop_embedded_services_for_update() -> None:
    """Arrête proprement PostgreSQL embarqué et libère les pools SQLAlchemy
    avant que Velopack remplace le répertoire de l'application."""
    try:
        import database_pg
        for engine in list(database_pg.DatabaseManager._engine_cache.values()):
            try:
                engine.dispose()
            except Exception:
                pass
        database_pg.DatabaseManager._engine_cache.clear()
        database_pg.DatabaseManager._session_cache.clear()
        stop_pg = getattr(database_pg, "_pg_atexit_stop", None)
        if callable(stop_pg):
            stop_pg()
        stop_pg0 = getattr(database_pg, "_pg_atexit_stop_pg0", None)
        if callable(stop_pg0):
            stop_pg0()
    except Exception as e:
        logger.debug(f"stop_embedded_services_for_update: {e}")


def download_and_apply_update(
    update_info: Any,
    progress_cb: Optional[Callable[[int], None]] = None,
    source_url: Optional[str] = None,
) -> None:
    """Télécharge puis applique la mise à jour et redémarre l'application."""
    mgr = _create_update_manager(source_url=source_url)
    if progress_cb is not None:
        try:
            mgr.download_updates(update_info, progress_cb)
        except TypeError:
            mgr.download_updates(update_info)
    else:
        mgr.download_updates(update_info)

    stop_embedded_services_for_update()
    mgr.apply_updates_and_restart(update_info)


# ─────────────────────────────────────────────────────────────────────────────
# Threads QThread pour vérification & téléchargement non bloquants
# ─────────────────────────────────────────────────────────────────────────────

_ORPHAN_THREADS: list[QThread] = []


class UpdateCheckThread(QThread):
    """Vérifie les mises à jour en arrière-plan sans bloquer l'UI."""

    finished_check = Signal(object)  # UpdateCheckResult

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)

    def run(self) -> None:
        res = check_for_updates()
        self.finished_check.emit(res)


class UpdateDownloadThread(QThread):
    """Télécharge la mise à jour en arrière-plan avec progression."""

    progress_changed = Signal(int)
    download_finished = Signal(bool, str)

    def __init__(self, update_info: Any, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._update_info = update_info

    def run(self) -> None:
        try:
            mgr = _create_update_manager()
            try:
                mgr.download_updates(self._update_info, lambda pct: self.progress_changed.emit(int(pct)))
            except TypeError:
                mgr.download_updates(self._update_info)
            self.progress_changed.emit(100)
            self.download_finished.emit(True, "")
        except Exception as e:
            logger.error(f"UpdateDownloadThread: {e}", exc_info=True)
            self.download_finished.emit(False, str(e))


# ─────────────────────────────────────────────────────────────────────────────
# Dialogue interactif des mises à jour
# ─────────────────────────────────────────────────────────────────────────────

def _upd_btn_style(bg: str, fg: str = "#FFFFFF") -> str:
    from PySide6.QtGui import QColor
    hover_bg = QColor(bg).darker(115).name()
    pressed_bg = QColor(bg).darker(128).name()
    return (
        f"QPushButton {{ background-color: {bg}; color: {fg}; border: none; "
        f"border-radius: 6px; padding: 7px 14px; font-weight: 600; min-height: 28px; outline: none; }} "
        f"QPushButton:hover {{ background-color: {hover_bg}; }} "
        f"QPushButton:pressed {{ background-color: {pressed_bg}; }} "
        "QPushButton:disabled { background-color: #CBD5E1; color: #64748B; border: 1px solid #CBD5E1; }"
    )


class UpdateDialogQt(QDialog):
    """Fenêtre de vérification, téléchargement et application des mises à jour Velopack."""

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        initial_result: Optional[UpdateCheckResult] = None,
    ):
        super().__init__(parent)
        self._result = initial_result
        self._check_thread: Optional[UpdateCheckThread] = None
        self._dl_thread: Optional[UpdateDownloadThread] = None
        self.setWindowTitle("🔄 Mises à jour — GestionDéclarations")
        self.setModal(True)
        self.setMinimumSize(560, 400)
        self.resize(620, 440)
        self._build_ui()
        if initial_result is not None:
            self._apply_result(initial_result)
        else:
            self._start_check()

    def _build_ui(self) -> None:
        vl = QVBoxLayout(self)
        vl.setContentsMargins(18, 16, 18, 14)
        vl.setSpacing(10)

        hdr = QLabel(f"<b>🔄 Mise à jour logicielle (Velopack)</b>")
        hdr.setStyleSheet(f"font-size: 13pt; color: {COLORS.get('primary', '#2563EB')};")
        vl.addWidget(hdr)

        cur_ver = get_installed_version()
        settings = get_update_settings()
        self._lbl_meta = QLabel(
            f"Application : <b>{APP_ID}</b>  |  Version installée : <b>v{cur_ver}</b><br>"
            f"<span style='color:{COLORS.get('text_secondary', '#64748B')}; font-size:9pt;'>"
            f"Source : {settings['update_source_url']}</span>"
        )
        self._lbl_meta.setWordWrap(True)
        vl.addWidget(self._lbl_meta)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {COLORS.get('border', '#CBD5E1')};")
        vl.addWidget(sep)

        self._lbl_status = QLabel("🔍 Vérification des mises à jour en cours…")
        self._lbl_status.setWordWrap(True)
        self._lbl_status.setStyleSheet(
            "padding: 8px 12px; border-radius: 6px; font-weight: 600; "
            "background-color: #EFF6FF; color: #1E40AF; border: 1px solid #93C5FD;"
        )
        vl.addWidget(self._lbl_status)

        self._notes = QTextBrowser()
        self._notes.setOpenExternalLinks(True)
        self._notes.setPlaceholderText("Notes de version…")
        vl.addWidget(self._notes, stretch=1)

        self._progress = QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._progress.setVisible(False)
        vl.addWidget(self._progress)

        self._chk_auto = QCheckBox("Vérifier automatiquement les mises à jour au démarrage")
        self._chk_auto.setChecked(settings["auto_check_updates"])
        self._chk_auto.toggled.connect(lambda c: save_update_settings(auto_check=c))
        vl.addWidget(self._chk_auto)

        tok_row = QHBoxLayout()
        tok_row.setSpacing(6)
        tok_lbl = QLabel("🔑 Jeton GitHub :")
        tok_lbl.setStyleSheet(f"color: {COLORS.get('text_secondary', '#475569')}; font-size: 9pt;")
        tok_row.addWidget(tok_lbl)
        self._txt_token = QLineEdit()
        self._txt_token.setEchoMode(QLineEdit.EchoMode.Password)
        self._txt_token.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        tok_row.addWidget(self._txt_token, stretch=1)

        btn_save_tok = QPushButton("Enregistrer")
        btn_save_tok.setStyleSheet(_upd_btn_style("#475569"))
        btn_save_tok.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save_tok.clicked.connect(self._save_token)
        tok_row.addWidget(btn_save_tok)

        btn_clear_tok = QPushButton("🗑️")
        btn_clear_tok.setToolTip("Supprimer le jeton enregistré")
        btn_clear_tok.setStyleSheet(_upd_btn_style("#DC2626"))
        btn_clear_tok.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear_tok.clicked.connect(self._clear_token)
        tok_row.addWidget(btn_clear_tok)
        vl.addLayout(tok_row)

        self._lbl_tok_state = QLabel()
        self._lbl_tok_state.setStyleSheet(f"font-size: 8.5pt; color: {COLORS.get('text_secondary', '#64748B')};")
        self._refresh_token_badge()
        vl.addWidget(self._lbl_tok_state)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self._btn_check = QPushButton("🔍 Vérifier maintenant")
        self._btn_check.setStyleSheet(_upd_btn_style("#2563EB"))
        self._btn_check.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_check.clicked.connect(self._start_check)
        foot.addWidget(self._btn_check)

        self._btn_install = QPushButton("⬇️ Télécharger et redémarrer")
        self._btn_install.setStyleSheet(_upd_btn_style("#059669"))
        self._btn_install.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_install.setEnabled(False)
        self._btn_install.clicked.connect(self._start_download)
        foot.addWidget(self._btn_install)

        foot.addStretch()
        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(_upd_btn_style("#64748B"))
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

    def _refresh_token_badge(self) -> None:
        st = get_update_settings()
        if st.get("update_github_token_encrypted"):
            self._txt_token.setPlaceholderText("•••••••••••• (jeton chiffré enregistré — saisir pour remplacer)")
            self._lbl_tok_state.setText("🔒 Jeton enregistré et chiffré (non consultable dans l'interface).")
        elif st.get("update_github_token"):
            self._txt_token.setPlaceholderText("•••••••••••• (jeton présent — saisir pour remplacer)")
            self._lbl_tok_state.setText("🔑 Jeton détecté (sera chiffré au prochain enregistrement).")
        else:
            self._txt_token.setPlaceholderText("Collez un jeton github_pat_… (stocké chiffré en local)")
            self._lbl_tok_state.setText("🔓 Aucun jeton enregistré (requis uniquement si le dépôt GitHub est privé).")

    def _save_token(self) -> None:
        tok = self._txt_token.text().strip()
        if not tok:
            return
        save_update_settings(github_token=tok)
        self._txt_token.clear()
        self._refresh_token_badge()
        self._start_check()

    def _clear_token(self) -> None:
        self._txt_token.clear()
        save_update_settings(github_token="")
        self._refresh_token_badge()

    def _start_check(self) -> None:
        if self._check_thread is not None and self._check_thread.isRunning():
            return
        self._btn_check.setEnabled(False)
        self._btn_install.setEnabled(False)
        self._lbl_status.setText("🔍 Recherche de mises à jour sur GitHub Releases…")
        self._lbl_status.setStyleSheet(
            "padding: 8px 12px; border-radius: 6px; font-weight: 600; "
            "background-color: #EFF6FF; color: #1E40AF; border: 1px solid #93C5FD;"
        )
        self._check_thread = UpdateCheckThread(self)
        self._check_thread.finished_check.connect(self._apply_result)
        self._check_thread.start()

    def _apply_result(self, res: UpdateCheckResult) -> None:
        self._result = res
        self._btn_check.setEnabled(True)

        if res.error:
            self._lbl_status.setText(f"ℹ️ {res.error}")
            self._lbl_status.setStyleSheet(
                "padding: 8px 12px; border-radius: 6px; font-weight: 600; "
                "background-color: #FFFBEB; color: #B45309; border: 1px solid #FCD34D;"
            )
            self._btn_install.setEnabled(False)
            return

        from theme_qt import badge_style
        if res.available:
            self._lbl_status.setText(
                f"✨ Nouvelle version disponible : v{res.target_version} "
                f"(actuelle : v{res.current_version})"
            )
            self._lbl_status.setStyleSheet(badge_style("success", padding="8px 12px", radius=6, bold=True))
            self._notes.setPlainText(
                res.release_notes or f"Version {res.target_version} prête à être téléchargée."
            )
            self._btn_install.setEnabled(True)
        else:
            self._lbl_status.setText(
                f"✅ Votre application est à jour (v{res.current_version})."
            )
            self._lbl_status.setStyleSheet(badge_style("success", padding="8px 12px", radius=6, bold=False))
            self._btn_install.setEnabled(False)

    def _start_download(self) -> None:
        if not self._result or not self._result.update_info:
            return
        self._btn_check.setEnabled(False)
        self._btn_install.setEnabled(False)
        self._progress.setVisible(True)
        self._progress.setValue(0)
        self._lbl_status.setText("⬇️ Téléchargement de la mise à jour en cours…")

        self._dl_thread = UpdateDownloadThread(self._result.update_info, self)
        self._dl_thread.progress_changed.connect(self._progress.setValue)
        self._dl_thread.download_finished.connect(self._on_download_finished)
        self._dl_thread.start()

    def _on_download_finished(self, ok: bool, err: str) -> None:
        if not ok:
            self._btn_check.setEnabled(True)
            self._btn_install.setEnabled(True)
            self._progress.setVisible(False)
            styled_critical(self, "Erreur de mise à jour", f"Échec du téléchargement :\n{err}")
            return

        try:
            if not self._result or not self._result.update_info:
                return
            self._lbl_status.setText("🚀 Application de la mise à jour et redémarrage…")
            stop_embedded_services_for_update()
            mgr = _create_update_manager()
            mgr.apply_updates_and_restart(self._result.update_info)
        except Exception as e:
            logger.error(f"apply_updates_and_restart: {e}", exc_info=True)
            styled_warning(
                self,
                "Mise à jour téléchargée",
                "La mise à jour a été téléchargée.\n"
                "Elle sera appliquée automatiquement au prochain démarrage.\n\n"
                f"Détail : {e}",
            )
            self.accept()

    def _stop_worker_threads(self) -> None:
        if getattr(self, "_threads_cleaned", False):
            return
        self._threads_cleaned = True
        for attr in ("_check_thread", "_dl_thread"):
            th = getattr(self, attr, None)
            if th is None:
                continue
            setattr(self, attr, None)
            try:
                th.disconnect()
            except Exception:
                pass
            if th.isRunning():
                th.quit()
                if not th.wait(300):
                    # Détacher du dialogue pour éviter le crash Qt "QThread: Destroyed while thread is still running"
                    th.setParent(None)
                    _ORPHAN_THREADS.append(th)
                    th.finished.connect(
                        lambda t=th: (_ORPHAN_THREADS.remove(t) if t in _ORPHAN_THREADS else None, t.deleteLater())
                    )

    def done(self, result: int) -> None:
        self._stop_worker_threads()
        super().done(result)

    def closeEvent(self, event) -> None:
        self._stop_worker_threads()
        super().closeEvent(event)
