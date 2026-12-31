"""Les comptes de l'instance — le châssis (MANAGED par doctrine-core).

Quatre mots, et rien d'autre :

- un **compte** est une personne : un email, un mot de passe, rattachée à un
  profil ; `superadmin` en fait un administrateur des comptes ;
- un **profil** est un niveau de droits : un utilisateur SQL non nominatif
  dont l'URL vit dans l'environnement, déclaré dans `.doctrine.json`
  (`profils`) — c'est lui qui borne ce que la BI montre ;
- un **jeton** est ce qu'un compte présente : une valeur aléatoire, opaque,
  stockée HACHÉE, glissante sur 90 jours d'inactivité, révocable par son
  compte ou par un superadmin. Une session de navigateur (cookie HttpOnly)
  et une clé d'API (Bearer) sont le même objet, d'une autre nature ;
- le **badge** est l'URL SQL du `.env` : ce qui CALCULE — le cache, le
  pré-calcul, le rejeu de calibration, le worker, l'ETL, la CLI. Ce n'est
  pas une identité du web : personne n'entre dans le cockpit « sous le
  badge ».

Les comptes sont TOUJOURS la porte du socle web et du MCP, sur le poste
comme sur le déploiement, sans interrupteur (`actif`). Ils en sont la SEULE
authentification, et la base méta injoignable REFUSE (jamais un repli sur
le badge) : c'est l'unique exception au fail-open des moteurs. Le PREMIER
compte — un superadmin — se crée dans l'interface, tant qu'aucun compte
n'existe, et la personne y choisit son mot de passe elle-même : sur le
cockpit EN LIGNE, par le **lien d'ouverture** (`emettre_ouverture`,
`creer_premier_par_ouverture` : un code `do1.` à usage unique, valable une
heure, émis depuis le poste de l'installation par qui tient la base, et
que la commande `ouverture` ouvre dans le navigateur sans l'imprimer) ; ou,
sur un cockpit lancé sur le poste (une démonstration), sans code
(`creer_premier`, que `POST /api/premier-compte` du socle n'accepte alors
que du poste).

Pourquoi pas un JWT : une liste noire consultée à chaque requête rend le
JWT inutile (la base est lue de toute façon) et coûte un secret à faire
tourner ; un jeton opaque se révoque en supprimant sa ligne, et une fuite
n'expose rien qui ne se ferme en une requête. Les mots de passe sont hachés
en scrypt (stdlib), jamais tenus en clair ; les essais sont bornés, et le
nombre de calculs simultanés aussi (`TropDeConnexions`).

Un superadmin ne connaît jamais le mot de passe d'un autre : le
connaître, ce serait pouvoir signer à sa place. Le **lien d'activation**
en est le moyen, et celui du mot de passe oublié : créé sans mot de
passe — le seul geste du socle web, qui refuse d'en poser un —, le
compte naît EN ATTENTE (`MDP_EN_ATTENTE`, que rien n'authentifie), et
son lien — `/#activer=<code>`, le code dans le FRAGMENT, que ni le
serveur ni un proxy ne voient — fait choisir le sien à la personne. Ses
règles (un code `dl1.` dont la base ne garde que l'empreinte, un seul
usage, le dernier annule les autres, sa durée, tous les jetons révoqués
quand on le suit) sont dans `emettre_lien` et `activer_par_lien` ; la
fermeture qui retire le mot de passe, dans `modifier` et `_poser_mdp`.
Hors du premier compte, seule la CLI (`creer`, `mdp` : saisie masquée),
jouée sous le badge par qui administre le serveur — et tient déjà la
base —, pose encore un mot de passe : c'est la voie de secours, celle
d'un poste sans navigateur. Jamais sous un agent : qui connaît le mot de
passe entre dans le compte, celui d'un superadmin compris.

Stdlib pure. Les tables se créent au premier usage (`db_core.meta_table`).

La ligne de commande, ses règles et ses sorties : `USAGE` et `EPILOG`.
"""
import argparse
import base64
import contextvars
import getpass
import hashlib
import hmac
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import threading
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import cli_core, db_core

USAGE = """\
Les comptes de l'instance : une personne, son profil, ses accès.

  .venv/bin/python -m core.comptes_core [--root DIR] [--json] COMMANDE …
  creer --email E --profil P [--superadmin]
        [--mot-de-passe-env VAR | --mot-de-passe-stdin | --lien [--url https://…]]
  ouverture [--url https://…] [--imprimer]
  lister · mdp --email E [--mot-de-passe-env VAR | --mot-de-passe-stdin]
  lien --email E [--url https://…]
  profil --email E --profil P · superadmin --email E [--retirer]
  desactiver --email E · activer --email E
  jetons --email E · revoquer --email E [--id N]
"""

EPILOG = """\
Le premier compte se crée en ligne : ouverture ouvre son lien (1 h) dans
le navigateur, sans l'afficher, même lancée par un agent ; --imprimer
l'affiche, et seul le client le lance. Les suivants : « Comptes ».

creer --lien et lien refusent d'être lancés par un agent : un code
d'activation est un secret. Rien n'est créé ni changé ; le client relit la
commande et la lance lui-même dans son terminal.

creer sans --lien et mdp demandent un mot de passe, qui ne passe jamais par
toi : lancés par un agent, ils refusent, et rien n'est créé ni changé. Le
client lance lui-même la commande affichée, dans un terminal à part (saisie
masquée) ; jamais le mot de passe sur la ligne de commande
(--mot-de-passe-stdin ou --mot-de-passe-env).

creer --superadmin et superadmin (donner ou retirer le rôle) refusent
d'être lancés par un agent ou hors d'un terminal ; profil refuse aussi un
agent : le profil décide de ce que tu peux lire avec ce compte. Rien n'est
changé : le client lance lui-même la commande affichée, comme ci-dessus, ou
un superadmin coche « Superadmin », ou choisit le « Profil », dans
« Comptes ».

Sorties : 0 fait · 1 refus (ce qui manque est dit) · 2 erreur interne.
"""

COOKIE = "doctrine_session"
SESSION_JOURS = 90            # glissant : chaque usage repousse l'échéance
GLISSEMENT_S = 3600           # …au plus une écriture par heure
NATURES = ("session", "cle", "oauth")
MDP_MIN = 12
ESSAIS_MAX = 10               # par email (ou par compte déjà connecté), par fenêtre
FENETRE_S = 15 * 60
JOURNAL_JOURS = 180
# Un email ne porte ni chevrons, ni guillemets, ni backslash : ils n'y servent
# à rien et ils voyagent jusqu'à une page (défense en profondeur — le front
# échappe déjà ce qu'il affiche).
_EMAIL_RX = re.compile(r"^[^@\s<>\"'`\\]+@[^@\s<>\"'`\\]+\.[^@\s<>\"'`\\]+$")
EMAIL_MAX = 190                # la colonne `email`
_SCRYPT = (14, 8, 1)          # log2(n), r, p
# Vérifier un mot de passe prend 16 Mio et un cœur pendant quelques dizaines
# de millisecondes, et la porte en vérifie un pour n'importe qui (la connexion,
# la page d'autorisation de Claude). Quelques-uns à la fois, une courte file,
# puis un refus immédiat (`TropDeConnexions`) : une rafale n'épuise ni la
# mémoire du serveur, ni les fils qui servent le cockpit.
CALCULS_MAX = 4
CALCULS_EN_FILE = 16
REESSAI_S = 5                 # le `Retry-After` de ce refus
LIEN_JOURS = 7                # un premier lien d'activation : sept jours, un seul usage
LIEN_JOURS_REINIT = 1         # celui d'un compte qui a DÉJÀ un mot de passe : un jour
# Le code d'un lien : `dl1.` et 24 octets tirés au hasard (192 bits, 32
# signes base64url). Assez long pour que son empreinte sha256 NUE ne se
# retrouve pas depuis une copie de la base — une instance n'a pas de clé
# HMAC stable. Toute autre forme est « inconnue », sans aller en base.
LIEN_PREFIXE = "dl1."
_LIEN_RX = re.compile(r"^dl1\.[A-Za-z0-9_-]{32}$")
# Le lien d'OUVERTURE — celui du PREMIER compte, sur le cockpit en ligne :
# `do1.` et 24 octets tirés au hasard, un seul usage, une heure. La personne
# est devant son écran quand il s'émet : une durée courte ferme la fenêtre
# sans rien coûter (un autre s'émet d'une commande, et annule le précédent).
# Son échéance se compte en UTC, des deux côtés : le poste qui l'émet et le
# serveur qui le juge n'ont pas la même heure civile, et une heure ne
# pardonne pas un décalage de fuseau.
OUVERTURE_MINUTES = 60
OUVERTURE_PREFIXE = "do1."
_OUVERTURE_RX = re.compile(r"^do1\.[A-Za-z0-9_-]{32}$")
# Le fragment de l'adresse qui porte le code : `/#ouverture=<code>` — après
# le `#`, que ni le serveur ni un proxy ne voient.
FRAGMENT_OUVERTURE = "ouverture"
# Un compte EN ATTENTE : créé sans mot de passe, il attend que la personne
# suive son lien d'activation. La colonne `mdp` est NOT NULL (et le châssis
# n'altère aucune table) : une valeur qui n'est pas un hachage scrypt —
# `verifier_mdp` la refuse, `hacher` ne la produit jamais ; le `!` en tête
# est la marque d'un mot de passe verrouillé, comme dans /etc/shadow.
MDP_EN_ATTENTE = "!en-attente"

COURANT = contextvars.ContextVar("doctrine_compte", default=None)
_essais = {}
_essais_guard = threading.Lock()
_calculs = threading.BoundedSemaphore(CALCULS_MAX)
_admis = threading.BoundedSemaphore(CALCULS_MAX + CALCULS_EN_FILE)
# Un hachage témoin, vérifié quand l'email est inconnu : même durée.
_HACHE_TEMOIN = ("scrypt$14$8$1$AAAAAAAAAAAAAAAAAAAAAA==$"
                 "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")


def actif():
    """Toujours vrai : le cockpit et le MCP n'ouvrent qu'à un compte, et
    aucune variable n'y change rien (`DOCTRINE_COMPTES`, s'il traîne, est
    sans effet). Le châssis ne l'appelle plus ; elle reste pour un
    `bi/server.py` d'instance qui l'appelle encore — un fichier du
    squelette ne redescend pas. Elle se retire quand `migrations_plancher`
    atteint la 0.49.4."""
    return True


def courant():
    """Le compte de la requête en cours (posé par le socle), ou None."""
    return COURANT.get()


def public(compte):
    """Ce que le compte dit de lui-même au front : jamais le hachage."""
    if not compte:
        return None
    return {"id": compte.get("id"), "email": compte.get("email"),
            "profil": compte.get("profil"), "superadmin": bool(compte.get("superadmin"))}


# ── mots de passe ───────────────────────────────────────────────────────────

class TropDeConnexions(Exception):
    """Trop de mots de passe à calculer en même temps (`CALCULS_MAX`,
    `CALCULS_EN_FILE`) : rien n'est calculé, ni compté comme un essai, ni
    écrit. Le socle répond 503 et `Retry-After: REESSAI_S`."""

    def __init__(self):
        super().__init__("Trop de connexions en même temps. Réessayez dans quelques secondes.")


def _scrypt(mdp, sel, n2, r, p):
    """Le calcul, à sa place dans la file — `TropDeConnexions` sans place."""
    if not _admis.acquire(blocking=False):
        raise TropDeConnexions()
    try:
        with _calculs:
            return hashlib.scrypt(mdp.encode("utf-8"), salt=sel, n=2 ** n2, r=r, p=p, dklen=32)
    finally:
        _admis.release()


def hacher(mdp):
    """`scrypt$<log2 n>$<r>$<p>$<sel b64>$<hash b64>` — paramètres embarqués,
    pour pouvoir les durcir plus tard sans casser les anciens."""
    if not isinstance(mdp, str) or len(mdp) < MDP_MIN:
        raise ValueError("mot de passe : %d caractères au moins" % MDP_MIN)
    n2, r, p = _SCRYPT
    sel = secrets.token_bytes(16)
    h = _scrypt(mdp, sel, n2, r, p)
    return "scrypt$%d$%d$%d$%s$%s" % (n2, r, p, base64.b64encode(sel).decode(),
                                     base64.b64encode(h).decode())


def verifier_mdp(mdp, hache):
    """Vrai si `mdp` est celui que `hache` retient. Tout ce qui n'est pas
    un hachage scrypt — la sentinelle d'un compte en attente
    (`MDP_EN_ATTENTE`), une valeur abîmée — refuse, et AUSSITÔT : c'est à
    l'appelant de payer le même temps (`authentifier`). Sans place pour
    calculer : `TropDeConnexions`, qui n'est pas un refus."""
    try:
        algo, n2, r, p, sel, attendu = str(hache or "").split("$")
        if algo != "scrypt":
            return False
        h = _scrypt(mdp or "", base64.b64decode(sel), int(n2), int(r), int(p))
        return hmac.compare_digest(h, base64.b64decode(attendu))
    except TropDeConnexions:
        raise
    except Exception:  # noqa: BLE001 — hachage illisible = refus
        return False


def _scrypt_lisible(hache):
    """Un hachage que `verifier_mdp` VÉRIFIERA (scrypt, six champs) — pas
    une sentinelle qu'il refuserait sans calcul."""
    champs = str(hache or "").split("$")
    return len(champs) == 6 and champs[0] == "scrypt"


# ── le schéma ───────────────────────────────────────────────────────────────

DDL = {
    "mysql": [
        """CREATE TABLE IF NOT EXISTS {comptes} (
          `id`           INT NOT NULL AUTO_INCREMENT,
          `email`        VARCHAR(190) NOT NULL,
          `mdp`          VARCHAR(255) NOT NULL,
          `profil`       VARCHAR(32)  NOT NULL,
          `superadmin`   TINYINT      NOT NULL DEFAULT 0,
          `actif`        TINYINT      NOT NULL DEFAULT 1,
          `cree_le`      DATETIME     NOT NULL,
          `modifie_le`   DATETIME     NULL,
          `dernier_acces` DATETIME    NULL,
          PRIMARY KEY (`id`), UNIQUE KEY `email` (`email`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin""",
        """CREATE TABLE IF NOT EXISTS {jetons} (
          `id`            INT NOT NULL AUTO_INCREMENT,
          `compte_id`     INT NOT NULL,
          `empreinte`     CHAR(64)     NOT NULL,
          `nature`        VARCHAR(16)  NOT NULL,
          `client`        VARCHAR(120) NULL,
          `cree_le`       DATETIME     NOT NULL,
          `dernier_usage` DATETIME     NULL,
          `expire_le`     DATETIME     NOT NULL,
          `revoque_le`    DATETIME     NULL,
          PRIMARY KEY (`id`), UNIQUE KEY `empreinte` (`empreinte`), KEY `compte` (`compte_id`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin""",
        """CREATE TABLE IF NOT EXISTS {acces_log} (
          `id`        BIGINT NOT NULL AUTO_INCREMENT,
          `ts`        DATETIME     NOT NULL,
          `compte_id` INT          NULL,
          `email`     VARCHAR(190) NULL,
          `profil`    VARCHAR(32)  NULL,
          `quoi`      VARCHAR(32)  NOT NULL,
          `detail`    VARCHAR(190) NULL,
          PRIMARY KEY (`id`), KEY `ts` (`ts`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin""",
    ],
    "sqlite": [
        """CREATE TABLE IF NOT EXISTS {comptes} (
          id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT NOT NULL UNIQUE, mdp TEXT NOT NULL,
          profil TEXT NOT NULL, superadmin INTEGER NOT NULL DEFAULT 0,
          actif INTEGER NOT NULL DEFAULT 1, cree_le TEXT NOT NULL, modifie_le TEXT NULL,
          dernier_acces TEXT NULL)""",
        """CREATE TABLE IF NOT EXISTS {jetons} (
          id INTEGER PRIMARY KEY AUTOINCREMENT, compte_id INTEGER NOT NULL,
          empreinte TEXT NOT NULL UNIQUE, nature TEXT NOT NULL, client TEXT NULL,
          cree_le TEXT NOT NULL, dernier_usage TEXT NULL, expire_le TEXT NOT NULL,
          revoque_le TEXT NULL)""",
        """CREATE TABLE IF NOT EXISTS {acces_log} (
          id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, compte_id INTEGER NULL,
          email TEXT NULL, profil TEXT NULL, quoi TEXT NOT NULL, detail TEXT NULL)""",
    ],
}

# Les liens d'activation — à part de `DDL`, dont le format (trois noms) est
# un contrat que d'autres lisent. Une ligne par lien émis, jamais effacée :
# l'empreinte du code (sha256, jamais le code), qui l'a émis, jusqu'à quand
# il vaut, et ce qu'il est devenu — utilisé, ou annulé (un lien plus
# récent, un mot de passe changé, un compte fermé).
DDL_LIENS = {
    "mysql": [
        """CREATE TABLE IF NOT EXISTS {t} (
          `id`         INT NOT NULL AUTO_INCREMENT,
          `compte_id`  INT          NOT NULL,
          `empreinte`  CHAR(64)     NOT NULL,
          `cree_le`    DATETIME     NOT NULL,
          `cree_par`   INT          NULL,
          `expire_le`  DATETIME     NOT NULL,
          `utilise_le` DATETIME     NULL,
          `annule_le`  DATETIME     NULL,
          PRIMARY KEY (`id`), UNIQUE KEY `empreinte` (`empreinte`), KEY `compte` (`compte_id`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin""",
    ],
    "sqlite": [
        """CREATE TABLE IF NOT EXISTS {t} (
          id INTEGER PRIMARY KEY AUTOINCREMENT, compte_id INTEGER NOT NULL,
          empreinte TEXT NOT NULL UNIQUE, cree_le TEXT NOT NULL, cree_par INTEGER NULL,
          expire_le TEXT NOT NULL, utilise_le TEXT NULL, annule_le TEXT NULL)""",
    ],
}


# Les liens d'ouverture — une table à part, comme les liens d'activation, et
# pour la même raison (le châssis n'altère aucune table : `comptes_liens`
# exige un compte, et le lien d'ouverture précède le premier). Une ligne par
# lien émis, jamais effacée : l'empreinte du code (sha256, jamais le code),
# jusqu'à quand il vaut (UTC), et ce qu'il est devenu — utilisé, ou annulé
# par un plus récent.
DDL_OUVERTURE = {
    "mysql": [
        """CREATE TABLE IF NOT EXISTS {t} (
          `id`         INT NOT NULL AUTO_INCREMENT,
          `empreinte`  CHAR(64)     NOT NULL,
          `cree_le`    DATETIME     NOT NULL,
          `expire_le`  DATETIME     NOT NULL,
          `utilise_le` DATETIME     NULL,
          `annule_le`  DATETIME     NULL,
          PRIMARY KEY (`id`), UNIQUE KEY `empreinte` (`empreinte`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin""",
    ],
    "sqlite": [
        """CREATE TABLE IF NOT EXISTS {t} (
          id INTEGER PRIMARY KEY AUTOINCREMENT, empreinte TEXT NOT NULL UNIQUE,
          cree_le TEXT NOT NULL, expire_le TEXT NOT NULL, utilise_le TEXT NULL,
          annule_le TEXT NULL)""",
    ],
}


# L'identité d'un compte — son prénom et son nom, que la personne pose dans
# « Mon compte ». Une table À PART, sur le modèle des liens : le châssis
# n'altère aucune table existante (`comptes` reste telle quelle), et le
# format de `DDL` (trois noms) est un contrat que d'autres lisent. Une ligne
# par compte au plus — la clé primaire est le compte —, écrite au premier
# geste ; un compte sans ligne n'a ni prénom ni nom, et se nomme par son
# email. Nominative : rangée dans `db_core.TABLES_META_SENSIBLES`.
DDL_IDENTITE = {
    "mysql": [
        """CREATE TABLE IF NOT EXISTS {t} (
          `compte_id` INT          NOT NULL,
          `prenom`    VARCHAR(80)  NULL,
          `nom`       VARCHAR(80)  NULL,
          `maj_le`    DATETIME     NOT NULL,
          PRIMARY KEY (`compte_id`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin""",
    ],
    "sqlite": [
        """CREATE TABLE IF NOT EXISTS {t} (
          compte_id INTEGER PRIMARY KEY, prenom TEXT NULL, nom TEXT NULL, maj_le TEXT NOT NULL)""",
    ],
}


# Les comptes TECHNIQUES — ceux qu'aucune personne n'utilise pour son
# travail : le compte d'essai d'un profil, un compte de service dont un
# agent porte la clé. Une table À PART, comme l'identité et pour la même
# raison (le châssis n'altère aucune table existante). Une ligne par compte
# au plus, écrite au premier geste ; un compte sans ligne est celui d'une
# personne. Rien ne s'y décide : ni la porte, ni les droits, ni le journal
# ne la lisent — seul le décompte (`decompte`) : deux entiers, que la
# télémétrie monte au control plane et que l'abonnement compte.
DDL_TECHNIQUE = {
    "mysql": [
        """CREATE TABLE IF NOT EXISTS {t} (
          `compte_id` INT      NOT NULL,
          `technique` TINYINT  NOT NULL DEFAULT 0,
          `maj_le`    DATETIME NOT NULL,
          `maj_par`   INT      NULL,
          PRIMARY KEY (`compte_id`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin""",
    ],
    "sqlite": [
        """CREATE TABLE IF NOT EXISTS {t} (
          compte_id INTEGER PRIMARY KEY, technique INTEGER NOT NULL DEFAULT 0, maj_le TEXT NOT NULL,
          maj_par INTEGER NULL)""",
    ],
}


# Le RESPONSABLE DE LA BI — qui fait évoluer la BI (les champs, `champs_core`)
# sans tenir les clés techniques : ni secret, ni hébergement, ni compte, ni
# droit de lecture, ni code. Une table À PART, comme les deux précédentes.
# Une ligne par compte au plus, écrite au premier geste ; seul un superadmin
# la pose, dans sa session de navigateur (le socle) — aucune commande, aucun
# outil d'agent. Qui tient ce rôle se lit par `tient_la_bi` ; qui peut
# encore engager toute l'entreprise, par `tenaient_la_bi` ; et nulle part
# ailleurs.
DDL_BI = {
    "mysql": [
        """CREATE TABLE IF NOT EXISTS {t} (
          `compte_id`   INT      NOT NULL,
          `responsable` TINYINT  NOT NULL DEFAULT 0,
          `maj_le`      DATETIME NOT NULL,
          `maj_par`     INT      NULL,
          PRIMARY KEY (`compte_id`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin""",
    ],
    "sqlite": [
        """CREATE TABLE IF NOT EXISTS {t} (
          compte_id INTEGER PRIMARY KEY, responsable INTEGER NOT NULL DEFAULT 0,
          maj_le TEXT NOT NULL, maj_par INTEGER NULL)""",
    ],
}


def _t(nom, meta_db=None, dialect="mysql"):
    return db_core.meta_table(nom, dialect=dialect, meta_db=meta_db)


_ph = db_core.ph


_exec = db_core.executer


_table_absente = db_core.table_absente


def ensure_schema(conn_factory, meta_db=None, dialect="mysql"):
    noms = {n: _t(n, meta_db, dialect) for n in ("comptes", "jetons", "acces_log")}
    for stmt in DDL[dialect]:
        db_core.creer_table(conn_factory, stmt.format(**noms))
    for stmt in DDL_LIENS[dialect]:
        db_core.creer_table(conn_factory, stmt.format(t=_t("comptes_liens", meta_db, dialect)))
    for stmt in DDL_IDENTITE[dialect]:
        db_core.creer_table(conn_factory, stmt.format(t=_t("comptes_identite", meta_db, dialect)))
    for stmt in DDL_OUVERTURE[dialect]:
        db_core.creer_table(conn_factory, stmt.format(t=_t("comptes_ouverture", meta_db, dialect)))
    for stmt in DDL_TECHNIQUE[dialect]:
        db_core.creer_table(conn_factory, stmt.format(t=_t("comptes_technique", meta_db, dialect)))
    for stmt in DDL_BI[dialect]:
        db_core.creer_table(conn_factory, stmt.format(t=_t("comptes_bi", meta_db, dialect)))


def _dt(v):
    return v.strftime("%Y-%m-%d %H:%M:%S") if isinstance(v, datetime) else v


def _lire_dt(v):
    if isinstance(v, datetime):
        return v
    try:
        return datetime.strptime(str(v)[:19], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return None


# ── les comptes ─────────────────────────────────────────────────────────────

def _email(v):
    e = (v or "").strip().lower()
    if not _EMAIL_RX.match(e) or len(e) > EMAIL_MAX:
        raise ValueError("email invalide : %r" % (v,))
    return e


def _cle_essai(qui):
    """La clé du compteur d'essais : l'email tapé, normalisé et BORNÉ — sinon
    un corps de requête de cinq mégaoctets devient une clé de dictionnaire
    que le processus garde. Ou le numéro d'un compte déjà connecté : un
    inconnu, qui ne tape que du texte, n'épuise pas ses essais."""
    return qui if isinstance(qui, int) else (qui or "").strip().lower()[:EMAIL_MAX]


def _profil_valide(profil, root=None, profils=None):
    p = (profil or "").strip()
    declares = profils if profils is not None else db_core.profils(root)
    if not declares:
        raise ValueError("aucun profil déclaré dans %s (`profils`) : chaque compte a besoin d'un "
                         "profil" % db_core.FICHIER)
    if p not in declares:
        raise ValueError("profil %r inconnu ; déclarés : %s" % (p, ", ".join(sorted(declares))))
    return p


def creer(conn_factory, email, mdp, profil, superadmin=False, meta_db=None, dialect="mysql",
          root=None, profils=None, now=None):
    """Un compte neuf → son dict public. Refuse un email invalide ou déjà
    pris, un mot de passe court, un profil non déclaré. Sans mot de passe
    (`mdp` None ou vide), le compte naît EN ATTENTE : personne n'y entre
    tant que la personne n'a pas choisi le sien par son lien d'activation
    (`emettre_lien`) — celle qui crée le compte ne le connaît jamais. C'est
    le seul appel du socle web (`POST /api/comptes` refuse un mot de
    passe) ; un mot de passe ne se donne ici que par la CLI, sous le badge."""
    e = _email(email)
    p = _profil_valide(profil, root, profils)
    hache = MDP_EN_ATTENTE if mdp is None or mdp == "" else hacher(mdp)
    if trouver(conn_factory, e, meta_db, dialect):
        raise ValueError("un compte existe déjà pour %s" % e)
    now = _dt(now or datetime.now())
    ph = _ph(dialect)
    _exec(conn_factory,
          "INSERT INTO %s (`email`,`mdp`,`profil`,`superadmin`,`actif`,`cree_le`) "
          "VALUES (%s,%s,%s,%s,1,%s)" % ((_t("comptes", meta_db, dialect),) + (ph,) * 5),
          (e, hache, p, 1 if superadmin else 0, now))
    return public(trouver(conn_factory, e, meta_db, dialect))


def nombre(conn_factory, meta_db=None, dialect="mysql"):
    """Le nombre de comptes, tous états confondus — ouverts, en attente,
    fermés. La table absente en compte zéro : rien n'y a encore été écrit,
    et la lecture ne la crée pas."""
    try:
        row = _exec(conn_factory, "SELECT COUNT(*) AS `n` FROM %s" % _t("comptes", meta_db, dialect),
                    fetch="one")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return 0
        raise
    return int((row or {}).get("n") or 0)


PREFIXE_HACHAGE = "scrypt$"


def entre(compte):
    """Le compte (une ligne de `comptes`) peut-il ENTRER ? Ouvert, avec un
    mot de passe haché (`PREFIXE_HACHAGE`) — ni la sentinelle d'un compte en
    attente ou fermé (`MDP_EN_ATTENTE`), ni une valeur posée à la main que
    `verifier_mdp` refuserait. Le critère même de `nombre_entrants`, ligne à
    ligne : `lister` le pose (`entre`), et `core.sync migrated` comme
    `verifier premier_compte` le lisent — les trois mesures disent le même
    nombre."""
    return bool((compte or {}).get("actif")) and \
        str((compte or {}).get("mdp") or "").startswith(PREFIXE_HACHAGE)


def nombre_entrants(conn_factory, meta_db=None, dialect="mysql", superadmin=False):
    """Le nombre de comptes qui peuvent ENTRER (`entre`) : ouverts, avec un
    mot de passe que `verifier_mdp` vérifie (un hachage scrypt) — ni un
    compte en attente de son lien, ni un compte fermé (`MDP_EN_ATTENTE` l'un
    et l'autre) ; `superadmin=True` : les seuls superadmins. Le refus de
    démarrer sur la plateforme se fonde sur ceux-là, comme `core.sync
    migrated` et `verifier premier_compte` (`entre`, que `lister` pose) :
    sans superadmin qui entre, personne n'ouvre un compte ni n'émet un lien
    depuis le web. La table absente en compte zéro."""
    condition = "`actif`=1 AND `mdp` LIKE %s" % _ph(dialect)
    if superadmin:
        condition += " AND `superadmin`=1"
    try:
        row = _exec(conn_factory, "SELECT COUNT(*) AS `n` FROM %s WHERE %s"
                    % (_t("comptes", meta_db, dialect), condition), (PREFIXE_HACHAGE + "%",),
                    fetch="one")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return 0
        raise
    return int((row or {}).get("n") or 0)


class PremierCompteRefuse(Exception):
    """Le premier compte existe déjà (409) : il ne se crée qu'une fois, sur
    une base qui n'en a aucun. Pas une ValueError : celle-là dit un champ
    refusé (400). `message` est la phrase que lit la personne."""

    statut = 409

    def __init__(self, message=None):
        self.message = message or _PREMIER_DEJA
        super().__init__(self.message)


# Ce que lit la personne qui crée le premier compte — au vouvoiement, chacun
# avec son « à faire » : c'est l'écran « Créer le premier compte » du cockpit.
_PREMIER_DEJA = ("un compte existe déjà : le premier ne se crée qu'une fois — à faire : "
                 "connectez-vous ; si vous avez oublié votre mot de passe, demandez un nouveau "
                 "lien à la personne qui administre les comptes")
_PREMIER_MDP_COURT = ("mot de passe trop court : %d caractères au moins — à faire : choisissez-en "
                      "un plus long" % MDP_MIN)
_PREMIER_EMAIL = ("email invalide — à faire : saisissez une adresse complète "
                  "(prenom@exemple.fr)")
_PREMIER_SANS_PROFIL = ("aucun profil déclaré dans %s (`profils`) : chaque compte a besoin d'un "
                        "profil — à faire : demandez à la personne qui maintient l'installation de "
                        "déclarer un profil de lecture, puis réessayez" % db_core.FICHIER)
# Deux créations du premier compte dans ce processus ne se croisent pas :
# l'INSERT conditionnel tranche entre processus, ce verrou entre les fils du
# serveur — sous un isolement « read committed », deux INSERT … WHERE NOT
# EXISTS simultanés passeraient tous les deux.
_premier_verrou = threading.Lock()


def _juger_premier(email, mdp, profil=None, root=None, profils=None):
    """Ce que le premier compte demande, jugé AVANT d'écrire → `(email,
    profil, hachage)` ; ValueError (400, au vouvoiement) sinon : l'email, le
    profil — celui demandé s'il est déclaré, sinon le premier de
    `.doctrine.json` —, le mot de passe (`hacher` : `MDP_MIN` caractères)."""
    try:
        e = _email(email)
    except ValueError:
        raise ValueError(_PREMIER_EMAIL) from None
    declares = profils if profils is not None else db_core.profils(root)
    if not declares:
        raise ValueError(_PREMIER_SANS_PROFIL)
    p = (profil or "").strip() if isinstance(profil, str) else ""
    p = _profil_valide(p, root, declares) if p else next(iter(declares))
    try:
        hache = hacher(mdp)
    except ValueError:
        raise ValueError(_PREMIER_MDP_COURT) from None
    return e, p, hache


def _inserer_premier(conn_factory, e, p, hache, meta_db=None, dialect="mysql", now=None):
    """UN INSERT conditionnel (`… WHERE NOT EXISTS (SELECT 1 FROM comptes)`)
    dont on exige qu'il touche une ligne : de deux créations simultanées,
    une seule passe — pas `creer`, qui lit puis insère. Un doublon ou un
    verrou mort (deux INSERT croisés sous MySQL) se relit : un compte
    existe, c'est un refus (`PremierCompteRefuse`) ; sinon, l'erreur
    remonte."""
    t = _t("comptes", meta_db, dialect)
    ph = _ph(dialect)
    # Les valeurs dans une table dérivée : la forme que MySQL et sqlite
    # acceptent l'une et l'autre pour un INSERT … SELECT conditionnel.
    sql = ("INSERT INTO %s (`email`,`mdp`,`profil`,`superadmin`,`actif`,`cree_le`) "
           "SELECT * FROM (SELECT %s AS `email`, %s AS `mdp`, %s AS `profil`, 1 AS `superadmin`, "
           "1 AS `actif`, %s AS `cree_le`) AS `neuf` WHERE NOT EXISTS (SELECT 1 FROM %s AS `deja`)"
           % (t, ph, ph, ph, ph, t))
    with _premier_verrou:
        try:
            n = _exec(conn_factory, sql, (e, hache, p, _dt(now or datetime.now())), fetch="n")
        except Exception:
            if nombre(conn_factory, meta_db, dialect) > 0:
                raise PremierCompteRefuse() from None
            raise
    if n != 1:
        raise PremierCompteRefuse()
    return public(trouver(conn_factory, e, meta_db, dialect))


def creer_premier(conn_factory, email, mdp, profil=None, meta_db=None, dialect="mysql",
                  root=None, profils=None, now=None):
    """Le PREMIER compte de l'instance → son dict public : un superadmin
    ouvert, avec le mot de passe que la personne choisit elle-même. Il ne
    naît que sur une base qui n'a AUCUN compte (`PremierCompteRefuse`, 409,
    sinon). Sans code : le socle n'expose cette création qu'au poste de
    l'installation ; sur le cockpit en ligne, elle passe par le lien
    d'ouverture (`creer_premier_par_ouverture`).

    Tout se juge AVANT d'écrire (`_juger_premier` : ValueError, 400, au
    vouvoiement), puis UN INSERT conditionnel (`_inserer_premier`)."""
    e, p, hache = _juger_premier(email, mdp, profil, root, profils)
    return _inserer_premier(conn_factory, e, p, hache, meta_db, dialect, now)


def trouver(conn_factory, email, meta_db=None, dialect="mysql"):
    return _exec(conn_factory, "SELECT * FROM %s WHERE `email`=%s"
                 % (_t("comptes", meta_db, dialect), _ph(dialect)),
                 ((email or "").strip().lower(),), fetch="one")


def par_id(conn_factory, compte_id, meta_db=None, dialect="mysql"):
    return _exec(conn_factory, "SELECT * FROM %s WHERE `id`=%s"
                 % (_t("comptes", meta_db, dialect), _ph(dialect)), (int(compte_id),), fetch="one")


def lister(conn_factory, meta_db=None, dialect="mysql", now=None):
    """Les comptes, pour l'administration : le dict public, plus `actif`,
    les dates, `en_attente` (ouvert et sans mot de passe, `MDP_EN_ATTENTE` :
    son lien pas encore suivi ; un compte fermé est fermé, pas en attente),
    `entre` (il peut entrer : le critère de `nombre_entrants`, que
    `core.sync migrated` et `verifier premier_compte` lisent),
    `lien_expire_le` (l'échéance du lien d'activation qui court, ou None),
    `technique` (un compte technique : hors du décompte des personnes,
    `decompte`), `responsable_bi` (il fait évoluer la BI, `responsables_bi`),
    `prenom`/`nom` (None sans identité posée) et
    `dernier_acces` — le plus
    récent de son entrée (`noter_acces` : un mot de passe, un lien suivi,
    le premier compte) et du dernier usage de ses jetons (une session, une
    clé, une connexion Claude, à l'heure près : le glissement) ; None s'il
    n'est jamais entré. Jamais le hachage — et `public()` n'en dit pas
    plus : l'état d'un compte regarde ceux qui l'administrent."""
    rows = _exec(conn_factory, "SELECT * FROM %s ORDER BY `email`" % _t("comptes", meta_db, dialect),
                 fetch="all")
    liens = _liens_courants(conn_factory, meta_db, dialect, now) if rows else {}
    usages = _derniers_usages(conn_factory, meta_db, dialect) if rows else {}
    # Le prénom et le nom, lus en une requête : None sans identité posée.
    noms = identites(conn_factory, [r["id"] for r in rows], meta_db, dialect) if rows else {}
    marques = techniques(conn_factory, meta_db, dialect) if rows else set()
    bi = responsables_bi(conn_factory, meta_db, dialect) if rows else set()
    vide = {"prenom": None, "nom": None}
    return [dict(public(r), actif=bool(r.get("actif")), cree_le=str(r.get("cree_le") or "")[:16],
                 dernier_acces=_dernier_acces(r, usages.get(int(r["id"]))),
                 en_attente=bool(r.get("actif")) and r.get("mdp") == MDP_EN_ATTENTE,
                 entre=entre(r), lien_expire_le=liens.get(int(r["id"])),
                 technique=int(r["id"]) in marques,
                 responsable_bi=int(r["id"]) in bi,
                 **noms.get(int(r["id"]), vide)) for r in rows]


def _derniers_usages(conn_factory, meta_db=None, dialect="mysql"):
    """{compte_id: le plus récent `dernier_usage` de ses jetons}. Une
    lecture : la table absente n'en a aucun, et ne se crée pas ici."""
    try:
        rows = _exec(conn_factory,
                     "SELECT `compte_id`, MAX(`dernier_usage`) AS `d` FROM %s GROUP BY `compte_id`"
                     % _t("jetons", meta_db, dialect), fetch="all")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return {}
        raise
    return {int(r["compte_id"]): r.get("d") for r in rows if r.get("d") is not None}


def _dernier_acces(compte, usage):
    """« AAAA-MM-JJ HH:MM » : le plus récent de l'entrée notée sur le compte
    et du dernier usage de ses jetons — ou None. Un compte connecté en ce
    moment ne se lit pas « jamais », même si sa session s'est ouverte
    par un lien ou par le premier compte."""
    dates = [d for d in (_lire_dt(compte.get("dernier_acces")) if compte.get("dernier_acces") else None,
                         _lire_dt(usage) if usage else None) if d is not None]
    return _dt(max(dates))[:16] if dates else None


def noter_acces(conn_factory, compte_id, meta_db=None, dialect="mysql", now=None):
    """Le compte vient d'entrer : `dernier_acces` prend l'heure. Le socle
    l'écrit à TOUTE ouverture de session — le mot de passe, le lien
    d'activation suivi, le premier compte —, pas seulement après
    `authentifier`. Au mieux : l'imputabilité vit au journal, une base qui
    refuse cette écriture ne ferme pas la session."""
    try:
        ph = _ph(dialect)
        _exec(conn_factory, "UPDATE %s SET `dernier_acces`=%s WHERE `id`=%s"
              % (_t("comptes", meta_db, dialect), ph, ph), (_dt(now or datetime.now()), int(compte_id)))
        return True
    except Exception:  # noqa: BLE001 — une date d'accès manquée ne ferme pas la porte
        return False


# ── l'identité : le prénom et le nom ────────────────────────────────────────
# Ce que la personne dit d'elle — le cockpit l'affiche (le menu, « Mon
# compte », l'administration) ; rien ne s'y décide : ni la porte, ni les
# droits, ni le journal ne la lisent. Elle se lit À PART (`identite`,
# `identites`), jamais dans `resoudre()` ni `par_id()`, qui tournent à
# chaque requête.

IDENTITE_MAX = 80             # les colonnes `prenom` et `nom`
# Aucun de ces signes n'est utile à un nom, et un nom voyage jusqu'à une
# page, un journal, une liste d'administration : chevrons, guillemets
# droits, apostrophe droite, accent grave, barre oblique inverse — défense
# en profondeur, comme pour l'email (le front échappe déjà ce qu'il
# affiche). L'apostrophe d'un nom s'écrit ’ (le cockpit la convertit).
_IDENTITE_INTERDITS = frozenset("<>\"'`\\")
# Les caractères de contrôle, de format (les invisibles, les inversions de
# sens d'écriture) et de séparation de ligne : un nom tient sur une ligne,
# et se lit tel qu'il s'écrit.
_IDENTITE_CATEGORIES_REFUSEES = ("Cc", "Cf", "Cs", "Zl", "Zp")


class _Garder(object):
    """La valeur par défaut de `poser_identite` : le champ ne change pas
    (une clé absente du corps). Distincte de None et de "", qui l'effacent."""

    def __repr__(self):
        return "GARDER"


GARDER = _Garder()


def _champ_identite(valeur, quoi):
    """Un prénom ou un nom tel qu'il se range : le texte sans blancs autour,
    ou None (vide : le champ s'efface). ValueError au vouvoiement — c'est la
    personne qui lit le refus, dans « Mon compte »."""
    if valeur is None:
        return None
    if not isinstance(valeur, str):
        raise ValueError("%s : du texte est attendu — à faire : saisissez-le en lettres, ou "
                         "laissez-le vide" % quoi)
    t = valeur.strip()
    if not t:
        return None
    if len(t) > IDENTITE_MAX:
        raise ValueError("%s : %d caractères au plus — à faire : raccourcissez-le"
                         % (quoi, IDENTITE_MAX))
    if any(unicodedata.category(c) in _IDENTITE_CATEGORIES_REFUSEES for c in t):
        raise ValueError("%s : un caractère invisible ou de contrôle (retour à la ligne, "
                         "tabulation…) — à faire : retirez-le, un nom tient sur une ligne" % quoi)
    if any(c in _IDENTITE_INTERDITS for c in t):
        raise ValueError("%s : ni chevrons, ni guillemets droits, ni apostrophe droite, ni accent "
                         "grave, ni barre oblique inverse — à faire : retirez-les ; l'apostrophe "
                         "d'un nom s'écrit ’" % quoi)
    return t


def juger_identite(prenom=GARDER, nom=GARDER):
    """→ {"prenom"?, "nom"?} : les seuls champs donnés, tels qu'ils se
    rangeront (`_champ_identite` : None pour un vide). ValueError au premier
    refusé — rien n'est écrit : l'appelant juge AVANT d'écrire quoi que ce
    soit d'autre (`PUT /api/comptes/{id}` change aussi un profil)."""
    champs = {}
    if prenom is not GARDER:
        champs["prenom"] = _champ_identite(prenom, "prénom")
    if nom is not GARDER:
        champs["nom"] = _champ_identite(nom, "nom")
    return champs


def identites(conn_factory, ids, meta_db=None, dialect="mysql"):
    """{compte_id: {"prenom", "nom"}} des comptes `ids` qui ont posé leur
    identité — en une requête par lot de 500 (les listes d'administration).
    Un compte sans ligne n'y est pas. La table absente n'en a aucune : rien
    n'y a encore été écrit, et la lecture ne la crée pas."""
    lus = sorted({int(i) for i in ids if i is not None})
    out = {}
    ph = _ph(dialect)
    t = _t("comptes_identite", meta_db, dialect)
    for debut in range(0, len(lus), 500):
        lot = lus[debut:debut + 500]
        try:
            rows = _exec(conn_factory, "SELECT `compte_id`, `prenom`, `nom` FROM %s WHERE `compte_id` "
                         "IN (%s)" % (t, ", ".join([ph] * len(lot))), tuple(lot), fetch="all")
        except Exception as e:  # noqa: BLE001
            if _table_absente(e):
                return {}
            raise
        for r in rows:
            out[int(r["compte_id"])] = {"prenom": r.get("prenom") or None,
                                        "nom": r.get("nom") or None}
    return out


def identite(conn_factory, compte_id, meta_db=None, dialect="mysql"):
    """{"prenom", "nom"} d'un compte — None l'un et l'autre s'il n'en a
    posé aucun."""
    return identites(conn_factory, [compte_id], meta_db, dialect).get(int(compte_id)) \
        or {"prenom": None, "nom": None}


def poser_identite(conn_factory, compte_id, prenom=GARDER, nom=GARDER, meta_db=None,
                   dialect="mysql", now=None):
    """Pose le prénom et/ou le nom d'un compte → {"prenom", "nom"} relus.
    `GARDER` (le défaut) : le champ ne change pas ; None ou "" (après
    `strip`) : il s'efface (NULL). Tout se juge AVANT d'écrire
    (`_champ_identite` : 80 caractères au plus, ni contrôle ni invisible, ni
    `<>"'` ni accent grave ni barre oblique inverse — ValueError, au
    vouvoiement). Puis UN upsert, qui ne touche que les champs donnés : une
    requête qui ne pose que le prénom n'efface pas le nom qu'une autre vient
    d'écrire. MySQL : `ON DUPLICATE KEY UPDATE` (traduit en démonstration) ;
    sqlite : `ON CONFLICT … DO UPDATE` — jamais « UPDATE puis INSERT si 0 » :
    MySQL compte les lignes CHANGÉES, et un UPDATE aux mêmes valeurs y rend
    0 (le doublon de clé suivrait)."""
    champs = juger_identite(prenom, nom)
    if not champs:
        return identite(conn_factory, compte_id, meta_db, dialect)
    t = _t("comptes_identite", meta_db, dialect)
    maj = [c for c in ("prenom", "nom") if c in champs] + ["maj_le"]
    if dialect == "sqlite":
        sql = ("INSERT INTO %s (`compte_id`, `prenom`, `nom`, `maj_le`) VALUES (?, ?, ?, ?) "
               "ON CONFLICT (`compte_id`) DO UPDATE SET %s"
               % (t, ", ".join("`%s`=excluded.`%s`" % (c, c) for c in maj)))
    else:
        sql = ("INSERT INTO %s (`compte_id`, `prenom`, `nom`, `maj_le`) VALUES (%%s, %%s, %%s, %%s) "
               "ON DUPLICATE KEY UPDATE %s"
               % (t, ", ".join("`%s`=VALUES(`%s`)" % (c, c) for c in maj)))
    _exec(conn_factory, sql, (int(compte_id), champs.get("prenom"), champs.get("nom"),
                              _dt(now or datetime.now())))
    return identite(conn_factory, compte_id, meta_db, dialect)


# ── les comptes techniques, et le décompte ─────────────────────────────────
# Ce que l'abonnement compte : les PERSONNES — un compte qui peut entrer
# (`entre` : ouvert, avec le mot de passe que la personne a choisi) et qui
# n'est pas marqué technique. Ni un compte en attente de son lien, ni un
# compte fermé ; ni une clé d'API, ni une connexion Claude, ni un
# connecteur : ce sont des jetons, pas des comptes. Le décompte ne porte
# que deux entiers — jamais un nom, jamais un e-mail.

def techniques(conn_factory, meta_db=None, dialect="mysql"):
    """L'ensemble des identifiants des comptes marqués techniques. La table
    absente n'en a aucun : rien n'y a encore été écrit, et la lecture ne la
    crée pas."""
    try:
        rows = _exec(conn_factory, "SELECT `compte_id` FROM %s WHERE `technique`=1"
                     % _t("comptes_technique", meta_db, dialect), fetch="all")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return set()
        raise
    return {int(r["compte_id"]) for r in rows}


def _marquer(conn_factory, table, colonne, compte_id, valeur, par, dialect, now):
    """UN upsert d'une marque booléenne d'un compte dans `table` (l'adresse
    composée de `comptes_technique` ou de `comptes_bi`) : MySQL `ON DUPLICATE
    KEY UPDATE`, sqlite `ON CONFLICT … DO UPDATE`. `par` : le compte qui le
    décide (son identifiant, jamais son e-mail)."""
    noms = (table, colonne) + (_ph(dialect),) * 4
    if dialect == "sqlite":
        fin = ("ON CONFLICT (`compte_id`) DO UPDATE SET `%s`=excluded.`%s`, "
               "`maj_le`=excluded.`maj_le`, `maj_par`=excluded.`maj_par`" % (colonne, colonne))
    else:
        fin = ("ON DUPLICATE KEY UPDATE `%s`=VALUES(`%s`), `maj_le`=VALUES(`maj_le`), "
               "`maj_par`=VALUES(`maj_par`)" % (colonne, colonne))
    _exec(conn_factory, "INSERT INTO %s (`compte_id`, `%s`, `maj_le`, `maj_par`) VALUES "
                        "(%s, %s, %s, %s) " % noms + fin,
          (int(compte_id), 1 if valeur else 0, _dt(now or datetime.now()),
           None if par is None else int(par)))


def poser_technique(conn_factory, compte_id, technique, par=None, meta_db=None, dialect="mysql",
                    now=None):
    """Marque le compte technique (`technique` vrai), ou le rend à une
    personne → le booléen relu (`_marquer`)."""
    _marquer(conn_factory, _t("comptes_technique", meta_db, dialect), "technique", compte_id,
             technique, par, dialect, now)
    return int(compte_id) in techniques(conn_factory, meta_db, dialect)


# ── le responsable de la BI ────────────────────────────────────────────────
# Deux trousseaux : les clés techniques restent à qui installe ; faire
# évoluer la BI est un droit à part, qu'un superadmin donne et retire. Tant
# qu'aucun compte ne le tient, un superadmin tient ce rôle : le premier
# jour, la personne qui a installé — la règle du circuit
# (`circuit_core.decideurs`).

def responsables_bi(conn_factory, meta_db=None, dialect="mysql"):
    """L'ensemble des identifiants des comptes marqués responsables de la BI,
    ouverts ou fermés. La table absente n'en a aucun : rien n'y a encore été
    écrit, et la lecture ne la crée pas."""
    try:
        rows = _exec(conn_factory, "SELECT `compte_id` FROM %s WHERE `responsable`=1"
                     % _t("comptes_bi", meta_db, dialect), fetch="all")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return set()
        raise
    return {int(r["compte_id"]) for r in rows}


def poser_responsable_bi(conn_factory, compte_id, responsable, par=None, meta_db=None,
                         dialect="mysql", now=None):
    """Donne au compte le rôle de responsable de la BI (`responsable` vrai),
    ou le lui retire → le booléen relu (`_marquer`). Retiré, il n'écrit plus ;
    ce qu'il a écrit reste, signé de lui."""
    _marquer(conn_factory, _t("comptes_bi", meta_db, dialect), "responsable", compte_id,
             responsable, par, dialect, now)
    return int(compte_id) in responsables_bi(conn_factory, meta_db, dialect)


def tient_la_bi(conn_factory, compte, meta_db=None, dialect="mysql"):
    """Ce compte fait-il évoluer la BI ? Il le peut s'il est ouvert et marqué
    responsable de la BI ; et, tant qu'aucun compte marqué ne peut ENTRER
    (`entre` : ouvert, son mot de passe choisi), s'il est superadmin. LA
    lecture de ce droit : chaque écriture la rejoue, sur la ligne de `comptes`
    relue par l'appelant (`actif`, `superadmin`). Une base qui ne répond pas
    lève : un droit qu'on ne sait pas lire ne s'accorde pas."""
    if not isinstance(compte, dict) or not compte.get("actif") or compte.get("id") is None:
        return False
    marques = responsables_bi(conn_factory, meta_db, dialect)
    if int(compte["id"]) in marques:
        return True
    if not compte.get("superadmin"):
        return False
    return not (marques and marques & _entrants(conn_factory, meta_db, dialect))


def tenaient_la_bi(conn_factory, compte_ids, meta_db=None, dialect="mysql"):
    """Parmi ces comptes, ceux dont un tableau officiel engage encore toute
    l'entreprise (`tableaux_core.verifier`) : ouverts, et responsables de la
    BI ou superadmins. Un superadmin y reste une fois un responsable nommé :
    le nommer ne suspend pas ce que l'autre a rendu officiel."""
    ids = sorted({int(c) for c in compte_ids or () if c is not None})
    if not ids:
        return set()
    marques = responsables_bi(conn_factory, meta_db, dialect)
    ph = _ph(dialect)
    try:
        rows = _exec(conn_factory, "SELECT `id`, `superadmin` FROM %s WHERE `actif`=1 AND `id` IN "
                     "(%s)" % (_t("comptes", meta_db, dialect), ", ".join([ph] * len(ids))),
                     tuple(ids), fetch="all")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return set()
        raise
    return {int(r["id"]) for r in rows if r["superadmin"] or int(r["id"]) in marques}


def _entrants(conn_factory, meta_db=None, dialect="mysql"):
    """Les identifiants des comptes qui peuvent ENTRER (`entre`), en une
    lecture. La table des comptes absente n'en a aucun."""
    try:
        rows = _exec(conn_factory, "SELECT `id` FROM %s WHERE `actif`=1 AND `mdp` LIKE %s"
                     % (_t("comptes", meta_db, dialect), _ph(dialect)), (PREFIXE_HACHAGE + "%",),
                     fetch="all")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return set()
        raise
    return {int(r["id"]) for r in rows}


def decompte(conn_factory, meta_db=None, dialect="mysql"):
    """→ `{"personnes", "techniques"}` : deux entiers, pris parmi les
    comptes qui peuvent ENTRER (le critère de `nombre_entrants`). Un compte
    marqué technique compte dans `techniques`, tout autre dans `personnes`.
    La table des comptes absente : zéro et zéro — rien n'y a encore été
    écrit."""
    entrants = _entrants(conn_factory, meta_db, dialect)
    marques = techniques(conn_factory, meta_db, dialect) & entrants if entrants else set()
    return {"personnes": len(entrants) - len(marques), "techniques": len(marques)}


def nom_affiche(compte, ident=None):
    """« Prénom Nom » — l'un des deux s'il est seul —, sinon l'email : ce
    que le cockpit écrit pour nommer un compte."""
    ident = ident or {}
    nom = " ".join(x for x in (ident.get("prenom"), ident.get("nom")) if x)
    return nom or (compte or {}).get("email") or ""


def profil_label(profil, root=None, profils=None):
    """Le libellé que `.doctrine.json` déclare pour ce profil, sinon sa clé
    — un profil retiré de la déclaration garde au moins son nom."""
    declares = profils if profils is not None else db_core.profils(root)
    p = declares.get(profil) if isinstance(declares, dict) else None
    label = p.get("label") if isinstance(p, dict) else None
    return label if isinstance(label, str) and label.strip() else (profil or "")


def presente(compte, ident=None, root=None, profils=None):
    """Le compte tel que le cockpit le présente : `public()` (jamais le
    hachage), plus `prenom`, `nom`, `nom_affiche` et `profil_label`. None
    sans compte. `ident` : son identité, lue à part (`identite`)."""
    p = public(compte)
    if p is None:
        return None
    ident = ident or {}
    return dict(p, prenom=ident.get("prenom"), nom=ident.get("nom"),
                nom_affiche=nom_affiche(compte, ident),
                profil_label=profil_label(p.get("profil"), root, profils))


def modifier(conn_factory, compte_id, profil=None, superadmin=None, actif=None, meta_db=None,
             dialect="mysql", root=None, profils=None, now=None):
    """Change ce qui est donné, et seulement ça. Désactiver un compte lui
    retire aussi son mot de passe — `MDP_EN_ATTENTE`, posé dans le MÊME
    UPDATE que la fermeture —, puis révoque tous ses jetons et annule ses
    liens (`revoquer_tous`) : un compte fermé ne garde aucune porte ouverte.
    Rouvert (`actif=True` sur un compte fermé), il est donc EN ATTENTE :
    aucun ancien mot de passe — celui d'un intrus qui aurait suivi un lien
    détourné compris — ne l'ouvre, et son prochain lien est un premier lien
    (`LIEN_JOURS`). La réouverture refait la sentinelle et les révocations :
    rien de posé avant elle ne survit. Rouvrir un compte ouvert ne change
    rien."""
    champs, vals = [], []
    # Tout ce qui n'est pas « ouvert » ferme (False, 0) — et ferme TOUT.
    ferme = actif is not None and not actif
    rouvre = False
    if actif is not None and not ferme:
        avant = par_id(conn_factory, compte_id, meta_db, dialect)
        rouvre = bool(avant) and not avant.get("actif")
    if profil is not None:
        champs.append("`profil`=%s"); vals.append(_profil_valide(profil, root, profils))
    if superadmin is not None:
        champs.append("`superadmin`=%s"); vals.append(1 if superadmin else 0)
    if actif is not None:
        champs.append("`actif`=%s"); vals.append(0 if ferme else 1)
    if ferme or rouvre:
        champs.append("`mdp`=%s"); vals.append(MDP_EN_ATTENTE)
    if not champs:
        return par_id(conn_factory, compte_id, meta_db, dialect) is not None
    champs.append("`modifie_le`=%s"); vals.append(_dt(now or datetime.now()))
    ph = _ph(dialect)
    sql = "UPDATE %s SET %s WHERE `id`=%s" % (
        _t("comptes", meta_db, dialect), ", ".join(c % ph for c in champs), ph)
    _exec(conn_factory, sql, tuple(vals) + (int(compte_id),))
    if ferme or rouvre:
        revoquer_tous(conn_factory, compte_id, meta_db, dialect, now=now)
    return par_id(conn_factory, compte_id, meta_db, dialect) is not None


# Un mot de passe ne se pose que sur un compte OUVERT (`_poser_mdp`).
_MDP_COMPTE_FERME = ("compte fermé : impossible de lui donner un mot de passe — à faire : le "
                     "rouvrir d'abord (case « Actif », ou `activer --email`), puis créer un lien "
                     "pour lui")


def changer_mdp(conn_factory, compte_id, mdp, meta_db=None, dialect="mysql", now=None,
                revoquer_sessions=True, sauf=None):
    """Un nouveau mot de passe ferme les sessions ouvertes (les clés d'API
    restent : elles ne dérivent pas du mot de passe) — sauf `sauf`, la
    session de celui qui vient de le changer lui-même. Il annule aussi les
    liens d'activation qui courent : un vieux lien ne le remplace plus.
    ValueError : court, ou compte fermé (`_poser_mdp` : sur un compte
    ouvert seulement)."""
    if not _poser_mdp(conn_factory, compte_id, hacher(mdp), meta_db, dialect, now,
                      revoquer_sessions=revoquer_sessions, sauf=sauf):
        raise ValueError(_MDP_COMPTE_FERME)


def _poser_mdp(conn_factory, compte_id, hache, meta_db=None, dialect="mysql", now=None,
               revoquer_sessions=True, sauf=None, tout_revoquer=False):
    """Le geste commun de `changer_mdp` et de `activer_par_lien` : `hache`
    est déjà calculé — et validé — par l'appelant, AVANT toute écriture.
    → vrai si le mot de passe est posé. `tout_revoquer` (l'activation par
    lien) : TOUS les jetons du compte se révoquent, clés d'API comprises
    (`revoquer_tous`) ; sinon, avec `revoquer_sessions`, les sessions et les
    connexions OAuth seulement.

    Sur un compte OUVERT seulement : `actif`=1 est dans le WHERE de
    l'UPDATE. Une requête en vol pendant la fermeture ne rend pas au compte
    le mot de passe que la fermeture vient de lui retirer (`modifier`) :
    elle ne touche aucune ligne, rien ne se pose, rien ne suit (False). Le
    hachage, salé au hasard, change toujours : une ligne comptée dit la
    pose, même sous MySQL (lignes CHANGÉES)."""
    ph = _ph(dialect)
    pose = _exec(conn_factory, "UPDATE %s SET `mdp`=%s, `modifie_le`=%s WHERE `id`=%s AND "
                 "`actif`=1" % (_t("comptes", meta_db, dialect), ph, ph, ph),
                 (hache, _dt(now or datetime.now()), int(compte_id)), fetch="n")
    if pose != 1:
        return False
    if tout_revoquer:
        # Les liens qui couraient s'annulent avec (`revoquer_tous`).
        revoquer_tous(conn_factory, compte_id, meta_db, dialect, now=now)
        return True
    if revoquer_sessions:
        # Les sessions ET les connexions OAuth (obtenues avec ce mot de
        # passe) ; les clés d'API restent.
        sql = ("UPDATE %s SET `revoque_le`=%s WHERE `compte_id`=%s AND `nature` IN (%s,%s) "
               "AND `revoque_le` IS NULL" % (_t("jetons", meta_db, dialect), ph, ph, ph, ph))
        params = [_dt(now or datetime.now()), int(compte_id), "session", "oauth"]
        if sauf is not None:
            sql += " AND `id`<>%s" % ph
            params.append(int(sauf))
        _exec(conn_factory, sql, tuple(params))
    _annuler_liens(conn_factory, compte_id, meta_db, dialect, now)
    return True


_ESSAIS_MAX_ENTREES = 10000


def _essai(email, ok, now):
    """Le compteur d'essais (`_cle_essai`) : ESSAIS_MAX ratés dans FENETRE_S →
    refus jusqu'à la fin de la fenêtre. Un succès remet à zéro. La table
    se borne : des emails arbitraires ne la font pas grossir sans fin, et
    n'en chassent que les moins essayés."""
    ts = (now or datetime.now()).timestamp()
    with _essais_guard:
        if len(_essais) >= _ESSAIS_MAX_ENTREES:
            for e in [e for e, (_, d) in _essais.items() if ts - d > FENETRE_S]:
                _essais.pop(e, None)
            if len(_essais) >= _ESSAIS_MAX_ENTREES and email not in _essais:
                _essais.pop(min(_essais, key=_essais.get), None)
        n, depuis = _essais.get(email, (0, ts))
        if ts - depuis > FENETRE_S:
            n, depuis = 0, ts
        if ok:
            _essais.pop(email, None)
            return True
        _essais[email] = (min(n + 1, ESSAIS_MAX), depuis)
        return n < ESSAIS_MAX


def trop_d_essais(email, now=None):
    ts = (now or datetime.now()).timestamp()
    with _essais_guard:
        n, depuis = _essais.get(_cle_essai(email), (0, ts))
        return n >= ESSAIS_MAX and ts - depuis <= FENETRE_S


def _eprouver(qui, mdp, hache, now):
    """`mdp` est-il celui que `hache` retient ? True ou False ; None, sans
    rien calculer, quand les essais de `qui` sont épuisés. L'essai se compte
    AVANT le calcul : cent essais envoyés au même instant n'en valent que
    `ESSAIS_MAX`. Sans place pour calculer (`TropDeConnexions`), il est rendu.

    Sans hachage lisible, le calcul a lieu quand même : le temps de réponse
    ne dit ni si l'email existe, ni si le compte attend encore son mot de
    passe (la sentinelle se refuserait sans calcul)."""
    if not _essai(qui, False, now):
        return None
    lisible = _scrypt_lisible(hache)
    try:
        ok = verifier_mdp(mdp, hache if lisible else _HACHE_TEMOIN) and lisible
    except TropDeConnexions:
        with _essais_guard:
            n, depuis = _essais.pop(qui, (0, 0))
            if n > 1:
                _essais[qui] = (n - 1, depuis)
        raise
    if ok:
        _essai(qui, True, now)
    return ok


def authentifier(conn_factory, email, mdp, meta_db=None, dialect="mysql", now=None):
    """Le compte si l'email et le mot de passe tiennent et que le compte est
    actif ; None sinon — sans dire lequel des deux manque. Trop d'essais :
    None aussi, même avec le bon mot de passe.

    L'email tapé est celui du compte au signe près, quoi que la base
    confonde : les essais se comptent ainsi sous une seule écriture."""
    e = _cle_essai(email)
    if trop_d_essais(e, now):
        return None
    compte = trouver(conn_factory, e, meta_db, dialect)
    if compte and _cle_essai(compte.get("email")) != e:
        compte = None
    if not _eprouver(e, mdp, compte.get("mdp") if compte and compte.get("actif") else None, now):
        return None
    ph = _ph(dialect)
    _exec(conn_factory, "UPDATE %s SET `dernier_acces`=%s WHERE `id`=%s"
          % (_t("comptes", meta_db, dialect), ph, ph), (_dt(now or datetime.now()), compte["id"]))
    return compte


def confirmer_mdp(conn_factory, compte_id, mdp, meta_db=None, dialect="mysql", now=None):
    """La personne connectée prouve qu'elle est là : son mot de passe,
    re-saisi avant un geste à fort impact (créer, modifier ou supprimer un
    profil de droits — un utilisateur SQL et ses GRANT). Une session volée
    ne suffit pas ; un clic glissé non plus.

    → True s'il tient ; False sinon (un compte fermé ou en attente aussi,
    au même coût de calcul) ; None quand les essais sont épuisés — sans
    vérifier, même le bon. Les essais se comptent sous le numéro du compte
    (`ESSAIS_MAX` sur `FENETRE_S`), et un succès les remet à zéro : un
    inconnu qui se trompe exprès sur son email ne l'arrête pas. Rien ne
    s'écrit : ni `dernier_acces`, ni jeton."""
    compte = par_id(conn_factory, compte_id, meta_db, dialect)
    if not compte:
        return False
    return _eprouver(int(compte["id"]), mdp, compte.get("mdp") if compte.get("actif") else None,
                     now)


# ── les jetons ──────────────────────────────────────────────────────────────

def _empreinte(clair):
    return hashlib.sha256((clair or "").encode("utf-8")).hexdigest()


def emettre_jeton(conn_factory, compte_id, nature="session", client=None, meta_db=None,
                  dialect="mysql", now=None, jours=SESSION_JOURS):
    """→ (jeton en clair, ligne). Le clair n'est rendu qu'ICI, une fois : la
    base ne garde que l'empreinte."""
    if nature not in NATURES:
        raise ValueError("nature de jeton inconnue : %r" % (nature,))
    now = now or datetime.now()
    clair = "dj1." + secrets.token_urlsafe(32)
    ph = _ph(dialect)
    jid = _exec(conn_factory,
                "INSERT INTO %s (`compte_id`,`empreinte`,`nature`,`client`,`cree_le`,"
                "`dernier_usage`,`expire_le`) VALUES (%s,%s,%s,%s,%s,%s,%s)"
                % ((_t("jetons", meta_db, dialect),) + (ph,) * 7),
                (int(compte_id), _empreinte(clair), nature, (client or "")[:120] or None,
                 _dt(now), _dt(now), _dt(now + timedelta(days=jours))), fetch="id")
    return clair, {"id": jid, "compte_id": int(compte_id), "nature": nature, "client": client,
                   "cree_le": _dt(now), "expire_le": _dt(now + timedelta(days=jours))}


def resoudre(conn_factory, clair, meta_db=None, dialect="mysql", now=None, jours=SESSION_JOURS,
             natures=None):
    """→ (compte, jeton) pour un jeton vivant présenté par un compte actif,
    sinon None. Chaque usage repousse l'échéance (glissement), au plus une
    écriture par heure — sauf le premier, toujours écrit (`dernier_usage`
    distinct de `cree_le` : le jeton a servi). `natures` borne ce qu'une porte accepte : un
    refresh token OAuth n'est pas une clé d'API, une session de navigateur
    n'est pas un bearer."""
    if not clair or not str(clair).startswith("dj1."):
        return None
    now = now or datetime.now()
    ph = _ph(dialect)
    jeton = _exec(conn_factory, "SELECT * FROM %s WHERE `empreinte`=%s"
                  % (_t("jetons", meta_db, dialect), ph), (_empreinte(clair),), fetch="one")
    if not jeton or jeton.get("revoque_le"):
        return None
    if natures is not None and jeton.get("nature") not in natures:
        return None
    expire = _lire_dt(jeton.get("expire_le"))
    if expire is None or expire <= now:
        return None
    compte = par_id(conn_factory, jeton["compte_id"], meta_db, dialect)
    if not compte or not compte.get("actif"):
        return None
    dernier = _lire_dt(jeton.get("dernier_usage")) or datetime.min
    # Le premier usage s'écrit toujours (un jeton dont le dernier usage est
    # encore sa création n'a jamais servi : « jamais utilisée » doit rester
    # vrai) ; ensuite, au plus une écriture par heure.
    neuf = dernier <= (_lire_dt(jeton.get("cree_le")) or datetime.min)
    if neuf or (now - dernier).total_seconds() >= GLISSEMENT_S:
        _exec(conn_factory, "UPDATE %s SET `dernier_usage`=%s, `expire_le`=%s WHERE `id`=%s"
              % (_t("jetons", meta_db, dialect), ph, ph, ph),
              (_dt(now), _dt(now + timedelta(days=jours)), jeton["id"]))
    return compte, jeton


def jetons_de(conn_factory, compte_id, meta_db=None, dialect="mysql", vivants=False, courant=None,
              now=None):
    """Les jetons d'un compte, du plus récent au plus ancien : `{"id",
    "nature", "client", "cree_le", "dernier_usage", "expire_le",
    "revoque", "vivant", "utilise"}`. `utilise` : le jeton a servi depuis
    sa création (son premier usage s'écrit toujours, `resoudre`) — à la
    seconde près, ce que les dates à la minute ne disent pas. `vivant` : le jeton ouvre encore — ni révoqué ni
    échu, jugé à l'heure de CE serveur (`now`) : `expire_le` est une heure
    murale naïve, celle du serveur (souvent UTC dans un conteneur) ; un
    navigateur qui la comparerait à sa propre horloge prendrait, à l'est
    d'UTC, un jeton vivant pour un échu. `vivants` : ceux-là seulement
    (chaque connexion crée une session : sans ce filtre, la liste d'un
    compte s'allonge de toutes celles d'avant). `courant` : l'id du jeton de
    la requête — le sien porte `"courant": true` (« Cette session »), les
    autres `false` ; sans `courant`, la clé n'y est pas."""
    rows = _exec(conn_factory, "SELECT * FROM %s WHERE `compte_id`=%s ORDER BY `cree_le` DESC, `id` DESC"
                 % (_t("jetons", meta_db, dialect), _ph(dialect)), (int(compte_id),), fetch="all")
    maintenant = now or datetime.now()

    def vivant(r):
        return not r.get("revoque_le") and (_lire_dt(r.get("expire_le")) or datetime.min) > maintenant

    if vivants:
        rows = [r for r in rows if vivant(r)]
    # Le client d'une connexion OAuth s'enregistre « <client_id>|<nom> » (la
    # liaison au client) : la liste ne montre que le nom.
    out = [{"id": r["id"], "nature": r["nature"],
            "client": (r.get("client") or "").split("|", 1)[-1] or None,
            "cree_le": str(r.get("cree_le") or "")[:16],
            "dernier_usage": str(r.get("dernier_usage") or "")[:16] or None,
            "expire_le": str(r.get("expire_le") or "")[:16],
            "revoque": bool(r.get("revoque_le")), "vivant": vivant(r),
            "utilise": (_lire_dt(r.get("dernier_usage")) or datetime.min)
            > (_lire_dt(r.get("cree_le")) or datetime.min)} for r in rows]
    if courant is not None:
        for j in out:
            j["courant"] = str(j["id"]) == str(courant)
    return out


def revoquer(conn_factory, jeton_id, compte_id=None, meta_db=None, dialect="mysql", now=None):
    """Révoque UN jeton — celui d'un compte donné, si `compte_id` est posé
    (un compte ne révoque que les siens). Vrai si une ligne a changé."""
    ph = _ph(dialect)
    sql = "UPDATE %s SET `revoque_le`=%s WHERE `id`=%s AND `revoque_le` IS NULL" % (
        _t("jetons", meta_db, dialect), ph, ph)
    params = [_dt(now or datetime.now()), int(jeton_id)]
    if compte_id is not None:
        sql += " AND `compte_id`=%s" % ph
        params.append(int(compte_id))
    return _exec(conn_factory, sql, tuple(params), fetch="n") > 0


def revoquer_tous(conn_factory, compte_id, meta_db=None, dialect="mysql", now=None):
    """Tous les jetons d'un compte — et ses liens d'activation qui courent :
    fermer toutes ses portes n'en laisse pas une par où choisir un mot de
    passe."""
    ph = _ph(dialect)
    _exec(conn_factory, "UPDATE %s SET `revoque_le`=%s WHERE `compte_id`=%s AND `revoque_le` IS NULL"
          % (_t("jetons", meta_db, dialect), ph, ph), (_dt(now or datetime.now()), int(compte_id)))
    _annuler_liens(conn_factory, compte_id, meta_db, dialect, now)


# ── les liens d'activation ──────────────────────────────────────────────────

class LienInvalide(Exception):
    """Un lien d'activation qui ne mène à rien. `statut` est la réponse du
    socle — 404 : inconnu ou mal formé ; 410 : utilisé, remplacé ou annulé,
    expiré, ou son compte fermé — et `message` la phrase qui dit quoi
    faire. Pas une ValueError : celle-là dit un mot de passe refusé (400)."""

    def __init__(self, statut, message):
        super().__init__(message)
        self.statut = statut
        self.message = message


# Ce que lit la personne invitée — la page « Choisir votre mot de passe », et
# rien d'autre ne les montre : au VOUVOIEMENT, chacun avec son « à faire ».
_A_QUI_DEMANDER = "demandez un nouveau lien à la personne qui administre les comptes"
_LIEN_INCONNU = ("lien d'activation inconnu — à faire : vérifiez que l'adresse est complète "
                 "(le code jusqu'au bout), sinon %s" % _A_QUI_DEMANDER)
# Déjà utilisé : par elle, le plus souvent ; sinon, le lien a été détourné,
# et l'intrus a ouvert le compte. Fermer le compte révoque sur-le-champ ce
# qu'il y a créé — sessions, clés d'API — et le mot de passe qu'il y a
# choisi (`modifier`) : rouvert, le compte est EN ATTENTE, et seul le
# nouveau lien l'ouvre. Ce lien passe par un autre canal que le premier :
# celui-là a laissé fuir le code.
_LIEN_UTILISE = ("lien d'activation déjà utilisé — à faire : connectez-vous avec le mot de passe "
                 "choisi ; si vous l'avez oublié, %s ; si ce n'est pas vous qui avez utilisé ce "
                 "lien, prévenez tout de suite la personne qui administre les comptes : elle "
                 "fermera le compte, le rouvrira, et vous enverra un nouveau lien par un autre "
                 "moyen que le premier" % _A_QUI_DEMANDER)
_LIEN_ANNULE = ("lien d'activation remplacé par un plus récent, ou annulé — à faire : ouvrez le "
                "dernier lien reçu, sinon %s" % _A_QUI_DEMANDER)
_LIEN_EXPIRE = "lien d'activation expiré — à faire : %s" % _A_QUI_DEMANDER
_LIEN_COMPTE_FERME = ("compte fermé : ce lien ne marche plus — à faire : demandez à la personne "
                      "qui administre les comptes de rouvrir votre compte, puis de vous envoyer un "
                      "nouveau lien")
# Le refus d'un mot de passe court sur la page d'activation (400) : `hacher`
# parle à tous ses appelants, celui-ci à la personne, et lui dit que rien
# n'est perdu.
_MDP_COURT = ("mot de passe trop court : %d caractères au moins — à faire : choisissez-en un "
              "plus long ; ce lien reste valable" % MDP_MIN)


def _annuler_liens(conn_factory, compte_id, meta_db=None, dialect="mysql", now=None):
    """Les liens d'activation qui courent encore pour ce compte cessent de
    valoir (`annule_le`). Un lien déjà utilisé ou déjà échu garde ce qu'il
    est devenu. La table absente n'a rien à annuler : aucun lien n'a pu
    être émis avant qu'elle existe."""
    now = _dt(now or datetime.now())
    ph = _ph(dialect)
    try:
        _exec(conn_factory,
              "UPDATE %s SET `annule_le`=%s WHERE `compte_id`=%s AND `utilise_le` IS NULL "
              "AND `annule_le` IS NULL AND `expire_le` > %s"
              % (_t("comptes_liens", meta_db, dialect), ph, ph, ph),
              (now, int(compte_id), now))
    except Exception as e:  # noqa: BLE001
        if not _table_absente(e):
            raise


def _liens_courants(conn_factory, meta_db=None, dialect="mysql", now=None):
    """{compte_id: échéance « AAAA-MM-JJ HH:MM »} des liens d'activation qui
    courent. Une lecture : la table absente n'en a aucun, et ne se crée
    pas ici."""
    ph = _ph(dialect)
    try:
        rows = _exec(conn_factory,
                     "SELECT `compte_id`, MAX(`expire_le`) AS `expire_le` FROM %s "
                     "WHERE `utilise_le` IS NULL AND `annule_le` IS NULL AND `expire_le` > %s "
                     "GROUP BY `compte_id`" % (_t("comptes_liens", meta_db, dialect), ph),
                     (_dt(now or datetime.now()),), fetch="all")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            return {}
        raise
    return {int(r["compte_id"]): str(r.get("expire_le") or "")[:16] for r in rows}


def emettre_lien(conn_factory, compte_id, cree_par=None, meta_db=None, dialect="mysql", now=None,
                 jours=None):
    """→ (code en clair, {"compte_id", "expire_le"}). Le code n'est rendu
    qu'ICI, une fois : la base ne garde que son empreinte. Les liens qui
    couraient pour ce compte sont d'abord ANNULÉS — un seul lien vaut à la
    fois, le dernier. Le mot de passe actuel (et les sessions, et les clés
    d'API) restent tant que la personne n'a pas suivi le lien ; le suivre
    les ferme toutes (`activer_par_lien`). Sa durée (`jours` None) : un
    PREMIER lien — un compte en attente (`MDP_EN_ATTENTE`) — vaut
    `LIEN_JOURS` jours ; celui d'un compte qui a déjà un mot de passe (une
    réinitialisation, un lien qui remplacerait un secret en service)
    `LIEN_JOURS_REINIT`. ValueError : compte inconnu, ou fermé (le rouvrir
    d'abord)."""
    now = now or datetime.now()
    compte = par_id(conn_factory, compte_id, meta_db, dialect)
    if not compte:
        raise ValueError("compte inconnu : %s" % compte_id)
    if not compte.get("actif"):
        raise ValueError("compte fermé (%s) : pas de lien d'activation — à faire : le rouvrir "
                         "d'abord (case « Actif », ou `activer --email`)" % compte["email"])
    if jours is None:
        jours = LIEN_JOURS if compte.get("mdp") == MDP_EN_ATTENTE else LIEN_JOURS_REINIT
    _annuler_liens(conn_factory, compte["id"], meta_db, dialect, now)
    code = LIEN_PREFIXE + secrets.token_urlsafe(24)
    expire = _dt(now + timedelta(days=jours))
    ph = _ph(dialect)
    _exec(conn_factory,
          "INSERT INTO %s (`compte_id`,`empreinte`,`cree_le`,`cree_par`,`expire_le`) "
          "VALUES (%s,%s,%s,%s,%s)" % ((_t("comptes_liens", meta_db, dialect),) + (ph,) * 5),
          (int(compte["id"]), _empreinte(code), _dt(now),
           int(cree_par) if cree_par is not None else None, expire))
    return code, {"compte_id": int(compte["id"]), "expire_le": expire}


def _lien_de(conn_factory, code, meta_db=None, dialect="mysql"):
    """La ligne du lien que ce code désigne. Une forme qui n'est pas celle
    d'un code (`_LIEN_RX`) est inconnue sans aller en base."""
    clair = str(code or "").strip()
    if not _LIEN_RX.match(clair):
        raise LienInvalide(404, _LIEN_INCONNU)
    lien = _exec(conn_factory, "SELECT * FROM %s WHERE `empreinte`=%s"
                 % (_t("comptes_liens", meta_db, dialect), _ph(dialect)),
                 (_empreinte(clair),), fetch="one")
    if not lien:
        raise LienInvalide(404, _LIEN_INCONNU)
    return lien


def _juger_lien(lien, compte, now):
    """Lève LienInvalide(410) si le lien ne vaut plus. L'ordre est celui de
    ce qui aide la personne : déjà utilisé (elle a son mot de passe),
    compte fermé (un lien n'y peut rien), remplacé, puis échu."""
    if lien.get("utilise_le"):
        raise LienInvalide(410, _LIEN_UTILISE)
    if not compte or not compte.get("actif"):
        raise LienInvalide(410, _LIEN_COMPTE_FERME)
    if lien.get("annule_le"):
        raise LienInvalide(410, _LIEN_ANNULE)
    expire = _lire_dt(lien.get("expire_le"))
    if expire is None or expire <= now:
        raise LienInvalide(410, _LIEN_EXPIRE)


def etat_lien(conn_factory, code, meta_db=None, dialect="mysql", now=None):
    """→ {"email", "expire_le"} du compte qu'un lien vivant ouvre, ou
    LienInvalide (404, 410). Ne consomme RIEN : la page le lit avant de
    montrer le formulaire, un aperçu de lien d'une messagerie aussi."""
    now = now or datetime.now()
    lien = _lien_de(conn_factory, code, meta_db, dialect)
    compte = par_id(conn_factory, lien["compte_id"], meta_db, dialect)
    _juger_lien(lien, compte, now)
    return {"email": compte["email"], "expire_le": _dt(_lire_dt(lien["expire_le"]))}


def activer_par_lien(conn_factory, code, mdp, meta_db=None, dialect="mysql", now=None):
    """La personne choisit son mot de passe par son lien → la ligne de son
    compte. Dans cet ordre :

    1. le lien se relit et se juge (LienInvalide 404/410) — un code inconnu
       ne coûte pas un scrypt au serveur ;
    2. le mot de passe se HACHE (ValueError 400 s'il est court, au
       vouvoiement : `_MDP_COURT`) AVANT toute écriture : un refus laisse le
       lien intact, la personne réessaie ;
    3. le lien se CONSOMME par un UPDATE conditionnel — encore inutilisé,
       non annulé, non échu — dont on exige qu'il touche UNE ligne : de
       deux requêtes simultanées, une seule passe, l'autre reçoit 410 ;
    4. le mot de passe se pose, TOUS les jetons du compte se révoquent —
       sessions, connexions OAuth ET clés d'API, à la différence de
       `changer_mdp` : un lien détourné ne laisse à l'intrus aucune clé que
       la réparation (fermer le compte, un nouveau lien) ne fermerait pas ;
       un compte en attente n'en a aucune, cela ne lui coûte rien —, les
       autres liens s'annulent, et un verrou d'essais sur l'email se lève.
       Sur un compte OUVERT seulement (`_poser_mdp`) : fermé entre le
       jugement et la pose, rien ne se pose — 410, compte fermé — et le
       lien reste consommé : rendu, il se ranimerait à la réouverture.

    Pas de transaction (une connexion par instruction, `_exec`) : si ce qui
    suit la consommation échoue, le lien se REND (`utilise_le` remis à
    NULL, au mieux) avant que l'erreur remonte — la personne réessaie avec
    le même lien, au lieu de trouver « déjà utilisé » un lien qui n'a rien
    ouvert."""
    now = now or datetime.now()
    lien = _lien_de(conn_factory, code, meta_db, dialect)
    compte = par_id(conn_factory, lien["compte_id"], meta_db, dialect)
    _juger_lien(lien, compte, now)
    try:
        hache = hacher(mdp)
    except ValueError:
        raise ValueError(_MDP_COURT) from None
    ph = _ph(dialect)
    t = _t("comptes_liens", meta_db, dialect)
    gagne = _exec(conn_factory,
                  "UPDATE %s SET `utilise_le`=%s WHERE `id`=%s AND `utilise_le` IS NULL "
                  "AND `annule_le` IS NULL AND `expire_le` > %s" % (t, ph, ph, ph),
                  (_dt(now), int(lien["id"]), _dt(now)), fetch="n")
    if gagne != 1:
        # La course est perdue (ou le lien a changé entre la lecture et
        # l'écriture) : on relit pour dire pourquoi, et rien ne s'écrit.
        relu = _exec(conn_factory, "SELECT * FROM %s WHERE `id`=%s" % (t, ph),
                     (int(lien["id"]),), fetch="one") or {"utilise_le": now}
        _juger_lien(relu, par_id(conn_factory, lien["compte_id"], meta_db, dialect), now)
        raise LienInvalide(410, _LIEN_UTILISE)
    try:
        if _poser_mdp(conn_factory, compte["id"], hache, meta_db, dialect, now,
                      tout_revoquer=True):
            _essai(_cle_essai(compte["email"]), True, now)
            return par_id(conn_factory, compte["id"], meta_db, dialect)
    except Exception:
        _rendre_lien(conn_factory, lien["id"], now, meta_db, dialect)
        raise
    # Fermé entre le jugement et la pose : rien n'est posé, et le lien reste
    # consommé — la réouverture ne le ranime pas.
    raise LienInvalide(410, _LIEN_COMPTE_FERME)


def _rendre_lien(conn_factory, lien_id, utilise_le, meta_db=None, dialect="mysql"):
    """Le lien que CETTE activation a consommé redevient valable
    (`utilise_le` remis à NULL, s'il porte encore l'heure qu'elle y a
    écrite). Au mieux : sur une base qui tombe, l'échec se tait ici — c'est
    l'erreur d'origine qui remonte, et qui se dit."""
    ph = _ph(dialect)
    try:
        _exec(conn_factory, "UPDATE %s SET `utilise_le`=NULL WHERE `id`=%s AND `utilise_le`=%s"
              % (_t("comptes_liens", meta_db, dialect), ph, ph),
              (int(lien_id), _dt(utilise_le)))
    except Exception:  # noqa: BLE001 — au mieux
        pass


# ── le lien d'ouverture : le premier compte, sur le cockpit en ligne ────────

# Ce que lit la personne qui suit le lien — la page « Créer le premier
# compte » du cockpit en ligne : au VOUVOIEMENT, chacun avec son « à faire ».
_A_QUI_INSTALLE = "demandez à la personne qui installe d'en créer un nouveau"
_OUVERTURE_INCONNUE = ("lien d'ouverture inconnu — à faire : vérifiez que l'adresse est complète "
                       "(le code jusqu'au bout), sinon %s" % _A_QUI_INSTALLE)
_OUVERTURE_UTILISEE = ("lien d'ouverture déjà utilisé : le premier compte existe — à faire : "
                       "connectez-vous ; si ce n'est pas vous qui l'avez créé, prévenez tout de "
                       "suite la personne qui installe")
_OUVERTURE_ANNULEE = ("lien d'ouverture remplacé par un plus récent — à faire : utilisez le "
                      "dernier lien, sinon %s" % _A_QUI_INSTALLE)
_OUVERTURE_EXPIREE = ("lien d'ouverture expiré : il ne sert que pendant une heure — à faire : %s"
                      % _A_QUI_INSTALLE)
# Ce que lit qui lance `ouverture` sur une base qui a déjà un compte.
_OUVERTURE_INUTILE = ("un compte existe déjà : le lien d'ouverture ne sert qu'au premier — à "
                      "faire : créer les suivants dans « Comptes » (menu du compte) ; pour un mot "
                      "de passe oublié, créer un lien d'activation (`lien --email`)")


def _utc(now=None):
    """L'instant, en UTC et sans fuseau — la forme que la base range. Un
    `now` donné (un test) est pris tel quel s'il est naïf, ramené en UTC
    s'il porte un fuseau."""
    if now is None:
        return datetime.now(timezone.utc).replace(tzinfo=None)
    if now.tzinfo is not None:
        return now.astimezone(timezone.utc).replace(tzinfo=None)
    return now


def emettre_ouverture(conn_factory, meta_db=None, dialect="mysql", now=None, minutes=None):
    """→ (code en clair, {"expire_le"}) : le lien d'ouverture du PREMIER
    compte. Le code n'est rendu qu'ICI, une fois : la base ne garde que son
    empreinte. Les liens d'ouverture qui couraient sont d'abord ANNULÉS — un
    seul vaut à la fois, le dernier. Il vaut `OUVERTURE_MINUTES` (une
    heure), comptées en UTC. ValueError quand un compte existe déjà : le
    premier ne se crée qu'une fois, ce lien ne servirait à rien."""
    if nombre(conn_factory, meta_db, dialect) > 0:
        raise ValueError(_OUVERTURE_INUTILE)
    now = _utc(now)
    ph = _ph(dialect)
    t = _t("comptes_ouverture", meta_db, dialect)
    _exec(conn_factory,
          "UPDATE %s SET `annule_le`=%s WHERE `utilise_le` IS NULL AND `annule_le` IS NULL "
          "AND `expire_le` > %s" % (t, ph, ph), (_dt(now), _dt(now)))
    code = OUVERTURE_PREFIXE + secrets.token_urlsafe(24)
    expire = _dt(now + timedelta(minutes=OUVERTURE_MINUTES if minutes is None else minutes))
    _exec(conn_factory,
          "INSERT INTO %s (`empreinte`,`cree_le`,`expire_le`) VALUES (%s,%s,%s)" % (t, ph, ph, ph),
          (_empreinte(code), _dt(now), expire))
    return code, {"expire_le": expire}


def annuler_ouvertures(conn_factory, meta_db=None, dialect="mysql", now=None):
    """Les liens d'ouverture qui courent cessent de valoir — le geste de
    `ouverture` quand la page n'a pas pu s'ouvrir : un code que personne
    n'a reçu ne reste pas valable. La table absente n'a rien à annuler."""
    now = _dt(_utc(now))
    ph = _ph(dialect)
    try:
        _exec(conn_factory,
              "UPDATE %s SET `annule_le`=%s WHERE `utilise_le` IS NULL AND `annule_le` IS NULL "
              "AND `expire_le` > %s" % (_t("comptes_ouverture", meta_db, dialect), ph, ph),
              (now, now))
    except Exception as e:  # noqa: BLE001
        if not _table_absente(e):
            raise


def _ouverture_de(conn_factory, code, meta_db=None, dialect="mysql"):
    """La ligne du lien d'ouverture que ce code désigne. Une forme qui n'est
    pas celle d'un code (`_OUVERTURE_RX`) est inconnue sans aller en base ;
    la table absente n'en connaît aucun."""
    clair = str(code or "").strip()
    if not _OUVERTURE_RX.match(clair):
        raise LienInvalide(404, _OUVERTURE_INCONNUE)
    try:
        lien = _exec(conn_factory, "SELECT * FROM %s WHERE `empreinte`=%s"
                     % (_t("comptes_ouverture", meta_db, dialect), _ph(dialect)),
                     (_empreinte(clair),), fetch="one")
    except Exception as e:  # noqa: BLE001
        if _table_absente(e):
            raise LienInvalide(404, _OUVERTURE_INCONNUE) from None
        raise
    if not lien:
        raise LienInvalide(404, _OUVERTURE_INCONNUE)
    return lien


def _juger_ouverture(lien, now):
    """Lève LienInvalide(410) si le lien d'ouverture ne vaut plus : déjà
    utilisé, remplacé, puis échu (`now` : UTC)."""
    if lien.get("utilise_le"):
        raise LienInvalide(410, _OUVERTURE_UTILISEE)
    if lien.get("annule_le"):
        raise LienInvalide(410, _OUVERTURE_ANNULEE)
    expire = _lire_dt(lien.get("expire_le"))
    if expire is None or expire <= now:
        raise LienInvalide(410, _OUVERTURE_EXPIREE)


def etat_ouverture(conn_factory, code, meta_db=None, dialect="mysql", now=None):
    """→ {"expire_le"} d'un lien d'ouverture vivant, sur une base sans aucun
    compte, ou LienInvalide (404 ; 410 : utilisé, remplacé, échu, ou un
    compte existe déjà). Ne consomme RIEN : la page le lit avant de montrer
    le formulaire."""
    lien = _ouverture_de(conn_factory, code, meta_db, dialect)
    _juger_ouverture(lien, _utc(now))
    if nombre(conn_factory, meta_db, dialect) > 0:
        raise LienInvalide(410, _PREMIER_DEJA)
    return {"expire_le": _dt(_lire_dt(lien["expire_le"]))}


def creer_premier_par_ouverture(conn_factory, code, email, mdp, profil=None, meta_db=None,
                                dialect="mysql", root=None, profils=None, now=None):
    """Le PREMIER compte, créé par la personne qui suit le lien d'ouverture
    → son dict public : un superadmin ouvert, avec le mot de passe qu'elle
    choisit. Dans cet ordre :

    1. le lien se relit et se juge (LienInvalide 404/410) — un code inconnu
       ne coûte pas un scrypt au serveur ;
    2. l'email, le profil et le mot de passe se jugent, et le mot de passe
       se HACHE, AVANT toute écriture (`_juger_premier` : ValueError, 400) —
       un refus laisse le lien intact, la personne corrige et réessaie ;
    3. le lien se CONSOMME par un UPDATE conditionnel — encore inutilisé,
       non annulé, non échu — dont on exige qu'il touche UNE ligne : de
       deux requêtes simultanées, une seule passe, l'autre reçoit 410 ;
    4. le compte s'insère, à la condition qu'aucun compte n'existe
       (`_inserer_premier`). Un compte existe déjà (`PremierCompteRefuse`,
       409) : le lien reste consommé — il ne servirait plus à rien. Toute
       autre panne REND le lien (`utilise_le` remis à NULL, au mieux) avant
       de remonter : la personne réessaie avec le même."""
    juge = _utc(now)
    lien = _ouverture_de(conn_factory, code, meta_db, dialect)
    _juger_ouverture(lien, juge)
    e, p, hache = _juger_premier(email, mdp, profil, root, profils)
    ph = _ph(dialect)
    t = _t("comptes_ouverture", meta_db, dialect)
    gagne = _exec(conn_factory,
                  "UPDATE %s SET `utilise_le`=%s WHERE `id`=%s AND `utilise_le` IS NULL "
                  "AND `annule_le` IS NULL AND `expire_le` > %s" % (t, ph, ph, ph),
                  (_dt(juge), int(lien["id"]), _dt(juge)), fetch="n")
    if gagne != 1:
        # La course est perdue (ou le lien a changé entre la lecture et
        # l'écriture) : on relit pour dire pourquoi, et rien ne s'écrit.
        relu = _exec(conn_factory, "SELECT * FROM %s WHERE `id`=%s" % (t, ph),
                     (int(lien["id"]),), fetch="one") or {"utilise_le": juge}
        _juger_ouverture(relu, juge)
        raise LienInvalide(410, _OUVERTURE_UTILISEE)
    try:
        return _inserer_premier(conn_factory, e, p, hache, meta_db, dialect, now)
    except PremierCompteRefuse:
        raise
    except Exception:
        try:
            _exec(conn_factory, "UPDATE %s SET `utilise_le`=NULL WHERE `id`=%s AND `utilise_le`=%s"
                  % (t, ph, ph), (int(lien["id"]), _dt(juge)))
        except Exception:  # noqa: BLE001 — au mieux : c'est l'erreur d'origine qui remonte
            pass
        raise


# ── le journal : qui a vu quoi ──────────────────────────────────────────────

def journaliser(conn_factory, compte, quoi, detail=None, meta_db=None, dialect="mysql", now=None):
    """Une ligne, jamais une exception : le journal sert l'imputabilité, il
    ne doit pas casser la requête qu'il décrit."""
    try:
        ph = _ph(dialect)
        c = compte or {}
        _exec(conn_factory,
              "INSERT INTO %s (`ts`,`compte_id`,`email`,`profil`,`quoi`,`detail`) "
              "VALUES (%s,%s,%s,%s,%s,%s)" % ((_t("acces_log", meta_db, dialect),) + (ph,) * 6),
              (_dt(now or datetime.now()), c.get("id"), c.get("email"), c.get("profil"),
               str(quoi)[:32], (str(detail)[:190] if detail is not None else None)))
        return True
    except Exception:  # noqa: BLE001
        return False


def _depuis_journal(jours, now):
    """Le début de la fenêtre du journal : `jours` jours, plafonnés (une
    fenêtre d'un milliard de jours ne se calcule pas, et l'erreur se
    déguiserait en panne de base)."""
    jours = max(1, min(int(jours), JOURNAL_JOURS))
    return _dt((now or datetime.now()) - timedelta(days=jours))


def journal(conn_factory, jours=30, limite=500, meta_db=None, dialect="mysql", now=None, quoi=None):
    """Les dernières lignes du journal (la plus récente d'abord) : qui a vu
    quoi, sur `jours` jours, `limite` lignes au plus. Les deux bornes sont
    plafonnées. `quoi` : seulement les lignes de cette nature (« refus »…),
    une valeur liée, jamais interpolée."""
    ph = _ph(dialect)
    sql = "SELECT * FROM %s WHERE `ts` >= %s" % (_t("acces_log", meta_db, dialect), ph)
    params = [_depuis_journal(jours, now)]
    if quoi:
        sql += " AND `quoi` = %s" % ph
        params.append(str(quoi)[:32])
    rows = _exec(conn_factory, sql + " ORDER BY `ts` DESC, `id` DESC LIMIT %d" % max(1, min(int(limite), 5000)),
                 tuple(params), fetch="all")
    return [{"ts": str(r.get("ts") or "")[:19], "email": r.get("email"), "profil": r.get("profil"),
             "quoi": r.get("quoi"), "detail": r.get("detail")} for r in rows]


def compter_journal(conn_factory, jours=30, meta_db=None, dialect="mysql", now=None):
    """Ce que la fenêtre du journal COMPTE, au-delà des lignes servies :
    `{"total", "refus"}`. Chaque lecture de KPI écrit une ligne, et la
    fenêtre peut dépasser les lignes servies : la page dit le total de la
    fenêtre, pas le nombre de lignes reçues."""
    row = _exec(conn_factory,
                "SELECT COUNT(*) AS `total`, SUM(CASE WHEN `quoi` = 'refus' THEN 1 ELSE 0 END) AS `refus` "
                "FROM %s WHERE `ts` >= %s" % (_t("acces_log", meta_db, dialect), _ph(dialect)),
                (_depuis_journal(jours, now),), fetch="one") or {}
    return {"total": int(row.get("total") or 0), "refus": int(row.get("refus") or 0)}


def purger_journal(conn_factory, jours=JOURNAL_JOURS, meta_db=None, dialect="mysql", now=None):
    """Le journal se borne : au-delà de `jours`, les lignes partent."""
    limite = _dt((now or datetime.now()) - timedelta(days=jours))
    return _exec(conn_factory, "DELETE FROM %s WHERE `ts` < %s"
                 % (_t("acces_log", meta_db, dialect), _ph(dialect)), (limite,), fetch="n")


# ── CLI ─────────────────────────────────────────────────────────────────────

def _mdp_depuis(args):
    """Jamais sur la ligne de commande (`ps aux`) : une variable, l'entrée
    standard, ou une saisie masquée."""
    if getattr(args, "mot_de_passe_env", None):
        return os.environ.get(args.mot_de_passe_env, "")
    if getattr(args, "mot_de_passe_stdin", False):
        return sys.stdin.readline().rstrip("\n")
    return getpass.getpass("mot de passe : ")


def _terminal():
    """Vrai si l'entrée ET la sortie standard sont un terminal — celui d'une
    personne. Un code d'activation est un secret : imprimé dans un tube, un
    fichier ou la sortie qu'un agent relit, il quitterait l'écran de celle
    qui l'a demandé. Le patron de `core.secret` (qui, lui, SAISIT : il ne
    regarde que l'entrée) ; ici on IMPRIME, la sortie compte aussi."""
    try:
        return bool(sys.stdin and sys.stdin.isatty() and sys.stdout and sys.stdout.isatty())
    except Exception:  # noqa: BLE001 — flux fermé, objet sans isatty
        return False


# L'adresse du cockpit, pour imprimer le lien entier : http(s), un hôte sans
# identifiants (pas de `@`), un chemin, rien après — ni `?`, ni `#`.
_URL_RX = re.compile(r"^https?://[^\s/?#@]+(?:/[^\s?#]*)?$")


def _url_cockpit(url):
    """`--url` → l'adresse sans `/` final, ou None ; ValueError si elle ne
    ressemble pas à l'adresse d'un cockpit."""
    if url is None:
        return None
    u = str(url).strip().rstrip("/")
    if not _URL_RX.match(u):
        raise ValueError("--url %r : l'adresse du cockpit est attendue, en http(s), sans ? ni # "
                         "(ex. https://bi.exemple.fr) — à faire : copie-la depuis la barre "
                         "d'adresse du navigateur, sans ce qui suit un #" % (url,))
    return u


def _imprime_un_code(args):
    return args.cmd == "lien" or (args.cmd == "creer" and bool(getattr(args, "lien", False)))


def _touche_au_role(args):
    """Vrai si la commande donne ou retire le rôle de superadmin :
    `superadmin`, avec ou sans `--retirer`, et `creer --superadmin`."""
    return args.cmd == "superadmin" or (args.cmd == "creer"
                                        and bool(getattr(args, "superadmin", False)))


def _pose_un_mdp(args):
    """Vrai si la commande pose un mot de passe : `mdp`, et `creer` sans
    `--lien` — par une variable, l'entrée standard ou la saisie masquée."""
    return args.cmd == "mdp" or (args.cmd == "creer" and not getattr(args, "lien", False))


def _ligne(root, argv):
    """La ligne exacte d'une commande de ce module, à taper soi-même —
    comme `core.secret` : la racine de l'instance d'abord (un terminal neuf
    s'ouvre ailleurs ; sans racine lisible, la ligne sans `cd`),
    l'interpréteur du venv s'il existe."""
    py = (".venv/bin/python" if root is not None
          and (root / ".venv" / "bin" / "python").exists() else "python3")
    ligne = "%s -m core.comptes_core %s" % (py, " ".join(shlex.quote(a) for a in argv))
    if root is not None:
        ligne = "cd %s && %s" % (shlex.quote(str(root)), ligne)
    return ligne


def _agent():
    """Le NOM de la variable qui trahit un agent (ou une CI) dans
    l'environnement de cette commande, sinon "" — `secret.sous_agent`, le
    seul juge : un terminal ne prouve pas une personne, un agent en ouvre un
    et relit ce qui s'y imprime. Import paresseux : le socle importe ce
    module, il n'a que faire du coffre."""
    from . import secret as _secret
    return _secret.sous_agent()


# Où se crée un compte sans la CLI. Le premier : sur le cockpit en ligne, par
# la personne elle-même, tant qu'aucun compte n'existe — le lien d'ouverture
# l'y mène (`ouverture`, qui se lance sous un agent : elle ouvre la page
# dans le navigateur du poste et n'imprime aucun code).
_PREMIER_AU_COCKPIT = ("sur le cockpit en ligne, par le lien d'ouverture (`.venv/bin/python -m "
                       "core.comptes_core ouverture --url https://<adresse du cockpit>` ouvre la "
                       "page dans son navigateur, sans rien afficher ici) : « Créer le premier "
                       "compte »")
# Les suivants : dans « Comptes », sous un superadmin.
_CREER_AU_COCKPIT = "« Comptes » (menu du compte), puis « Créer le compte »"

# Où se donne un lien sans passer par une sortie qu'un agent relit : le
# cockpit, sous un superadmin — selon le geste demandé.
_DANS_LE_COCKPIT = {"creer": _CREER_AU_COCKPIT,
                    "lien": "« Comptes » (menu du compte), puis « Nouveau lien » sur la ligne du "
                            "compte"}

# Ce que le refus d'un `creer` sous un agent dit d'abord : le premier compte,
# la personne le crée elle-même — c'est quand la base n'en a aucun qu'un
# agent tente ce geste —, puis les suivants.
_LE_PREMIER = "le premier compte, la personne le crée elle-même %s ; les suivants, " % (
    _PREMIER_AU_COCKPIT)


def _premier_compte(args):
    """`_LE_PREMIER` pour `creer`, que le refus complète des suivants. Rien
    pour une autre commande : elle vise un compte qui existe."""
    return _LE_PREMIER if args.cmd == "creer" else ""


def _relit(args):
    """Ce que dit un refus sous un agent de sa ligne : le client y relit ce
    que l'agent a choisi — l'adresse, et le profil quand la ligne en porte
    un (`creer`, `profil`) —, puis la lance lui-même dans un terminal à
    part, hors de l'application de l'agent."""
    quoi = "l'adresse et le profil" if args.cmd in ("creer", "profil") else "l'adresse"
    return ("ou le client relit %s, puis lance lui-même cette commande dans un terminal à part, "
            "hors de l'application de l'agent" % quoi)


def _a_taper(args, argv):
    """La ligne exacte de `argv` (`_a_relancer`), à taper soi-même
    (`_ligne`) : depuis la racine de l'instance quand elle se lit, sans `cd`
    sinon. Un `--root` tapé y revient résolu : relatif, il se lirait depuis
    la racine où mène le `cd`, et viserait une autre racine. Sans `--root`,
    la ligne n'en porte pas : la commande retrouve depuis le `cd` la racine
    qu'elle a trouvée ici."""
    try:
        root = Path(args.root or db_core.racine()).resolve()
    except OSError:  # le répertoire courant a disparu : la ligne sans `cd`
        root = None
    if args.root:
        argv = ["--root", args.root if root is None else str(root)] + list(argv)
    return _ligne(root, argv)


def _hors_terminal(args, agent=""):
    """Le refus d'imprimer un code d'activation, avec la ligne exacte à
    taper soi-même (`_a_taper`). Sous un agent (`agent` : le nom de la
    variable qui le trahit, jamais sa valeur), le refus le dit, et renvoie
    vers le cockpit — le geste qui ne passe par aucune sortie ; pour
    `creer`, le premier compte d'abord (`_premier_compte`) — ou vers la
    ligne que le client relit (`_relit`)."""
    if agent:
        return ("un code d'activation est un secret : cette commande est lancée par un agent "
                "(variable %s présente), et le code s'afficherait dans la conversation. Rien n'a "
                "été créé — à faire : %sdans le cockpit, %s ; %s :\n  %s"
                % (agent, _premier_compte(args),
                   _DANS_LE_COCKPIT.get(args.cmd, _DANS_LE_COCKPIT["lien"]), _relit(args),
                   _a_taper(args, _a_relancer(args))))
    return ("un code d'activation est un secret : il ne s'affiche que dans un terminal, jamais "
            "dans un fichier, une autre commande ou la conversation d'un agent. Rien n'a été créé "
            "— à faire : lance cette commande toi-même, dans ton terminal :\n  %s"
            % _a_taper(args, _a_relancer(args)))


# Où le rôle se donne sans la CLI : le cockpit, sous un superadmin.
_ROLE_AU_COCKPIT = {"creer": "%s, case « Superadmin »" % _CREER_AU_COCKPIT,
                    "superadmin": "« Comptes » (menu du compte), la case « Superadmin » sur la "
                                  "ligne du compte"}


def _a_relancer(args):
    """La commande de `args`, rebâtie de ses options pour un terminal neuf,
    sans `--root` (`_a_taper` l'écrit résolu) : jamais `--mot-de-passe-env`
    (la variable n'y existe pas) ni `--mot-de-passe-stdin` (l'entrée
    standard s'y affiche à l'écran) — sans eux, la CLI demande le mot de
    passe en saisie masquée. Le reste du geste demeure : le profil
    (`creer`, `profil`), `--superadmin` (`creer`), `--lien` et `--url`
    (`creer`, `lien`), `--retirer` (`superadmin`)."""
    argv = (["--json"] if args.json else []) + [args.cmd, "--email", args.email]
    if args.cmd in ("creer", "profil"):
        argv += ["--profil", args.profil]
    if args.cmd == "creer" and args.superadmin:
        argv.append("--superadmin")
    if args.cmd == "creer" and args.lien:
        argv.append("--lien")
    if args.cmd in ("creer", "lien") and args.url:
        argv += ["--url", args.url]
    if args.cmd == "superadmin" and args.retirer:
        argv.append("--retirer")
    return argv


def _role_hors_terminal(args, agent=""):
    """Le refus de donner ou de retirer le rôle de superadmin hors du
    terminal d'une personne, avec la ligne exacte à taper soi-même,
    rebâtie sans aucune option de mot de passe (`_a_relancer`). Le rôle
    administre les comptes ; qui l'a entre au cockpit comme administrateur
    et signe les mandats (`core.doctrine_core mandat --par`) : un agent ne
    se le fabrique pas. Sous un agent (`agent` : le nom de la variable qui
    le trahit, jamais sa valeur), le refus le dit, et renvoie vers la case
    « Superadmin » du cockpit — pour `creer`, le premier compte d'abord
    (`_premier_compte`) — ou vers la ligne que le client relit (`_relit`)."""
    ligne = _a_taper(args, _a_relancer(args))
    if agent:
        return ("un superadmin administre les comptes : seule une personne peut donner ou retirer "
                "ce rôle, jamais un agent (variable %s présente). Rien n'a été créé ni changé — à "
                "faire : %sun superadmin le fait dans le cockpit, %s ; %s :\n  %s"
                % (agent, _premier_compte(args), _ROLE_AU_COCKPIT[args.cmd], _relit(args),
                   ligne))
    return ("un superadmin administre les comptes : une personne donne ou retire ce rôle dans son "
            "terminal, jamais par un fichier, une autre commande ou la conversation d'un agent. "
            "Rien n'a été créé ni changé — à faire : le client lance lui-même cette commande dans "
            "son terminal, hors de l'application d'un agent :\n  %s"
            % ligne)


# Où un mot de passe se choisit sans la CLI : par la personne, au cockpit.
_MDP_AU_COCKPIT = {"creer": "un superadmin crée le compte dans le cockpit, %s : la personne "
                            "choisit son mot de passe avec son lien d'activation"
                            % _CREER_AU_COCKPIT,
                   "mdp": "la personne change le sien dans « Mon compte », ou un superadmin crée "
                          "un « Nouveau lien » pour elle dans « Comptes »"}

# Où se crée un compte, en une phrase : le premier, puis les suivants. Le
# refus d'un `creer` qui pose un mot de passe sous un agent la dit, et
# `doctrine_core` la reprend pour une adresse sans compte.
OU_SE_CREE_UN_COMPTE = _LE_PREMIER + _MDP_AU_COCKPIT["creer"]


def _mdp_sous_agent(args, agent):
    """Le refus de poser un mot de passe sous un agent (`agent` : le nom de
    la variable qui le trahit, jamais sa valeur). Le mot de passe passerait
    par lui — la variable qu'il pose, l'entrée standard qu'il écrit, la
    saisie qu'il remplit —, et qui le connaît entre dans le compte, celui
    d'un superadmin compris. Le refus renvoie au cockpit, où la personne
    choisit le sien — pour `creer`, `OU_SE_CREE_UN_COMPTE` —, ou à la ligne
    exacte (`_a_relancer`) que le client relit (`_relit`) puis lance
    lui-même, saisie masquée."""
    return ("un mot de passe ne passe jamais par un agent : cette commande est lancée par un agent "
            "(variable %s présente), et le mot de passe suffit pour entrer dans le compte. Rien "
            "n'a été créé ni changé — à faire : %s%s ; %s, et y tape le mot de passe (saisie "
            "masquée) :\n  %s"
            % (agent, _premier_compte(args), _MDP_AU_COCKPIT[args.cmd], _relit(args),
               _a_taper(args, _a_relancer(args))))


def _profil_sous_agent(args, agent):
    """Le refus de changer le profil d'un compte sous un agent (`agent` : le
    nom de la variable qui le trahit, jamais sa valeur). Le profil borne ce
    que le compte lit, et un agent lit et écrit au nom d'un compte : il
    n'élargit pas lui-même ce qu'il lit. Le refus renvoie au choix
    « Profil » de « Comptes », sous un superadmin, ou à la ligne exacte
    (`_a_relancer`) que le client relit (`_relit`) puis lance lui-même."""
    return ("le profil d'un compte décide de ce qu'il peut lire, et un agent agit au nom d'un "
            "compte : seule une personne le change, jamais un agent (variable %s présente). Rien "
            "n'a changé — à faire : un superadmin le change dans le cockpit, « Comptes » (menu du "
            "compte), le choix « Profil » sur la ligne du compte ; %s :\n  %s"
            % (agent, _relit(args), _a_taper(args, _a_relancer(args))))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    p = cli_core.Analyseur(prog="core.comptes_core", description=USAGE, epilog=EPILOG,
                           formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--root", default=None)
    p.add_argument("--json", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("creer", help="créer un compte — avec --lien, sans mot de passe : la "
                                     "personne choisit le sien avec son lien d'activation ; avec "
                                     "un mot de passe, jamais par un agent")
    c.add_argument("--email", required=True)
    c.add_argument("--profil", required=True)
    c.add_argument("--superadmin", action="store_true",
                   help="avec le rôle d'administrateur des comptes (dans un terminal, jamais par "
                        "un agent)")
    c.add_argument("--mot-de-passe-env", default=None, help="la variable qui contient le mot de "
                                                            "passe")
    c.add_argument("--mot-de-passe-stdin", action="store_true")
    c.add_argument("--lien", action="store_true",
                   help="sans mot de passe : affiche le lien d'activation (dans un terminal "
                        "seulement)")
    c.add_argument("--url", default=None,
                   help="avec --lien : l'adresse du cockpit (https://…), pour afficher le lien "
                        "entier")
    ou = sub.add_parser("ouverture", help="le lien d'ouverture du PREMIER compte (un seul usage, "
                                          "%d minutes) : il s'ouvre dans le navigateur de cet "
                                          "ordinateur, sans s'afficher ici" % OUVERTURE_MINUTES)
    ou.add_argument("--url", default=None,
                    help="l'adresse du cockpit en ligne (https://…) : l'une de celles que "
                         "l'hébergeur — ou deploiement.domaine — déclare, jamais une autre")
    ou.add_argument("--imprimer", action="store_true",
                    help="affiche le lien au lieu d'ouvrir le navigateur, sur un ordinateur sans "
                         "écran (dans un terminal, jamais par un agent)")
    sub.add_parser("lister", help="les comptes")
    m = sub.add_parser("mdp", help="changer le mot de passe d'un compte (ferme ses sessions ; "
                                   "jamais par un agent)")
    m.add_argument("--email", required=True)
    m.add_argument("--mot-de-passe-env", default=None)
    m.add_argument("--mot-de-passe-stdin", action="store_true")
    ln = sub.add_parser("lien", help="un nouveau lien d'activation, pour un premier mot de passe "
                                     "(%d jours) ou un mot de passe oublié (%d jour) ; annule le "
                                     "précédent (dans un terminal seulement)"
                                     % (LIEN_JOURS, LIEN_JOURS_REINIT))
    ln.add_argument("--email", required=True)
    ln.add_argument("--url", default=None,
                    help="l'adresse du cockpit (https://…), pour afficher le lien entier")
    pr = sub.add_parser("profil", help="changer le profil d'un compte (jamais par un agent)")
    pr.add_argument("--email", required=True)
    pr.add_argument("--profil", required=True)
    sa = sub.add_parser("superadmin", help="donner ou retirer le rôle de superadmin — jamais au "
                                           "dernier qui peut se connecter (dans un terminal, "
                                           "jamais par un agent)")
    sa.add_argument("--email", required=True)
    sa.add_argument("--retirer", action="store_true")
    for nom, aide in (("desactiver", "fermer un compte : ses accès, ses liens et son mot de passe "
                                     "sont supprimés — jamais le dernier superadmin qui peut se "
                                     "connecter"),
                      ("activer", "rouvrir un compte fermé ; il lui faut ensuite un nouveau lien "
                                  "(`lien`)")):
        d = sub.add_parser(nom, help=aide)
        d.add_argument("--email", required=True)
    j = sub.add_parser("jetons", help="les accès d'un compte : sessions, clés d'API, connexions "
                                      "de Claude")
    j.add_argument("--email", required=True)
    r = sub.add_parser("revoquer", help="révoquer un accès (--id) ou tous ceux d'un compte")
    r.add_argument("--email", required=True)
    r.add_argument("--id", type=int, default=None)
    args = p.parse_args(argv)
    try:
        # Tout se juge AVANT la base : un refus ne crée aucun compte et
        # n'émet aucun lien — émettre annulerait celui qui court.
        if args.cmd == "creer":
            if args.lien and (args.mot_de_passe_env or args.mot_de_passe_stdin):
                raise ValueError("--lien crée le compte SANS mot de passe — à faire : l'un ou "
                                 "l'autre, pas les deux")
            if args.url is not None and not args.lien:
                raise ValueError("--url ne sert qu'avec --lien — à faire : ajoute --lien, ou "
                                 "retire --url")
        if hasattr(args, "url"):
            args.url = _url_cockpit(args.url)
        if args.cmd == "ouverture" and args.imprimer:
            # Le lien d'ouverture crée le superadmin : imprimé, il ne l'est
            # que dans le terminal d'une personne.
            qui = _agent()
            if qui or not _terminal():
                raise ValueError(_ouverture_hors_terminal(args, qui))
        if _imprime_un_code(args) or _touche_au_role(args):
            # Un agent d'abord : son terminal en est un, et il le relit. Un
            # code d'activation ne s'imprime, le rôle de superadmin ne se
            # donne ni ne se retire, que dans le terminal d'une personne.
            qui = _agent()
            if qui or not _terminal():
                raise ValueError(_hors_terminal(args, qui) if _imprime_un_code(args)
                                 else _role_hors_terminal(args, qui))
        elif _pose_un_mdp(args):
            # Un mot de passe ne passe jamais par un agent. Hors d'un agent,
            # un tube reste permis : le script de qui administre le
            # serveur (--mot-de-passe-stdin), la voie de secours.
            qui = _agent()
            if qui:
                raise ValueError(_mdp_sous_agent(args, qui))
        elif args.cmd == "profil":
            # Le profil borne ce que lit le compte au nom duquel un agent
            # lit et écrit : il ne se change pas sous un agent. Hors d'un
            # agent, un tube reste permis, comme pour un mot de passe.
            qui = _agent()
            if qui:
                raise ValueError(_profil_sous_agent(args, qui))
        root = Path(args.root or db_core.racine()).resolve()
        with db_core.dans_la_racine(root):
            conn_factory = db_core.conn_factory(root)
            if conn_factory is None:
                raise ValueError("conn_factory absente de %s" % db_core.FICHIER)
            dialect = db_core.dialecte(conn_factory)
            meta_db = db_core.reglages(root).get("meta_db")
            kw = {"meta_db": meta_db, "dialect": dialect}
            ensure_schema(conn_factory, **kw)
            if args.cmd == "ouverture":
                out = _ouverture(args, conn_factory, root, kw)
            else:
                out = _commande(args, conn_factory, root, kw)
        print(json.dumps(out, ensure_ascii=False, indent=2) if args.json
              else _lisible(out, args.cmd))
        return 0
    except ValueError as e:
        print("comptes : %s" % e, file=sys.stderr)
        return 1
    except Exception as e:  # noqa: BLE001
        print("comptes : erreur interne — %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 2


# ── la commande `ouverture` ────────────────────────────────────────────────

def _ouverture_hors_terminal(args, agent=""):
    """Le refus d'IMPRIMER le lien d'ouverture hors du terminal d'une
    personne. Sous un agent (`agent` : le nom de la variable qui le trahit),
    il renvoie à la commande sans `--imprimer`, qui ouvre la page dans le
    navigateur du poste et n'imprime rien."""
    argv = ["ouverture"] + (["--url", args.url] if args.url else [])
    if agent:
        return ("le lien d'ouverture crée le premier compte, un superadmin : il ne s'affiche "
                "jamais dans la conversation d'un agent (variable %s présente). Rien n'a été créé "
                "— à faire : sans --imprimer, la page s'ouvre dans le navigateur de cet "
                "ordinateur : %s ; s'il n'a pas d'écran, le client lance lui-même, dans un "
                "terminal à part : %s"
                % (agent, _a_taper(args, argv), _a_taper(args, argv + ["--imprimer"])))
    return ("le lien d'ouverture crée le premier compte, un superadmin : il ne s'affiche que dans "
            "un terminal, jamais dans un fichier ni une autre commande. Rien n'a été créé — à "
            "faire : lance cette commande toi-même, dans ton terminal :\n  %s"
            % _a_taper(args, argv + ["--imprimer"]))


def navigateur_du_systeme(adresse, plateforme=None, environ=None):
    """(ouvert, libellé) — `adresse` ouverte dans le navigateur par défaut
    du poste, sans attendre et sans rien lire : macOS `open`, Linux
    `xdg-open` — seulement avec un écran (DISPLAY ou WAYLAND_DISPLAY) : sans
    lui, un navigateur de terminal s'ouvrirait dans la sortie qu'un agent
    relit —, Windows l'application associée. Le libellé dit ce qui a
    ouvert, ou ce qui a empêché ; jamais l'adresse, qui porte le code."""
    plateforme = plateforme or sys.platform
    environ = os.environ if environ is None else environ
    try:
        if plateforme == "darwin":
            p = subprocess.run(["open", adresse], capture_output=True, text=True, timeout=30)
            if p.returncode != 0:
                return False, "open a refusé (sortie %s)" % p.returncode
            return True, "le navigateur du Mac (open)"
        if plateforme.startswith(("linux", "freebsd", "openbsd", "netbsd")):
            if not (environ.get("DISPLAY") or environ.get("WAYLAND_DISPLAY")):
                return False, "cet ordinateur n'a pas d'écran (ni DISPLAY ni WAYLAND_DISPLAY)"
            if not shutil.which("xdg-open"):
                return False, "xdg-open n'est pas installé sur cet ordinateur"
            subprocess.Popen(["xdg-open", adresse], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
            return True, "le navigateur du bureau (xdg-open)"
        if plateforme.startswith(("win", "cygwin")):
            os.startfile(adresse)                  # le navigateur par défaut
            return True, "le navigateur par défaut"
    except Exception as e:  # noqa: BLE001 — le navigateur n'a pas pu s'ouvrir : on le dit
        return False, type(e).__name__
    return False, "système non reconnu (%s)" % plateforme


# Un nom d'hôte seul, ce que porte `deploiement.domaine` (la règle du
# vérificateur, `_NOM_HOTE`).
_NOM_HOTE = re.compile(r"(?:[^\W_](?:[\w-]*[^\W_])?\.)*[^\W_](?:[\w-]*[^\W_])?\.?")
_SONDE_DELAI_S = 15
# Ce que l'hébergeur dit de l'adresse d'une application : son adresse par
# défaut, puis celles qu'il sert (`deploy_core`, App Platform).
_ADRESSES_HEBERGEUR = ("default_ingress", "live_url", "live_url_base", "live_domain")
# D'où vient l'adresse du cockpit (`hotes_du_cockpit`).
_ORIGINE_HEBERGEUR = "l'hébergeur"
_ORIGINE_FICHIER = "deploiement.domaine"


def _hote_de(adresse):
    """Le nom d'hôte d'une adresse ou d'un nom d'hôte (`https://a.b/x` →
    `a.b`), en minuscules, sans port ni point final — "" s'il ne se lit pas
    comme un nom d'hôte seul. En ASCII seulement : un nom accentué ou un
    homographe (un « а » cyrillique) se lirait comme le bon dans un fichier
    ou sur une ligne de commande — un domaine internationalisé s'écrit sous
    sa forme `xn--`."""
    brut = str(adresse or "").strip()
    if not brut.isascii():
        return ""
    t = brut.lower()
    if "://" in t:
        t = t.split("://", 1)[1]
    t = t.split("/", 1)[0].rstrip(".")
    return t if t and _NOM_HOTE.fullmatch(t) else ""


def hotes_du_cockpit(root):
    """→ (hôtes, origine) : où CE cockpit est servi, lu à la source la plus
    sûre — jamais une adresse donnée sur la ligne de commande : le lien
    d'ouverture crée le superadmin, et une page qui n'est pas ce cockpit
    lirait son code.

    - Une application déclarée chez l'hébergeur (`deploiement.app_id`) : ce
      que l'HÉBERGEUR en dit, demandé sous la délégation du poste
      (`deploy_core` : l'autorisation accordée dans le navigateur, ou le
      jeton collé) — son adresse par défaut et celles qu'il sert, ses
      domaines actifs. Rien d'autre ne vaut alors, pas même
      `deploiement.domaine` : le fichier se modifie d'une ligne, la réponse
      de l'hébergeur non.
    - Sinon — un autre hébergeur — `deploiement.domaine` de
      `.doctrine.json`, un nom d'hôte seul. `_adresse_ouverture` exige
      alors que l'adresse soit REDITE sur la commande, où la personne qui
      l'approuve la lit.

    ValueError quand rien ne se lit, avec ce qui manque."""
    try:
        deploiement = dict(db_core.reglages(root).get("deploiement") or {})
    except Exception:  # noqa: BLE001 — réglages illisibles : aucune adresse
        deploiement = {}
    if deploiement.get("app_id"):
        from . import deploy_core
        try:
            ctx = deploy_core.Contexte(root)
            app = ctx.appel("GET", "/apps/%s" % ctx.app_id).get("app") or {}
        except deploy_core.Refus as e:
            raise ValueError("l'hébergeur n'a pas donné l'adresse du cockpit : %s — à faire : %s"
                             % (e.quoi, e.a_faire or "relance")) from None
        hotes = [_hote_de(app.get(cle)) for cle in _ADRESSES_HEBERGEUR]
        for d in app.get("domains") or []:
            if isinstance(d, dict) and str(d.get("phase") or "").upper() == "ACTIVE":
                hotes.append(_hote_de((d.get("spec") or {}).get("domain")))
        hotes = _uniques_dits([h for h in hotes if h])
        if not hotes:
            raise ValueError("l'application n'a pas encore d'adresse chez l'hébergeur : le cockpit "
                             "n'est pas en ligne — à faire : python3 -m core.deploy_core suivre, "
                             "jusqu'au déploiement actif")
        return hotes, _ORIGINE_HEBERGEUR
    domaine = _hote_de(deploiement.get("domaine"))
    if not domaine:
        raise ValueError("aucune adresse de cockpit déclarée : ni application chez l'hébergeur "
                         "(deploiement.app_id), ni deploiement.domaine dans %s — à faire : "
                         "déclare le nom d'hôte du cockpit en ligne sous \"deploiement\", "
                         "\"domaine\": \"<nom d'hôte>\" (seul : sans https://, port ni chemin)"
                         % db_core.FICHIER)
    return [domaine], _ORIGINE_FICHIER


def _uniques_dits(valeurs):
    vus = []
    for v in valeurs:
        if v not in vus:
            vus.append(v)
    return vus


def _adresse_ouverture(args, root):
    """L'adresse où s'ouvre le lien : `https://<hôte>`, l'hôte étant l'un de
    ceux où ce cockpit est servi (`hotes_du_cockpit`). `--url` ne CHOISIT
    que parmi eux : une autre adresse est refusée, avant toute émission —
    un agent qu'un texte aurait détourné n'envoie pas le code ailleurs.
    Toujours en https, sans port ni chemin : sur le poste (http, la boucle
    locale), le premier compte se crée sans lien.

    Sans `--url`, l'adresse est la première que dit l'HÉBERGEUR. Quand elle
    ne vient que de `.doctrine.json` (aucune application déclarée), `--url`
    est obligatoire, et doit la redire : la personne qui approuve la
    commande y lit où part le code."""
    if args.url and not args.url.startswith("https://"):
        raise ValueError("%s : le lien d'ouverture ne sert qu'au cockpit en ligne, en https — sur "
                         "cet ordinateur, le premier compte se crée sans lien, dans le cockpit "
                         "local" % args.url)
    hotes, origine = hotes_du_cockpit(root)
    if not args.url:
        if origine != _ORIGINE_HEBERGEUR:
            raise ValueError(
                "aucune application n'est déclarée chez l'hébergeur (deploiement.app_id) : "
                "l'adresse du cockpit ne vient que de %s, un fichier facile à changer. Mets-la "
                "donc aussi dans la commande, pour que la personne qui l'approuve voie où part le "
                "lien. Rien n'a été créé — à faire, après avoir vérifié avec elle que c'est bien "
                "l'adresse de son cockpit : %s"
                % (db_core.FICHIER, _a_taper(args, ["ouverture", "--url", "https://%s" % hotes[0]])))
        return "https://%s" % hotes[0]
    reste = args.url[len("https://"):]
    hote = _hote_de(reste) if "/" not in reste and ":" not in reste else ""
    if hote not in hotes:
        raise ValueError("%s n'est pas l'adresse de ce cockpit : aucun lien d'ouverture n'a été "
                         "créé — à faire : --url https://%s (ce que dit %s%s)"
                         % (args.url, hotes[0], origine,
                            " ; aussi : %s" % ", ".join(hotes[1:]) if hotes[1:] else ""))
    return "https://%s" % hote


def _sonder_cockpit(url):
    """Ce que le cockpit servi à `url` dit de son premier compte, lu sans
    compte ni clé (`GET /api/premier-compte`, une route publique) → son
    dict. ValueError quand il ne répond pas comme un cockpit : le lien ne
    s'émet pas vers une adresse qui n'en est pas un. Aucune redirection
    suivie."""
    import urllib.error
    import urllib.request

    class _SansRedirection(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    cible = "%s/api/premier-compte" % url
    requete = urllib.request.Request(cible, headers={"Accept": "application/json",
                                                     "User-Agent": "doctrine-comptes"})
    try:
        with urllib.request.build_opener(_SansRedirection()).open(
                requete, timeout=_SONDE_DELAI_S) as r:
            etat = json.loads(r.read(64 * 1024).decode("utf-8"))
    except urllib.error.HTTPError as e:
        e.close()
        raise ValueError("%s répond %s : ce n'est pas le cockpit, ou il n'est pas encore en ligne "
                         "— à faire : vérifie l'adresse et le déploiement (python3 -m "
                         "core.deploy_core suivre)" % (cible, e.code)) from None
    except Exception as e:  # noqa: BLE001 — DNS, TLS, délai, JSON
        raise ValueError("%s ne répond pas comme un cockpit (%s) — à faire : vérifie l'adresse "
                         "et le déploiement (python3 -m core.deploy_core suivre)"
                         % (cible, type(e).__name__)) from None
    if not isinstance(etat, dict) or "aucun_compte" not in etat:
        raise ValueError("%s ne répond pas comme un cockpit — à faire : vérifie l'adresse"
                         % cible)
    return etat


def _ouverture(args, conn_factory, root, kw):
    """La commande `ouverture` : l'adresse — celle que l'hébergeur ou
    `.doctrine.json` déclare pour ce cockpit, jamais une autre
    (`_adresse_ouverture`) —, la sonde du cockpit (il répond, et ne lit
    aucun compte), le lien émis, puis la page ouverte dans le navigateur du
    poste — ou le lien imprimé (`--imprimer`, jugé avant la base : un
    terminal, jamais un agent). Une page qui ne s'ouvre pas ANNULE le lien :
    rien ne reste valable que personne n'a reçu."""
    url = _adresse_ouverture(args, root)
    etat = _sonder_cockpit(url)
    if etat.get("aucun_compte") is None:
        raise ValueError("le cockpit à %s n'arrive pas à lire sa base — à faire : lis les journaux "
                         "du service web (BI_DATABASE_URL de l'application, le pare-feu de la "
                         "base)" % url)
    if not etat.get("aucun_compte"):
        raise ValueError(_OUVERTURE_INUTILE)
    code, lien = emettre_ouverture(conn_factory, **kw)
    adresse = "%s/#%s=%s" % (url, FRAGMENT_OUVERTURE, code)
    if args.imprimer:
        return {"ouverture": {"adresse": url, "expire_le": lien["expire_le"], "lien": adresse}}
    ouvert, libelle = navigateur_du_systeme(adresse)
    if not ouvert:
        annuler_ouvertures(conn_factory, **kw)
        raise ValueError("la page ne s'est pas ouverte (%s) : son lien est annulé — à faire : le "
                         "client lance lui-même, dans son terminal :\n  %s"
                         % (libelle, _a_taper(args, ["ouverture", "--url", url, "--imprimer"])))
    return {"ouverture": {"adresse": url, "expire_le": lien["expire_le"], "ouverte_par": libelle}}


# Le DERNIER superadmin qui entre ne se ferme ni ne perd le rôle par la CLI —
# comme dans le cockpit, où un superadmin ne se retire pas lui-même : sans
# lui, personne n'ouvre un compte ni n'émet un lien depuis le web, et, sur la
# plateforme, le serveur refuse de démarrer (`server_core`, sous `PORT`). Un
# nouveau déploiement garde alors le précédent, mais un REDÉMARRAGE de celui
# qui sert (une panne de mémoire, une maintenance de l'hébergeur) couperait
# le cockpit et le MCP de toute l'équipe — des jours après la commande.
_DERNIER_SUPERADMIN = (
    "%s est le seul superadmin qui peut se connecter : %s ne laisserait plus personne pour ouvrir "
    "un compte ou créer un lien, et le cockpit en ligne ne redémarrerait plus après une panne ou "
    "une maintenance de l'hébergeur. Rien n'a changé — à faire : donner d'abord le rôle à un autre "
    "compte qui se connecte déjà (`superadmin --email <email>`), puis relancer ; pour reprendre la "
    "main sur un compte compromis sans le fermer : `mdp --email %s`, en saisie masquée (ses "
    "sessions se ferment), puis `revoquer --email %s` (ses clés d'API)")


def _dernier_superadmin(conn_factory, compte, meta_db=None, dialect="mysql"):
    """Vrai si `compte` (sa ligne) est un superadmin qui entre — ouvert, un
    hachage scrypt : `entre`, comme `nombre_entrants` — et le seul : le
    fermer ou lui retirer le rôle ne laisserait aucun superadmin qui entre."""
    return (bool(compte.get("superadmin")) and entre(compte)
            and nombre_entrants(conn_factory, meta_db, dialect, superadmin=True) <= 1)


def _commande(args, conn_factory, root, kw):
    def compte_ou_erreur(email):
        c = trouver(conn_factory, email, **kw)
        if not c:
            raise ValueError("aucun compte pour %s" % email)
        return c

    if args.cmd == "creer":
        if args.lien:
            compte = creer(conn_factory, args.email, None, args.profil,
                           superadmin=args.superadmin, root=root, **kw)
            code, lien = emettre_lien(conn_factory, compte["id"], **kw)
            return _activation(compte, code, lien, args.url)
        mdp = _mdp_depuis(args)
        if not mdp:
            # Vide n'est pas « en attente » ici : une variable oubliée ne
            # doit pas créer, en silence, un compte que rien n'active.
            raise ValueError("mot de passe : %d caractères au moins (reçu vide) — à faire : le "
                             "donner, ou créer le compte sans mot de passe avec --lien" % MDP_MIN)
        return creer(conn_factory, args.email, mdp, args.profil,
                     superadmin=args.superadmin, root=root, **kw)
    if args.cmd == "lister":
        return lister(conn_factory, **kw)
    c = compte_ou_erreur(args.email)
    if args.cmd == "mdp":
        changer_mdp(conn_factory, c["id"], _mdp_depuis(args), **kw)
        return {"ok": True, "email": c["email"], "sessions": "fermées"}
    if args.cmd == "lien":
        code, lien = emettre_lien(conn_factory, c["id"], **kw)
        return _activation(public(c), code, lien, args.url)
    if args.cmd == "profil":
        modifier(conn_factory, c["id"], profil=args.profil, root=root, **kw)
    elif args.cmd == "superadmin":
        if args.retirer and _dernier_superadmin(conn_factory, c, **kw):
            raise ValueError(_DERNIER_SUPERADMIN % (c["email"], "lui retirer le rôle",
                                                    c["email"], c["email"]))
        modifier(conn_factory, c["id"], superadmin=not args.retirer, **kw)
    elif args.cmd == "desactiver":
        if _dernier_superadmin(conn_factory, c, **kw):
            raise ValueError(_DERNIER_SUPERADMIN % (c["email"], "le fermer", c["email"],
                                                    c["email"]))
        modifier(conn_factory, c["id"], actif=False, **kw)
    elif args.cmd == "activer":
        modifier(conn_factory, c["id"], actif=True, **kw)
        ligne = par_id(conn_factory, c["id"], **kw)
        if not c.get("actif") and ligne and ligne.get("mdp") == MDP_EN_ATTENTE:
            return _rouvert(ligne, root)
    elif args.cmd == "jetons":
        return {"email": c["email"], "jetons": jetons_de(conn_factory, c["id"], **kw)}
    elif args.cmd == "revoquer":
        if args.id is not None:
            # Un jeton d'un autre compte, inconnu, ou déjà révoqué : une
            # sortie 1 — un script qui enchaîne sur `&&` doit s'arrêter.
            if not revoquer(conn_factory, args.id, compte_id=c["id"], **kw):
                raise ValueError("accès %d inconnu pour %s, ou déjà révoqué"
                                 % (args.id, c["email"]))
            return {"ok": True, "id": args.id}
        revoquer_tous(conn_factory, c["id"], **kw)
        return {"ok": True, "email": c["email"], "jetons": "tous révoqués"}
    return public(par_id(conn_factory, c["id"], **kw))


def _activation(compte, code, lien, url):
    """La sortie de `creer --lien` et de `lien` : le compte, le code — ici,
    et nulle part ailleurs —, son échéance, et le lien entier si l'adresse
    du cockpit est connue (`--url`)."""
    return {"compte": compte,
            "activation": {"code": code, "expire_le": lien["expire_le"],
                           "lien": "%s/#activer=%s" % (url, code) if url else None}}


# Rouvert, un compte fermé est EN ATTENTE : sa fermeture lui a retiré son mot
# de passe (`modifier`). Le constat que disent la CLI (`activer`) et le socle
# (`PUT /api/comptes/{id}`), chacun avec son « à faire ».
ROUVERT_EN_ATTENTE = "compte rouvert, en attente : sa fermeture lui a retiré son mot de passe"


def _rouvert(compte, root):
    """La sortie d'`activer` quand le compte rouvert est EN ATTENTE : le
    compte, le constat (`detail`) et la commande exacte qui émet son lien
    (`a_faire`) — personne n'y entre avant qu'il soit suivi."""
    return {"compte": public(compte), "en_attente": True, "detail": ROUVERT_EN_ATTENTE,
            "a_faire": "crée-lui un lien, dans un terminal : %s — puis envoie-le à %s, et à "
                       "personne d'autre"
                       % (_ligne(root, ["lien", "--email", compte["email"]]), compte["email"])}


def _lisible(out, cmd=None):
    if isinstance(out, list):
        return "\n".join("%s  %s%s%s%s%s" % (c["email"], c["profil"],
                                            "  superadmin" if c.get("superadmin") else "",
                                            "  responsable de la BI" if c.get("responsable_bi")
                                            else "",
                                            "" if c.get("actif", True) else "  (désactivé)",
                                            "  (en attente d'activation)" if c.get("en_attente")
                                            else "")
                         for c in out) or (
            "aucun compte — à faire : le premier se crée %s" % _PREMIER_AU_COCKPIT)
    if isinstance(out, dict) and isinstance(out.get("ouverture"), dict):
        o = out["ouverture"]
        quand = "un seul usage, valable jusqu'au %s UTC" % str(o["expire_le"])[:16]
        if o.get("lien"):
            return "\n".join(["lien d'ouverture — %s :" % quand, "  %s" % o["lien"],
                              "à faire : ouvre-le dans ton navigateur et crée le premier compte ; "
                              "il ne s'affichera plus (un autre : `ouverture`, qui annule "
                              "celui-ci)"])
        return ("lien d'ouverture créé — %s. La page « Créer le premier compte » de %s s'est "
                "ouverte dans %s : la personne y saisit son email et choisit son mot de passe, que "
                "cette commande ne voit pas. Un autre lien : relance `ouverture` (il annule "
                "celui-ci)." % (quand, o["adresse"], o["ouverte_par"]))
    if isinstance(out, dict) and "jetons" in out and isinstance(out["jetons"], list):
        return "\n".join("%s  %s  %s  créé %s  expire %s%s" % (
            j["id"], j["nature"], j.get("client") or "-", j["cree_le"], j["expire_le"],
            "  RÉVOQUÉ" if j["revoque"] else "") for j in out["jetons"]) or "aucun jeton"
    if isinstance(out, dict) and isinstance(out.get("activation"), dict):
        a, qui = out["activation"], (out.get("compte") or {}).get("email") or "?"
        tete = ("compte créé : %s (%s) — il s'ouvrira quand la personne aura choisi son mot de "
                "passe avec ce lien"
                % (qui, (out.get("compte") or {}).get("profil")) if cmd == "creer"
                else "nouveau lien pour %s — le précédent est annulé ; le mot de passe actuel, "
                     "s'il y en a un, reste valable tant que ce lien n'a pas servi ; quand il "
                     "sert, toutes les sessions et clés d'API du compte se ferment" % qui)
        # L'échéance est celle que la base a rangée : sept jours pour un
        # premier lien, un jour pour un compte qui a déjà un mot de passe.
        quand = "un seul usage, valable jusqu'au %s" % str(a["expire_le"])[:16]
        if a.get("lien"):
            corps = ["lien d'activation — %s :" % quand, "  %s" % a["lien"]]
        else:
            # Relancer avec --url émettrait un AUTRE lien (et annulerait
            # celui-ci) : la ligne dit comment composer le lien d'ici.
            corps = ["code d'activation — %s :" % quand, "  %s" % a["code"],
                     "à faire : ajoute /#activer=%s à l'adresse du cockpit — c'est le lien "
                     "(la prochaine fois, --url https://… l'imprime entier)" % a["code"]]
        return "\n".join([tete] + corps + [
            "à faire : transmets ce lien à %s, et à personne d'autre — c'est là que se choisit "
            "le mot de passe ; il ne s'affichera plus (un autre : `lien --email %s`)" % (qui, qui)])
    if isinstance(out, dict) and out.get("en_attente") and isinstance(out.get("compte"), dict):
        c = out["compte"]
        return "%s (%s) — %s\nà faire : %s" % (c.get("email"), c.get("profil"), out["detail"],
                                              out["a_faire"])
    return json.dumps(out, ensure_ascii=False)


if __name__ == "__main__":
    sys.exit(main())
