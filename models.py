#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations

"""
MODELS.PY - VERSION PROPRE SANS RÉTROCOMPATIBILITÉ
- Modèles actuels uniquement
- Relations ORM correctement définies
- Pas de propriétés de compatibilité (dc, tcl)
- Anciens modèles supprimés (DC, TCL)
"""

from sqlalchemy import Column, Integer, String, Float, DateTime, Date, ForeignKey, Boolean, Enum, Table, Text, UniqueConstraint, desc
from sqlalchemy.orm import declarative_base
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from sqlalchemy import types as sa_types
from datetime import datetime
import logging
logger = logging.getLogger(__name__)
import enum
import hashlib
import secrets
from typing import Any

# Hachage bcrypt si disponible, sinon SHA-256 + sel (fallback)
try:
    import bcrypt as _bcrypt
    _USE_BCRYPT = True
except ImportError:
    _bcrypt = None
    _USE_BCRYPT = False

Base = declarative_base()

# ==================== ÉNUMÉRATIONS ====================

class TypeDeclaration(enum.Enum):
    """Types de déclaration fiscale tunisienne"""
    SPONTANEE = 0
    REGULARISATION = 1
    RECTIFICATIVE = 2
    TAXATION_OFFICE = 3
    CESSATION = 4

class IntEnumType(sa_types.TypeDecorator):
    """Stocke un Enum Python comme Integer en DB, conversion automatique."""
    impl = sa_types.Integer
    cache_ok = True

    def __init__(self, enum_class, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.enum_class = enum_class

    def process_bind_param(self, value, dialect):
        """Python → DB : Enum, int ou str → int"""
        if value is None:
            return None
        if isinstance(value, self.enum_class):
            return value.value
        if isinstance(value, str):
            try:
                return self.enum_class[value].value
            except KeyError:
                return 0
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0

    def process_result_value(self, value, dialect):
        """DB → Python : int ou str ancien → Enum"""
        if value is None:
            return None
        if isinstance(value, str):
            try:
                return self.enum_class[value]
            except KeyError:
                return self.enum_class(0)
        try:
            return self.enum_class(int(value))
        except (ValueError, KeyError):
            return self.enum_class(0)

class StatutDeclaration(enum.Enum):
    """États de la déclaration"""
    BROUILLON = "brouillon"
    EN_ATTENTE = "en_attente"
    VALIDEE = "validée"
    PAYEE = "payée"
    ANNULEE = "annulée"

class ModePaiement(enum.Enum):
    """Modes de paiement"""
    ESPECES = "espèces"
    CHEQUE = "chèque"
    VIREMENT = "virement bancaire"
    ENLIGNE = "en ligne (e-banking)"
    AUTRE = "autre"

class TypeTiers(enum.Enum):
    """Types de tiers"""
    SALARIE = "Salarié"
    FOURNISSEUR = "Fournisseur"
    CLIENT = "Client"
    BAILLEUR = "Bailleur"
    AUTRE = "Autre"


class TypeTiersType(sa_types.TypeDecorator):
    """Stocke le nom de l'Enum (FOURNISSEUR, CLIENT, ...) en VARCHAR(50) dans la DB,
    tout en acceptant avec tolérance les chaînes ('Fournisseur', 'FOURNISSEUR', etc.)
    ou membres TypeTiers lors de la lecture et de l'écriture.
    """
    impl = sa_types.String(50)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if isinstance(value, TypeTiers):
            return value.name
        if isinstance(value, str):
            val_clean = value.strip()
            for m in TypeTiers:
                if m.name.upper() == val_clean.upper():
                    return m.name
                if m.value.lower() == val_clean.lower():
                    return m.name
            return val_clean.upper()
        return str(value)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if isinstance(value, TypeTiers):
            return value
        if isinstance(value, str):
            val_clean = value.strip()
            try:
                return TypeTiers[val_clean.upper()]
            except KeyError:
                pass
            for m in TypeTiers:
                if m.value.lower() == val_clean.lower():
                    return m
            return TypeTiers.AUTRE
        return value

# ==================== TABLE D'ASSOCIATION ====================

user_societe = Table(
    'user_societe',
    Base.metadata,
    Column('user_id', Integer, ForeignKey('users.id')),
    Column('societe_id', Integer, ForeignKey('societes.id')),
    Column('role', String(50), default='consultant')
)

tiers_societes = Table(
    'tiers_societes',
    Base.metadata,
    Column('tiers_id', Integer, ForeignKey('tiers.id', ondelete='CASCADE'), primary_key=True),
    Column('societe_id', Integer, ForeignKey('societes.id', ondelete='CASCADE'), primary_key=True),
)

# ==================== MODÈLES UTILISATEURS ====================

class User(Base):
    __tablename__ = 'users'
    
    id = Column(Integer, primary_key=True)
    username = Column(String(50), unique=True, nullable=False)
    email = Column(String(100), unique=True, nullable=False)
    password_hash = Column(String(128), nullable=False)
    salt = Column(String(32), nullable=False)
    
    nom = Column(String(100))
    prenom = Column(String(100))
    telephone = Column(String(20))
    
    is_active = Column(Boolean, default=True)
    is_admin = Column(Boolean, default=False)
    permissions_json = Column(Text, nullable=True)  # 🔐 Droits fins (dossiers, onglets, modules, lecture seule)
    must_change_password = Column(Boolean, default=False)  # 🔒 force le changement au prochain login
    reset_code = Column(String(10))            # 🔒 code de vérification temporaire (mot de passe oublié)
    reset_code_expires = Column(DateTime)       # 🔒 expiration du code (15 min)
    failed_login_attempts = Column(Integer, default=0)  # 🔒 anti brute-force
    locked_until = Column(DateTime)                     # 🔒 verrouillage temporaire du compte
    last_login = Column(DateTime)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, onupdate=func.now())
    created_by = Column(Integer, ForeignKey('users.id'), nullable=True)
    
    created_by_user = relationship("User", remote_side=[id])
    societes = relationship("Societe", secondary=user_societe, back_populates="utilisateurs")
    actions = relationship("ActionLog", back_populates="user")
    
    def set_password(self, password: str) -> None:
        """Hache le mot de passe avec bcrypt (si disponible) ou SHA-256 + sel."""
        u: Any = self
        if _bcrypt is not None:
            hashed = _bcrypt.hashpw(password.encode("utf-8"), _bcrypt.gensalt())
            u.salt          = ""
            u.password_hash = hashed.decode("utf-8")
        else:
            u.salt          = secrets.token_hex(16)
            u.password_hash = hashlib.sha256(
                (password + u.salt).encode("utf-8")
            ).hexdigest()

    def check_password(self, password: str) -> bool:
        """Vérifie le mot de passe (compatible bcrypt et SHA-256)."""
        if not self.password_hash:
            return False
        if _bcrypt is not None and self.password_hash.startswith("$2"):
            try:
                return _bcrypt.checkpw(
                    password.encode("utf-8"),
                    self.password_hash.encode("utf-8")
                )
            except (ValueError, TypeError) as e:
                logger.debug(f"bcrypt check: {e}")
                return False
        # Fallback SHA-256
        expected = hashlib.sha256(
            (password + (self.salt or "")).encode("utf-8")
        ).hexdigest()
        return bool(self.password_hash == expected)
    
    @property
    def full_name(self):
        """Retourne le nom complet (prénom + nom) de l'utilisateur."""
        return f"{self.prenom} {self.nom}".strip() or self.username

class ActionLog(Base):
    __tablename__ = 'action_logs'
    
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'))
    action = Column(String(200), nullable=False)
    details = Column(String(500))
    timestamp = Column(DateTime, default=datetime.now)
    
    user = relationship("User", back_populates="actions")

# ==================== MODÈLES SOCIÉTÉS ====================

class Societe(Base):
    __tablename__ = 'societes'
    
    id = Column(Integer, primary_key=True)
    raison_sociale = Column(String(200), nullable=False)
    identifiant_fiscal = Column(String(50), unique=True, nullable=False)
    identifiant_tva = Column(String(50))
    code_categorie = Column(String(50))
    registre_commerce = Column(String(50))
    affiliation_cnss = Column(String(50), nullable=True)  # N° Affiliation employeur CNSS
    representant_legal = Column(String(200), nullable=True)    # Nom & prénom du représentant légal (gérant, PDG…)
    qualite_representant = Column(String(100), nullable=True)  # Qualité (Gérant, PDG, Directeur Général…)
    telephone = Column(String(20))
    email = Column(String(100))
    adresse = Column(String(500))
    code_postal = Column(String(20))
    ville = Column(String(100), default='Tunis')
    activite = Column(String(200))
    type_activite = Column(String(50))
    nature_dossier = Column(String(10), default='PM')  # 'PM' (Personne Morale) ou 'PP' (Personne Physique)
    teledeclaration = Column(Boolean, default=True)     # True = Télédéclaration (PM échéance 20), False = 28
    # Paramètres Paie & Imposition propres au dossier
    taux_cnss_salarie     = Column(Float, default=9.18, nullable=True)
    taux_cnss_patronale   = Column(Float, default=16.57, nullable=True)
    taux_accident_travail = Column(Float, default=0.0, nullable=True)   # Taux AT secteur (s'ajoute au 16.57%)
    bareme_irpp_json      = Column(Text, nullable=True)   # JSON des tranches IRPP du dossier (None = barème légal LF 2025/2026)
    tcl_repartition_defaut = Column(Text, nullable=True)  # Modèle de défalcation TCL par municipalité (JSON)
    convention_collective  = Column(String(150), nullable=True)  # Convention collective du dossier (1 à 3 grilles : Mensuel / Journalier / Horaire)
    grille_salaire_id      = Column(Integer, nullable=True)  # Grille de salaires par défaut du dossier (trans-dossier, rétro-compatibilité)
    paie_regime_horaire    = Column(String(10), nullable=True)   # '48h' | '40h' | None (défaut global)
    paie_mode_calendrier   = Column(String(20), nullable=True)   # 'ouvrables' | 'ouvres' | 'forfait_26' | 'forfait_22' | 'calendaire' | None
    paie_irpp_cumulatif    = Column(Boolean, nullable=True)      # True | False | None (défaut global)
    pct_acompte_min_production = Column(Float, nullable=False, default=30.0)  # % acompte min avant lancement OF (0 = désactivé)
    exiger_paiement_integral_livraison = Column(Boolean, nullable=False, default=True)  # Bloquer BL si non payé à 100% sauf double accord
    facture_template_json = Column(Text, nullable=True)  # Configuration JSON du modèle de facture PDF (logo, couleur, style, RIB, pied de page)
    modules_actifs_json = Column(Text, nullable=True)  # Liste JSON des packs/modules activés pour ce dossier (None = tous les packs globaux)
    date_creation = Column(DateTime, default=datetime.now)
    is_active = Column(Boolean, default=True)
    
    utilisateurs = relationship("User", secondary=user_societe, back_populates="societes")
    declarations = relationship("DeclarationMensuelle", back_populates="societe", cascade="all, delete-orphan",
                                order_by="[desc(DeclarationMensuelle.annee), desc(DeclarationMensuelle.mois)]")
    factures_achat = relationship("FactureAchat", back_populates="societe")
    factures_vente = relationship("FactureVente", back_populates="societe")
    tiers = relationship("Tiers", back_populates="societe", foreign_keys="Tiers.societe_id")
    contrats_location = relationship("ContratLocation", back_populates="societe", cascade="all, delete-orphan")

# ==================== MODÈLES DÉCLARATIONS ====================

class DeclarationMensuelle(Base):
    __tablename__ = 'declarations_mensuelles'
    __table_args__ = (
        UniqueConstraint('societe_id', 'mois', 'annee', 'type_declaration',
                         'numero_rectification',
                         name='uq_declaration_periode'),
    )
    
    id = Column(Integer, primary_key=True)
    societe_id = Column(Integer, ForeignKey('societes.id'), nullable=False)
    mois = Column(Integer, nullable=False)
    annee = Column(Integer, nullable=False)
    code_acte = Column(Integer, default=0, nullable=True)
    numero_etablissement_secondaire = Column(String(50), default="0", nullable=True)
    tax_selection = Column(String(500), nullable=True)
    
    type_declaration = Column(
        IntEnumType(TypeDeclaration),
        default=TypeDeclaration.SPONTANEE,
        nullable=False
    )
    
    statut = Column(
        Enum(StatutDeclaration, native_enum=False, length=50),
        default=StatutDeclaration.BROUILLON,
        nullable=False
    )
    
    date_validation = Column(DateTime, nullable=True)
    validee_par = Column(Integer, ForeignKey('users.id'), nullable=True)
    motif_rejet = Column(String(500), nullable=True)
    
    montant_total = Column(Float, default=0)
    montant_paye = Column(Float, default=0)
    date_paiement = Column(DateTime, nullable=True)
    mode_paiement = Column(String(50), nullable=True)
    reference_paiement = Column(String(100), nullable=True)
    banque = Column(String(100), nullable=True)
    payee_par = Column(Integer, ForeignKey('users.id'), nullable=True)
    
    declaration_originale_id = Column(
        Integer,
        ForeignKey('declarations_mensuelles.id'),
        nullable=True
    )
    motif_rectification = Column(String(500), nullable=True)
    numero_rectification = Column(Integer, default=0)

    # Notes libres (Sprint 1 — #11)
    notes = Column(Text, nullable=True)

    # État brouillon de l'écran Export TEJ (partagé entre tous les postes en mode réseau)
    tej_draft_state_json = Column(Text, nullable=True)
    
    date_creation = Column(DateTime, default=datetime.now)
    date_modification = Column(DateTime, onupdate=datetime.now)
    
    societe = relationship("Societe", back_populates="declarations")
    
    validateur = relationship(
        "User",
        foreign_keys=[validee_par],
        primaryjoin="DeclarationMensuelle.validee_par==User.id"
    )
    
    payeur = relationship(
        "User",
        foreign_keys=[payee_par],
        primaryjoin="DeclarationMensuelle.payee_par==User.id"
    )
    
    declaration_originale = relationship(
        "DeclarationMensuelle",
        remote_side=[id],
        backref="rectificatives",
        foreign_keys=[declaration_originale_id]
    )
    
    # Relations existantes
    retenue_source = relationship("RetenueSource", back_populates="declaration", cascade="all, delete-orphan")
    tfp = relationship("TFP", back_populates="declaration", uselist=False, cascade="all, delete-orphan")
    foprolos = relationship("FOPROLOS", back_populates="declaration", uselist=False, cascade="all, delete-orphan")
    tva = relationship("TVA", back_populates="declaration", uselist=False, cascade="all, delete-orphan")
    
    autres_taxes_ca = relationship("AutresTaxesCA", back_populates="declaration", cascade="all, delete-orphan")
    # factures_achat = relationship("FactureAchat", back_populates="declaration", cascade="all, delete-orphan")
    factures_achat = relationship("FactureAchat", foreign_keys="FactureAchat.declaration_id",
                                  back_populates="declaration", cascade="all, delete-orphan")
    factures_vente = relationship("FactureVente", back_populates="declaration", cascade="all, delete-orphan")
    
    # ✅ Relation pour DroitConsommation
    droit_consommation = relationship("DroitConsommation", back_populates="declaration", uselist=False, cascade="all, delete-orphan")
    
    # ✅ Relation pour TaxesMunicipales
    taxes_municipales = relationship("TaxesMunicipales", back_populates="declaration", uselist=False, cascade="all, delete-orphan")

    # ✅ Relation pour TimbreFiscal
    timbre_fiscal = relationship("TimbreFiscal", back_populates="declaration", cascade="all, delete-orphan")

    # ✅ Relation pour TejSubmissionLog
    tej_submissions = relationship("TejSubmissionLog", back_populates="declaration", cascade="all, delete-orphan")
    
    @property
    def peut_etre_validee(self) -> bool:
        """Vérifie si la déclaration peut être validée (BROUILLON ou EN_ATTENTE, avec société)."""
        return (
            self.statut in (StatutDeclaration.BROUILLON, StatutDeclaration.EN_ATTENTE)
            and bool(self.societe)
        )
    
    def valider(self, user):
        """Valide la déclaration et change son statut"""
        if not self.peut_etre_validee:
            raise ValueError("Cette déclaration ne peut pas être validée")
        d: Any = self
        d.statut = StatutDeclaration.VALIDEE
        d.date_validation = datetime.now()
        d.validee_par = getattr(user, "id", None) if user is not None else None
        return self
    
    @property
    def reste_a_payer(self):
        """Calcule le reste à payer"""
        total = self.montant_total or 0
        paye = self.montant_paye or 0
        return max(0, total - paye)
    
    def calculate_total(self):
        """
        Calcule le montant total de la déclaration en sommant toutes les taxes dues.
        Met à jour le champ montant_total.
        """
        total = 0.0
        
        # 1. TVA
        if self.tva:
            total += (self.tva.tva_a_payer or 0.0)
            
        # 2. Retenues à la source
        if self.retenue_source:
            total += sum(r.montant for r in self.retenue_source if r.montant)
            
        # 3. TFP (net après avance formation — 0.0 si entièrement couverte)
        if self.tfp:
            tfp_due = self.tfp.reste_a_payer if self.tfp.reste_a_payer is not None else (self.tfp.taxe_due or 0.0)
            total += float(tfp_due or 0.0)
            
        # 4. FOPROLOS
        if self.foprolos:
            total += (self.foprolos.contribution_due or 0.0)
            
        # 5. Droit de Consommation
        if self.droit_consommation:
            total += (self.droit_consommation.dc_a_payer or 0.0)
            
        # 6. Autres Taxes CA (inclut FODEC Code 1 — jamais négatif en déduction d'autres taxes)
        if self.autres_taxes_ca:
            total += sum(max(0.0, float(r.montant or 0.0)) for r in self.autres_taxes_ca if r.montant)
            
        # 7. Timbre fiscal (TimbreFiscal prioritaire s'il existe, sinon somme des timbres des factures de vente)
        if self.timbre_fiscal:
            total += sum((t.taxe_due or 0.0) for t in self.timbre_fiscal)
        elif self.factures_vente:
            total += sum(f.timbre for f in self.factures_vente if f.timbre)
            
        # 8. Taxes Municipales
        mun_total = 0.0
        tmun = self.taxes_municipales
        tcl_restant = (tmun.tcl_restant_du or 0.0) if tmun else 0.0
        tcl_base = (tmun.tcl_base or 0.0) if tmun else 0.0
        tcl_export = (getattr(tmun, "tcl_ca_export", 0.0) or 0.0) if tmun else 0.0

        if tcl_restant == 0.0 and tcl_base == 0.0 and tcl_export == 0.0 and self.factures_vente:
            ca_local = 0.0
            ca_export = 0.0
            for f in self.factures_vente:
                sign_f = -1.0 if getattr(f, 'type_facture', 'Normal') == 'Avoir' else 1.0
                ttc_f = sign_f * abs(float(f.total_ttc or 0.0))
                tv_f = (getattr(f, 'type_vente', 'normale') or 'normale').strip().lower()
                if tv_f == 'export':
                    ca_export += ttc_f
                else:
                    ca_local += ttc_f
            tcl_due_local = round(max(0.0, ca_local) * 0.002, 3)
            tcl_due_export = round(max(0.0, ca_export) * 0.001, 3)
            if tcl_due_local + tcl_due_export > 0.0:
                tcl_base = round(max(0.0, ca_local), 3)
                tcl_export = round(max(0.0, ca_export), 3)
                tcl_restant = round(tcl_due_local + tcl_due_export, 3)

        if tcl_restant > 0.0:
            mun_total += tcl_restant

        if tmun:
            if (tmun.licence_montant or 0.0) > 0.0:
                mun_total += tmun.licence_montant
            if (tmun.hotel_montant or 0.0) > 0.0:
                mun_total += tmun.hotel_montant

        total += mun_total
            
        d: Any = self
        d.montant_total = round(total, 3)
        return d.montant_total
    
    def get_validation_errors(self):
        """Retourne la liste des erreurs de validation"""
        errors = []
        
        if not self.societe:
            errors.append("Société non sélectionnée")
        if not (1 <= self.mois <= 12):
            errors.append(f"Mois invalide: {self.mois}")
        
        if self.retenue_source:
            for retenue in self.retenue_source:
                if retenue.montant and retenue.montant < 0:
                    errors.append(f"Retenue Code {retenue.code}: montant négatif")
                if retenue.assiette and retenue.assiette < 0:
                    errors.append(f"Retenue Code {retenue.code}: base négative")
        
        # Note : une TVA collectée ou déductible négative est fiscalement licite (mois avec avoirs majoritaires)
        # et génère un crédit de TVA reportable — ne pas bloquer la validation sur ce cas.
        
        if self.montant_paye and self.montant_total:
            if self.montant_paye > self.montant_total:
                errors.append("Montant payé > montant total")
        
        return errors
    
    def is_valid(self):
        """Indique si la déclaration est valide"""
        return len(self.get_validation_errors()) == 0
    
    def validate(self, raise_on_error=True):
        """Valide la déclaration"""
        errors = self.get_validation_errors()
        if errors:
            error_msg = "Erreurs de validation:\n" + "\n".join(f"• {e}" for e in errors)
            if raise_on_error:
                raise ValueError(error_msg)
            return False
        return True
    
    def get_validation_summary(self):
        """Retourne un résumé des validations"""
        return {
            'societe_ok': bool(self.societe),
            'montant_ok': bool(self.montant_total and self.montant_total > 0),
            'retenues_ok': self._check_retenues_ok(),
            'tva_ok': self._check_tva_ok(),
            'paiement_ok': self._check_paiement_ok(),
            'statut_ok': self._check_statut_ok(),
            'est_valide': self.is_valid(),
            'erreurs': self.get_validation_errors()
        }
    
    def _check_retenues_ok(self):
        """Vérification interne des retenues"""
        if not self.retenue_source:
            return True
        for r in self.retenue_source:
            if r.montant and r.montant < 0:
                return False
            if r.assiette and r.assiette < 0:
                return False
        return True
    
    def _check_tva_ok(self):
        """Vérification interne de la TVA"""
        if not self.tva:
            return True
        tva = self.tva
        if tva.total_tva_collectee and tva.total_tva_collectee < 0:
            return False
        if tva.total_tva_deductible and tva.total_tva_deductible < 0:
            return False
        return True
    
    def _check_paiement_ok(self):
        """Vérification interne du paiement"""
        if self.montant_paye and self.montant_total:
            if self.montant_paye > self.montant_total:
                return False
        return True
    
    def _check_statut_ok(self):
        """Vérification interne du statut"""
        if self.statut and self.statut not in [
            StatutDeclaration.BROUILLON,
            StatutDeclaration.EN_ATTENTE,
            StatutDeclaration.VALIDEE,
            StatutDeclaration.PAYEE,
            StatutDeclaration.ANNULEE
        ]:
            return False
        return True
    
    @property
    def peut_etre_payee(self):
        """Retourne True si la déclaration peut passer au statut Payée."""
        return bool(self.statut == StatutDeclaration.VALIDEE)
    
    @property
    def peut_etre_rectifiee(self):
        """Retourne True si la déclaration peut être rectifiée."""
        return bool(self.statut == StatutDeclaration.PAYEE)
    
    @property
    def est_completement_payee(self) -> bool:
        """Retourne True si le montant total est soldé."""
        d: Any = self
        return round(float(d.montant_paye or 0.0), 3) + 1e-4 >= round(float(d.montant_total or 0.0), 3)
    
    def rejeter(self, raison: str):
        """Rejette la déclaration et la repasse en état Brouillon."""
        d: Any = self
        d.statut = StatutDeclaration.BROUILLON
        d.date_validation = None
        d.validee_par = None
        d.motif_rejet = raison
    
    def enregistrer_paiement(self, montant: float, user, mode: str, reference: str | None = None, banque: str | None = None):
        """Enregistre un paiement partiel ou total."""
        if not self.peut_etre_payee:
            raise ValueError(f"Impossible de payer (statut: {self.statut.value})")
        
        if montant <= 0:
            raise ValueError("Montant invalide")
        
        d: Any = self
        d.montant_paye = round(float(d.montant_paye or 0.0) + float(montant), 3)
        d.date_paiement = datetime.now()
        d.mode_paiement = mode
        d.reference_paiement = reference
        d.banque = banque
        d.payee_par = getattr(user, "id", None) if user is not None else None
        
        if d.montant_paye + 1e-4 >= round(float(d.montant_total or 0.0), 3):
            d.statut = StatutDeclaration.PAYEE
    
    def creer_rectificative(self, session, motif: str):
        """Crée une déclaration rectificative à partir de la déclaration courante.

        Clone toutes les données fiscales (retenues, TVA, taxes, factures)
        vers une nouvelle déclaration de type RECTIFICATIVE via des helpers dédiés.

        Args:
            session: Session SQLAlchemy active.
            motif:   Motif de la rectification.

        Returns:
            La nouvelle DeclarationMensuelle rectificative.
        """
        if not self.peut_etre_rectifiee:
            raise ValueError(f"Impossible de rectifier (statut: {self.statut.value})")

        from sqlalchemy import func
        max_num = (
            session.query(func.max(DeclarationMensuelle.numero_rectification))
            .filter(
                DeclarationMensuelle.societe_id == self.societe_id,
                DeclarationMensuelle.mois == self.mois,
                DeclarationMensuelle.annee == self.annee,
                DeclarationMensuelle.type_declaration == TypeDeclaration.RECTIFICATIVE,
            )
            .scalar()
        )
        numero = int(max_num or 0) + 1
        rectif = DeclarationMensuelle(
            societe_id=self.societe_id,
            mois=self.mois, annee=self.annee,
            code_acte=self.code_acte,
            numero_etablissement_secondaire=self.numero_etablissement_secondaire,
            tax_selection=self.tax_selection,
            type_declaration=TypeDeclaration.RECTIFICATIVE,
            statut=StatutDeclaration.BROUILLON,
            declaration_originale_id=self.id,
            motif_rectification=motif,
            numero_rectification=numero,
            montant_total=self.montant_total,
            date_creation=datetime.now(),
        )
        session.add(rectif)
        session.flush()

        det_id_map = self._copier_retenues(session, rectif)
        self._copier_taxes_calc(session, rectif)
        self._copier_taxes_municipales(session, rectif)
        self._copier_droit_conso(session, rectif)
        self._copier_autres_taxes(session, rectif)
        self._copier_timbre_fiscal(session, rectif)
        self._copier_factures(session, rectif, det_id_map=det_id_map)
        self._copier_paies(session, rectif)

        return rectif

    def _copier_paies(self, session, rectif) -> None:
        """Clone les lignes de paie mensuelle vers la rectificative pour préserver Annexe I / État de Résultat / Marge."""
        paies = session.query(PaieMensuelle).filter_by(declaration_id=self.id).all()
        skip_cols = {"id", "declaration_id", "est_cloturee", "date_cloture"}
        col_names = [c.name for c in PaieMensuelle.__table__.columns if c.name not in skip_cols]
        for p in paies:
            kwargs = {name: getattr(p, name) for name in col_names}
            kwargs["declaration_id"] = rectif.id
            kwargs["est_cloturee"] = False
            kwargs["date_cloture"] = None
            session.add(PaieMensuelle(**kwargs))

    def _copier_timbre_fiscal(self, session, rectif) -> None:
        """Clone les lignes de droit de timbre vers la rectificative."""
        for tf in self.timbre_fiscal:
            session.add(TimbreFiscal(
                declaration_id=rectif.id,
                numero_societe=tf.numero_societe,
                nature_piece=tf.nature_piece,
                nombre_pieces=tf.nombre_pieces,
                taxe_due=tf.taxe_due,
            ))

    def _copier_retenues(self, session, rectif) -> dict[int, int]:
        """Clone les retenues à la source et leurs bénéficiaires vers la rectificative."""
        det_skip = {"id", "retenue_id", "declaration_id", "facture_achat_id"}
        det_cols = [c.name for c in RetenueDetail.__table__.columns if c.name not in det_skip]
        det_id_map: dict[int, int] = {}
        for ret in self.retenue_source:
            nouvelle = RetenueSource(
                declaration_id=rectif.id, code=ret.code, intitule=ret.intitule,
                assiette=ret.assiette, taux=ret.taux, montant=ret.montant,
            )
            session.add(nouvelle)
            session.flush()
            for det in ret.details:
                kwargs = {name: getattr(det, name) for name in det_cols}
                kwargs["retenue_id"] = nouvelle.id
                kwargs["declaration_id"] = rectif.id
                new_det: Any = RetenueDetail(**kwargs)
                session.add(new_det)
                session.flush()
                if det.id is not None and new_det.id is not None:
                    det_id_map[int(det.id)] = int(new_det.id)
        return det_id_map

    def _copier_taxes_calc(self, session, rectif) -> None:
        """Clone TFP, FOPROLOS et TVA vers la rectificative."""
        if self.tfp:
            t = self.tfp
            session.add(TFP(
                declaration_id=rectif.id, base_imposition=t.base_imposition,
                taux=t.taux, taxe_due=t.taxe_due,
                nombre_beneficiaires=t.nombre_beneficiaires,
                societe_exoneree=t.societe_exoneree,
                avance_formation=t.avance_formation,
                reste_a_payer=t.reste_a_payer,
            ))
        if self.foprolos:
            fp = self.foprolos
            session.add(FOPROLOS(
                declaration_id=rectif.id, base_contribution=fp.base_contribution,
                taux=fp.taux, contribution_due=fp.contribution_due,
            ))
        if self.tva:
            v = self.tva
            session.add(TVA(
                declaration_id=rectif.id,
                ca_taux_7_base=v.ca_taux_7_base, ca_taux_7_tva=v.ca_taux_7_tva,
                ca_taux_13_base=v.ca_taux_13_base, ca_taux_13_tva=v.ca_taux_13_tva,
                ca_taux_19_base=v.ca_taux_19_base, ca_taux_19_tva=v.ca_taux_19_tva,
                ca_taux_autre_base=v.ca_taux_autre_base, ca_taux_autre_tva=v.ca_taux_autre_tva,
                achats_immobilisations_base=v.achats_immobilisations_base,
                achats_equipements_locaux_base=v.achats_equipements_locaux_base,
                achats_equipements_importes_base=v.achats_equipements_importes_base,
                achats_autres_locaux_base=v.achats_autres_locaux_base,
                achats_autres_importes_base=v.achats_autres_importes_base,
                achats_immobilisations_tva=v.achats_immobilisations_tva,
                achats_equipements_locaux_tva=v.achats_equipements_locaux_tva,
                achats_equipements_importes_tva=v.achats_equipements_importes_tva,
                achats_autres_locaux_tva=v.achats_autres_locaux_tva,
                achats_autres_importes_tva=v.achats_autres_importes_tva,
                total_tva_collectee=v.total_tva_collectee,
                total_tva_deductible=v.total_tva_deductible,
                report_mois_precedent=v.report_mois_precedent,
                tva_a_payer=v.tva_a_payer, reste_a_payer=v.reste_a_payer,
                montant_restituable=v.montant_restituable,
                achats_exoneres_base=v.achats_exoneres_base,
                achats_suspension_base=v.achats_suspension_base,
                achats_non_assujetti_base=v.achats_non_assujetti_base,
                base_non_deductible_total=v.base_non_deductible_total,
                tva_non_deductible_total=v.tva_non_deductible_total,
                ventes_export_base=v.ventes_export_base,
                ventes_export_tva=v.ventes_export_tva,
                ventes_quai_base=v.ventes_quai_base,
                ventes_quai_tva=v.ventes_quai_tva,
                ventes_suspension_base=v.ventes_suspension_base,
                ventes_suspension_tva=v.ventes_suspension_tva,
            ))

    def _copier_taxes_municipales(self, session, rectif) -> None:
        """Clone les taxes municipales vers la rectificative."""
        if not self.taxes_municipales:
            return
        tm = self.taxes_municipales
        session.add(TaxesMunicipales(
            declaration_id=rectif.id,
            tcl_base=tm.tcl_base, tcl_ca_export=tm.tcl_ca_export,
            tcl_taux=tm.tcl_taux, tcl_taxe_due=tm.tcl_taxe_due,
            tcl_minimum=tm.tcl_minimum, tcl_ir_is_du=tm.tcl_ir_is_du,
            tcl_restant_du=tm.tcl_restant_du,
            tcl_repartition=tm.tcl_repartition,
            hotel_base_nuitees=tm.hotel_base_nuitees, hotel_taux=tm.hotel_taux,
            hotel_montant=tm.hotel_montant, hotel_categorie=tm.hotel_categorie,
            hotel_haute_saison=tm.hotel_haute_saison, hotel_exonere=tm.hotel_exonere,
            licence_montant=tm.licence_montant, licence_details=tm.licence_details,
            total_municipal=tm.total_municipal,
        ))

    def _copier_droit_conso(self, session, rectif) -> None:
        """Clone le droit de consommation vers la rectificative."""
        if not self.droit_consommation:
            return
        d = self.droit_consommation
        session.add(DroitConsommation(
            declaration_id=rectif.id,
            tabac_quantite=d.tabac_quantite, tabac_taux=d.tabac_taux, tabac_montant=d.tabac_montant,
            alcool_quantite=d.alcool_quantite, alcool_taux=d.alcool_taux, alcool_montant=d.alcool_montant,
            biere_quantite=d.biere_quantite, biere_taux=d.biere_taux, biere_montant=d.biere_montant,
            vin_quantite=d.vin_quantite, vin_taux=d.vin_taux, vin_montant=d.vin_montant,
            energie_quantite=d.energie_quantite, energie_taux=d.energie_taux, energie_montant=d.energie_montant,
            autres_produits=d.autres_produits, total_ventes_dc=d.total_ventes_dc,
            total_achats_dc=d.total_achats_dc,
            achats_locaux_base=d.achats_locaux_base, achats_locaux_montant=d.achats_locaux_montant,
            achats_importes_base=d.achats_importes_base, achats_importes_montant=d.achats_importes_montant,
            total_base_achats=d.total_base_achats, total_montant_achats=d.total_montant_achats,
            report_mois_precedent=d.report_mois_precedent, montants_recuperes=d.montants_recuperes,
            dc_a_payer=d.dc_a_payer, reste_du=d.reste_du, total_dc=d.total_dc,
        ))

    def _copier_autres_taxes(self, session, rectif) -> None:
        """Clone les autres taxes CA vers la rectificative."""
        skip_cols = {"id", "declaration_id"}
        col_names = [c.name for c in AutresTaxesCA.__table__.columns if c.name not in skip_cols]
        for taxe in self.autres_taxes_ca:
            kwargs = {name: getattr(taxe, name) for name in col_names}
            kwargs["declaration_id"] = rectif.id
            session.add(AutresTaxesCA(**kwargs))

    def _copier_factures(self, session, rectif, det_id_map: dict[int, int] | None = None) -> None:
        """Clone les factures achat et vente vers la rectificative (toutes colonnes métier)."""
        fa_skip = {"id", "declaration_id", "retenue_detail_id"}
        fa_cols = [c.name for c in FactureAchat.__table__.columns if c.name not in fa_skip]
        for fa in self.factures_achat:
            kwargs = {name: getattr(fa, name) for name in fa_cols}
            kwargs["declaration_id"] = rectif.id
            old_rd_id = getattr(fa, "retenue_detail_id", None)
            if det_id_map and old_rd_id is not None and int(old_rd_id) in det_id_map:
                kwargs["retenue_detail_id"] = det_id_map[int(old_rd_id)]
            else:
                kwargs["retenue_detail_id"] = None
            session.add(FactureAchat(**kwargs))

        fv_skip = {"id", "declaration_id"}
        fv_cols = [c.name for c in FactureVente.__table__.columns if c.name not in fv_skip]
        for fv in self.factures_vente:
            kwargs = {name: getattr(fv, name) for name in fv_cols}
            kwargs["declaration_id"] = rectif.id
            session.add(FactureVente(**kwargs))

# ==================== MODÈLES RETENUES ====================

class RetenueSource(Base):
    __tablename__ = 'retenues_source'
    
    id = Column(Integer, primary_key=True)
    declaration_id = Column(Integer, ForeignKey('declarations_mensuelles.id'), nullable=False)
    code = Column(Integer, nullable=False)
    intitule = Column(String(500), nullable=False)
    assiette = Column(Float, default=0)
    taux = Column(Float, default=0)
    montant = Column(Float, default=0)
    
    declaration = relationship("DeclarationMensuelle", back_populates="retenue_source")
    details = relationship("RetenueDetail", back_populates="retenue", cascade="all, delete-orphan")

class RetenueDetail(Base):
    __tablename__ = 'retenue_details'
    
    id = Column(Integer, primary_key=True)
    retenue_id = Column(Integer, ForeignKey('retenues_source.id'), nullable=False, index=True)
    declaration_id = Column(Integer, ForeignKey('declarations_mensuelles.id'), nullable=False, index=True)
    tiers_id = Column(Integer, ForeignKey('tiers.id'), nullable=True)
    
    nom_beneficiaire = Column(String(200), nullable=False)
    cin_beneficiaire = Column(String(20), nullable=True)
    identifiant_fiscal_beneficiaire = Column(String(50), nullable=True)

    # Traçabilité TEJ
    ref_tej   = Column(String(100), nullable=True)  # Référence unique du certificat sur TEJ
    num_cert  = Column(String(50),  nullable=True)  # N° du certificat chez le déclarant (souvent N° facture)
    date_creation = Column(String(20), nullable=True)  # Date de saisie / émission TEJ
    date_paiement = Column(String(20), nullable=True)  # Date de paiement / règlement
    statut_tej = Column(String(20), nullable=True,  # 'Actif' | 'Annulé' | 'Rectifié'
                        default='Actif')
    facture_achat_id = Column(Integer, ForeignKey('factures_achat.id'), nullable=True)
    contrat_location_id = Column(Integer, ForeignKey('contrats_location.id'), nullable=True)

    code_retenue = Column(Integer, nullable=True)
    intitule_retenue = Column(String(500), nullable=True)
    mois = Column(Integer, nullable=True)

    base_retenue = Column(Float, default=0)
    taux_retenue = Column(Float, default=0)
    montant_retenue = Column(Float, default=0)

    retenue = relationship("RetenueSource", back_populates="details")
    tiers = relationship("Tiers", back_populates="details_retenues")
    contrat_location = relationship("ContratLocation", foreign_keys=[contrat_location_id])

# ==================== MODÈLES CONTRATS DE LOCATION ====================

class ContratLocation(Base):
    """
    Modèle de gestion des contrats de location d'immeubles/locaux.
    Permet de suivre le propriétaire, le local, les dates d'effet,
    les augmentations successives et de générer la retenue à la source sur loyer.
    """
    __tablename__ = 'contrats_location'

    id = Column(Integer, primary_key=True)
    societe_id = Column(Integer, ForeignKey('societes.id'), nullable=False, index=True)
    bailleur_tiers_id = Column(Integer, ForeignKey('tiers.id'), nullable=True)

    bailleur_nom = Column(String(200), nullable=False)
    bailleur_cin = Column(String(20), nullable=True)
    bailleur_identifiant_fiscal = Column(String(50), nullable=True)
    bailleur_adresse = Column(String(300), nullable=True)
    bailleur_telephone = Column(String(50), nullable=True)
    bailleur_email = Column(String(100), nullable=True)

    designation_local = Column(String(200), nullable=False)
    adresse_local = Column(String(300), nullable=True)

    date_debut = Column(String(20), nullable=False)   # YYYY-MM-DD
    date_fin = Column(String(20), nullable=True)       # YYYY-MM-DD (optionnel si indéterminé)

    loyer_initial_ht = Column(Float, default=0.0)
    loyer_mensuel_ht = Column(Float, default=0.0)      # Loyer mensuel en vigueur

    periodicite = Column(String(20), default="Mensuel")  # Mensuel, Trimestriel, Semestriel, Annuel
    taux_augmentation = Column(Float, default=0.0)       # Pourcentage prévu (ex: 5.0)
    periodicite_augmentation = Column(String(30), default="Annuelle")  # Annuelle, Tous les 2 ans, Tous les 3 ans...
    date_debut_augmentation = Column(String(20), nullable=True)        # Date de début des augmentations (YYYY-MM-DD)
    date_prochaine_augmentation = Column(String(20), nullable=True)

    taux_retenue = Column(Float, default=0.15)           # 15% par défaut (Tunisie), ou 10%, 5%
    code_retenue = Column(Integer, default=4)            # Code DGI (4: Loyers PP, 5: Loyers PM, 1)
    sens_contrat = Column(String(20), default="CHARGE", nullable=True)  # 'CHARGE' (Locataire, 613) | 'PRODUIT' (Bailleur, 732)
    soumis_tva = Column(Boolean, default=False, nullable=True)          # True si loyer soumis à TVA
    taux_tva = Column(Float, default=19.0, nullable=True)               # Taux TVA en % (19% local commercial, 0% habitation)

    is_actif = Column(Boolean, default=True)
    notes = Column(Text, nullable=True)

    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    societe = relationship("Societe", back_populates="contrats_location")
    bailleur_tiers = relationship("Tiers", foreign_keys=[bailleur_tiers_id])
    augmentations = relationship(
        "AugmentationLoyer",
        back_populates="contrat",
        cascade="all, delete-orphan",
        order_by="AugmentationLoyer.date_effet"
    )
    echeances = relationship(
        "EcheanceLoyer",
        back_populates="contrat",
        cascade="all, delete-orphan",
        order_by="EcheanceLoyer.annee, EcheanceLoyer.mois"
    )

    @property
    def is_produit(self) -> bool:
        """True si le contrat correspond à un loyer perçu (Bailleur / Produit Cpt 732)."""
        return str(self.sens_contrat or "CHARGE").strip().upper() == "PRODUIT"

    @property
    def is_charge(self) -> bool:
        """True si le contrat correspond à un loyer payé (Locataire / Charge Cpt 613)."""
        return not self.is_produit

    def get_loyer_au(self, date_str: str) -> float:
        """Calcule le loyer applicable à une date de référence (format YYYY-MM-DD)."""
        s: Any = self
        loyer = float(s.loyer_initial_ht or s.loyer_mensuel_ht or 0.0)
        augs = list(s.augmentations) if hasattr(s, 'augmentations') and s.augmentations else []
        if augs:
            for aug in sorted(augs, key=lambda a: str(getattr(a, 'date_effet', ''))):
                if str(getattr(aug, 'date_effet', '')) <= date_str:
                    loyer = float(getattr(aug, 'nouveau_loyer', None) or loyer)
        else:
            loyer = float(s.loyer_mensuel_ht or s.loyer_initial_ht or 0.0)
        return round(loyer, 3)

    def get_loyer_mois(self, annee: int, mois: int) -> float:
        """
        Calcule le loyer dû pour un mois donné.
        - Si le contrat est inactif sans date de fin, renvoie 0.0.
        - Si une date de fin est renseignée (contrat actif ou inactif/résilié),
          le loyer est calculé jusqu'au mois de la date de fin inclus, puis 0.0 au-delà.
        - Renvoie 0.0 avant la date de début.
        """
        mois_str = f"{annee:04d}-{mois:02d}"
        date_deb = str(self.date_debut or "").strip()
        date_fin = str(self.date_fin or "").strip()
        if not self.is_actif and not date_fin:
            return 0.0
        if date_deb and date_deb[:7] > mois_str:
            return 0.0
        if date_fin and date_fin[:7] < mois_str:
            return 0.0
        date_ref = f"{annee:04d}-{mois:02d}-28"
        if date_fin and date_fin[:7] == mois_str and len(date_fin) >= 10:
            date_ref = min(date_ref, date_fin[:10])
        return self.get_loyer_au(date_ref)

    def calculer_retenue_mois(self, annee: int, mois: int) -> tuple[float, float, float]:
        """Retourne (base_loyer, taux_retenue, montant_retenue) pour le mois/année (TTC si soumis à TVA)."""
        s: Any = self
        loyer_ht = self.get_loyer_mois(annee, mois)
        if getattr(s, "soumis_tva", False):
            t_tva = float(getattr(s, "taux_tva", 19.0) or 19.0)
            base = round(loyer_ht * (1.0 + t_tva / 100.0), 3)
        else:
            base = loyer_ht
        taux = 0.15 if s.taux_retenue is None else float(s.taux_retenue)
        montant = round(base * taux, 3)
        return (base, taux, montant)


class AugmentationLoyer(Base):
    """Historique des augmentations de loyer pour un contrat de location."""
    __tablename__ = 'augmentations_loyer'

    id = Column(Integer, primary_key=True)
    contrat_id = Column(Integer, ForeignKey('contrats_location.id'), nullable=False, index=True)
    date_effet = Column(String(20), nullable=False)   # YYYY-MM-DD
    ancien_loyer = Column(Float, default=0.0)
    nouveau_loyer = Column(Float, default=0.0)
    taux_pourcentage = Column(Float, default=0.0)     # ex: 5.0 pour 5%
    motif = Column(String(250), nullable=True)         # ex: "Augmentation contractuelle annuelle"
    created_at = Column(DateTime, default=datetime.now)

    contrat = relationship("ContratLocation", back_populates="augmentations")


class EcheanceLoyer(Base):
    """Échéance mensuelle d'un contrat de location (suivi paiement CHARGE / encaissement PRODUIT)."""
    __tablename__ = 'echeances_loyers'
    __table_args__ = (
        UniqueConstraint('contrat_id', 'annee', 'mois', name='uq_echeance_contrat_periode'),
    )

    id = Column(Integer, primary_key=True)
    contrat_id = Column(Integer, ForeignKey('contrats_location.id', ondelete='CASCADE'), nullable=False, index=True)
    societe_id = Column(Integer, ForeignKey('societes.id'), nullable=False, index=True)
    annee = Column(Integer, nullable=False)
    mois = Column(Integer, nullable=False)
    sens_contrat = Column(String(20), default="CHARGE", nullable=False)  # 'CHARGE' | 'PRODUIT'

    montant_ht = Column(Float, default=0.0)
    taux_tva = Column(Float, default=0.0)
    montant_tva = Column(Float, default=0.0)
    montant_ttc = Column(Float, default=0.0)
    taux_rs = Column(Float, default=0.0)
    montant_rs = Column(Float, default=0.0)
    net_a_regler = Column(Float, default=0.0)

    statut = Column(String(30), default="En attente")  # 'En attente' | 'Payé' | 'Encaissé' | 'Impayé'
    date_reglement = Column(String(20), nullable=True)  # YYYY-MM-DD
    mode_reglement = Column(String(30), nullable=True)  # 'Chèque' | 'Virement' | 'Espèces' | 'Traite'
    reference_reglement = Column(String(100), nullable=True)
    facture_vente_id = Column(Integer, ForeignKey('factures_vente.id'), nullable=True)
    notes = Column(String(300), nullable=True)

    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    contrat = relationship("ContratLocation", back_populates="echeances")


class TFP(Base):
    __tablename__ = 'tfp'
    
    id = Column(Integer, primary_key=True)
    declaration_id = Column(Integer, ForeignKey('declarations_mensuelles.id'), nullable=False)
    base_imposition = Column(Float, default=0)
    taux = Column(Float, default=0.02)
    taxe_due = Column(Float, default=0)
    nombre_beneficiaires = Column(Integer, default=0)
    societe_exoneree = Column(Boolean, default=False)
    avance_formation = Column(Float, default=0)   # Avance sur TFP (crédit formation, max 60%)
    reste_a_payer = Column(Float, default=0)      # taxe_due - avance_formation
    
    declaration = relationship("DeclarationMensuelle", back_populates="tfp")

class FOPROLOS(Base):
    __tablename__ = 'foprolos'
    
    id = Column(Integer, primary_key=True)
    declaration_id = Column(Integer, ForeignKey('declarations_mensuelles.id'), nullable=False)
    base_contribution = Column(Float, default=0)
    taux = Column(Float, default=0.01)
    contribution_due = Column(Float, default=0)
    
    declaration = relationship("DeclarationMensuelle", back_populates="foprolos")

class TVA(Base):
    __tablename__ = 'tva'
    
    id = Column(Integer, primary_key=True)
    declaration_id = Column(Integer, ForeignKey('declarations_mensuelles.id'), nullable=False)
    
    ca_taux_7_base = Column(Float, default=0)
    ca_taux_7_tva = Column(Float, default=0)
    ca_taux_13_base = Column(Float, default=0)
    ca_taux_13_tva = Column(Float, default=0)
    ca_taux_19_base = Column(Float, default=0)
    ca_taux_19_tva = Column(Float, default=0)
    ca_taux_autre_base = Column(Float, default=0)
    ca_taux_autre_tva = Column(Float, default=0)
    
    # TVA déductible – base HT par catégorie
    achats_immobilisations_base = Column(Float, default=0)
    achats_equipements_locaux_base = Column(Float, default=0)
    achats_equipements_importes_base = Column(Float, default=0)
    achats_autres_locaux_base = Column(Float, default=0)
    achats_autres_importes_base = Column(Float, default=0)
    # TVA déductible – montant TVA par catégorie
    achats_immobilisations_tva = Column(Float, default=0)
    achats_equipements_locaux_tva = Column(Float, default=0)
    achats_equipements_importes_tva = Column(Float, default=0)
    achats_autres_locaux_tva = Column(Float, default=0)
    achats_autres_importes_tva = Column(Float, default=0)
    
    total_tva_collectee = Column(Float, default=0)
    total_tva_deductible = Column(Float, default=0)
    report_mois_precedent = Column(Float, default=0)
    tva_a_payer = Column(Float, default=0)
    reste_a_payer = Column(Float, default=0)
    montant_restituable     = Column(Float, default=0)
    achats_exoneres_base      = Column(Float, default=0)  # Total achats exonérés (info. complémentaire)
    achats_suspension_base    = Column(Float, default=0)  # Total achats en suspension (info. complémentaire)
    achats_non_assujetti_base = Column(Float, default=0)  # Total achats fournisseurs non assujettis (info. complémentaire)
    base_non_deductible_total = Column(Float, default=0)  # Total Base HT non déductible (7%+13%+19%)
    tva_non_deductible_total  = Column(Float, default=0)  # Total TVA non déductible (7%+13%+19%)

    # Ventes spéciales — bases HT + TVA calculée (info. complémentaire page 6)
    ventes_export_base     = Column(Float, default=0)
    ventes_export_tva      = Column(Float, default=0)
    ventes_quai_base       = Column(Float, default=0)
    ventes_quai_tva        = Column(Float, default=0)
    ventes_suspension_base = Column(Float, default=0)
    ventes_suspension_tva  = Column(Float, default=0)

    declaration = relationship("DeclarationMensuelle", back_populates="tva")

# ==================== MODÈLE AUTRES TAXES CA (codes 1-30) ====================

class AutresTaxesCA(Base):
    """
    Taxes sur le Chiffre d'Affaires (codes 1-30)
    
    📋 RÉPARTITION DES CODES :
    - Codes 1-16 : FODEC et taxes diverses
    - Codes 17-18 : TAXES SUR L'ÉNERGIE (Fonds transition énergétique)
        • Code 17 : Taxe ampoules et tubes (0.60%)
        • Code 18 : Taxe produits énergétiques consommés (0.01%)
    - Codes 19-27 : Autres taxes diverses
    - Code 28 : Taxe de séjour hôtelière
    - Codes 29-30 : Taxes diverses
    
    🏛️ TAXES MUNICIPALES (TCL, taxe hôtelière, droit de licence)
    sont dans la table taxes_municipales (indépendante)
    """
    __tablename__ = 'autres_taxes_ca'
    
    id = Column(Integer, primary_key=True)
    declaration_id = Column(Integer, ForeignKey('declarations_mensuelles.id'), nullable=False)
    code = Column(Integer, nullable=True)  # 1-30
    intitule = Column(String(500), nullable=True)
    base = Column(Float, default=0)
    taux = Column(Float, default=0)
    unite = Column(String(50), default='%')
    montant = Column(Float, default=0)
    charge_entreprise = Column(Boolean, default=False)  # True = taxe non payée par le client (charge déductible du résultat)
    
    declaration = relationship("DeclarationMensuelle", back_populates="autres_taxes_ca")

# ==================== MODÈLE TAXES MUNICIPALES ====================

class TaxesMunicipales(Base):
    """
    Taxes municipales unifiées (indépendantes des codes 1-30)
    
    🏛️ CONTIENT :
    - TCL (Taxe sur les Établissements Commerciaux)
    - Taxe hôtelière (par nuitée, par catégorie d'hôtel)
    - Droit de licence (débits de boissons, établissements spéciaux)
    
    ⚠️ IMPORTANT : Ces taxes sont indépendantes des codes 17-18
    qui sont des taxes sur l'énergie dans AutresTaxesCA
    """
    __tablename__ = 'taxes_municipales'
    
    id = Column(Integer, primary_key=True)
    declaration_id = Column(Integer, ForeignKey('declarations_mensuelles.id'), nullable=False, unique=True)
    
    # TCL
    tcl_base = Column(Float, default=0)
    tcl_ca_export = Column(Float, default=0, nullable=True)  # CA Export / totalement exportatrice (0.1% — Art. 37 CFL)
    tcl_taux = Column(Float, default=0.002)
    tcl_taxe_due = Column(Float, default=0)
    tcl_minimum = Column(Float, default=0)
    tcl_ir_is_du = Column(Float, default=0)
    tcl_restant_du = Column(Float, default=0)
    tcl_repartition = Column(Text, nullable=True)  # Défalcation CA/TCL par municipalité (JSON)
    
    # Taxe hôtelière (indépendante des codes 17-18)
    hotel_base_nuitees = Column(Float, default=0)  # Nombre de nuitées
    hotel_taux = Column(Float, default=2.0)        # Taux par nuitée
    hotel_montant = Column(Float, default=0)       # Montant calculé
    hotel_categorie = Column(String(50), default='hotel_5')
    hotel_haute_saison = Column(Boolean, default=False)
    hotel_exonere = Column(Boolean, default=False)
    
    # Droit de licence (indépendant des codes 17-18)
    licence_montant = Column(Float, default=0)     # Montant total
    licence_details = Column(Text, nullable=True)  # Détails en JSON
    
    # Total général
    total_municipal = Column(Float, default=0)
    
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)
    
    declaration = relationship("DeclarationMensuelle", back_populates="taxes_municipales")
    
    def calculate_totals(self):
        """Calculer tous les totaux"""
        t: Any = self
        t.total_municipal = (
            (self.tcl_restant_du or 0) +
            (self.hotel_montant or 0) +
            (self.licence_montant or 0)
        )
        return t.total_municipal

# Alias pour compatibilité ascendante
TCL = TaxesMunicipales

# ==================== MODÈLES FACTURES ====================

class FactureAchat(Base):
    __tablename__ = 'factures_achat'
    
    id = Column(Integer, primary_key=True)
    declaration_id = Column(Integer, ForeignKey('declarations_mensuelles.id'), index=True)
    societe_id = Column(Integer, ForeignKey('societes.id'), nullable=False, index=True)
    fournisseur_tiers_id = Column(Integer, ForeignKey('tiers.id'), nullable=True)
    
    ordre = Column(Integer, default=0)
    fournisseur = Column(String(255))
    facture_numero = Column(String(50))
    date_facture = Column(DateTime)
    type_achat    = Column(String(50), default="Normal")
    type_facture  = Column(String(20), default="Normal")  # 'Normal' | 'Avoir'
    timbre = Column(Float, default=0)
    
    base_0      = Column(Float,   default=0)
    is_exonere  = Column(Boolean, default=False)  # Achat exonéré de TVA (0%) — info. complémentaire
    is_suspension    = Column(Boolean, default=False)  # Achat en suspension de TVA (0%) — info. complémentaire
    is_non_assujetti = Column(Boolean, default=True)   # Fournisseur non assujetti TVA (0%) — info. complémentaire
    base_7          = Column(Float,   default=0)
    tva_7           = Column(Float,   default=0)
    tva_7_non_ded   = Column(Boolean, default=False)  # TVA 7% non déductible
    base_13         = Column(Float,   default=0)
    tva_13          = Column(Float,   default=0)
    tva_13_non_ded  = Column(Boolean, default=False)  # TVA 13% non déductible
    base_19         = Column(Float,   default=0)
    tva_19          = Column(Float,   default=0)
    tva_19_non_ded  = Column(Boolean, default=False)  # TVA 19% non déductible
    
    total_ht = Column(Float, default=0)
    total_tva = Column(Float, default=0)
    total_ttc = Column(Float, default=0)
    
    # Rapprochement TEJ persistant
    is_rapproche_tej      = Column(Boolean, default=False)
    rapprochement_decl_id = Column(Integer, ForeignKey('declarations_mensuelles.id'), nullable=True)
    retenue_detail_id     = Column(Integer, ForeignKey('retenue_details.id'), nullable=True)

    # Rattachement Marge N-1 (Remarque 9) : si True, tout ou partie (pourcentage_n1 %)
    # de la facture est rattaché à la marge de l'exercice N-1 au lieu de l'exercice N.
    is_facture_n1  = Column(Boolean, default=False, nullable=True)
    pourcentage_n1 = Column(Float, default=100.0, nullable=True)

    # Suivi des règlements (Sprint 2 — #4)
    date_echeance      = Column(Date, nullable=True)
    montant_paye       = Column(Float, default=0.0, nullable=True)
    date_paiement      = Column(Date, nullable=True)
    mode_paiement      = Column(String(30), nullable=True)  # 'Virement'|'Chèque'|'Espèces'|'Traite'|'Carte'
    reference_paiement = Column(String(100), nullable=True)  # N° chèque, référence virement, traite...

    declaration = relationship("DeclarationMensuelle", foreign_keys=[declaration_id], back_populates="factures_achat")
    societe = relationship("Societe", back_populates="factures_achat")
    tiers_fournisseur = relationship("Tiers", foreign_keys=[fournisseur_tiers_id])

class FactureVente(Base):
    __tablename__ = 'factures_vente'
    
    id = Column(Integer, primary_key=True)
    declaration_id = Column(Integer, ForeignKey('declarations_mensuelles.id'), index=True)
    societe_id = Column(Integer, ForeignKey('societes.id'), nullable=False, index=True)
    client_tiers_id = Column(Integer, ForeignKey('tiers.id'), nullable=True)
    
    ordre = Column(Integer, default=0)
    client = Column(String(255))
    facture_numero = Column(String(50))
    date_facture  = Column(DateTime)
    type_facture  = Column(String(20), default="Normal")  # 'Normal' | 'Avoir'
    timbre = Column(Float, default=0)
    
    base_7 = Column(Float, default=0)
    tva_7 = Column(Float, default=0)
    base_13 = Column(Float, default=0)
    tva_13 = Column(Float, default=0)
    base_19 = Column(Float, default=0)
    tva_19 = Column(Float, default=0)
    
    base_7_5 = Column(Float, default=0)
    tva_7_5 = Column(Float, default=0)
    base_15 = Column(Float, default=0)
    tva_15 = Column(Float, default=0)
    base_22_5 = Column(Float, default=0)
    tva_22_5 = Column(Float, default=0)
    
    base_fodec = Column(Float, default=0)
    fodec = Column(Float, default=0)
    
    ventes_export  = Column(Float, default=0)   # Legacy — remplacé par type_vente
    ventes_suspens = Column(Float, default=0)   # Legacy

    # Ventes spéciales : TVA calculée mais NON incluse dans TVA collectée
    type_vente     = Column(String(20), default="normale")  # 'normale'|'export'|'quai'|'suspension'
    base_vente_sp  = Column(Float, default=0)   # Base HT vente spéciale
    tva_vente_sp   = Column(Float, default=0)   # TVA calculée vente spéciale (info. complémentaire)
    
    total_ht = Column(Float, default=0)
    total_tva = Column(Float, default=0)
    total_ttc = Column(Float, default=0)

    # Rattachement Marge N-1 (Remarque 9) + affectation partielle en %
    is_facture_n1  = Column(Boolean, default=False, nullable=True)
    pourcentage_n1 = Column(Float, default=100.0, nullable=True)

    # Suivi des règlements (Sprint 2 — #4)
    date_echeance      = Column(Date, nullable=True)
    montant_paye       = Column(Float, default=0.0, nullable=True)
    date_paiement      = Column(Date, nullable=True)
    mode_paiement      = Column(String(30), nullable=True)  # 'Virement'|'Chèque'|'Espèces'|'Traite'|'Carte'
    reference_paiement = Column(String(100), nullable=True)  # N° chèque, référence virement, traite...

    declaration = relationship("DeclarationMensuelle", back_populates="factures_vente")
    societe = relationship("Societe", back_populates="factures_vente")
    tiers_client = relationship("Tiers", foreign_keys=[client_tiers_id])

# ==================== MODÈLES TIERS ====================

class Tiers(Base):
    __tablename__ = 'tiers'
    
    id = Column(Integer, primary_key=True)
    # ── Isolation par société ──────────────────────────────────────────────
    societe_id = Column(Integer, ForeignKey('societes.id'), nullable=True, index=True)
    # ─────────────────────────────────────────────────────────────────────
    type_tiers = Column(TypeTiersType(), nullable=False)
    # Rôles cumulables (multi-rôles : ex. Client + Fournisseur, Salarié + Client, Bailleur)
    is_fournisseur = Column(Boolean, default=False, nullable=True)
    is_client      = Column(Boolean, default=False, nullable=True)
    is_salarie     = Column(Boolean, default=False, nullable=True)
    is_bailleur    = Column(Boolean, default=False, nullable=True)
    commercial_id  = Column(Integer, ForeignKey('commerciaux.id', ondelete='SET NULL'), nullable=True, index=True)
    nom = Column(String(200), nullable=False)
    cin = Column(String(20), nullable=True)
    identifiant_fiscal = Column(String(50), nullable=True)
    compte_tiers = Column(String(50), nullable=True)  # Compte comptable tiers hérité / par défaut (ex: 40100012, 41100001)
    comptes_tiers_par_societe = Column(Text, nullable=True)  # JSON {"<societe_id>": "<compte_tiers>"} spécifique à chaque dossier

    def get_compte_tiers_map(self) -> dict:
        """Retourne le dictionnaire {str(societe_id): compte_tiers} spécifique par dossier."""
        import json as _json
        raw = getattr(self, "comptes_tiers_par_societe", None)
        if not raw:
            return {}
        try:
            d = _json.loads(raw)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def get_compte_tiers(self, societe_id=None) -> str:
        """Retourne le N° de compte tiers pour le dossier `societe_id` (spécifique à chaque dossier)."""
        cmap = self.get_compte_tiers_map()
        if societe_id is not None:
            key = str(int(societe_id))
            if key in cmap:
                return str(cmap.get(key) or "").strip()
            # Rétrocompatibilité : si aucune entrée par dossier n'existe encore, reprendre l'ancien champ unique
            # uniquement si le tiers appartient à ce dossier (ou est global sans autre dossier renseigné)
            legacy = str(getattr(self, "compte_tiers", None) or "").strip()
            if legacy and (self.societe_id == int(societe_id) or (self.societe_id is None and not cmap)):
                return legacy
            return ""
        return str(getattr(self, "compte_tiers", None) or "").strip()

    def set_compte_tiers(self, valeur, societe_id=None) -> None:
        """Enregistre le N° de compte tiers spécifiquement pour le dossier `societe_id`."""
        import json as _json
        val = str(valeur or "").strip()
        own_soc_id = getattr(self, "societe_id", None)
        if societe_id is not None:
            sid_int = int(societe_id)
            cmap = self.get_compte_tiers_map()
            # Préserver l'ancien compte sur son dossier d'origine si la map était encore vide
            legacy = str(getattr(self, "compte_tiers", None) or "").strip()
            if not cmap and legacy and own_soc_id is not None and int(own_soc_id) != sid_int:
                cmap[str(int(own_soc_id))] = legacy
            cmap[str(sid_int)] = val
            setattr(self, "comptes_tiers_par_societe", _json.dumps(cmap, ensure_ascii=False))
            if own_soc_id is None or int(own_soc_id) == sid_int:
                setattr(self, "compte_tiers", val or None)
        else:
            setattr(self, "compte_tiers", val or None)
    telephone = Column(String(20))
    email = Column(String(100))
    adresse = Column(String(500))
    rib = Column(String(64), nullable=True)                  # RIB bancaire (impression chèques / traites / virements)
    banque_beneficiaire = Column(String(120), nullable=True) # Banque du bénéficiaire (ordres de virement)
    notes = Column(String(1000))
    # TVA par défaut fournisseur (taux : 0.0 / 7.0 / 13.0 / 19.0)
    tva_defaut_taux   = Column(Float, nullable=True)
    # Régime TVA si taux = 0% : 'non_assujetti' | 'suspension' | 'exonere'
    # Régime TVA si taux > 0% : 'deductible' | 'non_deductible'
    tva_defaut_regime = Column(String(30), nullable=True)
    # Plafond d'encours client bloquant Sage 100 (0 / None = illimité)
    plafond_credit    = Column(Float, nullable=True, default=0.0)
    # Type d'achat par défaut fournisseur (ex: 'autres_locaux', 'frais_generaux', 'immobilisations'...)
    type_achat_defaut = Column(String(50), nullable=True)
    # Retenue à la source par défaut fournisseur
    rs_applicable     = Column(Boolean, default=False)
    rs_defaut_taux    = Column(Float, nullable=True)
    rs_defaut_code    = Column(Integer, nullable=True)
    # Type personne PP / PM & spécificités fiscales (Remarques 12, 13, 14)
    type_personne     = Column(String(10), default="PM") # 'PP' (Personne Physique) ou 'PM' (Personne Morale)
    date_naissance    = Column(Date, nullable=True)      # Date de naissance (pour PP avec CIN, requis TEJ)
    mf_code_tva       = Column(String(5), nullable=True) # Code TVA (A, B, D, N, P)
    mf_categorie      = Column(String(5), nullable=True) # Code Catégorie (M, P, C, etc.)
    mf_etablissement  = Column(String(5), default="000") # Code Établissement (000 par défaut)
    # Champs spécifiques Paie & IRPP (uniquement pour TypeTiers.SALARIE)
    salarie_societe_id     = Column(Integer, ForeignKey('societes.id'), nullable=True)  # Société employeur unique (salarié actif)
    matricule_cnss         = Column(String(30), nullable=True)
    cnss_immat_json        = Column(Text, nullable=True)  # Données enregistrées de la Demande d'Immatriculation CNSS (N45)
    poste_salarie          = Column(String(100), nullable=True)
    categorie_salarie      = Column(String(60), nullable=True)
    echelon_salarie        = Column(String(30), nullable=True)
    grille_salaire_id      = Column(Integer, nullable=True)
    date_dernier_echelon   = Column(Date, nullable=True)
    droit_conge_mensuel    = Column(Float, default=1.5, nullable=True)   # Droit congés payés / mois (ex: 1.5 j ou 2 j)
    solde_conge_initial    = Column(Float, default=0.0, nullable=True)   # Report antérieur de congés (jours)
    date_solde_conge_initial = Column(Date, nullable=True)               # Date de référence du report initial
    date_entree            = Column(Date, nullable=True)
    salarie_actif          = Column(Boolean, default=True, nullable=True)
    date_sortie            = Column(Date, nullable=True)
    mode_remuneration      = Column(String(20), default="MENSUEL", nullable=True)  # 'MENSUEL' | 'JOURNALIER' | 'HORAIRE'
    salaire_base           = Column(Float, default=0.0, nullable=True)
    prime_transport        = Column(Float, default=0.0, nullable=True)
    prime_presence         = Column(Float, default=0.0, nullable=True)
    prime_rendement        = Column(Float, default=0.0, nullable=True)
    prime_anciennete       = Column(Float, default=0.0, nullable=True)
    autres_primes          = Column(Float, default=0.0, nullable=True)
    chef_famille           = Column(Boolean, default=False, nullable=True)
    nb_enfants_charge      = Column(Integer, default=0, nullable=True)
    nb_enfants_etudiants   = Column(Integer, default=0, nullable=True)
    nb_enfants_handicapes  = Column(Integer, default=0, nullable=True)
    parents_charge         = Column(Integer, default=0, nullable=True)
    autres_deductions_irpp = Column(Float, default=0.0, nullable=True)
    created_at = Column(DateTime, default=datetime.now)
    
    # Relation vers la société propriétaire (dossier principal)
    societe = relationship("Societe", foreign_keys=[societe_id], back_populates="tiers")
    # Société employeur unique pour le rôle Salarié
    salarie_societe = relationship("Societe", foreign_keys=[salarie_societe_id])
    # Relations multi-dossiers (disponibilité par dossier)
    societes_associees = relationship("Societe", secondary=tiers_societes, backref="tiers_associes")

    @property
    def total_primes(self) -> float:
        """Somme des primes mensuelles permettant de passer du salaire de base au brut."""
        return round(
            float(getattr(self, "prime_transport", 0.0) or 0.0)
            + float(getattr(self, "prime_presence", 0.0) or 0.0)
            + float(getattr(self, "prime_rendement", 0.0) or 0.0)
            + float(getattr(self, "prime_anciennete", 0.0) or 0.0)
            + float(getattr(self, "autres_primes", 0.0) or 0.0),
            3,
        )

    @property
    def salaire_brut_mensuel(self) -> float:
        """Salaire brut mensuel de référence = équivalent mensuel du salaire de base + total des primes."""
        from utils_math import salaire_base_mensuel_equivalent
        base = float(getattr(self, "salaire_base", 0.0) or 0.0)
        mode = str(getattr(self, "mode_remuneration", None) or "MENSUEL")
        regime = "48h"
        try:
            soc_rel = self.__dict__.get("societe")
            if soc_rel is not None and getattr(soc_rel, "paie_regime_horaire", None):
                regime = str(soc_rel.paie_regime_horaire)
        except Exception:
            pass
        base_m = salaire_base_mensuel_equivalent(base, mode, regime_horaire=regime)
        return round(base_m + self.total_primes, 3)
    
    details_retenues = relationship("RetenueDetail", back_populates="tiers")
    factures_achat = relationship(
        "FactureAchat", 
        back_populates="tiers_fournisseur",
        foreign_keys="FactureAchat.fournisseur_tiers_id"
    )
    factures_vente = relationship(
        "FactureVente", 
        back_populates="tiers_client",
        foreign_keys="FactureVente.client_tiers_id"
    )


def tiers_role_filter(role: TypeTiers):
    """Retourne un filtre SQLAlchemy incluant les tiers dont le type principal OU un rôle cumulé correspond."""
    from sqlalchemy import or_
    if role == TypeTiers.FOURNISSEUR:
        return or_(Tiers.type_tiers == TypeTiers.FOURNISSEUR, Tiers.is_fournisseur == True)
    if role == TypeTiers.CLIENT:
        return or_(Tiers.type_tiers == TypeTiers.CLIENT, Tiers.is_client == True)
    if role == TypeTiers.SALARIE:
        return or_(Tiers.type_tiers == TypeTiers.SALARIE, Tiers.is_salarie == True)
    if role == TypeTiers.BAILLEUR:
        return or_(
            Tiers.type_tiers == TypeTiers.BAILLEUR,
            Tiers.is_bailleur == True,
            Tiers.rs_defaut_code.in_([4, 5, 11]),
        )
    return Tiers.type_tiers == role


def _norm_tiers_mf_root(v) -> str:
    import re as _re
    s = _re.sub(r"[^A-Z0-9]", "", str(v or "").upper())
    if not s or set(s) == {"0"}:
        return ""
    m = _re.match(r"^(\d{5,7})([A-Z])", s)
    if m:
        return f"{m.group(1).zfill(7)}{m.group(2)}"
    return s[:8] if len(s) >= 7 else ""


def _norm_tiers_cin(v) -> str:
    import re as _re
    d = _re.sub(r"\D", "", str(v or ""))
    if not d or set(d) == {"0"}:
        return ""
    return d.zfill(8) if len(d) in (7, 8) else ""


def _norm_tiers_nom(v) -> str:
    import re as _re
    import unicodedata as _ud
    s = _ud.normalize("NFKD", str(v or "")).encode("ascii", "ignore").decode("utf-8").lower()
    s = _re.sub(r"\b(ste|societe|sarl|suarl|sa|ets|etablissements)\b", " ", s)
    return _re.sub(r"[^a-z0-9]", "", s)


def find_existing_tiers(
    session,
    mf: str | None = None,
    cin: str | None = None,
    nom: str | None = None,
    matricule_cnss: str | None = None,
):
    """Recherche un tiers existant dans TOUTE la base (tous dossiers confondus) pour éviter les doublons.

    Priorité : Matricule fiscal (racine 7 chiffres + clé) → CIN (8 chiffres) → N° CNSS → Nom normalisé.
    Un tiers rattaché à un autre dossier est retourné : l'appelant doit ensuite l'associer au dossier
    courant via `associate_tiers_to_societe` au lieu de créer une nouvelle fiche.
    """
    import re as _re

    mf_root = _norm_tiers_mf_root(mf)
    cin_n = _norm_tiers_cin(cin)
    # Un « MF » de 7-8 chiffres purs est en réalité un CIN
    if mf_root and mf_root.isdigit() and not cin_n:
        cin_n = mf_root.zfill(8)
        mf_root = ""
    cnss_d = _re.sub(r"\D", "", matricule_cnss or "")
    if cnss_d and (set(cnss_d) == {"0"} or len(cnss_d) < 6):
        cnss_d = ""
    nom_n = _norm_tiers_nom(nom)

    if not (mf_root or cin_n or cnss_d or nom_n):
        return None

    candidats = session.query(Tiers).order_by(Tiers.id.asc()).all()
    if mf_root:
        for t in candidats:
            if _norm_tiers_mf_root(t.identifiant_fiscal) == mf_root:
                return t
    if cin_n:
        for t in candidats:
            if _norm_tiers_cin(t.cin) == cin_n:
                return t
            t_mf = _norm_tiers_mf_root(t.identifiant_fiscal)
            if t_mf and t_mf.isdigit() and t_mf.zfill(8) == cin_n:
                return t
    if cnss_d:
        for t in candidats:
            t_cnss = _re.sub(r"\D", "", str(getattr(t, "matricule_cnss", "") or ""))
            if t_cnss and (t_cnss == cnss_d or t_cnss.zfill(10) == cnss_d.zfill(10)):
                return t
    if nom_n and len(nom_n) >= 4:
        for t in candidats:
            if _norm_tiers_nom(t.nom) != nom_n:
                continue
            # Ne pas fusionner deux homonymes portant des identifiants différents
            t_mf = _norm_tiers_mf_root(t.identifiant_fiscal)
            t_cin = _norm_tiers_cin(t.cin)
            if mf_root and t_mf and t_mf != mf_root:
                continue
            if cin_n and t_cin and t_cin != cin_n:
                continue
            return t
    return None


def associate_tiers_to_societe(session, tiers, societe_id: int | None) -> None:
    """Rend un tiers existant disponible dans un dossier sans dupliquer la fiche."""
    if tiers is None or societe_id is None:
        return
    if tiers.societe_id is None or tiers.societe_id == societe_id:
        return
    soc_new = session.get(Societe, societe_id)
    if soc_new is not None and soc_new not in tiers.societes_associees:
        tiers.societes_associees.append(soc_new)
    soc_old = session.get(Societe, tiers.societe_id)
    if soc_old is not None and soc_old not in tiers.societes_associees:
        tiers.societes_associees.append(soc_old)


def tiers_roles_label(tiers, societe_id: int | None = None) -> str:
    """Retourne un libellé lisible des rôles d'un tiers en plaçant le type principal en premier
    (ex. 'Fournisseur / Client', 'Bailleur / Fournisseur', 'Salarié / Client').
    Si societe_id est fourni et que le tiers est salarié d'une autre société, le rôle Salarié est
    masqué pour cette société (il n'y intervient que comme Client / Fournisseur / Bailleur)."""
    tt = getattr(tiers, "type_tiers", None)
    rs_code = getattr(tiers, "rs_defaut_code", None)
    is_sal = bool(getattr(tiers, "is_salarie", False)) or tt == TypeTiers.SALARIE
    if is_sal and societe_id is not None:
        emp_soc_id = getattr(tiers, "salarie_societe_id", None) or getattr(tiers, "societe_id", None)
        if emp_soc_id is not None and emp_soc_id != societe_id:
            is_sal = False
    role_map = [
        (TypeTiers.FOURNISSEUR, "Fournisseur", bool(getattr(tiers, "is_fournisseur", False)) or tt == TypeTiers.FOURNISSEUR),
        (TypeTiers.CLIENT,      "Client",      bool(getattr(tiers, "is_client", False)) or tt == TypeTiers.CLIENT),
        (TypeTiers.SALARIE,     "Salarié",     is_sal),
        (TypeTiers.BAILLEUR,    "Bailleur",    bool(getattr(tiers, "is_bailleur", False)) or tt == TypeTiers.BAILLEUR or rs_code in (4, 5, 11)),
    ]
    principal_lbl: str | None = None
    others: list[str] = []
    for enum_val, lbl, active in role_map:
        if not active:
            continue
        if tt == enum_val:
            principal_lbl = lbl
        else:
            others.append(lbl)
    ordered = ([principal_lbl] if principal_lbl else []) + others
    if not ordered:
        return getattr(tt, "value", str(tt)) if tt else "—"
    return " / ".join(ordered)

# ==================== MODÈLE DROIT DE CONSOMMATION ====================

class DroitConsommation(Base):
    __tablename__ = 'droits_consommation'
    
    id = Column(Integer, primary_key=True)
    declaration_id = Column(Integer, ForeignKey('declarations_mensuelles.id'), nullable=False)
    
    tabac_quantite = Column(Float, default=0.0)
    tabac_taux = Column(Float, default=150.0)
    tabac_montant = Column(Float, default=0.0)
    
    alcool_quantite = Column(Float, default=0.0)
    alcool_taux = Column(Float, default=20.0)
    alcool_montant = Column(Float, default=0.0)
    
    biere_quantite = Column(Float, default=0.0)
    biere_taux = Column(Float, default=5.0)
    biere_montant = Column(Float, default=0.0)
    
    vin_quantite = Column(Float, default=0.0)
    vin_taux = Column(Float, default=3.0)
    vin_montant = Column(Float, default=0.0)
    
    energie_quantite = Column(Float, default=0.0)
    energie_taux = Column(Float, default=50.0)
    energie_montant = Column(Float, default=0.0)
    
    achats_locaux_base = Column(Float, default=0.0)
    achats_locaux_montant = Column(Float, default=0.0)
    achats_importes_base = Column(Float, default=0.0)
    achats_importes_montant = Column(Float, default=0.0)
    total_base_achats = Column(Float, default=0.0)
    total_montant_achats = Column(Float, default=0.0)
    
    report_mois_precedent = Column(Float, default=0.0)
    montants_recuperes = Column(Float, default=0.0)
    
    autres_produits = Column(String(2000), nullable=True)
    
    total_ventes_dc = Column(Float, default=0.0)
    total_achats_dc = Column(Float, default=0.0)
    dc_a_payer = Column(Float, default=0.0)
    reste_du = Column(Float, default=0.0)
    total_dc = Column(Float, default=0.0)
    
    date_creation = Column(DateTime, default=datetime.now)
    date_modification = Column(DateTime, default=datetime.now, onupdate=datetime.now)
    
    declaration = relationship("DeclarationMensuelle", back_populates="droit_consommation")
    
    def __repr__(self):
        return f"<DroitConsommation(id={self.id}, declaration_id={self.declaration_id})>"

# ==================== MODÈLE TIMBRE FISCAL ====================

class TimbreFiscal(Base):
    __tablename__ = 'timbre_fiscal'
    
    id = Column(Integer, primary_key=True)
    declaration_id = Column(Integer, ForeignKey('declarations_mensuelles.id'), nullable=False)
    numero_societe = Column(Integer, default=0)
    nature_piece = Column(String(200))
    nombre_pieces = Column(Integer, default=0)
    taxe_due = Column(Float, default=0.0)
    
    declaration = relationship("DeclarationMensuelle", back_populates="timbre_fiscal")



# ==================== MODÈLE TEJ SUBMISSION LOG ====================

class TejSubmissionLog(Base):
    """Historique des dépôts TEJ par déclaration."""
    __tablename__ = 'tej_submission_log'

    id = Column(Integer, primary_key=True)
    declaration_id = Column(Integer, ForeignKey('declarations_mensuelles.id'), nullable=False)
    societe_id = Column(Integer, ForeignKey('societes.id'), nullable=True)
    acte_depot = Column(Integer, default=0)        # 0=Initial, 1=Rectificatif, 2+...
    annee = Column(Integer, nullable=True)
    mois = Column(Integer, nullable=True)
    date_soumission = Column(DateTime, default=datetime.now)
    filepath = Column(String(500), nullable=True)   # Chemin complet du fichier XML
    filename = Column(String(100), nullable=True)   # Ex: 1917557M-2026-10-0.xml
    statut = Column(String(30), default='Généré')   # 'Généré' | 'Déposé sur TEJ' | 'Confirmé' | 'Rejeté'
    confirmation_num = Column(String(100), nullable=True)  # N° confirmation TEJ (saisi manuellement)
    nb_certificats = Column(Integer, default=0)
    total_rs = Column(Float, default=0.0)
    notes = Column(Text, nullable=True)
    xml_content = Column(Text, nullable=True)       # Copie archivée du contenu XML complet en base

    declaration = relationship("DeclarationMensuelle", back_populates="tej_submissions")

    def __repr__(self):
        acte_label = "Initial" if self.acte_depot == 0 else f"Rectificatif {self.acte_depot}"
        return f"<TejSubmissionLog(id={self.id}, decl={self.declaration_id}, acte={acte_label}, statut='{self.statut}')>"


# ==================== MODÈLE IRPP / IS & ACOMPTES PROVISIONNELS ====================

class DeclarationIrppIs(Base):
    """Déclaration annuelle IRPP (Personne Physique) ou IS (Personne Morale) + 3 Acomptes Provisionnels."""
    __tablename__ = 'declarations_irpp_is'
    __table_args__ = (
        UniqueConstraint('societe_id', 'annee', name='uq_irpp_is_societe_annee'),
    )

    id = Column(Integer, primary_key=True)
    societe_id = Column(Integer, ForeignKey('societes.id'), nullable=False, index=True)
    annee = Column(Integer, nullable=False)
    regime = Column(String(10), default='IS')  # 'IS' (PM) ou 'IRPP' (PP)

    # Données communes / IS
    benefice_fiscal = Column(Float, default=0.0)
    ca_ttc_local = Column(Float, default=0.0)
    ca_ttc_export = Column(Float, default=0.0)
    is_produits_fonciers = Column(Float, default=0.0, nullable=True)       # Loyers & revenus fonciers perçus (100% IS)
    is_produits_financiers = Column(Float, default=0.0, nullable=True)     # Intérêts & produits financiers (100% IS, RS 20%)
    is_dividendes_exoneres = Column(Float, default=0.0, nullable=True)     # Dividendes sociétés tunisiennes (Art. 48-III)
    is_produits_inclus_benefice = Column(Boolean, default=False, nullable=True)  # True si déjà dans benefice_fiscal
    taux_is = Column(Float, default=20.0)          # En % : 10, 15, 20, 25, 35...
    is_brut = Column(Float, default=0.0)
    minimum_impot = Column(Float, default=0.0)
    css_taux = Column(Float, default=3.0)          # CSS (%) : 0.5/1% (IRPP) ou 3%/4% (IS)
    css_montant = Column(Float, default=0.0)

    # Données spécifiques IRPP (PP)
    chef_famille = Column(Boolean, default=False)
    nb_enfants = Column(Integer, default=0)
    nb_enfants_etudiants = Column(Integer, default=0, nullable=True)
    nb_enfants_handicapes = Column(Integer, default=0, nullable=True)
    parents_charge = Column(Integer, default=0, nullable=True)
    frais_pro_auto = Column(Boolean, default=True)
    autres_deductions = Column(Float, default=0.0)
    # Revenus hors activité (Catégories IRPP Tunisie)
    rev_salaires_brut = Column(Float, default=0.0, nullable=True)
    rev_fonciers_brut = Column(Float, default=0.0, nullable=True)
    rev_pensions_brut = Column(Float, default=0.0, nullable=True)
    rev_capitaux_mob = Column(Float, default=0.0, nullable=True)
    rev_autres_hors_act = Column(Float, default=0.0, nullable=True)
    revenu_imposable = Column(Float, default=0.0)
    irpp_brut = Column(Float, default=0.0)

    # Acomptes provisionnels (3 × 30% de l'impôt N-1 hors CSS, Art. 51 Code IRPP/IS)
    dispense_1ere_annee = Column(Boolean, default=False, nullable=True)
    impot_n_minus_1 = Column(Float, default=0.0)
    acompte_1 = Column(Float, default=0.0)
    acompte_1_rs = Column(Float, default=0.0, nullable=True)
    acompte_1_date = Column(String(20), nullable=True)
    acompte_1_ref = Column(String(50), nullable=True)
    acompte_1_paye = Column(Boolean, default=False)
    acompte_2 = Column(Float, default=0.0)
    acompte_2_rs = Column(Float, default=0.0, nullable=True)
    acompte_2_date = Column(String(20), nullable=True)
    acompte_2_ref = Column(String(50), nullable=True)
    acompte_2_paye = Column(Boolean, default=False)
    acompte_3 = Column(Float, default=0.0)
    acompte_3_rs = Column(Float, default=0.0, nullable=True)
    acompte_3_date = Column(String(20), nullable=True)
    acompte_3_ref = Column(String(50), nullable=True)
    acompte_3_paye = Column(Boolean, default=False)

    # Imputations et liquidation
    rs_subies = Column(Float, default=0.0)
    credit_reporte = Column(Float, default=0.0)
    impot_du_total = Column(Float, default=0.0)    # max(impot_brut, minimum) + CSS
    solde_a_payer = Column(Float, default=0.0)
    credit_a_reporter = Column(Float, default=0.0)

    statut = Column(String(30), default='Brouillon')
    notes = Column(Text, nullable=True)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    societe = relationship("Societe")


# ==================== MODÈLE PAIE MENSUELLE ====================

class PaieMensuelle(Base):
    """Ligne de paie mensuelle d'un salarié, liée à la déclaration (RS salaires, TFP, FOPROLOS)."""
    __tablename__ = 'paies_mensuelles'

    id = Column(Integer, primary_key=True)
    declaration_id = Column(Integer, ForeignKey('declarations_mensuelles.id'), nullable=False, index=True)
    societe_id = Column(Integer, ForeignKey('societes.id'), nullable=False, index=True)
    tiers_id = Column(Integer, ForeignKey('tiers.id'), nullable=True)
    mois = Column(Integer, nullable=False)
    annee = Column(Integer, nullable=False)

    salarie_nom = Column(String(200), nullable=False)
    cin = Column(String(20), nullable=True)
    matricule_cnss = Column(String(50), nullable=True)

    salaire_base = Column(Float, default=0.0, nullable=True)
    mode_remuneration = Column(String(20), default="MENSUEL", nullable=True)  # 'MENSUEL' | 'JOURNALIER' | 'HORAIRE'
    taux_unitaire = Column(Float, default=0.0, nullable=True)        # Salaire mensuel / Taux journalier / Taux horaire de référence
    heures_travaillees = Column(Float, default=0.0, nullable=True)   # Heures normales travaillées (mode HORAIRE)
    base_jours = Column(Float, default=26.0, nullable=True)          # Base mensuelle (26 jrs = 48h, 22 jrs = 40h)
    jours_travailles = Column(Float, default=26.0, nullable=True)    # Pointage : jours travaillés
    jours_feries = Column(Float, default=0.0, nullable=True)         # Pointage : jours fériés payés
    jours_conges = Column(Float, default=0.0, nullable=True)         # Pointage : jours de congé payés
    jours_absences_payees = Column(Float, default=0.0, nullable=True)  # Absences exceptionnelles payées (mariage, circoncision, décès…)
    montant_conges = Column(Float, default=0.0, nullable=True)       # Rubrique dédiée : Indemnité de congés payés
    montant_absences_payees = Column(Float, default=0.0, nullable=True)  # Rubrique dédiée : Absences exceptionnelles payées
    solde_conge_anterieur = Column(Float, default=0.0, nullable=True)
    conge_acquis_mois = Column(Float, default=0.0, nullable=True)
    solde_conge_restant = Column(Float, default=0.0, nullable=True)
    heures_sup = Column(Float, default=0.0, nullable=True)           # Pointage : heures supplémentaires (75%)
    montant_heures_sup = Column(Float, default=0.0, nullable=True)   # Rémunération des heures supplémentaires
    type_paie = Column(String(30), default="MENSUEL", nullable=True) # 'MENSUEL' | '13E_MOIS' | '14E_MOIS' | 'PRIME_SUPP'
    prime_transport = Column(Float, default=0.0, nullable=True)
    prime_presence = Column(Float, default=0.0, nullable=True)
    prime_rendement = Column(Float, default=0.0, nullable=True)
    prime_anciennete = Column(Float, default=0.0, nullable=True)
    autres_primes = Column(Float, default=0.0, nullable=True)
    salaire_brut = Column(Float, default=0.0)
    taux_cnss = Column(Float, default=9.68)        # Part salariale CNSS (9.68% Tunisie)
    retenue_cnss = Column(Float, default=0.0)
    taux_cnss_patronale = Column(Float, default=17.07)  # Part patronale CNSS (+ AT)
    cnss_patronale = Column(Float, default=0.0)
    salaire_imposable = Column(Float, default=0.0)
    rs_irpp = Column(Float, default=0.0)           # Retenue à la source IRPP salaires
    css_salarie = Column(Float, default=0.0)       # Contribution Sociale de Solidarité (0.5%)
    net_a_payer = Column(Float, default=0.0)

    soumis_tfp = Column(Boolean, default=True)
    soumis_foprolos = Column(Boolean, default=True)
    chef_famille = Column(Boolean, default=False)
    nb_enfants = Column(Integer, default=0)
    nb_enfants_etudiants = Column(Integer, default=0, nullable=True)
    nb_enfants_handicapes = Column(Integer, default=0, nullable=True)
    parents_charge = Column(Integer, default=0, nullable=True)
    autres_deductions_irpp = Column(Float, default=0.0, nullable=True)
    notes = Column(String(300), nullable=True)
    est_cloturee = Column(Boolean, default=False)
    date_cloture = Column(DateTime, nullable=True)

    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    declaration = relationship("DeclarationMensuelle")
    societe = relationship("Societe")
    tiers = relationship("Tiers")


# ==================== MODÈLE ÉTAT DE RÉSULTAT COMPTABLE & FISCAL ====================

class EtatResultatAnnuel(Base):
    """Ajustements comptables et fiscaux annuels pour approcher le Résultat Comptable Réel & Fiscal."""
    __tablename__ = 'etats_resultat_annuels'
    __table_args__ = (
        UniqueConstraint('societe_id', 'annee', name='uq_etat_resultat_societe_annee'),
    )

    id = Column(Integer, primary_key=True)
    societe_id = Column(Integer, ForeignKey('societes.id'), nullable=False, index=True)
    annee = Column(Integer, nullable=False)

    # Options d'agrégation depuis les factures
    exclure_immobilisations = Column(Boolean, default=True)
    inclure_tva_non_ded = Column(Boolean, default=True)

    # Variation de stocks (603 / 713)
    stock_initial = Column(Float, default=0.0)
    stock_final = Column(Float, default=0.0)

    # Charges & produits hors factures TVA (Classes 61/62/65/68/75/78)
    autres_charges_exploitation = Column(Float, default=0.0)
    charges_financieres = Column(Float, default=0.0)
    produits_financiers = Column(Float, default=0.0)
    dotations_amortissements = Column(Float, default=0.0)
    dotations_provisions = Column(Float, default=0.0)
    reprises_provisions = Column(Float, default=0.0)
    autres_produits = Column(Float, default=0.0)
    plus_values_cession = Column(Float, default=0.0)
    impot_societes_manuel = Column(Float, default=0.0)
    reintegrer_especes_5000 = Column(Boolean, default=True)

    # Passage Résultat Comptable -> Résultat Fiscal
    reintegrations_fiscales = Column(Float, default=0.0)
    deductions_fiscales = Column(Float, default=0.0)
    deficits_reportables = Column(Float, default=0.0)
    ard_reportables = Column(Float, default=0.0)  # Amortissements Réputés Différés (report illimité, Art. 48)

    notes = Column(Text, nullable=True)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    societe = relationship("Societe")


# ==================== MODÈLE IMMOBILISATIONS & AMORTISSEMENTS ====================

class Immobilisation(Base):
    """Registre des immobilisations corporelles/incorporelles (Classe 2) et calcul des amortissements (681)."""
    __tablename__ = 'immobilisations'

    id = Column(Integer, primary_key=True)
    societe_id = Column(Integer, ForeignKey('societes.id'), nullable=False, index=True)
    facture_achat_id = Column(Integer, ForeignKey('factures_achat.id'), nullable=True)

    designation = Column(String(250), nullable=False)
    categorie = Column(String(100), default='Matériel & outillage')
    compte_sce = Column(String(20), default='223')
    date_acquisition = Column(String(20), nullable=False)       # YYYY-MM-DD
    date_cession = Column(String(20), nullable=True)            # YYYY-MM-DD (optionnel)
    prix_cession = Column(Float, default=0.0, nullable=True)    # Prix de cession HT (calcul plus/moins-value)

    valeur_origine = Column(Float, default=0.0)                 # Valeur HT d'acquisition
    taux_amortissement = Column(Float, default=15.0)            # En % (ex: 33.33, 20, 15, 10, 5)
    est_voiture_sup_9cv = Column(Boolean, default=False)        # Amortissement non déductible (Tunisie)
    is_actif = Column(Boolean, default=True)
    notes = Column(String(300), nullable=True)
    created_at = Column(DateTime, default=datetime.now)

    societe = relationship("Societe")


# ==================== MODÈLE CHARGES DIVERSES & FRAIS GÉNÉRAUX ====================

class ChargeDiverse(Base):
    """Frais généraux, charges financières et autres produits hors factures TVA (Classes 61/62/63/65/75)."""
    __tablename__ = 'charges_diverses'

    id = Column(Integer, primary_key=True)
    societe_id = Column(Integer, ForeignKey('societes.id'), nullable=False, index=True)
    annee = Column(Integer, nullable=False, index=True)
    mois = Column(Integer, nullable=False, default=1)
    date_operation = Column(String(20), nullable=False)         # YYYY-MM-DD

    type_flux = Column(String(30), default='CHARGE_EXPLOITATION')  # CHARGE_EXPLOITATION | CHARGE_FINANCIERE | PRODUIT
    categorie = Column(String(100), default='Assurances & Entretien')
    libelle = Column(String(250), nullable=False)
    montant = Column(Float, default=0.0)
    non_deductible_fiscal = Column(Boolean, default=False)      # Ex: Amendes & pénalités -> réintégration fiscale
    reference = Column(String(100), nullable=True)
    notes = Column(String(300), nullable=True)
    created_at = Column(DateTime, default=datetime.now)

    societe = relationship("Societe")


# ==================== MODÈLES IMPRESSION PAIEMENTS (CHÈQUES / TRAITES / VIREMENTS) ====================

class CpBanque(Base):
    """Banques utilisées pour les comptes et modèles d'impression de paiements."""
    __tablename__ = 'cp_banques'

    id = Column(Integer, primary_key=True)
    nom = Column(String(150), unique=True, nullable=False)
    code = Column(String(40), nullable=True)


class CpCompte(Base):
    """Comptes bancaires émetteurs rattachés à une société et une banque."""
    __tablename__ = 'cp_comptes'

    id = Column(Integer, primary_key=True)
    banque_id = Column(Integer, ForeignKey('cp_banques.id', ondelete='CASCADE'), nullable=False)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=True, index=True)
    numero = Column(String(80), nullable=False)
    titulaire = Column(String(200), nullable=False)
    rib = Column(String(64), nullable=True)
    agence = Column(String(150), nullable=True)
    actif = Column(Boolean, default=True)

    banque = relationship("CpBanque")
    societe = relationship("Societe")


class CpModele(Base):
    """Modèles de positionnement (en mm) pour chèques, traites et ordres de virement."""
    __tablename__ = 'cp_modeles'

    id = Column(Integer, primary_key=True)
    type = Column(String(20), nullable=False, index=True)  # 'cheque' | 'traite' | 'virement'
    nom = Column(String(200), nullable=False)
    banque_id = Column(Integer, ForeignKey('cp_banques.id', ondelete='SET NULL'), nullable=True)
    largeur_mm = Column(Float, nullable=False)
    hauteur_mm = Column(Float, nullable=False)
    champs_json = Column(Text, nullable=False)
    plafond = Column(Float, nullable=True)
    date_expiration = Column(String(30), nullable=True)
    fond_image = Column(String(300), nullable=True)
    par_defaut = Column(Boolean, default=False)

    banque = relationship("CpBanque")


class CpEchelonnement(Base):
    """Plans de paiements échelonnés (plusieurs chèques, traites ou virements)."""
    __tablename__ = 'cp_echelonnements'

    id = Column(Integer, primary_key=True)
    type = Column(String(20), nullable=False)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='SET NULL'), nullable=True, index=True)
    compte_id = Column(Integer, ForeignKey('cp_comptes.id', ondelete='SET NULL'), nullable=True)
    tiers_id = Column(Integer, ForeignKey('tiers.id', ondelete='SET NULL'), nullable=True)
    modele_id = Column(Integer, ForeignKey('cp_modeles.id', ondelete='SET NULL'), nullable=True)
    montant_total = Column(Float, nullable=False)
    nombre_echeances = Column(Integer, nullable=False)
    motif = Column(Text, nullable=True)
    lieu = Column(String(120), nullable=True)
    created_at = Column(String(40), nullable=True)


class CpDocument(Base):
    """Historique des chèques, traites et ordres de virement émis/imprimés (avec snapshots)."""
    __tablename__ = 'cp_documents'

    id = Column(Integer, primary_key=True)
    type = Column(String(20), nullable=False, index=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='SET NULL'), nullable=True, index=True)
    modele_id = Column(Integer, ForeignKey('cp_modeles.id', ondelete='SET NULL'), nullable=True)
    compte_id = Column(Integer, ForeignKey('cp_comptes.id', ondelete='SET NULL'), nullable=True)
    tiers_id = Column(Integer, ForeignKey('tiers.id', ondelete='SET NULL'), nullable=True)
    numero = Column(String(80), nullable=True)
    montant = Column(Float, nullable=False)
    montant_lettres = Column(Text, nullable=True)
    date_emission = Column(String(30), nullable=True)
    date_echeance = Column(String(30), nullable=True)
    lieu = Column(String(120), nullable=True)
    motif = Column(Text, nullable=True)
    statut = Column(String(30), default='imprime')
    donnees_json = Column(Text, nullable=True)
    lignes_json = Column(Text, nullable=True)
    date_impression = Column(String(40), nullable=True)
    created_at = Column(String(40), nullable=True)
    echelonnement_id = Column(Integer, ForeignKey('cp_echelonnements.id', ondelete='SET NULL'), nullable=True)
    numero_echeance = Column(Integer, nullable=True)
    total_echeances = Column(Integer, nullable=True)
    # Snapshots figés au moment de l'émission
    tiers_nom_snapshot = Column(String(200), nullable=True)
    tiers_rib_snapshot = Column(String(64), nullable=True)
    tiers_banque_beneficiaire_snapshot = Column(String(120), nullable=True)
    tiers_adresse_snapshot = Column(String(500), nullable=True)
    compte_numero_snapshot = Column(String(80), nullable=True)
    compte_titulaire_snapshot = Column(String(200), nullable=True)
    compte_rib_snapshot = Column(String(64), nullable=True)
    compte_agence_snapshot = Column(String(150), nullable=True)
    banque_nom_snapshot = Column(String(150), nullable=True)


class AuditTransaction(Base):
    """Journal des transactions utilisateurs (créations, modifications, suppressions, connexions, exports)."""
    __tablename__ = 'audit_transactions'

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime, default=datetime.now, nullable=False, index=True)
    user_id = Column(Integer, nullable=True, index=True)
    username = Column(String(100), nullable=True, index=True)
    user_full_name = Column(String(200), nullable=True)
    user_role = Column(String(50), nullable=True)
    action = Column(String(30), nullable=False, index=True)
    module = Column(String(80), nullable=False, index=True)
    table_name = Column(String(80), nullable=True)
    entity_id = Column(String(50), nullable=True)
    societe_id = Column(Integer, nullable=True, index=True)
    societe_nom = Column(String(200), nullable=True)
    summary = Column(String(500), nullable=False)
    details_json = Column(Text, nullable=True)
    machine_name = Column(String(120), nullable=True)


# ==================== GRILLES DE SALAIRES, CATÉGORIES, ÉCHELONS & AUGMENTATIONS ====================

class GrilleSalaire(Base):
    """Grille de salaires (convention collective ou grille interne) composée de catégories et échelons."""
    __tablename__ = 'grilles_salaires'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='SET NULL'), nullable=True, index=True)
    nom = Column(String(150), nullable=False)
    convention = Column(String(150), nullable=True)
    regime_horaire = Column(String(20), default='48h', nullable=True)  # '48h' | '40h'
    mode_remuneration = Column(String(20), default='MENSUEL', nullable=True)  # 'MENSUEL' | 'JOURNALIER' | 'HORAIRE'
    duree_avancement_mois = Column(Integer, default=24, nullable=False)  # Ancienneté par défaut (en mois) pour passer à l'échelon suivant
    date_effet = Column(Date, nullable=True)
    actif = Column(Boolean, default=True, nullable=False)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    lignes = relationship(
        "GrilleSalaireLigne",
        back_populates="grille",
        cascade="all, delete-orphan",
        order_by="GrilleSalaireLigne.categorie, GrilleSalaireLigne.echelon, GrilleSalaireLigne.id",
    )


class GrilleSalaireLigne(Base):
    """Ligne (Catégorie × Échelon) d'une grille de salaires avec salaire de base et primes de référence."""
    __tablename__ = 'grilles_salaires_lignes'

    id = Column(Integer, primary_key=True, autoincrement=True)
    grille_id = Column(Integer, ForeignKey('grilles_salaires.id', ondelete='CASCADE'), nullable=False, index=True)
    categorie = Column(String(60), nullable=False)
    echelon = Column(String(30), nullable=False)
    duree_mois_echelon = Column(Integer, nullable=True)  # Ancienneté spécifique (mois) dans cet échelon avant passage au suivant
    salaire_base = Column(Float, default=0.0, nullable=False)
    prime_transport = Column(Float, default=0.0, nullable=False)
    prime_presence = Column(Float, default=0.0, nullable=False)
    prime_rendement = Column(Float, default=0.0, nullable=False)
    prime_anciennete = Column(Float, default=0.0, nullable=False)
    autres_primes = Column(Float, default=0.0, nullable=False)
    notes = Column(String(250), nullable=True)

    grille = relationship("GrilleSalaire", back_populates="lignes")

    @property
    def total_primes(self) -> float:
        return round(
            float(getattr(self, "prime_transport", 0.0) or 0.0)
            + float(getattr(self, "prime_presence", 0.0) or 0.0)
            + float(getattr(self, "prime_rendement", 0.0) or 0.0)
            + float(getattr(self, "prime_anciennete", 0.0) or 0.0)
            + float(getattr(self, "autres_primes", 0.0) or 0.0),
            3,
        )

    @property
    def salaire_brut(self) -> float:
        return round(float(getattr(self, "salaire_base", 0.0) or 0.0) + self.total_primes, 3)


class GrilleSalaireVersion(Base):
    """Version datée d'une grille de salaires (permet d'historiser plusieurs revalorisations datées)."""
    __tablename__ = 'grilles_salaires_versions'

    id = Column(Integer, primary_key=True, autoincrement=True)
    grille_id = Column(Integer, ForeignKey('grilles_salaires.id', ondelete='CASCADE'), nullable=False, index=True)
    date_effet = Column(Date, nullable=False, index=True)
    mode_creation = Column(String(30), default='INITIAL', nullable=False)  # 'INITIAL' | 'POURCENTAGE' | 'MONTANT_FIXE' | 'MANUEL'
    taux_pourcentage = Column(Float, default=0.0, nullable=True)
    montant_ecart = Column(Float, default=0.0, nullable=True)
    motif = Column(String(250), nullable=True)
    valeurs_json = Column(Text, nullable=False, default='[]')  # [{"categorie": ..., "echelon": ..., "salaire_base": ...}]
    created_at = Column(DateTime, default=datetime.now)

    grille = relationship("GrilleSalaire")


class BaremePrimes(Base):
    """Barème daté des primes liées à une convention collective / grille (indépendant des augmentations de grille)."""
    __tablename__ = 'baremes_primes'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='SET NULL'), nullable=True, index=True)
    grille_salaire_id = Column(Integer, ForeignKey('grilles_salaires.id', ondelete='SET NULL'), nullable=True, index=True)
    convention = Column(String(150), nullable=True, index=True)
    date_effet = Column(Date, nullable=False, index=True)
    mode_augmentation = Column(String(30), default='MANUEL', nullable=False)  # 'INITIAL' | 'POURCENTAGE' | 'MONTANT_FIXE' | 'MANUEL'
    taux_pourcentage = Column(Float, default=0.0, nullable=True)
    prime_transport = Column(Float, default=0.0, nullable=False)
    prime_presence = Column(Float, default=0.0, nullable=False)
    prime_rendement = Column(Float, default=0.0, nullable=False)
    prime_anciennete = Column(Float, default=0.0, nullable=False)
    autres_primes = Column(Float, default=0.0, nullable=False)
    regimes_json = Column(Text, nullable=True)  # {"prime_transport": {"soumis_cnss": true, "imposable": true}, ...}
    motif = Column(String(250), nullable=True)
    created_at = Column(DateTime, default=datetime.now)

    grille = relationship("GrilleSalaire")

    @property
    def total_primes(self) -> float:
        return round(
            float(getattr(self, "prime_transport", 0.0) or 0.0)
            + float(getattr(self, "prime_presence", 0.0) or 0.0)
            + float(getattr(self, "prime_rendement", 0.0) or 0.0)
            + float(getattr(self, "prime_anciennete", 0.0) or 0.0)
            + float(getattr(self, "autres_primes", 0.0) or 0.0),
            3,
        )


class AugmentationSalariale(Base):
    """Historique des augmentations salariales, augmentations de primes et avancements d'échelon/catégorie."""
    __tablename__ = 'augmentations_salariales'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='SET NULL'), nullable=True, index=True)
    tiers_id = Column(Integer, ForeignKey('tiers.id', ondelete='CASCADE'), nullable=False, index=True)
    salarie_nom = Column(String(200), nullable=False)
    date_effet = Column(Date, nullable=False, index=True)
    # 'SALAIRE_BASE' | 'PRIMES' | 'GLOBALE' | 'AVANCEMENT_ECHELON' | 'GRILLE'
    type_augmentation = Column(String(40), nullable=False, default='SALAIRE_BASE')
    # 'POURCENTAGE' | 'MONTANT_FIXE' | 'VALEUR_CIBLE' | 'GRILLE'
    mode_calcul = Column(String(30), nullable=False, default='POURCENTAGE')
    taux_pourcentage = Column(Float, default=0.0, nullable=True)
    montant_ecart = Column(Float, default=0.0, nullable=True)
    ancienne_categorie = Column(String(60), nullable=True)
    nouvelle_categorie = Column(String(60), nullable=True)
    ancien_echelon = Column(String(30), nullable=True)
    nouvel_echelon = Column(String(30), nullable=True)
    ancien_salaire_base = Column(Float, default=0.0, nullable=True)
    nouveau_salaire_base = Column(Float, default=0.0, nullable=True)
    prime_cible = Column(String(40), nullable=True)
    ancienne_prime_val = Column(Float, default=0.0, nullable=True)
    nouvelle_prime_val = Column(Float, default=0.0, nullable=True)
    ancien_brut = Column(Float, default=0.0, nullable=True)
    nouveau_brut = Column(Float, default=0.0, nullable=True)
    motif = Column(String(300), nullable=True)
    created_at = Column(DateTime, default=datetime.now)

    tiers = relationship("Tiers")


class CongeAbsence(Base):
    """Congés annuels et absences exceptionnelles payées / non payées par salarié et période."""
    __tablename__ = 'conges_absences'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='SET NULL'), nullable=True, index=True)
    tiers_id = Column(Integer, ForeignKey('tiers.id', ondelete='CASCADE'), nullable=False, index=True)
    salarie_nom = Column(String(200), nullable=False)
    # 'CONGE_ANNUEL' | 'MARIAGE' | 'MARIAGE_ENFANT' | 'NAISSANCE' | 'CIRCONCISION'
    # | 'DECES_PROCHE' | 'DECES_FRERE_SOEUR' | 'AUTRE_ABSENCE_PAYEE' | 'ABSENCE_NON_PAYEE'
    type_absence = Column(String(40), nullable=False, default='CONGE_ANNUEL')
    date_debut = Column(Date, nullable=False, index=True)
    date_fin = Column(Date, nullable=False)
    nb_jours = Column(Float, nullable=False, default=1.0)
    est_payee = Column(Boolean, nullable=False, default=True)
    deduit_solde_conge = Column(Boolean, nullable=False, default=True)
    mois_paie = Column(Integer, nullable=False, index=True)
    annee_paie = Column(Integer, nullable=False, index=True)
    motif = Column(String(250), nullable=True)
    statut = Column(String(20), nullable=False, default='VALIDE')  # 'VALIDE' | 'ANNULE'
    created_at = Column(DateTime, default=datetime.now)

    tiers = relationship("Tiers")
    societe = relationship("Societe")


class DossierRecouvrement(Base):
    """Dossier de recouvrement amiable ou contentieux (Société ↔ Débiteur ↔ Société de recouvrement / Huissier / Maître)."""
    __tablename__ = 'dossiers_recouvrement'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    reference = Column(String(60), nullable=False, index=True)
    date_ouverture = Column(String(20), nullable=False)  # YYYY-MM-DD

    # Débiteur
    debiteur_tiers_id = Column(Integer, ForeignKey('tiers.id', ondelete='SET NULL'), nullable=True, index=True)
    debiteur_nom = Column(String(200), nullable=False)
    debiteur_mf = Column(String(50), nullable=True)
    debiteur_adresse = Column(String(300), nullable=True)
    debiteur_telephone = Column(String(50), nullable=True)
    debiteur_email = Column(String(120), nullable=True)

    # Intervenant externe principal : 'INTERNE' | 'SOCIETE_RECOUVREMENT' | 'HUISSIER' | 'AVOCAT'
    type_intervenant = Column(String(30), nullable=False, default='INTERNE')
    intervenant_tiers_id = Column(Integer, ForeignKey('tiers.id', ondelete='SET NULL'), nullable=True)
    intervenant_nom = Column(String(200), nullable=True)
    intervenant_qualite = Column(String(120), nullable=True)
    intervenant_adresse = Column(String(300), nullable=True)
    intervenant_telephone = Column(String(50), nullable=True)
    intervenant_email = Column(String(120), nullable=True)
    commission_pct = Column(Float, default=0.0, nullable=True)

    # Créance & montants
    facture_vente_ids_json = Column(Text, nullable=True)  # Liste JSON des IDs FactureVente liées
    traites_impayees_json = Column(Text, nullable=True)   # Liste JSON des traites impayées (N°, échéance, banque, motif rejet…)
    cheques_impayes_json = Column(Text, nullable=True)    # Liste JSON des chèques impayés (N° 7 chiffres, présentation, CNP/Papillon, ARP…)
    paiements_json = Column(Text, nullable=True)          # Liste JSON des paiements partiels/totaux, remises et annulations titre par titre
    echeancier_json = Column(Text, nullable=True)         # Liste JSON des échéances convenues (détection rupture d'accord)
    suivi_physique_json = Column(Text, nullable=True)     # JSON suivi physique : boîte, emplacement, mouvements sortie/retour signature
    remises_caisse_json = Column(Text, nullable=True)     # Liste JSON des remises en caisse (validation par agent + bordereau PDF)
    audit_log_json = Column(Text, nullable=True)          # Journal d'audit dédié des actions & corrections sur le dossier
    montant_principal = Column(Float, default=0.0, nullable=False)
    interets_retard = Column(Float, default=0.0, nullable=False)
    frais_recouvrement = Column(Float, default=0.0, nullable=False)
    remises_accordees = Column(Float, default=0.0, nullable=False)
    montant_recouvre = Column(Float, default=0.0, nullable=False)

    # Statut : 'AMIABLE' | 'MISE_EN_DEMEURE' | 'HUISSIER' | 'RECOUVREMENT_EXTERNE'
    #        | 'CONTENTIEUX' | 'PROTOCOLE' | 'RECOUVRE' | 'IRRECOUVRABLE'
    statut = Column(String(30), nullable=False, default='AMIABLE', index=True)
    date_derniere_action = Column(String(20), nullable=True)
    date_prochaine_echeance = Column(String(20), nullable=True)
    notes = Column(Text, nullable=True)

    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    societe = relationship("Societe")
    documents = relationship(
        "DocumentRecouvrement",
        back_populates="dossier",
        cascade="all, delete-orphan",
        order_by="DocumentRecouvrement.date_document, DocumentRecouvrement.id",
    )

    @property
    def montant_total_du(self) -> float:
        return round(
            float(getattr(self, "montant_principal", 0.0) or 0.0)
            + float(getattr(self, "interets_retard", 0.0) or 0.0)
            + float(getattr(self, "frais_recouvrement", 0.0) or 0.0),
            3,
        )

    @property
    def reste_a_recouvrer(self) -> float:
        return round(
            max(
                0.0,
                self.montant_total_du
                - float(getattr(self, "montant_recouvre", 0.0) or 0.0)
                - float(getattr(self, "remises_accordees", 0.0) or 0.0),
            ),
            3,
        )


class DocumentRecouvrement(Base):
    """Document ou échange officiel dans un dossier de recouvrement (relance, mise en demeure, exploit huissier, mandat Maître, bordereau…)."""
    __tablename__ = 'documents_recouvrement'

    id = Column(Integer, primary_key=True, autoincrement=True)
    dossier_id = Column(Integer, ForeignKey('dossiers_recouvrement.id', ondelete='CASCADE'), nullable=False, index=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    date_document = Column(String(20), nullable=False)  # YYYY-MM-DD
    # 'RELANCE_AMIABLE' | 'MISE_EN_DEMEURE' | 'SOMMATION_HUISSIER' | 'CONSTAT_HUISSIER'
    # | 'BORDEREAU_RECOUVREMENT' | 'MANDAT_AVOCAT' | 'PROTOCOLE_ACCORD'
    # | 'REQUETE_INJONCTION' | 'JUGEMENT' | 'QUITTANCE_SOLDE' | 'AUTRE'
    type_document = Column(String(40), nullable=False, default='RELANCE_AMIABLE')
    # 'SOCIETE' | 'DEBITEUR' | 'SOCIETE_RECOUVREMENT' | 'HUISSIER' | 'AVOCAT' | 'TRIBUNAL'
    emetteur = Column(String(30), nullable=False, default='SOCIETE')
    destinataire = Column(String(30), nullable=False, default='DEBITEUR')
    reference_piece = Column(String(120), nullable=True)
    objet = Column(String(300), nullable=False)
    montant_concerne = Column(Float, default=0.0, nullable=True)
    frais_acte = Column(Float, default=0.0, nullable=True)
    fichier_path = Column(Text, nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.now)

    dossier = relationship("DossierRecouvrement", back_populates="documents")


class CompteComptable(Base):
    """Compte du Plan Comptable SCE Tunisien (Classes 1 à 7) par société."""
    __tablename__ = 'comptes_comptables'
    __table_args__ = (
        UniqueConstraint('societe_id', 'numero', name='uq_compte_societe_numero'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    numero = Column(String(20), nullable=False, index=True)
    libelle = Column(String(200), nullable=False)
    classe = Column(Integer, nullable=False, index=True)  # 1..7
    # 'ACTIF' | 'PASSIF' | 'CAPITAUX' | 'CHARGE' | 'PRODUIT'
    nature = Column(String(20), nullable=False, default='ACTIF')
    actif = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.now)


class EcritureComptable(Base):
    """Pièce / Écriture comptable dans un journal (ACH, VTE, BQ, CA, PAIE, OD, AN)."""
    __tablename__ = 'ecritures_comptables'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    exercice = Column(Integer, nullable=False, index=True)
    journal_code = Column(String(12), nullable=False, default='OD', index=True)
    numero_piece = Column(String(60), nullable=True, index=True)
    date_ecriture = Column(String(20), nullable=False, index=True)  # YYYY-MM-DD
    libelle = Column(String(300), nullable=False)
    # 'MANUEL' | 'FACTURE_VENTE' | 'FACTURE_ACHAT' | 'PAIE' | 'AMORTISSEMENT' | 'REGLEMENT'
    source_type = Column(String(30), nullable=False, default='MANUEL', index=True)
    source_id = Column(Integer, nullable=True, index=True)
    statut = Column(String(20), nullable=False, default='VALIDE')  # 'BROUILLON' | 'VALIDE'
    created_at = Column(DateTime, default=datetime.now)

    lignes = relationship(
        "LigneEcritureComptable",
        back_populates="ecriture",
        cascade="all, delete-orphan",
        order_by="LigneEcritureComptable.id",
    )


class LigneEcritureComptable(Base):
    """Ligne Débit / Crédit d'une écriture comptable (avec support lettrage Grand Livre)."""
    __tablename__ = 'lignes_ecritures_comptables'

    id = Column(Integer, primary_key=True, autoincrement=True)
    ecriture_id = Column(Integer, ForeignKey('ecritures_comptables.id', ondelete='CASCADE'), nullable=False, index=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    compte_numero = Column(String(20), nullable=False, index=True)
    compte_libelle = Column(String(200), nullable=True)
    tiers_nom = Column(String(200), nullable=True)
    libelle = Column(String(300), nullable=True)
    debit = Column(Float, nullable=False, default=0.0)
    credit = Column(Float, nullable=False, default=0.0)
    lettrage = Column(String(20), nullable=True, index=True)
    rapproche_banque = Column(Boolean, nullable=False, default=False)
    date_rapprochement = Column(String(20), nullable=True)

    ecriture = relationship("EcritureComptable", back_populates="lignes")


class ClotureComptable(Base):
    """Trace et verrouille la clôture comptable d'un exercice (génération des À-Nouveaux N+1)."""
    __tablename__ = 'clotures_comptables'
    __table_args__ = (
        UniqueConstraint('societe_id', 'exercice', name='uq_cloture_societe_exercice'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    exercice = Column(Integer, nullable=False, index=True)
    date_cloture = Column(String(20), nullable=False)
    resultat_net = Column(Float, nullable=False, default=0.0)
    cloture_par = Column(String(120), nullable=True)
    created_at = Column(DateTime, default=datetime.now)


# =============================================================================
# PACK GESTION COMMERCIALE, STOCK & PRODUCTION (v2 — PME Tunisie)
# =============================================================================

class DepotStock(Base):
    """Dépôt / Magasin / Atelier de stockage (multi-dépôts par société)."""
    __tablename__ = 'depots_stock'
    __table_args__ = (
        UniqueConstraint('societe_id', 'code', name='uq_depot_societe_code'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    code = Column(String(30), nullable=False, index=True)
    nom = Column(String(150), nullable=False)
    type_depot = Column(String(30), nullable=False, default='MAGASIN')  # MAGASIN | ATELIER | ENTREPOT | SHOWROOM | SIEGE
    adresse = Column(String(250), nullable=True)
    ville = Column(String(100), nullable=True)
    code_postal = Column(String(20), nullable=True)
    telephone = Column(String(40), nullable=True)
    email = Column(String(150), nullable=True)
    responsable = Column(String(120), nullable=True)
    matricule_fiscal_etab = Column(String(60), nullable=True)
    horaires = Column(String(150), nullable=True)
    notes = Column(Text, nullable=True)
    est_defaut = Column(Boolean, nullable=False, default=False)
    actif = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.now)


class FamilleArticle(Base):
    """Famille (`parent_id=None`) ou Sous-Famille (`parent_id=famille.id`) d'articles avec config TVA/FODEC héritée."""
    __tablename__ = 'familles_articles'
    __table_args__ = (
        UniqueConstraint('societe_id', 'code', name='uq_famille_article_soc_code'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    parent_id = Column(Integer, ForeignKey('familles_articles.id', ondelete='CASCADE'), nullable=True, index=True)
    code = Column(String(40), nullable=False, index=True)
    nom = Column(String(150), nullable=False)
    description = Column(Text, nullable=True)
    taux_tva_defaut = Column(Float, nullable=False, default=19.0)
    soumis_fodec_defaut = Column(Boolean, nullable=False, default=False)
    taux_fodec_defaut = Column(Float, nullable=False, default=1.0)
    compte_achat_sce_defaut = Column(String(20), nullable=False, default='607000')
    compte_vente_sce_defaut = Column(String(20), nullable=False, default='707000')
    compte_stock_sce_defaut = Column(String(20), nullable=False, default='370000')
    methode_valorisation_defaut = Column(String(12), nullable=False, default='CMUP')  # CMUP | FIFO | LIFO
    couleur_pos = Column(String(16), nullable=True, default='#0284C7')
    actif = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.now)


class Article(Base):
    """Fiche Article / Produit / Service enrichie (Famille/Sous-Famille, Image, Description, Workflow)."""
    __tablename__ = 'articles'
    __table_args__ = (
        UniqueConstraint('societe_id', 'reference', name='uq_article_societe_ref'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    famille_id = Column(Integer, ForeignKey('familles_articles.id', ondelete='SET NULL'), nullable=True, index=True)
    sous_famille_id = Column(Integer, ForeignKey('familles_articles.id', ondelete='SET NULL'), nullable=True, index=True)
    reference = Column(String(60), nullable=False, index=True)
    code_barres = Column(String(60), nullable=True, index=True)
    designation = Column(String(250), nullable=False)
    description_detaillee = Column(Text, nullable=True)
    image_path = Column(String(500), nullable=True)
    marque = Column(String(100), nullable=True)
    emplacement_depot = Column(String(80), nullable=True)
    poids_kg = Column(Float, nullable=False, default=0.0)
    conditionnement_colis = Column(Float, nullable=False, default=1.0)
    garantie_mois = Column(Integer, nullable=False, default=0)
    notes_internes = Column(Text, nullable=True)
    categorie = Column(String(100), nullable=True, default='Général')
    unite = Column(String(20), nullable=False, default='PCE')
    # Workflow d'approvisionnement : 'ACHAT' (négoce/MP) | 'PRODUCTION' (fabriqué via BOM/OF) | 'SERVICE' (sans stock)
    type_article = Column(String(20), nullable=False, default='ACHAT', index=True)
    prix_achat_ht = Column(Float, nullable=False, default=0.0)
    prix_vente_ht = Column(Float, nullable=False, default=0.0)
    prix_vente_gros_ht = Column(Float, nullable=False, default=0.0)
    taux_tva = Column(Float, nullable=False, default=19.0)
    soumis_fodec = Column(Boolean, nullable=False, default=False)
    taux_fodec = Column(Float, nullable=False, default=1.0)
    compte_achat_sce = Column(String(20), nullable=False, default='607000')
    compte_vente_sce = Column(String(20), nullable=False, default='707000')
    compte_stock_sce = Column(String(20), nullable=False, default='370000')
    stock_min = Column(Float, nullable=False, default=0.0)
    stock_max = Column(Float, nullable=False, default=0.0)
    cump = Column(Float, nullable=False, default=0.0)
    methode_valorisation = Column(String(12), nullable=False, default='CMUP')  # CMUP | FIFO | LIFO
    fournisseur_defaut_tiers_id = Column(Integer, ForeignKey('tiers.id', ondelete='SET NULL'), nullable=True)
    delai_appro_jours = Column(Integer, nullable=False, default=0)
    est_gere_par_lot = Column(Boolean, nullable=False, default=False)
    actif = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.now)


class StockDepot(Base):
    """Niveau de stock physique, réservé et CUMP par couple (Article, Dépôt)."""
    __tablename__ = 'stocks_depots'
    __table_args__ = (
        UniqueConstraint('societe_id', 'article_id', 'depot_id', name='uq_stock_soc_art_dep'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    article_id = Column(Integer, ForeignKey('articles.id', ondelete='CASCADE'), nullable=False, index=True)
    depot_id = Column(Integer, ForeignKey('depots_stock.id', ondelete='CASCADE'), nullable=False, index=True)
    stock_physique = Column(Float, nullable=False, default=0.0)
    stock_reserve = Column(Float, nullable=False, default=0.0)
    cump_depot = Column(Float, nullable=False, default=0.0)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    @property
    def stock_disponible(self) -> float:
        phys = float(getattr(self, "stock_physique", 0.0) or 0.0)
        res = float(getattr(self, "stock_reserve", 0.0) or 0.0)
        return round(phys - res, 4)


class NomenclatureLigne(Base):
    """Ligne de nomenclature / recette de fabrication (BOM multi-niveaux)."""
    __tablename__ = 'nomenclatures_lignes'
    __table_args__ = (
        UniqueConstraint('societe_id', 'produit_fini_id', 'composant_id', name='uq_bom_pf_comp'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    produit_fini_id = Column(Integer, ForeignKey('articles.id', ondelete='CASCADE'), nullable=False, index=True)
    composant_id = Column(Integer, ForeignKey('articles.id', ondelete='CASCADE'), nullable=False, index=True)
    quantite_requise = Column(Float, nullable=False, default=1.0)
    taux_perte_pct = Column(Float, nullable=False, default=0.0)
    ordre = Column(Integer, nullable=False, default=1)


class DocumentCommercial(Base):
    """Document commercial unifié Vente/Achat (Devis, BC, BL/BR, Facture, Avoir) relié à la Déclaration DGI."""
    __tablename__ = 'documents_commerciaux'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    sens = Column(String(12), nullable=False, default='VENTE', index=True)       # VENTE | ACHAT
    type_doc = Column(String(16), nullable=False, default='DEVIS', index=True)   # DEVIS | BC | BL | BR | FACTURE | AVOIR
    numero = Column(String(60), nullable=False, index=True)
    date_doc = Column(String(20), nullable=False, index=True)                    # YYYY-MM-DD
    date_validite = Column(String(20), nullable=True)
    date_echeance = Column(String(20), nullable=True)
    date_livraison_souhaitee = Column(String(20), nullable=True)
    date_livraison_planifiee = Column(String(20), nullable=True)
    date_livraison_effective = Column(String(20), nullable=True)
    chauffeur_nom = Column(String(120), nullable=True)
    camion_immatriculation = Column(String(60), nullable=True)
    adresse_livraison = Column(String(300), nullable=True)
    exercice = Column(Integer, nullable=False, index=True)
    depot_id = Column(Integer, ForeignKey('depots_stock.id', ondelete='SET NULL'), nullable=True)
    commercial_id = Column(Integer, ForeignKey('commerciaux.id', ondelete='SET NULL'), nullable=True, index=True)
    tiers_id = Column(Integer, ForeignKey('tiers.id', ondelete='SET NULL'), nullable=True, index=True)
    tiers_nom = Column(String(200), nullable=False, default='')
    tiers_mf = Column(String(60), nullable=True)
    # BROUILLON | VALIDE | PARTIEL | TRANSFORME | ANNULE
    statut = Column(String(20), nullable=False, default='BROUILLON', index=True)
    source_doc_id = Column(Integer, ForeignKey('documents_commerciaux.id', ondelete='SET NULL'), nullable=True)
    source_doc_ids_json = Column(Text, nullable=True)  # Pour facturation groupée Multi-BL / Multi-BR -> 1 Facture
    stock_mouvemente = Column(Boolean, nullable=False, default=False)
    type_avoir = Column(String(20), nullable=True)  # RETOUR_STOCK | FINANCIER
    # Fiscalité Tunisie : LOCAL | EXPORT | SUSPENSION
    regime_tva = Column(String(20), nullable=False, default='LOCAL')
    num_autorisation_suspension = Column(String(80), nullable=True)
    date_autorisation_suspension = Column(String(20), nullable=True)
    date_expiration_suspension = Column(String(20), nullable=True)
    suspension_tiers_id = Column(Integer, ForeignKey('suspensions_tiers.id', ondelete='SET NULL'), nullable=True, index=True)
    suspend_tva = Column(Boolean, nullable=False, default=False)
    suspend_fodec = Column(Boolean, nullable=False, default=False)
    total_brut_ht = Column(Float, nullable=False, default=0.0)
    total_remise = Column(Float, nullable=False, default=0.0)
    total_ht = Column(Float, nullable=False, default=0.0)
    total_fodec = Column(Float, nullable=False, default=0.0)
    total_tva = Column(Float, nullable=False, default=0.0)
    timbre = Column(Float, nullable=False, default=0.0)
    total_ttc = Column(Float, nullable=False, default=0.0)
    montant_rs = Column(Float, nullable=False, default=0.0)
    net_a_payer = Column(Float, nullable=False, default=0.0)
    montant_paye = Column(Float, nullable=False, default=0.0)
    marge_estimee_ht = Column(Float, nullable=False, default=0.0)
    notes = Column(Text, nullable=True)
    # Ponts natifs vers le module Déclaration DGI
    facture_vente_id = Column(Integer, ForeignKey('factures_vente.id', ondelete='SET NULL'), nullable=True, index=True)
    facture_achat_id = Column(Integer, ForeignKey('factures_achat.id', ondelete='SET NULL'), nullable=True, index=True)
    declaration_id = Column(Integer, ForeignKey('declarations_mensuelles.id', ondelete='SET NULL'), nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)

    lignes = relationship(
        "LigneDocumentCommercial",
        back_populates="document",
        cascade="all, delete-orphan",
        order_by="LigneDocumentCommercial.ordre, LigneDocumentCommercial.id",
    )


class LigneDocumentCommercial(Base):
    """Ligne détaillée d'un document commercial (suivi commandé / livré / facturé + CUMP figé)."""
    __tablename__ = 'lignes_documents_commerciaux'

    id = Column(Integer, primary_key=True, autoincrement=True)
    document_id = Column(Integer, ForeignKey('documents_commerciaux.id', ondelete='CASCADE'), nullable=False, index=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    ordre = Column(Integer, nullable=False, default=1)
    article_id = Column(Integer, ForeignKey('articles.id', ondelete='SET NULL'), nullable=True, index=True)
    reference = Column(String(60), nullable=True)
    designation = Column(String(300), nullable=False)
    unite = Column(String(20), nullable=False, default='PCE')
    quantite = Column(Float, nullable=False, default=1.0)
    quantite_livree = Column(Float, nullable=False, default=0.0)
    quantite_facturee = Column(Float, nullable=False, default=0.0)
    prix_unitaire_ht = Column(Float, nullable=False, default=0.0)
    remise_pct = Column(Float, nullable=False, default=0.0)
    taux_tva = Column(Float, nullable=False, default=19.0)
    taux_fodec = Column(Float, nullable=False, default=0.0)
    tva_non_deductible = Column(Boolean, nullable=False, default=False)
    cout_cump_unitaire = Column(Float, nullable=False, default=0.0)
    total_ht = Column(Float, nullable=False, default=0.0)
    total_fodec = Column(Float, nullable=False, default=0.0)
    total_tva = Column(Float, nullable=False, default=0.0)
    total_ttc = Column(Float, nullable=False, default=0.0)
    numero_lot = Column(String(60), nullable=True)
    pieces_jointes_json = Column(Text, nullable=True)  # [{"nom": str, "chemin": str}]

    document = relationship("DocumentCommercial", back_populates="lignes")


class ReglementCommercial(Base):
    """Règlement commercial (partiel, multi-moyens, groupé ou acompte) aligné DGI / TEJ / Trésorerie."""
    __tablename__ = 'reglements_commerciaux'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    sens = Column(String(16), nullable=False, default='CLIENT', index=True)  # CLIENT | FOURNISSEUR
    tiers_id = Column(Integer, ForeignKey('tiers.id', ondelete='SET NULL'), nullable=True, index=True)
    tiers_nom = Column(String(200), nullable=True)
    date_reglement = Column(String(20), nullable=False, index=True)
    mode_paiement = Column(String(40), nullable=False, default='Virement')
    reference = Column(String(80), nullable=True)
    banque = Column(String(100), nullable=True)
    date_echeance = Column(String(20), nullable=True)
    montant_brut = Column(Float, nullable=False, default=0.0)
    montant_rs = Column(Float, nullable=False, default=0.0)
    montant_net = Column(Float, nullable=False, default=0.0)
    est_acompte = Column(Boolean, nullable=False, default=False)
    imputations_json = Column(Text, nullable=True)  # [{"document_id": int, "montant": float}]
    moyen_paiement_id = Column(Integer, nullable=True)
    retenue_detail_id = Column(Integer, ForeignKey('retenue_details.id', ondelete='SET NULL'), nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.now)


class OrdreFabrication(Base):
    """Ordre de Fabrication (OF) pour articles de type PRODUCTION avec coût de revient complet."""
    __tablename__ = 'ordres_fabrication'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    numero = Column(String(60), nullable=False, index=True)
    article_pf_id = Column(Integer, ForeignKey('articles.id', ondelete='CASCADE'), nullable=False, index=True)
    depot_mp_id = Column(Integer, ForeignKey('depots_stock.id', ondelete='SET NULL'), nullable=True)
    depot_pf_id = Column(Integer, ForeignKey('depots_stock.id', ondelete='SET NULL'), nullable=True)
    quantite_prevue = Column(Float, nullable=False, default=1.0)
    quantite_produite = Column(Float, nullable=False, default=0.0)
    quantite_rebut = Column(Float, nullable=False, default=0.0)
    date_lancement = Column(String(20), nullable=False, index=True)
    date_prevue = Column(String(20), nullable=True)
    date_cloture = Column(String(20), nullable=True)
    # PLANIFIE | EN_ATTENTE_MP | EN_COURS | TERMINE | ANNULE
    statut = Column(String(20), nullable=False, default='PLANIFIE', index=True)
    document_vente_source_id = Column(Integer, ForeignKey('documents_commerciaux.id', ondelete='SET NULL'), nullable=True)
    cout_matieres = Column(Float, nullable=False, default=0.0)
    heures_mo = Column(Float, nullable=False, default=0.0)
    taux_horaire_mo = Column(Float, nullable=False, default=0.0)
    frais_atelier = Column(Float, nullable=False, default=0.0)
    cout_total = Column(Float, nullable=False, default=0.0)
    cout_unitaire_revient = Column(Float, nullable=False, default=0.0)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.now)

    lignes = relationship(
        "LigneOrdreFabrication",
        back_populates="ordre_fabrication",
        cascade="all, delete-orphan",
        order_by="LigneOrdreFabrication.id",
    )


class LigneOrdreFabrication(Base):
    """Consommation matières premières / composants d'un Ordre de Fabrication."""
    __tablename__ = 'lignes_ordres_fabrication'

    id = Column(Integer, primary_key=True, autoincrement=True)
    ordre_fabrication_id = Column(Integer, ForeignKey('ordres_fabrication.id', ondelete='CASCADE'), nullable=False, index=True)
    article_mp_id = Column(Integer, ForeignKey('articles.id', ondelete='CASCADE'), nullable=False, index=True)
    quantite_theorique = Column(Float, nullable=False, default=0.0)
    quantite_consommee = Column(Float, nullable=False, default=0.0)
    cout_unitaire_cump = Column(Float, nullable=False, default=0.0)
    ecart_quantite = Column(Float, nullable=False, default=0.0)

    ordre_fabrication = relationship("OrdreFabrication", back_populates="lignes")


class MouvementStock(Base):
    """Journal chronologique valorisé (CUMP) de tous les mouvements de stock."""
    __tablename__ = 'mouvements_stock'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    depot_id = Column(Integer, ForeignKey('depots_stock.id', ondelete='CASCADE'), nullable=False, index=True)
    article_id = Column(Integer, ForeignKey('articles.id', ondelete='CASCADE'), nullable=False, index=True)
    date_mvt = Column(String(20), nullable=False, index=True)
    # ENTREE_ACHAT | SORTIE_VENTE | AVOIR_CLIENT | AVOIR_FOURNISSEUR | SORTIE_PROD_MP | ENTREE_PROD_PF | TRANSFERT_SORTIE | TRANSFERT_ENTREE | INVENTAIRE
    type_mvt = Column(String(30), nullable=False, index=True)
    quantite = Column(Float, nullable=False, default=0.0)  # Signée (+ entrée / - sortie)
    cout_unitaire = Column(Float, nullable=False, default=0.0)
    valeur_totale = Column(Float, nullable=False, default=0.0)
    stock_apres = Column(Float, nullable=False, default=0.0)
    cump_apres = Column(Float, nullable=False, default=0.0)
    numero_lot = Column(String(60), nullable=True)
    date_peremption = Column(String(20), nullable=True)
    document_id = Column(Integer, ForeignKey('documents_commerciaux.id', ondelete='SET NULL'), nullable=True, index=True)
    ordre_fabrication_id = Column(Integer, ForeignKey('ordres_fabrication.id', ondelete='SET NULL'), nullable=True, index=True)
    commentaire = Column(String(300), nullable=True)
    created_at = Column(DateTime, default=datetime.now)


class CoucheStock(Base):
    """Couche d'entrée de stock pour valorisation exacte FIFO (PEPS) et LIFO (DEPS) par dépôt."""
    __tablename__ = 'couches_stock'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    depot_id = Column(Integer, ForeignKey('depots_stock.id', ondelete='CASCADE'), nullable=False, index=True)
    article_id = Column(Integer, ForeignKey('articles.id', ondelete='CASCADE'), nullable=False, index=True)
    date_entree = Column(String(20), nullable=False, index=True)
    quantite_initiale = Column(Float, nullable=False, default=0.0)
    quantite_restante = Column(Float, nullable=False, default=0.0)
    cout_unitaire = Column(Float, nullable=False, default=0.0)
    numero_lot = Column(String(60), nullable=True)
    date_peremption = Column(String(20), nullable=True)
    mouvement_entree_id = Column(Integer, ForeignKey('mouvements_stock.id', ondelete='SET NULL'), nullable=True)
    created_at = Column(DateTime, default=datetime.now)


class BonTransfert(Base):
    """Bon de Transfert Inter-Magasins multi-articles (Brouillon -> Expédié / En transit -> Réceptionné)."""
    __tablename__ = 'bons_transfert'
    __table_args__ = (
        UniqueConstraint('societe_id', 'numero', name='uq_bon_transfert_soc_num'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    numero = Column(String(60), nullable=False, index=True)  # ex. BT-2026-00001
    exercice = Column(Integer, nullable=False, index=True)
    date_transfert = Column(String(20), nullable=False, index=True)
    date_expedition = Column(String(20), nullable=True)
    date_reception = Column(String(20), nullable=True)
    depot_source_id = Column(Integer, ForeignKey('depots_stock.id', ondelete='CASCADE'), nullable=False, index=True)
    depot_dest_id = Column(Integer, ForeignKey('depots_stock.id', ondelete='CASCADE'), nullable=False, index=True)
    # BROUILLON | EXPEDIE | RECEPTIONNE | ANNULE
    statut = Column(String(20), nullable=False, default='BROUILLON', index=True)
    transporteur = Column(String(150), nullable=True)
    immatriculation = Column(String(60), nullable=True)
    expediteur = Column(String(120), nullable=True)
    receptionnaire = Column(String(120), nullable=True)
    motif = Column(String(250), nullable=True)
    notes = Column(Text, nullable=True)
    valeur_totale = Column(Float, nullable=False, default=0.0)
    created_at = Column(DateTime, default=datetime.now)

    lignes = relationship(
        "LigneBonTransfert",
        back_populates="bon",
        cascade="all, delete-orphan",
        order_by="LigneBonTransfert.ordre",
    )


class LigneBonTransfert(Base):
    """Ligne d'article d'un Bon de Transfert Inter-Magasins."""
    __tablename__ = 'lignes_bons_transfert'

    id = Column(Integer, primary_key=True, autoincrement=True)
    bon_transfert_id = Column(Integer, ForeignKey('bons_transfert.id', ondelete='CASCADE'), nullable=False, index=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    ordre = Column(Integer, nullable=False, default=1)
    article_id = Column(Integer, ForeignKey('articles.id', ondelete='CASCADE'), nullable=False, index=True)
    reference = Column(String(60), nullable=True)
    designation = Column(String(250), nullable=False)
    unite = Column(String(20), nullable=False, default='PCE')
    quantite_demandee = Column(Float, nullable=False, default=0.0)
    quantite_expediee = Column(Float, nullable=False, default=0.0)
    quantite_recue = Column(Float, nullable=False, default=0.0)
    cout_unitaire = Column(Float, nullable=False, default=0.0)
    valeur_totale = Column(Float, nullable=False, default=0.0)
    numero_lot = Column(String(60), nullable=True)
    commentaire = Column(String(250), nullable=True)

    bon = relationship("BonTransfert", back_populates="lignes")


class SuspensionTiers(Base):
    """Attestation / Autorisation de Suspension de TVA et/ou FODEC d'un Tiers (DGI Tunisie) avec gestion de validité et pièce jointe."""
    __tablename__ = 'suspensions_tiers'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    tiers_id = Column(Integer, ForeignKey('tiers.id', ondelete='CASCADE'), nullable=False, index=True)
    numero_autorisation = Column(String(100), nullable=False, index=True)
    # GENERALE (annuelle) | PONCTUELLE (bon de commande visé) | EXPORT
    type_exoneration = Column(String(30), nullable=False, default='GENERALE')
    date_delivrance = Column(String(20), nullable=False)
    date_debut = Column(String(20), nullable=False)
    date_expiration = Column(String(20), nullable=False, index=True)
    suspend_tva = Column(Boolean, nullable=False, default=True)
    suspend_fodec = Column(Boolean, nullable=False, default=True)
    plafond_ht = Column(Float, nullable=True)
    bureau_controle = Column(String(150), nullable=True)
    document_path = Column(String(500), nullable=True)
    document_nom = Column(String(200), nullable=True)
    actif = Column(Boolean, nullable=False, default=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.now)



class DemandeModificationBC(Base):
    """Demande d'autorisation du Commercial au Responsable Production pour modifier un BC ayant déjà des OF lancés."""
    __tablename__ = 'demandes_modif_bc'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    bc_document_id = Column(Integer, ForeignKey('documents_commerciaux.id', ondelete='CASCADE'), nullable=False, index=True)
    of_ids_json = Column(Text, nullable=True)
    demandeur_nom = Column(String(120), nullable=False)
    date_demande = Column(String(30), nullable=False)
    motif_modification = Column(String(300), nullable=False)
    detail_modification = Column(Text, nullable=True)
    # EN_ATTENTE_PRODUCTION | AUTORISEE | REFUSEE | APPLIQUEE
    statut = Column(String(30), nullable=False, default='EN_ATTENTE_PRODUCTION', index=True)
    valide_par_production = Column(String(120), nullable=True)
    date_decision = Column(String(30), nullable=True)
    commentaire_production = Column(String(300), nullable=True)
    created_at = Column(DateTime, default=datetime.now)


class DemandeDerogationProduction(Base):
    """Demande de dérogation pour lancer la production (OF) sans atteindre le % d'acompte requis.
    Nécessite le DOUBLE ACCORD : Commercial + Direction Financière."""
    __tablename__ = 'demandes_derogation_prod'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    bc_document_id = Column(Integer, ForeignKey('documents_commerciaux.id', ondelete='CASCADE'), nullable=False, index=True)
    # LANCEMENT_PRODUCTION | LIVRAISON_AVANT_PAIEMENT
    type_derogation = Column(String(32), nullable=False, default='LANCEMENT_PRODUCTION', index=True)
    pct_requis = Column(Float, nullable=False, default=30.0)
    pct_paye = Column(Float, nullable=False, default=0.0)
    montant_ttc = Column(Float, nullable=False, default=0.0)
    montant_paye = Column(Float, nullable=False, default=0.0)
    demandeur_nom = Column(String(120), nullable=False)
    date_demande = Column(String(30), nullable=False)
    motif = Column(Text, nullable=False)
    # Accord Commercial : EN_ATTENTE | ACCORDE | REFUSE
    accord_commercial_statut = Column(String(20), nullable=False, default='EN_ATTENTE')
    accord_commercial_par = Column(String(120), nullable=True)
    accord_commercial_date = Column(String(30), nullable=True)
    accord_commercial_note = Column(String(300), nullable=True)
    # Accord Financier : EN_ATTENTE | ACCORDE | REFUSE
    accord_financier_statut = Column(String(20), nullable=False, default='EN_ATTENTE')
    accord_financier_par = Column(String(120), nullable=True)
    accord_financier_date = Column(String(30), nullable=True)
    accord_financier_note = Column(String(300), nullable=True)
    # Statut global : EN_ATTENTE | APPROUVEE | REFUSEE
    statut_global = Column(String(20), nullable=False, default='EN_ATTENTE', index=True)
    created_at = Column(DateTime, default=datetime.now)


class RemiseBanque(Base):
    """Bordereau de Remise en Banque groupé (Chèques / Traites à l'encaissement ou à l'escompte) avec OD SCE."""
    __tablename__ = 'remises_banque'
    __table_args__ = (
        UniqueConstraint('societe_id', 'numero', name='uq_remise_banque_soc_num'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    numero = Column(String(60), nullable=False, index=True)  # ex. RB-2026-00001
    exercice = Column(Integer, nullable=False, index=True)
    date_remise = Column(String(20), nullable=False, index=True)
    date_valeur = Column(String(20), nullable=True)
    # ENCAISSEMENT_CHEQUES | ENCAISSEMENT_TRAITES | ESCOMPTE_TRAITES
    type_remise = Column(String(30), nullable=False, default='ENCAISSEMENT_CHEQUES', index=True)
    banque_nom = Column(String(150), nullable=False, default='')
    rib_compte = Column(String(60), nullable=True)
    compte_banque_sce = Column(String(20), nullable=False, default='532000')
    # BROUILLON | DEPOSEE | ENCAISSEE | REJETEE_PARTIELLE
    statut = Column(String(24), nullable=False, default='BROUILLON', index=True)
    montant_brut = Column(Float, nullable=False, default=0.0)
    frais_bancaires = Column(Float, nullable=False, default=0.0)
    agios_escompte = Column(Float, nullable=False, default=0.0)
    tva_frais = Column(Float, nullable=False, default=0.0)
    montant_net = Column(Float, nullable=False, default=0.0)
    ecriture_depot_id = Column(Integer, nullable=True)
    ecriture_encaissement_id = Column(Integer, nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.now)

    lignes = relationship(
        "LigneRemiseBanque",
        back_populates="remise",
        cascade="all, delete-orphan",
        order_by="LigneRemiseBanque.ordre",
    )


class LigneRemiseBanque(Base):
    """Effet individuel (Chèque ou Traite) inclus dans un Bordereau de Remise en Banque."""
    __tablename__ = 'lignes_remises_banque'

    id = Column(Integer, primary_key=True, autoincrement=True)
    remise_id = Column(Integer, ForeignKey('remises_banque.id', ondelete='CASCADE'), nullable=False, index=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    ordre = Column(Integer, nullable=False, default=1)
    reglement_commercial_id = Column(Integer, ForeignKey('reglements_commerciaux.id', ondelete='SET NULL'), nullable=True, index=True)
    type_effet = Column(String(16), nullable=False, default='CHEQUE')  # CHEQUE | TRAITE
    numero_effet = Column(String(80), nullable=False, default='')
    banque_tiree = Column(String(120), nullable=True)
    tireur_nom = Column(String(200), nullable=True)
    date_echeance = Column(String(20), nullable=True)
    montant = Column(Float, nullable=False, default=0.0)
    # EN_PORTEFEUILLE | DEPOSE | ENCAISSE | IMPAYE | REGULARISE
    statut_ligne = Column(String(24), nullable=False, default='EN_PORTEFEUILLE')
    motif_rejet = Column(String(250), nullable=True)
    frais_impaye = Column(Float, nullable=False, default=0.0)
    dossier_recouvrement_id = Column(Integer, ForeignKey('dossiers_recouvrement.id', ondelete='SET NULL'), nullable=True, index=True)

    remise = relationship("RemiseBanque", back_populates="lignes")


class ListePrix(Base):
    """Grille tarifaire / Liste de prix (Détail, Gros, VIP, Client, Magasin) avec paliers de quantité."""
    __tablename__ = 'listes_prix'
    __table_args__ = (
        UniqueConstraint('societe_id', 'code', name='uq_liste_prix_soc_code'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    code = Column(String(40), nullable=False, index=True)
    nom = Column(String(150), nullable=False)
    type_tarif = Column(String(24), nullable=False, default='DETAIL')  # DETAIL | GROS | VIP | EXPORT | CLIENT
    tiers_id = Column(Integer, ForeignKey('tiers.id', ondelete='SET NULL'), nullable=True, index=True)
    depot_id = Column(Integer, ForeignKey('depots_stock.id', ondelete='SET NULL'), nullable=True, index=True)
    priorite = Column(Integer, nullable=False, default=10)
    date_debut = Column(String(20), nullable=True)
    date_fin = Column(String(20), nullable=True)
    remise_globale_pct = Column(Float, nullable=False, default=0.0)
    actif = Column(Boolean, nullable=False, default=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.now)


    lignes = relationship("LigneListePrix", back_populates="liste", cascade="all, delete-orphan")


class LigneListePrix(Base):
    """Règle tarifaire d'une Liste de Prix (par Article ou Famille, avec quantité minimale pour tarif dégressif)."""
    __tablename__ = 'lignes_listes_prix'

    id = Column(Integer, primary_key=True, autoincrement=True)
    liste_prix_id = Column(Integer, ForeignKey('listes_prix.id', ondelete='CASCADE'), nullable=False, index=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    article_id = Column(Integer, ForeignKey('articles.id', ondelete='CASCADE'), nullable=True, index=True)
    famille_id = Column(Integer, ForeignKey('familles_articles.id', ondelete='CASCADE'), nullable=True, index=True)
    quantite_min = Column(Float, nullable=False, default=1.0)
    prix_unitaire_ht = Column(Float, nullable=True)
    remise_pct = Column(Float, nullable=False, default=0.0)

    liste = relationship("ListePrix", back_populates="lignes")


class PromotionCommerciale(Base):
    """Promotion / Solde temporaire (période Du/Au, Article/Famille/Catalogue, Magasin, Remise % / Montant / Prix fixe)."""
    __tablename__ = 'promotions_commerciales'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    code = Column(String(40), nullable=False, index=True)
    nom = Column(String(180), nullable=False)
    date_debut = Column(String(20), nullable=False, index=True)
    date_fin = Column(String(20), nullable=False, index=True)
    depot_id = Column(Integer, ForeignKey('depots_stock.id', ondelete='SET NULL'), nullable=True, index=True)
    tiers_id = Column(Integer, ForeignKey('tiers.id', ondelete='SET NULL'), nullable=True, index=True)
    article_id = Column(Integer, ForeignKey('articles.id', ondelete='CASCADE'), nullable=True, index=True)
    famille_id = Column(Integer, ForeignKey('familles_articles.id', ondelete='CASCADE'), nullable=True, index=True)
    quantite_min = Column(Float, nullable=False, default=1.0)
    # REMISE_PCT | REMISE_MONTANT | PRIX_FIXE
    type_promo = Column(String(20), nullable=False, default='REMISE_PCT')
    valeur = Column(Float, nullable=False, default=0.0)
    cumulable = Column(Boolean, nullable=False, default=False)
    priorite = Column(Integer, nullable=False, default=10)
    actif = Column(Boolean, nullable=False, default=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.now)



class SoucheNumerotation(Base):
    """Souche / Préfixe de numérotation configurable par Société, Magasin/Dépôt, Caisse POS et Nature de document."""
    __tablename__ = 'souches_numerotation'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    # DEVIS_V | BC_V | BL | FACTURE_V | AVOIR_V | DEVIS_A | BC_A | BR | FACTURE_A | AVOIR_A | TICKET_POS | BON_TRANSFERT | OF | REMISE_BANQUE
    nature_document = Column(String(30), nullable=False, index=True)
    depot_id = Column(Integer, ForeignKey('depots_stock.id', ondelete='SET NULL'), nullable=True, index=True)
    caisse_id = Column(Integer, ForeignKey('caisses_postes.id', ondelete='SET NULL'), nullable=True, index=True)
    prefixe = Column(String(40), nullable=False)
    separateur = Column(String(5), nullable=False, default='-')
    inclure_exercice = Column(Boolean, nullable=False, default=True)
    inclure_mois = Column(Boolean, nullable=False, default=False)
    longueur_seq = Column(Integer, nullable=False, default=5)
    compteur_depart = Column(Integer, nullable=False, default=1)
    actif = Column(Boolean, nullable=False, default=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.now)



class CommercialVendeur(Base):
    """Commercial / Représentant rattaché aux ventes avec objectif et règles de commissionnement."""
    __tablename__ = 'commerciaux'
    __table_args__ = (
        UniqueConstraint('societe_id', 'code', name='uq_commercial_soc_code'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    code = Column(String(40), nullable=False, index=True)
    nom = Column(String(180), nullable=False)
    telephone = Column(String(60), nullable=True)
    email = Column(String(120), nullable=True)
    tiers_id = Column(Integer, ForeignKey('tiers.id', ondelete='SET NULL'), nullable=True)
    depot_id = Column(Integer, ForeignKey('depots_stock.id', ondelete='SET NULL'), nullable=True)
    taux_commission_defaut = Column(Float, nullable=False, default=0.0)
    # CA_HT | CA_TTC | MARGE_HT
    base_calcul = Column(String(20), nullable=False, default='CA_HT')
    # FACTURE_VALIDEE | FACTURE_ENCAISSEE
    declenchement = Column(String(24), nullable=False, default='FACTURE_VALIDEE')
    objectif_mensuel_ht = Column(Float, nullable=False, default=0.0)
    actif = Column(Boolean, nullable=False, default=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.now)



class RegleCommission(Base):
    """Règle de commission (Pourcentage, Fixe par unité ou Fixe par ligne) par Commercial, Famille ou Article."""
    __tablename__ = 'regles_commissions'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    commercial_id = Column(Integer, ForeignKey('commerciaux.id', ondelete='CASCADE'), nullable=True, index=True)
    famille_id = Column(Integer, ForeignKey('familles_articles.id', ondelete='CASCADE'), nullable=True, index=True)
    article_id = Column(Integer, ForeignKey('articles.id', ondelete='CASCADE'), nullable=True, index=True)
    # POURCENTAGE | FIXE_UNITE | FIXE_LIGNE
    type_commission = Column(String(20), nullable=False, default='POURCENTAGE')
    valeur = Column(Float, nullable=False, default=0.0)
    actif = Column(Boolean, nullable=False, default=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.now)



class CaissePoste(Base):
    """Caisse physique d'un magasin/dépôt : 1 Caisse Principale du Dépôt + N Caisses de vente (POS)."""
    __tablename__ = 'caisses_postes'
    __table_args__ = (
        UniqueConstraint('societe_id', 'code', name='uq_caisse_societe_code'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    depot_id = Column(Integer, ForeignKey('depots_stock.id', ondelete='CASCADE'), nullable=False, index=True)
    code = Column(String(40), nullable=False, index=True)
    nom = Column(String(150), nullable=False)
    est_caisse_principale = Column(Boolean, nullable=False, default=False)
    solde_especes = Column(Float, nullable=False, default=0.0)
    caissier_user_id = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)
    caissier_nom = Column(String(120), nullable=True)
    telephone = Column(String(40), nullable=True)
    emplacement = Column(String(120), nullable=True)
    imprimante_ticket = Column(String(150), nullable=True)
    plafond_especes = Column(Float, nullable=False, default=0.0)
    compte_caisse_sce = Column(String(20), nullable=True, default='540000')
    notes = Column(Text, nullable=True)
    actif = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.now)


class SessionCaisse(Base):
    """Session de caisse (Ouverture -> Clôture Caissier -> Validation obligatoire Direction Financière)."""
    __tablename__ = 'sessions_caisse'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    depot_id = Column(Integer, ForeignKey('depots_stock.id', ondelete='CASCADE'), nullable=False, index=True)
    caisse_id = Column(Integer, ForeignKey('caisses_postes.id', ondelete='CASCADE'), nullable=False, index=True)
    session_uuid = Column(String(64), nullable=True, unique=True, index=True)
    caissier = Column(String(120), nullable=True)
    date_ouverture = Column(String(30), nullable=False)
    date_cloture_caissier = Column(String(30), nullable=True)
    fond_caisse_initial = Column(Float, nullable=False, default=0.0)
    total_ventes_especes = Column(Float, nullable=False, default=0.0)
    total_ventes_carte = Column(Float, nullable=False, default=0.0)
    total_ventes_cheque = Column(Float, nullable=False, default=0.0)
    total_entrees = Column(Float, nullable=False, default=0.0)
    total_sorties = Column(Float, nullable=False, default=0.0)
    solde_theorique_especes = Column(Float, nullable=False, default=0.0)
    montant_compte_especes = Column(Float, nullable=False, default=0.0)
    ecart_caisse = Column(Float, nullable=False, default=0.0)
    # Destination du versement de la recette à la clôture :
    # 'CAISSE_PRINCIPALE_DEPOT' | 'BANQUE_DIRECTE'
    destination_versement = Column(String(32), nullable=False, default='CAISSE_PRINCIPALE_DEPOT')
    montant_verse = Column(Float, nullable=False, default=0.0)
    banque_nom = Column(String(100), nullable=True)
    reference_bordereau = Column(String(80), nullable=True)
    # Workflow strict : 'OUVERTE' | 'EN_ATTENTE_VALIDATION_DF' | 'CLOTUREE_VALIDEE' | 'REJETEE_DF'
    statut = Column(String(32), nullable=False, default='OUVERTE', index=True)
    valide_par_df = Column(String(120), nullable=True)
    date_validation_df = Column(String(30), nullable=True)
    motif_validation_df = Column(String(300), nullable=True)
    ecriture_comptable_id = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.now)


class MouvementCaisse(Base):
    """Mouvement de liquidité d'une caisse ou caisse principale de dépôt."""
    __tablename__ = 'mouvements_caisse'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    depot_id = Column(Integer, ForeignKey('depots_stock.id', ondelete='CASCADE'), nullable=False, index=True)
    caisse_id = Column(Integer, ForeignKey('caisses_postes.id', ondelete='CASCADE'), nullable=False, index=True)
    session_caisse_id = Column(Integer, ForeignKey('sessions_caisse.id', ondelete='SET NULL'), nullable=True, index=True)
    date_mvt = Column(String(30), nullable=False, index=True)
    # 'FOND_OUVERTURE' | 'VENTE_ESPECES' | 'ENTREE' | 'SORTIE_DEPENSE' | 'VERSEMENT_VERS_CP' | 'RECEPTION_DEPUIS_POS' | 'VERSEMENT_BANQUE'
    type_mvt = Column(String(32), nullable=False, index=True)
    montant = Column(Float, nullable=False, default=0.0)  # Signé (+ entrée / - sortie)
    libelle = Column(String(250), nullable=False)
    reference = Column(String(80), nullable=True)
    utilisateur = Column(String(120), nullable=True)
    created_at = Column(DateTime, default=datetime.now)


class LotSerieStock(Base):
    """Traçabilité Lots & Numéros de Série (FEFO — First Expired, First Out) par Article et Dépôt."""
    __tablename__ = 'lots_series_stock'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    article_id = Column(Integer, ForeignKey('articles.id', ondelete='CASCADE'), nullable=False, index=True)
    depot_id = Column(Integer, ForeignKey('depots_stock.id', ondelete='CASCADE'), nullable=False, index=True)
    # LOT | SERIE
    type_suivi = Column(String(12), nullable=False, default='LOT')
    numero_lot = Column(String(80), nullable=False, index=True)
    numero_serie = Column(String(80), nullable=True, index=True)
    date_entree = Column(String(20), nullable=False)
    date_fabrication = Column(String(20), nullable=True)
    date_peremption = Column(String(20), nullable=True, index=True)
    quantite_initiale = Column(Float, nullable=False, default=1.0)
    quantite_restante = Column(Float, nullable=False, default=1.0)
    cout_unitaire = Column(Float, nullable=False, default=0.0)
    document_entree_id = Column(Integer, nullable=True)
    actif = Column(Boolean, nullable=False, default=True)
    notes = Column(String(300), nullable=True)
    created_at = Column(DateTime, default=datetime.now)


class AbonnementCommercial(Base):
    """Facturation récurrente / Abonnement commercial (maintenance, contrat mensuel/trimestriel/annuel)."""
    __tablename__ = 'abonnements_commerciaux'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    code = Column(String(40), nullable=False, index=True)
    libelle = Column(String(200), nullable=False)
    tiers_id = Column(Integer, ForeignKey('tiers.id', ondelete='SET NULL'), nullable=True, index=True)
    tiers_nom = Column(String(200), nullable=False, default='')
    depot_id = Column(Integer, ForeignKey('depots_stock.id', ondelete='SET NULL'), nullable=True)
    commercial_id = Column(Integer, ForeignKey('commerciaux.id', ondelete='SET NULL'), nullable=True)
    # MENSUEL | TRIMESTRIEL | SEMESTRIEL | ANNUEL
    periodicite = Column(String(20), nullable=False, default='MENSUEL')
    date_debut = Column(String(20), nullable=False)
    date_fin = Column(String(20), nullable=True)
    prochaine_facturation = Column(String(20), nullable=False, index=True)
    regime_tva = Column(String(20), nullable=False, default='LOCAL')
    timbre = Column(Float, nullable=False, default=1.0)
    lignes_json = Column(Text, nullable=False, default='[]')
    auto_valider = Column(Boolean, nullable=False, default=False)
    nb_factures_generees = Column(Integer, nullable=False, default=0)
    derniere_facture_id = Column(Integer, nullable=True)
    actif = Column(Boolean, nullable=False, default=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.now)


# ══════════════════════════════════════════════════════════════════════════════
# PHASE 2 SAGE 100 COMPTABILITÉ SCE AVANCÉE :
# Rapprochement bancaire, Analytique, Modèles & Abonnements comptables
# ══════════════════════════════════════════════════════════════════════════════

class ReleveBancaire(Base):
    """Relevé bancaire (importé CSV/OFX ou saisi) pour rapprochement avec les comptes 532xxx."""
    __tablename__ = 'releves_bancaires'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    compte_banque = Column(String(20), nullable=False, default='532000', index=True)
    banque_nom = Column(String(120), nullable=False, default='')
    reference = Column(String(80), nullable=False, default='')
    date_debut = Column(String(20), nullable=False)
    date_fin = Column(String(20), nullable=False)
    solde_initial = Column(Float, nullable=False, default=0.0)
    solde_final = Column(Float, nullable=False, default=0.0)
    statut = Column(String(20), nullable=False, default='OUVERT')  # OUVERT | CLOTURE
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.now)

    lignes = relationship(
        "LigneReleveBancaire",
        back_populates="releve",
        cascade="all, delete-orphan",
        order_by="LigneReleveBancaire.date_operation",
    )


class LigneReleveBancaire(Base):
    """Opération d'un relevé bancaire (pointable avec une ligne d'écriture comptable 532xxx)."""
    __tablename__ = 'lignes_releves_bancaires'

    id = Column(Integer, primary_key=True, autoincrement=True)
    releve_id = Column(Integer, ForeignKey('releves_bancaires.id', ondelete='CASCADE'), nullable=False, index=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    date_operation = Column(String(20), nullable=False)
    date_valeur = Column(String(20), nullable=True)
    reference = Column(String(80), nullable=True)
    libelle = Column(String(300), nullable=False, default='')
    debit = Column(Float, nullable=False, default=0.0)   # Sortie banque (= Crédit 532)
    credit = Column(Float, nullable=False, default=0.0)  # Entrée banque (= Débit 532)
    ligne_ecriture_id = Column(Integer, ForeignKey('lignes_ecritures_comptables.id', ondelete='SET NULL'), nullable=True, index=True)
    rapproche = Column(Boolean, nullable=False, default=False)
    date_rapprochement = Column(String(20), nullable=True)

    releve = relationship("ReleveBancaire", back_populates="lignes")


class AxeAnalytique(Base):
    """Axe d'analyse comptable (ex : CHANTIER, MAGASIN, DEPARTEMENT, PROJET)."""
    __tablename__ = 'axes_analytiques'
    __table_args__ = (
        UniqueConstraint('societe_id', 'code', name='uq_axe_analytique_soc_code'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    code = Column(String(30), nullable=False, index=True)
    libelle = Column(String(150), nullable=False)
    actif = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.now)

    sections = relationship(
        "SectionAnalytique",
        back_populates="axe",
        cascade="all, delete-orphan",
    )


class SectionAnalytique(Base):
    """Section / Centre de coûts ou de profits rattaché à un axe analytique."""
    __tablename__ = 'sections_analytiques'
    __table_args__ = (
        UniqueConstraint('societe_id', 'axe_id', 'code', name='uq_section_analytique_soc_axe_code'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    axe_id = Column(Integer, ForeignKey('axes_analytiques.id', ondelete='CASCADE'), nullable=False, index=True)
    code = Column(String(40), nullable=False, index=True)
    libelle = Column(String(180), nullable=False)
    responsable = Column(String(120), nullable=True)
    budget_annuel = Column(Float, nullable=False, default=0.0)
    actif = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.now)

    axe = relationship("AxeAnalytique", back_populates="sections")


class VentilationAnalytique(Base):
    """Ventilation analytique d'une ligne d'écriture comptable (charges 6xx / produits 7xx)."""
    __tablename__ = 'ventilations_analytiques'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    ligne_ecriture_id = Column(Integer, ForeignKey('lignes_ecritures_comptables.id', ondelete='CASCADE'), nullable=False, index=True)
    section_id = Column(Integer, ForeignKey('sections_analytiques.id', ondelete='CASCADE'), nullable=False, index=True)
    pourcentage = Column(Float, nullable=False, default=100.0)
    montant = Column(Float, nullable=False, default=0.0)
    notes = Column(String(250), nullable=True)
    created_at = Column(DateTime, default=datetime.now)


class BudgetAnalytique(Base):
    """Budget annuel par exercice et par section analytique (Charges 6xx / Produits 7xx)."""
    __tablename__ = 'budgets_analytiques'
    __table_args__ = (
        UniqueConstraint('societe_id', 'section_id', 'exercice', name='uq_budget_analytique_soc_sec_ex'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    section_id = Column(Integer, ForeignKey('sections_analytiques.id', ondelete='CASCADE'), nullable=False, index=True)
    exercice = Column(Integer, nullable=False, index=True)
    budget_charges = Column(Float, nullable=False, default=0.0)
    budget_produits = Column(Float, nullable=False, default=0.0)
    notes = Column(String(250), nullable=True)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class RegleVentilationAnalytique(Base):
    """Règle d'éclatement analytique automatique par préfixe de compte SCE (ex : 607 -> 60% S1 / 40% S2)."""
    __tablename__ = 'regles_ventilation_analytique'
    __table_args__ = (
        UniqueConstraint('societe_id', 'prefixe_compte', name='uq_regle_vent_analytique_soc_pref'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    prefixe_compte = Column(String(20), nullable=False, index=True)
    repartition_json = Column(Text, nullable=False, default='[]')  # [{"section_id": 1, "pourcentage": 60.0}, ...]
    actif = Column(Boolean, nullable=False, default=True)
    notes = Column(String(250), nullable=True)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


class ModeleEcritureComptable(Base):
    """Modèle d'écriture / Abonnement comptable récurrent (loyer, assurance, OD mensuelle...)."""
    __tablename__ = 'modeles_ecritures_comptables'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    code = Column(String(40), nullable=False, index=True)
    libelle = Column(String(200), nullable=False)
    journal_code = Column(String(12), nullable=False, default='OD')
    # PONCTUEL | MENSUEL | TRIMESTRIEL | SEMESTRIEL | ANNUEL
    periodicite = Column(String(20), nullable=False, default='MENSUEL')
    prochaine_echeance = Column(String(20), nullable=True, index=True)
    date_fin = Column(String(20), nullable=True)
    lignes_json = Column(Text, nullable=False, default='[]')
    auto_valider = Column(Boolean, nullable=False, default=False)
    nb_generations = Column(Integer, nullable=False, default=0)
    derniere_ecriture_id = Column(Integer, nullable=True)
    actif = Column(Boolean, nullable=False, default=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.now)


# ══════════════════════════════════════════════════════════════════════════════
# PHASE 3 SAGE 100 PAIE & RH AVANCÉE :
# Avances / Prêts au personnel & Contrats de travail RH (CDI/CDD/SIVP/Karama)
# ══════════════════════════════════════════════════════════════════════════════

class AvancePretSalarie(Base):
    """Avance sur salaire ou Prêt au personnel avec échéancier de retenue mensuelle."""
    __tablename__ = 'avances_prets_salaries'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    tiers_id = Column(Integer, ForeignKey('tiers.id', ondelete='CASCADE'), nullable=False, index=True)
    type_avance = Column(String(20), nullable=False, default='AVANCE')  # AVANCE | PRET
    reference = Column(String(60), nullable=False, default='')
    date_octroi = Column(String(20), nullable=False)
    montant_total = Column(Float, nullable=False, default=0.0)
    nb_mensualites = Column(Integer, nullable=False, default=1)
    mensualite = Column(Float, nullable=False, default=0.0)
    montant_rembourse = Column(Float, nullable=False, default=0.0)
    reste_a_rembourser = Column(Float, nullable=False, default=0.0)
    debut_retenue_mois = Column(String(7), nullable=False)  # AAAA-MM
    statut = Column(String(20), nullable=False, default='ACTIF')  # ACTIF | SOLDE | ANNULE
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.now)


class ContratTravailRH(Base):
    """Suivi des contrats de travail RH (CDI, CDD, SIVP, Karama, Stage) & alertes échéances."""
    __tablename__ = 'contrats_travail_rh'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    tiers_id = Column(Integer, ForeignKey('tiers.id', ondelete='CASCADE'), nullable=False, index=True)
    type_contrat = Column(String(20), nullable=False, default='CDI')  # CDI | CDD | SIVP | KARAMA | STAGE
    reference = Column(String(60), nullable=True)
    poste = Column(String(120), nullable=True)
    date_debut = Column(String(20), nullable=False)
    date_fin = Column(String(20), nullable=True, index=True)
    date_fin_essai = Column(String(20), nullable=True, index=True)
    salaire_brut_contractuel = Column(Float, nullable=False, default=0.0)
    statut = Column(String(20), nullable=False, default='ACTIF')  # ACTIF | RENOUVELE | TERMINE
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.now)


# ══════════════════════════════════════════════════════════════════════════════
# PHASE 4 SAGE 100 FINITIONS : Multi-Devises & Taux de Change (TND)
# ══════════════════════════════════════════════════════════════════════════════

class TauxChangeDevise(Base):
    """Taux de change officiel (BCT / Banque) vers TND pour facturation export/import multi-devises."""
    __tablename__ = 'taux_change_devises'
    __table_args__ = (
        UniqueConstraint('societe_id', 'devise', 'date_cours', name='uq_taux_change_soc_dev_date'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    devise = Column(String(8), nullable=False, index=True)  # EUR | USD | GBP | DZD | LYD | MAD
    date_cours = Column(String(20), nullable=False, index=True)
    taux_vers_tnd = Column(Float, nullable=False, default=1.0)
    source = Column(String(60), nullable=True, default='BCT')
    created_at = Column(DateTime, default=datetime.now)


# ══════════════════════════════════════════════════════════════════════════════
# POS MULTI-SOCIÉTÉS : Articles Intermédiaires / Packs répartis sur 2+ sociétés
# ══════════════════════════════════════════════════════════════════════════════

class PackMultiSocietes(Base):
    """Article intermédiaire POS regroupant 2+ articles de 2+ sociétés distinctes.

    À l'encaissement : 1 ticket séparé par société + 1 ticket récapitulatif global.
    À la synchronisation : 1 Facture + sortie stock + règlement générés dans chaque société.
    """
    __tablename__ = 'packs_multi_societes'
    __table_args__ = (
        UniqueConstraint('societe_id', 'code', name='uq_pack_multi_soc_code'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    code = Column(String(40), nullable=False, index=True)
    code_barres = Column(String(80), nullable=True, index=True)
    designation = Column(String(200), nullable=False)
    categorie = Column(String(80), nullable=False, default='Packs Multi-Sociétés')
    couleur_pos = Column(String(20), nullable=True, default='#7C3AED')
    actif = Column(Boolean, nullable=False, default=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.now)

    composants = relationship(
        "LignePackMultiSocietes",
        back_populates="pack",
        cascade="all, delete-orphan",
        order_by="LignePackMultiSocietes.id",
    )


class LignePackMultiSocietes(Base):
    """Composant d'un Article Intermédiaire Multi-Sociétés, rattaché à sa propre société & dépôt."""
    __tablename__ = 'lignes_packs_multi_societes'

    id = Column(Integer, primary_key=True, autoincrement=True)
    pack_id = Column(Integer, ForeignKey('packs_multi_societes.id', ondelete='CASCADE'), nullable=False, index=True)
    target_societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    target_depot_id = Column(Integer, ForeignKey('depots_stock.id', ondelete='SET NULL'), nullable=True)
    article_id = Column(Integer, ForeignKey('articles.id', ondelete='CASCADE'), nullable=False, index=True)
    quantite = Column(Float, nullable=False, default=1.0)
    prix_unitaire_ht = Column(Float, nullable=False, default=0.0)
    taux_tva = Column(Float, nullable=False, default=19.0)
    soumis_fodec = Column(Boolean, nullable=False, default=False)

    pack = relationship("PackMultiSocietes", back_populates="composants")


# ══════════════════════════════════════════════════════════════════════════════
# PACK RESTAURATION : Zones, Tables, Serveurs, Commandes de Table & Cuisine
# ══════════════════════════════════════════════════════════════════════════════

class ZoneSalle(Base):
    """Zone d'un restaurant / café (Salle intérieure, Terrasse, VIP, Comptoir)."""
    __tablename__ = 'zones_salle'
    __table_args__ = (
        UniqueConstraint('societe_id', 'code', name='uq_zone_salle_soc_code'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    depot_id = Column(Integer, ForeignKey('depots_stock.id', ondelete='SET NULL'), nullable=True)
    code = Column(String(30), nullable=False)
    nom = Column(String(120), nullable=False)
    couleur = Column(String(20), nullable=False, default='#0284C7')
    ordre = Column(Integer, nullable=False, default=0)
    actif = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.now)


class ServeurRestaurant(Base):
    """Serveur / Chef de rang avec PIN rapide, zone par défaut et suivi des tables."""
    __tablename__ = 'serveurs_restaurant'
    __table_args__ = (
        UniqueConstraint('societe_id', 'code', name='uq_serveur_resto_soc_code'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    code = Column(String(30), nullable=False)
    nom = Column(String(120), nullable=False)
    pin_code = Column(String(12), nullable=True)
    zone_defaut_id = Column(Integer, ForeignKey('zones_salle.id', ondelete='SET NULL'), nullable=True)
    taux_commission_pct = Column(Float, nullable=False, default=0.0)
    actif = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.now)


class TableRestaurant(Base):
    """Table physique d'une zone (LIBRE | OCCUPEE | ADDITION | RESERVEE)."""
    __tablename__ = 'tables_restaurant'
    __table_args__ = (
        UniqueConstraint('societe_id', 'code', name='uq_table_resto_soc_code'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    zone_id = Column(Integer, ForeignKey('zones_salle.id', ondelete='CASCADE'), nullable=False, index=True)
    code = Column(String(30), nullable=False)
    nom = Column(String(80), nullable=False)
    capacite = Column(Integer, nullable=False, default=4)
    serveur_id = Column(Integer, ForeignKey('serveurs_restaurant.id', ondelete='SET NULL'), nullable=True)
    statut = Column(String(20), nullable=False, default='LIBRE', index=True)  # LIBRE | OCCUPEE | ADDITION | RESERVEE
    pos_x = Column(Integer, nullable=False, default=0)
    pos_y = Column(Integer, nullable=False, default=0)
    actif = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.now)


class CommandeTable(Base):
    """Note / Commande ouverte sur une table (convertie en Ticket POS / BL au paiement)."""
    __tablename__ = 'commandes_tables'

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    depot_id = Column(Integer, ForeignKey('depots_stock.id', ondelete='SET NULL'), nullable=True)
    table_id = Column(Integer, ForeignKey('tables_restaurant.id', ondelete='CASCADE'), nullable=False, index=True)
    serveur_id = Column(Integer, ForeignKey('serveurs_restaurant.id', ondelete='SET NULL'), nullable=True, index=True)
    serveur_nom = Column(String(120), nullable=False, default='')
    numero_note = Column(String(60), nullable=False, index=True)
    nb_couverts = Column(Integer, nullable=False, default=2)
    statut = Column(String(20), nullable=False, default='OUVERTE', index=True)  # OUVERTE | ADDITION | PAYEE | ANNULEE
    total_ht = Column(Float, nullable=False, default=0.0)
    total_tva = Column(Float, nullable=False, default=0.0)
    total_ttc = Column(Float, nullable=False, default=0.0)
    montant_paye = Column(Float, nullable=False, default=0.0)
    mode_paiement_serveur = Column(String(30), nullable=True)  # Mode encaissé par le serveur en attente remise caisse
    caisse_id = Column(Integer, ForeignKey('caisses_postes.id', ondelete='SET NULL'), nullable=True)
    ticket_uuid = Column(String(64), nullable=True)
    notes = Column(Text, nullable=True)
    opened_at = Column(DateTime, default=datetime.now)
    closed_at = Column(DateTime, nullable=True)

    lignes = relationship(
        "LigneCommandeTable",
        back_populates="commande",
        cascade="all, delete-orphan",
        order_by="LigneCommandeTable.id",
    )


class LigneCommandeTable(Base):
    """Ligne de commande sur une table avec routage Cuisine/Bar et suivi préparation/paiement."""
    __tablename__ = 'lignes_commandes_tables'

    id = Column(Integer, primary_key=True, autoincrement=True)
    commande_id = Column(Integer, ForeignKey('commandes_tables.id', ondelete='CASCADE'), nullable=False, index=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    article_id = Column(Integer, ForeignKey('articles.id', ondelete='SET NULL'), nullable=True)
    reference = Column(String(60), nullable=False, default='')
    designation = Column(String(200), nullable=False)
    quantite = Column(Float, nullable=False, default=1.0)
    prix_unitaire_ht = Column(Float, nullable=False, default=0.0)
    taux_tva = Column(Float, nullable=False, default=19.0)
    soumis_fodec = Column(Boolean, nullable=False, default=False)
    total_ht = Column(Float, nullable=False, default=0.0)
    total_tva = Column(Float, nullable=False, default=0.0)
    total_ttc = Column(Float, nullable=False, default=0.0)
    # CUISINE | BAR | PIZZERIA | COMPTOIR
    poste_preparation = Column(String(20), nullable=False, default='CUISINE')
    # A_ENVOYER | EN_ATTENTE | EN_PREPARATION | PRET | SERVI | ANNULE
    statut_preparation = Column(String(20), nullable=False, default='A_ENVOYER', index=True)
    note_cuisson = Column(String(200), nullable=True)
    est_payee = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, default=datetime.now)

    commande = relationship("CommandeTable", back_populates="lignes")


class PostePreparation(Base):
    """Poste de préparation (Cuisine Chaude, Pizzeria, Bar Salle, Bar Terrasse...) avec imprimante dédiée."""
    __tablename__ = 'postes_preparation'
    __table_args__ = (
        UniqueConstraint('societe_id', 'code', name='uq_poste_prep_soc_code'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    code = Column(String(30), nullable=False)
    nom = Column(String(120), nullable=False)
    type_poste = Column(String(20), nullable=False, default='CUISINE')  # CUISINE | BAR | PIZZERIA | PATISSERIE | GRILL
    imprimante_nom = Column(String(160), nullable=True)  # Nom imprimante Windows ou IP:9100 (ESC/POS)
    zone_id = Column(Integer, ForeignKey('zones_salle.id', ondelete='SET NULL'), nullable=True)
    categories_mots_cles = Column(String(300), nullable=True)  # ex: "pizza,calzone" ou "boisson,café,jus,thé"
    est_defaut = Column(Boolean, nullable=False, default=False)
    actif = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.now)


# ══════════════════════════════════════════════════════════════════════════════
# SAGE 100 LOT 3.4 : Gammes / Variantes d'Articles (Taille, Couleur, Modèle...)
# ══════════════════════════════════════════════════════════════════════════════

class GammeVarianteArticle(Base):
    """Déclinaison (variante) d'un article parent selon 1 ou 2 axes de gamme (ex: Taille / Couleur)."""
    __tablename__ = 'gammes_variantes_articles'
    __table_args__ = (
        UniqueConstraint('societe_id', 'code_variante', name='uq_gamme_var_soc_code'),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    societe_id = Column(Integer, ForeignKey('societes.id', ondelete='CASCADE'), nullable=False, index=True)
    article_id = Column(Integer, ForeignKey('articles.id', ondelete='CASCADE'), nullable=False, index=True)
    code_variante = Column(String(80), nullable=False, index=True)
    attribut_1_nom = Column(String(40), nullable=False, default='Taille')
    attribut_1_val = Column(String(60), nullable=False, default='')
    attribut_2_nom = Column(String(40), nullable=True)
    attribut_2_val = Column(String(60), nullable=True)
    code_barres = Column(String(80), nullable=True, index=True)
    prix_vente_ht_override = Column(Float, nullable=True)
    stock_actuel = Column(Float, nullable=False, default=0.0)
    actif = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.now)
