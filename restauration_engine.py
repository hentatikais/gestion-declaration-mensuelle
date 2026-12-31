# -*- coding: utf-8 -*-
"""Moteur Pack Restauration (GestionERP Tunisie) :
- Plan de salle : Zones & Tables (LIBRE | OCCUPEE | ADDITION | RESERVEE)
- Gestion des Serveurs (PIN rapide, affectation tables/zones, CA & commissions)
- Notes de table ouvertes (avant paiement), envoi bons de préparation Cuisine / Bar
- Transfert & Fusion de tables, Addition provisoire 80 mm
- Encaissement total ou partagé (Split Bill) -> création du Ticket POS (= BL validé + Règlement) au paiement.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional


def _d(v: Any) -> Decimal:
    try:
        return Decimal(str(v if v is not None else 0))
    except Exception:
        return Decimal("0")


def _r3(v: Decimal) -> float:
    return float(v.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


def ensure_default_salle_et_tables(
    session: Any,
    societe_id: int,
    depot_id: Optional[int] = None,
) -> list[Any]:
    """Crée un plan de salle par défaut (Salle Principale T1-T8 + Terrasse E1-E4) si inexistant."""
    from models import TableRestaurant, ZoneSalle

    existing = session.query(ZoneSalle).filter_by(societe_id=societe_id, actif=True).all()
    if existing:
        return existing

    z1: Any = ZoneSalle(societe_id=societe_id, depot_id=depot_id, code="SALLE", nom="Salle Principale", couleur="#0284C7", ordre=1, actif=True)
    z2: Any = ZoneSalle(societe_id=societe_id, depot_id=depot_id, code="TERRASSE", nom="Terrasse", couleur="#059669", ordre=2, actif=True)
    session.add_all([z1, z2])
    session.flush()

    for i in range(1, 9):
        session.add(TableRestaurant(societe_id=societe_id, zone_id=z1.id, code=f"T{i}", nom=f"Table {i}", capacite=4, statut="LIBRE"))
    for i in range(1, 5):
        session.add(TableRestaurant(societe_id=societe_id, zone_id=z2.id, code=f"E{i}", nom=f"Terrasse {i}", capacite=4, statut="LIBRE"))
    session.flush()
    return [z1, z2]


def creer_serveur_restaurant(
    session: Any,
    societe_id: int,
    code: str,
    nom: str,
    pin_code: str = "",
    zone_defaut_id: Optional[int] = None,
    taux_commission_pct: float = 0.0,
    user_id: Optional[int] = None,
) -> Any:
    from models import ServeurRestaurant

    c = (code or "").strip().upper()
    if not c or not (nom or "").strip():
        raise ValueError("Code et nom du serveur obligatoires.")
    srv: Any = ServeurRestaurant(
        societe_id=societe_id,
        user_id=user_id,
        code=c[:30],
        nom=nom.strip()[:120],
        pin_code=(pin_code or "").strip()[:12] or None,
        zone_defaut_id=zone_defaut_id,
        taux_commission_pct=round(max(0.0, float(taux_commission_pct or 0.0)), 2),
        actif=True,
    )
    session.add(srv)
    session.flush()
    return srv


def authentifier_serveur_pin(session: Any, societe_id: int, pin_code: str) -> Any:
    from models import ServeurRestaurant

    pin = (pin_code or "").strip()
    if not pin:
        return None
    return (
        session.query(ServeurRestaurant)
        .filter_by(societe_id=societe_id, pin_code=pin, actif=True)
        .first()
    )


def _recalculer_commande_table(session: Any, cmd: Any) -> None:
    from models import LigneCommandeTable

    lgs: list[Any] = (
        session.query(LigneCommandeTable)
        .filter(
            LigneCommandeTable.commande_id == cmd.id,
            LigneCommandeTable.statut_preparation != "ANNULE",
        )
        .all()
    )
    # Somme en Decimal non arrondis puis arrondi global (cohérent avec pos_offline_manager._calculer_totaux_panier)
    tot_ht = Decimal("0")
    tot_fod = Decimal("0")
    tot_tva = Decimal("0")
    for l in lgs:
        q_d = _d(l.quantite)
        pu_d = _d(l.prix_unitaire_ht)
        tva_p = _d(l.taux_tva)
        fod_p = Decimal("1") if bool(l.soumis_fodec) else Decimal("0")
        ht = q_d * pu_d
        fod = ht * fod_p / Decimal("100")
        tva = (ht + fod) * tva_p / Decimal("100")
        tot_ht += ht
        tot_fod += fod
        tot_tva += tva
    cmd.total_ht = _r3(tot_ht)
    cmd.total_tva = _r3(tot_tva)
    cmd.total_ttc = _r3(tot_ht + tot_fod + tot_tva)
    session.flush()


def ouvrir_table(
    session: Any,
    societe_id: int,
    table_id: int,
    serveur_id: Optional[int] = None,
    nb_couverts: int = 2,
    depot_id: Optional[int] = None,
) -> Any:
    """Ouvre une table (ou retourne sa commande déjà ouverte) et assigne le serveur."""
    from models import CommandeTable, ServeurRestaurant, TableRestaurant

    tbl: Any = session.query(TableRestaurant).filter_by(id=table_id, societe_id=societe_id).first()
    if tbl is None:
        raise ValueError("Table introuvable.")

    existing: Any = (
        session.query(CommandeTable)
        .filter(
            CommandeTable.societe_id == societe_id,
            CommandeTable.table_id == table_id,
            CommandeTable.statut.in_(["OUVERTE", "ADDITION"]),
        )
        .first()
    )
    if existing is not None:
        return existing

    srv_nom = ""
    use_srv_id = serveur_id if serveur_id is not None else tbl.serveur_id
    if use_srv_id is not None:
        srv: Any = session.get(ServeurRestaurant, use_srv_id)
        if srv is not None:
            srv_nom = str(srv.nom or "")
            tbl.serveur_id = srv.id

    import uuid as _uuid
    now = datetime.now()
    num = f"NOTE-{tbl.code}-{now.strftime('%Y%m%d-%H%M%S')}-{_uuid.uuid4().hex[:4].upper()}"
    cmd: Any = CommandeTable(
        societe_id=societe_id,
        depot_id=depot_id,
        table_id=table_id,
        serveur_id=use_srv_id,
        serveur_nom=srv_nom or "Serveur",
        numero_note=num,
        nb_couverts=max(1, nb_couverts),
        statut="OUVERTE",
        opened_at=now,
    )
    tbl.statut = "OCCUPEE"
    session.add(cmd)
    session.flush()
    return cmd


def ajouter_article_commande_table(
    session: Any,
    societe_id: int,
    commande_id: int,
    article_id: Optional[int],
    quantite: float = 1.0,
    designation: str = "",
    prix_unitaire_ht: Optional[float] = None,
    taux_tva: Optional[float] = None,
    soumis_fodec: Optional[bool] = None,
    poste_preparation: str = "AUTO",
    note_cuisson: str = "",
) -> Any:
    """Ajoute un plat ou une boisson à la note ouverte d'une table."""
    from models import Article, CommandeTable, LigneCommandeTable

    cmd: Any = session.query(CommandeTable).filter_by(id=commande_id, societe_id=societe_id).first()
    if cmd is None or cmd.statut not in ("OUVERTE", "ADDITION"):
        raise ValueError("Commande de table introuvable ou déjà clôturée.")

    ref = ""
    des = (designation or "").strip()
    pu = prix_unitaire_ht
    tva = taux_tva
    fod = soumis_fodec
    if article_id is not None:
        art: Any = session.get(Article, article_id)
        if art is not None:
            ref = str(art.reference or "")
            des = des or str(art.designation or "")
            if pu is None:
                pu = float(art.prix_vente_ht or 0.0)
            if tva is None:
                tva = float(art.taux_tva or 19.0)
            if fod is None:
                fod = bool(art.soumis_fodec)
            if not poste_preparation or poste_preparation.strip().upper() == "AUTO":
                from models import TableRestaurant
                tbl_c: Any = session.get(TableRestaurant, cmd.table_id)
                z_id = int(tbl_c.zone_id) if (tbl_c is not None and tbl_c.zone_id is not None) else None
                poste_preparation = resoudre_poste_preparation(session, societe_id, art, zone_id=z_id)
    if not poste_preparation or poste_preparation.strip().upper() == "AUTO":
        poste_preparation = "CUISINE"

    q_d = _d(max(0.01, float(quantite or 1.0)))
    pu_d = _d(pu or 0.0)
    tva_d = _d(tva if tva is not None else 19.0)
    fod_d = Decimal("1") if bool(fod) else Decimal("0")
    ht = q_d * pu_d
    fod_m = ht * fod_d / Decimal("100")
    tva_m = (ht + fod_m) * tva_d / Decimal("100")
    ttc = ht + fod_m + tva_m

    lg: Any = LigneCommandeTable(
        commande_id=cmd.id,
        societe_id=societe_id,
        article_id=article_id,
        reference=ref[:60],
        designation=(des or "Article")[:200],
        quantite=float(q_d),
        prix_unitaire_ht=_r3(pu_d),
        taux_tva=float(tva_d),
        soumis_fodec=bool(fod),
        total_ht=_r3(ht),
        total_tva=_r3(tva_m),
        total_ttc=_r3(ttc),
        poste_preparation=(poste_preparation or "CUISINE").strip().upper()[:20],
        statut_preparation="A_ENVOYER",
        note_cuisson=(note_cuisson or "").strip()[:200] or None,
        est_payee=False,
    )
    session.add(lg)
    session.flush()
    _recalculer_commande_table(session, cmd)
    return lg


def envoyer_en_preparation(session: Any, societe_id: int, commande_id: int) -> dict[str, list[dict[str, Any]]]:
    """Envoie les nouvelles lignes (`A_ENVOYER`) vers Cuisine / Bar et retourne les bons groupés par poste."""
    from models import LigneCommandeTable

    lgs: list[Any] = (
        session.query(LigneCommandeTable)
        .filter_by(commande_id=commande_id, societe_id=societe_id, statut_preparation="A_ENVOYER")
        .order_by(LigneCommandeTable.id)
        .all()
    )
    bons: dict[str, list[dict[str, Any]]] = {}
    for lg in lgs:
        lg.statut_preparation = "EN_ATTENTE"
        poste = str(lg.poste_preparation or "CUISINE")
        bons.setdefault(poste, []).append({
            "ligne_id": int(lg.id),
            "designation": str(lg.designation),
            "quantite": float(lg.quantite),
            "note_cuisson": str(lg.note_cuisson or ""),
        })
    session.flush()
    return bons


def changer_statut_preparation_ligne(session: Any, societe_id: int, ligne_id: int, nouveau_statut: str) -> Any:
    from models import CommandeTable, LigneCommandeTable

    st = (nouveau_statut or "").strip().upper()
    if st not in ("A_ENVOYER", "EN_ATTENTE", "EN_PREPARATION", "PRET", "SERVI", "ANNULE"):
        raise ValueError("Statut de préparation invalide.")
    lg: Any = session.query(LigneCommandeTable).filter_by(id=ligne_id, societe_id=societe_id).first()
    if lg is None:
        raise ValueError("Ligne de commande introuvable.")
    if st == "ANNULE":
        if bool(lg.est_payee):
            raise ValueError("Impossible d'annuler une ligne déjà payée.")
        cmd_chk: Any = session.get(CommandeTable, lg.commande_id)
        if cmd_chk is not None and cmd_chk.statut not in ("OUVERTE", "ADDITION"):
            raise ValueError("Impossible d'annuler une ligne sur une commande déjà encaissée ou clôturée.")
    lg.statut_preparation = st
    session.flush()
    if st == "ANNULE":
        cmd: Any = session.get(CommandeTable, lg.commande_id)
        if cmd is not None:
            _recalculer_commande_table(session, cmd)
    return lg


def transferer_table(session: Any, societe_id: int, commande_id: int, nouvelle_table_id: int) -> Any:
    """Transfère une commande ouverte vers une autre table libre."""
    from models import CommandeTable, TableRestaurant

    cmd: Any = session.query(CommandeTable).filter_by(id=commande_id, societe_id=societe_id).first()
    if cmd is None or cmd.statut not in ("OUVERTE", "ADDITION"):
        raise ValueError("Commande ouverte introuvable.")
    old_t: Any = session.get(TableRestaurant, cmd.table_id)
    new_t: Any = session.query(TableRestaurant).filter_by(id=nouvelle_table_id, societe_id=societe_id).first()
    if new_t is None or new_t.statut != "LIBRE":
        raise ValueError("La table de destination doit être libre.")
    cmd.table_id = new_t.id
    new_t.statut = "ADDITION" if cmd.statut == "ADDITION" else "OCCUPEE"
    new_t.serveur_id = cmd.serveur_id
    if old_t is not None:
        old_t.statut = "LIBRE"
    session.flush()
    return cmd


def fusionner_tables(session: Any, societe_id: int, commande_source_id: int, commande_dest_id: int) -> Any:
    """Fusionne les lignes de la commande source dans la commande destination et libère la table source."""
    from models import CommandeTable, LigneCommandeTable, TableRestaurant

    src: Any = session.query(CommandeTable).filter_by(id=commande_source_id, societe_id=societe_id).first()
    dst: Any = session.query(CommandeTable).filter_by(id=commande_dest_id, societe_id=societe_id).first()
    if src is None or dst is None or src.id == dst.id:
        raise ValueError("Commandes source et destination invalides.")
    if src.statut not in ("OUVERTE", "ADDITION") or dst.statut not in ("OUVERTE", "ADDITION"):
        raise ValueError("Seules deux tables ouvertes ou en addition peuvent être fusionnées.")
    for lg in session.query(LigneCommandeTable).filter_by(commande_id=src.id).all():
        lg.commande_id = dst.id
    dst.nb_couverts = int(dst.nb_couverts or 0) + int(src.nb_couverts or 0)
    dst.montant_paye = round(float(dst.montant_paye or 0.0) + float(src.montant_paye or 0.0), 3)
    if not dst.ticket_uuid and src.ticket_uuid:
        dst.ticket_uuid = src.ticket_uuid
    src.statut = "ANNULEE"
    src.closed_at = datetime.now()
    t_src: Any = session.get(TableRestaurant, src.table_id)
    if t_src is not None:
        t_src.statut = "LIBRE"
    session.flush()
    _recalculer_commande_table(session, dst)
    return dst


def demander_addition_table(session: Any, societe_id: int, commande_id: int) -> Any:
    from models import CommandeTable, TableRestaurant

    cmd: Any = session.query(CommandeTable).filter_by(id=commande_id, societe_id=societe_id).first()
    if cmd is None or cmd.statut not in ("OUVERTE", "ADDITION"):
        raise ValueError("Commande ouverte introuvable ou déjà encaissée.")
    cmd.statut = "ADDITION"
    tbl: Any = session.get(TableRestaurant, cmd.table_id)
    if tbl is not None:
        tbl.statut = "ADDITION"
    session.flush()
    return cmd


def encaisser_commande_table(
    db_manager: Any,
    session: Any,
    societe_id: int,
    commande_id: int,
    mode_paiement: str = "Espèces",
    montant_recu: Optional[float] = None,
    ligne_ids_partiel: Optional[list[int]] = None,
    client_nom: str = "Client Comptoir",
    local_db_path: Optional[str] = None,
    depot_id: Optional[int] = None,
    caisse_id: Optional[int] = None,
    caisse_code: str = "RESTO",
) -> dict[str, Any]:
    """Encaisse tout ou partie d'une table -> crée le Ticket de Caisse officiel (= BL validé + Règlement)
    et libère automatiquement la table une fois soldée."""
    from models import CommandeTable, LigneCommandeTable, TableRestaurant
    from pos_offline_manager import enregistrer_ticket_caisse

    cmd: Any = session.query(CommandeTable).filter_by(id=commande_id, societe_id=societe_id).first()
    if cmd is None or cmd.statut not in ("OUVERTE", "ADDITION"):
        raise ValueError("Commande de table introuvable ou déjà soldée.")

    q_lgs = session.query(LigneCommandeTable).filter(
        LigneCommandeTable.commande_id == cmd.id,
        LigneCommandeTable.statut_preparation != "ANNULE",
        LigneCommandeTable.est_payee.is_(False),
    )
    if ligne_ids_partiel:
        q_lgs = q_lgs.filter(LigneCommandeTable.id.in_(ligne_ids_partiel))
    lgs_a_payer: list[Any] = q_lgs.order_by(LigneCommandeTable.id).all()
    if not lgs_a_payer:
        raise ValueError("Aucune ligne impayée à encaisser sur cette table.")

    panier = [
        {
            "article_id": lg.article_id,
            "reference": str(lg.reference or ""),
            "designation": str(lg.designation),
            "quantite": float(lg.quantite),
            "prix_vente_ht": float(lg.prix_unitaire_ht),
            "taux_tva": float(lg.taux_tva),
            "soumis_fodec": bool(lg.soumis_fodec),
        }
        for lg in lgs_a_payer
    ]

    tck = enregistrer_ticket_caisse(
        db_manager,
        societe_id,
        panier,
        mode_paiement=mode_paiement,
        montant_recu=montant_recu,
        caissier=str(cmd.serveur_nom or "Serveur"),
        client_nom=client_nom,
        local_db_path=local_db_path,
        depot_id=depot_id if depot_id is not None else cmd.depot_id,
        caisse_id=caisse_id,
        caisse_code=caisse_code,
    )

    for lg in lgs_a_payer:
        lg.est_payee = True
        if lg.statut_preparation in ("A_ENVOYER", "EN_ATTENTE", "EN_PREPARATION", "PRET"):
            lg.statut_preparation = "SERVI"

    cmd.montant_paye = round(float(cmd.montant_paye or 0.0) + float(tck["total_ttc"]), 3)
    cmd.ticket_uuid = str(tck["ticket_uuid"])
    if caisse_id is not None:
        cmd.caisse_id = caisse_id
    session.flush()

    # Vérifier s'il reste des lignes impayées
    restantes = (
        session.query(LigneCommandeTable)
        .filter(
            LigneCommandeTable.commande_id == cmd.id,
            LigneCommandeTable.statut_preparation != "ANNULE",
            LigneCommandeTable.est_payee.is_(False),
        )
        .count()
    )
    table_liberee = False
    if restantes == 0:
        cmd.statut = "PAYEE"
        cmd.closed_at = datetime.now()
        tbl: Any = session.get(TableRestaurant, cmd.table_id)
        if tbl is not None:
            tbl.statut = "LIBRE"
        table_liberee = True
    session.flush()

    return {
        "ticket": tck,
        "commande_id": int(cmd.id),
        "table_liberee": table_liberee,
        "lignes_restantes": restantes,
    }


def marquer_encaisse_par_serveur(
    session: Any,
    societe_id: int,
    commande_id: int,
    mode_paiement: str = "Espèces",
) -> Any:
    """Le serveur encaisse le client à table et libère la table, MAIS la note passe en
    `ENCAISSE_SERVEUR` (en attente obligatoire d'encaissement / remise sur la Caisse Tactile POS)."""
    from models import CommandeTable, LigneCommandeTable, TableRestaurant

    cmd: Any = session.query(CommandeTable).filter_by(id=commande_id, societe_id=societe_id).first()
    if cmd is None or cmd.statut not in ("OUVERTE", "ADDITION"):
        raise ValueError("Commande de table introuvable ou déjà traitée.")
    nb_impayees = (
        session.query(LigneCommandeTable)
        .filter(
            LigneCommandeTable.commande_id == cmd.id,
            LigneCommandeTable.statut_preparation != "ANNULE",
            LigneCommandeTable.est_payee.is_(False),
        )
        .count()
    )
    reste = round(max(0.0, float(cmd.total_ttc or 0.0) - float(cmd.montant_paye or 0.0)), 3)
    if nb_impayees == 0 or reste <= 0.005:
        raise ValueError("Aucun montant impayé restant sur cette table.")

    cmd.statut = "ENCAISSE_SERVEUR"
    cmd.mode_paiement_serveur = (mode_paiement or "Espèces").strip()[:30]
    tbl: Any = session.get(TableRestaurant, cmd.table_id)
    if tbl is not None:
        tbl.statut = "LIBRE"
    session.flush()
    return cmd


def lister_tables_en_attente_caisse(session: Any, societe_id: int) -> dict[str, list[dict[str, Any]]]:
    """Retourne les tables ouvertes (`OUVERTE`/`ADDITION`) et les remises serveurs (`ENCAISSE_SERVEUR`)
    à encaisser sur la Caisse Tactile POS."""
    from models import CommandeTable, TableRestaurant

    tmap = {int(t.id): str(t.nom) for t in session.query(TableRestaurant).filter_by(societe_id=societe_id).all()}
    cmds: list[Any] = (
        session.query(CommandeTable)
        .filter(
            CommandeTable.societe_id == societe_id,
            CommandeTable.statut.in_(["OUVERTE", "ADDITION", "ENCAISSE_SERVEUR"]),
        )
        .order_by(CommandeTable.opened_at.asc())
        .all()
    )
    ouvertes: list[dict[str, Any]] = []
    remises_serveurs: list[dict[str, Any]] = []
    for c in cmds:
        reste = round(max(0.0, float(c.total_ttc or 0.0) - float(c.montant_paye or 0.0)), 3)
        row = {
            "commande_id": int(c.id),
            "table_id": int(c.table_id),
            "table_nom": tmap.get(int(c.table_id), f"Table #{c.table_id}"),
            "numero_note": str(c.numero_note),
            "serveur_id": int(c.serveur_id) if c.serveur_id is not None else None,
            "serveur_nom": str(c.serveur_nom or "Serveur"),
            "nb_couverts": int(c.nb_couverts or 1),
            "statut": str(c.statut),
            "total_ttc": round(float(c.total_ttc or 0.0), 3),
            "reste_a_payer": reste,
            "mode_paiement_serveur": str(getattr(c, "mode_paiement_serveur", None) or "Espèces"),
        }
        if c.statut == "ENCAISSE_SERVEUR":
            remises_serveurs.append(row)
        else:
            ouvertes.append(row)
    return {"tables_ouvertes": ouvertes, "remises_serveurs": remises_serveurs}


def valider_encaissement_serveur_en_caisse(
    db_manager: Any,
    session: Any,
    societe_id: int,
    commande_id: int,
    caisse_id: Optional[int] = None,
    depot_id: Optional[int] = None,
    caisse_code: str = "POS",
    caissier_nom: str = "Caissier",
    mode_paiement: Optional[str] = None,
    client_nom: str = "Client Comptoir",
    local_db_path: Optional[str] = None,
) -> dict[str, Any]:
    """Valide et encaisse sur la Caisse Tactile POS une table pré-encaissée par un serveur (`ENCAISSE_SERVEUR`).
    Génère le Ticket POS (= BL validé + Règlement) rattaché à la caisse POS active."""
    from models import CommandeTable, LigneCommandeTable
    from pos_offline_manager import enregistrer_ticket_caisse

    cmd: Any = session.query(CommandeTable).filter_by(id=commande_id, societe_id=societe_id).first()
    if cmd is None or cmd.statut != "ENCAISSE_SERVEUR":
        raise ValueError("Commande en attente de remise serveur introuvable.")

    lgs: list[Any] = (
        session.query(LigneCommandeTable)
        .filter(
            LigneCommandeTable.commande_id == cmd.id,
            LigneCommandeTable.statut_preparation != "ANNULE",
            LigneCommandeTable.est_payee.is_(False),
        )
        .order_by(LigneCommandeTable.id)
        .all()
    )
    if not lgs:
        raise ValueError("Aucune ligne impayée sur cette remise serveur.")

    panier = [
        {
            "article_id": lg.article_id,
            "reference": str(lg.reference or ""),
            "designation": str(lg.designation),
            "quantite": float(lg.quantite),
            "prix_vente_ht": float(lg.prix_unitaire_ht),
            "taux_tva": float(lg.taux_tva),
            "soumis_fodec": bool(lg.soumis_fodec),
        }
        for lg in lgs
    ]
    mode_use = mode_paiement or str(getattr(cmd, "mode_paiement_serveur", None) or "Espèces")
    tck = enregistrer_ticket_caisse(
        db_manager,
        societe_id,
        panier,
        mode_paiement=mode_use,
        montant_recu=None,
        caissier=f"{caissier_nom} (Srv: {cmd.serveur_nom})",
        client_nom=client_nom,
        local_db_path=local_db_path,
        depot_id=depot_id if depot_id is not None else cmd.depot_id,
        caisse_id=caisse_id,
        caisse_code=caisse_code,
    )
    for lg in lgs:
        lg.est_payee = True
        lg.statut_preparation = "SERVI"
    cmd.montant_paye = round(float(cmd.montant_paye or 0.0) + float(tck["total_ttc"]), 3)
    cmd.ticket_uuid = str(tck["ticket_uuid"])
    if caisse_id is not None:
        cmd.caisse_id = caisse_id
    cmd.statut = "PAYEE"
    cmd.closed_at = datetime.now()
    session.flush()
    return {"ticket": tck, "commande_id": int(cmd.id), "statut": "PAYEE"}


def valider_remise_groupee_serveur_en_caisse(
    db_manager: Any,
    session: Any,
    societe_id: int,
    serveur_id: Optional[int] = None,
    serveur_nom: Optional[str] = None,
    commande_ids: Optional[list[int]] = None,
    caisse_id: Optional[int] = None,
    depot_id: Optional[int] = None,
    caisse_code: str = "POS",
    caissier_nom: str = "Caissier",
    local_db_path: Optional[str] = None,
) -> dict[str, Any]:
    """Encaisse en une seule opération tout ou partie (commande_ids) des tables ENCAISSE_SERVEUR d'un serveur."""
    from models import CommandeTable

    q = session.query(CommandeTable).filter_by(societe_id=societe_id, statut="ENCAISSE_SERVEUR")
    if serveur_id is not None:
        q = q.filter(CommandeTable.serveur_id == serveur_id)
    elif serveur_nom:
        q = q.filter(CommandeTable.serveur_nom == serveur_nom)
    if commande_ids is not None:
        ids_clean = list(commande_ids)
        if not ids_clean:
            raise ValueError("Aucune table sélectionnée pour la remise serveur.")
        q = q.filter(CommandeTable.id.in_(ids_clean))
    cmds: list[Any] = q.order_by(CommandeTable.opened_at).all()
    if not cmds:
        raise ValueError("Aucune remise serveur en attente d'encaissement.")

    cmd_ids = [int(c.id) for c in cmds]
    resultats: list[dict[str, Any]] = []
    total_enc = 0.0
    for cid in cmd_ids:
        res = valider_encaissement_serveur_en_caisse(
            db_manager, session, societe_id, cid,
            caisse_id=caisse_id, depot_id=depot_id,
            caisse_code=caisse_code, caissier_nom=caissier_nom,
            local_db_path=local_db_path,
        )
        session.commit()
        resultats.append(res)
        total_enc = round(total_enc + float(res["ticket"]["total_ttc"]), 3)
    return {"nb_commandes": len(resultats), "total_ttc": total_enc, "commandes": resultats}


def lister_suivi_remises_serveurs(
    session: Any,
    societe_id: int,
    serveur_id: Optional[int] = None,
    statut_filtre: str = "TOUS",
) -> list[dict[str, Any]]:
    """Retourne l'historique et le suivi en temps réel des tables payées chez les serveurs.

    statut_filtre: 'ENCAISSE_SERVEUR' | 'PAYEE' | 'TOUS'
    """
    from models import CaissePoste, CommandeTable, TableRestaurant

    tbls = {int(t.id): str(t.nom) for t in session.query(TableRestaurant).filter_by(societe_id=societe_id).all()}
    caisses = {int(c.id): str(c.code) for c in session.query(CaissePoste).filter_by(societe_id=societe_id).all()}

    q = session.query(CommandeTable).filter(CommandeTable.societe_id == societe_id)
    if serveur_id is not None:
        q = q.filter(CommandeTable.serveur_id == serveur_id)
    if statut_filtre == "ENCAISSE_SERVEUR":
        q = q.filter(CommandeTable.statut == "ENCAISSE_SERVEUR")
    elif statut_filtre == "PAYEE":
        q = q.filter(CommandeTable.statut == "PAYEE", CommandeTable.mode_paiement_serveur.isnot(None))
    else:
        q = q.filter(
            (CommandeTable.statut == "ENCAISSE_SERVEUR")
            | ((CommandeTable.statut == "PAYEE") & (CommandeTable.mode_paiement_serveur.isnot(None)))
        )

    cmds: list[Any] = q.order_by(CommandeTable.opened_at.desc()).all()
    out: list[dict[str, Any]] = []
    for c in cmds:
        reste = round(max(0.0, float(c.total_ttc or 0.0) - float(c.montant_paye or 0.0)), 3)
        montant_remise = reste if str(c.statut) == "ENCAISSE_SERVEUR" else round(float(c.total_ttc or 0.0), 3)
        out.append({
            "commande_id": int(c.id),
            "numero_note": str(c.numero_note),
            "table_nom": tbls.get(int(c.table_id), f"Table #{c.table_id}"),
            "serveur_id": int(c.serveur_id) if c.serveur_id is not None else None,
            "serveur_nom": str(c.serveur_nom or "Serveur"),
            "mode_paiement": str(c.mode_paiement_serveur or "Espèces"),
            "total_ttc": montant_remise,
            "total_note_ttc": round(float(c.total_ttc or 0.0), 3),
            "montant_deja_paye": round(float(c.montant_paye or 0.0), 3),
            "statut": str(c.statut),
            "opened_at": c.opened_at,
            "closed_at": c.closed_at,
            "caisse_code": caisses.get(int(c.caisse_id), "") if c.caisse_id is not None else "",
            "ticket_uuid": str(c.ticket_uuid or ""),
        })
    return out


def calculer_statistiques_serveurs(session: Any, societe_id: int) -> list[dict[str, Any]]:
    """Calcule le CA, tables servies, couverts, commissions ET le solde en main (ENCAISSE_SERVEUR) par serveur."""
    from models import CommandeTable, ServeurRestaurant

    srvs = {int(s.id): s for s in session.query(ServeurRestaurant).filter_by(societe_id=societe_id).all()}
    cmds: list[Any] = (
        session.query(CommandeTable)
        .filter(
            CommandeTable.societe_id == societe_id,
            CommandeTable.statut.in_(["PAYEE", "ENCAISSE_SERVEUR"]),
        )
        .all()
    )
    agg: dict[str, dict[str, Any]] = {}
    for c in cmds:
        key = str(c.serveur_id or c.serveur_nom or "Serveur")
        srv = srvs.get(int(c.serveur_id)) if c.serveur_id else None
        if key not in agg:
            agg[key] = {
                "serveur_id": c.serveur_id,
                "serveur_nom": str(srv.nom) if srv else str(c.serveur_nom or "Serveur"),
                "taux_commission_pct": float(srv.taux_commission_pct) if srv else 0.0,
                "nb_tables": 0,
                "nb_couverts": 0,
                "ca_ttc": 0.0,
                "commission": 0.0,
                "nb_tables_en_attente": 0,
                "montant_a_remettre": 0.0,
            }
        a = agg[key]
        if str(c.statut) == "ENCAISSE_SERVEUR":
            reste = round(max(0.0, float(c.total_ttc or 0.0) - float(c.montant_paye or 0.0)), 3)
            a["nb_tables_en_attente"] += 1
            a["montant_a_remettre"] = round(a["montant_a_remettre"] + reste, 3)
        else:
            a["nb_tables"] += 1
            a["nb_couverts"] += int(c.nb_couverts or 0)
            a["ca_ttc"] = round(a["ca_ttc"] + float(c.total_ttc or 0.0), 3)
            a["commission"] = round(a["ca_ttc"] * a["taux_commission_pct"] / 100.0, 3)
    return sorted(agg.values(), key=lambda x: (x["montant_a_remettre"], x["ca_ttc"]), reverse=True)


# ══════════════════════════════════════════════════════════════════════════════
# MULTI-CUISINES / MULTI-BARS : POSTES DE PRÉPARATION & IMPRESSION SÉPARÉE 80mm
# ══════════════════════════════════════════════════════════════════════════════

def creer_poste_preparation(
    session: Any,
    societe_id: int,
    code: str,
    nom: str,
    type_poste: str = "CUISINE",
    imprimante_nom: str = "",
    zone_id: Optional[int] = None,
    categories_mots_cles: str = "",
    est_defaut: bool = False,
) -> Any:
    """Crée un poste de préparation (Cuisine 1, Pizzeria, Bar Salle, Bar Terrasse...) avec son imprimante."""
    from models import PostePreparation

    c = (code or "").strip().upper()
    if not c or not (nom or "").strip():
        raise ValueError("Code et nom du poste de préparation obligatoires.")
    if est_defaut:
        session.query(PostePreparation).filter_by(societe_id=societe_id).update({"est_defaut": False})
    p: Any = PostePreparation(
        societe_id=societe_id,
        code=c[:30],
        nom=nom.strip()[:120],
        type_poste=(type_poste or "CUISINE").strip().upper()[:20],
        imprimante_nom=(imprimante_nom or "").strip()[:160] or None,
        zone_id=zone_id,
        categories_mots_cles=(categories_mots_cles or "").strip()[:300] or None,
        est_defaut=est_defaut,
        actif=True,
    )
    session.add(p)
    session.flush()
    return p


def resoudre_poste_preparation(
    session: Any,
    societe_id: int,
    article: Any,
    zone_id: Optional[int] = None,
) -> str:
    """Détermine le poste de préparation cible (code) selon la catégorie/désignation et la zone de salle.

    Priorité :
    1. Poste configuré correspondant à la fois à la `zone_id` ET aux mots-clés de l'article.
    2. Poste configuré (sans restriction de zone) correspondant aux mots-clés de l'article.
    3. Poste par défaut configuré (`est_defaut=True`).
    4. Fallback automatique `BAR` (si boisson/café/jus/thé) sinon `CUISINE`.
    """
    from models import PostePreparation

    hay = f"{getattr(article, 'categorie', '') or ''} {getattr(article, 'designation', '') or ''}".lower()
    postes: list[Any] = (
        session.query(PostePreparation)
        .filter_by(societe_id=societe_id, actif=True)
        .order_by(PostePreparation.id)
        .all()
    )

    def _matches_kw(p_obj: Any) -> bool:
        raw = str(p_obj.categories_mots_cles or "").strip().lower()
        if not raw:
            return False
        kws = [k.strip() for k in raw.replace(";", ",").split(",") if k.strip()]
        return any(k in hay for k in kws)

    if zone_id is not None:
        for p in postes:
            if p.zone_id == zone_id and _matches_kw(p):
                return str(p.code)
    for p in postes:
        if p.zone_id is None and _matches_kw(p):
            return str(p.code)
    for p in postes:
        if bool(p.est_defaut):
            return str(p.code)

    if any(k in hay for k in ("boisson", "café", "cafe", "bar", "jus", "thé", "the")):
        return "BAR"
    return "CUISINE"


def generer_bon_preparation_pdf(
    output_path: str,
    poste_nom: str,
    table_nom: str,
    serveur_nom: str,
    numero_note: str,
    lignes: list[dict[str, Any]],
    imprimante_nom: str = "",
) -> str:
    """Génère un Bon de Préparation thermique 80 mm dédié à UNE cuisine ou UN bar précis."""
    import html as _html
    from reportlab.lib.enums import TA_CENTER, TA_LEFT
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer

    h_mm = max(95, 65 + len(lignes) * 14)
    doc = SimpleDocTemplate(
        output_path,
        pagesize=(80 * mm, h_mm * mm),
        leftMargin=4 * mm, rightMargin=4 * mm, topMargin=4 * mm, bottomMargin=4 * mm,
    )
    base = getSampleStyleSheet()
    st_h = ParagraphStyle("KH", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=11, leading=13, alignment=TA_CENTER)
    st_s = ParagraphStyle("KS", parent=base["Normal"], fontName="Helvetica", fontSize=8, leading=10, alignment=TA_CENTER)
    st_i = ParagraphStyle("KI", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=9.5, leading=12, alignment=TA_LEFT)
    st_n = ParagraphStyle("KN", parent=base["Normal"], fontName="Helvetica-Oblique", fontSize=8.5, leading=10.5, alignment=TA_LEFT)

    story: list[Any] = [
        Paragraph(f"*** {_html.escape(poste_nom.upper())} ***", st_h),
        Paragraph(f"Table : <b>{_html.escape(table_nom)}</b>  ·  Serveur : {_html.escape(serveur_nom)}", st_s),
        Paragraph(f"{datetime.now().strftime('%d/%m/%Y %H:%M')}  ·  Note : {_html.escape(numero_note)}", st_s),
    ]
    if imprimante_nom:
        story.append(Paragraph(f"Imprimante : {_html.escape(imprimante_nom)}", st_s))
    story.extend([Spacer(1, 2 * mm), HRFlowable(width="100%", thickness=0.9), Spacer(1, 2 * mm)])

    for lg in lignes:
        story.append(Paragraph(f"{float(lg['quantite']):g} × {_html.escape(str(lg['designation']))}", st_i))
        note = str(lg.get("note_cuisson") or "").strip()
        if note:
            story.append(Paragraph(f"   → NOTE : <b>{_html.escape(note)}</b>", st_n))
        story.append(Spacer(1, 1.5 * mm))

    story.append(HRFlowable(width="100%", thickness=0.6))
    doc.build(story)
    return output_path


def _envoyer_escpos_tcp(ip_port: str, poste_nom: str, table_nom: str, serveur_nom: str, lignes: list[dict[str, Any]]) -> bool:
    """Envoie un bon texte brut ESC/POS sur une imprimante thermique réseau IP:PORT (ex: 192.168.1.50:9100)."""
    import socket

    host, port_s = ip_port.rsplit(":", 1)
    port = int(port_s)
    lines = [
        f"*** {poste_nom.upper()} ***",
        f"Table: {table_nom} | Serveur: {serveur_nom}",
        datetime.now().strftime("%d/%m/%Y %H:%M"),
        "-" * 32,
    ]
    for lg in lignes:
        lines.append(f"{float(lg['quantite']):g}x {lg['designation']}")
        if lg.get("note_cuisson"):
            lines.append(f"  -> {lg['note_cuisson']}")
    lines.extend(["-" * 32, "\n\n\n"])
    payload = ("\n".join(lines)).encode("cp850", errors="replace") + b"\x1d\x56\x41\x10"  # Cut paper
    with socket.create_connection((host.strip(), port), timeout=3) as sock:
        sock.sendall(payload)
    return True


def imprimer_bons_preparation_par_poste(
    session: Any,
    societe_id: int,
    commande_id: int,
    output_dir: Optional[str] = None,
    auto_send_printer: bool = False,
) -> list[dict[str, Any]]:
    """Envoie les nouvelles lignes en préparation et génère 1 Bon 80 mm séparé par Cuisine/Bar,
    avec routage vers l'imprimante dédiée de chaque poste (Windows ou réseau IP:9100)."""
    import os
    import tempfile
    from models import CommandeTable, PostePreparation, TableRestaurant

    bons = envoyer_en_preparation(session, societe_id, commande_id)
    if not bons:
        return []

    cmd: Any = session.get(CommandeTable, commande_id)
    tbl: Any = session.get(TableRestaurant, cmd.table_id) if cmd else None
    table_nom = str(tbl.nom) if tbl else "Table"
    serveur_nom = str(cmd.serveur_nom) if cmd else "Serveur"
    num_note = str(cmd.numero_note) if cmd else ""

    postes_map = {
        str(p.code).upper(): p
        for p in session.query(PostePreparation).filter_by(societe_id=societe_id, actif=True).all()
    }
    base_dir = output_dir or tempfile.gettempdir()
    os.makedirs(base_dir, exist_ok=True)

    results: list[dict[str, Any]] = []
    for poste_code, items in bons.items():
        p_obj = postes_map.get(poste_code.upper())
        p_nom = str(p_obj.nom) if p_obj else poste_code
        imp_nom = str(p_obj.imprimante_nom or "") if p_obj else ""
        safe_code = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in poste_code)
        pdf_path = os.path.join(base_dir, f"bon_{safe_code}_{commande_id}_{datetime.now().strftime('%H%M%S')}.pdf")
        generer_bon_preparation_pdf(pdf_path, p_nom, table_nom, serveur_nom, num_note, items, imprimante_nom=imp_nom)

        printed = False
        if auto_send_printer and imp_nom:
            try:
                if ":" in imp_nom and imp_nom.rsplit(":", 1)[1].isdigit():
                    printed = _envoyer_escpos_tcp(imp_nom, p_nom, table_nom, serveur_nom, items)
                elif os.name == "nt":
                    import subprocess
                    subprocess.Popen(["cmd", "/c", "start", "/min", "", pdf_path], shell=False)
                    printed = True
            except Exception:
                printed = False

        results.append({
            "poste_code": poste_code,
            "poste_nom": p_nom,
            "imprimante_nom": imp_nom,
            "pdf_path": pdf_path,
            "nb_lignes": len(items),
            "printed": printed,
        })
    return results
