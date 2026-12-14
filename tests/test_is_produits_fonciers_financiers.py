# -*- coding: utf-8 -*-
import pytest
from typing import cast
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from models import Base, Societe, DeclarationIrppIs
from irpp_is_acomptes_dialog_qt import (
    calculer_produits_fonciers_financiers_is,
    calculer_is_annuel,
    IrppIsAcomptesDialogQt,
)


def test_calculer_produits_fonciers_financiers_is_hors_benefice():
    """Hors bénéfice : fonciers (100%) + financiers (100%) s'ajoutent à l'assiette IS ; dividendes exonérés (Art. 48-III)."""
    ff = calculer_produits_fonciers_financiers_is(
        benefice_fiscal=100_000.0,
        produits_fonciers=20_000.0,
        produits_financiers=10_000.0,
        dividendes_exoneres=15_000.0,
        inclus_dans_benefice=False,
    )
    assert ff["ajustement_assiette"] == 30_000.0
    assert ff["assiette_is_nette"] == 130_000.0
    assert ff["rs_estimee_fonciers"] == 2_000.0   # 10%
    assert ff["rs_estimee_financiers"] == 2_000.0 # 20%
    assert ff["rs_estimee_totale"] == 4_000.0

    res = calculer_is_annuel(
        benefice_fiscal=100_000.0,
        taux_is_pct=20.0,
        css_taux_pct=3.0,
        produits_fonciers=20_000.0,
        produits_financiers=10_000.0,
        dividendes_exoneres=15_000.0,
        produits_inclus_benefice=False,
    )
    assert res["assiette_is_nette"] == 130_000.0
    assert res["is_brut"] == 26_000.0   # 20% de 130 000
    assert res["css_montant"] == 3_900.0  # 3% de 130 000


def test_calculer_produits_fonciers_financiers_is_inclus_benefice():
    """Déjà inclus dans le bénéfice (ex. État de résultat) : seuls les dividendes exonérés sont déduits."""
    res = calculer_is_annuel(
        benefice_fiscal=100_000.0,
        taux_is_pct=20.0,
        css_taux_pct=3.0,
        produits_fonciers=20_000.0,
        produits_financiers=10_000.0,
        dividendes_exoneres=15_000.0,
        produits_inclus_benefice=True,
    )
    assert res["assiette_is_nette"] == 85_000.0
    assert res["is_brut"] == 17_000.0   # 20% de 85 000
    assert res["css_montant"] == 2_550.0  # 3% de 85 000


def test_ui_is_produits_fonciers_financiers_save_and_load(qapp_session, monkeypatch):
    """Vérifie la visibilité du bloc IS, le recalcul live, la sauvegarde et le rechargement."""
    import irpp_is_acomptes_dialog_qt as mod
    monkeypatch.setattr(mod, "styled_info", lambda *a, **kw: None)
    monkeypatch.setattr(mod, "styled_warning", lambda *a, **kw: None)

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)

    class _FakeDB:
        def get_session(self):
            return Session()

    with Session() as s:
        soc = Societe(raison_sociale="SARL IS FF", identifiant_fiscal="5555555/A/M/000", nature_dossier="PM")
        s.add(soc)
        s.commit()
        soc_id = cast(int, soc.id)

    db = _FakeDB()
    dlg = IrppIsAcomptesDialogQt(None, db, societe_id=soc_id, annee=2026)
    assert dlg._grp_is_ff.isHidden() is False
    assert dlg._grp_hors_act.isHidden() is True

    dlg._sp_ben_is.setValue(50_000.0)
    dlg._sp_is_fonciers.setValue(10_000.0)
    dlg._sp_is_financiers.setValue(5_000.0)
    dlg._sp_is_dividendes.setValue(8_000.0)
    dlg._chk_is_ff_inclus.setChecked(True)
    res = dlg._recalc()
    assert res["assiette_is_nette"] == 42_000.0

    dlg._apply_is_ff_rs()
    assert dlg._sp_rs_subies.value() == 2_000.0  # 10% * 10k + 20% * 5k

    dlg._save_data()
    dlg.close()
    dlg.deleteLater()

    # Rechargement depuis DB
    dlg2 = IrppIsAcomptesDialogQt(None, db, societe_id=soc_id, annee=2026)
    assert dlg2._sp_is_fonciers.value() == 10_000.0
    assert dlg2._sp_is_financiers.value() == 5_000.0
    assert dlg2._sp_is_dividendes.value() == 8_000.0
    assert dlg2._chk_is_ff_inclus.isChecked() is True
    assert dlg2._sp_rs_subies.value() == 2_000.0
    dlg2.close()
    dlg2.deleteLater()
