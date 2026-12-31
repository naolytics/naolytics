"""Santé de la synchro — le châssis (MANAGED par doctrine-core).

Ce que ce moteur évite : une synchro qui échoue sans que personne le voie —
source injoignable, identifiant révoqué — pendant que le cockpit reste en
ligne et sert des chiffres figés. C'est la famille de pièges
`silent-failures`, appliquée à l'infrastructure.

Le principe : l'état de santé vit dans la base MÉTA du DWH — précisément
parce que le DWH reste joignable quand la source primaire ne l'est plus.
Deux détecteurs indépendants, en OU :

- **le compteur** (écrit par le worker, `record_cycle`) : N cycles
  consécutifs où une étape CRITIQUE a échoué. Précis et rapide, mais muet
  si le worker est mort ;
- **la fraîcheur** (lue dans `run_log`) : aucune synchro réussie de la
  source critique (`freshness_source` de `.doctrine.json`) depuis plus de
  X heures. Plus lent, mais il fonctionne même quand le worker a disparu.

Trois consommateurs, une seule vérité : le worker appelle `record_cycle()`
après chaque cycle, puis `core.cycle` appelle `notify_if_needed()` ; le web
expose `status()` dans `/api/meta` (clé `sante`) — le bandeau s'affiche
tout seul.

**Où part l'alerte** : au MAINTENEUR, par le control plane, sur le canal
déjà ouvert de la télémétrie (la clé de licence en `Bearer`) — un seul
destinataire, aucun secret nouveau chez le client, et une ligne au tableau
de bord qui PROUVE que l'alerte est partie. Un push à l'entrée en alerte,
un rappel par jour tant qu'elle dure, un push de rétablissement à la
sortie ; l'état de notification vit dans `sync_health` et survit aux
redéploiements. Ce que le moteur ne couvre pas : worker mort + personne
n'ouvre jamais le dashboard — le control plane marque alors « muette » une
instance dont la télémétrie a vieilli.

Chassis pur : stdlib uniquement, aucune règle d'instance.
"""
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import db_core, periode_core

HEALTH_KEY = "scheduler"
MAX_FAILURES = 3          # cycles consécutifs avec une étape critique en échec
MAX_FRESHNESS_H = 24.0    # heures sans synchro réussie de la source critique
REMIND_H = 24.0           # un rappel par jour tant que l'alerte dure
# Rétention du journal des cycles : assez pour analyser un incident long,
# borné pour rester négligeable (1 ligne/heure).
CYCLE_LOG_RETENTION_DAYS = 90

DDL = [
    """
    CREATE TABLE IF NOT EXISTS {t_sync_health} (
      `health_key`           VARCHAR(32) NOT NULL,
      `consecutive_failures` INT         NOT NULL DEFAULT 0
          COMMENT 'cycles consécutifs avec une étape CRITIQUE en échec',
      `last_cycle_at`        DATETIME    NULL,
      `last_ok_cycle_at`     DATETIME    NULL,
      `last_error`           TEXT        NULL,
      `notified_at`          DATETIME    NULL COMMENT 'dernier push émis',
      `notified_level`       VARCHAR(16) NULL COMMENT 'dernier état poussé : alert|ok',
      PRIMARY KEY (`health_key`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS {t_cycle_log} (
      `id`          BIGINT      NOT NULL AUTO_INCREMENT,
      `health_key`  VARCHAR(32) NOT NULL,
      `started_at`  DATETIME    NOT NULL,
      `ended_at`    DATETIME    NULL,
      `steps_total` INT         NOT NULL DEFAULT 0,
      `steps_ok`    INT         NOT NULL DEFAULT 0,
      `critical_ok` TINYINT(1)  NOT NULL DEFAULT 1,
      `detail`      TEXT        NULL COMMENT 'les étapes en échec, avec leur statut',
      PRIMARY KEY (`id`),
      KEY `by_time` (`health_key`, `started_at`)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
]


def _t(nom, meta_db=None):
    return db_core.meta_table(nom, meta_db=meta_db)


# ── accès base ──────────────────────────────────────────────────────────────

_exec = db_core.executer


def ensure_schema(conn_factory, meta_db=None):
    for stmt in DDL:
        db_core.creer_table(conn_factory, stmt.format(
            t_sync_health=_t("sync_health", meta_db),
            t_cycle_log=_t("cycle_log", meta_db)))


# ── écriture (côté worker) ──────────────────────────────────────────────────

def record_cycle(conn_factory, started_at, ended_at, steps_total, steps_ok,
                 critical_ok, failures_text=None, meta_db=None,
                 health_key=HEALTH_KEY):
    """Enregistre l'issue d'UN cycle et met à jour le compteur d'échecs.

    `critical_ok` : toutes les étapes marquées critiques par l'instance ont
    réussi. C'est LUI qui pilote le compteur — l'échec d'une étape
    facultative (une API tierce en congé) se voit dans `cycle_log` mais ne
    déclenche pas l'alerte. Retourne l'état `sync_health` après mise à jour.
    """
    ensure_schema(conn_factory, meta_db)
    row = _exec(conn_factory,
                f"SELECT * FROM {_t('sync_health', meta_db)} WHERE `health_key`=%s",
                (health_key,), fetch="one")
    failures = 0 if critical_ok else int((row or {}).get("consecutive_failures") or 0) + 1
    last_ok = ended_at if critical_ok else (row or {}).get("last_ok_cycle_at")
    last_error = None if critical_ok else (failures_text or "")[:2000]
    if row is None:
        _exec(conn_factory, f"""
            INSERT INTO {_t('sync_health', meta_db)}
              (`health_key`,`consecutive_failures`,`last_cycle_at`,
               `last_ok_cycle_at`,`last_error`)
            VALUES (%s,%s,%s,%s,%s)
            """, (health_key, failures, ended_at, last_ok, last_error))
    else:
        _exec(conn_factory, f"""
            UPDATE {_t('sync_health', meta_db)}
            SET `consecutive_failures`=%s, `last_cycle_at`=%s,
                `last_ok_cycle_at`=%s, `last_error`=%s
            WHERE `health_key`=%s
            """, (failures, ended_at, last_ok, last_error, health_key))
    _exec(conn_factory, f"""
        INSERT INTO {_t('cycle_log', meta_db)}
          (`health_key`,`started_at`,`ended_at`,`steps_total`,`steps_ok`,
           `critical_ok`,`detail`)
        VALUES (%s,%s,%s,%s,%s,%s,%s)
        """, (health_key, started_at, ended_at, steps_total, steps_ok,
              1 if critical_ok else 0, (failures_text or None)))
    _exec(conn_factory,
          f"DELETE FROM {_t('cycle_log', meta_db)} WHERE `health_key`=%s "
          f"AND `started_at` < NOW() - INTERVAL {int(CYCLE_LOG_RETENTION_DAYS)} DAY",
          (health_key,))
    return _exec(conn_factory,
                 f"SELECT * FROM {_t('sync_health', meta_db)} WHERE `health_key`=%s",
                 (health_key,), fetch="one")


# ── lecture (web, cycle) ────────────────────────────────────────────────────

def status(conn_factory, freshness_source=None, meta_db=None, health_key=HEALTH_KEY):
    """L'état de santé consolidé — le payload du bandeau et de la carte.

    Chaque détecteur est interrogé dans son propre try : une table pas
    encore créée ne doit pas éteindre l'autre signal. Les âges se mesurent
    en SQL (TIMESTAMPDIFF vs NOW() du serveur) : le seul référentiel commun
    quand worker et web ne partagent pas le même fuseau. Sans
    `freshness_source`, le second détecteur ne joue pas.

    TROIS niveaux : `ok`, `alert`, et `unknown` quand aucun détecteur n'a
    pu MESURER (base méta injoignable, droits retirés — une table absente
    ne compte pas : le worker n'est pas encore passé). « On ne sait pas »
    n'est ni « ça va » ni « c'est en panne ». `ok_age_h` est l'ÂGE du
    dernier cycle complet, en heures, mesuré par le serveur : la seule
    grandeur qui puisse dater une alerte sans trahir le fuseau de la base.
    """
    st = {"level": "ok", "reasons": [],
          "consecutive_failures": 0, "last_error": None,
          "last_cycle_at": None, "last_ok_cycle_at": None, "ok_age_h": None,
          "freshness_source": freshness_source,
          "last_ok_sync": None, "freshness_h": None,
          "max_failures": MAX_FAILURES, "max_freshness_h": MAX_FRESHNESS_H}
    refus = []
    try:  # détecteur 1 — le compteur du worker
        row = _exec(conn_factory,
                    f"SELECT *, TIMESTAMPDIFF(MINUTE, `last_ok_cycle_at`, NOW())"
                    f" AS ok_age_min FROM {_t('sync_health', meta_db)}"
                    f" WHERE `health_key`=%s",
                    (health_key,), fetch="one")
        if row:
            n = int(row.get("consecutive_failures") or 0)
            st["consecutive_failures"] = n
            st["last_error"] = row.get("last_error")
            st["last_cycle_at"] = _dt_str(row.get("last_cycle_at"))
            st["last_ok_cycle_at"] = _dt_str(row.get("last_ok_cycle_at"))
            if row.get("ok_age_min") is not None:
                st["ok_age_h"] = round(max(0.0, int(row["ok_age_min"]) / 60.0), 1)
            if n >= MAX_FAILURES:
                # Le message brut (`last_error`) reste à part : la page le replie.
                depuis = st["last_ok_cycle_at"]
                st["reasons"].append(
                    f"Les {n} dernières synchronisations ont échoué. "
                    + (f"La dernière réussie date du {periode_core.date_dite(depuis)}." if depuis
                       else "Aucune n'a réussi depuis le début du suivi."))
    except Exception as e:  # noqa: BLE001 — table absente : l'autre signal juge
        if not _table_absente(e):
            refus.append("compteur")

    if freshness_source:
        try:  # détecteur 2 — la fraîcheur mesurée par le lecteur
            row = _exec(conn_factory,
                        f"SELECT MAX(`ended_at`) AS last_ok, "
                        f"TIMESTAMPDIFF(MINUTE, MAX(`ended_at`), NOW()) AS age_min "
                        f"FROM {_t('run_log', meta_db)} "
                        f"WHERE `status`='ok' AND `source`=%s",
                        (freshness_source,), fetch="one")
            if row and row.get("age_min") is not None:
                age_h = max(0.0, int(row["age_min"]) / 60.0)
                st["last_ok_sync"] = _dt_str(row.get("last_ok"))
                st["freshness_h"] = round(age_h, 1)
                if age_h > MAX_FRESHNESS_H:
                    st["reasons"].append(
                        f"La synchronisation « {freshness_source} » n'a pas réussi depuis "
                        f"{round(age_h)} heures. La dernière réussie date du "
                        f"{periode_core.date_dite(st['last_ok_sync'])}.")
        except Exception as e:  # noqa: BLE001
            if not _table_absente(e):
                refus.append("fraîcheur")
    else:
        refus.append("fraîcheur non mesurée")

    if st["reasons"]:
        st["level"] = "alert"
    elif "compteur" in refus and (not freshness_source or "fraîcheur" in refus):
        st["level"] = "unknown"
        st["reasons"].append(
            "La base du cockpit n'a pas répondu : impossible de savoir si la synchronisation "
            "marche. Vos chiffres sont peut-être à jour, peut-être anciens.")
    return st


_table_absente = db_core.table_absente


def _dt_str(v):
    return v.strftime("%Y-%m-%d %H:%M") if isinstance(v, datetime) else \
        (str(v)[:16] if v else None)


# ── l'alerte qui remonte au mainteneur ──────────────────────────────────────
#
# Ce qui monte : des COMPTEURS, un identifiant d'instance, une nature, un
# niveau, une date, un nonce. Jamais `last_error` (il porte le nom de la
# source du client et le message brut de son serveur), jamais
# `freshness_source` (un nom de table du client), jamais les `reasons`. Le
# détail LISIBLE reste chez le client — le bandeau et le rapport mensuel.
# Un test parcourt le corps récursivement et échoue sur toute chaîne qui
# n'est ni un identifiant, ni un statut, ni une date.

ALERTE_PATH = "/v1/alerte"
ALERTE_KINDS = ("sync", "calibration", "licence")

# Les compteurs qu'une nature a le droit de porter — EN MIROIR de la liste
# blanche du control plane. Une clé de plus s'ajoute des DEUX côtés, ensemble.
COMPTEURS_PAR_KIND = {
    "sync": ("consecutive_failures", "freshness_h", "max_failures", "max_freshness_h"),
    "calibration": ("total", "ok", "drift", "error"),
    "licence": (),
}
MARKER_FILE = ".doctrine-core.json"
_ID_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}$")


_voisin = db_core.voisin


def _telemetry():
    mod = _voisin("telemetry_core")
    if mod is None or not hasattr(mod, "post_json"):
        return None
    return mod


def _instance_id(root="."):
    """L'identifiant d'instance : `instance_id` au premier niveau du
    marqueur (posé par l'amorce, ou depuis une clé vérifiée), sinon celui du
    bloc `licence`, s'il le porte. Ce qui ne ressemble pas à un identifiant
    vaut None : le control plane range de toute façon la ligne sous
    l'identité de la clé `Bearer`."""
    try:
        data = json.loads((Path(root or ".") / MARKER_FILE).read_text(encoding="utf-8"))
        bloc = data.get("licence") if isinstance(data.get("licence"), dict) else {}
        iid = next((v for v in (data.get("instance_id"), bloc.get("instance_id"))
                    if isinstance(v, str) and v.strip()), None)
    except Exception:  # noqa: BLE001
        iid = None
    return iid if isinstance(iid, str) and _ID_OK.match(iid) else None


def _nombre(v):
    """Un entier ou un flottant FINI, ou None. Un booléen n'en est pas un,
    une chaîne non plus — elle passerait pour un compteur."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    if isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))):
        return None
    return v


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _since(st, level, now):
    """Depuis quand ça dure, en UTC — ou None. Toujours dérivé d'une DURÉE
    mesurée par le serveur de base, jamais d'un horodatage lu en base (dans
    le fuseau de ce serveur, recopié avec un « Z » il mentirait)."""
    if level != "alert":
        return _iso(now)
    ages = []
    n, seuil_n = _nombre(st.get("consecutive_failures")), _nombre(st.get("max_failures"))
    age_cycle = _nombre(st.get("ok_age_h"))
    if None not in (n, seuil_n, age_cycle) and n >= seuil_n:
        ages.append(age_cycle)
    fr, seuil_fr = _nombre(st.get("freshness_h")), _nombre(st.get("max_freshness_h"))
    if None not in (fr, seuil_fr) and fr > seuil_fr:
        ages.append(fr)
    return _iso(now - timedelta(hours=max(ages))) if ages else None


def alerte_payload(st, level, kind="sync", root=".", now=None):
    """Le corps EXACT de `POST /v1/alerte` :

        {"instance_id": "acme", "kind": "sync", "level": "alert",
         "since": "2026-09-01T04:00:00Z",
         "compteurs": {"consecutive_failures": 5, "freshness_h": 38.2,
                       "max_failures": 3, "max_freshness_h": 24},
         "nonce": "…"}

    Construit champ par champ à partir de `st`, JAMAIS par recopie. Un
    compteur qui n'est pas un nombre est retiré plutôt que converti.
    """
    now = now or datetime.now(timezone.utc)
    kind = kind if kind in ALERTE_KINDS else "sync"
    compteurs = {}
    for cle in COMPTEURS_PAR_KIND.get(kind, ()):
        v = _nombre(st.get(cle))
        if v is not None:
            compteurs[cle] = v
    return {"instance_id": _instance_id(root),
            "kind": kind,
            "level": "ok" if level == "ok" else "alert",
            "since": _since(st, level, now),
            "compteurs": compteurs,
            "nonce": secrets.token_hex(16)}


def push_alerte(st, level, root=None, log=None, kind="sync", now=None, cfg=None):
    """Fait monter l'alerte au control plane. Vrai s'il l'a acceptée. Le
    transport (adresse, jeton) vient de `.doctrine.json` et de
    l'environnement, par `telemetry_core`. Ne lève JAMAIS : control plane
    injoignable, voisin absent → un mot sur le journal et faux."""
    log = log or (lambda *_: None)
    root = root or "."
    mod = _telemetry()
    if mod is None:
        log("  santé synchro : moteur de télémétrie absent, alerte non remontée")
        return False
    try:
        payload = alerte_payload(st, level, kind=kind, root=root, now=now)
        resp = mod.post_json(ALERTE_PATH, payload, cfg if cfg is not None else mod.transport(root),
                             log=log, label="alerte")
    except Exception as e:  # noqa: BLE001 — un voisin d'une autre version ne casse pas le cycle
        log(f"  santé synchro : alerte non remontée ({type(e).__name__}: {e})")
        return False
    return bool(resp and resp.get("ok"))


# ── notification (côté cycle) ───────────────────────────────────────────────

def notify_if_needed(conn_factory, st, root=None, meta_db=None, health_key=HEALTH_KEY,
                     log=None, cfg=None):
    """Pousse l'alerte (ou son rétablissement) au control plane.

    Un push à l'ENTRÉE en alerte, un rappel par jour tant qu'elle dure, un
    push de rétablissement à la sortie — l'état de notification vit dans
    `sync_health` et survit aux redéploiements. `notified_at` n'avance que
    si le control plane a accepté : un envoi raté se retente au cycle
    suivant. Rend ce qui s'est passé : True si une alerte (ou un
    rétablissement) est PARTIE et a été acceptée, False si un envoi était
    dû mais n'a pas abouti, None s'il n'y avait rien à envoyer. Le « ok » est aussi émis quand l'état de notification est
    INCONNU (jamais poussé, base restaurée) : c'est le seul moyen de
    refermer une alerte restée orpheline là-haut, et le serveur répond
    « rien à faire » sans erreur quand il n'y en a pas. Sur `unknown`
    (aucune mesure), rien ne part : on n'affirme ni une panne ni un
    rétablissement qu'on n'a pas constatés.
    """
    log = log or (lambda *_: None)
    try:
        row = _exec(conn_factory,
                    f"SELECT `notified_level`, "
                    f"TIMESTAMPDIFF(MINUTE, `notified_at`, NOW()) AS age_min "
                    f"FROM {_t('sync_health', meta_db)} WHERE `health_key`=%s",
                    (health_key,), fetch="one") or {}
    except Exception as e:  # noqa: BLE001
        log(f"  santé synchro : état de notification illisible ({type(e).__name__})")
        return None
    level, age_min = row.get("notified_level"), row.get("age_min")
    if st["level"] == "alert":
        rappel_du = age_min is None or int(age_min) >= REMIND_H * 60
        if level == "alert" and not rappel_du:
            return None
        new_level, constat = "alert", False
    elif st["level"] != "ok":
        return None
    elif level == "alert" or (level is None and row):
        new_level, constat = "ok", level is None
    else:
        return None
    monte = push_alerte(st, new_level, root=root, log=log, cfg=cfg)
    if monte or constat:
        try:
            _exec(conn_factory,
                  f"UPDATE {_t('sync_health', meta_db)} SET `notified_at`=NOW(), "
                  f"`notified_level`=%s WHERE `health_key`=%s",
                  (new_level, health_key))
        except Exception as e:  # noqa: BLE001
            log(f"  santé synchro : état de notification non persisté ({type(e).__name__})")
    return bool(monte)


# ── journal des cycles (pour la carte de l'instance) ────────────────────────

def recent_cycles(conn_factory, limit=48, meta_db=None, health_key=HEALTH_KEY):
    """Les derniers cycles, du plus récent au plus ancien — la matière de la
    carte « santé de la synchro ». Liste vide si la table n'existe pas
    encore (worker jamais passé)."""
    try:
        return _exec(conn_factory, f"""
            SELECT `started_at`, `ended_at`, `steps_total`, `steps_ok`,
                   `critical_ok`, `detail`
            FROM {_t('cycle_log', meta_db)} WHERE `health_key`=%s
            ORDER BY `started_at` DESC LIMIT %s
            """, (health_key, int(limit)), fetch="all")
    except Exception:  # noqa: BLE001
        return []
