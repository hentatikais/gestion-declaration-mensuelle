#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-
"""Tests complets des Bordereaux de Remise en Banque (Chèques / Traites — Encaissement, Escompte, Impayés, OD SCE & PDF)."""

import os
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import Base, EcritureComptable, ReglementCommercial, Societe


@pytest.fixture()
def rb_session():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    SM = sessionmaker(bind=eng)
    s = SM()
    try:
        yield s
    finally:
        s.close()
        eng.dispose()


def test_remise_cheques_encaissement_od_sce_impaye_et_pdf(rb_session, tmp_path):
    from commercial_pdf_qt import generer_bordereau_remise_banque_pdf
    from remise_banque_engine import (
        TYPE_ENCAISSEMENT_CHEQUES,
        creer_remise_banque,
        declarer_effet_impaye,
        deposer_remise_banque,
        encaisser_remise_banque,
        lister_effets_eligibles_remise,
    )

    s = rb_session
    soc: Any = Societe(raison_sociale="REMISE BANQUE SARL", identifiant_fiscal="6677889/Q/M/000")
    s.add(soc)
    s.flush()

    r1: Any = ReglementCommercial(
        societe_id=soc.id, sens="CLIENT", tiers_nom="Client A",
        date_reglement="2026-05-01", mode_paiement="Chèque", reference="CHQ-1001",
        banque="BIAT", date_echeance="2026-05-01", montant_brut=1500.0, montant_net=1500.0,
    )
    r2: Any = ReglementCommercial(
        societe_id=soc.id, sens="CLIENT", tiers_nom="Client B",
        date_reglement="2026-05-02", mode_paiement="Chèque", reference="CHQ-1002",
        banque="BNA", date_echeance="2026-05-02", montant_brut=2500.0, montant_net=2500.0,
    )
    s.add_all([r1, r2])
    s.flush()

    eligs = lister_effets_eligibles_remise(s, soc.id, type_effet="CHEQUE")
    assert len(eligs) == 2

    rb = creer_remise_banque(
        s, soc.id, TYPE_ENCAISSEMENT_CHEQUES, "Attijari Bank", eligs,
        date_remise="2026-05-03", rib_compte="04001012345678901234",
    )
    assert rb.numero.startswith("RB-2026-") and rb.montant_brut == 4000.0 and rb.statut == "BROUILLON"
    assert lister_effets_eligibles_remise(s, soc.id, type_effet="CHEQUE") == []

    # Dépôt -> OD 531200 / 531100
    deposer_remise_banque(s, soc.id, rb.id, generer_od=True)
    assert rb.statut == "DEPOSEE" and rb.ecriture_depot_id is not None

    # Encaissement -> Avis de crédit avec 10 DT de frais + 1.900 DT TVA
    encaisser_remise_banque(s, soc.id, rb.id, date_valeur="2026-05-05", frais_bancaires=10.0, tva_frais=1.9, generer_od=True)
    assert rb.statut == "ENCAISSEE" and rb.montant_net == 3988.1 and rb.ecriture_encaissement_id is not None

    # Impayé sur le chèque CHQ-1001 (Client A) -> transmission auto au module Recouvrement & Contentieux
    lg1 = next(lg for lg in rb.lignes if lg.numero_effet == "CHQ-1001")
    declarer_effet_impaye(s, soc.id, lg1.id, motif_rejet="Provision insuffisante", frais_impaye=25.0, generer_od=True)
    assert lg1.statut_ligne == "IMPAYE" and rb.statut == "REJETEE_PARTIELLE"
    assert lg1.dossier_recouvrement_id is not None

    from models import DossierRecouvrement
    from remise_banque_engine import synchroniser_regularisation_recouvrement
    import json
    dos: Any = s.get(DossierRecouvrement, lg1.dossier_recouvrement_id)
    assert dos is not None and dos.debiteur_nom == "Client A"
    assert dos.montant_principal == 1500.0 and dos.frais_recouvrement == 25.0
    chqs_rec = json.loads(dos.cheques_impayes_json)
    assert len(chqs_rec) == 1 and chqs_rec[0]["numero"] == "CHQ-1001"

    # Régularisation du dossier de recouvrement -> effet remis passe en REGULARISE
    dos.statut = "RECOUVRE"
    dos.montant_recouvre = 1525.0
    n_reg = synchroniser_regularisation_recouvrement(s, soc.id, dos.id)
    assert n_reg == 1 and lg1.statut_ligne == "REGULARISE"

    # Au moins 3 écritures SCE générées (dépôt, encaissement, retour impayé)
    assert s.query(EcritureComptable).filter_by(societe_id=soc.id).count() >= 3

    # PDF officiel
    pdf_path = str(tmp_path / "bordereau_cheques.pdf")
    generer_bordereau_remise_banque_pdf(s, soc.id, rb.id, pdf_path)
    assert os.path.isfile(pdf_path) and os.path.getsize(pdf_path) > 1000


def test_remise_traites_escompte_agios(rb_session):
    from remise_banque_engine import (
        TYPE_ESCOMPTE_TRAITES,
        creer_remise_banque,
        deposer_remise_banque,
        encaisser_remise_banque,
    )

    s = rb_session
    soc: Any = Societe(raison_sociale="ESCOMPTE SARL", identifiant_fiscal="7788990/R/M/000")
    s.add(soc)
    s.flush()

    rb = creer_remise_banque(
        s, soc.id, TYPE_ESCOMPTE_TRAITES, "BIAT",
        [{"type_effet": "TRAITE", "numero_effet": "TR-2026-88", "tireur_nom": "Client Industriel", "date_echeance": "2026-08-31", "montant": 10000.0}],
        date_remise="2026-05-10",
    )
    deposer_remise_banque(s, soc.id, rb.id, generer_od=True)
    encaisser_remise_banque(s, soc.id, rb.id, date_valeur="2026-05-12", frais_bancaires=20.0, agios_escompte=180.0, tva_frais=3.8, generer_od=True)
    assert rb.statut == "ENCAISSEE"
    assert rb.montant_net == 9796.2
    assert rb.ecriture_depot_id is not None and rb.ecriture_encaissement_id is not None
