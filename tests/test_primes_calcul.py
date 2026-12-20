"""Tests unitaires pour les formules tunisiennes de calcul des primes selon le pointage."""
from config_manager import (
    DEFAULT_PRIMES_CATALOGUE,
    calculer_prime_individuelle,
    calculer_primes_selon_pointage,
    infer_mode_calcul_prime,
)
from paie_dialog_qt import calculer_brut_depuis_pointage


def test_infer_mode_calcul_prime_defaults():
    assert infer_mode_calcul_prime("prime_lait", "Prime de Lait") == "JOURNALIER_TRAVAILLE"
    assert infer_mode_calcul_prime("prime_panier", "Prime de Panier / Repas") == "JOURNALIER_TRAVAILLE"
    assert infer_mode_calcul_prime("prime_transport", "Prime de Transport") == "JOURS_TRAVAILLES_SEULEMENT"
    assert infer_mode_calcul_prime("prime_presence", "Prime de Présence") == "JOURS_TRAVAILLES_SEULEMENT"
    assert infer_mode_calcul_prime("prime_rendement", "Prime de Rendement") == "PRORATA_PAYE"
    assert infer_mode_calcul_prime("prime_anciennete", "Prime d'Ancienneté") == "PRORATA_PAYE"
    assert infer_mode_calcul_prime("custom", "Prime de lait atelier") == "JOURNALIER_TRAVAILLE"
    assert infer_mode_calcul_prime("custom", "Prime forfaitaire", "FORFAIT_FIXE") == "FORFAIT_FIXE"


def test_calculer_prime_lait_et_panier_jours_travailles_seulement():
    # Base 26 j : 20 j travaillés, 2 j fériés, 3 j congés, 1 j absence payée (total payé = 26 j)
    # La prime de lait (1.500 DT/j) et le panier (3.000 DT/j) NE comptent QUE les 20 j travaillés.
    lait = calculer_prime_individuelle(
        1.500, "JOURNALIER_TRAVAILLE",
        jours_travailles=20, jours_feries=2, jours_conges=3, jours_absences_payees=1, base_jours=26,
    )
    panier = calculer_prime_individuelle(
        3.000, "JOURNALIER_TRAVAILLE",
        jours_travailles=20, jours_feries=2, jours_conges=3, jours_absences_payees=1, base_jours=26,
    )
    assert lait == 30.000
    assert panier == 60.000

    # Prime de transport mensuelle (52.000 DT) au prorata des jours travaillés seuls : 52 * 20 / 26 = 40.000 DT
    transport = calculer_prime_individuelle(
        52.000, "JOURS_TRAVAILLES_SEULEMENT",
        jours_travailles=20, jours_feries=2, jours_conges=3, jours_absences_payees=1, base_jours=26,
    )
    assert transport == 40.000

    # Prime de rendement (100.000 DT) sur jours payés (26/26) : 100.000 DT
    rendement = calculer_prime_individuelle(
        100.000, "PRORATA_PAYE",
        jours_travailles=20, jours_feries=2, jours_conges=3, jours_absences_payees=1, base_jours=26,
    )
    assert rendement == 100.000

    # Forfait mensuel fixe : plein si >= 1 jour payé, 0 sinon
    assert calculer_prime_individuelle(80.0, "FORFAIT_FIXE", jours_travailles=5, base_jours=26) == 80.0
    assert calculer_prime_individuelle(80.0, "FORFAIT_FIXE", jours_travailles=0, jours_feries=0, jours_conges=0) == 0.0


def test_calculer_brut_depuis_pointage_avec_primes_detaillees_et_retrocompat():
    primes_detail = [
        {"code": "prime_transport", "libelle": "Prime de Transport", "rubrique": "prime_transport", "montant": 52.0},
        {"code": "prime_lait", "libelle": "Prime de Lait (ration)", "rubrique": "autres_primes", "montant": 1.5},
        {"code": "prime_rendement", "libelle": "Prime de Rendement", "rubrique": "prime_rendement", "montant": 100.0},
    ]
    res = calculer_brut_depuis_pointage(
        salaire_base_ref=1300.0,
        primes_ref=153.5,
        jours_travailles=20.0,
        jours_feries=2.0,
        jours_conges=3.0,
        jours_absences_payees=1.0,
        base_jours=26.0,
        primes_detail=primes_detail,
    )
    # Salaire de base : 26/26 = 1300.000
    assert res["salaire_base_prorata"] == 1300.0
    # Primes : Transport 40.000 + Lait (20 * 1.5 = 30.000) + Rendement 100.000 = 170.000
    assert res["primes_prorata"] == 170.0
    assert res["salaire_brut"] == 1470.0
    assert res["primes_ventilation"]["prime_transport"] == 40.0
    assert res["primes_ventilation"]["autres_primes"] == 30.0
    assert res["primes_ventilation"]["prime_rendement"] == 100.0

    # Rétrocompatibilité sans primes_detail ni primes_rubriques
    res_legacy = calculer_brut_depuis_pointage(
        salaire_base_ref=1300.0,
        primes_ref=130.0,
        jours_travailles=13.0,
        jours_feries=0.0,
        jours_conges=0.0,
        base_jours=26.0,
    )
    assert res_legacy["salaire_base_prorata"] == 650.0
    assert res_legacy["primes_prorata"] == 65.0

    # Vérifier que DEFAULT_PRIMES_CATALOGUE contient bien prime_lait et prime_panier
    codes = {p["code"] for p in DEFAULT_PRIMES_CATALOGUE}
    assert {"prime_lait", "prime_panier", "prime_transport", "prime_presence"} <= codes
    calc_rub = calculer_primes_selon_pointage(
        primes_rubriques={"prime_transport": 52.0, "prime_rendement": 100.0},
        jours_travailles=20.0,
        jours_feries=2.0,
        jours_conges=4.0,
        base_jours=26.0,
        catalogue=DEFAULT_PRIMES_CATALOGUE,
    )
    assert calc_rub["prime_transport"] == 40.0
    assert calc_rub["prime_rendement"] == 100.0
    assert calc_rub["total"] == 140.0


def test_configuration_cnss_et_imposable_par_prime():
    """Vérifie le calcul des bases CNSS et IRPP selon la configuration individuelle de chaque prime."""
    primes_detail = [
        {
            "code": "prime_transport", "libelle": "Prime de Transport", "rubrique": "prime_transport",
            "mode_calcul": "JOURS_TRAVAILLES_SEULEMENT", "montant": 52.0,
            "soumis_cnss": True, "imposable": True,
        },
        {
            "code": "prime_lait", "libelle": "Prime de Lait (ration)", "rubrique": "autres_primes",
            "mode_calcul": "JOURNALIER_TRAVAILLE", "montant": 1.5,
            "soumis_cnss": False, "imposable": False,
        },
        {
            "code": "prime_panier", "libelle": "Prime de Panier", "rubrique": "autres_primes",
            "mode_calcul": "JOURNALIER_TRAVAILLE", "montant": 2.0,
            "soumis_cnss": False, "imposable": True,
        },
    ]
    res = calculer_primes_selon_pointage(
        primes_detail=primes_detail,
        jours_travailles=20.0,
        jours_feries=2.0,
        jours_conges=4.0,
        base_jours=26.0,
    )
    # Transport = 40.000 (CNSS + IRPP), Lait = 30.000 (Hors CNSS + Non imp.), Panier = 40.000 (Hors CNSS + IRPP)
    assert res["total"] == 110.0
    assert res["primes_cnss"] == 40.0
    assert res["primes_non_cnss"] == 70.0
    assert res["primes_imposables"] == 80.0
    assert res["primes_non_imposables"] == 30.0

