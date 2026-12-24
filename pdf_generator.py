#!/usr/bin/env python3
from __future__ import annotations
from contextlib import contextmanager
# -*- coding: utf-8 -*-

"""
Générateur de PDF pour les déclarations fiscales tunisiennes
Gère 49 retenues, TFP, FOPROLOS, DC, TVA, autres taxes, TCL, licence, timbre, total général.
Supporte le template officiel de la déclaration mensuelle tunisienne avec caractères arabes.
"""

import os
import io
import sys
import logging
from datetime import datetime

from reportlab.pdfgen import canvas  # type: ignore[import-untyped]
from reportlab.lib.pagesizes import A4  # type: ignore[import-untyped]
from reportlab.lib.colors import red, blue, green  # type: ignore[import-untyped]
from reportlab.pdfbase import pdfmetrics  # type: ignore[import-untyped]
from reportlab.pdfbase.ttfonts import TTFont  # type: ignore[import-untyped]
from pypdf import PdfReader, PdfWriter  # type: ignore[import-untyped]
from models import DeclarationMensuelle

# Import du logger
logger = logging.getLogger("pdf_generator")

# Gestion des chemins
def resource_path(relative_path):
    """Obtenir le chemin absolu d'un fichier, compatible avec le mode dev et bundle."""
    if getattr(sys, 'frozen', False):
        # Mode bundle (Nuitka/PyInstaller)
        base_path = os.path.dirname(sys.executable)
    else:
        # Mode développement
        base_path = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_path, relative_path)

# Pour l'arabe (optionnel)
try:
    import arabic_reshaper
    from bidi.algorithm import get_display
    ARABIC_SUPPORT = True
except ImportError:
    ARABIC_SUPPORT = False
    logger.warning("arabic_reshaper ou python-bidi non installé. L'arabe ne sera pas ré-ordonné.")


class PDFGenerator:
    """
    Générateur de PDF basé sur le template officiel de la déclaration mensuelle tunisienne.
    Gère 49 retenues, TFP, FOPROLOS, DC, TVA, autres taxes, TCL, licence, timbre, total général.
    """

    def __init__(self, db_manager, template_path=None, arabic_font_paths=None):
        self.db_manager = db_manager
        
        # Chemin du template avec resource_path
        if template_path is None:
            template_path = resource_path('templates/declaration_mensuelle_arabe.pdf')
        self.template_path = template_path
        self.use_template = os.path.exists(template_path)
        
        # Polices arabes
        if arabic_font_paths is None:
            arabic_font_paths = [
                resource_path('DejaVuSans.ttf'),
                resource_path('fonts/DejaVuSans.ttf'),
                'C:/Windows/Fonts/arial.ttf',
                'C:/Windows/Fonts/times.ttf'
            ]
        
        # Chercher une police arabe
        self.arabic_font = None
        for path in arabic_font_paths:
            if os.path.exists(path):
                try:
                    pdfmetrics.registerFont(TTFont('Arabic', path))
                    self.arabic_font = 'Arabic'
                    logger.info(f"Police arabe chargée depuis {path}")
                    break
                except Exception as e:
                    logger.debug(f"Échec chargement {path}: {e}")
        if not self.arabic_font:
            logger.warning("Aucune police arabe trouvée. Les caractères arabes ne s'afficheront pas correctement.")

        # Dictionnaire des coordonnées : (x, y, page) ou (x, y, page, font_size)
        self.coords = self._init_coordinates()

        # Surcharge depuis pdf_coords.json si présent (éditeur de coordonnées)
        try:
            from pdf_coords_editor_qt import load_coords_override
            override = load_coords_override()
            if override:
                self.coords.update(override)
                logger.info(f"Coordonnées surchargées depuis pdf_coords.json : {len(override)} champs")
        except Exception as _e:
            logger.debug(f"Surcharge coords ignorée : {_e}")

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


    # ==================== UTILITAIRES ====================

    def generate_debug_pdf(self, output_path='debug_coords.pdf'):
        """Génère un PDF de débogage pour visualiser les positions des champs."""
        from reportlab.pdfgen import canvas  # type: ignore[import-untyped]
        from reportlab.lib.pagesizes import A4  # type: ignore[import-untyped]

        c = canvas.Canvas(output_path, pagesize=A4)
        width, height = A4
        pages_coords = {}
        for field, data in self.coords.items():
            if len(data) >= 3:
                page = data[2]
                pages_coords.setdefault(page, []).append((field, data[0], data[1]))

        for page_num in sorted(pages_coords.keys()):
            if page_num > 1:
                c.showPage()
            c.setStrokeColor(red)
            c.rect(0, 0, width, height)
            c.setFont("Helvetica-Bold", 16)
            c.setFillColor(blue)
            c.drawString(30, height - 50, f"Page {page_num} - Repères")
            c.setFont("Helvetica", 8)
            c.setFillColor(red)
            for field, x, y in pages_coords[page_num]:
                c.rect(x-5, y-5, 10, 10, fill=0, stroke=1)
                c.setFillColor(blue)
                c.drawString(x+10, y, field)
                c.setFillColor(red)
            c.setFillColor(green)
            c.drawString(30, 30, "Rectangles rouges = positions des champs.")
        c.save()
        logger.info(f"PDF de contrôle généré : {output_path}")
        return output_path

    def _prepare_text(self, text):
        """Prépare le texte pour l'affichage (support arabe)."""
        if not text:
            return ""
        if ARABIC_SUPPORT and any('\u0600' <= c <= '\u06FF' for c in str(text)):
            try:
                reshaped = arabic_reshaper.reshape(str(text))
                return get_display(reshaped)
            except Exception as e:
                logger.warning(f"Erreur reshaping: {e}")
        return str(text)

    def _draw_text(self, canvas_obj, page_num, field_name, text):
        """Dessine du texte à une position spécifique."""
        if field_name not in self.coords:
            return
        data = self.coords[field_name]
        x = data[0]
        y = data[1]
        target_page = data[2]
        font_size = data[3] if len(data) >= 4 else 10
        if target_page != page_num:
            return
        if self.arabic_font and any('\u0600' <= c <= '\u06FF' for c in str(text)):
            canvas_obj.setFont(self.arabic_font, font_size)
        else:
            canvas_obj.setFont("Helvetica", font_size)
        display_text = self._prepare_text(str(text))
        canvas_obj.drawString(x, y, display_text)

    def _draw_checkbox(self, canvas_obj, page_num, field_name, checked=True):
        """Dessine un X dans une case à cocher si checked est True."""
        if not checked:
            return
        if field_name not in self.coords:
            logger.warning(f"_draw_checkbox: coordonnées manquantes pour {field_name}")
            return
        data = self.coords[field_name]
        x, y = data[0], data[1]
        target_page = data[2]
        font_size = data[3] if len(data) >= 4 else 12
        if target_page != page_num:
            return
        from reportlab.lib.colors import black  # type: ignore[import-untyped]
        canvas_obj.setFillColor(black)
        canvas_obj.setFont("Helvetica-Bold", font_size)
        canvas_obj.drawString(x, y, "X")
        logger.info(f"_draw_checkbox: '{field_name}' coché à ({x}, {y}) page {page_num}")

    def _draw_spaced(self, canvas_obj, page_num, field_name, text, spacing=14):
        """
        Dessine chaque caractère de text avec un espacement fixe (spacing points).
        Utile pour les cases du formulaire (identifiant fiscal, année).
        """
        if field_name not in self.coords:
            return
        data = self.coords[field_name]
        x = data[0]
        y = data[1]
        target_page = data[2]
        font_size = data[3] if len(data) >= 4 else 10
        if target_page != page_num:
            return
        canvas_obj.setFont("Helvetica", font_size)
        text = str(text) if text else ""
        for i, ch in enumerate(text):
            canvas_obj.drawString(x + i * spacing, y, ch)

    def format_number(self, value, decimals=3):
        """Formate un nombre avec séparateur de milliers (espace) et virgule décimale."""
        try:
            if value is None:
                return "0"
            return f"{float(value):,.{decimals}f}".replace(',', ' ').replace('.', ',')
        except (TypeError, ValueError):
            return "0"

    def _get_month_arabic(self, month):
        """Retourne le nom du mois en arabe."""
        months = {
            1: "جانفي", 2: "فيفري", 3: "مارس", 4: "أفريل",
            5: "ماي", 6: "جوان", 7: "جويلية", 8: "أوت",
            9: "سبتمبر", 10: "أكتوبر", 11: "نوفمبر", 12: "ديسمبر"
        }
        return months.get(month, str(month))

    def _calculate_total(self, declaration):
        """Calcule le total général de la déclaration."""
        if hasattr(declaration, 'calculate_total'):
            return declaration.calculate_total()
        total = 0
        total += sum(r.montant or 0 for r in declaration.retenue_source)
        if declaration.tfp:
            total += declaration.tfp.taxe_due or 0
        if declaration.foprolos:
            total += declaration.foprolos.contribution_due or 0
        if declaration.tva:
            total += declaration.tva.tva_a_payer or 0
        if declaration.droit_consommation:
            total += declaration.droit_consommation.dc_a_payer or 0
        total += sum(t.montant or 0 for t in declaration.autres_taxes_ca)
        if declaration.taxes_municipales:
            total += declaration.taxes_municipales.tcl_restant_du or 0
        total += sum(f.timbre or 0 for f in declaration.factures_vente)
        return total

    # ==================== REMPLISSAGE DU TEMPLATE ====================

    def fill_pdf_template(self, declaration, output_path):
        """
        Remplit le template PDF avec les données de la déclaration.
        Délègue le remplissage à trois sous-méthodes :
          - _fill_retenues_tfp            : pages 1-4
          - _fill_taxes_indirectes        : pages 5-7
          - _fill_taxes_municipales_recap : pages 8-9+
        """
        if not self.use_template:
            raise Exception("Template non trouvé.")

        reader = PdfReader(self.template_path)
        writer = PdfWriter()
        for page in reader.pages:
            writer.add_page(page)

        packet = io.BytesIO()
        c = canvas.Canvas(packet, pagesize=A4)

        # ── Remplissage par groupe de pages ──────────────────────────────
        self._fill_retenues_tfp(c, declaration)
        self._fill_taxes_indirectes(c, declaration)
        self._fill_taxes_municipales_recap(c, declaration)

        c.save()

        # ── Fusion overlay canvas sur les pages du template ───────────────
        packet.seek(0)
        overlay_reader = PdfReader(packet)
        n_overlay = len(overlay_reader.pages)
        for i, page in enumerate(writer.pages):
            if i < n_overlay:
                page.merge_page(overlay_reader.pages[i])

        # ── Écriture du fichier final ─────────────────────────────────────
        with open(output_path, 'wb') as f_out:
            writer.write(f_out)
        logger.info(f"PDF généré : {output_path}")

    def _fill_retenues_tfp(self, c, declaration):
        """
        Pages 1-4 : identification société, retenues à la source (codes 1-49), TFP, FOPROLOS.
        Appelée par fill_pdf_template().
        """
        logger.debug("_fill_retenues_tfp: début")
        # --- Page 1 : société + retenues 1-12 ---
        self._draw_text(c, 1, 'raison_sociale', declaration.societe.raison_sociale)
        self._draw_spaced(c, 1, 'identifiant_fiscal', declaration.societe.identifiant_fiscal, spacing=21)
        self._draw_text(c, 1, 'matricule_tva', declaration.societe.identifiant_tva)
        self._draw_text(c, 1, 'code_categorie', declaration.societe.code_categorie)
        self._draw_text(c, 1, 'adresse', declaration.societe.adresse)
        self._draw_text(c, 1, 'activite', declaration.societe.activite)
        self._draw_text(c, 1, 'type_activite', declaration.societe.type_activite)
        self._draw_text(c, 1, 'mois', self._get_month_arabic(declaration.mois))
        self._draw_spaced(c, 1, 'annee', str(declaration.annee), spacing=14)
        self._draw_text(c, 1, 'code_acte', str(declaration.code_acte))
        code_postal = getattr(declaration.societe, 'code_postal', '')
        if code_postal:
            self._draw_spaced(c, 1, 'code_postal', code_postal, spacing=15)
        
        # ── Date cessation activité page 1 ────────────────────────────────
        try:
            from models import TypeDeclaration
            is_cessation = (
                getattr(declaration, 'type_declaration', None) == TypeDeclaration.CESSATION
                or str(getattr(declaration, 'code_acte', '')) == '4'
            )
        except (ImportError, AttributeError):
            is_cessation = str(getattr(declaration, 'code_acte', '')) == '4'
        
        if is_cessation:
            from datetime import date as _date
            import calendar
            d = getattr(declaration, 'date_cessation', None)
            if d is None:
                last_day = calendar.monthrange(declaration.annee, declaration.mois)[1]
                d = _date(declaration.annee, declaration.mois, last_day)
            self._draw_spaced(c, 1, 'cessation_jour',  f"{d.day:02d}",    spacing=15)
            self._draw_spaced(c, 1, 'cessation_mois',  f"{d.month:02d}",  spacing=15)
            self._draw_spaced(c, 1, 'cessation_annee', f"{d.year}",       spacing=15)
            logger.debug(f"Date cessation: {d.strftime('%d/%m/%Y')}")
        
        # ── Cases à cocher des taxes applicables (tableau page 1) ──
        # Basé sur le champ tax_selection de la déclaration (choisi à la création)
        # Si tax_selection est vide/absent → toutes les taxes sont cochées par défaut
        tax_sel_str = getattr(declaration, 'tax_selection', '') or ''
        logger.info(f"tax_selection brut = {repr(tax_sel_str)}")
        if tax_sel_str:
            selected_taxes = set(tax_sel_str.split(','))
        else:
            # Par défaut, tout est coché
            selected_taxes = {'retenues', 'tfp', 'foprolos', 'dc', 'tva',
                              'autres_ca', 'tcl', 'timbre'}
        logger.info(f"Taxes à cocher sur le PDF : {selected_taxes}")
        
        self._draw_checkbox(c, 1, 'chk_retenues',  'retenues'  in selected_taxes)
        self._draw_checkbox(c, 1, 'chk_tfp',       'tfp'       in selected_taxes)
        self._draw_checkbox(c, 1, 'chk_foprolos',   'foprolos'  in selected_taxes)
        self._draw_checkbox(c, 1, 'chk_dc',        'dc'        in selected_taxes)
        self._draw_checkbox(c, 1, 'chk_tva',       'tva'       in selected_taxes)
        self._draw_checkbox(c, 1, 'chk_autres_ca', 'autres_ca' in selected_taxes)
        self._draw_checkbox(c, 1, 'chk_timbre',    'timbre'    in selected_taxes)
        # TCL coché si 'tcl' sélectionné (sous-case globale taxes municipales)
        self._draw_checkbox(c, 1, 'chk_tcl',       'tcl'       in selected_taxes)
        # Hôtel et Licence : cochés si le TCL est sélectionné ET les données existent
        has_hotel   = 'tcl' in selected_taxes and declaration.taxes_municipales and (declaration.taxes_municipales.hotel_montant or 0) > 0
        has_licence = 'tcl' in selected_taxes and declaration.taxes_municipales and (declaration.taxes_municipales.licence_montant or 0) > 0
        self._draw_checkbox(c, 1, 'chk_hotel',     has_hotel)
        self._draw_checkbox(c, 1, 'chk_licence',   has_licence)
        
        # Retenues 1-12
        for retenue in declaration.retenue_source:
            if 1 <= retenue.code <= 12 and retenue.montant:
                self._draw_text(c, 1, f'retenue_{retenue.code}_base',
                                self.format_number(retenue.assiette))
                self._draw_text(c, 1, f'retenue_{retenue.code}_montant',
                                self.format_number(retenue.montant))
        c.showPage()
        
        # --- Page 2 : retenues 13-33 ---
        for retenue in declaration.retenue_source:
            if 13 <= retenue.code <= 32 and retenue.montant:
                self._draw_text(c, 2, f'retenue_{retenue.code}_base',
                                self.format_number(retenue.assiette))
                self._draw_text(c, 2, f'retenue_{retenue.code}_montant',
                                self.format_number(retenue.montant))
        c.showPage()
        
        # --- Page 3 overlay 3 : retenues 33-43 ---
        for retenue in declaration.retenue_source:
            if 33 <= retenue.code <= 44 and retenue.montant:
                self._draw_text(c, 3, f'retenue_{retenue.code}_base',
                                self.format_number(retenue.assiette))
                self._draw_text(c, 3, f'retenue_{retenue.code}_montant',
                                self.format_number(retenue.montant))
        c.showPage()
        
        # --- Page 4 : retenues 45-48 + TFP + FOPROLOS ---
        for retenue in declaration.retenue_source:
            if retenue.code >= 45 and retenue.montant:
                self._draw_text(c, 4, f'retenue_{retenue.code}_base',
                                self.format_number(retenue.assiette))
                self._draw_text(c, 4, f'retenue_{retenue.code}_montant',
                                self.format_number(retenue.montant))
        
        # Total retenues source (page 4 – ligne récapitulative bas de section)
        total_retenues_p4 = sum(r.montant or 0 for r in declaration.retenue_source)
        self._draw_text(c, 4, 'total_retenues_p4', self.format_number(total_retenues_p4))
        
        # TFP (ligne 1% si industries manufacturières, sinon ligne 2% — taux déjà pré-imprimés)
        if declaration.tfp:
            is_ind = (declaration.tfp.taux or 0) <= 0.015
            self._draw_text(c, 4, 'tfp_base_1' if is_ind else 'tfp_base', self.format_number(declaration.tfp.base_imposition))
            self._draw_text(c, 4, 'tfp_due_1' if is_ind else 'tfp_due', self.format_number(declaration.tfp.taxe_due))
            self._draw_text(c, 4, 'tfp_total_due', self.format_number(declaration.tfp.taxe_due))
            # Avance sur TFP (crédit formation) — colonne II (gauche)
            avance = getattr(declaration.tfp, 'avance_formation', 0) or 0
            if avance > 0:
                self._draw_text(c, 4, 'tfp_avance_formation', self.format_number(avance))
                self._draw_text(c, 4, 'tfp_total_ded', self.format_number(avance))
            # Restant à payer TFP (taxe_due - avance_formation)
            tfp_rap = getattr(declaration.tfp, 'reste_a_payer', None)
            if tfp_rap is None:
                tfp_rap = (declaration.tfp.taxe_due or 0) - avance
            self._draw_text(c, 4, 'tfp_restant_a_payer', self.format_number(abs(tfp_rap)))
            self._draw_text(c, 4, 'tfp_solde_label', 'ب' if tfp_rap >= 0 else 'ف')
            if declaration.tfp.societe_exoneree:
                self._draw_text(c, 4, 'tfp_exonere_oui', 'X')
            else:
                self._draw_text(c, 4, 'tfp_exonere_non', 'X')
            # Case formation professionnelle bénéficiaire OUI/NON
            if avance > 0:
                self._draw_text(c, 4, 'tfp_formation_oui', 'X')
            else:
                self._draw_text(c, 4, 'tfp_formation_non', 'X')
        
        # FOPROLOS (%1 déjà pré-imprimé sur le template)
        if declaration.foprolos:
            self._draw_text(c, 4, 'foprolos_base', self.format_number(declaration.foprolos.base_contribution))
            self._draw_text(c, 4, 'foprolos_due', self.format_number(declaration.foprolos.contribution_due))
        
        # Case exhaustion report TVA page 4
        report_tva = 0
        if declaration.tva:
            report_tva = getattr(declaration.tva, 'report_mois_precedent', 0) or 0
        if report_tva > 0:
            self._draw_text(c, 4, 'tva_exhaustion_oui', 'X')
        else:
            self._draw_text(c, 4, 'tva_exhaustion_non', 'X')
        c.showPage()
        
    def _fill_taxes_indirectes(self, c, declaration):
        """
        Pages 5-7 : droit de consommation, TVA, autres taxes CA (codes 1-30).
        Appelée par fill_pdf_template().
        """
        logger.debug("_fill_taxes_indirectes: début")

        def _sign_v(f):
            return -1 if getattr(f, 'type_facture', 'Normal') == 'Avoir' else 1

        def _sign_a(f):
            return -1 if getattr(f, 'type_facture', 'Normal') == 'Avoir' else 1

        # --- Page 5 : Droit de consommation + TVA ---
        dc = declaration.droit_consommation
        if dc:
            # Ventes DC : somme des montants par produit (tabac, alcool, biere, vin, energie)
            tabac_q   = getattr(dc, 'tabac_quantite',   0) or 0
            tabac_t   = getattr(dc, 'tabac_taux',       0) or 0
            tabac_m   = getattr(dc, 'tabac_montant',    0) or 0
            alcool_q  = getattr(dc, 'alcool_quantite',  0) or 0
            alcool_t  = getattr(dc, 'alcool_taux',      0) or 0
            alcool_m  = getattr(dc, 'alcool_montant',   0) or 0
            biere_q   = getattr(dc, 'biere_quantite',   0) or 0
            biere_t   = getattr(dc, 'biere_taux',       0) or 0
            biere_m   = getattr(dc, 'biere_montant',    0) or 0
            vin_q     = getattr(dc, 'vin_quantite',     0) or 0
            vin_t     = getattr(dc, 'vin_taux',         0) or 0
            vin_m     = getattr(dc, 'vin_montant',      0) or 0
            energie_q = getattr(dc, 'energie_quantite', 0) or 0
            energie_t = getattr(dc, 'energie_taux',     0) or 0
            energie_m = getattr(dc, 'energie_montant',  0) or 0
        
            # Total ventes DC = total_ventes_dc ou somme des montants produits
            ventes_dc   = getattr(dc, 'total_ventes_dc', 0) or 0
            
            if not ventes_dc:
                ventes_dc = tabac_m + alcool_m + biere_m + vin_m + energie_m
        
            # Achats DC
            ach_loc_base = getattr(dc, 'achats_locaux_base',     0) or 0
            ach_loc_mnt  = getattr(dc, 'achats_locaux_montant',  0) or 0
            ach_imp_base = getattr(dc, 'achats_importes_base',   0) or 0
            ach_imp_mnt  = getattr(dc, 'achats_importes_montant',0) or 0
            total_ach_base = getattr(dc, 'total_base_achats',    0) or (ach_loc_base + ach_imp_base)
            total_ach_mnt  = getattr(dc, 'total_montant_achats', 0) or (ach_loc_mnt  + ach_imp_mnt)
            if not total_ach_mnt:
                total_ach_mnt = getattr(dc, 'total_achats_dc', 0) or 0
        
            report    = getattr(dc, 'report_mois_precedent', 0) or 0
            recuperes = getattr(dc, 'montants_recuperes',    0) or 0
            dc_a_payer = getattr(dc, 'dc_a_payer', 0) or 0
            if not dc_a_payer:
                dc_a_payer = getattr(dc, 'total_dc', 0) or 0
            reste_du  = getattr(dc, 'reste_du', 0) or dc_a_payer
            difference_ventes_achats = ventes_dc - total_ach_mnt
            # Lignes produits DC (quantite, taux, montant)
            self._draw_text(c, 5, 'dc_tabac_quantite',   self.format_number(tabac_q))
            self._draw_text(c, 5, 'dc_tabac_taux',       self.format_number(tabac_t))
            self._draw_text(c, 5, 'dc_tabac_montant',    self.format_number(tabac_m))
            self._draw_text(c, 5, 'dc_alcool_quantite',  self.format_number(alcool_q))
            self._draw_text(c, 5, 'dc_alcool_taux',      self.format_number(alcool_t))
            self._draw_text(c, 5, 'dc_alcool_montant',   self.format_number(alcool_m))
            self._draw_text(c, 5, 'dc_biere_quantite',   self.format_number(biere_q))
            self._draw_text(c, 5, 'dc_biere_taux',       self.format_number(biere_t))
            self._draw_text(c, 5, 'dc_biere_montant',    self.format_number(biere_m))
            self._draw_text(c, 5, 'dc_vin_quantite',     self.format_number(vin_q))
            self._draw_text(c, 5, 'dc_vin_taux',         self.format_number(vin_t))
            self._draw_text(c, 5, 'dc_vin_montant',      self.format_number(vin_m))
            self._draw_text(c, 5, 'dc_energie_quantite', self.format_number(energie_q))
            self._draw_text(c, 5, 'dc_energie_taux',     self.format_number(energie_t))
            self._draw_text(c, 5, 'dc_energie_montant',  self.format_number(energie_m))
        
            # Totaux DC (colonne de gauche uniquement, sans nombres flottants au centre)
            self._draw_text(c, 5, 'dc_ventes_montant',    self.format_number(ventes_dc))
            self._draw_text(c, 5, 'dc_achats_locaux',     self.format_number(ach_loc_mnt))
            self._draw_text(c, 5, 'dc_achats_importes',   self.format_number(ach_imp_mnt))
            self._draw_text(c, 5, 'dc_total_achats',      self.format_number(total_ach_mnt))
            self._draw_text(c, 5, 'dc_difference_ventes_achats', self.format_number(abs(difference_ventes_achats)))
            self._draw_text(c, 5, 'dc_diff_label',        'ب' if difference_ventes_achats >= 0 else 'ف')
            self._draw_text(c, 5, 'dc_report_precedent',  self.format_number(report))
            self._draw_text(c, 5, 'dc_montants_recuperes',self.format_number(recuperes))
            self._draw_text(c, 5, 'dc_reste_du',          self.format_number(abs(reste_du)))
            self._draw_text(c, 5, 'dc_solde_label',       'ب' if reste_du >= 0 else 'ف')
        
        # TVA
        if declaration.tva:
            self._draw_text(c, 5, 'tva_7_base', self.format_number(declaration.tva.ca_taux_7_base))
            self._draw_text(c, 5, 'tva_7_tva', self.format_number(declaration.tva.ca_taux_7_tva))
            self._draw_text(c, 5, 'tva_13_base', self.format_number(declaration.tva.ca_taux_13_base))
            self._draw_text(c, 5, 'tva_13_tva', self.format_number(declaration.tva.ca_taux_13_tva))
            self._draw_text(c, 5, 'tva_19_base', self.format_number(declaration.tva.ca_taux_19_base))
            self._draw_text(c, 5, 'tva_19_tva', self.format_number(declaration.tva.ca_taux_19_tva))
            # Total base TVA collectée (somme des bases 7%, 13%, 19% + autres taux)
            tva_total_base_col = (
                (declaration.tva.ca_taux_7_base  or 0) +
                (declaration.tva.ca_taux_13_base or 0) +
                (declaration.tva.ca_taux_19_base or 0) +
                (getattr(declaration.tva, 'ca_taux_autre_base', 0) or 0)
            )
            # Total montant TVA collectée (inclut autres taux)
            tva_total_col = (
                (declaration.tva.ca_taux_7_tva  or 0) +
                (declaration.tva.ca_taux_13_tva or 0) +
                (declaration.tva.ca_taux_19_tva or 0) +
                (getattr(declaration.tva, 'ca_taux_autre_tva', 0) or 0)
            )
            self._draw_text(c, 5, 'tva_total_base_collectee', self.format_number(tva_total_base_col))
            self._draw_text(c, 5, 'tva_total_collectee',      self.format_number(tva_total_col))
        
            # TVA déductible — base HT + montant TVA par catégorie
            self._draw_text(c, 5, 'tva_ded_immobilisations_base',
                self.format_number(getattr(declaration.tva, 'achats_immobilisations_base', 0) or 0))
            self._draw_text(c, 5, 'tva_ded_immobilisations',
                self.format_number(declaration.tva.achats_immobilisations_tva))
            self._draw_text(c, 5, 'tva_ded_equipements_locaux_base',
                self.format_number(getattr(declaration.tva, 'achats_equipements_locaux_base', 0) or 0))
            self._draw_text(c, 5, 'tva_ded_equipements_locaux',
                self.format_number(declaration.tva.achats_equipements_locaux_tva))
            self._draw_text(c, 5, 'tva_ded_equipements_importes_base',
                self.format_number(getattr(declaration.tva, 'achats_equipements_importes_base', 0) or 0))
            self._draw_text(c, 5, 'tva_ded_equipements_importes',
                self.format_number(declaration.tva.achats_equipements_importes_tva))
            self._draw_text(c, 5, 'tva_ded_autres_locaux_base',
                self.format_number(getattr(declaration.tva, 'achats_autres_locaux_base', 0) or 0))
            self._draw_text(c, 5, 'tva_ded_autres_locaux',
                self.format_number(declaration.tva.achats_autres_locaux_tva))
            self._draw_text(c, 5, 'tva_ded_autres_importes_base',
                self.format_number(getattr(declaration.tva, 'achats_autres_importes_base', 0) or 0))
            self._draw_text(c, 5, 'tva_ded_autres_importes',
                self.format_number(declaration.tva.achats_autres_importes_tva))
            # Total base HT achats (depuis factures_achat) et total TVA déductible
            tva_base_ach = sum(
                _sign_a(f) * (abs(f.base_7 or 0) + abs(f.base_13 or 0) + abs(f.base_19 or 0))
                for f in declaration.factures_achat
            ) if declaration.factures_achat else 0
            tva_total_ded = getattr(declaration.tva, 'total_tva_deductible', None) or (
                (declaration.tva.achats_immobilisations_tva      or 0) +
                (declaration.tva.achats_equipements_locaux_tva   or 0) +
                (declaration.tva.achats_equipements_importes_tva or 0) +
                (declaration.tva.achats_autres_locaux_tva        or 0) +
                (declaration.tva.achats_autres_importes_tva      or 0)
            )
            self._draw_text(c, 5, 'tva_base_achat_total',    self.format_number(tva_base_ach))
            self._draw_text(c, 5, 'tva_total_deductible',    self.format_number(tva_total_ded))
        c.showPage()
        
        # --- Page 6 : résultats TVA + taxes 1-8 ---
        if declaration.tva:
            reste_tva = (declaration.tva.total_tva_collectee or 0) - (declaration.tva.total_tva_deductible or 0)
            self._draw_text(c, 6, 'reste_tva', self.format_number(reste_tva))
            self._draw_text(c, 6, 'tva_report_precedent', self.format_number(declaration.tva.report_mois_precedent))
            
            tva_a_payer = declaration.tva.tva_a_payer or 0
            tva_report  = declaration.tva.montant_restituable or 0
            
            if tva_a_payer > 0:
                # Cas paiement : (ب) مستوجب
                self._draw_text(c, 6, 'tva_a_payer', self.format_number(tva_a_payer))
                self._draw_text(c, 6, 'tva_paiement_label', "ب")
            else:
                # Cas crédit / report : (ف) فائض
                self._draw_text(c, 6, 'tva_nouveau_report', self.format_number(tva_report))
                self._draw_text(c, 6, 'tva_report_label', "ف")
        
        # Taxes 1-8
        for taxe in declaration.autres_taxes_ca:
            if 1 <= taxe.code <= 6 and taxe.montant:
                self._draw_text(c, 6, f'autre_taxe_{taxe.code}_base', self.format_number(taxe.base))
                self._draw_text(c, 6, f'autre_taxe_{taxe.code}_montant', self.format_number(taxe.montant))
        # Informations complémentaires page 6 — achats exonérés + achats en suspension
        if declaration.tva:
            achats_exoneres = getattr(declaration.tva, 'achats_exoneres_base', None)
            achats_exo = achats_exoneres
            if achats_exo is None:
                achats_exo = sum(
                    _sign_a(fa) * abs(fa.base_0 or 0) for fa in (declaration.factures_achat or [])
                    if getattr(fa, 'is_exonere', False)
                )
            if achats_exo:
                self._draw_text(c, 6, 'achats_exoneres_base', self.format_number(achats_exo))

            achats_sus = getattr(declaration.tva, 'achats_suspension_base', None)
            if achats_sus is None:
                achats_sus = sum(
                    _sign_a(fa) * abs(fa.base_0 or 0) for fa in (declaration.factures_achat or [])
                    if getattr(fa, 'is_suspension', False)
                )
            if achats_sus:
                self._draw_text(c, 6, 'achats_suspension_base', self.format_number(achats_sus))

            achats_na = getattr(declaration.tva, 'achats_non_assujetti_base', None)
            if achats_na is None:
                achats_na = sum(
                    _sign_a(fa) * abs(fa.base_0 or 0) for fa in (declaration.factures_achat or [])
                    if getattr(fa, 'is_non_assujetti', True)
                    and not getattr(fa, 'is_exonere', False)
                    and not getattr(fa, 'is_suspension', False)
                )
            if achats_na:
                self._draw_text(c, 6, 'achats_non_assujetti_base', self.format_number(achats_na))

            # TVA non déductible — base HT + montant TVA
            base_nd = getattr(declaration.tva, 'base_non_deductible_total', None)
            tva_nd  = getattr(declaration.tva, 'tva_non_deductible_total',  None)
            if base_nd is None:
                base_nd = sum(
                    _sign_a(fa) * (
                        abs(fa.base_7  or 0) * getattr(fa, 'tva_7_non_ded',  False) +
                        abs(fa.base_13 or 0) * getattr(fa, 'tva_13_non_ded', False) +
                        abs(fa.base_19 or 0) * getattr(fa, 'tva_19_non_ded', False)
                    )
                    for fa in (declaration.factures_achat or [])
                )
            if tva_nd is None:
                tva_nd = sum(
                    _sign_a(fa) * (
                        abs(fa.tva_7  or 0) * getattr(fa, 'tva_7_non_ded',  False) +
                        abs(fa.tva_13 or 0) * getattr(fa, 'tva_13_non_ded', False) +
                        abs(fa.tva_19 or 0) * getattr(fa, 'tva_19_non_ded', False)
                    )
                    for fa in (declaration.factures_achat or [])
                )
            if base_nd:
                self._draw_text(c, 6, 'base_non_deductible_total', self.format_number(base_nd))
            if tva_nd:
                self._draw_text(c, 6, 'tva_non_deductible_total',  self.format_number(tva_nd))

            # Ventes spéciales (export / quai / suspension)
            if declaration.tva:
                for prefix, attr_b, attr_t in [
                    ('ventes_export',     'ventes_export_base',     'ventes_export_tva'),
                    ('ventes_quai',       'ventes_quai_base',       'ventes_quai_tva'),
                    ('ventes_suspension', 'ventes_suspension_base', 'ventes_suspension_tva'),
                ]:
                    b = getattr(declaration.tva, attr_b, None)
                    t = getattr(declaration.tva, attr_t, None)
                    if b is None:
                        b = sum(
                            _sign_v(fv) * abs(fv.base_vente_sp or 0) for fv in (declaration.factures_vente or [])
                            if getattr(fv, 'type_vente', 'normale') == prefix.replace('ventes_', '')
                        )
                    if t is None:
                        t = round(b * 0.19, 3)
                    if b:
                        self._draw_text(c, 6, attr_b, self.format_number(b))
                    if t:
                        self._draw_text(c, 6, attr_t, self.format_number(t))

            # Vente Exonéré (somme du champ legacy ventes_export des factures de vente)
            ventes_exonerees = sum(
                _sign_v(fv) * abs(getattr(fv, 'ventes_export', 0) or 0)
                for fv in (declaration.factures_vente or [])
            )
            if ventes_exonerees:
                self._draw_text(c, 6, 'ventes_exonerees', self.format_number(ventes_exonerees))
        c.showPage()
        
        # --- Page 7 : taxes 7-30 + Total global des autres taxes CA (pages 6 + 7) ---
        for taxe in declaration.autres_taxes_ca:
            if 7 <= taxe.code <= 30 and taxe.montant:
                self._draw_text(c, 7, f'autre_taxe_{taxe.code}_base', self.format_number(taxe.base))
                self._draw_text(c, 7, f'autre_taxe_{taxe.code}_montant', self.format_number(taxe.montant))
        total_autres_taxes_p7 = sum(
            (t.montant or 0) for t in declaration.autres_taxes_ca if 1 <= t.code <= 30
        )
        self._draw_text(c, 7, 'total_autres_taxes_p7', self.format_number(total_autres_taxes_p7))
        c.showPage()
        
    def _fill_taxes_municipales_recap(self, c, declaration):
        """
        Pages 8-9 : TCL, droit de licence, timbre, récapitulatif, signature.
        Appelée par fill_pdf_template().
        """
        logger.debug("_fill_taxes_municipales_recap: début")
        # --- Page 8 : Timbre fiscal, Taxe hôtelière, TCL ---
        if declaration.taxes_municipales:
            tm = declaration.taxes_municipales
            tcl_assiette_tot = float(tm.tcl_base or 0.0) + float(getattr(tm, 'tcl_ca_export', 0.0) or 0.0)
            self._draw_text(c, 8, 'tcl_assiette', self.format_number(tcl_assiette_tot))
            self._draw_text(c, 8, 'tcl_taxe_due', self.format_number(tm.tcl_taxe_due))
            if not getattr(tm, 'hotel_exonere', False) and (tm.hotel_montant or 0) > 0:
                hotel_base = getattr(tm, 'hotel_base_nuitees', None) or getattr(tm, 'hotel_ca', None) or 0.0
                self._draw_text(c, 8, 'hotel_base_p8', self.format_number(hotel_base))
                self._draw_text(c, 8, 'hotel_montant_p8', self.format_number(tm.hotel_montant))

        # Timbre fiscal (section 3 : الوثائق الأخرى + totaux III et IV) — aligné sur DeclarationMensuelle.calculate_total
        factures_timbre = [f for f in (declaration.factures_vente or []) if (f.timbre or 0) > 0]
        if getattr(declaration, "timbre_fiscal", None):
            timbre_total = sum((t.taxe_due or 0.0) for t in declaration.timbre_fiscal)
            nb_docs_timbre = sum(int(getattr(t, "nombre_pieces", 0) or 0) for t in declaration.timbre_fiscal) or len(factures_timbre) or 1
        else:
            timbre_total = sum((f.timbre or 0.0) for f in factures_timbre)
            nb_docs_timbre = len(factures_timbre)
        if timbre_total > 0:
            self._draw_text(c, 8, 'timbre_code_doc', '3')
            self._draw_text(c, 8, 'timbre_type_doc', 'فاتورة')
            self._draw_text(c, 8, 'timbre_nb_docs', str(nb_docs_timbre))
            self._draw_text(c, 8, 'timbre_total', self.format_number(timbre_total))
            self._draw_text(c, 8, 'timbre_total_nb', str(nb_docs_timbre))
            self._draw_text(c, 8, 'timbre_total_iii', self.format_number(timbre_total))
            self._draw_text(c, 8, 'timbre_total_iv', self.format_number(timbre_total))
        c.showPage()
        
        # --- Page 9 : Suite TCL, Droit de licence & Récapitulatif خلاصة الأداءات ---
        if declaration.taxes_municipales:
            tm = declaration.taxes_municipales
            self._draw_text(c, 9, 'tcl_i_p9', self.format_number(tm.tcl_taxe_due))
            self._draw_text(c, 9, 'tcl_total_p9', self.format_number(tm.tcl_taxe_due))
            self._draw_text(c, 9, 'tcl_minimum', self.format_number(tm.tcl_minimum))
            self._draw_text(c, 9, 'tcl_restant_du', self.format_number(tm.tcl_restant_du))

        # ── Droit de licence (معلوم الإجازة — page 9) ──
        licence_montant = (
            (getattr(declaration.taxes_municipales, 'licence_montant', 0) or 0)
            if declaration.taxes_municipales
            else 0
        )
        if licence_montant > 0:
            self._draw_text(c, 9, 'licence_commune_p9', getattr(declaration.societe, 'ville', '') or 'Tunis')
            self._draw_text(c, 9, 'licence_total_p9', self.format_number(licence_montant))

        # ── Récapitulatif خلاصة الأداءات : colonnes (I) أصل الأداء, (III) الأداء المستوجب et المجموع ──
        def _draw_recap_row(key_prefix, amount):
            val = self.format_number(amount)
            self._draw_text(c, 9, key_prefix, val)
            self._draw_text(c, 9, f'{key_prefix}_iii', val)
            self._draw_text(c, 9, f'{key_prefix}_tot', val)

        total_retenues = sum(r.montant or 0 for r in declaration.retenue_source)
        _draw_recap_row('total_retenues', total_retenues)

        total_tfp = 0
        if declaration.tfp:
            total_tfp = getattr(declaration.tfp, 'reste_a_payer', None)
            if total_tfp is None:
                total_tfp = (declaration.tfp.taxe_due or 0) - (getattr(declaration.tfp, 'avance_formation', 0) or 0)
            total_tfp = max(total_tfp, 0)
        _draw_recap_row('total_tfp', total_tfp)

        total_foprolos = (declaration.foprolos.contribution_due or 0.0) if declaration.foprolos else 0.0
        _draw_recap_row('total_foprolos', total_foprolos)

        total_dc = (declaration.droit_consommation.dc_a_payer or 0.0) if declaration.droit_consommation else 0.0
        _draw_recap_row('dc_a_payer_p9', total_dc)

        total_tva = (declaration.tva.tva_a_payer or 0.0) if declaration.tva else 0.0
        _draw_recap_row('total_tva', total_tva)

        total_autres = sum((t.montant or 0.0) for t in declaration.autres_taxes_ca)
        _draw_recap_row('total_autres_taxes', total_autres)

        _draw_recap_row('total_timbre', timbre_total)

        hotel_montant = (
            (declaration.taxes_municipales.hotel_montant or 0.0)
            if (declaration.taxes_municipales and not declaration.taxes_municipales.hotel_exonere)
            else 0.0
        )
        _draw_recap_row('total_taxes_hotelieres', hotel_montant)

        tcl_montant = (declaration.taxes_municipales.tcl_restant_du or 0.0) if declaration.taxes_municipales else 0.0
        _draw_recap_row('total_tcl', tcl_montant)

        _draw_recap_row('total_droit_licence', licence_montant)

        total_general = (
            total_retenues + total_tfp + total_foprolos + total_dc + total_tva
            + total_autres + timbre_total + hotel_montant + tcl_montant + licence_montant
        )
        _draw_recap_row('total_general', total_general)
        c.showPage()
        
        # --- Page 9 : Ville, Date et Signature ---
        societe_ville = getattr(declaration.societe, 'ville', 'Tunis')
        self._draw_text(c, 10, 'ville', societe_ville)
        
        date_aujourdhui = datetime.now().strftime("%d/%m/%Y")
        self._draw_text(c, 10, 'date_declaration', date_aujourdhui)
        
        c.showPage()
        
        # --- Page 11 : Répartition TCL par municipalité (Section 1 : Superficie m² / Section 2 : CA) ---
        try:
            from pypdf import PdfReader as _PdfReader
            _n_pages = len(_PdfReader(self.template_path).pages)
        except Exception as e:
            logger.debug(f"pages extra template: {e}")
            _n_pages = 12  # Fallback : 12 pages au total

        if _n_pages >= 11:
            from tunisia_municipalities import parse_tcl_repartition_json, compute_tcl_repartition
            raw_rep = getattr(declaration.taxes_municipales, 'tcl_repartition', None) if declaration.taxes_municipales else None
            rep_methode, rep_rows = parse_tcl_repartition_json(raw_rep)

            if rep_rows:
                tm_obj = declaration.taxes_municipales
                ca_loc_tot = float(getattr(tm_obj, 'tcl_base', 0.0) or 0.0) if tm_obj else 0.0
                ca_exp_tot = float(getattr(tm_obj, 'tcl_ca_export', 0.0) or 0.0) if tm_obj else 0.0
                tcl_min = float(getattr(tm_obj, 'tcl_minimum', 0.0) or 0.0) if tm_obj else 0.0
                calc = compute_tcl_repartition(
                    methode=rep_methode,
                    rows=rep_rows,
                    ca_local_total=ca_loc_tot,
                    ca_export_total=ca_exp_tot,
                    tcl_minimum=max(tcl_min, float(tcl_montant or 0.0)),
                )
                norm_rows = calc["rows"]
                tcl_a_repartir = float(calc["tcl_a_repartir"])

                if rep_methode == "superficie":
                    # Section 1 : Répartition par superficie couverte (m²)
                    total_surf = float(calc["total_base_repartie"])
                    self._draw_text(c, 11, 'tcl_p11_s1_montant', self.format_number(tcl_a_repartir))
                    self._draw_text(c, 11, 'tcl_p11_s1_total_surf', f"{total_surf:,.2f}".replace(",", " "))

                    s1_rows = [
                        (
                            str(r.get("municipalite", "")).strip(),
                            float(r.get("superficie", 0.0) or 0.0),
                            float(r.get("part_tcl", 0.0) or 0.0),
                            str(r.get("code_etablissement", "") or "").strip(),
                        )
                        for r in norm_rows
                    ]
                    if len(s1_rows) > 4:
                        extra = s1_rows[3:]
                        s1_rows = s1_rows[:3] + [(
                            f"Autres ({len(extra)} communes)",
                            round(sum(x[1] for x in extra), 2),
                            round(sum(x[2] for x in extra), 3),
                            str(len(s1_rows[:3])),
                        )]
                    for idx_s, (mun_v, surf_v, part_v, code_etab) in enumerate(s1_rows, start=1):
                        self._draw_text(c, 11, f'tcl_p11_s1_mun_{idx_s}', mun_v)
                        self._draw_text(c, 11, f'tcl_p11_s1_type_{idx_s}', "1")
                        self._draw_text(c, 11, f'tcl_p11_s1_branch_{idx_s}', code_etab or str(idx_s - 1))
                        self._draw_text(c, 11, f'tcl_p11_s1_surf_{idx_s}', f"{surf_v:,.2f}".replace(",", " "))
                        self._draw_text(c, 11, f'tcl_p11_s1_part_{idx_s}', self.format_number(part_v))
                        if idx_s <= 2:
                            self._draw_text(c, 11, f'tcl_p11_s1_sub_surf_{idx_s}', f"{surf_v:,.2f}".replace(",", " "))
                            self._draw_text(c, 11, f'tcl_p11_s1_sub_part_{idx_s}', self.format_number(part_v))
                else:
                    # Section 2 : Répartition par chiffre d'affaires (local 0,2% + export 0,1%)
                    total_ca_rep = float(calc["total_base_repartie"])
                    self._draw_text(c, 11, 'tcl_p11_montant_repartir', self.format_number(tcl_a_repartir))

                    s2_rows = [
                        (str(r.get("municipalite", "")).strip(), float(r.get("ca", 0.0) or 0.0), float(r.get("part_tcl", 0.0) or 0.0))
                        for r in norm_rows
                    ]
                    if len(s2_rows) > 4:
                        extra = s2_rows[3:]
                        display_rows = s2_rows[:3] + [(
                            f"Autres ({len(extra)} communes)",
                            round(sum(x[1] for x in extra), 3),
                            round(sum(x[2] for x in extra), 3),
                        )]
                    else:
                        display_rows = s2_rows

                    for row_idx, (mun_v, ca_v, part_v) in enumerate(display_rows, start=1):
                        self._draw_text(c, 11, f'tcl_p11_mun_{row_idx}', mun_v)
                        self._draw_text(c, 11, f'tcl_p11_ca_{row_idx}', self.format_number(ca_v))
                        self._draw_text(c, 11, f'tcl_p11_part_{row_idx}', self.format_number(part_v))

                    self._draw_text(c, 11, 'tcl_p11_total_ca', self.format_number(total_ca_rep))
                    self._draw_text(c, 11, 'tcl_p11_total_part', self.format_number(float(calc["total_part_tcl"])))
            c.showPage()

        # --- Pages 12+ : vides ---
        for _ in range(max(0, _n_pages - 11)):
            c.showPage()
        
    def _init_coordinates(self):
        """
        Initialise les coordonnées de chaque champ.
        À ajuster manuellement après mesure sur le template.
        """
        coords = {}

        # ===== PAGE 1 – Identification + retenues 1-12 =====
        coords['raison_sociale'] = (253.5, 641.0, 1, 12)
        coords['identifiant_fiscal'] = (200.0, 675.0, 1, 12)
        coords['matricule_tva'] = (150.0, 675.0, 1, 12)
        coords['code_categorie'] = (85.0, 675.0, 1, 12)
        coords['adresse'] = (256.0, 629.0, 1, 12)
        coords['code_postal'] = (32.0, 613.5, 1, 11)
        coords['activite'] = (318.0, 600.0, 1, 12)
        # coords['type_activite'] = (120.0, 570.0, 1, 10)
        coords['mois'] = (225.0, 725.0, 1, 12)

        # Cases à cocher des taxes applicables (tableau page 1)
        # De droite à gauche : retenues, TFP, FOPROLOS, DC, TVA, autres, timbre, TCL, hôtel, licence
        chk_y = 506.0      # Hauteur Y commune du tableau des cases (ligne y=502.4..516.2)
        coords['chk_retenues']  = (533.0, chk_y, 1, 11)   # الخصم من المورد
        coords['chk_tfp']       = (474.0, chk_y, 1, 11)   # الأداء على التكوين المهني
        coords['chk_foprolos']  = (402.0, chk_y, 1, 11)   # المساهمة في صندوق النهوض بالمسكن
        coords['chk_dc']        = (329.0, chk_y, 1, 11)   # المعلوم على الاستهلاك
        coords['chk_tva']       = (283.0, chk_y, 1, 11)   # الأداء على القيمة المضافة
        coords['chk_autres_ca'] = (238.0, chk_y, 1, 11)   # معاليم أخرى على رقم المعاملات
        coords['chk_timbre']    = (190.0, chk_y, 1, 11)   # معلوم الطابع الجبائي
        coords['chk_tcl']       = (141.0, chk_y, 1, 11)   # معلوم على المؤسسات
        coords['chk_hotel']     = (95.0,  chk_y, 1, 11)   # معلوم على النزل
        coords['chk_licence']   = (49.0,  chk_y, 1, 11)   # معلوم الإجازة
        coords['annee'] = (95.0, 725.0, 1, 12)
        coords['code_acte'] = (295.0, 725.0, 1, 12)

        # ── Date cessation activité — Page 1 ─────────────────────────────
        coords['cessation_jour']  = (172.0, 596.5, 1, 11)
        coords['cessation_mois']  = (125.5, 596.5, 1, 11)
        coords['cessation_annee'] = (32.0,  596.5, 1, 11)

        # Retenues 1-12 (page 1) — coordonnées réelles extraites du PDF
        coords['retenue_1_base'] = (253.0, 450.0, 1, 9)
        coords['retenue_1_montant'] = (40.0, 452.0, 1, 9)
        coords['retenue_2_base'] = (253.0, 423.5, 1, 9)
        coords['retenue_2_montant'] = (40.0, 420.5, 1, 9)
        coords['retenue_3_base'] = (253.0, 386.0, 1, 9)
        coords['retenue_3_montant'] = (40.0, 389.0, 1, 9)
        coords['retenue_4_base'] = (253.0, 333.5, 1, 9)
        coords['retenue_4_montant'] = (40.0, 333.5, 1, 9)
        coords['retenue_5_base'] = (253.0, 320.0, 1, 9)
        coords['retenue_5_montant'] = (40.0, 320.0, 1, 9)
        coords['retenue_6_base'] = (253.0, 282.0, 1, 9)
        coords['retenue_6_montant'] = (40.0, 281.0, 1, 9)
        coords['retenue_7_base'] = (253.0, 269.5, 1, 9)
        coords['retenue_7_montant'] = (40.0, 264.5, 1, 9)
        coords['retenue_8_base'] = (253.0, 245.0, 1, 9)
        coords['retenue_8_montant'] = (40.0, 245.0, 1, 9)
        coords['retenue_9_base'] = (253.0, 220.0, 1, 9)
        coords['retenue_9_montant'] = (40.0, 223.0, 1, 9)
        coords['retenue_10_base'] = (253.0, 197.0, 1, 9)
        coords['retenue_10_montant'] = (40.0, 200.0, 1, 9)
        coords['retenue_11_base'] = (253.0, 164.5, 1, 9)
        coords['retenue_11_montant'] = (40.0, 161.5, 1, 9)
        coords['retenue_12_base'] = (253.0, 143.5, 1, 9)
        coords['retenue_12_montant'] = (40.0, 138.0, 1, 9)

        # ===== PAGE 2 – Retenues 13-32 =====
        # Coordonnées estimées (à ajuster)
        # Retenues 13-29 (page 2) — coordonnées réelles extraites du PDF
        # NB: certaines retenues ont plusieurs sous-lignes (résidents/non-résidents, nat./mor.)
        coords['retenue_13_base'] = (253.0, 762.0, 2, 9)
        coords['retenue_13_montant'] = (40.0, 762.0, 2, 9)
        coords['retenue_14_base'] = (253.0, 715.0, 2, 9)
        coords['retenue_14_montant'] = (40.0, 715.0, 2, 9)
        coords['retenue_15_base'] = (253.0, 705.0, 2, 9)
        coords['retenue_15_montant'] = (40.0, 705.0, 2, 9)
        coords['retenue_16_base'] = (253.0, 677.0, 2, 9)
        coords['retenue_16_montant'] = (40.0, 677.0, 2, 9)
        coords['retenue_17_base'] = (253.0, 665.5, 2, 9)
        coords['retenue_17_montant'] = (40.0, 665.0, 2, 9)
        # Retenue 18 : deux lignes (Personnes Physiques / Morales)
        coords['retenue_18_base'] = (253.0, 625.0, 2, 9)  # Pers. physiques
        coords['retenue_18_montant'] = (40.0, 625.0, 2, 9)
        coords['retenue_19_base'] = (253.0, 612.0, 2, 9)  # Pers. morales
        coords['retenue_19_montant'] = (40.0, 612.0, 2, 9)
        coords['retenue_20_base'] = (253.0, 545.0, 2, 9)
        coords['retenue_20_montant'] = (40.0, 545.0, 2, 9)
        coords['retenue_21_base'] = (253.0, 530.0, 2, 9)
        coords['retenue_21_montant'] = (40.0, 530.0, 2, 9)
        coords['retenue_22_base'] = (253.0, 499.0, 2, 9)
        coords['retenue_22_montant'] = (40.0, 499.0, 2, 9)
        coords['retenue_23_base'] = (253.0, 484.0, 2, 9)
        coords['retenue_23_montant'] = (40.0, 484.0, 2, 9)
        coords['retenue_24_base'] = (253.0, 452.0, 2, 9)
        coords['retenue_24_montant'] = (40.0, 452.0, 2, 9)
        coords['retenue_25_base'] = (253.0, 428.0, 2, 9)
        coords['retenue_25_montant'] = (40.0, 428.0, 2, 9)
        coords['retenue_26_base'] = (253.0, 385.0, 2, 9)
        coords['retenue_26_montant'] = (40.0, 385.0, 2, 9)
        coords['retenue_27_base'] = (253.0, 356.0, 2, 9)
        coords['retenue_27_montant'] = (40.0, 356.0, 2, 9)
        coords['retenue_28_base'] = (253.0, 333.0, 2, 9)
        coords['retenue_28_montant'] = (40.0, 333.0, 2, 9)
        coords['retenue_29_base'] = (253.0, 258.0, 2, 9)
        coords['retenue_29_montant'] = (40.0, 258.0, 2, 9)
        coords['retenue_30_base'] = (253.0, 232.5, 2, 9)
        coords['retenue_30_montant'] = (40.0, 232.5, 2, 9)
        coords['retenue_31_base'] = (253.0, 210.0, 2, 9)  # même ligne que 29 (sous-ligne)
        coords['retenue_31_montant'] = (40.0, 210.0, 2, 9)
        coords['retenue_32_base'] = (253.0, 187.0, 2, 9)
        coords['retenue_32_montant'] = (40.0, 187.0, 2, 9)


        # ===== PAGE 4 - Retenues 33-44 =====
        # Y estimes -- affiner avec pdf_coords_editor.py
        coords['retenue_33_base'] = (253.0, 760.0, 3, 9)
        coords['retenue_33_montant'] = (40.0, 760.0, 3, 9)        
        coords['retenue_34_base'] = (253.0, 716.0, 3, 9)
        coords['retenue_34_montant'] = (40.0, 716.0, 3, 9)
        coords['retenue_35_base'] = (253.0, 658.0, 3, 9)
        coords['retenue_35_montant'] = (40.0, 658.0, 3, 9)
        coords['retenue_36_base'] = (253.0, 590.0, 3, 9)
        coords['retenue_36_montant'] = (40.0, 590.0, 3, 9)
        coords['retenue_37_base'] = (253.0, 574.0, 3, 9)
        coords['retenue_37_montant'] = (40.0, 574.0, 3, 9)
        coords['retenue_38_base'] = (253.0, 497.0, 3, 9)
        coords['retenue_38_montant'] = (40.0, 497.0, 3, 9)
        coords['retenue_39_base'] = (253.0, 483.0, 3, 9)
        coords['retenue_39_montant'] = (40.0, 483.0, 3, 9)
        coords['retenue_40_base'] = (253.0, 408.0, 3, 9)
        coords['retenue_40_montant'] = (40.0, 408.0, 3, 9)
        coords['retenue_41_base'] = (253.0, 391.0, 3, 9)
        coords['retenue_41_montant'] = (40.0, 391.0, 3, 9)
        coords['retenue_42_base'] = (253.0, 335.0, 3, 9)
        coords['retenue_42_montant'] = (40.0, 335.0, 3, 9)
        coords['retenue_43_base'] = (253.0, 320.0, 3, 9)
        coords['retenue_43_montant'] = (40.0, 320.0, 3, 9)
        coords['retenue_44_base'] = (253.0, 284.0, 3, 9)
        coords['retenue_44_montant'] = (40.0, 284.0, 3, 9)


        # ===== PAGE 4 – Retenues 45-48 =====
        coords['retenue_45_base'] = (227.0, 745.0, 4, 9)
        coords['retenue_45_montant'] = (40.0, 748.0, 4, 9)
        coords['retenue_46_base'] = (227.0, 726.0, 4, 9)
        coords['retenue_46_montant'] = (40.0, 726.0, 4, 9)
        coords['retenue_47_base'] = (227.0, 692.0, 4, 9)
        coords['retenue_47_montant'] = (40.0, 692.0, 4, 9)
        coords['retenue_48_base'] = (229.0, 663.0, 4, 9)
        coords['retenue_48_montant'] = (34.0, 663.0, 4, 9)
        coords['retenue_49_base'] = (227.0, 624.5, 4, 9)
        coords['retenue_49_montant'] = (34.0, 624.5, 4, 9)

        # ===== PAGE 4 – TFP et FOPROLOS =====
        coords['tfp_base_1'] = (235.0, 502.0, 4, 9)            # Industrie 1%
        coords['tfp_due_1'] = (115.0, 502.0, 4, 9)
        coords['tfp_base'] = (235.0, 490.5, 4, 9)              # Autres secteurs 2%
        coords['tfp_due'] = (115.0, 490.5, 4, 9)
        coords['tfp_avance_formation'] = (43.0, 479.0, 4, 9)   # Avance sur TFP (تسبقة التكوين)
        coords['tfp_total_due'] = (115.0, 408.0, 4, 9)         # المجموع colonne TFP due
        coords['tfp_total_ded'] = (43.0, 408.0, 4, 9)          # المجموع colonne déductions
        coords['tfp_restant_a_payer'] = (229.0, 381.0, 4, 9)   # الباقي المستوجب / الفائض
        coords['tfp_solde_label'] = (332.0, 381.5, 4, 9)       # ب (à payer) ou ف (crédit)

        # ── Cases OUI/NON — Page 4 ───────────────────────────────────────
        coords['tfp_formation_oui']  = (100.0, 539.5, 4, 10)
        coords['tfp_formation_non']  = (39.5,  540.0, 4, 10)
        coords['tva_exhaustion_oui'] = (113.0, 365.5, 4, 10)
        coords['tva_exhaustion_non'] = (54.0,  365.5, 4, 10)
        coords['tfp_exonere_oui']    = (428.0, 303.5, 4, 10)
        coords['tfp_exonere_non']    = (352.0, 303.5, 4, 10)
        coords['foprolos_base'] = (423.0, 239.0, 4, 9)
        coords['foprolos_taux'] = (230.0, 236.0, 4, 9)
        coords['foprolos_due'] = (100.0, 236.0, 4, 9)
        # Total retenues source bas de page 4
        coords['total_retenues_p4'] = (26.0, 586.0, 4, 11)     # Ajustable via Outils → Éditeur coordonnées PDF

        # ===== PAGE 5 – Droit de consommation =====
        # DC ventes: 3 taux (7%, 13%, 19%) — base à x~265, montant TVA à x~152
        # coords['dc_ca_net_tva'] = (268.0, 811.5, 5, 9)
        coords['dc_tabac_quantite'] = (330.0, 780.0, 5, 9)
        coords['dc_tabac_taux'] = (260.0, 780.0, 5, 9)
        coords['dc_tabac_montant'] = (167.0, 780.0, 5, 9)
        coords['dc_alcool_quantite'] = (330.0, 768.0, 5, 9)
        coords['dc_alcool_taux'] = (260.0, 768.0, 5, 9)
        coords['dc_alcool_montant'] = (167.0, 768.0, 5, 9)
        coords['dc_biere_quantite'] = (330.0, 756.0, 5, 9)
        coords['dc_biere_taux'] = (260.0, 756.0, 5, 9)
        coords['dc_biere_montant'] = (167.0, 756.0, 5, 9)
        coords['dc_vin_quantite'] = (330.0, 744.0, 5, 9)
        coords['dc_vin_taux'] = (260.0, 744.0, 5, 9)
        coords['dc_vin_montant'] = (167.0, 744.0, 5, 9)
        coords['dc_energie_quantite'] = (330.0, 732.0, 5, 9)
        coords['dc_energie_taux'] = (260.0, 732.0, 5, 9)
        coords['dc_energie_montant'] = (167.0, 732.0, 5, 9)
        coords['dc_ventes_montant'] = (167.0, 662.5, 5, 9)
        coords['dc_achats_locaux'] = (53.0, 701.5, 5, 9)
        coords['dc_achats_importes'] = (53.0, 685.0, 5, 9)
        coords['dc_total_achats'] = (55.0, 660.5, 5, 9)
        coords['dc_difference_ventes_achats'] = (53.0, 629.0, 5, 9)
        coords['dc_diff_label'] = (321.5, 628.5, 5, 9)
        coords['dc_report_precedent'] = (53.0, 616.0, 5, 9)
        coords['dc_montants_recuperes'] = (53.0, 604.0, 5, 9)
        coords['dc_reste_du'] = (53.0, 592.5, 5, 9)
        coords['dc_solde_label'] = (321.5, 597.5, 5, 9)

        # ===== PAGE 5 – TVA collectée et déductible =====
        # TVA collectée: 3 lignes (7%, 13%, 19%) à y~532, 520, 509
        coords['tva_7_base'] = (342.0, 532.0, 5, 9)
        coords['tva_7_tva'] = (156.0, 532.0, 5, 9)
        coords['tva_13_base'] = (341.0, 519.5, 5, 9)
        coords['tva_13_tva'] = (157.0, 521.5, 5, 9)
        coords['tva_19_base'] = (341.0, 508.5, 5, 9)
        coords['tva_19_tva'] = (157.0, 509.5, 5, 9)
        # Total montant TVA collectée et déductible
        coords['tva_total_collectee'] = (150.0, 111.5, 5, 10)
        # TVA déductible page 5 — colonne Base HT (x=325) + colonne TVA (x=48)
        coords['tva_ded_immobilisations_base'] = (325.0, 423.5, 5, 9)
        coords['tva_ded_immobilisations'] = (48.0, 423.5, 5, 9)
        coords['tva_ded_equipements_locaux_base'] = (325.0, 391.0, 5, 9)
        coords['tva_ded_equipements_locaux'] = (48.0, 391.0, 5, 9)
        coords['tva_ded_equipements_importes_base'] = (325.0, 376.5, 5, 9)
        coords['tva_ded_equipements_importes'] = (48.0, 376.5, 5, 9)
        coords['tva_ded_autres_locaux_base'] = (325.0, 347.5, 5, 9)
        coords['tva_ded_autres_locaux'] = (48.0, 347.5, 5, 9)
        coords['tva_ded_autres_importes_base'] = (325.0, 330.0, 5, 9)
        coords['tva_ded_autres_importes'] = (48.0, 326.0, 5, 9)
        # Total TVA déductible
        coords['tva_total_deductible'] = (48.0, 111.5, 5, 10)

        # ===== PAGE 6 – Résultats TVA, إرشادات أخرى et taxes 1-6 =====
        # Informations complémentaires (إرشادات أخرى — milieu de page 6)
        coords['achats_suspension_base']    = (252.0, 509.5, 6, 9)
        coords['achats_exoneres_base']      = (252.0, 445.0, 6, 9)
        coords['achats_non_assujetti_base'] = (252.0, 426.0, 6, 9)
        # TVA non déductible — base HT + montant TVA
        coords['base_non_deductible_total'] = (252.0, 401.0, 6, 9)
        coords['tva_non_deductible_total']  = (152.0, 401.0, 6, 9)
        # Ventes spéciales (export / suspension / exonérées / quai) — page 6
        coords['ventes_export_base']        = (252.0, 378.5, 6, 9)
        coords['ventes_export_tva']         = (52.0,  378.5, 6, 9)
        coords['ventes_suspension_base']    = (252.0, 361.5, 6, 9)
        coords['ventes_suspension_tva']     = (52.0,  361.5, 6, 9)
        coords['ventes_exonerees']          = (252.0, 344.5, 6, 9)
        coords['ventes_quai_base']          = (252.0, 327.0, 6, 9)
        coords['ventes_quai_tva']           = (52.0,  327.0, 6, 9)
        coords['reste_tva'] = (131.0, 805.0, 6, 10)
        coords['tva_report_precedent'] = (130.0, 790.0, 6, 9)
        coords['tva_a_payer'] = (60.0, 619.0, 6, 9)
        coords['tva_nouveau_report'] = (60.0, 619.0, 6, 9)
        coords['tva_paiement_label'] = (362.5, 620.8, 6, 9)
        coords['tva_report_label'] = (362.5, 620.8, 6, 9)
             
        # Taxes 1-8 (page 6) - positions reelles
        coords['autre_taxe_1_base'] = (190.0, 247.0, 6, 9)
        coords['autre_taxe_1_montant'] = (40.0, 249.0, 6, 9)
        coords['autre_taxe_2_base'] = (190.0, 232.0, 6, 9)
        coords['autre_taxe_2_montant'] = (40.0, 227.0, 6, 9)
        coords['autre_taxe_3_base'] = (190.0, 198.0, 6, 9)
        coords['autre_taxe_3_montant'] = (40.0, 198.0, 6, 9)
        coords['autre_taxe_4_base'] = (190.0, 185.0, 6, 9)
        coords['autre_taxe_4_montant'] = (40.0, 185.0, 6, 9)
        coords['autre_taxe_5_base'] = (190.0, 170.0, 6, 9)
        coords['autre_taxe_5_montant'] = (40.0, 170.0, 6, 9)
        coords['autre_taxe_6_base'] = (190.0, 156.0, 6, 9)
        coords['autre_taxe_6_montant'] = (40.0, 156.0, 6, 9)

        # ===== PAGE 7 - Taxes 9-16 =====
        coords['autre_taxe_7_base'] = (190.0, 770.0, 7, 9)
        coords['autre_taxe_7_montant'] = (40.0, 770.0, 7, 9)
        coords['autre_taxe_8_base'] = (190.0, 750.0, 7, 9)
        coords['autre_taxe_8_montant'] = (40.0, 750.0, 7, 9)
        coords['autre_taxe_9_base'] = (190.0, 725.0, 7, 9)
        coords['autre_taxe_9_montant'] = (38.0, 725.0, 7, 9)
        coords['autre_taxe_10_base'] = (190.0, 695.0, 7, 9)
        coords['autre_taxe_10_montant'] = (39.0, 695.0, 7, 9)
        coords['autre_taxe_11_base'] = (190.0, 680.0, 7, 9)
        coords['autre_taxe_11_montant'] = (39.0, 680.0, 7, 9)
        coords['autre_taxe_12_base'] = (190.0, 670.0, 7, 9)
        coords['autre_taxe_12_montant'] = (40.0, 670.0, 7, 9)
        coords['autre_taxe_13_base'] = (190.0, 638.0, 7, 9)
        coords['autre_taxe_13_montant'] = (40.0, 638.0, 7, 9)
        coords['autre_taxe_14_base'] = (190.0, 620.0, 7, 9)
        coords['autre_taxe_14_montant'] = (40.0, 620.0, 7, 9)
        coords['autre_taxe_15_base'] = (190.0, 600.0, 7, 9)
        coords['autre_taxe_15_montant'] = (40.0, 600.0, 7, 9)  
        coords['autre_taxe_16_base'] = (190.0, 565.0, 7, 9)
        coords['autre_taxe_16_montant'] = (40.0, 565.0, 7, 9)

        # Codes 17-30 page 7 (affiner avec l'editeur PDF coords si necessaire)
        coords['autre_taxe_17_base'] = (190.0, 540.0, 7, 9)
        coords['autre_taxe_17_montant'] = (40.0, 540.0, 7, 9)
        coords['autre_taxe_18_base'] = (190.0, 520.0, 7, 9)
        coords['autre_taxe_18_montant'] = (40.0, 520.0, 7, 9)
        coords['autre_taxe_19_base'] = (191.0, 485.0, 7, 9)
        coords['autre_taxe_19_montant'] = (40.0, 485.0, 7, 9)
        coords['autre_taxe_20_base'] = (190.0, 470.0, 7, 9)
        coords['autre_taxe_20_montant'] = (40.0, 470.0, 7, 9)
        coords['autre_taxe_21_base'] = (190.0, 450.0, 7, 9)
        coords['autre_taxe_21_montant'] = (41.0, 450.0, 7, 9)
        coords['autre_taxe_22_base'] = (190.0, 407.0, 7, 9)
        coords['autre_taxe_22_montant'] = (40.0, 407.0, 7, 9)
        coords['autre_taxe_23_base'] = (190.0, 375.0, 7, 9)
        coords['autre_taxe_23_montant'] = (40.0, 375.0, 7, 9)
        coords['autre_taxe_24_base'] = (190.0, 345.0, 7, 9)
        coords['autre_taxe_24_montant'] = (40.0, 345.0, 7, 9)
        coords['autre_taxe_25_base'] = (190.0, 330.0, 7, 9)
        coords['autre_taxe_25_montant'] = (40.0, 330.0, 7, 9)
        coords['autre_taxe_26_base'] = (190.0, 315.0, 7, 9)
        coords['autre_taxe_26_montant'] = (40.0, 315.0, 7, 9)
        coords['autre_taxe_27_base'] = (188.0, 301.0, 7, 9)
        coords['autre_taxe_27_montant'] = (39.0, 301.0, 7, 9)
        coords['autre_taxe_28_base'] = (190.0, 288.0, 7, 9)
        coords['autre_taxe_28_montant'] = (40.0, 288.0, 7, 9)
        coords['autre_taxe_29_base'] = (190.0, 270.0, 7, 9)
        coords['autre_taxe_29_montant'] = (41.0, 270.0, 7, 9)
        coords['autre_taxe_30_base'] = (189.0, 251.0, 7, 9)
        coords['autre_taxe_30_montant'] = (40.0, 251.0, 7, 9)
        # Total montant autres taxes CA (page 7 – bas de page)
        coords['total_autres_taxes_p7'] = (40.0, 235.0, 7, 11)     # Ajustable via Outils → Éditeur coordonnées PDF (debut page 8)

        # ===== PAGE 8 – Timbre fiscal, Taxe hôtelière et TCL =====
        # Timbre fiscal (معلوم الطابع الجبائي)
        coords['timbre_code_doc']  = (520.0, 664.0, 8, 9)
        coords['timbre_type_doc']  = (395.0, 664.0, 8, 9)
        coords['timbre_nb_docs']   = (190.0, 664.0, 8, 9)
        coords['timbre_total']     = (60.0,  664.0, 8, 9)
        coords['timbre_total_nb']  = (190.0, 598.0, 8, 9)
        coords['timbre_total_iii'] = (60.0,  598.0, 8, 9)
        coords['timbre_total_iv']  = (60.0,  571.5, 8, 9)
        # Taxe hôtelière (المعلوم على النزل — page 8)
        coords['hotel_base_p8']    = (330.0, 512.5, 8, 9)
        coords['hotel_montant_p8'] = (55.0,  507.5, 8, 9)
        # TCL (المعلوم على المؤسسات ذات الصبغة الصناعية أو التجارية أو المهنية)
        coords['mei_rqm_local']    = (62.0,  339.0, 8, 9)
        coords['tcl_assiette']     = (216.0, 283.0, 8, 9)
        coords['tcl_taux']         = (143.0, 283.0, 8, 9)
        coords['tcl_taxe_due']     = (61.0,  283.0, 8, 9)

        # ===== PAGE 9 – Suite TCL, Licence et Récapitulatif (حوصلة الأداءات) =====
        coords['tcl_i_p9']         = (55.0,  767.5, 9, 9)
        coords['tcl_total_p9']     = (55.0,  737.5, 9, 9)
        coords['tcl_minimum']      = (55.0,  706.5, 9, 9)
        coords['tcl_restant_du']   = (55.0,  694.0, 9, 9)
        # Droit de licence (معلوم الإجازة — page 9)
        coords['licence_commune_p9'] = (505.0, 581.5, 9, 9)
        coords['licence_total_p9']   = (45.0,  581.5, 9, 9)

        # Récapitulatif page 9 : 3 colonnes par ligne :
        #   - (I)   أصل الأداء              : x = 344.0 (clé de base)
        #   - (III) المبلغ المستوجب للدفع    : x = 175.0 (clé + "_iii")
        #   - المجموع (Total)               : x = 44.0  (clé + "_tot")
        _recap_rows = [
            ('total_retenues',         397.5, 9),
            ('total_tfp',              379.8, 9),
            ('total_foprolos',         346.0, 9),
            ('dc_a_payer_p9',          330.5, 9),
            ('total_tva',              312.5, 9),
            ('total_autres_taxes',     293.0, 9),
            ('total_timbre',           277.5, 9),
            ('total_taxes_hotelieres', 243.0, 9),
            ('total_tcl',              217.5, 9),
            ('total_droit_licence',    189.0, 9),
            ('total_general',          162.5, 10),
        ]
        for _rkey, _ry, _rfs in _recap_rows:
            coords[_rkey] = (344.0, _ry, 9, _rfs)
            coords[f'{_rkey}_iii'] = (175.0, _ry, 9, _rfs)
            coords[f'{_rkey}_tot'] = (44.0, _ry, 9, _rfs)


        # ===== PAGE 10 - Ville, Date et Signature =====
        coords['ville'] = (139.0, 699.0, 10, 10)
        coords['date_declaration'] = (55.0, 699.0, 10, 10)
        coords['signature'] = (164.0, 645.5, 10, 10)
        coords['nom_signataire'] = (97.0, 627.0, 10, 10)
        coords['qualite_signataire'] = (97.0, 613.0, 10, 10)

        # ===== PAGE 11 - Répartition TCL par municipalité (Section 1 : Superficie m² & Section 2 : CA) =====
        coords['tcl_p11_s1_montant']    = (420.0, 740.0, 11, 9)
        coords['tcl_p11_s1_total_surf'] = (405.0, 720.0, 11, 9)
        for _i, _ys1 in enumerate([597.0, 493.0, 397.0, 381.0], start=1):
            coords[f'tcl_p11_s1_mun_{_i}']    = (525.0, _ys1, 11, 8.5)
            coords[f'tcl_p11_s1_type_{_i}']   = (465.0, _ys1, 11, 8.5)
            coords[f'tcl_p11_s1_branch_{_i}'] = (425.0, _ys1, 11, 8.5)
            coords[f'tcl_p11_s1_surf_{_i}']   = (252.0, _ys1, 11, 8.5)
            coords[f'tcl_p11_s1_part_{_i}']   = (55.0,  _ys1, 11, 8.5)
        coords['tcl_p11_s1_sub_surf_1'] = (252.0, 520.0, 11, 8.5)
        coords['tcl_p11_s1_sub_part_1'] = (55.0,  520.0, 11, 8.5)
        coords['tcl_p11_s1_sub_surf_2'] = (252.0, 415.0, 11, 8.5)
        coords['tcl_p11_s1_sub_part_2'] = (55.0,  415.0, 11, 8.5)

        coords['tcl_p11_montant_repartir'] = (92.0, 358.5, 11, 9)
        for _i, _y11 in enumerate([321.5, 296.0, 270.5, 245.0], start=1):
            coords[f'tcl_p11_mun_{_i}']  = (415.0, _y11, 11, 9)
            coords[f'tcl_p11_ca_{_i}']   = (250.0, _y11, 11, 9)
            coords[f'tcl_p11_part_{_i}'] = (75.0,  _y11, 11, 9)
        coords['tcl_p11_total_ca']   = (250.0, 219.0, 11, 9)
        coords['tcl_p11_total_part'] = (75.0,  219.0, 11, 9)

        return coords

    # ==================== GÉNÉRATION PRINCIPALE ====================

    def generate_declaration_pdf(self, declaration_id, output_path=None):
        """Génère le PDF de la déclaration."""
        with self._db_session() as session:
            declaration = session.query(DeclarationMensuelle).filter_by(id=declaration_id).first()
            if not declaration:
                raise Exception("Déclaration introuvable")
            if not output_path:
                societe_name = declaration.societe.raison_sociale.replace(' ', '_').replace('/', '_')
                output_path = f"declaration_{societe_name}_{declaration.mois:02d}_{declaration.annee}.pdf"
            if self.use_template:
                self.fill_pdf_template(declaration, output_path)
                logger.info(f"PDF généré avec template : {output_path}")
            else:
                self.generate_pdf_fallback(declaration, output_path)
                logger.info(f"PDF généré sans template (fallback) : {output_path}")
        return output_path

    def generate_pdf_fallback(self, declaration, output_path):
        """Fallback si le template n'est pas disponible (à implémenter si nécessaire)."""
        # À implémenter si nécessaire
        raise NotImplementedError("Génération PDF sans template non implémentée")