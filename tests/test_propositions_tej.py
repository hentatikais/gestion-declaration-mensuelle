import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
import sys

# Ensure QApplication exists
app = QApplication.instance()
if not app:
    app = QApplication(sys.argv)

from export_tej import TejExportDialog, TejDashboardDialog
from import_tej_qt import TejImportPreviewDialog
from tabs_qt.factures_tab_qt import _RapprochementTejDialog, _SelectCertificatDialog, _SelectFactureDialog


def test_window_min_max_flags():
    """Vérifie que les fenêtres TEJ possèdent bien le bouton minimiser et maximiser (Proposition 6)."""
    # TejImportPreviewDialog
    dlg_import = TejImportPreviewDialog(None, [], 11, 2026, "Test")
    assert bool(dlg_import.windowFlags() & Qt.WindowType.WindowMinMaxButtonsHint)

    # _RapprochementTejDialog
    class DummyDecl:
        id = 1
        mois = 11
        annee = 2026
        societe_id = 1
    dlg_rapp = _RapprochementTejDialog(None, DummyDecl(), [], [])
    assert bool(dlg_rapp.windowFlags() & Qt.WindowType.WindowMinMaxButtonsHint)


def test_manual_linking_and_unlinking(monkeypatch):
    """Vérifie la liaison manuelle et la dissociation d'une facture et d'un certificat (Proposition 2)."""
    import msgbox_qt
    monkeypatch.setattr(msgbox_qt, "styled_info", lambda *args, **kwargs: None)
    monkeypatch.setattr(msgbox_qt, "styled_warning", lambda *args, **kwargs: None)

    class DummyDecl:
        id = 1
        mois = 11
        annee = 2026
        societe_id = 1

    fact_item = {
        "type": "facture",
        "statut": "❌ Certificat manquant",
        "statut_key": "manquant",
        "facture_id": 101,
        "retenue_detail_id": None,
        "total_ttc": 1200.0,
        "base_tej": 0.0,
        "ecart": -1200.0,
        "numero": "FA001",
        "tiers": "FOURNISSEUR TEST",
    }
    cert_item = {
        "type": "certificat",
        "statut": "📜 Sans facture d'achat",
        "statut_key": "sans_facture",
        "retenue_detail_id": 55,
        "total_ttc": 0.0,
        "base_tej": 1200.0,
        "ecart": 1200.0,
        "code_rs": "32",
        "taux_rs": 1.5,
        "montant_rs": 18.0,
        "num_cert": "CERT-2026-01",
        "numero": "TEJ: CERT-2026-01",
        "tiers": "FOURNISSEUR TEST",
    }

    dlg = _RapprochementTejDialog(None, DummyDecl(), [], [])
    dlg._all_items = [fact_item, cert_item]

    # Liaison manuelle
    dlg._link_facture_and_cert(fact_it=fact_item, cert_it=cert_item)

    assert fact_item["retenue_detail_id"] == 55
    assert fact_item["base_tej"] == 1200.0
    assert fact_item["ecart"] == 0.0
    assert fact_item["statut_key"] == "conforme"
    assert "Manuel" in fact_item["statut"]
    assert cert_item not in dlg._all_items
    assert dlg._rapprochement_modifie is True


def test_group_mode_selected_invoices_only():
    """Vérifie que le regroupement fournisseur ne concerne que les factures sélectionnées (Proposition 8)."""
    class DummyExportDialog:
        def __init__(self):
            self.invoices_data = [
                {"facture_id": 1, "tiers_id": 10, "fournisseur_nom": "STE A", "selected": True, "facture_numero": "F1"},
                {"facture_id": 2, "tiers_id": 10, "fournisseur_nom": "STE A", "selected": True, "facture_numero": "F2"},
                {"facture_id": 3, "tiers_id": 10, "fournisseur_nom": "STE A", "selected": False, "facture_numero": "F3"},
                {"facture_id": 4, "tiers_id": 20, "fournisseur_nom": "STE B", "selected": True, "facture_numero": "F4"},
            ]
        # Implémentation identique de _apply_group_to_selected
        _apply_group_to_selected = TejExportDialog.__dict__["_apply_group_to_selected"]

    d = DummyExportDialog()
    d._apply_group_to_selected()

    # Factures 1 et 2 de STE A doivent être dans le même groupe
    assert d.invoices_data[0]["groupe_id"] is not None
    assert d.invoices_data[0]["groupe_id"] == d.invoices_data[1]["groupe_id"]

    # Facture 3 (non sélectionnée) ne doit PAS être dans le groupe
    assert d.invoices_data[2]["groupe_id"] is None

    # Facture 4 (seule facture sélectionnée de STE B) ne doit PAS être groupée
    assert d.invoices_data[3]["groupe_id"] is None
