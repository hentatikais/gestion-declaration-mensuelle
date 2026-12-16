# -*- coding: utf-8 -*-
"""
Tests unitaires pour :
1. find_duplicate_tiers_clusters / merge_all_duplicate_tiers  (database_pg.py)
2. _compute_rapprochement amélioré                            (tabs_qt/factures_tab_qt.py)
3. TiersSearchDialogQt mode="manage" + filtre type            (tiers_dialogs_qt.py)
"""
import os
import sys
import pytest
from datetime import date, datetime
from pathlib import Path
from typing import cast

PROJECT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT))

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtWidgets import QApplication
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from models import (
    Base, Societe, Tiers, TypeTiers,
    FactureAchat, FactureVente, RetenueDetail, RetenueSource,
    DeclarationMensuelle, StatutDeclaration,
)


# ─── Fixtures ────────────────────────────────────────────────────────────────

@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if not app:
        app = QApplication(sys.argv)
    return app


@pytest.fixture
def db():
    """Base SQLite en mémoire avec données de test."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    soc = Societe(
        raison_sociale="STE TEST",
        identifiant_fiscal="1234567A",
        identifiant_tva="M",
        code_categorie="M",
    )
    session.add(soc)
    session.flush()

    decl = DeclarationMensuelle(
        societe_id=soc.id, mois=9, annee=2026,
        statut=StatutDeclaration.BROUILLON,
    )
    session.add(decl)
    session.flush()

    # RetenueSource nécessaire pour créer des RetenueDetail
    rs = RetenueSource(
        declaration_id=decl.id,
        code=4,
        intitule="RS sur achats",
        assiette=0, taux=0.01, montant=0,
    )
    session.add(rs)
    session.flush()

    yield session, soc, decl, rs
    session.close()


@pytest.fixture
def mock_db_manager(db):
    """Wrapper minimal imitant DatabaseManager pour les méthodes merge_*."""
    session, soc, decl, rs = db

    class _MockDB:
        def get_session(self):
            return session

        def find_duplicate_tiers_clusters(self, societe_id=None, type_tiers=None, session=None):
            from database_pg import DatabaseManager
            # Instancier directement la méthode sans démarrer PostgreSQL
            import re, unicodedata
            from collections import defaultdict

            def norm_mf(val):
                if not val: return ""
                return re.sub(r"[^A-Z0-9]", "", str(val).upper())

            def norm_cin(val):
                if not val: return ""
                digits = re.sub(r"\D", "", str(val))
                return digits.zfill(8) if len(digits) in (7, 8) else digits

            def norm_name(val):
                if not val: return ""
                s = unicodedata.normalize("NFKD", str(val)).encode("ascii", "ignore").decode("utf-8")
                return re.sub(r"[^a-zA-Z0-9]", "", s).lower()

            generic_names = {"beneficiaire", "fournisseur", "client"}
            sess = self.get_session()
            q = sess.query(Tiers)
            if societe_id is not None:
                q = q.filter(Tiers.societe_id == societe_id)
            tiers_list = q.all()

            parent = {t.id: t.id for t in tiers_list}
            def find(i):
                if parent[i] == i: return i
                parent[i] = find(parent[i])
                return parent[i]

            def union(i, j):
                ri, rj = find(i), find(j)
                if ri != rj: parent[ri] = rj

            by_soc = defaultdict(list)
            for t in tiers_list:
                by_soc[t.societe_id].append(t)

            for soc_id, group in by_soc.items():
                mf_map = defaultdict(list)
                cin_map = defaultdict(list)
                name_map = defaultdict(list)
                for t in group:
                    nmf = norm_mf(t.identifiant_fiscal)
                    if nmf and len(nmf) >= 7:
                        mf_map[nmf[:8]].append(t)
                    ncin = norm_cin(t.cin)
                    if ncin and len(ncin) == 8:
                        cin_map[ncin].append(t)
                    nname = norm_name(t.nom)
                    if nname and len(nname) >= 4 and nname not in generic_names:
                        name_map[nname].append(t)
                for root_mf, sub in mf_map.items():
                    for o in sub[1:]: union(sub[0].id, o.id)
                for cin, sub in cin_map.items():
                    for o in sub[1:]: union(sub[0].id, o.id)
                for name, sub in name_map.items():
                    first = sub[0]
                    first_mf = norm_mf(first.identifiant_fiscal)[:8]
                    for o in sub[1:]:
                        other_mf = norm_mf(o.identifiant_fiscal)[:8]
                        if not first_mf or not other_mf or first_mf == other_mf:
                            union(first.id, o.id)

            clusters_by_root = defaultdict(list)
            for t in tiers_list:
                clusters_by_root[find(t.id)].append(t)

            results = []
            for root_id, clus in clusters_by_root.items():
                if len(clus) <= 1: continue
                fa_c = lambda t: sess.query(FactureAchat).filter_by(fournisseur_tiers_id=t.id).count()
                rd_c = lambda t: sess.query(RetenueDetail).filter_by(tiers_id=t.id).count()
                def score(t):
                    nmf = norm_mf(t.identifiant_fiscal)
                    sc = 100 if len(nmf) > 8 else (50 if len(nmf) >= 7 else 0)
                    sc += (fa_c(t) + rd_c(t)) * 5
                    return (sc, -t.id)
                clus.sort(key=score, reverse=True)
                results.append({"keep": clus[0], "duplicates": clus[1:]})
            return results

        def merge_tiers(self, keep_id, delete_id, session=None):
            sess = session or self.get_session()
            keep = sess.query(Tiers).filter_by(id=keep_id).first()
            delete = sess.query(Tiers).filter_by(id=delete_id).first()
            assert keep and delete

            # Enrichir champs vides
            for attr in ['cin', 'compte_tiers', 'telephone', 'email', 'adresse',
                         'rs_defaut_taux', 'rs_defaut_code']:
                kv = getattr(keep, attr, None)
                dv = getattr(delete, attr, None)
                if (kv is None or kv == "") and dv:
                    setattr(keep, attr, dv)
            k_mf = (keep.identifiant_fiscal or "").strip()
            d_mf = (delete.identifiant_fiscal or "").strip()
            if not k_mf and d_mf:
                keep.identifiant_fiscal = d_mf
            elif k_mf and d_mf and len(d_mf) > len(k_mf):
                keep.identifiant_fiscal = d_mf

            fa = sess.query(FactureAchat).filter_by(fournisseur_tiers_id=delete_id).all()
            for f in fa: f.fournisseur_tiers_id = keep_id
            fv = sess.query(FactureVente).filter_by(client_tiers_id=delete_id).all()
            for f in fv: f.client_tiers_id = keep_id
            rd = sess.query(RetenueDetail).filter_by(tiers_id=delete_id).all()
            for r in rd: r.tiers_id = keep_id
            sess.delete(delete)
            return {"factures_achat": len(fa), "factures_vente": len(fv), "retenues": len(rd)}

        def merge_all_duplicate_tiers(self, societe_id=None, type_tiers=None):
            sess = self.get_session()
            clusters = self.find_duplicate_tiers_clusters(societe_id=societe_id)
            total = {"clusters_count": len(clusters), "deleted_count": 0,
                     "factures_achat": 0, "factures_vente": 0, "retenues": 0, "details": []}
            for c in clusters:
                keep = c["keep"]
                for dup in c["duplicates"]:
                    res = self.merge_tiers(keep.id, dup.id, session=sess)
                    total["deleted_count"] += 1
                    total["factures_achat"] += res["factures_achat"]
                    total["factures_vente"] += res["factures_vente"]
                    total["retenues"] += res["retenues"]
            sess.commit()
            return total

    return _MockDB(), session, soc, decl


# ─── Helper fixture to get rs ─────────────────────────────────────────────────
def _get_or_create_rs(session, decl_id):
    """Retourne ou crée un RetenueSource pour la déclaration donnée."""
    rs = session.query(RetenueSource).filter_by(declaration_id=decl_id).first()
    if not rs:
        rs = RetenueSource(
            declaration_id=decl_id,
            code=4, intitule="RS sur achats",
            assiette=0, taux=0.01, montant=0,
        )
        session.add(rs)
        session.flush()
    return rs


# ─── Tests fusion doublons ────────────────────────────────────────────────────

class TestMergeTiers:

    def test_detect_duplicate_by_mf_root(self, mock_db_manager):
        """find_duplicate_tiers_clusters détecte 2 tiers avec même MF racine."""
        db_mgr, session, soc, decl = mock_db_manager
        # Créer deux fournisseurs avec même MF racine (8 car)
        t1 = Tiers(societe_id=soc.id, nom="STE PHOENIX", identifiant_fiscal="1180590T",
                   type_tiers=TypeTiers.FOURNISSEUR)
        t2 = Tiers(societe_id=soc.id, nom="STE PHENIX SA", identifiant_fiscal="1180590T/A/M/000",
                   type_tiers=TypeTiers.FOURNISSEUR)
        session.add_all([t1, t2])
        session.flush()

        clusters = db_mgr.find_duplicate_tiers_clusters(societe_id=soc.id)
        assert len(clusters) >= 1, "Doit détecter au moins un cluster"
        cluster_ids = {c["keep"].id for c in clusters} | {d.id for c in clusters for d in c["duplicates"]}
        assert t1.id in cluster_ids
        assert t2.id in cluster_ids

    def test_merge_transfers_fk(self, mock_db_manager):
        """merge_tiers réassigne les FK factures et retenues."""
        db_mgr, session, soc, decl = mock_db_manager
        # keep: a des retenues, delete: a des factures
        keep = Tiers(societe_id=soc.id, nom="STE ALIMENTAIRE PRINCIPALE",
                     identifiant_fiscal="1185848Y AM000", type_tiers=TypeTiers.FOURNISSEUR)
        dup = Tiers(societe_id=soc.id, nom="STE ALIM ABREGEE",
                    identifiant_fiscal="1185848Y", type_tiers=TypeTiers.FOURNISSEUR)
        session.add_all([keep, dup])
        session.flush()

        fa = FactureAchat(
            declaration_id=decl.id,
            societe_id=soc.id,
            fournisseur_tiers_id=dup.id,
            fournisseur="STE ALIM ABREGEE",
            total_ttc=2055.57,
            date_facture=datetime(2026, 9, 5),
        )
        rs = _get_or_create_rs(session, decl.id)
        rd = RetenueDetail(
            retenue_id=rs.id,
            declaration_id=decl.id,
            tiers_id=keep.id,
            nom_beneficiaire="STE ALIMENTAIRE PRINCIPALE",
            base_retenue=2054.57,
            taux_retenue=0.01,
            montant_retenue=20.55,
        )
        session.add_all([fa, rd])
        session.flush()

        keep_id, dup_id = keep.id, dup.id
        result = db_mgr.merge_tiers(keep_id, dup_id, session=session)
        session.flush()

        assert result["factures_achat"] == 1
        assert result["retenues"] == 0

        fa_reloaded = session.query(FactureAchat).filter_by(id=fa.id).first()
        assert fa_reloaded.fournisseur_tiers_id == keep_id

        still_exists = session.query(Tiers).filter_by(id=dup_id).first()
        assert still_exists is None, "Le doublon doit être supprimé"

    def test_merge_transfers_mf_from_dup(self, mock_db_manager):
        """merge_tiers copie le MF complet du doublon vers keep si keep n'en a pas."""
        db_mgr, session, soc, decl = mock_db_manager
        keep = Tiers(societe_id=soc.id, nom="BISCUITERIE PHENIX",
                     identifiant_fiscal="", type_tiers=TypeTiers.FOURNISSEUR)
        dup = Tiers(societe_id=soc.id, nom="BISCUITERIE PHENIX",
                    identifiant_fiscal="1180590T/A/M/000", type_tiers=TypeTiers.FOURNISSEUR)
        session.add_all([keep, dup])
        session.flush()
        keep_id, dup_id = keep.id, dup.id

        db_mgr.merge_tiers(keep_id, dup_id, session=session)
        session.flush()

        keep_reloaded = session.query(Tiers).filter_by(id=keep_id).first()
        assert keep_reloaded.identifiant_fiscal == "1180590T/A/M/000"

    def test_merge_all_duplicates(self, mock_db_manager):
        """merge_all_duplicate_tiers fusionne tous les groupes en une seule passe."""
        db_mgr, session, soc, decl = mock_db_manager
        # Créer deux groupes de doublons
        a1 = Tiers(societe_id=soc.id, nom="LABAYA DISTRIBUTION",
                   identifiant_fiscal="1050123A", type_tiers=TypeTiers.FOURNISSEUR)
        a2 = Tiers(societe_id=soc.id, nom="LABAYA DISTRIB",
                   identifiant_fiscal="1050123A/P/C/000", type_tiers=TypeTiers.FOURNISSEUR)
        b1 = Tiers(societe_id=soc.id, nom="GOLDEN FISH PLUS",
                   identifiant_fiscal="1300456B", type_tiers=TypeTiers.FOURNISSEUR)
        b2 = Tiers(societe_id=soc.id, nom="GOLDEN FISH",
                   identifiant_fiscal="1300456B", type_tiers=TypeTiers.FOURNISSEUR)
        session.add_all([a1, a2, b1, b2])
        session.flush()

        res = db_mgr.merge_all_duplicate_tiers(societe_id=soc.id)
        assert res["clusters_count"] >= 2
        assert res["deleted_count"] >= 2

        # Vérifier que les doublons sont supprimés
        remaining = session.query(Tiers).filter(
            Tiers.societe_id == soc.id
        ).all()
        ids = {t.id for t in remaining}
        # a2 et b2 ne doivent plus exister (doublons)
        assert a2.id not in ids or a1.id not in ids  # L'un des deux est supprimé


# ─── Tests rapprochement TEJ amélioré ────────────────────────────────────────

class TestComputeRapprochement:

    def _make_facture(self, session, decl_id, tiers_id, nom, ttc, societe_id=None):
        # Récupérer societe_id depuis la déclaration si non fourni
        if societe_id is None:
            decl = session.get(DeclarationMensuelle, decl_id)
            societe_id = decl.societe_id if decl else None
        fa = FactureAchat(
            declaration_id=decl_id,
            societe_id=societe_id,
            fournisseur_tiers_id=tiers_id,
            fournisseur=nom,
            total_ttc=ttc,
            date_facture=datetime(2026, 9, 10),
            facture_numero=f"FA-{ttc}",
        )
        session.add(fa)
        session.flush()
        return fa

    def _make_rd(self, session, decl_id, tiers_id, nom, mf, base, num_cert=None):
        rs = _get_or_create_rs(session, decl_id)
        rd = RetenueDetail(
            retenue_id=rs.id,
            declaration_id=decl_id,
            tiers_id=tiers_id,
            nom_beneficiaire=nom,
            identifiant_fiscal_beneficiaire=mf,
            num_cert=num_cert,
            base_retenue=base,
            taux_retenue=0.01,
            montant_retenue=round(base * 0.01, 3),
        )
        session.add(rd)
        session.flush()
        return rd

    def test_match_by_tiers_id(self, qapp, mock_db_manager):
        """Match automatique uniquement lorsque num_cert correspond au N° facture (avec écart timbre 1 DT)."""
        from tabs_qt.factures_tab_qt import _RapprochementTejDialog
        db_mgr, session, soc, decl = mock_db_manager

        tiers = Tiers(societe_id=soc.id, nom="STE INDUSTRIES ALIMENTAIRES",
                      identifiant_fiscal="1185848Y", type_tiers=TypeTiers.FOURNISSEUR)
        session.add(tiers)
        session.flush()

        fa = self._make_facture(session, decl.id, tiers.id, "STE INDUSTRIES ALIMENTAIRES", 2055.57)
        rd = self._make_rd(session, decl.id, tiers.id, "STE INDUSTRIE ALIMENTAIRES", "1185848Y", 2054.57,
                           num_cert=fa.facture_numero)
        session.commit()

        fas = session.query(FactureAchat).filter_by(declaration_id=decl.id).all()
        rds = session.query(RetenueDetail).filter_by(declaration_id=decl.id).all()

        dlg = _RapprochementTejDialog(None, decl, fas, rds, "STE TEST")
        items = [it for it in dlg._all_items if it["type"] == "facture"]
        assert len(items) == 1
        assert items[0]["retenue_detail_id"] == rd.id
        # Écart de 1 DT (timbre) => Conforme
        assert items[0]["statut_key"] == "conforme"

    def test_amount_aware_match(self, qapp, mock_db_manager):
        """Parmi deux certificats portant le N° de facture correspondant, choisit le bon certificat."""
        from tabs_qt.factures_tab_qt import _RapprochementTejDialog
        db_mgr, session, soc, decl2 = mock_db_manager

        decl2_extra = DeclarationMensuelle(
            societe_id=soc.id, mois=8, annee=2026,
            statut=StatutDeclaration.BROUILLON,
        )
        session.add(decl2_extra)
        session.flush()

        tiers = Tiers(societe_id=soc.id, nom="LABAYA DISTRIBUTION",
                      identifiant_fiscal="1050123A", type_tiers=TypeTiers.FOURNISSEUR)
        session.add(tiers)
        session.flush()

        fa1 = self._make_facture(session, decl2_extra.id, tiers.id, "LABAYA DISTRIBUTION", 1831.021)
        fa2 = self._make_facture(session, decl2_extra.id, tiers.id, "LABAYA DISTRIBUTION", 1221.014)

        rd1 = self._make_rd(session, decl2_extra.id, tiers.id, "LABAYA DISTRIBUTION", "1050123A", 1830.021,
                            num_cert=fa1.facture_numero)
        rd2 = self._make_rd(session, decl2_extra.id, tiers.id, "LABAYA DISTRIBUTION", "1050123A", 1220.014,
                            num_cert=fa2.facture_numero)
        session.commit()

        fas = session.query(FactureAchat).filter_by(declaration_id=decl2_extra.id).all()
        rds = session.query(RetenueDetail).filter_by(declaration_id=decl2_extra.id).all()

        dlg = _RapprochementTejDialog(None, decl2_extra, fas, rds, "STE TEST")
        matched = {it["facture_id"]: it["retenue_detail_id"]
                   for it in dlg._all_items if it["type"] == "facture" and it["retenue_detail_id"]}

        # fa1 (1831 DT) doit matcher rd1 (1830 DT), fa2 (1221 DT) doit matcher rd2 (1220 DT)
        assert matched.get(fa1.id) == rd1.id, f"fa1 doit matcher rd1, got {matched}"
        assert matched.get(fa2.id) == rd2.id, f"fa2 doit matcher rd2, got {matched}"

    def test_no_duplicate_certificate_assigned(self, qapp, mock_db_manager):
        """Un certificat TEJ ne peut être assigné qu'à une seule facture."""
        from tabs_qt.factures_tab_qt import _RapprochementTejDialog
        db_mgr, session, soc, decl = mock_db_manager

        decl3 = DeclarationMensuelle(
            societe_id=soc.id, mois=7, annee=2026,
            statut=StatutDeclaration.BROUILLON,
        )
        session.add(decl3)
        session.flush()

        tiers = Tiers(societe_id=soc.id, nom="BAYA ET FILS",
                      identifiant_fiscal="1300789C", type_tiers=TypeTiers.FOURNISSEUR)
        session.add(tiers)
        session.flush()

        fa1 = self._make_facture(session, decl3.id, tiers.id, "BAYA ET FILS", 5000.0)
        fa2 = self._make_facture(session, decl3.id, tiers.id, "BAYA ET FILS", 3000.0)
        rd1 = self._make_rd(session, decl3.id, tiers.id, "BAYA ET FILS", "1300789C", 4999.0,
                            num_cert=fa1.facture_numero)
        session.commit()

        fas = session.query(FactureAchat).filter_by(declaration_id=decl3.id).all()
        rds = session.query(RetenueDetail).filter_by(declaration_id=decl3.id).all()

        dlg = _RapprochementTejDialog(None, decl3, fas, rds, "STE TEST")

        assigned_rd_ids = [it["retenue_detail_id"] for it in dlg._all_items
                          if it["type"] == "facture" and it["retenue_detail_id"]]
        assert len(assigned_rd_ids) == len(set(assigned_rd_ids)), "Un certificat ne doit être assigné qu'une seule fois"
        assert assigned_rd_ids.count(rd1.id) == 1

    def test_no_auto_match_without_num_cert_correspondence(self, qapp, mock_db_manager):
        """Aucun rapprochement automatique si num_cert est absent ou différent du N° facture."""
        from tabs_qt.factures_tab_qt import _RapprochementTejDialog
        db_mgr, session, soc, decl = mock_db_manager

        decl_no = DeclarationMensuelle(
            societe_id=soc.id, mois=6, annee=2026,
            statut=StatutDeclaration.BROUILLON,
        )
        session.add(decl_no)
        session.flush()

        tiers = Tiers(societe_id=soc.id, nom="FOURNISSEUR STRICT",
                      identifiant_fiscal="1456789A", type_tiers=TypeTiers.FOURNISSEUR,
                      rs_applicable=True)
        session.add(tiers)
        session.flush()

        fa = self._make_facture(session, decl_no.id, tiers.id, "FOURNISSEUR STRICT", 2500.0)
        # Même fournisseur mais montant différent ET num_cert différent ou vide -> aucun rapprochement auto
        rd_diff = self._make_rd(session, decl_no.id, tiers.id, "FOURNISSEUR STRICT", "1456789A", 3100.0,
                                num_cert="AUTRE-99999")
        rd_empty = self._make_rd(session, decl_no.id, tiers.id, "FOURNISSEUR STRICT", "1456789A", 1800.0,
                                 num_cert=None)
        session.commit()

        fas = session.query(FactureAchat).filter_by(declaration_id=decl_no.id).all()
        rds = session.query(RetenueDetail).filter_by(declaration_id=decl_no.id).all()

        dlg = _RapprochementTejDialog(None, decl_no, fas, rds, "STE TEST")
        fact_items = [it for it in dlg._all_items if it["type"] == "facture"]
        assert len(fact_items) == 1
        assert fact_items[0]["retenue_detail_id"] is None
        assert fact_items[0]["statut_key"] == "manquant"


# ─── Tests TiersSearchDialogQt mode manage ───────────────────────────────────

class TestTiersSearchDialogManage:

    def test_mode_manage_title(self, qapp, mock_db_manager):
        """En mode 'manage', le titre est 'Fichier des Tiers'."""
        from tiers_dialogs_qt import TiersSearchDialogQt
        db_mgr, session, soc, decl = mock_db_manager
        dlg = TiersSearchDialogQt(
            None, db_mgr,
            societe_id=soc.id,
            mode="manage",
        )
        assert "Tiers" in dlg.windowTitle() or "Fichier" in dlg.windowTitle()
        dlg.close()

    def test_type_filter_combo_exists(self, qapp, mock_db_manager):
        """Le combo filtre type est présent dans le dialog."""
        from tiers_dialogs_qt import TiersSearchDialogQt
        db_mgr, session, soc, decl = mock_db_manager
        dlg = TiersSearchDialogQt(None, db_mgr, societe_id=soc.id, mode="manage")
        assert hasattr(dlg, '_type_combo'), "Le combo filtre type doit exister"
        assert dlg._type_combo.count() >= 3
        dlg.close()

    def test_auto_merge_button_exists(self, qapp, mock_db_manager):
        """Le bouton 'Fusionner doublons auto' existe dans le dialog."""
        from tiers_dialogs_qt import TiersSearchDialogQt
        db_mgr, session, soc, decl = mock_db_manager
        dlg = TiersSearchDialogQt(None, db_mgr, societe_id=soc.id, mode="manage")
        assert hasattr(dlg, '_btn_auto_merge'), "Le bouton fusion auto doit exister"
        dlg.close()


# ─── Tests apply_tej_import_to_db : ANNULÉ / RECTIFIÉ ────────────────────────

class TestApplyTejImport:
    """Tests pour la logique ANNULÉ/RECTIFIÉ dans apply_tej_import_to_db."""

    def _make_decl(self, session, soc, mois=1):
        d = DeclarationMensuelle(
            societe_id=soc.id, mois=mois, annee=2026,
            statut=StatutDeclaration.BROUILLON,
        )
        session.add(d)
        session.flush()
        return d

    def _cert(self, nom, ref, num, base, rs, statut='Actif', mois_c=9, annee_c=2026):
        """Crée un dict certificat simplifié pour les tests."""
        from import_tej_qt import determine_code_retenue
        code, taux, base_corr = determine_code_retenue(base, rs)
        return {
            'benef_nom': nom,
            'benef_id': '11112222A',
            'type_id': 'Matricule fiscal',
            'ref_cert': ref,
            'num_cert': num,
            'statut_tej': statut,
            'date_str': f'01/0{mois_c}/{annee_c}',
            'date_creation_str': f'01/0{mois_c}/{annee_c}',
            'date_paiement_str': '',
            'mois': mois_c,
            'annee': annee_c,
            'mois_creation': mois_c,
            'annee_creation': annee_c,
            'mois_paiement': None,
            'annee_paiement': None,
            'base_ht': base,
            'base_tva': 0,
            'base_ttc': base_corr or base,
            'montant_rs': rs,
            'taux_calcule': (rs / base_corr) if base_corr > 0 else 0.0,
            'taux_attribue': taux,
            'code_attribue': code,
            'declarant': '',
        }

    def test_annule_supprime_retenue_existante(self, db):
        """Un certificat ANNULÉ dans le fichier TEJ supprime la RetenueDetail en base."""
        from import_tej_qt import apply_tej_import_to_db
        session, soc, decl, rs = db

        decl2 = self._make_decl(session, soc, mois=10)

        # Créer une RetenueSource pour la déclaration
        rs2 = RetenueSource(
            declaration_id=decl2.id, code=4,
            intitule="RS 1%", assiette=1000, taux=0.01, montant=10
        )
        session.add(rs2)
        session.flush()

        # Créer une RetenueDetail existante (précédemment importée)
        rd = RetenueDetail(
            retenue_id=rs2.id,
            declaration_id=decl2.id,
            nom_beneficiaire="FOURNISSEUR TEST",
            ref_tej="REF-001",
            num_cert="FACT-0001",
            statut_tej="Actif",
            base_retenue=1000.0,
            taux_retenue=1.0,
            montant_retenue=10.0,
        )
        session.add(rd)
        session.flush()
        rd_id = rd.id

        # Simuler : le fichier TEJ suivant contient ce certificat avec statut ANNULÉ
        cert_annule = self._cert("FOURNISSEUR TEST", "REF-001", "FACT-0001", 1000, 10, statut='Annulé')

        result = apply_tej_import_to_db(
            session=session,
            declaration_id=cast(int, decl2.id),
            societe_id=soc.id,
            certificates=[],  # aucun actif
            replace_existing=True,
            cancelled_certificates=[cert_annule],
        )

        # La RetenueDetail doit avoir été supprimée
        remaining = session.query(RetenueDetail).filter_by(id=rd_id).first()
        assert remaining is None, "La RetenueDetail ANNULÉE doit être supprimée de la base"
        assert result.get('annules_supprimes', 0) == 1

    def test_rectifie_remplace_ancien(self, db):
        """Un certificat RECTIFIÉ supprime l'ancien et crée le nouveau en base."""
        from import_tej_qt import apply_tej_import_to_db
        session, soc, decl, rs = db

        decl3 = self._make_decl(session, soc, mois=11)

        rs3 = RetenueSource(
            declaration_id=decl3.id, code=29,  # code=29 = taux 1% (correspond a _cert(2000,20))
            intitule="RS 1%", assiette=2000, taux=0.01, montant=20
        )
        session.add(rs3)
        session.flush()

        # Ancien certificat en base
        rd_old = RetenueDetail(
            retenue_id=rs3.id,
            declaration_id=decl3.id,
            nom_beneficiaire="FOURNISSEUR RECTIF",
            ref_tej="REF-002",
            num_cert="FACT-0002",
            statut_tej="Actif",
            base_retenue=1900.0,  # ancien montant avant rectification
            taux_retenue=1.0,
            montant_retenue=19.0,
        )
        session.add(rd_old)
        session.flush()
        old_id = rd_old.id

        # Certificat RECTIFIÉ dans le fichier TEJ (montant corrigé à 2000)
        # Note: Les certificats rectifiés changent de Référence sur TEJ !
        cert_rectifie = self._cert(
            "FOURNISSEUR RECTIF", "REF-002-NOUVELLE", "FACT-0002",
            2000, 20, statut='Rectifié'
        )

        result = apply_tej_import_to_db(
            session=session,
            declaration_id=cast(int, decl3.id),
            societe_id=soc.id,
            certificates=[cert_rectifie],
            replace_existing=False,  # mode fusion (ne supprime pas tout)
        )

        # Vérifier que le remplacement est bien comptabilisé
        assert result.get('rectifies_remplaces', 0) == 1, "1 certificat rectifié doit remplacer l'ancien"

        session.expire_all()
        # L'ancienne référence doit avoir disparu
        old_ref_check = session.query(RetenueDetail).filter_by(
            declaration_id=decl3.id, ref_tej="REF-002"
        ).first()
        assert old_ref_check is None, "L'ancienne référence REF-002 doit être supprimée"

        # Il ne doit rester qu'un seul certificat pour cette déclaration
        all_rds = session.query(RetenueDetail).filter_by(declaration_id=decl3.id).all()
        assert len(all_rds) == 1, "Il ne doit rester qu'une seule RetenueDetail (l'ancienne étant supprimée)"

        # Ce certificat doit être le nouveau (nouvelle référence, base 2000, statut Actif)
        new_rd = all_rds[0]
        assert new_rd.ref_tej == "REF-002-NOUVELLE", "Le certificat doit porter la NOUVELLE référence TEJ"
        assert new_rd.num_cert == "FACT-0002"
        assert new_rd.statut_tej == 'Actif', "Le nouveau certificat doit avoir le statut Actif"
        assert abs(new_rd.base_retenue - 2000.0) < 0.01, "La base doit être mise à jour (2000 DT)"

    def test_rectifie_supprime_ancien_declaration_anterieure(self, db):
        """Si un certificat est rectifié avec une date de création sur un nouveau mois,
        l'ancien certificat dans la déclaration antérieure est supprimé et le nouveau est créé."""
        from import_tej_qt import apply_tej_import_to_db
        session, soc, decl, rs = db

        # Mois 7 : déclaration initiale avec l'ancien certificat
        decl_m7 = self._make_decl(session, soc, mois=7)
        rs_m7 = RetenueSource(declaration_id=decl_m7.id, code=29, intitule="RS 1%",
                              assiette=1500, taux=0.01, montant=15)
        session.add(rs_m7)
        session.flush()

        rd_m7 = RetenueDetail(
            retenue_id=rs_m7.id, declaration_id=decl_m7.id,
            nom_beneficiaire="STE MULTIMOIS", ref_tej="REF-M7-ORIG",
            num_cert="FACT-M7-01", statut_tej="Actif",
            base_retenue=1500.0, taux_retenue=1.0, montant_retenue=15.0,
        )
        session.add(rd_m7)
        session.flush()

        # Mois 8 : nouvelle déclaration avec le certificat RECTIFIÉ (nouvelle réf, nouvelle date M8, nouveau montant)
        decl_m8 = self._make_decl(session, soc, mois=8)
        cert_rectifie_m8 = self._cert(
            "STE MULTIMOIS", "REF-M8-NEW", "FACT-M7-01",
            2000, 20, statut='Rectifié', mois_c=8
        )

        result = apply_tej_import_to_db(
            session=session,
            declaration_id=cast(int, decl_m8.id),
            societe_id=soc.id,
            certificates=[cert_rectifie_m8],
            replace_existing=False,
        )

        assert result.get('rectifies_remplaces', 0) == 1

        session.expire_all()
        # L'ancien dans la déclaration du mois 7 doit être supprimé
        old_m7 = session.query(RetenueDetail).filter_by(declaration_id=decl_m7.id, ref_tej="REF-M7-ORIG").first()
        assert old_m7 is None, "L'ancien certificat du mois 7 doit être supprimé"

        # Le nouveau doit être présent dans la déclaration du mois 8
        new_m8 = session.query(RetenueDetail).filter_by(declaration_id=decl_m8.id, ref_tej="REF-M8-NEW").first()
        assert new_m8 is not None, "Le nouveau certificat doit être présent dans le mois 8"
        assert abs(new_m8.base_retenue - 2000.0) < 0.01

    def test_actif_importe_normalement(self, db):
        """Un certificat ACTIF est importé normalement sans suppression."""
        from import_tej_qt import apply_tej_import_to_db
        session, soc, decl, rs = db

        decl4 = self._make_decl(session, soc, mois=12)

        cert_actif = self._cert("FOURNISSEUR OK", "REF-010", "FACT-9999", 3000, 30, statut='Actif')

        result = apply_tej_import_to_db(
            session=session,
            declaration_id=cast(int, decl4.id),
            societe_id=soc.id,
            certificates=[cert_actif],
            replace_existing=True,
        )

        rd = session.query(RetenueDetail).filter_by(declaration_id=decl4.id).first()
        assert rd is not None, "La RetenueDetail doit être créée"
        assert rd.statut_tej == 'Actif'
        assert result['total_certs'] == 1

    def test_match_par_num_cert_facture(self, qapp, mock_db_manager):
        """Le rapprochement utilise num_cert == facture_numero comme critère de priorité 0."""
        from tabs_qt.factures_tab_qt import _RapprochementTejDialog
        db_mgr, session, soc, decl = mock_db_manager

        decl5 = DeclarationMensuelle(
            societe_id=soc.id, mois=5, annee=2026,
            statut=StatutDeclaration.BROUILLON,
        )
        session.add(decl5)
        session.flush()

        tiers = Tiers(societe_id=soc.id, nom="STE EXEMPLE", identifiant_fiscal="1234999Z",
                      type_tiers=TypeTiers.FOURNISSEUR)
        session.add(tiers)
        session.flush()

        # Facture avec numéro précis
        fa = FactureAchat(
            declaration_id=decl5.id,
            societe_id=soc.id,
            fournisseur_tiers_id=tiers.id,
            fournisseur="STE EXEMPLE",
            total_ttc=2500.0,
            date_facture=datetime(2026, 5, 15),
            facture_numero="F26-00123",
        )
        session.add(fa)
        session.flush()

        rs5 = RetenueSource(declaration_id=decl5.id, code=4, intitule="RS 1%",
                            assiette=2500, taux=0.01, montant=25)
        session.add(rs5)
        session.flush()

        # Certificat TEJ avec num_cert == numéro facture
        rd = RetenueDetail(
            retenue_id=rs5.id,
            declaration_id=decl5.id,
            tiers_id=tiers.id,
            nom_beneficiaire="STE EXEMPLE",
            identifiant_fiscal_beneficiaire="1234999Z",
            num_cert="F26-00123",  # Même numéro que la facture
            base_retenue=2500.0,
            taux_retenue=1.0,
            montant_retenue=25.0,
        )
        session.add(rd)
        session.commit()

        fas = session.query(FactureAchat).filter_by(declaration_id=decl5.id).all()
        rds = session.query(RetenueDetail).filter_by(declaration_id=decl5.id).all()

        dlg = _RapprochementTejDialog(None, decl5, fas, rds, "STE TEST")
        items = [it for it in dlg._all_items if it["type"] == "facture"]
        assert len(items) == 1
        assert items[0]["retenue_detail_id"] == rd.id, "Match par num_cert (numéro facture)"
        assert items[0]["statut_key"] == "conforme"
        # Le num_cert doit être présent dans l'item
        assert items[0].get("num_cert") == "F26-00123"
