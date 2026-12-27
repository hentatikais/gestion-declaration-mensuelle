#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
dec_employeur_pdf.py
====================
Module complet **Déclaration Employeur Annuelle (Tunisie — Art. 55 Code IRPP/IS)** :

1. **Agrégation annuelle consolidée** (`charger_declaration_employeur_annuelle`) :
   - Cumule toutes les déclarations mensuelles de l'exercice (mois 1 à 12).
   - Consolide l'Annexe I (Salaires) depuis `PaieMensuelle` (Brut, CNSS, Imposable,
     IRPP + CSS fusionnés par salarié) avec repli automatique sur `RetenueDetail` (codes 1/2/3).
   - Agrège les bénéficiaires des Annexes II à VII par `(CIN/IF, nom, code)` sur l'année
     en excluant les certificats `statut_tej == 'Annulé'`.
   - Calcule les écarts de cohérence entre `RetenueSource` (global) et `RetenueDetail`.

2. **Éditions & Exports** :
   - **Template officiel `DEC_EMPL_2022.pdf`** (`DecEmployeurPDF.generate_annuelle`) avec
     police TrueType arabe et clonage automatique des pages d'annexe si > 25 lignes.
   - **État PDF Complet** (`generer_rapport_declaration_employeur_pdf`) : récapitulatif +
     Annexes I à VII intégrales sans troncature, aperçu et impression directe.
   - **Support Magnétique DGI** (`exporter_support_magnetique_dgi`) : fichiers texte
     `ANXEMP_1..7` + `RECAP` (format fixe DGI en millimes) + CSV de contrôle Excel.

3. **Dialogue PySide6** (`DecEmployeurDialog`) : choix d'exercice, KPIs de contrôle,
   prévisualisation par code et par annexe, impression et exports.
"""
from __future__ import annotations

import csv
import io
import logging
import os
import re
import sys
import tempfile
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, TypedDict

from constants import CODES_RETENUES
from msgbox_qt import styled_critical, styled_info, styled_warning

logger = logging.getLogger(__name__)

try:
    import arabic_reshaper  # type: ignore[import-untyped]
    from bidi.algorithm import get_display  # type: ignore[import-untyped]
    ARABIC_SUPPORT = True
except ImportError:
    ARABIC_SUPPORT = False


def _resource(rel: str) -> str:
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
    return str(base / rel)


TEMPLATE_PATH = _resource("templates/DEC_EMPL_2022.pdf")

# ── Coordonnées page 1 (mesurées exactement sur DEC_EMPL_2022.pdf via PyMuPDF) ─
P1_ANNEE_CX   = [37.75, 56.40, 75.10, 93.75]  # 4 cases année (y=93.2..111.2)
P1_ANNEE_TOP  = 104.5
P1_CODE_DECL  = (168.45, 104.5)               # case رمز التصريح (0 = تلقائي)
P1_MF_CX      = [225.0, 245.3, 265.5, 285.8, 306.0, 326.2, 346.4, 366.6]  # 8 cases المعرف الجبائي
P1_MF_TVA_CX  = 149.9                         # رمز الأداء على القيمة المضافة
P1_MF_CAT_CX  = 56.5                          # رمز الصنف
P1_MF_TOP     = 144.5                         # y centre cases MF (y=133.1..151.5)
P1_NOM_X, P1_NOM_Y = 432.0, 161.5             # الاسم واللقب أو الاسم الاجتماعي (aligné à droite)
P1_ADR_X, P1_ADR_Y = 450.0, 175.5             # العنوان أو المقر الاجتماعي (aligné à droite)
P1_CP_CX      = [37.75, 56.40, 75.10, 93.75]  # 4 cases الترقيم البريدي (y=191.3..209.3)
P1_CP_TOP     = 202.5
P1_INFO_OUI   = (346.0, 221.0)                # case نعم (هل يستعمل المصرح الإعلامية)
P1_ANNEXE_TOP = 295.8                         # cases الملاحق المصاحبة لهذا التصريح (I..VII)
P1_ANNEXE_CX  = {1: 412.2, 2: 355.0, 3: 296.5, 4: 239.6, 5: 183.5, 6: 123.8, 7: 60.8}
# Compatibilité éditeur de coordonnées
P1_MOIS_CX    = [37.75, 56.40]
P1_MOIS_TOP   = 202.5
P1_IF_X, P1_IF_Y = 225.0, 144.5
P1_CP_X, P1_CP_Y = 37.75, 202.5

# ── Coordonnées pages 1-3 (tableau récapitulatif) ───────────────────────────
P1_X_MONT = 114.0   # x_right colonne مبلغ الخصم (page 1)
P1_X_BASE = 310.0   # x_right colonne أساس الخصم (page 1)
P2_X_MONT = 105.0   # x_right colonne مبلغ الخصم (page 2)
P2_X_BASE = 304.0   # x_right colonne أساس الخصم (page 2)
P3_X_MONT = 95.0    # x_right colonne مبلغ الخصم (page 3)
P3_X_BASE = 315.0   # x_right colonne أساس الخصم (page 3)

# Mapping code interne → (page, top_montant, top_base) mesuré sur les pointillés exacts
CODE_TO_ROW: Dict[int, Tuple[int, float, float]] = {
    # Page 1 — DGI §1-9 (de haut en bas : y_top croissant)
    1:  (1, 345.2, 345.2),   # §1 Salaires régime commun
    2:  (1, 370.8, 370.8),   # §2 Salaires étrangers (20%)
    3:  (1, 398.8, 398.8),   # §3 CSS sur salaires
    4:  (1, 459.7, 459.7),   # §4 Commissions/Loyers PP résidents (10%)
    5:  (1, 474.8, 474.8),   # §4 Commissions/Loyers PM résidents (10%)
    6:  (1, 505.2, 506.2),   # §4 Commissions/Loyers PP non-résidents (15%)
    7:  (1, 520.3, 521.5),   # §4 Commissions/Loyers PM non-résidents (15%)
    8:  (1, 551.7, 555.4),   # §5 Honoraires PP non réels (10%)
    9:  (1, 606.8, 606.8),   # §6 Honoraires PM / PP réels (3%)
    10: (1, 626.6, 626.6),   # §7 Artistes et créateurs (5%)
    11: (1, 651.1, 651.1),   # §8 Loyers d'hôtels (5%)
    12: (1, 670.8, 670.7),   # §9 Rémunérations efficacité des services (10%)
    # Page 2 — DGI §10-17
    13: (2, 33.6,  33.6),    # §10 Dépôts d'épargne (20%)
    14: (2, 99.1,  99.1),    # §11 Autres RCM résidents PP (20%)
    15: (2, 114.1, 114.1),   # §11 Autres RCM résidents PM (20%)
    16: (2, 139.5, 140.5),   # §11 Autres RCM non-résidents PP (20%)
    17: (2, 153.3, 154.3),   # §11 Autres RCM non-résidents PM (20%)
    18: (2, 201.5, 201.5),   # §12 Dividendes PP résidentes (10%)
    19: (2, 255.6, 254.7),   # §12 Dividendes PM / non-résidents (10%)
    20: (2, 268.2, 267.3),   # §13 Jetons de présence résidents PP (20%)
    21: (2, 292.4, 294.9),   # §13 Jetons de présence résidents PM (20%)
    22: (2, 305.1, 307.5),   # §13 Jetons de présence non-résidents PP (20%)
    23: (2, 331.5, 331.5),   # §13 Jetons de présence non-résidents PM (20%)
    24: (2, 358.0, 358.0),   # §14 Travail temporaire / occasionnel (15%)
    25: (2, 409.9, 409.9),   # §15 Intérêts prêts banques non-résidentes (10%)
    26: (2, 435.1, 438.5),   # §16 Cession immobilière résidents (2,5%)
    27: (2, 473.1, 476.5),   # §16 Cession immobilière non-résidents PP (2,5%)
    28: (2, 473.1, 476.5),   # §16 Cession immobilière non-résidents PM (10%)
    29: (2, 537.4, 537.4),   # §17 Achats >= 1000 DT (IS 15% → 1%)
    30: (2, 559.3, 559.3),   # §17 Achats >= 1000 DT (IS 10% → 0,5%)
    31: (2, 574.3, 574.3),   # §17 Achats >= 1000 DT (indiv 2/3 → 0,5%)
    32: (2, 594.0, 594.0),   # §17 Achats >= 1000 DT (autres → 1,5%)
    # Page 3 — DGI §18-28
    33: (3, 55.2,  52.9),
    34: (3, 80.5,  77.0),
    35: (3, 105.7, 98.9),
    36: (3, 159.9, 162.1),
    37: (3, 174.7, 177.0),
    38: (3, 227.7, 229.9),
    40: (3, 301.3, 302.5),
    41: (3, 316.3, 317.5),
    42: (3, 359.8, 360.9),
    43: (3, 373.6, 373.5),
    44: (3, 411.1, 408.8),
    45: (3, 442.2, 442.2),
    46: (3, 457.2, 457.2),
    48: (3, 487.1, 483.7),
    49: (3, 534.2, 534.2),
}


class AnnexePageConfig(TypedDict):
    nom: float
    cin: float
    code: float
    base: float
    montant: float
    rows: list[float]


ANNEXE_PAGE_MAP: dict[int, AnnexePageConfig] = {
    5:  {"nom": 209.0, "cin": 301.0, "code": 443.0, "base": 509.0, "montant": 549.0,
         "rows": [176.8, 198.0, 219.1, 240.4, 261.5, 282.7, 304.0, 325.1, 346.4, 367.6,
                  388.7, 410.0, 431.2, 452.3, 473.6, 494.8, 516.0, 537.2, 558.4, 579.5,
                  600.8, 622.0, 643.2, 664.4, 685.7]},
    6:  {"nom": 211.0, "cin": 273.0, "code": 378.0, "base": 434.0, "montant": 498.0,
         "rows": [184.5, 205.2, 226.5, 247.7, 268.8, 290.1, 311.3, 332.4, 353.7, 374.9,
                  396.0, 417.3, 438.4, 459.6, 480.9, 502.0, 523.3, 544.5, 565.6, 586.9,
                  608.1, 629.2, 650.5, 671.7]},
    8:  {"nom": 56.0, "cin": 203.0, "code": 283.0, "base": 410.0, "montant": 531.0,
         "rows": [233.1, 254.9, 276.3, 298.0, 319.4, 340.4, 361.5, 383.1, 403.5, 425.0,
                  446.0, 467.5, 489.0, 510.6, 532.3, 553.3, 574.8, 596.3, 617.7, 639.2,
                  660.7, 682.3]},
    9:  {"nom": 164.0, "cin": 206.0, "code": 291.0, "base": 376.0, "montant": 426.0,
         "rows": [191.4, 209.8, 228.1, 246.5, 264.9, 283.2, 301.6, 320.0, 338.3, 356.7,
                  375.0, 393.3, 411.6, 430.0, 448.4, 466.7, 485.1, 503.5, 521.8, 540.2,
                  558.5, 576.9, 595.3, 613.6]},
    11: {"nom": 155.0, "cin": 233.0, "code": 389.0, "base": 465.0, "montant": 538.0,
         "rows": [172.1, 196.8, 221.7, 246.4, 271.2, 296.0, 320.7, 345.5, 370.3, 395.0,
                  419.8, 444.6, 469.3, 494.1, 518.9, 543.7, 568.4, 593.2, 618.0, 642.7,
                  667.5, 692.3]},
    12: {"nom": 29.0, "cin": 121.0, "code": 220.0, "base": 312.0, "montant": 405.0,
         "rows": [264.7, 288.4, 311.9, 335.6, 359.2, 382.7, 406.3, 429.9, 453.5, 477.0,
                  500.6, 524.2, 547.8, 571.4, 594.9, 618.5, 642.1, 665.7, 689.2]},
    14: {"nom": 56.0, "cin": 196.0, "code": 290.0, "base": 393.0, "montant": 531.0,
         "rows": [284.8, 306.0, 327.2, 348.4, 369.6, 390.8, 412.0, 433.2, 454.4, 475.6,
                  496.9, 518.0, 539.2, 560.5, 581.6, 602.8, 624.1, 645.2, 666.5, 687.7,
                  708.8, 730.1]},
    15: {"nom": 29.0, "cin": 65.0, "code": 319.0, "base": 383.0, "montant": 454.0,
         "rows": [261.7, 283.0, 304.2, 325.4, 346.6, 367.8, 389.0, 410.2, 431.4, 452.6,
                  473.8, 495.1, 516.2, 537.4, 558.7]},
    17: {"nom": 35.0, "cin": 196.0, "code": 290.0, "base": 393.0, "montant": 531.0,
         "rows": [264.1, 285.3, 306.5, 327.8, 348.9, 370.1, 391.4, 412.5, 433.7, 455.0,
                  476.1, 497.3, 518.5, 539.7, 561.0, 582.1, 603.3, 624.5, 645.7, 666.9]},
    18: {"nom": 48.0, "cin": 113.0, "code": 184.0, "base": 302.0, "montant": 415.0,
         "rows": [100.0, 120.0, 140.0, 160.0, 180.0, 200.0, 220.0, 240.0, 260.0, 280.0,
                  300.0, 320.0, 340.0, 360.0, 380.0, 400.0, 420.0, 440.0, 460.0, 480.0,
                  500.0, 520.0, 540.0, 560.0, 580.0, 600.0]},
    20: {"nom": 41.0, "cin": 209.0, "code": 327.0, "base": 412.0, "montant": 490.0,
         "rows": [274.9, 296.2, 317.3, 338.6, 359.8, 380.9, 402.2, 423.4, 444.5, 465.8,
                  487.0, 508.1, 529.4, 550.6, 571.8, 593.0, 614.2, 635.3, 656.6, 677.7, 699.0]},
    21: {"nom": 93.0, "cin": 219.0, "code": 341.0, "base": 469.0, "montant": 530.0,
         "rows": [195.6, 216.9, 238.0, 259.2, 280.5, 301.6, 322.8, 344.1, 365.2, 386.4,
                  407.6, 428.8, 450.0, 471.2, 492.4, 513.7, 534.8, 556.0, 577.3, 598.5]},
    23: {"nom": 35.0, "cin": 196.0, "code": 290.0, "base": 393.0, "montant": 531.0,
         "rows": [236.5, 257.7, 278.9, 300.2, 321.3, 342.5, 363.8, 384.9, 406.1, 427.4,
                  448.5, 469.7, 491.0, 512.1, 533.3, 554.5, 575.7, 596.9, 618.1, 639.3,
                  660.6, 681.7]},
    24: {"nom": 40.0, "cin": 153.0, "code": 274.0, "base": 430.0, "montant": 494.0,
         "rows": [189.5, 210.6, 231.9, 253.1, 274.2, 295.5, 316.7, 337.8, 359.1, 380.3,
                  401.4, 422.7, 443.9, 465.0, 486.3, 507.5, 528.7, 549.9, 571.0, 592.3,
                  613.5, 634.6, 655.9, 677.1]},
}

ANNEXE_DATA_PAGES: Dict[int, List[int]] = {
    1: [5, 6],
    2: [8, 9],
    3: [11, 12],
    4: [14, 15],
    5: [17, 18],
    6: [20, 21],
    7: [23, 24],
}

ANNEXE_TITRES: Dict[int, str] = {
    1: "Annexe I — Traitements, salaires, pensions et rentes viagères (IRPP & CSS)",
    2: "Annexe II — Honoraires, commissions, courtages, loyers et rémunérations (résidents)",
    3: "Annexe III — Revenus de capitaux mobiliers, jetons de présence et cessions immobilières",
    4: "Annexe IV — Montants servis aux personnes non résidentes / non établies",
    5: "Annexe V — Autres montants soumis à retenue (Achats ≥ 1 000 DT TTC, avances…)",
    6: "Annexe VI — Ristournes, retenues TVA et opérations assimilées",
    7: "Annexe VII — Montants payés pour autrui et autres retenues spécifiques",
}

CODE_TO_ANNEXE: Dict[int, int] = {}
for _c in [1, 2, 3]:                                                       CODE_TO_ANNEXE[_c] = 1
for _c in [4, 5, 8, 9, 10, 11, 12, 24]:                                    CODE_TO_ANNEXE[_c] = 2
for _c in [13, 14, 15, 18, 19, 20, 21, 26]:                                CODE_TO_ANNEXE[_c] = 3
for _c in [6, 7, 16, 17, 22, 23, 25, 27, 28, 35, 36, 37, 40, 41, 42, 43, 44]: CODE_TO_ANNEXE[_c] = 4
for _c in [29, 30, 31, 32, 38, 39]:                                        CODE_TO_ANNEXE[_c] = 5
for _c in [33, 34]:                                                        CODE_TO_ANNEXE[_c] = 6
for _c in [45, 46, 47, 48, 49]:                                            CODE_TO_ANNEXE[_c] = 7


_AR_FONT_REG: Optional[str] = None
_AR_FONT_BOLD: Optional[str] = None


def _get_unicode_fonts() -> Tuple[str, str]:
    """Enregistre Arial/Tahoma TrueType pour le rendu correct du texte arabe dans ReportLab."""
    global _AR_FONT_REG, _AR_FONT_BOLD
    if _AR_FONT_REG and _AR_FONT_BOLD:
        return _AR_FONT_REG, _AR_FONT_BOLD
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    for name, path in [
        ("DecEmpAR", r"C:\Windows\Fonts\arial.ttf"),
        ("DecEmpAR", r"C:\Windows\Fonts\tahoma.ttf"),
        ("DecEmpAR", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ]:
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont(name, path))
                _AR_FONT_REG = name
                break
            except Exception:
                pass
    for name, path in [
        ("DecEmpAR-Bold", r"C:\Windows\Fonts\arialbd.ttf"),
        ("DecEmpAR-Bold", r"C:\Windows\Fonts\tahomabd.ttf"),
        ("DecEmpAR-Bold", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ]:
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont(name, path))
                _AR_FONT_BOLD = name
                break
            except Exception:
                pass
    _AR_FONT_REG = _AR_FONT_REG or "Helvetica"
    _AR_FONT_BOLD = _AR_FONT_BOLD or "Helvetica-Bold"
    return _AR_FONT_REG, _AR_FONT_BOLD


def _has_arabic(text: str) -> bool:
    return any("\u0600" <= ch <= "\u06FF" for ch in text)


def _prep(text: str) -> str:
    if ARABIC_SUPPORT and _has_arabic(text):
        try:
            return str(get_display(arabic_reshaper.reshape(text)))
        except Exception as e:
            logger.debug(f"arabic reshape: {e}")
    return text


def _fmt_dt(val: Any) -> str:
    try:
        return f"{float(val or 0.0):,.3f}".replace(",", " ")
    except (TypeError, ValueError):
        return "0.000"


def _norm_key(val: Any) -> str:
    return re.sub(r"[^A-Z0-9]+", "", str(val or "").strip().upper())


def _id_type_code(ident: Any) -> str:
    """Retourne '1' si Matricule Fiscal (contient une lettre ou '/'), sinon '2' (CIN)."""
    s = str(ident or "").strip().upper()
    if "/" in s or re.search(r"[A-Z]", s):
        return "1"
    return "2"


# =============================================================================
#  AGRÉGATION ANNUELLE CONSOLIDÉE (EXERCICE COMPLET 01..12)
# =============================================================================

def charger_declaration_employeur_annuelle(
    session: Any,
    societe_id: int,
    annee: int,
) -> Dict[str, Any]:
    """Agrège toutes les déclarations mensuelles, retenues et paies d'une société sur un exercice complet."""
    import calendar
    from models import DeclarationMensuelle, PaieMensuelle, RetenueDetail, RetenueSource, Societe, Tiers

    soc = session.query(Societe).filter_by(id=societe_id).first()
    if not soc:
        raise ValueError(f"Société {societe_id} introuvable")

    # Index Tiers par id, CIN et MF/nom pour enrichir Poste, Adresse, Période d'emploi
    tiers_all = session.query(Tiers).all()
    tiers_by_id: Dict[int, Any] = {int(t.id): t for t in tiers_all}
    tiers_by_key: Dict[str, Any] = {}
    for t in tiers_all:
        for raw_k in (t.cin, t.identifiant_fiscal, t.nom):
            nk = _norm_key(raw_k)
            if nk and nk not in tiers_by_key:
                tiers_by_key[nk] = t

    from utils_fiscal import active_declarations_for_year
    decls_map = active_declarations_for_year(session, societe_id, annee)
    decl_ids = list(decls_map.keys())
    decl_id_set = set(decl_ids)
    mois_declares = sorted(set(decls_map.values()))

    # 1) Cumul RetenueSource par code DGI
    rs_by_code: Dict[int, Dict[str, Any]] = {}
    if decl_ids:
        rs_rows = (
            session.query(RetenueSource)
            .filter(RetenueSource.declaration_id.in_(decl_ids))
            .all()
        )
        for r in rs_rows:
            code = int(r.code)
            if code not in rs_by_code:
                rs_by_code[code] = {
                    "code": code,
                    "intitule": r.intitule or CODES_RETENUES.get(code, f"Code {code}"),
                    "annexe": CODE_TO_ANNEXE.get(code, 2),
                    "base": 0.0,
                    "taux": float(r.taux or 0.0),
                    "montant": 0.0,
                    "base_details": 0.0,
                    "montant_details": 0.0,
                    "nb_beneficiaires": 0,
                }
            rs_by_code[code]["base"] = round(rs_by_code[code]["base"] + float(r.assiette or 0.0), 3)
            rs_by_code[code]["montant"] = round(rs_by_code[code]["montant"] + float(r.montant or 0.0), 3)

    # 2) Annexe I — Consolidation prioritaire depuis PaieMensuelle (fusion IRPP + CSS par salarié)
    q_paie = session.query(PaieMensuelle).filter(
        PaieMensuelle.societe_id == societe_id,
        PaieMensuelle.annee == annee,
    )
    if decl_id_set:
        q_paie = q_paie.filter(
            (PaieMensuelle.declaration_id.is_(None))
            | (PaieMensuelle.declaration_id.in_(decl_ids))
        )
    paie_rows = q_paie.order_by(PaieMensuelle.mois.asc(), PaieMensuelle.id.asc()).all()

    annexes: Dict[int, List[Dict[str, Any]]] = {i: [] for i in range(1, 8)}
    has_paie_annexe1 = False

    if paie_rows:
        has_paie_annexe1 = True
        sal_agg: Dict[str, Dict[str, Any]] = {}
        for p in paie_rows:
            k_id = _norm_key(p.cin) or (f"TID{p.tiers_id}" if p.tiers_id else "") or _norm_key(p.salarie_nom)
            t_obj = tiers_by_id.get(int(p.tiers_id)) if p.tiers_id is not None else None
            if t_obj is None:
                t_obj = tiers_by_key.get(_norm_key(p.cin)) or tiers_by_key.get(_norm_key(p.salarie_nom))
            if k_id not in sal_agg:
                sal_agg[k_id] = {
                    "nom": (p.salarie_nom or "").strip(),
                    "cin": (p.cin or "").strip(),
                    "cnss": (p.matricule_cnss or "").strip(),
                    "poste": (getattr(t_obj, "poste_salarie", "") or "").strip() if t_obj else "",
                    "adresse": (getattr(t_obj, "adresse", "") or "").strip() if t_obj else "",
                    "chef_famille": bool(getattr(p, "chef_famille", False) or (getattr(t_obj, "chef_famille", False) if t_obj else False)),
                    "nb_enfants": int(getattr(p, "nb_enfants", 0) or (getattr(t_obj, "nb_enfants_charge", 0) if t_obj else 0) or 0),
                    "date_entree": getattr(t_obj, "date_entree", None) if t_obj else None,
                    "date_sortie": getattr(t_obj, "date_sortie", None) if t_obj else None,
                    "min_mois": int(p.mois),
                    "max_mois": int(p.mois),
                    "code": "1+3",
                    "code_num": 1,
                    "nb_mois": 0,
                    "brut": 0.0,
                    "cnss_ret": 0.0,
                    "base": 0.0,       # Imposable annuel
                    "irpp": 0.0,
                    "css": 0.0,
                    "montant": 0.0,    # IRPP + CSS
                    "net": 0.0,
                }
            rec = sal_agg[k_id]
            rec["nb_mois"] += 1
            rec["min_mois"] = min(rec["min_mois"], int(p.mois))
            rec["max_mois"] = max(rec["max_mois"], int(p.mois))
            if getattr(p, "chef_famille", False):
                rec["chef_famille"] = True
            if int(getattr(p, "nb_enfants", 0) or 0) > rec["nb_enfants"]:
                rec["nb_enfants"] = int(getattr(p, "nb_enfants", 0) or 0)
            rec["brut"] = round(rec["brut"] + float(p.salaire_brut or 0.0), 3)
            rec["cnss_ret"] = round(rec["cnss_ret"] + float(p.retenue_cnss or 0.0), 3)
            rec["base"] = round(rec["base"] + float(p.salaire_imposable or 0.0), 3)
            rec["irpp"] = round(rec["irpp"] + float(p.rs_irpp or 0.0), 3)
            rec["css"] = round(rec["css"] + float(p.css_salarie or 0.0), 3)
            rec["montant"] = round(rec["irpp"] + rec["css"], 3)
            rec["net"] = round(rec["net"] + float(p.net_a_payer or 0.0), 3)

        # Calculer les dates Du / Au (فترة العمل) pour chaque salarié
        for rec in sal_agg.values():
            de = rec.get("date_entree")
            ds = rec.get("date_sortie")
            if de and getattr(de, "year", 0) == annee:
                rec["periode_du"] = de.strftime("%d/%m/%Y")
            else:
                rec["periode_du"] = f"01/{int(rec['min_mois']):02d}/{annee}"
            if ds and getattr(ds, "year", 0) == annee:
                rec["periode_au"] = ds.strftime("%d/%m/%Y")
            else:
                m_end = int(rec["max_mois"])
                last_d = calendar.monthrange(annee, m_end)[1]
                rec["periode_au"] = f"{last_d:02d}/{m_end:02d}/{annee}"
        annexes[1] = sorted(sal_agg.values(), key=lambda x: x["nom"].upper())

        # Mettre à jour base_details/montant_details pour codes 1 & 3
        tot_imp_p = round(sum(x["base"] for x in annexes[1]), 3)
        tot_irpp_p = round(sum(x["irpp"] for x in annexes[1]), 3)
        tot_css_p = round(sum(x["css"] for x in annexes[1]), 3)
        if 1 in rs_by_code:
            rs_by_code[1]["base_details"] = tot_imp_p
            rs_by_code[1]["montant_details"] = tot_irpp_p
            rs_by_code[1]["nb_beneficiaires"] = len(annexes[1])
        if 3 in rs_by_code:
            rs_by_code[3]["base_details"] = tot_imp_p
            rs_by_code[3]["montant_details"] = tot_css_p
            rs_by_code[3]["nb_beneficiaires"] = len(annexes[1])

    # 3) Agrégation RetenueDetail par (annexe, identifiant/nom, code) en excluant 'Annulé'
    if decl_ids:
        det_rows = (
            session.query(RetenueDetail, RetenueSource.code)
            .join(RetenueSource, RetenueDetail.retenue_id == RetenueSource.id)
            .filter(RetenueDetail.declaration_id.in_(decl_ids))
            .all()
        )
        ben_agg: Dict[Tuple[int, str, int], Dict[str, Any]] = {}
        ben_by_code_keys: Dict[int, set[str]] = defaultdict(set)

        for d, rs_code in det_rows:
            if str(getattr(d, "statut_tej", "") or "").strip().lower() in ("annulé", "annule"):
                continue
            code = int(rs_code)
            ann = CODE_TO_ANNEXE.get(code, 2)
            # Si Annexe I déjà consolidée depuis PaieMensuelle, ne pas dupliquer codes 1/3
            if ann == 1 and has_paie_annexe1 and code in (1, 3):
                continue

            ident = (d.identifiant_fiscal_beneficiaire or d.cin_beneficiaire or "").strip()
            nom = (d.nom_beneficiaire or "").strip()
            key_ben = _norm_key(ident) or _norm_key(nom) or f"DET{d.id}"

            if code in rs_by_code:
                rs_by_code[code]["base_details"] = round(rs_by_code[code]["base_details"] + float(d.base_retenue or 0.0), 3)
                rs_by_code[code]["montant_details"] = round(rs_by_code[code]["montant_details"] + float(d.montant_retenue or 0.0), 3)
                ben_by_code_keys[code].add(key_ben)

            k = (ann, key_ben, code)
            if k not in ben_agg:
                t_b = tiers_by_id.get(int(d.tiers_id)) if getattr(d, "tiers_id", None) is not None else None
                if t_b is None:
                    t_b = tiers_by_key.get(_norm_key(ident)) or tiers_by_key.get(_norm_key(nom))
                ben_agg[k] = {
                    "nom": nom,
                    "cin": ident,
                    "adresse": (getattr(t_b, "adresse", "") or "").strip() if t_b else "",
                    "activite": (
                        (getattr(t_b, "type_achat_defaut", "") or "").replace("_", " ").strip()
                        if t_b else ""
                    ),
                    "code": str(code),
                    "code_num": code,
                    "base": 0.0,
                    "montant": 0.0,
                    "nb_ops": 0,
                }
            ben_agg[k]["base"] = round(ben_agg[k]["base"] + float(d.base_retenue or 0.0), 3)
            ben_agg[k]["montant"] = round(ben_agg[k]["montant"] + float(d.montant_retenue or 0.0), 3)
            ben_agg[k]["nb_ops"] += 1

        for code, ks in ben_by_code_keys.items():
            if code in rs_by_code:
                rs_by_code[code]["nb_beneficiaires"] = len(ks)

        for (ann, _, _), rec in ben_agg.items():
            annexes[ann].append(rec)
        for ann in range(1, 8):
            if ann != 1 or not has_paie_annexe1:
                annexes[ann].sort(key=lambda x: (int(x.get("code_num") or 0), x["nom"].upper()))

    # 4) Liste triée des codes récap + contrôle de cohérence
    retenues_list = sorted(rs_by_code.values(), key=lambda x: x["code"])
    ecarts: List[Dict[str, Any]] = []
    for r in retenues_list:
        diff_m = round(r["montant"] - r["montant_details"], 3)
        r["ecart_montant"] = diff_m
        if abs(diff_m) >= 0.010 and (r["montant"] > 0 or r["montant_details"] > 0):
            ecarts.append({
                "code": r["code"],
                "intitule": r["intitule"],
                "montant_declare": r["montant"],
                "montant_details": r["montant_details"],
                "ecart": diff_m,
            })

    # Éviter de compter 2× la masse salariale imposable lorsque Code 1 (IRPP) et Code 3 (CSS) coexistent
    has_code1_sal = any(r["code"] == 1 and r["base"] > 0 for r in retenues_list)
    total_base = round(
        sum(r["base"] for r in retenues_list if not (has_code1_sal and r["code"] == 3)),
        3,
    )
    total_montant = round(sum(r["montant"] for r in retenues_list), 3)
    nb_bens_total = sum(len(v) for v in annexes.values())

    return {
        "societe": soc,
        "annee": annee,
        "mois_declares": mois_declares,
        "nb_mois_declares": len(mois_declares),
        "retenues": retenues_list,
        "annexes": annexes,
        "total_base": total_base,
        "total_montant": total_montant,
        "nb_beneficiaires": nb_bens_total,
        "ecarts": ecarts,
        "has_paie_annexe1": has_paie_annexe1,
    }


# =============================================================================
#  OVERLAY SUR TEMPLATE OFFICIEL DEC_EMPL_2022.PDF (CUMUL ANNUEL + ARABE)
# =============================================================================

class DecEmployeurPDF:
    """Génère l'overlay annuel sur le template officiel DEC_EMPL_2022.pdf."""

    def __init__(self, db_manager: Any, template_path: Optional[str] = None):
        self.db = db_manager
        self.template = template_path or TEMPLATE_PATH

    def generate(self, declaration_id: int, output_path: Optional[str] = None) -> str:
        """Compatibilité : génère la déclaration employeur annuelle pour l'exercice de `declaration_id`."""
        from models import DeclarationMensuelle
        session = self.db.get_session()
        try:
            decl = session.query(DeclarationMensuelle).filter_by(id=declaration_id).first()
            if not decl:
                raise ValueError(f"Déclaration {declaration_id} introuvable")
            soc_id = int(decl.societe_id)
            annee = int(decl.annee)
        finally:
            session.close()
        return self.generate_annuelle(soc_id, annee, output_path=output_path)

    def generate_annuelle(self, societe_id: int, annee: int, output_path: Optional[str] = None) -> str:
        """Génère le PDF annuel consolidé sur le template officiel DEC_EMPL_2022.pdf."""
        session = self.db.get_session()
        try:
            data = charger_declaration_employeur_annuelle(session, societe_id, annee)
        finally:
            session.close()

        if not output_path:
            try:
                from config_manager import APP_DIR
                out_dir = Path(APP_DIR) / "etats_retenues"
            except ImportError:
                out_dir = Path(__file__).parent / "etats_retenues"
            out_dir.mkdir(parents=True, exist_ok=True)
            soc_slug = re.sub(r"[^A-Za-z0-9_-]+", "_", (data["societe"].raison_sociale or "Societe"))[:20]
            output_path = str(out_dir / f"dec_employeur_{soc_slug}_{annee}.pdf")

        overlays, extra_pages = self._build_overlay(data)
        self._merge(overlays, extra_pages, output_path)
        logger.info(f"✅ Déclaration employeur annuelle ({annee}) : {output_path}")
        return output_path

    def _build_overlay(self, data: Dict[str, Any]) -> Tuple[Dict[int, bytes], Dict[int, List[bytes]]]:
        from reportlab.lib.pagesizes import A4
        from reportlab.pdfgen import canvas as rlab

        _, PH = A4
        font_reg, font_bold = _get_unicode_fonts()
        pages: Dict[int, bytes] = {}
        extra_pages: Dict[int, List[bytes]] = defaultdict(list)

        def new_c():
            buf = io.BytesIO()
            c = rlab.Canvas(buf, pagesize=A4)
            return c, buf

        def render_bytes(c, buf) -> bytes:
            c.showPage()
            c.save()
            return buf.getvalue()

        def put(c, x: float, y_top: float, text: Any, size: float = 7.5, align: str = "left", bold: bool = False):
            if not text:
                return
            raw = str(text)
            s = _prep(raw)
            if _has_arabic(raw):
                fname = font_bold if bold else font_reg
            else:
                fname = "Helvetica-Bold" if bold else "Helvetica"
            c.setFont(fname, size)
            c.setFillColorRGB(0.0, 0.0, 0.45)
            y = PH - y_top - size * 0.25
            if align == "right":
                c.drawRightString(x, y, s)
            elif align == "center":
                c.drawCentredString(x, y, s)
            else:
                c.drawString(x, y, s)

        def num(c, x_right: float, y_top: float, val: Any, size: float = 7.0, dec: int = 3):
            if not val:
                return
            try:
                v = float(val)
                if abs(v) < 1e-9:
                    return
                s = f"{v:,.{dec}f}".replace(",", "\xa0").replace(".", ",")
                put(c, x_right, y_top, s, size=size, align="right")
            except (TypeError, ValueError):
                pass

        soc = data["societe"]
        annee = int(data["annee"])

        # Agrégation par (page, top) pour le tableau récapitulatif pages 1-3
        row_agg: Dict[Tuple[int, float, float], Dict[str, float]] = defaultdict(lambda: {"base": 0.0, "montant": 0.0})
        for r in data["retenues"]:
            if r["montant"] <= 0 and r["base"] <= 0:
                continue
            row = CODE_TO_ROW.get(int(r["code"]))
            if row is None:
                continue
            row_agg[row]["base"] += float(r["base"])
            row_agg[row]["montant"] += float(r["montant"])

        # Découper le Matricule Fiscal (7 chiffres + clé + code TVA + code catégorie)
        from documents_salaries_pdf import _split_mf_tunisie
        mf_mat, mf_cle, mf_tva, mf_cat, _ = _split_mf_tunisie(soc.identifiant_fiscal or "")
        mf_8 = (mf_mat.zfill(7)[-7:] + (mf_cle or " ")) if mf_mat else ""

        # ── PAGE 1 : En-tête annuel (cases exactes) + codes §1-§9 ───────────
        c, buf = new_c()
        for i, ch in enumerate(str(annee).zfill(4)):
            put(c, P1_ANNEE_CX[i], P1_ANNEE_TOP, ch, size=9.5, align="center", bold=True)
        put(c, P1_CODE_DECL[0], P1_CODE_DECL[1], "0", size=9.5, align="center", bold=True)

        # Matricule fiscal dans les 8 cases + Code TVA + Catégorie
        for i, ch in enumerate(mf_8[:8]):
            if ch.strip():
                put(c, P1_MF_CX[i], P1_MF_TOP, ch, size=9.5, align="center", bold=True)
        if mf_tva:
            put(c, P1_MF_TVA_CX, P1_MF_TOP, mf_tva, size=9.5, align="center", bold=True)
        if mf_cat:
            put(c, P1_MF_CAT_CX, P1_MF_TOP, mf_cat, size=9.5, align="center", bold=True)

        put(c, P1_NOM_X, P1_NOM_Y, (soc.raison_sociale or "")[:60], size=8.0, align="right", bold=True)
        put(c, P1_ADR_X, P1_ADR_Y, (soc.adresse or "")[:70], size=7.5, align="right")

        cp_digits = re.sub(r"\D+", "", getattr(soc, "code_postal", "") or "")
        for i, ch in enumerate(cp_digits[:4]):
            put(c, P1_CP_CX[i], P1_CP_TOP, ch, size=9.0, align="center", bold=True)

        # Case "نعم" (utilise l'informatique) + croix "X" dans les annexes jointes
        put(c, P1_INFO_OUI[0], P1_INFO_OUI[1], "X", size=9.5, align="center", bold=True)
        for ann_i, cx_a in P1_ANNEXE_CX.items():
            if data["annexes"].get(ann_i):
                put(c, cx_a, P1_ANNEXE_TOP, "X", size=9.5, align="center", bold=True)

        for (pg, top_m, top_b), vals in row_agg.items():
            if pg == 1:
                num(c, P1_X_BASE, top_b, vals["base"], size=7.2)
                num(c, P1_X_MONT, top_m, vals["montant"], size=7.2)
        pages[1] = render_bytes(c, buf)

        # ── PAGES 2-3 : Suite tableau récapitulatif + Total général Page 3 ──
        for pg in (2, 3):
            entries = {k: v for k, v in row_agg.items() if k[0] == pg}
            if not entries and pg != 3:
                continue
            c, buf = new_c()
            x_mont = P2_X_MONT if pg == 2 else P3_X_MONT
            x_base = P2_X_BASE if pg == 2 else P3_X_BASE
            for (_, top_m, top_b), vals in entries.items():
                num(c, x_base, top_b, vals["base"], size=7.2)
                num(c, x_mont, top_m, vals["montant"], size=7.2)
            if pg == 3:
                # Ligne المجموع (Total général pages 1-3)
                num(c, P3_X_BASE, 554.7, data["total_base"], size=7.4)
                num(c, P3_X_MONT, 554.7, data["total_montant"], size=7.4)
            pages[pg] = render_bytes(c, buf)

        # ── ANNEXES I–VII : pages d'identité + pages de montants correspondantes
        for ann_num in range(1, 8):
            bens = data["annexes"].get(ann_num) or []
            if not bens:
                continue
            pg_id, pg_mt = ANNEXE_DATA_PAGES[ann_num][0], ANNEXE_DATA_PAGES[ann_num][1]
            pm_id = ANNEXE_PAGE_MAP.get(pg_id)
            pm_mt = ANNEXE_PAGE_MAP.get(pg_mt)
            if not pm_id:
                continue
            rows_id = pm_id["rows"]
            # Limiter au nombre de lignes disponibles sur la page de montants si présente (hors ligne Total)
            if ann_num == 5:
                max_rows = min(len(rows_id), 20)
            elif pm_mt:
                max_rows = min(len(rows_id), len(pm_mt["rows"]) - 1)
            else:
                max_rows = len(rows_id)

            for chunk_idx, start in enumerate(range(0, len(bens), max_rows)):
                chunk = bens[start:start + max_rows]
                # 1) Page Identités (pg_id)
                c, buf = new_c()
                for local_i, (row_top, b) in enumerate(zip(rows_id[:max_rows], chunk), start=1):
                    ord_num = start + local_i
                    y_r = row_top + 11.0
                    if ann_num == 1:
                        put(c, 562.1, y_r, str(ord_num), size=6.2, align="center")
                        put(c, 526.4, y_r, "2", size=6.2, align="center")
                        put(c, 473.2, y_r, (b.get("cin") or "")[:12], size=6.2, align="center")
                        put(c, 435.5, y_r, (b.get("nom") or "")[:20], size=5.4, align="right")
                        # الخطة المشغولة [296..359.8] | آخر عنوان [203.8..296] | الحالة العائلية [161.3..203.8]
                        # عدد الأطفال [118.7..161.3] | من [76.2..118.7] | إلى [33.6..76.2]
                        if b.get("poste"):
                            put(c, 357.5, y_r, str(b["poste"])[:16], size=5.2, align="right")
                        if b.get("adresse"):
                            put(c, 293.5, y_r, str(b["adresse"])[:24], size=5.0, align="right")
                        sit_code = "2" if b.get("chef_famille") else "1"
                        put(c, 182.5, y_r, sit_code, size=6.2, align="center")
                        put(c, 140.0, y_r, str(int(b.get("nb_enfants") or 0)), size=6.2, align="center")
                        put(c, 97.5, y_r, str(b.get("periode_du") or f"01/01/{annee}"), size=5.5, align="center")
                        put(c, 54.9, y_r, str(b.get("periode_au") or f"31/12/{annee}"), size=5.5, align="center")
                    elif ann_num in (2, 3, 4, 5, 6, 7):
                        # Colonnes RTL exactes par page d'identité (P8, P11, P14, P17, P20, P23)
                        id_cols = {
                            2: (547.7, 512.2, 452.0, 406.5, 279.0, 199.0),
                            3: (554.6, 512.1, 437.6, 385.0, 229.0, 151.0),
                            4: (547.7, 505.1, 436.0, 388.5, 286.0, 192.0),
                            5: (551.1, 508.6, 439.5, 388.5, 286.0, 192.0),
                            6: (514.8, 471.5, 432.5, 408.0, 323.0, 205.0),
                            7: (551.1, 508.6, 439.5, 388.5, 286.0, 192.0),
                        }
                        cx_ord, cx_code, cx_id, xr_nom, xr_act, xr_adr = id_cols[ann_num]
                        put(c, cx_ord, y_r, str(ord_num), size=6.2, align="center")
                        put(c, cx_code, y_r, _id_type_code(b.get("cin")), size=6.2, align="center")
                        put(c, cx_id, y_r, (b.get("cin") or "")[:16], size=5.9, align="center")
                        put(c, xr_nom, y_r, (b.get("nom") or "")[:24], size=5.5, align="right")
                        if b.get("activite"):
                            put(c, xr_act, y_r, str(b["activite"])[:18], size=5.1, align="right")
                        if b.get("adresse"):
                            put(c, xr_adr, y_r, str(b["adresse"])[:32], size=5.1, align="right")
                ov_id = render_bytes(c, buf)
                if chunk_idx == 0:
                    pages[pg_id] = ov_id
                else:
                    extra_pages[pg_id].append(ov_id)

                # 2) Page Montants correspondante (pg_mt) pour Annexes I, II, V
                if ann_num == 1 and pm_mt:
                    cm, bufm = new_c()
                    tot_imp = tot_irpp = tot_css = tot_net = 0.0
                    for row_m, b in zip(pm_mt["rows"][:max_rows], chunk):
                        ym = row_m + 11.0
                        imp = float(b.get("base") or 0.0)
                        irpp = float(b.get("irpp") if "irpp" in b else b.get("montant") or 0.0)
                        css = float(b.get("css") or 0.0)
                        net = float(b.get("net") if "net" in b else max(0.0, imp - irpp - css))
                        num(cm, 494.0, ym, imp, size=5.8)
                        num(cm, 375.0, ym, imp, size=5.8)
                        num(cm, 270.0, ym, irpp, size=5.8)
                        num(cm, 151.0, ym, css, size=5.8)
                        num(cm, 82.0, ym, net, size=5.6)
                        tot_imp += imp; tot_irpp += irpp; tot_css += css; tot_net += net
                    # Ligne المجموع (dernière ligne Page 6)
                    yt = pm_mt["rows"][-1] + 11.0
                    num(cm, 494.0, yt, tot_imp, size=6.0)
                    num(cm, 375.0, yt, tot_imp, size=6.0)
                    num(cm, 270.0, yt, tot_irpp, size=6.0)
                    num(cm, 151.0, yt, tot_css, size=6.0)
                    num(cm, 82.0, yt, tot_net, size=5.8)
                    ov_mt = render_bytes(cm, bufm)
                    if chunk_idx == 0:
                        pages[pg_mt] = ov_mt
                    else:
                        extra_pages[pg_mt].append(ov_mt)

                elif ann_num == 2 and pm_mt:
                    cm, bufm = new_c()
                    tot_b = tot_r = tot_n = 0.0
                    for row_m, b in zip(pm_mt["rows"][:max_rows], chunk):
                        ym = row_m + 10.0
                        bv = float(b.get("base") or 0.0)
                        rv = float(b.get("montant") or 0.0)
                        nv = max(0.0, bv - rv)
                        put(cm, 527.0, ym, "3", size=5.8, align="center")
                        num(cm, 503.0, ym, bv, size=5.5)
                        num(cm, 104.0, ym, rv, size=5.5)
                        num(cm, 61.5, ym, nv, size=5.5)
                        tot_b += bv; tot_r += rv; tot_n += nv
                    yt = pm_mt["rows"][-1] + 10.0
                    num(cm, 503.0, yt, tot_b, size=5.8)
                    num(cm, 104.0, yt, tot_r, size=5.8)
                    num(cm, 61.5, yt, tot_n, size=5.8)
                    ov_mt = render_bytes(cm, bufm)
                    if chunk_idx == 0:
                        pages[pg_mt] = ov_mt
                    else:
                        extra_pages[pg_mt].append(ov_mt)

                elif ann_num == 5:
                    cm, bufm = new_c()
                    rows_p18 = [
                        249.3, 266.8, 284.3, 301.8, 319.4, 336.9, 354.3, 371.8, 389.3, 406.8,
                        424.4, 441.9, 459.3, 476.8, 494.3, 511.9, 529.4, 546.9, 564.3, 581.8,
                    ]
                    tot_by_col: Dict[float, float] = defaultdict(float)
                    tot_n = 0.0
                    for ym_top, b in zip(rows_p18, chunk):
                        ym = ym_top + 9.5
                        bv = float(b.get("base") or 0.0)
                        rv = float(b.get("montant") or 0.0)
                        nv = max(0.0, bv - rv)
                        c_num = int(b.get("code_num") or 29)
                        if c_num == 30:
                            xb, xr = 492.0, 452.0
                        elif c_num == 31:
                            xb, xr = 335.0, 299.0
                        elif c_num == 32:
                            xb, xr = 258.0, 222.0
                        else:  # Code 29 (1% IS 15%)
                            xb, xr = 411.0, 375.0
                        num(cm, xb, ym, bv, size=5.3)
                        num(cm, xr, ym, rv, size=5.3)
                        num(cm, 109.0, ym, nv, size=5.5)
                        tot_by_col[xb] += bv
                        tot_by_col[xr] += rv
                        tot_n += nv
                    yt = 626.4
                    for xc, tv in tot_by_col.items():
                        num(cm, xc, yt, tv, size=5.4)
                    num(cm, 109.0, yt, tot_n, size=5.6)
                    ov_mt = render_bytes(cm, bufm)
                    if chunk_idx == 0:
                        pages[pg_mt] = ov_mt
                    else:
                        extra_pages[pg_mt].append(ov_mt)

                elif ann_num in (3, 4, 6, 7) and pm_mt:
                    cm, bufm = new_c()
                    tot_b = tot_r = tot_n = 0.0
                    for row_m, b in zip(pm_mt["rows"][:max_rows], chunk):
                        ym = row_m + 10.5
                        bv = float(b.get("base") or 0.0)
                        rv = float(b.get("montant") or 0.0)
                        nv = max(0.0, bv - rv)
                        if ann_num == 3:
                            c_num = int(b.get("code_num") or 14)
                            xb = 485.0 if c_num == 13 else (400.0 if c_num == 25 else 308.0)
                            num(cm, xb, ym, bv, size=5.8)
                            num(cm, 216.0, ym, rv, size=5.8)
                            num(cm, 117.0, ym, nv, size=5.8)
                        elif ann_num == 4:
                            num(cm, 451.0, ym, bv, size=5.2)
                            num(cm, 104.0, ym, rv, size=5.2)
                            num(cm, 61.5, ym, nv, size=5.2)
                        elif ann_num == 6:
                            num(cm, 408.0, ym, bv, size=5.5)
                            num(cm, 337.0, ym, rv, size=5.5)
                        else:  # Annexe VII (Page 24)
                            put(cm, 461.0, ym, str(b.get("code") or ""), size=6.0, align="center")
                            num(cm, 425.0, ym, bv, size=6.0)
                            num(cm, 269.0, ym, rv, size=6.0)
                            num(cm, 149.0, ym, nv, size=6.0)
                        tot_b += bv; tot_r += rv; tot_n += nv
                    yt = pm_mt["rows"][-1] + 10.5
                    if ann_num == 3:
                        num(cm, 216.0, yt, tot_r, size=6.0)
                        num(cm, 117.0, yt, tot_n, size=6.0)
                    elif ann_num == 4:
                        num(cm, 104.0, yt, tot_r, size=5.4)
                        num(cm, 61.5, yt, tot_n, size=5.4)
                    elif ann_num == 6:
                        num(cm, 408.0, yt, tot_b, size=5.6)
                        num(cm, 337.0, yt, tot_r, size=5.6)
                    else:
                        num(cm, 425.0, yt, tot_b, size=6.2)
                        num(cm, 269.0, yt, tot_r, size=6.2)
                        num(cm, 149.0, yt, tot_n, size=6.2)
                    ov_mt = render_bytes(cm, bufm)
                    if chunk_idx == 0:
                        pages[pg_mt] = ov_mt
                    else:
                        extra_pages[pg_mt].append(ov_mt)

        # ── PAGES DE GARDE ANNEXES I à VII (Pages 4, 7, 10, 13, 16, 19, 22) ─
        # (ann_num, page_num, nom_y, nom_x, mf_y, layout_type, nb_pg_y, nb_pg_x_mode)
        _MF_A = [237.5, 258.7, 280.0, 301.3, 322.5, 343.8, 365.0, 385.7]
        _MF_B = [252.8, 270.3, 287.7, 305.2, 322.6, 340.0, 357.1, 374.0]
        _BEN_A = [436.0, 457.2, 478.5, 499.8, 521.1, 542.1]
        _BEN_B = [420.2, 438.9, 457.6, 476.3, 495.0, 513.7]
        _PG_L = [206.0, 224.7, 243.4, 262.1, 280.8, 299.5]
        _PG_R = [234.0, 252.7, 271.4, 290.1, 308.8, 327.5]

        cover_specs = [
            (1,  4, 187.0, 382.0, 290.5, "A", 428.0, "L"),
            (2,  7, 236.5, 382.0, 330.5, "A", 420.0, "L"),
            (3, 10, 177.0, 382.0, 279.0, "B", 393.0, "L"),
            (4, 13, 252.5, 382.0, 355.0, "B", 427.0, "L"),
            (5, 16, 128.5, 379.0, 231.0, "B", 369.5, "R"),
            (6, 19, 202.0, 382.0, 314.5, "A", 445.0, "R"),
            (7, 22, 128.5, 379.0, 241.0, "A", 371.5, "R"),
        ]
        for ann_i, cov_pg, nom_y, nom_x, mf_y, ltype, pg_y, pg_mode in cover_specs:
            bens_a = data["annexes"].get(ann_i) or []
            c, buf = new_c()
            put(c, nom_x, nom_y, (soc.raison_sociale or "")[:55], size=8.0, align="right", bold=True)
            mf_cxs = _MF_A if ltype == "A" else _MF_B
            tva_cx = 180.8 if ltype == "A" else 203.8
            cat_cx = 88.6 if ltype == "A" else 109.4
            ben_cxs = _BEN_A if ltype == "A" else _BEN_B
            pg_cxs = _PG_L if pg_mode == "L" else _PG_R

            for i, ch in enumerate(mf_8[:8]):
                if ch.strip():
                    put(c, mf_cxs[i], mf_y, ch, size=8.5, align="center", bold=True)
            if mf_tva:
                put(c, tva_cx, mf_y, mf_tva, size=8.5, align="center", bold=True)
            if mf_cat:
                put(c, cat_cx, mf_y, mf_cat, size=8.5, align="center", bold=True)

            if bens_a:
                ben_y = mf_y + 4.5 if ltype == "B" else mf_y
                nb_str = str(len(bens_a)).rjust(6)
                for i, ch in enumerate(nb_str):
                    if ch.strip():
                        put(c, ben_cxs[i], ben_y, ch, size=8.5, align="center", bold=True)
                # Nombre de pages (feuillets recto-verso) de cette annexe :
                # ex. P5+P6 = 1 page, P8+P9 = 1 page, P17+P18 = 1 page (ou +1 par feuillet supplémentaire)
                nb_pgs = 1 + len(extra_pages.get(ANNEXE_DATA_PAGES[ann_i][0], []))
                pg_str = str(nb_pgs).rjust(6)
                for i, ch in enumerate(pg_str):
                    if ch.strip():
                        put(c, pg_cxs[i], pg_y, ch, size=8.5, align="center", bold=True)
            pages[cov_pg] = render_bytes(c, buf)

        # ── PAGE 26 : Date de dépôt (cases JJ / MM / AAAA) + Récépissé complet
        now = datetime.now()
        jj, mm_s, aaaa = now.strftime("%d"), now.strftime("%m"), now.strftime("%Y")
        c, buf = new_c()
        for i, ch in enumerate(jj):
            put(c, [369.3, 388.0][i], 96.5, ch, size=9.0, align="center", bold=True)
        for i, ch in enumerate(mm_s):
            put(c, [267.5, 286.2][i], 96.5, ch, size=9.0, align="center", bold=True)
        for i, ch in enumerate(aaaa):
            put(c, [112.5, 131.2, 149.9, 168.5][i], 96.5, ch, size=9.0, align="center", bold=True)

        # Lieu et date de signature : بـ [Ville] في [Date]
        put(c, 142.3, 207.5, (getattr(soc, "ville", None) or "Tunis")[:18], size=7.5, align="center", bold=True)
        put(c, 65.9, 207.5, now.strftime("%d/%m/%Y"), size=7.5, align="center", bold=True)

        for i, ch in enumerate(str(annee).zfill(4)):
            put(c, [202.9, 221.6, 240.3, 259.0][i], 375.0, ch, size=9.0, align="center", bold=True)
        for i, ch in enumerate(jj):
            put(c, [293.0, 311.8][i], 406.0, ch, size=9.0, align="center", bold=True)
        for i, ch in enumerate(mm_s):
            put(c, [188.5, 207.1][i], 406.0, ch, size=9.0, align="center", bold=True)
        for i, ch in enumerate(aaaa):
            put(c, [60.4, 79.1, 97.8, 116.5][i], 406.0, ch, size=9.0, align="center", bold=True)

        p26_mf_cx = [304.2, 326.1, 348.0, 369.8, 391.7, 413.6, 435.5, 457.3]
        for i, ch in enumerate(mf_8[:8]):
            if ch.strip():
                put(c, p26_mf_cx[i], 462.5, ch, size=9.0, align="center", bold=True)
        if mf_tva:
            put(c, 255.8, 462.5, mf_tva, size=9.0, align="center", bold=True)
        if mf_cat:
            put(c, 178.1, 462.5, mf_cat, size=9.0, align="center", bold=True)
        put(c, 395.0, 504.0, (soc.raison_sociale or "")[:55], size=8.0, align="right", bold=True)

        # Tableau Récépissé bas de page (Annexes I..VII : X, Nb bénéficiaires, Total net)
        p26_ann_cx = {1: 388.8, 2: 337.0, 3: 282.0, 4: 225.9, 5: 169.8, 6: 113.7, 7: 58.4}
        for ann_i, cx_a in p26_ann_cx.items():
            bens_a = data["annexes"].get(ann_i) or []
            if bens_a:
                put(c, cx_a, 606.0, "X", size=9.0, align="center", bold=True)
                put(c, cx_a, 634.0, str(len(bens_a)), size=8.0, align="center", bold=True)
                tot_net_a = sum(
                    float(b.get("net")) if "net" in b else max(0.0, float(b.get("base") or 0.0) - float(b.get("montant") or 0.0))
                    for b in bens_a
                )
                put(c, cx_a, 662.0, _fmt_dt(tot_net_a), size=5.8, align="center")
        pages[26] = render_bytes(c, buf)

        return pages, extra_pages

    def _merge(self, overlays: Dict[int, bytes], extra_pages: Dict[int, List[bytes]], output_path: str) -> None:
        from pypdf import PdfReader, PdfWriter

        reader = PdfReader(self.template)
        writer = PdfWriter()

        for i, tpl_page in enumerate(reader.pages):
            pg_num = i + 1
            added_page = writer.add_page(tpl_page)
            if pg_num in overlays:
                ov = PdfReader(io.BytesIO(overlays[pg_num]))
                if ov.pages:
                    added_page.merge_page(ov.pages[0])

            # Cloner depuis un PdfReader neuf pour éviter toute mutation partagée de flux PDF
            if pg_num in extra_pages:
                for extra_ov in extra_pages[pg_num]:
                    fresh = PdfReader(self.template).pages[i]
                    added_extra = writer.add_page(fresh)
                    ov = PdfReader(io.BytesIO(extra_ov))
                    if ov.pages:
                        added_extra.merge_page(ov.pages[0])

        with open(output_path, "wb") as f:
            writer.write(f)


# =============================================================================
#  ÉTAT PDF COMPLET DÉCLARATION EMPLOYEUR (REPORTLAB A4 — SANS TRONCATURE)
# =============================================================================

def generer_rapport_declaration_employeur_pdf(pdf_path: str, data: Dict[str, Any]) -> str:
    """Génère un rapport PDF complet, lisible et exhaustif de la Déclaration Employeur (Récap + Annexes I–VII)."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from paie_pdf_qt import _NumberedCanvas

    base_st = getSampleStyleSheet()
    st_title = ParagraphStyle("de_t", parent=base_st["Normal"], fontName="Helvetica-Bold", fontSize=13, leading=16, alignment=TA_CENTER, textColor=colors.HexColor("#0F172A"))
    st_sub = ParagraphStyle("de_s", parent=base_st["Normal"], fontName="Helvetica", fontSize=8.5, leading=11, alignment=TA_CENTER, textColor=colors.HexColor("#334155"))
    st_h2 = ParagraphStyle("de_h2", parent=base_st["Normal"], fontName="Helvetica-Bold", fontSize=9.5, leading=12, textColor=colors.white)
    st_th = ParagraphStyle("de_th", parent=base_st["Normal"], fontName="Helvetica-Bold", fontSize=7.5, leading=9.5, alignment=TA_CENTER, textColor=colors.HexColor("#0F172A"))
    st_td = ParagraphStyle("de_td", parent=base_st["Normal"], fontName="Helvetica", fontSize=7.5, leading=9.5, alignment=TA_LEFT)
    st_td_c = ParagraphStyle("de_tdc", parent=st_td, alignment=TA_CENTER)
    st_td_r = ParagraphStyle("de_tdr", parent=st_td, alignment=TA_RIGHT)
    st_td_rb = ParagraphStyle("de_tdrb", parent=st_td_r, fontName="Helvetica-Bold")

    soc = data["societe"]
    annee = int(data["annee"])
    margin = 11 * mm
    avail_w = A4[0] - 2 * margin
    doc = SimpleDocTemplate(
        pdf_path, pagesize=A4,
        leftMargin=margin, rightMargin=margin, topMargin=10 * mm, bottomMargin=12 * mm,
        title=f"Déclaration Employeur {annee} — {soc.raison_sociale}",
    )

    def _banner(txt: str, bg: str = "#1E3A8A") -> Table:
        t = Table([[Paragraph(txt, st_h2)]], colWidths=[avail_w])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(bg)),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        return t

    story: List[Any] = [
        Paragraph(f"DÉCLARATION EMPLOYEUR ANNUELLE — EXERCICE {annee}", st_title),
        Paragraph(
            f"<b>{soc.raison_sociale or '—'}</b>  |  MF : {soc.identifiant_fiscal or '—'}  |  "
            f"CNSS : {soc.affiliation_cnss or '—'}  |  Mois déclarés : {data['nb_mois_declares']}/12",
            st_sub,
        ),
        Spacer(1, 4 * mm),
        _banner("1. TABLEAU RÉCAPITULATIF ANNUEL DES RETENUES À LA SOURCE PAR CODE DGI"),
        Spacer(1, 1.5 * mm),
    ]

    rec_rows = [[
        Paragraph("Code", st_th), Paragraph("Intitulé DGI", st_th), Paragraph("Annexe", st_th),
        Paragraph("Assiette (DT)", st_th), Paragraph("Retenue (DT)", st_th),
        Paragraph("Nb Bén.", st_th), Paragraph("Écart Détail", st_th),
    ]]
    for r in data["retenues"]:
        ec = float(r.get("ecart_montant") or 0.0)
        rec_rows.append([
            Paragraph(str(r["code"]), st_td_c),
            Paragraph(str(r["intitule"])[:62], st_td),
            Paragraph(f"Ann. {r['annexe']}", st_td_c),
            Paragraph(_fmt_dt(r["base"]), st_td_r),
            Paragraph(_fmt_dt(r["montant"]), st_td_rb),
            Paragraph(str(r.get("nb_beneficiaires", 0)), st_td_c),
            Paragraph(_fmt_dt(ec) if abs(ec) >= 0.005 else "OK", st_td_r),
        ])
    rec_rows.append([
        Paragraph("", st_td_c), Paragraph("<b>TOTAL GÉNÉRAL EXERCICE</b>", st_td), Paragraph("", st_td_c),
        Paragraph(_fmt_dt(data["total_base"]), st_td_rb),
        Paragraph(_fmt_dt(data["total_montant"]), st_td_rb),
        Paragraph(str(data["nb_beneficiaires"]), st_td_c), Paragraph("", st_td_r),
    ])
    rec_tbl = Table(
        rec_rows,
        colWidths=[avail_w * 0.07, avail_w * 0.37, avail_w * 0.09, avail_w * 0.14, avail_w * 0.14, avail_w * 0.08, avail_w * 0.11],
        repeatRows=1,
    )
    rec_tbl.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#94A3B8")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E2E8F0")),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#DBEAFE")),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
    ]))
    story.append(rec_tbl)

    # Annexes I à VII détaillées
    for ann_num in range(1, 8):
        bens = data["annexes"].get(ann_num) or []
        if not bens:
            continue
        story.append(PageBreak())
        story.append(_banner(ANNEXE_TITRES[ann_num], bg="#0F766E"))
        story.append(Spacer(1, 2 * mm))

        if ann_num == 1 and data.get("has_paie_annexe1"):
            a_rows = [[
                Paragraph("N°", st_th), Paragraph("Salarié", st_th), Paragraph("CIN", st_th),
                Paragraph("Mois", st_th), Paragraph("Brut Annuel", st_th), Paragraph("Imposable", st_th),
                Paragraph("IRPP", st_th), Paragraph("CSS", st_th), Paragraph("Net Servi", st_th),
            ]]
            for idx, b in enumerate(bens, start=1):
                a_rows.append([
                    Paragraph(str(idx), st_td_c), Paragraph(b["nom"], st_td), Paragraph(b.get("cin", ""), st_td_c),
                    Paragraph(str(b.get("nb_mois", "")), st_td_c), Paragraph(_fmt_dt(b.get("brut")), st_td_r),
                    Paragraph(_fmt_dt(b.get("base")), st_td_r), Paragraph(_fmt_dt(b.get("irpp")), st_td_r),
                    Paragraph(_fmt_dt(b.get("css")), st_td_r), Paragraph(_fmt_dt(b.get("net")), st_td_rb),
                ])
            a_rows.append([
                Paragraph("", st_td_c), Paragraph(f"<b>TOTAL ANNEXE I ({len(bens)} salarié(s))</b>", st_td),
                Paragraph("", st_td_c), Paragraph("", st_td_c),
                Paragraph(_fmt_dt(sum(x.get("brut", 0) for x in bens)), st_td_rb),
                Paragraph(_fmt_dt(sum(x.get("base", 0) for x in bens)), st_td_rb),
                Paragraph(_fmt_dt(sum(x.get("irpp", 0) for x in bens)), st_td_rb),
                Paragraph(_fmt_dt(sum(x.get("css", 0) for x in bens)), st_td_rb),
                Paragraph(_fmt_dt(sum(x.get("net", 0) for x in bens)), st_td_rb),
            ])
            col_ws = [avail_w * 0.05, avail_w * 0.25, avail_w * 0.11, avail_w * 0.06, avail_w * 0.11, avail_w * 0.11, avail_w * 0.10, avail_w * 0.09, avail_w * 0.12]
        else:
            a_rows = [[
                Paragraph("N°", st_th), Paragraph("Bénéficiaire", st_th), Paragraph("Matricule / CIN", st_th),
                Paragraph("Code", st_th), Paragraph("Nb Ops", st_th), Paragraph("Assiette Annuelle (DT)", st_th),
                Paragraph("Retenue Annuelle (DT)", st_th),
            ]]
            for idx, b in enumerate(bens, start=1):
                a_rows.append([
                    Paragraph(str(idx), st_td_c), Paragraph(b["nom"], st_td), Paragraph(b.get("cin", ""), st_td_c),
                    Paragraph(str(b.get("code", "")), st_td_c), Paragraph(str(b.get("nb_ops", 1)), st_td_c),
                    Paragraph(_fmt_dt(b.get("base")), st_td_r), Paragraph(_fmt_dt(b.get("montant")), st_td_rb),
                ])
            a_rows.append([
                Paragraph("", st_td_c), Paragraph(f"<b>TOTAL ANNEXE {ann_num} ({len(bens)} bénéficiaire(s))</b>", st_td),
                Paragraph("", st_td_c), Paragraph("", st_td_c), Paragraph("", st_td_c),
                Paragraph(_fmt_dt(sum(x.get("base", 0) for x in bens)), st_td_rb),
                Paragraph(_fmt_dt(sum(x.get("montant", 0) for x in bens)), st_td_rb),
            ])
            col_ws = [avail_w * 0.06, avail_w * 0.34, avail_w * 0.18, avail_w * 0.07, avail_w * 0.07, avail_w * 0.14, avail_w * 0.14]

        a_tbl = Table(a_rows, colWidths=col_ws, repeatRows=1)
        a_tbl.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#94A3B8")),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#CCFBF1")),
            ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#ECFDF5")),
            ("TOPPADDING", (0, 0), (-1, -1), 2.3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.3),
        ]))
        story.append(a_tbl)

    footer = f"Déclaration Employeur {annee} — {soc.raison_sociale or ''} — Édité le {datetime.now().strftime('%d/%m/%Y')}"
    doc.build(story, canvasmaker=lambda *a, **kw: _NumberedCanvas(*a, footer_left=footer, **kw))  # type: ignore[arg-type]
    return pdf_path


# =============================================================================
#  EXPORT SUPPORT MAGNÉTIQUE DGI (ANXEMP 1..7 + RECAP + CSV CONTRÔLE)
# =============================================================================

def _millimes(val: Any, width: int = 15) -> str:
    return str(round(float(val or 0.0) * 1000)).zfill(width)[-width:]


def exporter_support_magnetique_dgi(data: Dict[str, Any], output_dir: str) -> List[str]:
    """Exporte les fichiers texte structurés DGI (ANXEMP_1..7 + RECAP) et un CSV de contrôle."""
    os.makedirs(output_dir, exist_ok=True)
    soc = data["societe"]
    annee = int(data["annee"])
    mf_clean = re.sub(r"[^A-Z0-9]+", "", str(soc.identifiant_fiscal or "").upper()).ljust(13)[:13]
    created: List[str] = []

    # 1) Fichiers Annexes ANXEMP_1..7
    for ann_num in range(1, 8):
        bens = data["annexes"].get(ann_num) or []
        if not bens:
            continue
        fname = os.path.join(output_dir, f"ANXEMP_{ann_num}_{annee}.txt")
        tot_base = sum(float(b.get("base") or 0.0) for b in bens)
        tot_ret = sum(float(b.get("montant") or 0.0) for b in bens)
        with open(fname, "w", encoding="utf-8", newline="\r\n") as f:
            # Enregistrement En-tête (E)
            f.write(f"E{ann_num}{mf_clean}{annee:04d}{(soc.raison_sociale or '')[:40].ljust(40)}\n")
            # Lignes Bénéficiaires (L)
            # Pour l'Annexe 1 issue de PaieMensuelle, séparer IRPP (code 01) et CSS (code 03)
            # afin que ANXEMP_1 concorde exactement avec RECAP_DEC_EMP (R01 + R03).
            lines_out: List[Tuple[str, str, str, float, float]] = []
            for b in bens:
                ident = re.sub(r"[^A-Z0-9/]+", "", str(b.get("cin") or "").upper()).ljust(15)[:15]
                nom = str(b.get("nom") or "")[:40].ljust(40)
                if ann_num == 1 and ("irpp" in b or "css" in b):
                    irpp_v = float(b.get("irpp") or 0.0)
                    css_v = float(b.get("css") or 0.0)
                    base_v = float(b.get("base") or 0.0)
                    lines_out.append((ident, nom, "01", base_v, irpp_v))
                    if css_v > 0.0005:
                        lines_out.append((ident, nom, "03", base_v, css_v))
                else:
                    code_s = str(b.get("code_num") or 0).zfill(2)[:2]
                    lines_out.append((ident, nom, code_s, float(b.get("base") or 0.0), float(b.get("montant") or 0.0)))
            tot_base_f = sum(
                x[3] for x in lines_out
                if not (ann_num == 1 and x[2] == "03")
            )
            tot_ret_f = sum(x[4] for x in lines_out)
            for idx, (ident, nom, code_s, b_val, r_val) in enumerate(lines_out, start=1):
                f.write(
                    f"L{ann_num}{idx:06d}{ident}{nom}{code_s}"
                    f"{_millimes(b_val)}{_millimes(r_val)}\n"
                )
            # Enregistrement Total (T)
            f.write(f"T{ann_num}{len(lines_out):06d}{_millimes(tot_base_f)}{_millimes(tot_ret_f)}\n")
        created.append(fname)

    # 2) Fichier Récapitulatif RECAP
    recap_path = os.path.join(output_dir, f"RECAP_DEC_EMP_{annee}.txt")
    with open(recap_path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(f"E0{mf_clean}{annee:04d}{(soc.raison_sociale or '')[:40].ljust(40)}\n")
        for r in data["retenues"]:
            f.write(
                f"R{int(r['code']):02d}{int(r['annexe'])}"
                f"{_millimes(r['base'])}{_millimes(r['montant'])}\n"
            )
        f.write(f"T0{len(data['retenues']):04d}{_millimes(data['total_base'])}{_millimes(data['total_montant'])}\n")
    created.append(recap_path)

    # 3) Fichier CSV de contrôle Excel
    csv_path = os.path.join(output_dir, f"CONTROLE_DEC_EMP_{annee}.csv")
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Annexe", "Code", "Beneficiaire", "CIN_ou_MF", "Assiette_DT", "Retenue_DT"])
        for ann_num in range(1, 8):
            for b in data["annexes"].get(ann_num) or []:
                w.writerow([
                    f"Annexe {ann_num}",
                    b.get("code", ""),
                    b.get("nom", ""),
                    b.get("cin", ""),
                    f"{float(b.get('base') or 0.0):.3f}",
                    f"{float(b.get('montant') or 0.0):.3f}",
                ])
    created.append(csv_path)
    return created


# =============================================================================
#  DIALOGUE PYSIDE6 : CONTRÔLE, PRÉVISUALISATION ET EXPORT DÉCLARATION EMPLOYEUR
# =============================================================================

class DecEmployeurDialog:
    """Dialogue interactif de contrôle et d'édition de la Déclaration Employeur Annuelle."""

    @staticmethod
    def generate_and_open(parent: Any, db_manager: Any, declaration: Any, societe: Any = None) -> Optional[str]:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import (
            QApplication,
            QComboBox,
            QDialog,
            QFileDialog,
            QGroupBox,
            QHBoxLayout,
            QLabel,
            QPushButton,
            QSpinBox,
            QTableWidget,
            QTableWidgetItem,
            QTabWidget,
            QVBoxLayout,
            QWidget,
        )
        from paie_pdf_qt import afficher_apercu_pdf

        soc_obj = societe or (getattr(declaration, "societe", None) if declaration else None)
        if not soc_obj:
            styled_warning(parent, "Attention", "Veuillez sélectionner une société.")
            return None

        soc_id = int(soc_obj.id)
        default_year = int(declaration.annee) if declaration else date.today().year

        class _Dialog(QDialog):
            def __init__(self):
                super().__init__(parent)
                self.setWindowTitle(f"Déclaration Employeur Annuelle — {soc_obj.raison_sociale}")
                self.resize(980, 680)
                self._data: Optional[Dict[str, Any]] = None
                self._build_ui()
                self._reload()

            def _build_ui(self) -> None:
                vl = QVBoxLayout(self)
                vl.setContentsMargins(12, 10, 12, 10)
                vl.setSpacing(8)

                # Barre supérieure Exercice + Actualiser
                top = QHBoxLayout()
                top.addWidget(QLabel(f"<b>Société :</b> {soc_obj.raison_sociale}  |  <b>MF :</b> {soc_obj.identifiant_fiscal or '—'}"))
                top.addStretch()
                top.addWidget(QLabel("<b>Exercice :</b>"))
                self._sp_annee = QSpinBox()
                self._sp_annee.setRange(2015, 2040)
                self._sp_annee.setValue(default_year)
                self._sp_annee.valueChanged.connect(lambda _v: self._reload())
                top.addWidget(self._sp_annee)
                btn_ref = QPushButton("🔄 Actualiser")
                btn_ref.clicked.connect(self._reload)
                top.addWidget(btn_ref)
                vl.addLayout(top)

                # Bandeau KPIs & Alerte cohérence
                self._lbl_kpi = QLabel("")
                self._lbl_kpi.setWordWrap(True)
                self._lbl_kpi.setStyleSheet(
                    "background:#EFF6FF;border:1px solid #BFDBFE;border-radius:6px;"
                    "padding:8px;color:#1E3A8A;font-size:9.5pt;"
                )
                vl.addWidget(self._lbl_kpi)

                # Onglets Récapitulatif | Annexes I à VII
                tabs = QTabWidget()
                self._tbl_recap = QTableWidget(0, 7)
                self._tbl_recap.setHorizontalHeaderLabels([
                    "Code", "Intitulé DGI", "Annexe", "Assiette Annuelle (DT)",
                    "Retenue Annuelle (DT)", "Nb Bénéf.", "Écart Détail (DT)",
                ])
                self._tbl_recap.horizontalHeader().setStretchLastSection(True)
                tabs.addTab(self._tbl_recap, "📊 Récapitulatif Annuel par Code")

                ann_w = QWidget()
                avl = QVBoxLayout(ann_w)
                ahl = QHBoxLayout()
                ahl.addWidget(QLabel("<b>Annexe :</b>"))
                self._cb_annexe = QComboBox()
                for n in range(1, 8):
                    self._cb_annexe.addItem(ANNEXE_TITRES[n], userData=n)
                self._cb_annexe.currentIndexChanged.connect(lambda _i: self._fill_annexe_table())
                ahl.addWidget(self._cb_annexe, stretch=1)
                avl.addLayout(ahl)

                self._tbl_ann = QTableWidget(0, 6)
                self._tbl_ann.setHorizontalHeaderLabels([
                    "Bénéficiaire", "CIN / MF", "Code", "Nb Ops / Mois",
                    "Assiette Annuelle (DT)", "Retenue Annuelle (DT)",
                ])
                self._tbl_ann.horizontalHeader().setStretchLastSection(True)
                avl.addWidget(self._tbl_ann, stretch=1)
                tabs.addTab(ann_w, "📑 Détail Annexes I à VII")
                vl.addWidget(tabs, stretch=1)

                # Boutons d'action
                bar = QHBoxLayout()
                btn_pdf_full = QPushButton("🖨️ État PDF Complet (Aperçu & Imprimer)")
                btn_pdf_full.setStyleSheet("background:#1E3A8A;color:white;font-weight:bold;padding:7px 14px;border-radius:5px;")
                btn_pdf_full.clicked.connect(self._export_rapport_complet)
                bar.addWidget(btn_pdf_full)

                btn_tpl = QPushButton("📋 Template Officiel DEC_EMPL_2022.pdf")
                btn_tpl.setStyleSheet("background:#0F766E;color:white;font-weight:bold;padding:7px 14px;border-radius:5px;")
                btn_tpl.clicked.connect(self._export_template_officiel)
                bar.addWidget(btn_tpl)

                btn_dgi = QPushButton("💾 Support Magnétique DGI (ANXEMP 1–7)")
                btn_dgi.setStyleSheet("background:#7C3AED;color:white;font-weight:bold;padding:7px 14px;border-radius:5px;")
                btn_dgi.clicked.connect(self._export_support_dgi)
                bar.addWidget(btn_dgi)

                bar.addStretch()
                btn_close = QPushButton("Fermer")
                btn_close.clicked.connect(self.reject)
                bar.addWidget(btn_close)
                vl.addLayout(bar)

            def _reload(self) -> None:
                an = self._sp_annee.value()
                session = db_manager.get_session()
                if not session:
                    return
                try:
                    self._data = charger_declaration_employeur_annuelle(session, soc_id, an)
                finally:
                    session.close()

                d = self._data
                ec_txt = (
                    f"<span style='color:#DC2626;'><b>⚠️ {len(d['ecarts'])} écart(s) entre Global et Détails</b></span>"
                    if d["ecarts"]
                    else "<span style='color:#15803D;'><b>✅ Cohérence Global / Détails OK</b></span>"
                )
                self._lbl_kpi.setText(
                    f"<b>Mois déclarés :</b> {d['nb_mois_declares']}/12  |  "
                    f"<b>Assiette annuelle :</b> {_fmt_dt(d['total_base'])} DT  |  "
                    f"<b>Total Retenues :</b> {_fmt_dt(d['total_montant'])} DT  |  "
                    f"<b>Bénéficiaires cumulés :</b> {d['nb_beneficiaires']}  |  {ec_txt}"
                )

                self._tbl_recap.setRowCount(0)
                for r in d["retenues"]:
                    row = self._tbl_recap.rowCount()
                    self._tbl_recap.insertRow(row)
                    ec = float(r.get("ecart_montant") or 0.0)
                    vals = [
                        str(r["code"]), r["intitule"], f"Annexe {r['annexe']}",
                        _fmt_dt(r["base"]), _fmt_dt(r["montant"]),
                        str(r.get("nb_beneficiaires", 0)),
                        _fmt_dt(ec) if abs(ec) >= 0.005 else "0.000",
                    ]
                    for ci, v in enumerate(vals):
                        it = QTableWidgetItem(v)
                        if ci == 6 and abs(ec) >= 0.010:
                            it.setForeground(QColor("#DC2626"))
                        self._tbl_recap.setItem(row, ci, it)
                self._fill_annexe_table()

            def _fill_annexe_table(self) -> None:
                self._tbl_ann.setRowCount(0)
                if not self._data:
                    return
                ann = int(self._cb_annexe.currentData() or 1)
                bens = self._data["annexes"].get(ann) or []
                for b in bens:
                    row = self._tbl_ann.rowCount()
                    self._tbl_ann.insertRow(row)
                    cnt = b.get("nb_mois") if ann == 1 and "nb_mois" in b else b.get("nb_ops", 1)
                    vals = [
                        str(b.get("nom") or ""), str(b.get("cin") or ""),
                        str(b.get("code") or ""), str(cnt),
                        _fmt_dt(b.get("base")), _fmt_dt(b.get("montant")),
                    ]
                    for ci, v in enumerate(vals):
                        self._tbl_ann.setItem(row, ci, QTableWidgetItem(v))

            def _export_rapport_complet(self) -> None:
                if not self._data:
                    return
                an = self._sp_annee.value()
                tmp = os.path.join(tempfile.gettempdir(), f"declaration_employeur_complet_{an}.pdf")
                try:
                    generer_rapport_declaration_employeur_pdf(tmp, self._data)
                    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", soc_obj.raison_sociale or "Societe")[:25]
                    afficher_apercu_pdf(
                        self, tmp,
                        default_filename=f"Declaration_Employeur_{slug}_{an}.pdf",
                        title=f"Déclaration Employeur Complète — {soc_obj.raison_sociale} ({an})",
                    )
                except Exception as e:
                    logger.error(f"_export_rapport_complet: {e}", exc_info=True)
                    styled_critical(self, "Erreur PDF", str(e))

            def _export_template_officiel(self) -> None:
                if not os.path.exists(TEMPLATE_PATH):
                    styled_critical(self, "Template manquant", f"Template introuvable :\n{TEMPLATE_PATH}")
                    return
                an = self._sp_annee.value()
                try:
                    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                    gen = DecEmployeurPDF(db_manager)
                    path = gen.generate_annuelle(soc_id, an)
                    QApplication.restoreOverrideCursor()
                    styled_info(self, "✅ Déclaration générée", f"Template officiel généré (Exercice {an}) :\n{path}")
                    if sys.platform == "win32":
                        os.startfile(path)
                except Exception as e:
                    QApplication.restoreOverrideCursor()
                    logger.error(f"_export_template_officiel: {e}", exc_info=True)
                    styled_critical(self, "Erreur", str(e))

            def _export_support_dgi(self) -> None:
                if not self._data:
                    return
                out_dir = QFileDialog.getExistingDirectory(self, "Choisir le dossier d'export Support Magnétique DGI")
                if not out_dir:
                    return
                try:
                    files = exporter_support_magnetique_dgi(self._data, out_dir)
                    styled_info(
                        self, "✅ Export DGI terminé",
                        f"{len(files)} fichier(s) généré(s) dans :\n{out_dir}\n\n"
                        + "\n".join(f"• {os.path.basename(p)}" for p in files),
                    )
                except Exception as e:
                    logger.error(f"_export_support_dgi: {e}", exc_info=True)
                    styled_critical(self, "Erreur Export DGI", str(e))

        dlg = _Dialog()
        dlg.exec()
        return None
