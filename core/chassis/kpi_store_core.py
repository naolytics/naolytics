"""Ce que le socle GARDE d'un KPI — le châssis (MANAGED par doctrine-core).

Trois tables de métadonnées, et une règle par table.

`kpi_history` — l'historique des valeurs servies. Il n'enregistre PAS chaque
calcul : il enregistre les CHANGEMENTS. Une valeur identique à la précédente
ne crée pas de ligne. Une courbe plate coûte donc une ligne, et la question
« qu'est-ce qui a bougé, et quand » se lit sans agrégat. Chaque ligne porte
l'empreinte du code de calcul : c'est ce qui distingue « le monde a bougé »
de « la définition a bougé » — deux faits que la même variation de chiffre
racontait jusqu'ici de la même façon. Un KPI en SQL (`kpi_sql_core`) porte
la sienne — celle de sa requête et de sa forme : son code de calcul est
celui du châssis, le même pour tous. Sa clé (`sql_<cle>`) peut changer de
définition : son historique ne se sert qu'avec l'empreinte de la courante,
et ses notes que depuis qu'elle est en vigueur (le juge du socle, `juger`).

`kpi_note` — les annotations datées. Attachées à un KPI ET à une période :
la réponse à « pourquoi août est bas » s'écrit une fois et reparaît chaque
fois que le chiffre est regardé. Une note signe une personne : elle se
modifie par son auteur SEUL, et se supprime par son
auteur ou par un superadmin qui modère — il la retire, il ne la réécrit
jamais sous la signature d'un autre. Toujours en SUPPRESSION DOUCE : une
note effacée reste lisible en base, parce qu'une annotation qui disparaît
sans trace transforme un désaccord en oubli ; et elle ne se réécrit plus.

`kpi_view` — le journal de consultation, AGRÉGÉ. Un compteur par (carte,
jour, porte), et rien d'autre : ni identité, ni horodatage fin. Il répond à
« quelles cartes personne n'ouvre » sans créer de donnée nominative sur des
salariés : c'est un choix.

PORTABILITÉ. Le châssis vise MySQL et MariaDB, y compris anciens. Le DDL
s'écrit donc au plus petit dénominateur : pas de JSON (alias de LONGTEXT sur
MariaDB, donc trompeur), pas de CHECK (ignoré par les anciennes versions),
pas de valeur par défaut sur un TEXT, DATETIME et
non TIMESTAMP, COLLATE explicite — Aurora l'exige, et sans lui une jointure
sur clé de KPI lève une erreur de collation.

STDLIB + le connecteur fourni par l'instance. Aucune règle métier.
"""
import hashlib
import inspect
import json

from core.db_core import creer_table, executer as _exec, meta_table

# La longueur d'une clé de KPI. 64 suffit largement et tient dans un index
# avec la date sans dépasser la limite.
CLE = 64
COLLATION = "utf8mb4_unicode_ci"
# L'unité d'une valeur (`unit` de la charge) : une table NEUVE la tient sur
# `UNITE_MAX` caractères ; une table créée plus étroite, sur `UNITE_ANCIENNE`
# — le châssis n'altère aucune table existante. L'écriture coupe donc l'unité
# à la largeur de la table (`_largeur_unite`), avec « … » : une ligne
# d'historique ne se refuse pas au mode strict de MySQL (1406, « Data too
# long ») pour une unité bavarde, et l'historique entier ne se déclare pas
# indisponible pour elle.
UNITE_MAX = 96
UNITE_ANCIENNE = 48
_largeur_unite = UNITE_MAX


def _ddl():
    """Le DDL des trois tables, adresses composées (docs/method/methode.md, § 7)."""
    fin = "ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=%s" % COLLATION
    return [
        """CREATE TABLE IF NOT EXISTS %s (
          `id`          BIGINT       NOT NULL AUTO_INCREMENT,
          `kpi_key`     VARCHAR(%d)  NOT NULL,
          `vu_le`       DATETIME     NOT NULL,
          `definition`  CHAR(12)     NOT NULL
              COMMENT 'empreinte du code de calcul au moment du rendu',
          `valeur`      DECIMAL(24,6) NULL
              COMMENT 'la valeur scalaire quand le KPI en a une, sinon NULL',
          `unite`       VARCHAR(%d)  NULL,
          `resume`      VARCHAR(255) NULL
              COMMENT 'de quoi reconnaitre la reponse quand elle n est pas scalaire',
          PRIMARY KEY (`id`),
          KEY `par_kpi` (`kpi_key`, `vu_le`)
        ) %s""" % (meta_table("kpi_history"), CLE, UNITE_MAX, fin),

        """CREATE TABLE IF NOT EXISTS %s (
          `id`          BIGINT       NOT NULL AUTO_INCREMENT,
          `kpi_key`     VARCHAR(%d)  NOT NULL,
          `periode`     VARCHAR(64)  NULL
              COMMENT 'la periode que la note commente, telle qu affichee',
          `auteur`      VARCHAR(64)  NOT NULL COMMENT 'le badge, ou l email du compte',
          `ecrit_le`    DATETIME     NOT NULL,
          `modifie_le`  DATETIME     NULL,
          `supprime_le` DATETIME     NULL COMMENT 'suppression DOUCE',
          `texte`       TEXT         NOT NULL,
          PRIMARY KEY (`id`),
          KEY `par_kpi` (`kpi_key`, `supprime_le`)
        ) %s""" % (meta_table("kpi_note"), CLE, fin),

        """CREATE TABLE IF NOT EXISTS %s (
          `kpi_key`     VARCHAR(%d)  NOT NULL,
          `jour`        DATE         NOT NULL,
          `porte`       VARCHAR(16)  NOT NULL COMMENT 'web | agent | mcp',
          `n`           INT          NOT NULL DEFAULT 0,
          PRIMARY KEY (`kpi_key`, `jour`, `porte`)
        ) %s""" % (meta_table("kpi_view"), CLE, fin),
    ]


def assurer_schema(conn_factory):
    """Crée ce qui manque. Si le badge n'a pas le droit de créer, on le DIT
    au lieu de continuer en silence — c'est la règle du nommage
    (docs/method/methode.md, § 7)."""
    for stmt in _ddl():
        creer_table(conn_factory, stmt)
    return True


# ── L'empreinte de définition ───────────────────────────────────────────

def empreinte(fonction):
    """Douze caractères qui changent quand le CODE de calcul change.

    Automatique, pour ne pas dépendre d'un numéro que personne ne pensera à
    incrémenter. Le revers est assumé : un simple reformatage produit une
    nouvelle empreinte. C'est le bon sens de l'erreur — mieux vaut signaler
    un changement qui n'en était pas un que taire un changement de méthode.

    Le code source est indisponible sur un module compilé : on retombe alors
    sur le nom qualifié, stable mais aveugle. La fonction le dit en préfixant
    l'empreinte d'un `~`, pour qu'on ne prenne pas une empreinte faible pour
    une forte.
    """
    try:
        source = inspect.getsource(fonction)
        return hashlib.sha256(source.encode("utf-8")).hexdigest()[:12]
    except (OSError, TypeError):
        nom = "%s.%s" % (getattr(fonction, "__module__", "?"),
                         getattr(fonction, "__qualname__", "?"))
        return "~" + hashlib.sha256(nom.encode("utf-8")).hexdigest()[:11]


def _scalaire(data):
    """La valeur numérique d'une réponse de KPI, si elle en a une.

    On ne DEVINE pas : seule la forme scalaire déclarée (`{value: …}`) donne
    un nombre. Une table ou une série n'en a pas, et forcer une agrégation
    ici inventerait une mesure que personne n'a définie.
    """
    if not isinstance(data, dict):
        return None, None
    v = data.get("value")
    if isinstance(v, bool) or v is None:
        return None, data.get("unit")
    if isinstance(v, (int, float)):
        return float(v), data.get("unit")
    if isinstance(v, str):
        brut = v.replace(" ", "").replace(" ", "").replace(" ", "")
        brut = brut.replace(",", ".")
        try:
            return float(brut), data.get("unit")
        except ValueError:
            return None, data.get("unit")
    return None, data.get("unit")


def _resume(data):
    if not isinstance(data, dict):
        return None
    # Une carte périodique (`periode_core.periodique`) range l'erreur de sa
    # valeur canonique sous `erreur_periode` — pour qu'une variante qui
    # répond ne soit pas masquée par elle : l'historique la lit pareil.
    erreur = data.get("error") or data.get("erreur_periode")
    if erreur:
        return ("je ne sais pas : " + str(erreur))[:255]
    if "value" in data:
        return str(data.get("subtitle") or "")[:255] or None
    for cle in ("columns", "labels", "series", "rows"):
        if cle in data:
            try:
                return json.dumps({k: len(data[k]) for k in
                                   ("columns", "rows", "labels", "series")
                                   if isinstance(data.get(k), list)},
                                  ensure_ascii=False)[:255]
            except Exception:  # noqa: BLE001
                return None
    return None


def ecreter(texte, largeur):
    """`texte` coupé à `largeur` caractères, « … » final s'il dépassait ;
    None reste None, et tout autre type devient sa chaîne."""
    if texte is None:
        return None
    texte = str(texte)
    if len(texte) <= largeur:
        return texte
    return texte[:max(0, largeur - 1)] + "…"


def _trop_long(e):
    """Vrai si l'erreur est le refus d'une valeur trop longue pour sa
    colonne (MySQL 1406 en mode strict)."""
    args = getattr(e, "args", ()) or ()
    return (bool(args) and args[0] == 1406) or "data too long" in str(e).lower()


def noter_valeur(conn_factory, kpi_key, data, definition, vu_le):
    """Écrit une ligne d'historique — SEULEMENT si quelque chose a changé.

    Rien n'a changé = pas de ligne. C'est ce qui rend la table petite et la
    question « quand est-ce que ça a bougé » lisible sans agrégat.
    Retourne True si une ligne a été écrite.

    L'unité s'écrête à la largeur de la table (`_largeur_unite`) : une
    table créée plus étroite la refuse au-delà de `UNITE_ANCIENNE` caractères
    — le refus se lit une fois, l'écriture se rejoue écrêtée, et les
    suivantes le sont d'emblée.
    """
    global _largeur_unite
    valeur, unite = _scalaire(data)
    unite = ecreter(unite, _largeur_unite)
    resume = _resume(data)
    t = meta_table("kpi_history")
    dernier = _exec(conn_factory, "SELECT `definition`, `valeur`, `resume` FROM %s "
                    "WHERE `kpi_key`=%%s ORDER BY `vu_le` DESC LIMIT 1" % t, (kpi_key,),
                    fetch="one")
    if dernier:
        memeVal = (dernier.get("valeur") is None and valeur is None) or (
            dernier.get("valeur") is not None and valeur is not None
            and abs(float(dernier["valeur"]) - valeur) < 1e-9)
        if (dernier.get("definition") == definition and memeVal
                and (dernier.get("resume") or None) == (resume or None)):
            return False
    inserer = ("INSERT INTO %s (`kpi_key`,`vu_le`,`definition`,`valeur`,`unite`,"
               "`resume`) VALUES (%%s,%%s,%%s,%%s,%%s,%%s)" % t)
    try:
        _exec(conn_factory, inserer, (kpi_key, vu_le, definition, valeur, unite, resume))
    except Exception as e:  # noqa: BLE001 — seul le refus d'une unité trop longue se rejoue
        if not (_trop_long(e) and unite and len(unite) > UNITE_ANCIENNE):
            raise
        _largeur_unite = UNITE_ANCIENNE
        _exec(conn_factory, inserer, (kpi_key, vu_le, definition, valeur,
                                      ecreter(unite, UNITE_ANCIENNE), resume))
    return True


def historique(conn_factory, kpi_key, limite=60, definition=None):
    """Les changements d'un KPI, du plus récent au plus ancien — avec
    `definition` (une empreinte), ceux de CETTE définition seulement : une
    clé qui a changé de définition ne sert pas, sous la nouvelle, les
    valeurs de l'ancienne (un KPI en SQL : `kpi_sql_core.empreinte`)."""
    filtre, params = "", (kpi_key,)
    if definition:
        filtre, params = " AND `definition`=%s", (kpi_key, str(definition))
    return _exec(conn_factory, "SELECT `vu_le`,`definition`,`valeur`,`unite`,`resume` FROM %s "
                 "WHERE `kpi_key`=%%s%s ORDER BY `vu_le` DESC LIMIT %%s"
                 % (meta_table("kpi_history"), filtre), params + (int(limite),), fetch="all")


# ── Les annotations ─────────────────────────────────────────────────────

def _instant(v):
    """Une date de la base (DATETIME, ou son texte) → datetime, ou None."""
    from datetime import datetime
    if isinstance(v, datetime):
        return v.replace(tzinfo=None)
    try:
        return datetime.strptime(str(v)[:19], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return None


def notes(conn_factory, kpi_key, depuis=None):
    """Les notes vivantes d'un KPI, des plus récentes aux plus anciennes —
    avec `depuis` (une date, ou son texte), celles écrites depuis cet
    instant seulement : un KPI en SQL ne sert, avec sa définition, que les
    notes écrites sur elle (`kpi_sql_core.debut_de_la_definition`). Une
    note dont la date ne se lit pas ne se sert pas alors (échec fermé)."""
    lignes = _exec(conn_factory, "SELECT `id`,`periode`,`auteur`,`ecrit_le`,`modifie_le`,`texte` "
                   "FROM %s WHERE `kpi_key`=%%s AND `supprime_le` IS NULL "
                   "ORDER BY `ecrit_le` DESC" % meta_table("kpi_note"), (kpi_key,), fetch="all")
    if depuis is None:
        return lignes
    seuil = _instant(depuis)
    if seuil is None:
        return []
    return [n for n in lignes if (_instant(n["ecrit_le"]) or seuil.min) >= seuil]


def ecrire_note(conn_factory, kpi_key, texte, auteur, periode, ecrit_le):
    return _exec(conn_factory, "INSERT INTO %s (`kpi_key`,`periode`,`auteur`,`ecrit_le`,`texte`) "
                 "VALUES (%%s,%%s,%%s,%%s,%%s)" % meta_table("kpi_note"),
                 (kpi_key, periode or None, auteur, ecrit_le, texte), fetch="id")


def note_de(conn_factory, note_id):
    """`{"kpi_key", "auteur", "supprime_le"}` d'une note, ou None si l'id
    n'existe pas. Une note SUPPRIMÉE se rend aussi, `supprime_le` posé :
    la visibilité se juge sur son KPI avant qu'on dise qu'elle n'est plus
    là, et c'est l'appelant qui décide que « supprimée » vaut « inconnue »."""
    return _exec(conn_factory, "SELECT `kpi_key`,`auteur`,`supprime_le` FROM %s WHERE `id`=%%s"
                 % meta_table("kpi_note"), (int(note_id),), fetch="one")


def kpi_de_note(conn_factory, note_id):
    """La clé du KPI qu'une note commente (supprimée comprise), ou None."""
    n = note_de(conn_factory, note_id)
    return n["kpi_key"] if n else None


def modifier_note(conn_factory, note_id, texte, modifie_le):
    """→ le nombre de lignes modifiées : 0 pour une note inconnue OU
    supprimée. Une note effacée ne se réécrit plus — sa suppression douce
    garde le texte qu'elle avait, pas une version retouchée après coup."""
    return _exec(conn_factory, "UPDATE %s SET `texte`=%%s, `modifie_le`=%%s "
                 "WHERE `id`=%%s AND `supprime_le` IS NULL"
                 % meta_table("kpi_note"), (texte, modifie_le, int(note_id)), fetch="n")


def supprimer_note(conn_factory, note_id, supprime_le):
    """Suppression DOUCE : la ligne reste, elle cesse d'être servie. Une
    annotation qui disparaît sans trace transforme un désaccord en oubli.
    Une seule fois : la supprimer à nouveau rend 0 et ne réécrit pas la date
    d'effacement d'origine."""
    return _exec(conn_factory, "UPDATE %s SET `supprime_le`=%%s WHERE `id`=%%s "
                 "AND `supprime_le` IS NULL" % meta_table("kpi_note"),
                 (supprime_le, int(note_id)), fetch="n")


# ── Le journal de consultation, agrégé ──────────────────────────────────

def noter_vue(conn_factory, kpi_key, jour, porte="web"):
    """Incrémente un compteur. Aucune identité, aucun horodatage fin —
    la question posée est « quelles cartes personne n'ouvre », et elle se
    répond sans savoir QUI regarde."""
    _exec(conn_factory, "INSERT INTO %s (`kpi_key`,`jour`,`porte`,`n`) VALUES (%%s,%%s,%%s,1) "
          "ON DUPLICATE KEY UPDATE `n` = `n` + 1" % meta_table("kpi_view"), (kpi_key, jour, porte))
    return True


def consultations(conn_factory, depuis_jours=90):
    """Le compte par carte sur la fenêtre, toutes portes confondues."""
    lignes = _exec(conn_factory, "SELECT `kpi_key`, SUM(`n`) AS `total`, MAX(`jour`) AS `dernier`, "
                   "GROUP_CONCAT(DISTINCT `porte`) AS `portes` FROM %s "
                   "WHERE `jour` >= DATE_SUB(CURDATE(), INTERVAL %%s DAY) "
                   "GROUP BY `kpi_key`" % meta_table("kpi_view"), (int(depuis_jours),), fetch="all")
    return {r["kpi_key"]: r for r in lignes}


# ── Le crochet d'écriture — appelé par le cache de l'instance ───────────

# Les clés dont l'échec d'historique s'est dit dans ce processus (None : aucune).
_echec_dit = None


def _definition_de(kpi):
    """L'empreinte de la DÉFINITION d'un KPI : celle qu'il porte (`empreinte`,
    un KPI en SQL : `kpi_sql_core.empreinte`, sur sa requête et sa forme —
    son code de calcul est celui du châssis, le même pour tous), sinon celle
    du code de son calcul (`empreinte(kpi["compute"])`, un module)."""
    porte = kpi.get("empreinte")
    if isinstance(porte, str) and porte.strip():
        return porte.strip()[:12]
    return empreinte(kpi["compute"])


def apres_calcul(conn_factory, kpi, data):
    """À appeler après CHAQUE calcul réussi : note le changement s'il y en a un.

    L'empreinte notée est celle de la DÉFINITION (`_definition_de`) : pour un
    KPI en SQL, sa requête et sa forme — une nouvelle version qui les change
    se lit « la définition a bougé », pas « le monde a bougé ».

    Ne lève jamais — l'historique est un confort, le cycle de calcul est le
    métier : perdre une ligne d'historique ne doit pas coûter un cache. Mais
    l'échec se DIT au lieu de disparaître
    (docs/method/methode.md, § 7) : une fois par carte, qu'il nomme — sur la
    sortie d'erreur locale, la clé ne quitte pas l'instance. Une carte qui
    échoue n'éteint pas l'historique des autres : il ne le prétend pas. Le
    détail de l'erreur, qui peut porter la valeur refusée, se dit une fois
    par processus ; ensuite, sa classe et son code.
    """
    global _echec_dit
    try:
        from datetime import datetime
        return noter_valeur(conn_factory, kpi["key"], data, _definition_de(kpi),
                            datetime.now())
    except Exception as e:  # noqa: BLE001
        cle = str(kpi.get("key")) if hasattr(kpi, "get") else "?"
        if _echec_dit is None:
            _echec_dit = set()
        if cle not in _echec_dit:
            args = getattr(e, "args", ()) or ()
            code = args[0] if args and isinstance(args[0], int) else None
            cause = str(e) if not _echec_dit else (
                "%s %s" % (type(e).__name__, code) if code is not None else type(e).__name__)
            _echec_dit.add(cle)
            import sys
            print("[kpi_store] historique INDISPONIBLE pour la carte « %s » (%s) : %s — "
                  "ses changements de valeur ne sont pas notés ; une autre carte en échec "
                  "se nommera à son tour." % (cle, meta_table("kpi_history"), cause),
                  file=sys.stderr, flush=True)
        return False


# ── Les routes — la même API dans toutes les instances ──────────────────

# Le refus d'un geste sur la note d'un autre (403) : modifier revient à son
# auteur seul ; la retirer, à son auteur ou à un superadmin qui modère.
REFUS_AUTEUR = ("cette note est celle d'un autre compte : seul son auteur peut la modifier, et un "
                "superadmin la retirer")
# Le geste tel que le journal des accès le nomme : « supprimer » est le nom
# du droit (`peut_modifier`, la suppression douce), « retirer » celui de
# l'écran (✕ « Retirer ») et du journal.
_GESTES_DITS = {"modifier": "modifier", "supprimer": "retirer"}


def creer_routes(conn_factory, auteur, *, visible, peut_modifier, journaliser, juger,
                 registre=None):
    """→ un APIRouter FastAPI : historique, notes, consultations, source.

    `auteur` : callable → qui signe, l'email du compte connecté (jamais
    None : les notes sont signées, c'est ce qui les rend relisables). `registre` : callable → la
    liste des KPI (pour la route source) : les modules, et les KPI en SQL,
    qui portent leur `requete`. `visible` : callable clé → bool, la
    visibilité du KPI pour qui demande (`visibilite_core` ; pour une clé
    `sql_<cle>`, la preuve de lecture de `kpi_sql_core`) — celle des LISTES
    (`/api/consultations`).

    `juger` : callable (clé, quoi) → `(refus, portee)` — LE jugement de la
    valeur (`server_core` : le même pour `/api/kpi/{key}`), qui sert aussi
    l'historique, les notes, la vue et la provenance d'un KPI (`quoi` :
    « historique », « notes », « ecrire », « vu », « source », « note ») :
    `refus` `(statut, message)` répond comme la valeur répondrait — un KPI
    que le lecteur ne voit pas se lit inconnu (404) là où la valeur le dit ;
    `portee`, ce qui s'en sert : `definition` (l'historique ne rend que les
    lignes de cette empreinte), `depuis` (les notes, que celles écrites
    depuis), `kpi` (la provenance, celle de la définition jugée — jamais
    une autre, relue ailleurs). Import FastAPI PARESSEUX : ce module sert
    aussi au worker, qui n'a pas besoin du web.

    `peut_modifier` : callable (auteur_de_la_note, geste) → bool, `geste`
    valant « modifier » ou « supprimer » : une note signe une personne
    (le compte qui l'écrit). « modifier » revient à son
    auteur SEUL — réécrire la réponse d'un autre, qui resterait signée de
    lui, ferait mentir la signature ; « supprimer » (suppression douce) à
    son auteur ou à un superadmin : modérer, c'est retirer. Une note
    inconnue ou déjà supprimée répond 404, un geste refusé 403
    (`REFUS_AUTEUR`), et chaque note servie dit si elle est `modifiable` et
    `supprimable`. `journaliser` : callable (quoi, detail) → le journal des accès du
    socle, où s'écrivent le refus d'un geste (`refus`, « note <id> :
    modifier » ou « note <id> : retirer ») et, quand il RÉUSSIT, le retrait
    d'une note par qui n'aurait pas pu la modifier — un superadmin qui
    modère (`note`, « note <id> retirée (de <auteur>) »).
    """
    from fastapi import APIRouter, HTTPException
    from datetime import date, datetime
    from pydantic import BaseModel

    r = APIRouter()

    class Note(BaseModel):
        texte: str
        periode: str = None

    class NoteEdit(BaseModel):
        texte: str

    def garder(key, quoi=None):
        """Le KPI `key` se sert-il au lecteur, pour `quoi` ? → sa portée
        (`juger` : `definition`, `depuis`, `kpi`), ou HTTPException : le
        refus que sa valeur recevrait."""
        refus, portee = juger(key, quoi)
        if refus is not None:
            raise HTTPException(refus[0], refus[1])
        return portee or {}

    def garder_note(note_id, geste):
        """Un geste (« modifier », « supprimer ») sur une note, jugé dans cet
        ordre : son KPI (`garder` : le refus que sa valeur recevrait — 403
        hors du profil ; un KPI que le lecteur ne voit pas du tout, 404 : la
        note se lit alors INCONNUE, comme une note qui n'existe pas), puis
        son existence (404 : inconnue, ou déjà supprimée) et le droit du
        geste (403 `REFUS_AUTEUR`, journalisé). → la note relue
        (`note_de`)."""
        n = note_de(conn_factory, note_id)
        if n is not None and n["kpi_key"] is not None:
            try:
                garder(n["kpi_key"], "note")
            except HTTPException as refus:
                if refus.status_code == 404:
                    raise HTTPException(404, "cette note n'existe pas, ou a été "
                                             "supprimée") from None
                raise
        if n is None or n["supprime_le"] is not None:
            raise HTTPException(404, "cette note n'existe pas, ou a été supprimée")
        if not peut_modifier(n["auteur"], geste):
            # Le journal dit le geste de l'écran : une note se RETIRE.
            journaliser("refus", "note %d : %s" % (note_id, _GESTES_DITS.get(geste, geste)))
            raise HTTPException(403, REFUS_AUTEUR)
        return n

    def permis(auteur_note, geste):
        return bool(peut_modifier(auteur_note, geste))

    @r.get("/api/kpi/{key}/historique")
    def _historique(key: str):
        portee = garder(key, "historique")
        lignes = historique(conn_factory, key, definition=portee.get("definition"))
        return {"key": key, "historique": [
            {"vu_le": str(x["vu_le"])[:19], "definition": x["definition"],
             "valeur": float(x["valeur"]) if x["valeur"] is not None else None,
             "unite": x["unite"], "resume": x["resume"]} for x in lignes]}

    @r.get("/api/kpi/{key}/notes")
    def _notes(key: str):
        portee = garder(key, "notes")
        # `modifiable` (✎) et `supprimable` (✕) : le front ne pose un geste
        # que là où le serveur l'accepterait — il ne décide rien, il ne
        # montre pas un geste refusé. Un superadmin voit ✕ sur la note d'un
        # autre, jamais ✎.
        return {"key": key, "notes": [
            {"id": n["id"], "periode": n["periode"], "auteur": n["auteur"],
             "ecrit_le": str(n["ecrit_le"])[:16],
             "modifie_le": str(n["modifie_le"])[:16] if n["modifie_le"] else None,
             "texte": n["texte"], "modifiable": permis(n["auteur"], "modifier"),
             "supprimable": permis(n["auteur"], "supprimer")}
            for n in notes(conn_factory, key, depuis=portee.get("depuis"))]}

    @r.post("/api/kpi/{key}/notes")
    def _ecrire(key: str, note: Note):
        garder(key, "ecrire")
        texte = (note.texte or "").strip()
        if not texte:
            raise HTTPException(422, "la note est vide : écrivez un texte")
        nid = ecrire_note(conn_factory, key, texte[:4000], auteur(),
                          (note.periode or "").strip()[:64] or None,
                          datetime.now())
        return {"id": nid}

    @r.put("/api/notes/{note_id}")
    def _modifier(note_id: int, note: NoteEdit):
        texte = (note.texte or "").strip()
        if not texte:
            raise HTTPException(422, "la note est vide : écrivez un texte")
        garder_note(note_id, "modifier")
        if not modifier_note(conn_factory, note_id, texte[:4000], datetime.now()):
            # 0 ligne : inconnue, supprimée entre-temps — ou, sous MySQL qui
            # compte les lignes CHANGÉES, le même texte enregistré deux fois
            # dans la même seconde : la note vit, rien n'avait à changer.
            n = note_de(conn_factory, note_id)
            if n is None or n["supprime_le"] is not None:
                raise HTTPException(404, "cette note n'existe pas, ou a été supprimée")
        return {"ok": True}

    @r.delete("/api/notes/{note_id}")
    def _supprimer(note_id: int):
        n = garder_note(note_id, "supprimer")
        # Suppression DOUCE : la ligne reste en base (kpi_store_core).
        if not supprimer_note(conn_factory, note_id, datetime.now()):
            raise HTTPException(404, "cette note n'existe pas, ou a été supprimée")
        # Retirée par qui n'aurait pas pu la modifier : la modération d'un
        # superadmin, qui se lit au journal — une fois qu'elle a eu lieu.
        if not peut_modifier(n["auteur"], "modifier"):
            journaliser("note", "note %d retirée (de %s)" % (note_id, n["auteur"]))
        return {"ok": True}

    @r.post("/api/kpi/{key}/vu")
    def _vu(key: str):
        garder(key, "vu")
        # AGRÉGÉ, sans identité : un compteur par (carte, jour, porte).
        noter_vue(conn_factory, key, date.today(), "web")
        return {"ok": True}

    @r.get("/api/consultations")
    def _consultations(jours: int = 90):
        # Les clés consultées ne se listent que dans le profil du lecteur.
        return {"jours": jours, "par_carte": {
            k: {"total": int(v["total"]), "dernier": str(v["dernier"]),
                "portes": v["portes"]}
            for k, v in consultations(conn_factory, jours).items()
            if visible(k)}}

    if registre is not None:
        @r.get("/api/kpi/{key}/source")
        def _source(key: str):
            """La PROVENANCE : le code qui a produit le chiffre, tel quel.

            Pas une description du code — le code. C'est la version honnête
            de « voir la requête » : la requête vit dans la fonction de
            calcul, avec le périmètre et les pièges qu'elle applique. Un KPI
            en SQL (`requete`, `kpi_sql_core.kpi_dict`) : sa requête, telle
            qu'elle s'exécute sous le profil de son auteur — `"sql": true`,
            `module` : la table qui la range ; c'est un texte écrit par un
            compte, que le front échappe. Celle de la définition JUGÉE
            (`portee["kpi"]`) quand le juge la donne : jamais une autre
            version, relue ailleurs."""
            import inspect
            portee = garder(key, "source")
            k = portee.get("kpi") or next((x for x in registre() if x["key"] == key), None)
            if not k:
                raise HTTPException(404, "KPI inconnu")
            requete = k.get("requete")
            if isinstance(requete, str) and requete.strip():
                return {"key": key, "empreinte": _definition_de(k), "module": "kpi_sql",
                        "source": requete, "sql": True}
            try:
                src = inspect.getsource(k["compute"])
            except (OSError, TypeError):
                src = "(source indisponible : fonction compilée ou générée)"
            return {"key": key, "empreinte": empreinte(k["compute"]),
                    "module": getattr(k["compute"], "__module__", "?"),
                    "source": src}

    return r


def compute_consultations(conn_factory, charger_kpis, jours=90):
    """Le calcul PRÊT du KPI « quelles cartes sont ouvertes ? ».

    Écrit ici parce qu'il ne dépend d'aucune instance
    (docs/method/methode.md, § 6) : il ne connaît que le magasin et le
    registre, aucun mot métier.
    L'instance le déclare en une ligne :
        kpi(..., compute=lambda ctx: kpi_store_core.compute_consultations(
            _conn, load_kpis))
    """
    vues = consultations(conn_factory, jours)
    kpis = charger_kpis()[0]
    jamais = sum(1 for k in kpis if k["key"] not in vues)
    rows = [["TOTAL", "%d cartes" % len(kpis), "—",
             "%d jamais ouvertes en %d j" % (jamais, jours)]]
    for k in sorted(kpis, key=lambda x: -int(vues.get(x["key"], {}).get("total", 0))):
        v = vues.get(k["key"])
        rows.append([k["title"], k.get("tab") or "—",
                     str(int(v["total"])) if v else "0",
                     str(v["dernier"]) if v else "jamais"])
    return {"columns": ["Carte", "Onglet", "Ouvertures (%d j)" % jours, "Dernière"],
            "rows": rows}
