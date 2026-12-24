# -*- coding: utf-8 -*-
"""
Vue d'émission : création et impression d'un chèque, d'une traite ou
d'un ordre de virement, avec sélection du tiers, du compte et du modèle.

- Les comptes proposés sont ceux de la SOCIÉTÉ ACTIVE (choisie au démarrage).
- Tous les champs à remplir s'ouvrent VIDES : c'est l'utilisateur qui les
  renseigne (compte, bénéficiaire, montant, lieu, dates, motif...).
- Un ordre de virement peut contenir PLUSIEURS bénéficiaires (tableau).
"""

import json
import re
from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout, QFormLayout, QComboBox, QLineEdit,
    QDoubleSpinBox, QPushButton, QLabel, QGroupBox, QCheckBox,
    QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QMessageBox, QDialog, QFileDialog
)
from PySide6.QtCore import Qt, QDate
from PySide6.QtGui import QColor

from modules.cheque_printer import database as db
from modules.cheque_printer import societe_context
from modules.cheque_printer.num2words_fr import montant_en_lettres
from modules.cheque_printer import print_service
from modules.cheque_printer.ui.scan_adjust_dialog import ScanAdjustDialog
from modules.cheque_printer.document_logic import construire_valeurs
from modules.cheque_printer.ui.searchable_combo import rendre_filtrable
from modules.cheque_printer.ui.date_optionnelle import DateOptionnelle
from modules.cheque_printer.ui.lignes_virement_widget import LignesVirementWidget


class EmissionView(QWidget):
    """Widget réutilisable pour l'émission d'un type de document donné."""

    def __init__(self, type_doc, parent=None):
        super().__init__(parent)
        self.type_doc = type_doc  # 'cheque' | 'traite' | 'virement'
        self.combo_tiers = None      # absent pour le virement (tableau de bénéficiaires)
        self.lignes_widget = None    # présent uniquement pour le virement
        self._open_factures: list[dict] = []
        self._virement_benef_sig: list[tuple[int, int | None, str]] = []
        self._col_affect: int = 5 if type_doc == "virement" else 4
        self._updating_affect: bool = False
        self._last_auto_motif: str = ""
        self._build_ui()
        self.refresh_lists()

    # ------------------------------------------------------------------
    # Construction de l'interface
    # ------------------------------------------------------------------
    def _build_ui(self):
        layout = QHBoxLayout(self)

        est_virement = self.type_doc == "virement"
        est_especes = self.type_doc == "especes"
        box_title = "Règlement - Espèces" if est_especes else f"Émission - {self.type_doc.capitalize()}"
        form_box = QGroupBox(box_title)
        form = QFormLayout(form_box)
        form.setVerticalSpacing(5)
        form.setContentsMargins(8, 6, 8, 6)

        self.combo_compte = QComboBox()
        self.combo_compte.setMinimumWidth(340)
        if (_v_c := self.combo_compte.view()) is not None:
            _v_c.setMinimumWidth(480)
        self.combo_modele = QComboBox()
        self.combo_modele.setMinimumWidth(340)
        if (_v_m := self.combo_modele.view()) is not None:
            _v_m.setMinimumWidth(420)
        rendre_filtrable(self.combo_compte)
        rendre_filtrable(self.combo_modele)
        if (_le_c := self.combo_compte.lineEdit()) is not None:
            _le_c.setPlaceholderText("Choisir un compte de la société...")
        if (_le_m := self.combo_modele.lineEdit()) is not None:
            _le_m.setPlaceholderText("Rechercher un modèle...")

        if est_virement:
            self.lignes_widget = LignesVirementWidget()
            self.lignes_widget.table.setMinimumHeight(95)
            self.lignes_widget.table.setMaximumHeight(150)
        else:
            self.combo_tiers = QComboBox()
            rendre_filtrable(self.combo_tiers)
            if (_le_t := self.combo_tiers.lineEdit()) is not None:
                _le_t.setPlaceholderText("Rechercher un nom...")

        self.edit_numero = QLineEdit()
        self.spin_montant = QDoubleSpinBox()
        self.spin_montant.setRange(0, 999999999)
        self.spin_montant.setDecimals(3)
        self.spin_montant.setSuffix(" DT")
        self.spin_montant.setSpecialValueText(" ")  # affiché vide tant que rien n'est saisi
        self.spin_montant.valueChanged.connect(self._update_preview_lettres)
        self.spin_montant.valueChanged.connect(self._on_montant_changed_affectation)

        self.edit_lieu = QLineEdit()
        self.edit_lieu.setPlaceholderText("ex : Tunis")
        self.date_emission = DateOptionnelle()
        self.date_echeance = DateOptionnelle()
        self.edit_motif = QLineEdit()
        self.edit_adresse_tiers = QLineEdit()
        self.edit_agence = QLineEdit()

        self.label_lettres = QLabel("")
        self.label_lettres.setWordWrap(True)
        self.label_lettres.setMinimumHeight(34)
        self.label_lettres.setStyleSheet("color:#1a4d8f; font-style: italic;")

        if not est_especes:
            form.addRow("Compte à débiter:", self.combo_compte)
            form.addRow("Modèle d'impression:", self.combo_modele)
        if est_virement and self.lignes_widget is not None:
            form.addRow(QLabel("Bénéficiaires du virement :"))
            form.addRow(self.lignes_widget)
        elif self.combo_tiers is not None:
            form.addRow("Fournisseur / Bénéficiaire:", self.combo_tiers)
        if self.type_doc in ("traite", "virement"):
            form.addRow("Agence émettrice:", self.edit_agence)
        if est_especes:
            self.edit_numero.setPlaceholderText("Ex : RECU-2026-01 (optionnel)")
        form.addRow("Réf. / N° reçu :" if est_especes else "N° du document:", self.edit_numero)
        if not est_virement:
            form.addRow("Montant:", self.spin_montant)
        form.addRow("Montant total en lettres:" if est_virement else "Montant en lettres:",
                    self.label_lettres)
        form.addRow("Localité:" if est_virement else "Lieu:", self.edit_lieu)
        form.addRow("Date de règlement:" if est_especes else "Date d'émission:", self.date_emission)
        if self.type_doc == "traite":
            form.addRow("Date d'échéance:", self.date_echeance)
            form.addRow("Adresse du tiers:", self.edit_adresse_tiers)
        form.addRow("Motif / Objet:", self.edit_motif)

        if self.combo_tiers is not None:
            self.combo_tiers.currentIndexChanged.connect(self._on_tiers_changed)
        self.combo_compte.currentIndexChanged.connect(self._on_compte_changed)
        self.combo_modele.currentIndexChanged.connect(self._on_modele_changed)
        if self.lignes_widget is not None:
            self.lignes_widget.modifie.connect(self._update_preview_lettres)
            self.lignes_widget.modifie.connect(self._on_virement_lignes_changed)

        if est_especes:
            btn_save_esp = QPushButton("💾 Enregistrer le règlement en espèces")
            btn_save_esp.setStyleSheet(
                "QPushButton { background-color: #059669; color: #FFFFFF; font-weight: 700; "
                "padding: 8px 16px; border-radius: 6px; border: none; }"
                "QPushButton:hover { background-color: #047857; }"
            )
            btn_save_esp.clicked.connect(self.enregistrer_especes)
            form.addRow(btn_save_esp)
        else:
            btn_scan = QPushButton("🖨 Scanner le document / ajuster le positionnement")
            btn_scan.setToolTip(
                "Scanner ou importer une image du document vierge (chèque/traite/virement) "
                "pour ajuster précisément la position des champs sur le modèle sélectionné, "
                "avant impression."
            )
            btn_scan.clicked.connect(self.scanner_et_ajuster)
            form.addRow(btn_scan)

            btn_row = QHBoxLayout()
            btn_preview = QPushButton("Aperçu avant impression")
            btn_preview.clicked.connect(self.previsualiser)
            btn_print = QPushButton("Imprimer et enregistrer")
            btn_print.clicked.connect(self.imprimer)
            # Export PDF : acte d'archivage, PAS une émission. Voir exporter_pdf()
            # pour la validation allégée (pas de contrôle plafond/péremption).
            btn_pdf = QPushButton("Exporter en PDF…")
            btn_pdf.setToolTip(
                "Exporter ce document au format PDF, sans l'imprimer ni l'enregistrer "
                "dans l'historique (utile pour archiver ou envoyer par mail).\n\n"
                "L'export PDF n'applique PAS le contrôle de plafond/péremption du "
                "chéquier : c'est un acte d'archivage, pas une émission."
            )
            btn_pdf.clicked.connect(self.exporter_pdf)
            btn_row.addWidget(btn_preview)
            btn_row.addWidget(btn_print)
            btn_row.addWidget(btn_pdf)
            form.addRow(btn_row)

        layout.addWidget(form_box, stretch=5)

        # ── Panneau droit : Affectation du montant aux factures ouvertes du fournisseur (par dossier) ──
        self.affectation_box = QGroupBox(
            "📋 Affectation par ligne aux factures fournisseur (Dossier courant)"
            if est_virement else
            "📋 Affectation factures fournisseur (Dossier courant)"
        )
        avl = QVBoxLayout(self.affectation_box)
        avl.setSpacing(6)

        self.lbl_affect_info = QLabel(
            "Sélectionnez un bénéficiaire et saisissez son montant sur chaque ligne de virement "
            "pour affecter le règlement aux factures d'achat ouvertes du dossier."
            if est_virement else
            "Sélectionnez un fournisseur et saisissez un montant pour affecter le règlement "
            "aux factures d'achat ouvertes du dossier."
        )
        self.lbl_affect_info.setWordWrap(True)
        self.lbl_affect_info.setStyleSheet("color:#475569; font-size:8.5pt; font-style:italic;")
        avl.addWidget(self.lbl_affect_info)

        self.chk_affecter_reglement = QCheckBox(
            "Enregistrer le règlement sur les factures affectées à l'impression"
        )
        self.chk_affecter_reglement.setChecked(True)
        self.chk_affecter_reglement.setStyleSheet("font-weight:600;")
        avl.addWidget(self.chk_affecter_reglement)

        if est_virement:
            self.table_affectation = QTableWidget(0, 6)
            self.table_affectation.setHorizontalHeaderLabels(
                ["Ligne / Fournisseur", "Facture", "Date", "Net à payer", "Reste dû", "Affecté (DT)"]
            )
            hdr_a = self.table_affectation.horizontalHeader()
            hdr_a.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            hdr_a.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
            for ci in (2, 3, 4, 5):
                hdr_a.setSectionResizeMode(ci, QHeaderView.ResizeMode.ResizeToContents)
        else:
            self.table_affectation = QTableWidget(0, 5)
            self.table_affectation.setHorizontalHeaderLabels(
                ["Facture", "Date", "Net à payer", "Reste dû", "Affecté (DT)"]
            )
            hdr_a = self.table_affectation.horizontalHeader()
            hdr_a.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            for ci in (1, 2, 3, 4):
                hdr_a.setSectionResizeMode(ci, QHeaderView.ResizeMode.ResizeToContents)

        self.table_affectation.setAlternatingRowColors(True)
        self.table_affectation.verticalHeader().setVisible(False)
        self.table_affectation.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table_affectation.itemChanged.connect(self._on_affect_item_changed)
        avl.addWidget(self.table_affectation, stretch=1)

        act_a = QHBoxLayout()
        btn_fifo = QPushButton("⚖️ Répartir FIFO")
        btn_fifo.setToolTip(
            "Répartir automatiquement le montant de chaque ligne sur ses factures les plus anciennes"
            if est_virement else
            "Répartir automatiquement le montant saisi sur les factures les plus anciennes"
        )
        btn_fifo.clicked.connect(self._auto_affecter_montant)
        btn_fill_mt = QPushButton("📥 Total dû → Montant")
        btn_fill_mt.setToolTip(
            "Remplir le montant de chaque ligne de virement avec le total dû de son fournisseur"
            if est_virement else
            "Remplir le montant du document avec le total dû des factures ouvertes"
        )
        btn_fill_mt.clicked.connect(self._set_montant_from_open_factures)
        btn_clr_a = QPushButton("🧹 Vider")
        btn_clr_a.clicked.connect(self._clear_affectation)
        act_a.addWidget(btn_fifo)
        act_a.addWidget(btn_fill_mt)
        act_a.addWidget(btn_clr_a)
        act_a.addStretch()
        avl.addLayout(act_a)

        self.lbl_affect_summary = QLabel("Aucune facture ouverte chargée.")
        self.lbl_affect_summary.setWordWrap(True)
        self.lbl_affect_summary.setStyleSheet("font-weight:600; color:#1E3A8A; padding:4px 2px;")
        avl.addWidget(self.lbl_affect_summary)

        layout.addWidget(self.affectation_box, stretch=5)

    # ------------------------------------------------------------------
    # Listes déroulantes
    # ------------------------------------------------------------------
    @staticmethod
    def _selectionner(combo, valeur, defaut=-1):
        """Sélectionne l'élément de donnée 'valeur' ; sinon l'index 'defaut'
        (-1 = champ vide)."""
        idx = combo.findData(valeur) if valeur is not None else -1
        combo.setCurrentIndex(idx if idx >= 0 else defaut)

    def refresh_lists(self):
        """Recharge les listes (comptes de la société active, modèles, tiers)
        en CONSERVANT ce que l'utilisateur a déjà choisi s'il existe toujours.
        Un champ jamais renseigné reste vide."""
        compte_id = self.combo_compte.currentData()
        modele_id = self.combo_modele.currentData()
        tiers_id = self.combo_tiers.currentData() if self.combo_tiers is not None else None

        combos = [self.combo_compte, self.combo_modele]
        if self.combo_tiers is not None:
            combos.append(self.combo_tiers)
        for c in combos:
            c.blockSignals(True)

        self.combo_compte.clear()
        for c in db.list_comptes(societe_id=societe_context.courante_id()):
            self.combo_compte.addItem(f"{c['banque_nom']} - {c['numero']} ({c['titulaire']})", c["id"])
        self._selectionner(self.combo_compte, compte_id)

        self.combo_modele.clear()
        modeles = list(db.list_modeles(self.type_doc))
        for m in modeles:
            self.combo_modele.addItem(m["nom"], m["id"])
        defaut = next((i for i, m in enumerate(modeles) if m["par_defaut"]), 0)
        self._selectionner(self.combo_modele, modele_id, defaut=defaut if modeles else -1)

        if self.combo_tiers is not None:
            self.combo_tiers.clear()
            for t in db.list_tiers("fournisseur"):
                self.combo_tiers.addItem(f"[{t['type']}] {t['nom']}", t["id"])
            self._selectionner(self.combo_tiers, tiers_id)

        for c in combos:
            c.blockSignals(False)

        if self.lignes_widget is not None:
            self.lignes_widget.rafraichir_tiers()
        self._on_compte_changed()
        self._on_modele_changed()
        self._update_preview_lettres()

    def reinitialiser_formulaire(self, garder_compte=False):
        """Vide tous les champs à remplir. Avec garder_compte=True, le compte,
        le modèle et l'agence sont conservés (enchaînement de plusieurs
        documents sur le même compte)."""
        self.refresh_lists()
        if not garder_compte:
            self.combo_compte.setCurrentIndex(-1)
            self.edit_agence.clear()
        if self.combo_tiers is not None:
            self.combo_tiers.setCurrentIndex(-1)
            self.edit_adresse_tiers.clear()
        if self.lignes_widget is not None:
            self.lignes_widget.vider()
        self.edit_numero.clear()
        self.spin_montant.setValue(0)
        self.edit_lieu.clear()
        self.date_emission.vider()
        self.date_echeance.vider()
        self.edit_motif.clear()
        self._last_auto_motif = ""
        self._open_factures = []
        self._virement_benef_sig = []
        if self.table_affectation is not None:
            self.table_affectation.setRowCount(0)
            self._update_affect_summary()
        self._update_preview_lettres()

    def _on_tiers_changed(self):
        tid = self.combo_tiers.currentData() if self.combo_tiers is not None else None
        if tid is None:
            self._open_factures = []
            if self.table_affectation is not None:
                self.table_affectation.setRowCount(0)
                self._update_affect_summary()
            return
        row = next((t for t in db.list_tiers() if t["id"] == tid), None)
        if row:
            self.edit_adresse_tiers.setText(row["adresse"] or "")
        self._charger_factures_ouvertes_fournisseur(tid, row["nom"] if row else "")
        if self.spin_montant.value() > 0:
            self._auto_affecter_montant()

    def _charger_factures_ouvertes_fournisseur(self, tiers_id: int, tiers_nom: str = ""):
        """Charge les factures d'achat ouvertes (reste > 0) du fournisseur pour le dossier courant."""
        if self.table_affectation is None:
            return
        soc_id = societe_context.courante_id()
        soc_nom = societe_context.courante_nom() or "Dossier courant"
        self._open_factures = []
        try:
            from models import FactureAchat
            from reglement_groupe_dialog_qt import calculer_reste_a_payer_factures
            with db._session_scope() as s:
                q = s.query(FactureAchat.id)
                if soc_id is not None:
                    q = q.filter(FactureAchat.societe_id == soc_id)
                if tiers_nom:
                    q = q.filter(
                        (FactureAchat.fournisseur_tiers_id == tiers_id)
                        | (FactureAchat.fournisseur.ilike(tiers_nom.strip()))
                    )
                else:
                    q = q.filter(FactureAchat.fournisseur_tiers_id == tiers_id)
                fids = [fid for (fid,) in q.all()]
                rows = calculer_reste_a_payer_factures(s, "achat", fids) if fids else []
                self._open_factures = [r for r in rows if abs(float(r.get("reste", 0.0) or 0.0)) > 0.0005]
        except Exception as e:
            self._open_factures = []
            if self.lbl_affect_info is not None:
                self.lbl_affect_info.setText(f"Impossible de charger les factures ouvertes : {e}")
            return

        if self.affectation_box is not None:
            self.affectation_box.setTitle(
                f"📋 Factures ouvertes — {tiers_nom or 'Fournisseur'} ({soc_nom})"
            )
        if self.lbl_affect_info is not None:
            if self._open_factures:
                tot_du = sum(float(r.get("reste", 0.0)) for r in self._open_factures)
                self.lbl_affect_info.setText(
                    f"{len(self._open_factures)} facture(s) ouverte(s) pour ce fournisseur sur {soc_nom} "
                    f"(Total dû : {tot_du:,.3f} DT). Saisissez le montant pour répartir automatiquement."
                )
            else:
                self.lbl_affect_info.setText(
                    f"Aucune facture d'achat impayée pour {tiers_nom or 'ce fournisseur'} sur {soc_nom}."
                )

        self._updating_affect = True
        try:
            t = self.table_affectation
            t.setRowCount(len(self._open_factures))
            R = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            C = Qt.AlignmentFlag.AlignCenter
            L = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            for idx, f in enumerate(self._open_factures):
                is_av = bool(f.get("is_avoir"))
                d_f = f.get("date")
                d_str = d_f.strftime("%d/%m/%Y") if hasattr(d_f, "strftime") else str(d_f or "-")
                vals = [
                    (str(f.get("numero") or f"#{f['id']}"), L, False),
                    (d_str, C, False),
                    (f"{float(f.get('net_du', f.get('net_a_payer', f.get('ttc', 0.0))) or 0.0):.3f}", R, False),
                    (f"{float(f.get('reste', 0.0)):.3f}", R, False),
                    ("0.000", R, True),
                ]
                for col_i, (txt, align, editable) in enumerate(vals):
                    it = QTableWidgetItem(txt)
                    it.setTextAlignment(align)
                    if is_av and col_i in (0, 2, 3):
                        it.setForeground(QColor("#B91C1C"))
                    if not editable:
                        it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    t.setItem(idx, col_i, it)
        finally:
            self._updating_affect = False
        self._update_affect_summary()

    def _on_virement_lignes_changed(self):
        """Met à jour les factures ouvertes et l'affectation FIFO pour chaque ligne de virement."""
        if self.type_doc != "virement" or self.lignes_widget is None or self.table_affectation is None:
            return
        tbl = self.lignes_widget.table
        sig: list[tuple[int, int | None, str]] = []
        for r in range(tbl.rowCount()):
            ligne = self.lignes_widget._ligne_depuis_widgets(r)
            nom = str(ligne.get("nom") or "").strip()
            raw_tid = ligne.get("tiers_id")
            tid: int | None = int(raw_tid) if isinstance(raw_tid, (int, str)) and str(raw_tid).isdigit() else None
            if nom or tid is not None:
                sig.append((r, tid, nom))
        if sig != self._virement_benef_sig:
            self._virement_benef_sig = sig
            self._charger_factures_ouvertes_virement(sig)
        if self.chk_affecter_reglement is None or self.chk_affecter_reglement.isChecked():
            self._auto_affecter_montant()

    def _charger_factures_ouvertes_virement(self, benef_lines: list[tuple[int, int | None, str]]):
        """Charge les factures d'achat ouvertes (reste > 0) pour chaque ligne bénéficiaire du virement."""
        if self.table_affectation is None:
            return
        soc_id = societe_context.courante_id()
        soc_nom = societe_context.courante_nom() or "Dossier courant"
        self._open_factures = []
        if benef_lines:
            try:
                from models import FactureAchat
                from reglement_groupe_dialog_qt import calculer_reste_a_payer_factures
                with db._session_scope() as s:
                    for row_idx, tid, nom in benef_lines:
                        q = s.query(FactureAchat.id)
                        if soc_id is not None:
                            q = q.filter(FactureAchat.societe_id == soc_id)
                        if tid is not None and nom:
                            q = q.filter(
                                (FactureAchat.fournisseur_tiers_id == tid)
                                | (FactureAchat.fournisseur.ilike(nom))
                            )
                        elif tid is not None:
                            q = q.filter(FactureAchat.fournisseur_tiers_id == tid)
                        elif nom:
                            q = q.filter(FactureAchat.fournisseur.ilike(nom))
                        else:
                            continue
                        fids = [fid for (fid,) in q.all()]
                        rows = calculer_reste_a_payer_factures(s, "achat", fids) if fids else []
                        for f in rows:
                            if abs(float(f.get("reste", 0.0) or 0.0)) > 0.0005:
                                f_copy = dict(f)
                                f_copy["_line_row"] = row_idx
                                f_copy["_line_num"] = row_idx + 1
                                f_copy["_tiers_nom"] = nom or f"Ligne {row_idx + 1}"
                                self._open_factures.append(f_copy)
            except Exception as e:
                self._open_factures = []
                if self.lbl_affect_info is not None:
                    self.lbl_affect_info.setText(f"Impossible de charger les factures ouvertes : {e}")
                return

        if self.affectation_box is not None:
            self.affectation_box.setTitle(f"📋 Factures ouvertes par ligne ({soc_nom})")
        if self.lbl_affect_info is not None:
            if self._open_factures:
                tot_du = sum(float(r.get("reste", 0.0)) for r in self._open_factures)
                nb_l = len({r["_line_row"] for r in self._open_factures})
                self.lbl_affect_info.setText(
                    f"{len(self._open_factures)} facture(s) ouverte(s) sur {nb_l} ligne(s) "
                    f"({soc_nom}, total dû : {tot_du:,.3f} DT)."
                )
            elif benef_lines:
                self.lbl_affect_info.setText(
                    f"Aucune facture d'achat impayée pour les bénéficiaires saisis sur {soc_nom}."
                )
            else:
                self.lbl_affect_info.setText(
                    "Sélectionnez un bénéficiaire et saisissez son montant sur chaque ligne de virement "
                    "pour affecter le règlement aux factures d'achat ouvertes du dossier."
                )

        self._updating_affect = True
        try:
            t = self.table_affectation
            t.setRowCount(len(self._open_factures))
            R = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            C = Qt.AlignmentFlag.AlignCenter
            L = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            for idx, f in enumerate(self._open_factures):
                is_av = bool(f.get("is_avoir"))
                d_f = f.get("date")
                d_str = d_f.strftime("%d/%m/%Y") if hasattr(d_f, "strftime") else str(d_f or "-")
                line_lbl = f"#{f['_line_num']} · {f['_tiers_nom']}"
                vals = [
                    (line_lbl, L, False),
                    (str(f.get("numero") or f"#{f['id']}"), L, False),
                    (d_str, C, False),
                    (f"{float(f.get('net_du', f.get('net_a_payer', f.get('ttc', 0.0))) or 0.0):.3f}", R, False),
                    (f"{float(f.get('reste', 0.0)):.3f}", R, False),
                    ("0.000", R, True),
                ]
                for col_i, (txt, align, editable) in enumerate(vals):
                    it = QTableWidgetItem(txt)
                    it.setTextAlignment(align)
                    if is_av and col_i in (1, 3, 4):
                        it.setForeground(QColor("#B91C1C"))
                    if not editable:
                        it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    t.setItem(idx, col_i, it)
        finally:
            self._updating_affect = False
        self._update_affect_summary()

    def _on_montant_changed_affectation(self):
        if self.table_affectation is None or not self._open_factures:
            return
        if self.chk_affecter_reglement is not None and not self.chk_affecter_reglement.isChecked():
            return
        self._auto_affecter_montant()

    def _auto_affecter_montant(self):
        """Répartit automatiquement le montant saisi sur les factures ouvertes (FIFO)."""
        if self.table_affectation is None or not self._open_factures:
            return
        from reglement_groupe_dialog_qt import repartir_montant_fifo

        if self.type_doc == "virement" and self.lignes_widget is not None:
            tbl = self.lignes_widget.table
            # Montant par ligne du tableau des bénéficiaires
            line_amounts: dict[int, float] = {}
            for r in range(tbl.rowCount()):
                lg = self.lignes_widget._ligne_depuis_widgets(r)
                line_amounts[r] = float(lg.get("montant") or 0.0)

            # Répartir ligne par ligne en évitant de dépasser le reste dû si une même facture apparaît 2 fois
            remaining_by_fid: dict[int, float] = {
                int(f["id"]): float(f.get("reste", 0.0) or 0.0) for f in self._open_factures
            }
            alloc_by_row: dict[int, float] = {}
            by_line: dict[int, list[tuple[int, dict]]] = {}
            for idx, f in enumerate(self._open_factures):
                by_line.setdefault(int(f.get("_line_row", 0)), []).append((idx, f))

            for line_r in sorted(by_line.keys()):
                mt_line = line_amounts.get(line_r, 0.0)
                if mt_line <= 0.0005:
                    continue
                sub_rows = []
                idx_by_fid: dict[int, int] = {}
                for idx, f in by_line[line_r]:
                    fid = int(f["id"])
                    rem = remaining_by_fid.get(fid, 0.0)
                    if abs(rem) > 0.0005:
                        sub_rows.append({
                            "id": fid,
                            "reste": rem,
                            "date": f.get("date"),
                            "is_avoir": bool(f.get("is_avoir")),
                        })
                        idx_by_fid[fid] = idx
                alloc = repartir_montant_fifo(sub_rows, mt_line)
                for fid, part in alloc.items():
                    part_f = round(float(part or 0.0), 3)
                    if abs(part_f) > 0.0005 and fid in idx_by_fid:
                        alloc_by_row[idx_by_fid[fid]] = part_f
                        rem_next = round(remaining_by_fid[fid] - part_f, 3)
                        remaining_by_fid[fid] = min(0.0, rem_next) if remaining_by_fid[fid] < 0 else max(0.0, rem_next)

            self._updating_affect = True
            try:
                for idx in range(len(self._open_factures)):
                    part = alloc_by_row.get(idx, 0.0)
                    it = self.table_affectation.item(idx, self._col_affect)
                    if it is not None:
                        it.setText(f"{part:.3f}")
            finally:
                self._updating_affect = False
            self._update_affect_summary()
            return

        alloc = repartir_montant_fifo(self._open_factures, self.spin_montant.value())
        self._updating_affect = True
        try:
            for idx, f in enumerate(self._open_factures):
                part = float(alloc.get(f["id"], 0.0) or 0.0)
                it = self.table_affectation.item(idx, self._col_affect)
                if it is not None:
                    it.setText(f"{part:.3f}")
        finally:
            self._updating_affect = False
        self._update_affect_summary()

    def _set_montant_from_open_factures(self):
        if not self._open_factures:
            return
        if self.type_doc == "virement" and self.lignes_widget is not None:
            tot_by_line: dict[int, float] = {}
            for f in self._open_factures:
                lr = int(f.get("_line_row", 0))
                tot_by_line[lr] = round(tot_by_line.get(lr, 0.0) + float(f.get("reste", 0.0) or 0.0), 3)
            tbl = self.lignes_widget.table
            cur_r = tbl.currentRow()
            target_rows = [cur_r] if (cur_r in tot_by_line) else sorted(tot_by_line.keys())
            for r in target_rows:
                w_mt = tbl.cellWidget(r, 3)
                if w_mt is not None and hasattr(w_mt, "setValue") and tot_by_line.get(r, 0.0) > 0:
                    w_mt.setValue(tot_by_line[r])
            return
        tot_du = round(sum(float(r.get("reste", 0.0) or 0.0) for r in self._open_factures), 3)
        if tot_du > 0:
            self.spin_montant.setValue(tot_du)

    def _clear_affectation(self):
        if self.table_affectation is None:
            return
        self._updating_affect = True
        try:
            for r in range(self.table_affectation.rowCount()):
                it = self.table_affectation.item(r, self._col_affect)
                if it is not None:
                    it.setText("0.000")
        finally:
            self._updating_affect = False
        self._update_affect_summary()

    def _on_affect_item_changed(self, item: QTableWidgetItem):
        if self._updating_affect or item.column() != self._col_affect:
            return
        raw = item.text().replace(" ", "").replace(",", ".")
        try:
            val = float(raw)
        except ValueError:
            val = 0.0
        r = item.row()
        if 0 <= r < len(self._open_factures):
            max_du = float(self._open_factures[r].get("reste", 0.0) or 0.0)
            if self._open_factures[r].get("is_avoir") or max_du < 0.0:
                val = max(max_du, min(0.0, val))
            else:
                val = min(max(0.0, val), max_du)
        else:
            val = max(0.0, val)
        self._updating_affect = True
        try:
            item.setText(f"{val:.3f}")
        finally:
            self._updating_affect = False
        self._update_affect_summary()

    def _get_allocations(self) -> list[tuple[int, float]]:
        if self.table_affectation is None:
            return []
        by_fid: dict[int, float] = {}
        max_by_fid: dict[int, float] = {}
        for idx, f in enumerate(self._open_factures):
            it = self.table_affectation.item(idx, self._col_affect)
            if it is None:
                continue
            try:
                v = float(it.text().replace(" ", "").replace(",", "."))
            except ValueError:
                v = 0.0
            if abs(v) > 0.0005:
                fid = int(f["id"])
                max_by_fid[fid] = float(f.get("reste", 0.0) or 0.0)
                by_fid[fid] = round(by_fid.get(fid, 0.0) + v, 3)
        out: list[tuple[int, float]] = []
        for fid, amt in by_fid.items():
            if abs(amt) <= 0.0005:
                continue
            lim = max_by_fid.get(fid, amt)
            clamped = round(max(lim, min(0.0, amt)), 3) if lim < 0.0 else round(min(max(0.0, amt), lim), 3)
            if abs(clamped) > 0.0005:
                out.append((fid, clamped))
        return out

    def _update_affect_summary(self):
        if self.lbl_affect_summary is None:
            return
        if not self._open_factures:
            self.lbl_affect_summary.setText("Aucune facture ouverte à affecter.")
            return
        # Éviter de compter deux fois la même facture si un fournisseur est répété sur 2 lignes
        unique_reste = {int(f["id"]): float(f.get("reste", 0.0) or 0.0) for f in self._open_factures}
        tot_du = round(sum(unique_reste.values()), 3)
        allocs = self._get_allocations()
        tot_aff = round(sum(v for _, v in allocs), 3)
        mt_doc = round(self._montant(), 3)
        ecart = round(mt_doc - tot_aff, 3)
        if ecart < -0.001:
            self.lbl_affect_summary.setStyleSheet("color:#DC2626; font-weight:700;")
            self.lbl_affect_summary.setText(
                f"⚠️ Dépassement affectation : {tot_aff:,.3f} DT > Montant titre {mt_doc:,.3f} DT "
                f"(excédent {abs(ecart):,.3f} DT)"
            )
        else:
            self.lbl_affect_summary.setStyleSheet("")
            self.lbl_affect_summary.setText(
                f"Total dû : {tot_du:,.3f} DT  ·  Affecté : {tot_aff:,.3f} DT ({len(allocs)} fact.)  ·  "
                f"Solde non affecté : {max(0.0, ecart):,.3f} DT"
            )
        # Auto-remplir le motif avec les numéros de factures affectées si non personnalisé
        cur_motif = self.edit_motif.text().strip()
        if not cur_motif or cur_motif == self._last_auto_motif:
            if allocs:
                aff_ids = {fid for fid, _ in allocs}
                nums = [str(f.get("numero") or f"#{f['id']}") for f in self._open_factures if f["id"] in aff_ids]
                new_m = "Règlement Fact. " + ", ".join(nums[:5]) + ("…" if len(nums) > 5 else "")
                self._last_auto_motif = new_m
                self.edit_motif.setText(new_m)
            elif cur_motif == self._last_auto_motif:
                self._last_auto_motif = ""
                self.edit_motif.clear()

    def affecter_facture_cible(self, facture_id: int, montant: float) -> bool:
        """Affecte en priorité le montant donné sur une facture précise (si elle est ouverte)."""
        if self.table_affectation is None or not self._open_factures:
            return False
        target_idx = next(
            (i for i, f in enumerate(self._open_factures) if int(f["id"]) == facture_id),
            None,
        )
        if target_idx is None:
            return False
        target_line = self._open_factures[target_idx].get("_line_row")
        max_du = float(self._open_factures[target_idx].get("reste", 0.0) or 0.0)
        part = round(min(max(0.0, float(montant)), max_du), 3)
        self._updating_affect = True
        try:
            for idx, f in enumerate(self._open_factures):
                if target_line is not None and f.get("_line_row") != target_line:
                    continue
                it = self.table_affectation.item(idx, self._col_affect)
                if it is not None:
                    it.setText(f"{part:.3f}" if idx == target_idx else "0.000")
        finally:
            self._updating_affect = False
        self._update_affect_summary()
        return True

    def _on_compte_changed(self):
        if (_le_c := self.combo_compte.lineEdit()) is not None:
            _le_c.setCursorPosition(0)
        if self.type_doc not in ("traite", "virement"):
            return
        compte = self._get_selected_compte()
        self.edit_agence.setText((compte["agence"] or "") if compte else "")
        if self.type_doc == "virement":
            self._selectionner_modele_virement_adapte()

    def _selectionner_modele_virement_adapte(self) -> None:
        """Si le modèle de virement actuel n'accepte qu'un seul bénéficiaire, bascule
        automatiquement vers un modèle multi-bénéficiaires (priorité à la banque du compte)."""
        if self.type_doc != "virement" or self._max_lignes_modele() > 1:
            return
        compte = self._get_selected_compte()
        b_id = compte["banque_id"] if compte else None
        b_nom = (compte.get("banque_nom") or "").strip().lower() if compte else ""
        modeles = list(db.list_modeles("virement"))

        def _nb_lignes(m) -> int:
            try:
                champs = json.loads(m["champs_json"])
            except (TypeError, ValueError):
                return 1
            n = sum(1 for c in champs if re.fullmatch(r"LIGNE\d+_NOM", c.get("key", "")))
            return n if n > 0 else 1

        multi = [m for m in modeles if _nb_lignes(m) > 1]
        if not multi:
            return
        best = None
        if b_id is not None:
            best = next((m for m in multi if m.get("banque_id") == b_id), None)
        if best is None and b_nom:
            best = next((m for m in multi if b_nom in (m.get("nom") or "").lower()), None)
        if best is None:
            best = multi[0]
        idx = self.combo_modele.findData(best["id"])
        if idx >= 0:
            self.combo_modele.setCurrentIndex(idx)

    def _max_lignes_modele(self):
        """Nombre de lignes de bénéficiaires prévues par le modèle de virement
        sélectionné (champs LIGNE1_NOM, LIGNE2_NOM...). Un modèle ancien, à un
        seul bénéficiaire, accepte 1 ligne."""
        modele = self._get_selected_modele()
        if not modele:
            return 1
        try:
            champs = json.loads(modele["champs_json"])
        except (TypeError, ValueError):
            return 1
        n = sum(1 for c in champs if re.fullmatch(r"LIGNE\d+_NOM", c.get("key", "")))
        return n if n > 0 else 1

    def _on_modele_changed(self):
        if (_le_m := self.combo_modele.lineEdit()) is not None:
            _le_m.setCursorPosition(0)
        if self.lignes_widget is not None:
            self.lignes_widget.definir_max_lignes(self._max_lignes_modele())

    # ------------------------------------------------------------------
    # Lecture du formulaire
    # ------------------------------------------------------------------
    def _montant(self):
        """Montant du document : total des lignes pour un virement."""
        if self.lignes_widget is not None:
            return self.lignes_widget.total()
        return self.spin_montant.value()

    def _date_emission(self):
        return self.date_emission.date()

    def _date_echeance(self):
        return self.date_echeance.date()

    def _update_preview_lettres(self):
        montant = self._montant()
        texte = montant_en_lettres(montant) if montant > 0 else ""
        self.label_lettres.setText(texte)

    def _get_selected_tiers(self):
        if self.combo_tiers is None:
            return None
        tid = self.combo_tiers.currentData()
        if tid is None:
            return None
        return next((t for t in db.list_tiers() if t["id"] == tid), None)

    def _get_selected_compte(self):
        cid = self.combo_compte.currentData()
        if cid is None:
            return None
        return next((c for c in db.list_comptes() if c["id"] == cid), None)

    def _get_selected_modele(self):
        mid = self.combo_modele.currentData()
        if mid is None:
            return None
        return db.get_modele(mid)

    def _build_valeurs(self):
        tiers = self._get_selected_tiers()
        compte = self._get_selected_compte()
        d_em = self._date_emission()
        d_ech = self._date_echeance()
        date_em = d_em.toString("dd/MM/yyyy") if d_em else ""
        date_ech = d_ech.toString("dd/MM/yyyy") if d_ech else ""
        lignes = self.lignes_widget.lignes() if self.lignes_widget is not None else None

        valeurs, lettres = construire_valeurs(
            self.type_doc, compte, tiers, self.edit_numero.text(), self._montant(),
            self.edit_lieu.text(), date_em, date_ech, self.edit_motif.text(),
            self.edit_agence.text(), self.edit_adresse_tiers.text(), lignes=lignes,
        )
        return valeurs, lettres

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------
    def _validate(self, verifier_plafond=True):
        """
        Validation générique.

        verifier_plafond : si False, saute le contrôle de plafond et de
        péremption du chéquier. Utilisé par exporter_pdf(), car l'export
        PDF est un acte d'archivage, pas une émission : on veut pouvoir
        archiver un document hors plafond (par exemple pour l'envoyer au
        service concerné en vue d'une décision), tandis que l'impression
        papier reste bloquée par _validate(verifier_plafond=True) depuis
        previsualiser() et imprimer().
        """
        if self.combo_compte.currentData() is None:
            QMessageBox.warning(self, "Erreur",
                                 "Veuillez sélectionner le compte à débiter "
                                 "(créez-le d'abord dans « Banques & Comptes » s'il n'existe pas).")
            return False
        if self.combo_modele.currentData() is None:
            QMessageBox.warning(self, "Erreur", "Aucun modèle disponible pour ce type de document.")
            return False

        if self.lignes_widget is not None:
            erreur = self.lignes_widget.valider()
            if erreur:
                QMessageBox.warning(self, "Erreur", erreur)
                return False
            nb = len(self.lignes_widget.lignes())
            maxi = self._max_lignes_modele()
            if nb > maxi:
                QMessageBox.warning(
                    self, "Erreur",
                    f"Ce modèle ne prévoit que {maxi} ligne(s) de bénéficiaires, "
                    f"mais {nb} sont saisies. Choisissez un modèle à plus de lignes "
                    f"ou répartissez les bénéficiaires sur plusieurs ordres de virement."
                )
                return False
        else:
            if self.combo_tiers is None or self.combo_tiers.currentData() is None:
                QMessageBox.warning(self, "Erreur", "Veuillez sélectionner un fournisseur/bénéficiaire.")
                return False
            if self.spin_montant.value() <= 0:
                QMessageBox.warning(self, "Erreur", "Veuillez saisir le montant (supérieur à 0).")
                return False

        d_em = self._date_emission()
        if d_em is None:
            QMessageBox.warning(self, "Erreur",
                                 "Veuillez saisir la date d'émission au format jj/mm/aaaa.")
            return False
        if self.type_doc == "traite":
            d_ech = self._date_echeance()
            if d_ech is None:
                QMessageBox.warning(self, "Erreur",
                                     "Veuillez saisir la date d'échéance au format jj/mm/aaaa.")
                return False
            if d_ech <= d_em:
                QMessageBox.warning(self, "Erreur",
                                     "La date d'échéance doit être postérieure à la date d'émission.")
                return False
        if verifier_plafond and not self._verifier_plafond_et_peremption():
            return False
        return True

    def _verifier_plafond_et_peremption(self):
        if self.type_doc != "cheque":
            return True

        modele = self._get_selected_modele()
        if not modele:
            return True

        montant = self._montant()
        date_ref = self._date_emission()
        if date_ref is None:
            return True

        plafond = modele["plafond"]
        if plafond is not None and montant > plafond:
            QMessageBox.warning(
                self, "Plafond dépassé",
                f"Le montant saisi ({montant:,.3f} DT) dépasse le plafond autorisé "
                f"pour ce chéquier ({plafond:,.3f} DT), tel que détecté sur le scan "
                f"du chèque vierge.\n\n"
                f"Modèle: {modele['nom']}\n"
                f"Veuillez réduire le montant ou choisir un autre modèle/chéquier.\n\n"
                f"Note : l'export PDF reste possible (bouton « Exporter en PDF… ») "
                f"pour archiver ce document hors plafond."
            )
            return False

        date_expiration = modele["date_expiration"]
        if date_expiration:
            exp = QDate.fromString(date_expiration, "yyyy-MM-dd")
            if exp.isValid() and date_ref > exp:
                QMessageBox.warning(
                    self, "Chéquier périmé",
                    f"La date de péremption de ce chéquier ({exp.toString('dd/MM/yyyy')}), "
                    f"détectée sur le scan du chèque vierge, est dépassée par rapport "
                    f"à la date d'émission ({date_ref.toString('dd/MM/yyyy')}).\n\n"
                    f"Modèle: {modele['nom']}\n"
                    f"Impression bloquée. Veuillez utiliser un autre chéquier."
                )
                return False
            elif exp.isValid() and date_ref.addDays(15) >= exp:
                QMessageBox.information(
                    self, "Attention - péremption proche",
                    f"La date de péremption de ce chéquier approche "
                    f"({exp.toString('dd/MM/yyyy')})."
                )
        return True

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def scanner_et_ajuster(self):
        modele_id = self.combo_modele.currentData()
        if modele_id is None:
            QMessageBox.warning(self, "Erreur", "Aucun modèle sélectionné pour ce type de document.")
            return
        modele = db.get_modele(modele_id)
        if not modele:
            return
        dlg = ScanAdjustDialog(self, modele_row=modele)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            data: dict = dlg.get_modele_data()
            plafond_raw = data.get("plafond")
            plafond_val = float(plafond_raw) if isinstance(plafond_raw, (int, float)) else None
            exp_raw = data.get("date_expiration")
            exp_val = exp_raw if isinstance(exp_raw, str) else None
            fond_raw = data.get("fond_image")
            fond_val = fond_raw if isinstance(fond_raw, str) else None
            db.update_modele(
                modele["id"], modele["nom"], modele["banque_id"],
                data["largeur_mm"], data["hauteur_mm"], data["champs"],
                plafond_val, exp_val, fond_val,
                conserver_fond_existant=bool(data.get("conserver_fond_existant", False)),
            )
            self._on_modele_changed()
            QMessageBox.information(self, "Modèle mis à jour",
                                     "Le positionnement (et, le cas échéant, le plafond/date "
                                     "de péremption et le scan de fond) a été enregistré pour ce modèle.")

    def previsualiser(self):
        # Contrôle plafond/péremption actif (verifier_plafond=True).
        if not self._validate():
            return
        allocs_pre = (
            self._get_allocations()
            if (self.chk_affecter_reglement is not None and self.chk_affecter_reglement.isChecked())
            else []
        )
        if allocs_pre:
            tot_aff_pre = round(sum(amt for _, amt in allocs_pre), 3)
            mt_titre = round(self._montant(), 3)
            if tot_aff_pre > mt_titre + 0.001:
                QMessageBox.warning(
                    self, "Affectation invalide",
                    f"Le montant affecté aux factures ({tot_aff_pre:,.3f} DT) dépasse "
                    f"le montant du titre ({mt_titre:,.3f} DT).\n"
                    "Veuillez ajuster les montants affectés avant d'imprimer."
                )
                return
        modele = self._get_selected_modele()
        if not modele:
            return
        champs = json.loads(modele["champs_json"])
        valeurs, _ = self._build_valeurs()
        print_service.print_preview(champs, valeurs, modele["largeur_mm"], modele["hauteur_mm"],
                                     self, fond_image=db.resoudre_fond(modele["fond_image"]),
                                     type_doc=self.type_doc)

    def imprimer(self):
        # Contrôle plafond/péremption actif (verifier_plafond=True).
        if not self._validate():
            return
        allocs_pre = (
            self._get_allocations()
            if (self.chk_affecter_reglement is not None and self.chk_affecter_reglement.isChecked())
            else []
        )
        if allocs_pre:
            tot_aff_pre = round(sum(amt for _, amt in allocs_pre), 3)
            mt_titre = round(self._montant(), 3)
            if tot_aff_pre > mt_titre + 0.001:
                QMessageBox.warning(
                    self, "Affectation invalide",
                    f"Le montant affecté aux factures ({tot_aff_pre:,.3f} DT) dépasse "
                    f"le montant du titre ({mt_titre:,.3f} DT).\n"
                    "Veuillez ajuster les montants affectés avant d'imprimer."
                )
                return
        modele = self._get_selected_modele()
        if not modele:
            return
        champs = json.loads(modele["champs_json"])
        valeurs, lettres_complet = self._build_valeurs()

        ok = print_service.print_direct(champs, valeurs, modele["largeur_mm"], modele["hauteur_mm"],
                                         self, fond_image=db.resoudre_fond(modele["fond_image"]),
                                         type_doc=self.type_doc)
        if not ok:
            return  # impression annulée par l'utilisateur

        lignes = self.lignes_widget.lignes() if self.lignes_widget is not None else None
        if lignes:
            # Virement multi-bénéficiaires : le tiers « principal » du document
            # est celui de la 1re ligne (None si son nom a été saisi à la main).
            tiers_id = lignes[0]["tiers_id"]
        else:
            tiers_id = self.combo_tiers.currentData() if self.combo_tiers is not None else None

        d_em = self._date_emission()
        d_ech = self._date_echeance()
        d_em_str = d_em.toString("yyyy-MM-dd") if d_em is not None else ""
        allocs_to_save = (
            self._get_allocations()
            if (self.chk_affecter_reglement is not None and self.chk_affecter_reglement.isChecked())
            else []
        )
        valeurs_store = dict(valeurs)
        if allocs_to_save:
            valeurs_store["_allocations"] = [[fid, amt] for fid, amt in allocs_to_save]
        db.add_document(
            type_=self.type_doc,
            modele_id=modele["id"],
            compte_id=self.combo_compte.currentData(),
            tiers_id=tiers_id,
            numero=self.edit_numero.text(),
            montant=self._montant(),
            montant_lettres=lettres_complet,
            date_emission=d_em_str,
            date_echeance=d_ech.toString("yyyy-MM-dd") if (self.type_doc == "traite" and d_ech is not None) else None,
            lieu=self.edit_lieu.text(),
            motif=self.edit_motif.text(),
            donnees_extra=valeurs_store,
            lignes=lignes,
            societe_id=societe_context.courante_id(),
        )

        # Appliquer le règlement sur les factures d'achat ouvertes affectées (par dossier)
        aff_msg = ""
        if allocs_to_save:
            try:
                from datetime import date as _date
                from reglement_groupe_dialog_qt import appliquer_reglement_groupe
                mode_map = {"cheque": "Chèque", "traite": "Traite", "virement": "Virement"}
                d_pay = _date(d_em.year(), d_em.month(), d_em.day()) if d_em and d_em.isValid() else _date.today()
                with db._session_scope() as s:
                    nb_maj, tot_reg = appliquer_reglement_groupe(
                        s,
                        sens="achat",
                        allocations=allocs_to_save,
                        mode_paiement=mode_map.get(self.type_doc, "Chèque"),
                        date_paiement=d_pay,
                        reference_paiement=self.edit_numero.text().strip(),
                    )
                aff_msg = f"\n✅ Règlement affecté sur {nb_maj} facture(s) ouverte(s) ({tot_reg:,.3f} DT)."
            except Exception as e:
                aff_msg = f"\n⚠️ Document enregistré, mais échec affectation factures : {e}"

        QMessageBox.information(
            self, "Succès",
            f"Document imprimé et enregistré dans l'historique.{aff_msg}"
        )
        # Formulaire vidé pour le document suivant ; compte et modèle conservés.
        self.reinitialiser_formulaire(garder_compte=True)

    def enregistrer_especes(self):
        """Enregistre un règlement en espèces dans l'historique et l'affecte aux factures ouvertes."""
        tiers_id = self.combo_tiers.currentData() if self.combo_tiers is not None else None
        if tiers_id is None:
            QMessageBox.warning(self, "Champ requis", "Veuillez sélectionner un fournisseur / bénéficiaire.")
            return
        mt = round(float(self.spin_montant.value() or 0.0), 3)
        if mt <= 0.0005:
            QMessageBox.warning(self, "Champ requis", "Veuillez saisir un montant supérieur à 0.")
            return

        d_em = self._date_emission()
        from datetime import date as _date
        d_pay = _date(d_em.year(), d_em.month(), d_em.day()) if (d_em and d_em.isValid()) else _date.today()
        d_em_str = d_pay.strftime("%Y-%m-%d")
        ref_txt = self.edit_numero.text().strip()
        allocs_to_save = (
            self._get_allocations()
            if (self.chk_affecter_reglement is not None and self.chk_affecter_reglement.isChecked())
            else []
        )
        if allocs_to_save:
            tot_aff_esp = round(sum(amt for _, amt in allocs_to_save), 3)
            if tot_aff_esp > mt + 0.001:
                QMessageBox.warning(
                    self, "Affectation invalide",
                    f"Le montant affecté aux factures ({tot_aff_esp:,.3f} DT) dépasse "
                    f"le montant du règlement en espèces ({mt:,.3f} DT)."
                )
                return
        valeurs_store: dict = {}
        if allocs_to_save:
            valeurs_store["_allocations"] = [[fid, amt] for fid, amt in allocs_to_save]

        db.add_document(
            type_="especes",
            modele_id=None,
            compte_id=None,
            tiers_id=tiers_id,
            numero=ref_txt or "ESPÈCES",
            montant=mt,
            montant_lettres=montant_en_lettres(mt),
            date_emission=d_em_str,
            date_echeance=None,
            lieu=self.edit_lieu.text().strip(),
            motif=self.edit_motif.text().strip() or "Règlement en espèces",
            donnees_extra=valeurs_store,
            statut="enregistre",
            societe_id=societe_context.courante_id(),
        )

        aff_msg = ""
        if allocs_to_save:
            try:
                from reglement_groupe_dialog_qt import appliquer_reglement_groupe
                with db._session_scope() as s:
                    nb_maj, tot_reg = appliquer_reglement_groupe(
                        s,
                        sens="achat",
                        allocations=allocs_to_save,
                        mode_paiement="Espèces",
                        date_paiement=d_pay,
                        reference_paiement=ref_txt,
                    )
                aff_msg = f"\n✅ Règlement affecté sur {nb_maj} facture(s) ouverte(s) ({tot_reg:,.3f} DT)."
            except Exception as e:
                aff_msg = f"\n⚠️ Règlement enregistré, mais échec affectation factures : {e}"

        QMessageBox.information(
            self, "Succès",
            f"Règlement en espèces ({mt:,.3f} DT) enregistré dans l'historique.{aff_msg}",
        )
        self.reinitialiser_formulaire(garder_compte=True)

    def exporter_pdf(self):
        """
        Exporte le document en cours en PDF, SANS l'enregistrer dans
        l'historique (contrairement à « Imprimer et enregistrer »).

        Le contrôle de plafond / péremption du chéquier est volontairement
        désactivé pour cette opération (verifier_plafond=False) : un export
        PDF est un acte d'archivage, pas une émission. L'utilisateur peut
        vouloir archiver un document hors plafond pour l'envoyer à sa
        banque ou à son service comptable. L'impression papier, elle, reste
        protégée par _validate() dans previsualiser() et imprimer().
        """
        if not self._validate(verifier_plafond=False):
            return
        modele = self._get_selected_modele()
        if not modele:
            return
        champs = json.loads(modele["champs_json"])
        valeurs, _ = self._build_valeurs()

        numero = self.edit_numero.text().strip()
        nom_defaut = f"{self.type_doc}_{numero}.pdf" if numero else f"{self.type_doc}.pdf"
        chemin, _ = QFileDialog.getSaveFileName(
            self, "Exporter le document en PDF", nom_defaut, "Fichiers PDF (*.pdf)"
        )
        if not chemin:
            return
        if not chemin.lower().endswith(".pdf"):
            chemin += ".pdf"

        ok = print_service.export_pdf(
            champs, valeurs, modele["largeur_mm"], modele["hauteur_mm"],
            chemin, fond_image=db.resoudre_fond(modele["fond_image"]),
            type_doc=self.type_doc,
        )
        if ok:
            QMessageBox.information(
                self, "PDF créé",
                f"Le PDF a été enregistré :\n{chemin}\n\n"
                f"Note : ce document n'a pas été ajouté à l'historique "
                f"(utilisez « Imprimer et enregistrer » pour cela)."
            )
        else:
            QMessageBox.warning(
                self, "Échec de l'export",
                "L'export PDF a échoué. Consultez logs/app.log pour plus de détails."
            )
