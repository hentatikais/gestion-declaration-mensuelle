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
from typing import Any, Callable, Optional

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QTabWidget,
    QGroupBox, QLabel, QFrame, QPushButton, QDoubleSpinBox,
    QCheckBox, QComboBox, QTableWidget, QTableWidgetItem,
    QAbstractItemView, QSpinBox, QScrollArea, QHeaderView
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

from tunisia_municipalities import (
    GOUVERNORATS_TUNISIE,
    MUNICIPALITES_PAR_GOUVERNORAT,
    MUNICIPALITES_TUNISIE,
    configure_gouvernorat_municipalite_combos,
    lookup_municipalite_info,
    parse_tcl_repartition_json,
    compute_tcl_repartition,
)

TCL_REP_COLS = [
    ("Étab.",                  102, Qt.AlignmentFlag.AlignCenter),
    ("Code",                    60, Qt.AlignmentFlag.AlignCenter),
    ("Gouvernorat",            110, Qt.AlignmentFlag.AlignLeft),
    ("Municipalité / Commune", 190, Qt.AlignmentFlag.AlignLeft),
    ("CA Local 0,2% (D)",      140, Qt.AlignmentFlag.AlignRight),
    ("CA Export 0,1% (D)",     125, Qt.AlignmentFlag.AlignRight),
    ("Part (%)",                80, Qt.AlignmentFlag.AlignRight),
    ("Quote-part TCL (D)",     125, Qt.AlignmentFlag.AlignRight),
]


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
        self.refresh_theme()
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

    def refresh_theme(self) -> None:
        from theme_qt import COLORS
        for chk in (getattr(self, "_chk_tcl", None), getattr(self, "_chk_hotel", None), getattr(self, "_chk_licence", None)):
            if chk is not None:
                chk.setStyleSheet(
                    f"QCheckBox{{spacing:8px; color:{COLORS['text_primary']};}}"
                    f"QCheckBox::indicator{{width:18px;height:18px;"
                    f"border:2px solid {COLORS['border']};border-radius:4px;background:{COLORS['surface']};}}"
                    f"QCheckBox::indicator:checked{{background:{COLORS['primary']};"
                    f"border-color:{COLORS['primary']};}}")
        if hasattr(self, "_empty_lbl"):
            self._empty_lbl.setStyleSheet(
                f"color:{COLORS['text_secondary']}; font-size:11pt; "
                "font-style:italic; background:transparent;")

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
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(12, 8, 12, 8)
        vl.setSpacing(8)

        form_box = QGroupBox("Données TCL (0,2 % Local · 0,1 % Export)")
        gl = QGridLayout(form_box)
        gl.setContentsMargins(10, 8, 10, 8)
        gl.setHorizontalSpacing(14)
        gl.setVerticalSpacing(6)

        gl.addWidget(QLabel("CA local brut TTC (0,2 %) :"), 0, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._tcl_ca = self._spin(max_val=999_999_999)
        self._tcl_ca.valueChanged.connect(self._recalc_tcl)
        gl.addWidget(self._tcl_ca, 0, 1)

        gl.addWidget(QLabel("CA Export (0,1 %) :"), 0, 2,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._tcl_ca_export = self._spin(max_val=999_999_999)
        self._tcl_ca_export.setToolTip(
            "Chiffre d'affaires réalisé à l'export / entreprises totalement exportatrices "
            "(taux réduit 0,1 % — Art. 37 Code de la Fiscalité Locale)."
        )
        self._tcl_ca_export.valueChanged.connect(self._recalc_tcl)
        gl.addWidget(self._tcl_ca_export, 0, 3)

        gl.addWidget(QLabel("IR/IS dû (D) :"), 1, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._tcl_ir = self._spin()
        self._tcl_ir.valueChanged.connect(self._recalc_tcl)
        gl.addWidget(self._tcl_ir, 1, 1)

        gl.addWidget(QLabel("Minimum TCL (D) :"), 1, 2,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._tcl_min = self._spin()
        self._tcl_min.valueChanged.connect(self._recalc_tcl)
        gl.addWidget(self._tcl_min, 1, 3)

        gl.addWidget(QLabel("Taxe due (D) :"), 2, 0,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._tcl_due_lbl = self._result_lbl()
        gl.addWidget(self._tcl_due_lbl, 2, 1)

        gl.addWidget(QLabel("<b>TCL À PAYER :</b>"), 2, 2,
                     alignment=Qt.AlignmentFlag.AlignRight)
        self._tcl_result_lbl = QLabel("0.000 D")
        self._tcl_result_lbl.setStyleSheet(
            f"color:{COLORS['primary']}; font-weight:700; font-size:13pt; padding:2px 6px;")
        gl.addWidget(self._tcl_result_lbl, 2, 3)

        gl.setColumnStretch(1, 1)
        gl.setColumnStretch(3, 1)
        vl.addWidget(form_box)

        # ── Défalcation du CA / Superficie sur plusieurs municipalités (Page 11) ──
        self._updating_tcl_rep = False
        self._tcl_rep_methode = "ca"
        rep_box = QGroupBox("🏛️  Défalcation de la TCL par municipalité (Page 11 — Art. 37 et 38 CFL)")
        rep_vl = QVBoxLayout(rep_box)
        rep_vl.setContentsMargins(10, 8, 10, 8)
        rep_vl.setSpacing(6)

        # Sélecteur de méthode (Section 2 : CA vs Section 1 : Superficie m²)
        meth_bar = QHBoxLayout()
        meth_bar.addWidget(QLabel("<b>Méthode de répartition :</b>"))
        self._tcl_methode_combo = QComboBox()
        self._tcl_methode_combo.addItem("📊 Par Chiffre d'affaires (Section 2 — Local 0,2% / Export 0,1%)", "ca")
        self._tcl_methode_combo.addItem("📐 Par Superficie couverte m² (Section 1 — Établissements sans CA séparé)", "superficie")
        self._tcl_methode_combo.currentIndexChanged.connect(self._on_tcl_methode_changed)
        meth_bar.addWidget(self._tcl_methode_combo, stretch=1)
        rep_vl.addLayout(meth_bar)

        self._tcl_rep_info = QLabel(
            "Répartissez le chiffre d'affaires (local 0,2 % et export 0,1 %) entre les municipalités concernées : "
            "la quote-part TCL de chaque commune est calculée au prorata exact (Section 2 — Page 11)."
        )
        self._tcl_rep_info.setWordWrap(True)
        self._tcl_rep_info.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:9pt;")
        rep_vl.addWidget(self._tcl_rep_info)

        add_bar = QHBoxLayout()
        add_bar.addWidget(QLabel("Gouvernorat :"))
        self._tcl_gouv_combo = QComboBox()
        self._tcl_gouv_combo.setMinimumWidth(145)
        add_bar.addWidget(self._tcl_gouv_combo)

        add_bar.addWidget(QLabel("Municipalité :"))
        self._tcl_mun_combo = QComboBox()
        self._tcl_mun_combo.setMinimumWidth(175)
        configure_gouvernorat_municipalite_combos(self._tcl_gouv_combo, self._tcl_mun_combo)
        add_bar.addWidget(self._tcl_mun_combo, stretch=1)

        self._tcl_mun_val1_lbl = QLabel("CA Local (D) :")
        add_bar.addWidget(self._tcl_mun_val1_lbl)
        self._tcl_mun_ca = self._spin(max_val=999_999_999)
        self._tcl_mun_ca.setMinimumWidth(120)
        add_bar.addWidget(self._tcl_mun_ca)

        self._tcl_mun_val2_lbl = QLabel("Export (D) :")
        add_bar.addWidget(self._tcl_mun_val2_lbl)
        self._tcl_mun_ca_exp = self._spin(max_val=999_999_999)
        self._tcl_mun_ca_exp.setMinimumWidth(110)
        add_bar.addWidget(self._tcl_mun_ca_exp)

        self._btn_tcl_reste = self._btn(
            "⚖️  Solde", COLORS['secondary'] if 'secondary' in COLORS else COLORS['info'],
            self._fill_tcl_mun_reste
        )
        self._btn_tcl_reste.setToolTip("Remplir automatiquement le chiffre d'affaires restant (local et export)")
        add_bar.addWidget(self._btn_tcl_reste)

        add_bar.addWidget(self._btn("➕  Ajouter", COLORS['primary'], self._add_tcl_mun))
        rep_vl.addLayout(add_bar)

        self._tcl_rep_table = QTableWidget(0, len(TCL_REP_COLS))
        self._tcl_rep_table.setHorizontalHeaderLabels([c[0] for c in TCL_REP_COLS])
        self._tcl_rep_table.setAlternatingRowColors(True)
        self._tcl_rep_table.verticalHeader().setVisible(False)
        self._tcl_rep_table.setMinimumHeight(110)
        self._tcl_rep_table.setMaximumHeight(190)
        hdr = self._tcl_rep_table.horizontalHeader()
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        for i in range(len(TCL_REP_COLS)):
            if i != 3:
                self._tcl_rep_table.setColumnWidth(i, TCL_REP_COLS[i][1])
        self._tcl_rep_table.itemChanged.connect(self._on_tcl_rep_item_changed)
        rep_vl.addWidget(self._tcl_rep_table)

        rep_actions = QHBoxLayout()
        btn_prin = self._btn("⭐  Définir principal", "#0F766E", self._set_tcl_mun_principal)
        btn_prin.setToolTip("Définir la ligne sélectionnée comme établissement principal (code 0 — Page 11)")
        rep_actions.addWidget(btn_prin)
        rep_actions.addWidget(self._btn("🗑  Supprimer", COLORS['error'], self._del_tcl_mun))
        rep_actions.addWidget(self._btn("🗑  Tout effacer", COLORS['warning'], self._clear_tcl_mun))
        btn_def = self._btn("📋  Modèle fiscal", COLORS['primary'], self._apply_fiscal_default_rep)
        btn_def.setToolTip(
            "Appliquer la clé de répartition configurée dans Paramétrage fiscal → Défalcation TCL"
        )
        rep_actions.addWidget(btn_def)
        self._btn_apply_ca = self._btn("📥  Appliquer somme au CA local/export", COLORS['info'], self._apply_rep_total_to_ca)
        self._btn_apply_ca.setToolTip("Remplace les CA local et export par la somme des CA répartis par municipalité")
        rep_actions.addWidget(self._btn_apply_ca)
        rep_actions.addStretch()
        rep_vl.addLayout(rep_actions)

        self._tcl_rep_status_lbl = QLabel("Aucune défalcation saisie (établissement unique).")
        self._tcl_rep_status_lbl.setWordWrap(True)
        self._tcl_rep_status_lbl.setStyleSheet(
            f"color:{COLORS['text_secondary']}; font-weight:600; padding:4px 6px;")
        rep_vl.addWidget(self._tcl_rep_status_lbl)

        vl.addWidget(rep_box)

        bar = QHBoxLayout()
        bar.addWidget(self._btn("🔄  Depuis les ventes", COLORS['info'],
                                self._recalc_tcl_from_ventes))
        bar.addWidget(self._btn("💾  Sauvegarder TCL", COLORS['success'],
                                self._save_tcl))
        bar.addStretch()
        vl.addLayout(bar)
        vl.addStretch()

        scroll.setWidget(w)
        return scroll

    # ── Défalcation TCL par municipalité (CA & Superficie) ───────────────────
    def _current_tcl_methode(self) -> str:
        if hasattr(self, "_tcl_methode_combo"):
            return str(self._tcl_methode_combo.currentData() or "ca")
        return getattr(self, "_tcl_rep_methode", "ca")

    def _set_tcl_methode_ui(self, methode: str, trigger_recalc: bool = False) -> None:
        m = "superficie" if (methode or "ca").strip().lower() in ("superficie", "surface", "m2") else "ca"
        self._tcl_rep_methode = m
        if hasattr(self, "_tcl_methode_combo"):
            self._tcl_methode_combo.blockSignals(True)
            idx = self._tcl_methode_combo.findData(m)
            if idx >= 0:
                self._tcl_methode_combo.setCurrentIndex(idx)
            self._tcl_methode_combo.blockSignals(False)

        is_surf = (m == "superficie")
        if hasattr(self, "_tcl_rep_info"):
            if is_surf:
                self._tcl_rep_info.setText(
                    "Répartissez la TCL au prorata de la superficie couverte (m²) de chaque établissement "
                    "(Section 1 — Page 11 : مناب الجماعة = المعلوم × مساحة الفرع / المساحة الجملية)."
                )
            else:
                self._tcl_rep_info.setText(
                    "Répartissez le chiffre d'affaires (local 0,2 % et export 0,1 %) entre les municipalités concernées : "
                    "la quote-part TCL de chaque commune est calculée au prorata exact (Section 2 — Page 11)."
                )
        if hasattr(self, "_tcl_mun_val1_lbl"):
            self._tcl_mun_val1_lbl.setText("Superficie (m²) :" if is_surf else "CA Local (D) :")
        if hasattr(self, "_tcl_mun_ca"):
            self._tcl_mun_ca.setDecimals(2 if is_surf else 3)
        if hasattr(self, "_tcl_mun_val2_lbl"):
            self._tcl_mun_val2_lbl.setVisible(not is_surf)
        if hasattr(self, "_tcl_mun_ca_exp"):
            self._tcl_mun_ca_exp.setVisible(not is_surf)
        if hasattr(self, "_btn_tcl_reste"):
            self._btn_tcl_reste.setVisible(not is_surf)
        if hasattr(self, "_btn_apply_ca"):
            self._btn_apply_ca.setVisible(not is_surf)
        if hasattr(self, "_tcl_rep_table"):
            self._tcl_rep_table.setHorizontalHeaderLabels([
                "Étab.",
                "Code",
                "Gouvernorat",
                "Municipalité / Commune",
                "Superficie (m²)" if is_surf else "CA Local 0,2% (D)",
                "CA Export 0,1% (D)",
                "Part (%)",
                "Quote-part TCL (D)",
            ])
            self._tcl_rep_table.setColumnHidden(5, is_surf)
        if trigger_recalc:
            self._recalc_tcl_repartition(trigger_save=True)

    @Slot(int)
    def _on_tcl_methode_changed(self, _idx: int) -> None:
        m = self._current_tcl_methode()
        self._set_tcl_methode_ui(m, trigger_recalc=True)

    def _get_tcl_rep_rows(self) -> list[dict]:
        """Lit les lignes depuis le tableau de défalcation (CA local/export ou Superficie m²)."""
        rows: list[dict] = []
        if not hasattr(self, "_tcl_rep_table"):
            return rows
        is_surf = (self._current_tcl_methode() == "superficie")
        for r in range(self._tcl_rep_table.rowCount()):
            it_e = self._tcl_rep_table.item(r, 0)
            it_code = self._tcl_rep_table.item(r, 1)
            it_gouv = self._tcl_rep_table.item(r, 2)
            it_m = self._tcl_rep_table.item(r, 3)
            it_v1 = self._tcl_rep_table.item(r, 4)
            it_v2 = self._tcl_rep_table.item(r, 5)
            is_p = bool(it_e.data(Qt.ItemDataRole.UserRole)) if it_e else (r == 0)
            mun = (it_m.text() if it_m else "").strip()
            info = lookup_municipalite_info(mun)
            code_m = (it_code.text() if it_code else "").strip() or info["code_municipalite"]
            gouv_m = (it_gouv.text() if it_gouv else "").strip() or info["gouvernorat"]
            try:
                v1 = max(0.0, float((it_v1.text() if it_v1 else "0").replace(" ", "").replace(",", ".")))
            except ValueError:
                v1 = 0.0
            try:
                v2 = max(0.0, float((it_v2.text() if it_v2 else "0").replace(" ", "").replace(",", ".")))
            except ValueError:
                v2 = 0.0
            if is_surf:
                if mun or v1 > 0:
                    rows.append({
                        "est_principal": is_p,
                        "code_municipalite": code_m,
                        "gouvernorat": gouv_m,
                        "municipalite": mun,
                        "superficie": round(v1, 2),
                        "ca_local": 0.0,
                        "ca_export": 0.0,
                        "ca": 0.0,
                    })
            else:
                if mun or v1 > 0 or v2 > 0:
                    rows.append({
                        "est_principal": is_p,
                        "code_municipalite": code_m,
                        "gouvernorat": gouv_m,
                        "municipalite": mun,
                        "ca_local": round(v1, 3),
                        "ca_export": round(v2, 3),
                        "ca": round(v1 + v2, 3),
                        "superficie": 0.0,
                    })
        return rows

    def _get_tcl_repartition_json(self) -> Optional[str]:
        """Retourne le JSON de défalcation TCL (ou None si vide)."""
        import json
        rows = self._get_tcl_rep_rows()
        if not rows:
            return None
        methode = self._current_tcl_methode()
        res = compute_tcl_repartition(
            methode=methode,
            rows=rows,
            ca_local_total=self._tcl_ca.value(),
            ca_export_total=self._tcl_ca_export.value() if hasattr(self, "_tcl_ca_export") else 0.0,
            tcl_minimum=self._tcl_min.value(),
        )
        return json.dumps({"methode": res["methode"], "rows": res["rows"]}, ensure_ascii=False)

    def _load_tcl_repartition_json(self, raw_json: Optional[str]):
        """Charge la table de défalcation TCL depuis le JSON sauvegardé (ancien ou nouveau format)."""
        if not hasattr(self, "_tcl_rep_table"):
            return
        methode, rows = parse_tcl_repartition_json(raw_json)
        self._updating_tcl_rep = True
        try:
            self._set_tcl_methode_ui(methode, trigger_recalc=False)
            self._tcl_rep_table.setRowCount(0)
            for rd in rows:
                mun = str(rd.get("municipalite", "") or "").strip()
                is_p = bool(rd.get("est_principal", False))
                if methode == "superficie":
                    self._insert_tcl_rep_row(mun, float(rd.get("superficie", 0.0) or 0.0), 0.0, is_surf=True, est_principal=is_p)
                else:
                    self._insert_tcl_rep_row(
                        mun,
                        float(rd.get("ca_local", 0.0) or 0.0),
                        float(rd.get("ca_export", 0.0) or 0.0),
                        is_surf=False,
                        est_principal=is_p,
                    )
        except Exception as e:
            logger.warning(f"_load_tcl_repartition_json: {e}")
        finally:
            self._updating_tcl_rep = False
        self._refresh_tcl_rep_etab_labels()
        self._recalc_tcl_repartition(trigger_save=False)

    def _refresh_tcl_rep_etab_labels(self):
        t = self._tcl_rep_table
        if t.rowCount() == 0:
            return
        prin_row = -1
        for r in range(t.rowCount()):
            it0 = t.item(r, 0)
            if it0 and bool(it0.data(Qt.ItemDataRole.UserRole)):
                prin_row = r
                break
        if prin_row < 0:
            prin_row = 0
        self._updating_tcl_rep = True
        try:
            sec = 1
            for r in range(t.rowCount()):
                it0 = t.item(r, 0)
                if it0 is None:
                    continue
                is_p = (r == prin_row)
                it0.setData(Qt.ItemDataRole.UserRole, is_p)
                if is_p:
                    it0.setText("⭐ Principal (0)")
                else:
                    it0.setText(f"Sec. ({sec})")
                    sec += 1
        finally:
            self._updating_tcl_rep = False

    def _insert_tcl_rep_row(
        self,
        mun: str,
        val1: float,
        val2: float = 0.0,
        is_surf: Optional[bool] = None,
        est_principal: bool = False,
    ):
        """Insère une ligne dans la table de défalcation (appelant gère _updating_tcl_rep)."""
        if is_surf is None:
            is_surf = (self._current_tcl_methode() == "superficie")
        info = lookup_municipalite_info(mun)
        t = self._tcl_rep_table
        r = t.rowCount()
        t.insertRow(r)
        R = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        L = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        C = Qt.AlignmentFlag.AlignCenter

        is_p = est_principal or (r == 0)
        it_etab = QTableWidgetItem("⭐ Principal (0)" if is_p else f"Sec. ({r})")
        it_etab.setData(Qt.ItemDataRole.UserRole, is_p)
        it_etab.setTextAlignment(C)
        it_etab.setFlags(it_etab.flags() & ~Qt.ItemFlag.ItemIsEditable)
        t.setItem(r, 0, it_etab)

        it_code = QTableWidgetItem(info["code_municipalite"])
        it_code.setTextAlignment(C)
        it_code.setFlags(it_code.flags() & ~Qt.ItemFlag.ItemIsEditable)
        t.setItem(r, 1, it_code)

        it_gouv = QTableWidgetItem(info["gouvernorat"])
        it_gouv.setTextAlignment(L)
        it_gouv.setFlags(it_gouv.flags() & ~Qt.ItemFlag.ItemIsEditable)
        t.setItem(r, 2, it_gouv)

        it_mun = QTableWidgetItem(mun)
        it_mun.setTextAlignment(L)
        t.setItem(r, 3, it_mun)

        it_v1 = QTableWidgetItem(f"{val1:.2f}" if is_surf else f"{val1:.3f}")
        it_v1.setTextAlignment(R)
        t.setItem(r, 4, it_v1)

        it_v2 = QTableWidgetItem(f"{val2:.3f}")
        it_v2.setTextAlignment(R)
        t.setItem(r, 5, it_v2)

        it_pct = QTableWidgetItem("0.00 %")
        it_pct.setTextAlignment(R)
        it_pct.setFlags(it_pct.flags() & ~Qt.ItemFlag.ItemIsEditable)
        t.setItem(r, 6, it_pct)

        it_part = QTableWidgetItem("0.000")
        it_part.setTextAlignment(R)
        it_part.setFlags(it_part.flags() & ~Qt.ItemFlag.ItemIsEditable)
        t.setItem(r, 7, it_part)

    @Slot()
    def _fill_tcl_mun_reste(self):
        rows = self._get_tcl_rep_rows()
        ca_loc_tot = round(self._tcl_ca.value(), 3)
        ca_exp_tot = round(self._tcl_ca_export.value() if hasattr(self, "_tcl_ca_export") else 0.0, 3)
        reste_loc = round(max(0.0, ca_loc_tot - sum(float(r.get("ca_local", 0.0) or 0.0) for r in rows)), 3)
        reste_exp = round(max(0.0, ca_exp_tot - sum(float(r.get("ca_export", 0.0) or 0.0) for r in rows)), 3)
        self._tcl_mun_ca.setValue(reste_loc)
        if hasattr(self, "_tcl_mun_ca_exp"):
            self._tcl_mun_ca_exp.setValue(reste_exp)

    def _apply_ratios_to_table(
        self,
        ratios: list[Any],
        ca_local_total: float,
        ca_export_total: float = 0.0,
        methode: str = "ca",
        trigger_save: bool = False,
    ):
        """Remplit la table de défalcation à partir d'une clé [(municipalite, valeur_ou_pct, est_principal), ...]."""
        if not hasattr(self, "_tcl_rep_table") or not ratios:
            return
        norm_ratios: list[tuple[str, float, bool]] = []
        for item in ratios:
            if len(item) >= 3:
                norm_ratios.append((str(item[0]), float(item[1]), bool(item[2])))
            else:
                norm_ratios.append((str(item[0]), float(item[1]), False))
        m = "superficie" if (methode or "ca").strip().lower() in ("superficie", "surface", "m2") else "ca"
        self._updating_tcl_rep = True
        try:
            self._set_tcl_methode_ui(m, trigger_recalc=False)
            self._tcl_rep_table.setRowCount(0)
            if m == "superficie":
                for mun, surf_v, is_p in norm_ratios:
                    self._insert_tcl_rep_row(mun, max(0.0, surf_v), 0.0, is_surf=True, est_principal=is_p)
            else:
                total_pct = sum(p for _, p, _ in norm_ratios if p > 0)
                last_pos = max((i for i, (_, p, _) in enumerate(norm_ratios) if p > 0), default=-1)
                cum_loc = 0.0
                cum_exp = 0.0
                for i, (mun, pct, is_p) in enumerate(norm_ratios):
                    if total_pct > 0 and pct > 0:
                        if i == last_pos:
                            cl = round(max(0.0, ca_local_total - cum_loc), 3) if ca_local_total > 0 else 0.0
                            ce = round(max(0.0, ca_export_total - cum_exp), 3) if ca_export_total > 0 else 0.0
                        else:
                            cl = round(ca_local_total * (pct / total_pct), 3) if ca_local_total > 0 else 0.0
                            ce = round(ca_export_total * (pct / total_pct), 3) if ca_export_total > 0 else 0.0
                            cum_loc = round(cum_loc + cl, 3)
                            cum_exp = round(cum_exp + ce, 3)
                    else:
                        cl, ce = 0.0, 0.0
                    self._insert_tcl_rep_row(mun, cl, ce, is_surf=False, est_principal=is_p)
        finally:
            self._updating_tcl_rep = False
        self._refresh_tcl_rep_etab_labels()
        self._recalc_tcl_repartition(trigger_save=trigger_save)

    @staticmethod
    def _parse_ratios_from_json(raw_json: Optional[str]) -> tuple[str, list[tuple[str, float, bool]]]:
        """Extrait (methode, [(municipalite, pct_ou_surf, est_principal), ...]) depuis un JSON."""
        methode, rows = parse_tcl_repartition_json(raw_json)
        if not rows:
            return methode, []
        if methode == "superficie":
            out_s = [
                (
                    str(rd["municipalite"]),
                    float(rd.get("superficie", 0.0) or 0.0) or float(rd.get("pourcentage", 0.0) or 0.0),
                    bool(rd.get("est_principal", False)),
                )
                for rd in rows
                if rd.get("municipalite") and (float(rd.get("superficie", 0.0) or 0.0) > 0 or float(rd.get("pourcentage", 0.0) or 0.0) > 0)
            ]
            return "superficie", out_s
        out_p = [
            (
                str(rd["municipalite"]),
                float(rd.get("pourcentage", 0.0) or 0.0),
                bool(rd.get("est_principal", False)),
            )
            for rd in rows
            if rd.get("municipalite") and float(rd.get("pourcentage", 0.0) or 0.0) > 0
        ]
        if out_p:
            return "ca", out_p
        ca_sum = sum(float(rd.get("ca", 0.0) or 0.0) for rd in rows)
        if ca_sum > 0:
            out_c = [
                (
                    str(rd["municipalite"]),
                    round((float(rd.get("ca", 0.0) or 0.0) / ca_sum) * 100.0, 4),
                    bool(rd.get("est_principal", False)),
                )
                for rd in rows
                if rd.get("municipalite") and float(rd.get("ca", 0.0) or 0.0) > 0
            ]
            return "ca", out_c
        return "ca", []

    def _fetch_default_tcl_ratios(self, session, decl) -> tuple[str, list[tuple[str, float, bool]]]:
        """Récupère (methode, clé) de défalcation TCL : Paramétrage fiscal du dossier, sinon déclaration précédente."""
        from models import DeclarationMensuelle, TaxesMunicipales, Societe
        raw_def = None
        if getattr(decl, "societe", None) is not None:
            raw_def = getattr(decl.societe, "tcl_repartition_defaut", None)
        elif getattr(decl, "societe_id", None):
            soc = session.query(Societe).filter_by(id=decl.societe_id).first()
            if soc:
                raw_def = getattr(soc, "tcl_repartition_defaut", None)
        meth, ratios = self._parse_ratios_from_json(raw_def)
        if ratios:
            return meth, ratios

        soc_id = getattr(decl, "societe_id", None)
        if soc_id:
            prev_list = (
                session.query(TaxesMunicipales.tcl_repartition)
                .join(DeclarationMensuelle, TaxesMunicipales.declaration_id == DeclarationMensuelle.id)
                .filter(
                    DeclarationMensuelle.societe_id == soc_id,
                    DeclarationMensuelle.id != decl.id,
                    TaxesMunicipales.tcl_repartition.isnot(None),
                    TaxesMunicipales.tcl_repartition != "",
                )
                .order_by(DeclarationMensuelle.annee.desc(), DeclarationMensuelle.mois.desc())
                .limit(5)
                .all()
            )
            for (prev_raw,) in prev_list:
                meth, ratios = self._parse_ratios_from_json(prev_raw)
                if ratios:
                    return meth, ratios
        return "ca", []

    @Slot()
    def _apply_fiscal_default_rep(self):
        if not require_write(self):
            return
        decl = self.get_current_declaration()
        if not decl:
            return
        try:
            from models import DeclarationMensuelle
            from sqlalchemy.orm import joinedload
            meth, ratios = "ca", []
            with self._db_session() as session:
                d = (
                    session.query(DeclarationMensuelle)
                    .options(joinedload(DeclarationMensuelle.societe))
                    .filter_by(id=decl.id)
                    .first()
                )
                if d:
                    meth, ratios = self._fetch_default_tcl_ratios(session, d)
            if not ratios:
                styled_info(
                    self, "Modèle non configuré",
                    "Aucune clé de défalcation TCL n'est configurée dans "
                    "Paramétrage fiscal → Défalcation TCL (ni dans une déclaration précédente)."
                )
                return
            ca_loc = round(self._tcl_ca.value(), 3)
            ca_exp = round(self._tcl_ca_export.value() if hasattr(self, "_tcl_ca_export") else 0.0, 3)
            self._tcl_rep_ratios = ratios
            self._tcl_rep_ratios_methode = meth
            self._tcl_rep_from_default = True
            self._apply_ratios_to_table(ratios, ca_loc, ca_exp, methode=meth, trigger_save=True)
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    @Slot()
    def _add_tcl_mun(self):
        if not require_write(self):
            return
        self._tcl_rep_from_default = False
        is_surf = (self._current_tcl_methode() == "superficie")
        mun = self._tcl_mun_combo.currentText().strip()
        val1 = round(self._tcl_mun_ca.value(), 2 if is_surf else 3)
        val2 = 0.0 if is_surf else round(self._tcl_mun_ca_exp.value() if hasattr(self, "_tcl_mun_ca_exp") else 0.0, 3)
        if not mun:
            styled_info(self, "Municipalité requise", "Veuillez sélectionner ou saisir une municipalité.")
            return
        if val1 <= 0 and val2 <= 0:
            msg = "Veuillez saisir une superficie couverte supérieure à 0 m²." if is_surf else "Veuillez saisir un chiffre d'affaires supérieur à 0."
            styled_info(self, "Valeur requise", msg)
            return

        self._updating_tcl_rep = True
        try:
            merged = False
            for r in range(self._tcl_rep_table.rowCount()):
                it_m = self._tcl_rep_table.item(r, 3)
                if it_m and it_m.text().strip().lower() == mun.lower():
                    it1 = self._tcl_rep_table.item(r, 4)
                    it2 = self._tcl_rep_table.item(r, 5)
                    old1 = float((it1.text() if it1 else "0").replace(" ", "").replace(",", "."))
                    old2 = float((it2.text() if it2 else "0").replace(" ", "").replace(",", "."))
                    if it1:
                        it1.setText(f"{old1 + val1:.2f}" if is_surf else f"{old1 + val1:.3f}")
                    if it2 and not is_surf:
                        it2.setText(f"{old2 + val2:.3f}")
                    merged = True
                    break
            if not merged:
                self._insert_tcl_rep_row(mun, val1, val2, is_surf=is_surf)
        finally:
            self._updating_tcl_rep = False

        self._refresh_tcl_rep_etab_labels()
        self._tcl_mun_combo.setCurrentText("")
        self._tcl_mun_ca.setValue(0.0)
        if hasattr(self, "_tcl_mun_ca_exp"):
            self._tcl_mun_ca_exp.setValue(0.0)
        self._recalc_tcl_repartition(trigger_save=True)

    @Slot()
    def _set_tcl_mun_principal(self):
        if not require_write(self):
            return
        row = self._tcl_rep_table.currentRow()
        if row < 0:
            styled_info(self, "Sélection requise", "Veuillez sélectionner une municipalité dans le tableau.")
            return
        self._updating_tcl_rep = True
        try:
            for i in range(self._tcl_rep_table.rowCount()):
                it_e = self._tcl_rep_table.item(i, 0)
                if it_e:
                    it_e.setData(Qt.ItemDataRole.UserRole, i == row)
        finally:
            self._updating_tcl_rep = False
        self._refresh_tcl_rep_etab_labels()
        self._recalc_tcl_repartition(trigger_save=True)

    @Slot()
    def _del_tcl_mun(self):
        if not require_write(self):
            return
        self._tcl_rep_from_default = False
        row = self._tcl_rep_table.currentRow()
        if row >= 0:
            self._tcl_rep_table.removeRow(row)
            self._refresh_tcl_rep_etab_labels()
            self._recalc_tcl_repartition(trigger_save=True)

    @Slot()
    def _clear_tcl_mun(self):
        if not require_write(self):
            return
        self._tcl_rep_from_default = False
        if self._tcl_rep_table.rowCount() == 0:
            return
        self._tcl_rep_table.setRowCount(0)
        self._recalc_tcl_repartition(trigger_save=True)

    @Slot()
    def _apply_rep_total_to_ca(self):
        if not require_write(self) or self._current_tcl_methode() == "superficie":
            return
        rows = self._get_tcl_rep_rows()
        tot_loc = round(sum(float(r.get("ca_local", 0.0) or 0.0) for r in rows), 3)
        tot_exp = round(sum(float(r.get("ca_export", 0.0) or 0.0) for r in rows), 3)
        if tot_loc <= 0 and tot_exp <= 0:
            return
        self._tcl_rep_from_default = False
        self._tcl_ca.blockSignals(True)
        self._tcl_ca.setValue(tot_loc)
        self._tcl_ca.blockSignals(False)
        if hasattr(self, "_tcl_ca_export"):
            self._tcl_ca_export.blockSignals(True)
            self._tcl_ca_export.setValue(tot_exp)
            self._tcl_ca_export.blockSignals(False)
        self._recalc_tcl(auto_save=True)

    @Slot(QTableWidgetItem)
    def _on_tcl_rep_item_changed(self, item: QTableWidgetItem):
        if getattr(self, "_updating_tcl_rep", False):
            return
        self._tcl_rep_from_default = False
        is_surf = (self._current_tcl_methode() == "superficie")
        if item.column() == 3:
            info = lookup_municipalite_info(item.text())
            self._updating_tcl_rep = True
            try:
                it_c = self._tcl_rep_table.item(item.row(), 1)
                it_g = self._tcl_rep_table.item(item.row(), 2)
                if it_c:
                    it_c.setText(info["code_municipalite"])
                if it_g:
                    it_g.setText(info["gouvernorat"])
            finally:
                self._updating_tcl_rep = False
        elif item.column() in (4, 5):
            raw = item.text().replace(" ", "").replace(",", ".")
            try:
                val = max(0.0, float(raw))
            except ValueError:
                val = 0.0
            self._updating_tcl_rep = True
            try:
                item.setText(f"{val:.2f}" if (is_surf and item.column() == 4) else f"{val:.3f}")
            finally:
                self._updating_tcl_rep = False
        self._recalc_tcl_repartition(trigger_save=True)

    def _recalc_tcl_repartition(self, trigger_save: bool = False):
        """Met à jour les colonnes Part (%) et Quote-part TCL (D) et le bandeau de contrôle."""
        if not hasattr(self, "_tcl_rep_table"):
            return
        methode = self._current_tcl_methode()
        rows = self._get_tcl_rep_rows()
        res = compute_tcl_repartition(
            methode=methode,
            rows=rows,
            ca_local_total=self._tcl_ca.value(),
            ca_export_total=self._tcl_ca_export.value() if hasattr(self, "_tcl_ca_export") else 0.0,
            tcl_minimum=self._tcl_min.value(),
        )
        computed_rows = res["rows"]

        self._updating_tcl_rep = True
        try:
            for i in range(self._tcl_rep_table.rowCount()):
                pct = float(computed_rows[i]["pourcentage"]) if i < len(computed_rows) else 0.0
                part = float(computed_rows[i]["part_tcl"]) if i < len(computed_rows) else 0.0
                it_pct = self._tcl_rep_table.item(i, 6)
                it_part = self._tcl_rep_table.item(i, 7)
                if it_pct:
                    it_pct.setText(f"{pct:.2f} %")
                if it_part:
                    it_part.setText(f"{part:.3f}")
        finally:
            self._updating_tcl_rep = False

        if not rows:
            self._tcl_rep_status_lbl.setText("Aucune défalcation saisie (établissement unique).")
            self._tcl_rep_status_lbl.setStyleSheet(
                f"color:{COLORS['text_secondary']}; font-weight:600; padding:4px 6px;")
        elif methode == "superficie":
            tot_s = float(res["total_base_repartie"])
            sum_parts = float(res["total_part_tcl"])
            self._tcl_rep_status_lbl.setText(
                f"✅  Superficie totale : {tot_s:,.2f} m² (100 %)  ·  TCL répartie : {sum_parts:,.3f} D"
            )
            self._tcl_rep_status_lbl.setStyleSheet(
                f"color:{COLORS['success']}; font-weight:700; padding:4px 6px;")
        else:
            total_ca_rep = float(res["total_base_repartie"])
            ca_tcl_total = float(res["ca_tcl_total"])
            sum_parts = float(res["total_part_tcl"])
            tcl_non_rep = float(res["tcl_non_repartie"])
            diff = round(total_ca_rep - ca_tcl_total, 3)
            if abs(diff) <= 0.005:
                self._tcl_rep_status_lbl.setText(
                    f"✅  Répartition équilibrée : {total_ca_rep:,.3f} D (100 %)  ·  "
                    f"TCL répartie : {sum_parts:,.3f} D"
                )
                self._tcl_rep_status_lbl.setStyleSheet(
                    f"color:{COLORS['success']}; font-weight:700; padding:4px 6px;")
            else:
                non_rep_txt = f"  ·  Non répartie : {tcl_non_rep:,.3f} D" if tcl_non_rep > 0.0005 else ""
                self._tcl_rep_status_lbl.setText(
                    f"⚠️  CA réparti : {total_ca_rep:,.3f} D / CA TCL : {ca_tcl_total:,.3f} D "
                    f"(écart : {diff:+,.3f} D)  ·  TCL répartie : {sum_parts:,.3f} D{non_rep_txt}"
                )
                self._tcl_rep_status_lbl.setStyleSheet(
                    f"color:{COLORS['warning']}; font-weight:700; padding:4px 6px;")

        if trigger_save:
            if not hasattr(self, "_tcl_save_debouncer"):
                from ui_components_qt import Debouncer
                self._tcl_save_debouncer = Debouncer(
                    lambda: self._auto_save_tcl(emit_refresh=True),
                    delay_ms=350,
                    parent=self,
                )
            self._tcl_save_debouncer.trigger()

    @Slot()
    def _recalc_tcl(self, auto_save: bool = True, emit_refresh: bool = True):
        ca     = self._tcl_ca.value()
        ca_exp = self._tcl_ca_export.value() if hasattr(self, "_tcl_ca_export") else 0.0
        due    = round(ca * 0.002 + ca_exp * 0.001, 3)
        self._tcl_due_lbl.setText(f"{due:.3f} D")
        restant = max(due, self._tcl_min.value())
        self._tcl_result_lbl.setText(f"{restant:.3f} D")
        # Réajustement automatique des CA par commune si la répartition suit la clé du modèle fiscal
        if (
            self._current_tcl_methode() == "ca"
            and getattr(self, "_tcl_rep_from_default", False)
            and getattr(self, "_tcl_rep_ratios", None)
        ):
            self._apply_ratios_to_table(
                self._tcl_rep_ratios,
                round(ca, 3),
                round(ca_exp, 3),
                methode="ca",
                trigger_save=False,
            )
        else:
            self._recalc_tcl_repartition(trigger_save=False)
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
            rep_json = self._get_tcl_repartition_json()

            changed = False
            with self._db_session() as session:
                from models import StatutDeclaration
                d = session.query(DeclarationMensuelle).filter_by(id=decl.id).first()
                if not d or d.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
                    return
                tm = d.taxes_municipales
                if not tm:
                    tm = TaxesMunicipales(declaration_id=decl.id)
                    session.add(tm)
                    d.taxes_municipales = tm
                    changed = True

                if (
                    abs((tm.tcl_base or 0.0) - ca) > 0.0005
                    or abs((getattr(tm, "tcl_ca_export", 0.0) or 0.0) - ca_exp) > 0.0005
                    or abs((tm.tcl_restant_du or 0.0) - reste) > 0.0005
                    or abs((tm.tcl_ir_is_du or 0.0) - ir) > 0.0005
                    or abs((tm.tcl_minimum or 0.0) - min_) > 0.0005
                    or (getattr(tm, "tcl_repartition", None) or None) != rep_json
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
                tm.tcl_repartition = rep_json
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
            from compat_bridge import is_guest_user
            if silent and is_guest_user():
                return
            total_local = 0.0
            total_export = 0.0
            with self._db_session() as session:
                ventes = session.query(FactureVente).filter_by(declaration_id=decl.id).all()
                # En mode silent (ouverture d'une déclaration), ne jamais écraser une TCL saisie manuellement s'il n'y a aucune facture de vente
                if silent and not ventes and (
                    self._tcl_ca.value() > 0.0
                    or (hasattr(self, "_tcl_ca_export") and self._tcl_ca_export.value() > 0.0)
                ):
                    return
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
            # Si la défalcation provient du modèle fiscal / rappel auto, recalculer les CA par commune
            if getattr(self, "_tcl_rep_from_default", False) and getattr(self, "_tcl_rep_ratios", None):
                self._apply_ratios_to_table(
                    self._tcl_rep_ratios,
                    total_local,
                    total_export,
                    methode=getattr(self, "_tcl_rep_ratios_methode", "ca"),
                    trigger_save=False,
                )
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
            if self._chk_tcl.isChecked():
                tcl_ca     = self._tcl_ca.value()
                tcl_ca_exp = self._tcl_ca_export.value() if hasattr(self, "_tcl_ca_export") else 0.0
                tcl_ir     = self._tcl_ir.value()
                tcl_min_   = self._tcl_min.value()
                tcl_due    = round(tcl_ca * 0.002 + tcl_ca_exp * 0.001, 3)
                tcl_reste  = round(max(tcl_due, tcl_min_), 3)
            else:
                tcl_ca = tcl_ca_exp = tcl_ir = tcl_min_ = tcl_due = tcl_reste = 0.0

            # Hôtel
            h_key  = self._hotel_cat.currentData()
            h_taux = HOTEL_TAUX.get(h_key, 2.0)
            if self._hotel_haute_saison.isChecked():
                h_taux *= 1.5
            if self._chk_hotel.isChecked():
                h_nuit    = self._hotel_nuitees.value()
                h_montant = 0 if self._hotel_exonere.isChecked() else round(h_nuit * h_taux, 3)
            else:
                h_nuit = 0
                h_montant = 0.0

            # Licence
            lic_total = 0.0
            lic_rows = []
            if self._chk_licence.isChecked():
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
                from models import StatutDeclaration
                d = session.query(DeclarationMensuelle).filter_by(id=decl.id).first()
                if not d or d.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
                    return False
                tm = d.taxes_municipales
                if not tm:
                    tm = TaxesMunicipales(declaration_id=decl.id)
                    session.add(tm)
                    d.taxes_municipales = tm
                
                # TCL
                tm.tcl_base      = tcl_ca
                tm.tcl_ca_export = tcl_ca_exp
                tm.tcl_taux      = 0.002
                tm.tcl_taxe_due  = tcl_due
                tm.tcl_ir_is_du  = tcl_ir
                tm.tcl_minimum   = tcl_min_
                tm.tcl_restant_du = tcl_reste
                tm.tcl_repartition = self._get_tcl_repartition_json()
                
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
                            joinedload(DeclarationMensuelle.societe),
                            joinedload(DeclarationMensuelle.taxes_municipales),
                            selectinload(DeclarationMensuelle.factures_vente))
                        .filter_by(id=declaration.id).first())
                if decl:
                    tm_existing = decl.taxes_municipales
                    has_saved_rep = bool(tm_existing and getattr(tm_existing, "tcl_repartition", None))
                    default_meth, default_ratios = ("ca", []) if has_saved_rep else self._fetch_default_tcl_ratios(session, decl)
                    self._populate(decl, default_ratios=default_ratios, default_methode=default_meth)

            # ✅ Recalculer la TCL depuis les factures de vente uniquement si la déclaration n'est pas verrouillée
            from models import StatutDeclaration
            if getattr(declaration, "statut", None) not in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
                self._recalc_tcl_from_ventes(silent=True)

        except Exception as e:
            logger.error(f"TaxesMunicipalesTabQt.load_data: {e}")

    def _populate(
        self,
        decl,
        default_ratios: Optional[list[tuple[str, float, bool]]] = None,
        default_methode: str = "ca",
    ):
        self._tcl_rep_from_default = False
        self._tcl_rep_ratios = []
        self._tcl_rep_ratios_methode = default_methode
        tm = decl.taxes_municipales
        if not tm:
            self._tcl_ca.blockSignals(True)
            self._tcl_ca.setValue(0.0)
            self._tcl_ca.blockSignals(False)
            if hasattr(self, "_tcl_ca_export"):
                self._tcl_ca_export.blockSignals(True)
                self._tcl_ca_export.setValue(0.0)
                self._tcl_ca_export.blockSignals(False)
            self._tcl_ir.blockSignals(True)
            self._tcl_ir.setValue(0.0)
            self._tcl_ir.blockSignals(False)
            self._tcl_min.blockSignals(True)
            self._tcl_min.setValue(0.0)
            self._tcl_min.blockSignals(False)
            self._hotel_nuitees.setValue(0)
            self._hotel_haute_saison.setChecked(False)
            self._hotel_exonere.setChecked(False)
            self._lic_table.setRowCount(0)
            self._update_lic_total()
            self._recalc_tcl(auto_save=False)
            self._recalc_hotel()
            if default_ratios:
                self._tcl_rep_ratios = default_ratios
                self._tcl_rep_ratios_methode = default_methode
                self._tcl_rep_from_default = True
                self._apply_ratios_to_table(
                    default_ratios,
                    0.0,
                    0.0,
                    methode=default_methode,
                    trigger_save=False,
                )
            else:
                self._load_tcl_repartition_json(None)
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
        saved_rep = getattr(tm, "tcl_repartition", None)
        if saved_rep:
            self._load_tcl_repartition_json(saved_rep)
            # Préserver les ratios en mode CA pour permettre le réajustement si le CA est modifié
            s_meth, s_ratios = self._parse_ratios_from_json(saved_rep)
            if s_meth == "ca" and s_ratios:
                self._tcl_rep_ratios = s_ratios
                self._tcl_rep_ratios_methode = "ca"
        elif default_ratios:
            self._tcl_rep_ratios = default_ratios
            self._tcl_rep_ratios_methode = default_methode
            self._tcl_rep_from_default = True
            self._apply_ratios_to_table(
                default_ratios,
                round(float(tm.tcl_base or 0.0), 3),
                round(float(getattr(tm, "tcl_ca_export", 0.0) or 0.0), 3),
                methode=default_methode,
                trigger_save=False,
            )
        else:
            self._load_tcl_repartition_json(None)
        self._recalc_tcl(auto_save=False)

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
        self._lic_table.setRowCount(0)
        if tm.licence_details:
            try:
                import json
                rows = json.loads(tm.licence_details)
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
