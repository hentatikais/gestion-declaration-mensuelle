# -*- coding: utf-8 -*-
"""Dialogue Qt — Gestion des Articles Intermédiaires / Packs Multi-Sociétés (POS).

Permet de définir un article vendu en caisse tactile (POS) composé de 2+ articles
appartenant à 2+ sociétés distinctes :
- À la vente : 1 ticket séparé par société + 1 ticket récapitulatif global.
- À la synchronisation : 1 Facture + sortie stock + règlement générés dans chaque société.
"""
from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from msgbox_qt import styled_info, styled_warning
from theme_qt import COLORS, apply_table_theme, btn_style


class PacksMultiSocietesDialogQt(QDialog):
    """Gestion des Articles Intermédiaires / Packs Multi-Sociétés pour le POS."""

    def __init__(self, parent, db_manager, societe_id: int):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.setWindowTitle("🔀 Articles Intermédiaires Multi-Sociétés (POS)")
        self.resize(1020, 620)
        self._build_ui()
        self._refresh()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(14, 14, 14, 14)

        info = QLabel(
            "Un <b>Article Intermédiaire Multi-Sociétés</b> regroupe 2+ articles sur 2+ sociétés distinctes. "
            "À l'encaissement POS, le système imprime <b>1 ticket séparé par société + 1 ticket récapitulatif</b> "
            "et génère automatiquement une facture + sortie de stock + règlement dans chaque société."
        )
        info.setWordWrap(True)
        info.setStyleSheet("color: #334155; padding: 6px; background: #F1F5F9; border-radius: 6px;")
        vl.addWidget(info)

        top = QHBoxLayout()
        b_add = QPushButton("➕ Nouvel Article Intermédiaire Multi-Sociétés…")
        b_add.setStyleSheet(btn_style(COLORS["primary"]))
        b_add.clicked.connect(self._new_pack)
        b_del = QPushButton("🗑️ Désactiver sélection")
        b_del.setStyleSheet(btn_style("#DC2626"))
        b_del.clicked.connect(self._deactivate_selected)
        top.addWidget(b_add)
        top.addWidget(b_del)
        top.addStretch()
        vl.addLayout(top)

        self._tbl = QTableWidget(0, 6)
        self._tbl.setHorizontalHeaderLabels([
            "Code", "Désignation POS", "Catégorie", "Code-barres", "Composants & Sociétés", "Total TTC (DT)",
        ])
        self._tbl.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self._tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        apply_table_theme(self._tbl)
        vl.addWidget(self._tbl, 1)

        hb = QHBoxLayout()
        hb.addStretch()
        b_cl = QPushButton("Fermer")
        b_cl.clicked.connect(self.accept)
        hb.addWidget(b_cl)
        vl.addLayout(hb)

    def _refresh(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import Article, PackMultiSocietes, Societe

            smap = {int(sc.id): str(sc.raison_sociale) for sc in s.query(Societe).all()}
            packs: list[Any] = (
                s.query(PackMultiSocietes)
                .filter_by(societe_id=self.societe_id, actif=True)
                .order_by(PackMultiSocietes.code)
                .all()
            )
            self._tbl.setRowCount(len(packs))
            for i, pk in enumerate(packs):
                it0 = QTableWidgetItem(str(pk.code))
                it0.setData(Qt.ItemDataRole.UserRole, int(pk.id))
                self._tbl.setItem(i, 0, it0)
                self._tbl.setItem(i, 1, QTableWidgetItem(str(pk.designation)))
                self._tbl.setItem(i, 2, QTableWidgetItem(str(pk.categorie)))
                self._tbl.setItem(i, 3, QTableWidgetItem(str(pk.code_barres or "—")))
                parts = []
                tot_ttc = 0.0
                for cp in (pk.composants or []):
                    a: Any = s.get(Article, cp.article_id)
                    a_nom = str(a.designation) if a else f"Art #{cp.article_id}"
                    s_nom = smap.get(int(cp.target_societe_id), f"Soc #{cp.target_societe_id}")
                    ht = float(cp.quantite or 1.0) * float(cp.prix_unitaire_ht or 0.0)
                    fod = ht * 0.01 if bool(cp.soumis_fodec) else 0.0
                    ttc = (ht + fod) * (1.0 + float(cp.taux_tva or 0.0) / 100.0)
                    tot_ttc += ttc
                    parts.append(f"[{s_nom}] {float(cp.quantite):g}× {a_nom} ({ttc:.3f} DT)")
                self._tbl.setItem(i, 4, QTableWidgetItem(" + ".join(parts)))
                self._tbl.setItem(i, 5, QTableWidgetItem(f"{tot_ttc:,.3f}".replace(",", " ")))
        finally:
            s.close()

    @Slot()
    def _new_pack(self):
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import Article, DepotStock, Societe
            socs: list[Any] = s.query(Societe).filter_by(is_active=True).order_by(Societe.raison_sociale).all()
            arts_by_soc: dict[int, list[tuple[int, str, float, float, bool]]] = {}
            deps_by_soc: dict[int, list[tuple[int, str]]] = {}
            for sc in socs:
                sid = int(sc.id)
                arts_by_soc[sid] = [
                    (int(a.id), f"{a.reference} — {a.designation}", float(a.prix_vente_ht or 0.0), float(a.taux_tva or 19.0), bool(a.soumis_fodec))
                    for a in s.query(Article).filter_by(societe_id=sid, actif=True).order_by(Article.designation).all()
                ]
                deps_by_soc[sid] = [
                    (int(d.id), f"{d.code} — {d.nom}")
                    for d in s.query(DepotStock).filter_by(societe_id=sid, actif=True).order_by(DepotStock.id).all()
                ]
        finally:
            s.close()

        if len(socs) < 2:
            styled_warning(self, "2 sociétés requises", "Créez au moins 2 sociétés actives pour définir un pack multi-sociétés.")
            return

        dlg = QDialog(self)
        dlg.setWindowTitle("➕ Nouvel Article Intermédiaire Multi-Sociétés")
        dlg.resize(780, 560)
        vl = QVBoxLayout(dlg)
        fl = QFormLayout()
        ed_code = QLineEdit("PACK-MULTI-1")
        ed_des = QLineEdit()
        ed_des.setPlaceholderText("Ex: Pack Matériel + Installation")
        ed_cat = QLineEdit("Packs Multi-Sociétés")
        ed_cb = QLineEdit()
        fl.addRow("Code * :", ed_code)
        fl.addRow("Désignation POS * :", ed_des)
        fl.addRow("Catégorie POS :", ed_cat)
        fl.addRow("Code-barres :", ed_cb)
        vl.addLayout(fl)

        # Ajout de composants
        h_add = QHBoxLayout()
        cb_soc = QComboBox()
        for sc in socs:
            cb_soc.addItem(str(sc.raison_sociale), int(sc.id))
        cb_art = QComboBox()
        cb_dep = QComboBox()
        sp_q = QDoubleSpinBox()
        sp_q.setRange(0.01, 9999.0)
        sp_q.setValue(1.0)
        sp_pu = QDoubleSpinBox()
        sp_pu.setRange(0.0, 9999999.0)
        sp_pu.setDecimals(3)
        sp_tva = QDoubleSpinBox()
        sp_tva.setRange(0.0, 100.0)
        sp_tva.setValue(19.0)
        chk_fod = QCheckBox("FODEC 1%")

        def _reload_soc_combos():
            sid_c = cb_soc.currentData()
            cb_art.clear()
            cb_dep.clear()
            if sid_c is None:
                return
            for aid, lbl, pu, tva, fod in arts_by_soc.get(int(sid_c), []):
                cb_art.addItem(lbl, (aid, pu, tva, fod))
            cb_dep.addItem("Dépôt par défaut", None)
            for did, dlbl in deps_by_soc.get(int(sid_c), []):
                cb_dep.addItem(dlbl, did)
            if cb_art.count() > 0:
                _on_art_changed()

        def _on_art_changed():
            dat = cb_art.currentData()
            if dat:
                sp_pu.setValue(float(dat[1]))
                sp_tva.setValue(float(dat[2]))
                chk_fod.setChecked(bool(dat[3]))

        cb_soc.currentIndexChanged.connect(_reload_soc_combos)
        cb_art.currentIndexChanged.connect(_on_art_changed)
        _reload_soc_combos()

        composants_buf: list[dict[str, Any]] = []
        tbl_c = QTableWidget(0, 6)
        tbl_c.setHorizontalHeaderLabels(["Société", "Article", "Dépôt", "Qté", "PU HT", "TVA %"])
        tbl_c.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        apply_table_theme(tbl_c)

        def _add_comp():
            sid_c = cb_soc.currentData()
            dat_a = cb_art.currentData()
            if sid_c is None or not dat_a:
                styled_warning(dlg, "Article requis", "Sélectionnez une société ayant au moins un article actif.")
                return
            composants_buf.append({
                "target_societe_id": int(sid_c),
                "target_depot_id": cb_dep.currentData(),
                "article_id": int(dat_a[0]),
                "quantite": sp_q.value(),
                "prix_unitaire_ht": sp_pu.value(),
                "taux_tva": sp_tva.value(),
                "soumis_fodec": chk_fod.isChecked(),
            })
            r = tbl_c.rowCount()
            tbl_c.insertRow(r)
            tbl_c.setItem(r, 0, QTableWidgetItem(cb_soc.currentText()))
            tbl_c.setItem(r, 1, QTableWidgetItem(cb_art.currentText()))
            tbl_c.setItem(r, 2, QTableWidgetItem(cb_dep.currentText()))
            tbl_c.setItem(r, 3, QTableWidgetItem(f"{sp_q.value():g}"))
            tbl_c.setItem(r, 4, QTableWidgetItem(f"{sp_pu.value():.3f}"))
            tbl_c.setItem(r, 5, QTableWidgetItem(f"{sp_tva.value():g} %"))

        b_add_c = QPushButton("➕ Ajouter composant")
        b_add_c.setStyleSheet(btn_style("#0D9488"))
        b_add_c.clicked.connect(_add_comp)

        h_add.addWidget(cb_soc, 1)
        h_add.addWidget(cb_art, 2)
        h_add.addWidget(cb_dep, 1)
        vl.addLayout(h_add)

        h_add2 = QHBoxLayout()
        h_add2.addWidget(QLabel("Qté :"))
        h_add2.addWidget(sp_q)
        h_add2.addWidget(QLabel("PU HT :"))
        h_add2.addWidget(sp_pu)
        h_add2.addWidget(QLabel("TVA % :"))
        h_add2.addWidget(sp_tva)
        h_add2.addWidget(chk_fod)
        h_add2.addWidget(b_add_c)
        vl.addLayout(h_add2)
        vl.addWidget(tbl_c, 1)

        hb = QHBoxLayout()
        hb.addStretch()
        b_ok = QPushButton("💾 Enregistrer le Pack Multi-Sociétés")
        b_ok.setStyleSheet(btn_style(COLORS["primary"]))
        b_ok.clicked.connect(dlg.accept)
        b_no = QPushButton("Annuler")
        b_no.clicked.connect(dlg.reject)
        hb.addWidget(b_ok)
        hb.addWidget(b_no)
        vl.addLayout(hb)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        s2 = self.db_manager.get_session()
        if not s2:
            return
        try:
            from pos_offline_manager import creer_pack_multi_societes
            creer_pack_multi_societes(
                s2, self.societe_id, ed_code.text(), ed_des.text(), composants_buf,
                categorie=ed_cat.text(), code_barres=ed_cb.text(),
            )
            s2.commit()
            styled_info(self, "Pack Multi-Sociétés créé ✅", "Actualisez le catalogue POS pour le voir apparaître en caisse.")
        except Exception as e:
            s2.rollback()
            styled_warning(self, "Création impossible", str(e))
        finally:
            s2.close()
        self._refresh()

    @Slot()
    def _deactivate_selected(self):
        r = self._tbl.currentRow()
        if r < 0:
            return
        it = self._tbl.item(r, 0)
        if not it:
            return
        pid = int(it.data(Qt.ItemDataRole.UserRole))
        s = self.db_manager.get_session()
        if not s:
            return
        try:
            from models import PackMultiSocietes
            pk: Any = s.query(PackMultiSocietes).filter_by(id=pid, societe_id=self.societe_id).first()
            if pk is not None:
                pk.actif = False
                s.commit()
        finally:
            s.close()
        self._refresh()
