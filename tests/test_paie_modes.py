# -*- coding: utf-8 -*-
"""Tests unitaires pour les modes de rémunération Paie : MENSUEL, JOURNALIER et HORAIRE."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import Base, DeclarationMensuelle, PaieMensuelle, Societe, Tiers, TypeTiers
from paie_dialog_qt import calculer_brut_depuis_pointage


def test_paie_mode_mensuel_inchange():
    res = calculer_brut_depuis_pointage(
        salaire_base_ref=1300.0,
        primes_ref=130.0,
        jours_travailles=24.0,
        jours_feries=1.0,
        jours_conges=1.0,
        base_jours=26.0,
        regime_horaire="48h",
        mode_remuneration="MENSUEL",
    )
    assert res["mode_remuneration"] == "MENSUEL"
    assert res["salaire_base_prorata"] == 1300.0
    assert res["montant_conges"] == 50.0
    assert res["primes_prorata"] == 130.0
    assert res["salaire_brut"] == 1430.0


def test_paie_mode_journalier():
    # Taux journalier = 40.000 D/j ; 20 j trav. + 1 j férié + 2 j congés = 23 j payés
    # Base = 40 * 23 = 920.000 D ; Congés = 40 * 2 = 80.000 D
    # Heures sup (48h -> +75%) : équivalent mensuel = 40 * 26 = 1040 D -> taux horaire = 1040 / 208 = 5.000 D/h
    # 4 h sup * 5.000 * 1.75 = 35.000 D
    res = calculer_brut_depuis_pointage(
        salaire_base_ref=40.0,
        primes_ref=0.0,
        jours_travailles=20.0,
        jours_feries=1.0,
        jours_conges=2.0,
        heures_sup=4.0,
        base_jours=26.0,
        regime_horaire="48h",
        mode_remuneration="JOURNALIER",
    )
    assert res["mode_remuneration"] == "JOURNALIER"
    assert res["salaire_base_prorata"] == 920.0
    assert res["montant_conges"] == 80.0
    assert res["taux_horaire"] == 5.0
    assert res["montant_heures_sup"] == 35.0
    assert res["salaire_brut"] == 955.0


def test_paie_mode_horaire_avec_heures_explicites():
    # Taux horaire = 5.000 D/h (régime 48h : 208h/26j = 8h/j)
    # 160 h travaillées + 1 j congé (8 h) = 168 h payées -> Base = 168 * 5 = 840.000 D, Congés = 8 * 5 = 40.000 D
    # 2 h sup (+75%) = 2 * 5 * 1.75 = 17.500 D -> Brut = 857.500 D
    res = calculer_brut_depuis_pointage(
        salaire_base_ref=5.0,
        primes_ref=0.0,
        jours_travailles=20.0,
        jours_conges=1.0,
        heures_sup=2.0,
        base_jours=26.0,
        regime_horaire="48h",
        mode_remuneration="HORAIRE",
        heures_travaillees=160.0,
    )
    assert res["mode_remuneration"] == "HORAIRE"
    assert res["heures_travaillees"] == 160.0
    assert res["heures_payees"] == 168.0
    assert res["salaire_base_prorata"] == 840.0
    assert res["montant_conges"] == 40.0
    assert res["taux_horaire"] == 5.0
    assert res["montant_heures_sup"] == 17.5
    assert res["salaire_brut"] == 857.5


def test_paie_mode_persistance_orm():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as s:
        soc = Societe(raison_sociale="ATELIER BOIS", identifiant_fiscal="1234567A", activite="Industrie")
        s.add(soc)
        s.flush()
        sal = Tiers(
            societe_id=soc.id,
            salarie_societe_id=soc.id,
            nom="OUVRIER HORAIRE",
            type_tiers=TypeTiers.SALARIE,
            mode_remuneration="HORAIRE",
            salaire_base=5.5,
        )
        s.add(sal)
        s.flush()
        decl = DeclarationMensuelle(societe_id=soc.id, mois=12, annee=2026)
        s.add(decl)
        s.flush()
        pm = PaieMensuelle(
            declaration_id=decl.id,
            societe_id=soc.id,
            tiers_id=sal.id,
            mois=12,
            annee=2026,
            salarie_nom=sal.nom,
            mode_remuneration="HORAIRE",
            taux_unitaire=5.5,
            heures_travaillees=184.0,
            salaire_base=1012.0,
            salaire_brut=1012.0,
        )
        s.add(pm)
        s.commit()

        sal_db = s.query(Tiers).filter_by(id=sal.id).first()
        pm_db = s.query(PaieMensuelle).filter_by(id=pm.id).first()
        assert sal_db is not None and sal_db.mode_remuneration == "HORAIRE"
        assert pm_db is not None and pm_db.mode_remuneration == "HORAIRE"
        assert pm_db.taux_unitaire == 5.5
        assert pm_db.heures_travaillees == 184.0


def test_conversion_grille_salaire_entre_modes():
    from grilles_salaires_dialog_qt import convertir_salaire_grille_pour_salarie

    # Grille MENSUEL 48h (1040 D) -> salarié HORAIRE = 5.000 D/h, JOURNALIER = 40.000 D/j
    assert convertir_salaire_grille_pour_salarie(1040.0, "MENSUEL", "HORAIRE", "48h") == 5.0
    assert convertir_salaire_grille_pour_salarie(1040.0, "MENSUEL", "JOURNALIER", "48h") == 40.0
    assert convertir_salaire_grille_pour_salarie(1040.0, "MENSUEL", "MENSUEL", "48h") == 1040.0

    # Grille HORAIRE 48h (5.0 D/h) -> salarié MENSUEL = 1040.000 D, JOURNALIER = 40.000 D/j
    assert convertir_salaire_grille_pour_salarie(5.0, "HORAIRE", "MENSUEL", "48h") == 1040.0
    assert convertir_salaire_grille_pour_salarie(5.0, "HORAIRE", "JOURNALIER", "48h") == 40.0

    # Régime 40h (22 j / 173.333 h)
    assert convertir_salaire_grille_pour_salarie(880.0, "MENSUEL", "JOURNALIER", "40h") == 40.0
    assert convertir_salaire_grille_pour_salarie(6.0, "HORAIRE", "MENSUEL", "40h") == 1040.0


def test_convention_trois_grilles_routage_automatique():
    from datetime import date
    from models import BaremePrimes, GrilleSalaire, GrilleSalaireLigne
    from grilles_salaires_dialog_qt import (
        ensure_initial_grille_version,
        resoudre_grille_pour_salarie,
        resoudre_remuneration_a_date,
    )

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as s:
        conv = "Bois & Ameublement"
        g_m = GrilleSalaire(nom="Bois Mensuel", convention=conv, regime_horaire="48h", mode_remuneration="MENSUEL", date_effet=date(2026, 1, 1))
        g_j = GrilleSalaire(nom="Bois Journalier", convention=conv, regime_horaire="48h", mode_remuneration="JOURNALIER", date_effet=date(2026, 1, 1))
        g_h = GrilleSalaire(nom="Bois Horaire", convention=conv, regime_horaire="48h", mode_remuneration="HORAIRE", date_effet=date(2026, 1, 1))
        s.add_all([g_m, g_j, g_h])
        s.flush()
        s.add_all([
            GrilleSalaireLigne(grille_id=g_m.id, categorie="Cat. 2", echelon="Éch. 1", salaire_base=1100.0),
            GrilleSalaireLigne(grille_id=g_j.id, categorie="Cat. 2", echelon="Éch. 1", salaire_base=42.5),
            GrilleSalaireLigne(grille_id=g_h.id, categorie="Cat. 2", echelon="Éch. 1", salaire_base=5.25),
        ])
        s.flush()
        for g in (g_m, g_j, g_h):
            ensure_initial_grille_version(s, int(g.id))  # type: ignore[arg-type]

        # Barème de primes unique partagé par la convention
        bp = BaremePrimes(
            societe_id=None,
            grille_salaire_id=g_m.id,
            convention=conv,
            date_effet=date(2026, 1, 1),
            prime_transport=45.0,
            prime_presence=25.0,
        )
        s.add(bp)

        soc = Societe(
            raison_sociale="MEUBLES CINQ ETOILES",
            identifiant_fiscal="0925722W",
            activite="Meubles",
            convention_collective=conv,
            grille_salaire_id=g_m.id,
        )
        s.add(soc)
        s.flush()

        s_m = Tiers(societe_id=soc.id, salarie_societe_id=soc.id, nom="CADRE", type_tiers=TypeTiers.SALARIE, mode_remuneration="MENSUEL", categorie_salarie="Cat. 2", echelon_salarie="Éch. 1")
        s_j = Tiers(societe_id=soc.id, salarie_societe_id=soc.id, nom="JOURNALIER", type_tiers=TypeTiers.SALARIE, mode_remuneration="JOURNALIER", categorie_salarie="Cat. 2", echelon_salarie="Éch. 1")
        s_h = Tiers(societe_id=soc.id, salarie_societe_id=soc.id, nom="MENUISIER", type_tiers=TypeTiers.SALARIE, mode_remuneration="HORAIRE", categorie_salarie="Cat. 2", echelon_salarie="Éch. 1")
        s.add_all([s_m, s_j, s_h])
        s.commit()

        assert resoudre_grille_pour_salarie(s, s_m, societe_id=int(soc.id)).id == g_m.id  # type: ignore[union-attr,arg-type]
        assert resoudre_grille_pour_salarie(s, s_j, societe_id=int(soc.id)).id == g_j.id  # type: ignore[union-attr,arg-type]
        assert resoudre_grille_pour_salarie(s, s_h, societe_id=int(soc.id)).id == g_h.id  # type: ignore[union-attr,arg-type]

        rem_m = resoudre_remuneration_a_date(s, s_m, 2026, 6, societe_id=int(soc.id))  # type: ignore[arg-type]
        rem_j = resoudre_remuneration_a_date(s, s_j, 2026, 6, societe_id=int(soc.id))  # type: ignore[arg-type]
        rem_h = resoudre_remuneration_a_date(s, s_h, 2026, 6, societe_id=int(soc.id))  # type: ignore[arg-type]

        assert rem_m["salaire_base"] == 1100.0
        assert rem_j["salaire_base"] == 42.5
        assert rem_h["salaire_base"] == 5.25
        # Les primes de la convention s'appliquent aux 3 modes
        assert rem_m["primes_total"] == 70.0
        assert rem_j["primes_total"] == 70.0
        assert rem_h["primes_total"] == 70.0


def test_convention_une_seule_grille_conversion_auto():
    from datetime import date
    from models import GrilleSalaire, GrilleSalaireLigne
    from grilles_salaires_dialog_qt import ensure_initial_grille_version, resoudre_remuneration_a_date

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as s:
        conv = "Commerce Gros"
        g_m = GrilleSalaire(nom="Commerce Mensuel", convention=conv, regime_horaire="48h", mode_remuneration="MENSUEL", date_effet=date(2026, 1, 1))
        s.add(g_m)
        s.flush()
        s.add(GrilleSalaireLigne(grille_id=g_m.id, categorie="Cat. 1", echelon="Éch. 1", salaire_base=1040.0))
        s.flush()
        ensure_initial_grille_version(s, int(g_m.id))  # type: ignore[arg-type]

        soc = Societe(raison_sociale="STE COMMERCE", identifiant_fiscal="1111111A", activite="Commerce", convention_collective=conv, grille_salaire_id=g_m.id)
        s.add(soc)
        s.flush()
        s_h = Tiers(societe_id=soc.id, salarie_societe_id=soc.id, nom="MANUTENTIONNAIRE", type_tiers=TypeTiers.SALARIE, mode_remuneration="HORAIRE", categorie_salarie="Cat. 1", echelon_salarie="Éch. 1")
        s.add(s_h)
        s.commit()

        rem_h = resoudre_remuneration_a_date(s, s_h, 2026, 6, societe_id=int(soc.id))  # type: ignore[arg-type]
        # 1040 D/mois ÷ 208h = 5.000 D/h automatiquement
        assert rem_h["salaire_base"] == 5.0


def test_paie_horaire_et_journaliere_jours_et_heures_reels_du_mois():
    # Mois de 27 jours ouvrables réels en 48h -> 27 × 8h = 216 h réelles
    res_h_27 = calculer_brut_depuis_pointage(
        salaire_base_ref=5.0,
        primes_ref=100.0,
        jours_travailles=27.0,
        base_jours=27.0,
        regime_horaire="48h",
        mode_remuneration="HORAIRE",
    )
    assert res_h_27["heures_travaillees"] == 216.0
    assert res_h_27["heures_payees"] == 216.0
    assert res_h_27["salaire_base_prorata"] == 1080.0  # 216 × 5.000
    assert res_h_27["primes_prorata"] == 100.0         # mois complet -> 100% des primes

    # Février de 24 jours ouvrables réels en 48h -> 24 × 8h = 192 h réelles
    res_h_24 = calculer_brut_depuis_pointage(
        salaire_base_ref=5.0,
        primes_ref=100.0,
        jours_travailles=24.0,
        base_jours=24.0,
        regime_horaire="48h",
        mode_remuneration="HORAIRE",
    )
    assert res_h_24["heures_travaillees"] == 192.0
    assert res_h_24["salaire_base_prorata"] == 960.0   # 192 × 5.000
    assert res_h_24["primes_prorata"] == 100.0

    # Journalier sur 27 jours ouvrables réels -> 27 × 40 = 1080.000 D
    res_j_27 = calculer_brut_depuis_pointage(
        salaire_base_ref=40.0,
        primes_ref=100.0,
        jours_travailles=27.0,
        base_jours=27.0,
        regime_horaire="48h",
        mode_remuneration="JOURNALIER",
    )
    assert res_j_27["salaire_base_prorata"] == 1080.0
    assert res_j_27["primes_prorata"] == 100.0


def test_tiers_salaire_brut_mensuel_par_mode():
    s_m = Tiers(nom="M", type_tiers=TypeTiers.SALARIE, mode_remuneration="MENSUEL", salaire_base=745.627, prime_transport=106.975, prime_presence=20.106)
    s_j = Tiers(nom="J", type_tiers=TypeTiers.SALARIE, mode_remuneration="JOURNALIER", salaire_base=40.0, prime_transport=100.0)
    s_h = Tiers(nom="H", type_tiers=TypeTiers.SALARIE, mode_remuneration="HORAIRE", salaire_base=3.945, prime_transport=106.975, prime_presence=20.106, autres_primes=12.350)
    assert s_m.salaire_brut_mensuel == 872.708
    assert s_j.salaire_brut_mensuel == 1140.0
    assert s_h.salaire_brut_mensuel == 959.991


def test_avancement_echelon_resout_version_datee_et_non_future():
    from datetime import date
    from models import GrilleSalaire, GrilleSalaireLigne
    from grilles_salaires_dialog_qt import (
        avancer_echelon_salarie,
        creer_version_grille,
        ensure_initial_grille_version,
    )

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as s:
        g = GrilleSalaire(nom="Bois H", convention="Bois", regime_horaire="48h", mode_remuneration="HORAIRE", date_effet=date(2026, 1, 1))
        s.add(g)
        s.flush()
        s.add_all([
            GrilleSalaireLigne(grille_id=g.id, categorie="Cat. 1", echelon="Éch. 1", salaire_base=3.612, duree_mois_echelon=12),
            GrilleSalaireLigne(grille_id=g.id, categorie="Cat. 1", echelon="Éch. 2", salaire_base=3.639, duree_mois_echelon=12),
        ])
        s.flush()
        ensure_initial_grille_version(s, int(g.id))  # type: ignore[arg-type]
        # Créer une version future 2028 (+10%) qui met à jour GrilleSalaireLigne
        creer_version_grille(s, int(g.id), date(2028, 1, 1), "POURCENTAGE", valeur=10.0, motif="Future 2028")  # type: ignore[arg-type]

        sal = Tiers(nom="OUVRIER", type_tiers=TypeTiers.SALARIE, mode_remuneration="HORAIRE", grille_salaire_id=g.id, categorie_salarie="Cat. 1", echelon_salarie="Éch. 1", salaire_base=3.612, date_dernier_echelon=date(2025, 1, 1))
        s.add(sal)
        s.flush()
        lgs = s.query(GrilleSalaireLigne).filter_by(grille_id=g.id).all()
        h = avancer_echelon_salarie(s, sal, lgs, date(2026, 12, 15))
        assert h is not None
        assert sal.echelon_salarie == "Éch. 2"
        # Doit prendre 3.639 (version 2026) et NON 4.003 (version future 2028)
        assert sal.salaire_base == 3.639




