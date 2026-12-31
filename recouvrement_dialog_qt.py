#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""
recouvrement_dialog_qt.py — Module Recouvrement & Contentieux (PySide6).
Gère les dossiers de créances impayées et tous les documents/échanges entre :
  • La Société
  • Le Débiteur (Client / Locataire)
  • La Société de recouvrement
  • L'Huissier Notaire
  • Maître (Avocat) & le Tribunal
"""

import json
import logging
import os
import shutil
from datetime import date
from typing import Any, Optional

from PySide6.QtCore import QDate, Qt, QUrl, Slot
from PySide6.QtGui import QColor, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from msgbox_qt import styled_critical, styled_info, styled_question, styled_warning
from recouvrement_pdf_qt import (
    ACTEUR_LABELS,
    INTERVENANT_LABELS,
    STATUT_LABELS,
    TYPE_DOC_LABELS,
    generer_document_recouvrement_pdf,
)
from theme_qt import COLORS, apply_table_theme, auto_fit_dialog, btn_style, make_kpi_card
from ui_components_qt import MoneySpinBox

logger = logging.getLogger(__name__)


def _fmt_dt(val: Any) -> str:
    try:
        v = float(val or 0.0)
    except (ValueError, TypeError):
        v = 0.0
    return f"{v:,.3f} D".replace(",", " ")


def _parse_qdate(iso_str: Optional[str]) -> QDate:
    if iso_str:
        try:
            d = date.fromisoformat(iso_str[:10])
            return QDate(d.year, d.month, d.day)
        except Exception:
            pass
    t = date.today()
    return QDate(t.year, t.month, t.day)


def _qdate_to_iso(qd: QDate) -> str:
    return f"{qd.year():04d}-{qd.month():02d}-{qd.day():02d}"


def charger_factures_impayees_client(session, societe_id: int, tiers_id: Optional[int] = None, client_nom: str = "") -> list[dict[str, Any]]:
    """Retourne les factures de vente impayées (solde > 0.005 DT) d'un client pour pré-remplir un dossier de recouvrement."""
    from models import FactureVente

    q = session.query(FactureVente).filter(FactureVente.societe_id == societe_id)
    if tiers_id is not None:
        q = q.filter(FactureVente.client_tiers_id == tiers_id)
    elif client_nom.strip():
        q = q.filter(FactureVente.client.ilike(f"%{client_nom.strip()}%"))
    else:
        return []

    out: list[dict[str, Any]] = []
    for fv in q.order_by(FactureVente.date_facture).all():
        if (getattr(fv, "type_facture", "Normal") or "").strip().lower().startswith("avoir"):
            continue
        ttc = abs(float(getattr(fv, "total_ttc", 0.0) or 0.0))
        paye = abs(float(getattr(fv, "montant_paye", 0.0) or 0.0))
        reste = round(max(0.0, ttc - paye), 3)
        if reste > 0.005:
            out.append({
                "id": int(fv.id),
                "numero": fv.facture_numero or f"#{fv.id}",
                "date": fv.date_facture.strftime("%d/%m/%Y") if fv.date_facture else "—",
                "ttc": ttc,
                "paye": paye,
                "reste": reste,
            })
    return out


def charger_cheques_impayes_client(
    session, societe_id: int, tiers_id: Optional[int] = None, client_nom: str = ""
) -> list[dict[str, Any]]:
    """Retourne les chèques (CpDocument type='cheque') enregistrés pour ce débiteur/tiers."""
    from models import CpDocument
    from recouvrement_juridique import classify_motif_rejet, normaliser_numero_cheque

    q = session.query(CpDocument).filter(
        CpDocument.type == "cheque",
        (CpDocument.societe_id == societe_id) | (CpDocument.societe_id.is_(None)),
    )
    if tiers_id is not None:
        q = q.filter(CpDocument.tiers_id == tiers_id)
    elif client_nom.strip():
        q = q.filter(CpDocument.tiers_nom_snapshot.ilike(f"%{client_nom.strip()}%"))
    else:
        return []

    out: list[dict[str, Any]] = []
    for doc in q.order_by(CpDocument.date_emission, CpDocument.id).all():
        mnt = round(abs(float(getattr(doc, "montant", 0.0) or 0.0)), 3)
        if mnt <= 0.005:
            continue
        motif_def = "Provision insuffisante"
        cls = classify_motif_rejet(motif_def)
        out.append({
            "cp_doc_id": int(doc.id),
            "numero": normaliser_numero_cheque(getattr(doc, "numero", None) or doc.id),
            "banque": str(getattr(doc, "tiers_banque_beneficiaire_snapshot", None) or ""),
            "rib": str(getattr(doc, "tiers_rib_snapshot", None) or ""),
            "date_emission": str(getattr(doc, "date_emission", None) or ""),
            "date_presentation": str(getattr(doc, "date_echeance", None) or getattr(doc, "date_emission", None) or ""),
            "montant": mnt,
            "motif_rejet": motif_def,
            "categorie_rejet": cls["categorie"],
            "statut_cheque": "IMPAYE",
            "cnp_numero": "",
            "cnp_obtenu": False,
            "arp_ref": "",
        })
    return out


class _ChequesImpayesDialog(QDialog):
    """Éditeur tabulaire des chèques impayés (Loi n° 2024-41, N° 7 chiffres, CNP/Papillon, Préavis BCT 7j, ARP)."""

    def __init__(self, parent, cheques: list[dict[str, Any]]):
        super().__init__(parent)
        self.setWindowTitle("🏦 Chèques Impayés (Loi n° 2024-41 · CNP/ANR · Papillon de rejet · BCT)")
        self.setModal(True)
        self.setMinimumSize(1020, 480)
        self.result_cheques: list[dict[str, Any]] = [dict(c) for c in cheques]
        self._build_ui()
        self._populate()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(8)
        vl.setContentsMargins(12, 12, 12, 12)

        tb = QHBoxLayout()
        btn_add = QPushButton("➕ Ajouter un chèque impayé")
        btn_add.setStyleSheet(btn_style(COLORS["success"]))
        btn_add.clicked.connect(self._add_row)
        btn_del = QPushButton("🗑️ Supprimer la ligne")
        btn_del.setStyleSheet(btn_style(COLORS["danger"]))
        btn_del.clicked.connect(self._del_row)
        tb.addWidget(btn_add)
        tb.addWidget(btn_del)
        tb.addStretch()
        vl.addLayout(tb)

        self._tbl = QTableWidget(0, 10)
        self._tbl.setHorizontalHeaderLabels([
            "N° Chèque (7 ch.)", "Banque", "Date émission", "Date présentation",
            "Montant (DT)", "Motif de rejet", "Type (Auto)", "N° CNP / ANR",
            "CNP obtenu (Oui/Non)", "Réf. ARP / Statut",
        ])
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl)
        vl.addWidget(self._tbl, 1)

        self._lbl_loi = QLabel(
            "ℹ️ N° chèque normalisé automatiquement sur 7 chiffres · Classification auto CNP (410 ter) vs Papillon (410 bis) · "
            "Loi 2024-41 : pénal > 5 000 DT, plafond 30 000 DT post-02/02/2025, préavis BCT 7 j ouvrables."
        )
        self._lbl_loi.setWordWrap(True)
        self._lbl_loi.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 8.5pt;")
        vl.addWidget(self._lbl_loi)

        foot = QHBoxLayout()
        foot.addStretch()
        b_cancel = QPushButton("Annuler")
        b_cancel.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        b_cancel.clicked.connect(self.reject)
        b_ok = QPushButton("💾 Valider les chèques")
        b_ok.setStyleSheet(btn_style(COLORS["primary"]))
        b_ok.clicked.connect(self._on_ok)
        foot.addWidget(b_cancel)
        foot.addWidget(b_ok)
        vl.addLayout(foot)

    def _populate(self):
        self._tbl.setRowCount(0)
        for ch in self.result_cheques:
            self._append_row(ch)

    def _append_row(self, ch: dict[str, Any]):
        from recouvrement_juridique import classify_motif_rejet, normaliser_numero_cheque
        r = self._tbl.rowCount()
        self._tbl.insertRow(r)
        cls = classify_motif_rejet(ch.get("motif_rejet"))
        vals = [
            normaliser_numero_cheque(ch.get("numero")) or str(ch.get("numero") or ""),
            str(ch.get("banque") or ""),
            str(ch.get("date_emission") or date.today().isoformat()),
            str(ch.get("date_presentation") or date.today().isoformat()),
            f"{float(ch.get('montant') or 0.0):.3f}",
            str(ch.get("motif_rejet") or "Provision insuffisante"),
            "Papillon (410 bis)" if cls["est_vice_forme"] else "CNP/ANR (410 ter)",
            str(ch.get("cnp_numero") or ""),
            "Oui" if ch.get("cnp_obtenu") else "Non",
            str(ch.get("arp_ref") or ch.get("statut_cheque") or "IMPAYE"),
        ]
        for c, v in enumerate(vals):
            it = QTableWidgetItem(v)
            if c == 6:
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self._tbl.setItem(r, c, it)

    def _add_row(self):
        self._append_row({
            "numero": f"{self._tbl.rowCount() + 1:07d}",
            "banque": "",
            "date_emission": date.today().isoformat(),
            "date_presentation": date.today().isoformat(),
            "montant": 0.0,
            "motif_rejet": "Provision insuffisante",
            "cnp_numero": "",
            "cnp_obtenu": False,
            "arp_ref": "",
        })

    def _del_row(self):
        r = self._tbl.currentRow()
        if r >= 0:
            self._tbl.removeRow(r)

    def _on_ok(self):
        from recouvrement_juridique import classify_motif_rejet, normaliser_numero_cheque
        out: list[dict[str, Any]] = []
        for r in range(self._tbl.rowCount()):
            def _t(c: int) -> str:
                it = self._tbl.item(r, c)
                return it.text().strip() if it else ""
            raw_m = _t(4).replace(" ", "").replace(",", ".")
            try:
                mnt = round(max(0.0, float(raw_m or 0.0)), 3)
            except ValueError:
                mnt = 0.0
            num_norm = normaliser_numero_cheque(_t(0)) or _t(0)
            if not num_norm and mnt <= 0.0:
                continue
            motif = _t(5) or "Provision insuffisante"
            cls = classify_motif_rejet(motif)
            cnp_num = _t(7)
            cnp_ok = _t(8).lower() in ("oui", "yes", "1", "true", "x") or bool(cnp_num)
            out.append({
                "numero": num_norm,
                "banque": _t(1),
                "date_emission": _t(2),
                "date_presentation": _t(3) or _t(2),
                "montant": mnt,
                "motif_rejet": motif,
                "categorie_rejet": cls["categorie"],
                "cnp_numero": cnp_num,
                "cnp_obtenu": cnp_ok,
                "arp_ref": _t(9) if _t(9) not in ("IMPAYE", "CNP_OBTENU") else "",
                "statut_cheque": "CNP_OBTENU" if cnp_ok else "IMPAYE",
            })
        self.result_cheques = out
        self.accept()


def charger_traites_impayees_client(
    session, societe_id: int, tiers_id: Optional[int] = None, client_nom: str = ""
) -> list[dict[str, Any]]:
    """Retourne les traites (CpDocument type='traite') enregistrées pour ce débiteur/tiers."""
    from models import CpDocument

    q = session.query(CpDocument).filter(
        CpDocument.type == "traite",
        (CpDocument.societe_id == societe_id) | (CpDocument.societe_id.is_(None)),
    )
    if tiers_id is not None:
        q = q.filter(CpDocument.tiers_id == tiers_id)
    elif client_nom.strip():
        q = q.filter(CpDocument.tiers_nom_snapshot.ilike(f"%{client_nom.strip()}%"))
    else:
        return []

    out: list[dict[str, Any]] = []
    for doc in q.order_by(CpDocument.date_echeance, CpDocument.id).all():
        mnt = round(abs(float(getattr(doc, "montant", 0.0) or 0.0)), 3)
        if mnt <= 0.005:
            continue
        out.append({
            "cp_doc_id": int(doc.id),
            "numero": str(getattr(doc, "numero", None) or f"TR-{doc.id}"),
            "date_emission": str(getattr(doc, "date_emission", None) or ""),
            "date_echeance": str(getattr(doc, "date_echeance", None) or ""),
            "montant": mnt,
            "banque": str(getattr(doc, "tiers_banque_beneficiaire_snapshot", None) or ""),
            "rib": str(getattr(doc, "tiers_rib_snapshot", None) or ""),
            "motif_rejet": "Provision insuffisante / Défaut de paiement",
            "avaliste": "",
        })
    return out


class _TraitesImpayeesDialog(QDialog):
    """Éditeur tabulaire des traites / lettres de change impayées rattachées à un dossier."""

    def __init__(self, parent, traites: list[dict[str, Any]]):
        super().__init__(parent)
        self.setWindowTitle("🧾 Traites / Effets de commerce impayés")
        self.setModal(True)
        self.setMinimumSize(820, 420)
        self.result_traites: list[dict[str, Any]] = [dict(t) for t in traites]
        self._build_ui()
        self._populate()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(8)
        vl.setContentsMargins(12, 12, 12, 12)

        tb = QHBoxLayout()
        btn_add = QPushButton("➕ Ajouter une traite impayée")
        btn_add.setStyleSheet(btn_style(COLORS["success"]))
        btn_add.clicked.connect(self._add_row)
        btn_del = QPushButton("🗑️ Supprimer la ligne")
        btn_del.setStyleSheet(btn_style(COLORS["danger"]))
        btn_del.clicked.connect(self._del_row)
        tb.addWidget(btn_add)
        tb.addWidget(btn_del)
        tb.addStretch()
        vl.addLayout(tb)

        self._tbl = QTableWidget(0, 7)
        self._tbl.setHorizontalHeaderLabels([
            "N° Traite", "Date échéance (AAAA-MM-JJ)", "Montant (DT)",
            "Banque / Domiciliation", "RIB", "Motif de rejet bancaire", "Avaliste",
        ])
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl)
        vl.addWidget(self._tbl, 1)

        foot = QHBoxLayout()
        foot.addStretch()
        b_cancel = QPushButton("Annuler")
        b_cancel.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        b_cancel.clicked.connect(self.reject)
        b_ok = QPushButton("💾 Valider les traites")
        b_ok.setStyleSheet(btn_style(COLORS["primary"]))
        b_ok.clicked.connect(self._on_ok)
        foot.addWidget(b_cancel)
        foot.addWidget(b_ok)
        vl.addLayout(foot)

    def _populate(self):
        self._tbl.setRowCount(0)
        for tr in self.result_traites:
            self._append_row(tr)

    def _append_row(self, tr: dict[str, Any]):
        r = self._tbl.rowCount()
        self._tbl.insertRow(r)
        vals = [
            str(tr.get("numero") or ""),
            str(tr.get("date_echeance") or date.today().isoformat()),
            f"{float(tr.get('montant') or 0.0):.3f}",
            str(tr.get("banque") or ""),
            str(tr.get("rib") or ""),
            str(tr.get("motif_rejet") or "Provision insuffisante"),
            str(tr.get("avaliste") or ""),
        ]
        for c, v in enumerate(vals):
            self._tbl.setItem(r, c, QTableWidgetItem(v))

    def _add_row(self):
        self._append_row({
            "numero": f"TR-{self._tbl.rowCount() + 1:03d}",
            "date_echeance": date.today().isoformat(),
            "montant": 0.0,
            "banque": "",
            "rib": "",
            "motif_rejet": "Provision insuffisante",
            "avaliste": "",
        })

    def _del_row(self):
        r = self._tbl.currentRow()
        if r >= 0:
            self._tbl.removeRow(r)

    def _on_ok(self):
        out: list[dict[str, Any]] = []
        for r in range(self._tbl.rowCount()):
            def _t(c: int) -> str:
                it = self._tbl.item(r, c)
                return it.text().strip() if it else ""
            raw_m = _t(2).replace(" ", "").replace(",", ".")
            try:
                mnt = round(max(0.0, float(raw_m or 0.0)), 3)
            except ValueError:
                mnt = 0.0
            if not _t(0) and mnt <= 0.0:
                continue
            out.append({
                "numero": _t(0) or f"TR-{r + 1:03d}",
                "date_echeance": _t(1),
                "montant": mnt,
                "banque": _t(3),
                "rib": _t(4),
                "motif_rejet": _t(5) or "Défaut de paiement",
                "avaliste": _t(6),
            })
        self.result_traites = out
        self.accept()


def generer_reference_dossier(session, societe_id: int, annee: Optional[int] = None) -> str:
    """Génère une référence séquentielle REC-YYYY-NNN pour un nouveau dossier."""
    from models import DossierRecouvrement

    yr = annee or date.today().year
    prefix = f"REC-{yr}-"
    existing = (
        session.query(DossierRecouvrement.reference)
        .filter(
            DossierRecouvrement.societe_id == societe_id,
            DossierRecouvrement.reference.like(f"{prefix}%"),
        )
        .all()
    )
    max_num = 0
    for (ref,) in existing:
        tail = str(ref or "").replace(prefix, "")
        if tail.isdigit():
            max_num = max(max_num, int(tail))
    return f"{prefix}{max_num + 1:03d}"


class _DossierRecouvrementEditDialog(QDialog):
    """Formulaire de création / édition d'un dossier de recouvrement."""

    def __init__(self, parent, db_manager, societe_id: int, dossier: Any = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.dossier = dossier
        self.result_data: Optional[dict[str, Any]] = None
        self._linked_fv_ids: list[int] = []
        self._traites_impayees: list[dict[str, Any]] = []
        self._cheques_impayes: list[dict[str, Any]] = []
        self.setWindowTitle(
            "⚖️ Dossier de Recouvrement" + (" (Modifier)" if dossier else " (Nouveau)")
        )
        self.setModal(True)
        self.setMinimumWidth(760)
        self._build_ui()
        if dossier is not None:
            self._load(dossier)
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(10)
        vl.setContentsMargins(14, 14, 14, 14)

        top_row = QHBoxLayout()
        # ── Colonne gauche : Débiteur & Créance ──
        grp_deb = QGroupBox("👤 Débiteur & Créance")
        fl_deb = QFormLayout(grp_deb)
        fl_deb.setSpacing(6)

        self._ed_ref = QLineEdit()
        self._dt_ouv = QDateEdit()
        self._dt_ouv.setDisplayFormat("dd/MM/yyyy")
        self._dt_ouv.setCalendarPopup(True)
        self._dt_ouv.setDate(_parse_qdate(None))

        self._cb_debiteur = QComboBox()
        self._cb_debiteur.addItem("— Saisie manuelle —", userData=None)
        self._ed_deb_nom = QLineEdit()
        self._ed_deb_mf = QLineEdit()
        self._ed_deb_adr = QLineEdit()
        self._ed_deb_tel = QLineEdit()
        self._ed_deb_mail = QLineEdit()

        self._btn_imp_fv = QPushButton("📥 Factures impayées")
        self._btn_imp_fv.setStyleSheet(btn_style(COLORS["primary"]))
        self._btn_imp_fv.clicked.connect(self._import_unpaid_invoices)
        self._btn_imp_tr = QPushButton("🧾 Charger traites")
        self._btn_imp_tr.setStyleSheet(btn_style(COLORS["warning"]))
        self._btn_imp_tr.clicked.connect(self._import_unpaid_traites)
        self._btn_edit_tr = QPushButton("✍️ Éditer traites…")
        self._btn_edit_tr.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        self._btn_edit_tr.clicked.connect(self._edit_traites)
        row_imp_btns = QHBoxLayout()
        row_imp_btns.addWidget(self._btn_imp_fv)
        row_imp_btns.addWidget(self._btn_imp_tr)
        row_imp_btns.addWidget(self._btn_edit_tr)

        self._btn_imp_ch = QPushButton("🏦 Charger chèques")
        self._btn_imp_ch.setStyleSheet(btn_style(COLORS["info"]))
        self._btn_imp_ch.clicked.connect(self._import_unpaid_cheques)
        self._btn_edit_ch = QPushButton("✍️ Éditer chèques…")
        self._btn_edit_ch.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        self._btn_edit_ch.clicked.connect(self._edit_cheques)
        row_ch_btns = QHBoxLayout()
        row_ch_btns.addWidget(self._btn_imp_ch)
        row_ch_btns.addWidget(self._btn_edit_ch)

        self._lbl_fv_info = QLabel("Aucune facture / traite / chèque lié")
        self._lbl_fv_info.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 8.5pt;")

        fl_deb.addRow("Référence * :", self._ed_ref)
        fl_deb.addRow("Date d'ouverture :", self._dt_ouv)
        fl_deb.addRow("Client (Tiers) :", self._cb_debiteur)
        fl_deb.addRow("Nom / Raison sociale * :", self._ed_deb_nom)
        fl_deb.addRow("MF / CIN :", self._ed_deb_mf)
        fl_deb.addRow("Adresse :", self._ed_deb_adr)
        fl_deb.addRow("Téléphone :", self._ed_deb_tel)
        fl_deb.addRow("Email :", self._ed_deb_mail)
        fl_deb.addRow("", row_imp_btns)
        fl_deb.addRow("", row_ch_btns)
        fl_deb.addRow("Pièces créance :", self._lbl_fv_info)

        # ── Colonne droite : Intervenant (Sté Recouvrement / Huissier / Maître) & Montants ──
        grp_int = QGroupBox("⚖️ Intervenant (Recouvrement / Huissier / Maître) & Montants")
        fl_int = QFormLayout(grp_int)
        fl_int.setSpacing(6)

        self._cb_type_int = QComboBox()
        for code, lbl in INTERVENANT_LABELS.items():
            self._cb_type_int.addItem(lbl, userData=code)

        self._cb_intervenant = QComboBox()
        self._cb_intervenant.addItem("— Saisie manuelle —", userData=None)
        self._ed_int_nom = QLineEdit()
        self._ed_int_qualite = QLineEdit()
        self._ed_int_qualite.setPlaceholderText("Ex: Huissier Notaire, Maître / Avocat à la Cour…")
        self._ed_int_adr = QLineEdit()
        self._ed_int_tel = QLineEdit()
        self._ed_int_mail = QLineEdit()
        self._sp_comm = MoneySpinBox(min_val=0.0, max_val=100.0, decimals=2, suffix=" %")

        self._sp_principal = MoneySpinBox(min_val=0.0, max_val=999_999_999.0, decimals=3, suffix=" D")
        self._sp_interets = MoneySpinBox(min_val=0.0, max_val=999_999_999.0, decimals=3, suffix=" D")
        self._sp_frais = MoneySpinBox(min_val=0.0, max_val=999_999_999.0, decimals=3, suffix=" D")
        self._sp_recouvre = MoneySpinBox(min_val=0.0, max_val=999_999_999.0, decimals=3, suffix=" D")
        self._lbl_reste = QLabel("0,000 D")
        self._lbl_reste.setStyleSheet(f"font-weight: 700; color: {COLORS['danger']}; font-size: 10.5pt;")

        self._cb_statut = QComboBox()
        for code, lbl in STATUT_LABELS.items():
            self._cb_statut.addItem(lbl, userData=code)

        self._dt_ech = QDateEdit()
        self._dt_ech.setDisplayFormat("dd/MM/yyyy")
        self._dt_ech.setCalendarPopup(True)
        self._dt_ech.setDate(_parse_qdate(None))
        self._chk_ech = QCheckBox("Prochaine échéance :")
        row_ech = QHBoxLayout()
        row_ech.addWidget(self._chk_ech)
        row_ech.addWidget(self._dt_ech, 1)

        fl_int.addRow("Type d'intervenant :", self._cb_type_int)
        fl_int.addRow("Intervenant (Tiers) :", self._cb_intervenant)
        fl_int.addRow("Nom / Cabinet :", self._ed_int_nom)
        fl_int.addRow("Qualité :", self._ed_int_qualite)
        fl_int.addRow("Adresse :", self._ed_int_adr)
        fl_int.addRow("Tél / Email :", self._ed_int_tel)
        fl_int.addRow("Email :", self._ed_int_mail)
        fl_int.addRow("Commission (%):", self._sp_comm)
        fl_int.addRow("Principal impayé :", self._sp_principal)
        fl_int.addRow("Intérêts de retard :", self._sp_interets)
        fl_int.addRow("Frais (huissier/actes) :", self._sp_frais)
        fl_int.addRow("Déjà recouvré :", self._sp_recouvre)
        fl_int.addRow("Reste à recouvrer :", self._lbl_reste)
        fl_int.addRow("Statut du dossier :", self._cb_statut)
        fl_int.addRow("", row_ech)

        top_row.addWidget(grp_deb, 1)
        top_row.addWidget(grp_int, 1)
        vl.addLayout(top_row)

        self._ed_notes = QTextEdit()
        self._ed_notes.setMaximumHeight(68)
        self._ed_notes.setPlaceholderText("Observations, références judiciaires, conditions de règlement convenues…")
        vl.addWidget(QLabel("Notes du dossier :"))
        vl.addWidget(self._ed_notes)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("Annuler")
        btn_cancel.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_cancel.clicked.connect(self.reject)
        btn_ok = QPushButton("💾 Enregistrer le dossier")
        btn_ok.setStyleSheet(btn_style(COLORS["success"]))
        btn_ok.clicked.connect(self._on_save)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_ok)
        vl.addLayout(btn_row)

        # Peupler Tiers Clients & Fournisseurs + référence auto
        self._populate_tiers()
        self._cb_debiteur.currentIndexChanged.connect(self._on_debiteur_pick)
        self._cb_intervenant.currentIndexChanged.connect(self._on_intervenant_pick)
        for sp in (self._sp_principal, self._sp_interets, self._sp_frais, self._sp_recouvre):
            sp.valueChanged.connect(self._update_reste)
        self._update_reste()

    def _populate_tiers(self):
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        try:
            from models import Tiers
            if self.dossier is None:
                self._ed_ref.setText(generer_reference_dossier(session, self.societe_id))
            tiers_list = (
                session.query(Tiers)
                .filter((Tiers.societe_id == self.societe_id) | (Tiers.societe_id.is_(None)))
                .order_by(Tiers.nom)
                .all()
            )
            for t in tiers_list:
                payload = {
                    "id": int(t.id),
                    "nom": t.nom or "",
                    "mf": t.identifiant_fiscal or t.cin or "",
                    "adr": t.adresse or "",
                    "tel": t.telephone or "",
                    "mail": t.email or "",
                }
                if getattr(t, "is_client", False) or getattr(t, "type_tiers", None) and str(t.type_tiers.value).upper() == "CLIENT":
                    self._cb_debiteur.addItem(f"{t.nom} ({payload['mf'] or 'Client'})", userData=payload)
                if getattr(t, "is_fournisseur", False) or getattr(t, "type_tiers", None) and str(t.type_tiers.value).upper() == "FOURNISSEUR":
                    self._cb_intervenant.addItem(f"{t.nom} ({payload['mf'] or 'Prestataire'})", userData=payload)
        finally:
            session.close()

    def _on_debiteur_pick(self):
        data = self._cb_debiteur.currentData()
        if not isinstance(data, dict):
            return
        self._ed_deb_nom.setText(data["nom"])
        self._ed_deb_mf.setText(data["mf"])
        self._ed_deb_adr.setText(data["adr"])
        self._ed_deb_tel.setText(data["tel"])
        self._ed_deb_mail.setText(data["mail"])

    def _on_intervenant_pick(self):
        data = self._cb_intervenant.currentData()
        if not isinstance(data, dict):
            return
        self._ed_int_nom.setText(data["nom"])
        self._ed_int_adr.setText(data["adr"])
        self._ed_int_tel.setText(data["tel"])
        self._ed_int_mail.setText(data["mail"])

    def _import_unpaid_invoices(self):
        data = self._cb_debiteur.currentData()
        tid = data["id"] if isinstance(data, dict) else None
        nom = self._ed_deb_nom.text().strip()
        if tid is None and not nom:
            styled_warning(self, "Débiteur requis", "Sélectionnez un client ou saisissez son nom.")
            return
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        try:
            facs = charger_factures_impayees_client(session, self.societe_id, tiers_id=tid, client_nom=nom)
            if not facs:
                styled_info(self, "Aucune facture impayée", "Aucune facture de vente impayée trouvée pour ce client.")
                return
            self._linked_fv_ids = [f["id"] for f in facs]
            tot = round(sum(f["reste"] for f in facs), 3)
            self._sp_principal.setValue(tot)
            self._refresh_linked_info()
        finally:
            session.close()

    def _import_unpaid_traites(self):
        data = self._cb_debiteur.currentData()
        tid = data["id"] if isinstance(data, dict) else None
        nom = self._ed_deb_nom.text().strip()
        if tid is None and not nom:
            styled_warning(self, "Débiteur requis", "Sélectionnez un client ou saisissez son nom.")
            return
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        try:
            trs = charger_traites_impayees_client(session, self.societe_id, tiers_id=tid, client_nom=nom)
            if not trs:
                styled_info(
                    self, "Aucune traite trouvée",
                    "Aucune traite enregistrée pour ce client dans Moyens de paiement.\n"
                    "Vous pouvez les saisir manuellement via « ✍️ Éditer traites… ».",
                )
                return
            self._traites_impayees = trs
            tot_tr = round(sum(float(t["montant"] or 0.0) for t in trs), 3)
            if self._sp_principal.value() <= 0.0:
                self._sp_principal.setValue(tot_tr)
            self._refresh_linked_info()
        finally:
            session.close()

    def _edit_traites(self):
        dlg = _TraitesImpayeesDialog(self, self._traites_impayees)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._traites_impayees = dlg.result_traites
            tot_tr = round(sum(float(t.get("montant") or 0.0) for t in self._traites_impayees), 3)
            if tot_tr > 0.0 and self._sp_principal.value() <= 0.0:
                self._sp_principal.setValue(tot_tr)
            self._refresh_linked_info()

    def _import_unpaid_cheques(self):
        data = self._cb_debiteur.currentData()
        tid = data["id"] if isinstance(data, dict) else None
        nom = self._ed_deb_nom.text().strip()
        if tid is None and not nom:
            styled_warning(self, "Débiteur requis", "Sélectionnez un client ou saisissez son nom.")
            return
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        try:
            chs = charger_cheques_impayes_client(session, self.societe_id, tiers_id=tid, client_nom=nom)
            if not chs:
                styled_info(
                    self, "Aucun chèque trouvé",
                    "Aucun chèque enregistré pour ce client dans Moyens de paiement.\n"
                    "Vous pouvez les saisir manuellement via « ✍️ Éditer chèques… ».",
                )
                return
            self._cheques_impayes = chs
            tot_ch = round(sum(float(c["montant"] or 0.0) for c in chs), 3)
            if self._sp_principal.value() <= 0.0:
                self._sp_principal.setValue(tot_ch)
            self._refresh_linked_info()
        finally:
            session.close()

    def _edit_cheques(self):
        dlg = _ChequesImpayesDialog(self, self._cheques_impayes)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._cheques_impayes = dlg.result_cheques
            tot_ch = round(sum(float(c.get("montant") or 0.0) for c in self._cheques_impayes), 3)
            if tot_ch > 0.0 and self._sp_principal.value() <= 0.0:
                self._sp_principal.setValue(tot_ch)
            self._refresh_linked_info()

    def _refresh_linked_info(self):
        parts = []
        if self._linked_fv_ids:
            parts.append(f"{len(self._linked_fv_ids)} facture(s)")
        if self._traites_impayees:
            tot_tr = round(sum(float(t.get("montant") or 0.0) for t in self._traites_impayees), 3)
            parts.append(f"{len(self._traites_impayees)} traite(s) ({_fmt_dt(tot_tr)})")
        if self._cheques_impayes:
            tot_ch = round(sum(float(c.get("montant") or 0.0) for c in self._cheques_impayes), 3)
            parts.append(f"{len(self._cheques_impayes)} chèque(s) ({_fmt_dt(tot_ch)})")
        self._lbl_fv_info.setText(" · ".join(parts) if parts else "Aucune facture / traite / chèque lié")

    def _update_reste(self):
        tot_du = self._sp_principal.value() + self._sp_interets.value() + self._sp_frais.value()
        rem = float(getattr(self.dossier, "remises_accordees", 0.0) or 0.0) if self.dossier is not None else 0.0
        reste = max(0.0, round(tot_du - self._sp_recouvre.value() - rem, 3))
        self._lbl_reste.setText(_fmt_dt(reste))

    def _load(self, d: Any):
        self._ed_ref.setText(d.reference or "")
        self._dt_ouv.setDate(_parse_qdate(d.date_ouverture))
        self._ed_deb_nom.setText(d.debiteur_nom or "")
        self._ed_deb_mf.setText(d.debiteur_mf or "")
        self._ed_deb_adr.setText(d.debiteur_adresse or "")
        self._ed_deb_tel.setText(d.debiteur_telephone or "")
        self._ed_deb_mail.setText(d.debiteur_email or "")
        if d.debiteur_tiers_id:
            for i in range(self._cb_debiteur.count()):
                td = self._cb_debiteur.itemData(i)
                if isinstance(td, dict) and td["id"] == d.debiteur_tiers_id:
                    self._cb_debiteur.blockSignals(True)
                    self._cb_debiteur.setCurrentIndex(i)
                    self._cb_debiteur.blockSignals(False)
                    break
        idx_ti = self._cb_type_int.findData(d.type_intervenant or "INTERNE")
        if idx_ti >= 0:
            self._cb_type_int.setCurrentIndex(idx_ti)
        if d.intervenant_tiers_id:
            for i in range(self._cb_intervenant.count()):
                td = self._cb_intervenant.itemData(i)
                if isinstance(td, dict) and td["id"] == d.intervenant_tiers_id:
                    self._cb_intervenant.blockSignals(True)
                    self._cb_intervenant.setCurrentIndex(i)
                    self._cb_intervenant.blockSignals(False)
                    break
        self._ed_int_nom.setText(d.intervenant_nom or "")
        self._ed_int_qualite.setText(d.intervenant_qualite or "")
        self._ed_int_adr.setText(d.intervenant_adresse or "")
        self._ed_int_tel.setText(d.intervenant_telephone or "")
        self._ed_int_mail.setText(d.intervenant_email or "")
        self._sp_comm.setValue(float(d.commission_pct or 0.0))
        self._sp_principal.setValue(float(d.montant_principal or 0.0))
        self._sp_interets.setValue(float(d.interets_retard or 0.0))
        self._sp_frais.setValue(float(d.frais_recouvrement or 0.0))
        self._sp_recouvre.setValue(float(d.montant_recouvre or 0.0))
        idx_st = self._cb_statut.findData(d.statut or "AMIABLE")
        if idx_st >= 0:
            self._cb_statut.setCurrentIndex(idx_st)
        if d.date_prochaine_echeance:
            self._chk_ech.setChecked(True)
            self._dt_ech.setDate(_parse_qdate(d.date_prochaine_echeance))
        self._ed_notes.setPlainText(d.notes or "")
        try:
            self._linked_fv_ids = json.loads(d.facture_vente_ids_json or "[]")
        except Exception:
            self._linked_fv_ids = []
        try:
            self._traites_impayees = json.loads(getattr(d, "traites_impayees_json", None) or "[]")
        except Exception:
            self._traites_impayees = []
        try:
            self._cheques_impayes = json.loads(getattr(d, "cheques_impayes_json", None) or "[]")
        except Exception:
            self._cheques_impayes = []
        self._refresh_linked_info()
        self._update_reste()

    def _on_save(self):
        ref = self._ed_ref.text().strip()
        deb_nom = self._ed_deb_nom.text().strip()
        if not ref or not deb_nom:
            styled_warning(self, "Champs obligatoires", "La référence et le nom du débiteur sont obligatoires.")
            return
        deb_data = self._cb_debiteur.currentData()
        int_data = self._cb_intervenant.currentData()
        self.result_data = {
            "reference": ref,
            "date_ouverture": _qdate_to_iso(self._dt_ouv.date()),
            "debiteur_tiers_id": deb_data["id"] if isinstance(deb_data, dict) else None,
            "debiteur_nom": deb_nom,
            "debiteur_mf": self._ed_deb_mf.text().strip() or None,
            "debiteur_adresse": self._ed_deb_adr.text().strip() or None,
            "debiteur_telephone": self._ed_deb_tel.text().strip() or None,
            "debiteur_email": self._ed_deb_mail.text().strip() or None,
            "type_intervenant": str(self._cb_type_int.currentData() or "INTERNE"),
            "intervenant_tiers_id": int_data["id"] if isinstance(int_data, dict) else None,
            "intervenant_nom": self._ed_int_nom.text().strip() or None,
            "intervenant_qualite": self._ed_int_qualite.text().strip() or None,
            "intervenant_adresse": self._ed_int_adr.text().strip() or None,
            "intervenant_telephone": self._ed_int_tel.text().strip() or None,
            "intervenant_email": self._ed_int_mail.text().strip() or None,
            "commission_pct": round(self._sp_comm.value(), 2),
            "facture_vente_ids_json": json.dumps(self._linked_fv_ids) if self._linked_fv_ids else None,
            "traites_impayees_json": json.dumps(self._traites_impayees, ensure_ascii=False) if self._traites_impayees else None,
            "cheques_impayes_json": json.dumps(self._cheques_impayes, ensure_ascii=False) if self._cheques_impayes else None,
            "montant_principal": round(self._sp_principal.value(), 3),
            "interets_retard": round(self._sp_interets.value(), 3),
            "frais_recouvrement": round(self._sp_frais.value(), 3),
            "montant_recouvre": round(self._sp_recouvre.value(), 3),
            "statut": str(self._cb_statut.currentData() or "AMIABLE"),
            "date_prochaine_echeance": _qdate_to_iso(self._dt_ech.date()) if self._chk_ech.isChecked() else None,
            "notes": self._ed_notes.toPlainText().strip() or None,
        }
        self.accept()


class _DocumentRecouvrementEditDialog(QDialog):
    """Formulaire d'ajout / modification d'une pièce ou échange dans un dossier."""

    def __init__(self, parent, doc_obj: Any = None):
        super().__init__(parent)
        self.doc_obj = doc_obj
        self.result_data: Optional[dict[str, Any]] = None
        self.setWindowTitle("📎 Pièce / Échange de Recouvrement")
        self.setModal(True)
        self.setMinimumWidth(560)
        self._build_ui()
        if doc_obj is not None:
            self._load(doc_obj)
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(8)
        vl.setContentsMargins(14, 14, 14, 14)

        fl = QFormLayout()
        fl.setSpacing(7)

        self._dt_doc = QDateEdit()
        self._dt_doc.setDisplayFormat("dd/MM/yyyy")
        self._dt_doc.setCalendarPopup(True)
        self._dt_doc.setDate(_parse_qdate(None))

        self._cb_type = QComboBox()
        for code, lbl in TYPE_DOC_LABELS.items():
            self._cb_type.addItem(lbl, userData=code)

        self._cb_emetteur = QComboBox()
        self._cb_dest = QComboBox()
        for code, lbl in ACTEUR_LABELS.items():
            self._cb_emetteur.addItem(lbl, userData=code)
            self._cb_dest.addItem(lbl, userData=code)
        self._cb_dest.setCurrentIndex(1)  # Débiteur par défaut

        self._ed_ref = QLineEdit()
        self._ed_ref.setPlaceholderText("N° LRAR, N° exploit huissier, N° affaire tribunal…")
        self._ed_objet = QLineEdit()
        self._ed_objet.setPlaceholderText("Objet du courrier, acte ou échange…")

        self._sp_montant = MoneySpinBox(min_val=0.0, max_val=999_999_999.0, decimals=3, suffix=" D")
        self._sp_frais = MoneySpinBox(min_val=0.0, max_val=999_999_999.0, decimals=3, suffix=" D")
        self._chk_add_frais = QCheckBox("Ajouter automatiquement ces frais d'acte aux frais du dossier")
        self._chk_add_frais.setChecked(self.doc_obj is None)

        row_file = QHBoxLayout()
        self._ed_file = QLineEdit()
        self._ed_file.setPlaceholderText("Chemin du PDF / scan joint (optionnel)…")
        btn_browse = QPushButton("📂 Parcourir…")
        btn_browse.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_browse.clicked.connect(self._browse_file)
        row_file.addWidget(self._ed_file, 1)
        row_file.addWidget(btn_browse)

        self._ed_notes = QTextEdit()
        self._ed_notes.setMaximumHeight(68)

        fl.addRow("Date :", self._dt_doc)
        fl.addRow("Type de document :", self._cb_type)
        fl.addRow("Émetteur :", self._cb_emetteur)
        fl.addRow("Destinataire :", self._cb_dest)
        fl.addRow("Référence pièce :", self._ed_ref)
        fl.addRow("Objet * :", self._ed_objet)
        fl.addRow("Montant concerné :", self._sp_montant)
        fl.addRow("Frais d'acte / timbres :", self._sp_frais)
        if self.doc_obj is None:
            fl.addRow("", self._chk_add_frais)
        fl.addRow("Pièce jointe (PDF/image) :", row_file)
        fl.addRow("Notes :", self._ed_notes)
        vl.addLayout(fl)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("Annuler")
        btn_cancel.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_cancel.clicked.connect(self.reject)
        btn_ok = QPushButton("💾 Enregistrer la pièce")
        btn_ok.setStyleSheet(btn_style(COLORS["success"]))
        btn_ok.clicked.connect(self._on_save)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_ok)
        vl.addLayout(btn_row)

    def _browse_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Joindre un document", "", "Documents (*.pdf *.png *.jpg *.jpeg *.docx *.xlsx);;Tous (*.*)"
        )
        if path:
            self._ed_file.setText(path)

    def _load(self, d: Any):
        self._dt_doc.setDate(_parse_qdate(d.date_document))
        for cb, val in (
            (self._cb_type, d.type_document),
            (self._cb_emetteur, d.emetteur),
            (self._cb_dest, d.destinataire),
        ):
            idx = cb.findData(val)
            if idx >= 0:
                cb.setCurrentIndex(idx)
        self._ed_ref.setText(d.reference_piece or "")
        self._ed_objet.setText(d.objet or "")
        self._sp_montant.setValue(float(d.montant_concerne or 0.0))
        self._sp_frais.setValue(float(d.frais_acte or 0.0))
        self._ed_file.setText(d.fichier_path or "")
        self._ed_notes.setPlainText(d.notes or "")

    def _on_save(self):
        objet = self._ed_objet.text().strip()
        if not objet:
            styled_warning(self, "Objet requis", "Veuillez renseigner l'objet du document ou de l'échange.")
            return
        self.result_data = {
            "date_document": _qdate_to_iso(self._dt_doc.date()),
            "type_document": str(self._cb_type.currentData() or "AUTRE"),
            "emetteur": str(self._cb_emetteur.currentData() or "SOCIETE"),
            "destinataire": str(self._cb_dest.currentData() or "DEBITEUR"),
            "reference_piece": self._ed_ref.text().strip() or None,
            "objet": objet,
            "montant_concerne": round(self._sp_montant.value(), 3),
            "frais_acte": round(self._sp_frais.value(), 3),
            "fichier_path": self._ed_file.text().strip() or None,
            "notes": self._ed_notes.toPlainText().strip() or None,
            "add_frais_to_dossier": self._chk_add_frais.isChecked() if self.doc_obj is None else False,
        }
        self.accept()


class _DecompteInteretsDialog(QDialog):
    """Décompte complet titre par titre avec intérêts légaux BCT (8 %/an) et application au dossier."""

    def __init__(self, parent, decompte: dict[str, Any], dossier_ref: str = ""):
        super().__init__(parent)
        self.decompte = decompte
        self.apply_requested = False
        self.setWindowTitle(f"📐 Décompte complet & Intérêts légaux BCT (8 %/an) — {dossier_ref}")
        self.setModal(True)
        self.resize(840, 500)
        self._build_ui()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(8)
        vl.setContentsMargins(14, 14, 14, 14)

        lbl_info = QLabel(
            f"Arrêté au <b>{self.decompte.get('date_arrete', '')}</b> — "
            f"Taux légal BCT : <b>{float(self.decompte.get('taux_annuel', 0.08)) * 100:.2f} % / an</b> (base 365 j)"
        )
        vl.addWidget(lbl_info)

        tbl = QTableWidget(0, 7)
        tbl.setHorizontalHeaderLabels([
            "Nature / Titre", "Date départ", "Jours", "Principal", "Intérêts BCT", "Frais", "Total ligne",
        ])
        tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        tbl.verticalHeader().setVisible(False)
        tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(tbl)

        for lg in self.decompte.get("lignes", []):
            r = tbl.rowCount()
            tbl.insertRow(r)
            frais_lg = round(float(lg.get("frais_bancaires") or 0.0) + float(lg.get("frais_protet") or 0.0), 3)
            vals = [
                f"{lg.get('type', '')} {lg.get('reference', '')}",
                str(lg.get("date_depart") or "—"),
                str(lg.get("jours", 0)),
                _fmt_dt(lg.get("principal")),
                _fmt_dt(lg.get("interets")),
                _fmt_dt(frais_lg),
                _fmt_dt(lg.get("total_ligne")),
            ]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c >= 2:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                tbl.setItem(r, c, it)
        vl.addWidget(tbl, 1)

        recap = QLabel(
            f"<b>Principal :</b> {_fmt_dt(self.decompte.get('principal'))}  ·  "
            f"<b>Intérêts BCT (8%) :</b> {_fmt_dt(self.decompte.get('interets_bct'))}  ·  "
            f"<b>Frais :</b> {_fmt_dt(self.decompte.get('frais_total'))}  ·  "
            f"<b>Recouvré :</b> -{_fmt_dt(self.decompte.get('total_recouvre'))}  ·  "
            f"<b>Remises :</b> -{_fmt_dt(self.decompte.get('total_remises'))}  ⇒  "
            f"<span style='color:#DC2626;'><b>Net à payer : {_fmt_dt(self.decompte.get('reste_net_a_payer'))}</b></span>"
        )
        recap.setWordWrap(True)
        vl.addWidget(recap)

        row = QHBoxLayout()
        row.addStretch()
        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_close.clicked.connect(self.reject)
        btn_apply = QPushButton("✅ Appliquer ces intérêts BCT au dossier")
        btn_apply.setStyleSheet(btn_style(COLORS["success"]))
        btn_apply.clicked.connect(self._on_apply)
        row.addWidget(btn_close)
        row.addWidget(btn_apply)
        vl.addLayout(row)

    def _on_apply(self):
        self.apply_requested = True
        self.accept()


class _RelanceMessageDialog(QDialog):
    """Préparation & envoi de relance WhatsApp / SMS pré-remplie (FR / AR / Bilingue)."""

    def __init__(self, parent, societe: Any, dossier: Any, titres_resume: str = ""):
        super().__init__(parent)
        self.societe = societe
        self.dossier = dossier
        self.titres_resume = titres_resume
        self.log_requested = False
        self.final_message = ""
        self.final_canal = "WHATSAPP"
        self.setWindowTitle(f"💬 Relance WhatsApp / SMS (FR / AR) — {dossier.reference}")
        self.setModal(True)
        self.resize(680, 520)
        self._build_ui()
        self._refresh_preview()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(8)
        vl.setContentsMargins(14, 14, 14, 14)

        top = QHBoxLayout()
        self._cb_lang = QComboBox()
        self._cb_lang.addItem("🇫🇷 Français (FR)", userData="FR")
        self._cb_lang.addItem("🇹🇳 العربية (AR)", userData="AR")
        self._cb_lang.addItem("🌐 Bilingue (FR + AR)", userData="BILINGUE")
        self._cb_lang.currentIndexChanged.connect(self._refresh_preview)

        self._cb_canal = QComboBox()
        self._cb_canal.addItem("💬 WhatsApp", userData="WHATSAPP")
        self._cb_canal.addItem("📱 SMS court", userData="SMS")
        self._cb_canal.currentIndexChanged.connect(self._refresh_preview)

        self._ed_tel = QLineEdit(str(self.dossier.debiteur_telephone or ""))
        self._ed_tel.setPlaceholderText("N° téléphone débiteur (ex. 98123456 ou +216...)")

        top.addWidget(QLabel("Langue :"))
        top.addWidget(self._cb_lang)
        top.addWidget(QLabel("Canal :"))
        top.addWidget(self._cb_canal)
        top.addWidget(QLabel("Tél. :"))
        top.addWidget(self._ed_tel, 1)
        vl.addLayout(top)

        self._ed_msg = QTextEdit()
        self._ed_msg.setMinimumHeight(240)
        vl.addWidget(self._ed_msg, 1)

        btns = QHBoxLayout()
        btn_copy = QPushButton("📋 Copier le message")
        btn_copy.setStyleSheet(btn_style(COLORS["info"]))
        btn_copy.clicked.connect(self._copy_msg)

        btn_wa = QPushButton("💬 Ouvrir WhatsApp Web")
        btn_wa.setStyleSheet(btn_style(COLORS["success"]))
        btn_wa.clicked.connect(self._open_whatsapp)

        btn_log = QPushButton("💾 Journaliser cette relance dans le dossier")
        btn_log.setStyleSheet(btn_style(COLORS["primary"]))
        btn_log.clicked.connect(self._on_log)

        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_close.clicked.connect(self.reject)

        btns.addWidget(btn_copy)
        btns.addWidget(btn_wa)
        btns.addWidget(btn_log)
        btns.addStretch()
        btns.addWidget(btn_close)
        vl.addLayout(btns)

    def _refresh_preview(self):
        from recouvrement_juridique import build_relance_message
        msg = build_relance_message(
            societe_nom=str(getattr(self.societe, "raison_sociale", None) or "Notre Société"),
            debiteur_nom=str(self.dossier.debiteur_nom or ""),
            reference=str(self.dossier.reference or ""),
            reste_du=float(self.dossier.reste_a_recouvrer or 0.0),
            titres_resume=self.titres_resume,
            langue=str(self._cb_lang.currentData() or "FR"),
            canal=str(self._cb_canal.currentData() or "WHATSAPP"),
            date_echeance=str(self.dossier.date_prochaine_echeance or "") or None,
            telephone_societe=str(getattr(self.societe, "telephone", None) or ""),
            rib_societe=str(getattr(self.societe, "rib", None) or ""),
        )
        self._ed_msg.setPlainText(msg)

    def _copy_msg(self):
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self._ed_msg.toPlainText())
            styled_info(self, "Copié ✅", "Le message de relance a été copié dans le presse-papiers.")

    def _open_whatsapp(self):
        from recouvrement_juridique import build_whatsapp_url
        url = build_whatsapp_url(self._ed_tel.text().strip(), self._ed_msg.toPlainText())
        QDesktopServices.openUrl(QUrl(url))

    def _on_log(self):
        self.log_requested = True
        self.final_message = self._ed_msg.toPlainText().strip()
        self.final_canal = str(self._cb_canal.currentData() or "WHATSAPP")
        self.accept()


class _PaiementsEcheancierDialog(QDialog):
    """Gestion multi-paiements, remises, annulation titre par titre, échéancier & attestations FR/AR/Bilingue."""

    def __init__(
        self,
        parent,
        db_manager,
        societe_id: int,
        dossier: Any,
        titres_choices: list[str],
        on_generate_pdf_cb,
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.dossier = dossier
        self.titres_choices = titres_choices
        self._on_generate_pdf_cb = on_generate_pdf_cb
        self.changed = False

        try:
            self.paiements: list[dict[str, Any]] = json.loads(getattr(dossier, "paiements_json", None) or "[]")
            if not isinstance(self.paiements, list):
                self.paiements = []
        except Exception:
            self.paiements = []
        try:
            self.echeancier: list[dict[str, Any]] = json.loads(getattr(dossier, "echeancier_json", None) or "[]")
            if not isinstance(self.echeancier, list):
                self.echeancier = []
        except Exception:
            self.echeancier = []

        self.setWindowTitle(f"💳 Paiements, Échéancier & Attestations — {dossier.reference}")
        self.setModal(True)
        self.resize(1020, 680)
        self._build_ui()
        self._refresh_paiements_table()
        self._refresh_echeancier_table()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(8)
        vl.setContentsMargins(12, 12, 12, 12)

        self._lbl_summary = QLabel("")
        self._lbl_summary.setStyleSheet("font-weight: 600; font-size: 9.5pt;")
        vl.addWidget(self._lbl_summary)

        tabs = QTabWidget()

        # ── Onglet 1 : Paiements & Remises ──
        tab_p = QWidget()
        vp = QVBoxLayout(tab_p)

        frm_box = QGroupBox("➕ Enregistrer un paiement partiel / total & remises")
        fp = QHBoxLayout(frm_box)
        self._dt_pay = QDateEdit()
        self._dt_pay.setDisplayFormat("dd/MM/yyyy")
        self._dt_pay.setCalendarPopup(True)
        self._dt_pay.setDate(_parse_qdate(None))

        self._cb_titre = QComboBox()
        self._cb_titre.addItem("Dossier global", userData="Dossier global")
        for t in self.titres_choices:
            self._cb_titre.addItem(t, userData=t)

        self._cb_mode = QComboBox()
        for m in ("Virement", "Espèces", "Chèque certifié", "Chèque", "Traite", "Versement bancaire"):
            self._cb_mode.addItem(m)

        self._ed_ref_p = QLineEdit()
        self._ed_ref_p.setPlaceholderText("N° reçu / virement…")

        self._sp_p_pr = MoneySpinBox(min_val=0.0, max_val=999_999_999.0, decimals=3, suffix=" D")
        self._sp_p_int = MoneySpinBox(min_val=0.0, max_val=999_999_999.0, decimals=3, suffix=" D")
        self._sp_p_fr = MoneySpinBox(min_val=0.0, max_val=999_999_999.0, decimals=3, suffix=" D")
        self._sp_rem_pr = MoneySpinBox(min_val=0.0, max_val=999_999_999.0, decimals=3, suffix=" D")
        self._sp_rem_int = MoneySpinBox(min_val=0.0, max_val=999_999_999.0, decimals=3, suffix=" D")

        grid_p = QVBoxLayout()
        r1 = QHBoxLayout()
        r1.addWidget(QLabel("Date :"))
        r1.addWidget(self._dt_pay)
        r1.addWidget(QLabel("Titre :"))
        r1.addWidget(self._cb_titre, 1)
        r1.addWidget(QLabel("Mode :"))
        r1.addWidget(self._cb_mode)
        r1.addWidget(QLabel("Réf. :"))
        r1.addWidget(self._ed_ref_p, 1)
        grid_p.addLayout(r1)

        r2 = QHBoxLayout()
        r2.addWidget(QLabel("Principal :"))
        r2.addWidget(self._sp_p_pr)
        r2.addWidget(QLabel("Intérêts :"))
        r2.addWidget(self._sp_p_int)
        r2.addWidget(QLabel("Frais :"))
        r2.addWidget(self._sp_p_fr)
        r2.addWidget(QLabel("Remise Princ. :"))
        r2.addWidget(self._sp_rem_pr)
        r2.addWidget(QLabel("Remise Int. :"))
        r2.addWidget(self._sp_rem_int)
        btn_add_p = QPushButton("➕ Ajouter paiement")
        btn_add_p.setStyleSheet(btn_style(COLORS["success"]))
        btn_add_p.clicked.connect(self._add_paiement)
        r2.addWidget(btn_add_p)
        grid_p.addLayout(r2)
        self._chk_sync_fact = QCheckBox("Synchroniser automatiquement les factures de vente & titres (CpDocument) liés")
        self._chk_sync_fact.setChecked(True)
        grid_p.addWidget(self._chk_sync_fact)
        fp.addLayout(grid_p)
        vp.addWidget(frm_box)

        self._tbl_pay = QTableWidget(0, 9)
        self._tbl_pay.setHorizontalHeaderLabels([
            "Date", "Titre concerné", "Mode", "Réf.", "Principal", "Intérêts", "Frais", "Remises", "Statut",
        ])
        self._tbl_pay.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_pay.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl_pay.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_pay.verticalHeader().setVisible(False)
        self._tbl_pay.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_pay)
        vp.addWidget(self._tbl_pay, 1)

        # Barre actions paiements + multi-sociétés émettrices pour attestations FR/AR/Bilingue
        act_p = QHBoxLayout()
        btn_cancel_p = QPushButton("❌ Annuler règlement (titre par titre)")
        btn_cancel_p.setStyleSheet(btn_style(COLORS["danger"]))
        btn_cancel_p.clicked.connect(self._cancel_selected_paiement)

        act_p.addWidget(btn_cancel_p)
        act_p.addWidget(QLabel("  Société émettrice :"))
        self._cb_soc_em = QComboBox()
        self._load_societes_emettrices()
        act_p.addWidget(self._cb_soc_em)

        btn_quit = QPushButton("🧾 Quittance PDF")
        btn_quit.setStyleSheet(btn_style(COLORS["primary"]))
        btn_quit.clicked.connect(lambda: self._emit_pdf("QUITTANCE_PAIEMENT", False))

        btn_att = QPushButton("📜 Attestation de paiement ▾")
        btn_att.setStyleSheet(btn_style(COLORS.get("purple", "#7C3AED")))
        att_menu = QMenu(btn_att)
        att_menu.addAction("🇫🇷 Attestation FR (Aperçu A4)", lambda: self._emit_pdf("ATTESTATION_PAIEMENT_FR", True))
        att_menu.addAction("🇹🇳 Attestation AR — شهادة خلاص (Aperçu A4)", lambda: self._emit_pdf("ATTESTATION_PAIEMENT_AR", True))
        att_menu.addAction("🌐 Attestation Bilingue FR / AR (Aperçu A4)", lambda: self._emit_pdf("ATTESTATION_PAIEMENT_BILINGUE", True))
        att_menu.addSeparator()
        att_menu.addAction("💾 Enregistrer Attestation FR (PDF)", lambda: self._emit_pdf("ATTESTATION_PAIEMENT_FR", False))
        att_menu.addAction("💾 Enregistrer Attestation AR (PDF)", lambda: self._emit_pdf("ATTESTATION_PAIEMENT_AR", False))
        att_menu.addAction("💾 Enregistrer Attestation Bilingue (PDF)", lambda: self._emit_pdf("ATTESTATION_PAIEMENT_BILINGUE", False))
        att_menu.addSeparator()
        att_menu.addAction("📑 1 Attestation séparée par chèque (FR / PDF)", lambda: self._emit_par_cheque("FR"))
        att_menu.addAction("📑 1 Attestation séparée par chèque (AR / PDF)", lambda: self._emit_par_cheque("AR"))
        att_menu.addAction("📑 1 Attestation séparée par chèque (Bilingue / PDF)", lambda: self._emit_par_cheque("BILINGUE"))
        btn_att.setMenu(att_menu)

        act_p.addWidget(btn_quit)
        act_p.addWidget(btn_att)
        act_p.addStretch()
        vp.addLayout(act_p)
        tabs.addTab(tab_p, "💳 Paiements, Remises & Attestations")

        # ── Onglet 2 : Échéancier & Rupture d'accord ──
        tab_e = QWidget()
        ve = QVBoxLayout(tab_e)

        self._lbl_rupture = QLabel("")
        self._lbl_rupture.setWordWrap(True)
        self._lbl_rupture.setVisible(False)
        self._lbl_rupture.setStyleSheet(
            "background-color: #FEE2E2; color: #991B1B; border: 1px solid #DC2626; "
            "border-radius: 6px; padding: 6px 10px; font-weight: 700;"
        )
        ve.addWidget(self._lbl_rupture)

        gen_row = QHBoxLayout()
        gen_row.addWidget(QLabel("Générer échéancier sur le reste dû en :"))
        self._sp_nb_ech = QSpinBox()
        self._sp_nb_ech.setRange(1, 36)
        self._sp_nb_ech.setValue(3)
        self._sp_nb_ech.setSuffix(" mensualité(s)")
        btn_gen_e = QPushButton("📅 Générer échéancier")
        btn_gen_e.setStyleSheet(btn_style(COLORS["primary"]))
        btn_gen_e.clicked.connect(self._generate_echeancier)

        btn_mark_paid = QPushButton("✅ Marquer échéance payée")
        btn_mark_paid.setStyleSheet(btn_style(COLORS["success"]))
        btn_mark_paid.clicked.connect(self._mark_echeance_paid)

        btn_del_ech = QPushButton("🗑️ Supprimer échéance")
        btn_del_ech.setStyleSheet(btn_style(COLORS["danger"]))
        btn_del_ech.clicked.connect(self._delete_echeance)

        gen_row.addWidget(self._sp_nb_ech)
        gen_row.addWidget(btn_gen_e)
        gen_row.addWidget(btn_mark_paid)
        gen_row.addWidget(btn_del_ech)
        gen_row.addStretch()
        ve.addLayout(gen_row)

        self._tbl_ech = QTableWidget(0, 5)
        self._tbl_ech.setHorizontalHeaderLabels(["N°", "Date échéance", "Montant dû", "Montant payé", "Statut"])
        self._tbl_ech.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_ech.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl_ech.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_ech.verticalHeader().setVisible(False)
        self._tbl_ech.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_ech)
        ve.addWidget(self._tbl_ech, 1)
        tabs.addTab(tab_e, "📅 Échéancier & Accord amiable")

        vl.addWidget(tabs, 1)

        foot = QHBoxLayout()
        foot.addStretch()
        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

    def _load_societes_emettrices(self):
        self._cb_soc_em.clear()
        if not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import Societe
            soc_rows: list[Any] = session.query(Societe).order_by(Societe.raison_sociale).all()
            for s in soc_rows:
                self._cb_soc_em.addItem(f"{s.raison_sociale} ({s.identifiant_fiscal or '—'})", userData=int(s.id))
            idx = self._cb_soc_em.findData(self.societe_id)
            if idx >= 0:
                self._cb_soc_em.setCurrentIndex(idx)
        finally:
            session.close()

    def _persist_to_db(self, sync_principal: float = 0.0, sync_titre: str = ""):
        from recouvrement_juridique import synchroniser_paiement_factures_et_titres, synthetiser_paiements
        synt = synthetiser_paiements(self.paiements)
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DossierRecouvrement
            d: Any = session.get(DossierRecouvrement, int(self.dossier.id))
            if d is None:
                return
            d.paiements_json = json.dumps(self.paiements, ensure_ascii=False)
            d.echeancier_json = json.dumps(self.echeancier, ensure_ascii=False)
            d.montant_recouvre = synt["total_recouvre"]
            d.remises_accordees = synt["total_remises"]
            d.date_derniere_action = date.today().isoformat()
            # Ajustement automatique du statut selon solde
            if d.reste_a_recouvrer <= 0.005 and d.montant_total_du > 0.0:
                d.statut = "RECOUVRE"
            elif d.statut == "RECOUVRE" and d.reste_a_recouvrer > 0.005:
                d.statut = "PROTOCOLE" if self.echeancier else "AMIABLE"
            if sync_principal > 0.005 or sync_titre:
                synchroniser_paiement_factures_et_titres(
                    session, self.societe_id, d, sync_principal, titre_ref=sync_titre
                )
            session.commit()
            # Synchroniser l'objet en mémoire
            self.dossier.paiements_json = d.paiements_json
            self.dossier.echeancier_json = d.echeancier_json
            self.dossier.cheques_impayes_json = d.cheques_impayes_json
            self.dossier.traites_impayees_json = d.traites_impayees_json
            self.dossier.montant_recouvre = d.montant_recouvre
            self.dossier.remises_accordees = d.remises_accordees
            self.dossier.statut = d.statut
            self.changed = True
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _refresh_paiements_table(self):
        self._tbl_pay.setRowCount(0)
        for p in self.paiements:
            r = self._tbl_pay.rowCount()
            self._tbl_pay.insertRow(r)
            ann = bool(p.get("annule"))
            rem = round(float(p.get("remise_principal") or 0.0) + float(p.get("remise_interets") or 0.0), 3)
            st_txt = f"❌ Annulé ({p.get('date_annulation', '')})" if ann else "✅ Actif"
            vals = [
                str(p.get("date_paiement") or ""),
                str(p.get("titre_ref") or "Dossier global"),
                str(p.get("mode_paiement") or ""),
                str(p.get("reference") or "—"),
                _fmt_dt(p.get("montant_principal")),
                _fmt_dt(p.get("montant_interets")),
                _fmt_dt(p.get("montant_frais")),
                _fmt_dt(rem),
                st_txt,
            ]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c in (4, 5, 6, 7):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if ann:
                    it.setForeground(QColor("#94A3B8"))
                self._tbl_pay.setItem(r, c, it)

        self._lbl_summary.setText(
            f"Total dû : {_fmt_dt(self.dossier.montant_total_du)}  ·  "
            f"Recouvré : {_fmt_dt(self.dossier.montant_recouvre)}  ·  "
            f"Remises : {_fmt_dt(getattr(self.dossier, 'remises_accordees', 0.0))}  ·  "
            f"Reste dû : {_fmt_dt(self.dossier.reste_a_recouvrer)}  ·  "
            f"Statut : {STATUT_LABELS.get(self.dossier.statut or 'AMIABLE', self.dossier.statut or '')}"
        )

    def _refresh_echeancier_table(self):
        from recouvrement_juridique import detecter_rupture_accord
        self._tbl_ech.setRowCount(0)
        for e in self.echeancier:
            r = self._tbl_ech.rowCount()
            self._tbl_ech.insertRow(r)
            vals = [
                f"#{e.get('numero', r + 1)}",
                str(e.get("date_echeance") or ""),
                _fmt_dt(e.get("montant")),
                _fmt_dt(e.get("montant_paye")),
                str(e.get("statut") or "A_PAYER"),
            ]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c in (2, 3):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self._tbl_ech.setItem(r, c, it)

        rup = detecter_rupture_accord(self.echeancier)
        if rup["en_rupture"]:
            self._lbl_rupture.setText(
                f"🚨 RUPTURE D'ACCORD DÉTECTÉE : {rup['nb_en_retard']} échéance(s) dépassée(s) "
                f"pour {_fmt_dt(rup['montant_en_retard'])} (depuis le {rup['premiere_date_retard']})."
            )
            self._lbl_rupture.setVisible(True)
        else:
            self._lbl_rupture.setVisible(False)

    def _add_paiement(self):
        mp = round(self._sp_p_pr.value(), 3)
        mi = round(self._sp_p_int.value(), 3)
        mf = round(self._sp_p_fr.value(), 3)
        rp = round(self._sp_rem_pr.value(), 3)
        ri = round(self._sp_rem_int.value(), 3)
        if (mp + mi + mf + rp + ri) <= 0.0:
            styled_warning(self, "Montant requis", "Saisissez au moins un montant payé ou une remise.")
            return
        pid = f"PAY-{len(self.paiements) + 1:03d}-{date.today().strftime('%Y%m%d')}"
        self.paiements.append({
            "id": pid,
            "date_paiement": _qdate_to_iso(self._dt_pay.date()),
            "titre_ref": str(self._cb_titre.currentData() or "Dossier global"),
            "mode_paiement": self._cb_mode.currentText(),
            "reference": self._ed_ref_p.text().strip(),
            "montant_principal": mp,
            "montant_interets": mi,
            "montant_frais": mf,
            "remise_principal": rp,
            "remise_interets": ri,
            "annule": False,
        })
        do_sync = self._chk_sync_fact.isChecked()
        self._persist_to_db(
            sync_principal=mp if do_sync else 0.0,
            sync_titre=str(self._cb_titre.currentData() or "") if do_sync else "",
        )
        self._refresh_paiements_table()
        for sp in (self._sp_p_pr, self._sp_p_int, self._sp_p_fr, self._sp_rem_pr, self._sp_rem_int):
            sp.setValue(0.0)
        self._ed_ref_p.clear()

    def _cancel_selected_paiement(self):
        r = self._tbl_pay.currentRow()
        if r < 0 or r >= len(self.paiements):
            styled_warning(self, "Sélection requise", "Sélectionnez un paiement actif à annuler.")
            return
        p = self.paiements[r]
        if bool(p.get("annule")):
            styled_info(self, "Déjà annulé", "Ce règlement est déjà annulé.")
            return
        if not styled_question(
            self, "Annuler ce règlement",
            f"Annuler le règlement sur « {p.get('titre_ref', 'Dossier')} » ({p.get('date_paiement', '')}) ?\n"
            "Le total recouvré et le statut du dossier seront recalculés automatiquement.",
        ):
            return
        from recouvrement_juridique import annuler_reglement_titre
        self.paiements, _synt, _ok = annuler_reglement_titre(self.paiements, str(p.get("id") or ""))
        self._persist_to_db()
        self._refresh_paiements_table()

    def _generate_echeancier(self):
        from recouvrement_juridique import generer_echeancier_structure
        reste = float(self.dossier.reste_a_recouvrer or 0.0)
        if reste <= 0.005:
            styled_info(self, "Dossier soldé", "Le reste à recouvrer est nul.")
            return
        self.echeancier = generer_echeancier_structure(reste, self._sp_nb_ech.value())
        self._persist_to_db()
        self._refresh_echeancier_table()

    def _mark_echeance_paid(self):
        r = self._tbl_ech.currentRow()
        if r < 0 or r >= len(self.echeancier):
            return
        e = self.echeancier[r]
        if str(e.get("statut") or "").upper() == "PAYE":
            styled_info(self, "Déjà payée", "Cette échéance est déjà marquée comme payée.")
            return
        mt_e = round(float(e.get("montant") or 0.0), 3)
        e["montant_paye"] = mt_e
        e["statut"] = "PAYE"
        if mt_e > 0.0 and styled_question(
            self, "Enregistrer le paiement correspondant ?",
            f"Voulez-vous également enregistrer un paiement de {_fmt_dt(mt_e)} dans l'onglet Paiements "
            "pour mettre à jour automatiquement le total recouvré et le solde du dossier ?",
        ):
            pid = f"PAY-{len(self.paiements) + 1:03d}-{date.today().strftime('%Y%m%d')}"
            self.paiements.append({
                "id": pid,
                "date_paiement": date.today().isoformat(),
                "titre_ref": f"Échéance #{e.get('numero', r + 1)} ({e.get('date_echeance', '')})",
                "mode_paiement": "Virement",
                "reference": str(e.get("id") or ""),
                "montant_principal": mt_e,
                "montant_interets": 0.0,
                "montant_frais": 0.0,
                "remise_principal": 0.0,
                "remise_interets": 0.0,
                "annule": False,
            })
        self._persist_to_db()
        self._refresh_paiements_table()
        self._refresh_echeancier_table()

    def _delete_echeance(self):
        r = self._tbl_ech.currentRow()
        if r < 0 or r >= len(self.echeancier):
            return
        self.echeancier.pop(r)
        self._persist_to_db()
        self._refresh_echeancier_table()

    def _emit_pdf(self, modele: str, preview_only: bool):
        r = self._tbl_pay.currentRow()
        p_sel = self.paiements[r] if (0 <= r < len(self.paiements) and not bool(self.paiements[r].get("annule"))) else None
        soc_em_id = self._cb_soc_em.currentData()
        self._on_generate_pdf_cb(modele, preview_only=preview_only, paiement_cible=p_sel, societe_emettrice_id=soc_em_id)

    def _emit_par_cheque(self, langue: str):
        from PySide6.QtWidgets import QInputDialog
        from recouvrement_pdf_qt import generer_attestations_par_cheque_pdf
        gerant, ok_g = QInputDialog.getText(self, "En-tête Attestation", "Nom du gérant (optionnel) :")
        if not ok_g:
            return
        cin_g, ok_c = QInputDialog.getText(self, "En-tête Attestation", "CIN du gérant (optionnel) :")
        if not ok_c:
            return
        out_path, _ = QFileDialog.getSaveFileName(
            self, "Enregistrer les attestations individuelles par chèque",
            f"attestations_par_cheque_{langue.lower()}_{date.today().strftime('%Y%m%d')}.pdf", "PDF (*.pdf)",
        )
        if not out_path:
            return
        soc_em_id = self._cb_soc_em.currentData() or self.societe_id
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        try:
            from models import Societe
            soc_em: Any = session.get(Societe, int(soc_em_id))
            if soc_em is None:
                return
            generer_attestations_par_cheque_pdf(
                out_path, soc_em, self.dossier, langue=langue,
                gerant_nom=gerant.strip(), gerant_cin=cin_g.strip(),
            )
            styled_info(self, "Attestations générées ✅", f"PDF multi-pages enregistré :\n{out_path}")
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_path)))
        except Exception as e:
            styled_critical(self, "Erreur PDF", str(e))
        finally:
            session.close()


class RecouvrementDialogQt(QDialog):
    """Fenêtre principale du module Recouvrement & Contentieux."""

    def __init__(self, parent, db_manager, societe_id: Optional[int] = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self._dossier_ids: dict[int, int] = {}
        self._doc_ids: dict[int, int] = {}
        self._doc_paths: dict[int, str] = {}

        self.setWindowTitle("⚖️ Recouvrement & Contentieux (Débiteurs · Recouvrement · Huissiers · Maîtres)")
        self.resize(1340, 820)
        self._build_ui()
        self._sc_search = QShortcut(QKeySequence("Ctrl+K"), self)
        self._sc_search.activated.connect(self._open_recherche_globale)
        self._load_dossiers()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(10)
        vl.setContentsMargins(14, 14, 14, 14)

        # ── KPIs (cliquables pour filtrer) ──
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        c1, self._kpi_actifs, _ = make_kpi_card("⚖️ Dossiers actifs", "0", COLORS["primary"])
        c2, self._kpi_principal, _ = make_kpi_card("📄 Principal impayé", "0,000 D", COLORS["info"])
        c3, self._kpi_frais, _ = make_kpi_card("🏛️ Intérêts & Frais", "0,000 D", COLORS["warning"])
        c4, self._kpi_recouvre, _ = make_kpi_card("✅ Total recouvré", "0,000 D", COLORS["success"])
        c5, self._kpi_reste, _ = make_kpi_card("⚠️ Reste à recouvrer", "0,000 D", COLORS["danger"])
        for card, flt_k in ((c1, ""), (c2, ""), (c3, "CONTENTIEUX"), (c4, "RECOUVRE"), (c5, "MISE_EN_DEMEURE")):
            card.setCursor(Qt.CursorShape.PointingHandCursor)
            card.setToolTip("Cliquer pour filtrer la liste des dossiers")
            card.mousePressEvent = lambda _ev, fk=flt_k: self._apply_quick_filter(fk)  # type: ignore[method-assign]
            kpi_row.addWidget(card, 1)
        vl.addLayout(kpi_row)

        # ── Barre Pilotage, Suivi physique, Trésorerie & Qualité (Priorité 3) ──
        p3_row = QHBoxLayout()
        p3_row.setSpacing(6)
        btn_dash = QPushButton("📊 Tableau de bord & KPI")
        btn_dash.setStyleSheet(btn_style(COLORS["primary"]))
        btn_dash.clicked.connect(self._open_dashboard)

        btn_inv = QPushButton("📦 Inventaire & Physique")
        btn_inv.setStyleSheet(btn_style(COLORS["info"]))
        btn_inv.clicked.connect(self._open_inventaire)

        btn_rem = QPushButton("🏦 Remises en caisse")
        btn_rem.setStyleSheet(btn_style(COLORS["success"]))
        btn_rem.clicked.connect(self._open_remises_caisse)

        btn_ctrlk = QPushButton("🔍 Recherche (Ctrl+K)")
        btn_ctrlk.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_ctrlk.clicked.connect(self._open_recherche_globale)

        btn_aud = QPushButton("🛡️ Audit cohérence (1 clic)")
        btn_aud.setStyleSheet(btn_style(COLORS.get("purple", "#7C3AED")))
        btn_aud.clicked.connect(self._open_audit_coherence)

        btn_xlsx = QPushButton("📊 Export Excel & Balance âgée")
        btn_xlsx.setStyleSheet(btn_style("#0D9488"))
        btn_xlsx.clicked.connect(self._export_excel_portefeuille)

        btn_cfg = QPushButton("⚙️ Paramètres")
        btn_cfg.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_cfg.clicked.connect(self._open_parametres)

        btn_appels = QPushButton("📞 File d'appels")
        btn_appels.setStyleSheet(btn_style("#EA580C"))
        btn_appels.clicked.connect(self._open_file_appels)

        btn_lot = QPushButton("📦 Actions lot")
        btn_lot.setStyleSheet(btn_style("#4F46E5"))
        btn_lot.clicked.connect(self._open_actions_lot)

        btn_imp_x = QPushButton("📥 Import Excel")
        btn_imp_x.setStyleSheet(btn_style("#0369A1"))
        btn_imp_x.clicked.connect(self._import_excel_titres)

        btn_rap_m = QPushButton("📑 Rapport PDF")
        btn_rap_m.setStyleSheet(btn_style("#BE123C"))
        btn_rap_m.clicked.connect(self._export_rapport_mensuel_pdf)

        for b_p3 in (btn_dash, btn_appels, btn_lot, btn_inv, btn_rem, btn_ctrlk, btn_aud, btn_imp_x, btn_xlsx, btn_rap_m, btn_cfg):
            p3_row.addWidget(b_p3)
        p3_row.addStretch()
        vl.addLayout(p3_row)

        # ── Barre de filtres & actions dossiers ──
        tb = QHBoxLayout()
        self._ed_search = QLineEdit()
        self._ed_search.setPlaceholderText("🔍 Filtrer par débiteur, référence, huissier, maître, société de recouvrement…")
        self._ed_search.textChanged.connect(self._load_dossiers)

        self._cb_flt_statut = QComboBox()
        self._cb_flt_statut.addItem("Tous statuts", userData="")
        for code, lbl in STATUT_LABELS.items():
            self._cb_flt_statut.addItem(lbl, userData=code)
        self._cb_flt_statut.currentIndexChanged.connect(self._load_dossiers)

        self._cb_flt_int = QComboBox()
        self._cb_flt_int.addItem("Tous intervenants", userData="")
        for code, lbl in INTERVENANT_LABELS.items():
            self._cb_flt_int.addItem(lbl, userData=code)
        self._cb_flt_int.currentIndexChanged.connect(self._load_dossiers)

        btn_new = QPushButton("➕ Nouveau dossier")
        btn_new.setStyleSheet(btn_style(COLORS["success"]))
        btn_new.clicked.connect(self._add_dossier)

        btn_edit = QPushButton("✏️ Modifier")
        btn_edit.setStyleSheet(btn_style(COLORS["primary"]))
        btn_edit.clicked.connect(self._edit_dossier)

        btn_del = QPushButton("🗑️ Supprimer")
        btn_del.setStyleSheet(btn_style(COLORS["danger"]))
        btn_del.clicked.connect(self._delete_dossier)

        tb.addWidget(self._ed_search, 2)
        tb.addWidget(self._cb_flt_statut)
        tb.addWidget(self._cb_flt_int)
        tb.addWidget(btn_new)
        tb.addWidget(btn_edit)
        tb.addWidget(btn_del)
        vl.addLayout(tb)

        # ── Splitter Dossiers (haut) / Documents & Échanges (bas) ──
        splitter = QSplitter(Qt.Orientation.Vertical)

        self._tbl_dossiers = QTableWidget(0, 10)
        self._tbl_dossiers.setHorizontalHeaderLabels([
            "Référence", "Ouverture", "Débiteur", "Intervenant", "Qualité",
            "Principal", "Intérêts + Frais", "Recouvré", "Reste dû", "Statut",
        ])
        self._tbl_dossiers.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_dossiers.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl_dossiers.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_dossiers.verticalHeader().setVisible(False)
        self._tbl_dossiers.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self._tbl_dossiers.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_dossiers)
        self._tbl_dossiers.itemSelectionChanged.connect(self._load_documents_for_selected)
        self._tbl_dossiers.doubleClicked.connect(self._edit_dossier)
        splitter.addWidget(self._tbl_dossiers)

        # Panneau bas : Pièces & Échanges
        docs_box = QGroupBox("📂 Documents, Workflow & Échanges du dossier sélectionné (Société ↔ Débiteur ↔ Recouvrement / Huissier / Maître)")
        docs_vl = QVBoxLayout(docs_box)

        # ── Barre de workflow guidé & cliquable (6 étapes) ──
        from recouvrement_juridique import WORKFLOW_STEPS
        wf_row = QHBoxLayout()
        wf_row.setSpacing(6)
        self._wf_buttons: dict[str, QPushButton] = {}
        for step_code, step_lbl, _default_st in WORKFLOW_STEPS:
            b = QPushButton(step_lbl)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setMinimumHeight(28)
            b.clicked.connect(lambda _chk=False, sc=step_code: self._on_workflow_step_clicked(sc))
            self._wf_buttons[step_code] = b
            wf_row.addWidget(b, 1)
        docs_vl.addLayout(wf_row)

        self._lbl_wf_reco = QLabel("")
        self._lbl_wf_reco.setWordWrap(True)
        self._lbl_wf_reco.setVisible(False)
        self._lbl_wf_reco.setStyleSheet(
            "background-color: #EFF6FF; color: #1E40AF; border: 1px solid #93C5FD; "
            "border-radius: 6px; padding: 5px 10px; font-weight: 600; font-size: 8.5pt;"
        )
        docs_vl.addWidget(self._lbl_wf_reco)

        # Bandeau proactif d'alertes juridiques (Loi 2024-41, préavis BCT 7 j, prescriptions, rupture d'accord)
        self._lbl_alertes_jur = QLabel("")
        self._lbl_alertes_jur.setWordWrap(True)
        self._lbl_alertes_jur.setVisible(False)
        self._lbl_alertes_jur.setStyleSheet(
            "background-color: #FEF3C7; color: #92400E; border: 1px solid #F59E0B; "
            "border-radius: 6px; padding: 6px 10px; font-weight: 600; font-size: 8.5pt;"
        )
        docs_vl.addWidget(self._lbl_alertes_jur)

        doc_tb = QHBoxLayout()
        btn_add_doc = QPushButton("📎 Ajouter pièce / échange")
        btn_add_doc.setStyleSheet(btn_style(COLORS["primary"]))
        btn_add_doc.clicked.connect(self._add_document)

        btn_paiements = QPushButton("💳 Paiements & Échéancier")
        btn_paiements.setStyleSheet(btn_style(COLORS["success"]))
        btn_paiements.clicked.connect(self._open_paiements_echeancier)

        btn_interets = QPushButton("📐 Intérêts BCT (8%)")
        btn_interets.setStyleSheet(btn_style(COLORS["warning"]))
        btn_interets.clicked.connect(self._open_decompte_interets)

        btn_relance = QPushButton("💬 WhatsApp / SMS")
        btn_relance.setStyleSheet(btn_style("#059669"))
        btn_relance.clicked.connect(self._open_relance_message)

        btn_email = QPushButton("📧 E-mail")
        btn_email.setStyleSheet(btn_style("#0284C7"))
        btn_email.clicked.connect(self._open_email_dialog)

        btn_gen_pdf = QPushButton("📄 Générer PDF ▾")
        btn_gen_pdf.setStyleSheet(btn_style(COLORS.get("purple", "#7C3AED")))
        pdf_menu = QMenu(btn_gen_pdf)
        pdf_menu.addAction("✉️ Mise en demeure LRAR (Société → Débiteur)", lambda: self._generate_pdf("MISE_EN_DEMEURE"))
        pdf_menu.addAction("🤝 Protocole d'accord amiable / Reconnaissance de dette + Échéancier", lambda: self._generate_pdf("PROTOCOLE_ACCORD"))
        pdf_menu.addAction("📐 Décompte complet & Intérêts légaux BCT (8 %/an)", lambda: self._generate_pdf("DECOMPTE_INTERETS"))
        pdf_menu.addAction("🧾 Quittance de règlement", lambda: self._generate_pdf("QUITTANCE_PAIEMENT"))
        pdf_menu.addAction("🇫🇷 Attestation de paiement (FR)", lambda: self._generate_pdf("ATTESTATION_PAIEMENT_FR"))
        pdf_menu.addAction("🇹🇳 Attestation de paiement (AR — شهادة خلاص)", lambda: self._generate_pdf("ATTESTATION_PAIEMENT_AR"))
        pdf_menu.addAction("🌐 Attestation de paiement (Bilingue FR / AR)", lambda: self._generate_pdf("ATTESTATION_PAIEMENT_BILINGUE"))
        pdf_menu.addSeparator()
        pdf_menu.addAction("🏛️ Demande d'exploit / Sommation (Société → Huissier Notaire)", lambda: self._generate_pdf("SOMMATION_HUISSIER"))
        pdf_menu.addAction("📋 Bordereau de transmission & Mandat (Société → Recouvrement / Maître)", lambda: self._generate_pdf("BORDEREAU_TRANSMISSION"))
        pdf_menu.addAction("📊 Relevé de compte débiteur & Chronologie complète", lambda: self._generate_pdf("RELEVE_CHRONOLOGIE"))
        pdf_menu.addSeparator()
        pdf_menu.addAction("🏦 Chèques — Avis de régularisation Papillon de rejet (Art. 410 bis)", lambda: self._generate_pdf("AVIS_PAPILLON_REJET"))
        pdf_menu.addAction("🏛️ Chèques — Demande de CNP (ANR) & Suivi ARP à la Banque (Art. 410 ter)", lambda: self._generate_pdf("DEMANDE_CNP_BANQUE"))
        pdf_menu.addSeparator()
        pdf_menu.addAction("🧾 Traites — Avis de traite impayée & Mise en demeure (Société → Tiré)", lambda: self._generate_pdf("AVIS_TRAITE_IMPAYEE"))
        pdf_menu.addAction("⚖️ Traites — Demande de Protêt faute de paiement (Société → Huissier)", lambda: self._generate_pdf("PROTET_HUISSIER"))
        pdf_menu.addAction("📜 Traites — Dossier d'Injonction de payer (Société → Maître)", lambda: self._generate_pdf("INJONCTION_TRAITE"))
        btn_gen_pdf.setMenu(pdf_menu)

        btn_prev_a4 = QPushButton("🖨️ Aperçu A4 ▾")
        btn_prev_a4.setStyleSheet(btn_style(COLORS["success"]))
        prev_menu = QMenu(btn_prev_a4)
        prev_menu.addAction("✉️ Mise en demeure LRAR", lambda: self._generate_pdf("MISE_EN_DEMEURE", preview_only=True))
        prev_menu.addAction("🤝 Protocole d'accord amiable", lambda: self._generate_pdf("PROTOCOLE_ACCORD", preview_only=True))
        prev_menu.addAction("📐 Décompte & Intérêts BCT (8%)", lambda: self._generate_pdf("DECOMPTE_INTERETS", preview_only=True))
        prev_menu.addAction("🧾 Quittance de règlement", lambda: self._generate_pdf("QUITTANCE_PAIEMENT", preview_only=True))
        prev_menu.addAction("🇫🇷 Attestation de paiement (FR)", lambda: self._generate_pdf("ATTESTATION_PAIEMENT_FR", preview_only=True))
        prev_menu.addAction("🇹🇳 Attestation de paiement (AR)", lambda: self._generate_pdf("ATTESTATION_PAIEMENT_AR", preview_only=True))
        prev_menu.addAction("🌐 Attestation Bilingue FR / AR", lambda: self._generate_pdf("ATTESTATION_PAIEMENT_BILINGUE", preview_only=True))
        prev_menu.addSeparator()
        prev_menu.addAction("🏦 Avis Papillon de rejet (Art. 410 bis)", lambda: self._generate_pdf("AVIS_PAPILLON_REJET", preview_only=True))
        prev_menu.addAction("🏛️ Demande de CNP (ANR) à la Banque", lambda: self._generate_pdf("DEMANDE_CNP_BANQUE", preview_only=True))
        prev_menu.addAction("🧾 Avis de traite impayée", lambda: self._generate_pdf("AVIS_TRAITE_IMPAYEE", preview_only=True))
        prev_menu.addAction("⚖️ Demande de Protêt Huissier", lambda: self._generate_pdf("PROTET_HUISSIER", preview_only=True))
        prev_menu.addAction("📜 Dossier d'Injonction de payer", lambda: self._generate_pdf("INJONCTION_TRAITE", preview_only=True))
        prev_menu.addAction("📊 Relevé & Chronologie", lambda: self._generate_pdf("RELEVE_CHRONOLOGIE", preview_only=True))
        btn_prev_a4.setMenu(prev_menu)

        btn_open_doc = QPushButton("📂 Ouvrir")
        btn_open_doc.setStyleSheet(btn_style(COLORS["info"]))
        btn_open_doc.clicked.connect(self._open_selected_document)

        btn_del_doc = QPushButton("🗑️ Supprimer")
        btn_del_doc.setStyleSheet(btn_style(COLORS["danger"]))
        btn_del_doc.clicked.connect(self._delete_document)

        doc_tb.addWidget(btn_add_doc)
        doc_tb.addWidget(btn_paiements)
        doc_tb.addWidget(btn_interets)
        doc_tb.addWidget(btn_relance)
        doc_tb.addWidget(btn_email)
        doc_tb.addWidget(btn_gen_pdf)
        doc_tb.addWidget(btn_prev_a4)
        doc_tb.addWidget(btn_open_doc)
        doc_tb.addWidget(btn_del_doc)
        doc_tb.addStretch()
        docs_vl.addLayout(doc_tb)

        self._tbl_docs = QTableWidget(0, 8)
        self._tbl_docs.setHorizontalHeaderLabels([
            "Date", "Type de document", "Émetteur → Destinataire", "Référence",
            "Objet", "Montant", "Frais acte", "Pièce jointe",
        ])
        self._tbl_docs.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_docs.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tbl_docs.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_docs.verticalHeader().setVisible(False)
        self._tbl_docs.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_docs)
        self._tbl_docs.doubleClicked.connect(self._open_selected_document)
        docs_vl.addWidget(self._tbl_docs)

        splitter.addWidget(docs_box)
        splitter.setSizes([380, 320])
        vl.addWidget(splitter, 1)

        foot = QHBoxLayout()
        foot.addStretch()
        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(btn_style(COLORS.get("secondary", "#64748B")))
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

    def _selected_dossier_id(self) -> Optional[int]:
        r = self._tbl_dossiers.currentRow()
        return self._dossier_ids.get(r) if r >= 0 else None

    @Slot()
    def _load_dossiers(self):
        self._tbl_dossiers.setRowCount(0)
        self._dossier_ids.clear()
        self._tbl_docs.setRowCount(0)
        if not self.societe_id or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DossierRecouvrement
            q = session.query(DossierRecouvrement).filter_by(societe_id=self.societe_id)
            flt_st = str(self._cb_flt_statut.currentData() or "")
            if flt_st:
                q = q.filter(DossierRecouvrement.statut == flt_st)
            flt_int = str(self._cb_flt_int.currentData() or "")
            if flt_int:
                q = q.filter(DossierRecouvrement.type_intervenant == flt_int)
            rows = q.order_by(DossierRecouvrement.date_ouverture.desc(), DossierRecouvrement.id.desc()).all()

            kw = self._ed_search.text().strip().lower()
            actifs = 0
            tot_pr = tot_fr = tot_rec = tot_res = 0.0

            for d in rows:
                hay = " ".join(
                    str(x or "") for x in (
                        d.reference, d.debiteur_nom, d.debiteur_mf,
                        d.intervenant_nom, d.intervenant_qualite, d.notes,
                    )
                ).lower()
                if kw and kw not in hay:
                    continue

                if d.statut not in ("RECOUVRE", "IRRECOUVRABLE"):
                    actifs += 1
                tot_pr += float(d.montant_principal or 0.0)
                tot_fr += float(d.interets_retard or 0.0) + float(d.frais_recouvrement or 0.0)
                tot_rec += float(d.montant_recouvre or 0.0)
                tot_res += d.reste_a_recouvrer

                r = self._tbl_dossiers.rowCount()
                self._tbl_dossiers.insertRow(r)
                self._dossier_ids[r] = int(d.id)
                frais_int = round(float(d.interets_retard or 0.0) + float(d.frais_recouvrement or 0.0), 3)
                vals = [
                    d.reference or "",
                    d.date_ouverture or "",
                    d.debiteur_nom or "",
                    d.intervenant_nom or INTERVENANT_LABELS.get(d.type_intervenant or "INTERNE", ""),
                    INTERVENANT_LABELS.get(d.type_intervenant or "INTERNE", d.type_intervenant or ""),
                    _fmt_dt(d.montant_principal),
                    _fmt_dt(frais_int),
                    _fmt_dt(d.montant_recouvre),
                    _fmt_dt(d.reste_a_recouvrer),
                    STATUT_LABELS.get(d.statut or "AMIABLE", d.statut or ""),
                ]
                for c_idx, val in enumerate(vals):
                    it = QTableWidgetItem(val)
                    if c_idx in (5, 6, 7, 8):
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    elif c_idx in (0, 1, 9):
                        it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if c_idx == 8 and d.reste_a_recouvrer > 0.0:
                        it.setForeground(QColor(COLORS["danger"]))
                    self._tbl_dossiers.setItem(r, c_idx, it)

            self._kpi_actifs.setText(str(actifs))
            self._kpi_principal.setText(_fmt_dt(tot_pr))
            self._kpi_frais.setText(_fmt_dt(tot_fr))
            self._kpi_recouvre.setText(_fmt_dt(tot_rec))
            self._kpi_reste.setText(_fmt_dt(tot_res))

            if self._tbl_dossiers.rowCount() > 0:
                self._tbl_dossiers.selectRow(0)
        finally:
            session.close()

    @Slot()
    def _load_documents_for_selected(self):
        self._tbl_docs.setRowCount(0)
        self._doc_ids.clear()
        self._doc_paths.clear()
        if hasattr(self, "_lbl_alertes_jur"):
            self._lbl_alertes_jur.setVisible(False)
        if hasattr(self, "_lbl_wf_reco"):
            self._lbl_wf_reco.setVisible(False)
        did = self._selected_dossier_id()
        if did is None or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DocumentRecouvrement, DossierRecouvrement
            from recouvrement_juridique import analyser_alertes_dossier, get_workflow_recommendation
            dos_sel = session.get(DossierRecouvrement, did)
            docs = (
                session.query(DocumentRecouvrement)
                .filter_by(dossier_id=did)
                .order_by(DocumentRecouvrement.date_document.desc(), DocumentRecouvrement.id.desc())
                .all()
            )
            if dos_sel is not None:
                try:
                    ch_l = json.loads(getattr(dos_sel, "cheques_impayes_json", None) or "[]")
                except Exception:
                    ch_l = []
                try:
                    tr_l = json.loads(getattr(dos_sel, "traites_impayees_json", None) or "[]")
                except Exception:
                    tr_l = []
                try:
                    ech_l = json.loads(getattr(dos_sel, "echeancier_json", None) or "[]")
                except Exception:
                    ech_l = []

                from recouvrement_juridique import DEFAULT_WORKFLOW_DELAYS, load_recouvrement_params
                rec_params = load_recouvrement_params(self.societe_id)
                delays_only: dict[str, int] = {k: int(rec_params[k]) for k in DEFAULT_WORKFLOW_DELAYS if k in rec_params}
                reco = get_workflow_recommendation(
                    dos_sel, cheques=ch_l, traites=tr_l, echeancier=ech_l, documents=docs, delays=delays_only
                )
                self._refresh_workflow_bar(reco)

                if hasattr(self, "_lbl_alertes_jur"):
                    alertes = analyser_alertes_dossier(ch_l, tr_l, echeancier=ech_l)
                    if alertes:
                        self._lbl_alertes_jur.setText("\n".join(alertes))
                        self._lbl_alertes_jur.setVisible(True)
                    else:
                        self._lbl_alertes_jur.setVisible(False)
            for doc in docs:
                r = self._tbl_docs.rowCount()
                self._tbl_docs.insertRow(r)
                self._doc_ids[r] = int(doc.id)
                self._doc_paths[r] = str(doc.fichier_path or "")
                flow = f"{ACTEUR_LABELS.get(doc.emetteur, doc.emetteur)} → {ACTEUR_LABELS.get(doc.destinataire, doc.destinataire)}"
                fname = os.path.basename(doc.fichier_path) if doc.fichier_path else "—"
                vals = [
                    doc.date_document or "",
                    TYPE_DOC_LABELS.get(doc.type_document, doc.type_document),
                    flow,
                    doc.reference_piece or "—",
                    doc.objet or "",
                    _fmt_dt(doc.montant_concerne),
                    _fmt_dt(doc.frais_acte),
                    f"📎 {fname}" if doc.fichier_path else "—",
                ]
                for c_idx, val in enumerate(vals):
                    it = QTableWidgetItem(val)
                    if c_idx in (5, 6):
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    elif c_idx in (0, 3):
                        it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self._tbl_docs.setItem(r, c_idx, it)
        finally:
            session.close()

    def _check_doublons_avant_save(
        self, session, payload: dict[str, Any], exclude_dossier_id: Optional[int] = None
    ) -> bool:
        """Contrôle anti-doublon strict (N° titre + Banque + Débiteur) intra-dossier et inter-dossiers."""
        from models import DossierRecouvrement
        from recouvrement_juridique import normaliser_numero_cheque, verifier_doublon_titre

        existants = session.query(DossierRecouvrement).filter_by(societe_id=self.societe_id).all()
        deb = str(payload.get("debiteur_nom") or "")
        doublons_trouves: list[str] = []
        seen_local: set[tuple[str, str, str]] = set()
        for field, t_type in (("cheques_impayes_json", "CHEQUE"), ("traites_impayees_json", "TRAITE")):
            try:
                items = json.loads(payload.get(field) or "[]")
            except Exception:
                items = []
            for it in items:
                num_raw = it.get("numero")
                num_k = normaliser_numero_cheque(num_raw) if t_type == "CHEQUE" else str(num_raw or "").strip().lower()
                bq_k = str(it.get("banque") or "").strip().lower()
                if num_k:
                    sig_loc = (t_type, num_k, bq_k)
                    if sig_loc in seen_local:
                        doublons_trouves.append(
                            f"• {t_type} n° {num_k} ({it.get('banque') or '—'}) saisi en double dans ce même dossier"
                        )
                    else:
                        seen_local.add(sig_loc)
                dbl = verifier_doublon_titre(
                    existants, num_raw, it.get("banque"), deb,
                    exclude_dossier_id=exclude_dossier_id, type_titre=t_type,
                )
                for x in dbl:
                    doublons_trouves.append(
                        f"• {x['type_titre']} n° {x['numero']} ({x['banque'] or '—'}) déjà dans {x['reference']}"
                    )
        if doublons_trouves:
            styled_warning(
                self, "Doublon strict détecté (Anti-doublon)",
                "Impossible d'enregistrer : ce(s) titre(s) existe(nt) déjà pour ce débiteur et cette banque :\n\n"
                + "\n".join(doublons_trouves[:8]),
            )
            return False
        return True

    def _select_dossier_by_id(self, target_id: Optional[int]) -> None:
        if target_id is None:
            return
        for r_idx, d_id in self._dossier_ids.items():
            if d_id == target_id:
                self._tbl_dossiers.selectRow(r_idx)
                return

    def _apply_quick_filter(self, key: str) -> None:
        self._cb_flt_statut.blockSignals(True)
        self._cb_flt_int.blockSignals(True)
        try:
            self._cb_flt_statut.setCurrentIndex(0)
            self._cb_flt_int.setCurrentIndex(0)
            if key:
                idx_st = self._cb_flt_statut.findData(key)
                if idx_st >= 0:
                    self._cb_flt_statut.setCurrentIndex(idx_st)
                else:
                    idx_in = self._cb_flt_int.findData(key)
                    if idx_in >= 0:
                        self._cb_flt_int.setCurrentIndex(idx_in)
        finally:
            self._cb_flt_statut.blockSignals(False)
            self._cb_flt_int.blockSignals(False)
        self._load_dossiers()

    @Slot()
    def _open_dashboard(self):
        if not self.societe_id or not self.db_manager:
            return
        from recouvrement_p3_dialogs_qt import _DashboardRecouvrementDialog
        dlg = _DashboardRecouvrementDialog(self, self.db_manager, self.societe_id, on_filter_cb=self._apply_quick_filter)
        dlg.exec()

    @Slot()
    def _open_inventaire(self):
        if not self.societe_id or not self.db_manager:
            return
        from recouvrement_p3_dialogs_qt import _InventairePhysiqueDialog
        dlg = _InventairePhysiqueDialog(
            self, self.db_manager, self.societe_id,
            selected_dossier_id=self._selected_dossier_id(),
            preview_cb=self._preview_pdf_a4,
        )
        dlg.exec()
        if dlg.changed:
            self._load_dossiers()

    @Slot()
    def _open_remises_caisse(self):
        if not self.societe_id or not self.db_manager:
            return
        did = self._selected_dossier_id()
        if did is None:
            styled_warning(self, "Sélection requise", "Sélectionnez d'abord un dossier de recouvrement.")
            return
        from recouvrement_p3_dialogs_qt import _RemisesCaisseDialog
        dlg = _RemisesCaisseDialog(self, self.db_manager, self.societe_id, did, preview_cb=self._preview_pdf_a4)
        dlg.exec()
        if dlg.changed:
            self._load_dossiers()

    @Slot()
    def _open_recherche_globale(self):
        if not self.societe_id or not self.db_manager:
            return
        from recouvrement_p3_dialogs_qt import _RechercheGlobaleDialog
        dlg = _RechercheGlobaleDialog(self, self.db_manager, self.societe_id)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_dossier_id is not None:
            target_id = dlg.selected_dossier_id
            # Réinitialiser les filtres si besoin puis sélectionner le dossier
            self._ed_search.clear()
            self._cb_flt_statut.setCurrentIndex(0)
            self._cb_flt_int.setCurrentIndex(0)
            for r_idx, d_id in self._dossier_ids.items():
                if d_id == target_id:
                    self._tbl_dossiers.selectRow(r_idx)
                    break

    @Slot()
    def _open_audit_coherence(self):
        if not self.societe_id or not self.db_manager:
            return
        from recouvrement_p3_dialogs_qt import _AuditCoherenceDialog
        dlg = _AuditCoherenceDialog(self, self.db_manager, self.societe_id)
        dlg.exec()
        if dlg.changed:
            self._load_dossiers()

    @Slot()
    def _export_excel_portefeuille(self):
        if not self.societe_id or not self.db_manager:
            return
        out_path, _ = QFileDialog.getSaveFileName(
            self, "Exporter le portefeuille Recouvrement & Balance âgée (Excel)",
            f"portefeuille_recouvrement_{date.today().strftime('%Y%m%d')}.xlsx",
            "Excel (*.xlsx)",
        )
        if not out_path:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DossierRecouvrement, Societe
            from recouvrement_juridique import exporter_portefeuille_recouvrement_excel
            soc: Any = session.get(Societe, self.societe_id)
            soc_nom = str(getattr(soc, "raison_sociale", None) or "")
            dossiers = session.query(DossierRecouvrement).filter_by(societe_id=self.societe_id).all()
            exporter_portefeuille_recouvrement_excel(out_path, dossiers, societe_nom=soc_nom)
            styled_info(self, "Export Excel réussi ✅", f"Portefeuille & Balance âgée enregistrés :\n{out_path}")
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_path)))
        except Exception as e:
            styled_critical(self, "Erreur Export Excel", str(e))
        finally:
            session.close()

    @Slot()
    def _open_parametres(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        from recouvrement_p3_dialogs_qt import _ParametresRecouvrementDialog
        dlg = _ParametresRecouvrementDialog(self, societe_id=self.societe_id)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.saved:
            self._load_documents_for_selected()

    @Slot()
    def _open_file_appels(self):
        if not self.societe_id or not self.db_manager:
            return
        from recouvrement_p3_dialogs_qt import _FileAppelsDialog
        dlg = _FileAppelsDialog(self, self.db_manager, self.societe_id)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_dossier_id is not None:
            self._apply_quick_filter("")
            self._select_dossier_by_id(dlg.selected_dossier_id)

    @Slot()
    def _open_actions_lot(self):
        if not self.societe_id or not self.db_manager:
            return
        from recouvrement_p3_dialogs_qt import _ActionsParLotDialog
        dlg = _ActionsParLotDialog(self, self.db_manager, self.societe_id, preview_cb=self._preview_pdf_a4)
        dlg.exec()
        if dlg.changed:
            self._load_dossiers()

    @Slot()
    def _import_excel_titres(self):
        from compat_bridge import require_write
        if not require_write(self) or not self.societe_id or not self.db_manager:
            return
        xlsx_path, _ = QFileDialog.getOpenFileName(
            self, "Importer un fichier Excel de chèques / traites impayés", "", "Excel (*.xlsx)"
        )
        if not xlsx_path:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from recouvrement_juridique import importer_titres_impayes_excel
            res = importer_titres_impayes_excel(xlsx_path, self.societe_id, session)
            session.commit()
            self._load_dossiers()
            msg = (
                f"• Dossiers créés : {res['dossiers_crees']}\n"
                f"• Titres importés : {res['titres_importes']}\n"
                f"• Doublons ignorés : {res['doublons_ignores']}"
            )
            if res["erreurs"]:
                msg += "\n\nAlertes :\n" + "\n".join(res["erreurs"][:5])
            styled_info(self, "Import Excel Recouvrement ✅", msg)
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur Import Excel", str(e))
        finally:
            session.close()

    @Slot()
    def _export_rapport_mensuel_pdf(self):
        if not self.societe_id or not self.db_manager:
            return
        out_path, _ = QFileDialog.getSaveFileName(
            self, "Enregistrer le Rapport Mensuel & État Comptable PDF",
            f"rapport_mensuel_recouvrement_{date.today().strftime('%Y%m')}.pdf", "PDF (*.pdf)",
        )
        if not out_path:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DossierRecouvrement, Societe
            from recouvrement_pdf_qt import generer_rapport_mensuel_recouvrement_pdf
            soc: Any = session.get(Societe, self.societe_id)
            dossiers = session.query(DossierRecouvrement).filter_by(societe_id=self.societe_id).all()
            if soc is None:
                return
            generer_rapport_mensuel_recouvrement_pdf(out_path, soc, dossiers)
            styled_info(self, "Rapport Mensuel PDF généré ✅", f"Enregistré :\n{out_path}")
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_path)))
        except Exception as e:
            styled_critical(self, "Erreur Rapport PDF", str(e))
        finally:
            session.close()

    @Slot()
    def _open_email_dialog(self):
        did = self._selected_dossier_id()
        if did is None or not self.societe_id or not self.db_manager:
            styled_warning(self, "Sélection requise", "Sélectionnez d'abord un dossier de recouvrement.")
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DossierRecouvrement, Societe
            dos: Any = session.get(DossierRecouvrement, did)
            soc: Any = session.get(Societe, self.societe_id)
            if dos is None or soc is None:
                return
            session.expunge(dos)
            session.expunge(soc)
        finally:
            session.close()

        r_doc = self._tbl_docs.currentRow()
        sel_pdf = self._doc_paths.get(r_doc, "") if r_doc >= 0 else ""
        from recouvrement_p3_dialogs_qt import _EmailRecouvrementDialog
        dlg = _EmailRecouvrementDialog(self, soc, dos, pdf_path=sel_pdf)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.log_requested:
            from compat_bridge import require_write
            if not require_write(self):
                return
            session = self.db_manager.get_session()
            if not session:
                return
            try:
                from models import DocumentRecouvrement, DossierRecouvrement
                dos_u: Any = session.get(DossierRecouvrement, did)
                if dos_u is None:
                    return
                session.add(DocumentRecouvrement(
                    dossier_id=did,
                    societe_id=self.societe_id,
                    date_document=date.today().isoformat(),
                    type_document="RELANCE_AMIABLE",
                    emetteur="SOCIETE",
                    destinataire=dlg.final_dest_role,
                    reference_piece=f"EMAIL:{dlg.final_to[:80]}",
                    objet=dlg.final_subject or f"E-mail envoyé ({dos_u.reference})",
                    montant_concerne=dos_u.reste_a_recouvrer,
                    fichier_path=dlg.final_pdf or None,
                    notes=dlg.final_body[:1500],
                ))
                dos_u.date_derniere_action = date.today().isoformat()
                session.commit()
                self._load_documents_for_selected()
                styled_info(self, "E-mail journalisé ✅", "L'envoi e-mail a été enregistré dans le dossier.")
            except Exception as e:
                session.rollback()
                styled_critical(self, "Erreur journalisation e-mail", str(e))
            finally:
                session.close()

    @Slot()
    def _add_dossier(self):
        from compat_bridge import require_write
        if not require_write(self) or not self.societe_id:
            return
        dlg = _DossierRecouvrementEditDialog(self, self.db_manager, self.societe_id)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_data:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DossierRecouvrement
            if not self._check_doublons_avant_save(session, dlg.result_data):
                return
            d = DossierRecouvrement(societe_id=self.societe_id, **dlg.result_data)
            session.add(d)
            session.commit()
            self._load_dossiers()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    @Slot()
    def _edit_dossier(self):
        from compat_bridge import require_write
        if not require_write(self) or not self.societe_id:
            return
        did = self._selected_dossier_id()
        if did is None:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DossierRecouvrement
            d_snap: Any = session.get(DossierRecouvrement, did)
            if d_snap is None:
                return
            session.expunge(d_snap)
        finally:
            session.close()

        dlg = _DossierRecouvrementEditDialog(self, self.db_manager, self.societe_id, dossier=d_snap)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_data:
            return

        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DossierRecouvrement
            d: Any = session.get(DossierRecouvrement, did)
            if d is None:
                return
            if not self._check_doublons_avant_save(session, dlg.result_data, exclude_dossier_id=did):
                return
            for k, v in dlg.result_data.items():
                setattr(d, k, v)
            session.commit()
            self._load_dossiers()
            self._select_dossier_by_id(did)
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    @Slot()
    def _delete_dossier(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        did = self._selected_dossier_id()
        if did is None:
            return
        if not styled_question(self, "Confirmation", "Supprimer définitivement ce dossier de recouvrement et toutes ses pièces ?"):
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DossierRecouvrement
            d = session.get(DossierRecouvrement, did)
            if d is not None:
                session.delete(d)
                session.commit()
            self._load_dossiers()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    @Slot()
    def _add_document(self):
        from compat_bridge import require_write
        if not require_write(self) or not self.societe_id:
            return
        did = self._selected_dossier_id()
        if did is None:
            styled_warning(self, "Sélection requise", "Sélectionnez d'abord un dossier de recouvrement.")
            return
        dlg = _DocumentRecouvrementEditDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_data:
            return
        payload = dict(dlg.result_data)
        add_frais = bool(payload.pop("add_frais_to_dossier", False))
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DocumentRecouvrement, DossierRecouvrement
            dos = session.get(DossierRecouvrement, did)
            if dos is None:
                return
            doc = DocumentRecouvrement(dossier_id=did, societe_id=self.societe_id, **payload)
            session.add(doc)
            dos.date_derniere_action = payload["date_document"]
            if add_frais and float(payload.get("frais_acte") or 0.0) > 0.0:
                dos.frais_recouvrement = round(
                    float(dos.frais_recouvrement or 0.0) + float(payload["frais_acte"]), 3
                )
            session.commit()
            self._load_dossiers()
            self._select_dossier_by_id(did)
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    @Slot()
    def _delete_document(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        r = self._tbl_docs.currentRow()
        doc_id = self._doc_ids.get(r) if r >= 0 else None
        if doc_id is None:
            return
        if not styled_question(self, "Confirmation", "Supprimer cette pièce de l'historique ?"):
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DocumentRecouvrement
            doc = session.get(DocumentRecouvrement, doc_id)
            if doc is not None:
                session.delete(doc)
                session.commit()
            self._load_documents_for_selected()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    @Slot()
    def _open_selected_document(self):
        r = self._tbl_docs.currentRow()
        if r < 0:
            return
        fpath = self._doc_paths.get(r, "")
        if not fpath or not os.path.exists(fpath):
            styled_info(self, "Aucune pièce jointe", "Aucun fichier PDF/image n'est rattaché (ou le fichier a été déplacé).")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(fpath)))

    def _preview_pdf_a4(self, pdf_path: str) -> bool:
        """Affiche un aperçu avant impression A4 natif (`QPrintPreviewDialog`) du PDF généré.
        Retourne `True` si l'aperçu modal synchrone a été affiché (le fichier temporaire peut être supprimé),
        ou `False` en cas de fallback asynchrone via `QDesktopServices.openUrl`."""
        try:
            import fitz
            from PySide6.QtGui import QImage, QPainter, QPageSize
            from PySide6.QtPrintSupport import QPrinter, QPrintPreviewDialog

            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
            printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))

            def _render(p: QPrinter):
                pdf_doc = fitz.open(pdf_path)
                painter = QPainter(p)
                try:
                    rect = p.pageRect(QPrinter.Unit.DevicePixel)
                    for i, page in enumerate(pdf_doc):
                        if i > 0:
                            p.newPage()
                        pix = page.get_pixmap(dpi=150, alpha=False)
                        buf = pix.samples
                        img = QImage(buf, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
                        scaled = img.scaled(
                            int(rect.width()), int(rect.height()),
                            Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation,
                        )
                        painter.drawImage(0, 0, scaled)
                finally:
                    painter.end()
                    pdf_doc.close()

            dlg = QPrintPreviewDialog(printer, self)
            dlg.setWindowTitle("🖨️ Aperçu avant impression A4 — Recouvrement")
            dlg.resize(980, 760)
            dlg.paintRequested.connect(_render)
            dlg.exec()
            return True
        except Exception as e:
            logger.warning(f"_preview_pdf_a4 fallback: {e}")
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(pdf_path)))
            return False

    def _refresh_workflow_bar(self, reco: dict[str, Any]) -> None:
        from recouvrement_juridique import WORKFLOW_STEPS
        cur_step = str(reco.get("current_step") or "IMPAYE")
        rec_step = str(reco.get("recommended_step") or cur_step)
        order = [s[0] for s in WORKFLOW_STEPS]
        cur_idx = order.index(cur_step) if cur_step in order else 0

        for idx, (code, lbl, _st) in enumerate(WORKFLOW_STEPS):
            btn = self._wf_buttons.get(code)
            if btn is None:
                continue
            if code == cur_step:
                btn.setText(f"● {lbl}")
                btn.setStyleSheet(
                    "QPushButton { background-color: #1D4ED8; color: white; font-weight: 700; "
                    "border: 2px solid #1E3A8A; border-radius: 6px; padding: 4px 8px; }"
                )
            elif code == rec_step and rec_step != cur_step:
                btn.setText(f"⭐ {lbl}")
                btn.setStyleSheet(
                    "QPushButton { background-color: #FEF3C7; color: #92400E; font-weight: 700; "
                    "border: 2px solid #F59E0B; border-radius: 6px; padding: 4px 8px; }"
                    "QPushButton:hover { background-color: #FDE68A; }"
                )
            elif idx < cur_idx:
                btn.setText(f"✓ {lbl}")
                btn.setStyleSheet(
                    "QPushButton { background-color: #DCFCE7; color: #166534; font-weight: 600; "
                    "border: 1px solid #86EFAC; border-radius: 6px; padding: 4px 8px; }"
                    "QPushButton:hover { background-color: #BBF7D0; }"
                )
            else:
                btn.setText(lbl)
                btn.setStyleSheet(
                    "QPushButton { background-color: #F1F5F9; color: #475569; font-weight: 500; "
                    "border: 1px solid #CBD5E1; border-radius: 6px; padding: 4px 8px; }"
                    "QPushButton:hover { background-color: #E2E8F0; }"
                )

        if hasattr(self, "_lbl_wf_reco"):
            urg = str(reco.get("urgency") or "OK")
            icon = "🚨" if urg == "CRITICAL" else ("⚡" if urg == "HIGH" else ("💡" if urg in ("MEDIUM", "LOW") else "✅"))
            self._lbl_wf_reco.setText(
                f"{icon} Recommandation ({reco.get('jours_depuis_impaye', 0)} j) : "
                f"{reco.get('reason', '')}  —  [Action : {reco.get('action_label', '')}]"
            )
            if urg == "CRITICAL":
                self._lbl_wf_reco.setStyleSheet(
                    "background-color: #FEE2E2; color: #991B1B; border: 1px solid #EF4444; "
                    "border-radius: 6px; padding: 5px 10px; font-weight: 700; font-size: 8.5pt;"
                )
            elif urg == "HIGH":
                self._lbl_wf_reco.setStyleSheet(
                    "background-color: #FFEDD5; color: #9A3412; border: 1px solid #F97316; "
                    "border-radius: 6px; padding: 5px 10px; font-weight: 600; font-size: 8.5pt;"
                )
            else:
                self._lbl_wf_reco.setStyleSheet(
                    "background-color: #EFF6FF; color: #1E40AF; border: 1px solid #93C5FD; "
                    "border-radius: 6px; padding: 5px 10px; font-weight: 600; font-size: 8.5pt;"
                )
            self._lbl_wf_reco.setVisible(True)

    def _on_workflow_step_clicked(self, step_code: str) -> None:
        from compat_bridge import require_write
        if not require_write(self):
            return
        did = self._selected_dossier_id()
        if did is None or not self.db_manager:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DossierRecouvrement
            from recouvrement_juridique import advance_workflow_step
            dos: Any = session.get(DossierRecouvrement, did)
            if dos is None:
                return
            advance_workflow_step(dos, step_code)
            session.commit()
            self._load_dossiers()
            self._select_dossier_by_id(did)
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur workflow", str(e))
        finally:
            session.close()

    def _collect_titres_choices(self, dos: Any, session) -> list[str]:
        choices: list[str] = []
        try:
            for ch in json.loads(getattr(dos, "cheques_impayes_json", None) or "[]"):
                choices.append(f"Chèque n° {ch.get('numero', '')} ({_fmt_dt(ch.get('montant'))})")
        except Exception:
            pass
        try:
            for tr in json.loads(getattr(dos, "traites_impayees_json", None) or "[]"):
                choices.append(f"Traite n° {tr.get('numero', '')} ({_fmt_dt(tr.get('montant'))})")
        except Exception:
            pass
        try:
            fv_ids = json.loads(getattr(dos, "facture_vente_ids_json", None) or "[]")
            if fv_ids:
                from models import FactureVente
                for fv in session.query(FactureVente).filter(
                    FactureVente.societe_id == self.societe_id, FactureVente.id.in_(fv_ids)
                ).all():
                    choices.append(f"Facture {fv.facture_numero or f'#{fv.id}'}")
        except Exception:
            pass
        return choices

    @Slot()
    def _open_paiements_echeancier(self):
        from compat_bridge import require_write
        if not require_write(self) or not self.societe_id or not self.db_manager:
            return
        did = self._selected_dossier_id()
        if did is None:
            styled_warning(self, "Sélection requise", "Sélectionnez d'abord un dossier de recouvrement.")
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DossierRecouvrement
            dos: Any = session.get(DossierRecouvrement, did)
            if dos is None:
                return
            titres = self._collect_titres_choices(dos, session)
            session.expunge(dos)
        finally:
            session.close()

        dlg = _PaiementsEcheancierDialog(
            self,
            self.db_manager,
            self.societe_id,
            dos,
            titres,
            on_generate_pdf_cb=self._generate_pdf,
        )
        dlg.exec()
        if dlg.changed:
            self._load_dossiers()
            self._select_dossier_by_id(did)

    @Slot()
    def _open_decompte_interets(self):
        did = self._selected_dossier_id()
        if did is None or not self.societe_id or not self.db_manager:
            styled_warning(self, "Sélection requise", "Sélectionnez d'abord un dossier de recouvrement.")
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DossierRecouvrement, FactureVente
            from recouvrement_juridique import calculer_decompte_complet_dossier, load_recouvrement_params
            rec_p = load_recouvrement_params(self.societe_id)
            taux_bct = float(rec_p.get("taux_bct_pct", 8.0)) / 100.0
            dos: Any = session.get(DossierRecouvrement, did)
            if dos is None:
                return
            dos_ref = str(dos.reference or "")
            ch_l = json.loads(getattr(dos, "cheques_impayes_json", None) or "[]")
            tr_l = json.loads(getattr(dos, "traites_impayees_json", None) or "[]")
            pay_l = json.loads(getattr(dos, "paiements_json", None) or "[]")
            fv_ids = json.loads(getattr(dos, "facture_vente_ids_json", None) or "[]")
            factures = (
                session.query(FactureVente)
                .filter(FactureVente.societe_id == self.societe_id, FactureVente.id.in_(fv_ids))
                .all()
                if fv_ids else []
            )
            dec = calculer_decompte_complet_dossier(
                principal_dossier=float(dos.montant_principal or 0.0),
                frais_dossier=float(dos.frais_recouvrement or 0.0),
                date_ouverture=dos.date_ouverture,
                cheques=ch_l,
                traites=tr_l,
                factures=factures,
                paiements=pay_l,
                taux_annuel=taux_bct,
                recouvre_dossier=float(dos.montant_recouvre or 0.0),
                remises_dossier=float(getattr(dos, "remises_accordees", 0.0) or 0.0),
            )
        finally:
            session.close()

        dlg = _DecompteInteretsDialog(self, dec, dossier_ref=dos_ref)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.apply_requested:
            from compat_bridge import require_write
            if not require_write(self):
                return
            session = self.db_manager.get_session()
            if not session:
                return
            try:
                from models import DossierRecouvrement
                dos_u: Any = session.get(DossierRecouvrement, did)
                if dos_u is not None:
                    dos_u.interets_retard = round(float(dec["interets_bct"]), 3)
                    dos_u.frais_recouvrement = round(float(dec["frais_total"]), 3)
                    dos_u.date_derniere_action = date.today().isoformat()
                    session.commit()
                    self._load_dossiers()
                    self._select_dossier_by_id(did)
                    styled_info(self, "Intérêts BCT appliqués ✅", f"Intérêts légaux mis à jour : {_fmt_dt(dec['interets_bct'])}.")
            except Exception as e:
                session.rollback()
                styled_critical(self, "Erreur décompte", str(e))
            finally:
                session.close()

    @Slot()
    def _open_relance_message(self):
        did = self._selected_dossier_id()
        if did is None or not self.societe_id or not self.db_manager:
            styled_warning(self, "Sélection requise", "Sélectionnez d'abord un dossier de recouvrement.")
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import DossierRecouvrement, Societe
            dos: Any = session.get(DossierRecouvrement, did)
            soc: Any = session.get(Societe, self.societe_id)
            if dos is None or soc is None:
                return
            titres = self._collect_titres_choices(dos, session)
            titres_resume = ", ".join(titres[:4]) + ("…" if len(titres) > 4 else "")
            session.expunge(dos)
            session.expunge(soc)
        finally:
            session.close()

        dlg = _RelanceMessageDialog(self, soc, dos, titres_resume=titres_resume)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.log_requested:
            from compat_bridge import require_write
            if not require_write(self):
                return
            session = self.db_manager.get_session()
            if not session:
                return
            try:
                from models import DocumentRecouvrement, DossierRecouvrement
                dos_u: Any = session.get(DossierRecouvrement, did)
                if dos_u is None:
                    return
                session.add(DocumentRecouvrement(
                    dossier_id=did,
                    societe_id=self.societe_id,
                    date_document=date.today().isoformat(),
                    type_document="RELANCE_AMIABLE",
                    emetteur="SOCIETE",
                    destinataire="DEBITEUR",
                    reference_piece=dlg.final_canal,
                    objet=f"Relance {dlg.final_canal} envoyée ({dos_u.reference})",
                    montant_concerne=dos_u.reste_a_recouvrer,
                    notes=dlg.final_message[:1500],
                ))
                dos_u.date_derniere_action = date.today().isoformat()
                session.commit()
                self._load_documents_for_selected()
                styled_info(self, "Relance journalisée ✅", "La relance a été enregistrée dans l'historique du dossier.")
            except Exception as e:
                session.rollback()
                styled_critical(self, "Erreur relance", str(e))
            finally:
                session.close()

    def _generate_pdf(
        self,
        modele: str,
        preview_only: bool = False,
        paiement_cible: Optional[dict[str, Any]] = None,
        societe_emettrice_id: Optional[int] = None,
    ):
        did = self._selected_dossier_id()
        if did is None or not self.societe_id or not self.db_manager:
            styled_warning(self, "Sélection requise", "Sélectionnez d'abord un dossier de recouvrement.")
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            import re as _re
            import tempfile
            from models import DocumentRecouvrement, DossierRecouvrement, FactureVente, Societe
            from recouvrement_juridique import classify_motif_rejet
            dos: Any = session.get(DossierRecouvrement, did)
            soc: Any = session.get(Societe, self.societe_id)
            if dos is None or soc is None:
                return
            # Garde-fou strict : vérifier la présence de chèques éligibles pour Papillon vs CNP Banque
            if modele in ("AVIS_PAPILLON_REJET", "DEMANDE_CNP_BANQUE"):
                try:
                    ch_all = json.loads(getattr(dos, "cheques_impayes_json", None) or "[]")
                except Exception:
                    ch_all = []
                if modele == "AVIS_PAPILLON_REJET":
                    elig_ch = [c for c in ch_all if classify_motif_rejet(c.get("motif_rejet"))["est_vice_forme"]]
                    if not elig_ch:
                        styled_warning(
                            self, "Aucun chèque en Papillon de rejet",
                            "Ce dossier ne contient aucun chèque rejeté pour vice de forme (Art. 410 bis / Papillon de rejet).",
                        )
                        return
                else:
                    elig_ch = [c for c in ch_all if classify_motif_rejet(c.get("motif_rejet"))["requires_cnp"]]
                    if not elig_ch:
                        styled_warning(
                            self, "Aucun chèque soumis à CNP (ANR)",
                            "Ce dossier ne contient aucun chèque soumis à Certificat de Non-Paiement (Art. 410 ter).",
                        )
                        return
            safe_ref = _re.sub(r"[^A-Za-z0-9._-]", "_", dos.reference or "dossier")
            if preview_only:
                tmp_f = tempfile.NamedTemporaryFile(prefix=f"preview_{modele.lower()}_{safe_ref}_", suffix=".pdf", delete=False)
                out_path = tmp_f.name
                tmp_f.close()
            else:
                default_name = f"{modele.lower()}_{safe_ref}_{date.today().strftime('%Y%m%d')}.pdf"
                out_path, _ = QFileDialog.getSaveFileName(self, "Enregistrer le document PDF", default_name, "PDF (*.pdf)")
                if not out_path:
                    return
            fv_ids: list[int] = []
            try:
                fv_ids = json.loads(dos.facture_vente_ids_json or "[]")
            except Exception:
                fv_ids = []
            factures = (
                session.query(FactureVente)
                .filter(FactureVente.societe_id == self.societe_id, FactureVente.id.in_(fv_ids))
                .all()
                if fv_ids else []
            )
            docs = (
                session.query(DocumentRecouvrement)
                .filter_by(dossier_id=did)
                .order_by(DocumentRecouvrement.date_document, DocumentRecouvrement.id)
                .all()
            )
            soc_em: Any = session.get(Societe, societe_emettrice_id) if societe_emettrice_id else soc
            generer_document_recouvrement_pdf(
                out_path,
                modele,
                soc,
                dos,
                factures=factures,
                documents=docs,
                paiement_cible=paiement_cible,
                societe_emettrice=soc_em,
            )
            if preview_only:
                sync_shown = False
                try:
                    sync_shown = self._preview_pdf_a4(out_path)
                finally:
                    if sync_shown:
                        try:
                            os.remove(out_path)
                        except OSError:
                            pass
                return

            # Journaliser automatiquement la pièce générée dans le dossier (si droit écriture)
            from compat_bridge import get_current_user
            from permissions_manager import can_write
            if can_write(get_current_user()):
                map_meta = {
                    "MISE_EN_DEMEURE": ("MISE_EN_DEMEURE", "DEBITEUR", f"Mise en demeure LRAR ({dos.reference})"),
                    "PROTOCOLE_ACCORD": ("PROTOCOLE_ACCORD", "DEBITEUR", f"Protocole d'accord amiable & Échéancier ({dos.reference})"),
                    "SOMMATION_HUISSIER": ("SOMMATION_HUISSIER", "HUISSIER", f"Demande d'exploit / Sommation ({dos.reference})"),
                    "BORDEREAU_TRANSMISSION": (
                        "MANDAT_AVOCAT" if dos.type_intervenant == "AVOCAT" else "BORDEREAU_RECOUVREMENT",
                        dos.type_intervenant if dos.type_intervenant in ("AVOCAT", "HUISSIER", "SOCIETE_RECOUVREMENT") else "SOCIETE_RECOUVREMENT",
                        f"Bordereau de transmission & Mandat ({dos.reference})",
                    ),
                    "RELEVE_CHRONOLOGIE": ("AUTRE", "DEBITEUR", f"Relevé de compte & Chronologie ({dos.reference})"),
                    "AVIS_PAPILLON_REJET": ("AVIS_PAPILLON_REJET", "DEBITEUR", f"Avis de régularisation Papillon de rejet ({dos.reference})"),
                    "DEMANDE_CNP_BANQUE": ("DEMANDE_CNP_BANQUE", "BANQUE", f"Demande de CNP (ANR) & suivi ARP ({dos.reference})"),
                    "AVIS_TRAITE_IMPAYEE": ("AVIS_REJET_BANQUE", "DEBITEUR", f"Avis de traite impayée & Mise en demeure ({dos.reference})"),
                    "PROTET_HUISSIER": ("PROTET_HUISSIER", "HUISSIER", f"Demande de protêt faute de paiement ({dos.reference})"),
                    "INJONCTION_TRAITE": ("REQUETE_INJONCTION", "AVOCAT", f"Dossier d'injonction de payer sur traite impayée ({dos.reference})"),
                    "DECOMPTE_INTERETS": ("DECOMPTE_INTERETS", "DEBITEUR", f"Décompte complet & Intérêts légaux BCT 8% ({dos.reference})"),
                    "QUITTANCE_PAIEMENT": ("QUITTANCE_PAIEMENT", "DEBITEUR", f"Quittance de règlement ({dos.reference})"),
                    "ATTESTATION_PAIEMENT_FR": ("ATTESTATION_PAIEMENT", "DEBITEUR", f"Attestation de paiement FR ({dos.reference})"),
                    "ATTESTATION_PAIEMENT_AR": ("ATTESTATION_PAIEMENT", "DEBITEUR", f"Attestation de paiement AR ({dos.reference})"),
                    "ATTESTATION_PAIEMENT_BILINGUE": ("ATTESTATION_PAIEMENT", "DEBITEUR", f"Attestation de paiement Bilingue FR/AR ({dos.reference})"),
                }
                tdoc, dest_a, obj_t = map_meta.get(modele, ("AUTRE", "DEBITEUR", f"Document {modele}"))
                session.add(DocumentRecouvrement(
                    dossier_id=did,
                    societe_id=self.societe_id,
                    date_document=date.today().isoformat(),
                    type_document=tdoc,
                    emetteur="SOCIETE",
                    destinataire=dest_a,
                    reference_piece=dos.reference,
                    objet=obj_t,
                    montant_concerne=dos.reste_a_recouvrer,
                    fichier_path=out_path,
                ))
                dos.date_derniere_action = date.today().isoformat()
                session.commit()
                self._load_documents_for_selected()

            styled_info(self, "PDF généré ✅", f"Document enregistré :\n{out_path}")
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(out_path)))
        except Exception as e:
            session.rollback()
            logger.error(f"_generate_pdf: {e}", exc_info=True)
            styled_critical(self, "Erreur PDF", str(e))
        finally:
            session.close()
