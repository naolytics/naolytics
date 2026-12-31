"""MODÈLE — une source qui est une BASE SQL, lue en lecture seule.

À copier en `etl/sync_<source>.py` (ce dossier n'est pas importé), puis à
adapter : `SOURCE`, `URL_ENV`, `CIBLE`, `TABLES`. Écrit pour une source
MySQL/MariaDB (pymysql) ; pour PostgreSQL, `_source()` ouvre une connexion
psycopg et `_pages` garde la même forme.

    python -m etl.sync_<source> --plan              # ce qui serait fait, sans rien écrire
    python -m etl.sync_<source> --incremental       # le passage horaire
    python -m etl.sync_<source> --tables a,b --full # rechargement complet de tables choisies

Les trois modes, et les pièges qu'ils contournent :

- **backfill** (premier chargement) : l'horloge de la SOURCE est
  photographiée AVANT de commencer (`SELECT NOW(6)` sur elle), et c'est
  elle qui devient le watermark à la fin — une ligne écrite pendant le
  chargement sera relue par l'incrémental suivant. La progression
  (`last_pk`) est rangée toutes les `ETAT_TOUS` pages : un backfill
  interrompu reprend où il en était.
- **incremental** : `col_wm >= watermark - 15 min` (les commits tardifs),
  trié par `(col_wm, clé)`, upsert idempotent.
- **full** (petites tables, tables sans colonne de modification) : chargée
  dans `<t>__new`, puis `RENAME TABLE t TO t__old, t__new TO t` — atomique ;
  un `TRUNCATE` puis `INSERT` montrerait une table vide pendant le
  chargement.

Toujours : pagination par CLÉ (`WHERE (clé) > (dernière) ORDER BY clé LIMIT
n`), jamais `OFFSET` (quadratique, et instable sous écriture) ; une clé
primaire et un COLLATE explicite sur chaque table créée ; un INSERT
multi-lignes écrit à la main (`executemany` retombe en ligne-à-ligne sans
le dire sur une requête qu'il ne reconnaît pas) ; chaque table passe par
`start_run`/`end_run`, et l'`except` rapporte à la base méta dans son PROPRE
`try` — une panne de la base méta ne doit pas masquer la vraie erreur, qui
remonte ensuite. Un secret absent : run `skipped`, visible ; la source ne
s'écrit JAMAIS (session en lecture seule, et un badge qui n'a que SELECT).
"""
import argparse
import os
import sys

from core import db_core

from etl import meta
from etl.db_dwh import CHARSET, COLLATION, dwh_conn

SOURCE = "source"                  # ADAPTER : le nom de la source (≤ 32 caractères)
URL_ENV = "SOURCE_DATABASE_URL"    # ADAPTER : <OUTIL>_URL, déclarée à l'étape 3 (core.secret preparer), remplie par le client dans .env
CIBLE = "raw_source"               # ADAPTER : le schéma de réplique dans l'entrepôt
LOT = 2000
ETAT_TOUS = 10

# ADAPTER : une entrée par table répliquée.
#   cle        : la clé primaire (une colonne entière, pour la pagination)
#   wm         : la colonne de modification (None → mode full)
#   colonnes   : les colonnes copiées — jamais `*` : une colonne ajoutée à la
#                source ne doit pas entrer sans qu'on l'ait décidé (données
#                personnelles, blobs)
#   ddl        : les définitions de colonnes de la réplique
TABLES = {
    # "commandes": {"cle": "id", "wm": "updated_at",
    #               "colonnes": ["id", "client_id", "montant_ht", "statut", "created_at", "updated_at"],
    #               "ddl": "`id` BIGINT NOT NULL, `client_id` BIGINT NULL, "
    #                      "`montant_ht` DECIMAL(14,2) NULL, `statut` VARCHAR(32) NULL, "
    #                      "`created_at` DATETIME NULL, `updated_at` DATETIME NULL"},
}


def _source():
    """La connexion à la source, en LECTURE SEULE (session read-only, durée
    d'exécution bornée : `core.db_core.open_conn`). None sans URL."""
    from core.db_core import open_conn, parse_any_url
    url = os.environ.get(URL_ENV, "").strip()
    if not url:
        return None
    return open_conn(parse_any_url(url), read_timeout=600)


def _creer(conn, table, spec, suffixe=""):
    db_core.creer_table(
        lambda: conn, "CREATE TABLE IF NOT EXISTS `%s`.`%s%s` (%s, PRIMARY KEY (`%s`)) "
                      "ENGINE=InnoDB DEFAULT CHARSET=%s COLLATE=%s"
                      % (CIBLE, table, suffixe, spec["ddl"], spec["cle"], CHARSET, COLLATION))


def _ecrire(conn, table, colonnes, lignes, suffixe=""):
    """Un INSERT multi-lignes, upsert en VALUES() (MariaDB comme MySQL)."""
    if not lignes:
        return 0
    cols = ", ".join("`%s`" % c for c in colonnes)
    marque = "(%s)" % ", ".join(["%s"] * len(colonnes))
    maj = ", ".join("`%s`=VALUES(`%s`)" % (c, c) for c in colonnes)
    valeurs = [r[c] for r in lignes for c in colonnes]
    with conn.cursor() as cur:
        cur.execute("INSERT INTO `%s`.`%s%s` (%s) VALUES %s ON DUPLICATE KEY UPDATE %s"
                    % (CIBLE, table, suffixe, cols, ", ".join([marque] * len(lignes)), maj),
                    valeurs)
    return len(lignes)


def _pages(src, table, spec, depuis_cle=None, depuis_wm=None):
    """Les lignes de la source, par lots, paginées par clé (et par
    watermark en incrémental)."""
    cols = ", ".join("`%s`" % c for c in spec["colonnes"])
    cle, wm = spec["cle"], spec.get("wm")
    dernier = depuis_cle
    dernier_wm = depuis_wm
    while True:
        with src.cursor() as cur:
            if depuis_wm is not None:
                cur.execute("SELECT %s FROM `%s` WHERE (`%s`, `%s`) > (%%s, %%s) "
                            "ORDER BY `%s`, `%s` LIMIT %d"
                            % (cols, table, wm, cle, wm, cle, LOT),
                            (dernier_wm, dernier if dernier is not None else -1))
            elif dernier is not None:
                cur.execute("SELECT %s FROM `%s` WHERE `%s` > %%s ORDER BY `%s` LIMIT %d"
                            % (cols, table, cle, cle, LOT), (dernier,))
            else:
                cur.execute("SELECT %s FROM `%s` ORDER BY `%s` LIMIT %d"
                            % (cols, table, cle, LOT))
            lot = list(cur.fetchall())
        if not lot:
            return
        yield lot
        dernier = lot[-1][cle]
        if depuis_wm is not None:
            dernier_wm = lot[-1][wm]


def synchroniser(table, spec, mode, plan=False):
    """Une table. → (lues, écrites)."""
    etat = meta.get_state(SOURCE, table) or {}
    if mode == "incremental" and (not spec.get("wm") or not etat.get("backfill_done")):
        mode = "full" if not spec.get("wm") else "backfill"
    if plan:
        print("  %s.%s : %s" % (SOURCE, table, mode))
        return 0, 0
    src = _source()
    run = meta.start_run(SOURCE, table, mode)
    if src is None:
        meta.end_run(run, "skipped", error="%s absent — source non configurée" % URL_ENV)
        return 0, 0
    lues = ecrites = 0
    dwh = dwh_conn(None)
    try:
        with src.cursor() as cur:
            cur.execute("SELECT NOW(6) AS t")
            horloge = cur.fetchone()["t"]
        if mode == "full":
            _creer(dwh, table, spec, "__new")
            with dwh.cursor() as cur:
                cur.execute("TRUNCATE TABLE `%s`.`%s__new`" % (CIBLE, table))
            for lot in _pages(src, table, spec):
                lues += len(lot)
                ecrites += _ecrire(dwh, table, spec["colonnes"], lot, "__new")
            _creer(dwh, table, spec)
            with dwh.cursor() as cur:
                cur.execute("DROP TABLE IF EXISTS `%s`.`%s__old`" % (CIBLE, table))
                cur.execute("RENAME TABLE `%s`.`%s` TO `%s`.`%s__old`, `%s`.`%s__new` TO `%s`.`%s`"
                            % (CIBLE, table, CIBLE, table, CIBLE, table, CIBLE, table))
                cur.execute("DROP TABLE `%s`.`%s__old`" % (CIBLE, table))
            meta.save_state(SOURCE, table, strategy="full", last_run_at=meta.utcnow(),
                            last_status="ok", rows_synced=ecrites, last_error=None)
        else:
            _creer(dwh, table, spec)
            depuis_wm = meta.effective_watermark(etat) if mode == "incremental" else None
            depuis_cle = None if mode == "incremental" else etat.get("last_pk")
            for i, lot in enumerate(_pages(src, table, spec, depuis_cle, depuis_wm), 1):
                lues += len(lot)
                ecrites += _ecrire(dwh, table, spec["colonnes"], lot)
                if mode == "backfill" and i % ETAT_TOUS == 0:
                    meta.save_state(SOURCE, table, strategy="incremental",
                                    last_pk=lot[-1][spec["cle"]])
            fin = {"strategy": "incremental", "last_run_at": meta.utcnow(), "last_status": "ok",
                   "last_error": None, "watermark": horloge}
            if mode == "backfill":
                fin["backfill_done"] = 1
            meta.save_state(SOURCE, table, **fin)
        meta.end_run(run, "ok", lues, ecrites)
        return lues, ecrites
    except Exception as e:
        try:
            meta.end_run(run, "error", lues, ecrites, "%s: %s" % (type(e).__name__, e))
            meta.save_state(SOURCE, table, last_status="error",
                            last_error=("%s: %s" % (type(e).__name__, e))[:2000],
                            last_run_at=meta.utcnow())
        except Exception as e2:  # noqa: BLE001 — la vraie erreur passe d'abord
            print("  base méta injoignable pour rapporter l'erreur (%s)" % e2, file=sys.stderr)
        raise
    finally:
        for c in (src, dwh):
            try:
                c.close()
            except Exception:  # noqa: BLE001
                pass


def main(argv=None):
    p = argparse.ArgumentParser(prog="etl.sync_" + SOURCE)
    p.add_argument("--incremental", action="store_true")
    p.add_argument("--full", action="store_true")
    p.add_argument("--tables", default="")
    p.add_argument("--plan", action="store_true")
    args = p.parse_args(argv)
    meta.ensure_schema()
    choix = [t for t in args.tables.split(",") if t] or list(TABLES)
    mode = "full" if args.full else "incremental"
    echecs = 0
    for table in choix:
        try:
            lues, ecrites = synchroniser(table, TABLES[table], mode, plan=args.plan)
            print("  %s.%s : %d lues, %d écrites" % (SOURCE, table, lues, ecrites), flush=True)
        except Exception as e:  # noqa: BLE001 — une table en erreur n'arrête pas les autres
            echecs += 1
            print("  %s.%s : ERREUR %s: %s" % (SOURCE, table, type(e).__name__, e), flush=True)
    return 1 if echecs else 0


if __name__ == "__main__":
    sys.exit(main())
