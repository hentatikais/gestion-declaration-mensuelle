# -*- coding: utf-8 -*-
# dialogs_qt/settings_qt.py
"""
Dialog Paramètres — PySide6
  - Taux TVA (standard + majorés)
  - Taux TFP par activité
  - Retenues par défaut
  - Backup / Restore société JSON
"""
from __future__ import annotations
from msgbox_qt import styled_critical, styled_warning, styled_info, styled_question
from contextlib import contextmanager
import json
import logging
import os
from datetime import datetime
from typing import Optional

from PySide6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QTabWidget, QGroupBox, QLabel, QLineEdit, QPushButton,
    QDoubleSpinBox, QFileDialog, QFrame, QComboBox, QHeaderView, QCheckBox,
    QTableWidget, QTableWidgetItem
)
from PySide6.QtCore import Qt, Slot
from theme_qt import COLORS
from config_manager import APP_DIR

logger = logging.getLogger(__name__)


class SettingsDialog(QDialog):
    """Dialog paramètres de l'application (`mode`: 'fiscal', 'paie' ou 'all')."""

    def __init__(self, parent: Optional[QWidget], db_manager,
                 current_societe=None, mode: str = "all"):
        super().__init__(parent)
        self.db_manager      = db_manager
        self.current_societe = current_societe
        self.mode            = mode if mode in ("fiscal", "paie", "all") else "all"
        titles = {
            "fiscal": "⚖️  Paramétrage fiscal",
            "paie":   "💼  Paie & CNSS",
            "all":    "⚙️  Paramètres",
        }
        self.setWindowTitle(titles[self.mode])
        self.setModal(True)
        self.setMinimumSize(640, 520)
        self._build()
        self._load_config()
        if hasattr(self, "_dirty_tracker"):
            self._dirty_tracker.mark_clean()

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

        headers = {
            "fiscal": "⚖️  Paramétrage fiscal (TVA · TFP · Retenues · Défalcation TCL)",
            "paie":   "💼  Paramétrage Paie, CNSS & Barème IRPP",
            "all":    "⚙️  Paramètres de l'application",
        }
        header = QLabel(headers[self.mode])
        header.setStyleSheet(
            f"color:{COLORS['primary_dark']}; font-size:13pt; font-weight:700;")
        vl.addWidget(header)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{COLORS['border']};")
        vl.addWidget(sep)

        if self.mode == "paie":
            vl.addWidget(self._build_paie_tab(), stretch=1)
        else:
            tabs = QTabWidget()
            tabs.addTab(self._build_tva_tab(),      "💰  TVA && Timbre")
            tabs.addTab(self._build_tfp_tab(),      "📊  TFP · FOPRO · TCL")
            if self.mode == "all":
                tabs.addTab(self._build_paie_tab(), "💼  Paie && CNSS")
            tabs.addTab(self._build_retenues_tab(),        "👤  Retenues (DGI)")
            tabs.addTab(self._build_tcl_repartition_tab(), "🏛️  Défalcation TCL")
            vl.addWidget(tabs, stretch=1)

        bar = QHBoxLayout()
        btn_save = QPushButton("💾  Sauvegarder")
        btn_save.setStyleSheet(
            f"background:{COLORS['success']};color:white;border-radius:6px;"
            "padding:7px 20px;font-weight:600;")
        btn_save.clicked.connect(self._save_all)

        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(
            f"background:{COLORS['error']};color:white;border-radius:6px;"
            "padding:7px 16px;")
        btn_close.clicked.connect(self.reject)

        bar.addStretch()
        bar.addWidget(btn_save)
        bar.addWidget(btn_close)
        vl.addLayout(bar)
        from ui_components_qt import DirtyTracker
        self._dirty_tracker = DirtyTracker(self, save_callback=self._save_all)

    def reject(self):
        if hasattr(self, "_dirty_tracker") and not self._dirty_tracker.confirm_close():
            return
        super().reject()

    # ── Onglet TVA & Timbre ──────────────────────────────────────────────────
    def _build_tva_tab(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(16, 12, 16, 12)
        vl.setSpacing(10)

        info = QLabel(
            "ℹ️ Taux TVA en vigueur en Tunisie (Code de la TVA) : standards 7 %, 13 %, 19 % · "
            "majorés (+25 % non assujettis) 7,5 %, 15 %, 22,5 % · FODEC 1 % · Timbre fiscal 1,000 DT."
        )
        info.setWordWrap(True)
        info.setStyleSheet(f"color:{COLORS['info']}; font-style:italic;")
        vl.addWidget(info)

        grp_tva = QGroupBox("Taux TVA applicables")
        fl = QFormLayout(grp_tva); fl.setSpacing(10)

        self._tva_std = QLineEdit("7, 13, 19")
        self._tva_std.setPlaceholderText("7, 13, 19")
        fl.addRow("Taux standards (%) :", self._tva_std)

        self._tva_maj = QLineEdit("7.5, 15, 22.5")
        self._tva_maj.setPlaceholderText("7.5, 15, 22.5")
        fl.addRow("Taux majorés (%) :", self._tva_maj)

        self._cb_tva_def = QComboBox()
        for rate_v, rate_lbl in [(19.0, "19 % (Taux normal)"), (13.0, "13 % (Intermédiaire)"), (7.0, "7 % (Réduit)"), (0.0, "0 % (Exonéré / Suspension)")]:
            self._cb_tva_def.addItem(rate_lbl, userData=rate_v)
        fl.addRow("Taux TVA par défaut :", self._cb_tva_def)
        vl.addWidget(grp_tva)

        grp_tax = QGroupBox("FODEC & Droit de Timbre Fiscal")
        fl2 = QFormLayout(grp_tax); fl2.setSpacing(10)

        self._spin_fodec = QDoubleSpinBox()
        self._spin_fodec.setRange(0.0, 20.0); self._spin_fodec.setDecimals(2); self._spin_fodec.setSuffix(" %")
        self._spin_fodec.setValue(1.0); self._spin_fodec.setFixedWidth(130)
        fl2.addRow("Taux FODEC :", self._spin_fodec)

        self._spin_timbre = QDoubleSpinBox()
        self._spin_timbre.setRange(0.0, 100.0); self._spin_timbre.setDecimals(3); self._spin_timbre.setSuffix(" DT")
        self._spin_timbre.setValue(1.0); self._spin_timbre.setFixedWidth(130)
        fl2.addRow("Droit de timbre fiscal :", self._spin_timbre)
        vl.addWidget(grp_tax)

        b_rst_tva = self._small_btn("↺ Taux légaux Tunisie", COLORS['primary'], self._reset_tva_defaults)
        vl.addWidget(b_rst_tva, alignment=Qt.AlignmentFlag.AlignRight)
        vl.addStretch()
        return w

    def _reset_tva_defaults(self):
        self._tva_std.setText("7, 13, 19")
        self._tva_maj.setText("7.5, 15, 22.5")
        self._cb_tva_def.setCurrentIndex(0)
        self._spin_fodec.setValue(1.0)
        self._spin_timbre.setValue(1.0)

    # ── Onglet TFP · FOPROLOS · TCL · Seuil RS ───────────────────────────────
    def _build_tfp_tab(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(16, 12, 16, 12)
        vl.setSpacing(10)

        info = QLabel(
            "ℹ️ Taux légaux Tunisie : TFP 1 % (Industrie) / 2 % (Commerce, Services, Autres) · "
            "FOPROLOS 1 % · TCL 0,20 % (Local) / 0,10 % (Export) · Seuil RS marchés 1 000 DT TTC."
        )
        info.setWordWrap(True)
        info.setStyleSheet(f"color:{COLORS['info']}; font-style:italic;")
        vl.addWidget(info)

        grp_tfp = QGroupBox("Taux TFP par secteur d'activité (%)")
        fl = QFormLayout(grp_tfp); fl.setSpacing(8)

        self._tfp_spins: dict[str, QDoubleSpinBox] = {}
        defaults = {
            "industrielle": 1.0,
            "commerciale":  2.0,
            "service":      2.0,
            "autre":        2.0,
        }
        for act, default in defaults.items():
            spin = QDoubleSpinBox()
            spin.setRange(0.0, 20.0); spin.setDecimals(2); spin.setSuffix(" %")
            spin.setValue(default); spin.setFixedWidth(130)
            self._tfp_spins[act] = spin
            fl.addRow(f"{act.capitalize()} :", spin)
        vl.addWidget(grp_tfp)

        grp_other = QGroupBox("FOPROLOS, TCL & Seuil Retenue à la Source")
        fl2 = QFormLayout(grp_other); fl2.setSpacing(8)

        self._spin_foprolos = QDoubleSpinBox()
        self._spin_foprolos.setRange(0.0, 10.0); self._spin_foprolos.setDecimals(2); self._spin_foprolos.setSuffix(" %")
        self._spin_foprolos.setValue(1.0); self._spin_foprolos.setFixedWidth(130)
        fl2.addRow("Taux FOPROLOS :", self._spin_foprolos)

        self._spin_tcl_local = QDoubleSpinBox()
        self._spin_tcl_local.setRange(0.0, 5.0); self._spin_tcl_local.setDecimals(2); self._spin_tcl_local.setSuffix(" %")
        self._spin_tcl_local.setValue(0.20); self._spin_tcl_local.setFixedWidth(130)
        fl2.addRow("Taux TCL Local (CA brut) :", self._spin_tcl_local)

        self._spin_tcl_export = QDoubleSpinBox()
        self._spin_tcl_export.setRange(0.0, 5.0); self._spin_tcl_export.setDecimals(2); self._spin_tcl_export.setSuffix(" %")
        self._spin_tcl_export.setValue(0.10); self._spin_tcl_export.setFixedWidth(130)
        fl2.addRow("Taux TCL Export :", self._spin_tcl_export)

        self._spin_seuil_rs = QDoubleSpinBox()
        self._spin_seuil_rs.setRange(0.0, 100000.0); self._spin_seuil_rs.setDecimals(3); self._spin_seuil_rs.setSuffix(" DT")
        self._spin_seuil_rs.setValue(1000.0); self._spin_seuil_rs.setFixedWidth(150)
        fl2.addRow("Seuil RS Marchés (TTC) :", self._spin_seuil_rs)
        vl.addWidget(grp_other)

        b_rst_tfp = self._small_btn("↺ Taux légaux Tunisie", COLORS['primary'], self._reset_tfp_defaults)
        vl.addWidget(b_rst_tfp, alignment=Qt.AlignmentFlag.AlignRight)
        vl.addStretch()
        return w

    def _reset_tfp_defaults(self):
        for act, val in (("industrielle", 1.0), ("commerciale", 2.0), ("service", 2.0), ("autre", 2.0)):
            if act in self._tfp_spins:
                self._tfp_spins[act].setValue(val)
        self._spin_foprolos.setValue(1.0)
        self._spin_tcl_local.setValue(0.20)
        self._spin_tcl_export.setValue(0.10)
        self._spin_seuil_rs.setValue(1000.0)

    # ── Onglet Paie, CNSS, Calendrier & Tableau d'imposition IRPP ─────────────
    def _build_paie_tab(self) -> QWidget:
        from config_manager import (
            DEFAULT_CNSS_SALARIE, DEFAULT_CNSS_PATRONALE, DEFAULT_TAUX_CSS,
            DEFAULT_NB_MOIS_PAIE, DEFAULT_JOURS_FERIES_TUNISIE,
        )
        root_tabs = QTabWidget()

        # ── Sous-onglet 1 : Cotisations, Mois supplémentaires & Barème IRPP ──
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(14, 10, 14, 10)
        vl.setSpacing(8)

        info = QLabel(
            "ℹ️ Taux CNSS nationaux (LF 2025/2026 : 9,68 % salarié = 9,18 % + 0,50 % perte d'emploi ; "
            "17,07 % patronal = 16,57 % + 0,50 %). Le taux Accident du Travail (AT) se règle dans chaque dossier."
        )
        info.setWordWrap(True)
        info.setStyleSheet(f"color:{COLORS['info']}; font-style:italic;")
        vl.addWidget(info)

        fl = QFormLayout()
        fl.setSpacing(7)
        self._spin_cnss_sal = QDoubleSpinBox()
        self._spin_cnss_sal.setRange(0.0, 50.0)
        self._spin_cnss_sal.setDecimals(2)
        self._spin_cnss_sal.setSuffix(" %")
        self._spin_cnss_sal.setValue(DEFAULT_CNSS_SALARIE)
        self._spin_cnss_sal.setMinimumWidth(110)
        fl.addRow("Taux CNSS salariale :", self._spin_cnss_sal)

        self._spin_cnss_pat = QDoubleSpinBox()
        self._spin_cnss_pat.setRange(0.0, 60.0)
        self._spin_cnss_pat.setDecimals(2)
        self._spin_cnss_pat.setSuffix(" %")
        self._spin_cnss_pat.setValue(DEFAULT_CNSS_PATRONALE)
        self._spin_cnss_pat.setMinimumWidth(110)
        fl.addRow("Taux CNSS patronale (hors AT) :", self._spin_cnss_pat)

        self._spin_css = QDoubleSpinBox()
        self._spin_css.setRange(0.0, 10.0)
        self._spin_css.setDecimals(2)
        self._spin_css.setSuffix(" %")
        self._spin_css.setValue(DEFAULT_TAUX_CSS)
        self._spin_css.setMinimumWidth(110)
        self._spin_css.setToolTip(
            "Contribution Sociale de Solidarité (CSS) sur salaires : "
            "0,50 % (LF 2023–2026), 1,00 % (antérieur), ou 0,00 % pour désactiver."
        )
        fl.addRow("Taux retenue CSS :", self._spin_css)

        self._spin_nb_mois_paie = QDoubleSpinBox()
        self._spin_nb_mois_paie.setRange(12.0, 18.0)
        self._spin_nb_mois_paie.setDecimals(2)
        self._spin_nb_mois_paie.setSingleStep(0.5)
        self._spin_nb_mois_paie.setSuffix(" mois/an")
        self._spin_nb_mois_paie.setValue(DEFAULT_NB_MOIS_PAIE)
        self._spin_nb_mois_paie.setMinimumWidth(130)
        self._spin_nb_mois_paie.setToolTip(
            "Nombre de mois de paie par an (ex : 12 = standard, 13 = avec 13ème mois, 13,5 ou 14 = avec primes supplémentaires)."
        )
        fl.addRow("Mois de paie / an :", self._spin_nb_mois_paie)

        self._chk_irpp_cumul = QCheckBox("Calcul IRPP cumulatif annuel (régularisation en cours d'année — mode PolyPaye)")
        self._chk_irpp_cumul.setToolTip(
            "Si coché, l'IRPP et la CSS du mois tiennent compte du cumul imposable et des retenues "
            "déjà prélevées depuis janvier (régularisation lissée jusqu'à décembre)."
        )
        fl.addRow("Méthode IRPP :", self._chk_irpp_cumul)
        vl.addLayout(fl)

        lbl_bar = QLabel("<b>📊 Tableau d'imposition IRPP (tranches annuelles en DT)</b>")
        vl.addWidget(lbl_bar)

        self._bareme_table = QTableWidget(0, 2)
        self._bareme_table.setHorizontalHeaderLabels(["Plafond annuel (D) — vide = ∞", "Taux IRPP (%)"])
        self._bareme_table.horizontalHeader().setStretchLastSection(True)
        self._bareme_table.setAlternatingRowColors(True)
        self._bareme_table.setColumnWidth(0, 240)
        vl.addWidget(self._bareme_table, stretch=1)

        bbar = QHBoxLayout()
        b_add = self._small_btn("➕ Tranche", COLORS['success'], self._add_bareme_row)
        b_del = self._small_btn("🗑 Supprimer", COLORS['error'], self._del_bareme_row)
        b_rst = self._small_btn("↺ Barème légal LF 2025/2026", COLORS['primary'], self._reset_bareme_default)
        bbar.addWidget(b_add)
        bbar.addWidget(b_del)
        bbar.addStretch()
        bbar.addWidget(b_rst)
        vl.addLayout(bbar)
        self._reset_bareme_default()

        # ── Sous-onglet 2 : Calendrier de paie & Jours fériés ──
        w_cal = QWidget()
        vlc = QVBoxLayout(w_cal)
        vlc.setContentsMargins(14, 10, 14, 10)
        vlc.setSpacing(8)

        cal_info = QLabel(
            "📅 Configurez le mode de calcul des jours du mois (forfait 26j/22j, ouvrables réels, ouvrés ou calendaires), "
            "les jours de repos hebdomadaire et les jours fériés (fixes en MM-JJ ou mobiles en AAAA-MM-JJ)."
        )
        cal_info.setWordWrap(True)
        cal_info.setStyleSheet(f"color:{COLORS['info']}; font-style:italic;")
        vlc.addWidget(cal_info)

        fl_cal = QFormLayout()
        fl_cal.setSpacing(8)
        self._cb_regime_horaire = QComboBox()
        self._cb_regime_horaire.addItem("Régime 48 h / semaine (208 h/mois · H.Sup +75 %)", "48h")
        self._cb_regime_horaire.addItem("Régime 40 h / semaine (173,33 h/mois · H.Sup +25 % ≤ 34,67 h puis +50 %)", "40h")
        self._cb_regime_horaire.currentIndexChanged.connect(self._on_regime_horaire_changed)
        fl_cal.addRow("Régime de travail :", self._cb_regime_horaire)

        self._cb_cal_mode = QComboBox()
        self._cb_cal_mode.addItem("Forfait 26 jrs / mois (Régime 48h — standard PolyPaye)", "forfait_26")
        self._cb_cal_mode.addItem("Forfait 22 jrs / mois (Régime 40h — Lun–Ven)", "forfait_22")
        self._cb_cal_mode.addItem("Jours ouvrables réels du mois (hors repos hebdo)", "ouvrables")
        self._cb_cal_mode.addItem("Jours ouvrés réels du mois (Lun–Ven)", "ouvres")
        self._cb_cal_mode.addItem("Jours calendaires réels du mois (28 / 29 / 30 / 31)", "calendaire")
        fl_cal.addRow("Mode de calcul :", self._cb_cal_mode)

        repos_row = QHBoxLayout()
        self._chk_repos_days: list[QCheckBox] = []
        for idx_d, lbl_d in enumerate(["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"]):
            cb_d = QCheckBox(lbl_d)
            cb_d.setChecked(idx_d == 6)  # Dimanche par défaut
            self._chk_repos_days.append(cb_d)
            repos_row.addWidget(cb_d)
        repos_row.addStretch()
        fl_cal.addRow("Repos hebdomadaire :", repos_row)
        vlc.addLayout(fl_cal)

        vlc.addWidget(QLabel("<b>🎉 Jours fériés payés (fixes : MM-JJ · fêtes mobiles : AAAA-MM-JJ)</b>"))
        add_f_row = QHBoxLayout()
        self._ed_ferie_date = QLineEdit()
        self._ed_ferie_date.setPlaceholderText("Ex: 03-20 ou 2026-03-20")
        self._ed_ferie_date.setMaximumWidth(155)
        self._ed_ferie_lib = QLineEdit()
        self._ed_ferie_lib.setPlaceholderText("Libellé (ex : Aïd El Fitr — 1er jour)")
        b_add_f = self._small_btn("➕ Ajouter", COLORS['primary'], self._add_ferie_row)
        add_f_row.addWidget(QLabel("Date :")); add_f_row.addWidget(self._ed_ferie_date)
        add_f_row.addWidget(QLabel("Libellé :")); add_f_row.addWidget(self._ed_ferie_lib, stretch=1)
        add_f_row.addWidget(b_add_f)
        vlc.addLayout(add_f_row)

        self._feries_table = QTableWidget(0, 2)
        self._feries_table.setHorizontalHeaderLabels(["Date (MM-JJ ou AAAA-MM-JJ)", "Libellé du jour férié"])
        self._feries_table.setAlternatingRowColors(True)
        self._feries_table.verticalHeader().setVisible(False)
        self._feries_table.setColumnWidth(0, 175)
        self._feries_table.horizontalHeader().setStretchLastSection(True)
        vlc.addWidget(self._feries_table, stretch=1)

        fbar = QHBoxLayout()
        fbar.addWidget(self._small_btn("🗑 Supprimer", COLORS['error'], self._del_ferie_row))
        fbar.addStretch()
        fbar.addWidget(self._small_btn("↺ Fériés légaux Tunisie", COLORS['primary'], self._reset_feries_default))
        vlc.addLayout(fbar)
        self._populate_feries_table(DEFAULT_JOURS_FERIES_TUNISIE)

        # ── Sous-onglet 3 : Catalogue des Primes & Attribution par salarié ──
        w_pr = self._build_paie_primes_subtab()

        root_tabs.addTab(w, "💼  Cotisations && IRPP")
        root_tabs.addTab(w_cal, "📅  Calendrier && Jours fériés")
        root_tabs.addTab(w_pr, "🎁  Primes && Attribution")
        return root_tabs

    def _populate_feries_table(self, feries: list[dict]):
        self._feries_table.setRowCount(0)
        for item in feries:
            r = self._feries_table.rowCount()
            self._feries_table.insertRow(r)
            it0 = QTableWidgetItem(str(item.get("date", "")).strip())
            it0.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            it1 = QTableWidgetItem(str(item.get("libelle", "")).strip())
            self._feries_table.setItem(r, 0, it0)
            self._feries_table.setItem(r, 1, it1)

    def _reset_feries_default(self):
        from config_manager import DEFAULT_JOURS_FERIES_TUNISIE
        self._populate_feries_table(DEFAULT_JOURS_FERIES_TUNISIE)

    def _add_ferie_row(self):
        d_txt = self._ed_ferie_date.text().strip()
        l_txt = self._ed_ferie_lib.text().strip()
        if not d_txt:
            styled_info(self, "Date requise", "Saisissez une date au format MM-JJ (fixe) ou AAAA-MM-JJ (mobile).")
            return
        r = self._feries_table.rowCount()
        self._feries_table.insertRow(r)
        it0 = QTableWidgetItem(d_txt)
        it0.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self._feries_table.setItem(r, 0, it0)
        self._feries_table.setItem(r, 1, QTableWidgetItem(l_txt or "Jour férié"))
        self._ed_ferie_date.clear()
        self._ed_ferie_lib.clear()

    def _del_ferie_row(self):
        r = self._feries_table.currentRow()
        if r >= 0:
            self._feries_table.removeRow(r)

    def _on_regime_horaire_changed(self):
        reg = str(self._cb_regime_horaire.currentData() or "48h")
        if reg == "40h":
            idx_m = self._cb_cal_mode.findData("forfait_22")
            if idx_m >= 0 and self._cb_cal_mode.currentData() == "forfait_26":
                self._cb_cal_mode.setCurrentIndex(idx_m)
            for i_d, cb_d in enumerate(self._chk_repos_days):
                cb_d.setChecked(i_d in (5, 6))
        else:
            idx_m = self._cb_cal_mode.findData("forfait_26")
            if idx_m >= 0 and self._cb_cal_mode.currentData() == "forfait_22":
                self._cb_cal_mode.setCurrentIndex(idx_m)
            for i_d, cb_d in enumerate(self._chk_repos_days):
                cb_d.setChecked(i_d == 6)

    def _collect_calendrier_config(self) -> dict:
        feries = []
        for r in range(self._feries_table.rowCount()):
            it0 = self._feries_table.item(r, 0)
            it1 = self._feries_table.item(r, 1)
            d_s = (it0.text() if it0 else "").strip()
            l_s = (it1.text() if it1 else "").strip()
            if d_s:
                feries.append({"date": d_s, "libelle": l_s})
        repos = [i for i, cb in enumerate(self._chk_repos_days) if cb.isChecked()]
        return {
            "regime_horaire": str(self._cb_regime_horaire.currentData() or "48h"),
            "mode": str(self._cb_cal_mode.currentData() or "forfait_26"),
            "repos_hebdo": repos,
            "jours_feries": feries,
        }

    def _populate_bareme_table(self, tranches: list[dict]):
        self._bareme_table.setRowCount(0)
        for row in tranches:
            r = self._bareme_table.rowCount()
            self._bareme_table.insertRow(r)
            cap = row.get("plafond")
            cap_str = "" if (cap is None or str(cap).strip() == "") else f"{float(cap):.3f}"
            self._bareme_table.setItem(r, 0, QTableWidgetItem(cap_str))
            self._bareme_table.setItem(r, 1, QTableWidgetItem(f"{float(row.get('taux', 0.0)):.2f}"))

    def _reset_bareme_default(self):
        from config_manager import DEFAULT_BAREME_IRPP
        self._populate_bareme_table(DEFAULT_BAREME_IRPP)

    def _add_bareme_row(self):
        r = self._bareme_table.rowCount()
        self._bareme_table.insertRow(r)
        self._bareme_table.setItem(r, 0, QTableWidgetItem(""))
        self._bareme_table.setItem(r, 1, QTableWidgetItem("0.00"))

    def _del_bareme_row(self):
        r = self._bareme_table.currentRow()
        if r >= 0:
            self._bareme_table.removeRow(r)

    def _collect_bareme_rows(self) -> list[dict]:
        rows: list[dict] = []
        for r in range(self._bareme_table.rowCount()):
            it_cap = self._bareme_table.item(r, 0)
            it_rate = self._bareme_table.item(r, 1)
            cap_s = (it_cap.text() if it_cap else "").strip().replace(" ", "").replace(",", ".")
            rate_s = (it_rate.text() if it_rate else "").strip().replace("%", "").replace(" ", "").replace(",", ".")
            try:
                cap_v = None if (not cap_s or cap_s in ("∞", "inf", "Inf")) else float(cap_s)
            except ValueError:
                cap_v = None
            try:
                rate_v = float(rate_s) if rate_s else 0.0
            except ValueError:
                rate_v = 0.0
            rows.append({"plafond": cap_v, "taux": rate_v})
        return rows

    # ── Sous-onglet Primes : Catalogue + Attribution par salarié ─────────────
    def _build_paie_primes_subtab(self) -> QWidget:
        from config_manager import DEFAULT_PRIMES_CATALOGUE

        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(12, 8, 12, 8)
        vl.setSpacing(8)

        info = QLabel(
            "🎁 Configurez librement chaque prime : libellé, rubrique bulletin, formule de calcul "
            "(jours travaillés seuls pour Lait/Panier/Transport ou jours payés), assujettissement CNSS et IRPP, "
            "puis attribuez-les à chaque salarié avec leurs montants."
        )
        info.setWordWrap(True)
        info.setStyleSheet(f"color:{COLORS['info']}; font-style:italic;")
        vl.addWidget(info)

        # ── 1. Catalogue global des primes ──
        grp_cat = QGroupBox("📋 Catalogue et configuration des primes")
        vc = QVBoxLayout(grp_cat)
        vc.setSpacing(6)

        self._updating_primes_cat = False
        self._primes_cat_table = QTableWidget(0, 7)
        self._primes_cat_table.setHorizontalHeaderLabels([
            "Libellé de la prime", "Rubrique paie", "Formule de calcul",
            "Montant (DT)", "CNSS", "IRPP", "Défaut"
        ])
        self._primes_cat_table.setAlternatingRowColors(True)
        self._primes_cat_table.verticalHeader().setVisible(False)
        hdr_c = self._primes_cat_table.horizontalHeader()
        hdr_c.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._primes_cat_table.setColumnWidth(1, 150)
        self._primes_cat_table.setColumnWidth(2, 225)
        self._primes_cat_table.setColumnWidth(3, 95)
        self._primes_cat_table.setColumnWidth(4, 52)
        self._primes_cat_table.setColumnWidth(5, 52)
        self._primes_cat_table.setColumnWidth(6, 58)
        self._primes_cat_table.setMinimumHeight(145)
        self._primes_cat_table.itemChanged.connect(self._on_primes_cat_changed)
        vc.addWidget(self._primes_cat_table)

        cbar = QHBoxLayout()
        cbar.addWidget(self._small_btn("➕ Ajouter une prime", COLORS['success'], self._add_prime_cat_row))
        cbar.addWidget(self._small_btn("🗑 Supprimer", COLORS['error'], self._del_prime_cat_row))
        cbar.addWidget(self._small_btn("💾 Enregistrer le catalogue", COLORS['info'], self._save_primes_catalogue_now))
        cbar.addStretch()
        cbar.addWidget(self._small_btn("↺ Primes standard", COLORS['primary'], self._reset_primes_cat_default))
        vc.addLayout(cbar)
        vl.addWidget(grp_cat, stretch=5)

        # ── 2. Attribution par salarié ──
        grp_ass = QGroupBox("👤 Attribution des primes par salarié (modifiable individuellement)")
        va = QVBoxLayout(grp_ass)
        va.setSpacing(6)

        sal_row = QHBoxLayout()
        sal_row.addWidget(QLabel("Salarié :"))
        self._cb_prime_sal = QComboBox()
        self._cb_prime_sal.setMinimumWidth(260)
        self._cb_prime_sal.currentIndexChanged.connect(self._on_prime_salarie_selected)
        sal_row.addWidget(self._cb_prime_sal, stretch=1)
        sal_row.addWidget(self._small_btn("🔄 Actualiser", COLORS['info'], self._load_salaries_for_primes))
        va.addLayout(sal_row)

        self._updating_sal_primes = False
        self._sal_primes_table = QTableWidget(0, 5)
        self._sal_primes_table.setHorizontalHeaderLabels([
            "Attribuer", "Prime", "Rubrique · Formule", "Régime", "Montant salarié (DT)"
        ])
        self._sal_primes_table.setAlternatingRowColors(True)
        self._sal_primes_table.verticalHeader().setVisible(False)
        hdr_s = self._sal_primes_table.horizontalHeader()
        hdr_s.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._sal_primes_table.setColumnWidth(0, 68)
        self._sal_primes_table.setColumnWidth(2, 235)
        self._sal_primes_table.setColumnWidth(3, 105)
        self._sal_primes_table.setColumnWidth(4, 125)
        self._sal_primes_table.setMinimumHeight(145)
        self._sal_primes_table.itemChanged.connect(self._on_sal_prime_item_changed)
        va.addWidget(self._sal_primes_table)

        self._lbl_sal_primes_tot = QLabel("Total primes attribuées : 0.000 DT")
        self._lbl_sal_primes_tot.setStyleSheet(f"color:{COLORS['primary_dark']}; font-weight:700;")
        va.addWidget(self._lbl_sal_primes_tot)

        abar = QHBoxLayout()
        abar.addWidget(self._small_btn("💾 Appliquer à ce salarié", COLORS['success'], self._apply_primes_to_current_salarie))
        abar.addWidget(self._small_btn("👥 Appliquer « Par défaut » à tous", COLORS['primary'], self._apply_default_primes_to_all))
        abar.addStretch()
        va.addLayout(abar)
        vl.addWidget(grp_ass, stretch=6)

        self._populate_primes_cat_table(DEFAULT_PRIMES_CATALOGUE)
        return w

    def _make_rubrique_combo(self, selected_key: str) -> QComboBox:
        from config_manager import RUBRIQUES_PRIMES
        cb = QComboBox()
        for k, lbl in RUBRIQUES_PRIMES:
            cb.addItem(lbl, userData=k)
        idx = cb.findData(selected_key)
        cb.setCurrentIndex(idx if idx >= 0 else cb.count() - 1)
        cb.currentIndexChanged.connect(self._on_primes_cat_combo_changed)
        return cb

    def _make_mode_calcul_combo(self, selected_mode: str) -> QComboBox:
        from config_manager import MODES_CALCUL_PRIMES
        cb = QComboBox()
        for k, lbl in MODES_CALCUL_PRIMES:
            cb.addItem(lbl, userData=k)
        idx = cb.findData(selected_mode)
        cb.setCurrentIndex(idx if idx >= 0 else 0)
        cb.currentIndexChanged.connect(self._on_primes_cat_combo_changed)
        return cb

    def _populate_primes_cat_table(self, catalogue: list[dict]):
        from config_manager import infer_mode_calcul_prime
        self._updating_primes_cat = True
        try:
            t = self._primes_cat_table
            t.setRowCount(0)
            for item in catalogue:
                r = t.rowCount()
                t.insertRow(r)
                lib = str(item.get("libelle", "")).strip()
                code = str(item.get("code", "")).strip()
                rub = str(item.get("rubrique", "autres_primes")).strip()
                mode_c = infer_mode_calcul_prime(code, lib, str(item.get("mode_calcul", "") or ""))
                mnt = float(item.get("montant", 0.0) or 0.0)
                soumis_c = bool(item.get("soumis_cnss", True))
                imp_c = bool(item.get("imposable", True))
                par_def = bool(item.get("par_defaut", False))

                it_lib = QTableWidgetItem(lib)
                it_lib.setData(Qt.ItemDataRole.UserRole, code)
                t.setItem(r, 0, it_lib)

                t.setCellWidget(r, 1, self._make_rubrique_combo(rub))
                t.setCellWidget(r, 2, self._make_mode_calcul_combo(mode_c))

                it_mnt = QTableWidgetItem(f"{mnt:.3f}")
                it_mnt.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                t.setItem(r, 3, it_mnt)

                for col_chk, val_chk, tip_chk in (
                    (4, soumis_c, "Cocher si cette prime est assujettie aux cotisations CNSS"),
                    (5, imp_c, "Cocher si cette prime est imposable à l'IRPP / CSS"),
                    (6, par_def, "Cocher pour attribuer cette prime par défaut"),
                ):
                    it_chk = QTableWidgetItem("")
                    it_chk.setFlags(
                        Qt.ItemFlag.ItemIsSelectable
                        | Qt.ItemFlag.ItemIsEnabled
                        | Qt.ItemFlag.ItemIsUserCheckable
                    )
                    it_chk.setCheckState(Qt.CheckState.Checked if val_chk else Qt.CheckState.Unchecked)
                    it_chk.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    it_chk.setToolTip(tip_chk)
                    t.setItem(r, col_chk, it_chk)
        finally:
            self._updating_primes_cat = False

    def _collect_primes_catalogue(self) -> list[dict]:
        from config_manager import slugify_prime_code
        if not hasattr(self, "_primes_cat_table"):
            return []
        t = self._primes_cat_table
        out: list[dict] = []
        seen: set[str] = set()
        for r in range(t.rowCount()):
            it_lib = t.item(r, 0)
            lib = (it_lib.text() if it_lib else "").strip()
            if not lib:
                continue
            code = str(it_lib.data(Qt.ItemDataRole.UserRole) or "").strip() if it_lib else ""
            if not code:
                code = slugify_prime_code(lib)
            base_code = code
            n = 2
            while code in seen:
                code = f"{base_code}_{n}"
                n += 1
            seen.add(code)

            cb = t.cellWidget(r, 1)
            rub = str(cb.currentData() or "autres_primes") if isinstance(cb, QComboBox) else "autres_primes"

            cb_mode = t.cellWidget(r, 2)
            mode_c = str(cb_mode.currentData() or "PRORATA_PAYE") if isinstance(cb_mode, QComboBox) else "PRORATA_PAYE"

            it_mnt = t.item(r, 3)
            raw_m = (it_mnt.text() if it_mnt else "0").replace(" ", "").replace("DT", "").replace("D", "").replace(",", ".")
            try:
                mnt = round(max(0.0, float(raw_m or 0.0)), 3)
            except ValueError:
                mnt = 0.0

            it_cnss = t.item(r, 4)
            soumis_c = (it_cnss.checkState() == Qt.CheckState.Checked) if it_cnss is not None else True
            it_imp = t.item(r, 5)
            imp_c = (it_imp.checkState() == Qt.CheckState.Checked) if it_imp is not None else True
            it_def = t.item(r, 6)
            par_def = (it_def.checkState() == Qt.CheckState.Checked) if it_def is not None else False
            out.append({
                "code": code,
                "libelle": lib,
                "rubrique": rub,
                "mode_calcul": mode_c,
                "montant": mnt,
                "soumis_cnss": soumis_c,
                "imposable": imp_c,
                "par_defaut": par_def,
            })
        return out

    def _save_primes_catalogue_now(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="parametres"):
            return
        from config_manager import save_primes_catalogue
        cat = self._collect_primes_catalogue()
        save_primes_catalogue(cat)
        self._refresh_sal_primes_table()
        styled_info(
            self,
            "Catalogue des primes enregistré ✅",
            f"{len(cat)} prime(s) enregistrée(s) avec leurs formules de calcul et régimes CNSS/IRPP.",
        )

    def _add_prime_cat_row(self):
        self._updating_primes_cat = True
        try:
            t = self._primes_cat_table
            r = t.rowCount()
            t.insertRow(r)
            it_lib = QTableWidgetItem("Nouvelle prime")
            it_lib.setData(Qt.ItemDataRole.UserRole, "")
            t.setItem(r, 0, it_lib)
            t.setCellWidget(r, 1, self._make_rubrique_combo("autres_primes"))
            t.setCellWidget(r, 2, self._make_mode_calcul_combo("PRORATA_PAYE"))
            it_mnt = QTableWidgetItem("0.000")
            it_mnt.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            t.setItem(r, 3, it_mnt)
            for col_chk, val_chk in ((4, True), (5, True), (6, False)):
                it_chk = QTableWidgetItem("")
                it_chk.setFlags(
                    Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
                )
                it_chk.setCheckState(Qt.CheckState.Checked if val_chk else Qt.CheckState.Unchecked)
                it_chk.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                t.setItem(r, col_chk, it_chk)
        finally:
            self._updating_primes_cat = False
        self._primes_cat_table.setCurrentCell(r, 0)
        it_first = self._primes_cat_table.item(r, 0)
        if it_first is not None:
            self._primes_cat_table.editItem(it_first)
        self._refresh_sal_primes_table()
        if hasattr(self, "_dirty_tracker"):
            self._dirty_tracker.mark_dirty()

    def _del_prime_cat_row(self):
        r = self._primes_cat_table.currentRow()
        if r >= 0:
            self._primes_cat_table.removeRow(r)
            self._refresh_sal_primes_table()
            if hasattr(self, "_dirty_tracker"):
                self._dirty_tracker.mark_dirty()

    def _reset_primes_cat_default(self):
        from config_manager import DEFAULT_PRIMES_CATALOGUE
        self._populate_primes_cat_table(DEFAULT_PRIMES_CATALOGUE)
        self._refresh_sal_primes_table()
        if hasattr(self, "_dirty_tracker"):
            self._dirty_tracker.mark_dirty()

    def _on_primes_cat_combo_changed(self):
        if getattr(self, "_updating_primes_cat", False):
            return
        self._refresh_sal_primes_table()
        if hasattr(self, "_dirty_tracker"):
            self._dirty_tracker.mark_dirty()

    def _on_primes_cat_changed(self, item: QTableWidgetItem):
        if getattr(self, "_updating_primes_cat", False):
            return
        if item.column() == 3:
            raw = item.text().replace(" ", "").replace("DT", "").replace("D", "").replace(",", ".")
            try:
                val = round(max(0.0, float(raw or 0.0)), 3)
            except ValueError:
                val = 0.0
            self._updating_primes_cat = True
            try:
                item.setText(f"{val:.3f}")
            finally:
                self._updating_primes_cat = False
        self._refresh_sal_primes_table()
        if hasattr(self, "_dirty_tracker"):
            self._dirty_tracker.mark_dirty()

    def _load_salaries_for_primes(self):
        if not hasattr(self, "_cb_prime_sal") or not self.db_manager:
            return
        prev_tid = self._cb_prime_sal.currentData()
        if isinstance(prev_tid, dict):
            prev_tid = prev_tid.get("id")
        self._cb_prime_sal.blockSignals(True)
        self._cb_prime_sal.clear()
        try:
            from sqlalchemy import and_, or_
            from models import Tiers, TypeTiers, tiers_role_filter
            with self._db_session() as s:
                q = s.query(Tiers).filter(tiers_role_filter(TypeTiers.SALARIE))
                if self.current_societe is not None and getattr(self.current_societe, "id", None) is not None:
                    sid = int(self.current_societe.id)
                    q = q.filter(
                        or_(
                            Tiers.salarie_societe_id == sid,
                            and_(Tiers.salarie_societe_id.is_(None), Tiers.societe_id == sid),
                        )
                    )
                salaries = q.order_by(Tiers.nom).all()
                restore_idx = 0
                for idx, t in enumerate(salaries):
                    p_tr = float(getattr(t, "prime_transport", 0.0) or 0.0)
                    p_pr = float(getattr(t, "prime_presence", 0.0) or 0.0)
                    p_rd = float(getattr(t, "prime_rendement", 0.0) or 0.0)
                    p_an = float(getattr(t, "prime_anciennete", 0.0) or 0.0)
                    p_au = float(getattr(t, "autres_primes", 0.0) or 0.0)
                    tot_p = round(p_tr + p_pr + p_rd + p_an + p_au, 3)
                    poste = str(getattr(t, "poste_salarie", "") or "").strip()
                    tag_inactif = " [Sorti]" if getattr(t, "salarie_actif", True) is False else ""
                    meta = f"{poste} · " if poste else ""
                    self._cb_prime_sal.addItem(
                        f"{t.nom}{tag_inactif} ({meta}Primes : {tot_p:,.3f} DT)",
                        userData={
                            "id": int(t.id),
                            "nom": t.nom or "",
                            "prime_transport": p_tr,
                            "prime_presence": p_pr,
                            "prime_rendement": p_rd,
                            "prime_anciennete": p_an,
                            "autres_primes": p_au,
                        },
                    )
                    if prev_tid is not None and int(t.id) == int(prev_tid):
                        restore_idx = idx
                if self._cb_prime_sal.count() > 0:
                    self._cb_prime_sal.setCurrentIndex(restore_idx)
        except Exception as e:
            logger.warning(f"_load_salaries_for_primes: {e}")
        finally:
            self._cb_prime_sal.blockSignals(False)
        self._refresh_sal_primes_table()

    def _on_prime_salarie_selected(self):
        self._refresh_sal_primes_table()

    def _refresh_sal_primes_table(self):
        if not hasattr(self, "_sal_primes_table") or not hasattr(self, "_cb_prime_sal"):
            return
        from config_manager import RUBRIQUES_PRIMES, get_primes_salarie

        rub_labels = dict(RUBRIQUES_PRIMES)
        cat = self._collect_primes_catalogue()
        sdata = self._cb_prime_sal.currentData()

        assigned_by_code: dict[str, dict] = {}
        has_saved_assignment = False
        if isinstance(sdata, dict) and sdata.get("id") is not None:
            saved_list = get_primes_salarie(int(sdata["id"]))
            if saved_list:
                has_saved_assignment = True
                for sp in saved_list:
                    c_k = str(sp.get("code", "")).strip()
                    if c_k:
                        assigned_by_code[c_k] = sp

        self._updating_sal_primes = True
        try:
            t = self._sal_primes_table
            t.setRowCount(0)
            used_rub_fallback: set[str] = set()
            for item in cat:
                r = t.rowCount()
                t.insertRow(r)
                code = item["code"]
                lib = item["libelle"]
                rub = item["rubrique"]
                def_mnt = float(item["montant"] or 0.0)

                if has_saved_assignment:
                    if code in assigned_by_code:
                        checked = True
                        mnt_val = float(assigned_by_code[code].get("montant", def_mnt) or 0.0)
                    else:
                        checked = False
                        mnt_val = def_mnt
                elif isinstance(sdata, dict):
                    # Première ouverture pour ce salarié : reprendre les primes existantes de sa fiche Tiers
                    tiers_rub_val = float(sdata.get(rub, 0.0) or 0.0)
                    if tiers_rub_val > 0.0 and rub not in used_rub_fallback and (code == rub or item["par_defaut"]):
                        checked = True
                        mnt_val = tiers_rub_val
                        used_rub_fallback.add(rub)
                    else:
                        checked = False
                        mnt_val = def_mnt
                else:
                    checked = bool(item["par_defaut"])
                    mnt_val = def_mnt

                it_chk = QTableWidgetItem("")
                it_chk.setFlags(
                    Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
                )
                it_chk.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
                it_chk.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it_chk.setData(
                    Qt.ItemDataRole.UserRole,
                    {
                        "code": code,
                        "libelle": lib,
                        "rubrique": rub,
                        "mode_calcul": item.get("mode_calcul", "PRORATA_PAYE"),
                        "soumis_cnss": bool(item.get("soumis_cnss", True)),
                        "imposable": bool(item.get("imposable", True)),
                    },
                )
                t.setItem(r, 0, it_chk)

                it_lib = QTableWidgetItem(lib)
                it_lib.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
                t.setItem(r, 1, it_lib)

                mode_short = {
                    "PRORATA_PAYE": "Jrs payés",
                    "JOURS_TRAVAILLES_SEULEMENT": "Jrs trav. seuls",
                    "JOURNALIER_TRAVAILLE": "DT/j × Jrs trav.",
                    "FORFAIT_FIXE": "Forfait fixe",
                }.get(str(item.get("mode_calcul", "PRORATA_PAYE")), "Jrs payés")
                it_rub = QTableWidgetItem(f"{rub_labels.get(rub, rub)} · {mode_short}")
                it_rub.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
                t.setItem(r, 2, it_rub)

                reg_tags = []
                reg_tags.append("CNSS" if item.get("soumis_cnss", True) else "Hors CNSS")
                reg_tags.append("IRPP" if item.get("imposable", True) else "Non imp.")
                it_reg = QTableWidgetItem(" · ".join(reg_tags))
                it_reg.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
                it_reg.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                t.setItem(r, 3, it_reg)

                it_mnt = QTableWidgetItem(f"{mnt_val:.3f}")
                it_mnt.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                t.setItem(r, 4, it_mnt)
        finally:
            self._updating_sal_primes = False
        self._update_sal_primes_total_label()

    def _collect_current_sal_primes(self) -> list[dict]:
        out: list[dict] = []
        if not hasattr(self, "_sal_primes_table"):
            return out
        t = self._sal_primes_table
        for r in range(t.rowCount()):
            it_chk = t.item(r, 0)
            if it_chk is None or it_chk.checkState() != Qt.CheckState.Checked:
                continue
            meta = it_chk.data(Qt.ItemDataRole.UserRole)
            if not isinstance(meta, dict):
                continue
            it_mnt = t.item(r, 4)
            raw = (it_mnt.text() if it_mnt else "0").replace(" ", "").replace("DT", "").replace("D", "").replace(",", ".")
            try:
                mnt = round(max(0.0, float(raw or 0.0)), 3)
            except ValueError:
                mnt = 0.0
            out.append({
                "code": meta["code"],
                "libelle": meta["libelle"],
                "rubrique": meta["rubrique"],
                "mode_calcul": meta.get("mode_calcul", "PRORATA_PAYE"),
                "soumis_cnss": bool(meta.get("soumis_cnss", True)),
                "imposable": bool(meta.get("imposable", True)),
                "montant": mnt,
            })
        return out

    def _update_sal_primes_total_label(self):
        if not hasattr(self, "_lbl_sal_primes_tot"):
            return
        from config_manager import agreger_primes_par_rubrique
        agg = agreger_primes_par_rubrique(self._collect_current_sal_primes())
        parts = []
        for k, short in (
            ("prime_transport", "Transport"),
            ("prime_presence", "Présence"),
            ("prime_rendement", "Rendement"),
            ("prime_anciennete", "Ancienneté"),
            ("autres_primes", "Autres"),
        ):
            if agg[k] > 0.0:
                parts.append(f"{short} : {agg[k]:,.3f}")
        detail = f"  ({' · '.join(parts)})" if parts else ""
        self._lbl_sal_primes_tot.setText(f"Total primes attribuées : {agg['total']:,.3f} DT{detail}")

    def _on_sal_prime_item_changed(self, item: QTableWidgetItem):
        if getattr(self, "_updating_sal_primes", False):
            return
        if item.column() == 4:
            raw = item.text().replace(" ", "").replace("DT", "").replace("D", "").replace(",", ".")
            try:
                val = round(max(0.0, float(raw or 0.0)), 3)
            except ValueError:
                val = 0.0
            self._updating_sal_primes = True
            try:
                item.setText(f"{val:.3f}")
                # Cocher automatiquement la prime si l'utilisateur saisit un montant > 0
                if val > 0.0:
                    it_chk = self._sal_primes_table.item(item.row(), 0)
                    if it_chk is not None and it_chk.checkState() != Qt.CheckState.Checked:
                        it_chk.setCheckState(Qt.CheckState.Checked)
            finally:
                self._updating_sal_primes = False
        self._update_sal_primes_total_label()

    def _apply_primes_to_current_salarie(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="parametres"):
            return
        from config_manager import save_primes_catalogue, save_primes_salarie, agreger_primes_par_rubrique
        sdata = self._cb_prime_sal.currentData() if hasattr(self, "_cb_prime_sal") else None
        if not isinstance(sdata, dict) or sdata.get("id") is None:
            styled_warning(self, "Aucun salarié", "Sélectionnez d'abord un salarié.")
            return
        tid = int(sdata["id"])
        nom = sdata.get("nom", "")
        cat = self._collect_primes_catalogue()
        chosen = self._collect_current_sal_primes()
        agg = agreger_primes_par_rubrique(chosen)
        try:
            save_primes_catalogue(cat)
            save_primes_salarie(tid, chosen)
            if self.db_manager:
                from models import Tiers
                with self._db_session() as s:
                    t_obj = s.get(Tiers, tid)
                    if t_obj is not None:
                        t_obj.prime_transport = agg["prime_transport"]
                        t_obj.prime_presence = agg["prime_presence"]
                        t_obj.prime_rendement = agg["prime_rendement"]
                        t_obj.prime_anciennete = agg["prime_anciennete"]
                        t_obj.autres_primes = agg["autres_primes"]
            self._load_salaries_for_primes()
            styled_info(
                self,
                "Primes attribuées ✅",
                f"Les primes de <b>{nom}</b> ont été enregistrées et reportées sur sa fiche Tiers :\n\n"
                f"• Transport : {agg['prime_transport']:,.3f} DT\n"
                f"• Présence : {agg['prime_presence']:,.3f} DT\n"
                f"• Rendement : {agg['prime_rendement']:,.3f} DT\n"
                f"• Ancienneté : {agg['prime_anciennete']:,.3f} DT\n"
                f"• Autres Primes : {agg['autres_primes']:,.3f} DT\n"
                f"• Total : {agg['total']:,.3f} DT\n\n"
                "Dans le Journal de Paie, cliquez sur « 🔄 Recalculer la paie » pour mettre à jour le mois ouvert.",
            )
        except Exception as e:
            styled_critical(self, "Erreur", f"Impossible d'enregistrer les primes du salarié :\n{e}")

    def _apply_default_primes_to_all(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="parametres"):
            return
        from config_manager import save_primes_catalogue, save_primes_salarie, agreger_primes_par_rubrique
        if not self.db_manager:
            return
        cat = self._collect_primes_catalogue()
        def_primes = [
            {
                "code": p["code"],
                "libelle": p["libelle"],
                "rubrique": p["rubrique"],
                "mode_calcul": p.get("mode_calcul", "PRORATA_PAYE"),
                "soumis_cnss": bool(p.get("soumis_cnss", True)),
                "imposable": bool(p.get("imposable", True)),
                "montant": p["montant"],
            }
            for p in cat if p.get("par_defaut") and float(p.get("montant", 0.0) or 0.0) > 0.0
        ]
        if not def_primes:
            styled_warning(
                self,
                "Aucune prime par défaut",
                "Cochez « Par défaut » et saisissez un montant > 0 sur au moins une prime du catalogue.",
            )
            return
        agg = agreger_primes_par_rubrique(def_primes)
        soc_lbl = getattr(self.current_societe, "raison_sociale", None) or "toutes les sociétés"
        if not styled_question(
            self,
            "Appliquer les primes par défaut ?",
            f"Appliquer les <b>{len(def_primes)} prime(s) par défaut</b> (Total : <b>{agg['total']:,.3f} DT</b>) "
            f"aux salariés actifs de <b>{soc_lbl}</b> ?\n\n"
            "• Les salariés qui n'ont pas encore de primes renseignées (0 DT) recevront ces montants.\n"
            "• Cliquez sur « Oui » pour continuer.",
        ):
            return
        overwrite = styled_question(
            self,
            "Écraser les primes existantes ?",
            "Voulez-vous aussi <b>remplacer</b> les primes des salariés qui en ont déjà ?\n\n"
            "• <b>Oui</b> : applique ces primes par défaut à <b>tous</b> les salariés actifs.\n"
            "• <b>Non</b> : complète <b>uniquement</b> les salariés qui sont actuellement à 0,000 DT de primes.",
        )
        try:
            save_primes_catalogue(cat)
            from sqlalchemy import and_, or_
            from models import Tiers, TypeTiers, tiers_role_filter
            updated = 0
            with self._db_session() as s:
                q = s.query(Tiers).filter(tiers_role_filter(TypeTiers.SALARIE))
                if self.current_societe is not None and getattr(self.current_societe, "id", None) is not None:
                    sid = int(self.current_societe.id)
                    q = q.filter(
                        or_(
                            Tiers.salarie_societe_id == sid,
                            and_(Tiers.salarie_societe_id.is_(None), Tiers.societe_id == sid),
                        )
                    )
                for t_obj in q.all():
                    if getattr(t_obj, "salarie_actif", True) is False:
                        continue
                    cur_tot = round(
                        float(getattr(t_obj, "prime_transport", 0.0) or 0.0)
                        + float(getattr(t_obj, "prime_presence", 0.0) or 0.0)
                        + float(getattr(t_obj, "prime_rendement", 0.0) or 0.0)
                        + float(getattr(t_obj, "prime_anciennete", 0.0) or 0.0)
                        + float(getattr(t_obj, "autres_primes", 0.0) or 0.0),
                        3,
                    )
                    if not overwrite and cur_tot > 0.0:
                        continue
                    t_obj.prime_transport = agg["prime_transport"]
                    t_obj.prime_presence = agg["prime_presence"]
                    t_obj.prime_rendement = agg["prime_rendement"]
                    t_obj.prime_anciennete = agg["prime_anciennete"]
                    t_obj.autres_primes = agg["autres_primes"]
                    save_primes_salarie(int(t_obj.id), def_primes)
                    updated += 1
            self._load_salaries_for_primes()
            styled_info(
                self,
                "Primes appliquées ✅",
                f"✅ {updated} salarié(s) mis à jour avec les primes par défaut ({agg['total']:,.3f} DT).\n"
                "Vous pouvez maintenant ajuster individuellement n'importe quel salarié ci-dessus, "
                "puis cliquer sur « 🔄 Recalculer la paie » dans le Journal de Paie.",
            )
        except Exception as e:
            styled_critical(self, "Erreur", f"Impossible d'appliquer les primes :\n{e}")


    # ── Onglet Retenues ───────────────────────────────────────────────────────
    def _build_retenues_tab(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(16, 12, 16, 12)

        info = QLabel(
            "ℹ️ Codes de retenues initialisés par défaut pour chaque nouvelle déclaration."
        )
        info.setWordWrap(True)
        info.setStyleSheet(f"color:{COLORS['info']}; font-style:italic;")
        vl.addWidget(info)

        self._ret_table = QTableWidget(0, 3)
        self._ret_table.setHorizontalHeaderLabels(["Code", "Intitulé", "Taux (%)"])
        self._ret_table.horizontalHeader().setStretchLastSection(True)
        self._ret_table.setAlternatingRowColors(True)
        self._ret_table.verticalHeader().setVisible(False)
        self._ret_table.setColumnWidth(0, 60)
        self._ret_table.setColumnWidth(1, 250)
        vl.addWidget(self._ret_table, stretch=1)

        btn_bar = QHBoxLayout()
        btn_add = self._small_btn("➕ Ajouter", COLORS['success'], self._add_retenue)
        btn_del = self._small_btn("🗑 Supprimer", COLORS['error'],   self._del_retenue)
        btn_rst = self._small_btn("↺ Codes officiels DGI", COLORS['primary'], self._load_default_retenues)
        btn_bar.addWidget(btn_add)
        btn_bar.addWidget(btn_del)
        btn_bar.addStretch()
        btn_bar.addWidget(btn_rst)
        vl.addLayout(btn_bar)

        # Charger les défauts officiels DGI
        self._load_default_retenues()
        return w

    def _load_default_retenues(self):
        defaults = [
            (1,  "Traitements, salaires et pensions (IRPP)",         0.0),
            (3,  "Contribution Sociale de Solidarité (CSS salaires)", 0.5),
            (4,  "Loyers servis aux personnes physiques",           10.0),
            (5,  "Loyers servis aux personnes morales",             10.0),
            (8,  "Honoraires BNC (régime forfaitaire)",             10.0),
            (9,  "Honoraires BNC (régime réel)",                     3.0),
            (29, "Marchés ≥ 1 000 DT TTC (IS 15%)",                  1.0),
            (30, "Marchés ≥ 1 000 DT TTC (IS 10%)",                  0.5),
            (32, "Marchés ≥ 1 000 DT TTC (autres personnes)",        1.5),
        ]
        self._populate_retenues_table(defaults)

    def _populate_retenues_table(self, rows: list[tuple[int, str, float]]):
        t = self._ret_table
        t.setRowCount(0)
        for code, intitule, taux in rows:
            r = t.rowCount(); t.insertRow(r)
            t.setItem(r, 0, QTableWidgetItem(str(code)))
            t.setItem(r, 1, QTableWidgetItem(intitule))
            t.setItem(r, 2, QTableWidgetItem(f"{taux:.2f}"))

    def _add_retenue(self):
        r = self._ret_table.rowCount()
        self._ret_table.insertRow(r)
        self._ret_table.setItem(r, 0, QTableWidgetItem("0"))
        self._ret_table.setItem(r, 1, QTableWidgetItem("Nouvelle retenue"))
        self._ret_table.setItem(r, 2, QTableWidgetItem("0.0"))

    def _del_retenue(self):
        row = self._ret_table.currentRow()
        if row >= 0:
            self._ret_table.removeRow(row)

    # ── Onglet Défalcation TCL par municipalité ──────────────────────────────
    def _build_tcl_repartition_tab(self) -> QWidget:
        from tunisia_municipalities import configure_gouvernorat_municipalite_combos

        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(14, 12, 14, 12)
        vl.setSpacing(10)

        dossier_nom = (
            getattr(self.current_societe, "raison_sociale", None)
            if self.current_societe else None
        )
        if dossier_nom:
            lbl_info = QLabel(
                f"🏛️  Dossier actif : <b>{dossier_nom}</b><br>"
                "Définissez ici la clé de répartition (%) du chiffre d'affaires TCL entre "
                "plusieurs municipalités. Ce paramétrage est rappelé automatiquement "
                "d'une déclaration mensuelle à l'autre."
            )
        else:
            lbl_info = QLabel(
                "🏛️  Aucun dossier actif sélectionné — les paramètres par défaut globaux "
                "seront enregistrés."
            )
        lbl_info.setWordWrap(True)
        lbl_info.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:9pt;")
        vl.addWidget(lbl_info)

        # Méthode de répartition par défaut
        from PySide6.QtWidgets import QSizePolicy
        meth_bar = QHBoxLayout()
        meth_bar.setSpacing(10)
        lbl_meth = QLabel("<b>Méthode de répartition :</b>")
        lbl_meth.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        meth_bar.addWidget(lbl_meth)
        self._tcl_def_methode = QComboBox()
        self._tcl_def_methode.setMinimumWidth(380)
        self._tcl_def_methode.addItem("📊 Par Chiffre d'affaires (%) — Section 2 Page 11", "ca")
        self._tcl_def_methode.addItem("📐 Par Superficie couverte (m²) — Section 1 Page 11", "superficie")
        self._tcl_def_methode.currentIndexChanged.connect(self._on_tcl_def_methode_changed)
        meth_bar.addWidget(self._tcl_def_methode, stretch=1)
        vl.addLayout(meth_bar)

        # Barre d'ajout rapide
        add_bar = QHBoxLayout()
        add_bar.addWidget(QLabel("Gouvernorat :"))
        self._tcl_def_gouv_combo = QComboBox()
        self._tcl_def_gouv_combo.setMinimumWidth(155)
        add_bar.addWidget(self._tcl_def_gouv_combo)

        add_bar.addWidget(QLabel("Municipalité :"))
        self._tcl_def_combo = QComboBox()
        self._tcl_def_combo.setMinimumWidth(180)
        configure_gouvernorat_municipalite_combos(self._tcl_def_gouv_combo, self._tcl_def_combo)
        add_bar.addWidget(self._tcl_def_combo, stretch=1)

        self._tcl_def_val_lbl = QLabel("Part (%) :")
        add_bar.addWidget(self._tcl_def_val_lbl)
        self._tcl_def_pct = QDoubleSpinBox()
        self._tcl_def_pct.setRange(0.0, 100.0)
        self._tcl_def_pct.setDecimals(2)
        self._tcl_def_pct.setSuffix(" %")
        self._tcl_def_pct.setMinimumWidth(105)
        add_bar.addWidget(self._tcl_def_pct)

        self._btn_tcl_def_reste = QPushButton("⚖️  Solde %")
        self._btn_tcl_def_reste.setToolTip("Remplir automatiquement le pourcentage restant jusqu'à 100 %")
        self._btn_tcl_def_reste.setStyleSheet(
            f"background:{COLORS['info']};color:white;border-radius:6px;padding:5px 10px;font-weight:600;")
        self._btn_tcl_def_reste.clicked.connect(self._fill_tcl_pct_reste)
        add_bar.addWidget(self._btn_tcl_def_reste)

        self._tcl_def_principal_chk = QCheckBox("⭐ Principal")
        self._tcl_def_principal_chk.setToolTip(
            "Cocher pour désigner cette municipalité comme établissement principal (code 0 — Page 11)"
        )
        add_bar.addWidget(self._tcl_def_principal_chk)

        btn_add = QPushButton("➕  Ajouter")
        btn_add.setStyleSheet(
            f"background:{COLORS['primary']};color:white;border-radius:6px;padding:5px 12px;font-weight:600;")
        btn_add.clicked.connect(self._add_tcl_def_mun)
        add_bar.addWidget(btn_add)
        vl.addLayout(add_bar)

        # Tableau municipalités + établissement principal + code + gouvernorat + (% ou m²)
        self._updating_tcl_def = False
        self._tcl_def_table = QTableWidget(0, 5)
        self._tcl_def_table.setHorizontalHeaderLabels([
            "Étab.", "Code", "Gouvernorat", "Municipalité / Commune", "Part (%)"
        ])
        self._tcl_def_table.setAlternatingRowColors(True)
        self._tcl_def_table.verticalHeader().setVisible(False)
        hdr = self._tcl_def_table.horizontalHeader()
        self._tcl_def_table.setColumnWidth(0, 108)
        self._tcl_def_table.setColumnWidth(1, 60)
        self._tcl_def_table.setColumnWidth(2, 115)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self._tcl_def_table.setColumnWidth(4, 135)
        self._tcl_def_table.itemChanged.connect(self._on_tcl_def_item_changed)
        vl.addWidget(self._tcl_def_table, stretch=1)

        # Actions tableau
        act_bar = QHBoxLayout()
        btn_prin = QPushButton("⭐  Définir principal")
        btn_prin.setToolTip("Définir la ligne sélectionnée comme établissement principal (code 0)")
        btn_prin.setStyleSheet(
            "background:#0F766E;color:white;border-radius:6px;padding:5px 12px;font-weight:600;")
        btn_prin.clicked.connect(self._set_tcl_def_principal)
        act_bar.addWidget(btn_prin)

        btn_del = QPushButton("🗑  Supprimer")
        btn_del.setStyleSheet(
            f"background:{COLORS['error']};color:white;border-radius:6px;padding:5px 12px;font-weight:600;")
        btn_del.clicked.connect(self._del_tcl_def_mun)
        act_bar.addWidget(btn_del)

        btn_clr = QPushButton("🗑  Tout effacer")
        btn_clr.setStyleSheet(
            f"background:{COLORS['warning']};color:white;border-radius:6px;padding:5px 12px;font-weight:600;")
        btn_clr.clicked.connect(self._clear_tcl_def_mun)
        act_bar.addWidget(btn_clr)
        act_bar.addStretch()
        vl.addLayout(act_bar)

        self._tcl_def_status_lbl = QLabel("Aucune défalcation configurée (établissement unique).")
        self._tcl_def_status_lbl.setStyleSheet(
            f"color:{COLORS['text_secondary']}; font-weight:600; padding:4px 2px;")
        vl.addWidget(self._tcl_def_status_lbl)
        return w

    def _current_tcl_def_methode(self) -> str:
        if hasattr(self, "_tcl_def_methode"):
            return str(self._tcl_def_methode.currentData() or "ca")
        return "ca"

    @Slot(int)
    def _on_tcl_def_methode_changed(self, _idx: int = 0):
        is_surf = (self._current_tcl_def_methode() == "superficie")
        if hasattr(self, "_tcl_def_val_lbl"):
            self._tcl_def_val_lbl.setText("Superficie (m²) :" if is_surf else "Part (%) :")
        if hasattr(self, "_tcl_def_pct"):
            self._tcl_def_pct.setRange(0.0, 999_999.0 if is_surf else 100.0)
            self._tcl_def_pct.setSuffix(" m²" if is_surf else " %")
        if hasattr(self, "_btn_tcl_def_reste"):
            self._btn_tcl_def_reste.setVisible(not is_surf)
        if hasattr(self, "_tcl_def_table"):
            self._tcl_def_table.setHorizontalHeaderLabels([
                "Étab.",
                "Code",
                "Gouvernorat",
                "Municipalité / Commune",
                "Superficie (m²)" if is_surf else "Part (%)",
            ])
        self._update_tcl_def_status()
        if hasattr(self, "_dirty_tracker"):
            self._dirty_tracker.mark_dirty()

    def _refresh_tcl_def_etab_labels(self):
        """Met à jour les libellés Étab. (⭐ Principal (0) vs Secondaire (1, 2...))."""
        t = self._tcl_def_table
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
        self._updating_tcl_def = True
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
                    it0.setText(f"Secondaire ({sec})")
                    sec += 1
        finally:
            self._updating_tcl_def = False

    def _insert_tcl_def_row(self, mun: str, val: float, est_principal: bool = False):
        from tunisia_municipalities import lookup_municipalite_info
        info = lookup_municipalite_info(mun)
        t = self._tcl_def_table
        r = t.rowCount()
        t.insertRow(r)
        is_p = est_principal or (r == 0)
        it_e = QTableWidgetItem("⭐ Principal (0)" if is_p else f"Secondaire ({r})")
        it_e.setData(Qt.ItemDataRole.UserRole, is_p)
        it_e.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        it_e.setFlags(it_e.flags() & ~Qt.ItemFlag.ItemIsEditable)
        t.setItem(r, 0, it_e)
        it_c = QTableWidgetItem(info["code_municipalite"])
        it_c.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        it_c.setFlags(it_c.flags() & ~Qt.ItemFlag.ItemIsEditable)
        t.setItem(r, 1, it_c)
        it_g = QTableWidgetItem(info["gouvernorat"])
        it_g.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        it_g.setFlags(it_g.flags() & ~Qt.ItemFlag.ItemIsEditable)
        t.setItem(r, 2, it_g)
        it_m = QTableWidgetItem(mun)
        it_m.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        t.setItem(r, 3, it_m)
        it_p = QTableWidgetItem(f"{val:.2f}")
        it_p.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        t.setItem(r, 4, it_p)

    def _collect_tcl_def_rows(self) -> list[dict]:
        from tunisia_municipalities import lookup_municipalite_info
        rows: list[dict] = []
        if not hasattr(self, "_tcl_def_table"):
            return rows
        is_surf = (self._current_tcl_def_methode() == "superficie")
        for r in range(self._tcl_def_table.rowCount()):
            it_e = self._tcl_def_table.item(r, 0)
            it_c = self._tcl_def_table.item(r, 1)
            it_g = self._tcl_def_table.item(r, 2)
            it_m = self._tcl_def_table.item(r, 3)
            it_p = self._tcl_def_table.item(r, 4)
            is_p = bool(it_e.data(Qt.ItemDataRole.UserRole)) if it_e else (r == 0)
            mun = (it_m.text() if it_m else "").strip()
            info = lookup_municipalite_info(mun)
            code_m = (it_c.text() if it_c else "").strip() or info["code_municipalite"]
            gouv_m = (it_g.text() if it_g else "").strip() or info["gouvernorat"]
            raw_p = (it_p.text() if it_p else "0").replace("%", "").replace("m²", "").replace(" ", "").replace(",", ".")
            try:
                val = max(0.0, float(raw_p))
                if not is_surf:
                    val = min(100.0, val)
            except ValueError:
                val = 0.0
            if mun or val > 0:
                if is_surf:
                    rows.append({
                        "est_principal": is_p,
                        "code_municipalite": code_m,
                        "gouvernorat": gouv_m,
                        "municipalite": mun,
                        "superficie": round(val, 2),
                    })
                else:
                    rows.append({
                        "est_principal": is_p,
                        "code_municipalite": code_m,
                        "gouvernorat": gouv_m,
                        "municipalite": mun,
                        "pourcentage": round(val, 2),
                    })
        if is_surf and rows:
            tot_s = sum(r["superficie"] for r in rows)
            for r in rows:
                r["pourcentage"] = round((r["superficie"] / tot_s) * 100.0, 2) if tot_s > 0 else 0.0
        return rows

    def _update_tcl_def_status(self):
        if not hasattr(self, "_tcl_def_status_lbl"):
            return
        rows = self._collect_tcl_def_rows()
        if not rows:
            self._tcl_def_status_lbl.setText("Aucune défalcation configurée (établissement unique).")
            self._tcl_def_status_lbl.setStyleSheet(
                f"color:{COLORS['text_secondary']}; font-weight:600; padding:4px 2px;")
            return
        if self._current_tcl_def_methode() == "superficie":
            tot_s = round(sum(float(r.get("superficie", 0.0) or 0.0) for r in rows), 2)
            tot_s_txt = f"{tot_s:,.2f}".replace(",", " ")
            self._tcl_def_status_lbl.setText(
                f"✅  Superficie totale : {tot_s_txt} m² ({len(rows)} municipalité(s) — prorata automatique)")
            self._tcl_def_status_lbl.setStyleSheet(
                f"color:{COLORS['success']}; font-weight:700; padding:4px 2px;")
            return
        total_pct = round(sum(float(r.get("pourcentage", 0.0) or 0.0) for r in rows), 2)
        diff = round(total_pct - 100.0, 2)
        if abs(diff) <= 0.01:
            self._tcl_def_status_lbl.setText(
                f"✅  Répartition équilibrée : {total_pct:.2f} % ({len(rows)} municipalité(s))")
            self._tcl_def_status_lbl.setStyleSheet(
                f"color:{COLORS['success']}; font-weight:700; padding:4px 2px;")
        else:
            self._tcl_def_status_lbl.setText(
                f"⚠️  Total des parts : {total_pct:.2f} % (écart : {diff:+.2f} % par rapport à 100 %)")
            self._tcl_def_status_lbl.setStyleSheet(
                f"color:{COLORS['warning']}; font-weight:700; padding:4px 2px;")

    @Slot()
    def _fill_tcl_pct_reste(self):
        total_pct = sum(float(r.get("pourcentage", 0.0) or 0.0) for r in self._collect_tcl_def_rows())
        self._tcl_def_pct.setValue(round(max(0.0, 100.0 - total_pct), 2))

    @Slot()
    def _add_tcl_def_mun(self):
        is_surf = (self._current_tcl_def_methode() == "superficie")
        mun = self._tcl_def_combo.currentText().strip()
        val = round(self._tcl_def_pct.value(), 2)
        if not mun:
            styled_info(self, "Municipalité requise", "Veuillez sélectionner ou saisir une municipalité.")
            return
        if val <= 0:
            msg = "Veuillez saisir une superficie supérieure à 0 m²." if is_surf else "Veuillez saisir un pourcentage supérieur à 0 %."
            styled_info(self, "Valeur requise", msg)
            return
        is_prin = self._tcl_def_principal_chk.isChecked() if hasattr(self, "_tcl_def_principal_chk") else False
        self._updating_tcl_def = True
        try:
            if is_prin:
                for rr in range(self._tcl_def_table.rowCount()):
                    it_e0 = self._tcl_def_table.item(rr, 0)
                    if it_e0:
                        it_e0.setData(Qt.ItemDataRole.UserRole, False)
            merged = False
            for r in range(self._tcl_def_table.rowCount()):
                it_m = self._tcl_def_table.item(r, 3)
                if it_m and it_m.text().strip().lower() == mun.lower():
                    it1 = self._tcl_def_table.item(r, 4)
                    old_v = float((it1.text() if it1 else "0").replace("%", "").replace("m²", "").replace(",", "."))
                    new_v = (old_v + val) if is_surf else min(100.0, old_v + val)
                    if it1:
                        it1.setText(f"{new_v:.2f}")
                    if is_prin:
                        it_e = self._tcl_def_table.item(r, 0)
                        if it_e:
                            it_e.setData(Qt.ItemDataRole.UserRole, True)
                    merged = True
                    break
            if not merged:
                self._insert_tcl_def_row(mun, val, est_principal=is_prin)
        finally:
            self._updating_tcl_def = False
        self._refresh_tcl_def_etab_labels()
        self._tcl_def_combo.setCurrentText("")
        self._tcl_def_pct.setValue(0.0)
        if hasattr(self, "_tcl_def_principal_chk"):
            self._tcl_def_principal_chk.setChecked(False)
        self._update_tcl_def_status()
        if hasattr(self, "_dirty_tracker"):
            self._dirty_tracker.mark_dirty()

    @Slot()
    def _set_tcl_def_principal(self):
        r = self._tcl_def_table.currentRow()
        if r < 0:
            styled_info(self, "Sélection requise", "Veuillez sélectionner une municipalité dans le tableau.")
            return
        self._updating_tcl_def = True
        try:
            for i in range(self._tcl_def_table.rowCount()):
                it_e = self._tcl_def_table.item(i, 0)
                if it_e:
                    it_e.setData(Qt.ItemDataRole.UserRole, i == r)
        finally:
            self._updating_tcl_def = False
        self._refresh_tcl_def_etab_labels()
        if hasattr(self, "_dirty_tracker"):
            self._dirty_tracker.mark_dirty()

    @Slot()
    def _del_tcl_def_mun(self):
        r = self._tcl_def_table.currentRow()
        if r >= 0:
            self._tcl_def_table.removeRow(r)
            self._refresh_tcl_def_etab_labels()
            self._update_tcl_def_status()
            if hasattr(self, "_dirty_tracker"):
                self._dirty_tracker.mark_dirty()

    @Slot()
    def _clear_tcl_def_mun(self):
        if self._tcl_def_table.rowCount() == 0:
            return
        self._tcl_def_table.setRowCount(0)
        self._update_tcl_def_status()
        if hasattr(self, "_dirty_tracker"):
            self._dirty_tracker.mark_dirty()

    @Slot(QTableWidgetItem)
    def _on_tcl_def_item_changed(self, item: QTableWidgetItem):
        if getattr(self, "_updating_tcl_def", False):
            return
        is_surf = (self._current_tcl_def_methode() == "superficie")
        if item.column() == 3:
            from tunisia_municipalities import lookup_municipalite_info
            info = lookup_municipalite_info(item.text())
            self._updating_tcl_def = True
            try:
                it_c = self._tcl_def_table.item(item.row(), 1)
                it_g = self._tcl_def_table.item(item.row(), 2)
                if it_c:
                    it_c.setText(info["code_municipalite"])
                if it_g:
                    it_g.setText(info["gouvernorat"])
            finally:
                self._updating_tcl_def = False
        elif item.column() == 4:
            raw = item.text().replace("%", "").replace("m²", "").replace(" ", "").replace(",", ".")
            try:
                val = max(0.0, float(raw))
                if not is_surf:
                    val = min(100.0, val)
            except ValueError:
                val = 0.0
            self._updating_tcl_def = True
            try:
                item.setText(f"{val:.2f}")
            finally:
                self._updating_tcl_def = False
        self._update_tcl_def_status()
        if hasattr(self, "_dirty_tracker"):
            self._dirty_tracker.mark_dirty()

    def _load_tcl_repartition_config(self):
        if not hasattr(self, "_tcl_def_table"):
            return
        from tunisia_municipalities import parse_tcl_repartition_json
        raw_json = None
        if self.current_societe and self.db_manager:
            try:
                from models import Societe
                with self._db_session() as s:
                    soc = s.query(Societe).filter_by(id=self.current_societe.id).first()
                    if soc:
                        raw_json = getattr(soc, "tcl_repartition_defaut", None)
            except Exception as e:
                logger.warning(f"_load_tcl_repartition_config DB: {e}")
        if not raw_json:
            cfg_path = APP_DIR / "tcl_repartition_config.json"
            if os.path.exists(cfg_path):
                try:
                    with open(cfg_path, encoding="utf-8") as f:
                        raw_json = f.read()
                except Exception as e:
                    logger.warning(f"_load_tcl_repartition_config file: {e}")

        methode, rows = parse_tcl_repartition_json(raw_json)
        self._updating_tcl_def = True
        try:
            if hasattr(self, "_tcl_def_methode"):
                self._tcl_def_methode.blockSignals(True)
                idx = self._tcl_def_methode.findData(methode)
                if idx >= 0:
                    self._tcl_def_methode.setCurrentIndex(idx)
                self._tcl_def_methode.blockSignals(False)
                self._on_tcl_def_methode_changed()
            self._tcl_def_table.setRowCount(0)
            for rd in rows:
                mun = str(rd.get("municipalite", "") or "").strip()
                val = float(rd.get("superficie", 0.0) or 0.0) if methode == "superficie" else float(rd.get("pourcentage", 0.0) or 0.0)
                if mun or val > 0:
                    self._insert_tcl_def_row(mun, val, est_principal=bool(rd.get("est_principal", False)))
        except Exception as e:
            logger.warning(f"_load_tcl_repartition_config parse: {e}")
        finally:
            self._updating_tcl_def = False
        self._refresh_tcl_def_etab_labels()
        self._update_tcl_def_status()

    def _save_tcl_repartition_config(self):
        if not hasattr(self, "_tcl_def_table"):
            return
        rows = self._collect_tcl_def_rows()
        methode = self._current_tcl_def_methode()
        payload = json.dumps({"methode": methode, "rows": rows}, ensure_ascii=False) if rows else None
        if self.current_societe and self.db_manager:
            from models import Societe
            with self._db_session() as s:
                soc = s.query(Societe).filter_by(id=self.current_societe.id).first()
                if soc:
                    soc.tcl_repartition_defaut = payload
            try:
                self.current_societe.tcl_repartition_defaut = payload
            except Exception:
                pass
        else:
            cfg_path = APP_DIR / "tcl_repartition_config.json"
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump({"methode": methode, "rows": rows}, f, indent=2, ensure_ascii=False)

    # ── Onglet Backup ─────────────────────────────────────────────────────────
    def _build_backup_tab(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(16, 12, 16, 12)
        vl.setSpacing(14)

        # Backup société
        bk_box = QGroupBox("Sauvegarder une société (JSON)")
        bl = QVBoxLayout(bk_box)
        bk_info = QLabel(
            "Exporte toutes les informations de la société courante dans un "
            "fichier JSON (sans les déclarations)."
        )
        bk_info.setWordWrap(True)
        bk_info.setStyleSheet(f"color:{COLORS['text_secondary']};")
        bl.addWidget(bk_info)
        btn_bk = self._small_btn("💾  Sauvegarder", COLORS['primary'],
                                  self._backup_societe)
        bl.addWidget(btn_bk, alignment=Qt.AlignmentFlag.AlignLeft)
        vl.addWidget(bk_box)

        # Restore société
        rs_box = QGroupBox("Restaurer une société (JSON)")
        rl = QVBoxLayout(rs_box)
        rs_info = QLabel(
            "Importe une société depuis un fichier JSON. "
            "Si l'identifiant fiscal existe déjà, les données sont mises à jour."
        )
        rs_info.setWordWrap(True)
        rs_info.setStyleSheet(f"color:{COLORS['text_secondary']};")
        rl.addWidget(rs_info)
        btn_rs = self._small_btn("📂  Restaurer", COLORS['success'],
                                  self._restore_societe)
        rl.addWidget(btn_rs, alignment=Qt.AlignmentFlag.AlignLeft)
        vl.addWidget(rs_box)

        vl.addStretch()
        return w

    @staticmethod
    def _small_btn(label, color, slot) -> QPushButton:
        b = QPushButton(label)
        b.setStyleSheet(f"""
            QPushButton{{background:{color};color:white;border:none;
                border-radius:6px;padding:6px 16px;font-weight:600;}}
            QPushButton:hover{{background:{color}DD;}}
        """)
        b.clicked.connect(slot)
        return b

    # ── Backup / Restore ──────────────────────────────────────────────────────
    @Slot()
    def _backup_societe(self):
        if not self.current_societe:
            styled_warning(self, "Attention", "Aucune société sélectionnée.")
            return
        s = self.current_societe
        nom = (s.raison_sociale or "societe").replace(" ", "_")[:40]
        ts  = datetime.now().strftime("%Y%m%d_%H%M%S")
        path, _ = QFileDialog.getSaveFileName(
            self, "Sauvegarde complète de la société",
            f"societe_{nom}_{ts}.gdbackup",
            "Sauvegarde Gestion Déclarations (*.gdbackup *.json);;JSON (*.json)")
        if not path:
            return
        try:
            from societe_backup_manager import export_societe_complete
            res = export_societe_complete(self.db_manager, s.id, path)
            stats = res.get("stats", {})
            msg = (
                f"✅ Sauvegarde complète réussie !\n\n"
                f"Société : {s.raison_sociale}\n"
                f"Déclarations : {stats.get('declarations', 0)}\n"
                f"Factures vente : {stats.get('factures_vente', 0)}\n"
                f"Factures achat : {stats.get('factures_achat', 0)}\n"
                f"Tiers : {stats.get('tiers', 0)}\n\n"
                f"Fichier sauvegardé avec succès :\n{path}"
            )
            styled_info(self, "Sauvegarde terminée", msg)
        except Exception as e:
            logger.error(f"Erreur export_societe_complete: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Échec de la sauvegarde : {e}")

    @Slot()
    def _restore_societe(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Restaurer une société complète", "",
            "Sauvegarde Gestion Déclarations (*.gdbackup *.json);;JSON (*.json);;Tous (*.*)")
        if not path:
            return
        try:
            from societe_backup_manager import (
                inspect_societe_backup,
                check_societe_exists,
                restore_societe_complete,
                RestoreSocieteDialog
            )
            info = inspect_societe_backup(path)
            mf = info.get("identifiant_fiscal")
            existing = check_societe_exists(self.db_manager, mf) if mf else None
            db_type = getattr(self.db_manager, "db_type", "sqlite")
            
            dlg = RestoreSocieteDialog(self, info, existing, target_db_type=db_type)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            
            res = restore_societe_complete(
                self.db_manager,
                info["raw_data"],
                mode=dlg.choice_mode,
                copy_mf=dlg.copy_mf,
                copy_nom=dlg.copy_nom
            )
            stats = res.get("stats", {})
            mode_lbl = "Création" if res.get("mode") == "new" else ("Remplacement" if res.get("mode") == "replace" else "Copie")
            msg = (
                f"✅ Restauration réussie ({mode_lbl}) !\n\n"
                f"Société : {res.get('raison_sociale')}\n"
                f"Matricule Fiscal : {res.get('identifiant_fiscal')}\n"
                f"Déclarations restaurées : {stats.get('declarations', 0)}\n"
                f"Factures vente : {stats.get('factures_vente', 0)}\n"
                f"Factures achat : {stats.get('factures_achat', 0)}\n"
                f"Tiers : {stats.get('tiers', 0)}"
            )
            styled_info(self, "Restauration terminée", msg)
            if hasattr(self, "societes_changed"):
                self.societes_changed.emit()
            parent_obj = self.parent()
            if parent_obj is not None:
                load_fn = getattr(parent_obj, "load_societes", None)
                if callable(load_fn):
                    load_fn()
        except Exception as e:
            logger.error(f"Erreur restauration société: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Échec de la restauration : {e}")

    # ── Chargement / Sauvegarde config ────────────────────────────────────────
    def _load_config(self):
        if self.mode in ("fiscal", "all"):
            for cfg_file, loader in [
                (APP_DIR / "tva_config.json",      self._load_tva_config),
                (APP_DIR / "tfp_config.json",      self._load_tfp_config),
                (APP_DIR / "retenues_config.json", self._load_retenues_config),
            ]:
                if os.path.exists(cfg_file):
                    try:
                        with open(cfg_file, encoding="utf-8") as f:
                            loader(json.load(f))
                    except Exception as e:
                        logger.warning(f"_load_config {cfg_file}: {e}")
            self._load_tcl_repartition_config()
        # Paie, CNSS & Barème IRPP
        if self.mode in ("paie", "all"):
            try:
                from config_manager import get_paie_config
                pcfg = get_paie_config()
                self._spin_cnss_sal.setValue(float(pcfg["taux_cnss_salarie"]))
                self._spin_cnss_pat.setValue(float(pcfg["taux_cnss_patronale"]))
                if hasattr(self, "_spin_css"):
                    self._spin_css.setValue(float(pcfg.get("taux_css", 0.5)))
                if hasattr(self, "_spin_nb_mois_paie"):
                    self._spin_nb_mois_paie.setValue(float(pcfg.get("nb_mois_paie", 12.0)))
                if hasattr(self, "_chk_irpp_cumul"):
                    self._chk_irpp_cumul.setChecked(bool(pcfg.get("irpp_cumulatif", False)))
                cal_cfg = pcfg.get("calendrier_paie")
                if isinstance(cal_cfg, dict) and hasattr(self, "_cb_cal_mode"):
                    if hasattr(self, "_cb_regime_horaire"):
                        self._cb_regime_horaire.blockSignals(True)
                        idx_r = self._cb_regime_horaire.findData(cal_cfg.get("regime_horaire", "48h"))
                        if idx_r >= 0:
                            self._cb_regime_horaire.setCurrentIndex(idx_r)
                        self._cb_regime_horaire.blockSignals(False)
                    idx_m = self._cb_cal_mode.findData(cal_cfg.get("mode", "forfait_26"))
                    if idx_m >= 0:
                        self._cb_cal_mode.setCurrentIndex(idx_m)
                    repos = set(int(x) for x in cal_cfg.get("repos_hebdo", [6]))
                    for i_d, cb_d in enumerate(self._chk_repos_days):
                        cb_d.setChecked(i_d in repos)
                    if isinstance(cal_cfg.get("jours_feries"), list):
                        self._populate_feries_table(cal_cfg["jours_feries"])
                self._populate_bareme_table(pcfg["bareme_irpp"])
                if hasattr(self, "_primes_cat_table"):
                    from config_manager import get_primes_catalogue
                    self._populate_primes_cat_table(get_primes_catalogue())
                    self._load_salaries_for_primes()
            except Exception as e:
                logger.warning(f"_load_config paie: {e}")

    def _load_tva_config(self, cfg):
        if "tva_standard" in cfg:
            self._tva_std.setText(", ".join(str(v) for v in cfg["tva_standard"]))
        if "tva_majores" in cfg:
            self._tva_maj.setText(", ".join(str(v) for v in cfg["tva_majores"]))
        if "tva_defaut" in cfg and hasattr(self, "_cb_tva_def"):
            idx = self._cb_tva_def.findData(float(cfg["tva_defaut"]))
            if idx >= 0:
                self._cb_tva_def.setCurrentIndex(idx)
        if "fodec_taux" in cfg and hasattr(self, "_spin_fodec"):
            self._spin_fodec.setValue(float(cfg["fodec_taux"]))
        if "timbre_fiscal" in cfg and hasattr(self, "_spin_timbre"):
            self._spin_timbre.setValue(float(cfg["timbre_fiscal"]))

    def _load_tfp_config(self, cfg):
        taux = cfg.get("tfp_taux", {})
        for act, spin in self._tfp_spins.items():
            if act in taux:
                v = float(taux[act])
                # Compatibilité : stocké en décimal (0.02 = 2%) → afficher en %
                spin.setValue(v * 100.0 if v <= 0.5 else v)
        if "foprolos_taux" in cfg and hasattr(self, "_spin_foprolos"):
            v = float(cfg["foprolos_taux"])
            self._spin_foprolos.setValue(v * 100.0 if v <= 0.5 else v)
        if "tcl_local_taux" in cfg and hasattr(self, "_spin_tcl_local"):
            self._spin_tcl_local.setValue(float(cfg["tcl_local_taux"]))
        if "tcl_export_taux" in cfg and hasattr(self, "_spin_tcl_export"):
            self._spin_tcl_export.setValue(float(cfg["tcl_export_taux"]))
        if "seuil_rs_marches" in cfg and hasattr(self, "_spin_seuil_rs"):
            self._spin_seuil_rs.setValue(float(cfg["seuil_rs_marches"]))

    def _load_retenues_config(self, cfg):
        rows_raw = cfg.get("retenues_defaut") if isinstance(cfg, dict) else None
        if isinstance(rows_raw, list) and rows_raw:
            parsed: list[tuple[int, str, float]] = []
            for r in rows_raw:
                if isinstance(r, dict):
                    try:
                        parsed.append((int(r.get("code", 0)), str(r.get("intitule", "")), float(r.get("taux", 0.0))))
                    except (TypeError, ValueError):
                        pass
            if parsed:
                self._populate_retenues_table(parsed)

    def _collect_retenues_rows(self) -> list[dict]:
        out: list[dict] = []
        if not hasattr(self, "_ret_table"):
            return out
        for r in range(self._ret_table.rowCount()):
            it0 = self._ret_table.item(r, 0)
            it1 = self._ret_table.item(r, 1)
            it2 = self._ret_table.item(r, 2)
            try:
                code_v = int((it0.text() if it0 else "0").strip() or "0")
            except ValueError:
                code_v = 0
            lbl_v = (it1.text() if it1 else "").strip()
            try:
                taux_v = float((it2.text() if it2 else "0").replace("%", "").replace(",", ".").strip() or "0")
            except ValueError:
                taux_v = 0.0
            if code_v > 0 or lbl_v:
                out.append({"code": code_v, "intitule": lbl_v, "taux": round(taux_v, 2)})
        return out

    @Slot()
    def _save_all(self):
        from compat_bridge import require_write
        if not require_write(self, feature_id="parametres"):
            return
        try:
            if self.mode in ("fiscal", "all"):
                # TVA & Timbre
                _tva_def_raw = self._cb_tva_def.currentData() if hasattr(self, "_cb_tva_def") else None
                tva_cfg = {
                    "tva_standard": [float(x.strip())
                                      for x in self._tva_std.text().split(",")
                                      if x.strip()],
                    "tva_majores":  [float(x.strip())
                                      for x in self._tva_maj.text().split(",")
                                      if x.strip()],
                    "tva_defaut":    float(_tva_def_raw) if _tva_def_raw is not None else 19.0,
                    "fodec_taux":    round(self._spin_fodec.value(), 2) if hasattr(self, "_spin_fodec") else 1.0,
                    "timbre_fiscal": round(self._spin_timbre.value(), 3) if hasattr(self, "_spin_timbre") else 1.0,
                }
                with open(APP_DIR / "tva_config.json", "w", encoding="utf-8") as f:
                    json.dump(tva_cfg, f, indent=2)

                # TFP (en décimal ex. 0.02 pour rétrocompatibilité) + FOPROLOS + TCL + Seuil RS
                tfp_cfg = {
                    "tfp_taux": {act: round(spin.value() / 100.0, 4)
                                 for act, spin in self._tfp_spins.items()},
                    "foprolos_taux": round((self._spin_foprolos.value() if hasattr(self, "_spin_foprolos") else 1.0) / 100.0, 4),
                    "tcl_local_taux": round(self._spin_tcl_local.value(), 2) if hasattr(self, "_spin_tcl_local") else 0.20,
                    "tcl_export_taux": round(self._spin_tcl_export.value(), 2) if hasattr(self, "_spin_tcl_export") else 0.10,
                    "seuil_rs_marches": round(self._spin_seuil_rs.value(), 3) if hasattr(self, "_spin_seuil_rs") else 1000.0,
                }
                with open(APP_DIR / "tfp_config.json", "w", encoding="utf-8") as f:
                    json.dump(tfp_cfg, f, indent=2)

                # Retenues à la source par défaut (DGI)
                ret_cfg = {"retenues_defaut": self._collect_retenues_rows()}
                with open(APP_DIR / "retenues_config.json", "w", encoding="utf-8") as f:
                    json.dump(ret_cfg, f, indent=2, ensure_ascii=False)

                # Défalcation TCL par municipalité
                self._save_tcl_repartition_config()

            if self.mode in ("paie", "all"):
                # Paie, CNSS & Barème IRPP
                from config_manager import save_paie_config
                save_paie_config({
                    "taux_cnss_salarie": round(self._spin_cnss_sal.value(), 2),
                    "taux_cnss_patronale": round(self._spin_cnss_pat.value(), 2),
                    "taux_css": round(self._spin_css.value(), 2) if hasattr(self, "_spin_css") else 0.5,
                    "nb_mois_paie": round(self._spin_nb_mois_paie.value(), 2) if hasattr(self, "_spin_nb_mois_paie") else 12.0,
                    "irpp_cumulatif": self._chk_irpp_cumul.isChecked() if hasattr(self, "_chk_irpp_cumul") else False,
                    "calendrier_paie": self._collect_calendrier_config() if hasattr(self, "_cb_cal_mode") else None,
                    "bareme_irpp": self._collect_bareme_rows(),
                    "primes_catalogue": self._collect_primes_catalogue() if hasattr(self, "_primes_cat_table") else None,
                })

            if hasattr(self, "_dirty_tracker"):
                self._dirty_tracker.mark_clean()
            styled_info(self, "✅ Succès", "Paramètres sauvegardés.")
        except Exception as e:
            styled_critical(self, "Erreur", str(e))
