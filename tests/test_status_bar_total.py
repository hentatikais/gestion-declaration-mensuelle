# -*- coding: utf-8 -*-
import sys
import os
import time
from datetime import datetime
from pathlib import Path

PROJECT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT))

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QCoreApplication, QTimer
from database_pg import DatabaseManager
from models import DeclarationMensuelle, FactureAchat, TVA, StatutDeclaration
from app_qt import MainWindowQt
from startup_fix_qt import LazyTabLoader

def run_test():
    app = QApplication.instance()
    if not app:
        app = QApplication(sys.argv)
    
    db = DatabaseManager()
    session = db.get_session()
    assert session is not None
    
    # 1. Fetch or create a test declaration
    decl = session.query(DeclarationMensuelle).order_by(DeclarationMensuelle.id.desc()).first()
    if not decl:
        print("No declaration found in DB to run test. Creating one...")
        from models import Societe
        soc = session.query(Societe).first()
        if not soc:
            soc = Societe(raison_sociale="Test Company", type_activite="Industrie")
            session.add(soc)
            session.commit()
        decl = DeclarationMensuelle(societe_id=soc.id, mois=5, annee=2026, statut=StatutDeclaration.BROUILLON)
        session.add(decl)
        session.commit()
    
    decl_id = decl.id
    print(f"Testing with Declaration ID: {decl_id}")
    
    # 2. Instantiate main window
    main_win = MainWindowQt(db, None, None)
    
    # 3. Instantiate the LazyTabLoader and set up connections
    loader = LazyTabLoader(main_win, db)
    main_win.declaration_loaded.connect(loader.on_declaration_loaded)
    main_win.bridge.data_refreshed.connect(
        lambda: loader.on_declaration_loaded(main_win.current_declaration))
    
    # 4. Trigger declaration loading
    main_win.bridge.declaration_changed.emit(decl_id)
    
    # Let event loop run to process lazy tabs loading
    # We will run a QTimer to check the status bar total after loading and recalculation
    def check_initial():
        print("Initial load completed.")
        print(f"Status Bar total: {main_win._status_total._val.text()}")
        header_text = f"{main_win._header_period_lbl.text()} {main_win._header_total_lbl.text()}"
        print(f"Header declaration label: {header_text}")
        
        # Now simulate adding/modifying an invoice
        # We will directly add a FactureAchat to the database for this declaration
        session_test = db.get_session()
        assert session_test is not None
        try:
            # Let's see the current number of factures
            current_count = session_test.query(FactureAchat).filter_by(declaration_id=decl_id).count()
            print(f"Current purchase invoices count: {current_count}")
            
            # Add a new purchase invoice
            new_invoice = FactureAchat(
                declaration_id=decl_id,
                societe_id=decl.societe_id,
                fournisseur="Supplier TEST_BAR",
                facture_numero=f"TEST-{int(time.time())}",
                date_facture=datetime(decl.annee, decl.mois, 1),
                base_19=1000.0,
                tva_19=190.0,
                total_ht=1000.0,
                total_tva=190.0,
                total_ttc=1190.0,
                type_achat="autres_locaux",
                ordre=current_count + 1
            )
            session_test.add(new_invoice)
            session_test.commit()
            print("Successfully added new test purchase invoice of 1190.000 D.")
        finally:
            session_test.close()
        
        # Trigger refresh signal as FacturesTabQt does
        main_win.bridge.data_refreshed.emit()
        
        # Run QTimer to check total after recalculation queue executes
        QTimer.singleShot(1500, check_after_change)

    def check_after_change():
        print("Recalculation and refresh completed.")
        status_total = main_win._status_total._val.text()
        header_total = f"{main_win._header_period_lbl.text()} {main_win._header_total_lbl.text()}"
        print(f"New Status Bar total: {status_total}")
        print(f"New Header label: {header_total}")
        
        # Let's clean up the added test invoice so database stays clean
        session_clean = db.get_session()
        assert session_clean is not None
        try:
            test_invoice = session_clean.query(FactureAchat).filter_by(
                declaration_id=decl_id, fournisseur="Supplier TEST_BAR"
            ).first()
            if test_invoice:
                session_clean.delete(test_invoice)
                session_clean.commit()
                print("Cleaned up test purchase invoice.")
        finally:
            session_clean.close()
            
        # Re-trigger refresh to put total back to original state
        main_win.bridge.data_refreshed.emit()
        
        # Stop QApplication after test
        QCoreApplication.quit()

    # Wait 1000ms for lazy load queue to finish
    QTimer.singleShot(1000, check_initial)
    app.exec()

if __name__ == "__main__":
    run_test()
