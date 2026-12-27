# -*- coding: utf-8 -*-
# tabs_qt/factures_tab_qt.py
"""
Onglet Factures — PySide6
Version corrigée pour le tri par ordre

CORRECTIONS DetachedInstanceError (rapprochement TEJ) :
  • Ajout de _db_readonly_session() : session sans commit → attributs non expirés
  • joinedload(FactureAchat.tiers_fournisseur) dans _rapprochement_tej
  • Helper _RapprochementTejDialog._safe_tiers() : accès défensif à la relation
"""

from __future__ import annotations
from msgbox_qt import styled_critical, styled_warning, styled_info
import sys
import os
import logging
import unicodedata
# Ajout du dossier parent au path pour les imports (theme_qt, models, etc.)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from typing import Optional, Callable, Any
from contextlib import contextmanager

from PySide6.QtWidgets import (
    QWidget, QTabWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QFormLayout,
    QTableWidget, QTableWidgetItem, QAbstractItemView,
    QPushButton, QLabel, QGroupBox,
    QFileDialog, QMessageBox, QLineEdit, QDateEdit, QDoubleSpinBox,
    QCheckBox, QDialog, QComboBox, QHeaderView, QFrame
)
from PySide6.QtCore import Qt, Signal, Slot, QDate, QItemSelectionModel, QTimer, QModelIndex
from PySide6.QtGui import QColor, QFont, QPalette, QBrush
from theme_qt import COLORS, apply_calendar_style
from compat_bridge import require_write
from models import (
    FactureAchat, FactureVente, RetenueDetail, StatutDeclaration,
    Societe, DeclarationMensuelle, TimbreFiscal, AutresTaxesCA, TVA
)
from utils_math import near_zero

logger = logging.getLogger(__name__)

# ── Colonnes ─────────────────────────────────────────────────────────────────
ACHAT_COLS = [
    ("Ordre",      55,  Qt.AlignmentFlag.AlignRight),
    ("Fournisseur",170, Qt.AlignmentFlag.AlignLeft),
    ("Facture N°", 130, Qt.AlignmentFlag.AlignLeft),
    ("Date",       92,  Qt.AlignmentFlag.AlignCenter),
    ("Base 0%",    88,  Qt.AlignmentFlag.AlignRight),
    ("Base 7%",    88,  Qt.AlignmentFlag.AlignRight),
    ("TVA 7%",     82,  Qt.AlignmentFlag.AlignRight),
    ("Base 13%",   88,  Qt.AlignmentFlag.AlignRight),
    ("TVA 13%",    82,  Qt.AlignmentFlag.AlignRight),
    ("Base 19%",   92,  Qt.AlignmentFlag.AlignRight),
    ("TVA 19%",    84,  Qt.AlignmentFlag.AlignRight),
    ("Total HT",   96,  Qt.AlignmentFlag.AlignRight),
    ("Total TVA",  92,  Qt.AlignmentFlag.AlignRight),
    ("Timbre",     70,  Qt.AlignmentFlag.AlignRight),
    ("Total TTC",  100, Qt.AlignmentFlag.AlignRight),
    ("Type",       110, Qt.AlignmentFlag.AlignLeft),
    ("Exo",         58,  Qt.AlignmentFlag.AlignCenter),
    ("Sus",         58,  Qt.AlignmentFlag.AlignCenter),
    ("N.A.",        58,  Qt.AlignmentFlag.AlignCenter),
]

VENTE_COLS = [
    ("Ordre",    55,  Qt.AlignmentFlag.AlignRight),
    ("Client",   160, Qt.AlignmentFlag.AlignLeft),
    ("Facture",  125, Qt.AlignmentFlag.AlignLeft),
    ("Timbre",   70,  Qt.AlignmentFlag.AlignRight),
    ("Base 7%",  88,  Qt.AlignmentFlag.AlignRight),
    ("TVA 7%",   84,  Qt.AlignmentFlag.AlignRight),
    ("Base 13%", 88,  Qt.AlignmentFlag.AlignRight),
    ("TVA 13%",  84,  Qt.AlignmentFlag.AlignRight),
    ("Base 19%", 92,  Qt.AlignmentFlag.AlignRight),
    ("TVA 19%",  84,  Qt.AlignmentFlag.AlignRight),
    ("Base 7.5%",88,  Qt.AlignmentFlag.AlignRight),
    ("TVA 7.5%", 84,  Qt.AlignmentFlag.AlignRight),
    ("Base 15%", 88,  Qt.AlignmentFlag.AlignRight),
    ("TVA 15%",  84,  Qt.AlignmentFlag.AlignRight),
    ("Base 22.5%",90, Qt.AlignmentFlag.AlignRight),
    ("TVA 22.5%",86,  Qt.AlignmentFlag.AlignRight),
    ("FODEC",    84,  Qt.AlignmentFlag.AlignRight),
    ("Exonéré",  84,  Qt.AlignmentFlag.AlignRight),
    ("Total HT", 96,  Qt.AlignmentFlag.AlignRight),
    ("Total TTC",100, Qt.AlignmentFlag.AlignRight),
]

FODEC_COLS = [
    ("Facture N°",  150, Qt.AlignmentFlag.AlignLeft),
    ("Client",      220, Qt.AlignmentFlag.AlignLeft),
    ("Base FODEC",  120, Qt.AlignmentFlag.AlignRight),
    ("Taux",         80, Qt.AlignmentFlag.AlignCenter),
    ("Montant",      120, Qt.AlignmentFlag.AlignRight),
]


class NumericTableWidgetItem(QTableWidgetItem):
    """Item de tableau avec tri intelligent (numérique, date, standard)."""
    
    def __init__(self, value, is_numeric=False):
        super().__init__()
        self.is_numeric = is_numeric
        self.is_date = False
        self.date_value = None
        
        if is_numeric:
            try:
                # Stocker la valeur numérique pour le tri
                self.numeric_value = float(value) if value else 0.0
                self.setText(str(value))
            except (ValueError, TypeError):
                self.numeric_value = 0.0
                self.setText(str(value) if value else "0")
        else:
            str_val = str(value) if value else ""
            self.setText(str_val)
            # Détection automatique de date au format JJ/MM/AAAA
            if len(str_val) == 10 and str_val[2] == '/' and str_val[5] == '/':
                try:
                    from datetime import datetime
                    self.date_value = datetime.strptime(str_val, "%d/%m/%Y")
                    self.is_date = True
                except (ValueError, TypeError):
                    pass  # Pas une date valide
    
    def __lt__(self, other):
        """Surcharge de l'opérateur < pour le tri."""
        if isinstance(other, NumericTableWidgetItem):
            if self.is_numeric and getattr(other, 'is_numeric', False):
                n_self = getattr(self, 'numeric_value', 0.0) or 0.0
                n_other = getattr(other, 'numeric_value', 0.0) or 0.0
                return n_self < n_other
            elif self.is_date and getattr(other, 'is_date', False):
                d_self = self.date_value
                d_other = getattr(other, 'date_value', None)
                if d_self is not None and d_other is not None:
                    return d_self < d_other
                return d_self is not None
        other_txt = other.text() if hasattr(other, 'text') else ""
        return (self.text() or "") < (other_txt or "")


class MultiSortTableWidget(QTableWidget):
    """
    QTableWidget professionnel avec support du tri multi-colonnes cumulable :
      - Clic normal sur colonne C : Tri principal unique (ASC <-> DESC).
      - Shift + Clic sur colonne C : Ajoute ou bascule un critère secondaire ou tertiaire.
      - Ctrl + Clic sur un en-tête : Réinitialise au tri d'origine (colonne 0 Ordre croissant).
      - Indicateurs visuels clairs dans les en-têtes : ▲¹ / ▼¹ (1er critère), ▲² / ▼² (2e critère), etc.
      - Navigation ↑↓ : déplace la sélection sur la ligne précédente/suivante visible.
    """
    sortedChanged = Signal()

    def __init__(self, rows: int = 0, cols: int = 0, raw_headers: list[str] | None = None, parent=None):
        super().__init__(rows, cols, parent)
        self._raw_headers = list(raw_headers or [])
        self._sort_criteria: list[tuple[int, bool]] = []
        super().setSortingEnabled(False)
        header = self.horizontalHeader()
        header.setSectionsClickable(True)
        header.sectionClicked.connect(self._on_header_clicked)
        header.setToolTip("💡 Clic : tri simple | Shift + Clic : tri cumulé (multi-colonnes) | Ctrl + Clic : réinitialiser")

    # ── Navigation clavier : override de moveCursor() ──────────────────────
    # Approche Qt correcte : on fournit la CIBLE à Qt (ligne visible suivante/
    # précédente), Qt gère lui-même la sélection et le scroll — aucun signal
    # parasite, aucune manipulation manuelle du selectionModel, 
    # et scan O(k) depuis la position courante (très rapide même sur 10 000 lignes).
    def moveCursor(self, cursor_action, modifiers):  # type: ignore[override]
        """
        Retourne l'index cible pour la navigation clavier en sautant
        automatiquement les lignes masquées par le filtre.

        Qt appelle cette méthode AVANT de mettre à jour la sélection,
        ce qui évite tout effet de bord sur le selectionModel.

        IMPORTANT : currentRow() peut renvoyer -1 si la sélection a été
        restaurée via Select|Rows sans setCurrentIndex → on remonte alors
        la première ligne sélectionnée visible au lieu de retourner à 0.
        """
        from PySide6.QtWidgets import QAbstractItemView as _AIV

        n = self.rowCount()
        if n == 0:
            return super().moveCursor(cursor_action, modifiers)

        col = max(self.currentColumn(), 0)
        CA = _AIV.CursorAction

        # currentRow() renvoie -1 quand le "current item" n'a pas été défini
        # explicitement (ex. : sélection restaurée après reload sans setCurrentIndex).
        # Dans ce cas, on cherche la première ligne sélectionnée visible.
        cur = self.currentRow()
        if cur < 0:
            sel_rows = self.selectionModel().selectedRows()
            if sel_rows:
                # Prendre la ligne sélectionnée la plus haute visible
                for idx in sorted(sel_rows, key=lambda i: i.row()):
                    r = idx.row()
                    if not self.isRowHidden(r):
                        cur = r
                        break
        if cur < 0:
            # Toujours -1 : rien de sélectionné → première ligne visible
            for r in range(n):
                if not self.isRowHidden(r):
                    return self.model().index(r, col)
            return super().moveCursor(cursor_action, modifiers)

        if cursor_action == CA.MoveUp:
            r = cur - 1
            while r >= 0:
                if not self.isRowHidden(r):
                    return self.model().index(r, col)
                r -= 1
            return self.model().index(cur, col)  # déjà au début → rester

        if cursor_action == CA.MoveDown:
            r = cur + 1
            while r < n:
                if not self.isRowHidden(r):
                    return self.model().index(r, col)
                r += 1
            return self.model().index(cur, col)  # déjà à la fin → rester

        if cursor_action in (CA.MoveHome, CA.MovePageUp):
            for r in range(n):
                if not self.isRowHidden(r):
                    return self.model().index(r, col)
            return self.model().index(cur, col)

        if cursor_action in (CA.MoveEnd, CA.MovePageDown):
            for r in range(n - 1, -1, -1):
                if not self.isRowHidden(r):
                    return self.model().index(r, col)
            return self.model().index(cur, col)

        return super().moveCursor(cursor_action, modifiers)

    def wheelEvent(self, event) -> None:
        """
        Bypass QAbstractItemView.wheelEvent() qui appelle scrollTo(currentIndex())
        après chaque défilement, ce qui ramène la vue à la ligne sélectionnée (snap-back).
        On appelle QAbstractScrollArea.wheelEvent() directement pour un scroll fluide.
        """
        from PySide6.QtWidgets import QAbstractScrollArea
        QAbstractScrollArea.wheelEvent(self, event)

    def currentChanged(self, current, previous) -> None:
        super().currentChanged(current, previous)
        # NE PAS appeler scrollTo ici : lors d'un double-clic, le scrollTo déclenché
        # par le 1er clic peut faire défiler la vue, si bien que le 2ème clic
        # atterrit sur une position différente → Qt ne reconnaît pas le double-clic.
        # Le scroll clavier est géré dans keyPressEvent.

    def keyPressEvent(self, event) -> None:
        super().keyPressEvent(event)
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QAbstractItemView
        if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown, Qt.Key.Key_Home, Qt.Key.Key_End):
            cur = self.currentIndex()
            if cur.isValid():
                self.scrollTo(cur, QAbstractItemView.ScrollHint.EnsureVisible)

    def set_raw_headers(self, headers: list[str]) -> None:
        self._raw_headers = list(headers)
        self.setHorizontalHeaderLabels(headers)

    def setSortingEnabled(self, enabled: bool) -> None:
        super().setSortingEnabled(False)
        if enabled and self._sort_criteria:
            self.apply_multi_sort()

    def _on_header_clicked(self, col: int) -> None:
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import Qt
        modifiers = QApplication.keyboardModifiers()
        is_shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        is_ctrl = bool(modifiers & Qt.KeyboardModifier.ControlModifier)

        if is_ctrl:
            self._sort_criteria = [(0, True)]
            self.apply_multi_sort()
            return

        if is_shift:
            # Shift + Clic : ajouter ou basculer ce critère
            found = False
            for i, (c, asc) in enumerate(self._sort_criteria):
                if c == col:
                    if asc:
                        self._sort_criteria[i] = (c, False)
                    else:
                        self._sort_criteria.pop(i)
                    found = True
                    break
            if not found:
                self._sort_criteria.append((col, True))
        else:
            # Clic simple : mono-colonne
            if len(self._sort_criteria) == 1 and self._sort_criteria[0][0] == col:
                curr_asc = self._sort_criteria[0][1]
                self._sort_criteria = [(col, not curr_asc)]
            else:
                self._sort_criteria = [(col, True)]

        self.apply_multi_sort()

    @staticmethod
    def _get_cell_sort_value(it: Optional[QTableWidgetItem]) -> tuple[int, Any]:
        if it is None:
            return (0, "")
        qd = it.data(Qt.ItemDataRole.UserRole + 1)
        if qd is not None and hasattr(qd, 'toPython'):
            try:
                return (1, qd.toPython())
            except Exception:
                pass
        if getattr(it, 'is_numeric', False):
            return (2, getattr(it, 'numeric_value', 0.0) or 0.0)
        if getattr(it, 'is_date', False) and getattr(it, 'date_value', None) is not None:
            return (1, it.date_value)
        txt = it.text().strip()
        if txt:
            clean = txt.replace(" ", "").replace("\xa0", "").replace(",", ".")
            try:
                return (2, float(clean))
            except ValueError:
                pass
            return (3, txt.lower())
        return (0, "")

    def apply_multi_sort(self) -> None:
        row_count = self.rowCount()
        col_count = self.columnCount()
        if row_count <= 1:
            self._update_header_labels()
            self.sortedChanged.emit()
            return

        selected_ids: set[Any] = set()
        for item in self.selectedItems():
            r = item.row()
            it0 = self.item(r, 0)
            if it0 is not None:
                fid = it0.data(Qt.ItemDataRole.UserRole)
                if fid is not None:
                    selected_ids.add(fid)

        rows_data = []
        for r in range(row_count):
            row_items = [self.takeItem(r, c) for c in range(col_count)]
            rows_data.append({
                'items': row_items,
                'hidden': self.isRowHidden(r),
            })

        if self._sort_criteria:
            for col, asc in reversed(self._sort_criteria):
                if 0 <= col < col_count:
                    rows_data.sort(
                        key=lambda row: self._get_cell_sort_value(row['items'][col]),
                        reverse=not asc
                    )

        self.setRowCount(0)
        for r, row_dict in enumerate(rows_data):
            self.insertRow(r)
            for c, it in enumerate(row_dict['items']):
                if it is not None:
                    self.setItem(r, c, it)
            if row_dict['hidden']:
                self.setRowHidden(r, True)

        if selected_ids:
            sel_model = self.selectionModel()
            from PySide6.QtCore import QItemSelectionModel
            last_selected_index = None
            for r in range(self.rowCount()):
                it0 = self.item(r, 0)
                if it0 and it0.data(Qt.ItemDataRole.UserRole) in selected_ids:
                    idx = self.model().index(r, 0)
                    sel_model.select(
                        idx,
                        QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
                    )
                    if last_selected_index is None:
                        last_selected_index = idx
            # Définir le current index pour que currentRow() soit cohérent avec la sélection
            if last_selected_index is not None:
                sel_model.setCurrentIndex(last_selected_index, QItemSelectionModel.SelectionFlag.NoUpdate)

        self._update_header_labels()
        self.sortedChanged.emit()

    def _update_header_labels(self) -> None:
        SUPERSCRIPTS = ["¹", "²", "³", "⁴", "⁵", "⁶", "⁷", "⁸", "⁹"]
        criteria_map = {}
        is_multi = len(self._sort_criteria) > 1
        for rank, (col, asc) in enumerate(self._sort_criteria):
            arrow = "▲" if asc else "▼"
            sup = SUPERSCRIPTS[rank] if (is_multi and rank < len(SUPERSCRIPTS)) else ""
            criteria_map[col] = f" {arrow}{sup}"

        for c in range(self.columnCount()):
            base_name = self._raw_headers[c] if c < len(self._raw_headers) else ""
            if not base_name:
                curr_it = self.horizontalHeaderItem(c)
                raw_txt = curr_it.text() if curr_it else f"Col {c}"
                base_name = raw_txt.split(" ▲")[0].split(" ▼")[0]
            suffix = criteria_map.get(c, "")
            header_item = self.horizontalHeaderItem(c)
            if header_item:
                header_item.setText(f"{base_name}{suffix}")
            else:
                self.setHorizontalHeaderItem(c, QTableWidgetItem(f"{base_name}{suffix}"))


SAGE_ACHAT_FIELDS = [
    ("journal",            "Code journal (défaut ACH)"),
    ("compte_fournisseur", "Compte fournisseur (général, défaut 401*)"),
    ("compte_tiers",       "Compte tiers / code auxiliaire fournisseur"),
    ("compte_achat",       "Compte achats HT (défaut 607*)"),
    ("compte_tva19",       "Compte TVA déductible 19%"),
    ("compte_tva13",       "Compte TVA déductible 13%"),
    ("compte_tva7",        "Compte TVA déductible 7%"),
    ("compte_timbre",      "Compte droit de timbre"),
]

class _Sage100ParamsDialog(QDialog):
    """Dialog de paramétrage des comptes comptables pour l'export Sage 100 (DME).
    Supporte les exports de vente et d'achat."""

    FIELDS_VENTE = [
        ("journal",        "Code journal (défaut VTE)"),
        ("compte_client",  "Compte client (général, défaut 411*)"),
        ("compte_tiers",   "Compte tiers / code auxiliaire client"),
        ("compte_vente",   "Compte ventes (HT)"),
        ("compte_tva19",   "Compte TVA collectée 19%"),
        ("compte_tva13",   "Compte TVA collectée 13%"),
        ("compte_tva7",    "Compte TVA collectée 7%"),
        ("compte_tva7_5",  "Compte TVA collectée 7.5%"),
        ("compte_tva15",   "Compte TVA collectée 15%"),
        ("compte_tva22_5", "Compte TVA collectée 22.5%"),
        ("compte_fodec",   "Compte FODEC"),
        ("compte_timbre",  "Compte timbre fiscal"),
    ]

    def __init__(self, parent, params: dict, title: str = "Paramètres export Sage 100 (DME)", fields: list | None = None):
        super().__init__(parent)
        self.setWindowTitle(f"⚙️  {title}")
        self.setMinimumWidth(440)
        self.result_params = None
        self.fields = fields or self.FIELDS_VENTE

        vl = QVBoxLayout(self)
        info = QLabel(
            "Configurez les comptes comptables pour l'exportation Sage 100 (DME).\n"
            "Ces paramètres sont mémorisés pour votre société."
        )
        info.setWordWrap(True)
        info.setStyleSheet(f"color:{COLORS['text_secondary']};font-size:9pt;")
        vl.addWidget(info)

        from PySide6.QtWidgets import QFormLayout
        form = QFormLayout()
        form.setSpacing(8)
        self._edits = {}
        for key, label in self.fields:
            ed = QLineEdit(str(params.get(key, "")))
            self._edits[key] = ed
            form.addRow(label + " :", ed)
        vl.addLayout(form)

        bar = QHBoxLayout()
        btn_ok = QPushButton("💾 Exporter")
        btn_ok.setStyleSheet(
            f"background:{COLORS['primary']};color:white;border-radius:6px;"
            "padding:7px 18px;font-weight:600;")
        btn_ok.clicked.connect(self._on_ok)
        btn_cancel = QPushButton("Annuler")
        btn_cancel.setStyleSheet("background:#E2E8F0;color:#1E293B;font-weight:600;padding:6px 16px;border-radius:4px;")
        btn_cancel.clicked.connect(self.reject)
        bar.addStretch()
        bar.addWidget(btn_cancel)
        bar.addWidget(btn_ok)
        vl.addLayout(bar)

    def _on_ok(self):
        self.result_params = {k: ed.text().strip() for k, ed in self._edits.items()}
        if not self.result_params.get("journal"):
            styled_warning(self, "Attention", "Le code journal est obligatoire.")
            return
        self.accept()



def _is_retenue_salaire(det) -> bool:
    """Retourne True si un RetenueDetail correspond à une retenue sur salaires (IRPP / CSS Paie),
    qui ne doit pas figurer dans le rapprochement TEJ des factures d'achat."""
    if det is None:
        return False
    if getattr(det, "contrat_location_id", None):
        return False
    num_c = str(getattr(det, "num_cert", "") or "").strip().upper()
    if num_c.startswith("PAIE-"):
        return True
    code = int(getattr(det, "code_retenue", 0) or 0)
    intit = str(getattr(det, "intitule_retenue", "") or "").strip().lower()
    if code in (1, 2, 3) and "loyer" not in intit:
        return True
    if any(k in intit for k in ("irpp salaire", "css salaire", "traitements, salaires")):
        return True
    return False


def _same_fournisseur_item(item_a: dict, item_b: dict) -> bool:
    """Détermine si une facture et un certificat TEJ appartiennent au même fournisseur."""
    def _clean(s):
        return "".join(ch for ch in str(s or "").upper() if ch.isalnum())

    tid_a = item_a.get("tiers_id")
    tid_b = item_b.get("tiers_id")
    if tid_a is not None and tid_b is not None and int(tid_a) == int(tid_b):
        return True

    id_a = _clean(item_a.get("identifiant"))
    id_b = _clean(item_b.get("identifiant"))
    if id_a and id_b:
        if id_a == id_b:
            return True
        if len(id_a) >= 7 and len(id_b) >= 7 and id_a[:8] == id_b[:8]:
            return True

    nom_a = _clean(item_a.get("tiers"))
    nom_b = _clean(item_b.get("tiers"))
    if nom_a and nom_b:
        if nom_a == nom_b:
            return True
        if len(nom_a) >= 4 and len(nom_b) >= 4 and (nom_a in nom_b or nom_b in nom_a):
            return True
    return False


def _parse_any_date(val) -> Optional[object]:
    """Parse une date (date, datetime, JJ/MM/AAAA ou AAAA-MM-JJ) en datetime.date."""
    from datetime import date as _date, datetime as _dt
    if val is None:
        return None
    if isinstance(val, _dt):
        return val.date()
    if isinstance(val, _date):
        return val
    s = str(val).strip()[:10]
    if not s:
        return None
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return _dt.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def _is_date_retenue_posterieure(fact_date_val, cert_date_val) -> bool:
    """Retourne True si la date de la retenue est postérieure ou égale à la date de la facture
    (ou si l'une des deux dates est absente)."""
    df = _parse_any_date(fact_date_val)
    dc = _parse_any_date(cert_date_val)
    if df is None or dc is None:
        return True
    return dc >= df  # type: ignore[operator]


def _match_score_facture_cert(fact_item: dict, cert_item: dict) -> tuple[int, str]:
    """Calcule la pertinence de correspondance entre une facture et un certificat TEJ.
    Règles strictes :
      1. Même fournisseur obligatoire.
      2. Date de la retenue >= Date de la facture.
    """
    if not _same_fournisseur_item(fact_item, cert_item):
        return (0, "")
    if not _is_date_retenue_posterieure(fact_item.get("date"), cert_item.get("date")):
        return (0, "")

    def _clean_num(s) -> str:
        raw = str(s or "").strip().upper()
        if raw.startswith("TEJ:"):
            raw = raw[4:].strip()
        return "".join(ch for ch in raw if ch.isalnum())

    f_num = _clean_num(fact_item.get("numero"))
    c_num = _clean_num(cert_item.get("num_cert") or cert_item.get("numero"))
    def _is_bare_year(s: str) -> bool:
        return len(s) == 4 and s.isdigit() and s.startswith(("19", "20"))
    num_match = False
    if f_num and c_num and not _is_bare_year(f_num) and not _is_bare_year(c_num):
        f_core = f_num.lstrip("0") or f_num
        c_core = c_num.lstrip("0") or c_num
        if f_num == c_num or (len(f_core) >= 3 and f_core == c_core):
            num_match = True
        elif len(f_num) >= 4 and len(c_num) >= 4 and (f_num.endswith(c_num) or c_num.endswith(f_num)):
            num_match = True

    f_ttc = float(fact_item.get("total_ttc", 0.0) or 0.0)
    c_base = float(cert_item.get("base_tej", 0.0) or 0.0)
    diff = abs(f_ttc - c_base) if (f_ttc > 0 and c_base > 0) else 999999.0
    amt_exact = f_ttc > 0 and c_base > 0 and (diff <= 0.05 or abs((c_base - f_ttc) + 1.0) <= 0.05)
    amt_close = f_ttc > 0 and c_base > 0 and diff <= max(1.0, f_ttc * 0.01)

    if num_match and amt_exact:
        return (5, "✅ N° + Montant exact")
    if num_match:
        return (4, "✅ N° chez le déclarant")
    if amt_exact:
        return (3, "💰 Montant exact")
    if amt_close:
        return (2, "≈ Montant proche")
    return (1, "🏭 Même fournisseur")


class _SelectCertificatDialog(QDialog):
    """Dialogue de sélection d'un certificat TEJ pour liaison manuelle (par N° chez le déclarant, montant ou fournisseur)."""
    def __init__(self, parent, unlinked_certs: list, facture_item: dict):
        super().__init__(parent)
        f_num = facture_item.get("numero") or ""
        self.setWindowTitle(
            f"🔗 Choisir un certificat TEJ pour : {facture_item.get('tiers')} — N° {f_num} ({float(facture_item.get('total_ttc', 0) or 0):.3f} DT)"
        )
        self.resize(880, 450)
        self.selected_cert: Optional[dict] = None
        self.unlinked_certs = unlinked_certs
        self._facture_item = facture_item

        vl = QVBoxLayout(self)
        vl.addWidget(
            QLabel(
                f"Retenues correspondantes pour <b>{facture_item.get('tiers') or 'Fournisseur'}</b> "
                f"(N° <b>{f_num or '—'}</b> · Montant <b>{float(facture_item.get('total_ttc', 0) or 0):.3f} DT</b>) — "
                "triées par N° chez le déclarant, montant et fournisseur :"
            )
        )

        self._search = QLineEdit()
        self._search.setPlaceholderText("🔍 Rechercher dans tous les certificats (N° chez le déclarant, bénéficiaire, montant)…")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._populate)
        vl.addWidget(self._search)

        self._table = QTableWidget(0, 6)
        self._table.setHorizontalHeaderLabels(["Correspondance", "N° chez le déclarant", "Date", "Bénéficiaire", "Base TEJ (DT)", "Retenue (DT)"])
        self._table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self._table.setColumnWidth(0, 165)
        self._table.setColumnWidth(1, 140)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.doubleClicked.connect(self._on_accept)
        vl.addWidget(self._table)

        bb = QHBoxLayout()
        btn_ok = QPushButton("Associer")
        btn_ok.setStyleSheet("background:#0284c7;color:white;font-weight:600;padding:6px 16px;border-radius:4px;")
        btn_ok.clicked.connect(self._on_accept)
        btn_cancel = QPushButton("Annuler")
        btn_cancel.setStyleSheet("background:#E2E8F0;color:#1E293B;font-weight:600;padding:6px 16px;border-radius:4px;")
        btn_cancel.clicked.connect(self.reject)
        bb.addStretch()
        bb.addWidget(btn_ok)
        bb.addWidget(btn_cancel)
        vl.addLayout(bb)

        self._filtered: list = []
        self._populate()

    def _populate(self):
        q = self._search.text().strip().lower()
        scored: list[tuple[int, float, str, dict]] = []
        f_ttc = float(self._facture_item.get("total_ttc", 0.0) or 0.0)
        for c in self.unlinked_certs:
            score, reason = _match_score_facture_cert(self._facture_item, c)
            if score == 0:
                continue
            if q:
                txt = f"{c.get('num_cert','')} {c.get('numero','')} {c.get('tiers','')} {c.get('identifiant','')} {c.get('base_tej',0)} {c.get('montant_rs',0)}".lower()
                if q not in txt:
                    continue
            diff = abs(f_ttc - float(c.get("base_tej", 0.0) or 0.0))
            scored.append((score, diff, reason, c))

        scored.sort(key=lambda t: (-t[0], t[1]))
        self._filtered = [t[3] for t in scored]
        self._table.setRowCount(len(scored))
        for r, (score, _diff, reason, c) in enumerate(scored):
            vals = [
                reason or "Recherche libre",
                str(c.get("num_cert") or c.get("numero") or ""),
                str(c.get("date", "")),
                str(c.get("tiers", "")),
                f"{float(c.get('base_tej', 0) or 0):.3f}",
                f"{float(c.get('montant_rs', 0) or 0):.3f}",
            ]
            for ci, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if score >= 2:
                    it.setBackground(QColor("#064E3B" if COLORS['bg'] == "#020617" else "#ECFDF5"))
                    it.setForeground(QColor(COLORS['text_primary']))
                self._table.setItem(r, ci, it)
        if scored:
            self._table.selectRow(0)

    def _on_accept(self):
        row = self._table.currentRow()
        if 0 <= row < len(self._filtered):
            self.selected_cert = self._filtered[row]
            self.accept()


class _SelectFactureDialog(QDialog):
    """Dialogue de sélection d'une facture d'achat pour liaison manuelle (par N° chez le déclarant, montant ou fournisseur)."""
    def __init__(self, parent, unlinked_factures: list, cert_item: dict):
        super().__init__(parent)
        c_num = cert_item.get("num_cert") or cert_item.get("numero") or ""
        self.setWindowTitle(
            f"🔗 Choisir une facture pour le certificat : {cert_item.get('tiers')} — N° {c_num} ({float(cert_item.get('base_tej', 0) or 0):.3f} DT)"
        )
        self.resize(880, 450)
        self.selected_facture: Optional[dict] = None
        self.unlinked_factures = unlinked_factures
        self._cert_item = cert_item

        vl = QVBoxLayout(self)
        vl.addWidget(
            QLabel(
                f"Factures correspondantes pour <b>{cert_item.get('tiers') or 'Bénéficiaire'}</b> "
                f"(N° déclarant <b>{c_num or '—'}</b> · Base <b>{float(cert_item.get('base_tej', 0) or 0):.3f} DT</b>) — "
                "triées par N° facture, montant et fournisseur :"
            )
        )

        self._search = QLineEdit()
        self._search.setPlaceholderText("🔍 Rechercher dans toutes les factures (N° facture, fournisseur, montant)…")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._populate)
        vl.addWidget(self._search)

        self._table = QTableWidget(0, 6)
        self._table.setHorizontalHeaderLabels(["Correspondance", "N° Facture", "Date", "Fournisseur", "Total TTC (DT)", "Statut"])
        self._table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self._table.setColumnWidth(0, 165)
        self._table.setColumnWidth(1, 135)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.doubleClicked.connect(self._on_accept)
        vl.addWidget(self._table)

        bb = QHBoxLayout()
        btn_ok = QPushButton("Associer")
        btn_ok.setStyleSheet("background:#0284c7;color:white;font-weight:600;padding:6px 16px;border-radius:4px;")
        btn_ok.clicked.connect(self._on_accept)
        btn_cancel = QPushButton("Annuler")
        btn_cancel.setStyleSheet("background:#E2E8F0;color:#1E293B;font-weight:600;padding:6px 16px;border-radius:4px;")
        btn_cancel.clicked.connect(self.reject)
        bb.addStretch()
        bb.addWidget(btn_ok)
        bb.addWidget(btn_cancel)
        vl.addLayout(bb)

        self._filtered: list = []
        self._populate()

    def _populate(self):
        q = self._search.text().strip().lower()
        scored: list[tuple[int, float, str, dict]] = []
        c_base = float(self._cert_item.get("base_tej", 0.0) or 0.0)
        for f in self.unlinked_factures:
            score, reason = _match_score_facture_cert(f, self._cert_item)
            if score == 0:
                continue
            if q:
                txt = f"{f.get('numero','')} {f.get('tiers','')} {f.get('identifiant','')} {f.get('total_ttc',0)}".lower()
                if q not in txt:
                    continue
            diff = abs(float(f.get("total_ttc", 0.0) or 0.0) - c_base)
            scored.append((score, diff, reason, f))

        scored.sort(key=lambda t: (-t[0], t[1]))
        self._filtered = [t[3] for t in scored]
        self._table.setRowCount(len(scored))
        for r, (score, _diff, reason, f) in enumerate(scored):
            vals = [
                reason or "Recherche libre",
                str(f.get("numero", "")),
                str(f.get("date", "")),
                str(f.get("tiers", "")),
                f"{float(f.get('total_ttc', 0) or 0):.3f}",
                str(f.get("statut", "")),
            ]
            for ci, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if score >= 2:
                    it.setBackground(QColor("#064E3B" if COLORS['bg'] == "#020617" else "#ECFDF5"))
                    it.setForeground(QColor(COLORS['text_primary']))
                self._table.setItem(r, ci, it)
        if scored:
            self._table.selectRow(0)

    def _on_accept(self):
        row = self._table.currentRow()
        if 0 <= row < len(self._filtered):
            self.selected_facture = self._filtered[row]
            self.accept()


class _RapprochementTejDialog(QDialog):
    """Dialogue de rapprochement des factures d'achat >= 1000 DT TTC
    avec les certificats de retenue à la source TEJ de la période.
    """

    COLS = [
        ("Statut",            170, Qt.AlignmentFlag.AlignCenter),
        ("Date",              85,  Qt.AlignmentFlag.AlignCenter),
        ("N° Facture / N° TEJ", 130, Qt.AlignmentFlag.AlignLeft),
        ("Tiers (Fournisseur/Bénéficiaire)", 200, Qt.AlignmentFlag.AlignLeft),
        ("Matricule / CIN",   130, Qt.AlignmentFlag.AlignCenter),
        ("Total TTC (Achat)", 110, Qt.AlignmentFlag.AlignRight),
        ("Base TEJ",          100, Qt.AlignmentFlag.AlignRight),
        ("Écart Base",        90,  Qt.AlignmentFlag.AlignRight),
        ("Code RS",           70,  Qt.AlignmentFlag.AlignCenter),
        ("Taux RS",           70,  Qt.AlignmentFlag.AlignRight),
        ("Retenue TEJ",       100, Qt.AlignmentFlag.AlignRight),
    ]

    @staticmethod
    def _safe_tiers(f):
        """
        Accès défensif à f.tiers_fournisseur : retourne None si la relation
        n'est pas chargée ou si l'objet est détaché (évite DetachedInstanceError).
        """
        try:
            return getattr(f, 'tiers_fournisseur', None)
        except Exception:
            return None

    @staticmethod
    def _safe_societe_nom(decl):
        try:
            soc = getattr(decl, 'societe', None)
            if soc:
                return getattr(soc, 'raison_sociale', 'N/A') or "N/A"
        except Exception:
            pass
        return "N/A"

    def __init__(self, parent, decl, factures_achats, retenue_details, societe_nom: str = "",
                 db_session_factory=None):
        super().__init__(parent)
        self.setWindowTitle(
            f"🔍 Rapprochement Achats ≥ 1000 DT ↔ Certificats TEJ — {decl.mois:02d}/{decl.annee}"
        )
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.resize(1140, 680)
        self.decl = decl
        self.societe_nom = societe_nom or self._safe_societe_nom(decl)
        self.factures_achats = factures_achats
        # Exclure les retenues sur salaires (IRPP / CSS Paie) du rapprochement TEJ achats
        self.retenue_details = [d for d in (retenue_details or []) if not _is_retenue_salaire(d)]
        self._db_session_factory = db_session_factory  # callback() -> contextmanager session
        self._all_items = []
        self._displayed_items = []
        self._rapprochement_modifie = False
        self._compute_rapprochement()
        self._build_ui()
        self._populate_table()

    def _compute_rapprochement(self):
        """Rapprochement automatique multi-passes haute précision :
          Passe 0 : Liaisons déjà persistées en base (facture.retenue_detail_id / detail.facture_achat_id)
          Passe 1 : N° Facture ↔ N° Certificat (exact, sans zéros en tête, ou partiel) avec priorité même fournisseur
          Passe 2 : Même fournisseur + Montant TTC exact (±0.050 D ou hors timbre 1.000 D)
          Passe 3 : Rapprochement groupé automatique (N factures du même fournisseur ↔ 1 certificat TEJ)
        """
        from itertools import combinations
        import re as _re

        def clean(s):
            if not s:
                return ""
            return "".join(c for c in str(s).upper() if c.isalnum())

        def num_core(s):
            """Extrait la partie numérique sans zéros en tête (ex. 'FA-00452' -> '452')."""
            c = clean(s)
            if not c:
                return ""
            stripped = c.lstrip("0")
            return stripped or "0"

        def digits_core(s):
            """Extrait uniquement les chiffres sans zéros en tête."""
            d = "".join(ch for ch in str(s or "") if ch.isdigit()).lstrip("0")
            return d

        def _match_tiers(f_info: dict, d_info: dict) -> bool:
            if f_info["tiers_id"] is not None and d_info["tiers_id"] is not None:
                if int(f_info["tiers_id"]) == int(d_info["tiers_id"]):
                    return True
            if f_info["fid"] and d_info["fid"]:
                if f_info["fid"] == d_info["fid"]:
                    return True
                if len(f_info["fid"]) >= 7 and len(d_info["fid"]) >= 7 and f_info["fid"][:8] == d_info["fid"][:8]:
                    return True
            if f_info["cin"] and d_info["cin"] and f_info["cin"] == d_info["cin"]:
                return True
            fn, dn = f_info["nom"], d_info["nom"]
            if fn and dn:
                generic_prefixes = {"STE", "STEG", "SOCIETE", "SARL", "SUARL", "ETS", "SA"}
                if fn == dn:
                    return True
                if (len(fn) >= 4 and len(dn) >= 4
                        and (fn in dn or dn in fn)
                        and fn not in generic_prefixes
                        and dn not in generic_prefixes):
                    return True
            return False

        def _date_gap_days(f_obj, d_obj) -> int:
            try:
                f_dt = getattr(f_obj, "date_facture", None)
                d_str = getattr(d_obj, "date_paiement", None) or getattr(d_obj, "date_creation", None) or ""
                if not f_dt or not d_str:
                    return 30
                f_d = f_dt.date() if hasattr(f_dt, "date") else f_dt
                m = _re.search(r"(\d{4})-(\d{2})-(\d{2})", str(d_str))
                if m:
                    from datetime import date as _date
                    d_d = _date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                    return abs((d_d - f_d).days)
                m2 = _re.search(r"(\d{2})/(\d{2})/(\d{4})", str(d_str))
                if m2:
                    from datetime import date as _date
                    d_d = _date(int(m2.group(3)), int(m2.group(2)), int(m2.group(1)))
                    return abs((d_d - f_d).days)
            except Exception:
                pass
            return 30

        self._all_items = []
        self._unlinked_small_factures: list[dict] = []
        factures_candidates = [f for f in self.factures_achats if float(f.total_ttc or 0) > 0.0]

        # Pré-calcul des métadonnées factures et certificats (y compris < 1000 DT si retenue existante)
        f_infos: list[dict] = []
        for f in factures_candidates:
            f_nom = (f.fournisseur or "").strip()
            f_ttc = float(f.total_ttc or 0)
            tiers = self._safe_tiers(f)
            f_id = getattr(tiers, 'identifiant_fiscal', None) or "" if tiers is not None else ""
            f_cin = getattr(tiers, 'cin', None) or "" if tiers is not None else ""
            f_infos.append({
                "obj": f,
                "f_nom": f_nom,
                "f_id": f_id,
                "f_cin": f_cin,
                "f_ttc": f_ttc,
                "tiers_id": getattr(f, "fournisseur_tiers_id", None),
                "fid": clean(f_id),
                "cin": clean(f_cin),
                "nom": clean(f_nom),
                "num": clean(f.facture_numero),
                "num_core": num_core(f.facture_numero),
                "digits": digits_core(f.facture_numero),
            })

        d_infos: list[dict] = []
        d_by_id: dict[int, dict] = {}
        for d in self.retenue_details:
            num_raw = getattr(d, "num_cert", None) or ""
            di = {
                "obj": d,
                "tiers_id": getattr(d, "tiers_id", None),
                "fid": clean(getattr(d, "identifiant_fiscal_beneficiaire", None) or ""),
                "cin": clean(getattr(d, "cin_beneficiaire", None) or ""),
                "nom": clean(getattr(d, "nom_beneficiaire", None) or ""),
                "num": clean(num_raw),
                "num_core": num_core(num_raw),
                "digits": digits_core(num_raw),
                "base": float(d.base_retenue or 0),
            }
            d_infos.append(di)
            d_by_id[d.id] = di

        # Résultats d'appariement : fact_idx -> (det_obj, mode_label, ratio_part)
        matched_f: dict[int, tuple[Any, str, float]] = {}
        used_detail_ids: set[int] = set()

        # ── PASSE 0 : Liaisons déjà persistées en base (autorise N factures sur 1 certificat) ──
        for idx, fi in enumerate(f_infos):
            f = fi["obj"]
            f_rd_id = getattr(f, "retenue_detail_id", None)
            if f_rd_id and f_rd_id in d_by_id:
                matched_f[idx] = (d_by_id[f_rd_id]["obj"], "db", 1.0)
                used_detail_ids.add(f_rd_id)
                continue
            for di in d_infos:
                if getattr(di["obj"], "facture_achat_id", None) == f.id:
                    matched_f[idx] = (di["obj"], "db", 1.0)
                    used_detail_ids.add(di["obj"].id)
                    break

        # Ajuster quote-part si plusieurs factures partagent le même certificat persisté en base
        by_det_db: dict[int, list[int]] = {}
        for idx, (d_obj, mode, _r) in matched_f.items():
            by_det_db.setdefault(d_obj.id, []).append(idx)
        for det_id, idxs in by_det_db.items():
            if len(idxs) > 1:
                tot_g = sum(f_infos[i]["f_ttc"] for i in idxs)
                for i in idxs:
                    ratio = (f_infos[i]["f_ttc"] / tot_g) if tot_g > 0 else (1.0 / len(idxs))
                    matched_f[i] = (matched_f[i][0], f"groupe_db:{len(idxs)}", ratio)

        # ── PASSE 1 : Correspondance N° Facture ↔ N° Certificat (tri global par score) ──
        p1_pairs = []
        for idx, fi in enumerate(f_infos):
            if idx in matched_f or not fi["num"]:
                continue
            for di in d_infos:
                d = di["obj"]
                if d.id in used_detail_ids or not di["num"]:
                    continue
                tiers_ok = _match_tiers(fi, di)
                if not tiers_ok:
                    continue
                d_dt = getattr(d, "date_paiement", None) or getattr(d, "date_creation", None)
                if not _is_date_retenue_posterieure(fi["obj"].date_facture, d_dt):
                    continue
                is_yr_f = len(fi["num"]) == 4 and fi["num"].isdigit() and fi["num"].startswith(("19", "20"))
                is_yr_d = len(di["num"]) == 4 and di["num"].isdigit() and di["num"].startswith(("19", "20"))
                if is_yr_f or is_yr_d:
                    continue
                exact_num = (fi["num"] == di["num"]) or (
                    bool(fi["num_core"]) and fi["num_core"] == di["num_core"] and len(fi["num_core"]) >= 3
                )
                digits_eq = (
                    not exact_num
                    and len(fi["digits"]) >= 3 and fi["digits"] == di["digits"]
                )
                partial_num = (
                    not exact_num and not digits_eq
                    and len(fi["num"]) >= 4 and len(di["num"]) >= 4
                    and (fi["num"].endswith(di["num"]) or di["num"].endswith(fi["num"]))
                )
                if not (exact_num or digits_eq or partial_num):
                    continue

                diff = round(di["base"] - fi["f_ttc"], 3)
                dist = min(abs(diff), abs(diff + 1.0))
                if partial_num and dist > max(5.0, fi["f_ttc"] * 0.05):
                    continue

                if exact_num:
                    prio = 0
                elif digits_eq:
                    prio = 1
                else:
                    prio = 2
                p1_pairs.append((prio, dist, _date_gap_days(fi["obj"], d), idx, d))

        p1_pairs.sort(key=lambda x: (x[0], x[1], x[2]))
        for _prio, _dist, _gap, idx, d in p1_pairs:
            if idx in matched_f or d.id in used_detail_ids:
                continue
            matched_f[idx] = (d, "num", 1.0)
            used_detail_ids.add(d.id)

        # ── PASSE 2 : Même fournisseur + Montant TTC exact (±0.050 D ou hors timbre 1 DT) ──
        p2_pairs = []
        for idx, fi in enumerate(f_infos):
            if idx in matched_f:
                continue
            for di in d_infos:
                d = di["obj"]
                if d.id in used_detail_ids:
                    continue
                if not _match_tiers(fi, di):
                    continue
                d_dt = getattr(d, "date_paiement", None) or getattr(d, "date_creation", None)
                if not _is_date_retenue_posterieure(fi["obj"].date_facture, d_dt):
                    continue
                diff = round(di["base"] - fi["f_ttc"], 3)
                dist = min(abs(diff), abs(diff + 1.0))
                if dist <= 0.050:
                    p2_pairs.append((dist, _date_gap_days(fi["obj"], d), idx, d))

        p2_pairs.sort(key=lambda x: (x[0], x[1]))
        for _dist, _gap, idx, d in p2_pairs:
            if idx in matched_f or d.id in used_detail_ids:
                continue
            matched_f[idx] = (d, "montant", 1.0)
            used_detail_ids.add(d.id)

        # ── PASSE 3 : Groupement automatique N factures du même fournisseur ↔ 1 certificat ──
        for di in d_infos:
            d = di["obj"]
            if d.id in used_detail_ids or di["base"] <= 0.0:
                continue
            d_dt = getattr(d, "date_paiement", None) or getattr(d, "date_creation", None)
            unmatched_same = [
                idx for idx, fi in enumerate(f_infos)
                if idx not in matched_f
                and _match_tiers(fi, di)
                and _is_date_retenue_posterieure(fi["obj"].date_facture, d_dt)
                and fi["f_ttc"] < di["base"] + 1.0
            ]
            if len(unmatched_same) < 2:
                continue
            # Limiter la combinatoire à 8 factures max par fournisseur pour rester instantané
            pool = unmatched_same[:8]
            found_combo = None
            for k in range(2, min(5, len(pool) + 1)):
                hits = []
                for comb in combinations(pool, k):
                    s_ttc = round(sum(f_infos[i]["f_ttc"] for i in comb), 3)
                    diff_g = round(di["base"] - s_ttc, 3)
                    if (abs(diff_g) <= 0.050
                            or abs(diff_g + 1.0) <= 0.050
                            or abs(diff_g + k * 1.0) <= 0.050):
                        hits.append(comb)
                if len(hits) == 1:
                    found_combo = hits[0]
                    break
            if found_combo is not None:
                tot_g = round(sum(f_infos[i]["f_ttc"] for i in found_combo), 3)
                for i in found_combo:
                    ratio = (f_infos[i]["f_ttc"] / tot_g) if tot_g > 0 else (1.0 / len(found_combo))
                    matched_f[i] = (d, f"groupe_auto:{len(found_combo)}", ratio)
                used_detail_ids.add(d.id)

        # ── Construction des lignes factures ──
        for idx, fi in enumerate(f_infos):
            f = fi["obj"]
            f_nom = fi["f_nom"]
            f_id = fi["f_id"]
            f_ttc = fi["f_ttc"]
            f_tiers_id = fi["tiers_id"]
            is_prev = (getattr(f, 'declaration_id', None) != self.decl.id)

            if idx in matched_f:
                best_det, mode, ratio = matched_f[idx]
                base_part = round(float(best_det.base_retenue or 0) * ratio, 3)
                rs_part = round(float(best_det.montant_retenue or 0) * ratio, 3)
                diff = round(base_part - f_ttc, 3)

                is_validated_db = (mode == "db" or mode.startswith("groupe_db:")) and bool(getattr(f, "is_rapproche_tej", False))

                if is_validated_db:
                    statut_key = "valide"
                    if abs(diff) <= 0.050:
                        statut = "🔒 Validé"
                    elif abs(diff + 1.0) <= 0.050:
                        statut = "🔒 Validé (Hors timbre)"
                    else:
                        statut = f"🔒 Validé (Écart {diff:+.3f} D)"
                elif mode.startswith("groupe_"):
                    n_g = mode.split(":", 1)[1]
                    if abs(diff) <= 0.050:
                        statut = f"⚡ Auto — Groupé ({n_g} fact.)"
                        statut_key = "conforme"
                    elif abs(diff + 1.0) <= 0.050:
                        statut = f"⚡ Auto — Groupé hors timbre ({n_g} fact.)"
                        statut_key = "conforme"
                    else:
                        statut = f"⚠️ Auto — Écart groupé ({diff:+.3f} D)"
                        statut_key = "ecart"
                elif abs(diff) <= 0.050:
                    statut = "⚡ Auto — Tiers+Montant" if mode == "montant" else "⚡ Auto — Conforme"
                    statut_key = "conforme"
                elif abs(diff + 1.0) <= 0.050:
                    statut = "⚡ Auto — Hors timbre 1 DT"
                    statut_key = "conforme"
                else:
                    statut = f"⚠️ Auto — Écart base ({diff:+.3f} D)"
                    statut_key = "ecart"

                num_display = f.facture_numero or f"FA{f.ordre or ''}"
                cert_num = getattr(best_det, 'num_cert', None) or ""
                if cert_num and clean(cert_num) != clean(f.facture_numero):
                    num_display = f"{num_display} (TEJ: {cert_num})"

                self._all_items.append({
                    "type": "facture",
                    "statut": statut,
                    "statut_key": statut_key,
                    "is_validated_db": is_validated_db,
                    "facture_id": f.id,
                    "retenue_detail_id": best_det.id,
                    "date": f.date_facture.strftime("%d/%m/%Y") if f.date_facture else "",
                    "numero": num_display,
                    "num_cert": cert_num,
                    "tiers_id": f_tiers_id,
                    "tiers": f_nom,
                    "identifiant": f_id or getattr(best_det, 'identifiant_fiscal_beneficiaire', '') or getattr(best_det, 'cin_beneficiaire', '') or "",
                    "total_ttc": f_ttc,
                    "base_tej": base_part,
                    "ecart": diff,
                    "code_rs": str(best_det.code_retenue or ""),
                    "taux_rs": float(best_det.taux_retenue or 0),
                    "montant_rs": rs_part,
                    "is_previous_month": is_prev,
                })
            else:
                # ── Accès défensif au tiers pour vérifier l'assujettissement RS ──
                tiers_ex = self._safe_tiers(f)
                is_exempte = (
                    tiers_ex is not None
                    and getattr(tiers_ex, 'rs_applicable', None) is False
                )
                statut = "ℹ️ Non assujetti RS" if is_exempte else "❌ Certificat manquant"
                statut_key = "non_assujetti" if is_exempte else "manquant"
                item_unlinked = {
                    "type": "facture",
                    "statut": statut,
                    "statut_key": statut_key,
                    "facture_id": f.id,
                    "retenue_detail_id": None,
                    "date": f.date_facture.strftime("%d/%m/%Y") if f.date_facture else "",
                    "numero": f.facture_numero or f"FA{f.ordre or ''}",
                    "num_cert": "",
                    "tiers_id": f_tiers_id,
                    "tiers": f_nom,
                    "identifiant": f_id,
                    "total_ttc": f_ttc,
                    "base_tej": 0.0,
                    "ecart": -f_ttc,
                    "code_rs": "-",
                    "taux_rs": 0.0,
                    "montant_rs": 0.0,
                    "is_previous_month": is_prev,
                }
                if f_ttc >= 1000.0:
                    self._all_items.append(item_unlinked)
                else:
                    # Facture < 1000 DT non rapprochée : ne pas polluer "Certificat manquant",
                    # mais conserver pour la liaison manuelle depuis un certificat TEJ
                    self._unlinked_small_factures.append(item_unlinked)

        # Certificats TEJ non rapprochés (loyer, honoraires, etc.)
        for d in self.retenue_details:
            if d.id not in used_detail_ids:
                d_num = d.num_cert or d.ref_tej or "-"
                d_date = getattr(d, 'date_paiement', None) or getattr(d, 'date_creation', None) or ""
                self._all_items.append({
                    "type": "certificat",
                    "statut": "📜 Sans facture d'achat",
                    "statut_key": "sans_facture",
                    "date": d_date,
                    "numero": f"TEJ: {d_num}",
                    "num_cert": d.num_cert or "",
                    "retenue_detail_id": d.id,
                    "tiers_id": getattr(d, "tiers_id", None),
                    "tiers": d.nom_beneficiaire or "",
                    "identifiant": d.identifiant_fiscal_beneficiaire or d.cin_beneficiaire or "",
                    "total_ttc": 0.0,
                    "base_tej": float(d.base_retenue or 0),
                    "ecart": float(d.base_retenue or 0),
                    "code_rs": str(d.code_retenue or ""),
                    "taux_rs": float(d.taux_retenue or 0),
                    "montant_rs": float(d.montant_retenue or 0),
                    "is_previous_month": (getattr(d, 'declaration_id', None) != self.decl.id),
                })

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)
        vl.setSpacing(12)

        # ── Entête & Cartes Statistiques ─────────────────────────────────────
        cards_layout = QHBoxLayout()
        cards_layout.setSpacing(10)

        n_achats = len([x for x in self._all_items if x['type'] == 'facture'])
        tot_achats = sum(x['total_ttc'] for x in self._all_items if x['type'] == 'facture')
        n_valides = len([x for x in self._all_items if x['statut_key'] == 'valide'])
        n_auto = len([x for x in self._all_items if x['statut_key'] in ('conforme', 'ecart')])
        n_conformes = n_valides + n_auto
        n_manquants = len([x for x in self._all_items if x['statut_key'] == 'manquant'])
        tot_manquants = sum(x['total_ttc'] for x in self._all_items if x['statut_key'] == 'manquant')
        tot_retenues = sum(x['montant_rs'] for x in self._all_items)

        def make_card(title, value, subtext, bg_color, text_color):
            frame = QFrame()
            frame.setStyleSheet(
                f"background:{bg_color};border-radius:8px;padding:10px;border:1px solid {COLORS['border']};"
            )
            fl = QVBoxLayout(frame)
            fl.setContentsMargins(8, 6, 8, 6)
            fl.setSpacing(2)
            lbl_t = QLabel(title)
            lbl_t.setStyleSheet(f"font-size:9pt;font-weight:600;color:{COLORS['text_secondary']};background:transparent;border:none;")
            lbl_v = QLabel(value)
            lbl_v.setStyleSheet(f"font-size:14pt;font-weight:bold;color:{text_color};background:transparent;border:none;")
            lbl_s = QLabel(subtext)
            lbl_s.setStyleSheet(f"font-size:8pt;color:{COLORS['text_muted']};background:transparent;border:none;")
            fl.addWidget(lbl_t)
            fl.addWidget(lbl_v)
            fl.addWidget(lbl_s)
            return frame, lbl_v, lbl_s

        f1, self._card_achats_v, self._card_achats_s = make_card(
            "📋 Factures ≥ 1000 DT",
            f"{n_achats}",
            f"Total : {tot_achats:,.3f} D TTC",
            COLORS['surface_alt'], COLORS['text_primary']
        )
        cards_layout.addWidget(f1)

        f2, self._card_conf_v, self._card_conf_s = make_card(
            "✅ Certificats Rapprochés",
            f"{n_conformes}",
            f"🔒 {n_valides} validé(s) · ⚡ {n_auto} auto à valider",
            COLORS['success_light'], COLORS['success']
        )
        cards_layout.addWidget(f2)

        f3, self._card_manq_v, self._card_manq_s = make_card(
            "❌ Certificats Manquants",
            f"{n_manquants}",
            f"Montant : {tot_manquants:,.3f} D TTC",
            COLORS['error_light'] if n_manquants > 0 else COLORS['surface_alt'],
            COLORS['error'] if n_manquants > 0 else COLORS['text_secondary']
        )
        cards_layout.addWidget(f3)

        f4, self._card_tot_v, self._card_tot_s = make_card(
            "💰 Total Retenues TEJ",
            f"{tot_retenues:,.3f} D",
            f"{len(self.retenue_details)} certificats",
            COLORS['info_light'], COLORS['info']
        )
        cards_layout.addWidget(f4)
        vl.addLayout(cards_layout)

        # ── Barre de filtres ──────────────────────────────────────────────────
        filter_bar = QHBoxLayout()
        filter_bar.addWidget(QLabel("Filtrer :"))
        self._combo_filter = QComboBox()
        self._combo_filter.addItems([
            "Tous les éléments",
            "❌ Certificats manquants uniquement",
            "⚡ Rapprochements auto (à valider)",
            "🔒 Déjà validés (sessions précédentes)",
            "✅ Tous les rapprochés (Validés + Auto)",
            "📜 Certificats TEJ sans facture",
        ])
        self._combo_filter.currentIndexChanged.connect(self._populate_table)
        filter_bar.addWidget(self._combo_filter)

        filter_bar.addSpacing(12)
        filter_bar.addWidget(QLabel("Période :"))
        self._combo_periode = QComboBox()
        self._combo_periode.addItems([
            "Toutes les périodes",
            "Période courante uniquement",
            "Mois précédents uniquement",
        ])
        self._combo_periode.currentIndexChanged.connect(self._populate_table)
        filter_bar.addWidget(self._combo_periode)

        filter_bar.addSpacing(12)
        filter_bar.addWidget(QLabel("Recherche :"))
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Fournisseur, N° Facture, Matricule...")
        self._search_edit.textChanged.connect(self._populate_table)
        filter_bar.addWidget(self._search_edit)

        filter_bar.addStretch()
        btn_excel = QPushButton("📊 Exporter en Excel")
        btn_excel.setStyleSheet(
            f"background:{COLORS.get('warning', '#f59e0b')};color:white;font-weight:600;"
            "padding:6px 14px;border-radius:6px;"
        )
        btn_excel.clicked.connect(self._export_excel)
        filter_bar.addWidget(btn_excel)
        vl.addLayout(filter_bar)

        # ── Tableau Principal ────────────────────────────────────────────────
        self._table = QTableWidget()
        self._table.setColumnCount(len(self.COLS))
        self._table.setHorizontalHeaderLabels([c[0] for c in self.COLS])
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setDefaultSectionSize(28)
        self._table.doubleClicked.connect(self._on_row_double_clicked)
        header = self._table.horizontalHeader()
        for i, col in enumerate(self.COLS):
            self._table.setColumnWidth(i, col[1])
            if i == 3:
                header.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch)
        vl.addWidget(self._table, stretch=1)

        # ── Barre inférieure ─────────────────────────────────────────────────────────
        bot_bar = QHBoxLayout()

        btn_lier = QPushButton("🔗 Lier manuellement")
        btn_lier.setToolTip("Lier manuellement une facture sélectionnée et un certificat TEJ (Proposition 2)")
        btn_lier.setStyleSheet("background:#0284c7;color:white;font-weight:600;padding:6px 14px;border-radius:6px;")
        btn_lier.clicked.connect(self._on_lier_manuellement)
        bot_bar.addWidget(btn_lier)

        btn_delier = QPushButton("🔓 Dissocier")
        btn_delier.setToolTip("Dissocie la facture de son certificat TEJ pour la remettre en manquant (Proposition 2)")
        btn_delier.setStyleSheet("background:#dc2626;color:white;font-weight:600;padding:6px 14px;border-radius:6px;")
        btn_delier.clicked.connect(self._on_delier_manuellement)
        bot_bar.addWidget(btn_delier)

        bot_bar.addStretch()

        if self._db_session_factory:
            btn_valider = QPushButton("💾 Valider le rapprochement")
            btn_valider.setToolTip(
                "Marque les factures rapprochées (Conformes / Écarts) comme validées en base.\n"
                "Ces factures apparaîtront avec [RS ✓] et ne seront plus considérées comme manquantes."
            )
            btn_valider.setStyleSheet(
                "background:#065F46;color:white;font-weight:600;"
                "padding:6px 16px;border-radius:6px;"
            )
            btn_valider.clicked.connect(self._valider_rapprochement)
            bot_bar.addWidget(btn_valider)

        btn_dedup = QPushButton("⚡ Fusionner doublons fournisseurs")
        btn_dedup.setToolTip("Fusionne automatiquement les fournisseurs en doublon (même MF racine, CIN ou Nom)")
        btn_dedup.setStyleSheet(
            f"background:{COLORS.get('primary', '#2563EB')};color:white;font-weight:600;"
            "padding:6px 14px;border-radius:6px;"
        )
        btn_dedup.clicked.connect(self._on_dedup_fournisseurs)
        bot_bar.addWidget(btn_dedup)

        btn_close = QPushButton("Fermer")
        btn_close.setFixedWidth(100)
        btn_close.clicked.connect(self.accept)
        bot_bar.addWidget(btn_close)
        vl.addLayout(bot_bar)

    def _refresh_cards_and_table(self):
        """Met à jour les cartes statistiques récapitulatives et repeuple la table."""
        n_achats = len([x for x in self._all_items if x['type'] == 'facture'])
        tot_achats = sum(x['total_ttc'] for x in self._all_items if x['type'] == 'facture')
        n_valides = len([x for x in self._all_items if x['statut_key'] == 'valide'])
        n_auto = len([x for x in self._all_items if x['statut_key'] in ('conforme', 'ecart')])
        n_conformes = n_valides + n_auto
        n_manquants = len([x for x in self._all_items if x['statut_key'] == 'manquant'])
        tot_manquants = sum(x['total_ttc'] for x in self._all_items if x['statut_key'] == 'manquant')
        tot_retenues = sum(x['montant_rs'] for x in self._all_items)

        if hasattr(self, '_card_achats_v'):
            self._card_achats_v.setText(f"{n_achats}")
            self._card_achats_s.setText(f"Total : {tot_achats:,.3f} D TTC")
            self._card_conf_v.setText(f"{n_conformes}")
            self._card_conf_s.setText(f"🔒 {n_valides} validé(s) · ⚡ {n_auto} auto à valider")
            self._card_manq_v.setText(f"{n_manquants}")
            self._card_manq_s.setText(f"Montant : {tot_manquants:,.3f} D TTC")
            self._card_tot_v.setText(f"{tot_retenues:,.3f} D")

        self._populate_table()

    def _on_row_double_clicked(self, index) -> None:
        """Double-clic sur une ligne : affiche le détail de la retenue affectée (ou ouvre la liaison manuelle si non liée)."""
        row = index.row()
        if not (0 <= row < len(self._displayed_items)):
            return
        it = self._displayed_items[row]
        det_id = it.get("retenue_detail_id")
        if it.get("type") == "facture" and det_id:
            det_obj = next((d for d in self.retenue_details if d.id == det_id), None)
            dlg = QDialog(self)
            dlg.setWindowTitle(f"📜 Retenue affectée — {it.get('numero', '')}")
            dlg.resize(640, 390)
            vl = QVBoxLayout(dlg)
            vl.setSpacing(10)

            # Bloc Facture d'achat
            grp_f = QGroupBox("🧾 Facture d'achat")
            fl_f = QFormLayout(grp_f)
            fl_f.setSpacing(5)
            fl_f.addRow("Statut :", QLabel(f"<b>{it.get('statut', '')}</b>"))
            fl_f.addRow("N° Facture :", QLabel(str(it.get("numero", "—"))))
            fl_f.addRow("Date :", QLabel(str(it.get("date", "—"))))
            fl_f.addRow("Fournisseur :", QLabel(f"<b>{it.get('tiers', '—')}</b>  ({it.get('identifiant') or '—'})"))
            fl_f.addRow("Total TTC :", QLabel(f"<b>{float(it.get('total_ttc', 0.0) or 0.0):,.3f} DT</b>".replace(",", " ")))
            vl.addWidget(grp_f)

            # Bloc Retenue à la source / Certificat TEJ affecté
            grp_r = QGroupBox("📜 Retenue à la source / Certificat TEJ affecté")
            fl_r = QFormLayout(grp_r)
            fl_r.setSpacing(5)
            if det_obj is not None:
                raw_t = float(getattr(det_obj, "taux_retenue", 0.0) or 0.0)
                taux_disp = raw_t * 100.0 if 0.0 < raw_t < 0.5 else raw_t
                num_c = getattr(det_obj, "num_cert", None) or "—"
                ref_t = getattr(det_obj, "ref_tej", None) or "—"
                d_pay = getattr(det_obj, "date_paiement", None) or "—"
                d_sai = getattr(det_obj, "date_creation", None) or "—"
                benef = getattr(det_obj, "nom_beneficiaire", None) or "—"
                ident_b = getattr(det_obj, "identifiant_fiscal_beneficiaire", None) or getattr(det_obj, "cin_beneficiaire", None) or "—"
                code_r = getattr(det_obj, "code_retenue", "") or it.get("code_rs", "")
                base_r = float(getattr(det_obj, "base_retenue", 0.0) or 0.0)
                mt_r = float(getattr(det_obj, "montant_retenue", 0.0) or 0.0)
                fl_r.addRow("N° chez le déclarant :", QLabel(f"<b>{num_c}</b>"))
                fl_r.addRow("Référence TEJ :", QLabel(str(ref_t)))
                fl_r.addRow("Date paiement / saisie :", QLabel(f"{d_pay}  /  {d_sai}"))
                fl_r.addRow("Bénéficiaire :", QLabel(f"<b>{benef}</b>  ({ident_b})"))
                fl_r.addRow("Code RS / Taux :", QLabel(f"Code <b>{code_r}</b>  —  <b>{taux_disp:.2f} %</b>"))
                fl_r.addRow(
                    "Base TEJ / Montant RS :",
                    QLabel(
                        f"<b>{base_r:,.3f} DT</b>  |  Retenue : <b style='color:#065F46;'>{mt_r:,.3f} DT</b>  "
                        f"|  Écart : <b>{float(it.get('ecart', 0.0) or 0.0):+.3f} DT</b>".replace(",", " ")
                    ),
                )
            else:
                fl_r.addRow("Base TEJ :", QLabel(f"<b>{float(it.get('base_tej', 0.0) or 0.0):,.3f} DT</b>".replace(",", " ")))
                fl_r.addRow("Montant RS :", QLabel(f"<b>{float(it.get('montant_rs', 0.0) or 0.0):,.3f} DT</b>".replace(",", " ")))
            vl.addWidget(grp_r)

            bb = QHBoxLayout()
            is_already_valid = bool(it.get("is_validated_db")) or it.get("statut_key") == "valide"
            btn_validate = QPushButton("🔒 Déjà validé" if is_already_valid else "✅ Valider le rapprochement")
            if is_already_valid:
                btn_validate.setEnabled(False)
                btn_validate.setStyleSheet("background:#D1FAE5;color:#065F46;font-weight:600;padding:6px 14px;border-radius:5px;")
            else:
                btn_validate.setStyleSheet("background:#059669;color:white;font-weight:600;padding:6px 14px;border-radius:5px;")
                def _do_validate():
                    if self._valider_ligne(it):
                        dlg.accept()
                btn_validate.clicked.connect(_do_validate)

            btn_unlink = QPushButton("🔓 Dissocier cette retenue")
            btn_unlink.setStyleSheet("background:#dc2626;color:white;font-weight:600;padding:6px 14px;border-radius:5px;")
            def _do_unlink():
                dlg.accept()
                self._table.selectRow(row)
                self._on_delier_manuellement()
            btn_unlink.clicked.connect(_do_unlink)
            btn_close = QPushButton("Fermer")
            btn_close.setStyleSheet("background:#E2E8F0;color:#1E293B;font-weight:600;padding:6px 16px;border-radius:5px;")
            btn_close.clicked.connect(dlg.accept)
            bb.addWidget(btn_validate)
            bb.addWidget(btn_unlink)
            bb.addStretch()
            bb.addWidget(btn_close)
            vl.addLayout(bb)
            dlg.exec()
        elif it.get("statut_key") in ("manquant", "sans_facture"):
            self._table.selectRow(row)
            self._on_lier_manuellement()

    def _valider_ligne(self, item: dict) -> bool:
        """Persiste en base le rapprochement d'une seule ligne (facture <-> retenue)."""
        session_factory = self._db_session_factory
        if not callable(session_factory):
            return False
        fa_id = item.get("facture_id")
        det_id = item.get("retenue_detail_id")
        if not fa_id or not det_id:
            return False
        try:
            from models import FactureAchat, RetenueDetail
            with session_factory() as session:
                fa = session.query(FactureAchat).filter_by(id=fa_id).first()
                if not fa:
                    return False
                fa.is_rapproche_tej = True
                fa.rapprochement_decl_id = self.decl.id
                fa.retenue_detail_id = det_id
                rd = session.query(RetenueDetail).filter_by(id=det_id).first()
                if rd:
                    rd.facture_achat_id = fa.id
                session.commit()

            # Mise à jour des objets en mémoire + ligne affichée + KPI
            for f_obj in self.factures_achats:
                if f_obj.id == fa_id:
                    f_obj.is_rapproche_tej = True
                    f_obj.rapprochement_decl_id = self.decl.id
                    f_obj.retenue_detail_id = det_id
                    break
            for d_obj in self.retenue_details:
                if d_obj.id == det_id:
                    d_obj.facture_achat_id = fa_id
                    break
            item["statut"] = "🔒 Validé"
            item["statut_key"] = "valide"
            item["is_validated_db"] = True
            self._rapprochement_modifie = True
            self._refresh_cards_and_table()
            return True
        except Exception as e:
            import logging
            logging.getLogger(__name__).error(f"_valider_ligne: {e}", exc_info=True)
            from msgbox_qt import styled_critical
            styled_critical(self, "Erreur validation", str(e))
            return False

    def _on_lier_manuellement(self):
        """Permet de lier manuellement une facture d'achat non rapprochée à un certificat TEJ (Proposition 2)."""
        from msgbox_qt import styled_warning
        sel_rows = sorted(set(idx.row() for idx in self._table.selectedIndexes()))
        if not sel_rows:
            styled_warning(self, "Sélection", "Veuillez d'abord sélectionner une ligne dans le tableau.")
            return

        item_sel = self._displayed_items[sel_rows[0]] if hasattr(self, '_displayed_items') and sel_rows[0] < len(self._displayed_items) else None
        if not item_sel:
            return

        # Cas 1 : Plusieurs lignes sélectionnées (1 ou N factures + 1 certificat, ou N factures)
        if len(sel_rows) >= 2:
            selected_items = [self._displayed_items[r] for r in sel_rows if r < len(self._displayed_items)]
            sel_facts = [it for it in selected_items if it['type'] == 'facture']
            sel_certs = [it for it in selected_items if it['type'] == 'certificat']
            if len(sel_facts) >= 1 and len(sel_certs) == 1:
                if len(sel_facts) == 1:
                    self._link_facture_and_cert(sel_facts[0], sel_certs[0])
                else:
                    self._link_multiple_factures_to_cert(sel_facts, sel_certs[0])
                return
            if len(sel_facts) >= 2 and len(sel_certs) == 0:
                unlinked_certs = [it for it in self._all_items if it['type'] == 'certificat']
                if not unlinked_certs:
                    styled_warning(self, "Aucun certificat", "Il n'y a aucun certificat TEJ non rapproché disponible.")
                    return
                # Synthèse virtuelle pour la boîte de choix
                proxy_fact = {
                    "numero": f"{len(sel_facts)} factures sélectionnées",
                    "tiers_id": sel_facts[0].get("tiers_id"),
                    "tiers": sel_facts[0].get("tiers", ""),
                    "identifiant": sel_facts[0].get("identifiant", ""),
                    "total_ttc": round(sum(float(f.get("total_ttc", 0.0) or 0.0) for f in sel_facts), 3),
                }
                dlg = _SelectCertificatDialog(self, unlinked_certs, proxy_fact)
                if dlg.exec() and dlg.selected_cert:
                    self._link_multiple_factures_to_cert(sel_facts, dlg.selected_cert)
                return

        # Cas 2 : Une facture sélectionnée -> ouvrir dialogue de choix de certificat
        if item_sel['type'] == 'facture':
            unlinked_certs = [it for it in self._all_items if it['type'] == 'certificat']
            if not unlinked_certs:
                styled_warning(self, "Aucun certificat", "Il n'y a aucun certificat TEJ non rapproché disponible.")
                return
            dlg = _SelectCertificatDialog(self, unlinked_certs, item_sel)
            if dlg.exec() and dlg.selected_cert:
                self._link_facture_and_cert(item_sel, dlg.selected_cert)
                return

        # Cas 3 : Un certificat sélectionné -> ouvrir dialogue de choix de facture
        elif item_sel['type'] == 'certificat':
            unlinked_facts = (
                [it for it in self._all_items if it['type'] == 'facture' and not it.get('retenue_detail_id')]
                + list(getattr(self, '_unlinked_small_factures', []))
            )
            if not unlinked_facts:
                styled_warning(self, "Aucune facture", "Toutes les factures d'achat sont déjà rapprochées.")
                return
            dlg = _SelectFactureDialog(self, unlinked_facts, item_sel)
            if dlg.exec() and dlg.selected_facture:
                self._link_facture_and_cert(dlg.selected_facture, item_sel)
                return

    def _link_facture_and_cert(self, fact_it: dict, cert_it: dict):
        from msgbox_qt import styled_info
        det_id = cert_it.get('retenue_detail_id')
        fact_it['retenue_detail_id'] = det_id
        fact_it['base_tej'] = float(cert_it.get('base_tej', 0.0) or 0.0)
        fact_it['code_rs'] = str(cert_it.get('code_rs', ''))
        fact_it['taux_rs'] = float(cert_it.get('taux_rs', 0.0) or 0.0)
        fact_it['montant_rs'] = float(cert_it.get('montant_rs', 0.0) or 0.0)
        fact_it['num_cert'] = cert_it.get('num_cert', '')

        diff = round(fact_it['base_tej'] - fact_it['total_ttc'], 3)
        fact_it['ecart'] = diff
        if abs(diff) <= 0.050:
            fact_it['statut'] = "✅ Conforme (Manuel)"
            fact_it['statut_key'] = "conforme"
        elif abs(diff + 1.0) <= 0.050:
            fact_it['statut'] = "✅ Conforme (Hors timbre 1 DT)"
            fact_it['statut_key'] = "conforme"
        else:
            fact_it['statut'] = f"⚠️ Écart base ({diff:+.3f} D)"
            fact_it['statut_key'] = "ecart"

        cert_num = cert_it.get('num_cert') or ""
        f_num = fact_it.get('numero', '')
        if cert_num and cert_num not in f_num:
            fact_it['numero'] = f"{f_num} (TEJ: {cert_num})"

        # Si la facture provenait des factures < 1000 DT, la déplacer dans _all_items
        if fact_it in getattr(self, '_unlinked_small_factures', []):
            self._unlinked_small_factures.remove(fact_it)
        if fact_it not in self._all_items:
            self._all_items.append(fact_it)

        # Retirer cert_it de _all_items
        if cert_it in self._all_items:
            self._all_items.remove(cert_it)

        self._rapprochement_modifie = True
        self._refresh_cards_and_table()
        styled_info(self, "Liaison effectuée",
                    f"La facture {fact_it.get('numero')} a été liée au certificat {cert_num or det_id}.")

    def _link_multiple_factures_to_cert(self, fact_items: list[dict], cert_it: dict):
        """Lie N factures d'achat à un seul certificat TEJ groupé (quote-part proportionnelle)."""
        from msgbox_qt import styled_info
        det_id = cert_it.get('retenue_detail_id')
        base_cert = float(cert_it.get('base_tej', 0.0) or 0.0)
        rs_cert = float(cert_it.get('montant_rs', 0.0) or 0.0)
        taux_cert = float(cert_it.get('taux_rs', 0.0) or 0.0)
        code_cert = str(cert_it.get('code_rs', ''))
        cert_num = cert_it.get('num_cert') or ""

        n = len(fact_items)
        tot_ttc = round(sum(float(f.get('total_ttc', 0.0) or 0.0) for f in fact_items), 3)
        diff_grp = round(base_cert - tot_ttc, 3)

        if abs(diff_grp) <= 0.050:
            st_lbl, st_key = f"✅ Groupé ({n} fact.)", "conforme"
        elif abs(diff_grp + n * 1.0) <= 0.050 or abs(diff_grp + 1.0) <= 0.050:
            st_lbl, st_key = f"✅ Groupé hors timbre ({n} fact.)", "conforme"
        else:
            st_lbl, st_key = f"⚠️ Écart groupé ({diff_grp:+.3f} D)", "ecart"

        for f_it in fact_items:
            f_ttc = float(f_it.get('total_ttc', 0.0) or 0.0)
            ratio = (f_ttc / tot_ttc) if tot_ttc > 0.0 else (1.0 / n)
            f_it['retenue_detail_id'] = det_id
            f_it['base_tej'] = round(base_cert * ratio, 3)
            f_it['code_rs'] = code_cert
            f_it['taux_rs'] = taux_cert
            f_it['montant_rs'] = round(rs_cert * ratio, 3)
            f_it['num_cert'] = cert_num
            f_it['ecart'] = round(f_it['base_tej'] - f_ttc, 3)
            f_it['statut'] = st_lbl
            f_it['statut_key'] = st_key
            f_num = f_it.get('numero', '')
            if cert_num and cert_num not in f_num:
                f_it['numero'] = f"{f_num} (TEJ: {cert_num})"

        if cert_it in self._all_items:
            self._all_items.remove(cert_it)

        self._rapprochement_modifie = True
        self._refresh_cards_and_table()
        styled_info(
            self,
            "Liaison groupée effectuée ✅",
            f"{n} factures (total {tot_ttc:,.3f} D TTC) ont été liées au certificat {cert_num or det_id} "
            f"(Base TEJ : {base_cert:,.3f} D | RS : {rs_cert:,.3f} D).",
        )

    def _on_delier_manuellement(self):
        """Dissocie une facture rapprochée pour la remettre en 'Certificat manquant' (Proposition 2)."""
        from msgbox_qt import styled_warning, styled_info
        import re
        sel_rows = sorted(set(idx.row() for idx in self._table.selectedIndexes()))
        if not sel_rows:
            styled_warning(self, "Sélection", "Veuillez d'abord sélectionner une ligne dans le tableau.")
            return

        item_sel = self._displayed_items[sel_rows[0]] if hasattr(self, '_displayed_items') and sel_rows[0] < len(self._displayed_items) else None
        if not item_sel or item_sel['type'] != 'facture' or not item_sel.get('retenue_detail_id'):
            styled_warning(self, "Attention", "La ligne sélectionnée n'est pas une facture liée à un certificat.")
            return

        det_id = item_sel['retenue_detail_id']
        det_obj = next((d for d in self.retenue_details if d.id == det_id), None)

        d_num = getattr(det_obj, 'num_cert', None) or getattr(det_obj, 'ref_tej', None) or "-"
        d_date = getattr(det_obj, 'date_paiement', None) or getattr(det_obj, 'date_creation', None) or ""
        self._all_items.append({
            "type": "certificat",
            "statut": "📜 Sans facture d'achat",
            "statut_key": "sans_facture",
            "date": d_date,
            "numero": f"TEJ: {d_num}",
            "num_cert": getattr(det_obj, 'num_cert', '') or "",
            "retenue_detail_id": det_id,
            "tiers": getattr(det_obj, 'nom_beneficiaire', '') or "",
            "identifiant": getattr(det_obj, 'identifiant_fiscal_beneficiaire', '') or getattr(det_obj, 'cin_beneficiaire', '') or "",
            "total_ttc": 0.0,
            "base_tej": float(getattr(det_obj, 'base_retenue', 0.0) or 0.0),
            "ecart": float(getattr(det_obj, 'base_retenue', 0.0) or 0.0),
            "code_rs": str(getattr(det_obj, 'code_retenue', '') or ""),
            "taux_rs": float(getattr(det_obj, 'taux_retenue', 0.0) or 0.0),
            "montant_rs": float(getattr(det_obj, 'montant_retenue', 0.0) or 0.0),
            "is_previous_month": (getattr(det_obj, 'declaration_id', None) != self.decl.id) if det_obj else False,
        })

        f_ttc = float(item_sel.get('total_ttc', 0.0) or 0.0)
        item_sel['retenue_detail_id'] = None
        item_sel['is_validated_db'] = False
        item_sel['base_tej'] = 0.0
        item_sel['ecart'] = -f_ttc
        item_sel['code_rs'] = "-"
        item_sel['taux_rs'] = 0.0
        item_sel['montant_rs'] = 0.0
        item_sel['statut'] = "❌ Certificat manquant"
        item_sel['statut_key'] = "manquant"
        clean_num = re.sub(r"\s*\(TEJ:.*?\)", "", item_sel.get('numero', ''))
        item_sel['numero'] = clean_num

        if f_ttc < 1000.0:
            if item_sel in self._all_items:
                self._all_items.remove(item_sel)
            if item_sel not in self._unlinked_small_factures:
                self._unlinked_small_factures.append(item_sel)

        self._rapprochement_modifie = True
        self._refresh_cards_and_table()
        styled_info(self, "Dissociation réussie", "Le certificat et la facture ont été dissociés.")

    def _populate_table(self):
        filter_idx = self._combo_filter.currentIndex()
        filter_periode = self._combo_periode.currentIndex() if hasattr(self, '_combo_periode') else 0
        query = self._search_edit.text().strip().lower()

        filtered = []
        for item in self._all_items:
            # Filtre combo statut
            if filter_idx == 1 and item['statut_key'] != 'manquant':
                continue
            elif filter_idx == 2 and item['statut_key'] not in ('conforme', 'ecart'):
                continue
            elif filter_idx == 3 and item['statut_key'] != 'valide':
                continue
            elif filter_idx == 4 and item['statut_key'] not in ('valide', 'conforme', 'ecart'):
                continue
            elif filter_idx == 5 and item['statut_key'] != 'sans_facture':
                continue

            # Filtre combo période (Proposition 9)
            if filter_periode == 1 and item.get('is_previous_month'):
                continue
            elif filter_periode == 2 and not item.get('is_previous_month'):
                continue

            # Filtre recherche
            if query:
                text_block = f"{item['numero']} {item['tiers']} {item['identifiant']}".lower()
                if query not in text_block:
                    continue

            filtered.append(item)

        self._displayed_items = filtered
        self._table.setRowCount(len(filtered))
        for row, it in enumerate(filtered):
            vals = [
                str(it.get("statut", "")),
                str(it.get("date", "")),
                str(it.get("numero", "")),
                str(it.get("tiers", "")),
                str(it.get("identifiant", "")),
                f"{float(it.get('total_ttc', 0) or 0):.3f}" if (it.get("total_ttc") or 0) > 0 else "-",
                f"{float(it.get('base_tej', 0) or 0):.3f}" if (it.get("base_tej") or 0) > 0 else "-",
                f"{float(it.get('ecart', 0) or 0):+.3f}" if (it.get("base_tej") or 0) > 0 and (it.get("total_ttc") or 0) > 0 else "-",
                str(it.get("code_rs", "")),
                f"{float(it.get('taux_rs', 0) or 0):.1f}%" if (it.get("taux_rs") or 0) > 0 else "-",
                f"{float(it.get('montant_rs', 0) or 0):.3f}" if (it.get("montant_rs") or 0) > 0 else "-",
            ]

            # Couleurs de statut
            statut_key = it["statut_key"]
            if statut_key == "valide":
                bg = QColor("#A7F3D0")  # vert émeraude : déjà validé en base
                fg = QColor("#064E3B")
            elif statut_key == "conforme":
                bg = QColor("#DBEAFE")  # bleu doux : rapprochement auto à valider
                fg = QColor("#1E40AF")
            elif statut_key == "ecart":
                bg = QColor("#FEF3C7")  # jaune doux
                fg = QColor("#92400E")
            elif statut_key == "manquant":
                bg = QColor("#FEE2E2")  # rouge doux
                fg = QColor("#991B1B")
            elif statut_key == "non_assujetti":
                bg = QColor("#F1F5F9")  # gris doux
                fg = QColor("#475569")
            else:
                bg = QColor("#E0F2FE")  # bleu ciel : certificat sans facture
                fg = QColor("#0369A1")

            for col_idx, text in enumerate(vals):
                item_widget = QTableWidgetItem(text)
                item_widget.setTextAlignment(self.COLS[col_idx][2])
                if col_idx == 0:
                    item_widget.setBackground(bg)
                    item_widget.setForeground(fg)
                    fnt = item_widget.font()
                    fnt.setBold(True)
                    item_widget.setFont(fnt)
                self._table.setItem(row, col_idx, item_widget)

    def _valider_rapprochement(self):
        """Persiste le rapprochement : marque is_rapproche_tej=True pour les factures
        rapprochées (conforme ou écart) et les lie à la déclaration courante (Point 2 & 4)."""
        session_factory = self._db_session_factory
        if not callable(session_factory):
            return
        conformes = [it for it in self._all_items
                     if it['type'] == 'facture' and it['statut_key'] in ('valide', 'conforme', 'ecart')
                     and it.get('facture_id')]
        if not conformes:
            from msgbox_qt import styled_warning
            styled_warning(self, "Attention",
                "Aucune facture rapprochée (Conforme ou Écart) à valider.")
            return
        try:
            from models import FactureAchat, RetenueDetail
            with session_factory() as session:
                for it in conformes:
                    fa = session.query(FactureAchat).filter_by(id=it['facture_id']).first()
                    if fa:
                        fa.is_rapproche_tej      = True
                        fa.rapprochement_decl_id = self.decl.id
                        if it.get('retenue_detail_id'):
                            fa.retenue_detail_id = it['retenue_detail_id']
                            rd = session.query(RetenueDetail).filter_by(id=it['retenue_detail_id']).first()
                            if rd:
                                rd.facture_achat_id = fa.id

                # Dissocier les factures explicitement déliées (y compris < 1000 DT)
                for it in (self._all_items + list(getattr(self, '_unlinked_small_factures', []))):
                    if it['type'] == 'facture' and not it.get('retenue_detail_id') and it.get('facture_id'):
                        fa = session.query(FactureAchat).filter_by(id=it['facture_id']).first()
                        if fa and fa.is_rapproche_tej:
                            fa.is_rapproche_tej = False
                            old_rd_id = fa.retenue_detail_id
                            fa.retenue_detail_id = None
                            if old_rd_id:
                                rd = session.query(RetenueDetail).filter_by(id=old_rd_id).first()
                                if rd and rd.facture_achat_id == fa.id:
                                    rd.facture_achat_id = None
                session.commit()

            self._rapprochement_modifie = True
            from msgbox_qt import styled_info
            styled_info(self, "Rapprochement validé ✅",
                f"{len(conformes)} facture(s) marquée(s) comme rapprochées.\n"
                "Elles apparaîtront désormais avec l'indicateur [RS ✓] dans la liste des achats."
            )
            # Mise à jour visuelle : changer statut des lignes validées + KPI
            ids_valid = {it['facture_id'] for it in conformes}
            for it in self._all_items:
                if it.get('facture_id') in ids_valid:
                    it['statut'] = "🔒 Validé"
                    it['statut_key'] = "valide"
                    it['is_validated_db'] = True
            self._refresh_cards_and_table()
        except Exception as e:
            import logging
            logging.getLogger(__name__).error(f"_valider_rapprochement: {e}", exc_info=True)
            from msgbox_qt import styled_critical
            styled_critical(self, "Erreur validation", str(e))

    def _export_excel(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Exporter le rapprochement TEJ",
            f"rapprochement_tej_{self.decl.mois:02d}_{self.decl.annee}.xlsx",
            "Excel (*.xlsx)"
        )
        if not path:
            return

        try:
            from openpyxl import Workbook  # type: ignore
            from openpyxl.styles import Font, PatternFill, Alignment, Border, Side  # type: ignore
            from openpyxl.utils import get_column_letter  # type: ignore

            wb = Workbook()
            ws = wb.active
            assert ws is not None
            ws.title = "Rapprochement TEJ"

            # En-tête titre
            title_font = Font(name="Segoe UI", size=14, bold=True, color="1E3A8A")
            ws["A1"] = f"Rapprochement Factures Achat ≥ 1000 DT ↔ Certificats TEJ"
            ws["A1"].font = title_font
            ws["A2"] = f"Période : {self.decl.mois:02d}/{self.decl.annee}  —  Société : {self.societe_nom}"
            ws["A2"].font = Font(name="Segoe UI", size=10, italic=True)

            headers = [c[0] for c in self.COLS]
            header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
            header_font = Font(name="Segoe UI", size=9, bold=True, color="FFFFFF")
            border_thin = Border(
                left=Side(style="thin", color="CCCCCC"),
                right=Side(style="thin", color="CCCCCC"),
                top=Side(style="thin", color="CCCCCC"),
                bottom=Side(style="thin", color="CCCCCC"),
            )

            start_row = 4
            for col_idx, h in enumerate(headers, 1):
                cell = ws.cell(row=start_row, column=col_idx, value=h)
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal="center", vertical="center")

            curr_row = start_row + 1
            for it in self._all_items:
                row_vals = [
                    it["statut"],
                    it["date"],
                    it["numero"],
                    it["tiers"],
                    it["identifiant"],
                    it["total_ttc"] if it["total_ttc"] > 0 else 0,
                    it["base_tej"] if it["base_tej"] > 0 else 0,
                    it["ecart"] if it["base_tej"] > 0 and it["total_ttc"] > 0 else 0,
                    it["code_rs"],
                    it["taux_rs"] / 100.0 if it["taux_rs"] > 0 else 0,
                    it["montant_rs"] if it["montant_rs"] > 0 else 0,
                ]
                for col_idx, val in enumerate(row_vals, 1):
                    cell = ws.cell(row=curr_row, column=col_idx, value=val)
                    cell.font = Font(name="Segoe UI", size=9)
                    cell.border = border_thin
                    if col_idx in (6, 7, 8, 11):
                        cell.number_format = '#,##0.000'
                        cell.alignment = Alignment(horizontal="right")
                    elif col_idx == 10:
                        cell.number_format = '0.0%'
                        cell.alignment = Alignment(horizontal="right")
                    elif col_idx in (1, 2, 5, 9):
                        cell.alignment = Alignment(horizontal="center")
                curr_row += 1

            for col_idx in range(1, len(headers) + 1):
                col_letter = get_column_letter(col_idx)
                ws.column_dimensions[col_letter].width = max(12, min(self.COLS[col_idx - 1][1] // 7, 35))

            wb.save(path)
            styled_info(self, "Export réussi", f"Rapport de rapprochement enregistré :\n{path}")
        except Exception as e:
            logger.error(f"_export_excel rapprochement: {e}", exc_info=True)
            styled_critical(self, "Erreur export", str(e))

    def _on_dedup_fournisseurs(self):
        try:
            session_factory = self._db_session_factory
            if not callable(session_factory):
                styled_warning(self, "Attention", "Connexion à la base de données indisponible.")
                return
            with session_factory() as session:
                from database_pg import DatabaseManager
                db = DatabaseManager()
                clusters = db.find_duplicate_tiers_clusters(societe_id=self.decl.societe_id, session=session)
                if not clusters:
                    styled_info(self, "Doublons fournisseurs", "Aucun doublon de fournisseur détecté pour cette société.")
                    return
                rep = QMessageBox.question(
                    self, "Fusionner les doublons",
                    f"{len(clusters)} groupe(s) de fournisseurs en doublon détecté(s).\n"
                    "Voulez-vous fusionner ces fiches et réassigner automatiquement leurs factures et certificats TEJ ?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.Yes
                )
                if rep != QMessageBox.StandardButton.Yes:
                    return

                res = db.merge_all_duplicate_tiers(societe_id=self.decl.societe_id)
                styled_info(
                    self, "Fusion réussie",
                    f"✔ {res['clusters_count']} groupe(s) fusionné(s) ({res['deleted_count']} doublons supprimés).\n"
                    f"Factures réassignées : {res['factures_achat']}\n"
                    f"Retenues réassignées : {res['retenues']}"
                )
            with session_factory() as s2:
                self.factures_achats = s2.query(FactureAchat).filter_by(declaration_id=self.decl.id).all()
                self.retenue_details = s2.query(RetenueDetail).filter_by(declaration_id=self.decl.id).all()
            self._compute_rapprochement()
            self._populate_table()
        except Exception as e:
            logger.error(f"_on_dedup_fournisseurs error: {e}")
            styled_critical(self, "Erreur de fusion", str(e))


class FacturesTabQt(QWidget):
    """
    Widget principal de l'onglet Factures.
    À enregistrer dans MainWindowQt via :
        main_win.set_tab_widget("Factures", FacturesTabQt(db_manager, ...))
    """

    data_changed = Signal()   # émis après toute modification

    def __init__(
        self,
        db_manager,
        current_declaration_callback: Callable,
        refresh_callback: Callable,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self.get_current_declaration = current_declaration_callback
        self.refresh_callback = refresh_callback

        self._build_ui()

    # ── Construction ─────────────────────────────────────────────────────────
    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._tabs = QTabWidget()
        layout.addWidget(self._tabs)

        from i18n import tr
        self._tabs.addTab(self._build_achat_tab(),  tr("📥 Factures d'achat"))
        self._tabs.addTab(self._build_vente_tab(),  tr("📤 Factures de vente"))
        self._tabs.addTab(self._build_timbre_tab(), tr("🔖 Timbre fiscal"))
        self._tabs.addTab(self._build_fodec_tab(),  tr("💼 FODEC"))

        # Listes triées mémorisées pour la navigation ◄/► dans les dialogs
        self._sorted_achats: list = []
        self._sorted_ventes: list = []

    # ── Onglet Achat ─────────────────────────────────────────────────────────
    def _build_achat_tab(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(8, 8, 8, 8)

        # Barre boutons
        bar = QHBoxLayout()
        self._btn_add_achat     = self._btn("➕ Ajouter",       "success",   self._add_achat)
        self._btn_edit_achat    = self._btn("✏️ Modifier",      "primary",   self._edit_achat)
        self._btn_del_achat     = self._btn("🗑 Supprimer",     "danger",    self._del_achat)
        self._btn_regl_achat    = self._btn("💳 Règlement groupé", "success", self._reglement_groupe_achat)
        # Désactivés par défaut — activés quand une ligne est sélectionnée
        self._btn_edit_achat.setEnabled(False)
        self._btn_del_achat.setEnabled(False)
        self._btn_import_achat  = self._btn("📥 Importer",      "warning",   self._open_import_achat)
        self._btn_sage100_achat = self._btn("💾 Sage 100",      "secondary", self._export_sage100_achat)
        self._btn_rapproche_tej = self._btn("🔍 Rapprochement TEJ", "info",  self._rapprochement_tej)
        self._btn_exp_achat     = self._btn("📊 Excel",         "warning",   self._export_achat)
        self._btn_pdf_achat     = self._btn("📄 PDF",           "danger",    self._export_achat_pdf)
        self._btn_print_achat   = self._btn("🖨 Aperçu (Vue)",   "info",      self._print_table_achat)
        self._btn_sans_tiers_achat = self._btn("⚠️ Tiers manquants", "warning", self._open_factures_sans_tiers)
        for b in [self._btn_add_achat, self._btn_edit_achat, self._btn_del_achat,
                  self._btn_regl_achat, self._btn_import_achat, self._btn_sage100_achat, self._btn_rapproche_tej, self._btn_exp_achat,
                  self._btn_pdf_achat, self._btn_print_achat, self._btn_sans_tiers_achat]:
            bar.addWidget(b)
        bar.addStretch()
        vl.addLayout(bar)
        
        # Filtres Avancés
        filter_box = QGroupBox("🔍 Filtres Avancés")
        filter_box.setStyleSheet(
            f"QGroupBox {{ font-weight: bold; border: 1px solid {COLORS['border']}; border-radius: 6px; "
            f"margin-top: 10px; background-color: {COLORS['surface']}; color: {COLORS['text_primary']}; }}"
            f"QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 5px; color: {COLORS['text_secondary']}; }}"
        )
        fl = QHBoxLayout(filter_box)
        fl.setSpacing(10)
        fl.setContentsMargins(10, 14, 10, 10)

        # 1. Texte
        txt_layout = QHBoxLayout()
        txt_layout.setSpacing(4)
        txt_layout.addWidget(QLabel("📝 Texte :"))
        self._search_achat = QLineEdit()
        self._search_achat.setPlaceholderText("Fournisseur ou N°...")
        self._search_achat.setMinimumWidth(120)
        self._search_achat.setMaximumWidth(175)
        self._search_achat.textChanged.connect(self._filter_achat)
        self._search_achat.returnPressed.connect(self._filter_achat)
        txt_layout.addWidget(self._search_achat)
        fl.addLayout(txt_layout)

        # 2. Date
        date_layout = QHBoxLayout()
        date_layout.setSpacing(4)
        from PySide6.QtCore import QDate
        self._chk_date_achat = QCheckBox("📅 Date :")
        self._chk_date_achat.setMinimumWidth(78)
        date_layout.addWidget(self._chk_date_achat)
        
        self._date_debut_achat = QDateEdit(QDate.currentDate())
        self._date_debut_achat.setCalendarPopup(True)
        self._date_debut_achat.setDisplayFormat("dd/MM/yyyy")
        self._date_debut_achat.setMinimumWidth(98)
        self._date_debut_achat.setEnabled(False)
        self._date_fin_achat = QDateEdit(QDate.currentDate())
        self._date_fin_achat.setCalendarPopup(True)
        self._date_fin_achat.setDisplayFormat("dd/MM/yyyy")
        self._date_fin_achat.setMinimumWidth(98)
        self._date_fin_achat.setEnabled(False)
        apply_calendar_style(self._date_debut_achat)
        apply_calendar_style(self._date_fin_achat)
        
        self._chk_date_achat.toggled.connect(self._date_debut_achat.setEnabled)
        self._chk_date_achat.toggled.connect(self._date_fin_achat.setEnabled)
        self._chk_date_achat.stateChanged.connect(self._filter_achat)
        self._date_debut_achat.dateChanged.connect(self._filter_achat)
        self._date_fin_achat.dateChanged.connect(self._filter_achat)

        date_layout.addWidget(self._date_debut_achat)
        date_layout.addWidget(QLabel("au"))
        date_layout.addWidget(self._date_fin_achat)
        fl.addLayout(date_layout)

        # 3. Montant TTC
        mt_layout = QHBoxLayout()
        mt_layout.setSpacing(4)
        self._chk_montant_achat = QCheckBox("💰 Montant :")
        self._chk_montant_achat.setMinimumWidth(98)
        mt_layout.addWidget(self._chk_montant_achat)
        
        self._montant_min_achat = QDoubleSpinBox()
        self._montant_min_achat.setMaximum(999999999)
        self._montant_min_achat.setGroupSeparatorShown(True)
        self._montant_min_achat.setMaximumWidth(95)
        self._montant_min_achat.setEnabled(False)
        mt_layout.addWidget(self._montant_min_achat)
        
        mt_layout.addWidget(QLabel("à"))
        
        self._montant_max_achat = QDoubleSpinBox()
        self._montant_max_achat.setMaximum(999999999)
        self._montant_max_achat.setValue(999999999)
        self._montant_max_achat.setGroupSeparatorShown(True)
        self._montant_max_achat.setMaximumWidth(105)
        self._montant_max_achat.setEnabled(False)
        mt_layout.addWidget(self._montant_max_achat)

        self._chk_montant_achat.toggled.connect(self._montant_min_achat.setEnabled)
        self._chk_montant_achat.toggled.connect(self._montant_max_achat.setEnabled)
        self._chk_montant_achat.stateChanged.connect(self._filter_achat)
        self._montant_min_achat.valueChanged.connect(self._filter_achat)
        self._montant_max_achat.valueChanged.connect(self._filter_achat)
        fl.addLayout(mt_layout)

        # 4. Actions Filtrer & Effacer
        self._btn_apply_achat = QPushButton("🔍 Filtrer")
        self._btn_apply_achat.setToolTip("Appliquer les filtres")
        self._btn_apply_achat.setStyleSheet(
            "QPushButton { background: #2563eb; color: #ffffff; border-radius: 4px; padding: 5px 12px; font-weight: bold; }"
            "QPushButton:hover { background: #1d4ed8; }"
        )
        self._btn_apply_achat.clicked.connect(self._filter_achat)
        fl.addWidget(self._btn_apply_achat)

        self._btn_reset_achat = QPushButton("✖ Effacer")
        self._btn_reset_achat.setToolTip("Réinitialiser tous les filtres d'achat")
        self._btn_reset_achat.setStyleSheet(
            f"QPushButton {{ background: {COLORS['surface_alt']}; color: {COLORS['text_primary']}; border: 1px solid {COLORS['border']}; border-radius: 4px; padding: 5px 10px; font-weight: bold; }}"
            f"QPushButton:hover {{ background: {COLORS['hover_bg']}; color: {COLORS['text_primary']}; }}"
        )
        self._btn_reset_achat.clicked.connect(self._reset_filter_achat)
        fl.addWidget(self._btn_reset_achat)

        self._lbl_count_achat = QLabel("")
        self._lbl_count_achat.setStyleSheet("font-weight: bold; color: #2563eb; padding-left: 8px;")
        fl.addWidget(self._lbl_count_achat)
        
        fl.addStretch()
        vl.addWidget(filter_box)

        # Tableau
        self._achat_table = self._make_table(ACHAT_COLS)
        self._achat_table.cellDoubleClicked.connect(self._on_achat_double_clicked)
        self._achat_table.sortedChanged.connect(self._update_achat_totals)
        # Debounce : selectionChanged se déclenche 2× par navigation (clearSelection + select).
        # QTimer interval=0 coalesce les deux signaux en un seul appel sur le prochain tour d'event-loop.
        self._achat_btn_timer = QTimer(self)
        self._achat_btn_timer.setSingleShot(True)
        self._achat_btn_timer.setInterval(0)
        self._achat_btn_timer.timeout.connect(self._update_achat_buttons)
        self._achat_table.selectionModel().selectionChanged.connect(
            lambda *_: self._achat_btn_timer.start())

        table_layout_achat = QVBoxLayout()
        table_layout_achat.setContentsMargins(0, 0, 0, 0)
        table_layout_achat.setSpacing(0)
        table_layout_achat.addWidget(self._achat_table, stretch=1)

        self._achat_total_table, tot_widget_achat = self._make_total_table(self._achat_table, ACHAT_COLS)
        table_layout_achat.addWidget(tot_widget_achat)
        vl.addLayout(table_layout_achat, stretch=1)

        # Note
        self._note_achat = QLabel("ℹ️ La TVA déductible est automatiquement calculée à partir de ces factures")
        vl.addWidget(self._note_achat)

        return w

    # ── Onglet Vente ─────────────────────────────────────────────────────────
    def _build_vente_tab(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(8, 8, 8, 8)

        bar = QHBoxLayout()
        self._btn_add_vente     = self._btn("➕ Ajouter",       "success",   self._add_vente)
        self._btn_edit_vente    = self._btn("✏️ Modifier",      "primary",   self._edit_vente)
        self._btn_del_vente     = self._btn("🗑 Supprimer",     "danger",    self._del_vente)
        self._btn_regl_vente    = self._btn("💳 Règlement groupé", "success", self._reglement_groupe_vente)
        self._btn_edit_vente.setEnabled(False)
        self._btn_del_vente.setEnabled(False)
        self._btn_detail_vente  = self._btn("🔍 Détails",       "info",      self._view_vente_details)
        self._btn_import_vente  = self._btn("📥 Importer",      "warning",   self._open_import_vente)
        self._btn_sage100_vente = self._btn("💾 Sage 100",      "secondary", self._export_sage100_vente)
        self._btn_exp_vente     = self._btn("📊 Excel",         "warning",   self._export_vente)
        self._btn_pdf_vente     = self._btn("📄 PDF",           "danger",    self._export_vente_pdf)
        self._btn_print_vente   = self._btn("🖨 Aperçu (Vue)",   "info",      self._print_table_vente)
        self._btn_sans_tiers_vente = self._btn("⚠️ Tiers manquants", "warning", self._open_factures_sans_tiers)
        for b in [self._btn_add_vente, self._btn_edit_vente,
                  self._btn_del_vente, self._btn_regl_vente, self._btn_detail_vente, self._btn_import_vente,
                  self._btn_sage100_vente, self._btn_exp_vente, self._btn_pdf_vente, self._btn_print_vente,
                  self._btn_sans_tiers_vente]:
            bar.addWidget(b)
        bar.addStretch()
        vl.addLayout(bar)

        # Filtres Avancés
        filter_box = QGroupBox("🔍 Filtres Avancés")
        filter_box.setStyleSheet(
            f"QGroupBox {{ font-weight: bold; border: 1px solid {COLORS['border']}; border-radius: 6px; "
            f"margin-top: 10px; background-color: {COLORS['surface']}; color: {COLORS['text_primary']}; }}"
            f"QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 5px; color: {COLORS['text_secondary']}; }}"
        )
        fl = QHBoxLayout(filter_box)
        fl.setSpacing(20)
        fl.setContentsMargins(12, 16, 12, 12)

        # 1. Texte
        txt_layout = QHBoxLayout()
        txt_layout.addWidget(QLabel("📝 Texte :"))
        self._search_vente = QLineEdit()
        self._search_vente.setPlaceholderText("Client ou N°...")
        self._search_vente.setFixedWidth(160)
        self._search_vente.textChanged.connect(self._filter_vente)
        self._search_vente.returnPressed.connect(self._filter_vente)
        txt_layout.addWidget(self._search_vente)
        fl.addLayout(txt_layout)

        # 2. Date
        date_layout = QHBoxLayout()
        from PySide6.QtCore import QDate
        self._chk_date_vente = QCheckBox("📅 Date :")
        date_layout.addWidget(self._chk_date_vente)
        
        self._date_debut_vente = QDateEdit(QDate.currentDate())
        self._date_debut_vente.setCalendarPopup(True)
        self._date_debut_vente.setDisplayFormat("dd/MM/yyyy")
        self._date_debut_vente.setEnabled(False)
        self._date_fin_vente = QDateEdit(QDate.currentDate())
        self._date_fin_vente.setCalendarPopup(True)
        self._date_fin_vente.setDisplayFormat("dd/MM/yyyy")
        self._date_fin_vente.setEnabled(False)
        apply_calendar_style(self._date_debut_vente)
        apply_calendar_style(self._date_fin_vente)
        
        self._chk_date_vente.toggled.connect(self._date_debut_vente.setEnabled)
        self._chk_date_vente.toggled.connect(self._date_fin_vente.setEnabled)
        self._chk_date_vente.stateChanged.connect(self._filter_vente)
        self._date_debut_vente.dateChanged.connect(self._filter_vente)
        self._date_fin_vente.dateChanged.connect(self._filter_vente)

        date_layout.addWidget(self._date_debut_vente)
        date_layout.addWidget(QLabel("au"))
        date_layout.addWidget(self._date_fin_vente)
        fl.addLayout(date_layout)

        # 3. Montant TTC
        mt_layout = QHBoxLayout()
        self._chk_montant_vente = QCheckBox("💰 Montant :")
        mt_layout.addWidget(self._chk_montant_vente)
        
        self._montant_min_vente = QDoubleSpinBox()
        self._montant_min_vente.setMaximum(999999999)
        self._montant_min_vente.setGroupSeparatorShown(True)
        self._montant_min_vente.setEnabled(False)
        mt_layout.addWidget(self._montant_min_vente)
        
        mt_layout.addWidget(QLabel("à"))
        
        self._montant_max_vente = QDoubleSpinBox()
        self._montant_max_vente.setMaximum(999999999)
        self._montant_max_vente.setValue(999999999)
        self._montant_max_vente.setGroupSeparatorShown(True)
        self._montant_max_vente.setEnabled(False)
        mt_layout.addWidget(self._montant_max_vente)

        self._chk_montant_vente.toggled.connect(self._montant_min_vente.setEnabled)
        self._chk_montant_vente.toggled.connect(self._montant_max_vente.setEnabled)
        self._chk_montant_vente.stateChanged.connect(self._filter_vente)
        self._montant_min_vente.valueChanged.connect(self._filter_vente)
        self._montant_max_vente.valueChanged.connect(self._filter_vente)
        fl.addLayout(mt_layout)

        # 4. Actions Filtrer & Effacer
        self._btn_apply_vente = QPushButton("🔍 Filtrer")
        self._btn_apply_vente.setToolTip("Appliquer les filtres")
        self._btn_apply_vente.setStyleSheet(
            "QPushButton { background: #2563eb; color: #ffffff; border-radius: 4px; padding: 5px 12px; font-weight: bold; }"
            "QPushButton:hover { background: #1d4ed8; }"
        )
        self._btn_apply_vente.clicked.connect(self._filter_vente)
        fl.addWidget(self._btn_apply_vente)

        self._btn_reset_vente = QPushButton("✖ Effacer")
        self._btn_reset_vente.setToolTip("Réinitialiser tous les filtres de vente")
        self._btn_reset_vente.setStyleSheet(
            f"QPushButton {{ background: {COLORS['surface_alt']}; color: {COLORS['text_primary']}; border: 1px solid {COLORS['border']}; border-radius: 4px; padding: 5px 10px; font-weight: bold; }}"
            f"QPushButton:hover {{ background: {COLORS['hover_bg']}; color: {COLORS['text_primary']}; }}"
        )
        self._btn_reset_vente.clicked.connect(self._reset_filter_vente)
        fl.addWidget(self._btn_reset_vente)

        self._lbl_count_vente = QLabel("")
        self._lbl_count_vente.setStyleSheet("font-weight: bold; color: #2563eb; padding-left: 8px;")
        fl.addWidget(self._lbl_count_vente)
        
        fl.addStretch()
        vl.addWidget(filter_box)

        self._vente_table = self._make_table(VENTE_COLS)
        self._vente_table.cellDoubleClicked.connect(self._on_vente_double_clicked)
        self._vente_table.sortedChanged.connect(self._update_vente_totals)
        # Debounce identique à l'onglet Achat
        self._vente_btn_timer = QTimer(self)
        self._vente_btn_timer.setSingleShot(True)
        self._vente_btn_timer.setInterval(0)
        self._vente_btn_timer.timeout.connect(self._update_vente_buttons)
        self._vente_table.selectionModel().selectionChanged.connect(
            lambda *_: self._vente_btn_timer.start())

        table_layout_vente = QVBoxLayout()
        table_layout_vente.setContentsMargins(0, 0, 0, 0)
        table_layout_vente.setSpacing(0)
        table_layout_vente.addWidget(self._vente_table, stretch=1)

        self._vente_total_table, tot_widget_vente = self._make_total_table(self._vente_table, VENTE_COLS)
        table_layout_vente.addWidget(tot_widget_vente)
        vl.addLayout(table_layout_vente, stretch=1)

        self._note_vente = QLabel("ℹ️ La TVA collectée, le timbre fiscal, le FODEC et le TCL sont calculés automatiquement")
        vl.addWidget(self._note_vente)

        return w

    # ── Onglet Timbre ─────────────────────────────────────────────────────────
    def _build_timbre_tab(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(20, 20, 20, 20)

        self._note_timbre = QLabel("ℹ️ Le timbre fiscal est automatiquement calculé "
                      "comme la somme des timbres des factures de vente.")
        self._note_timbre.setWordWrap(True)
        vl.addWidget(self._note_timbre)

        box = QGroupBox("Total Timbre Fiscal")
        gl = QGridLayout(box)
        gl.setSpacing(12)
        gl.addWidget(QLabel("Total timbres des factures de vente :"), 0, 0,
                     alignment=Qt.AlignmentFlag.AlignLeft)
        self._timbre_total_lbl = QLabel("0.000 D")
        self._timbre_total_lbl.setStyleSheet(
            "color: #dc3545; font-weight: bold; font-size: 16pt;")
        gl.addWidget(self._timbre_total_lbl, 0, 1,
                     alignment=Qt.AlignmentFlag.AlignLeft)
        vl.addWidget(box)

        btn_recalc = self._btn("🔄 Recalculer le timbre fiscal", "primary",
                               self._recalc_timbre)
        btn_recalc.setFixedWidth(260)
        vl.addWidget(btn_recalc, alignment=Qt.AlignmentFlag.AlignLeft)
        vl.addStretch()

        return w

    # ── Onglet FODEC ──────────────────────────────────────────────────────────
    def _build_fodec_tab(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(20, 12, 20, 12)

        info = QLabel("ℹ️ Le FODEC (Fonds de Développement de la Compétitivité) "
                      "est une taxe de 1% calculée sur certaines opérations.")
        info.setWordWrap(True)
        info.setStyleSheet("color: #0d6efd; font-style: italic; font-size: 10pt;")
        vl.addWidget(info)

        bar = QHBoxLayout()
        bar.addWidget(self._btn("🔄 Recalculer FODEC", "primary", self._recalc_fodec))
        bar.addStretch()
        vl.addLayout(bar)

        # Totaux FODEC
        box = QGroupBox("Total FODEC")
        gl = QGridLayout(box)
        gl.setSpacing(10)
        gl.addWidget(QLabel("Total FODEC du mois :"), 0, 0)
        self._fodec_total_lbl = QLabel("0.000 D")
        self._fodec_total_lbl.setStyleSheet(
            "color: #dc3545; font-weight: bold; font-size: 14pt;")
        gl.addWidget(self._fodec_total_lbl, 0, 1)
        gl.addWidget(QLabel("Base totale FODEC :"), 1, 0)
        self._fodec_base_lbl = QLabel("0.000 D")
        self._fodec_base_lbl.setStyleSheet("color: #0d6efd; font-weight: bold;")
        gl.addWidget(self._fodec_base_lbl, 1, 1)
        vl.addWidget(box)

        # Détail
        det_box = QGroupBox("Détail par facture")
        det_vl = QVBoxLayout(det_box)
        self._fodec_table = self._make_table(FODEC_COLS)
        det_vl.addWidget(self._fodec_table)
        vl.addWidget(det_box, stretch=1)

        return w

    def save_data(self) -> bool:
        """Les modifications sont déjà en DB via les dialogs, on rafraîchit simplement."""
        self.load_data()
        return True

    # ── DB session ────────────────────────────────────────────────────────────
    @contextmanager
    def _db_session(self):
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

    @contextmanager
    def _db_readonly_session(self):
        """
        Session de LECTURE SEULE (sans commit).

        Les attributs déjà chargés (colonnes + relations eager-loadées)
        restent accessibles après la fermeture de la session, ce qui évite
        les DetachedInstanceError sur les relations lazy non chargées.
        """
        session = self.db_manager.get_session()
        if session is None:
            raise RuntimeError("Impossible d'obtenir une session DB")
        try:
            yield session
        finally:
            session.close()

    # ── Système de thème ──────────────────────────────────────────────────────
    def refresh_theme(self):
        """Mise à jour dynamique des styles de l'onglet."""
        self._apply_theme_styles()
        
        # Propagation aux boutons
        btns = [
            self._btn_add_achat, self._btn_edit_achat, self._btn_del_achat,
            self._btn_import_achat, getattr(self, "_btn_sage100_achat", None),
            self._btn_exp_achat, self._btn_pdf_achat, self._btn_print_achat,
            self._btn_add_vente, self._btn_edit_vente, self._btn_del_vente,
            self._btn_detail_vente, self._btn_import_vente, self._btn_sage100_vente,
            self._btn_exp_vente, self._btn_pdf_vente, self._btn_print_vente
        ]
        for b in btns:
            if b is not None and hasattr(b, "_style_type"):
                self._apply_btn_style(b, b._style_type)
        
        # Rafraîchir les tableaux (alternance de lignes + styles)
        for tbl in (self._achat_table, self._vente_table, self._fodec_table):
            self._apply_table_style(tbl)
            tbl.viewport().update()
        if hasattr(self, '_achat_total_table'):
            self._achat_total_table.viewport().update()
        if hasattr(self, '_vente_total_table'):
            self._vente_total_table.viewport().update()
        
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def _apply_theme_styles(self):
        from theme_qt import COLORS
        # GroupBoxes
        gb_qss = f"""
            QGroupBox {{ font-weight: bold; border: 1px solid {COLORS['border']}; 
                        border-radius: 8px; margin-top: 10px; background-color: {COLORS['surface']}; }}
            QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 5px; color: {COLORS['primary']}; }}
        """
        if hasattr(self, '_filter_box_achat'): self._filter_box_achat.setStyleSheet(gb_qss)
        if hasattr(self, '_filter_box_vente'): self._filter_box_vente.setStyleSheet(gb_qss)

        tot_qss = f"""
            QTableWidget {{
                border: 1px solid {COLORS.get('border', '#cbd5e1')};
                border-top: 2px solid #2563eb;
                background-color: {COLORS.get('surface', '#f1f5f9')};
                gridline-color: {COLORS.get('border', '#e2e8f0')};
            }}
        """
        if hasattr(self, '_achat_total_table'): self._achat_total_table.setStyleSheet(tot_qss)
        if hasattr(self, '_vente_total_table'): self._vente_total_table.setStyleSheet(tot_qss)

        # Notes
        note_qss = f"color: {COLORS['primary']}; font-style: italic; font-size: 9pt; background: transparent;"
        if hasattr(self, '_note_achat'): self._note_achat.setStyleSheet(note_qss)
        if hasattr(self, '_note_vente'): self._note_vente.setStyleSheet(note_qss)
        if hasattr(self, '_note_timbre'): self._note_timbre.setStyleSheet(note_qss)
        
        if hasattr(self, '_timbre_total_lbl'):
             self._timbre_total_lbl.setStyleSheet(f"color: {COLORS['primary']}; font-weight: bold; font-size: 16pt; background: transparent;")
        if hasattr(self, '_fodec_total_lbl'):
             self._fodec_total_lbl.setText(self._fodec_total_lbl.text()) # trigger refresh
             self._fodec_total_lbl.setStyleSheet(f"color: {COLORS['primary']}; font-weight: bold; font-size: 14pt; background: transparent;")

    def _apply_btn_style(self, btn, style):
        from theme_qt import COLORS
        colors = {
            "success": (COLORS.get('success', '#198754'), COLORS.get('success_hover', '#157347')),
            "primary": (COLORS['primary'], COLORS['primary_dark']),
            "danger":  (COLORS.get('error', '#dc3545'), COLORS.get('error_hover', '#b02a37')),
            "warning": (COLORS.get('warning', '#F59E0B'), COLORS.get('warning_hover', '#D97706')),
            "info":    (COLORS.get('info', '#3B82F6'), COLORS.get('info_hover', '#2563EB')),
            "secondary": (COLORS.get('text_secondary', '#64748B'), COLORS.get('text_primary', '#334155')),
        }
        bg, hover = colors.get(style, (COLORS['border'], COLORS['surface_hover']))
        text_color = "white"
        btn.setStyleSheet(
            f"QPushButton {{ background:{bg}; color:{text_color}; border-radius:6px; padding:6px 16px; font-weight:600; border:none; }}"
            f"QPushButton:hover {{ background:{hover}; }}"
        )
        btn._style_type = style

    def _btn(self, label: str, style: str, slot: Callable) -> QPushButton:
        from i18n import tr
        b = QPushButton(tr(label))
        self._apply_btn_style(b, style)
        b.clicked.connect(slot)
        return b

    @staticmethod
    def _safe_societe_name(decl) -> str:
        """Nom de société nettoyé (sans caractères interdits dans un nom de
        fichier), tronqué, pour préfixer les fichiers exportés."""
        nom = "societe"
        try:
            if decl and hasattr(decl, 'societe') and decl.societe:
                nom = decl.societe.raison_sociale or "societe"
        except Exception:
            nom = "societe"
        nom = "".join(c if c.isalnum() or c in " -_" else "" for c in nom)
        return nom.strip().replace(" ", "_")[:30] or "societe"

    @staticmethod
    def _apply_table_style(t: MultiSortTableWidget) -> None:
        t.setStyleSheet(f"""
            QTableWidget {{
                border: 1px solid {COLORS['border']};
                background: {COLORS['bg']};
                selection-background-color: #2563eb;
                selection-color: #ffffff;
            }}
            QTableWidget::item:selected {{
                background-color: #2563eb !important;
                color: #ffffff !important;
            }}
            QTableWidget::item:selected:active {{
                background-color: #2563eb !important;
                color: #ffffff !important;
            }}
            QTableWidget::item:selected:!active {{
                background-color: #2563eb !important;
                color: #ffffff !important;
            }}
            QHeaderView::section {{
                background:{COLORS['surface']};
                font-weight:bold; 
                padding:4px;
                border:1px solid {COLORS['border']};
                color: {COLORS['text_secondary']};
            }}
            QScrollBar:vertical {{
                background: {COLORS['surface_alt']};
                width: 12px;
                border-radius: 6px;
                margin: 0px;
            }}
            QScrollBar::handle:vertical {{
                background: {COLORS['text_muted']};
                min-height: 24px;
                border-radius: 5px;
                margin: 1px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: {COLORS['primary']};
            }}
            QScrollBar::handle:vertical:pressed {{
                background: {COLORS['primary_dark']};
            }}
            QScrollBar::add-line:vertical,
            QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
            QScrollBar::add-page:vertical,
            QScrollBar::sub-page:vertical {{
                background: none;
            }}
        """)

    @classmethod
    def _make_table(cls, cols: list) -> MultiSortTableWidget:
        raw_headers = [c[0] for c in cols]
        t = MultiSortTableWidget(0, len(cols), raw_headers)
        t.set_raw_headers(raw_headers)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        # Scroll fluide au pixel + auto-scroll vers la ligne sélectionnée
        t.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        t.setAutoScroll(True)
        t.setAlternatingRowColors(True)
        t.verticalHeader().setVisible(False)
        t.horizontalHeader().setStretchLastSection(True)

        # Barre de défilement vertical toujours visible & stylisée
        t.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)

        for i, (_, width, align) in enumerate(cols):
            t.setColumnWidth(i, width)

        # Assurer que la sélection reste vivement visible même sans le focus
        pal = t.palette()
        highlight_blue = QColor("#2563eb")
        highlight_text = QColor("#ffffff")
        pal.setColor(QPalette.ColorGroup.Active, QPalette.ColorRole.Highlight, highlight_blue)
        pal.setColor(QPalette.ColorGroup.Active, QPalette.ColorRole.HighlightedText, highlight_text)
        pal.setColor(QPalette.ColorGroup.Inactive, QPalette.ColorRole.Highlight, highlight_blue)
        pal.setColor(QPalette.ColorGroup.Inactive, QPalette.ColorRole.HighlightedText, highlight_text)
        t.setPalette(pal)

        cls._apply_table_style(t)
        return t

    @staticmethod
    def _parse_qdate(d_val) -> Optional[QDate]:
        """Convertit de manière défensive diverses représentations de date en QDate."""
        if not d_val:
            return None
        if isinstance(d_val, QDate):
            return d_val if d_val.isValid() else None
        if hasattr(d_val, 'year') and hasattr(d_val, 'month') and hasattr(d_val, 'day'):
            try:
                return QDate(int(d_val.year), int(d_val.month), int(d_val.day))
            except (ValueError, TypeError):
                return None
        if isinstance(d_val, str):
            s = d_val.strip()
            qd = QDate.fromString(s, "dd/MM/yyyy")
            if qd.isValid():
                return qd
            qd = QDate.fromString(s, "yyyy-MM-dd")
            if qd.isValid():
                return qd
            parts = s.replace("-", "/").split("/")
            if len(parts) == 3:
                try:
                    if len(parts[0]) == 4:
                        return QDate(int(parts[0]), int(parts[1]), int(parts[2]))
                    return QDate(int(parts[2]), int(parts[1]), int(parts[0]))
                except (ValueError, TypeError):
                    pass
        return None

    @staticmethod
    def _strip_accents(s: str) -> str:
        """Supprime les accents et convertit en minuscules pour une recherche tolérante."""
        if not s:
            return ""
        nfkd = unicodedata.normalize('NFKD', s)
        return "".join(c for c in nfkd if not unicodedata.combining(c)).lower()

    @staticmethod
    def _item(text: str, align=Qt.AlignmentFlag.AlignLeft, is_numeric=False) -> QTableWidgetItem:
        """Crée un item avec support du tri numérique."""
        item = NumericTableWidgetItem(text, is_numeric)
        item.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        return item

    @staticmethod
    def _make_total_table(main_table: QTableWidget, cols: list) -> tuple[QTableWidget, QWidget]:
        """Crée une table de totaux synchronisée sous la table principale."""
        tot_table = QTableWidget(1, len(cols))
        tot_table.verticalHeader().setVisible(False)
        tot_table.horizontalHeader().setVisible(False)
        tot_table.setFixedHeight(28)
        tot_table.setRowHeight(0, 26)
        tot_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        tot_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        tot_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        tot_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tot_table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tot_table.horizontalHeader().setStretchLastSection(main_table.horizontalHeader().stretchLastSection())

        for i, (_, width, _) in enumerate(cols):
            tot_table.setColumnWidth(i, width)

        # Synchroniser le redimensionnement des colonnes
        main_table.horizontalHeader().sectionResized.connect(
            lambda idx, old_w, new_w: tot_table.setColumnWidth(idx, new_w)
        )
        # Synchroniser le défilement horizontal
        main_table.horizontalScrollBar().valueChanged.connect(
            tot_table.horizontalScrollBar().setValue
        )
        tot_table.horizontalScrollBar().valueChanged.connect(
            main_table.horizontalScrollBar().setValue
        )

        from theme_qt import COLORS
        tot_table.setStyleSheet(f"""
            QTableWidget {{
                border: 1px solid {COLORS.get('border', '#cbd5e1')};
                border-top: 2px solid #2563eb;
                background-color: {COLORS.get('surface', '#f1f5f9')};
                gridline-color: {COLORS.get('border', '#e2e8f0')};
            }}
        """)

        container = QWidget()
        cl = QHBoxLayout(container)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(tot_table)

        v_spacer = QWidget()
        v_spacer.setFixedWidth(0)
        cl.addWidget(v_spacer)

        def sync_v_spacer(min_val, max_val):
            # La scrollbar verticale est toujours visible : on réserve toujours sa largeur
            v_spacer.setFixedWidth(main_table.verticalScrollBar().width())

        main_table.verticalScrollBar().rangeChanged.connect(sync_v_spacer)
        # Initialiser immédiatement la largeur de l'espaceur
        from PySide6.QtCore import QTimer as _QTimer
        _QTimer.singleShot(0, lambda: v_spacer.setFixedWidth(main_table.verticalScrollBar().width()))

        return tot_table, container

    def _update_achat_totals(self):
        """Met à jour les totaux des colonnes visibles pour les factures d'achat."""
        if not hasattr(self, '_achat_total_table') or not hasattr(self, '_achat_table'):
            return
        t_main = self._achat_table
        t_tot = self._achat_total_table

        visible_rows = [r for r in range(t_main.rowCount()) if not t_main.isRowHidden(r)]
        visible_count = len(visible_rows)

        # Indices des colonnes numériques d'achat (Base 0% à Total TTC)
        numeric_col_indices = {4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14}

        col_sums = {c: 0.0 for c in numeric_col_indices}
        for r in visible_rows:
            it0 = t_main.item(r, 0)
            is_avoir = bool(it0.data(Qt.ItemDataRole.UserRole + 2)) if it0 else False
            for c in numeric_col_indices:
                it = t_main.item(r, c)
                if it and it.text().strip():
                    try:
                        abs_val = abs(float(it.text().strip().replace(" ", "").replace(",", ".")))
                        # Point 5 : Col 13 est le timbre (s'ajoute toujours), les autres montants d'un avoir sont soustraits
                        sign = 1 if (not is_avoir or c == 13) else -1
                        col_sums[c] += sign * abs_val
                    except ValueError:
                        pass

        from PySide6.QtGui import QFont, QColor, QBrush
        font_bold = QFont()
        font_bold.setBold(True)
        from theme_qt import COLORS
        text_color = QColor(COLORS.get('text_primary', '#0f172a'))
        accent_color = QColor(COLORS.get('primary', '#1e3a8a'))
        muted_color = QColor(COLORS.get('text_secondary', '#64748b'))

        for c in range(len(ACHAT_COLS)):
            if c in numeric_col_indices:
                val_str = f"{col_sums[c]:.3f}"
                item = QTableWidgetItem(val_str)
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                item.setForeground(QBrush(text_color))
            elif c == 0:
                item = QTableWidgetItem(str(visible_count))
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                item.setForeground(QBrush(muted_color))
                item.setToolTip(f"{visible_count} facture(s) affichée(s)")
            elif c == 3:
                item = QTableWidgetItem("TOTAL :")
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                item.setForeground(QBrush(accent_color))
            else:
                item = QTableWidgetItem("")

            item.setFont(font_bold)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            t_tot.setItem(0, c, item)

    def _update_vente_totals(self):
        """Met à jour les totaux des colonnes visibles pour les factures de vente."""
        if not hasattr(self, '_vente_total_table') or not hasattr(self, '_vente_table'):
            return
        t_main = self._vente_table
        t_tot = self._vente_total_table

        visible_rows = [r for r in range(t_main.rowCount()) if not t_main.isRowHidden(r)]
        visible_count = len(visible_rows)

        # Indices des colonnes numériques de vente (Timbre col 3 à Total TTC col 19)
        numeric_col_indices = set(range(3, 20))

        col_sums = {c: 0.0 for c in numeric_col_indices}
        for r in visible_rows:
            it0 = t_main.item(r, 0)
            is_avoir = bool(it0.data(Qt.ItemDataRole.UserRole + 2)) if it0 else False
            for c in numeric_col_indices:
                it = t_main.item(r, c)
                if it and it.text().strip():
                    try:
                        abs_val = abs(float(it.text().strip().replace(" ", "").replace(",", ".")))
                        # Point 5 : Tous les montants d'un avoir sont soustraits sauf le timbre (col 3) qui s'ajoute
                        sign = 1 if (not is_avoir or c == 3) else -1
                        col_sums[c] += sign * abs_val
                    except ValueError:
                        pass

        from PySide6.QtGui import QFont, QColor, QBrush
        font_bold = QFont()
        font_bold.setBold(True)
        from theme_qt import COLORS
        text_color = QColor(COLORS.get('text_primary', '#0f172a'))
        accent_color = QColor(COLORS.get('primary', '#1e3a8a'))
        muted_color = QColor(COLORS.get('text_secondary', '#64748b'))

        for c in range(len(VENTE_COLS)):
            if c in numeric_col_indices:
                val_str = f"{col_sums[c]:.3f}"
                item = QTableWidgetItem(val_str)
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                item.setForeground(QBrush(text_color))
            elif c == 0:
                item = QTableWidgetItem(str(visible_count))
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                item.setForeground(QBrush(muted_color))
                item.setToolTip(f"{visible_count} facture(s) affichée(s)")
            elif c == 2:
                item = QTableWidgetItem("TOTAL :")
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                item.setForeground(QBrush(accent_color))
            else:
                item = QTableWidgetItem("")

            item.setFont(font_bold)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            t_tot.setItem(0, c, item)

    # ── Chargement données ───────────────────────────────────────────────────
    def load_data(self, declaration=None):
        """Appelé par MainWindowQt lors de declaration_loaded."""
        if declaration is None:
            declaration = self.get_current_declaration()
        if not declaration:
            return

        try:
            from models import DeclarationMensuelle
            with self._db_session() as session:
                from sqlalchemy.orm import selectinload
                decl = (session.query(DeclarationMensuelle)
                        .options(selectinload(DeclarationMensuelle.factures_achat),
                                 selectinload(DeclarationMensuelle.factures_vente))
                        .filter_by(id=declaration.id).first())
                if not decl:
                    return

                # Init default dates in filters to current declaration month bounds (uniquement lors du changement de période)
                from PySide6.QtCore import QDate
                import calendar
                y, m = decl.annee, decl.mois
                _, last_day = calendar.monthrange(y, m)
                start_date = QDate(y, m, 1)
                end_date = QDate(y, m, last_day)
                
                curr_period = (decl.id, decl.annee, decl.mois)
                if getattr(self, '_last_decl_period', None) != curr_period:
                    self._last_decl_period = curr_period
                    if not self._chk_date_achat.isChecked():
                        self._date_debut_achat.blockSignals(True)
                        self._date_fin_achat.blockSignals(True)
                        self._date_debut_achat.setDate(start_date)
                        self._date_fin_achat.setDate(end_date)
                        self._date_debut_achat.blockSignals(False)
                        self._date_fin_achat.blockSignals(False)
                    if not self._chk_date_vente.isChecked():
                        self._date_debut_vente.blockSignals(True)
                        self._date_fin_vente.blockSignals(True)
                        self._date_debut_vente.setDate(start_date)
                        self._date_fin_vente.setDate(end_date)
                        self._date_debut_vente.blockSignals(False)
                        self._date_fin_vente.blockSignals(False)

                self._load_achat(decl.factures_achat)
                self._load_vente(decl.factures_vente)
                self._load_timbre(decl.factures_vente)
                self._load_fodec(session, declaration.id, decl.factures_vente)
        except Exception as e:
            logger.error(f"FacturesTabQt.load_data: {e}")
            import traceback; traceback.print_exc()

    def _load_achat(self, factures):
        t = self._achat_table
        prev_ids = set(self._selected_ids(t))
        t.setSortingEnabled(False)
        t.setUpdatesEnabled(False)
        t.blockSignals(True)
        try:
            t.setRowCount(0)
            
            # Trier les factures par ordre numérique et mémoriser pour navigation
            sorted_factures = sorted(factures, key=lambda x: x.ordre or 0)
            self._sorted_achats = list(sorted_factures)
            
            for f in sorted_factures:
                r = t.rowCount()
                t.insertRow(r)
                qd = self._parse_qdate(f.date_facture)
                date_str = qd.toString("dd/MM/yyyy") if (qd and qd.isValid()) else ""
                is_avoir   = getattr(f, 'type_facture', 'Normal') == 'Avoir'
                is_exonere = getattr(f, 'is_exonere', False)
                is_rs_ok   = bool(getattr(f, 'is_rapproche_tej', False))
                type_display = f"{f.type_achat or ''} {'[AVOIR]' if is_avoir else ''}".strip()
                if is_rs_ok:
                    type_display = f"{type_display} [RS ✓]".strip()
                values = [
                    str(f.ordre or 0),
                    f.fournisseur or "",
                    f.facture_numero or "",
                    date_str,
                    f"{getattr(f,'base_0',0) or 0:.3f}",
                    f"{getattr(f,'base_7',0) or 0:.3f}",
                    f"{getattr(f,'tva_7',0) or 0:.3f}",
                    f"{getattr(f,'base_13',0) or 0:.3f}",
                    f"{getattr(f,'tva_13',0) or 0:.3f}",
                    f"{getattr(f,'base_19',0) or 0:.3f}",
                    f"{getattr(f,'tva_19',0) or 0:.3f}",
                    f"{f.total_ht or 0:.3f}",
                    f"{f.total_tva or 0:.3f}",
                    f"{f.timbre or 0:.3f}",
                    f"{f.total_ttc or 0:.3f}",
                    type_display,
                    "✓" if is_exonere    else "",
                    "⊘" if getattr(f, 'is_suspension',    False) else "",
                    "●" if getattr(f, 'is_non_assujetti', False)
                           and not getattr(f, 'is_exonere', False)
                           and not getattr(f, 'is_suspension', False)
                           and (getattr(f, 'base_0', 0) or 0) > 0 else "",
                ]
                for c, (val, (_, _, align)) in enumerate(zip(values, ACHAT_COLS)):
                    is_numeric = (c == 0)
                    item = self._item(val, align, is_numeric)
                    if is_avoir:
                        from PySide6.QtGui import QColor, QBrush
                        item.setForeground(QBrush(QColor("#c0392b")))
                        font = item.font(); font.setItalic(True); item.setFont(font)
                    elif is_rs_ok and c == 15:
                        from PySide6.QtGui import QColor, QBrush
                        item.setForeground(QBrush(QColor("#059669")))
                        item.setToolTip("Retenue à la source TEJ rapprochée et validée")
                    t.setItem(r, c, item)
                it0 = t.item(r, 0)
                if it0 is not None:
                    it0.setData(Qt.ItemDataRole.UserRole, f.id)
                    if qd and qd.isValid():
                        it0.setData(Qt.ItemDataRole.UserRole + 1, qd)
                    it0.setData(Qt.ItemDataRole.UserRole + 2, is_avoir)
        finally:
            t.setSortingEnabled(True)
            t.blockSignals(False)
            t.setUpdatesEnabled(True)

        if prev_ids:
            sel_model = t.selectionModel()
            last_selected_index = None
            for r in range(t.rowCount()):
                it0 = t.item(r, 0)
                if it0 and it0.data(Qt.ItemDataRole.UserRole) in prev_ids:
                    idx = t.model().index(r, 0)
                    sel_model.select(
                        idx,
                        QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
                    )
                    if last_selected_index is None:
                        last_selected_index = idx
            # Synchroniser currentIndex pour que moveCursor / currentRow() soit fiable
            if last_selected_index is not None:
                sel_model.setCurrentIndex(last_selected_index, QItemSelectionModel.SelectionFlag.NoUpdate)
        self._update_achat_totals()
        self._update_achat_buttons()
        self._filter_achat()

    def _load_vente(self, factures):
        t = self._vente_table
        prev_ids = set(self._selected_ids(t))
        t.setSortingEnabled(False)
        t.setUpdatesEnabled(False)
        t.blockSignals(True)
        try:
            t.setRowCount(0)
            
            # Trier les factures par ordre numérique et mémoriser pour navigation
            sorted_factures = sorted(factures, key=lambda x: x.ordre or 0)
            self._sorted_ventes = list(sorted_factures)
            
            for f in sorted_factures:
                r = t.rowCount()
                t.insertRow(r)
                values = [
                    str(f.ordre or 0),
                    f.client or "",
                    f.facture_numero or "",
                    f"{f.timbre or 0:.3f}",
                    f"{f.base_7 or 0:.3f}",    f"{f.tva_7 or 0:.3f}",
                    f"{f.base_13 or 0:.3f}",   f"{f.tva_13 or 0:.3f}",
                    f"{f.base_19 or 0:.3f}",   f"{f.tva_19 or 0:.3f}",
                    f"{f.base_7_5 or 0:.3f}",  f"{f.tva_7_5 or 0:.3f}",
                    f"{f.base_15 or 0:.3f}",   f"{f.tva_15 or 0:.3f}",
                    f"{f.base_22_5 or 0:.3f}", f"{f.tva_22_5 or 0:.3f}",
                    f"{f.fodec or 0:.3f}",
                    f"{(float(getattr(f, 'ventes_export', 0) or 0) + float(getattr(f, 'ventes_suspens', 0) or 0) + float(getattr(f, 'base_vente_sp', 0) or 0)):.3f}",
                    f"{f.total_ht or 0:.3f}",
                    f"{f.total_ttc or 0:.3f}",
                ]
                for c, (val, (_, _, align)) in enumerate(zip(values, VENTE_COLS)):
                    is_numeric = (c == 0)
                    item = self._item(val, align, is_numeric)
                    if getattr(f, 'type_facture', 'Normal') == 'Avoir':
                        from PySide6.QtGui import QColor, QBrush
                        item.setForeground(QBrush(QColor("#c0392b")))
                        font = item.font(); font.setItalic(True); item.setFont(font)
                    t.setItem(r, c, item)
                it0 = t.item(r, 0)
                if it0 is not None:
                    it0.setData(Qt.ItemDataRole.UserRole, f.id)
                    qd = self._parse_qdate(f.date_facture)
                    if qd and qd.isValid():
                        it0.setData(Qt.ItemDataRole.UserRole + 1, qd)
                    it0.setData(Qt.ItemDataRole.UserRole + 2, getattr(f, 'type_facture', 'Normal') == 'Avoir')
        finally:
            t.setSortingEnabled(True)
            t.blockSignals(False)
            t.setUpdatesEnabled(True)

        if prev_ids:
            sel_model = t.selectionModel()
            last_selected_index = None
            for r in range(t.rowCount()):
                it0 = t.item(r, 0)
                if it0 and it0.data(Qt.ItemDataRole.UserRole) in prev_ids:
                    idx = t.model().index(r, 0)
                    sel_model.select(
                        idx,
                        QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
                    )
                    if last_selected_index is None:
                        last_selected_index = idx
            # Synchroniser currentIndex pour que moveCursor / currentRow() soit fiable
            if last_selected_index is not None:
                sel_model.setCurrentIndex(last_selected_index, QItemSelectionModel.SelectionFlag.NoUpdate)
        self._update_vente_totals()
        self._update_vente_buttons()
        self._filter_vente()

    def _load_timbre(self, factures_vente):
        total = sum(f.timbre or 0 for f in factures_vente)
        self._timbre_total_lbl.setText(f"{total:.3f} D")

    def _load_fodec(self, session, declaration_id, factures_vente):
        try:
            from models import AutresTaxesCA
            taxe = session.query(AutresTaxesCA).filter_by(
                declaration_id=declaration_id, code=1).first()
            if taxe:
                self._fodec_total_lbl.setText(f"{taxe.montant or 0:.3f} D")
                self._fodec_base_lbl.setText(f"{taxe.base or 0:.3f} D")
            else:
                self._fodec_total_lbl.setText("0.000 D")
                self._fodec_base_lbl.setText("0.000 D")

            t = self._fodec_table
            t.setSortingEnabled(False)
            t.setRowCount(0)
            for f in factures_vente:
                if abs(f.fodec or 0) > 0 or abs(f.base_fodec or 0) > 0:
                    r = t.rowCount()
                    t.insertRow(r)
                    for c, (val, (_, _, align)) in enumerate(zip([
                        f.facture_numero or "",
                        f.client or "",
                        f"{f.base_fodec or 0:.3f}",
                        "1%",
                        f"{f.fodec or 0:.3f}",
                    ], FODEC_COLS)):
                        t.setItem(r, c, self._item(val, align))
            t.setSortingEnabled(True)
        except Exception as e:
            logger.error(f"_load_fodec: {e}")

    # ── Sélection courante ────────────────────────────────────────────────────
    def _selected_ids(self, table: QTableWidget) -> list[int]:
        """Retourne la liste dédupliquée et ordonnée des IDs de toutes les factures sélectionnées.
        Utilise selectedRows() (1 index par ligne) plutôt que selectedItems() (N×colonnes)."""
        ids: list[int] = []
        for idx in table.selectionModel().selectedRows():
            it0 = table.item(idx.row(), 0)
            if it0 is not None:
                fid = it0.data(Qt.ItemDataRole.UserRole)
                if fid is not None:
                    ids.append(fid)
        return ids

    def _selected_id(self, table: QTableWidget) -> Optional[int]:
        """Retourne l'ID de la première facture sélectionnée (ou None si aucune)."""
        ids = self._selected_ids(table)
        if ids:
            return ids[0]
        current_row = table.currentRow()
        if current_row >= 0:
            item = table.item(current_row, 0)
            if item:
                return item.data(Qt.ItemDataRole.UserRole)
        return None

    @Slot()
    def _reset_filter_achat(self):
        """Réinitialise tous les filtres d'achat."""
        self._search_achat.clear()
        self._chk_date_achat.setChecked(False)
        if hasattr(self, '_chk_montant_achat'):
            self._chk_montant_achat.setChecked(False)
        self._montant_min_achat.setValue(0)
        self._montant_max_achat.setValue(999999999)
        self._filter_achat()

    @Slot()
    def _reset_filter_vente(self):
        """Réinitialise tous les filtres de vente."""
        self._search_vente.clear()
        self._chk_date_vente.setChecked(False)
        if hasattr(self, '_chk_montant_vente'):
            self._chk_montant_vente.setChecked(False)
        self._montant_min_vente.setValue(0)
        self._montant_max_vente.setValue(999999999)
        self._filter_vente()

    @Slot()
    def _filter_achat(self):
        raw_text = self._search_achat.text().strip()
        text_norm = self._strip_accents(raw_text)
        filter_date = self._chk_date_achat.isChecked()
        start_date = self._date_debut_achat.date()
        end_date = self._date_fin_achat.date()
        if start_date > end_date:
            d_start, d_end = end_date, start_date
        else:
            d_start, d_end = start_date, end_date

        filter_amount = getattr(self, '_chk_montant_achat', None) and self._chk_montant_achat.isChecked()
        min_amount = self._montant_min_achat.value()
        max_amount = self._montant_max_achat.value()
        eff_min = min(min_amount, max_amount)
        eff_max = max(min_amount, max_amount)

        ttc_idx = next((i for i, c in enumerate(ACHAT_COLS) if c[0] == "Total TTC"), 14)
        tokens = text_norm.split()

        visible_count = 0
        total_count = self._achat_table.rowCount()

        for r in range(total_count):
            # 1. Filtre Texte (insensible aux accents et à la casse)
            text_match = True
            if tokens:
                row_parts = []
                for c in range(self._achat_table.columnCount()):
                    it = self._achat_table.item(r, c)
                    if it and it.text():
                        row_parts.append(it.text())
                row_str = self._strip_accents(" ".join(row_parts))
                text_match = all(tok in row_str for tok in tokens)

            # 2. Filtre Montant
            amount_match = True
            if filter_amount:
                ttc_item = self._achat_table.item(r, ttc_idx)
                if ttc_item and ttc_item.text().strip():
                    try:
                        clean_str = ttc_item.text().strip().replace(" ", "").replace("\xa0", "").replace(",", ".")
                        val = float(clean_str)
                        amount_match = (eff_min <= val <= eff_max) or (eff_min <= abs(val) <= eff_max)
                    except ValueError:
                        amount_match = False
                else:
                    amount_match = False

            # 3. Filtre Date
            date_match = True
            if filter_date:
                it0 = self._achat_table.item(r, 0)
                qd = it0.data(Qt.ItemDataRole.UserRole + 1) if it0 else None
                if not (isinstance(qd, QDate) and qd.isValid()):
                    date_item = self._achat_table.item(r, 3)
                    if date_item and date_item.text():
                        qd = self._parse_qdate(date_item.text())
                if isinstance(qd, QDate) and qd.isValid():
                    date_match = (d_start <= qd <= d_end)
                else:
                    date_match = False

            is_match = (text_match and amount_match and date_match)
            self._achat_table.setRowHidden(r, not is_match)
            if is_match:
                visible_count += 1

        if hasattr(self, '_lbl_count_achat'):
            self._lbl_count_achat.setText(f"📋 {visible_count} / {total_count} facture(s)")
        self._update_achat_totals()
        self._update_achat_buttons()

    @Slot()
    def _filter_vente(self):
        raw_text = self._search_vente.text().strip()
        text_norm = self._strip_accents(raw_text)
        filter_date = self._chk_date_vente.isChecked()
        start_date = self._date_debut_vente.date()
        end_date = self._date_fin_vente.date()
        if start_date > end_date:
            d_start, d_end = end_date, start_date
        else:
            d_start, d_end = start_date, end_date

        filter_amount = getattr(self, '_chk_montant_vente', None) and self._chk_montant_vente.isChecked()
        min_amount = self._montant_min_vente.value()
        max_amount = self._montant_max_vente.value()
        eff_min = min(min_amount, max_amount)
        eff_max = max(min_amount, max_amount)

        ttc_idx = next((i for i, c in enumerate(VENTE_COLS) if c[0] == "Total TTC"), 19)
        tokens = text_norm.split()

        visible_count = 0
        total_count = self._vente_table.rowCount()

        for r in range(total_count):
            # 1. Filtre Texte
            text_match = True
            if tokens:
                row_parts = []
                for c in range(self._vente_table.columnCount()):
                    it = self._vente_table.item(r, c)
                    if it and it.text():
                        row_parts.append(it.text())
                row_str = self._strip_accents(" ".join(row_parts))
                text_match = all(tok in row_str for tok in tokens)

            # 2. Filtre Montant
            amount_match = True
            if filter_amount:
                ttc_item = self._vente_table.item(r, ttc_idx)
                if ttc_item and ttc_item.text().strip():
                    try:
                        clean_str = ttc_item.text().strip().replace(" ", "").replace("\xa0", "").replace(",", ".")
                        val = float(clean_str)
                        amount_match = (eff_min <= val <= eff_max) or (eff_min <= abs(val) <= eff_max)
                    except ValueError:
                        amount_match = False
                else:
                    amount_match = False

            # 3. Filtre Date
            date_match = True
            if filter_date:
                it0 = self._vente_table.item(r, 0)
                qd = it0.data(Qt.ItemDataRole.UserRole + 1) if it0 else None
                if isinstance(qd, QDate) and qd.isValid():
                    date_match = (d_start <= qd <= d_end)
                else:
                    date_match = False

            is_match = (text_match and amount_match and date_match)
            self._vente_table.setRowHidden(r, not is_match)
            if is_match:
                visible_count += 1

        if hasattr(self, '_lbl_count_vente'):
            self._lbl_count_vente.setText(f"📋 {visible_count} / {total_count} facture(s)")
        self._update_vente_totals()
        self._update_vente_buttons()

    # ── Impression dynamiques (Vues filtrées) ──────────────────────────────────
    @Slot()
    def _print_table_achat(self):
        self._print_table_view(self._achat_table, "Liste des Factures d'Achat")

    @Slot()
    def _print_table_vente(self):
        self._print_table_view(self._vente_table, "Liste des Factures de Vente")

    def _generate_table_html(self, table, title: str) -> str:
        """Génère le code HTML complet pour l'impression ou l'export PDF du tableau.
        Règle : Seules les colonnes des taxes majorées (7.5%, 15%, 22.5%) sont masquées si elles sont vides.
        Toutes les autres colonnes restent affichées avec une répartition proportionnelle soignée.
        """
        decl = self.get_current_declaration()
        societe_nom = decl.societe.raison_sociale if decl and decl.societe else "N/A"
        periode_str = f"{decl.mois:02d}/{decl.annee}" if decl else "N/A"

        visible_rows = [r for r in range(table.rowCount()) if not table.isRowHidden(r)]
        visible_count = len(visible_rows)

        # Identification des colonnes à afficher.
        # RÈGLE : Ne supprimer QUE les colonnes des taxes majorées si elles sont vides/nulles.
        # Toutes les autres colonnes restent toujours visibles.
        TAXES_MAJOREES = {
            "base 7.5%", "tva 7.5%", "base 7,5%", "tva 7,5%",
            "base 15%", "tva 15%",
            "base 22.5%", "tva 22.5%", "base 22,5%", "tva 22,5%"
        }

        # Poids relatifs pour le calcul des largeurs de colonnes en %
        COLUMN_WEIGHTS = {
            "ordre": 3.2,
            "n°": 3.2,
            "fournisseur": 13.5,
            "client": 13.5,
            "facture": 8.5,
            "facture n°": 8.5,
            "date": 7.0,
            "base 0%": 4.8,
            "base 7%": 4.8,
            "tva 7%": 4.5,
            "base 13%": 4.8,
            "tva 13%": 4.5,
            "base 19%": 4.8,
            "tva 19%": 4.5,
            "base 7.5%": 4.8,
            "tva 7.5%": 4.5,
            "base 15%": 4.8,
            "tva 15%": 4.5,
            "base 22.5%": 4.8,
            "tva 22.5%": 4.5,
            "timbre": 4.0,
            "fodec": 4.5,
            "exonéré": 4.5,
            "exonere": 4.5,
            "total ht": 6.5,
            "total tva": 5.8,
            "total ttc": 7.0,
            "type": 7.5,
            "exo": 2.5,
            "sus": 2.5,
            "n.a.": 2.5,
        }

        active_cols = []
        for c in range(table.columnCount()):
            if table.isColumnHidden(c):
                continue
            header_item = table.horizontalHeaderItem(c)
            header_text = header_item.text().strip() if header_item else ""
            ht_lower = header_text.lower()

            is_numeric = any(x in ht_lower for x in [
                "base", "tva", "total", "timbre", "fodec", "export",
                "exonéré", "exonere", "assiette", "montant"
            ])

            is_taxe_majoree = ht_lower in TAXES_MAJOREES or any(
                t in ht_lower for t in ["7.5", "7,5", "15%", "22.5", "22,5", "major"]
            )

            # Calcul de la somme et vérification si la colonne a des données non nulles
            col_has_data = False
            col_sum = 0.0
            for r in visible_rows:
                item = table.item(r, c)
                txt = (item.text() if item else "").strip()
                if not txt:
                    continue
                if is_numeric:
                    try:
                        clean_val = txt.replace(" ", "").replace(",", ".")
                        val = abs(float(clean_val))
                        if val > 1e-4:
                            col_has_data = True
                        it0 = table.item(r, 0)
                        is_avoir = bool(it0.data(Qt.ItemDataRole.UserRole + 2)) if it0 else False
                        sign = 1 if (not is_avoir or "timbre" in ht_lower) else -1
                        col_sum += sign * val
                    except ValueError:
                        if txt not in ("-", "0", "0.0", "0.00", "0.000"):
                            col_has_data = True
                else:
                    if txt not in ("-", "", "None"):
                        col_has_data = True

            # Seules les taxes majorées sont supprimées si elles sont vides.
            # Toutes les autres colonnes restent TOUJOURS affichées.
            if is_taxe_majoree and not col_has_data:
                continue

            weight = COLUMN_WEIGHTS.get(ht_lower, 5.0)
            active_cols.append({
                "col_idx": c,
                "header": header_text,
                "is_numeric": is_numeric,
                "sum": col_sum,
                "weight": weight
            })

        # Normalisation exacte des largeurs en pourcentage
        total_weight = sum(col["weight"] for col in active_cols) or 1.0
        for col in active_cols:
            col["width_pct"] = f"{(col['weight'] / total_weight) * 100:.1f}%"

        num_cols = max(1, len(active_cols))
        if num_cols >= 18:
            font_size = "5.2pt"
            th_padding = "4px 2px"
            td_padding = "3px 2px"
        elif num_cols >= 13:
            font_size = "6.0pt"
            th_padding = "5px 3px"
            td_padding = "3px 3px"
        else:
            font_size = "6.8pt"
            th_padding = "5px 4px"
            td_padding = "4px 4px"

        html = f"""
        <html>
        <head>
        <style>
            body {{ font-family: 'Segoe UI', Arial, sans-serif; font-size: 8pt; margin: 0; }}
            .header-box {{ text-align: center; margin-bottom: 8px; border-bottom: 2px solid #2563eb; padding-bottom: 5px; }}
            .header-box h2 {{ margin: 0; color: #1e3a8a; font-size: 13pt; font-weight: bold; letter-spacing: 0.5px; }}
            .header-box .meta {{ margin-top: 3px; color: #475569; font-size: 8pt; font-weight: 500; }}
            table.main-table {{ width: 100%; border-collapse: collapse; margin-top: 5px; }}
            table.main-table th {{
                padding: {th_padding};
                font-size: {font_size};
                background-color: #2c3e50;
                color: #ffffff;
                font-weight: bold;
                border: 0.5pt solid #475569;
            }}
            table.main-table td {{
                padding: {td_padding};
                font-size: {font_size};
                border: 0.5pt solid #cbd5e1;
            }}
            .recap-title {{ color: #1e3a8a; font-size: 9.5pt; font-weight: bold; margin-bottom: 4px; margin-top: 10px; }}
            table.recap-table {{ border-collapse: collapse; border: 0.5pt solid #94a3b8; font-size: 6.8pt; }}
            table.recap-table th {{ background-color: #2c3e50; color: #ffffff; padding: 4px 6px; font-weight: bold; border: 0.5pt solid #475569; }}
            table.recap-table td {{ padding: 3px 6px; border: 0.5pt solid #cbd5e1; }}
        </style>
        </head>
        <body>
            <div class="header-box">
                <h2>{title}</h2>
                <div class="meta">
                    Société : <strong style="color: #0f172a;">{societe_nom}</strong> &nbsp;|&nbsp;
                    Période : <strong style="color: #0f172a;">{periode_str}</strong>
                </div>
            </div>
            <table class="main-table" border="1" cellspacing="0" cellpadding="2" width="100%">
                <thead><tr>
        """

        for col in active_cols:
            w_str = col["width_pct"]
            ht = col["header"].lower()
            if any(x in ht for x in ["client", "fournisseur"]):
                align = "left"
                nowrap = ""
            elif col["is_numeric"]:
                align = "right"
                nowrap = "white-space: nowrap;"
            elif any(x in ht for x in ["ordre", "n°", "date", "exo", "sus", "n.a."]):
                align = "center"
                nowrap = "white-space: nowrap;"
            elif "facture" in ht:
                align = "left"
                nowrap = "white-space: nowrap;"
            else:
                align = "left"
                nowrap = ""
            html += f'<th width="{w_str}" style="text-align: {align}; {nowrap}">{col["header"]}</th>'

        html += "</tr></thead><tbody>"

        for row_idx, r in enumerate(visible_rows):
            bg_color = "#f8fafc" if (row_idx % 2 == 1) else "#ffffff"
            html += f"<tr style='background-color: {bg_color};'>"
            for col in active_cols:
                c = col["col_idx"]
                item = table.item(r, c)
                txt = item.text() if item else ""

                is_avoir = False
                it0 = table.item(r, 0)
                if it0 and bool(it0.data(Qt.ItemDataRole.UserRole + 2)):
                    is_avoir = True
                elif item and hasattr(item, "foreground"):
                    fg = item.foreground().color().name().lower()
                    if fg in ["#c0392b", "#d32f2f", "#e74c3c"]:
                        is_avoir = True
                style_color = "color: #dc2626; font-weight: bold;" if is_avoir else ""

                ht = col["header"].lower()
                if col["is_numeric"]:
                    align = "right"
                    nowrap = "white-space: nowrap;"
                elif any(x in ht for x in ["ordre", "n°", "date", "exo", "sus", "n.a."]):
                    align = "center"
                    nowrap = "white-space: nowrap;"
                elif "facture" in ht:
                    align = "left"
                    nowrap = "white-space: nowrap;"
                else:
                    align = "left"
                    nowrap = ""

                html += f"<td style='text-align: {align}; {nowrap} {style_color}'>{txt}</td>"
            html += "</tr>"

        if visible_count > 0:
            html += "<tr style='background-color: #e2e8f0; font-weight: bold; color: #0f172a; border-top: 1.5pt solid #475569; border-bottom: 1.5pt double #475569;'>"
            first_label_done = False
            for col in active_cols:
                if col["is_numeric"]:
                    html += f"<td style='text-align: right; white-space: nowrap;'>{col['sum']:.3f}</td>"
                elif not first_label_done:
                    html += "<td style='text-align: right; font-weight: bold; white-space: nowrap;'>TOTAL :</td>"
                    first_label_done = True
                else:
                    html += "<td></td>"
            html += "</tr>"

        html += """
                </tbody>
            </table>
        """

        # Récapitulatif Vente
        if "Vente" in title:
            col_map = {}
            for c in range(table.columnCount()):
                h_item = table.horizontalHeaderItem(c)
                if h_item:
                    col_map[h_item.text().strip()] = c

            def sum_vente_col(col_name):
                c_idx = col_map.get(col_name)
                if c_idx is None:
                    return 0.0
                s = 0.0
                is_timbre = ("timbre" in col_name.strip().lower())
                for r in visible_rows:
                    it = table.item(r, c_idx)
                    if it and it.text().strip():
                        try:
                            val = abs(float(it.text().strip().replace(" ", "").replace(",", ".")))
                            it0 = table.item(r, 0)
                            is_avoir = bool(it0.data(Qt.ItemDataRole.UserRole + 2)) if it0 else False
                            sign = 1 if (not is_avoir or is_timbre) else -1
                            s += sign * val
                        except ValueError:
                            pass
                return s

            taux_list = [
                ("Base 7%", "TVA 7%", "7%"),
                ("Base 13%", "TVA 13%", "13%"),
                ("Base 19%", "TVA 19%", "19%"),
                ("Base 7.5%", "TVA 7.5%", "7.5%"),
                ("Base 15%", "TVA 15%", "15%"),
                ("Base 22.5%", "TVA 22.5%", "22.5%"),
            ]

            total_tva_collectee = 0.0
            total_base_soumise = 0.0
            rows_ventes_recap = ""

            for base_name, tva_name, taux_label in taux_list:
                b_val = sum_vente_col(base_name)
                t_val = sum_vente_col(tva_name)
                if abs(b_val) > 1e-4 or abs(t_val) > 1e-4:
                    rows_ventes_recap += f"""
                    <tr>
                        <td>Ventes au taux de {taux_label}</td>
                        <td style='text-align: right;'>{b_val:.3f}</td>
                        <td style='text-align: center;'>{taux_label}</td>
                        <td style='text-align: right;'>{t_val:.3f}</td>
                    </tr>
                    """
                    total_base_soumise += b_val
                    total_tva_collectee += t_val

            fodec_val = sum_vente_col("FODEC")
            exo_val = sum_vente_col("Exonéré")
            timbre_val = sum_vente_col("Timbre")
            total_ht_val = sum_vente_col("Total HT")
            total_ttc_val = sum_vente_col("Total TTC")

            if rows_ventes_recap or abs(fodec_val) > 1e-4 or abs(exo_val) > 1e-4 or abs(timbre_val) > 1e-4:
                html += """
                <br>
                <div class="recap-title">Récapitulatif TVA et Factures de Vente</div>
                <table class="recap-table" border="1" cellspacing="0" cellpadding="2" width="65%">
                    <thead>
                        <tr>
                            <th style="text-align: left;">Rubrique</th>
                            <th style="text-align: right; width: 25%;">Base HT (D)</th>
                            <th style="text-align: center; width: 15%;">Taux</th>
                            <th style="text-align: right; width: 25%;">Montant TVA (D)</th>
                        </tr>
                    </thead>
                    <tbody>
                """
                html += rows_ventes_recap
                html += f"""
                        <tr style="background-color: #f1f5f9; font-weight: bold;">
                            <td>TOTAL BASE SOUMISE & TVA COLLECTÉE</td>
                            <td style="text-align: right;">{total_base_soumise:.3f}</td>
                            <td style="text-align: center;">-</td>
                            <td style="text-align: right;">{total_tva_collectee:.3f}</td>
                        </tr>
                """
                if abs(exo_val) > 1e-4:
                    html += f"""
                        <tr>
                            <td>Ventes Exonérées / Export</td>
                            <td style="text-align: right;">{exo_val:.3f}</td>
                            <td style="text-align: center;">0%</td>
                            <td style="text-align: right;">0.000</td>
                        </tr>
                    """
                if abs(fodec_val) > 1e-4:
                    html += f"""
                        <tr>
                            <td>FODEC (1%)</td>
                            <td style="text-align: right;">-</td>
                            <td style="text-align: center;">1%</td>
                            <td style="text-align: right;">{fodec_val:.3f}</td>
                        </tr>
                    """
                if abs(timbre_val) > 1e-4:
                    html += f"""
                        <tr>
                            <td>Timbre Fiscal</td>
                            <td style="text-align: right;">-</td>
                            <td style="text-align: center;">-</td>
                            <td style="text-align: right;">{timbre_val:.3f}</td>
                        </tr>
                    """
                html += f"""
                        <tr style="background-color: #e2e8f0; font-weight: bold; border-top: 1.5pt solid #475569;">
                            <td>TOTAL GÉNÉRAL HT / TTC</td>
                            <td style="text-align: right;">{total_ht_val:.3f} D (HT)</td>
                            <td style="text-align: center;">-</td>
                            <td style="text-align: right;">{total_ttc_val:.3f} D (TTC)</td>
                        </tr>
                    </tbody>
                </table>
                """

        # Récapitulatif Achat
        elif "Achat" in title:
            non_ded_info = {}
            try:
                with self._db_session() as session:
                    from models import FactureAchat
                    for r in visible_rows:
                        item_0 = table.item(r, 0)
                        fid = item_0.data(Qt.ItemDataRole.UserRole) if item_0 else None
                        if fid:
                            f = session.get(FactureAchat, fid)
                            if f:
                                is_av = getattr(f, 'type_facture', 'Normal') == 'Avoir'
                                s_av = -1 if is_av else 1
                                non_ded_info[r] = {
                                    'is_avoir': is_av,
                                    7: getattr(f, 'tva_7_non_ded', False),
                                    13: getattr(f, 'tva_13_non_ded', False),
                                    19: getattr(f, 'tva_19_non_ded', False),
                                    'tot_tva_ded': s_av * (
                                        (abs(float(f.tva_7 or 0)) if not getattr(f, 'tva_7_non_ded', False) else 0) +
                                        (abs(float(f.tva_13 or 0)) if not getattr(f, 'tva_13_non_ded', False) else 0) +
                                        (abs(float(f.tva_19 or 0)) if not getattr(f, 'tva_19_non_ded', False) else 0)
                                    )
                                }
            except Exception:
                pass

            # Récapitulatif par Type d'Achat
            html += """
                <br>
                <div class="recap-title">Récapitulatif par Type d'Achat</div>
                <table class="recap-table" border="1" cellspacing="0" cellpadding="2" width="90%">
                    <thead>
                        <tr>
                            <th style="text-align: left;">Type d'Achat</th>
                            <th>Base 7%</th><th>TVA 7%</th>
                            <th>Base 13%</th><th>TVA 13%</th>
                            <th>Base 19%</th><th>TVA 19%</th>
                            <th>Total HT</th><th>Total TVA</th><th>Total TTC</th>
                        </tr>
                    </thead>
                    <tbody>
            """
            summary = {}
            for r in visible_rows:
                item_0 = table.item(r, 0)
                is_avoir = bool(item_0.data(Qt.ItemDataRole.UserRole + 2)) if item_0 else False
                sign = -1 if is_avoir else 1

                item_type = table.item(r, 15)
                t = item_type.text() if item_type else "Non défini"
                t = t.replace(" [AVOIR]", "").strip()
                if not t: t = "Non défini"
                if t not in summary:
                    summary[t] = [0.0] * 9

                nd = non_ded_info.get(r, {7: False, 13: False, 19: False, 'tot_tva_ded': None})

                try:
                    def _get_cell_val(col_idx: int) -> float:
                        cell_it = table.item(r, col_idx)
                        if cell_it is not None:
                            txt = cell_it.text().replace(" ", "").replace(",", ".")
                            if txt:
                                try:
                                    return abs(float(txt))
                                except ValueError:
                                    return 0.0
                        return 0.0

                    b7 = _get_cell_val(5)
                    t7 = _get_cell_val(6)
                    b13 = _get_cell_val(7)
                    t13 = _get_cell_val(8)
                    b19 = _get_cell_val(9)
                    t19 = _get_cell_val(10)
                    ht = _get_cell_val(11)
                    ttc = _get_cell_val(14)
                    tva_tot = nd['tot_tva_ded'] if nd['tot_tva_ded'] is not None else (sign * _get_cell_val(12))

                    summary[t][0] += sign * (b7 if not nd[7] else 0.0)
                    summary[t][1] += sign * (t7 if not nd[7] else 0.0)
                    summary[t][2] += sign * (b13 if not nd[13] else 0.0)
                    summary[t][3] += sign * (t13 if not nd[13] else 0.0)
                    summary[t][4] += sign * (b19 if not nd[19] else 0.0)
                    summary[t][5] += sign * (t19 if not nd[19] else 0.0)
                    summary[t][6] += sign * ht
                    summary[t][7] += tva_tot
                    summary[t][8] += sign * ttc
                except ValueError:
                    pass

            for t_idx, (t, vals) in enumerate(summary.items()):
                bg_rec = "#f8fafc" if (t_idx % 2 == 1) else "#ffffff"
                html += f"<tr style='background-color: {bg_rec};'><td>{t}</td>"
                for val in vals:
                    html += f"<td style='text-align: right; white-space: nowrap;'>{val:.3f}</td>"
                html += "</tr>"

            html += """
                    </tbody>
                </table>
            """

            total_base_0 = 0.0
            total_base_7 = 0.0
            total_tva_7 = 0.0
            total_base_13 = 0.0
            total_tva_13 = 0.0
            total_base_19 = 0.0
            total_tva_19 = 0.0
            total_suspension = 0.0
            total_exonere = 0.0
            total_non_assujetti = 0.0

            for r in visible_rows:
                item_0 = table.item(r, 0)
                is_avoir = bool(item_0.data(Qt.ItemDataRole.UserRole + 2)) if item_0 else False
                sign = -1 if is_avoir else 1

                b0 = table.item(r, 4)
                b7 = table.item(r, 5)
                b13 = table.item(r, 7)
                b19 = table.item(r, 9)
                t7 = table.item(r, 6)
                t13 = table.item(r, 8)
                t19 = table.item(r, 10)

                nd = non_ded_info.get(r, {7: False, 13: False, 19: False})
                try:
                    total_base_0 += sign * (abs(float(b0.text().replace(" ", "").replace(",", "."))) if b0 else 0.0)
                    if not nd.get(7, False):
                        total_base_7 += sign * (abs(float(b7.text().replace(" ", "").replace(",", "."))) if b7 else 0.0)
                        total_tva_7 += sign * (abs(float(t7.text().replace(" ", "").replace(",", "."))) if t7 else 0.0)
                    if not nd.get(13, False):
                        total_base_13 += sign * (abs(float(b13.text().replace(" ", "").replace(",", "."))) if b13 else 0.0)
                        total_tva_13 += sign * (abs(float(t13.text().replace(" ", "").replace(",", "."))) if t13 else 0.0)
                    if not nd.get(19, False):
                        total_base_19 += sign * (abs(float(b19.text().replace(" ", "").replace(",", "."))) if b19 else 0.0)
                        total_tva_19 += sign * (abs(float(t19.text().replace(" ", "").replace(",", "."))) if t19 else 0.0)

                    b0_val = sign * (abs(float(b0.text().replace(" ", "").replace(",", "."))) if b0 else 0.0)
                    exo_item = table.item(r, 16)
                    sus_item = table.item(r, 17)
                    na_item  = table.item(r, 18)

                    if sus_item and sus_item.text() == "⊘":
                        total_suspension += b0_val
                    elif exo_item and exo_item.text() == "✓":
                        total_exonere += b0_val
                    elif na_item and na_item.text() == "●":
                        total_non_assujetti += b0_val
                except ValueError:
                    pass

            total_base_ht_tva = total_base_7 + total_base_13 + total_base_19
            total_tva_deductible = total_tva_7 + total_tva_13 + total_tva_19

            html += f"""
                <br>
                <div class="recap-title">Récapitulatif Global TVA et Achats Spéciaux</div>
                <table class="recap-table" border="1" cellspacing="0" cellpadding="2" width="50%">
                    <tbody>
                        <tr><td style="font-weight: bold;">Total Base 0%</td><td style="text-align: right; font-weight: bold; white-space: nowrap;">{total_base_0:.3f}</td></tr>
                        <tr><td style="font-weight: bold;">Total Base 7%</td><td style="text-align: right; font-weight: bold; white-space: nowrap;">{total_base_7:.3f}</td></tr>
                        <tr><td style="font-weight: bold;">Total TVA 7%</td><td style="text-align: right; font-weight: bold; white-space: nowrap;">{total_tva_7:.3f}</td></tr>
                        <tr><td style="font-weight: bold;">Total Base 13%</td><td style="text-align: right; font-weight: bold; white-space: nowrap;">{total_base_13:.3f}</td></tr>
                        <tr><td style="font-weight: bold;">Total TVA 13%</td><td style="text-align: right; font-weight: bold; white-space: nowrap;">{total_tva_13:.3f}</td></tr>
                        <tr><td style="font-weight: bold;">Total Base 19%</td><td style="text-align: right; font-weight: bold; white-space: nowrap;">{total_base_19:.3f}</td></tr>
                        <tr><td style="font-weight: bold;">Total TVA 19%</td><td style="text-align: right; font-weight: bold; white-space: nowrap;">{total_tva_19:.3f}</td></tr>
                        <tr style="background-color: #f1f5f9;"><td style="font-weight: bold;">Total Base HT (soumise à TVA)</td><td style="text-align: right; font-weight: bold; white-space: nowrap;">{total_base_ht_tva:.3f}</td></tr>
                        <tr style="background-color: #f1f5f9;"><td style="font-weight: bold;">Total TVA Déductible</td><td style="text-align: right; font-weight: bold; white-space: nowrap;">{total_tva_deductible:.3f}</td></tr>
                        <tr><td style="font-weight: bold;">Achats en Suspension (HT)</td><td style="text-align: right; font-weight: bold; white-space: nowrap;">{total_suspension:.3f}</td></tr>
                        <tr><td style="font-weight: bold;">Achats Exonérés (HT)</td><td style="text-align: right; font-weight: bold; white-space: nowrap;">{total_exonere:.3f}</td></tr>
                        <tr><td style="font-weight: bold;">Achats Non Assujettis (HT)</td><td style="text-align: right; font-weight: bold; white-space: nowrap;">{total_non_assujetti:.3f}</td></tr>
                    </tbody>
                </table>
            """

        html += f"""
            <p style="margin-top: 10px; font-style: italic; font-size: 6.5pt; color: #666;">
                Nombre d'enregistrements: {visible_count}
            </p>
        </body></html>
        """
        return html

    def _print_table_view(self, table, title: str):
        from PySide6.QtGui import QTextDocument, QPageSize, QPageLayout
        from PySide6.QtPrintSupport import QPrintPreviewDialog, QPrinter

        html = self._generate_table_html(table, title)
        doc = QTextDocument()
        doc.setHtml(html)
        doc.setDocumentMargin(10)

        # Configuration imprimante (Landscape pour s'assurer de tenir la largeur de la page)
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        printer.setPageOrientation(QPageLayout.Orientation.Landscape)

        def handle_print(p):
            from PySide6.QtCore import QSizeF
            rect_pts = p.pageRect(QPrinter.Unit.Point)
            doc.setPageSize(QSizeF(rect_pts.width(), rect_pts.height()))
            doc.print_(p)

        try:
            preview = QPrintPreviewDialog(printer, self)
            preview.setWindowTitle(f"🖨  Aperçu avant impression — {title}")

            from PySide6.QtWidgets import QApplication
            screen = QApplication.primaryScreen().availableGeometry()
            w = int(screen.width() * 0.90)
            h = int(screen.height() * 0.90)
            preview.resize(w, h)
            preview.setMinimumSize(900, 700)
            preview.move(
                screen.x() + (screen.width() - w) // 2,
                screen.y() + (screen.height() - h) // 2
            )
            preview.setSizeGripEnabled(True)
            preview.paintRequested.connect(handle_print)
            preview.exec()
        except Exception as e:
            styled_critical(self, "Erreur", f"Le module d'aperçu a échoué :\n{e}")


    def _selected_facture(self, table: QTableWidget, model_class):
        fid = self._selected_id(table)
        if fid is None:
            return None

        try:
            with self._db_readonly_session() as session:
                obj = session.get(model_class, fid)
                if obj is not None:
                    try:
                        from sqlalchemy.orm import make_transient
                        session.expunge(obj)
                        make_transient(obj)
                    except Exception:
                        session.expunge(obj)
                return obj
        except Exception as e:
            logger.warning(f"_selected_facture: {e}")
            return None

    def _on_achat_double_clicked(self, *args):
        if getattr(self, '_opening_dialog', False):
            return
        row = -1
        col = 0
        if args:
            if isinstance(args[0], QModelIndex) and args[0].isValid():
                row = args[0].row()
                col = args[0].column()
            elif isinstance(args[0], int):
                row = args[0]
                if len(args) > 1 and isinstance(args[1], int):
                    col = args[1]
        if row < 0:
            row = self._achat_table.currentRow()
        if row < 0:
            return

        self._achat_table.selectRow(row)
        self._achat_table.setCurrentCell(row, col)
        it0 = self._achat_table.item(row, 0)
        fid = it0.data(Qt.ItemDataRole.UserRole) if it0 else None
        self._edit_achat(facture_id=fid)

    # ── Actions Achat ─────────────────────────────────────────────────────────
    @Slot()
    def _open_factures_sans_tiers(self):
        """Ouvre le dialogue des factures avec tiers non enregistré (Remarque 11)."""
        try:
            from factures_sans_tiers_dialog_qt import FacturesSansTiersDialogQt
            decl = self.get_current_declaration()
            soc_id = decl.societe_id if decl else None
            dlg = FacturesSansTiersDialogQt(self, self.db_manager, societe_id=soc_id)
            dlg.exec()
            # Recharger après éventuelles liaisons
            if decl:
                self.load_data(decl)
        except Exception as e:
            logger.error(f"Erreur ouverture factures sans tiers: {e}", exc_info=True)

    def _add_achat(self):
        if not require_write(self):
            return
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        if decl.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE):
            styled_warning(self, "Déclaration verrouillée",
                           "Impossible d'ajouter une facture : la déclaration est validée ou payée.")
            return
        try:
            from achat_facture_dialog_qt import AchatFactureDialogQt
            dlg = AchatFactureDialogQt(self, self.db_manager, decl.id,
                                       callback_save=self._after_achat_save)
            dlg.exec()
        except ImportError:
            # Fallback Tkinter pendant la migration
            styled_info(self, "Info", "Dialog achat Qt non disponible — utiliser le menu legacy.")
        except Exception as e:
            logger.error(f"_add_achat: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'ouvrir la saisie facture d'achat :\n{e}")

    @Slot()
    def _edit_achat(self, *args, facture_id: Optional[int] = None, **kwargs):
        if getattr(self, '_opening_dialog', False):
            return
        if not require_write(self):
            return
        from models import FactureAchat
        f = None
        if facture_id is not None:
            try:
                with self._db_readonly_session() as session:
                    f = session.get(FactureAchat, facture_id)
                    if f is not None:
                        try:
                            from sqlalchemy.orm import make_transient
                            session.expunge(f)
                            make_transient(f)
                        except Exception:
                            session.expunge(f)
            except Exception as e:
                logger.warning(f"_edit_achat get by id: {e}")
                f = None
        if f is None:
            f = self._selected_facture(self._achat_table, FactureAchat)
        if not f:
            styled_warning(self, "Attention", "Sélectionnez une facture.")
            return
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        if decl.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE):
            styled_warning(self, "Déclaration verrouillée",
                           "Impossible de modifier une facture : la déclaration est validée ou payée.")
            return
        try:
            self._opening_dialog = True
            from achat_facture_dialog_qt import AchatFactureDialogQt
            # Déterminer l'index de la facture dans la liste triée
            fac_ids = [fa.id for fa in self._sorted_achats]
            current_idx = fac_ids.index(f.id) if f.id in fac_ids else 0
            dlg = AchatFactureDialogQt(
                self, self.db_manager, decl.id, facture=f,
                callback_save=self._after_achat_save,
                factures_list=self._sorted_achats,
                current_index=current_idx,
            )
            dlg.exec()
        except ImportError:
            styled_info(self, "Info", "Dialog achat Qt non disponible — utiliser le menu legacy.")
        except Exception as e:
            logger.error(f"_edit_achat: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'ouvrir la facture d'achat :\n{e}")
        finally:
            self._opening_dialog = False

    def _update_achat_buttons(self, has_selection: bool = False):
        """Active/désactive les boutons contextuels achat selon la sélection."""
        selected_ids = self._selected_ids(self._achat_table)
        count = len(selected_ids)
        decl = self.get_current_declaration()
        editable = (count > 0) and (decl is not None)
        if editable and decl is not None:
            try:
                if decl.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE):
                    editable = False
            except AttributeError:
                pass
        self._btn_edit_achat.setEnabled(editable and count == 1)
        self._btn_del_achat.setEnabled(editable and count >= 1)
        self._btn_del_achat.setText(f"🗑 Supprimer ({count})" if count > 1 else "🗑 Supprimer")

    def _update_vente_buttons(self, has_selection: bool = False):
        """Active/désactive les boutons contextuels vente selon la sélection."""
        selected_ids = self._selected_ids(self._vente_table)
        count = len(selected_ids)
        decl = self.get_current_declaration()
        editable = (count > 0) and (decl is not None)
        if editable and decl is not None:
            try:
                if decl.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE):
                    editable = False
            except AttributeError:
                pass
        self._btn_edit_vente.setEnabled(editable and count == 1)
        if hasattr(self, '_btn_detail_vente'):
            self._btn_detail_vente.setEnabled(editable and count == 1)
        self._btn_del_vente.setEnabled(editable and count >= 1)
        self._btn_del_vente.setText(f"🗑 Supprimer ({count})" if count > 1 else "🗑 Supprimer")

    @Slot()
    def _reglement_groupe_achat(self):
        self._open_reglement_groupe("Achat", self._achat_table)

    @Slot()
    def _reglement_groupe_vente(self):
        self._open_reglement_groupe("Vente", self._vente_table)

    def _open_reglement_groupe(self, sens: str, table):
        if not require_write(self):
            return
        from compat_bridge import require_feature
        if not require_feature("reglements", self):
            return
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        fids = self._selected_ids(table)
        from models import FactureAchat, FactureVente
        model = FactureAchat if sens == "Achat" else FactureVente
        if fids:
            # Vérifier que toutes les factures sélectionnées appartiennent à un seul tiers
            with self._db_session() as session:
                facs = session.query(model).filter(model.id.in_(fids)).all()
                tiers_keys = set()
                for f in facs:
                    if sens == "Achat":
                        tid = getattr(f, "fournisseur_tiers_id", None)
                        tnom = (getattr(f, "fournisseur", None) or "").strip().upper()
                    else:
                        tid = getattr(f, "client_tiers_id", None)
                        tnom = (getattr(f, "client", None) or "").strip().upper()
                    tiers_keys.add(f"id:{tid}" if tid else f"nom:{tnom}")
                if len(tiers_keys) > 1:
                    role_lbl = "fournisseur" if sens == "Achat" else "client"
                    styled_warning(
                        self,
                        "Règlement groupé impossible",
                        f"Un règlement groupé ne peut concerner qu'un seul {role_lbl} à la fois.\n"
                        f"Veuillez sélectionner uniquement les factures d'un même {role_lbl}."
                    )
                    return
        else:
            # Aucune ligne sélectionnée : charger les factures de la déclaration (le dialogue filtre par 1 tiers)
            with self._db_session() as session:
                fids = [
                    row[0]
                    for row in session.query(model.id).filter_by(declaration_id=decl.id).all()
                ]
        if not fids:
            styled_warning(self, "Attention", f"Aucune facture de {sens.lower()} à régler sur cette déclaration.")
            return
        try:
            from reglement_groupe_dialog_qt import ReglementGroupeDialogQt
            dlg = ReglementGroupeDialogQt(self, self.db_manager, sens=sens, facture_ids=fids)
            if dlg.exec():
                self.load_data()
                self._trigger_refresh()
        except Exception as e:
            logger.error(f"_open_reglement_groupe({sens}): {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'ouvrir le règlement groupé : {e}")

    @Slot()
    def _del_achat(self):
        if not require_write(self):
            return
        from models import FactureAchat, StatutDeclaration
        # ── Guard : déclaration chargée ───────────────────────────────────
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        # ── Guard : déclaration non verrouillée ───────────────────────────
        if decl.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE):
            styled_warning(
                self, "Suppression impossible",
                f"La déclaration est {decl.statut.value}.\n"
                "Vous ne pouvez pas supprimer de factures sur une déclaration validée ou payée."
            )
            return
        # ── Guard : sélection ─────────────────────────────────────────────
        fids = self._selected_ids(self._achat_table)
        if not fids:
            styled_warning(self, "Attention", "Sélectionnez au moins une facture.")
            return
        # ── Confirmation ──────────────────────────────────────────────────
        count = len(fids)
        confirm_msg = (
            "Supprimer cette facture d'achat ?\nCette action est irréversible."
            if count == 1
            else f"Supprimer ces {count} factures d'achat sélectionnées ?\nCette action est irréversible."
        )
        if QMessageBox.question(
            self, "Confirmation", confirm_msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            with self._db_session() as session:
                from models import Immobilisation, RetenueDetail
                from import_factures_simple_qt import synchroniser_declaration_apres_import_factures
                session.query(RetenueDetail).filter(
                    RetenueDetail.facture_achat_id.in_(fids)
                ).update({RetenueDetail.facture_achat_id: None}, synchronize_session=False)
                session.query(Immobilisation).filter(
                    Immobilisation.facture_achat_id.in_(fids)
                ).update({Immobilisation.facture_achat_id: None}, synchronize_session=False)
                for fid in fids:
                    fa = session.query(FactureAchat).filter_by(
                        id=fid, declaration_id=decl.id
                    ).first()
                    if fa:
                        session.delete(fa)
                session.flush()
                synchroniser_declaration_apres_import_factures(session, decl.id, mode="achat")
            logger.info(
                f"FactureAchat supprimée — {count} facture(s) — ids={fids} — decl={decl.id}"
            )
            self.load_data()
            self._trigger_refresh()
        except Exception as e:
            logger.error(f"_del_achat: {e}", exc_info=True)
            styled_critical(self, "Erreur suppression", str(e))

    def _after_achat_save(self, _result):
        self.load_data()
        self._trigger_refresh()

    def _trigger_refresh(self):
        """Émet un signal pour rafraîchir les autres onglets via MainWindowQt."""
        if self.refresh_callback:
            self.refresh_callback()
        self.data_changed.emit()

    @Slot()
    def _export_achat(self):
        """Exporter les factures d'achat en Excel — version détaillée et formatée."""
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return

        path, _ = QFileDialog.getSaveFileName(
            self, "Exporter factures achat",
            f"achats_{self._safe_societe_name(decl)}_{decl.mois:02d}_{decl.annee}.xlsx",
            "Excel (*.xlsx)"
        )
        if not path:
            return

        try:
            from openpyxl import Workbook  # type: ignore
            from openpyxl.styles import Font, PatternFill, Alignment, Border, Side  # type: ignore
            from openpyxl.utils import get_column_letter  # type: ignore

            with self._db_session() as session:
                from models import FactureAchat
                factures = session.query(FactureAchat).filter_by(declaration_id=decl.id).all()
                if not factures:
                    styled_warning(self, "Attention", "Aucune facture à exporter.")
                    return

                wb = Workbook()
                ws = wb.active
                ws.title = "Factures Achat"

                # ── Styles ──────────────────────────────────────────────
                title_font = Font(name="Segoe UI", size=14, bold=True, color="1565C0")
                subtitle_font = Font(name="Segoe UI", size=10, italic=True, color="555555")
                header_font = Font(name="Segoe UI", size=9, bold=True, color="FFFFFF")
                header_fill = PatternFill(start_color="1565C0", end_color="1565C0", fill_type="solid")
                data_font = Font(name="Segoe UI", size=9)
                total_font = Font(name="Segoe UI", size=9, bold=True, color="FFFFFF")
                total_fill = PatternFill(start_color="0D47A1", end_color="0D47A1", fill_type="solid")
                alt_fill = PatternFill(start_color="F5F7FA", end_color="F5F7FA", fill_type="solid")
                border_thin = Border(
                    left=Side(style="thin", color="CCCCCC"),
                    right=Side(style="thin", color="CCCCCC"),
                    top=Side(style="thin", color="CCCCCC"),
                    bottom=Side(style="thin", color="CCCCCC"),
                )
                num_fmt = '#,##0.000'

                societe_nom = decl.societe.raison_sociale if decl and decl.societe else "N/A"

                # ── Titre ───────────────────────────────────────────────
                ws.merge_cells("A1:P1")
                ws["A1"] = "Liste des Factures d'Achat"
                ws["A1"].font = title_font
                ws["A1"].alignment = Alignment(horizontal="center")

                ws.merge_cells("A2:P2")
                ws["A2"] = f"Société : {societe_nom}  —  Période : {decl.mois:02d}/{decl.annee}"
                ws["A2"].font = subtitle_font
                ws["A2"].alignment = Alignment(horizontal="center")

                ws.row_dimensions[1].height = 28
                ws.row_dimensions[2].height = 20

                # ── En-têtes ────────────────────────────────────────────
                headers = [
                    "N°", "Fournisseur", "N° Facture", "Date",
                    "Base 0%", "Base 7%", "TVA 7%",
                    "Base 13%", "TVA 13%",
                    "Base 19%", "TVA 19%",
                    "Total HT", "Total TVA", "Timbre",
                    "Total TTC", "Type Achat", "Type Facture"
                ]
                col_widths = [6, 28, 14, 12, 12, 12, 10, 12, 10, 12, 10, 14, 12, 8, 14, 12, 14]
                numeric_cols = {4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14}  # indices 0-based

                row_h = 4  # en-tête à la ligne 4
                for c, h in enumerate(headers, 1):
                    cell = ws.cell(row=row_h, column=c, value=h)
                    cell.font = header_font
                    cell.fill = header_fill
                    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                    cell.border = border_thin

                for c, w in enumerate(col_widths, 1):
                    ws.column_dimensions[get_column_letter(c)].width = w

                ws.row_dimensions[row_h].height = 28

                # ── Données ─────────────────────────────────────────────
                sorted_factures = sorted(factures, key=lambda x: x.ordre or 0)
                totals = [0.0] * len(headers)

                for i, f in enumerate(sorted_factures):
                    r = row_h + 1 + i
                    date_str = f.date_facture.strftime("%d/%m/%Y") if f.date_facture else ""
                    is_avoir = getattr(f, 'type_facture', 'Normal') == 'Avoir'
                    values = [
                        f.ordre or 0,
                        f.fournisseur or "",
                        f.facture_numero or "",
                        date_str,
                        f.base_0 or 0,
                        f.base_7 or 0,     f.tva_7 or 0,
                        f.base_13 or 0,    f.tva_13 or 0,
                        f.base_19 or 0,    f.tva_19 or 0,
                        f.total_ht or 0,   f.total_tva or 0,
                        f.timbre or 0,     f.total_ttc or 0,
                        f.type_achat or "",
                        getattr(f, 'type_facture', 'Normal'),
                    ]
                    from openpyxl.styles import Font as _Font, PatternFill as _PFill  # type: ignore
                    avoir_font  = _Font(name="Segoe UI", size=9, color="C0392B", italic=True)
                    avoir_fill  = _PFill(start_color="FDECEA", end_color="FDECEA", fill_type="solid")
                    for c, val in enumerate(values):
                        cell = ws.cell(row=r, column=c + 1, value=val)
                        cell.font = avoir_font if is_avoir else data_font
                        cell.border = border_thin
                        if c in numeric_cols:
                            cell.number_format = num_fmt
                            cell.alignment = Alignment(horizontal="right")
                            v_num = abs(float(val or 0)) if isinstance(val, (int, float)) else 0.0
                            # Point 5 : Col 13 est le timbre (s'ajoute toujours), les autres montants d'un avoir sont soustraits
                            sign = 1 if (not is_avoir or c == 13) else -1
                            totals[c] += sign * v_num
                        elif c == 3:  # Date
                            cell.alignment = Alignment(horizontal="center")
                        elif c == 0:  # Ordre
                            cell.alignment = Alignment(horizontal="center")
                        else:
                            cell.alignment = Alignment(horizontal="left")

                        # Lignes alternées ou avoir
                        if is_avoir:
                            cell.fill = avoir_fill
                        elif i % 2 == 1:
                            cell.fill = alt_fill

                # ── Ligne de totaux ──────────────────────────────────────
                total_row = row_h + 1 + len(sorted_factures)
                ws.cell(row=total_row, column=1, value="TOTAL").font = total_font
                ws.cell(row=total_row, column=1).fill = total_fill
                ws.cell(row=total_row, column=1).alignment = Alignment(horizontal="center")
                ws.cell(row=total_row, column=1).border = border_thin

                for c in range(1, len(headers)):
                    cell = ws.cell(row=total_row, column=c + 1)
                    cell.border = border_thin
                    cell.fill = total_fill
                    cell.font = total_font
                    if c in numeric_cols:
                        cell.value = totals[c]
                        cell.number_format = num_fmt
                        cell.alignment = Alignment(horizontal="right")

                # ── Récapitulatif par Type d'Achat ─────────────────────────
                summary_row = total_row + 3
                ws.merge_cells(start_row=summary_row, start_column=1, end_row=summary_row, end_column=10)
                ws.cell(row=summary_row, column=1, value="Récapitulatif par Type d'Achat").font = Font(name="Segoe UI", size=11, bold=True, color="1565C0")
                
                sum_headers = ["Type d'Achat", "Base 7%", "TVA 7%", "Base 13%", "TVA 13%", "Base 19%", "TVA 19%", "Total HT", "Total TVA", "Total TTC"]
                for c, h in enumerate(sum_headers, 1):
                    cell = ws.cell(row=summary_row + 1, column=c, value=h)
                    cell.font = header_font
                    cell.fill = header_fill
                    cell.alignment = Alignment(horizontal="center")
                    cell.border = border_thin

                summary = {}
                for f in sorted_factures:
                    t = f.type_achat or "Non défini"
                    if not t.strip():
                        t = "Non défini"
                    if t not in summary:
                        summary[t] = [0.0] * 9
                    is_av = getattr(f, 'type_facture', 'Normal') == 'Avoir'
                    sign_av = -1 if is_av else 1
                    b7 = abs(float(f.base_7 or 0)) if not getattr(f, 'tva_7_non_ded', False) else 0.0
                    t7 = abs(float(f.tva_7 or 0)) if not getattr(f, 'tva_7_non_ded', False) else 0.0
                    b13 = abs(float(f.base_13 or 0)) if not getattr(f, 'tva_13_non_ded', False) else 0.0
                    t13 = abs(float(f.tva_13 or 0)) if not getattr(f, 'tva_13_non_ded', False) else 0.0
                    b19 = abs(float(f.base_19 or 0)) if not getattr(f, 'tva_19_non_ded', False) else 0.0
                    t19 = abs(float(f.tva_19 or 0)) if not getattr(f, 'tva_19_non_ded', False) else 0.0
                    
                    summary[t][0] += sign_av * b7
                    summary[t][1] += sign_av * t7
                    summary[t][2] += sign_av * b13
                    summary[t][3] += sign_av * t13
                    summary[t][4] += sign_av * b19
                    summary[t][5] += sign_av * t19
                    summary[t][6] += sign_av * abs(float(f.total_ht or 0))
                    summary[t][7] += sign_av * (t7 + t13 + t19)
                    summary[t][8] += sign_av * abs(float(f.total_ttc or 0))

                r_sum = summary_row + 2
                for t, vals in summary.items():
                    cell_type = ws.cell(row=r_sum, column=1, value=t)
                    cell_type.font = data_font
                    cell_type.border = border_thin
                    for c, val in enumerate(vals, 2):
                        cell = ws.cell(row=r_sum, column=c, value=val)
                        cell.font = data_font
                        cell.border = border_thin
                        cell.number_format = num_fmt
                        cell.alignment = Alignment(horizontal="right")
                    r_sum += 1

                # ── Récapitulatif Global TVA et Achats Spéciaux ──
                def _sign_fa(fa):
                    return -1 if getattr(fa, 'type_facture', 'Normal') == 'Avoir' else 1

                total_suspension = sum(_sign_fa(f) * abs(float(getattr(f, 'base_0', 0) or 0)) for f in sorted_factures if getattr(f, 'is_suspension', False))
                total_exonere = sum(_sign_fa(f) * abs(float(getattr(f, 'base_0', 0) or 0)) for f in sorted_factures if getattr(f, 'is_exonere', False))
                total_non_assujetti = sum(
                    _sign_fa(f) * abs(float(getattr(f, 'base_0', 0) or 0)) for f in sorted_factures
                    if getattr(f, 'is_non_assujetti', False)
                    and not getattr(f, 'is_exonere', False)
                    and not getattr(f, 'is_suspension', False)
                    and (getattr(f, 'base_0', 0) or 0) > 0
                )
                
                total_base_0 = sum(_sign_fa(f) * abs(float(f.base_0 or 0)) for f in sorted_factures)
                total_base_7 = sum(_sign_fa(f) * abs(float(f.base_7 or 0)) for f in sorted_factures if not getattr(f, 'tva_7_non_ded', False))
                total_tva_7 = sum(_sign_fa(f) * abs(float(f.tva_7 or 0)) for f in sorted_factures if not getattr(f, 'tva_7_non_ded', False))
                total_base_13 = sum(_sign_fa(f) * abs(float(f.base_13 or 0)) for f in sorted_factures if not getattr(f, 'tva_13_non_ded', False))
                total_tva_13 = sum(_sign_fa(f) * abs(float(f.tva_13 or 0)) for f in sorted_factures if not getattr(f, 'tva_13_non_ded', False))
                total_base_19 = sum(_sign_fa(f) * abs(float(f.base_19 or 0)) for f in sorted_factures if not getattr(f, 'tva_19_non_ded', False))
                total_tva_19 = sum(_sign_fa(f) * abs(float(f.tva_19 or 0)) for f in sorted_factures if not getattr(f, 'tva_19_non_ded', False))
                
                total_base_ht_tva = total_base_7 + total_base_13 + total_base_19
                total_tva_deductible = total_tva_7 + total_tva_13 + total_tva_19

                r_spec = r_sum + 2
                ws.merge_cells(start_row=r_spec, start_column=1, end_row=r_spec, end_column=4)
                ws.cell(row=r_spec, column=1, value="Récapitulatif Global TVA et Achats Spéciaux").font = Font(name="Segoe UI", size=11, bold=True, color="1565C0")

                spec_data = [
                    ("Total Base 0%", total_base_0),
                    ("Total Base 7%", total_base_7),
                    ("Total TVA 7%", total_tva_7),
                    ("Total Base 13%", total_base_13),
                    ("Total TVA 13%", total_tva_13),
                    ("Total Base 19%", total_base_19),
                    ("Total TVA 19%", total_tva_19),
                    ("Total Base HT (soumise à TVA)", total_base_ht_tva),
                    ("Total TVA Déductible", total_tva_deductible),
                    ("Achats en Suspension (HT)", total_suspension),
                    ("Achats Exonérés (HT)", total_exonere),
                    ("Achats Non Assujettis (HT)", total_non_assujetti)
                ]
                
                r_curr = r_spec
                for i, (label, val) in enumerate(spec_data):
                    r_curr = r_spec + 1 + i
                    cell_l = ws.cell(row=r_curr, column=1, value=label)
                    cell_l.font = data_font
                    cell_l.border = border_thin
                    ws.merge_cells(start_row=r_curr, start_column=1, end_row=r_curr, end_column=2)
                    
                    cell_v = ws.cell(row=r_curr, column=3, value=val)
                    cell_v.font = Font(name="Segoe UI", size=9, bold=True)
                    cell_v.border = border_thin
                    cell_v.number_format = num_fmt
                    cell_v.alignment = Alignment(horizontal="right")
                    ws.merge_cells(start_row=r_curr, start_column=3, end_row=r_curr, end_column=4)

                # ── Nombre d'enregistrements ─────────────────────────────
                info_row = r_curr + 2
                ws.cell(row=info_row, column=1, value=f"Nombre de factures : {len(sorted_factures)}")
                ws.cell(row=info_row, column=1).font = Font(name="Segoe UI", size=9, italic=True, color="888888")

                # ── Figer les volets ─────────────────────────────────────
                ws.freeze_panes = f"A{row_h + 1}"

                # ── Filtre auto ──────────────────────────────────────────
                ws.auto_filter.ref = f"A{row_h}:{get_column_letter(len(headers))}{total_row - 1}"

                wb.save(path)
                styled_info(self, "Succès", f"{len(sorted_factures)} factures exportées dans :\n{path}")
        except ImportError:
            # Fallback pandas si openpyxl non disponible seul
            try:
                import pandas as pd
                with self._db_session() as session:
                    from models import FactureAchat
                    factures = session.query(FactureAchat).filter_by(declaration_id=decl.id).all()
                    data = []
                    for f in sorted(factures, key=lambda x: x.ordre or 0):
                        data.append({
                            "N°": f.ordre, "Fournisseur": f.fournisseur,
                            "N° Facture": f.facture_numero,
                            "Date": f.date_facture.strftime("%d/%m/%Y") if f.date_facture else "",
                            "Base 0%": f.base_0 or 0, "Base 7%": f.base_7 or 0, "TVA 7%": f.tva_7 or 0,
                            "Base 13%": f.base_13 or 0, "TVA 13%": f.tva_13 or 0,
                            "Base 19%": f.base_19 or 0, "TVA 19%": f.tva_19 or 0,
                            "Total HT": f.total_ht or 0, "Total TVA": f.total_tva or 0,
                            "Timbre": f.timbre or 0, "Total TTC": f.total_ttc or 0,
                            "Type": f.type_achat or "",
                        })
                    pd.DataFrame(data).to_excel(path, index=False)
                    styled_info(self, "Succès", f"{len(data)} factures exportées.")
            except Exception as e2:
                styled_critical(self, "Erreur", f"Erreur export : {e2}")
        except Exception as e:
            styled_critical(self, "Erreur", f"Erreur export Excel: {e}")

    @Slot()
    def _export_achat_pdf(self):
        """Exporter les factures d'achat directement en fichier PDF."""
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return

        path, _ = QFileDialog.getSaveFileName(
            self, "Enregistrer le PDF",
            f"achats_{self._safe_societe_name(decl)}_{decl.mois:02d}_{decl.annee}.pdf",
            "PDF (*.pdf)"
        )
        if not path:
            return

        try:
            self._save_table_as_pdf(self._achat_table, "Liste des Factures d'Achat", path)
            styled_info(self, "Succès", f"PDF enregistré :\n{path}")
        except Exception as e:
            styled_critical(self, "Erreur", f"Erreur export PDF : {e}")

    def _save_table_as_pdf(self, table, title: str, filepath: str):
        """Génère un PDF à partir d'un QTableWidget et l'enregistre directement."""
        from PySide6.QtGui import QTextDocument, QPageSize, QPageLayout
        from PySide6.QtPrintSupport import QPrinter
        from PySide6.QtCore import QSizeF

        html = self._generate_table_html(table, title)
        doc = QTextDocument()
        doc.setHtml(html)
        doc.setDocumentMargin(10)

        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(filepath)
        printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        printer.setPageOrientation(QPageLayout.Orientation.Landscape)

        rect_pts = printer.pageRect(QPrinter.Unit.Point)
        doc.setPageSize(QSizeF(rect_pts.width(), rect_pts.height()))
        doc.print_(printer)

    @Slot()
    def _export_vente_pdf(self):
        """Exporter les factures de vente directement en fichier PDF."""
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return

        path, _ = QFileDialog.getSaveFileName(
            self, "Enregistrer le PDF des factures de vente",
            f"ventes_{self._safe_societe_name(decl)}_{decl.mois:02d}_{decl.annee}.pdf",
            "PDF (*.pdf)"
        )
        if not path:
            return

        try:
            self._save_table_as_pdf(self._vente_table, "Liste des Factures de Vente", path)
            styled_info(self, "Succès", f"PDF enregistré :\n{path}")
        except Exception as e:
            styled_critical(self, "Erreur", f"Erreur export PDF : {e}")

    @Slot()
    def _export_vente(self):
        """Exporter les factures de vente en fichier Excel (.xlsx)."""
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return

        path, _ = QFileDialog.getSaveFileName(
            self, "Exporter les factures de vente",
            f"ventes_{self._safe_societe_name(decl)}_{decl.mois:02d}_{decl.annee}.xlsx",
            "Excel (*.xlsx)"
        )
        if not path:
            return

        try:
            from openpyxl import Workbook  # type: ignore
            from openpyxl.styles import Font, PatternFill, Alignment, Border, Side  # type: ignore
            from openpyxl.utils import get_column_letter  # type: ignore

            with self._db_session() as session:
                from models import FactureVente
                factures = session.query(FactureVente).filter_by(declaration_id=decl.id).all()
                if not factures:
                    styled_warning(self, "Attention", "Aucune facture à exporter.")
                    return

                wb = Workbook()
                ws = wb.active
                assert ws is not None
                ws.title = "Factures Vente"

                title_font = Font(name="Segoe UI", size=14, bold=True, color="1565C0")
                subtitle_font = Font(name="Segoe UI", size=10, italic=True, color="555555")
                header_font = Font(name="Segoe UI", size=9, bold=True, color="FFFFFF")
                header_fill = PatternFill(start_color="1565C0", end_color="1565C0", fill_type="solid")
                data_font = Font(name="Segoe UI", size=9)
                total_font = Font(name="Segoe UI", size=9, bold=True, color="FFFFFF")
                total_fill = PatternFill(start_color="0D47A1", end_color="0D47A1", fill_type="solid")
                alt_fill = PatternFill(start_color="F5F7FA", end_color="F5F7FA", fill_type="solid")
                border_thin = Border(
                    left=Side(style="thin", color="CCCCCC"),
                    right=Side(style="thin", color="CCCCCC"),
                    top=Side(style="thin", color="CCCCCC"),
                    bottom=Side(style="thin", color="CCCCCC"),
                )
                num_fmt = '#,##0.000'

                societe_nom = decl.societe.raison_sociale if decl and decl.societe else "N/A"

                headers = [
                    "N°", "Client", "N° Facture", "Date",
                    "Timbre", "Base 7%", "TVA 7%", "Base 13%", "TVA 13%",
                    "Base 19%", "TVA 19%", "Base 7.5%", "TVA 7.5%",
                    "Base 15%", "TVA 15%", "Base 22.5%", "TVA 22.5%",
                    "FODEC", "Exonéré", "Total HT", "Total TTC", "Type"
                ]
                col_widths = [6, 28, 16, 12, 10, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 12, 10, 12, 14, 14, 10]
                numeric_cols = {4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20}

                last_col_letter = get_column_letter(len(headers))
                ws.merge_cells(f"A1:{last_col_letter}1")
                ws["A1"] = "Liste des Factures de Vente"
                ws["A1"].font = title_font
                ws["A1"].alignment = Alignment(horizontal="center")

                ws.merge_cells(f"A2:{last_col_letter}2")
                ws["A2"] = f"Société : {societe_nom}  —  Période : {decl.mois:02d}/{decl.annee}"
                ws["A2"].font = subtitle_font
                ws["A2"].alignment = Alignment(horizontal="center")

                ws.row_dimensions[1].height = 28
                ws.row_dimensions[2].height = 20

                row_h = 4
                for c, h in enumerate(headers, 1):
                    cell = ws.cell(row=row_h, column=c, value=h)
                    cell.font = header_font
                    cell.fill = header_fill
                    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                    cell.border = border_thin

                for c, w in enumerate(col_widths, 1):
                    ws.column_dimensions[get_column_letter(c)].width = w

                ws.row_dimensions[row_h].height = 28

                sorted_factures = sorted(factures, key=lambda x: x.ordre or 0)
                totals = [0.0] * len(headers)

                for i, f in enumerate(sorted_factures):
                    r = row_h + 1 + i
                    date_str = f.date_facture.strftime("%d/%m/%Y") if f.date_facture else ""
                    is_avoir = getattr(f, 'type_facture', 'Normal') == 'Avoir'
                    values = [
                        f.ordre or 0,
                        f.client or "",
                        f.facture_numero or "",
                        date_str,
                        f.timbre or 0,
                        f.base_7 or 0,     f.tva_7 or 0,
                        f.base_13 or 0,    f.tva_13 or 0,
                        f.base_19 or 0,    f.tva_19 or 0,
                        f.base_7_5 or 0,  f.tva_7_5 or 0,
                        f.base_15 or 0,   f.tva_15 or 0,
                        f.base_22_5 or 0, f.tva_22_5 or 0,
                        f.fodec or 0,
                        getattr(f, 'ventes_export', 0) or 0,
                        f.total_ht or 0,
                        f.total_ttc or 0,
                        getattr(f, 'type_facture', 'Normal'),
                    ]
                    from openpyxl.styles import Font as _Font, PatternFill as _PFill  # type: ignore
                    avoir_font = _Font(name="Segoe UI", size=9, color="C0392B", italic=True)
                    avoir_fill = _PFill(start_color="FDECEA", end_color="FDECEA", fill_type="solid")
                    for c, val in enumerate(values):
                        cell = ws.cell(row=r, column=c + 1, value=val)
                        cell.font = avoir_font if is_avoir else data_font
                        cell.border = border_thin
                        if c in numeric_cols:
                            cell.number_format = num_fmt
                            cell.alignment = Alignment(horizontal="right")
                            v_num = abs(float(val or 0)) if isinstance(val, (int, float)) else 0.0
                            # Point 5 : Col 4 est le timbre (s'ajoute toujours), les autres montants d'un avoir sont soustraits
                            sign = 1 if (not is_avoir or c == 4) else -1
                            totals[c] += sign * v_num
                        elif c in (0, 3):
                            cell.alignment = Alignment(horizontal="center")
                        else:
                            cell.alignment = Alignment(horizontal="left")

                        if is_avoir:
                            cell.fill = avoir_fill
                        elif i % 2 == 1:
                            cell.fill = alt_fill

                total_row = row_h + 1 + len(sorted_factures)
                ws.cell(row=total_row, column=1, value="TOTAL").font = total_font
                ws.cell(row=total_row, column=1).fill = total_fill
                ws.cell(row=total_row, column=1).alignment = Alignment(horizontal="center")

                for c in range(1, len(headers)):
                    cell = ws.cell(row=total_row, column=c + 1)
                    cell.font = total_font
                    cell.fill = total_fill
                    cell.border = border_thin
                    if c in numeric_cols:
                        cell.value = totals[c]
                        cell.number_format = num_fmt
                        cell.alignment = Alignment(horizontal="right")

                ws.freeze_panes = f"A{row_h + 1}"
                ws.auto_filter.ref = f"A{row_h}:{last_col_letter}{total_row - 1}"
                wb.save(path)
                styled_info(self, "Succès", f"{len(sorted_factures)} factures exportées dans :\n{path}")
        except Exception as e:
            styled_critical(self, "Erreur", f"Erreur export Excel : {e}")

    # ── Actions Vente ──────────────────────────────────────────────────────────
    def _on_vente_double_clicked(self, *args):
        if getattr(self, '_opening_dialog', False):
            return
        row = -1
        col = 0
        if args:
            if isinstance(args[0], QModelIndex) and args[0].isValid():
                row = args[0].row()
                col = args[0].column()
            elif isinstance(args[0], int):
                row = args[0]
                if len(args) > 1 and isinstance(args[1], int):
                    col = args[1]
        if row < 0:
            row = self._vente_table.currentRow()
        if row < 0:
            return

        self._vente_table.selectRow(row)
        self._vente_table.setCurrentCell(row, col)
        it0 = self._vente_table.item(row, 0)
        fid = it0.data(Qt.ItemDataRole.UserRole) if it0 else None
        self._edit_vente(facture_id=fid)

    @Slot()
    def _add_vente(self):
        if not require_write(self):
            return
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        if decl.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE):
            styled_warning(self, "Déclaration verrouillée",
                           "Impossible d'ajouter une facture : la déclaration est validée ou payée.")
            return
        try:
            from vente_facture_dialog_qt import VenteFactureDialogQt
            dlg = VenteFactureDialogQt(self, self.db_manager, decl.id,
                                       callback_save=self._after_vente_save)
            dlg.exec()
        except ImportError:
            styled_info(self, "Info", "Dialog vente Qt non disponible.")
        except Exception as e:
            logger.error(f"_add_vente: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'ouvrir la saisie facture de vente :\n{e}")

    @Slot()
    def _edit_vente(self, *args, facture_id: Optional[int] = None, **kwargs):
        if getattr(self, '_opening_dialog', False):
            return
        if not require_write(self):
            return
        from models import FactureVente
        f = None
        if facture_id is not None:
            try:
                with self._db_readonly_session() as session:
                    f = session.get(FactureVente, facture_id)
                    if f is not None:
                        session.expunge(f)
            except Exception as e:
                logger.debug(f"_get_from_db: {e}")
        if f is None:
            f = self._selected_facture(self._vente_table, FactureVente)
        if not f:
            styled_warning(self, "Attention", "Sélectionnez une facture.")
            return
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        if decl.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE):
            styled_warning(self, "Déclaration verrouillée",
                           "Impossible de modifier une facture : la déclaration est validée ou payée.")
            return
        try:
            self._opening_dialog = True
            from vente_facture_dialog_qt import VenteFactureDialogQt
            # Déterminer l'index de la facture dans la liste triée
            fac_ids = [fv.id for fv in self._sorted_ventes]
            current_idx = fac_ids.index(f.id) if f.id in fac_ids else 0
            dlg = VenteFactureDialogQt(
                self, self.db_manager, decl.id, facture=f,
                callback_save=self._after_vente_save,
                factures_list=self._sorted_ventes,
                current_index=current_idx,
            )
            dlg.exec()
        except ImportError:
            styled_info(self, "Info", "Dialog vente Qt non disponible.")
        except Exception as e:
            logger.error(f"_edit_vente: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'ouvrir la facture de vente :\n{e}")
        finally:
            self._opening_dialog = False

    @Slot()
    def _del_vente(self):
        if not require_write(self):
            return
        from models import FactureVente, StatutDeclaration
        # ── Guard : déclaration chargée ───────────────────────────────────
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        # ── Guard : déclaration non verrouillée ───────────────────────────
        if decl.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE):
            styled_warning(
                self, "Suppression impossible",
                f"La déclaration est {decl.statut.value}.\n"
                "Vous ne pouvez pas supprimer de factures sur une déclaration validée ou payée."
            )
            return
        # ── Guard : sélection ─────────────────────────────────────────────
        fids = self._selected_ids(self._vente_table)
        if not fids:
            styled_warning(self, "Attention", "Sélectionnez au moins une facture.")
            return
        # ── Confirmation ──────────────────────────────────────────────────
        count = len(fids)
        confirm_msg = (
            "Supprimer cette facture de vente ?\nCette action est irréversible."
            if count == 1
            else f"Supprimer ces {count} factures de vente sélectionnées ?\nCette action est irréversible."
        )
        if QMessageBox.question(
            self, "Confirmation", confirm_msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            with self._db_session() as session:
                from models import EcheanceLoyer
                from import_factures_simple_qt import synchroniser_declaration_apres_import_factures
                session.query(EcheanceLoyer).filter(
                    EcheanceLoyer.facture_vente_id.in_(fids)
                ).update({EcheanceLoyer.facture_vente_id: None}, synchronize_session=False)
                for fid in fids:
                    fv = session.query(FactureVente).filter_by(
                        id=fid, declaration_id=decl.id
                    ).first()
                    if fv:
                        session.delete(fv)
                session.flush()
                synchroniser_declaration_apres_import_factures(session, decl.id, mode="vente")
            logger.info(
                f"FactureVente supprimée — {count} facture(s) — ids={fids} — decl={decl.id}"
            )
            self.load_data()
            self._trigger_refresh()
        except Exception as e:
            logger.error(f"_del_vente: {e}", exc_info=True)
            styled_critical(self, "Erreur suppression", str(e))

    def _after_vente_save(self, _result):
        self.load_data()
        self._trigger_refresh()

    @Slot()
    def _view_vente_details(self, _index=None):
        from models import FactureVente
        f = self._selected_facture(self._vente_table, FactureVente)
        if not f:
            return
        
        from PySide6.QtWidgets import QDialog, QScrollArea
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Détails Facture {f.facture_numero}")
        dlg.resize(450, 500)
        vl = QVBoxLayout(dlg)
        
        info = f"""
        <div style="font-family: sans-serif; font-size: 10pt;">
        <h3 style="color: #1565C0;">Client: {f.client}</h3>
        <p><b>N° Facture:</b> {f.facture_numero}</p>
        <p><b>Date:</b> {f.date_facture.strftime("%d/%m/%Y") if f.date_facture else ""}</p>
        <hr/>
        <p><b>Timbre Fiscal:</b> {f.timbre:.3f} D</p>
        <p><b>Total HT:</b> {f.total_ht:.3f} D</p>
        <p><b>Total TVA:</b> {f.total_tva:.3f} D</p>
        <p><b>FODEC:</b> {f.fodec:.3f} D</p>
        <p style="font-size: 12pt; color: #d32f2f;"><b>TOTAL TTC: {f.total_ttc:.3f} D</b></p>
        <hr/>
        <h4>Détails TVA:</h4>
        <ul>
            <li>Taux 7%: Base {f.base_7:.3f}, TVA {f.tva_7:.3f}</li>
            <li>Taux 13%: Base {f.base_13:.3f}, TVA {f.tva_13:.3f}</li>
            <li>Taux 19%: Base {f.base_19:.3f}, TVA {f.tva_19:.3f}</li>
        </ul>
        </div>
        """
        lbl = QLabel(info)
        lbl.setWordWrap(True)
        lbl.setTextFormat(Qt.TextFormat.RichText)
        
        scroll = QScrollArea()
        scroll.setWidget(lbl)
        scroll.setWidgetResizable(True)
        vl.addWidget(scroll)
        
        btn = QPushButton("Fermer")
        btn.clicked.connect(dlg.accept)
        vl.addWidget(btn)
        dlg.exec()

    @Slot()
    def _export_sage100_vente(self):
        """Exporte les factures de vente de la déclaration courante dans un
        fichier texte compatible avec le modèle d'échange Sage 100 (DME)
        « Factures Vente.ema » : un journal de vente avec débit client (TTC) et
        crédits ventes/TVA/FODEC/timbre, sur des comptes comptables paramétrables.
        """
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return

        import config_manager
        current_params = config_manager.get_sage100_vente_params(decl.societe_id)
        dlg = _Sage100ParamsDialog(self, current_params)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_params:
            return
        params = dlg.result_params
        config_manager.set_sage100_vente_params(decl.societe_id, params)

        path, _ = QFileDialog.getSaveFileName(
            self, "Exporter Sage 100 (DME) — Factures Vente",
            f"sage100_ventes_{self._safe_societe_name(decl)}_{decl.mois:02d}_{decl.annee}.txt",
            "Texte (*.txt);;Tous (*.*)"
        )
        if not path:
            return

        try:
            from sqlalchemy.orm import joinedload
            from models import FactureVente
            with self._db_session() as session:
                factures = (session.query(FactureVente)
                            .options(joinedload(FactureVente.tiers_client))
                            .filter_by(declaration_id=decl.id)
                            .order_by(FactureVente.ordre).all())

            if not factures:
                styled_warning(self, "Attention", "Aucune facture de vente à exporter.")
                return

            lignes = []

            def fmt(v):
                try:
                    return f"{float(v or 0):.3f}".replace(".", ",")
                except (TypeError, ValueError):
                    return "0,000"

            def add(date_, piece, compte, libelle, debit, credit, compte_aux=""):
                # Ordre exact attendu par le modèle d'échange Sage 100 (DME) :
                # Journal;Pièce;Date;Libellé;Compte;CompteAux;Débit;Crédit
                lignes.append(
                    f"{params['journal']};{piece};{date_};{libelle};{compte};"
                    f"{compte_aux};{fmt(debit)};{fmt(credit)}")

            taux_comptes = [
                ("tva_19",   params.get('compte_tva19'),   "19%"),
                ("tva_13",   params.get('compte_tva13'),   "13%"),
                ("tva_7",    params.get('compte_tva7'),    "7%"),
                ("tva_7_5",  params.get('compte_tva7_5'),  "7.5%"),
                ("tva_15",   params.get('compte_tva15'),   "15%"),
                ("tva_22_5", params.get('compte_tva22_5'), "22.5%"),
            ]

            for f in factures:
                num = f.facture_numero or ""
                dt = f.date_facture.strftime("%d/%m/%Y") if f.date_facture else ""
                is_avoir = getattr(f, 'type_facture', 'Normal') == 'Avoir'
                lib = f"{'Avoir' if is_avoir else 'Facture'} {(f.client or 'Client').strip()} N° {num}"

                r_ht = round(abs(float(f.total_ht or 0)), 3)
                r_tvas = []
                for attr, compte, _label in taux_comptes:
                    montant = round(abs(float(getattr(f, attr, 0) or 0)), 3)
                    if montant > 0 and compte:
                        r_tvas.append((compte, montant))

                r_fodec = round(abs(float(f.fodec or 0)), 3) if abs(float(f.fodec or 0)) > 0 else 0.0
                r_timbre = round(abs(float(f.timbre or 0)), 3) if abs(float(f.timbre or 0)) > 0 else 0.0

                # Somme exacte des composantes arrondies pour garantir l'équilibre strict Débit == Crédit
                r_ttc = round(r_ht + sum(m for _, m in r_tvas) + r_fodec + r_timbre, 3)

                if r_ttc <= 0 and r_ht <= 0:
                    continue

                t_cli = getattr(f, "tiers_client", None)
                aux_tiers = t_cli.get_compte_tiers(f.societe_id) if (t_cli is not None and hasattr(t_cli, "get_compte_tiers")) else ""
                aux = aux_tiers or params.get('compte_tiers', '')
                if not is_avoir:
                    # Facture normale : Débit Client TTC, Crédits Produits & Taxes
                    if r_ttc > 0:
                        add(dt, num, params['compte_client'], lib, r_ttc, 0, compte_aux=aux)
                    if r_ht > 0:
                        add(dt, num, params['compte_vente'], lib, 0, r_ht)
                    for compte, montant in r_tvas:
                        add(dt, num, compte, lib, 0, montant)
                    if r_fodec > 0 and params.get('compte_fodec'):
                        add(dt, num, params['compte_fodec'], lib, 0, r_fodec)
                    if r_timbre > 0 and params.get('compte_timbre'):
                        add(dt, num, params['compte_timbre'], lib, 0, r_timbre)
                else:
                    # Avoir : Débits Produits & Taxes, Crédit Client TTC
                    if r_ttc > 0:
                        add(dt, num, params['compte_client'], lib, 0, r_ttc, compte_aux=aux)
                    if r_ht > 0:
                        add(dt, num, params['compte_vente'], lib, r_ht, 0)
                    for compte, montant in r_tvas:
                        add(dt, num, compte, lib, montant, 0)
                    if r_fodec > 0 and params.get('compte_fodec'):
                        add(dt, num, params['compte_fodec'], lib, r_fodec, 0)
                    if r_timbre > 0 and params.get('compte_timbre'):
                        add(dt, num, params['compte_timbre'], lib, r_timbre, 0)

            if not lignes:
                styled_warning(self, "Attention", "Aucune ligne à exporter (montants nuls).")
                return

            # Encodage ANSI (Windows-1252), SANS BOM — format attendu par Sage 100
            with open(path, "w", encoding="cp1252", errors="replace", newline="") as fh:
                fh.write("\r\n".join(lignes) + "\r\n")

            total_ttc = sum((-1 if getattr(f, 'type_facture', 'Normal') == 'Avoir' else 1) * abs(float(f.total_ttc or 0)) for f in factures)
            styled_info(
                self, "Export Sage 100 réussi ✅",
                f"Fichier : {os.path.basename(path)}\n"
                f"Journal : {params['journal']}\n"
                f"Factures : {len(factures)}  →  {total_ttc:,.3f} D TTC\n"
                f"Lignes d'écriture : {len(lignes)}\n\n"
                "⚠️ Les écritures respectent l'équilibre strict Débit = Crédit et le format décimal Sage (virgule)."
            )
        except Exception as e:
            logger.error(f"_export_sage100_vente: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    @Slot()
    def _export_sage100_achat(self):
        """Exporte les factures d'achat de la déclaration courante dans un
        fichier texte compatible avec le modèle d'échange Sage 100 (DME) :
        journal d'achats avec débits achats/TVA/timbre et crédit fournisseur (TTC),
        sur des comptes comptables paramétrables.
        """
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return

        import config_manager
        current_params = config_manager.get_sage100_achat_params(decl.societe_id)
        dlg = _Sage100ParamsDialog(self, current_params, title="Paramètres export Sage 100 (DME) — Achats", fields=SAGE_ACHAT_FIELDS)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_params:
            return
        params = dlg.result_params
        config_manager.set_sage100_achat_params(decl.societe_id, params)

        path, _ = QFileDialog.getSaveFileName(
            self, "Exporter Sage 100 (DME) — Factures Achat",
            f"sage100_achats_{self._safe_societe_name(decl)}_{decl.mois:02d}_{decl.annee}.txt",
            "Texte (*.txt);;Tous (*.*)"
        )
        if not path:
            return

        try:
            from sqlalchemy.orm import joinedload
            from models import FactureAchat
            with self._db_session() as session:
                factures = (session.query(FactureAchat)
                            .options(joinedload(FactureAchat.tiers_fournisseur))
                            .filter_by(declaration_id=decl.id)
                            .order_by(FactureAchat.ordre).all())

            if not factures:
                styled_warning(self, "Attention", "Aucune facture d'achat à exporter.")
                return

            lignes = []

            def fmt(v):
                try:
                    return f"{float(v or 0):.3f}".replace(".", ",")
                except (TypeError, ValueError):
                    return "0,000"

            def add(date_, piece, compte, libelle, debit, credit, compte_aux=""):
                lignes.append(
                    f"{params['journal']};{piece};{date_};{libelle};{compte};"
                    f"{compte_aux};{fmt(debit)};{fmt(credit)}")

            for f in factures:
                num = f.facture_numero or f"FA{f.ordre or 1}"
                dt = f.date_facture.strftime("%d/%m/%Y") if f.date_facture else ""
                fournisseur_nom = (f.fournisseur or "Fournisseur").strip()
                is_avoir = getattr(f, 'type_facture', 'Normal') == 'Avoir'
                lib = f"{'Avoir' if is_avoir else 'Facture'} {fournisseur_nom} N° {num}"

                # Code auxiliaire : compte tiers spécifique au dossier si configuré, sinon compte_tiers par défaut
                t_frn = getattr(f, "tiers_fournisseur", None)
                aux_tiers = t_frn.get_compte_tiers(f.societe_id) if (t_frn is not None and hasattr(t_frn, "get_compte_tiers")) else ""
                aux = aux_tiers or params.get('compte_tiers', '')

                r_ht = round(abs(float(f.total_ht or 0)), 3)
                r_tva19 = round(abs(float(f.tva_19 or 0)), 3) if abs(float(f.tva_19 or 0)) > 0 and not getattr(f, 'tva_19_non_ded', False) else 0.0
                r_tva13 = round(abs(float(f.tva_13 or 0)), 3) if abs(float(f.tva_13 or 0)) > 0 and not getattr(f, 'tva_13_non_ded', False) else 0.0
                r_tva7  = round(abs(float(f.tva_7 or 0)), 3) if abs(float(f.tva_7 or 0)) > 0 and not getattr(f, 'tva_7_non_ded', False) else 0.0
                r_timbre = round(abs(float(f.timbre or 0)), 3) if abs(float(f.timbre or 0)) > 0 else 0.0

                # Prise en compte de la TVA non déductible dans le compte de charges HT
                tva_non_ded = 0.0
                if getattr(f, 'tva_19_non_ded', False):
                    tva_non_ded += round(abs(float(f.tva_19 or 0)), 3)
                if getattr(f, 'tva_13_non_ded', False):
                    tva_non_ded += round(abs(float(f.tva_13 or 0)), 3)
                if getattr(f, 'tva_7_non_ded', False):
                    tva_non_ded += round(abs(float(f.tva_7 or 0)), 3)

                r_charge = round(r_ht + tva_non_ded, 3)
                r_ttc = round(r_charge + r_tva19 + r_tva13 + r_tva7 + r_timbre, 3)

                if r_ttc <= 0 and r_charge <= 0:
                    continue

                if not is_avoir:
                    # Facture normale : Débits Charges & Taxes, Crédit Fournisseur TTC
                    if r_charge > 0 and params.get('compte_achat'):
                        add(dt, num, params['compte_achat'], lib, r_charge, 0)
                    if r_tva19 > 0 and params.get('compte_tva19'):
                        add(dt, num, params['compte_tva19'], lib, r_tva19, 0)
                    if r_tva13 > 0 and params.get('compte_tva13'):
                        add(dt, num, params['compte_tva13'], lib, r_tva13, 0)
                    if r_tva7 > 0 and params.get('compte_tva7'):
                        add(dt, num, params['compte_tva7'], lib, r_tva7, 0)
                    if r_timbre > 0 and params.get('compte_timbre'):
                        add(dt, num, params['compte_timbre'], lib, r_timbre, 0)
                    if r_ttc > 0:
                        add(dt, num, params['compte_fournisseur'], lib, 0, r_ttc, compte_aux=aux)
                else:
                    # Avoir fournisseur : Débit Fournisseur TTC, Crédits Charges & Taxes
                    if r_ttc > 0:
                        add(dt, num, params['compte_fournisseur'], lib, r_ttc, 0, compte_aux=aux)
                    if r_charge > 0 and params.get('compte_achat'):
                        add(dt, num, params['compte_achat'], lib, 0, r_charge)
                    if r_tva19 > 0 and params.get('compte_tva19'):
                        add(dt, num, params['compte_tva19'], lib, 0, r_tva19)
                    if r_tva13 > 0 and params.get('compte_tva13'):
                        add(dt, num, params['compte_tva13'], lib, 0, r_tva13)
                    if r_tva7 > 0 and params.get('compte_tva7'):
                        add(dt, num, params['compte_tva7'], lib, 0, r_tva7)
                    if r_timbre > 0 and params.get('compte_timbre'):
                        add(dt, num, params['compte_timbre'], lib, 0, r_timbre)

            if not lignes:
                styled_warning(self, "Attention", "Aucune ligne à exporter (montants nuls).")
                return

            with open(path, "w", encoding="cp1252", errors="replace", newline="") as fh:
                fh.write("\r\n".join(lignes) + "\r\n")

            total_ttc = sum((-1 if getattr(f, 'type_facture', 'Normal') == 'Avoir' else 1) * abs(float(f.total_ttc or 0)) for f in factures)
            styled_info(
                self, "Export Sage 100 Achats réussi ✅",
                f"Fichier : {os.path.basename(path)}\n"
                f"Journal : {params['journal']}\n"
                f"Factures : {len(factures)}  →  {total_ttc:,.3f} D TTC\n"
                f"Lignes d'écriture : {len(lignes)}\n\n"
                "⚠️ Les écritures respectent l'équilibre strict Débit = Crédit et le format décimal Sage (virgule)."
            )
        except Exception as e:
            logger.error(f"_export_sage100_achat: {e}", exc_info=True)
            styled_critical(self, "Erreur", str(e))

    @Slot()
    def _rapprochement_tej(self):
        """Ouvre le dialogue de rapprochement entre les factures d'achat >= 1000 DT TTC
        et les certificats de retenue à la source TEJ de la période.

        CORRECTIFS :
          • Point 1 : inclut aussi les factures des mois précédents non encore rapprochées
            (is_rapproche_tej = False) pour la même société.
          • Point 2 : passe db_session_factory au dialogue pour la persistance.
          • DetachedInstanceError : session READ-ONLY + joinedload(tiers_fournisseur)
        """
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return

        try:
            from models import FactureAchat, RetenueDetail
            from sqlalchemy.orm import joinedload
            with self._db_readonly_session() as session:
                # Factures du mois courant
                factures_mois = (session.query(FactureAchat)
                                 .options(joinedload(FactureAchat.tiers_fournisseur))
                                 .filter_by(declaration_id=decl.id)
                                 .order_by(FactureAchat.date_facture.asc(),
                                           FactureAchat.id.asc())
                                 .all())
                # Factures des mois STRICTEMENT précédents non encore rapprochées (Point 1)
                factures_precedentes = []
                if getattr(decl, 'societe_id', None):
                    from sqlalchemy import and_, or_
                    from models import DeclarationMensuelle
                    prev_period_cond = or_(
                        DeclarationMensuelle.annee < decl.annee,
                        and_(
                            DeclarationMensuelle.annee == decl.annee,
                            DeclarationMensuelle.mois < decl.mois,
                        ),
                    )
                    factures_precedentes = (
                        session.query(FactureAchat)
                        .join(DeclarationMensuelle, FactureAchat.declaration_id == DeclarationMensuelle.id)
                        .options(joinedload(FactureAchat.tiers_fournisseur))
                        .filter(
                            FactureAchat.societe_id == decl.societe_id,
                            prev_period_cond,
                            FactureAchat.total_ttc > 0.0,
                            (FactureAchat.is_rapproche_tej == False)  # noqa: E712
                            | (FactureAchat.is_rapproche_tej.is_(None)),
                        )
                        .order_by(FactureAchat.date_facture.asc(), FactureAchat.id.asc())
                        .all()
                    )
                # Dédupliquer factures et certificats par ID (évite tout doublon visuel)
                seen_f_ids: set[int] = set()
                factures = []
                for _fa in (factures_mois + factures_precedentes):
                    if _fa.id not in seen_f_ids:
                        seen_f_ids.add(_fa.id)
                        factures.append(_fa)

                details_mois = (session.query(RetenueDetail)
                                .filter_by(declaration_id=decl.id).all())
                # Proposition 3 : Inclure uniquement les retenues TEJ des mois STRICTEMENT précédents
                details_precedents = []
                if getattr(decl, 'societe_id', None):
                    from sqlalchemy import and_, or_
                    from models import DeclarationMensuelle
                    prev_period_cond_d = or_(
                        DeclarationMensuelle.annee < decl.annee,
                        and_(
                            DeclarationMensuelle.annee == decl.annee,
                            DeclarationMensuelle.mois < decl.mois,
                        ),
                    )
                    details_precedents = (
                        session.query(RetenueDetail)
                        .join(DeclarationMensuelle, RetenueDetail.declaration_id == DeclarationMensuelle.id)
                        .filter(
                            DeclarationMensuelle.societe_id == decl.societe_id,
                            prev_period_cond_d,
                            RetenueDetail.facture_achat_id.is_(None),
                            (RetenueDetail.statut_tej != 'Annulé') | (RetenueDetail.statut_tej.is_(None))
                        )
                        .all()
                    )
                seen_d_ids: set[int] = set()
                details = []
                for _det in (details_mois + details_precedents):
                    if _det.id not in seen_d_ids and not _is_retenue_salaire(_det):
                        seen_d_ids.add(_det.id)
                        details.append(_det)
                from models import Societe
                soc = session.query(Societe).filter_by(id=decl.societe_id).first() \
                    if getattr(decl, 'societe_id', None) else None
                societe_nom = (soc.raison_sociale or "N/A") if soc else "N/A"

            dlg = _RapprochementTejDialog(
                self, decl, factures, details, societe_nom=societe_nom,
                db_session_factory=self._db_session
            )
            dlg.exec()
            # Proposition 4 : Recharger les données si le rapprochement a été validé ou modifié
            if getattr(dlg, '_rapprochement_modifie', False):
                self.load_data(decl)
        except Exception as e:
            logger.error(f"_rapprochement_tej: {e}", exc_info=True)
            styled_critical(self, "Erreur Rapprochement TEJ", str(e))

    # ── Actions Taxes ──────────────────────────────────────────────────────────
    @Slot()
    def _recalc_timbre(self):
        if not require_write(self):
            return
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        if decl.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE):
            styled_warning(self, "Déclaration verrouillée",
                           "Impossible de recalculer le timbre : la déclaration est validée ou payée.")
            return
        try:
            with self._db_session() as session:
                from models import FactureVente, TimbreFiscal
                factures = session.query(FactureVente).filter_by(declaration_id=decl.id).all()
                total = sum(f.timbre or 0 for f in factures)
                
                # Mise à jour de l'objet TimbreFiscal
                timbre = session.query(TimbreFiscal).filter_by(declaration_id=decl.id).first()
                if not timbre:
                    timbre = TimbreFiscal(declaration_id=decl.id, nature_piece="Total timbres", taxe_due=total)
                    session.add(timbre)
                else:
                    timbre.taxe_due = total
                session.flush()
                from models import DeclarationMensuelle
                decl_obj = session.get(DeclarationMensuelle, decl.id)
                if decl_obj is not None:
                    decl_obj.calculate_total()
            self.load_data()
            self._trigger_refresh()
            styled_info(self, "Succès", f"Timbre recalculé: {total:.3f} D")
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    @Slot()
    def _recalc_fodec(self):
        if not require_write(self):
            return
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        if decl.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE):
            styled_warning(self, "Déclaration verrouillée",
                           "Impossible de recalculer le FODEC : la déclaration est validée ou payée.")
            return
        try:
            with self._db_session() as session:
                from models import FactureVente, AutresTaxesCA
                factures = session.query(FactureVente).filter_by(declaration_id=decl.id).all()
                def _sign_v(f):
                    return -1 if getattr(f, 'type_facture', 'Normal') == 'Avoir' else 1
                total_fodec = max(0.0, round(sum(_sign_v(f) * abs(f.fodec or 0) for f in factures), 3))
                total_base = (
                    max(
                        0.0,
                        round(
                            sum(
                                _sign_v(f) * (
                                    abs(f.base_fodec or 0)
                                    if abs(f.base_fodec or 0) > 0
                                    else (abs(f.total_ht or 0) if abs(f.fodec or 0) > 0 else 0.0)
                                )
                                for f in factures
                            ),
                            3,
                        ),
                    )
                    if total_fodec > 0.0
                    else 0.0
                )
                
                taxe = session.query(AutresTaxesCA).filter_by(declaration_id=decl.id, code=1).first()
                if not taxe:
                    taxe = AutresTaxesCA(
                        declaration_id=decl.id, code=1, 
                        intitule="FODEC", base=total_base, 
                        taux=0.01, unite='%', montant=total_fodec
                    )
                    session.add(taxe)
                else:
                    taxe.base = total_base
                    taxe.montant = total_fodec
                session.flush()
                from models import DeclarationMensuelle
                decl_obj = session.get(DeclarationMensuelle, decl.id)
                if decl_obj is not None:
                    decl_obj.calculate_total()
            self.load_data()
            self._trigger_refresh()
            styled_info(self, "Succès", f"FODEC recalculé: {total_fodec:.3f} D")
        except Exception as e:
            styled_critical(self, "Erreur", str(e))

    # ── Import Excel (Modèle Simple + PolySoft) ───────────────────────────────
    @Slot()
    def _open_import_achat(self):
        """Ouvre le dialogue d'import Excel simple des factures d'achat (avec téléchargement exemple)."""
        if not require_write(self):
            return
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        if decl.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
            styled_warning(self, "Déclaration verrouillée",
                           f"Impossible d'importer des factures : la déclaration est {decl.statut.value}.")
            return
        from import_factures_simple_qt import ImportFacturesDialogQt
        dlg = ImportFacturesDialogQt(
            self, self.db_manager, declaration_id=int(decl.id), societe_id=int(decl.societe_id), mode="achat"
        )
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.imported_count > 0:
            self.load_data()
            self._trigger_refresh()

    @Slot()
    def _open_import_vente(self):
        """Ouvre le dialogue d'import Excel des factures de vente (Modèle Simple + Modèle PolySoft)."""
        if not require_write(self):
            return
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        if decl.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
            styled_warning(self, "Déclaration verrouillée",
                           f"Impossible d'importer des factures : la déclaration est {decl.statut.value}.")
            return
        from import_factures_simple_qt import ImportFacturesDialogQt
        dlg = ImportFacturesDialogQt(
            self,
            self.db_manager,
            declaration_id=int(decl.id),
            societe_id=int(decl.societe_id),
            mode="vente",
            polysoft_callback=self._import_classeur1,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.imported_count > 0:
            self.load_data()
            self._trigger_refresh()

    @Slot()
    def _import_classeur1(self):
        """Importer factures de vente depuis Classeur1.xlsx."""
        if not require_write(self):
            return
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        if decl.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
            styled_warning(self, "Déclaration verrouillée",
                           f"Impossible d'importer des factures : la déclaration est {decl.statut.value}.")
            return

        path, _ = QFileDialog.getOpenFileName(self, "Sélectionner Classeur1.xlsx", "", "Excel (*.xlsx *.xls)")
        if not path:
            return

        try:
            import pandas as pd
            xls = pd.ExcelFile(path)
            sheet_names = xls.sheet_names

            # Recherche dynamique des feuilles TVA et Factures indépendamment des lignes vides
            def _extract_sheet(required_cols, preferred_names):
                sorted_sheets = sorted(
                    sheet_names,
                    key=lambda s: 0 if any(p.lower() in s.lower() for p in preferred_names) else 1
                )
                for sn in sorted_sheets:
                    try:
                        raw_df = pd.read_excel(xls, sheet_name=sn, header=None)
                    except Exception:
                        continue
                    if raw_df.empty:
                        continue
                    for r_idx in range(min(50, len(raw_df))):
                        row_vals = [str(x).upper().strip() for x in raw_df.iloc[r_idx] if pd.notna(x)]
                        if all(any(req in v for v in row_vals) for req in required_cols):
                            out_df = raw_df.iloc[r_idx + 1:].copy()
                            out_df.columns = [str(x).strip() for x in raw_df.iloc[r_idx]]
                            return out_df
                return None

            df1 = _extract_sheet(['NUMFAC', 'TAUXTVA', 'ASSIETTE'], ['feuil1', 'tva'])
            df2 = _extract_sheet(['NUMFAC', 'DATFAC'], ['feuil2', 'facture', 'vente'])
            if df2 is None:
                df2 = _extract_sheet(['NUMFAC'], ['feuil2', 'facture', 'vente'])

            # Traitement des lignes de TVA
            detail_tva = {}
            if df1 is not None:
                df1.columns = [str(c).lower().strip() for c in df1.columns]
                for _, row in df1.iterrows():
                    numfac = str(row.get("numfac", "")).strip()
                    if not numfac or numfac.lower() == "nan":
                        continue
                    
                    try:
                        taux_raw = float(str(row.get("tauxtva", 0)).replace(",", "."))
                    except (ValueError, TypeError):
                        taux_raw = 0.0
                    if 0 < taux_raw < 1:
                        taux_val = round(taux_raw * 100, 1)
                    else:
                        taux_val = round(taux_raw, 1)

                    try:
                        assiette = float(str(row.get("assiette", 0)).replace(",", ".") or 0)
                    except (ValueError, TypeError):
                        assiette = 0.0
                    try:
                        montant = float(str(row.get("montant", 0)).replace(",", ".") or 0)
                    except (ValueError, TypeError):
                        montant = 0.0
                    try:
                        mnt_fodec = float(str(row.get("mntfodec", 0)).replace(",", ".") or 0)
                    except (ValueError, TypeError):
                        mnt_fodec = 0.0
                    
                    if numfac not in detail_tva:
                        detail_tva[numfac] = {
                            "b0": 0.0,
                            "b7": 0.0, "t7": 0.0,
                            "b13": 0.0, "t13": 0.0,
                            "b19": 0.0, "t19": 0.0,
                            "b7_5": 0.0, "t7_5": 0.0,
                            "b15": 0.0, "t15": 0.0,
                            "b22_5": 0.0, "t22_5": 0.0,
                            "fod": 0.0,
                        }
                    d = detail_tva[numfac]
                    if taux_val == 0:
                        d["b0"] += assiette
                    elif taux_val == 7:
                        d["b7"] += assiette
                        d["t7"] += montant
                    elif taux_val == 13:
                        d["b13"] += assiette
                        d["t13"] += montant
                    elif taux_val == 19:
                        d["b19"] += assiette
                        d["t19"] += montant
                    elif taux_val == 7.5:
                        d["b7_5"] += assiette
                        d["t7_5"] += montant
                    elif taux_val == 15:
                        d["b15"] += assiette
                        d["t15"] += montant
                    elif taux_val == 22.5:
                        d["b22_5"] += assiette
                        d["t22_5"] += montant
                    else:
                        d["b19"] += assiette
                        d["t19"] += montant
                    d["fod"] += mnt_fodec

            AVOIR_TYPES = {"AC", "AV", "AVOIR", "A"}
            ventes = []
            
            if df2 is not None:
                df2.columns = [str(c).lower().strip() for c in df2.columns]
                for idx, row in df2.iterrows():
                    numfac = str(row.get("numfac", "")).strip()
                    if not numfac or numfac.lower() == "nan":
                        continue
                    
                    typfac_val = str(row.get("typfac", "") or row.get("typ_fac", "") or row.get("type", "") or "").strip().upper()
                    num_upper = numfac.upper()
                    is_avoir = (typfac_val in AVOIR_TYPES) or num_upper.startswith("AV") or num_upper.startswith("FAV") or ("AVOIR" in num_upper)
                    type_facture = "Avoir" if is_avoir else "Normal"

                    d = detail_tva.get(numfac, {})
                    t_val = row.get("valtimbre", None)
                    if t_val is None or pd.isna(t_val) or str(t_val).strip() == "":
                        t_val = row.get("timbre", 0)
                    try:
                        timbre_f = abs(float(str(t_val).replace(",", "."))) if pd.notnull(t_val) else 0.0
                    except (ValueError, TypeError):
                        timbre_f = 1.0 if bool(t_val) else 0.0

                    try:
                        total_ht = abs(float(str(row.get("smhtn", 0) or row.get("smhtb", 0) or 0).replace(",", ".")))
                    except (ValueError, TypeError):
                        total_ht = 0.0
                    
                    try:
                        total_tva = abs(float(str(row.get("smtva", 0) or 0).replace(",", ".")))
                    except (ValueError, TypeError):
                        total_tva = 0.0

                    try:
                        total_ttc = abs(float(str(row.get("mntbon", 0) or 0).replace(",", ".")))
                    except (ValueError, TypeError):
                        total_ttc = 0.0

                    try:
                        fodec_feuil2 = abs(float(str(row.get("smfodec", 0) or 0).replace(",", ".")))
                    except (ValueError, TypeError):
                        fodec_feuil2 = 0.0

                    fod_val = abs(d.get("fod", 0)) or fodec_feuil2

                    b0 = abs(d.get("b0", 0))
                    b7 = abs(d.get("b7", 0))
                    t7 = abs(d.get("t7", 0))
                    b13 = abs(d.get("b13", 0))
                    t13 = abs(d.get("t13", 0))
                    b19 = abs(d.get("b19", 0))
                    t19 = abs(d.get("t19", 0))
                    b7_5 = abs(d.get("b7_5", 0))
                    t7_5 = abs(d.get("t7_5", 0))
                    b15 = abs(d.get("b15", 0))
                    t15 = abs(d.get("t15", 0))
                    b22_5 = abs(d.get("b22_5", 0))
                    t22_5 = abs(d.get("t22_5", 0))

                    # Si Feuil1 non présente pour cette facture mais Feuil2 a des montants
                    sum_taxable_bases = b7 + b13 + b19 + b7_5 + b15 + b22_5
                    if near_zero(sum_taxable_bases) and near_zero(b0) and total_ht > 0:
                        if near_zero(total_tva):
                            b0 = total_ht
                        else:
                            ratio = total_tva / total_ht if total_ht > 0 else 0
                            if abs(ratio - 0.07) < 0.02:
                                b7 = total_ht
                                t7 = total_tva
                            elif abs(ratio - 0.13) < 0.02:
                                b13 = total_ht
                                t13 = total_tva
                            else:
                                b19 = total_ht
                                t19 = total_tva

                    calculated_tva = t7 + t13 + t19 + t7_5 + t15 + t22_5
                    final_tva = total_tva if total_tva > 0 else calculated_tva

                    if near_zero(total_ttc):
                        total_ttc = total_ht + final_tva + fod_val + timbre_f

                    date_val = None
                    if pd.notnull(row.get("datfac")):
                        try:
                            date_val = pd.to_datetime(row.get("datfac")).to_pydatetime()
                        except Exception:
                            pass

                    ventes.append({
                        "ordre": len(ventes) + 1,
                        "num": numfac,
                        "client": str(row.get("raisoc", "") or row.get("codcli", "") or "").strip(),
                        "date": date_val,
                        "type_facture": type_facture,
                        "ventes_export": 0.0,
                        "ventes_suspens": b0,
                        "base_7": b7, "tva_7": t7,
                        "base_13": b13, "tva_13": t13,
                        "base_19": b19, "tva_19": t19,
                        "base_7_5": b7_5, "tva_7_5": t7_5,
                        "base_15": b15, "tva_15": t15,
                        "base_22_5": b22_5, "tva_22_5": t22_5,
                        "fodec": fod_val,
                        "base_fodec": total_ht if fod_val > 0 else 0.0,
                        "timbre": timbre_f,
                        "total_ht": total_ht,
                        "total_tva": final_tva,
                        "total_ttc": total_ttc,
                    })

            if not ventes:
                styled_warning(self, "Attention", "Aucune facture valide trouvée.")
                return

            if QMessageBox.question(self, "Confirmation", 
                                    f"Importer {len(ventes)} factures ?\nLes factures existantes seront supprimées.",
                                    QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return

            with self._db_session() as session:
                from models import EcheanceLoyer, FactureVente, DeclarationMensuelle, TimbreFiscal, AutresTaxesCA, TVA
                decl_obj = session.query(DeclarationMensuelle).filter_by(id=decl.id).first()
                if decl_obj and decl_obj.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
                    styled_warning(self, "Déclaration verrouillée", f"Import impossible : déclaration {decl_obj.statut.value}.")
                    return
                old_fv_ids = [
                    rid for (rid,) in session.query(FactureVente.id).filter_by(declaration_id=decl.id).all()
                ]
                if old_fv_ids:
                    session.query(EcheanceLoyer).filter(
                        EcheanceLoyer.facture_vente_id.in_(old_fv_ids)
                    ).update({EcheanceLoyer.facture_vente_id: None}, synchronize_session=False)
                session.query(FactureVente).filter_by(declaration_id=decl.id).delete(synchronize_session=False)

                tot_timbre = 0.0
                tot_fodec = 0.0
                tot_base_fodec = 0.0

                for v in ventes:
                    is_av = (v.get("type_facture") == "Avoir")
                    sign_v = -1 if is_av else 1
                    tot_timbre += abs(v.get("timbre", 0.0) or 0.0)
                    tot_fodec += sign_v * abs(v.get("fodec", 0.0) or 0.0)
                    tot_base_fodec += sign_v * abs(v.get("base_fodec", 0.0) or 0.0)

                    fv = FactureVente(
                        declaration_id=decl.id, societe_id=decl.societe_id,
                        ordre=v["ordre"],
                        facture_numero=v["num"], date_facture=v["date"], client=v["client"],
                        type_facture=v["type_facture"],
                        ventes_export=v["ventes_export"],
                        ventes_suspens=v["ventes_suspens"],
                        base_7=v["base_7"], tva_7=v["tva_7"],
                        base_13=v["base_13"], tva_13=v["tva_13"],
                        base_19=v["base_19"], tva_19=v["tva_19"],
                        base_7_5=v.get("base_7_5", 0.0), tva_7_5=v.get("tva_7_5", 0.0),
                        base_15=v.get("base_15", 0.0), tva_15=v.get("tva_15", 0.0),
                        base_22_5=v.get("base_22_5", 0.0), tva_22_5=v.get("tva_22_5", 0.0),
                        base_fodec=v.get("base_fodec", 0.0), fodec=v["fodec"],
                        timbre=v["timbre"],
                        total_ht=v["total_ht"], total_tva=v["total_tva"], total_ttc=v["total_ttc"]
                    )
                    session.add(fv)

                # Auto-sync Timbre Fiscal
                timbre_rec = session.query(TimbreFiscal).filter_by(declaration_id=decl.id).first()
                if not timbre_rec:
                    timbre_rec = TimbreFiscal(declaration_id=decl.id, nature_piece="Total timbres", taxe_due=tot_timbre)
                    session.add(timbre_rec)
                else:
                    timbre_rec.taxe_due = tot_timbre

                # Auto-sync FODEC
                taxe_fodec = session.query(AutresTaxesCA).filter_by(declaration_id=decl.id, code=1).first()
                if tot_fodec > 0:
                    if not taxe_fodec:
                        from constants import CODES_AUTRES_TAXES
                        intitule_fodec = CODES_AUTRES_TAXES.get(1, ("FODEC", 0.01, "%"))[0]
                        taxe_fodec = AutresTaxesCA(
                            declaration_id=decl.id, code=1, intitule=intitule_fodec,
                            base=tot_base_fodec, taux=0.01, unite="%", montant=tot_fodec
                        )
                        session.add(taxe_fodec)
                    else:
                        taxe_fodec.base = tot_base_fodec
                        taxe_fodec.montant = tot_fodec
                elif taxe_fodec is not None:
                    taxe_fodec.base = 0.0
                    taxe_fodec.montant = 0.0

                # Auto-sync TVA collectée
                def _sign(v_item):
                    return -1 if v_item.get("type_facture") == "Avoir" else 1

                c7   = sum(_sign(v) * abs(v.get("base_7", 0.0) or 0.0) for v in ventes)
                t7   = sum(_sign(v) * abs(v.get("tva_7", 0.0) or 0.0) for v in ventes)
                c13  = sum(_sign(v) * abs(v.get("base_13", 0.0) or 0.0) for v in ventes)
                t13  = sum(_sign(v) * abs(v.get("tva_13", 0.0) or 0.0) for v in ventes)
                c19  = sum(_sign(v) * abs(v.get("base_19", 0.0) or 0.0) for v in ventes)
                t19  = sum(_sign(v) * abs(v.get("tva_19", 0.0) or 0.0) for v in ventes)
                caut = (sum(_sign(v) * abs(v.get("base_7_5", 0.0) or 0.0) for v in ventes) +
                        sum(_sign(v) * abs(v.get("base_15", 0.0) or 0.0) for v in ventes) +
                        sum(_sign(v) * abs(v.get("base_22_5", 0.0) or 0.0) for v in ventes))
                taut = (sum(_sign(v) * abs(v.get("tva_7_5", 0.0) or 0.0) for v in ventes) +
                        sum(_sign(v) * abs(v.get("tva_15", 0.0) or 0.0) for v in ventes) +
                        sum(_sign(v) * abs(v.get("tva_22_5", 0.0) or 0.0) for v in ventes))
                total_c = round(t7 + t13 + t19 + taut, 3)

                tva_rec = session.query(TVA).filter_by(declaration_id=decl.id).first()
                if not tva_rec:
                    tva_rec = TVA(declaration_id=decl.id)
                    session.add(tva_rec)
                tva_rec.ca_taux_7_base = c7
                tva_rec.ca_taux_7_tva = t7
                tva_rec.ca_taux_13_base = c13
                tva_rec.ca_taux_13_tva = t13
                tva_rec.ca_taux_19_base = c19
                tva_rec.ca_taux_19_tva = t19
                tva_rec.ca_taux_autre_base = caut
                tva_rec.ca_taux_autre_tva = taut
                tva_rec.total_tva_collectee = total_c

                ded = tva_rec.total_tva_deductible or 0.0
                rep = tva_rec.report_mois_precedent or 0.0
                if total_c > (ded + rep):
                    tva_rec.tva_a_payer = round(total_c - (ded + rep), 3)
                    tva_rec.reste_a_payer = tva_rec.tva_a_payer
                    tva_rec.montant_restituable = 0.0
                else:
                    tva_rec.tva_a_payer = 0.0
                    tva_rec.reste_a_payer = 0.0
                    tva_rec.montant_restituable = round((ded + rep) - total_c, 3)

                if decl_obj:
                    decl_obj.calculate_total()
            
            self.load_data()
            self._trigger_refresh()
            styled_info(self, "Succès", f"{len(ventes)} factures importées avec ventilation TVA.")
                
        except Exception as e:
            logger.error(f"_import_classeur1: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Erreur lors de l'import : {e}")