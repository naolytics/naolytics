"""Le serveur du cockpit de {{ENTREPRISE}} — l'API et le front.

En ligne, c'est le composant `web` du déploiement (`deploy/`) : le cockpit
naît là, à l'étape 2 de l'installation, qui ne lance rien sur le poste.
Sur le poste, ensuite, à la demande :

    .venv/bin/python -m bi.server          # http://127.0.0.1:8000
    BI_PORT_POSTE=8001 .venv/bin/python -m bi.server   # le 8000 est déjà pris

Tout le socle (les routes des KPI, la santé, la licence, la calibration,
les rapports, le magasin des notes, les comptes, les vues de
l'installation et de la doctrine, les statiques) vient de
`core/server_core.py` (managé) : ce fichier ne garde que le BRANCHEMENT —
le MCP, la console SQL, et l'appel à `monter_socle`. L'ordre compte :

1. le `.env` du poste est chargé AVANT de lire une variable (une variable
   déjà posée dans l'environnement gagne) ;
2. le MCP est monté AVANT le socle, dont le montage `/static` avale tout ce
   qui n'est pas déjà routé — et son `lifespan` ouvre le groupe de tâches
   du SDK, sans lequel chaque appel MCP répond 500 ;
3. `/healthz` ne touche jamais la base : c'est la sonde de la plateforme.

Les COMPTES sont la porte, toujours — sur le poste comme sur la
plateforme : le socle les monte lui-même (`comptes_core`), et personne
n'entre sans le sien. Le premier compte, un superadmin, se crée EN LIGNE,
sur le cockpit déployé, par le lien d'ouverture, que l'agent émet depuis
le poste :

    .venv/bin/python -m core.comptes_core ouverture --url https://<adresse du cockpit>

La commande l'ouvre dans le navigateur de la personne, sans l'imprimer :
« Créer le premier compte », l'email, le mot de passe choisi deux fois. Le
socle n'accepte cette création qu'avec le code du lien — un seul usage,
une heure — et tant qu'aucun compte n'existe : le web déployé démarre donc
sur une base sans aucun compte, et son journal le dit ; sur des comptes
dont aucun superadmin n'entre, il refuse toujours de démarrer. Sans code,
la création n'est permise qu'à une requête du poste, sur un serveur lancé
ici (une démonstration). Les suivants se créent dans « Comptes », avec un
lien d'activation. `/healthz` reste hors de la porte (la
sonde de la plateforme), le MCP et l'OAuth portent leur propre identité
(un compte, par OAuth ou par sa clé d'API). Sur le poste (`PORT` absent),
le cockpit ne répond en plus qu'aux requêtes adressées au poste lui-même
(`Host` 127.0.0.1, localhost ou ::1 ; 421 sinon) : une page hostile qui
fait pointer son propre nom vers 127.0.0.1 (le « DNS rebinding ») ne
parle pas au cockpit depuis le navigateur du référent.

La console SQL (`/api/sql/schema`, `/api/sql/query`, le contrat que lit
`core/web/core.js`) est en LECTURE SEULE : sur la base de démonstration
(sans les tables sensibles de la base méta — comptes, jetons, journaux,
demandes, cache et historique des KPI, erreurs brutes de l'ETL… :
`db_core.TABLES_META_SENSIBLES` —, qui vivent dans le même fichier), ou
sur le profil `standard` de `.doctrine.json` (jamais
le badge d'écriture) — sous un compte, sur le profil du compte. Le core
fait le reste (`server_core.console_sql`) : il refuse ce qui n'est pas une
lecture, lit le début du résultat sans le charger en entier, et y joint
l'analyse du linter de doctrine (`bi/doctrine.py`), puis les pièges de la
doctrine vivante en base que ce profil voit.

Ce que l'agent change : rien quand l'entrepôt arrive, à l'étape 2 de
l'installation (`.doctrine.json` et le `.env` suffisent, lus au
démarrage) ; `PROFIL_CONSOLE` si le profil de lecture porte un autre nom.
"""
import contextlib
import os
import sys
from pathlib import Path

from core.sync import config as _config

ROOT = Path(__file__).resolve().parent.parent
_config.charger_env(ROOT)

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402

from core import db_core, demo_core, server_core, visibilite_core  # noqa: E402

from bi import cache, doctrine  # noqa: E402
from bi.db import DEMO, get_ctx  # noqa: E402
from bi.registry import COULOIRS, OUTILS, PORTES, TABS, VARIANTES, load_kpis  # noqa: E402

# ADAPTER si besoin : le profil de `.doctrine.json` sous lequel la console
# SQL lit quand aucun compte n'est connecté (sous un compte : son profil).
PROFIL_CONSOLE = "standard"

_LOCAL = ("127.0.0.1", "::1", "localhost")


def _hote(entete):
    """Le nom d'hôte d'un en-tête `Host`, sans son port : `[::1]:8000` → `::1`,
    `localhost:8000` → `localhost`."""
    h = (entete or "").strip().lower()
    if h.startswith("["):
        return h[1:].split("]", 1)[0]
    return h.rsplit(":", 1)[0] if h.count(":") == 1 else h


# ── le MCP, facultatif (SDK `mcp`, Python >= 3.10) ──────────────────────────
try:
    from bi import mcp_server
    _MCP_ERR = None
except Exception as _e:  # noqa: BLE001 — absent ou non configuré : le cockpit démarre
    mcp_server, _MCP_ERR = None, type(_e).__name__
    # La cause peut porter une adresse ou un chemin : au journal, jamais à la route.
    print("[cockpit] MCP indisponible (%s: %s)" % (_MCP_ERR, _e), file=sys.stderr, flush=True)


@contextlib.asynccontextmanager
async def _lifespan(_app):
    """Ouvre le groupe de tâches du MCP : un `mount()` ne lance pas le
    lifespan de la sous-application."""
    if mcp_server is None:
        yield
        return
    async with mcp_server.session_manager().run():
        yield


app = FastAPI(title="Cockpit", lifespan=_lifespan)


@app.middleware("http")
async def _poste_seul(request, call_next):
    """Sur le poste (`PORT` absent), le cockpit ne sert que le poste
    lui-même. L'adresse d'écoute (127.0.0.1) ne suffit pas : une page qui
    fait pointer son propre nom vers 127.0.0.1 parle au serveur depuis le
    navigateur du référent, et la connexion vient bien de la boucle locale.
    Ce qui la trahit est l'en-tête `Host`, qui porte son nom. Les comptes
    jugent le reste ; ce garde ferme d'abord les chemins publics (la
    connexion, le premier compte) à une page étrangère."""
    if not os.environ.get("PORT") and _hote(request.headers.get("host")) not in _LOCAL:
        port = (request.scope.get("server") or (None, None))[1] or server_core.port_poste()
        return JSONResponse(
            {"error": "hôte refusé : sur le poste, ce cockpit ne répond qu'au poste lui-même — "
                      "à faire : l'ouvrir sur http://127.0.0.1:%s" % port},
            status_code=421)
    return await call_next(request)


@app.get("/healthz")
def healthz():
    """La sonde de la plateforme — hors authentification, sans base."""
    return {"ok": True}


if mcp_server is not None:
    mcp_server.ENGINE.mount_into(app)
else:
    def _mcp_indisponible():
        return JSONResponse({"error": "MCP indisponible sur ce serveur", "cause": _MCP_ERR},
                            status_code=503)

    app.add_api_route("/mcp", _mcp_indisponible, methods=["GET", "POST"])
    app.add_api_route("/mcp/{reste:path}", _mcp_indisponible, methods=["GET", "POST"])

KPIS, LOAD_ERRORS, TAB_NOTES = load_kpis()
_dits = set()


def _last_syncs():
    """{source: 'AAAA-MM-JJ HH:MM:SS'} — la dernière synchro réussie par
    source, lue dans `run_log` (base méta). Table absente (le worker n'est
    jamais passé) : rien, sans bruit ; une autre erreur se dit une fois."""
    try:
        cur = cache._conn().cursor()
        try:
            cur.execute("SELECT `source`, MAX(`ended_at`) AS `fin` FROM %s "
                        "WHERE `status` = 'ok' GROUP BY `source`" % db_core.meta_table("run_log"))
            return {r["source"]: str(r["fin"])[:19] for r in cur.fetchall() if r["fin"]}
        finally:
            cur.close()
    except Exception as e:  # noqa: BLE001
        texte = str(e).lower()
        if not (getattr(e, "args", None) and e.args[0] == 1146) and "no such table" not in texte \
                and "doesn't exist" not in texte and "_syncs" not in _dits:
            _dits.add("_syncs")
            print("[cockpit] synchros illisibles (%s: %s)" % (type(e).__name__, e),
                  file=sys.stderr, flush=True)
        return {}


def _auteur():
    """Qui signe une note quand aucun compte n'est connecté — sous la porte
    des comptes, jamais une page ; une commande sous le badge : l'utilisateur
    SQL de `BI_DATABASE_URL`, un rôle, jamais une personne."""
    if DEMO:
        return "démonstration"
    url = os.environ.get("BI_DATABASE_URL", "").strip()
    return ((db_core.parse_any_url(url).get("user") if url else "") or "badge")[:64]


_socle = {
    "root": ROOT,
    "conn_factory": cache._conn,
    # Les rapports de conformité : les comptes sont la porte, et le profil du
    # compte doit prouver qu'il lit `meta:conformite_reports` — le socle le
    # juge lui-même. Une liste vide est cette affirmation.
    "garde": [],
    "web_dir": ROOT / "web",
    "get_ctx": get_ctx,
    "ctx_refresh": lambda: get_ctx(force=True),
    "kpis": KPIS,
    "load_errors": LOAD_ERRORS,
    "tabs": TABS,
    "tab_notes": TAB_NOTES,
    "portes": PORTES,
    "outils": OUTILS,
    "variantes": VARIANTES,
    "couloirs": COULOIRS,
    "syncs": _last_syncs,
    "cache": cache,
    "auteur": _auteur,
    "public": ["/healthz"],
    "log": lambda m: print("[socle] %s" % m, file=sys.stderr, flush=True),
}
if DEMO:
    # Sous un compte, la mesure par défaut lit `information_schema`, que la
    # base de démonstration n'a pas : aucune carte ne serait servie.
    _socle["visibilite"] = demo_core.visibilite(ROOT)
server_core.monter_socle(app, _socle)


# ── la console SQL — lecture seule ──────────────────────────────────────────
@contextlib.contextmanager
def _lecteur():
    """La connexion d'une lecture LIBRE, ouverte pour la requête et
    refermée. En démonstration : la base de démonstration, en lecture
    seule, par une connexion à elle qui ne lit jamais les tables sensibles
    de la base méta (`db_core.TABLES_META_SENSIBLES` : comptes, jetons,
    journaux, demandes, cache et historique des KPI, erreurs brutes de
    l'ETL…), ni le fichier sous les tables (`demo_core.connexion_console`)
    — elles vivent dans le même fichier, et la console est ouverte à tout
    compte. Sinon :
    le profil du compte connecté ; sans compte lu, le profil
    `PROFIL_CONSOLE`.
    Jamais le badge d'écriture : une requête libre n'a pas à pouvoir plus
    que son lecteur."""
    if DEMO:
        conn = demo_core.connexion_console(ROOT)
    else:
        conn = visibilite_core.connexion_lecteur(
            lambda: db_core.connexion_profil(PROFIL_CONSOLE, ROOT), ROOT)
    try:
        yield conn
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001 — une connexion morte n'a rien à rendre
            pass


def _bases_console():
    from etl.db_dwh import DATABASES
    return list(DATABASES)


@app.get("/api/sql/schema")
def sql_schema():
    """Bases → tables → colonnes, pour le panneau de la console."""
    try:
        if DEMO:
            return {"databases": demo_core.schema(ROOT)}
        bases = _bases_console()
        noms = [n for n, _ in bases]
        if not noms:
            return {"databases": []}
        with _lecteur() as conn:
            cur = conn.cursor()
            try:
                cur.execute(
                    "SELECT c.table_schema AS db, c.table_name AS t, c.column_name AS col, "
                    "c.column_type AS typ, c.ordinal_position AS pos "
                    "FROM information_schema.columns c WHERE c.table_schema IN (%s) "
                    "ORDER BY c.table_schema, c.table_name, c.ordinal_position"
                    % ", ".join(["%s"] * len(noms)), noms)
                lignes = cur.fetchall()
            finally:
                cur.close()
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": server_core.erreur_console(e)}, status_code=400)
    arbre = {}
    for r in lignes:
        arbre.setdefault(r["db"], {}).setdefault(r["t"], []).append(
            {"name": r["col"], "type": r["typ"]})
    descr = dict(bases)
    return {"databases": [
        {"name": db, "description": descr.get(db, ""),
         "tables": [{"name": t, "columns": cols} for t, cols in sorted(tables.items())]}
        for db, tables in sorted(arbre.items())]}


@app.post("/api/sql/query")
async def sql_query(request: Request):
    return await server_core.console_sql(request, _lecteur, doctrine.check)


# ── une route locale qui sert des données bornées ───────────────────────────
# La console lit sous le profil de son lecteur (`_lecteur`) : la base borne
# elle-même ce qu'elle rend. Une route qui sert des données lues sous le BADGE
# (un export, un PDF, une page de données) n'a pas cette borne : elle déclare
# ce qu'elle lit, et le socle en juge comme pour une carte — le profil du
# compte doit prouver chaque source (403 sinon, journalisé ; 503 si ses droits
# ne se mesurent pas). Les sources
# se vérifient au démarrage : une déclaration difforme ou vide l'arrête, au
# lieu de tout laisser passer.
#
#   @app.get("/api/export/commandes.csv",
#            dependencies=[server_core.garde_sources("dwh_ventes.commandes")])
#   def export_commandes():
#       ...
#
# « schema.table » est la forme recommandée ; « schema » vaut toutes ses tables,
# « meta:table » une table de la base méta.


def main():
    """`python -m bi.server` : uvicorn, sur le poste en 127.0.0.1:8000 (un
    autre port par `BI_PORT_POSTE`, qui reste le poste : la garde du poste
    et le premier compte tiennent) ; pour la plateforme (`PORT` posé), sur
    0.0.0.0 et ce port, en croyant les en-têtes `X-Forwarded-*` de son
    proxy — sur le poste, seulement ceux de la boucle locale (la création
    du premier compte sans code, elle, refuse toute requête qui en porte
    un). Jamais de mandataire ni de tunnel devant le serveur du poste : un
    tiers pourrait y passer pour le poste. La plateforme pose `PORT`.

    Sur le poste, le serveur se RELANCE SEUL quand un module, le `.env` ou
    `.doctrine.json` change (`core/recharge_core.py`) : ce processus
    surveille, un enfant sert. Jamais sur la plateforme (`PORT` posé) ;
    `BI_SANS_RECHARGE=1` pour l'éviter sur le poste."""
    from core import recharge_core
    plateforme = bool(os.environ.get("PORT"))
    port = int(os.environ.get("PORT") or server_core.port_poste())
    # L'essai se lie comme uvicorn (`SO_REUSEADDR`) : un port que le serveur
    # d'avant vient de rendre n'est pas « pris » (`server_core.port_libre`).
    if not plateforme and not server_core.port_libre(port):
        print("le port %d est déjà pris sur ce poste (un autre cockpit ?) — à faire : "
              "l'arrêter, ou lancer celui-ci sur un autre port : BI_PORT_POSTE=%d "
              ".venv/bin/python -m bi.server" % (port, port + 1), file=sys.stderr)
        return 1
    if recharge_core.actif():
        return recharge_core.superviser(ROOT, [sys.executable, "-m", "bi.server"])
    import uvicorn
    uvicorn.run(app, host="0.0.0.0" if plateforme else "127.0.0.1",
                port=port, access_log=False,
                proxy_headers=True,
                forwarded_allow_ips=os.environ.get("FORWARDED_ALLOW_IPS")
                or ("*" if plateforme else "127.0.0.1"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
