# -*- coding: utf-8 -*-
"""
Dialogue rapide utilisable depuis l'écran d'émission : permet de scanner
(ou d'importer) le document papier vierge correspondant au modèle en
cours, de le poser en calque de fond, et d'ajuster le positionnement
des champs avant impression. Les ajustements sont enregistrés dans
le modèle sélectionné.
"""

import json
from typing import Any
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
    QFileDialog, QMessageBox, QGroupBox, QFormLayout, QCheckBox, QDoubleSpinBox,
    QDateEdit
)
from PySide6.QtCore import Qt, QDate

from modules.cheque_printer.ui.template_editor import TemplateEditorWidget
from modules.cheque_printer import scanner_service
from modules.cheque_printer import ocr_extraction
from modules.cheque_printer import database as db


class ScanAdjustDialog(QDialog):
    def __init__(self, parent=None, modele_row: dict[str, Any] | None = None):
        super().__init__(parent)
        modele: dict[str, Any] = modele_row or {}
        self.modele_row = modele
        # Drapeau : vrai si l'utilisateur a scanné / importé / retiré un fond
        # dans cette session. Sinon, get_modele_data() demandera au caller de
        # CONSERVER le fond existant (voir emission_view.scanner_et_ajuster).
        self._fond_modifie = False
        self.setWindowTitle(f"Scanner et ajuster - {modele.get('nom', '')}")
        self.resize(1120, 680)

        layout = QVBoxLayout(self)

        info = QLabel(
            "Scannez ou importez une image du document papier vierge (chèque, traite ou "
            "formulaire de virement) pour l'utiliser comme repère visuel, puis glissez-déposez "
            "chaque champ à sa position exacte. Les positions sont enregistrées en millimètres, "
            "indépendamment de la taille de l'image."
        )
        info.setWordWrap(True)
        info.setStyleSheet("color:#555; padding:4px;")
        layout.addWidget(info)

        toolbar = QHBoxLayout()
        btn_scan = QPushButton("📷 Scanner le document")
        btn_scan.clicked.connect(self._scanner)
        btn_import = QPushButton("📁 Importer une image scannée")
        btn_import.clicked.connect(self._importer)
        btn_reset = QPushButton("Retirer l'image de fond")
        btn_reset.clicked.connect(self._retirer_fond)
        toolbar.addWidget(btn_scan)
        toolbar.addWidget(btn_import)
        toolbar.addWidget(btn_reset)
        toolbar.addStretch()
        layout.addLayout(toolbar)

        self.editor = TemplateEditorWidget(type_doc=modele.get("type", "cheque"))
        champs = json.loads(modele.get("champs_json") or "[]")
        self.editor.load_modele(modele.get("largeur_mm", 175.0), modele.get("hauteur_mm", 80.0), champs)
        layout.addWidget(self.editor, stretch=1)

        # Charger le scan déjà enregistré pour ce modèle, s'il existe.
        # On résout son chemin : la base ne stocke plus qu'un nom de fichier,
        # afin que le déplacement du dossier de l'app ne casse pas le fond.
        self._background_path = db.resoudre_fond(modele.get("fond_image"))
        if self._background_path:
            self.editor.canvas.set_background_image(self._background_path)

        self.check_imprimer_fond = QCheckBox(
            "Imprimer ce scan en fond du document (utile pour un formulaire vierge sur "
            "papier libre ; à décocher si vous imprimez sur un formulaire déjà pré-imprimé)"
        )
        # Coché par défaut pour les virements (généralement imprimés sur papier libre),
        # décoché par défaut pour chèques/traites (généralement pré-imprimés par la banque).
        self.check_imprimer_fond.setChecked(
            bool(self._background_path) and modele.get("type") == "virement"
        )
        layout.addWidget(self.check_imprimer_fond)
        self.plafond_box = None
        if modele.get("type") == "cheque":
            self.plafond_box = self._build_plafond_box(modele)
            layout.addWidget(self.plafond_box)

        btn_bar = QHBoxLayout()
        btn_bar.addStretch()
        btn_save = QPushButton("💾 Enregistrer le positionnement")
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

    def _build_plafond_box(self, modele_row):
        box = QGroupBox("Plafond et date de péremption du chéquier (lus depuis le scan du chèque vierge)")
        outer = QVBoxLayout(box)

        note = QLabel(
            "Ces informations sont propres à ce modèle de chèque. Scannez d'abord le chèque "
            "vierge ci-dessus, puis cliquez sur \"Extraire automatiquement\" : le plafond et la "
            "date de péremption imprimés sur le chèque seront détectés par reconnaissance de "
            "texte (OCR). Vérifiez toujours les valeurs détectées avant d'enregistrer."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color:#555;")
        outer.addWidget(note)

        btn_row = QHBoxLayout()
        self.btn_extraire = QPushButton("🔍 Extraire automatiquement du scan (QR code / OCR)")
        self.btn_extraire.clicked.connect(self._extraire_ocr)
        btn_row.addWidget(self.btn_extraire)
        btn_row.addStretch()
        outer.addLayout(btn_row)

        form = QFormLayout()
        self.check_plafond = QCheckBox("Plafond détecté / à appliquer")
        self.spin_plafond = QDoubleSpinBox()
        self.spin_plafond.setRange(0, 999999999)
        self.spin_plafond.setDecimals(3)
        self.spin_plafond.setSuffix(" DT")
        self.spin_plafond.setEnabled(False)
        self.check_plafond.toggled.connect(self.spin_plafond.setEnabled)

        self.check_expiration = QCheckBox("Date de péremption détectée / à appliquer")
        self.date_expiration = QDateEdit(QDate.currentDate().addYears(1))
        self.date_expiration.setCalendarPopup(True)
        self.date_expiration.setEnabled(False)
        self.check_expiration.toggled.connect(self.date_expiration.setEnabled)

        form.addRow(self.check_plafond)
        form.addRow("Plafond:", self.spin_plafond)
        form.addRow(self.check_expiration)
        form.addRow("Date de péremption:", self.date_expiration)
        outer.addLayout(form)

        if modele_row["plafond"] is not None:
            self.check_plafond.setChecked(True)
            self.spin_plafond.setValue(modele_row["plafond"])
        if modele_row["date_expiration"]:
            self.check_expiration.setChecked(True)
            d = QDate.fromString(modele_row["date_expiration"], "yyyy-MM-dd")
            if d.isValid():
                self.date_expiration.setDate(d)

        return box

    def _extraire_ocr(self):
        if not self._background_path:
            QMessageBox.information(
                self, "Aucun scan chargé",
                "Veuillez d'abord scanner ou importer une image du chèque vierge."
            )
            return
        resultat = ocr_extraction.extraire_plafond_et_peremption(self._background_path)
        if resultat["erreur"]:
            QMessageBox.warning(self, "Extraction indisponible", resultat["erreur"])
            return

        trouve = []
        if resultat["plafond"] is not None:
            plafond_val = float(resultat["plafond"])
            self.check_plafond.setChecked(True)
            self.spin_plafond.setValue(plafond_val)
            trouve.append(f"Plafond: {plafond_val:.3f} DT")
        if resultat["date_expiration"]:
            self.check_expiration.setChecked(True)
            d = QDate.fromString(resultat["date_expiration"], "yyyy-MM-dd")
            if d.isValid():
                self.date_expiration.setDate(d)
                trouve.append(f"Date de péremption: {d.toString('dd/MM/yyyy')}")

        source_txt = {
            "qr": "lu directement depuis le QR code du chèque (fiable)",
            "ocr": "détecté par reconnaissance de texte (à vérifier)",
            "qr+ocr": "QR code + reconnaissance de texte combinés",
        }.get(resultat.get("source") or "", "")

        if resultat["qr_contenu"]:
            trouve.append(f"\nContenu brut du QR code détecté :\n{resultat['qr_contenu']}")

        if trouve:
            message = "Valeurs détectées sur le scan"
            if source_txt:
                message += f" ({source_txt})"
            message += " :\n" + "\n".join(trouve) + "\n\nVeuillez vérifier ces valeurs avant d'enregistrer."
            QMessageBox.information(self, "Extraction QR code / OCR", message)
        else:
            QMessageBox.information(
                self, "Extraction QR code / OCR",
                "Aucun plafond ni date de péremption n'a pu être détecté automatiquement "
                "sur ce scan. Vous pouvez les saisir manuellement ci-dessous."
            )

    def _scanner(self):
        path, error = scanner_service.scan_document()
        if path:
            self.editor.canvas.set_background_image(path)
            self._background_path = path
            self._fond_modifie = True
            self.check_imprimer_fond.setChecked(True)
        else:
            QMessageBox.information(self, "Scan indisponible", error)
            self._importer()

    def _importer(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Importer une image scannée du document", "",
            "Images (*.png *.jpg *.jpeg *.bmp *.tif *.tiff)"
        )
        if path:
            self.editor.canvas.set_background_image(path)
            self._background_path = path
            self._fond_modifie = True
            self.check_imprimer_fond.setChecked(True)

    def _retirer_fond(self):
        if self.editor.canvas.background_item:
            self.editor.canvas._scene.removeItem(self.editor.canvas.background_item)
            self.editor.canvas.background_item = None
            self._background_path = None
            self._fond_modifie = True
            self.check_imprimer_fond.setChecked(False)

    def get_modele_data(self) -> dict[str, Any]:
        data: dict[str, Any] = dict(self.editor.get_modele_data())
        if self.plafond_box is not None:
            data["plafond"] = self.spin_plafond.value() if self.check_plafond.isChecked() else None
            data["date_expiration"] = (self.date_expiration.date().toString("yyyy-MM-dd")
                                        if self.check_expiration.isChecked() else None)
        else:
            data["plafond"] = None
            data["date_expiration"] = None

        # Gestion du fond :
        #  - si l'utilisateur a scanné / importé / retiré une image pendant
        #    cette session -> on applique son choix (nouveau fichier ou
        #    suppression) ;
        #  - sinon -> on signale au caller de CONSERVER le fond existant, pour
        #    qu'un simple ajustement de position n'efface pas le filigrane.
        if self._fond_modifie:
            if self.check_imprimer_fond.isChecked() and self._background_path:
                data["fond_image"] = db.enregistrer_fond_modele(self._background_path)
            else:
                data["fond_image"] = None
            data["conserver_fond_existant"] = False
        else:
            data["fond_image"] = None
            data["conserver_fond_existant"] = True
        return data