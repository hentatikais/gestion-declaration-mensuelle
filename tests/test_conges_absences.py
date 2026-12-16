# -*- coding: utf-8 -*-
"""Tests unitaires pour Congés Payés, Soldes automatiques & Absences Exceptionnelles Payées."""
from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import Base, Societe, Tiers, TypeTiers
from conges_absences_dialog_qt import (
    calculer_droit_conge_mensuel,
    calculer_solde_conges_salarie,
    enregistrer_conge_absence,
    get_synthese_conges_mois,
)
from paie_dialog_qt import (
    calculer_brut_depuis_pointage,
    calculer_pointage_salarie,
    verifier_eligibilite_et_prorata_entree,
)


@pytest.fixture()
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    s = Session()
    yield s
    s.close()


def test_calcul_solde_conges_et_absences_payees(session):
    soc: Any = Societe(raison_sociale="SARL Congés Test", identifiant_fiscal="4445556/A/M/000")
    session.add(soc)
    session.flush()

    # Salarié entré le 01/01/2026 avec 1.5 j/mois et 2 j de report antérieur
    sal: Any = Tiers(
        societe_id=soc.id,
        salarie_societe_id=soc.id,
        nom="AMINE BEN ALI",
        type_tiers=TypeTiers.SALARIE,
        date_entree=date(2026, 1, 1),
        droit_conge_mensuel=1.5,
        solde_conge_initial=2.0,
        salaire_base=1300.0,
    )
    session.add(sal)
    session.flush()

    # En mars 2026 : 2 mois antérieurs (janv + févr = 3.0 j) + 2.0 j report = 5.0 j antérieur
    # Acquis mars = 1.5 j
    # Congé annuel pris en mars = 4.0 j (déduit le solde)
    # Mariage en mars = 3.0 j (payée, NE déduit PAS le solde)
    # Circoncision en mars = 1.0 j (payée, NE déduit PAS le solde)
    enregistrer_conge_absence(session, sal, "CONGE_ANNUEL", date(2026, 3, 2), date(2026, 3, 5), 4.0, societe_id=soc.id)
    enregistrer_conge_absence(session, sal, "MARIAGE", date(2026, 3, 10), date(2026, 3, 12), 3.0, societe_id=soc.id)
    enregistrer_conge_absence(session, sal, "CIRCONCISION", date(2026, 3, 20), date(2026, 3, 20), 1.0, societe_id=soc.id)

    syn = get_synthese_conges_mois(session, sal.id, 2026, 3)
    assert syn["jours_conges"] == 4.0
    assert syn["jours_absences_payees"] == 4.0  # 3 j mariage + 1 j circoncision
    assert syn["jours_absences_non_payees"] == 0.0
    assert len(syn["details_absences_payees"]) == 2

    sol = calculer_solde_conges_salarie(session, sal, 2026, 3)
    assert sol["solde_anterieur"] == 5.0        # 2.0 initial + 2 * 1.5
    assert sol["acquis_mois"] == 1.5
    assert sol["pris_mois"] == 4.0
    assert sol["absences_payees_mois"] == 4.0
    assert sol["solde_restant"] == 2.5          # 5.0 + 1.5 - 4.0 (mariage + circoncision non déduits !)

    # En avril 2026 : solde antérieur = 2.5, acquis = 1.5, pris = 0 -> restant = 4.0
    sol_avr = calculer_solde_conges_salarie(session, sal, 2026, 4)
    assert sol_avr["solde_anterieur"] == 2.5
    assert sol_avr["acquis_mois"] == 1.5
    assert sol_avr["solde_restant"] == 4.0


def test_majoration_anciennete_et_ventilation_paie(session):
    soc: Any = Societe(raison_sociale="SARL Anciennete Conges", identifiant_fiscal="5556667/A/M/000")
    session.add(soc)
    session.flush()

    # 6 ans d'ancienneté (1 tranche de 5 ans -> +1 j/an = +0.08 j/mois)
    sal: Any = Tiers(
        societe_id=soc.id,
        salarie_societe_id=soc.id,
        nom="SALARIE ANCIEN",
        type_tiers=TypeTiers.SALARIE,
        date_entree=date(2020, 1, 1),
        droit_conge_mensuel=1.5,
        salaire_base=1300.0,
    )
    session.add(sal)
    session.flush()

    dm = calculer_droit_conge_mensuel(sal, 2026, 1)
    assert dm == 1.58  # 1.5 + 1/12

    # Ventilation financière sur base 26 jours : 18 j travaillés + 4 j congés + 4 j absences payées = 26 j -> 1300 DT
    pt = calculer_brut_depuis_pointage(
        salaire_base_ref=1300.0,
        primes_ref=130.0,
        jours_travailles=18.0,
        jours_feries=0.0,
        jours_conges=4.0,
        jours_absences_payees=4.0,
        base_jours=26.0,
    )
    assert pt["salaire_base_prorata"] == 1300.0
    assert pt["montant_conges"] == 200.0          # 1300 * 4/26
    assert pt["montant_absences_payees"] == 200.0 # 1300 * 4/26
    assert pt["salaire_base_travaille"] == 900.0  # 1300 * 18/26
    assert pt["salaire_brut"] == 1430.0


def test_sortie_en_cours_de_mois_avec_feries_conges_et_absences(session):
    from config_manager import calculer_calendrier_mois

    soc: Any = Societe(raison_sociale="SARL Sortie Prorata", identifiant_fiscal="7778889/A/M/000")
    session.add(soc)
    session.flush()

    # Mars 2026 : 31 jours, 5 dimanches (1, 8, 15, 22, 29) -> 26 ouvrables.
    # Férié 20/03/2026 (vendredi, hors repos).
    cal_ouvr = calculer_calendrier_mois(2026, 3, {
        "mode": "ouvrables",
        "repos_hebdo": [6],
        "jours_feries": [{"date": "03-20", "libelle": "Indépendance"}],
    })
    assert cal_ouvr["base_jours"] == 26.0
    assert cal_ouvr["jours_feries_payes"] == 1

    # 1. Salarié sorti le 15/03/2026 (avant le 20/03) :
    #    1..15 mars = 12 jours ouvrables (dimanches 1, 8, 15 exclus), 0 férié !
    sal_sorti_15: Any = Tiers(
        societe_id=soc.id,
        salarie_societe_id=soc.id,
        nom="SORTI 15 MARS",
        type_tiers=TypeTiers.SALARIE,
        date_entree=date(2024, 1, 1),
        date_sortie=date(2026, 3, 15),
        salarie_actif=False,
        salaire_base=1300.0,
    )
    el, jt, jf = verifier_eligibilite_et_prorata_entree(
        sal_sorti_15, 2026, 3,
        jours_travailles_defaut=cal_ouvr["jours_travailles_defaut"],
        jours_feries_defaut=cal_ouvr["jours_feries_payes"],
        cal_info=cal_ouvr,
    )
    assert el is True
    assert jf == 0.0   # le 20/03 est après le 15/03 -> non compté !
    assert jt == 12.0  # 12 jours ouvrables exacts entre 01/03 et 15/03

    # Avec 2 j de congé annuel, 1 j d'absence payée (circoncision) et 1 j d'absence non payée :
    pt = calculer_pointage_salarie(
        sal_sorti_15, 2026, 3,
        base_jours_mois=26.0,
        cal_info=cal_ouvr,
        jours_conges=2.0,
        jours_absences_payees=1.0,
        jours_absences_non_payees=1.0,
    )
    assert pt["capacite_presence"] == 12.0
    assert pt["jours_feries"] == 0.0
    assert pt["jours_travailles"] == 8.0  # 12 - 0 - 2 - 1 - 1

    # Ventilation financière : 8 trav + 2 congés + 1 abs.payée = 11/26 * 1300 = 550.000 DT
    rem = calculer_brut_depuis_pointage(
        salaire_base_ref=1300.0,
        jours_travailles=pt["jours_travailles"],
        jours_feries=pt["jours_feries"],
        jours_conges=2.0,
        jours_absences_payees=1.0,
        base_jours=26.0,
    )
    assert rem["salaire_base_prorata"] == 550.0
    assert rem["montant_conges"] == 100.0
    assert rem["montant_absences_payees"] == 50.0
    assert rem["salaire_base_travaille"] == 400.0

    # 2. Salarié sorti le 21/03/2026 (APRÈS le 20/03) :
    #    1..21 mars = 18 ouvrables (dimanches 1, 8, 15 exclus) dont 1 férié (20/03) -> 17 j trav + 1 j férié
    sal_sorti_21: Any = Tiers(
        societe_id=soc.id,
        salarie_societe_id=soc.id,
        nom="SORTI 21 MARS",
        type_tiers=TypeTiers.SALARIE,
        date_entree=date(2024, 1, 1),
        date_sortie=date(2026, 3, 21),
        salarie_actif=False,
        salaire_base=1300.0,
    )
    pt21 = calculer_pointage_salarie(
        sal_sorti_21, 2026, 3,
        base_jours_mois=26.0,
        cal_info=cal_ouvr,
        jours_conges=1.0,
    )
    assert pt21["capacite_presence"] == 18.0
    assert pt21["jours_feries"] == 1.0
    assert pt21["jours_travailles"] == 16.0  # 18 - 1 férié - 1 congé

    # 3. En avril 2026, le salarié sorti le 15/03 n'est plus éligible (même si salarie_actif est resté True)
    sal_sorti_15.salarie_actif = True
    pt_avr = calculer_pointage_salarie(sal_sorti_15, 2026, 4, base_jours_mois=26.0, cal_info=cal_ouvr)
    assert pt_avr["eligible"] is False

