# -*- coding: utf-8 -*-
"""Dialogues Qt enrichis — Dépôts, Magasins & Caisses POS :
- `CaisseEditDialogQt` : création / édition caisse (caissier assigné, emplacement, tél, imprimante, plafond espèces, compte SCE).
- `DepotEditDialogQt` : création / édition magasin ou dépôt (adresse, ville, CP, tél, email, responsable, MF étab., horaires)
  + onglet intégré des caisses du magasin avec ajout/modification direct.
- `DepotsMagasinsManagerDialogQt` : gestion complète Dépôts / Magasins & Caisses rattachées.
"""
from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from msgbox_qt import styled_info, styled_warning
from theme_qt import COLORS, apply_table_theme, btn_style


def _fmt(v: Any) -> str:
    try:
        return f"{float(v or 0.0):,.3f}".replace(",", " ")
    except (TypeError, ValueError):
        return "0.000"


# ══════════════════════════════════════════════════════════════════════════════
# 1. FICHE CAISSE (CRÉATION / MODIFICATION + ASSIGNATION CAISSIER)
# ══════════════════════════════════════════════════════════════════════════════

class CaisseEditDialogQt(QDialog):
    """Fiche complète d'une caisse (POS ou Principale) avec caissier assigné et paramètres."""

    def __init__(
        self,
        parent,
        db_manager,
        societe_id: int,
        caisse_id: Optional[int] = None,
        depot_id: Optional[int] = None,
        lock_depot: bool = False,
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.caisse_id = caisse_id
        self._preset_depot_id = depot_id
        self._lock_depot = lock_depot
        self.saved_caisse_id: Optional[int] = caisse_id

        self.setWindowTitle("🏦 Modifier la Caisse" if caisse_id else "🏦 Nouvelle Caisse")
        self.resize(560, 520)
        self._build_ui()
        self._load_combos()
        if caisse_id is not None:
            self._load_caisse()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(16, 16, 16, 16)
        vl.setSpacing(10)

        fl = QFormLayout()
        fl.setSpacing(8)

        self._cb_depot = QComboBox()
        self._ed_code = QLineEdit()
        self._ed_code.setPlaceholderText("Ex: CAISSE-1-TUNIS")
        self._ed_nom = QLineEdit()
        self._ed_nom.setPlaceholderText("Ex: Caisse Comptoir Principal")

        self._cb_caissier = QComboBox()
        self._cb_caissier.currentIndexChanged.connect(self._on_caissier_changed)
        self._ed_caissier_nom = QLineEdit()
        self._ed_caissier_nom.setPlaceholderText("Nom du caissier assigné (auto-rempli ou libre)")

        self._ed_emplacement = QLineEdit()
        self._ed_emplacement.setPlaceholderText("Ex: Comptoir Entrée, Rez-de-chaussée…")
        self._ed_tel = QLineEdit()
        self._ed_tel.setPlaceholderText("Ex: +216 71 000 000")
        self._ed_imprimante = QLineEdit()
        self._ed_imprimante.setPlaceholderText("Ex: Epson TM-T20III (80mm)")

        self._sp_plafond = QDoubleSpinBox()
        self._sp_plafond.setRange(0.0, 999999999.0)
        self._sp_plafond.setDecimals(3)
        self._sp_plafond.setSuffix(" DT")
        self._sp_plafond.setSpecialValueText("Illimité (0 DT)")

        self._ed_compte_sce = QLineEdit("540000")
        self._ed_compte_sce.setPlaceholderText("Ex: 540001")

        self._chk_principale = QCheckBox("Caisse Principale / Coffre du magasin")
        self._chk_actif = QCheckBox("Caisse active")
        self._chk_actif.setChecked(True)

        self._ed_notes = QTextEdit()
        self._ed_notes.setMaximumHeight(70)
        self._ed_notes.setPlaceholderText("Remarques internes, horaires de caisse, consignes…")

        fl.addRow("Magasin / Dépôt * :", self._cb_depot)
        fl.addRow("Code caisse * :", self._ed_code)
        fl.addRow("Nom affiché * :", self._ed_nom)
        fl.addRow("Utilisateur / Caissier :", self._cb_caissier)
        fl.addRow("Nom du caissier :", self._ed_caissier_nom)
        fl.addRow("Emplacement :", self._ed_emplacement)
        fl.addRow("Téléphone :", self._ed_tel)
        fl.addRow("Imprimante ticket :", self._ed_imprimante)
        fl.addRow("Plafond espèces :", self._sp_plafond)
        fl.addRow("Compte SCE (540xxx) :", self._ed_compte_sce)
        fl.addRow("", self._chk_principale)
        fl.addRow("", self._chk_actif)
        fl.addRow("Notes :", self._ed_notes)
        vl.addLayout(fl)

        hb = QHBoxLayout()
        hb.addStretch()
        b_save = QPushButton("💾 Enregistrer")
        b_save.setStyleSheet(btn_style(COLORS["primary"]))
        b_save.clicked.connect(self._save)
        b_cancel = QPushButton("Annuler")
        b_cancel.clicked.connect(self.reject)
        hb.addWidget(b_save)
        hb.addWidget(b_cancel)
        vl.addLayout(hb)

    def _load_combos(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import DepotStock, User

            deps: list[Any] = (
                s.query(DepotStock)
                .filter_by(societe_id=self.societe_id, actif=True)
                .order_by(DepotStock.id)
                .all()
            )
            self._cb_depot.clear()
            for d in deps:
                self._cb_depot.addItem(f"{d.code} — {d.nom}", int(d.id))
            if self._preset_depot_id is not None:
                idx = self._cb_depot.findData(self._preset_depot_id)
                if idx >= 0:
                    self._cb_depot.setCurrentIndex(idx)
            if self._lock_depot:
                self._cb_depot.setEnabled(False)

            users: list[Any] = (
                s.query(User)
                .filter_by(is_active=True)
                .order_by(User.username)
                .all()
            )
            self._cb_caissier.blockSignals(True)
            self._cb_caissier.clear()
            self._cb_caissier.addItem("— Aucun utilisateur assigné —", None)
            for u in users:
                full = f"{u.prenom or ''} {u.nom or ''}".strip()
                lbl = f"{full} ({u.username})" if full else str(u.username)
                self._cb_caissier.addItem(lbl, int(u.id))
            self._cb_caissier.blockSignals(False)
        finally:
            s.close()

    @Slot()
    def _on_caissier_changed(self):
        uid = self._cb_caissier.currentData()
        if uid is not None:
            txt = self._cb_caissier.currentText()
            self._ed_caissier_nom.setText(txt.split("(")[0].strip() or txt)

    def _load_caisse(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import CaissePoste

            c: Any = s.query(CaissePoste).filter_by(id=self.caisse_id, societe_id=self.societe_id).first()
            if c is None:
                return
            idx_d = self._cb_depot.findData(int(c.depot_id))
            if idx_d >= 0:
                self._cb_depot.setCurrentIndex(idx_d)
            self._ed_code.setText(str(c.code or ""))
            self._ed_nom.setText(str(c.nom or ""))
            if c.caissier_user_id is not None:
                idx_u = self._cb_caissier.findData(int(c.caissier_user_id))
                if idx_u >= 0:
                    self._cb_caissier.blockSignals(True)
                    self._cb_caissier.setCurrentIndex(idx_u)
                    self._cb_caissier.blockSignals(False)
            self._ed_caissier_nom.setText(str(getattr(c, "caissier_nom", None) or ""))
            self._ed_emplacement.setText(str(getattr(c, "emplacement", None) or ""))
            self._ed_tel.setText(str(getattr(c, "telephone", None) or ""))
            self._ed_imprimante.setText(str(getattr(c, "imprimante_ticket", None) or ""))
            self._sp_plafond.setValue(float(getattr(c, "plafond_especes", 0.0) or 0.0))
            self._ed_compte_sce.setText(str(getattr(c, "compte_caisse_sce", None) or "540000"))
            self._chk_principale.setChecked(bool(c.est_caisse_principale))
            self._chk_actif.setChecked(bool(c.actif))
            self._ed_notes.setPlainText(str(getattr(c, "notes", None) or ""))
        finally:
            s.close()

    @Slot()
    def _save(self):
        dep_id = self._cb_depot.currentData()
        code = self._ed_code.text().strip().upper()
        nom = self._ed_nom.text().strip()
        if dep_id is None or not code or not nom:
            styled_warning(self, "Champs requis", "Le magasin, le code et le nom de la caisse sont obligatoires.")
            return

        uid = self._cb_caissier.currentData()
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            if self.caisse_id is None:
                from caisse_liquidite_engine import creer_caisse_poste
                c = creer_caisse_poste(
                    s,
                    self.societe_id,
                    int(dep_id),
                    code,
                    nom,
                    caissier_user_id=int(uid) if uid is not None else None,
                    caissier_nom=self._ed_caissier_nom.text().strip(),
                    telephone=self._ed_tel.text().strip(),
                    emplacement=self._ed_emplacement.text().strip(),
                    imprimante_ticket=self._ed_imprimante.text().strip(),
                    plafond_especes=self._sp_plafond.value(),
                    compte_caisse_sce=self._ed_compte_sce.text().strip() or "540000",
                    notes=self._ed_notes.toPlainText().strip(),
                    est_caisse_principale=self._chk_principale.isChecked(),
                )
                c.actif = self._chk_actif.isChecked()
                s.commit()
                self.saved_caisse_id = int(c.id)
            else:
                from models import CaissePoste
                c_up: Any = s.query(CaissePoste).filter_by(id=self.caisse_id, societe_id=self.societe_id).first()
                if c_up is None:
                    raise ValueError("Caisse introuvable.")
                c_up.depot_id = int(dep_id)
                c_up.code = code[:40]
                c_up.nom = nom[:150]
                c_up.caissier_user_id = int(uid) if uid is not None else None
                c_up.caissier_nom = self._ed_caissier_nom.text().strip()[:120] or None
                c_up.emplacement = self._ed_emplacement.text().strip()[:120] or None
                c_up.telephone = self._ed_tel.text().strip()[:40] or None
                c_up.imprimante_ticket = self._ed_imprimante.text().strip()[:150] or None
                c_up.plafond_especes = round(self._sp_plafond.value(), 3)
                c_up.compte_caisse_sce = (self._ed_compte_sce.text().strip() or "540000")[:20]
                c_up.est_caisse_principale = self._chk_principale.isChecked()
                c_up.actif = self._chk_actif.isChecked()
                c_up.notes = self._ed_notes.toPlainText().strip() or None
                s.commit()
                self.saved_caisse_id = int(c_up.id)
            self.accept()
        except Exception as e:
            s.rollback()
            styled_warning(self, "Enregistrement caisse impossible", str(e))
        finally:
            s.close()


# ══════════════════════════════════════════════════════════════════════════════
# 2. FICHE DÉPÔT / MAGASIN (COORDONNÉES + ONGLET CAISSES DU MAGASIN)
# ══════════════════════════════════════════════════════════════════════════════

class DepotEditDialogQt(QDialog):
    """Fiche complète d'un Dépôt / Magasin (adresse, tél, email, responsable, horaires) + Caisses rattachées."""

    def __init__(self, parent, db_manager, societe_id: int, depot_id: Optional[int] = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.depot_id = depot_id
        self.saved_depot_id: Optional[int] = depot_id

        self.setWindowTitle("🏢 Modifier Magasin / Dépôt" if depot_id else "🏢 Nouveau Magasin / Dépôt")
        self.resize(760, 580)
        self._build_ui()
        if depot_id is not None:
            self._load_depot()
            self._refresh_caisses()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)

        self._tabs = QTabWidget()

        # Onglet 1 : Coordonnées & Paramètres du Magasin / Dépôt
        w_info = QWidget()
        fl = QFormLayout(w_info)
        fl.setSpacing(8)

        self._ed_code = QLineEdit()
        self._ed_code.setPlaceholderText("Ex: MAG-TUNIS, DEP-SFAX, ATELIER")
        self._ed_nom = QLineEdit()
        self._ed_nom.setPlaceholderText("Ex: Magasin Centre Urbain Nord")
        self._cb_type = QComboBox()
        self._cb_type.addItems(["MAGASIN", "ENTREPOT", "ATELIER", "SHOWROOM", "SIEGE"])

        self._ed_adresse = QLineEdit()
        self._ed_adresse.setPlaceholderText("Rue, avenue, immeuble…")

        row_vc = QHBoxLayout()
        self._ed_ville = QLineEdit()
        self._ed_ville.setPlaceholderText("Ville (ex: Tunis, Sfax, Sousse)")
        self._ed_cp = QLineEdit()
        self._ed_cp.setPlaceholderText("Code postal")
        self._ed_cp.setMaximumWidth(120)
        row_vc.addWidget(self._ed_ville, 1)
        row_vc.addWidget(self._ed_cp)

        row_te = QHBoxLayout()
        self._ed_tel = QLineEdit()
        self._ed_tel.setPlaceholderText("Téléphone (ex: +216 71 000 000)")
        self._ed_email = QLineEdit()
        self._ed_email.setPlaceholderText("E-mail magasin (ex: tunis@societe.tn)")
        row_te.addWidget(self._ed_tel, 1)
        row_te.addWidget(self._ed_email, 1)

        self._ed_resp = QLineEdit()
        self._ed_resp.setPlaceholderText("Nom du responsable / chef de magasin")
        self._ed_mf_etab = QLineEdit()
        self._ed_mf_etab.setPlaceholderText("Code établissement secondaire (ex: 001, optionnel)")
        self._ed_horaires = QLineEdit()
        self._ed_horaires.setPlaceholderText("Ex: Lun-Sam 08:30 – 19:00")

        self._chk_defaut = QCheckBox("Définir comme magasin / dépôt par défaut")
        self._chk_actif = QCheckBox("Actif")
        self._chk_actif.setChecked(True)

        self._ed_notes = QTextEdit()
        self._ed_notes.setMaximumHeight(65)

        fl.addRow("Code * :", self._ed_code)
        fl.addRow("Nom * :", self._ed_nom)
        fl.addRow("Type :", self._cb_type)
        fl.addRow("Adresse :", self._ed_adresse)
        fl.addRow("Ville / Code postal :", row_vc)
        fl.addRow("Téléphone / E-mail :", row_te)
        fl.addRow("Responsable :", self._ed_resp)
        fl.addRow("Établissement / MF :", self._ed_mf_etab)
        fl.addRow("Horaires d'ouverture :", self._ed_horaires)
        fl.addRow("", self._chk_defaut)
        fl.addRow("", self._chk_actif)
        fl.addRow("Notes :", self._ed_notes)
        self._tabs.addTab(w_info, "🏢 Fiche Magasin / Dépôt")

        # Onglet 2 : Caisses rattachées à ce magasin
        w_c = QWidget()
        vl_c = QVBoxLayout(w_c)
        top_c = QHBoxLayout()
        b_add_c = QPushButton("➕ Ajouter une caisse à ce magasin…")
        b_add_c.setStyleSheet(btn_style("#0D9488"))
        b_add_c.clicked.connect(self._add_caisse_for_depot)
        b_ed_c = QPushButton("✏️ Modifier caisse")
        b_ed_c.setStyleSheet(btn_style(COLORS["primary"]))
        b_ed_c.clicked.connect(self._edit_caisse_for_depot)
        top_c.addWidget(b_add_c)
        top_c.addWidget(b_ed_c)
        top_c.addStretch()
        vl_c.addLayout(top_c)

        self._tbl_c = QTableWidget(0, 7)
        self._tbl_c.setHorizontalHeaderLabels([
            "Code", "Nom", "Caissier assigné", "Emplacement", "Solde espèces", "Compte SCE", "Statut",
        ])
        self._tbl_c.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._tbl_c.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._tbl_c.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        apply_table_theme(self._tbl_c)
        vl_c.addWidget(self._tbl_c, 1)
        self._tabs.addTab(w_c, "🏦 Caisses du magasin")

        vl.addWidget(self._tabs, 1)

        hb = QHBoxLayout()
        hb.addStretch()
        b_save = QPushButton("💾 Enregistrer")
        b_save.setStyleSheet(btn_style(COLORS["primary"]))
        b_save.clicked.connect(self._save_and_close)
        b_cancel = QPushButton("Fermer")
        b_cancel.clicked.connect(self.reject)
        hb.addWidget(b_save)
        hb.addWidget(b_cancel)
        vl.addLayout(hb)

    def _load_depot(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import DepotStock

            d: Any = s.query(DepotStock).filter_by(id=self.depot_id, societe_id=self.societe_id).first()
            if d is None:
                return
            self._ed_code.setText(str(d.code or ""))
            self._ed_nom.setText(str(d.nom or ""))
            idx_t = self._cb_type.findText(str(d.type_depot or "MAGASIN"))
            if idx_t >= 0:
                self._cb_type.setCurrentIndex(idx_t)
            self._ed_adresse.setText(str(d.adresse or ""))
            self._ed_ville.setText(str(getattr(d, "ville", None) or ""))
            self._ed_cp.setText(str(getattr(d, "code_postal", None) or ""))
            self._ed_tel.setText(str(getattr(d, "telephone", None) or ""))
            self._ed_email.setText(str(getattr(d, "email", None) or ""))
            self._ed_resp.setText(str(getattr(d, "responsable", None) or ""))
            self._ed_mf_etab.setText(str(getattr(d, "matricule_fiscal_etab", None) or ""))
            self._ed_horaires.setText(str(getattr(d, "horaires", None) or ""))
            self._chk_defaut.setChecked(bool(d.est_defaut))
            self._chk_actif.setChecked(bool(d.actif))
            self._ed_notes.setPlainText(str(getattr(d, "notes", None) or ""))
        finally:
            s.close()

    def _save_depot_record(self) -> bool:
        code = self._ed_code.text().strip().upper()
        nom = self._ed_nom.text().strip()
        if not code or not nom:
            styled_warning(self, "Champs requis", "Le code et le nom du magasin / dépôt sont obligatoires.")
            return False
        s = self.db_manager.get_session()
        if not s:
            return False
        try:
            from models import DepotStock

            if self._chk_defaut.isChecked():
                s.query(DepotStock).filter_by(societe_id=self.societe_id).update({"est_defaut": False})

            if self.depot_id is None:
                d: Any = DepotStock(societe_id=self.societe_id)
                s.add(d)
            else:
                d = s.query(DepotStock).filter_by(id=self.depot_id, societe_id=self.societe_id).first()
                if d is None:
                    raise ValueError("Magasin / Dépôt introuvable.")

            d.code = code[:30]
            d.nom = nom[:150]
            d.type_depot = self._cb_type.currentText()
            d.adresse = self._ed_adresse.text().strip()[:250] or None
            d.ville = self._ed_ville.text().strip()[:100] or None
            d.code_postal = self._ed_cp.text().strip()[:20] or None
            d.telephone = self._ed_tel.text().strip()[:40] or None
            d.email = self._ed_email.text().strip()[:150] or None
            d.responsable = self._ed_resp.text().strip()[:120] or None
            d.matricule_fiscal_etab = self._ed_mf_etab.text().strip()[:60] or None
            d.horaires = self._ed_horaires.text().strip()[:150] or None
            d.est_defaut = self._chk_defaut.isChecked()
            d.actif = self._chk_actif.isChecked()
            d.notes = self._ed_notes.toPlainText().strip() or None
            s.commit()
            self.depot_id = int(d.id)
            self.saved_depot_id = int(d.id)
            return True
        except Exception as e:
            s.rollback()
            styled_warning(self, "Enregistrement impossible", str(e))
            return False
        finally:
            s.close()

    @Slot()
    def _save_and_close(self):
        if self._save_depot_record():
            self.accept()

    def _refresh_caisses(self):
        if self.depot_id is None:
            self._tbl_c.setRowCount(0)
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import CaissePoste

            cs: list[Any] = (
                s.query(CaissePoste)
                .filter_by(societe_id=self.societe_id, depot_id=self.depot_id)
                .order_by(CaissePoste.est_caisse_principale.desc(), CaissePoste.code)
                .all()
            )
            self._tbl_c.setRowCount(len(cs))
            for i, c in enumerate(cs):
                it0 = QTableWidgetItem(str(c.code))
                it0.setData(Qt.ItemDataRole.UserRole, int(c.id))
                self._tbl_c.setItem(i, 0, it0)
                self._tbl_c.setItem(i, 1, QTableWidgetItem(("🏛️ " if c.est_caisse_principale else "🖥️ ") + str(c.nom)))
                self._tbl_c.setItem(i, 2, QTableWidgetItem(str(getattr(c, "caissier_nom", None) or "—")))
                self._tbl_c.setItem(i, 3, QTableWidgetItem(str(getattr(c, "emplacement", None) or "—")))
                self._tbl_c.setItem(i, 4, QTableWidgetItem(f"{_fmt(c.solde_especes)} DT"))
                self._tbl_c.setItem(i, 5, QTableWidgetItem(str(getattr(c, "compte_caisse_sce", None) or "540000")))
                st = QTableWidgetItem("Active" if c.actif else "Inactive")
                st.setForeground(QColor("#16A34A" if c.actif else "#94A3B8"))
                self._tbl_c.setItem(i, 6, st)
        finally:
            s.close()

    @Slot()
    def _add_caisse_for_depot(self):
        # Si le magasin n'est pas encore enregistré, on l'enregistre d'abord automatiquement !
        if self.depot_id is None:
            if not self._save_depot_record():
                return
        dlg = CaisseEditDialogQt(
            self, self.db_manager, self.societe_id,
            depot_id=self.depot_id, lock_depot=True,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._refresh_caisses()

    @Slot()
    def _edit_caisse_for_depot(self):
        row = self._tbl_c.currentRow()
        if row < 0:
            return
        it = self._tbl_c.item(row, 0)
        if not it:
            return
        cid = int(it.data(Qt.ItemDataRole.UserRole))
        dlg = CaisseEditDialogQt(
            self, self.db_manager, self.societe_id,
            caisse_id=cid, depot_id=self.depot_id, lock_depot=True,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._refresh_caisses()


# ══════════════════════════════════════════════════════════════════════════════
# 3. GESTIONNAIRE COMPLET DÉPÔTS, MAGASINS & CAISSES
# ══════════════════════════════════════════════════════════════════════════════

class DepotsMagasinsManagerDialogQt(QDialog):
    """Gestion centralisée des Dépôts / Magasins (haut) et de leurs Caisses (bas)."""

    def __init__(self, parent, db_manager, societe_id: int):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.setWindowTitle("🏢 Gestion des Dépôts, Magasins & Caisses")
        self.resize(1140, 700)
        self._build_ui()
        self._refresh_depots()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)

        sp = QSplitter(Qt.Orientation.Vertical)

        # Haut : Magasins / Dépôts
        w_top = QWidget()
        vt = QVBoxLayout(w_top)
        vt.setContentsMargins(0, 0, 0, 0)
        bar_d = QHBoxLayout()
        bar_d.addWidget(QLabel("<b>🏢 Dépôts & Magasins</b>"))
        b_new_d = QPushButton("➕ Nouveau Magasin / Dépôt…")
        b_new_d.setStyleSheet(btn_style(COLORS["primary"]))
        b_new_d.clicked.connect(self._new_depot)
        b_ed_d = QPushButton("✏️ Modifier Magasin")
        b_ed_d.setStyleSheet(btn_style("#475569"))
        b_ed_d.clicked.connect(self._edit_depot)
        b_add_c = QPushButton("🏦 Ajouter une Caisse à ce Magasin…")
        b_add_c.setStyleSheet(btn_style("#0D9488"))
        b_add_c.clicked.connect(self._add_caisse_to_selected)
        bar_d.addStretch()
        for b in (b_new_d, b_ed_d, b_add_c):
            bar_d.addWidget(b)
        vt.addLayout(bar_d)

        self._tbl_dep = QTableWidget(0, 9)
        self._tbl_dep.setHorizontalHeaderLabels([
            "Code", "Nom", "Type", "Ville", "Adresse", "Téléphone", "E-mail", "Responsable", "Caisses",
        ])
        self._tbl_dep.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self._tbl_dep.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._tbl_dep.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._tbl_dep.itemSelectionChanged.connect(self._refresh_caisses)
        self._tbl_dep.doubleClicked.connect(self._edit_depot)
        apply_table_theme(self._tbl_dep)
        vt.addWidget(self._tbl_dep)
        sp.addWidget(w_top)

        # Bas : Caisses du magasin sélectionné
        w_bot = QWidget()
        vb = QVBoxLayout(w_bot)
        vb.setContentsMargins(0, 6, 0, 0)
        bar_c = QHBoxLayout()
        self._lbl_c_hdr = QLabel("<b>🏦 Caisses rattachées au magasin sélectionné</b>")
        bar_c.addWidget(self._lbl_c_hdr)
        b_ed_c = QPushButton("✏️ Modifier Caisse sélectionnée…")
        b_ed_c.setStyleSheet(btn_style(COLORS["primary"]))
        b_ed_c.clicked.connect(self._edit_caisse)
        bar_c.addStretch()
        bar_c.addWidget(b_ed_c)
        vb.addLayout(bar_c)

        self._tbl_c = QTableWidget(0, 8)
        self._tbl_c.setHorizontalHeaderLabels([
            "Code", "Nom", "Caissier assigné", "Emplacement", "Téléphone", "Solde espèces", "Plafond", "Compte SCE",
        ])
        self._tbl_c.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._tbl_c.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._tbl_c.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._tbl_c.doubleClicked.connect(self._edit_caisse)
        apply_table_theme(self._tbl_c)
        vb.addWidget(self._tbl_c)
        sp.addWidget(w_bot)

        sp.setSizes([380, 260])
        vl.addWidget(sp, 1)

        hb = QHBoxLayout()
        hb.addStretch()
        b_cl = QPushButton("Fermer")
        b_cl.clicked.connect(self.accept)
        hb.addWidget(b_cl)
        vl.addLayout(hb)

    def _selected_depot_id(self) -> Optional[int]:
        r = self._tbl_dep.currentRow()
        if r < 0:
            return None
        it = self._tbl_dep.item(r, 0)
        return int(it.data(Qt.ItemDataRole.UserRole)) if it else None

    def _refresh_depots(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import CaissePoste, DepotStock

            deps: list[Any] = (
                s.query(DepotStock)
                .filter_by(societe_id=self.societe_id)
                .order_by(DepotStock.est_defaut.desc(), DepotStock.id)
                .all()
            )
            counts: dict[int, int] = {}
            for c in s.query(CaissePoste).filter_by(societe_id=self.societe_id, actif=True).all():
                counts[int(c.depot_id)] = counts.get(int(c.depot_id), 0) + 1

            self._tbl_dep.setRowCount(len(deps))
            for i, d in enumerate(deps):
                it0 = QTableWidgetItem(("⭐ " if d.est_defaut else "") + str(d.code))
                it0.setData(Qt.ItemDataRole.UserRole, int(d.id))
                self._tbl_dep.setItem(i, 0, it0)
                self._tbl_dep.setItem(i, 1, QTableWidgetItem(str(d.nom or "")))
                self._tbl_dep.setItem(i, 2, QTableWidgetItem(str(d.type_depot or "")))
                self._tbl_dep.setItem(i, 3, QTableWidgetItem(str(getattr(d, "ville", None) or "")))
                self._tbl_dep.setItem(i, 4, QTableWidgetItem(str(d.adresse or "")))
                self._tbl_dep.setItem(i, 5, QTableWidgetItem(str(getattr(d, "telephone", None) or "")))
                self._tbl_dep.setItem(i, 6, QTableWidgetItem(str(getattr(d, "email", None) or "")))
                self._tbl_dep.setItem(i, 7, QTableWidgetItem(str(getattr(d, "responsable", None) or "")))
                self._tbl_dep.setItem(i, 8, QTableWidgetItem(str(counts.get(int(d.id), 0))))
        finally:
            s.close()
        if self._tbl_dep.rowCount() > 0 and self._tbl_dep.currentRow() < 0:
            self._tbl_dep.selectRow(0)
        self._refresh_caisses()

    @Slot()
    def _refresh_caisses(self):
        dep_id = self._selected_depot_id()
        if dep_id is None:
            self._tbl_c.setRowCount(0)
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import CaissePoste

            cs: list[Any] = (
                s.query(CaissePoste)
                .filter_by(societe_id=self.societe_id, depot_id=dep_id)
                .order_by(CaissePoste.est_caisse_principale.desc(), CaissePoste.code)
                .all()
            )
            self._tbl_c.setRowCount(len(cs))
            for i, c in enumerate(cs):
                it0 = QTableWidgetItem(str(c.code))
                it0.setData(Qt.ItemDataRole.UserRole, int(c.id))
                self._tbl_c.setItem(i, 0, it0)
                self._tbl_c.setItem(i, 1, QTableWidgetItem(("🏛️ " if c.est_caisse_principale else "🖥️ ") + str(c.nom)))
                self._tbl_c.setItem(i, 2, QTableWidgetItem(str(getattr(c, "caissier_nom", None) or "—")))
                self._tbl_c.setItem(i, 3, QTableWidgetItem(str(getattr(c, "emplacement", None) or "—")))
                self._tbl_c.setItem(i, 4, QTableWidgetItem(str(getattr(c, "telephone", None) or "—")))
                self._tbl_c.setItem(i, 5, QTableWidgetItem(f"{_fmt(c.solde_especes)} DT"))
                plaf = float(getattr(c, "plafond_especes", 0.0) or 0.0)
                self._tbl_c.setItem(i, 6, QTableWidgetItem(f"{_fmt(plaf)} DT" if plaf > 0 else "Illimité"))
                self._tbl_c.setItem(i, 7, QTableWidgetItem(str(getattr(c, "compte_caisse_sce", None) or "540000")))
        finally:
            s.close()

    @Slot()
    def _new_depot(self):
        dlg = DepotEditDialogQt(self, self.db_manager, self.societe_id)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._refresh_depots()

    @Slot()
    def _edit_depot(self):
        dep_id = self._selected_depot_id()
        if dep_id is None:
            return
        dlg = DepotEditDialogQt(self, self.db_manager, self.societe_id, depot_id=dep_id)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._refresh_depots()

    @Slot()
    def _add_caisse_to_selected(self):
        dep_id = self._selected_depot_id()
        if dep_id is None:
            styled_warning(self, "Sélection requise", "Sélectionnez d'abord un magasin / dépôt.")
            return
        dlg = CaisseEditDialogQt(self, self.db_manager, self.societe_id, depot_id=dep_id, lock_depot=True)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._refresh_depots()

    @Slot()
    def _edit_caisse(self):
        r = self._tbl_c.currentRow()
        if r < 0:
            return
        it = self._tbl_c.item(r, 0)
        if not it:
            return
        dlg = CaisseEditDialogQt(
            self, self.db_manager, self.societe_id,
            caisse_id=int(it.data(Qt.ItemDataRole.UserRole)),
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._refresh_depots()
