# -*- coding: utf-8 -*-
"""Mini-serveur Web Wi-Fi local (stdlib Python, zéro dépendance) pour les terminaux
mobiles des serveurs (Smartphones / Tablettes Android & iOS en Wi-Fi local).

Endpoints :
- GET  /                   -> Interface Web tactile mobile (PIN serveur -> Tables -> Saisie Commande -> Envoi Cuisine)
- POST /api/login          -> Authentification serveur par PIN
- GET  /api/tables         -> Liste des zones, tables et commandes ouvertes
- GET  /api/articles       -> Catalogue des plats/boissons actifs
- POST /api/table/open     -> Ouvre une table (table_id, serveur_id, nb_couverts)
- POST /api/table/add      -> Ajoute un article à la table (commande_id, article_id, quantite, note_cuisson)
- POST /api/table/send     -> Envoie les lignes en Cuisine/Bar (commande_id)
"""
from __future__ import annotations

import json
import secrets
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Optional

_MOBILE_HTML = """<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>GestionERP — Terminal Serveur</title>
<style>
body{font-family:system-ui,sans-serif;margin:0;background:#0f172a;color:#f8fafc}
header{background:#1e3a8a;padding:12px 16px;display:flex;justify-content:space-between;align-items:center}
.wrap{padding:12px;max-width:720px;margin:auto}
.card{background:#1e293b;border-radius:12px;padding:14px;margin-bottom:12px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:10px}
button{border:none;border-radius:10px;padding:12px;font-weight:700;cursor:pointer;color:#fff;background:#2563eb}
button.free{background:#16a34a} button.busy{background:#d97706} button.bill{background:#0284c7}
button.send{background:#7c3aed;width:100%;margin-top:8px}
input,select{width:100%;padding:10px;border-radius:8px;border:1px solid #334155;background:#0f172a;color:#fff;box-sizing:border-box;margin:6px 0}
.small{font-size:12px;color:#94a3b8}
</style></head><body>
<header><b>🍽️ Terminal Serveur</b><span id="srvName">Non connecté</span></header>
<div class="wrap">
  <div id="loginBox" class="card">
    <h3>Connexion rapide par PIN</h3>
    <input id="pin" type="password" inputmode="numeric" placeholder="Code PIN serveur (ex: 1234)">
    <button onclick="doLogin()" style="width:100%">Entrer</button>
    <p id="err" class="small" style="color:#f87171"></p>
  </div>
  <div id="mainBox" style="display:none">
    <div class="card"><h3>Plan de Salle</h3><div id="tables" class="grid"></div></div>
    <div id="orderBox" class="card" style="display:none">
      <h3 id="tblTitle">Table</h3>
      <select id="artSel"></select>
      <input id="note" placeholder="Note cuisson / commentaire (ex: bien cuit, sans oignon)">
      <button onclick="addArt()" style="width:100%">➕ Ajouter à la table</button>
      <div id="lines" style="margin-top:10px"></div>
      <button class="send" onclick="sendKitchen()">🔥 Envoyer en Cuisine / Bar</button>
      <div style="display:flex;gap:8px;margin-top:10px">
        <select id="payMode" style="margin:0;flex:1">
          <option value="Espèces">💵 Espèces</option>
          <option value="Carte bancaire">💳 Carte bancaire</option>
          <option value="Tickets Restaurant">🎟️ Tickets Restaurant</option>
          <option value="Chèque">🧾 Chèque</option>
        </select>
        <button onclick="markPaidSrv()" style="background:#EA580C;flex:1">🧑‍🍽️ Encaissé Serveur</button>
      </div>
    </div>
  </div>
</div>
<script>
let srv=null, srvToken='', curCmd=null, arts=[];
async function api(u,b){
  const h={};
  if(srvToken)h['X-Serveur-Token']=srvToken;
  if(b)h['Content-Type']='application/json';
  const r=await fetch(u,b?{method:'POST',headers:h,body:JSON.stringify(b)}:{headers:h});
  return r.json();
}
async function doLogin(){
  const res=await api('/api/login',{pin:document.getElementById('pin').value});
  if(!res.ok){document.getElementById('err').textContent=res.error||'PIN invalide';return;}
  srv=res.serveur; srvToken=res.token||''; document.getElementById('srvName').textContent='👤 '+srv.nom;
  document.getElementById('loginBox').style.display='none'; document.getElementById('mainBox').style.display='block';
  const aRes=await api('/api/articles'); arts=aRes.articles||[];
  const sel=document.getElementById('artSel'); sel.innerHTML='';
  arts.forEach(a=>{const o=document.createElement('option');o.value=a.id;o.textContent=a.designation+' ('+a.prix_ttc.toFixed(3)+' DT)';sel.appendChild(o);});
  loadTables();
}
async function loadTables(){
  const res=await api('/api/tables'); const box=document.getElementById('tables'); box.innerHTML='';
  (res.tables||[]).forEach(t=>{
    const b=document.createElement('button');
    b.className=t.statut==='LIBRE'?'free':(t.statut==='ADDITION'?'bill':'busy');
    b.innerHTML=t.nom+'<br><span class="small" style="color:#fff">'+(t.total_ttc>0?t.total_ttc.toFixed(3)+' DT':t.statut)+'</span>';
    b.onclick=()=>openTbl(t);
    box.appendChild(b);
  });
}
async function openTbl(t){
  const res=await api('/api/table/open',{table_id:t.id,serveur_id:srv.id,nb_couverts:2});
  if(!res.ok)return alert(res.error);
  curCmd=res.commande_id;
  document.getElementById('tblTitle').textContent='🍽️ '+t.nom+' — Note #'+curCmd;
  document.getElementById('orderBox').style.display='block';
  renderLines(res.lignes||[]);
  loadTables();
}
function renderLines(lgs){
  document.getElementById('lines').innerHTML=lgs.map(l=>'<div>• '+l.quantite+'× '+l.designation+' ('+l.statut+')</div>').join('')||'<div class="small">Aucun article</div>';
}
async function addArt(){
  if(!curCmd)return alert('Sélectionnez d\'abord une table.');
  const aid=parseInt(document.getElementById('artSel').value);
  const res=await api('/api/table/add',{commande_id:curCmd,article_id:aid,quantite:1,note_cuisson:document.getElementById('note').value});
  if(res.ok){document.getElementById('note').value='';renderLines(res.lignes||[]);loadTables();}
  else alert(res.error||'Erreur');
}
async function sendKitchen(){
  if(!curCmd)return alert('Sélectionnez d\'abord une table.');
  const res=await api('/api/table/send',{commande_id:curCmd});
  if(res.ok){alert('Envoyé en Cuisine/Bar ✅');renderLines(res.lignes||[]);}
  else alert(res.error||'Erreur');
}
async function markPaidSrv(){
  if(!curCmd)return alert('Sélectionnez d\'abord une table.');
  const mode=document.getElementById('payMode').value;
  if(!confirm('Confirmer encaissement par serveur ('+mode+') ? La table sera libérée et la somme mise en attente en Caisse POS.'))return;
  const res=await api('/api/table/encaisse-serveur',{commande_id:curCmd,mode_paiement:mode});
  if(!res.ok)return alert(res.error||'Erreur');
  alert('Table libérée 🟢 — Remise '+res.total_ttc.toFixed(3)+' DT ('+mode+') en attente Caisse POS.');
  curCmd=null; document.getElementById('orderBox').style.display='none'; loadTables();
}
</script></body></html>"""


def get_local_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return str(ip)
    except Exception:
        return "127.0.0.1"


class RestaurationMobileServer:
    """Serveur HTTP local multi-thread pour terminaux mobiles serveurs."""

    def __init__(self, db_manager: Any, societe_id: int, host: str = "0.0.0.0", port: int = 8765):
        self.db_manager = db_manager
        self.societe_id = societe_id
        self.host = host
        self.port = port
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._tokens: dict[str, dict[str, Any]] = {}
        self._tokens_lock = threading.Lock()

    @property
    def is_running(self) -> bool:
        return self._httpd is not None

    @property
    def url(self) -> str:
        return f"http://{get_local_lan_ip()}:{self.port}/"

    def start(self) -> str:
        if self._httpd is not None:
            return self.url
        dbm = self.db_manager
        soc_id = self.societe_id
        tokens = self._tokens
        tokens_lock = self._tokens_lock

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send_json(self, payload: dict[str, Any], code: int = 200) -> None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _read_json(self) -> dict[str, Any]:
                ln = int(self.headers.get("Content-Length") or 0)
                if ln <= 0:
                    return {}
                return json.loads(self.rfile.read(ln).decode("utf-8"))

            def _require_auth(self) -> Optional[dict[str, Any]]:
                tok = (self.headers.get("X-Serveur-Token") or "").strip()
                if not tok:
                    auth = (self.headers.get("Authorization") or "").strip()
                    if auth.lower().startswith("bearer "):
                        tok = auth[7:].strip()
                with tokens_lock:
                    srv_info = tokens.get(tok) if tok else None
                if srv_info is None:
                    self._send_json({"ok": False, "error": "Authentification serveur requise"}, 401)
                    return None
                return srv_info

            def do_GET(self) -> None:
                if self.path == "/" or self.path.startswith("/?"):
                    raw = _MOBILE_HTML.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return

                if self._require_auth() is None:
                    return

                s = dbm.get_session()
                if not s:
                    self._send_json({"ok": False, "error": "Base indisponible"}, 503)
                    return
                try:
                    if self.path == "/api/tables":
                        from models import CommandeTable, TableRestaurant
                        tbls: list[Any] = s.query(TableRestaurant).filter_by(societe_id=soc_id, actif=True).order_by(TableRestaurant.id).all()
                        cmds_open = {
                            int(c.table_id): c
                            for c in s.query(CommandeTable)
                            .filter(CommandeTable.societe_id == soc_id, CommandeTable.statut.in_(["OUVERTE", "ADDITION"]))
                            .all()
                        }
                        out = []
                        for t in tbls:
                            c = cmds_open.get(int(t.id))
                            reste = max(0.0, float(c.total_ttc or 0.0) - float(c.montant_paye or 0.0)) if c else 0.0
                            out.append({
                                "id": int(t.id),
                                "code": str(t.code),
                                "nom": str(t.nom),
                                "statut": str(t.statut),
                                "total_ttc": round(reste, 3),
                            })
                        self._send_json({"ok": True, "tables": out})
                    elif self.path == "/api/articles":
                        from models import Article
                        arts: list[Any] = s.query(Article).filter_by(societe_id=soc_id, actif=True).order_by(Article.designation).limit(300).all()
                        out_a = [
                            {
                                "id": int(a.id),
                                "designation": str(a.designation),
                                "prix_ttc": round(
                                    float(a.prix_vente_ht or 0.0)
                                    * (1.01 if bool(getattr(a, "soumis_fodec", False)) else 1.0)
                                    * (1.0 + float(a.taux_tva or 19.0) / 100.0),
                                    3,
                                ),
                            }
                            for a in arts
                        ]
                        self._send_json({"ok": True, "articles": out_a})
                    else:
                        self._send_json({"ok": False, "error": "Not found"}, 404)
                finally:
                    s.close()

            def do_POST(self) -> None:
                body = self._read_json()
                s = dbm.get_session()
                if not s:
                    self._send_json({"ok": False, "error": "Base indisponible"}, 503)
                    return
                try:
                    from models import LigneCommandeTable
                    from restauration_engine import (
                        ajouter_article_commande_table,
                        authentifier_serveur_pin,
                        envoyer_en_preparation,
                        ouvrir_table,
                    )

                    def _dump_lgs(cid: int) -> list[dict[str, Any]]:
                        return [
                            {"id": int(l.id), "designation": str(l.designation), "quantite": float(l.quantite), "statut": str(l.statut_preparation)}
                            for l in s.query(LigneCommandeTable).filter_by(commande_id=cid).order_by(LigneCommandeTable.id).all()
                            if l.statut_preparation != "ANNULE"
                        ]

                    if self.path == "/api/login":
                        srv = authentifier_serveur_pin(s, soc_id, str(body.get("pin") or ""))
                        if srv is None:
                            self._send_json({"ok": False, "error": "Code PIN serveur inconnu"}, 401)
                            return
                        tok = secrets.token_hex(16)
                        srv_info = {"id": int(srv.id), "nom": str(srv.nom)}
                        with tokens_lock:
                            tokens[tok] = srv_info
                        self._send_json({"ok": True, "token": tok, "serveur": srv_info})
                        return

                    auth_srv = self._require_auth()
                    if auth_srv is None:
                        return

                    if self.path == "/api/table/open":
                        cmd = ouvrir_table(
                            s, soc_id, int(body["table_id"]),
                            serveur_id=int(auth_srv["id"]),
                            nb_couverts=int(body.get("nb_couverts") or 2),
                        )
                        s.commit()
                        self._send_json({"ok": True, "commande_id": int(cmd.id), "lignes": _dump_lgs(int(cmd.id))})
                    elif self.path == "/api/table/add":
                        cid = int(body["commande_id"])
                        ajouter_article_commande_table(
                            s, soc_id, cid, int(body["article_id"]),
                            quantite=float(body.get("quantite") or 1.0),
                            note_cuisson=str(body.get("note_cuisson") or ""),
                        )
                        s.commit()
                        self._send_json({"ok": True, "lignes": _dump_lgs(cid)})
                    elif self.path == "/api/table/send":
                        cid = int(body["commande_id"])
                        bons = envoyer_en_preparation(s, soc_id, cid)
                        s.commit()
                        self._send_json({"ok": True, "bons": bons, "lignes": _dump_lgs(cid)})
                    elif self.path == "/api/table/encaisse-serveur":
                        from restauration_engine import marquer_encaisse_par_serveur
                        cid = int(body["commande_id"])
                        mode = str(body.get("mode_paiement") or "Espèces")
                        cmd_p = marquer_encaisse_par_serveur(s, soc_id, cid, mode_paiement=mode)
                        s.commit()
                        reste = round(max(0.0, float(cmd_p.total_ttc or 0.0) - float(cmd_p.montant_paye or 0.0)), 3)
                        self._send_json({
                            "ok": True,
                            "commande_id": int(cmd_p.id),
                            "total_ttc": reste,
                            "total_note_ttc": round(float(cmd_p.total_ttc or 0.0), 3),
                            "statut": str(cmd_p.statut),
                        })
                    else:
                        self._send_json({"ok": False, "error": "Not found"}, 404)
                except Exception as e:
                    s.rollback()
                    self._send_json({"ok": False, "error": str(e)}, 400)
                finally:
                    s.close()

        self._httpd = ThreadingHTTPServer((self.host, self.port), _Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self.url

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
            self._thread = None
