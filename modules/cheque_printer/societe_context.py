# -*- coding: utf-8 -*-
"""
Société active de la session en cours.

L'utilisateur choisit une société au démarrage (voir ui/societe_dialog.py) ;
tous les écrans (comptes, émission, historique...) travaillent ensuite sur
cette société uniquement. Ce module ne contient que l'état courant, pour
éviter de faire circuler l'identifiant de société dans tous les constructeurs.
"""

_societe_id = None
_societe_nom = ""


def definir(societe_id, nom):
    global _societe_id, _societe_nom
    _societe_id = societe_id
    _societe_nom = nom or ""


def courante_id():
    """Identifiant de la société active (None si aucune n'est choisie)."""
    return _societe_id


def courante_nom():
    return _societe_nom
