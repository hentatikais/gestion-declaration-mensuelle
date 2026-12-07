# -*- coding: utf-8 -*-
"""Gestion des comptes bancaires du dossier et du catalogue partagé des banques."""

from typing import Optional
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTableWidget, QTableWidgetItem,
    QPushButton, QLineEdit, QComboBox, QFormLayout, QDialog, QDialogButtonBox,
    QMessageBox, QHeaderView, QSplitter, QGroupBox, QLabel
)
from PySide6.QtCore import Qt
from modules.cheque_printer import database as db
from modules.cheque_printer import societe_context
from modules.cheque_printer.ui.searchable_combo import rendre_filtrable


class BanqueDialog(QDialog):
    def __init__(self, parent=None, row=None):
        super().__init__(parent)
        self.setWindowTitle("🏦 Banque")
        self.setMinimumWidth(380)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        form = QFormLayout()
        form.setSpacing(8)
        self.edit_nom = QLineEdit()
        self.edit_nom.setPlaceholderText("Ex : BIAT, BNA, Amen Bank, STB…")
        self.edit_code = QLineEdit()
        self.edit_code.setPlaceholderText("Code banque (optionnel)")
        form.addRow("Nom de la banque * :", self.edit_nom)
        form.addRow("Code :", self.edit_code)
        layout.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_ok = QPushButton("💾 Enregistrer")
        btn_ok.setStyleSheet(
            "background:#198754;color:white;border:none;border-radius:6px;padding:7px 18px;font-weight:600;"
        )
        btn_ok.clicked.connect(self.accept)
        btn_ca = QPushButton("Annuler")
        btn_ca.setStyleSheet(
            "background:#64748B;color:white;border:none;border-radius:6px;padding:7px 16px;font-weight:600;"
        )
        btn_ca.clicked.connect(self.reject)
        btn_row.addWidget(btn_ok)
        btn_row.addWidget(btn_ca)
        layout.addLayout(btn_row)

        if row:
            self.edit_nom.setText(row["nom"])
            self.edit_code.setText(row["code"] or "")

    def get_data(self):
        return {"nom": self.edit_nom.text().strip(), "code": self.edit_code.text().strip()}


class CompteDialog(QDialog):
    def __init__(self, parent=None, row=None, banques=None, titulaire_defaut=""):
        super().__init__(parent)
        self.setWindowTitle("💳 Compte bancaire")
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        form = QFormLayout()
        form.setSpacing(8)

        self.banques = list(banques or [])
        self.combo_banque = QComboBox()
        self.combo_banque.setMinimumWidth(240)
        for b in self.banques:
            self.combo_banque.addItem(b["nom"], b["id"])
        rendre_filtrable(self.combo_banque)

        btn_new_b = QPushButton("➕ Banque")
        btn_new_b.setToolTip("Ajouter une nouvelle banque au catalogue")
        btn_new_b.setStyleSheet(
            "background:#2563EB;color:white;border:none;border-radius:6px;padding:6px 10px;font-weight:600;"
        )
        btn_new_b.clicked.connect(self._quick_add_banque)
        row_b = QHBoxLayout()
        row_b.setSpacing(8)
        row_b.addWidget(self.combo_banque, stretch=1)
        row_b.addWidget(btn_new_b)

        self.edit_numero = QLineEdit()
        self.edit_numero.setPlaceholderText("N° de compte bancaire")
        self.edit_titulaire = QLineEdit()
        self.edit_titulaire.setPlaceholderText("Raison sociale / Titulaire")
        self.edit_rib = QLineEdit()
        self.edit_rib.setPlaceholderText("RIB (20 chiffres)")
        self.edit_agence = QLineEdit()
        self.edit_agence.setPlaceholderText("Agence bancaire (optionnel)")

        form.addRow("Banque * :", row_b)
        form.addRow("N° de compte * :", self.edit_numero)
        form.addRow("Titulaire * :", self.edit_titulaire)
        form.addRow("RIB :", self.edit_rib)
        form.addRow("Agence :", self.edit_agence)
        layout.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_ok = QPushButton("💾 Enregistrer")
        btn_ok.setStyleSheet(
            "background:#198754;color:white;border:none;border-radius:6px;padding:7px 18px;font-weight:600;"
        )
        btn_ok.clicked.connect(self.accept)
        btn_ca = QPushButton("Annuler")
        btn_ca.setStyleSheet(
            "background:#64748B;color:white;border:none;border-radius:6px;padding:7px 16px;font-weight:600;"
        )
        btn_ca.clicked.connect(self.reject)
        btn_row.addWidget(btn_ok)
        btn_row.addWidget(btn_ca)
        layout.addLayout(btn_row)

        if row:
            idx = self.combo_banque.findData(row["banque_id"])
            if idx >= 0:
                self.combo_banque.setCurrentIndex(idx)
            self.edit_numero.setText(row["numero"] or "")
            self.edit_titulaire.setText(row["titulaire"] or "")
            self.edit_rib.setText(row["rib"] or "")
            self.edit_agence.setText(row["agence"] or "")
        else:
            if self.combo_banque.count() > 0:
                self.combo_banque.setCurrentIndex(0)
            self.edit_titulaire.setText(titulaire_defaut)
        if (_le_b := self.combo_banque.lineEdit()) is not None:
            _le_b.setCursorPosition(0)

    def _quick_add_banque(self):
        dlg = BanqueDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            data = dlg.get_data()
            if not data["nom"]:
                QMessageBox.warning(self, "Erreur", "Le nom de la banque est obligatoire.")
                return
            try:
                bid = db.add_banque(**data)
                self.banques.append({"id": bid, "nom": data["nom"], "code": data["code"]})
                self.combo_banque.addItem(data["nom"], bid)
                idx = self.combo_banque.findData(bid)
                if idx >= 0:
                    self.combo_banque.setCurrentIndex(idx)
            except Exception as e:
                QMessageBox.critical(self, "Erreur", str(e))

    def _resolve_banque_id(self) -> Optional[int]:
        bid = self.combo_banque.currentData()
        if bid is not None:
            return int(bid)
        txt = self.combo_banque.currentText().strip().lower()
        for b in self.banques:
            if (b.get("nom") or "").strip().lower() == txt:
                return int(b["id"])
        return None

    def get_data(self):
        rib = self.edit_rib.text().strip()
        numero = self.edit_numero.text().strip() or rib
        return {
            "banque_id": self._resolve_banque_id(),
            "numero": numero,
            "titulaire": self.edit_titulaire.text().strip(),
            "rib": rib,
            "agence": self.edit_agence.text().strip(),
        }


class ComptesView(QWidget):
    def __init__(self, parent=None, societe_id: Optional[int] = None, societe_nom: str = ""):
        super().__init__(parent)
        self._societe_id = societe_id
        self._societe_nom = societe_nom
        self._banques: list[dict] = []
        self._comptes: list[dict] = []
        self._build_ui()
        self.refresh()

    def _current_soc_id(self) -> Optional[int]:
        if self._societe_id is not None:
            return self._societe_id
        return societe_context.courante_id()

    def _current_soc_nom(self) -> str:
        if self._societe_nom:
            return self._societe_nom
        return societe_context.courante_nom()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(6)

        splitter = QSplitter(Qt.Orientation.Vertical)
        layout.addWidget(splitter)

        # --- 1. Comptes bancaires propres au dossier (section principale en haut) ---
        compte_box = self.compte_box = QGroupBox("💳 Comptes bancaires du dossier")
        cl = QVBoxLayout(compte_box)
        cl.setSpacing(6)
        tb2 = QHBoxLayout()
        btn_add_c = QPushButton("➕ Nouveau compte")
        btn_add_c.setStyleSheet(
            "background:#198754;color:white;border:none;border-radius:5px;padding:5px 12px;font-weight:600;"
        )
        btn_add_c.clicked.connect(self.add_compte)
        btn_edit_c = QPushButton("✏️ Modifier")
        btn_edit_c.clicked.connect(self.edit_compte)
        btn_del_c = QPushButton("🗑️ Supprimer")
        btn_del_c.clicked.connect(self.delete_compte)
        tb2.addWidget(btn_add_c)
        tb2.addWidget(btn_edit_c)
        tb2.addWidget(btn_del_c)
        tb2.addStretch()
        cl.addLayout(tb2)

        self.table_comptes = QTableWidget(0, 5)
        self.table_comptes.setHorizontalHeaderLabels(["Banque", "N° compte", "Titulaire", "RIB", "Agence"])
        self.table_comptes.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table_comptes.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table_comptes.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table_comptes.setMinimumHeight(140)
        self.table_comptes.doubleClicked.connect(self.edit_compte)
        cl.addWidget(self.table_comptes)
        splitter.addWidget(compte_box)

        # --- 2. Catalogue des banques (partagé entre tous les dossiers, en bas) ---
        banque_box = QGroupBox("🏦 Catalogue des banques (partagé entre tous les dossiers)")
        bl = QVBoxLayout(banque_box)
        bl.setSpacing(6)
        lbl_b_info = QLabel(
            "ℹ️ La liste des banques (BIAT, BNA, Amen Bank…) est commune à tous les dossiers ; "
            "les comptes ci-dessus sont propres au dossier affiché."
        )
        lbl_b_info.setWordWrap(True)
        lbl_b_info.setStyleSheet("color:#64748B; font-size:8.5pt; font-style:italic;")
        bl.addWidget(lbl_b_info)

        tb1 = QHBoxLayout()
        btn_add_b = QPushButton("➕ Nouvelle banque")
        btn_add_b.clicked.connect(self.add_banque)
        btn_edit_b = QPushButton("✏️ Modifier")
        btn_edit_b.clicked.connect(self.edit_banque)
        btn_del_b = QPushButton("🗑️ Supprimer")
        btn_del_b.clicked.connect(self.delete_banque)
        tb1.addWidget(btn_add_b)
        tb1.addWidget(btn_edit_b)
        tb1.addWidget(btn_del_b)
        tb1.addStretch()
        bl.addLayout(tb1)

        self.table_banques = QTableWidget(0, 2)
        self.table_banques.setHorizontalHeaderLabels(["Nom", "Code"])
        self.table_banques.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table_banques.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table_banques.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table_banques.setMinimumHeight(90)
        bl.addWidget(self.table_banques)
        splitter.addWidget(banque_box)

        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)

    def refresh(self):
        self._banques = db.list_banques()
        self.table_banques.setRowCount(len(self._banques))
        for i, b in enumerate(self._banques):
            self.table_banques.setItem(i, 0, QTableWidgetItem(b["nom"]))
            self.table_banques.setItem(i, 1, QTableWidgetItem(b["code"] or ""))

        sid = self._current_soc_id()
        snom = self._current_soc_nom()
        self._comptes = db.list_comptes(societe_id=sid)
        self.compte_box.setTitle(f"💳 Comptes bancaires de {snom} ({len(self._comptes)})")
        self.table_comptes.setRowCount(len(self._comptes))
        for i, c in enumerate(self._comptes):
            self.table_comptes.setItem(i, 0, QTableWidgetItem(c["banque_nom"]))
            self.table_comptes.setItem(i, 1, QTableWidgetItem(c["numero"]))
            self.table_comptes.setItem(i, 2, QTableWidgetItem(c["titulaire"]))
            self.table_comptes.setItem(i, 3, QTableWidgetItem(c["rib"] or ""))
            self.table_comptes.setItem(i, 4, QTableWidgetItem(c["agence"] or ""))

    def _selected_banque(self):
        idx = self.table_banques.currentRow()
        if idx < 0 or idx >= len(self._banques):
            return None
        return self._banques[idx]

    def _selected_compte(self):
        idx = self.table_comptes.currentRow()
        if idx < 0 or idx >= len(self._comptes):
            return None
        return self._comptes[idx]

    def add_banque(self):
        dlg = BanqueDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            data = dlg.get_data()
            if not data["nom"]:
                QMessageBox.warning(self, "Erreur", "Le nom est obligatoire.")
                return
            try:
                db.add_banque(**data)
                self.refresh()
            except Exception as e:
                QMessageBox.critical(self, "Erreur", str(e))

    def edit_banque(self):
        row = self._selected_banque()
        if not row:
            return
        dlg = BanqueDialog(self, row)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            data = dlg.get_data()
            try:
                db.update_banque(row["id"], data["nom"], data["code"])
                self.refresh()
            except Exception as e:
                QMessageBox.critical(self, "Erreur", str(e))

    def delete_banque(self):
        row = self._selected_banque()
        if not row:
            return
        if QMessageBox.question(self, "Confirmer", f"Supprimer la banque '{row['nom']}' ?") == QMessageBox.StandardButton.Yes:
            try:
                db.delete_banque(row["id"])
                self.refresh()
            except Exception as e:
                QMessageBox.critical(self, "Erreur", str(e))

    def add_compte(self):
        dlg = CompteDialog(self, banques=self._banques, titulaire_defaut=self._current_soc_nom())
        if dlg.exec() == QDialog.DialogCode.Accepted:
            data = dlg.get_data()
            if not data["banque_id"]:
                QMessageBox.warning(self, "Banque requise", "Veuillez sélectionner ou créer (➕) une banque.")
                return
            if not data["numero"] or not data["titulaire"]:
                QMessageBox.warning(self, "Champs obligatoires", "Veuillez renseigner le N° de compte (ou RIB) et le titulaire.")
                return
            try:
                db.add_compte(**data, societe_id=self._current_soc_id())
                self.refresh()
            except Exception as e:
                QMessageBox.critical(self, "Erreur", str(e))

    def edit_compte(self):
        row = self._selected_compte()
        if not row:
            return
        dlg = CompteDialog(self, row=row, banques=self._banques)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            data = dlg.get_data()
            if not data["banque_id"]:
                QMessageBox.warning(self, "Banque requise", "Veuillez sélectionner une banque valide.")
                return
            try:
                db.update_compte(
                    row["id"], data["banque_id"], data["numero"],
                    data["titulaire"], data["rib"], data["agence"],
                )
                self.refresh()
            except Exception as e:
                QMessageBox.critical(self, "Erreur", str(e))

    def delete_compte(self):
        row = self._selected_compte()
        if not row:
            return
        if QMessageBox.question(self, "Confirmer", f"Supprimer le compte '{row['numero']}' ?") == QMessageBox.StandardButton.Yes:
            try:
                db.delete_compte(row["id"])
                self.refresh()
            except Exception as e:
                QMessageBox.critical(self, "Erreur", str(e))
