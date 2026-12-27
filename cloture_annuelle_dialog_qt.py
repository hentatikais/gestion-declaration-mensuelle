# -*- coding: utf-8 -*-
# cloture_annuelle_dialog_qt.py
"""
Check-list de Clôture Annuelle (Fiscale, Sociale & Comptable).
Regroupe sur un seul écran l'état d'avancement complet de l'exercice :
  - 12 déclarations mensuelles (brouillon / validée / payée)
  - Dépôts TEJ mensuels
  - Paie mensuelle & 4 trimestres CNSS
  - Immobilisations & dotations aux amortissements (681) + détection factures immo non enregistrées
  - État de résultat annuel
  - IRPP / IS & Acomptes provisionnels
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any, Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from theme_qt import COLORS, apply_table_theme, auto_fit_dialog, btn_style, make_kpi_card

logger = logging.getLogger(__name__)


def calculer_bilan_cloture_annuelle(
    session: Any,
    societe_id: int,
    annee: int,
) -> dict[str, Any]:
    """Calcule la check-list de clôture annuelle pour `(societe_id, annee)` (pure, testable)."""
    from models import (
        DeclarationIrppIs,
        DeclarationMensuelle,
        EtatResultatAnnuel,
        FactureAchat,
        Immobilisation,
        PaieMensuelle,
        RetenueSource,
        StatutDeclaration,
        TejSubmissionLog,
    )
    from utils_fiscal import active_declarations_for_year
    from utils_math import is_achat_immobilisation
    from immobilisations_dialog_qt import calculer_amortissement_exercice

    active_map = active_declarations_for_year(session, societe_id, annee)
    active_ids = list(active_map.keys())

    decls = (
        session.query(DeclarationMensuelle)
        .filter(DeclarationMensuelle.id.in_(active_ids))
        .all()
        if active_ids
        else []
    )
    nb_decls = len(decls)
    nb_validees = sum(
        1 for d in decls if d.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE)
    )
    nb_payees = sum(1 for d in decls if d.statut == StatutDeclaration.PAYEE)
    tot_fiscal = round(sum(float(d.montant_total or 0.0) for d in decls), 3)

    # TEJ : mois avec RS hors salaires (codes != 1, 2, 3) vs logs confirmés
    rs_mois_requis: set[int] = set()
    if active_ids:
        for rs in session.query(RetenueSource).filter(RetenueSource.declaration_id.in_(active_ids)).all():
            if int(rs.code or 0) not in (1, 2, 3) and float(rs.montant or 0.0) > 0.001:
                m_rs = active_map.get(int(rs.declaration_id))
                if m_rs:
                    rs_mois_requis.add(m_rs)
    tej_mois_ok: set[int] = set()
    for lg in session.query(TejSubmissionLog).filter_by(societe_id=societe_id, annee=annee).all():
        st_lg = (getattr(lg, "statut", "") or "").strip()
        if st_lg in ("Déposé sur TEJ", "Confirmé") or (getattr(lg, "confirmation_num", "") or "").strip():
            if lg.mois:
                tej_mois_ok.add(int(lg.mois))
    nb_tej_manquants = len(rs_mois_requis - tej_mois_ok)

    # Paie & CNSS Trimestrielle
    paies = session.query(PaieMensuelle).filter_by(societe_id=societe_id, annee=annee).all()
    if active_ids:
        paies = [p for p in paies if p.declaration_id is None or int(p.declaration_id) in active_ids]
    mois_paie = {int(p.mois) for p in paies if p.mois}
    mois_paie_clot = {int(p.mois) for p in paies if p.mois and getattr(p, "est_cloturee", False)}
    trims_couverts = {((m - 1) // 3) + 1 for m in mois_paie}

    # Immobilisations & factures immo non inscrites au registre
    immos = session.query(Immobilisation).filter_by(societe_id=societe_id, is_actif=True).all()
    dot_681 = round(sum(calculer_amortissement_exercice(im, annee)["dotation_exercice"] for im in immos), 3)
    linked_fa_ids = {int(im.facture_achat_id) for im in immos if im.facture_achat_id is not None}
    fa_immo_non_inscrites = 0
    if active_ids:
        for fa in session.query(FactureAchat).filter(FactureAchat.declaration_id.in_(active_ids)).all():
            if (getattr(fa, "type_facture", "Normal") or "").strip().lower().startswith("avoir"):
                continue
            if is_achat_immobilisation(getattr(fa, "type_achat", None)):
                if int(fa.id) not in linked_fa_ids:
                    fa_immo_non_inscrites += 1

    # État de résultat & IRPP/IS
    er_obj = session.query(EtatResultatAnnuel).filter_by(societe_id=societe_id, annee=annee).first()
    is_obj = session.query(DeclarationIrppIs).filter_by(societe_id=societe_id, annee=annee).first()

    items: list[dict[str, Any]] = [
        {
            "key": "declarations",
            "domaine": "Déclarations mensuelles (12 mois)",
            "statut": "OK" if nb_payees == 12 else ("WARN" if nb_decls > 0 else "MISS"),
            "detail": f"{nb_decls}/12 créées · {nb_validees}/12 validées · {nb_payees}/12 payées (Total : {tot_fiscal:,.3f} D)".replace(",", " "),
            "action": "declarations",
        },
        {
            "key": "tej",
            "domaine": "Dépôts TEJ (Retenues à la source)",
            "statut": "OK" if nb_tej_manquants == 0 else "WARN",
            "detail": (
                f"Tous les mois avec RS sont déposés ({len(tej_mois_ok)} dépôt(s) confirmé(s))"
                if nb_tej_manquants == 0
                else f"{nb_tej_manquants} mois avec RS non encore confirmé(s) sur TEJ"
            ),
            "action": "tej",
        },
        {
            "key": "paie_cnss",
            "domaine": "Paie mensuelle & CNSS Trimestrielle (T1–T4)",
            "statut": (
                "OK" if (len(mois_paie) == 12 and len(mois_paie_clot) == 12)
                else ("WARN" if mois_paie else "MISS")
            ),
            "detail": f"{len(mois_paie)}/12 mois saisis ({len(mois_paie_clot)} clôturés) · {len(trims_couverts)}/4 trimestres CNSS couverts",
            "action": "cnss",
        },
        {
            "key": "immobilisations",
            "domaine": "Immobilisations & Amortissements (681)",
            "statut": "WARN" if fa_immo_non_inscrites > 0 else "OK",
            "detail": (
                f"{len(immos)} bien(s) actif(s) · Dotations {annee} : {dot_681:,.3f} D"
                + (f" · ⚠️ {fa_immo_non_inscrites} facture(s) immo non inscrite(s)" if fa_immo_non_inscrites else "")
            ).replace(",", " "),
            "action": "immobilisations",
        },
        {
            "key": "etat_resultat",
            "domaine": "État de Résultat Comptable & Fiscal",
            "statut": "OK" if er_obj is not None else "MISS",
            "detail": (
                "Enregistré pour l'exercice " + str(annee)
                + (
                    f" (MAJ : {er_obj.updated_at.strftime('%d/%m/%Y')})"
                    if getattr(er_obj, "updated_at", None) is not None
                    else ""
                )
                if er_obj is not None
                else "Non encore enregistré pour cet exercice"
            ),
            "action": "etat_resultat",
        },
        {
            "key": "irpp_is",
            "domaine": "IRPP / IS & Acomptes Provisionnels",
            "statut": "OK" if is_obj is not None else "MISS",
            "detail": (
                f"Enregistré ({getattr(is_obj, 'regime', 'IS')}) — Impôt dû : {float(getattr(is_obj, 'impot_du_total', 0.0) or 0.0):,.3f} D"
                if is_obj is not None
                else "Non encore enregistré pour cet exercice"
            ).replace(",", " "),
            "action": "irpp_is",
        },
    ]

    nb_ok = sum(1 for it in items if it["statut"] == "OK")
    pct = round((nb_ok / len(items)) * 100.0, 1) if items else 0.0
    return {
        "annee": annee,
        "items": items,
        "nb_ok": nb_ok,
        "nb_total": len(items),
        "pct": pct,
        "tot_fiscal": tot_fiscal,
        "dot_681": dot_681,
        "fa_immo_non_inscrites": fa_immo_non_inscrites,
    }


class ClotureAnnuelleDialogQt(QDialog):
    """Tableau de bord de synthèse et check-list de clôture annuelle."""

    def __init__(
        self,
        parent: Optional[QWidget],
        db_manager: Any,
        societe_id: Optional[int],
        annee: Optional[int] = None,
        action_callbacks: Optional[dict[str, Callable[[], None]]] = None,
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.annee = annee or date.today().year
        self.action_callbacks = action_callbacks or {}

        self.setWindowTitle("✅ Check-list de Clôture Annuelle")
        self.setMinimumSize(860, 520)
        self._build_ui()
        self._load_data()
        auto_fit_dialog(self)

    def _build_ui(self) -> None:
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)
        vl.setSpacing(10)

        top = QHBoxLayout()
        lbl_title = QLabel("✅ Check-list de Clôture Annuelle")
        lbl_title.setStyleSheet(f"font-size: 13pt; font-weight: 700; color: {COLORS['text_primary']};")
        top.addWidget(lbl_title)
        top.addStretch()
        top.addWidget(QLabel("Exercice :"))
        self._spin_annee = QSpinBox()
        self._spin_annee.setRange(2015, 2040)
        self._spin_annee.setValue(self.annee)
        self._spin_annee.valueChanged.connect(self._load_data)
        top.addWidget(self._spin_annee)
        btn_ref = QPushButton("🔄 Actualiser")
        btn_ref.setStyleSheet(btn_style(COLORS["primary"]))
        btn_ref.clicked.connect(self._load_data)
        top.addWidget(btn_ref)
        vl.addLayout(top)

        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        c1, _, self._kpi_pct = make_kpi_card("Avancement clôture", "0 %", "primary", self)
        c2, _, self._kpi_fisc = make_kpi_card("Total déclarations", "0.000 D", "info", self)
        c3, _, self._kpi_amort = make_kpi_card("Amortissements (681)", "0.000 D", "success", self)
        kpi_row.addWidget(c1)
        kpi_row.addWidget(c2)
        kpi_row.addWidget(c3)
        vl.addLayout(kpi_row)

        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(["Statut", "Domaine", "État détaillé", "Action"])
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        apply_table_theme(self._table)
        vl.addWidget(self._table, stretch=1)

        bot = QHBoxLayout()
        bot.addStretch()
        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(btn_style(COLORS["secondary"]))
        btn_close.clicked.connect(self.accept)
        bot.addWidget(btn_close)
        vl.addLayout(bot)

    def _load_data(self) -> None:
        if not self.societe_id or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            res = calculer_bilan_cloture_annuelle(session, self.societe_id, self._spin_annee.value())
        finally:
            session.close()

        self._kpi_pct.setText(f"{res['nb_ok']}/{res['nb_total']} ({res['pct']:.0f} %)")
        self._kpi_fisc.setText(f"{res['tot_fiscal']:,.3f} D".replace(",", " "))
        self._kpi_amort.setText(f"{res['dot_681']:,.3f} D".replace(",", " "))

        self._table.setRowCount(0)
        badge_map = {
            "OK": ("✅ Complet", COLORS["success"]),
            "WARN": ("⚠️ À compléter", COLORS["warning"]),
            "MISS": ("❌ Manquant", COLORS["danger"]),
        }
        for it in res["items"]:
            r = self._table.rowCount()
            self._table.insertRow(r)
            st_lbl, st_col = badge_map.get(it["statut"], ("—", COLORS["text_secondary"]))
            it_st = QTableWidgetItem(st_lbl)
            it_st.setForeground(QColor(st_col))
            f_b = QFont()
            f_b.setBold(True)
            it_st.setFont(f_b)
            self._table.setItem(r, 0, it_st)
            self._table.setItem(r, 1, QTableWidgetItem(it["domaine"]))
            self._table.setItem(r, 2, QTableWidgetItem(it["detail"]))

            cb = self.action_callbacks.get(it["action"])
            if cb is not None:
                b = QPushButton("Ouvrir →")
                b.setStyleSheet(btn_style(COLORS["primary"], padding="3px 10px"))
                b.clicked.connect(lambda _checked=False, fn=cb: self._run_action(fn))
                self._table.setCellWidget(r, 3, b)
            else:
                self._table.setItem(r, 3, QTableWidgetItem("—"))

    def _run_action(self, fn: Callable[[], None]) -> None:
        fn()
        self._load_data()
