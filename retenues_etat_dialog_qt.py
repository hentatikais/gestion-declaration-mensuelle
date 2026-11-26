# -*- coding: utf-8 -*-
# retenues_etat_dialog_qt.py
"""
Dialogue de génération des états PDF — Retenues à la source
============================================================
Offre une interface unifiée pour :
  - Choisir le type d'état (mensuel / annuel / fiche bénéficiaire)
  - Sélectionner la période et les bénéficiaires
  - Générer et ouvrir les PDFs

Appelé depuis :
  app_qt.py → menu Bénéficiaires → "État global retenues PDF"
              menu Bénéficiaires → "Fiche bénéficiaire PDF"
"""
from __future__ import annotations

import logging
import os
import sys
from datetime import datetime
from typing import Optional

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QFrame, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QProgressBar,
    QPushButton, QRadioButton, QSpinBox, QVBoxLayout, QWidget,
    QApplication
)

from theme_qt import COLORS

logger = logging.getLogger(__name__)

from constants import MOIS_NOMS


def _btn(label, color, slot, shortcut="") -> QPushButton:
    b = QPushButton(label)
    b.setStyleSheet(f"""
        QPushButton {{
            background:{color}; color:#fff; border:none;
            border-radius:6px; padding:6px 16px; font-weight:600;
        }}
        QPushButton:hover {{ background:{color}CC; }}
        QPushButton:disabled {{ background:#555; color:#999; }}
    """)
    b.clicked.connect(slot)
    if shortcut:
        b.setShortcut(shortcut)
    return b


class RetenuesEtatDialog(QDialog):
    """
    Dialogue principal de génération des états retenues PDF.

    Paramètres:
      db_manager    : gestionnaire de base de données
      societe_id    : société courante
      declaration   : déclaration mensuelle courante (peut être None)
      mode          : "global" (état récap) | "fiche" (fiche bénéficiaire)
    """

    def __init__(self, parent: Optional[QWidget], db_manager,
                 societe_id: int, declaration=None,
                 mode: str = "global"):
        super().__init__(parent)
        self.db          = db_manager
        self.societe_id  = societe_id
        self.declaration = declaration
        self.initial_mode = mode

        annee_ref = declaration.annee if declaration else datetime.now().year
        mois_ref  = declaration.mois  if declaration else datetime.now().month

        self.setWindowTitle("📄  Génération — États des retenues à la source")
        self.setModal(True)
        self.setMinimumSize(780, 580)
        self.resize(860, 640)

        self._annee_ref = annee_ref
        self._mois_ref  = mois_ref
        self._generated: list[str] = []   # chemins des PDFs générés

        self._build_ui()
        self._load_beneficiaires()
        self._set_initial_mode()

    # ── Construction UI ───────────────────────────────────────────────────────

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setSpacing(0)
        root.setContentsMargins(0, 0, 0, 0)

        # Titre
        header = QWidget()
        header.setFixedHeight(56)
        header.setStyleSheet(
            f"background:{COLORS['primary']}; border-bottom:1px solid {COLORS['border']};")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(16, 8, 16, 8)
        t = QLabel("📄  États des retenues à la source")
        t.setStyleSheet("color:#fff; font-size:13pt; font-weight:700;")
        hl.addWidget(t)
        hl.addStretch()
        root.addWidget(header)

        # Corps
        body = QWidget()
        body_vl = QVBoxLayout(body)
        body_vl.setContentsMargins(14, 14, 14, 10)
        body_vl.setSpacing(10)

        # ── 1. Type d'état ────────────────────────────────────────────────
        type_box = QGroupBox("1.  Type d'état à générer")
        tl = QHBoxLayout(type_box)
        tl.setSpacing(20)

        self._rg = QButtonGroup(self)
        for rb_id, (label, tooltip) in enumerate([
            ("📊  État mensuel complet",
             "Toutes les retenues + détail bénéficiaires de la déclaration courante"),
            ("📅  État annuel (12 mois)",
             "Synthèse des 12 mois de l'exercice sélectionné"),
            ("👤  Fiche(s) bénéficiaire",
             "Une fiche individuelle par bénéficiaire sélectionné"),
        ]):
            rb = QRadioButton(label)
            rb.setToolTip(tooltip)
            rb.setStyleSheet(f"color:{COLORS['text_primary']}; font-weight:600;")
            self._rg.addButton(rb, rb_id)
            tl.addWidget(rb)
        self._rg.button(0).setChecked(True)
        self._rg.idToggled.connect(self._on_type_changed)
        tl.addStretch()
        body_vl.addWidget(type_box)

        # ── 2. Période ────────────────────────────────────────────────────
        periode_box = QGroupBox("2.  Période")
        pl = QHBoxLayout(periode_box)
        pl.setSpacing(16)

        pl.addWidget(QLabel("Année :"))
        self._annee_spin = QSpinBox()
        self._annee_spin.setRange(2015, datetime.now().year + 1)
        self._annee_spin.setValue(self._annee_ref)
        self._annee_spin.setFixedWidth(80)
        self._annee_spin.valueChanged.connect(self._load_beneficiaires)
        pl.addWidget(self._annee_spin)

        pl.addWidget(QLabel("Mois :"))
        self._mois_combo = QComboBox()
        for m, n in MOIS_NOMS.items():
            self._mois_combo.addItem(n, userData=m)
        self._mois_combo.setCurrentIndex(self._mois_ref - 1)
        self._mois_combo.setFixedWidth(120)
        pl.addWidget(self._mois_combo)

        self._mois_combo_lbl = QLabel("Mois :")
        pl.addWidget(QLabel("  "))

        self._use_current_decl = QCheckBox("Utiliser la déclaration courante")
        self._use_current_decl.setChecked(self.declaration is not None)
        self._use_current_decl.setEnabled(self.declaration is not None)
        pl.addWidget(self._use_current_decl)

        pl.addStretch()
        body_vl.addWidget(periode_box)

        # ── 3. Bénéficiaires ──────────────────────────────────────────────
        self._ben_box = QGroupBox("3.  Sélection des bénéficiaires")
        bl = QVBoxLayout(self._ben_box)
        bl.setSpacing(6)

        search_row = QHBoxLayout()
        self._ben_search = QLineEdit()
        self._ben_search.setPlaceholderText("Filtrer par nom, CIN, IF…")
        self._ben_search.textChanged.connect(self._filter_ben_list)
        search_row.addWidget(self._ben_search)
        search_row.addWidget(_btn("✔ Tout sélectionner", COLORS["info"],
                                   self._select_all_ben))
        search_row.addWidget(_btn("✗ Tout désélectionner", COLORS["warning"],
                                   self._deselect_all_ben))
        bl.addLayout(search_row)

        self._ben_list = QListWidget()
        self._ben_list.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)
        self._ben_list.setAlternatingRowColors(True)
        self._ben_list.setMinimumHeight(160)
        bl.addWidget(self._ben_list)

        self._ben_count_lbl = QLabel("0 bénéficiaire(s)")
        self._ben_count_lbl.setStyleSheet(
            f"color:{COLORS['text_secondary']}; font-size:9pt;")
        bl.addWidget(self._ben_count_lbl)

        body_vl.addWidget(self._ben_box)

        # ── 4. Options ────────────────────────────────────────────────────
        opt_box = QGroupBox("4.  Options")
        ol = QHBoxLayout(opt_box)
        self._opt_open   = QCheckBox("Ouvrir le PDF après génération")
        self._opt_open.setChecked(True)
        self._opt_fiches = QCheckBox("Générer toutes les fiches en un seul PDF")
        self._opt_fiches.setChecked(True)
        ol.addWidget(self._opt_open)
        ol.addWidget(self._opt_fiches)
        ol.addStretch()
        body_vl.addWidget(opt_box)

        # ── Barre de progression ──────────────────────────────────────────
        self._progress = QProgressBar()
        self._progress.setVisible(False)
        self._progress.setStyleSheet(f"QProgressBar::chunk {{ background:{COLORS['success']}; }}")
        body_vl.addWidget(self._progress)

        # ── Log ───────────────────────────────────────────────────────────
        self._log = QLabel("Prêt.")
        self._log.setStyleSheet(
            f"color:{COLORS['text_secondary']}; font-size:8.5pt; "
            f"background:{COLORS['surface']}; padding:4px 8px; border-radius:4px;")
        self._log.setWordWrap(True)
        body_vl.addWidget(self._log)

        body_vl.addStretch()
        root.addWidget(body, stretch=1)

        # ── Boutons bas ───────────────────────────────────────────────────
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{COLORS['border']};")
        root.addWidget(sep)

        bar = QWidget()
        bar.setStyleSheet(f"background:{COLORS['surface']};")
        bar.setFixedHeight(54)
        bl2 = QHBoxLayout(bar)
        bl2.setContentsMargins(14, 8, 14, 8)
        bl2.setSpacing(8)

        self._btn_generate = _btn("⚡  Générer PDF", COLORS["success"],
                                   self._generate, "Return")
        self._btn_open_last = _btn("📂  Ouvrir dernier", COLORS["info"],
                                    self._open_last)
        self._btn_open_last.setEnabled(False)
        btn_close = _btn("✖  Fermer", COLORS["error"], self.accept, "Escape")

        bl2.addWidget(self._btn_generate)
        bl2.addWidget(self._btn_open_last)
        bl2.addStretch()
        bl2.addWidget(btn_close)
        root.addWidget(bar)

    # ── Logique ───────────────────────────────────────────────────────────────

    def _set_initial_mode(self):
        mode_map = {"global": 0, "annuel": 1, "fiche": 2}
        idx = mode_map.get(self.initial_mode, 0)
        self._rg.button(idx).setChecked(True)
        self._on_type_changed(idx, True)

    def _on_type_changed(self, btn_id: int, checked: bool):
        if not checked:
            return
        is_fiche   = (btn_id == 2)
        is_annuel  = (btn_id == 1)
        # Mois utile seulement pour mensuel et fiche
        self._mois_combo.setEnabled(not is_annuel)
        self._ben_box.setEnabled(is_fiche)
        self._opt_fiches.setEnabled(is_fiche)

    def _load_beneficiaires(self):
        """Charge la liste des bénéficiaires de l'année/mois sélectionnés."""
        self._ben_list.clear()
        annee = self._annee_spin.value()
        mois  = self._mois_combo.currentData()
        try:
            session = self.db.get_session()
            if not session:
                return
            try:
                from models import DeclarationMensuelle, RetenueDetail
                q = session.query(DeclarationMensuelle).filter_by(
                    societe_id=self.societe_id, annee=annee)
                if self._rg.checkedId() != 1:   # pas annuel → filtrer par mois
                    q = q.filter_by(mois=mois)
                ids = [d.id for d in q.all()]
                if not ids:
                    self._ben_count_lbl.setText("Aucune déclaration trouvée pour cette période.")
                    return
                details = (session.query(
                              RetenueDetail.nom_beneficiaire,
                              RetenueDetail.cin_beneficiaire,
                              RetenueDetail.identifiant_fiscal_beneficiaire)
                           .filter(RetenueDetail.declaration_id.in_(ids))
                           .distinct()
                           .order_by(RetenueDetail.nom_beneficiaire)
                           .all())
                seen = set()
                for nom, cin, if_ in details:
                    if not nom or nom in seen:
                        continue
                    seen.add(nom)
                    label = nom
                    if cin:   label += f"  |  {cin}"
                    if if_:   label += f"  |  {if_}"
                    item = QListWidgetItem(label)
                    item.setData(Qt.ItemDataRole.UserRole, nom)
                    item.setCheckState(Qt.CheckState.Checked)
                    self._ben_list.addItem(item)
                self._ben_count_lbl.setText(
                    f"{self._ben_list.count()} bénéficiaire(s) — "
                    f"cliquez pour cocher/décocher")
            finally:
                session.close()
        except Exception as e:
            logger.error(f"_load_beneficiaires: {e}")
            self._ben_count_lbl.setText(f"Erreur : {e}")

    def _filter_ben_list(self, text: str):
        text = text.lower().strip()
        for i in range(self._ben_list.count()):
            item = self._ben_list.item(i)
            item.setHidden(bool(text) and text not in item.text().lower())

    def _select_all_ben(self):
        for i in range(self._ben_list.count()):
            self._ben_list.item(i).setCheckState(Qt.CheckState.Checked)

    def _deselect_all_ben(self):
        for i in range(self._ben_list.count()):
            self._ben_list.item(i).setCheckState(Qt.CheckState.Unchecked)

    def _checked_bens(self) -> list[str]:
        result = []
        for i in range(self._ben_list.count()):
            item = self._ben_list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                result.append(item.data(Qt.ItemDataRole.UserRole))
        return result

    # ── Génération ────────────────────────────────────────────────────────────

    @Slot()
    def _generate(self):
        btn_id = self._rg.checkedId()
        annee  = self._annee_spin.value()
        mois   = self._mois_combo.currentData()

        self._btn_generate.setEnabled(False)
        self._progress.setVisible(True)
        self._progress.setRange(0, 0)   # mode indéterminé
        self._generated.clear()
        QApplication.processEvents()

        try:
            from retenues_etat_pdf import RetenuesEtatPDF
            gen = RetenuesEtatPDF(self.db)

            if btn_id == 0:
                # ── État mensuel ──────────────────────────────────────────
                self._log_msg("Génération de l'état mensuel…")
                decl_id = self._resolve_declaration_id(annee, mois)
                if decl_id is None:
                    self._log_msg(
                        f"❌  Aucune déclaration trouvée pour "
                        f"{MOIS_NOMS[mois]} {annee}.", error=True)
                    return
                path = gen.etat_mensuel(decl_id)
                if path:
                    self._generated.append(path)
                    self._log_msg(f"✅  État récapitulatif généré :\n{path}")
                path_det = gen.generate_etat_detaille(decl_id)
                if path_det:
                    self._generated.append(path_det)
                    self._log_msg(f"✅  État détaillé généré :\n{path_det}")

            elif btn_id == 1:
                # ── État annuel ───────────────────────────────────────────
                self._log_msg(f"Génération de l'état annuel {annee}…")
                path = gen.etat_annuel(self.societe_id, annee)
                if path:
                    self._generated.append(path)
                    self._log_msg(f"✅  État annuel généré :\n{path}")
                else:
                    self._log_msg(f"❌  Échec génération état annuel {annee}.", error=True)

            else:
                # ── Fiches bénéficiaires ──────────────────────────────────
                bens = self._checked_bens()
                if not bens:
                    self._log_msg("❌  Sélectionnez au moins un bénéficiaire.",
                                  error=True)
                    return

                if self._opt_fiches.isChecked():
                    # Tout en un PDF (via etat mensuel multi-fiche)
                    self._log_msg(
                        f"Génération de {len(bens)} fiche(s) en un seul PDF…")
                    decl_id = self._resolve_declaration_id(annee, mois)
                    if decl_id:
                        path = gen.etat_beneficiaires_mensuel(decl_id)
                        if path:
                            self._generated.append(path)
                            self._log_msg(f"✅  Fiches générées :\n{path}")
                        else:
                            self._log_msg("❌  Échec génération fiches bénéficiaires.", error=True)
                    else:
                        # Mode annuel : générer fiche par fiche
                        self._progress.setRange(0, len(bens))
                        for i, nom in enumerate(bens):
                            self._progress.setValue(i + 1)
                            self._log_msg(f"Fiche {i+1}/{len(bens)} : {nom}…")
                            QApplication.processEvents()
                            path = gen.fiche_beneficiaire(
                                self.societe_id, annee, nom)
                            if path:
                                self._generated.append(path)
                        self._log_msg(
                            f"✅  {len(bens)} fiche(s) générée(s) dans "
                            f"le dossier etats_retenues/")
                else:
                    # Un PDF par bénéficiaire
                    self._progress.setRange(0, len(bens))
                    for i, nom in enumerate(bens):
                        self._progress.setValue(i + 1)
                        self._log_msg(f"Fiche {i+1}/{len(bens)} : {nom}…")
                        QApplication.processEvents()
                        path = gen.fiche_beneficiaire(
                            self.societe_id, annee, nom)
                        if path:
                            self._generated.append(path)
                    self._log_msg(
                        f"✅  {len(bens)} fiche(s) générée(s).")

            self._btn_open_last.setEnabled(bool(self._generated))
            if self._opt_open.isChecked() and self._generated:
                self._open_file(self._generated[-1])

        except Exception as e:
            import traceback
            traceback.print_exc()
            self._log_msg(f"❌  Erreur : {e}", error=True)
        finally:
            self._progress.setVisible(False)
            self._progress.setRange(0, 1)
            self._progress.setValue(0)
            self._btn_generate.setEnabled(True)

    def _resolve_declaration_id(self, annee: int, mois: int) -> Optional[int]:
        """Retourne l'ID de la déclaration mensuelle, en priorité la déclaration courante."""
        if (self._use_current_decl.isChecked()
                and self.declaration
                and self.declaration.annee == annee
                and self.declaration.mois == mois):
            return self.declaration.id
        try:
            session = self.db.get_session()
            try:
                from models import DeclarationMensuelle
                decl = (session.query(DeclarationMensuelle)
                        .filter_by(societe_id=self.societe_id,
                                   annee=annee, mois=mois)
                        .first())
                return decl.id if decl else None
            finally:
                session.close()
        except Exception as e:
            logger.error(f"_resolve_declaration_id: {e}")
            return None

    def _log_msg(self, msg: str, error: bool = False):
        color = COLORS["error"] if error else COLORS["text_secondary"]
        self._log.setStyleSheet(
            f"color:{color}; font-size:8.5pt; "
            f"background:{COLORS['surface']}; padding:4px 8px; border-radius:4px;")
        self._log.setText(msg)
        QApplication.processEvents()

    @Slot()
    def _open_last(self):
        if self._generated:
            self._open_file(self._generated[-1])

    @staticmethod
    def _open_file(path: str):
        try:
            if sys.platform == "win32":
                os.startfile(path)
            elif sys.platform == "darwin":
                os.system(f"open '{path}'")
            else:
                os.system(f"xdg-open '{path}'")
        except Exception as e:
            logger.warning(f"_open_file: {e}")
