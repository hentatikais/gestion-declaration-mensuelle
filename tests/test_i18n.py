# -*- coding: utf-8 -*-
"""Tests unitaires pour le module d'internationalisation (FR / AR / EN + RTL)."""
from PySide6.QtCore import Qt

import i18n


def test_i18n_translations_and_rtl(qapp_session):
    # Français (défaut)
    i18n.set_language("fr", app=qapp_session, persist=False)
    assert i18n.get_language() == "fr"
    assert i18n.is_rtl() is False
    assert i18n.tr("Factures") == "Factures"
    assert qapp_session.layoutDirection() == Qt.LayoutDirection.LeftToRight

    # Arabe (RTL automatique)
    i18n.set_language("ar", app=qapp_session, persist=False)
    assert i18n.get_language() == "ar"
    assert i18n.is_rtl() is True
    assert i18n.tr("Factures") == "الفواتير"
    assert i18n.tr("Sociétés") == "الشركات"
    assert qapp_session.layoutDirection() == Qt.LayoutDirection.RightToLeft

    # Anglais (LTR)
    i18n.set_language("en", app=qapp_session, persist=False)
    assert i18n.get_language() == "en"
    assert i18n.is_rtl() is False
    assert i18n.tr("Factures") == "Invoices"
    assert i18n.tr("Sociétés") == "Companies"
    assert qapp_session.layoutDirection() == Qt.LayoutDirection.LeftToRight

    # Repli automatique si clé inconnue
    assert i18n.tr("Clé inconnue XYZ") == "Clé inconnue XYZ"

    # Restaurer le français pour ne pas impacter les autres tests
    i18n.set_language("fr", app=qapp_session, persist=False)
