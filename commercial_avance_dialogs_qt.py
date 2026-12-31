# -*- coding: utf-8 -*-
"""
commercial_avance_dialogs_qt.py
===============================
Dialogues PySide6 de la Phase 1 Sage 100 Commercial :
  • StatistiquesCommercialesDialogQt : Palmarès Top Clients, Top Articles, Familles, Magasins, N vs N-1 + PDF
  • AbonnementsCommerciauxDialogQt   : Facturation récurrente (Mensuel/Trimestriel/Annuel) + génération en lot
  • LotsSeriesDialogQt               : Traçabilité Lots & Numéros de série (FEFO) + Alertes péremption
"""
from __future__ import annotations

from datetime import date
import os
from typing import Any, Optional

from PySide6.QtCore import Qt, QUrl, Slot
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from commercial_avance_engine import (
    calculer_statistiques_commerciales,
    creer_abonnement_commercial,
    enregistrer_lot_serie,
    generer_factures_abonnements_echus,
    lister_lots_peremption_proche,
)
from msgbox_qt import styled_critical, styled_info, styled_warning
from theme_qt import COLORS, apply_table_theme, auto_fit_dialog, btn_style, make_kpi_card


def _fmt_dt(v: Any) -> str:
    try:
        return f"{float(v or 0.0):,.3f}".replace(",", " ")
    except Exception:
        return "0.000"


class StatistiquesCommercialesDialogQt(QDialog):
    """Tableau de bord Statistiques Commerciales & Palmarès (Sage 100 État)."""

    def __init__(self, parent, db_manager, societe_id: int, exercice: Optional[int] = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.exercice = exercice or date.today().year
        self.setWindowTitle("📊 Statistiques Commerciales & Palmarès (Sage 100)")
        self.resize(1060, 680)
        self._build_ui()
        self._reload()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("<b>Exercice :</b>"))
        self._sp_ex = QSpinBox()
        self._sp_ex.setRange(2000, 2100)
        self._sp_ex.setValue(self.exercice)
        self._sp_ex.valueChanged.connect(self._reload)
        top.addWidget(self._sp_ex)

        b_pdf = QPushButton("📄 Exporter Palmarès PDF")
        b_pdf.setStyleSheet(btn_style(COLORS.get("purple", "#7C3AED")))
        b_pdf.clicked.connect(self._export_pdf)
        top.addWidget(b_pdf)
        top.addStretch()
        vl.addLayout(top)

        kpi = QHBoxLayout()
        c1, _, self._k_ca = make_kpi_card("🛒 CA HT Net", "0.000 DT", "#059669")
        c2, _, self._k_mrg = make_kpi_card("📈 Marge HT (%)", "0.000 DT", "#0284C7")
        c3, _, self._k_nb = make_kpi_card("🧾 Factures / Panier Moy.", "0", "#4F46E5")
        c4, _, self._k_ev = make_kpi_card("📆 Évolution N vs N-1", "—", "#D97706")
        for c in (c1, c2, c3, c4):
            kpi.addWidget(c, 1)
        vl.addLayout(kpi)

        tabs = QTabWidget()
        self._tbl_cli = self._make_tbl(["Rang", "Client", "Nb Docs", "CA HT (DT)", "CA TTC (DT)", "Part CA %"], stretch_col=1)
        self._tbl_art = self._make_tbl(["Rang", "Réf.", "Article", "Qté", "CA HT (DT)", "Marge HT (DT)", "Marge %"], stretch_col=2)
        self._tbl_fam = self._make_tbl(["Famille d'articles", "CA HT (DT)", "Marge HT (DT)", "Part CA %"], stretch_col=0)
        self._tbl_mag = self._make_tbl(["Code Magasin", "Nom Magasin", "Nb Docs", "CA HT (DT)", "CA TTC (DT)"], stretch_col=1)
        self._tbl_mois = self._make_tbl(["Mois", "CA HT (DT)", "CA TTC (DT)", "Marge HT (DT)"], stretch_col=0)
        tabs.addTab(self._tbl_cli, "🏆 Top Clients")
        tabs.addTab(self._tbl_art, "📦 Top Articles")
        tabs.addTab(self._tbl_fam, "🏷️ Par Famille")
        tabs.addTab(self._tbl_mag, "🏪 Par Magasin")
        tabs.addTab(self._tbl_mois, "📅 Mensuel")
        vl.addWidget(tabs, 1)

        foot = QHBoxLayout()
        foot.addStretch()
        b_cl = QPushButton("Fermer")
        b_cl.setStyleSheet(btn_style("#64748B"))
        b_cl.clicked.connect(self.accept)
        foot.addWidget(b_cl)
        vl.addLayout(foot)

    def _make_tbl(self, headers: list[str], stretch_col: int) -> QTableWidget:
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.verticalHeader().setVisible(False)
        t.horizontalHeader().setSectionResizeMode(stretch_col, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(t)
        return t

    def _reload(self):
        if not self.db_manager or not self.societe_id:
            return
        self.exercice = self._sp_ex.value()
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            data = calculer_statistiques_commerciales(s, self.societe_id, self.exercice)
        finally:
            s.close()

        syn = data["synthese"]
        self._k_ca.setText(f"{_fmt_dt(syn['ca_ht'])} DT")
        self._k_mrg.setText(f"{_fmt_dt(syn['marge_ht'])} DT ({syn['taux_marge_pct']:.1f}%)")
        self._k_nb.setText(f"{syn['nb_factures']} · {_fmt_dt(syn['panier_moyen_ht'])} DT")
        ev = syn["evolution_pct"]
        self._k_ev.setText(f"{ev:+.1f} % (N-1: {_fmt_dt(syn['ca_ht_n1'])})" if ev is not None else "N-1 = 0")

        self._fill(self._tbl_cli, [
            (str(i + 1), c["tiers_nom"], str(c["nb_docs"]), _fmt_dt(c["ca_ht"]), _fmt_dt(c["ca_ttc"]), f"{c['part_pct']:.1f} %")
            for i, c in enumerate(data["top_clients"])
        ], right_cols={2, 3, 4, 5})
        self._fill(self._tbl_art, [
            (str(i + 1), a["reference"], a["designation"], f"{a['quantite']:g}", _fmt_dt(a["ca_ht"]), _fmt_dt(a["marge_ht"]), f"{a['taux_marge_pct']:.1f} %")
            for i, a in enumerate(data["top_articles"])
        ], right_cols={3, 4, 5, 6})
        self._fill(self._tbl_fam, [
            (f["famille"], _fmt_dt(f["ca_ht"]), _fmt_dt(f["marge_ht"]), f"{f['part_pct']:.1f} %")
            for f in data["par_famille"]
        ], right_cols={1, 2, 3})
        self._fill(self._tbl_mag, [
            (m["depot_code"], m["depot_nom"], str(m["nb_docs"]), _fmt_dt(m["ca_ht"]), _fmt_dt(m["ca_ttc"]))
            for m in data["par_magasin"]
        ], right_cols={2, 3, 4})
        mois_noms = ["Janvier", "Février", "Mars", "Avril", "Mai", "Juin", "Juillet", "Août", "Septembre", "Octobre", "Novembre", "Décembre"]
        self._fill(self._tbl_mois, [
            (mois_noms[m["mois"] - 1], _fmt_dt(m["ca_ht"]), _fmt_dt(m["ca_ttc"]), _fmt_dt(m["marge_ht"]))
            for m in data["par_mois"]
        ], right_cols={1, 2, 3})

    def _fill(self, tbl: QTableWidget, rows: list[tuple[str, ...]], right_cols: set[int]):
        tbl.setRowCount(0)
        for row in rows:
            r = tbl.rowCount()
            tbl.insertRow(r)
            for ci, val in enumerate(row):
                it = QTableWidgetItem(val)
                if ci in right_cols:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                tbl.setItem(r, ci, it)

    @Slot()
    def _export_pdf(self):
        if not self.db_manager or not self.societe_id:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Exporter Palmarès PDF", f"Statistiques_Commerciales_{self.exercice}.pdf", "PDF (*.pdf)")
        if not path:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from commercial_pdf_qt import generer_statistiques_commerciales_pdf
            generer_statistiques_commerciales_pdf(s, self.societe_id, self.exercice, path)
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(path)))
        except Exception as e:
            styled_critical(self, "Erreur PDF", str(e))
        finally:
            s.close()


class AbonnementsCommerciauxDialogQt(QDialog):
    """Gestion de la Facturation Récurrente / Abonnements commerciaux (Sage 100)."""

    def __init__(self, parent, db_manager, societe_id: int):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.setWindowTitle("🔁 Abonnements & Facturation Récurrente")
        self.resize(960, 520)
        self._build_ui()
        self._reload()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        bar = QHBoxLayout()
        b_new = QPushButton("➕ Nouvel Abonnement")
        b_new.setStyleSheet(btn_style(COLORS["success"]))
        b_new.clicked.connect(self._new_abo)
        b_gen = QPushButton("⚡ Générer les Factures Échues")
        b_gen.setStyleSheet(btn_style(COLORS["primary"]))
        b_gen.clicked.connect(self._gen_echus)
        bar.addWidget(b_new)
        bar.addWidget(b_gen)
        bar.addStretch()
        vl.addLayout(bar)

        self._tbl = QTableWidget(0, 8)
        self._tbl.setHorizontalHeaderLabels([
            "Code", "Libellé", "Client", "Périodicité", "Prochaine Fact.", "Fin", "Générées", "Statut",
        ])
        self._tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tbl.verticalHeader().setVisible(False)
        self._tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl)
        vl.addWidget(self._tbl, 1)

        foot = QHBoxLayout()
        foot.addStretch()
        b_cl = QPushButton("Fermer")
        b_cl.setStyleSheet(btn_style("#64748B"))
        b_cl.clicked.connect(self.accept)
        foot.addWidget(b_cl)
        vl.addLayout(foot)

    def _reload(self):
        if not self.db_manager or not self.societe_id:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import AbonnementCommercial
            abos: list[Any] = (
                s.query(AbonnementCommercial)
                .filter_by(societe_id=self.societe_id)
                .order_by(AbonnementCommercial.prochaine_facturation.asc())
                .all()
            )
            self._tbl.setRowCount(0)
            for ab in abos:
                r = self._tbl.rowCount()
                self._tbl.insertRow(r)
                for ci, val in enumerate((
                    str(ab.code), str(ab.libelle), str(ab.tiers_nom), str(ab.periodicite),
                    str(ab.prochaine_facturation), str(ab.date_fin or "—"),
                    str(ab.nb_factures_generees or 0), "Actif" if ab.actif else "Clos",
                )):
                    self._tbl.setItem(r, ci, QTableWidgetItem(val))
        finally:
            s.close()

    @Slot()
    def _new_abo(self):
        if not self.db_manager or not self.societe_id:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("➕ Nouvel Abonnement Récurrent")
        fl = QFormLayout(dlg)
        ed_code = QLineEdit(f"ABO-{date.today().strftime('%y%m')}")
        ed_lib = QLineEdit()
        ed_lib.setPlaceholderText("ex. Contrat Maintenance Mensuelle")
        ed_cli = QLineEdit()
        ed_cli.setPlaceholderText("Nom du client")
        cb_per = QComboBox()
        for p in ("MENSUEL", "TRIMESTRIEL", "SEMESTRIEL", "ANNUEL"):
            cb_per.addItem(p)
        ed_deb = QLineEdit(date.today().isoformat())
        ed_des = QLineEdit("Prestation mensuelle d'abonnement")
        ed_pu = QLineEdit("500.000")
        ed_tva = QLineEdit("19")
        chk_val = QCheckBox("Valider automatiquement la facture générée")
        fl.addRow("Code :", ed_code)
        fl.addRow("Libellé * :", ed_lib)
        fl.addRow("Client * :", ed_cli)
        fl.addRow("Périodicité :", cb_per)
        fl.addRow("1re échéance (AAAA-MM-JJ) :", ed_deb)
        fl.addRow("Désignation ligne :", ed_des)
        fl.addRow("Montant HT (DT) :", ed_pu)
        fl.addRow("Taux TVA (%) :", ed_tva)
        fl.addRow("", chk_val)
        hb = QHBoxLayout()
        b_ok = QPushButton("💾 Créer")
        b_ok.setStyleSheet(btn_style(COLORS["success"]))
        b_ok.clicked.connect(dlg.accept)
        b_ca = QPushButton("Annuler")
        b_ca.clicked.connect(dlg.reject)
        hb.addStretch()
        hb.addWidget(b_ca)
        hb.addWidget(b_ok)
        fl.addRow(hb)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            creer_abonnement_commercial(
                s, self.societe_id,
                code=ed_code.text().strip(),
                libelle=ed_lib.text().strip() or "Abonnement",
                tiers_id=None,
                tiers_nom=ed_cli.text().strip() or "Client",
                periodicite=cb_per.currentText(),
                date_debut=ed_deb.text().strip(),
                lignes=[{
                    "designation": ed_des.text().strip() or "Abonnement",
                    "quantite": 1.0,
                    "prix_unitaire_ht": float(ed_pu.text().replace(",", ".") or 0.0),
                    "taux_tva": float(ed_tva.text().replace(",", ".") or 19.0),
                }],
                auto_valider=chk_val.isChecked(),
            )
            s.commit()
            self._reload()
        except Exception as e:
            s.rollback()
            styled_critical(self, "Erreur abonnement", str(e))
        finally:
            s.close()

    @Slot()
    def _gen_echus(self):
        if not self.db_manager or not self.societe_id:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            facs = generer_factures_abonnements_echus(s, self.societe_id)
            s.commit()
            self._reload()
            if facs:
                nums = ", ".join(str(f.numero) for f in facs)
                styled_info(self, "Factures générées ✅", f"{len(facs)} facture(s) d'abonnement générée(s) :\n{nums}")
            else:
                styled_info(self, "Aucune échéance", "Aucun abonnement actif n'est échu à la date du jour.")
        except Exception as e:
            s.rollback()
            styled_critical(self, "Erreur génération", str(e))
        finally:
            s.close()


class LotsSeriesDialogQt(QDialog):
    """Traçabilité Lots, Numéros de Série (FEFO) et Alertes Péremption."""

    def __init__(self, parent, db_manager, societe_id: int):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.setWindowTitle("🏷️ Lots, Numéros de Série (FEFO) & Alertes Péremption")
        self.resize(980, 560)
        self._build_ui()
        self._reload()
        auto_fit_dialog(self)

    def _build_ui(self):
        vl = QVBoxLayout(self)
        bar = QHBoxLayout()
        b_add = QPushButton("➕ Enregistrer un Lot / N° Série")
        b_add.setStyleSheet(btn_style(COLORS["success"]))
        b_add.clicked.connect(self._add_lot)
        bar.addWidget(b_add)
        bar.addStretch()
        vl.addLayout(bar)

        tabs = QTabWidget()
        self._tbl_all = QTableWidget(0, 8)
        self._tbl_all.setHorizontalHeaderLabels(["Type", "Article", "Dépôt", "N° Lot", "N° Série", "Péremption", "Qté Restante", "CUMP"])
        self._tbl_all.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_all.verticalHeader().setVisible(False)
        self._tbl_all.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_all)

        self._tbl_al = QTableWidget(0, 7)
        self._tbl_al.setHorizontalHeaderLabels(["Alerte", "Article", "Dépôt", "N° Lot", "Péremption", "Jours restants", "Qté Restante"])
        self._tbl_al.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tbl_al.verticalHeader().setVisible(False)
        self._tbl_al.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(self._tbl_al)

        tabs.addTab(self._tbl_all, "📦 Tous les Lots & Séries actifs")
        tabs.addTab(self._tbl_al, "⚠️ Alertes Péremption (≤ 30 j)")
        vl.addWidget(tabs, 1)

        foot = QHBoxLayout()
        foot.addStretch()
        b_cl = QPushButton("Fermer")
        b_cl.setStyleSheet(btn_style("#64748B"))
        b_cl.clicked.connect(self.accept)
        foot.addWidget(b_cl)
        vl.addLayout(foot)

    def _reload(self):
        if not self.db_manager or not self.societe_id:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import Article, DepotStock, LotSerieStock
            art_m = {int(a.id): f"{a.reference} — {a.designation}" for a in s.query(Article).filter_by(societe_id=self.societe_id).all()}
            dep_m = {int(d.id): str(d.nom) for d in s.query(DepotStock).filter_by(societe_id=self.societe_id).all()}
            lots: list[Any] = (
                s.query(LotSerieStock)
                .filter(LotSerieStock.societe_id == self.societe_id, LotSerieStock.quantite_restante > 0.0001)
                .order_by(LotSerieStock.date_peremption.asc(), LotSerieStock.id.desc())
                .all()
            )
            self._tbl_all.setRowCount(0)
            for l in lots:
                r = self._tbl_all.rowCount()
                self._tbl_all.insertRow(r)
                for ci, val in enumerate((
                    str(l.type_suivi), art_m.get(int(l.article_id), f"#{l.article_id}"),
                    dep_m.get(int(l.depot_id), f"#{l.depot_id}"),
                    str(l.numero_lot), str(l.numero_serie or "—"),
                    str(l.date_peremption or "—"), f"{float(l.quantite_restante):g}", _fmt_dt(l.cout_unitaire),
                )):
                    self._tbl_all.setItem(r, ci, QTableWidgetItem(val))

            als = lister_lots_peremption_proche(s, self.societe_id, jours_alerte=30)
            self._tbl_al.setRowCount(0)
            for a in als:
                r = self._tbl_al.rowCount()
                self._tbl_al.insertRow(r)
                for ci, val in enumerate((
                    a["statut_alerte"], f"{a['article_ref']} — {a['article_designation']}",
                    a["depot_nom"], a["numero_lot"], a["date_peremption"],
                    str(a["jours_restants"]), f"{a['quantite_restante']:g}",
                )):
                    it = QTableWidgetItem(val)
                    if ci == 0:
                        it.setForeground(QColor("#DC2626" if a["jours_restants"] < 0 else "#D97706"))
                    self._tbl_al.setItem(r, ci, it)
        finally:
            s.close()

    @Slot()
    def _add_lot(self):
        if not self.db_manager or not self.societe_id:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import Article, DepotStock
            arts = [(int(a.id), f"{a.reference} — {a.designation}") for a in s.query(Article).filter_by(societe_id=self.societe_id, actif=True).all()]
            deps = [(int(d.id), f"{d.code} — {d.nom}") for d in s.query(DepotStock).filter_by(societe_id=self.societe_id, actif=True).all()]
        finally:
            s.close()
        if not arts or not deps:
            styled_warning(self, "Données requises", "Créez au moins un article et un dépôt avant d'enregistrer un lot.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("➕ Enregistrer un Lot / N° Série")
        fl = QFormLayout(dlg)
        cb_t = QComboBox()
        cb_t.addItems(["LOT", "SERIE"])
        cb_a = QComboBox()
        for aid, lbl in arts:
            cb_a.addItem(lbl, userData=aid)
        cb_d = QComboBox()
        for did, lbl in deps:
            cb_d.addItem(lbl, userData=did)
        ed_lot = QLineEdit()
        ed_ser = QLineEdit()
        ed_exp = QLineEdit()
        ed_exp.setPlaceholderText("AAAA-MM-JJ (optionnel)")
        ed_qte = QLineEdit("10")
        fl.addRow("Type :", cb_t)
        fl.addRow("Article :", cb_a)
        fl.addRow("Dépôt :", cb_d)
        fl.addRow("N° Lot :", ed_lot)
        fl.addRow("N° Série (si SERIE) :", ed_ser)
        fl.addRow("Date péremption :", ed_exp)
        fl.addRow("Quantité :", ed_qte)
        hb = QHBoxLayout()
        b_ok = QPushButton("💾 Enregistrer")
        b_ok.setStyleSheet(btn_style(COLORS["success"]))
        b_ok.clicked.connect(dlg.accept)
        b_ca = QPushButton("Annuler")
        b_ca.clicked.connect(dlg.reject)
        hb.addStretch()
        hb.addWidget(b_ca)
        hb.addWidget(b_ok)
        fl.addRow(hb)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            enregistrer_lot_serie(
                s, self.societe_id,
                article_id=int(cb_a.currentData()),
                depot_id=int(cb_d.currentData()),
                numero_lot=ed_lot.text().strip(),
                quantite=float(ed_qte.text().replace(",", ".") or 1.0),
                type_suivi=cb_t.currentText(),
                numero_serie=ed_ser.text().strip() or None,
                date_peremption=ed_exp.text().strip() or None,
            )
            s.commit()
            self._reload()
        except Exception as e:
            s.rollback()
            styled_critical(self, "Erreur lot/série", str(e))
        finally:
            s.close()
