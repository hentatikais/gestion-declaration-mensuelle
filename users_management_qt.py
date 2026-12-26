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
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QGridLayout,
    QLabel, QLineEdit, QPushButton, QTableWidget, QTableWidgetItem,
    QHeaderView, QAbstractItemView, QCheckBox, QRadioButton, QComboBox,
    QGroupBox, QListWidget, QListWidgetItem, QTabWidget, QScrollArea,
    QWidget, QFrame,
)
from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QColor

from theme_qt import COLORS
from permissions_manager import (
    ACCESS_RW,
    ACCESS_RO,
    ACCESS_NONE,
    ACCESS_LEVEL_LABELS,
    ALL_TABS,
    ALL_FEATURES,
    PERMISSION_PROFILES,
    default_permissions,
    parse_permissions_json,
    serialize_permissions,
    format_permissions_summary,
)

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
        self.setWindowTitle("Nouvel utilisateur" if not user else f"Modifier l'utilisateur — {user.username}")
        self.setMinimumSize(720, 600)
        self.resize(800, 680)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)
        self._tab_combos: dict[str, QComboBox] = {}
        self._feat_combos: dict[str, QComboBox] = {}
        self._build()
        if user:
            self._populate(user)
        else:
            self._apply_permissions_dict(default_permissions())
        self._on_admin_toggled(self._is_admin.isChecked())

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
        layout.setContentsMargins(18, 16, 18, 14)

        # Header
        title = QLabel("👤  " + ("Nouvel utilisateur" if not self.user else f"Modifier l'utilisateur — {self.user.username}"))
        title.setStyleSheet(f"font-size:13pt;font-weight:bold;color:{COLORS['primary']};")
        layout.addWidget(title)

        tabs = QTabWidget()

        # ── Onglet 1 : Compte ────────────────────────────────────────────────
        tab_compte = QWidget()
        form = QFormLayout(tab_compte)
        form.setSpacing(10)
        form.setContentsMargins(16, 16, 16, 16)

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

        self._is_admin = QCheckBox("Administrateur (accès complet à tous les dossiers, onglets et modules)")
        self._is_admin.setStyleSheet(f"color:{COLORS['text_primary']}; font-weight:600;")
        self._is_admin.toggled.connect(self._on_admin_toggled)
        form.addRow("Rôle :", self._is_admin)

        tabs.addTab(tab_compte, "👤 Compte")

        # ── Onglet 2 : Droits d'accès (Dossiers, Onglets, Modules) ───────────
        scroll_perm = QScrollArea()
        scroll_perm.setWidgetResizable(True)
        scroll_perm.setFrameShape(QFrame.Shape.NoFrame)
        scroll_perm.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        perm_w = QWidget()
        perm_l = QVBoxLayout(perm_w)
        perm_l.setContentsMargins(10, 8, 10, 10)
        perm_l.setSpacing(8)

        self._lbl_admin_notice = QLabel(
            "🔑 Ce compte est Administrateur : il dispose automatiquement d'un accès complet "
            "sur tous les dossiers, onglets et modules."
        )
        self._lbl_admin_notice.setWordWrap(True)
        self._lbl_admin_notice.setStyleSheet(
            "background:#EFF6FF; color:#1E40AF; border:1px solid #93C5FD; "
            "border-radius:6px; padding:6px 10px; font-weight:600;"
        )
        self._lbl_admin_notice.setVisible(False)
        perm_l.addWidget(self._lbl_admin_notice)

        self._perm_container = QWidget()
        pc_l = QVBoxLayout(self._perm_container)
        pc_l.setContentsMargins(0, 0, 0, 0)
        pc_l.setSpacing(8)

        # Préréglage rapide + Boutons d'affectation en masse (L/É, Lecture seule, Pas d'accès)
        top_row = QHBoxLayout()
        top_row.setSpacing(6)
        top_row.addWidget(QLabel("Profil rapide :"))
        self._combo_profile = QComboBox()
        self._combo_profile.setFixedHeight(28)
        self._combo_profile.addItem("— Personnalisé —", None)
        for pname in PERMISSION_PROFILES:
            self._combo_profile.addItem(pname, pname)
        self._combo_profile.currentIndexChanged.connect(self._on_profile_selected)
        top_row.addWidget(self._combo_profile)
        top_row.addSpacing(6)

        btn_all_rw = QPushButton("✏️ Tout L/É")
        btn_all_rw.setFixedHeight(28)
        btn_all_rw.setStyleSheet("QPushButton { background:#ECFDF5; color:#047857; border:1px solid #6EE7B7; border-radius:4px; padding:2px 10px; min-height:0px; font-weight:600; font-size:8.5pt; }")
        btn_all_rw.clicked.connect(lambda: self._set_all_levels(ACCESS_RW))
        top_row.addWidget(btn_all_rw)

        btn_all_ro = QPushButton("👁️ Tout Lect. seule")
        btn_all_ro.setFixedHeight(28)
        btn_all_ro.setStyleSheet("QPushButton { background:#FFFBEB; color:#B45309; border:1px solid #FCD34D; border-radius:4px; padding:2px 10px; min-height:0px; font-weight:600; font-size:8.5pt; }")
        btn_all_ro.clicked.connect(lambda: self._set_all_levels(ACCESS_RO))
        top_row.addWidget(btn_all_ro)

        btn_all_no = QPushButton("🚫 Tout Refuser")
        btn_all_no.setFixedHeight(28)
        btn_all_no.setStyleSheet("QPushButton { background:#FEF2F2; color:#B91C1C; border:1px solid #FCA5A5; border-radius:4px; padding:2px 10px; min-height:0px; font-weight:600; font-size:8.5pt; }")
        btn_all_no.clicked.connect(lambda: self._set_all_levels(ACCESS_NONE))
        top_row.addWidget(btn_all_no)

        top_row.addStretch()
        pc_l.addLayout(top_row)

        # 1. Dossiers (Sociétés) autorisés
        grp_soc = QGroupBox("🏢 Dossiers (Sociétés) autorisés")
        sl = QVBoxLayout(grp_soc)
        sl.setContentsMargins(10, 10, 10, 8)
        sl.setSpacing(8)

        soc_mode_row = QHBoxLayout()
        soc_mode_row.setSpacing(10)
        self._rb_all_soc = QRadioButton("Tous les dossiers")
        self._rb_sel_soc = QRadioButton("Uniquement les dossiers cochés :")
        self._rb_all_soc.setChecked(True)
        self._rb_all_soc.toggled.connect(self._on_soc_mode_toggled)
        soc_mode_row.addWidget(self._rb_all_soc)
        soc_mode_row.addWidget(self._rb_sel_soc)
        soc_mode_row.addStretch()

        _soc_btn_css = (
            f"QPushButton {{ background:{COLORS['surface_alt']}; color:{COLORS['text_primary']}; border:1px solid {COLORS['border']}; "
            "border-radius:4px; padding:2px 10px; min-height:0px; font-size:8.5pt; font-weight:600; }"
            f"QPushButton:hover {{ background:{COLORS['hover_bg']}; }}"
            f"QPushButton:disabled {{ background:{COLORS['surface']}; color:{COLORS['text_disabled']}; border-color:{COLORS['border']}; }}"
        )
        self._btn_soc_all = QPushButton("Tout cocher")
        self._btn_soc_all.setFixedHeight(26)
        self._btn_soc_all.setStyleSheet(_soc_btn_css)
        self._btn_soc_all.clicked.connect(lambda: self._set_all_societes_checked(True))
        self._btn_soc_none = QPushButton("Tout décocher")
        self._btn_soc_none.setFixedHeight(26)
        self._btn_soc_none.setStyleSheet(_soc_btn_css)
        self._btn_soc_none.clicked.connect(lambda: self._set_all_societes_checked(False))
        soc_mode_row.addWidget(self._btn_soc_all)
        soc_mode_row.addWidget(self._btn_soc_none)
        sl.addLayout(soc_mode_row)

        self._soc_list = QListWidget()
        self._soc_list.setMinimumHeight(72)
        self._soc_list.setMaximumHeight(96)
        try:
            from models import Societe
            with self._db_session() as session:
                for s in session.query(Societe).order_by(Societe.raison_sociale).all():
                    it = QListWidgetItem(f"{s.raison_sociale} ({s.identifiant_fiscal or '—'})")
                    it.setData(Qt.ItemDataRole.UserRole, s.id)
                    it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    it.setCheckState(Qt.CheckState.Unchecked)
                    self._soc_list.addItem(it)
        except Exception as e:
            logger.debug(f"UserFormDialog load societes: {e}")
        sl.addWidget(self._soc_list)
        pc_l.addWidget(grp_soc)

        # 2. Onglets accessibles (3 niveaux : Lecture/Écriture, Lecture seule, Pas d'accès)
        grp_tabs = QGroupBox("📑 Droits par onglet (barre latérale)")
        gl_t = QGridLayout(grp_tabs)
        gl_t.setContentsMargins(10, 10, 10, 8)
        gl_t.setHorizontalSpacing(12)
        gl_t.setVerticalSpacing(4)
        gl_t.setColumnStretch(0, 1)
        gl_t.setColumnStretch(2, 1)
        for idx, (tid, tlbl) in enumerate(ALL_TABS):
            row_i = idx // 2
            col_base = (idx % 2) * 2
            lbl = QLabel(tlbl)
            cmb = self._make_level_combo()
            self._tab_combos[tid] = cmb
            gl_t.addWidget(lbl, row_i, col_base)
            gl_t.addWidget(cmb, row_i, col_base + 1)
        pc_l.addWidget(grp_tabs)

        # 3. Modules & fonctions accessibles (3 niveaux)
        grp_feat = QGroupBox("⚙️ Droits par module && fonction")
        gl_f = QGridLayout(grp_feat)
        gl_f.setContentsMargins(10, 10, 10, 8)
        gl_f.setHorizontalSpacing(12)
        gl_f.setVerticalSpacing(4)
        gl_f.setColumnStretch(0, 1)
        gl_f.setColumnStretch(2, 1)
        for idx, (fid, flbl) in enumerate(ALL_FEATURES):
            row_i = idx // 2
            col_base = (idx % 2) * 2
            lbl = QLabel(flbl)
            cmb = self._make_level_combo()
            self._feat_combos[fid] = cmb
            gl_f.addWidget(lbl, row_i, col_base)
            gl_f.addWidget(cmb, row_i, col_base + 1)
        pc_l.addWidget(grp_feat)

        perm_l.addWidget(self._perm_container)
        perm_l.addStretch()
        scroll_perm.setWidget(perm_w)
        tabs.addTab(scroll_perm, "🔐 Droits d'accès")

        layout.addWidget(tabs, stretch=1)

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

    def _on_admin_toggled(self, checked: bool):
        self._lbl_admin_notice.setVisible(checked)
        self._perm_container.setEnabled(not checked)

    def _on_soc_mode_toggled(self):
        restricted = self._rb_sel_soc.isChecked()
        self._soc_list.setEnabled(restricted)
        self._btn_soc_all.setEnabled(restricted)
        self._btn_soc_none.setEnabled(restricted)

    def _set_all_societes_checked(self, checked: bool):
        st = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for i in range(self._soc_list.count()):
            it = self._soc_list.item(i)
            if it is not None:
                it.setCheckState(st)

    @staticmethod
    def _style_level_combo(cmb: QComboBox) -> None:
        lvl = cmb.currentData()
        if lvl == ACCESS_RW:
            bg, fg, bd = "#ECFDF5", "#047857", "#6EE7B7"
        elif lvl == ACCESS_RO:
            bg, fg, bd = "#FFFBEB", "#B45309", "#FCD34D"
        else:
            bg, fg, bd = "#FEF2F2", "#B91C1C", "#FCA5A5"
        cmb.setStyleSheet(
            f"QComboBox {{ background:{bg}; color:{fg}; border:1px solid {bd}; "
            "border-radius:4px; padding:1px 6px; min-height:0px; font-weight:600; font-size:8.5pt; }"
        )

    def _make_level_combo(self) -> QComboBox:
        cmb = QComboBox()
        cmb.setFixedWidth(156)
        cmb.setFixedHeight(26)
        for code, lbl in ACCESS_LEVEL_LABELS:
            cmb.addItem(lbl, code)
        cmb.currentIndexChanged.connect(lambda _i, c=cmb: self._style_level_combo(c))
        self._style_level_combo(cmb)
        return cmb

    @staticmethod
    def _set_combo_level(cmb: QComboBox, level: str) -> None:
        idx = cmb.findData(level)
        if idx >= 0:
            cmb.setCurrentIndex(idx)
        UserFormDialog._style_level_combo(cmb)

    def _set_all_levels(self, level: str) -> None:
        for cmb in self._tab_combos.values():
            self._set_combo_level(cmb, level)
        for cmb in self._feat_combos.values():
            self._set_combo_level(cmb, level)

    def _on_profile_selected(self):
        pname = self._combo_profile.currentData()
        if not pname or pname not in PERMISSION_PROFILES:
            return
        prof = PERMISSION_PROFILES[pname]
        cur_sids = self._collect_permissions_dict()["societe_ids"]
        merged = {
            **prof,
            "all_societes": self._rb_all_soc.isChecked(),
            "societe_ids": cur_sids,
        }
        self._apply_permissions_dict(merged)

    def _apply_permissions_dict(self, perms: dict):
        all_soc = bool(perms.get("all_societes", True))
        self._rb_all_soc.setChecked(all_soc)
        self._rb_sel_soc.setChecked(not all_soc)
        self._on_soc_mode_toggled()

        allowed_sids = set(perms.get("societe_ids") or [])
        for i in range(self._soc_list.count()):
            it = self._soc_list.item(i)
            if it is not None:
                sid = it.data(Qt.ItemDataRole.UserRole)
                it.setCheckState(
                    Qt.CheckState.Checked if sid in allowed_sids else Qt.CheckState.Unchecked
                )

        tab_levels = perms.get("tab_levels") or {}
        for tid, cmb in self._tab_combos.items():
            self._set_combo_level(cmb, str(tab_levels.get(tid, ACCESS_RW)))

        feat_levels = perms.get("feature_levels") or {}
        for fid, cmb in self._feat_combos.items():
            self._set_combo_level(cmb, str(feat_levels.get(fid, ACCESS_RW)))

    def _collect_permissions_dict(self) -> dict:
        sids: list[int] = []
        for i in range(self._soc_list.count()):
            it = self._soc_list.item(i)
            if it is not None and it.checkState() == Qt.CheckState.Checked:
                sid = it.data(Qt.ItemDataRole.UserRole)
                if sid is not None:
                    sids.append(int(sid))
        tab_levels = {tid: str(cmb.currentData() or ACCESS_NONE) for tid, cmb in self._tab_combos.items()}
        feat_levels = {fid: str(cmb.currentData() or ACCESS_NONE) for fid, cmb in self._feat_combos.items()}
        allowed_tabs = [tid for tid, lvl in tab_levels.items() if lvl != ACCESS_NONE]
        allowed_features = [fid for fid, lvl in feat_levels.items() if lvl != ACCESS_NONE]
        has_write = any(v == ACCESS_RW for v in tab_levels.values()) or any(
            v == ACCESS_RW for v in feat_levels.values()
        )
        return {
            "read_only": not has_write,
            "all_societes": self._rb_all_soc.isChecked(),
            "societe_ids": sids,
            "tab_levels": tab_levels,
            "feature_levels": feat_levels,
            "allowed_tabs": allowed_tabs,
            "allowed_features": allowed_features,
        }

    def _populate(self, user):
        self._prenom.setText(user.prenom or "")
        self._nom.setText(user.nom or "")
        self._email.setText(user.email or "")
        self._is_admin.setChecked(bool(user.is_admin))
        perms = parse_permissions_json(getattr(user, "permissions_json", None))
        self._apply_permissions_dict(perms)

    @Slot()
    def _save(self):
        username = self._username.text().strip()
        prenom   = self._prenom.text().strip()
        nom      = self._nom.text().strip()
        email    = self._email.text().strip()
        password = self._pwd.text()
        is_admin = self._is_admin.isChecked()

        perms_dict = self._collect_permissions_dict()
        if not is_admin:
            if not perms_dict["all_societes"] and not perms_dict["societe_ids"]:
                styled_warning(
                    self, "Dossiers requis",
                    "Sélectionnez au moins un dossier autorisé ou choisissez « Tous les dossiers »."
                )
                return
            if not perms_dict["allowed_tabs"]:
                styled_warning(
                    self, "Onglets requis",
                    "Autorisez au moins un onglet dans l'onglet « Droits d'accès »."
                )
                return

        perms_json = serialize_permissions(perms_dict)

        if not self.user:
            if not username:
                styled_warning(self, "Champ requis", "L'identifiant est obligatoire.")
                return
            if not password:
                styled_warning(self, "Champ requis", "Le mot de passe est obligatoire.")
                return
            ok, result = self.db_manager.create_user(
                username=username, password=password, email=email,
                nom=nom, prenom=prenom, is_admin=is_admin,
                permissions_json=perms_json,
            )
            if ok:
                styled_info(self, "✅ Succès", f"Utilisateur '{username}' créé avec succès.")
                self.accept()
            else:
                styled_critical(self, "Erreur", result)
        else:
            ok, msg = self.db_manager.update_user(
                user_id=self.user.id,
                nom=nom, prenom=prenom, email=email, is_admin=is_admin,
                new_password=password if password else None,
                permissions_json=perms_json,
            )
            if ok:
                styled_info(self, "✅ Succès", "Informations et droits d'accès mis à jour.")
                self.accept()
            else:
                styled_critical(self, "Erreur", msg)


# ─────────────────────────────────────────────────────────────────────────────
# Dialogue principal : liste des utilisateurs
# ─────────────────────────────────────────────────────────────────────────────
class UsersManagementDialog(QDialog):
    """Interface complète de gestion des utilisateurs (admin seulement)."""

    COLS = ["ID", "Identifiant", "Prénom Nom", "Email", "Droits / Accès", "Actif", "Dernière connexion"]

    def __init__(self, parent, db_manager, current_user=None):
        super().__init__(parent)
        self.db_manager   = db_manager
        self.current_user = current_user
        self.setWindowTitle("👥  Gestion des utilisateurs & Droits d'accès")
        self.setMinimumSize(940, 540)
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
            f"font-size:14pt;font-weight:bold;color:{COLORS['primary']};")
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
        self._table.setColumnWidth(4, 240)
        self._table.setColumnWidth(5, 65)
        self._table.doubleClicked.connect(self._edit_selected)
        self._table.setStyleSheet(f"""
            QTableWidget {{
                border: 1px solid {COLORS['border']};
                border-radius: 6px;
                gridline-color: {COLORS['divider']};
                font-size: 10pt;
            }}
            QHeaderView::section {{
                background: {COLORS['primary_50']};
                color: {COLORS['primary_light'] if COLORS['bg'] == '#020617' else COLORS['primary_dark']};
                font-weight: 600;
                padding: 6px;
                border: none;
                border-bottom: 2px solid {COLORS['primary']};
            }}
            QTableWidget::item:selected {{
                background: {COLORS['selected_bg']};
                color: {COLORS['text_primary']};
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
            self._table.setItem(r, 4, self._cell(format_permissions_summary(u)))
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
