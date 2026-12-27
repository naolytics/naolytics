"""La connexion à l'entrepôt EN ÉCRITURE — la cible de l'ETL et la base méta.

Distinct de `bi/db.py` (la lecture des KPI, en session lecture seule) :
ici on écrit. Le badge vient de `BI_DATABASE_URL` (l'environnement du
conteneur, ou le `.env` du poste — l'environnement gagne toujours), au
format `mysql://<utilisateur>:<mot-de-passe>@<hote>:25060/<base>?ssl-mode=REQUIRED`.

À savoir :

- **C'est le CODE qui chiffre**, d'après le `?ssl-mode=` de l'URL
  (`ssl_context()`). `REQUIRED` chiffre la connexion. Pour vérifier aussi
  le certificat : `VERIFY_CA` ou `VERIFY_IDENTITY`, avec l'autorité donnée
  EN CLAIR dans `DB_SSL_CA_PEM` (pas un chemin : le conteneur n'a pas de
  disque persistant).
- **Un seul dialecte.** Le `sql_mode` de session reprend le mode GLOBAL du
  serveur (le cluster managé impose ANSI, ANSI_QUOTES, ONLY_FULL_GROUP_BY)
  et y ajoute STRICT : une troncature lève au lieu de corrompre, et l'ETL
  n'écrit pas dans un dialecte plus permissif que celui des KPI.
- **Une clé primaire sur chaque table** (le cluster refuse une table sans,
  erreur 3750), **COLLATE explicite** sur chaque CREATE (deux collations
  mêlées lèvent 1267 à la jointure), **upsert en `VALUES()`** (la syntaxe
  `AS new` de MySQL 8 est refusée par MariaDB et fait tomber `executemany`
  en ligne-à-ligne sans le dire).
- **Une connexion par fil** : pymysql n'est pas partageable entre fils.

Ce que l'agent change : `DATABASES` — à l'étape 2 de l'installation, la
base méta et le premier schéma de la couche modélisée (`dwh_<domaine>`) ; à
l'étape 3, un schéma par source (`raw_<source>`), à mesure qu'elles
arrivent. Les schémas se créent avec
`.venv/bin/python -m core.base_core schemas …` (son plan d'abord), jamais
d'ici.

Stdlib à l'import : pymysql n'est chargé qu'à la connexion.
"""
import os
from pathlib import Path

from core import db_core
from core.sync import config as _config

ROOT = Path(__file__).resolve().parent.parent
_config.charger_env(ROOT)

CHARSET = "utf8mb4"
COLLATION = "utf8mb4_unicode_ci"
MODES_STRICTS = ("STRICT_ALL_TABLES", "NO_ENGINE_SUBSTITUTION")

# ADAPTER aux étapes 2 et 3 : (schéma, ce qu'il contient). La console SQL
# du cockpit les liste dans cet ordre.
DATABASES = [
    ("etl_meta", "état de la synchro (sync_state, run_log), santé, cache des KPI, journaux"),
]


def _cfg():
    url = os.environ.get("BI_DATABASE_URL", "").strip()
    if not url:
        # La ligne vient de `core.secret` (le `cd` vers la racine d'abord, le
        # venv quand il existe), importé ici seulement : stdlib à l'import.
        from core import secret
        raise RuntimeError(
            "BI_DATABASE_URL absent de l'environnement et du .env — à faire, dans le "
            "terminal du client : %s" % secret.commande("BI_DATABASE_URL", root=ROOT))
    cfg = db_core.parse_any_url(url)
    cfg["database"] = cfg["database"] or None
    return cfg


def describe():
    """`utilisateur@hôte:port/base (TLS)` — jamais le mot de passe."""
    try:
        c = _cfg()
    except RuntimeError as e:
        return str(e)
    return "%s@%s:%s/%s%s" % (c["user"], c["host"], c["port"], c["database"] or "",
                              " (TLS)" if ssl_context(c["ssl_mode"]) else " (EN CLAIR)")


def ssl_context(mode):
    """Le contexte TLS que demande `ssl-mode`, ou None (en clair) : la règle
    du core (`db_core.contexte_tls`), celle du cockpit et du MCP."""
    return db_core.contexte_tls(mode)


_DEFAUT = object()


def dwh_conn(database=_DEFAUT):
    """UNE connexion d'écriture (DictCursor, autocommit). `database` : le
    schéma par défaut ; None pour n'en sélectionner aucun (toutes les
    adresses qualifiées) ; absent, celui de l'URL."""
    import pymysql
    import pymysql.cursors
    c = _cfg()
    kw = dict(host=c["host"], port=c["port"], user=c["user"], password=c["password"],
              database=c["database"] if database is _DEFAUT else database,
              charset=CHARSET, cursorclass=pymysql.cursors.DictCursor, autocommit=True,
              connect_timeout=15, read_timeout=300, write_timeout=300)
    ctx = ssl_context(c["ssl_mode"])
    if ctx is not None:
        kw["ssl"] = ctx
    conn = pymysql.connect(**kw)
    with conn.cursor() as cur:
        cur.execute("SET SESSION sql_mode = TRIM(BOTH ',' FROM CONCAT(@@GLOBAL.sql_mode, ',', %s))",
                    (",".join(MODES_STRICTS),))
    return conn
