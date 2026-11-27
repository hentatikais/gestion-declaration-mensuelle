# -*- coding: utf-8 -*-
# i18n.py
"""
Module d'internationalisation (i18n) léger pour GestionDeclarations Qt.

Langues supportées :
  - 'fr' : Français (langue source par défaut)
  - 'ar' : العربية (active automatiquement le mode RTL dans Qt)
  - 'en' : English

Usage :
    from i18n import tr, set_language, get_language, init_language
    btn = QPushButton(tr("Enregistrer"))
"""
from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path
from typing import Dict, Optional

logger = logging.getLogger(__name__)

SUPPORTED_LANGUAGES = [
    ("fr", "🇫🇷 Français"),
    ("ar", "🇹🇳 العربية"),
    ("en", "🇬🇧 English"),
]

_current_lang: str = "fr"
_translations: Dict[str, str] = {}


def _locales_dir() -> Path:
    """Retourne le dossier `locales/` (compatible dev et PyInstaller)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base = Path(getattr(sys, "_MEIPASS"))
    else:
        base = Path(os.path.dirname(os.path.abspath(__file__)))
    return base / "locales"


def _load_dict(lang: str) -> Dict[str, str]:
    if lang == "fr":
        return {}
    path = _locales_dir() / f"{lang}.json"
    if not path.exists():
        logger.warning(f"i18n: fichier de traduction introuvable : {path}")
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception as e:
        logger.error(f"i18n: erreur chargement {path}: {e}")
        return {}


def apply_layout_direction(app=None, lang: Optional[str] = None) -> None:
    """Applique RightToLeft pour l'arabe et LeftToRight sinon."""
    try:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        app_inst = app or QApplication.instance()
        if not isinstance(app_inst, QApplication):
            return
        code = lang or _current_lang
        direction = Qt.LayoutDirection.RightToLeft if code == "ar" else Qt.LayoutDirection.LeftToRight
        app_inst.setLayoutDirection(direction)
    except Exception as e:
        logger.debug(f"i18n.apply_layout_direction: {e}")


def get_language() -> str:
    """Retourne le code langue actif ('fr', 'ar' ou 'en')."""
    return _current_lang


def is_rtl() -> bool:
    """Retourne True si la langue courante s'écrit de droite à gauche (Arabe)."""
    return _current_lang == "ar"


def set_language(lang: str, app=None, persist: bool = True) -> str:
    """Change la langue courante, charge le dictionnaire et applique RTL/LTR."""
    global _current_lang, _translations
    valid_codes = {c for c, _ in SUPPORTED_LANGUAGES}
    code = lang if lang in valid_codes else "fr"
    _current_lang = code
    _translations = _load_dict(code)
    if persist:
        try:
            import config_manager
            config_manager.set_language(code)
        except Exception as e:
            logger.debug(f"i18n.set_language persist: {e}")
    apply_layout_direction(app=app, lang=code)
    return code


def init_language(app=None) -> str:
    """Initialise la langue au démarrage depuis config_manager."""
    try:
        import config_manager
        lang = config_manager.get_language()
    except Exception:
        lang = "fr"
    return set_language(lang, app=app, persist=False)


def tr(text: str, **kwargs) -> str:
    """Traduit `text` (clé française) dans la langue active.
    Repli automatique sur `text` si la clé n'est pas encore traduite.
    """
    translated = _translations.get(text, text) if _current_lang != "fr" else text
    if kwargs:
        try:
            return translated.format(**kwargs)
        except Exception:
            return translated
    return translated


# Alias court
_ = tr
