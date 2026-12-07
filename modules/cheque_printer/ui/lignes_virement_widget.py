# -*- coding: utf-8 -*-
"""
Saisie des bénéficiaires d'un ordre de virement (un virement peut en
contenir plusieurs : une ligne par bénéficiaire avec sa banque, son numéro
de compte / RIB et son montant). Le total est calculé automatiquement.

Utilisé à l'émission d'un virement (ui/emission_view.py) et lors de la
correction d'un virement existant (ui/modifier_document_dialog.py).
"""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTableWidget, QHeaderView, QPushButton,
    QLabel, QComboBox, QLineEdit, QDoubleSpinBox
)

from modules.cheque_printer import database as db
from modules.cheque_printer.ui.searchable_combo import rendre_filtrable


class LignesVirementWidget(QWidget):
    modifie = Signal()  # émis à chaque changement (nom, montant, ligne ajoutée...)

    def __init__(self, parent=None, max_lignes=4):
        super().__init__(parent)
        self._max_lignes = max_lignes
        self._verrouille_nb_lignes = False
        self._tiers = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(
            ["Bénéficiaire", "Banque", "N° de compte / RIB", "Montant (DT)"])
        entete = self.table.horizontalHeader()
        entete.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        entete.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        entete.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        entete.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().setDefaultSectionSize(32)
        layout.addWidget(self.table)

        barre = QHBoxLayout()
        self.btn_ajouter = QPushButton("+ Ajouter un bénéficiaire")
        self.btn_ajouter.clicked.connect(lambda: self._ajouter_ligne())
        self.btn_supprimer = QPushButton("− Supprimer la ligne")
        self.btn_supprimer.clicked.connect(self.supprimer_ligne)
        self.label_info = QLabel("")
        self.label_info.setStyleSheet("color:#c0392b;")
        self.label_total = QLabel("")
        self.label_total.setStyleSheet("font-weight:bold;")
        barre.addWidget(self.btn_ajouter)
        barre.addWidget(self.btn_supprimer)
        barre.addWidget(self.label_info)
        barre.addStretch()
        barre.addWidget(self.label_total)
        layout.addLayout(barre)

        self.rafraichir_tiers()
        self.vider()

    # ------------------------------------------------------------------
    # Tiers (liste de choix des bénéficiaires)
    # ------------------------------------------------------------------
    def _remplir_combo(self, combo):
        combo.clear()
        combo.addItem("", None)  # première entrée vide : le champ démarre vide
        for t in self._tiers:
            combo.addItem(t["nom"], t["id"])

    def rafraichir_tiers(self):
        """Recharge la liste des tiers dans toutes les lignes, en conservant
        ce que l'utilisateur a déjà saisi."""
        self._tiers = list(db.list_tiers())
        for r in range(self.table.rowCount()):
            combo = self.table.cellWidget(r, 0)
            if not isinstance(combo, QComboBox):
                continue
            texte, tid = combo.currentText(), self._tiers_id_de(combo)
            combo.blockSignals(True)
            self._remplir_combo(combo)
            idx = combo.findData(tid) if tid is not None else -1
            if idx >= 0:
                combo.setCurrentIndex(idx)
            else:
                combo.setCurrentIndex(0)
                combo.setEditText(texte)
            combo.blockSignals(False)

    @staticmethod
    def _tiers_id_de(combo):
        """Identifiant du tiers sélectionné, ou None si le nom a été saisi à
        la main (ou modifié après la sélection)."""
        idx = combo.currentIndex()
        if idx >= 0 and combo.itemText(idx) == combo.currentText():
            return combo.itemData(idx)
        return None

    # ------------------------------------------------------------------
    # Lignes
    # ------------------------------------------------------------------
    def definir_max_lignes(self, n):
        self._max_lignes = max(1, int(n))
        self._maj_etat()

    def verrouiller_ajout_lignes(self, verrouille: bool = True):
        """Verrouille l'ajout/suppression de lignes (ex. impression depuis un règlement de facture unique)."""
        self._verrouille_nb_lignes = verrouille
        self.btn_ajouter.setVisible(not verrouille)
        self.btn_supprimer.setVisible(not verrouille)
        self._maj_etat()

    def _ajouter_ligne(self, donnees=None):
        if self._verrouille_nb_lignes and donnees is None and self.table.rowCount() >= 1:
            return
        if self.table.rowCount() >= self._max_lignes:
            return
        r = self.table.rowCount()
        self.table.insertRow(r)

        combo = QComboBox()
        self._remplir_combo(combo)
        rendre_filtrable(combo)
        if (_le := combo.lineEdit()) is not None:
            _le.setPlaceholderText("Nom du bénéficiaire…")
        combo.setCurrentIndex(0)

        banque = QLineEdit()
        banque.setPlaceholderText("Banque")
        compte = QLineEdit()
        compte.setPlaceholderText("N° de compte / RIB")

        montant = QDoubleSpinBox()
        montant.setRange(0, 999999999)
        montant.setDecimals(3)
        montant.setSpecialValueText(" ")  # affiché vide tant que rien n'est saisi
        montant.setSuffix(" DT")

        self.table.setCellWidget(r, 0, combo)
        self.table.setCellWidget(r, 1, banque)
        self.table.setCellWidget(r, 2, compte)
        self.table.setCellWidget(r, 3, montant)

        combo.currentIndexChanged.connect(
            lambda _i, c=combo, b=banque, k=compte: self._tiers_choisi(c, b, k))
        combo.editTextChanged.connect(lambda _t: self._notifier())
        banque.textChanged.connect(lambda _t: self._notifier())
        compte.textChanged.connect(lambda _t: self._notifier())
        montant.valueChanged.connect(lambda _v: self._notifier())

        if donnees:
            tid = donnees.get("tiers_id")
            idx = combo.findData(tid) if tid is not None else -1
            if idx >= 0:
                combo.setCurrentIndex(idx)
            else:
                combo.setEditText(donnees.get("nom", ""))
            banque.setText(donnees.get("banque", "") or "")
            compte.setText(donnees.get("compte", "") or "")
            montant.setValue(float(donnees.get("montant") or 0))

        self._maj_etat()

    def _tiers_choisi(self, combo, banque, compte):
        """Un tiers vient d'être choisi dans la liste : on pré-remplit sa
        banque et son RIB (modifiables ensuite)."""
        tid = self._tiers_id_de(combo)
        if tid is None:
            self._notifier()
            return
        tiers = next((t for t in self._tiers if t["id"] == tid), None)
        if tiers:
            banque.setText(tiers["banque_beneficiaire"] or "")
            compte.setText(tiers["rib"] or "")
        self._notifier()

    def supprimer_ligne(self):
        n = self.table.rowCount()
        if n == 0:
            return
        if n == 1:
            self.vider()
            return
        r = self.table.currentRow()
        self.table.removeRow(r if 0 <= r < n else n - 1)
        self._maj_etat()

    def vider(self):
        """Remet le tableau à une seule ligne vide."""
        self.table.setRowCount(0)
        self._ajouter_ligne()

    def definir_lignes(self, lignes):
        """Remplit le tableau avec une liste de lignes (dicts nom/banque/
        compte/montant/tiers_id) ; au moins une ligne est toujours affichée."""
        self.table.setRowCount(0)
        # Les lignes déjà enregistrées sont toujours reprises en entier, même
        # si le modèle choisi en propose moins.
        self._max_lignes = max(self._max_lignes, len(lignes or []))
        for ligne in (lignes or []):
            self._ajouter_ligne(ligne)
        if self.table.rowCount() == 0:
            self._ajouter_ligne()
        self._maj_etat()

    # ------------------------------------------------------------------
    # Lecture
    # ------------------------------------------------------------------
    def _ligne_depuis_widgets(self, r):
        combo = self.table.cellWidget(r, 0)
        banque = self.table.cellWidget(r, 1)
        compte = self.table.cellWidget(r, 2)
        montant = self.table.cellWidget(r, 3)
        return {
            "tiers_id": self._tiers_id_de(combo) if isinstance(combo, QComboBox) else None,
            "nom": combo.currentText().strip() if isinstance(combo, QComboBox) else "",
            "banque": banque.text().strip() if isinstance(banque, QLineEdit) else "",
            "compte": compte.text().strip() if isinstance(compte, QLineEdit) else "",
            "montant": round(montant.value(), 3) if isinstance(montant, QDoubleSpinBox) else 0.0,
        }

    def lignes(self):
        """Lignes renseignées (les lignes entièrement vides sont ignorées)."""
        res = []
        for r in range(self.table.rowCount()):
            ligne = self._ligne_depuis_widgets(r)
            if not (ligne["nom"] or ligne["banque"] or ligne["compte"] or ligne["montant"] > 0):
                continue
            res.append(ligne)
        return res

    def total(self):
        return round(sum(l["montant"] for l in self.lignes()), 3)

    def valider(self):
        """Retourne un message d'erreur (str) ou None si les lignes sont valides."""
        lignes = self.lignes()
        if not lignes:
            return "Ajoutez au moins un bénéficiaire avec son montant."
        for i, l in enumerate(lignes, start=1):
            if not l["nom"]:
                return f"Ligne {i} : le nom du bénéficiaire est obligatoire."
            if l["montant"] <= 0:
                return f"Ligne {i} : le montant doit être supérieur à 0."
        return None

    # ------------------------------------------------------------------
    def _notifier(self):
        self._maj_etat()
        self.modifie.emit()

    def _maj_etat(self):
        n = self.table.rowCount()
        if self._verrouille_nb_lignes:
            self.btn_ajouter.setEnabled(False)
            self.btn_supprimer.setEnabled(False)
            self.label_info.setText("")
        else:
            self.btn_ajouter.setEnabled(n < self._max_lignes)
            self.btn_supprimer.setEnabled(n > 1)
            self.label_info.setText(
                f"Maximum {self._max_lignes} bénéficiaires pour ce modèle." if n >= self._max_lignes else "")
        self.label_total.setText(f"Total : {self.total():,.3f} DT".replace(",", " "))
