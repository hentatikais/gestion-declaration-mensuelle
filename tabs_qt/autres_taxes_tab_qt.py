# -*- coding: utf-8 -*-
# tabs_qt/autres_taxes_tab_qt.py
"""
Onglet Autres taxes sur CA — PySide6
Remplace AutresTaxesTab (Tkinter).

Tableau éditable de taxes (code, intitulé, base, taux, unité, montant).
"""
from __future__ import annotations
from msgbox_qt import styled_critical, styled_warning
import sys
import os
import logging
# Ajout du dossier parent au path pour les imports (theme_qt, models, etc.)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from contextlib import contextmanager
from typing import Callable, Optional, Any

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QPushButton, QDoubleSpinBox,
    QLineEdit, QSpinBox, QComboBox, QDialog, QFormLayout, QCheckBox,
    QTableWidget, QTableWidgetItem, QAbstractItemView, QMessageBox
)
from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QColor
from compat_bridge import require_write

logger = logging.getLogger(__name__)

CA_COLS = [
    ("Code",      60,  Qt.AlignmentFlag.AlignCenter),
    ("Intitulé", 260, Qt.AlignmentFlag.AlignLeft),
    ("Base",     105, Qt.AlignmentFlag.AlignRight),
    ("Taux",      75, Qt.AlignmentFlag.AlignCenter),
    ("Unité",     65, Qt.AlignmentFlag.AlignCenter),
    ("Montant",  105, Qt.AlignmentFlag.AlignRight),
    ("À charge",  95, Qt.AlignmentFlag.AlignCenter),
]


class AutresTaxesTabQt(QWidget):
    data_changed = Signal()

    def __init__(self, db_manager, current_declaration_callback: Callable,
                 refresh_callback: Callable, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.get_current_declaration = current_declaration_callback
        self.refresh_callback = refresh_callback
        self._build_ui()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(8, 8, 8, 8)
        vl.setSpacing(8)

        info = QLabel(
            "ℹ️ Taxes sur le Chiffre d'Affaires (FODEC et taxes diverses, codes 1-30). "
            "⚠️ Codes 17-18 = taxes sur l'énergie — ne pas supprimer."
        )
        info.setWordWrap(True)
        self._info_lbl = info
        vl.addWidget(info)

        bar = QHBoxLayout()
        self._btn_add  = self._btn("➕ Ajouter",   "success", self._add)
        self._btn_edit = self._btn("✏️ Modifier",  "primary", self._edit)
        self._btn_del  = self._btn("🗑 Supprimer", "danger",  self._delete)
        for b in [self._btn_add, self._btn_edit, self._btn_del]:
            bar.addWidget(b)
        bar.addStretch()
        vl.addLayout(bar)

        self._table = self._make_table()
        self._table.doubleClicked.connect(self._edit)
        vl.addWidget(self._table, stretch=1)

        tot_bar = QHBoxLayout()
        tot_bar.addStretch()
        tot_bar.addWidget(QLabel("TOTAL :"))
        self._total_lbl = QLabel("0.000 D")
        tot_bar.addWidget(self._total_lbl)
        vl.addLayout(tot_bar)
        self.refresh_theme()

    def refresh_theme(self) -> None:
        from theme_qt import COLORS
        if hasattr(self, "_info_lbl"):
            self._info_lbl.setStyleSheet(f"color: {COLORS['primary']}; font-style: italic;")
        if hasattr(self, "_total_lbl"):
            self._total_lbl.setStyleSheet(f"color: {COLORS['danger']}; font-weight: bold; font-size: 13pt;")

    @staticmethod
    def _make_table() -> QTableWidget:
        t = QTableWidget(0, len(CA_COLS))
        t.setHorizontalHeaderLabels([c[0] for c in CA_COLS])
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setAlternatingRowColors(True)
        t.verticalHeader().setVisible(False)
        t.setSortingEnabled(True)
        t.horizontalHeader().setStretchLastSection(True)
        for i, (_, w, _) in enumerate(CA_COLS):
            t.setColumnWidth(i, w)
        return t

    @staticmethod
    def _item(value, align=Qt.AlignmentFlag.AlignLeft):
        item = QTableWidgetItem()
        item.setData(Qt.ItemDataRole.DisplayRole, value)
        item.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        return item

    @staticmethod
    def _btn(label, style, slot):
        colors = {"success":("#198754","#157347"), "primary":("#0d6efd","#0b5ed7"),
                  "danger":("#dc3545","#b02a37")}
        bg, hv = colors.get(style, ("#6c757d","#5a6268"))
        b = QPushButton(label)
        b.setStyleSheet(f"QPushButton{{background:{bg};color:white;border-radius:4px;"
                        f"padding:5px 12px;}}QPushButton:hover{{background:{hv};}}")
        b.clicked.connect(slot)
        return b

    # ── Chargement ────────────────────────────────────────────────────────────
    def save_data(self) -> bool:
        """Les modifications sont déjà en DB via les dialogs, on rafraîchit simplement."""
        self.load_data()
        return True

    def load_data(self, declaration=None):
        """Charge les données de l'onglet depuis la base."""
        if declaration is None:
            declaration = self.get_current_declaration()
        if not declaration:
            return
        try:
            from models import AutresTaxesCA
            from constants import CODES_AUTRES_TAXES
            with self._db_session() as session:
                taxes = (session.query(AutresTaxesCA)
                         .filter_by(declaration_id=declaration.id)
                         .order_by(AutresTaxesCA.code).all())
                if not taxes:
                    taxes = self._create_defaults(session, declaration.id)
                else:
                    existing_codes = {t.code for t in taxes}
                    missing = set(CODES_AUTRES_TAXES.keys()) - existing_codes
                    if missing:
                        for code in sorted(missing):
                            intitule, taux, unite = CODES_AUTRES_TAXES[code]
                            tx = AutresTaxesCA(
                                declaration_id=declaration.id, code=code,
                                intitule=intitule, base=0, taux=taux,
                                unite=unite, montant=0)
                            session.add(tx)
                            taxes.append(tx)
                        session.flush()
                        taxes.sort(key=lambda t: t.code or 0)
                self._populate(taxes)
        except Exception as e:
            logger.error(f"AutresTaxesTabQt.load_data: {e}")

    def _create_defaults(self, session, declaration_id):
        """Crée les 30 taxes CA par défaut pour une déclaration existante."""
        from models import AutresTaxesCA
        from constants import CODES_AUTRES_TAXES
        taxes = []
        for code, (intitule, taux, unite) in sorted(CODES_AUTRES_TAXES.items()):
            tx = AutresTaxesCA(
                declaration_id=declaration_id, code=code,
                intitule=intitule, base=0, taux=taux,
                unite=unite, montant=0)
            session.add(tx)
            taxes.append(tx)
        session.flush()
        return taxes

    def _populate(self, taxes):
        t = self._table
        t.setSortingEnabled(False)
        t.setRowCount(0)
        total = 0.0
        for tx in taxes:
            row = t.rowCount()
            t.insertRow(row)
            # Utiliser les valeurs brutes (int/float) pour permettre le tri numérique
            vals = [
                tx.code or 0,
                tx.intitule or "",
                round(tx.base or 0.0, 3),
                tx.taux or 0.0,
                tx.unite or "%",
                round(tx.montant or 0.0, 3),
                "Entreprise" if bool(getattr(tx, "charge_entreprise", False)) else "Client",
            ]
            for c, (v, (_, _, align)) in enumerate(zip(vals, CA_COLS)):
                item = self._item(v, align)
                if tx.code == 1:
                    item.setBackground(QColor("#e6f3ff"))
                if c == 0:
                    item.setData(Qt.ItemDataRole.UserRole, tx.id)
                t.setItem(row, c, item)
            total += tx.montant or 0
        
        t.setSortingEnabled(True)
        # Trier par défaut par Code (colonne 0) croissant
        t.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self._total_lbl.setText(f"{total:.3f} D")

    # ── Actions ───────────────────────────────────────────────────────────────
    def _check_unlocked(self, decl) -> bool:
        from models import StatutDeclaration
        if decl.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
            styled_warning(
                self, "Déclaration verrouillée",
                f"Action impossible : la déclaration est {decl.statut.value}."
            )
            return False
        return True

    @Slot()
    def _add(self):
        if not require_write(self):
            return
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        if not self._check_unlocked(decl):
            return
        dlg = AutreTaxeDialog(self, self.db_manager, decl.id)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.load_data()
            self.refresh_callback()

    @Slot()
    def _edit(self):
        if not require_write(self):
            return
        row = self._table.currentRow()
        if row < 0:
            styled_warning(self, "Attention", "Sélectionnez une taxe.")
            return
        it0_e = self._table.item(row, 0)
        taxe_id = None
        if it0_e is not None:
            taxe_id = it0_e.data(Qt.ItemDataRole.UserRole)
        decl    = self.get_current_declaration()
        if not decl:
            return
        if not self._check_unlocked(decl):
            return
        try:
            from models import AutresTaxesCA
            with self._db_session() as session:
                tx = session.query(AutresTaxesCA).filter_by(id=taxe_id).first()
            if tx:
                dlg = AutreTaxeDialog(self, self.db_manager, decl.id, taxe=tx)
                if dlg.exec() == QDialog.DialogCode.Accepted:
                    self.load_data()
                    self.refresh_callback()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    @Slot()
    def _delete(self):
        if not require_write(self):
            return
        decl = self.get_current_declaration()
        if not decl or not self._check_unlocked(decl):
            return
        row = self._table.currentRow()
        if row < 0:
            styled_warning(self, "Attention", "Sélectionnez une taxe.")
            return
        it0_d = self._table.item(row, 0)
        taxe_id = None
        code = 0
        if it0_d is not None:
            taxe_id = it0_d.data(Qt.ItemDataRole.UserRole)
            try:
                code = int(it0_d.text())
            except (ValueError, AttributeError):
                code = 0
        if code == 1:
            styled_warning(self, "Attention", "La taxe FODEC (code 1) est calculée automatiquement "
                "et ne peut pas être supprimée manuellement.")
            return
        if QMessageBox.question(self, "Confirmation", "Supprimer cette taxe ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            from models import AutresTaxesCA, DeclarationMensuelle
            with self._db_session() as session:
                tx = session.query(AutresTaxesCA).filter_by(id=taxe_id).first()
                if tx:
                    did = tx.declaration_id
                    session.delete(tx)
                    session.flush()
                    dm = session.query(DeclarationMensuelle).filter_by(id=did).first()
                    if dm:
                        dm.calculate_total()
            self.load_data()
            self.refresh_callback()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    @contextmanager
    def _db_session(self):
        session = self.db_manager.get_session()
        if not session:
            raise RuntimeError("Impossible d'obtenir une session DB")
        try:
            yield session; session.commit()
        except Exception:
            session.rollback(); raise
        finally:
            session.close()


# ── Dialog Ajouter/Modifier une taxe ─────────────────────────────────────────
class AutreTaxeDialog(QDialog):
    def __init__(self, parent, db_manager, declaration_id, taxe=None):
        super().__init__(parent)
        self.db_manager     = db_manager
        self.declaration_id = declaration_id
        self.taxe           = taxe
        self.setWindowTitle("Taxe CA" + (" (Modification)" if taxe else " (Nouvelle)"))
        self.setModal(True)
        self.setMinimumWidth(400)
        self._build()
        if taxe:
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
        vl = QVBoxLayout(self)
        fl = QFormLayout(); fl.setSpacing(10)

        self._code_spin = QSpinBox()
        self._code_spin.setMinimum(1); self._code_spin.setMaximum(30)
        fl.addRow("Code (1-30) :", self._code_spin)

        self._intitule = QLineEdit()
        fl.addRow("Intitulé :", self._intitule)

        self._base_spin = QDoubleSpinBox()
        self._base_spin.setMaximum(999_999_999); self._base_spin.setDecimals(3)
        self._base_spin.valueChanged.connect(self._recalc)
        fl.addRow("Base (D) :", self._base_spin)

        self._taux_spin = QDoubleSpinBox()
        self._taux_spin.setMaximum(100); self._taux_spin.setDecimals(4)
        self._taux_spin.valueChanged.connect(self._recalc)
        fl.addRow("Taux :", self._taux_spin)

        self._unite_combo = QComboBox()
        for u in ["%", "D/unité", "D/t", "D/L", "D/kg"]:
            self._unite_combo.addItem(u)
        fl.addRow("Unité :", self._unite_combo)

        self._montant_lbl = QLabel("0.000 D")
        self._montant_lbl.setFrameShape(QFrame.Shape.StyledPanel)
        fl.addRow("Montant (D) :", self._montant_lbl)

        self._chk_charge_ent = QCheckBox("À la charge de l'entreprise (non payée par le client → déduite du résultat)")
        self._chk_charge_ent.setToolTip(
            "Cochez si cette taxe sur le CA est supportée par l'entreprise (non refacturée au client) "
            "afin qu'elle soit déduite de l'État de Résultat et de la Marge Nette."
        )
        fl.addRow("", self._chk_charge_ent)

        vl.addLayout(fl)

        bar = QHBoxLayout()
        ok = QPushButton("💾 Enregistrer")
        ok.setStyleSheet("background:#198754;color:white;padding:5px 14px;"
                         "border-radius:4px;")
        ok.clicked.connect(self._save)
        ca = QPushButton("Annuler"); ca.clicked.connect(self.reject)
        bar.addStretch(); bar.addWidget(ok); bar.addWidget(ca)
        vl.addLayout(bar)

    def _recalc(self):
        m = round(self._base_spin.value() * self._taux_spin.value(), 3)
        self._montant_lbl.setText(f"{m:.3f} D")

    def _load(self):
        tx = self.taxe
        if not tx:
            return
        self._code_spin.setValue(int(getattr(tx, "code", 1) or 1))
        self._intitule.setText(str(getattr(tx, "intitule", "") or ""))
        self._base_spin.setValue(float(getattr(tx, "base", 0) or 0))
        self._taux_spin.setValue(float(getattr(tx, "taux", 0) or 0))
        unite = str(getattr(tx, "unite", "%") or "%")
        idx = self._unite_combo.findText(unite)
        if idx < 0 and unite:
            self._unite_combo.addItem(unite)
            idx = self._unite_combo.findText(unite)
        if idx >= 0:
            self._unite_combo.setCurrentIndex(idx)
        self._chk_charge_ent.setChecked(bool(getattr(tx, "charge_entreprise", False)))
        self._recalc()

    def _save(self):
        try:
            from models import AutresTaxesCA, DeclarationMensuelle, StatutDeclaration
            code_val = self._code_spin.value()
            intitule_val = self._intitule.text().strip()
            base_val = self._base_spin.value()
            taux_val = self._taux_spin.value()
            unite_val = self._unite_combo.currentText()
            montant_val = round(base_val * taux_val, 3)

            with self._db_session() as session:
                dm = session.get(DeclarationMensuelle, self.declaration_id)
                if dm is not None and dm.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
                    styled_warning(
                        self, "Déclaration verrouillée",
                        f"Impossible de modifier une taxe : la déclaration est {dm.statut.value}."
                    )
                    return
                if self.taxe:
                    tx = session.query(AutresTaxesCA).filter_by(
                        id=self.taxe.id).first()
                else:
                    tx = AutresTaxesCA(declaration_id=self.declaration_id)
                    session.add(tx)
                if tx:
                    tx_obj: Any = tx
                    tx_obj.code = code_val
                    tx_obj.intitule = intitule_val
                    tx_obj.base = base_val
                    tx_obj.taux = taux_val
                    tx_obj.unite = unite_val
                    tx_obj.montant = montant_val
                    tx_obj.charge_entreprise = self._chk_charge_ent.isChecked()
                    session.flush()
                    if dm is not None:
                        dm.calculate_total()
            self.accept()
        except Exception as e:
            styled_critical(self, "Erreur", str(e))