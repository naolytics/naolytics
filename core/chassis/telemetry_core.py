"""Télémétrie — le châssis (MANAGED par doctrine-core).

La ligne de commande, ses règles et ses sorties : `USAGE` et `EPILOG`.

Le besoin : savoir quelle instance va mal — un chiffre de référence en
dérive, une synchro figée, un core en retard — sans jamais lire une donnée
de l'entreprise.

Le principe : chaque jour (`core.cycle`), l'instance envoie au control
plane un paquet de COMPTEURS ET DE STATUTS — instance, version installée
et disponible, statut de la licence (celui du juge, `licence_core`),
niveau de santé de la synchro, compte du dernier rejeu de calibration,
verdict du dernier rapport de conformité, l'avancement de
l'installation (étape, attentes, jours sans progrès), et le décompte des
comptes (les personnes, les comptes techniques : deux entiers). Le
carnet d'installation pousse aussi le paquet à chacun de ses gestes : il
n'y a ni worker ni cycle pendant une installation, et une installation
bloquée doit se voir au tableau de bord avant l'appel du client.
Jamais une valeur de KPI, jamais un nom de table, jamais un libellé libre :
la forme du paquet est testée champ par champ.

En retour, le control plane dit ce qu'il sait : la dernière version publiée
et la licence telle que LUI la voit — le SERVICE (statut, fin de période),
une information : l'usage se juge sur la clé, chez l'instance. Le marqueur
`.doctrine-core.json` s'en met à jour (`core_latest`, `licence.service`) —
c'est ce que lisent le harnais (`core-outdated`) et le cockpit — et la base
méta aussi (`instance_state`), parce que sur un déploiement à deux
conteneurs le web ne voit pas le marqueur du worker. Deux choses de plus,
qui concernent l'usage : la clé COURANTE, quand elle n'est pas celle que
l'instance a présentée — rangée par le juge dans la table sensible
`licence_cles` (`licence_core.poser`), c'est par là qu'un renouvellement
atteint un worker déployé —, et la RÉVOCATION, enregistrée au marqueur et
dans `instance_state` : son plancher couvre toutes les clés que l'instance
détient (le poste, la base) et l'instant de la réponse (`revoque_le`).
La clé n'entre jamais ni dans le paquet, ni dans le marqueur, ni dans
`instance_state`.

Ce module tient aussi le CANAL vers le control plane pour ses voisins
(`post_json`, `get_json`, et `requete_json` pour les gestes du cockpit qui
relaient la réponse, refus compris) : les règles qui protègent la clé — https
obligatoire hors hôte local, aucune redirection suivie, `Bearer`, délai
borné — y vivent pour tous ses appelants (la synchro tient les siennes,
`sync/bundle.py`), et le `Bearer` y est la meilleure clé
valable de l'instance, base méta comprise (`licence_core.porteur`). Tout
échoue OUVERT : `collect()` rend toujours un paquet, `push()` ne lève
jamais.
"""
import argparse
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import cli_core, db_core
from .sync import config as _config

USAGE = """\
La télémétrie : les compteurs et statuts de l'instance, envoyés au control
plane.

  python3 -m core.telemetry_core push [--root DIR] [--dry-run] [--json]
"""

EPILOG = """\
--dry-run --json montre tout ce qui monterait, sans l'envoyer.

Sorties : 0 envoyé, ou envoi impossible (réseau : reporté, ce n'est pas une
erreur) · 2 erreur interne.
"""

MARKER_FILE = ".doctrine-core.json"
TELEMETRY_PATH = "/v1/telemetry"

# L'ÉTAT VIVANT DE LA LICENCE ET DE LA VERSION, en base plutôt que dans le
# seul marqueur : sur App Platform, le web et le worker sont deux CONTENEURS
# sans disque commun. Un magasin clé → JSON, volontairement générique.
DDL_STATE = {
    "mysql": [
        """
        CREATE TABLE IF NOT EXISTS {t} (
          `key`        VARCHAR(64) NOT NULL,
          `value`      TEXT        NULL,
          `updated_at` DATETIME    NOT NULL,
          PRIMARY KEY (`key`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
    ],
    "sqlite": [
        """
        CREATE TABLE IF NOT EXISTS {t} (
          key        TEXT PRIMARY KEY,
          value      TEXT NULL,
          updated_at TEXT NOT NULL
        )
        """,
    ],
}
STATE_KEYS = ("licence", "core_latest", "pushed_at")


# ── outillage ───────────────────────────────────────────────────────────────

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Aucune redirection suivie : urllib recopierait `Authorization` vers
    l'hôte de destination, quel qu'il soit (même règle que `sync.bundle`)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect())


def _url_ok(base):
    from urllib.parse import urlsplit
    u = urlsplit(base)
    return u.scheme == "https" or (u.scheme == "http" and
                                   (u.hostname or "") in ("127.0.0.1", "localhost", "::1"))


def _now_utc():
    return datetime.now(timezone.utc)


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 — absent ou illisible = inconnu
        return {}


def transport(root=None, conn_factory=None, meta_db=None, dialect=None):
    """`{"control_plane", "token"}` : l'adresse (celle du moteur, ou le
    `control_plane` de `.doctrine.json` ; None si la clé vaut null) et la
    clé de licence qui part en `Bearer` — la meilleure clé VALABLE de CETTE
    instance (`_porteur`) : `.doctrine-licence`, l'environnement, le `.env`,
    et la base méta quand l'appelant a sa fabrique (`conn_factory`) — un
    worker dont l'image porte encore la clé de la période d'avant présente
    la courante, que la télémétrie a rangée en base, et le control plane
    refuse une clé échue sur ses canaux d'écriture. Jamais la clé valable
    d'une autre instance. Une CLI lancée d'ailleurs avec `--root` présente
    la clé de l'instance qu'elle vise, pas celle du répertoire courant."""
    try:
        cfg = _config.charger(root)
    except _config.ConfigError:
        cfg = dict(_config.DEFAUTS)
    return {"control_plane": cfg.get("control_plane") or None,
            "token": _porteur(root, conn_factory, meta_db, dialect)}


def _porteur(root, conn_factory=None, meta_db=None, dialect=None):
    """La clé du `Bearer` : celle du juge (`licence_core.porteur`, base
    comprise — explicitement par la fabrique, ou celle que son dernier
    jugement du processus y a lue), sinon la meilleure clé du poste
    (`config.jeton`) quand le juge ne se charge pas (une copie partielle du
    châssis). Jamais d'exception."""
    juge = _voisin("licence_core")
    if juge is not None and hasattr(juge, "porteur"):
        try:
            return juge.porteur(root, conn_factory=conn_factory, meta_db=meta_db,
                                dialect=dialect if conn_factory is not None else None)
        except Exception:  # noqa: BLE001 — le juge ne lève pas ; à défaut, le poste
            pass
    try:
        return _config.jeton(root)
    except Exception:  # noqa: BLE001
        return None


_voisin = db_core.voisin


def _count(v):
    """Un compteur ENTIER, quoi qu'on lui donne — un float serait une
    valeur, et une valeur ne monte pas."""
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


# ── les sources du paquet ───────────────────────────────────────────────────

_table_absente = db_core.table_absente


def _sync_level(conn_factory, meta_db, dialect):
    """`ok|alert|unknown` d'après `sync_health` : le compteur au-dessus du
    seuil, ou une alerte poussée et pas encore rétablie. Table absente →
    `ok` (sans worker, pas d'alerte à rapporter) ; table ILLISIBLE →
    `unknown` (une synchro qu'on ne sait pas lire n'est pas « ok »)."""
    if conn_factory is None:
        return "ok"
    sh = _voisin("sync_health_core")
    max_failures = getattr(sh, "MAX_FAILURES", 3)
    t = db_core.meta_table("sync_health", dialect=dialect, meta_db=meta_db)
    try:
        rows = _exec(conn_factory, f"SELECT consecutive_failures, notified_level FROM {t}",
                     fetch="all")
    except Exception as e:  # noqa: BLE001
        return "ok" if _table_absente(e) else "unknown"
    for r in rows:
        if _count(r.get("consecutive_failures")) >= max_failures:
            return "alert"
        if r.get("notified_level") == "alert":
            return "alert"
    return "ok"


def _calibration(conn_factory, meta_db, dialect):
    out = {"total": 0, "ok": 0, "drift": 0, "last_replay": None}
    mod = _voisin("calibration_core") if conn_factory is not None else None
    if mod is None:
        return out
    try:
        st = mod.status(conn_factory, meta_db=meta_db, dialect=dialect) or {}
    except Exception:  # noqa: BLE001
        return out
    out["total"], out["ok"], out["drift"] = (_count(st.get("total")), _count(st.get("ok")),
                                             _count(st.get("drift")))
    last = st.get("last_replay")
    out["last_replay"] = str(last)[:16] if last else None
    return out


def _conformite(now, conn_factory=None, meta_db=None, dialect="mysql"):
    """Le verdict du dernier rapport de conformité (le mois écoulé), lu en
    base par `conformite_core.load_report`. Pas de rapport, pas de moteur →
    `unknown`."""
    mod = _voisin("conformite_core")
    today = now.date()
    y, m = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
    month = f"{y:04d}-{m:02d}"
    out = {"month": month, "level": "unknown"}
    if mod is None or conn_factory is None:
        return out
    try:
        report = mod.load_report(conn_factory, month, meta_db=meta_db, dialect=dialect)
        if report:
            lv = mod.level(report)
            out["level"] = lv if lv in ("ok", "alert") else "unknown"
    except Exception:  # noqa: BLE001
        pass
    return out


# L'avancement de l'installation : toujours présent, forme fixe — des Nones
# quand il n'y a pas de carnet (une instance installée sans carnet, ou
# dont le carnet est illisible), pour que le control plane lise la même clé
# partout.
_INSTALLATION_ABSENTE = {"phase": None, "faites": None, "attentes": None,
                         "jours_sans_progres": None, "close": None, "total": None}


def _installation(root, now):
    """Les compteurs du carnet (`installation_core.telemetrie`), repassés au
    tamis de la forme : des entiers et un booléen, rien d'autre — même si
    le voisin en rendait plus. Pas de carnet, pas de voisin : des Nones."""
    mod = _voisin("installation_core")
    if mod is None:
        return dict(_INSTALLATION_ABSENTE)
    try:
        t = mod.telemetrie(root, now=now)
    except Exception:  # noqa: BLE001
        return dict(_INSTALLATION_ABSENTE)
    if not isinstance(t, dict):
        return dict(_INSTALLATION_ABSENTE)
    return {"phase": _count(t.get("phase")), "faites": _count(t.get("faites")),
            "attentes": _count(t.get("attentes")),
            "jours_sans_progres": _count(t.get("jours_sans_progres")),
            "close": t.get("close") is True, "total": _count(t.get("total"))}


# Le décompte des comptes : toujours présent, forme fixe — des Nones quand
# il ne se lit pas (pas de base, une base muette), pour que le control
# plane distingue « aucun compte » (zéro) de « je ne sais pas » (None).
_COMPTES_INCONNUS = {"personnes": None, "techniques": None}


def _comptes(conn_factory, meta_db, dialect):
    """Deux ENTIERS (`comptes_core.decompte`) : les personnes — les comptes
    ouverts dont la personne a choisi son mot de passe, hors comptes
    techniques — et les comptes techniques. Jamais un nom, jamais un
    e-mail, jamais un profil. Sans base, sans voisin ou sur une erreur : des
    Nones."""
    mod = _voisin("comptes_core") if conn_factory is not None else None
    if mod is None:
        return dict(_COMPTES_INCONNUS)
    try:
        d = mod.decompte(conn_factory, meta_db=meta_db, dialect=dialect)
        return {"personnes": max(0, int(d["personnes"])), "techniques": max(0, int(d["techniques"]))}
    except Exception:  # noqa: BLE001
        return dict(_COMPTES_INCONNUS)


# ── collect ─────────────────────────────────────────────────────────────────

# Les statuts de licence qu'un paquet peut porter — ceux du juge, et
# `lapsed`, qu'un bloc du marqueur peut encore porter (le repli sans juge).
STATUTS_LICENCE = ("ok", "expiring", "expired", "lapsed", "revoked", "unknown")


def instance_du_marqueur(marker):
    """L'identifiant de l'instance : `instance_id` au PREMIER NIVEAU du
    marqueur (posé par l'amorce, ou depuis une clé vérifiée — jamais d'une
    donnée non signée), sinon celui du bloc `licence`, s'il le porte ; None
    sans l'un ni l'autre."""
    if not isinstance(marker, dict):
        return None
    bloc = marker.get("licence") if isinstance(marker.get("licence"), dict) else {}
    for v in (marker.get("instance_id"), bloc.get("instance_id")):
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def _licence_status(root, marker, conn_factory, meta_db, dialect):
    """Le statut de la licence tel que le JUGE le rend (`licence_core.droit`,
    la clé vérifiée sur place, la base méta comprise) — pas le bloc du
    marqueur, que la synchro calcule et que plus rien ne rafraîchit entre
    deux synchros : sur un worker déployé, il dirait encore `ok` d'une clé
    expirée depuis. Sans juge chargé (une copie partielle du châssis) : le
    statut du marqueur, à titre d'information. Jamais d'exception."""
    juge = _voisin("licence_core")
    if juge is not None:
        try:
            st = juge.droit(root=root, conn_factory=conn_factory, meta_db=meta_db,
                            dialect=dialect if conn_factory is not None else None).get("statut")
            if st in STATUTS_LICENCE:
                return st
        except Exception:  # noqa: BLE001 — le juge est total ; à défaut, le marqueur
            pass
    bloc = marker.get("licence") if isinstance(marker.get("licence"), dict) else {}
    st = bloc.get("status")
    return st if st in STATUTS_LICENCE else "unknown"


def collect(root=".", conn_factory=None, meta_db=None, dialect="mysql", now=None):
    """Le paquet :

        {"instance_id", "ts", "core_version", "core_latest", "licence_status",
         "sync_level", "calibration": {"total", "ok", "drift", "last_replay"},
         "conformite": {"month", "level"},
         "installation": {"phase", "faites", "attentes", "jours_sans_progres", "close",
                          "total"},
         "comptes": {"personnes", "techniques"}}

    Toujours rendu, jamais d'exception : ce qui ne se lit pas vaut None ou
    zéro. Rien d'autre que des identifiants, statuts, dates, versions,
    entiers — et le booléen `installation.close` — n'y entre : un test le
    vérifie champ par champ. `comptes` : deux entiers, ce que l'abonnement
    compte (`comptes_core.decompte`) — aucun nom, aucun e-mail. `instance_id` : celui du marqueur
    (`instance_id`) ; `licence_status` : celui du juge — jamais la clé.
    """
    root = Path(root)
    now = now or _now_utc()
    marker = _read_json(root / MARKER_FILE)
    return {
        "instance_id": instance_du_marqueur(marker),
        "ts": _iso(now),
        "core_version": marker.get("core_version"),
        "core_latest": (marker.get("core_latest") or {}).get("version"),
        "licence_status": _licence_status(root, marker, conn_factory, meta_db, dialect),
        "sync_level": _sync_level(conn_factory, meta_db, dialect),
        "calibration": _calibration(conn_factory, meta_db, dialect),
        "conformite": _conformite(now, conn_factory, meta_db, dialect),
        "installation": _installation(root, now),
        "comptes": _comptes(conn_factory, meta_db, dialect),
    }


# ── le canal HTTP, mutualisé ────────────────────────────────────────────────
#
# Cinq appelants (la télémétrie, l'alerte, la remontée, le résumé de
# conformité, la sonde du control plane à l'installation) et, pour eux, un
# seul endroit où vivent les règles qui protègent la clé : https:// hors
# hôte local, aucune redirection suivie, `Bearer` posé à la main, délai
# borné, jamais d'exception. La synchro tient les mêmes garde-fous de la clé
# pour ses propres appels (`sync/bundle.py`), mais lève : sa CLI dit
# l'échec.

def _endpoint(path, cfg, log, label):
    """(url, en-têtes, délai) prêts pour l'appel, ou None si l'appel est
    impossible : control plane joignable seulement en clair. Le `Bearer` :
    celui de `cfg` (`transport(root)`, la meilleure clé de l'instance
    visée) ; un `cfg` qui ne dit rien de la clé prend celle de la racine
    courante (`_porteur`) — mais un `cfg` qui dit « aucune » (`token`
    None) part anonyme : la clé d'une autre racine ne la remplace pas."""
    cfg = cfg or {}
    base = cfg.get("control_plane")
    if not base:
        log(f"  {label} : control_plane désactivé (null dans {_config.FICHIER}), rien envoyé")
        return None
    if not isinstance(base, str) or not _url_ok(base):
        log(f"  {label} : control_plane doit être une URL https:// ({base!r}) — la clé ne "
            "voyage pas en clair, rien envoyé")
        return None
    token = cfg["token"] if "token" in cfg else _porteur(None)
    headers = {"Accept": "application/json", "User-Agent": "doctrine-telemetry"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    else:
        log(f"  {label} : pas de clé de licence (ni {_config.FICHIER_CLE}, ni "
            "environnement), envoi anonyme")
    return base.rstrip("/") + path, headers, float(cfg.get("timeout_s") or _config.TIMEOUT_S)


def _call(url, method, data, headers, timeout, log, label, quiet_404=False):
    """(statut, corps brut) — `corps` vaut None dès qu'il n'y a rien à lire,
    et `statut` vaut None quand le serveur n'a même pas répondu."""
    try:
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with _OPENER.open(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        if e.code == 404 and quiet_404:
            log(f"  {label} : rien à {url} (HTTP 404)")
            return e.code, None
        try:
            detail = e.read(300).decode("utf-8", "replace").strip()
        except Exception:  # noqa: BLE001
            detail = ""
        log(f"  {label} : refusée par {url} ({e.code}{' — ' + detail if detail else ''})")
        return e.code, None
    except Exception as e:  # noqa: BLE001 — réseau, DNS, délai : reporté à demain
        log(f"  {label} : {url} injoignable ({type(e).__name__}: {e})")
        return None, None


def post_json(path, payload, cfg=None, log=None, label="télémétrie"):
    """`POST {control_plane}{path}` avec `Authorization: Bearer <clé>`.
    Rend le dict de la réponse (avec `ok` déduit du statut s'il manque) ou
    None — URL en clair, réseau, 4xx/5xx, corps non JSON — après un mot sur
    stderr. Ne lève JAMAIS. `cfg` : `transport(root)`, ou rien (défauts)."""
    log = log or (lambda m: print(m, file=sys.stderr))
    prepared = _endpoint(path, cfg, log, label)
    if prepared is None:
        return None
    url, headers, timeout = prepared
    headers["Content-Type"] = "application/json"
    try:
        body = json.dumps(payload).encode("utf-8")
    except Exception as e:  # noqa: BLE001 — un payload difforme ne casse pas le cycle
        log(f"  {label} : corps non sérialisable ({type(e).__name__}), rien envoyé")
        return None
    status, raw = _call(url, "POST", body, headers, timeout, log, label)
    if raw is None:
        return None
    try:
        data = json.loads(raw.decode("utf-8")) if raw else {}
    except Exception:  # noqa: BLE001
        log(f"  {label} : réponse illisible de {url} (HTTP {status})")
        return None
    if not isinstance(data, dict):
        log(f"  {label} : réponse inattendue de {url} (HTTP {status})")
        return None
    data.setdefault("ok", 200 <= status < 300)
    log(f"  {label} : envoyée à {url} (HTTP {status})")
    return data


def get_json(path, cfg=None, log=None, label="télémétrie"):
    """`GET {control_plane}{path}` avec `Authorization: Bearer <clé>` →
    (données, statut) : `(dict, 200)`, `(None, 404)`, `(None, code)`, ou
    `(None, None)` sans réponse du tout. Ne lève JAMAIS."""
    log = log or (lambda m: print(m, file=sys.stderr))
    prepared = _endpoint(path, cfg, log, label)
    if prepared is None:
        return None, None
    url, headers, timeout = prepared
    status, raw = _call(url, "GET", None, headers, timeout, log, label, quiet_404=True)
    if raw is None:
        return None, status
    try:
        data = json.loads(raw.decode("utf-8")) if raw else None
    except Exception:  # noqa: BLE001
        log(f"  {label} : réponse illisible de {url} (HTTP {status})")
        return None, status
    if not isinstance(data, dict):
        log(f"  {label} : réponse inattendue de {url} (HTTP {status})")
        return None, status
    log(f"  {label} : reçue de {url} (HTTP {status})")
    return data, status


# La plus grande réponse qu'un geste du cockpit lit du control plane (la liste
# des invitations d'un parrain, deux cents lignes au plus) : au-delà, ce n'en
# est pas une, et elle ne se lit pas.
REPONSE_MAX = 1 << 20


def requete_json(methode, path, payload=None, cfg=None, log=None, label="control plane"):
    """`GET` (sans `payload`) ou `POST {control_plane}{path}`, en JSON, avec
    `Authorization: Bearer <clé>` → `(statut, corps)`, pour un geste du
    cockpit qui RELAIE la réponse : `statut` est le statut HTTP — un refus
    compris, dont le corps (`{"error", …}`) revient aussi —, ou
    `"desactive"` (rien n'est parti : `control_plane` vaut null, ou n'est
    pas en https hors hôte local), ou `"injoignable"` (aucune réponse) ;
    `corps` est l'objet JSON de la réponse, ou None. Le journal dit le
    statut, jamais le corps : une réponse peut porter un lien à usage
    unique. Ne lève JAMAIS."""
    log = log or (lambda m: print(m, file=sys.stderr))
    prepared = _endpoint(path, cfg, log, label)
    if prepared is None:
        return "desactive", None
    url, headers, timeout = prepared
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        try:
            data = json.dumps(payload).encode("utf-8")
        except Exception as e:  # noqa: BLE001 — un corps difforme ne part pas
            log(f"  {label} : corps non sérialisable ({type(e).__name__}), rien envoyé")
            return "desactive", None
    try:
        req = urllib.request.Request(url, data=data, headers=headers, method=methode)
        with _OPENER.open(req, timeout=timeout) as resp:
            status, raw = resp.status, resp.read(REPONSE_MAX + 1)
    except urllib.error.HTTPError as e:
        # Un refus, ou une redirection que `_NoRedirect` n'a pas suivie : son
        # corps se lit, borné — c'est lui qui dit pourquoi.
        status = e.code
        try:
            raw = e.read(REPONSE_MAX + 1)
        except Exception:  # noqa: BLE001
            raw = b""
    except Exception as e:  # noqa: BLE001 — réseau, DNS, délai
        log(f"  {label} : {url} injoignable ({type(e).__name__}: {e})")
        return "injoignable", None
    log(f"  {label} : {methode} {path} → HTTP {status}")
    if len(raw or b"") > REPONSE_MAX:
        return status, None
    try:
        corps = json.loads(raw.decode("utf-8")) if raw else None
    except Exception:  # noqa: BLE001 — pas de JSON : le statut seul parle
        corps = None
    return status, (corps if isinstance(corps, dict) else None)


# ── push ────────────────────────────────────────────────────────────────────

def push(payload, cfg=None, log=None):
    """`POST {control_plane}/v1/telemetry`. Rend la réponse JSON du serveur
    (`{"ok", "latest", "licence": {"status", "expires", "fin", "arret", …,
    "cle"?}}`) ou None. Ne lève JAMAIS."""
    return post_json(TELEMETRY_PATH, payload, cfg, log=log)


_ph = db_core.ph


_exec = db_core.executer


def _table(meta_db, dialect):
    return db_core.meta_table("instance_state", dialect=dialect, meta_db=meta_db)


def ensure_schema(conn_factory, meta_db=None, dialect="mysql"):
    for stmt in DDL_STATE[dialect]:
        db_core.creer_table(conn_factory, stmt.format(t=_table(meta_db, dialect)))


def save_state(conn_factory, valeurs, meta_db=None, dialect="mysql"):
    """Range les blocs de `valeurs` (clés de `STATE_KEYS`) dans
    `instance_state`. Vrai si quelque chose a été écrit. Ne lève jamais."""
    if conn_factory is None or not isinstance(valeurs, dict):
        return False
    a_ecrire = [(k, valeurs[k]) for k in STATE_KEYS
                if k in valeurs and valeurs[k] is not None]
    if not a_ecrire:
        return False
    t, ph = _table(meta_db, dialect), _ph(dialect)
    verbe = "INSERT OR REPLACE INTO" if dialect == "sqlite" else "REPLACE INTO"
    cle = "key" if dialect == "sqlite" else "`key`"
    val = "value" if dialect == "sqlite" else "`value`"
    maj = "updated_at" if dialect == "sqlite" else "`updated_at`"
    try:
        ensure_schema(conn_factory, meta_db, dialect)
        for k, v in a_ecrire:
            _exec(conn_factory,
                  f"{verbe} {t} ({cle}, {val}, {maj}) VALUES ({ph}, {ph}, {ph})",
                  (k, json.dumps(v, ensure_ascii=False),
                   datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        return True
    except Exception:  # noqa: BLE001
        return False


def state(conn_factory, meta_db=None, dialect="mysql"):
    """L'état que le dernier envoi a rangé : `{"licence", "core_latest",
    "pushed_at"}` — `licence` est le bloc du marqueur (le statut calculé
    hors ligne sur la clé, la vue du control plane sous `service`, et
    l'enregistrement de révocation quand il s'applique), `core_latest` la
    dernière version annoncée. Dictionnaire vide si la table n'existe pas,
    si la base est muette, ou si le cycle n'est jamais passé."""
    out = {}
    if conn_factory is None:
        return out
    t = _table(meta_db, dialect)
    try:
        rows = _exec(conn_factory, f"SELECT * FROM {t}", fetch="all") or []
    except Exception:  # noqa: BLE001
        return out
    for r in rows:
        k = r.get("key")
        if k not in STATE_KEYS:
            continue
        try:
            out[k] = json.loads(r.get("value"))
        except Exception:  # noqa: BLE001
            continue
    return out


def _sync_licence():
    """Le moteur de lecture des clés (`sync.licence`, stdlib), chargé à
    l'appel : il ne sert qu'à la révocation, et une copie partielle du
    châssis qui ne l'a pas envoie quand même son paquet."""
    from .sync import licence
    return licence


def _sync_applier():
    """L'entrée-sortie du marqueur (`sync.applier`, stdlib), chargée à
    l'appel, comme `_sync_licence` : elle ne sert qu'à reporter la réponse,
    et une copie partielle du châssis qui ne l'a pas envoie quand même son
    paquet."""
    from .sync import applier
    return applier


def _service(lic, checked):
    """La vue du SERVICE — ce que le control plane sait du contrat : son
    statut (`ok`, `expiring`, `expired`, `lapsed`, `revoked`) et la fin de
    période. Des mots et une date, recopiés champ par champ : rien d'autre
    de la réponse (ni l'instance, ni la clé) n'y entre."""
    mot = lambda v: v if isinstance(v, str) and len(v) <= 64 else None  # noqa: E731
    return {"status": mot(lic.get("status")), "expires": mot(lic.get("expires")),
            "checked_at": checked}


def _cles_detenues(root, conn_factory, meta_db, dialect):
    """Les clés que l'instance détient, `[(cle, source)]` : celles du poste
    (`config.cles_locales`) et — avec la fabrique — celles que le juge a
    rangées en base (`licence_cles`, lues par lui seul). Jamais
    d'exception : une base muette laisse les clés du poste."""
    juge = _voisin("licence_core")
    if conn_factory is not None and juge is not None and hasattr(juge, "cles_detenues"):
        try:
            return juge.cles_detenues(root, conn_factory, meta_db, dialect)
        except Exception:  # noqa: BLE001 — une base muette : les clés du poste
            pass
    return _config.cles_locales(root)


def _revoquer(bloc, root, cle, now, cles, revocations, revoque_le):
    """La révocation apprise : `{"status": "revoked", "revoque_cle_iat",
    "checked_at"}` posé sur le bloc, avec le message du juge. Son plancher
    (`sync.licence.revocation`) est le plus grand de `revoque_le` (l'instant
    de la réponse, horloge du control plane, s'il est là) et de l'`iat` de
    TOUTES les clés valables que l'instance détient — la clé présentée
    (`cle`), celles du poste et de la base (`cles`) : une clé plus récente
    rangée en base, que l'image ne porte pas encore et qui n'était pas le
    `Bearer`, est révoquée elle aussi. Il ne descend jamais sous celui des
    `revocations` déjà apprises (le marqueur, `instance_state`), et une
    révocation qui dure ne le change pas. Une clé émise après — un
    renouvellement, qui lève la révocation côté serveur — la lève
    (`sync.licence.retenir`)."""
    lic = _sync_licence()
    connues = ([(cle, None)] if cle else []) + list(cles)
    rec = lic.revocation(connues, maintenant=now, revoque_le=revoque_le, precedent=revocations,
                         instance_id=_config.instance_visee(root))
    bloc = dict(bloc)
    bloc.pop("revoque_cle_iat", None)
    bloc.update(rec)
    bloc["message"] = lic.message("revoked")
    return bloc


def _rejuger(bloc, root, cles, revocations):
    """Le control plane répond autre chose que `revoked` : RIEN ne s'efface —
    ce qui n'est pas signé ne fait que restreindre (la règle :
    `sync.licence`). Une révocation apprise (au marqueur ou dans
    `instance_state`) se rejuge HORS LIGNE sur les clés que l'instance
    détient (`cles`), à l'horloge réelle ; le plus haut des deux
    enregistrements se garde — l'image d'un worker redémarré ne fait
    pas oublier à la base ce qu'elle a appris. Le bloc ne change que si le
    statut ou le plancher change (le poste ne se réécrit pas chaque jour) ;
    la vue du service gardée."""
    lic = _sync_licence()
    if not any(lic.restreint(r) for r in revocations):
        return bloc
    neuf = lic.evaluate(cles, instance_id=_config.instance_attendue(root), precedent=revocations)
    if (neuf.get("status"), neuf.get("revoque_cle_iat")) == (bloc.get("status"),
                                                           bloc.get("revoque_cle_iat")):
        return bloc
    if "service" in bloc:
        neuf["service"] = bloc["service"]
    return neuf


def _licence_en_base(bloc):
    """Le bloc `licence` tel qu'il se range dans `instance_state` : celui du
    marqueur, sans ce qu'il dit d'un abonnement (`abonnement`, et le `message`
    qui le reprend). Personne ne les y lit — le juge n'y prend que la
    révocation, le cockpit que la vue du service —, et cette table se donne
    seule à un profil (`db_core.TABLES_META_NON_SENSIBLES`) : un prélèvement
    en échec ne se dit qu'aux superadmins (`licence_core.pour_le_compte`). Un
    bloc qui ne porte pas d'abonnement se range tel quel."""
    if not isinstance(bloc, dict) or "abonnement" not in bloc:
        return bloc
    return {k: v for k, v in bloc.items() if k not in ("abonnement", "message")}


def update_marker(root, response, now=None, conn_factory=None, meta_db=None,
                  dialect="mysql", cle=None):
    """Reporte dans `.doctrine-core.json` ce que le control plane a répondu,
    et dans `instance_state` (le web d'un déploiement à deux conteneurs ne
    voit que la base) :

    - `latest` → `core_latest` ;
    - `licence` → `licence.service = {"status", "expires", "checked_at"}`,
      la vue du SERVICE. Le statut du bloc reste celui que la synchro a
      calculé hors ligne sur la clé (le statut du serveur n'est pas celui
      de l'usage), et `instance_id` ne s'écrit que d'une clé VÉRIFIÉE ;
    - `licence.status == "revoked"` → la révocation (`_revoquer`), bornée
      par la clé présentée `cle`, toutes celles que l'instance détient
      (le poste, la base avec `conn_factory`) et `licence.revoque_le` —
      la seule chose du bloc que lise le juge ; sous un autre statut, la
      révocation apprise (au marqueur ou dans `instance_state`) se rejuge
      sur les clés (`_rejuger`).

    La clé de la réponse (`licence.cle`) n'entre ni dans le marqueur ni
    dans `instance_state` : `envoyer` la confie au juge. Ce que le marqueur
    dit d'un abonnement n'entre pas dans `instance_state` non plus
    (`_licence_en_base`). Fusion : les autres
    clés du marqueur restent intactes. Le fichier, suivi par git, ne se
    réécrit que si ce qu'il DIT change — la règle de la synchro
    (`applier.sans_date`) : un bloc qui ne change que par sa date reste tel
    quel, sa date aussi ; `instance_state` apprend l'envoi (`pushed_at`)
    à chaque réponse. Vrai si le marqueur a changé. Sans marqueur : rien."""
    if not isinstance(response, dict):
        return False
    f = Path(root) / MARKER_FILE
    if not f.is_file():
        return False
    try:
        marker = json.loads(f.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return False
    if not isinstance(marker, dict):
        return False
    instant = now or _now_utc()
    checked = _iso(instant)
    changed = False
    avant = {k: marker[k] for k in ("core_latest", "licence") if k in marker}
    latest = response.get("latest")
    if isinstance(latest, str) and latest:
        marker["core_latest"] = {"version": latest, "checked_at": checked}
        changed = True
    lic = response.get("licence")
    if isinstance(lic, dict) and lic:
        cur = dict(marker["licence"]) if isinstance(marker.get("licence"), dict) else {}
        cur["service"] = _service(lic, checked)
        try:
            # Ce que l'instance a déjà appris : le bloc du marqueur, et celui
            # de la base — le seul qui survive au redémarrage d'un worker.
            appris = state(conn_factory, meta_db, dialect).get("licence") if conn_factory else None
            revocations = [r for r in (cur, appris) if isinstance(r, dict)]
            cles = _cles_detenues(root, conn_factory, meta_db, dialect)
            if lic.get("status") == "revoked":
                cur = _revoquer(cur, root, cle, instant, cles, revocations,
                                lic.get("revoque_le"))
            else:
                cur = _rejuger(cur, root, cles, revocations)
        except Exception:  # noqa: BLE001 — sans lecteur de clés : la vue du service seule
            pass
        marker["licence"] = cur
        changed = True
    if not changed:
        return False
    applier = _sync_applier()
    for k, v in avant.items():
        if applier.sans_date(marker.get(k)) == applier.sans_date(v):
            marker[k] = v               # rien de neuf : le bloc reste, sa date aussi
    save_state(conn_factory, {"licence": _licence_en_base(marker.get("licence")),
                              "core_latest": marker.get("core_latest"),
                              "pushed_at": checked},
               meta_db, dialect)
    if all(marker.get(k) is avant.get(k) for k in ("core_latest", "licence")):
        return False
    try:
        applier.write_marker(root, marker)
    except Exception:  # noqa: BLE001
        return False
    return True


def _ranger_cle(root, response, conn_factory, meta_db, dialect, log):
    """La clé COURANTE que le control plane renvoie (`licence.cle`, quand
    elle n'est pas celle que l'instance a présentée) : rangée en base méta
    par le juge (`licence_core.poser`, source `telemetrie`), qui la VÉRIFIE
    — signature, format, instance — avant de l'écrire, et vide son cache :
    elle débloque sans redémarrage. C'est par là qu'un renouvellement
    atteint un worker déployé, qui n'a pas de dépôt à commiter. Sans base :
    rien (sur le poste, la synchro écrit le fichier). Indépendant du
    marqueur. Jamais d'exception ; le journal ne porte jamais la clé —
    seulement la raison du refus, dans les mots du juge. Vrai si rangée."""
    lic = response.get("licence") if isinstance(response, dict) else None
    cle = lic.get("cle") if isinstance(lic, dict) else None
    if not isinstance(cle, str) or not cle.strip() or conn_factory is None:
        return False
    juge = _voisin("licence_core")
    if juge is None or not hasattr(juge, "poser"):
        log("  télémétrie : clé de licence reçue, non rangée (moteur de licence absent)")
        return False
    try:
        r = juge.poser(cle, root=root, conn_factory=conn_factory, meta_db=meta_db,
                       dialect=dialect, source="telemetrie")
    except ValueError as e:
        log(f"  télémétrie : clé de licence reçue, refusée ({e})")
        return False
    except Exception as e:  # noqa: BLE001 — une base muette : la clé reviendra demain
        log(f"  télémétrie : clé de licence reçue, non rangée en base ({type(e).__name__})")
        return False
    if r.get("posee"):
        log(f"  télémétrie : clé de licence rangée en base — licence {r.get('statut')}, "
            f"servie jusqu'au {r.get('dernier_jour') or '?'}")
    return bool(r.get("posee"))


def envoyer(root, conn_factory=None, meta_db=None, dialect="mysql", log=None, dry_run=False,
            timeout_s=None):
    """Collecter, envoyer, reporter la réponse : le geste quotidien de
    `core.cycle`, et celui du carnet d'installation. Rend `(paquet, réponse,
    marqueur_mis_a_jour)`. `timeout_s` resserre le délai de l'appel (le
    carnet, qui borne son attente, veut que l'appel rende la main avant).
    Une clé courante dans la réponse va au juge (`_ranger_cle`), la vue du
    service et la révocation au marqueur (`update_marker`) ; le verdict
    gardé par le juge s'oublie ensuite — ce qui vient d'être appris se voit
    au prochain jugement, pas dans 30 s."""
    log = log or (lambda m: print(m, file=sys.stderr))
    payload = collect(root, conn_factory=conn_factory, meta_db=meta_db, dialect=dialect)
    if dry_run:
        return payload, None, False
    cfg = transport(root, conn_factory, meta_db, dialect)
    if timeout_s:
        cfg["timeout_s"] = timeout_s
    response = push(payload, cfg, log=log)
    if not response:
        return payload, response, False
    _ranger_cle(root, response, conn_factory, meta_db, dialect, log)
    updated = update_marker(root, response, conn_factory=conn_factory, meta_db=meta_db,
                            dialect=dialect, cle=cfg.get("token"))
    juge = _voisin("licence_core")
    if juge is not None and hasattr(juge, "oublier"):
        try:
            juge.oublier()
        except Exception:  # noqa: BLE001 — un cache qu'on ne vide pas expire de lui-même
            pass
    return payload, response, updated


# ── CLI ─────────────────────────────────────────────────────────────────────

def main(argv=None):
    p = cli_core.Analyseur(prog="core.telemetry_core", description=USAGE, epilog=EPILOG,
                           formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd")
    u = sub.add_parser("push", help="collecter et envoyer les compteurs au control plane")
    u.add_argument("--root", default=None)
    u.add_argument("--dry-run", action="store_true", help="collecter sans envoyer")
    u.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    if args.cmd != "push":
        p.print_help()
        return 0
    try:
        root = Path(args.root or db_core.racine()).resolve()
        with db_core.dans_la_racine(root):
            conn_factory = db_core.conn_factory(root)
            dialect = db_core.dialecte(conn_factory) if conn_factory else "mysql"
            payload, response, updated = envoyer(root, conn_factory, dialect=dialect,
                                                 dry_run=args.dry_run)
        if args.json:
            print(json.dumps({"payload": payload, "response": response,
                              "marker_updated": updated}, ensure_ascii=False, indent=2))
        else:
            print(f"télémétrie {payload.get('instance_id') or '?'} : "
                  f"core {payload.get('core_version') or '?'}, licence "
                  f"{payload.get('licence_status')}, synchro {payload.get('sync_level')}, "
                  f"calibration {payload['calibration']['ok']}/{payload['calibration']['total']} ok"
                  + (f", installation {payload['installation']['faites']} étape(s) faite(s)"
                     if payload["installation"]["phase"] is not None
                     and not payload["installation"]["close"] else "")
                  + " → "
                  + ("non envoyée (dry-run)" if args.dry_run
                     else ("envoyée" if response else "non envoyée"))
                  + (", marqueur mis à jour" if updated else ""))
        return 0
    except Exception as e:  # noqa: BLE001
        print(f"télémétrie : erreur interne — {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
