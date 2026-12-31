# -*- coding: utf-8 -*-
"""Tests unitaires et d'intégration pour le module Recouvrement & Contentieux."""

import os
from datetime import date
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import (
    Base,
    DeclarationMensuelle,
    DocumentRecouvrement,
    DossierRecouvrement,
    FactureVente,
    Societe,
    Tiers,
    TypeTiers,
)


class _MiniRecDB:
    def __init__(self, db_path: str):
        self.engine = create_engine(f"sqlite:///{db_path}", echo=False)
        Base.metadata.create_all(self.engine)
        self._Session = sessionmaker(bind=self.engine)
        self.is_sqlite = True
        self.db_path = db_path

    def get_session(self):
        return self._Session()


@pytest.fixture
def rec_db(tmp_path):
    return _MiniRecDB(str(tmp_path / "recouvrement_test.db"))


def test_dossier_recouvrement_crud_totaux_factures_et_pdfs(rec_db, tmp_path):
    """Vérifie création dossier, chargement factures impayées, calcul soldes et génération des 4 PDFs."""
    import fitz  # PyMuPDF
    from recouvrement_dialog_qt import charger_factures_impayees_client, generer_reference_dossier
    from recouvrement_pdf_qt import generer_document_recouvrement_pdf

    s = rec_db.get_session()
    try:
        soc: Any = Societe(
            raison_sociale="CARTHAGE TECH SARL",
            identifiant_fiscal="1482953/A/M/000",
            adresse="Lac 2 — Tunis",
        )
        s.add(soc)
        s.flush()

        client: Any = Tiers(
            societe_id=soc.id, nom="CLIENT DEBITEUR SA", type_tiers=TypeTiers.CLIENT,
            is_client=True, identifiant_fiscal="0999888/B/M/000", adresse="Sfax",
        )
        huissier: Any = Tiers(
            societe_id=soc.id, nom="Maître Karim Ben Ali (Huissier)", type_tiers=TypeTiers.FOURNISSEUR,
            is_fournisseur=True, identifiant_fiscal="0777666/C/P/000", adresse="Av. Habib Bourguiba, Tunis",
        )
        s.add_all([client, huissier])
        s.flush()

        decl: Any = DeclarationMensuelle(societe_id=soc.id, annee=2026, mois=3)
        s.add(decl)
        s.flush()

        fv1: Any = FactureVente(
            societe_id=soc.id, declaration_id=decl.id, client_tiers_id=client.id,
            client=client.nom, facture_numero="FV-2026-010", date_facture=date(2026, 3, 5),
            base_19=1000.0, tva_19=190.0, total_ht=1000.0, total_tva=190.0,
            timbre=1.0, total_ttc=1191.0, montant_paye=191.0,
        )
        fv2: Any = FactureVente(
            societe_id=soc.id, declaration_id=decl.id, client_tiers_id=client.id,
            client=client.nom, facture_numero="FV-2026-015", date_facture=date(2026, 3, 20),
            base_19=2000.0, tva_19=380.0, total_ht=2000.0, total_tva=380.0,
            timbre=1.0, total_ttc=2381.0, montant_paye=0.0,
        )
        s.add_all([fv1, fv2])
        s.flush()

        unpaid = charger_factures_impayees_client(s, soc.id, tiers_id=client.id)
        assert len(unpaid) == 2
        assert abs(sum(f["reste"] for f in unpaid) - 3381.0) < 1e-3

        ref1 = generer_reference_dossier(s, soc.id, annee=2026)
        assert ref1 == "REC-2026-001"

        dos: Any = DossierRecouvrement(
            societe_id=soc.id,
            reference=ref1,
            date_ouverture="2026-04-01",
            debiteur_tiers_id=client.id,
            debiteur_nom=client.nom,
            debiteur_mf=client.identifiant_fiscal,
            debiteur_adresse=client.adresse,
            type_intervenant="HUISSIER",
            intervenant_tiers_id=huissier.id,
            intervenant_nom=huissier.nom,
            intervenant_qualite="Huissier Notaire",
            commission_pct=10.0,
            montant_principal=3381.0,
            interets_retard=120.0,
            frais_recouvrement=95.0,
            montant_recouvre=500.0,
            statut="HUISSIER",
        )
        s.add(dos)
        s.flush()

        assert abs(dos.montant_total_du - 3596.0) < 1e-3
        assert abs(dos.reste_a_recouvrer - 3096.0) < 1e-3
        assert generer_reference_dossier(s, soc.id, annee=2026) == "REC-2026-002"

        doc1: Any = DocumentRecouvrement(
            dossier_id=dos.id, societe_id=soc.id, date_document="2026-04-02",
            type_document="MISE_EN_DEMEURE", emetteur="SOCIETE", destinataire="DEBITEUR",
            reference_piece="LRAR-001", objet="Mise en demeure 8 jours",
            montant_concerne=3381.0, frais_acte=15.0,
        )
        doc2: Any = DocumentRecouvrement(
            dossier_id=dos.id, societe_id=soc.id, date_document="2026-04-12",
            type_document="SOMMATION_HUISSIER", emetteur="HUISSIER", destinataire="DEBITEUR",
            reference_piece="EXP-2026-88", objet="Sommation de payer par huissier notaire",
            montant_concerne=3596.0, frais_acte=80.0,
        )
        s.add_all([doc1, doc2])
        s.commit()

        # Générer et vérifier les 4 modèles PDF officiels
        for modele, expected_kw in (
            ("MISE_EN_DEMEURE", "LETTRE DE MISE EN DEMEURE"),
            ("SOMMATION_HUISSIER", "SOMMATION DE PAYER"),
            ("BORDEREAU_TRANSMISSION", "BORDEREAU DE TRANSMISSION"),
            ("RELEVE_CHRONOLOGIE", "CHRONOLOGIE DU DOSSIER"),
        ):
            pdf_out = str(tmp_path / f"{modele.lower()}.pdf")
            generer_document_recouvrement_pdf(
                pdf_out, modele, soc, dos, factures=[fv1, fv2], documents=[doc1, doc2]
            )
            assert os.path.exists(pdf_out) and os.path.getsize(pdf_out) > 1000
            pdf_doc = fitz.open(pdf_out)
            txt = "\n".join(p.get_text() for p in pdf_doc)
            pdf_doc.close()
            assert expected_kw in txt
            assert "CLIENT DEBITEUR SA" in txt
            assert "FV-2026-010" in txt
    finally:
        s.close()


def test_recouvrement_backup_restore_roundtrip(rec_db, tmp_path):
    """Vérifie que les dossiers et documents de recouvrement sont inclus dans .gdbackup et restaurés."""
    from societe_backup_manager import export_societe_complete, restore_societe_complete

    s = rec_db.get_session()
    try:
        soc: Any = Societe(raison_sociale="Soc Backup Rec", identifiant_fiscal="3334445/X/M/000")
        s.add(soc)
        s.flush()
        dos: Any = DossierRecouvrement(
            societe_id=soc.id, reference="REC-2026-009", date_ouverture="2026-05-01",
            debiteur_nom="Débiteur Backup", type_intervenant="AVOCAT",
            intervenant_nom="Maître Salma", montant_principal=5000.0, statut="CONTENTIEUX",
        )
        s.add(dos)
        s.flush()
        s.add(DocumentRecouvrement(
            dossier_id=dos.id, societe_id=soc.id, date_document="2026-05-03",
            type_document="MANDAT_AVOCAT", emetteur="SOCIETE", destinataire="AVOCAT",
            reference_piece="MND-09", objet="Mandat de recouvrement judiciaire",
            montant_concerne=5000.0, frais_acte=250.0,
        ))
        s.commit()

        bk_path = str(tmp_path / "rec_backup.gdbackup")
        exp = export_societe_complete(rec_db, soc.id, bk_path)
        assert exp["success"]

        import json as _json
        with open(bk_path, encoding="utf-8") as fh:
            bk_data = _json.load(fh)
        res = restore_societe_complete(
            rec_db, bk_data, mode="copy",
            copy_mf="4445556/Y/M/000", copy_nom="Soc Restored Rec",
        )
        assert res["success"]
        new_soc_id = res["societe_id"]

        dossiers_rest = s.query(DossierRecouvrement).filter_by(societe_id=new_soc_id).all()
        assert len(dossiers_rest) == 1
        assert dossiers_rest[0].reference == "REC-2026-009"
        docs_rest = s.query(DocumentRecouvrement).filter_by(dossier_id=dossiers_rest[0].id).all()
        assert len(docs_rest) == 1
        assert docs_rest[0].type_document == "MANDAT_AVOCAT"
    finally:
        s.close()


def test_traites_impayees_import_et_3_pdfs(rec_db, tmp_path):
    """Vérifie le chargement des traites impayées depuis CpDocument et les 3 PDFs dédiés."""
    import json
    import fitz
    from models import CpDocument
    from recouvrement_dialog_qt import charger_traites_impayees_client
    from recouvrement_pdf_qt import generer_document_recouvrement_pdf

    s = rec_db.get_session()
    try:
        soc: Any = Societe(raison_sociale="CARTHAGE TECH SARL", identifiant_fiscal="1482953/A/M/000")
        s.add(soc)
        s.flush()
        client: Any = Tiers(
            societe_id=soc.id, nom="TIRE IMPAYE SARL", type_tiers=TypeTiers.CLIENT,
            is_client=True, identifiant_fiscal="0888777/K/M/000", adresse="Sousse",
        )
        s.add(client)
        s.flush()

        s.add(CpDocument(
            type="traite", societe_id=soc.id, tiers_id=client.id,
            numero="TR-2026-042", montant=4500.0,
            date_emission="2026-01-15", date_echeance="2026-03-31",
            tiers_nom_snapshot=client.nom,
            tiers_banque_beneficiaire_snapshot="BIAT Agence Sousse",
            tiers_rib_snapshot="08001000123456789012",
        ))
        s.flush()

        trs = charger_traites_impayees_client(s, soc.id, tiers_id=client.id)
        assert len(trs) == 1
        assert trs[0]["numero"] == "TR-2026-042"
        assert abs(trs[0]["montant"] - 4500.0) < 1e-3
        trs[0]["avaliste"] = "M. Ali Avaliste"

        dos: Any = DossierRecouvrement(
            societe_id=soc.id, reference="REC-2026-050", date_ouverture="2026-04-05",
            debiteur_tiers_id=client.id, debiteur_nom=client.nom, debiteur_mf=client.identifiant_fiscal,
            type_intervenant="HUISSIER", intervenant_nom="Me Sami Huissier",
            traites_impayees_json=json.dumps(trs, ensure_ascii=False),
            montant_principal=4500.0, frais_recouvrement=45.0, statut="HUISSIER",
        )
        s.add(dos)
        s.commit()

        for modele, expected_kw in (
            ("AVIS_TRAITE_IMPAYEE", "AVIS DE TRAITE IMPAYÉE"),
            ("PROTET_HUISSIER", "DEMANDE DE PROTÊT FAUTE DE PAIEMENT"),
            ("INJONCTION_TRAITE", "INJONCTION DE PAYER"),
        ):
            pdf_out = str(tmp_path / f"{modele.lower()}.pdf")
            generer_document_recouvrement_pdf(pdf_out, modele, soc, dos)
            assert os.path.exists(pdf_out) and os.path.getsize(pdf_out) > 1000
            pdf_doc = fitz.open(pdf_out)
            txt = "\n".join(p.get_text() for p in pdf_doc)
            pdf_doc.close()
            assert expected_kw in txt
            assert "TR-2026-042" in txt
            assert "BIAT Agence Sousse" in txt
    finally:
        s.close()


def test_priorite1_cheques_impayes_loi_2024_41_et_pdfs(rec_db, tmp_path):
    """Priorité 1 : N° 7 chiffres, CNP vs Papillon, Loi 2024-41, préavis BCT 7j, prescriptions et 3 PDFs A4."""
    import json
    import fitz
    from recouvrement_juridique import (
        analyser_alertes_dossier,
        calculer_preavis_bct_7j,
        calculer_prescriptions,
        classify_motif_rejet,
        evaluer_regles_loi_2024_41,
        normaliser_numero_cheque,
    )
    from recouvrement_pdf_qt import generer_document_recouvrement_pdf

    # 1. Normalisation 7 chiffres
    assert normaliser_numero_cheque("4521") == "0004521"
    assert normaliser_numero_cheque("CH-0098765") == "0098765"

    # 2. Classification CNP (ANR) vs Papillon de rejet
    c_cnp = classify_motif_rejet("Provision insuffisante")
    assert c_cnp["categorie"] == "CNP_ANR" and c_cnp["requires_cnp"] and not c_cnp["est_vice_forme"]
    c_pap = classify_motif_rejet("Signature non conforme / surcharge")
    assert c_pap["categorie"] == "PAPILLON_REJET" and c_pap["est_vice_forme"] and not c_pap["requires_cnp"]

    # 3. Règles Loi n° 2024-41
    r_civ = evaluer_regles_loi_2024_41(4500.0, "2025-03-01")
    assert r_civ["civil_uniquement"] and not r_civ["voie_penale_ouverte"] and not r_civ["alerte_plafond_30k"]
    r_pen = evaluer_regles_loi_2024_41(35000.0, "2025-02-10")
    assert r_pen["voie_penale_ouverte"] and r_pen["alerte_plafond_30k"]
    r_pre = evaluer_regles_loi_2024_41(35000.0, "2025-01-15")
    assert r_pre["voie_penale_ouverte"] and not r_pre["alerte_plafond_30k"]

    # 4. Préavis BCT 7 jours ouvrables
    bct = calculer_preavis_bct_7j("2026-03-02", cnp_obtenu=False, today=date(2026, 3, 15))
    assert bct["date_fin_preavis"] == date(2026, 3, 11)
    assert bct["est_expire"] and bct["alerte_cnp_a_reclamer"]

    # 5. Prescriptions (chèque 6m/3a/15a, traite 1a/3a)
    p_ch = calculer_prescriptions("CHEQUE", "2026-01-01", today=date(2026, 6, 15))
    assert p_ch["alerte_imminente"]
    p_tr = calculer_prescriptions("TRAITE", "2025-01-01", today=date(2026, 2, 1))
    assert p_tr["est_prescrit_court"]

    # 6. Filtrage strict PDF Papillon vs Demande CNP + Protocole d'accord
    cheques = [
        {
            "numero": "0001111", "banque": "ATB Tunis", "date_emission": "2026-02-10",
            "date_presentation": "2026-02-15", "montant": 6500.0,
            "motif_rejet": "Absence de provision", "cnp_obtenu": False,
        },
        {
            "numero": "0002222", "banque": "BNA Tunis", "date_emission": "2026-02-12",
            "date_presentation": "2026-02-16", "montant": 2200.0,
            "motif_rejet": "Signature non conforme", "cnp_obtenu": False,
        },
    ]
    alertes = analyser_alertes_dossier(cheques, [], today=date(2026, 3, 10))
    assert any("0001111" in a and "CNP" in a for a in alertes)

    s = rec_db.get_session()
    try:
        soc: Any = Societe(raison_sociale="CARTHAGE TECH SARL", identifiant_fiscal="1482953/A/M/000")
        s.add(soc)
        s.flush()
        dos: Any = DossierRecouvrement(
            societe_id=soc.id, reference="REC-2026-099", date_ouverture="2026-02-20",
            debiteur_nom="SOCIETE TIREUR SARL", debiteur_mf="0555666/Z/M/000",
            cheques_impayes_json=json.dumps(cheques, ensure_ascii=False),
            montant_principal=8700.0, statut="MISE_EN_DEMEURE",
        )
        s.add(dos)
        s.commit()

        # Papillon de rejet : doit contenir 0002222 (vice de forme) et EXCLURE 0001111 (CNP)
        pdf_pap = str(tmp_path / "papillon.pdf")
        generer_document_recouvrement_pdf(pdf_pap, "AVIS_PAPILLON_REJET", soc, dos)
        txt_pap = "\n".join(p.get_text() for p in fitz.open(pdf_pap))
        assert "PAPILLON DE REJET" in txt_pap
        assert "0002222" in txt_pap
        assert "0001111" not in txt_pap

        # Demande CNP Banque : doit contenir 0001111 (CNP) et EXCLURE 0002222 (Papillon)
        pdf_cnp = str(tmp_path / "cnp_banque.pdf")
        generer_document_recouvrement_pdf(pdf_cnp, "DEMANDE_CNP_BANQUE", soc, dos)
        txt_cnp = "\n".join(p.get_text() for p in fitz.open(pdf_cnp))
        assert "DEMANDE DE DÉLIVRANCE DE CNP" in txt_cnp
        assert "0001111" in txt_cnp
        assert "0002222" not in txt_cnp

        # Protocole d'accord amiable
        pdf_pro = str(tmp_path / "protocole.pdf")
        generer_document_recouvrement_pdf(pdf_pro, "PROTOCOLE_ACCORD", soc, dos, nb_echeances_protocole=3)
        txt_pro = "\n".join(p.get_text() for p in fitz.open(pdf_pro))
        assert "PROTOCOLE D'ACCORD AMIABLE" in txt_pro
        assert "Échéance 3/3" in txt_pro
    finally:
        s.close()


def test_priorite2_workflow_interets_bct_paiements_relances_et_attestations(rec_db, tmp_path):
    """Priorité 2 : workflow cliquable, intérêts BCT 8%/an, multi-paiements + annulation titre, rupture d'accord, relance FR/AR, attestations."""
    import json
    import fitz
    from recouvrement_juridique import (
        advance_workflow_step,
        analyser_alertes_dossier,
        annuler_reglement_titre,
        build_relance_message,
        build_whatsapp_url,
        calculer_decompte_complet_dossier,
        calculer_interets_legaux_bct,
        detecter_rupture_accord,
        generer_echeancier_structure,
        get_workflow_recommendation,
        montant_en_lettres_ar,
        synthetiser_paiements,
    )
    from recouvrement_pdf_qt import generer_document_recouvrement_pdf

    # 1. Intérêts légaux BCT 8%/an (exact 365 j = 8% du principal)
    calc_1an = calculer_interets_legaux_bct(10000.0, date(2025, 1, 1), date(2026, 1, 1))
    assert calc_1an["jours_retard"] == 365
    assert abs(calc_1an["interets"] - 800.0) < 0.001

    # 2. Décompte complet titre par titre
    cheques = [
        {
            "numero": "0005555", "banque": "BIAT", "date_emission": "2025-07-01",
            "date_presentation": "2025-07-01", "montant": 5000.0,
            "frais_bancaires": 35.0, "motif_rejet": "Provision insuffisante", "cnp_obtenu": True,
        }
    ]
    traites = [
        {
            "numero": "TR-2025-10", "banque": "STB", "date_echeance": "2025-10-01",
            "montant": 3000.0, "frais_protet": 120.0,
        }
    ]
    paiements = [
        {
            "id": "PAY-001", "date_paiement": "2026-01-10", "titre_ref": "Chèque n° 0005555",
            "mode_paiement": "Virement", "reference": "VIR-100",
            "montant_principal": 2000.0, "montant_interets": 100.0, "montant_frais": 35.0,
            "remise_principal": 0.0, "remise_interets": 50.0, "annule": False,
        },
        {
            "id": "PAY-002", "date_paiement": "2026-02-10", "titre_ref": "Traite n° TR-2025-10",
            "mode_paiement": "Espèces", "reference": "ESP-200",
            "montant_principal": 1000.0, "montant_interets": 0.0, "montant_frais": 0.0,
            "remise_principal": 0.0, "remise_interets": 0.0, "annule": False,
        },
    ]
    dec = calculer_decompte_complet_dossier(
        principal_dossier=8000.0, frais_dossier=155.0, date_ouverture="2025-07-01",
        cheques=cheques, traites=traites, paiements=paiements, today=date(2026, 3, 1),
    )
    assert len(dec["lignes"]) == 2
    assert dec["interets_bct"] > 0.0
    assert abs(dec["total_recouvre"] - 3135.0) < 0.001
    assert abs(dec["total_remises"] - 50.0) < 0.001
    assert abs(dec["reste_net_a_payer"] - (dec["total_du_brut"] - 3185.0)) < 0.001

    # 3. Annulation de règlement titre par titre
    paiements_after, synt_after, ok = annuler_reglement_titre(paiements, "PAY-002", motif="Chèque revenu impayé")
    assert ok is True
    assert synt_after["nb_actifs"] == 1 and synt_after["nb_annules"] == 1
    assert abs(synt_after["total_recouvre"] - 2135.0) < 0.001
    assert abs(synthetiser_paiements(paiements_after)["total_remises"] - 50.0) < 0.001

    # 4. Échéancier structuré & détection rupture d'accord
    ech = generer_echeancier_structure(3000.0, 3, date_debut=date(2025, 11, 1))
    assert len(ech) == 3
    assert abs(sum(e["montant"] for e in ech) - 3000.0) < 0.001
    rup = detecter_rupture_accord(ech, today=date(2026, 1, 15))
    assert rup["en_rupture"] is True and rup["nb_en_retard"] == 2
    alertes = analyser_alertes_dossier(cheques, traites, today=date(2026, 1, 15), echeancier=ech)
    assert any("RUPTURE D'ACCORD" in a for a in alertes)

    # 5. Relance WhatsApp / SMS (FR / AR / Bilingue) + Montant en lettres AR
    msg_fr = build_relance_message("CARTHAGE TECH", "CLIENT X", "REC-2026-200", 4250.5, langue="FR")
    msg_ar = build_relance_message("CARTHAGE TECH", "CLIENT X", "REC-2026-200", 4250.5, langue="AR")
    msg_bi = build_relance_message("CARTHAGE TECH", "CLIENT X", "REC-2026-200", 4250.5, langue="BILINGUE")
    assert "REC-2026-200" in msg_fr and "4 250.500 DT" in msg_fr
    assert "ملف الاستخلاص" in msg_ar
    assert "ملف الاستخلاص" in msg_bi and "REC-2026-200" in msg_bi
    assert build_whatsapp_url("98123456", "Bonjour").startswith("https://wa.me/21698123456?text=")
    lettres_ar = montant_en_lettres_ar(5250.5)
    assert "خمسة آلاف" in lettres_ar and "مليماً" in lettres_ar

    # 6. Workflow guidé + saut d'étape libre + 5 nouveaux PDFs A4 (Décompte, Quittance, Attestations FR/AR/Bilingue)
    s = rec_db.get_session()
    try:
        soc1: Any = Societe(raison_sociale="CARTHAGE TECH SARL", identifiant_fiscal="1482953/A/M/000")
        soc2: Any = Societe(raison_sociale="HOLDING FILIALE SA", identifiant_fiscal="0999888/B/M/000")
        s.add_all([soc1, soc2])
        s.flush()
        dos: Any = DossierRecouvrement(
            societe_id=soc1.id, reference="REC-2026-200", date_ouverture="2025-11-01",
            debiteur_nom="SOCIETE DEBITEUR P2", debiteur_mf="0777888/C/M/000",
            cheques_impayes_json=json.dumps(cheques, ensure_ascii=False),
            traites_impayees_json=json.dumps(traites, ensure_ascii=False),
            paiements_json=json.dumps(paiements_after, ensure_ascii=False),
            echeancier_json=json.dumps(ech, ensure_ascii=False),
            montant_principal=8000.0, interets_retard=dec["interets_bct"], frais_recouvrement=155.0,
            montant_recouvre=2135.0, remises_accordees=50.0, statut="PROTOCOLE",
        )
        s.add(dos)
        s.commit()

        # Recommandation doit détecter la rupture d'accord → JUDICIAIRE (CRITICAL)
        reco = get_workflow_recommendation(dos, cheques=cheques, traites=traites, echeancier=ech, today=date(2026, 1, 15))
        assert reco["recommended_step"] == "JUDICIAIRE"
        assert reco["urgency"] == "CRITICAL"
        assert reco["rupture_accord"] is True

        # Saut libre d'étape (PROTOCOLE → REGLE puis retour MDM)
        assert advance_workflow_step(dos, "REGLE") == "RECOUVRE"
        assert advance_workflow_step(dos, "MDM") == "MISE_EN_DEMEURE"
        s.commit()

        # Vérification des 5 nouveaux PDFs A4 (dont multi-société émettrice soc2)
        for modele, expected_kw in (
            ("DECOMPTE_INTERETS", "INTÉRÊTS LÉGAUX BCT"),
            ("QUITTANCE_PAIEMENT", "QUITTANCE DE RÈGLEMENT"),
            ("ATTESTATION_PAIEMENT_FR", "ATTESTATION DE PAIEMENT"),
            ("ATTESTATION_PAIEMENT_AR", "REC-2026-200"),
            ("ATTESTATION_PAIEMENT_BILINGUE", "ATTESTATION DE PAIEMENT"),
        ):
            pdf_p = str(tmp_path / f"{modele.lower()}.pdf")
            generer_document_recouvrement_pdf(
                pdf_p, modele, soc1, dos,
                paiement_cible=paiements_after[0],
                societe_emettrice=soc2,
            )
            pdf_d = fitz.open(pdf_p)
            txt = "\n".join(p.get_text() for p in pdf_d)
            pdf_d.close()
            assert expected_kw in txt
            assert "HOLDING FILIALE SA" in txt
    finally:
        s.close()


def test_priorite3_dashboard_inventaire_caisse_doublon_et_audit(rec_db, tmp_path):
    """Priorité 3 : Dashboard KPI + 6 mois, Inventaire 7 chiffres + PV A4, Sorties ≥ 3 j, Remise caisse PDF, Anti-doublon, Audit 1 clic."""
    import json
    import fitz
    from recouvrement_juridique import (
        append_audit_entry,
        auditer_coherence_recouvrement,
        calculer_dashboard_recouvrement,
        detecter_sorties_en_retard,
        effectuer_inventaire_boite,
        verifier_doublon_titre,
    )
    from recouvrement_pdf_qt import (
        generer_bordereau_remise_caisse_pdf,
        generer_pv_inventaire_pdf,
    )

    s = rec_db.get_session()
    try:
        soc: Any = Societe(raison_sociale="CARTHAGE TECH SARL", identifiant_fiscal="1482953/A/M/000")
        s.add(soc)
        s.flush()

        d1: Any = DossierRecouvrement(
            societe_id=soc.id, reference="REC-P3-001", date_ouverture="2026-01-10",
            debiteur_nom="CLIENT ALPHA", type_intervenant="INTERNE",
            cheques_impayes_json=json.dumps([
                {"numero": "0001234", "banque": "BIAT", "montant": 4000.0, "arp_ref": "ARP-99", "statut_cheque": "IMPAYE"},
                {"numero": "0005678", "banque": "BIAT", "montant": 2000.0, "statut_cheque": "IMPAYE"},
            ]),
            paiements_json=json.dumps([
                {"id": "P1", "date_paiement": "2026-02-15", "montant_principal": 1500.0, "montant_interets": 0.0, "montant_frais": 0.0, "annule": False},
            ]),
            suivi_physique_json=json.dumps({
                "boite_archive": "BOITE-A",
                "emplacement": "Coffre 1",
                "mouvements": [
                    {"id": "M1", "titre_ref": "Chèque 0001234", "porteur": "Huissier Ali", "motif": "Signature certificat", "date_sortie": "2026-03-01", "date_retour": None},
                ],
            }),
            montant_principal=6000.0, montant_recouvre=1500.0, statut="AMIABLE",
        )
        d2: Any = DossierRecouvrement(
            societe_id=soc.id, reference="REC-P3-002", date_ouverture="2026-01-20",
            debiteur_nom="CLIENT ALPHA", type_intervenant="SOCIETE_RECOUVREMENT",
            cheques_impayes_json=json.dumps([
                {"numero": "0001234", "banque": "BIAT", "montant": 4000.0},  # Doublon volontaire !
                {"numero": "0009999", "banque": "STB", "montant": 3000.0},
            ]),
            suivi_physique_json=json.dumps({"boite_archive": "BOITE-B"}),
            montant_principal=7000.0, montant_recouvre=0.0, statut="RECOUVRE",  # Incohérence statut volontaire !
        )
        s.add_all([d1, d2])
        s.commit()

        dossiers = s.query(DossierRecouvrement).filter_by(societe_id=soc.id).all()

        # 1. Dashboard KPI + Encours Interne vs SRC + 6 mois + Alertes (ARP + sortie ≥ 3 j)
        dash = calculer_dashboard_recouvrement(dossiers, today=date(2026, 3, 10))
        assert dash["nb_total"] == 2
        assert abs(dash["encours_interne"] - 4500.0) < 0.001
        assert len(dash["encaissements_6_mois"]) == 6
        assert any(m["mois"] == "2026-02" and abs(m["montant"] - 1500.0) < 0.001 for m in dash["encaissements_6_mois"])
        assert any("ARP" in a for a in dash["alertes_globales"])
        assert any("Sortie signature en retard" in a for a in dash["alertes_globales"])

        # 2. Sorties en retard ≥ 3 jours
        retards = detecter_sorties_en_retard(json.loads(d1.suivi_physique_json), seuil_jours=3, today=date(2026, 3, 10))
        assert len(retards) == 1 and retards[0]["jours_dehors"] == 9

        # 3. Inventaire physique par boîte (0001234 présent, 0005678 manquant, 0009999 mal classé, 7777777 inconnu)
        inv = effectuer_inventaire_boite(dossiers, "BOITE-A", ["1234", "0009999", "7777777"])
        assert len(inv["presents"]) == 1
        assert len(inv["manquants"]) == 1 and inv["manquants"][0]["numero"] == "0005678"
        assert len(inv["mal_classes"]) == 1 and inv["mal_classes"][0]["numero"] == "0009999"
        assert inv["inconnus"] == ["7777777"]

        pdf_pv = str(tmp_path / "pv_inventaire.pdf")
        generer_pv_inventaire_pdf(pdf_pv, soc, inv, agent_nom="Agent Test")
        txt_pv = "\n".join(p.get_text() for p in fitz.open(pdf_pv))
        assert "INVENTAIRE PHYSIQUE" in txt_pv and "BOITE-A" in txt_pv

        # 4. Bordereau de remise en caisse PDF (validé par agent)
        rem = {
            "id": "REM-001-20260310", "date_remise": "2026-03-10", "mode": "Espèces",
            "montant": 1500.0, "reference": "REC-01", "agent_remettant": "Sami",
            "agent_validateur": "Caissier Amine", "date_validation": "2026-03-10", "statut": "VALIDEE",
        }
        pdf_rem = str(tmp_path / "bordereau_caisse.pdf")
        generer_bordereau_remise_caisse_pdf(pdf_rem, soc, rem, dossier_ref="REC-P3-001", debiteur_nom="CLIENT ALPHA")
        txt_rem = "\n".join(p.get_text() for p in fitz.open(pdf_rem))
        assert "REMISE EN CAISSE" in txt_rem and "Caissier Amine" in txt_rem

        # 5. Contrôle anti-doublon strict (N° titre + Banque + Débiteur)
        dbl = verifier_doublon_titre(dossiers, "1234", "biat", "client alpha", exclude_dossier_id=d2.id)
        assert len(dbl) == 1 and dbl[0]["reference"] == "REC-P3-001"

        # 6. Audit de cohérence en 1 clic + journal d'audit
        aud = auditer_coherence_recouvrement(dossiers, today=date(2026, 3, 10))
        codes = {a["code"] for a in aud["anomalies"]}
        assert "DOUBLON_TITRE" in codes
        assert "STATUT_SOLDE_INCOHERENT" in codes
        assert "SORTIE_SIGNATURE_RETARD" in codes
        assert aud["score_sante_pct"] < 100
        log = append_audit_entry([], "AUDIT_TEST", "Vérification OK")
        assert len(log) == 1 and log[0]["action"] == "AUDIT_TEST"
    finally:
        s.close()


def test_ameliorations_sync_excel_params_et_mailto(rec_db, tmp_path):
    """Vérifie la sync paiement -> FactureVente, l'export Excel 4 feuilles Balance âgée, et build_mailto_url."""
    import json
    from openpyxl import load_workbook
    from recouvrement_juridique import (
        build_mailto_url,
        exporter_portefeuille_recouvrement_excel,
        synchroniser_paiement_factures_et_titres,
    )

    s = rec_db.get_session()
    try:
        soc: Any = Societe(raison_sociale="CARTHAGE TECH SARL", identifiant_fiscal="1482953/A/M/000")
        s.add(soc)
        s.flush()
        decl: Any = DeclarationMensuelle(societe_id=soc.id, mois=1, annee=2026)
        s.add(decl)
        s.flush()
        fv: Any = FactureVente(
            declaration_id=decl.id, societe_id=soc.id,
            facture_numero="FV-SYNC-01", date_facture=date(2026, 1, 5),
            client="CLIENT SYNC", total_ttc=2500.0, montant_paye=0.0,
        )
        s.add(fv)
        s.flush()
        dos: Any = DossierRecouvrement(
            societe_id=soc.id, reference="REC-SYNC-01", date_ouverture="2026-01-10",
            debiteur_nom="CLIENT SYNC", facture_vente_ids_json=json.dumps([fv.id]),
            montant_principal=2500.0, montant_recouvre=1000.0, statut="AMIABLE",
        )
        s.add(dos)
        s.commit()

        res_sync = synchroniser_paiement_factures_et_titres(s, soc.id, dos, 1000.0)
        s.commit()
        assert res_sync["factures_maj"] == 1
        assert abs(float(fv.montant_paye) - 1000.0) < 0.001

        xlsx_p = str(tmp_path / "portefeuille.xlsx")
        exporter_portefeuille_recouvrement_excel(xlsx_p, [dos], societe_nom=soc.raison_sociale, today=date(2026, 3, 20))
        wb = load_workbook(xlsx_p)
        assert wb.sheetnames == ["Dossiers", "Balance âgée", "Chèques & Traites", "Paiements & Caisse"]
        ws_bal = wb["Balance âgée"]
        assert ws_bal.max_row >= 3  # header + 1 dossier + total

        url = build_mailto_url("client@test.tn", "Relance REC-SYNC-01", "Bonjour")
        assert url.startswith("mailto:client@test.tn?subject=")
    finally:
        s.close()


def test_parite_complete_cheques_impayes_v12(rec_db, tmp_path):
    """Vérifie les 5 fonctionnalités de parité 100 % avec cheques_impayes v1.2 :
    scoring priorité, import Excel massif anti-doublon, attestations par chèque (N pages),
    bordereaux lot SRC/Irrécouvrables et rapport mensuel PDF."""
    import json
    import fitz
    from openpyxl import Workbook
    from recouvrement_juridique import (
        calculer_score_priorite_dossier,
        importer_titres_impayes_excel,
    )
    from recouvrement_pdf_qt import (
        generer_attestations_par_cheque_pdf,
        generer_bordereau_lot_pdf,
        generer_rapport_mensuel_recouvrement_pdf,
    )

    s = rec_db.get_session()
    try:
        soc: Any = Societe(raison_sociale="CARTHAGE TECH SARL", identifiant_fiscal="1482953/A/M/000")
        s.add(soc)
        s.flush()

        # 1. Import Excel massif (2 chèques + 1 traite + 1 doublon volontaire)
        wb = Workbook()
        ws = wb.active
        assert ws is not None
        ws.append(["Débiteur", "Nature", "N° Titre", "Banque", "Montant", "Date", "Motif", "Boîte", "Tél"])
        ws.append(["STE IMPORT SARL", "Chèque", "4521", "BIAT", 8500.0, "2025-10-01", "Absence de provision", "BOITE-X", "98111222"])
        ws.append(["STE IMPORT SARL", "Chèque", "4521", "BIAT", 8500.0, "2025-10-01", "Absence de provision", "BOITE-X", "98111222"])
        ws.append(["STE IMPORT SARL", "Chèque", "9876", "BNA", 6000.0, "2025-11-01", "Provision insuffisante", "BOITE-X", "98111222"])
        ws.append(["CLIENT TRAITE", "Traite", "TR-2025-99", "STB", 4200.0, "2025-12-01", "Impayée", "BOITE-Y", "98333444"])
        xlsx_in = str(tmp_path / "import_titres.xlsx")
        wb.save(xlsx_in)

        res_imp = importer_titres_impayes_excel(xlsx_in, soc.id, s)
        s.commit()
        assert res_imp["dossiers_crees"] == 2
        assert res_imp["titres_importes"] == 3
        assert res_imp["doublons_ignores"] == 1

        dossiers = s.query(DossierRecouvrement).filter_by(societe_id=soc.id).all()
        dos_ch = next(d for d in dossiers if d.debiteur_nom == "STE IMPORT SARL")

        # 2. Scoring priorité 0–100
        sc = calculer_score_priorite_dossier(dos_ch, today=date(2026, 3, 15))
        assert sc["score"] >= 50 and sc["niveau"] in ("HAUTE", "CRITIQUE")

        # 3. 1 Attestation séparée par chèque (2 chèques -> 2 pages PDF + Gérant/CIN)
        pdf_ind = str(tmp_path / "att_par_cheque.pdf")
        generer_attestations_par_cheque_pdf(
            pdf_ind, soc, dos_ch, langue="BILINGUE", gerant_nom="M. Kais Hentati", gerant_cin="04567890"
        )
        doc_ind = fitz.open(pdf_ind)
        assert len(doc_ind) == 2
        txt_ind = "\n".join(p.get_text() for p in doc_ind)
        doc_ind.close()
        assert "0004521" in txt_ind and "0009876" in txt_ind and "Kais Hentati" in txt_ind

        # 4. Bordereaux par lot (SRC & Irrécouvrables)
        pdf_src = str(tmp_path / "bordereau_src.pdf")
        generer_bordereau_lot_pdf(pdf_src, soc, dossiers, type_bordereau="SRC", intervenant_nom="TUNISIE RECOUVREMENT")
        txt_src = "\n".join(p.get_text() for p in fitz.open(pdf_src))
        assert "REMISE GROUPÉE" in txt_src and "TUNISIE RECOUVREMENT" in txt_src

        pdf_irr = str(tmp_path / "bordereau_irr.pdf")
        generer_bordereau_lot_pdf(pdf_irr, soc, dossiers, type_bordereau="IRRECOUVRABLE")
        txt_irr = "\n".join(p.get_text() for p in fitz.open(pdf_irr))
        assert "CRÉANCES IRRÉCOUVRABLES" in txt_irr

        # 5. Rapport mensuel PDF Recouvrement
        pdf_rap = str(tmp_path / "rapport_mensuel.pdf")
        generer_rapport_mensuel_recouvrement_pdf(pdf_rap, soc, dossiers, mois=3, annee=2026)
        txt_rap = "\n".join(p.get_text() for p in fitz.open(pdf_rap))
        assert "RAPPORT MENSUEL DE RECOUVREMENT — 03/2026" in txt_rap
    finally:
        s.close()
