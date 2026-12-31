"""Le cache des KPI — le châssis (MANAGED par doctrine-core).

Le moteur de cache commun à toutes les instances (docs/method/methode.md,
§ 6). Il dit l'échec d'ÉCRITURE (un cache non écrit qui passe pour un succès
est un mensonge) et sait continuer sans base (repli mémoire par processus,
pour le poste sans badge).

L'instance ne garde qu'un BRANCHEMENT : sa fabrique de connexion.

    from core import cache_core
    cache_core.configurer(lambda: dwh_conn("ma_base_meta"))

L'adresse de la table se COMPOSE (docs/method/methode.md, § 7) : `kpi_cache`
dans la base des métadonnées, préfixée s'il y a lieu.

LE CODE D'UNE VALEUR. Une valeur rangée porte le CODE qui l'a
calculée (`code_de`) : la version du core installé et l'empreinte du
fichier du module KPI. Un module modifié — sur le poste pendant la
construction d'un tableau, ou au déploiement d'une nouvelle version — rend
ses valeurs PÉRIMÉES (`perime`) : le socle les recalcule à la lecture au
lieu de servir, jusqu'au prochain cycle, le chiffre d'un calcul qui
n'existe plus. Le code voyage DANS la charge (`_code`, retiré à la
lecture) : aucune colonne de plus, aucune table à migrer — une ligne
sans code est périmée et se recalcule une fois. Un KPI en SQL n'en porte
pas : sa définition a déjà son empreinte et ses propres règles de
fraîcheur (`kpi_sql_core.valeur_servable`).

Le code est celui que ce PROCESSUS a chargé, pas celui du disque : un
serveur lancé avant une retouche calcule avec l'ancienne fonction, et
rangerait sous le code de la nouvelle un chiffre qui n'est pas le sien —
que la production, partageant la base méta, servirait ensuite comme à
jour. Le fichier ne vaut donc que s'il n'a pas changé depuis que ce
processus l'a chargé (`registry_core.charger` pose l'instant sur le module,
`CHARGE_NS` ; à défaut, l'import de ce module-ci, `_DEBUT_NS`) ; sinon le
code est INCONNU (None) : la valeur se range sans code — périmée pour tout
autre processus —, et ce processus ne marque ni ne recalcule rien par le
code. De même pour la version du core : un marqueur réécrit après le
démarrage (une synchro pendant que le serveur tourne) ne décrit pas le
core chargé.
"""
import hashlib
import inspect
import json
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from core.db_core import creer_table, meta_table, racine
from core import kpi_store_core, secret

_local = threading.local()
_fabrique = None
_repli = {}            # cache mémoire par processus, si la base est injoignable
_repli_dit = False
# Le champ de la charge qui porte le code, et celui qui enveloppe une charge
# qui n'est pas un objet (une liste, un nombre) : les deux se retirent à la
# lecture, la charge sort telle qu'elle est entrée.
CHAMP_CODE = "_code"
CHAMP_VALEUR = "_valeur"
MARQUEUR = ".doctrine-core.json"
# Les lectures de fichiers que `code_de` garde, par (chemin, date, taille) :
# la page du cockpit lit chaque carte, et un `stat` suffit à dire « rien
# n'a bougé ».
_empreintes = {}
# L'instant où ce processus a chargé le core : le serveur, le worker et le MCP
# importent ce module (par `server_core`) AVANT de charger les modules KPI.
# Un fichier plus récent n'est pas celui que ce processus exécute.
_DEBUT_NS = time.time_ns()
# L'attribut que `registry_core.charger` pose sur un module KPI qu'il importe :
# l'instant de ce chargement (le même nom des deux côtés — un test le tient).
CHARGE_NS = "__doctrine_charge_ns__"

DDL = """CREATE TABLE IF NOT EXISTS {t} (
  `kpi_key`     VARCHAR(64) NOT NULL,
  `computed_at` DATETIME    NOT NULL,
  `duration_ms` INT         NOT NULL DEFAULT 0,
  `payload`     MEDIUMTEXT  NULL,
  `error`       TEXT        NULL,
  PRIMARY KEY (`kpi_key`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""


def configurer(fabrique):
    """Le branchement de l'instance : une fonction → connexion pymysql
    (DictCursor, autocommit) sur la base qui porte `kpi_cache`."""
    global _fabrique
    _fabrique = fabrique


def _dire_repli(e):
    global _repli_dit
    if not _repli_dit:
        _repli_dit = True
        print("[cache] base injoignable (%s) : les valeurs restent en MÉMOIRE, dans ce processus "
              "seulement ; elles seront perdues au redémarrage." % pour_le_journal(e),
              file=sys.stderr, flush=True)


def _conn():
    """Connexion par thread (pymysql n'est pas thread-safe),
    re-pingée à chaque emprunt, schéma assuré à la première
    (`db_core.creer_table` : une lecture, et une création seulement si la
    table manque). Le serveur web change souvent de fil : tout ce qui se
    joue ici se rejoue à chaque visite."""
    if _fabrique is None:
        raise RuntimeError("cache_core non configuré : appelle "
                           "cache_core.configurer(fabrique) au démarrage "
                           "de l'instance (bi/cache.py).")
    c = getattr(_local, "conn", None)
    if c is not None:
        try:
            c.ping(reconnect=True)
            return c
        except Exception:  # noqa: BLE001
            pass
    c = _fabrique()
    creer_table(lambda: c, DDL.format(t=meta_table("kpi_cache")))
    _local.conn = c
    return c


# ── Le code d'une valeur ────────────────────────────────────────────────

def _lu(chemin, lire):
    """`lire(octets)` du fichier `chemin`, gardé tant que sa date et sa
    taille ne bougent pas ; None s'il ne se lit pas."""
    try:
        st = chemin.stat()
    except OSError:
        return None
    cle = (str(chemin), st.st_mtime_ns, st.st_size)
    vu = _empreintes.get(str(chemin))
    if vu is not None and vu[0] == cle:
        return vu[1]
    try:
        valeur = lire(chemin.read_bytes())
    except Exception:  # noqa: BLE001 — illisible : comme absent
        return None
    _empreintes[str(chemin)] = (cle, valeur)
    return valeur


def _change_depuis(chemin, charge_ns):
    """Vrai si le fichier `chemin` a été modifié APRÈS `charge_ns` — ce que
    ce processus exécute n'est plus ce que le fichier dit."""
    try:
        return chemin.stat().st_mtime_ns > charge_ns
    except OSError:
        return False


# La version du core que ce processus a lue dans chaque marqueur tant que
# celui-ci n'avait pas bougé depuis son démarrage : celle qu'il exécute.
_VERSIONS_AU_DEMARRAGE = {}


def version_core(root=None):
    """La version du core installé (`core_version` du marqueur de la racine),
    "" — le dépôt du core, une racine sans marqueur —, ou None quand ce
    processus n'exécute plus la version que dit le marqueur (une synchro
    pendant que le serveur tourne : il exécute encore l'ancien core).

    Le marqueur réécrit depuis le démarrage ne suffit pas à le dire : la
    synchro le réécrit aussi pour la licence ou la dernière version connue,
    sans changer `core_version` — une fausse invalidation rangerait chaque
    carte du poste sans code. On compare donc la version qu'il dit à celle
    que ce processus y a lue avant qu'il bouge ; jamais lue avant : None,
    prudemment."""
    try:
        chemin = Path(root if root is not None else racine()) / MARQUEUR
    except Exception:  # noqa: BLE001 — répertoire courant disparu
        return ""

    def lire(octets):
        v = json.loads(octets.decode("utf-8")).get("core_version")
        return v.strip() if isinstance(v, str) else ""
    v = _lu(chemin, lire) or ""
    if _change_depuis(chemin, _DEBUT_NS):
        return v if _VERSIONS_AU_DEMARRAGE.get(str(chemin)) == v else None
    _VERSIONS_AU_DEMARRAGE.setdefault(str(chemin), v)
    return v


def empreinte_module(fonction):
    """Douze caractères qui changent quand le FICHIER du module de
    `fonction` change — le module entier, pas la seule fonction : une aide
    du même module (une requête partagée, une constante) change le calcul
    aussi. Un décorateur qui enveloppe le calcul (`functools.wraps`) est
    traversé. None quand le fichier a changé depuis que ce processus a
    chargé le module (`CHARGE_NS`, sinon `_DEBUT_NS`) : la fonction en
    mémoire n'est plus celle du fichier, et son code ne se connaît pas.
    Sans fichier lisible (un module compilé, une fonction née dans
    l'interpréteur) : l'empreinte du code de la fonction
    (`kpi_store_core.empreinte`), qui retombe elle-même sur son nom."""
    try:
        f = inspect.unwrap(fonction)
    except Exception:  # noqa: BLE001 — une chaîne de `__wrapped__` qui boucle
        f = fonction
    try:
        fichier = inspect.getsourcefile(f) or inspect.getfile(f)
    except TypeError:
        fichier = None
    if fichier:
        # Les globales d'une fonction SONT l'espace de son module : l'instant
        # de chargement s'y lit sans passer par `sys.modules`.
        charge = (getattr(f, "__globals__", None) or {}).get(CHARGE_NS)
        if _change_depuis(Path(fichier), charge if isinstance(charge, int) else _DEBUT_NS):
            return None
        lu = _lu(Path(fichier), lambda o: hashlib.sha256(o).hexdigest()[:12])
        if lu:
            return lu
    return kpi_store_core.empreinte(f)


def code_de(kpi, root=None):
    """Le code d'une valeur du KPI `kpi` : douze caractères sur la version du
    core et l'empreinte du module de son calcul — None pour un KPI en SQL
    (`kpi["sql"]`), sans calcul, ou quand le code chargé dans ce processus
    ne se connaît plus (`empreinte_module`, `version_core` : un fichier
    réécrit depuis le chargement)."""
    if kpi.get("sql") or not callable(kpi.get("compute")):
        return None
    version, empreinte = version_core(root), empreinte_module(kpi["compute"])
    if version is None or empreinte is None:
        return None
    brut = "%s|%s" % (version, empreinte)
    return hashlib.sha256(brut.encode("utf-8")).hexdigest()[:12]


def perime(entree, kpi, root=None):
    """Vrai si la valeur rangée `entree` (`get`) n'a pas été calculée par le
    code courant du KPI — une ligne sans code l'est aussi,
    comme une valeur rangée par un processus dont le code ne se connaissait
    pas. Faux sans entrée, pour un KPI sans code (en SQL, ou dont le code
    chargé ici ne se connaît pas : rien ne se compare), et pour une entrée
    qui ne porte pas la clé `code` du tout : un cache qui n'est pas celui-ci
    (une doublure de test, un cache d'instance) n'a pas de code à comparer."""
    if not entree or "code" not in entree:
        return False
    attendu = code_de(kpi, root)
    return attendu is not None and entree.get("code") != attendu


def _avec_code(payload, code):
    """La charge telle qu'elle se range : un objet marqué de son code ; ce qui
    n'est pas un objet (rien — une erreur —, une liste, un nombre) enveloppé
    sous `CHAMP_VALEUR`. Sans code, telle quelle."""
    if code is None:
        return payload
    if isinstance(payload, dict):
        return dict(payload, **{CHAMP_CODE: code})
    return {CHAMP_CODE: code, CHAMP_VALEUR: payload}


def _sans_code(data):
    """(charge, code) d'une charge relue — l'inverse de `_avec_code`."""
    if not isinstance(data, dict) or CHAMP_CODE not in data:
        return data, None
    data = dict(data)
    code = data.pop(CHAMP_CODE)
    if set(data) == {CHAMP_VALEUR}:
        return data[CHAMP_VALEUR], code
    return data, code


# ── Le cache ────────────────────────────────────────────────────────────

def get(key):
    try:
        with _conn().cursor() as cur:
            cur.execute("SELECT `computed_at`,`duration_ms`,`payload`,`error` "
                        "FROM %s WHERE `kpi_key`=%%s" % meta_table("kpi_cache"),
                        (key,))
            row = cur.fetchone()
    except Exception as e:  # noqa: BLE001
        _dire_repli(e)
        row = _repli.get(key)
    if not row:
        return None
    data, code = _sans_code(json.loads(row["payload"]) if row["payload"] else None)
    return {
        "computed_at": str(row["computed_at"])[:19],
        "duration_ms": row["duration_ms"],
        "data": data,
        "error": row["error"],
        # Le code qui a calculé la valeur (`code_de`), None pour une ligne
        # sans code ou pour un KPI en SQL — `perime` le compare au code
        # courant.
        "code": code,
    }


def put(key, payload=None, duration_ms=0, error=None, code=None):
    payload = _avec_code(payload, code)
    ligne = {"computed_at": datetime.now(), "duration_ms": int(duration_ms),
             "payload": json.dumps(payload, default=str, ensure_ascii=False)
             if payload is not None else None,
             "error": error}
    try:
        with _conn().cursor() as cur:
            # VALUES() : la syntaxe d'upsert commune à MySQL et à MariaDB (qui
            # refuse les alias de MySQL 8).
            cur.execute(
                "INSERT INTO %s (`kpi_key`,`computed_at`,`duration_ms`,"
                "`payload`,`error`) VALUES (%%s,%%s,%%s,%%s,%%s) "
                "ON DUPLICATE KEY UPDATE `computed_at`=VALUES(`computed_at`),"
                "`duration_ms`=VALUES(`duration_ms`),`payload`=VALUES(`payload`),"
                "`error`=VALUES(`error`)" % meta_table("kpi_cache"),
                (key, ligne["computed_at"], ligne["duration_ms"],
                 ligne["payload"], ligne["error"]))
    except Exception as e:  # noqa: BLE001
        _dire_repli(e)
        _repli[key] = ligne
        raise


def keys():
    try:
        with _conn().cursor() as cur:
            cur.execute("SELECT `kpi_key` FROM %s" % meta_table("kpi_cache"))
            return [r["kpi_key"] for r in cur.fetchall()]
    except Exception as e:  # noqa: BLE001
        _dire_repli(e)
        return list(_repli)


def bonne_valeur(entree):
    """Vrai si l'entrée rangée (`get`) est une VALEUR — une charge, sans
    erreur —, celle qu'un recalcul en échec ne doit pas effacer."""
    return isinstance(entree, dict) and entree.get("data") is not None and not entree.get("error")


def _devance(key, garder):
    """Vrai si la ligne rangée sous `key` n'est plus l'entrée `garder` que le
    recalcul a lue avant de calculer — un autre processus a rangé depuis.
    Sans `garder` (le cycle du worker, un premier calcul) : jamais."""
    if not isinstance(garder, dict):
        return False
    actuelle = get(key)
    return actuelle is not None and actuelle.get("computed_at") != garder.get("computed_at")


# Ce qu'une carte dit d'un module qui a levé : le type de l'erreur, et où lire son message.
SANS_MESSAGE = "%s. Le message est dans le journal du serveur."
JOURNAL_MAX = 500


def pour_le_journal(e):
    """« Type: message » d'une erreur (un module, une lecture), pour le journal
    du serveur : secrets masqués, sur une ligne, `JOURNAL_MAX` signes de
    message au plus. Le message ne va nulle part ailleurs : il peut nommer un
    serveur, un utilisateur SQL ou une clé, et une carte se montre à tout son
    profil."""
    try:
        valeurs = secret.valeurs_secretes(racine())
    except Exception:  # noqa: BLE001 — sans racine, les secrets de l'environnement
        valeurs = secret.valeurs_secretes()
    message = secret.caviarder(str(e), valeurs)
    return "%s: %s" % (type(e).__name__, " ".join(message.split())[:JOURNAL_MAX])


def _au_journal(quoi, e):
    try:
        print("[cache] %s — %s" % (quoi, pour_le_journal(e)), file=sys.stderr, flush=True)
    except Exception:  # noqa: BLE001 — le journal n'arrête pas un calcul
        pass


def compute_and_store(kpi, ctx, garder=None):
    """Exécute kpi['compute'](ctx), stocke le résultat (ou l'erreur — un
    calcul en erreur se DIT, il ne se masque pas).

    `garder` (l'entrée rangée avant ce calcul, `get`) : le recalcul d'une
    valeur périmée que déclenche une LECTURE. S'il lève alors que `garder`
    est une bonne valeur (`bonne_valeur`), l'erreur ne l'écrase pas — la
    valeur d'avant reste servie, l'échec se rend (ok=False, `garde`
    True) ; le cycle du worker, lui, range l'erreur comme toujours. Et il
    ne range RIEN si, à l'instant d'écrire, la ligne n'est plus `garder`
    (`devance` : un autre processus — le worker — a rangé une valeur
    pendant ce calcul) : un recalcul de fond commencé avant ne remplace
    jamais un calcul rangé après lui, peut-être sur un arrêté plus récent.

    DEUX échecs distincts, jamais confondus : le CALCUL lève → colonne
    `error` du cache, ok=False ; l'ÉCRITURE échoue → ok=False et
    cache_ecrit=False — le cas qui, sans cela, passerait pour un succès. Des
    deux, on rend le type de l'erreur ; son message va au journal du serveur
    (`pour_le_journal`). Une erreur `dite` (celle d'un KPI en SQL) fait
    exception : son message est écrit pour être lu. L'historique note ensuite
    le changement s'il y en a un (jamais bloquant, échec dit une fois :
    kpi_store_core).

    La valeur rangée porte le code qui l'a calculée (`code_de`), l'erreur
    aussi : un calcul en erreur que le code corrige se recalcule.
    """
    try:
        code = code_de(kpi)
    except Exception:  # noqa: BLE001 — le code ne se calcule pas : la valeur sans lui
        code = None
    t0 = time.time()
    try:
        data = kpi["compute"](ctx)
    except Exception as e:  # noqa: BLE001
        duree = int((time.time() - t0) * 1000)
        classe = type(e).__name__
        if getattr(e, "dite", False):
            dit, rangee = str(e), "%s: %s" % (classe, e)
        else:
            _au_journal("calcul de %s en échec" % kpi["key"], e)
            dit, rangee = classe, SANS_MESSAGE % classe
        res = {"key": kpi["key"], "ok": False, "error": dit}
        if bonne_valeur(garder):
            res.update(cache_ecrit=False, garde=True)
            return res
        if _devance(kpi["key"], garder):
            res.update(cache_ecrit=False, devance=True)
            return res
        try:
            put(kpi["key"], error=rangee, duration_ms=duree, code=code)
            res["cache_ecrit"] = True
        except Exception:  # noqa: BLE001
            res["cache_ecrit"] = False
        return res
    if _devance(kpi["key"], garder):
        return {"key": kpi["key"], "ok": True, "cache_ecrit": False, "devance": True}
    try:
        put(kpi["key"], payload=data,
            duration_ms=int((time.time() - t0) * 1000), code=code)
    except Exception as e:  # noqa: BLE001
        _au_journal("écriture de %s en échec, sa valeur n'est pas dans la base" % kpi["key"], e)
        return {"key": kpi["key"], "ok": False, "cache_ecrit": False,
                "error": "cache KPI NON écrit — %s" % type(e).__name__}
    kpi_store_core.apres_calcul(_conn, kpi, data)
    return {"key": kpi["key"], "ok": True, "cache_ecrit": True}
