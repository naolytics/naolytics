"""La base de démonstration — le châssis (MANAGED par doctrine-core).

Une instance neuve doit tourner SANS RIEN BRANCHER : le jour de l'amorce,
il n'y a ni entrepôt, ni badge, ni réseau vers les sources — et c'est
pourtant ce jour-là que l'entreprise doit voir son cockpit, construit
d'après l'échange avec l'agent, chaque chiffre marqué comme inventé. La
démonstration ne se mêle jamais à de vrais chiffres : une installation
l'éteint dès que l'entrepôt sert (étape 2) ; elle vit dans un fichier, `demo/demo.sqlite`,
que `demo/construire.py` (local à l'instance, réécrit par l'agent pour
chaque entreprise) remplit de valeurs inventées.

Le choix : une SQLite qui PARLE LE MYSQL DU CHÂSSIS. Tout le châssis
écrit du MySQL à sa base méta (le cache, le magasin des KPI, la santé, la
calibration, les comptes, le rapport, la télémétrie) ; une connexion
sqlite brute en casse la moitié (le `with` sur le curseur, les
`ON DUPLICATE KEY`, `TIMESTAMPDIFF`, `INTERVAL`). Ce module donne une
connexion dont la classe n'est PAS celle de `sqlite3` : `db_core.dialecte`
y lit donc `mysql`, chaque moteur envoie le SQL qu'il enverrait au vrai
DWH, et ce SQL est traduit ici, au moment de l'exécuter. Ce qui est
éprouvé en démonstration est donc la vraie requête, pas un dialecte de
test — et un KPI écrit en MySQL contre la démonstration tourne tel quel
sur l'entrepôt, à ses tables près. Avec `"meta_db": "main"` dans
`.doctrine.json`, l'adresse que compose `db_core.meta_table`
(`` `main`.`kpi_cache` ``) est une adresse sqlite valide : les tables du
châssis et les tables de démonstration partagent le fichier.

La connexion imite `pymysql` (DictCursor, autocommit) là où le châssis
s'en sert : une par fil (FastAPI sert ses routes synchrones depuis un
pool), `ping` qui rouvre le fichier s'il a été remplacé ou supprimé
depuis l'ouverture (une démonstration reconstruite se voit sans
redémarrer le serveur), lignes en dictionnaire, paramètres `%s` et
`%(nom)s`, `%%` pour un `%` littéral QUAND la requête a des paramètres
(la règle de pymysql, qu'un KPI découvre donc dès la démonstration), une
liste en paramètre dépliée en `(…)` pour un `IN`. Une colonne DÉCLARÉE
DATE, DATETIME ou TIMESTAMP revient en `date`/`datetime`, comme pymysql
la rend ; une expression (`MAX(jour)`) revient en texte sous sqlite et en
`date` sous MySQL — `str(v)[:10]` vaut des deux côtés. La conversion suit
le type déclaré, jamais la forme de la valeur : un VARCHAR qui contient
« 2026-09-01 » reste une chaîne, comme sous MySQL (le magasin des KPI
compare ce qu'il relit à ce qu'il a écrit).

Les écarts connus — à savoir en écrivant un KPI contre la démonstration :

- la division de deux entiers est ENTIÈRE sous sqlite (`7/2` vaut 3) :
  écrire `x * 1.0 / y`, qui vaut aussi sous MySQL ;
- MySQL rend un `Decimal` pour `SUM()` ou une colonne DECIMAL, sqlite un
  nombre : convertir avec `float()` dans le KPI, qui vaut des deux côtés ;
- sqlite accepte ce que `ONLY_FULL_GROUP_BY` refuse (le cluster managé
  l'impose) : chaque colonne non agrégée va dans le `GROUP BY` ;
- `=` sur du texte est sensible à la casse sous sqlite, pas sous une
  collation `_ci` ;
- une chaîne s'écrit entre apostrophes (le cluster est en `ANSI_QUOTES`) ;
- les index secondaires d'un `CREATE TABLE` sont ignorés (la
  démonstration est petite), la clé primaire et l'unicité sont gardées ;
- `SHOW GRANTS` n'a pas de sens ici : les droits se prouvent sur
  l'entrepôt.

La visibilité par profil (`visibilite`) : en démonstration, tous les
profils lisent la même base — la preuve par profil n'existe qu'avec
l'entrepôt et ses utilisateurs SQL. La console SQL du cockpit lit par
`connexion_console`, qui ne lit jamais les tables sensibles de la base méta
(`db_core.TABLES_META_SENSIBLES` : les comptes, les jetons, les journaux,
les demandes, le cache et l'historique des KPI…), ni les tables
virtuelles qui lisent le fichier sous les tables (`dbstat`,
`sqlite_dbpage`), n'attache aucun fichier et ne joue d'autre PRAGMA que
`table_info` (celui de `DESCRIBE`) ; `schema` ne liste pas les tables
sensibles.

    python3 -m core.demo_core etat              # la base, ses tables, leurs lignes
    python3 -m core.demo_core requete "SQL"     # une lecture, en MySQL, traduite

Stdlib uniquement, Python >= 3.9.
"""
import calendar
import json
import math
import os
import re
import sqlite3
import sys
import threading
import time
from datetime import date, datetime, time as dtime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import quote

from . import cli_core, db_core

FICHIER = "demo/demo.sqlite"
CONFIG = ".doctrine.json"
# Une écriture concurrente (le serveur et `construire.py`, deux fils du
# serveur) attend le verrou au lieu d'échouer aussitôt.
ATTENTE_VERROU_S = 15
# `ON CONFLICT DO UPDATE` sans cible exige sqlite 3.35 (mars 2021) ; en
# dessous, la cible est la clé primaire de la table, lue à l'exécution.
_UPSERT_SANS_CIBLE = sqlite3.sqlite_version_info >= (3, 35, 0)


class BaseAbsente(sqlite3.OperationalError):
    """Le fichier de démonstration n'existe pas : une connexion ne le crée
    JAMAIS en silence — une base vide passerait pour une démonstration
    sans chiffres."""


# ── réglage et emplacement ──────────────────────────────────────────────────

def _racine(root=None):
    return Path(root).resolve() if root is not None else Path(db_core.racine()).resolve()


def active(root=None):
    """Vrai si `.doctrine.json` porte `"demo": true` — le booléen JSON seul
    (une chaîne « true » ne vaut pas). Lu dans le fichier lui-même et à
    chaque appel : l'étape 2 bascule l'instance en posant `false`, sans
    autre geste. Un fichier absent ou illisible vaut faux."""
    try:
        data = json.loads((_racine(root) / CONFIG).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — absent, illisible : pas de démonstration
        return False
    return isinstance(data, dict) and data.get("demo") is True


def chemin(root=None):
    """Le fichier de la base de démonstration de cette instance."""
    return _racine(root) / FICHIER


# ── la traduction : le MySQL du châssis, tel que sqlite l'accepte ───────────

_UNITES = "MICROSECOND|SECOND|MINUTE|HOUR|DAY|WEEK|MONTH|QUARTER|YEAR"
# Un argument : littéral, paramètre, identifiant (qualifié, entre
# backticks ou non), ou appel de fonction sur deux niveaux de parenthèses.
_APPEL = r"\w+\((?:[^()']|'[^']*'|\((?:[^()']|'[^']*'|\([^()]*\))*\))*\)"
_BASE = r"(?:%s|\?|:\w+|'[^']*'|`[^`]+`(?:\.`[^`]+`)*|\w+(?:\.\w+)*)" % _APPEL
_ARG = r"(?:[^(),']|'[^']*'|\((?:[^()']|'[^']*'|\([^()]*\))*\))+"
_NOMBRE = r"(?:-?\d+(?:\.\d+)?|\?|:\w+|'[^']*')"

_RX_PLACE = re.compile(r"%\((\w+)\)s|%s|%%|%")
_RX_INTERVALLE = re.compile(
    r"(%s)\s*([+-])\s*INTERVAL\s+(%s)\s+(%s)\b" % (_BASE, _NOMBRE, _UNITES), re.I)
_RX_DATE_ADD = re.compile(
    r"\b(DATE_ADD|DATE_SUB|ADDDATE|SUBDATE)\(\s*(%s?)\s*,\s*INTERVAL\s+(%s)\s+(%s)\s*\)"
    % (_ARG, _NOMBRE, _UNITES), re.I)
_RX_CAST_DATE = re.compile(r"\bCAST\(\s*(%s?)\s+AS\s+(DATE|DATETIME|TIMESTAMP)(?:\(\d\))?\s*\)"
                           % _ARG, re.I)
_RX_UPSERT = re.compile(r"\bON\s+DUPLICATE\s+KEY\s+UPDATE\b", re.I)
_RX_ALIAS_LIGNE = re.compile(r"\)\s+AS\s+(\w+)(?:\s*\([^)]*\))?\s*$", re.I)
_RX_VALUES_COL = re.compile(r"\bVALUES\s*\(\s*(`?)(\w+)\1\s*\)", re.I)
_RX_INSERT_CIBLE = re.compile(
    r"^\s*INSERT\s+(?:OR\s+\w+\s+)?INTO\s+((?:`[^`]+`|\w+)(?:\.(?:`[^`]+`|\w+))?)", re.I)
_RX_CREATE_TABLE = re.compile(
    r"^\s*CREATE\s+(?:TEMPORARY\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?"
    r"(?:`[^`]+`|\w+)(?:\.(?:`[^`]+`|\w+))?\s*\(", re.I)
_RX_NOM_TABLE = re.compile(r"^\s*(?:`([^`]+)`|(\w+))(?:\.(?:`([^`]+)`|(\w+)))?\s*;?\s*$")

# Les règles de toute instruction : fonctions et mots du dialecte.
_REGLES = (
    (re.compile(r"\bTIMESTAMPDIFF\(\s*(%s)\s*," % _UNITES, re.I), r"TIMESTAMPDIFF('\1',"),
    (re.compile(r"\bTIMESTAMPADD\(\s*(%s)\s*," % _UNITES, re.I), r"_DC_TIMESTAMPADD('\1',"),
    (re.compile(r"\bEXTRACT\(\s*(%s)\s+FROM\s+" % _UNITES, re.I), r"_DC_EXTRAIT('\1', "),
    (re.compile(r"\bLAST_INSERT_ID\(\s*\)", re.I), "last_insert_rowid()"),
    (re.compile(r"\bINSERT\s+IGNORE\s+INTO\b", re.I), "INSERT OR IGNORE INTO"),
    (re.compile(r"\bANY_VALUE\(", re.I), "MIN("),
    (re.compile(r"<=>"), " IS "),
    (re.compile(r"\s+SEPARATOR\s+('(?:[^']|'')*')", re.I), r", \1"),
    (re.compile(r"\bAS\s+(?:SIGNED|UNSIGNED)(?:\s+INTEGER)?\b", re.I), "AS INTEGER"),
    (re.compile(r"\bAS\s+CHAR(?:\(\d+\))?(?=\s*\))", re.I), "AS TEXT"),
    (re.compile(r"\s+FOR\s+UPDATE\s*$|\s+LOCK\s+IN\s+SHARE\s+MODE\s*$", re.I), ""),
)
# Les mots de l'heure courante, hors DDL : MySQL rend l'heure de la
# session, sqlite l'heure UTC — on passe par NOW(), l'heure locale, celle
# où le châssis écrit (`datetime.now()`).
_REGLES_HEURE = (
    (re.compile(r"\b(?:CURRENT_TIMESTAMP|LOCALTIMESTAMP|LOCALTIME)\b(?:\(\s*\))?", re.I), "NOW()"),
    (re.compile(r"\bCURRENT_DATE\b(?:\(\s*\))?", re.I), "CURDATE()"),
    (re.compile(r"\bCURRENT_TIME\b(?:\(\s*\))?", re.I), "CURTIME()"),
)
# Le DDL : types, attributs et options de table que sqlite ne connaît pas.
_REGLES_DDL = (
    (re.compile(r"\s+COMMENT\s+'(?:[^'\\]|''|\\.)*'", re.I), ""),
    (re.compile(r"((?:`[^`]+`|\w+)\s+)(?:TINY|SMALL|MEDIUM|BIG)?INT(?:EGER)?(?:\(\d+\))?"
                r"(?:\s+UNSIGNED)?([^,]*?)\s*\bAUTO_INCREMENT\b", re.I), r"\1INTEGER\2"),
    (re.compile(r"\bBIGINT\b(?:\(\d+\))?", re.I), "INTEGER"),
    (re.compile(r"\s+UNSIGNED\b", re.I), ""),
    (re.compile(r"\b(?:ENUM|SET)\((?:[^()']|'[^']*')*\)", re.I), "TEXT"),
    (re.compile(r"\bJSON\b", re.I), "TEXT"),
    (re.compile(r"\s+ON\s+UPDATE\s+CURRENT_TIMESTAMP(?:\(\d*\))?", re.I), ""),
    (re.compile(r"\bDEFAULT\s+(?:CURRENT_TIMESTAMP|NOW)(?:\(\d*\))?", re.I),
     "DEFAULT (datetime('now','localtime'))"),
    (re.compile(r"\s+(?:CHARACTER\s+SET|CHARSET)\s+\w+", re.I), ""),
    (re.compile(r"\s+COLLATE\s+\w+_ci\b", re.I), " COLLATE NOCASE"),
    (re.compile(r"\s+COLLATE\s+\w+", re.I), ""),
    (re.compile(r",\s*UNIQUE\s+(?:KEY|INDEX)\s*(?:`[^`]+`|\w+)?\s*\(((?:[^()]|\(\d+\))*)\)",
                re.I), r", UNIQUE (\1)"),
    (re.compile(r",\s*(?:FULLTEXT\s+|SPATIAL\s+)?(?:KEY|INDEX)\s*(?:`[^`]+`|\w+)?\s*"
                r"\((?:[^()]|\(\d+\))*\)", re.I), ""),
)
_RX_PREFIXE_INDEX = re.compile(r"(`[^`]+`|\w+)\(\d+\)")

_DESCRIBE = ("SELECT name AS `Field`, type AS `Type`, "
             "CASE WHEN \"notnull\" THEN 'NO' ELSE 'YES' END AS `Null`, "
             "CASE WHEN pk THEN 'PRI' ELSE '' END AS `Key`, dflt_value AS `Default` "
             "FROM pragma_table_info('%s')")
_SHOW_TABLES = ("SELECT name AS `Tables_in_main` FROM sqlite_master "
                "WHERE type IN ('table','view') AND name NOT LIKE 'sqlite%' ORDER BY name")


def _nom_table(texte):
    """`` `a`.`b` `` ou `b` → le nom de table (le schéma est `main`), ou None."""
    m = _RX_NOM_TABLE.match(texte or "")
    if not m:
        return None
    return (m.group(3) or m.group(4)) or (m.group(1) or m.group(2))


def _instruction_speciale(sql):
    """Les instructions de session et de catalogue. → (traitée, sql) :
    `(True, None)` pour une instruction sans effet ici (SET, USE…),
    `(True, sql)` pour une instruction réécrite, `(False, sql)` sinon."""
    s = sql.strip().rstrip(";").strip()
    tete = s.split(None, 1)[0].upper() if s else ""
    reste = s[len(tete):].strip()
    if tete in ("SET", "USE", "LOCK", "UNLOCK", "FLUSH"):
        return True, None
    if tete == "START" and re.match(r"^TRANSACTION\b", reste, re.I):
        return True, "BEGIN"
    if tete == "TRUNCATE":
        nom = _nom_table(re.sub(r"^TABLE\s+", "", reste, flags=re.I))
        if nom:
            return True, 'DELETE FROM "%s"' % nom.replace('"', '""')
    if tete == "CREATE" and re.match(r"^(?:DATABASE|SCHEMA)\b", reste, re.I):
        return True, None
    if tete == "ALTER":
        if re.search(r"^TABLE\s+\S+\s+(?:ENGINE|(?:DEFAULT\s+)?(?:CHARSET|CHARACTER\s+SET)|"
                     r"CONVERT\s+TO|ADD\s+(?:UNIQUE\s+|FULLTEXT\s+)?(?:INDEX|KEY)|"
                     r"DROP\s+(?:INDEX|KEY))\b", reste, re.I):
            return True, None
        return False, sql
    if tete in ("DESCRIBE", "DESC") or (tete == "EXPLAIN" and _nom_table(reste)):
        nom = _nom_table(reste)
        if nom:
            return True, _DESCRIBE % nom.replace("'", "''")
    if tete == "EXPLAIN":
        return True, _EXPLIQUER + re.sub(r"^(?:EXTENDED|FORMAT\s*=\s*\w+)\s+", "",
                                                    reste, flags=re.I)
    if tete == "SHOW":
        if re.match(r"^(?:FULL\s+)?TABLES\b", reste, re.I):
            return True, _SHOW_TABLES
        if re.match(r"^(?:DATABASES|SCHEMAS)\b", reste, re.I):
            return True, "SELECT 'main' AS `Database`"
        m = re.match(r"^(?:FULL\s+)?(?:COLUMNS|FIELDS)\s+(?:FROM|IN)\s+(\S+)", reste, re.I)
        if m and _nom_table(m.group(1)):
            return True, _DESCRIBE % _nom_table(m.group(1)).replace("'", "''")
        m = re.match(r"^CREATE\s+TABLE\s+(\S+)", reste, re.I)
        if m and _nom_table(m.group(1)):
            return True, ("SELECT name AS `Table`, sql AS `Create Table` FROM sqlite_master "
                          "WHERE type = 'table' AND name = '%s'"
                          % _nom_table(m.group(1)).replace("'", "''"))
        raise sqlite3.OperationalError(
            "SHOW %s n'existe pas sur la base de démonstration — les droits et l'état du "
            "serveur se lisent sur l'entrepôt (`base_core`, dès l'étape 2 de l'installation)"
            % reste.split(None, 1)[0]
            if reste else "SHOW sans objet")
    return False, sql


def _fin_colonnes(sql, debut):
    """L'indice de la parenthèse qui ferme la liste des colonnes d'un
    CREATE TABLE ouverte à `debut` — les chaînes et les identifiants
    entre backticks sautés. None si elle ne se ferme pas."""
    prof, i, n = 0, debut, len(sql)
    while i < n:
        c = sql[i]
        if c in "'`\"":
            j = sql.find(c, i + 1)
            while j != -1 and c == "'" and j + 1 < n and sql[j + 1] == "'":
                j = sql.find(c, j + 2)
            if j == -1:
                return None
            i = j + 1
            continue
        if c == "(":
            prof += 1
        elif c == ")":
            prof -= 1
            if prof == 0:
                return i
        i += 1
    return None


def _traduire_ddl(sql):
    m = _RX_CREATE_TABLE.match(sql)
    if not m:
        return sql
    ouvre = m.end() - 1
    ferme = _fin_colonnes(sql, ouvre)
    if ferme is None:
        return sql
    # Tout ce qui suit la liste des colonnes est option de table MySQL
    # (ENGINE, CHARSET, COLLATE, COMMENT…) : sqlite n'en a aucune.
    corps = sql[ouvre:ferme + 1]
    for rx, remplacement in _REGLES_DDL:
        corps = rx.sub(remplacement, corps)
    corps = re.sub(r"UNIQUE \(([^)]*)\)",
                   lambda u: "UNIQUE (%s)" % _RX_PREFIXE_INDEX.sub(r"\1", u.group(1)), corps)
    return sql[:ouvre] + corps


def _traduire_create_index(sql):
    """`CREATE [UNIQUE] INDEX nom ON t (…)` : sous MySQL le nom d'un index
    vit dans sa table, sous sqlite dans le schéma — deux tables qui ont
    chacune leur `by_time` se heurteraient. Le nom est préfixé de la
    table, et les longueurs de préfixe (`col(20)`) retirées."""
    m = re.match(r"^\s*CREATE\s+(UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?(`[^`]+`|\w+)\s+"
                 r"ON\s+((?:`[^`]+`|\w+)(?:\.(?:`[^`]+`|\w+))?)\s*\((.*)\)\s*;?\s*$", sql, re.I | re.S)
    if not m:
        return sql
    table = _nom_table(m.group(3)) or "t"
    nom = "%s__%s" % (table, m.group(2).strip("`"))
    return "CREATE %sINDEX IF NOT EXISTS `%s` ON %s (%s)" % (
        (m.group(1) or "").upper(), nom, m.group(3), _RX_PREFIXE_INDEX.sub(r"\1", m.group(4)))


def _traduire_upsert(sql):
    """`INSERT … ON DUPLICATE KEY UPDATE c=VALUES(c)` → `INSERT … ON
    CONFLICT DO UPDATE SET c=excluded.c` ; l'alias de ligne de MySQL 8
    (`VALUES (…) AS new … new.c`) aussi."""
    m = _RX_UPSERT.search(sql)
    if not m:
        return sql
    tete, queue = sql[:m.start()].rstrip(), sql[m.end():]
    a = _RX_ALIAS_LIGNE.search(tete)
    if a:
        tete = tete[:a.start() + 1]
        queue = re.sub(r"\b%s\." % re.escape(a.group(1)), "excluded.", queue)
    queue = _RX_VALUES_COL.sub(r"excluded.\1\2\1", queue)
    return "%s ON CONFLICT DO UPDATE SET %s" % (tete, queue.strip())


def _param(v):
    """Une valeur Python → ce que sqlite range comme pymysql l'écrirait."""
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, datetime):
        return v.replace(tzinfo=None).isoformat(" ")
    if isinstance(v, (date, dtime)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, timedelta):
        s = int(v.total_seconds())
        signe, s = ("-" if s < 0 else ""), abs(s)
        return "%s%02d:%02d:%02d" % (signe, s // 3600, s % 3600 // 60, s % 60)
    if v is None or isinstance(v, (int, float, str, bytes)):
        return v
    return str(v)


def _parametres(sql, params):
    """Les marqueurs de pymysql → ceux de sqlite, avec SES règles : `%s`
    (séquence) ou `%(nom)s` (dictionnaire), `%%` pour un `%` littéral, et
    tout autre `%` refusé — pymysql formate la requête entière dès qu'il y
    a des paramètres. Sans paramètres, rien n'est touché (un `LIKE 'a%'`
    passe tel quel, comme sous pymysql)."""
    if params is None:
        return sql, ()
    nommes = isinstance(params, dict)
    if not nommes and not isinstance(params, (list, tuple)):
        params = (params,)
    valeurs = {} if nommes else []
    rang = [0]

    def deplier(cle, v):
        if isinstance(v, (list, tuple, set, frozenset)):
            v = list(v)
            if nommes:
                noms = []
                for i, x in enumerate(v):
                    k = "%s__%d" % (cle, i)
                    valeurs[k] = _param(x)
                    noms.append(":" + k)
                return "(%s)" % ",".join(noms)
            valeurs.extend(_param(x) for x in v)
            return "(%s)" % ",".join("?" * len(v))
        if nommes:
            valeurs[cle] = _param(v)
            return ":" + cle
        valeurs.append(_param(v))
        return "?"

    def remplacer(m):
        jeton = m.group(0)
        if jeton == "%%":
            return "%"
        if jeton == "%":
            raise ValueError(
                "un « %% » littéral s'écrit « %%%% » quand la requête a des paramètres (règle "
                "de pymysql, la même sur l'entrepôt) : %s" % sql.strip()[:120])
        if m.group(1) is not None:
            if not nommes:
                raise ValueError("%%(%s)s attend des paramètres nommés (un dictionnaire)"
                                 % m.group(1))
            if m.group(1) not in params:
                raise ValueError("paramètre %%(%s)s absent" % m.group(1))
            return deplier(m.group(1), params[m.group(1)])
        if nommes:
            raise ValueError("%s attend des paramètres positionnels, pas un dictionnaire")
        if rang[0] >= len(params):
            raise ValueError("pas assez de paramètres pour la requête : %s" % sql.strip()[:120])
        v = params[rang[0]]
        rang[0] += 1
        return deplier(None, v)

    sortie = _RX_PLACE.sub(remplacer, sql)
    if not nommes and rang[0] != len(params):
        raise ValueError("%d paramètre(s) pour %d marqueur(s) : %s"
                         % (len(params), rang[0], sql.strip()[:120]))
    return sortie, valeurs if nommes else tuple(valeurs)


def traduire(sql, params=None):
    """→ `(sql_sqlite, paramètres)`, ou `(None, None)` pour une instruction
    sans effet ici (`SET`, `USE`, `CREATE DATABASE`…). Les différences
    traduites sont de SYNTAXE (moteur de stockage, auto-incrément, index en
    ligne, fonctions de date, upsert, marqueurs), jamais de sens."""
    sql, valeurs = _parametres(sql, params)
    traitee, sql = _instruction_speciale(sql)
    if sql is None:
        return None, None
    if traitee:
        if sql.startswith(_EXPLIQUER):
            # Le plan d'une requête MySQL : la requête se traduit comme
            # toute autre (dates, intervalles, CAST) — sans quoi la preuve
            # d'une mesure échouerait en démonstration sur sa seule syntaxe.
            return _EXPLIQUER + _traduire_instruction(sql[len(_EXPLIQUER):]), valeurs
        return sql, valeurs
    tete = (sql.split(None, 1) or [""])[0].upper()
    if tete == "CREATE":
        if re.match(r"^\s*CREATE\s+(?:UNIQUE\s+)?INDEX\b", sql, re.I):
            return _traduire_create_index(sql), valeurs
        sql = _traduire_ddl(sql)
    elif tete == "ALTER":
        sql = _traduire_ddl_alter(sql)
    else:
        return _traduire_instruction(sql), valeurs
    return _traduire_fonctions(sql), valeurs


_EXPLIQUER = "EXPLAIN QUERY PLAN "


def _traduire_instruction(sql):
    """Une instruction qui n'est ni du DDL ni une instruction spéciale : les
    heures, puis les fonctions (`_traduire_fonctions`)."""
    for rx, remplacement in _REGLES_HEURE:
        sql = rx.sub(remplacement, sql)
    return _traduire_fonctions(sql)


def _traduire_fonctions(sql):
    """Les fonctions de date, les intervalles, les règles communes et
    l'upsert — ce que toute instruction traduite traverse."""
    sql = _RX_CAST_DATE.sub(lambda m: "%s(%s)" % (
        "date" if m.group(2).upper() == "DATE" else "datetime", m.group(1)), sql)
    sql = _RX_DATE_ADD.sub(lambda m: "_DC_INTERVALLE(%s, %s(%s), '%s')" % (
        m.group(2), "-" if m.group(1).upper() in ("DATE_SUB", "SUBDATE") else "",
        m.group(3), m.group(4).upper()), sql)
    sql = _RX_INTERVALLE.sub(lambda m: "_DC_INTERVALLE(%s, %s(%s), '%s')" % (
        m.group(1), "-" if m.group(2) == "-" else "", m.group(3), m.group(4).upper()), sql)
    for rx, remplacement in _REGLES:
        sql = rx.sub(remplacement, sql)
    return _traduire_upsert(sql)


def _traduire_ddl_alter(sql):
    """`ALTER TABLE t ADD [COLUMN] c <type MySQL>` : le type se traduit
    comme dans un CREATE."""
    m = re.match(r"^(\s*ALTER\s+TABLE\s+\S+\s+ADD\s+(?:COLUMN\s+)?)(.*)$", sql, re.I | re.S)
    if not m:
        return sql
    corps = m.group(2)
    for rx, remplacement in _REGLES_DDL:
        corps = rx.sub(remplacement, corps)
    return m.group(1) + corps


# ── les fonctions de MySQL, en Python ───────────────────────────────────────

_RX_LU = re.compile(r"^\s*(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2})"
                    r"(?:\.(\d{1,6}))?)?)?\s*(?:Z|[+-]00:?00)?\s*$")
_MOIS = ("January", "February", "March", "April", "May", "June", "July", "August",
         "September", "October", "November", "December")
_JOURS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _lire(v):
    """Une valeur sqlite (texte, nombre AAAAMMJJ) → (datetime, a_une_heure)
    ou (None, False) — ce que MySQL refuse rend NULL, comme lui."""
    if v is None:
        return None, False
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        v = str(int(v))
        if len(v) == 8:
            v = "%s-%s-%s" % (v[:4], v[4:6], v[6:])
    if isinstance(v, bytes):
        v = v.decode("utf-8", "replace")
    m = _RX_LU.match(str(v))
    if not m:
        return None, False
    try:
        a, mo, j = int(m.group(1)), int(m.group(2)), int(m.group(3))
        h, mi, s = int(m.group(4) or 0), int(m.group(5) or 0), int(m.group(6) or 0)
        us = int((m.group(7) or "0").ljust(6, "0"))
        return datetime(a, mo, j, h, mi, s, us), m.group(4) is not None
    except ValueError:
        return None, False


def _ecrire(dt, heure=True):
    if not heure:
        return dt.strftime("%Y-%m-%d")
    return dt.strftime("%Y-%m-%d %H:%M:%S") + (".%06d" % dt.microsecond if dt.microsecond else "")


def _maintenant(fsp=None):
    dt = datetime.now()
    if not fsp:
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    n = max(0, min(6, int(fsp)))
    return dt.strftime("%Y-%m-%d %H:%M:%S") + ("." + ("%06d" % dt.microsecond)[:n] if n else "")


def _utc(fsp=None):
    dt = datetime.now(timezone.utc).replace(tzinfo=None)
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _ajouter_mois(dt, n):
    mois = dt.month - 1 + n
    a, m = dt.year + mois // 12, mois % 12 + 1
    if a < 1 or a > 9999:
        return None
    return dt.replace(year=a, month=m, day=min(dt.day, calendar.monthrange(a, m)[1]))


def _intervalle(v, n, unite):
    """`v ± INTERVAL n unité`, à la manière de MySQL : un mois de plus au
    31 janvier donne le 28 février ; une date reste une date tant que
    l'unité est au moins le jour."""
    dt, heure = _lire(v)
    if dt is None or n is None:
        return None
    try:
        n = float(n)
    except (TypeError, ValueError):
        return None
    n = int(round(n))
    unite = str(unite).upper()
    try:
        if unite in ("MONTH", "QUARTER", "YEAR"):
            dt = _ajouter_mois(dt, n * {"MONTH": 1, "QUARTER": 3, "YEAR": 12}[unite])
            if dt is None:
                return None
        else:
            dt = dt + timedelta(**{"MICROSECOND": {"microseconds": n}, "SECOND": {"seconds": n},
                                   "MINUTE": {"minutes": n}, "HOUR": {"hours": n},
                                   "DAY": {"days": n}, "WEEK": {"weeks": n}}[unite])
    except (KeyError, OverflowError):
        return None
    return _ecrire(dt, heure or unite in ("MICROSECOND", "SECOND", "MINUTE", "HOUR"))


def _timestampadd(unite, n, v):
    return _intervalle(v, n, unite)


def _timestampdiff(unite, a, b):
    """`TIMESTAMPDIFF(unité, a, b)` : b − a, tronqué vers zéro, les mois
    comptés au calendrier (du 31 janvier au 28 février : 0 mois)."""
    da, _ = _lire(a)
    db, _ = _lire(b)
    if da is None or db is None:
        return None
    unite = str(unite).upper()
    if unite in ("MONTH", "QUARTER", "YEAR"):
        mois = (db.year - da.year) * 12 + (db.month - da.month)
        reste_a = (da.day, da.time())
        reste_b = (db.day, db.time())
        if mois > 0 and reste_b < reste_a:
            mois -= 1
        elif mois < 0 and reste_b > reste_a:
            mois += 1
        return int(mois / {"MONTH": 1, "QUARTER": 3, "YEAR": 12}[unite])
    ecart = db - da
    micro = (ecart.days * 86400 + ecart.seconds) * 1000000 + ecart.microseconds
    div = {"MICROSECOND": 1, "SECOND": 10 ** 6, "MINUTE": 60 * 10 ** 6, "HOUR": 3600 * 10 ** 6,
           "DAY": 86400 * 10 ** 6, "WEEK": 7 * 86400 * 10 ** 6}.get(unite)
    if div is None:
        return None
    return int(micro / div) if abs(micro) < 2 ** 52 else (abs(micro) // div) * (1 if micro >= 0 else -1)


def _datediff(a, b):
    da, _ = _lire(a)
    db, _ = _lire(b)
    if da is None or db is None:
        return None
    return (da.date() - db.date()).days


def _semaine(d, comportement):
    """Le calcul de semaine de MySQL (`calc_week`), bit à bit : 1 = lundi
    premier jour, 2 = semaine rattachée à l'année (0 impossible), 4 = la
    semaine 1 est celle du premier jour de semaine (sinon : celle qui a au
    moins 4 jours dans l'année). → (année, semaine)."""
    lundi, annee_semaine, premier_jour = comportement & 1, comportement & 2, comportement & 4
    annee = d.year
    premier = date(annee, 1, 1)
    jour_sem = premier.weekday() if lundi else (premier.weekday() + 1) % 7
    if d.month == 1 and d.day <= 7 - jour_sem:
        if not annee_semaine and ((premier_jour and jour_sem != 0)
                                  or (not premier_jour and jour_sem >= 4)):
            return annee, 0
        annee_semaine = 1
        annee -= 1
        jours = 366 if calendar.isleap(annee) else 365
        premier = premier - timedelta(days=jours)
        jour_sem = (jour_sem + 53 * 7 - jours) % 7
    if (premier_jour and jour_sem != 0) or (not premier_jour and jour_sem >= 4):
        jours = d.toordinal() - (premier.toordinal() + (7 - jour_sem))
    else:
        jours = d.toordinal() - (premier.toordinal() - jour_sem)
    if annee_semaine and jours >= 52 * 7:
        jour_sem = (jour_sem + (366 if calendar.isleap(annee) else 365)) % 7
        if (not premier_jour and jour_sem < 4) or (premier_jour and jour_sem == 0):
            return annee + 1, 1
    return annee, jours // 7 + 1


def _mode_semaine(mode):
    mode = int(mode or 0) & 7
    return mode if mode & 1 else mode ^ 4


def _week(v, mode=0):
    dt, _ = _lire(v)
    return None if dt is None else _semaine(dt.date(), _mode_semaine(mode))[1]


def _yearweek(v, mode=0):
    dt, _ = _lire(v)
    if dt is None:
        return None
    a, s = _semaine(dt.date(), _mode_semaine(mode) | 2)
    return a * 100 + s


def _suffixe(j):
    return "th" if 11 <= j % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(j % 10, "th")


def _date_format(v, fmt):
    """`DATE_FORMAT` avec les spécificateurs de MySQL (`%i` les minutes,
    `%M` le nom du mois, `%x-%v` l'année et la semaine ISO…), noms en
    anglais comme `lc_time_names` par défaut."""
    dt, _ = _lire(v)
    if dt is None or fmt is None:
        return None
    d = dt.date()
    h12 = dt.hour % 12 or 12
    table = {
        "a": _JOURS[dt.weekday()][:3], "b": _MOIS[dt.month - 1][:3], "c": str(dt.month),
        "D": "%d%s" % (dt.day, _suffixe(dt.day)), "d": "%02d" % dt.day, "e": str(dt.day),
        "f": "%06d" % dt.microsecond, "H": "%02d" % dt.hour, "h": "%02d" % h12,
        "I": "%02d" % h12, "i": "%02d" % dt.minute, "j": "%03d" % d.timetuple().tm_yday,
        "k": str(dt.hour), "l": str(h12), "M": _MOIS[dt.month - 1], "m": "%02d" % dt.month,
        "p": "AM" if dt.hour < 12 else "PM",
        "r": "%02d:%02d:%02d %s" % (h12, dt.minute, dt.second, "AM" if dt.hour < 12 else "PM"),
        "S": "%02d" % dt.second, "s": "%02d" % dt.second,
        "T": "%02d:%02d:%02d" % (dt.hour, dt.minute, dt.second),
        "U": "%02d" % _semaine(d, 4)[1], "u": "%02d" % _semaine(d, 1)[1],
        "V": "%02d" % _semaine(d, 6)[1], "v": "%02d" % _semaine(d, 3)[1],
        "W": _JOURS[dt.weekday()], "w": str((dt.weekday() + 1) % 7),
        "X": "%04d" % _semaine(d, 6)[0], "x": "%04d" % _semaine(d, 3)[0],
        "Y": "%04d" % dt.year, "y": "%02d" % (dt.year % 100), "%": "%",
    }
    out, i, fmt = [], 0, str(fmt)
    while i < len(fmt):
        c = fmt[i]
        if c == "%" and i + 1 < len(fmt):
            out.append(table.get(fmt[i + 1], fmt[i + 1]))
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


_STRPTIME = {"Y": "%Y", "y": "%y", "m": "%m", "c": "%m", "d": "%d", "e": "%d", "H": "%H",
             "k": "%H", "i": "%M", "s": "%S", "S": "%S", "f": "%f", "M": "%B", "b": "%b",
             "h": "%I", "I": "%I", "p": "%p", "T": "%H:%M:%S", "%": "%%"}


def _str_to_date(s, fmt):
    if s is None or fmt is None:
        return None
    motif, i, fmt = [], 0, str(fmt)
    while i < len(fmt):
        if fmt[i] == "%" and i + 1 < len(fmt):
            if fmt[i + 1] not in _STRPTIME:
                return None
            motif.append(_STRPTIME[fmt[i + 1]])
            i += 2
        else:
            motif.append(fmt[i].replace("%", "%%"))
            i += 1
    try:
        dt = datetime.strptime(str(s), "".join(motif))
    except ValueError:
        return None
    heure = any(c in fmt for c in ("%H", "%k", "%i", "%s", "%S", "%T", "%h", "%I"))
    return _ecrire(dt, heure)


def _extrait(unite, v):
    dt, _ = _lire(v)
    if dt is None:
        return None
    unite = str(unite).upper()
    return {"YEAR": dt.year, "QUARTER": (dt.month - 1) // 3 + 1, "MONTH": dt.month,
            "WEEK": _semaine(dt.date(), 4)[1], "DAY": dt.day, "HOUR": dt.hour,
            "MINUTE": dt.minute, "SECOND": dt.second,
            "MICROSECOND": dt.microsecond}.get(unite)


def _champ(fn):
    def f(v):
        dt, _ = _lire(v)
        return None if dt is None else fn(dt)
    return f


def _last_day(v):
    dt, _ = _lire(v)
    if dt is None:
        return None
    return date(dt.year, dt.month, calendar.monthrange(dt.year, dt.month)[1]).isoformat()


def _convert_tz(v, de, vers):
    """`CONVERT_TZ(d, 'UTC', 'Europe/Paris')` par zoneinfo ; un décalage
    `+02:00` aussi. Un fuseau inconnu rend NULL, comme un MySQL sans ses
    tables de fuseaux."""
    dt, heure = _lire(v)
    if dt is None:
        return None
    z1, z2 = _fuseau(de), _fuseau(vers)
    if z1 is None or z2 is None:
        return None
    return _ecrire(dt.replace(tzinfo=z1).astimezone(z2).replace(tzinfo=None), True)


def _fuseau(nom):
    if nom is None:
        return None
    nom = str(nom).strip()
    m = re.match(r"^([+-])(\d{1,2}):(\d{2})$", nom)
    if m:
        delta = timedelta(hours=int(m.group(2)), minutes=int(m.group(3)))
        return timezone(-delta if m.group(1) == "-" else delta)
    if nom.upper() in ("UTC", "GMT", "Z"):
        return timezone.utc
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(nom)
    except Exception:  # noqa: BLE001 — base de fuseaux absente, nom inconnu
        return None


def _unix_timestamp(v=None):
    if v is None:
        return int(datetime.now().timestamp())
    dt, _ = _lire(v)
    return None if dt is None else int(dt.timestamp())


def _from_unixtime(n):
    try:
        return _ecrire(datetime.fromtimestamp(float(n)), True)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _to_days(v):
    dt, _ = _lire(v)
    return None if dt is None else dt.date().toordinal() + 365


def _nul(fn):
    """Une fonction qui rend NULL dès qu'un argument est NULL — la règle
    de MySQL pour CONCAT, GREATEST, LEAST…"""
    def f(*args):
        return None if any(a is None for a in args) else fn(*args)
    return f


def _texte(v):
    return v.decode("utf-8", "replace") if isinstance(v, bytes) else str(v)


def _concat_ws(sep, *args):
    if sep is None:
        return None
    return _texte(sep).join(_texte(a) for a in args if a is not None)


def _substring(s, pos, n=None):
    if s is None or pos is None:
        return None
    s, pos = _texte(s), int(pos)
    if pos == 0:
        return ""
    debut = pos - 1 if pos > 0 else len(s) + pos
    if debut < 0:
        return ""
    if n is None:
        return s[debut:]
    return s[debut:debut + max(0, int(n))]


def _substring_index(s, sep, n):
    if s is None or sep is None or n is None:
        return None
    s, sep, n = _texte(s), _texte(sep), int(n)
    if not sep or n == 0:
        return ""
    morceaux = s.split(sep)
    return sep.join(morceaux[:n]) if n > 0 else sep.join(morceaux[n:])


def _locate(sub, s, pos=1):
    if sub is None or s is None:
        return None
    return _texte(s).find(_texte(sub), max(0, int(pos or 1) - 1)) + 1


def _pad(gauche):
    def f(s, n, rempli):
        if s is None or n is None or rempli is None:
            return None
        s, n, rempli = _texte(s), int(n), _texte(rempli)
        if n <= len(s):
            return s[:n]
        if not rempli:
            return None
        manque = (rempli * n)[:n - len(s)]
        return manque + s if gauche else s + manque
    return f


def _format(x, d, _locale=None):
    """`FORMAT(1234.5, 2)` → `1,234.50` (séparateurs de MySQL)."""
    if x is None or d is None:
        return None
    try:
        return "{:,.{}f}".format(float(x), max(0, int(d)))
    except (TypeError, ValueError):
        return None


def _nombre(v):
    if isinstance(v, (int, float)) or v is None:
        return v
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _math(fn):
    def f(*args):
        if any(a is None for a in args):
            return None
        try:
            return fn(*[_nombre(a) for a in args])
        except (ValueError, ZeroDivisionError, OverflowError):
            return None
    return f


def _log(a, b=None):
    if b is None:
        return math.log(a) if a > 0 else None
    return math.log(b, a) if a > 0 and a != 1 and b > 0 else None


def _truncate(x, d):
    facteur = 10 ** int(d)
    return math.trunc(x * facteur) / facteur if d > 0 else float(math.trunc(x / (10 ** -int(d))) * (10 ** -int(d)))


def _regexp(motif, texte):
    if motif is None or texte is None:
        return None
    try:
        return 1 if re.search(_texte(motif), _texte(texte), re.I) else 0
    except re.error:
        return None


_FONCTIONS = (
    ("NOW", -1, _maintenant), ("SYSDATE", -1, _maintenant),
    ("UTC_TIMESTAMP", -1, _utc),
    ("CURDATE", 0, lambda: date.today().isoformat()),
    ("UTC_DATE", 0, lambda: datetime.now(timezone.utc).date().isoformat()),
    ("CURTIME", -1, lambda *_: datetime.now().strftime("%H:%M:%S")),
    ("TIMESTAMPDIFF", 3, _timestampdiff), ("_DC_TIMESTAMPADD", 3, _timestampadd),
    ("_DC_INTERVALLE", 3, _intervalle), ("_DC_EXTRAIT", 2, _extrait),
    ("DATEDIFF", 2, _datediff), ("DATE_FORMAT", 2, _date_format),
    ("STR_TO_DATE", 2, _str_to_date), ("LAST_DAY", 1, _last_day),
    ("CONVERT_TZ", 3, _convert_tz), ("UNIX_TIMESTAMP", -1, _unix_timestamp),
    ("FROM_UNIXTIME", 1, _from_unixtime), ("TO_DAYS", 1, _to_days),
    ("YEAR", 1, _champ(lambda d: d.year)), ("MONTH", 1, _champ(lambda d: d.month)),
    ("DAY", 1, _champ(lambda d: d.day)), ("DAYOFMONTH", 1, _champ(lambda d: d.day)),
    ("HOUR", 1, _champ(lambda d: d.hour)), ("MINUTE", 1, _champ(lambda d: d.minute)),
    ("SECOND", 1, _champ(lambda d: d.second)),
    ("QUARTER", 1, _champ(lambda d: (d.month - 1) // 3 + 1)),
    ("DAYOFWEEK", 1, _champ(lambda d: (d.weekday() + 1) % 7 + 1)),
    ("WEEKDAY", 1, _champ(lambda d: d.weekday())),
    ("DAYOFYEAR", 1, _champ(lambda d: d.timetuple().tm_yday)),
    ("DAYNAME", 1, _champ(lambda d: _JOURS[d.weekday()])),
    ("MONTHNAME", 1, _champ(lambda d: _MOIS[d.month - 1])),
    ("WEEK", 1, _week), ("WEEK", 2, _week),
    ("WEEKOFYEAR", 1, lambda v: _week(v, 3)),
    ("YEARWEEK", 1, _yearweek), ("YEARWEEK", 2, _yearweek),
    ("CONCAT", -1, _nul(lambda *a: "".join(_texte(x) for x in a))),
    ("CONCAT_WS", -1, _concat_ws),
    ("IF", 3, lambda c, a, b: a if (c is not None and _nombre(c) != 0) else b),
    ("ISNULL", 1, lambda v: 1 if v is None else 0),
    ("GREATEST", -1, _nul(lambda *a: max(a))), ("LEAST", -1, _nul(lambda *a: min(a))),
    ("LEFT", 2, _nul(lambda s, n: _texte(s)[:max(0, int(n))])),
    ("RIGHT", 2, _nul(lambda s, n: _texte(s)[-int(n):] if int(n) > 0 else "")),
    ("LCASE", 1, _nul(lambda s: _texte(s).lower())), ("UCASE", 1, _nul(lambda s: _texte(s).upper())),
    ("CHAR_LENGTH", 1, _nul(lambda s: len(_texte(s)))),
    ("CHARACTER_LENGTH", 1, _nul(lambda s: len(_texte(s)))),
    ("SUBSTRING", 2, _substring), ("SUBSTRING", 3, _substring),
    ("MID", 3, _substring), ("SUBSTRING_INDEX", 3, _substring_index),
    ("LOCATE", 2, _locate), ("LOCATE", 3, _locate),
    ("LPAD", 3, _pad(True)), ("RPAD", 3, _pad(False)),
    ("REPEAT", 2, _nul(lambda s, n: _texte(s) * max(0, int(n)))),
    ("SPACE", 1, _nul(lambda n: " " * max(0, int(n)))),
    ("REVERSE", 1, _nul(lambda s: _texte(s)[::-1])),
    ("FORMAT", 2, _format), ("FORMAT", 3, _format),
    ("FLOOR", 1, _math(lambda x: int(math.floor(x)))),
    ("CEIL", 1, _math(lambda x: int(math.ceil(x)))),
    ("CEILING", 1, _math(lambda x: int(math.ceil(x)))),
    ("POW", 2, _math(lambda x, y: x ** y)), ("POWER", 2, _math(lambda x, y: x ** y)),
    ("SQRT", 1, _math(lambda x: math.sqrt(x) if x >= 0 else None)),
    ("EXP", 1, _math(math.exp)), ("LN", 1, _math(lambda x: _log(x))),
    ("LOG", 1, _math(lambda x: _log(x))), ("LOG", 2, _math(_log)),
    ("LOG10", 1, _math(lambda x: math.log10(x) if x > 0 else None)),
    ("LOG2", 1, _math(lambda x: math.log2(x) if x > 0 else None)),
    ("MOD", 2, _math(lambda x, y: None if y == 0 else math.fmod(x, y)
                     if isinstance(x, float) or isinstance(y, float) else int(math.fmod(x, y)))),
    ("SIGN", 1, _math(lambda x: (x > 0) - (x < 0))),
    ("TRUNCATE", 2, _math(_truncate)),
    ("REGEXP", 2, _regexp),
)


def _brancher(db):
    for nom, n, fn in _FONCTIONS:
        db.create_function(nom, n, fn)


# ── la connexion : ce que pymysql donne au châssis ──────────────────────────

def _convertir(heure):
    """Le convertisseur d'une colonne déclarée DATE ou DATETIME : la valeur
    rangée → `date`/`datetime` ; ce qui ne se lit pas comme une date reste
    du texte (le convertisseur par défaut de sqlite3 lèverait, et une ligne
    illisible ferait tomber la requête entière)."""
    def conv(brut):
        texte = brut.decode("utf-8", "replace")
        dt, _ = _lire(texte)
        if dt is None:
            return texte
        return dt if heure else dt.date()
    return conv


_convertisseurs = {"poses": False}


def _poser_convertisseurs():
    """Les convertisseurs de sqlite3 sont GLOBAUX au processus, et ne jouent
    que pour une connexion ouverte avec `PARSE_DECLTYPES` : ceux-ci
    remplacent les défauts de Python (`date`, `timestamp`, dépréciés en
    3.12) par des versions qui ne lèvent jamais, et ajoutent `DATETIME`."""
    if _convertisseurs["poses"]:
        return
    sqlite3.register_converter("DATE", _convertir(False))
    for nom in ("DATETIME", "TIMESTAMP"):
        sqlite3.register_converter(nom, _convertir(True))
    _convertisseurs["poses"] = True


class Curseur:
    """Le `DictCursor` de pymysql : lignes en dictionnaire, `with`,
    `fetchone/fetchall/fetchmany`, `rowcount`, `lastrowid`,
    `description` — et la traduction de chaque instruction."""

    arraysize = 1

    def __init__(self, connexion):
        self.connection = connexion
        self._cur = connexion._db.cursor()
        self._sans_effet = False

    def execute(self, sql, params=None):
        traduit, valeurs = traduire(sql, params)
        if traduit is None:
            self._sans_effet = True
            return 0
        self._sans_effet = False
        self.connection._debut = time.monotonic()
        if not _UPSERT_SANS_CIBLE and "ON CONFLICT DO UPDATE" in traduit:
            traduit = self.connection._cibler_upsert(traduit)
        self._cur.execute(traduit, valeurs)
        return max(self._cur.rowcount, 0)

    def executemany(self, sql, seq):
        n = 0
        for params in seq:
            n += self.execute(sql, params)
        return n

    @property
    def description(self):
        return None if self._sans_effet else self._cur.description

    @property
    def rowcount(self):
        return 0 if self._sans_effet else self._cur.rowcount

    @property
    def lastrowid(self):
        return self._cur.lastrowid

    def _ligne(self, brut):
        if brut is None:
            return None
        return {d[0]: brut[i] for i, d in enumerate(self._cur.description)}

    def fetchone(self):
        if self._sans_effet or self._cur.description is None:
            return None
        return self._ligne(self._cur.fetchone())

    def fetchall(self):
        if self._sans_effet or self._cur.description is None:
            return []
        return [self._ligne(r) for r in self._cur.fetchall()]

    def fetchmany(self, size=None):
        if self._sans_effet or self._cur.description is None:
            return []
        return [self._ligne(r) for r in self._cur.fetchmany(size or self.arraysize)]

    def __iter__(self):
        return iter(self.fetchall())

    def close(self):
        try:
            self._cur.close()
        except sqlite3.ProgrammingError:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def _identite(chemin_fichier):
    try:
        st = os.stat(chemin_fichier)
        return (st.st_dev, st.st_ino)
    except OSError:
        return None


class Connexion:
    """Une connexion à la base de démonstration, à la manière de pymysql
    (DictCursor, autocommit). `partagee` : celle d'un fil, que le châssis
    réemprunte sans jamais la fermer — son `close()` ne ferme rien ;
    sinon (la mesure d'un profil) `close()` ferme vraiment. `autorisateur` :
    l'autorisateur sqlite de la connexion (`set_authorizer`), reposé à
    chaque réouverture — un fichier remplacé ne rouvre pas sans lui.
    `duree` : les secondes après lesquelles une instruction s'arrête
    (« interrupted »)."""

    def __init__(self, chemin_fichier, lecture_seule=False, partagee=True, autorisateur=None,
                 duree=None):
        self.chemin = str(Path(chemin_fichier).resolve())
        self.lecture_seule = bool(lecture_seule)
        self.partagee = bool(partagee)
        self.autorisateur = autorisateur
        self.duree = duree
        self._debut = time.monotonic()
        self._db = None
        self._ouvrir()

    def _ouvrir(self):
        if not os.path.isfile(self.chemin):
            raise BaseAbsente(
                "base de démonstration absente (%s) — à faire : python3 demo/construire.py"
                % FICHIER)
        uri = "file:%s?mode=%s" % (quote(self.chemin), "ro" if self.lecture_seule else "rw")
        _poser_convertisseurs()
        self._db = sqlite3.connect(uri, uri=True, isolation_level=None,
                                   detect_types=sqlite3.PARSE_DECLTYPES,
                                   check_same_thread=False, timeout=ATTENTE_VERROU_S)
        _brancher(self._db)
        if self.autorisateur is not None:
            self._db.set_authorizer(self.autorisateur)
        if self.duree:
            self._db.set_progress_handler(
                lambda: time.monotonic() - self._debut > self.duree, 100000)
        self._ident = _identite(self.chemin)

    @property
    def open(self):
        return self._db is not None

    def cursor(self, *_args, **_kw):
        if self._db is None:
            self._ouvrir()
        return Curseur(self)

    def ping(self, reconnect=True):
        """Vivante, et toujours sur LE fichier : remplacé ou supprimé depuis
        l'ouverture, il se rouvre (`reconnect`) ou l'appel lève."""
        if self._db is None or _identite(self.chemin) != self._ident:
            if not reconnect:
                raise sqlite3.OperationalError("base de démonstration remplacée depuis l'ouverture")
            self.fermer()
            self._ouvrir()
        self._db.execute("SELECT 1")
        return True

    def begin(self):
        self._db.execute("BEGIN")

    def commit(self):
        if self._db is not None and self._db.in_transaction:
            self._db.commit()

    def rollback(self):
        if self._db is not None and self._db.in_transaction:
            self._db.rollback()

    def autocommit(self, _valeur=True):
        return None

    def get_autocommit(self):
        return True

    def select_db(self, base):
        if base not in (None, "main"):
            raise sqlite3.OperationalError(
                "la base de démonstration n'a qu'un schéma, `main` (demandé : %s)" % base)

    def close(self):
        if not self.partagee:
            self.fermer()

    def fermer(self):
        if self._db is not None:
            try:
                self._db.close()
            finally:
                self._db = None

    def _cibler_upsert(self, sql):
        """sqlite < 3.35 : `ON CONFLICT` exige sa cible — la clé primaire
        de la table visée."""
        m = _RX_INSERT_CIBLE.match(sql)
        nom = _nom_table(m.group(1)) if m else None
        if not nom:
            return sql
        cles = sorted((r[5], r[1]) for r in
                      self._db.execute("SELECT * FROM pragma_table_info(?)", (nom,)).fetchall()
                      if r[5])
        if not cles:
            return sql
        return sql.replace("ON CONFLICT DO UPDATE",
                           "ON CONFLICT (%s) DO UPDATE" % ", ".join("`%s`" % c for _, c in cles), 1)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


_local = threading.local()


def connexion(root=None, lecture_seule=False):
    """LA connexion de ce fil à la base de démonstration — une par fil et
    par mode, réutilisée, pingée (le fichier remplacé se rouvre). Lève
    `BaseAbsente` si le fichier n'existe pas : c'est `demo/construire.py`
    qui le crée, jamais une connexion."""
    cle = (str(chemin(root)), bool(lecture_seule))
    conns = getattr(_local, "conns", None)
    if conns is None:
        conns = _local.conns = {}
    c = conns.get(cle)
    if c is not None:
        try:
            c.ping(reconnect=True)
            return c
        except sqlite3.Error:
            c.fermer()
            conns.pop(cle, None)
    c = Connexion(cle[0], lecture_seule=lecture_seule, partagee=True)
    conns[cle] = c
    return c


def fabrique(root=None, lecture_seule=False):
    """Un callable sans argument → `connexion(root)`, pour `conn_factory`
    (`cache_core.configurer`, `.doctrine.json`). La racine est fixée ICI :
    un changement de répertoire courant ne la déplace pas."""
    racine_fixe = _racine(root)

    def _fabrique():
        return connexion(racine_fixe, lecture_seule=lecture_seule)
    return _fabrique


def visibilite(root):
    """La visibilité par profil sur la base de démonstration, à passer au
    socle (`"visibilite"` de `monter_socle`) : sans elle, la mesure par
    défaut interroge `information_schema`, que sqlite n'a pas, et aucune
    carte ne serait servie sous un compte. Ici tous les profils lisent la
    même base : `main.<table>` se prouve par une lecture vide, sous une
    connexion en lecture seule ouverte pour la mesure et refermée."""
    from . import visibilite_core
    racine_fixe = _racine(root)
    return visibilite_core.Visibilite(
        racine_fixe, dialect="sqlite",
        ouvrir=lambda _profil: Connexion(chemin(racine_fixe), lecture_seule=True, partagee=False),
        badge=fabrique(racine_fixe, lecture_seule=True))


# Les tables SENSIBLES de la base méta (`db_core.TABLES_META_SENSIBLES`) :
# comptes et empreintes de mots de passe, jetons, journaux nominatifs,
# demandes, les VALEURS de toutes les cartes (cache, historique,
# calibration), calculées sous le badge, et les erreurs brutes de l'ETL
# (`run_log`, `sync_state`). Avec `"meta_db": "main"`, elles
# vivent dans le fichier de la démonstration — et la console SQL, ouverte à
# TOUT compte, y lirait ce que ni la visibilité ni l'écran réservé aux
# superadmins ne montrent. Elle ne les lit ni ne les liste. La liste vit
# dans `db_core`, pas ici : `base_core verifier` juge les profils de
# l'entrepôt sur la même. `_TABLES_DES_COMPTES` en est un alias, gardé
# pour qui l'importe.
_TABLES_DES_COMPTES = db_core.TABLES_META_SENSIBLES


def _tables_interdites(root=None):
    """Les noms que la console refuse, en minuscules : nus, et sous le
    préfixe méta de l'instance (`meta_prefix`), qui est celui que les
    moteurs composent. Un réglage illisible laisse les noms nus : les
    moteurs, qui composent la même adresse, n'ont alors pas pu créer leurs
    tables."""
    noms = set(db_core.TABLES_META_SENSIBLES)
    try:
        noms |= set(db_core.tables_meta_sensibles(_racine(root)))
    except ValueError:
        pass
    return {n.lower() for n in noms}


# `_tables_interdites` sous un autre nom, gardé pour qui l'appelle.
_tables_des_comptes = _tables_interdites

# Les tables virtuelles qui lisent le FICHIER sous les tables : `dbstat` (les
# pages, les tailles et le remplissage de chaque table, refusées comprises)
# et `sqlite_dbpage` (les pages brutes, contenu compris : une table refusée
# s'y lirait en clair, quand ce sqlite l'embarque).
_VIRTUELLES_REFUSEES = frozenset({"dbstat", "sqlite_dbpage"})
# Le seul PRAGMA de la console : `DESCRIBE t` et `SHOW COLUMNS FROM t` se
# traduisent en `pragma_table_info('t')` (`_DESCRIBE`), que sqlite autorise
# comme le PRAGMA `table_info` — sans lui, la console ne décrit plus une
# table. Les autres disent le chemin du fichier (`database_list`), la
# compilation, ou règlent la connexion (`query_only`, `writable_schema`) :
# aucun n'est une lecture de l'entrepôt.
_PRAGMAS_PERMIS = frozenset({"table_info"})


def _autorisateur_console(interdites):
    """L'autorisateur sqlite de la console. Refusés : la lecture d'une table
    de `interdites` et des tables virtuelles qui lisent le fichier
    (`_VIRTUELLES_REFUSEES`) ; `ATTACH` — un fichier attaché s'ouvre en
    écriture, se CRÉE s'il n'existe pas, et `VACUUM INTO` y recopie la base
    entière, tables refusées comprises ; tout PRAGMA hors `_PRAGMAS_PERMIS`,
    et `table_info` d'une table refusée ; `CREATE VIRTUAL TABLE`, qui
    rendrait une table virtuelle refusée sous un autre nom. Le reste — lire,
    compter, joindre, décrire l'entrepôt de démonstration — passe."""
    def autoriser(action, arg1, arg2, *_):
        if action == sqlite3.SQLITE_READ:
            table = (arg1 or "").lower()
            if table in interdites or table in _VIRTUELLES_REFUSEES:
                return sqlite3.SQLITE_DENY
        elif action == sqlite3.SQLITE_PRAGMA:
            # L'argument de `table_info`, tel qu'écrit : ses guillemets ôtés.
            cible = re.sub(r"[\s\"'`\[\]]", "", arg2 or "").lower()
            if (arg1 or "").lower() not in _PRAGMAS_PERMIS or cible in interdites:
                return sqlite3.SQLITE_DENY
        elif action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_CREATE_VTABLE):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    return autoriser


CONSOLE_S = 25          # la durée d'une requête libre, celle de `read_sql` sur un entrepôt


def connexion_console(root=None):
    """La connexion d'UNE requête libre de la console SQL : à elle seule
    (jamais celle du fil, que réempruntent le cache et la visibilité), en
    lecture seule, et dont sqlite refuse toute lecture d'une table sensible
    de la base méta — un autorisateur, pas un filtre du texte : un alias,
    une sous-requête, une vue ou un `COUNT(*)` passent par lui comme le
    reste. Il refuse aussi ce qui lirait le fichier sous les tables, ou en
    ferait sortir une copie (`_autorisateur_console`). Une requête sans fin
    s'arrête après `CONSOLE_S` secondes. L'appelant la ferme (`close()`)
    après la requête."""
    return Connexion(chemin(root), lecture_seule=True, partagee=False,
                     autorisateur=_autorisateur_console(_tables_interdites(root)),
                     duree=CONSOLE_S)


def schema(root=None):
    """Les tables de la base de démonstration et leurs colonnes, au contrat
    de la console SQL du cockpit : `[{"name", "description", "tables":
    [{"name", "columns": [{"name", "type"}]}]}]` — sans les tables sensibles
    de la base méta, que la console ne lit pas."""
    interdites = _tables_interdites(root)
    conn = connexion(root, lecture_seule=True)
    cur = conn.cursor()
    try:
        cur.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view') "
                    "AND name NOT LIKE 'sqlite%' ORDER BY name")
        noms = [r["name"] for r in cur.fetchall() if r["name"].lower() not in interdites]
        tables = []
        for nom in noms:
            cur.execute("SELECT name, type FROM pragma_table_info(%s)", (nom,))
            tables.append({"name": nom, "columns": [
                {"name": c["name"], "type": (c["type"] or "").lower()} for c in cur.fetchall()]})
    finally:
        cur.close()
    return [{"name": "main",
             "description": "base de démonstration — chiffres inventés (demo/construire.py)",
             "tables": tables}]


# ── CLI ─────────────────────────────────────────────────────────────────────

def _etat(root):
    f = chemin(root)
    out = {"demo": active(root), "fichier": FICHIER, "present": f.is_file(), "tables": {}}
    if not out["present"]:
        return out
    conn = Connexion(f, lecture_seule=True, partagee=False)
    try:
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type = 'table' "
                    "AND name NOT LIKE 'sqlite%' ORDER BY name")
        for nom in [r["name"] for r in cur.fetchall()]:
            cur.execute('SELECT COUNT(*) AS n FROM "%s"' % nom.replace('"', '""'))
            out["tables"][nom] = cur.fetchone()["n"]
    finally:
        conn.fermer()
    return out


def main(argv=None):
    p = cli_core.Analyseur(
        prog="core.demo_core",
        description="La base de démonstration : son état, et une lecture en MySQL traduite.")
    p.add_argument("commande", choices=("etat", "requete"))
    p.add_argument("sql", nargs="?", default=None, help="la requête (requete)")
    p.add_argument("--root", default=None)
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    try:
        root = _racine(args.root)
        if args.commande == "etat":
            out = _etat(root)
            if args.json:
                print(json.dumps(out, ensure_ascii=False, indent=2))
            else:
                print("démonstration : %s · %s %s" % (
                    "active" if out["demo"] else "inactive (.doctrine.json : demo n'est pas true)",
                    out["fichier"], "présente" if out["present"] else
                    "absente — à faire : python3 demo/construire.py"))
                for nom, n in out["tables"].items():
                    print("  %-32s %d ligne(s)" % (nom, n))
            return 0
        if not args.sql:
            print("requete : la requête manque — à faire : python3 -m core.demo_core requete "
                  "\"SELECT …\"", file=sys.stderr)
            return 1
        conn = Connexion(chemin(root), lecture_seule=True, partagee=False)
        try:
            cur = conn.cursor()
            cur.execute(args.sql)
            cols = [d[0] for d in cur.description or []]
            lignes = cur.fetchmany(500)
        finally:
            conn.fermer()
        if args.json:
            print(json.dumps({"columns": cols, "rows": [[r[c] for c in cols] for r in lignes]},
                             ensure_ascii=False, default=str, indent=2))
        else:
            print("\t".join(cols))
            for r in lignes:
                print("\t".join("" if r[c] is None else str(r[c]) for c in cols))
        return 0
    except (sqlite3.Error, ValueError) as e:
        print("démonstration : %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 1
    except Exception as e:  # noqa: BLE001 — erreur interne : dite, jamais une trace
        print("démonstration : erreur interne — %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
