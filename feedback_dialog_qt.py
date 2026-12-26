# -*- coding: utf-8 -*-
"""
feedback_dialog_qt.py
=====================
Dialogue intégré « 💡 Envoyer une remarque / proposition » permettant aux
utilisateurs d'envoyer des suggestions de développement, remarques ou rapports
d'anomalie par email :

- Mode 1 (envoi direct vers votre boîte mail, sans client mail requis) :
  via **Web3Forms** (clé publique `access_key`) ou **Formspree** (URL endpoint)
  en POST HTTPS dans un `QThread` (bibliothèque standard `urllib.request`).
- Mode 2 (repli automatique `mailto:` + copie presse-papiers) :
  ouvre le client mail par défaut pré-rempli si aucun service HTTPS n'est
  configuré ou en cas d'absence de connexion Internet.
- Chaque soumission est également archivée localement dans
  `APP_DIR / "feedback_history.jsonl"`.
"""
from __future__ import annotations

import json
import logging
import platform
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from theme_qt import COLORS

import config_manager
from constants import (
    APP_NAME,
    APP_VERSION,
    FEEDBACK_ACCESS_KEY,
    FEEDBACK_EMAIL,
    FEEDBACK_ENDPOINT,
)
from msgbox_qt import styled_info, styled_warning

logger = logging.getLogger(__name__)

CATEGORIES: list[tuple[str, str]] = [
    ("suggestion", "💡 Proposition d'amélioration / nouvelle fonctionnalité"),
    ("bug", "🐛 Signaler un bug / anomalie"),
    ("remarque", "💬 Remarque générale / ergonomie"),
    ("question", "❓ Question d'utilisation"),
]

MODULES_LIST: list[str] = [
    "Général / Tableau de bord",
    "Sociétés & Paramétrage",
    "Factures Achats / Ventes & Tiers",
    "Règlements & Impression Chèques / Traites / Virements",
    "TVA & Autres taxes",
    "Retenues à la source & TEJ",
    "Paie, CNSS & TFP / FOPROLOS",
    "Taxes municipales (TCL)",
    "Récapitulatif & Export PDF",
    "Mises à jour & Installation",
]


def get_feedback_config() -> dict[str, str]:
    """Fusionne les constantes compilées et les réglages persistants de `config.json`."""
    cfg = config_manager.get_app_config()
    fb = cfg.get("feedback") if isinstance(cfg, dict) else None
    if not isinstance(fb, dict):
        fb = {}
    return {
        "email": str(fb.get("email") or FEEDBACK_EMAIL or "").strip(),
        "endpoint": str(fb.get("endpoint") or FEEDBACK_ENDPOINT or "").strip(),
        "access_key": str(fb.get("access_key") or FEEDBACK_ACCESS_KEY or "").strip(),
    }


def save_feedback_config(email: str, endpoint: str, access_key: str) -> None:
    cfg = config_manager.get_app_config()
    if not isinstance(cfg, dict):
        cfg = {}
    cfg["feedback"] = {
        "email": email.strip(),
        "endpoint": endpoint.strip(),
        "access_key": access_key.strip(),
    }
    config_manager.save_app_config(cfg)


def _read_recent_log_tail(max_lines: int = 35) -> str:
    """Lit les dernières lignes du journal applicatif pour aider au diagnostic."""
    candidates = [
        config_manager.APP_DIR / "logs" / "app.log",
        Path("logs") / "app.log",
    ]
    for p in candidates:
        if p.is_file():
            try:
                lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
                return "\n".join(lines[-max_lines:])
            except Exception:
                continue
    return ""


def _append_local_archive(record: dict[str, Any]) -> None:
    try:
        arch = config_manager.APP_DIR / "feedback_history.jsonl"
        arch.parent.mkdir(parents=True, exist_ok=True)
        with arch.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as e:
        logger.debug(f"Archive feedback locale ignorée : {e}")


class _FeedbackSendThread(QThread):
    """Envoie la remarque par POST HTTPS (Web3Forms ou Formspree) sans bloquer l'UI."""

    finished_send = Signal(bool, str)

    def __init__(
        self,
        endpoint: str,
        payload: dict[str, Any],
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._endpoint = endpoint
        self._payload = payload

    def run(self) -> None:
        try:
            data = json.dumps(self._payload, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(
                self._endpoint,
                data=data,
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "User-Agent": f"{APP_NAME}/{APP_VERSION}",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                status = getattr(resp, "status", 200)
                body = resp.read().decode("utf-8", errors="replace")
                if 200 <= status < 300:
                    self.finished_send.emit(True, "Votre message a bien été envoyé par email. Merci !")
                else:
                    self.finished_send.emit(False, f"Réponse HTTP {status} : {body[:200]}")
        except urllib.error.HTTPError as he:
            detail = ""
            try:
                detail = he.read().decode("utf-8", errors="replace")[:200]
            except Exception:
                pass
            self.finished_send.emit(False, f"Erreur serveur ({he.code}) : {detail or he.reason}")
        except Exception as e:
            self.finished_send.emit(False, f"Impossible de joindre le serveur d'envoi : {e}")


class _FeedbackSettingsDialog(QDialog):
    """Configuration rapide de l'adresse de réception et du relais mail (Web3Forms / Formspree)."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("⚙️ Configuration réception des remarques par mail")
        self.setMinimumWidth(520)

        cur = get_feedback_config()
        root = QVBoxLayout(self)
        root.setSpacing(10)

        intro = QLabel(
            "Configurez votre <b>adresse email de réception</b>. Pour un envoi direct en un clic "
            "(sans que l'utilisateur ait besoin d'un logiciel de messagerie), renseignez une clé "
            "gratuite <b>Web3Forms</b> (<i>web3forms.com</i>) ou une URL <b>Formspree</b> "
            "(<i>https://formspree.io/f/…</i>)."
        )
        intro.setWordWrap(True)
        intro.setStyleSheet(f"color:{COLORS['text_secondary']}; font-size:9pt;")
        root.addWidget(intro)

        form = QFormLayout()
        form.setSpacing(8)
        self.edit_email = QLineEdit(cur["email"])
        self.edit_email.setPlaceholderText("ex : contact@votre-domaine.tn")
        self.edit_access_key = QLineEdit(cur["access_key"])
        self.edit_access_key.setPlaceholderText("Clé publique Web3Forms (optionnel, recommandé)")
        self.edit_endpoint = QLineEdit(cur["endpoint"])
        self.edit_endpoint.setPlaceholderText("URL Formspree ou webhook HTTPS (optionnel)")
        form.addRow("Email de réception :", self.edit_email)
        form.addRow("Clé Web3Forms :", self.edit_access_key)
        form.addRow("URL Endpoint HTTPS :", self.edit_endpoint)
        root.addLayout(form)

        row_b = QHBoxLayout()
        row_b.addStretch()
        btn_ok = QPushButton("💾 Enregistrer")
        btn_ok.setStyleSheet(
            "background:#198754;color:white;border:none;border-radius:6px;padding:7px 18px;font-weight:600;"
        )
        btn_ok.clicked.connect(self._save)
        btn_ca = QPushButton("Annuler")
        btn_ca.setStyleSheet(
            "background:#64748B;color:white;border:none;border-radius:6px;padding:7px 16px;font-weight:600;"
        )
        btn_ca.clicked.connect(self.reject)
        row_b.addWidget(btn_ok)
        row_b.addWidget(btn_ca)
        root.addLayout(row_b)

    def _save(self) -> None:
        save_feedback_config(
            self.edit_email.text(),
            self.edit_endpoint.text(),
            self.edit_access_key.text(),
        )
        self.accept()


class FeedbackDialogQt(QDialog):
    """Dialogue intégré « 💡 Envoyer une remarque / proposition » avec réception par mail."""

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        current_module: str = "",
        current_user: Any = None,
    ):
        super().__init__(parent)
        self._current_user = current_user
        self._send_thread: Optional[_FeedbackSendThread] = None

        self.setWindowTitle("💡 Envoyer une remarque / proposition")
        self.setMinimumSize(580, 520)

        self._build_ui(current_module)
        self._refresh_mode_banner()

    def _build_ui(self, current_module: str) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        hdr = QLabel(
            f"<b>💡 Votre avis fait évoluer {APP_NAME} (v{APP_VERSION})</b><br>"
            f"<span style='color:{COLORS['text_secondary']};font-size:9pt;'>"
            "Proposez une amélioration, signalez une anomalie ou partagez une remarque : "
            "votre message est transmis directement par email à l'équipe de développement.</span>"
        )
        hdr.setWordWrap(True)
        root.addWidget(hdr)

        self._lbl_mode = QLabel("")
        self._lbl_mode.setWordWrap(True)
        self._lbl_mode.setStyleSheet(
            f"background:{COLORS['info_light']}; color:{COLORS['info']}; border:1px solid {COLORS['border']}; "
            "border-radius:6px; padding:6px 10px; font-size:8.5pt;"
        )
        root.addWidget(self._lbl_mode)

        form_box = QGroupBox("Détails de votre message")
        form = QFormLayout(form_box)
        form.setSpacing(8)

        self.combo_cat = QComboBox()
        for code, lbl in CATEGORIES:
            self.combo_cat.addItem(lbl, code)
        self.combo_cat.currentIndexChanged.connect(self._on_category_changed)

        self.combo_mod = QComboBox()
        self.combo_mod.addItems(MODULES_LIST)
        if current_module:
            cm_low = current_module.lower()
            for i, m_lbl in enumerate(MODULES_LIST):
                if any(w in m_lbl.lower() for w in cm_low.split() if len(w) >= 3):
                    self.combo_mod.setCurrentIndex(i)
                    break

        self.edit_subject = QLineEdit()
        self.edit_subject.setPlaceholderText("Résumé court (ex : Ajout export Excel dans le récapitulatif)")

        self.edit_body = QPlainTextEdit()
        self.edit_body.setPlaceholderText(
            "Décrivez votre proposition ou le problème rencontré (étapes, résultat attendu…)."
        )
        self.edit_body.setMinimumHeight(140)

        default_sender = ""
        if self._current_user is not None:
            uname = getattr(self._current_user, "full_name", None) or getattr(self._current_user, "username", "")
            uemail = getattr(self._current_user, "email", None) or ""
            default_sender = f"{uname} ({uemail})" if (uname and uemail) else (uemail or str(uname or ""))
        self.edit_sender = QLineEdit(default_sender)
        self.edit_sender.setPlaceholderText("Votre nom et/ou email (optionnel, pour vous répondre)")

        self.chk_tech = QCheckBox(
            f"Joindre les informations techniques (v{APP_VERSION}, {platform.system()} {platform.release()})"
        )
        self.chk_tech.setChecked(True)

        self.chk_logs = QCheckBox("Joindre les dernières lignes du journal d'erreurs (utile en cas de bug)")
        self.chk_logs.setChecked(False)

        form.addRow("Type :", self.combo_cat)
        form.addRow("Module :", self.combo_mod)
        form.addRow("Objet * :", self.edit_subject)
        form.addRow("Message * :", self.edit_body)
        form.addRow("Contact :", self.edit_sender)
        form.addRow("", self.chk_tech)
        form.addRow("", self.chk_logs)
        root.addWidget(form_box, stretch=1)

        btn_row = QHBoxLayout()
        self.btn_cfg = QPushButton("⚙️ Réception mail")
        self.btn_cfg.setToolTip("Configurer l'adresse email destinataire ou la clé Web3Forms / Formspree")
        self.btn_cfg.setStyleSheet(
            f"background:{COLORS['surface_alt']};color:{COLORS['text_primary']};border:1px solid {COLORS['border']};border-radius:6px;padding:7px 12px;font-weight:600;"
        )
        self.btn_cfg.clicked.connect(self._open_settings)

        self.btn_copy = QPushButton("📋 Copier")
        self.btn_copy.setToolTip("Copier le message formaté dans le presse-papiers")
        self.btn_copy.setStyleSheet(
            "background:#2563EB;color:white;border:none;border-radius:6px;padding:7px 14px;font-weight:600;"
        )
        self.btn_copy.clicked.connect(self._copy_to_clipboard)

        self.btn_send = QPushButton("📧 Envoyer")
        self.btn_send.setStyleSheet(
            "background:#198754;color:white;border:none;border-radius:6px;padding:7px 20px;font-weight:600;"
        )
        self.btn_send.clicked.connect(self._on_send)

        self.btn_cancel = QPushButton("Fermer")
        self.btn_cancel.setStyleSheet(
            "background:#64748B;color:white;border:none;border-radius:6px;padding:7px 16px;font-weight:600;"
        )
        self.btn_cancel.clicked.connect(self.reject)

        btn_row.addWidget(self.btn_cfg)
        btn_row.addStretch()
        btn_row.addWidget(self.btn_copy)
        btn_row.addWidget(self.btn_send)
        btn_row.addWidget(self.btn_cancel)
        root.addLayout(btn_row)

    def _on_category_changed(self) -> None:
        is_bug = self.combo_cat.currentData() == "bug"
        self.chk_logs.setChecked(is_bug)

    def _refresh_mode_banner(self) -> None:
        cfg = get_feedback_config()
        if cfg["access_key"] or cfg["endpoint"]:
            dest = f" ({cfg['email']})" if cfg["email"] else ""
            self._lbl_mode.setText(f"✅ Envoi direct par email activé{dest} — aucun logiciel de messagerie requis.")
        elif cfg["email"]:
            self._lbl_mode.setText(
                f"📧 Envoi via votre messagerie locale vers <b>{cfg['email']}</b> "
                "(astuce : ajoutez une clé Web3Forms via ⚙️ pour un envoi direct en 1 clic)."
            )
        else:
            self._lbl_mode.setText(
                "⚠️ Aucune adresse email destinataire configurée. Cliquez sur <b>⚙️ Réception mail</b> "
                "pour renseigner votre email (et optionnellement une clé Web3Forms / Formspree)."
            )

    def _open_settings(self) -> None:
        dlg = _FeedbackSettingsDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._refresh_mode_banner()

    def _build_message_parts(self) -> tuple[str, str, dict[str, Any]]:
        cat_code = str(self.combo_cat.currentData() or "suggestion")
        cat_lbl = self.combo_cat.currentText()
        module = self.combo_mod.currentText()
        subj_raw = self.edit_subject.text().strip()
        body_raw = self.edit_body.toPlainText().strip()
        sender = self.edit_sender.text().strip()

        full_subject = f"[{APP_NAME} v{APP_VERSION}] [{cat_code.upper()}] {subj_raw}"
        lines = [
            f"Type : {cat_lbl}",
            f"Module : {module}",
            f"Expéditeur : {sender or '(non renseigné)'}",
            f"Date : {datetime.now().strftime('%d/%m/%Y %H:%M')}",
            "",
            body_raw,
        ]
        if self.chk_tech.isChecked():
            lines += [
                "",
                "--- Informations techniques ---",
                f"Application : {APP_NAME} v{APP_VERSION}",
                f"Système : {platform.system()} {platform.release()} ({platform.machine()})",
                f"Python : {platform.python_version()}",
            ]
        if self.chk_logs.isChecked():
            tail = _read_recent_log_tail(35)
            if tail:
                lines += ["", "--- Extrait journal (app.log) ---", tail]

        full_body = "\n".join(lines)
        record = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "category": cat_code,
            "module": module,
            "subject": subj_raw,
            "sender": sender,
            "message": body_raw,
            "app_version": APP_VERSION,
        }
        return full_subject, full_body, record

    def _validate(self) -> bool:
        if not self.edit_subject.text().strip():
            styled_warning(self, "Objet requis", "Veuillez saisir un court objet / résumé.")
            self.edit_subject.setFocus()
            return False
        if not self.edit_body.toPlainText().strip():
            styled_warning(self, "Message requis", "Veuillez décrire votre remarque ou proposition.")
            self.edit_body.setFocus()
            return False
        return True

    def _copy_to_clipboard(self) -> None:
        if not self._validate():
            return
        subject, body, _ = self._build_message_parts()
        cb = QGuiApplication.clipboard()
        if cb is not None:
            cb.setText(f"Objet : {subject}\n\n{body}")
        styled_info(self, "Copié", "Le message a été copié dans le presse-papiers.")

    def _open_mailto_fallback(self, email_to: str, subject: str, body: str) -> bool:
        # Limiter la longueur du corps dans l'URL mailto (limite Windows ~2000 caractères)
        body_short = body if len(body) <= 1500 else (body[:1450] + "\n\n[… message tronqué — utilisez « Copier » pour le texte complet]")
        params = urllib.parse.urlencode({"subject": subject, "body": body_short}, quote_via=urllib.parse.quote)
        url = QUrl(f"mailto:{email_to}?{params}")
        return QDesktopServices.openUrl(url)

    def _on_send(self) -> None:
        if not self._validate():
            return
        cfg = get_feedback_config()
        subject, body, record = self._build_message_parts()
        _append_local_archive(record)

        # Mode 1 : Envoi HTTPS direct vers votre email (Web3Forms ou Formspree)
        endpoint = cfg["endpoint"]
        access_key = cfg["access_key"]
        if access_key or endpoint:
            target_url = endpoint or "https://api.web3forms.com/submit"
            payload: dict[str, Any] = {
                "subject": subject,
                "message": body,
                "from_name": record["sender"] or f"Utilisateur {APP_NAME}",
                "category": record["category"],
                "module": record["module"],
                "app_version": APP_VERSION,
            }
            if access_key:
                payload["access_key"] = access_key
            if "@" in record["sender"]:
                # Extraire l'adresse email si fournie pour le Reply-To
                for tok in record["sender"].replace("(", " ").replace(")", " ").split():
                    if "@" in tok:
                        payload["email"] = tok.strip("<> ,;")
                        break

            self.btn_send.setEnabled(False)
            self.btn_send.setText("⏳ Envoi en cours…")
            self._send_thread = _FeedbackSendThread(target_url, payload, self)
            self._send_thread.finished_send.connect(
                lambda ok, msg: self._on_http_send_done(ok, msg, cfg["email"], subject, body)
            )
            self._send_thread.start()
            return

        # Mode 2 : Repli mailto:
        if not cfg["email"]:
            styled_warning(
                self,
                "Réception non configurée",
                "Veuillez d'abord renseigner votre adresse email de réception via le bouton « ⚙️ Réception mail ».",
            )
            self._open_settings()
            return

        if self._open_mailto_fallback(cfg["email"], subject, body):
            styled_info(
                self,
                "Messagerie ouverte",
                f"Votre logiciel de messagerie a été ouvert avec le message pré-rempli pour {cfg['email']}.\n"
                "Il ne vous reste plus qu'à cliquer sur Envoyer.",
            )
            self.accept()
        else:
            self._copy_to_clipboard()

    def _on_http_send_done(
        self, ok: bool, msg: str, fallback_email: str, subject: str, body: str
    ) -> None:
        self.btn_send.setEnabled(True)
        self.btn_send.setText("📧 Envoyer")
        if ok:
            styled_info(self, "Message envoyé", msg)
            self.accept()
        else:
            if fallback_email:
                styled_warning(
                    self,
                    "Envoi direct impossible",
                    f"{msg}\n\nOuverture de votre messagerie locale en secours…",
                )
                self._open_mailto_fallback(fallback_email, subject, body)
            else:
                styled_warning(
                    self,
                    "Échec de l'envoi",
                    f"{msg}\n\nVous pouvez utiliser le bouton « 📋 Copier » pour envoyer votre message manuellement.",
                )
