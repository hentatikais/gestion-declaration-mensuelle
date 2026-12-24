# -*- coding: utf-8 -*-
# export_pdf.py (version corrigée)
"""
Module d'export PDF pour GestionDeclarations
Génère des rapports PDF pour les déclarations
"""

from __future__ import annotations
from msgbox_qt import styled_critical, styled_warning, styled_info
import logging
from datetime import datetime
from PySide6.QtWidgets import QFileDialog, QWidget
from PySide6.QtCore import QObject, Signal

logger = logging.getLogger(__name__)

try:
    from reportlab.lib import colors  # type: ignore[import-untyped]
    from reportlab.lib.pagesizes import A4  # type: ignore[import-untyped]
    from reportlab.lib.units import mm  # type: ignore[import-untyped]
    from reportlab.platypus import (  # type: ignore[import-untyped]
        SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, 
        PageBreak
    )
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle  # type: ignore[import-untyped]
    from reportlab.lib.enums import TA_CENTER  # type: ignore[import-untyped]
    REPORTLAB_AVAILABLE = True
except ImportError:
    REPORTLAB_AVAILABLE = False
    logger.warning("ReportLab non installé. L'export PDF est désactivé.")


class PDFExporter(QObject):
    """Générateur de rapports PDF."""
    
    progress = Signal(str)  # Message de progression
    finished = Signal(bool, str)  # Succès, message
    
    def __init__(self, parent=None):
        super().__init__(parent)
        
    def export_declaration(self, declaration, session, filepath: str) -> bool:
        """
        Exporte une déclaration au format PDF.
        
        Args:
            declaration: Objet DeclarationMensuelle
            session: Session SQLAlchemy
            filepath: Chemin du fichier de sortie
            
        Returns:
            True si l'export a réussi, False sinon
        """
        if not REPORTLAB_AVAILABLE:
            logger.error("ReportLab non disponible")
            return False
            
        try:
            self.progress.emit("Préparation du document...")
            
            # Récupérer les données associées
            from models import TVA, RetenueSource, TFP, FOPROLOS, DroitConsommation, TaxesMunicipales, AutresTaxesCA
            
            # Récupérer la TVA
            tva = session.query(TVA).filter_by(declaration_id=declaration.id).first()
            
            # Récupérer les retenues
            retenues = session.query(RetenueSource).filter_by(declaration_id=declaration.id).all()
            
            # Récupérer TFP et FOPROLOS
            tfp = session.query(TFP).filter_by(declaration_id=declaration.id).first()
            foprolos = session.query(FOPROLOS).filter_by(declaration_id=declaration.id).first()
            
            # Récupérer Droit de consommation
            droit_conso = session.query(DroitConsommation).filter_by(declaration_id=declaration.id).first()
            
            # Récupérer Taxes municipales
            taxes_mun = session.query(TaxesMunicipales).filter_by(declaration_id=declaration.id).first()
            
            # Récupérer les autres taxes
            autres_taxes = session.query(AutresTaxesCA).filter_by(declaration_id=declaration.id).all()
            
            # Créer le document
            doc = SimpleDocTemplate(
                filepath,
                pagesize=A4,
                rightMargin=15*mm,
                leftMargin=15*mm,
                topMargin=20*mm,
                bottomMargin=15*mm
            )
            
            # Styles
            styles = getSampleStyleSheet()
            title_style = ParagraphStyle(
                'CustomTitle',
                parent=styles['Heading1'],
                fontSize=16,
                alignment=TA_CENTER,
                spaceAfter=20,
                textColor=colors.HexColor('#1976D2')
            )
            
            subtitle_style = ParagraphStyle(
                'CustomSubtitle',
                parent=styles['Normal'],
                fontSize=10,
                alignment=TA_CENTER,
                spaceAfter=20,
                textColor=colors.HexColor('#757575')
            )
            
            section_style = ParagraphStyle(
                'SectionTitle',
                parent=styles['Heading2'],
                fontSize=12,
                spaceBefore=15,
                spaceAfter=10,
                textColor=colors.HexColor('#1565C0')
            )
            
            # Contenu du document
            story = []
            
            # En-tête
            societe = declaration.societe
            story.append(Paragraph("Déclaration fiscale mensuelle", title_style))
            
            # Informations de la déclaration
            info_text = f"""
            <b>Période :</b> {declaration.mois:02d}/{declaration.annee}<br/>
            <b>Société :</b> {societe.raison_sociale if societe else 'N/A'}<br/>
            <b>Identifiant fiscal :</b> {societe.identifiant_fiscal if societe else 'N/A'}<br/>
            <b>Matricule fiscal :</b> {societe.identifiant_tva if societe else 'N/A'}<br/>
            <b>Date d'édition :</b> {datetime.now().strftime('%d/%m/%Y %H:%M')}
            """
            story.append(Paragraph(info_text, subtitle_style))
            story.append(Spacer(1, 10*mm))
            
            # Calculer les totaux (alignés sur DeclarationMensuelle.calculate_total)
            total_tva = (tva.tva_a_payer or 0.0) if tva else 0.0
            total_retenues = sum(r.montant or 0.0 for r in retenues)
            if tfp:
                total_tfp = (
                    float(tfp.reste_a_payer)
                    if getattr(tfp, "reste_a_payer", None) is not None
                    else max(0.0, float(tfp.taxe_due or 0.0) - float(getattr(tfp, "avance_formation", 0.0) or 0.0))
                )
            else:
                total_tfp = 0.0
            total_foprolos = (foprolos.contribution_due or 0.0) if foprolos else 0.0
            total_dc = (droit_conso.dc_a_payer or 0.0) if droit_conso else 0.0
            total_mun = (taxes_mun.total_municipal or 0.0) if taxes_mun else 0.0
            total_autres = sum(t.montant or 0.0 for t in autres_taxes)
            if getattr(declaration, "timbre_fiscal", None):
                total_timbre = sum((t.taxe_due or 0.0) for t in declaration.timbre_fiscal)
            else:
                total_timbre = sum(f.timbre or 0.0 for f in declaration.factures_vente) if declaration.factures_vente else 0.0
            
            if hasattr(declaration, 'calculate_total'):
                total_general = declaration.calculate_total()
            else:
                total_general = total_tva + total_retenues + total_tfp + total_foprolos + total_dc + total_mun + total_autres + total_timbre
            
            # Tableau récapitulatif
            recap_data = [
                ["Rubrique", "Base (D)", "Taux", "Montant (D)"],
                ["TVA à payer", f"{(tva.tva_a_payer or 0.0):,.3f}" if tva else "0.000", "-", f"{total_tva:,.3f}"],
                ["Retenues à la source", "-", "-", f"{total_retenues:,.3f}"],
                ["TFP", f"{(tfp.base_imposition or 0.0):,.3f}" if tfp else "0.000", f"{(tfp.taux or 0.0)*100:.1f}%" if tfp else "-", f"{total_tfp:,.3f}"],
                ["FOPROLOS", f"{(foprolos.base_contribution or 0.0):,.3f}" if foprolos else "0.000", f"{(foprolos.taux or 0.0)*100:.1f}%" if foprolos else "-", f"{total_foprolos:,.3f}"],
                ["Droit de consommation", "-", "-", f"{total_dc:,.3f}"],
                ["Taxes municipales", "-", "-", f"{total_mun:,.3f}"],
                ["Autres taxes", "-", "-", f"{total_autres:,.3f}"],
                ["Timbre fiscal", "-", "-", f"{total_timbre:,.3f}"],
                ["", "", "", ""],
                ["TOTAL GÉNÉRAL", "", "", f"{total_general:,.3f}"]
            ]
            
            recap_table = Table(recap_data, colWidths=[70*mm, 45*mm, 30*mm, 45*mm])
            recap_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1976D2')),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('ALIGN', (1, 1), (3, -1), 'RIGHT'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('FONTSIZE', (0, 0), (-1, 0), 10),
                ('BOTTOMPADDING', (0, 0), (-1, 0), 8),
                ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#E3F2FD')),
                ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
                # Quadrillage complet sur TOUTES les lignes
                ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
                ('BOX', (0, 0), (-1, -1), 1.5, colors.black),
            ]))
            
            story.append(recap_table)
            story.append(Spacer(1, 15*mm))
            
            # Détail TVA si disponible
            if tva and (tva.total_tva_collectee or tva.total_tva_deductible):
                story.append(PageBreak())
                story.append(Paragraph("Détail de la TVA", section_style))
                
                tva_data = [
                    ["", "Base", "TVA"],
                    ["Ventes au taux de 7%", f"{tva.ca_taux_7_base or 0:,.3f}", f"{tva.ca_taux_7_tva or 0:,.3f}"],
                    ["Ventes au taux de 13%", f"{tva.ca_taux_13_base or 0:,.3f}", f"{tva.ca_taux_13_tva or 0:,.3f}"],
                    ["Ventes au taux de 19%", f"{tva.ca_taux_19_base or 0:,.3f}", f"{tva.ca_taux_19_tva or 0:,.3f}"],
                    ["", "", ""],
                    ["TOTAL TVA COLLECTÉE", "", f"{tva.total_tva_collectee or 0:,.3f}"],
                    ["", "", ""],
                    ["Achats d'immobilisations", f"{tva.achats_immobilisations_base or 0:,.3f}", f"{tva.achats_immobilisations_tva or 0:,.3f}"],
                    ["Achats d'équipements locaux", f"{tva.achats_equipements_locaux_base or 0:,.3f}", f"{tva.achats_equipements_locaux_tva or 0:,.3f}"],
                    ["Achats d'équipements importés", f"{tva.achats_equipements_importes_base or 0:,.3f}", f"{tva.achats_equipements_importes_tva or 0:,.3f}"],
                    ["Achats autres locaux", f"{tva.achats_autres_locaux_base or 0:,.3f}", f"{tva.achats_autres_locaux_tva or 0:,.3f}"],
                    ["Achats autres importés", f"{tva.achats_autres_importes_base or 0:,.3f}", f"{tva.achats_autres_importes_tva or 0:,.3f}"],
                    ["", "", ""],
                    ["TOTAL TVA DÉDUCTIBLE", "", f"{tva.total_tva_deductible or 0:,.3f}"],
                    ["", "", ""],
                    ["Report du mois précédent", "", f"{tva.report_mois_precedent or 0:,.3f}"],
                    ["TVA À PAYER", "", f"{tva.tva_a_payer or 0:,.3f}"],
                ]
                
                tva_table = Table(tva_data, colWidths=[90*mm, 50*mm, 50*mm])
                tva_table.setStyle(TableStyle([
                    ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1976D2')),
                    ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                    ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                    ('ALIGN', (1, 1), (-1, -1), 'RIGHT'),
                    ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                    ('FONTNAME', (0, 5), (-1, 5), 'Helvetica-Bold'),
                    ('FONTNAME', (0, 12), (-1, 12), 'Helvetica-Bold'),
                    ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
                ]))
                
                story.append(tva_table)
            
            # Détail des retenues
            if retenues:
                story.append(Spacer(1, 10*mm))
                story.append(Paragraph("Détail des retenues à la source", section_style))
                
                ret_data = [["Code", "Intitulé", "Base", "Taux", "Montant"]]
                for r in retenues:
                    raw_t = float(r.taux or 0.0)
                    pct_t = raw_t * 100.0 if 0.0 < raw_t < 0.5 else raw_t
                    ret_data.append([
                        str(r.code),
                        r.intitule[:40] if r.intitule else "-",
                        f"{r.assiette or 0:,.3f}",
                        f"{pct_t:.2f}%",
                        f"{r.montant or 0:,.3f}"
                    ])
                
                ret_table = Table(ret_data, colWidths=[30*mm, 60*mm, 35*mm, 25*mm, 35*mm])
                ret_table.setStyle(TableStyle([
                    ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1976D2')),
                    ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                    ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                    ('ALIGN', (2, 1), (4, -1), 'RIGHT'),
                    ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                    ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
                ]))
                
                story.append(ret_table)
            
            # Pied de page
            story.append(Spacer(1, 20*mm))
            from constants import APP_VERSION as _APP_VER
            footer_text = f"Document généré par GestionDeclarations v{_APP_VER} le {datetime.now().strftime('%d/%m/%Y à %H:%M')}"
            story.append(Paragraph(footer_text, styles['Normal']))
            
            self.progress.emit("Génération du PDF...")
            doc.build(story, onFirstPage=self._add_page_number, 
                     onLaterPages=self._add_page_number)
            
            self.progress.emit("PDF généré avec succès")
            return True
            
        except Exception as e:
            logger.error(f"Erreur lors de l'export PDF: {e}", exc_info=True)
            self.finished.emit(False, str(e))
            return False
    
    def _add_page_number(self, canvas, doc):
        """Ajoute les numéros de page."""
        canvas.saveState()
        canvas.setFont('Helvetica', 8)
        canvas.drawString(
            doc.leftMargin + 10*mm,
            doc.bottomMargin - 5*mm,
            f"Page {doc.page}"
        )
        canvas.restoreState()


def print_preview_pdf(parent: QWidget, declaration, db_manager) -> bool:
    """
    Exporte discrètement la déclaration en PDF dans le répertoire temporaire 
    et l'ouvre dans un QPrintPreviewDialog pour l'aperçu avant impression.
    Si QPdfDocument n'est pas disponible, on fait un 'fallback' sur l'impression de l'OS.
    """
    import os
    import tempfile
    
    if not REPORTLAB_AVAILABLE:
        styled_warning(
            parent, "Erreur", "Le module ReportLab n'est pas installé."
        )
        return False
        
    try:
        societe_nom = declaration.societe.raison_sociale.replace(" ", "_")[:20] if declaration.societe else "societe"
        temp_dir = tempfile.gettempdir()
        filepath = os.path.join(temp_dir, f"apercu_{societe_nom}_{declaration.mois:02d}_{declaration.annee}.pdf")
        
        session = db_manager.get_session()
        if not session:
            styled_critical(parent, "Erreur", "Impossible d'ouvrir la base de données")
            return False
            
        try:
            from models import DeclarationMensuelle
            from sqlalchemy.orm import joinedload, selectinload
            
            fresh_decl = (session.query(DeclarationMensuelle)
                          .options(
                              joinedload(DeclarationMensuelle.societe),
                              joinedload(DeclarationMensuelle.tva),
                              joinedload(DeclarationMensuelle.tfp),
                              joinedload(DeclarationMensuelle.foprolos),
                              joinedload(DeclarationMensuelle.droit_consommation),
                              joinedload(DeclarationMensuelle.taxes_municipales),
                              selectinload(DeclarationMensuelle.retenue_source),
                              selectinload(DeclarationMensuelle.autres_taxes_ca),
                          )
                          .filter_by(id=declaration.id)
                          .first())
                          
            if not fresh_decl:
                return False

            # UTILISER LE GÉNÉRATEUR PDF AVEC TEMPLATE
            try:
                from pdf_generator import PDFGenerator
                logger.info("✅ pdf_generator importé avec succès")
                gen = PDFGenerator(db_manager)
                logger.info(f"✅ PDFGenerator créé (use_template={gen.use_template})")
                # generate_declaration_pdf attend un ID, pas un objet
                gen.generate_declaration_pdf(fresh_decl.id, filepath)
                logger.info(f"✅ PDF généré avec template : {filepath}")
            except ImportError as ie:
                logger.warning(f"pdf_generator.py non disponible (ImportError: {ie}), fallback sur ReportLab sans template")
                exporter = PDFExporter(parent)
                success = exporter.export_declaration(fresh_decl, session, filepath)
                if not success:
                    return False
            except Exception as e:
                logger.error(f"Erreur génération PDF avec template : {e}", exc_info=True)
                styled_critical(parent, "Erreur", f"Erreur lors de la génération du PDF :\n{str(e)}")
                return False

            # Tentative d'afficher l'aperçu natif avec PySide6.QtPdf
            try:
                from PySide6.QtPdf import QPdfDocument
                from PySide6.QtPrintSupport import QPrintPreviewDialog, QPrinter
                from PySide6.QtGui import QPainter, QPageSize
                from PySide6.QtCore import QSize, Qt

                pdf_doc = QPdfDocument(parent)
                pdf_doc.load(filepath)

                if pdf_doc.status() != QPdfDocument.Status.Ready:
                    raise Exception("Impossible de lire le document PDF généré.")

                printer = QPrinter(QPrinter.PrinterMode.HighResolution)
                printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))

                preview = QPrintPreviewDialog(printer, parent)
                preview.setWindowTitle("🖨  Aperçu avant impression — Déclaration fiscale")
                # Ajouter les boutons agrandir / minimiser / fermer
                preview.setWindowFlags(
                    preview.windowFlags()
                    | Qt.WindowType.WindowMinMaxButtonsHint
                )

                # Taille initiale : 90 % de l'écran disponible
                from PySide6.QtWidgets import QApplication
                screen = QApplication.primaryScreen().availableGeometry()
                w = int(screen.width() * 0.90)
                h = int(screen.height() * 0.90)
                preview.resize(w, h)
                preview.setMinimumSize(900, 700)
                # Centrer sur l'écran
                preview.move(
                    screen.x() + (screen.width() - w) // 2,
                    screen.y() + (screen.height() - h) // 2
                )
                # Permettre le redimensionnement libre (pas de taille fixe)
                preview.setSizeGripEnabled(True)

                def handle_paint(printer_p):
                    """Render all PDF pages to printer - single QPainter for all pages."""
                    from PySide6.QtCore import QRect

                    # IMPORTANT : un seul QPainter pour tout le document.
                    # Creer/detruire le painter dans la boucle ecrase les pages precedentes.
                    painter = QPainter(printer_p)
                    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

                    for page_idx in range(pdf_doc.pageCount()):
                        if page_idx > 0:
                            printer_p.newPage()

                        # Dimensions PDF en points
                        page_size_pts = pdf_doc.pagePointSize(page_idx)
                        pdf_width = page_size_pts.width()
                        pdf_height = page_size_pts.height()

                        # Zone imprimable en pixels device
                        page_rect = printer_p.pageRect(QPrinter.Unit.DevicePixel)
                        printer_width = page_rect.width()
                        printer_height = page_rect.height()

                        # Echelle pour tenir dans la zone imprimable
                        scale_x = printer_width / pdf_width if pdf_width else 1
                        scale_y = printer_height / pdf_height if pdf_height else 1
                        scale = min(scale_x, scale_y)

                        # Rendu haute resolution (4x) pour grilles et textes nets
                        render_scale = 4.0
                        render_width = int(pdf_width * render_scale)
                        render_height = int(pdf_height * render_scale)
                        img = pdf_doc.render(page_idx, QSize(render_width, render_height))

                        # Rectangle cible centre dans la page
                        target_width = int(pdf_width * scale)
                        target_height = int(pdf_height * scale)
                        offset_x = int((printer_width - target_width) / 2)
                        offset_y = int((printer_height - target_height) / 2)
                        target_rect = QRect(offset_x, offset_y, target_width, target_height)

                        painter.drawImage(target_rect, img)

                    painter.end()

                preview.paintRequested.connect(handle_paint)
                preview.exec()
                return True
            except Exception as ex:
                logger.warning(f"L'aperçu QtPdf a échoué: {ex}. Utilisation de os.startfile.")
                if hasattr(os, 'startfile'):
                    os.startfile(filepath)  # Ouvre le PDF avec l'application par défaut (Aperçu)
                    return True
                else:
                    styled_warning(parent, "Erreur", "Impression non gérée sur cet OS.")
                    return False
        finally:
            session.close()
    except Exception as e:
        logger.error(f"Erreur print_preview_pdf: {e}", exc_info=True)
        styled_critical(parent, "Erreur", f"Erreur lors de l'aperçu :\n{str(e)}")
        return False


def export_pdf_dialog(parent: QWidget, declaration, db_manager) -> bool:
    """
    Affiche un dialogue pour exporter une déclaration en PDF.
    
    Args:
        parent: Widget parent
        declaration: Déclaration à exporter
        db_manager: Gestionnaire de base de données
        
    Returns:
        True si l'export a réussi, False sinon
    """
    if not REPORTLAB_AVAILABLE:
        styled_warning(
            parent,
            "Export PDF indisponible",
            "Le module ReportLab n'est pas installé.\n\n"
            "Installez-le avec : pip install reportlab"
        )
        return False
    
    # Demander le chemin de sauvegarde
    societe_nom = declaration.societe.raison_sociale.replace(" ", "_")[:20] if declaration.societe else "societe"
    default_name = f"declaration_{societe_nom}_{declaration.mois:02d}_{declaration.annee}.pdf"
    filepath, _ = QFileDialog.getSaveFileName(
        parent,
        "Exporter en PDF",
        default_name,
        "PDF Files (*.pdf)"
    )
    
    if not filepath:
        return False
    
    try:
        # Ouvrir une session
        session = db_manager.get_session()
        if not session:
            styled_critical(parent, "Erreur", "Impossible d'ouvrir la base de données")
            return False
        
        try:
            # Rafraîchir l'objet declaration
            from models import DeclarationMensuelle
            from sqlalchemy.orm import joinedload, selectinload
            
            fresh_decl = (session.query(DeclarationMensuelle)
                          .options(
                              joinedload(DeclarationMensuelle.societe),
                              joinedload(DeclarationMensuelle.tva),
                              joinedload(DeclarationMensuelle.tfp),
                              joinedload(DeclarationMensuelle.foprolos),
                              joinedload(DeclarationMensuelle.droit_consommation),
                              joinedload(DeclarationMensuelle.taxes_municipales),
                              selectinload(DeclarationMensuelle.retenue_source),
                              selectinload(DeclarationMensuelle.autres_taxes_ca),
                          )
                          .filter_by(id=declaration.id)
                          .first())
            
            if not fresh_decl:
                styled_critical(parent, "Erreur", "Déclaration non trouvée")
                return False
            
            # Exporter
            exporter = PDFExporter(parent)
            success = exporter.export_declaration(fresh_decl, session, filepath)
            
            if success:
                styled_info(
                    parent,
                    "Export PDF réussi",
                    f"Le PDF a été généré avec succès :\n{filepath}"
                )
                return True
            else:
                styled_critical(
                    parent,
                    "Erreur d'export",
                    "Une erreur est survenue lors de la génération du PDF."
                )
                return False
                
        finally:
            session.close()
            
    except Exception as e:
        logger.error(f"Erreur lors de l'export PDF: {e}", exc_info=True)
        styled_critical(
            parent,
            "Erreur",
            f"Erreur lors de l'export PDF :\n{str(e)}"
        )
        return False