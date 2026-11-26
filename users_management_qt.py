# -*- coding: utf-8 -*-
# users_management_qt.py
"""
Interface de gestion des utilisateurs — PySide6
Accessible uniquement aux administrateurs.
"""
from __future__ import annotations
from msgbox_qt import styled_critical, styled_warning, styled_info
from contextlib import contextmanager
import logging
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLabel, QLineEdit, QPushButton, QTableWidget, QTableWidgetItem,
    QHeaderView, QAbstractItemView, QCheckBox,
    QFrame
)
from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QColor

from theme_qt import COLORS

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Dialogue création / édition d'un utilisateur
# ─────────────────────────────────────────────────────────────────────────────
class UserFormDialog(QDialog):
    """Formulaire pour créer ou modifier un utilisateur."""

    def __init__(self, parent, db_manager, user=None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.user = user          # None = création, objet = modification
        self.setWindowTitle("Nouvel utilisateur" if not user else "Modifier l'utilisateur")
        self.setFixedSize(480, 400)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)
        self._build()
        if user:
            self._populate(user)

    @contextmanager
    def _db_session(self):
        """Context manager DB : commit auto, rollback si exception."""
        session = self.db_manager.get_session()
        if session is None:
            raise RuntimeError("Impossible d'obtenir une session DB")
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


    def _build(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        layout.setContentsMargins(24, 24, 24, 20)

        # Header
        title = QLabel("👤  " + ("Nouvel utilisateur" if not self.user else "Modifier l'utilisateur"))
        title.setStyleSheet(f"font-size:13pt;font-weight:bold;color:{COLORS['primary_dark']};")
        layout.addWidget(title)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{COLORS['border']};")
        layout.addWidget(sep)

        # Formulaire
        form = QFormLayout(); form.setSpacing(10)

        self._username = QLineEdit()
        self._username.setPlaceholderText("Identifiant unique (sans espaces)")
        if self.user:
            self._username.setText(self.user.username)
            self._username.setReadOnly(True)
            self._username.setStyleSheet("background:#f5f5f5;color:#888;")
        form.addRow("Identifiant * :", self._username)

        self._prenom = QLineEdit()
        self._prenom.setPlaceholderText("Prénom")
        form.addRow("Prénom :", self._prenom)

        self._nom = QLineEdit()
        self._nom.setPlaceholderText("Nom de famille")
        form.addRow("Nom :", self._nom)

        self._email = QLineEdit()
        self._email.setPlaceholderText("email@example.com")
        form.addRow("Email :", self._email)

        self._pwd = QLineEdit()
        self._pwd.setEchoMode(QLineEdit.EchoMode.Password)
        self._pwd.setPlaceholderText("Laisser vide pour ne pas changer" if self.user else "Mot de passe *")
        form.addRow("Mot de passe :", self._pwd)

        self._is_admin = QCheckBox("Administrateur (accès complet)")
        self._is_admin.setStyleSheet(f"color:{COLORS['text_primary']};")
        form.addRow("Rôle :", self._is_admin)

        layout.addLayout(form)
        layout.addStretch()

        # Boutons
        btn_bar = QHBoxLayout()
        btn_cancel = QPushButton("Annuler")
        btn_cancel.setStyleSheet(
            f"background:{COLORS['error']};color:white;border-radius:6px;padding:7px 20px;")
        btn_cancel.clicked.connect(self.reject)

        self.btn_save = QPushButton("💾  Enregistrer")
        self.btn_save.setStyleSheet(
            f"background:{COLORS['success']};color:white;border-radius:6px;"
            "padding:7px 24px;font-weight:bold;")
        self.btn_save.clicked.connect(self._save)

        btn_bar.addStretch()
        btn_bar.addWidget(btn_cancel)
        btn_bar.addWidget(self.btn_save)
        layout.addLayout(btn_bar)

    def _populate(self, user):
        self._prenom.setText(user.prenom or "")
        self._nom.setText(user.nom or "")
        self._email.setText(user.email or "")
        self._is_admin.setChecked(bool(user.is_admin))

    @Slot()
    def _save(self):
        username = self._username.text().strip()
        prenom   = self._prenom.text().strip()
        nom      = self._nom.text().strip()
        email    = self._email.text().strip()
        password = self._pwd.text()
        is_admin = self._is_admin.isChecked()

        if not self.user:
            # Création
            if not username:
                styled_warning(self, "Champ requis", "L'identifiant est obligatoire.")
                return
            if not password:
                styled_warning(self, "Champ requis", "Le mot de passe est obligatoire.")
                return
            ok, result = self.db_manager.create_user(
                username=username, password=password, email=email,
                nom=nom, prenom=prenom, is_admin=is_admin
            )
            if ok:
                styled_info(self, "✅ Succès", f"Utilisateur '{username}' créé avec succès.")
                self.accept()
            else:
                styled_critical(self, "Erreur", result)
        else:
            # Modification
            ok, msg = self.db_manager.update_user(
                user_id=self.user.id,
                nom=nom, prenom=prenom, email=email, is_admin=is_admin,
                new_password=password if password else None
            )
            if ok:
                styled_info(self, "✅ Succès", "Informations mises à jour.")
                self.accept()
            else:
                styled_critical(self, "Erreur", msg)


# ─────────────────────────────────────────────────────────────────────────────
# Dialogue principal : liste des utilisateurs
# ─────────────────────────────────────────────────────────────────────────────
class UsersManagementDialog(QDialog):
    """Interface complète de gestion des utilisateurs (admin seulement)."""

    COLS = ["ID", "Identifiant", "Prénom Nom", "Email", "Admin", "Actif", "Dernière connexion"]

    def __init__(self, parent, db_manager, current_user=None):
        super().__init__(parent)
        self.db_manager   = db_manager
        self.current_user = current_user
        self.setWindowTitle("👥  Gestion des utilisateurs")
        self.setMinimumSize(820, 520)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)
        self._build()
        self._load()

    @contextmanager
    def _db_session(self):
        """Context manager DB : commit auto, rollback si exception."""
        session = self.db_manager.get_session()
        if session is None:
            raise RuntimeError("Impossible d'obtenir une session DB")
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


    def _build(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 20, 20, 16)

        # Header
        hdr = QHBoxLayout()
        title = QLabel("👥  Gestion des utilisateurs")
        title.setStyleSheet(
            f"font-size:14pt;font-weight:bold;color:{COLORS['primary_dark']};")
        sub = QLabel("Créez, modifiez ou désactivez les comptes utilisateurs.")
        sub.setStyleSheet(f"color:{COLORS['text_secondary']};font-size:9pt;")
        hdr_left = QVBoxLayout()
        hdr_left.addWidget(title)
        hdr_left.addWidget(sub)
        hdr.addLayout(hdr_left)
        hdr.addStretch()

        btn_add = QPushButton("➕  Nouvel utilisateur")
        btn_add.setStyleSheet(
            f"background:{COLORS['success']};color:white;border-radius:6px;"
            "padding:8px 18px;font-weight:bold;")
        btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add.clicked.connect(self._add_user)
        hdr.addWidget(btn_add)
        layout.addLayout(hdr)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{COLORS['border']};")
        layout.addWidget(sep)

        # Table
        self._table = QTableWidget(0, len(self.COLS))
        self._table.setHorizontalHeaderLabels(self.COLS)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self._table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        self._table.setColumnWidth(0, 40)
        self._table.setColumnWidth(4, 60)
        self._table.setColumnWidth(5, 60)
        self._table.setStyleSheet(f"""
            QTableWidget {{
                border: 1px solid {COLORS['border']};
                border-radius: 6px;
                gridline-color: {COLORS['divider']};
                font-size: 10pt;
            }}
            QHeaderView::section {{
                background: {COLORS['primary_50']};
                color: {COLORS['primary_dark']};
                font-weight: 600;
                padding: 6px;
                border: none;
                border-bottom: 2px solid {COLORS['primary']};
            }}
            QTableWidget::item:selected {{
                background: {COLORS['primary_50']};
                color: {COLORS['primary_dark']};
            }}
        """)
        layout.addWidget(self._table)

        # Barre d'action
        action_bar = QHBoxLayout()
        self.btn_edit = QPushButton("✏️  Modifier")
        self.btn_edit.setStyleSheet(
            f"background:{COLORS['primary']};color:white;border-radius:6px;padding:7px 18px;")
        self.btn_edit.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_edit.clicked.connect(self._edit_selected)

        self.btn_toggle = QPushButton("🔁  Activer / Désactiver")
        self.btn_toggle.setStyleSheet(
            f"background:{COLORS['warning']};color:white;border-radius:6px;padding:7px 18px;")
        self.btn_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle.clicked.connect(self._toggle_selected)

        btn_refresh = QPushButton("🔄  Rafraîchir")
        btn_refresh.setStyleSheet(
            f"background:{COLORS['info']};color:white;border-radius:6px;padding:7px 18px;")
        btn_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_refresh.clicked.connect(self._load)

        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(
            f"background:{COLORS['text_secondary']};color:white;border-radius:6px;padding:7px 16px;")
        btn_close.clicked.connect(self.accept)

        action_bar.addWidget(self.btn_edit)
        action_bar.addWidget(self.btn_toggle)
        action_bar.addWidget(btn_refresh)
        action_bar.addStretch()
        action_bar.addWidget(btn_close)
        layout.addLayout(action_bar)

    @Slot()
    def _load(self):
        """Charge / recharge la liste des utilisateurs."""
        users = self.db_manager.get_all_users()
        self._table.setRowCount(0)
        for u in users:
            r = self._table.rowCount()
            self._table.insertRow(r)

            cell_id = self._cell(str(u.id), center=True)
            cell_id.setData(Qt.ItemDataRole.UserRole, u.id)
            self._table.setItem(r, 0, cell_id)
            self._table.setItem(r, 1, self._cell(u.username, bold=True))
            full = f"{u.prenom or ''} {u.nom or ''}".strip() or "—"
            self._table.setItem(r, 2, self._cell(full))
            self._table.setItem(r, 3, self._cell(u.email or "—"))
            self._table.setItem(r, 4, self._badge("🔑 Oui" if u.is_admin else "—",
                                                    COLORS['kpi_ret'] if u.is_admin else COLORS['text_secondary']))
            actif_item = self._badge("✅ Oui" if u.is_active else "❌ Non",
                                      COLORS['success'] if u.is_active else COLORS['error'])
            self._table.setItem(r, 5, actif_item)
            last = u.last_login.strftime("%d/%m/%Y %H:%M") if u.last_login else "Jamais"
            self._table.setItem(r, 6, self._cell(last))

        self._table.resizeRowsToContents()

    @Slot()
    def _add_user(self):
        dlg = UserFormDialog(self, self.db_manager)
        if dlg.exec():
            self._load()

    @Slot()
    def _edit_selected(self):
        row = self._table.currentRow()
        if row < 0:
            styled_info(self, "Info", "Sélectionnez un utilisateur à modifier.")
            return
        it0_edit = self._table.item(row, 0)
        user_id = None
        if it0_edit is not None:
            user_id = it0_edit.data(Qt.ItemDataRole.UserRole)
        # Recharger depuis DB
        from models import User
        with self._db_session() as session:
            user = session.query(User).filter_by(id=user_id).first()
            if user:
                session.expunge(user)
        if user:
            dlg = UserFormDialog(self, self.db_manager, user=user)
            if dlg.exec():
                self._load()

    @Slot()
    def _toggle_selected(self):
        row = self._table.currentRow()
        if row < 0:
            styled_info(self, "Info", "Sélectionnez un utilisateur.")
            return
        it0_tog = self._table.item(row, 0)
        it1_tog = self._table.item(row, 1)
        user_id = None
        username = ""
        if it0_tog is not None:
            user_id = it0_tog.data(Qt.ItemDataRole.UserRole)
        if it1_tog is not None:
            username = it1_tog.text()

        # Empêcher de se désactiver soi-même
        if self.current_user and hasattr(self.current_user, 'id'):
            if self.current_user.id == user_id:
                styled_warning(self, "Action impossible", "Vous ne pouvez pas désactiver votre propre compte.")
                return

        ok, result = self.db_manager.toggle_user_active(user_id)
        if ok:
            etat = "activé" if result else "désactivé"
            styled_info(self, "✅ Succès", f"Le compte '{username}' a été {etat}.")
            self._load()
        else:
            styled_critical(self, "Erreur", str(result))

    # ── Helpers ──────────────────────────────────────────────────────────────
    @staticmethod
    def _cell(text: str, center: bool = False, bold: bool = False) -> QTableWidgetItem:
        item = QTableWidgetItem(text)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        if center:
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        if bold:
            f = item.font(); f.setBold(True); item.setFont(f)
        return item

    @staticmethod
    def _badge(text: str, color: str) -> QTableWidgetItem:
        item = QTableWidgetItem(text)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        item.setForeground(QColor(color))
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        f = item.font(); f.setBold(True); item.setFont(f)
        return item
