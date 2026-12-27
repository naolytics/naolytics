"""Le cache des KPI de {{ENTREPRISE}} — le BRANCHEMENT de `core/cache_core.py`.

Le moteur (managé) garde les valeurs calculées, dit l'échec d'écriture au
lieu de le taire, et note chaque changement de valeur dans l'historique
(`kpi_store_core`). L'instance ne lui donne qu'une chose : sa FABRIQUE de
connexion à la base méta — celle qui porte `kpi_cache`, l'historique, les
notes, la santé de la synchro, la calibration et, plus tard, les comptes.
`_conn` ci-dessous est LA fabrique de l'instance : `.doctrine.json` la
nomme (`"conn_factory": "bi.cache:_conn"`), et le socle, le rejeu de
calibration, la télémétrie et le rapport mensuel la partagent. Elle rend
une connexion par fil, réutilisée : les moteurs l'appellent à chaque
instruction et ne ferment rien.

- En DÉMONSTRATION (`"demo": true`) : la base de `demo/`, la même que les
  KPI lisent (`"meta_db": "main"` : les tables du châssis s'y rangent à
  côté des tables inventées). Si elle manque, `demo/construire.py` la
  construit ici, au premier import.
- Sinon : la base méta de l'entrepôt (`meta_db` de `.doctrine.json`, à
  défaut `etl_meta`), par la connexion d'écriture de l'ETL
  (`etl/db_dwh.py`, `BI_DATABASE_URL`).

Ce que l'agent change à l'étape 2, quand l'entrepôt existe : rien ici —
`.doctrine.json` (`"demo": false`, `"meta_db"`) et le `.env` suffisent, lus
au démarrage.

Les tables du magasin des KPI (historique, notes, consultations) sont
créées à la première connexion qui répond : sans elles, l'historique se dit
« indisponible » et les routes des notes échouent.
"""
import subprocess
import sys
import threading

from core import cache_core, db_core, demo_core, kpi_store_core

from bi.db import DEMO, ROOT


def _construire_demo():
    """La base de démonstration manque : `demo/construire.py` la construit.
    Un échec se dit au journal du serveur ; le cockpit s'ouvre quand même, et
    chaque carte dit que son chiffre n'a pas pu être calculé."""
    script = ROOT / "demo" / "construire.py"
    if not script.is_file():
        print("[cache] démonstration : %s absent — à faire : réécrire demo/construire.py "
              "pour l'entreprise" % script.relative_to(ROOT), file=sys.stderr, flush=True)
        return
    try:
        r = subprocess.run([sys.executable, str(script)], cwd=str(ROOT), timeout=300,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           universal_newlines=True)
        if r.returncode != 0:
            print("[cache] démonstration : demo/construire.py a échoué (code %d) — %s"
                  % (r.returncode, (r.stdout or "").strip()[-600:]), file=sys.stderr, flush=True)
    except Exception as e:  # noqa: BLE001 — délai, interpréteur introuvable : dit, pas fatal
        print("[cache] démonstration : demo/construire.py non lancé (%s: %s)"
              % (type(e).__name__, e), file=sys.stderr, flush=True)


if DEMO:
    if not demo_core.chemin(ROOT).is_file():
        _construire_demo()
    cache_core.configurer(demo_core.fabrique(ROOT))
else:
    _META_DB = db_core.meta_db(ROOT)

    def _base_meta():
        from etl.db_dwh import dwh_conn   # pymysql, chargé seulement ici
        return dwh_conn(_META_DB)

    cache_core.configurer(_base_meta)

get = cache_core.get
put = cache_core.put
keys = cache_core.keys
compute_and_store = cache_core.compute_and_store

_magasin = {"assure": False}
_verrou = threading.Lock()


def _conn():
    """LA fabrique de connexion de l'instance (voir plus haut). À la
    première connexion qui répond, les tables du magasin des KPI sont
    assurées — une fois par processus ; un refus (le badge n'a pas le droit
    de créer) se dit, il ne bloque rien d'autre."""
    c = cache_core._conn()
    if not _magasin["assure"]:
        with _verrou:
            if not _magasin["assure"]:
                _magasin["assure"] = True
                try:
                    kpi_store_core.assurer_schema(cache_core._conn)
                except Exception as e:  # noqa: BLE001
                    print("[cache] magasin des KPI : tables non créées (%s: %s) — historique, "
                          "notes et consultations indisponibles ; à faire : donner le droit "
                          "CREATE sur la base méta au badge de BI_DATABASE_URL"
                          % (type(e).__name__, e), file=sys.stderr, flush=True)
    return c
