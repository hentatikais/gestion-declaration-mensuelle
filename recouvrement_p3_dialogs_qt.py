#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""
recouvrement_p3_dialogs_qt.py — Dialogues Priorité 3 du module Recouvrement & Contentieux :
  • Tableau de bord Recouvrement (KPI Interne vs SRC, graphique encaissements 6 mois, alertes globales)
  • Suivi physique & Inventaire des titres (Boîtes, pointage 7 chiffres, correction 1 clic, sorties signature ≥ 3 j, PV A4)
  • Suivi Trésorerie / Remises en caisse (validation par agent + réimpression bordereau PDF A4)
  • Recherche globale rapide (Ctrl+K)
  • Outil d'audit de cohérence en 1 clic + correction auto + journal d'audit dédié
"""

import json
import os
import re
import tempfile
from datetime import date
from typing import Any, Optional

from PySide6.QtCore import QDate, QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDateEdit,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from msgbox_qt import styled_critical, styled_info, styled_warning
from recouvrement_juridique import (
    append_audit_entry,
    auditer_coherence_recouvrement,
    calculer_dashboard_recouvrement,
    detecter_sorties_en_retard,
    effectuer_inventaire_boite,
    synthetiser_paiements,
)
from recouvrement_pdf_qt import (
    STATUT_LABELS,
    generer_bordereau_remise_caisse_pdf,
    generer_pv_inventaire_pdf,
)
from theme_qt import COLORS, apply_table_theme, auto_fit_dialog, btn_style, make_kpi_card
from ui_components_qt import MoneySpinBox


def _fmt_dt(val: Any) -> str:
    try:
        v = float(val or 0.0)
    except (ValueError, TypeError):
        v = 0.0
    return f"{v:,.3f} D".replace(",", " ")


def _safe_json(raw: Any, default: Any) -> Any:
    if raw is None:
        return default
    if isinstance(raw, (list, dict)):
        return raw
    try:
        val = json.loads(str(raw) or "")
        return val if isinstance(val, type(default)) else default
    except Exception:
        return default


class _EncaissementsBarChartWidget(QWidget):
    """Graphique à barres natif Qt des encaissements mensuels sur les 6 derniers mois."""

    def __init__(self, data: list[dict[str, Any]], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._data = list(data or [])
        self.setMinimumHeight(190)

    def paintEvent(self, event):  # noqa: N802
        super().paintEvent(event)
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            w = self.width()
            h = self.height()
            margin_l, margin_r, margin_t, margin_b = 42, 16, 24, 34
            plot_w = max(40, w - margin_l - margin_r)
            plot_h = max(40, h - margin_t - margin_b)

            painter.fillRect(0, 0, w, h, QColor("#FFFFFF"))
            painter.setPen(QPen(QColor("#CBD5E1"), 1))
            painter.drawLine(margin_l, margin_t + plot_h, margin_l + plot_w, margin_t + plot_h)

            if not self._data:
                painter.setPen(QColor("#64748B"))
                painter.drawText(QRectF(0, 0, w, h), Qt.AlignmentFlag.AlignCenter, "Aucun encaissement sur les 6 derniers mois")
                return

            max_val = max((float(d.get("montant") or 0.0) for d in self._data), default=0.0)
            scale_max = max_val if max_val > 0 else 1.0
            n = len(self._data)
            slot_w = plot_w / max(1, n)
            bar_w = min(46.0, slot_w * 0.56)

            font_lbl = QFont()
            font_lbl.setPointSize(8)
            painter.setFont(font_lbl)

            for idx, item in enumerate(self._data):
                val = float(item.get("montant") or 0.0)
                bar_h = (val / scale_max) * (plot_h - 10) if max_val > 0 else 0.0
                cx = margin_l + slot_w * idx + slot_w / 2.0
                bx = cx - bar_w / 2.0
                by = margin_t + plot_h - bar_h

                painter.setBrush(QColor("#2563EB" if val > 0 else "#E2E8F0"))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawRoundedRect(QRectF(bx, by, bar_w, max(2.0, bar_h)), 4, 4)

                painter.setPen(QColor("#1E293B"))
                painter.drawText(
                    QRectF(cx - slot_w / 2.0, max(2.0, by - 18), slot_w, 16),
                    Qt.AlignmentFlag.AlignCenter,
                    f"{val:,.0f} D".replace(",", " ") if val > 0 else "0",
                )
                painter.setPen(QColor("#475569"))
                painter.drawText(
                    QRectF(cx - slot_w / 2.0, margin_t + plot_h + 6, slot_w, 20),
                    Qt.AlignmentFlag.AlignCenter,
                    str(item.get("label") or ""),
                )
        finally:
            painter.end()


class _DashboardRecouvrementDialog(QDialog):
    """Tableau de bord Recouvrement : KPI Interne vs SRC, taux de recouvrement, graphique 6 mois & alertes."""

    def __init__(self, parent, db_manager, societe_id: int, on_filter_cb=None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self._on_filter_cb = on_filter_cb
        self.setWindowTitle("📊 Tableau de bord Recouvrement — KPI, Graphique 6 mois & Alertes")
        self.setModal(True)
        self.resize(980, 680)
        self._build_ui()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(10)
        vl.setContentsMargins(14, 14, 14, 14)

        dossiers = []
        session = self.db_manager.get_session() if self.db_manager else None
        if session:
            try:
                from models import DossierRecouvrement
                dossiers = session.query(DossierRecouvrement).filter_by(societe_id=self.societe_id).all()
            finally:
                session.close()

        from recouvrement_juridique import load_recouvrement_params
        seuil_s = int(load_recouvrement_params(self.societe_id).get("seuil_sortie_j", 3))
        stats = calculer_dashboard_recouvrement(dossiers, seuil_sortie_j=seuil_s)

        # KPI cliquables
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
        cards = [
            ("🏢 Encours Interne", _fmt_dt(stats["encours_interne"]), COLORS["primary"], "INTERNE"),
            ("🤝 Encours SRC", _fmt_dt(stats["encours_src"]), COLORS.get("purple", "#7C3AED"), "SOCIETE_RECOUVREMENT"),
            ("⚖️ Encours Judiciaire", _fmt_dt(stats["encours_judiciaire"]), COLORS["danger"], "CONTENTIEUX"),
            ("📈 Taux Recouvrement", f"{stats['taux_recouvrement_pct']:.1f} %", COLORS["success"], "RECOUVRE"),
            ("✅ Dossiers Soldés", f"{stats['nb_soldes']} / {stats['nb_total']}", COLORS["info"], "RECOUVRE"),
        ]
        for title, val, col, flt_key in cards:
            card, _lbl_v, _ = make_kpi_card(title, val, col)
            if self._on_filter_cb is not None:
                card.setCursor(Qt.CursorShape.PointingHandCursor)
                card.setToolTip("Cliquer pour filtrer la liste des dossiers")
                card.mousePressEvent = lambda _ev, fk=flt_key: self._apply_filter_and_close(fk)  # type: ignore[method-assign]
            kpi_row.addWidget(card, 1)
        vl.addLayout(kpi_row)

        # Graphique 6 derniers mois
        grp_chart = QGroupBox("📉 Encaissements mensuels (6 derniers mois)")
        vc = QVBoxLayout(grp_chart)
        vc.addWidget(_EncaissementsBarChartWidget(stats["encaissements_6_mois"]))
        vl.addWidget(grp_chart)

        # Alertes proactives agrégées
        grp_al = QGroupBox(f"🚨 Alertes proactives de la société ({len(stats['alertes_globales'])})")
        va = QVBoxLayout(grp_al)
        ed_al = QTextEdit()
        ed_al.setReadOnly(True)
        if stats["alertes_globales"]:
            ed_al.setPlainText("\n".join(stats["alertes_globales"]))
        else:
            ed_al.setPlainText("✅ Aucune alerte critique (prescriptions, BCT 7j, ARP, sorties signature ou ruptures d'accord).")
        va.addWidget(ed_al)
        vl.addWidget(grp_al, 1)

        foot = QHBoxLayout()
        foot.addStretch()
        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

    def _apply_filter_and_close(self, flt_key: str):
        if self._on_filter_cb is not None:
            self._on_filter_cb(flt_key)
        self.accept()


class _InventairePhysiqueDialog(QDialog):
    """Suivi physique : boîtes d'archive, inventaire 7 chiffres + correction 1 clic + PV A4, sorties/retours signature."""

    def __init__(self, parent, db_manager, societe_id: int, selected_dossier_id: Optional[int] = None, preview_cb=None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.selected_dossier_id = selected_dossier_id
        self._preview_cb = preview_cb
        self._last_inv_result: Optional[dict[str, Any]] = None
        self.changed = False

        self.setWindowTitle("📦 Suivi physique, Inventaire des titres & Sorties signature")
        self.setModal(True)
        self.resize(1040, 690)
        self._build_ui()
        self._load_dossiers_combo()
        self._load_mouvements_table()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(8)
        vl.setContentsMargins(12, 12, 12, 12)

        tabs = QTabWidget()

        # ── Onglet 1 : Inventaire par boîte (pointage 7 chiffres) ──
        tab_inv = QWidget()
        vi = QVBoxLayout(tab_inv)

        row_b = QHBoxLayout()
        row_b.addWidget(QLabel("Boîte / Emplacement à inventorier :"))
        self._ed_boite = QLineEdit()
        self._ed_boite.setPlaceholderText("Ex. BOITE-2026-A / Armoire 2")
        self._ed_agent = QLineEdit()
        self._ed_agent.setPlaceholderText("Agent contrôleur…")
        row_b.addWidget(self._ed_boite, 1)
        row_b.addWidget(QLabel("Agent :"))
        row_b.addWidget(self._ed_agent, 1)
        vi.addLayout(row_b)

        vi.addWidget(QLabel("Pointage rapide des numéros présents (1 numéro par ligne, 7 chiffres pour chèques ou réf. traite) :"))
        self._ed_scan = QTextEdit()
        self._ed_scan.setMaximumHeight(110)
        self._ed_scan.setPlaceholderText("0001234\n0005678\nTR-2026-042")
        vi.addWidget(self._ed_scan)

        inv_btns = QHBoxLayout()
        btn_run = QPushButton("🔎 Lancer le contrôle d'inventaire")
        btn_run.setStyleSheet(btn_style(COLORS["primary"]))
        btn_run.clicked.connect(self._run_inventaire)

        btn_fix = QPushButton("📍 Corriger emplacement des mal classés (1 clic)")
        btn_fix.setStyleSheet(btn_style(COLORS["warning"]))
        btn_fix.clicked.connect(self._fix_mal_classes)

        btn_pv_prev = QPushButton("🖨️ Aperçu PV A4")
        btn_pv_prev.setStyleSheet(btn_style(COLORS["success"]))
        btn_pv_prev.clicked.connect(lambda: self._export_pv(preview_only=True))

        btn_pv_pdf = QPushButton("📄 Enregistrer PV PDF")
        btn_pv_pdf.setStyleSheet(btn_style(COLORS.get("purple", "#7C3AED")))
        btn_pv_pdf.clicked.connect(lambda: self._export_pv(preview_only=False))

        inv_btns.addWidget(btn_run)
        inv_btns.addWidget(btn_fix)
        inv_btns.addWidget(btn_pv_prev)
        inv_btns.addWidget(btn_pv_pdf)
        inv_btns.addStretch()
        vi.addLayout(inv_btns)

        self._lbl_inv_res = QLabel("Renseignez une boîte et les numéros pointés puis cliquez sur « Lancer le contrôle ».")
        self._lbl_inv_res.setStyleSheet("font-weight: 600;")
        vi.addWidget(self._lbl_inv_res)

        self._tbl_inv = QTableWidget(0, 6)
        self._tbl_inv.setHorizontalHeaderLabels(["Statut", "N° Titre", "Nature", "Dossier", "Débiteur", "Boîte enregistrée"])
        self._tbl_inv.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_inv.verticalHeader().setVisible(False)
        self._tbl_inv.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_inv)
        vi.addWidget(self._tbl_inv, 1)
        tabs.addTab(tab_inv, "📦 Inventaire physique par boîte")

        # ── Onglet 2 : Emplacement dossier & Sorties / Retours signature ──
        tab_mvt = QWidget()
        vm = QVBoxLayout(tab_mvt)

        r_dos = QHBoxLayout()
        r_dos.addWidget(QLabel("Dossier :"))
        self._cb_dos_phys = QComboBox()
        self._cb_dos_phys.currentIndexChanged.connect(self._load_mouvements_table)
        r_dos.addWidget(self._cb_dos_phys, 2)
        r_dos.addWidget(QLabel("Boîte archive :"))
        self._ed_dos_boite = QLineEdit()
        self._ed_dos_boite.setPlaceholderText("BOITE-2026-A")
        r_dos.addWidget(self._ed_dos_boite, 1)
        r_dos.addWidget(QLabel("Emplacement :"))
        self._ed_dos_empl = QLineEdit()
        self._ed_dos_empl.setPlaceholderText("Rayon 1 / Coffre")
        r_dos.addWidget(self._ed_dos_empl, 1)
        btn_save_loc = QPushButton("💾 Enregistrer emplacement")
        btn_save_loc.setStyleSheet(btn_style(COLORS["primary"]))
        btn_save_loc.clicked.connect(self._save_location)
        r_dos.addWidget(btn_save_loc)
        vm.addLayout(r_dos)

        grp_out = QGroupBox("📤 Enregistrer une sortie pour signature certificat (alerte automatique si retard ≥ 3 j)")
        ro = QHBoxLayout(grp_out)
        self._ed_mvt_titre = QLineEdit()
        self._ed_mvt_titre.setPlaceholderText("N° chèque / traite / dossier…")
        self._ed_mvt_porteur = QLineEdit()
        self._ed_mvt_porteur.setPlaceholderText("Porteur / Huissier / Direction…")
        self._ed_mvt_motif = QLineEdit("Signature certificat")
        self._dt_mvt_sortie = QDateEdit()
        self._dt_mvt_sortie.setDisplayFormat("dd/MM/yyyy")
        self._dt_mvt_sortie.setCalendarPopup(True)
        t = date.today()
        self._dt_mvt_sortie.setDate(QDate(t.year, t.month, t.day))
        btn_add_out = QPushButton("📤 Sortie titre")
        btn_add_out.setStyleSheet(btn_style(COLORS["warning"]))
        btn_add_out.clicked.connect(self._add_sortie)
        btn_mark_ret = QPushButton("📥 Marquer retour")
        btn_mark_ret.setStyleSheet(btn_style(COLORS["success"]))
        btn_mark_ret.clicked.connect(self._mark_retour)

        ro.addWidget(self._ed_mvt_titre, 1)
        ro.addWidget(self._ed_mvt_porteur, 1)
        ro.addWidget(self._ed_mvt_motif, 1)
        ro.addWidget(self._dt_mvt_sortie)
        ro.addWidget(btn_add_out)
        ro.addWidget(btn_mark_ret)
        vm.addWidget(grp_out)

        self._lbl_retard_mvt = QLabel("")
        self._lbl_retard_mvt.setVisible(False)
        self._lbl_retard_mvt.setStyleSheet(
            "background-color: #FEE2E2; color: #991B1B; border: 1px solid #DC2626; "
            "border-radius: 6px; padding: 6px 10px; font-weight: 700;"
        )
        vm.addWidget(self._lbl_retard_mvt)

        self._tbl_mvt = QTableWidget(0, 6)
        self._tbl_mvt.setHorizontalHeaderLabels(["Titre", "Porteur", "Motif", "Date sortie", "Date retour", "Statut"])
        self._tbl_mvt.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_mvt.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl_mvt.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_mvt.verticalHeader().setVisible(False)
        self._tbl_mvt.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_mvt)
        vm.addWidget(self._tbl_mvt, 1)
        tabs.addTab(tab_mvt, "📤 Emplacements & Sorties signature")

        vl.addWidget(tabs, 1)
        foot = QHBoxLayout()
        foot.addStretch()
        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

    def _load_dossiers_combo(self):
        self._cb_dos_phys.clear()
        if not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DossierRecouvrement
            rows_p: list[Any] = (
                session.query(DossierRecouvrement)
                .filter_by(societe_id=self.societe_id)
                .order_by(DossierRecouvrement.id.desc())
                .all()
            )
            for d in rows_p:
                self._cb_dos_phys.addItem(f"{d.reference} — {d.debiteur_nom}", userData=int(d.id))
            if self.selected_dossier_id is not None:
                idx = self._cb_dos_phys.findData(self.selected_dossier_id)
                if idx >= 0:
                    self._cb_dos_phys.setCurrentIndex(idx)
        finally:
            session.close()

    def _run_inventaire(self):
        boite = self._ed_boite.text().strip()
        if not boite:
            styled_warning(self, "Boîte requise", "Indiquez la boîte ou l'emplacement à inventorier.")
            return
        nums = [ln.strip() for ln in self._ed_scan.toPlainText().splitlines() if ln.strip()]
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        try:
            from models import DossierRecouvrement
            dossiers = session.query(DossierRecouvrement).filter_by(societe_id=self.societe_id).all()
            res = effectuer_inventaire_boite(dossiers, boite, nums)
            self._last_inv_result = res
            self._lbl_inv_res.setText(
                f"Boîte « {boite} » : Attendus {res['nb_attendus']} · Pointés {res['nb_scannes']} · "
                f"✅ Présents {len(res['presents'])} · ❌ Manquants {len(res['manquants'])} · "
                f"⚠️ Mal classés {len(res['mal_classes'])} · ❓ Inconnus {len(res['inconnus'])}"
            )
            self._tbl_inv.setRowCount(0)
            for lbl, lst, col in (
                ("❌ MANQUANT", res["manquants"], "#DC2626"),
                ("⚠️ MAL CLASSÉ", res["mal_classes"], "#D97706"),
                ("✅ PRÉSENT", res["presents"], "#16A34A"),
            ):
                for it in lst:
                    r = self._tbl_inv.rowCount()
                    self._tbl_inv.insertRow(r)
                    vals = [lbl, it["numero"], it["type_titre"], it["reference"], it["debiteur"], it["boite_actuelle"] or "—"]
                    for c, v in enumerate(vals):
                        item = QTableWidgetItem(str(v))
                        if c == 0:
                            item.setForeground(QColor(col))
                        self._tbl_inv.setItem(r, c, item)
            for unk in res["inconnus"]:
                r = self._tbl_inv.rowCount()
                self._tbl_inv.insertRow(r)
                for c, v in enumerate(["❓ INCONNU", unk, "—", "—", "Non trouvé en base", "—"]):
                    item = QTableWidgetItem(str(v))
                    if c == 0:
                        item.setForeground(QColor("#7C3AED"))
                    self._tbl_inv.setItem(r, c, item)
        finally:
            session.close()

    def _fix_mal_classes(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        if not self._last_inv_result or not self._last_inv_result.get("mal_classes"):
            styled_info(self, "Rien à corriger", "Aucun titre mal classé détecté dans le dernier contrôle.")
            return
        boite = str(self._last_inv_result.get("boite_cible") or "").strip()
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        try:
            from models import DossierRecouvrement
            fixed = 0
            for mc in self._last_inv_result["mal_classes"]:
                d: Any = session.get(DossierRecouvrement, int(mc["dossier_id"]))
                if d is None:
                    continue
                field = "cheques_impayes_json" if mc["type_titre"] == "CHEQUE" else "traites_impayees_json"
                lst = _safe_json(getattr(d, field, None), [])
                idx_t = int(mc["index_titre"])
                if 0 <= idx_t < len(lst):
                    lst[idx_t]["boite_archive"] = boite
                    setattr(d, field, json.dumps(lst, ensure_ascii=False))
                # Ne mettre à jour la boîte globale du dossier que si elle était vide ou qu'il n'y a qu'un titre
                nb_tot_titres = len(_safe_json(getattr(d, "cheques_impayes_json", None), [])) + len(
                    _safe_json(getattr(d, "traites_impayees_json", None), [])
                )
                suivi = _safe_json(getattr(d, "suivi_physique_json", None), {})
                if not suivi.get("boite_archive") or nb_tot_titres <= 1:
                    suivi["boite_archive"] = boite
                    d.suivi_physique_json = json.dumps(suivi, ensure_ascii=False)
                aud = _safe_json(getattr(d, "audit_log_json", None), [])
                d.audit_log_json = json.dumps(
                    append_audit_entry(aud, "CORRECTION_EMPLACEMENT", f"Titre {mc['numero']} réaffecté à la boîte {boite}"),
                    ensure_ascii=False,
                )
                fixed += 1
            session.commit()
            self.changed = True
            styled_info(self, "Emplacements corrigés ✅", f"{fixed} titre(s) réaffecté(s) à la boîte « {boite} ».")
            self._run_inventaire()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _export_pv(self, preview_only: bool = False):
        if not self._last_inv_result:
            styled_warning(self, "Inventaire requis", "Lancez d'abord un contrôle d'inventaire.")
            return
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        soc: Any = None
        try:
            from models import Societe
            soc = session.get(Societe, self.societe_id)
            if soc is not None:
                session.expunge(soc)
        finally:
            session.close()
        if soc is None:
            return
        try:
            if preview_only:
                tmp = tempfile.NamedTemporaryFile(prefix="pv_inventaire_", suffix=".pdf", delete=False)
                out_path = tmp.name
                tmp.close()
            else:
                out_path, _ = QFileDialog.getSaveFileName(
                    self, "Enregistrer le PV d'inventaire A4",
                    f"pv_inventaire_{date.today().strftime('%Y%m%d')}.pdf", "PDF (*.pdf)",
                )
                if not out_path:
                    return
            generer_pv_inventaire_pdf(out_path, soc, self._last_inv_result, agent_nom=self._ed_agent.text().strip())
            if preview_only:
                sync_shown = False
                try:
                    if self._preview_cb:
                        sync_shown = bool(self._preview_cb(out_path))
                    else:
                        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_path)))
                finally:
                    if sync_shown:
                        try:
                            os.remove(out_path)
                        except OSError:
                            pass
            else:
                styled_info(self, "PV généré ✅", f"PV d'inventaire enregistré :\n{out_path}")
                QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_path)))
        except Exception as e:
            styled_critical(self, "Erreur PV Inventaire", str(e))

    def _load_mouvements_table(self):
        self._tbl_mvt.setRowCount(0)
        self._lbl_retard_mvt.setVisible(False)
        did = self._cb_dos_phys.currentData()
        if did is None or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DossierRecouvrement
            d: Any = session.get(DossierRecouvrement, int(did))
            if d is None:
                return
            suivi = _safe_json(getattr(d, "suivi_physique_json", None), {})
            self._ed_dos_boite.setText(str(suivi.get("boite_archive") or ""))
            self._ed_dos_empl.setText(str(suivi.get("emplacement") or ""))
            mvts = suivi.get("mouvements") or []
            for m in mvts:
                r = self._tbl_mvt.rowCount()
                self._tbl_mvt.insertRow(r)
                ret = str(m.get("date_retour") or "")
                st_txt = "✅ Retourné" if ret else "📤 En sortie"
                for c, v in enumerate([
                    str(m.get("titre_ref") or ""),
                    str(m.get("porteur") or ""),
                    str(m.get("motif") or ""),
                    str(m.get("date_sortie") or ""),
                    ret or "—",
                    st_txt,
                ]):
                    self._tbl_mvt.setItem(r, c, QTableWidgetItem(v))
            from recouvrement_juridique import load_recouvrement_params
            seuil_s = int(load_recouvrement_params(self.societe_id).get("seuil_sortie_j", 3))
            retards = detecter_sorties_en_retard(suivi, seuil_jours=seuil_s)
            if retards:
                self._lbl_retard_mvt.setText(
                    f"🚨 RETARD SORTIE SIGNATURE (≥ {seuil_s} j) : "
                    + " · ".join(f"{x['titre_ref']} chez {x['porteur']} ({x['jours_dehors']} j)" for x in retards)
                )
                self._lbl_retard_mvt.setVisible(True)
        finally:
            session.close()

    def _save_location(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        did = self._cb_dos_phys.currentData()
        if did is None or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DossierRecouvrement
            d: Any = session.get(DossierRecouvrement, int(did))
            if d is None:
                return
            suivi = _safe_json(getattr(d, "suivi_physique_json", None), {})
            suivi["boite_archive"] = self._ed_dos_boite.text().strip()
            suivi["emplacement"] = self._ed_dos_empl.text().strip()
            d.suivi_physique_json = json.dumps(suivi, ensure_ascii=False)
            session.commit()
            self.changed = True
            styled_info(self, "Enregistré ✅", "Boîte et emplacement physique mis à jour.")
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _add_sortie(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        did = self._cb_dos_phys.currentData()
        titre = self._ed_mvt_titre.text().strip()
        porteur = self._ed_mvt_porteur.text().strip()
        if did is None or not titre or not porteur:
            styled_warning(self, "Champs requis", "Renseignez le titre et le porteur pour la sortie.")
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DossierRecouvrement
            d: Any = session.get(DossierRecouvrement, int(did))
            if d is None:
                return
            suivi = _safe_json(getattr(d, "suivi_physique_json", None), {})
            mvts = list(suivi.get("mouvements") or [])
            qd = self._dt_mvt_sortie.date()
            mvts.append({
                "id": f"MVT-{len(mvts) + 1:03d}",
                "titre_ref": titre,
                "porteur": porteur,
                "motif": self._ed_mvt_motif.text().strip() or "Signature certificat",
                "date_sortie": f"{qd.year():04d}-{qd.month():02d}-{qd.day():02d}",
                "date_retour": None,
            })
            suivi["mouvements"] = mvts
            d.suivi_physique_json = json.dumps(suivi, ensure_ascii=False)
            session.commit()
            self.changed = True
            self._ed_mvt_titre.clear()
            self._ed_mvt_porteur.clear()
            self._load_mouvements_table()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _mark_retour(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        did = self._cb_dos_phys.currentData()
        r = self._tbl_mvt.currentRow()
        if did is None or r < 0 or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DossierRecouvrement
            d: Any = session.get(DossierRecouvrement, int(did))
            if d is None:
                return
            suivi = _safe_json(getattr(d, "suivi_physique_json", None), {})
            mvts = list(suivi.get("mouvements") or [])
            if 0 <= r < len(mvts):
                mvts[r]["date_retour"] = date.today().isoformat()
                suivi["mouvements"] = mvts
                d.suivi_physique_json = json.dumps(suivi, ensure_ascii=False)
                session.commit()
                self.changed = True
                self._load_mouvements_table()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()


class _RemisesCaisseDialog(QDialog):
    """Suivi Trésorerie / Remises en caisse : validation par agent + historique + réimpression bordereau PDF A4."""

    def __init__(self, parent, db_manager, societe_id: int, dossier_id: int, preview_cb=None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.dossier_id = dossier_id
        self._preview_cb = preview_cb
        self._remises: list[dict[str, Any]] = []
        self._dossier_ref = ""
        self._debiteur_nom = ""
        self.changed = False

        self.setWindowTitle("🏦 Remises en caisse / Trésorerie — Validation agent & Bordereau PDF")
        self.setModal(True)
        self.resize(940, 560)
        self._build_ui()
        self._load()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(8)
        vl.setContentsMargins(12, 12, 12, 12)

        grp = QGroupBox("➕ Nouvelle remise en caisse")
        row = QHBoxLayout(grp)
        self._sp_mnt = MoneySpinBox(min_val=0.0, max_val=999_999_999.0, decimals=3, suffix=" D")
        self._cb_mode = QComboBox()
        for m in ("Espèces", "Chèque", "Chèque certifié", "Virement"):
            self._cb_mode.addItem(m)
        self._ed_ref = QLineEdit()
        self._ed_ref.setPlaceholderText("Réf. reçu / bordereau…")
        self._ed_remettant = QLineEdit()
        self._ed_remettant.setPlaceholderText("Agent remettant…")
        btn_add = QPushButton("➕ Enregistrer remise")
        btn_add.setStyleSheet(btn_style(COLORS["success"]))
        btn_add.clicked.connect(self._add_remise)
        row.addWidget(QLabel("Montant :"))
        row.addWidget(self._sp_mnt)
        row.addWidget(self._cb_mode)
        row.addWidget(self._ed_ref, 1)
        row.addWidget(self._ed_remettant, 1)
        row.addWidget(btn_add)
        vl.addWidget(grp)

        self._tbl = QTableWidget(0, 7)
        self._tbl.setHorizontalHeaderLabels([
            "Bordereau N°", "Date", "Mode", "Montant", "Remettant", "Agent validateur", "Statut",
        ])
        self._tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl)
        vl.addWidget(self._tbl, 1)

        act = QHBoxLayout()
        self._ed_val = QLineEdit()
        self._ed_val.setPlaceholderText("Nom de l'agent validateur (Caisse)…")
        btn_val = QPushButton("✅ Valider la remise sélectionnée")
        btn_val.setStyleSheet(btn_style(COLORS["primary"]))
        btn_val.clicked.connect(self._validate_selected)
        btn_prev = QPushButton("🖨️ Aperçu Bordereau A4")
        btn_prev.setStyleSheet(btn_style(COLORS["success"]))
        btn_prev.clicked.connect(lambda: self._print_bordereau(preview_only=True))
        btn_pdf = QPushButton("📄 Réimprimer Bordereau PDF")
        btn_pdf.setStyleSheet(btn_style(COLORS.get("purple", "#7C3AED")))
        btn_pdf.clicked.connect(lambda: self._print_bordereau(preview_only=False))
        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_close.clicked.connect(self.accept)

        act.addWidget(self._ed_val, 1)
        act.addWidget(btn_val)
        act.addWidget(btn_prev)
        act.addWidget(btn_pdf)
        act.addWidget(btn_close)
        vl.addLayout(act)

    def _load(self):
        self._tbl.setRowCount(0)
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        try:
            from models import DossierRecouvrement
            d: Any = session.get(DossierRecouvrement, self.dossier_id)
            if d is None:
                return
            self._dossier_ref = str(d.reference or "")
            self._debiteur_nom = str(d.debiteur_nom or "")
            self._remises = _safe_json(getattr(d, "remises_caisse_json", None), [])
            for rem in self._remises:
                r = self._tbl.rowCount()
                self._tbl.insertRow(r)
                st = str(rem.get("statut") or "EN_ATTENTE").upper()
                st_lbl = f"✅ Validée ({rem.get('date_validation', '')})" if st == "VALIDEE" else "⏳ En attente"
                vals = [
                    str(rem.get("id") or ""),
                    str(rem.get("date_remise") or ""),
                    str(rem.get("mode") or ""),
                    _fmt_dt(rem.get("montant")),
                    str(rem.get("agent_remettant") or "—"),
                    str(rem.get("agent_validateur") or "—"),
                    st_lbl,
                ]
                for c, v in enumerate(vals):
                    it = QTableWidgetItem(v)
                    if c == 3:
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self._tbl.setItem(r, c, it)
        finally:
            session.close()

    def _save_remises(self, audit_msg: str):
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        try:
            from models import DossierRecouvrement
            d: Any = session.get(DossierRecouvrement, self.dossier_id)
            if d is None:
                return
            d.remises_caisse_json = json.dumps(self._remises, ensure_ascii=False)
            aud = _safe_json(getattr(d, "audit_log_json", None), [])
            d.audit_log_json = json.dumps(append_audit_entry(aud, "REMISE_CAISSE", audit_msg), ensure_ascii=False)
            session.commit()
            self.changed = True
            self._load()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _add_remise(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        mnt = round(self._sp_mnt.value(), 3)
        if mnt <= 0.0:
            styled_warning(self, "Montant requis", "Indiquez le montant remis en caisse.")
            return
        rid = f"REM-{len(self._remises) + 1:03d}-{date.today().strftime('%Y%m%d')}"
        self._remises.append({
            "id": rid,
            "date_remise": date.today().isoformat(),
            "mode": self._cb_mode.currentText(),
            "montant": mnt,
            "reference": self._ed_ref.text().strip(),
            "agent_remettant": self._ed_remettant.text().strip() or "Agent recouvrement",
            "agent_validateur": "",
            "date_validation": "",
            "statut": "EN_ATTENTE",
        })
        self._save_remises(f"Remise {rid} créée ({_fmt_dt(mnt)})")
        self._sp_mnt.setValue(0.0)
        self._ed_ref.clear()

    def _validate_selected(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        r = self._tbl.currentRow()
        if r < 0 or r >= len(self._remises):
            styled_warning(self, "Sélection requise", "Sélectionnez une remise en attente à valider.")
            return
        agent = self._ed_val.text().strip() or "Caissier / Trésorerie"
        rem = self._remises[r]
        rem["statut"] = "VALIDEE"
        rem["agent_validateur"] = agent
        rem["date_validation"] = date.today().isoformat()
        self._save_remises(f"Remise {rem['id']} validée par {agent}")

    def _print_bordereau(self, preview_only: bool = False):
        r = self._tbl.currentRow()
        if r < 0 or r >= len(self._remises):
            styled_warning(self, "Sélection requise", "Sélectionnez une remise pour éditer son bordereau.")
            return
        rem = self._remises[r]
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        soc: Any = None
        try:
            from models import Societe
            soc = session.get(Societe, self.societe_id)
            if soc is not None:
                session.expunge(soc)
        finally:
            session.close()
        if soc is None:
            return
        try:
            safe_id = re.sub(r"[^A-Za-z0-9._-]", "_", str(rem.get("id") or "remise"))
            if preview_only:
                tmp = tempfile.NamedTemporaryFile(prefix=f"bordereau_{safe_id}_", suffix=".pdf", delete=False)
                out_path = tmp.name
                tmp.close()
            else:
                out_path, _ = QFileDialog.getSaveFileName(
                    self, "Enregistrer le bordereau de remise en caisse",
                    f"bordereau_{safe_id}.pdf", "PDF (*.pdf)",
                )
                if not out_path:
                    return
            generer_bordereau_remise_caisse_pdf(
                out_path, soc, rem, dossier_ref=self._dossier_ref, debiteur_nom=self._debiteur_nom
            )
            if preview_only:
                sync_shown = False
                try:
                    if self._preview_cb:
                        sync_shown = bool(self._preview_cb(out_path))
                    else:
                        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_path)))
                finally:
                    if sync_shown:
                        try:
                            os.remove(out_path)
                        except OSError:
                            pass
            else:
                styled_info(self, "Bordereau généré ✅", f"Enregistré :\n{out_path}")
                QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_path)))
        except Exception as e:
            styled_critical(self, "Erreur Bordereau", str(e))


class _RechercheGlobaleDialog(QDialog):
    """Recherche globale rapide (Ctrl+K) sur tous les dossiers, chèques 7 chiffres, traites, boîtes & intervenants."""

    def __init__(self, parent, db_manager, societe_id: int):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.selected_dossier_id: Optional[int] = None
        self._items_cache: list[dict[str, Any]] = []
        self._row_ids: dict[int, int] = {}

        self.setWindowTitle("🔍 Recherche globale rapide Recouvrement (Ctrl+K)")
        self.setModal(True)
        self.resize(780, 460)
        self._build_ui()
        self._load_index()
        self._filter()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(8)
        vl.setContentsMargins(12, 12, 12, 12)

        self._ed_q = QLineEdit()
        self._ed_q.setPlaceholderText("Tapez un N° chèque (7 chiffres), N° traite, débiteur, référence, huissier, boîte archive…")
        self._ed_q.textChanged.connect(self._filter)
        vl.addWidget(self._ed_q)

        self._tbl = QTableWidget(0, 5)
        self._tbl.setHorizontalHeaderLabels(["Référence", "Débiteur", "Élément trouvé", "Reste dû", "Statut"])
        self._tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl)
        self._tbl.doubleClicked.connect(self._accept_selected)
        vl.addWidget(self._tbl, 1)

        row = QHBoxLayout()
        row.addStretch()
        btn_go = QPushButton("Ouvrir ce dossier")
        btn_go.setStyleSheet(btn_style(COLORS["primary"]))
        btn_go.clicked.connect(self._accept_selected)
        btn_c = QPushButton("Fermer")
        btn_c.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_c.clicked.connect(self.reject)
        row.addWidget(btn_c)
        row.addWidget(btn_go)
        vl.addLayout(row)
        self._ed_q.setFocus()

    def _load_index(self):
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        try:
            from models import DossierRecouvrement
            rows_idx: list[Any] = session.query(DossierRecouvrement).filter_by(societe_id=self.societe_id).all()
            for d in rows_idx:
                ch_l = _safe_json(getattr(d, "cheques_impayes_json", None), [])
                tr_l = _safe_json(getattr(d, "traites_impayees_json", None), [])
                suivi = _safe_json(getattr(d, "suivi_physique_json", None), {})
                extra = []
                if suivi.get("boite_archive"):
                    extra.append(f"Boîte {suivi['boite_archive']}")
                for ch in ch_l:
                    extra.append(f"Chèque {ch.get('numero', '')} ({ch.get('banque', '')})")
                for tr in tr_l:
                    extra.append(f"Traite {tr.get('numero', '')} ({tr.get('banque', '')})")
                if d.intervenant_nom:
                    extra.append(str(d.intervenant_nom))
                summary = " · ".join(extra[:4]) or "Dossier"
                hay = " ".join([
                    str(d.reference or ""), str(d.debiteur_nom or ""), str(d.debiteur_mf or ""),
                    str(d.intervenant_nom or ""), str(d.notes or ""), " ".join(extra),
                ]).lower()
                self._items_cache.append({
                    "id": int(d.id),
                    "reference": str(d.reference or ""),
                    "debiteur": str(d.debiteur_nom or ""),
                    "summary": summary,
                    "reste": _fmt_dt(d.reste_a_recouvrer),
                    "statut": STATUT_LABELS.get(d.statut or "AMIABLE", d.statut or ""),
                    "hay": hay,
                })
        finally:
            session.close()

    def _filter(self):
        kw = self._ed_q.text().strip().lower()
        self._tbl.setRowCount(0)
        self._row_ids: dict[int, int] = {}
        for it in self._items_cache:
            if kw and kw not in it["hay"]:
                continue
            r = self._tbl.rowCount()
            self._tbl.insertRow(r)
            self._row_ids[r] = it["id"]
            for c, k in enumerate(("reference", "debiteur", "summary", "reste", "statut")):
                self._tbl.setItem(r, c, QTableWidgetItem(it[k]))
        if self._tbl.rowCount() > 0:
            self._tbl.selectRow(0)

    def _accept_selected(self):
        r = self._tbl.currentRow()
        if r >= 0 and r in self._row_ids:
            self.selected_dossier_id = self._row_ids[r]
            self.accept()


class _AuditCoherenceDialog(QDialog):
    """Outil d'audit de cohérence en 1 clic + correction automatique + journal d'audit dédié."""

    def __init__(self, parent, db_manager, societe_id: int):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.changed = False

        self.setWindowTitle("🛡️ Audit de cohérence en 1 clic & Journal d'audit Recouvrement")
        self.setModal(True)
        self.resize(980, 620)
        self._build_ui()
        self._run_audit()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(8)
        vl.setContentsMargins(12, 12, 12, 12)

        tabs = QTabWidget()

        tab_a = QWidget()
        va = QVBoxLayout(tab_a)
        top = QHBoxLayout()
        self._lbl_score = QLabel("Score de cohérence : —")
        self._lbl_score.setStyleSheet("font-size: 11pt; font-weight: 700;")
        btn_re = QPushButton("🔄 Relancer l'audit")
        btn_re.setStyleSheet(btn_style(COLORS["primary"]))
        btn_re.clicked.connect(self._run_audit)
        btn_fix = QPushButton("🔧 Corriger automatiquement les écarts")
        btn_fix.setStyleSheet(btn_style(COLORS["success"]))
        btn_fix.clicked.connect(self._auto_fix)
        top.addWidget(self._lbl_score, 1)
        top.addWidget(btn_re)
        top.addWidget(btn_fix)
        va.addLayout(top)

        self._tbl_anom = QTableWidget(0, 5)
        self._tbl_anom.setHorizontalHeaderLabels(["Sévérité", "Code", "Dossier", "Anomalie détectée", "Auto-corrigeable"])
        self._tbl_anom.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_anom.verticalHeader().setVisible(False)
        self._tbl_anom.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_anom)
        va.addWidget(self._tbl_anom, 1)
        tabs.addTab(tab_a, "🛡️ Audit de cohérence")

        tab_log = QWidget()
        vl_log = QVBoxLayout(tab_log)
        self._tbl_log = QTableWidget(0, 4)
        self._tbl_log.setHorizontalHeaderLabels(["Horodatage", "Dossier", "Action", "Détails"])
        self._tbl_log.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_log.verticalHeader().setVisible(False)
        self._tbl_log.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_log)
        vl_log.addWidget(self._tbl_log, 1)
        tabs.addTab(tab_log, "📋 Journal d'audit dédié")

        vl.addWidget(tabs, 1)
        foot = QHBoxLayout()
        foot.addStretch()
        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

    def _run_audit(self):
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        try:
            from models import DossierRecouvrement
            dossiers = session.query(DossierRecouvrement).filter_by(societe_id=self.societe_id).all()
            from recouvrement_juridique import load_recouvrement_params
            seuil_s = int(load_recouvrement_params(self.societe_id).get("seuil_sortie_j", 3))
            res = auditer_coherence_recouvrement(dossiers, seuil_sortie_j=seuil_s)
            self._lbl_score.setText(
                f"Score de cohérence : {res['score_sante_pct']} %  ·  "
                f"{res['nb_dossiers_audites']} dossier(s) audité(s)  ·  {res['nb_anomalies']} anomalie(s)"
            )
            self._tbl_anom.setRowCount(0)
            for a in res["anomalies"]:
                r = self._tbl_anom.rowCount()
                self._tbl_anom.insertRow(r)
                vals = [
                    a["severity"], a["code"], a["reference"], a["message"],
                    "✅ Oui" if a["auto_fixable"] else "Manuel",
                ]
                for c, v in enumerate(vals):
                    it = QTableWidgetItem(str(v))
                    if c == 0:
                        it.setForeground(QColor("#DC2626" if v == "CRITICAL" else ("#D97706" if v == "HIGH" else "#2563EB")))
                    self._tbl_anom.setItem(r, c, it)

            # Charger le journal d'audit dédié
            self._tbl_log.setRowCount(0)
            logs: list[tuple[str, str, str, str]] = []
            for d in dossiers:
                for entry in _safe_json(getattr(d, "audit_log_json", None), []):
                    logs.append((
                        str(entry.get("timestamp") or ""),
                        str(d.reference or ""),
                        str(entry.get("action") or ""),
                        str(entry.get("details") or ""),
                    ))
            logs.sort(key=lambda x: x[0], reverse=True)
            for ts, ref, act, det in logs:
                r = self._tbl_log.rowCount()
                self._tbl_log.insertRow(r)
                for c, v in enumerate((ts, ref, act, det)):
                    self._tbl_log.setItem(r, c, QTableWidgetItem(v))
        finally:
            session.close()

    def _auto_fix(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        try:
            from models import DossierRecouvrement
            dossiers: list[Any] = session.query(DossierRecouvrement).filter_by(societe_id=self.societe_id).all()
            fixed = 0
            for d in dossiers:
                changes: list[str] = []
                paiements = _safe_json(getattr(d, "paiements_json", None), [])
                if paiements:
                    synt = synthetiser_paiements(paiements)
                    if abs(synt["total_recouvre"] - float(d.montant_recouvre or 0.0)) > 0.005:
                        d.montant_recouvre = synt["total_recouvre"]
                        changes.append(f"montant_recouvre→{synt['total_recouvre']:.3f}")
                    if abs(synt["total_remises"] - float(getattr(d, "remises_accordees", 0.0) or 0.0)) > 0.005:
                        d.remises_accordees = synt["total_remises"]
                        changes.append(f"remises→{synt['total_remises']:.3f}")
                if d.statut == "RECOUVRE" and d.reste_a_recouvrer > 0.005:
                    d.statut = "AMIABLE"
                    changes.append("statut RECOUVRE→AMIABLE")
                elif d.statut not in ("RECOUVRE", "IRRECOUVRABLE") and d.montant_total_du > 0.005 and d.reste_a_recouvrer <= 0.005:
                    d.statut = "RECOUVRE"
                    changes.append("statut→RECOUVRE")
                if changes:
                    aud = _safe_json(getattr(d, "audit_log_json", None), [])
                    d.audit_log_json = json.dumps(
                        append_audit_entry(aud, "AUTO_FIX_AUDIT", ", ".join(changes)),
                        ensure_ascii=False,
                    )
                    fixed += 1
            session.commit()
            self.changed = True
            styled_info(self, "Correction terminée ✅", f"{fixed} dossier(s) synchronisé(s) et journalisé(s).")
            self._run_audit()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()


class _ParametresRecouvrementDialog(QDialog):
    """Paramétrage par société des délais de workflow (3/15/30/45/90 j), du taux BCT (8 %/an) et du seuil sortie signature."""

    def __init__(self, parent, societe_id: Optional[int] = None):
        super().__init__(parent)
        self.societe_id = societe_id
        self.saved = False
        self.setWindowTitle("⚙️ Paramètres du module Recouvrement")
        self.setModal(True)
        self.setMinimumWidth(460)
        self._build_ui()
        auto_fit_dialog(self)

    def _build_ui(self):
        from recouvrement_juridique import load_recouvrement_params
        p = load_recouvrement_params(self.societe_id)

        vl = QVBoxLayout(self)
        vl.setSpacing(10)
        vl.setContentsMargins(14, 14, 14, 14)

        fl = QFormLayout()
        fl.setSpacing(8)

        def _mk_spin(val: int, lo: int = 1, hi: int = 365, suf: str = " jours") -> QSpinBox:
            sp = QSpinBox()
            sp.setRange(lo, hi)
            sp.setValue(val)
            sp.setSuffix(suf)
            return sp

        self._sp_rel = _mk_spin(int(p["relance"]))
        self._sp_mdm = _mk_spin(int(p["mdm"]))
        self._sp_src = _mk_spin(int(p["amiable_src"]))
        self._sp_jud = _mk_spin(int(p["judiciaire"]))
        self._sp_long = _mk_spin(int(p["contentieux_long"]))
        self._sp_sortie = _mk_spin(int(p["seuil_sortie_j"]))

        self._sp_bct = QDoubleSpinBox()
        self._sp_bct.setRange(0.0, 30.0)
        self._sp_bct.setDecimals(2)
        self._sp_bct.setSingleStep(0.25)
        self._sp_bct.setValue(float(p["taux_bct_pct"]))
        self._sp_bct.setSuffix(" % / an")

        fl.addRow("Délai étape Relance amiable :", self._sp_rel)
        fl.addRow("Délai étape Mise en demeure (MDM) :", self._sp_mdm)
        fl.addRow("Délai étape Amiable / SRC :", self._sp_src)
        fl.addRow("Délai étape Judiciaire :", self._sp_jud)
        fl.addRow("Délai alerte contentieux urgent :", self._sp_long)
        fl.addRow("Taux d'intérêt légal BCT :", self._sp_bct)
        fl.addRow("Seuil alerte sortie signature :", self._sp_sortie)
        vl.addLayout(fl)

        row = QHBoxLayout()
        row.addStretch()
        btn_c = QPushButton("Annuler")
        btn_c.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_c.clicked.connect(self.reject)
        btn_ok = QPushButton("💾 Enregistrer")
        btn_ok.setStyleSheet(btn_style(COLORS["success"]))
        btn_ok.clicked.connect(self._on_save)
        row.addWidget(btn_c)
        row.addWidget(btn_ok)
        vl.addLayout(row)

    def _on_save(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        from recouvrement_juridique import save_recouvrement_params
        try:
            save_recouvrement_params(
                {
                    "relance": self._sp_rel.value(),
                    "mdm": self._sp_mdm.value(),
                    "amiable_src": self._sp_src.value(),
                    "judiciaire": self._sp_jud.value(),
                    "contentieux_long": self._sp_long.value(),
                    "taux_bct_pct": self._sp_bct.value(),
                    "seuil_sortie_j": self._sp_sortie.value(),
                },
                societe_id=self.societe_id,
            )
            self.saved = True
            self.accept()
        except Exception as e:
            styled_critical(self, "Erreur sauvegarde paramètres", str(e))


class _EmailRecouvrementDialog(QDialog):
    """Préparation d'envoi d'e-mail (Débiteur / Huissier / Maître / SRC) avec PDF en pièce jointe."""

    def __init__(self, parent, societe: Any, dossier: Any, pdf_path: str = ""):
        super().__init__(parent)
        self.societe = societe
        self.dossier = dossier
        self.log_requested = False
        self.final_to = ""
        self.final_dest_role = "DEBITEUR"
        self.final_subject = ""
        self.final_body = ""
        self.final_pdf = pdf_path

        self.setWindowTitle(f"📧 Envoyer par e-mail — {dossier.reference}")
        self.setModal(True)
        self.resize(680, 500)
        self._build_ui()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(8)
        vl.setContentsMargins(14, 14, 14, 14)

        fl = QFormLayout()
        self._cb_dest = QComboBox()
        deb_mail = str(getattr(self.dossier, "debiteur_email", None) or "")
        int_mail = str(getattr(self.dossier, "intervenant_email", None) or "")
        self._cb_dest.addItem(f"Débiteur ({deb_mail or 'non renseigné'})", userData=deb_mail)
        self._cb_dest.addItem(f"Intervenant ({int_mail or 'non renseigné'})", userData=int_mail)
        self._cb_dest.currentIndexChanged.connect(lambda: self._ed_to.setText(str(self._cb_dest.currentData() or "")))

        self._ed_to = QLineEdit(deb_mail)
        self._ed_to.setPlaceholderText("adresse@domaine.tn")

        soc_nom = str(getattr(self.societe, "raison_sociale", None) or "Notre Société")
        self._ed_subj = QLineEdit(f"[{soc_nom}] Dossier de recouvrement {self.dossier.reference}")

        row_pdf = QHBoxLayout()
        self._ed_pdf = QLineEdit(self.final_pdf)
        self._ed_pdf.setPlaceholderText("Chemin du PDF officiel à joindre (optionnel)…")
        btn_br = QPushButton("📂 Choisir PDF…")
        btn_br.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_br.clicked.connect(self._browse_pdf)
        btn_dir = QPushButton("📁 Ouvrir dossier")
        btn_dir.setStyleSheet(btn_style(COLORS["info"]))
        btn_dir.clicked.connect(self._open_pdf_folder)
        row_pdf.addWidget(self._ed_pdf, 1)
        row_pdf.addWidget(btn_br)
        row_pdf.addWidget(btn_dir)

        self._ed_body = QTextEdit()
        self._ed_body.setPlainText(
            f"Bonjour {self.dossier.debiteur_nom or ''},\n\n"
            f"Veuillez trouver ci-joint le document relatif au dossier de recouvrement n° {self.dossier.reference} "
            f"(solde restant dû : {_fmt_dt(self.dossier.reste_a_recouvrer)}).\n\n"
            f"Nous restons à votre disposition pour toute régularisation.\n\n"
            f"Cordialement,\nService Recouvrement — {soc_nom}"
        )

        fl.addRow("Destinataire rapide :", self._cb_dest)
        fl.addRow("À (e-mail) :", self._ed_to)
        fl.addRow("Objet :", self._ed_subj)
        fl.addRow("Pièce jointe PDF :", row_pdf)
        vl.addLayout(fl)
        vl.addWidget(self._ed_body, 1)

        btns = QHBoxLayout()
        btn_mail = QPushButton("📧 Ouvrir dans le client e-mail")
        btn_mail.setStyleSheet(btn_style(COLORS["success"]))
        btn_mail.clicked.connect(self._open_mailto)

        btn_log = QPushButton("💾 Journaliser l'envoi dans le dossier")
        btn_log.setStyleSheet(btn_style(COLORS["primary"]))
        btn_log.clicked.connect(self._on_log)

        btn_c = QPushButton("Fermer")
        btn_c.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_c.clicked.connect(self.reject)

        btns.addWidget(btn_mail)
        btns.addWidget(btn_log)
        btns.addStretch()
        btns.addWidget(btn_c)
        vl.addLayout(btns)

    def _browse_pdf(self):
        p, _ = QFileDialog.getOpenFileName(self, "Choisir un PDF à joindre", "", "PDF (*.pdf);;Tous (*.*)")
        if p:
            self._ed_pdf.setText(p)

    def _open_pdf_folder(self):
        p = self._ed_pdf.text().strip()
        if p and os.path.exists(p):
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(os.path.abspath(p))))
        else:
            styled_info(self, "Aucun fichier", "Sélectionnez d'abord un PDF existant.")

    def _open_mailto(self):
        from recouvrement_juridique import build_mailto_url
        body = self._ed_body.toPlainText()
        pdf_p = self._ed_pdf.text().strip()
        if pdf_p:
            body += f"\n\n[Pièce jointe à annexer : {os.path.basename(pdf_p)}]"
        url = build_mailto_url(self._ed_to.text().strip(), self._ed_subj.text().strip(), body)
        QDesktopServices.openUrl(QUrl(url))

    def _on_log(self):
        self.log_requested = True
        self.final_to = self._ed_to.text().strip()
        if self._cb_dest.currentIndex() == 1:
            t_int = str(getattr(self.dossier, "type_intervenant", None) or "SOCIETE_RECOUVREMENT")
            self.final_dest_role = t_int if t_int in ("HUISSIER", "AVOCAT", "SOCIETE_RECOUVREMENT") else "SOCIETE_RECOUVREMENT"
        else:
            self.final_dest_role = "DEBITEUR"
        self.final_subject = self._ed_subj.text().strip()
        self.final_body = self._ed_body.toPlainText().strip()
        self.final_pdf = self._ed_pdf.text().strip()
        self.accept()


class _GlobalCommandPaletteDialog(QDialog):
    """Palette de recherche & navigation globale rapide (Ctrl+K) pour toute l'application GestionDeclarations_Qt."""

    def __init__(self, parent, db_manager, societe_id: Optional[int] = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.selected_action: Optional[tuple[str, Any]] = None
        self._entries: list[dict[str, Any]] = []
        self._row_actions: dict[int, tuple[str, Any]] = {}

        self.setWindowTitle("⚡ Palette globale rapide (Ctrl+K) — Factures · Tiers · Salariés · Loyers · Recouvrement")
        self.setModal(True)
        self.resize(820, 500)
        self._build_ui()
        self._load_index()
        self._filter()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(8)
        vl.setContentsMargins(12, 12, 12, 12)

        self._ed_q = QLineEdit()
        self._ed_q.setPlaceholderText("Rechercher une facture, un tiers, un salarié, un contrat de location ou un dossier de recouvrement…")
        self._ed_q.textChanged.connect(self._filter)
        vl.addWidget(self._ed_q)

        self._tbl = QTableWidget(0, 4)
        self._tbl.setHorizontalHeaderLabels(["Module", "Référence / Nom", "Détail", "Montant / Statut"])
        self._tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl)
        self._tbl.doubleClicked.connect(self._accept_selected)
        vl.addWidget(self._tbl, 1)

        row = QHBoxLayout()
        row.addStretch()
        btn_c = QPushButton("Fermer")
        btn_c.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_c.clicked.connect(self.reject)
        btn_go = QPushButton("Ouvrir")
        btn_go.setStyleSheet(btn_style(COLORS["primary"]))
        btn_go.clicked.connect(self._accept_selected)
        row.addWidget(btn_c)
        row.addWidget(btn_go)
        vl.addLayout(row)
        self._ed_q.setFocus()

    def _load_index(self):
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        try:
            from models import ContratLocation, DossierRecouvrement, FactureAchat, FactureVente, Tiers

            # 1. Dossiers Recouvrement
            q_rec = session.query(DossierRecouvrement)
            if self.societe_id:
                q_rec = q_rec.filter_by(societe_id=self.societe_id)
            rec_rows: list[Any] = q_rec.order_by(DossierRecouvrement.id.desc()).limit(200).all()
            for d in rec_rows:
                st_code = str(d.statut or "AMIABLE")
                self._entries.append({
                    "module": "⚖️ Recouvrement",
                    "label": f"{d.reference} — {d.debiteur_nom}",
                    "detail": f"Statut : {STATUT_LABELS.get(st_code, st_code)}",
                    "meta": _fmt_dt(d.reste_a_recouvrer),
                    "hay": f"recouvrement {d.reference} {d.debiteur_nom} {d.intervenant_nom or ''} {d.cheques_impayes_json or ''} {d.traites_impayees_json or ''}".lower(),
                    "action": ("RECOUVREMENT", int(d.id)),
                })

            # 2. Tiers (Clients, Fournisseurs, Salariés, Huissiers…)
            q_t = session.query(Tiers)
            if self.societe_id:
                q_t = q_t.filter((Tiers.societe_id == self.societe_id) | (Tiers.societe_id.is_(None)))
            tiers_rows: list[Any] = q_t.order_by(Tiers.nom).limit(300).all()
            for t in tiers_rows:
                tt = getattr(t, "type_tiers", None)
                tt_name = tt.name if hasattr(tt, "name") else str(tt or "")
                tt_lbl = tt.value if hasattr(tt, "value") else tt_name
                is_sal = bool(getattr(t, "is_salarie", False)) or tt_name.upper() in ("SALARIE", "EMPLOYE")
                mod = "💼 Salarié" if is_sal else "👥 Tiers"
                mf_cin = getattr(t, "identifiant_fiscal", None) or getattr(t, "cin", None) or "—"
                self._entries.append({
                    "module": mod,
                    "label": str(t.nom or ""),
                    "detail": f"MF/CIN : {mf_cin} · {tt_lbl}",
                    "meta": str(getattr(t, "telephone", None) or "—"),
                    "hay": f"{mod} {t.nom or ''} {mf_cin} {tt_lbl} {getattr(t, 'telephone', None) or ''}".lower(),
                    "action": ("PAIE" if is_sal else "TIERS", int(t.id)),
                })

            # 3. Factures Ventes & Achats récentes
            q_fv = session.query(FactureVente)
            if self.societe_id:
                q_fv = q_fv.filter_by(societe_id=self.societe_id)
            fv_rows: list[Any] = q_fv.order_by(FactureVente.id.desc()).limit(250).all()
            for fv in fv_rows:
                self._entries.append({
                    "module": "🧾 Facture Vente",
                    "label": str(fv.facture_numero or f"#{fv.id}"),
                    "detail": f"Client : {fv.client or '—'} ({fv.date_facture or '—'})",
                    "meta": _fmt_dt(getattr(fv, "total_ttc", 0.0)),
                    "hay": f"facture vente {fv.facture_numero or ''} {fv.client or ''}".lower(),
                    "action": ("FACTURES", int(fv.id)),
                })

            q_fa = session.query(FactureAchat)
            if self.societe_id:
                q_fa = q_fa.filter_by(societe_id=self.societe_id)
            fa_rows: list[Any] = q_fa.order_by(FactureAchat.id.desc()).limit(250).all()
            for fa in fa_rows:
                self._entries.append({
                    "module": "🛒 Facture Achat",
                    "label": str(fa.facture_numero or f"#{fa.id}"),
                    "detail": f"Fournisseur : {fa.fournisseur or '—'} ({fa.date_facture or '—'})",
                    "meta": _fmt_dt(getattr(fa, "total_ttc", 0.0)),
                    "hay": f"facture achat {fa.facture_numero or ''} {fa.fournisseur or ''}".lower(),
                    "action": ("FACTURES", int(fa.id)),
                })

            # 4. Contrats de location
            q_cl = session.query(ContratLocation)
            if self.societe_id:
                q_cl = q_cl.filter_by(societe_id=self.societe_id)
            cl_rows: list[Any] = q_cl.order_by(ContratLocation.id.desc()).limit(150).all()
            for cl in cl_rows:
                desig = str(getattr(cl, "designation_local", None) or f"Contrat #{cl.id}")
                bailleur = str(getattr(cl, "bailleur_nom", None) or "")
                adr_loc = str(getattr(cl, "adresse_local", None) or "")
                det = " · ".join(x for x in (bailleur, adr_loc) if x) or "—"
                self._entries.append({
                    "module": "🏠 Contrat Location",
                    "label": desig,
                    "detail": det,
                    "meta": _fmt_dt(getattr(cl, "loyer_mensuel_ht", 0.0)),
                    "hay": f"location loyer {desig} {bailleur} {adr_loc}".lower(),
                    "action": ("LOYERS", int(cl.id)),
                })
        except Exception as e:
            import logging
            logging.getLogger(__name__).warning(f"_GlobalCommandPaletteDialog._load_index: {e}")
        finally:
            session.close()

    def _filter(self):
        kw = self._ed_q.text().strip().lower()
        self._tbl.setRowCount(0)
        self._row_actions.clear()
        shown = 0
        for it in self._entries:
            if kw and kw not in it["hay"]:
                continue
            r = self._tbl.rowCount()
            self._tbl.insertRow(r)
            self._row_actions[r] = it["action"]
            for c, k in enumerate(("module", "label", "detail", "meta")):
                self._tbl.setItem(r, c, QTableWidgetItem(it[k]))
            shown += 1
            if shown >= 150:
                break
        if self._tbl.rowCount() > 0:
            self._tbl.selectRow(0)

    def _accept_selected(self):
        r = self._tbl.currentRow()
        if r >= 0 and r in self._row_actions:
            self.selected_action = self._row_actions[r]
            self.accept()


class _FileAppelsDialog(QDialog):
    """File d'appels & relances prioritaires triée par score automatique (0–100)."""

    def __init__(self, parent, db_manager, societe_id: int):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.selected_dossier_id: Optional[int] = None
        self._row_ids: dict[int, int] = {}

        self.setWindowTitle("📞 File d'appels prioritaires (Scoring automatique 0–100)")
        self.setModal(True)
        self.resize(960, 560)
        self._build_ui()
        self._load()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(8)
        vl.setContentsMargins(12, 12, 12, 12)

        vl.addWidget(QLabel(
            "Dossiers actifs classés automatiquement par ordre de priorité "
            "(montant, ancienneté, voie pénale Loi 2024-41, préavis BCT 7 j, rupture d'accord, prescription) :"
        ))
        self._tbl = QTableWidget(0, 7)
        self._tbl.setHorizontalHeaderLabels([
            "Score", "Priorité", "Référence", "Débiteur", "Téléphone", "Reste dû", "Facteurs clés",
        ])
        self._tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl)
        self._tbl.doubleClicked.connect(self._select_and_close)
        vl.addWidget(self._tbl, 1)

        row = QHBoxLayout()
        row.addStretch()
        btn_go = QPushButton("🎯 Sélectionner ce dossier pour relancer")
        btn_go.setStyleSheet(btn_style(COLORS["primary"]))
        btn_go.clicked.connect(self._select_and_close)
        btn_c = QPushButton("Fermer")
        btn_c.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_c.clicked.connect(self.reject)
        row.addWidget(btn_c)
        row.addWidget(btn_go)
        vl.addLayout(row)

    def _load(self):
        from recouvrement_juridique import calculer_score_priorite_dossier
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        try:
            from models import DossierRecouvrement
            dossiers: list[Any] = session.query(DossierRecouvrement).filter_by(societe_id=self.societe_id).all()
            scored = []
            for d in dossiers:
                sc = calculer_score_priorite_dossier(d)
                if sc["score"] > 0:
                    scored.append((sc["score"], sc, d))
            scored.sort(key=lambda x: x[0], reverse=True)

            self._tbl.setRowCount(0)
            self._row_ids.clear()
            for score_val, sc, d in scored:
                r = self._tbl.rowCount()
                self._tbl.insertRow(r)
                self._row_ids[r] = int(d.id)
                niv = str(sc["niveau"])
                col = "#DC2626" if niv == "CRITIQUE" else ("#D97706" if niv == "HAUTE" else "#2563EB")
                vals = [
                    f"{score_val}/100", niv, str(d.reference or ""), str(d.debiteur_nom or ""),
                    str(d.debiteur_telephone or "—"), _fmt_dt(d.reste_a_recouvrer),
                    " · ".join(sc["facteurs"]),
                ]
                for c, v in enumerate(vals):
                    it = QTableWidgetItem(v)
                    if c in (0, 1):
                        it.setForeground(QColor(col))
                        it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    elif c == 5:
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self._tbl.setItem(r, c, it)
        finally:
            session.close()

    def _select_and_close(self):
        r = self._tbl.currentRow()
        if r >= 0 and r in self._row_ids:
            self.selected_dossier_id = self._row_ids[r]
            self.accept()


class _ActionsParLotDialog(QDialog):
    """Actions par lot multi-dossiers : remise groupée SRC + Bordereau PDF, passage Irrécouvrable + PV PDF."""

    def __init__(self, parent, db_manager, societe_id: int, preview_cb=None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self._preview_cb = preview_cb
        self.changed = False
        self._row_ids: dict[int, int] = {}

        self.setWindowTitle("📦 Actions par lot (Remise groupée SRC · Irrécouvrables · Bordereaux PDF)")
        self.setModal(True)
        self.resize(960, 600)
        self._build_ui()
        self._load()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(8)
        vl.setContentsMargins(12, 12, 12, 12)

        top = QHBoxLayout()
        self._ed_src_nom = QLineEdit()
        self._ed_src_nom.setPlaceholderText("Nom de la Société de Recouvrement (SRC) pour remise groupée…")
        btn_all = QPushButton("☑️ Tout cocher")
        btn_all.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_all.clicked.connect(lambda: self._set_all_checks(True))
        btn_none = QPushButton("☐ Tout décocher")
        btn_none.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_none.clicked.connect(lambda: self._set_all_checks(False))
        top.addWidget(QLabel("SRC cible :"))
        top.addWidget(self._ed_src_nom, 1)
        top.addWidget(btn_all)
        top.addWidget(btn_none)
        vl.addLayout(top)

        self._tbl = QTableWidget(0, 6)
        self._tbl.setHorizontalHeaderLabels(["✓", "Référence", "Débiteur", "Statut actuel", "Intervenant", "Reste dû"])
        self._tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self._tbl.setColumnWidth(0, 38)
        apply_table_theme(self._tbl)
        vl.addWidget(self._tbl, 1)

        btns = QHBoxLayout()
        btn_src = QPushButton("🤝 Remettre en lot à la SRC + Bordereau PDF")
        btn_src.setStyleSheet(btn_style(COLORS["primary"]))
        btn_src.clicked.connect(lambda: self._apply_batch("SRC"))

        btn_irr = QPushButton("📉 Passer en Irrécouvrable + PV PDF")
        btn_irr.setStyleSheet(btn_style(COLORS["danger"]))
        btn_irr.clicked.connect(lambda: self._apply_batch("IRRECOUVRABLE"))

        btn_c = QPushButton("Fermer")
        btn_c.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_c.clicked.connect(self.accept)

        btns.addWidget(btn_src)
        btns.addWidget(btn_irr)
        btns.addStretch()
        btns.addWidget(btn_c)
        vl.addLayout(btns)

    def _load(self):
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        try:
            from models import DossierRecouvrement
            dossiers: list[Any] = (
                session.query(DossierRecouvrement)
                .filter_by(societe_id=self.societe_id)
                .order_by(DossierRecouvrement.id.desc())
                .all()
            )
            self._tbl.setRowCount(0)
            self._row_ids.clear()
            for d in dossiers:
                if str(d.statut or "").upper() == "RECOUVRE":
                    continue
                r = self._tbl.rowCount()
                self._tbl.insertRow(r)
                self._row_ids[r] = int(d.id)
                chk = QTableWidgetItem("")
                chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                chk.setCheckState(Qt.CheckState.Unchecked)
                self._tbl.setItem(r, 0, chk)
                for c, v in enumerate([
                    str(d.reference or ""), str(d.debiteur_nom or ""),
                    STATUT_LABELS.get(str(d.statut or "AMIABLE"), str(d.statut or "")),
                    str(d.intervenant_nom or "Interne"), _fmt_dt(d.reste_a_recouvrer),
                ], 1):
                    it = QTableWidgetItem(v)
                    if c == 5:
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    self._tbl.setItem(r, c, it)
        finally:
            session.close()

    def _set_all_checks(self, checked: bool):
        st = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for r in range(self._tbl.rowCount()):
            it = self._tbl.item(r, 0)
            if it is not None:
                it.setCheckState(st)

    def _apply_batch(self, mode: str):
        from compat_bridge import require_write
        if not require_write(self):
            return
        sel_ids = [
            self._row_ids[r]
            for r in range(self._tbl.rowCount())
            if (it := self._tbl.item(r, 0)) is not None and it.checkState() == Qt.CheckState.Checked
        ]
        if not sel_ids:
            styled_warning(self, "Sélection requise", "Cochez au moins un dossier.")
            return
        src_nom = self._ed_src_nom.text().strip()
        out_path, _ = QFileDialog.getSaveFileName(
            self, "Enregistrer le bordereau groupé PDF",
            f"bordereau_{mode.lower()}_{date.today().strftime('%Y%m%d')}.pdf", "PDF (*.pdf)",
        )
        if not out_path:
            return
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        try:
            from models import DossierRecouvrement, Societe
            from recouvrement_pdf_qt import generer_bordereau_lot_pdf
            soc: Any = session.get(Societe, self.societe_id)
            dossiers_sel: list[Any] = (
                session.query(DossierRecouvrement)
                .filter(DossierRecouvrement.societe_id == self.societe_id, DossierRecouvrement.id.in_(sel_ids))
                .all()
            )
            for d in dossiers_sel:
                if mode == "SRC":
                    d.statut = "RECOUVREMENT_EXTERNE"
                    d.type_intervenant = "SOCIETE_RECOUVREMENT"
                    if src_nom:
                        d.intervenant_nom = src_nom
                else:
                    d.statut = "IRRECOUVRABLE"
                d.date_derniere_action = date.today().isoformat()
                aud = _safe_json(getattr(d, "audit_log_json", None), [])
                d.audit_log_json = json.dumps(
                    append_audit_entry(aud, f"LOT_{mode}", f"Traitement par lot ({len(dossiers_sel)} dossiers)"),
                    ensure_ascii=False,
                )
            session.commit()
            if soc is not None:
                generer_bordereau_lot_pdf(out_path, soc, dossiers_sel, type_bordereau=mode, intervenant_nom=src_nom)
                QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_path)))
            self.changed = True
            styled_info(self, "Traitement par lot terminé ✅", f"{len(dossiers_sel)} dossier(s) mis à jour et bordereau PDF généré.")
            self._load()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur traitement par lot", str(e))
        finally:
            session.close()
