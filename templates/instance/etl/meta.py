"""L'état de la synchro, dans la base méta — `sync_state` et `run_log`.

Deux tables, et leur contrat :

- `sync_state` : où en est chaque table de chaque source (progression du
  premier chargement, watermark de l'incrémental, dernier statut) ;
- `run_log` : un run par table et par passage (durée, volumes, statut,
  erreur). `core/sync_health_core.py` (managé) y LIT la fraîcheur de la
  source critique (`freshness_source` de `.doctrine.json`) et le cockpit la
  date de la dernière synchro réussie : ne jamais renommer `run_log.source`,
  `run_log.status` ni `run_log.ended_at`.

Statuts d'un run : `ok`, `error`, `skipped` — `skipped` veut dire « source
non configurée » (secret absent) : il se VOIT, il ne se tait jamais. Un
secret présent mais illisible est un `error`, pas un `skipped`.

Les horodatages de processus (`started_at`, `ended_at`) s'écrivent en UTC
naïf (`utcnow`) : la fraîcheur se mesure en SQL contre `NOW()` du serveur,
qui est en UTC sur un cluster managé ; écrire l'heure locale fausserait
cette mesure. Les WATERMARKS, eux, se lisent DANS LES DONNÉES
(`MAX(updated_at)` de la source) ou à l'horloge de la source
(`SELECT NOW(6)` sur elle) — jamais à l'horloge du worker.

Les adresses se COMPOSENT (`db_core.meta_table`) : la base méta vient de
`.doctrine.json` (`meta_db`), comme pour tout le châssis — deux modules qui
nommeraient la base chacun de leur côté finiraient par ne plus parler de la
même.
"""
import threading
from datetime import datetime, timedelta, timezone

from core import db_core

from etl.db_dwh import CHARSET, COLLATION, dwh_conn

# Marge soustraite au watermark à chaque incrémental : une ligne écrite
# avant la lecture mais commitée après aurait un `updated_at` INFÉRIEUR au
# watermark, et ne serait jamais relue. Les écritures sont des upserts :
# relire un quart d'heure ne coûte que du réseau.
WATERMARK_LOOKBACK = timedelta(minutes=15)

_local = threading.local()


def utcnow():
    """L'horloge des horodatages de processus : UTC naïf."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _t(nom):
    return db_core.meta_table(nom)


def _c():
    conn = getattr(_local, "conn", None)
    if conn is not None:
        try:
            conn.ping(reconnect=True)
            return conn
        except Exception:  # noqa: BLE001
            _local.conn = None
    _local.conn = dwh_conn(None)
    return _local.conn


def _exec(sql, params=None, fetch=None):
    """Une instruction, retentée UNE fois sur une connexion morte."""
    import pymysql
    for tentative in (1, 2):
        try:
            with _c().cursor() as cur:
                cur.execute(sql, params) if params else cur.execute(sql)
                if fetch == "one":
                    return cur.fetchone()
                if fetch == "all":
                    return list(cur.fetchall())
                return cur.lastrowid
        except (pymysql.err.OperationalError, pymysql.err.InterfaceError):
            _local.conn = None
            if tentative == 2:
                raise


def ddl():
    fin = "ENGINE=InnoDB DEFAULT CHARSET=%s COLLATE=%s" % (CHARSET, COLLATION)
    return [
        """CREATE TABLE IF NOT EXISTS %s (
          `source`        VARCHAR(32)  NOT NULL,
          `table_name`    VARCHAR(128) NOT NULL,
          `strategy`      VARCHAR(16)  NOT NULL DEFAULT '',
          `backfill_done` TINYINT(1)   NOT NULL DEFAULT 0,
          `last_pk`       BIGINT       NULL COMMENT 'progression du premier chargement',
          `watermark`     DATETIME(6)  NULL COMMENT 'borne haute atteinte en incrémental',
          `rows_synced`   BIGINT       NOT NULL DEFAULT 0,
          `last_run_at`   DATETIME     NULL,
          `last_status`   VARCHAR(16)  NULL,
          `last_error`    TEXT         NULL,
          PRIMARY KEY (`source`, `table_name`)
        ) %s""" % (_t("sync_state"), fin),
        """CREATE TABLE IF NOT EXISTS %s (
          `id`           BIGINT       NOT NULL AUTO_INCREMENT,
          `source`       VARCHAR(32)  NOT NULL,
          `table_name`   VARCHAR(128) NOT NULL,
          `mode`         VARCHAR(16)  NOT NULL,
          `started_at`   DATETIME(6)  NOT NULL,
          `ended_at`     DATETIME(6)  NULL,
          `rows_read`    BIGINT       NOT NULL DEFAULT 0,
          `rows_written` BIGINT       NOT NULL DEFAULT 0,
          `status`       VARCHAR(16)  NOT NULL,
          `error`        TEXT         NULL,
          PRIMARY KEY (`id`),
          KEY `by_table` (`source`, `table_name`, `started_at`),
          KEY `by_status` (`status`, `source`, `ended_at`)
        ) %s""" % (_t("run_log"), fin),
    ]


def ensure_schema():
    """Les deux tables (la base méta, elle, se crée avec
    `.venv/bin/python -m core.base_core schemas …`, son plan d'abord). Le
    DEFAULT de `strategy` est indispensable : un upsert partiel valide la
    partie INSERT avant de trouver le doublon, et STRICT refuse une colonne
    sans valeur (1364). `creer_table` ne crée que ce qui manque : une
    sauvegarde de la base retient toute création, même celle d'une table qui
    existe."""
    for stmt in ddl():
        db_core.creer_table(_c, stmt)


def get_state(source, table):
    return _exec("SELECT * FROM %s WHERE `source`=%%s AND `table_name`=%%s" % _t("sync_state"),
                 (source, table), fetch="one")


def all_states(source):
    return _exec("SELECT * FROM %s WHERE `source`=%%s ORDER BY `table_name`" % _t("sync_state"),
                 (source,), fetch="all")


def save_state(source, table, **champs):
    """Upsert PARTIEL : ne touche que les champs fournis."""
    if not champs:
        return
    colonnes = ["`source`", "`table_name`"] + ["`%s`" % k for k in champs]
    valeurs = [source, table] + list(champs.values())
    maj = ", ".join("`%s`=VALUES(`%s`)" % (k, k) for k in champs)
    _exec("INSERT INTO %s (%s) VALUES (%s) ON DUPLICATE KEY UPDATE %s"
          % (_t("sync_state"), ", ".join(colonnes), ", ".join(["%s"] * len(valeurs)), maj),
          valeurs)


def start_run(source, table, mode):
    return _exec("INSERT INTO %s (`source`,`table_name`,`mode`,`started_at`,`status`) "
                 "VALUES (%%s,%%s,%%s,%%s,'running')" % _t("run_log"),
                 (source, table, mode, utcnow()))


def end_run(run_id, status, rows_read=0, rows_written=0, error=None):
    _exec("UPDATE %s SET `ended_at`=%%s, `status`=%%s, `rows_read`=%%s, `rows_written`=%%s, "
          "`error`=%%s WHERE `id`=%%s" % _t("run_log"),
          (utcnow(), status, int(rows_read or 0), int(rows_written or 0),
           (str(error)[:2000] if error else None), run_id))


def effective_watermark(state):
    """Le watermark du prochain incrémental, marge déduite ; None : pas
    encore de watermark, l'appelant repart du début."""
    if not state or not state.get("watermark"):
        return None
    return state["watermark"] - WATERMARK_LOOKBACK
