#!/usr/bin/env python3
from __future__ import annotations
# -*- coding: utf-8 -*-

"""
Module d'import des fichiers Excel de déclarations mensuelles
Version améliorée avec recherche par étiquettes
"""

import pandas as pd
from datetime import datetime
from typing import Any
from models import *
import re
import os
import logging
from utils_math import near_zero

logger = logging.getLogger(__name__)

class ExcelImporter:
    def __init__(self, db_manager):
        self.db_manager = db_manager
        self.session = db_manager.get_session()

    def close(self):
        """Ferme le dialog."""
        self.session.close()

    def parse_month_from_filename(self, filename):
        """Extraire le mois du nom de fichier (01.xls, 02.xls, etc.)"""
        match = re.search(r'(\d+)\.xlsx?$', filename)
        if match:
            return int(match.group(1))
        return None

    def find_value_by_label(self, df, label, offset_cols=1, max_cols=10, direction='right'):
        """
        Recherche une cellule contenant le label, puis retourne la valeur dans la même ligne à offset_cols colonnes de distance.
        Si non trouvé, cherche dans la ligne suivante (cas où la valeur est en dessous).
        """
        for idx, row in df.iterrows():
            for col, cell in enumerate(row):
                if pd.notna(cell) and label.lower() in str(cell).lower():
                    # Chercher à droite
                    for offset in range(1, max_cols+1):
                        if col + offset < len(row) and pd.notna(row[col + offset]):
                            val = str(row[col + offset]).strip()
                            if val and val not in ['X', 'xxx', '']:
                                return val
                    # Chercher en dessous (ligne suivante)
                    if idx + 1 < len(df):
                        next_row = df.iloc[idx + 1]
                        for offset in range(0, max_cols):
                            if col + offset < len(next_row) and pd.notna(next_row[col + offset]):
                                val = str(next_row[col + offset]).strip()
                                if val and val not in ['X', 'xxx', '']:
                                    return val
                    # Sinon, retourner la cellule elle-même si c'est la valeur
                    return str(cell).strip()
        return None

    def extract_societe_info(self, df):
        """Extraire les informations de la société en cherchant par étiquettes."""
        info = {}
        # Mappage des labels vers les champs
        mappings = {
            'identifiant_fiscal': ['Identifiant fiscal', 'N° d\'identification fiscale'],
            'identifiant_tva': ['Identifiant T.V.A.', 'Matricule TVA'],
            'code_categorie': ['Code catégorie'],
            'raison_sociale': ['Raison sociale', 'Nom et Prénom ou Raison sociale'],
            'adresse': ['Adresse ou siège social'],
            'code_postal': ['code postal'],
            'activite': ['Activité'],
        }
        for field, labels in mappings.items():
            for label in labels:
                val = self.find_value_by_label(df, label)
                if val:
                    info[field] = val
                    break
        # Déterminer le type d'activité à partir de l'activité
        if info.get('activite'):
            act = info['activite'].lower()
            if any(m in act for m in ['industrie', 'manufactur', 'fabrication']):
                info['type_activite'] = 'industrielle'
            elif any(m in act for m in ['commerce', 'vente', 'distribution']):
                info['type_activite'] = 'commerciale'
            elif any(m in act for m in ['service', 'conseil', 'prestation']):
                info['type_activite'] = 'service'
            else:
                info['type_activite'] = 'autre'
        else:
            info['type_activite'] = 'autre'
        return info

    def extract_code_acte_mois_annee(self, df):
        """Extraire le code acte, mois, année."""
        result = {'code_acte': 0, 'mois': None, 'annee': None}
        # Chercher ligne contenant "Code acte"
        for idx, row in df.iterrows():
            for col, cell in enumerate(row):
                if pd.notna(cell) and 'Code acte' in str(cell):
                    # La valeur est souvent dans la même ligne à col+1
                    if col+1 < len(row) and pd.notna(row[col+1]):
                        result['code_acte'] = int(row[col+1]) if str(row[col+1]).isdigit() else 0
                    # Chercher Mois et Année sur la même ligne
                    for j, cell2 in enumerate(row):
                        if pd.notna(cell2) and 'Mois' in str(cell2):
                            if j+1 < len(row) and pd.notna(row[j+1]):
                                result['mois'] = int(row[j+1])
                        if pd.notna(cell2) and 'Année' in str(cell2):
                            if j+1 < len(row) and pd.notna(row[j+1]):
                                result['annee'] = int(row[j+1])
                    break
        return result

    def extract_retenues(self, df, declaration_id):
        """Extraire les retenues à la source."""
        retenues = []
        in_retenue_section = False
        # Chercher le début de la section "Retenue à la source"
        for idx, row in df.iterrows():
            for cell in row:
                if pd.notna(cell) and 'Retenue à la source' in str(cell):
                    in_retenue_section = True
                    break
            if in_retenue_section:
                break
        if not in_retenue_section:
            return retenues

        # Après l'en-tête, on cherche les lignes avec des codes (numéros)
        for idx in range(idx+1, len(df)):
            row = df.iloc[idx]
            # Si la ligne est vide ou contient "Total", on arrête
            if pd.isna(row[0]) or (pd.notna(row[0]) and 'Total' in str(row[0])):
                break
            # Le code est souvent dans la première colonne
            code_val = row[0] if pd.notna(row[0]) else None
            if code_val is not None and str(code_val).strip().isdigit():
                code = int(code_val)
                intitule = row[1] if len(row) > 1 and pd.notna(row[1]) else ''
                # Chercher le montant (souvent dans les dernières colonnes)
                montant = 0
                for col in range(len(row)-1, 2, -1):
                    if col < len(row) and pd.notna(row[col]) and isinstance(row[col], (int, float)):
                        montant = float(row[col])
                        break
                # Chercher le taux (colonne avec un nombre décimal)
                taux = 0
                for col in range(2, len(row)):
                    if col < len(row) and pd.notna(row[col]) and isinstance(row[col], (int, float)):
                        # Éviter de prendre le montant
                        if row[col] != montant:
                            taux = float(row[col])
                            break
                # Créer l'objet RetenueSource
                retenue = RetenueSource(
                    declaration_id=declaration_id,
                    code=code,
                    intitule=intitule[:200],
                    assiette=0,
                    taux=taux,
                    montant=montant
                )
                retenues.append(retenue)
        return retenues

    def extract_tfp(self, df, declaration_id):
        """Extraire la TFP."""
        base = 0
        taux = 0.02
        due = 0
        beneficiaires = 0
        exonere = False

        # Chercher la section "Taxe sur la Formation Professionnelle"
        for idx, row in df.iterrows():
            for cell in row:
                if pd.notna(cell) and 'Taxe sur la Formation Professionnelle' in str(cell):
                    # Chercher la ligne avec "Base d'impôt"
                    for j in range(idx, min(idx+20, len(df))):
                        r = df.iloc[j]
                        for col, cell2 in enumerate(r):
                            if pd.notna(cell2) and 'Base d’impôt' in str(cell2):
                                # La valeur est souvent à la même ligne, colonne suivante
                                for offset in range(1,5):
                                    if col+offset < len(r) and pd.notna(r[col+offset]):
                                        base = float(r[col+offset]) if isinstance(r[col+offset], (int, float)) else 0
                                        break
                            if pd.notna(cell2) and 'Taux' in str(cell2):
                                for offset in range(1,5):
                                    if col+offset < len(r) and pd.notna(r[col+offset]):
                                        taux = float(r[col+offset]) if isinstance(r[col+offset], (int, float)) else 0.02
                                        break
                            if pd.notna(cell2) and 'Taxe due' in str(cell2):
                                for offset in range(1,5):
                                    if col+offset < len(r) and pd.notna(r[col+offset]):
                                        due = float(r[col+offset]) if isinstance(r[col+offset], (int, float)) else 0
                                        break
                    break
        if near_zero(base) and near_zero(due):  # tolérance ½ millime — protège contre artefacts Excel
            return None
        # Chercher le nombre de bénéficiaires et exonération
        nb_benef = self.find_value_by_label(df, 'Nombre des bénéficiaires')
        if nb_benef and nb_benef.isdigit():
            beneficiaires = int(nb_benef)
        exonere_val = self.find_value_by_label(df, 'Société exonérée')
        if exonere_val:
            exonere = exonere_val.strip() in ['1', 'oui', 'Oui']

        tfp = TFP(
            declaration_id=declaration_id,
            base_imposition=base,
            taux=taux,
            taxe_due=due,
            avance_formation=0,
            reste_a_payer=due,
            nombre_beneficiaires=beneficiaires,
            societe_exoneree=exonere
        )
        return tfp

    def extract_foprolos(self, df, declaration_id):
        """Extraire FOPROLOS."""
        base = 0
        due = 0
        beneficiaires = 0
        exonere = False
        # Chercher section
        for idx, row in df.iterrows():
            for cell in row:
                if pd.notna(cell) and 'FOPROLOS' in str(cell):
                    # Chercher ligne avec "Base de la contribution"
                    for j in range(idx, min(idx+10, len(df))):
                        r = df.iloc[j]
                        for col, cell2 in enumerate(r):
                            if pd.notna(cell2) and 'Base de la contribution' in str(cell2):
                                for offset in range(1,5):
                                    if col+offset < len(r) and pd.notna(r[col+offset]):
                                        base = float(r[col+offset]) if isinstance(r[col+offset], (int, float)) else 0
                                        break
                            if pd.notna(cell2) and 'Contribution due' in str(cell2):
                                for offset in range(1,5):
                                    if col+offset < len(r) and pd.notna(r[col+offset]):
                                        due = float(r[col+offset]) if isinstance(r[col+offset], (int, float)) else 0
                                        break
                    break
        if near_zero(base) and near_zero(due):  # tolérance ½ millime — protège contre artefacts Excel
            return None
        nb_benef = self.find_value_by_label(df, 'Nombre des bénéficiaires')
        if nb_benef and nb_benef.isdigit():
            beneficiaires = int(nb_benef)
        exonere_val = self.find_value_by_label(df, 'Société exonérée')
        if exonere_val:
            exonere = exonere_val.strip() in ['1', 'oui', 'Oui']
        fopro = FOPROLOS(
            declaration_id=declaration_id,
            base_contribution=base,
            taux=0.01,
            contribution_due=due,
        )
        return fopro

    def extract_tva(self, df, declaration_id):
        """Extraire la TVA."""
        tva = TVA(declaration_id=declaration_id)
        # Chercher section "Taxe Sur La Valeur Ajoutée"
        in_tva = False
        for idx, row in df.iterrows():
            for cell in row:
                if pd.notna(cell) and 'Taxe Sur La Valeur Ajoutée' in str(cell):
                    in_tva = True
                    break
            if in_tva:
                break
        if not in_tva:
            return None

        # Lire les lignes de chiffre d'affaires
        for j in range(idx+1, min(idx+30, len(df))):
            r = df.iloc[j]
            # On cherche des lignes avec des taux
            for col, cell in enumerate(r):
                if pd.notna(cell) and isinstance(cell, (int, float)):
                    # Vérifier si c'est un taux (0.07, 0.13, etc.)
                    taux_val = cell
                    # Chercher la base à gauche ou à droite
                    # Dans le fichier, la base est souvent dans la même ligne, colonne précédente
                    base = 0
                    for offset in [-1, -2, 1, 2]:
                        if col+offset < len(r) and col+offset >= 0 and pd.notna(r[col+offset]) and isinstance(r[col+offset], (int, float)):
                            base = float(r[col+offset])
                            break
                    if base > 0:
                        tva_obj: Any = tva
                        if abs(taux_val - 0.07) < 0.001:
                            tva_obj.ca_taux_7_base = float(tva_obj.ca_taux_7_base or 0.0) + base
                            tva_obj.ca_taux_7_tva = float(tva_obj.ca_taux_7_tva or 0.0) + base * 0.07
                        elif abs(taux_val - 0.13) < 0.001:
                            tva_obj.ca_taux_13_base = float(tva_obj.ca_taux_13_base or 0.0) + base
                            tva_obj.ca_taux_13_tva = float(tva_obj.ca_taux_13_tva or 0.0) + base * 0.13
                        elif abs(taux_val - 0.19) < 0.001:
                            tva_obj.ca_taux_19_base = float(tva_obj.ca_taux_19_base or 0.0) + base
                            tva_obj.ca_taux_19_tva = float(tva_obj.ca_taux_19_tva or 0.0) + base * 0.19
                        elif abs(taux_val - 0.075) < 0.001:
                            tva_obj.ca_taux_autre_base = float(tva_obj.ca_taux_autre_base or 0.0) + base
                            tva_obj.ca_taux_autre_tva = float(tva_obj.ca_taux_autre_tva or 0.0) + base * 0.075
                        elif abs(taux_val - 0.15) < 0.001:
                            tva_obj.ca_taux_autre_base = float(tva_obj.ca_taux_autre_base or 0.0) + base
                            tva_obj.ca_taux_autre_tva = float(tva_obj.ca_taux_autre_tva or 0.0) + base * 0.15
                        elif abs(taux_val - 0.225) < 0.001:
                            tva_obj.ca_taux_autre_base = float(tva_obj.ca_taux_autre_base or 0.0) + base
                            tva_obj.ca_taux_autre_tva = float(tva_obj.ca_taux_autre_tva or 0.0) + base * 0.225

        # Chercher les achats
        # On va chercher les montants de TVA déductible dans les tableaux
        # Pour simplifier, on utilisera les valeurs du tableau de la feuille DETAILS plus tard
        return tva

    def extract_tcl(self, df, declaration_id):
        """Extraire TCL."""
        assiette = 0
        due = 0
        ir = 0
        min_tcl = 0
        # Chercher section "TCL"
        for idx, row in df.iterrows():
            for cell in row:
                if pd.notna(cell) and 'TCL' in str(cell) and 'caractère industriel' in str(cell):
                    # L'assiette est souvent sur la même ligne que "Chiffre d'affaires brut"
                    for j in range(idx, min(idx+5, len(df))):
                        r = df.iloc[j]
                        for col, cell2 in enumerate(r):
                            if pd.notna(cell2) and 'Chiffre d\'affaires brut' in str(cell2):
                                for offset in range(1,5):
                                    if col+offset < len(r) and pd.notna(r[col+offset]):
                                        assiette = float(r[col+offset]) if isinstance(r[col+offset], (int, float)) else 0
                                        break
                            if pd.notna(cell2) and 'Taxe due' in str(cell2):
                                for offset in range(1,5):
                                    if col+offset < len(r) and pd.notna(r[col+offset]):
                                        due = float(r[col+offset]) if isinstance(r[col+offset], (int, float)) else 0
                                        break
                            if pd.notna(cell2) and 'IR ou IS dû' in str(cell2):
                                for offset in range(1,5):
                                    if col+offset < len(r) and pd.notna(r[col+offset]):
                                        ir = float(r[col+offset]) if isinstance(r[col+offset], (int, float)) else 0
                                        break
                            if pd.notna(cell2) and 'minimum de la TCL' in str(cell2):
                                for offset in range(1,5):
                                    if col+offset < len(r) and pd.notna(r[col+offset]):
                                        min_tcl = float(r[col+offset]) if isinstance(r[col+offset], (int, float)) else 0
                                        break
                    break
        if assiette == 0 and due == 0:
            return None
        restant = due if due > min_tcl else min_tcl
        tcl = TaxesMunicipales(
            declaration_id=declaration_id,
            tcl_base=assiette,
            tcl_taux=0.002,
            tcl_taxe_due=due,
            tcl_ir_is_du=ir,
            tcl_minimum=min_tcl,
            tcl_restant_du=restant,
            total_municipal=restant
        )
        return tcl

    def extract_autres_taxes(self, df, declaration_id):
        """Extraire les autres taxes sur CA (y compris la taxe fonds compensation)."""
        taxes = []
        in_section = False
        start_idx = -1
        for idx, row in df.iterrows():
            for cell in row:
                if pd.notna(cell) and 'Autres taxes sur le chiffre d’affaires' in str(cell):
                    in_section = True
                    break
            if in_section:
                start_idx = idx
                break
        if not in_section or start_idx < 0:
            return taxes

        # On va chercher les lignes avec des libellés de taxes
        code = 1
        for j in range(start_idx+1, len(df)):
            r = df.iloc[j]
            # Si on arrive au Total de la section, on arrête
            if pd.notna(r[0]) and 'Total' in str(r[0]):
                break
            if pd.isna(r[0]):
                continue
            # Chercher un libellé de taxe
            libelle = str(r[0]) if pd.notna(r[0]) else ''
            if libelle and any(key in libelle.lower() for key in ['taxe', 'contribution', 'prélèvement', 'redevance']):
                # Chercher le montant (souvent dans les dernières colonnes)
                montant = 0
                base = 0
                taux = 0
                unite = '%'
                for col in range(len(r)-1, 2, -1):
                    if col < len(r) and pd.notna(r[col]) and isinstance(r[col], (int, float)):
                        montant = float(r[col])
                        break
                # Chercher le taux (colonne avec un nombre décimal)
                for col in range(2, len(r)):
                    if col < len(r) and pd.notna(r[col]) and isinstance(r[col], (int, float)):
                        if r[col] != montant:
                            taux = float(r[col])
                            break
                # Essayer de trouver la base (souvent avant)
                for col in range(1, len(r)):
                    if col < len(r) and pd.notna(r[col]) and isinstance(r[col], (int, float)):
                        if r[col] != taux and r[col] != montant:
                            base = float(r[col])
                            break
                if montant > 0:
                    taxe = AutresTaxesCA(
                        declaration_id=declaration_id,
                        code=code,
                        intitule=libelle[:200],
                        base=base,
                        taux=taux,
                        unite=unite,
                        montant=montant
                    )
                    taxes.append(taxe)
                    code += 1
        return taxes

    def extract_timbre(self, df, declaration_id):
        """Extraire le timbre fiscal."""
        total = 0
        # Chercher section "Droits de timbres fiscaux"
        for idx, row in df.iterrows():
            for cell in row:
                if pd.notna(cell) and 'Droits de timbres fiscaux' in str(cell):
                    # Chercher la ligne avec "Facture" et le montant
                    for j in range(idx+1, min(idx+20, len(df))):
                        r = df.iloc[j]
                        for col, cell2 in enumerate(r):
                            if pd.notna(cell2) and 'Facture' in str(cell2):
                                # Chercher le montant dans les colonnes suivantes
                                for offset in range(1,5):
                                    if col+offset < len(r) and pd.notna(r[col+offset]) and isinstance(r[col+offset], (int, float)):
                                        total += float(r[col+offset])
                                        break
                    break
        if near_zero(total):  # tolérance ½ millime — protège contre artefacts Excel float
            return None
        timbre = TimbreFiscal(
            declaration_id=declaration_id,
            numero_societe=0,
            nature_piece="Facture",
            nombre_pieces=1,
            taxe_due=total
        )
        return timbre

    def import_factures_details(self, filepath, declaration_id):
        """Importer les factures depuis la feuille DETAILS."""
        try:
            df_details = pd.read_excel(filepath, sheet_name='DETAILS', header=None)
        except Exception:
            logger.warning("Pas de feuille DETAILS")
            return

        # Parcourir les différents tableaux
        # Tableaux d'achat
        self.import_factures_achat(df_details, declaration_id)
        # Tableau des ventes
        self.import_factures_vente(df_details, declaration_id)

    def import_factures_achat(self, df, declaration_id):
        """Importer les factures d'achat à partir des tableaux de la feuille DETAILS."""
        # Il y a plusieurs tableaux : immobilisations, équipements locaux, équipements importés, autres locaux, autres importés
        sections = [
            ('immobilisations', 'ACQUISITION D\'IMMOBILISATIONS'),
            ('equipements_locaux', 'ACQUISITION D\'EQUIPEMENTS LOCAUX'),
            ('equipements_importes', 'ACQUISITION D\'EQUIPEMENTS IMPORTES'),
            ('autres_locaux', 'AUTRES ACHATS LOCAUX'),
            ('autres_importes', 'AUTRES ACHATS IMPORTES')
        ]
        for type_achat, keyword in sections:
            self._import_factures_achat_table(df, declaration_id, type_achat, keyword)

    def _import_factures_achat_table(self, df, declaration_id, type_achat, keyword):
        """Importer un tableau spécifique d'achat."""
        start_idx = None
        for idx, row in df.iterrows():
            for cell in row:
                if pd.notna(cell) and keyword in str(cell):
                    start_idx = idx
                    break
            if start_idx:
                break
        if not start_idx:
            return

        # Chercher la ligne d'en-tête (avec les noms de colonnes)
        header_idx = None
        for j in range(start_idx+1, min(start_idx+10, len(df))):
            r = df.iloc[j]
            # L'en-tête contient généralement "ORDRE", "FOURNISSEURS", etc.
            if pd.notna(r[0]) and 'ORDRE' in str(r[0]):
                header_idx = j
                break
        if not header_idx:
            return

        # Lire les lignes de données
        for j in range(header_idx+1, len(df)):
            row = df.iloc[j]
            if pd.isna(row[0]) or (pd.notna(row[0]) and 'TOTAL' in str(row[0]).upper()):
                break
            try:
                ordre = int(row[0]) if pd.notna(row[0]) else 0
                fournisseur = row[1] if len(row) > 1 and pd.notna(row[1]) else ''
                facture_numero = row[2] if len(row) > 2 and pd.notna(row[2]) else ''
                date_str = row[3] if len(row) > 3 and pd.notna(row[3]) else ''
                date_facture = None
                if date_str:
                    try:
                        date_facture = pd.to_datetime(date_str).date()
                    except (ValueError, TypeError):
                        pass  # Format de date non reconnu

                # Bases et TVA
                base_0 = row[4] if len(row) > 4 and pd.notna(row[4]) else 0
                base_exonere = row[5] if len(row) > 5 and pd.notna(row[5]) else 0
                base_7 = row[6] if len(row) > 6 and pd.notna(row[6]) else 0
                tva_7 = row[7] if len(row) > 7 and pd.notna(row[7]) else 0
                base_13 = row[8] if len(row) > 8 and pd.notna(row[8]) else 0
                tva_13 = row[9] if len(row) > 9 and pd.notna(row[9]) else 0
                base_19 = row[10] if len(row) > 10 and pd.notna(row[10]) else 0
                tva_19 = row[11] if len(row) > 11 and pd.notna(row[11]) else 0
                total_ht = row[12] if len(row) > 12 and pd.notna(row[12]) else 0
                total_tva = row[13] if len(row) > 13 and pd.notna(row[13]) else 0
                timbre = row[14] if len(row) > 14 and pd.notna(row[14]) else 0
                total_ttc = row[15] if len(row) > 15 and pd.notna(row[15]) else 0

                # Convertir en float si nécessaire
                base_7 = float(base_7) if base_7 else 0
                tva_7 = float(tva_7) if tva_7 else 0
                base_13 = float(base_13) if base_13 else 0
                tva_13 = float(tva_13) if tva_13 else 0
                base_19 = float(base_19) if base_19 else 0
                tva_19 = float(tva_19) if tva_19 else 0
                total_ht = float(total_ht) if total_ht else 0
                total_tva = float(total_tva) if total_tva else 0
                timbre = float(timbre) if timbre else 0
                total_ttc = float(total_ttc) if total_ttc else 0

                decl_for_soc = self.session.get(DeclarationMensuelle, declaration_id)
                soc_id_imp = decl_for_soc.societe_id if decl_for_soc else None
                facture = FactureAchat(
                    societe_id=soc_id_imp,
                    declaration_id=declaration_id,
                    ordre=ordre,
                    fournisseur=fournisseur,
                    facture_numero=facture_numero,
                    date_facture=date_facture,
                    base_0=round(float(base_0 or 0) + float(base_exonere or 0), 3),
                    is_exonere=bool(float(base_exonere or 0) > 0),
                    base_7=base_7,
                    tva_7=tva_7,
                    base_13=base_13,
                    tva_13=tva_13,
                    base_19=base_19,
                    tva_19=tva_19,
                    total_ht=total_ht,
                    total_tva=total_tva,
                    timbre=timbre,
                    total_ttc=total_ttc,
                    type_achat=type_achat
                )
                self.session.add(facture)
            except Exception as e:
                logger.exception(f"Erreur lors de l'import d'une facture d'achat: {e}")

    # ── Mapping déclaratif colonnes → champ (format standard + technique) ────────
    _COL_MAP_RULES = [
        # (champ, [valeurs_exactes], [sous_chaines_recherchees])
        ("ordre",          ["ORDRE"],                  []),
        ("client",         ["CLIENT", "RAIS", "CODCLI"], ["NOM DU CLIENT"]),
        ("numero",         ["NUMFAC"],                 ["FACTURE"]),
        ("date",           ["DATFAC"],                 []),
        ("typfac",         ["TYPFAC"],                 ["TYP FAC", "TYPE FAC"]),
        ("timbre",         ["TIMBRE"],                 []),
        ("fodec",          ["FODEC", "FODEC_"],        []),
        ("base_fodec",     [],                         ["BASE FODEC"]),
        ("ventes_suspens", [],                         ["V_SUSPENS", "VENTES SUSPEN"]),
        ("ventes_export",  [],                         ["EXPORT"]),
        # Codes techniques
        ("base_7",   ["BAS007"], []),    ("tva_7",   ["TVA007"], []),
        ("base_13",  ["BAS013"], []),    ("tva_13",  ["TVA013"], []),
        ("base_19",  ["BAS019", "19"], []), ("tva_19", ["TVA019"], []),
        ("base_0",   ["BAS000"], []),
        ("total_ht",  ["TOTALT"], ["TOTAL HT"]),
        ("total_ttc", ["TOTALC"], ["TOTAL TTC"]),
        ("total_tva", [],         ["TOTAL TVA"]),
        # Taux flexibles base / tva
        ("base_7",   [], ["7% BASE"]),    ("tva_7",   [], ["7% TVA"]),
        ("base_7_5", [], ["7.5% BASE"]),  ("tva_7_5", [], ["7.5% TVA"]),
        ("base_13",  [], ["13% BASE"]),   ("tva_13",  [], ["13% TVA"]),
        ("base_15",  [], ["15% BASE"]),   ("tva_15",  [], ["15% TVA"]),
        ("base_19",  [], ["19% BASE"]),   ("tva_19",  [], ["TVA 19%", "19% TVA"]),
        ("base_22_5",[], ["22.5% BASE"]), ("tva_22_5",[], ["22.5% TVA"]),
    ]

    # Valeurs typfac qui correspondent à des factures d'avoir
    _AVOIR_TYPFAC = {"AC", "AVOIR", "AV", "A"}

    @staticmethod
    def _col_field(s, existing):
        """Retourne le champ correspondant a la valeur de cellule s, ou None.

        Args:
            s:        Valeur de cellule normalisee (upper + strip).
            existing: Mapping deja construit pour eviter les ecrasements.
        """
        for field, exacts, substrings in ExcelImporter._COL_MAP_RULES:
            if field in existing and field != "client":
                continue
            if s in exacts or any(sub in s for sub in substrings):
                return field
        return None

    @staticmethod
    def _detect_vente_header(df):
        """Detecte la ligne d'en-tete et construit le mapping colonnes vers index.

        Supporte les formats standard (ORDRE/FACTURE/CLIENT) et technique
        (DATFAC/NUMFAC/BASxxx). Delegue la classification des colonnes
        a _col_field() via la table declarative _COL_MAP_RULES.

        Args:
            df: DataFrame pandas (feuille Excel brute).

        Returns:
            (header_idx, col_map) si trouve, None sinon.
        """
        for idx, row in df.iterrows():
            row_vals = [str(c).upper().strip() for c in row if pd.notna(c)]
            row_str  = " ".join(row_vals)
            is_standard  = "ORDRE" in row_vals or ("FACTURE" in row_str and "CLIENT" in row_str)
            is_technical = "DATFAC" in row_vals or "NUMFAC" in row_vals or "BAS019" in row_vals
            if not (is_standard or is_technical):
                continue
            col_map = {}
            for i, val in enumerate(row):
                if pd.isna(val):
                    continue
                field = ExcelImporter._col_field(str(val).upper().strip(), col_map)
                if field:
                    col_map[field] = i
            if "numero" in col_map or "client" in col_map:
                return idx, col_map
        return None

    @staticmethod
    def _parse_vente_row(row, col_map: dict) -> tuple[int, dict] | None:
        """Parse une ligne de données facture vente.
        Retourne (ordre, kwargs_facture) ou None si ligne à ignorer.
        """
        def get_float(key: str, default: float = 0.0) -> float:
            """Retourne float."""
            idx = col_map.get(key)
            if idx is None or idx >= len(row):
                return default
            val = row[idx]
            if pd.isna(val):
                return default
            try:
                return float(val)
            except (ValueError, TypeError):
                return default

        def get_str(key: str, default: str = "") -> str:
            """Retourne str."""
            idx = col_map.get(key)
            if idx is None or idx >= len(row):
                return default
            val = row[idx]
            if pd.isna(val):
                return default
            return str(val).strip()

        ordre_idx = col_map.get('ordre')
        if ordre_idx is not None:
            o_val = row[ordre_idx]
            if pd.isna(o_val) or str(o_val).strip() == '' or 'TOTAL' in str(o_val).upper():
                return None
            try:
                ordre = int(float(o_val))
            except (ValueError, TypeError):
                return None
        else:
            num_val = get_str('numero', '')
            if not num_val or 'TOTAL' in num_val.upper():
                return None
            ordre = 0

        # Détecter le type de facture depuis la colonne typfac
        typfac_idx = col_map.get('typfac')
        type_facture = 'Normal'
        if typfac_idx is not None and typfac_idx < len(row):
            typfac_val = row[typfac_idx]
            if pd.notna(typfac_val) and str(typfac_val).strip().upper() in ExcelImporter._AVOIR_TYPFAC:
                type_facture = 'Avoir'

        is_avoir = (type_facture == 'Avoir')
        sign = -1 if is_avoir else 1

        # Pour les avoirs : montants négatifs sauf timbre (toujours positif)
        timbre_val = abs(get_float('timbre'))  # timbre toujours positif
        return ordre, dict(
            client=get_str('client')[:200],
            facture_numero=get_str('numero')[:100],
            type_facture=type_facture,
            timbre=timbre_val,
            base_fodec=sign * abs(get_float('base_fodec')),   fodec=sign * abs(get_float('fodec')),
            ventes_suspens=sign * abs(get_float('ventes_suspens')), ventes_export=sign * abs(get_float('ventes_export')),
            base_7=sign * abs(get_float('base_7')),     tva_7=sign * abs(get_float('tva_7')),
            base_7_5=sign * abs(get_float('base_7_5')), tva_7_5=sign * abs(get_float('tva_7_5')),
            base_13=sign * abs(get_float('base_13')),   tva_13=sign * abs(get_float('tva_13')),
            base_15=sign * abs(get_float('base_15')),   tva_15=sign * abs(get_float('tva_15')),
            base_19=sign * abs(get_float('base_19')),   tva_19=sign * abs(get_float('tva_19')),
            base_22_5=sign * abs(get_float('base_22_5')), tva_22_5=sign * abs(get_float('tva_22_5')),
            total_ht=sign * abs(get_float('total_ht')),
            total_tva=sign * abs(get_float('total_tva')),
            total_ttc=sign * abs(get_float('total_ttc')),
        )

    def import_factures_vente(self, df, declaration_id) -> int:
        """Importer les factures de vente (mapping dynamique standard + technique)."""
        result = self._detect_vente_header(df)
        if result is None:
            logger.warning("❌ Impossible de trouver l'en-tête des factures de vente.")
            return 0

        header_idx, col_map = result
        logger.info(f"📍 En-tête trouvé à la ligne {header_idx}. Mapping: {col_map}")

        decl_for_soc_v = self.session.get(DeclarationMensuelle, declaration_id)
        soc_id_v = decl_for_soc_v.societe_id if decl_for_soc_v else None
        nb_imported = 0
        for j in range(header_idx + 1, len(df)):
            parsed = self._parse_vente_row(df.iloc[j], col_map)
            if parsed is None:
                continue
            ordre, kwargs = parsed
            if not ordre or ordre <= 0:
                ordre = nb_imported + 1
            try:
                self.session.add(FactureVente(
                    societe_id=soc_id_v, declaration_id=declaration_id, ordre=ordre, **kwargs))
                nb_imported += 1
            except Exception as e:
                logger.debug(f"Erreur ligne {j}: {e}")
        return nb_imported

    def import_classeur1_ventes(self, filepath, declaration_id):
        """Importer les factures de vente depuis un fichier Classeur1.xlsx autonome.
        
        Le fichier a deux feuilles :
        - Feuil1 : lignes de TVA (NumFac, TypFac, CodTva, TauxTva, Assiette, Montant, MntFodec)
        - Feuil2 : données factures (numfac, datfac, raisoc, smhtb, smhtn, smtva, smfodec, valtimbre, mntbon...)
        """
        try:
            logger.info(f"🚀 Début import Classeur1 (ventes) : {filepath}")
            
            xls = pd.ExcelFile(filepath)
            sheet_names = xls.sheet_names
            logger.info(f"Feuilles trouvées : {sheet_names}")
            
            # ── Récupérer le societe_id depuis la déclaration ────────────
            from models import DeclarationMensuelle, StatutDeclaration
            decl = self.session.query(DeclarationMensuelle).filter_by(id=declaration_id).first()
            if not decl:
                logger.error(f"Déclaration {declaration_id} introuvable.")
                return {'nb_imported': 0, 'nb_errors': 1, 'error': 'Déclaration introuvable'}
            if decl.statut in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
                return {'nb_imported': 0, 'nb_errors': 1, 'error': f'Déclaration verrouillée ({decl.statut.value})'}
            societe_id = decl.societe_id
            
            # ── Stratégie 1 : Format Classeur1 avec Feuil1 (TVA) + Feuil2 (factures) ──
            df_tva = None   # Feuil1 : lignes de TVA
            df_fac = None   # Feuil2 : données factures
            
            for sn in sheet_names:
                df_tmp = pd.read_excel(xls, sheet_name=sn, header=0)
                cols_upper = [str(c).upper().strip() for c in df_tmp.columns]
                
                if 'NUMFAC' in cols_upper and 'TAUXTVA' in cols_upper and 'ASSIETTE' in cols_upper:
                    df_tva = df_tmp
                    logger.info(f"📋 Feuille TVA détectée : '{sn}' ({len(df_tmp)} lignes)")
                elif 'NUMFAC' in cols_upper and ('RAISOC' in cols_upper or 'DATFAC' in cols_upper):
                    df_fac = df_tmp
                    logger.info(f"📋 Feuille Factures détectée : '{sn}' ({len(df_tmp)} lignes)")
            
            if df_fac is not None:
                total_imported = self._import_classeur1_feuil2(df_fac, df_tva, declaration_id, societe_id)
            elif df_tva is not None:
                total_imported = self._import_classeur1_feuil1_only(df_tva, declaration_id, societe_id)
            else:
                # Fallback : essayer l'ancien format (en-têtes textuels)
                logger.info("Aucun format Classeur1 détecté, tentative avec l'ancien format...")
                total_imported = 0
                for sn in sheet_names:
                    df = pd.read_excel(xls, sheet_name=sn, header=None)
                    if df.empty:
                        continue
                    nb = self.import_factures_vente(df, declaration_id)
                    if nb > 0:
                        total_imported += nb
                        logger.info(f"✅ {nb} factures trouvées dans '{sn}' (ancien format)")
            
            if total_imported > 0:
                self.session.flush()
                try:
                    from import_factures_simple_qt import synchroniser_declaration_apres_import_factures
                    synchroniser_declaration_apres_import_factures(self.session, declaration_id, mode="vente")
                except Exception as e_sync:
                    logger.warning(f"Synchronisation déclaration après import Classeur1 ignorée : {e_sync}")
                decl.calculate_total()
                self.session.commit()
                logger.info(f"🎯 Import terminé avec succès : {total_imported} factures ajoutées.")
            else:
                logger.warning("❌ Aucune facture n'a pu être extraite du fichier.")
            
            return {
                'nb_imported': total_imported,
                'nb_errors': 0 if total_imported > 0 else 1
            }
        except Exception as e:
            logger.error(f"Erreur critique import Classeur1: {e}", exc_info=True)
            self.session.rollback()
            return {'nb_imported': 0, 'nb_errors': 1, 'error': str(e)}
    
    def _import_classeur1_feuil2(self, df_fac, df_tva, declaration_id, societe_id):
        """Import principal depuis Feuil2 (factures complètes) + Feuil1 (détail TVA).
        
        Feuil2 colonnes : numfac, typfac, datfac, codcli, raisoc, smhtb, smhtn,
                          smtva, smfodec, valtimbre, mntbon, timbre, tauxfodec...
        Feuil1 colonnes : NumFac, CodTva, TauxTva, Assiette, Montant, MntFodec
        """
        nb_imported = 0
        
        # Normaliser les noms de colonnes en minuscules
        df_fac.columns = [str(c).lower().strip() for c in df_fac.columns]
        
        # Construire un index TVA par NumFac si Feuil1 disponible
        tva_by_fac = {}
        if df_tva is not None:
            df_tva.columns = [str(c).lower().strip() for c in df_tva.columns]
            for _, row in df_tva.iterrows():
                numfac = str(row.get('numfac', '')).strip()
                _t_raw = float(row.get('tauxtva', 0) or 0)
                taux = round(_t_raw * 100.0, 2) if (0.0 < _t_raw < 1.0) else round(_t_raw, 2)
                assiette = float(row.get('assiette', 0) or 0)
                montant = float(row.get('montant', 0) or 0)
                fodec = float(row.get('mntfodec', 0) or 0)
                
                if numfac not in tva_by_fac:
                    tva_by_fac[numfac] = {}
                
                if taux not in tva_by_fac[numfac]:
                    tva_by_fac[numfac][taux] = {'base': 0.0, 'tva': 0.0, 'fodec': 0.0}
                
                tva_by_fac[numfac][taux]['base'] += assiette
                tva_by_fac[numfac][taux]['tva'] += montant
                tva_by_fac[numfac][taux]['fodec'] += fodec
        
        for idx, row in df_fac.iterrows():
            try:
                numfac = str(row.get('numfac', '')).strip()
                if not numfac or numfac == 'nan':
                    continue
                
                # Détecter le type de facture depuis la colonne typfac
                # FT / FC = facture normale, AC = facture d'avoir
                typfac_raw = str(row.get('typfac', '') or '').strip().upper()
                type_facture = 'Avoir' if typfac_raw in ExcelImporter._AVOIR_TYPFAC else 'Normal'
                is_avoir = (type_facture == 'Avoir')
                sign = -1 if is_avoir else 1
                
                # Date
                date_facture = None
                datfac_val = row.get('datfac')
                if pd.notna(datfac_val):
                    try:
                        date_facture = pd.to_datetime(datfac_val)
                    except (ValueError, TypeError):
                        pass  # Format de date non reconnu
                
                client = str(row.get('raisoc', '') or row.get('codcli', '') or '').strip()[:200]
                # Timbre : toujours positif (s'additionne même pour les avoirs)
                timbre_val = abs(float(row.get('valtimbre', 0) or row.get('timbre', 0) or 0))
                fodec_val = sign * abs(float(row.get('smfodec', 0) or 0))
                total_ht = sign * abs(float(row.get('smhtn', 0) or row.get('smhtb', 0) or 0))
                total_tva = sign * abs(float(row.get('smtva', 0) or 0))
                total_ttc = sign * abs(float(row.get('mntbon', 0) or 0))
                
                # Ventilation TVA depuis Feuil1
                base_7 = 0.0; tva_7_val = 0.0
                base_13 = 0.0; tva_13_val = 0.0
                base_19 = 0.0; tva_19_val = 0.0
                base_7_5 = 0.0; tva_7_5_val = 0.0
                base_15 = 0.0; tva_15_val = 0.0
                base_22_5 = 0.0; tva_22_5_val = 0.0
                base_fodec = 0.0
                ventes_export = 0.0
                ventes_suspens = 0.0
                
                if numfac in tva_by_fac:
                    for taux, vals in tva_by_fac[numfac].items():
                        if abs(taux - 7.0) < 0.05:
                            base_7 = sign * abs(vals['base'])
                            tva_7_val = sign * abs(vals['tva'])
                        elif abs(taux - 13.0) < 0.05:
                            base_13 = sign * abs(vals['base'])
                            tva_13_val = sign * abs(vals['tva'])
                        elif abs(taux - 19.0) < 0.05:
                            base_19 = sign * abs(vals['base'])
                            tva_19_val = sign * abs(vals['tva'])
                        elif abs(taux - 7.5) < 0.05:
                            base_7_5 = sign * abs(vals['base'])
                            tva_7_5_val = sign * abs(vals['tva'])
                        elif abs(taux - 15.0) < 0.05:
                            base_15 = sign * abs(vals['base'])
                            tva_15_val = sign * abs(vals['tva'])
                        elif abs(taux - 22.5) < 0.05:
                            base_22_5 = sign * abs(vals['base'])
                            tva_22_5_val = sign * abs(vals['tva'])
                        elif taux == 0:
                            # TVA 0% = exonéré ou suspension
                            ventes_suspens = sign * abs(vals['base'])
                        
                        if abs(vals.get('fodec', 0)) > 0:
                            base_fodec += sign * abs(vals.get('base', 0))
                else:
                    # Si pas de détail TVA, mettre tout en base_19 par défaut
                    if abs(total_ht) > 0:
                        base_19 = total_ht
                        tva_19_val = total_tva
                
                # Base FODEC (utiliser le total si pas ventilé)
                if base_fodec == 0 and fodec_val != 0:
                    base_fodec = total_ht  # estimation
                
                facture = FactureVente(
                    declaration_id=declaration_id,
                    societe_id=societe_id,
                    ordre=nb_imported + 1,
                    client=client,
                    facture_numero=numfac,
                    date_facture=date_facture,
                    type_facture=type_facture,
                    timbre=timbre_val,
                    base_fodec=base_fodec,
                    fodec=fodec_val,
                    ventes_export=ventes_export,
                    ventes_suspens=ventes_suspens,
                    base_7=base_7,
                    tva_7=tva_7_val,
                    base_13=base_13,
                    tva_13=tva_13_val,
                    base_19=base_19,
                    tva_19=tva_19_val,
                    base_7_5=base_7_5,
                    tva_7_5=tva_7_5_val,
                    base_15=base_15,
                    tva_15=tva_15_val,
                    base_22_5=base_22_5,
                    tva_22_5=tva_22_5_val,
                    total_ht=total_ht,
                    total_tva=total_tva,
                    total_ttc=total_ttc,
                )
                self.session.add(facture)
                nb_imported += 1
            except Exception as e:
                logger.debug(f"Erreur ligne {idx}: {e}")
        
        logger.info(f"📦 {nb_imported} factures importées depuis Feuil2")
        return nb_imported
    
    def _import_classeur1_feuil1_only(self, df_tva, declaration_id, societe_id):
        """Import de secours : uniquement Feuil1 (lignes TVA), groupées par NumFac."""
        nb_imported = 0
        
        df_tva.columns = [str(c).lower().strip() for c in df_tva.columns]
        
        # Grouper par NumFac
        grouped = {}
        for _, row in df_tva.iterrows():
            numfac = str(row.get('numfac', '')).strip()
            if not numfac or numfac == 'nan':
                continue
            if numfac not in grouped:
                grouped[numfac] = []
            grouped[numfac].append(row)
        
        for ordre, (numfac, rows) in enumerate(grouped.items(), start=1):
            try:
                base_7 = 0.0; tva_7_val = 0.0
                base_13 = 0.0; tva_13_val = 0.0
                base_19 = 0.0; tva_19_val = 0.0
                ventes_suspens = 0.0
                total_fodec = 0.0
                total_ht = 0.0
                total_tva = 0.0
                
                type_facture_f1 = "Normal"
                for r in rows:
                    tf_raw = str(r.get('typfac', '') or '').strip().lower()
                    sign_r = -1.0 if ('avoir' in tf_raw or tf_raw == 'a') else 1.0
                    if sign_r < 0:
                        type_facture_f1 = "Avoir"
                    taux_raw = float(r.get('tauxtva', 0) or 0)
                    taux = round(taux_raw * 100.0, 2) if 0.0 < taux_raw < 1.0 else round(taux_raw, 2)
                    assiette = sign_r * abs(float(r.get('assiette', 0) or 0))
                    montant = sign_r * abs(float(r.get('montant', 0) or 0))
                    fodec = sign_r * abs(float(r.get('mntfodec', 0) or 0))
                    
                    total_ht += assiette
                    total_tva += montant
                    total_fodec += fodec
                    
                    if abs(taux - 7.0) < 0.05:
                        base_7 += assiette; tva_7_val += montant
                    elif abs(taux - 13.0) < 0.05:
                        base_13 += assiette; tva_13_val += montant
                    elif abs(taux - 19.0) < 0.05:
                        base_19 += assiette; tva_19_val += montant
                    elif abs(taux) < 0.05:
                        ventes_suspens += assiette
                
                total_ttc = total_ht + total_tva + total_fodec
                
                facture = FactureVente(
                    declaration_id=declaration_id,
                    societe_id=societe_id,
                    ordre=ordre,
                    client='',
                    facture_numero=numfac,
                    type_facture=type_facture_f1,
                    timbre=0,
                    fodec=total_fodec,
                    base_fodec=total_ht if total_fodec > 0 else 0,
                    ventes_suspens=ventes_suspens,
                    base_7=base_7, tva_7=tva_7_val,
                    base_13=base_13, tva_13=tva_13_val,
                    base_19=base_19, tva_19=tva_19_val,
                    total_ht=total_ht,
                    total_tva=total_tva,
                    total_ttc=total_ttc,
                )
                self.session.add(facture)
                nb_imported += 1
            except Exception as e:
                logger.debug(f"Erreur facture {numfac}: {e}")
        
        logger.info(f"📦 {nb_imported} factures importées depuis Feuil1 (TVA seule)")
        return nb_imported


    def import_declaration(self, filepath):
        """Importer une déclaration mensuelle depuis un fichier Excel."""
        try:
            logger.info(f"Traitement du fichier: {filepath}")
            # Lire la feuille DM
            try:
                df = pd.read_excel(filepath, sheet_name='DM', header=None)
            except ValueError:
                df = pd.read_excel(filepath, sheet_name=0, header=None)
                logger.warning("Feuille DM non trouvée, utilisation de la première feuille")

            # Extraire mois et année
            mois_annee = self.extract_code_acte_mois_annee(df)
            mois = mois_annee.get('mois')
            annee = mois_annee.get('annee')
            if not mois or not annee:
                # Fallback sur le nom du fichier
                mois = self.parse_month_from_filename(filepath)
                if not mois:
                    mois = 1
                annee = datetime.now().year
                # Essayer de trouver une année dans le chemin
                parent_dir = os.path.basename(os.path.dirname(filepath))
                year_match = re.search(r'(20\d{2})', parent_dir)
                if year_match:
                    annee = int(year_match.group(1))
                else:
                    year_match = re.search(r'(20\d{2})', os.path.basename(filepath))
                    if year_match:
                        annee = int(year_match.group(1))

            # Extraire infos société
            societe_info = self.extract_societe_info(df)
            identifiant_fiscal = societe_info.get('identifiant_fiscal')
            if not identifiant_fiscal:
                identifiant_fiscal = f"SOCIETE_{mois}_{annee}"

            # Chercher ou créer la société
            societe = self.session.query(Societe).filter_by(identifiant_fiscal=identifiant_fiscal).first()
            if not societe:
                societe = Societe(
                    identifiant_fiscal=identifiant_fiscal,
                    identifiant_tva=societe_info.get('identifiant_tva', ''),
                    code_categorie=societe_info.get('code_categorie', ''),
                    raison_sociale=societe_info.get('raison_sociale', ''),
                    adresse=societe_info.get('adresse', ''),
                    activite=societe_info.get('activite', ''),
                    type_activite=societe_info.get('type_activite', 'autre')
                )
                self.session.add(societe)
                self.session.flush()
                logger.info(f"Nouvelle société créée: {societe.raison_sociale}")

            # Vérifier si la déclaration existe déjà
            declaration = self.session.query(DeclarationMensuelle).filter_by(
                societe_id=societe.id,
                mois=mois,
                annee=annee
            ).first()
            if declaration:
                logger.info(f"Déclaration existante: {mois:02d}/{annee}")
                return declaration

            # Créer la déclaration
            declaration = DeclarationMensuelle(
                societe_id=societe.id,
                mois=mois,
                annee=annee,
                code_acte=mois_annee.get('code_acte', 0),
                numero_etablissement_secondaire="0"
            )
            self.session.add(declaration)
            self.session.flush()

            # Importer les retenues
            retenues = self.extract_retenues(df, declaration.id)
            for r in retenues:
                self.session.add(r)

            # Importer TFP
            tfp = self.extract_tfp(df, declaration.id)
            if tfp:
                self.session.add(tfp)

            # Importer FOPROLOS
            fopro = self.extract_foprolos(df, declaration.id)
            if fopro:
                self.session.add(fopro)

            # Importer TVA
            tva: Any = self.extract_tva(df, declaration.id)
            if tva:
                if not float(tva.total_tva_collectee or 0.0):
                    tva.total_tva_collectee = round(
                        float(tva.ca_taux_7_tva or 0.0)
                        + float(tva.ca_taux_13_tva or 0.0)
                        + float(tva.ca_taux_19_tva or 0.0)
                        + float(tva.ca_taux_autre_tva or 0.0),
                        3,
                    )
                if not float(tva.total_tva_deductible or 0.0):
                    tva.total_tva_deductible = round(
                        float(tva.achats_immobilisations_tva or 0.0)
                        + float(tva.achats_equipements_locaux_tva or 0.0)
                        + float(tva.achats_equipements_importes_tva or 0.0)
                        + float(tva.achats_autres_locaux_tva or 0.0)
                        + float(tva.achats_autres_importes_tva or 0.0),
                        3,
                    )
                if not float(tva.tva_a_payer or 0.0) and not float(tva.montant_restituable or 0.0):
                    tot_c_imp = float(tva.total_tva_collectee or 0.0)
                    tot_d_imp = float(tva.total_tva_deductible or 0.0)
                    rep_imp = float(tva.report_mois_precedent or 0.0)
                    if tot_c_imp > (tot_d_imp + rep_imp):
                        tva.tva_a_payer = round(tot_c_imp - (tot_d_imp + rep_imp), 3)
                        tva.reste_a_payer = tva.tva_a_payer
                        tva.montant_restituable = 0.0
                    else:
                        tva.tva_a_payer = 0.0
                        tva.reste_a_payer = 0.0
                        tva.montant_restituable = round((tot_d_imp + rep_imp) - tot_c_imp, 3)
                self.session.add(tva)

            # Importer TCL
            tcl = self.extract_tcl(df, declaration.id)
            if tcl:
                self.session.add(tcl)

            # Importer autres taxes
            autres_taxes = self.extract_autres_taxes(df, declaration.id)
            for taxe in autres_taxes:
                self.session.add(taxe)

            # Importer timbre
            timbre = self.extract_timbre(df, declaration.id)
            if timbre:
                self.session.add(timbre)

            # Importer les factures détaillées
            self.import_factures_details(filepath, declaration.id)

            self.session.flush()
            declaration.calculate_total()
            self.session.commit()
            logger.info(f"Déclaration importée: {societe.raison_sociale} - {mois:02d}/{annee}")
            return declaration

        except Exception:
            logger.exception(f"Erreur lors de l'import de {filepath}")
            self.session.rollback()
            return None
