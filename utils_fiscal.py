# -*- coding: utf-8 -*-
# utils_fiscal.py
"""
Utilitaires de validation et de formatage fiscal tunisien.
- Clé de contrôle du Matricule Fiscal (Algorithme officiel Modulo 23)
- Validation et parsing des identifiants fiscaux (MF, CIN)
"""

from __future__ import annotations
import re
from typing import Tuple, Optional

# Table des 23 caractères autorisés pour la clé de contrôle (sans I, O, U)
ALPHABET_CLE_MF = "ABCDEFGHJKLMNPQRSTVWXYZ"
COEFFICIENTS_MF = [7, 6, 5, 4, 3, 2, 1]


def calculer_cle_matricule_fiscal(num_7_chiffres: str) -> Optional[str]:
    """
    Calcule la clé de contrôle officielle d'un matricule fiscal tunisien (Modulo 23).
    
    Args:
        num_7_chiffres : Chaîne de 7 chiffres (ex: '1883273' ou '1234567').
        
    Returns:
        La lettre clé majuscule (1 caractère parmi ABCDEFGHJKLMNPQRSTVWXYZ) ou None si invalide.
    """
    clean_num = re.sub(r"\D", "", num_7_chiffres or "")
    if len(clean_num) != 7:
        return None

    somme = sum(int(clean_num[i]) * COEFFICIENTS_MF[i] for i in range(7))
    reste = somme % 23
    return ALPHABET_CLE_MF[reste]


def valider_matricule_fiscal(mf_str: str) -> Tuple[bool, Optional[str], str]:
    """
    Vérifie la validité d'un matricule fiscal tunisien et de sa clé de contrôle.
    
    Formats acceptés :
      - '1234567A'
      - '1234567/A/M/000'
      - '1234567A/A/M/000'
      - '1234567 A'
      
    Returns:
        (est_valide, cle_attendue, message_explicatif)
    """
    if not mf_str:
        return False, None, "Matricule fiscal vide."

    s = mf_str.strip().upper()
    # Recherche des 7 chiffres et de la lettre clé
    # Ex: '1234567/A' ou '1234567A' ou '1234567 A'
    m = re.search(r"(?<!\d)(\d{7})\s*[/ -]?\s*([A-Z])", s)
    if not m:
        # Essayer avec moins de 7 chiffres
        m_short = re.search(r"(\d+)\s*[/ -]?\s*([A-Z])", s)
        if m_short and len(m_short.group(1)) < 7:
            return False, None, f"Le numéro doit comporter 7 chiffres ({len(m_short.group(1))} trouvés)."
        return False, None, "Format invalide. 7 chiffres suivis d'une lettre clé attendus."

    num_7 = m.group(1)
    cle_fournie = m.group(2)
    cle_attendue = calculer_cle_matricule_fiscal(num_7)

    if not cle_attendue:
        return False, None, "Impossible de calculer la clé."

    if cle_fournie == cle_attendue:
        return True, cle_attendue, f"Matricule fiscal valide (Clé '{cle_attendue}' correcte)."
    else:
        return False, cle_attendue, f"Clé incorrecte : '{cle_fournie}' fournie, '{cle_attendue}' attendue."


def parser_matricule_fiscal_complet(mf_str: str) -> dict:
    """
    Décompose un matricule fiscal tunisien en ses composantes :
    numéro, clé, code TVA, catégorie, établissement.
    """
    res = {
        "num": "",
        "cle": "",
        "tva": "A",
        "cat": "M",
        "etab": "000",
        "valide": False,
        "cle_attendue": ""
    }
    if not mf_str:
        return res

    s = mf_str.strip().upper()
    # Format complet : 1234567[A][/|-][A][/|-][M][/|-][000]
    m = re.search(r"(?<!\d)(\d{7})\s*[/ -]?\s*([A-Z])(?:\s*[/ -]?\s*([A-Z]))?(?:\s*[/ -]?\s*([A-Z]))?(?:\s*[/ -]?\s*(\d{3}))?", s)
    if m:
        res["num"] = m.group(1) or ""
        res["cle"] = m.group(2) or ""
        if m.group(3):
            res["tva"] = m.group(3)
        if m.group(4):
            res["cat"] = m.group(4)
        if m.group(5):
            res["etab"] = m.group(5)

        valide, cle_att, _ = valider_matricule_fiscal(s)
        res["valide"] = valide
        res["cle_attendue"] = cle_att or ""
    else:
        # Essayer juste 7 chiffres
        m_num = re.search(r"(?<!\d)(\d{7})(?!\d)", s)
        if m_num:
            res["num"] = m_num.group(1)
            res["cle"] = calculer_cle_matricule_fiscal(res["num"]) or ""
            res["valide"] = True
            res["cle_attendue"] = res["cle"]

    return res


def formater_matricule_fiscal(num_7: str, cle: str, tva: str = "A", cat: str = "M", etab: str = "000") -> str:
    """
    Reconstitue le matricule fiscal tunisien standard au format officiel :
    7chiffresCle/TVA/Catégorie/Établissement (ex: '1234567A/A/M/000').
    """
    n = re.sub(r"\D", "", num_7 or "").zfill(7)[-7:] if num_7 else ""
    c = (cle or "").strip().upper()
    t = (tva or "A").strip().upper()
    k = (cat or "M").strip().upper()
    e = re.sub(r"\D", "", etab or "000").zfill(3)[-3:]

    if n and c:
        return f"{n}{c}/{t}/{k}/{e}"
    elif n:
        return n
    return ""


def active_declarations_for_year(
    session,
    societe_id: int,
    annee: int,
    max_mois: int = 12,
) -> dict[int, int]:
    """Retourne `{declaration_id: mois}` pour la seule déclaration active par mois (1..max_mois).

    Lorsqu'un mois possède à la fois une déclaration spontanée et une (ou plusieurs)
    rectificative(s), seule la rectificative de plus haut rang est retenue, évitant
    tout double comptage dans les cumuls annuels (Résultat, Marge, Dashboard, IS/IRPP).
    """
    from sqlalchemy import or_
    from models import DeclarationMensuelle, StatutDeclaration, TypeDeclaration

    decls = (
        session.query(DeclarationMensuelle)
        .filter(
            DeclarationMensuelle.societe_id == societe_id,
            DeclarationMensuelle.annee == annee,
            DeclarationMensuelle.mois <= max_mois,
            or_(
                DeclarationMensuelle.statut.is_(None),
                DeclarationMensuelle.statut != StatutDeclaration.ANNULEE,
            ),
        )
        .all()
    )
    by_month: dict[int, tuple[tuple[int, int, int], int]] = {}
    for d in decls:
        m = int(d.mois or 0)
        is_rect = 1 if d.type_declaration == TypeDeclaration.RECTIFICATIVE else 0
        num_rect = int(d.numero_rectification or 0)
        rank = (is_rect, num_rect, int(d.id or 0))
        prev = by_month.get(m)
        if prev is None or rank > prev[0]:
            by_month[m] = (rank, int(d.id))
    return {pair[1]: m for m, pair in sorted(by_month.items())}
