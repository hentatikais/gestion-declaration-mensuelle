# -*- coding: utf-8 -*-
# paie_dialog_qt.py
"""
Saisie des données de la Paie Mensuelle & Synchronisation automatique vers :
  - Retenue à la source (Code 1 : Traitements, salaires, pensions)
  - TFP (Taxe de Formation Professionnelle : masse salariale soumise)
  - FOPROLOS (masse salariale soumise à 1%)
"""
from __future__ import annotations

import logging
from typing import Any, Optional, Callable

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QAbstractItemView, QHeaderView,
    QDoubleSpinBox, QSpinBox, QCheckBox, QLineEdit, QComboBox, QFrame
)
from PySide6.QtCore import Qt

from constants import MOIS_NOMS, detect_tfp_regime
from theme_qt import COLORS, apply_table_theme
from msgbox_qt import styled_info, styled_warning, styled_critical, styled_question, _btn_style
from irpp_is_acomptes_dialog_qt import calculer_irpp_annuel

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Fonctions de calcul de paie & synchronisation DB (testables)
# ─────────────────────────────────────────────────────────────────────────────

def calculer_ligne_paie(
    salaire_brut: float,
    taux_cnss_pct: float = 9.18,
    taux_cnss_patronale_pct: float = 16.57,
    chef_famille: bool = False,
    nb_enfants: int = 0,
    auto_irpp: bool = True,
    rs_irpp_manuel: float = 0.0,
    css_taux_pct: float = 0.5,
) -> dict[str, float]:
    """Calcule CNSS salariale (9.18%), CNSS patronale (16.57%+AT), imposable, IRPP/RS, CSS et Net."""
    brut = max(0.0, float(salaire_brut or 0.0))
    cnss = round(brut * (max(0.0, float(taux_cnss_pct or 0.0)) / 100.0), 3)
    cnss_pat = round(brut * (max(0.0, float(taux_cnss_patronale_pct or 0.0)) / 100.0), 3)
    imposable = max(0.0, round(brut - cnss, 3))

    if auto_irpp:
        ann = calculer_irpp_annuel(
            revenu_net_avant_deductions=imposable * 12.0,
            chef_famille=chef_famille,
            nb_enfants=nb_enfants,
            frais_pro_auto=True,
            css_taux_pct=css_taux_pct,
        )
        rs_irpp = round(ann["irpp_brut"] / 12.0, 3)
        css_m = round(ann["css_montant"] / 12.0, 3)
    else:
        rs_irpp = max(0.0, round(float(rs_irpp_manuel or 0.0), 3))
        css_m = round(imposable * (max(0.0, css_taux_pct) / 100.0), 3) if (imposable * 12.0) > 5_000.0 else 0.0

    net = max(0.0, round(brut - cnss - rs_irpp - css_m, 3))
    return {
        "retenue_cnss": cnss,
        "cnss_patronale": cnss_pat,
        "cout_total_employeur": round(brut + cnss_pat, 3),
        "salaire_imposable": imposable,
        "rs_irpp": rs_irpp,
        "css_salarie": css_m,
        "net_a_payer": net,
    }


def synchroniser_paie_vers_declaration(session, declaration_id: int) -> dict[str, float]:
    """Agrège toutes les lignes `PaieMensuelle` de la déclaration et met à jour :
      1. `RetenueSource` (code 1 : Traitements & salaires)
      2. `TFP` (base_imposition, taxe_due, reste_a_payer, nombre_beneficiaires)
      3. `FOPROLOS` (base_contribution, contribution_due)
    """
    from models import PaieMensuelle, DeclarationMensuelle, RetenueSource, TFP, FOPROLOS

    decl = session.get(DeclarationMensuelle, declaration_id)
    if decl is None:
        raise ValueError(f"Déclaration #{declaration_id} introuvable.")

    lignes = session.query(PaieMensuelle).filter_by(declaration_id=declaration_id).all()

    tot_brut = round(sum(float(l.salaire_brut or 0.0) for l in lignes), 3)
    tot_imposable = round(sum(float(l.salaire_imposable or 0.0) for l in lignes), 3)
    tot_rs = round(sum(float(l.rs_irpp or 0.0) + float(l.css_salarie or 0.0) for l in lignes), 3)
    base_tfp = round(sum(float(l.salaire_brut or 0.0) for l in lignes if l.soumis_tfp), 3)
    base_fopro = round(sum(float(l.salaire_brut or 0.0) for l in lignes if l.soumis_foprolos), 3)
    nb_salaries = len(lignes)

    # 1. Retenue à la source — Code 1 (Traitements, salaires, pensions et rentes viagères)
    rs_row = session.query(RetenueSource).filter_by(declaration_id=declaration_id, code=1).first()
    if rs_row is None:
        rs_row = RetenueSource(
            declaration_id=declaration_id,
            code=1,
            intitule="Traitements, salaires, pensions et rentes viagères",
        )
        session.add(rs_row)
    rs_row.assiette = tot_imposable
    rs_row.montant = tot_rs
    rs_row.taux = round(tot_rs / tot_imposable, 4) if tot_imposable > 0 else 0.0

    # 2. TFP
    tfp_row = session.query(TFP).filter_by(declaration_id=declaration_id).first()
    if tfp_row is None:
        soc = decl.societe
        taux_def, exo_def, _label = detect_tfp_regime(soc)
        tfp_row = TFP(
            declaration_id=declaration_id,
            taux=taux_def,
            societe_exoneree=exo_def,
            avance_formation=0.0,
        )
        session.add(tfp_row)
    tfp_row.base_imposition = base_tfp
    tfp_row.nombre_beneficiaires = nb_salaries
    if tfp_row.societe_exoneree:
        tfp_row.taxe_due = 0.0
        tfp_row.reste_a_payer = 0.0
    else:
        tfp_row.taxe_due = round(base_tfp * float(tfp_row.taux or 0.02), 3)
        tfp_row.reste_a_payer = max(0.0, round(tfp_row.taxe_due - float(tfp_row.avance_formation or 0.0), 3))

    # 3. FOPROLOS (1%)
    fopro_row = session.query(FOPROLOS).filter_by(declaration_id=declaration_id).first()
    if fopro_row is None:
        fopro_row = FOPROLOS(declaration_id=declaration_id, taux=0.01)
        session.add(fopro_row)
    fopro_row.base_contribution = base_fopro
    fopro_row.contribution_due = round(base_fopro * float(fopro_row.taux or 0.01), 3)

    session.flush()
    return {
        "nb_salaries": nb_salaries,
        "total_brut": tot_brut,
        "total_imposable": tot_imposable,
        "total_rs": tot_rs,
        "base_tfp": base_tfp,
        "tfp_a_payer": float(tfp_row.reste_a_payer or 0.0),
        "base_foprolos": base_fopro,
        "foprolos_du": float(fopro_row.contribution_due or 0.0),
    }


# ─────────────────────────────────────────────────────────────────────────────
# Dialogue d'édition d'une ligne de paie salarié
# ─────────────────────────────────────────────────────────────────────────────

class _PaieLigneDialog(QDialog):
    def __init__(self, parent, db_manager, societe_id: int, ligne: Any = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.ligne = ligne
        self.result_data: Optional[dict] = None
        self.setWindowTitle("👤 Fiche Paie Salarié" + (" (Modifier)" if ligne else " (Ajouter)"))
        self.setMinimumWidth(460)
        self._build_ui()
        if ligne:
            self._load()
        self._recalc()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        fl = QFormLayout()
        fl.setSpacing(8)

        # Sélection depuis Tiers (Salariés de la société + globaux)
        self._cb_tiers = QComboBox()
        self._cb_tiers.addItem("— Nouveau salarié (sera créé dans Tiers) —", userData=None)
        session = self.db_manager.get_session() if self.db_manager else None
        if session:
            try:
                from sqlalchemy import or_
                from models import Tiers, TypeTiers
                salaries = session.query(Tiers).filter(
                    Tiers.type_tiers == TypeTiers.SALARIE,
                    or_(Tiers.societe_id == self.societe_id, Tiers.societe_id.is_(None)),
                ).order_by(Tiers.nom).all()
                for t in salaries:
                    self._cb_tiers.addItem(
                        f"{t.nom} ({t.cin or 'sans CIN'})",
                        userData=(t.id, t.nom or "", t.cin or ""),
                    )
            finally:
                session.close()
        self._cb_tiers.currentIndexChanged.connect(self._on_tiers_pick)
        fl.addRow("Salarié (Fichier Tiers) :", self._cb_tiers)

        self._ed_nom = QLineEdit()
        self._ed_cin = QLineEdit()
        self._ed_cnss = QLineEdit()
        fl.addRow("Nom & Prénom * :", self._ed_nom)
        fl.addRow("CIN :", self._ed_cin)
        fl.addRow("N° CNSS :", self._ed_cnss)

        self._sp_brut = QDoubleSpinBox()
        self._sp_brut.setRange(0, 999_999.999); self._sp_brut.setDecimals(3); self._sp_brut.setSuffix(" D")
        self._sp_taux_cnss = QDoubleSpinBox()
        self._sp_taux_cnss.setRange(0, 30.0); self._sp_taux_cnss.setDecimals(2); self._sp_taux_cnss.setValue(9.18); self._sp_taux_cnss.setSuffix(" %")
        self._sp_taux_cnss_pat = QDoubleSpinBox()
        self._sp_taux_cnss_pat.setRange(0, 40.0); self._sp_taux_cnss_pat.setDecimals(2); self._sp_taux_cnss_pat.setValue(16.57); self._sp_taux_cnss_pat.setSuffix(" %")
        self._chk_chef = QCheckBox("Chef de famille")
        self._sp_enf = QSpinBox(); self._sp_enf.setRange(0, 10)
        self._chk_auto_rs = QCheckBox("Calcul automatique IRPP / RS (barème tunisien)")
        self._chk_auto_rs.setChecked(True)
        self._sp_rs = QDoubleSpinBox()
        self._sp_rs.setRange(0, 999_999.999); self._sp_rs.setDecimals(3); self._sp_rs.setSuffix(" D")
        self._sp_rs.setEnabled(False)

        self._lbl_cnss = QLabel("0.000 D")
        self._lbl_cnss_pat = QLabel("0.000 D")
        self._lbl_imp = QLabel("0.000 D")
        self._lbl_css = QLabel("0.000 D")
        self._lbl_net = QLabel("0.000 D")
        self._lbl_net.setStyleSheet("font-weight:bold; color:#059669; font-size:11pt;")

        self._chk_tfp = QCheckBox("Soumis à la TFP"); self._chk_tfp.setChecked(True)
        self._chk_fopro = QCheckBox("Soumis au FOPROLOS"); self._chk_fopro.setChecked(True)

        fl.addRow("Salaire Brut mensuel * :", self._sp_brut)
        fl.addRow("Taux CNSS salarié :", self._sp_taux_cnss)
        fl.addRow("Retenue CNSS salarié :", self._lbl_cnss)
        fl.addRow("Taux CNSS patronale (+AT) :", self._sp_taux_cnss_pat)
        fl.addRow("CNSS patronale (charge) :", self._lbl_cnss_pat)
        fl.addRow("Salaire Imposable :", self._lbl_imp)
        fl.addRow("", self._chk_chef)
        fl.addRow("Enfants à charge :", self._sp_enf)
        fl.addRow("", self._chk_auto_rs)
        fl.addRow("RS / IRPP Salaires :", self._sp_rs)
        fl.addRow("CSS Salarié (0.5%) :", self._lbl_css)
        fl.addRow("Net à payer :", self._lbl_net)
        fl.addRow("", self._chk_tfp)
        fl.addRow("", self._chk_fopro)
        vl.addLayout(fl)

        for w in (self._sp_brut, self._sp_taux_cnss, self._sp_taux_cnss_pat, self._sp_enf, self._sp_rs):
            w.valueChanged.connect(self._recalc)
        for c in (self._chk_chef, self._chk_auto_rs):
            c.toggled.connect(self._recalc)

        btns = QHBoxLayout()
        btns.addStretch()
        b_ok = QPushButton("💾 Valider")
        b_ok.setStyleSheet(_btn_style(COLORS.get("success", "#10B981"), "#FFFFFF"))
        b_ok.clicked.connect(self._accept)
        b_ca = QPushButton("Annuler")
        b_ca.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
        b_ca.clicked.connect(self.reject)
        btns.addWidget(b_ok); btns.addWidget(b_ca)
        vl.addLayout(btns)

    def _on_tiers_pick(self):
        data = self._cb_tiers.currentData()
        if data:
            _tid, nom, cin = data
            self._ed_nom.setText(nom)
            self._ed_cin.setText(cin)

    def _load(self):
        l = self.ligne
        if l is None:
            return
        self._ed_nom.setText(l.salarie_nom or "")
        self._ed_cin.setText(l.cin or "")
        self._ed_cnss.setText(l.matricule_cnss or "")
        self._sp_brut.setValue(float(l.salaire_brut or 0.0))
        self._sp_taux_cnss.setValue(float(l.taux_cnss if l.taux_cnss is not None else 9.18))
        t_pat = getattr(l, "taux_cnss_patronale", None)
        self._sp_taux_cnss_pat.setValue(float(t_pat if t_pat is not None else 16.57))
        self._chk_chef.setChecked(bool(l.chef_famille))
        self._sp_enf.setValue(int(l.nb_enfants or 0))
        self._chk_auto_rs.setChecked(False)
        self._sp_rs.setValue(float(l.rs_irpp or 0.0))
        self._chk_tfp.setChecked(bool(l.soumis_tfp))
        self._chk_fopro.setChecked(bool(l.soumis_foprolos))

    def _recalc(self):
        auto = self._chk_auto_rs.isChecked()
        self._sp_rs.setEnabled(not auto)
        res = calculer_ligne_paie(
            salaire_brut=self._sp_brut.value(),
            taux_cnss_pct=self._sp_taux_cnss.value(),
            taux_cnss_patronale_pct=self._sp_taux_cnss_pat.value(),
            chef_famille=self._chk_chef.isChecked(),
            nb_enfants=self._sp_enf.value(),
            auto_irpp=auto,
            rs_irpp_manuel=self._sp_rs.value(),
        )
        if auto:
            self._sp_rs.blockSignals(True)
            self._sp_rs.setValue(res["rs_irpp"])
            self._sp_rs.blockSignals(False)
        self._lbl_cnss.setText(f"{res['retenue_cnss']:,.3f} D")
        self._lbl_cnss_pat.setText(f"{res['cnss_patronale']:,.3f} D")
        self._lbl_imp.setText(f"{res['salaire_imposable']:,.3f} D")
        self._lbl_css.setText(f"{res['css_salarie']:,.3f} D")
        self._lbl_net.setText(f"{res['net_a_payer']:,.3f} D")
        self._last_res = res

    def _accept(self):
        nom = self._ed_nom.text().strip()
        if not nom:
            styled_warning(self, "Attention", "Le nom du salarié est obligatoire.")
            return
        tdata = self._cb_tiers.currentData()
        self.result_data = {
            "tiers_id": tdata[0] if tdata else (self.ligne.tiers_id if self.ligne else None),
            "salarie_nom": nom,
            "cin": self._ed_cin.text().strip() or None,
            "matricule_cnss": self._ed_cnss.text().strip() or None,
            "salaire_brut": self._sp_brut.value(),
            "taux_cnss": self._sp_taux_cnss.value(),
            "retenue_cnss": self._last_res["retenue_cnss"],
            "taux_cnss_patronale": self._sp_taux_cnss_pat.value(),
            "cnss_patronale": self._last_res["cnss_patronale"],
            "salaire_imposable": self._last_res["salaire_imposable"],
            "rs_irpp": self._last_res["rs_irpp"],
            "css_salarie": self._last_res["css_salarie"],
            "net_a_payer": self._last_res["net_a_payer"],
            "soumis_tfp": self._chk_tfp.isChecked(),
            "soumis_foprolos": self._chk_fopro.isChecked(),
            "chef_famille": self._chk_chef.isChecked(),
            "nb_enfants": self._sp_enf.value(),
        }
        self.accept()


# ─────────────────────────────────────────────────────────────────────────────
# Dialogue principal : Saisie Paie Mensuelle & Sync RS / TFP / FOPROLOS
# ─────────────────────────────────────────────────────────────────────────────

class PaieDialogQt(QDialog):
    """Fenêtre de saisie de la paie mensuelle liée à RS (code 1), TFP et FOPROLOS."""

    COLS = [
        "Salarié", "CIN", "Salaire Brut", "CNSS (9.18%)",
        "Imposable", "RS / IRPP", "CSS (0.5%)", "Net à payer", "TFP", "FOPRO"
    ]

    def __init__(
        self,
        parent,
        db_manager,
        declaration_id: int,
        on_synced: Optional[Callable[[], None]] = None,
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self.declaration_id = declaration_id
        self.on_synced = on_synced
        self._societe_id: Optional[int] = None
        self._mois: int = 1
        self._annee: int = 2026
        self._row_ids: dict[int, int] = {}

        self.setWindowTitle("💼 Saisie de la Paie Mensuelle (Liaison RS · TFP · FOPROLOS)")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.setMinimumSize(940, 580)
        self.resize(1040, 640)
        self._build_ui()
        self._load_data()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)
        vl.setSpacing(10)

        self._lbl_header = QLabel("<b>Paie Mensuelle</b>")
        self._lbl_header.setStyleSheet("font-size: 11pt;")
        vl.addWidget(self._lbl_header)

        # Barre d'actions
        bar = QHBoxLayout()
        btn_add = QPushButton("➕ Ajouter salarié")
        btn_add.setStyleSheet(_btn_style(COLORS.get("success", "#10B981"), "#FFFFFF"))
        btn_add.clicked.connect(self._add_ligne)

        btn_edit = QPushButton("✏️ Modifier")
        btn_edit.setStyleSheet(_btn_style(COLORS.get("primary", "#2563EB"), "#FFFFFF"))
        btn_edit.clicked.connect(self._edit_ligne)

        btn_del = QPushButton("🗑️ Supprimer")
        btn_del.setStyleSheet(_btn_style("#DC2626", "#FFFFFF"))
        btn_del.clicked.connect(self._delete_ligne)

        btn_copy_prev = QPushButton("📋 Reprendre mois précédent")
        btn_copy_prev.setStyleSheet(_btn_style("#0F766E", "#FFFFFF"))
        btn_copy_prev.clicked.connect(self._copy_previous_month)

        for b in (btn_add, btn_edit, btn_del, btn_copy_prev):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            bar.addWidget(b)
        bar.addStretch()
        vl.addLayout(bar)

        # Tableau salariés
        self._table = QTableWidget(0, len(self.COLS))
        self._table.setHorizontalHeaderLabels(self.COLS)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.verticalHeader().setVisible(False)
        self._table.doubleClicked.connect(self._edit_ligne)
        apply_table_theme(self._table)
        h = self._table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for i in range(1, len(self.COLS)):
            h.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        vl.addWidget(self._table, stretch=1)

        # Bandeau totaux
        tot_frame = QFrame()
        tot_frame.setStyleSheet(
            f"background:{COLORS.get('surface', '#F8FAFC')}; "
            f"border:1px solid {COLORS.get('border', '#CBD5E1')}; border-radius:8px; padding:8px;"
        )
        tl = QHBoxLayout(tot_frame)
        self._lbl_totals = QLabel("Totaux : —")
        self._lbl_totals.setStyleSheet("font-weight:bold; font-size:9.5pt; border:none;")
        tl.addWidget(self._lbl_totals)
        vl.addWidget(tot_frame)

        # Pied de fenêtre : Synchronisation vers RS, TFP & FOPROLOS
        foot = QHBoxLayout()
        btn_sync = QPushButton("🔗 Synchroniser vers RS (Salaires), TFP & FOPROLOS")
        btn_sync.setStyleSheet(_btn_style("#7C3AED", "#FFFFFF"))
        btn_sync.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_sync.clicked.connect(self._sync_to_declaration)
        foot.addWidget(btn_sync)
        foot.addStretch()

        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
        btn_close.clicked.connect(self.accept)
        foot.addWidget(btn_close)
        vl.addLayout(foot)

    def _load_data(self):
        self._row_ids.clear()
        self._table.setRowCount(0)
        session = self.db_manager.get_session() if self.db_manager else None
        if not session:
            return
        try:
            from models import DeclarationMensuelle, PaieMensuelle
            decl = session.get(DeclarationMensuelle, self.declaration_id)
            if not decl:
                return
            self._societe_id = decl.societe_id
            self._mois = decl.mois
            self._annee = decl.annee
            soc_nom = decl.societe.raison_sociale if decl.societe else ""
            mois_nom = MOIS_NOMS.get(decl.mois, str(decl.mois))
            self._lbl_header.setText(f"<b>💼 Paie Mensuelle — {soc_nom} · {mois_nom} {decl.annee}</b>")

            lignes = session.query(PaieMensuelle).filter_by(
                declaration_id=self.declaration_id
            ).order_by(PaieMensuelle.salarie_nom).all()

            tot_brut = tot_cnss = tot_pat = tot_imp = tot_rs = tot_css = tot_net = 0.0
            for l in lignes:
                r = self._table.rowCount()
                self._table.insertRow(r)
                self._row_ids[r] = l.id
                vals = [
                    l.salarie_nom or "",
                    l.cin or "—",
                    f"{l.salaire_brut or 0:.3f}",
                    f"{l.retenue_cnss or 0:.3f}",
                    f"{l.salaire_imposable or 0:.3f}",
                    f"{l.rs_irpp or 0:.3f}",
                    f"{l.css_salarie or 0:.3f}",
                    f"{l.net_a_payer or 0:.3f}",
                    "✅" if l.soumis_tfp else "❌",
                    "✅" if l.soumis_foprolos else "❌",
                ]
                for c, v in enumerate(vals):
                    it = QTableWidgetItem(v)
                    if c in (2, 3, 4, 5, 6, 7):
                        it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    elif c in (1, 8, 9):
                        it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self._table.setItem(r, c, it)
                tot_brut += float(l.salaire_brut or 0.0)
                tot_cnss += float(l.retenue_cnss or 0.0)
                pat_v = getattr(l, "cnss_patronale", None)
                tot_pat += float(pat_v if pat_v is not None else round(float(l.salaire_brut or 0.0) * 0.1657, 3))
                tot_imp += float(l.salaire_imposable or 0.0)
                tot_rs += float(l.rs_irpp or 0.0)
                tot_css += float(l.css_salarie or 0.0)
                tot_net += float(l.net_a_payer or 0.0)

            self._lbl_totals.setText(
                f"Effectif : {len(lignes)}  |  Brut : {tot_brut:,.3f} D  |  CNSS Pat. : {tot_pat:,.3f} D  |  "
                f"Coût Emp. : {tot_brut + tot_pat:,.3f} D  |  RS+CSS : {tot_rs + tot_css:,.3f} D  |  Net : {tot_net:,.3f} D"
            )
        finally:
            session.close()

    def _ensure_salarie_tiers(self, session, data: dict) -> Optional[int]:
        """Lie ou crée automatiquement la fiche Tiers (Salarié) correspondante."""
        if data.get("tiers_id"):
            return data["tiers_id"]
        from sqlalchemy import or_
        from models import Tiers, TypeTiers
        nom = (data.get("salarie_nom") or "").strip()
        cin_raw = (data.get("cin") or "").strip()
        cin_norm = cin_raw.zfill(8) if cin_raw.isdigit() and len(cin_raw) <= 8 else cin_raw

        existing = None
        if cin_norm:
            existing = session.query(Tiers).filter(
                Tiers.cin == cin_norm,
                or_(Tiers.societe_id == self._societe_id, Tiers.societe_id.is_(None)),
            ).first()
        if existing is None and nom:
            existing = session.query(Tiers).filter(
                Tiers.type_tiers == TypeTiers.SALARIE,
                Tiers.nom.ilike(nom),
                or_(Tiers.societe_id == self._societe_id, Tiers.societe_id.is_(None)),
            ).first()
        if existing is not None:
            eid = getattr(existing, "id", None)
            return int(eid) if eid is not None else None

        new_t = Tiers(
            societe_id=self._societe_id,
            type_tiers=TypeTiers.SALARIE,
            type_personne="PP",
            nom=nom,
            cin=cin_norm or None,
        )
        session.add(new_t)
        session.flush()
        nid: Any = getattr(new_t, "id", None)
        return int(nid) if nid is not None else None

    def _add_ligne(self):
        if self._societe_id is None:
            return
        dlg = _PaieLigneDialog(self, self.db_manager, self._societe_id)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_data:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import PaieMensuelle
            payload = dict(dlg.result_data)
            payload["tiers_id"] = self._ensure_salarie_tiers(session, payload)
            row = PaieMensuelle(
                declaration_id=self.declaration_id,
                societe_id=self._societe_id,
                mois=self._mois,
                annee=self._annee,
                **payload,
            )
            session.add(row)
            session.commit()
            self._load_data()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _edit_ligne(self):
        r = self._table.currentRow()
        lid = self._row_ids.get(r)
        if not lid or self._societe_id is None:
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import PaieMensuelle
            ligne = session.get(PaieMensuelle, lid)
            if not ligne:
                return
            dlg = _PaieLigneDialog(self, self.db_manager, self._societe_id, ligne=ligne)
            if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.result_data:
                return
            for k, v in dlg.result_data.items():
                setattr(ligne, k, v)
            session.commit()
            self._load_data()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _delete_ligne(self):
        r = self._table.currentRow()
        lid = self._row_ids.get(r)
        if not lid:
            return
        if not styled_question(self, "Confirmation", "Supprimer cette ligne de paie ?"):
            return
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import PaieMensuelle
            ligne = session.get(PaieMensuelle, lid)
            if ligne:
                session.delete(ligne)
                session.commit()
            self._load_data()
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _copy_previous_month(self):
        if self._societe_id is None:
            return
        prev_m = 12 if self._mois == 1 else self._mois - 1
        prev_y = self._annee - 1 if self._mois == 1 else self._annee
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            from models import PaieMensuelle
            prev_rows = session.query(PaieMensuelle).filter_by(
                societe_id=self._societe_id, mois=prev_m, annee=prev_y
            ).all()
            if not prev_rows:
                styled_info(self, "Information", f"Aucune paie enregistrée pour {prev_m:02d}/{prev_y}.")
                return
            for p in prev_rows:
                session.add(PaieMensuelle(
                    declaration_id=self.declaration_id,
                    societe_id=self._societe_id,
                    tiers_id=p.tiers_id,
                    mois=self._mois,
                    annee=self._annee,
                    salarie_nom=p.salarie_nom,
                    cin=p.cin,
                    matricule_cnss=p.matricule_cnss,
                    salaire_brut=p.salaire_brut,
                    taux_cnss=p.taux_cnss,
                    retenue_cnss=p.retenue_cnss,
                    salaire_imposable=p.salaire_imposable,
                    rs_irpp=p.rs_irpp,
                    css_salarie=p.css_salarie,
                    net_a_payer=p.net_a_payer,
                    soumis_tfp=p.soumis_tfp,
                    soumis_foprolos=p.soumis_foprolos,
                    chef_famille=p.chef_famille,
                    nb_enfants=p.nb_enfants,
                ))
            session.commit()
            self._load_data()
            styled_info(self, "Reprise effectuée", f"{len(prev_rows)} ligne(s) reprise(s) depuis {prev_m:02d}/{prev_y}.")
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur", str(e))
        finally:
            session.close()

    def _sync_to_declaration(self):
        session = self.db_manager.get_session()
        if not session:
            return
        try:
            res = synchroniser_paie_vers_declaration(session, self.declaration_id)
            session.commit()
            if self.on_synced:
                self.on_synced()
            styled_info(
                self,
                "Synchronisation réussie ✅",
                f"Les données de paie ({res['nb_salaries']} salarié(s)) ont été reportées :\n\n"
                f"• RS Salaires (Code 1) : Assiette {res['total_imposable']:,.3f} D → Retenue {res['total_rs']:,.3f} D\n"
                f"• TFP : Masse {res['base_tfp']:,.3f} D → À payer {res['tfp_a_payer']:,.3f} D\n"
                f"• FOPROLOS : Masse {res['base_foprolos']:,.3f} D → Dû {res['foprolos_du']:,.3f} D",
            )
        except Exception as e:
            session.rollback()
            styled_critical(self, "Erreur Synchronisation", str(e))
        finally:
            session.close()
