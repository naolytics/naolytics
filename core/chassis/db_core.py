"""Les réglages et les adresses de l'entrepôt — le châssis (MANAGED par doctrine-core).

Six choses, et tout le châssis les prend ICI :

- les **réglages** de l'instance, lus dans `.doctrine.json` (`reglages`,
  `racine`) ;
- l'**adresse** d'une table de métadonnées (`meta_table`) : le châssis ne
  porte JAMAIS le nom d'une base en dur : il échouerait sans bruit là où la
  base porte un autre nom. La base
  vient de `meta_db` dans `.doctrine.json`, à défaut de `BI_META_DB` (le
  réglage d'avant, lu en repli), à défaut `etl_meta` ; le préfixe de
  `meta_prefix`, à défaut `BI_META_PREFIX`. `meta_db` n'est PAS une
  connexion : c'est le nom que le châssis met devant le nom de table, sur
  la connexion que l'instance lui donne ;
- la **fabrique de connexion** de l'instance (`conn_factory`), nommée
  `module:fonction` dans `.doctrine.json` — une seule, partagée par le
  socle, le rejeu, la télémétrie et le rapport : les moteurs appellent
  `conn_factory()` à chaque instruction et ne ferment rien, une fabrique
  qui ouvrirait une connexion par appel en fuirait une par requête ;
- l'**exécution** d'une instruction sur cette fabrique (`executer`, avec
  `ph`, `table_absente` et `doublon`) : les instructions des moteurs sur la
  base méta passent par elle, sauf celles du cache, qui tient la fabrique
  (`cache_core`), et du journal du MCP ;
- la **création** d'une table (`creer_table`) : elle lit la table, et ne la
  crée que si elle manque. TOUTES les tables méta du châssis se créent par
  elle, celles du cache et du MCP comprises : un test le tient ;
- l'**inventaire des tables de la base méta**, en deux listes :
  `TABLES_META_SENSIBLES` (et `tables_meta_sensibles`, les mêmes noms sous
  le préfixe de l'instance), qu'aucun profil de lecture ne lit — la console
  de la démonstration refuse de les lire, `base_core verifier` de les voir
  lues par un profil, `base_core utilisateur --lit-table` de les donner ;
  et `TABLES_META_NON_SENSIBLES`, les autres, chacune pour sa raison.
  Toute table méta du châssis et du squelette est dans l'une des deux :
  un test le tient.

Plus `parse_any_url` (une URL de badge → cfg) et `open_conn` (cfg →
connexion pymysql DictCursor, lecture seule, bornes d'exécution), que le
serveur MCP consomme. Stdlib uniquement à l'import : pymysql n'est chargé
que par `open_conn`.
"""
import importlib
import os
import re
import sys
from pathlib import Path

from .sync import config as _config

META_DB_DEFAUT = "etl_meta"
FICHIER = _config.FICHIER
_NOM_SQL = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_cache = {"cle": None, "valeur": None}


_RACINE_FORCEE = None


def racine(depart=None):
    """Le dossier de l'instance (celui qui porte `.doctrine.json`) — ou la
    racine forcée par `dans_la_racine`, quand une CLI lancée d'ailleurs a
    reçu `--root`."""
    if depart is None and _RACINE_FORCEE is not None:
        return _RACINE_FORCEE
    return _config.racine(depart)


class dans_la_racine:
    """`with db_core.dans_la_racine(root):` — le temps du bloc, tout ce qui
    résout la racine par défaut (réglages, base et préfixe des tables méta,
    fabrique) le fait depuis CETTE racine. C'est le sens de `--root` pour
    une CLI lancée d'ailleurs (`cd / && python3 -m core.cycle --root
    /srv/app`) : sans ce contexte, un moteur appelé sans `root` composait
    l'adresse de ses tables depuis le répertoire courant, ne les trouvait
    pas, et rendait un état faux au lieu d'une erreur."""

    def __init__(self, root):
        self.root = Path(root).resolve() if root is not None else None
        self._avant = None

    def __enter__(self):
        global _RACINE_FORCEE
        self._avant = _RACINE_FORCEE
        if self.root is not None:
            _RACINE_FORCEE = self.root
        return self.root

    def __exit__(self, *exc):
        global _RACINE_FORCEE
        _RACINE_FORCEE = self._avant
        return False


def reglages(root=None):
    """`.doctrine.json` + défauts, relu quand le fichier change (une écriture
    à chaud se voit sans redémarrage). Un fichier illisible lève
    ValueError : une virgule de trop ne désarme pas la garantie en silence."""
    root = Path(root) if root is not None else racine()
    f = root / _config.FICHIER
    try:
        cle = (str(f), f.stat().st_mtime_ns, f.stat().st_size)
    except OSError:
        cle = (str(f), None, None)
    if _cache["cle"] != cle:
        try:
            _cache["valeur"] = _config.charger(root)
        except _config.ConfigError as e:
            raise ValueError(str(e)) from None
        _cache["cle"] = cle
    return dict(_cache["valeur"])


def meta_db(root=None):
    """La base (ou le schéma) qui porte les métadonnées du châssis."""
    v = reglages(root).get("meta_db") or os.environ.get("BI_META_DB") or META_DB_DEFAUT
    return str(v).strip()


def meta_prefix(root=None):
    """Préfixe de nom de table, pour les instances à base unique."""
    v = reglages(root).get("meta_prefix")
    if not v:
        v = os.environ.get("BI_META_PREFIX") or ""
    return str(v).strip()


TABLES_META_SENSIBLES = (
    "comptes",
    "jetons",
    "acces_log",
    "comptes_liens",
    "mcp_log",
    "doctrine_propositions",
    "kpi_cache",
    "kpi_history",
    "kpi_note",
    "calibration_log",
    "doctrine_versions",
    "doctrine_mandats",
    "kpi_sql",
    "tableaux",
    "run_log",
    "sync_state",
    "comptes_identite",
    "mcp_reglages",
    "licence_cles",
    "comptes_ouverture",
    "comptes_technique",
    "doctrine_groupes",
    "doctrine_membres",
    "doctrine_demandes",
    "doctrine_controles",
    "doctrine_relectures",
    "comptes_bi",
    "champs",
    "tables_calculees",
    "tables_calculees_etat",
    "kpi_references",
    "kpi_references_etat",
    "demandes",
    "demandes_suivi",
    "demandes_numeros",
)
"""Les tables de la base méta qu'aucun profil de LECTURE ne lit — noms sans
préfixe, dans l'ordre où elles sont entrées dans la liste. Trente-cinq noms.

Trente-trois tables du châssis :

- `comptes` : les e-mails et les empreintes des mots de passe — nominatif,
  et une empreinte volée se casse hors ligne, sans limite d'essais ;
- `jetons` : les empreintes des jetons de session, des clés d'API et
  d'OAuth, et le compte qu'ouvre chacun ;
- `acces_log` : le journal des consultations — qui a lu quoi, et quand ;
- `comptes_liens` : les liens d'activation, qui posent le mot de passe
  d'un compte ;
- `mcp_log` : le journal des agents — qui (e-mail), quel outil, et le SQL
  exact qu'il a lu ;
- `doctrine_propositions` : les propositions d'avant la 0.65.0 et leurs
  auteurs — plus rien n'y écrit, `demandes_core` les a reprises ;
- `kpi_cache` : la valeur de CHAQUE carte, calculée sous le badge : la lire
  revient à lire toutes les cartes, hors de toute visibilité ;
- `kpi_history` : l'historique de ces valeurs — le même contournement,
  dans la durée ;
- `kpi_note` : les notes des cartes et leurs auteurs (l'e-mail, sous
  comptes) ;
- `calibration_log` : les valeurs attendues et relues de chaque KPI
  calibré — des chiffres officiels, hors visibilité ;
- `doctrine_versions` : la doctrine vivante, ses auteurs et ses mesures —
  bornée par ses SOURCES au cockpit et au MCP, jamais par un GRANT ;
- `doctrine_mandats` : qui a mandat sur quel domaine ;
- `kpi_sql` : les KPI écrits en SQL, leurs auteurs, leurs profils et leurs
  requêtes — servis au seul profil qui prouve les lire, jamais par un GRANT ;
- `tableaux` : les tableaux et « Mon espace », leurs propriétaires et leurs
  cartes — filtrées par la visibilité du lecteur, jamais par un GRANT ;
- `comptes_identite` (entrée après les deux de l'ETL) : le prénom et le nom
  de chaque compte — nominatif ;
- `mcp_reglages` (entrée après elle) : les réglages à chaud du serveur MCP
  — ouvert ou fermé, les outils retirés — et qui les a posés (l'e-mail) : la
  porte des agents, que seul un superadmin règle ;
- `licence_cles` (entrée après elle) : les clés de licence que le
  cockpit, la télémétrie ou la synchro ont posées (`licence_core`) — chacune
  est l'identifiant de l'instance auprès du control plane : un profil qui
  la lirait parlerait au control plane au nom de l'instance ;
- `comptes_ouverture` (entrée après elle) : les liens d'ouverture, dont le
  code crée le premier compte, un superadmin — la base n'en garde que
  l'empreinte, que personne d'autre que le châssis n'a à lire ;
- `comptes_technique` (entrée après elle) : quels comptes sont techniques
  (un compte d'essai, un compte de service), et quel compte l'a décidé —
  elle désigne des comptes, que seuls ceux qui les administrent lisent ;
- `doctrine_groupes`, `doctrine_membres` et `doctrine_demandes` (entrées
  ensemble, `circuit_core`) : les groupes de l'entreprise et qui les a
  créés, qui appartient à quel groupe, et les règles demandées — le texte
  d'une règle PERSONNELLE ou en attente, que seuls son auteur et qui en
  décide lisent, bornée par ses sources au cockpit et au MCP, jamais par un
  GRANT ;
- `doctrine_controles` et `doctrine_relectures` (entrées ensemble,
  `controles_core` et `relecture_core`) : le dernier rejeu de chaque règle
  mesurée — quelles versions portent une mesure, et si leur requête rend
  toujours ce qu'elle rendait —
  et les relectures des règles proposées — l'avis d'un agent et ses motifs,
  qui parlent d'une règle en attente, sous le compte de qui en décide. Ils
  se servent avec la règle ou la demande, à ceux qui la lisent, jamais par
  un GRANT ;
- `comptes_bi` et `champs` (entrées ensemble) : quels comptes font évoluer
  la BI, et qui l'a décidé ; et ce que chaque champ de l'entrepôt veut dire
  (`champs_core`) — des noms de tables et de champs que tous les profils ne
  lisent pas, et leurs auteurs : servis au profil qui lit la table, jamais
  par un GRANT ;
- `tables_calculees` et `tables_calculees_etat` (entrées ensemble,
  `tables_calculees_core`) : la requête de chaque table calculée, son
  auteur, son profil, et les profils à qui un superadmin l'a ouverte ; et sa
  dernière reconstruction, avec le nom de son verrou, qui ne se montre pas.
  Une requête nomme des tables que tous les profils ne lisent pas : elle se
  sert à qui peut la lancer, jamais par un GRANT ;
- `kpi_references` et `kpi_references_etat` (entrées ensemble,
  `references_core`) : le chiffre connu de chaque KPI en SQL validé, et ce
  que son dernier contrôle a rendu — des valeurs de l'entreprise, servies à
  qui lit le KPI, jamais par un GRANT ;
- `demandes`, `demandes_suivi` et `demandes_numeros` (entrées ensemble,
  `demandes_core`) : ce que chacun demande et ce qu'on lui répond, qui, et
  quand ; et le compteur de leurs numéros. Une demande se sert à son auteur
  et à ceux qui y répondent, jamais par un GRANT.

Aucun nom n'est plus réservé d'avance : la liste précède toujours la table
— un lot qui crée une table méta l'y range d'abord (tests/test_tables_meta.py).

Deux tables que l'ETL du squelette écrit dans la base méta (`etl/meta.py`)
et que le châssis lit (la fraîcheur, dans `run_log`) :

- `run_log` : un passage par table et par source, ses volumes, et l'erreur
  BRUTE de l'extraction — le message d'une source ou d'un pilote, qui peut
  citer une valeur des données (une clé en double) ou une URL et son jeton ;
- `sync_state` : la progression de chaque table, ses volumes, et la même
  erreur brute.

Une table y entre dès qu'elle porte une personne, un secret, des valeurs
qui contourneraient la visibilité par profil, ou un texte venu des
sources ; dans le doute, elle y entre."""

TABLES_META_NON_SENSIBLES = (
    "conformite_reports",
    "kpi_view",
    "instance_state",
    "sync_health",
    "cycle_log",
)
"""Les tables de la base méta qui ne sont PAS dans `TABLES_META_SENSIBLES`
— noms sans préfixe —, chacune pour sa raison :

- `conformite_reports` : le rapport de conformité du mois. Il est hors de
  la liste sensible parce qu'un profil le REÇOIT, table seule (`base_core
  utilisateur … --lit-table <base méta>.<préfixe>conformite_reports`) : le
  cockpit sert les rapports à qui prouve `meta:conformite_reports` ;
- `kpi_view` : les consultations par carte, par jour et par porte (web,
  agent, mcp) — des compteurs, sans identité ni valeur ;
- `instance_state` : la licence (état, échéance, révocation apprise) et les
  versions, telles que le control plane les a répondues — ni secret (la
  clé de licence vit dans `.doctrine-licence` et dans `licence_cles`,
  jamais ici), ni personne ;
- `sync_health` : le compteur d'échecs de la synchro, l'état de son alerte,
  et ce que le worker note de son dernier échec (`last_error`) — dans celui
  du squelette, le libellé des étapes et leur code de sortie ;
- `cycle_log` : les cycles du worker — des nombres d'étapes, et ce qu'il
  note de celles en échec (`detail`), comme dans `sync_health`.

Chacune se donne de même, table seule, au profil dont un KPI la déclare
(`meta:<table>`). Une table méta qui n'est dans aucune des deux listes est
un oubli : un test parcourt le châssis (`meta_table("…")`, les DDL) et le
squelette, et exige que chacune soit rangée."""


def tables_meta_sensibles(root=None):
    """Les noms des tables sensibles tels que le châssis les compose : sous
    le préfixe méta de l'instance (`meta_prefix`, vide dans la topologie à
    base méta dédiée), en minuscules, dans l'ordre de
    `TABLES_META_SENSIBLES`. ValueError si les réglages sont illisibles,
    comme `meta_prefix`."""
    prefixe = meta_prefix(root)
    return tuple((prefixe + nom).lower() for nom in TABLES_META_SENSIBLES)


def meta_table(nom, dialect="mysql", meta_db=None, meta_prefix=None, root=None):
    """L'adresse SQL complète et échappée d'une table de métadonnées.

    `meta_table("mcp_log")` → `` `etl_meta`.`mcp_log` `` par défaut, ou
    `` `acme_bi`.`meta_mcp_log` `` sous `meta_db: acme_bi`, `meta_prefix:
    meta_`. Sous sqlite (les tests, une base locale), pas de schéma : le
    préfixe seul s'applique, sans échappement. Les trois morceaux sont
    validés : un nom qui n'est pas un identifiant SQL simple est refusé,
    plutôt qu'interpolé — une adresse se compose, elle ne se concatène pas.
    `meta_db`/`meta_prefix` explicites priment (les moteurs les reçoivent en
    paramètre quand un appelant veut viser une autre base).
    """
    base = (meta_db or globals()["meta_db"](root)).strip()
    prefixe = (meta_prefix if meta_prefix is not None else globals()["meta_prefix"](root)).strip()
    if not _NOM_SQL.match(base):
        raise ValueError(
            "meta_db = %r n'est pas un identifiant SQL simple — corrige .doctrine.json "
            "(docs/method/methode.md, § 7)." % base)
    if prefixe and not _NOM_SQL.match(prefixe.rstrip("_") or "_"):
        raise ValueError(
            "meta_prefix = %r n'est pas un préfixe d'identifiant SQL — corrige "
            ".doctrine.json (docs/method/methode.md, § 7)." % prefixe)
    if not _NOM_SQL.match(nom):
        raise ValueError("nom de table de métadonnées invalide : %r" % nom)
    if dialect == "sqlite":
        return prefixe + nom
    return "`%s`.`%s%s`" % (base, prefixe, nom)


def charger_callable(spec, root=None):
    """`module:fonction`, importé depuis la racine de l'instance. Un module
    créé après le démarrage du processus est vu (caches invalidés)."""
    if callable(spec):
        return spec
    if not spec or not isinstance(spec, str) or ":" not in spec:
        raise ValueError("attendu \"module:fonction\", reçu %r" % (spec,))
    mod_name, _, fn_name = spec.partition(":")
    root = str(Path(root if root is not None else racine()).resolve())
    if root not in sys.path:
        sys.path.insert(0, root)
    importlib.invalidate_caches()
    return getattr(importlib.import_module(mod_name), fn_name)


def voisin(nom):
    """Un moteur voisin du châssis (`core.<nom>`, pointé compris :
    `gate.checks`), ou None s'il manque ou ne s'importe pas — sans bruit :
    l'appelant dit ce qu'il n'a pas pu faire. Les moteurs qui en chargent un
    le nomment `_voisin`, le point où un test leur en substitue un."""
    try:
        return importlib.import_module("." + nom, __package__)
    except Exception:  # noqa: BLE001 — absent ou cassé
        return None


def profils(root=None):
    """Les profils déclarés (`profils` de `.doctrine.json`) : `{nom:
    {"url_env", "label"}}`. Un profil est un niveau de droits — un
    utilisateur SQL non nominatif, dont l'URL vit dans l'environnement."""
    try:
        return dict(reglages(root).get("profils") or {})
    except ValueError:
        return {}


def connexion_profil(nom, root=None, **kw):
    """UNE connexion en lecture seule sous le badge du profil `nom`. Lève
    ValueError si le profil n'est pas déclaré ou si sa variable est vide."""
    p = profils(root).get(nom)
    if not p:
        raise ValueError("profil %r non déclaré dans %s" % (nom, FICHIER))
    url = os.environ.get(p["url_env"], "").strip()
    if not url:
        raise ValueError("%s (profil %s) absent de l'environnement" % (p["url_env"], nom))
    try:
        cfg = parse_any_url(url, forced_db=None)
    except ValueError as e:
        raise ValueError("%s (profil %s) : %s" % (p["url_env"], nom, e)) from None
    cfg["database"] = None
    return open_conn(cfg, **kw)


def conn_factory(root=None):
    """LA fabrique de connexion de l'instance (`conn_factory` de
    `.doctrine.json`), ou None si elle n'est pas déclarée. Une fabrique
    déclarée mais introuvable lève : c'est une erreur de configuration, pas
    une absence."""
    spec = reglages(root).get("conn_factory")
    if not spec:
        return None
    return charger_callable(spec, root)


def dialecte(conn_factory):
    """`sqlite` ou `mysql`, déduit d'UNE connexion rendue par la fabrique —
    jamais réglé à la main. Une fabrique qui ne répond pas vaut `mysql`, et
    l'appelant découvrira la panne à sa première requête."""
    try:
        conn = conn_factory()
    except Exception:  # noqa: BLE001
        return "mysql"
    mod = type(conn).__module__ or ""
    return "sqlite" if mod.startswith("sqlite3") else "mysql"


# ── l'exécution : une instruction sur la fabrique ───────────────────────────

def ph(dialect):
    """Le marqueur de paramètre du pilote : `?` sous sqlite, `%s` sinon."""
    return "?" if dialect == "sqlite" else "%s"


def executer(conn_factory, sql, params=None, fetch=None, brut=False):
    """UNE instruction sur une connexion de la fabrique, que le moteur ne
    ferme pas : la fabrique la possède. `fetch` : "one" (une ligne, ou
    None), "all" (la liste des lignes), "id" (le dernier identifiant
    inséré), "n" (les lignes touchées — CHANGÉES sous MySQL, trouvées sous
    sqlite : un UPDATE conditionnel qui touche une ligne a gagné sa course,
    un 0 se relit) ; sans `fetch`, None. Les lignes sont
    des dict ; `brut` les rend telles que le pilote les donne (le tuple
    d'un curseur sans noms, que `licence_core` lit aussi : son juge reste
    total sous toute fabrique). Sans `with` sur le curseur
    (`sqlite3.Cursor` n'est pas un gestionnaire de contexte), le curseur
    fermé, puis le commit, sauf si la connexion dit n'avoir rien à valider
    (`_a_valider`), et ignoré s'il n'existe pas. SANS arguments quand il
    n'y en a pas : pymysql formaterait le SQL sur un tuple vide, et le `%`
    du COMMENT d'une DDL lèverait."""
    conn = conn_factory()
    cur = conn.cursor()
    try:
        cur.execute(sql, params) if params else cur.execute(sql)
        if fetch == "one":
            ligne = cur.fetchone()
            return ligne if brut or ligne is None else dict(ligne)
        if fetch == "all":
            lignes = cur.fetchall()
            return list(lignes) if brut else [dict(l) for l in lignes]
        if fetch == "id":
            return cur.lastrowid
        if fetch == "n":
            return int(cur.rowcount or 0)
        return None
    finally:
        try:
            cur.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            if _a_valider(conn):
                conn.commit()
        except Exception:  # noqa: BLE001 — une connexion sans commit, ou fermée
            pass


def _a_valider(conn):
    """Faux quand la connexion dit n'avoir rien à valider — sqlite3 hors
    transaction (`in_transaction`), pymysql en autocommit hors d'une
    transaction ouverte (`get_autocommit`, et le drapeau IN_TRANS de
    `server_status`, lus sans requête) : sous pymysql, un `commit()` est un
    aller-retour au serveur, même en autocommit, et il tomberait sur chaque
    carte vue. Sinon vrai, et au moindre doute : le commit se tente."""
    try:
        if getattr(conn, "in_transaction", None) is False:
            return False
        if int(getattr(conn, "server_status", 0) or 0) & 1:   # SERVER_STATUS_IN_TRANS
            return True
        return not conn.get_autocommit()
    except Exception:  # noqa: BLE001 — la connexion ne sait pas le dire : on tente
        return True


def table_absente(exc):
    """La table n'existe pas (MySQL 1146, sqlite « no such table ») : pas
    une panne — rien n'y a encore été écrit, et une lecture la lit vide."""
    args = getattr(exc, "args", ()) or ()
    if args and args[0] == 1146:
        return True
    s = str(exc).lower()
    return "no such table" in s or "doesn't exist" in s


def _lecture_refusee(exc):
    """Le badge n'a pas le droit de lire cette table (MySQL 1142, 1143)."""
    args = getattr(exc, "args", ()) or ()
    return bool(args) and args[0] in (1142, 1143)


# Les secondes qu'une création de table attend un verrou (MySQL attend un an
# par défaut). Moins que ce que la page de connexion attend sa réponse
# (`CONNEXION_ATTENTE_MS`, core.js) : le serveur a le temps de dire la panne.
CREATION_ATTENTE_S = 3
_CREATION = re.compile(r"\s*CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+"
                       r"((?:`[^`]+`|\w+)(?:\.(?:`[^`]+`|\w+))?)", re.I)


def creer_table(conn_factory, ddl):
    """Joue un `CREATE TABLE IF NOT EXISTS` si la table manque, et rien si
    une lecture la trouve. Une sauvegarde de la base (`LOCK INSTANCE FOR
    BACKUP`, MySQL 8) laisse lire et écrire, mais retient toute création,
    même celle d'une table qui existe : le cockpit s'y bloquait.

    La table manque : sa création n'attend un verrou que `CREATION_ATTENTE_S`
    secondes. Au-delà, elle le dit au journal du serveur et lève l'erreur de
    la base (1205). La connexion retrouve ensuite son réglage.

    Un badge qui n'a pas le droit de lire la table tente la création. Une
    autre instruction (un index, que sqlite crée à part) se joue telle quelle."""
    conn = conn_factory()

    def jouer(sql):
        return executer(lambda: conn, sql)
    creation = _CREATION.match(ddl)
    if creation is None:
        return jouer(ddl)
    table = creation.group(1)
    try:
        return jouer("SELECT 1 FROM %s LIMIT 0" % table)
    except Exception as e:  # noqa: BLE001 — une panne n'est pas une table absente
        if not (table_absente(e) or _lecture_refusee(e)):
            raise
    if dialecte(lambda: conn) == "sqlite":
        return jouer(ddl)
    try:
        jouer("SET @core_attente = @@SESSION.lock_wait_timeout, SESSION lock_wait_timeout = %d"
              % CREATION_ATTENTE_S)
    except Exception:  # noqa: BLE001 — un réglage refusé n'empêche pas de créer la table
        pass
    try:
        return jouer(ddl)
    except Exception as e:  # noqa: BLE001 — dite au journal, puis relancée
        if (getattr(e, "args", ()) or (None,))[0] == 1205:
            print("[base] table %s non créée : la base est verrouillée depuis plus de %d s, "
                  "sans doute par une sauvegarde" % (table.replace("`", ""), CREATION_ATTENTE_S),
                  file=sys.stderr, flush=True)
        raise
    finally:
        try:
            jouer("SET SESSION lock_wait_timeout = @core_attente")
        except Exception:  # noqa: BLE001 — la connexion est tombée, son réglage avec elle
            pass


def doublon(exc):
    """Une clé déjà rangée (MySQL 1062, sqlite « UNIQUE constraint failed »)."""
    args = getattr(exc, "args", ()) or ()
    s = str(exc).lower()
    return (bool(args) and args[0] == 1062) or "duplicate" in s or "unique constraint" in s


def parse_any_url(url, forced_db=None):
    """Une URL explicite (badge du MCP) → cfg de connexion. Le serveur MCP
    sert plusieurs profils de droits, donc plusieurs badges MySQL. Une URL
    illisible lève un ValueError qui n'en recopie rien : celui de Python en
    cite un morceau, souvent du mot de passe."""
    from urllib.parse import parse_qs, unquote, urlparse
    try:
        p = urlparse(url)
        port = p.port or 3306
    except ValueError:
        raise ValueError("adresse de base de données illisible — à faire : la recopier ; dans le "
                         "mot de passe, les signes / ? # [ ] s'écrivent %2F %3F %23 %5B %5D"
                         ) from None
    qs = parse_qs(p.query)
    return {
        "host": p.hostname,
        "port": port,
        "user": unquote(p.username or ""),
        "password": unquote(p.password or ""),
        "database": forced_db or p.path.lstrip("/").split("?")[0],
        "ssl_mode": (qs.get("ssl-mode") or qs.get("sslmode") or [""])[0].upper(),
    }


AUTORITE_TLS_ENV = "DB_SSL_CA_PEM"


def _autorite_tls():
    """Le PEM de l'autorité du cluster (`DB_SSL_CA_PEM`), ou "" : l'environnement
    du processus d'abord (la plateforme, un export), puis le `.env` de
    l'instance — la CLI d'administration ne le charge pas. Un `.env` tient
    une valeur par ligne : les sauts de ligne d'un PEM s'y écrivent `\\n`,
    et se relisent ici ; un PEM ne porte jamais de barre oblique inverse."""
    pem = (os.environ.get(AUTORITE_TLS_ENV) or "").strip()
    if not pem:
        try:
            pem = (_config.lire_env(racine()).get(AUTORITE_TLS_ENV) or "").strip()
        except OSError:                       # un répertoire courant disparu
            pem = ""
    return pem.replace("\\n", "\n")


def contexte_tls(mode):
    """Le contexte TLS que demande le `?ssl-mode=` d'une URL, ou None (en
    clair) — LA règle de chaque connexion du core et du squelette (les
    lectures, l'administration, l'ETL). `REQUIRED` et `PREFERRED` chiffrent
    sans vérifier le certificat (un cluster managé signe avec une autorité
    privée). `VERIFY_CA` et `VERIFY_IDENTITY` le vérifient : avec l'autorité
    donnée EN CLAIR dans `DB_SSL_CA_PEM` (pas un chemin : le conteneur n'a
    pas de disque persistant ; `_autorite_tls`), sinon avec celles du
    système. Le nom d'hôte se vérifie sous `VERIFY_IDENTITY`, et sous
    `VERIFY_CA` quand aucune autorité n'est donnée : avec elle, `VERIFY_CA`
    a la sémantique de MySQL (la chaîne vers CETTE autorité, pas le nom) ;
    sans elle, n'importe quel certificat public vaudrait pour n'importe quel
    hôte. Une autorité illisible lève `ValueError`, qui nomme la variable,
    jamais sa valeur."""
    import ssl
    mode = (mode or "").upper()
    if not mode.startswith(("REQUIRED", "VERIFY", "PREFERRED")):
        return None
    if mode.startswith("VERIFY"):
        pem = _autorite_tls()
        if pem:
            try:
                ctx = ssl.create_default_context(cadata=pem)
            except (ssl.SSLError, ValueError) as e:
                raise ValueError(
                    "%s illisible (%s) — à faire : y poser le certificat PEM de l'autorité du "
                    "cluster, en clair, de -----BEGIN CERTIFICATE----- à -----END "
                    "CERTIFICATE----- ; dans .env, sur une ligne, ses sauts de ligne écrits \\n"
                    % (AUTORITE_TLS_ENV, type(e).__name__)) from None
        else:
            ctx = ssl.create_default_context()
        ctx.check_hostname = mode.startswith("VERIFY_IDENTITY") or not pem
        return ctx
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def open_conn(cfg, read_timeout=180, max_execution_ms=170000):
    """Ouvre UNE connexion en lecture seule depuis un cfg déjà parsé — pour
    le serveur MCP, qui a besoin d'un badge par profil et de bornes
    d'exécution plus serrées que le dashboard. Une chaîne s'y lit comme
    `doctrine_core` la lit avant l'envoi : `\\'` y est une apostrophe, quel
    que soit le mode du serveur (`NO_BACKSLASH_ESCAPES` retiré)."""
    import pymysql
    import pymysql.cursors
    kw = dict(
        host=cfg["host"], port=cfg["port"], user=cfg["user"],
        password=cfg["password"], database=cfg["database"],
        charset="utf8mb4", cursorclass=pymysql.cursors.DictCursor,
        autocommit=True, connect_timeout=15, read_timeout=read_timeout,
        # Refusée, la connexion ne s'ouvre pas : une chaîne s'y lirait autrement.
        init_command="SET SESSION sql_mode = TRIM(BOTH ',' FROM REPLACE(CONCAT(',', "
                     "@@SESSION.sql_mode, ','), ',NO_BACKSLASH_ESCAPES,', ','))",
    )
    ctx = contexte_tls(cfg["ssl_mode"])
    if ctx is not None:
        kw["ssl"] = ctx
    conn = pymysql.connect(**kw)
    with conn.cursor() as cur:
        for stmt in ("SET SESSION transaction_read_only = 1",
                     "SET SESSION tx_read_only = 1",
                     "SET SESSION max_execution_time = %d" % max_execution_ms,
                     "SET SESSION max_statement_time = %d"
                     % max(1, max_execution_ms // 1000)):
            try:
                cur.execute(stmt)
            except Exception:  # noqa: BLE001 — selon la version MariaDB/MySQL, non bloquant
                pass
    return conn
