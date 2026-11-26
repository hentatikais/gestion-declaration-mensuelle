# -*- coding: utf-8 -*-
from __future__ import annotations

import json
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, 
    QPushButton, QRadioButton,
    QButtonGroup
)
from PySide6.QtCore import Qt
from theme_qt import COLORS

class DatabaseSetupDialog(QDialog):
    """
    Assistant de configuration initiale de la base de données.
    Permet de choisir entre SQLite, Postgres Standalone ou Postgres Serveur.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("🛠️ Assistant d'installation - GestionDeclarations")
        self.setFixedSize(600, 450)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)
        
        self.choice = "postgres"
        self.mode = "autonome"
        
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(20)
        layout.setContentsMargins(30, 30, 30, 30)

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
            "sqlite", "autonome"
        )
        layout.addWidget(self.opt_sqlite)

        # Option 2: Postgres Standalone
        self.opt_pg_solo = self._create_option_card(
            "🚀 Mode Performance (PostgreSQL Solo)",
            "Utilise un moteur puissant pour de meilleures performances.\nRecommandé pour les gros volumes de données.",
            "postgres", "autonome"
        )
        layout.addWidget(self.opt_pg_solo)

        # Option 3: Postgres Server
        self.opt_pg_server = self._create_option_card(
            "🌐 Mode Réseau (PostgreSQL Serveur)",
            "Permet à d'autres postes de se connecter à vos données.\nL'ordinateur actuel servira de serveur central.",
            "postgres", "serveur"
        )
        layout.addWidget(self.opt_pg_server)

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
        self.btn_confirm.clicked.connect(self.accept)
        
        btn_layout.addStretch()
        btn_layout.addWidget(self.btn_confirm)
        layout.addLayout(btn_layout)

        # Select first option by default
        self.opt_sqlite.setChecked(True)

    def _create_option_card(self, title, description, db_type, db_mode):
        radio = QRadioButton(title)
        radio.setProperty("db_type", db_type)
        radio.setProperty("db_mode", db_mode)
        radio.setStyleSheet(f"""
            QRadioButton {{
                font-weight: bold;
                font-size: 11pt;
                padding: 10px;
                border: 1px solid #ddd;
                border-radius: 8px;
                background-color: #f9f9f9;
            }}
            QRadioButton:checked {{
                border: 2px solid {COLORS['primary']};
                background-color: #f0f7ff;
            }}
        """)
        
        desc_label = QLabel(description)
        desc_label.setStyleSheet("color: #777; margin-left: 35px; margin-top: -5px; margin-bottom: 5px;")
        desc_label.setWordWrap(True)
        
        # Container to make it look like a card
        # Using radio button directly for simplicity in selection
        self.group.addButton(radio)
        
        return radio

    def get_result(self):
        """Retourne le résultat de la configuration sélectionnée."""
        btn = self.group.checkedButton()
        if btn:
            return btn.property("db_type"), btn.property("db_mode")
        return "postgres", "autonome"

    def save_settings(self):
        """Sauvegarde les paramètres de connexion dans settings.json."""
        db_type, db_mode = self.get_result()
        from database_pg import APP_DIR
        import shutil
        import logging
        _log = logging.getLogger(__name__)
        settings_path = APP_DIR / "settings.json"

        # ── Si pgdata corrompu (PG_VERSION absent) → le supprimer pour repartir propre
        pgdata = APP_DIR / "pgdata"
        if pgdata.exists() and not (pgdata / "PG_VERSION").exists():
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
            except (json.JSONDecodeError, OSError): pass

        config.update({
            "db_type": db_type,
            "db_mode": db_mode,
            "db_server_port": 5432
        })

        APP_DIR.mkdir(parents=True, exist_ok=True)
        settings_path.write_text(json.dumps(config, indent=4), encoding="utf-8")
        _log.info(f"Wizard: settings sauvegardés → db_type={db_type} db_mode={db_mode}")
