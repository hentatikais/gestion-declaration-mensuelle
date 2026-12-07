# -*- coding: utf-8 -*-
"""
Service de numérisation (scan) d'un document papier (chèque, traite,
formulaire de virement vierge) afin de l'utiliser comme calque de
référence pour positionner précisément les champs avant impression.

Sur Windows, une tentative de scan réel est faite via WIA (Windows Image
Acquisition, pilotes standards des scanners/imprimantes multifonctions)
grâce à pywin32. Si aucun scanner n'est détecté, si pywin32 n'est pas
installé, ou si l'application tourne sur un autre OS, la fonction
retourne (None, message) et l'interface propose alors d'importer
directement un fichier image (photo ou scan déjà enregistré).
"""

import os
import sys
import tempfile


def scanner_disponible():
    """Indique si une tentative de scan natif (WIA/Windows) est possible."""
    return sys.platform.startswith("win")


def scan_document():
    """
    Tente de numériser un document via le scanner par défaut du système
    (WIA sous Windows). Retourne (chemin_image, message_erreur_ou_none).
    """
    if not sys.platform.startswith("win"):
        return None, ("La numérisation directe n'est disponible que sous Windows "
                       "(pilotes WIA). Veuillez importer une image scannée existante.")

    try:
        import win32com.client
    except ImportError:
        return None, ("Le module 'pywin32' n'est pas installé. Installez-le avec "
                       "'pip install pywin32' pour activer le scan direct, ou "
                       "importez une image déjà scannée.")

    try:
        wia = win32com.client.Dispatch("WIA.CommonDialog")
        device = wia.ShowSelectDevice()
        if device is None:
            return None, "Aucun scanner sélectionné."
        item = device.Items[1]
        image = wia.ShowTransfer(item)
        tmp_path = os.path.join(tempfile.gettempdir(), "scan_document_cheque.bmp")
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        image.SaveFile(tmp_path)
        return tmp_path, None
    except Exception as exc:  # pilote absent, périphérique non prêt, annulation, etc.
        return None, (f"La numérisation a échoué ou a été annulée ({exc}). "
                       f"Vous pouvez importer une image déjà scannée à la place.")
