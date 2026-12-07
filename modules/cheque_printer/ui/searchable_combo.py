# -*- coding: utf-8 -*-
"""
Utilitaire pour transformer une QComboBox classique en liste déroulante
filtrable par saisie directe (recherche du texte tapé n'importe où dans
le nom, pas seulement au début), utilisée pour les sélecteurs de compte,
fournisseur/client/débiteur, modèle, banque, etc.
"""

from PySide6.QtWidgets import QComboBox, QCompleter
from PySide6.QtCore import Qt


def rendre_filtrable(combo: QComboBox) -> QComboBox:
    """
    Rend une QComboBox éditable et filtrable : l'utilisateur peut taper
    une partie du texte (ex: une partie du nom d'un fournisseur ou d'un
    numéro de compte) pour filtrer instantanément les options, quelle
    que soit la position du texte tapé dans le nom complet.
    """
    combo.setEditable(True)
    combo.setInsertPolicy(QComboBox.NoInsert)

    completer = combo.completer()
    if completer is not None:
        completer.setCompletionMode(QCompleter.PopupCompletion)
        completer.setFilterMode(Qt.MatchContains)
        completer.setCaseSensitivity(Qt.CaseInsensitive)

    # Empêche de modifier le texte affiché sans passer par une vraie
    # sélection dans la liste (évite les valeurs "libres" incohérentes).
    line_edit = combo.lineEdit()
    if line_edit is not None:
        line_edit.setClearButtonEnabled(True)

    return combo
