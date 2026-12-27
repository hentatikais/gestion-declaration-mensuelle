# -*- coding: utf-8 -*-
# tej_loyers_dialog_qt.py
"""
Dialogue indépendant d'export XML TEJ dédié aux retenues à la source sur loyers.
Extrait de export_tej.py pour alléger le module principal.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QRadioButton,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

import msgbox_qt
from constants import MOIS_NOMS
from theme_qt import COLORS

def styled_info(*args, **kwargs):
    return msgbox_qt.styled_info(*args, **kwargs)

def styled_warning(*args, **kwargs):
    return msgbox_qt.styled_warning(*args, **kwargs)

def styled_critical(*args, **kwargs):
    return msgbox_qt.styled_critical(*args, **kwargs)

def styled_question(*args, **kwargs):
    return msgbox_qt.styled_question(*args, **kwargs)

from export_tej import (
    TejXmlExporter,
    parse_matricule_fiscal,
    sanitize_tej_ref,
    sanitize_tej_text,
)

logger = logging.getLogger(__name__)


# ==================== DIALOGUE INDÉPENDANT EXPORT TEJ LOYERS ====================

class TejLoyersExportDialog(QDialog):
    """Formulaire indépendant d'exportation XML TEJ dédié aux retenues à la source sur loyers
    (Codes DGI 4 / 5 -> RS1_000002 ; Code 11 hôtels -> RS1_000001).
    """

    def __init__(self, parent: Optional[QWidget], db_manager, declaration_id: int):
        super().__init__(parent)
        self.db_manager = db_manager
        self.declaration_id = declaration_id
        self.exporter = TejXmlExporter(db_manager)
        self.loyers_data: List[Dict[str, Any]] = []
        self.generated_xml: Optional[str] = None
        self._block_signals: bool = False
        self._societe_id: Optional[int] = None

        self.setWindowTitle("🏢 Export TEJ (XML) — Retenues sur Loyers")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.resize(1040, 680)
        self.setModal(True)

        self._build_ui()
        self._load_data()

    def _build_ui(self) -> None:
        vl = QVBoxLayout(self)
        vl.setSpacing(10)
        vl.setContentsMargins(14, 14, 14, 14)

        hdr = QGroupBox("🏢 Référence de dépôt TEJ — Retenues sur Loyers")
        hl = QHBoxLayout(hdr)
        self._lbl_info = QLabel("Chargement de la déclaration…")
        self._lbl_info.setStyleSheet(f"font-size: 10pt; font-weight: bold; color: {COLORS['text_primary']};")
        hl.addWidget(self._lbl_info, stretch=1)

        hl.addWidget(QLabel("Acte de dépôt :"))
        self._bg_acte = QButtonGroup(self)
        self._rb_initial = QRadioButton("0 - Initial")
        self._rb_initial.setChecked(True)
        self._rb_rectif = QRadioButton("1 - Rectificatif")
        self._bg_acte.addButton(self._rb_initial, 0)
        self._bg_acte.addButton(self._rb_rectif, 1)
        self._rb_initial.toggled.connect(self._on_acte_changed)
        self._rb_rectif.toggled.connect(self._on_acte_changed)

        self._cb_rectif_action = QComboBox()
        self._cb_rectif_action.addItem("➕ Ajouter (<AjouterCertificats>)", userData="Ajouter")
        self._cb_rectif_action.addItem("✏️ Modifier (<ModifierCertificats>)", userData="Modifier")
        self._cb_rectif_action.addItem("🗑️ Supprimer (<SupprimerCertificats>)", userData="Supprimer")
        self._cb_rectif_action.setVisible(False)
        self._cb_rectif_action.currentIndexChanged.connect(self._regenerate_preview)

        hl.addWidget(self._rb_initial)
        hl.addWidget(self._rb_rectif)
        hl.addWidget(self._cb_rectif_action)
        vl.addWidget(hdr)

        self._tabs = QTabWidget()

        # Onglet 1 : Tableau des loyers
        w_tbl = QWidget()
        vt = QVBoxLayout(w_tbl)
        vt.setContentsMargins(6, 8, 6, 6)
        self._lbl_summary = QLabel("")
        self._lbl_summary.setStyleSheet(f"font-weight: 600; color: {COLORS['primary']};")
        vt.addWidget(self._lbl_summary)

        self._table = QTableWidget(0, 10)
        self._table.setHorizontalHeaderLabels([
            "✅", "Local / Contrat", "Bailleur", "MF / CIN",
            "Base HT (D)", "TVA %", "Taux RS %", "Montant RS (D)",
            "📅 Date Paiement", "📝 N° Déclarant",
        ])
        hv = self._table.horizontalHeader()
        hv.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hv.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hv.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for ci in (3, 4, 5, 6, 7, 8, 9):
            hv.setSectionResizeMode(ci, QHeaderView.ResizeMode.ResizeToContents)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        self._table.itemChanged.connect(self._on_item_changed)
        self._table.cellDoubleClicked.connect(self._on_double_clicked)
        self._table.setToolTip(
            "Colonnes jaunes : éditables (Base HT, TVA %, Taux RS %, Date Paiement, N° Déclarant).\n"
            "Double-cliquez sur le bailleur pour ouvrir sa fiche tiers."
        )
        vt.addWidget(self._table, stretch=1)
        self._tabs.addTab(w_tbl, "🏢 Loyers à déclarer")

        # Onglet 2 : XML
        w_xml = QWidget()
        vx = QVBoxLayout(w_xml)
        self._xml_view = QTextEdit()
        self._xml_view.setReadOnly(True)
        self._xml_view.setFontFamily("Consolas, Courier New, monospace")
        self._xml_view.setStyleSheet("background-color: #1e293b; color: #f8fafc; font-size: 9pt;")
        vx.addWidget(self._xml_view)
        self._tabs.addTab(w_xml, "📄 Code XML TEJ")

        # Onglet 3 : Contrôles
        w_warn = QWidget()
        vw = QVBoxLayout(w_warn)
        self._warn_view = QTextEdit()
        self._warn_view.setReadOnly(True)
        self._warn_view.setStyleSheet(f"color: {COLORS.get('warning', '#d97706')}; font-size: 9pt;")
        vw.addWidget(self._warn_view)
        self._tabs.addTab(w_warn, "⚠️ Contrôles && Avertissements")

        vl.addWidget(self._tabs, stretch=1)

        bar = QHBoxLayout()
        btn_ref = QPushButton("🔄 Actualiser")
        btn_ref.setStyleSheet("background:#0284c7;color:white;font-weight:600;padding:7px 14px;border-radius:4px;")
        btn_ref.clicked.connect(self._load_data)
        bar.addWidget(btn_ref)

        btn_rst = QPushButton("🔄 Réinitialiser")
        btn_rst.setToolTip("Recharge les loyers et valeurs par défaut depuis les contrats et la déclaration.")
        btn_rst.setStyleSheet("background:#d97706;color:white;font-weight:600;padding:7px 14px;border-radius:4px;")
        btn_rst.clicked.connect(self._on_reset_clicked)
        bar.addWidget(btn_rst)
        bar.addStretch()

        btn_exp = QPushButton("💾 Enregistrer le fichier XML Loyers…")
        btn_exp.setStyleSheet("background:#2563eb;color:white;font-weight:bold;padding:7px 18px;border-radius:4px;")
        btn_exp.clicked.connect(self._do_export)
        bar.addWidget(btn_exp)

        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet("background:#64748b;color:white;padding:7px 16px;border-radius:4px;")
        btn_close.clicked.connect(self.reject)
        bar.addWidget(btn_close)
        vl.addLayout(bar)

    def _current_rectif_action(self) -> str:
        val = self._cb_rectif_action.currentData()
        return str(val) if val in ("Ajouter", "Modifier", "Supprimer") else "Ajouter"

    def _on_reset_clicked(self) -> None:
        if not styled_question(
            self,
            "Réinitialiser TEJ Loyers",
            "Recharger tous les loyers et réinitialiser les modifications manuelles ?",
        ):
            return
        self._rb_initial.setChecked(True)
        self._cb_rectif_action.setCurrentIndex(0)
        self._cb_rectif_action.setVisible(False)
        self._load_data()

    def _on_acte_changed(self) -> None:
        self._cb_rectif_action.setVisible(self._rb_rectif.isChecked())
        self._regenerate_preview()

    def _load_data(self) -> None:
        from models import ContratLocation, DeclarationMensuelle, RetenueDetail, Tiers
        self.loyers_data = []
        session = self.db_manager.get_session() if self.db_manager is not None else None
        if not session:
            return
        try:
            decl = session.query(DeclarationMensuelle).filter_by(id=self.declaration_id).first()
            if not decl:
                return
            self._societe_id = decl.societe_id
            mois = int(decl.mois or 1)
            annee = int(decl.annee or datetime.now().year)
            mois_nom = MOIS_NOMS.get(mois, f"Mois {mois}")
            soc_nom = decl.societe.raison_sociale if decl.societe else "Société"
            self._lbl_info.setText(f"Société : {soc_nom}  |  Période : {mois_nom} {annee}")

            # 1. Retenues loyers déjà enregistrées sur cette déclaration
            rd_by_contrat: Dict[int, Any] = {}
            extra_rds: List[Any] = []
            for rd in session.query(RetenueDetail).filter_by(declaration_id=self.declaration_id).all():
                if getattr(rd, "statut_tej", "Actif") == "Annulé":
                    continue
                cid = getattr(rd, "contrat_location_id", None)
                if cid:
                    rd_by_contrat[int(cid)] = rd
                elif int(getattr(rd, "code_retenue", 0) or 0) in (4, 5, 11):
                    extra_rds.append(rd)

            idx_l = 1
            contrats = (
                session.query(ContratLocation)
                .filter_by(societe_id=decl.societe_id)
                .order_by(ContratLocation.id.asc())
                .all()
            )
            for c in contrats:
                if getattr(c, "is_produit", False):
                    continue
                loyer_ht = float(c.get_loyer_mois(annee, mois) or 0.0)
                if loyer_ht <= 0.0:
                    continue
                rd_link = rd_by_contrat.get(c.id)
                t_obj = session.query(Tiers).filter_by(id=c.bailleur_tiers_id).first() if c.bailleur_tiers_id else None
                mf = (getattr(t_obj, "identifiant_fiscal", None) if t_obj else None) or c.bailleur_identifiant_fiscal or ""
                cin = (getattr(t_obj, "cin", None) if t_obj else None) or c.bailleur_cin or ""
                nom = (getattr(t_obj, "nom", None) if t_obj else None) or c.bailleur_nom or f"Bailleur {idx_l}"
                adr = (getattr(t_obj, "adresse", None) if t_obj else None) or c.bailleur_adresse or "Tunisie"
                mail = (getattr(t_obj, "email", None) if t_obj else None) or c.bailleur_email or ""
                tel = (getattr(t_obj, "telephone", None) if t_obj else None) or c.bailleur_telephone or ""
                dn = getattr(t_obj, "date_naissance", None) if t_obj else None
                tp_raw = str(getattr(t_obj, "type_personne", "") or ("PM" if (mf and not cin) else "PP")).upper()

                raw_t_val = getattr(rd_link, "taux_retenue", None) if rd_link else getattr(c, "taux_retenue", None)
                t_raw = float(raw_t_val if raw_t_val is not None else 0.10)
                taux_rs = (t_raw / 100.0) if t_raw >= 0.5 else t_raw
                code_dgi = int((getattr(rd_link, "code_retenue", None) if rd_link else c.code_retenue) or (5 if tp_raw == "PM" else 4))
                taux_tva = float(getattr(c, "taux_tva", 19.0) or 19.0) if getattr(c, "soumis_tva", False) else 0.0
                tva_val = round(loyer_ht * taux_tva / 100.0, 3)
                ttc_val = round(loyer_ht + tva_val, 3)
                rs_val = round(ttc_val * taux_rs, 3)
                dp_str = (getattr(rd_link, "date_paiement", None) if rd_link else None) or f"28/{mois:02d}/{annee}"
                ref_def = (getattr(rd_link, "num_cert", None) if rd_link else None) or f"LOY-{mois:02d}{annee % 100:02d}-{idx_l:02d}"

                self.loyers_data.append({
                    "facture_id": -int(c.id),
                    "contrat_id": int(c.id),
                    "local_nom": c.designation_local or f"Local #{c.id}",
                    "facture_numero": sanitize_tej_ref(ref_def, max_len=15),
                    "ref_declarant": sanitize_tej_ref(ref_def, max_len=15),
                    "fournisseur_nom": sanitize_tej_text(nom),
                    "fournisseur_mf": mf,
                    "fournisseur_cin": cin,
                    "fournisseur_date_naissance": dn,
                    "fournisseur_adresse": sanitize_tej_text(adr),
                    "fournisseur_email": mail,
                    "fournisseur_tel": tel,
                    "type_tiers": tp_raw,
                    "tiers_id": t_obj.id if t_obj else c.bailleur_tiers_id,
                    "total_ht": loyer_ht,
                    "taux_tva": taux_tva,
                    "total_tva": tva_val,
                    "total_ttc": ttc_val,
                    "base_rs": ttc_val,
                    "taux_rs": taux_rs,
                    "taux_rs_custom": taux_rs,
                    "code_dgi": code_dgi,
                    "montant_rs": rs_val,
                    "bases_tva": [{"taux": taux_tva, "ht": loyer_ht, "tva": tva_val, "ttc": ttc_val}],
                    "date_paiement": dp_str,
                    "date_facture_str": dp_str,
                    "is_loyer": True,
                    "selected": True,
                })
                idx_l += 1

            # 2. Retenues loyers saisies manuellement (sans contrat lié)
            for rd in extra_rds:
                t_obj = session.query(Tiers).filter_by(id=rd.tiers_id).first() if rd.tiers_id else None
                mf = rd.identifiant_fiscal_beneficiaire or (t_obj.identifiant_fiscal if t_obj else "") or ""
                cin = rd.cin_beneficiaire or (t_obj.cin if t_obj else "") or ""
                nom = rd.nom_beneficiaire or (t_obj.nom if t_obj else f"Bailleur {idx_l}")
                tp_raw = str(getattr(t_obj, "type_personne", "") or ("PM" if (mf and not cin) else "PP")).upper()
                loyer_ht = float(rd.base_retenue or 0.0)
                t_raw = float(rd.taux_retenue or 0.10)
                taux_rs = (t_raw / 100.0) if t_raw >= 0.5 else t_raw
                code_dgi = int(rd.code_retenue or (5 if tp_raw == "PM" else 4))
                rs_val = round(loyer_ht * taux_rs, 3)
                dp_str = (rd.date_paiement or rd.date_creation or f"28/{mois:02d}/{annee}").strip()
                ref_def = rd.num_cert or f"LOY-{mois:02d}{annee % 100:02d}-{idx_l:02d}"
                self.loyers_data.append({
                    "facture_id": -100000 - int(rd.id),
                    "contrat_id": None,
                    "local_nom": rd.intitule_retenue or "Loyer (onglet RS)",
                    "facture_numero": sanitize_tej_ref(ref_def, max_len=15),
                    "ref_declarant": sanitize_tej_ref(ref_def, max_len=15),
                    "fournisseur_nom": sanitize_tej_text(nom),
                    "fournisseur_mf": mf,
                    "fournisseur_cin": cin,
                    "fournisseur_date_naissance": getattr(t_obj, "date_naissance", None) if t_obj else None,
                    "fournisseur_adresse": sanitize_tej_text(getattr(t_obj, "adresse", None) if t_obj else "Tunisie"),
                    "fournisseur_email": (getattr(t_obj, "email", None) if t_obj else "") or "",
                    "fournisseur_tel": (getattr(t_obj, "telephone", None) if t_obj else "") or "",
                    "type_tiers": tp_raw,
                    "tiers_id": rd.tiers_id,
                    "total_ht": loyer_ht,
                    "taux_tva": 0.0,
                    "total_tva": 0.0,
                    "total_ttc": loyer_ht,
                    "base_rs": loyer_ht,
                    "taux_rs": taux_rs,
                    "taux_rs_custom": taux_rs,
                    "code_dgi": code_dgi,
                    "montant_rs": rs_val,
                    "bases_tva": [{"taux": 0.0, "ht": loyer_ht, "tva": 0.0, "ttc": loyer_ht}],
                    "date_paiement": dp_str,
                    "date_facture_str": dp_str,
                    "is_loyer": True,
                    "selected": True,
                })
                idx_l += 1
        finally:
            session.close()

        self._populate_table()
        self._regenerate_preview()

    def _populate_table(self) -> None:
        self._block_signals = True
        self._table.setRowCount(0)
        try:
            for item in self.loyers_data:
                r = self._table.rowCount()
                self._table.insertRow(r)
                chk = QTableWidgetItem()
                chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                chk.setCheckState(Qt.CheckState.Checked if item.get("selected", True) else Qt.CheckState.Unchecked)
                self._table.setItem(r, 0, chk)

                def _ro(txt: str, align=Qt.AlignmentFlag.AlignLeft) -> QTableWidgetItem:
                    it = QTableWidgetItem(txt)
                    it.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
                    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    return it

                def _ed(txt: str, align=Qt.AlignmentFlag.AlignCenter) -> QTableWidgetItem:
                    it = QTableWidgetItem(txt)
                    it.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
                    it.setBackground(QColor("#fefce8"))
                    return it

                ident = item.get("fournisseur_mf") or item.get("fournisseur_cin") or "—"
                self._table.setItem(r, 1, _ro(str(item.get("local_nom", ""))))
                self._table.setItem(r, 2, _ro(str(item.get("fournisseur_nom", ""))))
                self._table.setItem(r, 3, _ro(str(ident), Qt.AlignmentFlag.AlignCenter))
                self._table.setItem(r, 4, _ed(f"{float(item.get('total_ht', 0.0)):.3f}", Qt.AlignmentFlag.AlignRight))
                self._table.setItem(r, 5, _ed(f"{float(item.get('taux_tva', 0.0)):.0f}", Qt.AlignmentFlag.AlignCenter))
                self._table.setItem(r, 6, _ed(f"{float(item.get('taux_rs_custom', 0.10)) * 100:.2f}", Qt.AlignmentFlag.AlignCenter))
                self._table.setItem(r, 7, _ro(f"{float(item.get('montant_rs', 0.0)):.3f}", Qt.AlignmentFlag.AlignRight))
                self._table.setItem(r, 8, _ed(str(item.get("date_paiement", ""))))
                self._table.setItem(r, 9, _ed(str(item.get("ref_declarant", "")), Qt.AlignmentFlag.AlignLeft))
        finally:
            self._block_signals = False
        self._update_summary()

    def _update_summary(self) -> None:
        sel = [x for x in self.loyers_data if x.get("selected")]
        tot_b = sum(float(x.get("total_ttc", 0.0)) for x in sel)
        tot_rs = sum(float(x.get("montant_rs", 0.0)) for x in sel)
        self._lbl_summary.setText(
            f"🏢 {len(sel)} / {len(self.loyers_data)} loyer(s) sélectionné(s)  |  "
            f"Base totale : {tot_b:,.3f} DT  |  Total RS Loyers : {tot_rs:,.3f} DT".replace(",", " ")
        )

    def _on_item_changed(self, item: Optional[QTableWidgetItem]) -> None:
        if self._block_signals or item is None:
            return
        r, c = item.row(), item.column()
        if not (0 <= r < len(self.loyers_data)):
            return
        d = self.loyers_data[r]
        if c == 0:
            d["selected"] = (item.checkState() == Qt.CheckState.Checked)
        elif c in (4, 5, 6):
            try:
                val = float(item.text().replace("%", "").replace(",", ".").replace(" ", "").strip() or "0")
                if c == 4:
                    d["total_ht"] = max(0.0, val)
                elif c == 5:
                    d["taux_tva"] = max(0.0, val)
                elif c == 6:
                    d["taux_rs_custom"] = max(0.0, val / 100.0)
                    d["taux_rs"] = d["taux_rs_custom"]
                ht = float(d["total_ht"])
                ttva = float(d["taux_tva"])
                tva = round(ht * ttva / 100.0, 3)
                ttc = round(ht + tva, 3)
                rs = round(ttc * float(d["taux_rs_custom"]), 3)
                d["total_tva"] = tva
                d["total_ttc"] = ttc
                d["base_rs"] = ttc
                d["montant_rs"] = rs
                d["bases_tva"] = [{"taux": ttva, "ht": ht, "tva": tva, "ttc": ttc}]
                self._block_signals = True
                it7 = self._table.item(r, 7)
                if it7 is not None:
                    it7.setText(f"{rs:.3f}")
                self._block_signals = False
            except ValueError:
                pass
        elif c == 8:
            d["date_paiement"] = item.text().strip()
        elif c == 9:
            d["ref_declarant"] = item.text().strip()
        self._update_summary()
        self._regenerate_preview()

    def _on_double_clicked(self, row: int, col: int) -> None:
        if col in (0, 4, 5, 6, 8, 9) or not (0 <= row < len(self.loyers_data)):
            return
        d = self.loyers_data[row]
        try:
            from models import TypeTiers
            from tiers_dialogs_qt import TiersCreateDialogQt
            dlg = TiersCreateDialogQt(
                self, self.db_manager,
                type_tiers=TypeTiers.BAILLEUR,
                title="Fiche Bailleur",
                tiers_id=d.get("tiers_id"),
                societe_id=self._societe_id,
                default_nom="" if d.get("tiers_id") else str(d.get("fournisseur_nom", "")),
            )
            if dlg.exec() == QDialog.DialogCode.Accepted:
                self._load_data()
        except Exception as e:
            logger.error(f"TejLoyersExportDialog._on_double_clicked: {e}", exc_info=True)

    def _regenerate_preview(self) -> None:
        acte = 1 if self._rb_rectif.isChecked() else 0
        sel = [x for x in self.loyers_data if x.get("selected")]
        if not sel:
            self.generated_xml = ""
            self._xml_view.setPlainText("Aucun loyer sélectionné.")
            self._warn_view.setPlainText("Sélectionnez au moins un contrat de location.")
            return
        try:
            xml_str, warnings = self.exporter.generate_xml(
                self.declaration_id,
                acte_depot=acte,
                custom_items=sel,
                rectif_action=self._current_rectif_action(),
            )
            self.generated_xml = xml_str
            self._xml_view.setPlainText(xml_str)
            self._update_summary()
            if warnings:
                self._warn_view.setPlainText("\n".join(f"• {w}" for w in warnings))
                self._tabs.setTabText(2, f"⚠️ Avertissements ({len(warnings)})")
            else:
                self._warn_view.setPlainText("✅ Tous les contrôles TEJ Loyers sont validés.")
                self._tabs.setTabText(2, "✅ Contrôles (0)")
        except Exception as e:
            self._xml_view.setPlainText(f"Erreur génération XML TEJ Loyers :\n{e}")

    def _do_export(self) -> None:
        sel = [x for x in self.loyers_data if x.get("selected")]
        if not sel or not self.generated_xml:
            styled_warning(self, "Attention", "Aucun loyer sélectionné à exporter.")
            return
        acte = 1 if self._rb_rectif.isChecked() else 0
        default_name = f"DeclarationRS_TEJ_LOYERS-{acte}.xml"
        from models import DeclarationMensuelle, TejSubmissionLog
        session = self.db_manager.get_session() if self.db_manager is not None else None
        if session:
            try:
                decl = session.query(DeclarationMensuelle).filter_by(id=self.declaration_id).first()
                if decl:
                    mf_c, _ = parse_matricule_fiscal(decl.societe.identifiant_fiscal if decl.societe else "")
                    default_name = f"{mf_c or '0000000X'}-{decl.annee}-{decl.mois}-{acte}-LOYERS.xml"
            finally:
                session.close()
        fp, _ = QFileDialog.getSaveFileName(self, "Enregistrer le fichier XML TEJ Loyers", default_name, "Fichiers XML (*.xml)")
        if not fp:
            return
        ok, msg, _warns = self.exporter.export_to_file(
            self.declaration_id, fp, acte_depot=acte, custom_items=sel, rectif_action=self._current_rectif_action()
        )
        if not ok:
            styled_critical(self, "Erreur", f"Impossible d'enregistrer le XML :\n{msg}")
            return
        # Journaliser dans tej_submission_log (statut='Généré')
        try:
            s_log = self.db_manager.get_session() if self.db_manager is not None else None
            if s_log:
                try:
                    decl = s_log.query(DeclarationMensuelle).filter_by(id=self.declaration_id).first()
                    tot_rs_l = round(sum(float(x.get("montant_rs", 0.0)) for x in sel), 3)
                    pending_l = (
                        s_log.query(TejSubmissionLog)
                        .filter(
                            TejSubmissionLog.declaration_id == self.declaration_id,
                            TejSubmissionLog.acte_depot == acte,
                            TejSubmissionLog.notes == "Export TEJ Loyers",
                            TejSubmissionLog.statut.notin_(["Déposé sur TEJ", "Confirmé"]),
                        )
                        .order_by(TejSubmissionLog.date_soumission.desc(), TejSubmissionLog.id.desc())
                        .all()
                    )
                    if pending_l:
                        lg_l = pending_l[0]
                        lg_l.date_soumission = datetime.now()
                        lg_l.filepath = fp
                        lg_l.filename = os.path.basename(fp)
                        lg_l.statut = "Généré"
                        lg_l.nb_certificats = len(sel)
                        lg_l.total_rs = tot_rs_l
                        lg_l.xml_content = self.generated_xml
                        for dup_l in pending_l[1:]:
                            s_log.delete(dup_l)
                    else:
                        s_log.add(TejSubmissionLog(
                            declaration_id=self.declaration_id,
                            societe_id=decl.societe_id if decl else None,
                            acte_depot=acte,
                            annee=decl.annee if decl else None,
                            mois=decl.mois if decl else None,
                            date_soumission=datetime.now(),
                            filepath=fp,
                            filename=os.path.basename(fp),
                            statut="Généré",
                            nb_certificats=len(sel),
                            total_rs=tot_rs_l,
                            notes="Export TEJ Loyers",
                            xml_content=self.generated_xml,
                        ))
                    s_log.commit()
                finally:
                    s_log.close()
        except Exception as e:
            logger.warning(f"TejLoyersExportDialog log: {e}")
        styled_info(self, "Export TEJ Loyers réussi ✅", f"Fichier XML enregistré :\n{fp}")
        self.accept()
