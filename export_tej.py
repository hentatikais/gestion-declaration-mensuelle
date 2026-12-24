# -*- coding: utf-8 -*-
# export_tej.py
"""
Module d'exportation des certificats de retenue à la source au format officiel TEJ (XML).
========================================================================================
Conforme au cahier des charges officiel de la plateforme TEJ (Ministère des Finances) :
"CAHIER DES CHARGES RELATIF AU DEPOT DE FICHIER DES CERTIFICATS DE RETENUES A LA SOURCE"
(Version Schéma 1.0 — Septembre 2026).

Fonctionnalités :
  - Génération de la structure XML complète <DeclarationsRS VersionSchema="1.0">
  - Bloc <Declarant> : Identification par Matricule Fiscal (7 chiffres + 1 clé) et Catégorie (PM / PP)
  - Bloc <ReferenceDeclaration> : Acte de dépôt (0: Initial, 1: Rectificatif), Année et Mois (01..12)
  - Bloc <AjouterCertificats> :
      * Regroupement des retenues par bénéficiaire (certificat unique ou multi-opérations)
      * Identification du bénéficiaire : Matricule Fiscal, CIN ou Passeport
      * Normalisation et nettoyage des chaînes selon les contraintes TEJ (interdiction de certains caractères)
      * Encodage des montants en millimes (entiers arrondis, ex: 100.000 DT -> 100000)
      * Mappage automatique des codes de retenue DGI vers les balises IdTypeOperation (RS1_... à RS11_...)
      * Gestion des taxes additionnelles (RSTVA25, RSTVA100)
      * Totaux de contrôle par certificat
  - Interface interactive PyQt6 / PySide6 (TejExportDialog) avec prévisualisation et validation.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import unicodedata
import webbrowser
import xml.etree.ElementTree as ET
from datetime import datetime, date
from typing import Any, Dict, List, Optional, Tuple
from xml.dom import minidom

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QDialog, QWidget, QFrame, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel,
    QPushButton, QRadioButton, QButtonGroup, QTableWidget, QTableWidgetItem,
    QHeaderView, QTextEdit, QFileDialog, QMessageBox, QGroupBox, QTabWidget,
    QProgressBar, QSplitter, QCheckBox, QDoubleSpinBox, QAbstractItemView,
    QLineEdit, QComboBox
)

from constants import CODES_RETENUES, MOIS_NOMS
from msgbox_qt import styled_critical, styled_info, styled_question, styled_warning
from theme_qt import COLORS
from utils_math import near_zero

logger = logging.getLogger(__name__)

# ── Mappage officiel des codes DGI / taux vers IdTypeOperation TEJ ──────────
# Selon Cahier des charges TEJ (pages 37 à 45)
DGI_TO_TEJ_OPERATION: Dict[int, str] = {
    # Loyers (Art. 52 CIRPPIS : 10% immeubles/fonds de commerce ; 5% hôtels)
    4:  "RS1_000002",  # Loyers servis aux personnes physiques (Code DGI 4, 10%)
    5:  "RS1_000002",  # Loyers servis aux personnes morales (Code DGI 5, 10%)
    11: "RS1_000001",  # Loyers d'hôtels (Code DGI 11, 5%)
    # Rémunérations activités non commerciales (Honoraires, commissions...)
    8:  "RS2_000001",  # Honoraires BNC forfait d'assiette (10%)
    9:  "RS2_000002",  # Honoraires BNC régime réel résidents établis (3%)
    10: "RS2_000004",  # Rémunérations artistes / créateurs (5%)
    # Revenus de capitaux mobiliers
    14: "RS3_000001",  # Revenus capitaux mobiliers soumis (20%)
    15: "RS3_000002",  # Revenus capitaux mobiliers non soumis (25%)
    # Cessions valeurs mobilières
    16: "RS4_000001",  # Plus-value cession actions / parts (15%)
    # Dividendes
    17: "RS5_000001",  # Dividendes personnes physiques résidentes (10%)
    # Cessions fonds de commerce / immeubles
    18: "RS6_000001",  # Cession fonds de commerce (2.5%)
    19: "RS6_000002",  # Cession immeubles personnes résidentes (2.5%)
    # Acquisitions de marchandises, matériel, équipements et services (>= 1000 DT TTC)
    29: "RS7_000002",  # Achats >= 1000 D auprès de sociétés à l'IS au taux de 15% (taux 1.0%)
    30: "RS7_000003",  # Achats >= 1000 D auprès de sociétés à l'IS au taux de 10% (taux 0.5%)
    32: "RS7_000001",  # Achats >= 1000 D auprès des personnes au taux autre que 15% et 10% (taux 1.5%)
    # Jetons de présence
    12: "RS8_000001",  # Jetons de présence / tantièmes résidents (20%)
    # Rémunérations non-résidents
    35: "RS9_000001",  # Rémunérations servies à des non-résidents non établis (15%)
    # Traitements, salaires, travail occasionnel
    24: "RS10_000004", # Rémunérations travail occasionnel / accidentel (15%)
    # Jeux de pari et loterie
    25: "RS11_000001", # Jeux et loteries (25%)
}

# Fallback basé sur le taux appliqué si le code DGI n'est pas direct
TAUX_TO_TEJ_OPERATION = [
    (0.005, "RS7_000003"),  # 0.5%
    (0.010, "RS7_000002"),  # 1.0%
    (0.015, "RS7_000001"),  # 1.5%
    (0.025, "RS6_000001"),  # 2.5%
    (0.030, "RS2_000002"),  # 3.0%
    (0.050, "RS2_000004"),  # 5.0%
    (0.100, "RS2_000001"),  # 10.0%
    (0.150, "RS10_000004"), # 15.0%
    (0.200, "RS3_000001"),  # 20.0%
    (0.250, "RS3_000002"),  # 25.0%
]


def sanitize_tej_text(val: Any, max_len: int = 150) -> str:
    """Nettoie une chaîne de texte selon les restrictions strictes du cahier des charges TEJ :
    - Retrait des caractères interdits (&, <, >, ;, *, etc.)
    - Suppression des caractères de contrôle et balises
    - Normalisation des espaces
    """
    if val is None:
        return ""
    s = str(val).strip()
    if not s:
        return ""

    # Normalisation Unicode pour retirer les accents si nécessaire ou garder lisible
    nfkd = unicodedata.normalize('NFKD', s)
    no_accents = "".join(c for c in nfkd if not unicodedata.combining(c))

    # Supprimer les caractères strictement interdits par le CDC TEJ (page 64)
    # L'utilisation de ;, *, &, --, /*, &#, 'OR, 'AND est interdite
    forbidden_pattern = re.compile(r"[;*&<>'\"/\\]|--|/\*|&#", re.IGNORECASE)
    cleaned = forbidden_pattern.sub(" ", no_accents)

    # Réduire les espaces multiples
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:max_len]


def sanitize_tej_ref(
    val: Any,
    fallback: str = "CERT",
    used_refs: Optional[set] = None,
    max_len: int = 15,
) -> str:
    """Normalise une référence certificat TEJ (<Ref_certif_chez_declarant>).
    La plateforme DGI TEJ impose strictement 15 caractères maximum.
    """
    cleaned = sanitize_tej_text(val, max_len=50)
    if not cleaned:
        cleaned = sanitize_tej_text(fallback, max_len=max_len) or "CERT"
    if len(cleaned) > max_len:
        # 1. Retirer d'abord les espaces (ex: 'CR4342026 338857' -> 'CR4342026338857' = 15 car.)
        compact = cleaned.replace(" ", "")
        # 2. Si encore > 15 car., retirer aussi les tirets pour préserver les chiffres finaux
        #    (ex: 'FCT-GFP-26-05541' -> 'FCTGFP2605541' = 13 car.)
        if len(compact) > max_len:
            compact = compact.replace("-", "")
        cleaned = compact[:max_len]
    if used_refs is not None:
        base_ref = cleaned
        suffix = 2
        while cleaned in used_refs:
            tag = f"-{suffix}"
            cleaned = f"{base_ref[:max_len - len(tag)]}{tag}"
            suffix += 1
        used_refs.add(cleaned)
    return cleaned


def _infer_purchase_code_for_taux(
    taux_dec: float,
    current_code: Optional[int] = None,
    allow_loyer: bool = False,
) -> int:
    """Détermine le code DGI cohérent avec un taux RS décimal sur facture d'achat.

    Évite qu'un code de loyer (1, 4, 5, 11) ou un ancien code (ex. 32 à 1.5%) soit
    conservé lorsqu'une facture d'achat porte un autre taux (ex. 1% -> Case 29).
    """
    t_norm = float(taux_dec or 0.0)
    if t_norm > 0.5:
        t_norm = t_norm / 100.0
    code_cur: Optional[int] = current_code

    if not allow_loyer and code_cur in (1, 3, 4, 5, 11):
        code_cur = None

    expected_rates = {
        30: 0.005,
        29: 0.010,
        32: 0.015,
        9: 0.030,
        10: 0.050,
        8: 0.100,
        24: 0.150,
        14: 0.200,
        33: 0.250,
    }
    if code_cur in expected_rates and abs(t_norm - expected_rates[code_cur]) <= 0.0025:
        return code_cur

    if abs(t_norm - 0.005) <= 0.0020:
        return 30
    if abs(t_norm - 0.010) <= 0.0020:
        return 29
    if abs(t_norm - 0.015) <= 0.0030:
        return 32
    if abs(t_norm - 0.030) <= 0.0050:
        return 9
    if abs(t_norm - 0.050) <= 0.0080:
        return 10 if (allow_loyer is False or code_cur != 11) else 11
    if abs(t_norm - 0.100) <= 0.0150:
        return code_cur if (allow_loyer and code_cur in (4, 5)) else 8
    if abs(t_norm - 0.150) <= 0.0150:
        return 24
    if abs(t_norm - 0.200) <= 0.0200:
        return 14
    if abs(t_norm - 0.250) <= 0.0300:
        return 33
    return code_cur if code_cur is not None else 32


def _compute_tej_operation_millimes(
    ht_val: float,
    taux_tva_val: float,
    taux_rs_val: float,
    is_rs_tva: bool = False,
) -> Tuple[int, int, int, int, int, int]:
    """Calcule les montants d'une balise <Operation> en millimes entiers conformes TEJ (DGI) :
      - MontantTVA = (MontantHT * TauxTVA) // 100  (troncature exacte TEJ)
      - MontantTTC = MontantHT + MontantTVA        (égalité exacte exigée par TEJ)
      - MontantRS  = int(MontantTVA * taux_rs) si code 33 (RS sur TVA), sinon int(MontantTTC * taux_rs)
      - MontantNetServi = MontantTTC - MontantRS
    """
    ht_mm = to_millimes(ht_val)
    taux_tva_int = round(float(taux_tva_val or 0.0))
    if taux_tva_int > 0 and ht_mm > 0:
        tva_mm = (ht_mm * taux_tva_int) // 100
        if tva_mm <= 0:
            taux_tva_int = 0
            tva_mm = 0
    else:
        taux_tva_int = 0
        tva_mm = 0
    ttc_mm = ht_mm + tva_mm
    taux_rs = float(taux_rs_val or 0.0)
    base_rs_mm = tva_mm if is_rs_tva else ttc_mm
    rs_mm = int(round(base_rs_mm * taux_rs, 6)) if taux_rs > 0 else 0
    net_mm = ttc_mm - rs_mm
    return ht_mm, taux_tva_int, tva_mm, ttc_mm, rs_mm, net_mm


def parse_matricule_fiscal(raw: Any) -> Tuple[Optional[str], Optional[str]]:
    r"""Extrait le numéro matricule fiscal (7 chiffres) et la clé (1 lettre alphabétique).
    Format officiel : \d{7}[A-Z]
    Ex: '1234567/A/M/000' -> ('1234567A', '1234567')
    Retourne (mf_complet, num_7_chiffres) ou (None, None).
    """
    if not raw:
        return None, None
    s = str(raw).strip().upper()
    digits = re.findall(r"\d", s)
    letters = re.findall(r"[A-Z]", s)

    if len(digits) >= 7 and letters:
        num7 = "".join(digits[:7])
        cle = letters[0]
        return f"{num7}{cle}", num7
    # Alternative : regex directe
    m = re.search(r"(\d{7})\s*([A-Z])", s)
    if m:
        return f"{m.group(1)}{m.group(2)}", m.group(1)
    return None, None


def parse_cin_number(raw: Any) -> Optional[str]:
    """Extrait un numéro de CIN tunisien (8 chiffres)."""
    if not raw:
        return None
    s = re.sub(r"\D", "", str(raw))
    if len(s) == 8:
        return s
    elif 1 <= len(s) < 8:
        return s.zfill(8)
    return None


def to_millimes(val: Any) -> int:
    """Convertit un montant en Dinars (float) en millimes entiers pour TEJ.

    Utilise la troncature vers le bas (int) tout en neutralisant la dérive
    flottante IEEE 754 (ex : 3018.9939999999997 DT -> 3018994 mm et non 3018993).
    """
    if val is None:
        return 0
    try:
        f = float(val)
        # Arrondi à 6 décimales avant troncature : élimine 3018.9939999999997 -> 3018994
        return int(round(f * 1000.0, 6))
    except (ValueError, TypeError):
        return 0


class TejXmlExporter:
    """Générateur de fichier XML officiel pour la plateforme TEJ."""

    def __init__(self, db_manager):
        self.db_manager = db_manager

    def load_invoices_for_tej(
        self,
        declaration_id: int,
        seuil_ttc: float = 1000.0,
        include_under_threshold: bool = True,
        include_previous_months: bool = False,
        force_include_ids: Optional[set[int]] = None,
    ) -> List[Dict[str, Any]]:
        """Charge les factures d'achat de la déclaration pour peupler les retenues TEJ.
        
        Args:
            declaration_id: ID de la déclaration mensuelle
            seuil_ttc: Seuil légal par défaut (1000 DT TTC)
            include_under_threshold: Si True, inclut aussi les factures < 1000 DT
            include_previous_months: Si True, recherche et inclut également les factures d'achat
                                     des mois précédents sans retenue à la source
            
        Returns:
            Liste de dictionnaires représentant chaque facture d'achat et sa retenue calculée.
        """
        from models import DeclarationMensuelle, FactureAchat, Tiers
        from sqlalchemy.orm import joinedload

        invoices: List[Dict[str, Any]] = []
        session = self.db_manager.get_session() if self.db_manager is not None else None if self.db_manager is not None else None
        if not session:
            return invoices

        try:
            decl = session.query(DeclarationMensuelle).filter_by(id=declaration_id).first()
            if not decl:
                return invoices

            # 1. Factures d'achat du mois courant (hors factures d'avoir : pas de certificat RS positif sur un avoir)
            from sqlalchemy import or_
            from models import RetenueDetail

            # Indexer les retenues déjà saisies pour cette société (mois courant vs autres mois)
            rd_cur_by_id: Dict[int, Any] = {}
            rd_cur_by_fac: Dict[int, Any] = {}
            rd_cur_by_num: Dict[str, Any] = {}
            rd_other_by_id: Dict[int, Tuple[Any, str]] = {}
            rd_other_by_fac: Dict[int, Tuple[Any, str]] = {}
            rd_other_by_num: Dict[str, Tuple[Any, str]] = {}
            if decl.societe_id:
                rd_rows = (
                    session.query(RetenueDetail, DeclarationMensuelle)
                    .join(DeclarationMensuelle, RetenueDetail.declaration_id == DeclarationMensuelle.id)
                    .filter(DeclarationMensuelle.societe_id == decl.societe_id)
                    .all()
                )
                for rd, dm in rd_rows:
                    if getattr(rd, "statut_tej", "Actif") == "Annulé":
                        continue
                    per_rd = f"{dm.mois:02d}/{dm.annee}" if dm.mois and dm.annee else f"Décl #{dm.id}"
                    num_k = (rd.num_cert or "").strip().lower()
                    if rd.declaration_id == declaration_id:
                        rd_cur_by_id[rd.id] = rd
                        if rd.facture_achat_id:
                            rd_cur_by_fac[rd.facture_achat_id] = rd
                        if num_k:
                            rd_cur_by_num[num_k] = rd
                    else:
                        rd_other_by_id[rd.id] = (rd, per_rd)
                        if rd.facture_achat_id:
                            rd_other_by_fac[rd.facture_achat_id] = (rd, per_rd)
                        if num_k:
                            rd_other_by_num[num_k] = (rd, per_rd)

            q = (
                session.query(FactureAchat)
                .options(joinedload(FactureAchat.tiers_fournisseur))
                .filter(
                    FactureAchat.declaration_id == declaration_id,
                    or_(
                        FactureAchat.type_facture.is_(None),
                        ~FactureAchat.type_facture.ilike("avoir%"),
                    ),
                )
                .order_by(FactureAchat.date_facture.asc(), FactureAchat.id.asc())
            )
            factures_current = [(fa, False, f"{decl.mois:02d}/{decl.annee}") for fa in q.all()]
            seen_fa_ids: set[int] = {fa.id for fa, _, _ in factures_current}

            # 1b. Factures d'AUTRES mois dont la retenue a été injectée dans la déclaration courante
            #     (ex: facture d'un mois précédent réglée ce mois via un règlement avec RS)
            rd_cur_ids = list(rd_cur_by_id.keys())
            rd_cur_fac_ids = list(rd_cur_by_fac.keys())
            if rd_cur_ids or rd_cur_fac_ids:
                conds = []
                if rd_cur_ids:
                    conds.append(FactureAchat.retenue_detail_id.in_(rd_cur_ids))
                if rd_cur_fac_ids:
                    conds.append(FactureAchat.id.in_(rd_cur_fac_ids))
                q_regl = (
                    session.query(FactureAchat)
                    .options(joinedload(FactureAchat.tiers_fournisseur), joinedload(FactureAchat.declaration))
                    .filter(
                        FactureAchat.societe_id == decl.societe_id,
                        FactureAchat.declaration_id != declaration_id,
                        or_(*conds),
                        or_(
                            FactureAchat.type_facture.is_(None),
                            ~FactureAchat.type_facture.ilike("avoir%"),
                        ),
                    )
                    .order_by(FactureAchat.date_facture.asc(), FactureAchat.id.asc())
                )
                for fa in q_regl.all():
                    if fa.id in seen_fa_ids:
                        continue
                    seen_fa_ids.add(fa.id)
                    if fa.declaration and fa.declaration.mois and fa.declaration.annee:
                        per_orig = f"{fa.declaration.mois:02d}/{fa.declaration.annee}"
                    elif fa.date_facture and hasattr(fa.date_facture, "strftime"):
                        per_orig = fa.date_facture.strftime("%m/%Y")
                    else:
                        per_orig = "Règlement"
                    factures_current.append((fa, True, per_orig))

            # 2. Factures d'achat des mois précédents sans retenue à la source (si demandé)
            factures_prev = []
            if include_previous_months and decl.societe_id:
                from sqlalchemy import or_, and_
                from models import RetenueDetail

                # Requête des factures déjà liées à un RetenueDetail
                subq_rd_fa = (
                    session.query(RetenueDetail.facture_achat_id)
                    .filter(RetenueDetail.facture_achat_id.isnot(None))
                )

                # Numéros de facture déjà certifiés pour cette société
                existing_cert_nums = set(
                    row[0] for row in (
                        session.query(RetenueDetail.num_cert)
                        .join(DeclarationMensuelle, RetenueDetail.declaration_id == DeclarationMensuelle.id)
                        .filter(DeclarationMensuelle.societe_id == decl.societe_id)
                        .filter(RetenueDetail.num_cert.isnot(None))
                        .all()
                    ) if row[0]
                )

                curr_date_start = datetime(decl.annee, decl.mois, 1)
                q_prev = (
                    session.query(FactureAchat)
                    .options(joinedload(FactureAchat.tiers_fournisseur), joinedload(FactureAchat.declaration))
                    .outerjoin(DeclarationMensuelle, FactureAchat.declaration_id == DeclarationMensuelle.id)
                    .filter(
                        FactureAchat.societe_id == decl.societe_id,
                        FactureAchat.declaration_id != declaration_id,
                        FactureAchat.retenue_detail_id.is_(None),
                        FactureAchat.id.notin_(subq_rd_fa),
                        or_(
                            FactureAchat.type_facture.is_(None),
                            FactureAchat.type_facture != 'Avoir'
                        ),
                        or_(
                            # Liée à une déclaration antérieure
                            and_(
                                DeclarationMensuelle.id.isnot(None),
                                or_(
                                    DeclarationMensuelle.annee < decl.annee,
                                    and_(
                                        DeclarationMensuelle.annee == decl.annee,
                                        DeclarationMensuelle.mois < decl.mois
                                    )
                                )
                            ),
                            # Ou date de facture antérieure au mois courant
                            and_(
                                FactureAchat.date_facture.isnot(None),
                                FactureAchat.date_facture < curr_date_start
                            )
                        )
                    )
                    .order_by(FactureAchat.date_facture.asc(), FactureAchat.id.asc())
                )

                for fa in q_prev.all():
                    if fa.facture_numero and fa.facture_numero.strip() in existing_cert_nums:
                        continue
                    per_str = ""
                    if fa.declaration:
                        per_str = f"{fa.declaration.mois:02d}/{fa.declaration.annee}"
                    elif fa.date_facture and hasattr(fa.date_facture, "strftime"):
                        per_str = fa.date_facture.strftime("%m/%Y")
                    else:
                        per_str = "Antérieur"
                    factures_prev.append((fa, True, per_str))

            factures_tuples = factures_current + factures_prev

            # Cache des tiers par nom si non lié par foreign key
            tiers_by_name: Dict[str, Tiers] = {}
            try:
                all_tiers = session.query(Tiers).all()
                for t in all_tiers:
                    if t.nom:
                        tiers_by_name[t.nom.strip().lower()] = t
            except Exception:
                pass

            for fa, is_previous_month, periode_origine in factures_tuples:
                # Sécurité absolue : ne jamais générer de retenue à la source positive sur une facture d'avoir
                if (getattr(fa, "type_facture", "Normal") or "").strip().lower().startswith("avoir"):
                    continue
                ht = float(fa.total_ht or 0.0)
                tva = float(fa.total_tva or 0.0)
                timbre = float(fa.timbre or 0.0)
                ttc = float(fa.total_ttc or (ht + tva + timbre))
                if ttc <= 0.0:
                    ttc = ht + tva + timbre

                is_ge_1000 = (ttc >= seuil_ttc)

                # ── Tiers fournisseur associé (Point 3 : import correct des données de la base tiers) ──
                tiers = getattr(fa, 'tiers_fournisseur', None)
                if not tiers and fa.fournisseur_tiers_id:
                    tiers = session.query(Tiers).filter_by(id=fa.fournisseur_tiers_id).first()
                if not tiers and fa.fournisseur:
                    raw_fourn = fa.fournisseur
                    clean_nom = re.sub(r"\s*\(IF:.*?\)", "", raw_fourn, flags=re.IGNORECASE)
                    clean_nom = re.sub(r"\s*\(CIN:.*?\)", "", clean_nom, flags=re.IGNORECASE).strip()
                    tiers = tiers_by_name.get(clean_nom.lower()) or tiers_by_name.get(raw_fourn.strip().lower())

                if tiers:
                    nom_fournisseur = tiers.nom or fa.fournisseur or "Fournisseur"
                    mf = tiers.identifiant_fiscal or ""
                    cin = tiers.cin or ""
                    adresse = tiers.adresse or "Tunisie"
                    email = tiers.email or ""
                    tel = tiers.telephone or ""
                else:
                    raw_fourn = fa.fournisseur or "Fournisseur"
                    m_if = re.search(r"\(IF:\s*([^\)]+)\)", raw_fourn, re.IGNORECASE)
                    m_cin = re.search(r"\(CIN:\s*([^\)]+)\)", raw_fourn, re.IGNORECASE)
                    mf = m_if.group(1).strip() if m_if else ""
                    cin = m_cin.group(1).strip() if m_cin else ""
                    clean_nom = re.sub(r"\s*\(IF:.*?\)", "", raw_fourn, flags=re.IGNORECASE)
                    clean_nom = re.sub(r"\s*\(CIN:.*?\)", "", clean_nom, flags=re.IGNORECASE).strip()
                    nom_fournisseur = clean_nom or raw_fourn
                    adresse = "Tunisie"
                    email = ""
                    tel = ""

                # ── Contrôle d'existence d'une retenue déjà saisie (mois courant ou autre mois) ──
                num_fac_low = (fa.facture_numero or "").strip().lower()
                rd_cur = (
                    rd_cur_by_id.get(fa.retenue_detail_id) if fa.retenue_detail_id else None
                ) or rd_cur_by_fac.get(fa.id) or (rd_cur_by_num.get(num_fac_low) if num_fac_low else None)

                rd_other_pair = None
                if rd_cur is None:
                    rd_other_pair = (
                        (rd_other_by_id.get(fa.retenue_detail_id) if fa.retenue_detail_id else None)
                        or rd_other_by_fac.get(fa.id)
                        or (rd_other_by_num.get(num_fac_low) if num_fac_low else None)
                    )
                rs_existante_courante = rd_cur is not None
                rs_existante_autre_mois = rd_other_pair is not None
                rs_autre_mois_periode = rd_other_pair[1] if rd_other_pair is not None else ""

                # ── Point 1 : Prise en charge de l'assujettissement du fournisseur à la retenue à la source ──
                is_supplier_rs = bool(getattr(tiers, 'rs_applicable', False)) if tiers else False
                # Base RS légale en Tunisie : Total TTC hors droit de timbre (= HT + TVA)
                base_rs_hors_timbre = round(max(0.0, ttc - timbre), 3)
                if rd_cur is not None:
                    # Retenue déjà saisie / injectée depuis un règlement sur cette déclaration : reprendre ses paramètres
                    t_rd = float(getattr(rd_cur, "taux_retenue", 0.0) or 0.0)
                    taux = (t_rd / 100.0) if t_rd > 0.5 else t_rd
                    rd_base = float(getattr(rd_cur, "base_retenue", 0.0) or 0.0)
                    rd_mnt = float(getattr(rd_cur, "montant_retenue", 0.0) or 0.0)
                    if rd_base > 0.0 and rd_mnt > 0.0:
                        t_calc = round(rd_mnt / rd_base, 4)
                        if taux <= 0.0 or abs(taux - t_calc) > 0.005:
                            taux = t_calc
                    if taux <= 0.0 and tiers and getattr(tiers, 'rs_defaut_taux', None) is not None:
                        t_rd_any: Any = tiers
                        raw_t = float(t_rd_any.rs_defaut_taux)
                        taux = raw_t / 100.0 if raw_t > 0.5 else raw_t
                    if taux <= 0.0:
                        taux = 0.015
                    raw_code = getattr(rd_cur, "code_retenue", None)
                    code_dgi = _infer_purchase_code_for_taux(
                        taux, int(raw_code) if raw_code is not None else 32, allow_loyer=False
                    )
                    is_assujettie_rs = True
                    base_rs = base_rs_hors_timbre
                    montant_rs = round(base_rs * taux, 3)
                elif is_supplier_rs:
                    t_any: Any = tiers
                    taux = 0.015  # Taux par défaut légal : 1.5% (Achats >= 1000 DT TTC)
                    code_dgi = 32  # Case 32
                    raw_code_tiers = getattr(t_any, 'rs_defaut_code', None)
                    if getattr(t_any, 'rs_defaut_taux', None) is not None:
                        raw_t = float(t_any.rs_defaut_taux)
                        taux = raw_t / 100.0 if raw_t > 0.5 else raw_t
                    # Si le tiers cumule le rôle Bailleur (Code 4/5/11 à 10%/5%), ne pas appliquer ce taux loyer aux factures d'achat
                    if raw_code_tiers is not None and int(raw_code_tiers) in (1, 4, 5, 11):
                        if taux >= 0.045:
                            taux = 0.015
                        code_dgi = _infer_purchase_code_for_taux(taux, None, allow_loyer=False)
                    else:
                        code_dgi = _infer_purchase_code_for_taux(
                            taux,
                            int(raw_code_tiers) if raw_code_tiers is not None else 32,
                            allow_loyer=False,
                        )
                    is_assujettie_rs = is_ge_1000
                    base_rs = base_rs_hors_timbre
                    montant_rs = round(base_rs * taux, 3)
                else:
                    # Fournisseur non assujetti à la retenue à la source
                    taux = 0.0
                    code_dgi = 32
                    is_assujettie_rs = False
                    base_rs = base_rs_hors_timbre
                    montant_rs = 0.0

                # ── Point 2 : Seules les factures assujetties sont affichées sauf si extension demandée,
                #    retenue déjà saisie sur ce mois (ex. via règlement), ou sélectionnée précédemment ──
                is_forced = bool(force_include_ids and fa.id in force_include_ids)
                if not include_under_threshold and not is_assujettie_rs and not rs_existante_courante and not is_forced:
                    continue

                # ── Point 4 : Ventilation détaillée des tranches de TVA pour chaque facture ──
                bases_tva: List[Dict[str, float]] = []
                b19 = float(getattr(fa, 'base_19', 0.0) or 0.0)
                t19 = float(getattr(fa, 'tva_19', 0.0) or 0.0)
                b13 = float(getattr(fa, 'base_13', 0.0) or 0.0)
                t13 = float(getattr(fa, 'tva_13', 0.0) or 0.0)
                b7  = float(getattr(fa, 'base_7',  0.0) or 0.0)
                t7  = float(getattr(fa, 'tva_7',  0.0) or 0.0)
                b0  = float(getattr(fa, 'base_0',  0.0) or 0.0)

                if b0 > 0:
                    bases_tva.append({"taux": 0.0, "ht": b0, "tva": 0.0, "ttc": b0})
                if b7 > 0 or t7 > 0:
                    bases_tva.append({"taux": 7.0, "ht": b7, "tva": t7, "ttc": b7 + t7})
                if b13 > 0 or t13 > 0:
                    bases_tva.append({"taux": 13.0, "ht": b13, "tva": t13, "ttc": b13 + t13})
                if b19 > 0 or t19 > 0:
                    bases_tva.append({"taux": 19.0, "ht": b19, "tva": t19, "ttc": b19 + t19})

                if not bases_tva and ht > 0:
                    t_rate = round((tva / ht) * 100) if tva > 0 else 0.0
                    bases_tva.append({"taux": float(t_rate), "ht": ht, "tva": tva, "ttc": ht + tva})

                num_fac = fa.facture_numero or f"FAC-{fa.id}"
                # Incorporer automatiquement la date de paiement si elle existe sur la facture (ou retenue liée)
                date_pay_init = ""
                raw_dp_fa = getattr(fa, "date_paiement", None)
                if raw_dp_fa is not None:
                    if hasattr(raw_dp_fa, "strftime"):
                        date_pay_init = raw_dp_fa.strftime("%d/%m/%Y")
                    else:
                        s_dp = str(raw_dp_fa).strip()
                        if re.match(r"^\d{4}-\d{2}-\d{2}", s_dp):
                            try:
                                date_pay_init = datetime.strptime(s_dp[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
                            except Exception:
                                date_pay_init = s_dp
                        else:
                            date_pay_init = s_dp
                elif getattr(fa, "retenue_detail_id", None):
                    try:
                        from models import RetenueDetail
                        rd_row = session.query(RetenueDetail).filter_by(id=fa.retenue_detail_id).first()
                        if rd_row and getattr(rd_row, "date_paiement", None):
                            s_rd = str(rd_row.date_paiement).strip()
                            if re.match(r"^\d{4}-\d{2}-\d{2}", s_rd):
                                date_pay_init = datetime.strptime(s_rd[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
                            else:
                                date_pay_init = s_rd
                    except Exception:
                        pass

                date_fac_str = fa.date_facture.strftime("%d/%m/%Y") if hasattr(fa.date_facture, "strftime") else (str(fa.date_facture) if fa.date_facture else "")

                # Si une retenue existe déjà sur un AUTRE mois, ne pas cocher par défaut pour éviter un doublon
                default_selected = False if rs_existante_autre_mois else (True if rs_existante_courante else is_assujettie_rs)
                ref_init_raw = (getattr(rd_cur, "num_cert", None) if rd_cur is not None else None) or num_fac
                if not date_pay_init and rd_cur is not None and getattr(rd_cur, "date_paiement", None):
                    s_rd_cur = str(rd_cur.date_paiement).strip()
                    if re.match(r"^\d{4}-\d{2}-\d{2}", s_rd_cur):
                        try:
                            date_pay_init = datetime.strptime(s_rd_cur[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
                        except Exception:
                            date_pay_init = s_rd_cur
                    else:
                        date_pay_init = s_rd_cur
                if not date_pay_init and date_fac_str:
                    date_pay_init = date_fac_str

                invoices.append({
                    "facture_id": fa.id,
                    "facture_numero": num_fac,
                    "date_facture": fa.date_facture,
                    "date_facture_str": date_fac_str,
                    "is_previous_month": is_previous_month,
                    "periode_origine": periode_origine,
                    "rs_existante_courante": rs_existante_courante,
                    "rs_existante_autre_mois": rs_existante_autre_mois,
                    "rs_autre_mois_periode": rs_autre_mois_periode,
                    "fournisseur_nom": sanitize_tej_text(nom_fournisseur),
                    "fournisseur_mf": mf,
                    "fournisseur_cin": cin,
                    "fournisseur_date_naissance": getattr(tiers, 'date_naissance', None) if tiers else None,
                    "fournisseur_adresse": sanitize_tej_text(adresse),
                    "fournisseur_email": email,
                    "fournisseur_tel": tel,
                    "type_tiers": getattr(tiers, "type_personne", None) if tiers else None,
                    "tiers_id": (tiers.id if tiers else fa.fournisseur_tiers_id),
                    "is_supplier_rs": is_supplier_rs,
                    "is_assujettie_rs": is_assujettie_rs,
                    "total_ht": ht,
                    "total_tva": tva,
                    "total_ttc": ttc,
                    "base_rs": base_rs,
                    "taux_rs": taux,
                    "taux_rs_custom": taux,          # taux modifiable par l'utilisateur
                    "code_dgi": code_dgi,
                    "montant_rs": montant_rs,
                    "bases_tva": bases_tva,
                    "is_ge_1000": is_ge_1000,
                    "selected": default_selected,
                    # Pré-rempli avec la date de paiement de la facture si elle existe, sinon date facture
                    "date_paiement": date_pay_init,
                    "ref_declarant": sanitize_tej_ref(ref_init_raw, fallback=f"FAC-{fa.id}", max_len=15),
                })

            return invoices
        finally:
            session.close()

    def load_avoirs_for_tej(self, declaration_id: int) -> List[Dict[str, Any]]:
        """Charge les factures d'achat de type Avoir de la déclaration courante
        pour avertir l'utilisateur dans l'écran Export TEJ et permettre leur déduction
        d'une facture du même fournisseur (ou la génération d'une rectificative).
        """
        from models import FactureAchat, Tiers
        from sqlalchemy.orm import joinedload

        avoirs: List[Dict[str, Any]] = []
        session = self.db_manager.get_session() if self.db_manager is not None else None
        if not session:
            return avoirs
        try:
            q = (
                session.query(FactureAchat)
                .options(joinedload(FactureAchat.tiers_fournisseur))
                .filter(
                    FactureAchat.declaration_id == declaration_id,
                    FactureAchat.type_facture.ilike("avoir%"),
                )
                .order_by(FactureAchat.date_facture.asc(), FactureAchat.id.asc())
            )
            for fa in q.all():
                ht = abs(float(fa.total_ht or 0.0))
                tva = abs(float(fa.total_tva or 0.0))
                timbre = abs(float(fa.timbre or 0.0))
                ttc = abs(float(fa.total_ttc or 0.0))
                if ttc <= 0.0:
                    ttc = round(ht + tva + timbre, 3)

                tiers = getattr(fa, "tiers_fournisseur", None)
                if not tiers and fa.fournisseur_tiers_id:
                    tiers = session.query(Tiers).filter_by(id=fa.fournisseur_tiers_id).first()
                nom_f = (tiers.nom if tiers and tiers.nom else None) or fa.fournisseur or "Fournisseur"
                nom_f = re.sub(r"\s*\((?:IF|CIN):.*?\)", "", nom_f, flags=re.IGNORECASE).strip() or nom_f
                mf_f = (tiers.identifiant_fiscal if tiers and tiers.identifiant_fiscal else "") or ""

                bases_tva: List[Dict[str, float]] = []
                for rate, b_attr, t_attr in (
                    (0.0, "base_0", None),
                    (7.0, "base_7", "tva_7"),
                    (13.0, "base_13", "tva_13"),
                    (19.0, "base_19", "tva_19"),
                ):
                    bv = abs(float(getattr(fa, b_attr, 0.0) or 0.0))
                    tv = abs(float(getattr(fa, t_attr, 0.0) or 0.0)) if t_attr else 0.0
                    if bv > 0 or tv > 0:
                        bases_tva.append({"taux": rate, "ht": bv, "tva": tv, "ttc": round(bv + tv, 3)})
                if not bases_tva and ht > 0:
                    t_rate = round((tva / ht) * 100) if tva > 0 else 0.0
                    bases_tva.append({"taux": float(t_rate), "ht": ht, "tva": tva, "ttc": round(ht + tva, 3)})

                dt_str = (
                    fa.date_facture.strftime("%d/%m/%Y")
                    if hasattr(fa.date_facture, "strftime")
                    else (str(fa.date_facture) if fa.date_facture else "")
                )
                avoirs.append({
                    "avoir_id": fa.id,
                    "avoir_numero": fa.facture_numero or f"AV-{fa.id}",
                    "date_facture_str": dt_str,
                    "tiers_id": tiers.id if tiers else fa.fournisseur_tiers_id,
                    "fournisseur_nom": sanitize_tej_text(nom_f),
                    "fournisseur_mf": mf_f,
                    "total_ht": round(ht, 3),
                    "total_tva": round(tva, 3),
                    "timbre": round(timbre, 3),
                    "total_ttc": round(ttc, 3),
                    "bases_tva": bases_tva,
                })
            return avoirs
        finally:
            session.close()

    @staticmethod
    def apply_avoir_to_invoice(inv: Dict[str, Any], avoir: Dict[str, Any]) -> Tuple[bool, str]:
        """Déduit un avoir fournisseur d'une ligne facture TEJ (HT, TVA, TTC, base RS, montant RS).

        Protège contre la double déduction d'un même avoir et adapte automatiquement le statut :
        - Avoir total avant dépôt TEJ  → facture décochée (net à 0 DT)
        - Avoir total après dépôt TEJ  → action rectificative 'Supprimer' pré-sélectionnée
        - Avoir partiel après dépôt TEJ → action rectificative 'Modifier' pré-sélectionnée
        """
        avoir_id = avoir.get("avoir_id")
        applied_ids = list(inv.get("avoirs_deduits") or [])
        if avoir_id is not None and avoir_id in applied_ids:
            return False, "Cet avoir a déjà été déduit de cette facture."

        av_ht = abs(float(avoir.get("total_ht", 0.0) or 0.0))
        av_tva = abs(float(avoir.get("total_tva", 0.0) or 0.0))
        av_timbre = abs(float(avoir.get("timbre", 0.0) or 0.0))
        av_ttc = abs(float(avoir.get("total_ttc", 0.0) or 0.0))
        av_base_rs = round(max(0.0, av_ttc - av_timbre), 3) if av_ttc > 0 else round(av_ht + av_tva, 3)

        old_ht = float(inv.get("total_ht", 0.0) or 0.0)
        old_tva = float(inv.get("total_tva", 0.0) or 0.0)
        old_ttc = float(inv.get("total_ttc", 0.0) or 0.0)
        old_base_rs = float(inv.get("base_rs", 0.0) or 0.0)

        new_ht = round(max(0.0, old_ht - av_ht), 3)
        new_tva = round(max(0.0, old_tva - av_tva), 3)
        new_ttc = round(max(0.0, old_ttc - av_ttc), 3)
        new_base_rs = round(max(0.0, old_base_rs - av_base_rs), 3)

        # Ajuster la ventilation bases_tva par taux (ou au prorata si les taux diffèrent)
        old_bases = list(inv.get("bases_tva") or [])
        av_by_rate = {round(float(b.get("taux", 0.0)), 1): b for b in (avoir.get("bases_tva") or [])}
        new_bases: List[Dict[str, float]] = []
        if new_ht <= 0.0 and new_tva <= 0.0:
            new_bases = []
        elif old_bases:
            rem_ht = av_ht
            rem_tva = av_tva
            for b in old_bases:
                rate_k = round(float(b.get("taux", 0.0)), 1)
                b_ht = float(b.get("ht", 0.0) or 0.0)
                b_tva = float(b.get("tva", 0.0) or 0.0)
                if rate_k in av_by_rate:
                    sub_ht = min(b_ht, float(av_by_rate[rate_k].get("ht", 0.0) or 0.0))
                    sub_tva = min(b_tva, float(av_by_rate[rate_k].get("tva", 0.0) or 0.0))
                    b_ht = round(max(0.0, b_ht - sub_ht), 3)
                    b_tva = round(max(0.0, b_tva - sub_tva), 3)
                    rem_ht = round(max(0.0, rem_ht - sub_ht), 3)
                    rem_tva = round(max(0.0, rem_tva - sub_tva), 3)
                if b_ht > 0.0 or b_tva > 0.0:
                    new_bases.append({"taux": float(b.get("taux", 0.0)), "ht": b_ht, "tva": b_tva, "ttc": round(b_ht + b_tva, 3)})
            # Si tout l'avoir n'a pas pu être imputé par taux exact, ajuster au prorata
            if (rem_ht > 0.001 or rem_tva > 0.001) and old_ht > 0.0:
                ratio = new_ht / old_ht
                new_bases = []
                for b in old_bases:
                    b_ht = round(float(b.get("ht", 0.0) or 0.0) * ratio, 3)
                    b_tva = round(float(b.get("tva", 0.0) or 0.0) * ratio, 3)
                    if b_ht > 0.0 or b_tva > 0.0:
                        new_bases.append({"taux": float(b.get("taux", 0.0)), "ht": b_ht, "tva": b_tva, "ttc": round(b_ht + b_tva, 3)})

        taux = float(inv.get("taux_rs_custom", inv.get("taux_rs", 0.0)) or 0.0)
        new_rs = round(new_base_rs * taux, 3)

        inv["total_ht"] = new_ht
        inv["total_tva"] = new_tva
        inv["total_ttc"] = new_ttc
        inv["base_rs"] = new_base_rs
        inv["montant_rs"] = new_rs
        inv["bases_tva"] = new_bases
        if avoir_id is not None:
            applied_ids.append(avoir_id)
            inv["avoirs_deduits"] = applied_ids

        already_decl = bool(inv.get("already_declared_tej"))
        if new_base_rs <= 0.0:
            if already_decl:
                inv["rectif_action"] = "Supprimer"
                inv["selected"] = True
                return True, "Annulation totale après dépôt TEJ → action rectificative « Supprimer » sélectionnée."
            inv["selected"] = False
            return True, "Annulation totale → facture décochée (net à 0,000 DT)."

        if already_decl:
            inv["rectif_action"] = "Modifier"
            inv["selected"] = True
            return True, f"Réduction partielle après dépôt TEJ → action « Modifier » (nouvelle base : {new_base_rs:,.3f} DT)."
        return True, f"Avoir déduit → nouvelle base RS : {new_base_rs:,.3f} DT (RS : {new_rs:,.3f} DT)."

    def load_loyers_for_tej(self, declaration_id: int) -> List[Dict[str, Any]]:
        """Charge les retenues sur loyers (Contrats de location actifs + RetenueDetail codes 4/5/11)
        afin qu'elles coexistent dans le MÊME fichier XML TEJ que les factures d'achat.
        """
        from models import ContratLocation, DeclarationMensuelle, RetenueDetail, Tiers
        loyers: List[Dict[str, Any]] = []
        session = self.db_manager.get_session() if self.db_manager is not None else None if self.db_manager is not None else None
        if not session:
            return loyers
        try:
            decl = session.query(DeclarationMensuelle).filter_by(id=declaration_id).first()
            if not decl:
                return loyers
            mois = int(decl.mois or 1)
            annee = int(decl.annee or datetime.now().year)

            rd_by_contrat: Dict[int, Any] = {}
            extra_rds: List[Any] = []
            for rd in session.query(RetenueDetail).filter_by(declaration_id=declaration_id).all():
                if getattr(rd, "statut_tej", "Actif") == "Annulé":
                    continue
                cid = getattr(rd, "contrat_location_id", None)
                if cid:
                    rd_by_contrat[int(cid)] = rd
                elif int(getattr(rd, "code_retenue", 0) or 0) in (4, 5, 11):
                    extra_rds.append(rd)

            idx_l = 1
            contrats = (
                session.query(ContratLocation)
                .filter_by(societe_id=decl.societe_id)
                .order_by(ContratLocation.id.asc())
                .all()
            )
            for c in contrats:
                if getattr(c, "is_produit", False):
                    continue
                loyer_ht = float(c.get_loyer_mois(annee, mois) or 0.0)
                if loyer_ht <= 0.0:
                    continue
                rd_link = rd_by_contrat.get(c.id)
                t_obj = session.query(Tiers).filter_by(id=c.bailleur_tiers_id).first() if c.bailleur_tiers_id else None
                mf = (getattr(t_obj, "identifiant_fiscal", None) if t_obj else None) or c.bailleur_identifiant_fiscal or ""
                cin = (getattr(t_obj, "cin", None) if t_obj else None) or c.bailleur_cin or ""
                nom = (getattr(t_obj, "nom", None) if t_obj else None) or c.bailleur_nom or f"Bailleur {idx_l}"
                adr = (getattr(t_obj, "adresse", None) if t_obj else None) or c.bailleur_adresse or "Tunisie"
                mail = (getattr(t_obj, "email", None) if t_obj else None) or c.bailleur_email or ""
                tel = (getattr(t_obj, "telephone", None) if t_obj else None) or c.bailleur_telephone or ""
                dn = getattr(t_obj, "date_naissance", None) if t_obj else None
                tp_raw = str(getattr(t_obj, "type_personne", "") or ("PM" if (mf and not cin) else "PP")).upper()

                raw_t_val = getattr(rd_link, "taux_retenue", None) if rd_link else getattr(c, "taux_retenue", None)
                t_raw = float(raw_t_val if raw_t_val is not None else 0.10)
                taux_rs = (t_raw / 100.0) if t_raw > 0.5 else t_raw
                code_dgi = int((getattr(rd_link, "code_retenue", None) if rd_link else c.code_retenue) or (5 if tp_raw == "PM" else 4))
                taux_tva = float(getattr(c, "taux_tva", 19.0) or 19.0) if getattr(c, "soumis_tva", False) else 0.0
                tva_val = round(loyer_ht * taux_tva / 100.0, 3)
                ttc_val = round(loyer_ht + tva_val, 3)
                rs_val = round(ttc_val * taux_rs, 3)
                dp_str = (getattr(rd_link, "date_paiement", None) if rd_link else None) or f"28/{mois:02d}/{annee}"
                ref_def = (getattr(rd_link, "num_cert", None) if rd_link else None) or f"LOY-{mois:02d}{annee % 100:02d}-{idx_l:02d}"
                ref_clean = sanitize_tej_ref(ref_def, max_len=15)

                loyers.append({
                    "facture_id": -int(c.id),
                    "is_loyer": True,
                    "facture_numero": f"LOYER ({c.designation_local or f'#{c.id}'})",
                    "date_facture": None,
                    "date_facture_str": f"{mois:02d}/{annee}",
                    "is_previous_month": False,
                    "periode_origine": f"{mois:02d}/{annee}",
                    "rs_existante_courante": rd_link is not None,
                    "rs_existante_autre_mois": False,
                    "rs_autre_mois_periode": "",
                    "fournisseur_nom": sanitize_tej_text(nom),
                    "fournisseur_mf": mf,
                    "fournisseur_cin": cin,
                    "fournisseur_date_naissance": dn,
                    "fournisseur_adresse": sanitize_tej_text(adr),
                    "fournisseur_email": mail,
                    "fournisseur_tel": tel,
                    "type_tiers": tp_raw,
                    "tiers_id": t_obj.id if t_obj else c.bailleur_tiers_id,
                    "is_supplier_rs": True,
                    "is_assujettie_rs": True,
                    "total_ht": loyer_ht,
                    "total_tva": tva_val,
                    "total_ttc": ttc_val,
                    "base_rs": ttc_val,
                    "taux_rs": taux_rs,
                    "taux_rs_custom": taux_rs,
                    "code_dgi": code_dgi,
                    "montant_rs": rs_val,
                    "bases_tva": [{"taux": taux_tva, "ht": loyer_ht, "tva": tva_val, "ttc": ttc_val}],
                    "is_ge_1000": True,
                    "selected": True,
                    "date_paiement": dp_str,
                    "ref_declarant": ref_clean,
                })
                idx_l += 1

            for rd in extra_rds:
                t_obj = session.query(Tiers).filter_by(id=rd.tiers_id).first() if rd.tiers_id else None
                mf = rd.identifiant_fiscal_beneficiaire or (t_obj.identifiant_fiscal if t_obj else "") or ""
                cin = rd.cin_beneficiaire or (t_obj.cin if t_obj else "") or ""
                nom = rd.nom_beneficiaire or (t_obj.nom if t_obj else f"Bailleur {idx_l}")
                tp_raw = str(getattr(t_obj, "type_personne", "") or ("PM" if (mf and not cin) else "PP")).upper()
                loyer_ht = float(rd.base_retenue or 0.0)
                if loyer_ht <= 0.0:
                    continue
                t_raw = float(rd.taux_retenue or 0.10)
                taux_rs = (t_raw / 100.0) if t_raw > 0.5 else t_raw
                code_dgi = int(rd.code_retenue or (5 if tp_raw == "PM" else 4))
                rs_val = round(loyer_ht * taux_rs, 3)
                dp_str = (rd.date_paiement or rd.date_creation or f"28/{mois:02d}/{annee}").strip()
                ref_def = rd.num_cert or f"LOY-{mois:02d}{annee % 100:02d}-{idx_l:02d}"
                ref_clean = sanitize_tej_ref(ref_def, max_len=15)

                loyers.append({
                    "facture_id": -100000 - int(rd.id),
                    "is_loyer": True,
                    "facture_numero": f"LOYER ({rd.intitule_retenue or 'RS'})",
                    "date_facture": None,
                    "date_facture_str": f"{mois:02d}/{annee}",
                    "is_previous_month": False,
                    "periode_origine": f"{mois:02d}/{annee}",
                    "rs_existante_courante": True,
                    "rs_existante_autre_mois": False,
                    "rs_autre_mois_periode": "",
                    "fournisseur_nom": sanitize_tej_text(nom),
                    "fournisseur_mf": mf,
                    "fournisseur_cin": cin,
                    "fournisseur_date_naissance": getattr(t_obj, "date_naissance", None) if t_obj else None,
                    "fournisseur_adresse": sanitize_tej_text(getattr(t_obj, "adresse", None) if t_obj else "Tunisie"),
                    "fournisseur_email": (getattr(t_obj, "email", None) if t_obj else "") or "",
                    "fournisseur_tel": (getattr(t_obj, "telephone", None) if t_obj else "") or "",
                    "type_tiers": tp_raw,
                    "tiers_id": rd.tiers_id,
                    "is_supplier_rs": True,
                    "is_assujettie_rs": True,
                    "total_ht": loyer_ht,
                    "total_tva": 0.0,
                    "total_ttc": loyer_ht,
                    "base_rs": loyer_ht,
                    "taux_rs": taux_rs,
                    "taux_rs_custom": taux_rs,
                    "code_dgi": code_dgi,
                    "montant_rs": rs_val,
                    "bases_tva": [{"taux": 0.0, "ht": loyer_ht, "tva": 0.0, "ttc": loyer_ht}],
                    "is_ge_1000": True,
                    "selected": True,
                    "date_paiement": dp_str,
                    "ref_declarant": ref_clean,
                })
                idx_l += 1

            return loyers
        finally:
            session.close()

    def sync_invoices_to_retenue_details(
        self,
        declaration_id: int,
        invoices: List[Dict[str, Any]]
    ) -> int:
        """Enregistre ou synchronise les retenues des factures sélectionnées dans la déclaration (RetenueDetail)."""
        from models import DeclarationMensuelle, RetenueSource, RetenueDetail, FactureAchat
        session = self.db_manager.get_session() if self.db_manager is not None else None
        if not session:
            return 0

        synced_count = 0
        try:
            decl = session.query(DeclarationMensuelle).filter_by(id=declaration_id).first()
            if not decl:
                return 0

            for item in invoices:
                if not item.get("selected") or float(item.get("montant_rs", 0.0)) <= 0:
                    continue
                if item.get("is_loyer"):
                    continue
                fac_id = item.get("facture_id")
                taux_raw = item.get("taux_rs_custom") if item.get("taux_rs_custom") is not None else item.get("taux_rs", 0.015)
                taux = float(taux_raw or 0.015)
                base = float(item.get("base_rs", 0.0))
                taux_dec = taux / 100.0 if taux > 1.0 else taux
                taux_pct = round(taux_dec * 100.0, 2)
                code_dgi = _infer_purchase_code_for_taux(
                    taux_dec,
                    int(item.get("code_dgi", 32)),
                    allow_loyer=bool(item.get("is_loyer")),
                )
                montant = round(float(item.get("montant_rs", 0.0)), 3)

                # Trouver ou créer le parent RetenueSource pour ce code
                rs_header = (
                    session.query(RetenueSource)
                    .filter_by(declaration_id=declaration_id, code=code_dgi)
                    .first()
                )
                if not rs_header:
                    intitule = f"Retenue à la source Case {code_dgi}"
                    if code_dgi in (29, 30, 32):
                        intitule = f"Achats >= 1000 DT TTC (Case {code_dgi})"
                    rs_header = RetenueSource(
                        declaration_id=declaration_id,
                        code=code_dgi,
                        intitule=intitule,
                        assiette=0.0,
                        taux=taux_dec,
                        montant=0.0,
                    )
                    session.add(rs_header)
                    session.flush()

                existing = None
                fa_row = session.query(FactureAchat).filter_by(id=fac_id).first() if fac_id else None
                # 1. Priorité : si la facture est déjà rapprochée à un RetenueDetail, ne JAMAIS créer de doublon
                if fa_row is not None and getattr(fa_row, "retenue_detail_id", None):
                    existing = session.query(RetenueDetail).filter_by(id=fa_row.retenue_detail_id).first()
                    if existing is not None:
                        linked_cnt = session.query(FactureAchat).filter_by(retenue_detail_id=existing.id).count()
                        if linked_cnt > 1:
                            # Certificat groupé couvrant plusieurs factures : conserver le montant déclaré intact
                            synced_count += 1
                            continue
                if not existing and fac_id:
                    existing = (
                        session.query(RetenueDetail)
                        .filter_by(declaration_id=declaration_id, facture_achat_id=fac_id)
                        .first()
                    )
                ref_num = str(item.get("ref_declarant") or item.get("facture_numero") or "").strip()
                if not existing and ref_num:
                    existing = (
                        session.query(RetenueDetail)
                        .filter_by(declaration_id=declaration_id, num_cert=ref_num)
                        .first()
                    )
                if not existing and item.get("facture_numero") and item.get("facture_numero") != ref_num:
                    existing = (
                        session.query(RetenueDetail)
                        .filter_by(declaration_id=declaration_id, num_cert=item.get("facture_numero"))
                        .first()
                    )

                dp_val = item.get("date_paiement") or item.get("date_paiement_str") or item.get("date_facture_str")
                dc_val = item.get("date_creation") or item.get("date_facture_str")
                if existing:
                    existing.retenue_id = rs_header.id
                    existing.nom_beneficiaire = item.get("fournisseur_nom") or existing.nom_beneficiaire
                    existing.identifiant_fiscal_beneficiaire = item.get("fournisseur_mf") or existing.identifiant_fiscal_beneficiaire
                    existing.cin_beneficiaire = item.get("fournisseur_cin") or existing.cin_beneficiaire
                    existing.num_cert = ref_num or existing.num_cert
                    if dp_val:
                        existing.date_paiement = str(dp_val).strip()
                    if dc_val and not existing.date_creation:
                        existing.date_creation = str(dc_val).strip()
                    existing.base_retenue = round(base, 3)
                    existing.taux_retenue = taux_pct
                    existing.montant_retenue = montant
                    existing.code_retenue = code_dgi
                    existing.intitule_retenue = rs_header.intitule
                    if decl:
                        existing.mois = decl.mois
                    target_det_id = existing.id
                else:
                    new_det = RetenueDetail(
                        retenue_id=rs_header.id,
                        declaration_id=declaration_id,
                        tiers_id=item.get("tiers_id"),
                        facture_achat_id=fac_id,
                        num_cert=ref_num or item.get("facture_numero"),
                        nom_beneficiaire=item.get("fournisseur_nom", "Fournisseur"),
                        identifiant_fiscal_beneficiaire=item.get("fournisseur_mf"),
                        cin_beneficiaire=item.get("fournisseur_cin"),
                        date_creation=str(dc_val).strip() if dc_val else None,
                        date_paiement=str(dp_val).strip() if dp_val else None,
                        base_retenue=round(base, 3),
                        taux_retenue=taux_pct,
                        montant_retenue=montant,
                        code_retenue=code_dgi,
                        intitule_retenue=rs_header.intitule,
                        mois=decl.mois if decl else None,
                        statut_tej="Actif"
                    )
                    session.add(new_det)
                    session.flush()
                    target_det_id = new_det.id

                # Lier la facture d'achat au certificat RetenueDetail
                if fac_id:
                    fa_row = session.query(FactureAchat).filter_by(id=fac_id).first()
                    if fa_row and fa_row.retenue_detail_id != target_det_id:
                        fa_row.retenue_detail_id = target_det_id

                synced_count += 1

            # Flush avant recalcul pour inclure tous les détails ajoutés / déplacés
            session.flush()
            headers = session.query(RetenueSource).filter_by(declaration_id=declaration_id).all()
            for h in headers:
                dets = (
                    session.query(RetenueDetail)
                    .filter(
                        RetenueDetail.retenue_id == h.id,
                        (RetenueDetail.statut_tej != "Annulé") | (RetenueDetail.statut_tej.is_(None)),
                    )
                    .all()
                )
                h.assiette = round(sum(float(d.base_retenue or 0.0) for d in dets), 3)
                h.montant = round(sum(float(d.montant_retenue or 0.0) for d in dets), 3)

            if decl:
                decl.calculate_total()

            session.commit()
            return synced_count
        except Exception as e:
            session.rollback()
            logger.error(f"Erreur sync_invoices_to_retenue_details: {e}", exc_info=True)
            return 0
        finally:
            session.close()

    def generate_xml(
        self,
        declaration_id: int,
        acte_depot: int = 0,
        custom_items: Optional[List[Dict[str, Any]]] = None,
        rectif_action: str = "Ajouter",
        force_retenues: bool = False,
        only_confirmed_tej: bool = False,
    ) -> Tuple[str, List[str]]:
        """Génère le document XML conforme au cahier des charges TEJ pour une déclaration.
        
        Args:
            declaration_id: ID de la déclaration mensuelle
            acte_depot: 0 = Initial, 1 = Rectificatif
            custom_items: Liste d'opérations personnalisées (factures sélectionnées). Si omis, déduit automatiquement.
            
        Returns:
            Tuple (xml_str, warnings_list)
        """
        from models import DeclarationMensuelle, RetenueSource, RetenueDetail, FactureAchat, Societe, Tiers, FactureAchat
        from sqlalchemy.orm import selectinload

        warnings: List[str] = []

        session = self.db_manager.get_session() if self.db_manager is not None else None
        if not session:
            raise RuntimeError("Impossible d'obtenir une session de base de données.")

        try:
            decl = (
                session.query(DeclarationMensuelle)
                .options(
                    selectinload(DeclarationMensuelle.societe),
                    selectinload(DeclarationMensuelle.retenue_source).selectinload(RetenueSource.details),
                )
                .filter_by(id=declaration_id)
                .first()
            )
            if not decl:
                raise ValueError(f"Déclaration introuvable (ID={declaration_id}).")

            soc = decl.societe
            if not soc:
                raise ValueError("Société déclarante introuvable pour cette déclaration.")

            annee = decl.annee or datetime.now().year
            mois = decl.mois or 1
            mois_str = f"{mois:02d}"

            # ── 1. Validation & Données du Déclarant ───────────────────────
            mf_declarant, _ = parse_matricule_fiscal(soc.identifiant_fiscal)
            if not mf_declarant:
                mf_declarant = sanitize_tej_text(soc.identifiant_fiscal or "0000000X")
                warnings.append(
                    f"Le matricule fiscal de la société ({soc.identifiant_fiscal}) ne respecte pas le format officiel "
                    f"7 chiffres + 1 lettre (ex: 1234567A). Vérifiez la fiche société."
                )

            # Catégorie du contribuable : PM (Personne Morale) ou PP (Personne Physique)
            _nat_soc = str(getattr(soc, "nature_dossier", "") or "").strip().upper()
            if _nat_soc == "PP":
                cat_declarant = "PP"
            elif _nat_soc == "PM":
                cat_declarant = "PM"
            elif getattr(soc, 'type_activite', '') and "physique" in str(soc.type_activite).lower():
                cat_declarant = "PP"
            else:
                cat_declarant = "PM"

            # ── 2. Construction de l'arbre XML ───────────────────────────
            root = ET.Element("DeclarationsRS", {
                "xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance",
                "VersionSchema": "1.0",
                "xsi:noNamespaceSchemaLocation": "DeclarationRS_v2.30.xsd"
            })

            # Bloc Declarant
            el_declarant = ET.SubElement(root, "Declarant")
            ET.SubElement(el_declarant, "TypeIdentifiant").text = "1"
            ET.SubElement(el_declarant, "Identifiant").text = mf_declarant
            ET.SubElement(el_declarant, "CategorieContribuable").text = cat_declarant

            # Bloc ReferenceDeclaration
            el_ref = ET.SubElement(root, "ReferenceDeclaration")
            ET.SubElement(el_ref, "ActeDepot").text = str(acte_depot)
            ET.SubElement(el_ref, "AnneeDepot").text = str(annee)
            ET.SubElement(el_ref, "MoisDepot").text = mois_str

            # Bloc(s) certificats : AjouterCertificats (Initial ou Rectif. ajout),
            # ModifierCertificats, SupprimerCertificats, ou Mixte (les 3 blocs dans l'ordre XSD TEJ)
            is_mixed_rectif = (
                acte_depot == 1
                and custom_items is not None
                and rectif_action == "Mixte"
            )
            if is_mixed_rectif:
                buckets_xml: Dict[str, ET.Element] = {
                    "Ajouter": ET.Element("AjouterCertificats"),
                    "Modifier": ET.Element("ModifierCertificats"),
                    "Supprimer": ET.Element("SupprimerCertificats"),
                }
                el_ajouter = buckets_xml["Ajouter"]
            else:
                buckets_xml = {}
                if acte_depot == 1 and rectif_action == "Modifier":
                    container_tag = "ModifierCertificats"
                elif acte_depot == 1 and rectif_action == "Supprimer":
                    container_tag = "SupprimerCertificats"
                else:
                    container_tag = "AjouterCertificats"
                el_ajouter = ET.SubElement(root, container_tag)

            # ── 3. Construction des certificats ───────────────────────────
            if custom_items is not None:
                # ── Cas A : Utilisation des factures / opérations sélectionnées ──
                if not custom_items:
                    warnings.append("Aucune facture d'achat sélectionnée pour l'exportation TEJ.")

                # Déterminer le mode de génération :
                #   - Mode individuel (par défaut) : chaque item → 1 certificat
                #   - Mode groupé (opt-in) : items avec même groupe_id → 1 certificat par groupe
                # Le mode est signalé par la présence d'un "groupe_id" non-None sur au moins un item.
                has_groups = any(item.get("groupe_id") is not None for item in custom_items if item.get("selected"))

                if has_groups:
                    # ── Mode groupé : regroupement par groupe_id ──
                    grouped_custom: Dict[str, List[Dict[str, Any]]] = {}
                    for item in custom_items:
                        if not item.get("selected"):
                            continue
                        gid = item.get("groupe_id")
                        t_id = item.get('tiers_id')
                        f_nom = item.get('fournisseur_nom') or "Inconnu"
                        if gid is not None:
                            key = f"grp_{gid}"
                        else:
                            # Item sans groupe → certificat individuel
                            key = f"solo_{item.get('facture_id', id(item))}"
                        grouped_custom.setdefault(key, []).append(item)
                else:
                    # ── Mode individuel (défaut CDC) : 1 facture = 1 certificat ──
                    grouped_custom = {}
                    for item in custom_items:
                        if not item.get("selected"):
                            continue
                        key = f"solo_{item.get('facture_id', id(item))}"
                        grouped_custom[key] = [item]

                cert_idx = 1
                used_refs_a: set[str] = set()
                for group_key, items_list in grouped_custom.items():
                    first_item = items_list[0]
                    nom_ben = sanitize_tej_text(first_item.get('fournisseur_nom') or f"Fournisseur_{cert_idx}")
                    mf_ben, _ = parse_matricule_fiscal(first_item.get('fournisseur_mf'))
                    cin_ben = parse_cin_number(first_item.get('fournisseur_cin'))
                    adresse_ben = sanitize_tej_text(first_item.get('fournisseur_adresse') or "Tunis") or "Tunis"
                    activite_ben = "Fournisseur"
                    email_ben = (first_item.get('fournisseur_email') or f"contact@fournisseur{cert_idx}.tn").strip()
                    tel_ben = re.sub(r"\D", "", first_item.get('fournisseur_tel') or "71000000") or "71000000"
                    if len(tel_ben) < 8:
                        tel_ben = tel_ben.ljust(8, "0")

                    # CategorieContribuable du bénéficiaire : basé sur type_tiers (PP/PM)
                    # PP = Personne Physique (CIN ou type_tiers contient 'physique')
                    # PM = Personne Morale (MF ou type_tiers contient 'morale' ou 'société')
                    _type_tiers_raw = str(first_item.get('type_tiers') or '').lower()
                    if 'physique' in _type_tiers_raw or 'pp' == _type_tiers_raw:
                        cat_ben = "PP"
                    elif 'morale' in _type_tiers_raw or 'pm' == _type_tiers_raw or 'société' in _type_tiers_raw or 'societe' in _type_tiers_raw:
                        cat_ben = "PM"
                    elif mf_ben and not cin_ben:
                        # MF sans CIN → supposer PM (défaut habituel)
                        cat_ben = "PM"
                    else:
                        # CIN ou pas d'identifiant → PP
                        cat_ben = "PP"

                    # ref_declarant : strictement <= 15 caractères (exigence schéma DGI TEJ)
                    raw_ref_a = first_item.get('ref_declarant') or first_item.get('facture_numero') or ""
                    ref_cert = sanitize_tej_ref(
                        raw_ref_a,
                        fallback=f"C{annee % 100:02d}{mois_str}-{cert_idx:03d}",
                        used_refs=used_refs_a,
                        max_len=15,
                    )
                    if raw_ref_a and len(sanitize_tej_text(raw_ref_a, max_len=50)) > 15:
                        warnings.append(
                            f"Référence certificat « {raw_ref_a} » (> 15 car. TEJ) normalisée en « {ref_cert} »."
                        )

                    # Avertir si une facture sélectionnée possède déjà une RS dans un autre mois
                    if first_item.get("rs_existante_autre_mois"):
                        warnings.append(
                            f"Attention (risque de doublon) : la facture « {first_item.get('facture_numero', ref_cert)} » "
                            f"({nom_ben}) possède déjà une retenue à la source saisie dans la déclaration "
                            f"{first_item.get('rs_autre_mois_periode', 'antérieure')}."
                        )

                    # date_paiement : saisie par l'utilisateur ou date de paiement facture ;
                    # à défaut, date de la facture (puis 28/MM/AAAA uniquement si aucune date facture)
                    date_pay_str = str(first_item.get('date_paiement') or "").strip()
                    if not date_pay_str:
                        date_fac_fb = str(first_item.get('date_facture_str') or "").strip()
                        if date_fac_fb:
                            date_pay_str = date_fac_fb
                        else:
                            date_pay_str = f"28/{mois_str}/{annee}"
                            warnings.append(
                                f"Certificat N°{cert_idx} ({nom_ben}) : date de paiement et date facture absentes. "
                                f"Date de remplacement utilisée : 28/{mois_str}/{annee}."
                            )
                    m_date = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", date_pay_str)
                    if m_date:
                        date_pay_str = f"{int(m_date.group(1)):02d}/{int(m_date.group(2)):02d}/{m_date.group(3)}"

                    if is_mixed_rectif:
                        item_act = str(first_item.get("rectif_action") or "").strip()
                        if item_act not in ("Ajouter", "Modifier", "Supprimer"):
                            item_act = "Modifier" if first_item.get("already_declared_tej") else "Ajouter"
                        parent_certs = buckets_xml[item_act]
                    else:
                        parent_certs = el_ajouter
                    el_cert = ET.SubElement(parent_certs, "Certificat")
                    el_ben = ET.SubElement(el_cert, "Beneficiaire")
                    el_id_tax = ET.SubElement(el_ben, "IdTaxpayer")

                    if mf_ben:
                        el_mf = ET.SubElement(el_id_tax, "MatriculeFiscal")
                        ET.SubElement(el_mf, "TypeIdentifiant").text = "1"
                        ET.SubElement(el_mf, "Identifiant").text = mf_ben
                        ET.SubElement(el_mf, "CategorieContribuable").text = cat_ben  # PM ou PP selon type_tiers
                    elif cin_ben:
                        el_cin = ET.SubElement(el_id_tax, "CIN")
                        ET.SubElement(el_cin, "TypeIdentifiant").text = "2"
                        ET.SubElement(el_cin, "Identifiant").text = cin_ben
                        dn_val = first_item.get('fournisseur_date_naissance')
                        dn_str = ""
                        if dn_val:
                            if hasattr(dn_val, 'strftime'):
                                dn_str = dn_val.strftime("%d/%m/%Y")
                            else:
                                dn_str = str(dn_val)
                        if not dn_str:
                            dn_str = "01/01/1980"
                            warnings.append(
                                f"Le bénéficiaire « {nom_ben} » (CIN: {cin_ben}) n'a pas de date de naissance dans sa fiche tiers. "
                                f"Date par défaut '01/01/1980' utilisée."
                            )
                        ET.SubElement(el_cin, "DateNaissance").text = dn_str
                        ET.SubElement(el_cin, "CategorieContribuable").text = "PP"
                    else:
                        el_cin = ET.SubElement(el_id_tax, "CIN")
                        ET.SubElement(el_cin, "TypeIdentifiant").text = "2"
                        ET.SubElement(el_cin, "Identifiant").text = f"{cert_idx:08d}"
                        ET.SubElement(el_cin, "DateNaissance").text = "01/01/1980"
                        ET.SubElement(el_cin, "CategorieContribuable").text = "PP"
                        warnings.append(f"Le bénéficiaire « {nom_ben} » n'a ni matricule fiscal ni CIN renseigné. Un identifiant par défaut a été généré.")

                    ET.SubElement(el_ben, "Resident").text = "1"
                    ET.SubElement(el_ben, "NometprenonOuRaisonsociale").text = nom_ben
                    ET.SubElement(el_ben, "Adresse").text = adresse_ben
                    ET.SubElement(el_ben, "Activite").text = activite_ben

                    el_contact = ET.SubElement(el_ben, "InfosContact")
                    ET.SubElement(el_contact, "AdresseMail").text = email_ben
                    ET.SubElement(el_contact, "NumTel").text = tel_ben

                    ET.SubElement(el_cert, "DatePayement").text = date_pay_str
                    ET.SubElement(el_cert, "Ref_certif_chez_declarant").text = ref_cert

                    el_liste_op = ET.SubElement(el_cert, "ListeOperations")

                    # Accumulateurs en millimes (entiers) pour éviter les erreurs flottantes
                    tot_ht_mm = 0
                    tot_tva_mm = 0
                    tot_rs_mm = 0
                    tot_ttc_mm = 0
                    tot_rs_tva_mm = 0

                    for op in items_list:
                        taux_rs = float(op.get('taux_rs_custom', op.get('taux_rs', 0.015)))
                        code_dgi = _infer_purchase_code_for_taux(
                            taux_rs,
                            int(op.get('code_dgi', 32)),
                            allow_loyer=bool(op.get('is_loyer')),
                        )
                        id_type_op = DGI_TO_TEJ_OPERATION.get(code_dgi, "RS7_000001")
                        op_dt = op.get("date_facture")
                        if hasattr(op_dt, "year"):
                            op_annee = int(op_dt.year)
                        else:
                            _m_y = re.search(r"(\d{4})", str(op.get("date_facture_str") or ""))
                            op_annee = int(_m_y.group(1)) if _m_y else annee

                        bases_tva = op.get('bases_tva')
                        if bases_tva:
                            # ── Point 4 : Multi-opérations avec calcul distinct par taux de TVA ──
                            for tranche in bases_tva:
                                tr_ht = float(tranche.get('ht', 0.0))
                                tr_taux_tva = float(tranche.get('taux', 19.0))
                                (
                                    tr_ht_mm,
                                    tr_taux_int,
                                    tr_tva_mm,
                                    tr_ttc_mm,
                                    tr_rs_mm,
                                    tr_net_mm,
                                ) = _compute_tej_operation_millimes(
                                    tr_ht, tr_taux_tva, taux_rs, is_rs_tva=(code_dgi == 33)
                                )

                                tot_ht_mm += tr_ht_mm
                                tot_tva_mm += tr_tva_mm
                                tot_ttc_mm += tr_ttc_mm
                                tot_rs_mm += tr_rs_mm

                                el_op = ET.SubElement(el_liste_op, "Operation", {"IdTypeOperation": id_type_op})
                                ET.SubElement(el_op, "AnneeFacturation").text = str(op_annee)
                                ET.SubElement(el_op, "CNPC").text = "0"
                                ET.SubElement(el_op, "P_Charge").text = "0"
                                ET.SubElement(el_op, "MontantHT").text = str(tr_ht_mm)
                                ET.SubElement(el_op, "TauxRS").text = f"{taux_rs * 100:.2f}".rstrip("0").rstrip(".") if taux_rs > 0 else "0"
                                ET.SubElement(el_op, "TauxTVA").text = str(tr_taux_int)
                                ET.SubElement(el_op, "MontantTVA").text = str(tr_tva_mm)
                                ET.SubElement(el_op, "MontantTTC").text = str(tr_ttc_mm)
                                ET.SubElement(el_op, "MontantRS").text = str(tr_rs_mm)
                                if code_dgi == 33:
                                    tot_rs_tva_mm += tr_rs_mm
                                    el_taxe_add = ET.SubElement(el_op, "TaxeAdditionnelle", {"Code": "RSTVA25", "Taux": "25"})
                                    el_taxe_add.text = str(tr_rs_mm)
                                ET.SubElement(el_op, "MontantNetServi").text = str(tr_net_mm)
                        else:
                            # Tranche unique de fallback
                            m_ht = float(op.get('total_ht', 0.0))
                            m_tva = float(op.get('total_tva', 0.0))
                            taux_tva = 19.0
                            if m_ht > 0 and m_tva > 0:
                                taux_tva = round((m_tva / m_ht) * 100)
                            elif near_zero(m_tva):  # TVA nulle à ½ millime près
                                taux_tva = 0.0

                            (
                                m_ht_mm,
                                taux_tva_int,
                                m_tva_mm,
                                m_ttc_mm,
                                m_rs_mm,
                                net_mm,
                            ) = _compute_tej_operation_millimes(
                                m_ht, taux_tva, taux_rs, is_rs_tva=(code_dgi == 33)
                            )

                            tot_ht_mm += m_ht_mm
                            tot_tva_mm += m_tva_mm
                            tot_ttc_mm += m_ttc_mm
                            tot_rs_mm += m_rs_mm

                            el_op = ET.SubElement(el_liste_op, "Operation", {"IdTypeOperation": id_type_op})
                            ET.SubElement(el_op, "AnneeFacturation").text = str(op_annee)
                            ET.SubElement(el_op, "CNPC").text = "0"
                            ET.SubElement(el_op, "P_Charge").text = "0"
                            ET.SubElement(el_op, "MontantHT").text = str(m_ht_mm)
                            ET.SubElement(el_op, "TauxRS").text = f"{taux_rs * 100:.2f}".rstrip("0").rstrip(".") if taux_rs > 0 else "0"
                            ET.SubElement(el_op, "TauxTVA").text = str(taux_tva_int)
                            ET.SubElement(el_op, "MontantTVA").text = str(m_tva_mm)
                            ET.SubElement(el_op, "MontantTTC").text = str(m_ttc_mm)
                            ET.SubElement(el_op, "MontantRS").text = str(m_rs_mm)
                            if code_dgi == 33:
                                tot_rs_tva_mm += m_rs_mm
                                el_taxe_add = ET.SubElement(el_op, "TaxeAdditionnelle", {"Code": "RSTVA25", "Taux": "25"})
                                el_taxe_add.text = str(m_rs_mm)
                            ET.SubElement(el_op, "MontantNetServi").text = str(net_mm)

                    el_tot = ET.SubElement(el_cert, "TotalPayement")
                    ET.SubElement(el_tot, "TotalMontantHT").text = str(tot_ht_mm)
                    ET.SubElement(el_tot, "TotalMontantTVA").text = str(tot_tva_mm)
                    ET.SubElement(el_tot, "TotalMontantTTC").text = str(tot_ttc_mm)
                    ET.SubElement(el_tot, "TotalMontantRS").text = str(tot_rs_mm)
                    if tot_rs_tva_mm > 0:
                        el_tot_taxes = ET.SubElement(el_tot, "TotalTaxes")
                        ET.SubElement(el_tot_taxes, "TotalTaxeAdditionnelle", {
                            "Code": "RSTVA25",
                        }).text = str(tot_rs_tva_mm)
                    ET.SubElement(el_tot, "TotalMontantNetServi").text = str(tot_ttc_mm - tot_rs_mm)

                    cert_idx += 1

                if is_mixed_rectif:
                    any_appended = False
                    for act_key in ("Ajouter", "Modifier", "Supprimer"):
                        if len(buckets_xml[act_key]) > 0:
                            root.append(buckets_xml[act_key])
                            any_appended = True
                    if not any_appended:
                        root.append(buckets_xml["Ajouter"])

            else:
                # ── Cas B : Fallback automatique (sauf si l'utilisateur a choisi explicitement "Retenues saisies") ──
                if not force_retenues:
                    auto_invoices = self.load_invoices_for_tej(declaration_id, seuil_ttc=1000.0, include_under_threshold=False)
                    if auto_invoices:
                        return self.generate_xml(
                            declaration_id, acte_depot, custom_items=auto_invoices, rectif_action=rectif_action
                        )

                # Si aucune facture d'achat >= 1000 DT, lire les lignes RetenueDetail (hors salaires codes 1/2/3)
                from constants import RS_CODES_SALAIRES_HORS_TEJ
                all_details: List[RetenueDetail] = []
                for rs in decl.retenue_source:
                    if rs.code in RS_CODES_SALAIRES_HORS_TEJ:
                        continue
                    for det in rs.details:
                        if getattr(det, 'statut_tej', 'Actif') != 'Annulé':
                            all_details.append(det)

                if only_confirmed_tej:
                    confirmed_only = [
                        d for d in all_details
                        if (getattr(d, "ref_tej", None) or "").strip()
                    ]
                    if confirmed_only:
                        all_details = confirmed_only

                if not all_details:
                    warnings.append("Aucune ligne de retenue ou facture éligible trouvée pour cette déclaration.")

                grouped_certs: Dict[str, List[RetenueDetail]] = {}
                for d in all_details:
                    if only_confirmed_tej and (getattr(d, "num_cert", None) or "").strip():
                        key = f"cert_{str(d.num_cert).strip().upper()}_{d.id}"
                    else:
                        key = f"{d.tiers_id}_{d.nom_beneficiaire}" if d.tiers_id else f"name_{d.nom_beneficiaire}"
                    grouped_certs.setdefault(key, []).append(d)

                cert_idx = 1
                used_refs_b: set[str] = set()
                for group_key, details_list in grouped_certs.items():
                    first_d = details_list[0]

                    tiers: Optional[Tiers] = None
                    if first_d.tiers_id:
                        tiers = session.query(Tiers).filter_by(id=first_d.tiers_id).first()

                    nom_ben = sanitize_tej_text(first_d.nom_beneficiaire or (tiers.nom if tiers else "Bénéficiaire"))
                    if not nom_ben:
                        nom_ben = f"Beneficiaire_{cert_idx}"

                    mf_ben, _ = parse_matricule_fiscal(first_d.identifiant_fiscal_beneficiaire or (tiers.identifiant_fiscal if tiers else None))
                    cin_ben = parse_cin_number(first_d.cin_beneficiaire or (tiers.cin if tiers else None))

                    adresse_ben = sanitize_tej_text(tiers.adresse if tiers else "Tunis") or "Tunis"
                    activite_ben = sanitize_tej_text(tiers.notes if tiers else "Fournisseur") or "Fournisseur"
                    email_ben = (tiers.email if tiers and tiers.email else f"contact@fournisseur{cert_idx}.tn").strip()
                    raw_tel = str(getattr(tiers, 'telephone', '') or "71000000") if tiers else "71000000"
                    tel_ben = re.sub(r"\D", "", raw_tel)
                    if len(tel_ben) < 8:
                        tel_ben = tel_ben.ljust(8, "0")

                    raw_ref_b = first_d.num_cert or first_d.ref_tej or ""
                    ref_cert = sanitize_tej_ref(
                        raw_ref_b,
                        fallback=f"C{annee % 100:02d}{mois_str}-{cert_idx:03d}",
                        used_refs=used_refs_b,
                        max_len=15,
                    )

                    date_pay_str = f"28/{mois_str}/{annee}"
                    if first_d.date_paiement:
                        date_pay_str = first_d.date_paiement.strip()
                    elif first_d.date_creation:
                        date_pay_str = first_d.date_creation.strip()

                    m_date = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", date_pay_str)
                    if m_date:
                        date_pay_str = f"{int(m_date.group(1)):02d}/{int(m_date.group(2)):02d}/{m_date.group(3)}"

                    # CategorieContribuable du bénéficiaire (cas B) : basé sur type_personne (PP/PM) du tiers ORM
                    _type_tiers_b = str(
                        getattr(tiers, 'type_personne', '') or getattr(tiers, 'type_tiers', '') or ''
                    ).strip().lower()
                    if 'physique' in _type_tiers_b or 'pp' == _type_tiers_b:
                        cat_ben = "PP"
                    elif 'morale' in _type_tiers_b or 'pm' == _type_tiers_b or 'société' in _type_tiers_b or 'societe' in _type_tiers_b:
                        cat_ben = "PM"
                    elif mf_ben and not cin_ben:
                        cat_ben = "PM"
                    else:
                        cat_ben = "PP"

                    el_cert = ET.SubElement(el_ajouter, "Certificat")
                    el_ben = ET.SubElement(el_cert, "Beneficiaire")
                    el_id_tax = ET.SubElement(el_ben, "IdTaxpayer")

                    if mf_ben:
                        el_mf = ET.SubElement(el_id_tax, "MatriculeFiscal")
                        ET.SubElement(el_mf, "TypeIdentifiant").text = "1"
                        ET.SubElement(el_mf, "Identifiant").text = mf_ben
                        ET.SubElement(el_mf, "CategorieContribuable").text = cat_ben  # PM ou PP selon type_tiers
                    elif cin_ben:
                        el_cin = ET.SubElement(el_id_tax, "CIN")
                        ET.SubElement(el_cin, "TypeIdentifiant").text = "2"
                        ET.SubElement(el_cin, "Identifiant").text = cin_ben
                        dn_val = getattr(tiers, 'date_naissance', None) if tiers is not None else None
                        dn_str = ""
                        if dn_val:
                            if hasattr(dn_val, 'strftime'):
                                dn_str = dn_val.strftime("%d/%m/%Y")
                            else:
                                dn_str = str(dn_val)
                        if not dn_str:
                            dn_str = "01/01/1980"
                            warnings.append(
                                f"Le bénéficiaire « {nom_ben} » (CIN: {cin_ben}) n'a pas de date de naissance dans sa fiche tiers. "
                                f"Date par défaut '01/01/1980' utilisée."
                            )
                        ET.SubElement(el_cin, "DateNaissance").text = dn_str
                        ET.SubElement(el_cin, "CategorieContribuable").text = "PP"
                    else:
                        el_cin = ET.SubElement(el_id_tax, "CIN")
                        ET.SubElement(el_cin, "TypeIdentifiant").text = "2"
                        ET.SubElement(el_cin, "Identifiant").text = f"{cert_idx:08d}"
                        ET.SubElement(el_cin, "DateNaissance").text = "01/01/1980"
                        ET.SubElement(el_cin, "CategorieContribuable").text = "PP"
                        warnings.append(f"Le bénéficiaire « {nom_ben} » n'a ni matricule fiscal ni CIN renseigné. Un identifiant par défaut a été généré.")

                    ET.SubElement(el_ben, "Resident").text = "1"
                    ET.SubElement(el_ben, "NometprenonOuRaisonsociale").text = nom_ben
                    ET.SubElement(el_ben, "Adresse").text = adresse_ben
                    ET.SubElement(el_ben, "Activite").text = activite_ben

                    el_contact = ET.SubElement(el_ben, "InfosContact")
                    ET.SubElement(el_contact, "AdresseMail").text = email_ben
                    ET.SubElement(el_contact, "NumTel").text = tel_ben

                    ET.SubElement(el_cert, "DatePayement").text = date_pay_str
                    ET.SubElement(el_cert, "Ref_certif_chez_declarant").text = ref_cert

                    el_liste_op = ET.SubElement(el_cert, "ListeOperations")

                    tot_ht_mm = 0
                    tot_tva_mm = 0
                    tot_rs_mm = 0
                    tot_ttc_mm = 0
                    tot_rs_tva_mm = 0

                    for det in details_list:
                        d_any: Any = det
                        base = float(d_any.base_retenue or 0.0)
                        raw_t_b = float(d_any.taux_retenue or 0.0)
                        taux = (raw_t_b / 100.0) if raw_t_b > 0.5 else raw_t_b
                        code_dgi = int(d_any.code_retenue or 29)

                        id_type_op = DGI_TO_TEJ_OPERATION.get(code_dgi)
                        if not id_type_op:
                            for t_ref, op_ref in TAUX_TO_TEJ_OPERATION:
                                if abs(taux - t_ref) < 0.003:
                                    id_type_op = op_ref
                                    break
                        if not id_type_op:
                            id_type_op = "RS7_000001"

                        # Vérifier si ce RetenueDetail regroupe plusieurs factures (détail par taux TVA)
                        linked_facs = (
                            session.query(FactureAchat)
                            .filter_by(retenue_detail_id=det.id)
                            .all()
                        )
                        if linked_facs:
                            from reglement_groupe_dialog_qt import calculer_detail_tva_factures
                            tranches_tva = calculer_detail_tva_factures(session, [fa.id for fa in linked_facs])
                        elif d_any.facture_achat_id:
                            from reglement_groupe_dialog_qt import calculer_detail_tva_factures
                            tranches_tva = calculer_detail_tva_factures(session, [int(d_any.facture_achat_id)])
                        else:
                            tranches_tva = []

                        if tranches_tva:
                            for tr in tranches_tva:
                                tr_ht = float(tr["ht"])
                                tr_taux_tva = float(tr["taux"])
                                (
                                    tr_ht_mm,
                                    tr_taux_int,
                                    tr_tva_mm,
                                    tr_ttc_mm,
                                    tr_rs_mm,
                                    tr_net_mm,
                                ) = _compute_tej_operation_millimes(
                                    tr_ht, tr_taux_tva, taux, is_rs_tva=(code_dgi == 33)
                                )

                                tot_ht_mm += tr_ht_mm
                                tot_tva_mm += tr_tva_mm
                                tot_rs_mm += tr_rs_mm
                                tot_ttc_mm += tr_ttc_mm

                                el_op = ET.SubElement(el_liste_op, "Operation", {"IdTypeOperation": id_type_op})
                                ET.SubElement(el_op, "AnneeFacturation").text = str(annee)
                                ET.SubElement(el_op, "CNPC").text = "0"
                                ET.SubElement(el_op, "P_Charge").text = "0"
                                ET.SubElement(el_op, "MontantHT").text = str(tr_ht_mm)
                                ET.SubElement(el_op, "TauxRS").text = f"{taux * 100:.2f}".rstrip("0").rstrip(".") if taux > 0 else "0"
                                ET.SubElement(el_op, "TauxTVA").text = str(tr_taux_int)
                                ET.SubElement(el_op, "MontantTVA").text = str(tr_tva_mm)
                                ET.SubElement(el_op, "MontantTTC").text = str(tr_ttc_mm)
                                ET.SubElement(el_op, "MontantRS").text = str(tr_rs_mm)

                                if code_dgi == 33:
                                    tot_rs_tva_mm += tr_rs_mm
                                    el_taxe_add = ET.SubElement(el_op, "TaxeAdditionnelle", {"Code": "RSTVA25", "Taux": "25"})
                                    el_taxe_add.text = str(tr_rs_mm)

                                ET.SubElement(el_op, "MontantNetServi").text = str(tr_net_mm)
                            continue

                        taux_tva = 19.0
                        montant_tva = 0.0
                        montant_ht = base
                        montant_ttc = base

                        if d_any.facture_achat_id:
                            fa = session.query(FactureAchat).filter_by(id=d_any.facture_achat_id).first()
                            if fa:
                                fa_any: Any = fa
                                montant_ht = float(fa_any.base_19 or fa_any.base_13 or fa_any.base_7 or fa_any.base_0 or base)
                                montant_tva = float(fa_any.total_tva or 0.0)
                                montant_ttc = float(montant_ht + montant_tva)
                                taux_tva = 19.0 if fa_any.tva_19 else (13.0 if fa_any.tva_13 else (7.0 if fa_any.tva_7 else 0.0))

                        if near_zero(montant_tva) and montant_ttc == base and base > 0 and not d_any.facture_achat_id:
                            if code_dgi in (4, 5, 11) or getattr(d_any, "contrat_location_id", None):
                                montant_ht = round(float(base), 3)
                                taux_tva = 0.0
                            else:
                                montant_ht = round(float(base) / 1.19, 3)
                                taux_tva = 19.0

                        (
                            m_ht_mm,
                            taux_tva_int,
                            m_tva_mm,
                            m_ttc_mm,
                            m_rs_mm,
                            m_net_mm,
                        ) = _compute_tej_operation_millimes(
                            montant_ht, taux_tva, taux, is_rs_tva=(code_dgi == 33)
                        )

                        tot_ht_mm += m_ht_mm
                        tot_tva_mm += m_tva_mm
                        tot_rs_mm += m_rs_mm
                        tot_ttc_mm += m_ttc_mm

                        el_op = ET.SubElement(el_liste_op, "Operation", {"IdTypeOperation": id_type_op})
                        ET.SubElement(el_op, "AnneeFacturation").text = str(annee)
                        ET.SubElement(el_op, "CNPC").text = "0"
                        ET.SubElement(el_op, "P_Charge").text = "0"
                        ET.SubElement(el_op, "MontantHT").text = str(m_ht_mm)
                        ET.SubElement(el_op, "TauxRS").text = f"{taux * 100:.2f}".rstrip("0").rstrip(".") if taux > 0 else "0"
                        ET.SubElement(el_op, "TauxTVA").text = str(taux_tva_int)
                        ET.SubElement(el_op, "MontantTVA").text = str(m_tva_mm)
                        ET.SubElement(el_op, "MontantTTC").text = str(m_ttc_mm)
                        ET.SubElement(el_op, "MontantRS").text = str(m_rs_mm)

                        if code_dgi == 33:
                            tot_rs_tva_mm += m_rs_mm
                            el_taxe_add = ET.SubElement(el_op, "TaxeAdditionnelle", {"Code": "RSTVA25", "Taux": "25"})
                            el_taxe_add.text = str(m_rs_mm)

                        ET.SubElement(el_op, "MontantNetServi").text = str(m_net_mm)

                    el_tot = ET.SubElement(el_cert, "TotalPayement")
                    ET.SubElement(el_tot, "TotalMontantHT").text  = str(tot_ht_mm)
                    ET.SubElement(el_tot, "TotalMontantTVA").text = str(tot_tva_mm)
                    ET.SubElement(el_tot, "TotalMontantTTC").text = str(tot_ttc_mm)
                    ET.SubElement(el_tot, "TotalMontantRS").text  = str(tot_rs_mm)

                    if tot_rs_tva_mm > 0:
                        el_tot_taxes = ET.SubElement(el_tot, "TotalTaxes")
                        ET.SubElement(el_tot_taxes, "TotalTaxeAdditionnelle", {
                            "Code": "RSTVA25",
                            "Montant": str(tot_rs_tva_mm)
                        })

                    ET.SubElement(el_tot, "TotalMontantNetServi").text = str(tot_ttc_mm - tot_rs_mm)

                    cert_idx += 1

            # ── 4. Formatage du XML (Pretty Print) ────────────────────────
            raw_xml = ET.tostring(root, encoding="utf-8")
            parsed = minidom.parseString(raw_xml)
            pretty_xml = parsed.toprettyxml(indent="  ", encoding="utf-8").decode("utf-8")

            pretty_lines = [line for line in pretty_xml.splitlines() if line.strip()]
            final_xml = "\n".join(pretty_lines)

            return final_xml, warnings

        finally:
            session.close()

    def sync_tiers_from_tej_export(
        self,
        items: List[Dict[str, Any]]
    ) -> List[str]:
        """Met à jour les fiches Tiers de la base depuis les données utilisées dans l'export TEJ.

        Pour chaque fournisseur présent dans les items sélectionnés (ayant un tiers_id),
        on met à jour les champs manquants ou les champs RS corrigés par l'utilisateur :

        Champs identitaires (mise à jour si vide en base) :
          - identifiant_fiscal : matricule fiscal saisi
          - cin                : CIN saisi
          - adresse            : adresse saisie
          - email              : email saisi
          - telephone          : téléphone saisi

        Champs RS (mis à jour systématiquement si le fournisseur était assujetti) :
          - rs_applicable  : True  (confirmé par la présence dans le TEJ)
          - rs_defaut_taux : taux_rs_custom (% potentiellement corrigé dans le dialog)
          - rs_defaut_code : code_dgi

        Returns:
            Liste de messages décrivant les mises à jour effectuées.
        """
        from models import Tiers

        updates: List[str] = []
        session = self.db_manager.get_session() if self.db_manager is not None else None
        if not session:
            return updates

        try:
            # Dédupliquer par tiers_id (un tiers peut avoir plusieurs factures)
            seen_tiers: Dict[int, Dict[str, Any]] = {}
            for item in items:
                if not item.get("selected"):
                    continue
                t_id = item.get("tiers_id")
                if not t_id:
                    continue
                # Garder le premier item par tiers (ou celui avec le taux custom modifié)
                if t_id not in seen_tiers:
                    seen_tiers[t_id] = item
                else:
                    # Si taux_rs_custom ≠ taux_rs → l'utilisateur l'a corrigé, priorité à ce taux
                    prev = seen_tiers[t_id]
                    if abs(float(item.get("taux_rs_custom", item.get("taux_rs", 0))) -
                           float(item.get("taux_rs", 0))) > 1e-6:
                        seen_tiers[t_id] = item

            for t_id, item in seen_tiers.items():
                tiers = session.query(Tiers).filter_by(id=t_id).first()
                if not tiers:
                    continue

                nom_fournisseur = item.get("fournisseur_nom", f"Tiers {t_id}")
                changed_fields: List[str] = []

                # ── Champs identitaires : mise à jour si vide en base ──────────
                mf_item = (item.get("fournisseur_mf") or "").strip()
                if mf_item and not (tiers.identifiant_fiscal or "").strip():
                    tiers.identifiant_fiscal = mf_item
                    changed_fields.append(f"MF={mf_item}")

                cin_item = (item.get("fournisseur_cin") or "").strip()
                if cin_item and not (tiers.cin or "").strip():
                    tiers.cin = cin_item
                    changed_fields.append(f"CIN={cin_item}")

                adresse_item = (item.get("fournisseur_adresse") or "").strip()
                if adresse_item and adresse_item.lower() not in ("tunisie", "tunis") and not (tiers.adresse or "").strip():
                    tiers.adresse = adresse_item
                    changed_fields.append(f"Adresse='{adresse_item[:30]}'")

                email_item = (item.get("fournisseur_email") or "").strip()
                # Éviter les emails fictifs générés automatiquement
                if (email_item
                        and "@fournisseur" not in email_item
                        and not (tiers.email or "").strip()):
                    tiers.email = email_item
                    changed_fields.append(f"Email={email_item}")

                tel_item = re.sub(r"\D", "", item.get("fournisseur_tel") or "")
                if (tel_item
                        and tel_item not in ("71000000", "71000001", "71000002")
                        and not re.sub(r"\D", "", tiers.telephone or "").strip()):
                    tiers.telephone = tel_item
                    changed_fields.append(f"Tél={tel_item}")

                # ── Champs RS : mise à jour systématique si fournisseur assujetti ──
                if not item.get("is_loyer") and (item.get("is_supplier_rs") or item.get("is_assujettie_rs")):
                    taux_custom = float(item.get("taux_rs_custom", item.get("taux_rs", 0.0)))
                    code_dgi = _infer_purchase_code_for_taux(
                        taux_custom,
                        int(item.get("code_dgi", 32)),
                        allow_loyer=False,
                    )

                    if not tiers.rs_applicable:
                        tiers.rs_applicable = True
                        changed_fields.append("RS applicable=Oui")

                    # Mettre à jour le taux si l'utilisateur l'a corrigé dans le dialog (stocké en décimal ex: 0.015)
                    taux_dec = (taux_custom / 100.0) if taux_custom > 0.5 else taux_custom
                    taux_en_pct = taux_dec * 100.0
                    taux_base_actuel = float(tiers.rs_defaut_taux or 0.0)
                    taux_base_norm = taux_base_actuel if taux_base_actuel > 0.5 else (taux_base_actuel * 100.0)

                    if abs(taux_en_pct - taux_base_norm) > 0.001 or taux_base_actuel > 0.5:
                        tiers.rs_defaut_taux = round(taux_dec, 6)
                        changed_fields.append(f"Taux RS={taux_en_pct:.2f}%")

                    if tiers.rs_defaut_code != code_dgi:
                        tiers.rs_defaut_code = code_dgi
                        changed_fields.append(f"Code DGI={code_dgi}")

                if changed_fields:
                    updates.append(f"• {nom_fournisseur} → {', '.join(changed_fields)}")

            if updates:
                session.commit()
                logger.info(f"sync_tiers_from_tej_export: {len(updates)} fiche(s) mise(s) à jour.")
            return updates

        except Exception as e:
            session.rollback()
            logger.error(f"Erreur sync_tiers_from_tej_export: {e}", exc_info=True)
            return [f"Erreur lors de la mise à jour des fiches tiers : {e}"]
        finally:
            session.close()

    def export_to_file(
        self,
        declaration_id: int,
        filepath: str,
        acte_depot: int = 0,
        custom_items: Optional[List[Dict[str, Any]]] = None,
        rectif_action: str = "Ajouter",
        force_retenues: bool = False,
    ) -> Tuple[bool, str, List[str]]:
        """Génère et sauvegarde le fichier XML TEJ sur le disque."""
        try:
            xml_content, warnings = self.generate_xml(
                declaration_id,
                acte_depot,
                custom_items=custom_items,
                rectif_action=rectif_action,
                force_retenues=force_retenues,
            )
            os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(xml_content)
            return True, f"Fichier TEJ généré avec succès :\n{filepath}", warnings
        except Exception as e:
            logger.error(f"Erreur export_to_file TEJ: {e}", exc_info=True)
            return False, str(e), []


def marquer_retenues_deposees_tej(
    session,
    declaration_id: Optional[int],
    confirmation_num: str,
    xml_content: str = "",
    filepath: str = "",
) -> int:
    """Met à jour les lignes RetenueDetail de la déclaration suite à un dépôt TEJ confirmé
    (import d'Accusé de Dépôt PDF ou validation manuelle avec N° de confirmation).

    - Si le XML du dépôt est disponible, met à jour précisément les certificats présents dans
      AjouterCertificats / ModifierCertificats (ref_tej + statut_tej) et marque Annulé ceux
      de SupprimerCertificats.
    - Si le XML n'est pas archivé ou qu'aucune référence ne correspond, marque l'ensemble des
      RetenueDetail actives de la déclaration comme déposées sur TEJ (ref_tej = confirmation_num).
    """
    if not declaration_id or not (confirmation_num or "").strip():
        return 0

    from constants import RS_CODES_SALAIRES_HORS_TEJ
    from models import FactureAchat, RetenueDetail

    conf = confirmation_num.strip()
    refs_add: set[str] = set()
    refs_mod: set[str] = set()
    refs_del: set[str] = set()

    xml_raw = (xml_content or "").strip()
    root = None
    try:
        if xml_raw:
            root = ET.fromstring(xml_raw.encode("utf-8"))
        elif filepath and os.path.exists(filepath):
            root = ET.parse(filepath).getroot()
    except Exception:
        root = None

    if root is not None:
        for elem in root.iter():
            if isinstance(elem.tag, str) and "}" in elem.tag:
                elem.tag = elem.tag.split("}", 1)[1]
        for tag_name, target_set in (
            ("AjouterCertificats", refs_add),
            ("ModifierCertificats", refs_mod),
            ("SupprimerCertificats", refs_del),
        ):
            cont = root.find(f"./{tag_name}")
            if cont is not None:
                for c_el in cont.findall("./Certificat"):
                    ref_t = (c_el.findtext("./Ref_certif_chez_declarant") or "").strip().upper()
                    if ref_t:
                        target_set.add(ref_t)

    rds = [
        rd for rd in session.query(RetenueDetail).filter_by(declaration_id=declaration_id).all()
        if getattr(rd, "code_retenue", None) not in RS_CODES_SALAIRES_HORS_TEJ
    ]
    if not rds:
        return 0

    # Précharger les numéros de factures liées pour fiabiliser la correspondance
    fac_nums_by_rd: Dict[int, set[str]] = {}
    rd_ids = [rd.id for rd in rds if getattr(rd, "id", None) is not None]
    if rd_ids:
        facs = session.query(FactureAchat).filter(FactureAchat.retenue_detail_id.in_(rd_ids)).all()
        for f in facs:
            rid = getattr(f, "retenue_detail_id", None)
            num_f = (getattr(f, "facture_numero", None) or "").strip()
            if rid is not None and num_f:
                s_set = fac_nums_by_rd.setdefault(rid, set())
                s_set.add(num_f.upper())
                san_f = sanitize_tej_ref(num_f, max_len=15).upper()
                if san_f:
                    s_set.add(san_f)

    updated = 0
    has_xml_refs = bool(refs_add or refs_mod or refs_del)

    if has_xml_refs:
        for rd in rds:
            candidates: set[str] = set()
            for raw_r in (getattr(rd, "num_cert", None), getattr(rd, "ref_tej", None)):
                txt = (raw_r or "").strip()
                if txt:
                    candidates.add(txt.upper())
                    san = sanitize_tej_ref(txt, max_len=15).upper()
                    if san:
                        candidates.add(san)
            if getattr(rd, "id", None) in fac_nums_by_rd:
                candidates.update(fac_nums_by_rd[rd.id])

            if candidates & refs_del:
                rd.statut_tej = "Annulé"
                if not (rd.ref_tej or "").strip():
                    rd.ref_tej = conf
                updated += 1
            elif candidates & refs_mod:
                rd.statut_tej = "Rectifié"
                if not (rd.ref_tej or "").strip():
                    rd.ref_tej = conf
                updated += 1
            elif candidates & refs_add:
                if not (rd.statut_tej or "").strip():
                    rd.statut_tej = "Actif"
                if not (rd.ref_tej or "").strip():
                    rd.ref_tej = conf
                updated += 1

    # Repli : uniquement si aucun XML archivé ET qu'aucune ligne de la déclaration ne possède déjà
    # un ref_tej (sinon on risquerait de marquer à tort des retenues non déposées comme les loyers).
    already_has_confirmed_refs = any((getattr(rd, "ref_tej", None) or "").strip() for rd in rds)
    if updated == 0 and not has_xml_refs and not already_has_confirmed_refs:
        for rd in rds:
            if (getattr(rd, "statut_tej", "Actif") or "Actif") == "Annulé":
                continue
            if not (rd.statut_tej or "").strip():
                rd.statut_tej = "Actif"
            if not (rd.ref_tej or "").strip():
                rd.ref_tej = conf
            updated += 1

    return updated


def _apply_saved_invoice_overrides(items: List[Dict[str, Any]], saved_invs: Dict[str, Any]) -> None:
    """Réapplique sur les lignes chargées les choix mémorisés (sélection, taux, date paiement, réf., groupe)."""
    if not saved_invs:
        return
    for inv in items:
        fid = inv.get("facture_id")
        if fid is None or str(fid) not in saved_invs:
            continue
        st = saved_invs[str(fid)]
        if not isinstance(st, dict):
            continue
        if "selected" in st:
            inv["selected"] = bool(st["selected"])
        if st.get("avoirs_deduits"):
            inv["avoirs_deduits"] = list(st["avoirs_deduits"])
            for k_num in ("total_ht", "total_tva", "total_ttc", "base_rs", "montant_rs"):
                if st.get(k_num) is not None:
                    inv[k_num] = round(float(st[k_num]), 3)
            if isinstance(st.get("bases_tva"), list):
                inv["bases_tva"] = list(st["bases_tva"])
        if st.get("code_dgi") is not None:
            inv["code_dgi"] = int(st["code_dgi"])
        if st.get("taux_rs_custom") is not None:
            new_t = float(st["taux_rs_custom"])
            inv["taux_rs_custom"] = new_t
            inv["taux_rs"] = new_t
            inv["montant_rs"] = round(float(inv.get("base_rs", 0.0) or 0.0) * new_t, 3)
            inv["code_dgi"] = _infer_purchase_code_for_taux(
                new_t,
                int(inv.get("code_dgi", 32)),
                allow_loyer=bool(inv.get("is_loyer")),
            )
        if st.get("date_paiement"):
            raw_dp = str(st["date_paiement"]).strip()
            if re.match(r"^\d{4}-\d{2}-\d{2}", raw_dp):
                try:
                    raw_dp = datetime.strptime(raw_dp[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
                except Exception:
                    pass
            inv["date_paiement"] = raw_dp
        if st.get("ref_declarant") is not None:
            inv["ref_declarant"] = st["ref_declarant"]
        if st.get("groupe_id") is not None:
            inv["groupe_id"] = st["groupe_id"]
        if st.get("rectif_action") in ("Ajouter", "Modifier", "Supprimer"):
            inv["rectif_action"] = str(st["rectif_action"])


def _load_tej_draft_state_from_db(db_manager, declaration_id: int) -> Optional[dict]:
    """Lit le brouillon TEJ stocké en base (`DeclarationMensuelle.tej_draft_state_json`)."""
    import json as _json
    if db_manager is None or not declaration_id:
        return None
    session = db_manager.get_session()
    if session is None:
        return None
    try:
        from models import DeclarationMensuelle
        decl = session.query(DeclarationMensuelle).filter_by(id=declaration_id).first()
        raw_txt = getattr(decl, "tej_draft_state_json", None) if decl is not None else None
        if raw_txt and str(raw_txt).strip():
            parsed = _json.loads(str(raw_txt))
            if isinstance(parsed, dict):
                return parsed
    except Exception as e:
        logger.debug(f"_load_tej_draft_state_from_db({declaration_id}): {e}")
    finally:
        session.close()
    return None


def _save_tej_draft_state_to_db(db_manager, declaration_id: int, state_dict: Optional[dict]) -> bool:
    """Enregistre (ou efface si None) le brouillon TEJ en base (`DeclarationMensuelle.tej_draft_state_json`)."""
    import json as _json
    if db_manager is None or not declaration_id:
        return False
    session = db_manager.get_session()
    if session is None:
        return False
    try:
        from models import DeclarationMensuelle
        decl = session.query(DeclarationMensuelle).filter_by(id=declaration_id).first()
        if decl is None:
            return False
        decl.tej_draft_state_json = (
            _json.dumps(state_dict, ensure_ascii=False)
            if state_dict is not None
            else None
        )
        session.commit()
        return True
    except Exception as e:
        try:
            session.rollback()
        except Exception:
            pass
        logger.debug(f"_save_tej_draft_state_to_db({declaration_id}): {e}")
        return False
    finally:
        session.close()


def reconstruct_xml_from_saved_state(
    db_manager,
    declaration_id: int,
    acte_depot: int = 0,
) -> Optional[str]:
    """Reconstruit le XML TEJ en mémoire à partir du brouillon enregistré en base (ou ancien JSON) d'une déclaration."""
    import json as _json

    st = _load_tej_draft_state_from_db(db_manager, declaration_id)
    if not isinstance(st, dict):
        fp = TejExportDialog._state_file_path()
        if not fp.exists():
            return None
        try:
            raw = _json.loads(fp.read_text(encoding="utf-8"))
        except Exception as e:
            logger.debug(f"reconstruct_xml_from_saved_state read: {e}")
            return None
        if not isinstance(raw, dict):
            return None
        st = raw.get(str(declaration_id))
        if not isinstance(st, dict):
            return None
    if st.get("source_mode") == "retenues":
        return None

    saved_invs = st.get("invoices") if isinstance(st.get("invoices"), dict) else {}
    forced_ids: set[int] = set()
    for k_fid, st_v in saved_invs.items():
        if isinstance(st_v, dict) and st_v.get("selected"):
            try:
                forced_ids.add(int(k_fid))
            except (TypeError, ValueError):
                pass
    if not forced_ids:
        return None

    exporter = TejXmlExporter(db_manager)
    seuil = float(st.get("seuil_ttc", 1000.0) or 1000.0)
    include_under = bool(st.get("include_under", False))
    include_prev = bool(st.get("include_prev", False))
    include_loyers = bool(st.get("include_loyers", True))
    rectif_action = str(st.get("rectif_action") or "Ajouter")

    items = exporter.load_invoices_for_tej(
        declaration_id,
        seuil_ttc=seuil,
        include_under_threshold=include_under,
        include_previous_months=include_prev,
        force_include_ids=forced_ids,
    )
    if include_loyers:
        items.extend(exporter.load_loyers_for_tej(declaration_id))

    _apply_saved_invoice_overrides(items, saved_invs)
    sel_items = [
        inv
        for inv in items
        if inv.get("facture_id") is not None
        and int(inv["facture_id"]) in forced_ids
        and inv.get("selected", False)
    ]
    if not sel_items:
        return None

    xml_str, _ = exporter.generate_xml(
        declaration_id,
        acte_depot=acte_depot or 0,
        custom_items=sel_items,
        rectif_action=rectif_action,
    )
    return xml_str if xml_str and xml_str.strip() else None


# ── Dialogue PyQt6 / PySide6 pour l'export TEJ ─────────────────────────────
class TejExportDialog(QDialog):
    """Dialogue interactif pour la sélection des factures d'achat (≥ 1000 DT ou étendues),
    le calcul des retenues à la source par défaut, la prévisualisation et la génération du fichier TEJ XML.
    """

    def __init__(
        self,
        parent: Optional[QWidget],
        db_manager,
        declaration_id: int,
        initial_acte_depot: Optional[int] = None,
        initial_xml_path: Optional[str] = None,
        initial_xml_content: Optional[str] = None,
        initial_xml_name: Optional[str] = None,
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self.declaration_id = declaration_id
        self._forced_acte_depot: Optional[int] = initial_acte_depot
        self._initial_xml_path: Optional[str] = initial_xml_path
        self._initial_xml_content: Optional[str] = initial_xml_content
        self._initial_xml_name: str = initial_xml_name or ""
        self._restored_xml_name: str = ""
        self._declared_refs_set: set[str] = set()
        self._declared_facture_ids: set[int] = set()
        self.exporter = TejXmlExporter(db_manager)
        self.generated_xml: Optional[str] = None
        self.invoices_data: List[Dict[str, Any]] = []
        self._block_signals: bool = False

        self.setWindowTitle("📤 Export TEJ (XML) — Certificats de Retenue à la Source")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.resize(1080, 720)
        self.setModal(True)

        self._build_ui()
        from ui_studio_manager import apply_window_customization
        apply_window_customization(self, "TejExportDialog")
        self._load_data()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(10)
        vl.setContentsMargins(14, 14, 14, 14)

        # ── 1. En-tête : Référence & Déclarant ───────────────────────
        header = QGroupBox("📋 Référence de dépôt TEJ && Déclarant")
        hl = QHBoxLayout(header)

        self._lbl_info = QLabel("Chargement des informations de la déclaration...")
        self._lbl_info.setStyleSheet(f"font-size: 10pt; font-weight: bold; color: {COLORS['text_primary']};")
        hl.addWidget(self._lbl_info, stretch=1)

        hl.addWidget(QLabel("Acte de dépôt :"))
        self._bg_acte = QButtonGroup(self)
        self._rb_initial = QRadioButton("0 - Initial")
        self._rb_initial.setChecked(True)
        self._rb_rectif = QRadioButton("1 - Rectificatif")
        self._bg_acte.addButton(self._rb_initial, 0)
        self._bg_acte.addButton(self._rb_rectif, 1)
        self._rb_initial.toggled.connect(self._on_acte_changed)
        self._rb_rectif.toggled.connect(self._on_acte_changed)

        self._cb_rectif_action = QComboBox()
        self._cb_rectif_action.addItem("➕ Ajouter (<AjouterCertificats>)", userData="Ajouter")
        self._cb_rectif_action.addItem("✏️ Modifier (<ModifierCertificats>)", userData="Modifier")
        self._cb_rectif_action.addItem("🗑️ Supprimer (<SupprimerCertificats>)", userData="Supprimer")
        self._cb_rectif_action.addItem("🔀 Mixte (Ajouter + Modifier + Supprimer)", userData="Mixte")
        self._cb_rectif_action.setToolTip(
            "Opération TEJ en mode Rectificatif (Cahier des charges TEJ v1.0) :\n"
            "• Ajouter : nouveaux certificats omis dans l'Initial\n"
            "• Modifier : rectifier des certificats déjà transmis\n"
            "• Supprimer : annuler des certificats déjà transmis\n"
            "• Mixte : combiner Ajouter, Modifier et Supprimer ligne par ligne dans un même fichier XML"
        )
        self._cb_rectif_action.setVisible(False)
        self._cb_rectif_action.currentIndexChanged.connect(self._on_rectif_action_changed)

        hl.addWidget(self._rb_initial)
        hl.addWidget(self._rb_rectif)
        hl.addWidget(self._cb_rectif_action)

        btn_suivi = QPushButton("📜 Suivi / Confirmation TEJ")
        btn_suivi.setToolTip(
            "Consulter l'historique des dépôts TEJ (Initial et Rectificatifs), "
            "marquer « Déposé sur TEJ » et saisir le N° de confirmation"
        )
        btn_suivi.setStyleSheet(
            "QPushButton { background-color: #16a34a; color: white; font-weight: 600; "
            "padding: 4px 10px; border-radius: 4px; } "
            "QPushButton:hover { background-color: #15803d; }"
        )
        btn_suivi.clicked.connect(self._open_tej_dashboard)
        hl.addWidget(btn_suivi)
        vl.addWidget(header)

        # Bandeau contextuel : fichier XML restauré ou guide Rectificatif (Ajouter / Modifier / Supprimer)
        self._lbl_rectif_banner = QLabel("")
        self._lbl_rectif_banner.setWordWrap(True)
        self._lbl_rectif_banner.setStyleSheet(
            "font-size: 9pt; padding: 6px 10px; border-radius: 5px; "
            "background-color: #eff6ff; color: #1e3a8a; border: 1px solid #bfdbfe;"
        )
        self._lbl_rectif_banner.setVisible(False)
        vl.addWidget(self._lbl_rectif_banner)

        # ── 2. Panneau de contrôle : Source et Filtrage par Seuil ────
        gb_src = QGroupBox("🎯 Configuration && Peuplement des Retenues TEJ")
        vl_src = QVBoxLayout(gb_src)
        vl_src.setSpacing(8)

        bar_mode = QHBoxLayout()
        self._bg_mode = QButtonGroup(self)
        self._rb_src_factures = QRadioButton("🧾 Factures d'achat du mois (Calcul automatique RS)")
        self._rb_src_factures.setChecked(True)
        self._rb_src_retenues = QRadioButton("📑 Retenues déjà saisies dans l'onglet Retenues")
        self._bg_mode.addButton(self._rb_src_factures, 0)
        self._bg_mode.addButton(self._rb_src_retenues, 1)
        self._rb_src_factures.toggled.connect(self._on_source_mode_changed)

        bar_mode.addWidget(self._rb_src_factures)
        bar_mode.addWidget(self._rb_src_retenues)
        bar_mode.addStretch()
        vl_src.addLayout(bar_mode)

        # Option de regroupement fournisseur (opt-in — par défaut : 1 facture = 1 certificat)
        self._chk_group_supplier = QCheckBox(
            "🔗 Regrouper les factures d'un même fournisseur en un seul certificat RS"
        )
        self._chk_group_supplier.setChecked(False)
        self._chk_group_supplier.setToolTip(
            "Par défaut (CDC TEJ) : chaque facture génère son propre certificat.\n"
            "Cochez pour regrouper plusieurs factures d'un même fournisseur en un seul certificat."
        )
        self._chk_group_supplier.toggled.connect(self._on_group_mode_changed)
        vl_src.addWidget(self._chk_group_supplier)

        # Barre de filtrage montant / seuil 1000 DT
        self._filter_widget = QWidget()
        self._bar_filter = QHBoxLayout(self._filter_widget)
        self._bar_filter.setContentsMargins(0, 0, 0, 0)

        self._chk_seuil_1000 = QCheckBox("☑️ Limiter aux factures ≥ 1 000 DT TTC (Seuil légal obligatoire)")
        self._chk_seuil_1000.setChecked(True)
        self._chk_seuil_1000.setToolTip("En Tunisie, la retenue à la source s'applique obligatoirement aux montants >= 1000 DT TTC.")
        self._chk_seuil_1000.toggled.connect(self._on_seuil_filter_toggled)

        self._chk_include_under = QCheckBox("⚡ Étendre aux factures < 1 000 DT TTC")
        self._chk_include_under.setChecked(False)
        self._chk_include_under.setToolTip("Cochez pour inclure également dans la sélection les factures d'achat inférieures à 1 000 DT.")
        self._chk_include_under.toggled.connect(self._on_include_under_toggled)

        self._lbl_seuil = QLabel("Seuil :")
        self._spin_seuil = QDoubleSpinBox()
        self._spin_seuil.setRange(0.0, 999999.0)
        self._spin_seuil.setValue(1000.0)
        self._spin_seuil.setDecimals(3)
        self._spin_seuil.setSuffix(" DT")
        self._spin_seuil.valueChanged.connect(self._on_seuil_value_changed)

        self._bar_filter.addWidget(self._chk_seuil_1000)
        self._bar_filter.addWidget(self._chk_include_under)
        self._bar_filter.addSpacing(15)
        self._bar_filter.addWidget(self._lbl_seuil)
        self._bar_filter.addWidget(self._spin_seuil)
        self._bar_filter.addStretch()
        vl_src.addWidget(self._filter_widget)

        # Option d'inclusion des factures des mois précédents + retenues sur loyers (dans le même fichier XML)
        row_opts_extra = QHBoxLayout()
        row_opts_extra.setContentsMargins(0, 0, 0, 0)
        self._chk_include_loyers = QCheckBox("🏢 Inclure les retenues sur loyers dans ce fichier XML")
        self._chk_include_loyers.setChecked(True)
        self._chk_include_loyers.setStyleSheet("font-weight: 600; color: #0f766e;")
        self._chk_include_loyers.setToolTip(
            "TEJ n'accepte qu'un seul fichier Initial par mois : cochez cette option pour inclure\n"
            "les loyers (Contrats de location / codes 4, 5, 11) avec vos factures dans le même XML."
        )
        self._chk_include_loyers.toggled.connect(self._on_include_loyers_toggled)
        row_opts_extra.addWidget(self._chk_include_loyers)
        row_opts_extra.addSpacing(14)

        self._chk_include_prev_months = QCheckBox(
            "⏮️ Inclure les factures des mois précédents dont la retenue à la source n'a pas été faite"
        )
        self._chk_include_prev_months.setChecked(False)
        self._chk_include_prev_months.setStyleSheet("font-weight: 600; color: #0284c7;")
        self._chk_include_prev_months.setToolTip(
            "Recherche et ajoute automatiquement les factures d'achat des mois antérieurs de cette société\n"
            "pour lesquelles aucun certificat ni retenue à la source n'a encore été généré ou validé."
        )
        self._chk_include_prev_months.toggled.connect(self._on_include_prev_months_toggled)
        row_opts_extra.addWidget(self._chk_include_prev_months)
        row_opts_extra.addStretch()
        vl_src.addLayout(row_opts_extra)

        # Badge récapitulatif
        self._lbl_summary = QLabel()
        self._lbl_summary.setStyleSheet(
            "font-size: 10pt; font-weight: 600; padding: 6px 12px; "
            "background-color: #f0fdf4; color: #166534; border: 1px solid #bbf7d0; border-radius: 5px;"
        )
        vl_src.addWidget(self._lbl_summary)

        # Bandeau alerte Avoirs fournisseurs détectés sur le mois (masqué si aucun avoir)
        self._avoirs_data: List[Dict[str, Any]] = []
        self._applied_avoir_ids: set[int] = set()
        self._avoirs_banner = QFrame()
        self._avoirs_banner.setStyleSheet(
            "QFrame { background-color: #fffbeb; border: 1px solid #fcd34d; border-radius: 5px; }"
        )
        hl_av = QHBoxLayout(self._avoirs_banner)
        hl_av.setContentsMargins(10, 5, 10, 5)
        hl_av.setSpacing(10)
        self._lbl_avoirs_banner = QLabel()
        self._lbl_avoirs_banner.setWordWrap(True)
        self._lbl_avoirs_banner.setStyleSheet("font-size: 9pt; font-weight: 600; color: #92400e; border: none;")
        hl_av.addWidget(self._lbl_avoirs_banner, stretch=1)
        self._btn_manage_avoirs = QPushButton("🧾 Gérer / Déduire les avoirs…")
        self._btn_manage_avoirs.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_manage_avoirs.setStyleSheet(
            "QPushButton { background-color: #d97706; color: white; font-weight: 700; "
            "padding: 4px 10px; border-radius: 4px; border: none; font-size: 9pt; } "
            "QPushButton:hover { background-color: #b45309; }"
        )
        self._btn_manage_avoirs.clicked.connect(self._open_avoirs_dialog)
        hl_av.addWidget(self._btn_manage_avoirs)
        self._avoirs_banner.setVisible(False)
        vl_src.addWidget(self._avoirs_banner)

        vl.addWidget(gb_src)

        # ── 3. Onglets ───────────────────────────────────────────────
        self._tabs = QTabWidget()

        # Onglet 1 : Tableau interactif des factures / certificats
        w_cert = QWidget()
        vl_c = QVBoxLayout(w_cert)
        vl_c.setContentsMargins(4, 8, 4, 4)
        vl_c.setSpacing(8)

        # Barre de recherche et filtrage en direct (nom, matricule, CIN, facture, etc.)
        bar_search = QHBoxLayout()
        bar_search.setContentsMargins(0, 0, 0, 2)
        bar_search.setSpacing(8)

        lbl_filter_icon = QLabel("🔍")
        lbl_filter_icon.setStyleSheet("font-size: 11pt;")
        bar_search.addWidget(lbl_filter_icon)

        self._search_input = QLineEdit()
        self._search_input.setPlaceholderText("Filtrer par nom fournisseur, matricule fiscal, CIN, N° facture, période...")
        self._search_input.setClearButtonEnabled(True)
        self._search_input.setStyleSheet(f"""
            QLineEdit {{
                padding: 5px 8px;
                border: 1px solid {COLORS.get('border', '#cbd5e1')};
                border-radius: 4px;
                font-size: 9pt;
                background: {COLORS.get('surface', '#ffffff')};
            }}
            QLineEdit:focus {{
                border: 1.5px solid {COLORS.get('primary', '#1976D2')};
            }}
        """)
        self._search_input.textChanged.connect(self._apply_table_filters)
        bar_search.addWidget(self._search_input, stretch=1)

        self._combo_filter_period = QComboBox()
        self._combo_filter_period.addItems([
            "📋 Toutes les factures",
            "📅 Mois courant uniquement",
            "⏮️ Mois précédents uniquement",
            "☑️ Cochées uniquement",
            "📤 Déclarées dans le dépôt XML / TEJ",
            "🆕 Non encore déclarées sur TEJ",
        ])
        self._combo_filter_period.setStyleSheet("padding: 4px 8px; border-radius: 4px; font-size: 9pt;")
        self._combo_filter_period.currentIndexChanged.connect(self._apply_table_filters)
        bar_search.addWidget(self._combo_filter_period)

        self._lbl_filter_count = QLabel("")
        self._lbl_filter_count.setStyleSheet(f"color: {COLORS.get('text_hint', '#64748b')}; font-size: 9pt; font-weight: 500;")
        bar_search.addWidget(self._lbl_filter_count)

        vl_c.addLayout(bar_search)

        self._table = QTableWidget(0, 14)
        self._table.setHorizontalHeaderLabels([
            "✅", "N° Facture", "Date Fac.", "Fournisseur / Bénéficiaire",
            "Identifiant (MF / CIN)", "Total TTC (D)", "Taux RS %", "Montant RS (D)",
            "📅 Date Paiement *", "📝 N° Déclarant *", "Statut Seuil",
            "Base RS (D)", "Groupe", "⚡ Action Rectif."
        ])
        header_view = self._table.horizontalHeader()
        header_view.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header_view.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(8, QHeaderView.ResizeMode.Interactive)
        header_view.setSectionResizeMode(9, QHeaderView.ResizeMode.Interactive)
        header_view.setSectionResizeMode(10, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(11, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(12, QHeaderView.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(13, QHeaderView.ResizeMode.Interactive)
        self._table.setColumnWidth(8, 110)
        self._table.setColumnWidth(9, 130)
        self._table.setColumnWidth(13, 130)
        self._table.setColumnHidden(13, True)
        self._table.setAlternatingRowColors(True)
        self._table.itemChanged.connect(self._on_table_item_changed)
        self._table.cellDoubleClicked.connect(self._on_table_double_clicked)
        self._table.setToolTip(
            "Double-cliquez sur le fournisseur (ou une colonne non éditable) pour ouvrir la fiche fournisseur.\n"
            "Colonnes jaunes : modifiables directement (Taux RS %, Date Paiement, N° Déclarant)."
        )
        vl_c.addWidget(self._table)

        # Barre d'actions du tableau
        bar_tbl = QHBoxLayout()
        _btn_sub_style = """
            QPushButton {
                background-color: #475569;
                color: #ffffff;
                font-size: 9pt;
                font-weight: 500;
                padding: 4px 10px;
                border-radius: 4px;
                border: 1px solid rgba(0,0,0,0.1);
            }
            QPushButton:hover {
                background-color: #334155;
            }
        """
        btn_sel_all = QPushButton("☑️ Tout cocher")
        btn_sel_all.setStyleSheet(_btn_sub_style)
        btn_sel_all.clicked.connect(self._select_all_invoices)

        btn_desel_all = QPushButton("⬜ Tout décocher")
        btn_desel_all.setStyleSheet(_btn_sub_style)
        btn_desel_all.clicked.connect(self._deselect_all_invoices)

        btn_sel_ge1000 = QPushButton("🎯 Cocher ≥ 1000 DT uniquement")
        btn_sel_ge1000.setStyleSheet("""
            QPushButton {
                background-color: #0284c7;
                color: #ffffff;
                font-size: 9pt;
                font-weight: 500;
                padding: 4px 10px;
                border-radius: 4px;
                border: 1px solid rgba(0,0,0,0.1);
            }
            QPushButton:hover {
                background-color: #0369a1;
            }
        """)
        btn_sel_ge1000.clicked.connect(self._select_ge_1000_only)

        self._btn_sync_db = QPushButton("📥 Synchroniser vers l'onglet Retenues")
        self._btn_sync_db.setToolTip("Enregistre les retenues sélectionnées dans la déclaration (RetenueDetail).")
        self._btn_sync_db.setStyleSheet("background-color: #0f766e; color: white; font-weight: 500; border-radius: 4px; padding: 5px 12px; border: 1px solid rgba(0,0,0,0.1);")
        self._btn_sync_db.clicked.connect(self._sync_to_database)

        bar_tbl.addWidget(btn_sel_all)
        bar_tbl.addWidget(btn_desel_all)
        bar_tbl.addWidget(btn_sel_ge1000)
        bar_tbl.addStretch()
        bar_tbl.addWidget(self._btn_sync_db)
        vl_c.addLayout(bar_tbl)

        self._tabs.addTab(w_cert, "📑 Factures && Certificats TEJ")

        # Onglet 2 : XML brut
        w_xml = QWidget()
        vl_x = QVBoxLayout(w_xml)
        vl_x.setContentsMargins(4, 8, 4, 4)
        self._xml_view = QTextEdit()
        self._xml_view.setReadOnly(True)
        self._xml_view.setFontFamily("Consolas, Courier New, monospace")
        self._xml_view.setStyleSheet("background-color: #1e293b; color: #f8fafc; font-size: 9pt;")
        vl_x.addWidget(self._xml_view)
        self._tabs.addTab(w_xml, "📄 Code XML TEJ")

        # Onglet 3 : Avertissements / Contrôles
        w_warn = QWidget()
        vl_w = QVBoxLayout(w_warn)
        vl_w.setContentsMargins(4, 8, 4, 4)
        self._warn_view = QTextEdit()
        self._warn_view.setReadOnly(True)
        self._warn_view.setStyleSheet(f"color: {COLORS.get('warning', '#d97706')}; font-size: 9pt;")
        vl_w.addWidget(self._warn_view)
        self._tabs.addTab(w_warn, "⚠️ Contrôles && Avertissements")

        vl.addWidget(self._tabs, stretch=1)

        # ── 4. Barre d'action inférieure ─────────────────────────────
        bar = QHBoxLayout()
        self._btn_refresh = QPushButton("🔄 Actualiser l'aperçu")
        self._btn_refresh.setStyleSheet("""
            QPushButton {
                background-color: #0284c7;
                color: #ffffff;
                font-weight: 600;
                padding: 7px 16px;
                border-radius: 4px;
                border: 1px solid rgba(0,0,0,0.15);
            }
            QPushButton:hover {
                background-color: #0369a1;
            }
        """)
        self._btn_refresh.clicked.connect(self._on_refresh_clicked)
        bar.addWidget(self._btn_refresh)

        self._btn_reset = QPushButton("🔄 Réinitialiser")
        self._btn_reset.setToolTip(
            "Efface les modifications enregistrées pour cette déclaration (sélections, taux RS, "
            "dates de paiement, filtres) et recharge les valeurs par défaut depuis la base."
        )
        self._btn_reset.setStyleSheet("""
            QPushButton {
                background-color: #d97706;
                color: #ffffff;
                font-weight: 600;
                padding: 7px 16px;
                border-radius: 4px;
                border: 1px solid rgba(0,0,0,0.15);
            }
            QPushButton:hover {
                background-color: #b45309;
            }
        """)
        self._btn_reset.clicked.connect(self._on_reset_clicked)
        bar.addWidget(self._btn_reset)

        self._btn_print = QPushButton("🖨️ Imprimer les retenues")
        self._btn_print.setToolTip(
            "Ouvrir l'aperçu avant impression / export PDF de la liste des retenues "
            "actuellement saisies ou sélectionnées dans Export TEJ."
        )
        self._btn_print.setStyleSheet("""
            QPushButton {
                background-color: #4f46e5;
                color: #ffffff;
                font-weight: 600;
                padding: 7px 16px;
                border-radius: 4px;
                border: 1px solid rgba(0,0,0,0.15);
            }
            QPushButton:hover {
                background-color: #4338ca;
            }
        """)
        self._btn_print.clicked.connect(self._print_retenues)
        bar.addWidget(self._btn_print)

        bar.addStretch()

        self._btn_export = QPushButton("💾 Enregistrer le fichier XML...")
        self._btn_export.setStyleSheet("""
            QPushButton {
                background-color: #2563eb;
                color: #ffffff;
                font-weight: bold;
                padding: 7px 18px;
                border-radius: 4px;
                border: 1px solid rgba(0,0,0,0.15);
            }
            QPushButton:hover {
                background-color: #1d4ed8;
            }
        """)
        self._btn_export.clicked.connect(self._do_export)
        bar.addWidget(self._btn_export)

        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet("""
            QPushButton {
                background-color: #64748b;
                color: #ffffff;
                font-weight: 500;
                padding: 7px 16px;
                border-radius: 4px;
                border: 1px solid rgba(0,0,0,0.15);
            }
            QPushButton:hover {
                background-color: #475569;
            }
        """)
        btn_close.clicked.connect(self.reject)
        bar.addWidget(btn_close)

        vl.addLayout(bar)

    # ── Persistance des valeurs saisies par déclaration (reprises après fermeture/réouverture) ──
    @staticmethod
    def _state_file_path():
        from pathlib import Path
        try:
            from config_manager import APP_DIR
            return Path(APP_DIR) / "tej_export_state.json"
        except Exception:
            return Path.home() / "tej_export_state.json"

    def _load_saved_state(self) -> dict:
        import json as _json
        # 1. Source principale : base de données (partagée entre tous les postes réseau)
        db_state = _load_tej_draft_state_from_db(self.db_manager, self.declaration_id)
        if isinstance(db_state, dict):
            return db_state
        # 2. Repli unique de migration : ancien fichier JSON local s'il existe
        fp = self._state_file_path()
        try:
            if fp.exists():
                data = _json.loads(fp.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    st = data.get(str(self.declaration_id))
                    if isinstance(st, dict):
                        return st
        except Exception as e:
            logger.debug(f"TejExportDialog._load_saved_state: {e}")
        return {}

    def _invoice_for_row(self, row: int) -> Optional[Dict[str, Any]]:
        """Retrouve le dict facture correspondant à une ligne visuelle du tableau (même si trié)."""
        if row < 0 or row >= self._table.rowCount():
            return None
        it0 = self._table.item(row, 0)
        if it0 is not None:
            fid = it0.data(Qt.ItemDataRole.UserRole)
            if fid is not None:
                for inv in (self.invoices_data or []):
                    if inv.get("facture_id") == fid:
                        return inv
        if 0 <= row < len(self.invoices_data or []):
            return self.invoices_data[row]
        return None

    def _sync_table_edits_to_invoices(self) -> None:
        """Synchronise les cellules du tableau (sélection, taux, date paiement, réf.) vers invoices_data."""
        if not hasattr(self, "_table") or not self._rb_src_factures.isChecked():
            return
        # Valider un éventuel éditeur de cellule encore ouvert
        try:
            if self._table.state() == QAbstractItemView.State.EditingState:
                self._table.setCurrentCell(-1, -1)
        except Exception:
            pass
        for r in range(self._table.rowCount()):
            inv = self._invoice_for_row(r)
            if inv is None:
                continue
            it0 = self._table.item(r, 0)
            if it0 is not None:
                inv["selected"] = (it0.checkState() == Qt.CheckState.Checked)
            it6 = self._table.item(r, 6)
            if it6 is not None:
                txt = it6.text().replace("%", "").replace(",", ".").strip()
                try:
                    new_taux = float(txt) / 100.0
                    inv["taux_rs_custom"] = new_taux
                    inv["montant_rs"] = round(float(inv.get("base_rs", 0.0) or 0.0) * new_taux, 3)
                except ValueError:
                    pass
            it8 = self._table.item(r, 8)
            if it8 is not None:
                inv["date_paiement"] = it8.text().strip()
            it9 = self._table.item(r, 9)
            if it9 is not None:
                inv["ref_declarant"] = it9.text().strip()

    def _on_refresh_clicked(self) -> None:
        """Sauvegarde les saisies en cours avant d'actualiser les données."""
        self._save_dialog_state()
        self._load_data()

    def _on_reset_clicked(self) -> None:
        """Réinitialise toutes les saisies/filtres de cette déclaration et recharge les valeurs par défaut."""
        if not styled_question(
            self,
            "Réinitialiser l'export TEJ",
            "Voulez-vous effacer les modifications enregistrées pour cette déclaration "
            "(factures cochées, taux RS personnalisés, dates de paiement, N° déclarant et filtres) "
            "et recharger les valeurs par défaut depuis la base ?",
        ):
            return

        _save_tej_draft_state_to_db(self.db_manager, self.declaration_id, None)
        import json as _json
        fp = self._state_file_path()
        try:
            if fp.exists():
                raw = _json.loads(fp.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and str(self.declaration_id) in raw:
                    raw.pop(str(self.declaration_id), None)
                    fp.write_text(_json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            logger.debug(f"TejExportDialog._on_reset_clicked: {e}")

        # Remettre les contrôles de filtrage / options à leurs valeurs par défaut
        widgets_to_block: List[QWidget] = [
            self._rb_src_factures,
            self._rb_src_retenues,
            self._chk_group_supplier,
            self._spin_seuil,
            self._chk_include_under,
        ]
        if hasattr(self, "_chk_seuil_1000"):
            widgets_to_block.append(self._chk_seuil_1000)
        if hasattr(self, "_chk_include_prev_months"):
            widgets_to_block.append(self._chk_include_prev_months)
        if hasattr(self, "_chk_include_loyers"):
            widgets_to_block.append(self._chk_include_loyers)
        if hasattr(self, "_cb_rectif_action"):
            widgets_to_block.append(self._cb_rectif_action)

        for w in widgets_to_block:
            w.blockSignals(True)
        try:
            self._rb_src_factures.setChecked(True)
            self._chk_group_supplier.setChecked(False)
            self._spin_seuil.setValue(1000.0)
            self._chk_include_under.setChecked(False)
            if hasattr(self, "_chk_seuil_1000"):
                self._chk_seuil_1000.setChecked(True)
            if hasattr(self, "_chk_include_prev_months"):
                self._chk_include_prev_months.setChecked(False)
            if hasattr(self, "_chk_include_loyers"):
                self._chk_include_loyers.setChecked(True)
            if hasattr(self, "_cb_rectif_action"):
                self._cb_rectif_action.setCurrentIndex(0)
            if hasattr(self, "_search_input"):
                self._search_input.clear()
            if hasattr(self, "_combo_filter_period"):
                self._combo_filter_period.setCurrentIndex(0)
        finally:
            for w in widgets_to_block:
                w.blockSignals(False)

        self._forced_acte_depot = None
        self._load_data()

    def _on_table_double_clicked(self, row: int, col: int) -> None:
        """Au double-clic sur une colonne non éditable, ouvre la fiche fournisseur (TiersCreateDialogQt)."""
        # Ne pas intercepter les colonnes éditables (Case à cocher, Taux RS, Date Paiement, N° Déclarant)
        if self._rb_src_factures.isChecked() and col in (0, 6, 8, 9):
            return
        tiers_id = None
        fourn_nom = ""
        fac_id = None
        if self._rb_src_factures.isChecked():
            inv = self._invoice_for_row(row)
            if not inv:
                return
            tiers_id = inv.get("tiers_id")
            fourn_nom = str(inv.get("fournisseur_nom") or "").strip()
            fac_id = inv.get("facture_id")
        else:
            it0 = self._table.item(row, 0)
            if it0 is not None:
                tiers_id = it0.data(Qt.ItemDataRole.UserRole)
            it3 = self._table.item(row, 3)
            if it3 is not None:
                fourn_nom = it3.text().strip()

        soc_id = None
        try:
            from models import DeclarationMensuelle, Tiers
            session = self.db_manager.get_session() if self.db_manager is not None else None
            if session:
                try:
                    decl = session.query(DeclarationMensuelle).filter_by(id=self.declaration_id).first()
                    if decl:
                        soc_id = decl.societe_id
                    if tiers_id is None and fourn_nom and fourn_nom != "—":
                        t_found = session.query(Tiers).filter(Tiers.nom.ilike(fourn_nom)).first()
                        if t_found:
                            tiers_id = t_found.id
                finally:
                    session.close()
        except Exception as e:
            logger.debug(f"TejExportDialog._on_table_double_clicked lookup: {e}")

        try:
            from models import TypeTiers, FactureAchat
            from tiers_dialogs_qt import TiersCreateDialogQt
            self._save_dialog_state()
            dlg = TiersCreateDialogQt(
                self,
                self.db_manager,
                type_tiers=TypeTiers.FOURNISSEUR,
                title="Fiche Fournisseur",
                tiers_id=tiers_id,
                societe_id=soc_id,
                default_nom=fourn_nom if tiers_id is None else "",
            )
            if dlg.exec() == QDialog.DialogCode.Accepted:
                # Si un nouveau fournisseur a été créé, le lier à la facture d'achat
                if tiers_id is None and fac_id is not None and getattr(dlg, "created_tiers", None) is not None:
                    new_tid = getattr(dlg.created_tiers, "id", None)
                    if new_tid is not None:
                        s_link = self.db_manager.get_session()
                        if s_link:
                            try:
                                fa_obj = s_link.query(FactureAchat).filter_by(id=fac_id).first()
                                if fa_obj:
                                    fa_obj.fournisseur_tiers_id = new_tid
                                    s_link.commit()
                            finally:
                                s_link.close()
                self._load_data()
        except Exception as e:
            logger.error(f"TejExportDialog._on_table_double_clicked: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'ouvrir la fiche fournisseur :\n{e}")

    def _save_dialog_state(self) -> None:
        self._sync_table_edits_to_invoices()
        try:
            prev_decl_state = _load_tej_draft_state_from_db(self.db_manager, self.declaration_id)
            inv_map: dict = {}
            if isinstance(prev_decl_state, dict) and isinstance(prev_decl_state.get("invoices"), dict):
                # Conserver les entrées précédemment sélectionnées qui ne seraient pas chargées dans la vue courante
                for k_fid, v_st in prev_decl_state["invoices"].items():
                    if isinstance(v_st, dict) and v_st.get("selected"):
                        inv_map[str(k_fid)] = dict(v_st)
            for inv in (self.invoices_data or []):
                fid = inv.get("facture_id")
                if fid is None:
                    continue
                dp = inv.get("date_paiement")
                dp_str = dp.strftime("%d/%m/%Y") if hasattr(dp, "strftime") else (str(dp).strip() if dp else "")
                inv_entry: dict[str, Any] = {
                    "selected": bool(inv.get("selected", False)),
                    "taux_rs_custom": inv.get("taux_rs_custom"),
                    "code_dgi": inv.get("code_dgi"),
                    "date_paiement": dp_str or None,
                    "ref_declarant": inv.get("ref_declarant"),
                    "groupe_id": inv.get("groupe_id"),
                    "rectif_action": inv.get("rectif_action"),
                }
                if inv.get("avoirs_deduits"):
                    inv_entry["avoirs_deduits"] = list(inv["avoirs_deduits"])
                    inv_entry["total_ht"] = inv.get("total_ht")
                    inv_entry["total_tva"] = inv.get("total_tva")
                    inv_entry["total_ttc"] = inv.get("total_ttc")
                    inv_entry["base_rs"] = inv.get("base_rs")
                    inv_entry["montant_rs"] = inv.get("montant_rs")
                    inv_entry["bases_tva"] = inv.get("bases_tva")
                inv_map[str(fid)] = inv_entry
            state_payload = {
                "source_mode": "retenues" if self._rb_src_retenues.isChecked() else "factures",
                "group_supplier": self._chk_group_supplier.isChecked(),
                "seuil_ttc": float(self._spin_seuil.value()),
                "include_under": self._chk_include_under.isChecked(),
                "include_prev": self._chk_include_prev_months.isChecked() if hasattr(self, "_chk_include_prev_months") else False,
                "include_loyers": self._chk_include_loyers.isChecked() if hasattr(self, "_chk_include_loyers") else True,
                "rectif_action": self._current_rectif_action(),
                "applied_avoir_ids": sorted(int(x) for x in getattr(self, "_applied_avoir_ids", set())),
                "invoices": inv_map,
            }
            _save_tej_draft_state_to_db(self.db_manager, self.declaration_id, state_payload)
        except Exception as e:
            logger.debug(f"TejExportDialog._save_dialog_state: {e}")

    def accept(self):
        self._save_dialog_state()
        super().accept()

    def reject(self):
        self._save_dialog_state()
        super().reject()

    def closeEvent(self, event):
        self._save_dialog_state()
        super().closeEvent(event)

    def _current_rectif_action(self) -> str:
        if hasattr(self, "_cb_rectif_action"):
            val = self._cb_rectif_action.currentData()
            if val in ("Ajouter", "Modifier", "Supprimer", "Mixte"):
                return str(val)
        return "Ajouter"

    def _update_rectif_banner(self) -> None:
        if not hasattr(self, "_lbl_rectif_banner"):
            return
        if self._restored_xml_name:
            n_in = sum(1 for inv in self.invoices_data if inv.get("in_restored_xml"))
            is_deposited = any(
                inv.get("in_restored_xml") and inv.get("already_declared_tej")
                for inv in self.invoices_data
            )
            if is_deposited:
                self._lbl_rectif_banner.setStyleSheet(
                    "font-size: 9pt; padding: 6px 10px; border-radius: 5px; "
                    "background-color: #eff6ff; color: #1e3a8a; border: 1px solid #93c5fd;"
                )
                self._lbl_rectif_banner.setText(
                    f"📂 <b>Fichier XML déposé restauré :</b> {self._restored_xml_name} ({n_in} certificat(s) déposé(s) sur TEJ). "
                    "Pour ajouter une retenue oubliée, basculez le filtre sur « 📋 Toutes les factures »."
                )
            else:
                self._lbl_rectif_banner.setStyleSheet(
                    "font-size: 9pt; padding: 6px 10px; border-radius: 5px; "
                    "background-color: #fffbeb; color: #92400e; border: 1px solid #fcd34d;"
                )
                self._lbl_rectif_banner.setText(
                    f"📂 <b>Brouillon XML restauré (non encore déposé sur TEJ) :</b> {self._restored_xml_name} ({n_in} certificat(s) dans le fichier). "
                    "Pour ajouter une retenue oubliée, basculez le filtre sur « 📋 Toutes les factures »."
                )
            self._lbl_rectif_banner.setVisible(True)
            return
        if self._rb_rectif.isChecked():
            act = self._current_rectif_action()
            if act == "Mixte":
                msg = (
                    "🔀 <b>Mode Rectificatif — Mixte (Ajouter + Modifier + Supprimer) :</b> "
                    "choisissez l'action par ligne dans la colonne <b>« ⚡ Action Rectif. »</b>. "
                    "Le fichier XML générera automatiquement les blocs dans l'ordre officiel TEJ "
                    "(&lt;AjouterCertificats&gt; → &lt;ModifierCertificats&gt; → &lt;SupprimerCertificats&gt;)."
                )
                bg, fg, bd = "#f5f3ff", "#5b21b6", "#c4b5fd"
            elif act == "Modifier":
                msg = (
                    "✏️ <b>Mode Rectificatif — Modifier (&lt;ModifierCertificats&gt;) :</b> "
                    "cochez uniquement les certificats <b>déjà déclarés</b> à corriger, modifiez leur taux ou date de paiement, "
                    "et <b>conservez exactement le même « N° Déclarant »</b> que dans le dépôt Initial."
                )
                bg, fg, bd = "#fefce8", "#854d0e", "#fde047"
            elif act == "Supprimer":
                msg = (
                    "🗑️ <b>Mode Rectificatif — Supprimer (&lt;SupprimerCertificats&gt;) :</b> "
                    "cochez uniquement les certificats <b>déjà déclarés</b> à annuler sur TEJ "
                    "(le « N° Déclarant » doit correspondre au dépôt Initial)."
                )
                bg, fg, bd = "#fef2f2", "#991b1b", "#fca5a5"
            else:
                msg = (
                    "➕ <b>Mode Rectificatif — Ajouter (&lt;AjouterCertificats&gt;) :</b> "
                    "cochez uniquement les retenues <b>oubliées (non encore déclarées)</b>. "
                    "Ne recochez pas les certificats déjà transmis dans le dépôt Initial (risque de doublon TEJ)."
                )
                bg, fg, bd = "#ecfdf5", "#065f46", "#6ee7b7"
            self._lbl_rectif_banner.setStyleSheet(
                f"font-size: 9pt; padding: 6px 10px; border-radius: 5px; "
                f"background-color: {bg}; color: {fg}; border: 1px solid {bd};"
            )
            self._lbl_rectif_banner.setText(msg)
            self._lbl_rectif_banner.setVisible(True)
        else:
            self._lbl_rectif_banner.setVisible(False)

    def _on_acte_changed(self):
        is_rect = self._rb_rectif.isChecked()
        if hasattr(self, "_cb_rectif_action"):
            self._cb_rectif_action.setVisible(is_rect)
        self._update_rectif_banner()
        if hasattr(self, "_rb_src_factures") and self._rb_src_factures.isChecked() and self.invoices_data:
            self._populate_table()
        elif hasattr(self, "_table"):
            self._table.setColumnHidden(13, True)
        self._regenerate_preview()

    def _on_rectif_action_changed(self):
        """Met à jour le guide contextuel et ajuste le filtre/aperçu lors du changement Ajouter/Modifier/Supprimer/Mixte."""
        self._restored_xml_name = ""
        self._update_rectif_banner()
        if hasattr(self, "_rb_src_factures") and self._rb_src_factures.isChecked() and self.invoices_data:
            self._populate_table()
        elif hasattr(self, "_table"):
            self._table.setColumnHidden(13, True)
        self._regenerate_preview()

    def _load_declared_refs_from_confirmed_logs(self) -> set[str]:
        """Retourne l'ensemble des Ref_certif_chez_declarant actifs déjà déclarés :
        1) dans les dépôts XML confirmés (TejSubmissionLog),
        2) dans les RetenueDetail importées depuis TEJ (ref_tej renseigné, y compris saisies manuelles sur le portail TEJ)."""
        declared: set[str] = set()
        self._declared_facture_ids = set()
        try:
            from models import RetenueDetail, TejSubmissionLog
            session = self.db_manager.get_session() if self.db_manager is not None else None
            if not session:
                return declared
            try:
                logs = (
                    session.query(TejSubmissionLog)
                    .filter(
                        TejSubmissionLog.declaration_id == self.declaration_id,
                        TejSubmissionLog.statut.in_(["Déposé sur TEJ", "Confirmé"]),
                    )
                    .order_by(TejSubmissionLog.date_soumission.asc(), TejSubmissionLog.id.asc())
                    .all()
                )
                for lg in logs:
                    xml_raw = (getattr(lg, "xml_content", None) or "").strip()
                    fp = (lg.filepath or "").strip()
                    try:
                        if xml_raw:
                            root = ET.fromstring(xml_raw.encode("utf-8"))
                        elif fp and os.path.exists(fp):
                            root = ET.parse(fp).getroot()
                        else:
                            continue
                        for tag_add in ("AjouterCertificats", "ModifierCertificats"):
                            cont = root.find(f"./{tag_add}")
                            if cont is not None:
                                for c_el in cont.findall("./Certificat"):
                                    ref_t = (c_el.findtext("./Ref_certif_chez_declarant") or "").strip().upper()
                                    if ref_t:
                                        declared.add(ref_t)
                        cont_del = root.find("./SupprimerCertificats")
                        if cont_del is not None:
                            for c_el in cont_del.findall("./Certificat"):
                                ref_t = (c_el.findtext("./Ref_certif_chez_declarant") or "").strip().upper()
                                if ref_t:
                                    declared.discard(ref_t)
                    except Exception:
                        pass

                # Prendre aussi en compte les certificats saisis manuellement sur le portail TEJ puis importés (ref_tej présent)
                imported_rds = (
                    session.query(RetenueDetail)
                    .filter(
                        RetenueDetail.declaration_id == self.declaration_id,
                        RetenueDetail.ref_tej.isnot(None),
                    )
                    .all()
                )
                for rd in imported_rds:
                    if (getattr(rd, "statut_tej", "Actif") or "Actif") == "Annulé":
                        continue
                    ref_tej_v = (rd.ref_tej or "").strip()
                    if not ref_tej_v:
                        continue
                    declared.add(ref_tej_v.upper())
                    num_c = (rd.num_cert or "").strip()
                    if num_c:
                        declared.add(num_c.upper())
                        san_c = sanitize_tej_ref(num_c, max_len=15).upper()
                        if san_c:
                            declared.add(san_c)
                    fac_id_rd = getattr(rd, "facture_achat_id", None)
                    if fac_id_rd is not None:
                        self._declared_facture_ids.add(int(fac_id_rd))
            finally:
                session.close()
        except Exception as e:
            logger.debug(f"_load_declared_refs_from_confirmed_logs: {e}")
        return declared

    def _restore_from_xml_file(self, xml_path: str) -> bool:
        """Restitue fidèlement les certificats présents dans un fichier XML physique sur disque."""
        if not xml_path or not os.path.exists(xml_path):
            return False
        try:
            with open(xml_path, "r", encoding="utf-8", errors="replace") as f_xml:
                xml_str = f_xml.read()
        except Exception as e:
            logger.warning(f"_restore_from_xml_file({xml_path}): {e}")
            return False
        return self._restore_from_xml_content(xml_str, display_name=os.path.basename(xml_path))

    def _restore_from_xml_content(self, xml_str: str, display_name: str = "Dépôt TEJ (Base)") -> bool:
        """Restitue fidèlement les certificats présents dans un XML archivé en base ou lu sur disque."""
        if not xml_str or not xml_str.strip():
            return False
        try:
            from import_tej_qt import read_tej_xml_string
            xml_certs = read_tej_xml_string(xml_str)
            root = ET.fromstring(xml_str.encode("utf-8"))
            acte_txt = (root.findtext("./ReferenceDeclaration/ActeDepot") or "0").strip()
            acte_xml = int(acte_txt) if acte_txt.isdigit() else 0
            has_add = root.find("./AjouterCertificats/Certificat") is not None
            has_mod = root.find("./ModifierCertificats/Certificat") is not None
            has_sup = root.find("./SupprimerCertificats/Certificat") is not None
            nb_blocks = sum(1 for flag in (has_add, has_mod, has_sup) if flag)
            if nb_blocks >= 2:
                xml_action = "Mixte"
            elif has_mod or root.find("./ModifierCertificats") is not None:
                xml_action = "Modifier"
            elif has_sup or root.find("./SupprimerCertificats") is not None:
                xml_action = "Supprimer"
            else:
                xml_action = "Ajouter"
        except Exception as e:
            logger.warning(f"_restore_from_xml_content({display_name}): {e}")
            return False

        # Désélectionner toutes les factures courantes avant de recocher exactement celles du XML
        for inv in self.invoices_data:
            inv["selected"] = False
            inv["in_restored_xml"] = False

        by_ref: Dict[str, Dict[str, Any]] = {}
        for inv in self.invoices_data:
            r_k = str(inv.get("ref_declarant") or inv.get("facture_numero") or "").strip().upper()
            if r_k and r_k not in by_ref:
                by_ref[r_k] = inv

        synth_idx = 0
        for cert in xml_certs:
            ref_c = str(cert.get("num_cert") or cert.get("ref_cert") or "").strip()
            ref_u = ref_c.upper()
            ben_id = str(cert.get("benef_id") or "").strip().upper()
            rs_val = round(float(cert.get("montant_rs", 0.0) or 0.0), 3)
            matched = by_ref.get(ref_u)
            if matched is None:
                for inv in self.invoices_data:
                    if inv.get("in_restored_xml"):
                        continue
                    inv_id = str(inv.get("fournisseur_mf") or inv.get("fournisseur_cin") or "").strip().upper()
                    inv_rs = round(float(inv.get("montant_rs", 0.0) or 0.0), 3)
                    if ben_id and inv_id == ben_id and abs(inv_rs - rs_val) <= 0.01:
                        matched = inv
                        break

            statut_cert = str(cert.get("statut_tej") or "").strip()
            cert_rectif_act = (
                "Supprimer" if statut_cert == "Annulé"
                else ("Modifier" if statut_cert in ("Modifié", "Rectifié") else "Ajouter")
            )
            if matched is not None:
                matched["selected"] = True
                matched["in_restored_xml"] = True
                matched["rectif_action"] = cert_rectif_act
                if ref_c:
                    matched["ref_declarant"] = ref_c
                if cert.get("date_paiement_str"):
                    matched["date_paiement"] = cert["date_paiement_str"]
                taux_c = float(cert.get("taux_calcule", 0.0) or 0.0)
                if taux_c > 0:
                    matched["taux_rs_custom"] = round(taux_c, 6)
                    matched["taux_rs"] = round(taux_c, 6)
                xml_code = cert.get("code_attribue")
                if xml_code is not None:
                    matched["code_dgi"] = int(xml_code)
                # Restituer fidèlement la base HT/TVA/TTC du XML si elle diffère (ex. avoir déduit avant export)
                xml_base_ttc = round(float(cert.get("base_ttc", 0.0) or 0.0), 3)
                xml_base_ht = round(float(cert.get("base_ht", 0.0) or 0.0), 3)
                xml_base_tva = round(float(cert.get("base_tva", 0.0) or 0.0), 3)
                old_base_rs = round(float(matched.get("base_rs", 0.0) or 0.0), 3)
                if xml_base_ttc > 0.0 and abs(xml_base_ttc - old_base_rs) > 0.01:
                    old_ht_m = float(matched.get("total_ht", 0.0) or 0.0)
                    matched["base_rs"] = xml_base_ttc
                    matched["total_ht"] = xml_base_ht if xml_base_ht > 0.0 else matched.get("total_ht", 0.0)
                    matched["total_tva"] = xml_base_tva
                    matched["total_ttc"] = xml_base_ttc
                    if old_ht_m > 0.0 and matched.get("bases_tva"):
                        ratio_xml = xml_base_ht / old_ht_m
                        matched["bases_tva"] = [
                            {
                                "taux": float(b.get("taux", 0.0)),
                                "ht": round(float(b.get("ht", 0.0) or 0.0) * ratio_xml, 3),
                                "tva": round(float(b.get("tva", 0.0) or 0.0) * ratio_xml, 3),
                                "ttc": round(
                                    (float(b.get("ht", 0.0) or 0.0) + float(b.get("tva", 0.0) or 0.0)) * ratio_xml,
                                    3,
                                ),
                            }
                            for b in matched["bases_tva"]
                        ]
                matched["montant_rs"] = rs_val
            else:
                synth_idx += 1
                base_ttc = float(cert.get("base_ttc", 0.0) or 0.0)
                taux_c = float(cert.get("taux_calcule", 0.0) or (rs_val / base_ttc if base_ttc > 0 else 0.015))
                ref_san = sanitize_tej_ref(ref_c, max_len=15).upper() if ref_c else ""
                is_confirmed_synth = (
                    (bool(ref_u) and ref_u in self._declared_refs_set)
                    or (bool(ref_san) and ref_san in self._declared_refs_set)
                )
                self.invoices_data.append({
                    "facture_id": -900000 - synth_idx,
                    "facture_numero": ref_c or f"CERT-{synth_idx:03d}",
                    "date_facture_str": str(cert.get("date_paiement_str") or cert.get("date_str") or ""),
                    "is_previous_month": False,
                    "periode_origine": "",
                    "fournisseur_nom": str(cert.get("benef_nom") or "Bénéficiaire"),
                    "fournisseur_mf": ben_id if str(cert.get("type_id", "")).upper() != "CIN" else "",
                    "fournisseur_cin": ben_id if str(cert.get("type_id", "")).upper() == "CIN" else "",
                    "total_ht": float(cert.get("base_ht", 0.0) or 0.0),
                    "total_tva": float(cert.get("base_tva", 0.0) or 0.0),
                    "total_ttc": base_ttc,
                    "base_rs": base_ttc,
                    "taux_rs": taux_c,
                    "taux_rs_custom": taux_c,
                    "code_dgi": int(cert.get("code_attribue", 32) or 32),
                    "montant_rs": rs_val,
                    "is_ge_1000": base_ttc >= 1000.0,
                    "selected": True,
                    "in_restored_xml": True,
                    "already_declared_tej": is_confirmed_synth,
                    "rectif_action": cert_rectif_act,
                    "date_paiement": str(cert.get("date_paiement_str") or cert.get("date_str") or ""),
                    "ref_declarant": ref_c or f"CERT-{synth_idx:03d}",
                })

        self._restored_xml_name = display_name or "Dépôt TEJ"
        # Positionner le combo d'action rectificatif si le XML restauré en est un
        if acte_xml == 1 and hasattr(self, "_cb_rectif_action"):
            idx_a = self._cb_rectif_action.findData(xml_action)
            if idx_a >= 0:
                self._cb_rectif_action.blockSignals(True)
                self._cb_rectif_action.setCurrentIndex(idx_a)
                self._cb_rectif_action.blockSignals(False)
        if hasattr(self, "_combo_filter_period"):
            self._combo_filter_period.blockSignals(True)
            self._combo_filter_period.setCurrentIndex(4)  # "📤 Déclarées dans le dépôt XML / TEJ"
            self._combo_filter_period.blockSignals(False)
        self._update_rectif_banner()
        return True

    def _open_tej_dashboard(self):
        """Ouvre le tableau de bord TEJ pour cette déclaration afin de saisir Déposé sur TEJ + N° Confirmation
        (Initial ou Rectificatif), puis met immédiatement à jour l'acte de dépôt."""
        soc_id = None
        try:
            from models import DeclarationMensuelle
            session = self.db_manager.get_session() if self.db_manager is not None else None if self.db_manager is not None else None
            if session:
                try:
                    decl = session.query(DeclarationMensuelle).filter_by(id=self.declaration_id).first()
                    if decl:
                        soc_id = decl.societe_id
                finally:
                    session.close()
        except Exception:
            pass
        dash = TejDashboardDialog(self, self.db_manager, societe_id=soc_id, declaration_id=self.declaration_id)
        dash.exec()
        self._refresh_after_dashboard_change()

    def _refresh_after_dashboard_change(self):
        """Met à jour immédiatement l'acte de dépôt (Initial → Rectificatif), les certificats déjà déclarés et l'aperçu."""
        self._declared_refs_set = self._load_declared_refs_from_confirmed_logs()
        for inv in self.invoices_data:
            r_chk = str(inv.get("ref_declarant") or inv.get("facture_numero") or "").strip().upper()
            fid_chk = inv.get("facture_id")
            inv["already_declared_tej"] = (
                (bool(r_chk) and r_chk in self._declared_refs_set)
                or (fid_chk is not None and int(fid_chk) in self._declared_facture_ids)
            )
        self._detect_and_apply_acte_depot()
        if self._rb_rectif.isChecked() and self._declared_refs_set and self._current_rectif_action() == "Ajouter":
            for inv in self.invoices_data:
                if inv.get("already_declared_tej"):
                    inv["selected"] = False
        self._update_rectif_banner()
        if self._rb_src_factures.isChecked():
            self._populate_table()
        self._regenerate_preview()

    def _load_data(self):
        """Charge les informations de la déclaration et les factures d'achat (en reprenant l'état sauvegardé)."""
        from ui_components_qt import wait_cursor
        with wait_cursor():
            self._load_data_inner()

    def _load_data_inner(self):
        try:
            from models import DeclarationMensuelle
            session = self.db_manager.get_session() if self.db_manager is not None else None if self.db_manager is not None else None
            if session:
                try:
                    decl = session.query(DeclarationMensuelle).filter_by(id=self.declaration_id).first()
                    if decl and decl.societe:
                        mois_nom = MOIS_NOMS.get(decl.mois, f"Mois {decl.mois}")
                        self._lbl_info.setText(
                            f"Société : {decl.societe.raison_sociale}  |  Période : {mois_nom} {decl.annee}"
                        )
                finally:
                    session.close()

            # Restaurer les paramètres de filtrage / regroupement sauvegardés pour cette déclaration
            saved_state = self._load_saved_state()
            if saved_state:
                for w_blk in (self._spin_seuil, self._chk_include_under, self._chk_group_supplier):
                    w_blk.blockSignals(True)
                if hasattr(self, "_chk_include_prev_months"):
                    self._chk_include_prev_months.blockSignals(True)
                try:
                    if "seuil_ttc" in saved_state:
                        self._spin_seuil.setValue(float(saved_state["seuil_ttc"]))
                    if "include_under" in saved_state:
                        inc_u = bool(saved_state["include_under"])
                        self._chk_include_under.setChecked(inc_u)
                        if hasattr(self, "_chk_seuil_1000"):
                            self._chk_seuil_1000.blockSignals(True)
                            self._chk_seuil_1000.setChecked(not inc_u)
                            self._chk_seuil_1000.blockSignals(False)
                    if "include_prev" in saved_state and hasattr(self, "_chk_include_prev_months"):
                        self._chk_include_prev_months.setChecked(bool(saved_state["include_prev"]))
                    if "include_loyers" in saved_state and hasattr(self, "_chk_include_loyers"):
                        self._chk_include_loyers.blockSignals(True)
                        self._chk_include_loyers.setChecked(bool(saved_state["include_loyers"]))
                        self._chk_include_loyers.blockSignals(False)
                    if "group_supplier" in saved_state:
                        self._chk_group_supplier.setChecked(bool(saved_state["group_supplier"]))
                    if "rectif_action" in saved_state and hasattr(self, "_cb_rectif_action"):
                        idx_ra = self._cb_rectif_action.findData(saved_state["rectif_action"])
                        if idx_ra >= 0:
                            self._cb_rectif_action.blockSignals(True)
                            self._cb_rectif_action.setCurrentIndex(idx_ra)
                            self._cb_rectif_action.blockSignals(False)
                finally:
                    for w_blk in (self._spin_seuil, self._chk_include_under, self._chk_group_supplier):
                        w_blk.blockSignals(False)
                    if hasattr(self, "_chk_include_prev_months"):
                        self._chk_include_prev_months.blockSignals(False)

            # Extraire les IDs sélectionnés lors d'une session précédente afin qu'ils restent visibles
            # même si « Étendre aux factures < 1 000 DT » est décoché
            saved_invs = saved_state.get("invoices") if isinstance(saved_state.get("invoices"), dict) else {}
            forced_ids: set[int] = set()
            for k_fid, st_v in saved_invs.items():
                if isinstance(st_v, dict) and st_v.get("selected"):
                    try:
                        forced_ids.add(int(k_fid))
                    except (TypeError, ValueError):
                        pass

            # Charger les factures d'achat du mois (et éventuellement des mois précédents sans retenue)
            seuil = self._spin_seuil.value()
            include_under = self._chk_include_under.isChecked()
            include_prev = self._chk_include_prev_months.isChecked() if hasattr(self, "_chk_include_prev_months") else False
            self.invoices_data = self.exporter.load_invoices_for_tej(
                self.declaration_id,
                seuil_ttc=seuil,
                include_under_threshold=include_under,
                include_previous_months=include_prev,
                force_include_ids=forced_ids,
            )
            if hasattr(self, "_chk_include_loyers") and self._chk_include_loyers.isChecked():
                self.invoices_data.extend(self.exporter.load_loyers_for_tej(self.declaration_id))

            # Réappliquer les sélections, taux, dates de paiement, références, avoirs déduits et groupes sauvegardés
            _apply_saved_invoice_overrides(self.invoices_data, saved_invs)

            # Détecter les factures d'avoir fournisseurs du mois courant et restaurer ceux déjà déduits
            self._avoirs_data = self.exporter.load_avoirs_for_tej(self.declaration_id)
            restored_av_ids: set[int] = set()
            for raw_aid in (saved_state.get("applied_avoir_ids") or []):
                try:
                    restored_av_ids.add(int(raw_aid))
                except (TypeError, ValueError):
                    pass
            for inv in self.invoices_data:
                for raw_aid in (inv.get("avoirs_deduits") or []):
                    try:
                        restored_av_ids.add(int(raw_aid))
                    except (TypeError, ValueError):
                        pass
            self._applied_avoir_ids = restored_av_ids
            self._refresh_avoirs_banner()

            # Identifier les certificats déjà déclarés (dépôts XML confirmés + certificats saisis manuellement sur TEJ et importés)
            self._declared_refs_set = self._load_declared_refs_from_confirmed_logs()
            for inv in self.invoices_data:
                r_chk = str(inv.get("ref_declarant") or inv.get("facture_numero") or "").strip().upper()
                r_chk_san = sanitize_tej_ref(r_chk, max_len=15).upper() if r_chk else ""
                fid_chk = inv.get("facture_id")
                inv["already_declared_tej"] = (
                    (bool(r_chk) and r_chk in self._declared_refs_set)
                    or (bool(r_chk_san) and r_chk_san in self._declared_refs_set)
                    or (fid_chk is not None and int(fid_chk) in self._declared_facture_ids)
                )

            # ── Auto-détection Initial / Rectificatif ──────────────────────
            self._detect_and_apply_acte_depot()
            if self._forced_acte_depot in (0, 1):
                if self._forced_acte_depot == 1:
                    self._rb_rectif.setChecked(True)
                    if hasattr(self, "_cb_rectif_action"):
                        self._cb_rectif_action.setVisible(True)
                else:
                    self._rb_initial.setChecked(True)
                    if hasattr(self, "_cb_rectif_action"):
                        self._cb_rectif_action.setVisible(False)
                self._forced_acte_depot = None

            # Si ouvert par double-clic sur un dépôt de l'historique -> restituer depuis la base (xml_content) ou le disque
            restored_xml = False
            if self._initial_xml_content:
                self._rb_src_factures.blockSignals(True)
                self._rb_src_factures.setChecked(True)
                self._rb_src_factures.blockSignals(False)
                restored_xml = self._restore_from_xml_content(
                    self._initial_xml_content,
                    display_name=self._initial_xml_name or (os.path.basename(self._initial_xml_path) if self._initial_xml_path else "Dépôt TEJ (Base)"),
                )
                self._initial_xml_content = None
                self._initial_xml_path = None
            elif self._initial_xml_path and os.path.exists(self._initial_xml_path):
                self._rb_src_factures.blockSignals(True)
                self._rb_src_factures.setChecked(True)
                self._rb_src_factures.blockSignals(False)
                restored_xml = self._restore_from_xml_file(self._initial_xml_path)
                self._initial_xml_path = None
            elif self._rb_rectif.isChecked() and self._declared_refs_set and self._current_rectif_action() == "Ajouter":
                # En mode Rectificatif Ajouter : ne pas recocher automatiquement les certificats déjà déclarés
                for inv in self.invoices_data:
                    if inv.get("already_declared_tej"):
                        inv["selected"] = False

            self._update_rectif_banner()

            # Restaurer le mode source sauvegardé ou basculer sur Retenues si aucune facture
            if not restored_xml and saved_state.get("source_mode") == "retenues":
                self._rb_src_retenues.setChecked(True)
                return
            if not self.invoices_data and self._rb_src_factures.isChecked():
                self._rb_src_retenues.setChecked(True)
                return

            self._populate_table()
            self._regenerate_preview()

        except Exception as e:
            logger.error(f"Erreur chargement export TEJ: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Échec du chargement des données TEJ :\n{e}")

    def _refresh_avoirs_banner(self):
        """Met à jour le bandeau d'alerte des avoirs fournisseurs détectés sur le mois."""
        if not hasattr(self, "_avoirs_banner"):
            return
        avoirs = getattr(self, "_avoirs_data", None) or []
        if not avoirs:
            self._avoirs_banner.setVisible(False)
            return
        applied = getattr(self, "_applied_avoir_ids", set())
        pending = [a for a in avoirs if a.get("avoir_id") not in applied]
        tot_ttc = sum(float(a.get("total_ttc", 0.0) or 0.0) for a in avoirs)
        if pending:
            self._lbl_avoirs_banner.setText(
                f"⚠️ {len(pending)} avoir(s) fournisseur(s) non déduit(s) sur {len(avoirs)} détecté(s) "
                f"(Total : {tot_ttc:,.3f} DT TTC) — exclus de TEJ (montants négatifs interdits). "
                "Déduisez-les d'une facture ou préparez une rectificative."
            )
            self._avoirs_banner.setStyleSheet(
                "QFrame { background-color: #fffbeb; border: 1px solid #fcd34d; border-radius: 5px; }"
            )
            self._lbl_avoirs_banner.setStyleSheet("font-size: 9pt; font-weight: 600; color: #92400e; border: none;")
        else:
            self._lbl_avoirs_banner.setText(
                f"✅ Tous les avoirs fournisseurs du mois ({len(avoirs)} · {tot_ttc:,.3f} DT TTC) ont été pris en compte."
            )
            self._avoirs_banner.setStyleSheet(
                "QFrame { background-color: #f0fdf4; border: 1px solid #86efac; border-radius: 5px; }"
            )
            self._lbl_avoirs_banner.setStyleSheet("font-size: 9pt; font-weight: 600; color: #166534; border: none;")
        self._avoirs_banner.setVisible(True)

    @Slot()
    def _open_avoirs_dialog(self):
        """Ouvre une fenêtre permettant de déduire les avoirs fournisseurs des factures TEJ."""
        avoirs = getattr(self, "_avoirs_data", None) or []
        if not avoirs:
            styled_info(self, "Avoirs fournisseurs", "Aucun avoir fournisseur détecté sur ce mois.")
            return

        dlg = QDialog(self)
        dlg.setWindowTitle("🧾 Avoirs fournisseurs — Déduction / Rectificative TEJ")
        dlg.resize(860, 420)
        vl = QVBoxLayout(dlg)
        vl.setSpacing(10)

        lbl_info = QLabel(
            "La plateforme TEJ (DGI) interdit les certificats à montant négatif.\n"
            "Associez chaque avoir à la facture d'achat correspondante du même fournisseur pour :\n"
            "• réduire la base/RS au montant net (ou décocher la facture si annulée totalement avant dépôt),\n"
            "• ou pré-sélectionner automatiquement l'action Rectificative (Modifier / Supprimer) si déjà déposée sur TEJ."
        )
        lbl_info.setWordWrap(True)
        lbl_info.setStyleSheet("color: #334155; font-size: 9pt; padding: 6px; background: #f8fafc; border-radius: 4px;")
        vl.addWidget(lbl_info)

        tbl = QTableWidget(len(avoirs), 6)
        tbl.setHorizontalHeaderLabels([
            "Avoir N°", "Date", "Fournisseur", "TTC Avoir (DT)", "Facture cible à ajuster", "Statut"
        ])
        tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        tbl.horizontalHeader().setStretchLastSection(True)
        tbl.setColumnWidth(0, 100)
        tbl.setColumnWidth(1, 85)
        tbl.setColumnWidth(2, 180)
        tbl.setColumnWidth(3, 110)
        tbl.setColumnWidth(4, 260)
        tbl.verticalHeader().setVisible(False)
        tbl.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)

        combos: List[Tuple[Dict[str, Any], QComboBox]] = []
        applied = getattr(self, "_applied_avoir_ids", set())

        for r, av in enumerate(avoirs):
            av_id = av.get("avoir_id")
            is_done = av_id in applied
            av_tid = av.get("tiers_id")
            av_nom = str(av.get("fournisseur_nom") or "").strip().lower()
            av_ttc = float(av.get("total_ttc", 0.0) or 0.0)

            it_num = QTableWidgetItem(str(av.get("avoir_numero") or ""))
            it_num.setFlags(Qt.ItemFlag.ItemIsEnabled)
            tbl.setItem(r, 0, it_num)

            it_dt = QTableWidgetItem(str(av.get("date_facture_str") or ""))
            it_dt.setFlags(Qt.ItemFlag.ItemIsEnabled)
            it_dt.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            tbl.setItem(r, 1, it_dt)

            it_frn = QTableWidgetItem(str(av.get("fournisseur_nom") or ""))
            it_frn.setFlags(Qt.ItemFlag.ItemIsEnabled)
            tbl.setItem(r, 2, it_frn)

            it_ttc = QTableWidgetItem(f"-{av_ttc:,.3f}")
            it_ttc.setFlags(Qt.ItemFlag.ItemIsEnabled)
            it_ttc.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            it_ttc.setForeground(QColor("#b91c1c"))
            tbl.setItem(r, 3, it_ttc)

            cb = QComboBox()
            cb.addItem("— Ignorer cet avoir —", None)
            # Lister en priorité les factures du même fournisseur
            matching_invs: List[Tuple[int, Dict[str, Any]]] = []
            for idx_inv, inv in enumerate(self.invoices_data):
                if inv.get("is_loyer"):
                    continue
                inv_tid = inv.get("tiers_id")
                inv_nom = str(inv.get("fournisseur_nom") or "").strip().lower()
                same_supplier = (
                    (av_tid is not None and inv_tid is not None and int(av_tid) == int(inv_tid))
                    or (bool(av_nom) and av_nom == inv_nom)
                )
                if same_supplier:
                    matching_invs.append((idx_inv, inv))

            best_cb_idx = 0
            best_score = -1.0
            for idx_inv, inv in matching_invs:
                tag_tej = " [Déposé TEJ]" if inv.get("already_declared_tej") else ""
                lbl_inv = (
                    f"{inv.get('facture_numero', '')} · {float(inv.get('total_ttc', 0.0) or 0.0):,.3f} DT{tag_tej}"
                )
                cb.addItem(lbl_inv, idx_inv)
                inv_ttc = float(inv.get("total_ttc", 0.0) or 0.0)
                # Pré-sélectionner la facture couvrant l'avoir (priorité exact match puis montant >= avoir)
                score = 2.0 if abs(inv_ttc - av_ttc) < 0.01 else (1.0 if inv_ttc >= av_ttc else 0.5)
                if score > best_score:
                    best_score = score
                    best_cb_idx = cb.count() - 1

            if not is_done and best_cb_idx > 0:
                cb.setCurrentIndex(best_cb_idx)
            cb.setEnabled(not is_done)
            tbl.setCellWidget(r, 4, cb)
            combos.append((av, cb))

            statut_txt = "✅ Déjà déduit" if is_done else ("⏳ Prêt à déduire" if matching_invs else "⚠️ Aucune facture trouvée")
            it_st = QTableWidgetItem(statut_txt)
            it_st.setFlags(Qt.ItemFlag.ItemIsEnabled)
            tbl.setItem(r, 5, it_st)

        vl.addWidget(tbl)

        hl_btn = QHBoxLayout()
        hl_btn.addStretch()
        btn_cancel = QPushButton("Fermer")
        btn_cancel.clicked.connect(dlg.reject)
        hl_btn.addWidget(btn_cancel)

        btn_apply = QPushButton("✅ Appliquer les déductions sélectionnées")
        btn_apply.setStyleSheet(
            "QPushButton { background-color: #16a34a; color: white; font-weight: 700; "
            "padding: 6px 14px; border-radius: 4px; }"
        )
        btn_apply.clicked.connect(dlg.accept)
        hl_btn.addWidget(btn_apply)
        vl.addLayout(hl_btn)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        messages: List[str] = []
        needs_rectif = False
        rectif_actions_used: set[str] = set()
        for av, cb in combos:
            av_id = av.get("avoir_id")
            if av_id in applied:
                continue
            target_idx = cb.currentData()
            if target_idx is None:
                continue
            inv = self.invoices_data[int(target_idx)]
            ok, msg = TejXmlExporter.apply_avoir_to_invoice(inv, av)
            if ok:
                if av_id is not None:
                    self._applied_avoir_ids.add(int(av_id))
                messages.append(f"• {av.get('avoir_numero')} → {inv.get('facture_numero')} : {msg}")
                if inv.get("already_declared_tej"):
                    needs_rectif = True
                    ra = str(inv.get("rectif_action") or "").strip()
                    if ra:
                        rectif_actions_used.add(ra)

        if messages:
            if needs_rectif and hasattr(self, "_rb_rectif"):
                self._rb_rectif.setChecked(True)
                if hasattr(self, "_cb_rectif_action"):
                    self._cb_rectif_action.setVisible(True)
                    target_mode = "Mixte" if len(rectif_actions_used) > 1 else (next(iter(rectif_actions_used)) if rectif_actions_used else "Modifier")
                    idx_m = self._cb_rectif_action.findData(target_mode)
                    if idx_m >= 0:
                        self._cb_rectif_action.setCurrentIndex(idx_m)
            self._populate_table()
            self._regenerate_preview()
            self._refresh_avoirs_banner()
            self._save_dialog_state()
            styled_info(self, "Avoirs appliqués ✅", "\n".join(messages))

    def _detect_and_apply_acte_depot(self):
        """Auto-détecte si un dépôt TEJ effectivement déposé ET confirmé existe déjà.

        Règle métier stricte :
          - Aucun dépôt avec statut ('Déposé sur TEJ' / 'Confirmé') ET N° de confirmation renseigné
            → 0 = Initial   (même si des fichiers XML ont déjà été générés localement)
          - ≥ 1 dépôt avec statut ('Déposé sur TEJ' / 'Confirmé') ET N° de confirmation renseigné
            → 1 = Rectificatif (chaque note rectificative dispose également de sa propre confirmation et de son N°)
        """
        try:
            from models import TejSubmissionLog
            session = self.db_manager.get_session() if self.db_manager is not None else None
            if not session:
                return
            try:
                logs = session.query(TejSubmissionLog).filter_by(
                    declaration_id=self.declaration_id
                ).order_by(TejSubmissionLog.date_soumission.desc()).all()
                confirmed_logs = [
                    lg for lg in logs
                    if (lg.statut or "").strip() in ("Déposé sur TEJ", "Confirmé")
                    and bool((lg.confirmation_num or "").strip())
                ]
                confirmed_count = len(confirmed_logs)
                nb_init_conf = sum(1 for lg in confirmed_logs if int(lg.acte_depot or 0) == 0)
                nb_rect_conf = sum(1 for lg in confirmed_logs if int(lg.acte_depot or 0) == 1)
                last_conf_num = (confirmed_logs[0].confirmation_num or "").strip() if confirmed_logs else ""
            finally:
                session.close()

            if confirmed_count >= 1:
                self._rb_initial.setText("0 - Initial")
                self._rb_initial.setStyleSheet("")
                self._rb_rectif.setChecked(True)
                if hasattr(self, "_cb_rectif_action"):
                    self._cb_rectif_action.setVisible(True)
                detail = f"{nb_init_conf} Init."
                if nb_rect_conf:
                    detail += f" + {nb_rect_conf} Rectif."
                self._rb_rectif.setText(f"1 - Rectificatif  ⚠️ ({detail} confirmé · N° {last_conf_num})")
                self._rb_rectif.setStyleSheet("color: #d97706; font-weight: bold;")
                logger.info(
                    f"Auto-détection TEJ : {confirmed_count} dépôt(s) confirmé(s) "
                    f"({detail}, dernier N°={last_conf_num}) pour déclaration {self.declaration_id} → Rectificatif"
                )
            else:
                self._rb_rectif.setText("1 - Rectificatif")
                self._rb_rectif.setStyleSheet("")
                self._rb_initial.setChecked(True)
                if hasattr(self, "_cb_rectif_action"):
                    self._cb_rectif_action.setVisible(False)
                self._rb_initial.setText("0 - Initial  ✅")
                self._rb_initial.setStyleSheet("color: #16a34a; font-weight: bold;")
                self._rb_initial.setToolTip(
                    "Reste en 0 - Initial tant qu'aucun dépôt n'est marqué « Déposé sur TEJ » "
                    "avec son N° de confirmation."
                )
                logger.info(
                    f"Auto-détection TEJ : aucun dépôt déposé+confirmé pour déclaration "
                    f"{self.declaration_id} → Initial"
                )
        except Exception as e:
            logger.warning(f"Impossible de détecter l'acte de dépôt TEJ : {e}")

    def _on_source_mode_changed(self):
        """Gère le basculement entre factures d'achat et retenues saisies."""
        use_factures = self._rb_src_factures.isChecked()
        self._filter_widget.setEnabled(use_factures)
        self._btn_sync_db.setVisible(use_factures)

        if not use_factures:
            self._load_existing_retenues_table()
        else:
            self._populate_table()
        self._regenerate_preview()

    def _reload_invoices_preserving_state(self, seuil: float, include_under: bool, include_prev: bool):
        """Recharge les factures tout en préservant les sélections et modifications manuelles de l'utilisateur."""
        saved_states = {}
        for inv in self.invoices_data:
            fid = inv.get("facture_id")
            if fid is not None:
                saved_states[fid] = {
                    "selected": inv.get("selected"),
                    "taux_rs_custom": inv.get("taux_rs_custom"),
                    "code_dgi": inv.get("code_dgi"),
                    "date_paiement": inv.get("date_paiement"),
                    "ref_declarant": inv.get("ref_declarant"),
                    "groupe_id": inv.get("groupe_id"),
                    "rectif_action": inv.get("rectif_action"),
                }

        forced_ids: set[int] = {
            int(fid) for fid, st in saved_states.items() if st.get("selected")
        }
        new_invoices = self.exporter.load_invoices_for_tej(
            self.declaration_id,
            seuil_ttc=seuil,
            include_under_threshold=include_under,
            include_previous_months=include_prev,
            force_include_ids=forced_ids,
        )
        if hasattr(self, "_chk_include_loyers") and self._chk_include_loyers.isChecked():
            new_invoices.extend(self.exporter.load_loyers_for_tej(self.declaration_id))

        for inv in new_invoices:
            fid = inv.get("facture_id")
            if fid in saved_states:
                st = saved_states[fid]
                if st["selected"] is not None:
                    inv["selected"] = st["selected"]
                if st.get("code_dgi") is not None:
                    inv["code_dgi"] = int(st["code_dgi"])
                if st["taux_rs_custom"] is not None:
                    new_t = float(st["taux_rs_custom"])
                    inv["taux_rs_custom"] = new_t
                    inv["taux_rs"] = new_t
                    inv["montant_rs"] = inv.get("base_rs", 0.0) * new_t
                    inv["code_dgi"] = _infer_purchase_code_for_taux(
                        new_t,
                        int(inv.get("code_dgi", 32)),
                        allow_loyer=bool(inv.get("is_loyer")),
                    )
                if st["date_paiement"]:
                    inv["date_paiement"] = st["date_paiement"]
                if st["ref_declarant"]:
                    inv["ref_declarant"] = st["ref_declarant"]
                if st["groupe_id"] is not None:
                    inv["groupe_id"] = st["groupe_id"]
                if st.get("rectif_action") in ("Ajouter", "Modifier", "Supprimer"):
                    inv["rectif_action"] = st["rectif_action"]

        self.invoices_data = new_invoices
        if self._chk_group_supplier.isChecked():
            self._apply_group_to_selected()

    def _on_include_loyers_toggled(self, _checked: bool):
        """Inclut ou exclut les retenues sur loyers dans le fichier XML courant."""
        seuil = self._spin_seuil.value()
        include_under = self._chk_include_under.isChecked()
        include_prev = self._chk_include_prev_months.isChecked() if hasattr(self, "_chk_include_prev_months") else False
        self._reload_invoices_preserving_state(seuil, include_under, include_prev)
        self._populate_table()
        self._regenerate_preview()

    def _on_include_prev_months_toggled(self, checked: bool):
        """Recharge les factures selon l'inclusion ou non des factures des mois précédents sans retenue."""
        seuil = self._spin_seuil.value()
        include_under = self._chk_include_under.isChecked()
        self._reload_invoices_preserving_state(seuil, include_under, checked)
        self._populate_table()
        self._regenerate_preview()

    def _on_seuil_filter_toggled(self, checked: bool):
        """Filtre actif : seules les factures assujetties >= seuil sont affichées."""
        if checked:
            self._chk_include_under.blockSignals(True)
            self._chk_include_under.setChecked(False)
            self._chk_include_under.blockSignals(False)
            seuil = self._spin_seuil.value()
            include_prev = self._chk_include_prev_months.isChecked() if hasattr(self, "_chk_include_prev_months") else False
            self._reload_invoices_preserving_state(seuil, False, include_prev)
            self._select_ge_1000_only()
            self._populate_table()
            self._regenerate_preview()

    def _on_include_under_toggled(self, checked: bool):
        """Extension active : recharge les factures selon l'option d'extension aux factures < 1000 DT."""
        seuil = self._spin_seuil.value()
        include_prev = self._chk_include_prev_months.isChecked() if hasattr(self, "_chk_include_prev_months") else False
        self._reload_invoices_preserving_state(seuil, checked, include_prev)
        if checked:
            self._chk_seuil_1000.blockSignals(True)
            self._chk_seuil_1000.setChecked(False)
            self._chk_seuil_1000.blockSignals(False)
        else:
            self._chk_seuil_1000.blockSignals(True)
            self._chk_seuil_1000.setChecked(True)
            self._chk_seuil_1000.blockSignals(False)
        self._populate_table()
        self._regenerate_preview()

    def _on_seuil_value_changed(self):
        """Met à jour le seuil et réévalue la sélection."""
        seuil = self._spin_seuil.value()
        include_under = self._chk_include_under.isChecked()
        include_prev = self._chk_include_prev_months.isChecked() if hasattr(self, "_chk_include_prev_months") else False
        self._reload_invoices_preserving_state(seuil, include_under, include_prev)
        self._populate_table()
        self._regenerate_preview()

    def _populate_table(self):
        """Peuple le tableau avec les factures d'achat et leurs retenues calculées.

        Colonnes :
          0  : Checkbox sélection
          1  : N° Facture          (read-only)
          2  : Date Facture        (read-only)
          3  : Fournisseur         (read-only)
          4  : Identifiant MF/CIN  (read-only)
          5  : Total TTC           (read-only)
          6  : Taux RS %           (ÉDITABLE)
          7  : Montant RS          (read-only calculé)
          8  : Date Paiement       (ÉDITABLE — format dd/MM/yyyy)
          9  : N° Déclarant        (ÉDITABLE — pré-rempli N° facture)
          10 : Statut Seuil        (read-only)
          11 : Base RS             (read-only)
          12 : Groupe              (read-only, affiché si mode groupé actif)
        """
        self._block_signals = True
        self._table.setSortingEnabled(False)
        self._table.setUpdatesEnabled(False)
        self._table.blockSignals(True)
        try:
            self._table.setRowCount(0)

            group_mode = self._chk_group_supplier.isChecked()
            is_mixte = self._rb_rectif.isChecked() and self._current_rectif_action() == "Mixte"
            self._table.setColumnHidden(13, not is_mixte)

            for idx, inv in enumerate(self.invoices_data):
                r = self._table.rowCount()
                self._table.insertRow(r)

                # Col 0 : Checkbox de sélection (+ stockage facture_id en UserRole pour résister au tri)
                chk_item = QTableWidgetItem()
                chk_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                chk_item.setCheckState(Qt.CheckState.Checked if inv.get("selected", True) else Qt.CheckState.Unchecked)
                chk_item.setData(Qt.ItemDataRole.UserRole, inv.get("facture_id"))
                self._table.setItem(r, 0, chk_item)

                is_prev = bool(inv.get("is_previous_month", False))
                periode_orig = inv.get("periode_origine", "")
                is_ge = inv.get("is_ge_1000", True)
                taux_custom = float(inv.get("taux_rs_custom", inv.get("taux_rs", 0.015)))
                # Recalculer le montant RS avec le taux custom
                montant_rs_calc = inv.get("base_rs", 0.0) * taux_custom
                # Mettre à jour le dict en cohérence
                inv["taux_rs_custom"] = taux_custom
                inv["montant_rs"] = montant_rs_calc

                def ro_item(text, align=Qt.AlignmentFlag.AlignLeft):
                    it = QTableWidgetItem(text)
                    it.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
                    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    if is_prev:
                        it.setBackground(QColor("#f0f9ff"))  # fond légèrement teinté bleu pour mois précédents
                    if not is_ge:
                        it.setForeground(QColor("#0369a1"))
                    return it

                def ed_item(text, align=Qt.AlignmentFlag.AlignLeft):
                    it = QTableWidgetItem(text)
                    it.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
                    it.setBackground(QColor("#fefce8"))  # fond jaune pâle = éditable
                    if not is_ge:
                        it.setForeground(QColor("#0369a1"))
                    return it

                num_fac = inv.get("facture_numero", "")
                date_fac = inv.get("date_facture_str", "")
                if is_prev and periode_orig:
                    date_fac = f"{date_fac} ({periode_orig})"
                fournisseur = inv.get("fournisseur_nom", "—")
                ident = inv.get("fournisseur_mf") or inv.get("fournisseur_cin") or "—"
                ttc = f"{inv.get('total_ttc', 0.0):.3f}"
                base_rs_val = f"{inv.get('base_rs', 0.0):.3f}"
                taux_str = f"{taux_custom * 100:.2f}"
                rs_str = f"{montant_rs_calc:.3f}"
                statut_badge = "🟢 ≥ 1 000 DT" if is_ge else "🟡 < 1 000 DT"
                if inv.get("in_restored_xml"):
                    statut = (
                        "📤 Déposé sur TEJ (XML restauré)"
                        if inv.get("already_declared_tej")
                        else "📝 Dans XML (non déposé TEJ)"
                    )
                elif inv.get("already_declared_tej"):
                    statut = "📤 Déjà déclaré TEJ"
                elif inv.get("is_loyer"):
                    statut = "🏢 Loyer (RS1)"
                elif inv.get("rs_existante_autre_mois"):
                    statut = f"⚠️ RS déjà saisie ({inv.get('rs_autre_mois_periode', '')})"
                elif inv.get("rs_existante_courante"):
                    statut = f"✅ RS règlement ({periode_orig})" if is_prev else f"✅ RS saisie | {statut_badge}"
                else:
                    statut = f"⏮️ Préc. ({periode_orig}) | {statut_badge}" if is_prev else statut_badge
                date_pay = inv.get("date_paiement", "")
                ref_decl = inv.get("ref_declarant", num_fac)

                # Groupe (affiché en mode groupé)
                groupe_txt = ""
                if group_mode:
                    gid = inv.get("groupe_id")
                    groupe_txt = f"G{gid}" if gid is not None else "—"

                self._table.setItem(r, 1, ro_item(num_fac, Qt.AlignmentFlag.AlignCenter))
                self._table.setItem(r, 2, ro_item(date_fac, Qt.AlignmentFlag.AlignCenter))
                self._table.setItem(r, 3, ro_item(fournisseur))
                self._table.setItem(r, 4, ro_item(ident, Qt.AlignmentFlag.AlignCenter))
                self._table.setItem(r, 5, ro_item(ttc, Qt.AlignmentFlag.AlignRight))
                # Col 6 : Taux RS — ÉDITABLE
                self._table.setItem(r, 6, ed_item(taux_str, Qt.AlignmentFlag.AlignCenter))
                # Col 7 : Montant RS — calculé, read-only
                self._table.setItem(r, 7, ro_item(rs_str, Qt.AlignmentFlag.AlignRight))
                # Col 8 : Date Paiement — ÉDITABLE
                self._table.setItem(r, 8, ed_item(date_pay, Qt.AlignmentFlag.AlignCenter))
                # Col 9 : N° Déclarant — ÉDITABLE
                self._table.setItem(r, 9, ed_item(ref_decl, Qt.AlignmentFlag.AlignLeft))
                # Col 10 : Statut Seuil — read-only
                self._table.setItem(r, 10, ro_item(statut, Qt.AlignmentFlag.AlignCenter))
                # Col 11 : Base RS — read-only
                self._table.setItem(r, 11, ro_item(base_rs_val, Qt.AlignmentFlag.AlignRight))
                # Col 12 : Groupe — read-only
                self._table.setItem(r, 12, ro_item(groupe_txt, Qt.AlignmentFlag.AlignCenter))
                # Col 13 : Action Rectif. par ligne (affichée uniquement en mode Rectificatif Mixte)
                if is_mixte:
                    cur_ra = inv.get("rectif_action")
                    if cur_ra not in ("Ajouter", "Modifier", "Supprimer"):
                        cur_ra = "Modifier" if inv.get("already_declared_tej") else "Ajouter"
                        inv["rectif_action"] = cur_ra
                    cb_row_act = QComboBox()
                    cb_row_act.addItem("➕ Ajouter", userData="Ajouter")
                    cb_row_act.addItem("✏️ Modifier", userData="Modifier")
                    cb_row_act.addItem("🗑️ Supprimer", userData="Supprimer")
                    idx_ra_row = cb_row_act.findData(cur_ra)
                    if idx_ra_row >= 0:
                        cb_row_act.setCurrentIndex(idx_ra_row)

                    def _on_row_rectif_changed(_idx, _inv_ref=inv, _cb=cb_row_act):
                        if self._block_signals:
                            return
                        _inv_ref["rectif_action"] = str(_cb.currentData() or "Ajouter")
                        self._save_dialog_state()
                        self._regenerate_preview()

                    cb_row_act.currentIndexChanged.connect(_on_row_rectif_changed)
                    self._table.setCellWidget(r, 13, cb_row_act)
                else:
                    self._table.setItem(r, 13, ro_item("", Qt.AlignmentFlag.AlignCenter))
        finally:
            self._table.setSortingEnabled(True)
            self._table.blockSignals(False)
            self._table.setUpdatesEnabled(True)
            self._block_signals = False

        self._apply_table_filters()
        self._update_summary_label()

    def _load_existing_retenues_table(self):
        """Peuple le tableau depuis les données saisies dans RetenueDetail."""
        from models import DeclarationMensuelle, RetenueSource
        from sqlalchemy.orm import selectinload
        self._block_signals = True
        self._table.setSortingEnabled(False)
        self._table.setUpdatesEnabled(False)
        self._table.blockSignals(True)

        session = self.db_manager.get_session() if self.db_manager is not None else None
        if not session:
            self._table.setSortingEnabled(True)
            self._table.blockSignals(False)
            self._table.setUpdatesEnabled(True)
            self._block_signals = False
            return

        try:
            self._table.setRowCount(0)
            self._table.setColumnHidden(13, True)
            decl = (session.query(DeclarationMensuelle)
                    .options(
                        selectinload(DeclarationMensuelle.retenue_source)
                        .selectinload(RetenueSource.details)
                    )
                    .filter_by(id=self.declaration_id).first())
            if not decl:
                return

            from constants import RS_CODES_SALAIRES_HORS_TEJ
            cert_idx = 1
            for rs in decl.retenue_source:
                if rs.code in RS_CODES_SALAIRES_HORS_TEJ:
                    continue
                for det in rs.details:
                    if getattr(det, 'statut_tej', 'Actif') == 'Annulé':
                        continue
                    r = self._table.rowCount()
                    self._table.insertRow(r)

                    chk_item = QTableWidgetItem()
                    chk_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                    chk_item.setCheckState(Qt.CheckState.Checked)
                    chk_item.setData(Qt.ItemDataRole.UserRole, getattr(det, "tiers_id", None))
                    self._table.setItem(r, 0, chk_item)

                    ref = det.num_cert or det.ref_tej or f"CERT-{cert_idx:03d}"
                    date_c = det.date_creation or det.date_paiement or "—"
                    nom = det.nom_beneficiaire or "—"
                    ident = det.identifiant_fiscal_beneficiaire or det.cin_beneficiaire or "—"
                    base_val = det.base_retenue or 0.0
                    raw_t_det = float(det.taux_retenue or 0.0)
                    taux_val = raw_t_det if raw_t_det > 0.5 else (raw_t_det * 100.0)
                    rs_val = det.montant_retenue or 0.0

                    source_tag = "🏢 Loyer" if getattr(det, 'contrat_location_id', None) else "📑 Onglet RS"
                    cols_vals = [
                        (ref, Qt.AlignmentFlag.AlignCenter),
                        (date_c, Qt.AlignmentFlag.AlignCenter),
                        (nom, Qt.AlignmentFlag.AlignLeft),
                        (ident, Qt.AlignmentFlag.AlignCenter),
                        (f"{base_val:.3f}", Qt.AlignmentFlag.AlignRight),
                        (f"{base_val:.3f}", Qt.AlignmentFlag.AlignRight),
                        (f"{taux_val:.1f} %", Qt.AlignmentFlag.AlignCenter),
                        (f"{rs_val:.3f}", Qt.AlignmentFlag.AlignRight),
                        (source_tag, Qt.AlignmentFlag.AlignCenter),
                    ]

                    for c_idx, (val, align) in enumerate(cols_vals, start=1):
                        item = QTableWidgetItem(val)
                        item.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                        self._table.setItem(r, c_idx, item)

                    cert_idx += 1
        finally:
            session.close()
            self._table.setSortingEnabled(True)
            self._table.blockSignals(False)
            self._table.setUpdatesEnabled(True)
            self._block_signals = False

        self._block_signals = False
        self._update_summary_label()

    def _on_table_item_changed(self, item: Optional[QTableWidgetItem]):
        """Met à jour invoices_data selon la colonne modifiée par l'utilisateur.

        Col 0  : Checkbox sélection
        Col 6  : Taux RS % (éditable) → recalcule montant_rs et rafraîchit col 7
        Col 8  : Date Paiement (éditable)
        Col 9  : N° Déclarant (éditable)
        """
        if self._block_signals or item is None:
            return
        row = item.row()
        col = item.column()
        inv = self._invoice_for_row(row)
        if inv is None:
            return

        if col == 0:
            inv["selected"] = (item.checkState() == Qt.CheckState.Checked)
            if self._chk_group_supplier.isChecked():
                self._apply_group_to_selected()
                self._populate_table()
            self._save_dialog_state()
            self._update_summary_label()
            self._regenerate_preview()

        elif col == 6:
            # Taux RS modifié → recalcule montant RS
            txt = item.text().replace("%", "").replace(",", ".").strip()
            try:
                new_taux_pct = float(txt)
                new_taux = new_taux_pct / 100.0
                inv["taux_rs_custom"] = new_taux
                inv["taux_rs"] = new_taux
                inv["code_dgi"] = _infer_purchase_code_for_taux(
                    new_taux,
                    int(inv.get("code_dgi", 32)),
                    allow_loyer=bool(inv.get("is_loyer")),
                )
                new_rs = inv.get("base_rs", 0.0) * new_taux
                inv["montant_rs"] = new_rs
                # Rafraîchir la colonne Montant RS (col 7) sans retriggerer le signal
                self._block_signals = True
                it7 = self._table.item(row, 7)
                if it7 is not None:
                    it7.setText(f"{new_rs:.3f}")
                self._block_signals = False
            except ValueError:
                pass
            self._save_dialog_state()
            self._update_summary_label()
            self._regenerate_preview()

        elif col == 8:
            # Date paiement saisie par l'utilisateur
            inv["date_paiement"] = item.text().strip()
            self._save_dialog_state()
            self._regenerate_preview()

        elif col == 9:
            # N° Déclarant modifié
            inv["ref_declarant"] = item.text().strip()
            self._save_dialog_state()
            self._regenerate_preview()

    def _apply_group_to_selected(self):
        """Regroupe les factures par fournisseur UNIQUEMENT pour les factures SÉLECTIONNÉES (Proposition 8).
        Les factures non sélectionnées ou les fournisseurs avec une seule facture sélectionnée restent individuels.
        """
        sel_by_supp: Dict[str, List[Dict[str, Any]]] = {}
        for inv in self.invoices_data:
            inv["groupe_id"] = None
            if inv.get("selected", True):
                t_id = inv.get("tiers_id")
                f_nom = (inv.get("fournisseur_nom") or "").strip().lower()
                key = f"{t_id}_{f_nom}" if t_id else f"name_{f_nom}"
                sel_by_supp.setdefault(key, []).append(inv)

        gid_counter = 1
        for key, invs in sel_by_supp.items():
            if len(invs) >= 2:
                for inv in invs:
                    inv["groupe_id"] = gid_counter
                    inv["ref_declarant"] = ""  # À saisir par l'utilisateur pour le certificat groupé
                gid_counter += 1
            else:
                for inv in invs:
                    inv["groupe_id"] = None
                    inv["ref_declarant"] = inv.get("facture_numero", "")

    def _on_group_mode_changed(self, checked: bool):
        """Gère l'activation/désactivation du mode de regroupement fournisseur.

        Quand activé : factures du même fournisseur sélectionnées → même groupe_id.
        Quand désactivé : chaque facture retrouve son ref_declarant (N° facture) et groupe_id=None.
        """
        if checked:
            self._apply_group_to_selected()
        else:
            for inv in self.invoices_data:
                inv["groupe_id"] = None
                inv["ref_declarant"] = inv.get("facture_numero", "")

        self._populate_table()
        self._regenerate_preview()

    def _select_all_invoices(self):
        """Coche toutes les factures (ou les factures visibles si filtrées)."""
        self._block_signals = True
        for r in range(self._table.rowCount()):
            if not self._table.isRowHidden(r):
                it = self._table.item(r, 0)
                if it is not None:
                    it.setCheckState(Qt.CheckState.Checked)
                inv = self._invoice_for_row(r)
                if inv is not None:
                    inv["selected"] = True
        self._block_signals = False
        self._save_dialog_state()
        self._update_summary_label()
        self._regenerate_preview()

    def _deselect_all_invoices(self):
        """Décoche toutes les factures (ou les factures visibles si filtrées)."""
        self._block_signals = True
        for r in range(self._table.rowCount()):
            if not self._table.isRowHidden(r):
                it = self._table.item(r, 0)
                if it is not None:
                    it.setCheckState(Qt.CheckState.Unchecked)
                inv = self._invoice_for_row(r)
                if inv is not None:
                    inv["selected"] = False
        self._block_signals = False
        self._save_dialog_state()
        self._update_summary_label()
        self._regenerate_preview()

    def _select_ge_1000_only(self):
        """Coche uniquement les factures >= seuil (parmi les factures visibles)."""
        seuil = self._spin_seuil.value()
        self._block_signals = True
        for r in range(self._table.rowCount()):
            if not self._table.isRowHidden(r):
                it = self._table.item(r, 0)
                inv = self._invoice_for_row(r)
                if inv is not None:
                    is_ge = (inv["total_ttc"] >= seuil)
                    inv["selected"] = is_ge
                    if it is not None:
                        it.setCheckState(Qt.CheckState.Checked if is_ge else Qt.CheckState.Unchecked)
        self._block_signals = False
        self._save_dialog_state()
        self._update_summary_label()
        self._regenerate_preview()

    def _update_summary_label(self):
        """Met à jour le badge récapitulatif des montants et nombre de factures sélectionnées."""
        if self._rb_src_factures.isChecked():
            selected_invoices = [inv for inv in self.invoices_data if inv.get("selected", False)]
            tot_ttc = sum(inv.get("total_ttc", 0.0) for inv in selected_invoices)
            # Utiliser le montant RS recalculé avec le taux custom
            tot_rs = sum(
                inv.get("base_rs", 0.0) * float(inv.get("taux_rs_custom", inv.get("taux_rs", 0.015)))
                for inv in selected_invoices
            )
            n_sel = len(selected_invoices)
            n_tot = len(self.invoices_data)
            n_curr = sum(1 for inv in selected_invoices if not inv.get("is_previous_month"))
            n_prev = sum(1 for inv in selected_invoices if inv.get("is_previous_month"))

            group_mode = self._chk_group_supplier.isChecked()
            mode_txt = " | 🔗 Mode groupé" if group_mode else " | 📄 Mode individuel"
            if self._rb_rectif.isChecked() and self._current_rectif_action() == "Mixte":
                n_add = sum(1 for inv in selected_invoices if (inv.get("rectif_action") or ("Modifier" if inv.get("already_declared_tej") else "Ajouter")) == "Ajouter")
                n_mod = sum(1 for inv in selected_invoices if (inv.get("rectif_action") or ("Modifier" if inv.get("already_declared_tej") else "Ajouter")) == "Modifier")
                n_sup = sum(1 for inv in selected_invoices if (inv.get("rectif_action") or ("Modifier" if inv.get("already_declared_tej") else "Ajouter")) == "Supprimer")
                mode_txt += f" | 🔀 Mixte (+{n_add} / ✏️{n_mod} / 🗑️{n_sup})"

            if n_prev > 0:
                recap_txt = f"📌 {n_sel} facture(s) sélectionnée(s) ({n_curr} mois en cours + {n_prev} mois préc.) sur {n_tot}"
            else:
                recap_txt = f"📌 {n_sel} facture(s) sélectionnée(s) sur {n_tot}"

            self._lbl_summary.setText(
                f"{recap_txt}  |  "
                f"Total TTC sélectionné : {tot_ttc:,.3f} DT  |  "
                f"Total RS (XML TEJ) : {self._xml_total_rs(tot_rs):,.3f} DT{mode_txt}".replace(",", " ")
            )
        else:
            n_rows = self._table.rowCount()
            self._lbl_summary.setText(f"📌 {n_rows} ligne(s) de retenue issue(s) de l'onglet Retenues à la source.")

    def _cell_text(self, row: int, col: int) -> str:
        """Retourne le texte sécurisé d'une cellule sans risque d'erreur NoneType."""
        it = self._table.item(row, col)
        if it is not None:
            return it.text()
        return ""

    @Slot()
    def _apply_table_filters(self):
        """Filtre les lignes du tableau selon le texte de recherche (fournisseur, matricule, CIN, facture...) et la période."""
        search_txt = self._search_input.text().strip().lower() if hasattr(self, "_search_input") else ""
        period_mode = self._combo_filter_period.currentIndex() if hasattr(self, "_combo_filter_period") else 0
        total_count = self._table.rowCount()
        visible_count = 0

        for r in range(total_count):
            inv = self._invoice_for_row(r) or {}
            is_prev = bool(inv.get("is_previous_month", False))
            is_sel = False
            item_chk = self._table.item(r, 0)
            if item_chk is not None:
                is_sel = (item_chk.checkState() == Qt.CheckState.Checked)

            match_mode = True
            if period_mode == 1 and is_prev:
                match_mode = False
            elif period_mode == 2 and not is_prev:
                match_mode = False
            elif period_mode == 3 and not is_sel:
                match_mode = False
            elif period_mode == 4:
                is_decl = bool(inv.get("in_restored_xml") or inv.get("already_declared_tej"))
                if not is_decl:
                    match_mode = False
            elif period_mode == 5:
                is_decl = bool(inv.get("in_restored_xml") or inv.get("already_declared_tej"))
                if is_decl:
                    match_mode = False

            match_text = True
            if search_txt and match_mode:
                num_fac = self._cell_text(r, 1).lower()
                date_fac = self._cell_text(r, 2).lower()
                fourn = self._cell_text(r, 3).lower()
                ident = self._cell_text(r, 4).lower()
                statut = self._cell_text(r, 10).lower()

                match_text = (
                    search_txt in num_fac
                    or search_txt in date_fac
                    or search_txt in fourn
                    or search_txt in ident
                    or search_txt in statut
                )

            show_row = match_mode and match_text
            self._table.setRowHidden(r, not show_row)
            if show_row:
                visible_count += 1

        if hasattr(self, "_lbl_filter_count"):
            if search_txt or period_mode != 0:
                self._lbl_filter_count.setText(f"({visible_count} / {total_count} affichée(s))")
            else:
                self._lbl_filter_count.setText(f"({total_count} facture(s))")

    def _sync_to_database(self):
        """Enregistre les retenues sélectionnées dans RetenueDetail et rafraîchit l'onglet Retenues."""
        if hasattr(self, "_rb_src_factures") and self._rb_src_factures.isChecked():
            self._sync_table_edits_to_invoices()
        selected_invoices = [inv for inv in self.invoices_data if inv.get("selected", False)]
        if not selected_invoices:
            styled_warning(self, "Attention", "Aucune facture sélectionnée à synchroniser.")
            return

        reply = QMessageBox.question(
            self,
            "Synchronisation des Retenues",
            f"Voulez-vous enregistrer {len(selected_invoices)} ligne(s) de retenue à la source dans la déclaration courante ?\n\n"
            f"Ces lignes seront visibles dans l'onglet Retenues et prises en compte dans les états officiels.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            count = self.exporter.sync_invoices_to_retenue_details(self.declaration_id, selected_invoices)
            try:
                from compat_bridge import QtSignalBridge
                QtSignalBridge.instance().data_refreshed.emit()
            except Exception:
                pass
            styled_info(self, "Synchronisation réussie ✅", f"{count} ligne(s) de retenue à la source enregistrée(s) avec succès dans la déclaration.")

    def _regenerate_preview(self):
        """Génère le XML TEJ et actualise la vue."""
        acte = 1 if self._rb_rectif.isChecked() else 0
        try:
            if self._rb_src_factures.isChecked():
                self._sync_table_edits_to_invoices()
            use_factures_src = self._rb_src_factures.isChecked()
            custom_items = None
            if use_factures_src:
                custom_items = [inv for inv in self.invoices_data if inv.get("selected", False)]

            rectif_act = self._current_rectif_action()
            xml_str, warnings = self.exporter.generate_xml(
                self.declaration_id,
                acte_depot=acte,
                custom_items=custom_items,
                rectif_action=rectif_act,
                force_retenues=(not use_factures_src),
            )
            # Contrôles métier Rectificatif (éviter doublons Ajouter / références inconnues Modifier-Supprimer)
            if acte == 1 and custom_items and self._declared_refs_set:
                for it_c in custom_items:
                    r_ref = str(it_c.get("ref_declarant") or it_c.get("facture_numero") or "").strip().upper()
                    if not r_ref:
                        continue
                    if rectif_act == "Mixte":
                        eff_act = str(
                            it_c.get("rectif_action")
                            or ("Modifier" if it_c.get("already_declared_tej") else "Ajouter")
                        )
                    else:
                        eff_act = rectif_act
                    if eff_act == "Ajouter" and r_ref in self._declared_refs_set:
                        warnings.append(
                            f"Rectificatif Ajouter : le certificat « {r_ref} » ({it_c.get('fournisseur_nom', '')}) "
                            "est déjà présent dans un dépôt TEJ confirmé (risque de rejet doublon — décochez-le ou utilisez Modifier)."
                        )
                    elif eff_act in ("Modifier", "Supprimer") and r_ref not in self._declared_refs_set:
                        warnings.append(
                            f"Rectificatif {eff_act} : le N° Déclarant « {r_ref} » ({it_c.get('fournisseur_nom', '')}) "
                            "n'a pas été trouvé dans les dépôts confirmés. Vérifiez qu'il correspond exactement à la référence initiale."
                        )
            self.generated_xml = xml_str
            self._xml_view.setPlainText(xml_str)
            self._update_summary_label()

            # Remplir avertissements
            if warnings:
                warn_text = "⚠️ Remarques et contrôles détectés avant l'envoi sur la plateforme TEJ :\n\n"
                warn_text += "\n".join(f"• {w}" for w in warnings)
                self._warn_view.setPlainText(warn_text)
                self._tabs.setTabText(2, f"⚠️ Avertissements ({len(warnings)})")
            else:
                self._warn_view.setPlainText("✅ Tous les contrôles de conformité TEJ sont validés. Aucun problème détecté.")
                self._tabs.setTabText(2, "✅ Contrôles (0)")

        except Exception as e:
            logger.error(f"Erreur prévisualisation TEJ: {e}", exc_info=True)
            self._xml_view.setPlainText(f"Erreur lors de la génération du fichier XML TEJ :\n{e}")

    def _do_export(self):
        """Enregistre le fichier XML TEJ sur le disque."""
        if not self.generated_xml:
            styled_warning(self, "Attention", "Aucun contenu XML à exporter.")
            return

        from models import DeclarationMensuelle
        # Format officiel TEJ : {MF_declarant}-{YYYY}-{M}-{acte_depot}.xml
        # Exemple : 1917557M-2026-10-0.xml  (mois sans zéro initial, acte=0 initial / 1 rectificatif)
        acte = 1 if self._rb_rectif.isChecked() else 0
        default_filename = f"DeclarationRS_TEJ-{acte}.xml"
        session = self.db_manager.get_session() if self.db_manager is not None else None
        if session:
            try:
                decl = session.query(DeclarationMensuelle).filter_by(id=self.declaration_id).first()
                if decl:
                    mf_clean = "0000000X"
                    if decl.societe and decl.societe.identifiant_fiscal:
                        # Extraire : 7 chiffres + 1 lettre clé (ex: "1917557M")
                        raw_mf = decl.societe.identifiant_fiscal.strip().upper()
                        import re as _re
                        m = _re.search(r"(\d{7})\s*([A-Z])", raw_mf)
                        if m:
                            mf_clean = f"{m.group(1)}{m.group(2)}"
                        else:
                            # Fallback : supprimer les caractères non alphanumériques
                            mf_clean = _re.sub(r"\W", "", raw_mf)[:8]
                    # Mois SANS zéro initial (conforme à l'exemple TEJ : 2026-10-0, et non 2026-10-0)
                    mois_str = str(decl.mois)   # 10, non 10
                    default_filename = f"{mf_clean}-{decl.annee}-{mois_str}-{acte}.xml"
            finally:
                session.close()

        filepath, _ = QFileDialog.getSaveFileName(
            self,
            "Enregistrer le fichier XML de dépôt TEJ",
            default_filename,
            "Fichiers XML (*.xml);;Tous les fichiers (*.*)"
        )
        if not filepath:
            return

        use_factures_src = self._rb_src_factures.isChecked()
        if use_factures_src:
            self._sync_table_edits_to_invoices()
        custom_items = None
        if use_factures_src:
            custom_items = [inv for inv in self.invoices_data if inv.get("selected", False)]

        ok, msg, warnings = self.exporter.export_to_file(
            self.declaration_id,
            filepath,
            acte_depot=acte,
            custom_items=custom_items,
            rectif_action=self._current_rectif_action(),
            force_retenues=(not use_factures_src),
        )
        if ok:
            # ── Synchronisation des fiches Tiers depuis les données TEJ ──
            tiers_updates: List[str] = []
            if custom_items:
                tiers_updates = self.exporter.sync_tiers_from_tej_export(custom_items)

            # ── Enregistrement dans tej_submission_log (statut='Généré' : reste Initial tant que non déposé sur TEJ) ──
            self._save_tej_log(filepath, acte, custom_items)
            self._save_dialog_state()

            # ── Construire le message de confirmation ──────────────────────
            msg_lines = [
                f"Le fichier XML pour la plateforme TEJ a été généré avec succès :\n\n{filepath}\n",
                "Vous pouvez le téléverser directement sur https://tej.finances.gov.tn.",
            ]
            if tiers_updates:
                msg_lines.append(
                    f"\n\n📋 Fiches fournisseurs mises à jour ({len(tiers_updates)}) :\n"
                    + "\n".join(tiers_updates)
                )
            else:
                msg_lines.append("\n\n✅ Fiches fournisseurs : aucune modification nécessaire (données déjà à jour).")

            # ── Dialogue de succès avec bouton « Ouvrir le dossier » ───────
            dlg = QMessageBox(self)
            dlg.setWindowTitle("Export TEJ réussi")
            dlg.setIcon(QMessageBox.Icon.Information)
            dlg.setText("\n".join(msg_lines))
            btn_open_folder = dlg.addButton("📁 Ouvrir le dossier", QMessageBox.ButtonRole.ActionRole)
            btn_open_tej = dlg.addButton("🌐 Ouvrir TEJ", QMessageBox.ButtonRole.ActionRole)
            btn_close = dlg.addButton("Fermer", QMessageBox.ButtonRole.AcceptRole)
            try:
                from msgbox_qt import _style_msgbox, _btn_style, _get_colors
                _style_msgbox(dlg)
                colors = _get_colors()
                btn_open_tej.setStyleSheet(_btn_style(colors.get("primary", "#3B82F6"), "#FFFFFF"))
                btn_open_folder.setStyleSheet(_btn_style(colors.get("success", "#10B981"), "#FFFFFF"))
                btn_close.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
            except Exception:
                pass
            dlg.exec()

            clicked = dlg.clickedButton()
            if clicked == btn_open_folder:
                folder = os.path.dirname(os.path.abspath(filepath))
                if sys.platform == "win32":
                    subprocess.Popen(["explorer", folder])
                else:
                    subprocess.Popen(["xdg-open", folder])
            elif clicked == btn_open_tej:
                webbrowser.open("https://tej.finances.gov.tn")

            self.accept()
        else:
            styled_critical(self, "Erreur d'exportation", f"Impossible d'enregistrer le fichier XML :\n{msg}")


    def _extract_xml_totals(self) -> Tuple[Optional[int], Optional[float]]:
        """Extrait le nombre exact de <Certificat> et le Total RS exact (en DT) depuis self.generated_xml."""
        if not self.generated_xml:
            return None, None
        try:
            root = ET.fromstring(self.generated_xml.encode("utf-8"))
            certs = root.findall(".//Certificat")
            tot_rs_mm = 0
            for c in certs:
                val_txt = c.findtext("./TotalPayement/TotalMontantRS")
                if val_txt and val_txt.strip().lstrip("-").isdigit():
                    tot_rs_mm += int(val_txt.strip())
            return len(certs), round(tot_rs_mm / 1000.0, 3)
        except Exception:
            return None, None

    def _xml_total_rs(self, fallback: float) -> float:
        _nb, tot_rs = self._extract_xml_totals()
        return tot_rs if tot_rs is not None else round(fallback, 3)

    def _save_tej_log(self, filepath: str, acte: int, custom_items: Optional[List[Dict[str, Any]]]):
        """Enregistre une entrée dans tej_submission_log après un export réussi."""
        try:
            from models import TejSubmissionLog, DeclarationMensuelle
            log_session = self.db_manager.get_session()
            if not log_session:
                return
            try:
                decl = log_session.query(DeclarationMensuelle).filter_by(id=self.declaration_id).first()
                xml_nb, xml_rs = self._extract_xml_totals()
                if xml_nb is not None and xml_rs is not None:
                    nb_cert = xml_nb
                    total_rs_val = xml_rs
                else:
                    nb_cert = len(custom_items) if custom_items else 0
                    total_rs_val = 0.0
                    if custom_items:
                        for item in custom_items:
                            m_rs = item.get('montant_rs')
                            if m_rs is not None:
                                total_rs_val += float(m_rs or 0)
                            else:
                                base = float(item.get('base_rs') or 0)
                                taux = float(item.get('taux_rs_custom') or item.get('taux_rs') or 0)
                                taux_dec = taux / 100.0 if taux > 1.0 else taux
                                total_rs_val += round(base * taux_dec, 3)

                # Mettre à jour la ligne existante non déposée pour cette déclaration/acte sans créer de doublons
                existing_pending = (
                    log_session.query(TejSubmissionLog)
                    .filter(
                        TejSubmissionLog.declaration_id == self.declaration_id,
                        TejSubmissionLog.acte_depot == acte,
                        TejSubmissionLog.statut.notin_(["Déposé sur TEJ", "Confirmé"]),
                    )
                    .order_by(TejSubmissionLog.date_soumission.desc(), TejSubmissionLog.id.desc())
                    .all()
                )
                existing_pending = [
                    lg for lg in existing_pending
                    if (lg.notes or "").strip() != "Export TEJ Loyers"
                ]
                if existing_pending:
                    log_entry = existing_pending[0]
                    log_entry.date_soumission = datetime.now()
                    log_entry.filepath = filepath
                    log_entry.filename = os.path.basename(filepath)
                    log_entry.statut = 'Généré'
                    log_entry.nb_certificats = nb_cert
                    log_entry.total_rs = round(total_rs_val, 3)
                    log_entry.xml_content = self.generated_xml
                    for dup_old in existing_pending[1:]:
                        log_session.delete(dup_old)
                else:
                    log_entry = TejSubmissionLog(
                        declaration_id=self.declaration_id,
                        societe_id=decl.societe_id if decl else None,
                        acte_depot=acte,
                        annee=decl.annee if decl else None,
                        mois=decl.mois if decl else None,
                        date_soumission=datetime.now(),
                        filepath=filepath,
                        filename=os.path.basename(filepath),
                        statut='Généré',
                        nb_certificats=nb_cert,
                        total_rs=round(total_rs_val, 3),
                        xml_content=self.generated_xml,
                    )
                    log_session.add(log_entry)
                log_session.commit()
                logger.info(f"Log TEJ enregistré : {os.path.basename(filepath)}, acte={acte}, nb_cert={nb_cert}")
            finally:
                log_session.close()
        except Exception as e:
            logger.warning(f"Impossible d'enregistrer le log TEJ : {e}")

    def _build_print_retenues_html(self) -> Tuple[str, int]:
        """Construit un état HTML A4 paysage prêt à imprimer pour les retenues saisies dans Export TEJ."""
        import html as _html

        if self._rb_src_factures.isChecked():
            self._sync_table_edits_to_invoices()

        acte_txt = "1 - Rectificatif" if self._rb_rectif.isChecked() else "0 - Initial"
        if self._rb_rectif.isChecked():
            acte_txt += f" ({self._current_rectif_action()})"
        src_txt = (
            "Factures d'achat & Loyers"
            if self._rb_src_factures.isChecked()
            else "Retenues saisies (Onglet Retenues)"
        )
        info_txt = self._lbl_info.text().strip() if hasattr(self, "_lbl_info") else ""

        def _fmt3(v: float) -> str:
            return f"{v:,.3f}".replace(",", " ")

        rows_data: List[Dict[str, str]] = []
        tot_ttc = 0.0
        tot_base = 0.0
        tot_rs = 0.0

        def _parse_num(s: str) -> float:
            try:
                return float((s or "0").replace("\xa0", "").replace(" ", "").replace("%", "").replace(",", ".").strip() or 0.0)
            except ValueError:
                return 0.0

        if self._rb_src_factures.isChecked():
            # Récupérer l'ordre visuel du tableau ; si au moins 1 ligne est cochée, imprimer les cochées
            all_rows: List[Tuple[bool, Dict[str, Any]]] = []
            for r in range(self._table.rowCount()):
                if self._table.isRowHidden(r):
                    continue
                inv = self._invoice_for_row(r)
                if inv is None:
                    continue
                it0 = self._table.item(r, 0)
                checked = (it0.checkState() == Qt.CheckState.Checked) if it0 is not None else bool(inv.get("selected"))
                all_rows.append((checked, inv))
            any_checked = any(ch for ch, _ in all_rows)
            chosen = [inv for ch, inv in all_rows if (ch if any_checked else True)]
            scope_lbl = "Retenues sélectionnées (cochées)" if any_checked else "Toutes les lignes affichées"

            for idx, inv in enumerate(chosen, start=1):
                ttc_v = float(inv.get("total_ttc", 0.0) or 0.0)
                base_v = float(inv.get("base_rs", 0.0) or 0.0)
                taux_v = float(inv.get("taux_rs_custom", inv.get("taux_rs", 0.015)) or 0.0)
                rs_v = float(inv.get("montant_rs", round(base_v * taux_v, 3)) or 0.0)
                tot_ttc += ttc_v
                tot_base += base_v
                tot_rs += rs_v
                ident = str(inv.get("fournisseur_mf") or inv.get("fournisseur_cin") or "—")
                rows_data.append({
                    "num": str(idx),
                    "ref": str(inv.get("ref_declarant") or inv.get("facture_numero") or ""),
                    "date_fac": str(inv.get("date_facture_str") or ""),
                    "ben": str(inv.get("fournisseur_nom") or "—"),
                    "ident": ident,
                    "ttc": _fmt3(ttc_v),
                    "base": _fmt3(base_v),
                    "taux": f"{taux_v * 100:.2f} %",
                    "rs": _fmt3(rs_v),
                    "date_pay": str(inv.get("date_paiement") or "—"),
                    "statut": "Loyer" if inv.get("is_loyer") else ("≥ 1000" if inv.get("is_ge_1000", True) else "< 1000"),
                })
        else:
            any_checked = False
            vis_rows: List[int] = []
            for r in range(self._table.rowCount()):
                if self._table.isRowHidden(r):
                    continue
                vis_rows.append(r)
                it0 = self._table.item(r, 0)
                if it0 is not None and it0.checkState() == Qt.CheckState.Checked:
                    any_checked = True
            scope_lbl = "Retenues sélectionnées (cochées)" if any_checked else "Toutes les lignes affichées"
            idx = 0
            for r in vis_rows:
                it0 = self._table.item(r, 0)
                checked = (it0.checkState() == Qt.CheckState.Checked) if it0 is not None else True
                if any_checked and not checked:
                    continue
                idx += 1
                def _cell_txt(ci: int, row_i: int = r) -> str:
                    it_c = self._table.item(row_i, ci)
                    return it_c.text().strip() if it_c is not None else ""

                ttc_v = _parse_num(_cell_txt(5))
                base_v = _parse_num(_cell_txt(6)) or ttc_v
                rs_v = _parse_num(_cell_txt(8))
                tot_ttc += ttc_v
                tot_base += base_v
                tot_rs += rs_v
                rows_data.append({
                    "num": str(idx),
                    "ref": _cell_txt(1),
                    "date_fac": _cell_txt(2),
                    "ben": _cell_txt(3),
                    "ident": _cell_txt(4),
                    "ttc": _fmt3(ttc_v),
                    "base": _fmt3(base_v),
                    "taux": _cell_txt(7),
                    "rs": _fmt3(rs_v),
                    "date_pay": _cell_txt(2),
                    "statut": _cell_txt(9) or "Onglet RS",
                })

        trs_html = []
        for rd in rows_data:
            trs_html.append(
                "<tr>"
                f"<td class='c'>{_html.escape(rd['num'])}</td>"
                f"<td class='c'>{_html.escape(rd['ref'])}</td>"
                f"<td class='c'>{_html.escape(rd['date_fac'])}</td>"
                f"<td>{_html.escape(rd['ben'])}</td>"
                f"<td class='c'>{_html.escape(rd['ident'])}</td>"
                f"<td class='num'>{_html.escape(rd['ttc'])}</td>"
                f"<td class='num'>{_html.escape(rd['base'])}</td>"
                f"<td class='c'>{_html.escape(rd['taux'])}</td>"
                f"<td class='num rs'>{_html.escape(rd['rs'])}</td>"
                f"<td class='c'>{_html.escape(rd['date_pay'])}</td>"
                f"<td class='c'>{_html.escape(rd['statut'])}</td>"
                "</tr>"
            )

        now_str = datetime.now().strftime("%d/%m/%Y à %H:%M")
        html_doc = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<style>
body {{ font-family: 'Segoe UI', Arial, sans-serif; font-size: 8.5pt; color: #0f172a; margin: 0; padding: 8px; }}
.hdr {{ background: #1e3a8a; color: #ffffff; padding: 10px 14px; border-radius: 5px; margin-bottom: 8px; }}
.hdr h2 {{ margin: 0 0 3px 0; font-size: 12.5pt; }}
.hdr .sub {{ font-size: 8.5pt; color: #dbeafe; }}
.meta {{ display: block; margin-bottom: 8px; font-size: 8.5pt; color: #334155; background: #f8fafc; border: 1px solid #cbd5e1; padding: 6px 10px; border-radius: 4px; }}
table {{ width: 100%; border-collapse: collapse; margin-top: 4px; }}
th {{ background: #e2e8f0; color: #0f172a; font-weight: 700; padding: 5px 4px; border: 1px solid #94a3b8; font-size: 8pt; text-align: center; }}
td {{ padding: 4px 5px; border: 1px solid #cbd5e1; font-size: 8pt; }}
tr:nth-child(even) td {{ background: #f8fafc; }}
td.c {{ text-align: center; }}
td.num {{ text-align: right; white-space: nowrap; }}
td.rs {{ font-weight: 700; color: #166534; }}
tfoot td {{ background: #eff6ff; font-weight: 700; border-top: 2px solid #1e3a8a; padding: 6px 5px; font-size: 8.5pt; }}
.foot {{ margin-top: 8px; font-size: 7.5pt; color: #64748b; text-align: right; }}
</style></head><body>
<div class="hdr">
  <h2>État des Retenues à la Source — Export TEJ</h2>
  <div class="sub">{_html.escape(info_txt)}</div>
</div>
<div class="meta">
  <b>Acte de dépôt :</b> {_html.escape(acte_txt)} &nbsp;&nbsp;|&nbsp;&nbsp;
  <b>Source :</b> {_html.escape(src_txt)} &nbsp;&nbsp;|&nbsp;&nbsp;
  <b>Périmètre :</b> {_html.escape(scope_lbl)} ({len(rows_data)} ligne(s))
</div>
<table>
  <thead>
    <tr>
      <th>#</th><th>N° Déclarant / Réf</th><th>Date</th><th>Bénéficiaire / Fournisseur</th>
      <th>MF / CIN</th><th>Total TTC (D)</th><th>Base RS (D)</th><th>Taux RS</th>
      <th>Montant RS (D)</th><th>Date Paiement</th><th>Origine</th>
    </tr>
  </thead>
  <tbody>{''.join(trs_html)}</tbody>
  <tfoot>
    <tr>
      <td colspan="5" style="text-align:right;">TOTAL ({len(rows_data)} retenue(s)) :</td>
      <td class="num">{_fmt3(tot_ttc)}</td>
      <td class="num">{_fmt3(tot_base)}</td>
      <td class="c">—</td>
      <td class="num rs">{_fmt3(tot_rs)}</td>
      <td colspan="2"></td>
    </tr>
  </tfoot>
</table>
<div class="foot">Édité le {now_str} — GestionDeclarations</div>
</body></html>"""
        return html_doc, len(rows_data)

    def _print_retenues(self) -> None:
        """Ouvre l'aperçu avant impression / export PDF des retenues saisies dans Export TEJ."""
        try:
            html_doc, nb_rows = self._build_print_retenues_html()
            if nb_rows == 0:
                styled_warning(self, "Aucune ligne", "Aucune retenue à imprimer dans le tableau.")
                return
            from PySide6.QtGui import QPageLayout, QTextDocument
            from PySide6.QtPrintSupport import QPrintPreviewDialog, QPrinter

            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
            printer.setPageOrientation(QPageLayout.Orientation.Landscape)

            def _render(pr) -> None:
                doc = QTextDocument()
                doc.setHtml(html_doc)
                doc.print_(pr)

            preview = QPrintPreviewDialog(printer, self)
            preview.setWindowTitle("🖨️ Aperçu avant impression — Retenues TEJ")
            preview.resize(1060, 720)
            preview.paintRequested.connect(_render)
            preview.exec()
        except Exception as e:
            logger.error(f"TejExportDialog._print_retenues: {e}", exc_info=True)
            styled_critical(self, "Erreur impression", f"Impossible d'imprimer les retenues TEJ :\n{e}")


# ==================== DIALOGUE TABLEAU DE BORD TEJ ====================

class TejDashboardDialog(QDialog):
    """Tableau de bord centralisé de tous les dépôts TEJ d'une société.

    Affiche l'historique des fichiers XML générés avec leur statut,
    permet de marquer un dépôt comme 'Déposé sur TEJ' et de saisir
    manuellement un numéro de confirmation.
    """

    COL_ID       = 0
    COL_PERIODE  = 1
    COL_ACTE     = 2
    COL_DATE     = 3
    COL_FICHIER  = 4
    COL_STATUT   = 5
    COL_CONFIRM  = 6
    COL_NB_CERT  = 7
    COL_TOTAL_RS = 8
    COL_NOTES    = 9

    HEADERS = ["ID", "Période", "Acte", "Date dépôt", "Fichier", "Statut", "N° Confirmation", "Nb Certs", "Total RS (DT)", "Notes"]
    TEJ_URL = "https://tej.finances.gov.tn"

    def __init__(self, parent: Optional[QWidget], db_manager, societe_id: Optional[int] = None, declaration_id: Optional[int] = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.declaration_id = declaration_id  # Filtre optionnel par déclaration
        self._retenues_modified: bool = False

        self.setWindowTitle("📊 Tableau de bord TEJ — Historique des dépôts")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.resize(1180, 600)
        self.setModal(True)
        self._build_ui()
        self._load_data()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(10)
        vl.setContentsMargins(14, 14, 14, 14)

        # En-tête
        lbl_title = QLabel("📊 Historique des dépôts TEJ")
        lbl_title.setStyleSheet("font-size: 13pt; font-weight: bold;")
        vl.addWidget(lbl_title)

        lbl_info = QLabel(
            "Suivi de tous les fichiers XML générés pour la plateforme TEJ. "
            "Mettez à jour le statut après dépôt sur la plateforme. "
            "Double-cliquez sur une ligne pour la rouvrir dans la fenêtre Export TEJ avec son état correspondant."
        )
        lbl_info.setWordWrap(True)
        vl.addWidget(lbl_info)

        # Tableau
        self._table = QTableWidget()
        self._table.setColumnCount(len(self.HEADERS))
        self._table.setHorizontalHeaderLabels(self.HEADERS)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setAlternatingRowColors(True)
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.setColumnHidden(self.COL_ID, True)  # ID caché
        self._table.verticalHeader().setVisible(False)
        self._table.cellDoubleClicked.connect(self._on_row_double_clicked)
        vl.addWidget(self._table, stretch=1)

        # Barre d'actions (2 lignes compactes pour rester 100 % visible sur tous les écrans)
        bar1 = QHBoxLayout()
        bar1.setSpacing(6)
        bar2 = QHBoxLayout()
        bar2.setSpacing(6)

        def _make_btn(label: str, bg: str, hover: str, slot, tooltip: str = "", bold: bool = True) -> QPushButton:
            btn = QPushButton(label)
            if tooltip:
                btn.setToolTip(tooltip)
            w = "bold" if bold else "600"
            btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {bg};
                    color: #ffffff;
                    font-weight: {w};
                    font-size: 9pt;
                    padding: 6px 10px;
                    border-radius: 5px;
                    border: 1px solid rgba(0, 0, 0, 0.15);
                }}
                QPushButton:hover {{
                    background-color: {hover};
                }}
                QPushButton:pressed {{
                    background-color: {hover};
                    padding-top: 7px;
                    padding-bottom: 5px;
                }}
            """)
            if slot:
                btn.clicked.connect(slot)
            return btn

        self._btn_refresh = _make_btn("🔄 Actualiser", "#0284c7", "#0369a1", self._load_data, "Recharger la liste des dépôts TEJ")
        bar1.addWidget(self._btn_refresh)

        self._btn_mark_depose = _make_btn(
            "✅ Déposé sur TEJ && N° Confirmation",
            "#16a34a",
            "#15803d",
            self._mark_depose_and_confirm,
            "Marquer le dépôt comme « Déposé sur TEJ » et saisir obligatoirement son N° de confirmation en même temps",
        )
        bar1.addWidget(self._btn_mark_depose)
        self._btn_confirm_num = self._btn_mark_depose

        self._btn_import_accuse = _make_btn(
            "📄 Importer Accusé PDF",
            "#7c3aed",
            "#6d28d9",
            self._import_accuse_pdf,
            "Lire automatiquement un Accusé de Dépôt TEJ (PDF) pour marquer le dépôt comme « Déposé sur TEJ » avec sa Référence officielle",
        )
        bar1.addWidget(self._btn_import_accuse)

        self._btn_integrate_xml = _make_btn(
            "📥 Intégrer XML (Historique)",
            "#0f766e",
            "#0d9488",
            self._integrate_xml_to_history,
            "Intégrer un fichier XML TEJ existant dans l'historique des dépôts",
        )
        bar1.addWidget(self._btn_integrate_xml)

        self._btn_open_tej = _make_btn("🌐 Portail TEJ", "#2563eb", "#1d4ed8", lambda: webbrowser.open(self.TEJ_URL), f"Ouvrir la plateforme TEJ : {self.TEJ_URL}")
        bar1.addWidget(self._btn_open_tej)
        bar1.addStretch()

        self._btn_open_file = _make_btn("📄 Ouvrir XML", "#475569", "#334155", self._open_selected_file, "Ouvrir le fichier XML sélectionné")
        bar2.addWidget(self._btn_open_file)

        self._btn_open_folder = _make_btn("📂 Dossier", "#0d9488", "#0f766e", self._open_selected_folder, "Ouvrir le dossier contenant le fichier sélectionné")
        bar2.addWidget(self._btn_open_folder)

        self._btn_integrate_ret = _make_btn(
            "📑 Intégrer dans Retenues",
            "#0284c7",
            "#0369a1",
            self._integrate_selected_to_retenues,
            "Importer/intégrer les certificats du dépôt XML sélectionné (ou d'un fichier TEJ XML/Excel/CSV) dans l'onglet Retenues de la déclaration",
        )
        bar2.addWidget(self._btn_integrate_ret)

        bar2.addStretch()

        self._btn_delete = _make_btn("🗑️ Supprimer", "#dc2626", "#b91c1c", self._delete_selected, "Supprimer cette entrée de l'historique (le fichier sur disque est conservé)")
        bar2.addWidget(self._btn_delete)

        btn_close = _make_btn("Fermer", "#64748b", "#475569", self.reject, bold=False)
        bar2.addWidget(btn_close)

        vl.addLayout(bar1)
        vl.addLayout(bar2)

    def _load_data(self):
        """Charge les données desde tej_submission_log."""
        try:
            from models import TejSubmissionLog
            session = self.db_manager.get_session() if self.db_manager is not None else None
            if not session:
                return
            try:
                q = session.query(TejSubmissionLog)
                if self.declaration_id:
                    q = q.filter(TejSubmissionLog.declaration_id == self.declaration_id)
                elif self.societe_id:
                    q = q.filter(TejSubmissionLog.societe_id == self.societe_id)
                logs = q.order_by(TejSubmissionLog.date_soumission.desc()).all()

                self._table.clearSpans()
                if not logs:
                    self._table.setRowCount(1)
                    item = QTableWidgetItem("Aucun dépôt TEJ enregistré pour le moment. Cliquez sur 'Actualiser' ou effectuez un export XML.")
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    item.setForeground(QColor("#64748b"))
                    self._table.setItem(0, self.COL_PERIODE, item)
                    self._table.setSpan(0, self.COL_PERIODE, 1, len(self.HEADERS) - 1)
                    return

                self._table.setRowCount(len(logs))
                STATUT_COLORS = {
                    'Généré':          '#1e40af',
                    'Déposé sur TEJ':  '#15803d',
                    'Confirmé':        '#166534',
                    'Rejeté':          '#dc2626',
                }
                ACTE_LABELS = {0: '0 – Initial', 1: '1 – Rectificatif'}

                for row, log in enumerate(logs):
                    periode = ""
                    if log.annee and log.mois:
                        mois_nom = MOIS_NOMS.get(log.mois, f"M{log.mois}")
                        periode = f"{mois_nom} {log.annee}"

                    acte_label = ACTE_LABELS.get(log.acte_depot, str(log.acte_depot))
                    date_str = log.date_soumission.strftime("%d/%m/%Y %H:%M") if log.date_soumission else ""
                    total_str = f"{log.total_rs:.3f}" if log.total_rs else "0.000"

                    values = [
                        str(log.id),
                        periode,
                        acte_label,
                        date_str,
                        log.filename or "",
                        log.statut or "Généré",
                        log.confirmation_num or "",
                        str(log.nb_certificats or 0),
                        total_str,
                        log.notes or "",
                    ]
                    for col, val in enumerate(values):
                        item = QTableWidgetItem(val)
                        item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                        # Stocker le chemin complet dans col FICHIER (tooltip)
                        if col == self.COL_FICHIER:
                            item.setToolTip(log.filepath or "")
                        # Colorer la colonne Statut
                        if col == self.COL_STATUT:
                            color = STATUT_COLORS.get(val, '#374151')
                            item.setForeground(QColor(color))
                            f = item.font()
                            f.setBold(True)
                            item.setFont(f)
                        else:
                            item.setForeground(QColor("#0f172a"))
                        self._table.setItem(row, col, item)

                # Stocker les métadonnées de la ligne (COL_ID)
                for row, log in enumerate(logs):
                    id_item = self._table.item(row, self.COL_ID)
                    if id_item:
                        id_item.setData(Qt.ItemDataRole.UserRole, log.id)
                        id_item.setData(Qt.ItemDataRole.UserRole + 1, log.filepath)
                        id_item.setData(Qt.ItemDataRole.UserRole + 2, log.declaration_id)
                        id_item.setData(Qt.ItemDataRole.UserRole + 3, log.acte_depot)
                        id_item.setData(Qt.ItemDataRole.UserRole + 4, log.statut or "Généré")

                self._table.resizeColumnsToContents()
            finally:
                session.close()
        except Exception as e:
            logger.error(f"Erreur chargement dashboard TEJ : {e}", exc_info=True)

    def _load_log_xml_content(self, log_id: Optional[int]) -> Tuple[Optional[str], str]:
        """Charge (xml_content, filename) archivés en base pour un TejSubmissionLog."""
        if log_id is None:
            return None, ""
        try:
            from models import TejSubmissionLog
            session = self.db_manager.get_session() if self.db_manager is not None else None
            if not session:
                return None, ""
            try:
                lg = session.query(TejSubmissionLog).filter_by(id=log_id).first()
                if lg is not None:
                    return getattr(lg, "xml_content", None), str(lg.filename or "")
            finally:
                session.close()
        except Exception as e:
            logger.debug(f"_load_log_xml_content({log_id}): {e}")
        return None, ""

    def _on_row_double_clicked(self, row: int, _col: int) -> None:
        """Rouvre la déclaration sélectionnée dans la fenêtre Export TEJ avec l'état correspondant."""
        id_item = self._table.item(row, self.COL_ID)
        if not id_item:
            return
        log_id = id_item.data(Qt.ItemDataRole.UserRole)
        decl_id = id_item.data(Qt.ItemDataRole.UserRole + 2)
        if decl_id is None:
            return
        acte_raw = id_item.data(Qt.ItemDataRole.UserRole + 3)
        statut = str(id_item.data(Qt.ItemDataRole.UserRole + 4) or "").strip()
        xml_fp = id_item.data(Qt.ItemDataRole.UserRole + 1)
        xml_path = str(xml_fp).strip() if xml_fp else None
        xml_content_db, xml_db_name = self._load_log_xml_content(log_id)
        display_name = xml_db_name or (os.path.basename(xml_path) if xml_path else "Dépôt TEJ")

        # Si le dépôt a été importé directement depuis la plateforme TEJ (sans xml_content ni fichier disque),
        # reconstruire le XML des certificats effectivement déclarés depuis RetenueDetail afin d'afficher
        # le contenu déclaré exact (et non les factures non déclarées du mois / mois suivant).
        if not xml_content_db and not (xml_path and os.path.exists(xml_path)) and statut in ("Déposé sur TEJ", "Confirmé"):
            try:
                xml_rebuilt, _w = TejXmlExporter(self.db_manager).generate_xml(
                    int(decl_id),
                    acte_depot=int(acte_raw) if acte_raw is not None else 0,
                    force_retenues=True,
                    only_confirmed_tej=True,
                )
                if xml_rebuilt and xml_rebuilt.strip():
                    xml_content_db = xml_rebuilt
                    it_per = self._table.item(row, self.COL_PERIODE)
                    per_lbl = it_per.text().strip() if it_per else f"Décl #{decl_id}"
                    display_name = f"Dépôt TEJ confirmé — {per_lbl}"
            except Exception as _re_e:
                logger.debug(f"_on_row_double_clicked rebuild xml from retenues: {_re_e}")

        # Si le dépôt est déjà déposé/confirmé sur TEJ, passer en 1 - Rectificatif (un Initial confirmé ne peut plus être redéposé en Initial)
        if statut in ("Déposé sur TEJ", "Confirmé"):
            target_acte: Optional[int] = 1
        else:
            target_acte = int(acte_raw) if acte_raw is not None else 0

        parent_w = self.parent()
        if isinstance(parent_w, TejExportDialog) and parent_w.declaration_id == int(decl_id):
            parent_w._forced_acte_depot = target_acte
            self.accept()
            if target_acte == 1:
                parent_w._rb_rectif.setChecked(True)
            else:
                parent_w._rb_initial.setChecked(True)
            if xml_content_db:
                parent_w._restore_from_xml_content(xml_content_db, display_name=display_name)
                parent_w._populate_table()
            elif xml_path and os.path.exists(xml_path):
                parent_w._restore_from_xml_file(xml_path)
                parent_w._populate_table()
            parent_w._regenerate_preview()
            return

        try:
            dlg = TejExportDialog(
                self,
                self.db_manager,
                int(decl_id),
                initial_acte_depot=target_acte,
                initial_xml_path=xml_path,
                initial_xml_content=xml_content_db,
                initial_xml_name=display_name,
            )
            dlg.exec()
            self._load_data()
            self._notify_parent_export_dialog()
        except Exception as e:
            logger.error(f"TejDashboardDialog._on_row_double_clicked: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible de rouvrir la déclaration dans Export TEJ :\n{e}")

    def _selected_log_id(self) -> Optional[int]:
        """Retourne l'ID de la ligne sélectionnée, ou None."""
        rows = self._table.selectionModel().selectedRows()
        if not rows:
            styled_warning(self, "Sélection", "Veuillez sélectionner une ligne.")
            return None
        row = rows[0].row()
        item = self._table.item(row, self.COL_ID)
        if not item:
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def _selected_filepath(self) -> Optional[str]:
        """Retourne le filepath de la ligne sélectionnée."""
        rows = self._table.selectionModel().selectedRows()
        if not rows:
            return None
        row = rows[0].row()
        item = self._table.item(row, self.COL_ID)
        if not item:
            return None
        return item.data(Qt.ItemDataRole.UserRole + 1)

    def _update_log_field(self, log_id: int, **kwargs):
        """Met à jour des champs d'un TejSubmissionLog en base."""
        from models import TejSubmissionLog
        session = self.db_manager.get_session() if self.db_manager is not None else None
        if not session:
            return
        try:
            log = session.query(TejSubmissionLog).filter_by(id=log_id).first()
            if log:
                for k, v in kwargs.items():
                    setattr(log, k, v)
                session.commit()
        finally:
            session.close()

    def _mark_as_depose(self):
        """Alias vers la saisie conjointe Déposé sur TEJ + N° de confirmation."""
        self._mark_depose_and_confirm()

    def _enter_confirmation_num(self):
        """Alias vers la saisie conjointe Déposé sur TEJ + N° de confirmation."""
        self._mark_depose_and_confirm()

    def _mark_depose_and_confirm(self):
        """Ouvre un dialogue unique imposant la saisie conjointe de « Déposé sur TEJ »
        et du « N° de confirmation TEJ » (condition requise pour passer les exports suivants en Rectificatif)."""
        log_id = self._selected_log_id()
        if log_id is None:
            return

        current_num = ""
        current_statut = ""
        current_acte = ""
        current_periode = ""
        row = self._table.currentRow()
        if row >= 0:
            it_per = self._table.item(row, self.COL_PERIODE)
            it_acte = self._table.item(row, self.COL_ACTE)
            it_st = self._table.item(row, self.COL_STATUT)
            it_conf = self._table.item(row, self.COL_CONFIRM)
            if it_per:
                current_periode = it_per.text().strip()
            if it_acte:
                current_acte = it_acte.text().strip()
            if it_st:
                current_statut = it_st.text().strip()
            if it_conf:
                current_num = it_conf.text().strip()

        from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QCheckBox
        from msgbox_qt import _get_colors, _btn_style
        colors = _get_colors()
        bg_surface = colors.get("surface", "#FFFFFF")
        txt_primary = colors.get("text_primary", "#0F172A")
        border_col = colors.get("border", "#CBD5E1")
        primary_col = colors.get("primary", "#3B82F6")

        dlg = QDialog(self)
        acte_title = f" — {current_acte}" if current_acte else ""
        dlg.setWindowTitle(f"Déposé sur TEJ & N° Confirmation{acte_title}")
        dlg.setMinimumWidth(470)
        dlg.setStyleSheet(f"""
            QDialog {{
                background-color: {bg_surface};
            }}
            QLabel, QCheckBox {{
                color: {txt_primary};
                background: transparent;
                font-size: 10pt;
            }}
            QLineEdit {{
                background-color: #FFFFFF;
                color: #0F172A;
                border: 1.5px solid {border_col};
                border-radius: 6px;
                padding: 7px 10px;
                font-size: 10.5pt;
            }}
            QLineEdit:focus {{
                border: 2px solid {primary_col};
            }}
        """)

        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)

        if current_acte or current_periode:
            lbl_ctx = QLabel(f"📋 <b>{current_acte or 'Dépôt TEJ'}</b>" + (f" · {current_periode}" if current_periode else ""))
            lbl_ctx.setStyleSheet("color: #1E3A8A; font-size: 10pt;")
            lay.addWidget(lbl_ctx)

        chk_depose = QCheckBox("✅ Déposé sur la plateforme TEJ")
        chk_depose.setChecked(True if not current_statut or current_statut in ("Généré", "Déposé sur TEJ", "Confirmé") else False)
        chk_depose.setStyleSheet("font-weight: 600;")
        lay.addWidget(chk_depose)

        lbl = QLabel("🔑 N° de confirmation reçu depuis la plateforme TEJ * :")
        lbl.setWordWrap(True)
        lay.addWidget(lbl)

        edit = QLineEdit()
        edit.setText(current_num)
        edit.setPlaceholderText("Ex : TEJ-2026-XXXXXX (obligatoire si déposé)")
        edit.selectAll()
        lay.addWidget(edit)

        lbl_info = QLabel(
            "ℹ️ Valable aussi bien pour le dépôt Initial (0) que pour chaque note Rectificative (1). "
            "Le passage en « 1 - Rectificatif » ne s'active qu'après confirmation avec N°."
        )
        lbl_info.setWordWrap(True)
        lbl_info.setStyleSheet("color: #64748B; font-size: 8.8pt;")
        lay.addWidget(lbl_info)

        chk_depose.toggled.connect(edit.setEnabled)
        edit.setEnabled(chk_depose.isChecked())

        def _validate_and_accept():
            if chk_depose.isChecked() and not edit.text().strip():
                styled_warning(
                    dlg,
                    "N° de confirmation obligatoire",
                    "Veuillez saisir le N° de confirmation TEJ en même temps que le statut « Déposé sur TEJ ».",
                )
                edit.setFocus()
                return
            dlg.accept()

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_ok = QPushButton("💾 Enregistrer")
        btn_ok.setStyleSheet(_btn_style("#16a34a", "#FFFFFF"))
        btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_ok.setDefault(True)
        btn_ok.clicked.connect(_validate_and_accept)

        btn_cancel = QPushButton("Annuler")
        btn_cancel.setStyleSheet(_btn_style("#64748B", "#FFFFFF"))
        btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancel.clicked.connect(dlg.reject)

        btn_row.addWidget(btn_ok)
        btn_row.addWidget(btn_cancel)
        lay.addLayout(btn_row)

        edit.returnPressed.connect(_validate_and_accept)
        edit.setFocus()

        if dlg.exec() == QDialog.DialogCode.Accepted:
            if chk_depose.isChecked():
                num = edit.text().strip()
                self._update_log_field(log_id, confirmation_num=num, statut="Déposé sur TEJ")
                # Marquer également les RetenueDetail de cette déclaration comme déposées sur TEJ
                try:
                    from models import TejSubmissionLog
                    s_rd = self.db_manager.get_session() if self.db_manager is not None else None
                    if s_rd:
                        try:
                            lg_cur = s_rd.query(TejSubmissionLog).filter_by(id=log_id).first()
                            if lg_cur and lg_cur.declaration_id:
                                marquer_retenues_deposees_tej(
                                    s_rd,
                                    lg_cur.declaration_id,
                                    num,
                                    xml_content=getattr(lg_cur, "xml_content", None) or "",
                                    filepath=lg_cur.filepath or "",
                                )
                                s_rd.commit()
                        finally:
                            s_rd.close()
                except Exception as e_rd:
                    logger.warning(f"_mark_depose_and_confirm marquer_retenues_deposees_tej: {e_rd}")
                try:
                    from compat_bridge import QtSignalBridge
                    QtSignalBridge.instance().data_refreshed.emit()
                except Exception:
                    pass
                self._load_data()
                self._notify_parent_export_dialog()
                styled_info(
                    self,
                    "Dépôt TEJ confirmé",
                    f"Statut : Déposé sur TEJ\nN° de confirmation : {num}\n\n"
                    "Les retenues correspondantes ont été marquées « Déposé sur TEJ » et "
                    "les prochains exports TEJ de cette déclaration passeront automatiquement en « 1 - Rectificatif ».",
                )
            else:
                self._update_log_field(log_id, confirmation_num=None, statut="Généré")
                self._load_data()
                self._notify_parent_export_dialog()
                styled_info(
                    self,
                    "Statut réinitialisé",
                    "Le dépôt a été remis en statut « Généré » (sans N° de confirmation).",
                )

    def _notify_parent_export_dialog(self) -> None:
        """Rafraîchit immédiatement la fenêtre Export TEJ parente (passage Initial ↔ Rectificatif)."""
        parent_w = self.parent()
        if isinstance(parent_w, TejExportDialog) and hasattr(parent_w, "_refresh_after_dashboard_change"):
            try:
                parent_w._refresh_after_dashboard_change()
            except Exception as e:
                logger.warning(f"_notify_parent_export_dialog: {e}")

    def _open_selected_file(self):
        """Ouvre le fichier XML sélectionné (depuis le disque ou depuis l'archive en base de données)."""
        log_id = self._selected_log_id()
        if log_id is None:
            return
        filepath = self._selected_filepath()
        if not filepath or not os.path.exists(filepath):
            xml_db, fname_db = self._load_log_xml_content(log_id)
            if xml_db:
                import tempfile
                tmp_path = os.path.join(tempfile.gettempdir(), fname_db or f"tej_depot_{log_id}.xml")
                with open(tmp_path, "w", encoding="utf-8") as f_tmp:
                    f_tmp.write(xml_db)
                filepath = tmp_path
            else:
                styled_warning(self, "Fichier introuvable", f"Le fichier n'existe plus sur disque et n'est pas archivé en base :\n{filepath or '—'}")
                return
        if sys.platform == "win32":
            os.startfile(filepath)
        else:
            subprocess.Popen(["xdg-open", filepath])

    def _open_selected_folder(self):
        """Ouvre le dossier contenant le fichier sélectionné."""
        filepath = self._selected_filepath()
        if not filepath:
            styled_warning(self, "Sélection", "Veuillez sélectionner une ligne.")
            return
        folder = os.path.dirname(os.path.abspath(filepath))
        if sys.platform == "win32":
            subprocess.Popen(["explorer", folder])
        else:
            subprocess.Popen(["xdg-open", folder])

    @staticmethod
    def _parse_accuse_pdf(pdf_path: str) -> Dict[str, Any]:
        """Extrait les métadonnées d'un Accusé de Dépôt officiel DGI TEJ (PDF)."""
        full_text = ""
        try:
            from pypdf import PdfReader
            reader = PdfReader(pdf_path)
            full_text = "\n".join((page.extract_text() or "") for page in reader.pages)
        except Exception:
            try:
                import fitz  # type: ignore[import-not-found]
                doc = fitz.open(pdf_path)
                try:
                    full_text = "\n".join(page.get_text("text") for page in doc)
                finally:
                    doc.close()
            except Exception as exc:
                raise RuntimeError(f"Aucune bibliothèque PDF disponible (pypdf/fitz) : {exc}") from exc

        res: Dict[str, Any] = {}
        m_ref = re.search(r"R[ée]f[ée]rence\s*:\s*([A-Za-z0-9_-]{8,64})", full_text, re.IGNORECASE)
        if m_ref:
            res["reference"] = m_ref.group(1).strip()

        m_file = re.search(r"Fichier\s+d[ée]pos[ée]\s+sous\s+le\s+nom\s+([A-Za-z0-9_-]+)", full_text, re.IGNORECASE)
        if m_file:
            fname = m_file.group(1).strip()
            res["filename"] = fname if fname.lower().endswith(".xml") else f"{fname}.xml"
            m_parts = re.search(r"(\d{7}[A-Z])-(\d{4})-(\d{1,2})-(\d+)", fname, re.IGNORECASE)
            if m_parts:
                res["mf"] = m_parts.group(1).upper()
                res["annee"] = int(m_parts.group(2))
                res["mois"] = int(m_parts.group(3))
                res["acte_depot"] = int(m_parts.group(4))

        if "mf" not in res:
            m_mf = re.search(r"Matricule\s+fiscal\s+du\s+d[ée]clarant\s*:\s*([A-Za-z0-9/]+)", full_text, re.IGNORECASE)
            if m_mf:
                mf_c, _ = parse_matricule_fiscal(m_mf.group(1))
                if mf_c:
                    res["mf"] = mf_c
        if "acte_depot" not in res:
            m_acte = re.search(r"Code\s+acte\s*:\s*(\d+)", full_text, re.IGNORECASE)
            if m_acte:
                res["acte_depot"] = int(m_acte.group(1))
        if "annee" not in res:
            m_ex = re.search(r"Exercice\s*:\s*(\d{4})", full_text, re.IGNORECASE)
            if m_ex:
                res["annee"] = int(m_ex.group(1))

        m_dt = re.search(r"Date\s+de\s+d[ée]p[ôo]t\s*:\s*(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})", full_text, re.IGNORECASE)
        if m_dt:
            try:
                res["date_depot"] = datetime.strptime(m_dt.group(1).strip(), "%Y-%m-%d %H:%M:%S")
            except ValueError:
                pass

        m_nb = re.search(r"Nombre\s+de\s+Certificats.*?:\s*(\d+)", full_text, re.IGNORECASE | re.DOTALL)
        if m_nb:
            res["nb_certificats"] = int(m_nb.group(1))

        m_rs = re.search(r"Montant\s+total\s+des\s+retenues.*?:\s*([\d\s.,]+)", full_text, re.IGNORECASE | re.DOTALL)
        if m_rs:
            raw_rs = m_rs.group(1).replace("\xa0", "").replace(" ", "").replace(",", ".").strip()
            try:
                res["total_rs"] = round(float(raw_rs), 3)
            except ValueError:
                pass

        return res

    def _import_accuse_pdf(self) -> None:
        """Importe un Accusé de Dépôt PDF officiel DGI TEJ et met à jour l'historique."""
        fp, _ = QFileDialog.getOpenFileName(
            self, "Sélectionner l'Accusé de Dépôt TEJ (PDF)", "", "Fichiers PDF (*.pdf)"
        )
        if not fp:
            return
        try:
            info = self._parse_accuse_pdf(fp)
        except Exception as e:
            styled_critical(self, "Erreur lecture PDF", f"Impossible de lire le PDF :\n{e}")
            return

        ref_conf = str(info.get("reference") or "").strip()
        if not ref_conf:
            styled_warning(
                self, "Accusé non reconnu",
                "Aucune « Référence » d'accusé de dépôt TEJ n'a été détectée dans ce PDF."
            )
            return

        from models import DeclarationMensuelle, Societe, TejSubmissionLog
        session = self.db_manager.get_session() if self.db_manager is not None else None
        if not session:
            return
        try:
            decl_id = self.declaration_id
            soc_id = self.societe_id
            annee = info.get("annee")
            mois = info.get("mois")
            acte = int(info.get("acte_depot", 0))

            # Retrouver strictement la société et la déclaration cible par MF + année + mois du fichier
            if info.get("mf"):
                matched_soc = None
                for soc in session.query(Societe).all():
                    mf_s, _ = parse_matricule_fiscal(soc.identifiant_fiscal)
                    if mf_s == info["mf"]:
                        matched_soc = soc
                        break
                if matched_soc is None:
                    styled_warning(
                        self,
                        "Société introuvable",
                        f"Aucune société enregistrée ne correspond au Matricule Fiscal « {info['mf']} » "
                        "indiqué dans l'accusé de dépôt TEJ.",
                    )
                    return
                soc_id = matched_soc.id
                if annee and mois:
                    dm = session.query(DeclarationMensuelle).filter_by(
                        societe_id=soc_id, annee=annee, mois=mois
                    ).first()
                    decl_id = dm.id if dm else None
            elif soc_id and annee and mois:
                dm = session.query(DeclarationMensuelle).filter_by(
                    societe_id=soc_id, annee=annee, mois=mois
                ).first()
                decl_id = dm.id if dm else None

            # Rechercher une ligne existante (par référence, ou par déclaration+acte non déposée)
            target_log = (
                session.query(TejSubmissionLog)
                .filter_by(confirmation_num=ref_conf)
                .first()
            )
            if target_log is None and decl_id is not None:
                pending = (
                    session.query(TejSubmissionLog)
                    .filter(
                        TejSubmissionLog.declaration_id == decl_id,
                        TejSubmissionLog.acte_depot == acte,
                        TejSubmissionLog.statut.notin_(["Déposé sur TEJ", "Confirmé"]),
                    )
                    .order_by(TejSubmissionLog.date_soumission.desc(), TejSubmissionLog.id.desc())
                    .all()
                )
                if pending:
                    target_log = pending[0]
                    for dup in pending[1:]:
                        session.delete(dup)

            if target_log is None:
                target_log = TejSubmissionLog(
                    declaration_id=decl_id,
                    societe_id=soc_id,
                    acte_depot=acte,
                    annee=annee,
                    mois=mois,
                )
                session.add(target_log)

            target_log.statut = "Déposé sur TEJ"
            target_log.confirmation_num = ref_conf
            if info.get("date_depot"):
                target_log.date_soumission = info["date_depot"]
            if info.get("filename"):
                target_log.filename = info["filename"]
            if info.get("nb_certificats") is not None:
                target_log.nb_certificats = int(info["nb_certificats"])
            if info.get("total_rs") is not None:
                target_log.total_rs = float(info["total_rs"])
            target_log.notes = f"Accusé PDF importé ({os.path.basename(fp)})"
            session.flush()
            nb_ret_maj = marquer_retenues_deposees_tej(
                session,
                target_log.declaration_id,
                ref_conf,
                xml_content=getattr(target_log, "xml_content", None) or "",
                filepath=target_log.filepath or "",
            )
            session.commit()
        except Exception as e:
            session.rollback()
            logger.error(f"_import_accuse_pdf: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'enregistrer l'accusé de dépôt :\n{e}")
            return
        finally:
            session.close()

        try:
            from compat_bridge import QtSignalBridge
            QtSignalBridge.instance().data_refreshed.emit()
        except Exception:
            pass
        self._load_data()
        self._notify_parent_export_dialog()
        styled_info(
            self,
            "Accusé de dépôt TEJ importé ✅",
            f"Statut mis à jour : Déposé sur TEJ\n"
            f"Référence : {ref_conf}\n"
            f"Fichier : {info.get('filename', '—')}\n"
            f"Certificats : {info.get('nb_certificats', '—')}  |  Total RS : {info.get('total_rs', 0.0):.3f} DT\n"
            f"Retenues marquées « Déposé sur TEJ » : {nb_ret_maj}",
        )

    @staticmethod
    def _parse_tej_xml_root_metadata(root: ET.Element, filename: str = "") -> Dict[str, Any]:
        """Extrait les métadonnées d'un élément racine XML TEJ (<DeclarationsRS>)."""
        for elem in root.iter():
            if isinstance(elem.tag, str) and "}" in elem.tag:
                elem.tag = elem.tag.split("}", 1)[1]
        mf_raw = (root.findtext("./Declarant/Identifiant") or "").strip()
        mf_c, _ = parse_matricule_fiscal(mf_raw)
        acte_txt = (root.findtext("./ReferenceDeclaration/ActeDepot") or "").strip()
        annee_txt = (root.findtext("./ReferenceDeclaration/AnneeDepot") or "").strip()
        mois_txt = (root.findtext("./ReferenceDeclaration/MoisDepot") or "").strip()

        # Repli sur le nom de fichier standard TEJ (ex: 1917557M-2026-04-0.xml)
        if filename:
            m_fn = re.match(r"^([0-9A-Za-z]{7,8})[-_](\d{4})[-_](\d{1,2})[-_](\d+)", os.path.basename(filename))
            if m_fn:
                if not mf_c and not mf_raw:
                    mf_c, _ = parse_matricule_fiscal(m_fn.group(1))
                if not annee_txt:
                    annee_txt = m_fn.group(2)
                if not mois_txt:
                    mois_txt = m_fn.group(3)
                if not acte_txt:
                    acte_txt = m_fn.group(4)

        certs = root.findall(".//Certificat")
        tot_rs_mm = 0
        for c_el in certs:
            val_txt = (c_el.findtext("./TotalPayement/TotalMontantRS") or "").strip()
            if val_txt and val_txt.lstrip("-").isdigit():
                tot_rs_mm += int(val_txt)
        return {
            "mf": mf_c or mf_raw.upper(),
            "acte_depot": int(acte_txt) if acte_txt.isdigit() else 0,
            "annee": int(annee_txt) if annee_txt.isdigit() else None,
            "mois": int(mois_txt) if mois_txt.isdigit() else None,
            "nb_certificats": len(certs),
            "total_rs": round(tot_rs_mm / 1000.0, 3),
        }

    @classmethod
    def _parse_tej_xml_metadata(cls, xml_path: str) -> Dict[str, Any]:
        """Extrait les métadonnées d'un fichier XML TEJ (<DeclarationsRS>)."""
        tree = ET.parse(xml_path)
        return cls._parse_tej_xml_root_metadata(tree.getroot(), filename=xml_path)

    @classmethod
    def _parse_tej_xml_metadata_str(cls, xml_str: str, filename: str = "") -> Dict[str, Any]:
        """Extrait les métadonnées d'une chaîne XML TEJ (<DeclarationsRS>)."""
        root = ET.fromstring((xml_str or "").lstrip("\ufeff").encode("utf-8") if isinstance(xml_str, str) else xml_str)
        return cls._parse_tej_xml_root_metadata(root, filename=filename)

    def _integrate_xml_to_history(self) -> None:
        """Intègre un fichier XML TEJ existant dans l'historique des dépôts selon société/année/mois du fichier."""
        fp, _ = QFileDialog.getOpenFileName(
            self, "Sélectionner un fichier XML TEJ à intégrer", "", "Fichiers XML (*.xml)"
        )
        if not fp:
            return
        try:
            meta = self._parse_tej_xml_metadata(fp)
        except Exception as e:
            styled_critical(self, "Erreur lecture XML", f"Impossible de lire le fichier XML TEJ :\n{e}")
            return

        from models import DeclarationMensuelle, Societe, TejSubmissionLog
        session = self.db_manager.get_session() if self.db_manager is not None else None
        if not session:
            return
        try:
            annee = meta.get("annee")
            mois = meta.get("mois")
            acte = int(meta.get("acte_depot", 0))
            soc_id = self.societe_id
            soc_nom = ""
            decl_id: Optional[int] = None

            if meta.get("mf"):
                matched_soc = None
                for soc in session.query(Societe).all():
                    mf_s, _ = parse_matricule_fiscal(soc.identifiant_fiscal)
                    if mf_s == meta["mf"]:
                        matched_soc = soc
                        break
                if matched_soc is None:
                    styled_warning(
                        self,
                        "Société introuvable",
                        f"Aucune société enregistrée ne correspond au Matricule Fiscal « {meta['mf']} » "
                        "indiqué dans le fichier XML TEJ.",
                    )
                    return
                soc_id = matched_soc.id
                soc_nom = matched_soc.raison_sociale or ""
            elif soc_id is not None:
                soc_obj = session.query(Societe).filter_by(id=soc_id).first()
                soc_nom = (soc_obj.raison_sociale or "") if soc_obj else ""

            if soc_id is not None and annee and mois:
                dm = session.query(DeclarationMensuelle).filter_by(
                    societe_id=soc_id, annee=annee, mois=mois
                ).first()
                decl_id = dm.id if dm else None

            fname = os.path.basename(fp)
            existing = (
                session.query(TejSubmissionLog)
                .filter(
                    TejSubmissionLog.societe_id == soc_id,
                    TejSubmissionLog.annee == annee,
                    TejSubmissionLog.mois == mois,
                    TejSubmissionLog.acte_depot == acte,
                    TejSubmissionLog.filename == fname,
                )
                .first()
            )
            if existing is None:
                existing = TejSubmissionLog(
                    declaration_id=decl_id,
                    societe_id=soc_id,
                    acte_depot=acte,
                    annee=annee,
                    mois=mois,
                    date_soumission=datetime.fromtimestamp(os.path.getmtime(fp)),
                    statut="Généré",
                )
                session.add(existing)
            else:
                existing.declaration_id = decl_id

            existing.filepath = fp
            existing.filename = fname
            existing.nb_certificats = int(meta.get("nb_certificats", 0))
            existing.total_rs = float(meta.get("total_rs", 0.0))
            try:
                with open(fp, "r", encoding="utf-8", errors="replace") as f_in:
                    existing.xml_content = f_in.read()
            except Exception:
                pass
            if not (existing.notes or "").strip():
                existing.notes = "XML intégré manuellement"
            session.commit()
        except Exception as e:
            session.rollback()
            logger.error(f"_integrate_xml_to_history: {e}", exc_info=True)
            styled_critical(self, "Erreur", f"Impossible d'intégrer le fichier XML dans l'historique :\n{e}")
            return
        finally:
            session.close()

        self._load_data()
        self._notify_parent_export_dialog()
        per_str = f"{MOIS_NOMS.get(int(mois), str(mois))} {annee}" if (mois and annee) else "—"
        styled_info(
            self,
            "XML intégré dans l'historique ✅",
            f"Société : {soc_nom or '—'}  |  Période : {per_str}\n"
            f"Fichier : {os.path.basename(fp)}\n"
            f"Acte : {acte}  |  Certificats : {meta.get('nb_certificats', 0)}  |  "
            f"Total RS : {meta.get('total_rs', 0.0):.3f} DT",
        )

    def _integrate_selected_to_retenues(self) -> None:
        """Intègre les certificats du dépôt sélectionné dans les Retenues selon la société, l'année et le mois du fichier."""
        fp: Optional[str] = None
        xml_db: Optional[str] = None
        log_id: Optional[int] = None
        log_decl_id: Optional[int] = None
        log_acte: int = 0
        log_soc_id: Optional[int] = None
        log_annee: Optional[int] = None
        log_mois: Optional[int] = None
        log_fname: str = ""
        cand_fp_raw: str = ""
        from_saved_state: bool = False

        rows = self._table.selectionModel().selectedRows()
        if rows:
            r = rows[0].row()
            it0 = self._table.item(r, self.COL_ID)
            if it0 is not None:
                raw_lid = it0.data(Qt.ItemDataRole.UserRole)
                log_id = int(raw_lid) if raw_lid is not None else None
                xml_db, log_fname = self._load_log_xml_content(log_id)
                cand_fp = it0.data(Qt.ItemDataRole.UserRole + 1)
                raw_did = it0.data(Qt.ItemDataRole.UserRole + 2)
                log_decl_id = int(raw_did) if raw_did is not None else None
                raw_acte = it0.data(Qt.ItemDataRole.UserRole + 3)
                log_acte = int(raw_acte) if raw_acte is not None else 0
                cand_fp_raw = str(cand_fp or "").strip()
                if cand_fp_raw and os.path.exists(cand_fp_raw):
                    fp = cand_fp_raw
                # Récupérer société/année/mois mémorisés sur la ligne de log
                s_meta = self.db_manager.get_session() if self.db_manager is not None else None
                if s_meta:
                    try:
                        from models import DeclarationMensuelle as _DM, TejSubmissionLog
                        lg = s_meta.query(TejSubmissionLog).filter_by(id=log_id).first()
                        if lg:
                            log_soc_id = int(lg.societe_id) if lg.societe_id is not None else None
                            log_annee = int(lg.annee) if lg.annee is not None else None
                            log_mois = int(lg.mois) if lg.mois is not None else None
                            if log_decl_id is None and lg.declaration_id is not None:
                                log_decl_id = int(lg.declaration_id)
                            if lg.acte_depot is not None:
                                log_acte = int(lg.acte_depot)
                            if not log_fname and lg.filename:
                                log_fname = str(lg.filename)
                        if log_decl_id is None and log_soc_id is not None and log_annee and log_mois:
                            dm_row = s_meta.query(_DM).filter_by(
                                societe_id=log_soc_id, annee=log_annee, mois=log_mois
                            ).first()
                            if dm_row is not None:
                                log_decl_id = int(dm_row.id)
                    finally:
                        s_meta.close()

        # Si le XML n'est pas encore archivé en base et le chemin d'origine est introuvable,
        # rechercher le fichier par son nom dans les dossiers courants avant de solliciter l'utilisateur.
        if not xml_db and not fp and log_fname:
            home_d = os.path.expanduser("~")
            cand_dirs = [
                os.path.dirname(cand_fp_raw) if cand_fp_raw else "",
                os.getcwd(),
                os.path.join(home_d, "Desktop"),
                os.path.join(home_d, "OneDrive", "Desktop"),
                os.path.join(home_d, "OneDrive", "Bureau"),
                os.path.join(home_d, "Documents"),
                os.path.join(home_d, "Downloads"),
                os.path.join(home_d, "Téléchargements"),
            ]
            for d_cand in cand_dirs:
                if not d_cand:
                    continue
                p_try = os.path.join(d_cand, log_fname)
                if os.path.isfile(p_try):
                    fp = p_try
                    break

        # Si aucun XML n'est disponible (ni en base ni sur disque), tenter la reconstruction depuis l'état enregistré
        if not xml_db and not fp:
            state_decl_id = log_decl_id if log_decl_id is not None else self.declaration_id
            if state_decl_id is not None and self.db_manager is not None:
                try:
                    xml_state = reconstruct_xml_from_saved_state(
                        self.db_manager, state_decl_id, acte_depot=log_acte
                    )
                    if xml_state:
                        xml_db = xml_state
                        from_saved_state = True
                except Exception as e_st:
                    logger.debug(f"_integrate_selected_to_retenues saved_state fallback: {e_st}")

        if not xml_db and not fp:
            start_dir = ""
            if cand_fp_raw and os.path.isdir(os.path.dirname(cand_fp_raw)):
                start_dir = os.path.dirname(cand_fp_raw)
            dlg_title = (
                f"Fichier XML introuvable sur disque — Sélectionner {log_fname}"
                if log_fname
                else "Sélectionner le fichier TEJ à intégrer aux Retenues"
            )
            fp, _ = QFileDialog.getOpenFileName(
                self,
                dlg_title,
                start_dir,
                "Fichiers TEJ (*.xml *.xlsx *.xls *.csv);;XML TEJ (*.xml);;Excel (*.xlsx *.xls);;CSV (*.csv)",
            )
            if not fp:
                return

        try:
            from import_tej_qt import TejImportPreviewDialog, apply_tej_import_to_db, read_tej_certificates, read_tej_xml_string
            from msgbox_qt import styled_question

            is_xml_source = bool(xml_db or (fp and fp.lower().endswith(".xml")))
            certs = read_tej_xml_string(xml_db) if xml_db else read_tej_certificates(fp or "")
            if not certs:
                styled_warning(self, "Aucun certificat", "Aucun certificat valide trouvé dans le fichier sélectionné.")
                return

            # 1. Extraire MF, année et mois depuis le fichier de dépôt (ou depuis la ligne d'historique pour Excel/CSV)
            file_meta: Dict[str, Any] = {}
            try:
                if xml_db:
                    file_meta = self._parse_tej_xml_metadata_str(xml_db, filename=log_fname)
                elif fp and fp.lower().endswith(".xml"):
                    file_meta = self._parse_tej_xml_metadata(fp)
            except Exception:
                file_meta = {}

            raw_decl_mf = (file_meta.get("mf") or str(certs[0].get("declarant") or "")).strip()
            file_mf, _ = parse_matricule_fiscal(raw_decl_mf) if raw_decl_mf else ("", "")
            if not file_mf and file_meta.get("mf"):
                file_mf = str(file_meta.get("mf")).strip()
            if is_xml_source:
                file_annee = file_meta.get("annee") or (int(certs[0]["annee"]) if certs[0].get("annee") else None) or log_annee
                file_mois = file_meta.get("mois") or (int(certs[0]["mois"]) if certs[0].get("mois") else None) or log_mois
            else:
                file_annee = file_meta.get("annee") or log_annee or (int(certs[0]["annee"]) if certs[0].get("annee") else None)
                file_mois = file_meta.get("mois") or log_mois or (int(certs[0]["mois"]) if certs[0].get("mois") else None)

            from models import DeclarationMensuelle, Societe, TejSubmissionLog
            session = self.db_manager.get_session() if self.db_manager is not None else None
            if not session:
                return
            try:
                # 2. Résoudre la société cible strictement depuis le MF du fichier (ou log)
                target_soc = None
                if file_mf:
                    for soc in session.query(Societe).all():
                        mf_s, _ = parse_matricule_fiscal(soc.identifiant_fiscal)
                        if mf_s == file_mf:
                            target_soc = soc
                            break
                    if target_soc is None:
                        styled_warning(
                            self,
                            "Société introuvable",
                            f"Aucune société enregistrée ne correspond au Matricule Fiscal « {file_mf} » "
                            "contenu dans le fichier de dépôt TEJ.\n\n"
                            "Import annulé pour éviter d'affecter les retenues au mauvais dossier.",
                        )
                        return
                elif log_soc_id is not None:
                    target_soc = session.query(Societe).filter_by(id=log_soc_id).first()
                elif self.societe_id is not None:
                    target_soc = session.query(Societe).filter_by(id=self.societe_id).first()

                if target_soc is None or not file_annee or not file_mois:
                    styled_warning(
                        self,
                        "Informations de dépôt incomplètes",
                        "Impossible de déterminer avec certitude la société, l'année et le mois du fichier de dépôt TEJ.",
                    )
                    return

                target_soc_id = int(target_soc.id)
                soc_nom = target_soc.raison_sociale or ""
                mois_nom = MOIS_NOMS.get(int(file_mois), f"Mois {file_mois}")

                # Archiver le XML sur l'entrée d'historique sélectionnée si elle n'en avait pas encore
                if log_id is not None and fp and fp.lower().endswith(".xml") and not from_saved_state and not (xml_db and not fp):
                    try:
                        lg_upd = session.query(TejSubmissionLog).filter_by(id=log_id).first()
                        if lg_upd is not None and (lg_upd.societe_id in (None, target_soc_id)):
                            with open(fp, "r", encoding="utf-8", errors="replace") as f_arch:
                                lg_upd.xml_content = f_arch.read()
                            lg_upd.filepath = fp
                            if not lg_upd.filename:
                                lg_upd.filename = os.path.basename(fp)
                    except Exception:
                        pass
                elif log_id is not None and from_saved_state and xml_db:
                    try:
                        lg_upd = session.query(TejSubmissionLog).filter_by(id=log_id).first()
                        if lg_upd is not None and not lg_upd.xml_content and (lg_upd.societe_id in (None, target_soc_id)):
                            lg_upd.xml_content = xml_db
                    except Exception:
                        pass

                # 3. Résoudre la déclaration cible strictement par (société, année, mois) du fichier
                decl = session.query(DeclarationMensuelle).filter_by(
                    societe_id=target_soc_id,
                    annee=int(file_annee),
                    mois=int(file_mois),
                ).first()
                if decl is None:
                    if not styled_question(
                        self,
                        "Créer la déclaration mensuelle ?",
                        f"Le fichier de dépôt TEJ concerne :\n"
                        f"  • Société : {soc_nom}\n"
                        f"  • Période : {mois_nom} {file_annee}\n\n"
                        "Cette déclaration mensuelle n'existe pas encore.\n"
                        "Voulez-vous la créer en brouillon pour y intégrer ces retenues ?",
                    ):
                        session.rollback()
                        return
                    decl = DeclarationMensuelle(
                        societe_id=target_soc_id,
                        mois=int(file_mois),
                        annee=int(file_annee),
                    )
                    session.add(decl)
                    session.flush()

                dlg = TejImportPreviewDialog(
                    self, certs, default_mois=int(decl.mois), default_annee=int(decl.annee), societe_nom=soc_nom
                )
                if from_saved_state:
                    dlg.setWindowTitle(f"{dlg.windowTitle()} — depuis l'état enregistré")
                # Si un export portail (ex. Excel daté du mois de dépôt) n'a aucun certificat filtré sur default_mois,
                # afficher automatiquement tous les certificats du fichier sélectionné au lieu d'un tableau vide.
                if not dlg.filtered_certificates and certs and hasattr(dlg, "_chk_all_periods"):
                    dlg._chk_all_periods.setChecked(True)
                # L'import depuis l'historique des dépôts TEJ n'écrase jamais les retenues déjà importées :
                # mode fusion anti-doublon imposé.
                if hasattr(dlg, "_rad_merge") and hasattr(dlg, "_rad_replace"):
                    dlg._rad_merge.setChecked(True)
                    dlg._rad_merge.setText("Fusion anti-doublon (conserve les retenues déjà importées)")
                    dlg._rad_replace.setVisible(False)
                if dlg.exec() != QDialog.DialogCode.Accepted:
                    session.rollback()
                    return
                sel_certs = dlg.selected_certificates
                canc_certs = dlg.cancelled_certificates
                if not sel_certs and not canc_certs:
                    session.rollback()
                    styled_warning(
                        self,
                        "Aucun certificat sélectionné",
                        "Aucun certificat actif ne correspond à la période sélectionnée dans la fenêtre d'aperçu.\n"
                        "Cochez « Tous les mois du fichier » si la date des certificats diffère du mois de déclaration.",
                    )
                    return
                summary = apply_tej_import_to_db(
                    session=session,
                    declaration_id=int(decl.id),
                    societe_id=target_soc_id,
                    certificates=sel_certs,
                    replace_existing=False,
                    cancelled_certificates=canc_certs,
                )
                session.commit()
                self._retenues_modified = True
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

            self._load_data()
            self._notify_parent_export_dialog()

            nb_tot = int(summary.get("total_certs", 0))
            nb_dup = int(summary.get("deja_existants_maj", 0))
            nb_new = max(0, nb_tot - nb_dup)
            styled_info(
                self,
                "Intégration TEJ terminée ✅",
                f"Société : {soc_nom}\n"
                f"Période cible : {mois_nom} {file_annee}\n"
                f"Nouvelles retenues ajoutées : {nb_new}\n"
                f"Doublons ignorés (déjà présents) : {nb_dup}\n"
                f"Annulés supprimés : {summary.get('annules_supprimes', 0)}  |  "
                f"Rectifiés remplacés : {summary.get('rectifies_remplaces', 0)}",
            )
        except Exception as e:
            logger.error(f"_integrate_selected_to_retenues: {e}", exc_info=True)
            styled_critical(self, "Erreur d'intégration", f"Impossible d'intégrer les retenues :\n{e}")

    def _delete_selected(self):
        """Supprime l'entrée de log sélectionnée (après confirmation)."""
        log_id = self._selected_log_id()
        if log_id is None:
            return
        from msgbox_qt import styled_question
        if not styled_question(
            self, "Confirmer la suppression",
            "Supprimer cette entrée de l'historique TEJ ?\n(Le fichier XML sur le disque ne sera pas supprimé.)",
            yes_text="Supprimer", no_text="Annuler"
        ):
            return
        try:
            from models import TejSubmissionLog
            session = self.db_manager.get_session() if self.db_manager is not None else None
            if session:
                try:
                    log = session.query(TejSubmissionLog).filter_by(id=log_id).first()
                    if log:
                        session.delete(log)
                        session.commit()
                finally:
                    session.close()
            self._load_data()
            self._notify_parent_export_dialog()
        except Exception as e:
            styled_critical(self, "Erreur", f"Impossible de supprimer l'entrée :\n{e}")


# ==================== DIALOGUE INDÉPENDANT EXPORT TEJ LOYERS ====================

class TejLoyersExportDialog(QDialog):
    """Formulaire indépendant d'exportation XML TEJ dédié aux retenues à la source sur loyers
    (Codes DGI 4 / 5 -> RS1_000002 ; Code 11 hôtels -> RS1_000001).
    """

    def __init__(self, parent: Optional[QWidget], db_manager, declaration_id: int):
        super().__init__(parent)
        self.db_manager = db_manager
        self.declaration_id = declaration_id
        self.exporter = TejXmlExporter(db_manager)
        self.loyers_data: List[Dict[str, Any]] = []
        self.generated_xml: Optional[str] = None
        self._block_signals: bool = False
        self._societe_id: Optional[int] = None

        self.setWindowTitle("🏢 Export TEJ (XML) — Retenues sur Loyers")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.resize(1040, 680)
        self.setModal(True)

        self._build_ui()
        self._load_data()

    def _build_ui(self) -> None:
        vl = QVBoxLayout(self)
        vl.setSpacing(10)
        vl.setContentsMargins(14, 14, 14, 14)

        hdr = QGroupBox("🏢 Référence de dépôt TEJ — Retenues sur Loyers")
        hl = QHBoxLayout(hdr)
        self._lbl_info = QLabel("Chargement de la déclaration…")
        self._lbl_info.setStyleSheet(f"font-size: 10pt; font-weight: bold; color: {COLORS['text_primary']};")
        hl.addWidget(self._lbl_info, stretch=1)

        hl.addWidget(QLabel("Acte de dépôt :"))
        self._bg_acte = QButtonGroup(self)
        self._rb_initial = QRadioButton("0 - Initial")
        self._rb_initial.setChecked(True)
        self._rb_rectif = QRadioButton("1 - Rectificatif")
        self._bg_acte.addButton(self._rb_initial, 0)
        self._bg_acte.addButton(self._rb_rectif, 1)
        self._rb_initial.toggled.connect(self._on_acte_changed)
        self._rb_rectif.toggled.connect(self._on_acte_changed)

        self._cb_rectif_action = QComboBox()
        self._cb_rectif_action.addItem("➕ Ajouter (<AjouterCertificats>)", userData="Ajouter")
        self._cb_rectif_action.addItem("✏️ Modifier (<ModifierCertificats>)", userData="Modifier")
        self._cb_rectif_action.addItem("🗑️ Supprimer (<SupprimerCertificats>)", userData="Supprimer")
        self._cb_rectif_action.setVisible(False)
        self._cb_rectif_action.currentIndexChanged.connect(self._regenerate_preview)

        hl.addWidget(self._rb_initial)
        hl.addWidget(self._rb_rectif)
        hl.addWidget(self._cb_rectif_action)
        vl.addWidget(hdr)

        self._tabs = QTabWidget()

        # Onglet 1 : Tableau des loyers
        w_tbl = QWidget()
        vt = QVBoxLayout(w_tbl)
        vt.setContentsMargins(6, 8, 6, 6)
        self._lbl_summary = QLabel("")
        self._lbl_summary.setStyleSheet(f"font-weight: 600; color: {COLORS['primary']};")
        vt.addWidget(self._lbl_summary)

        self._table = QTableWidget(0, 10)
        self._table.setHorizontalHeaderLabels([
            "✅", "Local / Contrat", "Bailleur", "MF / CIN",
            "Base HT (D)", "TVA %", "Taux RS %", "Montant RS (D)",
            "📅 Date Paiement", "📝 N° Déclarant",
        ])
        hv = self._table.horizontalHeader()
        hv.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hv.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hv.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for ci in (3, 4, 5, 6, 7, 8, 9):
            hv.setSectionResizeMode(ci, QHeaderView.ResizeMode.ResizeToContents)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        self._table.itemChanged.connect(self._on_item_changed)
        self._table.cellDoubleClicked.connect(self._on_double_clicked)
        self._table.setToolTip(
            "Colonnes jaunes : éditables (Base HT, TVA %, Taux RS %, Date Paiement, N° Déclarant).\n"
            "Double-cliquez sur le bailleur pour ouvrir sa fiche tiers."
        )
        vt.addWidget(self._table, stretch=1)
        self._tabs.addTab(w_tbl, "🏢 Loyers à déclarer")

        # Onglet 2 : XML
        w_xml = QWidget()
        vx = QVBoxLayout(w_xml)
        self._xml_view = QTextEdit()
        self._xml_view.setReadOnly(True)
        self._xml_view.setFontFamily("Consolas, Courier New, monospace")
        self._xml_view.setStyleSheet("background-color: #1e293b; color: #f8fafc; font-size: 9pt;")
        vx.addWidget(self._xml_view)
        self._tabs.addTab(w_xml, "📄 Code XML TEJ")

        # Onglet 3 : Contrôles
        w_warn = QWidget()
        vw = QVBoxLayout(w_warn)
        self._warn_view = QTextEdit()
        self._warn_view.setReadOnly(True)
        self._warn_view.setStyleSheet(f"color: {COLORS.get('warning', '#d97706')}; font-size: 9pt;")
        vw.addWidget(self._warn_view)
        self._tabs.addTab(w_warn, "⚠️ Contrôles && Avertissements")

        vl.addWidget(self._tabs, stretch=1)

        bar = QHBoxLayout()
        btn_ref = QPushButton("🔄 Actualiser")
        btn_ref.setStyleSheet("background:#0284c7;color:white;font-weight:600;padding:7px 14px;border-radius:4px;")
        btn_ref.clicked.connect(self._load_data)
        bar.addWidget(btn_ref)

        btn_rst = QPushButton("🔄 Réinitialiser")
        btn_rst.setToolTip("Recharge les loyers et valeurs par défaut depuis les contrats et la déclaration.")
        btn_rst.setStyleSheet("background:#d97706;color:white;font-weight:600;padding:7px 14px;border-radius:4px;")
        btn_rst.clicked.connect(self._on_reset_clicked)
        bar.addWidget(btn_rst)
        bar.addStretch()

        btn_exp = QPushButton("💾 Enregistrer le fichier XML Loyers…")
        btn_exp.setStyleSheet("background:#2563eb;color:white;font-weight:bold;padding:7px 18px;border-radius:4px;")
        btn_exp.clicked.connect(self._do_export)
        bar.addWidget(btn_exp)

        btn_close = QPushButton("Fermer")
        btn_close.setStyleSheet("background:#64748b;color:white;padding:7px 16px;border-radius:4px;")
        btn_close.clicked.connect(self.reject)
        bar.addWidget(btn_close)
        vl.addLayout(bar)

    def _current_rectif_action(self) -> str:
        val = self._cb_rectif_action.currentData()
        return str(val) if val in ("Ajouter", "Modifier", "Supprimer") else "Ajouter"

    def _on_reset_clicked(self) -> None:
        if not styled_question(
            self,
            "Réinitialiser TEJ Loyers",
            "Recharger tous les loyers et réinitialiser les modifications manuelles ?",
        ):
            return
        self._rb_initial.setChecked(True)
        self._cb_rectif_action.setCurrentIndex(0)
        self._cb_rectif_action.setVisible(False)
        self._load_data()

    def _on_acte_changed(self) -> None:
        self._cb_rectif_action.setVisible(self._rb_rectif.isChecked())
        self._regenerate_preview()

    def _load_data(self) -> None:
        from models import ContratLocation, DeclarationMensuelle, RetenueDetail, Tiers
        self.loyers_data = []
        session = self.db_manager.get_session() if self.db_manager is not None else None
        if not session:
            return
        try:
            decl = session.query(DeclarationMensuelle).filter_by(id=self.declaration_id).first()
            if not decl:
                return
            self._societe_id = decl.societe_id
            mois = int(decl.mois or 1)
            annee = int(decl.annee or datetime.now().year)
            mois_nom = MOIS_NOMS.get(mois, f"Mois {mois}")
            soc_nom = decl.societe.raison_sociale if decl.societe else "Société"
            self._lbl_info.setText(f"Société : {soc_nom}  |  Période : {mois_nom} {annee}")

            # 1. Retenues loyers déjà enregistrées sur cette déclaration
            rd_by_contrat: Dict[int, Any] = {}
            extra_rds: List[Any] = []
            for rd in session.query(RetenueDetail).filter_by(declaration_id=self.declaration_id).all():
                if getattr(rd, "statut_tej", "Actif") == "Annulé":
                    continue
                cid = getattr(rd, "contrat_location_id", None)
                if cid:
                    rd_by_contrat[int(cid)] = rd
                elif int(getattr(rd, "code_retenue", 0) or 0) in (4, 5, 11):
                    extra_rds.append(rd)

            idx_l = 1
            contrats = (
                session.query(ContratLocation)
                .filter_by(societe_id=decl.societe_id)
                .order_by(ContratLocation.id.asc())
                .all()
            )
            for c in contrats:
                if getattr(c, "is_produit", False):
                    continue
                loyer_ht = float(c.get_loyer_mois(annee, mois) or 0.0)
                if loyer_ht <= 0.0:
                    continue
                rd_link = rd_by_contrat.get(c.id)
                t_obj = session.query(Tiers).filter_by(id=c.bailleur_tiers_id).first() if c.bailleur_tiers_id else None
                mf = (getattr(t_obj, "identifiant_fiscal", None) if t_obj else None) or c.bailleur_identifiant_fiscal or ""
                cin = (getattr(t_obj, "cin", None) if t_obj else None) or c.bailleur_cin or ""
                nom = (getattr(t_obj, "nom", None) if t_obj else None) or c.bailleur_nom or f"Bailleur {idx_l}"
                adr = (getattr(t_obj, "adresse", None) if t_obj else None) or c.bailleur_adresse or "Tunisie"
                mail = (getattr(t_obj, "email", None) if t_obj else None) or c.bailleur_email or ""
                tel = (getattr(t_obj, "telephone", None) if t_obj else None) or c.bailleur_telephone or ""
                dn = getattr(t_obj, "date_naissance", None) if t_obj else None
                tp_raw = str(getattr(t_obj, "type_personne", "") or ("PM" if (mf and not cin) else "PP")).upper()

                raw_t_val = getattr(rd_link, "taux_retenue", None) if rd_link else getattr(c, "taux_retenue", None)
                t_raw = float(raw_t_val if raw_t_val is not None else 0.10)
                taux_rs = (t_raw / 100.0) if t_raw > 0.5 else t_raw
                code_dgi = int((getattr(rd_link, "code_retenue", None) if rd_link else c.code_retenue) or (5 if tp_raw == "PM" else 4))
                taux_tva = float(getattr(c, "taux_tva", 19.0) or 19.0) if getattr(c, "soumis_tva", False) else 0.0
                tva_val = round(loyer_ht * taux_tva / 100.0, 3)
                ttc_val = round(loyer_ht + tva_val, 3)
                rs_val = round(ttc_val * taux_rs, 3)
                dp_str = (getattr(rd_link, "date_paiement", None) if rd_link else None) or f"28/{mois:02d}/{annee}"
                ref_def = (getattr(rd_link, "num_cert", None) if rd_link else None) or f"LOY-{mois:02d}{annee % 100:02d}-{idx_l:02d}"

                self.loyers_data.append({
                    "facture_id": -int(c.id),
                    "contrat_id": int(c.id),
                    "local_nom": c.designation_local or f"Local #{c.id}",
                    "facture_numero": sanitize_tej_ref(ref_def, max_len=15),
                    "ref_declarant": sanitize_tej_ref(ref_def, max_len=15),
                    "fournisseur_nom": sanitize_tej_text(nom),
                    "fournisseur_mf": mf,
                    "fournisseur_cin": cin,
                    "fournisseur_date_naissance": dn,
                    "fournisseur_adresse": sanitize_tej_text(adr),
                    "fournisseur_email": mail,
                    "fournisseur_tel": tel,
                    "type_tiers": tp_raw,
                    "tiers_id": t_obj.id if t_obj else c.bailleur_tiers_id,
                    "total_ht": loyer_ht,
                    "taux_tva": taux_tva,
                    "total_tva": tva_val,
                    "total_ttc": ttc_val,
                    "base_rs": ttc_val,
                    "taux_rs": taux_rs,
                    "taux_rs_custom": taux_rs,
                    "code_dgi": code_dgi,
                    "montant_rs": rs_val,
                    "bases_tva": [{"taux": taux_tva, "ht": loyer_ht, "tva": tva_val, "ttc": ttc_val}],
                    "date_paiement": dp_str,
                    "date_facture_str": dp_str,
                    "is_loyer": True,
                    "selected": True,
                })
                idx_l += 1

            # 2. Retenues loyers saisies manuellement (sans contrat lié)
            for rd in extra_rds:
                t_obj = session.query(Tiers).filter_by(id=rd.tiers_id).first() if rd.tiers_id else None
                mf = rd.identifiant_fiscal_beneficiaire or (t_obj.identifiant_fiscal if t_obj else "") or ""
                cin = rd.cin_beneficiaire or (t_obj.cin if t_obj else "") or ""
                nom = rd.nom_beneficiaire or (t_obj.nom if t_obj else f"Bailleur {idx_l}")
                tp_raw = str(getattr(t_obj, "type_personne", "") or ("PM" if (mf and not cin) else "PP")).upper()
                loyer_ht = float(rd.base_retenue or 0.0)
                t_raw = float(rd.taux_retenue or 0.10)
                taux_rs = (t_raw / 100.0) if t_raw > 0.5 else t_raw
                code_dgi = int(rd.code_retenue or (5 if tp_raw == "PM" else 4))
                rs_val = round(loyer_ht * taux_rs, 3)
                dp_str = (rd.date_paiement or rd.date_creation or f"28/{mois:02d}/{annee}").strip()
                ref_def = rd.num_cert or f"LOY-{mois:02d}{annee % 100:02d}-{idx_l:02d}"
                self.loyers_data.append({
                    "facture_id": -100000 - int(rd.id),
                    "contrat_id": None,
                    "local_nom": rd.intitule_retenue or "Loyer (onglet RS)",
                    "facture_numero": sanitize_tej_ref(ref_def, max_len=15),
                    "ref_declarant": sanitize_tej_ref(ref_def, max_len=15),
                    "fournisseur_nom": sanitize_tej_text(nom),
                    "fournisseur_mf": mf,
                    "fournisseur_cin": cin,
                    "fournisseur_date_naissance": getattr(t_obj, "date_naissance", None) if t_obj else None,
                    "fournisseur_adresse": sanitize_tej_text(getattr(t_obj, "adresse", None) if t_obj else "Tunisie"),
                    "fournisseur_email": (getattr(t_obj, "email", None) if t_obj else "") or "",
                    "fournisseur_tel": (getattr(t_obj, "telephone", None) if t_obj else "") or "",
                    "type_tiers": tp_raw,
                    "tiers_id": rd.tiers_id,
                    "total_ht": loyer_ht,
                    "taux_tva": 0.0,
                    "total_tva": 0.0,
                    "total_ttc": loyer_ht,
                    "base_rs": loyer_ht,
                    "taux_rs": taux_rs,
                    "taux_rs_custom": taux_rs,
                    "code_dgi": code_dgi,
                    "montant_rs": rs_val,
                    "bases_tva": [{"taux": 0.0, "ht": loyer_ht, "tva": 0.0, "ttc": loyer_ht}],
                    "date_paiement": dp_str,
                    "date_facture_str": dp_str,
                    "is_loyer": True,
                    "selected": True,
                })
                idx_l += 1
        finally:
            session.close()

        self._populate_table()
        self._regenerate_preview()

    def _populate_table(self) -> None:
        self._block_signals = True
        self._table.setRowCount(0)
        try:
            for item in self.loyers_data:
                r = self._table.rowCount()
                self._table.insertRow(r)
                chk = QTableWidgetItem()
                chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                chk.setCheckState(Qt.CheckState.Checked if item.get("selected", True) else Qt.CheckState.Unchecked)
                self._table.setItem(r, 0, chk)

                def _ro(txt: str, align=Qt.AlignmentFlag.AlignLeft) -> QTableWidgetItem:
                    it = QTableWidgetItem(txt)
                    it.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
                    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    return it

                def _ed(txt: str, align=Qt.AlignmentFlag.AlignCenter) -> QTableWidgetItem:
                    it = QTableWidgetItem(txt)
                    it.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
                    it.setBackground(QColor("#fefce8"))
                    return it

                ident = item.get("fournisseur_mf") or item.get("fournisseur_cin") or "—"
                self._table.setItem(r, 1, _ro(str(item.get("local_nom", ""))))
                self._table.setItem(r, 2, _ro(str(item.get("fournisseur_nom", ""))))
                self._table.setItem(r, 3, _ro(str(ident), Qt.AlignmentFlag.AlignCenter))
                self._table.setItem(r, 4, _ed(f"{float(item.get('total_ht', 0.0)):.3f}", Qt.AlignmentFlag.AlignRight))
                self._table.setItem(r, 5, _ed(f"{float(item.get('taux_tva', 0.0)):.0f}", Qt.AlignmentFlag.AlignCenter))
                self._table.setItem(r, 6, _ed(f"{float(item.get('taux_rs_custom', 0.10)) * 100:.2f}", Qt.AlignmentFlag.AlignCenter))
                self._table.setItem(r, 7, _ro(f"{float(item.get('montant_rs', 0.0)):.3f}", Qt.AlignmentFlag.AlignRight))
                self._table.setItem(r, 8, _ed(str(item.get("date_paiement", ""))))
                self._table.setItem(r, 9, _ed(str(item.get("ref_declarant", "")), Qt.AlignmentFlag.AlignLeft))
        finally:
            self._block_signals = False
        self._update_summary()

    def _update_summary(self) -> None:
        sel = [x for x in self.loyers_data if x.get("selected")]
        tot_b = sum(float(x.get("total_ttc", 0.0)) for x in sel)
        tot_rs = sum(float(x.get("montant_rs", 0.0)) for x in sel)
        self._lbl_summary.setText(
            f"🏢 {len(sel)} / {len(self.loyers_data)} loyer(s) sélectionné(s)  |  "
            f"Base totale : {tot_b:,.3f} DT  |  Total RS Loyers : {tot_rs:,.3f} DT".replace(",", " ")
        )

    def _on_item_changed(self, item: Optional[QTableWidgetItem]) -> None:
        if self._block_signals or item is None:
            return
        r, c = item.row(), item.column()
        if not (0 <= r < len(self.loyers_data)):
            return
        d = self.loyers_data[r]
        if c == 0:
            d["selected"] = (item.checkState() == Qt.CheckState.Checked)
        elif c in (4, 5, 6):
            try:
                val = float(item.text().replace("%", "").replace(",", ".").replace(" ", "").strip() or "0")
                if c == 4:
                    d["total_ht"] = max(0.0, val)
                elif c == 5:
                    d["taux_tva"] = max(0.0, val)
                elif c == 6:
                    d["taux_rs_custom"] = max(0.0, val / 100.0)
                    d["taux_rs"] = d["taux_rs_custom"]
                ht = float(d["total_ht"])
                ttva = float(d["taux_tva"])
                tva = round(ht * ttva / 100.0, 3)
                ttc = round(ht + tva, 3)
                rs = round(ttc * float(d["taux_rs_custom"]), 3)
                d["total_tva"] = tva
                d["total_ttc"] = ttc
                d["base_rs"] = ttc
                d["montant_rs"] = rs
                d["bases_tva"] = [{"taux": ttva, "ht": ht, "tva": tva, "ttc": ttc}]
                self._block_signals = True
                it7 = self._table.item(r, 7)
                if it7 is not None:
                    it7.setText(f"{rs:.3f}")
                self._block_signals = False
            except ValueError:
                pass
        elif c == 8:
            d["date_paiement"] = item.text().strip()
        elif c == 9:
            d["ref_declarant"] = item.text().strip()
        self._update_summary()
        self._regenerate_preview()

    def _on_double_clicked(self, row: int, col: int) -> None:
        if col in (0, 4, 5, 6, 8, 9) or not (0 <= row < len(self.loyers_data)):
            return
        d = self.loyers_data[row]
        try:
            from models import TypeTiers
            from tiers_dialogs_qt import TiersCreateDialogQt
            dlg = TiersCreateDialogQt(
                self, self.db_manager,
                type_tiers=TypeTiers.BAILLEUR,
                title="Fiche Bailleur",
                tiers_id=d.get("tiers_id"),
                societe_id=self._societe_id,
                default_nom="" if d.get("tiers_id") else str(d.get("fournisseur_nom", "")),
            )
            if dlg.exec() == QDialog.DialogCode.Accepted:
                self._load_data()
        except Exception as e:
            logger.error(f"TejLoyersExportDialog._on_double_clicked: {e}", exc_info=True)

    def _regenerate_preview(self) -> None:
        acte = 1 if self._rb_rectif.isChecked() else 0
        sel = [x for x in self.loyers_data if x.get("selected")]
        if not sel:
            self.generated_xml = ""
            self._xml_view.setPlainText("Aucun loyer sélectionné.")
            self._warn_view.setPlainText("Sélectionnez au moins un contrat de location.")
            return
        try:
            xml_str, warnings = self.exporter.generate_xml(
                self.declaration_id,
                acte_depot=acte,
                custom_items=sel,
                rectif_action=self._current_rectif_action(),
            )
            self.generated_xml = xml_str
            self._xml_view.setPlainText(xml_str)
            self._update_summary()
            if warnings:
                self._warn_view.setPlainText("\n".join(f"• {w}" for w in warnings))
                self._tabs.setTabText(2, f"⚠️ Avertissements ({len(warnings)})")
            else:
                self._warn_view.setPlainText("✅ Tous les contrôles TEJ Loyers sont validés.")
                self._tabs.setTabText(2, "✅ Contrôles (0)")
        except Exception as e:
            self._xml_view.setPlainText(f"Erreur génération XML TEJ Loyers :\n{e}")

    def _do_export(self) -> None:
        sel = [x for x in self.loyers_data if x.get("selected")]
        if not sel or not self.generated_xml:
            styled_warning(self, "Attention", "Aucun loyer sélectionné à exporter.")
            return
        acte = 1 if self._rb_rectif.isChecked() else 0
        default_name = f"DeclarationRS_TEJ_LOYERS-{acte}.xml"
        from models import DeclarationMensuelle, TejSubmissionLog
        session = self.db_manager.get_session() if self.db_manager is not None else None
        if session:
            try:
                decl = session.query(DeclarationMensuelle).filter_by(id=self.declaration_id).first()
                if decl:
                    mf_c, _ = parse_matricule_fiscal(decl.societe.identifiant_fiscal if decl.societe else "")
                    default_name = f"{mf_c or '0000000X'}-{decl.annee}-{decl.mois}-{acte}-LOYERS.xml"
            finally:
                session.close()
        fp, _ = QFileDialog.getSaveFileName(self, "Enregistrer le fichier XML TEJ Loyers", default_name, "Fichiers XML (*.xml)")
        if not fp:
            return
        ok, msg, _warns = self.exporter.export_to_file(
            self.declaration_id, fp, acte_depot=acte, custom_items=sel, rectif_action=self._current_rectif_action()
        )
        if not ok:
            styled_critical(self, "Erreur", f"Impossible d'enregistrer le XML :\n{msg}")
            return
        # Journaliser dans tej_submission_log (statut='Généré')
        try:
            s_log = self.db_manager.get_session() if self.db_manager is not None else None
            if s_log:
                try:
                    decl = s_log.query(DeclarationMensuelle).filter_by(id=self.declaration_id).first()
                    tot_rs_l = round(sum(float(x.get("montant_rs", 0.0)) for x in sel), 3)
                    pending_l = (
                        s_log.query(TejSubmissionLog)
                        .filter(
                            TejSubmissionLog.declaration_id == self.declaration_id,
                            TejSubmissionLog.acte_depot == acte,
                            TejSubmissionLog.notes == "Export TEJ Loyers",
                            TejSubmissionLog.statut.notin_(["Déposé sur TEJ", "Confirmé"]),
                        )
                        .order_by(TejSubmissionLog.date_soumission.desc(), TejSubmissionLog.id.desc())
                        .all()
                    )
                    if pending_l:
                        lg_l = pending_l[0]
                        lg_l.date_soumission = datetime.now()
                        lg_l.filepath = fp
                        lg_l.filename = os.path.basename(fp)
                        lg_l.statut = "Généré"
                        lg_l.nb_certificats = len(sel)
                        lg_l.total_rs = tot_rs_l
                        lg_l.xml_content = self.generated_xml
                        for dup_l in pending_l[1:]:
                            s_log.delete(dup_l)
                    else:
                        s_log.add(TejSubmissionLog(
                            declaration_id=self.declaration_id,
                            societe_id=decl.societe_id if decl else None,
                            acte_depot=acte,
                            annee=decl.annee if decl else None,
                            mois=decl.mois if decl else None,
                            date_soumission=datetime.now(),
                            filepath=fp,
                            filename=os.path.basename(fp),
                            statut="Généré",
                            nb_certificats=len(sel),
                            total_rs=tot_rs_l,
                            notes="Export TEJ Loyers",
                            xml_content=self.generated_xml,
                        ))
                    s_log.commit()
                finally:
                    s_log.close()
        except Exception as e:
            logger.warning(f"TejLoyersExportDialog log: {e}")
        styled_info(self, "Export TEJ Loyers réussi ✅", f"Fichier XML enregistré :\n{fp}")
        self.accept()
