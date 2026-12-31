"""Rejeu de calibration — le châssis (MANAGED par doctrine-core).

La ligne de commande, ses règles et ses sorties : `USAGE` et `EPILOG`.

Le trou que ce moteur bouche : une constante de calibration (« le CA de
juin 2026 vaut 123 456,78 €, mesuré le 3 juillet par deux chemins ») est
un TEST DE SANTÉ, mais un test que personne ne rejoue n'est qu'une photo
qui jaunit. Une mise à jour du core, une migration de schéma, un périmètre
oublié dans une requête : les chiffres servis bougent sans que rien ne le
dise — la calibration reste écrite, fausse, et donc silencieuse.

Le principe : chaque nuit (`core.cycle`) et avant chaque descente de core
(la synchro), l'instance recalcule ses KPI calibrés à date figée et compare
au chiffre consigné. Trois issues par KPI : **ok** (l'écart tient dans la
tolérance), **drift** (la requête a tort jusqu'à preuve du contraire),
**error** (le calcul n'a pas abouti — hook absent, DWH injoignable : le KPI
n'est ni vérifié ni contredit, et ça se dit). Une ligne par KPI dans
`calibration_log`, un rejeu en UNE transaction ; le rapport mensuel et la
télémétrie y lisent leurs compteurs ; le web expose `status()` dans
`/api/meta` ; les modules d'un tableau officiel n'engagent que sur le DERNIER
rejeu du core INSTALLÉ, lu clé par clé (`dernier_rejeu`), et tant qu'il est récent
(`peremption` : `rejeu_valable_jours`, 7 jours par défaut) — une photo qui
jaunit ne confirme plus rien.

Chassis pur : stdlib uniquement, aucune règle d'instance. L'instance
fournit `calibration.json` (le template, posé une fois — `compute`,
`tolerance_default`, `kpis`), le hook de calcul `(key, params) -> nombre`
et, dans `.doctrine.json`, sa fabrique de connexion. Tout échoue OUVERT :
`replay()` ne lève jamais — une erreur devient un item `error`, une base
absente un mot dans `message`.
"""
import argparse
import json
import math
import sys
from datetime import datetime, timedelta
from pathlib import Path

from . import cli_core, db_core

USAGE = """\
Le rejeu de calibration : chaque KPI calibré, recalculé à date figée.

  .venv/bin/python -m core.calibration_core replay [--root DIR] [--json]
"""

EPILOG = """\
Sorties : 0 tout ok · 1 dérive · 2 non vérifié (aucun KPI rejoué, un KPI non
calculé, configuration absente, erreur interne, ou licence suspendue : le
refus est sur la sortie d'erreur, rien n'est rejoué ni écrit).
"""

CONFIG_FILE = "calibration.json"
MARKER_FILE = ".doctrine-core.json"
TOLERANCE_DEFAULT = 0.005
# Un rejeu CONFIRME (les modules d'un tableau officiel) tant qu'il a au plus ce
# nombre de jours — le défaut du moteur ; une instance le règle dans
# `calibration.json` (`rejeu_valable_jours`, un entier de 1 à 90). Au-delà,
# la nuit ne rejoue plus, et une photo qui jaunit ne confirme plus rien.
# Le même âge, par le même juge (`peremption`), vaut pour le rejeu d'une
# règle mesurée (`controles_core`) : ce réglage règle les deux — deux jours
# au moins pour une règle (`controles_core.jours_valables`).
REJEU_VALABLE_JOURS = 7
_REJEU_VALABLE_BORNES = (1, 90)
# Un rejeu daté de plus d'un jour dans le FUTUR ne confirme rien : une
# horloge fausse — et sans cette borne, il resterait « récent » des mois.
REJEU_AVANCE_TOLEREE = timedelta(days=1)

# Rétention du journal : une ligne par KPI et par nuit, donc quelques
# milliers de lignes par an — on garde plus d'un an pour que le rapport de
# conformité puisse comparer un mois à son homologue de l'an passé.
LOG_RETENTION_DAYS = 400

# Les colonnes bornées du journal (la DDL) : une valeur plus longue, une base
# en mode strict refuse sa ligne — et le rejeu s'écrivant en UNE instruction,
# c'est tout le rejeu qui ne s'écrirait pas. La clé s'écrit tronquée ; la
# version, normalisée (`_core_version`), l'est déjà.
CLE_MAX = 128        # `kpi_key` VARCHAR(128)
VERSION_MAX = 32     # `core_version` VARCHAR(32)

# Le refus de la CLI sous une licence suspendue : le rejeu est un calcul du
# core. La synchro, qui lance `replay` après une descente, reconnaît ces
# mots dans la sortie et dit « non vérifié : licence suspendue ».
REFUS_LICENCE = "licence suspendue, rejeu non lancé"

# Deux dialectes pour la même table : mysql (le DWH de l'instance, base méta
# composée) et sqlite (les tests). `{t}` est l'adresse rendue par `_table()`.
DDL = {
    "mysql": [
        """
        CREATE TABLE IF NOT EXISTS {t} (
          `id`           BIGINT       NOT NULL AUTO_INCREMENT,
          `ran_at`       DATETIME     NOT NULL,
          `kpi_key`      VARCHAR(128) NOT NULL,
          `expected`     DOUBLE       NULL,
          `actual`       DOUBLE       NULL,
          `delta_pct`    DOUBLE       NULL COMMENT 'écart relatif en %, signé ; NULL si attendu = 0',
          `status`       VARCHAR(16)  NOT NULL COMMENT 'ok|drift|error',
          `message`      TEXT         NULL,
          `core_version` VARCHAR(32)  NULL,
          PRIMARY KEY (`id`),
          KEY `by_time` (`ran_at`),
          KEY `by_kpi` (`kpi_key`, `ran_at`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
    ],
    "sqlite": [
        """
        CREATE TABLE IF NOT EXISTS {t} (
          id           INTEGER PRIMARY KEY AUTOINCREMENT,
          ran_at       TEXT    NOT NULL,
          kpi_key      TEXT    NOT NULL,
          expected     REAL    NULL,
          actual       REAL    NULL,
          delta_pct    REAL    NULL,
          status       TEXT    NOT NULL,
          message      TEXT    NULL,
          core_version TEXT    NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS {t}_by_time ON {t} (ran_at)",
        "CREATE INDEX IF NOT EXISTS {t}_by_kpi ON {t} (kpi_key, ran_at)",
    ],
}


# ── accès base ──────────────────────────────────────────────────────────────

def _table(meta_db=None, dialect="mysql"):
    return db_core.meta_table("calibration_log", dialect=dialect, meta_db=meta_db)


_ph = db_core.ph


_exec = db_core.executer


_table_absente = db_core.table_absente


def ensure_schema(conn_factory, meta_db=None, dialect="mysql"):
    for stmt in DDL[dialect]:
        db_core.creer_table(conn_factory, stmt.format(t=_table(meta_db, dialect)))


# ── la config de l'instance ─────────────────────────────────────────────────

def load(root="."):
    """`calibration.json` à la racine de l'instance, défauts appliqués :
    `compute`, `tolerance_default`, `kpis`, et `rejeu_valable_jours`
    (facultatif : un entier de 1 à 90 — autre chose, ou rien, vaut
    `REJEU_VALABLE_JOURS`). Lève si le fichier est absent ou illisible :
    c'est `replay()` qui traduit l'absence en résultat `error`."""
    f = Path(root) / CONFIG_FILE
    data = json.loads(f.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{CONFIG_FILE} : un objet JSON est attendu")
    cfg = {"compute": None, "tolerance_default": TOLERANCE_DEFAULT, "kpis": [],
           "rejeu_valable_jours": REJEU_VALABLE_JOURS}
    cfg.update({k: v for k, v in data.items() if k in cfg})
    cfg["kpis"] = [k for k in (cfg.get("kpis") or []) if isinstance(k, dict)]
    cfg["rejeu_valable_jours"] = _jours_valables(cfg["rejeu_valable_jours"])
    return cfg


def _jours_valables(v):
    """`rejeu_valable_jours` : un entier de 1 à 90 (un booléen n'en est pas
    un, ni « 7 », ni 7.5) — sinon le défaut du moteur."""
    bas, haut = _REJEU_VALABLE_BORNES
    if isinstance(v, int) and not isinstance(v, bool) and bas <= v <= haut:
        return v
    return REJEU_VALABLE_JOURS


def rejeu_valable_jours(root="."):
    """Les jours pendant lesquels un rejeu confirme encore, pour l'instance
    de `root` (`load`) — un fichier absent ou illisible vaut le défaut :
    une instance qui n'a rien réglé a la règle du moteur."""
    try:
        return load(root)["rejeu_valable_jours"]
    except Exception:  # noqa: BLE001 — pas de réglage : le défaut
        return REJEU_VALABLE_JOURS


def _core_version(root):
    """La version installée, lue dans le marqueur, NORMALISÉE — la même règle
    à l'écriture (`replay` : la colonne `core_version`) et à la lecture
    (`_du_core_installe`) : une chaîne non vide une fois ses blancs ôtés,
    bornée à sa colonne (`VERSION_MAX`) ; autre chose (vide, numérique,
    absente) ou un marqueur illisible : None, inconnue — NULL au journal, et
    la lecture cherche NULL. Deux règles, et un rejeu écrit sous une version
    que sa lecture ne reconnaît pas ne se retrouverait jamais : les
    officiels suspendus, le cycle qui rejoue à chaque passage."""
    try:
        v = json.loads((Path(root) / MARKER_FILE).read_text(encoding="utf-8")).get("core_version")
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(v, str) or not v.strip():
        return None
    return v.strip()[:VERSION_MAX]


def resolve_compute(spec, root="."):
    """Le hook de calcul de l'instance : un callable tel quel, ou une chaîne
    `module:fonction` importée depuis la racine de l'instance."""
    if callable(spec):
        return spec
    if not spec or not isinstance(spec, str) or ":" not in spec:
        raise ValueError("hook `compute` absent ou mal formé — attendu "
                         "\"module:fonction\" dans calibration.json")
    return db_core.charger_callable(spec, root)


# ── le rejeu ────────────────────────────────────────────────────────────────

def _as_number(v):
    """Un nombre FINI ou None — Decimal (pymysql) et int compris, bool exclu
    (True n'est pas un chiffre d'affaires) ; l'infini et NaN aussi (un
    entier trop grand pour un flottant compris) : ce n'est pas une mesure,
    et aucune base ne l'écrit — une seule ligne refusée, et tout le rejeu,
    écrit en une instruction, ne s'écrirait pas."""
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError, OverflowError):
        return None
    return f if math.isfinite(f) else None


def _non_fini(v):
    """Vrai pour un nombre que `_as_number` refuse parce qu'il n'est pas FINI
    (l'infini, NaN, un entier trop grand pour un flottant) — pour que le
    message le dise, plutôt que « un nombre est attendu »."""
    if v is None or isinstance(v, bool):
        return False
    try:
        return not math.isfinite(float(v))
    except OverflowError:
        return True
    except (TypeError, ValueError):
        return False


def _fmt(v):
    if v is None:
        return "—"
    if abs(v) >= 1:
        return f"{v:.2f}".rstrip("0").rstrip(".")
    return f"{v:.4g}"


def _replay_one(kpi, compute, tolerance_default):
    """Le verdict d'UN KPI. Ne lève jamais : toute exception du hook (et
    toute donnée absurde de la config) devient un item `error` — le rejeu
    des autres KPI continue, c'est le principe du fail-open."""
    key = str(kpi.get("key") or "?")
    item = {"key": key, "expected": None, "actual": None, "delta_pct": None,
            "status": "error", "message": ""}
    expected = _as_number(kpi.get("expected"))
    item["expected"] = expected
    if expected is None:
        item["message"] = ("`expected` non fini dans calibration.json (l'infini, NaN : un chiffre "
                           "de référence est un nombre fini)" if _non_fini(kpi.get("expected"))
                           else "`expected` absent ou non numérique dans calibration.json")
        return item
    tol = _as_number(kpi.get("tolerance"))
    if tol is None:
        tol = _as_number(tolerance_default)
        if tol is None:
            tol = TOLERANCE_DEFAULT
    tol = abs(tol)
    try:
        raw = compute(key, dict(kpi.get("params") or {}))
    except Exception as e:  # noqa: BLE001 — le hook a échoué : erreur, pas dérive
        item["message"] = f"calcul en échec : {type(e).__name__}: {e}"[:1000]
        return item
    actual = _as_number(raw)
    item["actual"] = actual
    if actual is None:
        # L'infini, NaN : une erreur qui le dit — et qui s'écrit (colonnes de
        # mesure vides), avec le reste du rejeu.
        item["message"] = (f"le hook a rendu {raw!r} — un nombre FINI est attendu (l'infini, "
                           f"NaN : une division par zéro ? une moyenne sur rien ?)"
                           if _non_fini(raw) else
                           f"le hook a rendu {raw!r} — un nombre est attendu "
                           f"(None = requête vide ? périmètre absent ?)")
        return item
    # Écart relatif signé, en % — la grandeur qu'un DAF lit. Quand la
    # référence vaut 0, le relatif n'a pas de sens : on compare l'écart
    # ABSOLU à la tolérance, qui devient une valeur.
    if expected == 0:
        delta_pct = None
        drift = abs(actual) > tol
        ecart = f"attendu 0, obtenu {_fmt(actual)} (écart absolu, tolérance {_fmt(tol)})"
    else:
        delta_pct = round((actual - expected) / abs(expected) * 100.0, 4)
        drift = abs(actual - expected) / abs(expected) > tol
        ecart = (f"attendu {_fmt(expected)}, obtenu {_fmt(actual)} "
                 f"({delta_pct:+.2f} %, tolérance {tol * 100:.2f} %)")
        if not math.isfinite(delta_pct):
            # Deux valeurs finies, un écart hors d'échelle (l'infini) : la
            # dérive se dit, l'écart ne s'écrit pas — aucune base ne le prend.
            delta_pct = None
    item["delta_pct"] = delta_pct
    if drift:
        item["status"] = "drift"
        item["message"] = (f"dérive : {ecart} ; chercher l'erreur d'abord dans la requête : un "
                           f"périmètre oublié, un mois partiel, des comptes de test ; si "
                           f"l'activité a vraiment changé, mesurer à nouveau, changer la date et "
                           f"noter la décision")
    else:
        item["status"] = "ok"
        item["message"] = ecart
    return item


def replay(root=".", conn_factory=None, compute=None, meta_db=None, dialect="mysql",
           log=None):
    """Rejoue la calibration et rend :

        {"ran_at", "core_version", "total", "ok", "drift", "error",
         "status": "ok|drift|error", "items": [...], "message"}

    `status` : `drift` dès qu'un KPI dérive ; sinon `error` dès qu'un KPI
    n'a pas pu être vérifié (config absente, hook injoignable, calcul en
    échec, une valeur qui n'est pas un nombre fini) OU qu'aucun KPI n'a été
    rejoué (`kpis: []`) ; sinon `ok`. Un KPI non calculé n'est PAS vérifié —
    la synchro le lit comme « appliquer, non vérifié », pas comme un feu
    vert.

    Avec `conn_factory` : une ligne par KPI dans `calibration_log`, que la
    base prend toutes (`_write_log`). Ne lève jamais.
    """
    log = log or (lambda *_: None)
    now = datetime.now()
    result = {"ran_at": now.strftime("%Y-%m-%d %H:%M:%S"),
              "core_version": _core_version(root),
              "total": 0, "ok": 0, "drift": 0, "error": 0,
              "status": "ok", "items": [], "message": ""}
    notes = []

    try:
        cfg = load(root)
    except FileNotFoundError:
        cfg = None
        notes.append(f"{CONFIG_FILE} absent à la racine : rien à rejouer, "
                     f"calibration non vérifiée")
    except Exception as e:  # noqa: BLE001
        cfg = None
        notes.append(f"{CONFIG_FILE} illisible ({type(e).__name__}: {e})")

    if cfg is not None:
        try:
            fn = resolve_compute(compute if compute is not None else cfg.get("compute"), root)
        except Exception as e:  # noqa: BLE001 — hook injoignable : chaque KPI le dit
            fn = None
            notes.append(f"hook de calcul injoignable ({type(e).__name__}: {e})")
        for kpi in cfg["kpis"]:
            if fn is None:
                item = {"key": str(kpi.get("key") or "?"),
                        "expected": _as_number(kpi.get("expected")), "actual": None,
                        "delta_pct": None, "status": "error", "message": notes[-1]}
            else:
                item = _replay_one(kpi, fn, cfg.get("tolerance_default"))
            result["items"].append(item)
            log(f"  calibration : {item['key']} → {item['status']} — {item['message']}")

    for item in result["items"]:
        result[item["status"]] += 1
    result["total"] = len(result["items"])
    if cfg is not None and not result["items"]:
        notes.append("aucun KPI à rejouer : calibration non vérifiée")
    if result["drift"]:
        result["status"] = "drift"
    elif result["error"] or cfg is None or not result["items"]:
        result["status"] = "error"

    if conn_factory is not None:
        try:
            _write_log(conn_factory, result, meta_db, dialect)
        except Exception as e:  # noqa: BLE001 — la base méta injoignable n'invalide pas le verdict
            notes.append(f"calibration_log non écrit ({type(e).__name__}: {e})")
            log(f"  calibration : journal non écrit ({type(e).__name__})")

    result["message"] = " ; ".join(notes)
    return result


def _write_log(conn_factory, result, meta_db, dialect):
    """Les lignes d'un rejeu, en UNE transaction — toutes, ou aucune : un
    rejeu coupé en route (le processus tué, la base qui tombe au milieu)
    n'est pas « le dernier » (`dernier_rejeu`), il n'a jamais eu lieu. UNE
    instruction (un INSERT de plusieurs lignes) : elle réussit ou échoue
    entière, quel que soit le mode de la connexion (autocommit compris)
    et sans dépendre de ce que son pilote sait d'une
    transaction. Aucune de ses lignes ne se refuse donc : des nombres finis
    (`_as_number`), la clé tronquée à sa colonne (`CLE_MAX`), la version
    normalisée (`_core_version`), le message borné. Puis la rétention
    (`LOG_RETENTION_DAYS`)."""
    ensure_schema(conn_factory, meta_db, dialect)
    t, ph = _table(meta_db, dialect), _ph(dialect)
    if result["items"]:
        ligne = "(%s)" % ",".join([ph] * 8)
        valeurs = []
        for item in result["items"]:
            valeurs.extend((result["ran_at"], item["key"][:CLE_MAX], item["expected"],
                            item["actual"], item["delta_pct"], item["status"],
                            (item["message"] or "")[:2000] or None, result["core_version"]))
        _exec(conn_factory, f"""
            INSERT INTO {t}
              (ran_at, kpi_key, expected, actual, delta_pct, status, message, core_version)
            VALUES {", ".join([ligne] * len(result["items"]))}
            """, tuple(valeurs))
    cutoff = (datetime.now() - timedelta(days=LOG_RETENTION_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    _exec(conn_factory, f"DELETE FROM {t} WHERE ran_at < {ph}", (cutoff,))


# ── lecture (web : /api/meta, clé `calibration` ; télémétrie ; cycle) ───────

def status(conn_factory, meta_db=None, dialect="mysql"):
    """Le dernier rejeu résumé : `{"last_replay", "total", "ok", "drift",
    "error", "level": "ok|alert"}`. Table absente ou base injoignable →
    l'état « jamais rejoué », jamais une exception. `alert` dès qu'un KPI
    dérive OU n'a pas pu être calculé : une calibration qu'on ne sait plus
    rejouer n'est plus un test de santé."""
    st = {"last_replay": None, "total": 0, "ok": 0, "drift": 0, "error": 0,
          "level": "ok"}
    t, ph = _table(meta_db, dialect), _ph(dialect)
    try:
        row = _exec(conn_factory, f"SELECT MAX(ran_at) AS last FROM {t}", fetch="one")
        last = (row or {}).get("last")
        if not last:
            return st
        rows = _exec(conn_factory,
                     f"SELECT status, COUNT(*) AS n FROM {t} WHERE ran_at = {ph} "
                     f"GROUP BY status", (last,), fetch="all")
    except Exception:  # noqa: BLE001
        return st
    st["last_replay"] = _dt_str(last)
    for r in rows:
        s, n = r.get("status"), int(r.get("n") or 0)
        if s in ("ok", "drift", "error"):
            st[s] += n
        st["total"] += n
    if st["drift"] or st["error"]:
        st["level"] = "alert"
    return st


def _dt_str(v):
    return v.strftime("%Y-%m-%d %H:%M") if isinstance(v, datetime) else \
        (str(v)[:16] if v else None)


def _du_core_installe(root, dialect):
    """La condition SQL d'une ligne du core INSTALLÉ (sa version, lue dans le
    marqueur de `root` par `_core_version` — normalisée comme à l'écriture)
    → `(sql, params)`. Une ligne sans version (`core_version` NULL : un
    rejeu hors d'une instance, un journal d'avant, un marqueur sans version
    lisible) compte pour toute version ; une version inconnue ne reconnaît
    qu'elles."""
    version = _core_version(root if root is not None else db_core.racine())
    if version is None:
        return "core_version IS NULL", ()
    return f"(core_version = {_ph(dialect)} OR core_version IS NULL)", (version,)


def _date(v):
    """Un `ran_at` lu → « AAAA-MM-JJ HH:MM:SS »."""
    return v.strftime("%Y-%m-%d %H:%M:%S") if isinstance(v, datetime) else str(v)[:19]


def dernier_rejeu(conn_factory, meta_db=None, dialect="mysql", root=None):
    """Le DERNIER rejeu du core INSTALLÉ, clé par clé : `(ran_at, {kpi_key:
    statut})`, en UNE lecture ; `ran_at` en « AAAA-MM-JJ HH:MM:SS ». Le
    dernier, c'est la ligne au plus grand `id` — l'ordre où le journal a
    été écrit, pas une horloge qui aurait daté un rejeu dans le futur —,
    puis toutes les lignes de son `ran_at` ; parmi les lignes du core que
    `root` fait tourner (son marqueur ; une ligne sans version compte pour
    toute version) : la synchro qui rejoue sous le code CANDIDAT, voit une
    dérive et revient en arrière laisse ses lignes au journal — le rapport
    les lit —, mais elles ne disent rien du code qui tourne. Une clé rejouée
    deux fois dans ce rejeu (deux entrées de même `key`) ne vaut `ok` que si
    chacune l'est. None : jamais rejoué par ce core — journal vide, ou
    absent (cette lecture ne le crée pas). Les autres pannes LÈVENT : qui
    s'en sert pour AFFIRMER qu'un chiffre est confirmé (un tableau officiel
    : `tableaux_core.verifier`) ferme dessus — on ne sait pas, on n'affirme
    pas.

    L'hypothèse, dite et non corrigée : un rejeu, ce sont les lignes d'un
    même `ran_at`, À LA SECONDE (`replay` date ses lignes ainsi). Deux
    rejeux lancés dans la même seconde se liraient comme un seul — leurs
    lignes mêlées, une clé des deux ne valant `ok` que si chacune l'est."""
    t = _table(meta_db, dialect)
    cond, params = _du_core_installe(root, dialect)
    try:
        rows = _exec(conn_factory, f"SELECT kpi_key, status, ran_at FROM {t} "
                                   f"WHERE {cond} AND ran_at = (SELECT ran_at FROM {t} "
                                   f"WHERE {cond} ORDER BY id DESC LIMIT 1)",
                     params + params, fetch="all")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return None
        raise
    statuts, quand = {}, None
    for r in rows or ():
        cle, statut = r.get("kpi_key"), r.get("status")
        if not isinstance(cle, str):
            continue
        quand = quand or r.get("ran_at")
        # Une seule ligne qui n'est pas `ok` suffit : la clé ne l'est pas.
        if statuts.get(cle, "ok") == "ok":
            statuts[cle] = statut if statut in ("ok", "drift", "error") else "error"
    if not statuts:
        return None
    return _date(quand), statuts


def _instant(v):
    """Un `ran_at` (datetime, ou « AAAA-MM-JJ HH:MM:SS ») → datetime naïf,
    ou None s'il ne se lit pas."""
    if isinstance(v, datetime):
        return v.replace(tzinfo=None) if v.tzinfo is None else \
            v.astimezone().replace(tzinfo=None)
    try:
        return datetime.strptime(str(v)[:19], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return None


def peremption(ran_at, jours=REJEU_VALABLE_JOURS, now=None):
    """Le rejeu daté `ran_at` confirme-t-il encore ? → None s'il a au plus
    `jours` jours — `jours` pile compte encore — et au plus un jour
    d'avance (`REJEU_AVANCE_TOLEREE`) ; `"vieux"` au-delà : la nuit ne
    rejoue plus, une photo qui jaunit ne confirme plus rien ; `"futur"`
    daté de plus d'un jour dans le futur : une horloge fausse ne confirme
    rien. `now` : l'heure locale — celle où `replay` date ses lignes ; un
    instant avec fuseau s'y ramène. Une date illisible : `"vieux"` (on ne
    sait pas : il ne confirme rien)."""
    quand = _instant(ran_at)
    maintenant = _instant(now if now is not None else datetime.now())
    if quand is None or maintenant is None:
        return "vieux"
    if quand - maintenant > REJEU_AVANCE_TOLEREE:
        return "futur"
    if maintenant - quand > timedelta(days=_jours_valables(jours)):
        return "vieux"
    return None


def rejeux_du_jour(conn_factory, root=None, meta_db=None, dialect="mysql", jour=None):
    """Les rejeux d'AUJOURD'HUI (`jour`, une date — défaut : aujourd'hui, en
    heure locale, celle où `replay` date ses lignes) du core INSTALLÉ (la
    règle de `dernier_rejeu`) → `(n, en_erreur)` : combien il y en a eu —
    un rejeu, ce sont les lignes d'un même `ran_at` — et si le dernier (le
    plus grand `id`) porte une ligne `error` (un KPI que le rejeu n'a pas
    pu calculer). Ce que `core.cycle` lit pour savoir si le rejeu du jour
    est fait, ou s'il se reprend. Table absente : (0, False) — rien n'a été
    rejoué, cette lecture ne la crée pas. Les autres pannes lèvent.

    L'hypothèse de `dernier_rejeu`, dite et non corrigée : un rejeu, ce sont
    les lignes d'un même `ran_at`, À LA SECONDE — deux rejeux lancés dans la
    même seconde se liraient comme un seul, et se compteraient pour un."""
    jour = jour or datetime.now().date()
    debut = datetime(jour.year, jour.month, jour.day)
    t, ph = _table(meta_db, dialect), _ph(dialect)
    cond, params = _du_core_installe(root, dialect)
    try:
        rows = _exec(conn_factory, f"SELECT id, ran_at, status FROM {t} WHERE {cond} "
                                   f"AND ran_at >= {ph} AND ran_at < {ph}",
                     params + (_date(debut), _date(debut + timedelta(days=1))), fetch="all")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return 0, False
        raise
    rejeux, dernier = {}, (None, None)
    for r in rows or ():
        quand, ident = _date(r.get("ran_at")), r.get("id")
        rejeux.setdefault(quand, []).append(r.get("status"))
        if isinstance(ident, int) and (dernier[0] is None or ident > dernier[0]):
            dernier = (ident, quand)
    if not rejeux:
        return 0, False
    statuts = rejeux.get(dernier[1]) or ()
    return len(rejeux), any(s not in ("ok", "drift") for s in statuts)


# ── CLI ─────────────────────────────────────────────────────────────────────

def _render(result):
    lines = []
    for it in result["items"]:
        tag = {"ok": "ok   ", "drift": "DRIFT", "error": "ERR  "}[it["status"]]
        lines.append(f"  {tag}  {it['key']}: {it['message']}")
    lines.append(f"calibration : {result['total']} KPI — {result['ok']} ok, "
                 f"{result['drift']} en dérive, {result['error']} en erreur "
                 f"→ {result['status']}")
    if result.get("message"):
        lines.append(f"note : {result['message']}")
    return "\n".join(lines)


def _licence_core():
    """Le juge de la licence, chargé à l'appel de la CLI seulement : le cycle
    et le cockpit lisent ce moteur sans lui (le cycle juge avant d'appeler
    `replay`). Absent : une erreur interne (2), jamais un feu vert."""
    from . import licence_core
    return licence_core


def main(argv=None):
    """La fabrique de connexion et la base méta viennent de `.doctrine.json` ;
    sans fabrique, le verdict est rendu mais rien n'est journalisé.

    La synchro lit le 1 comme « revenir en arrière » et le 2 comme
    « appliquer, non vérifié » — jamais une trace. Le refus de licence est
    un 2, JAMAIS un 1 : lu comme une dérive, il défairait chaque descente
    d'une instance suspendue.
    """
    p = cli_core.Analyseur(prog="core.calibration_core", description=USAGE,
                           epilog=EPILOG,
                           formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd")
    r = sub.add_parser("replay", help="rejouer la calibration à date figée")
    r.add_argument("--root", default=None)
    r.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    if args.cmd != "replay":
        p.print_help()
        return 0
    try:
        root = Path(args.root or db_core.racine()).resolve()
        with db_core.dans_la_racine(root):
            conn_factory = db_core.conn_factory(root)
            dialect = db_core.dialecte(conn_factory) if conn_factory else "mysql"
            refus = _licence_core().exiger(root, conn_factory, None,
                                           dialect if conn_factory else None)
            if refus:
                print(f"calibration : {REFUS_LICENCE} — {refus}", file=sys.stderr)
                return 2
            result = replay(root, conn_factory=conn_factory, dialect=dialect)
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json
              else _render(result))
        return {"ok": 0, "drift": 1}.get(result["status"], 2)
    except Exception as e:  # noqa: BLE001 — erreur interne = non vérifié, jamais une trace
        print(f"calibration : erreur interne — {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
