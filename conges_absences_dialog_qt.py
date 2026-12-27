# -*- coding: utf-8 -*-
"""
Gestion des Congés Payés & Absences Exceptionnelles Payées (PySide6).
- Calcul automatique du solde de congés (report antérieur + acquis mensuel - pris)
- Saisie séparée des congés annuels et des absences payées (mariage, circoncision,
  naissance, décès, etc.) ainsi que des absences non payées
- Intégration directe dans le journal de paie et sur le bulletin PDF.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QDate, Qt, Slot
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDoubleSpinBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from constants import MOIS_NOMS
from models import CongeAbsence, Societe, Tiers, TypeTiers, tiers_role_filter
from msgbox_qt import styled_info, styled_warning
from theme_qt import COLORS

logger = logging.getLogger(__name__)

# =============================================================================
#  BARÈME DES TYPES DE CONGÉS & ABSENCES EXCEPTIONNELLES (TUNISIE)
# =============================================================================

# (code, libellé, jours_defaut, est_payee, deduit_solde_conge)
TYPES_CONGES_ABSENCES: List[Tuple[str, str, float, bool, bool]] = [
    ("CONGE_ANNUEL",        "🌴 Congé annuel payé",                      1.0, True,  True),
    ("MARIAGE",             "💍 Mariage du salarié (3 j)",               3.0, True,  False),
    ("NAISSANCE",           "👶 Naissance d'un enfant (2 j)",            2.0, True,  False),
    ("CIRCONCISION",        "🎉 Circoncision d'un enfant (1 j)",         1.0, True,  False),
    ("MARIAGE_ENFANT",      "💐 Mariage d'un enfant (1 j)",              1.0, True,  False),
    ("DECES_PROCHE",        "🕯️ Décès conjoint / père / mère / enfant (3 j)", 3.0, True, False),
    ("DECES_FRERE_SOEUR",   "🕯️ Décès frère / sœur / grand-parent (2 j)", 2.0, True, False),
    ("AUTRE_ABSENCE_PAYEE", "✅ Autre absence exceptionnelle payée",     1.0, True,  False),
    ("ABSENCE_NON_PAYEE",   "⛔ Absence non payée (sans solde)",         1.0, False, False),
]

TYPE_ABSENCE_MAP: Dict[str, Tuple[str, float, bool, bool]] = {
    code: (lbl, j_def, payee, deduit)
    for code, lbl, j_def, payee, deduit in TYPES_CONGES_ABSENCES
}


def get_type_absence_label(code: str) -> str:
    info = TYPE_ABSENCE_MAP.get(code or "")
    return info[0] if info else (code or "Congé / Absence")


# =============================================================================
#  HELPERS MÉTIER PURS (TESTABLES SANS UI)
# =============================================================================

def _months_between(start_year: int, start_month: int, end_year: int, end_month: int) -> int:
    """Nombre entier de mois entre (start_year, start_month) inclus et (end_year, end_month) exclus."""
    return max(0, (end_year - start_year) * 12 + (end_month - start_month))


def calculer_droit_conge_mensuel(
    tiers_obj: Any,
    annee: int,
    mois: int,
    inclure_anciennete: bool = True,
) -> float:
    """Calcule le droit de congé payé acquis pour un mois donné (en jours).

    - Base mensuelle : `tiers.droit_conge_mensuel` (défaut 1.5 j/mois = 18 j/an).
    - Majoration d'ancienneté (Art. 115 Code du Travail tunisien) : +1 j/an par tranche
      de 5 ans d'ancienneté (plafonnée à +6 j/an), proratisée au mois (+tranches / 12).
    """
    raw_base = getattr(tiers_obj, "droit_conge_mensuel", None)
    base = float(raw_base) if raw_base is not None and float(raw_base) >= 0.0 else 1.5
    bonus_m = 0.0
    if inclure_anciennete:
        d_ent = getattr(tiers_obj, "date_entree", None)
        if d_ent is not None and hasattr(d_ent, "year"):
            mois_anc = _months_between(int(d_ent.year), int(d_ent.month), annee, mois)
            tranches_5ans = min(6, mois_anc // 60)
            if tranches_5ans > 0:
                bonus_m = tranches_5ans / 12.0
    return round(base + bonus_m, 2)


def get_synthese_conges_mois(
    session: Any,
    tiers_id: Optional[int],
    annee: int,
    mois: int,
) -> Dict[str, Any]:
    """Agrège les congés annuels et absences payées/non payées validés d'un salarié pour `(annee, mois)`."""
    empty: Dict[str, Any] = {
        "jours_conges": 0.0,
        "jours_absences_payees": 0.0,
        "jours_absences_non_payees": 0.0,
        "details_absences_payees": [],
    }
    if session is None or not tiers_id:
        return empty
    rows = (
        session.query(CongeAbsence)
        .filter(
            CongeAbsence.tiers_id == tiers_id,
            CongeAbsence.annee_paie == annee,
            CongeAbsence.mois_paie == mois,
            CongeAbsence.statut == "VALIDE",
        )
        .order_by(CongeAbsence.date_debut.asc(), CongeAbsence.id.asc())
        .all()
    )
    j_cong = 0.0
    j_abs_p = 0.0
    j_abs_np = 0.0
    details_p: List[Dict[str, Any]] = []
    for r in rows:
        nb = max(0.0, float(getattr(r, "nb_jours", 0.0) or 0.0))
        payee = bool(getattr(r, "est_payee", True))
        deduit = bool(getattr(r, "deduit_solde_conge", True))
        if payee and deduit:
            j_cong += nb
        elif payee and not deduit:
            j_abs_p += nb
            details_p.append({
                "type_absence": str(getattr(r, "type_absence", "") or ""),
                "libelle": get_type_absence_label(str(getattr(r, "type_absence", "") or "")),
                "nb_jours": nb,
                "motif": str(getattr(r, "motif", "") or ""),
            })
        else:
            j_abs_np += nb
    return {
        "jours_conges": round(j_cong, 2),
        "jours_absences_payees": round(j_abs_p, 2),
        "jours_absences_non_payees": round(j_abs_np, 2),
        "details_absences_payees": details_p,
    }


def calculer_solde_conges_salarie(
    session: Any,
    tiers_obj: Any,
    annee: int,
    mois: int,
    jours_conges_mois_override: Optional[float] = None,
) -> Dict[str, float]:
    """Calcule le solde de congés d'un salarié à la fin du mois `(annee, mois)`.

    Retourne :
      - `solde_anterieur` : report initial + acquis antérieurs − congés pris avant `(annee, mois)`
      - `acquis_mois`     : droit acquis au titre du mois `(annee, mois)`
      - `pris_mois`       : jours de congés annuels pris sur `(annee, mois)`
      - `absences_payees_mois` : jours d'absences exceptionnelles payées (NE déduisent PAS le solde)
      - `absences_non_payees_mois` : jours d'absences non payées
      - `solde_restant`   : `round(solde_anterieur + acquis_mois - pris_mois, 2)`
    """
    tid = getattr(tiers_obj, "id", None)
    solde_init = float(getattr(tiers_obj, "solde_conge_initial", 0.0) or 0.0)
    d_ref = getattr(tiers_obj, "date_solde_conge_initial", None) or getattr(tiers_obj, "date_entree", None)

    # Point de départ de l'accumulation
    if d_ref is not None and hasattr(d_ref, "year"):
        start_y, start_m = int(d_ref.year), int(d_ref.month)
        # Si la date de référence est postérieure à (annee, mois), aucun acquis
        if (start_y, start_m) > (annee, mois):
            return {
                "solde_anterieur": round(solde_init, 2),
                "acquis_mois": 0.0,
                "pris_mois": 0.0,
                "absences_payees_mois": 0.0,
                "absences_non_payees_mois": 0.0,
                "solde_restant": round(solde_init, 2),
            }
        # Si date_solde_conge_initial est renseignée et correspond exactement au mois demandé,
        # le solde initial inclut déjà l'acquis de ce mois : pas de double crédit, mais on lit les congés/absences du mois.
        has_init_date = getattr(tiers_obj, "date_solde_conge_initial", None) is not None
        if has_init_date and (start_y, start_m) == (annee, mois):
            synth_init = (
                get_synthese_conges_mois(session, int(tid), annee, mois)
                if (session is not None and tid is not None)
                else {"jours_conges": 0.0, "jours_absences_payees": 0.0, "jours_absences_non_payees": 0.0}
            )
            pris_ov = (
                float(jours_conges_mois_override)
                if jours_conges_mois_override is not None
                else float(synth_init.get("jours_conges", 0.0) or 0.0)
            )
            return {
                "solde_anterieur": round(solde_init, 2),
                "acquis_mois": 0.0,
                "pris_mois": round(pris_ov, 2),
                "absences_payees_mois": round(float(synth_init.get("jours_absences_payees", 0.0) or 0.0), 2),
                "absences_non_payees_mois": round(float(synth_init.get("jours_absences_non_payees", 0.0) or 0.0), 2),
                "solde_restant": round(solde_init - pris_ov, 2),
            }
        # Si date_solde_conge_initial est renseignée, les mois antérieurs commencent le mois suivant la date de solde
        if has_init_date:
            nb_mois_avant = max(0, _months_between(start_y, start_m, annee, mois) - 1)
        else:
            nb_mois_avant = _months_between(start_y, start_m, annee, mois)
    else:
        nb_mois_avant = max(0, mois - 1)

    d_sortie = getattr(tiers_obj, "date_sortie", None)
    sortie_ym = (int(d_sortie.year), int(d_sortie.month)) if (d_sortie is not None and hasattr(d_sortie, "year")) else None

    droit_m = 0.0 if (sortie_ym is not None and (annee, mois) > sortie_ym) else calculer_droit_conge_mensuel(tiers_obj, annee, mois)
    # Cumuler mois par mois afin que la majoration d'ancienneté Art. 115 ne s'applique pas rétroactivement
    # et arrêter l'acquisition après la date de sortie du salarié
    acquis_avant = 0.0
    if nb_mois_avant > 0:
        cur_y, cur_m = annee, mois
        for step_back in range(1, nb_mois_avant + 1):
            total_m = (cur_y * 12 + (cur_m - 1)) - step_back
            y_i, m_i = divmod(total_m, 12)
            if sortie_ym is not None and (y_i, m_i + 1) > sortie_ym:
                continue
            acquis_avant += calculer_droit_conge_mensuel(tiers_obj, y_i, m_i + 1)
    acquis_avant = round(acquis_avant, 2)

    pris_avant = 0.0
    pris_mois = 0.0
    abs_p_mois = 0.0
    abs_np_mois = 0.0

    if session is not None and tid:
        all_rows = (
            session.query(CongeAbsence)
            .filter(
                CongeAbsence.tiers_id == int(tid),
                CongeAbsence.statut == "VALIDE",
            )
            .all()
        )
        for r in all_rows:
            ry = int(getattr(r, "annee_paie", 0) or 0)
            rm = int(getattr(r, "mois_paie", 0) or 0)
            nb = max(0.0, float(getattr(r, "nb_jours", 0.0) or 0.0))
            payee = bool(getattr(r, "est_payee", True))
            deduit = bool(getattr(r, "deduit_solde_conge", True))

            if (ry, rm) < (annee, mois):
                if d_ref is not None and hasattr(d_ref, "year"):
                    # Continuité avec le mois initial : sur ce mois, solde_restant = solde_init - pris_mois,
                    # donc les congés pris sur le mois de d_ref DOIVENT rester déduits les mois suivants.
                    if (ry, rm) < (int(d_ref.year), int(d_ref.month)):
                        continue
                elif ry != annee:
                    # Sans date d'entrée / date de solde, l'acquis ne couvre que l'année courante
                    continue
                if deduit:
                    pris_avant += nb
            elif (ry, rm) == (annee, mois):
                if deduit:
                    pris_mois += nb
                elif payee and not deduit:
                    abs_p_mois += nb
                else:
                    abs_np_mois += nb

    if jours_conges_mois_override is not None:
        pris_mois = max(0.0, float(jours_conges_mois_override))

    solde_ant = round(solde_init + acquis_avant - pris_avant, 2)
    solde_rest = round(solde_ant + droit_m - pris_mois, 2)
    return {
        "solde_anterieur": solde_ant,
        "acquis_mois": round(droit_m, 2),
        "pris_mois": round(pris_mois, 2),
        "absences_payees_mois": round(abs_p_mois, 2),
        "absences_non_payees_mois": round(abs_np_mois, 2),
        "solde_restant": solde_rest,
    }


def enregistrer_conge_absence(
    session: Any,
    tiers_obj: Any,
    type_absence: str,
    date_debut: date,
    date_fin: date,
    nb_jours: float,
    mois_paie: Optional[int] = None,
    annee_paie: Optional[int] = None,
    est_payee: Optional[bool] = None,
    deduit_solde_conge: Optional[bool] = None,
    motif: str = "",
    societe_id: Optional[int] = None,
) -> CongeAbsence:
    """Crée et persiste une entrée de congé annuel ou d'absence exceptionnelle."""
    _, j_def, payee_def, deduit_def = TYPE_ABSENCE_MAP.get(
        type_absence, ("Congé / Absence", 1.0, True, True)
    )
    nb_val = round(max(0.0, float(nb_jours if nb_jours is not None else j_def)), 2)
    mp = mois_paie or date_debut.month
    ap = annee_paie or date_debut.year
    soc_id = (
        societe_id
        or getattr(tiers_obj, "salarie_societe_id", None)
        or getattr(tiers_obj, "societe_id", None)
    )
    final_payee = payee_def if est_payee is None else est_payee
    final_deduit = final_payee and (
        deduit_def if deduit_solde_conge is None else deduit_solde_conge
    )
    ca = CongeAbsence(
        societe_id=soc_id,
        tiers_id=int(getattr(tiers_obj, "id", 0)),
        salarie_nom=str(getattr(tiers_obj, "nom", "") or ""),
        type_absence=type_absence,
        date_debut=date_debut,
        date_fin=date_fin if date_fin >= date_debut else date_debut,
        nb_jours=nb_val,
        est_payee=final_payee,
        deduit_solde_conge=final_deduit,
        mois_paie=mp,
        annee_paie=ap,
        motif=(motif or "").strip() or None,
        statut="VALIDE",
    )
    session.add(ca)
    session.flush()
    return ca


# =============================================================================
#  FENÊTRE PYQT : CONGÉS PAYÉS & ABSENCES EXCEPTIONNELLES
# =============================================================================

class CongesAbsencesDialogQt(QDialog):
    """Gestion des congés annuels, soldes automatiques et absences exceptionnelles payées."""

    def __init__(
        self,
        parent: Optional[QWidget],
        db_manager: Any,
        societe_id: Optional[int] = None,
        annee: Optional[int] = None,
        mois: Optional[int] = None,
        read_only: bool = False,
    ) -> None:
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.read_only = read_only
        today = date.today()
        self._annee = annee or today.year
        self._mois = mois or today.month
        self._societe_nom = ""
        self._updating_soldes = False

        self.setWindowTitle("🌴 Congés Payés & Absences Exceptionnelles")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.resize(1120, 680)

        self._load_societe_info()
        self._build_ui()
        self._load_salaries_combo()
        self._load_saisies_table()
        self._load_soldes_table()

        from theme_qt import clamp_dialog_to_screen
        clamp_dialog_to_screen(self)

    @contextmanager
    def _db_session(self):
        s = self.db_manager.get_session()
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()

    def _load_societe_info(self) -> None:
        if not self.societe_id or not self.db_manager:
            return
        try:
            with self._db_session() as s:
                soc = s.query(Societe).filter_by(id=self.societe_id).first()
                if soc:
                    self._societe_nom = str(soc.raison_sociale or "")
        except Exception as e:
            logger.debug(f"_load_societe_info: {e}")

    def _btn(self, text: str, color: str, slot: Callable) -> QPushButton:
        b = QPushButton(text)
        b.setStyleSheet(
            f"QPushButton{{background:{color};color:white;border:none;"
            f"border-radius:6px;padding:6px 12px;font-weight:600;}}"
            f"QPushButton:hover{{background:{color}DD;}}"
            f"QPushButton:disabled{{background:#CBD5E1;color:#64748B;}}"
        )
        b.clicked.connect(slot)
        return b

    def _build_ui(self) -> None:
        vl = QVBoxLayout(self)
        vl.setContentsMargins(12, 10, 12, 10)
        vl.setSpacing(8)

        # En-tête + sélection période
        hdr = QHBoxLayout()
        title_txt = "🌴 Congés Payés & Absences Exceptionnelles"
        if self._societe_nom:
            title_txt += f"  —  {self._societe_nom}"
        lbl_t = QLabel(title_txt)
        lbl_t.setStyleSheet(f"font-size:13pt; font-weight:700; color:{COLORS['primary']};")
        hdr.addWidget(lbl_t)
        hdr.addStretch()

        hdr.addWidget(QLabel("<b>Période de paie :</b>"))
        self._cb_mois = QComboBox()
        for m_i in range(1, 13):
            self._cb_mois.addItem(MOIS_NOMS.get(m_i, f"Mois {m_i}"), m_i)
        idx_m = self._cb_mois.findData(self._mois)
        if idx_m >= 0:
            self._cb_mois.setCurrentIndex(idx_m)
        self._cb_mois.currentIndexChanged.connect(self._on_periode_changed)
        hdr.addWidget(self._cb_mois)

        self._sp_annee = QSpinBox()
        self._sp_annee.setRange(2020, 2040)
        self._sp_annee.setValue(self._annee)
        self._sp_annee.valueChanged.connect(self._on_periode_changed)
        hdr.addWidget(self._sp_annee)
        vl.addLayout(hdr)

        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_tab_saisie(), "📅  Saisie Congés & Absences Payées")
        self._tabs.addTab(self._build_tab_soldes(), "📊  Soldes de Congés & Droits Mensuels")
        vl.addWidget(self._tabs, stretch=1)

        foot = QHBoxLayout()
        lbl_note = QLabel(
            "💡 Les congés annuels déduisent le solde de congés. Les absences exceptionnelles payées "
            "(mariage, circoncision, naissance, décès…) maintiennent le salaire SANS déduire le solde."
        )
        lbl_note.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:8.5pt; font-style:italic;")
        foot.addWidget(lbl_note)
        foot.addStretch()
        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(
            "background:#E2E8F0;color:#1E293B;border:none;border-radius:6px;padding:6px 18px;font-weight:600;"
        )
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

    def _build_tab_saisie(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(10, 8, 10, 8)
        vl.setSpacing(8)

        box = QGroupBox("Enregistrer un congé annuel ou une absence exceptionnelle")
        bl = QVBoxLayout(box)
        bl.setSpacing(6)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("Salarié :"))
        self._cb_sal = QComboBox()
        self._cb_sal.setMinimumWidth(240)
        row1.addWidget(self._cb_sal, stretch=1)

        row1.addWidget(QLabel("Type :"))
        self._cb_type = QComboBox()
        self._cb_type.setMinimumWidth(260)
        for code, lbl, _, _, _ in TYPES_CONGES_ABSENCES:
            self._cb_type.addItem(lbl, code)
        self._cb_type.currentIndexChanged.connect(self._on_type_changed)
        row1.addWidget(self._cb_type, stretch=1)
        bl.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Du :"))
        self._dt_debut = QDateEdit(QDate(self._annee, self._mois, 1))
        self._dt_debut.setCalendarPopup(True)
        self._dt_debut.setDisplayFormat("dd/MM/yyyy")
        self._dt_debut.dateChanged.connect(self._on_dates_changed)
        row2.addWidget(self._dt_debut)

        row2.addWidget(QLabel("Au :"))
        self._dt_fin = QDateEdit(QDate(self._annee, self._mois, 1))
        self._dt_fin.setCalendarPopup(True)
        self._dt_fin.setDisplayFormat("dd/MM/yyyy")
        self._dt_fin.dateChanged.connect(self._on_dates_changed)
        row2.addWidget(self._dt_fin)

        row2.addWidget(QLabel("Nb jours :"))
        self._sp_jours = QDoubleSpinBox()
        self._sp_jours.setRange(0.5, 31.0)
        self._sp_jours.setSingleStep(0.5)
        self._sp_jours.setDecimals(2)
        self._sp_jours.setValue(1.0)
        self._sp_jours.setSuffix(" j")
        self._sp_jours.setMinimumWidth(85)
        row2.addWidget(self._sp_jours)

        self._chk_payee = QCheckBox("Payée")
        self._chk_payee.setChecked(True)
        row2.addWidget(self._chk_payee)

        self._chk_deduit = QCheckBox("Déduit solde congés")
        self._chk_deduit.setChecked(True)
        row2.addWidget(self._chk_deduit)
        self._chk_payee.toggled.connect(self._on_payee_toggled)

        row2.addWidget(QLabel("Motif :"))
        self._ed_motif = QLineEdit()
        self._ed_motif.setPlaceholderText("Ex: Mariage, Circoncision, Congé annuel…")
        row2.addWidget(self._ed_motif, stretch=1)
        bl.addLayout(row2)

        row3 = QHBoxLayout()
        self._btn_add = self._btn("➕ Enregistrer", COLORS["primary"], self._on_save_entry)
        self._btn_del = self._btn("🗑 Supprimer sélection", COLORS["error"], self._on_delete_entry)
        for b in (self._btn_add, self._btn_del):
            b.setEnabled(not self.read_only)
            row3.addWidget(b)
        row3.addStretch()
        self._lbl_kpi_saisie = QLabel("")
        self._lbl_kpi_saisie.setStyleSheet(f"color:{COLORS['primary']}; font-weight:600;")
        row3.addWidget(self._lbl_kpi_saisie)
        bl.addLayout(row3)
        vl.addWidget(box)

        self._tbl_saisies = QTableWidget(0, 8)
        self._tbl_saisies.setHorizontalHeaderLabels([
            "Salarié", "Type", "Du", "Au", "Jours", "Régime", "Déduit solde", "Motif",
        ])
        self._tbl_saisies.setAlternatingRowColors(True)
        self._tbl_saisies.verticalHeader().setVisible(False)
        self._tbl_saisies.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_saisies.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl_saisies.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        hdr_s = self._tbl_saisies.horizontalHeader()
        hdr_s.setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        for c, w_col in ((0, 190), (1, 220), (2, 85), (3, 85), (4, 65), (5, 100), (6, 95)):
            self._tbl_saisies.setColumnWidth(c, w_col)
        vl.addWidget(self._tbl_saisies, stretch=1)

        self._on_type_changed()
        return w

    def _build_tab_soldes(self) -> QWidget:
        w = QWidget()
        vl = QVBoxLayout(w)
        vl.setContentsMargins(10, 8, 10, 8)
        vl.setSpacing(8)

        info = QLabel(
            "💡 Double-cliquez sur « Droit / mois (j) » ou « Report initial (j) » pour ajuster "
            "les paramètres de congés d'un salarié (défaut : 1,5 j/mois + majoration d'ancienneté Art. 115)."
        )
        info.setStyleSheet(f"color:{COLORS['info']}; font-style:italic;")
        vl.addWidget(info)

        self._tbl_soldes = QTableWidget(0, 9)
        self._tbl_soldes.setHorizontalHeaderLabels([
            "Salarié", "Date entrée", "Droit / mois (j)", "Report initial (j)",
            "Solde antérieur", "Acquis (mois)", "Congés pris (mois)",
            "Abs. payées (mois)", "Solde restant",
        ])
        self._tbl_soldes.setAlternatingRowColors(True)
        self._tbl_soldes.verticalHeader().setVisible(False)
        self._tbl_soldes.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        if self.read_only:
            self._tbl_soldes.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_soldes.itemChanged.connect(self._on_solde_cell_changed)
        hdr_sol = self._tbl_soldes.horizontalHeader()
        hdr_sol.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c, w_col in ((1, 90), (2, 110), (3, 110), (4, 105), (5, 95), (6, 115), (7, 115), (8, 105)):
            self._tbl_soldes.setColumnWidth(c, w_col)
        vl.addWidget(self._tbl_soldes, stretch=1)
        return w

    def _query_active_salaries(self, session: Any) -> List[Any]:
        from sqlalchemy import and_, or_
        q = session.query(Tiers).filter(tiers_role_filter(TypeTiers.SALARIE))
        if self.societe_id:
            q = q.filter(
                or_(
                    Tiers.salarie_societe_id == self.societe_id,
                    and_(Tiers.salarie_societe_id.is_(None), Tiers.societe_id == self.societe_id),
                )
            )
        q = q.filter((Tiers.salarie_actif.is_(True)) | (Tiers.salarie_actif.is_(None)))
        return q.order_by(Tiers.nom).all()

    def _load_salaries_combo(self) -> None:
        self._cb_sal.clear()
        with self._db_session() as s:
            for t in self._query_active_salaries(s):
                self._cb_sal.addItem(str(t.nom or ""), int(t.id))  # type: ignore[arg-type]

    @Slot()
    def _on_periode_changed(self) -> None:
        self._mois = int(self._cb_mois.currentData() or 1)
        self._annee = self._sp_annee.value()
        qd = QDate(self._annee, self._mois, 1)
        self._dt_debut.blockSignals(True)
        self._dt_fin.blockSignals(True)
        self._dt_debut.setDate(qd)
        self._dt_fin.setDate(qd)
        self._dt_debut.blockSignals(False)
        self._dt_fin.blockSignals(False)
        self._load_saisies_table()
        self._load_soldes_table()

    @Slot(bool)
    def _on_payee_toggled(self, checked: bool) -> None:
        """Une absence non payée ne peut pas déduire le solde de congés payés."""
        if not checked:
            self._chk_deduit.setChecked(False)
            self._chk_deduit.setEnabled(False)
            self._chk_deduit.setToolTip(
                "Une absence non payée ne déduit pas le solde de congés payés."
            )
        else:
            self._chk_deduit.setEnabled(True)
            self._chk_deduit.setToolTip("")

    @Slot()
    def _on_type_changed(self) -> None:
        code = str(self._cb_type.currentData() or "CONGE_ANNUEL")
        _, j_def, payee, deduit = TYPE_ABSENCE_MAP.get(code, ("", 1.0, True, True))
        self._chk_payee.setChecked(payee)
        self._on_payee_toggled(payee)
        self._chk_deduit.setChecked(payee and deduit)
        self._sp_jours.setValue(j_def)
        qd1 = self._dt_debut.date()
        d1 = date(qd1.year(), qd1.month(), qd1.day())
        d2 = d1 + timedelta(days=max(0, round(j_def) - 1))
        self._dt_fin.blockSignals(True)
        self._dt_fin.setDate(QDate(d2.year, d2.month, d2.day))
        self._dt_fin.blockSignals(False)

    @Slot()
    def _on_dates_changed(self) -> None:
        q1 = self._dt_debut.date()
        q2 = self._dt_fin.date()
        if q2 < q1:
            self._dt_fin.blockSignals(True)
            self._dt_fin.setDate(q1)
            self._dt_fin.blockSignals(False)
            q2 = q1
        d1 = date(q1.year(), q1.month(), q1.day())
        d2 = date(q2.year(), q2.month(), q2.day())
        # Décompte en jours ouvrables (hors dimanches — semaine légale tunisienne 6j)
        nb_ouvrables = 0
        cur = d1
        while cur <= d2:
            if cur.weekday() != 6:
                nb_ouvrables += 1
            cur += timedelta(days=1)
        self._sp_jours.setValue(float(max(1, nb_ouvrables)))

    def _load_saisies_table(self) -> None:
        with self._db_session() as s:
            q = s.query(CongeAbsence).filter(
                CongeAbsence.annee_paie == self._annee,
                CongeAbsence.mois_paie == self._mois,
                CongeAbsence.statut == "VALIDE",
            )
            if self.societe_id:
                q = q.filter(
                    (CongeAbsence.societe_id == self.societe_id) | (CongeAbsence.societe_id.is_(None))
                )
            rows = q.order_by(CongeAbsence.date_debut.desc(), CongeAbsence.id.desc()).all()
            data = [
                (
                    int(r.id),  # type: ignore[arg-type]
                    str(r.salarie_nom or ""),
                    str(r.type_absence or ""),
                    r.date_debut,
                    r.date_fin,
                    float(r.nb_jours or 0.0),
                    bool(r.est_payee),
                    bool(r.deduit_solde_conge),
                    str(r.motif or ""),
                )
                for r in rows
            ]

        self._tbl_saisies.setRowCount(0)
        tot_cong = 0.0
        tot_abs_p = 0.0
        tot_abs_np = 0.0
        C = Qt.AlignmentFlag.AlignCenter
        R = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        L = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        for cid, nom, t_abs, d1, d2, nb, payee, deduit, motif in data:
            if payee and deduit:
                tot_cong += nb
            elif payee:
                tot_abs_p += nb
            else:
                tot_abs_np += nb
            row_i = self._tbl_saisies.rowCount()
            self._tbl_saisies.insertRow(row_i)
            it0 = QTableWidgetItem(nom)
            it0.setData(Qt.ItemDataRole.UserRole, cid)
            it0.setTextAlignment(L)
            self._tbl_saisies.setItem(row_i, 0, it0)
            for col, (txt, al) in enumerate([
                (get_type_absence_label(t_abs), L),
                (d1.strftime("%d/%m/%Y") if d1 else "—", C),
                (d2.strftime("%d/%m/%Y") if d2 else "—", C),
                (f"{nb:g} j", R),
                ("✅ Payée" if payee else "⛔ Sans solde", C),
                ("Oui (congé)" if deduit else "Non (maintien)", C),
                (motif or "—", L),
            ], start=1):
                it = QTableWidgetItem(txt)
                it.setTextAlignment(al)
                if col == 5 and not payee:
                    it.setForeground(QBrush(QColor(COLORS["error"])))
                elif col == 6 and not deduit and payee:
                    it.setForeground(QBrush(QColor("#0F766E")))
                self._tbl_saisies.setItem(row_i, col, it)

        self._lbl_kpi_saisie.setText(
            f"Congés annuels : {tot_cong:g} j  ·  Absences payées : {tot_abs_p:g} j  ·  Sans solde : {tot_abs_np:g} j"
        )

    def _load_soldes_table(self) -> None:
        self._updating_soldes = True
        try:
            with self._db_session() as s:
                sals = self._query_active_salaries(s)
                rows_data = []
                for t in sals:
                    sol = calculer_solde_conges_salarie(s, t, self._annee, self._mois)
                    d_ent = getattr(t, "date_entree", None)
                    raw_dm = getattr(t, "droit_conge_mensuel", None)
                    dm_val = float(raw_dm) if raw_dm is not None else 1.5
                    si_val = float(getattr(t, "solde_conge_initial", 0.0) or 0.0)
                    rows_data.append((
                        int(t.id),  # type: ignore[arg-type]
                        str(t.nom or ""),
                        d_ent.strftime("%d/%m/%Y") if d_ent and hasattr(d_ent, "strftime") else "—",
                        dm_val,
                        si_val,
                        sol,
                    ))

            self._tbl_soldes.setRowCount(0)
            C = Qt.AlignmentFlag.AlignCenter
            R = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            L = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            ro_flags = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
            for tid, nom, d_ent_s, dm_val, si_val, sol in rows_data:
                r = self._tbl_soldes.rowCount()
                self._tbl_soldes.insertRow(r)
                it0 = QTableWidgetItem(nom)
                it0.setData(Qt.ItemDataRole.UserRole, tid)
                it0.setFlags(ro_flags)
                it0.setTextAlignment(L)
                self._tbl_soldes.setItem(r, 0, it0)

                it1 = QTableWidgetItem(d_ent_s)
                it1.setFlags(ro_flags)
                it1.setTextAlignment(C)
                self._tbl_soldes.setItem(r, 1, it1)

                it2 = QTableWidgetItem(f"{dm_val:.2f}")
                it2.setTextAlignment(R)
                if self.read_only:
                    it2.setFlags(ro_flags)
                self._tbl_soldes.setItem(r, 2, it2)

                it3 = QTableWidgetItem(f"{si_val:.2f}")
                it3.setTextAlignment(R)
                if self.read_only:
                    it3.setFlags(ro_flags)
                self._tbl_soldes.setItem(r, 3, it3)

                for col, val_s, highlight in (
                    (4, f"{sol['solde_anterieur']:.2f} j", False),
                    (5, f"+{sol['acquis_mois']:.2f} j", False),
                    (6, f"-{sol['pris_mois']:.2f} j" if sol["pris_mois"] > 0 else "0.00 j", False),
                    (7, f"{sol['absences_payees_mois']:.2f} j", False),
                    (8, f"{sol['solde_restant']:.2f} j", True),
                ):
                    it = QTableWidgetItem(val_s)
                    it.setFlags(ro_flags)
                    it.setTextAlignment(R)
                    if highlight:
                        f = it.font()
                        f.setBold(True)
                        it.setFont(f)
                        color_h = COLORS["error"] if sol["solde_restant"] < 0 else COLORS["success"]
                        it.setForeground(QBrush(QColor(color_h)))
                    self._tbl_soldes.setItem(r, col, it)
        finally:
            self._updating_soldes = False

    @Slot(QTableWidgetItem)
    def _on_solde_cell_changed(self, item: QTableWidgetItem) -> None:
        if self._updating_soldes or self.read_only:
            return
        r, c = item.row(), item.column()
        if c not in (2, 3):
            return
        it0 = self._tbl_soldes.item(r, 0)
        if not it0 or not it0.data(Qt.ItemDataRole.UserRole):
            return
        tid = int(it0.data(Qt.ItemDataRole.UserRole))
        try:
            val = round(float(item.text().replace(" ", "").replace(",", ".")), 2)
        except ValueError:
            val = 1.5 if c == 2 else 0.0
        with self._db_session() as s:
            t = s.query(Tiers).filter_by(id=tid).first()
            if not t:
                return
            if c == 2:
                t.droit_conge_mensuel = max(0.0, val)
            else:
                t.solde_conge_initial = val
        self._load_soldes_table()

    @Slot()
    def _on_save_entry(self) -> None:
        tid = self._cb_sal.currentData()
        if not tid:
            styled_warning(self, "Salarié requis", "Veuillez sélectionner un salarié.")
            return
        code = str(self._cb_type.currentData() or "CONGE_ANNUEL")
        q1 = self._dt_debut.date()
        q2 = self._dt_fin.date()
        d1 = date(q1.year(), q1.month(), q1.day())
        d2 = date(q2.year(), q2.month(), q2.day())
        nb = round(self._sp_jours.value(), 2)
        payee = self._chk_payee.isChecked()
        deduit = payee and self._chk_deduit.isChecked()
        motif = self._ed_motif.text().strip()
        with self._db_session() as s:
            t = s.query(Tiers).filter_by(id=int(tid)).first()
            if not t:
                return
            enregistrer_conge_absence(
                s,
                t,
                type_absence=code,
                date_debut=d1,
                date_fin=d2,
                nb_jours=nb,
                mois_paie=self._mois,
                annee_paie=self._annee,
                est_payee=payee,
                deduit_solde_conge=deduit,
                motif=motif,
                societe_id=self.societe_id,
            )
        self._ed_motif.clear()
        self._load_saisies_table()
        self._load_soldes_table()
        styled_info(self, "Enregistré ✅", f"Saisie enregistrée ({nb:g} j) pour la paie {self._mois:02d}/{self._annee}.")

    @Slot()
    def _on_delete_entry(self) -> None:
        r = self._tbl_saisies.currentRow()
        if r < 0:
            return
        it0 = self._tbl_saisies.item(r, 0)
        if not it0 or not it0.data(Qt.ItemDataRole.UserRole):
            return
        cid = int(it0.data(Qt.ItemDataRole.UserRole))
        if QMessageBox.question(
            self, "Supprimer",
            "Supprimer définitivement cette saisie de congé / absence ?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        with self._db_session() as s:
            obj = s.query(CongeAbsence).filter_by(id=cid).first()
            if obj:
                s.delete(obj)
        self._load_saisies_table()
        self._load_soldes_table()
