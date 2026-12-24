# -*- coding: utf-8 -*-
"""
affectation_rs_tiers_dialog_qt.py
=================================
Dialogue d'affectation (rapprochement) des certificats de Retenue à la Source
(`RetenueDetail`) à une ou plusieurs factures d'achat d'un tiers, depuis le
relevé / historique de la fiche tiers, avec vérification automatique des montants
(base hors timbre et montant RS).
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from base_dialog_qt import BaseDialogQt
from theme_qt import COLORS, apply_table_theme
from utils_math import flt

logger = logging.getLogger(__name__)

# Tolérance de concordance sur le montant RS (50 millimes pour arrondis multi-factures)
RS_MATCH_TOLERANCE = 0.050


# ─────────────────────────────────────────────────────────────────────────────
# Fonctions métier pures (testables indépendamment de l'UI)
# ─────────────────────────────────────────────────────────────────────────────

def verifier_concordance_rs_factures(
    rs_cert_montant: float,
    rs_cert_base: float,
    rs_cert_taux: float,
    factures_selectionnees: list[dict],
) -> dict[str, Any]:
    """Vérifie la concordance entre un certificat RS et 1 ou plusieurs factures cochées.

    La base retenue de chaque facture est `max(0, TTC − timbre)` (le timbre fiscal
    n'entre pas dans l'assiette RS).
    """
    _t_raw = float(rs_cert_taux or 0.0)
    if _t_raw >= 0.4:
        taux_dec = _t_raw / 100.0
    else:
        taux_dec = _t_raw
    if rs_cert_base > 0.0 and rs_cert_montant > 0.0 and 0.4 <= _t_raw <= 1.0:
        if abs(rs_cert_base * _t_raw - rs_cert_montant) < abs(rs_cert_base * (_t_raw / 100.0) - rs_cert_montant):
            taux_dec = _t_raw
    base_facs = flt(sum(float(f.get("base_rs", 0.0) or 0.0) for f in factures_selectionnees))
    ttc_facs = flt(sum(float(f.get("ttc", 0.0) or 0.0) for f in factures_selectionnees))
    rs_calc = flt(base_facs * taux_dec) if taux_dec > 0.0 else 0.0

    rs_cert = flt(rs_cert_montant)
    base_cert = flt(rs_cert_base)
    ecart_rs = flt(rs_calc - rs_cert)
    ecart_base = flt(base_facs - base_cert)

    # Concordance OK si montant RS correspond dans la tolérance (ou base correspond si taux non renseigné)
    if taux_dec > 0.0:
        is_match = abs(ecart_rs) <= RS_MATCH_TOLERANCE
    elif base_cert > 0.001:
        is_match = abs(ecart_base) <= 1.0
    else:
        is_match = False

    return {
        "nb_factures": len(factures_selectionnees),
        "ttc_factures": ttc_facs,
        "base_factures": base_facs,
        "taux_dec": taux_dec,
        "rs_calculee": rs_calc,
        "base_cert": base_cert,
        "rs_cert": rs_cert,
        "ecart_rs": ecart_rs,
        "ecart_base": ecart_base,
        "is_match": is_match,
    }


def charger_certificats_rs_tiers(
    session,
    tiers_id: int,
    societe_id: Optional[int] = None,
) -> list[dict]:
    """Charge tous les certificats `RetenueDetail` rattachés à un fournisseur
    (via `tiers_id`, MF, CIN, nom, ou déjà liés à une de ses `FactureAchat`)."""
    from models import (
        DeclarationMensuelle,
        FactureAchat,
        RetenueDetail,
        TejSubmissionLog,
        Tiers,
    )

    tiers_obj = session.query(Tiers).filter_by(id=tiers_id).first()
    if tiers_obj is None:
        return []

    t_nom = (getattr(tiers_obj, "nom", "") or "").strip().lower()
    t_if = (getattr(tiers_obj, "identifiant_fiscal", "") or "").strip().upper().replace(" ", "")
    t_cin = (getattr(tiers_obj, "cin", "") or "").strip().replace(" ", "")

    # IDs des certificats déjà liés aux factures de ce tiers
    linked_rd_ids = {
        r[0]
        for r in session.query(FactureAchat.retenue_detail_id)
        .filter(
            FactureAchat.fournisseur_tiers_id == tiers_id,
            FactureAchat.retenue_detail_id.isnot(None),
        )
        .all()
        if r[0] is not None
    }

    # Statuts TEJ par déclaration
    confirmed_tej: dict[int, str] = {}
    for log in session.query(TejSubmissionLog).all():
        st = (getattr(log, "statut", "") or "").strip()
        cn = (getattr(log, "confirmation_num", "") or "").strip()
        if st in ("Déposé sur TEJ", "Confirmé") and cn and log.declaration_id:
            confirmed_tej[log.declaration_id] = cn

    decl_map = {
        d.id: (d.mois, d.annee, d.societe_id)
        for d in session.query(DeclarationMensuelle).all()
    }
    from models import Societe
    soc_name_map = {s.id: s.raison_sociale for s in session.query(Societe).all()}

    results: list[dict] = []
    for rd in session.query(RetenueDetail).order_by(RetenueDetail.id.desc()).all():
        if getattr(rd, "statut_tej", "Actif") == "Annulé":
            continue
        u_tid = getattr(rd, "tiers_id", None)
        u_if = (getattr(rd, "identifiant_fiscal_beneficiaire", "") or "").strip().upper().replace(" ", "")
        u_cin = (getattr(rd, "cin_beneficiaire", "") or "").strip().replace(" ", "")
        u_nom = (getattr(rd, "nom_beneficiaire", "") or "").strip().lower()
        matched = (
            rd.id in linked_rd_ids
            or (u_tid is not None and u_tid == tiers_id)
            or (bool(t_if) and bool(u_if) and u_if == t_if)
            or (bool(t_cin) and bool(u_cin) and u_cin == t_cin)
            or (bool(t_nom) and bool(u_nom) and u_nom == t_nom)
        )
        if not matched:
            continue

        nb_facs = session.query(FactureAchat).filter_by(retenue_detail_id=rd.id).count()
        m_a_s = decl_map.get(rd.declaration_id)
        periode = f"{m_a_s[0]:02d}/{m_a_s[1]}" if m_a_s else "—"
        soc_id = m_a_s[2] if m_a_s else None
        if societe_id is not None and soc_id != societe_id:
            continue
        from compat_bridge import get_current_user
        from permissions_manager import can_access_societe
        if not can_access_societe(get_current_user(), soc_id):
            continue
        tej_conf = confirmed_tej.get(rd.declaration_id, "") or (getattr(rd, "ref_tej", None) or "").strip()
        taux_raw = float(getattr(rd, "taux_retenue", 0.0) or 0.0)
        taux_dec = (taux_raw / 100.0) if taux_raw >= 0.4 else taux_raw
        _b_rd = float(getattr(rd, "base_retenue", 0.0) or 0.0)
        _m_rd = float(getattr(rd, "montant_retenue", 0.0) or 0.0)
        if _b_rd > 0.0 and _m_rd > 0.0 and 0.4 <= taux_raw <= 1.0:
            if abs(_b_rd * taux_raw - _m_rd) < abs(_b_rd * (taux_raw / 100.0) - _m_rd):
                taux_dec = taux_raw

        results.append({
            "id": rd.id,
            "declaration_id": rd.declaration_id,
            "societe_id": soc_id,
            "dossier": soc_name_map.get(soc_id, f"Société #{soc_id}") if soc_id else "—",
            "periode": periode,
            "num_cert": getattr(rd, "num_cert", None) or getattr(rd, "ref_tej", None) or f"RS#{rd.id}",
            "date": getattr(rd, "date_paiement", None) or getattr(rd, "date_creation", None) or "—",
            "base": flt(getattr(rd, "base_retenue", 0.0)),
            "taux_dec": taux_dec,
            "montant": flt(getattr(rd, "montant_retenue", 0.0)),
            "tej_conf": tej_conf,
            "nb_factures_liees": nb_facs,
        })

    # Prioriser les certificats non encore affectés (nb_factures_liees == 0) en haut de la liste
    results.sort(key=lambda x: (0 if x["nb_factures_liees"] == 0 else 1, -x["id"]))
    return results


def appliquer_affectation_rs_factures(
    session,
    retenue_detail_id: int,
    selected_facture_ids: list[int],
    tiers_id: Optional[int] = None,
) -> tuple[int, int]:
    """Affecte un certificat `RetenueDetail` à la liste exacte `selected_facture_ids`
    (supporte 1 retenue pour 1 ou plusieurs factures, et désaffecte les factures
    précédemment liées qui ne sont plus dans `selected_facture_ids`).

    Retourne `(nb_affectees, nb_desaffectees)`.
    """
    from models import DeclarationMensuelle, FactureAchat, RetenueDetail

    rd = session.query(RetenueDetail).filter_by(id=retenue_detail_id).first()
    if rd is None:
        raise ValueError(f"Certificat RS #{retenue_detail_id} introuvable.")

    rd_decl = session.query(DeclarationMensuelle).filter_by(id=rd.declaration_id).first()
    rd_soc_id = rd_decl.societe_id if rd_decl is not None else None

    sel_set = set(selected_facture_ids)
    prev_facs = (
        session.query(FactureAchat)
        .filter(FactureAchat.retenue_detail_id == retenue_detail_id)
        .all()
    )

    nb_desaff = 0
    for fa in prev_facs:
        if fa.id not in sel_set:
            fa.retenue_detail_id = None
            if hasattr(fa, "is_rapproche_tej"):
                fa.is_rapproche_tej = False
            if hasattr(fa, "rapprochement_decl_id"):
                fa.rapprochement_decl_id = None
            nb_desaff += 1

    nb_aff = 0
    if sel_set:
        target_facs = (
            session.query(FactureAchat)
            .filter(FactureAchat.id.in_(list(sel_set)))
            .order_by(FactureAchat.date_facture.asc(), FactureAchat.id.asc())
            .all()
        )
        for fa in target_facs:
            if rd_soc_id is not None and fa.societe_id is not None and fa.societe_id != rd_soc_id:
                raise ValueError(
                    f"La facture {fa.facture_numero or fa.id} appartient à un autre dossier "
                    "que le certificat de retenue à la source."
                )
            fa.retenue_detail_id = rd.id
            if hasattr(fa, "is_rapproche_tej"):
                fa.is_rapproche_tej = True
            if hasattr(fa, "rapprochement_decl_id"):
                fa.rapprochement_decl_id = rd.declaration_id
            nb_aff += 1
        if target_facs:
            rd.facture_achat_id = target_facs[0].id
    else:
        rd.facture_achat_id = None

    if tiers_id is not None and not getattr(rd, "tiers_id", None):
        rd.tiers_id = tiers_id

    return nb_aff, nb_desaff


# ─────────────────────────────────────────────────────────────────────────────
# Dialogue Qt
# ─────────────────────────────────────────────────────────────────────────────

def _aff_btn_style(bg: str, fg: str = "#FFFFFF") -> str:
    hover_bg = QColor(bg).darker(115).name()
    pressed_bg = QColor(bg).darker(128).name()
    return (
        f"QPushButton {{ background-color: {bg}; color: {fg}; border: none; "
        f"border-radius: 6px; padding: 6px 14px; font-weight: 600; min-height: 28px; outline: none; }} "
        f"QPushButton:hover {{ background-color: {hover_bg}; }} "
        f"QPushButton:pressed {{ background-color: {pressed_bg}; }} "
        f"QPushButton:disabled {{ background-color: #CBD5E1; color: #64748B; border: 1px solid #CBD5E1; }}"
    )


class AffectationRsTiersDialogQt(BaseDialogQt):
    """Dialogue permettant d'affecter 1 certificat RS à 1 ou plusieurs factures
    d'un fournisseur, avec vérification automatique de concordance des montants."""

    affectation_saved = Signal(int, int)  # (nb_affectees, nb_desaffectees)

    def __init__(
        self,
        parent: Optional[QWidget],
        db_manager,
        tiers_id: int,
        tiers_nom: str = "",
        preselect_rd_id: Optional[int] = None,
        societe_id: Optional[int] = None,
    ):
        self._tiers_id = tiers_id
        self._tiers_nom = tiers_nom
        self._preselect_rd_id = preselect_rd_id
        self._societe_id = societe_id
        self._certs: list[dict] = []
        self._factures: list[dict] = []
        self._checks: list[QCheckBox] = []
        self._last_verif: dict[str, Any] = {}
        self._has_changes = False

        super().__init__(
            parent,
            db_manager,
            f"Affectation Retenue à la Source — {tiers_nom or 'Fournisseur'}",
            modal=True,
        )
        self.resize(980, 620)
        self._build_ui()
        self._load_data()

    def _build_ui(self) -> None:
        root = self._root_layout
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        hdr = QLabel(
            f"<b>🔗 Affecter une retenue à la source aux factures</b>"
            f" &nbsp;|&nbsp; Fournisseur : <b>{self._tiers_nom or '—'}</b>"
        )
        hdr.setStyleSheet(f"font-size: 11.5pt; color: {COLORS['text_primary']};")
        root.addWidget(hdr)

        # ── 1. Choix du certificat RS ────────────────────────────────────────
        grp_cert = QGroupBox("1. Choisir le certificat de retenue à la source")
        cl = QVBoxLayout(grp_cert)
        cl.setContentsMargins(12, 10, 12, 10)
        cl.setSpacing(6)

        cert_top = QHBoxLayout()
        cert_top.setSpacing(10)
        self._cert_combo = QComboBox()
        self._cert_combo.setMinimumWidth(680)
        self._cert_combo.setMaximumWidth(16777215)
        self._cert_combo.setProperty("_skip_form_optimize", True)
        self._cert_combo.wheelEvent = lambda e: e.ignore()
        self._cert_combo.currentIndexChanged.connect(self._on_cert_changed)
        cert_top.addWidget(self._cert_combo, stretch=1)

        self._chk_show_linked = QCheckBox("Afficher déjà affectées")
        self._chk_show_linked.setChecked(False)
        self._chk_show_linked.toggled.connect(self._populate_cert_combo)
        cert_top.addWidget(self._chk_show_linked)
        cl.addLayout(cert_top)

        self._lbl_cert_info = QLabel("")
        self._lbl_cert_info.setStyleSheet(f"color: {COLORS.get('text_secondary', '#475569')}; font-size: 9.5pt;")
        cl.addWidget(self._lbl_cert_info)
        root.addWidget(grp_cert)

        # ── 2. Factures d'achat du fournisseur ───────────────────────────────
        grp_fac = QGroupBox("2. Cocher la ou les factures couvertes par cette retenue")
        fl = QVBoxLayout(grp_fac)
        fl.setContentsMargins(10, 10, 10, 10)
        fl.setSpacing(6)

        cols = [
            "✓", "Dossier", "N° Facture", "Date",
            "TTC (D)", "Timbre (D)", "Base RS (D)", "RS estimée (D)", "Statut RS"
        ]
        self._table = QTableWidget(0, len(cols))
        self._table.setHorizontalHeaderLabels(cols)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.verticalHeader().setVisible(False)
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
        fl.addWidget(self._table, stretch=1)
        root.addWidget(grp_fac, stretch=1)

        # ── 3. Bandeau de vérification automatique du montant ────────────────
        self._lbl_verif = QLabel("")
        self._lbl_verif.setWordWrap(True)
        self._lbl_verif.setStyleSheet(
            "padding: 8px 12px; border-radius: 6px; font-weight: 600; "
            "background-color: #F1F5F9; color: #334155; border: 1px solid #CBD5E1;"
        )
        root.addWidget(self._lbl_verif)

        # ── Boutons ──────────────────────────────────────────────────────────
        foot = QHBoxLayout()
        foot.addStretch()

        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(_aff_btn_style("#64748B"))
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(self._on_close)
        foot.addWidget(btn_close)

        self._btn_save = QPushButton("💾 Enregistrer l'affectation")
        self._btn_save.setStyleSheet(_aff_btn_style("#059669"))
        self._btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_save.clicked.connect(self._on_save)
        foot.addWidget(self._btn_save)
        root.addLayout(foot)

    @staticmethod
    def _fmt(v: float) -> str:
        return f"{v:,.3f}".replace(",", "\u202f")

    def _load_data(self) -> None:
        with self._get_session() as session:
            self._all_certs = charger_certificats_rs_tiers(
                session, self._tiers_id, societe_id=self._societe_id
            )

        # Si l'utilisateur a double-cliqué un certificat déjà affecté, activer la case pour l'afficher
        if self._preselect_rd_id and any(
            c["id"] == self._preselect_rd_id and c["nb_factures_liees"] > 0
            for c in self._all_certs
        ):
            self._chk_show_linked.blockSignals(True)
            self._chk_show_linked.setChecked(True)
            self._chk_show_linked.blockSignals(False)

        self._populate_cert_combo()

    def _populate_cert_combo(self) -> None:
        show_linked = hasattr(self, "_chk_show_linked") and self._chk_show_linked.isChecked()
        all_certs = getattr(self, "_all_certs", [])
        if show_linked:
            self._certs = list(all_certs)
        else:
            self._certs = [c for c in all_certs if c["nb_factures_liees"] == 0]

        self._cert_combo.blockSignals(True)
        self._cert_combo.clear()
        sel_idx = 0
        for idx, c in enumerate(self._certs):
            tej_tag = f"✅ TEJ {c['tej_conf']}" if c["tej_conf"] else "⏳ Non déposé"
            lien_tag = (
                "Non rapprochée"
                if c["nb_factures_liees"] == 0
                else f"{c['nb_factures_liees']} fact. liée(s)"
            )
            label = (
                f"📁 {c['dossier']}  |  {c['periode']}  |  {c['num_cert']}  |  "
                f"RS : {self._fmt(c['montant'])} D ({c['taux_dec'] * 100:.2f} % sur {self._fmt(c['base'])} D)  |  "
                f"{tej_tag}  |  {lien_tag}"
            )
            self._cert_combo.addItem(label, userData=c["id"])
            if self._preselect_rd_id and c["id"] == self._preselect_rd_id:
                sel_idx = idx
        self._cert_combo.blockSignals(False)

        if not self._certs:
            self._table.setRowCount(0)
            self._factures = []
            self._checks.clear()
            self._btn_save.setEnabled(False)
            if all_certs and not show_linked:
                self._lbl_cert_info.setText(
                    f"✅ Toutes les retenues à la source ({len(all_certs)}) de ce fournisseur sont déjà affectées."
                )
                self._lbl_verif.setText(
                    "✅ Aucune RS en attente d'affectation (cochez « Afficher déjà affectées » pour modifier un lien existant)."
                )
                self._lbl_verif.setStyleSheet(
                    "padding: 8px 12px; border-radius: 6px; font-weight: 600; "
                    "background-color: #ECFDF5; color: #047857; border: 1px solid #6EE7B7;"
                )
            else:
                self._lbl_cert_info.setText("Aucun certificat de retenue à la source trouvé pour ce fournisseur.")
                self._lbl_verif.setText("ℹ️ Créez d'abord une retenue à la source dans une déclaration ou via le règlement groupé.")
            return

        self._btn_save.setEnabled(True)
        self._cert_combo.setCurrentIndex(sel_idx)
        self._on_cert_changed()

    def _current_cert(self) -> Optional[dict]:
        idx = self._cert_combo.currentIndex()
        if 0 <= idx < len(self._certs):
            return self._certs[idx]
        return None

    def _on_cert_changed(self) -> None:
        cert = self._current_cert()
        if cert is None:
            return

        tej_info = f"Confirmé TEJ ({cert['tej_conf']})" if cert["tej_conf"] else "Non encore déposé sur TEJ"
        self._lbl_cert_info.setText(
            f"Dossier : <b>{cert['dossier']}</b> &nbsp;|&nbsp; "
            f"Période : <b>{cert['periode']}</b> &nbsp;|&nbsp; "
            f"Base déclarée : <b>{self._fmt(cert['base'])} D</b> &nbsp;|&nbsp; "
            f"Taux : <b>{cert['taux_dec'] * 100:.2f} %</b> &nbsp;|&nbsp; "
            f"Montant RS : <b>{self._fmt(cert['montant'])} D</b> &nbsp;|&nbsp; {tej_info}"
        )

        # Charger les factures d'achat du fournisseur sur le MÊME dossier uniquement
        from models import FactureAchat, Societe
        from compat_bridge import get_current_user
        from permissions_manager import can_access_societe
        if not can_access_societe(get_current_user(), cert.get("societe_id")):
            self._factures = []
            return
        with self._get_session() as session:
            soc_map = {s.id: s.raison_sociale for s in session.query(Societe).all()}
            q_fac = session.query(FactureAchat).filter(
                FactureAchat.fournisseur_tiers_id == self._tiers_id
            )
            if cert.get("societe_id") is not None:
                q_fac = q_fac.filter(FactureAchat.societe_id == cert["societe_id"])
            facs = q_fac.order_by(FactureAchat.date_facture.asc(), FactureAchat.id.asc()).all()
            self._factures = []
            for fa in facs:
                is_avoir = (getattr(fa, "type_facture", "Normal") or "").strip().lower().startswith("avoir")
                rd_id = getattr(fa, "retenue_detail_id", None)
                if rd_id is not None and rd_id != cert["id"]:
                    continue  # déjà affectée à un autre certificat
                sign = -1.0 if is_avoir else 1.0
                abs_ttc = flt(abs(float(fa.total_ttc or 0.0)))
                abs_timbre = flt(abs(float(getattr(fa, "timbre", 0.0) or 0.0)))
                ttc = flt(sign * abs_ttc)
                timbre = flt(sign * abs_timbre)
                base_rs = flt(sign * max(0.0, abs_ttc - abs_timbre))
                rs_est = flt(base_rs * cert["taux_dec"]) if cert["taux_dec"] > 0 else 0.0
                num_lbl = (fa.facture_numero or f"#{fa.id}") + (" [AVOIR]" if is_avoir else "")
                self._factures.append({
                    "id": fa.id,
                    "dossier": soc_map.get(fa.societe_id, f"Société #{fa.societe_id}"),
                    "numero": num_lbl,
                    "date": fa.date_facture.strftime("%d/%m/%Y") if fa.date_facture else "—",
                    "ttc": ttc,
                    "timbre": timbre,
                    "base_rs": base_rs,
                    "rs_est": rs_est,
                    "is_avoir": is_avoir,
                    "already_linked": (rd_id == cert["id"]),
                })

        self._table.setRowCount(0)
        self._checks.clear()
        for idx, f in enumerate(self._factures):
            self._table.insertRow(idx)

            chk_w = QWidget()
            chk_l = QHBoxLayout(chk_w)
            chk_l.setContentsMargins(0, 0, 0, 0)
            chk_l.setAlignment(Qt.AlignmentFlag.AlignCenter)
            chk = QCheckBox()
            chk.setChecked(f["already_linked"])
            chk.toggled.connect(self._update_verification)
            chk_l.addWidget(chk)
            self._table.setCellWidget(idx, 0, chk_w)
            self._checks.append(chk)

            cells = [
                QTableWidgetItem(f["dossier"]),
                QTableWidgetItem(f["numero"]),
                QTableWidgetItem(f["date"]),
                QTableWidgetItem(self._fmt(f["ttc"])),
                QTableWidgetItem(self._fmt(f["timbre"])),
                QTableWidgetItem(self._fmt(f["base_rs"])),
                QTableWidgetItem(self._fmt(f["rs_est"])),
                QTableWidgetItem("🔗 Déjà liée à ce certificat" if f["already_linked"] else "⬜ Sans RS"),
            ]
            for c_i in (3, 4, 5, 6):
                cells[c_i].setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if f.get("is_avoir"):
                red = QColor("#DC2626")
                for c_i in (1, 3, 5, 6):
                    cells[c_i].setForeground(red)
            if f["already_linked"]:
                cells[7].setForeground(QColor("#059669"))
            for c_i, cell in enumerate(cells, start=1):
                self._table.setItem(idx, c_i, cell)

        self._update_verification()

    def _update_verification(self) -> None:
        cert = self._current_cert()
        if cert is None:
            return
        selected = [
            self._factures[i]
            for i, chk in enumerate(self._checks)
            if chk.isChecked()
        ]
        v = verifier_concordance_rs_factures(
            cert["montant"], cert["base"], cert["taux_dec"], selected
        )
        self._last_verif = v

        if not selected:
            self._lbl_verif.setText(
                f"ℹ️ Aucune facture cochée — Montant du certificat RS à affecter : {self._fmt(cert['montant'])} D "
                f"(Base : {self._fmt(cert['base'])} D)."
            )
            self._lbl_verif.setStyleSheet(
                "padding: 8px 12px; border-radius: 6px; font-weight: 600; "
                "background-color: #F1F5F9; color: #334155; border: 1px solid #CBD5E1;"
            )
            return

        if v["is_match"]:
            self._lbl_verif.setText(
                f"✅ Concordance vérifiée ({v['nb_factures']} facture(s)) : "
                f"Base factures (hors timbre) = {self._fmt(v['base_factures'])} D  |  "
                f"RS calculée = {self._fmt(v['rs_calculee'])} D  ≈  RS certificat = {self._fmt(v['rs_cert'])} D  "
                f"(écart : {v['ecart_rs']:+.3f} D)"
            )
            self._lbl_verif.setStyleSheet(
                "padding: 8px 12px; border-radius: 6px; font-weight: 700; "
                "background-color: #ECFDF5; color: #047857; border: 1px solid #6EE7B7;"
            )
        else:
            self._lbl_verif.setText(
                f"⚠️ Écart de montant ({v['nb_factures']} facture(s)) : "
                f"RS calculée = {self._fmt(v['rs_calculee'])} D  vs  RS certificat = {self._fmt(v['rs_cert'])} D  "
                f"(écart RS : {v['ecart_rs']:+.3f} D  |  Base factures : {self._fmt(v['base_factures'])} D vs {self._fmt(v['base_cert'])} D)"
            )
            self._lbl_verif.setStyleSheet(
                "padding: 8px 12px; border-radius: 6px; font-weight: 700; "
                "background-color: #FFFBEB; color: #B45309; border: 1px solid #FCD34D;"
            )

    def _on_save(self) -> None:
        from compat_bridge import require_write
        if not require_write(self):
            return
        cert = self._current_cert()
        if cert is None:
            return
        selected_ids = [
            self._factures[i]["id"]
            for i, chk in enumerate(self._checks)
            if chk.isChecked()
        ]

        if selected_ids and self._last_verif and not self._last_verif.get("is_match"):
            v = self._last_verif
            ans = QMessageBox.question(
                self,
                "Écart de montant RS",
                f"Le montant RS calculé sur les {v['nb_factures']} facture(s) cochée(s) "
                f"({self._fmt(v['rs_calculee'])} D) diffère du montant du certificat "
                f"({self._fmt(v['rs_cert'])} D — écart : {v['ecart_rs']:+.3f} D).\n\n"
                "Voulez-vous quand même enregistrer cette affectation ?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return

        try:
            with self._get_session() as session:
                nb_aff, nb_desaff = appliquer_affectation_rs_factures(
                    session, cert["id"], selected_ids, tiers_id=self._tiers_id
                )
            self._has_changes = True
            self.affectation_saved.emit(nb_aff, nb_desaff)
            self.show_info(
                f"Affectation enregistrée : {nb_aff} facture(s) liée(s) au certificat {cert['num_cert']}"
                + (f", {nb_desaff} désaffectée(s)." if nb_desaff else ".")
            )
            # Ne pas fermer automatiquement : recharger pour passer au certificat suivant
            self._preselect_rd_id = None
            self._load_data()
        except Exception as e:
            logger.error(f"AffectationRsTiersDialogQt._on_save: {e}", exc_info=True)
            self.show_error(f"Erreur lors de l'affectation de la retenue à la source :\n{e}")

    def _on_close(self) -> None:
        if self._has_changes:
            self.accept()
        else:
            self.reject()
