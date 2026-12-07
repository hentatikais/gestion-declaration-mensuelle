# -*- coding: utf-8 -*-
"""
Dialogue permettant de corriger un paiement (chèque, traite, virement)
déjà enregistré dans l'historique, en cas d'erreur de saisie (montant,
tiers, compte, date, motif...). Le type de document et le modèle
d'impression d'origine ne sont pas modifiables ici.
"""

import json
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QFormLayout, QComboBox, QLineEdit, QDoubleSpinBox,
    QDateEdit, QLabel, QDialogButtonBox, QMessageBox
)
from PySide6.QtCore import QDate

from modules.cheque_printer import database as db
from modules.cheque_printer import societe_context
from modules.cheque_printer.num2words_fr import montant_en_lettres
from modules.cheque_printer.ui.searchable_combo import rendre_filtrable
from modules.cheque_printer.ui.lignes_virement_widget import LignesVirementWidget


class ModifierDocumentDialog(QDialog):
    def __init__(self, parent=None, document_row=None):
        super().__init__(parent)
        self.document_row = document_row
        self.type_doc = document_row["type"]
        numero_affiche = document_row["numero"] or f"#{document_row['id']}"
        self.setWindowTitle(f"Corriger le paiement - {self.type_doc.capitalize()} {numero_affiche}")
        self.resize(480, 520)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        avertissement = QLabel(
            "Corrigez les informations de ce paiement si une erreur de saisie a été "
            "détectée. Les données d'impression (pour une éventuelle réimpression) "
            "seront automatiquement recalculées."
        )
        avertissement.setWordWrap(True)
        avertissement.setStyleSheet("color:#555;")
        layout.addWidget(avertissement)

        donnees_existantes = json.loads(document_row["donnees_json"] or "{}")

        # --- Compte ---
        self.combo_compte = QComboBox()
        # Comptes de la société du document (ou, à défaut, de la société active).
        try:
            societe_id = document_row["societe_id"]
        except (IndexError, KeyError):
            societe_id = None
        if societe_id is None:
            societe_id = societe_context.courante_id()
        comptes = list(db.list_comptes(societe_id=societe_id))
        if not any(c["id"] == document_row["compte_id"] for c in comptes):
            # Compte d'origine rattaché à une autre société (ancien document) :
            # on le garde sélectionnable pour ne pas perdre l'information.
            comptes += [c for c in db.list_comptes() if c["id"] == document_row["compte_id"]]
        for c in comptes:
            self.combo_compte.addItem(f"{c['banque_nom']} - {c['numero']} ({c['titulaire']})", c["id"])
        rendre_filtrable(self.combo_compte)
        idx = self.combo_compte.findData(document_row["compte_id"])
        if idx >= 0:
            self.combo_compte.setCurrentIndex(idx)

        # --- Tiers ---
        self.combo_tiers = QComboBox()
        type_filter = None if self.type_doc == "virement" else "fournisseur"
        tous_tiers = db.list_tiers()
        for t in db.list_tiers(type_filter):
            self.combo_tiers.addItem(f"[{t['type']}] {t['nom']}", t["id"])
        idx = self.combo_tiers.findData(document_row["tiers_id"])
        if idx >= 0:
            self.combo_tiers.setCurrentIndex(idx)
        else:
            tiers_row = next((t for t in tous_tiers if t["id"] == document_row["tiers_id"]), None)
            if tiers_row:
                self.combo_tiers.addItem(f"[{tiers_row['type']}] {tiers_row['nom']}", tiers_row["id"])
                self.combo_tiers.setCurrentIndex(self.combo_tiers.count() - 1)
        rendre_filtrable(self.combo_tiers)
        self.combo_compte.lineEdit().setPlaceholderText("Rechercher un compte...")
        self.combo_tiers.lineEdit().setPlaceholderText("Rechercher un tiers...")

        self.edit_numero = QLineEdit(document_row["numero"] or "")

        self.spin_montant = QDoubleSpinBox()
        self.spin_montant.setRange(0, 999999999)
        self.spin_montant.setDecimals(3)
        self.spin_montant.setSuffix(" DT")
        self.spin_montant.setValue(document_row["montant"] or 0)
        self.spin_montant.valueChanged.connect(self._update_preview_lettres)

        self.label_lettres = QLabel("")
        self.label_lettres.setWordWrap(True)
        self.label_lettres.setStyleSheet("color:#1a4d8f; font-style: italic;")

        self.edit_lieu = QLineEdit(document_row["lieu"] or "")

        date_em = QDate.fromString(document_row["date_emission"] or "", "yyyy-MM-dd")
        self.date_emission = QDateEdit(date_em if date_em.isValid() else QDate.currentDate())
        self.date_emission.setCalendarPopup(True)

        date_ech = QDate.fromString(document_row["date_echeance"] or "", "yyyy-MM-dd")
        self.date_echeance = QDateEdit(date_ech if date_ech.isValid() else QDate.currentDate())
        self.date_echeance.setCalendarPopup(True)

        self.edit_motif = QLineEdit(document_row["motif"] or "")
        self.edit_agence = QLineEdit(donnees_existantes.get("AGENCE_EMETTRICE", ""))
        self.edit_adresse_tiers = QLineEdit(donnees_existantes.get("TIRE_ADRESSE", ""))

        # Virement : tableau de bénéficiaires (plusieurs lignes possibles)
        self.lignes_widget = None
        if self.type_doc == "virement":
            self.lignes_widget = LignesVirementWidget(max_lignes=db.NB_LIGNES_VIREMENT_MAX)
            self.lignes_widget.definir_lignes(
                self._lignes_initiales(document_row, donnees_existantes))
            self.lignes_widget.modifie.connect(self._update_preview_lettres)
            self.resize(820, 640)

        form.addRow("Compte à débiter:", self.combo_compte)
        if self.lignes_widget is not None:
            form.addRow(QLabel("Bénéficiaires du virement :"))
            form.addRow(self.lignes_widget)
        else:
            form.addRow("Fournisseur / Bénéficiaire:", self.combo_tiers)
        if self.type_doc in ("traite", "virement"):
            form.addRow("Agence émettrice:", self.edit_agence)
        form.addRow("N° du document:", self.edit_numero)
        if self.lignes_widget is None:
            form.addRow("Montant:", self.spin_montant)
        form.addRow("Montant en lettres:", self.label_lettres)
        form.addRow("Localité:" if self.type_doc == "virement" else "Lieu:", self.edit_lieu)
        form.addRow("Date d'émission:", self.date_emission)
        if self.type_doc == "traite":
            form.addRow("Date d'échéance:", self.date_echeance)
            form.addRow("Adresse du tiers:", self.edit_adresse_tiers)
        form.addRow("Motif / Objet:", self.edit_motif)

        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("Enregistrer la correction")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._update_preview_lettres()

    @staticmethod
    def _lignes_initiales(document_row, donnees):
        """Lignes de bénéficiaires à afficher : celles enregistrées avec le virement ;
        pour un ancien virement à un seul bénéficiaire, une ligne est reconstituée."""
        try:
            brut = document_row["lignes_json"]
        except (IndexError, KeyError):
            brut = None
        if brut:
            try:
                lignes = json.loads(brut)
                if lignes:
                    return lignes
            except (ValueError, TypeError):
                pass
        try:
            nom = document_row["tiers_nom"] or ""
        except (IndexError, KeyError):
            nom = ""
        return [{
            "tiers_id": document_row["tiers_id"],
            "nom": nom or donnees.get("BENEFICIAIRE_NOM", ""),
            "banque": donnees.get("BENEFICIAIRE_BANQUE", ""),
            "compte": donnees.get("BENEFICIAIRE_RIB", ""),
            "montant": document_row["montant"] or 0,
        }]

    def accept(self):
        if self.lignes_widget is not None:
            erreur = self.lignes_widget.valider()
            if erreur:
                QMessageBox.warning(self, "Erreur", erreur)
                return
        super().accept()

    def _update_preview_lettres(self):
        if self.lignes_widget is not None:
            montant = self.lignes_widget.total()
        else:
            montant = self.spin_montant.value()
        self.label_lettres.setText(montant_en_lettres(montant) if montant > 0 else "")

    def get_data(self):
        data = {
            "compte_id": self.combo_compte.currentData(),
            "tiers_id": self.combo_tiers.currentData(),
            "numero": self.edit_numero.text().strip(),
            "montant": self.spin_montant.value(),
            "lieu": self.edit_lieu.text().strip(),
            "date_emission_iso": self.date_emission.date().toString("yyyy-MM-dd"),
            "date_emission_str": self.date_emission.date().toString("dd/MM/yyyy"),
            "date_echeance_iso": (self.date_echeance.date().toString("yyyy-MM-dd")
                                   if self.type_doc == "traite" else None),
            "date_echeance_str": (self.date_echeance.date().toString("dd/MM/yyyy")
                                   if self.type_doc == "traite" else ""),
            "motif": self.edit_motif.text().strip(),
            "agence": self.edit_agence.text().strip(),
            "adresse_tiers": self.edit_adresse_tiers.text().strip(),
            "lignes": None,
        }
        if self.lignes_widget is not None:
            # Virement multi-bénéficiaires : le tiers principal est celui de la 1re
            # ligne et le montant du document est le total des lignes.
            lignes = self.lignes_widget.lignes()
            data["lignes"] = lignes
            data["tiers_id"] = lignes[0]["tiers_id"] if lignes else None
            data["montant"] = self.lignes_widget.total()
        return data
