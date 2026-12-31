"""L'administration du MCP, côté base méta — le châssis (MANAGED par doctrine-core).

Le cockpit (`server_core`, routes `/api/mcp*`, superadmin) et le serveur MCP
(`mcp_core.Engine`) partagent ici ce qui vit dans la BASE MÉTA — jamais dans
un fichier : le disque de la plateforme est éphémère, et `.doctrine.json`
est copié dans l'image (un réglage écrit dans le conteneur se perdrait au
déploiement suivant).

- **Les réglages à chaud** (`mcp_reglages`) : `ouvert` — le serveur MCP
  répond-il ? — et `outils_fermes`, les outils retirés. Écrits par le
  cockpit et la CLI (`regler`) — la liste seulement si elle n'a pas changé
  depuis que le geste l'a lue (`si_inchange`) —, relus par le moteur au plus
  tous les `TTL_S` secondes (`Reglages`). Une valeur illisible (une ligne
  retouchée à la main) se lit FERMÉE : jamais un outil d'écriture rouvert,
  ni le serveur, parce qu'une
  ligne ne se lit plus ; une base muette garde la dernière lecture — et,
  avant toute lecture réussie, ferme les outils qui écrivent.
- **Les connexions Claude** : les jetons `oauth` vivants de TOUS les comptes
  (`connexions`) — `comptes_core.jetons_de` ne lit qu'un compte —, leur
  révocation (`revoquer_connexion`, la nature `oauth` seulement) et le
  contrôle que le moteur fait à chaque appel (`profil_de_la_connexion`) :
  l'access token porte `rid`, l'identifiant du jeton dont il dérive, et un
  `rid` révoqué ne lit plus ni n'écrit — la révocation est IMMÉDIATE.
- **L'usage** des 30 derniers jours, lu dans `mcp_log` (`usage`) : par
  compte (`token_ref`, jamais `who`, tronqué à 64) et par outil. Sans ce
  journal (une base SQLite, la démonstration), None : « non mesuré ».

Stdlib pure, sans import de `mcp_core` (qui tire le SDK) ni de FastAPI : le
web l'importe sans le SDK MCP, le moteur sans le socle.

La ligne de commande, ses règles et ses sorties : `USAGE` et `EPILOG`.
"""
import argparse
import json
import re
import sys
import threading
import time
from datetime import datetime, timedelta

from . import cli_core, db_core

USAGE = """\
L'administration du MCP dans la base méta : le recours quand le cockpit ne
répond pas.

  .venv/bin/python -m core.mcp_admin_core [--root .] etat|ouvrir|fermer|outil <nom> --fermer|--ouvrir
"""

EPILOG = """\
Le python3 du système n'a pas le pilote de la base : la commande se lance
avec l'interpréteur de l'instance.

Sorties : 0 fait · 1 refus (ce qui manque est dit) · 2 erreur interne.
"""

TABLE = "mcp_reglages"
# Les clés connues, et leur valeur quand rien n'est écrit : le serveur ouvert,
# aucun outil retiré — l'état de toute instance qui n'a jamais rien réglé.
DEFAUTS = {"ouvert": True, "outils_fermes": []}
# Le moteur relit les réglages, et la révocation d'une connexion, au plus
# tous les `TTL_S` secondes : un geste du cockpit s'applique dans ce délai
# même si le serveur MCP tourne dans un autre processus (le même processus
# l'apprend tout de suite, par le pont `app.state.doctrine_mcp`).
TTL_S = 10
# Un nom d'outil : celui d'une fonction Python du moteur.
NOM_OUTIL_RX = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
# Les outils du moteur, nommés ici — sans le SDK — pour la CLI de recours,
# qui valide un nom comme la route (une faute de frappe ne se tait pas) et
# lit `"*ecriture"` comme la liste des écrivains. `mcp_core` en tire
# `OUTILS_LECTEURS` ; un test tient la liste égale au registre du moteur.
# Tout autre outil compte comme un outil qui ÉCRIT (échec fermé).
OUTILS_LECTEURS = ("brief", "list_kpis", "kpi", "search_docs", "doctrine_lire",
                   "demandes", "schema", "read_sql", "kpi_sql_essayer", "tableaux", "tableau")
OUTILS_ECRIVAINS = ("doctrine_ecrire", "doctrine_relire", "demander", "demande_repondre",
                    "kpi_sql_proposer", "kpi_sql_valider", "kpi_sql_retirer",
                    "champs_ecrire", "table_calculee",
                    "tableau_composer", "mon_espace")
# Un outil qui a changé de nom : fermé sous l'ancien, il l'est sous le nouveau.
RENOMMES = {"proposer": "demander", "doctrine_demandes": "demandes",
            "doctrine_avancer": "demande_repondre"}
OUTILS_MAX = 64
CONNEXIONS_MAX = 500
USAGE_JOURS = 30

DDL = {
    "mysql": [
        """CREATE TABLE IF NOT EXISTS {t} (
          `cle`     VARCHAR(64)  NOT NULL,
          `valeur`  TEXT         NOT NULL,
          `maj_le`  DATETIME     NOT NULL,
          `maj_par` VARCHAR(190) NULL,
          PRIMARY KEY (`cle`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin""",
    ],
    "sqlite": [
        """CREATE TABLE IF NOT EXISTS {t} (
          cle TEXT NOT NULL PRIMARY KEY, valeur TEXT NOT NULL, maj_le TEXT NOT NULL,
          maj_par TEXT NULL)""",
    ],
}


def _t(nom, meta_db=None, dialect="mysql"):
    return db_core.meta_table(nom, dialect=dialect, meta_db=meta_db)


_ph = db_core.ph


def _dt(v):
    return v.strftime("%Y-%m-%d %H:%M:%S") if isinstance(v, datetime) else v


def _court(v):
    """Une date de la base, à la minute (« 2026-10-11 09:30 »), ou None."""
    s = _dt(v)
    return str(s)[:16] if s else None


_exec = db_core.executer


_table_absente = db_core.table_absente


def ensure_schema(conn_factory, meta_db=None, dialect="mysql"):
    """La table des réglages, si elle manque — jamais ALTÉRÉE."""
    for stmt in DDL[dialect]:
        db_core.creer_table(conn_factory, stmt.format(t=_t("mcp_reglages", meta_db, dialect)))


# ── les réglages ────────────────────────────────────────────────────────────

def _normaliser(cle, brut):
    """→ (valeur, lisible). Une valeur qui ne se lit pas se lit FERMÉE : le
    serveur fermé, tous les outils d'écriture retirés (`"*ecriture"`) —
    jamais rouverte parce qu'une ligne a été abîmée."""
    try:
        v = json.loads(brut)
    except (TypeError, ValueError):
        v = None
    if cle == "ouvert":
        return (v, True) if isinstance(v, bool) else (False, False)
    if cle == "outils_fermes":
        if isinstance(v, list) and all(isinstance(x, str) and NOM_OUTIL_RX.match(x) for x in v):
            return sorted({RENOMMES.get(x, x) for x in v}), True
        return ["*ecriture"], False
    return None, False


def lire(conn_factory, meta_db=None, dialect="mysql"):
    """→ `{"ouvert", "outils_fermes", "illisibles": [clés], "maj": {clé: {"le",
    "par"}}}`. Table absente : les défauts (rien n'a jamais été réglé). Une
    autre panne LÈVE : à l'appelant de garder sa dernière lecture."""
    out = {"ouvert": DEFAUTS["ouvert"], "outils_fermes": list(DEFAUTS["outils_fermes"]),
           "illisibles": [], "maj": {}}
    try:
        lignes = _exec(conn_factory, "SELECT `cle`, `valeur`, `maj_le`, `maj_par` FROM %s"
                       % _t("mcp_reglages", meta_db, dialect), fetch="all")
    except Exception as e:  # noqa: BLE001 — absente : les défauts ; sinon, l'appelant juge
        if _table_absente(e):
            return out
        raise
    for ligne in lignes:
        cle = str(ligne.get("cle") or "")
        if cle not in DEFAUTS:
            continue
        valeur, lisible = _normaliser(cle, ligne.get("valeur"))
        out[cle] = valeur
        if not lisible:
            out["illisibles"].append(cle)
        out["maj"][cle] = {"le": _court(ligne.get("maj_le")), "par": ligne.get("maj_par")}
    return out


def _noms(liste):
    """Une liste de noms d'outils bien formée (≤ `OUTILS_MAX`) ?"""
    return isinstance(liste, list) and len(liste) <= OUTILS_MAX \
        and all(isinstance(x, str) and NOM_OUTIL_RX.match(x) for x in liste)


def valider(changements, outils_connus=None):
    """`{"ouvert"?, "outils_fermes"?, "si_inchange"?}` → les changements
    normalisés, ou ValueError « … — à faire : … ». Une clé absente ne change
    rien ; une clé inconnue est refusée (une faute de frappe ne se tait pas).
    `outils_connus` (les outils du moteur monté) : un nom hors de la liste est
    refusé. `si_inchange` (avec `outils_fermes` seulement) : les outils que le
    geste a VUS fermés — la liste ne s'écrit que s'ils le sont encore
    (`regler`)."""
    if not isinstance(changements, dict):
        raise ValueError("accès de Claude : un objet JSON est attendu — à faire : envoyer "
                         "{\"ouvert\": true|false} et/ou {\"outils_fermes\": [noms]}")
    inconnues = sorted(k for k in changements if k not in DEFAUTS and k != "si_inchange")
    if inconnues:
        raise ValueError("accès de Claude : clé inconnue (%s) — à faire : n'envoyer que "
                         "« ouvert » et « outils_fermes » (avec, pour elle, « si_inchange »)"
                         % ", ".join(inconnues)[:80])
    out = {}
    if "ouvert" in changements:
        if not isinstance(changements["ouvert"], bool):
            raise ValueError("accès de Claude : « ouvert » attend true ou false — à faire : "
                             "envoyer un booléen JSON")
        out["ouvert"] = changements["ouvert"]
    if "outils_fermes" in changements:
        liste = changements["outils_fermes"]
        if not _noms(liste):
            raise ValueError("accès de Claude : « outils_fermes » attend une liste de noms "
                             "d'outils — à faire : envoyer par exemple [\"read_sql\"]")
        if outils_connus is not None:
            hors = sorted(set(liste) - set(outils_connus))
            if hors:
                raise ValueError("accès de Claude : outil inconnu de ce serveur (%s) — à "
                                 "faire : choisir parmi les outils que la page liste"
                                 % ", ".join(hors)[:80])
        out["outils_fermes"] = sorted(set(liste))
    if "si_inchange" in changements:
        if "outils_fermes" not in changements:
            raise ValueError("accès de Claude : « si_inchange » ne va qu'avec « outils_fermes » "
                             "— à faire : envoyer la liste des outils fermés avec elle")
        if not _noms(changements["si_inchange"]):
            raise ValueError("accès de Claude : « si_inchange » attend la liste des outils vus "
                             "fermés — à faire : envoyer par exemple [\"read_sql\"], ou []")
        out["si_inchange"] = sorted(set(changements["si_inchange"]))
    if not out:
        raise ValueError("accès de Claude : rien à changer — à faire : envoyer « ouvert » "
                         "ou « outils_fermes »")
    return out


def poser(conn_factory, changements, par=None, meta_db=None, dialect="mysql", now=None):
    """Écrit les changements DÉJÀ validés (`valider`), clé par clé — un
    upsert dans chaque dialecte (`ON DUPLICATE KEY UPDATE` en MySQL, que la
    démonstration traduit ; `ON CONFLICT` en sqlite). `par` : l'email de qui
    règle (≤ 190). Crée la table si elle manque."""
    ensure_schema(conn_factory, meta_db, dialect)
    ph = _ph(dialect)
    t = _t("mcp_reglages", meta_db, dialect)
    if dialect == "sqlite":
        sql = ("INSERT INTO %s (`cle`, `valeur`, `maj_le`, `maj_par`) VALUES (%s, %s, %s, %s) "
               "ON CONFLICT(`cle`) DO UPDATE SET `valeur`=excluded.`valeur`, "
               "`maj_le`=excluded.`maj_le`, `maj_par`=excluded.`maj_par`" % ((t,) + (ph,) * 4))
    else:
        sql = ("INSERT INTO %s (`cle`, `valeur`, `maj_le`, `maj_par`) VALUES (%s, %s, %s, %s) "
               "ON DUPLICATE KEY UPDATE `valeur`=VALUES(`valeur`), `maj_le`=VALUES(`maj_le`), "
               "`maj_par`=VALUES(`maj_par`)" % ((t,) + (ph,) * 4))
    quand = _dt(now or datetime.now())
    for cle in sorted(k for k in changements if k in DEFAUTS):
        _exec(conn_factory, sql, (cle, json.dumps(changements[cle]), quand,
                                  (str(par)[:190] if par else None)))


class Reglages:
    """Les réglages vus par le moteur : relus au plus tous les `ttl`
    secondes. Une lecture qui échoue (base muette) garde la DERNIÈRE bonne —
    jamais les défauts, qui rouvriraient ce qu'un superadmin a fermé. Sans
    AUCUNE lecture réussie (la base tombe au démarrage, ou au déploiement),
    les outils qui écrivent se lisent FERMÉS (`"*ecriture"`, et `panne`
    dit pourquoi) et la panne ne se garde pas : le prochain appel relit la
    base — un superadmin a pu les fermer, rien ne les rouvre par défaut.
    Le serveur, lui, reste ouvert aux lectures : sans base méta, une clé
    d'API ne se résout pas et une connexion OAuth ne relit pas son `rid` —
    aucune ne s'identifie. Un access token sans `rid` est refusé tant que
    les réglages ne se sont jamais lus (`Engine._rid_vivant`). Sans base
    méta du tout (`lecteur()` rend
    None), les défauts : rien n'a jamais été réglé.
    `lecteur()` rend ce que rend `lire`."""

    def __init__(self, lecteur, ttl=TTL_S, horloge=time.monotonic):
        self._lecteur = lecteur
        self._ttl = ttl
        self._horloge = horloge
        self._verrou = threading.Lock()
        self._valeur = None
        self._lu_a = None
        self._panne = None

    def frais(self):
        """La valeur gardée si elle a moins de `ttl` secondes, sinon None —
        pour un appelant asynchrone qui ne lit la base que hors de sa boucle."""
        with self._verrou:
            if self._lu_a is not None and self._horloge() - self._lu_a < self._ttl:
                return dict(self._valeur)
        return None

    def valeur(self):
        deja = self.frais()
        if deja is not None:
            return deja
        try:
            lu = self._lecteur()
            panne = None
        except Exception as e:  # noqa: BLE001 — base muette : la dernière lecture
            lu, panne = None, type(e).__name__
        with self._verrou:
            self._panne = panne
            if panne is not None and self._valeur is None:
                # Jamais lue : les écrivains fermés, et rien de gardé — le
                # prochain appel relit la base.
                return {"ouvert": DEFAUTS["ouvert"], "outils_fermes": ["*ecriture"],
                        "illisibles": [], "maj": {}, "panne": panne}
            if lu is not None:
                self._valeur = lu
            elif self._valeur is None:
                self._valeur = {"ouvert": DEFAUTS["ouvert"],
                                "outils_fermes": list(DEFAUTS["outils_fermes"]),
                                "illisibles": [], "maj": {}}
            # Une panne aussi se garde `ttl` secondes, une fois une lecture
            # réussie : une base en panne n'est pas martelée à chaque appel.
            self._lu_a = self._horloge()
            return dict(self._valeur)

    def panne(self):
        """La classe de la dernière panne de lecture, ou None."""
        return self._panne

    def oublier(self):
        """La prochaine lecture relit la base (après un geste du cockpit)."""
        with self._verrou:
            self._lu_a = None


def outil_ferme(reglages, nom, ecrit):
    """Cet outil est-il fermé par ces réglages ? `"*ecriture"` (une valeur
    illisible) ferme tous les outils qui écrivent."""
    fermes = set((reglages or {}).get("outils_fermes") or ())
    return nom in fermes or (bool(ecrit) and "*ecriture" in fermes)


def fermes_parmi(reglages, outils):
    """Les noms des `outils` (`[(nom, ecrit)]`) que ces réglages ferment,
    triés — ce que la page voit fermé (`GET /api/mcp` marque chaque outil
    ainsi) : une liste illisible y ferme les écrivains, un nom qu'aucun outil
    ne porte plus n'y compte pas."""
    return sorted(nom for nom, ecrit in outils if outil_ferme(reglages, nom, ecrit))


class Conflit(ValueError):
    """La liste des outils fermés a changé depuis que le geste l'a lue :
    rien ne s'écrit (le socle répond 409)."""


CONFLIT_OUTILS = ("accès de Claude : la liste des outils fermés a changé entre-temps (un autre "
                  "superadmin, ou la ligne de commande) : rien n'est enregistré — à faire : relire "
                  "les outils, puis refaire le choix")


def _brut(conn_factory, cle, meta_db, dialect):
    """La valeur JSON telle qu'elle est rangée, ou None (aucune ligne)."""
    r = _exec(conn_factory, "SELECT `valeur` FROM %s WHERE `cle`=%s"
              % (_t("mcp_reglages", meta_db, dialect), _ph(dialect)), (cle,), fetch="one")
    return None if r is None else r.get("valeur")


_doublon = db_core.doublon


def _poser_si(conn_factory, cle, valeur, avant, par, quand, meta_db, dialect):
    """Écrit `cle` seulement si sa valeur rangée est encore `avant` (None :
    aucune ligne) — une écriture conditionnelle, atomique dans chaque
    dialecte et d'un processus à l'autre (la CLI, un autre cockpit). → vrai
    si elle s'est écrite."""
    t, ph = _t("mcp_reglages", meta_db, dialect), _ph(dialect)
    neuf = json.dumps(valeur)
    if avant is None:
        try:
            _exec(conn_factory, "INSERT INTO %s (`cle`, `valeur`, `maj_le`, `maj_par`) "
                  "VALUES (%s, %s, %s, %s)" % ((t,) + (ph,) * 4), (cle, neuf, quand, par))
            return True
        except Exception as e:  # noqa: BLE001 — rangée entre-temps : un conflit
            if _doublon(e):
                return False
            raise
    n = _exec(conn_factory, "UPDATE %s SET `valeur`=%s, `maj_le`=%s, `maj_par`=%s "
              "WHERE `cle`=%s AND `valeur`=%s" % ((t,) + (ph,) * 5),
              (neuf, quand, par, cle, avant), fetch="n")
    # MySQL compte les lignes CHANGÉES : la même valeur, à la même seconde et
    # par le même compte, n'en change aucune — relue identique, elle est écrite.
    return bool(n) or _brut(conn_factory, cle, meta_db, dialect) == neuf


def regler(conn_factory, changements, outils=None, par=None, meta_db=None, dialect="mysql",
           now=None):
    """Pose des changements DÉJÀ validés (`valider`). Avec `si_inchange` —
    les outils que le geste a VUS fermés —, la liste ne s'écrit que si les
    réglages en vigueur ferment encore ceux-là, et que sa ligne n'a pas
    bougé entre sa lecture et son écriture : sinon `Conflit`, et RIEN ne
    s'écrit (ni l'accès envoyé avec elle). Un geste parti d'une page chargée
    avant qu'un autre superadmin, ou la CLI, ferme un outil ne le rouvre
    donc jamais. `outils` : `[(nom, ecrit)]`, ceux du moteur — par défaut,
    ceux que ce module nomme."""
    reste = {k: v for k, v in changements.items() if k in DEFAUTS}
    si = changements.get("si_inchange")
    if si is not None and "outils_fermes" in reste:
        if outils is None:
            outils = [(n, n not in OUTILS_LECTEURS) for n in OUTILS_LECTEURS + OUTILS_ECRIVAINS]
        ensure_schema(conn_factory, meta_db, dialect)
        avant = _brut(conn_factory, "outils_fermes", meta_db, dialect)
        en_vigueur = {"outils_fermes": (list(DEFAUTS["outils_fermes"]) if avant is None
                                        else _normaliser("outils_fermes", avant)[0])}
        if fermes_parmi(en_vigueur, outils) != sorted(set(si)):
            raise Conflit(CONFLIT_OUTILS)
        if not _poser_si(conn_factory, "outils_fermes", reste.pop("outils_fermes"), avant,
                         (str(par)[:190] if par else None), _dt(now or datetime.now()),
                         meta_db, dialect):
            raise Conflit(CONFLIT_OUTILS)
    if reste:
        poser(conn_factory, reste, par=par, meta_db=meta_db, dialect=dialect, now=now)


# ── les connexions Claude ───────────────────────────────────────────────────

def _client(brut):
    """`"<client_id>|<nom>"` (tronqué à 120 par `comptes_core`) → (id, nom)."""
    s = str(brut or "")
    if "|" in s:
        cid, nom = s.split("|", 1)
        return cid or None, nom or None
    return None, s or None


def connexions(conn_factory, meta_db=None, dialect="mysql", now=None, limite=CONNEXIONS_MAX):
    """Les connexions Claude VIVANTES de tous les comptes — les jetons
    `oauth` ni révoqués ni expirés, avec leur compte — de la plus récemment
    servie à la plus ancienne. Le clair n'existe nulle part ; l'empreinte ne
    sort pas d'ici. `dernier_usage` glisse au rafraîchissement du jeton (au
    plus une fois par heure), pas à chaque appel d'outil."""
    ph = _ph(dialect)
    lignes = _exec(
        conn_factory,
        "SELECT j.`id`, j.`compte_id`, j.`client`, j.`cree_le`, j.`dernier_usage`, "
        "j.`expire_le`, c.`email` FROM %s j JOIN %s c ON c.`id` = j.`compte_id` "
        "WHERE j.`nature` = 'oauth' AND j.`revoque_le` IS NULL AND j.`expire_le` > %s "
        "ORDER BY COALESCE(j.`dernier_usage`, j.`cree_le`) DESC, j.`id` DESC LIMIT %d"
        % (_t("jetons", meta_db, dialect), _t("comptes", meta_db, dialect), ph, int(limite)),
        (_dt(now or datetime.now()),), fetch="all")
    out = []
    for r in lignes:
        client_id, nom = _client(r.get("client"))
        out.append({"id": int(r["id"]), "compte_id": int(r["compte_id"]),
                    "email": r.get("email"), "client": nom, "client_id": client_id,
                    "cree": _court(r.get("cree_le")),
                    "dernier_usage": _court(r.get("dernier_usage")),
                    "expire": _court(r.get("expire_le"))})
    return out


def connexion(conn_factory, jeton_id, meta_db=None, dialect="mysql"):
    """→ `{"id", "compte_id", "email", "revoque"}` pour une connexion Claude
    (un jeton `oauth`), ou None — un jeton d'une autre nature n'en est pas une."""
    ph = _ph(dialect)
    r = _exec(conn_factory,
              "SELECT j.`id`, j.`compte_id`, j.`revoque_le`, c.`email` FROM %s j LEFT JOIN %s c "
              "ON c.`id` = j.`compte_id` WHERE j.`id` = %s AND j.`nature` = 'oauth'"
              % (_t("jetons", meta_db, dialect), _t("comptes", meta_db, dialect), ph),
              (int(jeton_id),), fetch="one")
    if not r:
        return None
    return {"id": int(r["id"]), "compte_id": int(r["compte_id"]), "email": r.get("email"),
            "revoque": bool(r.get("revoque_le"))}


def revoquer_connexion(conn_factory, jeton_id, meta_db=None, dialect="mysql", now=None):
    """Révoque UNE connexion Claude — un jeton `oauth`, jamais une session
    ni une clé d'API par cette voie. Vrai si une ligne a changé."""
    ph = _ph(dialect)
    n = _exec(conn_factory,
              "UPDATE %s SET `revoque_le`=%s WHERE `id`=%s AND `nature`='oauth' "
              "AND `revoque_le` IS NULL" % (_t("jetons", meta_db, dialect), ph, ph),
              (_dt(now or datetime.now()), int(jeton_id)), fetch="n")
    return bool(n)


def profil_de_la_connexion(conn_factory, jeton_id, meta_db=None, dialect="mysql"):
    """Le profil que porte MAINTENANT le compte dont dérive un access token
    (`rid`, l'id de son jeton `oauth`) — celui de l'émission a pu changer
    depuis. None : la connexion n'est plus vivante (le jeton révoqué ou
    disparu, le compte fermé ou disparu). Lève si la base ne répond pas : au
    moteur de refuser (échec fermé)."""
    ph = _ph(dialect)
    r = _exec(conn_factory,
              "SELECT `compte`.`profil` AS `profil` FROM %s AS `jeton` "
              "JOIN %s AS `compte` ON `compte`.`id`=`jeton`.`compte_id` "
              "WHERE `jeton`.`id`=%s AND `jeton`.`nature`='oauth' "
              "AND `jeton`.`revoque_le` IS NULL AND `compte`.`actif`=1"
              % (_t("jetons", meta_db, dialect), _t("comptes", meta_db, dialect), ph),
              (int(jeton_id),), fetch="one")
    return str(r.get("profil") or "") if r else None


# ── l'usage, dans le journal des agents ─────────────────────────────────────

_REF_COMPTE = re.compile(r"^compte:(\d{1,18})$")


def usage(conn_factory, jours=USAGE_JOURS, meta_db=None, dialect="mysql", now=None):
    """→ `{"jours", "par_compte": [{"compte_id", "appels", "dernier"}],
    "par_outil": [{"outil", "appels"}], "autres": n}` sur les `jours`
    derniers jours de `mcp_log`, ou None quand il ne se mesure pas : une base
    SQLite (le journal du MCP n'existe qu'en MySQL), une table absente, une
    lecture refusée. Compté par `token_ref` (« compte:<id> ») : `who` est
    tronqué à 64 signes. `autres` : les appels d'avant les comptes."""
    if dialect == "sqlite":
        return None
    depuis = _dt((now or datetime.now()) - timedelta(days=int(jours)))
    t = _t("mcp_log", meta_db, dialect)
    ph = _ph(dialect)
    try:
        refs = _exec(conn_factory,
                     "SELECT `token_ref` AS ref, COUNT(*) AS n, MAX(`called_at`) AS dernier "
                     "FROM %s WHERE `called_at` >= %s GROUP BY `token_ref`" % (t, ph),
                     (depuis,), fetch="all")
        outils = _exec(conn_factory,
                       "SELECT `tool` AS outil, COUNT(*) AS n FROM %s WHERE `called_at` >= %s "
                       "GROUP BY `tool` ORDER BY n DESC" % (t, ph), (depuis,), fetch="all")
    except Exception:  # noqa: BLE001 — absente, refusée, démonstration : non mesuré
        return None
    par_compte, autres = [], 0
    for r in refs:
        m = _REF_COMPTE.match(str(r.get("ref") or ""))
        if m:
            par_compte.append({"compte_id": int(m.group(1)), "appels": int(r.get("n") or 0),
                               "dernier": _court(r.get("dernier"))})
        else:
            autres += int(r.get("n") or 0)
    par_compte.sort(key=lambda x: (-x["appels"], x["compte_id"]))
    return {"jours": int(jours), "par_compte": par_compte,
            "par_outil": [{"outil": str(r.get("outil") or "?"), "appels": int(r.get("n") or 0)}
                          for r in outils],
            "autres": autres}


# ── la CLI : le recours quand le cockpit ne répond pas ──────────────────────

def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    p = cli_core.Analyseur(prog="core.mcp_admin_core", description=USAGE, epilog=EPILOG,
                           formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--root", default=None, help="la racine de l'instance")
    sub = p.add_subparsers(dest="cmd", required=True)
    # `--root` aussi après le verbe (recopié en bout de ligne, argparse le
    # refusait — « unrecognized arguments », code 2 — au
    # moment même où le cockpit ne répond pas). SUPPRESS : absent ici, la
    # valeur d'avant le verbe reste.
    verbes = [sub.add_parser("etat", help="les réglages du MCP et le nombre de connexions Claude"),
              sub.add_parser("ouvrir", help="le serveur MCP répond (sous %d s)" % TTL_S),
              sub.add_parser("fermer", help="le serveur MCP répond 503 à chaque appel (sous %d s)"
                                            % TTL_S)]
    o = sub.add_parser("outil", help="fermer ou rouvrir un outil")
    for v in verbes + [o]:
        v.add_argument("--root", default=argparse.SUPPRESS, help="la racine de l'instance")
    o.add_argument("nom")
    sens = o.add_mutually_exclusive_group(required=True)
    sens.add_argument("--fermer", action="store_true")
    sens.add_argument("--ouvrir", action="store_true")
    args = p.parse_args(argv)
    try:
        root = db_core.racine() if args.root is None else args.root
        with db_core.dans_la_racine(root):
            cf = db_core.conn_factory(root)
            if cf is None:
                raise ValueError("conn_factory absente de %s — à faire : la déclarer (la "
                                 "fabrique de la base méta)" % db_core.FICHIER)
            kw = {"meta_db": db_core.reglages(root).get("meta_db"),
                  "dialect": db_core.dialecte(cf)}
            actuel = lire(cf, **kw)
            if args.cmd == "etat":
                vivantes = connexions(cf, **kw)
                print(json.dumps({"ouvert": actuel["ouvert"],
                                  "outils_fermes": actuel["outils_fermes"],
                                  "illisibles": actuel["illisibles"],
                                  "connexions_claude": len(vivantes)},
                                 ensure_ascii=False, indent=2))
                return 0
            dits = []
            if args.cmd in ("ouvrir", "fermer"):
                changements = {"ouvert": args.cmd == "ouvrir"}
            else:
                connus = OUTILS_LECTEURS + OUTILS_ECRIVAINS
                if args.nom not in connus:
                    raise ValueError("outil inconnu : %s — à faire : un de %s"
                                     % (args.nom[:40], ", ".join(connus)))
                fermes = set(actuel["outils_fermes"])
                if "*ecriture" in fermes:
                    # Une liste illisible vaut « tous les écrivains fermés » :
                    # elle s'écrit en clair — jamais rouverts par ce geste.
                    fermes.discard("*ecriture")
                    fermes.update(OUTILS_ECRIVAINS)
                    dits.append("la liste des outils fermés était illisible : les outils qui "
                                "écrivent restent fermés — à faire : les rouvrir un à un s'il "
                                "le faut")
                (fermes.add if args.fermer else fermes.discard)(args.nom)
                # Un nom qu'aucun outil ne porte plus (une version passée) ne
                # ferme rien : il ne se réécrit pas. La liste ne s'écrit que si
                # personne ne l'a changée depuis sa lecture, ci-dessus.
                tous = [(n, n not in OUTILS_LECTEURS) for n in connus]
                changements = {"outils_fermes": sorted(fermes & set(connus)),
                               "si_inchange": fermes_parmi(actuel, tous)}
            regler(cf, valider(changements, OUTILS_LECTEURS + OUTILS_ECRIVAINS), par="cli",
                   **kw)
        for dit in dits:
            print("mcp : %s" % dit)
        print("mcp : réglage enregistré — le serveur MCP l'applique sous %d s" % TTL_S)
        return 0
    except ValueError as e:
        print("mcp : %s" % e, file=sys.stderr)
        return 1
    except Exception as e:  # noqa: BLE001
        print("mcp : erreur interne — %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
