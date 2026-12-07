# -*- coding: utf-8 -*-
"""
Paiement échelonné : génère plusieurs chèques, traites ou virements à
partir d'un montant total réparti sur plusieurs échéances (dates et
montants), avec numérotation automatique.

- Chèque / virement : chaque échéance a sa propre date d'émission
  (post-datage courant pour un paiement échelonné par chèques).
- Traite : la date d'émission reste commune, seule la date d'échéance
  est échelonnée (une traite est émise une fois, avec une échéance à venir).

Contrôle du plafond / de la péremption (chèques uniquement) :
  Si le modèle de chèque sélectionné porte un plafond et/ou une date de
  péremption (détectés depuis le scan du chèque vierge via l'onglet
  d'émission), chaque échéance est vérifiée avant génération :
    - montant de l'échéance <= plafond ;
    - date d'émission effective de l'échéance <= date de péremption.
"""

import json
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QComboBox, QLineEdit,
    QDoubleSpinBox, QSpinBox, QDateEdit, QPushButton, QLabel, QGroupBox,
    QMessageBox, QTableWidget, QTableWidgetItem, QHeaderView, QSplitter,
    QFileDialog
)
from PySide6.QtCore import QDate, Qt

from modules.cheque_printer import database as db
from modules.cheque_printer import societe_context
from modules.cheque_printer.num2words_fr import montant_en_lettres
from modules.cheque_printer.document_logic import construire_valeurs
from modules.cheque_printer import print_service
from modules.cheque_printer.ui.searchable_combo import rendre_filtrable
from modules.cheque_printer.ui.date_optionnelle import DateOptionnelle


def generer_numero(depart, index):
    """Génère le numéro de document de l'échéance n° index (0-based) à
    partir d'un numéro de départ. Si celui-ci est purement numérique, il
    est incrémenté (ex: '000123' -> '000124'...) ; sinon un suffixe est
    ajouté (ex: 'ECH' -> 'ECH-2')."""
    depart = (depart or "").strip()
    if not depart:
        return ""
    if depart.isdigit():
        largeur = len(depart)
        return str(int(depart) + index).zfill(largeur)
    return depart if index == 0 else f"{depart}-{index + 1}"


class EchelonnementView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._build_ui()
        self.refresh_lists()

    def _build_ui(self):
        layout = QHBoxLayout(self)
        splitter = QSplitter(Qt.Horizontal)
        layout.addWidget(splitter)

        # ---------------- Formulaire ----------------
        form_box = QGroupBox("Paiement échelonné - nouveau plan")
        form_widget = QWidget()
        form = QFormLayout(form_widget)

        self.combo_type = QComboBox()
        self.combo_type.addItems(["cheque", "traite", "virement"])
        self.combo_type.currentTextChanged.connect(self._on_type_changed)

        self.combo_compte = QComboBox()
        self.combo_modele = QComboBox()
        self.combo_tiers = QComboBox()
        rendre_filtrable(self.combo_compte)
        rendre_filtrable(self.combo_modele)
        rendre_filtrable(self.combo_tiers)
        self.combo_compte.lineEdit().setPlaceholderText("Choisir un compte de la société...")
        self.combo_modele.lineEdit().setPlaceholderText("Rechercher un modèle...")
        self.combo_tiers.lineEdit().setPlaceholderText("Rechercher un nom...")
        self.combo_compte.currentIndexChanged.connect(self._maj_agence)

        self.edit_agence = QLineEdit()
        self.edit_lieu = QLineEdit()
        self.edit_lieu.setPlaceholderText("ex : Tunis")
        self.edit_motif = QLineEdit()
        self.edit_numero_depart = QLineEdit()
        self.edit_numero_depart.setPlaceholderText("ex: 000123")

        self.spin_montant_total = QDoubleSpinBox()
        self.spin_montant_total.setRange(0, 999999999)
        self.spin_montant_total.setDecimals(3)
        self.spin_montant_total.setSuffix(" DT")
        self.spin_montant_total.setSpecialValueText(" ")  # affiché vide tant que rien n'est saisi

        self.spin_nombre = QSpinBox()
        self.spin_nombre.setRange(2, 36)
        self.spin_nombre.setValue(3)

        self.date_premiere = DateOptionnelle()

        self.spin_intervalle = QSpinBox()
        self.spin_intervalle.setRange(1, 365)
        self.spin_intervalle.setValue(30)
        self.spin_intervalle.setSuffix(" jours")

        form.addRow("Type de document:", self.combo_type)
        form.addRow("Compte à débiter:", self.combo_compte)
        form.addRow("Modèle d'impression:", self.combo_modele)
        form.addRow("Fournisseur / Bénéficiaire:", self.combo_tiers)
        self.label_agence = QLabel("Agence émettrice:")
        form.addRow(self.label_agence, self.edit_agence)
        form.addRow("Localité / Lieu:", self.edit_lieu)
        form.addRow("Motif (commun):", self.edit_motif)
        form.addRow("N° de départ:", self.edit_numero_depart)
        form.addRow("Montant total:", self.spin_montant_total)
        form.addRow("Nombre d'échéances:", self.spin_nombre)
        self.label_date_premiere = QLabel("Date de la 1ère échéance:")
        form.addRow(self.label_date_premiere, self.date_premiere)
        form.addRow("Intervalle entre échéances:", self.spin_intervalle)

        btn_repartir = QPushButton("↻ Répartir également et prévisualiser")
        btn_repartir.clicked.connect(self.repartir_egalement)
        form.addRow(btn_repartir)

        form_box_layout = QVBoxLayout(form_box)
        form_box_layout.addWidget(form_widget)
        splitter.addWidget(form_box)

        # ---------------- Tableau des échéances ----------------
        table_box = QGroupBox("Échéances (modifiables avant génération)")
        table_layout = QVBoxLayout(table_box)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["N°", "Date", "Montant (DT)", "N° document"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table_layout.addWidget(self.table)

        # Connexion faite UNE SEULE FOIS (cf. correction du bug 1.4).
        self.table.itemChanged.connect(self._update_total)

        self.label_total = QLabel("")
        table_layout.addWidget(self.label_total)

        btn_row = QHBoxLayout()
        btn_generer = QPushButton("Générer les échéances (sans imprimer)")
        btn_generer.clicked.connect(self.generer)
        btn_generer_imprimer = QPushButton("Générer et imprimer toutes les échéances")
        btn_generer_imprimer.clicked.connect(self.generer_et_imprimer)
        btn_generer_pdf = QPushButton("Générer et exporter en PDF…")
        btn_generer_pdf.setToolTip(
            "Générer les échéances et les exporter dans un seul fichier PDF "
            "multi-pages (une page par échéance)."
        )
        btn_generer_pdf.clicked.connect(self.generer_et_exporter_pdf)
        btn_row.addWidget(btn_generer)
        btn_row.addWidget(btn_generer_imprimer)
        btn_row.addWidget(btn_generer_pdf)
        table_layout.addLayout(btn_row)

        splitter.addWidget(table_box)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)

        self._on_type_changed(self.combo_type.currentText())

    def _on_type_changed(self, type_doc):
        show_agence = type_doc in ("traite", "virement")
        self.label_agence.setVisible(show_agence)
        self.edit_agence.setVisible(show_agence)
        self.label_date_premiere.setText(
            "Date de la 1ère échéance:" if type_doc != "traite"
            else "Date d'échéance de la 1ère traite:"
        )
        self.refresh_lists()

    @staticmethod
    def _selectionner(combo, valeur, defaut=-1):
        """Sélectionne l'élément de donnée 'valeur' ; sinon l'index 'defaut'
        (-1 = champ vide)."""
        idx = combo.findData(valeur) if valeur is not None else -1
        combo.setCurrentIndex(idx if idx >= 0 else defaut)

    def _maj_agence(self):
        compte = self._get_compte()
        self.edit_agence.setText((compte["agence"] or "") if compte else "")

    def refresh_lists(self):
        """Recharge les listes (comptes de la société active, modèles, tiers) en
        conservant les choix déjà faits ; un champ jamais renseigné reste vide."""
        type_doc = self.combo_type.currentText()
        compte_id = self.combo_compte.currentData()
        modele_id = self.combo_modele.currentData()
        tiers_id = self.combo_tiers.currentData()

        combos = (self.combo_compte, self.combo_modele, self.combo_tiers)
        for c in combos:
            c.blockSignals(True)

        self.combo_compte.clear()
        for c in db.list_comptes(societe_id=societe_context.courante_id()):
            self.combo_compte.addItem(f"{c['banque_nom']} - {c['numero']} ({c['titulaire']})", c["id"])
        self._selectionner(self.combo_compte, compte_id)

        self.combo_modele.clear()
        modeles = list(db.list_modeles(type_doc))
        for m in modeles:
            self.combo_modele.addItem(m["nom"], m["id"])
        defaut = next((i for i, m in enumerate(modeles) if m["par_defaut"]), 0)
        self._selectionner(self.combo_modele, modele_id, defaut=defaut if modeles else -1)

        self.combo_tiers.clear()
        type_filter = None if type_doc == "virement" else "fournisseur"
        for t in db.list_tiers(type_filter):
            self.combo_tiers.addItem(f"[{t['type']}] {t['nom']}", t["id"])
        self._selectionner(self.combo_tiers, tiers_id)

        for c in combos:
            c.blockSignals(False)
        self._maj_agence()

    def reinitialiser_formulaire(self):
        """Vide tous les champs à remplir (ouverture, changement de société)."""
        self.refresh_lists()
        self.combo_compte.setCurrentIndex(-1)
        self.combo_tiers.setCurrentIndex(-1)
        self.edit_agence.clear()
        self.edit_lieu.clear()
        self.edit_motif.clear()
        self.edit_numero_depart.clear()
        self.spin_montant_total.setValue(0)
        self.date_premiere.vider()
        self.table.setRowCount(0)
        self.label_total.setText("")

    def _get_compte(self):
        cid = self.combo_compte.currentData()
        if cid is None:
            return None
        return next((c for c in db.list_comptes() if c["id"] == cid), None)

    def _get_tiers(self):
        tid = self.combo_tiers.currentData()
        if tid is None:
            return None
        return next((t for t in db.list_tiers() if t["id"] == tid), None)

    def _get_modele(self):
        mid = self.combo_modele.currentData()
        if mid is None:
            return None
        return db.get_modele(mid)

    def repartir_egalement(self):
        montant_total = self.spin_montant_total.value()
        n = self.spin_nombre.value()
        if montant_total <= 0:
            QMessageBox.warning(self, "Erreur", "Veuillez saisir le montant total (supérieur à 0).")
            return
        if self.date_premiere.date() is None:
            QMessageBox.warning(self, "Erreur",
                                 "Veuillez saisir la date de la 1ère échéance (jj/mm/aaaa).")
            return

        montant_unitaire = round(montant_total / n, 3)
        montants = [montant_unitaire] * n
        ecart = round(montant_total - sum(montants), 3)
        montants[-1] = round(montants[-1] + ecart, 3)

        self.table.blockSignals(True)
        self.table.setRowCount(n)
        for i in range(n):
            date_i = self.date_premiere.date().addDays(i * self.spin_intervalle.value())
            numero_i = generer_numero(self.edit_numero_depart.text(), i)

            self.table.setItem(i, 0, QTableWidgetItem(str(i + 1)))
            self.table.setItem(i, 1, QTableWidgetItem(date_i.toString("dd/MM/yyyy")))
            self.table.setItem(i, 2, QTableWidgetItem(f"{montants[i]:.3f}"))
            self.table.setItem(i, 3, QTableWidgetItem(numero_i))
        self.table.blockSignals(False)

        self._update_total()

    def _update_total(self, *_args):
        total = 0.0
        for i in range(self.table.rowCount()):
            item = self.table.item(i, 2)
            if item:
                try:
                    total += float(item.text().replace(",", "."))
                except ValueError:
                    pass
        montant_cible = self.spin_montant_total.value()
        ecart = round(total - montant_cible, 3)
        couleur = "#1a7a1a" if abs(ecart) < 0.001 else "#c0392b"
        self.label_total.setText(
            f"<span style='color:{couleur}'>Total des échéances : {total:.3f} DT "
            f"(cible : {montant_cible:.3f} DT, écart : {ecart:+.3f} DT)</span>"
        )

    def _lire_echeances_du_tableau(self):
        echeances = []
        for i in range(self.table.rowCount()):
            date_item = self.table.item(i, 1)
            montant_item = self.table.item(i, 2)
            numero_item = self.table.item(i, 3)
            date_qd = QDate.fromString(date_item.text() if date_item else "", "dd/MM/yyyy")
            try:
                montant = float((montant_item.text() if montant_item else "0").replace(",", "."))
            except ValueError:
                montant = 0.0
            echeances.append({
                "date": date_qd,
                "montant": montant,
                "numero": numero_item.text() if numero_item else "",
            })
        return echeances

    def _verifier_plafond_et_peremption_echeances(self, modele, echeances, type_doc):
        if type_doc != "cheque" or not modele:
            return True

        plafond = modele["plafond"]
        date_expiration_str = modele["date_expiration"]
        date_expiration = None
        if date_expiration_str:
            date_expiration = QDate.fromString(date_expiration_str, "yyyy-MM-dd")
            if not date_expiration.isValid():
                date_expiration = None

        aujourd_hui = QDate.currentDate()

        problemes_plafond = []
        problemes_peremption = []

        for i, e in enumerate(echeances):
            montant = e["montant"]
            date_emission_effective = aujourd_hui if type_doc == "traite" else e["date"]

            if plafond is not None and montant > plafond:
                problemes_plafond.append((i + 1, montant))
            if (date_expiration is not None
                    and date_emission_effective.isValid()
                    and date_emission_effective > date_expiration):
                problemes_peremption.append((i + 1, date_emission_effective))

        if problemes_plafond:
            lignes = "\n".join(
                f"  - Échéance {n} : {m:,.3f} DT" for n, m in problemes_plafond
            )
            QMessageBox.warning(
                self, "Plafond dépassé",
                f"Une ou plusieurs échéances dépassent le plafond autorisé pour "
                f"ce chéquier ({plafond:,.3f} DT), tel que détecté sur le scan "
                f"du chèque vierge.\n\n"
                f"Modèle : {modele['nom']}\n"
                f"Échéances concernées :\n{lignes}\n\n"
                f"Réduisez le montant total, augmentez le nombre d'échéances, "
                f"ou choisissez un autre modèle/chéquier."
            )
            return False

        if problemes_peremption:
            lignes = "\n".join(
                f"  - Échéance {n} : émission prévue le {d.toString('dd/MM/yyyy')}"
                for n, d in problemes_peremption
            )
            QMessageBox.warning(
                self, "Chéquier périmé",
                f"La date de péremption de ce chéquier "
                f"({date_expiration.toString('dd/MM/yyyy')}), détectée sur le scan "
                f"du chèque vierge, est dépassée par une ou plusieurs échéances.\n\n"
                f"Modèle : {modele['nom']}\n"
                f"Échéances concernées :\n{lignes}\n\n"
                f"Raccourcissez l'étalement ou utilisez un autre chéquier."
            )
            return False

        return True

    def _valider_avant_generation(self):
        if self.combo_compte.currentData() is None:
            QMessageBox.warning(self, "Erreur", "Veuillez sélectionner un compte.")
            return False
        if self.combo_modele.currentData() is None:
            QMessageBox.warning(self, "Erreur", "Aucun modèle disponible pour ce type de document.")
            return False
        if self.combo_tiers.currentData() is None:
            QMessageBox.warning(self, "Erreur", "Veuillez sélectionner un fournisseur/bénéficiaire.")
            return False
        if self.table.rowCount() == 0:
            QMessageBox.warning(self, "Erreur", "Cliquez d'abord sur \"Répartir également\" pour "
                                                 "générer le tableau des échéances.")
            return False
        total = sum(e["montant"] for e in self._lire_echeances_du_tableau())
        if abs(total - self.spin_montant_total.value()) > 0.001:
            reponse = QMessageBox.question(
                self, "Écart détecté",
                f"Le total des échéances ({total:.3f} DT) ne correspond pas exactement au montant "
                f"total ({self.spin_montant_total.value():.3f} DT). Continuer quand même ?"
            )
            if reponse != QMessageBox.Yes:
                return False

        modele = self._get_modele()
        echeances = self._lire_echeances_du_tableau()
        if not self._verifier_plafond_et_peremption_echeances(
            modele, echeances, self.combo_type.currentText()
        ):
            return False

        return True

    def generer(self, *_args, silencieux=False):
        """
        Génère et enregistre les échéances en base.

        silencieux : si True, la boîte « Échéances générées » n'est PAS
        affichée. Utilisé par generer_et_imprimer / generer_et_exporter_pdf
        qui affichent à la place une boîte de synthèse (impression ou PDF)
        afin d'éviter deux fenêtres modales consécutives.

        Retourne la liste des documents générés sous forme de tuples
        (doc_id, champs, valeurs, modele) — ou None si la validation a
        échoué (dans ce cas rien n'a été généré).
        """
        if not self._valider_avant_generation():
            return None

        type_doc = self.combo_type.currentText()
        compte = self._get_compte()
        tiers = self._get_tiers()
        modele = self._get_modele()
        agence = self.edit_agence.text()
        lieu = self.edit_lieu.text()
        motif = self.edit_motif.text()
        echeances = self._lire_echeances_du_tableau()
        n = len(echeances)

        echelonnement_id = db.add_echelonnement(
            type_doc, compte["id"], tiers["id"], modele["id"],
            self.spin_montant_total.value(), n, motif, lieu,
        )

        champs = json.loads(modele["champs_json"])
        aujourd_hui = QDate.currentDate().toString("dd/MM/yyyy")
        aujourd_hui_iso = QDate.currentDate().toString("yyyy-MM-dd")

        documents_generes = []
        for i, e in enumerate(echeances):
            date_str = e["date"].toString("dd/MM/yyyy")
            date_iso = e["date"].toString("yyyy-MM-dd")

            if type_doc == "traite":
                date_emission_str, date_emission_iso = aujourd_hui, aujourd_hui_iso
                date_echeance_str, date_echeance_iso = date_str, date_iso
            else:
                date_emission_str, date_emission_iso = date_str, date_iso
                date_echeance_str, date_echeance_iso = "", None

            valeurs, lettres = construire_valeurs(
                type_doc, compte, tiers, e["numero"], e["montant"], lieu,
                date_emission_str, date_echeance_str, motif, agence, "",
            )

            doc_id = db.add_document(
                type_doc, modele["id"], compte["id"], tiers["id"], e["numero"], e["montant"],
                lettres, date_emission_iso, date_echeance_iso, lieu, motif, valeurs,
                statut="a_imprimer", echelonnement_id=echelonnement_id,
                numero_echeance=i + 1, total_echeances=n,
                societe_id=societe_context.courante_id(),
            )
            documents_generes.append((doc_id, champs, valeurs, modele))

        if not silencieux:
            QMessageBox.information(
                self, "Échéances générées",
                f"{n} échéance(s) ont été générées et enregistrées dans l'historique "
                f"(plan #{echelonnement_id})."
            )

        self.table.setRowCount(0)
        self.label_total.setText("")
        return documents_generes

    def generer_et_imprimer(self):
        # silencieux=True : generer() n'affiche pas la boîte « Échéances
        # générées ». On affiche à la place une synthèse après l'impression
        # (voir plus bas), pour ne pas enchaîner deux fenêtres modales.
        docs = self.generer(silencieux=True)
        if not docs:
            return
        type_doc = self.combo_type.currentText()
        for doc_id, champs, valeurs, modele in docs:
            print_service.print_preview(
                champs, valeurs, modele["largeur_mm"], modele["hauteur_mm"],
                self, fond_image=db.resoudre_fond(modele["fond_image"]),
                type_doc=type_doc,
            )

        # Les échéances ont été créées avec statut='a_imprimer'. Après
        # affichage des aperçus, on propose de les marquer comme
        # imprimées (l'utilisateur a explicitement cliqué sur « Générer
        # et imprimer »). Une confirmation est demandée car l'aperçu peut
        # aussi n'avoir servi qu'à vérifier sans imprimer.
        n = len(docs)
        reponse = QMessageBox.question(
            self, "Impression terminée",
            f"{n} échéance(s) ont été générées et enregistrées.\n\n"
            f"Mettre à jour leur date d'impression à maintenant, et les "
            f"marquer comme « Imprimées » ?\n\n"
            f"Répondez « Non » si vous avez seulement consulté les aperçus "
            f"sans lancer d'impression (elles resteront au statut "
            f"« À imprimer » dans l'historique).",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes,
        )
        if reponse == QMessageBox.Yes:
            db.marquer_imprime_lot([doc_id for doc_id, *_ in docs])

    def generer_et_exporter_pdf(self):
        # silencieux=True : la boîte de synthèse PDF (ci-dessous) remplace
        # la boîte « Échéances générées ».
        docs = self.generer(silencieux=True)
        if not docs:
            return

        type_doc = self.combo_type.currentText()
        n = len(docs)
        nom_defaut = f"echeances_{type_doc}_{n}p.pdf"
        chemin, _ = QFileDialog.getSaveFileName(
            self, "Exporter les échéances en PDF", nom_defaut, "Fichiers PDF (*.pdf)"
        )
        if not chemin:
            return
        if not chemin.lower().endswith(".pdf"):
            chemin += ".pdf"

        documents = [{
            "champs": champs,
            "valeurs": valeurs,
            "largeur_mm": modele["largeur_mm"],
            "hauteur_mm": modele["hauteur_mm"],
            "fond_image": db.resoudre_fond(modele["fond_image"]),
            "type_doc": type_doc,
        } for _, champs, valeurs, modele in docs]

        ok = print_service.export_pdf_multiple(documents, chemin)
        if ok:
            QMessageBox.information(
                self, "PDF créé",
                f"{n} échéance(s) ont été générées et enregistrées dans l'historique.\n\n"
                f"Le PDF multi-pages ({n} page(s)) a été enregistré :\n{chemin}"
            )
        else:
            QMessageBox.warning(
                self, "Échec de l'export",
                f"{n} échéance(s) ont été générées et enregistrées, mais "
                f"l'export PDF multi-pages a échoué. "
                f"Consultez logs/app.log pour plus de détails."
            )