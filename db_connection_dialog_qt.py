# -*- coding: utf-8 -*-
"""
db_connection_dialog_qt.py
==========================
Dialogue de paramétrage de la connexion à la base de données et de gestion
du **service Windows PostgreSQL** lorsque le serveur PostgreSQL embarqué
(Solo ou Serveur réseau) est sélectionné.
"""
from __future__ import annotations

import json
import logging
import socket
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

import config_manager
from msgbox_qt import styled_critical, styled_info, styled_question, styled_warning
from theme_qt import COLORS
import pg_service_manager as pg_svc

logger = logging.getLogger(__name__)


def _local_ipv4() -> str:
    """Retourne l'adresse IPv4 locale probable (pour aider à configurer les postes clients)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


def _load_db_settings() -> dict[str, Any]:
    p = config_manager.APP_DIR / "settings.json"
    try:
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception as e:
        logger.debug(f"_load_db_settings: {e}")
    return {}


def _save_db_settings(updates: dict[str, Any]) -> None:
    p = config_manager.APP_DIR / "settings.json"
    cfg = _load_db_settings()
    cfg.update(updates)
    config_manager.APP_DIR.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg, indent=4, ensure_ascii=False), encoding="utf-8")


def _btn_style(bg: str, fg: str = "#FFFFFF") -> str:
    from PySide6.QtGui import QColor
    hv = QColor(bg).darker(115).name()
    pr = QColor(bg).darker(128).name()
    return (
        f"QPushButton {{ background-color: {bg}; color: {fg}; border: none; "
        f"border-radius: 6px; padding: 7px 14px; font-weight: 600; min-height: 28px; outline: none; }} "
        f"QPushButton:hover {{ background-color: {hv}; }} "
        f"QPushButton:pressed {{ background-color: {pr}; }} "
        "QPushButton:disabled { background-color: #CBD5E1; color: #64748B; border: 1px solid #CBD5E1; }"
    )


class _ServiceActionWorker(QObject):
    """Exécute une action sur le service PostgreSQL hors du thread UI."""

    finished = Signal(bool, str)

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs

    def run(self) -> None:
        try:
            ok, msg = self._fn(*self._args, **self._kwargs)
            self.finished.emit(bool(ok), str(msg or ""))
        except Exception as e:
            logger.error(f"_ServiceActionWorker: {e}", exc_info=True)
            self.finished.emit(False, str(e))


class DbConnectionDialogQt(QDialog):
    """Paramétrage complet de la base de données + installation du service PostgreSQL."""

    def __init__(self, parent: Optional[QWidget] = None, db_manager=None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.settings_changed = False
        self._svc_thread: Optional[QThread] = None
        self._svc_worker: Optional[_ServiceActionWorker] = None
        self._initial_cfg = _load_db_settings()
        self._has_saved_client_pw = bool(self._initial_cfg.get("db_password"))

        self.setWindowTitle("🗄️ Paramétrage connexion base de données")
        self.setModal(True)
        self.setMinimumSize(680, 580)
        self.resize(740, 660)

        self._build_ui()
        self._load_values()
        self._update_mode_panels()
        self._refresh_service_status()

    # ─────────────────────────────────────────────────────────────────────────
    # Construction de l'interface
    # ─────────────────────────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        hdr = QLabel("<b>🗄️ Paramétrage de la connexion à la base de données</b>")
        hdr.setStyleSheet(f"font-size: 13pt; color: {COLORS.get('primary_dark', '#1E3A8A')};")
        root.addWidget(hdr)

        sub = QLabel(
            f"Dossier des données : <code>{config_manager.APP_DIR}</code>"
            + (
                f"  |  Actif : <b>{getattr(self.db_manager, 'db_type', '?')} "
                f"({getattr(self.db_manager, 'db_mode', '?')})</b>"
                if self.db_manager is not None
                else ""
            )
        )
        sub.setWordWrap(True)
        sub.setStyleSheet(f"color: {COLORS.get('text_secondary', '#64748B')}; font-size: 9pt;")
        root.addWidget(sub)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        vl = QVBoxLayout(body)
        vl.setContentsMargins(2, 2, 6, 2)
        vl.setSpacing(12)

        # ── 1. Choix du moteur / mode ────────────────────────────────────────
        grp_mode = QGroupBox("1. Mode de connexion")
        m_lay = QVBoxLayout(grp_mode)
        m_lay.setSpacing(6)
        self._mode_group = QButtonGroup(self)

        modes = [
            (
                "sqlite", "autonome",
                "💾 Mode Local (SQLite)",
                "Fichier unique declarations.db — idéal pour un usage simple sur un seul poste.",
            ),
            (
                "postgres", "autonome",
                "🚀 Serveur PostgreSQL embarqué (Solo local)",
                "Moteur PostgreSQL performant en local (127.0.0.1), avec installation possible en service Windows.",
            ),
            (
                "postgres", "serveur",
                "🌐 Serveur PostgreSQL embarqué (Serveur réseau)",
                "Ce poste héberge la base et accepte les postes clients sur le réseau / VPN (service Windows recommandé).",
            ),
            (
                "postgres", "client",
                "🔗 Client PostgreSQL (Poste distant)",
                "Se connecte à un serveur PostgreSQL distant (serveur embarqué d'un autre poste ou PostgreSQL externe).",
            ),
        ]
        self._radios: dict[tuple[str, str], QRadioButton] = {}
        for db_t, db_m, title, desc in modes:
            rb = QRadioButton(title)
            rb.setStyleSheet("font-weight: 600; font-size: 10pt;")
            rb.setProperty("db_type", db_t)
            rb.setProperty("db_mode", db_m)
            rb.toggled.connect(self._update_mode_panels)
            self._mode_group.addButton(rb)
            self._radios[(db_t, db_m)] = rb
            m_lay.addWidget(rb)

            lbl = QLabel(desc)
            lbl.setWordWrap(True)
            lbl.setStyleSheet(
                f"color: {COLORS.get('text_secondary', '#64748B')}; font-size: 8.8pt; "
                "margin-left: 24px; margin-bottom: 4px;"
            )
            m_lay.addWidget(lbl)

        vl.addWidget(grp_mode)

        # ── 2. Paramètres Serveur Réseau ─────────────────────────────────────
        self._grp_server = QGroupBox("2. Paramètres du serveur PostgreSQL réseau")
        sf = QFormLayout(self._grp_server)
        sf.setSpacing(8)

        self._spin_srv_port = QSpinBox()
        self._spin_srv_port.setRange(1024, 65535)
        self._spin_srv_port.setValue(5432)
        sf.addRow("Port d'écoute TCP :", self._spin_srv_port)

        self._txt_net_user = QLineEdit()
        self._txt_net_user.setPlaceholderText("gd_client")
        sf.addRow("Rôle réseau clients :", self._txt_net_user)

        self._txt_cidrs = QLineEdit()
        self._txt_cidrs.setPlaceholderText("192.168.0.0/16, 10.0.0.0/8, 172.16.0.0/12, 100.64.0.0/10")
        sf.addRow("Sous-réseaux autorisés (CIDR) :", self._txt_cidrs)

        info_srv_row = QHBoxLayout()
        self._lbl_srv_hint = QLabel()
        self._lbl_srv_hint.setWordWrap(True)
        self._lbl_srv_hint.setStyleSheet(f"color: {COLORS.get('text_secondary', '#475569')}; font-size: 8.8pt;")
        info_srv_row.addWidget(self._lbl_srv_hint, stretch=1)
        btn_copy_srv = QPushButton("📋 Copier infos client")
        btn_copy_srv.setStyleSheet(_btn_style("#475569"))
        btn_copy_srv.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_copy_srv.clicked.connect(self._copy_server_client_info)
        info_srv_row.addWidget(btn_copy_srv)
        sf.addRow("Accès postes distants :", info_srv_row)
        vl.addWidget(self._grp_server)

        # ── 3. Paramètres Client Distant ─────────────────────────────────────
        self._grp_client = QGroupBox("2. Connexion au serveur PostgreSQL distant")
        cf = QFormLayout(self._grp_client)
        cf.setSpacing(8)

        self._txt_cli_host = QLineEdit()
        self._txt_cli_host.setPlaceholderText("Ex: 192.168.1.50 ou NOM-PC-SERVEUR")
        cf.addRow("Adresse IP / Hôte serveur :", self._txt_cli_host)

        self._spin_cli_port = QSpinBox()
        self._spin_cli_port.setRange(1024, 65535)
        self._spin_cli_port.setValue(5432)
        cf.addRow("Port PostgreSQL :", self._spin_cli_port)

        self._txt_cli_user = QLineEdit()
        self._txt_cli_user.setPlaceholderText("gd_client")
        cf.addRow("Utilisateur :", self._txt_cli_user)

        self._txt_cli_pass = QLineEdit()
        self._txt_cli_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self._txt_cli_pass.setPlaceholderText(
            "•••••••• (déjà enregistré — saisir pour modifier)" if self._has_saved_client_pw
            else "Mot de passe du rôle réseau"
        )
        cf.addRow("Mot de passe :", self._txt_cli_pass)

        test_row = QHBoxLayout()
        self._btn_test_cli = QPushButton("🔍 Tester la connexion")
        self._btn_test_cli.setStyleSheet(_btn_style("#2563EB"))
        self._btn_test_cli.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_test_cli.clicked.connect(self._test_client_connection)
        test_row.addWidget(self._btn_test_cli)
        self._lbl_test_cli = QLabel("")
        self._lbl_test_cli.setWordWrap(True)
        test_row.addWidget(self._lbl_test_cli, stretch=1)
        cf.addRow("", test_row)
        vl.addWidget(self._grp_client)

        # ── 4. Service Windows PostgreSQL (uniquement PostgreSQL embarqué) ───
        self._grp_service = QGroupBox("3. Service Windows PostgreSQL (serveur embarqué)")
        sl = QVBoxLayout(self._grp_service)
        sl.setSpacing(8)

        svc_desc = QLabel(
            "Installer PostgreSQL en tant que service Windows permet un démarrage automatique "
            "avec Windows (y compris sans session utilisateur ouverte et sans fermer la base à la "
            "fermeture de l'application). Nécessite une confirmation administrateur (UAC)."
        )
        svc_desc.setWordWrap(True)
        svc_desc.setStyleSheet(f"color: {COLORS.get('text_secondary', '#475569')}; font-size: 8.8pt;")
        sl.addWidget(svc_desc)

        self._lbl_svc_status = QLabel("État du service : vérification…")
        self._lbl_svc_status.setWordWrap(True)
        self._lbl_svc_status.setStyleSheet(
            "padding: 8px 12px; border-radius: 6px; font-weight: 600; "
            "background-color: #EFF6FF; color: #1E40AF; border: 1px solid #93C5FD;"
        )
        sl.addWidget(self._lbl_svc_status)

        btn_row1 = QHBoxLayout()
        btn_row1.setSpacing(8)
        self._btn_svc_install = QPushButton("🛠️ Installer le service PostgreSQL")
        self._btn_svc_install.setStyleSheet(_btn_style("#059669"))
        self._btn_svc_install.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_svc_install.clicked.connect(self._on_install_service)
        btn_row1.addWidget(self._btn_svc_install)

        self._btn_svc_start = QPushButton("▶️ Démarrer")
        self._btn_svc_start.setStyleSheet(_btn_style("#2563EB"))
        self._btn_svc_start.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_svc_start.clicked.connect(self._on_start_service)
        btn_row1.addWidget(self._btn_svc_start)

        self._btn_svc_stop = QPushButton("⏹️ Arrêter")
        self._btn_svc_stop.setStyleSheet(_btn_style("#D97706"))
        self._btn_svc_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_svc_stop.clicked.connect(self._on_stop_service)
        btn_row1.addWidget(self._btn_svc_stop)
        sl.addLayout(btn_row1)

        btn_row2 = QHBoxLayout()
        btn_row2.setSpacing(8)
        self._btn_svc_reconf = QPushButton("🔄 Appliquer mode / port au service")
        self._btn_svc_reconf.setStyleSheet(_btn_style("#475569"))
        self._btn_svc_reconf.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_svc_reconf.clicked.connect(self._on_reconfigure_service)
        btn_row2.addWidget(self._btn_svc_reconf)

        self._btn_svc_uninstall = QPushButton("🗑️ Désinstaller le service")
        self._btn_svc_uninstall.setStyleSheet(_btn_style("#DC2626"))
        self._btn_svc_uninstall.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_svc_uninstall.clicked.connect(self._on_uninstall_service)
        btn_row2.addWidget(self._btn_svc_uninstall)

        self._btn_svc_refresh = QPushButton("↻")
        self._btn_svc_refresh.setToolTip("Actualiser l'état du service")
        self._btn_svc_refresh.setStyleSheet(_btn_style("#64748B"))
        self._btn_svc_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_svc_refresh.clicked.connect(self._refresh_service_status)
        btn_row2.addWidget(self._btn_svc_refresh)
        sl.addLayout(btn_row2)

        vl.addWidget(self._grp_service)
        vl.addStretch()
        scroll.setWidget(body)
        root.addWidget(scroll, stretch=1)

        # ── Pied de fenêtre ──────────────────────────────────────────────────
        foot = QHBoxLayout()
        foot.addStretch()
        self._btn_save = QPushButton("💾 Enregistrer la configuration")
        self._btn_save.setStyleSheet(_btn_style(COLORS.get("primary", "#2563EB")))
        self._btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_save.clicked.connect(self._save_and_close)
        foot.addWidget(self._btn_save)

        btn_cancel = QPushButton("Fermer")
        btn_cancel.setStyleSheet(_btn_style("#64748B"))
        btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancel.clicked.connect(self.reject)
        foot.addWidget(btn_cancel)
        root.addLayout(foot)

    # ─────────────────────────────────────────────────────────────────────────
    # Chargement & mise à jour de l'UI
    # ─────────────────────────────────────────────────────────────────────────

    def _load_values(self) -> None:
        cfg = self._initial_cfg
        db_type = str(cfg.get("db_type") or (getattr(self.db_manager, "db_type", None) or "postgres"))
        db_mode = str(cfg.get("db_mode") or (getattr(self.db_manager, "db_mode", None) or "autonome"))
        rb = self._radios.get((db_type, db_mode)) or self._radios[("postgres", "autonome")]
        rb.setChecked(True)

        port = int(cfg.get("db_server_port") or 5432)
        self._spin_srv_port.setValue(port)
        self._spin_cli_port.setValue(port)

        self._txt_net_user.setText(str(cfg.get("db_network_user") or "gd_client"))
        cidrs = cfg.get("pg_allowed_cidrs")
        if isinstance(cidrs, list) and cidrs:
            self._txt_cidrs.setText(", ".join(str(x) for x in cidrs))
        else:
            from database_pg import DEFAULT_PG_ALLOWED_CIDRS
            self._txt_cidrs.setText(", ".join(DEFAULT_PG_ALLOWED_CIDRS))

        self._txt_cli_host.setText(str(cfg.get("db_server_host") or ""))
        self._txt_cli_user.setText(str(cfg.get("db_user") or cfg.get("db_network_user") or "gd_client"))

        self._lbl_srv_hint.setText(
            f"IP locale détectée : <b>{_local_ipv4()}</b> — port <b>{port}</b> — rôle <b>{self._txt_net_user.text()}</b>"
        )

    def selected_mode(self) -> tuple[str, str]:
        btn = self._mode_group.checkedButton()
        if btn is not None:
            return str(btn.property("db_type")), str(btn.property("db_mode"))
        return "postgres", "autonome"

    def _is_embedded_postgres(self) -> bool:
        db_t, db_m = self.selected_mode()
        return db_t == "postgres" and db_m in ("autonome", "serveur")

    def _update_mode_panels(self) -> None:
        db_t, db_m = self.selected_mode()
        self._grp_server.setVisible(db_t == "postgres" and db_m == "serveur")
        self._grp_client.setVisible(db_t == "postgres" and db_m == "client")
        self._grp_service.setVisible(self._is_embedded_postgres())

    def _refresh_service_status(self) -> None:
        if not pg_svc.is_supported():
            self._lbl_svc_status.setText("ℹ️ Le gestionnaire de service Windows n'est disponible que sous Windows.")
            for b in (
                self._btn_svc_install, self._btn_svc_start,
                self._btn_svc_stop, self._btn_svc_reconf, self._btn_svc_uninstall,
            ):
                b.setEnabled(False)
            return

        st = pg_svc.service_status()
        label = pg_svc.STATUS_LABELS.get(st, st)
        port = pg_svc.get_service_port()
        installed = st not in (pg_svc.STATUS_NOT_INSTALLED, pg_svc.STATUS_UNKNOWN)

        if st == pg_svc.STATUS_RUNNING:
            bg, fg, bd = "#ECFDF5", "#047857", "#6EE7B7"
            extra = f" (port {port})"
        elif st == pg_svc.STATUS_STOPPED:
            bg, fg, bd = "#FFFBEB", "#B45309", "#FCD34D"
            extra = f" (port configuré {port})"
        elif st == pg_svc.STATUS_NOT_INSTALLED:
            bg, fg, bd = "#F1F5F9", "#334155", "#CBD5E1"
            extra = ""
        else:
            bg, fg, bd = "#FEF2F2", "#B91C1C", "#FCA5A5"
            extra = ""

        self._lbl_svc_status.setText(f"Service « {pg_svc.SERVICE_NAME} » : <b>{label}</b>{extra}")
        self._lbl_svc_status.setStyleSheet(
            f"padding: 8px 12px; border-radius: 6px; font-weight: 600; "
            f"background-color: {bg}; color: {fg}; border: 1px solid {bd};"
        )

        busy = self._svc_thread is not None and self._svc_thread.isRunning()
        self._btn_svc_install.setEnabled((not busy) and st == pg_svc.STATUS_NOT_INSTALLED)
        self._btn_svc_start.setEnabled((not busy) and st == pg_svc.STATUS_STOPPED)
        self._btn_svc_stop.setEnabled((not busy) and st == pg_svc.STATUS_RUNNING)
        self._btn_svc_reconf.setEnabled((not busy) and installed)
        self._btn_svc_uninstall.setEnabled((not busy) and installed)
        self._btn_svc_refresh.setEnabled(not busy)

    # ─────────────────────────────────────────────────────────────────────────
    # Actions service (en QThread pour garder l'UI fluide)
    # ─────────────────────────────────────────────────────────────────────────

    def _run_service_action(self, action_label: str, fn, *args, **kwargs) -> None:
        if self._svc_thread is not None and self._svc_thread.isRunning():
            return
        self._lbl_svc_status.setText(f"⏳ {action_label} en cours…")
        for b in (
            self._btn_svc_install, self._btn_svc_start, self._btn_svc_stop,
            self._btn_svc_reconf, self._btn_svc_uninstall, self._btn_svc_refresh,
            self._btn_save,
        ):
            b.setEnabled(False)

        self._svc_thread = QThread(self)
        self._svc_worker = _ServiceActionWorker(fn, *args, **kwargs)
        self._svc_worker.moveToThread(self._svc_thread)
        self._svc_thread.started.connect(self._svc_worker.run)
        self._svc_worker.finished.connect(self._on_service_action_done)
        self._svc_worker.finished.connect(self._svc_thread.quit)
        self._svc_thread.start()

    def _on_service_action_done(self, ok: bool, msg: str) -> None:
        self._btn_save.setEnabled(True)
        if self._svc_worker is not None:
            self._svc_worker.deleteLater()
            self._svc_worker = None
        if self._svc_thread is not None:
            self._svc_thread.wait(2000)
            self._svc_thread.deleteLater()
            self._svc_thread = None
        self._refresh_service_status()
        if ok:
            styled_info(self, "Service PostgreSQL", msg)
        elif "pg_service_admin.cmd" in msg:
            if styled_question(
                self,
                "Service PostgreSQL — Exécution manuelle requise",
                msg + "\n\nVoulez-vous ouvrir le dossier contenant ce script maintenant ?",
            ):
                try:
                    import os
                    os.startfile(str(pg_svc.STABLE_PGINSTALL.parent))  # type: ignore[attr-defined]
                except Exception:
                    pass
        else:
            styled_warning(self, "Service PostgreSQL", msg)

    def _persist_network_fields(self) -> tuple[bool, int]:
        """Sauvegarde les réglages réseau / port avant installation ou reconfiguration du service."""
        _, db_m = self.selected_mode()
        listen_all = (db_m == "serveur")
        port = self._spin_srv_port.value() if listen_all else 5432
        updates: dict[str, Any] = {
            "db_type": "postgres",
            "db_mode": db_m,
            "db_server_port": port,
        }
        if listen_all:
            role = (self._txt_net_user.text() or "").strip() or "gd_client"
            cidrs = [c.strip() for c in (self._txt_cidrs.text() or "").split(",") if c.strip()]
            updates["db_network_user"] = role
            if cidrs:
                updates["pg_allowed_cidrs"] = cidrs
        _save_db_settings(updates)
        return listen_all, port

    def _on_install_service(self) -> None:
        if not self._is_embedded_postgres():
            return
        _, db_m = self.selected_mode()
        port = self._spin_srv_port.value() if db_m == "serveur" else 5432
        mode_lbl = "Serveur réseau" if db_m == "serveur" else "Solo local"
        if not styled_question(
            self,
            "Installer le service PostgreSQL",
            f"Installer le service Windows « {pg_svc.SERVICE_NAME} » en mode {mode_lbl} (port {port}) ?\n\n"
            "• Si une instance embarquée tourne actuellement, elle sera arrêtée puis basculée sur le service.\n"
            "• Windows affichera une demande d'élévation administrateur (UAC).",
        ):
            return
        listen_all, port = self._persist_network_fields()
        self._run_service_action(
            "Installation du service PostgreSQL",
            pg_svc.install_service,
            listen_all=listen_all,
            port=port,
        )

    def _on_uninstall_service(self) -> None:
        if not styled_question(
            self,
            "Désinstaller le service PostgreSQL",
            f"Arrêter et supprimer le service Windows « {pg_svc.SERVICE_NAME} » ?\n\n"
            "Vos données dans pgdata/ seront conservées ; au prochain lancement, "
            "l'application redémarrera le moteur PostgreSQL de façon autonome.",
        ):
            return
        self._run_service_action("Désinstallation du service", pg_svc.uninstall_service)

    def _on_start_service(self) -> None:
        self._run_service_action("Démarrage du service", pg_svc.start_service)

    def _on_stop_service(self) -> None:
        self._run_service_action("Arrêt du service", pg_svc.stop_service)

    def _on_reconfigure_service(self) -> None:
        listen_all, port = self._persist_network_fields()
        self._run_service_action(
            "Reconfiguration du service PostgreSQL",
            pg_svc.reconfigure_service,
            listen_all=listen_all,
            port=port,
        )

    # ─────────────────────────────────────────────────────────────────────────
    # Test client, copie infos & sauvegarde
    # ─────────────────────────────────────────────────────────────────────────

    def _copy_server_client_info(self) -> None:
        ip = _local_ipv4()
        port = self._spin_srv_port.value()
        role = (self._txt_net_user.text() or "").strip() or "gd_client"
        pw = config_manager.get_or_create_pg_network_password()
        summary = f"Hôte : {ip}\nPort : {port}\nUtilisateur : {role}\nMot de passe : {pw}"
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(summary)
        styled_info(
            self,
            "Paramètres pour postes clients",
            f"Ces informations ont été copiées dans le presse-papiers :\n\n{summary}",
        )

    def _test_client_connection(self) -> None:
        host = (self._txt_cli_host.text() or "").strip()
        port = self._spin_cli_port.value()
        user = (self._txt_cli_user.text() or "").strip() or "gd_client"
        pw = self._txt_cli_pass.text()
        if not pw and self._has_saved_client_pw:
            pw = config_manager.decrypt_secret(str(self._initial_cfg.get("db_password") or ""))
        if not host:
            styled_warning(self, "Champ requis", "Veuillez saisir l'adresse IP ou le nom d'hôte du serveur.")
            return
        try:
            import psycopg2  # type: ignore[import-untyped]
            conn = psycopg2.connect(
                host=host, port=port, dbname="declarations",
                user=user, password=pw, connect_timeout=5,
            )
            conn.close()
            self._lbl_test_cli.setText("✅ Connexion réussie à « declarations ».")
            self._lbl_test_cli.setStyleSheet("color: #047857; font-weight: 600;")
        except Exception as e:
            self._lbl_test_cli.setText(f"❌ Échec : {e}")
            self._lbl_test_cli.setStyleSheet("color: #B91C1C;")

    def _save_and_close(self) -> None:
        db_t, db_m = self.selected_mode()
        updates: dict[str, Any] = {
            "db_type": db_t,
            "db_mode": db_m,
        }

        if db_t == "postgres" and db_m == "serveur":
            port = self._spin_srv_port.value()
            role = (self._txt_net_user.text() or "").strip() or "gd_client"
            cidrs = [c.strip() for c in (self._txt_cidrs.text() or "").split(",") if c.strip()]
            updates.update({
                "db_server_port": port,
                "db_network_user": role,
            })
            if cidrs:
                updates["pg_allowed_cidrs"] = cidrs
        elif db_t == "postgres" and db_m == "client":
            host = (self._txt_cli_host.text() or "").strip()
            if not host:
                styled_warning(self, "Champ requis", "Veuillez saisir l'adresse IP / hôte du serveur PostgreSQL.")
                return
            port = self._spin_cli_port.value()
            user = (self._txt_cli_user.text() or "").strip() or "gd_client"
            updates.update({
                "db_server_host": host,
                "db_server_port": port,
                "db_user": user,
            })
            typed_pw = self._txt_cli_pass.text()
            if typed_pw:
                updates["db_password"] = config_manager.encrypt_secret(typed_pw)
        else:
            updates.setdefault("db_server_port", 5432)

        old_pair = (self._initial_cfg.get("db_type"), self._initial_cfg.get("db_mode"))
        _save_db_settings(updates)
        self.settings_changed = True

        # Si le service est déjà installé et qu'on vient de passer sur SQLite/Client, prévenir
        if not self._is_embedded_postgres() and pg_svc.is_service_installed():
            if styled_question(
                self,
                "Service PostgreSQL actif",
                f"Le service Windows « {pg_svc.SERVICE_NAME} » est toujours installé.\n"
                "Voulez-vous l'arrêter maintenant ?",
            ):
                pg_svc.stop_service()

        msg = "Paramètres de connexion enregistrés dans settings.json."
        if old_pair != (db_t, db_m) or db_m in ("serveur", "client"):
            msg += "\n\nRedémarrez l'application pour appliquer la nouvelle connexion à la base de données."
        styled_info(self, "Connexion base de données", msg)
        self.accept()
