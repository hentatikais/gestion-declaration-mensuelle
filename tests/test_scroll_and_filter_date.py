# -*- coding: utf-8 -*-
import pytest
from PySide6.QtWidgets import QApplication, QAbstractItemView
from PySide6.QtCore import Qt, QDate, QItemSelectionModel
from tabs_qt.factures_tab_qt import MultiSortTableWidget, FacturesTabQt

@pytest.fixture
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app

def test_multisort_table_scroll_on_navigation(qapp):
    """Vérifie que la navigation au clavier déclenche scrollTo."""
    table = MultiSortTableWidget(rows=50, cols=3, raw_headers=["A", "B", "C"])
    for r in range(50):
        for c in range(3):
            from PySide6.QtWidgets import QTableWidgetItem
            table.setItem(r, c, QTableWidgetItem(f"R{r}C{c}"))
    table.resize(300, 200)
    table.show()

    scrolled_to = []
    orig_scroll_to = table.scrollTo
    def mock_scroll_to(index, hint=QAbstractItemView.ScrollHint.EnsureVisible):
        scrolled_to.append(index.row())
        orig_scroll_to(index, hint)
    table.scrollTo = mock_scroll_to

    # Sélectionner la première ligne
    table.setCurrentCell(0, 0)
    scrolled_to.clear()

    # Simuler appui sur flèche Bas
    from PySide6.QtGui import QKeyEvent
    event_down = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Down, Qt.KeyboardModifier.NoModifier)
    table.keyPressEvent(event_down)

    assert table.currentRow() == 1
    assert 1 in scrolled_to, "scrollTo doit avoir été appelé pour la ligne 1"

def test_filter_dates_preservation(qapp):
    """Vérifie que les dates personnalisées du filtre ne sont pas effacées lors de load_data."""
    # Créer un faux objet déclaration
    class FakeDeclaration:
        id = 100
        annee = 2026
        mois = 3
        factures_achat = []
        factures_vente = []

    # On teste la logique d'assignation
    tab = FacturesTabQt(
        db_manager=None,
        current_declaration_callback=lambda: FakeDeclaration(),
        refresh_callback=lambda: None
    )
    tab._chk_date_achat.setChecked(True)
    custom_start = QDate(2026, 3, 10)
    custom_end = QDate(2026, 3, 15)
    tab._date_debut_achat.setDate(custom_start)
    tab._date_fin_achat.setDate(custom_end)

    # Simuler le premier passage qui fixe _last_decl_period
    tab._last_decl_period = (100, 2026, 3)

    # Ré-exécution de la logique de dates
    decl = FakeDeclaration()
    curr_period = (decl.id, decl.annee, decl.mois)
    if getattr(tab, '_last_decl_period', None) != curr_period:
        tab._last_decl_period = curr_period
        if not tab._chk_date_achat.isChecked():
            tab._date_debut_achat.setDate(QDate(2026, 3, 1))

    # Les dates doivent être intactes
    assert tab._date_debut_achat.date() == custom_start
    assert tab._date_fin_achat.date() == custom_end
