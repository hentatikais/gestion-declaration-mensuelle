# -*- coding: utf-8 -*-
# login_users_qt.py
"""
Dialogue de connexion utilisateur pour GestionDeclarations.
Version corrigée : Correction des imports PySide6 et de la mise en page (overlap).
"""
from __future__ import annotations
from msgbox_qt import styled_critical, styled_warning, styled_info
import logging
import json
from pathlib import Path
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QMessageBox, QFrame, QComboBox
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction

logger = logging.getLogger(__name__)

try:
    from theme_qt import COLORS
except ImportError:
    COLORS = {
        'bg': '#F8F9FA',
        'surface': '#FFFFFF',
        'primary': '#1976D2',
        'primary_dark': '#0D47A1',
        'primary_light': '#42A5F5',
        'primary_50': '#E3F2FD',
        'text_primary': '#212121',
        'text_secondary': '#757575',
        'border': '#DEE2E6',
        'error': '#C62828',
        'success': '#2E7D32',
    }

try:
    from config_manager import APP_DIR
except ImportError:
    import os
    APP_DIR = Path(os.environ.get("APPDATA", Path.home())) / "GestionDeclarations"
    APP_DIR.mkdir(parents=True, exist_ok=True)

SESSION_FILE: Path = APP_DIR / "last_session.json"


class SessionManager:
    """Gestionnaire de session pour sauvegarder les derniers choix de l'utilisateur."""

    @classmethod
    def _get_file(cls):
        """Retourne SESSION_FILE du module — permet le monkeypatch dans les tests."""
        import login_users_qt as _self
        return Path(_self.SESSION_FILE)

    @classmethod
    def save(cls, societe_id=None, declaration_id=None, mois=None, annee=None):
        """Sauvegarde les données courantes."""
        data = cls.load()
        if societe_id is not None:
            data["last_societe_id"] = societe_id
        if declaration_id is not None:
            data["last_declaration_id"] = declaration_id
        if mois is not None:
            data["last_mois"] = mois
        if annee is not None:
            data["last_annee"] = annee
        try:
            sf = cls._get_file()
            sf.parent.mkdir(parents=True, exist_ok=True)
            with open(sf, "w", encoding="utf-8") as f:
                json.dump(data, f)
        except Exception as e:
            logger.error(f"Erreur sauvegarde session: {e}")

    @classmethod
    def load(cls):
        """Charge les données depuis la source."""
        try:
            sf = cls._get_file()
            if sf.exists():
                with open(sf, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception as e:
            logger.error(f"Erreur chargement session: {e}")
        return {}

    @classmethod
    def clear(cls):
        """Réinitialise les champs du formulaire."""
        try:
            sf = cls._get_file()
            if sf.exists():
                sf.unlink()
        except Exception as e:
            logger.error(f"Erreur suppression session: {e}")


class LoginDialog(QDialog):
    """Dialogue de connexion avec style Material Design."""

    def __init__(self, parent=None, db_manager=None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.logged_user = None
        self.selected_module_id: str = "complet"
        from constants import APP_NAME, APP_VERSION
        self.setWindowTitle(f"Connexion — {APP_NAME} v{APP_VERSION}")
        self.setModal(True)
        self.setFixedSize(680, 490)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)
        self.setup_ui()
        self.apply_styles()
        if self.db_manager is not None and getattr(self.db_manager, "last_generated_admin_password", None):
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, self._show_first_admin_password_dialog)

    def _show_first_admin_password_dialog(self):
        """Affiche une seule fois le mot de passe temporaire du compte admin nouvellement créé."""
        db = self.db_manager
        if db is None:
            return
        pwd = getattr(db, "last_generated_admin_password", None)
        if not pwd:
            return
        notice_path = getattr(db, "last_admin_notice_path", None)
        # Effacer immédiatement de la mémoire après récupération
        db.last_generated_admin_password = None
        extra = (
            f"\n\nCopie également enregistrée dans :\n{notice_path}"
            if notice_path else ""
        )
        msg = QMessageBox(self)
        msg.setIcon(QMessageBox.Icon.Information)
        msg.setWindowTitle("Première connexion — Compte Administrateur")
        msg.setText(
            "Le compte administrateur par défaut vient d'être créé.\n\n"
            "Identifiant : admin\n"
            f"Mot de passe temporaire : {pwd}\n\n"
            "Notez ou copiez ce mot de passe (changement obligatoire à la première connexion)."
            f"{extra}"
        )
        msg.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        msg.setStandardButtons(QMessageBox.StandardButton.Ok)
        msg.exec()

    def setup_ui(self):
        """Configure l'interface utilisateur avec un design Split-Screen moderne."""
        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # ── Panneau gauche (Branding) ──────────────────────────────────────
        left_panel = QFrame()
        left_panel.setObjectName("leftPanel")
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(30, 40, 30, 40)
        left_layout.setSpacing(10)

        logo_label = QLabel("🚀")
        logo_label.setObjectName("logoIcon")
        logo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        from constants import APP_NAME, APP_VERSION
        brand_title = QLabel(APP_NAME.replace(" ", "\n", 1))
        brand_title.setObjectName("brandTitle")
        brand_title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        brand_subtitle = QLabel(
            f"Suite ERP Tunisie v{APP_VERSION}\n"
            "Fiscalité DGI · Compta SCE · Commercial & Stock · POS · Paie & Recouvrement"
        )
        brand_subtitle.setObjectName("brandSubtitle")
        brand_subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_subtitle.setWordWrap(True)

        left_layout.addStretch()
        left_layout.addWidget(logo_label)
        left_layout.addSpacing(5)
        left_layout.addWidget(brand_title)
        left_layout.addWidget(brand_subtitle)
        left_layout.addStretch()

        # ── Panneau droit (Formulaire) ─────────────────────────────────────
        right_panel = QFrame()
        right_panel.setObjectName("rightPanel")
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(40, 30, 40, 30)
        right_layout.setSpacing(10)

        login_title = QLabel("Bienvenue 👋")
        login_title.setObjectName("loginTitle")
        login_title.setAlignment(Qt.AlignmentFlag.AlignLeft)

        login_subtitle = QLabel("Veuillez vous identifier pour continuer.")
        login_subtitle.setObjectName("loginSubtitle")
        login_subtitle.setAlignment(Qt.AlignmentFlag.AlignLeft)

        user_label = QLabel("Identifiant utilisateur")
        user_label.setObjectName("fieldLabel")
        self.user_edit = QLineEdit()
        self.user_edit.setPlaceholderText("Ex: admin")
        self.user_edit.setMinimumHeight(38)
        self.user_edit.textChanged.connect(self._sync_default_module_for_username)

        pwd_label = QLabel("Mot de passe")
        pwd_label.setObjectName("fieldLabel")
        self.pwd_edit = QLineEdit()
        self.pwd_edit.setPlaceholderText("Votre mot de passe")
        self.pwd_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.pwd_edit.setMinimumHeight(38)

        self.toggle_pwd_action = QAction("👁", self)
        self.toggle_pwd_action.setCheckable(True)
        self.toggle_pwd_action.toggled.connect(self.on_toggle_password)
        self.pwd_edit.addAction(
            self.toggle_pwd_action, QLineEdit.ActionPosition.TrailingPosition)

        # Lien "Mot de passe oublié ?"
        self.forgot_btn = QPushButton("Mot de passe oublié ?")
        self.forgot_btn.setFlat(True)
        self.forgot_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.forgot_btn.setObjectName("forgotButton")
        self.forgot_btn.clicked.connect(self.forgot_password)
        self.forgot_btn.setStyleSheet(
            f"color:{COLORS['primary']}; font-size:8pt; text-align:right;"
            "border:none; background:transparent; padding:0;"
        )

        mod_label = QLabel("Module à ouvrir après connexion")
        mod_label.setObjectName("fieldLabel")
        self.module_combo = QComboBox()
        self.module_combo.setMinimumHeight(36)
        self._populate_module_combo()

        self.login_btn = QPushButton("SE CONNECTER")
        self.login_btn.setMinimumHeight(40)
        self.login_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.login_btn.setObjectName("loginButton")
        self.login_btn.clicked.connect(self.handle_login)

        self.skip_btn = QPushButton("Continuer sans compte")
        self.skip_btn.setFlat(True)
        self.skip_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.skip_btn.setObjectName("skipButton")
        self.skip_btn.clicked.connect(self.skip_auth)

        right_layout.addStretch()
        right_layout.addWidget(login_title)
        right_layout.addWidget(login_subtitle)
        right_layout.addSpacing(15)
        right_layout.addWidget(user_label)
        right_layout.addWidget(self.user_edit)
        right_layout.addSpacing(6)
        right_layout.addWidget(pwd_label)
        right_layout.addWidget(self.pwd_edit)
        right_layout.addWidget(
            self.forgot_btn, alignment=Qt.AlignmentFlag.AlignRight)
        right_layout.addSpacing(6)
        right_layout.addWidget(mod_label)
        right_layout.addWidget(self.module_combo)
        right_layout.addSpacing(10)
        right_layout.addWidget(self.login_btn)
        right_layout.addWidget(self.skip_btn)
        right_layout.addStretch()

        main_layout.addWidget(left_panel, stretch=4)
        main_layout.addWidget(right_panel, stretch=6)
        self.user_edit.setFocus()

    def apply_styles(self):
        """Applique les styles CSS modernes split-screen adaptés au thème Premium."""
        self.setStyleSheet(f"""
            QDialog {{
                background-color: {COLORS['surface']};
            }}
            #leftPanel {{
                background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 {COLORS['primary_dark']}, stop:1 {COLORS['primary']});
                border-top-left-radius: 4px;
                border-bottom-left-radius: 4px;
            }}
            #leftPanel QLabel {{
                background: transparent;
                border: none;
            }}
            #logoIcon {{
                font-size: 55pt;
                color: white;
            }}
            #brandTitle {{
                font-size: 20pt;
                font-weight: 900;
                color: white;
            }}
            #brandSubtitle {{
                font-size: 9pt;
                color: rgba(255, 255, 255, 0.85);
                margin-top: 10px;
            }}
            #rightPanel {{
                background-color: {COLORS['surface']};
            }}
            #loginTitle {{
                font-size: 18pt;
                font-weight: bold;
                color: {COLORS['text_primary']};
            }}
            #loginSubtitle {{
                font-size: 9pt;
                color: {COLORS['text_secondary']};
                margin-bottom: 12px;
            }}
            #fieldLabel {{
                font-size: 9pt;
                font-weight: 600;
                color: {COLORS['text_secondary']};
            }}
            QLineEdit {{
                border: 1px solid {COLORS['border']};
                border-radius: 8px;
                padding: 8px 12px;
                font-size: 10pt;
                background-color: {COLORS['bg']};
                color: {COLORS['text_primary']};
            }}
            QLineEdit:focus {{
                border: 2px solid {COLORS['primary']};
                background-color: {COLORS['bg']};
            }}
            QComboBox {{
                border: 1px solid {COLORS['border']};
                border-radius: 8px;
                padding: 6px 10px;
                font-size: 9.5pt;
                background-color: {COLORS['bg']};
                color: {COLORS['text_primary']};
            }}
            QComboBox:focus {{
                border: 2px solid {COLORS['primary']};
            }}
            #loginButton {{
                background-color: {COLORS['primary']};
                color: white;
                border: none;
                border-radius: 8px;
                font-size: 10pt;
                font-weight: bold;
                letter-spacing: 1px;
            }}
            #loginButton:hover {{
                background-color: {COLORS['primary_dark']};
            }}
            #loginButton:pressed {{
                background-color: {COLORS['primary_dark']};
                padding-top: 3px;
            }}
            #skipButton {{
                color: {COLORS['text_secondary']};
                font-size: 9pt;
                font-weight: bold;
                text-decoration: none;
                margin-top: 5px;
            }}
            #skipButton:hover {{
                color: {COLORS['primary']};
                text-decoration: underline;
            }}
            #forgotButton {{
                font-weight: 500;
            }}
        """)

    def on_toggle_password(self, visible):
        """Bascule entre l'affichage clair et masqué du mot de passe."""
        if visible:
            self.pwd_edit.setEchoMode(QLineEdit.EchoMode.Normal)
            self.toggle_pwd_action.setText("🔒")
        else:
            self.pwd_edit.setEchoMode(QLineEdit.EchoMode.Password)
            self.toggle_pwd_action.setText("👁")

    def _populate_module_combo(self):
        """Remplit le sélecteur de module cible sur l'écran de connexion."""
        self.module_combo.clear()
        try:
            from module_launchers_qt import MODULE_INTERFACES
            from packs_manager import is_pack_enabled
            for m in MODULE_INTERFACES:
                pack_ok = is_pack_enabled(str(m.get("pack_id") or "")) if m.get("pack_id") else True
                suffix = "" if pack_ok else " (Pack désactivé)"
                self.module_combo.addItem(f"{m['icone']}  {m['titre']}{suffix}", userData=m["id"])
        except Exception:
            self.module_combo.addItem("🏢  Interface Commune Complète", userData="complet")
        self.module_combo.addItem("🪟  Choisir dans le Hub après connexion…", userData="hub")
        self._sync_default_module_for_username()

    def _sync_default_module_for_username(self, _text: str = ""):
        """Pré-sélectionne la dernière interface fermée/utilisée pour l'utilisateur saisi (ou globale)."""
        try:
            from config_manager import get_last_opened_module
            uname = self.user_edit.text().strip() if hasattr(self, "user_edit") else ""
            last_mid = get_last_opened_module(uname or None)
            idx = self.module_combo.findData(last_mid)
            if idx >= 0:
                self.module_combo.setCurrentIndex(idx)
        except Exception:
            pass

    def _verify_selected_module_access(self, user) -> bool:
        """Vérifie que l'utilisateur authentifié dispose bien des droits d'accès au module sélectionné."""
        mod_id = str(self.module_combo.currentData() or "complet")
        try:
            from module_launchers_qt import can_user_access_module, get_accessible_modules_for_user
            ok, reason = can_user_access_module(user, mod_id)
            if not ok:
                allowed = get_accessible_modules_for_user(user)
                allowed_txt = "\n".join(f"• {m['icone']} {m['titre']}" for m in allowed) or "• Aucun module autorisé"
                styled_warning(
                    self,
                    "Accès refusé au module",
                    f"{reason}\n\nModules autorisés pour votre compte :\n{allowed_txt}\n\n"
                    "Veuillez sélectionner un module autorisé dans la liste.",
                )
                return False
        except Exception as e:
            logger.warning(f"_verify_selected_module_access: {e}")
        self.selected_module_id = mod_id
        try:
            from config_manager import set_last_opened_module
            set_last_opened_module(mod_id, getattr(user, "username", None))
        except Exception:
            pass
        return True

    def handle_login(self):
        """Gère la tentative de connexion réelle via la base de données."""
        username = self.user_edit.text().strip()
        password = self.pwd_edit.text()

        if not username or not password:
            styled_warning(self, "Erreur", "Veuillez remplir tous les champs.")
            return

        try:
            if self.db_manager and hasattr(self.db_manager, 'authenticate_user'):
                user = self.db_manager.authenticate_user(username, password)
                if user:
                    if not self._verify_selected_module_access(user):
                        return
                    self.logged_user = user
                    self.accept()
                    return
                # 🔒 Si le compte est verrouillé (trop d'échecs), message précis.
                lockout_msg = None
                if hasattr(self.db_manager, 'get_lockout_message'):
                    try:
                        lockout_msg = self.db_manager.get_lockout_message(username)
                    except Exception as e:
                        logger.warning(f"get_lockout_message: {e}")
                if lockout_msg:
                    styled_critical(self, "Compte verrouillé", lockout_msg)
                else:
                    styled_critical(self, "Échec de connexion",
                        "Identifiant ou mot de passe incorrect.\n"
                        "Vérifiez vos informations et réessayez.")
            else:
                styled_critical(self, "Erreur", "Gestionnaire de base de données non disponible.")
        except Exception as e:
            logger.error(f"Erreur login : {e}")
            styled_critical(self, "Erreur", f"Erreur technique : {str(e)}")

    def forgot_password(self):
        """Ouvre le dialogue de récupération de compte par email (en 2 étapes
        sécurisées : 1) demande d'un code envoyé par email, 2) saisie du code
        + choix du nouveau mot de passe). Le mot de passe n'est JAMAIS affiché
        ou généré automatiquement — seul le propriétaire de la boîte email
        peut obtenir le code nécessaire pour continuer."""
        dlg = QDialog(self)
        dlg.setWindowTitle("Récupération de compte")
        dlg.setFixedSize(420, 240)
        dlg.setWindowFlags(dlg.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(24, 24, 24, 20)
        layout.setSpacing(12)

        title = QLabel("🔑  Récupération de mot de passe")
        title.setStyleSheet(
            f"font-size:12pt;font-weight:bold;color:{COLORS['primary']};")
        layout.addWidget(title)

        info = QLabel(
            "Saisissez votre adresse email.\n"
            "Un code de vérification à 6 chiffres vous sera envoyé par email "
            "(valable 15 minutes).")
        info.setStyleSheet(f"color:{COLORS['text_secondary']};font-size:9pt;")
        info.setWordWrap(True)
        layout.addWidget(info)

        email_edit = QLineEdit()
        email_edit.setPlaceholderText("votre@email.com")
        email_edit.setMinimumHeight(36)
        layout.addWidget(email_edit)

        btn_bar = QHBoxLayout()
        btn_cancel = QPushButton("Annuler")
        btn_cancel.setStyleSheet(
            f"background:{COLORS.get('error','#C62828')};color:white;"
            "border-radius:6px;padding:7px 16px;")
        btn_cancel.clicked.connect(dlg.reject)

        btn_send = QPushButton("📧  Envoyer le code")
        btn_send.setStyleSheet(
            f"background:{COLORS['primary']};color:white;"
            "border-radius:6px;padding:7px 20px;font-weight:bold;")
        btn_send.clicked.connect(dlg.accept)

        btn_bar.addStretch()
        btn_bar.addWidget(btn_cancel)
        btn_bar.addWidget(btn_send)
        layout.addLayout(btn_bar)

        email_edit.setFocus()
        email_edit.returnPressed.connect(dlg.accept)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        email = email_edit.text().strip()
        if not email:
            styled_warning(self, "Champ requis", "Veuillez saisir votre adresse email.")
            return

        if not (self.db_manager and hasattr(self.db_manager, 'request_password_reset_code')):
            styled_critical(self, "Erreur", "Fonctionnalité non disponible (base de données non connectée).")
            return

        ok, msg = self.db_manager.request_password_reset_code(email)
        if not ok:
            # Message explicite uniquement pour les erreurs système (ex: SMTP
            # non configuré) — jamais de confirmation/infirmation sur
            # l'existence du compte (anti-énumération).
            styled_warning(self, "Action impossible", msg)
            return

        styled_info(self, "✅ Code envoyé", msg)
        self._open_confirm_reset_dialog(email)

    def _open_confirm_reset_dialog(self, email: str):
        """Étape 2 : saisie du code reçu par email + nouveau mot de passe."""
        dlg = QDialog(self)
        dlg.setWindowTitle("Vérification du code")
        dlg.setFixedSize(420, 320)
        dlg.setWindowFlags(dlg.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(24, 24, 24, 20)
        layout.setSpacing(10)

        title = QLabel("🔢  Code de vérification")
        title.setStyleSheet(
            f"font-size:12pt;font-weight:bold;color:{COLORS['primary']};")
        layout.addWidget(title)

        info = QLabel(f"Un code à 6 chiffres a été envoyé à :\n{email}")
        info.setStyleSheet(f"color:{COLORS['text_secondary']};font-size:9pt;")
        info.setWordWrap(True)
        layout.addWidget(info)

        code_edit = QLineEdit()
        code_edit.setPlaceholderText("Code à 6 chiffres")
        code_edit.setMaxLength(6)
        code_edit.setMinimumHeight(36)
        layout.addWidget(code_edit)

        pwd1 = QLineEdit()
        pwd1.setPlaceholderText("Nouveau mot de passe (8 caractères min.)")
        pwd1.setEchoMode(QLineEdit.EchoMode.Password)
        pwd1.setMinimumHeight(36)
        layout.addWidget(pwd1)

        pwd2 = QLineEdit()
        pwd2.setPlaceholderText("Confirmer le nouveau mot de passe")
        pwd2.setEchoMode(QLineEdit.EchoMode.Password)
        pwd2.setMinimumHeight(36)
        layout.addWidget(pwd2)

        btn_bar = QHBoxLayout()
        btn_cancel = QPushButton("Annuler")
        btn_cancel.setStyleSheet(
            f"background:{COLORS.get('error','#C62828')};color:white;"
            "border-radius:6px;padding:7px 16px;")
        btn_cancel.clicked.connect(dlg.reject)

        btn_ok = QPushButton("✅  Valider")
        btn_ok.setStyleSheet(
            f"background:{COLORS['primary']};color:white;"
            "border-radius:6px;padding:7px 20px;font-weight:bold;")
        btn_ok.clicked.connect(dlg.accept)

        btn_bar.addStretch()
        btn_bar.addWidget(btn_cancel)
        btn_bar.addWidget(btn_ok)
        layout.addLayout(btn_bar)

        code_edit.setFocus()

        while True:
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            code = code_edit.text().strip()
            p1, p2 = pwd1.text(), pwd2.text()
            if not code:
                styled_warning(self, "Champ requis", "Veuillez saisir le code reçu par email.")
                continue
            if p1 != p2:
                styled_warning(self, "Erreur", "Les deux mots de passe ne correspondent pas.")
                continue
            confirm_fn = getattr(self.db_manager, 'confirm_password_reset', None)
            if not callable(confirm_fn):
                styled_warning(self, "Erreur", "Gestionnaire de base de données non disponible.")
                return
            ok, msg = confirm_fn(email, code, p1)
            if ok:
                styled_info(self, "✅ Mot de passe réinitialisé",
                    "Votre nouveau mot de passe est actif.\nVous pouvez maintenant vous connecter.")
                self.pwd_edit.clear()
                self.pwd_edit.setFocus()
                return
            else:
                styled_warning(self, "Erreur", msg)
                continue

    def skip_auth(self):
        """Passe l'authentification avec confirmation."""
        ans = QMessageBox.question(self, "Confirmation", "Continuer en mode invité ?",
                                   QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if ans == QMessageBox.StandardButton.Yes:
            class GuestUser:
                def __init__(self):
                    self.username = "invité"
                    self.role = "guest"
            guest = GuestUser()
            if not self._verify_selected_module_access(guest):
                return
            self.logged_user = guest
            self.accept()

    def keyPressEvent(self, event):
        """Gestionnaire d'événement clavier Qt."""
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.handle_login()
        else:
            super().keyPressEvent(event)