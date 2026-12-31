# -*- coding: utf-8 -*-
"""Tests unitaires — Phase 4 Finitions Sage 100 :
1. Multi-devises (TND/EUR/USD) & Frais d'approche import (prorata FOB -> CUMP)
2. Kits / Packs commerciaux (éclatement BOM, coût de revient & stock assemblable)
3. Envoi PDF par e-mail (validation & SMTP mocké)
"""
from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import Article, Base, DepotStock, NomenclatureLigne, Societe, StockDepot
from sage100_finitions_engine import (
    calculer_composition_kit_commercial,
    calculer_prix_revient_import,
    enregistrer_taux_change,
    envoyer_document_pdf_email,
    obtenir_taux_change,
)


@pytest.fixture()
def db_ctx():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Session = sessionmaker(bind=eng)
    s = Session()
    soc: Any = Societe(raison_sociale="SARL FINITIONS", identifiant_fiscal="3333333C/A/M/000")
    s.add(soc)
    s.flush()
    dep: Any = DepotStock(societe_id=soc.id, code="D1", nom="Principal", est_defaut=True)
    s.add(dep)
    s.flush()
    kit: Any = Article(societe_id=soc.id, reference="PACK-PC", designation="Pack PC + Écran", type_article="PRODUIT_FINI", prix_vente_ht=2200.0)
    c1: Any = Article(societe_id=soc.id, reference="PC-1", designation="Unité Centrale", type_article="MARCHANDISE", cump=1200.0, prix_achat_ht=1200.0)
    c2: Any = Article(societe_id=soc.id, reference="ECR-1", designation="Écran 24p", type_article="MARCHANDISE", cump=400.0, prix_achat_ht=400.0)
    s.add_all([kit, c1, c2])
    s.flush()
    s.add(NomenclatureLigne(societe_id=soc.id, produit_fini_id=kit.id, composant_id=c1.id, quantite_requise=1.0))
    s.add(NomenclatureLigne(societe_id=soc.id, produit_fini_id=kit.id, composant_id=c2.id, quantite_requise=2.0))
    s.add(StockDepot(societe_id=soc.id, depot_id=dep.id, article_id=c1.id, stock_physique=10.0))
    s.add(StockDepot(societe_id=soc.id, depot_id=dep.id, article_id=c2.id, stock_physique=6.0))
    s.commit()
    yield {"session": s, "soc": soc, "dep": dep, "kit": kit}
    s.close()


def test_multidevises_et_frais_approche_import(db_ctx):
    s, soc = db_ctx["session"], db_ctx["soc"]
    enregistrer_taux_change(s, soc.id, "EUR", 3.35, date_cours="2026-03-01", source="BCT")
    s.commit()
    tx = obtenir_taux_change(s, soc.id, "EUR", date_ref="2026-03-15")
    assert tx == 3.35
    assert obtenir_taux_change(s, soc.id, "TND") == 1.0

    res = calculer_prix_revient_import(
        lignes=[
            {"reference": "A1", "designation": "Serveur", "quantite": 2, "prix_unitaire_devise": 1000.0},
            {"reference": "A2", "designation": "Switch", "quantite": 5, "prix_unitaire_devise": 200.0},
        ],
        taux_change_tnd=tx,
        frais_fret_tnd=600.0,
        frais_assurance_tnd=150.0,
        droits_douane_tnd=750.0,
    )
    # FOB = (2000 + 1000) * 3.35 = 10050 DT ; Frais = 1500 DT -> Total = 11550 DT
    assert res["total_fob_tnd"] == 10050.0
    assert res["total_frais_approche_tnd"] == 1500.0
    assert res["total_revient_tnd"] == 11550.0
    assert abs(res["lignes"][0]["frais_approche_tnd"] - 1000.0) < 0.01
    assert abs(res["lignes"][1]["frais_approche_tnd"] - 500.0) < 0.01


def test_kits_packs_commerciaux(db_ctx):
    s, soc, dep, kit = db_ctx["session"], db_ctx["soc"], db_ctx["dep"], db_ctx["kit"]
    res = calculer_composition_kit_commercial(s, soc.id, kit.id, quantite_kits=2.0, depot_id=dep.id)
    assert res["est_kit"] is True
    # Coût unitaire = 1*1200 + 2*400 = 2000 DT
    assert res["cout_revient_unitaire"] == 2000.0
    assert res["cout_revient_total"] == 4000.0
    # Stock assemblable = min(10/1, 6/2) = 3 kits
    assert res["stock_kits_assemblables"] == 3.0


def test_envoi_pdf_email_smtp_mock(tmp_path):
    pdf = tmp_path / "facture_test.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%fake\n")

    with patch("smtplib.SMTP") as mock_smtp:
        inst = MagicMock()
        mock_smtp.return_value.__enter__.return_value = inst
        ok = envoyer_document_pdf_email(
            smtp_host="smtp.example.tn", smtp_port=587,
            smtp_user="facturation@example.tn", smtp_password="secret",
            sender_email="facturation@example.tn", recipient_email="client@example.tn",
            subject="Facture FAC-2026-0001", body="Ci-joint votre facture.",
            pdf_path=str(pdf), use_tls=True,
        )
        assert ok is True
        inst.starttls.assert_called_once()
        inst.login.assert_called_once()
        inst.send_message.assert_called_once()
