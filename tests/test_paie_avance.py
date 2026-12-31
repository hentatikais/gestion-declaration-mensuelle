# -*- coding: utf-8 -*-
"""Tests unitaires — Phase 3 Sage 100 Paie & RH Avancée (Tunisie) :
1. Avances & Prêts au personnel + remboursement mensuel automatique
2. Solde de Tout Compte (STC) + Attestations RH PDF (STC / Travail / Salaire)
3. Virement de masse Salaires (CSV bancaire RIB)
4. OD Comptable automatique de Paie (Journal PAIE SCE équilibré)
5. Suivi Contrats RH (CDI/CDD/SIVP/Karama) & Alertes échéances
"""
from __future__ import annotations

import os
from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import Base, DeclarationMensuelle, PaieMensuelle, Societe, Tiers
from paie_avance_engine import (
    calculer_retenue_avances_mois,
    calculer_solde_tout_compte,
    creer_avance_pret_salarie,
    creer_contrat_travail_rh,
    enregistrer_remboursement_mensuel_avances,
    generer_attestation_rh_pdf,
    generer_od_comptable_paie,
    generer_virement_masse_salaires,
    lister_alertes_contrats_rh,
)


@pytest.fixture()
def db_ctx():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    s = Session()
    soc: Any = Societe(raison_sociale="SARL PAIE TEST", identifiant_fiscal="2222222B/A/M/000")
    s.add(soc)
    s.flush()
    sal: Any = Tiers(
        societe_id=soc.id,
        salarie_societe_id=soc.id,
        type_tiers="SALARIE",
        is_salarie=True,
        nom="Ahmed Ben Ali",
        cin="09876543",
        matricule_cnss="12345678-90",
        poste_salarie="Ingénieur",
        date_entree=date(2023, 1, 1),
        salaire_base=2000.0,
        rib="08001000123456789012",
        banque_beneficiaire="BIAT",
    )
    s.add(sal)
    decl: Any = DeclarationMensuelle(societe_id=soc.id, mois=3, annee=2026)
    s.add(decl)
    s.flush()
    paie: Any = PaieMensuelle(
        declaration_id=decl.id,
        societe_id=soc.id,
        tiers_id=sal.id,
        mois=3,
        annee=2026,
        salarie_nom=sal.nom,
        cin=sal.cin,
        matricule_cnss=sal.matricule_cnss,
        salaire_base=2000.0,
        salaire_brut=2000.0,
        retenue_cnss=183.6,
        cnss_patronale=331.4,
        salaire_imposable=1816.4,
        rs_irpp=250.0,
        css_salarie=10.0,
        net_a_payer=1556.4,
        solde_conge_restant=10.0,
    )
    s.add(paie)
    s.commit()
    yield {"session": s, "soc": soc, "sal": sal, "paie": paie}
    s.close()


def test_avances_prets_et_remboursement(db_ctx):
    s, soc, sal = db_ctx["session"], db_ctx["soc"], db_ctx["sal"]
    av = creer_avance_pret_salarie(
        s, soc.id, sal.id, montant_total=600.0, nb_mensualites=3,
        type_avance="PRET", debut_retenue_mois="2026-03",
    )
    s.commit()
    assert av.mensualite == 200.0

    # Avant début retenue (02/2026) -> 0 DT
    r0 = calculer_retenue_avances_mois(s, soc.id, sal.id, 2026, 2)
    assert r0["total_retenue"] == 0.0

    # 3 mensualités : 03, 04, 05 -> solde à 0 et statut SOLDE
    for m in (3, 4, 5):
        ret = enregistrer_remboursement_mensuel_avances(s, soc.id, sal.id, 2026, m)
        assert ret == 200.0
    s.commit()
    s.refresh(av)
    assert av.reste_a_rembourser == 0.0
    assert av.statut == "SOLDE"


def test_stc_et_attestations_pdf(db_ctx, tmp_path):
    s, soc, sal = db_ctx["session"], db_ctx["soc"], db_ctx["sal"]
    creer_avance_pret_salarie(s, soc.id, sal.id, montant_total=300.0, nb_mensualites=1, debut_retenue_mois="2026-03")
    s.commit()

    stc = calculer_solde_tout_compte(s, soc.id, sal.id, date_sortie="2026-03-13", motif_depart="LICENCIEMENT")
    assert stc["jours_prorata"] == 13
    assert stc["salaire_prorata"] == 1000.0
    assert stc["indemnite_conges"] > 700.0
    assert stc["indemnite_depart"] > 0.0
    assert stc["solde_avances_prets"] == 300.0
    assert stc["net_a_payer_stc"] > 0.0

    for kind in ("STC", "TRAVAIL", "SALAIRE"):
        out = str(tmp_path / f"{kind.lower()}.pdf")
        generer_attestation_rh_pdf(s, soc.id, sal.id, kind, out, stc_data=stc)
        assert os.path.exists(out) and os.path.getsize(out) > 1000


def test_virement_masse_et_od_comptable_paie(db_ctx, tmp_path):
    s, soc = db_ctx["session"], db_ctx["soc"]
    csv_out = str(tmp_path / "virement_03_2026.csv")
    vir = generer_virement_masse_salaires(s, soc.id, 2026, 3, output_csv_path=csv_out)
    assert vir["nb_salaries"] == 1
    assert vir["total_net"] == 1556.4
    assert vir["sans_rib"] == []
    assert os.path.exists(csv_out)

    ec = generer_od_comptable_paie(s, soc.id, 2026, 3, auto_valider=True)
    s.commit()
    assert ec.journal_code == "PAIE"
    assert ec.statut == "VALIDE"
    tot_d = round(sum(float(l.debit or 0.0) for l in ec.lignes), 3)
    tot_c = round(sum(float(l.credit or 0.0) for l in ec.lignes), 3)
    assert abs(tot_d - tot_c) <= 0.005
    assert tot_d == round(2000.0 + 331.4, 3)


def test_contrats_rh_et_alertes(db_ctx):
    s, soc, sal = db_ctx["session"], db_ctx["soc"], db_ctx["sal"]
    today = date.today()
    creer_contrat_travail_rh(
        s, soc.id, sal.id, "CDD",
        date_debut=(today - timedelta(days=150)).isoformat(),
        date_fin=(today + timedelta(days=12)).isoformat(),
        date_fin_essai=(today + timedelta(days=5)).isoformat(),
        poste="Ingénieur", salaire_brut_contractuel=2000.0,
    )
    s.commit()
    alertes = lister_alertes_contrats_rh(s, soc.id, jours_horizon=30)
    assert len(alertes) == 2
    assert alertes[0]["type_alerte"] == "FIN_ESSAI"
    assert alertes[1]["type_alerte"] == "FIN_CONTRAT"
