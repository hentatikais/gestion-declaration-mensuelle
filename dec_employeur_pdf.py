#!/usr/bin/env python3
from __future__ import annotations
from msgbox_qt import styled_critical, styled_info, styled_warning
# -*- coding: utf-8 -*-
"""
dec_employeur_pdf.py
====================
Impression sur le template officiel DEC_EMPL_2022.pdf (26 pages, A4, RTL).

Technique : overlay ReportLab transparent fusionné sur le template via pypdf.

Coordonnées mesurées avec pdfplumber directement sur le template.

Structure du template (RTL — tableau lu de droite à gauche) :
  Page 1  : En-tête — identifiant fiscal, raison sociale, adresse, mois/année
  Pages 2-3 : Tableau récapitulatif retenues
    Cols p2 : [Montant x<113] [Taux 113-215] [Base 215-315] [Description 315-553]
    Cols p3 : [Montant x<104] [Taux 104-227] [Base 227-323] [Description 323-568]
  Pages 4-24 : Annexes I-VII (listes nominatives des bénéficiaires)
  Page 26 : Signature / dépôt

Mapping codes internes → lignes du tableau DGI :
  Les codes DGI (10-28) du template correspondent aux libellés officiels arabes.
  Nos codes internes (1-49) sont mappés manuellement vers ces lignes.
"""

import io
import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional, TypedDict

logger = logging.getLogger(__name__)

try:
    import arabic_reshaper
    from bidi.algorithm import get_display
    ARABIC_SUPPORT = True
except ImportError:
    ARABIC_SUPPORT = False


def _resource(rel: str) -> str:
    base = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).parent
    return str(base / rel)


TEMPLATE_PATH = _resource('templates/DEC_EMPL_2022.pdf')

# ── Coordonnées page 1 (mesurées) ────────────────────────────────────────────
P1_ANNEE_CX  = [37.70, 56.40, 75.10, 93.85]  # centres x des 4 cases année
P1_ANNEE_TOP = 93.2
P1_MOIS_CX   = [37.70, 56.40]                 # centres x des 2 cases mois
P1_MOIS_TOP  = 191.3
P1_NOM_X, P1_NOM_Y  = 46.0, 158.4
P1_ADR_X, P1_ADR_Y  = 49.0, 172.2
P1_IF_X,  P1_IF_Y   = 198.0, 167.0
P1_CP_X,  P1_CP_Y   = 198.0, 192.9

# ── Coordonnées pages 2-3 (tableau récapitulatif) ─────────────────────────────
# Page 2 : colonnes RTL
P2_X_MONT = 108.0   # x_right colonne MONTANT (x=27→113)
P2_X_BASE = 310.0   # x_right colonne BASE    (x=215→315)
# Page 3 : colonnes RTL
P3_X_MONT = 100.0   # x_right colonne MONTANT (x=12→104)
P3_X_BASE = 319.0   # x_right colonne BASE    (x=227→323)

# Mapping code interne → (page, top_montant, top_base)
# Basé sur la lecture du template + correspondance DGI officielle
CODE_TO_ROW = {
    # Page 1 — DGI §1-9
    1:  (1, 450.0, 450.0),   # Salaires régime commun
    2:  (1, 423.5, 423.5),   # Salaires étrangers
    3:  (1, 386.0, 386.0),   # CSS
    4:  (1, 333.5, 333.5),   # Commissions PP résidents
    5:  (1, 320.0, 320.0),   # Commissions PM résidents
    6:  (1, 282.0, 282.0),   # Commissions PP non-résidents
    7:  (1, 269.5, 269.5),   # Commissions PM non-résidents
    8:  (1, 245.0, 245.0),   # Honoraires PP non réels
    9:  (1, 220.0, 220.0),   # Honoraires PM / PP réels
    10: (1, 197.0, 197.0),   # Artistes et créateurs
    11: (1, 164.5, 164.5),   # Loyers d'hôtels
    12: (1, 143.5, 143.5),   # Rémunérations efficacité des services

    # Page 2 — DGI §10-17
    13: (2, 56.4, 54.1),     # Dépôts d'épargne
    14: (2, 140.6, 141.7),   # Autres RCM résidents - PP
    15: (2, 140.6, 141.7),   # Autres RCM résidents - PM
    16: (2, 154.4, 155.5),   # Autres RCM non-résidents - PP
    17: (2, 154.4, 155.5),   # Autres RCM non-résidents - PM
    18: (2, 202.7, 255.8),   # Dividendes PP résidentes
    19: (2, 256.8, 268.4),   # Dividendes PM résidentes / non-résidents
    20: (2, 293.6, 296.1),   # Jetons de présence résidents - PP
    21: (2, 306.3, 308.7),   # Jetons de présence résidents - PM
    22: (2, 332.7, 332.7),   # Jetons de présence non-résidents - PP
    23: (2, 359.2, 359.2),   # Jetons de présence non-résidents - PM
    24: (2, 411.0, 411.0),   # Rémunérations travail temporaire
    25: (2, 436.2, 439.7),   # Intérêts prêts banques non résidentes
    26: (2, 474.3, 477.7),   # Cession immobilière - résidents
    27: (2, 474.3, 477.7),   # Cession immobilière - non-résidents PP
    28: (2, 474.3, 477.7),   # Cession immobilière - non-résidents PM
    29: (2, 535.2, 535.2),   # Achats >= 1000 DT (IS 15%)
    30: (2, 535.2, 535.2),   # Achats >= 1000 DT (IS 10%)
    31: (2, 535.2, 535.2),   # Achats >= 1000 DT (indiv 2/3)
    32: (2, 535.2, 535.2),   # Achats >= 1000 DT (autres)

    # Page 3 — DGI §18-28
    33: (3, 56.4, 54.1),     # TVA organismes publics
    34: (3, 81.7, 78.2),     # TVA opérations non-résidents
    35: (3, 106.9, 100.1),   # Non-résidents chantiers < 6 mois
    36: (3, 161.0, 163.3),   # Non-résidents stable sans existence (RFP)
    37: (3, 175.9, 178.2),   # Non-résidents stable sans existence (autres)
    38: (3, 228.8, 231.1),   # Avance sur ventes forfaitaires
    40: (3, 302.4, 302.4),   # Cession actions non-résidents PP
    41: (3, 317.4, 317.4),   # Cession actions non-résidents PM
    42: (3, 361.1, 361.1),   # Autres rémunérations non-résidents PP
    43: (3, 374.9, 374.9),   # Autres rémunérations non-résidents PM
    44: (3, 412.0, 412.0),   # Régime fiscal privilégié
    45: (3, 443.1, 443.1),   # Commissions distributeurs télécoms PP
    46: (3, 458.1, 458.1),   # Commissions distributeurs télécoms PM
    48: (3, 488.0, 488.0),   # Gains de jeux
    49: (3, 535.2, 535.2),   # Ventes distributeurs ≤ 20 000 DT
}

# ── Coordonnées annexes (pages 5-24) ─────────────────────────────────────────
# Structure mesurée sur chaque page de données
class AnnexePageConfig(TypedDict):
    nom: float
    cin: float
    code: float
    base: float
    montant: float
    rows: list[float]

ANNEXE_PAGE_MAP: dict[int, AnnexePageConfig] = {
    5:  {'nom':209.0,'cin':301.0,'code':443.0,'base':509.0,'montant':549.0,
         'rows':[176.8,198.0,219.1,240.4,261.5,282.7,304.0,325.1,346.4,367.6,
                 388.7,410.0,431.2,452.3,473.6,494.8,516.0,537.2,558.4,579.5,
                 600.8,622.0,643.2,664.4,685.7]},
    6:  {'nom':211.0,'cin':273.0,'code':378.0,'base':434.0,'montant':498.0,
         'rows':[205.7,226.9,248.2,269.3,290.6,311.8,332.9,354.2,375.4,396.5,
                 417.8,439.0,460.1,481.4,502.6,523.8,545.0,566.2,587.3,608.6,
                 629.8,651.0,672.2]},
    8:  {'nom': 56.0,'cin':203.0,'code':283.0,'base':410.0,'montant':531.0,
         'rows':[233.1,254.9,276.3,298.0,319.4,340.4,361.5,383.1,403.5,425.0,
                 446.0,467.5,489.0,510.6,532.3,553.3,574.8,596.3,617.7,639.2,
                 660.7,682.3]},
    9:  {'nom':164.0,'cin':206.0,'code':291.0,'base':376.0,'montant':426.0,
         'rows':[132.0,153.5,174.9,196.4,217.8,239.3,260.8,282.2,303.7,325.2,
                 346.6,368.1,389.5,411.0,432.5,454.0,475.4,496.9,518.3,539.8,
                 561.2,582.7,604.2,625.6,647.1,668.6]},
    11: {'nom':155.0,'cin':233.0,'code':389.0,'base':465.0,'montant':538.0,
         'rows':[172.1,196.8,221.7,246.4,271.2,296.0,320.7,345.5,370.3,395.0,
                 419.8,444.6,469.3,494.1,518.9,543.7,568.4,593.2,618.0,642.7,
                 667.5,692.3]},
    12: {'nom': 29.0,'cin':121.0,'code':220.0,'base':312.0,'montant':405.0,
         'rows':[264.7,288.4,311.9,335.6,359.2,382.7,406.3,429.9,453.5,477.0,
                 500.6,524.2,547.8,571.4,594.9,618.5,642.1,665.7,689.2]},
    14: {'nom': 56.0,'cin':196.0,'code':290.0,'base':393.0,'montant':531.0,
         'rows':[284.8,306.0,327.2,348.4,369.6,390.8,412.0,433.2,454.4,475.6,
                 496.9,518.0,539.2,560.5,581.6,602.8,624.1,645.2,666.5,687.7,
                 708.8,730.1]},
    15: {'nom': 29.0,'cin': 65.0,'code':319.0,'base':383.0,'montant':454.0,
         'rows':[261.7,283.0,304.2,325.4,346.6,367.8,389.0,410.2,431.4,452.6,
                 473.8,495.1,516.2,537.4,558.7]},
    17: {'nom': 35.0,'cin':196.0,'code':290.0,'base':393.0,'montant':531.0,
         'rows':[264.1,285.3,306.5,327.8,348.9,370.1,391.4,412.5,433.7,455.0,
                 476.1,497.3,518.5,539.7,561.0,582.1,603.3,624.5,645.7,666.9]},
    18: {'nom': 48.0,'cin':113.0,'code':184.0,'base':302.0,'montant':415.0,
         'rows':[100.0,120.0,140.0,160.0,180.0,200.0,220.0,240.0,260.0,280.0,
                 300.0,320.0,340.0,360.0,380.0,400.0,420.0,440.0,460.0,480.0,
                 500.0,520.0,540.0,560.0,580.0,600.0]},
    20: {'nom': 41.0,'cin':209.0,'code':327.0,'base':412.0,'montant':490.0,
         'rows':[274.9,296.2,317.3,338.6,359.8,380.9,402.2,423.4,444.5,465.8,
                 487.0,508.1,529.4,550.6,571.8,593.0,614.2,635.3,656.6,677.7,699.0]},
    21: {'nom': 93.0,'cin':219.0,'code':341.0,'base':469.0,'montant':530.0,
         'rows':[195.6,216.9,238.0,259.2,280.5,301.6,322.8,344.1,365.2,386.4,
                 407.6,428.8,450.0,471.2,492.4,513.7,534.8,556.0,577.3,598.5]},
    23: {'nom': 35.0,'cin':196.0,'code':290.0,'base':393.0,'montant':531.0,
         'rows':[236.5,257.7,278.9,300.2,321.3,342.5,363.8,384.9,406.1,427.4,
                 448.5,469.7,491.0,512.1,533.3,554.5,575.7,596.9,618.1,639.3,
                 660.6,681.7]},
    24: {'nom': 40.0,'cin':153.0,'code':274.0,'base':430.0,'montant':494.0,
         'rows':[189.5,210.6,231.9,253.1,274.2,295.5,316.7,337.8,359.1,380.3,
                 401.4,422.7,443.9,465.0,486.3,507.5,528.7,549.9,571.0,592.3,
                 613.5,634.6,655.9,677.1]},
}

# Pages de données par annexe
ANNEXE_DATA_PAGES = {
    1: [5, 6],    # Annexe I  : salaires
    2: [8, 9],    # Annexe II : honoraires, commissions, loyers
    3: [11, 12],  # Annexe III: revenus mobiliers
    4: [14, 15],  # Annexe IV : non-résidents
    5: [17, 18],  # Annexe V  : autres
    6: [20, 21],  # Annexe VI : marchés
    7: [23, 24],  # Annexe VII: tiers
}

# Mapping code interne → annexe (I à VII)
CODE_TO_ANNEXE = {}
for c in [1, 2, 3]:                                           CODE_TO_ANNEXE[c] = 1
for c in [4, 5, 6, 7, 8, 9, 10, 11, 12, 24]:                  CODE_TO_ANNEXE[c] = 2
for c in [13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 25, 26, 27, 28]: CODE_TO_ANNEXE[c] = 3
for c in [35, 36, 37, 40, 41, 42, 43, 44]:                    CODE_TO_ANNEXE[c] = 4
for c in [29, 30, 31, 32, 38]:                                CODE_TO_ANNEXE[c] = 5
for c in [33, 34]:                                            CODE_TO_ANNEXE[c] = 6
for c in [45, 46, 48, 49]:                                    CODE_TO_ANNEXE[c] = 7


def _prep(text: str) -> str:
    if ARABIC_SUPPORT and any('\u0600' <= c <= '\u06FF' for c in text):
        try:
            return get_display(arabic_reshaper.reshape(text))
        except Exception as e:
            logger.debug(f"arabic reshape: {e}")
    return text


# ─────────────────────────────────────────────────────────────────────────────
class DecEmployeurPDF:

    def __init__(self, db_manager, template_path: str | None = None):
        self.db = db_manager
        self.template = template_path or TEMPLATE_PATH

    # ── Interface publique ────────────────────────────────────────────────────

    def generate(self, declaration_id: int, output_path: str | None = None) -> str:
        """Génère le PDF de la déclaration employeur."""
        session = self.db.get_session()
        try:
            data = self._load_data(session, declaration_id)
        finally:
            session.close()

        if not output_path:
            try:
                from config_manager import APP_DIR
                out_dir = Path(APP_DIR) / "etats_retenues"
            except ImportError:
                out_dir = Path(__file__).parent / "etats_retenues"
            out_dir.mkdir(parents=True, exist_ok=True)
            soc = data['societe'].raison_sociale[:15].replace(' ', '_').replace('/', '_')
            output_path = str(
                out_dir / f"dec_emploi_{soc}_{data['decl'].mois:02d}_{data['decl'].annee}.pdf")

        overlays = self._build_overlay(data)
        self._merge(overlays, output_path)
        logger.info(f"✅ Déclaration employeur : {output_path}")
        return output_path

    # ── Chargement données ────────────────────────────────────────────────────

    def _load_data(self, session, declaration_id: int) -> dict:
        from models import DeclarationMensuelle, RetenueSource, RetenueDetail
        from sqlalchemy.orm import joinedload

        decl = (session.query(DeclarationMensuelle)
                .options(joinedload(DeclarationMensuelle.societe))
                .filter_by(id=declaration_id).first())
        if not decl:
            raise ValueError(f"Déclaration {declaration_id} introuvable")

        retenues = (session.query(RetenueSource)
                    .filter_by(declaration_id=declaration_id)
                    .order_by(RetenueSource.code).all())

        retenues_data = []
        for r in retenues:
            details = (session.query(RetenueDetail)
                       .filter_by(retenue_id=r.id)
                       .order_by(RetenueDetail.nom_beneficiaire).all())
            retenues_data.append({
                'code': r.code, 'intitule': r.intitule or '',
                'base': r.assiette or 0, 'taux': r.taux or 0,
                'montant': r.montant or 0, 'details': details,
            })

        return {'decl': decl, 'societe': decl.societe, 'retenues': retenues_data}

    # ── Construction overlay ──────────────────────────────────────────────────

    def _build_overlay(self, data: dict) -> dict:
        from reportlab.pdfgen import canvas as rlab  # type: ignore[import-untyped]
        from reportlab.lib.pagesizes import A4  # type: ignore[import-untyped]
        PW, PH = A4  # 595.28 × 841.89

        pages = {}

        def new_c():
            """Crée une nouvelle page dans le canvas ReportLab."""
            buf = io.BytesIO()
            c = rlab.Canvas(buf, pagesize=A4)
            return c, buf

        def flush(c, buf, pg):
            """Finalise et sauvegarde le document PDF."""
            c.showPage()
            c.save()
            pages[pg] = buf.getvalue()

        def put(c, x, y_top, text, size=7.5, align='left', bold=False):
            """Écrit du texte. y_top = coordonnée depuis le haut de la page."""
            if not text:
                return
            s = _prep(str(text))
            c.setFont('Helvetica-Bold' if bold else 'Helvetica', size)
            c.setFillColorRGB(0.0, 0.0, 0.45)
            y = PH - y_top - size * 0.25
            if align == 'right':
                c.drawRightString(x, y, s)
            elif align == 'center':
                c.drawCentredString(x, y, s)
            else:
                c.drawString(x, y, s)

        def num(c, x_right, y_top, val, size=7.0, dec=3):
            """Format FR : 1 500,000"""
            if not val:
                return
            try:
                v = float(val)
                if v == 0:
                    return
                s = f"{v:,.{dec}f}".replace(',', '\xa0').replace('.', ',')
                put(c, x_right, y_top, s, size=size, align='right')
            except (TypeError, ValueError) as e:
                logger.debug(f"_draw_value: {e}")

        soc  = data['societe']
        decl = data['decl']

        # ── PAGE 1 : en-tête ────────────────────────────────────────────────
        c, buf = new_c()

        for i, ch in enumerate(str(decl.annee).zfill(4)):
            put(c, P1_ANNEE_CX[i], P1_ANNEE_TOP + 1, ch,
                size=9, align='center', bold=True)

        for i, ch in enumerate(str(decl.mois).zfill(2)):
            put(c, P1_MOIS_CX[i], P1_MOIS_TOP + 1, ch,
                size=9, align='center', bold=True)

        # Agréger par (page, top) pour cumuler si plusieurs codes vont à la même ligne
        from collections import defaultdict
        row_agg: dict[tuple, dict] = defaultdict(lambda: {'base': 0.0, 'montant': 0.0})

        for r in data['retenues']:
            if r['montant'] <= 0:
                continue
            code = r['code']
            row = CODE_TO_ROW.get(code)
            if row is None:
                logger.debug(f"Code {code} sans mapping DGI — ignoré tableau récap")
                continue
            pg, top_m, top_b = row
            row_agg[(pg, top_m, top_b)]['base']    += r['base']
            row_agg[(pg, top_m, top_b)]['montant'] += r['montant']

        put(c, P1_NOM_X, P1_NOM_Y + 2, soc.raison_sociale[:60], size=7)
        put(c, P1_ADR_X, P1_ADR_Y + 2, (soc.adresse or '')[:70], size=7)
        put(c, P1_IF_X,  P1_IF_Y  + 2, soc.identifiant_fiscal or '', size=7.5, bold=True)
        put(c, P1_CP_X,  P1_CP_Y  + 2, getattr(soc, 'code_postal', '') or '', size=7)

        # Écrire les retenues de la page 1 directement dans le canvas de la page 1 avant de le flusher
        for (pg, top_m, top_b), vals in row_agg.items():
            if pg == 1:
                num(c, P2_X_BASE, top_b + 4, vals['base'],    size=7)
                num(c, P2_X_MONT, top_m + 4, vals['montant'], size=7)

        flush(c, buf, 1)

        # ── PAGES 2-3 : tableau récapitulatif ───────────────────────────────
        # Écrire par page (uniquement pour 2 et 3, car 1 est déjà écrit et flushé)
        for pg in [2, 3]:
            entries = {k: v for k, v in row_agg.items() if k[0] == pg}
            if not entries:
                continue
            c, buf = new_c()
            x_mont = P2_X_MONT if pg == 2 else P3_X_MONT
            x_base = P2_X_BASE if pg == 2 else P3_X_BASE
            for (_, top_m, top_b), vals in entries.items():
                num(c, x_base, top_b + 4, vals['base'],    size=7)
                num(c, x_mont, top_m + 4, vals['montant'], size=7)
            flush(c, buf, pg)

        # ── ANNEXES : pages 5-24 ────────────────────────────────────────────
        # Regrouper les détails par annexe
        annexe_bens: dict[int, list] = {i: [] for i in range(1, 8)}
        for r in data['retenues']:
            ann = CODE_TO_ANNEXE.get(r['code'], 2)
            for d in r['details']:
                cin_or_if = (d.cin_beneficiaire or
                             d.identifiant_fiscal_beneficiaire or '')
                annexe_bens[ann].append({
                    'nom':     (d.nom_beneficiaire or '')[:24],
                    'cin':     cin_or_if[:14],
                    'code':    str(r['code']),
                    'base':    d.base_retenue or 0,
                    'montant': d.montant_retenue or 0,
                })

        for ann_num, bens in annexe_bens.items():
            if not bens:
                continue
            ben_idx = 0
            for pg_num in ANNEXE_DATA_PAGES[ann_num]:
                if ben_idx >= len(bens):
                    break
                pm = ANNEXE_PAGE_MAP.get(pg_num)
                if not pm:
                    continue
                rows = pm['rows']
                col_nom = pm['nom']
                col_cin = pm['cin']
                col_code = pm['code']
                col_base = pm['base']
                col_montant = pm['montant']
                c, buf = new_c()
                for row_top in rows:
                    if ben_idx >= len(bens):
                        break
                    b = bens[ben_idx]
                    ben_idx += 1
                    put(c, col_nom + 1,     row_top + 3, b['nom'],  size=6.0)
                    put(c, col_cin + 1,     row_top + 3, b['cin'],  size=6.0)
                    # Code retenue centré entre colonnes code et base
                    cx_code = (col_code + col_base) / 2
                    put(c, cx_code, row_top + 3, b['code'], size=6.5, align='center')
                    num(c, col_base    + 28, row_top + 3, b['base'],    size=6.5)
                    num(c, col_montant + 28, row_top + 3, b['montant'], size=6.5)
                flush(c, buf, pg_num)

        # ── PAGE 26 : date dépôt ─────────────────────────────────────────────
        c, buf = new_c()
        put(c, 305.0, 88.0, datetime.now().strftime('%d/%m/%Y'), size=8, bold=True)
        flush(c, buf, 26)

        return pages

    # ── Fusion overlay + template ─────────────────────────────────────────────

    def _merge(self, overlays: dict, output_path: str):
        from pypdf import PdfReader, PdfWriter

        reader = PdfReader(self.template)
        writer = PdfWriter()

        for i, tpl_page in enumerate(reader.pages):
            pg_num = i + 1
            if pg_num in overlays:
                ov = PdfReader(io.BytesIO(overlays[pg_num]))
                if ov.pages:
                    tpl_page.merge_page(ov.pages[0])
            writer.add_page(tpl_page)

        with open(output_path, 'wb') as f:
            writer.write(f)


# ─────────────────────────────────────────────────────────────────────────────
class DecEmployeurDialog:

    @staticmethod
    def generate_and_open(parent, db_manager, declaration,
                          societe=None) -> Optional[str]:
        """Génère le PDF et l'ouvre dans le visualiseur système."""
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import Qt

        if not declaration:
            styled_warning(parent, "Attention", "Veuillez charger une déclaration.")
            return None

        if not os.path.exists(TEMPLATE_PATH):
            styled_critical(
                parent, "Template manquant",
                f"Template introuvable :\n{TEMPLATE_PATH}\n\n"
                "Placez DEC_EMPL_2022.pdf dans le dossier templates/.")
            return None

        try:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            gen = DecEmployeurPDF(db_manager)
            path = gen.generate(declaration.id)
            QApplication.restoreOverrideCursor()
            styled_info(parent, "✅ Déclaration générée", f"Déclaration employeur :\n{path}")
            if sys.platform == 'win32':
                os.startfile(path)
            elif sys.platform == 'darwin':
                os.system(f"open '{path}'")
            else:
                os.system(f"xdg-open '{path}'")
            return path
        except Exception as e:
            QApplication.restoreOverrideCursor()
            import traceback; traceback.print_exc()
            styled_critical(parent, "Erreur", str(e))
            return None
