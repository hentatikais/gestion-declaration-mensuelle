# -*- coding: utf-8 -*-
# pyright: reportMissingTypeStubs=false, reportOperatorIssue=false, reportAssignmentType=false, reportAttributeAccessIssue=false
# tabs_qt/export_reports_qt.py
"""
Export et rapports — PySide6
  - Export CSV comptable (ventes + achats)
  - Rapport annuel Excel
  - Génération PDF déclaration (via pdf_generator legacy)
  - Import Classeur1 ventes
"""
from __future__ import annotations
from msgbox_qt import styled_critical, styled_warning, styled_info
from contextlib import contextmanager
import logging
import os
from datetime import datetime
from typing import Optional, Callable

from PySide6.QtWidgets import (
    QDialog,
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QPushButton, QFileDialog,
    QFrame, QSpinBox
)
from PySide6.QtCore import Qt, Slot

from theme_qt import COLORS, MaterialCard, add_shadow

logger = logging.getLogger(__name__)


class ExportReportsWidget(QWidget):
    """
    Panneau d'export et de rapports.
    Peut être intégré comme dialog ou comme onglet.
    """

    def __init__(self, db_manager, current_declaration_callback: Callable,
                 parent: Optional[QWidget] = None,
                 refresh_callback: Optional[Callable] = None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.get_current_declaration = current_declaration_callback
        self._refresh_callback = refresh_callback
        self._build_ui()

    @contextmanager
    def _db_session(self):
        """Context manager DB : commit auto, rollback si exception.
        Usage: with self._db_session() as session: ...
        """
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

    @staticmethod
    def _safe_societe_name(decl) -> str:
        """Nom de société nettoyé (sans caractères interdits dans un nom de
        fichier), tronqué, pour préfixer les fichiers exportés."""
        nom = "societe"
        try:
            if decl and hasattr(decl, 'societe') and decl.societe:
                nom = decl.societe.raison_sociale or "societe"
        except Exception:
            nom = "societe"
        nom = "".join(c if c.isalnum() or c in " -_" else "" for c in nom)
        return nom.strip().replace(" ", "_")[:30] or "societe"


    def _build_ui(self):
        vl = QVBoxLayout(self)
        vl.setContentsMargins(20, 16, 20, 16)
        vl.setSpacing(16)

        title = QLabel("Export & Rapports")
        title.setStyleSheet(
            f"color:{COLORS['primary']}; font-size:14pt; font-weight:700;")
        vl.addWidget(title)

        grid = QGridLayout()
        grid.setSpacing(14)

        # ── CSV Comptable ─────────────────────────────────────────────────
        csv_card = self._make_card(
            "📤  Export CSV Comptable",
            "Exporte les factures vente et achat au format CSV comptable\n"
            "(Type;N°Facture;Date;Libellé;Compte;CodTiers;Débit;Crédit)",
            COLORS['primary'],
            "Exporter CSV",
            self._export_csv
        )
        grid.addWidget(csv_card, 0, 0)

        # ── Rapport annuel Excel ──────────────────────────────────────────
        annual_card = self._make_card(
            "📊  Rapport annuel Excel",
            "Génère un classeur Excel avec toutes les déclarations\n"
            "de la société pour une année complète.",
            COLORS['success'],
            "Générer rapport",
            self._export_annual
        )
        grid.addWidget(annual_card, 0, 1)

        # ── PDF Déclaration ───────────────────────────────────────────────
        pdf_card = self._make_card(
            "🖨  Imprimer déclaration (PDF)",
            "Génère le PDF officiel de la déclaration mensuelle\n"
            "prêt à être soumis à l'administration fiscale.",
            COLORS['error'],
            "Générer PDF",
            self._print_declaration
        )
        grid.addWidget(pdf_card, 1, 0)

        # ── Import Classeur1 ──────────────────────────────────────────────
        import_card = self._make_card(
            "📥  Importer Classeur1 (ventes)",
            "Importe les factures de vente depuis le fichier\n"
            "Classeur1.xlsx (format standard).",
            COLORS['accent'],
            "Importer",
            self._import_classeur1
        )
        grid.addWidget(import_card, 1, 1)

        vl.addLayout(grid)
        vl.addStretch()

    def _make_card(self, title, desc, color, btn_label, slot) -> QWidget:
        card = MaterialCard(elevation=2)
        add_shadow(card, radius=10, color="#00000015", offset_y=2)

        title_lbl = QLabel(title)
        title_lbl.setStyleSheet(
            f"color:{color}; font-size:11pt; font-weight:700; background:transparent;")
        card.layout().addWidget(title_lbl)

        desc_lbl = QLabel(desc)
        desc_lbl.setWordWrap(True)
        desc_lbl.setStyleSheet(
            f"color:{COLORS['text_secondary']}; font-size:9pt; background:transparent;")
        card.layout().addWidget(desc_lbl)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{COLORS['divider']};")
        card.layout().addWidget(sep)

        btn = QPushButton(btn_label)
        btn.setStyleSheet(f"""
            QPushButton {{
                background:{color}; color:white; border:none;
                border-radius:6px; padding:7px 18px;
                font-weight:600; font-size:10pt;
            }}
            QPushButton:hover {{ background:{color}DD; }}
        """)
        btn.clicked.connect(slot)
        card.layout().addWidget(btn, alignment=Qt.AlignmentFlag.AlignLeft)

        return card

    # ── Export CSV comptable ──────────────────────────────────────────────────
    @Slot()
    def _export_csv(self):
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return

        default = f"export_comptable_{self._safe_societe_name(decl)}_{decl.annee}_{decl.mois:02d}.csv"
        path, _ = QFileDialog.getSaveFileName(
            self, "Exporter CSV comptable", default,
            "CSV (*.csv);;Tous (*.*)")
        if not path:
            return

        try:
            from models import FactureVente, FactureAchat
            with self._db_session() as session:
                ventes = session.query(FactureVente).filter_by(
                    declaration_id=decl.id).order_by(FactureVente.ordre).all()
                achats = session.query(FactureAchat).filter_by(
                    declaration_id=decl.id).order_by(FactureAchat.ordre).all()

                lignes = []

                def fmt(v):
                    """Formate une valeur numérique pour l'affichage."""
                    try: return f"{float(v or 0):.3f}"
                    except (TypeError, ValueError): return "0.000"

                def fmt_date(dt):
                    """Formate une date pour l'affichage."""
                    try:
                        return dt.strftime("%d/%m/%Y") if dt else ""
                    except (AttributeError, TypeError, ValueError): return ""

                def add(type_, num, date, lib, compte, cod, debit, credit):
                    """Ajoute un élément à la collection."""
                    lignes.append(
                        f"{type_};{num};{date};{lib};{compte};{cod};"
                        f"{fmt(debit)};{fmt(credit)}")

                # Ventes
                for fv in ventes:
                    num = fv.facture_numero or ""
                    dt  = fmt_date(fv.date_facture)
                    is_av = (getattr(fv, 'type_facture', 'Normal') == 'Avoir')
                    lib = f"{'Avoir' if is_av else 'Facture'} {(fv.client or 'Client').strip()} N° {num}"
                    ht  = abs(float(fv.total_ht  or 0))
                    ttc = abs(float(fv.total_ttc or 0))
                    tva19 = abs(float(fv.tva_19 or 0))
                    tva13 = abs(float(fv.tva_13 or 0))
                    tva7  = abs(float(fv.tva_7  or 0))
                    tva7_5 = abs(float(getattr(fv, 'tva_7_5', 0) or 0))
                    tva15  = abs(float(getattr(fv, 'tva_15', 0) or 0))
                    tva22_5 = abs(float(getattr(fv, 'tva_22_5', 0) or 0))
                    fodec = abs(float(fv.fodec  or 0))
                    timbre = abs(float(fv.timbre or 0))

                    if not is_av:
                        if ht  > 0: add("VTE", num, dt, lib, "701103",  "",     0,    ht)
                        if tva19 > 0: add("VTE", num, dt, lib, "4367119", "", 0, tva19)
                        if tva13 > 0: add("VTE", num, dt, lib, "4367113", "", 0, tva13)
                        if tva7  > 0: add("VTE", num, dt, lib, "4367107", "", 0, tva7)
                        if tva7_5 > 0: add("VTE", num, dt, lib, "4367175", "", 0, tva7_5)
                        if tva15  > 0: add("VTE", num, dt, lib, "4367115", "", 0, tva15)
                        if tva22_5 > 0: add("VTE", num, dt, lib, "4367122", "", 0, tva22_5)
                        if fodec  > 0: add("VTE", num, dt, lib, "436781",  "", 0, fodec)
                        if timbre > 0: add("VTE", num, dt, lib, "436782",  "", 0, timbre)
                        ttc_bal = round(ht + tva19 + tva13 + tva7 + tva7_5 + tva15 + tva22_5 + fodec + timbre, 3)
                        cod_cli = "0007"
                        if getattr(fv, "client_tiers_id", None):
                            from models import Tiers as _TiersCsv
                            t_c = session.get(_TiersCsv, int(fv.client_tiers_id))
                            if t_c and getattr(t_c, "compte_tiers", None):
                                cod_cli = str(t_c.compte_tiers).strip() or "0007"
                        if ttc_bal > 0: add("VTE", num, dt, lib, "411100", cod_cli, ttc_bal, 0)
                    else:
                        if ht  > 0: add("VTE", num, dt, lib, "701103",  "",     ht,   0)
                        if tva19 > 0: add("VTE", num, dt, lib, "4367119", "", tva19, 0)
                        if tva13 > 0: add("VTE", num, dt, lib, "4367113", "", tva13, 0)
                        if tva7  > 0: add("VTE", num, dt, lib, "4367107", "", tva7,  0)
                        if tva7_5 > 0: add("VTE", num, dt, lib, "4367175", "", tva7_5, 0)
                        if tva15  > 0: add("VTE", num, dt, lib, "4367115", "", tva15,  0)
                        if tva22_5 > 0: add("VTE", num, dt, lib, "4367122", "", tva22_5, 0)
                        if fodec  > 0: add("VTE", num, dt, lib, "436781",  "", fodec,  0)
                        if timbre > 0: add("VTE", num, dt, lib, "436782",  "", timbre, 0)
                        ttc_bal = round(ht + tva19 + tva13 + tva7 + tva7_5 + tva15 + tva22_5 + fodec + timbre, 3)
                        cod_cli = "0007"
                        if getattr(fv, "client_tiers_id", None):
                            from models import Tiers as _TiersCsv
                            t_c = session.get(_TiersCsv, int(fv.client_tiers_id))
                            if t_c and getattr(t_c, "compte_tiers", None):
                                cod_cli = str(t_c.compte_tiers).strip() or "0007"
                        if ttc_bal > 0: add("VTE", num, dt, lib, "411100", cod_cli, 0, ttc_bal)

                # Achats
                for fa in achats:
                    num = fa.facture_numero or ""
                    dt  = fmt_date(fa.date_facture)
                    is_av = (getattr(fa, 'type_facture', 'Normal') == 'Avoir')
                    lib = f"{'Avoir' if is_av else 'Facture'} {(fa.fournisseur or 'Fournisseur').strip()} N° {num}"
                    ht  = abs(float(fa.total_ht  or 0))
                    ttc = abs(float(fa.total_ttc or 0))
                    tva19 = abs(float(fa.tva_19 or 0))
                    tva13 = abs(float(fa.tva_13 or 0))
                    tva7  = abs(float(fa.tva_7  or 0))
                    timbre = abs(float(fa.timbre or 0))

                    tva_non_ded = 0.0
                    if getattr(fa, 'tva_19_non_ded', False):
                        tva_non_ded += tva19
                        tva19 = 0.0
                    if getattr(fa, 'tva_13_non_ded', False):
                        tva_non_ded += tva13
                        tva13 = 0.0
                    if getattr(fa, 'tva_7_non_ded', False):
                        tva_non_ded += tva7
                        tva7 = 0.0

                    charge = ht + tva_non_ded
                    ttc_bal = round(charge + tva19 + tva13 + tva7 + timbre, 3)
                    from utils_math import is_achat_immobilisation, is_achat_frais_generaux
                    ta_csv = getattr(fa, "type_achat", None)
                    cpt_ach = (
                        "220000" if is_achat_immobilisation(ta_csv)
                        else ("610000" if is_achat_frais_generaux(ta_csv) else "601100")
                    )
                    cod_frn = "0001"
                    if getattr(fa, "fournisseur_tiers_id", None):
                        from models import Tiers as _TiersCsvA
                        t_f = session.get(_TiersCsvA, int(fa.fournisseur_tiers_id))
                        if t_f and getattr(t_f, "compte_tiers", None):
                            cod_frn = str(t_f.compte_tiers).strip() or "0001"

                    if not is_av:
                        if charge > 0: add("ACH", num, dt, lib, cpt_ach,  "",     charge,  0)
                        if tva19 > 0: add("ACH", num, dt, lib, "4366619", "", tva19, 0)
                        if tva13 > 0: add("ACH", num, dt, lib, "4366613", "", tva13, 0)
                        if tva7  > 0: add("ACH", num, dt, lib, "4366607", "", tva7,  0)
                        if timbre > 0: add("ACH", num, dt, lib, "665400",  "", timbre, 0)
                        if ttc_bal > 0: add("ACH", num, dt, lib, "401100", cod_frn, 0, ttc_bal)
                    else:
                        if charge > 0: add("ACH", num, dt, lib, cpt_ach,  "",     0,   charge)
                        if tva19 > 0: add("ACH", num, dt, lib, "4366619", "", 0,   tva19)
                        if tva13 > 0: add("ACH", num, dt, lib, "4366613", "", 0,   tva13)
                        if tva7  > 0: add("ACH", num, dt, lib, "4366607", "", 0,   tva7)
                        if timbre > 0: add("ACH", num, dt, lib, "665400",  "", 0,   timbre)
                        if ttc_bal > 0: add("ACH", num, dt, lib, "401100", cod_frn, ttc_bal, 0)

                if not lignes:
                    styled_warning(self, "Attention", "Aucune facture à exporter.")
                    return

                with open(path, "w", encoding="utf-8-sig", newline="") as f:
                    f.write("\r\n".join(lignes) + "\r\n")

                nv = len(ventes); na = len(achats)
                tv = sum((-1 if getattr(f, 'type_facture', 'Normal') == 'Avoir' else 1) * abs(float(f.total_ttc or 0)) for f in ventes)
                ta = sum((-1 if getattr(f, 'type_facture', 'Normal') == 'Avoir' else 1) * abs(float(f.total_ttc or 0)) for f in achats)
                styled_info(self, "Export réussi ✅", f"Fichier : {os.path.basename(path)}\n"
                    f"  Ventes : {nv}  →  {tv:,.3f} D TTC\n"
                    f"  Achats : {na}  →  {ta:,.3f} D TTC\n"
                    f"  Lignes : {len(lignes)}")

        except Exception as e:
            logger.error(f"_export_csv: {e}")
            styled_critical(self, "Erreur", str(e))

    # ── Rapport annuel Excel ──────────────────────────────────────────────────
    @Slot()
    def _export_annual(self):
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return

        # Dialog choix année
        dlg = _AnnualReportDialog(self, decl)
        if dlg.exec() != _AnnualReportDialog.DialogCode.Accepted:
            return
        annee = dlg.annee
        soc_nom = self._safe_societe_name(decl)

        default = f"rapport_annuel_{annee}_{soc_nom}.xlsx"
        path, _ = QFileDialog.getSaveFileName(
            self, "Enregistrer rapport annuel", default,
            "Excel (*.xlsx)")
        if not path:
            return

        try:
            import pandas as pd
            from models import DeclarationMensuelle
            from sqlalchemy.orm import joinedload, selectinload

            try:
                from constants import MOIS_NOMS
            except ImportError:
                MOIS_NOMS = {}

            with self._db_session() as session:
                from utils_fiscal import active_declarations_for_year
                active_ids = list(active_declarations_for_year(session, int(decl.societe_id), int(annee)).keys())
                decls = (session.query(DeclarationMensuelle)
                         .options(joinedload(DeclarationMensuelle.tva),
                                  joinedload(DeclarationMensuelle.tfp),
                                  joinedload(DeclarationMensuelle.foprolos),
                                  selectinload(DeclarationMensuelle.retenue_source))
                         .filter(DeclarationMensuelle.id.in_(active_ids))
                         .order_by(DeclarationMensuelle.mois).all()) if active_ids else []

                rows = []
                for d in decls:
                    statut = getattr(d.statut, 'value', str(d.statut)) if d.statut else "—"
                    _tfp_v = (
                        d.tfp.reste_a_payer
                        if (d.tfp and d.tfp.reste_a_payer is not None)
                        else (d.tfp.taxe_due if d.tfp else 0)
                    )
                    rows.append({
                        "Mois":          MOIS_NOMS.get(d.mois, str(d.mois)),
                        "Retenues":      round(sum(r.montant or 0 for r in d.retenue_source), 3),
                        "TFP":           round(_tfp_v or 0, 3),
                        "FOPROLOS":      round(d.foprolos.contribution_due or 0, 3) if d.foprolos else 0,
                        "TVA à payer":   round(d.tva.tva_a_payer or 0, 3) if d.tva else 0,
                        "Total déclaré": round(d.montant_total or 0, 3),
                        "Montant payé":  round(d.montant_paye or 0, 3),
                        "Statut":        statut,
                    })

            if not rows:
                styled_warning(self, "Aucune donnée", f"Aucune déclaration enregistrée pour l'année {annee}.")
                return

            df = pd.DataFrame(rows)
            with pd.ExcelWriter(path, engine="openpyxl") as writer:
                df.to_excel(writer, index=False,
                            sheet_name=f"Rapport {annee}", startrow=3)
                ws = writer.sheets[f"Rapport {annee}"]
                from openpyxl.styles import Font, Alignment  # type: ignore
                from openpyxl.utils import get_column_letter  # type: ignore
                ws["A1"] = f"RAPPORT ANNUEL {annee} — {soc_nom}"
                ws["A1"].font = Font(bold=True, size=14)
                ws.merge_cells(f"A1:{get_column_letter(len(df.columns))}1")
                ws["A1"].alignment = Alignment(horizontal="center")
                ws["A2"] = f"Généré le {datetime.now().strftime('%d/%m/%Y %H:%M')}"
                ws["A2"].font = Font(italic=True, size=10)
                ws.merge_cells(f"A2:{get_column_letter(len(df.columns))}2")
                ws["A2"].alignment = Alignment(horizontal="center")

            styled_info(self, "Succès", f"Rapport annuel {annee} exporté :\n{path}")

        except Exception as e:
            logger.error(f"_export_annual: {e}")
            styled_critical(self, "Erreur", str(e))

    # ── PDF Déclaration ───────────────────────────────────────────────────────
    @Slot()
    def _print_declaration(self):
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return

        soc_nom = self._safe_societe_name(decl)
        default = f"declaration_{soc_nom}_{decl.mois:02d}_{decl.annee}.pdf"
        path, _ = QFileDialog.getSaveFileName(
            self, "Enregistrer PDF", default, "PDF (*.pdf)")
        if not path:
            return

        try:
            # Tenter d'utiliser le générateur PDF legacy
            from pdf_generator import PDFGenerator
            with self._db_session() as session:
                from models import DeclarationMensuelle
                from sqlalchemy.orm import joinedload, selectinload
                fresh = (session.query(DeclarationMensuelle)
                         .options(
                             joinedload(DeclarationMensuelle.societe),
                             joinedload(DeclarationMensuelle.tfp),
                             joinedload(DeclarationMensuelle.foprolos),
                             joinedload(DeclarationMensuelle.tva),
                             joinedload(DeclarationMensuelle.taxes_municipales),
                             selectinload(DeclarationMensuelle.retenue_source),
                             selectinload(DeclarationMensuelle.autres_taxes_ca),
                             selectinload(DeclarationMensuelle.factures_vente),
                             selectinload(DeclarationMensuelle.factures_achat),
                         ).filter_by(id=decl.id).first())
                gen = PDFGenerator(self.db_manager)
                gen.generate_declaration_pdf(fresh, path)

            styled_info(self, "PDF généré ✅", f"Déclaration exportée :\n{path}")

            # Ouvrir le PDF
            import subprocess, sys
            if sys.platform == "win32":
                os.startfile(path)
            elif sys.platform == "darwin":
                subprocess.run(["open", path])
            else:
                subprocess.run(["xdg-open", path])

        except ImportError:
            styled_info(self, "Information", "Le générateur PDF legacy n'est pas disponible.\n"
                "Assurez-vous que pdf_generator.py est dans le projet.")
        except Exception as e:
            logger.error(f"_print_declaration: {e}")
            styled_critical(self, "Erreur", str(e))

    # ── Import Classeur1 ──────────────────────────────────────────────────────
    @Slot()
    def _import_classeur1(self):
        from compat_bridge import require_write
        if not require_write(self):
            return
        decl = self.get_current_declaration()
        if not decl:
            styled_warning(self, "Attention", "Veuillez charger une déclaration.")
            return
        from models import StatutDeclaration
        st = getattr(decl, "statut", None)
        if st in (StatutDeclaration.VALIDEE, StatutDeclaration.PAYEE, StatutDeclaration.ANNULEE):
            styled_warning(
                self, "Déclaration verrouillée",
                f"Impossible d'importer dans une déclaration {st.value}."
            )
            return

        path, _ = QFileDialog.getOpenFileName(
            self, "Ouvrir Classeur1.xlsx", "",
            "Excel (*.xlsx *.xls);;Tous (*.*)")
        if not path:
            return

        try:
            # Déléguer au module legacy si disponible
            from import_excel import ExcelImporter
            importer = ExcelImporter(self.db_manager)
            result   = importer.import_classeur1_ventes(path, decl.id)
            nb: int = int(result.get('nb_imported', 0) or 0)
            errs: int = int(result.get('nb_errors', 0) or 0)
            styled_info(self, "Import réussi ✅", f"Factures importées : {nb}\n"
                f"Erreurs : {errs}")
            # ── Rafraîchir l'onglet Factures ──────────────────────────────
            if nb > 0 and self._refresh_callback:
                self._refresh_callback()
        except ImportError:
            # Fallback : import pandas simple
            self._import_classeur1_pandas(path, decl)
        except Exception as e:
            logger.error(f"_import_classeur1: {e}")
            styled_critical(self, "Erreur", str(e))

    def _import_classeur1_pandas(self, path: str, decl):
        try:
            import pandas as pd
            df = pd.read_excel(path, sheet_name=0)
            styled_info(self, "Aperçu",
                f"Fichier chargé : {len(df)} lignes, {len(df.columns)} colonnes.\n"
                "Import automatique non disponible sans import_excel.py.\n"
                "Utilisez le module d'import Excel du projet legacy.")
        except Exception as e:
            styled_critical(self, "Erreur lecture", str(e))


# ── Dialog choix année ────────────────────────────────────────────────────────

class _AnnualReportDialog(QDialog):
    def __init__(self, parent, decl):
        super().__init__(parent)
        self.setWindowTitle("Rapport annuel")
        self.setModal(True)
        self.setMinimumWidth(300)
        self.annee = decl.annee if decl else datetime.now().year
        vl = QVBoxLayout(self)
        fl = QHBoxLayout()
        fl.addWidget(QLabel("Année :"))
        self._spin = QSpinBox()
        self._spin.setMinimum(2020)
        self._spin.setMaximum(datetime.now().year + 1)
        self._spin.setValue(self.annee)
        fl.addWidget(self._spin)
        vl.addLayout(fl)
        bar = QHBoxLayout()
        ok = QPushButton("Générer")
        ok.setStyleSheet(f"background:{COLORS['primary']};color:white;"
                         "border-radius:6px;padding:6px 16px;")
        ok.clicked.connect(self._ok)
        ca = QPushButton("Annuler"); ca.clicked.connect(self.reject)
        bar.addStretch(); bar.addWidget(ok); bar.addWidget(ca)
        vl.addLayout(bar)

    def _ok(self):
        self.annee = self._spin.value()
        self.accept()
