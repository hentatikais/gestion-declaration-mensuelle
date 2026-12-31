# -*- coding: utf-8 -*-
"""Point d'entrée léger dédié aux terminaux de Caisse Tactile (GestionERP_POS.exe).

Conçu pour être compilé SANS PostgreSQL embarqué (`pgserver`) ni modules fiscaux/TEJ/paie :
- Mode Client réseau (vers le serveur PostgreSQL GestionERP) + Cache SQLite hors-ligne local.
- Connexion utilisateur + lancement direct en plein écran de `PosCaisseDialogQt`.
"""
from __future__ import annotations

import os
import sys
from typing import Any


def main() -> int:
    from PySide6.QtWidgets import QApplication
    from constants import APP_NAME, APP_VERSION
    from theme_qt import apply_theme

    app = QApplication(sys.argv)
    app.setApplicationName(f"{APP_NAME} POS")
    app.setApplicationVersion(APP_VERSION)
    apply_theme(app)

    # Force le mode client réseau (pas de pgserver embarqué sur un terminal POS léger)
    from config_manager import get_app_config
    from database_pg import DatabaseManager

    cfg = get_app_config()
    db_type = str(cfg.get("db_type") or "postgres")
    db_mode = "client" if db_type == "postgres" else "autonome"
    db_manager = DatabaseManager(
        db_path=str(cfg.get("db_path") or ""),
        db_mode=db_mode,
        db_type=db_type,
    )

    from login_users_qt import LoginDialog
    login = LoginDialog(None, db_manager=db_manager)
    if login.exec() != login.DialogCode.Accepted or not getattr(login, "logged_user", None):
        return 0

    user = login.logged_user
    from compat_bridge import set_current_user
    set_current_user(user)

    # Sélection de la société (première société active accessible)
    societe_id: int = 1
    soc_nom: str = "Société"
    soc_mf: str = ""
    session = db_manager.get_session()
    if session:
        try:
            from models import Societe
            soc: Any = session.query(Societe).filter_by(is_active=True).order_by(Societe.id).first()
            if soc is not None:
                societe_id = int(soc.id)
                soc_nom = str(soc.raison_sociale or "Société")
                soc_mf = str(soc.identifiant_fiscal or "")
        finally:
            session.close()

    caissier_nom = f"{getattr(user, 'prenom', '') or ''} {getattr(user, 'nom', '') or ''}".strip() or str(getattr(user, "username", "Caissier"))
    from pos_caisse_dialog_qt import PosCaisseDialogQt
    dlg = PosCaisseDialogQt(
        None,
        db_manager,
        societe_id,
        societe_nom=soc_nom,
        societe_mf=soc_mf,
        caissier=caissier_nom,
    )
    dlg.showMaximized()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
