# -*- coding: utf-8 -*-
"""Dialogue Qt — Prévisionnel de Trésorerie (Cash-Flow glissant 30 / 60 / 90 j) façon Sage 100."""
from __future__ import annotations

import os
import tempfile
from typing import Any

from PySide6.QtCore import Qt, QUrl, Slot
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from msgbox_qt import styled_warning
from theme_qt import COLORS, apply_table_theme, auto_fit_dialog, btn_style, make_kpi_card
from tresorerie_previsionnelle_engine import (
    calculer_previsionnel_tresorerie,
    generer_previsionnel_tresorerie_pdf,
)


def _fmt(v: Any) -> str:
    try:
        return f"{float(v or 0.0):,.3f}".replace(",", " ")
    except (ValueError, TypeError):
        return "0.000"


class TresoreriePrevisionnelleDialogQt(QDialog):
    """Tableau de bord Prévisionnel de Trésorerie consolidé (Caisses, Banques, Ventes, Achats, Loyers, Paie)."""

    def __init__(self, parent, db_manager: Any, societe_id: int, societe_nom: str = ""):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.societe_nom = societe_nom or f"Société #{societe_id}"
        self._last_data: dict[str, Any] = {}

        self.setWindowTitle(f"💧 Prévisionnel de Trésorerie (Cash-Flow 30/60/90 j) — {self.societe_nom}")
        self.resize(1160, 740)
        self._build_ui()
        self._refresh()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(10)
        vl.setContentsMargins(14, 14, 14, 14)

        top = QHBoxLayout()
        top.addWidget(QLabel("<b>Horizon :</b>"))
        self._cb_horizon = QComboBox()
        self._cb_horizon.addItem("30 jours", 30)
        self._cb_horizon.addItem("60 jours", 60)
        self._cb_horizon.addItem("90 jours", 90)
        self._cb_horizon.setCurrentIndex(2)
        self._cb_horizon.currentIndexChanged.connect(self._refresh)
        top.addWidget(self._cb_horizon)

        self._chk_paie = QCheckBox("Inclure masse salariale nette estimée")
        self._chk_paie.setChecked(True)
        self._chk_paie.stateChanged.connect(self._refresh)
        top.addWidget(self._chk_paie)

        self._chk_dgi_cnss = QCheckBox("Inclure échéances DGI / CNSS")
        self._chk_dgi_cnss.setChecked(True)
        self._chk_dgi_cnss.stateChanged.connect(self._refresh)
        top.addWidget(self._chk_dgi_cnss)

        top.addStretch()
        b_ref = QPushButton("🔄 Actualiser")
        b_ref.setStyleSheet(btn_style(COLORS["primary"]))
        b_ref.clicked.connect(self._refresh)
        b_pdf = QPushButton("📄 Exporter PDF A4")
        b_pdf.setStyleSheet(btn_style("#0D9488"))
        b_pdf.clicked.connect(self._export_pdf)
        top.addWidget(b_ref)
        top.addWidget(b_pdf)
        vl.addLayout(top)

        # KPIs
        kpi = QHBoxLayout()
        c1, _, self._kpi_init = make_kpi_card("🏦 Solde Initial (Caisses+Bq)", "0.000 DT", COLORS["primary"])
        c2, _, self._kpi_enc = make_kpi_card("📈 Encaissements Prévus", "0.000 DT", COLORS["success"])
        c3, _, self._kpi_dec = make_kpi_card("📉 Décaissements Prévus", "0.000 DT", COLORS["danger"])
        c4, _, self._kpi_proj = make_kpi_card("🎯 Solde Projeté", "0.000 DT", COLORS["info"])
        for c in (c1, c2, c3, c4):
            kpi.addWidget(c, 1)
        vl.addLayout(kpi)

        self._lbl_alert = QLabel("")
        self._lbl_alert.setStyleSheet("font-weight: 700; padding: 6px 10px; border-radius: 6px;")
        vl.addWidget(self._lbl_alert)

        vl.addWidget(QLabel("<b>Synthèse par tranche d'échéance :</b>"))
        self._tbl_tr = QTableWidget(0, 5)
        self._tbl_tr.setHorizontalHeaderLabels([
            "Tranche", "Encaissements (DT)", "Décaissements (DT)", "Variation Nette (DT)", "Solde Fin Tranche (DT)",
        ])
        self._tbl_tr.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._tbl_tr.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._tbl_tr.setMaximumHeight(165)
        apply_table_theme(self._tbl_tr)
        vl.addWidget(self._tbl_tr)

        vl.addWidget(QLabel("<b>Échéancier détaillé des flux prévisionnels :</b>"))
        self._tbl_flux = QTableWidget(0, 7)
        self._tbl_flux.setHorizontalHeaderLabels([
            "Date", "Catégorie", "Référence", "Tiers / Libellé", "Encaissement", "Décaissement", "Solde Cumulé",
        ])
        self._tbl_flux.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self._tbl_flux.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        apply_table_theme(self._tbl_flux)
        vl.addWidget(self._tbl_flux, 1)

    @Slot()
    def _refresh(self):
        s = self.db_manager.get_session() if self.db_manager else None
        if not s:
            return
        try:
            horizon = int(self._cb_horizon.currentData() or 90)
            data = calculer_previsionnel_tresorerie(
                s, self.societe_id,
                horizon_jours=horizon,
                inclure_paie_estimee=self._chk_paie.isChecked(),
                inclure_dgi_cnss=self._chk_dgi_cnss.isChecked(),
            )
            self._last_data = data
        finally:
            s.close()

        self._kpi_init.setText(f"{_fmt(data['solde_initial'])} DT")
        self._kpi_enc.setText(f"+{_fmt(data['total_encaissements'])} DT")
        self._kpi_dec.setText(f"-{_fmt(data['total_decaissements'])} DT")
        self._kpi_proj.setText(f"{_fmt(data['solde_projete'])} DT")

        if data["alerte_negative"]:
            self._lbl_alert.setText(
                f"⚠️ Alerte : solde prévisionnel négatif détecté sur l'horizon {data['horizon_jours']} j "
                f"(Caisses : {_fmt(data['solde_caisses'])} DT · Banques : {_fmt(data['solde_banques'])} DT)."
            )
            self._lbl_alert.setStyleSheet("background:#FEE2E2; color:#991B1B; font-weight:700; padding:6px 10px; border-radius:6px;")
        else:
            self._lbl_alert.setText(
                f"✅ Trésorerie prévisionnelle positive sur {data['horizon_jours']} j "
                f"(Caisses : {_fmt(data['solde_caisses'])} DT · Banques : {_fmt(data['solde_banques'])} DT)."
            )
            self._lbl_alert.setStyleSheet("background:#DCFCE7; color:#166534; font-weight:700; padding:6px 10px; border-radius:6px;")

        tranches = data["tranches"]
        self._tbl_tr.setRowCount(len(tranches))
        for i, tr in enumerate(tranches):
            self._tbl_tr.setItem(i, 0, QTableWidgetItem(tr["libelle"]))
            self._tbl_tr.setItem(i, 1, QTableWidgetItem(_fmt(tr["encaissements"])))
            self._tbl_tr.setItem(i, 2, QTableWidgetItem(_fmt(tr["decaissements"])))
            it_v = QTableWidgetItem(_fmt(tr["variation_nette"]))
            it_v.setForeground(QColor("#16A34A" if tr["variation_nette"] >= 0 else "#DC2626"))
            self._tbl_tr.setItem(i, 3, it_v)
            it_s = QTableWidgetItem(_fmt(tr["solde_fin_tranche"]))
            it_s.setForeground(QColor("#DC2626" if tr["solde_fin_tranche"] < 0 else "#1E293B"))
            self._tbl_tr.setItem(i, 4, it_s)

        flux = data["flux"]
        self._tbl_flux.setRowCount(len(flux))
        for i, fx in enumerate(flux):
            self._tbl_flux.setItem(i, 0, QTableWidgetItem(fx["date"]))
            self._tbl_flux.setItem(i, 1, QTableWidgetItem(fx["categorie"]))
            self._tbl_flux.setItem(i, 2, QTableWidgetItem(fx["reference"]))
            self._tbl_flux.setItem(i, 3, QTableWidgetItem(fx["libelle"]))
            it_e = QTableWidgetItem(_fmt(fx["montant"]) if fx["sens"] == "ENCAISSEMENT" else "")
            it_e.setForeground(QColor("#16A34A"))
            it_e.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._tbl_flux.setItem(i, 4, it_e)
            it_d = QTableWidgetItem(_fmt(fx["montant"]) if fx["sens"] == "DECAISSEMENT" else "")
            it_d.setForeground(QColor("#DC2626"))
            it_d.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._tbl_flux.setItem(i, 5, it_d)
            it_c = QTableWidgetItem(_fmt(fx["solde_cumule"]))
            it_c.setForeground(QColor("#DC2626" if fx["solde_cumule"] < 0 else "#0F172A"))
            it_c.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._tbl_flux.setItem(i, 6, it_c)

    @Slot()
    def _export_pdf(self):
        if not self._last_data:
            return
        try:
            out_p = os.path.join(tempfile.gettempdir(), f"previsionnel_tresorerie_{self._last_data['horizon_jours']}j.pdf")
            generer_previsionnel_tresorerie_pdf(out_p, self.societe_nom, self._last_data)
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_p)))
        except Exception as e:
            styled_warning(self, "Export PDF impossible", str(e))
