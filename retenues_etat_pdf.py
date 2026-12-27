#!/usr/bin/env python3
from __future__ import annotations
from contextlib import contextmanager
# -*- coding: utf-8 -*-
"""
retenues_etat_pdf.py
====================
Générateur PDF des états des retenues à la source — Version fusionnée.

Combine :
  - Moteur Platypus (legacy)      : robustesse, pagination auto, texte long
  - Charte graphique DGI (v2)     : en-tête officiel, couleurs, zone signature
  - Chargement données legacy     : filtre retenue_id, montant > 0
  - Format nombre FR              : 1 500,000 D
  - Support arabe optionnel       : arabic_reshaper + bidi
  - Méthodes étendues (v2)        : annuel, fiche bénéficiaire, multi-pages

Méthodes publiques :
  generate_etat_global(declaration_id)               → PDF état récap mensuel
  generate_etat_detaille(declaration_id)             → PDF détail par code + page récap
  generate_etat_par_beneficiaire(declaration_id, nom) → PDF fiche individuelle mensuelle
  generate_all_etats(declaration_id)                 → dict {global, detail}
  etat_annuel(societe_id, annee)                     → PDF synthèse 12 mois
  fiche_beneficiaire(societe_id, annee, nom, mois)   → PDF fiche annuelle ou mensuelle
  etat_beneficiaires_mensuel(declaration_id)         → PDF toutes fiches en un fichier
"""

import os
import sys
import logging
from datetime import datetime
from pathlib import Path

# ── ReportLab Platypus ────────────────────────────────────────────────────────
from reportlab.lib import colors  # type: ignore[import-untyped]
from reportlab.lib.pagesizes import A4  # type: ignore[import-untyped]
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle  # type: ignore[import-untyped]
from reportlab.lib.units import mm  # type: ignore[import-untyped]
from reportlab.platypus import (  # type: ignore[import-untyped]
    SimpleDocTemplate, Table, TableStyle, Paragraph,
    Spacer, PageBreak, KeepTogether, HRFlowable
)
from reportlab.pdfbase import pdfmetrics  # type: ignore[import-untyped]
from reportlab.pdfbase.ttfonts import TTFont  # type: ignore[import-untyped]

logger = logging.getLogger(__name__)

# ── Support arabe ─────────────────────────────────────────────────────────────
try:
    import arabic_reshaper
    from bidi.algorithm import get_display
    ARABIC_SUPPORT = True
except ImportError:
    ARABIC_SUPPORT = False
    logger.debug("arabic_reshaper/bidi non installé — arabe non reconfiguré.")

# ── Chemins ───────────────────────────────────────────────────────────────────
def _get_output_dir() -> str:
    try:
        from config_manager import APP_DIR
        d = Path(APP_DIR) / "etats_retenues"
    except ImportError:
        if getattr(sys, 'frozen', False):
            base = Path(sys.executable).parent
        else:
            base = Path(__file__).parent
        d = base / "etats_retenues"
    d.mkdir(parents=True, exist_ok=True)
    return str(d)

def _resource_path(rel: str) -> str:
    if getattr(sys, 'frozen', False):
        base = Path(sys.executable).parent
    else:
        base = Path(__file__).parent
    return str(base / rel)

# ── Constantes couleurs DGI ───────────────────────────────────────────────────
BLUE_DGI   = colors.HexColor('#153688')   # bleu DGI foncé
BLUE_LIGHT = colors.HexColor('#DCE6F5')   # bleu pâle (sous-en-tête)
BLUE_MID   = colors.HexColor('#0078D4')   # bleu moyen (totaux, liens)
GREY_LIGHT = colors.HexColor('#F5F5F5')   # alterné lignes
GREY_DARK  = colors.HexColor('#444444')
WHITE      = colors.white

from constants import MOIS_NOMS


# ─────────────────────────────────────────────────────────────────────────────
class RetenuesEtatPDF:
    """
    Générateur d'états PDF pour les retenues à la source.
    Interface compatible avec l'appel legacy + méthodes étendues.
    """

    def __init__(self, db_manager, output_dir: str | None = None):
        self.db_manager = db_manager
        self.output_dir = output_dir or _get_output_dir()
        os.makedirs(self.output_dir, exist_ok=True)
        self.styles = getSampleStyleSheet()
        self._setup_styles()
        self._setup_arabic_font()

    @contextmanager
    def _db_session(self):
        """Context manager DB : commit auto, rollback si exception."""
        session = self.db_manager.get_session()
        if session is None:
            raise RuntimeError("Impossible d'obtenir une session DB")
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


    # ── Styles ────────────────────────────────────────────────────────────────

    def _setup_arabic_font(self):
        self.arabic_font = None
        paths = [
            _resource_path('fonts/DejaVuSans.ttf'),
            _resource_path('DejaVuSans.ttf'),
            'C:/Windows/Fonts/arial.ttf',
            '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
        ]
        for p in paths:
            if os.path.exists(p):
                try:
                    pdfmetrics.registerFont(TTFont('Arabic', p))
                    self.arabic_font = 'Arabic'
                    break
                except Exception as e:
                    logger.debug(f"arabic font register: {e}")

    def _setup_styles(self):
        add = self.styles.add

        add(ParagraphStyle('DGITitle',
            parent=self.styles['Heading1'], fontSize=14, alignment=1,
            spaceAfter=4, textColor=WHITE, fontName='Helvetica-Bold'))

        add(ParagraphStyle('DGISubtitle',
            parent=self.styles['Normal'], fontSize=10, alignment=1,
            spaceAfter=2, textColor=colors.HexColor('#C8D8F0'),
            fontName='Helvetica'))

        add(ParagraphStyle('DGIPeriod',
            parent=self.styles['Normal'], fontSize=8, alignment=1,
            spaceAfter=0, textColor=colors.HexColor('#A0B8D8')))

        add(ParagraphStyle('InfoSociete',
            parent=self.styles['Normal'], fontSize=9,
            leading=14, spaceAfter=2, textColor=GREY_DARK))

        add(ParagraphStyle('SectionTitle',
            parent=self.styles['Heading2'], fontSize=10, alignment=0,
            spaceBefore=6, spaceAfter=3,
            textColor=BLUE_DGI, fontName='Helvetica-Bold'))

        add(ParagraphStyle('TableHeader',
            parent=self.styles['Normal'], fontSize=8.5, alignment=1,
            textColor=WHITE, fontName='Helvetica-Bold'))

        add(ParagraphStyle('TableHeaderL',
            parent=self.styles['Normal'], fontSize=8.5, alignment=0,
            textColor=WHITE, fontName='Helvetica-Bold'))

        add(ParagraphStyle('Cell',
            parent=self.styles['Normal'], fontSize=8, alignment=0,
            textColor=GREY_DARK))

        add(ParagraphStyle('CellR',
            parent=self.styles['Normal'], fontSize=8, alignment=2,
            textColor=GREY_DARK))

        add(ParagraphStyle('CellC',
            parent=self.styles['Normal'], fontSize=8, alignment=1,
            textColor=GREY_DARK))

        add(ParagraphStyle('TotalL',
            parent=self.styles['Normal'], fontSize=9, alignment=0,
            textColor=BLUE_DGI, fontName='Helvetica-Bold'))

        add(ParagraphStyle('TotalR',
            parent=self.styles['Normal'], fontSize=9, alignment=2,
            textColor=BLUE_DGI, fontName='Helvetica-Bold'))

        add(ParagraphStyle('Footer',
            parent=self.styles['Normal'], fontSize=7, alignment=0,
            textColor=colors.HexColor('#888888'), fontName='Helvetica-Oblique'))

    # ── Utilitaires ───────────────────────────────────────────────────────────

    def _prepare_text(self, text: str) -> str:
        if not text:
            return ""
        s = text
        if ARABIC_SUPPORT and any('\u0600' <= c <= '\u06FF' for c in s):
            try:
                return get_display(arabic_reshaper.reshape(s))
            except Exception as e:
                logger.debug(f"arabic reshape: {e}")
        return s

    def format_number(self, value, decimals: int = 3) -> str:
        """Format FR : 1 500,000 D (espace milliers, virgule décimale)."""
        try:
            v = float(value) if value is not None else 0.0
            # Format EN puis conversion
            en = f"{v:,.{decimals}f}"       # "1,500.000"
            fr = en.replace(',', '\xa0').replace('.', ',')  # "1 500,000"
            return fr
        except (ValueError, TypeError):
            return f"0,{'0'*decimals}"

    def _taux_str(self, code, taux) -> str:
        """Affiche le taux en % (gère les valeurs stockées en décimal ou déjà en pourcentage)."""
        if code == 1:
            return "Salaire"
        if taux and float(taux) > 0:
            val = float(taux)
            pct = val if (val > 1.0 if code == 34 else val >= 0.5) else (val * 100.0)
            return f"{pct:.1f} %"
        return "Variable"

    def _doc(self, filename: str, landscape_mode: bool = False) -> SimpleDocTemplate:
        psize = A4
        return SimpleDocTemplate(
            filename, pagesize=psize,
            rightMargin=18*mm, leftMargin=18*mm,
            topMargin=16*mm, bottomMargin=18*mm,
        )

    # ── En-tête DGI (Flowable Table) ─────────────────────────────────────────

    def _header_table(self, societe, titre: str, sous_titre: str,
                      periode: str = "") -> Table:
        """Retourne une Table Platypus formant l'en-tête DGI officiel."""
        # Colonne gauche : République
        rep = Paragraph(
            "République Tunisienne<br/>"
            "<font size='7'>Ministère des Finances<br/>"
            "Direction Générale des Impôts</font>",
            ParagraphStyle('rep', parent=self.styles['Normal'],
                           fontSize=8, textColor=WHITE, leading=11))

        # Colonne centre : titre
        ctr_title = Paragraph(titre, self.styles['DGITitle'])
        ctr_sub   = Paragraph(sous_titre, self.styles['DGISubtitle'])
        ctr_per   = Paragraph(periode, self.styles['DGIPeriod']) if periode else Spacer(0, 0)

        # Colonne droite : date génération
        date_p = Paragraph(
            f"Généré le<br/>{datetime.now().strftime('%d/%m/%Y %H:%M')}",
            ParagraphStyle('date', parent=self.styles['Normal'],
                           fontSize=7, textColor=colors.HexColor('#A0B8D8'),
                           alignment=2))

        header = Table(
            [[rep, [ctr_title, ctr_sub, ctr_per], date_p]],
            colWidths=[50*mm, 110*mm, 40*mm]
        )
        header.setStyle(TableStyle([
            ('BACKGROUND',  (0, 0), (-1, -1), BLUE_DGI),
            ('VALIGN',      (0, 0), (-1, -1), 'MIDDLE'),
            ('ALIGN',       (1, 0), (1, 0),   'CENTER'),
            ('ALIGN',       (2, 0), (2, 0),   'RIGHT'),
            ('TOPPADDING',  (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING',(0,0), (-1, -1), 8),
            ('LEFTPADDING', (0, 0), (0, 0),   10),
            ('RIGHTPADDING',(-1,0), (-1, 0),  8),
            ('ROUNDEDCORNERS', [4, 4, 4, 4]),
        ]))
        return header

    def _societe_table(self, societe, extra_lines: list[str] | None = None) -> Table:
        """Bande d'informations société sous l'en-tête."""
        lines = [
            f"<b>Société :</b> {societe.raison_sociale}",
            f"<b>Identifiant fiscal :</b> {societe.identifiant_fiscal or '—'}"
            f"    <b>Matricule TVA :</b> {getattr(societe, 'identifiant_tva', None) or '—'}",
            f"<b>Adresse :</b> {getattr(societe, 'adresse', None) or '—'}",
        ]
        if extra_lines:
            lines.extend(extra_lines)
        content = "<br/>".join(lines)
        p = Paragraph(content, self.styles['InfoSociete'])
        t = Table([[p]], colWidths=[174*mm])
        t.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), BLUE_LIGHT),
            ('BOX',        (0, 0), (-1, -1), 0.5, BLUE_DGI),
            ('TOPPADDING', (0, 0), (-1, -1), 6),
            ('BOTTOMPADDING',(0,0),(-1,-1),  6),
            ('LEFTPADDING',(0,0), (-1, -1),  8),
        ]))
        return t

    def _table_style_base(self, n_rows: int, header_rows: int = 1) -> TableStyle:
        """Style de tableau de base : en-tête bleu, alternance, grille."""
        cmds = [
            # En-tête
            ('BACKGROUND', (0, 0), (-1, header_rows-1), BLUE_DGI),
            ('TEXTCOLOR',  (0, 0), (-1, header_rows-1), WHITE),
            ('FONTNAME',   (0, 0), (-1, header_rows-1), 'Helvetica-Bold'),
            ('FONTSIZE',   (0, 0), (-1, header_rows-1), 8.5),
            ('ALIGN',      (0, 0), (-1, header_rows-1), 'CENTER'),
            ('TOPPADDING', (0, 0), (-1, header_rows-1), 5),
            ('BOTTOMPADDING',(0,0),(-1, header_rows-1), 5),
            # Corps
            ('FONTNAME',   (0, header_rows), (-1, -2), 'Helvetica'),
            ('FONTSIZE',   (0, header_rows), (-1, -2), 8),
            ('TOPPADDING', (0, header_rows), (-1, -2), 3),
            ('BOTTOMPADDING',(0,header_rows),(-1, -2), 3),
            # Grille
            ('GRID',  (0, 0), (-1, -2), 0.4, colors.HexColor('#CCCCCC')),
            ('BOX',   (0, 0), (-1, -2), 0.8, BLUE_DGI),
            # Ligne total (dernière)
            ('BACKGROUND', (0, -1), (-1, -1), BLUE_LIGHT),
            ('FONTNAME',   (0, -1), (-1, -1), 'Helvetica-Bold'),
            ('FONTSIZE',   (0, -1), (-1, -1), 9),
            ('TEXTCOLOR',  (0, -1), (-1, -1), BLUE_DGI),
            ('BOX',        (0, -1), (-1, -1), 1.0, BLUE_DGI),
            ('TOPPADDING', (0, -1), (-1, -1), 4),
            ('BOTTOMPADDING',(0,-1),(-1, -1), 4),
            # Alternance
            *[('BACKGROUND', (0, r), (-1, r), GREY_LIGHT)
              for r in range(header_rows, n_rows - 1, 2)],
            # Alignement vertical
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ]
        return TableStyle(cmds)

    def _footer(self, societe) -> list:
        return [
            Spacer(1, 6*mm),
            HRFlowable(width="100%", thickness=0.5, color=BLUE_DGI),
            Paragraph(
                f"{societe.raison_sociale} — État des retenues à la source — "
                f"Confidentiel — {datetime.now().strftime('%d/%m/%Y')}",
                self.styles['Footer']
            ),
        ]

    # ── Chargement données (logique legacy améliorée) ─────────────────────────

    def _get_retenues_data(self, declaration_id: int) -> dict | None:
        """
        Charge la déclaration, les retenues et leurs détails.
        Utilise retenue_id pour filtrer les détails (précis, comme la version legacy).
        """
        try:
            with self._db_session() as session:
                from models import DeclarationMensuelle, RetenueSource, RetenueDetail
                decl = (session.query(DeclarationMensuelle)
                        .filter_by(id=declaration_id).first())
                if not decl:
                    return None
                retenues = (session.query(RetenueSource)
                            .filter_by(declaration_id=declaration_id)
                            .order_by(RetenueSource.code).all())
                result = {
                    'declaration': decl,
                    'societe':     decl.societe,
                    'retenues':    [],
                }
                for r in retenues:
                    from sqlalchemy import or_
                    details = (session.query(RetenueDetail)
                               .filter(
                                   RetenueDetail.retenue_id == r.id,
                                   or_(RetenueDetail.statut_tej.is_(None), RetenueDetail.statut_tej != 'Annulé'),
                               )
                               .order_by(RetenueDetail.nom_beneficiaire).all())
                    base_tot = sum(d.base_retenue or 0 for d in details) if details else (r.assiette or 0)
                    mon_tot  = sum(d.montant_retenue or 0 for d in details) if details else (r.montant or 0)
                    result['retenues'].append({
                        'code':      r.code,
                        'intitule':  r.intitule,
                        'base':      base_tot,
                        'taux':      r.taux,
                        'montant':   mon_tot,
                        'a_details': bool(details),
                        'details': [{
                            'nom':               d.nom_beneficiaire,
                            'cin':               d.cin_beneficiaire or '—',
                            'identifiant_fiscal':d.identifiant_fiscal_beneficiaire or '—',
                            'base':              d.base_retenue or 0,
                            'taux':              d.taux_retenue or 0,
                            'montant':           d.montant_retenue or 0,
                        } for d in details],
                    })
                return result
        except Exception as e:
            logger.error(f"_get_retenues_data: {e}")
            return None

    # ─────────────────────────────────────────────────────────────────────────
    # MÉTHODE 1 : État global récapitulatif mensuel
    # ─────────────────────────────────────────────────────────────────────────

    def generate_etat_global(self, declaration_id: int,
                             filename: str | None = None) -> str | None:
        """
        État récapitulatif mensuel : une ligne par code de retenue.
        Compatible avec l'appel legacy.
        """
        data = self._get_retenues_data(declaration_id)
        if not data:
            return None

        decl, soc = data['declaration'], data['societe']
        if not filename:
            filename = os.path.join(
                self.output_dir,
                f"etat_global_{soc.raison_sociale[:15].replace(' ','_')}"
                f"_{decl.mois:02d}_{decl.annee}.pdf")

        doc = self._doc(filename)
        elems = []

        # En-tête
        elems.append(self._header_table(
            soc,
            titre="ÉTAT DES RETENUES À LA SOURCE",
            sous_titre="Récapitulatif mensuel",
            periode=f"{MOIS_NOMS.get(decl.mois, str(decl.mois))} {decl.annee}"
        ))
        elems.append(Spacer(1, 3*mm))
        elems.append(self._societe_table(soc, extra_lines=[
            f"<b>Période :</b> {MOIS_NOMS.get(decl.mois, str(decl.mois))} {decl.annee}"
            f"    <b>Déclaration n° :</b> {decl.id}"
        ]))
        elems.append(Spacer(1, 5*mm))

        # Tableau
        H = self.styles
        cols_w = [20*mm, 85*mm, 35*mm, 22*mm, 35*mm]
        rows = [[
            Paragraph("Code",      H['TableHeader']),
            Paragraph("Intitulé",  H['TableHeaderL']),
            Paragraph("Base (D)",  H['TableHeader']),
            Paragraph("Taux",      H['TableHeader']),
            Paragraph("Montant (D)", H['TableHeader']),
        ]]
        total_base = total_mon = 0.0
        for r in data['retenues']:
            if r['montant'] <= 0:
                continue
            rows.append([
                Paragraph(str(r['code']),               H['CellC']),
                Paragraph(self._prepare_text(r['intitule'] or ''), H['Cell']),
                Paragraph(self.format_number(r['base']),H['CellR']),
                Paragraph(self._taux_str(r['code'], r['taux']), H['CellC']),
                Paragraph(self.format_number(r['montant']), H['CellR']),
            ])
            total_base += r['base']
            total_mon  += r['montant']

        rows.append([
            Paragraph("",                                H['TotalL']),
            Paragraph("TOTAL GÉNÉRAL",                   H['TotalL']),
            Paragraph(self.format_number(total_base),    H['TotalR']),
            Paragraph("",                                H['TotalL']),
            Paragraph(self.format_number(total_mon),     H['TotalR']),
        ])

        t = Table(rows, colWidths=cols_w, repeatRows=1)
        t.setStyle(self._table_style_base(len(rows)))
        elems.append(t)
        elems += self._footer(soc)

        doc.build(elems)
        logger.info(f"✅ État global généré : {filename}")
        return filename

    # Alias pour compatibilité avec ma version v2
    def etat_mensuel(self, declaration_id: int) -> str | None:
        """Génère l'état mensuel des retenues à la source."""
        return self.generate_etat_global(declaration_id)

    # ─────────────────────────────────────────────────────────────────────────
    # MÉTHODE 2 : État détaillé par bénéficiaire
    # ─────────────────────────────────────────────────────────────────────────

    def generate_etat_detaille(self, declaration_id: int,
                               filename: str | None = None) -> str | None:
        """
        État détaillé : un tableau par code retenue avec liste nominative,
        suivi d'une page récapitulative finale.
        """
        data = self._get_retenues_data(declaration_id)
        if not data:
            return None

        decl, soc = data['declaration'], data['societe']
        if not filename:
            filename = os.path.join(
                self.output_dir,
                f"etat_detaille_{soc.raison_sociale[:15].replace(' ','_')}"
                f"_{decl.mois:02d}_{decl.annee}.pdf")

        doc = self._doc(filename)
        elems = []
        H = self.styles
        periode_str = f"{MOIS_NOMS.get(decl.mois, str(decl.mois))} {decl.annee}"

        # Page de garde
        elems.append(self._header_table(
            soc,
            titre="ÉTAT DÉTAILLÉ DES RETENUES À LA SOURCE",
            sous_titre="Liste nominative des bénéficiaires",
            periode=periode_str
        ))
        elems.append(Spacer(1, 4*mm))
        elems.append(self._societe_table(soc, extra_lines=[
            f"<b>Période :</b> {periode_str}    "
            f"<b>Date d'édition :</b> {datetime.now().strftime('%d/%m/%Y %H:%M')}"
        ]))
        elems.append(PageBreak())

        total_general = 0.0
        cols_det = [50*mm, 22*mm, 28*mm, 30*mm, 20*mm, 30*mm]

        for retenue in data['retenues']:
            if not retenue['details']:
                continue

            elems.append(Paragraph(
                f"Code {retenue['code']} — "
                f"{self._prepare_text(retenue['intitule'] or '')}",
                H['SectionTitle']))

            rows = [[
                Paragraph("Bénéficiaire",       H['TableHeaderL']),
                Paragraph("CIN",                H['TableHeader']),
                Paragraph("Ident. fiscal",       H['TableHeader']),
                Paragraph("Base (D)",            H['TableHeader']),
                Paragraph("Taux",               H['TableHeader']),
                Paragraph("Montant (D)",         H['TableHeader']),
            ]]
            total_ret = 0.0
            for d in retenue['details']:
                rows.append([
                    Paragraph(self._prepare_text(str(d['nom'] or '')[:35]), H['Cell']),
                    Paragraph(str(d['cin']),               H['CellC']),
                    Paragraph(str(d['identifiant_fiscal']),H['CellC']),
                    Paragraph(self.format_number(d['base']), H['CellR']),
                    Paragraph(self._taux_str(retenue['code'], d['taux']), H['CellC']),
                    Paragraph(self.format_number(d['montant']), H['CellR']),
                ])
                total_ret += d['montant']

            rows.append([
                Paragraph(f"TOTAL — Code {retenue['code']}", H['TotalL']),
                Paragraph("", H['TotalL']),
                Paragraph("", H['TotalL']),
                Paragraph("", H['TotalL']),
                Paragraph("", H['TotalL']),
                Paragraph(self.format_number(total_ret),    H['TotalR']),
            ])
            total_general += total_ret

            t = Table(rows, colWidths=cols_det, repeatRows=1)
            t.setStyle(self._table_style_base(len(rows)))
            elems.append(KeepTogether([t]))  # type: ignore
            elems.append(Spacer(1, 6*mm))

        # Page récapitulative finale
        elems.append(PageBreak())
        elems.append(self._header_table(
            soc, titre="RÉCAPITULATIF GÉNÉRAL",
            sous_titre="Synthèse par code de retenue", periode=periode_str))
        elems.append(Spacer(1, 4*mm))

        cols_recap = [20*mm, 80*mm, 25*mm, 30*mm, 30*mm]
        rows_recap = [[
            Paragraph("Code",       H['TableHeader']),
            Paragraph("Intitulé",   H['TableHeaderL']),
            Paragraph("Nb bénéf.", H['TableHeader']),
            Paragraph("Base (D)",   H['TableHeader']),
            Paragraph("Montant (D)",H['TableHeader']),
        ]]
        tot_b = tot_m = 0.0
        for r in data['retenues']:
            if r['montant'] <= 0:
                continue
            rows_recap.append([
                Paragraph(str(r['code']),                        H['CellC']),
                Paragraph(self._prepare_text(r['intitule'] or ''), H['Cell']),
                Paragraph(str(len(r['details'])),                H['CellC']),
                Paragraph(self.format_number(r['base']),         H['CellR']),
                Paragraph(self.format_number(r['montant']),      H['CellR']),
            ])
            tot_b += r['base']; tot_m += r['montant']

        rows_recap.append([
            Paragraph("",                           H['TotalL']),
            Paragraph("TOTAL GÉNÉRAL",              H['TotalL']),
            Paragraph("",                           H['TotalL']),
            Paragraph(self.format_number(tot_b),    H['TotalR']),
            Paragraph(self.format_number(tot_m),    H['TotalR']),
        ])
        t2 = Table(rows_recap, colWidths=cols_recap, repeatRows=1)
        t2.setStyle(self._table_style_base(len(rows_recap)))
        elems.append(t2)
        elems += self._footer(soc)

        doc.build(elems)
        logger.info(f"✅ État détaillé généré : {filename}")
        return filename

    # ─────────────────────────────────────────────────────────────────────────
    # MÉTHODE 3 : Fiche individuelle bénéficiaire (mensuelle)
    # ─────────────────────────────────────────────────────────────────────────

    def generate_etat_par_beneficiaire(self, declaration_id: int,
                                       beneficiaire_nom: str,
                                       filename: str | None = None) -> str | None:
        """
        Fiche individuelle pour un bénéficiaire dans une déclaration mensuelle.
        Compatible avec l'appel legacy (recherche ilike).
        """
        data = self._get_retenues_data(declaration_id)
        if not data:
            return None

        with self._db_session() as session:
            from sqlalchemy import or_
            from models import RetenueDetail, RetenueSource
            details = (session.query(RetenueDetail)
                       .join(RetenueSource)
                       .filter(
                           RetenueDetail.declaration_id == declaration_id,
                           RetenueDetail.nom_beneficiaire.ilike(
                               f"%{beneficiaire_nom}%"),
                           or_(RetenueDetail.statut_tej.is_(None), RetenueDetail.statut_tej != 'Annulé'),
                       ).all())
            if not details:
                return None

            decl, soc = data['declaration'], data['societe']
            nom_reel = details[0].nom_beneficiaire
            if not filename:
                filename = os.path.join(
                    self.output_dir,
                    f"fiche_{nom_reel[:20].replace(' ','_').replace('/','_')}"
                    f"_{decl.mois:02d}_{decl.annee}.pdf")

            periode_str = f"{MOIS_NOMS.get(decl.mois)} {decl.annee}"
            rows_data = [(
                d.code_retenue, d.retenue.intitule if d.retenue else '',
                d.cin_beneficiaire, d.identifiant_fiscal_beneficiaire,
                d.base_retenue or 0, d.taux_retenue or 0,
                d.montant_retenue or 0
            ) for d in details]
            totaux = {
                'base':    sum(d.base_retenue or 0 for d in details),
                'montant': sum(d.montant_retenue or 0 for d in details),
                'nb':      len(details),
            }
            self._build_fiche_pdf(
                filename, soc, nom_reel,
                details[0].cin_beneficiaire or '—',
                details[0].identifiant_fiscal_beneficiaire or '—',
                periode_str, rows_data, totaux
            )
            return filename

    # ─────────────────────────────────────────────────────────────────────────
    # MÉTHODE 4 : generate_all_etats (compatibilité legacy)
    # ─────────────────────────────────────────────────────────────────────────

    def generate_all_etats(self, declaration_id: int) -> dict:
        """Génère global + détaillé. Retourne {'global': path, 'detail': path}."""
        return {
            'global': self.generate_etat_global(declaration_id),
            'detail': self.generate_etat_detaille(declaration_id),
        }

    # ─────────────────────────────────────────────────────────────────────────
    # MÉTHODE 5 : État annuel (12 mois)
    # ─────────────────────────────────────────────────────────────────────────

    def etat_annuel(self, societe_id: int, annee: int) -> str | None:
        """Synthèse annuelle : tableau mois × code retenue."""
        try:
            with self._db_session() as session:
                from models import DeclarationMensuelle, RetenueSource, Societe
                from utils_fiscal import active_declarations_for_year
                soc = session.query(Societe).filter_by(id=societe_id).first()
                if not soc:
                    return None
                active_ids = list(active_declarations_for_year(session, societe_id, annee).keys())
                decls = (session.query(DeclarationMensuelle)
                         .filter(DeclarationMensuelle.id.in_(active_ids))
                         .order_by(DeclarationMensuelle.mois).all()) if active_ids else []

                if not decls:
                    logger.warning(f"etat_annuel: aucune déclaration pour société {societe_id} en {annee}")
                    return None

                filename = os.path.join(
                    self.output_dir,
                    f"etat_annuel_{soc.raison_sociale[:15].replace(' ','_')}_{annee}.pdf")

                doc = self._doc(filename)
                elems = []
                H = self.styles

                elems.append(self._header_table(
                    soc, titre="ÉTAT ANNUEL DES RETENUES À LA SOURCE",
                    sous_titre=f"Exercice {annee}",
                    periode=f"Période : Janvier — Décembre {annee}"))
                elems.append(Spacer(1, 3*mm))
                elems.append(self._societe_table(soc))
                elems.append(Spacer(1, 5*mm))

                # Synthèse par mois
                elems.append(Paragraph("SYNTHÈSE MENSUELLE", H['SectionTitle']))
                cols_w = [35*mm, 25*mm, 40*mm, 40*mm, 35*mm]
                rows = [[
                    Paragraph("Mois",          H['TableHeaderL']),
                    Paragraph("Nb codes",      H['TableHeader']),
                    Paragraph("Base totale (D)",H['TableHeader']),
                    Paragraph("Montant (D)",   H['TableHeader']),
                    Paragraph("Statut",        H['TableHeader']),
                ]]
                tot_b = tot_m = 0.0
                for decl in decls:
                    rets = session.query(RetenueSource).filter_by(
                        declaration_id=decl.id).all()
                    b = sum(r.assiette or 0 for r in rets)
                    m = sum(r.montant  or 0 for r in rets)
                    tot_b += b; tot_m += m
                    statut = str(decl.statut.value if hasattr(decl.statut, 'value')
                                 else decl.statut)
                    rows.append([
                        Paragraph(MOIS_NOMS.get(decl.mois, str(decl.mois)), H['Cell']),
                        Paragraph(str(len(rets)),               H['CellC']),
                        Paragraph(self.format_number(b),        H['CellR']),
                        Paragraph(self.format_number(m),        H['CellR']),
                        Paragraph(statut,                       H['CellC']),
                    ])
                rows.append([
                    Paragraph(f"TOTAL {annee}",         H['TotalL']),
                    Paragraph("",                        H['TotalL']),
                    Paragraph(self.format_number(tot_b), H['TotalR']),
                    Paragraph(self.format_number(tot_m), H['TotalR']),
                    Paragraph("",                        H['TotalL']),
                ])
                t = Table(rows, colWidths=cols_w, repeatRows=1)
                t.setStyle(self._table_style_base(len(rows)))
                elems.append(t)
                elems.append(Spacer(1, 6*mm))

                # Récap par code (toute l'année)
                elems.append(Paragraph("RÉCAPITULATIF PAR CODE (ANNUEL)", H['SectionTitle']))
                code_agg: dict[tuple, dict] = {}
                for decl in decls:
                    rets = session.query(RetenueSource).filter_by(
                        declaration_id=decl.id).all()
                    for r in rets:
                        key = (r.code, r.intitule or '')
                        if key not in code_agg:
                            code_agg[key] = {'base': 0.0, 'montant': 0.0}
                        code_agg[key]['base']    += r.assiette or 0
                        code_agg[key]['montant'] += r.montant  or 0

                cols2 = [20*mm, 90*mm, 37*mm, 37*mm]
                rows2 = [[
                    Paragraph("Code",        H['TableHeader']),
                    Paragraph("Intitulé",    H['TableHeaderL']),
                    Paragraph("Base (D)",    H['TableHeader']),
                    Paragraph("Montant (D)", H['TableHeader']),
                ]]
                t2_b = t2_m = 0.0
                for (code, intitule), agg in sorted(code_agg.items()):
                    rows2.append([
                        Paragraph(str(code),                      H['CellC']),
                        Paragraph(self._prepare_text(intitule),   H['Cell']),
                        Paragraph(self.format_number(agg['base']),H['CellR']),
                        Paragraph(self.format_number(agg['montant']),H['CellR']),
                    ])
                    t2_b += agg['base']; t2_m += agg['montant']
                rows2.append([
                    Paragraph("",                        H['TotalL']),
                    Paragraph("TOTAL ANNUEL",            H['TotalL']),
                    Paragraph(self.format_number(t2_b),  H['TotalR']),
                    Paragraph(self.format_number(t2_m),  H['TotalR']),
                ])
                t2 = Table(rows2, colWidths=cols2, repeatRows=1)
                t2.setStyle(self._table_style_base(len(rows2)))
                elems.append(t2)
                elems += self._footer(soc)

                doc.build(elems)
                logger.info(f"✅ État annuel généré : {filename}")
                return filename
        except Exception as e:
            logger.error(f"{e}")
            return None

    # ─────────────────────────────────────────────────────────────────────────
    # MÉTHODE 6 : Fiche bénéficiaire annuelle ou mensuelle
    # ─────────────────────────────────────────────────────────────────────────

    def fiche_beneficiaire(self, societe_id: int, annee: int,
                           nom: str, mois: int | None = None) -> str | None:
        """Fiche individuelle annuelle (tous les mois) ou mensuelle."""
        try:
            with self._db_session() as session:
                from models import RetenueDetail, Societe
                from utils_fiscal import active_declarations_for_year
                soc = session.query(Societe).filter_by(id=societe_id).first()
                active_map = active_declarations_for_year(session, societe_id, annee)
                if mois:
                    ids = [did for did, m in active_map.items() if m == mois]
                else:
                    ids = list(active_map.keys())
                if not ids:
                    logger.warning(f"fiche_beneficiaire: aucune déclaration active pour {nom!r} en {annee}")
                    return None

                from sqlalchemy import or_
                details = (session.query(RetenueDetail)
                           .filter(
                               RetenueDetail.declaration_id.in_(ids),
                               RetenueDetail.nom_beneficiaire == nom,
                               or_(RetenueDetail.statut_tej.is_(None), RetenueDetail.statut_tej != 'Annulé'),
                           )
                           .order_by(RetenueDetail.mois,
                                     RetenueDetail.code_retenue).all())

                periode_str = (f"{MOIS_NOMS.get(mois)} {annee}"
                               if mois else f"Exercice {annee}")
                cin = details[0].cin_beneficiaire or '—' if details else '—'
                if_ = details[0].identifiant_fiscal_beneficiaire or '—' if details else '—'

                rows_data = [(
                    d.code_retenue, d.intitule_retenue or '',
                    d.cin_beneficiaire, d.identifiant_fiscal_beneficiaire,
                    d.base_retenue or 0, d.taux_retenue or 0,
                    d.montant_retenue or 0, d.mois
                ) for d in details]

                if not rows_data:
                    logger.warning(f"fiche_beneficiaire: aucun détail pour {nom!r} en {annee}")
                    return None

                totaux = {
                    'base':    sum(d.base_retenue or 0 for d in details),
                    'montant': sum(d.montant_retenue or 0 for d in details),
                    'nb':      len(details),
                }

                fname = os.path.join(
                    self.output_dir,
                    f"fiche_{nom[:20].replace(' ','_').replace('/','_')}"
                    f"_{(f'{mois:02d}_' if mois else '')}{annee}.pdf")

                self._build_fiche_pdf(
                    fname, soc, nom, cin, if_, periode_str,
                    rows_data, totaux, show_mois=not bool(mois))
                return fname
        except Exception as e:
            logger.error(f"{e}")
            return None

    # ─────────────────────────────────────────────────────────────────────────
    # MÉTHODE 7 : Toutes les fiches en un seul PDF
    # ─────────────────────────────────────────────────────────────────────────

    def etat_beneficiaires_mensuel(self, declaration_id: int) -> str | None:
        """Un PDF multi-pages avec une fiche par bénéficiaire distinct."""
        data = self._get_retenues_data(declaration_id)
        if not data:
            return None

        decl, soc = data['declaration'], data['societe']
        # Regrouper tous les détails par bénéficiaire
        bens: dict[str, list] = {}
        for r in data['retenues']:
            for d in r['details']:
                nom = (d['nom'] or '').strip()
                if nom:
                    bens.setdefault(nom, []).append((
                        r['code'], r['intitule'] or '',
                        d['cin'], d['identifiant_fiscal'],
                        d['base'], d['taux'], d['montant'], None
                    ))

        periode_str = f"{MOIS_NOMS.get(decl.mois)} {decl.annee}"
        filename = os.path.join(
            self.output_dir,
            f"fiches_ben_{soc.raison_sociale[:15].replace(' ','_')}"
            f"_{decl.mois:02d}_{decl.annee}.pdf")

        doc = self._doc(filename)
        elems = []
        first = True
        for nom, rows_data in sorted(bens.items()):
            if not first:
                elems.append(PageBreak())
            first = False
            cin = rows_data[0][2] or '—'
            if_ = rows_data[0][3] or '—'
            totaux = {
                'base':    sum(r[4] for r in rows_data),
                'montant': sum(r[6] for r in rows_data),
                'nb':      len(rows_data),
            }
            elems += self._fiche_elems(
                soc, nom, cin, if_, periode_str, rows_data, totaux,
                show_mois=False)

        elems += self._footer(soc)
        doc.build(elems)
        logger.info(f"✅ Fiches bénéficiaires (multi) : {filename}")
        return filename

    # ── Primitives fiche PDF ──────────────────────────────────────────────────

    def _build_fiche_pdf(self, filename, soc, nom, cin, if_,
                         periode_str, rows_data, totaux,
                         show_mois: bool = False):
        doc = self._doc(filename)
        elems = self._fiche_elems(
            soc, nom, cin, if_, periode_str, rows_data, totaux, show_mois)
        elems += self._footer(soc)
        doc.build(elems)
        logger.info(f"✅ Fiche générée : {filename}")

    def _fiche_elems(self, soc, nom, cin, if_, periode_str,
                     rows_data, totaux, show_mois: bool = False) -> list:
        H = self.styles
        elems = []

        elems.append(self._header_table(
            soc,
            titre="FICHE INDIVIDUELLE — RETENUES À LA SOURCE",
            sous_titre=f"Bénéficiaire : {nom.upper()}",
            periode=periode_str))
        elems.append(Spacer(1, 3*mm))

        # Info bénéficiaire
        info_lines = (
            f"<b>Nom / Raison sociale :</b> {nom.upper()}&nbsp;&nbsp;&nbsp;"
            f"<b>CIN / MF :</b> {cin}&nbsp;&nbsp;&nbsp;"
            f"<b>Identifiant fiscal :</b> {if_}&nbsp;&nbsp;&nbsp;"
            f"<b>Période :</b> {periode_str}"
        )
        elems.append(self._societe_table(soc, extra_lines=[info_lines]))
        elems.append(Spacer(1, 4*mm))

        # Tableau des retenues
        if show_mois:
            cols_w = [25*mm, 18*mm, 70*mm, 25*mm, 18*mm, 28*mm]
            header = [
                Paragraph("Mois",        H['TableHeader']),
                Paragraph("Code",        H['TableHeader']),
                Paragraph("Intitulé",    H['TableHeaderL']),
                Paragraph("Base (D)",    H['TableHeader']),
                Paragraph("Taux",        H['TableHeader']),
                Paragraph("Montant (D)", H['TableHeader']),
            ]
        else:
            cols_w = [18*mm, 75*mm, 30*mm, 20*mm, 30*mm]
            header = [
                Paragraph("Code",        H['TableHeader']),
                Paragraph("Intitulé",    H['TableHeaderL']),
                Paragraph("Base (D)",    H['TableHeader']),
                Paragraph("Taux",        H['TableHeader']),
                Paragraph("Montant (D)", H['TableHeader']),
            ]

        rows = [header]
        for rd in rows_data:
            code, intitule, base, taux, montant = rd[0], rd[1], rd[4], rd[5], rd[6]
            mois_v = rd[7] if len(rd) > 7 else None
            if show_mois:
                rows.append([
                    Paragraph(MOIS_NOMS.get(mois_v, str(mois_v)) if mois_v else '—', H['CellC']),
                    Paragraph(str(code or ''),                        H['CellC']),
                    Paragraph(self._prepare_text(str(intitule or '')), H['Cell']),
                    Paragraph(self.format_number(base),               H['CellR']),
                    Paragraph(self._taux_str(code, taux),             H['CellC']),
                    Paragraph(self.format_number(montant),            H['CellR']),
                ])
            else:
                rows.append([
                    Paragraph(str(code or ''),                        H['CellC']),
                    Paragraph(self._prepare_text(str(intitule or '')), H['Cell']),
                    Paragraph(self.format_number(base),               H['CellR']),
                    Paragraph(self._taux_str(code, taux),             H['CellC']),
                    Paragraph(self.format_number(montant),            H['CellR']),
                ])

        # Ligne total
        if show_mois:
            rows.append([
                Paragraph("", H['TotalL']),
                Paragraph("", H['TotalL']),
                Paragraph(f"TOTAL ({totaux['nb']} opération(s))", H['TotalL']),
                Paragraph(self.format_number(totaux['base']),     H['TotalR']),
                Paragraph("",                                      H['TotalL']),
                Paragraph(self.format_number(totaux['montant']),  H['TotalR']),
            ])
        else:
            rows.append([
                Paragraph("",                                      H['TotalL']),
                Paragraph(f"TOTAL ({totaux['nb']} opération(s))", H['TotalL']),
                Paragraph(self.format_number(totaux['base']),     H['TotalR']),
                Paragraph("",                                      H['TotalL']),
                Paragraph(self.format_number(totaux['montant']),  H['TotalR']),
            ])

        t = Table(rows, colWidths=cols_w, repeatRows=1)
        t.setStyle(self._table_style_base(len(rows)))
        elems.append(t)
        elems.append(Spacer(1, 5*mm))

        # Encadré montant total + zone signature
        total_table = Table([[
            Paragraph(
                f"<b>TOTAL RETENUES : {self.format_number(totaux['montant'])} D</b>",
                ParagraphStyle('tot_box', parent=H['Normal'],
                               fontSize=12, textColor=WHITE,
                               fontName='Helvetica-Bold', alignment=2)),
        ]], colWidths=[174*mm])
        total_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), BLUE_DGI),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING',(0,0),(-1,-1),  8),
            ('RIGHTPADDING',(0,0),(-1,-1),   12),
            ('ROUNDEDCORNERS', [4, 4, 4, 4]),
        ]))
        elems.append(total_table)
        elems.append(Spacer(1, 10*mm))

        # Zone signature
        sig_data = [[
            Paragraph("Date et signature de l'employeur :\n\n\n",
                       H['InfoSociete']),
            Paragraph("Cachet de l'entreprise :\n\n\n",
                       H['InfoSociete']),
        ]]
        sig_t = Table(sig_data, colWidths=[87*mm, 87*mm])
        sig_t.setStyle(TableStyle([
            ('BOX',    (0, 0), (0, 0), 0.5, colors.HexColor('#AAAAAA')),
            ('BOX',    (1, 0), (1, 0), 0.5, colors.HexColor('#AAAAAA')),
            ('TOPPADDING', (0, 0), (-1, -1), 6),
            ('BOTTOMPADDING',(0,0),(-1,-1), 24),
            ('LEFTPADDING',(0,0),(-1,-1),   6),
        ]))
        elems.append(sig_t)
        return elems