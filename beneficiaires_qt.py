# -*- coding: utf-8 -*-
# dialogs_qt/beneficiaires_qt.py
"""
Gestion des bénéficiaires — PySide6
  - BeneficiairesSearchDialog : recherche avancée (nom, CIN, IF)
  - Génération fiche bénéficiaire PDF (délègue au legacy)
  - Liste bénéficiaires par société / année
"""
from __future__ import annotations
from msgbox_qt import styled_critical, styled_warning, styled_info
from contextlib import contextmanager
import logging
import os
import sys
from datetime import datetime
from typing import Optional

from PySide6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout,
    QGroupBox, QLabel, QLineEdit, QPushButton, QSpinBox,
    QTableWidget, QTableWidgetItem, QAbstractItemView, QMenu, QFrame
)
from PySide6.QtCore import Qt, Slot
from theme_qt import COLORS

logger = logging.getLogger(__name__)

BEN_COLS = [
    ("Nom",              200, Qt.AlignmentFlag.AlignLeft),
    ("CIN",               90, Qt.AlignmentFlag.AlignLeft),
    ("Identifiant fiscal",120, Qt.AlignmentFlag.AlignLeft),
    ("Nb retenues",        80, Qt.AlignmentFlag.AlignCenter),
    ("Total (D)",         110, Qt.AlignmentFlag.AlignRight),
]

DET_COLS = [
    ("Mois",      70, Qt.AlignmentFlag.AlignCenter),
    ("Code",      60, Qt.AlignmentFlag.AlignCenter),
    ("Intitulé", 220, Qt.AlignmentFlag.AlignLeft),
    ("Base (D)", 110, Qt.AlignmentFlag.AlignRight),
    ("Taux",      60, Qt.AlignmentFlag.AlignCenter),
    ("Montant (D)", 110, Qt.AlignmentFlag.AlignRight),
]


class BeneficiairesSearchDialog(QDialog):
    """Fenêtre de recherche et gestion des bénéficiaires."""

    def __init__(self, parent: Optional[QWidget], db_manager,
                 societe_id: int, annee: Optional[int] = None):
        super().__init__(parent)
        self.db_manager  = db_manager
        self.societe_id  = societe_id
        self.annee       = annee or datetime.now().year

        self.setWindowTitle(f"Bénéficiaires — {self.annee}")
        self.setModal(False)           # non-modal : consultable librement
        self.setMinimumSize(820, 580)
        self._build()
        self._search()                 # charge tout au démarrage

    @contextmanager
    def _db_session(self):
        """Context manager DB : commit auto, rollback si exception.
        Usage: with self._db_session() as session: ...
        """
        session = self.db_manager.get_session()
        if session is None:
            raise RuntimeError("Impossible d'obtenir une session DB")
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


    # ── Construction ─────────────────────────────────────────────────────────
    def _build(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(10)

        # ── Barre titre + année ───────────────────────────────────────────
        title_bar = QHBoxLayout()
        title = QLabel("👥  Bénéficiaires de retenues à la source")
        title.setStyleSheet(
            f"color:{COLORS['primary_dark']}; font-size:13pt; font-weight:700;")
        title_bar.addWidget(title)
        title_bar.addStretch()
        title_bar.addWidget(QLabel("Année :"))
        self._annee_spin = QSpinBox()
        self._annee_spin.setMinimum(2020)
        self._annee_spin.setMaximum(datetime.now().year + 1)
        self._annee_spin.setValue(self.annee)
        self._annee_spin.setFixedWidth(80)
        self._annee_spin.valueChanged.connect(self._on_annee_change)
        title_bar.addWidget(self._annee_spin)
        vl.addLayout(title_bar)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{COLORS['border']};")
        vl.addWidget(sep)

        # ── Critères de recherche ─────────────────────────────────────────
        crit_box = QGroupBox("Critères de recherche")
        cl = QHBoxLayout(crit_box)

        cl.addWidget(QLabel("Nom :"))
        self._nom = QLineEdit()
        self._nom.setPlaceholderText("Nom ou prénom…")
        self._nom.returnPressed.connect(self._search)
        cl.addWidget(self._nom, stretch=2)

        cl.addWidget(QLabel("  CIN :"))
        self._cin = QLineEdit()
        self._cin.setPlaceholderText("8 chiffres")
        self._cin.setFixedWidth(100)
        self._cin.returnPressed.connect(self._search)
        cl.addWidget(self._cin)

        cl.addWidget(QLabel("  IF :"))
        self._if_ = QLineEdit()
        self._if_.setPlaceholderText("Identifiant fiscal")
        self._if_.setFixedWidth(120)
        self._if_.returnPressed.connect(self._search)
        cl.addWidget(self._if_)

        btn_search = self._btn("🔍  Rechercher", COLORS['primary'], self._search)
        btn_reset  = self._btn("🔄  Réinitialiser", COLORS['text_secondary'],
                               self._reset)
        cl.addWidget(btn_search)
        cl.addWidget(btn_reset)
        vl.addWidget(crit_box)

        # ── Statut ────────────────────────────────────────────────────────
        self._status_lbl = QLabel("Chargement…")
        self._status_lbl.setStyleSheet(
            f"color:{COLORS['text_secondary']}; font-style:italic;")
        vl.addWidget(self._status_lbl)

        # ── Tableau résultats ─────────────────────────────────────────────
        self._table = self._make_table(BEN_COLS)
        self._table.doubleClicked.connect(self._show_details)
        self._table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._table.customContextMenuRequested.connect(self._context_menu)
        vl.addWidget(self._table, stretch=1)

        # ── Boutons bas ───────────────────────────────────────────────────
        bar = QHBoxLayout()
        bar.addWidget(self._btn("📋  Voir détails", COLORS['info'],
                                self._show_details))
        bar.addWidget(self._btn("📄  Générer fiche PDF", COLORS['primary'],
                                self._generate_fiche))
        bar.addWidget(self._btn("👥  Toutes les fiches PDF", COLORS['success'],
                                self._generate_all))
        bar.addStretch()
        bar.addWidget(self._btn("Fermer", COLORS['error'], self.accept))
        vl.addLayout(bar)

    # ── Helpers UI ────────────────────────────────────────────────────────────
    @staticmethod
    def _btn(label, color, slot) -> QPushButton:
        b = QPushButton(label)
        b.setStyleSheet(f"""
            QPushButton{{background:{color}22;color:{color};
                border:1px solid {color}66;border-radius:6px;
                padding:5px 12px;font-weight:600;font-size:9pt;}}
            QPushButton:hover{{background:{color}44;}}
        """)
        b.clicked.connect(slot)
        return b

    @staticmethod
    def _make_table(cols) -> QTableWidget:
        t = QTableWidget(0, len(cols))
        t.setHorizontalHeaderLabels([c[0] for c in cols])
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setAlternatingRowColors(True)
        t.verticalHeader().setVisible(False)
        t.setSortingEnabled(True)
        t.horizontalHeader().setStretchLastSection(True)
        for i, (_, w, _) in enumerate(cols):
            t.setColumnWidth(i, w)
        return t

    @staticmethod
    def _item(text, align=Qt.AlignmentFlag.AlignLeft) -> QTableWidgetItem:
        item = QTableWidgetItem(str(text))
        item.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        return item

    # ── Logique ───────────────────────────────────────────────────────────────
    def _on_annee_change(self, val):
        self.annee = val
        self.setWindowTitle(f"Bénéficiaires — {self.annee}")
        self._search()

    def _reset(self):
        self._nom.clear(); self._cin.clear(); self._if_.clear()
        self._search()

    @Slot()
    def _search(self):
        nom = self._nom.text().strip().lower()
        cin = self._cin.text().strip()
        if_ = self._if_.text().strip().lower()
        try:
            from models import RetenueDetail
            with self._db_session() as session:
                decl_ids = self._get_declaration_ids(session)
                if decl_ids:
                    details = (session.query(RetenueDetail)
                               .filter(RetenueDetail.declaration_id.in_(decl_ids))
                               .all())
                else:
                    details = []

            # Grouper par bénéficiaire
            grouped: dict[str, dict] = {}
            for d in details:
                key = (d.nom_beneficiaire or "").strip()
                if not key:
                    continue
                if nom and nom not in key.lower():
                    continue
                if cin and cin not in (d.cin_beneficiaire or ""):
                    continue
                if if_ and if_ not in (d.identifiant_fiscal_beneficiaire or "").lower():
                    continue
                if key not in grouped:
                    grouped[key] = {
                        "cin": d.cin_beneficiaire or "",
                        "if": d.identifiant_fiscal_beneficiaire or "",
                        "nb": 0, "total": 0.0
                    }
                grouped[key]["nb"]    += 1
                grouped[key]["total"] += d.montant_retenue or 0

            self._populate(grouped)
            self._status_lbl.setText(
                f"{len(grouped)} bénéficiaire(s) trouvé(s) pour {self.annee}")

        except Exception as e:
            logger.error(f"BeneficiairesSearchDialog._search: {e}")
            self._status_lbl.setText(f"Erreur : {e}")

    def _get_declaration_ids(self, session) -> list[int]:
        """Retourne les IDs des déclarations actives (1/mois) de la société pour l'année."""
        try:
            from utils_fiscal import active_declarations_for_year
            return list(active_declarations_for_year(session, self.societe_id, self.annee).keys())
        except Exception as e:
            logger.warning(f"_fetch_declaration_ids: {e}")
            return []

    def _populate(self, grouped: dict):
        t = self._table
        t.setSortingEnabled(False)
        t.setRowCount(0)
        for nom, info in sorted(grouped.items()):
            r = t.rowCount(); t.insertRow(r)
            R = Qt.AlignmentFlag.AlignRight
            C = Qt.AlignmentFlag.AlignCenter
            L = Qt.AlignmentFlag.AlignLeft
            for c, (v, align) in enumerate([
                (nom,             L),
                (info["cin"],     L),
                (info["if"],      L),
                (str(info["nb"]), C),
                (f"{info['total']:.3f}", R),
            ]):
                it = self._item(v, align)
                if c == 0:
                    it.setData(Qt.ItemDataRole.UserRole, nom)
                t.setItem(r, c, it)
        t.setSortingEnabled(True)

    def _selected_nom(self) -> Optional[str]:
        row = self._table.currentRow()
        if row < 0:
            return None
        it0 = self._table.item(row, 0)
        if it0 is not None:
            val = it0.data(Qt.ItemDataRole.UserRole)
            return str(val) if val is not None else None
        return None

    # ── Actions ───────────────────────────────────────────────────────────────
    def _context_menu(self, pos):
        row = self._table.rowAt(pos.y())
        if row < 0:
            return
        menu = QMenu(self)
        menu.addAction("📋  Voir détails", self._show_details)
        menu.addAction("📄  Générer fiche PDF", self._generate_fiche)
        menu.exec(self._table.viewport().mapToGlobal(pos))

    @Slot()
    def _show_details(self):
        nom = self._selected_nom()
        if not nom:
            styled_warning(self, "Attention", "Sélectionnez un bénéficiaire.")
            return
        try:
            from models import RetenueDetail
            from constants import MOIS_NOMS
            with self._db_session() as session:
                ids = self._get_declaration_ids(session)
                details = (session.query(RetenueDetail)
                           .filter(RetenueDetail.declaration_id.in_(ids),
                                   RetenueDetail.nom_beneficiaire == nom)
                           .order_by(RetenueDetail.mois).all())
                rows = [
                    [MOIS_NOMS.get(d.mois, str(d.mois)),
                     str(d.code_retenue or "-"),
                     d.intitule_retenue or "-",
                     f"{d.base_retenue or 0:.3f}",
                     f"{((d.taux_retenue or 0) * 100 if 0 < (d.taux_retenue or 0) < 0.5 else (d.taux_retenue or 0)):.1f}%",
                     f"{d.montant_retenue or 0:.3f}"]
                    for d in details
                ]
                total = sum(d.montant_retenue or 0 for d in details)

            dlg = _DetailDialog(self, nom, self.annee, rows, total)
            dlg.exec()

        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    @Slot()
    def _generate_fiche(self):
        nom = self._selected_nom()
        if not nom:
            styled_warning(self, "Attention", "Sélectionnez un bénéficiaire.")
            return
        self._do_generate_fiche(nom)

    @Slot()
    def _generate_all(self):
        if self._table.rowCount() == 0:
            styled_warning(self, "Attention", "Aucun bénéficiaire à exporter.")
            return
        count = 0
        for row in range(self._table.rowCount()):
            it0 = self._table.item(row, 0)
            nom = None
            if it0 is not None:
                nom = it0.data(Qt.ItemDataRole.UserRole)
            if nom:
                self._do_generate_fiche(nom, silent=True)
                count += 1
        styled_info(self, "Succès", f"{count} fiche(s) générée(s).")

    def _do_generate_fiche(self, nom: str, silent: bool = False):
        try:
            import importlib
            mod = importlib.import_module("fiche_beneficiaire")
            fiche_cls = getattr(mod, "FicheBeneficiaire")
            gen = fiche_cls(self.db_manager)
            path = gen.generate(self.societe_id, self.annee, nom)
            if not silent:
                styled_info(self, "PDF généré ✅", f"Fiche de {nom}\nFichier : {path}")
                if sys.platform == "win32":
                    os.startfile(path)
        except (ImportError, AttributeError):
            if not silent:
                styled_info(self, "Information", "Module fiche_beneficiaire.py non disponible.\n"
                    "Assurez-vous qu'il est dans le projet.")
        except Exception as e:
            if not silent:
                styled_critical(self, "Erreur", str(e))


class _DetailDialog(QDialog):
    """Dialog de détail des retenues d'un bénéficiaire."""

    def __init__(self, parent, nom, annee, rows, total):
        super().__init__(parent)
        self.setWindowTitle(f"Détails — {nom} — {annee}")
        self.setModal(True)
        self.setMinimumSize(700, 400)
        vl = QVBoxLayout(self)

        title = QLabel(f"Retenues de {nom} — {annee}")
        title.setStyleSheet(
            f"color:{COLORS['primary_dark']}; font-size:12pt; font-weight:700;")
        vl.addWidget(title)

        t = QTableWidget(0, len(DET_COLS))
        t.setHorizontalHeaderLabels([c[0] for c in DET_COLS])
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setAlternatingRowColors(True)
        t.verticalHeader().setVisible(False)
        t.horizontalHeader().setStretchLastSection(True)
        for i, (_, w, _) in enumerate(DET_COLS):
            t.setColumnWidth(i, w)

        for rd in rows:
            r = t.rowCount(); t.insertRow(r)
            aligns = [Qt.AlignmentFlag.AlignCenter,
                      Qt.AlignmentFlag.AlignCenter,
                      Qt.AlignmentFlag.AlignLeft,
                      Qt.AlignmentFlag.AlignRight,
                      Qt.AlignmentFlag.AlignCenter,
                      Qt.AlignmentFlag.AlignRight]
            for c, (v, align) in enumerate(zip(rd, aligns)):
                item = QTableWidgetItem(str(v))
                item.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                t.setItem(r, c, item)

        vl.addWidget(t)

        tot_bar = QHBoxLayout()
        tot_bar.addStretch()
        tot_lbl = QLabel(f"Total : {total:.3f} D")
        tot_lbl.setStyleSheet(
            f"color:{COLORS['error']}; font-size:12pt; font-weight:700;")
        tot_bar.addWidget(tot_lbl)
        vl.addLayout(tot_bar)

        ok = QPushButton("Fermer")
        ok.setStyleSheet(
            f"background:{COLORS['primary']};color:white;border-radius:6px;"
            "padding:6px 18px;")
        ok.clicked.connect(self.accept)
        vl.addWidget(ok, alignment=Qt.AlignmentFlag.AlignRight)
