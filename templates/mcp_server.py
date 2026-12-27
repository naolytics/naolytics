"""Serveur MCP de l'instance — le BRANCHEMENT (template doctrine-core).

Ce fichier est à TOI : posé une fois, jamais réécrasé par le core. Le moteur
(`core/mcp_core.py`, managé) fait tout le travail ; ici ne vivent que les
choix de CETTE instance : les bases par défaut, le vocabulaire. Les PROFILS
(un niveau de droits = un utilisateur SQL) se déclarent dans `.doctrine.json`
(`profils`) : le web et le MCP lisent la même liste. La méthode, elle, n'est
pas recopiée : le brief sert `CLAUDE.md` et `docs/00-instance.md` tels
quels. À adapter à l'installation — chaque « ADAPTER » ci-dessous.

Exige Python >= 3.10 (SDK `mcp`). `bi/server.py` l'importe de façon
optionnelle et dégrade proprement quand le SDK est absent.
"""
from pathlib import Path

from core import mcp_core
from core.db_core import open_conn, parse_any_url

from bi import cache, doctrine
from bi.registry import load_kpis

ROOT = Path(__file__).resolve().parent.parent

ENGINE = mcp_core.build({
    # ── identité de l'instance — ADAPTER ────────────────────────────────
    "name": "instance-bi",                     # ADAPTER : le nom du serveur
    "instructions": """\
Tu aides les salariés de [ENTREPRISE — ADAPTER] à travailler avec les données
et à enrichir la compréhension commune du métier. Les données sont réelles
et confidentielles : raisonne en agrégats, aucune donnée nominative ne sort.

Appelle `brief` d'abord, TOUJOURS : il rend l'instruction de travail de cette
instance (CLAUDE.md), son métier (docs/00-instance.md) et ses pièges. Puis
`list_kpis` et `kpi` — les KPI sont définis, arbitrés et calibrés ; si la
réponse existe en KPI, cite le KPI, ne la recalcule pas. `search_docs` pour
une définition ou un piège. `read_sql` en DERNIER recours, et ses
avertissements font partie de la réponse.

[ADAPTER : le vocabulaire à ne jamais confondre — vos métriques signature,
les mots qui ont deux sens ici.]
""",

    # ── accès — les profils viennent de `.doctrine.json` (`profils`) ────
    "default_databases": ("dwh",),             # ADAPTER : réplique, dwh…
    "search_hint": "les termes métier de vos docs",   # ADAPTER

    # ── les fonctions de l'instance ─────────────────────────────────────
    "repo_root": ROOT,
    "load_kpis": load_kpis,
    "cache_get": cache.get,
    "doctrine": doctrine,
    "open_conn": open_conn,
    "parse_any_url": parse_any_url,
    # LA fabrique de la base méta de l'instance : les COMPTES du MCP (l'OAuth
    # y identifie chacun, une clé d'API s'y résout, toute écriture s'y
    # relit) et son journal. Jamais None : sans elle, aucun compte n'entre.
    "log_conn_factory": cache._conn,

    # ── OAuth 2.1 (spec MCP) — actif par défaut ─────────────────────────
    # Poser MCP_OAUTH_SECRET en production (sinon les jetons meurent au
    # redéploiement). Retirer la clé pour se passer de l'OAuth : reste la clé
    # d'API d'un compte — dans l'en-tête `Authorization: Bearer`, elle lit et
    # écrit au nom du compte ; dans l'URL (`/mcp/<clé>`), elle lit seulement.
    "oauth": {"resource_name": "BI MCP"},      # ADAPTER le nom affiché
})

# L'interface que bi/server.py consomme — ne pas renommer.
srv = ENGINE.srv
asgi_app = ENGINE.asgi_app
oauth_asgi_app = ENGINE.oauth_asgi_app
session_manager = ENGINE.session_manager
