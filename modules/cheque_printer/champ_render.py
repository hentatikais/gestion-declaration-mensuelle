# -*- coding: utf-8 -*-
"""
Rendu de texte d'un champ de modèle, avec deux options facultatives définies
dans le modèle (clés du dictionnaire du champ) :

- "cases_x_mm" : liste des centres (en mm, sur le document) des petites cases
  d'un formulaire (ex. n° de compte du donneur d'ordre). Chaque caractère est
  centré dans sa case, les espaces sont ignorés. Si le texte a plus de
  caractères que de cases, l'option est ignorée (rien n'est tronqué) et le
  texte est imprimé normalement.

- "reduire_pour_tenir" (+ "taille_min", 6 pt par défaut) : la taille de police
  est réduite par pas de 0,25 pt jusqu'à ce que le texte tienne sur UNE ligne
  dans la largeur du champ. Utile pour un RIB de 20 chiffres dans une colonne
  étroite. Si même la taille minimale ne suffit pas, le retour à la ligne
  habituel s'applique.

Sans ces clés, le comportement est strictement celui d'avant.
"""

from PySide6.QtCore import QPointF, Qt


def _dessiner_cases(painter, champ, texte, y_px, px_per_mm, offset_x_mm):
    cases = champ.get("cases_x_mm") or []
    caracteres = [c for c in str(texte) if not c.isspace()]
    if not cases or not caracteres or len(caracteres) > len(cases):
        return False
    fm = painter.fontMetrics()
    ligne_de_base = y_px + fm.ascent()
    for caractere, centre_mm in zip(caracteres, cases):
        largeur = fm.horizontalAdvance(caractere)
        x = (centre_mm + offset_x_mm) * px_per_mm - largeur / 2.0
        painter.drawText(QPointF(x, ligne_de_base), caractere)
    return True


def _reduire_pour_tenir(painter, champ, texte, largeur_px):
    """Réduit la police jusqu'à tenir sur une ligne. Retourne True si le texte
    tient sur une ligne à la taille retenue."""
    police = painter.font()
    taille = police.pointSizeF()
    mini = float(champ.get("taille_min", 6) or 6)
    if taille <= mini:
        return painter.fontMetrics().horizontalAdvance(texte) <= largeur_px
    while taille > mini:
        police.setPointSizeF(taille)
        painter.setFont(police)
        if painter.fontMetrics().horizontalAdvance(texte) <= largeur_px:
            return True
        taille -= 0.25
    police.setPointSizeF(mini)
    painter.setFont(police)
    return painter.fontMetrics().horizontalAdvance(texte) <= largeur_px


def dessiner_texte_champ(painter, champ, texte, zone, flags_complets, px_per_mm, offset_x_mm=0.0):
    """
    Dessine 'texte' pour le champ 'champ'. La police du champ doit déjà être
    réglée sur 'painter'. 'zone' est le QRectF habituel (x, y, largeur, hauteur)
    et 'flags_complets' les drapeaux d'alignement + retour à la ligne.
    """
    if champ.get("cases_x_mm") and _dessiner_cases(
            painter, champ, texte, zone.y(), px_per_mm, offset_x_mm):
        return
    flags = flags_complets
    if champ.get("reduire_pour_tenir") and _reduire_pour_tenir(painter, champ, texte, zone.width()):
        # Le texte tient sur une ligne : on interdit tout retour à la ligne (sinon Qt peut
        # encore couper à un espace quand la largeur est atteinte à l'arrondi près).
        flags = (int(flags_complets) & ~int(Qt.TextWordWrap)) | int(Qt.TextSingleLine)
    painter.drawText(zone, flags, texte)
