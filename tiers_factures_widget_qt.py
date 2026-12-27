# -*- coding: utf-8 -*-
# tiers_factures_widget_qt.py
"""
Widget et Dialogue affichant la liste des factures associées à un tiers avec filtres (Remarque 10).
Accessible depuis la fiche tiers (onglet) ou depuis le fichier des tiers.
"""

from __future__ import annotations
import logging
from typing import Optional, Any, List, Dict
from datetime import date as _date, datetime, datetime as _datetime

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QComboBox, QLineEdit, QDateEdit, QDoubleSpinBox,
    QHeaderView, QAbstractItemView, QFrame, QSizePolicy, QDialog, QStackedWidget,
)
from PySide6.QtCore import Qt, Slot, QDate
from PySide6.QtGui import QColor, QFont

from base_dialog_qt import BaseDialogQt
from theme_qt import COLORS, apply_table_theme
from msgbox_qt import styled_critical, styled_info, styled_question, styled_warning
from models import FactureAchat, FactureVente, Tiers, Societe, DeclarationMensuelle, RetenueDetail

logger = logging.getLogger(__name__)


def _parse_date_sort(val) -> tuple[int, int, int]:
    """Convertit une date (`date`, `datetime`, `'dd/MM/yyyy'`, `'dd-MM-yyyy'`,
    `'yyyy-MM-dd'` ou `'yyyy/MM/dd'`) en tuple triable `(Y, M, D)`."""
    if isinstance(val, _datetime):
        return (val.year, val.month, val.day)
    if isinstance(val, _date):
        return (val.year, val.month, val.day)
    s = str(val or "").strip()
    if len(s) >= 10:
        # Format dd/MM/yyyy ou dd-MM-yyyy
        if s[2] in ("/", "-") and s[5] in ("/", "-"):
            try:
                return (int(s[6:10]), int(s[3:5]), int(s[0:2]))
            except ValueError:
                pass
        # Format ISO yyyy-MM-dd ou yyyy/MM/dd
        if s[4] in ("-", "/") and s[7] in ("-", "/"):
            try:
                return (int(s[0:4]), int(s[5:7]), int(s[8:10]))
            except ValueError:
                pass
    return (9999, 12, 31)


def _format_date_fr(val) -> str:
    """Normalise l'affichage d'une date en `dd/MM/yyyy`."""
    y, m, d = _parse_date_sort(val)
    if y == 9999:
        return str(val or "—").strip() or "—"
    return f"{d:02d}/{m:02d}/{y:04d}"


def build_releve_debit_credit(
    filtered_invoices: list[dict],
    unlinked_confirmed_rs: list[dict],
) -> tuple[list[dict], float, float, float, str]:
    """Construit les écritures chronologiques Débit / Crédit / Solde progressif d'un tiers
    (Factures + Règlements + Retenues à la source confirmées sur TEJ).

    Convention comptable (SCE tunisien) :
    - Fournisseur (401) : Facture achat au Crédit, Avoir / Règlement / RS TEJ au Débit.
      Solde = Crédit − Débit (positif = Créditeur / dû au fournisseur).
    - Client (411) : Facture vente au Débit, Avoir / Règlement au Crédit.
      Solde = Débit − Crédit (positif = Débiteur / dû par le client).

    Retourne `(lignes, total_debit, total_credit, solde_final, sens_solde)`.
    """
    entries: list[dict] = []
    seen_rd_ids: set[int] = set()
    rd_factures_map: dict[int, list[str]] = {}
    for it in filtered_invoices:
        rd_id = it.get("retenue_detail_id")
        if rd_id is not None:
            rd_factures_map.setdefault(rd_id, []).append(it.get("numero", "—"))

    grouped_payments: dict[tuple, dict] = {}
    indiv_payments: list[dict] = []

    has_achat = any(it.get("sens") == "Achat" for it in filtered_invoices) or bool(unlinked_confirmed_rs)
    has_vente = any(it.get("sens") == "Vente" for it in filtered_invoices)
    client_only = has_vente and not has_achat

    for it in filtered_invoices:
        sens = it.get("sens", "Achat")
        is_avoir = str(it.get("type", "Normal") or "").strip().lower().startswith("avoir")
        ttc = round(abs(float(it.get("ttc", 0.0) or 0.0)), 3)
        dt_str = it.get("date", "—")
        dt_sort = _parse_date_sort(it.get("date_obj") or dt_str)
        dossier = it.get("dossier", "—")
        num = it.get("numero", "—")

        if sens == "Achat":
            debit = ttc if is_avoir else 0.0
            credit = 0.0 if is_avoir else ttc
            lib = f"Avoir fournisseur N° {num}" if is_avoir else f"Facture d'achat N° {num}"
        else:
            debit = 0.0 if is_avoir else ttc
            credit = ttc if is_avoir else 0.0
            lib = f"Avoir client N° {num}" if is_avoir else f"Facture de vente N° {num}"

        entries.append({
            "kind": "facture",
            "date": dt_str,
            "date_sort": dt_sort,
            "order": 0,
            "dossier": dossier,
            "piece": num,
            "libelle": lib,
            "debit": debit,
            "credit": credit,
        })

        rd_id = it.get("retenue_detail_id")
        if sens == "Achat" and it.get("rs_confirmed") and rd_id is not None and rd_id not in seen_rd_ids:
            seen_rd_ids.add(rd_id)
            rs_m = round(float(it.get("rs_montant") or 0.0), 3)
            if rs_m > 0.0005:
                tej_conf = it.get("tej_conf", "")
                fac_list = rd_factures_map.get(rd_id, [num])
                fac_txt = ", ".join(fac_list[:4]) + ("…" if len(fac_list) > 4 else "")
                dt_rs = it.get("rd_date_paiement") or dt_str
                entries.append({
                    "kind": "rs",
                    "retenue_detail_id": rd_id,
                    "date": _format_date_fr(dt_rs),
                    "date_sort": _parse_date_sort(dt_rs),
                    "order": 1,
                    "dossier": dossier,
                    "piece": tej_conf or it.get("rd_num_cert") or "RS TEJ",
                    "libelle": f"Retenue à la source TEJ ({fac_txt})",
                    "debit": rs_m,
                    "credit": 0.0,
                })

        mp = round(float(it.get("montant_paye", 0.0) or 0.0), 3)
        if mp > 0.0005:
            mp_signed = -mp if is_avoir else mp
            dt_pay_obj = it.get("date_paiement_obj")
            dt_pay_str = _format_date_fr(dt_pay_obj) if dt_pay_obj else _format_date_fr(dt_str)
            mode_p = (it.get("mode_paiement") or "").strip()
            ref_p = (it.get("reference_paiement") or "").strip()
            if ref_p or dt_pay_obj is not None:
                gkey = (sens, it.get("societe_id"), dt_pay_str, mode_p, ref_p)
                if gkey not in grouped_payments:
                    grouped_payments[gkey] = {
                        "sens": sens,
                        "date": dt_pay_str,
                        "date_obj": dt_pay_obj,
                        "date_sort": _parse_date_sort(dt_pay_obj or dt_pay_str),
                        "dossier": dossier,
                        "mode": mode_p,
                        "ref": ref_p,
                        "montant": 0.0,
                        "factures": [],
                        "facture_ids": [],
                    }
                grouped_payments[gkey]["montant"] = round(grouped_payments[gkey]["montant"] + mp_signed, 3)
                grouped_payments[gkey]["factures"].append(num)
                if it.get("id") is not None:
                    grouped_payments[gkey]["facture_ids"].append(int(it["id"]))
            elif not is_avoir:
                indiv_payments.append({
                    "sens": sens,
                    "date": dt_pay_str,
                    "date_obj": dt_pay_obj,
                    "date_sort": _parse_date_sort(dt_pay_obj or dt_pay_str),
                    "dossier": dossier,
                    "mode": mode_p,
                    "ref": "",
                    "montant": mp,
                    "factures": [num],
                    "facture_ids": [int(it["id"])] if it.get("id") is not None else [],
                })

    for pay in list(grouped_payments.values()) + indiv_payments:
        if pay["montant"] <= 0.0005:
            continue
        mode_lbl = pay["mode"] or "Règlement"
        facs = pay["factures"]
        facs_txt = ", ".join(facs[:4]) + ("…" if len(facs) > 4 else "")
        lib = f"{mode_lbl}" + (f" Réf. {pay['ref']}" if pay["ref"] else "") + f" ({facs_txt})"
        is_achat_pay = pay["sens"] == "Achat"
        entries.append({
            "kind": "reglement",
            "sens": pay["sens"],
            "mode": pay["mode"],
            "ref": pay["ref"],
            "date_obj": pay.get("date_obj"),
            "facture_ids": list(pay.get("facture_ids") or []),
            "date": pay["date"],
            "date_sort": pay["date_sort"],
            "order": 2,
            "dossier": pay["dossier"],
            "piece": pay["ref"] or mode_lbl,
            "libelle": lib,
            "debit": pay["montant"] if is_achat_pay else 0.0,
            "credit": 0.0 if is_achat_pay else pay["montant"],
        })

    for u in unlinked_confirmed_rs:
        u_m = round(float(u.get("montant", 0.0) or 0.0), 3)
        if u_m <= 0.0005:
            continue
        dt_u = u.get("date") or "—"
        entries.append({
            "kind": "rs",
            "retenue_detail_id": u.get("retenue_detail_id"),
            "date": _format_date_fr(dt_u),
            "date_sort": _parse_date_sort(dt_u),
            "order": 1,
            "dossier": u.get("dossier") or "—",
            "piece": u.get("tej_conf") or u.get("num_cert") or "RS TEJ",
            "libelle": "Retenue à la source TEJ (non rapprochée)",
            "debit": u_m,
            "credit": 0.0,
        })

    entries.sort(key=lambda e: (e["date_sort"], e["order"], e["piece"]))

    tot_debit = 0.0
    tot_credit = 0.0
    solde = 0.0
    for e in entries:
        tot_debit = round(tot_debit + e["debit"], 3)
        tot_credit = round(tot_credit + e["credit"], 3)
        if client_only:
            solde = round(solde + e["debit"] - e["credit"], 3)
        else:
            solde = round(solde + e["credit"] - e["debit"], 3)
        e["solde"] = solde

    if abs(solde) < 0.005:
        sens_solde = "Soldé"
    elif client_only:
        sens_solde = "Débiteur (Client doit)" if solde > 0 else "Créditeur (Avance client)"
    else:
        sens_solde = "Créditeur (Dû au fournisseur)" if solde > 0 else "Débiteur (Avance fournisseur)"

    return entries, tot_debit, tot_credit, solde, sens_solde


class TiersFacturesWidget(QWidget):
    """
    Widget affichant les factures associées à un tiers spécifique, avec filtres.
    """

    def __init__(
        self,
        parent: Optional[QWidget],
        db_manager: Any,
        tiers_id: int,
        tiers_nom: str = "",
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self.tiers_id = tiers_id
        self.tiers_nom = tiers_nom
        self._all_invoices: List[Dict[str, Any]] = []

        self._build_ui()
        self.load_data()

    def _get_session(self):
        session = self.db_manager.get_session()
        if session is None:
            raise RuntimeError("Impossible d'obtenir une session DB")
        return session

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(10, 10, 10, 10)
        vl.setSpacing(8)

        # ── Barre de filtres (incluant sélecteur Vue : Factures / Relevé) ─────
        filter_bar = QHBoxLayout()
        filter_bar.setSpacing(8)

        filter_bar.addWidget(QLabel("Affichage :"))
        self._combo_vue = QComboBox()
        self._combo_vue.addItems(["📄 Factures", "📒 Relevé Débit / Crédit"])
        self._combo_vue.currentIndexChanged.connect(self._on_vue_changed)
        filter_bar.addWidget(self._combo_vue)

        filter_bar.addWidget(QLabel("Sens :"))
        self._combo_sens = QComboBox()
        self._combo_sens.addItems(["Toutes les factures", "Achats (Fournisseur)", "Ventes (Client)"])
        self._combo_sens.currentIndexChanged.connect(self._apply_filters)
        filter_bar.addWidget(self._combo_sens)

        filter_bar.addWidget(QLabel("Dossier :"))
        self._combo_soc = QComboBox()
        self._combo_soc.addItem("Tous les dossiers", None)
        try:
            from compat_bridge import get_current_user
            from permissions_manager import filter_accessible_societes
            with self._get_session() as session:
                socs = session.query(Societe).order_by(Societe.raison_sociale).all()
                socs = filter_accessible_societes(get_current_user(), socs)
                for s in socs:
                    self._combo_soc.addItem(f"📁 {s.raison_sociale}", s.id)
        except Exception as e:
            logger.debug(f"TiersFacturesWidget combo soc: {e}")
        self._combo_soc.currentIndexChanged.connect(self._apply_filters)
        filter_bar.addWidget(self._combo_soc)

        filter_bar.addWidget(QLabel("Recherche :"))
        self._txt_search = QLineEdit()
        self._txt_search.setPlaceholderText("N° facture...")
        self._txt_search.textChanged.connect(self._apply_filters)
        filter_bar.addWidget(self._txt_search, stretch=1)

        self._btn_refresh = QPushButton("🔄 Actualiser")
        self._btn_refresh.clicked.connect(self.load_data)
        filter_bar.addWidget(self._btn_refresh)

        vl.addLayout(filter_bar)

        # ── Pile de vues : 0 = Factures | 1 = Relevé Débit / Crédit ──────────
        self._view_stack = QStackedWidget()

        # 1. Tableau des factures
        cols = [
            "Dossier", "Sens", "N° Facture", "Date",
            "Type", "Total HT (D)", "Total TVA (D)", "Total TTC (D)", "Période", "Retenue RS"
        ]
        self._table = QTableWidget()
        self._table.setColumnCount(len(cols))
        self._table.setHorizontalHeaderLabels(cols)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._table.verticalHeader().setVisible(False)
        self._table.doubleClicked.connect(self._open_selected_facture)
        self._table.itemSelectionChanged.connect(self._update_btn_state)
        apply_table_theme(self._table)

        h = self._table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(8, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(9, QHeaderView.ResizeMode.ResizeToContents)

        self._view_stack.addWidget(self._table)

        # 2. Tableau Relevé Débit / Crédit (Factures, Règlements & Retenues à la source)
        rel_cols = ["Date", "Dossier", "Pièce / Réf.", "Libellé", "Débit (D)", "Crédit (D)", "Solde (D)"]
        self._releve_table = QTableWidget()
        self._releve_table.setColumnCount(len(rel_cols))
        self._releve_table.setHorizontalHeaderLabels(rel_cols)
        self._releve_table.setAlternatingRowColors(True)
        self._releve_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._releve_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._releve_table.verticalHeader().setVisible(False)
        self._releve_table.doubleClicked.connect(self._on_releve_double_clicked)
        self._releve_table.setToolTip(
            "Double-cliquez sur une ligne Règlement pour modifier/supprimer, "
            "ou sur une ligne RS pour ouvrir l'affectation."
        )
        apply_table_theme(self._releve_table)

        hr = self._releve_table.horizontalHeader()
        hr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        hr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        hr.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)

        self._view_stack.addWidget(self._releve_table)
        vl.addWidget(self._view_stack, stretch=1)

        # ── Barre de résumé / totaux (sur 2 lignes, pleine largeur) ─────────
        tot_box = QVBoxLayout()
        tot_box.setContentsMargins(0, 2, 0, 2)
        tot_box.setSpacing(2)
        self._lbl_totals = QLabel("0 facture(s)   |   Total HT : 0.000 D   |   Total TVA : 0.000 D   |   Total TTC : 0.000 D")
        self._lbl_totals.setStyleSheet(f"font-weight:600; color:{COLORS['text_primary']};")
        self._lbl_totals_l2 = QLabel("Payé : 0.000 D   |   Solde : 0.000 D")
        self._lbl_totals_l2.setStyleSheet(f"font-weight:700; color:{COLORS.get('primary', '#2563EB')};")
        tot_box.addWidget(self._lbl_totals)
        tot_box.addWidget(self._lbl_totals_l2)
        vl.addLayout(tot_box)

        # ── Barre d'actions (alignée à droite sous les totaux) ───────────────
        stat_bar = QHBoxLayout()
        stat_bar.setSpacing(8)
        stat_bar.addStretch()

        self._btn_print = QPushButton("🖨️ Imprimer")
        self._btn_print.setToolTip("Aperçu avant impression de l'onglet affiché (Factures ou Relevé Débit / Crédit)")
        self._btn_print.setEnabled(False)
        self._btn_print.clicked.connect(self._print_current_view)
        stat_bar.addWidget(self._btn_print)

        self._btn_affecter_rs = QPushButton("🔗 Affecter RS")
        self._btn_affecter_rs.setToolTip(
            "Affecter une retenue à la source à 1 ou plusieurs factures d'achat avec vérification du montant"
        )
        self._btn_affecter_rs.setEnabled(False)
        self._btn_affecter_rs.clicked.connect(lambda: self._open_affectation_rs())
        stat_bar.addWidget(self._btn_affecter_rs)

        self._btn_regl_groupe = QPushButton("💳 Règlement groupé")
        self._btn_regl_groupe.setToolTip(
            "Régler plusieurs factures en une seule opération avec une référence commune (chèque, virement…)"
        )
        self._btn_regl_groupe.setEnabled(False)
        self._btn_regl_groupe.clicked.connect(self._open_reglement_groupe)
        stat_bar.addWidget(self._btn_regl_groupe)

        self._btn_print_pay = QPushButton("🖨️ Imprimer paiement")
        self._btn_print_pay.setToolTip("Imprimer un Chèque, Traite ou Ordre de Virement pour ce dossier")
        self._btn_print_pay.clicked.connect(self._open_print_payment)
        stat_bar.addWidget(self._btn_print_pay)

        self._btn_open = QPushButton("✏️ Ouvrir la facture")
        self._btn_open.setEnabled(False)
        self._btn_open.clicked.connect(self._open_selected_facture)
        stat_bar.addWidget(self._btn_open)

        vl.addLayout(stat_bar)

    def set_tiers_id(self, tiers_id: int, tiers_nom: str = ""):
        self.tiers_id = tiers_id
        self.tiers_nom = tiers_nom
        self.load_data()

    def load_data(self):
        """Récupère toutes les factures liées à ce tiers (achats & ventes) ainsi que
        les certificats RS confirmés sur TEJ (même non encore rapprochés à une facture)."""
        if not self.tiers_id:
            self._all_invoices = []
            self._unlinked_confirmed_rs = []
            self._apply_filters()
            return

        self._all_invoices.clear()
        self._unlinked_confirmed_rs = []
        try:
            from compat_bridge import get_current_user
            from permissions_manager import can_access_societe
            _cur_user = get_current_user()
            with self._get_session() as session:
                soc_dict = {s.id: s.raison_sociale for s in session.query(Societe).all()}
                tiers_obj = session.query(Tiers).filter_by(id=self.tiers_id).first()

                # Factures d'achat
                achats = session.query(
                    FactureAchat, DeclarationMensuelle.mois, DeclarationMensuelle.annee
                ).outerjoin(
                    DeclarationMensuelle, FactureAchat.declaration_id == DeclarationMensuelle.id
                ).filter(
                    FactureAchat.fournisseur_tiers_id == self.tiers_id
                ).all()

                from models import TejSubmissionLog
                confirmed_tej_decls: dict[int, str] = {}
                try:
                    for log in session.query(TejSubmissionLog).all():
                        st = (getattr(log, "statut", "") or "").strip()
                        cn = (getattr(log, "confirmation_num", "") or "").strip()
                        if st in ("Déposé sur TEJ", "Confirmé") and cn and log.declaration_id:
                            confirmed_tej_decls[log.declaration_id] = cn
                except Exception:
                    pass

                # Compter le nombre de factures liées à chaque certificat RetenueDetail
                rd_ids = {fa.retenue_detail_id for fa, _, _ in achats if fa.retenue_detail_id}
                rd_map: dict[int, Any] = {}
                rd_counts: dict[int, int] = {}
                if rd_ids:
                    for rd_obj in session.query(RetenueDetail).filter(RetenueDetail.id.in_(rd_ids)).all():
                        rd_map[rd_obj.id] = rd_obj
                    for rd_id_val in rd_ids:
                        rd_counts[rd_id_val] = session.query(FactureAchat).filter_by(retenue_detail_id=rd_id_val).count()

                for fa, mois, annee in achats:
                    if not can_access_societe(_cur_user, fa.societe_id):
                        continue
                    # Récupérer le détail de retenue associé à la facture (ignorer les certificats Annulés)
                    rd_raw = rd_map.get(fa.retenue_detail_id) if fa.retenue_detail_id else None
                    rd = None if (rd_raw is not None and (getattr(rd_raw, "statut_tej", "Actif") or "Actif") == "Annulé") else rd_raw
                    rs_taux = float(rd.taux_retenue or 0.0) if rd else None
                    rs_montant = float(rd.montant_retenue or 0.0) if rd else None
                    rs_decl_id = (rd.declaration_id or fa.declaration_id) if rd else None
                    rd_ref_tej = (getattr(rd, "ref_tej", None) or "").strip() if rd else ""
                    tej_conf = (confirmed_tej_decls.get(rs_decl_id, "") if rs_decl_id else "") or rd_ref_tej
                    rs_confirmed = bool(rd is not None and tej_conf)
                    self._all_invoices.append({
                        "id": fa.id,
                        "sens": "Achat",
                        "societe_id": fa.societe_id,
                        "dossier": soc_dict.get(fa.societe_id, f"Société #{fa.societe_id}"),
                        "numero": fa.facture_numero or "—",
                        "date": fa.date_facture.strftime("%d/%m/%Y") if fa.date_facture else "—",
                        "date_obj": fa.date_facture,
                        "type": getattr(fa, 'type_facture', 'Normal'),
                        "ht": float(fa.total_ht or 0.0),
                        "tva": float(fa.total_tva or 0.0),
                        "ttc": float(fa.total_ttc or 0.0),
                        "periode": f"{mois:02d}/{annee}" if mois and annee else "—",
                        "declaration_id": fa.declaration_id,
                        "retenue_detail_id": rd.id if rd else None,
                        "rs_taux": rs_taux,
                        "rs_montant": rs_montant,
                        "rs_confirmed": rs_confirmed,
                        "tej_conf": tej_conf,
                        "rd_date_paiement": getattr(rd, 'date_paiement', None) if rd else None,
                        "rd_num_cert": getattr(rd, 'num_cert', None) if rd else None,
                        "rs_grouped_count": rd_counts.get(rd.id, 1) if rd else 0,
                        "montant_paye": float(getattr(fa, 'montant_paye', 0.0) or 0.0),
                        "date_paiement_obj": getattr(fa, 'date_paiement', None),
                        "mode_paiement": getattr(fa, 'mode_paiement', None) or "",
                        "reference_paiement": getattr(fa, 'reference_paiement', None) or "",
                    })

                # Factures de vente
                ventes = session.query(
                    FactureVente, DeclarationMensuelle.mois, DeclarationMensuelle.annee
                ).outerjoin(
                    DeclarationMensuelle, FactureVente.declaration_id == DeclarationMensuelle.id
                ).filter(
                    FactureVente.client_tiers_id == self.tiers_id
                ).all()

                for fv, mois, annee in ventes:
                    if not can_access_societe(_cur_user, fv.societe_id):
                        continue
                    self._all_invoices.append({
                        "id": fv.id,
                        "sens": "Vente",
                        "societe_id": fv.societe_id,
                        "dossier": soc_dict.get(fv.societe_id, f"Société #{fv.societe_id}"),
                        "numero": fv.facture_numero or "—",
                        "date": fv.date_facture.strftime("%d/%m/%Y") if fv.date_facture else "—",
                        "date_obj": fv.date_facture,
                        "type": getattr(fv, 'type_facture', 'Normal'),
                        "ht": float(fv.total_ht or 0.0),
                        "tva": float(fv.total_tva or 0.0),
                        "ttc": float(fv.total_ttc or 0.0),
                        "periode": f"{mois:02d}/{annee}" if mois and annee else "—",
                        "declaration_id": fv.declaration_id,
                        "rs_taux": None,
                        "rs_montant": None,
                        "montant_paye": float(getattr(fv, 'montant_paye', 0.0) or 0.0),
                        "date_paiement_obj": getattr(fv, 'date_paiement', None),
                        "mode_paiement": getattr(fv, 'mode_paiement', None) or "",
                        "reference_paiement": getattr(fv, 'reference_paiement', None) or "",
                    })

                # Certificats RS déposés sur TEJ (avec N° confirmation ou importés depuis TEJ avec ref_tej)
                # appartenant à ce fournisseur mais NON encore rapprochés à une facture d'achat
                if tiers_obj is not None:
                    t_nom = (getattr(tiers_obj, "nom", "") or "").strip().lower()
                    t_if = (getattr(tiers_obj, "identifiant_fiscal", "") or "").strip().upper().replace(" ", "")
                    t_cin = (getattr(tiers_obj, "cin", "") or "").strip().replace(" ", "")
                    from sqlalchemy import or_
                    cand_filters = [
                        RetenueDetail.ref_tej.isnot(None),
                    ]
                    if confirmed_tej_decls:
                        cand_filters.append(RetenueDetail.declaration_id.in_(list(confirmed_tej_decls.keys())))
                    cand_rds = session.query(RetenueDetail).filter(or_(*cand_filters)).all()
                    cand_decl_ids = list({r.declaration_id for r in cand_rds if r.declaration_id})
                    decl_soc_map = {
                        d_id: s_id
                        for d_id, s_id in session.query(
                            DeclarationMensuelle.id, DeclarationMensuelle.societe_id
                        ).filter(DeclarationMensuelle.id.in_(cand_decl_ids)).all()
                    } if cand_decl_ids else {}
                    for rd_u in cand_rds:
                        if rd_u.id in rd_ids:
                            continue  # déjà lié à au moins une facture de ce tiers
                        if getattr(rd_u, "statut_tej", "Actif") == "Annulé":
                            continue
                        u_ref_tej = (getattr(rd_u, "ref_tej", None) or "").strip()
                        u_conf = confirmed_tej_decls.get(rd_u.declaration_id, "") or u_ref_tej
                        if not u_conf:
                            continue
                        u_tid = getattr(rd_u, "tiers_id", None)
                        u_if = (getattr(rd_u, "identifiant_fiscal_beneficiaire", "") or "").strip().upper().replace(" ", "")
                        u_cin = (getattr(rd_u, "cin_beneficiaire", "") or "").strip().replace(" ", "")
                        u_nom = (getattr(rd_u, "nom_beneficiaire", "") or "").strip().lower()
                        matched = (
                            (u_tid is not None and u_tid == self.tiers_id)
                            or (bool(t_if) and bool(u_if) and u_if == t_if)
                            or (bool(t_cin) and bool(u_cin) and u_cin == t_cin)
                            or (bool(t_nom) and bool(u_nom) and u_nom == t_nom)
                        )
                        if matched and float(rd_u.montant_retenue or 0.0) > 0.0:
                            u_sid = decl_soc_map.get(rd_u.declaration_id)
                            if not can_access_societe(_cur_user, u_sid):
                                continue
                            self._unlinked_confirmed_rs.append({
                                "retenue_detail_id": rd_u.id,
                                "societe_id": u_sid,
                                "dossier": soc_dict.get(u_sid, f"Société #{u_sid}") if u_sid else "—",
                                "date": getattr(rd_u, "date_paiement", None) or getattr(rd_u, "date_creation", None) or "—",
                                "num_cert": getattr(rd_u, "num_cert", None) or "",
                                "montant": float(rd_u.montant_retenue or 0.0),
                                "tej_conf": u_conf,
                            })

            self._apply_filters()
        except Exception as e:
            logger.error(f"Erreur chargement factures tiers {self.tiers_id}: {e}", exc_info=True)

    def _apply_filters(self):
        sens_idx = self._combo_sens.currentIndex() # 0: Tous, 1: Achats, 2: Ventes
        soc_id = self._combo_soc.currentData()
        q = self._txt_search.text().strip().lower()

        filtered = []
        for it in self._all_invoices:
            if sens_idx == 1 and it["sens"] != "Achat":
                continue
            if sens_idx == 2 and it["sens"] != "Vente":
                continue
            if soc_id is not None and it["societe_id"] != soc_id:
                continue
            if q and (q not in it["numero"].lower() and q not in it["dossier"].lower()):
                continue
            filtered.append(it)

        self._displayed_items = filtered
        self._table.setRowCount(0)

        tot_ht = 0.0
        tot_tva = 0.0
        tot_ttc = 0.0
        tot_rs = 0.0
        tot_paye = 0.0
        seen_confirmed_rd_ids: set[int] = set()

        for it in filtered:
            row = self._table.rowCount()
            self._table.insertRow(row)

            sens_str = "📉 Achat" if it["sens"] == "Achat" else "📈 Vente"
            is_avoir = str(it.get("type", "")).strip().lower().startswith("avoir")
            sign = -1.0 if is_avoir else 1.0
            ht = float(it["ht"] or 0.0)
            tva = float(it["tva"] or 0.0)
            ttc = float(it["ttc"] or 0.0)
            tot_ht += sign * abs(ht)
            tot_tva += sign * abs(tva)
            tot_ttc += sign * abs(ttc)
            # La RS n'est soustraite du solde fournisseur QU'après dépôt TEJ confirmé
            # (avec N° de confirmation), et un certificat groupé (N factures) n'est
            # compté QU'UNE SEULE FOIS pour son montant déclaré.
            rd_id = it.get("retenue_detail_id")
            if it.get("rs_confirmed") and rd_id is not None and rd_id not in seen_confirmed_rd_ids:
                seen_confirmed_rd_ids.add(rd_id)
                tot_rs += float(it.get("rs_montant") or 0.0)
            tot_paye += float(it.get("montant_paye", 0.0) or 0.0)

            cells = [
                QTableWidgetItem(it["dossier"]),
                QTableWidgetItem(sens_str),
                QTableWidgetItem(it["numero"]),
                QTableWidgetItem(it["date"]),
                QTableWidgetItem(it["type"]),
                QTableWidgetItem(f"{ht:,.3f}".replace(",", " ")),
                QTableWidgetItem(f"{tva:,.3f}".replace(",", " ")),
                QTableWidgetItem(f"{ttc:,.3f}".replace(",", " ")),
                QTableWidgetItem(it["periode"]),
            ]

            # ── Colonne Retenue RS ───────────────────────────────────────
            rs_taux = it.get("rs_taux")
            rs_montant = it.get("rs_montant")
            rs_confirmed = bool(it.get("rs_confirmed"))
            grp_cnt = int(it.get("rs_grouped_count") or 1)
            tej_conf = it.get("tej_conf") or ""
            if rs_taux is not None and rs_montant is not None:
                taux_pct = rs_taux if rs_taux >= 0.5 else rs_taux * 100.0
                grp_tag = f" · groupé ×{grp_cnt}" if grp_cnt > 1 else ""
                if rs_confirmed:
                    rs_str = f"✅ {taux_pct:.2f}% → {rs_montant:,.3f} D ({tej_conf}{grp_tag})".replace(",", " ")
                    rs_item = QTableWidgetItem(rs_str)
                    rs_item.setForeground(QColor(COLORS.get("success", "#16a34a")))
                    rs_item.setToolTip(
                        f"Retenue déclarée et déposée sur TEJ (N° {tej_conf}) — déduite du solde fournisseur"
                        + (f"\nCertificat unique couvrant {grp_cnt} factures (montant déclaré compté une seule fois)." if grp_cnt > 1 else "")
                    )
                else:
                    rs_str = f"⏳ {taux_pct:.2f}% → {rs_montant:,.3f} D (en attente TEJ{grp_tag})".replace(",", " ")
                    rs_item = QTableWidgetItem(rs_str)
                    rs_item.setForeground(QColor(COLORS.get("warning", "#D97706")))
                    rs_item.setToolTip(
                        "Certificat RS lié mais TEJ non encore déposé avec N° de confirmation — "
                        "non soustrait du solde fournisseur."
                    )
            elif it["sens"] == "Achat":
                rs_str = "⬜ Non appliquée"
                rs_item = QTableWidgetItem(rs_str)
                rs_item.setForeground(QColor(COLORS.get("text_secondary", "#64748b")))
            else:
                rs_str = "—"
                rs_item = QTableWidgetItem(rs_str)
                rs_item.setForeground(QColor(COLORS.get("text_secondary", "#64748b")))
            rs_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            cells.append(rs_item)

            cells[1].setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            cells[2].setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            cells[3].setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            cells[4].setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            cells[5].setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            cells[6].setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            cells[7].setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            cells[8].setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            if it["sens"] == "Achat":
                cells[1].setForeground(QColor(COLORS.get('primary', '#2563EB')))
            else:
                cells[1].setForeground(QColor(COLORS['success']))

            if it["type"] == "Avoir":
                cells[4].setForeground(QColor(COLORS.get('danger', '#EF4444')))

            for c, cell in enumerate(cells):
                self._table.setItem(row, c, cell)

        # Ajouter les certificats RS confirmés TEJ non encore rapprochés à une facture
        tot_rs_unlinked = 0.0
        if sens_idx != 2 and not q:
            for u_rs in getattr(self, "_unlinked_confirmed_rs", []):
                if soc_id is not None and u_rs.get("societe_id") != soc_id:
                    continue
                u_rd_id = u_rs.get("retenue_detail_id")
                if u_rd_id is not None and u_rd_id not in seen_confirmed_rd_ids:
                    seen_confirmed_rd_ids.add(u_rd_id)
                    m_u = float(u_rs.get("montant") or 0.0)
                    tot_rs += m_u
                    tot_rs_unlinked += m_u

        solde_impaye = max(0.0, round(tot_ttc - tot_rs - tot_paye, 3))
        if tot_rs > 0.0005:
            if tot_rs_unlinked > 0.0005:
                rs_part = f"RS : {tot_rs:,.3f} D (dont {tot_rs_unlinked:,.3f} D non rapprochée)   |   "
            else:
                rs_part = f"RS : {tot_rs:,.3f} D   |   "
        else:
            rs_part = ""
        self._lbl_totals.setText(
            f"{len(filtered)} facture(s)   |   "
            f"Total HT : {tot_ht:,.3f} D   |   "
            f"Total TVA : {tot_tva:,.3f} D   |   "
            f"Total TTC : {tot_ttc:,.3f} D".replace(",", " ")
        )
        self._lbl_totals_l2.setText(
            f"{rs_part}"
            f"Payé : {tot_paye:,.3f} D   |   "
            f"Solde : {solde_impaye:,.3f} D".replace(",", " ")
        )
        sol_color = "#059669" if solde_impaye < 0.005 else COLORS.get("primary", "#2563EB")
        self._lbl_totals_l2.setStyleSheet(f"font-weight:700; color:{sol_color};")

        unlinked_filtered = [
            u for u in self._unlinked_confirmed_rs
            if sens_idx != 2 and (soc_id is None or u.get("societe_id") == soc_id)
        ]
        self._last_unlinked_filtered = unlinked_filtered
        self._populate_releve_table(filtered, unlinked_filtered)
        self._update_btn_state()

    def _populate_releve_table(self, filtered_invoices: list[dict], unlinked_rs: list[dict]) -> None:
        if not hasattr(self, "_releve_table"):
            return
        entries, tot_debit, tot_credit, solde_final, sens_solde = build_releve_debit_credit(
            filtered_invoices, unlinked_rs
        )
        self._releve_entries = entries
        self._releve_table.setRowCount(0)
        f_bold = QFont()
        f_bold.setBold(True)

        for e in entries:
            row = self._releve_table.rowCount()
            self._releve_table.insertRow(row)
            deb_str = f"{e['debit']:,.3f}".replace(",", " ") if e["debit"] > 0.0005 else ""
            crd_str = f"{e['credit']:,.3f}".replace(",", " ") if e["credit"] > 0.0005 else ""
            sol_str = f"{e['solde']:,.3f}".replace(",", " ")

            cells = [
                QTableWidgetItem(e["date"]),
                QTableWidgetItem(e["dossier"]),
                QTableWidgetItem(e["piece"]),
                QTableWidgetItem(e["libelle"]),
                QTableWidgetItem(deb_str),
                QTableWidgetItem(crd_str),
                QTableWidgetItem(sol_str),
            ]
            for c_idx in (4, 5, 6):
                cells[c_idx].setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            cells[6].setFont(f_bold)

            if e["kind"] == "reglement":
                col_fg = QColor("#059669")
                for c_idx in (2, 3, 4, 5):
                    cells[c_idx].setForeground(col_fg)
            elif e["kind"] == "rs":
                col_fg = QColor("#B45309")
                for c_idx in (2, 3, 4, 5):
                    cells[c_idx].setForeground(col_fg)

            for c_idx, cell in enumerate(cells):
                self._releve_table.setItem(row, c_idx, cell)

        if entries:
            tot_row = self._releve_table.rowCount()
            self._releve_table.insertRow(tot_row)
            tot_cells = [
                QTableWidgetItem(""),
                QTableWidgetItem(""),
                QTableWidgetItem("TOTAL"),
                QTableWidgetItem(f"Solde final : {sens_solde}"),
                QTableWidgetItem(f"{tot_debit:,.3f}".replace(",", " ")),
                QTableWidgetItem(f"{tot_credit:,.3f}".replace(",", " ")),
                QTableWidgetItem(f"{solde_final:,.3f}".replace(",", " ")),
            ]
            bg_tot = QColor(COLORS.get("selected_bg", "#E2E8F0"))
            for c_idx, cell in enumerate(tot_cells):
                cell.setFont(f_bold)
                cell.setBackground(bg_tot)
                if c_idx in (4, 5, 6):
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self._releve_table.setItem(tot_row, c_idx, cell)

    def _on_vue_changed(self, index: int):
        if hasattr(self, "_view_stack"):
            self._view_stack.setCurrentIndex(index)
        self._update_btn_state()

    def _update_btn_state(self):
        is_factures = getattr(self, "_view_stack", None) is None or self._view_stack.currentIndex() == 0
        has_sel = is_factures and self._table.currentRow() >= 0
        self._btn_open.setEnabled(has_sel)
        self._btn_open.setVisible(is_factures)
        has_rows = bool(self._displayed_items) or bool(getattr(self, "_last_unlinked_filtered", []))
        if hasattr(self, "_btn_regl_groupe"):
            self._btn_regl_groupe.setEnabled(bool(self._displayed_items))
        if hasattr(self, "_btn_print"):
            self._btn_print.setEnabled(has_rows)
        if hasattr(self, "_btn_affecter_rs"):
            self._btn_affecter_rs.setEnabled(bool(self.tiers_id))

    def _on_releve_double_clicked(self):
        row = self._releve_table.currentRow()
        entries = getattr(self, "_releve_entries", [])
        if 0 <= row < len(entries):
            e = entries[row]
            if e.get("kind") == "rs":
                self._open_affectation_rs(preselect_rd_id=e.get("retenue_detail_id"))
            elif e.get("kind") == "reglement":
                self._open_edit_reglement_from_releve(e)

    def _open_edit_reglement_from_releve(self, entry: dict) -> None:
        """Ouvre un dialogue permettant de modifier ou supprimer un règlement depuis le Relevé Débit/Crédit."""
        from compat_bridge import require_feature
        if not require_feature("reglements", self, write=True):
            return

        facture_ids = list(entry.get("facture_ids") or [])
        if not facture_ids:
            styled_warning(self, "Règlement", "Aucune facture associée à ce règlement.")
            return

        sens = str(entry.get("sens") or "Achat")
        is_achat = sens.lower().startswith("achat")
        model = FactureAchat if is_achat else FactureVente

        with self._get_session() as session:
            facs_db = (
                session.query(model)
                .filter(model.id.in_(facture_ids))
                .order_by(model.date_facture.asc(), model.id.asc())
                .all()
            )
            facs_info = [
                {
                    "id": int(f.id),
                    "numero": getattr(f, "facture_numero", None) or f"#{f.id}",
                    "type": getattr(f, "type_facture", "Normal") or "Normal",
                    "is_avoir": (getattr(f, "type_facture", "Normal") or "").strip().lower().startswith("avoir"),
                    "ttc": round(abs(float(f.total_ttc or 0.0)), 3),
                    "montant_paye": round(abs(float(getattr(f, "montant_paye", 0.0) or 0.0)), 3),
                    "mode": (getattr(f, "mode_paiement", None) or "").strip(),
                    "date_pay": getattr(f, "date_paiement", None),
                    "ref": (getattr(f, "reference_paiement", None) or "").strip(),
                }
                for f in facs_db
            ]

        if not facs_info:
            styled_warning(self, "Règlement", "Les factures de ce règlement sont introuvables.")
            return

        dlg = QDialog(self)
        dlg.setWindowTitle(f"💳 Modifier / Supprimer le règlement — {self.tiers_nom or 'Tiers'}")
        dlg.resize(640, 400)
        vl = QVBoxLayout(dlg)
        vl.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(8)

        cb_mode = QComboBox()
        modes = ["Espèces", "Chèque", "Virement", "Traite", "Carte"]
        cb_mode.addItems(modes)
        cur_mode = str(entry.get("mode") or facs_info[0]["mode"] or "Espèces").strip()
        idx_m = cb_mode.findText(cur_mode, Qt.MatchFlag.MatchFixedString)
        if idx_m >= 0:
            cb_mode.setCurrentIndex(idx_m)
        elif cur_mode:
            cb_mode.addItem(cur_mode)
            cb_mode.setCurrentText(cur_mode)
        form.addRow("Mode de paiement :", cb_mode)

        dt_edit = QDateEdit()
        dt_edit.setCalendarPopup(True)
        dt_edit.setDisplayFormat("dd/MM/yyyy")
        dt_src = entry.get("date_obj") or facs_info[0]["date_pay"]
        if isinstance(dt_src, (_date, _datetime)):
            dt_edit.setDate(QDate(dt_src.year, dt_src.month, dt_src.day))
        else:
            dt_edit.setDate(QDate.currentDate())
        form.addRow("Date de règlement :", dt_edit)

        ed_ref = QLineEdit(str(entry.get("ref") or facs_info[0]["ref"] or ""))
        ed_ref.setPlaceholderText("N° chèque, référence virement, reçu espèces...")
        form.addRow("Référence :", ed_ref)
        vl.addLayout(form)

        tbl = QTableWidget(len(facs_info), 4)
        tbl.setHorizontalHeaderLabels(["N° Pièce", "Type", "TTC (D)", "Montant réglé (D)"])
        tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        tbl.verticalHeader().setVisible(False)
        tbl.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)

        spins: list[tuple[dict, QDoubleSpinBox]] = []
        for r_i, fi in enumerate(facs_info):
            it_n = QTableWidgetItem(fi["numero"])
            it_n.setFlags(Qt.ItemFlag.ItemIsEnabled)
            tbl.setItem(r_i, 0, it_n)

            it_t = QTableWidgetItem("Avoir" if fi["is_avoir"] else "Facture")
            it_t.setFlags(Qt.ItemFlag.ItemIsEnabled)
            if fi["is_avoir"]:
                it_t.setForeground(QColor("#B91C1C"))
            tbl.setItem(r_i, 1, it_t)

            ttc_txt = f"-{fi['ttc']:,.3f}" if fi["is_avoir"] else f"{fi['ttc']:,.3f}"
            it_ttc = QTableWidgetItem(ttc_txt)
            it_ttc.setFlags(Qt.ItemFlag.ItemIsEnabled)
            it_ttc.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            tbl.setItem(r_i, 2, it_ttc)

            sp = QDoubleSpinBox()
            sp.setDecimals(3)
            sp.setRange(0.0, max(999_999_999.0, fi["ttc"]))
            sp.setValue(fi["montant_paye"])
            sp.setAlignment(Qt.AlignmentFlag.AlignRight)
            sp.wheelEvent = lambda ev: ev.ignore()
            tbl.setCellWidget(r_i, 3, sp)
            spins.append((fi, sp))

        vl.addWidget(tbl, stretch=1)

        action_result = {"action": None}

        btn_row = QHBoxLayout()
        btn_del = QPushButton("🗑️ Supprimer ce règlement")
        btn_del.setStyleSheet(
            "QPushButton { background-color: #DC2626; color: white; font-weight: 600; "
            "padding: 6px 12px; border-radius: 5px; border: none; }"
            "QPushButton:hover { background-color: #B91C1C; }"
        )

        def _do_delete():
            if not styled_question(
                dlg,
                "Supprimer le règlement ?",
                f"Annuler ce règlement sur {len(facs_info)} pièce(s) ?\n"
                "Le montant payé, le mode, la date et la référence de règlement seront remis à zéro.",
            ):
                return
            action_result["action"] = "delete"
            dlg.accept()

        btn_del.clicked.connect(_do_delete)
        btn_row.addWidget(btn_del)
        btn_row.addStretch()

        btn_cancel = QPushButton("Annuler")
        btn_cancel.clicked.connect(dlg.reject)
        btn_row.addWidget(btn_cancel)

        btn_save = QPushButton("💾 Enregistrer")
        btn_save.setStyleSheet(
            "QPushButton { background-color: #059669; color: white; font-weight: 600; "
            "padding: 6px 14px; border-radius: 5px; border: none; }"
            "QPushButton:hover { background-color: #047857; }"
        )

        def _do_save():
            action_result["action"] = "save"
            dlg.accept()

        btn_save.clicked.connect(_do_save)
        btn_row.addWidget(btn_save)
        vl.addLayout(btn_row)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        try:
            with self._get_session() as session:
                if action_result["action"] == "delete":
                    for fi in facs_info:
                        f_obj = session.query(model).filter_by(id=fi["id"]).first()
                        if f_obj is not None:
                            f_obj.montant_paye = 0.0
                            f_obj.mode_paiement = None
                            f_obj.date_paiement = None
                            if hasattr(f_obj, "reference_paiement"):
                                f_obj.reference_paiement = None
                    session.commit()
                    self.load_data()
                    styled_info(self, "Règlement supprimé", f"Le règlement a été annulé sur {len(facs_info)} pièce(s).")
                elif action_result["action"] == "save":
                    new_mode = cb_mode.currentText().strip()
                    qd = dt_edit.date()
                    new_dt = _date(qd.year(), qd.month(), qd.day())
                    new_ref = ed_ref.text().strip()[:100]
                    for fi, sp in spins:
                        f_obj = session.query(model).filter_by(id=fi["id"]).first()
                        if f_obj is not None:
                            val_p = round(float(sp.value()), 3)
                            f_obj.montant_paye = val_p
                            if val_p > 0.0005:
                                f_obj.mode_paiement = new_mode
                                f_obj.date_paiement = new_dt
                                if hasattr(f_obj, "reference_paiement"):
                                    f_obj.reference_paiement = new_ref or None
                            else:
                                f_obj.mode_paiement = None
                                f_obj.date_paiement = None
                                if hasattr(f_obj, "reference_paiement"):
                                    f_obj.reference_paiement = None
                    session.commit()
                    self.load_data()
                    styled_info(self, "Règlement modifié ✅", "Le règlement a été mis à jour.")
        except Exception as e:
            logger.error(f"_open_edit_reglement_from_releve: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible de mettre à jour le règlement :\n{e}")

    def _open_affectation_rs(self, preselect_rd_id: Optional[int] = None):
        if not self.tiers_id:
            return
        try:
            from affectation_rs_tiers_dialog_qt import AffectationRsTiersDialogQt
            dlg = AffectationRsTiersDialogQt(
                self,
                self.db_manager,
                tiers_id=self.tiers_id,
                tiers_nom=self.tiers_nom,
                preselect_rd_id=preselect_rd_id,
                societe_id=self._combo_soc.currentData(),
            )
            dlg.affectation_saved.connect(lambda _a, _d: self.load_data())
            if dlg.exec():
                self.load_data()
        except Exception as e:
            logger.error(f"TiersFacturesWidget._open_affectation_rs: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'ouvrir l'affectation RS :\n{e}")

    def _build_print_html(self) -> str:
        """Construit le document HTML prêt à imprimer pour l'onglet actif (Factures ou Relevé Débit/Crédit)."""
        import html as _html
        is_releve = self._view_stack.currentIndex() == 1
        tiers_esc = _html.escape(self.tiers_nom or "Tiers")
        dossier_txt = _html.escape(self._combo_soc.currentText())
        date_ed = datetime.now().strftime("%d/%m/%Y à %H:%M")
        titre = f"Relevé de compte Débit / Crédit — {tiers_esc}" if is_releve else f"État des factures — {tiers_esc}"

        table = self._releve_table if is_releve else self._table
        headers: list[str] = []
        for c in range(table.columnCount()):
            hdr_it = table.horizontalHeaderItem(c)
            headers.append(_html.escape(hdr_it.text() if hdr_it is not None else ""))
        right_cols = {4, 5, 6} if is_releve else {5, 6, 7}

        rows_html: list[str] = []
        for r in range(table.rowCount()):
            tot_it = table.item(r, 2)
            is_tot = is_releve and (r == table.rowCount() - 1) and (
                (tot_it.text() if tot_it is not None else "") == "TOTAL"
            )
            tr_cls = ' class="total-row"' if is_tot else ""
            tds: list[str] = []
            for c in range(table.columnCount()):
                it = table.item(r, c)
                txt = _html.escape(it.text() if it else "")
                align = ' class="num"' if c in right_cols else ""
                tds.append(f"<td{align}>{txt}</td>")
            rows_html.append(f"<tr{tr_cls}>{''.join(tds)}</tr>")

        l1_esc = _html.escape(self._lbl_totals.text())
        l2_esc = _html.escape(self._lbl_totals_l2.text())
        return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
body {{ font-family: 'Segoe UI', Arial, sans-serif; font-size: 9pt; color: #0F172A; }}
h2 {{ margin: 0 0 4px 0; font-size: 13pt; color: #1E293B; }}
.meta {{ font-size: 8.5pt; color: #475569; margin-bottom: 10px; }}
table {{ width: 100%; border-collapse: collapse; margin-top: 6px; }}
th {{ background: #F1F5F9; color: #0F172A; font-weight: 700; text-align: left; padding: 5px 6px; border: 1px solid #CBD5E1; }}
td {{ padding: 4px 6px; border: 1px solid #E2E8F0; }}
td.num, th.num {{ text-align: right; white-space: nowrap; }}
tr.total-row td {{ background: #E2E8F0; font-weight: 700; border-top: 2px solid #64748B; }}
.summary {{ margin-top: 10px; padding: 8px 10px; background: #F8FAFC; border: 1px solid #CBD5E1; font-size: 9pt; }}
.summary div {{ margin: 2px 0; }}
</style></head><body>
<h2>{titre}</h2>
<div class="meta">Dossier : {dossier_txt} &nbsp;|&nbsp; Édité le {date_ed}</div>
<table>
<thead><tr>{''.join(f'<th{" class=num" if i in right_cols else ""}>{h}</th>' for i, h in enumerate(headers))}</tr></thead>
<tbody>{''.join(rows_html)}</tbody>
</table>
<div class="summary">
<div><b>{l1_esc}</b></div>
<div><b>{l2_esc}</b></div>
</div>
</body></html>"""

    def _print_current_view(self):
        """Ouvre l'aperçu avant impression pour la vue Factures ou le Relevé Débit / Crédit."""
        try:
            from PySide6.QtPrintSupport import QPrinter, QPrintPreviewDialog
            from PySide6.QtGui import QTextDocument, QPageLayout

            html_doc = self._build_print_html()
            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
            printer.setPageOrientation(QPageLayout.Orientation.Landscape)

            def _render(pr):
                doc = QTextDocument()
                doc.setHtml(html_doc)
                doc.print_(pr)

            preview = QPrintPreviewDialog(printer, self)
            preview.setWindowTitle(
                f"Aperçu avant impression — {self.tiers_nom or 'Tiers'}"
            )
            preview.resize(1000, 700)
            preview.paintRequested.connect(_render)
            preview.exec()
        except Exception as e:
            logger.error(f"TiersFacturesWidget._print_current_view: {e}", exc_info=True)
            styled_critical(self, "Erreur impression", f"Impossible de préparer l'impression :\n{e}")

    def _open_reglement_groupe(self):
        """Ouvre le dialogue de règlement groupé sur les factures sélectionnées
        (ou toutes les factures affichées du même sens si aucune n'est sélectionnée)."""
        from compat_bridge import require_feature
        if not require_feature("reglements", self, write=True):
            return
        if not self._displayed_items:
            return
        sel_rows = sorted({idx.row() for idx in self._table.selectionModel().selectedRows()})
        items = (
            [self._displayed_items[r] for r in sel_rows if 0 <= r < len(self._displayed_items)]
            if sel_rows else list(self._displayed_items)
        )
        if not items:
            return
        sens = items[0]["sens"]
        same_sens = [it for it in items if it["sens"] == sens]
        fids = [it["id"] for it in same_sens]
        if not fids:
            return
        try:
            from reglement_groupe_dialog_qt import ReglementGroupeDialogQt
            dlg = ReglementGroupeDialogQt(
                self, self.db_manager, sens=sens, facture_ids=fids, tiers_nom=self.tiers_nom
            )
            if dlg.exec():
                self.load_data()
        except Exception as e:
            logger.error(f"TiersFacturesWidget._open_reglement_groupe: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'ouvrir le règlement groupé : {e}")

    def _open_print_payment(self):
        """Ouvre le module d'impression de paiement sur le dossier courant, pré-rempli depuis la facture sélectionnée."""
        from compat_bridge import QtSignalBridge, require_feature
        if not require_feature("impression_paiement", self):
            return
        from permissions_manager import can_write_feature
        from modules.cheque_printer.ui.cheque_printer_dialog import ChequePrinterDialog, map_mode_to_print_type
        from models import Societe

        item = None
        row = self._table.currentRow()
        if 0 <= row < len(self._displayed_items):
            item = self._displayed_items[row]

        soc = None
        soc_id = (
            (item.get("societe_id") if isinstance(item, dict) else None)
            or getattr(self, "_societe_id", None)
            or getattr(self, "societe_id", None)
        )
        if soc_id is None and self.window() is not None:
            cur_soc = getattr(self.window(), "current_societe", None)
            if cur_soc is not None:
                soc = cur_soc
        if soc is None and soc_id is not None:
            try:
                session = self.db_manager.get_session()
                if session is not None:
                    try:
                        soc = session.query(Societe).filter_by(id=soc_id).first()
                        if soc is not None:
                            session.expunge(soc)
                    finally:
                        session.close()
            except Exception:
                soc = None

        prefill = None
        ptype = None
        if isinstance(item, dict):
            mode_txt = str(item.get("mode_paiement") or "")
            ptype = map_mode_to_print_type(mode_txt)
            montant = float(item.get("montant_paye") or 0.0)
            if montant <= 0:
                montant = float(item.get("reste") or item.get("ttc") or 0.0)
            num = str(item.get("numero") or "").strip()
            d_pay = item.get("date_paiement")
            d_ech = item.get("date_echeance")
            prefill = {
                "type": ptype or "cheque",
                "facture_id": item.get("id"),
                "deja_affecte": float(item.get("montant_paye") or 0.0) > 0.0005,
                "tiers_id": getattr(self, "tiers_id", None) or getattr(self, "_tiers_id", None),
                "tiers_nom": str(item.get("tiers_nom") or getattr(self, "tiers_nom", "") or getattr(self, "_tiers_nom", "") or "").strip(),
                "montant": montant,
                "numero": str(item.get("reference_paiement") or "").strip(),
                "motif": f"Règlement Facture {num}" if num else "",
                "date_emission": d_pay.strftime("%Y-%m-%d") if hasattr(d_pay, "strftime") else str(d_pay or ""),
                "date_echeance": d_ech.strftime("%Y-%m-%d") if hasattr(d_ech, "strftime") else str(d_ech or ""),
            }

        can_w = can_write_feature(QtSignalBridge.current_user, "impression_paiement")
        dlg = ChequePrinterDialog(
            self, self.db_manager, societe=soc,
            initial_tab=ptype or "cheque", prefill=prefill,
            read_only=not can_w, payment_type_filter=ptype,
        )
        dlg.exec()

    def _open_selected_facture(self):
        row = self._table.currentRow()
        if row < 0 or row >= len(self._displayed_items):
            return

        it = self._displayed_items[row]
        try:
            if it["sens"] == "Achat":
                from achat_facture_dialog_qt import AchatFactureDialogQt
                with self._get_session() as session:
                    fac = session.query(FactureAchat).filter_by(id=it["id"]).first()
                    if not fac:
                        return
                    dlg = AchatFactureDialogQt(
                        self, self.db_manager, it["declaration_id"],
                        facture=fac, callback_save=lambda _: self.load_data()
                    )
                    dlg.exec()
            else:
                from vente_facture_dialog_qt import VenteFactureDialogQt
                with self._get_session() as session:
                    fac = session.query(FactureVente).filter_by(id=it["id"]).first()
                    if not fac:
                        return
                    dlg = VenteFactureDialogQt(
                        self, self.db_manager, it["declaration_id"],
                        facture=fac, callback_save=lambda _: self.load_data()
                    )
                    dlg.exec()
        except Exception as e:
            logger.error(f"Erreur ouverture facture: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'ouvrir la facture : {e}")


class TiersFacturesDialogQt(BaseDialogQt):
    """
    Dialogue modal affichant la liste des factures d'un tiers avec navigation par flèches.
    """

    def __init__(
        self,
        parent: Optional[QWidget],
        db_manager: Any,
        tiers_id: Any,
        tiers_nom: str = "",
        all_tiers_ids: Optional[Any] = None,
        current_index: Optional[int] = None,
    ):
        self.tiers_id = tiers_id
        self.tiers_nom = tiers_nom
        self._nav_ids: List[int] = [int(x) for x in all_tiers_ids if x is not None] if all_tiers_ids else []
        self._nav_index: int = current_index if current_index is not None else (-1)
        if self._nav_ids and self.tiers_id in self._nav_ids:
            self._nav_index = self._nav_ids.index(self.tiers_id)
        elif self.tiers_id and not self._nav_ids:
            self._nav_ids = [self.tiers_id]
            self._nav_index = 0

        title = f"📄 Factures associées — {tiers_nom}" if tiers_nom else "📄 Factures du tiers"
        super().__init__(parent, db_manager, title, modal=True)
        self.resize(980, 600)

        root = self._root_layout
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        # ── Barre de Navigation entre Fournisseurs par flèches ──
        if len(self._nav_ids) > 1:
            nav_bar = QHBoxLayout()
            nav_bar.setSpacing(8)

            self._btn_prev = QPushButton("◀ Fournisseur précédent")
            self._btn_prev.setToolTip("Fournisseur précédent (Alt+Gauche ou PageUp)")
            self._btn_prev.setStyleSheet(f"""
                QPushButton {{
                    background-color: {COLORS.get('surface_hover', '#e2e8f0')};
                    color: {COLORS['text_primary']};
                    border: 1px solid {COLORS['border']};
                    border-radius: 5px;
                    padding: 5px 12px;
                    font-weight: 600;
                }}
                QPushButton:hover {{
                    background-color: {COLORS.get('primary_light', '#dbeafe')};
                    border-color: {COLORS['primary']};
                }}
                QPushButton:disabled {{
                    color: {COLORS.get('text_disabled', '#94a3b8')};
                    background-color: {COLORS.get('surface', '#ffffff')};
                    border-color: {COLORS.get('border', '#e2e8f0')};
                }}
            """)
            self._btn_prev.clicked.connect(lambda: self._navigate(-1))

            self._lbl_nav = QLabel(f"📍 {self._nav_index + 1} / {len(self._nav_ids)} : {self.tiers_nom}")
            self._lbl_nav.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._lbl_nav.setStyleSheet(f"""
                QLabel {{
                    background-color: {COLORS.get('surface_alt', '#f1f5f9')};
                    border: 1px solid {COLORS['border']};
                    border-radius: 6px;
                    padding: 5px 14px;
                    font-weight: 600;
                    font-size: 10pt;
                    color: {COLORS['text_primary']};
                }}
            """)

            self._btn_next = QPushButton("Fournisseur suivant ▶")
            self._btn_next.setToolTip("Fournisseur suivant (Alt+Droite ou PageDown)")
            self._btn_next.setStyleSheet(f"""
                QPushButton {{
                    background-color: {COLORS.get('surface_hover', '#e2e8f0')};
                    color: {COLORS['text_primary']};
                    border: 1px solid {COLORS['border']};
                    border-radius: 5px;
                    padding: 5px 12px;
                    font-weight: 600;
                }}
                QPushButton:hover {{
                    background-color: {COLORS.get('primary_light', '#dbeafe')};
                    border-color: {COLORS['primary']};
                }}
                QPushButton:disabled {{
                    color: {COLORS.get('text_disabled', '#94a3b8')};
                    background-color: {COLORS.get('surface', '#ffffff')};
                    border-color: {COLORS.get('border', '#e2e8f0')};
                }}
            """)
            self._btn_next.clicked.connect(lambda: self._navigate(1))

            nav_bar.addWidget(self._btn_prev)
            nav_bar.addWidget(self._lbl_nav, stretch=1)
            nav_bar.addWidget(self._btn_next)
            root.addLayout(nav_bar)
            self._update_nav_state()

        self._widget = TiersFacturesWidget(self, db_manager, tiers_id, tiers_nom)
        root.addWidget(self._widget, stretch=1)

        btn_bar = QHBoxLayout()
        btn_bar.addStretch()
        btn_close = QPushButton("Fermer")
        btn_close.setFixedWidth(100)
        btn_close.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLORS['primary']};
                color: white;
                font-weight: 600;
                border-radius: 6px;
                padding: 6px 16px;
            }}
            QPushButton:hover {{ background-color: {COLORS.get('primary_hover', '#2563EB')}; }}
        """)
        btn_close.clicked.connect(self.accept)
        btn_bar.addWidget(btn_close)
        root.addLayout(btn_bar)

    def _navigate(self, step: int):
        new_idx = self._nav_index + step
        if not self._nav_ids or new_idx < 0 or new_idx >= len(self._nav_ids):
            return
        self._nav_index = new_idx
        self.tiers_id = self._nav_ids[new_idx]
        try:
            with self._get_session() as session:
                t = session.query(Tiers).filter_by(id=self.tiers_id).first()
                if t:
                    self.tiers_nom = t.nom or ""
        except Exception as e:
            logger.debug(f"TiersFacturesDialogQt nav: {e}")
        self._widget.set_tiers_id(self.tiers_id, self.tiers_nom)
        self.setWindowTitle(f"📄 Factures associées — {self.tiers_nom}")
        self._update_nav_state()

    def _update_nav_state(self):
        if hasattr(self, '_lbl_nav'):
            self._lbl_nav.setText(f"📍 {self._nav_index + 1} / {len(self._nav_ids)} : {self.tiers_nom}")
        if hasattr(self, '_btn_prev'):
            self._btn_prev.setEnabled(self._nav_index > 0)
        if hasattr(self, '_btn_next'):
            self._btn_next.setEnabled(self._nav_index < len(self._nav_ids) - 1)

    def keyPressEvent(self, event):
        if hasattr(self, '_nav_ids') and len(self._nav_ids) > 1:
            if event.modifiers() & (Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ControlModifier):
                if event.key() == Qt.Key.Key_Left:
                    self._navigate(-1)
                    event.accept()
                    return
                elif event.key() == Qt.Key.Key_Right:
                    self._navigate(1)
                    event.accept()
                    return
            elif event.key() == Qt.Key.Key_PageUp:
                self._navigate(-1)
                event.accept()
                return
            elif event.key() == Qt.Key.Key_PageDown:
                self._navigate(1)
                event.accept()
                return
        super().keyPressEvent(event)
