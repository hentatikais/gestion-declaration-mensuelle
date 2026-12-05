# -*- coding: utf-8 -*-
from __future__ import annotations

import json
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
)
from PySide6.QtCore import Qt
from theme_qt import COLORS
import pg_service_manager as pg_svc


class DatabaseSetupDialog(QDialog):
    """
    Assistant de configuration initiale de la base de données.
    Permet de choisir entre SQLite, Postgres Solo, Postgres Serveur (avec
    installation optionnelle du service Windows PostgreSQL) ou Client distant.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("🛠️ Assistant d'installation - GestionDeclarations")
        self.setMinimumSize(620, 540)
        self.resize(650, 600)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        self.choice = "postgres"
        self.mode = "autonome"

        self._build_ui()
        self._on_mode_changed()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(26, 24, 26, 22)

        # Header
        title = QLabel("Bienvenue dans GestionDeclarations")
        title.setStyleSheet(f"font-size: 16pt; font-weight: bold; color: {COLORS['primary_dark']};")
        layout.addWidget(title)

        subtitle = QLabel("Veuillez choisir le mode de stockage pour vos données :")
        subtitle.setStyleSheet("font-size: 11pt; color: #666;")
        layout.addWidget(subtitle)

        # Content
        self.group = QButtonGroup(self)

        # Option 1: SQLite
        self.opt_sqlite = self._create_option_card(
            "💾 Mode Local (SQLite)",
            "Idéal pour un usage simple sur un seul PC.\nTout est stocké dans un seul fichier facile à copier.",
            "sqlite", "autonome", layout,
        )

        # Option 2: Postgres Standalone
        self.opt_pg_solo = self._create_option_card(
            "🚀 Mode Performance (PostgreSQL embarqué Solo)",
            "Utilise le serveur PostgreSQL embarqué en local.\nRecommandé pour les gros volumes de données.",
            "postgres", "autonome", layout,
        )

        # Option 3: Postgres Server
        self.opt_pg_server = self._create_option_card(
            "🌐 Mode Réseau (PostgreSQL embarqué Serveur)",
            "Permet à d'autres postes de se connecter à vos données.\nL'ordinateur actuel servira de serveur central.",
            "postgres", "serveur", layout,
        )

        # Option 4: Postgres Client
        self.opt_pg_client = self._create_option_card(
            "🔗 Poste Client (Connexion à un serveur PostgreSQL)",
            "Se connecte à une base GestionDeclarations déjà hébergée sur un serveur réseau.",
            "postgres", "client", layout,
        )

        # Options client distant (affichées uniquement en mode client)
        self._grp_client = QGroupBox("Paramètres de connexion au serveur")
        cf = QFormLayout(self._grp_client)
        cf.setSpacing(6)
        self._txt_host = QLineEdit()
        self._txt_host.setPlaceholderText("Ex: 192.168.1.50 ou NOM-PC-SERVEUR")
        cf.addRow("IP / Hôte serveur :", self._txt_host)
        self._spin_port = QSpinBox()
        self._spin_port.setRange(1024, 65535)
        self._spin_port.setValue(5432)
        cf.addRow("Port :", self._spin_port)
        self._txt_user = QLineEdit("gd_client")
        cf.addRow("Utilisateur :", self._txt_user)
        self._txt_pass = QLineEdit()
        self._txt_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self._txt_pass.setPlaceholderText("Mot de passe du rôle réseau")
        cf.addRow("Mot de passe :", self._txt_pass)
        layout.addWidget(self._grp_client)

        # Option service Windows PostgreSQL (uniquement en mode PostgreSQL embarqué)
        self._chk_install_service = QCheckBox(
            "🛠️ Installer le service Windows PostgreSQL (démarrage automatique avec Windows)"
        )
        self._chk_install_service.setStyleSheet("font-weight: 600; padding-top: 4px;")
        self._chk_install_service.setVisible(pg_svc.is_supported())
        layout.addWidget(self._chk_install_service)

        layout.addStretch()

        # Footer
        btn_layout = QHBoxLayout()
        self.btn_confirm = QPushButton("Confirmer et Continuer")
        self.btn_confirm.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_confirm.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLORS['primary']};
                color: white;
                border-radius: 8px;
                padding: 10px 30px;
                font-weight: bold;
                font-size: 11pt;
            }}
            QPushButton:hover {{ background-color: {COLORS['primary_dark']}; }}
        """)
        self.btn_confirm.clicked.connect(self._on_confirm)

        btn_layout.addStretch()
        btn_layout.addWidget(self.btn_confirm)
        layout.addLayout(btn_layout)

        # Select PostgreSQL solo or SQLite cleanly (keep SQLite default for zero-config compatibility)
        self.opt_sqlite.setChecked(True)

    def _create_option_card(self, title, description, db_type, db_mode, parent_layout):
        radio = QRadioButton(title)
        radio.setProperty("db_type", db_type)
        radio.setProperty("db_mode", db_mode)
        radio.setStyleSheet(f"""
            QRadioButton {{
                font-weight: bold;
                font-size: 10.5pt;
                padding: 9px;
                border: 1px solid #ddd;
                border-radius: 8px;
                background-color: #f9f9f9;
            }}
            QRadioButton:checked {{
                border: 2px solid {COLORS['primary']};
                background-color: #f0f7ff;
            }}
        """)
        radio.toggled.connect(self._on_mode_changed)
        self.group.addButton(radio)
        parent_layout.addWidget(radio)

        desc_label = QLabel(description)
        desc_label.setStyleSheet("color: #666; margin-left: 28px; margin-top: -8px; font-size: 9pt;")
        desc_label.setWordWrap(True)
        parent_layout.addWidget(desc_label)

        return radio

    def _on_mode_changed(self):
        db_type, db_mode = self.get_result()
        is_client = (db_type == "postgres" and db_mode == "client")
        is_embedded_pg = (db_type == "postgres" and db_mode in ("autonome", "serveur"))
        self._grp_client.setVisible(is_client)
        self._chk_install_service.setVisible(is_embedded_pg and pg_svc.is_supported())

    def _on_confirm(self):
        db_type, db_mode = self.get_result()
        if db_type == "postgres" and db_mode == "client" and not self._txt_host.text().strip():
            from msgbox_qt import styled_warning
            styled_warning(self, "Champ requis", "Veuillez saisir l'adresse IP ou le nom d'hôte du serveur.")
            return
        self.accept()

    def get_result(self):
        """Retourne le résultat de la configuration sélectionnée."""
        btn = self.group.checkedButton()
        if btn:
            return btn.property("db_type"), btn.property("db_mode")
        return "postgres", "autonome"

    def save_settings(self):
        """Sauvegarde les paramètres de connexion dans settings.json (et installe le service si demandé)."""
        db_type, db_mode = self.get_result()
        from config_manager import encrypt_secret
        from database_pg import APP_DIR
        import shutil
        import logging
        _log = logging.getLogger(__name__)
        settings_path = APP_DIR / "settings.json"

        # ── Si pgdata corrompu (PG_VERSION absent) → le supprimer pour repartir propre
        pgdata = APP_DIR / "pgdata"
        if db_type == "postgres" and db_mode != "client" and pgdata.exists() and not (pgdata / "PG_VERSION").exists():
            _log.warning(f"pgdata corrompu détecté ({pgdata}) → suppression avant réinit")
            try:
                shutil.rmtree(pgdata, ignore_errors=True)
                _log.info("pgdata corrompu supprimé")
            except OSError as e:
                _log.error(f"Impossible de supprimer pgdata : {e}")

        config = {}
        if settings_path.exists():
            try:
                config = json.loads(settings_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                pass

        updates: dict = {
            "db_type": db_type,
            "db_mode": db_mode,
            "db_server_port": self._spin_port.value() if db_mode == "client" else 5432,
        }
        if db_type == "postgres" and db_mode == "client":
            updates["db_server_host"] = self._txt_host.text().strip()
            updates["db_user"] = self._txt_user.text().strip() or "gd_client"
            pw = self._txt_pass.text()
            if pw:
                updates["db_password"] = encrypt_secret(pw)
        config.update(updates)

        APP_DIR.mkdir(parents=True, exist_ok=True)
        settings_path.write_text(json.dumps(config, indent=4), encoding="utf-8")
        _log.info(f"Wizard: settings sauvegardés → db_type={db_type} db_mode={db_mode}")

        if (
            db_type == "postgres"
            and db_mode in ("autonome", "serveur")
            and self._chk_install_service.isChecked()
            and pg_svc.is_supported()
        ):
            ok_svc, msg_svc = pg_svc.install_service(listen_all=(db_mode == "serveur"), port=5432)
            if not ok_svc:
                _log.warning(f"Wizard: service PostgreSQL non installé ({msg_svc})")
                from msgbox_qt import styled_warning
                styled_warning(
                    self,
                    "Service PostgreSQL non installé",
                    f"{msg_svc}\n\nL'application poursuivra en mode PostgreSQL embarqué classique.",
                )
