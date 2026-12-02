# -*- coding: utf-8 -*-
# tabs_qt/taxes_municipales_tab_qt.py
"""
Onglet Taxes Municipales — PySide6
Remplace définitivement taxes_municipales_tab.py (Tkinter).

Sous-onglets (sélectionnés par toggle) :
  - TCL   : Taxe sur les Établissements Commerciaux (0.2% CA TTC)
  - Hôtel : Taxe hôtelière par nuitée et catégorie
  - Licence : Droit de licence (débits + établissements spéciaux)
"""
from __future__ import annotations
from msgbox_qt import styled_critical, styled_info
import sys
import os
import logging
# Ajout du dossier parent au path pour les imports (theme_qt, models, etc.)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from contextlib import contextmanager
from typing import Callable, Optional

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QTabWidget,
    QGroupBox, QLabel, QFrame, QPushButton, QDoubleSpinBox,
    QCheckBox, QComboBox, QTableWidget, QTableWidgetItem,
    QAbstractItemView, QSpinBox
)
from PySide6.QtCore import Qt, Signal, Slot
from theme_qt import COLORS
from compat_bridge import require_write

logger = logging.getLogger(__name__)

# Taux hôteliers par catégorie (D/nuitée)
HOTEL_TAUX = {
    "hotel_5":  12.000,
    "hotel_4":  12.000,
    "hotel_3":  8.000,
    "hotel_2":  4.000,
    "hotel_1":  4.000,
    "residence": 4.000,
    "motel":    4.000,
    "auberge":  4.000,
}

HOTEL_LABELS = {
    "hotel_5":  "Hôtel 5 étoiles",
    "hotel_4":  "Hôtel 4 étoiles",
    "hotel_3":  "Hôtel 3 étoiles",
    "hotel_2":  "Hôtel 2 étoiles",
    "hotel_1":  "Hôtel 1 étoile",
    "residence": "Résidence touristique",
    "motel":    "Motel",
    "auberge":  "Auberge",
}

# Tarifs débits de boissons (D/an)
DEBIT_TARIFS = {
    "1ere_cat": ("1ère catégorie", 150.0),
    "2eme_cat": ("2ème catégorie", 100.0),
    "3eme_cat": ("3ème catégorie", 60.0),
}

LIC_COLS = [("Type", 200, Qt.AlignmentFlag.AlignLeft),
            ("Catégorie", 150, Qt.AlignmentFlag.AlignLeft),
            ("Nb", 50, Qt.AlignmentFlag.AlignCenter),
            ("Tarif (D/an)", 110, Qt.AlignmentFlag.AlignRight),
            ("Montant (D)", 110, Qt.AlignmentFlag.AlignRight)]


class TaxesMunicipalesTabQt(QWidget):
    """Widget Taxes Municipales PySide6."""

    data_changed = Signal()

    def __init__(self, db_manager, current_declaration_callback: Callable,
                 refresh_callback: Callable, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.get_current_declaration = current_declaration_callback
        self.refresh_callback = refresh_callback
        self._build_ui()

    # ── Construction ─────────────────────────────────────────────────────────
    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        # Sélection taxes applicables
        sel = QGroupBox("Taxes applicables à cet établissement")
        sl = QHBoxLayout(sel)
        sl.setContentsMargins(12, 8, 12, 8)

        self._chk_tcl     = QCheckBox("TCL (Taxe sur les Établissements Commerciaux)")
        self._chk_hotel   = QCheckBox("Taxe hôtelière")
        self._chk_licence = QCheckBox("Droit de licence")

        for chk in [self._chk_tcl, self._chk_hotel, self._chk_licence]:
            chk.setStyleSheet(
                f"QCheckBox{{spacing:8px; color:{COLORS['text_primary']};}}"
                f"QCheckBox::indicator{{width:18px;height:18px;"
                f"border:2px solid {COLORS['border']};border-radius:4px;background:white;}}"
                f"QCheckBox::indicator:checked{{background:{COLORS['primary']};"
                f"border-color:{COLORS['primary']};}}")
            sl.addWidget(chk)
        sl.addStretch()

        # TCL active par défaut (applicable à tous les établissements commerciaux)
        # Note: on ne connecte les signaux qu'après avoir créé tous les composants pour éviter le crash
        # (car toggled appellerait _update_tabs qui utilise self._tabs)
        outer.addWidget(sel)

        # Message aucune taxe
        self._empty_lbl = QLabel(
            "☝️  Cochez les taxes applicables à votre établissement ci-dessus.")
        self._empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_lbl.setStyleSheet(
            f"color:{COLORS['text_secondary']}; font-size:11pt; "
            "font-style:italic; background:transparent;")
        outer.addWidget(self._empty_lbl, stretch=1)

        # Notebook sous-onglets
        self._tabs = QTabWidget()
        self._tabs.setVisible(False)
        outer.addWidget(self._tabs, stretch=1)

        # Créer les frames une fois (réutilisées)
        self._tcl_widget     = self._build_tcl_tab()
        self._hotel_widget   = self._build_hotel_tab()
        self._licence_widget = self._build_licence_tab()

        # --- Initialisation finale ---
        # On connecte les signaux ici car tous les widgets (_tabs, etc) sont prêts
        self._chk_tcl.toggled.connect(self._update_tabs)
        self._chk_hotel.toggled.connect(self._update_tabs)
        self._chk_licence.toggled.connect(self._update_tabs)

        # On déclenche le premier rendu
        self._chk_tcl.setChecked(True)
        self._update_tabs()

    def _update_tabs(self):
        """Affiche/masque les sous-onglets selon les cases cochées."""
        nb = self._tabs
        for _ in range(nb.count()):
            nb.removeTab(0)

        has_tcl     = self._chk_tcl.isChecked()
        has_hotel   = self._chk_hotel.isChecked()
        has_licence = self._chk_licence.isChecked()

        if has_tcl:
            nb.addTab(self._tcl_widget,     "🏪  TCL")
        if has_hotel:
            nb.addTab(self._hotel_widget,   "🏨  Taxe hôtelière")
        if has_licence:
            nb.addTab(self._licence_widget, "🍺  Droit de licence")

        has_any = has_tcl or has_hotel or has_licence
        self._empty_lbl.setVisible(not has_any)
        self._tabs.setVisible(has_any)

    # ── TCL ──────────────────────────────────────────────────────────────────
    def _build_tcl_tab(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(16, 12, 16, 12)
        vl.setSpacing(12)

        info = QLabel(
            "ℹ️  La TCL est calculée sur le chiffre d'affaires brut TTC "
            "au taux de 0.2%.")
        info.setWordWrap(True)
        info.setStyleSheet(f"color:{COLORS['info']}; font-style:italic;")
        vl.addWidget(info)

        form_box = QGroupBox("Données TCL")
        gl = QGridLayout(form_box)
        gl.setSpacing(12)

        gl.addWidget(QLabel("CA local brut TTC (0,2 %) :"), 0, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._tcl_ca = self._spin(max_val=999_999_999)
        self._tcl_ca.valueChanged.connect(self._recalc_tcl)
        gl.addWidget(self._tcl_ca, 0, 1)

        gl.addWidget(QLabel("CA Export (0,1 %) :"), 1, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._tcl_ca_export = self._spin(max_val=999_999_999)
        self._tcl_ca_export.setToolTip(
            "Chiffre d'affaires réalisé à l'export / entreprises totalement exportatrices "
            "(taux réduit 0,1 % — Art. 37 Code de la Fiscalité Locale)."
        )
        self._tcl_ca_export.valueChanged.connect(self._recalc_tcl)
        gl.addWidget(self._tcl_ca_export, 1, 1)

        gl.addWidget(QLabel("Taux TCL :"), 2, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        taux_lbl = QLabel("0,200 % (Local) · 0,100 % (Export)")
        taux_lbl.setStyleSheet(f"color:{COLORS['text_secondary']};")
        gl.addWidget(taux_lbl, 2, 1)

        gl.addWidget(QLabel("Taxe due (D) :"), 3, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._tcl_due_lbl = self._result_lbl()
        gl.addWidget(self._tcl_due_lbl, 3, 1)

        gl.addWidget(QLabel("IR/IS dû (D) :"), 4, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._tcl_ir = self._spin()
        self._tcl_ir.valueChanged.connect(self._recalc_tcl)
        gl.addWidget(self._tcl_ir, 4, 1)

        gl.addWidget(QLabel("Minimum TCL (D) :"), 5, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._tcl_min = self._spin()
        self._tcl_min.valueChanged.connect(self._recalc_tcl)
        gl.addWidget(self._tcl_min, 5, 1)

        vl.addWidget(form_box)

        res_box = QGroupBox("Résultat")
        rl = QHBoxLayout(res_box)
        rl.addWidget(QLabel("TCL À PAYER :"))
        self._tcl_result_lbl = QLabel("0.000 D")
        self._tcl_result_lbl.setStyleSheet(
            f"color:{COLORS['primary']}; font-weight:700; font-size:14pt;")
        rl.addWidget(self._tcl_result_lbl)
        rl.addStretch()
        vl.addWidget(res_box)

        bar = QHBoxLayout()
        bar.addWidget(self._btn("🔄  Depuis les ventes", COLORS['info'],
                                self._recalc_tcl_from_ventes))
        bar.addWidget(self._btn("💾  Sauvegarder TCL", COLORS['success'],
                                self._save_tcl))
        bar.addStretch()
        vl.addLayout(bar)
        vl.addStretch()
        return w

    @Slot()
    def _recalc_tcl(self, auto_save: bool = True, emit_refresh: bool = True):
        ca     = self._tcl_ca.value()
        ca_exp = self._tcl_ca_export.value() if hasattr(self, "_tcl_ca_export") else 0.0
        due    = round(ca * 0.002 + ca_exp * 0.001, 3)
        self._tcl_due_lbl.setText(f"{due:.3f} D")
        restant = max(due, self._tcl_min.value())
        self._tcl_result_lbl.setText(f"{restant:.3f} D")
        if auto_save:
            if emit_refresh:
                if not hasattr(self, "_tcl_save_debouncer"):
                    from ui_components_qt import Debouncer
                    self._tcl_save_debouncer = Debouncer(
                        lambda: self._auto_save_tcl(emit_refresh=True),
                        delay_ms=350,
                        parent=self,
                    )
                self._tcl_save_debouncer.trigger()
            else:
                self._auto_save_tcl(emit_refresh=False)

    def _auto_save_tcl(self, emit_refresh: bool = True):
        """Sauvegarde immédiatement la TCL en base pour synchronisation instantanée du récapitulatif."""
        decl = self.get_current_declaration()
        if not decl:
            return
        try:
            from models import TaxesMunicipales, DeclarationMensuelle
            ca = self._tcl_ca.value()
            ca_exp = self._tcl_ca_export.value() if hasattr(self, "_tcl_ca_export") else 0.0
            ir = self._tcl_ir.value()
            min_ = self._tcl_min.value()
            due = round(ca * 0.002 + ca_exp * 0.001, 3)
            reste = round(max(due, min_), 3)

            changed = False
            with self._db_session() as session:
                d = session.query(DeclarationMensuelle).filter_by(id=decl.id).first()
                if not d:
                    return
                tm = d.taxes_municipales
                if not tm:
                    tm = TaxesMunicipales(declaration_id=decl.id)
                    session.add(tm)
                    changed = True

                if (
                    abs((tm.tcl_base or 0.0) - ca) > 0.0005
                    or abs((getattr(tm, "tcl_ca_export", 0.0) or 0.0) - ca_exp) > 0.0005
                    or abs((tm.tcl_restant_du or 0.0) - reste) > 0.0005
                    or abs((tm.tcl_ir_is_du or 0.0) - ir) > 0.0005
                    or abs((tm.tcl_minimum or 0.0) - min_) > 0.0005
                ):
                    changed = True

                if not changed:
                    return

                tm.tcl_base = ca
                tm.tcl_ca_export = ca_exp
                tm.tcl_taux = 0.002
                tm.tcl_taxe_due = due
                tm.tcl_ir_is_du = ir
                tm.tcl_minimum = min_
                tm.tcl_restant_du = reste
                tm.calculate_totals()
                d.calculate_total()

            if emit_refresh and changed and callable(self.refresh_callback):
                self.refresh_callback()
        except Exception as e:
            logger.debug(f"_auto_save_tcl error: {e}")

    @Slot()
    def _recalc_tcl_from_ventes(self, silent=False):
        decl = self.get_current_declaration()
        if not decl:
            return
        try:
            from models import FactureVente
            total_local = 0.0
            total_export = 0.0
            with self._db_session() as session:
                ventes = session.query(FactureVente).filter_by(declaration_id=decl.id).all()
                for f in ventes:
                    sign = -1.0 if getattr(f, 'type_facture', 'Normal') == 'Avoir' else 1.0
                    tv = (getattr(f, 'type_vente', 'normale') or 'normale').strip().lower()
                    if tv == 'export':
                        # Vente export hors taxe -> CA Export (TCL 0,1 %)
                        v_exp = float(getattr(f, 'ventes_export', 0.0) or 0.0) + float(getattr(f, 'base_vente_sp', 0.0) or 0.0)
                        if v_exp <= 0.0:
                            v_exp = float(getattr(f, 'total_ht', 0.0) or getattr(f, 'total_ttc', 0.0) or 0.0)
                        total_export += sign * abs(v_exp)
                    else:
                        total_local += sign * abs(float(f.total_ttc or 0.0))

            total_local = round(max(0.0, total_local), 3)
            total_export = round(max(0.0, total_export), 3)
            self._tcl_ca.blockSignals(True)
            self._tcl_ca.setValue(total_local)
            self._tcl_ca.blockSignals(False)
            if hasattr(self, "_tcl_ca_export"):
                self._tcl_ca_export.blockSignals(True)
                self._tcl_ca_export.setValue(total_export)
                self._tcl_ca_export.blockSignals(False)
            # En mode silent (appelé depuis load_data), ne pas émettre refresh_callback
            # pour éviter une boucle infinie declaration_loaded -> load_data -> data_refreshed
            self._recalc_tcl(auto_save=True, emit_refresh=not silent)

            if not silent:
                styled_info(
                    self, "✅",
                    f"CA recalculé depuis {decl.mois:02d}/{decl.annee} :\n"
                    f"• CA Local (0,2 %) : {total_local:,.3f} D TTC\n"
                    f"• CA Export (0,1 %) : {total_export:,.3f} D HT"
                )
        except Exception as e:
            if not silent:
                styled_critical(self, "Erreur", str(e))
            else:
                logger.error(f"TaxesMunicipalesTabQt._recalc_tcl_from_ventes (silent): {e}")

    def _build_hotel_tab(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(16, 12, 16, 12)
        vl.setSpacing(12)

        info = QLabel(
            "ℹ️  La taxe hôtelière est due par nuitée selon la catégorie "
            "de l'établissement.")
        info.setWordWrap(True)
        info.setStyleSheet(f"color:{COLORS['info']}; font-style:italic;")
        vl.addWidget(info)

        form_box = QGroupBox("Saisie des nuitées")
        gl = QGridLayout(form_box)
        gl.setSpacing(12)

        # Catégorie
        gl.addWidget(QLabel("Catégorie :"), 0, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._hotel_cat = QComboBox()
        for k, lbl in HOTEL_LABELS.items():
            self._hotel_cat.addItem(lbl, userData=k)
        self._hotel_cat.currentIndexChanged.connect(self._on_hotel_cat_change)
        gl.addWidget(self._hotel_cat, 0, 1)

        # Nuitées
        gl.addWidget(QLabel("Nombre de nuitées :"), 1, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._hotel_nuitees = self._spin(dec=0, max_val=999999)
        self._hotel_nuitees.valueChanged.connect(self._recalc_hotel)
        gl.addWidget(self._hotel_nuitees, 1, 1)

        # Taux
        gl.addWidget(QLabel("Taux (D/nuitée) :"), 2, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._hotel_taux_lbl = QLabel("12.000 D")
        self._hotel_taux_lbl.setStyleSheet(
            f"color:{COLORS['text_secondary']};")
        gl.addWidget(self._hotel_taux_lbl, 2, 1)

        # Options
        self._hotel_haute_saison = QCheckBox(
            "Période haute saison (majoration 50%)")
        self._hotel_haute_saison.toggled.connect(self._recalc_hotel)
        gl.addWidget(self._hotel_haute_saison, 3, 0, 1, 2)

        self._hotel_exonere = QCheckBox("Établissement exonéré")
        self._hotel_exonere.toggled.connect(self._recalc_hotel)
        gl.addWidget(self._hotel_exonere, 4, 0, 1, 2)

        # Montant
        gl.addWidget(QLabel("Montant calculé (D) :"), 5, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._hotel_montant_lbl = QLabel("0.000 D")
        self._hotel_montant_lbl.setStyleSheet(
            f"color:{COLORS['primary']}; font-weight:700; font-size:13pt;")
        gl.addWidget(self._hotel_montant_lbl, 5, 1)

        vl.addWidget(form_box)

        bar = QHBoxLayout()
        bar.addWidget(self._btn("🔄  Réinitialiser", COLORS['warning'],
                                self._reset_hotel))
        bar.addWidget(self._btn("💾  Sauvegarder taxe hôtelière",
                                COLORS['success'], self._save_hotel))
        bar.addStretch()
        vl.addLayout(bar)
        vl.addStretch()
        return w

    @Slot()
    def _on_hotel_cat_change(self):
        key  = self._hotel_cat.currentData()
        taux = HOTEL_TAUX.get(key, 2.0)
        self._hotel_taux_lbl.setText(f"{taux:.3f} D")
        self._recalc_hotel()

    @Slot()
    def _recalc_hotel(self):
        if self._hotel_exonere.isChecked():
            self._hotel_montant_lbl.setText("0.000 D  (exonéré)")
            return
        key    = self._hotel_cat.currentData()
        taux   = HOTEL_TAUX.get(key, 2.0)
        if self._hotel_haute_saison.isChecked():
            taux *= 1.5
        nuit   = self._hotel_nuitees.value()
        montant = round(nuit * taux, 3)
        self._hotel_montant_lbl.setText(f"{montant:.3f} D")

    @Slot()
    def _reset_hotel(self):
        self._hotel_nuitees.setValue(0)
        self._hotel_haute_saison.setChecked(False)
        self._hotel_exonere.setChecked(False)
        self._hotel_cat.setCurrentIndex(0)

    def _build_licence_tab(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(16, 12, 16, 12)
        vl.setSpacing(12)

        info = QLabel(
            "ℹ️  Le droit de licence est dû par les débits de boissons "
            "et établissements similaires.")
        info.setWordWrap(True)
        info.setStyleSheet(f"color:{COLORS['info']}; font-style:italic;")
        vl.addWidget(info)

        # Saisie rapide
        saisie_box = QGroupBox("Ajouter un établissement")
        sg = QGridLayout(saisie_box)
        sg.setSpacing(10)

        sg.addWidget(QLabel("Type :"), 0, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._lic_type = QComboBox()
        self._lic_type.addItem("Débit de boissons", userData="debit")
        self._lic_type.addItem("Établissement spécial", userData="special")
        sg.addWidget(self._lic_type, 0, 1)

        sg.addWidget(QLabel("Catégorie :"), 1, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._lic_cat = QComboBox()
        for k, (lbl, _) in DEBIT_TARIFS.items():
            self._lic_cat.addItem(lbl, userData=k)
        self._lic_cat.currentIndexChanged.connect(self._on_lic_cat_change)
        sg.addWidget(self._lic_cat, 1, 1)

        sg.addWidget(QLabel("Nb établissements :"), 2, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._lic_nb = QSpinBox()
        self._lic_nb.setMinimum(1); self._lic_nb.setMaximum(999)
        self._lic_nb.setValue(1)
        sg.addWidget(self._lic_nb, 2, 1)

        sg.addWidget(QLabel("Tarif (D/an) :"), 3, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._lic_tarif_lbl = QLabel(f"{list(DEBIT_TARIFS.values())[0][1]:.3f} D")
        sg.addWidget(self._lic_tarif_lbl, 3, 1)

        btn_add = self._btn("➕  Ajouter", COLORS['primary'], self._add_licence)
        sg.addWidget(btn_add, 4, 0, 1, 2)
        vl.addWidget(saisie_box)

        # Liste
        list_box = QGroupBox("Établissements saisis")
        ll = QVBoxLayout(list_box)
        self._lic_table = QTableWidget(0, len(LIC_COLS))
        self._lic_table.setHorizontalHeaderLabels([c[0] for c in LIC_COLS])
        self._lic_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        self._lic_table.setAlternatingRowColors(True)
        self._lic_table.verticalHeader().setVisible(False)
        self._lic_table.horizontalHeader().setStretchLastSection(True)
        for i, (_, w_, _) in enumerate(LIC_COLS):
            self._lic_table.setColumnWidth(i, w_)
        ll.addWidget(self._lic_table)

        lic_bar = QHBoxLayout()
        lic_bar.addWidget(self._btn("🗑  Supprimer", COLORS['error'],
                                    self._del_licence))
        lic_bar.addWidget(self._btn("🗑  Tout effacer", COLORS['warning'],
                                    self._clear_licence))
        lic_bar.addStretch()
        ll.addLayout(lic_bar)
        vl.addWidget(list_box, stretch=1)

        # Total + save
        tot_bar = QHBoxLayout()
        tot_bar.addWidget(QLabel("TOTAL LICENCE :"))
        self._lic_total_lbl = QLabel("0.000 D")
        self._lic_total_lbl.setStyleSheet(
            f"color:{COLORS['primary']}; font-weight:700; font-size:13pt;")
        tot_bar.addWidget(self._lic_total_lbl)
        tot_bar.addStretch()
        tot_bar.addWidget(self._btn("💾  Sauvegarder", COLORS['success'],
                                    self._save_licence))
        vl.addLayout(tot_bar)
        return w

    def _on_lic_cat_change(self):
        k = self._lic_cat.currentData()
        _, tarif = DEBIT_TARIFS.get(k, ("", 0))
        self._lic_tarif_lbl.setText(f"{tarif:.3f} D")

    @Slot()
    def _add_licence(self):
        type_val = self._lic_type.currentText()
        cat_key  = self._lic_cat.currentData()
        cat_lbl, tarif = DEBIT_TARIFS.get(cat_key, ("", 0))
        nb      = self._lic_nb.value()
        montant = round(nb * tarif, 3)

        t = self._lic_table
        r = t.rowCount(); t.insertRow(r)
        R = Qt.AlignmentFlag.AlignRight
        C = Qt.AlignmentFlag.AlignCenter
        L = Qt.AlignmentFlag.AlignLeft
        for c, (v, align) in enumerate([
            (type_val, L), (cat_lbl, L),
            (str(nb), C), (f"{tarif:.3f}", R), (f"{montant:.3f}", R)
        ]):
            item = QTableWidgetItem(v)
            item.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            t.setItem(r, c, item)
        self._update_lic_total()

    def save_data(self) -> bool:
        """Méthode pour la sauvegarde globale (sans popup)."""
        try:
            return self._perform_save_all()
        except Exception as e:
            logger.error(f"TaxesMunicipalesTabQt.save_data: {e}")
            return False

    def _perform_save_all(self) -> bool:
        decl = self.get_current_declaration()
        if not decl:
            return False
        try:
            import json
            from models import TaxesMunicipales, DeclarationMensuelle
            
            # --- Préparation des données ---
            # TCL
            tcl_ca     = self._tcl_ca.value()
            tcl_ca_exp = self._tcl_ca_export.value() if hasattr(self, "_tcl_ca_export") else 0.0
            tcl_ir     = self._tcl_ir.value()
            tcl_min_   = self._tcl_min.value()
            tcl_due    = round(tcl_ca * 0.002 + tcl_ca_exp * 0.001, 3)
            tcl_reste  = round(max(tcl_due, tcl_min_), 3)

            # Hôtel
            h_key  = self._hotel_cat.currentData()
            h_taux = HOTEL_TAUX.get(h_key, 2.0)
            if self._hotel_haute_saison.isChecked():
                h_taux *= 1.5
            h_nuit    = self._hotel_nuitees.value()
            h_montant = 0 if self._hotel_exonere.isChecked() else round(h_nuit * h_taux, 3)

            # Licence
            lic_total = 0.0
            lic_rows = []
            for r in range(self._lic_table.rowCount()):
                try:
                    it0 = self._lic_table.item(r, 0)
                    it1 = self._lic_table.item(r, 1)
                    it2 = self._lic_table.item(r, 2)
                    it3 = self._lic_table.item(r, 3)
                    it4 = self._lic_table.item(r, 4)
                    if it4:
                        m = float(it4.text())
                        lic_total += m
                        lic_rows.append({
                            "type":    it0.text() if it0 else "",
                            "cat":     it1.text() if it1 else "",
                            "nb":      it2.text() if it2 else "",
                            "tarif":   it3.text() if it3 else "",
                            "montant": f"{m:.3f}",
                        })
                except Exception: pass

            # --- Sauvegarde ---
            with self._db_session() as session:
                d = session.query(DeclarationMensuelle).filter_by(id=decl.id).first()
                if not d: return False
                tm = d.taxes_municipales
                if not tm:
                    tm = TaxesMunicipales(declaration_id=decl.id)
                    session.add(tm)
                
                # TCL
                tm.tcl_base      = tcl_ca
                tm.tcl_ca_export = tcl_ca_exp
                tm.tcl_taux      = 0.002
                tm.tcl_taxe_due  = tcl_due
                tm.tcl_ir_is_du  = tcl_ir
                tm.tcl_minimum   = tcl_min_
                tm.tcl_restant_du = tcl_reste
                
                # Hôtel
                tm.hotel_base_nuitees  = h_nuit
                tm.hotel_taux          = h_taux
                tm.hotel_montant       = h_montant
                tm.hotel_categorie     = h_key
                tm.hotel_haute_saison  = self._hotel_haute_saison.isChecked()
                tm.hotel_exonere       = self._hotel_exonere.isChecked()
                
                # Licence
                tm.licence_montant = round(lic_total, 3)
                tm.licence_details = json.dumps(lic_rows, ensure_ascii=False)
                
                tm.calculate_totals()
                from models import DeclarationMensuelle
                dm = session.query(DeclarationMensuelle).filter_by(id=decl.id).first()
                if dm:
                    dm.calculate_total()
                
            
            self.refresh_callback()
            return True
        except Exception as e:
            logger.error(f"TaxesMunicipalesTabQt._perform_save_all: {e}")
            raise e

    @Slot()
    def _save_tcl(self):
        if not require_write(self):
            return
        if self._perform_save_all():
            styled_info(self, "✅", "TCL sauvegardé.")

    @Slot()
    def _save_hotel(self):
        if not require_write(self):
            return
        if self._perform_save_all():
            styled_info(self, "✅", "Taxe hôtelière sauvegardée.")

    @Slot()
    def _save_licence(self):
        if not require_write(self):
            return
        if self._perform_save_all():
            styled_info(self, "✅", "Droit de licence sauvegardé.")

    @Slot()
    def _del_licence(self):
        row = self._lic_table.currentRow()
        if row >= 0:
            self._lic_table.removeRow(row)
            self._update_lic_total()

    @Slot()
    def _clear_licence(self):
        self._lic_table.setRowCount(0)
        self._update_lic_total()

    def _update_lic_total(self):
        total = 0.0
        for r in range(self._lic_table.rowCount()):
            try:
                it4 = self._lic_table.item(r, 4)
                if it4:
                    m = float(it4.text())
                    total += m
            except (ValueError, AttributeError):
                pass
        self._lic_total_lbl.setText(f"{total:.3f} D")

    # ── Chargement ────────────────────────────────────────────────────────────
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
                        .options(
                            joinedload(DeclarationMensuelle.taxes_municipales),
                            selectinload(DeclarationMensuelle.factures_vente))
                        .filter_by(id=declaration.id).first())
                if decl:
                    self._populate(decl)

            # ✅ Toujours recalculer la TCL depuis les factures de vente (automatique)
            self._recalc_tcl_from_ventes(silent=True)

        except Exception as e:
            logger.error(f"TaxesMunicipalesTabQt.load_data: {e}")

    def _populate(self, decl):
        tm = decl.taxes_municipales
        if not tm:
            return

        tax_str = decl.tax_selection or ""
        selected_taxes = set(tax_str.split(","))

        has_hotel   = 'hotel' in selected_taxes or (tm.hotel_montant or 0) > 0
        has_licence = 'licence' in selected_taxes or (tm.licence_montant or 0) > 0

        self._chk_tcl.blockSignals(True)
        self._chk_hotel.blockSignals(True)
        self._chk_licence.blockSignals(True)
        self._chk_tcl.setChecked(True)
        self._chk_hotel.setChecked(has_hotel)
        self._chk_licence.setChecked(has_licence)
        self._chk_tcl.blockSignals(False)
        self._chk_hotel.blockSignals(False)
        self._chk_licence.blockSignals(False)
        self._update_tabs()

        # TCL — charger les valeurs sauvegardées (le CA sera recalculé dans load_data)
        self._tcl_ca.blockSignals(True)
        self._tcl_ca.setValue(tm.tcl_base or 0)
        self._tcl_ca.blockSignals(False)
        if hasattr(self, "_tcl_ca_export"):
            self._tcl_ca_export.blockSignals(True)
            self._tcl_ca_export.setValue(float(getattr(tm, "tcl_ca_export", 0.0) or 0.0))
            self._tcl_ca_export.blockSignals(False)
        self._tcl_ir.setValue(tm.tcl_ir_is_du or 0)
        self._tcl_min.setValue(tm.tcl_minimum or 0)
        self._recalc_tcl()

        # Hôtel
        if tm.hotel_categorie:
            idx = self._hotel_cat.findData(tm.hotel_categorie)
            if idx >= 0:
                self._hotel_cat.setCurrentIndex(idx)
        self._hotel_nuitees.setValue(int(tm.hotel_base_nuitees or 0))
        self._hotel_haute_saison.setChecked(bool(tm.hotel_haute_saison))
        self._hotel_exonere.setChecked(bool(tm.hotel_exonere))
        self._recalc_hotel()

        # Licence
        if tm.licence_details:
            try:
                import json
                rows = json.loads(tm.licence_details)
                self._lic_table.setRowCount(0)
                for rd in rows:
                    r = self._lic_table.rowCount()
                    self._lic_table.insertRow(r)
                    R = Qt.AlignmentFlag.AlignRight
                    C = Qt.AlignmentFlag.AlignCenter
                    L = Qt.AlignmentFlag.AlignLeft
                    for c, (v, align) in enumerate([
                        (rd.get("type", ""),    L),
                        (rd.get("cat", ""),     L),
                        (rd.get("nb", "1"),     C),
                        (rd.get("tarif", "0"),  R),
                        (rd.get("montant", "0"), R),
                    ]):
                        item = QTableWidgetItem(v)
                        item.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                        self._lic_table.setItem(r, c, item)
                self._update_lic_total()
            except Exception as e:
                logger.warning(f"_load_licence: {e}")

    # ── Helpers ───────────────────────────────────────────────────────────────
    @staticmethod
    def _spin(dec=3, max_val=999_999_999) -> QDoubleSpinBox:
        from ui_components_qt import MoneySpinBox
        s = MoneySpinBox(min_val=0.0, max_val=float(max_val), decimals=dec)
        s.setValue(0.0)
        s.setMinimumWidth(155)
        return s

    @staticmethod
    def _result_lbl() -> QLabel:
        l = QLabel("0.000 D")
        l.setFrameShape(QFrame.Shape.StyledPanel)
        l.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        l.setMinimumWidth(150)
        return l

    @staticmethod
    def _btn(label, color, slot) -> QPushButton:
        b = QPushButton(label)
        b.setStyleSheet(f"""
            QPushButton{{background:{color};color:white;border:none;
                border-radius:6px;padding:6px 14px;font-weight:600;}}
            QPushButton:hover{{background:{color}DD;}}
        """)
        b.clicked.connect(slot)
        return b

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
