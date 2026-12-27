# -*- coding: utf-8 -*-
# import_tej_qt.py
"""
Module d'importation des certificats de retenue à la source depuis la plateforme TEJ.
=====================================================================================
Permet :
  - La lecture des exports Excel (.xlsx, .xls) et CSV de la plateforme TEJ
    (ex: "Liste des certificats émis.xlsx")
  - La détection automatique et la répartition dans les cases DGI respectives :
      * Code 29 : Achats >= 1000 DT TTC auprès des sociétés à 15% (taux 1.0%)
      * Code 32 : Achats >= 1000 DT TTC auprès des autres entreprises (taux 1.5%)
      * Code 30 : Achats >= 1000 DT TTC auprès des sociétés à 10% (taux 0.5%)
      * Code 9  : Honoraires payés aux personnes morales / PP régime réel (taux 3.0%)
      * Code 8  : Honoraires PP non soumises (taux 10.0%)
      * Code 10 : Rémunérations artistes (taux 5.0%)
      * Code 14 : Capitaux mobiliers (taux 20.0%)
      * Code 24 : Travail occasionnel (taux 15.0%)
      * Code 33 : Retenue TVA (taux 25.0%)
      * Autres codes paramétrables
  - Le dialogue de prévisualisation interactif permettant à l'utilisateur de :
      * Filtrer selon le mois et l'année de la déclaration
      * Vérifier et ajuster manuellement la case/code attribué à chaque certificat
      * Choisir entre remplacement ou fusion avec les retenues existantes
      * Mettre à jour automatiquement les lignes de retenue et leurs détails bénéficiaires
"""

from __future__ import annotations

import logging
import os
import re
import unicodedata
from datetime import datetime, date
from typing import Dict, List, Optional, Tuple, Any

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog,
    QFrame, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
    QProgressBar, QPushButton, QRadioButton, QScrollArea, QSplitter,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget
)

from constants import CODES_RETENUES, TAUX_RETENUES, MOIS_NOMS
from msgbox_qt import styled_critical, styled_info, styled_warning
from theme_qt import COLORS

logger = logging.getLogger(__name__)


def normalize_header(s: Any) -> str:
    """Normalise un en-tête de colonne en retirant accents, espaces et caractères spéciaux."""
    if s is None:
        return ""
    nfkd = unicodedata.normalize('NFKD', str(s))
    no_accent = "".join(c for c in nfkd if not unicodedata.combining(c))
    return re.sub(r'[^a-zA-Z0-9]', '', no_accent).lower()


def _resolve_tej_ttc_and_tva(ht: float, tva: float, rs: float, ttc_direct: float) -> Tuple[float, float]:
    """Calcule `(tva_corrigee, ttc_corrige)` à partir des colonnes TEJ.

    Garde-fou contre un bug connu de certains exports Excel/CSV TEJ où une TVA < 1 DT
    (ex. `0.457 DT`) est exportée en millimes (`457`) alors que HT et RS sont en dinars :
    si `rs / ttc_brut` s'écarte de tous les taux légaux mais que `rs / (ht + tva/1000)`
    correspond exactement à un taux légal (ex. 1.0%), on normalise `tva = tva / 1000`.
    """
    raw_ttc = ttc_direct if ttc_direct > 0 else ((ht + tva) if (ht + tva) > 0 else ht)
    if ht > 0 and tva > 0 and rs > 0 and raw_ttc > 0:
        std_rates = (0.005, 0.010, 0.015, 0.030, 0.050, 0.100, 0.150, 0.200, 0.250)
        alt_tva = round(tva / 1000.0, 3)
        alt_ttc = round(ht + alt_tva, 3)
        raw_err = min(abs((rs / raw_ttc) - r) for r in std_rates)
        alt_err = min(abs((rs / alt_ttc) - r) for r in std_rates)
        if raw_err > 0.0008 and alt_err <= 0.0003:
            return alt_tva, alt_ttc
    return tva, round(raw_ttc, 3)


def parse_clean_float(val: Any) -> float:
    """Nettoie et convertit une valeur en float (gère espaces insécables, virgules, etc.)."""
    if val is None:
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).replace('\xa0', '').replace(' ', '').replace(',', '.').strip()
    try:
        return float(s)
    except (ValueError, TypeError):
        return 0.0


def parse_date_value(val: Any) -> Tuple[Optional[int], Optional[int], str]:
    """
    Extrait (mois, annee, date_str) de façon robuste quel que soit le format :
    - datetime.date ou datetime.datetime
    - Chaîne DD/MM/YYYY, DD-MM-YYYY
    - Chaîne ISO YYYY-MM-DD, YYYY/MM/DD
    - Chaîne avec horodatage (ex: 2026-08-31 14:30:00)
    """
    if val is None:
        return None, None, ""

    if isinstance(val, (datetime, date)):
        return val.month, val.year, val.strftime("%d/%m/%Y")

    s = str(val).strip()
    if not s:
        return None, None, ""

    # Tronquer l'heure si présente (ex: "2026-08-31 14:30:00" -> "2026-08-31")
    s = re.split(r'[\sT]', s)[0].strip()
    parts = [p for p in re.split(r'[-/.]', s) if p]
    if len(parts) >= 3:
        try:
            p0, p1, p2 = int(parts[0]), int(parts[1]), int(parts[2])
            # Cas 1: Format ISO YYYY-MM-DD
            if p0 > 1000 and 1 <= p1 <= 12 and 1 <= p2 <= 31:
                return p1, p0, f"{p2:02d}/{p1:02d}/{p0:04d}"
            # Cas 2: Format standard DD-MM-YYYY
            elif p2 > 1000 and 1 <= p1 <= 12 and 1 <= p0 <= 31:
                return p1, p2, f"{p0:02d}/{p1:02d}/{p2:04d}"
            # Cas 3: Année sur 2 chiffres (ex: 26 -> 2026)
            elif p2 < 100 and 1 <= p1 <= 12 and 1 <= p0 <= 31:
                annee_full = 2000 + p2 if p2 < 50 else 1900 + p2
                return p1, annee_full, f"{p0:02d}/{p1:02d}/{annee_full:04d}"
        except (ValueError, TypeError):
            pass

    return None, None, ""


DATE_CREATION_KEYS = [
    'datedecreation', 'datecreation',
    'datedecreationducertificat', 'datecreationcertificat', 'datecreationducertificat',
    'dateducertificat', 'datecertificat',
    'datedegeneration', 'dategeneration',
    'datedevalidation', 'datevalidation',
    'datedemission', 'dateemission',
    'date'
]
DATE_PAIEMENT_KEYS = [
    'datedepaiement', 'datepaiement',
    'datedereglement', 'datereglement'
]


def determine_code_retenue(base: float, montant_rs: float) -> Tuple[int, float, float]:
    """
    Détermine automatiquement le code de retenue DGI le plus probable en fonction
    de la base (TTC) et du montant de la retenue à la source.

    Retourne:
        (code_dgi, taux_theorique, base_corrigee)
    """
    if base <= 0 and montant_rs <= 0:
        return (32, 0.015, 0.0)

    # Détection anomalie : base manquante (<= 0) avec RS positive, ou base inférieure à la retenue (ratio > 50%)
    if base <= 0 or (base > 0 and (montant_rs / base) > 0.5):
        for std_r in [0.015, 0.010, 0.005, 0.030, 0.050, 0.100, 0.150, 0.200]:
            candidate_base = montant_rs / std_r
            if candidate_base >= 50.0:
                base = candidate_base
                break

    ratio = (montant_rs / base) if base > 0 else 0.0

    # Correspondance avec tolérance pour les arrondis de facturation
    if abs(ratio - 0.005) <= 0.0025:
        return (30, 0.005, base)  # Code 30 : Achats IS 10%
    elif abs(ratio - 0.010) <= 0.0025:
        return (29, 0.010, base)  # Code 29 : Achats IS 15%
    elif abs(ratio - 0.015) <= 0.0035:
        return (32, 0.015, base)  # Code 32 : Achats Autres entreprises
    elif abs(ratio - 0.030) <= 0.005:
        return (9, 0.030, base)   # Code 9 : Honoraires PM / PP réel
    elif abs(ratio - 0.050) <= 0.008:
        return (10, 0.050, base)  # Code 10 : Artistes / Créateurs
    elif abs(ratio - 0.100) <= 0.015:
        return (8, 0.100, base)   # Code 8 : Honoraires PP non réelles
    elif abs(ratio - 0.150) <= 0.015:
        return (24, 0.150, base)  # Code 24 : Travail occasionnel
    elif abs(ratio - 0.200) <= 0.020:
        return (14, 0.200, base)  # Code 14 : Capitaux mobiliers
    elif abs(ratio - 0.250) <= 0.030:
        return (33, 0.250, base)  # Code 33 : Retenue TVA
    else:
        # Taux spécifique non standard : défaut Code 32 avec taux calculé
        return (32, round(ratio, 4), base)


def read_tej_certificates(filepath: str) -> List[Dict[str, Any]]:
    """
    Lit un fichier d'export de la plateforme TEJ (Excel ou CSV)
    et extrait la liste des certificats normalisés.
    """
    ext = os.path.splitext(filepath)[1].lower()
    certificates: List[Dict[str, Any]] = []

    if ext in ('.xlsx', '.xls'):
        import openpyxl  # type: ignore[import-untyped]
        wb = openpyxl.load_workbook(filepath, data_only=True)
        try:
            # Prendre la première feuille ou celle contenant 'certificate' / 'certificat'
            ws = wb.active
            for name in wb.sheetnames:
                if 'certif' in name.lower():
                    ws = wb[name]
                    break

            if ws is None:
                return certificates

            rows = list(ws.iter_rows(values_only=True))
            if not rows or len(rows) < 2:
                return certificates

            # Analyse des en-têtes (ligne 0)
            headers: Dict[str, int] = {}
            for col_idx, val in enumerate(rows[0]):
                if val:
                    headers[normalize_header(val)] = col_idx

            for row_idx, row_vals in enumerate(rows[1:], start=2):
                def get_val(*keys):
                    for k in keys:
                        norm_k = normalize_header(k)
                        if norm_k in headers:
                            col = headers[norm_k]
                            if col < len(row_vals):
                                val = row_vals[col]
                                # Éviter le suffixe .0 produit sur les entiers lus en float
                                if isinstance(val, float) and val.is_integer():
                                    val = int(val)
                                return val
                    return None

                date_c_val = get_val(*DATE_CREATION_KEYS)
                date_p_val = get_val(*DATE_PAIEMENT_KEYS)

                mois_c, annee_c, date_c_str = parse_date_value(date_c_val) if date_c_val else (None, None, "")
                mois_p, annee_p, date_p_str = parse_date_value(date_p_val) if date_p_val else (None, None, "")

                mois = mois_c if mois_c is not None else mois_p
                annee = annee_c if annee_c is not None else annee_p
                date_str = date_c_str or date_p_str

                if mois is None or annee is None:
                    continue

                ht = parse_clean_float(get_val('totalmontantht', 'montantht', 'ht'))
                rs = parse_clean_float(get_val('totalmontantrs', 'montantrs', 'rs', 'montantdelaretenue', 'montantretenue'))
                tva = parse_clean_float(get_val('totalmontanttva', 'montanttva', 'tva'))
                ttc_direct = parse_clean_float(get_val('totalmontantttc', 'montantttc', 'ttc', 'montantbrut', 'totalbrut'))

                tva, ttc = _resolve_tej_ttc_and_tva(ht, tva, rs, ttc_direct)

                benef_nom = str(get_val(
                    'raisonsocialdubeneficiaire', 'raisonsocialedubeneficiaire',
                    'raisonsocialdubnficiaire', 'raisonsocialebnficiaire',
                    'beneficiaire', 'nom') or '').strip()
                benef_id = str(get_val(
                    'identifiantdubeneficiaire', 'identifiantdubnficiaire',
                    'identifiantbnficiaire', 'matricule', 'cin') or '').strip()
                type_id = str(get_val(
                    'typedidentifiantdubeneficiaire', 'typedidentifiantdubnficiaire',
                    'typeidentifiant', 'typeid') or '').strip()
                num_cert = str(get_val(
                    'numerochezledeclarant', 'numrochezledclarant',
                    'numerodeclarant', 'numero', 'ref') or '').strip()
                ref_cert = str(get_val(
                    'referencedecertificat', 'rfrencedecertificat',
                    'referencecertificat', 'uuid') or '').strip()
                declarant = str(get_val(
                    'declarant', 'dclarant', 'matriculedeclarant') or '').strip()

                # Statut du certificat : 'Actif', 'Annulé', 'Rectifié'
                statut_raw = str(get_val(
                    'etatducertificat', 'etatcertificat', 'etat',
                    'statutducertificat', 'statut', 'status') or '').strip()
                statut_norm = statut_raw.lower()
                if 'annul' in statut_norm:
                    statut_tej = 'Annulé'
                elif 'rectif' in statut_norm:
                    statut_tej = 'Rectifié'
                else:
                    statut_tej = 'Actif'

                # Note: les certificats Annulé sont conservés dans la liste brute
                # afin de pouvoir être supprimés de la base de données via cancelled_certificates.
                # Ils sont automatiquement exclus de l'affichage et de l'import par _filter_period.

                code_att, taux_att, base_corr = determine_code_retenue(ttc, rs)

                certificates.append({
                    'row_index': row_idx,
                    'declarant': declarant,
                    'num_cert': num_cert,
                    'ref_cert': ref_cert,
                    'statut_tej': statut_tej,
                    'date_str': date_str,
                    'date_creation_str': date_c_str,
                    'date_paiement_str': date_p_str,
                    'mois': mois,
                    'annee': annee,
                    'mois_creation': mois_c,
                    'annee_creation': annee_c,
                    'mois_paiement': mois_p,
                    'annee_paiement': annee_p,
                    'benef_nom': benef_nom,
                    'benef_id': benef_id,
                    'type_id': type_id,
                    'base_ht': ht,
                    'base_tva': tva,
                    'base_ttc': base_corr,
                    'montant_rs': rs,
                    'taux_calcule': (rs / base_corr) if base_corr > 0 else 0.0,
                    'taux_attribue': taux_att,
                    'code_attribue': code_att,
                })
        finally:
            wb.close()

    elif ext == '.csv':
        import csv
        import io

        # Détection robuste de l'encodage (UTF-8 avec repli CP1252 pour les exports Excel sous Windows)
        with open(filepath, 'rb') as fb:
            raw_bytes = fb.read()
        try:
            content_str = raw_bytes.decode('utf-8')
        except UnicodeDecodeError:
            content_str = raw_bytes.decode('cp1252', errors='replace')

        f = io.StringIO(content_str)
        sample = content_str[:4096]
        delim = ';' if ';' in sample else ','
        reader = csv.DictReader(f, delimiter=delim)

        # Pré-indexation des en-têtes pour accès O(1)
        headers_map = {normalize_header(fn): fn for fn in (reader.fieldnames or []) if fn}

        for row_idx, row in enumerate(reader, start=2):
            def get_c(*keys):
                for k in keys:
                    norm_k = normalize_header(k)
                    if norm_k in headers_map:
                        return (row.get(headers_map[norm_k]) or "").strip()
                return ""

            date_c_val = get_c(*DATE_CREATION_KEYS)
            date_p_val = get_c(*DATE_PAIEMENT_KEYS)

            # Extraction des deux dates (Création / Saisie TEJ et Paiement / Règlement)
            mois_c, annee_c, date_c_str = parse_date_value(date_c_val) if date_c_val and str(date_c_val).strip() else (None, None, "")
            mois_p, annee_p, date_p_str = parse_date_value(date_p_val) if date_p_val and str(date_p_val).strip() else (None, None, "")

            # Période par défaut : date de création, avec repli sur date de paiement
            mois = mois_c if mois_c is not None else mois_p
            annee = annee_c if annee_c is not None else annee_p
            date_str = date_c_str or date_p_str
            date_paiement_str = date_p_str

            # Ignorer uniquement si aucune date valide n'a pu être extraite
            if mois is None or annee is None:
                continue

            ht = parse_clean_float(get_c('totalmontantht', 'montantht', 'ht'))
            rs = parse_clean_float(get_c('totalmontantrs', 'montantrs', 'rs', 'montantdelaretenue', 'montantretenue'))
            tva = parse_clean_float(get_c('totalmontanttva', 'montanttva', 'tva'))
            ttc_direct = parse_clean_float(get_c('totalmontantttc', 'montantttc', 'ttc', 'montantbrut', 'totalbrut'))

            tva, ttc = _resolve_tej_ttc_and_tva(ht, tva, rs, ttc_direct)

            benef_nom = get_c('raisonsocialdubeneficiaire', 'raisonsocialedubeneficiaire',
                'raisonsocialdubnficiaire', 'beneficiaire', 'nom')
            benef_id = get_c('identifiantdubeneficiaire', 'identifiantdubnficiaire',
                'matricule', 'cin')
            type_id = get_c('typedidentifiantdubeneficiaire', 'typedidentifiantdubnficiaire',
                'typeidentifiant')
            num_cert = get_c('numerochezledeclarant', 'numrochezledclarant', 'numero')
            ref_cert_csv = get_c('referencedecertificat', 'rfrencedecertificat',
                'referencecertificat', 'uuid')

            # Statut du certificat
            statut_raw_csv = get_c(
                'etatducertificat', 'etatcertificat', 'etat',
                'statutducertificat', 'statut', 'status').strip()
            statut_norm_csv = statut_raw_csv.lower()
            if 'annul' in statut_norm_csv:
                statut_tej_csv = 'Annulé'
            elif 'rectif' in statut_norm_csv:
                statut_tej_csv = 'Rectifié'
            else:
                statut_tej_csv = 'Actif'

            # Note: les certificats Annulé sont conservés dans la liste brute
            # afin de pouvoir être supprimés de la base de données via cancelled_certificates.
            # Ils sont automatiquement exclus de l'affichage et de l'import par _filter_period.

            code_att, taux_att, base_corr = determine_code_retenue(ttc, rs)

            certificates.append({
                'row_index': row_idx,
                'declarant': get_c('declarant', 'dclarant', 'matriculedeclarant'),
                'num_cert': num_cert,
                'ref_cert': ref_cert_csv or "",
                'statut_tej': statut_tej_csv,
                'date_str': date_str,
                'date_creation_str': date_c_str,
                'date_paiement_str': date_paiement_str,
                'mois': mois,
                'annee': annee,
                'mois_creation': mois_c,
                'annee_creation': annee_c,
                'mois_paiement': mois_p,
                'annee_paiement': annee_p,
                'benef_nom': benef_nom,
                'benef_id': benef_id,
                'type_id': type_id,
                'base_ht': ht,
                'base_tva': tva,
                'base_ttc': base_corr,
                'montant_rs': rs,
                'taux_calcule': (rs / base_corr) if base_corr > 0 else 0.0,
                'taux_attribue': taux_att,
                'code_attribue': code_att,
            })

    elif ext == '.xml':
        certificates.extend(_read_tej_xml_certificates(filepath))

    return certificates


def _read_tej_xml_certificates(filepath: str) -> List[Dict[str, Any]]:
    """Lit un fichier XML officiel TEJ (<DeclarationsRS>) et extrait les certificats normalisés."""
    with open(filepath, "r", encoding="utf-8", errors="replace") as f_xml:
        return read_tej_xml_string(f_xml.read())


def read_tej_xml_string(xml_str: str) -> List[Dict[str, Any]]:
    """Parse une chaîne XML officielle TEJ (<DeclarationsRS>) et extrait les certificats normalisés."""
    import xml.etree.ElementTree as ET

    certs: List[Dict[str, Any]] = []
    if not xml_str or not xml_str.strip():
        return certs
    root = ET.fromstring(xml_str.lstrip("\ufeff").encode("utf-8"))
    # Supprimer d'éventuels espaces de noms XML (xmlns="...") pour compatibilité portail TEJ
    for elem in root.iter():
        if isinstance(elem.tag, str) and "}" in elem.tag:
            elem.tag = elem.tag.split("}", 1)[1]
    declarant = (root.findtext("./Declarant/Identifiant") or "").strip()
    annee_txt = (root.findtext("./ReferenceDeclaration/AnneeDepot") or "").strip()
    mois_txt = (root.findtext("./ReferenceDeclaration/MoisDepot") or "").strip()
    has_depot_annee = annee_txt.isdigit()
    has_depot_mois = mois_txt.isdigit()
    def_annee = int(annee_txt) if has_depot_annee else datetime.now().year
    def_mois = int(mois_txt) if has_depot_mois else datetime.now().month

    op_to_dgi = {
        "RS1_000001": 11,
        "RS1_000002": 4,
        "RS2_000001": 8,
        "RS2_000002": 9,
        "RS2_000003": 10,
        "RS2_000004": 10,
        "RS3_000001": 14,
        "RS3_000002": 25,
        "RS4_000001": 41,
        "RS5_000001": 18,
        "RS6_000001": 26,
        "RS6_000002": 26,
        "RS7_000001": 32,
        "RS7_000002": 29,
        "RS7_000003": 30,
        "RS8_000001": 20,
        "RS9_000001": 35,
        "RS10_000004": 24,
        "RS11_000001": 48,
    }

    row_idx = 0
    for tag_name, statut_tej in (
        ("AjouterCertificats", "Actif"),
        ("ModifierCertificats", "Rectifié"),
        ("SupprimerCertificats", "Annulé"),
    ):
        container = root.find(f"./{tag_name}")
        if container is None:
            continue
        for c_el in container.findall("./Certificat"):
            row_idx += 1
            mf_el = c_el.find("./Beneficiaire/IdTaxpayer/MatriculeFiscal")
            cin_el = c_el.find("./Beneficiaire/IdTaxpayer/CIN")
            if mf_el is not None:
                benef_id = (mf_el.findtext("./Identifiant") or "").strip()
                type_id = (mf_el.findtext("./CategorieContribuable") or "PM").strip()
            elif cin_el is not None:
                benef_id = (cin_el.findtext("./Identifiant") or "").strip()
                type_id = "CIN"
            else:
                benef_id = ""
                type_id = ""
            benef_nom = (c_el.findtext("./Beneficiaire/NometprenonOuRaisonsociale") or "").strip()
            date_pay_raw = (c_el.findtext("./DatePayement") or "").strip()
            mois_p, annee_p, date_p_str = parse_date_value(date_pay_raw) if date_pay_raw else (None, None, "")
            ref_decl = (c_el.findtext("./Ref_certif_chez_declarant") or "").strip()

            ht_mm = int(float((c_el.findtext("./TotalPayement/TotalMontantHT") or "0").strip() or 0))
            tva_mm = int(float((c_el.findtext("./TotalPayement/TotalMontantTVA") or "0").strip() or 0))
            ttc_mm = int(float((c_el.findtext("./TotalPayement/TotalMontantTTC") or "0").strip() or 0))
            rs_mm = int(float((c_el.findtext("./TotalPayement/TotalMontantRS") or "0").strip() or 0))

            ht = round(ht_mm / 1000.0, 3)
            tva = round(tva_mm / 1000.0, 3)
            ttc = round((ttc_mm if ttc_mm > 0 else (ht_mm + tva_mm)) / 1000.0, 3)
            rs = round(rs_mm / 1000.0, 3)

            first_op = c_el.find("./ListeOperations/Operation")
            id_op = (first_op.attrib.get("IdTypeOperation") or "") if first_op is not None else ""
            has_rstva25 = any(
                (ta.attrib.get("Code") or "").upper() == "RSTVA25"
                for ta in c_el.findall("./ListeOperations/Operation/TaxeAdditionnelle")
            )
            if has_rstva25 and tva > 0:
                code_att, taux_att, base_corr = (33, 0.250, tva)
            else:
                code_att, taux_att, base_corr = determine_code_retenue(ttc, rs)
                taux_ratio = (rs / base_corr) if base_corr > 0 else 0.0
                if id_op in op_to_dgi:
                    mapped_code = op_to_dgi[id_op]
                    # Garde-fou : si le XML porte un IdTypeOperation loyer (10%/5%) alors que le taux réel est <= 3% (ex. 1% achats),
                    # conserver le code déduit du taux (29/30/32/9) plutôt que de classer en loyer 10%.
                    if not (mapped_code in (4, 5, 11) and 0.0 < taux_ratio <= 0.03):
                        code_att = mapped_code
                        if code_att == 4 and type_id in ("PM", "1"):
                            code_att = 5

            # Dans un XML TEJ (<DeclarationsRS>), AnneeDepot/MoisDepot fait foi pour la période de déclaration,
            # même si DatePayement d'une facture antérieure appartient à un mois précédent.
            cert_mois = def_mois if has_depot_mois else (mois_p if mois_p is not None else def_mois)
            cert_annee = def_annee if has_depot_annee else (annee_p if annee_p is not None else def_annee)

            certs.append({
                'row_index': row_idx,
                'declarant': declarant,
                'num_cert': ref_decl,
                'ref_cert': ref_decl,
                'statut_tej': statut_tej,
                'date_str': date_p_str or f"28/{cert_mois:02d}/{cert_annee}",
                'date_creation_str': date_p_str or f"28/{cert_mois:02d}/{cert_annee}",
                'date_paiement_str': date_p_str or f"28/{cert_mois:02d}/{cert_annee}",
                'mois': cert_mois,
                'annee': cert_annee,
                'mois_creation': cert_mois,
                'annee_creation': cert_annee,
                'mois_paiement': mois_p,
                'annee_paiement': annee_p,
                'benef_nom': benef_nom,
                'benef_id': benef_id,
                'type_id': type_id,
                'base_ht': ht,
                'base_tva': tva,
                'base_ttc': base_corr,
                'montant_rs': rs,
                'taux_calcule': (rs / base_corr) if base_corr > 0 else 0.0,
                'taux_attribue': taux_att,
                'code_attribue': code_att,
            })

    return certs


class TejImportPreviewDialog(QDialog):
    """
    Dialogue de prévisualisation et confirmation de l'importation TEJ.
    Affiche la répartition par case de retenue (code) et la liste détaillée des bénéficiaires.
    """

    def __init__(self, parent: Optional[QWidget], certificates: List[Dict[str, Any]],
                 default_mois: int, default_annee: int, societe_nom: str = ""):
        super().__init__(parent)
        self.setWindowTitle("📥 Prévisualisation de l'importation TEJ — Retenues à la source")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowMinMaxButtonsHint)
        self.resize(1160, 700)
        self.setModal(True)

        self.all_certificates = certificates
        self.filtered_certificates: List[Dict[str, Any]] = []
        self.default_mois = default_mois
        self.default_annee = default_annee
        self.societe_nom = societe_nom

        self._build_ui()
        self._filter_period()

    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(12, 12, 12, 12)
        vl.setSpacing(10)

        # ── En-tête informatif ────────────────────────────────────────────
        header_frame = QFrame()
        header_frame.setObjectName("tej_preview_header")
        header_frame.setStyleSheet("""
            QFrame#tej_preview_header {
                background: #2c3e50;
                border-radius: 6px;
                padding: 8px;
            }
            QFrame#tej_preview_header QLabel {
                background: transparent;
                color: #FFFFFF;
            }
            QFrame#tej_preview_header QComboBox {
                background: #FFFFFF;
                color: #0F172A;
                border: 1px solid #94A3B8;
                border-radius: 5px;
                padding: 4px 10px;
                font-weight: 600;
                min-height: 24px;
            }
            QFrame#tej_preview_header QComboBox:disabled {
                background: #CBD5E1;
                color: #475569;
            }
            QFrame#tej_preview_header QComboBox QAbstractItemView {
                background: #FFFFFF;
                color: #0F172A;
                selection-background-color: #2563EB;
                selection-color: #FFFFFF;
            }
            QFrame#tej_preview_header QCheckBox {
                background: transparent;
                color: #FFFFFF;
                font-weight: bold;
                spacing: 6px;
            }
            QFrame#tej_preview_header QCheckBox::indicator {
                width: 16px;
                height: 16px;
                border-radius: 3px;
                border: 2px solid #E2E8F0;
                background: #FFFFFF;
            }
            QFrame#tej_preview_header QCheckBox::indicator:checked {
                background: #2563EB;
                border-color: #93C5FD;
            }
        """)
        hl = QHBoxLayout(header_frame)
        hl.setContentsMargins(8, 6, 8, 6)
        hl.setSpacing(8)
        
        info_txt = (
            f"<b style='color:#fff; font-size:12pt;'>Exportation TEJ : {len(self.all_certificates)} certificats trouvés</b><br/>"
            f"<span style='color:#ecf0f1;'>Société : {self.societe_nom} — Période sélectionnée ci-dessous</span>"
        )
        lbl_info = QLabel(info_txt)
        lbl_info.setTextFormat(Qt.TextFormat.RichText)
        hl.addWidget(lbl_info)
        hl.addStretch()

        # Sélecteur du critère de date (Création vs Paiement)
        hl.addWidget(QLabel("<b style='color:#fff;'>Date :</b>"))
        self._combo_date_type = QComboBox()
        self._combo_date_type.wheelEvent = lambda event: event.ignore()
        self._combo_date_type.addItem("📅 Date création (saisie TEJ)", userData="creation")
        self._combo_date_type.addItem("💳 Date paiement (règlement)", userData="paiement")
        self._combo_date_type.setToolTip(
            "Choisissez sur quelle date filtrer les certificats :\n"
            "- Date de création : correspond à la période de soumission du certificat TEJ.\n"
            "- Date de paiement : correspond à la date effective du règlement / facture."
        )
        self._combo_date_type.currentIndexChanged.connect(self._filter_period)
        hl.addWidget(self._combo_date_type)

        # Sélecteur de période
        hl.addWidget(QLabel("<b style='color:#fff;'>Mois :</b>"))
        self._combo_mois = QComboBox()
        self._combo_mois.wheelEvent = lambda event: event.ignore()
        for m in range(1, 13):
            self._combo_mois.addItem(f"{m:02d} — {MOIS_NOMS.get(m, '')}", userData=m)
        self._combo_mois.setCurrentIndex(max(0, self.default_mois - 1))
        self._combo_mois.currentIndexChanged.connect(self._filter_period)
        hl.addWidget(self._combo_mois)

        hl.addWidget(QLabel("<b style='color:#fff;'>Année :</b>"))
        self._combo_annee = QComboBox()
        self._combo_annee.wheelEvent = lambda event: event.ignore()
        # Utiliser les années de création et paiement pour peupler la liste
        found_years: set[int] = {self.default_annee}
        for c in self.all_certificates:
            y = c.get('annee_creation') or c.get('annee_paiement') or c.get('annee')
            if y is not None:
                try:
                    found_years.add(int(y))
                except (ValueError, TypeError):
                    pass
        years: list[int] = sorted(found_years)
        for y in years:
            self._combo_annee.addItem(str(y), userData=y)
        idx_y = self._combo_annee.findData(self.default_annee)
        if idx_y >= 0:
            self._combo_annee.setCurrentIndex(idx_y)
        self._combo_annee.currentIndexChanged.connect(self._filter_period)
        hl.addWidget(self._combo_annee)

        self._chk_all_periods = QCheckBox("Tous les mois du fichier")
        self._chk_all_periods.toggled.connect(self._filter_period)
        hl.addWidget(self._chk_all_periods)

        vl.addWidget(header_frame)

        # ── Splitter : Synthèse par case / Détail ─────────────────────────
        splitter = QSplitter(Qt.Orientation.Vertical)
        vl.addWidget(splitter, stretch=1)

        # 1. Tableau synthèse par code / case
        box_summary = QGroupBox("1. Répartition automatique dans les cases de retenue DGI")
        box_summary.setStyleSheet("QGroupBox { font-weight:bold; }")
        bs_vl = QVBoxLayout(box_summary)
        bs_vl.setContentsMargins(6, 6, 6, 6)

        self._table_summary = QTableWidget(0, 5)
        self._table_summary.setHorizontalHeaderLabels([
            "Case / Code", "Intitulé officiel", "Nombre certifs", "Total Assiette (D)", "Total Retenue (D)"
        ])
        self._table_summary.horizontalHeader().setStretchLastSection(False)
        self._table_summary.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._table_summary.setColumnWidth(0, 95)
        self._table_summary.setColumnWidth(2, 125)
        self._table_summary.setColumnWidth(3, 150)
        self._table_summary.setColumnWidth(4, 150)
        self._table_summary.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table_summary.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table_summary.verticalHeader().setVisible(False)
        self._table_summary.setAlternatingRowColors(True)
        bs_vl.addWidget(self._table_summary)
        splitter.addWidget(box_summary)

        # 2. Tableau détaillé des certificats
        box_detail = QGroupBox("2. Détail des certificats à importer (possibilité de modifier la case)")
        box_detail.setStyleSheet("QGroupBox { font-weight:bold; }")
        bd_vl = QVBoxLayout(box_detail)
        bd_vl.setContentsMargins(6, 6, 6, 6)

        self._table_detail = QTableWidget(0, 8)
        self._table_detail.setHorizontalHeaderLabels([
            "N° Certif", "Date création", "Bénéficiaire", "Identifiant / CIN", "Base TTC (D)", "Retenue (D)", "Taux calc.", "Case attribuée"
        ])
        self._table_detail.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self._table_detail.setColumnWidth(0, 105)
        self._table_detail.setColumnWidth(1, 105)
        self._table_detail.setColumnWidth(3, 140)
        self._table_detail.setColumnWidth(4, 115)
        self._table_detail.setColumnWidth(5, 105)
        self._table_detail.setColumnWidth(6, 85)
        self._table_detail.setColumnWidth(7, 230)
        self._table_detail.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table_detail.verticalHeader().setVisible(False)
        self._table_detail.setAlternatingRowColors(True)
        bd_vl.addWidget(self._table_detail)
        splitter.addWidget(box_detail)
        splitter.setSizes([200, 380])

        # ── Options d'enregistrement et boutons ───────────────────────────
        bot_bar = QHBoxLayout()
        self._rad_merge = QRadioButton("Fusionner avec les retenues existantes (ajoute la Réf. certificat si déjà existante)")
        self._rad_merge.setChecked(True)
        self._rad_replace = QRadioButton("Remplacer les retenues existantes de cette déclaration")
        bot_bar.addWidget(self._rad_merge)
        bot_bar.addWidget(self._rad_replace)
        bot_bar.addStretch()

        self._lbl_total_retenue = QLabel("Total Retenues : 0.000 D")
        self._lbl_total_retenue.setStyleSheet("font-size:12pt; font-weight:bold; color:#198754; margin-right:15px;")
        bot_bar.addWidget(self._lbl_total_retenue)

        btn_ok = QPushButton("✅ Valider et Importer dans les cases")
        btn_ok.setStyleSheet("background:#198754; color:#fff; font-weight:bold; padding:8px 18px; border-radius:4px;")
        btn_ok.clicked.connect(self.accept)

        btn_cancel = QPushButton("Annuler")
        btn_cancel.setStyleSheet("background:#6c757d; color:#fff; padding:8px 16px; border-radius:4px;")
        btn_cancel.clicked.connect(self.reject)

        bot_bar.addWidget(btn_ok)
        bot_bar.addWidget(btn_cancel)
        vl.addLayout(bot_bar)

    def _filter_period(self):
        """Filtre les certificats par mois/année selon le critère sélectionné (création ou paiement)."""
        all_p = self._chk_all_periods.isChecked()
        sel_m = self._combo_mois.currentData() or self.default_mois
        sel_y = self._combo_annee.currentData() or self.default_annee
        date_type = getattr(self, '_combo_date_type', None)
        mode = date_type.currentData() if date_type else "creation"

        if all_p:
            self.filtered_certificates = [c for c in self.all_certificates if c.get('statut_tej') != 'Annulé']
        else:
            if mode == "paiement":
                self.filtered_certificates = [
                    c for c in self.all_certificates
                    if c.get('statut_tej') != 'Annulé'
                    and (c.get('mois_paiement') or c.get('mois')) == sel_m
                    and (c.get('annee_paiement') or c.get('annee')) == sel_y
                ]
            else:
                # Filtrage sur DATE DE CRÉATION (critère fiscal officiel)
                self.filtered_certificates = [
                    c for c in self.all_certificates
                    if c.get('statut_tej') != 'Annulé'
                    and (c.get('mois_creation') or c.get('mois')) == sel_m
                    and (c.get('annee_creation') or c.get('annee')) == sel_y
                ]

        logger.debug(
            "_filter_period: mode=%s mois=%s annee=%s all=%s → %d/%d certificats",
            mode, sel_m, sel_y, all_p,
            len(self.filtered_certificates), len(self.all_certificates)
        )
        self._refresh_tables()

    def _refresh_tables(self):
        """Met à jour le tableau résumé et le tableau détaillé."""
        # 1. Regrouper par code attribué
        grouped: Dict[int, Dict[str, Any]] = {}
        total_rs_general = 0.0

        for c in self.filtered_certificates:
            code = c.get('code_attribue') or 32
            if code not in grouped:
                grouped[code] = {
                    'count': 0,
                    'base': 0.0,
                    'rs': 0.0,
                    'label': CODES_RETENUES.get(code, f"Code {code}")
                }
            grouped[code]['count'] += 1
            grouped[code]['base'] += c.get('base_ttc', 0.0)
            grouped[code]['rs'] += c.get('montant_rs', 0.0)
            total_rs_general += c.get('montant_rs', 0.0)

        # 1. Remplir le tableau synthèse
        ts = self._table_summary
        ts.setUpdatesEnabled(False)
        ts.blockSignals(True)
        try:
            ts.setRowCount(0)
            for code, data in sorted(grouped.items()):
                r = ts.rowCount()
                ts.insertRow(r)

                it_code = QTableWidgetItem(f"Code {code}")
                it_code.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it_code.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))

                it_lbl = QTableWidgetItem(data['label'])
                it_count = QTableWidgetItem(str(data['count']))
                it_count.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

                it_base = QTableWidgetItem(f"{data['base']:,.3f} D")
                it_base.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

                it_rs = QTableWidgetItem(f"{data['rs']:,.3f} D")
                it_rs.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                it_rs.setForeground(QColor("#198754"))
                it_rs.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))

                ts.setItem(r, 0, it_code)
                ts.setItem(r, 1, it_lbl)
                ts.setItem(r, 2, it_count)
                ts.setItem(r, 3, it_base)
                ts.setItem(r, 4, it_rs)
        finally:
            ts.blockSignals(False)
            ts.setUpdatesEnabled(True)

        # 2. Remplir le tableau détail
        td = self._table_detail
        td.setUpdatesEnabled(False)
        td.blockSignals(True)
        try:
            td.setRowCount(0)
            # Pré-calculer la liste des codes pour éviter de reconstruire les chaînes à chaque ligne
            priority_codes = [29, 32, 30, 9, 8, 10, 14, 24, 33]
            other_codes = [cd for cd in sorted(CODES_RETENUES.keys()) if cd not in priority_codes]
            cached_code_items = [
                (cd, f"{cd} — {CODES_RETENUES.get(cd, '')[:35]}" + ("..." if len(CODES_RETENUES.get(cd, '')) > 35 else ""))
                for cd in (priority_codes + other_codes)
            ]

            for idx, c in enumerate(self.filtered_certificates):
                r = td.rowCount()
                td.insertRow(r)

                num_c = (c.get('num_cert') or '').strip()
                is_rectif = c.get('statut_tej') == 'Rectifié'
                display_num = f"🔄 {num_c}" if is_rectif else num_c
                it_num = QTableWidgetItem(display_num)
                if is_rectif:
                    it_num.setForeground(QColor("#0d6efd"))
                    it_num.setToolTip(f"Certificat RECTIFIÉ sur TEJ\nN° chez le déclarant : {num_c}\n(Remplacera l'ancien certificat de ce fournisseur)")
                else:
                    it_num.setToolTip(f"N° chez le déclarant (N° Facture) : {num_c}")
                td.setItem(r, 0, it_num)

                it_date = QTableWidgetItem(c.get('date_str') or '')
                tooltips = []
                if c.get('date_creation_str'):
                    tooltips.append(f"Date création (saisie TEJ) : {c['date_creation_str']}")
                if c.get('date_paiement_str'):
                    tooltips.append(f"Date paiement (règlement) : {c['date_paiement_str']}")
                if tooltips:
                    it_date.setToolTip("\n".join(tooltips))
                td.setItem(r, 1, it_date)
                td.setItem(r, 2, QTableWidgetItem(c.get('benef_nom') or ''))
                td.setItem(r, 3, QTableWidgetItem(c.get('benef_id') or ''))

                it_b = QTableWidgetItem(f"{c.get('base_ttc', 0.0):,.3f}")
                it_b.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                td.setItem(r, 4, it_b)

                it_m = QTableWidgetItem(f"{c.get('montant_rs', 0.0):,.3f}")
                it_m.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                it_m.setForeground(QColor("#198754"))
                td.setItem(r, 5, it_m)

                ratio_pct = (c['taux_calcule'] * 100) if c.get('base_ttc', 0) > 0 else 0.0
                it_t = QTableWidgetItem(f"{ratio_pct:.2f}%")
                it_t.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                td.setItem(r, 6, it_t)

                # ComboBox pour réassigner le code si l'utilisateur souhaite changer de case
                combo_code = QComboBox()
                combo_code.wheelEvent = lambda event: event.ignore()
                for cd, lbl_text in cached_code_items:
                    combo_code.addItem(lbl_text, userData=cd)

                # Sélectionner le code actuel
                idx_cd = combo_code.findData(c.get('code_attribue', 32))
                if idx_cd >= 0:
                    combo_code.setCurrentIndex(idx_cd)

                def make_handler(cert_dict, combo):
                    def handler(_):
                        cert_dict['code_attribue'] = combo.currentData()
                        self._update_summary_only()
                    return handler

                combo_code.currentIndexChanged.connect(make_handler(c, combo_code))
                td.setCellWidget(r, 7, combo_code)
        finally:
            td.blockSignals(False)
            td.setUpdatesEnabled(True)

        self._lbl_total_retenue.setText(f"Total Retenues : {total_rs_general:,.3f} D ({len(self.filtered_certificates)} certifs)")

    def _update_summary_only(self):
        """Recalcule la synthèse sans recréer toute la table détail."""
        grouped: Dict[int, Dict[str, Any]] = {}
        total_rs_general = 0.0
        for c in self.filtered_certificates:
            code = c.get('code_attribue') or 32
            if code not in grouped:
                grouped[code] = {
                    'count': 0, 'base': 0.0, 'rs': 0.0,
                    'label': CODES_RETENUES.get(code, f"Code {code}")
                }
            grouped[code]['count'] += 1
            grouped[code]['base'] += c['base_ttc']
            grouped[code]['rs'] += c['montant_rs']
            total_rs_general += c['montant_rs']

        ts = self._table_summary
        ts.setUpdatesEnabled(False)
        ts.blockSignals(True)
        try:
            ts.setRowCount(0)
            for code, data in sorted(grouped.items()):
                r = ts.rowCount()
                ts.insertRow(r)
                it_code = QTableWidgetItem(f"Code {code}")
                it_code.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it_code.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
                it_lbl = QTableWidgetItem(data['label'])
                it_count = QTableWidgetItem(str(data['count']))
                it_count.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it_base = QTableWidgetItem(f"{data['base']:,.3f} D")
                it_base.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                it_rs = QTableWidgetItem(f"{data['rs']:,.3f} D")
                it_rs.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                it_rs.setForeground(QColor("#198754"))
                it_rs.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
                ts.setItem(r, 0, it_code)
                ts.setItem(r, 1, it_lbl)
                ts.setItem(r, 2, it_count)
                ts.setItem(r, 3, it_base)
                ts.setItem(r, 4, it_rs)
        finally:
            ts.blockSignals(False)
            ts.setUpdatesEnabled(True)

        self._lbl_total_retenue.setText(f"Total Retenues : {total_rs_general:,.3f} D ({len(self.filtered_certificates)} certifs)")

    @property
    def replace_existing(self) -> bool:
        return self._rad_replace.isChecked()

    @property
    def selected_certificates(self) -> List[Dict[str, Any]]:
        """Certificats à importer (Actif + Rectifié, excluant Annulé) de la période filtrée."""
        return [c for c in self.filtered_certificates if c.get('statut_tej') != 'Annulé']

    @property
    def cancelled_certificates(self) -> List[Dict[str, Any]]:
        """Certificats ANNULÉS (tous mois) pour suppression en base."""
        return [c for c in self.all_certificates if c.get('statut_tej') == 'Annulé']


def apply_tej_import_to_db(session, declaration_id: int, societe_id: int,
                           certificates: List[Dict[str, Any]],
                           replace_existing: bool = True,
                           cancelled_certificates: Optional[List[Dict[str, Any]]] = None,
                           mark_as_deposited: bool = True) -> Dict[str, Any]:
    """
    Applique l'importation TEJ dans la base de données.
    Règles :
      - L'import se fait toujours sur la DATE DE CRÉATION du certificat.
      - ANNULÉ sur TEJ  → la RetenueDetail correspondante est supprimée de la déclaration.
      - RECTIFIÉ sur TEJ → l'ancienne RetenueDetail est remplacée par la nouvelle (nouvelle date création).
      - ACTIF           → création normale.
    """
    from models import DeclarationMensuelle, FactureAchat, RetenueSource, RetenueDetail, StatutDeclaration, Tiers, TypeTiers

    _dm_target_chk = session.get(DeclarationMensuelle, declaration_id)
    if _dm_target_chk is not None and _dm_target_chk.statut in (
        StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE
    ):
        raise ValueError(
            f"Import TEJ impossible : la déclaration cible est déjà {_dm_target_chk.statut.value}."
        )

    if not certificates and not cancelled_certificates:
        return {'total_certs': 0, 'codes': {},
                'annules_supprimes': 0,
                'rectifies_remplaces': 0}

    # ── Étape 0 : Isoler les certificats actifs (non Annulés) et consolider les Annulés ──
    active_certs = [c for c in certificates if c.get('statut_tej') != 'Annulé']
    extra_cancelled = [c for c in certificates if c.get('statut_tej') == 'Annulé']
    all_cancelled = list(cancelled_certificates or []) + extra_cancelled

    n_annules_supprimes = 0
    n_rectifies_remplaces = 0

    # ── Étape 1 : Supprimer les RetenueDetail ANNULÉES en base (batch optimisé) ──
    if all_cancelled:
        from sqlalchemy import or_ as _or_a
        from models import DeclarationMensuelle

        refs_canc = [c.get('ref_cert', '').strip() for c in all_cancelled if c.get('ref_cert', '').strip()]
        nums_canc = [c.get('num_cert', '').strip() for c in all_cancelled if c.get('num_cert', '').strip()]

        if refs_canc or nums_canc:
            canc_conds = []
            if refs_canc:
                canc_conds.append(RetenueDetail.ref_tej.in_(refs_canc))
            if nums_canc:
                canc_conds.append(RetenueDetail.num_cert.in_(nums_canc))

            candidates = (session.query(RetenueDetail)
                          .join(DeclarationMensuelle, RetenueDetail.declaration_id == DeclarationMensuelle.id)
                          .filter(DeclarationMensuelle.societe_id == societe_id)
                          .filter(DeclarationMensuelle.statut.notin_([
                              StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE
                          ]))
                          .filter(_or_a(*canc_conds)).all())

            rs_updates: Dict[int, RetenueSource] = {}
            for d in candidates:
                matched = any(
                    (c.get('ref_cert') and c['ref_cert'].strip() == d.ref_tej) or
                    (c.get('num_cert') and c['num_cert'].strip() == d.num_cert and (
                        not c.get('benef_nom') or c['benef_nom'].strip().lower() == (d.nom_beneficiaire or '').strip().lower()
                    ))
                    for c in all_cancelled
                )
                if matched:
                    if d.retenue_id:
                        if d.retenue_id not in rs_updates:
                            rs_par = session.get(RetenueSource, d.retenue_id)
                            if rs_par:
                                rs_updates[d.retenue_id] = rs_par
                        if d.retenue_id in rs_updates:
                            rs_par_obj: Any = rs_updates[d.retenue_id]
                            d_obj: Any = d
                            cur_assiette = float(getattr(rs_par_obj, "assiette", 0.0) or 0.0)
                            sub_base = float(getattr(d_obj, "base_retenue", 0.0) or 0.0)
                            cur_montant = float(getattr(rs_par_obj, "montant", 0.0) or 0.0)
                            sub_montant = float(getattr(d_obj, "montant_retenue", 0.0) or 0.0)
                            setattr(rs_par_obj, "assiette", round(max(0.0, cur_assiette - sub_base), 3))
                            setattr(rs_par_obj, "montant", round(max(0.0, cur_montant - sub_montant), 3))
                    # Délier toute FactureAchat pointant sur ce RetenueDetail avant suppression
                    for fa_lnk in session.query(FactureAchat).filter_by(retenue_detail_id=d.id).all():
                        fa_lnk.retenue_detail_id = None
                        fa_lnk.is_rapproche_tej = False
                    session.delete(d)
                    n_annules_supprimes += 1
            session.flush()

    if not active_certs:
        return {'total_certs': 0, 'codes': {},
                'annules_supprimes': n_annules_supprimes,
                'rectifies_remplaces': 0}

    # Codes concernés (uniquement pour les certificats actifs à importer)
    affected_codes = {c.get('code_attribue') or 32 for c in active_certs}

    if replace_existing:
        # Supprimer les RetenueSource existantes pour ces codes (délier les FactureAchat avant cascade)
        existing_ret = session.query(RetenueSource).filter(
            RetenueSource.declaration_id == declaration_id,
            RetenueSource.code.in_(affected_codes)
        ).all()
        existing_rd_ids = [
            d.id for r in existing_ret for d in (getattr(r, "details", None) or []) if getattr(d, "id", None) is not None
        ]
        if existing_rd_ids:
            for fa_lnk in session.query(FactureAchat).filter(FactureAchat.retenue_detail_id.in_(existing_rd_ids)).all():
                fa_lnk.retenue_detail_id = None
                fa_lnk.is_rapproche_tej = False
        for r in existing_ret:
            session.delete(r)
        session.flush()

    # Charger TOUS les Tiers de la base (priorité au dossier courant et globaux, puis autres dossiers)
    # pour empêcher toute création de doublon inter-sociétés sans requêtes répétées dans la boucle.
    from models import (
        _norm_tiers_mf_root,
        _norm_tiers_nom,
        associate_tiers_to_societe,
        find_existing_tiers,
    )
    all_tiers_db = session.query(Tiers).order_by(Tiers.id.asc()).all()
    tiers_list = sorted(
        all_tiers_db,
        key=lambda t: (
            0
            if (
                t.societe_id == societe_id
                or t.societe_id is None
                or any(getattr(so, "id", None) == societe_id for so in (getattr(t, "societes_associees", None) or []))
            )
            else 1,
            int(getattr(t, "id", 0) or 0),
        ),
    )

    def _norm_str(s: str | None) -> str:
        """Normalise une chaîne : minuscules, sans accents, sans ponctuation ni espaces superflus."""
        if not s:
            return ""
        text = unicodedata.normalize('NFKD', s).encode('ASCII', 'ignore').decode('utf-8').lower()
        text = re.sub(r'[^\w\s]', ' ', text)
        return re.sub(r'\s+', ' ', text).strip()

    def _norm_mf(s: str | None) -> str:
        """Normalise un matricule fiscal tunisien : majuscules, uniquement lettres et chiffres."""
        if not s:
            return ""
        clean = re.sub(r'[^A-Z0-9]', '', s.upper())
        if not clean or clean == '0' * len(clean):
            return ""
        return clean

    def _norm_cin(s: str | None) -> str:
        """Normalise un CIN tunisien (8 chiffres purs)."""
        if not s:
            return ""
        digits = re.sub(r'\D', '', s)
        if not digits or digits == '0' * len(digits):
            return ""
        return digits.zfill(8) if len(digits) in (7, 8) else digits

    tiers_by_exact_if: Dict[str, Tiers] = {}
    tiers_by_norm_mf: Dict[str, Tiers] = {}
    tiers_by_mf_root: Dict[str, Tiers] = {}  # 8 caractères normalisés (7 chiffres zéro-paddés + 1 lettre clé)
    tiers_by_exact_cin: Dict[str, Tiers] = {}
    tiers_by_norm_cin: Dict[str, Tiers] = {}
    tiers_by_norm_name: Dict[str, Tiers] = {}
    tiers_by_core_name: Dict[str, Tiers] = {}

    def _register_tiers_in_cache(t: Any):
        if t.identifiant_fiscal:
            raw_if = str(t.identifiant_fiscal).strip()
            if raw_if:
                tiers_by_exact_if.setdefault(raw_if, t)
                nmf = _norm_mf(raw_if)
                if nmf:
                    tiers_by_norm_mf.setdefault(nmf, t)
                    rmf = _norm_tiers_mf_root(raw_if)
                    if rmf:
                        if rmf.isdigit() and len(rmf) in (7, 8):
                            tiers_by_norm_cin.setdefault(rmf.zfill(8), t)
                        else:
                            tiers_by_mf_root.setdefault(rmf, t)
        if t.cin:
            raw_cin = str(t.cin).strip()
            if raw_cin:
                tiers_by_exact_cin.setdefault(raw_cin, t)
                ncin = _norm_cin(raw_cin)
                if ncin:
                    tiers_by_norm_cin.setdefault(ncin, t)
        if t.nom:
            nname = _norm_str(str(t.nom))
            if nname:
                tiers_by_norm_name.setdefault(nname, t)
            cname = _norm_tiers_nom(str(t.nom))
            if len(cname) >= 4:
                tiers_by_core_name.setdefault(cname, t)

    def _update_tiers_from_cert(t: Any, c: Dict[str, Any],
                                if_val: Optional[str], cin_val: Optional[str]) -> List[str]:
        """Met à jour la fiche Tiers avec les données du certificat TEJ importé.

        Champs identitaires (mise à jour si vide en base) :
          - identifiant_fiscal / cin
          - nom (si vide en base et nom certif non vide)

        Champs RS (mis à jour systématiquement pour tout tiers lié à un cert TEJ actif) :
          - rs_applicable = True  (confirmé par la présence dans le fichier TEJ)
          - rs_defaut_taux = taux_calcule (en %)
          - rs_defaut_code = code_attribue

        Retourne la liste des modifications effectuées (pour journalisation).
        """
        changed: List[str] = []

        # ── Identifiants (mise à jour si vide) ──────────────────────────
        if if_val and not (t.identifiant_fiscal or "").strip():
            t.identifiant_fiscal = if_val
            changed.append(f"MF={if_val}")
            _register_tiers_in_cache(t)

        if cin_val and not (t.cin or "").strip():
            t.cin = cin_val
            changed.append(f"CIN={cin_val}")
            _register_tiers_in_cache(t)

        nom_cert = (c.get('benef_nom') or "").strip()
        if nom_cert and not (t.nom or "").strip():
            t.nom = nom_cert
            changed.append(f"Nom='{nom_cert[:30]}'")

        # ── Champs RS : systématiquement mis à jour ──────────────────────
        if not t.rs_applicable:
            t.rs_applicable = True
            changed.append("RS applicable=Oui")

        # Taux RS calculé depuis le certificat TEJ (source de vérité)
        taux_cert = float(c.get('taux_calcule', 0.0))  # déjà en décimal (0.015 = 1.5%)
        taux_cert_pct = taux_cert * 100.0              # en % pour la base (1.5)

        taux_base_actuel = float(t.rs_defaut_taux or 0.0)
        # Normalisation : la base peut stocker le taux en % (ex: 1.5) ou en décimal (ex: 0.015)
        if taux_base_actuel > 0.5:
            taux_base_pct = taux_base_actuel
        else:
            taux_base_pct = taux_base_actuel * 100.0

        code_cert = int(c.get('code_attribue', 32))
        is_dual_fourn = bool(getattr(t, 'is_fournisseur', False)) and getattr(t, 'rs_defaut_code', None) in (29, 30, 32)
        if not (is_dual_fourn and code_cert in (1, 4, 5, 11)):
            if taux_cert_pct > 0 and (abs(taux_cert_pct - taux_base_pct) > 0.01 or taux_base_actuel > 0.5):
                t.rs_defaut_taux = round(taux_cert_pct / 100.0, 6)
                changed.append(f"Taux RS={taux_cert_pct:.2f}%")

            if t.rs_defaut_code != code_cert:
                t.rs_defaut_code = code_cert
                changed.append(f"Code DGI={code_cert}")

        return changed

    for t in tiers_list:
        _register_tiers_in_cache(t)

    # Regrouper certificats par code
    grouped: Dict[int, List[Dict[str, Any]]] = {}
    for c in active_certs:
        code = c.get('code_attribue') or 32
        grouped.setdefault(code, []).append(c)

    summary_result: Dict[str, Any] = {
        'total_certs': len(active_certs),
        'annules_supprimes': n_annules_supprimes,
        'rectifies_remplaces': n_rectifies_remplaces,
        'codes': {},
        'tiers_mis_a_jour': [],   # liste de str décrivant les fiches Tiers mises à jour
    }

    # Suivi des tiers déjà mis à jour dans ce lot (évite les mises à jour répétées)
    tiers_updated_ids: set = set()
    # Suivi des certificats créés au cours de ce lot (évite suppressions intra-lot accidentelles)
    created_detail_ids: set = set()

    # Cache des RetenueDetail déjà existantes dans la déclaration courante (anti-doublon :
    # si une retenue existe déjà, on ne crée pas de doublon et on renseigne uniquement ref_tej)
    existing_decl_details: List[Any] = (
        session.query(RetenueDetail)
        .filter(RetenueDetail.declaration_id == declaration_id)
        .all()
    ) if not replace_existing else []
    matched_existing_ids: set[int] = set()
    touched_old_rs_ids: set[int] = set()
    n_deja_existants_maj = 0

    def _norm_num_cert(s: str | None) -> str:
        if not s:
            return ""
        return re.sub(r"[\s/\-]+", "", s.strip()).upper()

    def _find_existing_detail(
        ref_val: str,
        num_val: str,
        t_obj: Any,
        mf_s: str,
        cin_s: str,
        nom_s: str,
        rs_amt: float,
    ) -> Optional[Any]:
        ref_clean = (ref_val or "").strip()
        num_norm = _norm_num_cert(num_val)
        mf_norm = _norm_mf(mf_s)
        nom_norm = _norm_str(nom_s)
        tid = getattr(t_obj, "id", None) if t_obj else None

        def _same_benef(d: Any) -> bool:
            if tid and d.tiers_id == tid:
                return True
            if mf_norm and _norm_mf(d.identifiant_fiscal_beneficiaire) == mf_norm:
                return True
            if cin_s and (d.cin_beneficiaire or "").strip() == cin_s.strip():
                return True
            if nom_norm and _norm_str(d.nom_beneficiaire) == nom_norm:
                return True
            return False

        # 1. Correspondance exacte par Référence certificat TEJ
        if ref_clean:
            for d in existing_decl_details:
                if d.id in matched_existing_ids:
                    continue
                if (d.ref_tej or "").strip() == ref_clean:
                    return d
        # 2. Correspondance par N° facture / N° chez le déclarant (+ bénéficiaire)
        if num_norm:
            for d in existing_decl_details:
                if d.id in matched_existing_ids:
                    continue
                if _norm_num_cert(d.num_cert) == num_norm and _same_benef(d):
                    return d
        # 3. Correspondance par bénéficiaire + même montant de retenue
        # (ne bloque la fusion que si l'import ET la base portent chacun une ref_tej différente)
        for d in existing_decl_details:
            if d.id in matched_existing_ids:
                continue
            if ref_clean and (d.ref_tej or "").strip():
                continue
            if _same_benef(d) and abs(float(d.montant_retenue or 0.0) - float(rs_amt or 0.0)) <= 0.02:
                return d
        return None

    for code, cert_list in grouped.items():
        total_base = round(sum(c['base_ttc'] for c in cert_list), 3)
        total_rs = round(sum(c['montant_rs'] for c in cert_list), 3)
        code_taux = TAUX_RETENUES.get(code, 0.0)
        if code_taux == 0.0 and total_base > 0:
            code_taux = round(total_rs / total_base, 4)

        intitule = CODES_RETENUES.get(code, f"Retenue code {code}")

        # Rechercher ou créer RetenueSource
        ret_obj = session.query(RetenueSource).filter_by(
            declaration_id=declaration_id, code=code
        ).first()

        if not ret_obj:
            ret_obj = RetenueSource(
                declaration_id=declaration_id,
                code=code,
                intitule=intitule,
                assiette=total_base,
                taux=code_taux,
                montant=total_rs
            )
            session.add(ret_obj)
            session.flush()
        else:
            # En mode fusion, on additionne
            cur_ass = float(getattr(ret_obj, "assiette", 0.0) or 0.0)
            cur_mnt = float(getattr(ret_obj, "montant", 0.0) or 0.0)
            setattr(ret_obj, "assiette", round(cur_ass + total_base, 3))
            setattr(ret_obj, "montant", round(cur_mnt + total_rs, 3))
            session.flush()

        # Création des RetenueDetail
        for c in cert_list:
            nom_b = (c.get('benef_nom') or "Bénéficiaire").strip()
            id_b = (c.get('benef_id') or "").strip()
            type_id_raw = (c.get('type_id') or "").strip().lower()
            # La TEJ retourne "Matricule fiscal" ou "CIN"
            if 'matricule' in type_id_raw or 'fiscal' in type_id_raw:
                is_cin = False
            elif 'cin' in type_id_raw:
                is_cin = True
            else:
                # Heuristique : CIN = 8 chiffres purs (ou 7 chiffres si zéro initial omis)
                is_cin = id_b.isdigit() and len(id_b) in (7, 8)
            cin_val = (_norm_cin(id_b) or id_b) if (is_cin and id_b) else None
            if_val = id_b if (not is_cin and id_b) else None

            # Liaison ou création Tiers avec vérification stricte anti-doublon (tous dossiers confondus)
            tiers_obj: Any = None
            root_mf = _norm_tiers_mf_root(if_val) if if_val else ""
            ncin_search = _norm_cin(cin_val) if cin_val else ""

            # 1. Vérification par Identifiant Fiscal (exact, normalisé ou racine 7 chiffres zéro-paddés + clé)
            if if_val:
                raw_if = if_val.strip()
                nmf = _norm_mf(raw_if)
                if raw_if in tiers_by_exact_if:
                    tiers_obj = tiers_by_exact_if[raw_if]
                elif nmf and nmf in tiers_by_norm_mf:
                    tiers_obj = tiers_by_norm_mf[nmf]
                elif root_mf and root_mf in tiers_by_mf_root:
                    tiers_obj = tiers_by_mf_root[root_mf]

            # 2. Vérification par CIN si non trouvé (exact ou 8 chiffres avec padding zéro)
            if not tiers_obj and cin_val:
                raw_cin = cin_val.strip()
                if raw_cin in tiers_by_exact_cin:
                    tiers_obj = tiers_by_exact_cin[raw_cin]
                elif ncin_search and ncin_search in tiers_by_norm_cin:
                    tiers_obj = tiers_by_norm_cin[ncin_search]

            # 3. Vérification par Raison sociale / Nom normalisé (exact ou sans STE/SOCIETE/SARL...)
            #    avec garde-fou anti-collision si les MF ou CIN sont explicitement différents
            if not tiers_obj and nom_b:
                nname = _norm_str(nom_b)
                cname = _norm_tiers_nom(nom_b)
                cand_name: Any = tiers_by_norm_name.get(nname) if nname else None
                if cand_name is None and len(cname) >= 4:
                    cand_name = tiers_by_core_name.get(cname)
                if cand_name is not None:
                    c_mf_root = _norm_tiers_mf_root(getattr(cand_name, "identifiant_fiscal", None))
                    c_cin_norm = _norm_cin(getattr(cand_name, "cin", None))
                    has_id_conflict = (
                        (bool(root_mf) and bool(c_mf_root) and root_mf != c_mf_root)
                        or (bool(ncin_search) and bool(c_cin_norm) and ncin_search != c_cin_norm)
                    )
                    if not has_id_conflict:
                        tiers_obj = cand_name
                        updated_ident = False
                        if if_val and not getattr(tiers_obj, "identifiant_fiscal", None):
                            setattr(tiers_obj, "identifiant_fiscal", if_val)
                            updated_ident = True
                        if cin_val and not getattr(tiers_obj, "cin", None):
                            setattr(tiers_obj, "cin", cin_val)
                            updated_ident = True
                        if updated_ident:
                            _register_tiers_in_cache(tiers_obj)

            # 4. Recherche globale de dernier recours (ex. tiers ajouté dans la même transaction)
            if not tiers_obj:
                tiers_obj = find_existing_tiers(session, mf=if_val, cin=cin_val, nom=nom_b)

            # 5. Associer au dossier courant si trouvé (y compris depuis un autre dossier), sinon créer
            if tiers_obj is not None:
                associate_tiers_to_societe(session, tiers_obj, societe_id)
                _register_tiers_in_cache(tiers_obj)
            if not tiers_obj:
                tiers_obj = Tiers(
                    societe_id=societe_id,
                    type_tiers=TypeTiers.FOURNISSEUR,
                    is_fournisseur=True,
                    type_personne="PP" if cin_val else "PM",
                    nom=nom_b,
                    identifiant_fiscal=if_val,
                    cin=cin_val,
                    rs_applicable=True,
                    rs_defaut_taux=round(
                        (float(c.get('taux_calcule', 0.0)) / 100.0)
                        if float(c.get('taux_calcule', 0.0)) > 0.5
                        else float(c.get('taux_calcule', 0.0)),
                        6,
                    ),
                    rs_defaut_code=int(c.get('code_attribue', 32))
                )
                session.add(tiers_obj)
                session.flush()
                # Enregistrer immédiatement dans le cache anti-doublon pour les certificats suivants du même lot
                _register_tiers_in_cache(tiers_obj)
            else:
                # ── Mise à jour de la fiche Tiers depuis les données TEJ ──
                changes = _update_tiers_from_cert(tiers_obj, c, if_val, cin_val)
                if changes:
                    logger.debug(
                        "TEJ import — Tiers '%s' mis à jour : %s",
                        tiers_obj.nom, ", ".join(changes)
                    )
                    t_id_key = getattr(tiers_obj, 'id', None)
                    if t_id_key not in tiers_updated_ids:
                        tiers_updated_ids.add(t_id_key)
                        summary_result['tiers_mis_a_jour'].append(
                            f"• {tiers_obj.nom or nom_b} → {', '.join(changes)}"
                        )

            # Enregistrer immédiatement dans le cache pour les prochains certificats de ce lot
            _register_tiers_in_cache(tiers_obj)

            ref_t = c.get('ref_cert', '') or ''
            num_c = c.get('num_cert', '') or ''
            statut_t = c.get('statut_tej', 'Actif') or 'Actif'

            # ANNULÉ : ne jamais créer (supprimé à l'étape 1)
            if statut_t == 'Annulé':
                continue

            # Si la retenue existe déjà dans la déclaration (hors Rectifié), ne pas créer de doublon :
            # renseigner ref_tej et aligner son code_retenue / retenue_id / taux_retenue sur le fichier importé.
            if statut_t != 'Rectifié':
                existing_det = _find_existing_detail(
                    ref_t, num_c, tiers_obj, if_val or "", cin_val or "", nom_b, float(c.get('montant_rs', 0.0) or 0.0)
                )
                if existing_det is not None:
                    if ref_t and (existing_det.ref_tej or "").strip() != ref_t.strip():
                        existing_det.ref_tej = ref_t.strip()
                    if existing_det.retenue_id != ret_obj.id:
                        if existing_det.retenue_id:
                            touched_old_rs_ids.add(int(existing_det.retenue_id))
                        existing_det.retenue_id = ret_obj.id
                    if existing_det.code_retenue != code:
                        existing_det.code_retenue = code
                        existing_det.intitule_retenue = intitule
                    taux_cert_pct = round(float(c.get('taux_calcule', 0.0) or 0.0) * 100.0, 2)
                    if taux_cert_pct > 0:
                        existing_det.taux_retenue = taux_cert_pct
                    matched_existing_ids.add(existing_det.id)
                    n_deja_existants_maj += 1
                    continue

            # RECTIFIÉ : supprimer l'ancienne RetenueDetail, créer la nouvelle avec sa date de création.
            # Attention : sur TEJ, les certificats rectifiés CHANGENT de Référence.
            # L'ancien certificat est donc identifié par le N° chez le déclarant (num_cert / N° facture) + Bénéficiaire.
            saved_facture_id: Optional[int] = None
            rel_facs_to_relink: List[Any] = []
            if statut_t == 'Rectifié':
                from sqlalchemy import or_ as _or_r, and_ as _and_r, func as _func_r
                from models import DeclarationMensuelle

                conds_r = []
                benef_conds = []
                if tiers_obj and getattr(tiers_obj, 'id', None):
                    benef_conds.append(RetenueDetail.tiers_id == tiers_obj.id)
                if if_val:
                    benef_conds.append(RetenueDetail.identifiant_fiscal_beneficiaire == if_val)
                if cin_val:
                    benef_conds.append(RetenueDetail.cin_beneficiaire == cin_val)
                if nom_b:
                    benef_conds.append(RetenueDetail.nom_beneficiaire == nom_b)

                num_c_clean = num_c.strip()
                match_num = _or_r(RetenueDetail.num_cert == num_c_clean,
                                  _func_r.upper(RetenueDetail.num_cert) == num_c_clean.upper()) if num_c_clean else None

                if match_num is not None and benef_conds:
                    # Match prioritaire : même N° facture ET même bénéficiaire (la référence ayant changé)
                    conds_r.append(_and_r(match_num, _or_r(*benef_conds)))
                elif match_num is not None:
                    conds_r.append(match_num)

                if ref_t:
                    # Fallback au cas où l'ancienne référence aurait été conservée
                    conds_r.append(RetenueDetail.ref_tej == ref_t)

                if conds_r:
                    # 1. Chercher d'abord dans la déclaration courante (en excluant les certificats créés dans ce lot)
                    old_q = session.query(RetenueDetail).filter(RetenueDetail.declaration_id == declaration_id)
                    if created_detail_ids:
                        old_q = old_q.filter(~RetenueDetail.id.in_(created_detail_ids))
                    old_det = old_q.filter(_or_r(*conds_r)).first()

                    # 2. Si pas trouvé (ex: certificat initial émis lors d'un mois précédent),
                    # chercher uniquement dans les déclarations modifiables de la même société
                    if not old_det:
                        from models import StatutDeclaration as _SD_rect
                        old_q_other = (session.query(RetenueDetail)
                                       .join(DeclarationMensuelle, RetenueDetail.declaration_id == DeclarationMensuelle.id)
                                       .filter(
                                           DeclarationMensuelle.societe_id == societe_id,
                                           DeclarationMensuelle.statut.notin_([
                                               _SD_rect.VALIDEE, _SD_rect.PAYEE, _SD_rect.ANNULEE,
                                           ]),
                                       ))
                        if created_detail_ids:
                            old_q_other = old_q_other.filter(~RetenueDetail.id.in_(created_detail_ids))
                        old_det = old_q_other.filter(_or_r(*conds_r)).first()

                    rel_facs_to_relink = []
                    if old_det:
                        saved_facture_id = old_det.facture_achat_id
                        rel_facs_to_relink = session.query(FactureAchat).filter_by(retenue_detail_id=old_det.id).all()
                        for fa_r in rel_facs_to_relink:
                            fa_r.retenue_detail_id = None
                        if old_det.retenue_id and old_det.retenue_id != ret_obj.id:
                            touched_old_rs_ids.add(old_det.retenue_id)
                            old_rs = session.get(RetenueSource, old_det.retenue_id)
                            if old_rs:
                                old_rs.assiette = round(max(0.0, (old_rs.assiette or 0.0) - (old_det.base_retenue or 0.0)), 3)
                                old_rs.montant = round(max(0.0, (old_rs.montant or 0.0) - (old_det.montant_retenue or 0.0)), 3)
                        session.delete(old_det)
                        session.flush()
                        n_rectifies_remplaces += 1

                statut_t = 'Actif'  # Le nouveau certificat est valide (remplace l'ancien)

            det = RetenueDetail(
                retenue_id=ret_obj.id,
                declaration_id=declaration_id,
                tiers_id=tiers_obj.id if tiers_obj else None,
                nom_beneficiaire=nom_b,
                cin_beneficiaire=cin_val,
                identifiant_fiscal_beneficiaire=if_val,
                ref_tej=ref_t,
                num_cert=num_c,
                date_creation=c.get('date_creation_str') or c.get('date_str') or None,
                date_paiement=c.get('date_paiement_str') or None,
                statut_tej=statut_t,
                code_retenue=code,
                intitule_retenue=intitule,
                mois=c.get('mois'),
                base_retenue=c['base_ttc'],
                taux_retenue=round(c['taux_calcule'] * 100, 2),
                montant_retenue=c['montant_rs'],
                facture_achat_id=saved_facture_id
            )
            session.add(det)
            session.flush()
            if det.id is not None:
                created_detail_ids.add(det.id)
            if statut_t == 'Actif' and rel_facs_to_relink:
                for fa_r in rel_facs_to_relink:
                    fa_r.retenue_detail_id = det.id
                rel_facs_to_relink = []

        session.flush()
        # Recalculer l'assiette et le montant exacts de la RetenueSource d'après ses détails actifs
        all_details = [
            d for d in session.query(RetenueDetail).filter_by(retenue_id=ret_obj.id).all()
            if (getattr(d, "statut_tej", "Actif") or "Actif") != "Annulé"
        ]
        ret_obj.assiette = round(sum(d.base_retenue or 0.0 for d in all_details), 3)
        ret_obj.montant = round(sum(d.montant_retenue or 0.0 for d in all_details), 3)
        session.flush()

        summary_result['codes'][code] = {
            'count': len(all_details),
            'base': ret_obj.assiette,
            'rs': ret_obj.montant,
            'label': intitule
        }

    # Recalculer d'éventuelles anciennes rubriques RetenueSource dont des détails ont été reclassés
    for old_rs_id in touched_old_rs_ids:
        old_rs_obj: Any = session.get(RetenueSource, old_rs_id)
        if old_rs_obj is not None:
            rem_dets = [
                d for d in session.query(RetenueDetail).filter_by(retenue_id=old_rs_id).all()
                if (getattr(d, "statut_tej", "Actif") or "Actif") != "Annulé"
            ]
            old_rs_obj.assiette = round(sum(float(d.base_retenue or 0.0) for d in rem_dets), 3)
            old_rs_obj.montant = round(sum(float(d.montant_retenue or 0.0) for d in rem_dets), 3)
    if touched_old_rs_ids:
        session.flush()

    # Recalculer montant_total sur la déclaration cible (et éventuelles déclarations modifiées)
    from models import DeclarationMensuelle as _DM_tej
    dm_tgt = session.get(_DM_tej, declaration_id)
    if dm_tgt is not None:
        dm_tgt.calculate_total()
    for old_rs_id in touched_old_rs_ids:
        old_rs_obj2: Any = session.get(RetenueSource, old_rs_id)
        if old_rs_obj2 is not None and old_rs_obj2.declaration_id and old_rs_obj2.declaration_id != declaration_id:
            dm_old = session.get(_DM_tej, old_rs_obj2.declaration_id)
            if dm_old is not None:
                dm_old.calculate_total()

    # Mettre a jour le compteur apres la boucle (incremente pendant la boucle)
    summary_result['rectifies_remplaces'] = n_rectifies_remplaces
    summary_result['deja_existants_maj'] = n_deja_existants_maj

    # Tout certificat importé directement depuis la plateforme TEJ est déjà déposé sur TEJ :
    # créer (si absent) une entrée TejSubmissionLog en statut « Déposé sur TEJ » afin que
    # le solde fournisseur, le relevé Débit/Crédit, le rapprochement et le tableau de bord TEJ
    # reconnaissent immédiatement ces retenues comme déposées/confirmées.
    if active_certs and mark_as_deposited:
        try:
            from models import TejSubmissionLog, DeclarationMensuelle
            decl_obj = session.query(DeclarationMensuelle).filter_by(id=declaration_id).first()
            existing_depose = (
                session.query(TejSubmissionLog)
                .filter(
                    TejSubmissionLog.declaration_id == declaration_id,
                    TejSubmissionLog.statut.in_(("Déposé sur TEJ", "Confirmé")),
                )
                .first()
            )
            first_ref = next(
                (
                    str(c.get("ref_cert") or "").strip()
                    for c in active_certs
                    if str(c.get("ref_cert") or "").strip()
                ),
                "",
            )
            tot_rs_imp = round(sum(float(c.get("montant_rs", 0.0) or 0.0) for c in active_certs), 3)
            if existing_depose is None:
                m_val = decl_obj.mois if decl_obj else None
                a_val = decl_obj.annee if decl_obj else None
                conf_val = first_ref or (
                    f"IMPORT-TEJ-{m_val:02d}/{a_val}" if m_val and a_val else f"IMPORT-TEJ-{declaration_id}"
                )
                session.add(TejSubmissionLog(
                    declaration_id=declaration_id,
                    societe_id=decl_obj.societe_id if decl_obj else None,
                    acte_depot=0,
                    annee=a_val,
                    mois=m_val,
                    statut="Déposé sur TEJ",
                    confirmation_num=conf_val[:100],
                    nb_certificats=len(active_certs),
                    total_rs=tot_rs_imp,
                    notes="Importé directement depuis la plateforme TEJ",
                ))
                session.flush()
            elif not (existing_depose.confirmation_num or "").strip() and first_ref:
                existing_depose.confirmation_num = first_ref[:100]
                session.flush()
        except Exception as _tej_log_e:
            logger.debug(f"import_certificates_to_db TejSubmissionLog: {_tej_log_e}")

    return summary_result
