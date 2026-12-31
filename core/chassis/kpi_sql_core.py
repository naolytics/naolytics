"""Les KPI écrits en SQL — le châssis (MANAGED par doctrine-core).

Les KPI des onglets sont des modules du dépôt (`bi/kpis/`) : commités,
versionnés et, s'ils font référence, rejoués contre leur chiffre calibré.
Tout chiffre n'a pas à passer par là — un décompte pour voir, une série de
contrôle, la table qu'un métier regarde cette semaine. Un compte peut donc
DÉFINIR un KPI par une requête de LECTURE, rangée dans la base méta
(`kpi_sql`) : jamais du Python en base — la requête est une donnée, le code
qui l'exécute est celui du châssis. Un KPI en SQL est proposé, signé, non
officiel, tant que le responsable de la BI ne l'a pas validé avec un
chiffre connu (`references_core`).

Trois règles font le moteur :

- la requête s'exécute sous le PROFIL que son AUTEUR avait en l'écrivant,
  rangé avec elle, jamais sous le badge de l'instance : un KPI ne lit rien
  que ce profil ne lise — changer le profil du compte, ou le fermer, ne le
  change pas ; un REVOKE sur ce profil, si ;
- elle se sert à un lecteur dont le profil PROUVE qu'il la lit
  (`Preuves` : `EXPLAIN <requête>` sous le profil du lecteur, gardé
  `TTL_PREUVE_S` secondes) : le chiffre, calculé sous le profil de
  l'auteur, ne va qu'à qui pourrait le requêter lui-même. Un KPI privé ne
  se sert qu'à son auteur — prouvé lui aussi : un profil qui a changé, ou
  perdu un droit, ne relit pas ce que l'ancien calculait (`visible`). Son
  auteur parti (compte fermé, ou qui n'existe plus), un KPI privé ne se
  sert plus à personne, et aucun superadmin ne le retire : le socle et le
  MCP ne laissent un superadmin retirer que ce qu'il lit. Une VUE ne se
  prouve sous aucun profil : la lire n'exige que `SELECT` sur elle, mais
  son `EXPLAIN` exige aussi `SHOW VIEW`, que `base_core` n'accorde à aucun
  profil (il laisserait lire la définition de la vue) — un KPI en SQL ne
  lit pas une vue, et le refus dit ce que la requête lit à sa place
  (`VUE_GESTE`) ;
- ce qui entre est CONTRÔLÉ avant d'être rangé (`ecrire`) : une lecture
  seule (`valider_requete` : SELECT ou WITH, une instruction, sans
  commentaire, fonction qui attend ni verrou, chaque table qualifiée
  `schema.table`, aucun schéma système), ni adresse ni secret
  (`doctrine_core.controler_texte`), puis un
  ESSAI sous le profil de l'auteur, qui vérifie la forme et la preuve : une
  requête qui ne tourne pas n'entre pas, ni celle qui lit une vue
  (`VUE_SANS_PREUVE`).

Une requête peut SUIVRE LA PÉRIODE du cockpit : elle porte alors les deux
paramètres nommés `:debut` et `:fin` — des dates AAAA-MM-JJ, `:debut`
inclus, `:fin` EXCLU (le premier jour du mois qui suit la fin de la
période) : `WHERE jour >= :debut AND jour < :fin`. Les deux ou aucun, aucun
autre, jamais entre apostrophes (`valider_requete`) ; ils se LIENT par le
pilote (`lier` : `%s` sous pymysql et la démonstration, `?` sous sqlite3),
jamais interpolés. Une requête qui les porte fait un KPI PÉRIODIQUE
(`periodique`, dérivé du texte : aucune colonne) ; ses bornes viennent de
l'appelant (`bornes`), et sans elles, les douze derniers mois pleins
(`bornes_du_jour`).

`kpi_sql` est en AJOUT SEUL : une définition ne se corrige pas, une
nouvelle version la remplace (`remplace_id`) ; un KPI ne s'efface pas, une
version `retire` le retire (`retirer`). La courante d'une clé est sa
dernière version, sauf retrait (`courants`, `definition`). La clé servie
est `sql_<cle>` : le registre interdit ce préfixe aux modules
(`registry_core.PREFIXE_RESERVE`), et un module qui la prendrait quand même
gagne (`recouverte`, comparée en minuscules : la collation de la base méta
ne distingue pas la casse). Le cache, l'historique, les notes et les vues
sont rangés par clé, et deux KPI sous la même s'y mêleraient : une clé
APPARTIENT donc à l'auteur de sa DERNIÈRE version, retrait compris — un
retrait par son auteur la lui garde, un retrait par un superadmin (la
modération) la lui donne. Personne d'autre n'y écrit, sauf un superadmin,
et seulement sur une version courante PARTAGÉE qu'il prouve lire, en le
disant (`remplacer`) : sa version, signée de lui, fait de lui l'auteur de
la clé (`ecrire`). L'historique et les notes d'une clé ne se servent
qu'avec la définition qui les a produits (`debut_de_la_definition`).

Stdlib uniquement : le pilote vient de l'appelant (`ouvrir_profil`,
`ouvrir` — `doctrine_core.ouvreur_de_profil` pour une instance). La table
se crée à la première ÉCRITURE (`db_core.meta_table`), en MySQL comme en
SQLite ; une lecture n'en crée jamais : une table absente se lit vide.
"""
import hashlib
import json
import math
import re
import sqlite3
import sys
import threading
import time
import unicodedata
from datetime import date, datetime, time as dtime, timedelta
from decimal import Decimal

from . import db_core, doctrine_core

# La forme d'un KPI en SQL → le type de carte que le cockpit sait rendre.
FORMES = {"valeur": "scalar", "serie": "line", "barres": "bar", "table": "table"}
# Qui le lit : son auteur seul, ou quiconque PROUVE la lecture de la requête
# sous son profil. `RETIRE` marque une version de retrait : elle ne s'écrit
# que par `retirer`.
PORTEES = ("prive", "partage")
RETIRE = "retire"
# Par où l'écriture arrive — c'est l'appelant qui la pose.
PORTES = ("web", "mcp", "cli", "demo")
PREFIXE = "sql_"
CLE_RX = r"^[a-z0-9][a-z0-9_]{1,55}$"   # clé servie : "sql_" + cle (60 caractères au plus)
MAX_LIGNES = 500
TTL_VALEUR_S = 6 * 3600        # une valeur calculée se sert six heures
REFROIDISSEMENT_S = 60         # un recalcul par clé et par minute, au plus
TTL_PREUVE_S = 300             # une preuve de lecture se garde cinq minutes
RESONDE_S = 30                 # une base qui n'a pas répondu se re-sonde après 30 s
TITRE_MAX, DESCRIPTION_MAX, UNITE_MAX, PROFIL_MAX = 190, 2000, 48, 32
# La colonne `unite` d'une table NEUVE : plus large que l'unité
# qu'une définition accepte (`UNITE_MAX`, validée à l'écriture — l'auteur
# est là pour la raccourcir, rien ne se coupe en silence). Une table déjà
# en place peut la tenir sur 48, et le châssis n'en altère aucune : la
# validation garde donc 48, la largeur des tables déjà créées.
UNITE_COLONNE = 96
# Une requête de KPI, pas un programme : 20 000 caractères, quelques
# centaines de lignes. La colonne (MEDIUMTEXT) en tiendrait bien plus.
REQUETE_MAX = 20000
# Les tables qu'un KPI lit, rangées avec sa version (`sources`) : au plus
# autant que les sources d'une entrée de la doctrine vivante.
SOURCES_MAX = doctrine_core.SOURCES_MAX
# Un KPI rend des agrégats : une cellule de texte au-delà de mille signes est
# coupée — le cache (MEDIUMTEXT) garde ses 500 lignes.
CELLULE_MAX = 1000
# Le message d'une erreur SQL rendu à l'auteur de la requête : court.
MESSAGE_COURT = 160
# Le plafond de la doctrine vivante (`doctrine_core.PLAFOND_VERSIONS_JOUR`) :
# versions de KPI écrites par compte et par jour (le jour civil de l'horloge
# du serveur), les retraits mis à part. Un plafond, pas un verrou.
PLAFOND_VERSIONS_JOUR = 50
# Le refus UNIQUE d'une clé qu'on ne peut pas prendre — privée d'un autre,
# partagée d'un autre, retirée par un autre ; et, pour un superadmin, le
# privé d'un autre, le partagé qu'il ne prouve pas lire, la clé retirée : il
# ne dit ni à qui elle est, ni ce qu'elle calcule, ni même lequel de ces
# cas c'est.
CLE_PRISE = "cle : déjà prise — à faire : choisis-en une autre"
# Un KPI proposé ne se fait pas passer pour un KPI officiel par son titre —
# un de ceux que son écrivain LIT : le comparer aux autres dirait qu'ils
# existent (`ecrire`, `titres_modules`).
TITRE_OFFICIEL = ("titre : un KPI officiel s'appelle déjà ainsi — à faire : un autre titre, qu'on "
                  "ne confonde pas avec le sien")
# Une requête qui lit une VUE : la cause et le geste, dits ICI une fois. L'essai
# (`VUE_SANS_PREUVE`), le KPI rangé (`KPI_SUR_UNE_VUE` : le socle ; le MCP par
# `sur_une_vue`) et la preuve d'une mesure (`doctrine_core.MESURE_SUR_UNE_VUE`)
# les reprennent. La cause est celle de la base (`_VUE_SANS_EXPLAIN`) :
# `base_core` n'accorde SHOW VIEW à aucun profil. Le geste est l'état où ce
# qui est refusé entre : la requête lit la table où l'ETL matérialise la vue,
# dans le schéma du même niveau de droits qu'elle — qui lisait la vue lit la
# table, et rien de plus ; la vue elle-même, seul un module de bi/kpis/ la
# lit (ses SOURCES se prouvent par une lecture vide, `visibilite_core.eprouver`,
# sans EXPLAIN). Jamais ses tables de base : en reprendre le périmètre
# recopierait les exclusions de la vue dans chaque requête.
VUE_CAUSE = ("rien ne permet de vérifier qu'un profil a le droit de lire une vue (il faudrait le "
             "droit SHOW VIEW, qu'aucun profil n'a, et la lecture de ses tables de base)")
VUE_GESTE = ("lire une table à la place : l'ETL y copie le contenu de la vue, dans le schéma du "
             "même niveau de droits (méthode § 4, règle 6 : le niveau de droits d'une donnée "
             "décide de son schéma) ; seul un module de bi/kpis/ peut lire la vue elle-même")


def sur_une_vue(tete, suite="", fin=""):
    """Le refus d'une requête qui lit une vue : `tete` (le champ refusé en
    tête, puis ce qui lit la vue), la cause (`VUE_CAUSE`), `suite` (ce que
    le refus en conclut), le geste (`VUE_GESTE`), `fin` (qui le fait, pour un
    KPI déjà rangé) — un seul « — à faire : »."""
    return "%s, et %s%s — à faire : %s%s" % (tete, VUE_CAUSE, suite, VUE_GESTE, fin)


# Le refus de l'essai d'une requête qui lit une vue (`_vue_sans_preuve`).
VUE_SANS_PREUVE = sur_une_vue("requete : elle lit une vue",
                              " : ce KPI ne s'afficherait pour personne, toi compris")
# Le KPI rangé dont la requête lit une vue (`Preuves.vue_sans_preuve`) : ce
# qu'il en reste à faire, et le refus du socle, sans nommer ni la vue ni ses
# tables — le cockpit le reconnaît à son début (`REFUS_SQL_VUE` de core.js).
KPI_SUR_UNE_VUE_SUITE = " : il ne s'affiche pour personne, son auteur compris"
KPI_SUR_UNE_VUE_FIN = (" ; son auteur réécrit ensuite le KPI avec cette table, sous la même clé, "
                       "ou le retire")
KPI_SUR_UNE_VUE = sur_une_vue("KPI indisponible : sa requête lit une vue", KPI_SUR_UNE_VUE_SUITE,
                              KPI_SUR_UNE_VUE_FIN)
# `debut_de_la_definition` lit les versions d'une clé par pages de
# `PAGE_VERSIONS`, `VERSIONS_LUES_MAX` au plus : une suite plus longue ne se
# remonte pas jusqu'à son début — la date de la version courante en tient
# lieu (échec fermé : moins de notes servies, jamais celles d'une autre
# définition). Une version porte jusqu'à 20 000 caractères de requête.
PAGE_VERSIONS = 20
VERSIONS_LUES_MAX = 100


class RemplacementNonDit(ValueError):
    """Un superadmin écrit sous la clé d'un AUTRE — sa version courante,
    partagée, qu'il prouve lire — sans le dire (`remplacer`) : rien n'est
    écrit ; le socle en fait un 409, le MCP un refus. Sa version
    remplacerait celle d'un autre, sous sa signature, et la clé deviendrait
    la sienne : cela se dit, cela ne s'infère pas. `version` : la version
    courante (`id`, `auteur`), celle qu'il remplacerait — il la lit."""

    def __init__(self, version):
        self.version = version
        super().__init__(
            "remplacer : sql_%s est déjà la version n° %s de %s, partagée — à faire : pour la "
            "remplacer et en devenir l'auteur, redemande avec remplacer = true ; sinon, choisis "
            "une autre clé"
            % (version.get("cle"), version.get("id"), doctrine_core.libelle_auteur(version)))


class PreuveImpossible(RuntimeError):
    """La preuve de lecture d'un superadmin qui écrirait sous la clé d'un
    AUTRE ne se fait pas (la connexion de son profil ne s'ouvre pas, la base
    ne répond pas) : rien n'est écrit — une version ne remplace pas à
    l'aveugle celle qu'on ne sait pas lire. Pas une ValueError : aucun champ
    n'est en faute ; le socle en fait un 503, le MCP un refus. `detail` :
    l'erreur de la sonde (« Classe: message »), pour le journal du serveur ;
    le message n'en porte que la classe."""

    def __init__(self, detail=None):
        self.detail = detail or None
        classe = str(detail or "").split(":", 1)[0].strip() or "erreur"
        super().__init__(
            "cle : impossible de vérifier pour l'instant que tu as accès à sa version courante "
            "(%s), rien n'est enregistré — à faire : réessaie dans quelques minutes ; si cela "
            "dure, signale-le à la personne qui maintient l'installation" % classe)


class VersionChangee(ValueError):
    """La dernière version d'une clé a changé entre le jugement et
    l'écriture — pendant l'essai d'`ecrire`, ou depuis la lecture de qui
    `retirer` (`attendue`) : une autre version, un retrait. Rien n'est écrit
    ni retiré ; le message ne dit rien de l'autre version (ni son auteur, ni
    sa portée). Une ValueError : le socle en fait un 409 (attrapée avant
    les refus de champ), le MCP un refus. `retrait` : le refus d'un
    retrait."""

    def __init__(self, cle, retrait=False):
        self.cle = cle
        if retrait:
            texte = ("cle : sql_%s a changé depuis que tu l'as lue (une autre version, un "
                     "retrait), rien n'est retiré — à faire : relis-la, puis recommence" % cle)
        else:
            texte = ("cle : sql_%s a changé pendant l'essai (une autre version, un retrait), rien "
                     "n'est enregistré — à faire : relis-la, puis recommence" % cle)
        super().__init__(texte)


# `kpi_sql` : AJOUT SEUL. `profil` est celui de l'auteur quand il a écrit —
# le profil sous lequel la requête s'exécute ; `sources`, les tables qu'elle
# lit (JSON d'une liste, dans du TEXT) ; `remplace_id`, la version courante
# qu'elle remplaçait (ou retire).
DDL = {
    "mysql": [
        """
        CREATE TABLE IF NOT EXISTS {t} (
          `id`          BIGINT       NOT NULL AUTO_INCREMENT,
          `cree_le`     DATETIME     NOT NULL,
          `cle`         VARCHAR(56)  NOT NULL,
          `titre`       VARCHAR(190) NOT NULL,
          `description` TEXT         NULL,
          `requete`     MEDIUMTEXT   NOT NULL,
          `forme`       VARCHAR(16)  NOT NULL,
          `unite`       VARCHAR(96)  NULL,
          `portee`      VARCHAR(16)  NOT NULL,
          `auteur_id`   INT          NULL,
          `auteur`      VARCHAR(190) NOT NULL,
          `profil`      VARCHAR(32)  NOT NULL,
          `sources`     TEXT         NULL,
          `porte`       VARCHAR(16)  NOT NULL,
          `remplace_id` BIGINT       NULL,
          PRIMARY KEY (`id`),
          KEY `par_cle` (`cle`, `id`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
    ],
    "sqlite": [
        """
        CREATE TABLE IF NOT EXISTS {t} (
          id          INTEGER PRIMARY KEY AUTOINCREMENT,
          cree_le     TEXT NOT NULL,
          cle         TEXT NOT NULL,
          titre       TEXT NOT NULL,
          description TEXT NULL,
          requete     TEXT NOT NULL,
          forme       TEXT NOT NULL,
          unite       TEXT NULL,
          portee      TEXT NOT NULL,
          auteur_id   INTEGER NULL,
          auteur      TEXT NOT NULL,
          profil      TEXT NOT NULL,
          sources     TEXT NULL,
          porte       TEXT NOT NULL,
          remplace_id INTEGER NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS {t}_par_cle ON {t} (cle, id)",
    ],
}

_CLE = re.compile(CLE_RX)
_SERVIE = re.compile(r"sql_([a-z0-9][a-z0-9_]{1,55})")
# Les seuls paramètres nommés qu'une requête porte : les bornes de
# la période, liées par le pilote. Une date AAAA-MM-JJ, `\Z` et pas `$` : un
# saut de ligne final ne passe pas pour une date.
PARAMETRES = ("debut", "fin")
_JOUR = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
# `:debut` ou `:fin` dans un littéral de chaîne : le pilote n'y lie rien.
_PARAMETRE_DANS_UNE_CHAINE = re.compile(r":(?:debut|fin)(?![A-Za-z0-9_$])", re.I)


# ── outillage (famille A) ───────────────────────────────────────────────────

def _t(meta_db=None, dialect="mysql"):
    return db_core.meta_table("kpi_sql", dialect=dialect, meta_db=meta_db)


_ph = db_core.ph


_exec = db_core.executer


def _fermer(objet):
    if objet is not None:
        try:
            objet.close()
        except Exception:  # noqa: BLE001
            pass


_table_absente = db_core.table_absente


def assurer_schema(conn_factory, meta_db=None, dialect="mysql"):
    """Crée `kpi_sql` si elle manque — seules les ÉCRITURES l'appellent
    (`ecrire`, `retirer`) : une lecture lit une table absente comme vide."""
    t = _t(meta_db, dialect)
    for stmt in DDL[dialect]:
        db_core.creer_table(conn_factory, stmt.format(t=t))


def _dt(v):
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    return str(v)[:19] if v else None


def _lire_dt(v):
    if isinstance(v, datetime):
        return v.replace(tzinfo=None)
    try:
        return datetime.strptime(str(v)[:19], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return None


def _entier(v):
    if v is None or isinstance(v, bool):
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _liste(v):
    """Les sources rangées (un JSON de liste) ; illisible → `["!difforme"]`."""
    if v is None or v == "":
        return []
    try:
        x = json.loads(v) if isinstance(v, (str, bytes)) else v
    except ValueError:
        return ["!difforme"]
    if not isinstance(x, list):
        return ["!difforme"]
    return [str(s) for s in x if s is not None]


# ── la clé ──────────────────────────────────────────────────────────────────

def cle_de(key):
    """La clé servie (`sql_ca_mensuel`) → la clé du KPI (`ca_mensuel`) ;
    None si ce n'est pas la clé servie d'un KPI en SQL. Au mot près : une
    URL ne se devine pas."""
    m = _SERVIE.fullmatch(key) if isinstance(key, str) else None
    if m is None or m.group(1).startswith(PREFIXE):
        return None
    return m.group(1)


def _modules(cles_modules):
    """Les clés des modules du dépôt, en MINUSCULES : la base méta range
    le cache, l'historique et les notes sous une collation qui ne distingue
    pas la casse (`utf8mb4_unicode_ci`) — `SQL_CA` et `sql_ca` y sont la
    même clé. Une clé qui n'est pas un texte ne recouvre rien."""
    return {c.lower() for c in (cles_modules or ()) if isinstance(c, str)}


def recouverte(key, cles_modules):
    """La clé servie `key` (`sql_<cle>`) est-elle celle d'un module du
    dépôt, à la casse près ? Le module gagne : un KPI en SQL qu'il recouvre
    n'est servi à personne (`courants`, et le socle et le MCP pour la
    valeur)."""
    return isinstance(key, str) and key.lower() in _modules(cles_modules)


def _cle_valide(valeur):
    """La clé d'une ÉCRITURE : blancs retirés, minuscules imposées, sans le
    préfixe — sinon ValueError, qui ne recopie jamais la valeur."""
    c = valeur.strip().lower() if isinstance(valeur, str) else ""
    if not c:
        raise ValueError("cle : vide — à faire : un nom court en minuscules (ex. ca_mensuel) ; la "
                         "clé affichée sera sql_<cle>")
    if c.startswith(PREFIXE):
        raise ValueError("cle : sans le préfixe sql_ — à faire : écris ca_mensuel ; le préfixe "
                         "s'ajoute tout seul (sql_ca_mensuel)")
    if not _CLE.fullmatch(c):
        raise ValueError("cle : forme invalide — à faire : 2 à 56 caractères, des minuscules sans "
                         "accent, des chiffres et _, en commençant par une lettre ou un chiffre "
                         "(ex. ca_mensuel)")
    return c


def _cle_lue(valeur):
    """La clé d'une LECTURE ou d'un retrait : la clé (`ca_mensuel`) ou la
    clé servie (`sql_ca_mensuel`) ; sinon ValueError."""
    c = valeur.strip().lower() if isinstance(valeur, str) else ""
    if c.startswith(PREFIXE) and _CLE.fullmatch(c[len(PREFIXE):]):
        c = c[len(PREFIXE):]
    if not _CLE.fullmatch(c):
        raise ValueError("cle : forme invalide — à faire : la clé du KPI, avec ou sans son préfixe "
                         "(ca_mensuel ou sql_ca_mensuel)")
    return c


# ── la période : :debut et :fin, liés par le pilote ──────────────────────
#
# Le découpage est celui de la lecture (`doctrine_core.morceaux_sql`) : ses
# morceaux se suivent sans trou, et leur suite redonne la requête au
# caractère près. Un paramètre nommé est un « : »
# collé à un mot ou à un nombre, HORS d'une chaîne et d'un identifiant
# entre backticks : `:=` (l'affectation de MySQL) n'en est pas un, `': debut'`
# non plus.

def _nommes(morceaux):
    """[(indice du « : », nom)] — chaque paramètre nommé, dans l'ordre."""
    out = []
    for i, (nature, texte) in enumerate(morceaux):
        if (nature == "autre" and texte == ":" and i + 1 < len(morceaux)
                and morceaux[i + 1][0] in ("mot", "nombre")):
            out.append((i, morceaux[i + 1][1]))
    return out


def parametres(sql):
    """Les paramètres nommés que la requête porte, dans l'ordre et avec leurs
    répétitions (`["debut", "fin"]`), hors chaînes et hors backticks. Ne
    lève jamais : un texte qui n'en porte pas rend []."""
    return [nom for _, nom in _nommes(list(doctrine_core.morceaux_sql(
        sql if isinstance(sql, str) else "")))]


def periodique(defn_ou_requete):
    """Ce KPI suit-il la période ? Vrai si sa requête (la définition, ou le
    texte) porte `:debut` et `:fin` — dérivé du texte, jamais d'une colonne.
    Une requête qui porterait un autre paramètre ne l'est pas (et ne passe
    pas `valider_requete`)."""
    requete = (defn_ou_requete.get("requete") if isinstance(defn_ou_requete, dict)
               else defn_ou_requete)
    noms = set(parametres(requete))
    return noms == set(PARAMETRES)


def _valider_parametres(jetons, q, chaines=True):
    """Les paramètres nommés d'une requête (`valider_requete`) : `:debut` et
    `:fin`, les deux ou aucun, en minuscules ; aucun autre ; jamais dans un
    littéral de chaîne, où le pilote ne lie rien — `'…:debut…'` resterait
    le texte « :debut », et la requête tournerait sur autre chose que la
    période (`chaines` : ce dernier refus, qui garde l'AUTEUR d'une
    méprise, ne se rejoue pas au calcul d'une requête déjà rangée — rien ne
    s'y lie). ValueError « requete : … », qui ne recopie ni la requête ni le
    nom refusé."""
    if chaines and any(j[0] == "chaine" and _PARAMETRE_DANS_UNE_CHAINE.search(j[1])
                       for j in jetons):
        raise ValueError("requete : :debut ou :fin dans une chaîne entre apostrophes — à faire : "
                         "écris-les sans apostrophes (jour >= :debut AND jour < :fin) : à "
                         "l'intérieur d'une chaîne, rien n'est remplacé")
    noms = parametres(q)
    if any(n not in PARAMETRES for n in noms):
        raise ValueError("requete : un paramètre nommé autre que :debut et :fin — à faire : la "
                         "période s'écrit avec :debut et :fin seulement, en minuscules ; toute "
                         "autre valeur s'écrit dans la requête")
    if noms and set(noms) != set(PARAMETRES):
        raise ValueError("requete : :debut sans :fin, ou :fin sans :debut — à faire : les deux, ou "
                         "aucun des deux (jour >= :debut AND jour < :fin, la fin exclue)")


def _jour(valeur):
    """Une borne liée : une date AAAA-MM-JJ qui existe — sinon ValueError,
    sans la recopier."""
    if not (isinstance(valeur, str) and _JOUR.match(valeur)):
        raise ValueError("bornes : deux dates AAAA-MM-JJ — à faire : :debut (inclus) puis :fin "
                         "(exclue)")
    try:
        datetime.strptime(valeur, "%Y-%m-%d")
    except ValueError:
        raise ValueError("bornes : une date qui n'existe pas — à faire : deux dates AAAA-MM-JJ "
                         "du calendrier") from None
    return valeur


def bornes_valides(bornes):
    """(:debut, :fin) — deux dates AAAA-MM-JJ, la première AVANT la seconde
    (la fin est exclue : une période vide ne se calcule pas) ; sinon
    ValueError « bornes : … »."""
    try:
        debut, fin = bornes
    except (TypeError, ValueError):
        raise ValueError("bornes : deux dates AAAA-MM-JJ — à faire : :debut (inclus) puis :fin "
                         "(exclue)") from None
    debut, fin = _jour(debut), _jour(fin)
    if not debut < fin:
        raise ValueError("bornes : :debut doit précéder :fin — à faire : le premier jour de la "
                         "période, puis le lendemain de son dernier jour")
    return debut, fin


def bornes_du_jour(aujourdhui=None):
    """(:debut, :fin) quand l'appelant n'en donne pas : les douze derniers
    mois PLEINS — le raccourci par défaut d'un calendrier qui n'en déclare
    pas (`periode_core.DEFAUT`) —, à la date du processus, par la règle du
    gabarit (la veille est le dernier jour plein ; son mois n'est plein que
    si elle le finissait). Le socle et le MCP passent, eux, les bornes du
    raccourci par défaut de l'instance (`periode_core.bornes_defaut`)."""
    veille = (aujourdhui or date.today()) - timedelta(days=1)
    lendemain = veille + timedelta(days=1)
    fin = lendemain if lendemain.day == 1 else date(veille.year, veille.month, 1)
    return date(fin.year - 1, fin.month, 1).isoformat(), fin.isoformat()


def _style(conn):
    """Les marqueurs du pilote de `conn` : « qmark » (`?`, sqlite3), sinon
    « format » (`%s` : pymysql, la démonstration, qui parle comme lui). Un
    `paramstyle` posé sur la connexion fait foi, puis celui du module de son
    pilote (DB-API)."""
    style = getattr(conn, "paramstyle", None)
    if style is None:
        module = sys.modules.get((type(conn).__module__ or "").split(".")[0])
        style = getattr(module, "paramstyle", None)
    return "qmark" if style == "qmark" else "format"


def lier(sql, bornes, style="format"):
    """→ (la requête aux marqueurs du pilote, les valeurs) : chaque `:debut`
    et chaque `:fin` remplacé par un marqueur positionnel — `?` (« qmark »)
    ou `%s` (« format ») —, sa valeur ajoutée à la suite, dans l'ordre ; rien
    d'autre ne change, sauf, en « format », chaque `%` doublé — pymysql
    formate la requête ENTIÈRE dès qu'elle a des valeurs : `LIKE 'a%'`
    garde son sens, et l'auteur écrit `%` comme dans sa console. Les valeurs
    ne touchent jamais le texte. ValueError pour des bornes qui ne sont pas
    deux dates (`bornes_valides`) ou un autre paramètre nommé."""
    debut, fin = bornes_valides(bornes)
    valeurs = {"debut": debut, "fin": fin}
    morceaux = list(doctrine_core.morceaux_sql(sql or ""))
    nommes = dict(_nommes(morceaux))
    out, params, i = [], [], 0
    while i < len(morceaux):
        if i in nommes:
            nom = nommes[i]
            if nom not in valeurs:
                raise ValueError("requete : un paramètre nommé autre que :debut et :fin — à faire : "
                                 "la période s'écrit avec :debut et :fin seulement")
            out.append("?" if style == "qmark" else "%s")
            params.append(valeurs[nom])
            i += 2
            continue
        texte = morceaux[i][1]
        out.append(texte.replace("%", "%%") if style == "format" else texte)
        i += 1
    return "".join(out), tuple(params)


def _executer_lie(cur, sql, bornes, conn, prefixe=""):
    """`cur.execute` de la requête — liée par le pilote quand elle suit la
    période (sans bornes : `bornes_du_jour`), TELLE QUELLE sinon et sans
    valeurs (le pilote ne la formate pas : un `%` y reste un `%`)."""
    if periodique(sql):
        q, params = lier(sql, bornes or bornes_du_jour(), _style(conn))
        cur.execute(prefixe + q, params)
    else:
        cur.execute(prefixe + sql)


# ── la requête : une lecture, bornée par ce qu'elle nomme ───────────────────
#
# La règle est celle de la mesure de la doctrine vivante
# (`doctrine_core.lecture_bornee`) : le même découpage, les mêmes refus.

def valider_requete(sql, chaines=True):
    """La requête d'un KPI, nettoyée (blancs autour, un `;` final retirés),
    ou ValueError « requete : … » — qui ne recopie jamais la requête : au
    plus `REQUETE_MAX` caractères, puis la lecture bornée de la doctrine
    vivante, la règle de la mesure (`doctrine_core.lecture_bornee` : ce qui
    se relit est ce qui s'exécute, une lecture d'une seule instruction, ni
    fonction qui attend ni verrou, chaque table qualifiée, rien qui cache une
    table au relevé, aucun schéma système), et `SOURCES_MAX` tables au plus.
    La preuve de lecture (EXPLAIN) porte sur la requête entière ; ces gardes tiennent la
    relecture humaine : les sources déclarées sont TOUT ce qu'elle lit. Ses
    paramètres nommés : `:debut` et `:fin`, les deux ou aucun, jamais dans
    une chaîne (`_valider_parametres` ; `chaines=False`, au calcul d'une
    requête rangée, ne rejoue pas ce dernier refus : une requête écrite
    avant lui se calcule toujours)."""
    q = sql.strip() if isinstance(sql, str) else ""
    if not q:
        raise ValueError("requete : vide — à faire : la requête SELECT qui calcule le KPI")
    if len(q) > REQUETE_MAX:
        raise ValueError("requete : %d caractères, %d au plus — à faire : un KPI rend un agrégat ; "
                         "une requête plus longue va dans un module (bi/kpis/)"
                         % (len(q), REQUETE_MAX))
    q, jetons, tables = doctrine_core.lecture_bornee(q, "requete")
    _valider_parametres(jetons, q, chaines)
    if len(tables) > SOURCES_MAX:
        raise ValueError("requete : elle lit %d tables, %d au plus — à faire : un KPI plus simple, "
                         "ou un module (bi/kpis/)" % (len(tables), SOURCES_MAX))
    return q


def tables_lues(sql):
    """L'ensemble des tables `schema.table` (minuscules) qu'une requête nomme
    après FROM ou JOIN — la lecture de `doctrine_core.tables_lues`, sans
    exécuter ni jamais lever (un texte illisible ne nomme rien)."""
    return set(doctrine_core.tables_lues(sql))


# ── la forme : ce que le cockpit reçoit ─────────────────────────────────────

def _forme_valide(valeur):
    f = valeur.strip().lower() if isinstance(valeur, str) else ""
    if f not in FORMES:
        raise ValueError("forme : inconnue ou absente — à faire : une de %s" % ", ".join(FORMES))
    return f


def _decimal(v):
    if not v.is_finite():
        return None
    entier = v.to_integral_value()
    return int(entier) if v == entier else float(v)


def _nombre(v):
    """Un nombre servi (int ou float), None pour NULL ; ValueError sinon."""
    if v is None:
        return None
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, Decimal):
        return _decimal(v)
    raise ValueError("pas un nombre")


def _borne(texte):
    return texte if len(texte) <= CELLULE_MAX else texte[:CELLULE_MAX - 1] + "…"


def _duree(td):
    """Une durée (une colonne TIME sous pymysql) → `[-]HH:MM:SS`."""
    s = int(td.total_seconds())
    signe, s = ("-" if s < 0 else ""), abs(s)
    return "%s%02d:%02d:%02d" % (signe, s // 3600, s % 3600 // 60, s % 60)


def _cellule(v):
    """Une valeur de la base → ce que JSON porte : Decimal → int/float,
    date et heure → texte, octets → texte (ou hexadécimal), NaN → None."""
    if v is None or isinstance(v, (bool, int, float, Decimal)):
        return _nombre(v)
    if isinstance(v, str):
        return _borne(v)
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, dtime):
        return v.isoformat()
    if isinstance(v, timedelta):
        return _duree(v)
    if isinstance(v, (bytes, bytearray, memoryview)):
        brut = bytes(v)
        try:
            return _borne(brut.decode("utf-8"))
        except UnicodeDecodeError:
            return _borne("0x" + brut.hex())
    return _borne(str(v))


def _valeurs(ligne, colonnes):
    """Une ligne (dictionnaire du DictCursor, tuple, `sqlite3.Row`) → la
    liste de ses valeurs, dans l'ordre des colonnes."""
    if isinstance(ligne, dict):
        return [ligne.get(c) for c in colonnes]
    vals = list(ligne)
    if len(vals) < len(colonnes):
        vals.extend([None] * (len(colonnes) - len(vals)))
    return vals[:len(colonnes)]


def mettre_en_forme(colonnes, lignes, forme, unite=None):
    """Les colonnes et les lignes d'une requête → la charge d'une carte :

    - `valeur` : `{"value", "unit"}` — la 1re colonne de la 1re ligne,
      numérique (NULL : None) ;
    - `serie` et `barres` : `{"labels": [1re colonne], "series": [{"name":
      colonne, "values": [...]}]}` — une série par colonne suivante, chacune
      numérique ;
    - `table` : `{"columns", "rows"}`.

    Decimal → int ou float, date et datetime → texte. ValueError
    « forme : … » quand les lignes ne portent pas la forme — elle nomme la
    colonne et la ligne par leur rang, jamais par une valeur."""
    forme = _forme_valide(forme)
    colonnes = [str(c) for c in (colonnes or ())]
    if not colonnes:
        raise ValueError("forme : la requête ne rend aucune colonne — à faire : un SELECT qui "
                         "rend au moins une colonne")
    vues = {}
    for i, c in enumerate(colonnes, 1):
        if c in vues:
            raise ValueError("forme : les colonnes n° %d et n° %d ont le même nom — à faire : "
                             "donne-leur deux noms différents (AS)" % (vues[c], i))
        vues[c] = i
    lignes = [_valeurs(ligne, colonnes) for ligne in (lignes or ())]
    if forme == "valeur":
        if not lignes:
            raise ValueError("forme : une valeur demande une ligne, et la requête n'en rend aucune "
                             "— à faire : un agrégat (COUNT, SUM, AVG…), qui en rend toujours une")
        try:
            valeur = _nombre(lignes[0][0])
        except ValueError:
            raise ValueError("forme : la valeur (1re colonne de la 1re ligne) n'est pas un nombre "
                             "— à faire : une requête qui rend un nombre en première colonne "
                             "(COUNT, SUM…), ou la forme table") from None
        return {"value": valeur, "unit": unite or None}
    if forme in ("serie", "barres"):
        if len(colonnes) < 2:
            raise ValueError("forme : une série demande au moins deux colonnes — à faire : les "
                             "libellés d'abord, puis une colonne numérique par série")
        series = []
        for k in range(1, len(colonnes)):
            valeurs = []
            for n, ligne in enumerate(lignes, 1):
                try:
                    valeurs.append(_nombre(ligne[k]))
                except ValueError:
                    raise ValueError("forme : la colonne n° %d n'est pas numérique (ligne n° %d) — "
                                     "à faire : après la colonne des libellés, des nombres "
                                     "seulement ; ou la forme table" % (k + 1, n)) from None
            series.append({"name": colonnes[k], "values": valeurs})
        return {"labels": [_cellule(ligne[0]) for ligne in lignes], "series": series}
    return {"columns": colonnes, "rows": [[_cellule(v) for v in ligne] for ligne in lignes]}


def _lire(conn, sql, bornes=None):
    """(colonnes, lignes, tronqué) : la requête exécutée TELLE QUELLE, sans
    paramètres (le pilote ne la formate pas : un `%` y reste un `%`) — ou,
    quand elle suit la période, liée par le pilote sur `bornes` (`lier` ;
    sans bornes, `bornes_du_jour`) —, et le début de son résultat, lu ligne à
    ligne : au plus `MAX_LIGNES` lignes (`doctrine_core.lire_en_flux`, qui
    ferme la connexion quand il en reste)."""
    try:
        return doctrine_core.lire_en_flux(
            conn, lambda cur: _executer_lie(cur, sql, bornes, conn), MAX_LIGNES)
    except doctrine_core.LigneTropLongue as e:
        raise ValueError("requete : %s" % e) from None


def _charge(colonnes, lignes, tronque, forme, unite):
    charge = mettre_en_forme(colonnes, lignes, forme, unite)
    if tronque and forme != "valeur":
        charge["truncated"] = True
    return charge


def executer(conn, sql, forme, unite=None, bornes=None):
    """La charge de la requête `sql` sous la connexion `conn` (celle d'un
    profil) : `mettre_en_forme` sur ses `MAX_LIGNES` premières lignes, et
    `"truncated": true` au-delà (une valeur n'a qu'une ligne). Une requête
    qui suit la période se lie sur `bornes` (:debut, :fin — des dates
    AAAA-MM-JJ, la fin exclue ; sans elles, `bornes_du_jour`). La connexion ne
    sert plus après un résultat tronqué (`_lire`). La requête n'est pas
    revalidée ici : on l'a validée en l'écrivant (`calculer` la revalide avant
    de l'exécuter)."""
    forme = _forme_valide(forme)
    colonnes, lignes, tronque = _lire(conn, sql, bornes)
    return _charge(colonnes, lignes, tronque, forme, unite)


# ── ce que dit une erreur de la base ────────────────────────────────────────

# Les codes d'un serveur qui n'a PAS jugé la requête : trop de connexions,
# arrêt, hôte refusé, paquet perdu ou coupé, verrou, instruction interrompue (délai).
# Tout autre code de 1000 à 1999 et au-delà de 3000 est un VERDICT : la base
# a lu la requête et la refuse (un droit, une table, une colonne, la
# syntaxe). Les codes de 2000 à 2999 sont ceux du client : le transport.
_SANS_VERDICT = frozenset((1040, 1041, 1042, 1043, 1053, 1077, 1129, 1130, 1152, 1153, 1154,
                           1155, 1156, 1157, 1158, 1159, 1160, 1161, 1184, 1203, 1205, 1213, 1226,
                           1317, 1927, 1969, 3024, 4031))
_PANNE_TEXTE = ("locked", "busy", "unable to open", "disk i/o", "interrupted", "timed out",
                "timeout", "gone away", "lost connection", "can't connect", "connection refused",
                "broken pipe")
_REFUS_TEXTE = ("denied", "prohibited", "not authorized", "no such table", "no such column",
                "doesn't exist", "does not exist", "syntax error", "unknown column",
                "unknown table")


_DELAI = frozenset((1969, 3024))        # MariaDB max_statement_time, MySQL max_execution_time
# Une table d'un autre serveur (FEDERATED) ne se lit pas : il ne répond pas, il
# refuse, ou son adresse ne vaut plus. Le message le nomme, et son utilisateur.
_AUTRE_SERVEUR = frozenset((1296, 1297, 1429, 1430, 1431, 1432, 1433, 1477))


def _code(e):
    """Le code d'une erreur de MySQL, ou None."""
    code = (getattr(e, "args", None) or (None,))[0]
    return code if isinstance(code, int) and not isinstance(code, bool) else None


def _delai_depasse(e):
    """L'instruction a dépassé le temps permis (la borne de la session, ou
    le délai de lecture du pilote) : pour un essai, c'est la requête qui
    est trop lourde, pas la base qui est tombée. En démonstration, sqlite dit
    « interrupted » (`demo_core.connexion_console`)."""
    texte = str(e).lower()
    return (_code(e) in _DELAI or "timed out" in texte
            or isinstance(e, sqlite3.Error) and "interrupted" in texte)


def _verdict(e):
    """False : la base a répondu, et refuse la requête (un droit, une table,
    une colonne, la syntaxe — l'autorisateur de la démonstration compris) ;
    None : pas de verdict (le transport, un délai, une interruption, ou une
    erreur qu'on ne sait pas lire)."""
    if isinstance(e, OSError):
        return None
    code = _code(e)
    if code is not None:
        if code < 1000 or 2000 <= code < 3000 or code in _SANS_VERDICT:
            return None
        return False
    # Le refus d'abord : « no such column: timeout » est un refus, pas un délai.
    texte = str(e).lower()
    if any(m in texte for m in _REFUS_TEXTE):
        return False
    if any(m in texte for m in _PANNE_TEXTE):
        return None
    return False if isinstance(e, sqlite3.Error) else None


def _a_corriger(e):
    """Vrai si la base refuse la requête pour une raison que son auteur peut
    corriger : le message court de la base l'aide. Une table d'un autre serveur
    qui ne se lit pas n'en est pas une. Un DROIT se juge par `_verdict`, jamais
    ici : quelle qu'en soit la raison, le profil ne lit pas cette table."""
    return (isinstance(e, doctrine_core.LigneTropLongue)
            or _verdict(e) is False and _code(e) not in _AUTRE_SERVEUR)


# `'utilisateur'@'hôte'` d'un refus MySQL, et une adresse IP : l'auteur n'en
# a pas besoin pour corriger sa requête.
_UTILISATEUR_RX = re.compile(r"'[^'\s]*'@'[^'\s]*'")
_IP_RX = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
# Le renvoi au manuel d'une erreur de syntaxe : il prendrait la place de l'endroit fautif.
_MANUEL_RX = re.compile(r"; check the manual that corresponds to your .{1,40} server version for "
                        r"the right syntax to use")


def _message_court(e, requete=None):
    """Le message d'une erreur SQL, pour l'auteur de la requête : une ligne
    de `MESSAGE_COURT` signes au plus, l'utilisateur SQL et son hôte
    masqués, la requête jamais recopiée en entier (un « near '…' » de MySQL
    la cite) ; rien s'il porte une adresse ou un secret."""
    args = getattr(e, "args", None) or ()
    if len(args) >= 2 and isinstance(args[0], int) and isinstance(args[1], str):
        texte = args[1]                  # pymysql : (code, message)
    else:
        texte = str(e)
    texte = _MANUEL_RX.sub("", " ".join(texte.split()))
    texte = _UTILISATEUR_RX.sub("'…'@'…'", texte)
    texte = _IP_RX.sub("…", texte)
    q = " ".join((requete or "").split())
    if q and q in texte:
        texte = texte.replace(q, "…")
    if len(texte) > MESSAGE_COURT:
        texte = texte[:MESSAGE_COURT - 1].rstrip() + "…"
    try:
        doctrine_core.controler_texte(texte, "requete")
    except ValueError:
        return ""
    return texte


def _refus_essai(e, requete, a_l_ouverture):
    """Le refus d'un essai qui n'a pas tourné, au format du contrat :
    « requete : elle ne tourne pas avec tes droits (<Classe>: <message
    court>) ». Le message court ne descend que pour un refus de la base, que
    l'auteur corrige ; une connexion qui ne s'ouvre pas, une requête trop
    lente ou une base qui ne répond pas se disent par leur classe — le détail
    (hôte, variable) reste à l'exception chaînée, pour le journal du
    serveur."""
    classe = type(e).__name__
    if a_l_ouverture:
        return ("requete : la connexion de ton profil ne s'ouvre pas sur ce serveur (%s) — à "
                "faire : signale-le à la personne qui maintient l'installation, puis "
                "réessaie" % classe)
    if _delai_depasse(e):
        return ("requete : elle a dépassé le temps permis (%s) — à faire : allège-la (un filtre "
                "sur les dates, un agrégat), ou fais-en un module (bi/kpis/)" % classe)
    if _a_corriger(e):
        court = _message_court(e, requete)
        return ("requete : elle ne tourne pas avec tes droits (%s) — à faire : corrige-la ; chaque "
                "table s'écrit schema.table, et ton profil doit pouvoir la lire"
                % ("%s: %s" % (classe, court) if court else classe))
    return ("requete : la base n'a pas répondu (%s) — à faire : réessaie dans un moment, et si ça "
            "dure, signale-le à la personne qui maintient l'installation" % classe)


def erreur_de_lecture(e, requete=None, ouverte=True):
    """Ce que dit l'échec `e` d'une lecture LIBRE (`read_sql`, la console SQL)
    à qui l'a écrite. Un refus de la base (la syntaxe, une table, un droit) se
    corrige : son message court suit (`_message_court`). Le reste se dit par
    la classe de l'erreur : son message peut porter une adresse ou un
    utilisateur SQL, qui restent au journal du serveur. `ouverte` faux : la
    connexion du profil ne s'est pas ouverte."""
    classe = type(e).__name__
    if isinstance(e, doctrine_core.LigneTropLongue):
        return str(e)
    if not ouverte:
        return ("la connexion du profil ne s'ouvre pas sur ce serveur (%s) — à faire : le "
                "signaler à la personne qui maintient l'installation" % classe)
    if _delai_depasse(e):
        return ("la requête a dépassé le temps permis (%s) — à faire : l'alléger (un filtre sur "
                "les dates, un agrégat)" % classe)
    if _a_corriger(e):
        court = _message_court(e, requete)
        return ("la base refuse la requête (%s) — à faire : la corriger"
                % ("%s: %s" % (classe, court) if court else classe))
    return ("la base n'a pas répondu (%s) — à faire : réessayer dans une minute ; si ça dure, le "
            "signaler à la personne qui maintient l'installation" % classe)


# ── les définitions en base ─────────────────────────────────────────────────

def _propre(row):
    """Une ligne de `kpi_sql` → la définition : `{"id", "cle", "cree_le",
    "titre", "description", "requete", "forme", "unite", "portee",
    "auteur_id", "auteur", "profil", "sources" (liste), "porte",
    "remplace_id"}`."""
    return {"id": int(row["id"]), "cle": str(row.get("cle") or "").strip().lower(),
            "cree_le": _dt(row.get("cree_le")), "titre": row.get("titre"),
            "description": row.get("description") or None,
            "requete": row.get("requete") or "", "forme": row.get("forme"),
            "unite": row.get("unite") or None, "portee": row.get("portee"),
            "auteur_id": _entier(row.get("auteur_id")), "auteur": row.get("auteur"),
            "profil": row.get("profil"), "sources": _liste(row.get("sources")),
            "porte": row.get("porte"), "remplace_id": _entier(row.get("remplace_id"))}


def _courante(conn_factory, cle, meta_db=None, dialect="mysql"):
    """La version courante de `cle` (déjà validée), ou None : aucune, ou la
    dernière est un retrait. Lecture stricte — une base qui ne répond pas
    lève : une écriture ne se décide pas sur un « rien »."""
    try:
        row = _exec(conn_factory, "SELECT * FROM %s WHERE `cle`=%s ORDER BY `id` DESC LIMIT 1"
                    % (_t(meta_db, dialect), _ph(dialect)), (cle,), fetch="one")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return None
        raise
    if row is None:
        return None
    d = _propre(row)
    # La collation de MySQL confond ce que Python distingue : on revérifie.
    if d["cle"] != cle or d["portee"] not in PORTEES:
        return None
    return d


def definition(conn_factory, cle, *, meta_db=None, dialect="mysql"):
    """La définition COURANTE d'une clé (`ca_mensuel` ou `sql_ca_mensuel`),
    ou None (inconnue, ou retirée). Une clé difforme : ValueError
    (« cle : … ») ; table absente : None, jamais de création."""
    return _courante(conn_factory, _cle_lue(cle), meta_db, dialect)


_muette = {"dite": False}


def _dire_muette(e):
    if not _muette["dite"]:
        _muette["dite"] = True
        print("[kpi_sql] KPI en SQL illisibles : la base méta ne répond pas (%s: %s) — la liste "
              "reste vide tant qu'elle ne répond pas." % (type(e).__name__, e),
              file=sys.stderr, flush=True)


def courants(conn_factory, *, cles_modules=(), meta_db=None, dialect="mysql", au_mieux=True):
    """Les définitions COURANTES — la dernière version de chaque clé, hors
    retraits —, par clé. Sans celles qu'un module du dépôt recouvre
    (`cles_modules` : les clés des modules ; le module gagne) ni les lignes
    abîmées (clé, forme ou portée illisible : servies à personne). Table
    absente : []. ÉCHEC OUVERT : une base qui ne répond pas rend [] et le
    dit une fois sur la sortie d'erreur — `au_mieux=False` la laisse lever,
    pour qui doit savoir que la liste n'a pas été lue."""
    t = _t(meta_db, dialect)
    sql = ("SELECT k.* FROM %s k JOIN (SELECT MAX(`id`) AS `id` FROM %s GROUP BY `cle`) d "
           "ON k.`id` = d.`id` ORDER BY k.`cle`" % (t, t))
    try:
        rows = _exec(conn_factory, sql, fetch="all")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return []
        if not au_mieux:
            raise
        _dire_muette(e)
        return []
    modules = _modules(cles_modules)
    out = []
    for row in rows:
        d = _propre(row)
        if (d["portee"] not in PORTEES or d["forme"] not in FORMES or not _CLE.fullmatch(d["cle"])
                or d["cle"].startswith(PREFIXE) or PREFIXE + d["cle"] in modules):
            continue
        out.append(d)
    return out


def auteurs_des_prives(conn_factory, *, meta_db=None, dialect="mysql"):
    """Les clés restées PRIVÉES → `{cle: {auteur_id, …}}` : celles qui ont
    au moins une version privée et aucune partagée (un retrait n'en change
    rien), avec les auteurs de leurs versions privées. Ce qu'un compte qui
    n'en est pas l'auteur n'apprend pas — un superadmin non plus, pas même
    par le journal des accès (`GET /api/comptes/journal`). Une clé qui a été
    partagée s'est déjà servie à ses lecteurs : elle ne s'y tait pas.
    Lecture stricte : une base qui ne répond pas lève ; table absente : {}."""
    try:
        rows = _exec(conn_factory, "SELECT `cle`, `portee`, `auteur_id` FROM %s"
                     % _t(meta_db, dialect), fetch="all")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return {}
        raise
    prives, partages = {}, set()
    for row in rows:
        cle = str(row.get("cle") or "").strip().lower()
        if row.get("portee") == "partage":
            partages.add(cle)
        elif row.get("portee") == "prive":
            prives.setdefault(cle, set()).add(_entier(row.get("auteur_id")))
    return {c: a for c, a in prives.items() if c not in partages}


def empreinte(requete, forme, signes=12):
    """Douze signes qui changent quand la DÉFINITION change :
    sha256(requete + "\\n" + forme). Ce qui distingue, dans l'historique et
    le cache, « le monde a bougé » de « la définition a bougé ». `signes` :
    64 pour l'empreinte entière (`_cle_de_preuve`)."""
    texte = "%s\n%s" % (requete or "", forme or "")
    return hashlib.sha256(texte.encode("utf-8")).hexdigest()[:signes]


def _empreinte_de(defn):
    return empreinte(defn.get("requete"), defn.get("forme"))


def _cle_de_preuve(defn):
    """La clé d'une preuve de lecture : l'empreinte ENTIÈRE. Le droit de lire
    une requête ne vaut que pour elle."""
    return empreinte(defn.get("requete"), defn.get("forme"), signes=64)


def _meme_auteur(a, b):
    """Deux identifiants d'auteur désignent-ils le même compte ? Un
    identifiant absent ou illisible ne désigne personne : jamais le même."""
    a, b = _entier(a), _entier(b)
    return a is not None and a == b


def debut_de_la_definition(conn_factory, defn, *, meta_db=None, dialect="mysql"):
    """Depuis quand la définition `defn` (la COURANTE d'une clé, telle que
    `definition` la rend) est en vigueur : la date (`cree_le`, texte) de la
    première version de la suite ININTERROMPUE de versions de sa clé,
    jusqu'à elle, qui portent son empreinte (sa requête et sa forme). Une
    note (`kpi_note`) n'a pas d'empreinte, et aucune colonne ne s'ajoute :
    la date suffit — une note écrite avant n'a pas été écrite sur ce
    chiffre-là, elle ne se sert pas avec lui. Ininterrompue : une clé passée
    de A à B puis revenue à A ne sert pas, sous A, ce qu'on a écrit sous B.
    Un retrait reprend la définition qu'il retire : il ne coupe la suite que
    s'il retirait une autre définition. Une version PRIVÉE d'un autre auteur
    que celui de `defn` la coupe aussi : ce qu'on a écrit sous elle ne se
    lisait que par son auteur, et ne suit pas la clé chez un autre. (Un
    privé que son auteur repasse en partagé, à requête égale, garde ses
    notes : elles étaient les siennes.)

    Les versions se lisent par pages (`PAGE_VERSIONS` : chacune porte sa
    requête), `VERSIONS_LUES_MAX` au plus : s'il en reste au-delà, la suite
    ne se remonte pas jusqu'à son début — la date de `defn` elle-même (échec
    fermé : moins de notes, jamais celles d'une autre définition). Lecture
    stricte : une base qui ne répond pas lève (ce qui sert une donnée échoue
    FERMÉ) ; une table absente ne laisse que `defn` elle-même."""
    cle, emp, auteur = defn["cle"], _empreinte_de(defn), defn.get("auteur_id")
    courante = debut = defn.get("cree_le")
    t, ph = _t(meta_db, dialect), _ph(dialect)
    borne, inclus, lues = int(defn["id"]), True, 0
    while True:
        try:
            rows = _exec(conn_factory,
                         "SELECT `id`, `cle`, `cree_le`, `requete`, `forme`, `portee`, `auteur_id` "
                         "FROM %s WHERE `cle`=%s AND `id`%s%s ORDER BY `id` DESC LIMIT %d"
                         % (t, ph, "<=" if inclus else "<", ph, PAGE_VERSIONS),
                         (cle, borne), fetch="all")
        except Exception as e:  # noqa: BLE001
            if _table_absente(e):
                return debut
            raise
        for row in rows:
            if str(row.get("cle") or "").strip().lower() != cle:
                continue                    # la collation confond, Python non
            if empreinte(row.get("requete") or "", row.get("forme")) != emp:
                return debut
            if row.get("portee") == "prive" and not _meme_auteur(row.get("auteur_id"), auteur):
                return debut
            debut = _dt(row.get("cree_le")) or debut
        lues += len(rows)
        if len(rows) < PAGE_VERSIONS:
            return debut                    # le début de la clé : toute la suite est lue
        borne, inclus = int(rows[-1]["id"]), False
        if lues >= VERSIONS_LUES_MAX:
            # Le budget est lu, sa dernière page pleine : une ligne de plus
            # dirait qu'il en reste — alors la suite ne se remonte pas.
            reste = _exec(conn_factory, "SELECT `id` FROM %s WHERE `cle`=%s AND `id`<%s LIMIT 1"
                          % (t, ph, ph), (cle, borne), fetch="all")
            return courante if reste else debut


def usage(conn_factory, debut, fin, meta_db=None, dialect="mysql"):
    """Pour le rapport du mois (`conformite_core`) : `{"proposes": versions
    écrites dans [debut, fin) — nouvelles ou remplaçantes, par le cockpit
    comme par un agent —, "kpis": les clés distinctes de ces versions,
    "retires": versions de retrait}`. Trois nombres, ni clé ni auteur.
    Table absente : aucun KPI en SQL n'a jamais été écrit ici — des zéros,
    c'est exact (la table naît à la première écriture). Les autres pannes
    lèvent."""
    ph = _ph(dialect)
    try:
        row = _exec(conn_factory,
                    "SELECT SUM(CASE WHEN `portee` IN (%s, %s) THEN 1 ELSE 0 END) AS `p`, "
                    "COUNT(DISTINCT CASE WHEN `portee` IN (%s, %s) THEN `cle` END) AS `k`, "
                    "SUM(CASE WHEN `portee`=%s THEN 1 ELSE 0 END) AS `r` FROM %s "
                    "WHERE `cree_le`>=%s AND `cree_le`<%s"
                    % (ph, ph, ph, ph, ph, _t(meta_db, dialect), ph, ph),
                    (PORTEES[0], PORTEES[1], PORTEES[0], PORTEES[1], RETIRE, _dt(debut),
                     _dt(fin)), fetch="one")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return {"proposes": 0, "kpis": 0, "retires": 0}
        raise
    r = row or {}
    return {"proposes": int(r.get("p") or 0), "kpis": int(r.get("k") or 0),
            "retires": int(r.get("r") or 0)}


def kpi_dict(defn, ouvrir=None):
    """La définition vue comme un KPI du registre :

        {"key": "sql_<cle>", "title", "type" (FORMES), "description",
         "sql": True, "auteur", "auteur_id", "portee", "profil",
         "empreinte", "requete", "sources" (tuple),
         "id", "cle", "cree_le", "unite"}

    Avec `ouvrir` (profil → connexion), le dict porte aussi `compute(ctx)`
    — le calcul sous le profil de l'AUTEUR (`calculer`), ce que le cache
    appelle (`cache_core.compute_and_store`)."""
    forme = defn["forme"]
    d = {"key": PREFIXE + defn["cle"], "title": defn.get("titre") or defn["cle"],
         "type": FORMES[forme], "description": defn.get("description") or "", "sql": True,
         "auteur": defn.get("auteur"), "auteur_id": defn.get("auteur_id"),
         "portee": defn.get("portee"), "profil": defn.get("profil"),
         "empreinte": empreinte(defn.get("requete"), forme), "requete": defn.get("requete"),
         "sources": tuple(defn.get("sources") or ()), "id": defn.get("id"), "cle": defn["cle"],
         "cree_le": defn.get("cree_le"), "unite": defn.get("unite")}
    if ouvrir is not None:
        fixe = dict(defn)
        d["compute"] = lambda ctx: calculer(fixe, ouvrir)
    return d


# ── écrire, retirer ─────────────────────────────────────────────────────────

def _porte_valide(porte):
    if porte not in PORTES:
        raise ValueError("porte : inconnue — à faire : une de %s (c'est l'appelant qui la pose)"
                         % ", ".join(PORTES))
    return porte


def _superadmin(compte):
    v = compte.get("superadmin") if isinstance(compte, dict) else None
    return not isinstance(v, str) and bool(v)


def _auteur(compte):
    """(id, email, profil) d'un compte ACTIF qui a un profil — la ligne de
    `comptes`, relue en base par l'appelant ; sinon ValueError « auteur :
    … ». La règle d'un écrivain est celle de la doctrine vivante."""
    auteur_id, auteur, profil = doctrine_core.compte_actif(compte)
    if not profil:
        raise ValueError("auteur : ton compte n'a pas de profil — à faire : demande-en un à un "
                         "superadmin ; un KPI en SQL tourne avec les droits de son auteur")
    if len(profil) > PROFIL_MAX:
        raise ValueError("auteur : le profil de ton compte dépasse %d caractères — à faire : "
                         "signale-le à un superadmin" % PROFIL_MAX)
    return auteur_id, auteur, profil


def _texte(valeur, nom, maximum, une_ligne, conseil, facultatif=False):
    """Un champ de texte : blancs autour retirés, borné ; vide → None s'il
    est facultatif. D'UNE ligne (`une_ligne` : le titre, l'unité), il ne
    porte ni fin de ligne, ni caractère de contrôle, ni marque invisible —
    une marque bidi qui retourne l'affichage, une largeur nulle, un
    bourrage (`doctrine_core.hors_d_une_ligne` : Cc, Cf, Cn, Co, Cs, les
    bourrages hangul et le blanc braille, tout ce que `str.splitlines`
    coupe) ; de plusieurs lignes (la description), ni caractère de contrôle
    hors tabulation et fins de ligne, ni marque invisible
    (`doctrine_core.invisible_dans_un_texte`) : ce qu'il affiche est ce
    qu'il est. ValueError qui nomme le champ, jamais sa valeur."""
    if valeur is None or (isinstance(valeur, str) and not valeur.strip()):
        if facultatif:
            return None
        raise ValueError("%s : vide — à faire : %s" % (nom, conseil))
    if not isinstance(valeur, str):
        raise ValueError("%s : un texte est attendu — à faire : %s" % (nom, conseil))
    t = valeur.strip()
    if len(t) > maximum:
        raise ValueError("%s : %d caractères, %d au plus — à faire : %s"
                         % (nom, len(t), maximum, conseil))
    if "\x00" in t:
        raise ValueError("%s : caractère nul — à faire : %s" % (nom, conseil))
    if une_ligne and doctrine_core.hors_d_une_ligne(t):
        raise ValueError("%s : une seule ligne, sans caractère de contrôle ni marque invisible "
                         "(bidi, largeur nulle) — à faire : %s" % (nom, conseil))
    if not une_ligne and doctrine_core.invisible_dans_un_texte(t):
        raise ValueError("%s : %s" % (nom, doctrine_core.REFUS_INVISIBLE))
    return t


def _portee_valide(valeur):
    p = valeur.strip().lower() if isinstance(valeur, str) else ""
    if p == RETIRE:
        raise ValueError("portee : un KPI ne se retire pas ici — à faire : retirer(cle) ; ici, "
                         "prive ou partage")
    if p not in PORTEES:
        raise ValueError("portee : inconnue ou absente — à faire : prive (toi seul) ou partage "
                         "(toute personne qui a accès aux tables de la requête)")
    return p


def forme_du_titre(titre):
    """La forme d'un titre qu'on compare — casse, accents, espaces et
    marques invisibles mis de côté (NFKD, marques combinantes, caractères
    de format — bidi, largeurs nulles, trait d'union conditionnel — et
    invisibles qu'une ligne refuse — bourrages hangul, blanc braille, Cn,
    Co, Cs (`doctrine_core.invisible`) — retirés, `casefold`, blancs
    réduits à une espace) : « Chiffre d'Affaires » et « chiffre  d'affaires »
    se confondent à l'œil, ils se confondent ici."""
    t = unicodedata.normalize("NFKD", titre if isinstance(titre, str) else "")
    t = "".join(c for c in t if unicodedata.category(c) not in ("Mn", "Cf")
                and not doctrine_core.invisible(c))
    return " ".join(t.casefold().split())


def _valider(entree, titres_modules=()):
    """Tout ce qui se juge sans la base, dans l'ordre du contrat : cle,
    titre (et pas celui d'un KPI officiel que l'écrivain lit —
    `titres_modules` —, à la casse, aux accents, aux espaces et aux marques
    invisibles près), description, requête, forme, unité, portée. → l'entrée
    propre. La clé ne se compare à aucun module : le registre leur interdit
    le préfixe `sql_` (`registry_core.PREFIXE_RESERVE`), une clé servie ne
    recouvre donc aucun module — et un refus qui les citerait dirait
    qu'ils existent."""
    if not isinstance(entree, dict):
        raise ValueError("entree : un objet est attendu (cle, titre, requete, forme, portee…)")
    cle = _cle_valide(entree.get("cle"))
    titre = _texte(entree.get("titre"), "titre", TITRE_MAX, True,
                   "un titre d'une ligne, %d caractères au plus" % TITRE_MAX)
    doctrine_core.controler_texte(titre, "titre")
    officiels = {forme_du_titre(t) for t in (titres_modules or ()) if isinstance(t, str)}
    if forme_du_titre(titre) in officiels - {""}:
        raise ValueError(TITRE_OFFICIEL)
    description = _texte(entree.get("description"), "description", DESCRIPTION_MAX, False,
                         "ce que le chiffre compte, et ce qu'il ne compte pas — %d caractères "
                         "au plus" % DESCRIPTION_MAX, facultatif=True)
    doctrine_core.controler_texte(description, "description")
    requete = valider_requete(entree.get("requete"))
    doctrine_core.controler_texte(requete, "requete")
    forme = _forme_valide(entree.get("forme"))
    unite = _texte(entree.get("unite"), "unite", UNITE_MAX, True,
                   "une unité courte (€, jours, %%), %d caractères au plus" % UNITE_MAX,
                   facultatif=True)
    doctrine_core.controler_texte(unite, "unite")
    portee = _portee_valide(entree.get("portee"))
    return {"cle": cle, "titre": titre, "description": description, "requete": requete,
            "forme": forme, "unite": unite, "portee": portee}


def _plafond(conn_factory, auteur_id, quand, meta_db=None, dialect="mysql"):
    """ValueError quand ce compte a déjà écrit `PLAFOND_VERSIONS_JOUR`
    versions ce jour-là (les retraits ne comptent pas). Bornes du jour
    calculées ici, passées en paramètres."""
    debut = quand.replace(hour=0, minute=0, second=0, microsecond=0)
    ph = _ph(dialect)
    try:
        row = _exec(conn_factory,
                    "SELECT COUNT(*) AS `n` FROM %s WHERE `auteur_id`=%s AND `portee`<>%s AND "
                    "`cree_le`>=%s AND `cree_le`<%s" % (_t(meta_db, dialect), ph, ph, ph, ph),
                    (int(auteur_id), RETIRE, _dt(debut), _dt(debut + timedelta(days=1))),
                    fetch="one")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return
        raise
    if int((row or {}).get("n") or 0) >= PLAFOND_VERSIONS_JOUR:
        raise ValueError("plafond : %d versions de KPI par compte et par jour, atteint pour le %s "
                         "— à faire : reprendre demain ; essaie d'abord ta requête (l'essai "
                         "n'enregistre rien), puis enregistre-la une fois au point"
                         % (PLAFOND_VERSIONS_JOUR, debut.strftime("%Y-%m-%d")))


def _essayer(p, profil, ouvrir_profil, bornes=None):
    """L'ESSAI : la requête expliquée sous le PROFIL de l'auteur
    (`_vue_sans_preuve` : une vue lue → `VUE_SANS_PREUVE`), puis exécutée sous
    lui — une erreur de l'exécution se dit la première —, sa forme vérifiée →
    l'aperçu — sur `bornes` quand elle suit la période. Dans cet ordre : lire
    le début d'un long résultat ferme la connexion (`_lire`). Elle est ouverte
    pour l'essai, refermée quoi qu'il arrive."""
    if ouvrir_profil is None:
        raise ValueError("requete : elle ne peut pas être essayée ici — à faire : écris ce KPI au "
                         "cockpit ou par le MCP, qui l'essaient avec tes droits ; un KPI en SQL ne "
                         "s'enregistre pas sans avoir tourné")
    conn, ouverte = None, False
    try:
        conn = ouvrir_profil(profil)
        ouverte = True
        vue = _vue_sans_preuve(conn, p["requete"], bornes)
        colonnes, lignes, tronque = _lire(conn, p["requete"], bornes)
    except Exception as e:  # noqa: BLE001 — la classe au client, le détail chaîné
        raise ValueError(_refus_essai(e, p["requete"], not ouverte)) from e
    finally:
        _fermer(conn)
    if vue:
        raise ValueError(VUE_SANS_PREUVE)
    return _charge(colonnes, lignes, tronque, p["forme"], p["unite"])


def _proprietaire(conn_factory, cle, meta_db=None, dialect="mysql"):
    """À qui appartient `cle` (déjà validée) : `(True, auteur_id, id)` de sa
    DERNIÈRE version, retrait compris — la propriété survit au retrait : un
    KPI retiré garde sa clé, et avec elle son cache, son historique et ses
    notes. Retiré par son auteur, elle lui reste ; retiré par un superadmin,
    elle est au superadmin — la modération tient : l'auteur ne le republie
    pas sous la même clé. `(False, None, None)` si elle n'a aucune version
    (une clé libre). L'`id` dit si la dernière version a changé entre deux
    lectures (`ecrire` la relit avant d'écrire). Lecture stricte : une base
    qui ne répond pas lève — une écriture ne se décide pas sur un « rien » ;
    table absente : libre. La collation de MySQL confond ce que Python
    distingue : la clé se revérifie, ligne à ligne."""
    ph = _ph(dialect)
    try:
        rows = _exec(conn_factory,
                     "SELECT `id`, `cle`, `auteur_id` FROM %s WHERE `cle`=%s ORDER BY `id` DESC"
                     % (_t(meta_db, dialect), ph), (cle,), fetch="all")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return False, None, None
        raise
    for row in rows:
        if str(row.get("cle") or "").strip().lower() == cle:
            return True, _entier(row.get("auteur_id")), int(row["id"])
    return False, None, None


def _relire_avant_d_ecrire(conn_factory, cle, auteur_id, superadmin, derniere_lue, d_un_autre,
                           meta_db=None, dialect="mysql"):
    """La propriété de `cle`, relue juste avant l'INSERT d'`ecrire` — après
    l'essai, qui peut durer ; `derniere_lue` : l'`id` de la dernière version
    que `_proprietaire` rendait avant (None : aucune). Elle n'a pas changé :
    rien à dire. Elle a changé (une autre version, un retrait) : un
    superadmin qui remplaçait (`d_un_autre`) reçoit `VersionChangee` — il
    n'écrit pas sur ce qu'il n'a pas prouvé ; la clé est passée à un AUTRE
    compte : `CLE_PRISE` pour tout autre qu'un superadmin, `VersionChangee`
    pour un superadmin ; une version du même auteur — un autre onglet —
    n'empêche rien : deux écritures simultanées de la même clé par son
    auteur passent ensemble. → True quand la dernière version a changé et
    que l'écriture continue (sa version courante est à relire), False quand
    rien n'a changé. Une relecture, pas un verrou : la course n'est fermée
    qu'à quelques millisecondes près."""
    prise, proprietaire, derniere = _proprietaire(conn_factory, cle, meta_db, dialect)
    if derniere == derniere_lue:
        return False
    if d_un_autre:
        raise VersionChangee(cle)
    if prise and proprietaire != auteur_id:
        if superadmin:
            raise VersionChangee(cle)
        raise PermissionError(CLE_PRISE)
    return True


def _erreur_de_preuve(preuves, compte, defn):
    """L'erreur de la dernière sonde (`Preuves.erreur`), pour le journal du
    serveur — ou None."""
    if preuves is None or not isinstance(compte, dict):
        return None
    try:
        return preuves.erreur(compte.get("profil"), defn)
    except Exception:  # noqa: BLE001 — la cause se dit par ce qu'on a
        return None


# La sonde d'un superadmin sous la clé d'un autre, faite AVANT de regarder
# la version courante (`_reprendre`) : sa connexion de lecture répond-elle ?
# Sans elle, la preuve impossible ne se dirait que pour un partagé — le 503
# en dirait la portée, ce que `CLE_PRISE` tait.
_SONDE = {"requete": "SELECT 1", "forme": "valeur"}


def _reprendre(cour, compte, preuves, remplacer):
    """Un SUPERADMIN sous la clé d'un AUTRE (`ecrire`) : → la version
    courante qu'il remplace. Il n'écrit pas à l'aveugle — la règle de son
    retrait : seulement une version courante PARTAGÉE qu'il prouve lire sous
    son profil (`visible`), et en le disant (`remplacer`, True et rien
    d'autre). Sinon, rien n'est écrit : `PreuveImpossible` quand la preuve
    ne se fait pas — sa connexion ne répond pas (`_SONDE`, quel que soit le
    cas), ou la sonde de cette version n'a pas de verdict ; `CLE_PRISE`
    (PermissionError) pour le privé d'un autre, un partagé qu'il ne prouve
    pas, une clé retirée — le refus de tout autre compte, qui ne dit rien
    d'elle ; `RemplacementNonDit` quand il ne l'a pas dit."""
    sonde = None
    if preuves is not None and isinstance(compte, dict):
        try:
            sonde = preuves.lisible(compte.get("profil"), _SONDE)
        except Exception:  # noqa: BLE001 — une sonde qui lève ne répond pas
            sonde = None
    if sonde is None:
        raise PreuveImpossible(_erreur_de_preuve(preuves, compte, _SONDE))
    if not isinstance(cour, dict) or cour.get("portee") != "partage":
        raise PermissionError(CLE_PRISE)
    verdict = visible(cour, compte, preuves)
    if verdict is None:
        raise PreuveImpossible(_erreur_de_preuve(preuves, compte, cour))
    if verdict is not True:
        raise PermissionError(CLE_PRISE)
    if remplacer is not True:
        raise RemplacementNonDit(cour)
    return cour


_COLONNES = ("cree_le", "cle", "titre", "description", "requete", "forme", "unite", "portee",
             "auteur_id", "auteur", "profil", "sources", "porte", "remplace_id")


def _inserer(conn_factory, valeurs, meta_db, dialect):
    assurer_schema(conn_factory, meta_db, dialect)
    vid = _exec(conn_factory,
                "INSERT INTO %s (%s) VALUES (%s)" % (_t(meta_db, dialect),
                                                    ", ".join("`%s`" % c for c in _COLONNES),
                                                    ", ".join([_ph(dialect)] * len(_COLONNES))),
                valeurs, fetch="id")
    return int(vid)


def ecrire(conn_factory, entree, compte, *, porte, ouvrir_profil=None, titres_modules=(),
           preuves=None, remplacer=False, meta_db=None, dialect="mysql", now=None, bornes=None):
    """LA seule écriture d'un KPI en SQL — le cockpit et le MCP y passent,
    avec les mêmes refus. Rend `{"id", "cle", "key", "apercu"}` : la
    version rangée, sa clé, sa clé servie (`sql_<cle>`), et la charge de
    l'essai — et `remplace` (`{"id", "auteur", "auteur_id", "porte"}`) quand
    un superadmin vient de remplacer la version d'un autre.

    `compte` : la ligne de `comptes`, relue en base par l'appelant (id,
    email, profil, actif, superadmin) — l'AUTEUR, jamais une valeur de
    l'entrée. `entree` : cle, titre, description, requete, forme, unite,
    portee. `ouvrir_profil(profil)` : la connexion de lecture d'un profil
    (`doctrine_core.ouvreur_de_profil`). `titres_modules` : les titres des
    modules du dépôt — les KPI officiels — que le PROFIL de l'écrivain lit
    (la visibilité de ses cartes, que l'appelant mesure) : le titre ne se
    compare qu'à eux, un refus qui citerait un module hors de son profil en
    dirait l'existence. `preuves` (`Preuves`) : la preuve de lecture d'un
    superadmin qui écrit sous la clé d'un autre ; `remplacer` : il le dit
    (True, et rien d'autre). `bornes` (:debut, :fin — deux dates
    AAAA-MM-JJ, la fin exclue) : celles de l'essai d'une requête qui suit
    la période — le raccourci par défaut de l'instance, que l'appelant
    calcule (`periode_core.bornes_defaut`) ; sans elles, `bornes_du_jour`.
    Elles sont rendues (`bornes`) quand la requête les porte : l'aperçu
    vaut pour elles.

    Dans cet ordre, chaque refus nommant son champ :

    - la porte, le compte (actif, avec un profil) — ValueError ;
    - les champs (cle, titre, pas celui d'un KPI officiel que l'écrivain
      lit, description, requête, forme, unité, portée) — ValueError ; ni
      adresse ni secret dans le titre, la description, la requête ou
      l'unité ;
    - la PROPRIÉTÉ de la clé : si sa dernière version — retrait compris —
      est d'un AUTRE compte, tout autre qu'un superadmin reçoit `CLE_PRISE`
      (PermissionError), le même refus pour tous les cas, qui ne dit ni à
      qui elle est ni ce qu'elle calcule ; un superadmin n'y écrit que sur
      une version courante PARTAGÉE qu'il prouve lire, en le disant
      (`_reprendre` : sinon `PreuveImpossible` — sa lecture ne se prouve
      pas, quel que soit le cas ; le socle : 503 —, `CLE_PRISE`,
      `RemplacementNonDit` — le socle : 409). Sa version, signée de lui,
      fait de lui l'auteur de la clé ;
    - le plafond du jour (`PLAFOND_VERSIONS_JOUR`) ;
    - les bornes que l'appelant donne, pour une requête qui suit la période
      (`bornes_valides`) — ValueError « bornes : … », rien d'essayé ;
    - l'ESSAI sous le profil du compte : une erreur → ValueError « requete :
      elle ne tourne pas avec tes droits (<Classe>: <message court>) » ; une
      vue lue → ValueError `VUE_SANS_PREUVE` ; des lignes qui ne portent pas
      la forme → ValueError « forme : … » ;
    - la PROPRIÉTÉ, relue après l'essai (`_relire_avant_d_ecrire`) : la
      dernière version a changé entre-temps — un superadmin qui remplaçait,
      ou dont la clé est passée à un autre compte : `VersionChangee` (une
      ValueError ; le socle : 409) ; tout autre compte dont la clé est
      passée à un autre : `CLE_PRISE` ; une version du même auteur (un
      autre onglet) n'empêche rien ;
    - puis l'INSERT — la table se crée ici, jamais avant : un refus n'écrit
      rien. `remplace_id` : la version courante (aucune après un retrait) ;
      `sources` : les tables lues ; `profil` : celui du compte, sous lequel
      la requête s'exécutera. Deux écritures simultanées de la même clé par
      son auteur passent ensemble : la dernière est la courante ; entre deux
      comptes, seule la relecture qui précède l'insertion les sépare, pas un
      verrou."""
    porte = _porte_valide(porte)
    auteur_id, auteur, profil = _auteur(compte)
    p = _valider(entree, titres_modules)
    prise, proprietaire, derniere = _proprietaire(conn_factory, p["cle"], meta_db, dialect)
    d_un_autre = prise and proprietaire != auteur_id
    if d_un_autre and not _superadmin(compte):
        raise PermissionError(CLE_PRISE)
    cour = _courante(conn_factory, p["cle"], meta_db, dialect)
    remplace = _reprendre(cour, compte, preuves, remplacer) if d_un_autre else None
    quand = now or datetime.now()
    _plafond(conn_factory, auteur_id, quand, meta_db, dialect)
    # L'essai d'une requête qui suit la période : sur les bornes de l'appelant.
    b = None
    if periodique(p["requete"]):
        b = bornes_valides(bornes) if bornes is not None else bornes_du_jour()
    apercu = _essayer(p, profil, ouvrir_profil, b)
    if _relire_avant_d_ecrire(conn_factory, p["cle"], auteur_id, _superadmin(compte), derniere,
                              d_un_autre, meta_db, dialect):
        # Une version de son auteur est arrivée pendant l'essai (un autre
        # onglet) : la nouvelle remplace la courante d'AUJOURD'HUI.
        cour = _courante(conn_factory, p["cle"], meta_db, dialect)
    vid = _inserer(conn_factory, (
        _dt(quand), p["cle"], p["titre"], p["description"], p["requete"], p["forme"], p["unite"],
        p["portee"], auteur_id, auteur, profil,
        json.dumps(sorted(tables_lues(p["requete"])), ensure_ascii=False), porte,
        cour["id"] if cour is not None else None), meta_db, dialect)
    out = {"id": vid, "cle": p["cle"], "key": PREFIXE + p["cle"], "apercu": apercu}
    if b is not None:
        out["bornes"] = list(b)
    if remplace is not None:
        out["remplace"] = {"id": remplace.get("id"), "auteur": remplace.get("auteur"),
                           "auteur_id": remplace.get("auteur_id"), "porte": remplace.get("porte")}
    return out


def retirer(conn_factory, cle, compte, *, porte, attendue=None, meta_db=None, dialect="mysql",
            now=None):
    """Retire le KPI `cle` (la clé, ou sa clé servie) : une version de
    portée `retire`, qui reprend la définition retirée — l'historique dit ce
    qui a été retiré, par qui, quand. Par son AUTEUR, ou par un superadmin
    (PermissionError sinon) — qui ne retire que ce qu'il lit : l'appelant le
    juge (le socle, le MCP). `attendue` : l'`id` de la version que
    l'appelant a jugée (le socle et le MCP le passent) — la version courante
    n'est plus celle-là : `VersionChangee`, rien n'est retiré. Signée de qui
    retire, elle fait de lui l'auteur de la DERNIÈRE version : un
    auto-retrait garde la clé à son auteur, un retrait par un superadmin la
    lui donne (`_proprietaire`). → `{"id", "cle", "key"}`, ou None si la clé
    n'a pas de version courante (inconnue, ou déjà retirée) : rien n'est
    écrit, pas même la table. Le plafond du jour ne s'y applique pas."""
    porte = _porte_valide(porte)
    auteur_id, auteur, profil = doctrine_core.compte_actif(compte)
    cle = _cle_lue(cle)
    cour = _courante(conn_factory, cle, meta_db, dialect)
    if cour is None:
        return None
    if attendue is not None and cour["id"] != _entier(attendue):
        raise VersionChangee(cle, retrait=True)
    if cour["auteur_id"] != auteur_id and not _superadmin(compte):
        raise PermissionError("cle : sql_%s est le KPI d'un autre auteur : seul son auteur ou un "
                              "superadmin peut le retirer — à faire : demande-le à son auteur, ou "
                              "à un superadmin" % cle)
    vid = _inserer(conn_factory, (
        _dt(now or datetime.now()), cle, cour["titre"] or cle, cour["description"],
        cour["requete"], cour["forme"], cour["unite"], RETIRE, auteur_id, auteur,
        (profil or "")[:PROFIL_MAX], json.dumps(list(cour["sources"]), ensure_ascii=False), porte,
        cour["id"]), meta_db, dialect)
    return {"id": vid, "cle": cle, "key": PREFIXE + cle}


# ── calculer, sous le profil de l'auteur ────────────────────────────────────

def calculer(defn, ouvrir, bornes=None):
    """La charge d'une définition, calculée sous le profil de son AUTEUR
    (`defn["profil"]`, par `ouvrir`) — jamais sous le compte de qui
    regarde, jamais par `comptes_core.courant()` (le recalcul tourne dans
    un fil sans requête). La requête rangée est REVALIDÉE avant de
    s'exécuter : une ligne de la base méta modifiée à la main ne s'exécute
    pas. Une requête qui suit la période se lie sur `bornes` (:debut, :fin ;
    sans elles, `bornes_du_jour`) ; validées AVANT d'ouvrir la connexion. La
    connexion se ferme ; une erreur lève (le cache la range). La charge
    porte `empreinte` : la définition qui l'a produite (`valeur_fraiche`)."""
    # Une requête rangée avant la règle des chaînes se calcule toujours :
    # rien ne s'y lie (`_valider_parametres`).
    requete = valider_requete(defn.get("requete"), chaines=False)
    forme = _forme_valide(defn.get("forme"))
    if bornes is not None and periodique(requete):
        bornes = bornes_valides(bornes)
    conn = ouvrir(defn.get("profil"))
    try:
        charge = executer(conn, requete, forme, defn.get("unite"), bornes)
    finally:
        _fermer(conn)
    charge["empreinte"] = empreinte(defn.get("requete"), forme)
    return charge


def marque_d_erreur(defn):
    """La fin de l'erreur rangée d'un calcul (`server_core.calcul_kpi_sql`) :
    la définition qui l'a produite, comme `empreinte` marque une charge.
    Une erreur peut citer une table ou une colonne de SA requête : elle ne
    se sert que pour elle (`valeur_fraiche`) — jamais pour la version qui
    la remplace, même rangée après elle (un calcul encore en vol quand un
    superadmin a remplacé la définition)."""
    return " (définition %s)" % _empreinte_de(defn)


def valeur_fraiche(entree, defn, maintenant=None):
    """La valeur en cache (`cache.get(clé servie)` : `{"computed_at",
    "data", "error"}`) se sert-elle sans recalcul ? Oui si elle vient de
    CETTE définition (la même `empreinte`, portée par la charge) et a moins
    de `TTL_VALEUR_S` ; une erreur, si elle vient de cette définition (elle
    finit par sa `marque_d_erreur`), a moins de `REFROIDISSEMENT_S` et suit
    la version courante — une requête en échec ne se relance pas à chaque
    page."""
    if not isinstance(entree, dict) or not isinstance(defn, dict):
        return False
    quand = _lire_dt(entree.get("computed_at"))
    if quand is None:
        return False
    age = ((maintenant or datetime.now()) - quand).total_seconds()
    data = entree.get("data")
    if isinstance(data, dict):
        return data.get("empreinte") == _empreinte_de(defn) and age < TTL_VALEUR_S
    erreur = entree.get("error")
    if data is None and isinstance(erreur, str) and erreur.endswith(marque_d_erreur(defn)):
        cree = _lire_dt(defn.get("cree_le"))
        return age < REFROIDISSEMENT_S and (cree is None or quand >= cree)
    return False


# ── la preuve de lecture, sous le profil du lecteur ─────────────────────────

def _explain(conn, requete, bornes=None):
    """`EXPLAIN <requête>` sous `conn` → None : la base l'accepte ; sinon
    son exception, rendue, jamais levée. Une requête qui suit la période
    s'explique liée sur `bornes` (le raccourci par défaut) : le plan, et le
    droit, sont ceux de la requête qui tourne."""
    cur = None
    try:
        cur = conn.cursor()
        # La démonstration traduit aussi la requête derrière EXPLAIN
        # (`demo_core.traduire`) : le MySQL passe tel quel.
        _executer_lie(cur, requete, bornes, conn, prefixe="EXPLAIN ")
        try:
            cur.fetchall()
        except Exception:  # noqa: BLE001 — la réponse ne compte pas, l'exécution si
            pass
        return None
    except Exception as e:  # noqa: BLE001
        return e
    finally:
        _fermer(cur)


def _jugement(e):
    """Ce que rend `_explain` → (True, None) : la base accepte l'EXPLAIN ;
    (False, erreur) : elle le refuse ; (None, erreur) : pas de verdict."""
    if e is None:
        return True, None
    return _verdict(e), "%s: %s" % (type(e).__name__, e)


def _expliquer(conn, requete, bornes=None):
    """`_explain`, jugé (`_jugement`)."""
    return _jugement(_explain(conn, requete, bornes))


# ER_VIEW_NO_EXPLAIN (MySQL et MariaDB) : l'EXPLAIN d'une requête qui lit une
# vue, refusé à qui n'a pas SHOW VIEW sur elle et SELECT sur ses tables de base.
_VUE_SANS_EXPLAIN = 1345


def _lit_une_vue(e):
    """Vrai quand `e`, ce que rend `_explain`, est le refus de l'EXPLAIN
    d'une requête qui lit une vue (`_VUE_SANS_EXPLAIN`)."""
    return _code(e) == _VUE_SANS_EXPLAIN


def _vue_sans_preuve(conn, requete, bornes=None):
    """True quand la base refuse l'EXPLAIN de la requête sous `conn` parce
    qu'elle lit une vue (`_lit_une_vue`) ; False sinon — un autre refus,
    une panne ne se jugent pas ici. Ne lève jamais."""
    return _lit_une_vue(_explain(conn, requete, bornes))


# La lecture d'un KPI dont la table calculée a quitté l'entrepôt, le temps qu'un superadmin
# l'autorise : elle ne se juge pas sans elle.
SANS_SA_TABLE = ("sa table calculée attend la décision d'un superadmin, dans « Demandes » : la "
                 "carte reviendra avec elle")


class Preuves:
    """Ce qu'un profil prouve lire : `lisible(profil, defn)` → True, False
    (la base refuse `EXPLAIN <requête>` sous ce profil : un droit, une
    table, une colonne), ou None (pas de verdict : la connexion du profil
    ne s'ouvre pas, la base ne répond pas). Gardé par (profil, empreinte) :
    `ttl` secondes pour un verdict, `RESONDE_S` pour None — une base en
    panne se re-sonde sans être martelée. Un verrou par profil : deux pages
    qui expirent ensemble ne sondent qu'une fois. `ouvrir(profil)` → une
    connexion NEUVE de lecture, refermée après la sonde
    (`doctrine_core.ouvreur_de_profil(root)` : en démonstration, la console,
    jamais l'ouvreur de `demo_core.visibilite`, où tout profil lit tout).
    `horloge` : secondes monotones (injectable). `bornes()` → (:debut, :fin)
    du raccourci par défaut, sur lesquelles s'explique une requête qui suit
    la période (sans elles, ou si elles lèvent, `bornes_du_jour`) : le
    verdict ne dépend pas des dates, il se garde par (profil, empreinte).
    `vue_sans_preuve(profil, defn)` dit quand un refus vient d'une vue lue.
    `attendues()` → les tables calculées qui attendent un accord
    (`tables_calculees_core.attendues`) : la requête qui en lit une n'a pas
    de verdict, et son `erreur` est `SANS_SA_TABLE`."""

    _GARDE_MAX = 4096

    def __init__(self, ouvrir, ttl=TTL_PREUVE_S, horloge=None, bornes=None, attendues=None):
        self._ouvrir = ouvrir
        self._attendues = attendues
        self.ttl = ttl
        self._horloge = horloge or time.monotonic
        self._bornes = bornes
        # (profil, empreinte) → (instant, verdict, erreur, refusé pour une vue lue)
        self._cache = {}
        self._verrou = threading.Lock()
        self._verrous = {}           # profil → Lock

    def _frais(self, vu, now):
        instant, verdict = vu[0], vu[1]
        return now - instant < (self.ttl if verdict is not None else min(RESONDE_S, self.ttl))

    def _verrou_de(self, profil):
        with self._verrou:
            if profil not in self._verrous:
                self._verrous[profil] = threading.Lock()
            return self._verrous[profil]

    def invalider(self, profil=None):
        """Oublie les preuves — toutes, ou celles d'un profil : après un GRANT
        ou un REVOKE, la preuve se refait à la prochaine lecture."""
        with self._verrou:
            if profil is None:
                self._cache.clear()
            else:
                for cle in [c for c in self._cache if c[0] == profil]:
                    del self._cache[cle]

    def lisible(self, profil, defn):
        """True, False ou None (voir la classe) — ne lève jamais. Une
        définition sans requête ne se lit pas (False)."""
        requete = defn.get("requete") if isinstance(defn, dict) else None
        if not isinstance(requete, str) or not requete.strip():
            return False
        return self.prouver(profil, [defn]).get(_cle_de_preuve(defn))

    def erreur(self, profil, defn):
        """L'erreur de la dernière sonde de cette définition sous ce profil
        (« Classe: message », pour le journal du serveur), ou None."""
        with self._verrou:
            vu = self._cache.get((profil, _cle_de_preuve(defn)))
        return vu[2] if vu is not None else None

    def vue_sans_preuve(self, profil, defn):
        """True quand la dernière sonde de cette définition sous ce profil l'a
        refusée parce que sa requête lit une vue (`_lit_une_vue`) — une vue
        ne se prouve sous aucun profil ; False sinon. Ne lève jamais."""
        try:
            with self._verrou:
                vu = self._cache.get((profil, _cle_de_preuve(defn)))
        except Exception:  # noqa: BLE001 — une définition illisible ne dit rien
            return False
        return vu is not None and vu[1] is False and vu[3] is True

    def prouver(self, profil, defns):
        """`{empreinte entière: True|False|None}` (`_cle_de_preuve`) pour ces
        définitions sous ce profil :
        celles qui ne sont pas gardées se sondent sous UNE connexion (une
        page qui liste vingt KPI n'ouvre pas vingt connexions). Ne lève
        jamais."""
        a_juger = {}
        for d in defns or ():
            requete = d.get("requete") if isinstance(d, dict) else None
            if isinstance(requete, str) and requete.strip():
                a_juger.setdefault(_cle_de_preuve(d), requete)
        if not a_juger:
            return {}
        if not profil:
            return {e: None for e in a_juger}
        try:
            return self._prouver(profil, a_juger)
        except Exception:  # noqa: BLE001 — une preuve qui lève ne prouve rien
            return {e: None for e in a_juger}

    def _gardes(self, profil, a_juger, now, out):
        with self._verrou:
            manquants = {}
            for e, q in a_juger.items():
                vu = self._cache.get((profil, e))
                if vu is not None and self._frais(vu, now):
                    out[e] = vu[1]
                else:
                    manquants[e] = q
        return manquants

    def _prouver(self, profil, a_juger):
        out = {}
        manquants = self._gardes(profil, a_juger, self._horloge(), out)
        if not manquants:
            return out
        with self._verrou_de(profil):
            now = self._horloge()
            # Sondé par le fil qui tenait le verrou ?
            manquants = self._gardes(profil, manquants, now, out)
            if manquants:
                verdicts = self._sonder(profil, manquants)
                with self._verrou:
                    for e, (verdict, erreur, vue) in verdicts.items():
                        self._cache[(profil, e)] = (now, verdict, erreur, vue)
                        out[e] = verdict
                    if len(self._cache) > self._GARDE_MAX:
                        for cle in [c for c, vu in self._cache.items()
                                    if not self._frais(vu, now)]:
                            del self._cache[cle]
        return out

    def _bornes_de_la_sonde(self):
        """Les bornes d'une sonde (une par appel) : celles de l'appelant, ou
        `bornes_du_jour` — une borne illisible ne fait pas tomber la preuve."""
        if self._bornes is not None:
            try:
                return bornes_valides(self._bornes())
            except Exception:  # noqa: BLE001 — la sonde reste possible, sur le jour
                pass
        return bornes_du_jour()

    def _sans_sa_table(self, e):
        """La table que la base ne trouve pas (1146) attend-elle un accord ?
        Celle que ce message nomme, elle seule : la requête peut en nommer
        une que ce profil ne lit pas, et un autre message recopie les mots de
        son auteur. Une base méta muette : non, et le refus reste un refus."""
        if self._attendues is None or _code(e) != 1146:
            return False
        try:
            return not self._attendues().isdisjoint(
                re.findall(r"[\w$]+\.[\w$]+", str(e).lower()))
        except Exception:  # noqa: BLE001
            return False

    def _sonder(self, profil, requetes):
        bornes = (self._bornes_de_la_sonde() if any(periodique(q) for q in requetes.values())
                  else None)
        try:
            conn = self._ouvrir(profil)
        except Exception as e:  # noqa: BLE001 — le profil ne s'ouvre pas : pas de verdict
            erreur = "%s: %s" % (type(e).__name__, e)
            return {emp: (None, erreur, False) for emp in requetes}
        out = {}
        try:
            for emp, requete in requetes.items():
                e = _explain(conn, requete, bornes)
                verdict, erreur = _jugement(e)
                if verdict is False and self._sans_sa_table(e):
                    out[emp] = (None, SANS_SA_TABLE, False)
                    continue
                out[emp] = (verdict, erreur, _lit_une_vue(e))
                if verdict is None:
                    # La connexion ne répond plus : le reste attendra la
                    # prochaine sonde, sans juger sur une base muette.
                    for reste in requetes:
                        out.setdefault(reste, (None, erreur, False))
                    break
        finally:
            _fermer(conn)
        return out


def _du_compte(defn, compte):
    """Vrai si `compte` est l'AUTEUR de la définition (par son id — un email
    change, un id non)."""
    auteur_id = _entier(defn.get("auteur_id"))
    compte_id = _entier(compte.get("id")) if isinstance(compte, dict) else None
    return auteur_id is not None and auteur_id == compte_id


def visible(defn, compte, preuves):
    """Ce compte peut-il lire ce KPI ? True, False — ou None : la preuve n'a
    pas pu se faire. ÉCHEC FERMÉ : None ne sert rien (le socle en fait un
    503, un refus un 403).

    - sans compte (le badge, la ligne de commande) : True ;
    - `prive` : l'AUTEUR seul — et prouvé sous son profil d'aujourd'hui : un
      profil qui a changé, ou perdu un droit, ne relit pas ce que l'ancien
      calculait ;
    - `partage` : quiconque PROUVE la lecture de la requête sous son profil
      (`preuves.lisible`) ;
    - un retrait, une portée inconnue : False."""
    if not compte:
        return True
    if not isinstance(defn, dict) or defn.get("portee") not in PORTEES:
        return False
    if defn.get("portee") == "prive" and not _du_compte(defn, compte):
        return False
    if preuves is None or not isinstance(compte, dict):
        return None
    try:
        return preuves.lisible(compte.get("profil"), defn)
    except Exception:  # noqa: BLE001 — une preuve qui lève ne prouve rien
        return None


def visibles(defns, compte, preuves):
    """Les définitions que ce compte peut lire, dans leur ordre — ÉCHEC
    OUVERT pour une LISTE : une preuve sans verdict retire l'entrée, elle ne
    lève pas (une base muette rend []). Sans compte : toutes. Une seule
    connexion par profil pour tout prouver (`Preuves.prouver`)."""
    defns = [d for d in defns or () if isinstance(d, dict)]
    if not compte:
        return defns
    candidats = [d for d in defns if d.get("portee") in PORTEES
                 and (d.get("portee") == "partage" or _du_compte(d, compte))]
    if not candidats or preuves is None:
        return []
    try:
        verdicts = preuves.prouver(compte.get("profil"), candidats)
    except Exception:  # noqa: BLE001
        return []
    return [d for d in candidats if verdicts.get(_cle_de_preuve(d)) is True]
