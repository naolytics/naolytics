"""Le rejeu des règles mesurées — `controles_core`.

Une règle « mesuré » en vigueur porte sa requête et son CONSTAT : ce que la
requête a rendu, sous le profil de son auteur, quand la règle a été écrite
(`doctrine_core._constat`). Une fois par jour, le cycle (`cycle.py`) la
REJOUE sous ce même profil et compare les empreintes :

- `tient` : elle rend toujours ce qu'elle rendait — rien de plus : le
  rejeu compare deux résultats, il ne juge pas le texte de la règle ;
- `a_change` : elle rend autre chose — le chiffre que la règle cite n'est
  plus celui de la base ;
- `en_erreur` : elle ne tourne plus sous ce profil (une table renommée,
  un droit retiré, une fonction qui attend) — la classe de l'erreur, ou ce
  que la requête fait de trop, jamais un détail de la base ;
- `a_confirmer` : une PREMIÈRE anomalie après un contrôle sain — elle n'a
  pas pu tourner cette fois, sous une connexion pourtant ouverte (un délai
  dépassé, une connexion perdue), ou elle a rendu autre chose (une table
  en cours de rechargement répond sans erreur, avec un autre chiffre). Une
  seule anomalie ne dit rien de la règle : elle ne se dit pas « à revoir »,
  et le rejeu la REPREND à un cycle suivant, `REPRISE_S` plus tard au plus
  tôt.

LA RÈGLE DES ÉTATS : le contrôle range ce qu'il VOIT (`tient`, `a_change`,
`en_erreur`) — sauf une anomalie après un état SAIN, qui se range
`a_confirmer`. Sain : telle qu'elle se servait à cet instant, la règle ne
disait rien — jamais contrôlée ou `tient`, ET son dernier regard confirme
encore, ET le rejeu ne l'a pas écartée (ci-dessous). Une règle « à
revoir », quelle qu'en soit la raison — elle a changé, elle ne tourne plus, le
rejeu ne l'avait pas reprise ou l'avait écartée —, le reste donc tant qu'un
contrôle ne la trouve pas saine : ni une erreur de passage ni un premier écart
ne la blanchissent. `depuis` garde la date de la première anomalie de la série.

LA TENTATIVE SE RANGE AVANT L'EXÉCUTION, À PART DU CONTRÔLE : la requête
est celle d'un compte, et elle tourne ici sans personne devant. Avant de la
lancer, le rejeu range l'instant de sa tentative (`tentee_le`) et la compte
(`essais`) ; le verdict les efface. Une tentative ne touche pas au dernier
contrôle ABOUTI : pendant la requête, et si le processus s'arrête pendant
elle (un redémarrage), la règle se sert comme avant — un arrêt du processus
ne dit rien de la règle. Au redémarrage elle n'est plus due avant
`REPRISE_S`, et le worker ne retombe pas sur elle en boucle. Deux
tentatives de suite sans verdict : le rejeu l'ÉCARTE (`_ecartee`). Elle se
sert alors « pas relancée », donc « à revoir », avec cette cause et le jour
de sa reprise tant qu'elle est attendue (`ECARTEE`, `_reprise`,
`_attendue`) — une règle `a_change` ou `en_erreur` garde sa raison —, et
il ne la reprend que `REPRISE_ECARTEE_J` jours plus tard :
deux redéploiements tombés sur elle se réparent seuls si cette reprise
aboutit — interrompue encore, elle reste écartée autant de jours de plus
—, et une requête qui ferait tomber le worker ne le fait plus qu'une fois
par semaine. Pendant la seconde tentative elle-même, le temps de sa
requête, elle se lit déjà écartée.

Une connexion de profil qui ne S'OUVRE pas (sa variable absente du service
qui rejoue, l'entrepôt injoignable à cette heure) ne dit rien de la règle :
rien ne se range, la règle garde son dernier contrôle, et le bilan la
compte (`sans_connexion`) et nomme le profil (`profils_fermes`) — une panne
ne fait pas passer toutes les règles pour cassées. Elle reste DUE : chaque
cycle réessaie d'ouvrir ce profil, une fois, et ses règles ne prennent la
place d'aucune autre.

UN CONTRÔLE VIEILLIT. Un rejeu qui ne tourne plus — le worker arrêté, la
licence suspendue, un profil qui ne s'ouvre plus — ne peut pas le dire
lui-même : c'est la LECTURE qui le dit (`avec_controles`). Une règle dont
le dernier regard — son dernier contrôle, à défaut son constat — ne
confirme plus rien se sert « pas relancée depuis le … », et se lit « à
revoir » : l'absence de marque ne vaut jamais preuve ; une règle `a_change`
ou `en_erreur` garde sa raison. UN SEUL JUGE dit si un regard confirme encore,
celui des chiffres de référence (`calibration_core.peremption`, sur le
réglage `rejeu_valable_jours` de `calibration.json`, 7 jours par défaut) :
trop vieux, illisible, ou daté de plus d'un jour dans le futur — une
horloge fausse —, il ne confirme rien, que le rejeu soit celui d'un
chiffre de référence ou celui d'une règle. Pour une règle, ce seuil ne
descend pas sous `JOURS_MIN` jours (`jours_valables`) : son rejeu est
quotidien, à une heure qui varie — à un jour, elle se lirait « pas
relancée » chaque jour, le temps que le rejeu du lendemain arrive.

Un contrôle ne touche pas à la règle. Il se range à part, dans
`doctrine_controles` — UNE ligne par version : son dernier contrôle, et la
date depuis laquelle elle est dans cet état —, et se dit là où la règle se
sert, à ceux qui la lisent (`avec_controles`, `doctrine_core.controle_dit`).
Il ne garde JAMAIS ce que la requête rend aujourd'hui : le rejeu n'écrit
aucune valeur dans la doctrine — qui lit les tables de la règle rejoue sa
requête. Écrire une règle, la remplacer, la rendre commune restent des
gestes de personnes, par le circuit (`circuit_core`) : le rejeu constate,
il ne décide de rien.

Ce qui ne se rejoue pas : une règle mesurée d'avant le constat (un EXPLAIN,
et le résultat que son auteur a déclaré — rien à quoi se comparer), et une
règle qui n'est plus en vigueur (sa ligne reste, personne ne la sert).

CE QUI EST DÛ (`_due`) — `rejouer` s'appelle à CHAQUE cycle et ne prend que
cela : une règle jamais contrôlée ; une règle dont le dernier contrôle est
d'un jour passé ; une règle `a_confirmer` depuis `REPRISE_S` au moins. Une
règle `en_erreur` se reprend une fois par jour, comme les autres. Une
tentative restée sans verdict repousse tout cela : `REPRISE_S` après elle
et, pour une règle écartée, `REPRISE_ECARTEE_J` jours. Un passage est borné deux
fois : `CONTROLES_PAR_PASSAGE` règles REJOUÉES au plus — celles d'un profil
fermé ne comptent pas —, et `BUDGET_S` secondes : passé ce temps, aucune
autre ne commence. Ce qui reste est repris au cycle suivant, les moins
récemment REGARDÉES d'abord (`_regard` : la dernière tentative, à défaut
le dernier contrôle) : avec plus de règles dues qu'un passage n'en prend,
chacune attend son tour, et celle qui vient d'interrompre un passage ne
repasse pas devant les autres. Chaque exécution tient dans la durée que
borne la connexion du profil (`doctrine_core.ouvreur_de_profil`), et sa
lecture est bornée en lignes et en poids (`doctrine_core._lire_bornee`).

Le rejeu tourne sous le PROFIL DU CONSTAT, tel qu'il a été rangé : il ne
relit pas le compte de l'auteur. Une règle en vigueur dont l'auteur a
changé de profil, ou dont le compte est fermé, se rejoue encore sous le
profil qui l'a mesurée — il n'en sort qu'un état, lu de ceux qui lisent
déjà ses tables.

Ce module ne crée sa table qu'à la première ÉCRITURE ; une lecture lit une
table absente comme vide. Il n'altère aucune table existante. Un contrôle
ne s'efface jamais pour se réécrire : la ligne d'une version naît à sa
première tentative, puis se met à jour — une écriture qui échoue laisse le
contrôle d'avant.
"""
import time
from datetime import datetime, timedelta

from . import calibration_core, db_core, doctrine_core

ETATS = doctrine_core.CONTROLES
CONTROLES_PAR_PASSAGE = 40
# Un passage ne commence plus de rejeu passé ce temps (secondes) : le cycle
# suivant reprend ce qui reste.
BUDGET_S = 120
# Une première anomalie (`a_confirmer`) se reprend au plus tôt après ce délai
# (secondes) : deux essais coup sur coup tombent dans la même panne.
REPRISE_S = 1800
ERREUR_MAX = 80
# Une règle ÉCARTÉE n'est reprise qu'au bout de ce nombre de jours. Ce délai ne suit pas
# `rejeu_valable_jours` : il ne dit rien de l'âge d'un contrôle.
REPRISE_ECARTEE_J = 7
# Le rejeu est quotidien : en deçà de ce nombre de jours, son silence ne dit rien. Le seuil
# d'âge d'une règle ne descend donc pas dessous (`jours_valables`), et la reprise d'une
# règle écartée s'attend encore ce temps-là, passé son jour (`_attendue`).
JOURS_MIN = 2
# La cause que porte une règle ÉCARTÉE, là où elle se sert : deux tentatives de suite
# n'ont pas rendu de verdict — le processus s'est arrêté pendant sa requête, ou le verdict
# n'a pas pu se ranger. Elle dit le JOUR de sa reprise (`_reprise`) : la date servie avec
# elle est celle du dernier contrôle abouti, pas celle de la dernière tentative. Elle ne
# se sert que tant que cette reprise est attendue (`_attendue`).
ECARTEE = ("deux contrôles de suite n'ont pas abouti : l'installation réessaiera à partir du %s")
# La cause que porte une règle dont le dernier regard est daté de plus d'un jour dans le
# futur (`calibration_core.REJEU_AVANCE_TOLEREE`) : une horloge fausse ne confirme rien.
# Le rejeu refait ce contrôle s'il le voit lui aussi dans le futur (`_due` — sauf
# tentative restée sans verdict : elle décide seule de la reprise) ; sinon les deux
# horloges ne s'accordent pas, et l'une d'elles est à régler.
AVANCE = ("son dernier contrôle est daté dans le futur et ne confirme rien : l'heure du service "
          "qui contrôle, ou celle du cockpit, est fausse ou l'a été")
# Ce que dit le bilan quand rien n'est dû : tout a été rejoué ce jour.
DEJA_REJOUEES = "déjà rejouées"
SANS_REGLE = "aucune règle mesurée à rejouer"

DDL = {
    "mysql": [
        """
        CREATE TABLE IF NOT EXISTS {t} (
          `version_id`  BIGINT       NOT NULL,
          `controle_le` DATETIME     NULL,
          `etat`        VARCHAR(16)  NULL,
          `depuis`      DATETIME     NULL,
          `erreur`      VARCHAR(190) NULL,
          `tentee_le`   DATETIME     NULL,
          `essais`      INT          NOT NULL DEFAULT 0,
          PRIMARY KEY (`version_id`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
    ],
    "sqlite": [
        """
        CREATE TABLE IF NOT EXISTS {t} (
          version_id  INTEGER PRIMARY KEY,
          controle_le TEXT NULL,
          etat        TEXT NULL,
          depuis      TEXT NULL,
          erreur      TEXT NULL,
          tentee_le   TEXT NULL,
          essais      INTEGER NOT NULL DEFAULT 0
        )
        """,
    ],
}

_ph = db_core.ph
_exec = db_core.executer
_table_absente = db_core.table_absente
_dt = doctrine_core._dt


def _t(meta_db=None, dialect="mysql"):
    return db_core.meta_table("doctrine_controles", dialect=dialect, meta_db=meta_db)


def assurer_schema(conn_factory, meta_db=None, dialect="mysql"):
    """Crée la table si elle manque — seul `rejouer` l'appelle, et seulement
    quand il a une tentative ou un contrôle à ranger. Une ligne porte le
    dernier contrôle ABOUTI de sa version (`controle_le`, `etat`, `depuis`,
    `erreur` — vides tant qu'aucun n'a abouti) et, à part, sa tentative en
    cours ou restée sans verdict (`tentee_le`, et `essais` : combien de
    suite)."""
    for stmt in DDL[dialect]:
        db_core.creer_table(conn_factory, stmt.format(t=_t(meta_db, dialect)))


def _lire(conn_factory, sql, params=None):
    """Une lecture : une table absente se lit vide."""
    try:
        return _exec(conn_factory, sql, params, fetch="all") or []
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return []
        raise


def _rangs(conn_factory, meta_db=None, dialect="mysql"):
    """Les lignes telles qu'elles sont RANGÉES → `{version: ligne}`."""
    return {int(r["version_id"]): dict(r)
            for r in _lire(conn_factory, "SELECT * FROM %s" % _t(meta_db, dialect))}


def _servi(r):
    return {"le": str(r.get("controle_le") or "")[:19], "etat": r.get("etat"),
            "depuis": str(r.get("depuis") or "")[:19], "erreur": r.get("erreur") or None}


def _abouti(rang):
    """Le dernier contrôle ABOUTI d'une ligne rangée, dans la forme où il se
    sert ; None quand elle n'en porte pas (aucune ligne, ou sa seule
    tentative)."""
    return _servi(rang) if rang and rang.get("etat") in ETATS else None


def derniers(conn_factory, meta_db=None, dialect="mysql"):
    """Le dernier contrôle ABOUTI de chaque version, tel qu'il a été rangé →
    `{version: {"le", "etat", "depuis", "erreur"}}` — `erreur` : la classe
    de l'erreur, ou ce que la requête fait de trop (`doctrine_core.interdit`),
    pour un `a_confirmer` ou un `en_erreur`. Une version dont
    la ligne ne porte qu'une tentative n'y est pas. Table absente : {}. Ce
    qui se SERT tient compte, en plus, de l'âge et de la mise à l'écart :
    `avec_controles`."""
    rangs = _rangs(conn_factory, meta_db, dialect)
    return {vid: _servi(r) for vid, r in rangs.items() if _abouti(r) is not None}


def _maintenant():
    """L'instant d'une lecture, en heure locale — celle où le rejeu date ses
    contrôles. Seule, pour que les tests la tiennent."""
    return datetime.now()


def jours_valables(jours=None):
    """Les jours pendant lesquels le contrôle d'une règle confirme encore :
    ceux du rejeu de calibration, pour cette instance (`calibration_core.
    rejeu_valable_jours` : le réglage de `calibration.json`, 7 par défaut).
    Sans instance lisible : le défaut du moteur. `jours` donné : lui, s'il
    est un réglage valable — un entier de 1 à 90 —, sinon le défaut du
    moteur : la règle du juge (`calibration_core.peremption`). Jamais moins
    de `JOURS_MIN` : le rejeu d'une règle est quotidien, à une heure qui
    varie avec la durée de l'ETL — au seuil d'un jour, chaque règle se
    lirait « pas relancée » entre sa vingt-quatrième heure et le rejeu du
    lendemain, et n'y serait plus saine (`rejouer`)."""
    if jours is not None:
        valables = calibration_core._jours_valables(jours)
    else:
        try:
            valables = calibration_core.rejeu_valable_jours(db_core.racine())
        except Exception:  # noqa: BLE001 — pas d'instance, pas de réglage : le défaut
            valables = calibration_core.REJEU_VALABLE_JOURS
    return max(JOURS_MIN, valables)


def _perime(vu, jours, quand):
    """Le regard daté `vu` confirme-t-il encore à l'instant `quand` ? → None
    s'il confirme, `"vieux"` ou `"futur"` sinon : le juge des chiffres de
    référence (`calibration_core.peremption`), et lui seul. À part : un
    seul attribut à remplacer pour une suite de tests qui date ses règles
    sans en juger l'âge."""
    return calibration_core.peremption(vu, jours, now=quand)


def _vieilli(c, constat, quand, jours, reprise=None):
    """Le contrôle tel qu'il se SERT à l'instant `quand` : `c` lui-même — le
    dernier contrôle abouti, None sans lui —, ou `perime` quand le dernier
    regard sur la mesure — son dernier contrôle, à défaut son constat — ne
    confirme plus rien. UN SEUL JUGE en décide, celui des chiffres de
    référence (`_perime`, sur `jours`) : plus de `jours` jours (`jours`
    pile confirme encore), une date illisible — servie « ? » —, ou plus
    d'un jour d'avance — une horloge fausse, que `erreur` dit alors
    (`AVANCE`). `perime` encore, sans attendre, pour une règle que le rejeu
    a ÉCARTÉE (`reprise` : l'instant où il la reprend, `_reprise`) :
    `erreur` en porte la cause et ce jour (`ECARTEE`) tant que cette reprise
    est attendue (`_attendue`) ; sinon la cause se tait, ou dit l'horloge
    fausse (`AVANCE`). Une règle `a_change` ou `en_erreur` garde sa raison :
    elle est déjà « à revoir »."""
    if c is not None and c.get("etat") in ("a_change", "en_erreur"):
        return c
    vu = (c or {}).get("le") or (constat or {}).get("le")
    perime = _perime(vu, jours, quand)
    if reprise is None and perime is None:
        return c
    if reprise is not None and _attendue(reprise, quand):
        cause = ECARTEE % _dt(reprise)[:10]
    else:
        cause = AVANCE if perime == "futur" else None
    le = str(vu)[:19] if _instant(vu) is not None else "?"     # illisible : elle ne se sert pas
    return {"le": le, "etat": doctrine_core.CONTROLE_PERIME, "depuis": le, "erreur": cause}


def avec_controles(conn_factory, versions, meta_db=None, dialect="mysql", now=None,
                   jours=None):
    """Pose sur chaque version EN VIGUEUR « mesuré » qui porte un constat
    son dernier contrôle (`mesure["controle"]`, la forme de `derniers`), et
    rend la liste. `versions` : les versions telles qu'elles viennent d'être
    lues — la base entière, ou l'historique d'une ancre —, AVANT tout filtre
    de lecture : c'est sur elles que se juge ce qui est en vigueur
    (`doctrine_core.courantes`), et le contrôle d'une version remplacée ou
    retirée ne dit plus rien de la règle. Pour ce qui SERT les règles — le
    brief, la recherche, le cockpit, la ligne de commande : il se lit avec
    la règle, de ceux qui la lisent. Une seule lecture, et seulement s'il y
    a une mesure à éclairer.

    Le contrôle VIEILLIT ici (`_vieilli`, à l'instant `now` — l'horloge du
    lecteur par défaut) : une règle que le rejeu n'a pas reprise depuis plus
    de `jours` jours (`jours_valables` par défaut : le seuil de l'instance)
    se sert `perime`, qu'elle ait été contrôlée ou jamais — et de même, sans
    attendre, une règle que le rejeu a écartée (`_ecartee`). Une version
    plus jeune, jamais rejouée, reste telle quelle. Les versions données sont
    modifiées sur place : elles viennent d'être lues, jamais d'un cache
    partagé."""
    vivantes = {e.get("id") for e in doctrine_core.courantes(versions)}
    mesurees = [v for v in versions or ()
                if v.get("id") in vivantes and isinstance(v.get("mesure"), dict)
                and v["mesure"].get("constat")]
    if not mesurees:
        return versions
    quand = now or _maintenant()
    jours = jours_valables(jours)
    rangs = _rangs(conn_factory, meta_db, dialect)
    for v in mesurees:
        rang = rangs.get(v.get("id"))
        c = _vieilli(_abouti(rang), v["mesure"].get("constat"), quand, jours, _reprise(rang))
        if c is not None:
            v["mesure"] = dict(v["mesure"], controle=c)
    return versions


def a_rejouer(conn_factory, meta_db=None, dialect="mysql"):
    """Les règles « mesuré » EN VIGUEUR qui portent un constat →
    `[(version, requête, constat rangé)]`, dans l'ordre des numéros. Une
    mesure d'avant le constat n'y est pas : rien à quoi la comparer. Sans
    aucune mesure en base, une seule lecture, courte."""
    brutes = {int(r["id"]): r.get("mesure") for r in _lire(
        conn_factory, "SELECT `id`, `mesure` FROM %s WHERE `nature`=%s"
        % (doctrine_core._tv(meta_db, dialect), _ph(dialect)), ("mesure",))}
    if not brutes:
        return []
    en_vigueur = sorted(int(e["id"]) for e in doctrine_core.courantes(doctrine_core.versions(
        conn_factory, None, meta_db, dialect)) if e.get("nature") == "mesure")
    out = []
    for vid in en_vigueur:
        constat = doctrine_core.constat_brut(brutes.get(vid))
        requete = (doctrine_core._mesure_lue(brutes.get(vid)) or {}).get("requete")
        if constat is not None and requete:
            out.append((vid, requete, constat))
    return out


def _instant(v):
    """Un horodatage rangé (texte `YYYY-MM-DD HH:MM:SS`, ou le datetime que
    rend MySQL) → datetime, None s'il ne se lit pas."""
    if isinstance(v, datetime):
        return v.replace(tzinfo=None)
    try:
        return datetime.strptime(str(v or "")[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def _essais(rang):
    """Les tentatives de suite restées sans verdict, pour cette ligne."""
    try:
        return int((rang or {}).get("essais") or 0)
    except (TypeError, ValueError, OverflowError):
        return 0


def _ecartee(rang):
    """Vrai pour une règle que le rejeu a ÉCARTÉE : deux tentatives de suite,
    au moins, n'ont pas rendu de verdict — le processus s'est arrêté pendant
    sa requête, ou le verdict n'a pas pu se ranger."""
    return (bool(rang) and _essais(rang) >= 2
            and _instant(rang.get("tentee_le")) is not None)


def _reprise(rang):
    """L'instant où le rejeu reprend une règle ÉCARTÉE : `REPRISE_ECARTEE_J`
    jours après sa dernière tentative (`_due`) ; None pour une règle qui ne
    l'est pas. Une tentative datée de ce délai ou plus dans l'avenir de qui
    rejoue — une horloge fausse — se reprend avant cet instant : `_due`
    compte ce délai dans les deux sens. Datée à la fin du calendrier, elle
    rend le dernier instant qui s'écrive : une ligne ne fait pas tomber la
    lecture de la doctrine."""
    if not _ecartee(rang):
        return None
    try:
        return _instant(rang.get("tentee_le")) + timedelta(days=REPRISE_ECARTEE_J)
    except OverflowError:
        return datetime.max


def _attendue(reprise, quand):
    """La reprise d'une règle écartée se dit-elle à l'instant `quand` ? Tant
    qu'elle est ATTENDUE : le rejeu ne reprend pas la règle avant ce jour
    (`_due`), et ce jour n'est pas passé de plus de `JOURS_MIN` jours. Hors
    de là, ce jour ne se promet pas. Avant : une tentative datée de
    `REPRISE_ECARTEE_J` jours ou plus dans le futur de qui lit — une horloge
    fausse — rend la règle due aussitôt. Après : le rejeu ne l'a pas
    reprise, il ne tourne pas pour elle. Jugé à l'horloge de qui lit, quand
    `_due` l'est à celle du service qui rejoue : ce jour ne tient que si
    elles s'accordent."""
    delai = timedelta(days=REPRISE_ECARTEE_J)
    # `reprise` vaut la tentative plus ce délai (`_reprise`) : deux délais avant elle, c'est
    # une tentative datée de ce délai dans le futur de qui lit — la borne de `_due`.
    return -2 * delai < quand - reprise <= timedelta(days=JOURS_MIN)


def _regard(rang):
    """Le dernier instant où le rejeu a regardé cette règle — sa tentative, à
    défaut son contrôle —, en texte ; '' sans aucun : elle passe la
    première."""
    r = rang or {}
    return str(r.get("tentee_le") or r.get("controle_le") or "")


def _due(rang, quand):
    """Cette règle est-elle DUE à l'instant `quand` ? `rang` : sa ligne
    rangée (None : jamais contrôlée, jamais tentée). Une tentative restée
    sans verdict décide d'abord : due `REPRISE_S` après elle — et, pour une
    règle écartée (`_ecartee`), `REPRISE_ECARTEE_J` jours après elle
    seulement, quel que soit le seuil d'âge de l'instance ; ce délai se
    compte dans les deux sens : une horloge reculée de moins que lui ne la
    rend pas due plus tôt ; reculée de ce délai ou plus, elle l'est
    aussitôt. Sinon, due :
    sans contrôle abouti, ou avec un contrôle illisible, ou daté dans
    l'avenir (une horloge reculée) ; `a_confirmer` depuis `REPRISE_S` au
    moins ; sinon, un dernier contrôle d'un jour passé — pour une règle en
    erreur, `REPRISE_S` au moins après lui."""
    if not rang:
        return True
    tentee = _instant(rang.get("tentee_le"))
    if tentee is not None:
        attente = REPRISE_ECARTEE_J * 86400 if _ecartee(rang) else REPRISE_S
        return abs((quand - tentee).total_seconds()) >= attente
    if rang.get("etat") not in ETATS:
        return True
    le = _instant(rang.get("controle_le"))
    if le is None or le > quand:
        return True
    if rang["etat"] in ("a_confirmer", "en_erreur"):
        if (quand - le).total_seconds() < REPRISE_S:
            return False
        if rang["etat"] == "a_confirmer":
            return True
    return le.date() < quand.date()


def _classe(e):
    """La classe de l'erreur qui a empêché l'exécution — celle de la base,
    que `doctrine_core.MesureNonExecutee` garde en cause ; jamais son
    message (hôte, table, utilisateur SQL)."""
    cause = e.__cause__ if e.__cause__ is not None else e
    return type(cause).__name__[:ERREUR_MAX]


def _tenter(conn_factory, vid, quand, meta_db=None, dialect="mysql"):
    """Range la TENTATIVE de cette version, avant sa requête : son instant,
    et une de plus au compte des tentatives sans verdict (`essais`). Le
    dernier contrôle abouti n'est pas touché ; la ligne naît ici pour une
    règle jamais contrôlée."""
    t, ph = _t(meta_db, dialect), _ph(dialect)
    assurer_schema(conn_factory, meta_db, dialect)
    compter = ("UPDATE %s SET `tentee_le`=%s, `essais`=`essais`+1 WHERE `version_id`=%s"
               % (t, ph, ph))
    if _exec(conn_factory, compter, (_dt(quand), int(vid)), fetch="n"):
        return
    try:
        _exec(conn_factory, "INSERT INTO %s (`version_id`, `tentee_le`, `essais`) VALUES "
              "(%s, %s, 1)" % (t, ph, ph), (int(vid), _dt(quand)))
    except Exception:  # noqa: BLE001 — un autre passage vient de créer la ligne
        if not _exec(conn_factory, compter, (_dt(quand), int(vid)), fetch="n"):
            raise


def _ranger(conn_factory, vid, etat, erreur, quand, avant, meta_db=None, dialect="mysql"):
    """Range LE contrôle de cette version — son verdict —, et efface sa
    tentative. `avant` : sa ligne d'AVANT ce passage. `depuis` : la date
    depuis laquelle la règle tient, ou celle de la PREMIÈRE anomalie de la
    série — gardée d'une anomalie à l'autre (`a_confirmer`, `a_change`,
    `en_erreur`), remise à cet instant quand la règle passe de saine à
    anormale, ou l'inverse. La ligne se met à jour : elle ne s'efface jamais
    pour se réécrire, et une écriture qui échoue laisse le contrôle
    d'avant."""
    dure = bool(avant) and avant.get("etat") in ETATS and (
        (avant["etat"] == "tient") == (etat == "tient"))
    depuis = (str(avant.get("depuis") or "")[:19] or _dt(quand)) if dure else _dt(quand)
    t, ph = _t(meta_db, dialect), _ph(dialect)
    assurer_schema(conn_factory, meta_db, dialect)
    valeurs = (_dt(quand), etat, depuis, erreur)
    if _exec(conn_factory, "UPDATE %s SET `controle_le`=%s, `etat`=%s, `depuis`=%s, "
             "`erreur`=%s, `tentee_le`=NULL, `essais`=0 WHERE `version_id`=%s"
             % (t, ph, ph, ph, ph, ph), valeurs + (int(vid),), fetch="n"):
        return
    # Aucune ligne changée : elle manque — un contrôle rangé sans tentative —, ou elle
    # porte déjà exactement ce contrôle (MySQL compte les lignes CHANGÉES).
    if _exec(conn_factory, "SELECT `version_id` FROM %s WHERE `version_id`=%s" % (t, ph),
             (int(vid),), fetch="one") is not None:
        return
    _exec(conn_factory, "INSERT INTO %s (`version_id`, `controle_le`, `etat`, `depuis`, "
          "`erreur`) VALUES (%s, %s, %s, %s, %s)" % (t, ph, ph, ph, ph, ph),
          (int(vid),) + valeurs)


_COMPTEUR = {"tient": "tiennent", "a_change": "ont_change", "a_confirmer": "a_confirmer",
             "en_erreur": "en_erreur"}
_JOURNAL = {"a_change": "a changé", "en_erreur": "ne tourne plus"}


def _au_journal(etat, erreur):
    if etat == "a_confirmer":
        return "n'a pas pu tourner, à reprendre" if erreur else "a rendu autre chose, à confirmer"
    return _JOURNAL[etat]


def rejouer(conn_factory, ouvrir_profil, now=None, limite=CONTROLES_PAR_PASSAGE,
            budget_s=BUDGET_S, meta_db=None, dialect="mysql", log=None, horloge=None,
            jours=None):
    """REJOUE les règles mesurées en vigueur qui sont DUES à cet instant
    (`_due`) — les moins récemment regardées d'abord (`_regard`), une règle
    jamais regardée avant toutes —, chacune sous le profil de son constat
    (`ouvrir_profil(profil)`, la connexion de lecture de ce profil :
    `doctrine_core.ouvreur_de_profil`), et range le contrôle de chacune. Le
    cycle l'appelle à chaque passage : sans rien de dû, il ne fait que
    lire. → `{"mesurees", "rejouees", "tiennent", "ont_change",
    "a_confirmer", "en_erreur", "sans_connexion", "profils_fermes",
    "ecartees", "restent"}` —

    - `mesurees` : les règles mesurées en vigueur qui portent un constat ;
    - `rejouees` : celles de ce passage, réparties entre `tiennent`,
      `ont_change`, `en_erreur` et `a_confirmer` (une première anomalie
      après un contrôle sain : à reprendre) ;
    - `sans_connexion` : dues, mais la connexion de leur profil ne s'est pas
      ouverte — rien n'est rangé pour elles, elles ne comptent pas dans
      `limite`, et un profil qui ne s'ouvre pas n'est essayé qu'une fois
      par passage ; `profils_fermes` : leurs noms, triés ;
    - `ecartees` : celles que le rejeu a écartées (`_ecartee`) et ne
      reprend pas à ce passage ;
    - `restent` : dues, laissées au cycle suivant par `limite` (le nombre
      de règles REJOUÉES) ou par `budget_s` (passé ce temps, aucune autre
      ne commence ; `horloge` : une horloge monotone, pour les tests).

    Ce que le contrôle VOIT : `tient` ; `a_change` — elle rend autre chose,
    ou désormais plus de lignes, plus de poids qu'une mesure n'en porte, ou
    aucune colonne — ; `en_erreur` — elle ne s'exécute pas sous une
    connexion ouverte, par la classe de l'erreur, et toute autre exception
    d'UNE règle de même : aucune n'arrête les autres ; ou elle fait plus que
    lire (`doctrine_core.interdit`), et ne se lance pas. Ce qu'il RANGE suit la
    règle des états (le module) : après un état SAIN — la règle telle
    qu'elle se servait à cet instant, son âge compris (`jours` :
    `jours_valables` par défaut) —, une anomalie se range `a_confirmer`. La
    tentative se range avant l'exécution, à part (`_tenter`). Ce que la
    requête rend n'est jamais gardé, et rien ne s'écrit dans
    `doctrine_versions`. Sans `ouvrir_profil` : ValueError — rien ne se
    rejoue à l'aveugle."""
    if ouvrir_profil is None:
        raise ValueError("controles : aucune connexion de profil — le rejeu ne tourne que là "
                         "où une instance ouvre ses profils de lecture")
    quand = now or datetime.now()
    jours = jours_valables(jours)
    horloge = horloge or time.monotonic
    kw = {"meta_db": meta_db, "dialect": dialect}
    cibles = a_rejouer(conn_factory, **kw)
    bilan = {"mesurees": len(cibles), "rejouees": 0, "tiennent": 0, "ont_change": 0,
             "a_confirmer": 0, "en_erreur": 0, "sans_connexion": 0, "profils_fermes": [],
             "ecartees": 0, "restent": 0}
    if not cibles:
        return bilan
    avant = _rangs(conn_factory, **kw)
    dues = sorted((c for c in cibles if _due(avant.get(c[0]), quand)),
                  key=lambda c: (_regard(avant.get(c[0])), c[0]))
    reprises = {c[0] for c in dues}
    bilan["ecartees"] = sum(1 for c in cibles
                            if c[0] not in reprises and _ecartee(avant.get(c[0])))
    limite, debut, fermes = max(0, int(limite)), horloge(), set()
    for vid, requete, constat in dues:
        profil = constat.get("profil")
        if profil in fermes:
            bilan["sans_connexion"] += 1
            continue
        if bilan["rejouees"] >= limite or horloge() - debut > budget_s:
            bilan["restent"] += 1
            continue
        try:
            conn = ouvrir_profil(profil)
        except Exception:  # noqa: BLE001 — la connexion, pas la règle
            fermes.add(profil)
            bilan["sans_connexion"] += 1
            continue
        hier = avant.get(vid)
        # Saine : telle qu'elle se servait à cet instant, la règle ne disait rien.
        servi = _vieilli(_abouti(hier), constat, quand, jours, _reprise(hier))
        sain = servi is None or servi.get("etat") == "tient"
        try:
            # La tentative, AVANT la requête : un arrêt du processus la laisse rangée.
            _tenter(conn_factory, vid, quand, **kw)
        except BaseException:
            # La base méta ne range pas : la connexion du profil, ouverte, se referme.
            doctrine_core._fermer_sans_bruit(conn)
            raise
        try:
            # La preuve referme la connexion qu'on lui rend.
            neuf = doctrine_core._prouver_sous_le_profil(requete, profil, lambda p: conn,
                                                         quand)
        except doctrine_core.MesureNonExecutee as e:
            vu = "en_erreur"
            erreur = doctrine_core.interdit(requete) or _classe(e)
        except ValueError:
            # Le refus du constat lui-même : trop de lignes, trop lourde, aucune
            # colonne — la requête tourne, et ne rend plus une mesure.
            vu, erreur = "a_change", None
        except Exception as e:  # noqa: BLE001 — aucune erreur d'UNE règle n'arrête les autres
            vu, erreur = "en_erreur", _classe(e)
        else:
            vu = "tient" if neuf["empreinte"] == constat["empreinte"] else "a_change"
            erreur = None
        # Après un état sain, une anomalie attend sa reprise avant de se dire.
        etat = vu if vu == "tient" or not sain else "a_confirmer"
        _ranger(conn_factory, vid, etat, erreur, quand, hier, **kw)
        bilan["rejouees"] += 1
        bilan[_COMPTEUR[etat]] += 1
        if log is not None and etat != "tient":
            log("contrôles : la règle n° %d %s" % (vid, _au_journal(etat, erreur)))
    bilan["profils_fermes"] = sorted(str(p) for p in fermes)
    return bilan


def bilan_dit(bilan):
    """Le bilan d'un passage, en une ligne — celle du cycle."""
    sans, restent = bilan.get("sans_connexion") or 0, bilan.get("restent") or 0
    ecartees = bilan.get("ecartees") or 0
    if not bilan.get("rejouees") and not sans and not restent and not ecartees:
        return DEJA_REJOUEES if bilan.get("mesurees") else SANS_REGLE
    dit = "%d rejouée(s) : %d tiennent, %d ont changé, %d en erreur" % (
        bilan.get("rejouees") or 0, bilan.get("tiennent") or 0, bilan.get("ont_change") or 0,
        bilan.get("en_erreur") or 0)
    if bilan.get("a_confirmer"):
        dit += ", %d à reprendre" % bilan["a_confirmer"]
    if sans:
        noms = ", ".join(bilan.get("profils_fermes") or ())
        dit += " ; %d sans connexion de leur profil%s" % (sans, " (%s)" % noms if noms else "")
    if ecartees:
        dit += " ; %d écartée(s) après deux contrôles sans résultat" % ecartees
    return dit + (" ; %d au cycle suivant" % restent if restent else "")
