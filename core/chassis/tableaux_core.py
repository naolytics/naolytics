"""Les tableaux et « Mon espace » — le châssis (MANAGED par doctrine-core).

Le trou que ce moteur bouche : les onglets du cockpit se déclarent dans le
dépôt (le registre, `PLACEMENT`) — ils disent ce que l'entreprise regarde,
pas ce qu'UNE personne regarde. Celle qui veut ses cartes ensemble — celles
de chaque matin, celles d'une réunion — n'avait aucun geste : elle
retrouvait chaque carte dans son onglet, à chaque fois. Et rien ne
distinguait le tableau que la direction financière engage de celui qu'un
analyste compose pour lui-même.

Un TABLEAU nomme des cartes existantes (des clés de KPI), dans un ordre,
sous un titre ; il vit dans la base méta (`tableaux`), à son propriétaire —
le compte qui l'a composé, jamais une valeur du corps. Trois portées :

- **personnel** : son propriétaire seul le lit ;
- **partagé** : tout compte le lit ;
- **officiel** : tout compte le lit, et il ENGAGE, un domaine ou toute
  l'entreprise — s'il le mérite encore, vérifié à CHAQUE lecture
  (`verifier`). Son propriétaire est actif et tient un MANDAT actif sur son
  domaine (`doctrine_core`, `doctrine_mandats` — ni superadmin ni GRANT n'en
  tiennent lieu) ; sans domaine, le tableau engage toute l'entreprise, et
  son propriétaire est responsable de la BI, ou superadmin
  (`comptes_core.tenaient_la_bi`). Un chiffre connu confirme CHACUNE de ses
  cartes : un module, par une entrée réelle de `calibration.json` que le
  DERNIER rejeu du core installé, récent (`calibration_core.peremption`), a
  rendue `ok` (`calibration_confirmee`) ; un KPI en SQL, par sa validation
  (`references_core.confirmes`). Sinon il reste officiel (rien ne s'écrit à
  la lecture) mais se sert « suspendu », avec ses motifs, et n'engage pas.
  On n'y arrive que par `officialiser`, et il ne se modifie qu'aux mêmes
  conditions.

« Mon espace » est le tableau personnel où un compte ÉPINGLE ses cartes
(`espace = 1`) : au plus un par compte, créé au premier `epingler`, hors de
la liste des tableaux (`lister`), lu par `espace`.

L'ordre des cartes EST la liste rangée (aucune colonne de rang) : une carte
épinglée va en dernier, et `ordonner` range les cartes d'un tableau — « Mon
espace » compris — sans en retirer ni en ajouter aucune (une permutation
stricte de la liste COMPLÈTE, ou `Conflit`).

Un tableau ne donne jamais une donnée : il NOMME des clés. Les lectures
rendent toutes les clés d'un tableau ; qui les sert — le socle, le MCP —
les filtre par la visibilité du LECTEUR (`filtrer_cartes`,
`filtrer_tableau`) et COMPTE les masquées, sans jamais les nommer. À
l'écriture, `permises` borne les clés NOUVELLES à celles que l'auteur lit :
une clé inconnue et une clé hors de son profil reçoivent le même refus —
un tableau ne sert pas à sonder le registre.

Les droits : officialiser un tableau, puis le modifier, c'est son
propriétaire, sous mandat pour un domaine, ou responsable de la BI pour
toute l'entreprise ; modifier les autres, c'est leur propriétaire ;
supprimer, c'est le propriétaire, ou un superadmin qui MODÈRE — il retire,
il ne réécrit jamais ce qu'un autre a composé. Le titre d'un tableau que
d'AUTRES lisent (partagé) ne dit pas « officiel » s'il ne l'est pas : cela
se gagne, cela ne s'écrit pas — un garde-fou de forme ; la portée servie
fait foi. Les refus : ValueError qui NOMME le champ (le socle en fait un
422 ; `NonCalibrees` porte les clés non validées, `Conflit` une écriture
croisée ou une version dépassée — 409), PermissionError pour un droit
(403 ; `SansMandat` quand manque le droit d'engager un domaine, ou
l'entreprise), `TableauInconnu` pour un tableau inconnu, supprimé ou
personnel à un autre compte (404 : l'existence d'un tableau personnel ne se
révèle pas).
Chaque tableau porte sa VERSION (1 à la création, +1 à chaque écriture) :
qui écrit en donnant celle qu'il a lue n'écrit pas par-dessus ce qu'il n'a
pas vu. Deux plafonds par compte, jugés après les refus de champ :
`MAX_TABLEAUX` tableaux vivants, et `PLAFOND_CREATIONS_JOUR` créations sur
24 heures glissantes — « Mon espace » et les supprimés compris : qui
supprime et recompose en boucle bute aussi. Le rapport du mois en compte
trois nombres, jamais un titre ni un compte (`usage`,
`officiels_suspendus`).

Stdlib uniquement, sans ligne de commande. Le moteur ne lit ni le registre
ni les profils : l'appelant lui passe le compte, relu en base, et, pour
écrire, les cartes que ce compte lit (`permises`) et celles qu'il a trouvées
validées (`calibrees`). Famille A : la table se crée à la première
ÉCRITURE (`db_core.meta_table`, MySQL ou SQLite), une lecture n'en crée
jamais — une table absente se lit vide. À la différence des tables de la
doctrine vivante, elle est MODIFIABLE (UPDATE conditionnels, relus quand
MySQL dit 0 : il compte les lignes CHANGÉES) et sa suppression est DOUCE
(`supprime_le`) : un tableau est un outil de lecture, pas une trace, mais
ce qu'on retire garde sa ligne.
"""
import json
import re
import unicodedata
from datetime import datetime, timedelta

from . import (calibration_core, comptes_core, db_core, doctrine_core, kpi_sql_core,
               references_core)

PORTEES = ("personnel", "partage", "officiel")
LIBELLES_PORTEES = {"personnel": "Personnel", "partage": "Partagé", "officiel": "Officiel"}
MAX_CARTES = 48
TITRE_MAX = 120
# La clé d'une carte : celle du registre (un module) ou d'un KPI en SQL
# (`sql_<cle>`) — un segment d'URL, en minuscules.
CLE_RX = r"^[a-z0-9_]{1,64}$"
# Tableaux VIVANTS par compte, « Mon espace » à part : au-delà, la liste que
# chacun lit n'est plus un choix, c'est un stock. Un plafond, pas un verrou :
# deux créations au même instant peuvent le dépasser.
MAX_TABLEAUX = 50
# Les lignes qu'un compte CRÉE sur 24 heures glissantes — tableaux et « Mon
# espace » (qui se recrée après une suppression), les supprimés compris : le
# plafond des vivants ne borne pas qui compose, supprime et recompose. Un
# plafond, pas un verrou, lui non plus.
PLAFOND_CREATIONS_JOUR = 50
TITRE_ESPACE = "Mon espace"
PROPRIETAIRE_MAX = 190
# Une écriture qui se croise avec une autre (deux onglets, le MCP) relit et
# recommence : au plus ce nombre de fois.
_ESSAIS = 4

# `tableaux` : MODIFIABLE, suppression DOUCE. Le propriétaire est un
# INSTANTANÉ (l'email du compte au moment de composer) à côté de son id ;
# `cartes` est le JSON d'une liste de clés dans du MEDIUMTEXT (jamais le type
# JSON : toutes les bases ne l'ont pas) ; `domaine`, `officialise_le` et
# `officialise_par` ne se remplissent que pour un officiel ; `version` compte
# les écritures (1 à la création, +1 à chacune) — le témoin qu'un client
# renvoie, jamais un hachage des cartes, qu'un lecteur sonderait. La colonne
# est dans le DDL qui crée la table : aucune table `tableaux` n'existe sans
# elle, et rien ne l'ajoute après coup.
DDL = {
    "mysql": [
        """
        CREATE TABLE IF NOT EXISTS {t} (
          `id`              BIGINT       NOT NULL AUTO_INCREMENT,
          `titre`           VARCHAR(190) NOT NULL,
          `proprietaire_id` INT          NOT NULL,
          `proprietaire`    VARCHAR(190) NOT NULL,
          `portee`          VARCHAR(16)  NOT NULL,
          `espace`          TINYINT      NOT NULL DEFAULT 0,
          `domaine`         VARCHAR(64)  NULL,
          `cartes`          MEDIUMTEXT   NOT NULL,
          `version`         INT          NOT NULL DEFAULT 1,
          `cree_le`         DATETIME     NOT NULL,
          `modifie_le`      DATETIME     NULL,
          `supprime_le`     DATETIME     NULL,
          `officialise_le`  DATETIME     NULL,
          `officialise_par` VARCHAR(190) NULL,
          PRIMARY KEY (`id`),
          KEY `par_proprietaire` (`proprietaire_id`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
    ],
    "sqlite": [
        """
        CREATE TABLE IF NOT EXISTS {t} (
          id              INTEGER PRIMARY KEY AUTOINCREMENT,
          titre           TEXT NOT NULL,
          proprietaire_id INTEGER NOT NULL,
          proprietaire    TEXT NOT NULL,
          portee          TEXT NOT NULL,
          espace          INTEGER NOT NULL DEFAULT 0,
          domaine         TEXT NULL,
          cartes          TEXT NOT NULL,
          version         INTEGER NOT NULL DEFAULT 1,
          cree_le         TEXT NOT NULL,
          modifie_le      TEXT NULL,
          supprime_le     TEXT NULL,
          officialise_le  TEXT NULL,
          officialise_par TEXT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS {t}_par_proprietaire ON {t} (proprietaire_id)",
    ],
}


# ── les refus qui ne sont pas un champ ──────────────────────────────────────

class TableauInconnu(LookupError):
    """Le tableau n'existe pas, est supprimé, ou est PERSONNEL à un autre
    compte — la même réponse pour les trois (le socle en fait un 404) :
    l'existence d'un tableau personnel ne se révèle pas."""

    def __init__(self, tableau_id=None):
        self.tableau_id = tableau_id
        super().__init__("tableau : le n° %s n'existe pas, a été supprimé, ou est le tableau "
                         "personnel d'un autre compte — à faire : relis la liste des tableaux"
                         % tableau_id)


class NonCalibrees(ValueError):
    """Des cartes d'un tableau officiel (ou à officialiser) ne sont pas
    validées : aucun chiffre connu ne les confirme. `cles`, dans l'ordre du
    tableau. Rien n'est écrit. Le « à faire » dit que ce chiffre ne vient pas
    de la carte elle-même : elle ferait passer un chiffre faux pour vrai."""

    def __init__(self, cles):
        self.cles = list(cles)
        n, une = len(self.cles), len(self.cles) == 1
        vues = ", ".join(self.cles[:12]) + (", et %d autres" % (n - 12) if n > 12 else "")
        en_sql = [c for c in self.cles if c.startswith(kpi_sql_core.PREFIXE)]
        comment = []
        if en_sql:
            comment.append("pour un KPI en SQL, au cockpit, par le responsable de la BI (« Valider "
                           "ce chiffre »)")
        if len(en_sql) < n:
            comment.append("pour une carte du dépôt, par qui maintient l'installation")
        super().__init__(
            "cartes : %d carte%s validée%s (%s) — à faire : retire-%s, ou fais-%s valider avec un "
            "chiffre connu, qui ne vient pas d'%s : %s"
            % (n, " n'est pas" if une else "s ne sont pas", "" if une else "s", vues,
               "la" if une else "les", "la" if une else "les", "elle" if une else "elles",
               " ; ".join(comment)))


class SansMandat(PermissionError):
    """Le compte ne tient aucun mandat ACTIF sur `domaine` — ou, sans domaine
    (None), n'est pas responsable de la BI : un tableau officiel engage
    son domaine, ou toute l'entreprise (403). Le message —
    celui du cockpit, qu'un humain lit — dit où ce droit se donne
    (Administration) ; celui d'un agent (`message(lieu=False)`) ne le dit
    pas : il renvoie à un superadmin, sans lui dire quoi faire. Ce qui reste
    possible sans ce droit dépend du tableau — `officiel` : le domaine de
    l'officiel en cause (vide : toute l'entreprise), None pour un tableau
    qui ne l'est pas encore : à officialiser, il reste tel qu'il est ;
    officiel, sans le droit de son domaine, il ne se modifie plus — un
    officiel le reste : on le supprime, ou on en compose un autre ; déplacé
    vers un domaine sans mandat, il reste sur le sien."""

    def __init__(self, domaine, officiel=None):
        self.domaine = domaine
        self.officiel = officiel
        super().__init__(self.message())

    def message(self, lieu=True):
        if self.officiel is None:
            sinon = ", ou garde ce tableau tel qu'il est"
        elif self.officiel == (self.domaine or ""):
            sinon = (" ; sans lui, ce tableau ne se modifie plus : supprime-le, ou compose-en un "
                     "autre, partagé")
        elif self.officiel:
            sinon = " ; sans lui, ce tableau reste sur son domaine, « %s »" % self.officiel
        else:
            sinon = " ; sans lui, ce tableau reste officiel pour toute l'entreprise"
        if self.domaine is None:
            # Déjà officiel pour toute l'entreprise, il ne change pas de domaine sans ce droit.
            choix = "" if self.officiel == "" else "choisis le domaine d'un mandat que tu as, %s" \
                % ("ou " if self.officiel else "")
            return ("domaine : ton compte n'est pas responsable de la BI, et sans domaine, un "
                    "tableau officiel vaut pour toute l'entreprise — à faire : %sdemande ce droit "
                    "à un superadmin%s%s"
                    % (choix, " (Administration › Comptes)" if lieu else "", sinon))
        return ("domaine : ton compte n'a pas de mandat actif sur « %s », et un tableau officiel "
                "engage son domaine — à faire : demande ce mandat à un superadmin%s%s"
                % (self.domaine, ", qui nomme les responsables de ce domaine au cockpit "
                                 "(Administration › Groupes)" if lieu else "", sinon))


class Conflit(ValueError):
    """Le tableau a changé entre la lecture et l'écriture (un autre onglet,
    le MCP), ou depuis la version que le client a lue : rien n'est écrit
    par-dessus ce qu'on n'a pas lu. Le socle en fait un 409 ; c'est aussi
    une ValueError."""


# ── outillage ───────────────────────────────────────────────────────────────

_CLE = re.compile(CLE_RX)
_DOMAINE = re.compile(doctrine_core.DOMAINE_RX)
_RANG_PORTEE = {"officiel": 0, "partage": 1, "personnel": 2}
# Le mot « officiel » et ses formes, en mot entier, sur un titre aplati
# (`_plat` : minuscules, sans accents) — sauf nié juste avant : « non
# officiel », « non-officiel », « pas officiel » disent le contraire.
_MOT_OFFICIEL = re.compile(r"\bofficiel(?:le)?s?\b")
_NEGATION = re.compile(r"(?:\bnon[\s-]*|\bpas\s+)$")
# Pourquoi un officiel ne sert pas « engagé » (`verifier`) : des motifs
# FIXES — jamais un nom de carte ni de compte : le droit de son
# propriétaire, un dernier rejeu trop vieux (ou daté dans le futur), une
# carte qu'aucun chiffre connu ne confirme (ou aucun rejeu du core
# installé : `aucun_rejeu`).
MOTIFS_SUSPENDU = ("mandat", "rejeu", "calibration")


def _t(meta_db=None, dialect="mysql"):
    return db_core.meta_table("tableaux", dialect=dialect, meta_db=meta_db)


_ph = db_core.ph


_exec = db_core.executer


_table_absente = db_core.table_absente


def assurer_schema(conn_factory, meta_db=None, dialect="mysql"):
    """Crée la table si elle manque — seules les ÉCRITURES l'appellent
    (`creer`, et `epingler` quand il crée « Mon espace »)."""
    t = _t(meta_db, dialect)
    for stmt in DDL[dialect]:
        db_core.creer_table(conn_factory, stmt.format(t=t))


def _dt(v):
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    return str(v)[:19] if v else None


def _plat(texte):
    """Minuscules, sans accents : « Partagé » et « partage » sont la même
    portée pour qui écrit."""
    decompose = unicodedata.normalize("NFKD", texte if isinstance(texte, str) else "")
    return "".join(c for c in decompose if unicodedata.category(c) != "Mn").lower()


def _json_cartes(cartes):
    """La forme rangée d'une liste de clés : compacte et stable — elle sert
    aussi de témoin aux écritures conditionnelles."""
    return json.dumps(list(cartes), separators=(",", ":"))


def _ensemble(valeurs):
    """Des clés — des chaînes, ou des KPI (`{"key": …}`) — en ensemble."""
    if valeurs is None:
        return frozenset()
    if isinstance(valeurs, str):
        valeurs = (valeurs,)
    out = set()
    for v in valeurs:
        if isinstance(v, dict):
            v = v.get("key")
        if isinstance(v, str) and v.strip():
            out.add(v.strip())
    return frozenset(out)


def _juge(critere):
    """None → aucun filtre ; un appelable (`visible(cle) -> bool`) → lui ;
    une collection de clés (ou de KPI) → l'appartenance."""
    if critere is None:
        return None
    if callable(critere):
        return critere
    ens = _ensemble(critere)
    return ens.__contains__


def _verdict(juge, cle):
    """Un juge qui lève ne laisse rien passer : une carte qu'on ne sait pas
    juger ne se montre pas, une clé qu'on ne sait pas juger n'entre pas."""
    if juge is None:
        return True
    try:
        return bool(juge(cle))
    except Exception:  # noqa: BLE001
        return False


# ── ce qui entre ────────────────────────────────────────────────────────────

def _compte(compte):
    """(id, email, superadmin) d'un compte ACTIF — la ligne de `comptes`,
    relue en base par l'appelant ; sinon ValueError. Le propriétaire d'un
    tableau est ce compte, jamais une valeur de l'entrée."""
    faute = ValueError("compte : il faut un compte actif — à faire : connecte-toi avec ton compte "
                       "du cockpit (un compte fermé ne compose plus de tableau, et la connexion de "
                       "l'instance n'en a pas)")
    if not isinstance(compte, dict):
        raise faute
    actif = compte.get("actif")
    if actif is None or isinstance(actif, str) or not bool(actif):
        raise faute
    if isinstance(compte.get("id"), bool):
        raise faute
    try:
        cid = int(compte.get("id"))
    except (TypeError, ValueError):
        raise faute from None
    email = compte.get("email")
    email = email.strip() if isinstance(email, str) else ""
    if cid <= 0 or not email:
        raise faute
    sa = compte.get("superadmin")
    return cid, email[:PROPRIETAIRE_MAX], isinstance(sa, int) and bool(sa)


def _numero(valeur):
    """Le numéro d'un tableau (entier, ou chiffres), ou ValueError — sans
    recopier ce qui n'est pas un numéro."""
    faute = ValueError("tableau : un numéro est attendu — à faire : le numéro d'un tableau de la "
                       "liste")
    if isinstance(valeur, bool):
        raise faute
    if isinstance(valeur, int):
        n = valeur
    elif isinstance(valeur, str) and re.fullmatch(r"\s*\d{1,18}\s*", valeur):
        n = int(valeur)
    else:
        raise faute
    if n <= 0:
        raise faute
    return n


def _entree(entree):
    if not isinstance(entree, dict):
        raise ValueError("entree : un objet est attendu (titre, cartes, portee)")
    return entree


def _titre(valeur):
    """Le titre, sans blancs autour : une ligne sans marque invisible — un
    emoji composé, qui a besoin d'une largeur nulle, est refusé avec
    elle —, 1 à `TITRE_MAX` caractères, ni secret ni adresse
    (`doctrine_core.controler_texte`) — il se lit par tout compte qui voit
    une carte du tableau quand il est partagé."""
    conseil = "un titre d'une ligne, %d caractères au plus" % TITRE_MAX
    t = valeur.strip() if isinstance(valeur, str) else ""
    if not t:
        raise ValueError("titre : vide ou absent — à faire : %s" % conseil)
    if len(t) > TITRE_MAX:
        raise ValueError("titre : %d caractères, %d au plus — à faire : %s"
                         % (len(t), TITRE_MAX, conseil))
    # Ce qu'il affiche est ce qu'il est — la règle des champs d'une ligne du
    # core (`doctrine_core.hors_d_une_ligne`) : ni caractère de contrôle, ni
    # saut de ligne d'une autre écriture (NEL, séparateurs de ligne et de
    # paragraphe : `splitlines` les voit), ni marque invisible — une marque
    # bidi qui retourne l'affichage, une largeur nulle qui cacherait un mot
    # (« offi<largeur nulle>ciel » se lirait « officiel »).
    if doctrine_core.hors_d_une_ligne(t):
        raise ValueError("titre : une seule ligne, sans caractère de contrôle ni marque invisible "
                         "(bidi, largeur nulle) — à faire : %s" % conseil)
    doctrine_core.controler_texte(t, "titre")
    return t


def _dit_officiel(titre):
    """Le titre se dit-il « officiel » ? (officiel, officielle, officiels,
    officielles — mot entier, casse et accents ignorés : « officieux »,
    « officiel2026 » et « super_officiel » passent), sauf nié juste avant :
    « non officiel », « non-officiel », « pas officiel » passent. Un
    garde-fou de FORME : c'est la portée servie qui fait foi."""
    plat = _plat(titre)
    return any(not _NEGATION.search(plat[:m.start()]) for m in _MOT_OFFICIEL.finditer(plat))


def _exiger_titre_modeste(titre, portee):
    """Le titre d'un tableau que d'AUTRES lisent (`portee` : partage) et qui
    n'est PAS officiel ne dit pas « officiel » (`_dit_officiel`) : cela se
    gagne (`officialiser`), cela ne s'écrit pas — un lecteur ne
    distinguerait pas le titre de la portée. Un tableau personnel, que son
    propriétaire seul lit, est libre."""
    if portee == "partage" and _dit_officiel(titre):
        raise ValueError("titre : le mot « officiel » est réservé — à faire : un titre sans ce "
                         "mot ; un tableau devient officiel avec « Rendre officiel »")


def _version(valeur):
    """La version du tableau que le client a LUE (un entier, 1 au moins), ou
    None s'il n'en dit rien : les témoins relus suffisent. Autre chose :
    ValueError, qui ne la recopie pas."""
    if valeur is None:
        return None
    if isinstance(valeur, bool) or not isinstance(valeur, int) or valeur < 1:
        raise ValueError("version : un entier est attendu — à faire : la version que la lecture "
                         "du tableau donne, ou rien")
    return valeur


def _cartes(valeur):
    """Les clés d'un tableau, dans l'ordre : une liste, ou « cle_a, cle_b ».
    Normalisées (blancs, minuscules), dédoublonnées, `MAX_CARTES` au plus.
    Le refus nomme la POSITION d'une clé difforme, jamais sa valeur."""
    if valeur is None:
        return []
    if isinstance(valeur, str):
        items = [x for x in re.split(r"[\s,;]+", valeur) if x]
    elif isinstance(valeur, (list, tuple)):
        items = list(valeur)
    else:
        raise ValueError("cartes : une liste de clés est attendue (ou « cle_a, cle_b ») — à faire "
                         ": les clés des cartes, dans l'ordre où les montrer")
    out, vues = [], set()
    for i, x in enumerate(items, 1):
        c = x.strip().lower() if isinstance(x, str) else ""
        if not _CLE.fullmatch(c):
            raise ValueError("cartes : la n° %d n'est pas une clé de carte — à faire : des "
                             "minuscules sans accent, des chiffres et _ , 64 caractères au plus "
                             "(ex. ca_mensuel)" % i)
        if c in vues:
            continue
        vues.add(c)
        out.append(c)
        if len(out) > MAX_CARTES:
            raise ValueError("cartes : plus de %d cartes — à faire : garde celles qui servent, ou "
                             "compose deux tableaux" % MAX_CARTES)
    return out


def _cle(valeur):
    """La clé d'UNE carte (épingler, désépingler)."""
    c = valeur.strip().lower() if isinstance(valeur, str) else ""
    if not c:
        raise ValueError("cle : vide — à faire : la clé d'une carte (ex. ca_mensuel)")
    if not _CLE.fullmatch(c):
        raise ValueError("cle : forme invalide — à faire : des minuscules sans accent, des "
                         "chiffres et _ , 64 caractères au plus (ex. ca_mensuel)")
    return c


def _portee(valeur):
    """La portée demandée — None si l'entrée n'en dit rien ; accents et
    casse ignorés (« Partagé » → `partage`)."""
    if valeur is None or (isinstance(valeur, str) and not valeur.strip()):
        return None
    p = _plat(valeur).strip() if isinstance(valeur, str) else ""
    if p not in PORTEES:
        raise ValueError("portee : inconnue — à faire : personnel ou partage (un tableau devient "
                         "officiel avec « Rendre officiel »)")
    return p


def _refus_officiel():
    return ValueError("portee : un tableau devient officiel avec « Rendre officiel », si ton "
                      "compte en a le droit — à faire : compose-le personnel ou partagé, puis "
                      "rends-le officiel")


def _domaine(valeur):
    """Le domaine d'un mandat, normalisé (`doctrine_core.DOMAINE_RX`) ; vide
    → None : toute l'entreprise."""
    d = valeur.strip().lower() if isinstance(valeur, str) else valeur
    if d is None or d == "":
        return None
    if not isinstance(d, str) or not _DOMAINE.fullmatch(d):
        raise ValueError("domaine : forme invalide — à faire : un mot de 2 à 64 caractères, "
                         "minuscules sans accent, chiffres, _ ou - , qui commence par une lettre "
                         "(ex. finance)")
    return d


def _exiger_permises(cartes, permises, deja=(), champ="cartes"):
    """Les clés NOUVELLES (hors `deja`, celles que le tableau portait) sont
    des cartes que l'auteur lit (`permises`) ; sans `permises`, rien n'est
    jugé ici. Une clé inconnue et une clé hors du profil : le même refus."""
    juge = _juge(permises)
    if juge is None:
        return
    for c in cartes:
        if c not in deja and not _verdict(juge, c):
            raise ValueError("%s : « %s » n'est pas une carte que ton profil voit — à faire : une "
                             "clé de la liste des KPI (son « Nom technique », dans le détail du "
                             "chiffre, ou list_kpis)"
                             % (champ, c))


def _mandat_de(mandat, cid, domaine):
    """Vrai pour un mandat ACTIF de ce compte sur ce domaine (la forme de
    `doctrine_core.mandat_actif`)."""
    if not isinstance(mandat, dict) or mandat.get("retire_le"):
        return False
    try:
        if isinstance(mandat.get("compte_id"), bool) or int(mandat.get("compte_id")) != cid:
            return False
    except (TypeError, ValueError):
        return False
    return str(mandat.get("domaine") or "").strip().lower() == domaine


def _exiger_mandat(conn_factory, compte, domaine, mandat, meta_db, dialect, officiel=None):
    """Le mandat actif du compte sur ce domaine — ou, sans domaine, le droit
    de faire évoluer la BI (`comptes_core.tient_la_bi`) : sinon `SansMandat`
    (une PermissionError). `mandat` : celui que l'appelant a lu
    (`doctrine_core.mandat_actif`), vérifié ; None : lu ici, dans la même
    base. `officiel` : le domaine du tableau s'il est déjà officiel — le
    message du refus en dépend, pas le refus."""
    if domaine is None:
        tenu = comptes_core.tient_la_bi(conn_factory, compte, meta_db, dialect)
    else:
        cid = int(compte["id"])
        if mandat is None:
            mandat = doctrine_core.mandat_actif(conn_factory, cid, domaine, meta_db, dialect)
        tenu = _mandat_de(mandat, cid, domaine)
    if not tenu:
        raise SansMandat(domaine, officiel)


def _exiger_calibrees(cartes, calibrees):
    """Un officiel porte au moins une carte, et un chiffre connu confirme
    chacune (`calibrees` : les clés que l'appelant a lues ; None : aucune)."""
    if not cartes:
        raise ValueError("cartes : un tableau officiel contient au moins une carte — à faire : "
                         "ajoute les cartes validées qu'il doit montrer")
    ens = _ensemble(calibrees)
    manquantes = [c for c in cartes if c not in ens]
    if manquantes:
        raise NonCalibrees(manquantes)


# ── les lignes ──────────────────────────────────────────────────────────────

def _entier(v):
    if isinstance(v, bool):
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _est_espace(row):
    return _entier(row.get("espace")) == 1


def _vivante(row):
    return row is not None and not row.get("supprime_le")


def _portee_de(row):
    """La portée d'une ligne, jugée en Python, à la lettre : « Mon espace »
    est personnel quoi que dise sa colonne, et toute valeur que le moteur
    n'écrit pas (« Partage », « partagé ») vaut personnel — son
    propriétaire seul la lit. La collation de MySQL confondrait ce que la
    démonstration distingue : Python tranche, pareil partout."""
    if _est_espace(row):
        return "personnel"
    p = str(row.get("portee") or "").strip()
    return p if p in PORTEES else "personnel"


def _lisible(row, cid):
    """Vivante, et à ce compte ou partagée ou officielle."""
    return _vivante(row) and (_entier(row.get("proprietaire_id")) == cid
                              or _portee_de(row) in ("partage", "officiel"))


def _cartes_lues(v):
    """La liste rangée ; une valeur illisible → [] (et une clé difforme ne
    se sert pas)."""
    if not v:
        return []
    try:
        x = json.loads(v) if isinstance(v, (str, bytes, bytearray)) else v
    except ValueError:
        return []
    if not isinstance(x, list):
        return []
    out = []
    for c in x:
        if isinstance(c, str) and _CLE.fullmatch(c) and c not in out:
            out.append(c)
    return out[:MAX_CARTES]


def _servi(row, cid, superadmin, domaines=frozenset()):
    """Une ligne → le tableau servi, pour le compte qui lit :

        {"id", "titre", "portee", "espace" (bool), "domaine", "cartes"
         (TOUTES les clés), "proprietaire" (email), "proprietaire_id",
         "cree_le", "modifie_le", "officialise_le", "officialise_par",
         "version", "modifiable", "supprimable"}

    `version` : le témoin des écritures (1 à la création, +1 à chacune) ;
    `modifiable` : le propriétaire — pour un officiel, tant qu'il en a le
    droit (`domaines` : ceux du lecteur, `_domaines`) ;
    `supprimable` : le propriétaire, ou un superadmin."""
    portee = _portee_de(row)
    proprio = _entier(row.get("proprietaire_id"))
    a_moi = proprio == cid
    domaine = str(row.get("domaine") or "").strip().lower() or None
    return {"id": int(row["id"]), "titre": row.get("titre") or "", "portee": portee,
            "espace": _est_espace(row), "domaine": domaine,
            "cartes": _cartes_lues(row.get("cartes")),
            "proprietaire": row.get("proprietaire") or None, "proprietaire_id": proprio,
            "cree_le": _dt(row.get("cree_le")), "modifie_le": _dt(row.get("modifie_le")),
            "officialise_le": _dt(row.get("officialise_le")),
            "officialise_par": row.get("officialise_par") or None,
            "version": _entier(row.get("version")),
            "modifiable": a_moi and (portee != "officiel" or domaine in domaines),
            "supprimable": a_moi or superadmin}


def _ligne(conn_factory, tid, meta_db, dialect):
    """La ligne brute d'un numéro (supprimée comprise), ou None — table
    absente comprise."""
    try:
        return _exec(conn_factory, "SELECT * FROM %s WHERE `id`=%s"
                     % (_t(meta_db, dialect), _ph(dialect)), (tid,), fetch="one")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return None
        raise


def _a_lire(conn_factory, tid, cid, meta_db, dialect):
    """La ligne d'un tableau que ce compte LIT, ou `TableauInconnu`."""
    row = _ligne(conn_factory, tid, meta_db, dialect)
    if not _lisible(row, cid):
        raise TableauInconnu(tid)
    return row


def _lignes_espace(conn_factory, cid, meta_db, dialect):
    """Les « Mon espace » vivants d'un compte, le plus ancien d'abord — il
    n'y en a qu'un, sauf une création croisée que `epingler` résorbe ; le
    premier fait foi."""
    try:
        rows = _exec(conn_factory, "SELECT * FROM %s WHERE `proprietaire_id`=%s AND `espace`=1 "
                     "AND `supprime_le` IS NULL ORDER BY `id`"
                     % (_t(meta_db, dialect), _ph(dialect)), (cid,), fetch="all")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return []
        raise
    return [r for r in rows if _vivante(r) and _est_espace(r)
            and _entier(r.get("proprietaire_id")) == cid]


def _domaines(conn_factory, compte, meta_db, dialect):
    """Ce que ce compte peut engager : les domaines de ses mandats actifs, et
    None — toute l'entreprise — s'il est responsable de la BI. Au mieux : une
    lecture en panne n'en donne aucun (rien n'est alors modifiable)."""
    try:
        tenus = {m["domaine"] for m in doctrine_core.mandats(
            conn_factory, compte_id=int(compte["id"]), actifs=True, meta_db=meta_db,
            dialect=dialect) if m.get("domaine")}
        if comptes_core.tient_la_bi(conn_factory, compte, meta_db, dialect):
            tenus.add(None)
        return frozenset(tenus)
    except Exception:  # noqa: BLE001
        return frozenset()


def _inserer(conn_factory, valeurs, meta_db, dialect):
    ph = _ph(dialect)
    return int(_exec(conn_factory, "INSERT INTO %s (%s) VALUES (%s)"
                     % (_t(meta_db, dialect), ", ".join("`%s`" % c for c in valeurs),
                        ", ".join([ph] * len(valeurs))),
                     tuple(valeurs.values()), fetch="id"))


def _maj(conn_factory, tid, valeurs, temoins, meta_db, dialect):
    """UPDATE d'un tableau vivant, CONDITIONNEL : `temoins` ({colonne: valeur
    brute lue} — la `version` lue en est) doivent être encore là — sinon rien
    n'est écrit. Chaque écriture ajoute 1 à `version`. → le nombre de lignes
    que la base dit touchées (0 se relit)."""
    ph = _ph(dialect)
    conditions = ["`id`=%s" % ph, "`supprime_le` IS NULL"]
    conditions.extend("`%s`=%s" % (c, ph) for c in temoins)
    poses = ["`%s`=%s" % (c, ph) for c in valeurs] + ["`version`=`version`+1"]
    return _exec(conn_factory, "UPDATE %s SET %s WHERE %s"
                 % (_t(meta_db, dialect), ", ".join(poses), " AND ".join(conditions)),
                 tuple(valeurs.values()) + (tid,) + tuple(temoins.values()), fetch="n")


def _ordre(t):
    return (_RANG_PORTEE.get(t["portee"], 3), _plat(t["titre"]).strip(), t["id"])


# ── lire ────────────────────────────────────────────────────────────────────

def lister(conn_factory, compte, meta_db=None, dialect="mysql"):
    """Les tableaux que ce compte lit : les siens (personnels, partagés,
    officiels) et tous les partagés et officiels des autres — vivants,
    « Mon espace » à part (`espace`). Officiels d'abord, puis partagés,
    puis personnels ; par titre dans chaque portée, accents et casse
    ignorés. Chacun dans la forme servie (`modifiable`, `supprimable` pour
    CE compte), avec TOUTES ses cartes : à filtrer par la visibilité du
    lecteur avant de servir (`filtrer_tableau`). Table absente : [] ;
    jamais de création."""
    cid, _, superadmin = _compte(compte)
    ph = _ph(dialect)
    try:
        rows = _exec(conn_factory,
                     "SELECT * FROM %s WHERE `supprime_le` IS NULL AND `espace`=0 AND "
                     "(`proprietaire_id`=%s OR `portee` IN (%s, %s)) ORDER BY `id`"
                     % (_t(meta_db, dialect), ph, ph, ph),
                     (cid, "partage", "officiel"), fetch="all")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return []
        raise
    rows = [r for r in rows if _lisible(r, cid) and not _est_espace(r)]
    domaines = frozenset()
    if any(_entier(r.get("proprietaire_id")) == cid and _portee_de(r) == "officiel"
           for r in rows):
        domaines = _domaines(conn_factory, compte, meta_db, dialect)
    return sorted((_servi(r, cid, superadmin, domaines) for r in rows), key=_ordre)


def premier_officiel(conn_factory, meta_db=None, dialect="mysql"):
    """Quand le premier tableau OFFICIEL vivant l'est devenu (`officialise_le`
    le plus ancien, « AAAA-MM-JJ HH:MM:SS »), ou None — le moment où la
    valeur se voit, que le cockpit saisit pour proposer au dirigeant
    d'inviter. Une seule lecture, aucune carte ; table absente : None."""
    ph = _ph(dialect)
    try:
        row = _exec(conn_factory,
                    "SELECT MIN(`officialise_le`) AS `premier` FROM %s WHERE `supprime_le` IS NULL "
                    "AND `espace`=0 AND `portee`=%s AND `officialise_le` IS NOT NULL"
                    % (_t(meta_db, dialect), ph), ("officiel",), fetch="one")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return None
        raise
    premier = (row or {}).get("premier")
    return _dt(premier) if premier else None


def espace(conn_factory, compte, meta_db=None, dialect="mysql"):
    """« Mon espace » de ce compte (la forme servie, toutes ses cartes), ou
    None s'il n'a encore rien épinglé. Table absente : None."""
    cid, _, superadmin = _compte(compte)
    lignes = _lignes_espace(conn_factory, cid, meta_db, dialect)
    return _servi(lignes[0], cid, superadmin) if lignes else None


def tableau(conn_factory, tableau_id, compte, meta_db=None, dialect="mysql"):
    """Un tableau que ce compte LIT (le sien, ou partagé, ou officiel), dans
    la forme servie — ou None : inconnu, supprimé, personnel à un autre
    compte. Un numéro difforme : ValueError."""
    cid, _, superadmin = _compte(compte)
    tid = _numero(tableau_id)
    row = _ligne(conn_factory, tid, meta_db, dialect)
    if not _lisible(row, cid):
        return None
    domaines = frozenset()
    if _entier(row.get("proprietaire_id")) == cid and _portee_de(row) == "officiel":
        domaines = _domaines(conn_factory, compte, meta_db, dialect)
    return _servi(row, cid, superadmin, domaines)


# ── écrire ──────────────────────────────────────────────────────────────────

def _plafond(conn_factory, cid, meta_db, dialect):
    try:
        row = _exec(conn_factory, "SELECT COUNT(*) AS `n` FROM %s WHERE `proprietaire_id`=%s AND "
                    "`espace`=0 AND `supprime_le` IS NULL" % (_t(meta_db, dialect), _ph(dialect)),
                    (cid,), fetch="one")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return
        raise
    if int((row or {}).get("n") or 0) >= MAX_TABLEAUX:
        raise ValueError("plafond : %d tableaux par compte, atteint — à faire : supprime ceux qui "
                         "ne servent plus, ou réunis-en plusieurs en un" % MAX_TABLEAUX)


def _plafond_creations(conn_factory, cid, quand, meta_db, dialect):
    """ValueError quand ce compte a déjà CRÉÉ `PLAFOND_CREATIONS_JOUR` lignes
    dans les 24 heures qui précèdent `quand` (un datetime) — tableaux et
    « Mon espace », les supprimés compris : composer, supprimer et
    recomposer compte à chaque fois. Une création d'il y a 24 h tout juste
    compte encore ; plus ancienne, non. Table absente : rien n'a encore été
    composé."""
    try:
        row = _exec(conn_factory, "SELECT COUNT(*) AS `n` FROM %s WHERE `proprietaire_id`=%s AND "
                    "`cree_le`>=%s" % (_t(meta_db, dialect), _ph(dialect), _ph(dialect)),
                    (cid, _dt(quand - timedelta(hours=24))), fetch="one")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return
        raise
    if int((row or {}).get("n") or 0) >= PLAFOND_CREATIONS_JOUR:
        raise ValueError("plafond : %d tableaux composés en 24 h — à faire : réessaie demain, ou "
                         "modifie un de ceux que tu as" % PLAFOND_CREATIONS_JOUR)


def creer(conn_factory, entree, compte, *, permises=None, meta_db=None, dialect="mysql",
          now=None):
    """Compose un tableau et le rend (forme servie). `entree` : `titre`,
    `cartes` (liste ou « cle_a, cle_b »), `portee` (personnel par défaut,
    ou partage — « officiel » se gagne par `officialiser`). Le propriétaire
    est `compte` (la ligne de `comptes`, relue par l'appelant) : ce que
    l'entrée dit d'un propriétaire, d'un espace ou d'un domaine est ignoré.
    `permises` : les cartes que le compte lit (`visible(cle)`, ou une
    collection de clés) — sans elle, les clés ne sont pas jugées ici.

    Refus, dans cet ordre, chacun nommant son champ : compte, titre, cartes,
    portee, le titre d'un partagé qui dit « officiel » (cela se gagne ; un
    personnel est libre), cartes hors du profil, plafond (`MAX_TABLEAUX`,
    puis les créations des 24 dernières heures, `PLAFOND_CREATIONS_JOUR`).
    La table se crée ici, après les refus : un refus n'écrit rien. Le
    tableau naît en version 1."""
    cid, email, superadmin = _compte(compte)
    entree = _entree(entree)
    titre = _titre(entree.get("titre"))
    cartes = _cartes(entree.get("cartes"))
    portee = _portee(entree.get("portee")) or "personnel"
    if portee == "officiel":
        raise _refus_officiel()
    _exiger_titre_modeste(titre, portee)
    _exiger_permises(cartes, permises)
    quand = now or datetime.now()
    _plafond(conn_factory, cid, meta_db, dialect)
    _plafond_creations(conn_factory, cid, quand, meta_db, dialect)
    assurer_schema(conn_factory, meta_db, dialect)
    tid = _inserer(conn_factory, {"titre": titre, "proprietaire_id": cid, "proprietaire": email,
                                  "portee": portee, "espace": 0, "cartes": _json_cartes(cartes),
                                  "version": 1, "cree_le": _dt(quand)}, meta_db, dialect)
    row = _ligne(conn_factory, tid, meta_db, dialect)
    if not _vivante(row):
        raise TableauInconnu(tid)
    return _servi(row, cid, superadmin)


def _donne(valeur):
    """Un champ que l'entrée DONNE : ni absent, ni None, ni un texte blanc."""
    return valeur is not None and not (isinstance(valeur, str) and not valeur.strip())


def _refus_autre_compte(tid):
    """Le refus d'une écriture sur le tableau d'un AUTRE compte (403) : seul
    son propriétaire le modifie — un superadmin qui modère le supprime, il
    ne le réécrit pas. Le socle le lève aussi, avant tout travail."""
    return PermissionError("tableau : le n° %d est à un autre compte, et seul son propriétaire "
                           "peut le modifier — à faire : compose le tien avec ses cartes" % tid)


def _conflit(tid):
    return Conflit("tableau : le n° %d a changé entre-temps (dans un autre onglet, par exemple) — "
                   "à faire : relis-le, puis recommence" % tid)


def _exiger_version(lue, avant):
    """La version que le client a lue (`_version`) est celle du tableau :
    sinon `Conflit` — il a changé depuis, et rien ne s'écrit par-dessus ce
    que le client n'a pas vu. Sans version (le client n'en donne pas) : rien
    ici, les témoins relus jugent. → la version à mettre au témoin de
    l'UPDATE."""
    if lue is not None and lue != avant["version"]:
        raise _conflit(avant["id"])
    return lue if lue is not None else avant["version"]


def modifier(conn_factory, tableau_id, entree, compte, *, calibrees=None, mandat=None,
             permises=None, meta_db=None, dialect="mysql", now=None):
    """Réécrit un tableau de ce compte et le rend (forme servie). `entree` :
    ce qui change — `titre`, `cartes`, `portee` (personnel ↔ partage) ; un
    champ absent, None ou blanc reste tel quel (`cartes: []` écrit la liste
    vide ; le socle y a d'abord rajouté les cartes hors du profil de
    l'auteur, `server_core.garder_masquees` : elles restent) — et
    `version`, celle que le client a LUE (facultative). Seul le
    PROPRIÉTAIRE modifie. Un OFFICIEL ne se modifie que par qui pourrait
    l'engager : sous un mandat actif sur son domaine (`mandat`, ou lu ici),
    ou, sans domaine, par le responsable de la BI. Il reste officiel, et
    toutes ses cartes validées (`calibrees` ; `NonCalibrees` sinon). « Mon
    espace » ne change que ses cartes : il garde son nom et reste personnel.
    Un tableau qui n'est pas
    officiel, renommé ou changé de portée, ne se titre pas « officiel »
    s'il est — ou devient — partagé (un personnel est libre). `permises`
    juge les clés NOUVELLES seulement : celles que le tableau portait
    restent, même hors du profil de l'auteur (qui les renvoie pour les
    garder).

    Dans cet ordre : le compte, le numéro, l'entrée (un objet), la forme de
    la `version`, le tableau que ce compte lit (`TableauInconnu`), le
    PROPRIÉTAIRE (PermissionError), la version lue (`Conflit`, même pour une
    entrée qui ne changerait rien), pour un officiel le droit de l'engager
    (`SansMandat`), puis les champs. L'écriture est conditionnelle à
    l'état relu — portée, cartes et VERSION (celle que le client donne,
    sinon celle relue ici) : `Conflit` si un autre geste l'a changé
    entre-temps. Une entrée qui ne change rien n'écrit rien."""
    cid, _, superadmin = _compte(compte)
    tid = _numero(tableau_id)
    entree = _entree(entree)
    lue = _version(entree.get("version"))
    row = _a_lire(conn_factory, tid, cid, meta_db, dialect)
    avant = _servi(row, cid, superadmin)
    if avant["proprietaire_id"] != cid:
        raise _refus_autre_compte(tid)
    temoin = _exiger_version(lue, avant)
    domaines = frozenset()
    if avant["portee"] == "officiel":
        _exiger_mandat(conn_factory, compte, avant["domaine"], mandat, meta_db, dialect,
                       officiel=avant["domaine"] or "")
        domaines = frozenset((avant["domaine"],))
    titre = _titre(entree.get("titre")) if _donne(entree.get("titre")) else avant["titre"]
    cartes = _cartes(entree.get("cartes")) if _donne(entree.get("cartes")) else avant["cartes"]
    portee = _portee(entree.get("portee")) or avant["portee"]
    if avant["espace"]:
        if titre != avant["titre"]:
            raise ValueError("titre : « %s » garde son nom — à faire : « Partager comme tableau » "
                             "en fait un nouveau, que tu peux nommer" % TITRE_ESPACE)
        if portee != "personnel":
            raise ValueError("portee : « %s » reste personnel — à faire : « Partager comme "
                             "tableau » en crée un nouveau, partagé" % TITRE_ESPACE)
    elif avant["portee"] == "officiel":
        if portee != "officiel":
            raise ValueError("portee : un tableau officiel le reste — à faire : supprime-le pour "
                             "le retirer, ou compose un autre tableau, partagé")
    elif portee == "officiel":
        raise _refus_officiel()
    elif _donne(entree.get("titre")) or _donne(entree.get("portee")):
        _exiger_titre_modeste(titre, portee)
    _exiger_permises(cartes, permises, deja=avant["cartes"])
    if avant["portee"] == "officiel":
        _exiger_calibrees(cartes, calibrees)
    if (titre, cartes, portee) == (avant["titre"], avant["cartes"], avant["portee"]):
        return _servi(row, cid, superadmin, domaines)
    n = _maj(conn_factory, tid, {"titre": titre, "cartes": _json_cartes(cartes), "portee": portee,
                                 "modifie_le": _dt(now or datetime.now())},
             {"proprietaire_id": cid, "portee": row.get("portee"), "cartes": row.get("cartes"),
              "version": temoin}, meta_db, dialect)
    apres = _ligne(conn_factory, tid, meta_db, dialect)
    if not _vivante(apres):
        raise TableauInconnu(tid)
    vu = _servi(apres, cid, superadmin, domaines)
    if not n and (vu["titre"], vu["cartes"], vu["portee"]) != (titre, cartes, portee):
        raise _conflit(tid)
    return vu


def _ensemble_change(avant):
    """Le refus d'un ordre qui ne range pas EXACTEMENT les cartes du tableau
    (409) : une carte épinglée, retirée ou devenue visible depuis la lecture
    du client — ou un client qui en oublie une. Ordonner ne retire ni
    n'ajoute : rien ne s'écrit, la page se relit."""
    quoi = "« %s »" % TITRE_ESPACE if avant["espace"] else "le n° %d" % avant["id"]
    return Conflit("cartes : cet ordre ne correspond plus aux cartes de %s (l'une a pu être "
                   "épinglée ou retirée entre-temps), et ranger n'en ajoute ni n'en retire — à "
                   "faire : relis-le, puis recommence" % quoi)


def ordonner(conn_factory, tableau_id, cartes, compte, *, version=None, mandat=None,
             meta_db=None, dialect="mysql", now=None):
    """Range les cartes d'un tableau de ce compte — « Mon espace » compris —
    dans un nouvel ordre, et le rend (forme servie), avec `ordonne` : vrai
    si l'ordre a changé — le journal ne dit que ce qui a eu lieu.

    `cartes` : la liste COMPLÈTE, dans le nouvel ordre — une PERMUTATION
    stricte de celles du tableau : ordonner ne retire ni n'ajoute (le socle
    y a remis à leur place celles que l'auteur ne voit pas,
    `server_core.ordre_complet`). Une liste qui en oublie une, ou en
    apporte une — une carte épinglée ou retirée depuis la lecture du
    client —, est un `Conflit` : rien ne s'écrit. `version` : celle que le
    client a lue (facultative ; dépassée, `Conflit`).

    Dans cet ordre : le compte, le numéro, la forme des cartes et de la
    version, le tableau que ce compte lit (`TableauInconnu`), le
    PROPRIÉTAIRE (PermissionError), la version lue, pour un officiel le
    droit de l'engager (`SansMandat` — l'ordre d'un officiel reste à qui
    l'engage ; ses cartes ne changent pas : elles ne se rejugent pas),
    puis l'ensemble. Le même ordre n'écrit rien (la
    version ne bouge pas) ; sinon un UPDATE conditionnel — témoins : la
    portée, les cartes rangées et la version —, relu quand MySQL dit 0."""
    cid, _, superadmin = _compte(compte)
    tid = _numero(tableau_id)
    if cartes is None:
        raise ValueError("cartes : la liste des cartes, dans leur nouvel ordre, est attendue — à "
                         "faire : toutes les clés du tableau, dans l'ordre voulu")
    nouvelles = _cartes(cartes)
    lue = _version(version)
    row = _a_lire(conn_factory, tid, cid, meta_db, dialect)
    avant = _servi(row, cid, superadmin)
    if avant["proprietaire_id"] != cid:
        raise _refus_autre_compte(tid)
    temoin = _exiger_version(lue, avant)
    domaines = frozenset()
    if avant["portee"] == "officiel":
        _exiger_mandat(conn_factory, compte, avant["domaine"], mandat, meta_db, dialect,
                       officiel=avant["domaine"] or "")
        domaines = frozenset((avant["domaine"],))
    if sorted(nouvelles) != sorted(avant["cartes"]):
        raise _ensemble_change(avant)
    if nouvelles == avant["cartes"]:
        return dict(_servi(row, cid, superadmin, domaines), ordonne=False)
    n = _maj(conn_factory, tid, {"cartes": _json_cartes(nouvelles),
                                 "modifie_le": _dt(now or datetime.now())},
             {"proprietaire_id": cid, "portee": row.get("portee"), "cartes": row.get("cartes"),
              "version": temoin}, meta_db, dialect)
    apres = _ligne(conn_factory, tid, meta_db, dialect)
    if not _vivante(apres):
        raise TableauInconnu(tid)
    vu = _servi(apres, cid, superadmin, domaines)
    if not n and vu["cartes"] != nouvelles:
        raise _conflit(tid)
    return dict(vu, ordonne=True)


def supprimer(conn_factory, tableau_id, compte, *, meta_db=None, dialect="mysql", now=None):
    """Retire un tableau (suppression DOUCE : `supprime_le`, la ligne reste)
    et le rend, avec `supprime_le`. Son propriétaire, ou un superadmin qui
    modère un tableau qu'il lit (partagé, officiel) — PermissionError sinon.
    Retirer n'est pas réécrire : rien d'autre ne change."""
    cid, _, superadmin = _compte(compte)
    tid = _numero(tableau_id)
    row = _a_lire(conn_factory, tid, cid, meta_db, dialect)
    avant = _servi(row, cid, superadmin)
    if not avant["supprimable"]:
        raise PermissionError("tableau : le n° %d est à un autre compte, et seul son propriétaire "
                              "ou un superadmin peut le supprimer — à faire : demande-le à son "
                              "propriétaire, ou à un superadmin" % tid)
    quand = _dt(now or datetime.now())
    n = _exec(conn_factory, "UPDATE %s SET `supprime_le`=%s, `version`=`version`+1 WHERE `id`=%s "
              "AND `supprime_le` IS NULL" % (_t(meta_db, dialect), _ph(dialect), _ph(dialect)),
              (quand, tid), fetch="n")
    if not n:
        apres = _ligne(conn_factory, tid, meta_db, dialect)
        if apres is None or _dt(apres.get("supprime_le")) != quand:
            raise TableauInconnu(tid)
    return dict(avant, supprime_le=quand)


def officialiser(conn_factory, tableau_id, compte, domaine, calibrees, mandat=None, *,
                 version=None, meta_db=None, dialect="mysql", now=None):
    """Rend officiel un tableau de ce compte, sur `domaine` — vide : toute
    l'entreprise —, et le rend (forme servie). Exige, dans cet ordre : le
    compte, le numéro, le domaine (`_domaine`), la forme de la `version`, le
    tableau lu par ce compte (`TableauInconnu`), pas « Mon espace »
    (ValueError), le PROPRIÉTAIRE (PermissionError), la `version` que
    l'appelant a lue s'il en donne une (`Conflit` si le tableau a changé
    depuis), un mandat ACTIF du compte sur `domaine` — le responsable de la
    BI, pour toute l'entreprise — (`SansMandat` sinon ; `mandat` : celui que
    l'appelant a lu par `doctrine_core.mandat_actif`, vérifié ; None : lu ici
    — un officiel qui change de domaine exige aussi le droit de son domaine
    actuel), au moins une carte, et TOUTES ses cartes dans `calibrees` (les
    clés qu'un chiffre connu confirme ; `NonCalibrees`, qui les liste,
    sinon) — les conditions sous
    lesquelles, ensuite, il engage à chaque lecture (`verifier`). Pose
    `portee`, `domaine`, `officialise_le`, `officialise_par` (l'e-mail du
    compte, un instantané) et `modifie_le`, à la même date : « contenu
    modifié le … » ne se dit que d'une modification postérieure."""
    cid, email, superadmin = _compte(compte)
    tid = _numero(tableau_id)
    dom = _domaine(domaine)
    lue = _version(version)
    row = _a_lire(conn_factory, tid, cid, meta_db, dialect)
    avant = _servi(row, cid, superadmin)
    if avant["espace"]:
        raise ValueError("portee : « %s » reste personnel — à faire : « Partager comme tableau » "
                         "en crée un tableau, que tu peux ensuite rendre officiel" % TITRE_ESPACE)
    if avant["proprietaire_id"] != cid:
        raise PermissionError("tableau : seul son propriétaire peut rendre officiel le n° %d — à "
                              "faire : compose le tien avec ses cartes, puis rends-le officiel"
                              % tid)
    temoin = _exiger_version(lue, avant)
    # Déjà officiel, il le reste : le refus ne lui propose pas de rester partagé.
    deja = (avant["domaine"] or "") if avant["portee"] == "officiel" else None
    _exiger_mandat(conn_factory, compte, dom, mandat, meta_db, dialect, officiel=deja)
    if deja is not None and deja != (dom or ""):
        _exiger_mandat(conn_factory, compte, avant["domaine"], None, meta_db, dialect,
                       officiel=deja)
    _exiger_calibrees(avant["cartes"], calibrees)
    quand = _dt(now or datetime.now())
    n = _maj(conn_factory, tid, {"portee": "officiel", "domaine": dom, "officialise_le": quand,
                                 "officialise_par": email, "modifie_le": quand},
             {"proprietaire_id": cid, "portee": row.get("portee"), "cartes": row.get("cartes"),
              "version": temoin}, meta_db, dialect)
    apres = _ligne(conn_factory, tid, meta_db, dialect)
    if not _vivante(apres):
        raise TableauInconnu(tid)
    vu = _servi(apres, cid, superadmin, frozenset((dom,)))
    if not n and (vu["portee"], vu["domaine"], vu["cartes"]) != ("officiel", dom, avant["cartes"]):
        raise _conflit(tid)
    return vu


def epingler(conn_factory, compte, cle, *, permises=None, meta_db=None, dialect="mysql",
             now=None):
    """Épingle une carte à « Mon espace » (créé au besoin, titre
    `TITRE_ESPACE`, personnel) et le rend (forme servie), avec `epinglee` :
    vrai si la carte vient d'y entrer — le journal ne dit que ce qui a eu
    lieu. Une carte déjà épinglée ne bouge pas (`epinglee` faux, rien n'est
    écrit, et `permises` ne la juge pas) ; une nouvelle va en dernier,
    `MAX_CARTES` au plus. `permises` : comme pour `creer`. L'épinglage qui
    CRÉE « Mon espace » compte parmi les créations des 24 dernières heures
    (`PLAFOND_CREATIONS_JOUR` : un espace supprimé se recrée, et se compte
    encore) ; celui qui l'allonge, non. Deux épinglages
    croisés (deux onglets, le MCP) se rejouent sur l'état relu, jamais l'un
    par-dessus l'autre — `_ESSAIS` tours au plus, puis `Conflit` ; deux
    créations croisées se résorbent sur le plus ancien espace."""
    cid, email, superadmin = _compte(compte)
    cle = _cle(cle)
    instant = now or datetime.now()
    quand = _dt(instant)
    for _ in range(_ESSAIS):
        lignes = _lignes_espace(conn_factory, cid, meta_db, dialect)
        if not lignes:
            _exiger_permises([cle], permises, champ="cle")
            _plafond_creations(conn_factory, cid, instant, meta_db, dialect)
            assurer_schema(conn_factory, meta_db, dialect)
            nouvel = _inserer(conn_factory, {
                "titre": TITRE_ESPACE, "proprietaire_id": cid, "proprietaire": email,
                "portee": "personnel", "espace": 1, "cartes": _json_cartes([cle]),
                "version": 1, "cree_le": quand}, meta_db, dialect)
            lignes = _lignes_espace(conn_factory, cid, meta_db, dialect)
            if lignes and int(lignes[0]["id"]) == nouvel:
                return dict(_servi(lignes[0], cid, superadmin), epinglee=True)
            # Une création croisée a gagné (le plus petit numéro fait foi) :
            # la nôtre se retire, et la carte rejoint l'autre au tour suivant.
            _exec(conn_factory, "UPDATE %s SET `supprime_le`=%s WHERE `id`=%s AND `supprime_le` "
                  "IS NULL" % (_t(meta_db, dialect), _ph(dialect), _ph(dialect)),
                  (quand, nouvel))
            continue
        ligne = lignes[0]
        cartes = _cartes_lues(ligne.get("cartes"))
        if cle in cartes:
            return dict(_servi(ligne, cid, superadmin), epinglee=False)
        _exiger_permises([cle], permises, champ="cle")
        if len(cartes) >= MAX_CARTES:
            raise ValueError("cartes : « %s » a déjà %d cartes, %d au plus — à faire : retire "
                             "une carte avant d'en épingler une autre"
                             % (TITRE_ESPACE, len(cartes), MAX_CARTES))
        tid = int(ligne["id"])
        n = _maj(conn_factory, tid, {"cartes": _json_cartes(cartes + [cle]), "modifie_le": quand},
                 {"cartes": ligne.get("cartes")}, meta_db, dialect)
        apres = _ligne(conn_factory, tid, meta_db, dialect)
        if _vivante(apres) and (n or cle in _cartes_lues(apres.get("cartes"))):
            return dict(_servi(apres, cid, superadmin), epinglee=True)
    raise Conflit("cartes : « %s » a changé pendant l'épinglage (dans un autre onglet, par "
                  "exemple) — à faire : réessaie" % TITRE_ESPACE)


def desepingler(conn_factory, compte, cle, *, meta_db=None, dialect="mysql", now=None):
    """Retire une carte de « Mon espace » et le rend (forme servie), avec
    `retiree` : vrai si la carte vient d'en sortir — le journal ne dit que ce
    qui a eu lieu ; une carte absente ne change rien (`retiree` faux) ; None
    si le compte n'a pas d'espace. Aucun juge des clés : on retire toujours
    ce qu'on ne lit plus."""
    cid, _, superadmin = _compte(compte)
    cle = _cle(cle)
    quand = _dt(now or datetime.now())
    for _ in range(_ESSAIS):
        lignes = _lignes_espace(conn_factory, cid, meta_db, dialect)
        if not lignes:
            return None
        ligne = lignes[0]
        cartes = _cartes_lues(ligne.get("cartes"))
        if cle not in cartes:
            return dict(_servi(ligne, cid, superadmin), retiree=False)
        tid = int(ligne["id"])
        n = _maj(conn_factory, tid, {"cartes": _json_cartes([c for c in cartes if c != cle]),
                                     "modifie_le": quand},
                 {"cartes": ligne.get("cartes")}, meta_db, dialect)
        apres = _ligne(conn_factory, tid, meta_db, dialect)
        if _vivante(apres) and (n or cle not in _cartes_lues(apres.get("cartes"))):
            return dict(_servi(apres, cid, superadmin), retiree=True)
    raise Conflit("cartes : « %s » a changé pendant le retrait (dans un autre onglet, par exemple) "
                  "— à faire : réessaie" % TITRE_ESPACE)


# ── ce qui est calibré, et ce que le lecteur voit ───────────────────────────

def _regle_reelle():
    """La règle du vérificateur (`verifier._reelle` : une entrée de
    calibration dont la note ne contient pas « exemple », casse ignorée —
    « par exemple » compris), lue CHEZ LUI — un chiffre de référence se
    compte d'une seule façon ; None s'il ne se charge pas."""
    try:
        from . import verifier
    except Exception:  # noqa: BLE001
        return None
    regle = getattr(verifier, "_reelle", None)
    return regle if callable(regle) else None


def _maintenant():
    """L'instant d'une vérification, en heure locale — celle où le rejeu
    date ses lignes (`calibration_core.peremption`)."""
    return datetime.now()


def _calibration_lue(root):
    """`calibration.json`, lu UNE fois → `(nommees, jours)` : les clés
    qu'une entrée RÉELLE nomme — réelle au sens du vérificateur
    (`verifier._reelle` : l'exemple du gabarit n'en est pas une) —, par sa
    `key` : celle que le rejeu calcule (`compute(key, …)`) et journalise ;
    rien d'autre ne nomme une carte —, et les jours pendant lesquels un
    rejeu confirme (`rejeu_valable_jours`). Échec OUVERT : fichier absent ou
    illisible, règle introuvable → aucune clé (rien n'est confirmé), et le
    défaut du moteur."""
    try:
        cfg = calibration_core.load(root if root is not None else db_core.racine())
    except Exception:  # noqa: BLE001 — échec ouvert
        return frozenset(), calibration_core.REJEU_VALABLE_JOURS
    jours = cfg.get("rejeu_valable_jours") or calibration_core.REJEU_VALABLE_JOURS
    try:
        reelle = _regle_reelle()
        if reelle is None:
            return frozenset(), jours
        return frozenset(e["key"].strip() for e in cfg["kpis"]
                         if isinstance(e, dict) and isinstance(e.get("key"), str)
                         and e["key"].strip() and reelle(e)), jours
    except Exception:  # noqa: BLE001 — échec ouvert
        return frozenset(), jours


def _nommees(root):
    """Les clés qu'une entrée réelle de `calibration.json` nomme par sa
    `key` (`_calibration_lue`)."""
    return _calibration_lue(root)[0]


def _etat_du_rejeu(conn_factory, root, meta_db, dialect, now):
    """Ce que le DERNIER rejeu du core installé confirme, À `now` →
    `(confirmees, derive, verifie_le, perime)` : les clés nommées par une
    entrée réelle et `ok` à ce rejeu ; celles qu'il a vues DÉRIVER ; sa date
    (None : jamais rejoué) ; None s'il confirme encore, sinon `"vieux"` ou
    `"futur"` (`calibration_core.peremption`, sur `rejeu_valable_jours`) —
    un rejeu périmé ne confirme RIEN. Une lecture du journal
    (`calibration_core.dernier_rejeu`, qui LÈVE sur une base muette ; un
    journal absent : jamais rejoué), une du fichier."""
    rejeu = calibration_core.dernier_rejeu(conn_factory, meta_db=meta_db, dialect=dialect,
                                           root=root)
    if not rejeu:
        return frozenset(), frozenset(), None, None
    quand, statuts = rejeu
    nommees, jours = _calibration_lue(root)
    perime = calibration_core.peremption(quand, jours, now if now is not None else _maintenant())
    derive = frozenset(c for c, s in statuts.items() if s == "drift")
    if perime:
        return frozenset(), derive, quand, perime
    return frozenset(c for c in nommees if statuts.get(c) == "ok"), derive, quand, None


def calibration_confirmee(conn_factory, root=None, *, meta_db=None, dialect="mysql", now=None):
    """Les clés CALIBRÉES → `(cles, verifie_le)` : celles qu'une entrée
    réelle de `calibration.json` nomme par sa `key` (`_nommees`) ET que le
    DERNIER rejeu du core installé a rendues `ok`
    (`calibration_core.dernier_rejeu` : le plus grand `id`, puis les lignes
    de son `ran_at`) — une carte jamais rejouée, en dérive ou en erreur
    n'est confirmée par rien ; et ce rejeu, s'il est périmé à `now` (plus
    vieux que `rejeu_valable_jours`, ou daté dans le futur :
    `calibration_core.peremption`), ne confirme RIEN ; `verifie_le` : la
    date de ce rejeu (None : jamais rejoué). Deux lectures : le fichier, et
    UNE requête sur le journal. Un journal qui ne se lit pas (base muette)
    LÈVE : qui s'en sert pour affirmer ferme dessus ; un journal absent :
    rien n'est confirmé (cette lecture ne le crée pas)."""
    confirmees, _, verifie_le, _ = _etat_du_rejeu(conn_factory, root, meta_db, dialect, now)
    return confirmees, verifie_le


def cles_calibrees(root, cles_connues, *, conn_factory=None, meta_db=None, dialect="mysql",
                   now=None):
    """Les clés CONNUES qui sont calibrées (`calibration_confirmee` : une
    entrée réelle de `calibration.json` les nomme par leur `key`, et le
    dernier rejeu, récent, les a rendues `ok`). `cles_connues` : des clés,
    ou des KPI (`{"key": …}`) — celles que le LECTEUR voit, pour ne rien
    nommer d'autre. → un ensemble. Échec OUVERT, jamais une exception :
    fichier absent ou illisible, règle introuvable, journal du rejeu absent
    ou muet, rejeu périmé, pas de base (`conn_factory` None) → ensemble vide
    (rien n'est alors officialisable, ni un officiel modifiable, ce qui se
    voit)."""
    try:
        connues = _ensemble(cles_connues)
        if not connues or conn_factory is None:
            return set()
        return set(connues & calibration_confirmee(conn_factory, root, meta_db=meta_db,
                                                   dialect=dialect, now=now)[0])
    except Exception:  # noqa: BLE001 — échec ouvert
        return set()


def _officiels(tableaux):
    """Les officiels d'une liste de tableaux servis (« Mon espace » n'en est
    jamais un)."""
    return [t for t in tableaux or ()
            if isinstance(t, dict) and t.get("portee") == "officiel" and not t.get("espace")]


def _lire_verification(conn_factory, officiels, root, meta_db, dialect, now=None):
    """Les lectures en lot d'une vérification → `(tenus, etat, valides)` :
    les mandats que des comptes actifs tiennent
    (`doctrine_core.mandats_tenus`), et, au domaine vide, ceux qui engagent
    toute l'entreprise (`comptes_core.tenaient_la_bi`) ; ce que le dernier
    rejeu confirme à `now` (`_etat_du_rejeu`) ; ce que le dernier contrôle
    des KPI en SQL validés confirme (`references_core.confirmes`), lu si l'un
    des tableaux en porte. Une base qui ne répond pas LÈVE : `verifier` en
    fait une suspension, le rapport du mois un « non lu »."""
    tenus = doctrine_core.mandats_tenus(
        conn_factory, [_entier(t.get("proprietaire_id")) for t in officiels if t.get("domaine")],
        meta_db=meta_db, dialect=dialect)
    tenus |= {(cid, "") for cid in comptes_core.tenaient_la_bi(
        conn_factory, [_entier(t.get("proprietaire_id")) for t in officiels
                       if not t.get("domaine")], meta_db, dialect)}
    valides = ({}, frozenset())
    if any(_en_sql(c) for t in officiels for c in t.get("cartes") or ()):
        valides = references_core.confirmes(conn_factory, root=root, meta_db=meta_db,
                                            dialect=dialect, now=now)
    return tenus, _etat_du_rejeu(conn_factory, root, meta_db, dialect, now), valides


def _en_sql(cle):
    return str(cle).startswith(kpi_sql_core.PREFIXE)


def verifier(conn_factory, tableaux, root=None, *, meta_db=None, dialect="mysql", now=None):
    """Les OFFICIELS parmi `tableaux` (la forme servie : `id`, `portee`,
    `proprietaire_id`, `domaine`, TOUTES leurs `cartes`), vérifiés À LA
    LECTURE — « officiel » n'est pas une photo : une carte dérive au rejeu de
    la nuit, la nuit ne rejoue plus, un mandat se retire, un compte se
    ferme. Un officiel n'ENGAGE que si, encore :

    - son propriétaire est actif et tient un mandat actif sur son domaine
      (`doctrine_core.mandats_tenus`) ; sans domaine, il est responsable de
      la BI ou superadmin (`comptes_core.tenaient_la_bi`) ;
    - s'il porte des modules, le DERNIER rejeu du core installé est récent —
      au plus `rejeu_valable_jours` jours à `now` (7 par défaut), au plus un
      jour dans le futur (`calibration_core.peremption`) ;
    - un chiffre connu confirme chacune de ses cartes : un
      module, nommé par sa `key` dans une entrée réelle de
      `calibration.json`, `ok` à ce rejeu ; un KPI en SQL, validé, qui
      tombait juste à son dernier contrôle, récent lui aussi
      (`references_core.confirmes`).

    → `{id: verdict}`, les officiels seuls : `{"engage": True, "verifie_le":
    <la plus ancienne des dates qui le confirment>}`, ou `{"engage": False,
    "suspendu": [motifs]}` — des motifs FIXES (`MOTIFS_SUSPENDU`), jamais un
    nom de carte ni de compte : `"mandat"` (propriétaire inactif, ou qui n'a
    plus le droit d'engager ce domaine, ou l'entreprise) ; `"rejeu"` (il
    porte des modules, et le dernier rejeu est périmé : il ne confirme
    rien — avec `verifie_le`, sa date, et `rejeu_futur: true` quand elle est
    dans le futur) ; `"calibration"` (au moins une carte non confirmée —
    avec `non_confirmees`, leur NOMBRE, et `en_derive`, celles qui ne tombent
    plus juste, les autres n'étant plus validées ; celles hors
    du profil du lecteur comprises : ces nombres ne se servent qu'à qui voit
    TOUTES les cartes, `server_core.verdict_au_lecteur` — ou, s'il n'y a eu
    AUCUN rejeu du core installé, `aucun_rejeu: true` et aucun nombre : la
    synchro vient d'en descendre une version, ou le journal est vide ou
    absent ; rien n'est confirmé, et aucun rejeu n'a échoué — un drapeau de
    l'instance, le même pour tout lecteur, qui ne dit rien d'une carte). Des
    lectures en lot, quel que soit le nombre de tableaux
    (`_lire_verification`) ; aucune écriture. Échec FERMÉ pour
    l'affirmation, jamais une exception : une base qui ne répond pas → `suspendu:
    ["calibration"]`, sans nombre ni `aucun_rejeu` (on ne sait pas : on
    n'engage pas, et on ne compte pas ce qu'on n'a pas lu)."""
    officiels = _officiels(tableaux)
    if not officiels:
        return {}
    try:
        lu = _lire_verification(conn_factory, officiels, root, meta_db, dialect, now)
    except Exception:  # noqa: BLE001 — on ne sait pas : on n'engage pas
        lu = None, None, None
    return _verdicts(officiels, *lu)


def _verdicts(officiels, tenus, etat, valides):
    """Le verdict de chaque officiel sur ce que `_lire_verification` a lu —
    tout à None : la lecture n'a pas répondu (le droit du propriétaire ne se
    juge pas ; aucune carte n'est confirmée, et rien ne se compte) ; un
    `etat` sans date de rejeu : aucun rejeu du core installé
    (`aucun_rejeu`), ce qui ne compte que pour les modules."""
    out = {}
    for t in officiels:
        cartes = list(t.get("cartes") or ())
        motifs, v = [], {}
        if tenus is not None:
            domaine = str(t.get("domaine") or "").strip().lower()
            if (_entier(t.get("proprietaire_id")), domaine) not in tenus:
                motifs.append("mandat")
        if etat is None:
            motifs.append("calibration")
        else:
            confirmees, derive, verifie_le, perime = etat
            modules = [c for c in cartes if not _en_sql(c)]
            if modules and perime:
                # Un rejeu périmé ne confirme rien : sa date le dit, pas un compte de cartes.
                motifs.append("rejeu")
                v["verifie_le"] = verifie_le
                if perime == "futur":
                    v["rejeu_futur"] = True
            elif modules and verifie_le is None:
                # Aucun rejeu du core installé : rien n'est confirmé, et rien
                # n'a « pas pu être rejoué » — il n'y a pas eu de rejeu. Un
                # drapeau, pas un compte de cartes.
                motifs.append("calibration")
                v["aucun_rejeu"] = True
            else:
                # Chaque carte par SON contrôle : un KPI en SQL, jamais par une entrée de
                # `calibration.json` qui porterait sa clé.
                n = sum(1 for c in cartes if c not in (valides[0] if _en_sql(c) else confirmees))
                # Un officiel sans aucune carte ne se confirme par rien.
                if n or not cartes:
                    motifs.append("calibration")
                    v["non_confirmees"] = n
                    v["en_derive"] = sum(1 for c in cartes
                                         if c in (valides[1] if _en_sql(c) else derive))
        if motifs:
            out[t["id"]] = dict({"engage": False, "suspendu": motifs}, **v)
        else:
            out[t["id"]] = {"engage": True, "verifie_le": min(
                [valides[0][c] for c in cartes if _en_sql(c)] + ([verifie_le] if modules else []))}
    return out


def filtrer_cartes(cartes, visible, connues=None):
    """Pur : → `(visibles, masquees)` — les clés que le LECTEUR voit, dans
    l'ordre, et le NOMBRE des autres (un compte, jamais un nom). `visible` :
    `visible(cle) -> bool` (celle du socle), ou une collection de clés (ou
    de KPI) ; None : toutes. Un `visible` qui lève
    masque la carte. `connues` (facultatif) : les clés du registre — une
    clé qui n'y est plus (un KPI retiré) n'est ni montrée ni comptée comme
    masquée."""
    juge = _juge(visible)
    ens = None if connues is None else _ensemble(connues)
    visibles, masquees = [], 0
    for cle in cartes or ():
        if ens is not None and cle not in ens:
            continue
        if _verdict(juge, cle):
            visibles.append(cle)
        else:
            masquees += 1
    return visibles, masquees


def filtrer_tableau(tableau, visible, connues=None):
    """Pur : le tableau servi à un LECTEUR — ses `cartes` réduites à celles
    qu'il voit, et `masquees` (le nombre des autres). None → None."""
    if tableau is None:
        return None
    visibles, masquees = filtrer_cartes(tableau.get("cartes"), visible, connues)
    return dict(tableau, cartes=visibles, masquees=masquees)


# ── le rapport du mois ──────────────────────────────────────────────────────

def usage(conn_factory, debut, fin, meta_db=None, dialect="mysql"):
    """Pour le rapport du mois (`conformite_core`) : `{"composes": les
    tableaux créés dans [debut, fin), supprimés compris, "officiels": ceux
    rendus officiels dans [debut, fin) (`officialise_le`)}` — « Mon espace »
    à part : on y épingle, on ne le compose pas. Deux nombres, ni titre ni
    compte ; les officiels suspendus se comptent à part
    (`officiels_suspendus`). Table absente : aucun tableau n'a jamais été
    composé ici — `{0, 0}`, c'est exact (la table naît à la première
    écriture ; cette lecture ne la crée pas). Les autres pannes lèvent."""
    ph = _ph(dialect)
    try:
        row = _exec(conn_factory,
                    "SELECT SUM(CASE WHEN `cree_le`>=%s AND `cree_le`<%s THEN 1 ELSE 0 END) "
                    "AS `c`, SUM(CASE WHEN `officialise_le`>=%s AND `officialise_le`<%s THEN 1 "
                    "ELSE 0 END) AS `o` FROM %s WHERE `espace`=0"
                    % (ph, ph, ph, ph, _t(meta_db, dialect)),
                    (_dt(debut), _dt(fin), _dt(debut), _dt(fin)), fetch="one")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return {"composes": 0, "officiels": 0}
        raise
    return {"composes": int((row or {}).get("c") or 0),
            "officiels": int((row or {}).get("o") or 0)}


def officiels_suspendus(conn_factory, root=None, meta_db=None, dialect="mysql", now=None):
    """Pour le rapport du mois (`conformite_core`, `usage.tableaux.suspendus`)
    : le NOMBRE d'officiels VIVANTS qui, au moment du rapport (`now`),
    n'engagent pas — la règle de `verifier` (`_verdicts`), sur la
    calibration de `root` et le dernier contrôle des KPI validés. Ni titre,
    ni compte, ni motif. Table absente, aucun officiel : 0,
    c'est exact. Une MESURE, pas une affirmation à un lecteur : une lecture
    qui ne répond pas — la table, les mandats, le journal du rejeu — LÈVE,
    et le rapport dit « non lu », plutôt que de compter comme suspendus des
    officiels qu'il n'a pas pu vérifier. Un journal du rejeu absent, ou une
    table des comptes ou des mandats absente, n'est pas une panne : aucun
    officiel n'engage, tous se comptent suspendus."""
    try:
        vivants = _exec(conn_factory, "SELECT * FROM %s WHERE `supprime_le` IS NULL AND "
                        "`espace`=0 AND `portee`=%s" % (_t(meta_db, dialect), _ph(dialect)),
                        ("officiel",), fetch="all")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return 0
        raise
    # La portée se juge en Python, à la lettre (`_portee_de`) : le lecteur
    # est le propriétaire, qui lit toujours les siens.
    officiels = _officiels(_servi(r, _entier(r.get("proprietaire_id")), False) for r in vivants
                           if _vivante(r) and not _est_espace(r))
    if not officiels:
        return 0
    verdicts = _verdicts(officiels, *_lire_verification(conn_factory, officiels, root, meta_db,
                                                        dialect, now))
    return sum(1 for v in verdicts.values() if not v["engage"])
