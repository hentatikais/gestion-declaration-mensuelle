# -*- coding: utf-8 -*-
"""
Moteur d'impression et d'export PDF : dessine les champs d'un document
(chèque, traite, virement) aux positions (mm) définies dans le modèle.

Pour les chèques et traites (documents plus larges que hauts), la sortie
se fait sur une page A4 complète en orientation PAYSAGE, le document étant
centré VERTICALEMENT sur cette page.

Pour les autres documents (virement), la page personnalisée aux dimensions
exactes du document est utilisée.

Deux modes de sortie :
  - imprimante (aperçu ou dialogue d'impression) via print_preview /
    print_direct ;
  - fichier PDF (un ou plusieurs documents) via export_pdf /
    export_pdf_multiple.
"""

import logging
import os
from PySide6.QtGui import QFont, QPainter, QPixmap, QPageSize, QPageLayout
from PySide6.QtCore import QMarginsF, Qt, QSizeF, QRectF
from PySide6.QtPrintSupport import QPrinter, QPrintDialog, QPrintPreviewDialog

# Dimensions de référence d'une feuille A4 (mm)
A4_LARGEUR_MM = 210.0
A4_HAUTEUR_MM = 297.0

TYPES_PAYSAGE_A4 = ("cheque",)
TYPES_PORTRAIT_A4_CENTRE = ("traite",)

logger = logging.getLogger("print_service")


def build_printer(largeur_mm, hauteur_mm, type_doc=None):
    """
    Construit un QPrinter adapté au type de document :

    - Chèque / traite : page A4 complète en orientation Paysage (297 x 210mm).
    - Autres documents (virement) : page personnalisée aux dimensions
      exactes du document.
    """
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)

    if type_doc in TYPES_PAYSAGE_A4:
        page_size = QPageSize(QSizeF(A4_LARGEUR_MM, A4_HAUTEUR_MM), QPageSize.Unit.Millimeter)
        orientation = QPageLayout.Orientation.Landscape
    elif type_doc in TYPES_PORTRAIT_A4_CENTRE:
        page_size = QPageSize(QSizeF(A4_LARGEUR_MM, A4_HAUTEUR_MM), QPageSize.Unit.Millimeter)
        orientation = QPageLayout.Orientation.Portrait
    elif largeur_mm > hauteur_mm:
        page_size = QPageSize(QSizeF(hauteur_mm, largeur_mm), QPageSize.Unit.Millimeter)
        orientation = QPageLayout.Orientation.Landscape
    else:
        page_size = QPageSize(QSizeF(largeur_mm, hauteur_mm), QPageSize.Unit.Millimeter)
        orientation = QPageLayout.Orientation.Portrait

    layout = QPageLayout(page_size, orientation, QMarginsF(0, 0, 0, 0))
    printer.setPageLayout(layout)
    printer.setFullPage(True)
    return printer


def calculer_offset_centrage(largeur_mm, hauteur_mm, type_doc=None):
    """
    Retourne (offset_x_mm, offset_y_mm) à ajouter à la position de chaque
    champ pour centrer le document sur la page réellement utilisée.
    - Chèque (A4 Paysage) : centré verticalement.
    - Traite (A4 Portrait) : centrée horizontalement en haut de page.
    """
    if type_doc in TYPES_PAYSAGE_A4:
        page_hauteur_mm = A4_LARGEUR_MM  # 210mm une fois en paysage
        offset_y = max(0.0, (page_hauteur_mm - hauteur_mm) / 2)
        return 0.0, offset_y
    if type_doc in TYPES_PORTRAIT_A4_CENTRE:
        offset_x = max(0.0, (A4_LARGEUR_MM - largeur_mm) / 2)
        return offset_x, 0.0
    return 0.0, 0.0


def _draw_background(painter: QPainter, printer: QPrinter, fond_image, largeur_mm, hauteur_mm,
                      offset_x_mm=0.0, offset_y_mm=0.0):
    """Dessine, si présent, le scan du formulaire vierge en fond de page."""
    if not fond_image:
        return
    from modules.cheque_printer import database as db
    chemin = db.resoudre_fond(fond_image)
    if not chemin:
        logger.warning("Fond introuvable, ignoré : %s", fond_image)
        return
    from modules.cheque_printer.image_utils import charger_pixmap_oriente
    pixmap = charger_pixmap_oriente(chemin)
    if pixmap.isNull():
        logger.warning("Impossible de charger le fond : %s", chemin)
        return
    dpi = printer.logicalDpiX()
    px_per_mm = dpi / 25.4
    largeur_px = int(largeur_mm * px_per_mm)
    hauteur_px = int(hauteur_mm * px_per_mm)
    x_px = int(offset_x_mm * px_per_mm)
    y_px = int(offset_y_mm * px_per_mm)
    painter.drawPixmap(x_px, y_px, largeur_px, hauteur_px, pixmap)


def render_document(painter: QPainter, printer: QPrinter, champs, valeurs: dict,
                     fond_image=None, largeur_mm=None, hauteur_mm=None,
                     offset_x_mm=0.0, offset_y_mm=0.0):
    """Dessine un document complet (fond + champs)."""
    if fond_image and largeur_mm and hauteur_mm:
        _draw_background(painter, printer, fond_image, largeur_mm, hauteur_mm,
                          offset_x_mm, offset_y_mm)

    dpi = printer.logicalDpiX()
    px_per_mm = dpi / 25.4

    for champ in champs:
        key = champ["key"]
        texte = valeurs.get(key, "")
        if not texte:
            continue
        font = QFont("Arial")
        font.setPointSizeF(float(champ.get("size", 10)))
        font.setBold(bool(champ.get("bold", False)))
        painter.setFont(font)
        x = (champ["x"] + offset_x_mm) * px_per_mm
        y = (champ["y"] + offset_y_mm) * px_per_mm
        largeur_champ_mm = champ.get("largeur", 100)
        largeur_px = largeur_champ_mm * px_per_mm
        align = champ.get("align", "left")
        flags = Qt.AlignmentFlag.AlignLeft
        if align == "center":
            flags = Qt.AlignmentFlag.AlignHCenter
        elif align == "right":
            flags = Qt.AlignmentFlag.AlignRight
        zone = QRectF(x, y, largeur_px, 5000)
        # Options facultatives du champ (cases par chiffre, réduction de police) :
        # voir champ_render.py. Sans ces options, le rendu est identique à avant.
        from modules.cheque_printer.champ_render import dessiner_texte_champ
        dessiner_texte_champ(
            painter, champ, str(texte), zone,
            int(flags | Qt.AlignmentFlag.AlignTop) | int(Qt.TextFlag.TextWordWrap),
            px_per_mm, offset_x_mm,
        )


# ----------------------------------------------------------------------
# Impression (imprimante physique ou virtuelle)
# ----------------------------------------------------------------------
def print_preview(champs, valeurs, largeur_mm, hauteur_mm, parent=None, fond_image=None, type_doc=None):
    """Ouvre un aperçu avant impression."""
    printer = build_printer(largeur_mm, hauteur_mm, type_doc)
    offset_x_mm, offset_y_mm = calculer_offset_centrage(largeur_mm, hauteur_mm, type_doc)
    dialog = QPrintPreviewDialog(printer, parent)

    def _paint(p):
        painter = QPainter(p)
        render_document(painter, p, champs, valeurs, fond_image, largeur_mm, hauteur_mm,
                         offset_x_mm, offset_y_mm)
        painter.end()

    dialog.paintRequested.connect(_paint)
    dialog.exec()


def print_direct(champs, valeurs, largeur_mm, hauteur_mm, parent=None, fond_image=None, type_doc=None):
    """Ouvre la boîte de dialogue d'impression classique puis imprime."""
    printer = build_printer(largeur_mm, hauteur_mm, type_doc)
    offset_x_mm, offset_y_mm = calculer_offset_centrage(largeur_mm, hauteur_mm, type_doc)
    dialog = QPrintDialog(printer, parent)
    if dialog.exec() == QPrintDialog.DialogCode.Accepted:
        painter = QPainter(printer)
        render_document(painter, printer, champs, valeurs, fond_image, largeur_mm, hauteur_mm,
                         offset_x_mm, offset_y_mm)
        painter.end()
        return True
    return False


# ----------------------------------------------------------------------
# Export PDF
# ----------------------------------------------------------------------
def export_pdf(champs, valeurs, largeur_mm, hauteur_mm, output_path, fond_image=None, type_doc=None):
    """
    Exporte UN document en PDF vers `output_path`.

    Le rendu est identique à celui de l'impression (mêmes positions en mm,
    même fond, même orientation de page). Aucun dialogue n'est affiché.

    Retourne True si le fichier a bien été créé, False sinon (le détail
    de l'erreur est journalisé).
    """
    try:
        printer = build_printer(largeur_mm, hauteur_mm, type_doc)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(output_path)
        offset_x_mm, offset_y_mm = calculer_offset_centrage(largeur_mm, hauteur_mm, type_doc)

        painter = QPainter()
        if not painter.begin(printer):
            logger.error("Impossible d'initialiser le moteur PDF vers %s.", output_path)
            return False
        try:
            render_document(painter, printer, champs, valeurs, fond_image,
                             largeur_mm, hauteur_mm, offset_x_mm, offset_y_mm)
        finally:
            painter.end()

        if os.path.isfile(output_path):
            logger.info("PDF exporté : %s", output_path)
            return True
        logger.error("Le fichier PDF n'a pas été créé : %s", output_path)
        return False
    except Exception:
        logger.exception("Échec de l'export PDF vers %s.", output_path)
        return False


def export_pdf_multiple(documents, output_path):
    """
    Exporte PLUSIEURS documents dans un même fichier PDF multi-pages.

    documents : liste de dicts au format :
        {"champs": [...], "valeurs": {...},
         "largeur_mm": float, "hauteur_mm": float,
         "fond_image": str|None, "type_doc": str|None}

    Les dimensions / type du PREMIER document déterminent la mise en page
    de tout le PDF (idéal pour un lot d'échéances partageant le même
    modèle). Chaque document occupe une page.

    Retourne True si le fichier a bien été créé.
    """
    if not documents:
        logger.warning("export_pdf_multiple : aucun document à exporter.")
        return False

    premier = documents[0]
    try:
        printer = build_printer(premier["largeur_mm"], premier["hauteur_mm"], premier.get("type_doc"))
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(output_path)
        offset_x_mm, offset_y_mm = calculer_offset_centrage(
            premier["largeur_mm"], premier["hauteur_mm"], premier.get("type_doc"))

        painter = QPainter()
        if not painter.begin(printer):
            logger.error("Impossible d'initialiser le moteur PDF vers %s.", output_path)
            return False
        try:
            for i, doc in enumerate(documents):
                if i > 0:
                    printer.newPage()
                render_document(
                    painter, printer,
                    doc["champs"], doc["valeurs"], doc.get("fond_image"),
                    doc["largeur_mm"], doc["hauteur_mm"],
                    offset_x_mm, offset_y_mm,
                )
        finally:
            painter.end()

        if os.path.isfile(output_path):
            logger.info("PDF multi-pages exporté : %s (%d pages)", output_path, len(documents))
            return True
        logger.error("Le fichier PDF n'a pas été créé : %s", output_path)
        return False
    except Exception:
        logger.exception("Échec de l'export PDF multi-pages vers %s.", output_path)
        return False