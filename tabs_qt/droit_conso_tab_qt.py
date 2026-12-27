# -*- coding: utf-8 -*-
# tabs_qt/droit_conso_tab_qt.py
"""
Onglet Droit de Consommation — PySide6
Produits : tabac, alcool, bière, vin, énergie, achats locaux/importés.
"""
from __future__ import annotations
from msgbox_qt import styled_warning, styled_info
import sys
import os
import logging
# Ajout du dossier parent au path pour les imports (theme_qt, models, etc.)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from contextlib import contextmanager
from typing import Callable, Optional

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QGroupBox, QLabel, QFrame, QPushButton, QDoubleSpinBox,
    QScrollArea
)
from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QFont
from compat_bridge import require_write
from theme_qt import COLORS

logger = logging.getLogger(__name__)

# (label, quantite_attr, taux_attr, montant_attr, unite, readonly_taux)
DC_PRODUCTS = [
    ("Tabac",    "tabac_quantite",    "tabac_taux",    "tabac_montant",    "kg",  False),
    ("Alcool",   "alcool_quantite",   "alcool_taux",   "alcool_montant",   "L",   False),
    ("Bière",    "biere_quantite",    "biere_taux",    "biere_montant",    "L",   False),
    ("Vin",      "vin_quantite",      "vin_taux",      "vin_montant",      "L",   False),
    ("Énergie",  "energie_quantite",  "energie_taux",  "energie_montant",  "Gcal",False),
]


class DroitConsoTabQt(QWidget):
    data_changed = Signal()

    def __init__(self, db_manager, current_declaration_callback: Callable,
                 refresh_callback: Callable, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.get_current_declaration = current_declaration_callback
        self.refresh_callback = refresh_callback
        self._build_ui()

    def refresh_theme(self) -> None:
        from theme_qt import COLORS
        for spin in getattr(self, "_prod_taux", {}).values():
            if spin.isReadOnly():
                spin.setStyleSheet(f"background:{COLORS['surface_alt']}; color:{COLORS['text_secondary']};")

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)

        inner = QWidget()
        vl = QVBoxLayout(inner)
        vl.setContentsMargins(16, 12, 16, 12)
        vl.setSpacing(14)
        scroll.setWidget(inner)

        info = QLabel(
            "ℹ️ Le droit de consommation est dû sur certains produits "
            "(tabac, alcool, énergie…). Saisissez les quantités et taux applicables."
        )
        info.setWordWrap(True)
        info.setStyleSheet("color:#0d6efd; font-style:italic;")
        vl.addWidget(info)

        # ── Tableau produits ──────────────────────────────────────────────
        prod_box = QGroupBox("Produits soumis au droit de consommation")
        gl = QGridLayout(prod_box)
        gl.setSpacing(10)

        for c, h in enumerate(["Produit", "Quantité", "Unité",
                                "Taux (D/unité)", "Montant (D)"]):
            lbl = QLabel(h)
            lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            gl.addWidget(lbl, 0, c)

        self._prod_spins = {}   # attr -> QDoubleSpinBox
        self._prod_taux  = {}
        self._prod_lbls  = {}

        for r, (label, q_attr, t_attr, m_attr, unite, ro_taux) in \
                enumerate(DC_PRODUCTS, 1):
            gl.addWidget(QLabel(label), r, 0,
                         alignment=Qt.AlignmentFlag.AlignRight)

            q_spin = self._spin(dec=3)
            q_spin.valueChanged.connect(
                lambda v, qa=q_attr, ta=t_attr, ma=m_attr: self._recalc_line(qa, ta, ma))
            self._prod_spins[q_attr] = q_spin
            gl.addWidget(q_spin, r, 1)

            gl.addWidget(QLabel(unite), r, 2,
                         alignment=Qt.AlignmentFlag.AlignCenter)

            t_spin = self._spin(dec=4, max_val=999999)
            t_spin.valueChanged.connect(
                lambda v, qa=q_attr, ta=t_attr, ma=m_attr: self._recalc_line(qa, ta, ma))
            self._prod_taux[t_attr] = t_spin
            if ro_taux:
                t_spin.setReadOnly(True)
                t_spin.setStyleSheet(f"background:{COLORS['surface_alt']}; color:{COLORS['text_secondary']};")
            gl.addWidget(t_spin, r, 3)

            m_lbl = self._result_lbl()
            self._prod_lbls[m_attr] = m_lbl
            gl.addWidget(m_lbl, r, 4)

        vl.addWidget(prod_box)

        # ── Achats ────────────────────────────────────────────────────────
        ach_box = QGroupBox("Achats soumis au droit de consommation")
        ag = QGridLayout(ach_box)
        ag.setSpacing(10)

        for c, h in enumerate(["Type", "Base HT (D)", "Montant DC (D)"]):
            lbl = QLabel(h)
            lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            ag.addWidget(lbl, 0, c)

        self._ach_montant_spins: dict[str, QDoubleSpinBox] = {}
        for r, (label, b_attr, m_attr) in enumerate([
            ("Achats locaux",   "achats_locaux_base",    "achats_locaux_montant"),
            ("Achats importés", "achats_importes_base",  "achats_importes_montant"),
        ], 1):
            ag.addWidget(QLabel(label), r, 0,
                         alignment=Qt.AlignmentFlag.AlignRight)
            b_spin = self._spin()
            b_spin.valueChanged.connect(self._recalc_totals)
            self._prod_spins[b_attr] = b_spin
            ag.addWidget(b_spin, r, 1)
            m_spin = self._spin()
            m_spin.valueChanged.connect(self._recalc_totals)
            self._ach_montant_spins[m_attr] = m_spin
            ag.addWidget(m_spin, r, 2)

        vl.addWidget(ach_box)

        # ── Report / Récupéré ─────────────────────────────────────────────
        rep_box = QGroupBox("Report et récupérations")
        rg = QGridLayout(rep_box)
        rg.setSpacing(10)

        rg.addWidget(QLabel("Report mois précédent (D) :"), 0, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._report_spin = self._spin()
        self._report_spin.valueChanged.connect(self._recalc_totals)
        rg.addWidget(self._report_spin, 0, 1)

        rg.addWidget(QLabel("Montants récupérés (D) :"), 1, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._recuperes_spin = self._spin()
        self._recuperes_spin.valueChanged.connect(self._recalc_totals)
        rg.addWidget(self._recuperes_spin, 1, 1)

        vl.addWidget(rep_box)

        # ── Résultat ──────────────────────────────────────────────────────
        res_box = QGroupBox("Total Droit de Consommation")
        rsg = QGridLayout(res_box)
        rsg.setSpacing(10)

        self._total_ventes_lbl = self._result_lbl()
        self._total_achats_lbl = self._result_lbl()
        self._dc_a_payer_lbl   = QLabel("0.000 D")
        self._dc_a_payer_lbl.setStyleSheet(
            "color:#dc3545;font-weight:bold;font-size:14pt;")
        self._dc_a_payer_lbl.setFrameShape(QFrame.Shape.StyledPanel)
        self._dc_a_payer_lbl.setMinimumWidth(160)

        for r, (lbl, widget) in enumerate([
            ("Total ventes DC (D) :", self._total_ventes_lbl),
            ("Total achats DC (D) :", self._total_achats_lbl),
            ("DC À PAYER (D) :",      self._dc_a_payer_lbl),
        ]):
            rsg.addWidget(QLabel(lbl), r, 0,
                          alignment=Qt.AlignmentFlag.AlignRight)
            rsg.addWidget(widget, r, 1)

        vl.addWidget(res_box)

        # ── Boutons ───────────────────────────────────────────────────────
        bar = QHBoxLayout()
        bar.addWidget(self._btn("💾 Sauvegarder", "success", self._save))
        bar.addStretch()
        vl.addLayout(bar)

    # ── Helpers ───────────────────────────────────────────────────────────────
    @staticmethod
    def _spin(dec=3, max_val=999_999_999) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setMinimum(0); s.setMaximum(max_val); s.setDecimals(dec)
        s.setValue(0.0); s.setMinimumWidth(130)
        return s

    @staticmethod
    def _result_lbl() -> QLabel:
        l = QLabel("0.000 D")
        l.setFrameShape(QFrame.Shape.StyledPanel)
        l.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        l.setMinimumWidth(130)
        return l

    @staticmethod
    def _btn(label, style, slot):
        colors = {"success":("#198754","#157347"), "primary":("#0d6efd","#0b5ed7")}
        bg, hv = colors.get(style, ("#6c757d","#5a6268"))
        b = QPushButton(label)
        b.setStyleSheet(f"QPushButton{{background:{bg};color:white;border-radius:4px;"
                        f"padding:5px 12px;}}QPushButton:hover{{background:{hv};}}")
        b.clicked.connect(slot)
        return b

    # ── Calcul ───────────────────────────────────────────────────────────────
    def _recalc_line(self, q_attr, t_attr, m_attr):
        q = self._prod_spins[q_attr].value()
        t = self._prod_taux[t_attr].value()
        m = round(q * t, 3)
        self._prod_lbls[m_attr].setText(f"{m:.3f} D")
        self._recalc_totals()

    def _recalc_totals(self):
        tv = sum(
            float(self._prod_lbls[m_attr].text().replace(" D", ""))
            for _, _, _, m_attr, _, _ in DC_PRODUCTS
        )
        ta = (self._ach_montant_spins.get("achats_locaux_montant", _NullSpin()).value() +
              self._ach_montant_spins.get("achats_importes_montant", _NullSpin()).value())
        report = self._report_spin.value()
        recup  = self._recuperes_spin.value()
        dc = round(max(0, tv - ta - report - recup), 3)
        self._total_ventes_lbl.setText(f"{round(tv, 3):.3f} D")
        self._total_achats_lbl.setText(f"{round(ta, 3):.3f} D")
        self._dc_a_payer_lbl.setText(f"{dc:.3f} D")

    # ── Chargement ────────────────────────────────────────────────────────────
    def load_data(self, declaration=None):
        """Charge les données de l'onglet depuis la base."""
        if declaration is None:
            declaration = self.get_current_declaration()
        if not declaration:
            return
        try:
            from models import DeclarationMensuelle
            from sqlalchemy.orm import joinedload
            with self._db_session() as session:
                decl = (session.query(DeclarationMensuelle)
                .options(joinedload(DeclarationMensuelle.droit_consommation))
                .filter_by(id=declaration.id).first())
                dc = decl.droit_consommation if decl else None
                self._populate(dc)
        except Exception as e:
            logger.error(f"DroitConsoTabQt.load_data: {e}")

    def _populate(self, dc):
        if not dc:
            for _, q_attr, t_attr, m_attr, _, _ in DC_PRODUCTS:
                self._prod_spins[q_attr].blockSignals(True)
                self._prod_spins[q_attr].setValue(0.0)
                self._prod_spins[q_attr].blockSignals(False)
                self._prod_taux[t_attr].blockSignals(True)
                self._prod_taux[t_attr].setValue(0.0)
                self._prod_taux[t_attr].blockSignals(False)
                self._prod_lbls[m_attr].setText("0.000 D")
            for b_attr in ("achats_locaux_base", "achats_importes_base"):
                if b_attr in self._prod_spins:
                    self._prod_spins[b_attr].blockSignals(True)
                    self._prod_spins[b_attr].setValue(0.0)
                    self._prod_spins[b_attr].blockSignals(False)
            for m_attr in ("achats_locaux_montant", "achats_importes_montant"):
                if m_attr in self._ach_montant_spins:
                    self._ach_montant_spins[m_attr].blockSignals(True)
                    self._ach_montant_spins[m_attr].setValue(0.0)
                    self._ach_montant_spins[m_attr].blockSignals(False)
            self._report_spin.blockSignals(True)
            self._report_spin.setValue(0.0)
            self._report_spin.blockSignals(False)
            self._recuperes_spin.blockSignals(True)
            self._recuperes_spin.setValue(0.0)
            self._recuperes_spin.blockSignals(False)
            self._total_ventes_lbl.setText("0.000 D")
            self._total_achats_lbl.setText("0.000 D")
            self._dc_a_payer_lbl.setText("0.000 D")
            return
        for _, q_attr, t_attr, m_attr, _, _ in DC_PRODUCTS:
            self._prod_spins[q_attr].blockSignals(True)
            self._prod_spins[q_attr].setValue(getattr(dc, q_attr, 0) or 0)
            self._prod_spins[q_attr].blockSignals(False)
            self._prod_taux[t_attr].blockSignals(True)
            self._prod_taux[t_attr].setValue(getattr(dc, t_attr, 0) or 0)
            self._prod_taux[t_attr].blockSignals(False)
            m = getattr(dc, m_attr, 0) or 0
            self._prod_lbls[m_attr].setText(f"{m:.3f} D")

        for b_attr in ("achats_locaux_base", "achats_importes_base"):
            if b_attr in self._prod_spins:
                self._prod_spins[b_attr].blockSignals(True)
                self._prod_spins[b_attr].setValue(getattr(dc, b_attr, 0) or 0)
                self._prod_spins[b_attr].blockSignals(False)
        for m_attr in ("achats_locaux_montant", "achats_importes_montant"):
            if m_attr in self._ach_montant_spins:
                self._ach_montant_spins[m_attr].blockSignals(True)
                self._ach_montant_spins[m_attr].setValue(getattr(dc, m_attr, 0) or 0)
                self._ach_montant_spins[m_attr].blockSignals(False)

        self._report_spin.blockSignals(True)
        self._report_spin.setValue(dc.report_mois_precedent or 0)
        self._report_spin.blockSignals(False)
        self._recuperes_spin.blockSignals(True)
        self._recuperes_spin.setValue(dc.montants_recuperes or 0)
        self._recuperes_spin.blockSignals(False)

        self._total_ventes_lbl.setText(f"{dc.total_ventes_dc or 0:.3f} D")
        self._total_achats_lbl.setText(f"{dc.total_achats_dc or 0:.3f} D")
        self._dc_a_payer_lbl.setText(f"{dc.dc_a_payer or 0:.3f} D")

    def save_data(self) -> bool:
        """Méthode pour la sauvegarde globale (sans popup)."""
        try:
            return self._perform_save()
        except Exception as e:
            logger.error(f"DroitConsoTabQt.save_data: {e}")
            return False

    # ── Sauvegarde ────────────────────────────────────────────────────────────
    @Slot()
    def _save(self):
        if not require_write(self):
            return
        if not self.get_current_declaration():
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        if self._perform_save():
            styled_info(self, "Succès", "Droit de consommation sauvegardé.")

    def _perform_save(self) -> bool:
        decl = self.get_current_declaration()
        if not decl:
            return False
        try:
            from models import DroitConsommation, DeclarationMensuelle, StatutDeclaration
            with self._db_session() as session:
                d = session.query(DeclarationMensuelle).filter_by(id=decl.id).first()
                if not d or d.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
                    return False
                dc = d.droit_consommation
                if dc is None:
                    dc = DroitConsommation(declaration_id=decl.id)
                    session.add(dc)
                    d.droit_consommation = dc
                for _, q_attr, t_attr, m_attr, _, _ in DC_PRODUCTS:
                    setattr(dc, q_attr, self._prod_spins[q_attr].value())
                    setattr(dc, t_attr, self._prod_taux[t_attr].value())
                    setattr(dc, m_attr, round(self._prod_spins[q_attr].value() * self._prod_taux[t_attr].value(), 3))
                ach_loc_val = self._prod_spins.get("achats_locaux_base", _NullSpin()).value()
                ach_imp_val = self._prod_spins.get("achats_importes_base", _NullSpin()).value()
                ach_loc_mt = self._ach_montant_spins.get("achats_locaux_montant", _NullSpin()).value()
                ach_imp_mt = self._ach_montant_spins.get("achats_importes_montant", _NullSpin()).value()
                dc.achats_locaux_base = ach_loc_val
                dc.achats_importes_base = ach_imp_val
                dc.achats_locaux_montant = ach_loc_mt
                dc.achats_importes_montant = ach_imp_mt
                dc.total_base_achats = round(ach_loc_val + ach_imp_val, 3)
                dc.total_montant_achats = round(ach_loc_mt + ach_imp_mt, 3)
                dc.report_mois_precedent = self._report_spin.value()
                dc.montants_recuperes    = self._recuperes_spin.value()
                try:
                    dc_val = float(self._dc_a_payer_lbl.text().replace(" D", ""))
                except ValueError:
                    dc_val = 0.0
                dc.dc_a_payer = dc_val
                dc.reste_du   = dc_val
                dc.total_dc   = dc_val
                dc.total_ventes_dc = sum(float(self._prod_lbls[m_attr].text().replace(" D", "")) for _, _, _, m_attr, _, _ in DC_PRODUCTS)
                dc.total_achats_dc = round(ach_loc_mt + ach_imp_mt, 3)
                session.flush()
                d.calculate_total()
            self.refresh_callback()
            return True
        except Exception as e:
            logger.error(f"DroitConsoTabQt._perform_save: {e}")
            raise e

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


class _NullSpin:
    """Fallback quand un spin n'existe pas."""
    def value(self):
        """Retourne la valeur numérique courante du champ (0.0 par défaut)."""
        return 0.0
