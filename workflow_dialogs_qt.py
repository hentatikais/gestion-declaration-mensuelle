# -*- coding: utf-8 -*-
# dialogs_qt/workflow_dialogs_qt.py
"""
Dialogs Workflow de déclaration — PySide6
  - ValidationDialog    : Valider une déclaration
  - PaiementDialog      : Enregistrer un paiement
  - RectificativeDialog : Créer une déclaration rectificative
"""
from __future__ import annotations
from msgbox_qt import styled_critical, styled_warning
import logging
from contextlib import contextmanager
from datetime import datetime
from typing import Optional

from PySide6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLabel, QLineEdit, QPushButton, QComboBox, QDoubleSpinBox,
    QTextEdit, QFrame, QDateEdit, QGroupBox
)
from PySide6.QtCore import Qt, Slot, QDate

from theme_qt import COLORS, apply_calendar_style

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Dialog : Valider une déclaration
# ─────────────────────────────────────────────────────────────────────────────
class ValidationDialog(QDialog):
    """
    Confirme la validation d'une déclaration (passage BROUILLON → VALIDÉE).
    Affiche le montant total et demande confirmation.
    """

    def __init__(self, parent: Optional[QWidget], db_manager,
                 declaration, current_user=None):
        super().__init__(parent)
        self.db_manager    = db_manager
        self.declaration   = declaration
        self.current_user  = current_user
        self.setWindowTitle("Validation de la déclaration")
        self.setModal(True)
        self.setMinimumWidth(480)
        self._build()

    def _build(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(16)

        # En-tête
        header = QLabel("✅  Valider la déclaration")
        header.setStyleSheet(
            f"color:{COLORS['primary_dark']}; font-size:14pt; font-weight:700;")
        vl.addWidget(header)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{COLORS['border']};")
        vl.addWidget(sep)

        # Récapitulatif
        info_box = QGroupBox("Récapitulatif")
        fl = QFormLayout(info_box)
        fl.setSpacing(10)

        decl = self.declaration
        try:
            from constants import MOIS_NOMS
            mois_nom = MOIS_NOMS.get(decl.mois, str(decl.mois))
        except ImportError:
            mois_nom = str(decl.mois)

        societe_nom = decl.societe.raison_sociale if decl.societe else "—"
        statut_val  = getattr(decl.statut, 'value', str(decl.statut))

        for label, value in [
            ("Société :",     societe_nom),
            ("Période :",     f"{mois_nom} {decl.annee}"),
            ("Statut actuel :", statut_val),
            ("Montant total :", f"{decl.montant_total or 0:.3f} D"),
        ]:
            key_lbl = QLabel(label)
            key_lbl.setStyleSheet(
                f"color:{COLORS['text_secondary']}; font-weight:600;")
            val_lbl = QLabel(value)
            if label == "Montant total :":
                val_lbl.setStyleSheet(
                    f"color:{COLORS['error']}; font-weight:700; font-size:12pt;")
            fl.addRow(key_lbl, val_lbl)

        vl.addWidget(info_box)

        # Avertissement
        warn = QLabel(
            "⚠️  Après validation, la déclaration ne pourra plus être modifiée.\n"
            "Assurez-vous que toutes les données sont correctes."
        )
        warn.setWordWrap(True)
        warn.setStyleSheet(
            f"background:{COLORS['warning_light']}; color:{COLORS['warning']};"
            "border-radius:6px; padding:10px; font-weight:500;")
        vl.addWidget(warn)

        # Boutons
        bar = QHBoxLayout()
        btn_ok = QPushButton("✅  Confirmer la validation")
        btn_ok.setStyleSheet(
            f"background:{COLORS['success']};color:white;border-radius:6px;"
            "padding:8px 20px;font-weight:600;font-size:10pt;")
        btn_ok.clicked.connect(self._validate)

        btn_cancel = QPushButton("Annuler")
        btn_cancel.setStyleSheet(
            f"background:{COLORS['error']};color:white;border-radius:6px;"
            "padding:8px 16px;")
        btn_cancel.clicked.connect(self.reject)

        bar.addStretch()
        bar.addWidget(btn_ok)
        bar.addWidget(btn_cancel)
        vl.addLayout(bar)

    @Slot()
    def _validate(self):
        try:
            from models import DeclarationMensuelle
            with self._db_session() as session:
                decl = session.query(DeclarationMensuelle).filter_by(
                    id=self.declaration.id).first()
                if not decl:
                    styled_critical(self, "Erreur", "Déclaration introuvable.")
                    return
                if not decl.peut_etre_validee:
                    styled_warning(self, "Attention",
                        f"Impossible de valider — statut : "                        f"{getattr(decl.statut,'value',str(decl.statut))}")
                    return
                decl.valider(self.current_user)
            self.accept()
        except Exception as e:
            logger.error(f"ValidationDialog._validate: {e}")
            styled_critical(self, "Erreur", str(e))

    @contextmanager
    def _db_session(self):
        session = self.db_manager.get_session()
        if not session:
            raise RuntimeError("Impossible d'obtenir une session DB")
        try:
            yield session; session.commit()
        except Exception:
            session.rollback(); raise
        finally:
            session.close()


# ─────────────────────────────────────────────────────────────────────────────
# Dialog : Enregistrer un paiement
# ─────────────────────────────────────────────────────────────────────────────
class PaiementDialog(QDialog):
    """Enregistre un paiement (passage VALIDÉE → PAYÉE)."""

    MODES = ["Virement", "Chèque", "Espèces", "Carte bancaire", "Autre"]

    def __init__(self, parent: Optional[QWidget], db_manager,
                 declaration, current_user=None):
        super().__init__(parent)
        self.db_manager   = db_manager
        self.declaration  = declaration
        self.current_user = current_user
        self.setWindowTitle("Enregistrer un paiement")
        self.setModal(True)
        self.setMinimumWidth(440)
        self._build()

    def _build(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(12)

        header = QLabel("💳  Enregistrement du paiement")
        header.setStyleSheet(
            f"color:{COLORS['primary_dark']}; font-size:13pt; font-weight:700;")
        vl.addWidget(header)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{COLORS['border']};")
        vl.addWidget(sep)

        fl = QFormLayout(); fl.setSpacing(10)

        # Montant
        self._montant_spin = QDoubleSpinBox()
        self._montant_spin.setMinimum(0)
        self._montant_spin.setMaximum(999_999_999)
        self._montant_spin.setDecimals(3)
        _reste = getattr(self.declaration, "reste_a_payer", None)
        _val_def = float(_reste) if (_reste is not None and float(_reste) > 0.0) else float(self.declaration.montant_total or 0.0)
        self._montant_spin.setValue(round(_val_def, 3))
        self._montant_spin.setMinimumWidth(160)
        fl.addRow("Montant payé (D) * :", self._montant_spin)

        # Mode
        self._mode_combo = QComboBox()
        for m in self.MODES:
            self._mode_combo.addItem(m)
        fl.addRow("Mode de paiement :", self._mode_combo)

        # Référence
        self._ref = QLineEdit()
        self._ref.setPlaceholderText("N° chèque, référence virement…")
        fl.addRow("Référence :", self._ref)

        # Banque
        self._banque = QLineEdit()
        self._banque.setPlaceholderText("Nom de la banque")
        fl.addRow("Banque :", self._banque)

        # Date paiement
        self._date = QDateEdit(QDate.currentDate())
        self._date.setDisplayFormat("dd/MM/yyyy")
        self._date.setCalendarPopup(True)
        apply_calendar_style(self._date)
        fl.addRow("Date paiement :", self._date)

        vl.addLayout(fl)

        # Info montant total
        total_info = QLabel(
            f"ℹ️  Montant total de la déclaration : "
            f"{self.declaration.montant_total or 0:.3f} D"
        )
        total_info.setStyleSheet(
            f"color:{COLORS['info']}; background:{COLORS['info_light']};"
            "border-radius:6px; padding:8px; font-weight:500;")
        vl.addWidget(total_info)

        # Boutons
        bar = QHBoxLayout()
        btn_ok = QPushButton("💳  Enregistrer le paiement")
        btn_ok.setStyleSheet(
            f"background:{COLORS['primary']};color:white;border-radius:6px;"
            "padding:8px 20px;font-weight:600;")
        btn_ok.clicked.connect(self._save)

        btn_cancel = QPushButton("Annuler")
        btn_cancel.setStyleSheet(
            f"background:{COLORS['error']};color:white;border-radius:6px;"
            "padding:8px 16px;")
        btn_cancel.clicked.connect(self.reject)

        bar.addStretch()
        bar.addWidget(btn_ok)
        bar.addWidget(btn_cancel)
        vl.addLayout(bar)

    @Slot()
    def _save(self):
        montant = self._montant_spin.value()
        if montant <= 0:
            styled_warning(self, "Attention", "Le montant payé doit être supérieur à 0.")
            return
        try:
            from models import DeclarationMensuelle
            with self._db_session() as session:
                decl = session.query(DeclarationMensuelle).filter_by(
                    id=self.declaration.id).first()
                if not decl:
                    styled_critical(self, "Erreur", "Déclaration introuvable.")
                    return
                if not decl.peut_etre_payee:
                    styled_warning(self, "Attention", "Cette déclaration ne peut pas être payée dans son état actuel.")
                    return
                qd = self._date.date()
                decl.enregistrer_paiement(
                    montant=montant,
                    user=self.current_user,
                    mode=self._mode_combo.currentText(),
                    reference=self._ref.text().strip() or None,
                    banque=self._banque.text().strip() or None,
                )
                decl.date_paiement = datetime(qd.year(), qd.month(), qd.day())
            self.accept()
        except Exception as e:
            logger.error(f"PaiementDialog._save: {e}")
            styled_critical(self, "Erreur", str(e))

    @contextmanager
    def _db_session(self):
        session = self.db_manager.get_session()
        if not session:
            raise RuntimeError("Impossible d'obtenir une session DB")
        try:
            yield session; session.commit()
        except Exception:
            session.rollback(); raise
        finally:
            session.close()


# ─────────────────────────────────────────────────────────────────────────────
# Dialog : Créer une déclaration rectificative
# ─────────────────────────────────────────────────────────────────────────────
class RectificativeDialog(QDialog):
    """Crée une déclaration rectificative (Type 2) à partir d'une déclaration payée."""

    def __init__(self, parent: Optional[QWidget], db_manager,
                 declaration, current_user=None):
        super().__init__(parent)
        self.db_manager   = db_manager
        self.declaration  = declaration
        self.current_user = current_user
        self.created_id: Optional[int] = None
        self.setWindowTitle("Créer une déclaration rectificative")
        self.setModal(True)
        self.setMinimumWidth(460)
        self._build()

    @contextmanager
    def _db_session(self):
        """Context manager DB : commit auto, rollback si exception."""
        session = self.db_manager.get_session()
        if session is None:
            raise RuntimeError("Impossible d'obtenir une session DB")
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


    def _build(self):
        vl = QVBoxLayout(self)
        vl.setSpacing(12)

        header = QLabel("📝  Déclaration rectificative (Type 2)")
        header.setStyleSheet(
            f"color:{COLORS['primary_dark']}; font-size:13pt; font-weight:700;")
        vl.addWidget(header)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{COLORS['border']};")
        vl.addWidget(sep)

        # Info déclaration originale
        try:
            from constants import MOIS_NOMS
            mois_nom = MOIS_NOMS.get(self.declaration.mois, str(self.declaration.mois))
        except ImportError:
            mois_nom = str(self.declaration.mois)
        soc = self.declaration.societe.raison_sociale if self.declaration.societe else "—"

        info = QLabel(
            f"Déclaration originale : <b>{soc}</b><br>"
            f"Période : <b>{mois_nom} {self.declaration.annee}</b><br>"
            f"Montant payé : <b>{self.declaration.montant_paye or 0:.3f} D</b>"
        )
        info.setStyleSheet(
            f"background:{COLORS['info_light']}; color:{COLORS['info']};"
            "border-radius:6px; padding:12px;")
        info.setTextFormat(Qt.TextFormat.RichText)
        vl.addWidget(info)

        # Motif
        fl = QFormLayout(); fl.setSpacing(10)
        self._motif = QTextEdit()
        self._motif.setPlaceholderText(
            "Décrivez le motif de la rectification (erreur sur montant, "
            "oubli de facture, correction de taux…)")
        self._motif.setFixedHeight(90)
        fl.addRow("Motif * :", self._motif)
        vl.addLayout(fl)

        # Avertissement
        warn = QLabel(
            "⚠️  Une copie complète de la déclaration sera créée.\n"
            "Vous pourrez ensuite modifier les données et la soumettre."
        )
        warn.setWordWrap(True)
        warn.setStyleSheet(
            f"background:{COLORS['warning_light']}; color:{COLORS['warning']};"
            "border-radius:6px; padding:10px; font-weight:500;")
        vl.addWidget(warn)

        # Boutons
        bar = QHBoxLayout()
        btn_ok = QPushButton("📝  Créer la rectificative")
        btn_ok.setStyleSheet(
            f"background:{COLORS['accent']};color:white;border-radius:6px;"
            "padding:8px 20px;font-weight:600;")
        btn_ok.clicked.connect(self._create)

        btn_cancel = QPushButton("Annuler")
        btn_cancel.setStyleSheet(
            f"background:{COLORS['error']};color:white;border-radius:6px;"
            "padding:8px 16px;")
        btn_cancel.clicked.connect(self.reject)

        bar.addStretch()
        bar.addWidget(btn_ok)
        bar.addWidget(btn_cancel)
        vl.addLayout(bar)

    @Slot()
    def _create(self):
        motif = self._motif.toPlainText().strip()
        if not motif:
            styled_warning(self, "Attention", "Veuillez saisir le motif de la rectification.")
            self._motif.setFocus()
            return
        try:
            from models import DeclarationMensuelle
            with self._db_session() as session:
                decl = session.get(DeclarationMensuelle, self.declaration.id)
                if not decl:
                    raise ValueError("Déclaration originale introuvable.")
                if not decl.peut_etre_rectifiee:
                    styled_warning(
                        self, "Rectificative impossible",
                        "La création d'une déclaration rectificative n'est possible que lorsque "
                        "la déclaration est validée et payée.",
                    )
                    return
                # Charger toutes les relations
                for rel in [decl.rectificatives, decl.retenue_source,
                             decl.tfp, decl.foprolos, decl.tva,
                             decl.droit_consommation, decl.autres_taxes_ca,
                             decl.factures_achat, decl.factures_vente]:
                    _ = rel
                for r in decl.retenue_source:
                    _ = r.details
                rectif = decl.creer_rectificative(session, motif)
                session.flush()
                self.created_id = rectif.id
            self.accept()
        except Exception as e:
            logger.error(f"RectificativeDialog._create: {e}")
            styled_critical(self, "Erreur", str(e))
