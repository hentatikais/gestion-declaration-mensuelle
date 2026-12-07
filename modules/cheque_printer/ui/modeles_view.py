# -*- coding: utf-8 -*-
"""Gestion des modèles multiples (chèque / traite / virement) avec éditeur de positions."""

import json
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTableWidget, QTableWidgetItem,
    QPushButton, QLineEdit, QComboBox, QFormLayout, QDialog, QDialogButtonBox,
    QMessageBox, QHeaderView, QLabel, QInputDialog
)
from PySide6.QtCore import Qt
from modules.cheque_printer import database as db
from modules.cheque_printer.ui.template_editor import TemplateEditorWidget
from modules.cheque_printer.ui.searchable_combo import rendre_filtrable


class ModeleEditorDialog(QDialog):
    def __init__(self, parent=None, type_doc="cheque", modele_row=None):
        super().__init__(parent)
        self.modele_row = modele_row
        self.setWindowTitle("Éditeur de modèle - " + type_doc.capitalize())
        self.resize(1100, 680)
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        top.addWidget(QLabel("Nom du modèle:"))
        self.edit_nom = QLineEdit()
        top.addWidget(self.edit_nom)
        top.addWidget(QLabel("Banque associée (optionnel):"))
        self.combo_banque = QComboBox()
        self.combo_banque.addItem("(Toutes banques)", None)
        for b in db.list_banques():
            self.combo_banque.addItem(b["nom"], b["id"])
        rendre_filtrable(self.combo_banque)
        top.addWidget(self.combo_banque)
        layout.addLayout(top)

        self.editor = TemplateEditorWidget(type_doc=type_doc)
        layout.addWidget(self.editor, stretch=1)

        btn_bar = QHBoxLayout()
        btn_bar.addStretch()
        btn_save = QPushButton("💾 Enregistrer")
        btn_save.setStyleSheet(
            "background:#198754;color:white;border:none;border-radius:6px;padding:8px 20px;font-weight:600;"
        )
        btn_save.clicked.connect(self.accept)
        btn_cancel = QPushButton("Annuler")
        btn_cancel.setStyleSheet(
            "background:#64748B;color:white;border:none;border-radius:6px;padding:8px 18px;font-weight:600;"
        )
        btn_cancel.clicked.connect(self.reject)
        btn_bar.addWidget(btn_save)
        btn_bar.addWidget(btn_cancel)
        layout.addLayout(btn_bar)

        if modele_row:
            self.edit_nom.setText(modele_row["nom"])
            if modele_row["banque_id"]:
                idx = self.combo_banque.findData(modele_row["banque_id"])
                if idx >= 0:
                    self.combo_banque.setCurrentIndex(idx)
            champs = json.loads(modele_row["champs_json"])
            self.editor.load_modele(modele_row["largeur_mm"], modele_row["hauteur_mm"], champs)
            self._plafond = modele_row["plafond"]
            self._date_expiration = modele_row["date_expiration"]
        else:
            defaults = db.DEFAULT_FIELDS[type_doc]
            self.editor.load_modele(defaults["largeur_mm"], defaults["hauteur_mm"], defaults["champs"])
            self._plafond = None
            self._date_expiration = None

    def get_data(self):
        data = self.editor.get_modele_data()
        return {
            "nom": self.edit_nom.text().strip(),
            "banque_id": self.combo_banque.currentData(),
            "largeur_mm": data["largeur_mm"],
            "hauteur_mm": data["hauteur_mm"],
            "champs": data["champs"],
            "plafond": self._plafond,
            "date_expiration": self._date_expiration,
        }


class ModelesView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_ui()
        self.refresh()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        toolbar = QHBoxLayout()
        self.combo_type = QComboBox()
        self.combo_type.addItems(["cheque", "traite", "virement"])
        self.combo_type.currentTextChanged.connect(self.refresh)
        toolbar.addWidget(QLabel("Type de document:"))
        toolbar.addWidget(self.combo_type)
        toolbar.addStretch()

        btn_new = QPushButton("+ Nouveau modèle")
        btn_new.clicked.connect(self.new_modele)
        btn_edit = QPushButton("Modifier / Repositionner les champs")
        btn_edit.clicked.connect(self.edit_modele)
        btn_dup = QPushButton("Dupliquer")
        btn_dup.clicked.connect(self.duplicate_modele)
        btn_del = QPushButton("Supprimer")
        btn_del.clicked.connect(self.delete_modele)
        toolbar.addWidget(btn_new)
        toolbar.addWidget(btn_edit)
        toolbar.addWidget(btn_dup)
        toolbar.addWidget(btn_del)
        layout.addLayout(toolbar)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Nom du modèle", "Banque", "Largeur (mm)", "Hauteur (mm)", "Plafond (DT)", "Péremption"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table)

    def refresh(self):
        type_doc = self.combo_type.currentText()
        self._rows = db.list_modeles(type_doc)
        self.table.setRowCount(len(self._rows))
        for i, m in enumerate(self._rows):
            self.table.setItem(i, 0, QTableWidgetItem(m["nom"]))
            banque_nom = "(Toutes banques)"
            if m["banque_id"]:
                b = next((b for b in db.list_banques() if b["id"] == m["banque_id"]), None)
                banque_nom = b["nom"] if b else "?"
            self.table.setItem(i, 1, QTableWidgetItem(banque_nom))
            self.table.setItem(i, 2, QTableWidgetItem(str(m["largeur_mm"])))
            self.table.setItem(i, 3, QTableWidgetItem(str(m["hauteur_mm"])))
            plafond_txt = f"{m['plafond']:.3f}" if m["plafond"] is not None else ("—" if m["type"] != "cheque" else "Illimité")
            self.table.setItem(i, 4, QTableWidgetItem(plafond_txt))
            peremption_txt = m["date_expiration"] or ("—" if m["type"] != "cheque" else "Aucune")
            self.table.setItem(i, 5, QTableWidgetItem(peremption_txt))

    def _selected(self):
        idx = self.table.currentRow()
        if idx < 0 or idx >= len(self._rows):
            return None
        return self._rows[idx]

    def new_modele(self):
        type_doc = self.combo_type.currentText()
        dlg = ModeleEditorDialog(self, type_doc=type_doc)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            data = dlg.get_data()
            if not data["nom"]:
                QMessageBox.warning(self, "Erreur", "Le nom du modèle est obligatoire.")
                return
            db.add_modele(type_doc, data["nom"], data["banque_id"],
                           data["largeur_mm"], data["hauteur_mm"], data["champs"],
                           data["plafond"], data["date_expiration"])
            self.refresh()

    def edit_modele(self):
        row = self._selected()
        if not row:
            QMessageBox.information(self, "Info", "Sélectionnez un modèle.")
            return
        dlg = ModeleEditorDialog(self, type_doc=row["type"], modele_row=row)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            data = dlg.get_data()
            db.update_modele(row["id"], data["nom"], data["banque_id"],
                              data["largeur_mm"], data["hauteur_mm"], data["champs"],
                              data["plafond"], data["date_expiration"],
                              conserver_fond_existant=True)
            self.refresh()

    def duplicate_modele(self):
        row = self._selected()
        if not row:
            return
        nom, ok = QInputDialog.getText(self, "Dupliquer le modèle", "Nom du nouveau modèle:",
                                        text=row["nom"] + " (copie)")
        if ok and nom.strip():
            db.duplicate_modele(row["id"], nom.strip())
            self.refresh()

    def delete_modele(self):
        row = self._selected()
        if not row:
            return
        if QMessageBox.question(self, "Confirmer", f"Supprimer le modèle '{row['nom']}' ?") == QMessageBox.StandardButton.Yes:
            db.delete_modele(row["id"])
            self.refresh()
