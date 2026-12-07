# -*- coding: utf-8 -*-
"""
Champ date qui peut être VIDE (un QDateEdit affiche toujours une date).

Saisie au clavier « jj/mm/aaaa » (masque __/__/____) ou via le petit
calendrier. Utilisé dans les formulaires d'émission, qui doivent s'ouvrir
sans aucune valeur pré-remplie.
"""

from PySide6.QtCore import QDate, Signal
from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QLineEdit, QToolButton, QMenu, QWidgetAction,
    QCalendarWidget
)

_FORMAT = "dd/MM/yyyy"


class DateOptionnelle(QWidget):
    modifiee = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.edit = QLineEdit()
        self.edit.setInputMask("00/00/0000;_")
        self.edit.setMaximumWidth(110)
        self.edit.setToolTip("Saisir la date au format jj/mm/aaaa")
        self.edit.textChanged.connect(lambda _t: self.modifiee.emit())

        self.btn = QToolButton()
        self.btn.setText("📅")
        self.btn.setToolTip("Choisir dans le calendrier")
        self.btn.clicked.connect(self._ouvrir_calendrier)

        layout.addWidget(self.edit)
        layout.addWidget(self.btn)
        layout.addStretch()

    def est_vide(self):
        return not any(c.isdigit() for c in self.edit.text())

    def date(self):
        """QDate saisie, ou None si le champ est vide ou incomplet/invalide."""
        d = QDate.fromString(self.edit.text(), _FORMAT)
        return d if d.isValid() else None

    def setDate(self, date):
        if date is None or not date.isValid():
            self.vider()
        else:
            self.edit.setText(date.toString(_FORMAT))

    def vider(self):
        self.edit.clear()

    def _ouvrir_calendrier(self):
        menu = QMenu(self)
        calendrier = QCalendarWidget()
        calendrier.setSelectedDate(self.date() or QDate.currentDate())

        def choisir(d):
            self.setDate(d)
            menu.close()

        calendrier.clicked.connect(choisir)
        action = QWidgetAction(menu)
        action.setDefaultWidget(calendrier)
        menu.addAction(action)
        menu.exec(self.btn.mapToGlobal(self.btn.rect().bottomLeft()))
