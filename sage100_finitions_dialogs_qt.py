# -*- coding: utf-8 -*-
"""Dialogues Qt — Phase 4 Finitions Sage 100 :
1. `DevisesImportDialogQt` : Taux de change (EUR/USD/GBP -> TND) & Calculateur Prix de Revient Import (Frais d'approche).
2. `KitsPacksDialogQt` : Kits / Packs Commerciaux (éclatement BOM, coût de revient & stock assemblable).
3. `EnvoiEmailPdfDialogQt` : Envoi direct de PDF par E-mail (SMTP TLS/SSL avec paramètres mémorisés).
"""
from __future__ import annotations

import os
from datetime import date
from typing import Any, Optional

from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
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

from msgbox_qt import styled_info, styled_warning
from theme_qt import COLORS, apply_table_theme, btn_style


def _fmt(v: Any) -> str:
    try:
        return f"{float(v or 0.0):,.3f}".replace(",", " ")
    except (TypeError, ValueError):
        return "0.000"


# ══════════════════════════════════════════════════════════════════════════════
# 1. MULTI-DEVISES & CALCULATEUR PRIX DE REVIENT IMPORT (FRAIS D'APPROCHE)
# ══════════════════════════════════════════════════════════════════════════════

class DevisesImportDialogQt(QDialog):
    """Gestion des taux de change (BCT -> TND) et ventilation des frais d'approche import."""

    def __init__(self, parent, db_manager, societe_id: int):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.setWindowTitle("💱 Multi-Devises & Frais d'Approche Import (TND)")
        self.resize(980, 640)
        self._build_ui()
        self._refresh_taux()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)

        tabs = QTabWidget()

        # Onglet 1 : Taux de change
        w_tx = QWidget()
        v1 = QVBoxLayout(w_tx)
        bar = QHBoxLayout()
        self._cb_dev = QComboBox()
        self._cb_dev.addItems(["EUR", "USD", "GBP", "DZD", "LYD", "MAD", "CAD", "CHF"])
        self._ed_date = QLineEdit(date.today().isoformat())
        self._ed_date.setMaximumWidth(115)
        self._sp_tx = QDoubleSpinBox()
        self._sp_tx.setRange(0.0001, 9999.0)
        self._sp_tx.setDecimals(4)
        self._sp_tx.setValue(3.3500)
        self._ed_src = QLineEdit("BCT")
        self._ed_src.setMaximumWidth(90)
        b_add = QPushButton("➕ Enregistrer cours")
        b_add.setStyleSheet(btn_style(COLORS["primary"]))
        b_add.clicked.connect(self._save_taux)

        for lbl, w in (("Devise :", self._cb_dev), ("Date :", self._ed_date), ("1 Devise = TND :", self._sp_tx), ("Source :", self._ed_src)):
            bar.addWidget(QLabel(f"<b>{lbl}</b>"))
            bar.addWidget(w)
        bar.addWidget(b_add)
        bar.addStretch()
        v1.addLayout(bar)

        self._tbl_tx = QTableWidget(0, 4)
        self._tbl_tx.setHorizontalHeaderLabels(["Devise", "Date du cours", "Taux vers TND", "Source"])
        self._tbl_tx.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self._tbl_tx.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        apply_table_theme(self._tbl_tx)
        v1.addWidget(self._tbl_tx, 1)
        tabs.addTab(w_tx, "💱 Taux de change (BCT → TND)")

        # Onglet 2 : Calculateur Frais d'approche Import
        w_imp = QWidget()
        v2 = QVBoxLayout(w_imp)
        h_f = QHBoxLayout()
        self._sp_imp_tx = QDoubleSpinBox()
        self._sp_imp_tx.setRange(0.0001, 9999.0)
        self._sp_imp_tx.setDecimals(4)
        self._sp_imp_tx.setValue(3.3500)
        self._sp_fret = QDoubleSpinBox()
        self._sp_fret.setRange(0.0, 99999999.0)
        self._sp_fret.setDecimals(3)
        self._sp_assur = QDoubleSpinBox()
        self._sp_assur.setRange(0.0, 99999999.0)
        self._sp_assur.setDecimals(3)
        self._sp_douane = QDoubleSpinBox()
        self._sp_douane.setRange(0.0, 99999999.0)
        self._sp_douane.setDecimals(3)
        self._sp_autres = QDoubleSpinBox()
        self._sp_autres.setRange(0.0, 99999999.0)
        self._sp_autres.setDecimals(3)

        for lbl, sp in (
            ("Cours TND :", self._sp_imp_tx),
            ("Fret (DT) :", self._sp_fret),
            ("Assurance (DT) :", self._sp_assur),
            ("Douane (DT) :", self._sp_douane),
            ("Autres (DT) :", self._sp_autres),
        ):
            h_f.addWidget(QLabel(f"<b>{lbl}</b>"))
            h_f.addWidget(sp)
        v2.addLayout(h_f)

        hb_l = QHBoxLayout()
        b_row = QPushButton("➕ Ajouter ligne article")
        b_row.setStyleSheet(btn_style("#475569"))
        b_row.clicked.connect(self._add_import_row)
        b_calc = QPushButton("🧮 Ventiler frais & calculer CUMP TND")
        b_calc.setStyleSheet(btn_style("#0D9488"))
        b_calc.clicked.connect(self._calc_import)
        hb_l.addWidget(b_row)
        hb_l.addWidget(b_calc)
        hb_l.addStretch()
        v2.addLayout(hb_l)

        self._tbl_imp = QTableWidget(1, 7)
        self._tbl_imp.setHorizontalHeaderLabels([
            "Référence", "Désignation", "Quantité", "PU Devise",
            "Valeur FOB (DT)", "Frais d'approche (DT)", "Coût revient unit. (DT)",
        ])
        self._tbl_imp.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._tbl_imp.setItem(0, 0, QTableWidgetItem("ART-IMP-1"))
        self._tbl_imp.setItem(0, 1, QTableWidgetItem("Article importé"))
        self._tbl_imp.setItem(0, 2, QTableWidgetItem("10"))
        self._tbl_imp.setItem(0, 3, QTableWidgetItem("100.000"))
        apply_table_theme(self._tbl_imp)
        v2.addWidget(self._tbl_imp, 1)

        self._lbl_imp_res = QLabel("Saisissez vos lignes en devise puis cliquez sur « Ventiler frais ».")
        self._lbl_imp_res.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        v2.addWidget(self._lbl_imp_res)
        tabs.addTab(w_imp, "🚢 Calculateur Prix de Revient Import")

        vl.addWidget(tabs, 1)
        hb = QHBoxLayout()
        hb.addStretch()
        b_cl = QPushButton("Fermer")
        b_cl.clicked.connect(self.accept)
        hb.addWidget(b_cl)
        vl.addLayout(hb)

    def _refresh_taux(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import TauxChangeDevise
            rows: list[Any] = (
                s.query(TauxChangeDevise)
                .filter_by(societe_id=self.societe_id)
                .order_by(TauxChangeDevise.date_cours.desc(), TauxChangeDevise.devise)
                .all()
            )
            self._tbl_tx.setRowCount(len(rows))
            for i, r in enumerate(rows):
                self._tbl_tx.setItem(i, 0, QTableWidgetItem(str(r.devise)))
                self._tbl_tx.setItem(i, 1, QTableWidgetItem(str(r.date_cours)))
                self._tbl_tx.setItem(i, 2, QTableWidgetItem(f"{float(r.taux_vers_tnd or 0.0):.4f} DT"))
                self._tbl_tx.setItem(i, 3, QTableWidgetItem(str(r.source or "BCT")))
        finally:
            s.close()

    @Slot()
    def _save_taux(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from sage100_finitions_engine import enregistrer_taux_change
            enregistrer_taux_change(
                s, self.societe_id, self._cb_dev.currentText(),
                self._sp_tx.value(), self._ed_date.text().strip(), self._ed_src.text().strip(),
            )
            s.commit()
        except Exception as e:
            s.rollback()
            styled_warning(self, "Erreur", str(e))
        finally:
            s.close()
        self._refresh_taux()

    @Slot()
    def _add_import_row(self):
        r = self._tbl_imp.rowCount()
        self._tbl_imp.insertRow(r)
        self._tbl_imp.setItem(r, 0, QTableWidgetItem(f"ART-IMP-{r + 1}"))
        self._tbl_imp.setItem(r, 1, QTableWidgetItem("Article"))
        self._tbl_imp.setItem(r, 2, QTableWidgetItem("1"))
        self._tbl_imp.setItem(r, 3, QTableWidgetItem("0.000"))

    @Slot()
    def _calc_import(self):
        lignes = []
        for r in range(self._tbl_imp.rowCount()):
            it0 = self._tbl_imp.item(r, 0)
            it1 = self._tbl_imp.item(r, 1)
            it2 = self._tbl_imp.item(r, 2)
            it3 = self._tbl_imp.item(r, 3)
            ref = (it0.text() if it0 is not None else "").strip()
            des = (it1.text() if it1 is not None else "").strip()
            try:
                q = float((it2.text() if it2 is not None else "0").replace(",", "."))
                pu = float((it3.text() if it3 is not None else "0").replace(",", "."))
            except ValueError:
                continue
            if q > 0:
                lignes.append({"reference": ref, "designation": des, "quantite": q, "prix_unitaire_devise": pu})
        if not lignes:
            styled_warning(self, "Aucune ligne", "Saisissez au moins une ligne avec quantité > 0.")
            return
        from sage100_finitions_engine import calculer_prix_revient_import
        res = calculer_prix_revient_import(
            lignes,
            taux_change_tnd=self._sp_imp_tx.value(),
            frais_fret_tnd=self._sp_fret.value(),
            frais_assurance_tnd=self._sp_assur.value(),
            droits_douane_tnd=self._sp_douane.value(),
            autres_frais_tnd=self._sp_autres.value(),
        )
        for i, lc in enumerate(res["lignes"]):
            self._tbl_imp.setItem(i, 4, QTableWidgetItem(_fmt(lc["valeur_fob_tnd"])))
            self._tbl_imp.setItem(i, 5, QTableWidgetItem(_fmt(lc["frais_approche_tnd"])))
            self._tbl_imp.setItem(i, 6, QTableWidgetItem(_fmt(lc["cout_revient_unitaire_tnd"])))
        self._lbl_imp_res.setText(
            f"FOB Total : {_fmt(res['total_fob_tnd'])} DT  ·  Frais d'approche : {_fmt(res['total_frais_approche_tnd'])} DT  ·  "
            f"Revient Total : {_fmt(res['total_revient_tnd'])} DT  ·  Coeff. approche : ×{res['coefficient_approche']:.4f}"
        )


# ══════════════════════════════════════════════════════════════════════════════
# 2. KITS / PACKS COMMERCIAUX (ÉCLATEMENT BOM & STOCK ASSEMBLABLE)
# ══════════════════════════════════════════════════════════════════════════════

class KitsPacksDialogQt(QDialog):
    """Consultation des Kits / Packs commerciaux (composants BOM, coût de revient & stock assemblable)."""

    def __init__(self, parent, db_manager, societe_id: int):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.setWindowTitle("🎁 Kits & Packs Commerciaux — Composition & Stock Assemblable")
        self.resize(900, 560)
        self._build_ui()
        self._load_kits()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)

        top = QHBoxLayout()
        top.addWidget(QLabel("<b>Article Kit / Pack :</b>"))
        self._cb_kit = QComboBox()
        self._cb_kit.setMinimumWidth(340)
        self._cb_kit.currentIndexChanged.connect(self._refresh)
        top.addWidget(self._cb_kit)

        top.addWidget(QLabel("<b>Quantité de kits :</b>"))
        self._sp_q = QDoubleSpinBox()
        self._sp_q.setRange(1.0, 99999.0)
        self._sp_q.setValue(1.0)
        self._sp_q.valueChanged.connect(self._refresh)
        top.addWidget(self._sp_q)
        top.addStretch()
        vl.addLayout(top)

        self._tbl = QTableWidget(0, 6)
        self._tbl.setHorizontalHeaderLabels([
            "Réf. Composant", "Désignation", "Qté / Kit", "Qté totale requise", "Coût unit. (DT)", "Stock disponible",
        ])
        self._tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        apply_table_theme(self._tbl)
        vl.addWidget(self._tbl, 1)

        self._lbl_info = QLabel()
        self._lbl_info.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        vl.addWidget(self._lbl_info)

        hb = QHBoxLayout()
        hb.addStretch()
        b_cl = QPushButton("Fermer")
        b_cl.clicked.connect(self.accept)
        hb.addWidget(b_cl)
        vl.addLayout(hb)

    def _load_kits(self):
        self._cb_kit.blockSignals(True)
        self._cb_kit.clear()
        s = self.db_manager.get_session()
        if s:
            try:
                from models import Article, NomenclatureLigne
                kit_ids = {
                    int(r[0])
                    for r in s.query(NomenclatureLigne.produit_fini_id)
                    .filter_by(societe_id=self.societe_id)
                    .distinct()
                    .all()
                }
                arts: list[Any] = (
                    s.query(Article)
                    .filter(Article.societe_id == self.societe_id, Article.actif.is_(True))
                    .order_by(Article.reference)
                    .all()
                )
                for a in arts:
                    tag = "🎁 " if int(a.id) in kit_ids else ""
                    self._cb_kit.addItem(f"{tag}{a.reference} — {a.designation}", int(a.id))
            finally:
                s.close()
        self._cb_kit.blockSignals(False)
        self._refresh()

    @Slot()
    def _refresh(self):
        aid = self._cb_kit.currentData()
        if aid is None:
            self._tbl.setRowCount(0)
            self._lbl_info.setText("Aucun article trouvé.")
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from sage100_finitions_engine import calculer_composition_kit_commercial
            res = calculer_composition_kit_commercial(s, self.societe_id, int(aid), self._sp_q.value())
            comps = res["composants"]
            self._tbl.setRowCount(len(comps))
            for i, c in enumerate(comps):
                self._tbl.setItem(i, 0, QTableWidgetItem(c["reference"]))
                self._tbl.setItem(i, 1, QTableWidgetItem(c["designation"]))
                self._tbl.setItem(i, 2, QTableWidgetItem(f"{c['quantite_par_kit']:g}"))
                self._tbl.setItem(i, 3, QTableWidgetItem(f"{c['quantite_totale']:g}"))
                self._tbl.setItem(i, 4, QTableWidgetItem(_fmt(c["cout_unitaire"])))
                self._tbl.setItem(i, 5, QTableWidgetItem(f"{c['stock_disponible']:g}"))
            if res["est_kit"]:
                self._lbl_info.setText(
                    f"Coût de revient unitaire : {_fmt(res['cout_revient_unitaire'])} DT  ·  "
                    f"Total ({self._sp_q.value():g} kit(s)) : {_fmt(res.get('cout_revient_total', 0))} DT  ·  "
                    f"Stock assemblable : {res['stock_kits_assemblables']:g} kit(s)"
                )
            else:
                self._lbl_info.setText("Cet article n'a pas encore de nomenclature (composants BOM).")
        finally:
            s.close()


# ══════════════════════════════════════════════════════════════════════════════
# 3. ENVOI DIRECT DE DOCUMENT PDF PAR E-MAIL (SMTP)
# ══════════════════════════════════════════════════════════════════════════════

class EnvoiEmailPdfDialogQt(QDialog):
    """Envoi direct d'un PDF par e-mail via SMTP avec sauvegarde des paramètres serveur."""

    def __init__(
        self,
        parent,
        pdf_path: str = "",
        recipient_email: str = "",
        subject: str = "",
        body: str = "",
    ):
        super().__init__(parent)
        self.setWindowTitle("📧 Envoyer un Document PDF par E-mail (SMTP)")
        self.resize(620, 520)
        self._build_ui(pdf_path, recipient_email, subject, body)

    def _build_ui(self, pdf_path: str, recipient_email: str, subject: str, body: str):
        from config_manager import get_smtp_config
        cfg = get_smtp_config()

        vl = QVBoxLayout(self)
        vl.setContentsMargins(16, 16, 16, 16)
        fl = QFormLayout()

        self._ed_to = QLineEdit(recipient_email)
        self._ed_to.setPlaceholderText("client@entreprise.tn")
        self._ed_subj = QLineEdit(subject or "Document GestionERP Tunisie")
        self._ed_body = QTextEdit()
        self._ed_body.setMaximumHeight(90)
        self._ed_body.setPlainText(body or "Bonjour,\n\nVeuillez trouver ci-joint votre document au format PDF.\n\nCordialement,")

        h_pdf = QHBoxLayout()
        self._ed_pdf = QLineEdit(pdf_path)
        b_br = QPushButton("📂 Parcourir…")
        b_br.clicked.connect(self._browse_pdf)
        h_pdf.addWidget(self._ed_pdf, 1)
        h_pdf.addWidget(b_br)

        self._ed_host = QLineEdit(cfg["host"])
        self._ed_host.setPlaceholderText("smtp.gmail.com / ssl0.ovh.net / smtp.office365.com")
        self._sp_port = QSpinBox()
        self._sp_port.setRange(1, 65535)
        self._sp_port.setValue(int(cfg["port"]))
        self._ed_user = QLineEdit(cfg["user"])
        self._ed_pwd = QLineEdit(cfg["password"])
        self._ed_pwd.setEchoMode(QLineEdit.EchoMode.Password)
        self._ed_sender = QLineEdit(cfg["sender"])
        self._chk_tls = QCheckBox("Utiliser STARTTLS (port 587) — décocher pour SSL (465)")
        self._chk_tls.setChecked(bool(cfg["use_tls"]))
        self._chk_save = QCheckBox("Mémoriser les paramètres SMTP")
        self._chk_save.setChecked(True)

        fl.addRow("Destinataire * :", self._ed_to)
        fl.addRow("Objet * :", self._ed_subj)
        fl.addRow("Pièce jointe PDF * :", h_pdf)
        fl.addRow("Message :", self._ed_body)
        fl.addRow(QLabel("<b>— Paramètres Serveur SMTP —</b>"))
        fl.addRow("Serveur SMTP :", self._ed_host)
        fl.addRow("Port :", self._sp_port)
        fl.addRow("Utilisateur :", self._ed_user)
        fl.addRow("Mot de passe :", self._ed_pwd)
        fl.addRow("Expéditeur :", self._ed_sender)
        fl.addRow("", self._chk_tls)
        fl.addRow("", self._chk_save)
        vl.addLayout(fl)

        hb = QHBoxLayout()
        hb.addStretch()
        b_send = QPushButton("📨 Envoyer maintenant")
        b_send.setStyleSheet(btn_style(COLORS["primary"]))
        b_send.clicked.connect(self._send)
        b_no = QPushButton("Annuler")
        b_no.clicked.connect(self.reject)
        hb.addWidget(b_send)
        hb.addWidget(b_no)
        vl.addLayout(hb)

    @Slot()
    def _browse_pdf(self):
        p, _ = QFileDialog.getOpenFileName(self, "Choisir un PDF", "", "PDF (*.pdf)")
        if p:
            self._ed_pdf.setText(p)

    @Slot()
    def _send(self):
        host = self._ed_host.text().strip()
        if not host:
            styled_warning(self, "SMTP requis", "Renseignez le serveur SMTP (ex: smtp.gmail.com).")
            return
        if self._chk_save.isChecked():
            from config_manager import save_smtp_config
            save_smtp_config(
                host, self._sp_port.value(), self._ed_user.text().strip(),
                self._ed_pwd.text(), self._ed_sender.text().strip(), self._chk_tls.isChecked(),
            )
        try:
            from sage100_finitions_engine import envoyer_document_pdf_email
            envoyer_document_pdf_email(
                smtp_host=host,
                smtp_port=self._sp_port.value(),
                smtp_user=self._ed_user.text().strip(),
                smtp_password=self._ed_pwd.text(),
                sender_email=self._ed_sender.text().strip() or self._ed_user.text().strip(),
                recipient_email=self._ed_to.text().strip(),
                subject=self._ed_subj.text().strip(),
                body=self._ed_body.toPlainText(),
                pdf_path=self._ed_pdf.text().strip(),
                use_tls=self._chk_tls.isChecked(),
            )
            styled_info(self, "E-mail envoyé ✅", f"Le document PDF a été envoyé à {self._ed_to.text().strip()}.")
            self.accept()
        except Exception as e:
            styled_warning(self, "Échec d'envoi e-mail", str(e))
