# -*- coding: utf-8 -*-
"""Gestion des tiers : fournisseurs et clients."""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTableWidget, QTableWidgetItem,
    QPushButton, QLineEdit, QComboBox, QFormLayout, QDialog, QDialogButtonBox,
    QMessageBox, QHeaderView, QGroupBox
)
from PySide6.QtCore import Qt
from modules.cheque_printer import database as db


class TiersDialog(QDialog):
    def __init__(self, parent=None, tiers_row=None):
        super().__init__(parent)
        self.tiers_row = tiers_row
        self.setWindowTitle("Fournisseur / Client")
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.combo_type = QComboBox()
        self.combo_type.addItems(["fournisseur", "client"])
        self.edit_nom = QLineEdit()
        self.edit_adresse = QLineEdit()
        self.edit_tel = QLineEdit()
        self.edit_mf = QLineEdit()
        self.edit_rib = QLineEdit()
        self.edit_banque = QLineEdit()

        form.addRow("Type:", self.combo_type)
        form.addRow("Nom / Raison sociale:", self.edit_nom)
        form.addRow("Adresse:", self.edit_adresse)
        form.addRow("Téléphone:", self.edit_tel)
        form.addRow("Matricule fiscal:", self.edit_mf)
        form.addRow("RIB:", self.edit_rib)
        form.addRow("Banque bénéficiaire:", self.edit_banque)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        if tiers_row:
            self.combo_type.setCurrentText(tiers_row["type"])
            self.edit_nom.setText(tiers_row["nom"] or "")
            self.edit_adresse.setText(tiers_row["adresse"] or "")
            self.edit_tel.setText(tiers_row["telephone"] or "")
            self.edit_mf.setText(tiers_row["matricule_fiscal"] or "")
            self.edit_rib.setText(tiers_row["rib"] or "")
            self.edit_banque.setText(tiers_row["banque_beneficiaire"] or "")

    def get_data(self):
        return {
            "type_": self.combo_type.currentText(),
            "nom": self.edit_nom.text().strip(),
            "adresse": self.edit_adresse.text().strip(),
            "telephone": self.edit_tel.text().strip(),
            "matricule_fiscal": self.edit_mf.text().strip(),
            "rib": self.edit_rib.text().strip(),
            "banque_beneficiaire": self.edit_banque.text().strip(),
        }


class TiersView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_ui()
        self.refresh()

    def _build_ui(self):
        layout = QVBoxLayout(self)

        toolbar = QHBoxLayout()
        self.combo_filter = QComboBox()
        self.combo_filter.addItems(["Tous", "fournisseur", "client"])
        self.combo_filter.currentTextChanged.connect(self.refresh)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Rechercher par nom...")
        self.search.textChanged.connect(self.refresh)
        btn_add = QPushButton("+ Nouveau")
        btn_add.clicked.connect(self.add_tiers)
        btn_edit = QPushButton("Modifier")
        btn_edit.clicked.connect(self.edit_tiers)
        btn_del = QPushButton("Supprimer")
        btn_del.clicked.connect(self.delete_tiers)

        toolbar.addWidget(self.combo_filter)
        toolbar.addWidget(self.search)
        toolbar.addStretch()
        toolbar.addWidget(btn_add)
        toolbar.addWidget(btn_edit)
        toolbar.addWidget(btn_del)
        layout.addLayout(toolbar)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Type", "Nom", "Téléphone", "Matricule fiscal", "RIB", "Banque"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table)

    def refresh(self):
        type_filter = self.combo_filter.currentText()
        type_filter = None if type_filter == "Tous" else type_filter
        rows = db.list_tiers(type_filter)
        search = self.search.text().lower().strip()
        rows = [r for r in rows if search in (r["nom"] or "").lower()]
        self._rows = rows
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            self.table.setItem(i, 0, QTableWidgetItem(r["type"]))
            self.table.setItem(i, 1, QTableWidgetItem(r["nom"]))
            self.table.setItem(i, 2, QTableWidgetItem(r["telephone"] or ""))
            self.table.setItem(i, 3, QTableWidgetItem(r["matricule_fiscal"] or ""))
            self.table.setItem(i, 4, QTableWidgetItem(r["rib"] or ""))
            self.table.setItem(i, 5, QTableWidgetItem(r["banque_beneficiaire"] or ""))

    def _selected_row(self):
        idx = self.table.currentRow()
        if idx < 0 or idx >= len(self._rows):
            return None
        return self._rows[idx]

    def add_tiers(self):
        dlg = TiersDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            data = dlg.get_data()
            if not data["nom"]:
                QMessageBox.warning(self, "Erreur", "Le nom est obligatoire.")
                return
            db.add_tiers(**data)
            self.refresh()

    def edit_tiers(self):
        row = self._selected_row()
        if not row:
            QMessageBox.information(self, "Info", "Sélectionnez un tiers à modifier.")
            return
        dlg = TiersDialog(self, row)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            data = dlg.get_data()
            db.update_tiers(row["id"], **data)
            self.refresh()

    def delete_tiers(self):
        row = self._selected_row()
        if not row:
            return
        if QMessageBox.question(self, "Confirmer", f"Supprimer '{row['nom']}' ?") == QMessageBox.StandardButton.Yes:
            try:
                db.delete_tiers(row["id"])
                self.refresh()
            except Exception as e:
                QMessageBox.warning(self, "Suppression impossible", str(e))
