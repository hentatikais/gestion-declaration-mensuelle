# -*- coding: utf-8 -*-
"""Tests unitaires : Grilles de salaires, catégories, échelons, augmentations salariales et primes."""
from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import (
    AugmentationSalariale,
    Base,
    GrilleSalaire,
    GrilleSalaireLigne,
    Societe,
    Tiers,
    TypeTiers,
)


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    s = Session()
    try:
        yield s
    finally:
        s.close()
        engine.dispose()
from grilles_salaires_dialog_qt import (
    appliquer_augmentation_salarie,
    avancer_echelon_salarie,
    calculer_nouvelle_valeur,
    exporter_historique_augmentations_pdf,
    revaloriser_grille,
    simuler_augmentation_salarie,
)


def test_calculer_nouvelle_valeur():
    assert calculer_nouvelle_valeur(1000.0, "POURCENTAGE", 5.0) == 1050.0
    assert calculer_nouvelle_valeur(1000.0, "MONTANT_FIXE", 75.5) == 1075.5
    assert calculer_nouvelle_valeur(1000.0, "VALEUR_CIBLE", 1200.0) == 1200.0


def test_grille_revalorisation_et_avancement_echelon(session):
    soc: Any = Societe(raison_sociale="SARL Grilles Test", identifiant_fiscal="1234567/A/M/000")
    session.add(soc)
    session.flush()

    grille: Any = GrilleSalaire(societe_id=soc.id, nom="Grille Commerce 2026", regime_horaire="48h")
    session.add(grille)
    session.flush()

    l1 = GrilleSalaireLigne(grille_id=grille.id, categorie="Cat. 1", echelon="Éch. 1", salaire_base=600.0, prime_transport=50.0, prime_presence=20.0)
    l2 = GrilleSalaireLigne(grille_id=grille.id, categorie="Cat. 1", echelon="Éch. 2", salaire_base=650.0, prime_transport=50.0, prime_presence=20.0)
    session.add_all([l1, l2])
    session.flush()

    # Revaloriser la grille (+10 % sur le salaire de base)
    n = revaloriser_grille(session, grille.id, "SALAIRE_BASE", "POURCENTAGE", 10.0)
    assert n == 2
    assert l1.salaire_base == 660.0
    assert l2.salaire_base == 715.0

    # Salarié rattaché à Cat. 1 / Éch. 1
    sal = Tiers(
        societe_id=soc.id,
        salarie_societe_id=soc.id,
        nom="BEN ALI MOHAMED",
        type_tiers=TypeTiers.SALARIE,
        grille_salaire_id=grille.id,
        categorie_salarie="Cat. 1",
        echelon_salarie="Éch. 1",
        salaire_base=660.0,
        prime_transport=50.0,
        prime_presence=20.0,
    )
    session.add(sal)
    session.flush()

    # Avancement d'échelon (+1 -> Éch. 2)
    hist = avancer_echelon_salarie(session, sal, [l1, l2], date(2026, 7, 1), motif="Avancement annuel", societe_id=soc.id)
    assert hist is not None
    assert sal.echelon_salarie == "Éch. 2"
    assert sal.salaire_base == 715.0
    assert hist.type_augmentation == "AVANCEMENT_ECHELON"
    assert hist.ancien_echelon == "Éch. 1"
    assert hist.nouvel_echelon == "Éch. 2"
    assert hist.montant_ecart == 55.0


def test_augmentations_salaire_et_primes_et_pdf(session, tmp_path):
    soc: Any = Societe(raison_sociale="STE TEST PAIE — شركة اختبار", identifiant_fiscal="7654321/B/M/000")
    session.add(soc)
    session.flush()

    sal = Tiers(
        societe_id=soc.id,
        salarie_societe_id=soc.id,
        nom="TRABELSI AMINE",
        type_tiers=TypeTiers.SALARIE,
        categorie_salarie="Cat. 3",
        echelon_salarie="Éch. 2",
        salaire_base=1000.0,
        prime_transport=60.0,
        prime_presence=25.0,
        prime_rendement=100.0,
    )
    session.add(sal)
    session.flush()

    # 1. Simulation + application augmentation salaire de base (+5 %)
    sim = simuler_augmentation_salarie(sal, "SALAIRE_BASE", "POURCENTAGE", 5.0)
    assert sim["nouveau_base"] == 1050.0
    assert sim["ecart_brut"] == 50.0

    h1 = appliquer_augmentation_salarie(session, sal, "SALAIRE_BASE", "POURCENTAGE", 5.0, date(2026, 1, 1), motif="Augmentation 2026", societe_id=soc.id)
    assert h1 is not None and sal.salaire_base == 1050.0

    # 2. Augmentation prime de transport (+20 DT)
    h2 = appliquer_augmentation_salarie(session, sal, "prime_transport", "MONTANT_FIXE", 20.0, date(2026, 3, 1), motif="Revalorisation transport", societe_id=soc.id)
    assert h2 is not None and sal.prime_transport == 80.0
    assert h2.type_augmentation == "PRIMES" and h2.prime_cible == "prime_transport"

    # 3. Export PDF de l'historique (avec support arabe)
    rows = session.query(AugmentationSalariale).filter_by(tiers_id=sal.id).all()
    assert len(rows) == 2
    pdf_out = tmp_path / "hist_aug.pdf"
    exporter_historique_augmentations_pdf(str(pdf_out), soc.raison_sociale, rows)
    assert pdf_out.exists() and pdf_out.stat().st_size > 1000
    assert pdf_out.read_bytes().startswith(b"%PDF-")


def test_revalorisations_datees_grille_et_bareme_primes_commun(session):
    import json
    from models import BaremePrimes, GrilleSalaireVersion
    from grilles_salaires_dialog_qt import (
        appliquer_bareme_primes_salaries,
        creer_bareme_primes,
        creer_version_grille,
        enregistrer_valeurs_version_grille,
    )

    soc: Any = Societe(raison_sociale="SARL Convention 2026", identifiant_fiscal="1112223/A/M/000")
    session.add(soc)
    session.flush()

    grille: Any = GrilleSalaire(societe_id=soc.id, nom="Grille Restauration", date_effet=date(2025, 1, 1))
    session.add(grille)
    session.flush()
    session.add_all([
        GrilleSalaireLigne(grille_id=grille.id, categorie="Cat. 1", echelon="Éch. 1", salaire_base=600.0),
        GrilleSalaireLigne(grille_id=grille.id, categorie="Cat. 2", echelon="Éch. 1", salaire_base=800.0),
    ])
    session.flush()

    # 1. Plusieurs revalorisations datées : +5% au 01/01/2026 puis ressaisie manuelle au 01/07/2026
    v1: Any = creer_version_grille(session, grille.id, date(2026, 1, 1), "POURCENTAGE", valeur=5.0, motif="Avenant Jan 2026")
    vals_v1 = json.loads(v1.valeurs_json)
    assert vals_v1[0]["salaire_base"] == 630.0
    assert vals_v1[1]["salaire_base"] == 840.0

    v2: Any = creer_version_grille(session, grille.id, date(2026, 7, 1), "MANUEL", motif="Ressaisie Juil 2026", source_version_id=v1.id)
    enregistrer_valeurs_version_grille(session, v2.id, [
        {"categorie": "Cat. 1", "echelon": "Éch. 1", "salaire_base": 650.0},
        {"categorie": "Cat. 2", "echelon": "Éch. 1", "salaire_base": 900.0},
    ])
    assert session.query(GrilleSalaireVersion).filter_by(grille_id=grille.id).count() == 3  # initiale + v1 + v2

    # 2. Barème des primes commun à toutes les catégories, daté, puis augmenté en %
    bp1 = creer_bareme_primes(
        session, soc.id, date(2025, 1, 1), "MANUEL",
        primes_manuelles={"prime_transport": 80.0, "prime_presence": 20.0, "prime_rendement": 0.0, "prime_anciennete": 0.0, "autres_primes": 40.0},
        motif="Primes 2025",
    )
    assert bp1.total_primes == 140.0

    bp2 = creer_bareme_primes(session, soc.id, date(2026, 1, 1), "POURCENTAGE", valeur=10.0, motif="Primes +10% 2026")
    assert bp2.prime_transport == 88.0
    assert bp2.prime_presence == 22.0
    assert bp2.autres_primes == 44.0
    assert session.query(BaremePrimes).filter_by(societe_id=soc.id).count() == 2

    # Application du barème commun à 2 salariés de catégories différentes
    s1 = Tiers(societe_id=soc.id, salarie_societe_id=soc.id, nom="SAL 1", type_tiers=TypeTiers.SALARIE, categorie_salarie="Cat. 1", salaire_base=650.0)
    s2 = Tiers(societe_id=soc.id, salarie_societe_id=soc.id, nom="SAL 2", type_tiers=TypeTiers.SALARIE, categorie_salarie="Cat. 2", salaire_base=900.0)
    session.add_all([s1, s2])
    session.flush()

    n_upd = appliquer_bareme_primes_salaries(session, bp2, [s1, s2], societe_id=soc.id)
    assert n_upd == 2
    assert s1.prime_transport == 88.0 and s2.prime_transport == 88.0
    assert s1.total_primes == s2.total_primes == 154.0


def test_passage_echelon_par_anciennete(session):
    from grilles_salaires_dialog_qt import calculer_anciennete_echelon

    soc: Any = Societe(raison_sociale="SARL Anciennete", identifiant_fiscal="2223334/A/M/000")
    session.add(soc)
    session.flush()

    grille: Any = GrilleSalaire(societe_id=soc.id, nom="Grille Ancienneté", duree_avancement_mois=24)
    session.add(grille)
    session.flush()
    l1 = GrilleSalaireLigne(grille_id=grille.id, categorie="Cat. 1", echelon="Éch. 1", duree_mois_echelon=12, salaire_base=600.0)
    l2 = GrilleSalaireLigne(grille_id=grille.id, categorie="Cat. 1", echelon="Éch. 2", duree_mois_echelon=None, salaire_base=650.0)
    l3 = GrilleSalaireLigne(grille_id=grille.id, categorie="Cat. 1", echelon="Éch. 3", duree_mois_echelon=None, salaire_base=700.0)
    session.add_all([l1, l2, l3])
    session.flush()

    # Salarié entré à Éch. 1 le 01/01/2025 -> durée spécifique 12 mois -> éligible le 01/01/2026
    sal: Any = Tiers(
        societe_id=soc.id,
        salarie_societe_id=soc.id,
        nom="BEN SALEM",
        type_tiers=TypeTiers.SALARIE,
        grille_salaire_id=grille.id,
        categorie_salarie="Cat. 1",
        echelon_salarie="Éch. 1",
        date_dernier_echelon=date(2025, 1, 1),
        salaire_base=600.0,
    )
    session.add(sal)
    session.flush()

    info_avant = calculer_anciennete_echelon(sal, grille, [l1, l2, l3], ref_date=date(2025, 11, 1))
    assert info_avant["duree_requise_mois"] == 12
    assert info_avant["anciennete_mois"] == 10
    assert info_avant["est_eligible"] is False
    assert info_avant["date_prochain"] == date(2026, 1, 1)

    info_elig = calculer_anciennete_echelon(sal, grille, [l1, l2, l3], ref_date=date(2026, 2, 1))
    assert info_elig["est_eligible"] is True
    assert info_elig["prochain_echelon"] == "Éch. 2"

    # Passage à Éch. 2 au 01/01/2026 -> date_dernier_echelon passe au 01/01/2026, prochain avancement = 24 mois (défaut grille) = 01/01/2028
    h = avancer_echelon_salarie(session, sal, [l1, l2, l3], date(2026, 1, 1), societe_id=soc.id)
    assert h is not None
    assert sal.echelon_salarie == "Éch. 2"
    assert sal.date_dernier_echelon == date(2026, 1, 1)
    assert sal.salaire_base == 650.0

    info_next = calculer_anciennete_echelon(sal, grille, [l1, l2, l3], ref_date=date(2026, 12, 1))
    assert info_next["duree_requise_mois"] == 24
    assert info_next["date_prochain"] == date(2028, 1, 1)
    assert info_next["est_eligible"] is False


def test_regimes_primes_cnss_et_imposable(session):
    from grilles_salaires_dialog_qt import (
        calculer_bases_primes,
        creer_bareme_primes,
        get_active_regimes_primes,
    )
    from paie_dialog_qt import calculer_ligne_paie

    soc: Any = Societe(raison_sociale="SARL Regimes Primes", identifiant_fiscal="3334445/A/M/000")
    session.add(soc)
    session.flush()

    regimes_in = {
        "prime_transport": {"soumis_cnss": False, "imposable": False},  # exonérée CNSS et IRPP
        "prime_presence": {"soumis_cnss": True, "imposable": True},     # soumise CNSS et IRPP
        "prime_rendement": {"soumis_cnss": False, "imposable": True},   # hors CNSS, mais imposable
        "prime_anciennete": {"soumis_cnss": True, "imposable": True},
        "autres_primes": {"soumis_cnss": True, "imposable": False},     # soumise CNSS, non imposable
    }
    primes_in = {
        "prime_transport": 100.0,
        "prime_presence": 50.0,
        "prime_rendement": 80.0,
        "prime_anciennete": 0.0,
        "autres_primes": 20.0,
    }
    bp = creer_bareme_primes(
        session, soc.id, date(2026, 1, 1), "MANUEL",
        primes_manuelles=primes_in,
        regimes=regimes_in,
        motif="Primes avec régimes mixtes",
    )
    assert bp.total_primes == 250.0

    reg_loaded = get_active_regimes_primes(session, soc.id, date(2026, 6, 1))
    assert reg_loaded["prime_transport"] == {"soumis_cnss": False, "imposable": False}
    assert reg_loaded["prime_rendement"] == {"soumis_cnss": False, "imposable": True}
    assert reg_loaded["autres_primes"] == {"soumis_cnss": True, "imposable": False}

    bases = calculer_bases_primes(primes_in, reg_loaded)
    assert bases["total_primes"] == 250.0
    assert bases["primes_cnss"] == 70.0           # 50 + 20
    assert bases["primes_non_cnss"] == 180.0      # 100 + 80
    assert bases["primes_imposables"] == 130.0    # 50 + 80
    assert bases["primes_non_imposables"] == 120.0  # 100 + 20

    # Salaire de base 1000 DT + 250 DT primes = 1250 DT brut
    # Base CNSS = 1250 - 180 = 1070 DT
    # CNSS sal (9.68%) = round(1070 * 0.0968, 3) = 103.576
    # CNSS pat (17.07%) = round(1070 * 0.1707, 3) = 182.649
    # Salaire imposable = 1250 - 120 - 103.576 = 1026.424
    # Net à payer = 1250 - 103.576 - rs_irpp - css_salarie (les primes exonérées restent dans le net !)
    res = calculer_ligne_paie(
        salaire_brut=1250.0,
        taux_cnss_pct=9.68,
        taux_cnss_patronale_pct=17.07,
        primes_non_cnss=bases["primes_non_cnss"],
        primes_non_imposables=bases["primes_non_imposables"],
    )
    assert res["retenue_cnss"] == 103.576
    assert res["cnss_patronale"] == 182.649
    assert res["salaire_imposable"] == 1026.424
    assert res["net_a_payer"] == round(1250.0 - res["retenue_cnss"] - res["rs_irpp"] - res["css_salarie"], 3)


def test_resolution_grille_et_primes_selon_date_effet(session):
    from grilles_salaires_dialog_qt import (
        creer_bareme_primes,
        creer_version_grille,
        resoudre_remuneration_a_date,
    )

    grille: Any = GrilleSalaire(societe_id=None, nom="Grille Trans-Dossier Datée", date_effet=date(2026, 1, 1))
    session.add(grille)
    session.flush()
    session.add(GrilleSalaireLigne(grille_id=grille.id, categorie="Cat. 1", echelon="Éch. 1", salaire_base=700.0))
    session.flush()

    # Revalorisation +10 % à effet du 01/07/2026 (700 -> 770 DT)
    creer_version_grille(session, grille.id, date(2026, 7, 1), "POURCENTAGE", valeur=10.0, motif="Reval Juillet 2026")

    # Dossier lié à la grille partagée
    soc: Any = Societe(
        raison_sociale="SARL Date Effet",
        identifiant_fiscal="6667778/A/M/000",
        grille_salaire_id=grille.id,
    )
    session.add(soc)
    session.flush()

    # Deux barèmes de primes datés : 01/01/2026 (80 DT) et 01/07/2026 (100 DT)
    creer_bareme_primes(
        session, soc.id, date(2026, 1, 1), "MANUEL",
        primes_manuelles={"prime_transport": 80.0, "prime_presence": 20.0},
        motif="Primes Jan 2026",
    )
    creer_bareme_primes(
        session, soc.id, date(2026, 7, 1), "MANUEL",
        primes_manuelles={"prime_transport": 100.0, "prime_presence": 25.0},
        motif="Primes Juil 2026",
    )

    sal: Any = Tiers(
        societe_id=soc.id,
        salarie_societe_id=soc.id,
        nom="NADIA BEN SALEM",
        type_tiers=TypeTiers.SALARIE,
        categorie_salarie="Cat. 1",
        echelon_salarie="Éch. 1",
        salaire_base=700.0,
    )
    session.add(sal)
    session.flush()

    # Paie Juin 2026 -> version du 01/01/2026 (700 DT + 100 DT primes)
    rem_juin = resoudre_remuneration_a_date(session, sal, 2026, 6, societe_id=soc.id)
    assert rem_juin["salaire_base"] == 700.0
    assert rem_juin["prime_transport"] == 80.0
    assert rem_juin["prime_presence"] == 20.0
    assert rem_juin["primes_total"] == 100.0

    # Paie Juillet 2026 -> revalorisation du 01/07/2026 appliquée automatiquement (770 DT + 125 DT primes)
    rem_juil = resoudre_remuneration_a_date(session, sal, 2026, 7, societe_id=soc.id)
    assert rem_juil["salaire_base"] == 770.0
    assert rem_juil["prime_transport"] == 100.0
    assert rem_juil["prime_presence"] == 25.0
    assert rem_juil["primes_total"] == 125.0


def test_primes_liees_convention_independantes_augmentations_grille(session):
    """Convention Cafés & Restaurants : la grille augmente de +5% en 2027 et +5% en 2028
    alors que les primes liées à cette convention restent fixes (et isolées d'une autre convention)."""
    from grilles_salaires_dialog_qt import (
        creer_bareme_primes,
        creer_version_grille,
        ensure_initial_grille_version,
        resoudre_remuneration_a_date,
    )

    # 1. Convention Cafés & Restaurants (grille +5% sur 2026 -> 2027 -> 2028, primes fixes)
    g_cafe: Any = GrilleSalaire(
        societe_id=None,
        nom="Grille Cafés & Restaurants",
        convention="Convention Collective Cafés, Bars & Restaurants",
        regime_horaire="48h",
        date_effet=date(2026, 1, 1),
    )
    session.add(g_cafe)
    session.flush()
    session.add(GrilleSalaireLigne(grille_id=g_cafe.id, categorie="Cat. 1", echelon="Éch. 1", salaire_base=600.0))
    session.flush()
    ensure_initial_grille_version(session, int(g_cafe.id))
    creer_version_grille(session, int(g_cafe.id), date(2027, 1, 1), "POURCENTAGE", valeur=5.0, motif="Augmentation +5% 2027")
    creer_version_grille(session, int(g_cafe.id), date(2028, 1, 1), "POURCENTAGE", valeur=5.0, motif="Augmentation +5% 2028")

    # Primes fixes liées à la convention Cafés & Restaurants (une seule version 2026)
    bp_cafe = creer_bareme_primes(
        session,
        societe_id=None,
        date_effet=date(2026, 1, 1),
        mode_augmentation="MANUEL",
        primes_manuelles={"prime_transport": 50.0, "prime_presence": 15.0},
        motif="Primes fixes Convention Cafés & Restaurants",
        grille_salaire_id=int(g_cafe.id),
    )
    assert bp_cafe.grille_salaire_id == g_cafe.id
    assert bp_cafe.convention == "Convention Collective Cafés, Bars & Restaurants"

    # 2. Seconde convention (Commerce) avec d'autres primes -> ne doit pas interférer
    g_comm: Any = GrilleSalaire(
        societe_id=None,
        nom="Grille Commerce",
        convention="Convention Collective Commerce de Gros & Détail",
        regime_horaire="48h",
        date_effet=date(2026, 1, 1),
    )
    session.add(g_comm)
    session.flush()
    session.add(GrilleSalaireLigne(grille_id=g_comm.id, categorie="Cat. 1", echelon="Éch. 1", salaire_base=800.0))
    session.flush()
    ensure_initial_grille_version(session, int(g_comm.id))
    creer_bareme_primes(
        session,
        societe_id=None,
        date_effet=date(2026, 1, 1),
        mode_augmentation="MANUEL",
        primes_manuelles={"prime_transport": 120.0, "prime_presence": 40.0},
        motif="Primes Commerce",
        grille_salaire_id=int(g_comm.id),
    )

    # Deux dossiers distincts utilisant chacun sa convention
    soc_resto: Any = Societe(raison_sociale="STE RESTO", identifiant_fiscal="1111111A", grille_salaire_id=g_cafe.id)
    soc_comm: Any = Societe(raison_sociale="STE COMMERCE", identifiant_fiscal="2222222B", grille_salaire_id=g_comm.id)
    session.add_all([soc_resto, soc_comm])
    session.flush()

    sal_resto: Any = Tiers(
        societe_id=soc_resto.id,
        salarie_societe_id=soc_resto.id,
        nom="SALARIE RESTO",
        type_tiers=TypeTiers.SALARIE,
        categorie_salarie="Cat. 1",
        echelon_salarie="Éch. 1",
        salaire_base=600.0,
    )
    sal_comm: Any = Tiers(
        societe_id=soc_comm.id,
        salarie_societe_id=soc_comm.id,
        nom="SALARIE COMMERCE",
        type_tiers=TypeTiers.SALARIE,
        categorie_salarie="Cat. 1",
        echelon_salarie="Éch. 1",
        salaire_base=800.0,
    )
    session.add_all([sal_resto, sal_comm])
    session.flush()

    # 2026 : 600.000 DT base + primes fixes 65.000 DT
    r2026 = resoudre_remuneration_a_date(session, sal_resto, 2026, 6, societe_id=soc_resto.id)
    assert r2026["salaire_base"] == 600.0
    assert r2026["prime_transport"] == 50.0
    assert r2026["prime_presence"] == 15.0
    assert r2026["primes_total"] == 65.0

    # 2027 : grille +5% -> 630.000 DT base, primes TOUJOURS fixes à 65.000 DT
    r2027 = resoudre_remuneration_a_date(session, sal_resto, 2027, 6, societe_id=soc_resto.id)
    assert r2027["salaire_base"] == 630.0
    assert r2027["prime_transport"] == 50.0
    assert r2027["prime_presence"] == 15.0
    assert r2027["primes_total"] == 65.0

    # 2028 : grille +5% -> 661.500 DT base, primes TOUJOURS fixes à 65.000 DT
    r2028 = resoudre_remuneration_a_date(session, sal_resto, 2028, 6, societe_id=soc_resto.id)
    assert r2028["salaire_base"] == 661.5
    assert r2028["prime_transport"] == 50.0
    assert r2028["prime_presence"] == 15.0
    assert r2028["primes_total"] == 65.0

    # Le salarié du dossier Commerce reçoit uniquement les primes de sa propre convention (160 DT)
    r_comm = resoudre_remuneration_a_date(session, sal_comm, 2027, 6, societe_id=soc_comm.id)
    assert r_comm["salaire_base"] == 800.0
    assert r_comm["prime_transport"] == 120.0
    assert r_comm["prime_presence"] == 40.0
    assert r_comm["primes_total"] == 160.0



