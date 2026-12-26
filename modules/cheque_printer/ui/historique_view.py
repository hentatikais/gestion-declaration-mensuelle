# -*- coding: utf-8 -*-
"""Historique des documents émis : consultation, filtres, réimpression."""

import json
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTableWidget, QTableWidgetItem,
    QPushButton, QComboBox, QDateEdit, QLabel, QHeaderView, QMessageBox, QDialog,
    QFileDialog
)
from PySide6.QtCore import Qt, QDate

from modules.cheque_printer import database as db
from modules.cheque_printer import print_service
from modules.cheque_printer import societe_context
from modules.cheque_printer.document_logic import construire_valeurs
from modules.cheque_printer.ui.modifier_document_dialog import ModifierDocumentDialog
from modules.cheque_printer.ui.searchable_combo import rendre_filtrable


class HistoriqueView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_ui()
        self.refresh()

    def _build_ui(self):
        layout = QVBoxLayout(self)

        toolbar = QHBoxLayout()
        self.combo_type = QComboBox()
        self.combo_type.addItems(["Tous", "cheque", "traite", "virement", "especes"])
        self.combo_type.currentTextChanged.connect(self.refresh)

        self.combo_tiers = QComboBox()
        self.combo_tiers.addItem("Tous les tiers", None)
        for t in db.list_tiers():
            self.combo_tiers.addItem(t["nom"], t["id"])
        rendre_filtrable(self.combo_tiers)
        le_tiers = self.combo_tiers.lineEdit()
        if le_tiers is not None:
            le_tiers.setPlaceholderText("Rechercher un tiers...")
        self.combo_tiers.currentIndexChanged.connect(self.refresh)

        self.date_debut = QDateEdit(QDate.currentDate().addMonths(-3))
        self.date_debut.setCalendarPopup(True)
        self.date_fin = QDateEdit(QDate.currentDate().addYears(2))
        self.date_fin.setCalendarPopup(True)
        btn_filtrer = QPushButton("Filtrer")
        btn_filtrer.clicked.connect(self.refresh)
        btn_reimprimer = QPushButton("Réimprimer")
        btn_reimprimer.clicked.connect(self.reimprimer)
        btn_pdf = QPushButton("Exporter en PDF…")
        btn_pdf.setToolTip("Exporter le document sélectionné au format PDF.")
        btn_pdf.clicked.connect(self.exporter_pdf)
        btn_modifier = QPushButton("Modifier (corriger une erreur)")
        btn_modifier.clicked.connect(self.modifier)
        btn_supprimer = QPushButton("Supprimer")
        btn_supprimer.clicked.connect(self.supprimer)

        toolbar.addWidget(QLabel("Type:"))
        toolbar.addWidget(self.combo_type)
        toolbar.addWidget(QLabel("Tiers:"))
        toolbar.addWidget(self.combo_tiers)
        toolbar.addWidget(QLabel("Du:"))
        toolbar.addWidget(self.date_debut)
        toolbar.addWidget(QLabel("Au:"))
        toolbar.addWidget(self.date_fin)
        toolbar.addWidget(btn_filtrer)
        toolbar.addStretch()
        toolbar.addWidget(btn_reimprimer)
        toolbar.addWidget(btn_pdf)
        toolbar.addWidget(btn_modifier)
        toolbar.addWidget(btn_supprimer)
        layout.addLayout(toolbar)

        self.table = QTableWidget(0, 10)
        self.table.setHorizontalHeaderLabels(
            ["Type", "N°", "Échéance", "Tiers", "Compte", "Montant (DT)", "Date émission",
             "Statut", "Date impression", "Motif"]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table)

    def refresh(self):
        type_filter = self.combo_type.currentText()
        type_filter = None if type_filter == "Tous" else type_filter
        tiers_id = self.combo_tiers.currentData()

        self._rows = db.list_documents(
            type_filter=type_filter,
            tiers_id=tiers_id,
            date_debut=self.date_debut.date().toString("yyyy-MM-dd"),
            date_fin=self.date_fin.date().toString("yyyy-MM-dd"),
            societe_id=societe_context.courante_id(),
        )
        self.table.setRowCount(len(self._rows))
        for i, d in enumerate(self._rows):
            type_lbl = "Espèces" if d["type"] == "especes" else d["type"]
            self.table.setItem(i, 0, QTableWidgetItem(type_lbl))
            self.table.setItem(i, 1, QTableWidgetItem(d["numero"] or ""))
            echeance_txt = (f"{d['numero_echeance']}/{d['total_echeances']}"
                             if d["numero_echeance"] and d["total_echeances"] else "")
            self.table.setItem(i, 2, QTableWidgetItem(echeance_txt))
            # Virement multi-bénéficiaires : 1er bénéficiaire + « (+n) » pour les autres.
            tiers_txt = d["tiers_nom"] or ""
            try:
                lignes_doc = json.loads(d["lignes_json"]) if d["lignes_json"] else []
            except (ValueError, TypeError):
                lignes_doc = []
            if lignes_doc:
                tiers_txt = lignes_doc[0].get("nom", "") or tiers_txt
                if len(lignes_doc) > 1:
                    tiers_txt += f" (+{len(lignes_doc) - 1})"
            self.table.setItem(i, 3, QTableWidgetItem(tiers_txt))
            compte_txt = f"{d['banque_nom']} - {d['compte_numero']}" if d["compte_numero"] else ""
            self.table.setItem(i, 4, QTableWidgetItem(compte_txt))
            self.table.setItem(i, 5, QTableWidgetItem(f"{d['montant']:.3f}"))
            self.table.setItem(i, 6, QTableWidgetItem(d["date_emission"] or ""))
            if d["statut"] == "a_imprimer":
                statut_txt = "À imprimer"
            elif d["statut"] == "enregistre":
                statut_txt = "Enregistré"
            else:
                statut_txt = "Imprimé"
            self.table.setItem(i, 7, QTableWidgetItem(statut_txt))
            self.table.setItem(i, 8, QTableWidgetItem((d["date_impression"] or "")[:16]))
            self.table.setItem(i, 9, QTableWidgetItem(d["motif"] or ""))

    def _selected(self):
        idx = self.table.currentRow()
        if idx < 0 or idx >= len(self._rows):
            return None
        return self._rows[idx]

    def reimprimer(self):
        row = self._selected()
        if not row:
            QMessageBox.information(self, "Info", "Sélectionnez un document à réimprimer.")
            return
        if row["type"] == "especes" or int(row.get("id") or 0) < 0:
            QMessageBox.information(self, "Info", "Ce règlement a été saisi sans modèle bancaire imprimé.")
            return
        if not row["modele_id"]:
            QMessageBox.warning(self, "Erreur", "Le modèle d'origine n'existe plus.")
            return
        modele = db.get_modele(row["modele_id"])
        if not modele:
            QMessageBox.warning(self, "Erreur", "Le modèle d'origine n'existe plus.")
            return
        champs = json.loads(modele["champs_json"])
        valeurs = json.loads(row["donnees_json"] or "{}")
        print_service.print_preview(champs, valeurs, modele["largeur_mm"], modele["hauteur_mm"],
                                     self, fond_image=db.resoudre_fond(modele["fond_image"]),
                                     type_doc=row["type"])

        # [NOUVEAU 1.5] Mise à jour de la date d'impression.
        # QPrintPreviewDialog ne permet pas de savoir si l'utilisateur a
        # réellement cliqué sur "Imprimer" ou a seulement consulté l'aperçu
        # avant de fermer : on demande donc confirmation. Ce comportement
        # peut être ajusté (marquer systématiquement ou jamais) en modifiant
        # ce bloc.
        numero_affiche = row["numero"] or f"#{row['id']}"
        reponse = QMessageBox.question(
            self, "Mise à jour de la date d'impression",
            f"Mettre à jour la date d'impression du document "
            f"{numero_affiche} à maintenant ?\n\n"
            f"Répondez « Non » si vous avez seulement consulté l'aperçu "
            f"sans lancer d'impression.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reponse == QMessageBox.StandardButton.Yes:
            db.marquer_imprime(row["id"])
            self.refresh()

    def exporter_pdf(self):
        row = self._selected()
        if not row:
            QMessageBox.information(self, "Info", "Sélectionnez un document à exporter en PDF.")
            return
        if row["type"] == "especes" or int(row.get("id") or 0) < 0:
            QMessageBox.information(self, "Info", "Ce règlement a été saisi sans modèle bancaire à exporter en PDF.")
            return
        if not row["modele_id"]:
            QMessageBox.warning(self, "Erreur",
                                 "Le modèle d'impression de ce document n'existe plus : "
                                 "l'export PDF est impossible.")
            return
        modele = db.get_modele(row["modele_id"])
        if not modele:
            QMessageBox.warning(self, "Erreur",
                                 "Le modèle d'impression de ce document n'existe plus.")
            return

        champs = json.loads(modele["champs_json"])
        valeurs = json.loads(row["donnees_json"] or "{}")

        nom_defaut = f"{row['type']}_{row['numero'] or row['id']}.pdf"
        chemin, _ = QFileDialog.getSaveFileName(
            self, "Exporter en PDF", nom_defaut, "Fichiers PDF (*.pdf)"
        )
        if not chemin:
            return
        if not chemin.lower().endswith(".pdf"):
            chemin += ".pdf"

        ok = print_service.export_pdf(
            champs, valeurs, modele["largeur_mm"], modele["hauteur_mm"],
            chemin, fond_image=db.resoudre_fond(modele["fond_image"]),
            type_doc=row["type"],
        )
        if ok:
            QMessageBox.information(self, "PDF créé", f"Le PDF a été enregistré :\n{chemin}")
        else:
            QMessageBox.warning(self, "Échec de l'export",
                                 "L'export PDF a échoué. Consultez logs/app.log pour plus de détails.")

    def modifier(self):
        row = self._selected()
        if not row:
            QMessageBox.information(self, "Info", "Sélectionnez un paiement à modifier.")
            return
        if row["type"] == "especes" or int(row.get("id") or 0) < 0:
            QMessageBox.information(self, "Info", "Ce règlement provient des factures réglées ; modifiez-le directement sur les factures concernées.")
            return

        dlg = ModifierDocumentDialog(self, document_row=row)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        data = dlg.get_data()

        lignes = data.get("lignes")  # virement multi-bénéficiaires, sinon None
        if data["compte_id"] is None or (lignes is None and data["tiers_id"] is None):
            QMessageBox.warning(self, "Erreur", "Compte et tiers sont obligatoires.")
            return
        if data["montant"] <= 0:
            QMessageBox.warning(self, "Erreur", "Le montant doit être supérieur à 0.")
            return

        compte = next((c for c in db.list_comptes() if c["id"] == data["compte_id"]), None)
        tiers = next((t for t in db.list_tiers() if t["id"] == data["tiers_id"]), None)

        valeurs, lettres_completes = construire_valeurs(
            row["type"], compte, tiers, data["numero"], data["montant"], data["lieu"],
            data["date_emission_str"], data["date_echeance_str"], data["motif"],
            data["agence"], data["adresse_tiers"], lignes=lignes,
        )
        # Préserver les métadonnées internes (ex. _allocations factures d'achat)
        raw_prev = row.get("donnees_json")
        if raw_prev:
            try:
                import json as _json_h
                prev_d = _json_h.loads(raw_prev) if isinstance(raw_prev, str) else raw_prev
                if isinstance(prev_d, dict):
                    for mk, mv in prev_d.items():
                        if str(mk).startswith("_") and mk not in valeurs:
                            valeurs[mk] = mv
            except Exception:
                pass

        db.update_document(
            row["id"], data["compte_id"], data["tiers_id"], data["numero"], data["montant"],
            lettres_completes, data["date_emission_iso"], data["date_echeance_iso"],
            data["lieu"], data["motif"], valeurs, lignes=lignes,
        )
        QMessageBox.information(self, "Correction enregistrée",
                                 "Le paiement a été corrigé. Pensez à réimprimer le document "
                                 "si un exemplaire papier corrigé est nécessaire.")
        self.refresh()

    def supprimer(self):
        row = self._selected()
        if not row:
            return
        if int(row.get("id") or 0) < 0:
            QMessageBox.information(
                self, "Info",
                "Ce règlement en espèces provient des factures réglées.\n"
                "Modifiez ou annulez le règlement directement depuis les factures concernées.",
            )
            return
        if QMessageBox.question(
            self,
            "Confirmer",
            "Supprimer cet enregistrement de l'historique ?\n\n"
            "Les factures associées à ce paiement seront également remises en impayées.",
        ) == QMessageBox.StandardButton.Yes:
            nb_rev = db.delete_document(row["id"], annuler_reglement_factures=True)
            self.refresh()
            if nb_rev > 0:
                QMessageBox.information(
                    self,
                    "Règlement annulé",
                    f"Document supprimé et règlement annulé sur {nb_rev} facture(s).",
                )