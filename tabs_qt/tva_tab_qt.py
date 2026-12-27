# -*- coding: utf-8 -*-
# pyright: reportAssignmentType=false, reportAttributeAccessIssue=false
# tabs_qt/tva_tab_qt.py
"""
Onglet TVA — PySide6
Remplace la TVATab Tkinter.

Sous-onglets :
  1. TVA Collectée   — bases/TVA par taux depuis les factures de vente
  2. TVA Déductible  — ventilation par type d'achat
  3. Calcul & Report — formule, report, TVA à payer
"""

from __future__ import annotations
from msgbox_qt import styled_critical, styled_warning, styled_info
import sys
import os
import logging
# Ajout du dossier parent au path pour les imports (theme_qt, models, etc.)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from contextlib import contextmanager
from typing import Optional, Callable, Any

from PySide6.QtWidgets import (
    QWidget, QTabWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QGroupBox, QLabel, QFrame, QPushButton, QDoubleSpinBox
)
from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QFont
from compat_bridge import require_write, is_guest_user
from theme_qt import COLORS

logger = logging.getLogger(__name__)

# Taux collectée
TVA_COLLECTEE_RATES = [
    ("7%",    "ca_taux_7_base",    "ca_taux_7_tva",    0.07),
    ("13%",   "ca_taux_13_base",   "ca_taux_13_tva",   0.13),
    ("19%",   "ca_taux_19_base",   "ca_taux_19_tva",   0.19),
    ("Autres","ca_taux_autre_base","ca_taux_autre_tva", None),
]

# Catégories déductible
TVA_DEDUCTIBLE_CATS = [
    ("Immobilisations",      "achats_immobilisations_tva",      "immobilisations"),
    ("Équipements locaux",   "achats_equipements_locaux_tva",   "equipements_locaux"),
    ("Équipements importés", "achats_equipements_importes_tva", "equipements_importes"),
    ("Autres achats locaux", "achats_autres_locaux_tva",        "autres_locaux"),
    ("Autres achats importés","achats_autres_importes_tva",     "autres_importes"),
]


class TVATabQt(QWidget):
    """
    Widget TVA — à enregistrer via :
        main_win.set_tab_widget("TVA", TVATabQt(db_manager, ...))
    """

    data_changed = Signal()

    def __init__(
        self,
        db_manager,
        current_declaration_callback: Callable,
        refresh_callback: Callable,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self.get_current_declaration = current_declaration_callback
        self.refresh_callback = refresh_callback

        self._build_ui()

    # ── Construction ─────────────────────────────────────────────────────────
    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        # Bannière d'alerte TVA créditrice (Sprint 1 — #8)
        self._credit_banner = QLabel("")
        self._credit_banner.setWordWrap(True)
        self._apply_banner_theme()
        self._credit_banner.setVisible(False)
        layout.addWidget(self._credit_banner)

        self._tabs = QTabWidget()
        layout.addWidget(self._tabs)

        from i18n import tr
        self._tabs.addTab(self._build_collectee_tab(),  tr("📈 TVA Collectée"))
        self._tabs.addTab(self._build_deductible_tab(), tr("📉 TVA Déductible"))
        self._tabs.addTab(self._build_calcul_tab(),     tr("🧮 Calcul & Report").replace("&", "&&"))

    def _apply_banner_theme(self) -> None:
        from theme_qt import COLORS
        if hasattr(self, "_credit_banner"):
            self._credit_banner.setStyleSheet(
                f"background-color: {COLORS['warning_light']}; color: {COLORS['warning']}; "
                f"border: 1px solid {COLORS['warning']};"
                "border-radius: 6px; padding: 8px 12px; font-weight: 600; font-size: 9.5pt;"
                "margin: 6px 8px 2px 8px;"
            )

    def refresh_theme(self) -> None:
        self._apply_banner_theme()

    # ── Onglet Collectée ─────────────────────────────────────────────────────
    def _build_collectee_tab(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(16, 12, 16, 12)
        vl.setSpacing(12)

        info = QLabel("ℹ️ Calculée automatiquement depuis les factures de vente. "
                      "Modifiable manuellement si aucune facture n'est saisie.")
        info.setWordWrap(True)
        info.setStyleSheet(f"color:{COLORS['primary']}; font-style:italic;")
        vl.addWidget(info)

        # Tableau bases/TVA par taux
        box = QGroupBox("TVA Collectée par taux")
        gl = QGridLayout(box)
        gl.setSpacing(10)

        for c, (h, align) in enumerate([
            ("Taux", Qt.AlignmentFlag.AlignRight),
            ("Base HT (D)", Qt.AlignmentFlag.AlignRight),
            ("TVA Collectée (D)", Qt.AlignmentFlag.AlignRight),
        ]):
            lbl = QLabel(h)
            lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            lbl.setAlignment(align)
            gl.addWidget(lbl, 0, c)

        self._collectee_spins = {}   # base_attr -> QDoubleSpinBox
        self._collectee_tva_lbls = {}  # tva_attr -> QLabel

        for r, (rate_lbl, base_attr, tva_attr, rate) in enumerate(TVA_COLLECTEE_RATES, 1):
            gl.addWidget(QLabel(rate_lbl), r, 0,
                         alignment=Qt.AlignmentFlag.AlignRight)
            spin = self._make_spin(readonly=False)
            spin.valueChanged.connect(lambda v, ba=base_attr, ta=tva_attr, rt=rate:
                                      self._on_base_changed(ba, ta, rt))
            self._collectee_spins[base_attr] = spin
            gl.addWidget(spin, r, 1)

            tva_lbl = self._result_lbl()
            self._collectee_tva_lbls[tva_attr] = tva_lbl
            gl.addWidget(tva_lbl, r, 2)

        gl.setColumnMinimumWidth(0, 90)
        gl.setColumnMinimumWidth(1, 160)
        gl.setColumnMinimumWidth(2, 160)
        gl.setColumnStretch(3, 1)
        vl.addWidget(box)

        # Total collectée
        tot_box = QGroupBox("Total TVA Collectée")
        tl = QHBoxLayout(tot_box)
        tl.addWidget(QLabel("Total :"))
        self._total_collectee_lbl = QLabel("0,000 D")
        self._total_collectee_lbl.setStyleSheet(
            f"color:{COLORS['primary']}; font-weight:bold; font-size:13pt;")
        tl.addWidget(self._total_collectee_lbl)
        tl.addStretch()
        vl.addWidget(tot_box)

        # Barre d'actions
        act_c = QHBoxLayout()
        btn = self._btn("🔄 Recalculer depuis les factures de vente",
                        "primary", self._recalc_from_factures)
        act_c.addWidget(btn)
        act_c.addStretch()
        vl.addLayout(act_c)
        vl.addStretch()

        return w

    # ── Onglet Déductible ─────────────────────────────────────────────────────
    def _build_deductible_tab(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(16, 12, 16, 12)
        vl.setSpacing(12)

        info = QLabel("ℹ️ Calculée automatiquement depuis les factures d'achat "
                      "selon leur type.")
        info.setWordWrap(True)
        info.setStyleSheet(f"color:{COLORS['primary']}; font-style:italic;")
        vl.addWidget(info)

        box = QGroupBox("TVA Déductible par catégorie d'achat")
        gl = QGridLayout(box)
        gl.setSpacing(10)

        for c, (h, align) in enumerate([
            ("Catégorie", Qt.AlignmentFlag.AlignRight),
            ("TVA Déductible (D)", Qt.AlignmentFlag.AlignRight),
        ]):
            lbl = QLabel(h)
            lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            lbl.setAlignment(align)
            gl.addWidget(lbl, 0, c)

        self._deductible_lbls = {}   # tva_attr -> QLabel

        for r, (cat_lbl, tva_attr, _type) in enumerate(TVA_DEDUCTIBLE_CATS, 1):
            gl.addWidget(QLabel(cat_lbl), r, 0,
                         alignment=Qt.AlignmentFlag.AlignRight)
            lbl = self._result_lbl()
            self._deductible_lbls[tva_attr] = lbl
            gl.addWidget(lbl, r, 1)

        gl.setColumnMinimumWidth(0, 220)
        gl.setColumnMinimumWidth(1, 160)
        gl.setColumnStretch(2, 1)
        vl.addWidget(box)

        # Total déductible
        tot_box = QGroupBox("Total TVA Déductible")
        tl = QHBoxLayout(tot_box)
        tl.addWidget(QLabel("Total :"))
        self._total_deductible_lbl = QLabel("0,000 D")
        self._total_deductible_lbl.setStyleSheet(
            f"color:{COLORS['success']}; font-weight:bold; font-size:13pt;")
        tl.addWidget(self._total_deductible_lbl)
        tl.addStretch()
        vl.addWidget(tot_box)

        act_d = QHBoxLayout()
        btn = self._btn("🔄 Recalculer depuis les factures d'achat",
                        "primary", self._recalc_from_factures)
        act_d.addWidget(btn)
        act_d.addStretch()
        vl.addLayout(act_d)
        vl.addStretch()

        return w

    # ── Onglet Calcul & Report ────────────────────────────────────────────────
    def _build_calcul_tab(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(16, 12, 16, 12)
        vl.setSpacing(12)

        info = QLabel("ℹ️ Synthèse mensuelle : TVA à payer = TVA Collectée − TVA Déductible − Report du mois précédent.")
        info.setWordWrap(True)
        info.setStyleSheet(f"color:{COLORS['primary']}; font-style:italic;")
        vl.addWidget(info)

        # Formule
        formula_box = QGroupBox("Formule de calcul")
        fl = QGridLayout(formula_box)
        fl.setSpacing(10)

        def _make_val_lbl(bold: bool = False) -> QLabel:
            lbl = QLabel("0,000 D")
            lbl.setFrameShape(QFrame.Shape.StyledPanel)
            lbl.setAlignment(Qt.AlignmentFlag.AlignRight |
                              Qt.AlignmentFlag.AlignVCenter)
            lbl.setMinimumWidth(160)
            if bold:
                lbl.setStyleSheet(
                    f"color:{COLORS['primary']}; font-weight:bold; font-size:12pt;")
            return lbl

        self._formula_collectee_lbl = _make_val_lbl(False)
        self._formula_deductible_lbl = _make_val_lbl(False)
        self._formula_report_lbl = _make_val_lbl(False)
        self._formula_a_payer_lbl = _make_val_lbl(True)

        rows_data = [
            ("TVA Collectée :",          self._formula_collectee_lbl,  False),
            ("TVA Déductible :",         self._formula_deductible_lbl, False),
            ("Report mois précédent :",  self._formula_report_lbl,     False),
            ("= TVA à payer :",          self._formula_a_payer_lbl,    True),
        ]
        for r, (label, val_lbl, bold) in enumerate(rows_data):
            lbl = QLabel(label)
            if bold:
                lbl.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
            fl.addWidget(lbl, r, 0, alignment=Qt.AlignmentFlag.AlignRight)
            fl.addWidget(val_lbl, r, 1)

        fl.setColumnMinimumWidth(0, 220)
        fl.setColumnMinimumWidth(1, 160)
        fl.setColumnStretch(2, 1)
        vl.addWidget(formula_box)

        # Résultats clés
        res_box = QGroupBox("Résultats")
        rl = QGridLayout(res_box)
        rl.setSpacing(10)

        self._tva_a_payer_lbl    = self._big_result_lbl("primary")
        self._nouveau_report_lbl = self._big_result_lbl("success")

        rl.addWidget(QLabel("TVA À PAYER :"), 0, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        rl.addWidget(self._tva_a_payer_lbl, 0, 1)
        rl.addWidget(QLabel("Report sur mois suivant :"), 1, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        rl.addWidget(self._nouveau_report_lbl, 1, 1)

        rl.setColumnMinimumWidth(0, 220)
        rl.setColumnMinimumWidth(1, 160)
        rl.setColumnStretch(2, 1)
        vl.addWidget(res_box)

        # Report manuel (saisie)
        report_box = QGroupBox("Report mois précédent (saisie manuelle)")
        rml = QHBoxLayout(report_box)
        rml.setSpacing(10)
        rml.addWidget(QLabel("Montant report :"))
        self._report_spin = self._make_spin(readonly=False, allow_negative=False)
        self._report_spin.setFixedWidth(160)
        self._report_spin.valueChanged.connect(self._update_calcul)
        rml.addWidget(self._report_spin)
        btn_save_report = self._btn("💾 Appliquer", "primary", self._save_report)
        rml.addWidget(btn_save_report)
        rml.addStretch()
        vl.addWidget(report_box)

        # Barre d'actions unifiée
        act_calc = QHBoxLayout()
        act_calc.setSpacing(10)
        btn_all = self._btn("🔄 Recalculer toute la TVA depuis les factures",
                            "primary", self._recalc_from_factures)
        btn_save = self._btn("💾 Enregistrer la TVA", "success", self._save_tva)
        act_calc.addWidget(btn_all)
        act_calc.addWidget(btn_save)
        act_calc.addStretch()
        vl.addLayout(act_calc)

        vl.addStretch()
        return w

    # ── Helpers UI ───────────────────────────────────────────────────────────
    @staticmethod
    def _make_spin(readonly: bool = True, allow_negative: bool = True) -> QDoubleSpinBox:
        from ui_components_qt import MoneySpinBox
        min_v = -999_999_999.0 if allow_negative else 0.0
        s = MoneySpinBox(min_val=min_v, max_val=999_999_999.0, decimals=3)
        s.setValue(0.0)
        s.setMinimumWidth(155)
        if readonly:
            s.setReadOnly(True)
            s.setStyleSheet("background:#f8f9fa; color:#495057;")
        return s

    @staticmethod
    def _result_lbl() -> QLabel:
        lbl = QLabel("0,000 D")
        lbl.setFrameShape(QFrame.Shape.StyledPanel)
        lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lbl.setMinimumWidth(160)
        return lbl

    @staticmethod
    def _big_result_lbl(color: str = "primary") -> QLabel:
        lbl = QLabel("0,000 D")
        lbl.setFrameShape(QFrame.Shape.StyledPanel)
        lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lbl.setMinimumWidth(160)
        color_map = {
            "danger":  COLORS.get("danger", "#DC2626"),
            "success": COLORS.get("success", "#059669"),
            "primary": COLORS.get("primary", "#2563EB"),
        }
        c = color_map.get(color, COLORS.get("primary", "#2563EB"))
        lbl.setStyleSheet(f"color:{c}; font-weight:bold; font-size:14pt;")
        return lbl

    @staticmethod
    def _btn(label: str, style: str, slot: Callable) -> QPushButton:
        colors = {
            "primary": ("#0d6efd", "#0b5ed7"),
            "success": ("#198754", "#157347"),
            "danger":  ("#dc3545", "#b02a37"),
            "warning": ("#ffc107", "#e0a800"),
        }
        bg, hv = colors.get(style, ("#6c757d", "#5a6268"))
        tc = "#212529" if style == "warning" else "white"
        b = QPushButton(label)
        b.setStyleSheet(
            f"QPushButton{{background:{bg};color:{tc};border-radius:4px;padding:5px 12px;}}"
            f"QPushButton:hover{{background:{hv};}}"
        )
        b.clicked.connect(slot)
        return b

    # ── Chargement ───────────────────────────────────────────────────────────
    def load_data(self, declaration=None):
        """Charge les données de l'onglet depuis la base."""
        if declaration is None:
            declaration = self.get_current_declaration()
        if not declaration:
            return
        try:
            from models import DeclarationMensuelle
            from sqlalchemy.orm import joinedload, selectinload
            with self._db_session() as session:
                decl = (session.query(DeclarationMensuelle)
                        .options(joinedload(DeclarationMensuelle.tva),
                                 selectinload(DeclarationMensuelle.factures_vente),
                                 selectinload(DeclarationMensuelle.factures_achat))
                        .filter_by(id=declaration.id).first())
                if not decl:
                    return
                self._populate(decl)
        except Exception as e:
            logger.error(f"TVATabQt.load_data: {e}")

    def _populate(self, decl):
        tva = decl.tva

        # ── Collectée ──────────────────────────────────────────────────────
        total_collectee = 0.0
        from ui_components_qt import format_tnd
        for _, base_attr, tva_attr, rate in TVA_COLLECTEE_RATES:
            b = getattr(tva, base_attr, 0) or 0 if tva else 0
            t = getattr(tva, tva_attr, 0) or 0 if tva else 0
            spin = self._collectee_spins[base_attr]
            spin.blockSignals(True)
            spin.setValue(b)
            spin.blockSignals(False)
            self._collectee_tva_lbls[tva_attr].setText(format_tnd(t))
            total_collectee += t
        self._total_collectee_lbl.setText(format_tnd(total_collectee))

        # ── Déductible ─────────────────────────────────────────────────────
        total_deductible = 0.0
        for _, tva_attr, _ in TVA_DEDUCTIBLE_CATS:
            v = getattr(tva, tva_attr, 0) or 0 if tva else 0
            self._deductible_lbls[tva_attr].setText(format_tnd(v))
            total_deductible += v
        self._total_deductible_lbl.setText(format_tnd(total_deductible))

        # ── Calcul ─────────────────────────────────────────────────────────
        report   = getattr(tva, 'report_mois_precedent', 0) or 0 if tva else 0
        a_payer  = getattr(tva, 'tva_a_payer', 0) or 0 if tva else 0
        n_report = getattr(tva, 'montant_restituable', 0) or 0 if tva else 0

        self._report_spin.blockSignals(True)
        self._report_spin.setValue(report)
        self._report_spin.blockSignals(False)

        self._formula_collectee_lbl.setText(format_tnd(total_collectee))
        self._formula_deductible_lbl.setText(format_tnd(total_deductible))
        self._formula_report_lbl.setText(format_tnd(report))
        self._formula_a_payer_lbl.setText(format_tnd(a_payer))
        self._tva_a_payer_lbl.setText(format_tnd(a_payer))
        self._nouveau_report_lbl.setText(format_tnd(n_report))
        self._update_credit_alert(n_report, a_payer)

    # ── Calcul en temps réel ─────────────────────────────────────────────────
    def _on_base_changed(self, base_attr: str, tva_attr: str, rate):
        """Recalcule la TVA d'une ligne quand la base change manuellement."""
        from ui_components_qt import format_tnd
        b = self._collectee_spins[base_attr].value()
        if rate is not None:
            t = round(b * rate, 3)
            self._collectee_tva_lbls[tva_attr].setText(format_tnd(t))
        self._update_calcul()

    def _update_calcul(self):
        """Recalcule TVA à payer / report depuis les valeurs affichées."""
        from ui_components_qt import format_tnd, to_decimal
        # Collectée (lit les montants TVA affichés pour préserver la TVA sur FODEC des industries)
        total_c = 0.0
        for _, base_attr, tva_attr, _rate in TVA_COLLECTEE_RATES:
            t = float(to_decimal(self._collectee_tva_lbls[tva_attr].text().replace(" DT", "").replace(" D", "").strip()))
            total_c += t
        self._total_collectee_lbl.setText(format_tnd(total_c))

        # Déductible
        total_d = 0.0
        for _, tva_attr, _ in TVA_DEDUCTIBLE_CATS:
            total_d += float(to_decimal(self._deductible_lbls[tva_attr].text().replace(" D", "")))
        self._total_deductible_lbl.setText(format_tnd(total_d))

        report = self._report_spin.value()
        base   = total_d + report

        if total_c > base:
            a_payer  = round(total_c - base, 3)
            n_report = 0.0
        else:
            a_payer  = 0.0
            n_report = round(base - total_c, 3)

        self._formula_collectee_lbl.setText(format_tnd(total_c))
        self._formula_deductible_lbl.setText(format_tnd(total_d))
        self._formula_report_lbl.setText(format_tnd(report))
        self._formula_a_payer_lbl.setText(format_tnd(a_payer))
        self._tva_a_payer_lbl.setText(format_tnd(a_payer))
        self._nouveau_report_lbl.setText(format_tnd(n_report))
        self._update_credit_alert(n_report, a_payer)

    def _update_credit_alert(self, n_report: float, a_payer: float):
        """Affiche/masque la bannière d'alerte TVA créditrice (Sprint 1 — #8)."""
        from ui_components_qt import format_tnd
        if not hasattr(self, '_credit_banner'):
            return
        if n_report > 0.0005 and a_payer <= 0.0005:
            self._credit_banner.setText(
                f"⚠️ Crédit de TVA détecté : {format_tnd(n_report)} à reporter sur le mois suivant."
            )
            self._credit_banner.setVisible(True)
            if hasattr(self, '_tabs') and self._tabs.count() >= 3:
                self._tabs.setTabText(2, f"🧮 Calcul && Report (Crédit : {format_tnd(n_report)})")
        else:
            self._credit_banner.setVisible(False)
            if hasattr(self, '_tabs') and self._tabs.count() >= 3:
                self._tabs.setTabText(2, "🧮 Calcul && Report")

    # ── Recalcul depuis les factures ─────────────────────────────────────────
    @Slot()
    def _recalc_from_factures(self, silent: bool = False):
        if is_guest_user():
            if not silent:
                require_write(self)  # message uniquement pour un clic explicite
            return  # ⚠️ appel automatique (chargement déclaration) : on ignore sans bloquer l'UI
        decl = self.get_current_declaration()
        if not decl:
            if not silent:
                styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        try:
            from models import (FactureAchat, FactureVente, TVA,
                                DeclarationMensuelle, AutresTaxesCA, StatutDeclaration)
            if getattr(decl, "statut", None) in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
                return
            with self._db_session() as session:
                decl_check = session.query(DeclarationMensuelle).filter_by(id=decl.id).first()
                if decl_check and decl_check.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
                    return
                factures_v = session.query(FactureVente).filter_by(
                    declaration_id=decl.id).all()
                factures_a = session.query(FactureAchat).filter_by(
                    declaration_id=decl.id).all()

                # Collectée — avoirs soustraits (signe -1 si type_facture='Avoir')
                def _sign_v(f):
                    return -1 if getattr(f, 'type_facture', 'Normal') == 'Avoir' else 1

                c7   = sum(_sign_v(f) * abs(f.base_7   or 0) for f in factures_v)
                t7   = sum(_sign_v(f) * abs(f.tva_7    or 0) for f in factures_v)
                c13  = sum(_sign_v(f) * abs(f.base_13  or 0) for f in factures_v)
                t13  = sum(_sign_v(f) * abs(f.tva_13   or 0) for f in factures_v)
                c19  = sum(_sign_v(f) * abs(f.base_19  or 0) for f in factures_v)
                t19  = sum(_sign_v(f) * abs(f.tva_19   or 0) for f in factures_v)
                caut = (sum(_sign_v(f) * abs(f.base_7_5  or 0) for f in factures_v) +
                        sum(_sign_v(f) * abs(f.base_15   or 0) for f in factures_v) +
                        sum(_sign_v(f) * abs(f.base_22_5 or 0) for f in factures_v))
                taut = (sum(_sign_v(f) * abs(f.tva_7_5   or 0) for f in factures_v) +
                        sum(_sign_v(f) * abs(f.tva_15    or 0) for f in factures_v) +
                        sum(_sign_v(f) * abs(f.tva_22_5  or 0) for f in factures_v))
                total_c = round(t7 + t13 + t19 + taut, 3)

                # Déductible — avoirs soustraits
                def _sign_a(f):
                    return -1 if getattr(f, 'type_facture', 'Normal') == 'Avoir' else 1

                def _tva_ded(fa) -> float:
                    """TVA déductible d'une facture achat (exclusion des taux non déductibles)."""
                    s = _sign_a(fa)
                    total = 0.0
                    if not getattr(fa, 'tva_7_non_ded',  False): total += abs(fa.tva_7  or 0)
                    if not getattr(fa, 'tva_13_non_ded', False): total += abs(fa.tva_13 or 0)
                    if not getattr(fa, 'tva_19_non_ded', False): total += abs(fa.tva_19 or 0)
                    return s * total

                def _base_ded(fa) -> float:
                    """Base HT déductible d'une facture achat (exclusion des taux non déductibles)."""
                    s = _sign_a(fa)
                    total = 0.0
                    if not getattr(fa, 'tva_7_non_ded',  False): total += abs(fa.base_7  or 0)
                    if not getattr(fa, 'tva_13_non_ded', False): total += abs(fa.base_13 or 0)
                    if not getattr(fa, 'tva_19_non_ded', False): total += abs(fa.base_19 or 0)
                    return s * total

                _KNOWN_OTHER_TYPES = {
                    'immobilisations', 'equipements_locaux',
                    'equipements_importes', 'autres_importes',
                }

                def _is_autres_locaux(fa) -> bool:
                    ta = (getattr(fa, 'type_achat', None) or '').strip()
                    return ta in ('autres_locaux', 'frais_generaux', 'Normal', '') or ta not in _KNOWN_OTHER_TYPES

                def _ded(type_achat):
                    return sum(_tva_ded(f) for f in factures_a if f.type_achat == type_achat)

                def _bded(type_achat):
                    return sum(_base_ded(f) for f in factures_a if f.type_achat == type_achat)

                d_immo  = _ded('immobilisations')
                d_eq_lo = _ded('equipements_locaux')
                d_eq_im = _ded('equipements_importes')
                d_au_lo = sum(_tva_ded(f) for f in factures_a if _is_autres_locaux(f))
                d_au_im = _ded('autres_importes')
                total_d = round(d_immo + d_eq_lo + d_eq_im + d_au_lo + d_au_im, 3)

                b_immo  = round(_bded('immobilisations'), 3)
                b_eq_lo = round(_bded('equipements_locaux'), 3)
                b_eq_im = round(_bded('equipements_importes'), 3)
                b_au_lo = round(sum(_base_ded(f) for f in factures_a if _is_autres_locaux(f)), 3)
                b_au_im = round(_bded('autres_importes'), 3)

                # Bases HT et TVA non déductibles (pour info. complémentaire page 6)
                total_base_nd = round(sum(
                    _sign_a(fa) * (
                        abs(fa.base_7  or 0) * getattr(fa, 'tva_7_non_ded',  False) +
                        abs(fa.base_13 or 0) * getattr(fa, 'tva_13_non_ded', False) +
                        abs(fa.base_19 or 0) * getattr(fa, 'tva_19_non_ded', False)
                    ) for fa in factures_a
                ), 3)
                total_tva_nd = round(sum(
                    _sign_a(fa) * (
                        abs(fa.tva_7  or 0) * getattr(fa, 'tva_7_non_ded',  False) +
                        abs(fa.tva_13 or 0) * getattr(fa, 'tva_13_non_ded', False) +
                        abs(fa.tva_19 or 0) * getattr(fa, 'tva_19_non_ded', False)
                    ) for fa in factures_a
                ), 3)

                # Achats exonérés (is_exonere=True) + Achats en suspension (is_suspension=True)
                total_exoneres = round(sum(
                    _sign_a(f) * abs(f.base_0 or 0)
                    for f in factures_a
                    if getattr(f, 'is_exonere', False)
                ), 3)
                total_suspension = round(sum(
                    _sign_a(f) * abs(f.base_0 or 0)
                    for f in factures_a
                    if getattr(f, 'is_suspension', False)
                ), 3)
                total_non_assujetti = round(sum(
                    _sign_a(f) * abs(f.base_0 or 0)
                    for f in factures_a
                    if getattr(f, 'is_non_assujetti', True)
                    and not getattr(f, 'is_exonere', False)
                    and not getattr(f, 'is_suspension', False)
                ), 3)

                # Report précédent (choisir la déclaration active M-1 si une rectificative existe)
                report = 0.0
                decl_obj = session.query(DeclarationMensuelle).filter_by(
                    id=decl.id).first()
                if decl_obj:
                    from utils_fiscal import active_declarations_for_year
                    m_prec = 12 if decl_obj.mois == 1 else decl_obj.mois - 1
                    y_prec = decl_obj.annee - 1 if decl_obj.mois == 1 else decl_obj.annee
                    active_prec = active_declarations_for_year(session, decl_obj.societe_id, y_prec, max_mois=m_prec)
                    prec_id = next((did for did, m_v in active_prec.items() if m_v == m_prec), None)
                    prec = (
                        session.query(DeclarationMensuelle).filter_by(id=prec_id).first()
                        if prec_id is not None else None
                    )
                    if prec and prec.tva:
                        report = float(prec.tva.montant_restituable or 0.0)
                    elif decl_obj.tva is not None:
                        report = float(getattr(decl_obj.tva, "report_mois_precedent", 0.0) or 0.0)

                base_ded = total_d + report
                if total_c > base_ded:
                    a_payer  = round(total_c - base_ded, 3)
                    n_report = 0.0
                else:
                    a_payer  = 0.0
                    n_report = round(base_ded - total_c, 3)

                # FODEC (Code 1) — avoirs soustraits (activité industrielle ou factures comportant du FODEC)
                is_industrie = False
                if decl_obj and decl_obj.societe and decl_obj.societe.type_activite:
                    is_industrie = "industr" in decl_obj.societe.type_activite.strip().lower()
                has_fodec_in_factures = any(abs(float(f.fodec or 0.0)) > 0.0 for f in factures_v)

                fodec_base = 0.0
                fodec_total = 0.0

                if is_industrie or has_fodec_in_factures:
                    def _base_fodec_v(f):
                        bf = abs(f.base_fodec or 0.0)
                        if bf > 0.0:
                            return bf
                        if abs(f.fodec or 0.0) > 0.0:
                            ht = abs(f.total_ht or 0.0)
                            if ht > 0.0:
                                return ht
                            b_tva = (abs(f.base_7 or 0) + abs(f.base_13 or 0) + abs(f.base_19 or 0) +
                                     abs(f.base_7_5 or 0) + abs(f.base_15 or 0) + abs(f.base_22_5 or 0))
                            return max(0.0, b_tva - abs(f.fodec or 0.0))
                        return 0.0
                    fodec_base = sum(_sign_v(f) * _base_fodec_v(f) for f in factures_v)
                    fodec_total = sum(_sign_v(f) * abs(f.fodec or 0) for f in factures_v)

                fodec_tax = session.query(AutresTaxesCA).filter_by(
                    declaration_id=decl.id, code=1).first()

                if fodec_total > 0:
                    if not fodec_tax:
                        from constants import CODES_AUTRES_TAXES
                        intitule_fodec = CODES_AUTRES_TAXES.get(1, ("FODEC", 0.01, "%"))[0]
                        fodec_tax = AutresTaxesCA(
                            declaration_id=decl.id,
                            code=1,
                            intitule=intitule_fodec,
                            unite="%"
                        )
                        session.add(fodec_tax)
                    fodec_tax.base = round(fodec_base, 3)
                    fodec_tax.taux = 0.01
                    fodec_tax.montant = round(fodec_total, 3)
                elif fodec_tax:
                    fodec_tax.base = 0.0
                    fodec_tax.montant = 0.0

                # Persistance
                tva: Any = decl_obj.tva if decl_obj else None
                if tva is None:
                    tva = TVA(declaration_id=decl.id)
                    session.add(tva)
                    if decl_obj is not None:
                        decl_obj.tva = tva

                tva.ca_taux_7_base  = c7;  tva.ca_taux_7_tva  = t7
                tva.ca_taux_13_base = c13; tva.ca_taux_13_tva = t13
                tva.ca_taux_19_base = c19; tva.ca_taux_19_tva = t19
                tva.ca_taux_autre_base = caut; tva.ca_taux_autre_tva = taut
                tva.achats_immobilisations_base     = b_immo
                tva.achats_equipements_locaux_base  = b_eq_lo
                tva.achats_equipements_importes_base = b_eq_im
                tva.achats_autres_locaux_base       = b_au_lo
                tva.achats_autres_importes_base     = b_au_im
                tva.achats_immobilisations_tva      = d_immo
                tva.achats_equipements_locaux_tva   = d_eq_lo
                tva.achats_equipements_importes_tva = d_eq_im
                tva.achats_autres_locaux_tva        = d_au_lo
                tva.achats_autres_importes_tva      = d_au_im
                tva.total_tva_collectee  = total_c
                tva.total_tva_deductible = total_d
                tva.achats_exoneres_base = total_exoneres
                tva.achats_suspension_base    = total_suspension
                tva.achats_non_assujetti_base = total_non_assujetti
                tva.base_non_deductible_total = total_base_nd
                tva.tva_non_deductible_total  = total_tva_nd

                # Ventes spéciales — TVA calculée mais NON collectée
                def _vsp(type_v):
                    b_tot = 0.0
                    t_tot = 0.0
                    for fv in factures_v:
                        s_v = _sign_v(fv)
                        tv = (getattr(fv, 'type_vente', 'normale') or 'normale').strip().lower()
                        b_sp = abs(float(getattr(fv, 'base_vente_sp', 0) or 0))
                        t_sp = abs(float(getattr(fv, 'tva_vente_sp', 0) or 0))
                        if tv == type_v and (b_sp > 0.0 or t_sp > 0.0):
                            b_tot += s_v * b_sp
                            t_tot += s_v * t_sp
                        if type_v == 'export' and tv == 'export':
                            b_exp = abs(float(getattr(fv, 'ventes_export', 0) or 0))
                            if b_exp > 0.0:
                                b_tot += s_v * b_exp
                        elif type_v == 'suspension' and tv == 'suspension':
                            b_susp = abs(float(getattr(fv, 'ventes_suspens', 0) or 0))
                            if b_susp > 0.0:
                                b_tot += s_v * b_susp
                    return (round(b_tot, 3), round(t_tot, 3))
                tva.ventes_export_base,     tva.ventes_export_tva     = _vsp('export')
                tva.ventes_quai_base,       tva.ventes_quai_tva       = _vsp('quai')
                tva.ventes_suspension_base, tva.ventes_suspension_tva = _vsp('suspension')

                tva.report_mois_precedent = report
                tva.tva_a_payer          = a_payer
                tva.reste_a_payer        = a_payer
                tva.montant_restituable  = n_report

                # Flush pour que decl_obj voie tva et fodec_tax fraîchement créés avant calculate_total()
                session.flush()
                if decl_obj is not None:
                    session.expire(decl_obj, ["autres_taxes_ca"])
                    decl_obj.calculate_total()

            self.load_data()
            if not silent:
                self.refresh_callback()
            
            if not silent:
                msg_txt = (
                    f"TVA recalculée :\n"
                    f"  Collectée  : {total_c:.3f} D\n"
                    f"  Déductible : {total_d:.3f} D\n"
                    f"  À payer    : {a_payer:.3f} D\n"
                    f"  Report     : {n_report:.3f} D"
                )
                if fodec_total > 0:
                    msg_txt += f"\n\nFODEC (Code 1) automatique : {fodec_total:.3f} D"
                
                styled_info(self, "Succès", msg_txt)
        except Exception as e:
            logger.error(f"_recalc_from_factures: {e}")
            styled_critical(self, "Erreur", str(e))

    # ── Sauvegarde report ────────────────────────────────────────────────────
    @Slot()
    def _save_report(self):
        self._update_calcul()
        self._save_tva()

    def save_data(self) -> bool:
        """Méthode pour la sauvegarde globale (sans popup)."""
        try:
            return self._perform_save()
        except Exception as e:
            logger.error(f"TVATabQt.save_data: {e}")
            return False

    # ── Sauvegarde TVA ───────────────────────────────────────────────────────
    @Slot()
    def _save_tva(self):
        if not require_write(self):
            return
        if not self.get_current_declaration():
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        if self._perform_save():
            styled_info(self, "Succès", "TVA sauvegardée avec succès.")

    def _perform_save(self) -> bool:
        decl = self.get_current_declaration()
        if not decl:
            return False
        try:
            from models import TVA, DeclarationMensuelle, StatutDeclaration
            from ui_components_qt import to_decimal

            def _parse(lbl: QLabel) -> float:
                try:
                    txt = lbl.text().replace(" DT", "").replace(" D", "").strip()
                    return float(to_decimal(txt))
                except Exception:
                    return 0.0

            with self._db_session() as session:
                decl_obj = session.query(DeclarationMensuelle).filter_by(
                    id=decl.id).first()
                if not decl_obj:
                    return False
                if decl_obj.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
                    return False
                tva: Any = decl_obj.tva
                if tva is None:
                    tva = TVA(declaration_id=decl.id)
                    session.add(tva)
                    decl_obj.tva = tva

                for _, base_attr, tva_attr, _rate in TVA_COLLECTEE_RATES:
                    setattr(tva, base_attr, self._collectee_spins[base_attr].value())
                    setattr(tva, tva_attr, _parse(self._collectee_tva_lbls[tva_attr]))

                for _, tva_attr, _ in TVA_DEDUCTIBLE_CATS:
                    setattr(tva, tva_attr, _parse(self._deductible_lbls[tva_attr]))

                tva.report_mois_precedent = self._report_spin.value()
                tva.tva_a_payer     = _parse(self._tva_a_payer_lbl)
                tva.reste_a_payer   = tva.tva_a_payer
                tva.montant_restituable = _parse(self._nouveau_report_lbl)
                tva.total_tva_collectee  = _parse(self._total_collectee_lbl)
                tva.total_tva_deductible = _parse(self._total_deductible_lbl)
                session.flush()
                decl_obj.calculate_total()
            
            self.refresh_callback()
            return True
        except Exception as e:
            logger.error(f"TVATabQt._perform_save: {e}")
            raise e

    # ── DB session ───────────────────────────────────────────────────────────
    @contextmanager
    def _db_session(self):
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
