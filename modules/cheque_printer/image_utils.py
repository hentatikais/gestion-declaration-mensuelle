# -*- coding: utf-8 -*-
"""
Chargement d'image avec correction automatique de l'orientation EXIF,
via PIL plutôt que via les mécanismes internes de Qt (QImageReader.
setAutoTransform s'est révélé peu fiable selon les plateformes/versions
de Qt et les valeurs d'orientation EXIF rencontrées) : PIL gère cette
correction de façon fiable et cohérente, y compris sous Windows.
"""

from PySide6.QtGui import QImage, QPixmap


def charger_pixmap_oriente(path):
    """
    Charge une image depuis 'path' en appliquant la rotation/le miroir
    indiqué par ses métadonnées EXIF, et retourne un QPixmap prêt à
    l'emploi. Retourne un QPixmap nul (isNull() == True) en cas d'échec.
    """
    try:
        from PIL import Image, ImageOps
        img = Image.open(path)
        img = ImageOps.exif_transpose(img)
        img = img.convert("RGBA")
        data = img.tobytes("raw", "RGBA")
        qimage = QImage(data, img.width, img.height, QImage.Format_RGBA8888)
        # .copy() : la mémoire de 'data' (bytes Python) doit être dupliquée
        # par Qt avant d'être libérée par le garbage collector.
        return QPixmap.fromImage(qimage.copy())
    except Exception:
        # Repli : chargement Qt classique (sans correction EXIF), pour ne
        # jamais complètement échouer même si PIL/Pillow est indisponible
        # ou rencontre un format d'image qu'il ne sait pas décoder.
        pix = QPixmap(path)
        return pix
