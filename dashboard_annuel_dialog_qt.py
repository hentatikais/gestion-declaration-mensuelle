# -*- coding: utf-8 -*-
# dashboard_annuel_dialog_qt.py
"""
Tableau de Bord Annuel — PySide6 (Sprint 3 — #1)

Vue synthétique sur un exercice complet pour une société :
  - 5 cartes KPI (CA Ventes HT + évolution N-1, Achats HT, Marge Brute %, TVA Nette, Total RS)
  - Graphique en barres groupées Jan → Déc (CA / Achats / Marge Brute) en pur QPainter
  - Alertes automatiques (mois non déclarés, factures sans tiers, règlements en retard)
  - Export Excel (.xlsx)
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Optional

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QSpinBox, QFrame, QFileDialog, QGroupBox, QWidget
)
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QPainter, QColor, QPen, QFont

from constants import MOIS_NOMS
from theme_qt import COLORS
from msgbox_qt import styled_info, styled_critical, _btn_style

logger = logging.getLogger(__name__)


class _MonthlyBarChartWidget(QWidget):
    """Graphique en barres groupées (Ventes / Achats / Marge Brute) sur 12 mois en pur QPainter."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setMinimumHeight(250)
        self._data: list[dict] = [
            {"mois": m, "ventes": 0.0, "achats": 0.0, "marge": 0.0}
            for m in range(1, 13)
        ]

    def set_data(self, monthly_list: list[dict]):
        self._data = monthly_list
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        h = self.height()

        # Fond
        p.fillRect(0, 0, w, h, QColor(COLORS.get("surface", "#FFFFFF")))

        pad_l, pad_r, pad_t, pad_b = 70, 20, 34, 34
        plot_w = max(10, w - pad_l - pad_r)
        plot_h = max(10, h - pad_t - pad_b)

        # Légende en haut
        legend = [
            ("CA Ventes HT", QColor("#3B82F6")),
            ("Achats HT", QColor("#F59E0B")),
            ("Marge Brute", QColor("#10B981")),
        ]
        lx = pad_l
        p.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        for name, col in legend:
            p.fillRect(lx, 8, 12, 12, col)
            p.setPen(QColor(COLORS.get("text_primary", "#0F172A")))
            p.drawText(lx + 16, 18, name)
            lx += 115

        # Bornes Y
        vals = []
        for d in self._data:
            vals.extend([d["ventes"], d["achats"], d["marge"]])
        max_v = max([0.0] + vals)
        min_v = min([0.0] + vals)
        if max_v == min_v:
            max_v = 100.0
        span = max_v - min_v

        def y_of(v: float) -> float:
            return pad_t + plot_h * (1.0 - (v - min_v) / span)

        zero_y = y_of(0.0)

        # Grille horizontale (4 niveaux)
        p.setFont(QFont("Segoe UI", 8))
        grid_pen = QPen(QColor("#E2E8F0"), 1, Qt.PenStyle.DashLine)
        for i in range(5):
            val = min_v + (span * i / 4.0)
            yy = y_of(val)
            p.setPen(grid_pen)
            p.drawLine(pad_l, int(yy), w - pad_r, int(yy))
            p.setPen(QColor("#64748B"))
            lbl_v = f"{val/1000:.1f}k" if abs(val) >= 1000 else f"{val:.0f}"
            p.drawText(QRectF(4, yy - 8, pad_l - 10, 16),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, lbl_v)

        # Axe zéro
        p.setPen(QPen(QColor("#94A3B8"), 1.2))
        p.drawLine(pad_l, int(zero_y), w - pad_r, int(zero_y))

        # Barres par mois
        group_w = plot_w / 12.0
        bar_w = max(4.0, min(16.0, (group_w - 10.0) / 3.0))

        for idx, d in enumerate(self._data):
            gx = pad_l + idx * group_w + (group_w - 3 * bar_w - 4) / 2.0
            series = [
                (d["ventes"], QColor("#3B82F6")),
                (d["achats"], QColor("#F59E0B")),
                (d["marge"], QColor("#10B981") if d["marge"] >= 0 else QColor("#EF4444")),
            ]
            for s_i, (val, col) in enumerate(series):
                bx = gx + s_i * (bar_w + 2)
                by = y_of(val)
                top_y = min(by, zero_y)
                bh = max(1.0, abs(by - zero_y)) if abs(val) > 0.001 else 0.0
                if bh > 0:
                    p.fillRect(QRectF(bx, top_y, bar_w, bh), col)

            # Label mois
            p.setPen(QColor("#475569"))
            m_short = MOIS_NOMS.get(d["mois"], str(d["mois"]))[:3]
            p.drawText(
                QRectF(pad_l + idx * group_w, h - pad_b + 6, group_w, 18),
                Qt.AlignmentFlag.AlignCenter, m_short
            )

        p.end()


def compute_annual_dashboard_data(db_manager, societe_id: Optional[int], annee: int) -> dict:
    """Calcule toutes les métriques annuelles (CA, Achats, Marge, TVA, RS, N-1, Alertes)."""
    from models import (
        Societe, DeclarationMensuelle, FactureAchat, FactureVente,
        RetenueSource, TVA
    )

    res = {
        "societe_nom": "—",
        "annee": annee,
        "monthly": [{"mois": m, "ventes": 0.0, "achats": 0.0, "marge": 0.0} for m in range(1, 13)],
        "ca_total": 0.0,
        "achats_total": 0.0,
        "marge_total": 0.0,
        "ca_n1_total": 0.0,
        "tva_nette_total": 0.0,
        "rs_total": 0.0,
        "alerts": [],
    }

    session = db_manager.get_session() if db_manager else None
    if not session:
        return res

    try:
        from compat_bridge import get_current_user
        from permissions_manager import can_access_societe, filter_accessible_societes
        _u = get_current_user()
        if societe_id is None:
            socs = filter_accessible_societes(
                _u, session.query(Societe).order_by(Societe.raison_sociale).all()
            )
            if socs:
                societe_id = socs[0].id
        if societe_id is None or not can_access_societe(_u, societe_id):
            return res

        soc = session.get(Societe, societe_id)
        res["societe_nom"] = soc.raison_sociale if soc else f"Société #{societe_id}"

        from utils_fiscal import active_declarations_for_year
        from utils_math import ratio_exercice_n, is_achat_hors_marge_brute
        decls_map = active_declarations_for_year(session, societe_id, annee)
        decl_ids = list(decls_map.keys())
        declared_months = set(decls_map.values())

        if decl_ids:
            for fv in session.query(FactureVente).filter(FactureVente.declaration_id.in_(decl_ids)).all():
                m = decls_map.get(fv.declaration_id)
                if m and 1 <= m <= 12:
                    ratio_n = ratio_exercice_n(fv)
                    if ratio_n <= 0.0:
                        continue
                    mult = -1.0 if getattr(fv, "type_facture", "Normal") == "Avoir" else 1.0
                    res["monthly"][m - 1]["ventes"] += round(mult * abs(float(fv.total_ht or 0.0)) * ratio_n, 3)

            for fa in session.query(FactureAchat).filter(FactureAchat.declaration_id.in_(decl_ids)).all():
                if is_achat_hors_marge_brute(getattr(fa, "type_achat", None)):
                    continue
                m = decls_map.get(fa.declaration_id)
                if m and 1 <= m <= 12:
                    ratio_n = ratio_exercice_n(fa)
                    if ratio_n <= 0.0:
                        continue
                    mult = -1.0 if getattr(fa, "type_facture", "Normal") == "Avoir" else 1.0
                    res["monthly"][m - 1]["achats"] += round(mult * abs(float(fa.total_ht or 0.0)) * ratio_n, 3)

            for tva in session.query(TVA).filter(TVA.declaration_id.in_(decl_ids)).all():
                res["tva_nette_total"] += float(getattr(tva, "tva_a_payer", 0.0) or 0.0)

            for rs in session.query(RetenueSource).filter(RetenueSource.declaration_id.in_(decl_ids)).all():
                res["rs_total"] += float(rs.montant or 0.0)

        for row in res["monthly"]:
            row["marge"] = round(row["ventes"] - row["achats"], 3)
            res["ca_total"] += row["ventes"]
            res["achats_total"] += row["achats"]
        res["marge_total"] = round(res["ca_total"] - res["achats_total"], 3)

        # CA N-1 pour comparaison (1 seule déclaration active par mois, même périmètre ratio_exercice_n que N)
        n1_ids = list(active_declarations_for_year(session, societe_id, annee - 1).keys())
        if n1_ids:
            for fv in session.query(FactureVente).filter(FactureVente.declaration_id.in_(n1_ids)).all():
                mult = -1.0 if (getattr(fv, "type_facture", "Normal") or "").strip().lower().startswith("avoir") else 1.0
                r_n1 = ratio_exercice_n(fv)
                if r_n1 > 0.0:
                    res["ca_n1_total"] += mult * abs(float(fv.total_ht or 0.0)) * r_n1

        # Alertes métier
        today = date.today()
        max_m = today.month if annee == today.year else (12 if annee < today.year else 0)
        missing_m = [MOIS_NOMS.get(m, str(m)) for m in range(1, max_m + 1) if m not in declared_months]
        if missing_m:
            res["alerts"].append(f"📅 {len(missing_m)} mois non déclaré(s) : {', '.join(missing_m[:6])}" +
                                 ("…" if len(missing_m) > 6 else ""))

        if decl_ids:
            nb_fa_sans_tiers = session.query(FactureAchat).filter(
                FactureAchat.declaration_id.in_(decl_ids),
                FactureAchat.fournisseur_tiers_id.is_(None),
            ).count()
            nb_fv_sans_tiers = session.query(FactureVente).filter(
                FactureVente.declaration_id.in_(decl_ids),
                FactureVente.client_tiers_id.is_(None),
            ).count()
            if nb_fa_sans_tiers + nb_fv_sans_tiers > 0:
                res["alerts"].append(
                    f"⚠️ {nb_fa_sans_tiers + nb_fv_sans_tiers} facture(s) sans tiers enregistré "
                    f"({nb_fa_sans_tiers} achats, {nb_fv_sans_tiers} ventes)."
                )

            from models import RetenueDetail
            nb_retard = 0
            all_due_fa = session.query(FactureAchat).filter(
                FactureAchat.declaration_id.in_(decl_ids),
                FactureAchat.date_echeance.isnot(None),
            ).all()
            # Pré-calculer les bases groupées par retenue_detail_id pour proratiser les certificats multi-factures
            grp_rd_ids = {fa.retenue_detail_id for fa in all_due_fa if getattr(fa, "retenue_detail_id", None)}
            rd_by_id = {}
            grp_base_by_rd: dict[int, float] = {}
            if grp_rd_ids:
                for rd_o in session.query(RetenueDetail).filter(RetenueDetail.id.in_(grp_rd_ids)).all():
                    rd_by_id[rd_o.id] = rd_o
                for fa_g in session.query(FactureAchat).filter(FactureAchat.retenue_detail_id.in_(grp_rd_ids)).all():
                    if (getattr(fa_g, "type_facture", "Normal") or "").lower().startswith("avoir"):
                        continue
                    b_g = max(0.0, float(fa_g.total_ttc or 0.0) - float(fa_g.timbre or 0.0))
                    grp_base_by_rd[fa_g.retenue_detail_id] = grp_base_by_rd.get(fa_g.retenue_detail_id, 0.0) + b_g

            for fa in all_due_fa:
                if (getattr(fa, "type_facture", "Normal") or "").lower().startswith("avoir"):
                    continue
                rs_ded = 0.0
                rid = getattr(fa, "retenue_detail_id", None)
                if rid and rid in rd_by_id:
                    rd = rd_by_id[rid]
                    if (getattr(rd, "statut_tej", "Actif") or "Actif") != "Annulé":
                        tot_b_rd = grp_base_by_rd.get(rid, 0.0)
                        b_fa = max(0.0, float(fa.total_ttc or 0.0) - float(fa.timbre or 0.0))
                        ratio_rd = (b_fa / tot_b_rd) if tot_b_rd > 0.0 else 1.0
                        rs_ded = round(float(rd.montant_retenue or 0.0) * ratio_rd, 3)
                net_du = max(0.0, float(fa.total_ttc or 0.0) - rs_ded)
                if fa.date_echeance < today and float(fa.montant_paye or 0.0) + 0.005 < net_du:
                    nb_retard += 1
            for fv in session.query(FactureVente).filter(
                FactureVente.declaration_id.in_(decl_ids),
                FactureVente.date_echeance.isnot(None),
            ).all():
                if (getattr(fv, "type_facture", "Normal") or "").strip().lower().startswith("avoir"):
                    continue
                if fv.date_echeance < today and float(fv.montant_paye or 0.0) + 0.005 < float(fv.total_ttc or 0.0):
                    nb_retard += 1
            if nb_retard > 0:
                res["alerts"].append(f"🔴 {nb_retard} facture(s) avec échéance de règlement dépassée.")

        if not res["alerts"]:
            res["alerts"].append("✅ Aucune anomalie détectée sur cet exercice.")

        return res
    finally:
        session.close()


class DashboardAnnuelDialogQt(QDialog):
    """Dialogue Tableau de bord annuel de la société."""

    def __init__(self, parent, db_manager, societe_id: Optional[int] = None, annee: Optional[int] = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.annee = annee or date.today().year
        self._last_data: dict = {}

        self.setWindowTitle("📊 Tableau de Bord Annuel")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.resize(1020, 640)
        self._build_ui()
        self._refresh()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)
        vl.setSpacing(12)

        top = QHBoxLayout()
        self._lbl_title = QLabel("<b>Tableau de bord annuel</b>")
        self._lbl_title.setStyleSheet("font-size: 11.5pt;")
        top.addWidget(self._lbl_title)
        top.addStretch()
        top.addWidget(QLabel("Exercice :"))
        self._spin_annee = QSpinBox()
        self._spin_annee.setRange(2000, 2100)
        self._spin_annee.setValue(self.annee)
        self._spin_annee.setFixedWidth(80)
        self._spin_annee.valueChanged.connect(self._refresh)
        top.addWidget(self._spin_annee)
        vl.addLayout(top)

        # 5 Cartes KPI
        cards = QHBoxLayout()
        cards.setSpacing(8)

        def _card(title: str, bg: str, fg: str):
            fr = QFrame()
            fr.setStyleSheet(f"background:{bg}; border:1px solid {COLORS['border']}; border-radius:8px; padding:8px;")
            fl = QVBoxLayout(fr)
            fl.setContentsMargins(8, 6, 8, 6)
            fl.setSpacing(2)
            lt = QLabel(title)
            lt.setStyleSheet(f"font-size:8.5pt; font-weight:600; color:{COLORS['text_secondary']}; border:none; background:transparent;")
            lv = QLabel("0.000 D")
            lv.setStyleSheet(f"font-size:12.5pt; font-weight:bold; color:{fg}; border:none; background:transparent;")
            ls = QLabel("")
            ls.setStyleSheet(f"font-size:8pt; color:{COLORS['text_muted']}; border:none; background:transparent;")
            fl.addWidget(lt)
            fl.addWidget(lv)
            fl.addWidget(ls)
            return fr, lv, ls

        c1, self._v_ca, self._s_ca = _card("📈 CA Ventes HT", COLORS['info_light'], COLORS['info'])
        c2, self._v_ach, self._s_ach = _card("📉 Achats HT", COLORS['warning_light'], COLORS['warning'])
        c3, self._v_marge, self._s_marge = _card("💹 Marge Brute", COLORS['success_light'], COLORS['success'])
        c4, self._v_tva, self._s_tva = _card("🏛️ TVA Nette à payer", COLORS['error_light'], COLORS['error'])
        c5, self._v_rs, self._s_rs = _card("🧾 Total RS", COLORS['surface_alt'], COLORS['kpi_ret'])
        for c in (c1, c2, c3, c4, c5):
            cards.addWidget(c)
        vl.addLayout(cards)

        # Graphique
        chart_box = QGroupBox("Évolution mensuelle (CA Ventes / Achats / Marge Brute HT)")
        cl = QVBoxLayout(chart_box)
        self._chart = _MonthlyBarChartWidget()
        cl.addWidget(self._chart)
        vl.addWidget(chart_box, stretch=1)

        # Alertes
        alert_box = QGroupBox("🔔 Alertes & Points de vigilance")
        al = QVBoxLayout(alert_box)
        self._lbl_alerts = QLabel("")
        self._lbl_alerts.setWordWrap(True)
        self._lbl_alerts.setStyleSheet("font-size: 9.5pt; line-height: 1.4;")
        al.addWidget(self._lbl_alerts)
        vl.addWidget(alert_box)

        # Pied
        foot = QHBoxLayout()
        foot.addStretch()
        btn_exp = QPushButton("📊 Exporter Excel")
        btn_exp.setStyleSheet(_btn_style(COLORS.get("success", "#10B981"), "#FFFFFF"))
        btn_exp.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_exp.clicked.connect(self._export_excel)
        foot.addWidget(btn_exp)

        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

    @staticmethod
    def _fmt(v: float) -> str:
        return f"{v:,.3f} D".replace(",", " ")

    def _refresh(self):
        self.annee = self._spin_annee.value()
        data = compute_annual_dashboard_data(self.db_manager, self.societe_id, self.annee)
        self._last_data = data
        self._lbl_title.setText(f"<b>📊 Tableau de Bord Annuel — {data['societe_nom']} ({self.annee})</b>")

        ca = data["ca_total"]
        ca_n1 = data["ca_n1_total"]
        self._v_ca.setText(self._fmt(ca))
        if ca_n1 > 0.001:
            evo = ((ca - ca_n1) / ca_n1) * 100.0
            self._s_ca.setText(f"vs {self.annee - 1} : {evo:+.1f}%")
        else:
            self._s_ca.setText(f"Exercice {self.annee}")

        self._v_ach.setText(self._fmt(data["achats_total"]))
        self._s_ach.setText("Hors N-1 et immo/équip.")

        marge = data["marge_total"]
        self._v_marge.setText(self._fmt(marge))
        pct_m = (marge / ca * 100.0) if ca > 0.001 else 0.0
        self._s_marge.setText(f"Taux : {pct_m:.1f}% du CA")

        self._v_tva.setText(self._fmt(data["tva_nette_total"]))
        self._s_tva.setText("Cumul annuel")

        self._v_rs.setText(self._fmt(data["rs_total"]))
        self._s_rs.setText("Retenues déclarées")

        self._chart.set_data(data["monthly"])
        self._lbl_alerts.setText("\n".join(data["alerts"]))

    def _export_excel(self):
        data = self._last_data
        if not data:
            return
        filepath, _ = QFileDialog.getSaveFileName(
            self, "Exporter le tableau de bord annuel",
            f"Dashboard_Annuel_{self.annee}.xlsx", "Fichier Excel (*.xlsx)"
        )
        if not filepath:
            return
        if not filepath.lower().endswith(".xlsx"):
            filepath += ".xlsx"
        try:
            import openpyxl
            from openpyxl.styles import Font, PatternFill
            wb = openpyxl.Workbook()
            ws = wb.active
            assert ws is not None
            ws.title = f"Dashboard {self.annee}"
            ws.append([f"Tableau de Bord Annuel — {data['societe_nom']} — {self.annee}"])
            ws["A1"].font = Font(bold=True, size=12, color="1E3A8A")
            ws.append([])
            ws.append(["Mois", "CA Ventes HT (D)", "Achats HT (D)", "Marge Brute (D)"])
            fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
            for c in range(1, 5):
                ws.cell(3, c).fill = fill
                ws.cell(3, c).font = Font(bold=True, color="FFFFFF")
            for r in data["monthly"]:
                ws.append([MOIS_NOMS.get(r["mois"], str(r["mois"])), round(r["ventes"], 3), round(r["achats"], 3), round(r["marge"], 3)])
            ws.append(["TOTAL", round(data["ca_total"], 3), round(data["achats_total"], 3), round(data["marge_total"], 3)])
            for c in range(1, 5):
                ws.cell(ws.max_row, c).font = Font(bold=True)
            wb.save(filepath)
            styled_info(self, "Export réussi", f"✅ Tableau de bord exporté :\n\n{filepath}")
        except Exception as e:
            logger.error(f"Export dashboard annuel: {e}", exc_info=True)
            styled_critical(self, "Erreur d'export", f"Impossible d'exporter :\n{e}")
