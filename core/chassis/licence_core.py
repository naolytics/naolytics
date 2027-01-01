"""Le juge de la licence — le châssis (MANAGED par doctrine-core).

Ce qu'il est : le SEUL endroit où se décide si le core sert. `droit()` rend
un verdict — le statut, s'il bloque, la fin de la période payée, le dernier
jour servi, la source de la clé, le message à dire — que le cockpit
(`server_core`), le MCP (`mcp_core`), le cycle et les CLI qui écrivent
consultent tels quels, en appelant `licence_core.droit(...)` comme
ATTRIBUT DU MODULE : un seul juge, que nul ne recopie.

La licence est un droit d'usage payant, borné par la date que porte la
clé et vérifié SUR PLACE, sans réseau : le control plane n'est jamais
dans le chemin d'exécution, la clé l'est. Sans clé valable, le core
cesse de servir — cockpit, MCP, calculs planifiés — et le dit ; il ne
touche jamais aux données du client : sa base, ses fichiers, son dépôt
et sa doctrine restent lisibles et exportables, et ce qui les sert
(l'ETL, la synchro, le harnais, le coffre, les lectures et les exports)
ne passe pas par ici. AUCUN interrupteur : ni variable d'environnement,
ni réglage, ni option ne désarme le juge ni n'ajoute une clé de
confiance — une démonstration est jugée comme les autres. Ce qui n'est
pas signé (la réponse du control plane, le marqueur, la base) ne fait
que restreindre : la règle et son plancher sont dans la docstring de
`sync/licence.py` ; `_rejuger_revocation` l'applique ici.
Le juge est TOTAL : il ne lève jamais ; une base méta injoignable laisse
décider le fichier et l'environnement ; une erreur interne inattendue
garde le dernier verdict obtenu dans le processus, REJUGÉ contre
l'horloge (passé son arrêt, il bloque), et sans verdict antérieur rend
`unknown` (le core s'arrête plutôt que de servir sans savoir) — elle se
dit sur stderr.

Les sources, dont la meilleure clé valable et non révoquée l'emporte
(`sync.licence.retenir`) : le fichier versionné `.doctrine-licence`,
l'environnement (`DOCTRINE_LICENCE_TOKEN`, sinon le `.env` — la seule
source où un `dc1.` se lit, `licence.FORMATS_PAR_SOURCE`), et la table
SENSIBLE `licence_cles` de la base méta, où le cockpit, la télémétrie et
la synchro rangent une clé reçue — la seule que voie un web déployé avant
que son image porte le fichier. L'instance attendue est `instance_id` au
premier niveau du marqueur ; la révocation, le plancher (`revoque_cle_iat`)
des blocs `licence` du marqueur et d'`instance_state` (`licence.revoquee`).
`porteur` donne la clé qui part en `Bearer` sur les canaux montants : la
meilleure de l'instance, base comprise.

Une valeur de clé ne s'imprime, ne se journalise et n'entre dans aucun
message : les verdicts, les retours et les erreurs de ce module n'en
portent jamais. Stdlib : le pilote SQL arrive par `conn_factory`.

CLI : `python3 -m core.licence_core etat [--root DIR] [--json]` (le
verdict ; sortie 1 si bloqué) et `python3 -m core.licence_core recuperer
[--root DIR] [--json]` (demande la clé courante au control plane et
l'écrit dans `.doctrine-licence`, à committer ; sortie 1 si rien n'est
venu). Sortie 2 : erreur interne.
"""
import hashlib
import json
import sys
import threading
import time
from datetime import date, datetime, timezone
from pathlib import Path

from . import cli_core, db_core
from .sync import applier, bundle, config, licence

# Le verdict se garde 30 s par racine et par fabrique : le cockpit et le MCP
# le demandent à chaque requête, la vérification d'une signature en Python
# pur coûte des millisecondes et la base méta un aller-retour. Une clé posée
# (`poser`) vide le cache : elle débloque sans attendre ni redémarrer.
CACHE_S = 30
# Les clés gardées en base : les cinq d'arrêt le plus tardif — la courante,
# et de quoi relire une renouvelée posée en double.
CLES_GARDEES = 5
SOURCES_POSE = ("telemetrie", "cockpit", "synchro")
A_FAIRE = ("un superadmin colle une nouvelle clé sur l'écran de la licence du cockpit, ou `python3 "
           "-m core.licence_core recuperer`")
# Quand la période attend un choix de l'entreprise (`contribution`), aucune clé
# ne se colle : il se fait au cockpit, par un superadmin.
A_FAIRE_AU_COCKPIT = ("un superadmin de l'entreprise ouvre le cockpit : l'écran de la licence lui "
                      "dit quoi faire")
RAISON_INTERNE = "vérification impossible : erreur interne du contrôle de licence"

# La table SENSIBLE des clés posées (`db_core.TABLES_META_SENSIBLES`) :
# chaque clé est l'identifiant de l'instance auprès du control plane, aucun
# profil ne la lit. `empreinte` : le sha256 de la clé, qui l'identifie sans
# la répéter ailleurs ; `arret` en secondes epoch, pour trier sans relire.
DDL_CLES = {
    "mysql": [
        """
        CREATE TABLE IF NOT EXISTS {t} (
          `empreinte`   CHAR(64)    NOT NULL,
          `cle`         TEXT        NOT NULL,
          `instance_id` VARCHAR(64) NOT NULL,
          `fin`         CHAR(10)    NOT NULL,
          `arret`       BIGINT      NOT NULL,
          `source`      VARCHAR(16) NOT NULL,
          `pose_le`     DATETIME    NOT NULL,
          PRIMARY KEY (`empreinte`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """,
    ],
    "sqlite": [
        """
        CREATE TABLE IF NOT EXISTS {t} (
          empreinte   TEXT    PRIMARY KEY,
          cle         TEXT    NOT NULL,
          instance_id TEXT    NOT NULL,
          fin         TEXT    NOT NULL,
          arret       INTEGER NOT NULL,
          source      TEXT    NOT NULL,
          pose_le     TEXT    NOT NULL
        )
        """,
    ],
}

_verrou = threading.Lock()
_cache = {}       # (racine, id(fabrique)) → (instant monotone, verdict)
_derniers = {}    # racine → le dernier verdict obtenu, pour l'erreur interne
# racine → les clés que le dernier jugement AVEC base a lues dans
# `licence_cles` : en mémoire seulement, jamais rendues ni journalisées. Un
# canal montant appelé sans fabrique (l'alerte de santé, le résumé de
# conformité du même processus) présente ainsi la clé courante rangée en
# base, pas celle, plus ancienne, que l'image porte encore (`porteur`).
_vues_en_base = {}


def _journal(message):
    try:
        print(message, file=sys.stderr)
    except Exception:  # noqa: BLE001 — un stderr fermé ne fait pas tomber le juge
        pass


def _racine(root):
    return Path(root if root is not None else db_core.racine()).resolve()


# ── la base méta ────────────────────────────────────────────────────────────

_ph = db_core.ph


def _col(nom, dialect):
    return nom if dialect == "sqlite" else "`%s`" % nom


def _table(meta_db, dialect, root):
    return db_core.meta_table("licence_cles", dialect=dialect, meta_db=meta_db, root=root)


def _table_etat(meta_db, dialect, root):
    return db_core.meta_table("instance_state", dialect=dialect, meta_db=meta_db, root=root)


def _executer(conn_factory, sql, params=None, lire=False):
    """Une instruction (`db_core.executer`) ; les lignes BRUTES si `lire` :
    `_valeur` les lit sous toute fabrique, et le juge reste total."""
    return db_core.executer(conn_factory, sql, params, fetch="all" if lire else None, brut=True)


def _valeur(ligne, nom, i):
    """La colonne `nom` (ou la i-ème) d'une ligne : dict, `sqlite3.Row` ou tuple."""
    try:
        return ligne[nom]
    except (KeyError, IndexError, TypeError):
        try:
            return ligne[i]
        except Exception:  # noqa: BLE001
            return None


_table_absente = db_core.table_absente


def ensure_schema(conn_factory, meta_db=None, dialect="mysql", root=None):
    """Crée `licence_cles` si elle manque (idempotent)."""
    for stmt in DDL_CLES[dialect]:
        db_core.creer_table(conn_factory, stmt.format(t=_table(meta_db, dialect, root)))


def _cles_en_base(conn_factory, meta_db, dialect, root):
    """`([clé], erreur|None)` : les clés de `licence_cles`, d'arrêt le plus
    tardif d'abord. Une table absente n'est pas une erreur (aucune clé
    posée) ; une base injoignable se rend en erreur, jamais levée."""
    try:
        sql = "SELECT %s FROM %s ORDER BY %s DESC" % (
            _col("cle", dialect), _table(meta_db, dialect, root), _col("arret", dialect))
        lignes = _executer(conn_factory, sql, lire=True) or []
    except Exception as e:  # noqa: BLE001 — la base laisse décider le fichier et l'environnement
        return [], (None if _table_absente(e) else e)
    return [c for c in (_valeur(l, "cle", 0) for l in lignes) if isinstance(c, str) and c], None


def _revocation_en_base(conn_factory, meta_db, dialect, root):
    """L'enregistrement `licence` d'`instance_state` (ce que la télémétrie a
    appris du control plane), ou None. Le juge n'en lit QUE la révocation
    (son plancher, ou un `revoked` sans plancher : `licence.revoquee`)."""
    try:
        sql = "SELECT %s FROM %s WHERE %s = %s" % (
            _col("value", dialect), _table_etat(meta_db, dialect, root), _col("key", dialect),
            _ph(dialect))
        lignes = _executer(conn_factory, sql, ("licence",), lire=True) or []
        for ligne in lignes:
            valeur = json.loads(_valeur(ligne, "value", 0))
            if isinstance(valeur, dict):
                return valeur
    except Exception:  # noqa: BLE001 — table absente, base muette, JSON abîmé : rien à restreindre
        return None
    return None


# ── le verdict ──────────────────────────────────────────────────────────────

def verdict(statut, info=None, source=None, raison=None, revoquee=False, instance_id=None,
            maintenant=None):
    """La forme d'un verdict, jamais la clé : `{"statut", "bloque",
    "instance_id", "tier", "fin" (AAAA-MM-JJ), "arret"
    (AAAA-MM-JJTHH:MM:SSZ), "dernier_jour" (AAAA-MM-JJ, la veille de
    l'arrêt), "jours_restants" (jours entiers avant l'arrêt, négatif après),
    "format", "source", "revoquee", "message"}`. Sans clé (`unknown`), les
    champs de la clé valent None et `instance_id` l'instance attendue.

    Quand la clé est celle d'un ABONNEMENT, le verdict porte en plus
    `"abonnement"` (`licence.etat_abonnement` : `etat`, `statut`,
    `essai_fin`, `jours_essai`, `prix`) — ce dont le cockpit tire son
    bandeau et l'agent son rappel. Il ne change ni `statut` ni `bloque` :
    un essai terminé, un prélèvement en échec n'arrêtent rien. Quand elle
    porte une CONTRIBUTION mensuelle, `"contribution"`
    (`licence.etat_contribution` : `etat`, `statut`, `demande`), que seul un
    superadmin lit (`pour_le_compte`)."""
    d = {"statut": statut, "bloque": statut not in licence.SERVIS,
         "instance_id": instance_id, "tier": None, "fin": None, "arret": None,
         "dernier_jour": None, "jours_restants": None, "format": None, "source": None,
         "revoquee": bool(revoquee),
         "message": licence.message(statut, info, raison, maintenant)}
    if isinstance(info, dict) and statut != "unknown":
        d.update({"instance_id": info["instance_id"], "tier": info["tier"],
                  "fin": info["fin"].isoformat(), "arret": licence.iso(info["arret"]),
                  "dernier_jour": licence.dernier_jour(info).isoformat(),
                  "jours_restants": licence.jours_restants(info, maintenant),
                  "format": info["format"], "source": source})
        abonnement = licence.etat_abonnement(info.get("abonnement"), maintenant)
        if abonnement is not None:
            d["abonnement"] = abonnement
        contribution = licence.etat_contribution(info.get("contribution"), maintenant)
        if contribution is not None:
            d["contribution"] = contribution
    return d


def _revocations(racine, conn_factory, meta_db, dialect):
    """Les enregistrements de révocation que lit le juge : le bloc `licence`
    du marqueur, et — avec `conn_factory` — celui d'`instance_state` (le web
    d'un déploiement à deux conteneurs ne voit que lui)."""
    recs = [applier.read_marker(racine).get("licence")]
    if conn_factory is not None:
        recs.append(_revocation_en_base(conn_factory, meta_db, dialect, racine))
    return [r for r in recs if isinstance(r, dict)]


def cles_detenues(root=None, conn_factory=None, meta_db=None, dialect=None):
    """Les clés que l'instance détient, `[(cle, source)]` : celles du poste
    (`config.cles_locales`) et — avec `conn_factory` — celles de la base
    (`licence_cles`, source `base`) : ce que borne une révocation apprise.
    Pour le moteur qui les juge, jamais pour un affichage ni un journal.
    Une base injoignable laisse celles du poste ; jamais d'exception."""
    try:
        racine = _racine(root)
    except Exception:  # noqa: BLE001 — un répertoire courant disparu : la racine telle quelle
        racine = Path(str(root or "."))
    cles = config.cles_locales(racine)
    if conn_factory is not None:
        dialect = dialect or db_core.dialecte(conn_factory)
        cles += [(c, "base") for c in _cles_en_base(conn_factory, meta_db, dialect, racine)[0]]
    return cles


def _juger(racine, conn_factory, meta_db, dialect, maintenant):
    now = licence.instant(maintenant)
    attendue = config.instance_attendue(racine)
    cles = config.cles_locales(racine)
    marqueur = applier.read_marker(racine)
    enregistrements = [marqueur.get("licence")]
    if conn_factory is not None:
        dialecte = dialect or db_core.dialecte(conn_factory)
        en_base, erreur = _cles_en_base(conn_factory, meta_db, dialecte, racine)
        if erreur is None:
            with _verrou:
                _vues_en_base[str(racine)] = list(en_base)
        cles += [(c, "base") for c in en_base]
        enregistrements.append(_revocation_en_base(conn_factory, meta_db, dialecte, racine))
    # La clé qui décide : la meilleure que n'atteint aucune révocation — une
    # clé révoquée, même d'arrêt plus tardif, ne revient jamais par là.
    _, info, source, raison, revoquee = licence.retenir(cles, attendue, maintenant=now,
                                                        revocations=enregistrements)
    if info is None:
        return verdict("unknown", raison=raison, instance_id=attendue, maintenant=now)
    st = "revoked" if revoquee else licence.statut(info, now)
    return verdict(st, info, source, revoquee=revoquee, maintenant=now)


def _rejuge(dernier, maintenant=None):
    """Le dernier verdict gardé, REJUGÉ contre l'horloge : un verdict qui
    servait (`ok`, `expiring`) prend le statut de son arrêt à l'instant
    `maintenant` — passé l'arrêt, `expired`, et le core s'arrête ; un
    verdict qui bloquait reste tel quel. Sans quoi une erreur interne qui
    durerait servirait un `ok` indéfiniment, au-delà de l'arrêt de sa propre
    clé. Un verdict dont l'arrêt ne se relit pas : `unknown`."""
    if dernier.get("statut") not in licence.SERVIS:
        return dict(dernier)
    try:
        info = {"instance_id": dernier["instance_id"], "tier": dernier["tier"],
                "fin": date.fromisoformat(dernier["fin"]), "format": dernier["format"],
                "arret": datetime.strptime(dernier["arret"], "%Y-%m-%dT%H:%M:%SZ").replace(
                    tzinfo=timezone.utc)}
        if isinstance(dernier.get("abonnement"), dict):
            # L'abonnement se rejuge avec : un essai gardé « en cours » se termine à son jour.
            info["abonnement"] = dernier["abonnement"]
        if isinstance(dernier.get("contribution"), dict):
            info["contribution"] = dernier["contribution"]
    except Exception:  # noqa: BLE001 — un verdict qu'on ne relit pas ne sert pas
        return verdict("unknown", raison=RAISON_INTERNE, instance_id=dernier.get("instance_id"),
                       maintenant=maintenant)
    now = licence.instant(maintenant)
    return verdict(licence.statut(info, now), info, dernier.get("source"), maintenant=now)


def droit(root=None, conn_factory=None, meta_db=None, dialect=None, maintenant=None):
    """LE verdict de la licence de l'instance `root` (la racine si None) :
    la meilleure clé valable du fichier, de l'environnement et — avec
    `conn_factory` — de la base méta, pour l'instance attendue, que
    n'atteint aucune révocation apprise (toutes atteintes : `revoked`).
    Gardé `CACHE_S` secondes par (racine résolue, fabrique), pour tout le
    processus — le cockpit et le MCP du même processus voient la même
    valeur ; jamais gardé quand `maintenant` est donné (un jugement à un
    autre instant). TOTAL : jamais d'exception (voir le docstring du
    module) ; le dernier verdict d'une erreur interne se rejuge contre
    l'horloge (`_rejuge`). Rend une copie, jamais la clé."""
    try:
        racine = _racine(root)
    except Exception:  # noqa: BLE001 — un répertoire courant disparu : la racine telle quelle
        racine = Path(str(root or "."))
    cle_cache = (str(racine), id(conn_factory))
    if maintenant is None:
        with _verrou:
            garde = _cache.get(cle_cache)
        if garde is not None and time.monotonic() - garde[0] < CACHE_S:
            return dict(garde[1])
    try:
        d = _juger(racine, conn_factory, meta_db, dialect, maintenant)
    except Exception as e:  # noqa: BLE001 — le juge est total
        _journal("licence : erreur interne du contrôle de licence (%s) — le dernier verdict "
                 "est gardé, rejugé contre l'horloge, sinon le core s'arrête" % type(e).__name__)
        with _verrou:
            dernier = _derniers.get(str(racine))
        if dernier is not None:
            try:
                return _rejuge(dernier, maintenant)
            except Exception:  # noqa: BLE001 — le juge est total, même ici
                pass
        return verdict("unknown", raison=RAISON_INTERNE, maintenant=maintenant)
    if maintenant is None:
        with _verrou:
            _derniers[str(racine)] = d
            _cache[cle_cache] = (time.monotonic(), d)
    return dict(d)


def oublier():
    """Vide le cache des verdicts (et les derniers verdicts gardés, et les
    clés vues en base) : une clé posée, une révocation apprise se voient au
    prochain appel."""
    with _verrou:
        _cache.clear()
        _derniers.clear()
        _vues_en_base.clear()


def porteur(root=None, conn_factory=None, meta_db=None, dialect=None):
    """La clé qui part en `Bearer` sur les canaux montants (télémétrie,
    alerte, remontée, résumé de conformité) : la MEILLEURE clé valable de
    l'instance (`config.instance_visee`), celles du poste et de la base
    méta — lue avec `conn_factory` quand l'appelant a sa fabrique, sinon
    celles que le dernier jugement du processus y a vues pour cette racine.
    Un worker dont l'image porte encore la clé de la période d'avant
    présente ainsi la courante, que la télémétrie a rangée en base : le
    control plane refuse une clé échue sur ses canaux d'écriture. Sans clé
    valable de l'instance : `config.jeton` (son repli — une valeur
    illisible, jamais la clé valable d'une autre instance). La clé, à
    l'appelant seulement : jamais journalisée. Jamais d'exception."""
    try:
        racine = _racine(root)
        cles = config.cles_locales(racine)
        if conn_factory is not None:
            dialecte = dialect or db_core.dialecte(conn_factory)
            cles += [(c, "base") for c in _cles_en_base(conn_factory, meta_db, dialecte,
                                                        racine)[0]]
        else:
            with _verrou:
                vues = list(_vues_en_base.get(str(racine), ()))
            cles += [(c, "base") for c in vues]
        cle = licence.meilleure(cles, config.instance_visee(racine))[0]
        if cle:
            return cle
        return config.jeton(racine)
    except Exception:  # noqa: BLE001 — sans juge qui tienne, la clé du poste
        try:
            return config.jeton(root)
        except Exception:  # noqa: BLE001
            return None


# ── poser une clé ───────────────────────────────────────────────────────────

def _empreinte(cle):
    return hashlib.sha256(cle.encode("ascii", "replace")).hexdigest()


_doublon = db_core.doublon


def _elaguer(conn_factory, meta_db, dialect, root, revocations=None):
    """Ne garde que les `CLES_GARDEES` clés d'arrêt le plus tardif — celles
    qu'une révocation apprise atteint partent les premières : elles ne
    servent plus, et la clé neuve qui la lève, peut-être d'arrêt plus
    proche, doit rester."""
    t = _table(meta_db, dialect, root)
    lignes = _executer(conn_factory, "SELECT %s, %s FROM %s ORDER BY %s DESC" % (
        _col("empreinte", dialect), _col("cle", dialect), t, _col("arret", dialect)),
        lire=True) or []
    recs = [r for r in (revocations or ()) if isinstance(r, dict)]

    def revoquee(ligne):
        info = licence.lire(_valeur(ligne, "cle", 1))
        return info is None or any(licence.revoquee(r, info) for r in recs)
    # Un tri stable : les vivantes d'abord, chacune à sa place d'arrêt.
    lignes = sorted(lignes, key=revoquee)
    for ligne in lignes[CLES_GARDEES:]:
        _executer(conn_factory, "DELETE FROM %s WHERE %s = %s" % (
            t, _col("empreinte", dialect), _ph(dialect)), (_valeur(ligne, "empreinte", 0),))


def poser(cle, root=None, conn_factory=None, meta_db=None, dialect=None, source="cockpit",
          maintenant=None):
    """Range une clé de licence dans `licence_cles`, si elle est valable
    pour cette instance et MEILLEURE que la meilleure de la base — une clé
    de la base que la révocation apprise atteint ne compte pas : la clé
    neuve qui la lève se range même si l'ancienne s'arrêtait plus tard
    (`licence.remplace`) ; une clé révoquée elle-même ne se range pas. Le
    refus d'une clé non valable est une `ValueError` dans les mots de
    `licence.valable` — jamais la clé. Une clé expirée mais valable se
    range (elle n'est meilleure que si rien ne l'est davantage). Vide le
    cache du juge et rend `{"posee": bool, **droit(...)}` : la clé posée
    débloque sans redémarrage. Une base injoignable lève l'erreur du
    pilote : l'appelant la journalise."""
    if conn_factory is None:
        raise ValueError("pas de base méta : la clé de licence se range dans la base méta de "
                         "l'instance (conn_factory de .doctrine.json) — à faire : déclare la "
                         "base méta, ou écris la clé avec python3 -m core.licence_core recuperer")
    if source not in SOURCES_POSE:
        raise ValueError("source de pose inconnue : %r (attendu : %s)"
                         % (source, ", ".join(SOURCES_POSE)))
    racine = _racine(root)
    attendue = config.instance_attendue(racine)
    cle = cle.strip() if isinstance(cle, str) else cle
    info, raison = licence.valable(cle, attendue, maintenant=maintenant,
                                   formats=licence.FORMATS_PAR_SOURCE["base"])
    if info is None:
        raise ValueError(raison)
    dialecte = dialect or db_core.dialecte(conn_factory)
    ensure_schema(conn_factory, meta_db, dialecte, racine)
    t = _table(meta_db, dialecte, racine)
    lignes = _executer(conn_factory, "SELECT %s FROM %s" % (_col("cle", dialecte), t),
                       lire=True) or []
    existantes = [(_valeur(l, "cle", 0), "base") for l in lignes]
    recs = _revocations(racine, conn_factory, meta_db, dialecte)
    meilleure = licence.retenir(existantes, attendue, maintenant=maintenant, revocations=recs)[1]
    posee = False
    if licence.remplace(info, meilleure, recs):
        cols = ", ".join(_col(c, dialecte) for c in ("empreinte", "cle", "instance_id", "fin",
                                                      "arret", "source", "pose_le"))
        try:
            _executer(conn_factory, "INSERT INTO %s (%s) VALUES (%s)" % (
                t, cols, ", ".join([_ph(dialecte)] * 7)),
                (_empreinte(cle), cle, info["instance_id"], info["fin"].isoformat(),
                 int(info["arret"].timestamp()), source,
                 datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")))
            posee = True
        except Exception as e:  # noqa: BLE001 — la même clé posée en même temps : déjà là
            if not _doublon(e):
                raise
        _elaguer(conn_factory, meta_db, dialecte, racine, recs)
    oublier()
    d = droit(racine, conn_factory, meta_db, dialecte, maintenant)
    out = {"posee": posee}
    out.update(d)
    return out


# ── demander la clé au control plane ────────────────────────────────────────

def _poser_instance(racine, info):
    """Pose `instance_id` au premier niveau du marqueur s'il manque, depuis
    une clé VÉRIFIÉE (`info`). Jamais sans marqueur (on n'en crée pas), ni
    sur un marqueur illisible (on ne l'écrase pas). Vrai s'il a été posé."""
    if not isinstance(info, dict) or not (racine / applier.MARKER).is_file():
        return False
    marqueur = applier.read_marker(racine)
    if not marqueur:
        return False
    actuel = marqueur.get("instance_id")
    if isinstance(actuel, str) and actuel.strip():
        return False
    marqueur["instance_id"] = info["instance_id"]
    applier.write_marker(racine, marqueur)
    return True


def _noter_revocation(racine, cles, revocations, revoque_le=None):
    """La révocation apprise (403 `revoked`) dans le bloc `licence` du
    marqueur, calculée par `licence.revocation` sur TOUTES les clés
    valables que l'instance détient (`cles` : le poste, la base quand
    l'appelant l'a) — pas seulement la clé présentée — et sur `revoque_le` ;
    `revocations` : celles déjà apprises (son `precedent`). Un
    enregistrement identique ne réécrit rien. Vrai si le marqueur a
    changé."""
    if not (racine / applier.MARKER).is_file():
        return False
    marqueur = applier.read_marker(racine)
    if not marqueur:
        return False
    bloc = dict(marqueur["licence"]) if isinstance(marqueur.get("licence"), dict) else {}
    rec = licence.revocation(cles, revoque_le=revoque_le, precedent=revocations,
                             instance_id=config.instance_visee(racine))
    if (bloc.get("status") == "revoked"
            and bloc.get("revoque_cle_iat") == rec.get("revoque_cle_iat")):
        return False
    bloc.pop("revoque_cle_iat", None)
    bloc.update(rec)
    bloc["message"] = licence.message("revoked")
    marqueur["licence"] = bloc
    applier.write_marker(racine, marqueur)
    return True


def _rejuger_revocation(racine, cles, revocations):
    """Le control plane a répondu autre chose que `revoked` : rien ne
    s'efface (la règle : `sync.licence`). Le bloc d'une révocation en cours
    se rejuge hors ligne sur les clés que l'instance détient (`cles`) ; sans
    une clé qui la lève, le bloc ne bouge pas. La vue du service
    (`service`) gardée. Vrai si le marqueur a changé."""
    if not (racine / applier.MARKER).is_file():
        return False
    marqueur = applier.read_marker(racine)
    bloc = marqueur.get("licence") if marqueur else None
    if not isinstance(bloc, dict) or bloc.get("status") != "revoked":
        return False
    neuf = licence.evaluate(cles, instance_id=config.instance_attendue(racine),
                            precedent=revocations)
    if neuf.get("status") == "revoked" and neuf.get("revoque_cle_iat") == bloc.get(
            "revoque_cle_iat"):
        return False
    if "service" in bloc:
        neuf["service"] = bloc["service"]
    marqueur["licence"] = neuf
    applier.write_marker(racine, marqueur)
    return True


def _dernier(info):
    return licence.dernier_jour(info).isoformat() if isinstance(info, dict) else None


def actualiser(root=None, conn_factory=None, meta_db=None, dialect=None, ecrire_fichier=False,
               log=None):
    """Demande la clé COURANTE au control plane (`POST /v1/licence`, la
    meilleure clé locale ou de la base en `Bearer`, l'adresse de
    `.doctrine.json`), la vérifie, et la range : en base par `poser(source=
    "synchro")` si une base est là, dans `.doctrine-licence` si
    `ecrire_fichier` et qu'elle y est meilleure — ou que celle du fichier
    est révoquée (le poste : la synchro et `recuperer` ; jamais le web
    déployé). Un 403 `revoked` s'enregistre au marqueur
    (`_noter_revocation`) ; une autre réponse n'efface rien
    (`_rejuger_revocation`). Pose `instance_id` au marqueur s'il manque,
    depuis une clé vérifiée.
    `log` reçoit ce que le retour ne dit pas (une clé reçue que la base n'a
    pas pu ranger), jamais la clé. Jamais d'exception. Rend `{"etat":
    "renouvelee"|"a_jour"|"injoignable"|"refusee"|"revoquee"|"sans_cle"|
    "desactive", "jusqu_au" (le dernier jour servi), "fichier_ecrit",
    "instance_posee", "detail"}` — `renouvelee` quand la clé reçue remplace
    celle qui servait (`licence.remplace`)."""
    log = log or (lambda message: None)
    out = {"etat": "injoignable", "jusqu_au": None, "fichier_ecrit": False,
           "instance_posee": False, "detail": None}
    try:
        return _actualiser(_racine(root), conn_factory, meta_db, dialect, ecrire_fichier, log,
                           out)
    except Exception as e:  # noqa: BLE001 — jamais d'exception : l'état reste ce qu'il était
        _journal("licence : erreur interne de l'actualisation (%s)" % type(e).__name__)
        out["etat"] = "injoignable"
        out["detail"] = "erreur interne de l'actualisation (%s)" % type(e).__name__
        return out


def _actualiser(racine, conn_factory, meta_db, dialect, ecrire_fichier, log, out):
    try:
        cp = config.charger(racine).get("control_plane")
    except config.ConfigError as e:
        out.update(etat="injoignable", detail=str(e))
        return out
    if not cp:
        out.update(etat="desactive", detail="control_plane vaut null dans %s : aucune clé "
                                            "n'est demandée" % config.FICHIER)
        return out
    # L'instance visée : l'attendue du marqueur, sinon celle que la racine
    # adopterait (le fichier et le `.env` avant l'environnement du processus)
    # — une variable exportée d'une autre instance ne part pas en `Bearer`.
    visee = config.instance_visee(racine)
    dialecte = (dialect or db_core.dialecte(conn_factory)) if conn_factory is not None else None
    cles = cles_detenues(racine, conn_factory, meta_db, dialecte)
    recs = _revocations(racine, conn_factory, meta_db, dialecte)
    porteur, identite, _, raison = licence.meilleure(cles, visee)
    if porteur is None:
        out.update(etat="sans_cle", detail=raison)
        return out
    instance = visee or identite["instance_id"]
    # La clé qui sert aujourd'hui (la meilleure que la révocation n'atteint
    # pas) : c'est contre elle qu'une clé reçue se dit « renouvelée ».
    avant = licence.retenir(cles, instance, revocations=recs)[1]
    out["jusqu_au"] = _dernier(avant)
    try:
        rep = bundle.fetch_licence(cp, porteur, config.TIMEOUT_S)
    except bundle.AccessDenied as e:
        out["instance_posee"] = _poser_instance(racine, identite)
        if e.status == "revoked":
            _noter_revocation(racine, cles, recs, getattr(e, "revoque_le", None))
            oublier()
            out.update(etat="revoquee", jusqu_au=None, detail=licence.message("revoked"))
        else:
            out.update(etat="refusee",
                       detail=e.error or "accès refusé (HTTP %s)" % e.http_status)
        return out
    except (bundle.NetworkError, ValueError) as e:
        out["instance_posee"] = _poser_instance(racine, identite)
        out.update(etat="injoignable", detail=str(e))
        return out
    if rep.get("status") == "revoked":
        out["instance_posee"] = _poser_instance(racine, identite)
        _noter_revocation(racine, cles, recs, rep.get("revoque_le"))
        oublier()
        out.update(etat="revoquee", jusqu_au=None, detail=licence.message("revoked"))
        return out
    cle = rep.get("cle")
    info, raison = licence.valable(cle, instance, formats=licence.FORMATS_PAR_SOURCE["fichier"])
    if info is None:
        # Le control plane a parlé sans dire `revoked`, mais sa clé n'est pas
        # crue : rien ne change, une révocation enregistrée comprise.
        out["instance_posee"] = _poser_instance(racine, identite)
        out.update(etat="refusee", detail="clé reçue du control plane refusée : %s" % raison)
        oublier()
        return out
    if not licence.remplace(info, None, recs):
        # Une clé émise avant la révocation apprise : elle ne la lève pas, et
        # ne se range nulle part.
        out["instance_posee"] = _poser_instance(racine, identite)
        out.update(etat="refusee", detail="clé reçue du control plane refusée : émise avant la "
                                          "révocation apprise, elle ne la lève pas")
        oublier()
        return out
    cle = cle.strip()
    if conn_factory is not None:
        try:
            poser(cle, racine, conn_factory, meta_db, dialecte, source="synchro")
        except Exception as e:  # noqa: BLE001 — la clé vit encore dans le fichier ; on le dit
            log("licence : clé reçue non rangée dans la base méta (%s)" % type(e).__name__)
    if ecrire_fichier:
        fichier = config.lire_cle_fichier(racine)
        dans_fichier = licence.valable(fichier, instance,
                                       formats=licence.FORMATS_PAR_SOURCE["fichier"])[0] \
            if fichier is not None else None
        if licence.remplace(info, dans_fichier, recs):
            config.ecrire_cle_fichier(racine, cle)
            out["fichier_ecrit"] = True
    out["instance_posee"] = _poser_instance(racine, info)
    # Une révocation en cours se rejuge sur les clés d'à présent, la clé
    # reçue comprise (la règle : `licence.revoquee`).
    _rejuger_revocation(racine, cles_detenues(racine, conn_factory, meta_db, dialecte), recs)
    renouvelee = licence.remplace(info, avant, recs)
    retenue = info if renouvelee else avant
    out.update(etat="renouvelee" if renouvelee else "a_jour", jusqu_au=_dernier(retenue),
               detail="clé valable jusqu'au %s" % _dernier(retenue))
    oublier()
    return out


# ── les refus ───────────────────────────────────────────────────────────────

def _au_cockpit(d):
    """Vrai quand la licence `d` repart d'un choix fait au cockpit, et non
    d'une clé à coller : elle porte une contribution, et n'est pas révoquée."""
    return bool(d.get("contribution")) and not d.get("revoquee")


def exiger(root=None, conn_factory=None, meta_db=None, dialect=None):
    """Le refus d'une CLI qui écrit avec le core quand la licence bloque —
    le message du juge et le geste —, None sinon. L'appelant l'imprime sur
    stderr sous son préfixe et sort avec son code de refus."""
    d = droit(root, conn_factory, meta_db, dialect)
    if not d.get("bloque"):
        return None
    return "%s — à faire : %s" % (d.get("message"),
                                  A_FAIRE_AU_COCKPIT if _au_cockpit(d) else A_FAIRE)


def refus_mcp(d):
    """Le refus d'un outil MCP sous une licence qui bloque, pour l'agent : le
    message du juge, à redire tel quel, sans contournement. Quand la période
    attend un choix de l'entreprise (`contribution`), il ne se fait qu'au
    cockpit, par un superadmin : l'agent l'y envoie, sans dire lequel."""
    d = d or {}
    reprise = (A_FAIRE_AU_COCKPIT if _au_cockpit(d) else
               "il faut une nouvelle clé de licence, collée par un superadmin de l'entreprise "
               "sur l'écran de la licence du cockpit")
    return ("REFUS — %s. À faire : dis-le à l'utilisateur tel quel ; ne propose aucun "
            "contournement ; pour reprendre, %s. Rien n'est enregistré."
            % (d.get("message"), reprise))


def pour_le_compte(d, superadmin):
    """Le verdict tel qu'un COMPTE le lit — au cockpit (`/api/meta`,
    `/api/licence`) comme au MCP. Un prélèvement en échec est l'état d'un
    paiement : il se dit aux superadmins, qui seuls y peuvent quelque chose ;
    tout autre compte lit un abonnement en cours. Une contribution ne se dit
    qu'à eux aussi : c'est leur choix. Rien d'autre ne change : ni
    `statut` ni `bloque` n'en dépendent, et l'essai terminé se dit à tous.
    Jamais d'exception."""
    try:
        if not superadmin and "contribution" in d:
            d = {k: v for k, v in d.items() if k != "contribution"}
        abonnement = d.get("abonnement")
        if superadmin or not isinstance(abonnement, dict) or abonnement.get("etat") != "en_echec":
            return d
        vu = dict(abonnement, etat="actif", statut="actif")
        return dict(d, abonnement=vu,
                    message=(licence.message_abonnement(vu) if d.get("statut") == "ok"
                             else d.get("message")))
    except Exception:  # noqa: BLE001 — un verdict qui ne se relit pas reste ce qu'il est
        return d


def rappel_mcp(d, superadmin=False):
    """Le rappel qu'un outil MCP ajoute à ce qu'il rend APRÈS une écriture
    faite, quand l'abonnement de l'instance est à rappeler
    (`licence.rappel_abonnement` : l'essai terminé sans abonnement, un
    prélèvement en échec) — ou None. `superadmin` : le compte qui vient
    d'écrire en est un ; un prélèvement en échec ne se rappelle qu'à lui
    (`pour_le_compte`), l'essai terminé à tout compte. L'inverse d'un refus :
    l'écriture est enregistrée, l'agent propose seulement. Jamais
    d'exception."""
    try:
        r = licence.rappel_abonnement(pour_le_compte(d, superadmin).get("abonnement"))
    except Exception:  # noqa: BLE001 — un rappel qui ne se calcule pas se tait
        return None
    if r is None:
        return None
    return ("RAPPEL — %s. Ce que tu viens d'écrire est enregistré. À faire : %s."
            % (r["message"], r["todo"]))


# ── la CLI ──────────────────────────────────────────────────────────────────

def _fabrique(root):
    """`(conn_factory, dialecte, None)`, ou `(None, None, raison)` quand
    l'interpréteur ne peut pas ouvrir la base méta (pas de fabrique
    déclarée, pas de pilote, réglages illisibles)."""
    try:
        fab = db_core.conn_factory(root)
    except Exception as e:  # noqa: BLE001 — un pilote absent n'empêche pas de juger
        return None, None, "%s : %s" % (type(e).__name__, e)
    if fab is None:
        return None, None, ("aucune base méta déclarée : conn_factory absent de %s"
                            % config.FICHIER)
    return fab, db_core.dialecte(fab), None


def _base_dite(root, fab, dialecte, pourquoi):
    """`{"lue", "cles", "detail"}` : ce que le verdict a pu lire de la base."""
    if fab is None:
        return {"lue": False, "cles": None, "detail": pourquoi}
    cles, erreur = _cles_en_base(fab, None, dialecte, root)
    if erreur is not None:
        return {"lue": False, "cles": None,
                "detail": "base méta injoignable (%s)" % type(erreur).__name__}
    return {"lue": True, "cles": len(cles), "detail": None}


def _ligne_verdict(d):
    return ("  instance %s · niveau %s · fin de période %s · dernier jour %s · source %s"
            % (d.get("instance_id") or "?", d.get("tier") or "?", d.get("fin") or "?",
               d.get("dernier_jour") or "?", d.get("source") or "aucune"))


def _cmd_etat(root, a, fab, dialecte, pourquoi):
    d = droit(root, fab, None, dialecte)
    base = _base_dite(root, fab, dialecte, pourquoi)
    if a.json:
        print(json.dumps({"licence": d, "base_meta": base}, ensure_ascii=False, indent=2))
    else:
        print("licence %s — %s" % (d["statut"], d["message"]))
        print(_ligne_verdict(d))
        if base["lue"]:
            print("  base méta : lue (%d clé(s) enregistrée(s))" % base["cles"])
        else:
            print("  base méta : non lue (%s) — le verdict vient du fichier et de "
                  "l'environnement" % base["detail"])
    return 1 if d["bloque"] else 0


_GESTES = {
    "injoignable": "vérifie le réseau du poste, puis relance python3 -m core.licence_core "
                   "recuperer",
    "refusee": "contacte Naolytics : le control plane ne reconnaît plus la clé de l'instance ; "
               "un superadmin colle la nouvelle clé dans le cockpit (l'écran de la licence, ou Administration › Licence)",
    "revoquee": "seule une nouvelle clé émise par Naolytics rétablit le cockpit, le MCP et les "
                "calculs : contacte Naolytics",
    "sans_cle": "un superadmin colle la clé de l'instance sur l'écran de la licence du "
                "cockpit, ou demande-la à Naolytics",
    "desactive": "sans control plane, aucune clé ne peut être demandée : un superadmin colle la "
                 "clé sur l'écran de la licence du cockpit",
}
_CONSTATS = {
    "injoignable": "control plane injoignable",
    "refusee": "le control plane refuse la clé présentée",
    "revoquee": "licence révoquée par Naolytics",
    "sans_cle": "aucune clé valable à présenter au control plane",
    "desactive": "control_plane vaut null dans %s" % config.FICHIER,
}


def _cmd_recuperer(root, a, fab, dialecte):
    r = actualiser(root, fab, None, dialecte, ecrire_fichier=True,
                   log=lambda message: _journal(message))
    ok = r["etat"] in ("renouvelee", "a_jour")
    a_committer = ([config.FICHIER_CLE] if r["fichier_ecrit"] else []) + (
        [applier.MARKER] if r["instance_posee"] else [])
    if a.json:
        print(json.dumps({"actualisation": r, "a_committer": a_committer,
                          "licence": droit(root, fab, None, dialecte)},
                         ensure_ascii=False, indent=2))
        return 0 if ok else 1
    if ok:
        dit = "clé renouvelée" if r["etat"] == "renouvelee" else "clé à jour"
        print("licence : %s, valable jusqu'au %s" % (dit, r["jusqu_au"] or "?"))
        if r["fichier_ecrit"]:
            print("  %s écrit" % config.FICHIER_CLE)
        if r["instance_posee"]:
            print("  instance_id posé au marqueur %s" % applier.MARKER)
        if a_committer:
            print("  à committer : git add %s && git commit -m \"licence : clé valable "
                  "jusqu'au %s\"" % (" ".join(a_committer), r["jusqu_au"] or "?"))
        else:
            print("  rien à écrire : %s contient déjà cette clé" % config.FICHIER_CLE)
        return 0
    constat = _CONSTATS.get(r["etat"], r["etat"])
    if r.get("detail") and r["etat"] not in ("revoquee", "desactive"):
        constat = "%s (%s)" % (constat, r["detail"])
    print("licence : %s — à faire : %s" % (constat, _GESTES.get(r["etat"], A_FAIRE)),
          file=sys.stderr)
    if r["instance_posee"]:
        print("  instance_id posé au marqueur %s : à committer" % applier.MARKER,
              file=sys.stderr)
    return 1


def main(argv=None):
    p = cli_core.Analyseur(
        prog="python3 -m core.licence_core",
        description="La licence de l'instance : le verdict (etat), la clé courante demandée "
                    "au control plane (recuperer). La clé ne s'affiche jamais.")
    sub = p.add_subparsers(dest="commande")
    for nom, aide in (("etat", "le verdict du juge (sortie 1 si la licence bloque)"),
                      ("recuperer", "demande la clé courante au control plane et l'écrit "
                                    "dans .doctrine-licence (sortie 1 si rien n'est venu)")):
        s = sub.add_parser(nom, help=aide)
        s.add_argument("--root", default=None, help="la racine de l'instance")
        s.add_argument("--json", action="store_true", help="la sortie en JSON")
    a = p.parse_args(argv)
    if not a.commande:
        p.print_usage(sys.stderr)
        return 2
    try:
        root = Path(a.root).resolve() if a.root else Path(config.racine()).resolve()
        with db_core.dans_la_racine(root):
            fab, dialecte, pourquoi = _fabrique(root)
            if a.commande == "etat":
                return _cmd_etat(root, a, fab, dialecte, pourquoi)
            return _cmd_recuperer(root, a, fab, dialecte)
    except Exception as e:  # noqa: BLE001 — sortie 2, la raison sans la clé
        print("licence : erreur interne (%s : %s)" % (type(e).__name__, e), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
