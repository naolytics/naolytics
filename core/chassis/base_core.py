"""L'entrepôt et ses droits (MySQL) — le châssis (MANAGED par doctrine-core).

La ligne de commande, ses règles et ses sorties : `USAGE` et `EPILOG`.

Un schéma par source et par domaine, un utilisateur SQL par profil de
droits : c'est l'état que l'installation doit obtenir (étapes 2 et 3), et il
se prouve en RELISANT `SHOW GRANTS`, pas en rejouant des ordres. Ce module
joue ses ordres dans cet ordre, et pour ces raisons :

- **le GRANT avant le REVOKE, puis le GRANT encore.** GRANT et REVOKE sont
  commités chacun de leur côté : un REVOKE qui passe suivi d'un GRANT qui
  échoue (base mal nommée, administrateur insuffisant) enferme
  l'utilisateur dehors — et le cockpit qui s'en sert perd l'accès, sans
  retour arrière. Le premier GRANT prouve que l'utilisateur existe et que
  l'administrateur sait accorder ;
- **`REVOKE ALL PRIVILEGES, GRANT OPTION FROM u`**, jamais `ON *.*` : la
  forme globale laisse intacts les droits accordés par base, et c'est
  précisément ainsi qu'un utilisateur SQL créé par l'API ou la console
  DigitalOcean voit TOUT le cluster — rien ne le signale, aucune erreur ne
  se produit, tant que personne n'en profite ;
- **un nom de schéma s'écrit dans le MODE DU SERVEUR, qui se LIT**
  (`SELECT @@partial_revokes`, que tout compte lit : `jokers_du_serveur`
  — jamais supposé). `partial_revokes` INACTIF (MySQL communautaire par
  défaut ; MariaDB et un MySQL d'avant la 8.0.16, qui n'ont pas la
  variable) : dans un GRANT de schéma, MySQL lit le nom comme un motif de
  LIKE, où `_` vaut n'importe quel caractère — `dwh_ventes`.* donnerait
  aussi `dwhxventes`, toute autre base du serveur de même forme,
  `m_sql`.* la base `mysql` (les
  empreintes des mots de passe du cluster), `e_l_meta`.* la base méta
  `etl_meta` : le schéma s'accorde sous son nom ÉCHAPPÉ (``GRANT SELECT
  ON `dwh\\_ventes`.*``), qui ne couvre que lui, et SHOW GRANTS se relit
  déséchappé. `partial_revokes` ACTIF (les services managés) : MySQL ne
  lit plus AUCUN joker dans un nom de base — il est LITTÉRAL, et
  `dwh\\_ventes` y nommerait une base au nom portant une barre oblique,
  qui n'existe pas (l'utilisateur ne lirait rien) : le schéma s'accorde
  sous son nom tel quel, SHOW GRANTS se relit tel quel — un `\\_` y est
  un caractère du nom, un droit sur une AUTRE base, dit comme tel —, et
  aucune notion de motif ne s'y applique. Un nom de table ne s'échappe
  jamais : un GRANT de table ne le lit pas comme un motif ;
- **un droit accordé sous un nom non échappé, par un REVOKE ciblé** (sous
  jokers) : un utilisateur
  qui ne porte rien d'autre en trop que des schémas attendus accordés
  sous leur nom tel quel reçoit GRANT (le nom échappé), REVOKE du seul
  motif (le nom tel qu'accordé), GRANT — pas le REVOKE global, que
  l'administrateur d'une base managée se voit refuser (3879). Sous
  `partial_revokes` actif, un nom tel quel est le bon : rien à rejouer ;
- **une ligne d'hôte à la fois** (`--hote`, `%` par défaut) : les autres
  lignes du même nom gardent leurs droits, et la relecture le dit ;
- **pas de `FLUSH PRIVILEGES`** : inutile après GRANT/REVOKE, il exige
  `RELOAD` qu'un administrateur managé n'a pas, et son échec ferait lire
  « échec » sur une exécution réussie ;
- **le juge est l'état final** : `SHOW GRANTS` relu est comparé à
  l'attendu — USAGE global, `SELECT` sur chaque schéma lu, `ALL
  PRIVILEGES` sur chaque schéma écrit, `SELECT` sur chaque table lue
  (`--lit-table`), rien d'autre. Une ligne qu'on ne sait pas reconnaître
  compte comme « en trop » : mieux vaut un opérateur qui regarde qu'un
  « fait » qui ment. Un droit de schéma se juge par son nom TEL
  QU'ACCORDÉ, lu dans le mode du serveur, jamais par ce qu'il couvre
  aujourd'hui : sous jokers, accordé hier sous un motif (`dwh_ventes`.*),
  il n'est pas « déjà conforme » et se rejoue échappé ; resté après un
  REVOKE global refusé (autre chose était en trop), il est un échec, son
  REVOKE ciblé dit. Sous `partial_revokes` actif, un nom échappé relu est
  une autre base : en trop, et le nom simple manque.

Les secrets ne passent jamais par la sortie. L'URL d'administration vient
de la variable `DOCTRINE_ADMIN_DB_URL` et n'est jamais imprimée. Le mot de
passe d'un utilisateur est tiré ici (`secrets.token_urlsafe(24)`), écrit
dans `.env` sous `--env VAR` dès que l'utilisateur l'a reçu, et n'apparaît
nulle part ailleurs : le plan et la sortie disent `***`, les messages
d'erreur du serveur sont caviardés.

`utilisateur` est rejouable : un utilisateur absent est créé avec son mot
de passe ; un utilisateur présent garde le sien et seuls ses droits sont
remis à l'attendu — le REVOKE retire tout ce que l'attendu ne liste pas.
`--lit-table schema.table` donne `SELECT` sur UNE table : c'est ainsi
qu'un profil lit le rapport de conformité (`<base méta>.conformite_reports`)
sans le reste de la base méta. MySQL refuse un droit sur une table
absente : la commande le dit avant d'écrire quoi que ce soit.

**Le badge, et qui écrit.** L'utilisateur SQL du badge (`BI_DATABASE_URL`)
est celui de l'ETL et du cockpit : il écrit `raw_`, `dwh_` et la base méta,
où le châssis crée ses tables et range ses caches — réduit, il éteint
l'instance (les tables méta ne se créent plus, toute requête authentifiée
répond 503, l'ETL et le cache n'écrivent plus). `utilisateur` ne le donne
jamais à un profil et ne le réduit jamais : sous une autre variable que la
sienne, il refuse d'y toucher (le geste : un lecteur à part) ; sous `--env
BI_DATABASE_URL`, `--ecrit` doit porter la base méta, et cette variable ne
reçoit jamais un lecteur. Aucun drapeau ne lève ces refus ; l'entretien du
badge (`--ecrit raw_…,dwh_…,<base méta> --env BI_DATABASE_URL`,
`--rotation`) reste permis. Un autre utilisateur qui écrit AUJOURD'HUI — où
que ce soit : un schéma métier, la base méta, une de leurs tables, un droit
global — ne perd une écriture que l'attendu (`--ecrit`) ne garde pas que
sur `--retire-ecriture`, dit en connaissance de cause. La variable d'un
profil déclaré ne reçoit jamais la base méta entière (`--lit`, `--ecrit`) :
le rapport de conformité se donne table seule.

La base méta est celle de `.doctrine.json` (`meta_db`, `meta_prefix`) —
sauf en démonstration, où `meta_db` y nomme la SQLite (`main`) : les
utilisateurs se créent avant que la démonstration ne s'arrête, et
l'entrepôt porte alors `BI_META_DB`, à défaut `etl_meta`.

`verifier` se connecte sous CHAQUE profil de `.doctrine.json` (son
`url_env`), relit ses `SHOW GRANTS` et ses `SHOW DATABASES`, et signale le
profil qui voit plus que ses schémas — droits globaux, `GRANT OPTION`, ou
une base visible hors de ses droits — et celui qui lit la base méta : en
entier (un droit sur le schéma : comptes, jetons, journaux, cache des KPI),
ou l'une de ses tables sensibles (`db_core.TABLES_META_SENSIBLES`). Sous
une base unique à préfixe (`meta_prefix`), la base métier porte les tables
méta : un droit sur tout le schéma les donne aussi. Il échoue aussi le
profil dont l'utilisateur SQL est celui du badge, ou écrit — où que ce
soit, un schéma métier aussi — et sa consigne n'est alors jamais de
réduire cet utilisateur sur place : un lecteur à part, sa nouvelle URL
reportée dans le déploiement (web et MCP) et prouvée en production (sous un
compte du profil, `SELECT CURRENT_USER()` rend le lecteur : la preuve de ce
poste ne voit pas le déploiement) ; rien de retiré au badge ; à un autre
utilisateur qui écrit, une fois la nouvelle URL en service, `DROP USER`
s'il ne sert plus, sinon `utilisateur <ancien> … --retire-ecriture`. Le
mode du serveur s'y lit aussi, sous la connexion du profil. Sous jokers,
un droit de schéma encore accordé sous un motif de LIKE qui ne couvre
rien aujourd'hui ne fait pas échouer : le profil reste `ok`, une note le
dit, avec sa consigne (rejouer ses droits). Sous `partial_revokes` actif,
aucun motif ; un droit de schéma accordé sous un nom ÉCHAPPÉ fait échouer
le profil : il désigne une autre base, et le profil ne lit pas celle
qu'il nomme.

Ce que `utilisateur` fait existe aussi en DONNÉES, sans rien imprimer —
`etat_utilisateur` (lire), `jouer_utilisateur` (écrire, relire) —, et
`supprimer_utilisateur` fait `DROP USER` avec les mêmes gardes : c'est ce
qu'emploie l'onglet « Profils » du cockpit du poste (`profils_core`), qui
ne capture jamais la sortie standard. Les deux accordent un schéma dans
le mode du serveur, lu à chaque fois (`nom_de_schema`) : la commande que
la doctrine fait jouer pour chaque badge et chaque profil, comme la page.

Stdlib uniquement à l'import (pymysql chargé à la connexion), Python 3.9.
"""
import argparse
import json
import os
import re
import secrets
import sys
from urllib.parse import quote

from . import cli_core, db_core, secret
from .sync import config as _config

ADMIN_ENV = "DOCTRINE_ADMIN_DB_URL"

USAGE = """\
L'entrepôt et ses droits (MySQL) : un schéma par source et par domaine, un
utilisateur SQL par profil, ses droits relus par SHOW GRANTS.

  .venv/bin/python -m core.base_core schemas raw_<source> dwh_<domaine> etl_meta [--oui]
  .venv/bin/python -m core.base_core utilisateur NOM [--lit s1,s2] [--ecrit s3,…]
        [--lit-table schema.table,…] --env VAR [--hote %] [--rotation]
        [--retire-ecriture] [--oui]
  .venv/bin/python -m core.base_core droits NOM [--hote H] [--json]
  .venv/bin/python -m core.base_core verifier [--json]
  options : [--root DIR] ; schemas, utilisateur, droits : [--admin VAR]
"""

EPILOG = """\
Sans --oui, rien ne se crée ni ne se modifie : la commande lit l'état et
affiche le plan. Tu le montres au client ; avec son oui, tu relances avec
--oui.

L'URL d'administration vient de %s (l'environnement,
puis .env) : le client l'enregistre lui-même, avec core.secret ouvrir, ou
poser.

--rotation : l'ancien mot de passe ne marche plus aussitôt, et la nouvelle URL
se reporte dans le déploiement.

Sorties : 0 fait, ou plan affiché · 1 refus (nom invalide, URL
d'administration absente, connexion refusée, droits relus différents de
l'attendu) · 2 erreur interne.
""" % ADMIN_ENV

# Le badge : l'URL de l'utilisateur SQL de l'ETL et du cockpit (`etl/db_dwh.py`
# et `bi/db.py` du squelette), qui écrit `raw_`, `dwh_` et la base méta.
BADGE_ENV = "BI_DATABASE_URL"
SCHEMA_RX = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
# Une table de `--lit-table` : entre backticks dans le GRANT, elle se valide d'abord.
TABLE_RX = re.compile(r"^[A-Za-z0-9_]{1,64}$")
UTILISATEUR_RX = re.compile(r"^[a-z][a-z0-9_]{0,31}$")      # 32 caractères au plus (MySQL 8)
HOTE_RX = re.compile(r"^[A-Za-z0-9_.%-]{1,255}$")
# Les schémas du serveur : un droit dessus n'est jamais celui d'un profil.
RESERVES = {"mysql", "sys", "information_schema", "performance_schema"}
# Des utilisateurs SQL dont un REVOKE ALL couperait l'administration elle-même.
UTILISATEURS_PROTEGES = {"root", "doadmin"}
# Les variables qu'un `--env` ne doit jamais écraser.
VARIABLES_PROTEGEES = {ADMIN_ENV, _config.TOKEN_ENV}
CHARSET = "utf8mb4"
COLLATION = "utf8mb4_unicode_ci"
MDP_OCTETS = 24
SCHEMA_URL = "mysql"
# Visibles de tout utilisateur SQL, quels que soient ses droits.
TOUJOURS_VISIBLES = {"information_schema", "performance_schema"}
# `meta_db` d'une instance en démonstration (`sync.amorcage`) : le schéma de
# la SQLite, pas une base de l'entrepôt.
META_DB_DEMO = "main"

LECTURE, ECRITURE = "lecture", "ecriture"
PRIVILEGES = {LECTURE: frozenset({"SELECT"}), ECRITURE: frozenset({"ALL PRIVILEGES"})}
# Ce qui écrit une ligne ou change une table. Qui détient l'un de ces
# privilèges, où que ce soit — un schéma métier, la base méta —, écrit : ce
# n'est jamais un profil de lecture, et on ne le réduit pas sans le savoir.
PRIVILEGES_D_ECRITURE = frozenset({
    "ALL PRIVILEGES", "INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "ALTER", "INDEX",
    "CREATE VIEW", "TRIGGER", "CREATE TEMPORARY TABLES", "EVENT", "CREATE ROUTINE",
    "ALTER ROUTINE", "DELETE HISTORY"})

# « There is no such grant defined for user » : sur SHOW GRANTS,
# l'utilisateur n'existe pas ; sur REVOKE, il n'avait rien à retirer — le
# résultat recherché, pas un échec.
ERR_NO_GRANT = 1141
# « Operation CREATE USER / ALTER USER failed » : l'utilisateur existe déjà,
# ou n'existe pas.
ERR_CANNOT_USER = 1396
# Base managée : l'administrateur n'est pas superutilisateur et `REVOKE ALL
# PRIVILEGES` balaie aussi des schémas du service (`sys`, `mysql`) qui ne
# lui appartiennent pas : il se voit refuser, même pour un utilisateur déjà
# restreint.
ERR_ACCES_REFUSE = 3879
# « Unknown system variable » : `SELECT @@partial_revokes` sur un serveur qui
# n'a pas la variable — MariaDB, un MySQL d'avant la 8.0.16 —, où un nom de
# base d'un GRANT de schéma lit TOUJOURS ses jokers.
ERR_VARIABLE_INCONNUE = 1193


class DroitsIncomplets(ValueError):
    """L'état relu n'est pas celui qu'on voulait, ou un ordre a été refusé."""


# ── les ordres, sans connexion ──────────────────────────────────────────────

def valider_schemas(noms):
    """Les noms de schéma validés (`^[a-z][a-z0-9_]{0,63}$`, hors schémas du
    serveur), dédoublés dans l'ordre. ValueError sinon : un identifiant SQL
    ne se passe pas en paramètre lié, il se VALIDE."""
    out = []
    for n in noms:
        n = (n or "").strip()
        if not SCHEMA_RX.match(n):
            raise ValueError("nom de schéma invalide : %r (attendu : minuscules, chiffres "
                             "et _, 64 caractères au plus, une lettre d'abord)" % n)
        if n in RESERVES:
            raise ValueError("%s est un schéma du serveur, pas de l'entrepôt" % n)
        if n not in out:
            out.append(n)
    return out


def liste_schemas(texte):
    """`s1,s2` → ['s1', 's2'] validés ; vide → []."""
    return valider_schemas([x for x in (texte or "").split(",") if x.strip()])


def liste_tables(texte):
    """`s.t,s2.t2` → [('s', 't'), ('s2', 't2')] validés, dédoublés dans
    l'ordre ; vide → []. Le schéma suit la règle de `valider_schemas`, la
    table `TABLE_RX` : un identifiant SQL ne se passe pas en paramètre lié,
    il se VALIDE."""
    out = []
    for x in (texte or "").split(","):
        x = x.strip()
        if not x:
            continue
        schema, point, table = x.partition(".")
        if not point or not TABLE_RX.match(table):
            raise ValueError("table invalide : %r (attendu : schema.table — lettres, chiffres "
                             "et _, 64 caractères au plus)" % x)
        cle = (valider_schemas([schema])[0], table)
        if cle not in out:
            out.append(cle)
    return out


def attendu(lit=(), ecrit=(), tables=()):
    """{schéma: lecture|ecriture, (schéma, table): lecture} — un schéma écrit
    est aussi lu (ALL PRIVILEGES comprend SELECT) : il ne figure qu'une fois,
    en écriture. Une table ne se donne qu'en lecture : c'est la forme qui
    ouvre UNE table de la base méta (le rapport de conformité) sans le
    reste."""
    out = {s: LECTURE for s in lit}
    out.update({s: ECRITURE for s in ecrit})
    out.update({tuple(c): LECTURE for c in tables})
    return out


def echapper_motif(nom):
    """`dwh_ventes` → `dwh\\_ventes` : le nom d'un GRANT de SCHÉMA sur un
    serveur qui y lit un motif de LIKE (`_` : n'importe quel caractère, `%`
    : n'importe quelle suite — `partial_revokes` inactif), ramené à ce seul
    nom ; la barre oblique inverse, qui échappe, l'est aussi. Sous
    `partial_revokes` actif, il ne s'emploie pas : le nom y est littéral
    (`nom_de_schema`)."""
    return re.sub(r"([\\_%])", r"\\\1", nom)


def nom_de_schema(nom, jokers):
    """Le nom d'un schéma tel qu'un GRANT de SCHÉMA l'écrit sur CE serveur
    (`jokers` : `jokers_du_serveur`) — ÉCHAPPÉ quand il y lit des jokers
    (`dwh\\_ventes` : tel quel, `dwh_ventes` donnerait aussi `dwhxventes`),
    TEL QUEL quand il est littéral (`partial_revokes` actif : échappé, il
    nommerait une autre base, barre oblique comprise, et ne donnerait pas
    `dwh_ventes`)."""
    return echapper_motif(nom) if jokers else nom


def _objet(cle, jokers):
    """Le niveau d'un droit, en SQL : `s`.* pour un schéma, son nom dans le
    mode du serveur (`nom_de_schema` : échappé sous jokers, tel quel sous
    `partial_revokes` actif) ; `s`.`t` pour une table, qui ne s'échappe
    jamais : un GRANT de table ne lit pas le nom de son schéma comme un
    motif."""
    if isinstance(cle, tuple):
        return "`%s`.`%s`" % cle
    return "`%s`.*" % nom_de_schema(cle, jokers)


def _schemas_vises(droits):
    """Les schémas que l'attendu touche, tables comprises, dans l'ordre."""
    out = []
    for cle in droits:
        s = cle[0] if isinstance(cle, tuple) else cle
        if s not in out:
            out.append(s)
    return out


def utilisateur_sql(nom, hote):
    """`'nom'@'hote'` : l'utilisateur SQL tel que GRANT et REVOKE le nomment."""
    return "'%s'@'%s'" % (nom, hote)


def ordres_schemas(noms):
    return ["CREATE DATABASE IF NOT EXISTS `%s` CHARACTER SET %s COLLATE %s"
            % (n, CHARSET, COLLATION) for n in noms]


def ordres_droits(nom, hote, droits, jokers):
    """Les GRANT de l'attendu, dans son ordre : les schémas, puis les tables,
    les noms de schéma dans le mode du serveur (`_objet` : échappés sous
    jokers, tels quels sous `partial_revokes` actif) — sur les deux chemins,
    la commande `utilisateur` comme la page Profils (`profils_core`) :
    celle-là est la consigne de la doctrine pour chaque badge et chaque
    profil."""
    cible = utilisateur_sql(nom, hote)
    return ["GRANT %s ON %s TO %s" % (", ".join(sorted(PRIVILEGES[nature])),
                                      _objet(cle, jokers), cible)
            for cle, nature in droits.items()]


def ordre_revoke(nom, hote):
    # Tous les NIVEAUX, pas seulement le global : `REVOKE ALL PRIVILEGES ON
    # *.*` laisse intacts les droits par base et ne retire pas GRANT OPTION.
    return "REVOKE ALL PRIVILEGES, GRANT OPTION FROM %s" % utilisateur_sql(nom, hote)


def ordres_revoke_noms(nom, hote, grants, noms, jokers):
    """Les REVOKE CIBLÉS qui retirent, des schémas `noms`, le seul nom que ce
    serveur ne lit pas comme ce schéma (`noms_a_reprendre`), TEL
    QU'ACCORDÉ — sous jokers, le motif (`dwh_ventes`) ; sous
    `partial_revokes` actif, le nom échappé (`dwh\\_ventes`, une autre
    base) —, jamais le nom juste, qui reste : un REVOKE ne retire que le
    droit dont le nom est écrit pareil. Ce que l'administrateur d'une base
    managée peut jouer : il se voit refuser le REVOKE global (3879)."""
    cible = utilisateur_sql(nom, hote)
    a_reprendre = noms_a_reprendre(grants, jokers)
    return ["REVOKE ALL PRIVILEGES ON `%s`.* FROM %s" % (b, cible)
            for n in noms for b in a_reprendre.get(n, ())]


def ordres_a_jouer(nom, hote, droits, etat):
    """Les ordres de droits que l'état (`etat_utilisateur`) appelle, dans
    leur ordre et dans le mode du serveur qu'il a lu (`etat["jokers"]`) —
    ceux que le plan montre et que `jouer_utilisateur` joue, par la
    commande comme par la page : rien s'il est conforme ; sinon GRANT →
    REVOKE → GRANT, le REVOKE ciblé du seul nom à reprendre (le motif sous
    jokers, le nom échappé sous `partial_revokes` actif) quand l'attendu ne
    porte rien d'autre en trop (`revokes_noms`), le REVOKE global sinon."""
    if etat["conforme"]:
        return []
    grants = ordres_droits(nom, hote, droits, etat["jokers"])
    return grants + (list(etat.get("revokes_noms") or ()) or [ordre_revoke(nom, hote)]) + grants


def ordre_mot_de_passe(nom, hote, mot_de_passe, rotation):
    """(ordre exécuté, ordre affiché) — CREATE USER, ou ALTER USER pour une
    rotation ; le second ne porte jamais le mot de passe."""
    # Concaténé, pas formaté : l'hôte `%` de l'utilisateur ferait d'un second
    # `%` une directive de format (le piège que `_requete` évite côté pilote).
    tete = "%s %s IDENTIFIED BY '" % ("ALTER USER" if rotation else "CREATE USER",
                                      utilisateur_sql(nom, hote))
    return tete + mot_de_passe + "'", tete + "***'"


def mot_de_passe():
    """`secrets.token_urlsafe(24)` : 32 caractères [A-Za-z0-9_-], rien à
    échapper ni dans le SQL ni dans l'URL."""
    return secrets.token_urlsafe(MDP_OCTETS)


def url_utilisateur(admin_cfg, nom, mdp=None):
    """L'URL de l'utilisateur : l'hôte et le port de l'URL d'administration,
    sans base par défaut (les requêtes nomment leur schéma), `ssl-mode`
    repris de l'URL d'administration, `REQUIRED` à défaut. Sans `mdp` : la
    forme affichable, `***` à la place du mot de passe."""
    hote = admin_cfg["host"]
    if ":" in hote:
        hote = "[%s]" % hote
    ssl = admin_cfg.get("ssl_mode") or "REQUIRED"
    return "%s://%s:%s@%s:%d/?ssl-mode=%s" % (SCHEMA_URL, nom,
                                                quote(mdp, safe="") if mdp else "***", hote,
                                                int(admin_cfg["port"]), ssl)


# ── la lecture de SHOW GRANTS ───────────────────────────────────────────────

_GRANT_RX = re.compile(r"^GRANT\s+(?P<privs>.+?)\s+ON\s+(?P<objet>\S+)\s+TO\s+", re.I | re.S)
_SCHEMA_OBJET = re.compile(r"^`?(?P<nom>(?:[^`\\]|\\.)+?)`?\.\*$")
# Une table nommée dans son schéma, `s`.`t` : le point qui sépare est le
# seul hors des noms — un nom qui en porte un ne se découpe pas, il reste
# « hors ».
_TABLE_OBJET = re.compile(r"^`?(?P<schema>(?:[^`\\.]|\\.)+)`?\.`?(?P<table>(?:[^`\\.]|\\.)+)`?$")
# Sous `ANSI_QUOTES` — le mode ANSI qu'impose un cluster managé —, SHOW
# GRANTS cite les noms entre guillemets doubles : `"dwh_ventes".*` au lieu
# de `` `dwh_ventes`.* ``. Lu tel quel, le nom garderait ses guillemets, ne
# ressemblerait plus à aucune base, et `verifier` verrait chaque base accordée
# « hors de ses droits ». L'objet se ramène donc aux backticks AVANT d'être
# lu, pour qu'un nom se relise pareil dans les deux modes ; un guillemet
# doublé (`""`, échappement ANSI) redevient un guillemet.
_ANSI_IDENT = re.compile(r'"((?:[^"]|"")*)"')


def _objet_lu(m):
    """L'objet d'une ligne GRANT (`_GRANT_RX`), cité en backticks quel que
    soit le mode de citation du serveur."""
    return _ANSI_IDENT.sub(lambda x: "`%s`" % x.group(1).replace('""', '"'), m.group("objet"))


def _privileges(texte):
    out = set()
    for p in texte.split(","):
        p = " ".join(p.strip().upper().split())
        out.add("ALL PRIVILEGES" if p == "ALL" else p)
    return frozenset(out)


def _desechapper(nom):
    """`dwh\\_ventes` → `dwh_ventes` : SHOW GRANTS rend le nom tel
    qu'accordé, échappement des jokers compris."""
    return re.sub(r"\\(.)", r"\1", nom)


def _nom_lu(brut, jokers):
    """Le nom d'un droit de SCHÉMA tel que SHOW GRANTS le rend (`brut`), lu
    dans le mode du serveur : déséchappé sous jokers (`dwh\\_ventes` →
    `dwh_ventes`, ce seul schéma), tel quel sous `partial_revokes` actif —
    la barre oblique y est un caractère du nom : `dwh\\_ventes` y est une
    AUTRE base que `dwh_ventes`."""
    return _desechapper(brut) if jokers else brut


def _un_nom_echappe(nom, jokers):
    """Sous `partial_revokes` actif, un nom de schéma relu (`_nom_lu`) qui
    porte un échappement : la barre oblique en est un caractère, et il ne
    désigne pas le schéma que, déséchappé, il nommerait — un droit
    accordé échappé sans égard au mode du serveur."""
    return not jokers and _desechapper(nom) != nom


def _nom_de_table_sur(nom):
    """Un nom de schéma ou de table qu'un droit de TABLE peut porter tel
    quel : ni joker, ni backtick, ni point, ni astérisque, ni barre
    oblique inverse restée après le déséchappement."""
    return bool(nom) and not any(c in nom for c in "%`.*\\")


def analyser(grants, jokers):
    """Les lignes de SHOW GRANTS → `{"usage": bool, "schemas": {schéma:
    frozenset(privilèges)}, "tables": {(schéma, table): frozenset({"SELECT"})},
    "hors": [lignes]}`, lues dans le mode du serveur (`jokers` :
    `jokers_du_serveur`).

    Le nom d'un droit de SCHÉMA se relit déséchappé sous jokers
    (`dwh\\_ventes` → `dwh_ventes`), tel quel sous `partial_revokes` actif
    (`_nom_lu` : `dwh\\_ventes` y est une autre base que `dwh_ventes`, et
    `%` un caractère du nom, pas un joker). Un droit de TABLE se reconnaît
    quand il n'accorde que `SELECT` : c'est la forme qui donne à un profil
    une table de la base méta (le rapport de conformité) sans le reste, et
    `verifier` doit pouvoir la juger au lieu de la jeter ; son nom se relit
    déséchappé (`etl\\_meta` → `etl_meta`) dans les deux modes — un GRANT
    de table ne lit jamais de joker. Est « hors » tout le reste : privilège
    global, `WITH GRANT OPTION`, droit de table autre que `SELECT`, droit
    de colonne, rôle, proxy, révocation partielle, joker dans un nom (sous
    jokers)."""
    out = {"usage": False, "schemas": {}, "tables": {}, "hors": []}
    for g in grants:
        ligne = " ".join(str(g).split())
        haut = ligne.upper()
        m = _GRANT_RX.match(ligne)
        if not m or "WITH GRANT OPTION" in haut or "(" in m.group("privs"):
            out["hors"].append(ligne)
            continue
        privs, objet = _privileges(m.group("privs")), _objet_lu(m)
        if objet == "*.*":
            if privs == {"USAGE"}:
                out["usage"] = True
            else:
                out["hors"].append(ligne)
            continue
        s = _SCHEMA_OBJET.match(objet)
        if s:
            nom = _nom_lu(s.group("nom"), jokers)
            if nom and "`" not in nom and not (jokers and "%" in nom):
                out["schemas"][nom] = out["schemas"].get(nom, frozenset()) | privs
                continue
        else:
            t = _TABLE_OBJET.match(objet)
            cle = (_desechapper(t.group("schema")), _desechapper(t.group("table"))) if t else None
            if cle and privs == PRIVILEGES[LECTURE] and all(_nom_de_table_sur(n) for n in cle):
                out["tables"][cle] = privs
                continue
        out["hors"].append(ligne)
    return out


def _noms_accordes(grants):
    """{nom déséchappé: [noms tels que SHOW GRANTS les rend]} des droits de
    SCHÉMA de ces lignes — `dwh_ventes` et `dwh\\_ventes` se rangent sous le
    même nom, mais ne se retirent ni ne couvrent pareil : sous jokers, le
    premier est un motif, le second ce seul nom ; sous `partial_revokes`
    actif, le premier est ce seul nom, le second une autre base."""
    out = {}
    for g in grants or ():
        m = _GRANT_RX.match(" ".join(str(g).split()))
        s = _SCHEMA_OBJET.match(_objet_lu(m)) if m else None
        if s:
            brut = s.group("nom")
            noms = out.setdefault(_desechapper(brut), [])
            if brut not in noms:
                noms.append(brut)
    return out


def _sans_les_noms(grants, bruts):
    """Ces lignes de SHOW GRANTS, moins les droits de SCHÉMA accordés sous
    l'un des noms `bruts` (tels qu'accordés) — seulement ceux qu'`analyser`
    lit comme un droit de schéma : une ligne `WITH GRANT OPTION`, ou de
    colonne, reste (un REVOKE ciblé du nom ne retirerait pas tout)."""
    bruts = set(bruts)
    out = []
    for g in grants or ():
        ligne = " ".join(str(g).split())
        m = _GRANT_RX.match(ligne)
        s = _SCHEMA_OBJET.match(_objet_lu(m)) if m else None
        if (s and s.group("nom") in bruts and "WITH GRANT OPTION" not in ligne.upper()
                and "(" not in m.group("privs")):
            continue
        out.append(g)
    return out


def noms_en_motif(grants, jokers):
    """Sous jokers (`partial_revokes` inactif), les droits de SCHÉMA de ces
    lignes accordés sous un nom que MySQL lit comme un motif de LIKE plus
    large que lui : le nom tel qu'accordé n'est pas son échappé
    (`echapper_motif`) — `dwh_ventes`, `dwh%` → `{nom déséchappé: [noms
    tels qu'accordés]}`. Vide : chaque droit de schéma ne donne que sa
    base. Qu'il couvre une autre base AUJOURD'HUI ne compte pas
    (`bases_sous_motif` le dit) : une base de même forme peut naître demain,
    et le droit la donnerait
    sans bruit. Sous `partial_revokes` actif, toujours vide : aucun nom n'y
    est un motif, rien n'est à rejouer."""
    return noms_a_reprendre(grants, jokers) if jokers else {}


def noms_echappes(grants, jokers):
    """Sous `partial_revokes` actif, les droits de SCHÉMA de ces lignes
    accordés sous un nom ÉCHAPPÉ — `dwh\\_ventes`, accordé échappé sans égard
    au mode du serveur → `{nom déséchappé: [noms tels qu'accordés]}`.
    Ce serveur lit le nom tel quel : la barre oblique en est un caractère,
    le droit désigne une AUTRE base, et `dwh_ventes` ne se lit pas par lui
    — le droit se répare : le nom simple accordé, puis le nom échappé
    retiré. Sous jokers, toujours vide : un nom échappé y est le bon."""
    return {} if jokers else noms_a_reprendre(grants, jokers)


def noms_a_reprendre(grants, jokers):
    """{schéma: [noms tels qu'accordés]} des droits de SCHÉMA de ces lignes
    dont le nom tel qu'accordé n'est pas celui que CE serveur lit comme ce
    seul schéma (`nom_de_schema`) : sous jokers, un MOTIF (`noms_en_motif`)
    ; sous `partial_revokes` actif, un nom ÉCHAPPÉ (`noms_echappes`). Vide :
    chaque droit de schéma porte le nom juste."""
    out = {}
    for nom, bruts in _noms_accordes(grants).items():
        autres = [b for b in bruts if b != nom_de_schema(nom, jokers)]
        if autres:
            out[nom] = autres
    return out


def bases_sous_motif(grants, noms, jokers):
    """{base: schéma accordé} pour chaque base de `noms` qu'un droit de
    SCHÉMA de ces lignes donne SANS la nommer : sous jokers, son nom, tel
    qu'accordé, est un motif de LIKE qui la couvre (`dwh_ventes`.* couvre
    `dwhxventes`, `%`.* tout). Vide : chaque droit de schéma ne donne que
    sa base — toujours sous `partial_revokes` actif, où un nom est
    littéral."""
    if not jokers:
        return {}
    out = {}
    accordes = _noms_accordes(grants)
    for b in noms:
        for nom, bruts in sorted(accordes.items()):
            if nom.lower() != b.lower() and any(_motif_couvre(x, b, jokers) for x in bruts):
                out[b] = nom
                break
    return out


def _motif_couvre(motif, nom, jokers):
    """Le nom de base d'un droit de SCHÉMA, tel que SHOW GRANTS le rend,
    couvre-t-il la base `nom` ? Sous jokers (`partial_revokes` inactif),
    MySQL lit le nom comme un motif de LIKE : `%` vaut n'importe quelle
    suite, `_` n'importe quel caractère, `\\` échappe le suivant
    (`etl\\_meta`, `etl%`, `%`). Sous `partial_revokes` actif, il est
    littéral : il ne couvre que la base de même nom, barre oblique
    comprise. Sans égard à la casse : un serveur insensible à la casse lit
    la même base."""
    if not jokers:
        return motif.lower() == nom.lower()
    rx, i = [], 0
    while i < len(motif):
        c = motif[i]
        if c == "\\" and i + 1 < len(motif):
            rx.append(re.escape(motif[i + 1]))
            i += 2
            continue
        rx.append(".*" if c == "%" else "." if c == "_" else re.escape(c))
        i += 1
    return re.fullmatch("".join(rx), nom, re.I | re.S) is not None


def _lignes_d_ecriture(grants, jokers):
    """Chaque ligne de SHOW GRANTS qui ÉCRIT (`PRIVILEGES_D_ECRITURE`, droit
    de colonne compris), dans leur ordre → `(lu, privilèges, niveau, schéma,
    table)` : `lu` l'objet tel qu'il se dit, le nom d'un schéma lu dans le
    mode du serveur (`_nom_lu` : `etl_meta.*` sous jokers, `etl\\_meta.*`
    resté tel quel sous `partial_revokes` actif), celui d'une table
    déséchappé (`dwh_ventes.t`), ou `*.*` ; `niveau` « global » (`*.*`),
    « schema » (`schéma` : le nom tel que SHOW GRANTS le rend — sous
    jokers, un motif de LIKE), « table » (`schéma` et `table` déséchappés)
    ou « autre ». Un rôle, dont les droits ne se lisent pas ici, n'y est
    pas — le REVOKE ne le retire pas non plus."""
    for g in grants or ():
        m = _GRANT_RX.match(" ".join(str(g).split()))
        if not m:
            continue
        ecrit = _privileges(re.sub(r"\([^)]*\)", "", m.group("privs"))) & PRIVILEGES_D_ECRITURE
        if not ecrit:
            continue
        objet = _objet_lu(m)
        s, t = _SCHEMA_OBJET.match(objet), _TABLE_OBJET.match(objet)
        if objet == "*.*":
            yield objet, ecrit, "global", None, None
        elif s:
            yield "%s.*" % _nom_lu(s.group("nom"), jokers), ecrit, "schema", s.group("nom"), None
        elif t:
            schema, table = _desechapper(t.group("schema")), _desechapper(t.group("table"))
            yield "%s.%s" % (schema, table), ecrit, "table", schema, table
        else:
            yield objet, ecrit, "autre", None, None


def _dit(lu, privileges):
    return "%s : %s" % (lu, ", ".join(sorted(privileges)))


def ecritures(grants, jokers):
    """Les droits d'ÉCRITURE (`PRIVILEGES_D_ECRITURE`) que ces lignes de SHOW
    GRANTS donnent, OÙ QUE CE SOIT — un schéma métier, la base méta, une
    table, une colonne, le droit global → [« objet : privilèges »], dans
    leur ordre, les noms lus dans le mode du serveur (`dwh_ventes.* : ALL
    PRIVILEGES` : `_lignes_d_ecriture`) ; vide : l'utilisateur ne fait que
    lire. Un profil de lecture n'écrit nulle part : qui écrit n'est jamais
    le sien (`verifier_profil`)."""
    return [_dit(lu, ecrit) for lu, ecrit, _, _, _ in _lignes_d_ecriture(grants, jokers)]


def ecritures_meta(grants, meta, jokers):
    """Les droits d'ÉCRITURE (`PRIVILEGES_D_ECRITURE`) que ces lignes de SHOW
    GRANTS donnent sur la base méta → [« objet : privilèges »], dans leur
    ordre, les noms lus dans le mode du serveur (`etl_meta.* : ALL
    PRIVILEGES`) ; vide : l'utilisateur n'y écrit pas. Tout niveau compte :
    le schéma (sous jokers, motif de LIKE compris : `%`, `etl%` ; sous
    `partial_revokes` actif, son nom exact, un nom échappé étant une autre
    base), une de ses tables (en base unique, sous le préfixe méta), une
    colonne, et le droit global (`*.*`, celui d'un utilisateur SQL créé par
    l'API ou la console DigitalOcean). Un rôle, dont les droits ne se
    lisent pas ici, non — le REVOKE ne le retire pas non plus. `meta` :
    `_base_meta`."""
    base, prefixe = meta["base"].lower(), (meta["prefixe"] or "").lower()
    out = []
    for lu, ecrit, niveau, schema, table in _lignes_d_ecriture(grants, jokers):
        if niveau == "global":
            touche = True
        elif niveau == "schema":
            touche = _motif_couvre(schema, base, jokers)
        elif niveau == "table":
            touche = schema.lower() == base and table.lower().startswith(prefixe)
        else:
            touche = False
        if touche:
            out.append(_dit(lu, ecrit))
    return out


def ecritures_retirees(grants, droits, jokers):
    """Les écritures que ces lignes de SHOW GRANTS donnent AUJOURD'HUI et que
    l'attendu ne garde pas — le REVOKE les retirerait → [« objet :
    privilèges »], les noms lus dans le mode du serveur ; vide : rien de ce
    qui écrit ne se perd. L'attendu garde une écriture quand il écrit
    (`--ecrit`) le schéma qu'elle touche : ce schéma même (son nom exact,
    pas un motif), ou celui d'une table ou d'une colonne écrite. Le nom
    d'un droit de schéma s'y compare déséchappé dans les deux modes : sous
    jokers, `dwh\\_ventes` est ce schéma ; sous `partial_revokes` actif,
    c'est une autre base — l'écriture de `dwh_ventes` mal transcrite, que
    le nom simple remplace sans rien perdre. Le droit global (`*.*`) écrit
    partout : aucun attendu ne le garde entier."""
    ecrits = {s.lower() for s, n in droits.items() if n == ECRITURE and not isinstance(s, tuple)}
    out = []
    for lu, ecrit, niveau, schema, table in _lignes_d_ecriture(grants, jokers):
        if niveau == "schema":
            garde = _desechapper(schema).lower() in ecrits
        elif niveau == "table":
            garde = schema.lower() in ecrits
        else:
            garde = False
        if not garde:
            out.append(_dit(lu, ecrit))
    return out


def _nature(privs):
    for nature, attendus in PRIVILEGES.items():
        if privs == attendus:
            return nature
    return None


def _hors_de_l_attendu(s, relu, jokers):
    """La phrase d'un droit de schéma relu hors de l'attendu — sous
    `partial_revokes` actif, un nom échappé (`_un_nom_echappe`) se dit pour
    ce qu'il est : une autre base que celle qu'il semble nommer."""
    phrase = "`%s` : %s (hors de l'attendu)" % (s, ", ".join(sorted(relu)))
    if _un_nom_echappe(s, jokers):
        phrase += (" — un nom échappé, que ce serveur lit tel quel (partial_revokes actif) : une "
                   "autre base que %s, barre oblique comprise" % _desechapper(s))
    return phrase


def ecarts(grants, droits, jokers):
    """Ce qui sépare les droits relus de l'attendu → `{"manque": [...],
    "en_trop": [...]}` (phrases) ; deux listes vides = conforme. Les droits
    se relisent dans le mode du serveur (`analyser`) : sous `partial_revokes`
    actif, un nom échappé est une autre base, en trop — et le schéma qu'il
    semblait nommer manque."""
    a = analyser(grants, jokers)
    manque, en_trop = [], []
    for s, nature in droits.items():
        if isinstance(s, tuple):
            # Une table ne porte que SELECT (`analyser`) : présente, elle est juste.
            if s not in a["tables"]:
                manque.append("lecture sur %s" % _objet(s, jokers))
            continue
        relu = a["schemas"].get(s)
        if relu is None:
            manque.append("%s sur `%s`" % ("écriture" if nature == ECRITURE else "lecture", s))
        elif relu != PRIVILEGES[nature]:
            (en_trop if relu > PRIVILEGES[nature] else manque).append(
                "`%s` : attendu %s, relu %s" % (s, ", ".join(sorted(PRIVILEGES[nature])),
                                               ", ".join(sorted(relu))))
    for s, relu in sorted(a["schemas"].items()):
        if s not in droits:
            en_trop.append(_hors_de_l_attendu(s, relu, jokers))
    for cle, relu in sorted(a["tables"].items()):
        if cle not in droits:
            en_trop.append("%s : %s (hors de l'attendu)" % (_objet(cle, jokers),
                                                            ", ".join(sorted(relu))))
    en_trop.extend(a["hors"])
    return {"manque": manque, "en_trop": en_trop}


def revokes_cibles(grants, droits, nom, hote, jokers):
    """Les REVOKE qui retirent, niveau par niveau, ce que `REVOKE ALL
    PRIVILEGES, GRANT OPTION` n'a pas pu balayer — à jouer À LA MAIN sur une
    base managée dont l'administrateur n'est pas superutilisateur. Un droit
    de schéma s'y nomme TEL QU'ACCORDÉ, dans le mode du serveur : sous
    `partial_revokes` actif, le nom relu l'est déjà (un nom échappé, une
    autre base, se retire sous son nom échappé). Une ligne qu'on ne sait pas
    lire garde sa forme générique."""
    a = analyser(grants, jokers)
    cible = utilisateur_sql(nom, hote)
    accordes = _noms_accordes(grants)
    out = []
    for s in sorted(a["schemas"]):
        if s not in droits or a["schemas"][s] != PRIVILEGES[droits[s]]:
            # Le nom TEL QU'ACCORDÉ : un REVOKE ne retire que le droit dont le
            # nom est écrit pareil — `dwh_ventes`.* ne retire pas `dwh\_ventes`.*.
            # Sous partial_revokes actif, le nom relu est celui-là.
            bruts = accordes.get(s, [s]) if jokers else [s]
        else:
            # Sous jokers, le droit attendu, mais AUSSI sous un motif
            # (`noms_en_motif`) : le motif seul part, le nom échappé reste.
            bruts = noms_en_motif(grants, jokers).get(s, [])
        for brut in bruts:
            out.append("REVOKE ALL PRIVILEGES ON `%s`.* FROM %s;" % (brut, cible))
    for cle in sorted(a["tables"]):
        if cle not in droits:
            out.append("REVOKE SELECT ON %s FROM %s;" % (_objet(cle, jokers), cible))
    globaux = [g for g in a["hors"] if _GRANT_RX.match(g)
               and _GRANT_RX.match(g).group("objet") == "*.*"]
    if globaux:
        out.append("REVOKE ALL PRIVILEGES ON *.* FROM %s;" % cible)
    if any("WITH GRANT OPTION" in g.upper() for g in a["hors"]):
        out.append("REVOKE GRANT OPTION ON *.* FROM %s;" % cible)
    if any(g not in globaux and "WITH GRANT OPTION" not in g.upper() for g in a["hors"]):
        out.append("REVOKE <droits> ON <objet> FROM %s; (pour chaque autre ligne)" % cible)
    return out


def _tables_lisibles(cles):
    """« lecture de la table m.t » / « lecture des tables m.t, m.u », ou ""."""
    noms = ["%s.%s" % c for c in cles]
    if not noms:
        return ""
    return "%s %s" % ("lecture de la table" if len(noms) == 1 else "lecture des tables",
                      ", ".join(noms))


def resume(grants, jokers):
    """« lecture sur a, b ; lecture de la table m.t ; écriture sur c » — la
    forme lisible des droits relus, dans le mode du serveur (`analyser` :
    sous `partial_revokes` actif, un nom échappé se dit tel quel, barre
    oblique comprise)."""
    a = analyser(grants, jokers)
    lit = [s for s, p in sorted(a["schemas"].items()) if _nature(p) == LECTURE]
    ecrit = [s for s, p in sorted(a["schemas"].items()) if _nature(p) == ECRITURE]
    autres = ["%s (%s)" % (s, ", ".join(sorted(p))) for s, p in sorted(a["schemas"].items())
              if _nature(p) is None]
    parts = []
    if lit:
        parts.append("lecture sur %s" % ", ".join(lit))
    if a["tables"]:
        parts.append(_tables_lisibles(sorted(a["tables"])))
    if ecrit:
        parts.append("écriture sur %s" % ", ".join(ecrit))
    if autres:
        parts.append("autres droits sur %s" % ", ".join(autres))
    if a["hors"]:
        parts.append("%d ligne(s) hors périmètre" % len(a["hors"]))
    return " ; ".join(parts) or "aucun droit (USAGE seul)"


# ── la connexion ────────────────────────────────────────────────────────────

def ouvrir_admin(url):
    """UNE connexion d'administration (pymysql, autocommit). Pas
    `db_core.open_conn` : sa session est en lecture seule, et CREATE
    DATABASE, CREATE USER, GRANT sont des écritures. Le TLS suit la même
    règle (`db_core.contexte_tls` : chiffré, vérifié sous `VERIFY_*` avec
    l'autorité de `DB_SSL_CA_PEM` — une base managée signe avec la sienne)."""
    import pymysql
    cfg = db_core.parse_any_url(url)
    kw = dict(host=cfg["host"], port=cfg["port"], user=cfg["user"], password=cfg["password"],
              database=cfg["database"] or None, charset="utf8mb4", autocommit=True,
              connect_timeout=15, read_timeout=60, write_timeout=60)
    ctx = db_core.contexte_tls(cfg["ssl_mode"])
    if ctx is not None:
        kw["ssl"] = ctx
    return pymysql.connect(**kw)


def _premiere(row):
    if isinstance(row, dict):
        return next(iter(row.values()), None)
    return row[0] if row else None


def _requete(conn, sql, args=None):
    """Les lignes d'une requête. Sans `args`, pymysql n'interprète pas les
    `%` : `'u'@'%'` passe tel quel. Avec, un `%'` se lirait comme une
    directive de format, et la requête échouerait."""
    cur = conn.cursor()
    try:
        if args is None:
            cur.execute(sql)
        else:
            cur.execute(sql, args)
        return list(cur.fetchall() or [])
    finally:
        cur.close()


def _executer(conn, sql):
    cur = conn.cursor()
    try:
        cur.execute(sql)
    finally:
        cur.close()


def _code(e):
    args = getattr(e, "args", ())
    return args[0] if args and isinstance(args[0], int) else None


def show_grants(conn, nom, hote):
    """Les lignes de SHOW GRANTS de l'utilisateur, ou None s'il n'existe pas."""
    try:
        return [str(_premiere(r)) for r in _requete(conn, "SHOW GRANTS FOR %s"
                                                        % utilisateur_sql(nom, hote))]
    except Exception as e:  # noqa: BLE001
        if _code(e) == ERR_NO_GRANT:
            return None
        raise


def hotes(conn, nom):
    """Les lignes d'hôte de ce nom (`mysql.user`), ou None si la table ne
    se lit pas (un administrateur managé peut ne pas y avoir droit)."""
    try:
        rows = _requete(conn, "SELECT host FROM mysql.user WHERE user = %s", (nom,))
    except Exception:  # noqa: BLE001
        return None
    return sorted({str(_premiere(r)) for r in rows})


def bases(conn):
    return sorted({str(_premiere(r)) for r in _requete(conn, "SHOW DATABASES")})


def _vrai_ou_faux(valeur):
    """Une variable booléenne de MySQL telle que le pilote la rend (1/0,
    `ON`/`OFF`) → bool ; ValueError pour toute autre valeur : un mode qui
    ne se lit pas ne se devine pas."""
    if isinstance(valeur, bytes):
        valeur = valeur.decode("ascii", "replace")
    if isinstance(valeur, bool):
        return valeur
    if isinstance(valeur, int) and valeur in (0, 1):
        return bool(valeur)
    if isinstance(valeur, str) and valeur.strip().upper() in ("1", "ON", "TRUE"):
        return True
    if isinstance(valeur, str) and valeur.strip().upper() in ("0", "OFF", "FALSE"):
        return False
    raise ValueError("@@partial_revokes se lit %r, ni actif ni inactif — à faire : lis-le à la "
                     "main (SELECT @@partial_revokes) et signale-le : sans lui, aucun nom de "
                     "schéma ne s'écrit" % (valeur,))


def jokers_du_serveur(conn):
    """Le serveur de `conn` lit-il `_` et `%` comme des JOKERS dans le nom
    de base d'un GRANT de schéma (`s`.*) ? C'est `partial_revokes` qui en
    décide, et il se LIT — `SELECT @@partial_revokes`, que tout compte lit
    (l'administrateur comme le lecteur d'un profil) —, jamais supposé :

    - inactif (MySQL communautaire par défaut ; MariaDB et un MySQL d'avant
      la 8.0.16, qui n'ont pas la variable : erreur 1193) → True : le nom
      est un motif de LIKE (`dwh_ventes`.* donnerait aussi `dwhxventes`) ;
      il s'accorde ÉCHAPPÉ, SHOW GRANTS se relit déséchappé ;
    - actif (les services managés) → False : le nom est LITTÉRAL, aucun
      joker ni échappement — `dwh\\_ventes`.* y désigne une base au nom
      portant une barre oblique, qui n'existe pas, et ne donne pas
      `dwh_ventes` ; il s'accorde tel quel, SHOW GRANTS se relit tel quel.

    Une autre erreur (connexion perdue, droit refusé) lève, comme une
    valeur qui ne se lit pas (ValueError) : l'appelant la dit."""
    try:
        rows = _requete(conn, "SELECT @@partial_revokes")
    except Exception as e:  # noqa: BLE001
        if _code(e) == ERR_VARIABLE_INCONNUE:
            return True
        raise
    return not _vrai_ou_faux(_premiere(rows[0]) if rows else None)


def mode_lisible(jokers):
    """Le mode du serveur, dit au plan et au client."""
    if jokers:
        return ("partial_revokes inactif : un nom de base y est un motif de LIKE (`_`, `%`), "
                "chaque schéma s'accorde sous son nom échappé")
    return ("partial_revokes actif : un nom de base y est littéral, aucun joker — chaque schéma "
            "s'accorde sous son nom tel quel")


def tables_absentes(conn, droits, presents):
    """Les tables de l'attendu qui n'existent pas (encore) — MySQL refuse un
    droit sur une table absente (1146), et ce refus, venu APRÈS le CREATE
    USER, laisserait un utilisateur SQL sans ses droits. Un schéma dont la
    liste ne se lit pas (`SHOW TABLES`) ne compte pas : le GRANT tranchera."""
    lues, out = {}, []
    for cle in droits:
        if not isinstance(cle, tuple):
            continue
        s, t = cle
        if s not in presents:
            out.append(cle)
            continue
        if s not in lues:
            try:
                lues[s] = {str(_premiere(r)) for r in _requete(conn, "SHOW TABLES FROM `%s`" % s)}
            except Exception:  # noqa: BLE001 — illisible : on ne sait pas, le GRANT dira
                lues[s] = None
        if lues[s] is not None and t not in lues[s]:
            out.append(cle)
    return out


_TABLE_ABSENTE = ("MySQL refuse un droit sur une table absente — à faire : relance quand elle "
                  "existe (une table méta est créée à sa première écriture : conformite_reports au "
                  "premier rapport du cycle ; une table métier, par l'ETL)")


# ── la base méta, le badge, et qui écrit ────────────────────────────────────

# Ce qu'un profil lirait dans la base méta, dit à qui doit trancher
# (`db_core.TABLES_META_SENSIBLES` en donne la liste et les raisons).
_CE_QUE_PORTE_LA_META = ("les comptes et les empreintes de leurs mots de passe, les jetons, le "
                         "journal des accès, le journal des agents, les demandes de l'équipe, le "
                         "cache des KPI (les valeurs de toutes les cartes, hors de toute "
                         "visibilité)")


def _base_meta(root):
    """`{"base", "prefixe", "sensibles"}` : la base méta de l'ENTREPÔT, à
    laquelle se comparent les droits demandés et relus. Celle de
    `.doctrine.json` (`meta_db`, `meta_prefix`) — sauf en démonstration, où
    `meta_db` nomme la SQLite (`main`) : les utilisateurs se créent avant que
    la démonstration ne s'arrête, et l'entrepôt porte alors `BI_META_DB`, à
    défaut `etl_meta`, le nom que l'installation crée. ValueError si les
    réglages sont illisibles."""
    base = db_core.meta_db(root)
    if db_core.reglages(root).get("demo") is True and base.lower() == META_DB_DEMO:
        base = (os.environ.get("BI_META_DB") or "").strip() or db_core.META_DB_DEFAUT
    return {"base": base, "prefixe": db_core.meta_prefix(root),
            "sensibles": frozenset(db_core.tables_meta_sensibles(root))}


def _dans_la_meta(schema, meta):
    # Comparé en minuscules : un serveur insensible à la casse lit la même base.
    return schema.lower() == meta["base"].lower()


def _sensible(cle, meta):
    return _dans_la_meta(cle[0], meta) and cle[1].lower() in meta["sensibles"]


def _garde_l_ecriture_meta(droits, meta):
    """Vrai si l'attendu écrit la base méta (`--ecrit <base méta>`)."""
    return any(n == ECRITURE and not isinstance(s, tuple) and _dans_la_meta(s, meta)
               for s, n in droits.items())


def utilisateur_du_badge(root=None):
    """Le nom de l'utilisateur SQL du badge (`BI_DATABASE_URL` :
    l'environnement, puis `.env`), ou None s'il n'est pas posé ici ou ne se
    lit pas. Le nom seul : le mot de passe ne sort pas d'ici."""
    url, _ = secret.valeur(BADGE_ENV, root)
    if not url:
        return None
    try:
        nom = db_core.parse_any_url(url).get("user")
    except Exception:  # noqa: BLE001 — port non numérique : pas d'utilisateur lisible
        return None
    return nom or None


def _variable_de_lecteur(var):
    """La variable qui recevra l'URL d'un lecteur à part : celle du profil —
    sauf le badge ou une variable protégée : le profil en prend alors une à
    lui."""
    if var and var != BADGE_ENV and var not in VARIABLES_PROTEGEES:
        return var
    return "BI_DB_<NIVEAU>"


def _commande_lecteur(var, meta):
    """La commande qui donne à un profil son lecteur à part : un nom neuf,
    ses schémas en lecture sans la base méta, et le rapport de conformité
    table seule s'il le lit — en base unique à préfixe, ses tables métier
    une à une."""
    base, prefixe = meta["base"], meta["prefixe"]
    rapport = "%s.%sconformite_reports" % (base, prefixe)
    if prefixe:
        droits = "[--lit <ses autres schémas>] --lit-table %s.<table>,…[,%s]" % (base, rapport)
    else:
        droits = "--lit <ses schémas, sans %s> [--lit-table %s]" % (base, rapport)
    return ".venv/bin/python -m core.base_core utilisateur <nouveau> %s --env %s" % (droits, var)


# ── les commandes ───────────────────────────────────────────────────────────

class _Sortie:
    """Ce que la commande imprime — tout passe par le caviardage."""

    def __init__(self, secrets_=()):
        self.secrets = list(secrets_)

    def ajouter_secret(self, v):
        if v:
            self.secrets.append(v)

    def dire(self, msg=""):
        print(secret.caviarder(msg, self.secrets))

    def erreur(self, msg):
        print(secret.caviarder(msg, self.secrets), file=sys.stderr)


def _admin(args, out):
    """(url, cfg) d'administration, ou None après avoir dit quoi faire."""
    var = args.admin or ADMIN_ENV
    if not secret.NOM_RX.match(var):
        out.erreur("✗ --admin attend un nom de variable (ex. %s)" % ADMIN_ENV)
        return None
    url, _ = secret.valeur(var, args.root)
    if not url:
        out.erreur("✗ %s absente (ni l'environnement ni .env) — à faire : le client enregistre "
                   "l'URL d'administration du cluster dans son terminal : %s"
                   % (var, secret.commande(var, root=args.root)))
        return None
    out.ajouter_secret(url)
    for m in secret.mdp_de_url(url):
        out.ajouter_secret(m)
    if not url.lower().startswith(SCHEMA_URL):
        out.erreur("✗ %s n'est pas une URL MySQL — à faire : enregistre-la à nouveau (%s)"
                   % (var, secret.commande(var, root=args.root)))
        return None
    try:
        cfg = db_core.parse_any_url(url)
    except Exception:  # noqa: BLE001 — port non numérique
        cfg = None
    if not cfg or not cfg.get("host"):
        out.erreur("✗ %s est illisible — à faire : enregistre-la à nouveau (%s)"
                   % (var, secret.commande(var, root=args.root)))
        return None
    return url, cfg


def _connecter(url, cfg, out):
    try:
        return ouvrir_admin(url)
    except Exception as e:  # noqa: BLE001
        if isinstance(e, ImportError) and (getattr(e, "name", "") or "").startswith("pymysql"):
            out.erreur("✗ pymysql absent de cet interpréteur — à faire : lance-le avec "
                       ".venv/bin/python (python3 -m core.installation_core environnement le crée)")
            return None
        raison, a_faire = secret.raison_mysql(e, out.secrets)
        out.erreur("✗ connexion d'administration refusée (%s) : %s — à faire : %s"
                   % (secret.qui_mysql(cfg), raison, a_faire))
        return None


def _fermer(conn):
    try:
        conn.close()
    except Exception:  # noqa: BLE001
        pass


def cmd_schemas(args, out):
    try:
        noms = valider_schemas(args.noms)
    except ValueError as e:
        out.erreur("✗ %s" % e)
        return 1
    if not noms:
        out.erreur("✗ aucun schéma nommé — à faire : raw_<source>, dwh_<domaine>, etl_meta")
        return 1
    admin = _admin(args, out)
    if admin is None:
        return 1
    url, cfg = admin
    conn = _connecter(url, cfg, out)
    if conn is None:
        return 1
    try:
        avant = set(bases(conn))
        ordres = ordres_schemas(noms)
        if not args.oui:
            out.dire("Plan — les schémas de l'entrepôt (administration : %s) ; rien n'est "
                     "exécuté sans --oui :" % secret.qui_mysql(cfg))
            for n, sql in zip(noms, ordres):
                out.dire("  %s;%s" % (sql, "   -- existe déjà : sans effet" if n in avant else ""))
            out.dire("Relance avec --oui après l'accord du client.")
            return 0
        for sql in ordres:
            try:
                _executer(conn, sql)
            except Exception as e:  # noqa: BLE001
                if _code(e) is None:
                    raise
                out.erreur("✗ le serveur a refusé : %s (%s : %s) — à faire : vérifie les droits "
                           "de l'administrateur (CREATE), puis relance"
                           % (sql, _code(e), e.args[1] if len(e.args) > 1 else e))
                return 1
        apres = set(bases(conn))
    finally:
        _fermer(conn)
    manquent = [n for n in noms if n not in apres]
    for n in noms:
        if n in apres:
            out.dire("✓ %s %s" % (n, "existait déjà" if n in avant else "créé (%s, %s)"
                                  % (CHARSET, COLLATION)))
    if manquent:
        out.erreur("✗ introuvable(s) après création : %s — à faire : vérifie les droits de "
                   "l'administrateur (CREATE)" % ", ".join(manquent))
        return 1
    out.dire("schémas relus : %s" % ", ".join(noms))
    return 0


def _valider_utilisateur(args):
    """(droits, var, meta) validés — tout AVANT la moindre connexion : les
    noms, la base méta de l'instance, les tables sensibles, et les gardes
    du badge et des profils (`_garder_le_badge`,
    `_garder_la_meta_des_profils`)."""
    nom = args.nom or ""
    if not UTILISATEUR_RX.match(nom):
        raise ValueError("nom d'utilisateur invalide : %r (minuscules, chiffres et _, 32 "
                         "caractères au plus ; un profil, jamais une personne)" % nom)
    if nom in UTILISATEURS_PROTEGES:
        raise ValueError("%s est un utilisateur SQL d'administration : ses droits ne se règlent "
                         "pas ici" % nom)
    if not HOTE_RX.match(args.hote or ""):
        raise ValueError("hôte invalide : %r" % args.hote)
    lit, ecrit = liste_schemas(args.lit), liste_schemas(args.ecrit)
    tables = liste_tables(getattr(args, "lit_table", ""))
    for s, t in tables:
        if s in lit or s in ecrit:
            raise ValueError("--lit-table %s.%s : le schéma %s est déjà accordé en entier (--lit "
                             "ou --ecrit) — garde l'un des deux" % (s, t, s))
    racine = secret.racine(args.root)
    try:
        meta = _base_meta(racine)
    except ValueError as e:
        raise ValueError("%s — à faire : corrige .doctrine.json (la base méta s'y lit)" % e)
    if tables:
        _refuser_tables_sensibles(tables, meta)
    droits = attendu(lit, ecrit, tables)
    if not droits:
        raise ValueError("aucun schéma ni table : --lit, --ecrit et/ou --lit-table (ex. --lit "
                         "dwh_ventes,dwh_finance)")
    var = args.env or ""
    if not secret.NOM_RX.match(var):
        raise ValueError("--env attend un nom de variable (ex. BI_DB_STANDARD), reçu %r" % var)
    if var in VARIABLES_PROTEGEES or var == (args.admin or ADMIN_ENV):
        raise ValueError("%s ne peut pas recevoir l'URL d'un profil" % var)
    _garder_le_badge(nom, var, droits, meta, racine)
    _garder_la_meta_des_profils(var, lit, ecrit, meta, racine)
    return droits, var, meta


def _refuser_tables_sensibles(tables, meta):
    """ValueError si `--lit-table` nomme une table sensible de la base méta
    (`db_core.TABLES_META_SENSIBLES`, sous le préfixe de l'instance) : un
    profil de lecture ne la lit jamais, et `verifier` la refuserait."""
    refusees = ["%s.%s" % c for c in tables if _sensible(c, meta)]
    if refusees:
        une = len(refusees) == 1
        raise ValueError("--lit-table %s : %s de la base méta (comptes, jetons, journaux, "
                         "demandes, cache des KPI… : db_core.TABLES_META_SENSIBLES), qu'un "
                         "profil de lecture ne lit jamais — à faire : retire-%s de --lit-table"
                         % (", ".join(refusees),
                            "une table sensible" if une else "des tables sensibles",
                            "la" if une else "les"))


def _garder_le_badge(nom, var, droits, meta, root):
    """ValueError quand la commande donnerait l'utilisateur SQL du badge à un
    profil, ou le réduirait. L'utilisateur SQL du badge (`BI_DATABASE_URL`)
    est celui de l'ETL et du cockpit : ils écrivent avec lui, base méta
    comprise — le réduire, c'est éteindre l'instance. Les noms suffisent :
    rien ne se lit sur le serveur, et aucun drapeau ne lève ce refus
    (`--retire-ecriture` non plus)."""
    badge = utilisateur_du_badge(root)
    base = meta["base"]
    if badge and nom == badge and var != BADGE_ENV:
        raise ValueError(
            "%s est l'utilisateur SQL de l'instance (%s) : l'ETL et le cockpit écrivent avec lui, "
            "et un profil de lecture ne le partage pas — à faire : un lecteur à part, %s "
            "(<nouveau> : un nom neuf) ; ne retire rien à %s : l'ETL et le cockpit en ont besoin"
            % (nom, BADGE_ENV, _commande_lecteur(_variable_de_lecteur(var), meta), nom))
    if var != BADGE_ENV or _garde_l_ecriture_meta(droits, meta):
        return
    if badge and nom == badge:
        raise ValueError(
            "%s est l'utilisateur SQL de l'instance (%s) : l'ETL et le cockpit écrivent avec lui "
            "dans la base méta %s, et --ecrit ne l'y garde pas (le REVOKE la lui retirerait) — à "
            "faire : garde-la (--ecrit <ses schémas>,%s) ; un profil de lecture prend un lecteur à "
            "part, sous sa variable à lui" % (nom, BADGE_ENV, base, base))
    raise ValueError(
        "%s est la connexion de l'instance : son utilisateur SQL écrit pour l'ETL et le cockpit, "
        "base méta %s comprise, et --ecrit ne la contient pas — à faire : pour elle, --ecrit <ses "
        "schémas>,%s ; pour un profil de lecture, une variable à lui (BI_DB_<NIVEAU>)"
        % (BADGE_ENV, base, base))


def _garder_la_meta_des_profils(var, lit, ecrit, meta, root):
    """ValueError quand `--env` est la variable d'un profil déclaré
    (`.doctrine.json`) et que `--lit` ou `--ecrit` lui donnerait la base méta
    entière : un profil de lecture ne la lit jamais (comptes, jetons,
    journaux, cache des KPI), ni n'y écrit. Le rapport de conformité se
    donne table seule. Une autre variable n'est pas celle d'un profil : elle
    passe."""
    if var == BADGE_ENV:
        return      # le badge a ses propres règles (`_garder_le_badge`)
    profils = sorted(n for n, p in db_core.profils(root).items() if p.get("url_env") == var)
    if not profils:
        return
    base, prefixe = meta["base"], meta["prefixe"]
    rapport = "%s.%sconformite_reports" % (base, prefixe)
    qui = "%s est la variable du profil %s" % (var, ", ".join(profils))
    for option, schemas in (("--lit", lit), ("--ecrit", ecrit)):
        pris = [s for s in schemas if _dans_la_meta(s, meta)]
        if not pris:
            continue
        if prefixe:
            raise ValueError(
                "%s %s : %s, et la base %s porte aussi les tables méta (préfixe %s), qu'un profil "
                "de lecture ne lit ni n'écrit — à faire : ses tables métier une à une, en lecture "
                "(--lit-table %s.<table>,… au lieu de %s %s), et pour les rapports de conformité "
                "%s — ou sépare la base méta (meta_db à elle, meta_prefix vide : "
                "docs/method/methode.md, § 7)"
                % (option, pris[0], qui, pris[0], prefixe, pris[0], option, pris[0], rapport))
        raise ValueError(
            "%s %s : %s, et un profil de lecture %s (comptes, jetons, journaux, cache des KPI… : "
            "db_core.TABLES_META_SENSIBLES) — à faire : retire %s de %s ; pour les rapports de "
            "conformité, --lit-table %s"
            % (option, pris[0], qui,
               "ne lit jamais la base méta entière" if option == "--lit"
               else "n'écrit jamais dans la base méta, ni ne la lit entière",
               pris[0], option, rapport))


def _attendu_lisible(droits):
    lit = [s for s, n in droits.items() if n == LECTURE and not isinstance(s, tuple)]
    ecrit = [s for s, n in droits.items() if n == ECRITURE]
    parts = []
    if lit:
        parts.append("lecture sur %s" % ", ".join(lit))
    tables = _tables_lisibles([c for c in droits if isinstance(c, tuple)])
    if tables:
        parts.append(tables)
    if ecrit:
        parts.append("écriture sur %s" % ", ".join(ecrit))
    return " ; ".join(parts)


def _jouer_droits(conn, nom, hote, droits, dire, jokers, revokes=()):
    """GRANT → REVOKE → GRANT, chaque ordre dit au moment où il passe
    (`dire(ligne)`), les noms de schéma dans le mode du serveur (`jokers` :
    `ordres_droits`). `revokes` : les REVOKE ciblés du seul nom à reprendre
    (`ordres_revoke_noms` : le motif sous jokers, le nom échappé sous
    `partial_revokes` actif), joués au lieu du REVOKE global quand rien
    d'autre n'est en trop. Lève DroitsIncomplets, ou l'erreur du serveur."""
    grants = ordres_droits(nom, hote, droits, jokers)
    revoke = ordre_revoke(nom, hote)
    for sql in grants:
        _executer(conn, sql)
        dire("✓ %s" % sql)
    if revokes:
        # Rien en trop que le nom à reprendre : le nom juste vient d'être
        # accordé, l'autre seul part. Pas le REVOKE global, que
        # l'administrateur d'une base managée se voit refuser (3879) — et
        # l'utilisateur ne perd jamais son schéma, pas même entre deux ordres.
        for sql in revokes:
            try:
                _executer(conn, sql)
                dire("✓ %s" % sql)
            except Exception as e:  # noqa: BLE001
                if _code(e) != ERR_NO_GRANT:
                    raise
                dire("✓ %s   (sans effet : aucun droit à retirer)" % sql)
        for sql in grants:
            _executer(conn, sql)
            dire("✓ %s" % sql)
        return
    try:
        _executer(conn, revoke)
        dire("✓ %s" % revoke)
    except Exception as e:  # noqa: BLE001
        code = _code(e)
        if code == ERR_NO_GRANT:
            dire("✓ %s   (sans effet : aucun droit à retirer)" % revoke)
        elif code == ERR_ACCES_REFUSE:
            # Sur une base managée, l'administrateur ne peut pas balayer les
            # schémas du service. Si l'utilisateur ne porte déjà RIEN d'autre
            # que l'attendu (le cas d'un utilisateur neuf), il n'y a rien à
            # retirer : le juge est l'état, pas l'ordre — jugé sur le nom TEL
            # QU'ACCORDÉ, dans le mode du serveur. Sous jokers, un droit
            # attendu accordé hier sous un motif (`dwh_ventes`.*, qu'il couvre
            # une autre base ou non) garde ce motif : le nom échappé s'y ajoute
            # sans le remplacer, et les deux se relisent pareil (`analyser`).
            # Sous partial_revokes actif, un nom échappé resté est une autre
            # base : en trop, `ecarts` le dit.
            relus = show_grants(conn, nom, hote) or []
            reste = ecarts(relus, droits, jokers)["en_trop"] + [
                "`%s`.* (un motif de LIKE, que le nom échappé ne remplace pas)" % b
                for n, bruts in sorted(noms_en_motif(relus, jokers).items()) if n in droits
                for b in bruts]
            if reste:
                raise DroitsIncomplets(
                    "l'administrateur ne peut pas retirer tous les droits de %s (%s) et "
                    "l'utilisateur garde : %s — à faire : retire-les à la main, avec l'accord du "
                    "client, puis relance : %s"
                    % (utilisateur_sql(nom, hote), code, " | ".join(reste),
                       " ".join(revokes_cibles(relus, droits, nom, hote, jokers))))
            dire("✓ %s   (refusé sur les schémas du service ; l'utilisateur ne portait rien "
                 "d'autre que l'attendu)" % revoke)
        else:
            raise
    for sql in grants:
        _executer(conn, sql)
        dire("✓ %s" % sql)


def cmd_utilisateur(args, out):
    try:
        droits, var, meta = _valider_utilisateur(args)
    except ValueError as e:
        out.erreur("✗ %s" % e)
        return 1
    admin = _admin(args, out)
    if admin is None:
        return 1
    url, cfg = admin
    if (cfg.get("user") or "") == args.nom:
        out.erreur("✗ %s est l'utilisateur SQL de %s : ses droits ne se règlent pas ici"
                   % (args.nom, args.admin or ADMIN_ENV))
        return 1
    conn = _connecter(url, cfg, out)
    if conn is None:
        return 1
    try:
        return _utilisateur(conn, args, out, cfg, droits, var, meta)
    except DroitsIncomplets as e:
        out.erreur("✗ %s" % e)
        return 1
    except Exception as e:  # noqa: BLE001 — un ordre refusé par le serveur
        code = _code(e)
        if code is None:
            raise
        raison = e.args[1] if len(e.args) > 1 else e
        out.erreur("✗ le serveur a refusé un ordre (%s : %s) — à faire : lis l'état "
                   "(.venv/bin/python -m core.base_core droits %s --hote %s), corrige, relance"
                   % (code, raison, args.nom, args.hote))
        return 1
    finally:
        _fermer(conn)


def _plan_utilisateur(out, cfg, nom, hote, droits, var, etat):
    cible = utilisateur_sql(nom, hote)
    out.dire("Plan — l'utilisateur SQL %s (administration : %s) ; rien n'est exécuté sans --oui :"
             % (cible, secret.qui_mysql(cfg)))
    out.dire("  le serveur : %s (lu : SELECT @@partial_revokes)" % mode_lisible(etat["jokers"]))
    out.dire("  état actuel : %s" % (resume(etat["avant"], etat["jokers"]) if etat["existe"]
                                     else "l'utilisateur n'existe pas"))
    for g in etat["en_trop"]:
        out.dire("  ⚠ en trop aujourd'hui, retiré par le REVOKE : %s" % g)
    for s in etat["en_motif"]:
        out.dire("  ⚠ %s est accordé aujourd'hui sous un motif de LIKE %s : rejoué sous son nom "
                 "échappé, `%s`.*" % (s, "qui couvre aussi une autre base du serveur"
                                      if s in etat["motifs"] else
                                      "(le _ y vaut n'importe quel caractère), qui donnerait "
                                      "aussi toute base de même forme créée sur le serveur",
                                      echapper_motif(s)))
    echappes = noms_echappes(etat["avant"], etat["jokers"]) if etat["existe"] else {}
    for s in etat["echappes"]:
        out.dire("  ⚠ %s est accordé aujourd'hui sous un nom échappé, %s, que ce serveur lit tel "
                 "quel : une autre base, barre oblique comprise — %s ne se lit pas par lui : "
                 "accordé sous son nom tel quel, `%s`.*, puis le nom échappé retiré"
                 % (s, ", ".join("`%s`.*" % b for b in echappes.get(s, ())), s, s))
    for e in etat["retire_ecriture"]:
        out.dire("  ⚠ --retire-ecriture : %s perd une écriture (%s)" % (cible, e))
    if etat["poser_mdp"]:
        out.dire("  %s;" % ordre_mot_de_passe(nom, hote, "", etat["rotation"])[1])
    if etat["conforme"]:
        out.dire("  (droits déjà conformes : aucun GRANT ni REVOKE à jouer)")
    else:
        if etat["revokes_noms"] and etat["jokers"]:
            out.dire("  (rien d'autre en trop que le motif : un REVOKE ciblé le retire seul, au "
                     "lieu du REVOKE global)")
        elif etat["revokes_noms"]:
            out.dire("  (rien d'autre en trop que le nom échappé : un REVOKE ciblé le retire seul, "
                     "au lieu du REVOKE global — le nom tel quel, accordé d'abord, reste)")
        for sql in ordres_a_jouer(nom, hote, droits, etat):
            out.dire("  %s;" % sql)
    out.dire("  SHOW GRANTS FOR %s;   -- attendu : USAGE ; %s" % (cible, _attendu_lisible(droits)))
    if etat["poser_mdp"]:
        out.dire("  .env : %s = %s   (le mot de passe n'est jamais affiché)"
                 % (var, url_utilisateur(cfg, nom)))
    else:
        out.dire("  .env : %s inchangée (l'utilisateur garde son mot de passe)" % var)
        if etat["var"]:
            out.dire("  ⚠ %s — relance avec --rotation pour y mettre l'URL de cet utilisateur"
                     % etat["var"])
    if etat["rotation"]:
        out.dire("  ⚠ l'ancien mot de passe cesse de marcher dès l'ALTER USER : reporte la "
                 "nouvelle %s dans le déploiement (secrets de l'app)" % var)
    for s in etat["absents"]:
        out.dire("  ⚠ le schéma %s n'existe pas encore (.venv/bin/python -m core.base_core "
                 "schemas %s)" % (s, s))
    for s, t in etat["tables_absentes"]:
        out.dire("  ⚠ la table %s.%s n'existe pas encore : %s" % (s, t, _TABLE_ABSENTE))
    if etat["autres"]:
        out.dire("  ⚠ autre(s) ligne(s) d'hôte pour %s : %s — relues après ; rejoue pour chacune "
                 "avec --hote" % (nom, ", ".join(etat["autres"])))
    out.dire("Relance avec --oui après l'accord du client.")
    return 0


def _probleme_var(var, actuel, nom, cible):
    """Ce qui empêche la variable d'un utilisateur existant de servir, ou None."""
    if not actuel:
        return ("%s absente : le mot de passe de %s n'est pas connu sur ce poste"
                % (var, cible))
    try:
        porte = db_core.parse_any_url(actuel).get("user")
    except Exception:  # noqa: BLE001
        porte = None
    if porte != nom:
        return "%s désigne un autre utilisateur SQL (%s)" % (var, porte or "?")
    return None


# ── l'API fonctionnelle : lire l'état, jouer les ordres ──────────────────────
#
# Ce que `utilisateur` fait, rendu en DONNÉES — sans rien imprimer : la
# commande (`_utilisateur`) les dit, une route du cockpit (`profils_core`)
# les rend en JSON. Jamais la sortie standard capturée : elle est commune à
# tout le processus, et un serveur sert plusieurs requêtes à la fois.

def etat_utilisateur(conn, nom, hote, droits, var, root=None, avant=None, rotation=False,
                     jokers=None):
    """L'état de l'utilisateur SQL `nom`@`hote` face à l'attendu `droits`,
    lu sans RIEN écrire → `(etat, actuel)`. `avant` : ses lignes de SHOW
    GRANTS (None : il n'existe pas), que l'appelant a lues — et jugées —
    d'abord. `jokers` : le mode du serveur, que l'appelant a déjà lu
    (`jokers_du_serveur`) ; None : il se lit ici, sur `conn` — jamais
    supposé. `etat` : `jokers` (le mode, que les ordres suivent :
    `ordres_a_jouer`), `avant`, `existe`, `rotation`, `poser_mdp` (absent,
    ou rotation demandée), `conforme`, `en_trop` (ce que le REVOKE retirera),
    `absents` (schémas visés qui n'existent pas), `tables_absentes`,
    `autres` (ses autres lignes d'hôte), `retire_ecriture` (les écritures
    que le REVOKE lui retirerait), `motifs` (sous jokers, ses schémas
    accordés sous un nom qui, lu comme motif de LIKE, couvre aussi une
    AUTRE base du serveur — `bases_sous_motif` ; jamais les noms de ces
    bases : le serveur entier, vu de l'administrateur, ne se montre pas),
    `en_motif` (sous jokers, ses schémas ATTENDUS accordés sous un nom non
    échappé, un motif — `noms_en_motif` —, qu'il couvre déjà une autre base
    ou non), `echappes` (sous `partial_revokes` actif, ses schémas ATTENDUS
    accordés sous un nom échappé — `noms_echappes` : une autre base, que le
    nom tel quel remplace ; absents d'`en_trop`, rien ne s'y perd),
    `revokes_noms` (quand rien d'autre n'est en trop, les REVOKE ciblés de
    ce seul nom, motif ou nom échappé — `ordres_revoke_noms`, joués au lieu
    du REVOKE global ; sinon vide) et `var` : ce qui empêche la variable de
    servir quand il garde son mot de passe, ou None. Un utilisateur dont un
    droit attendu porte un motif (sous jokers) ou un nom échappé (sous
    `partial_revokes` actif) n'est pas `conforme` : ses GRANT, dans le mode
    du serveur, le rejouent — même quand le motif ne couvre rien encore.
    Sous `partial_revokes` actif, aucun motif : `motifs` et `en_motif`
    restent vides, un nom tel quel est le bon. `actuel` : la valeur de la
    variable aujourd'hui (l'environnement, puis `.env`) — un SECRET, que
    l'appelant caviarde et ne rend jamais."""
    if jokers is None:
        jokers = jokers_du_serveur(conn)
    existe = avant is not None
    ec_avant = ecarts(avant, droits, jokers) if existe else None
    presents = set(bases(conn))
    # Les schémas ATTENDUS accordés sous un nom que ce serveur ne lit pas
    # comme ce seul schéma : sous jokers, un motif ; sous partial_revokes
    # actif, un nom échappé. Hors de l'attendu, un tel nom est déjà « en
    # trop » : le REVOKE le retire.
    a_reprendre = noms_a_reprendre(avant, jokers) if existe else {}
    reprendre = sorted(n for n in a_reprendre if n in droits)
    en_trop = ec_avant["en_trop"] if existe else []
    if reprendre and not jokers:
        # Un nom échappé est une autre base, en trop — mais le nom simple le
        # remplace : rien ne s'y perd. Ce que le REVOKE retirera d'autre se
        # juge sans lui.
        en_trop = ecarts(_sans_les_noms(avant, [b for n in reprendre for b in a_reprendre[n]]),
                         droits, jokers)["en_trop"]
    etat = {
        "jokers": jokers, "avant": avant, "existe": existe, "rotation": bool(rotation),
        # Un utilisateur absent reçoit un mot de passe ; un utilisateur
        # présent garde le sien, sauf rotation demandée.
        "poser_mdp": bool(rotation) or not existe,
        "conforme": bool(existe and not ec_avant["manque"] and not ec_avant["en_trop"]
                         and not reprendre),
        "absents": [s for s in _schemas_vises(droits) if s not in presents],
        "tables_absentes": tables_absentes(conn, droits, presents),
        "autres": [h for h in (hotes(conn, nom) or []) if h != hote],
        "retire_ecriture": ecritures_retirees(avant, droits, jokers) if existe else [],
        "en_trop": en_trop,
        "motifs": (sorted(set(bases_sous_motif(avant, sorted(presents), jokers).values()))
                   if existe else []),
        "en_motif": reprendre if jokers else [],
        "echappes": [] if jokers else reprendre,
        # Rien d'autre en trop que le nom à reprendre : son REVOKE ciblé
        # suffit — celui qu'une base managée ne refuse pas, quand le global se
        # voit refuser (3879) —, et le nom juste, accordé d'abord, reste.
        "revokes_noms": (ordres_revoke_noms(nom, hote, avant, reprendre, jokers)
                         if reprendre and not en_trop else []),
    }
    actuel, _ = secret.valeur(var, root)
    # La variable d'un utilisateur qui garde son mot de passe doit déjà
    # désigner CET utilisateur : sinon, les droits seront justes et l'URL
    # inutilisable.
    etat["var"] = (None if etat["poser_mdp"]
                   else _probleme_var(var, actuel, nom, utilisateur_sql(nom, hote)))
    return etat, actuel


def jouer_utilisateur(conn, cfg, nom, hote, droits, var, etat, dire=None, poser_url=None,
                      secret_tire=None):
    """Les ÉCRITURES de `utilisateur`, sur l'état que `etat_utilisateur` a lu :
    le mot de passe (CREATE USER, ou ALTER USER d'une rotation), les droits
    (`ordres_a_jouer` : GRANT → REVOKE → GRANT, le REVOKE ciblé du seul nom
    à reprendre — motif sous jokers, nom échappé sous `partial_revokes`
    actif — quand rien d'autre n'est en trop ; rien si déjà conformes),
    puis la relecture de SHOW GRANTS, qui juge. → `{"mdp_pose": bool, "relus": [...], "ecarts":
    {"manque", "en_trop"}, "refus": [phrases]}` ; `refus` vide : l'état relu
    est l'attendu.

    `dire(ligne)` reçoit chaque ordre au moment où il passe (le mot de passe
    jamais : `***`). `poser_url(url)` reçoit l'URL de l'utilisateur, mot de
    passe compris, AUSSITÔT après le CREATE USER (la commande l'écrit dans
    `.env` à l'instant : un mot de passe gardé nulle part rendrait
    l'utilisateur inutilisable) ; il lève pour tout arrêter.
    `secret_tire(mdp)` apprend le mot de passe tiré, pour le caviarder.
    Les noms de schéma des GRANT s'écrivent, et la relecture se lit, dans
    le mode du serveur que l'état a lu (`etat["jokers"]` : échappés sous
    jokers, tels quels sous `partial_revokes` actif). Lève DroitsIncomplets
    (un ordre refusé qu'on sait dire), ou l'erreur du serveur."""
    dire = dire or (lambda _ligne: None)
    jokers = etat["jokers"]
    cible = utilisateur_sql(nom, hote)
    mdp_pose = False
    if etat["poser_mdp"]:
        mdp = mot_de_passe()
        if secret_tire is not None:
            secret_tire(mdp)
        sql, affiche = ordre_mot_de_passe(nom, hote, mdp, etat["rotation"])
        try:
            _executer(conn, sql)
        except Exception as e:  # noqa: BLE001
            if _code(e) != ERR_CANNOT_USER:
                raise
            if etat["rotation"]:
                raise DroitsIncomplets("ALTER USER %s a échoué : l'utilisateur n'existe pas — à "
                                       "faire : relance sans --rotation" % cible)
            raise DroitsIncomplets("CREATE USER %s a échoué : l'utilisateur existe déjà — à "
                                   "faire : relance (un utilisateur présent garde son mot de "
                                   "passe et reçoit ses droits), ou --rotation" % cible)
        dire("✓ %s" % affiche)
        mdp_pose = True
        if poser_url is not None:
            poser_url(url_utilisateur(cfg, nom, mdp))

    if etat["conforme"]:
        dire("✓ droits déjà conformes : aucun GRANT ni REVOKE à jouer")
    else:
        _jouer_droits(conn, nom, hote, droits, dire, jokers, etat.get("revokes_noms") or ())

    relus = show_grants(conn, nom, hote) or []
    ec = ecarts(relus, droits, jokers)
    refus = []
    if ec["manque"] or ec["en_trop"]:
        refus.append("les droits relus diffèrent de l'attendu — manque : %s ; en trop : %s — à "
                     "faire : lis-les (.venv/bin/python -m core.base_core droits %s --hote %s) "
                     "et relance"
                     % (" | ".join(ec["manque"]) or "rien", " | ".join(ec["en_trop"]) or "rien",
                        nom, hote))
    for h in etat["autres"]:
        reste = ecarts(show_grants(conn, nom, h) or [], droits, jokers)["en_trop"]
        if reste:
            refus.append("la ligne %s garde : %s — à faire : rejoue avec --hote %s, ou supprime "
                         "cette ligne" % (utilisateur_sql(nom, h), " | ".join(reste), h))
    if etat["var"]:
        refus.append("%s — à faire : relance avec --rotation pour y mettre l'URL de cet "
                     "utilisateur (ou choisis une autre variable)" % etat["var"])
    # Sous jokers, un droit accordé sous un motif, que rien n'a balayé : le
    # nom échappé s'y ajoute sans le remplacer, et les deux se relisent
    # pareil (`analyser`) — seul le nom TEL QU'ACCORDÉ le montre. Jugé sur ce
    # nom, jamais sur ce qu'il couvre aujourd'hui (`etat["motifs"]`, lu au
    # plan) : une base de même forme peut naître demain sur le serveur. Sous
    # partial_revokes actif, aucun motif : un nom échappé resté est une autre
    # base, que `ecarts` dit en trop.
    restes = [b for _, bruts in sorted(noms_en_motif(relus, jokers).items()) for b in bruts]
    if restes:
        refus.append("%s reste accordé sous un motif de LIKE, qui donnerait aussi toute base du "
                     "serveur de même forme, aujourd'hui ou à sa création (le _ y vaut n'importe "
                     "quel caractère) — à faire : retire-le à la main, avec l'accord du client : %s"
                     % (", ".join("`%s`.*" % b for b in restes),
                        " ".join("REVOKE ALL PRIVILEGES ON `%s`.* FROM %s;" % (b, cible)
                                 for b in restes)))
    return {"mdp_pose": mdp_pose, "relus": relus, "ecarts": ec, "refus": refus}


def ordre_drop(nom, hote):
    return "DROP USER %s" % utilisateur_sql(nom, hote)


def supprimer_utilisateur(conn, nom, hote="%", root=None, admin=None):
    """`DROP USER nom@hote`, avec les gardes de `utilisateur` : un nom
    valide, jamais un utilisateur d'administration (`UTILISATEURS_PROTEGES`,
    ni `admin` — l'utilisateur de l'URL d'administration), jamais celui du
    badge, jamais un utilisateur qui ÉCRIT, où que ce soit (`ecritures` :
    ce n'est pas un lecteur de profil — l'ETL, le cockpit, un poste s'en
    servent peut-être — ses écritures dites dans le mode du serveur, lu
    sur `conn`). → `{"existait": bool, "grants": [...]}` ; un
    utilisateur absent n'est pas une erreur (rien à supprimer : le geste
    se rejoue). Lève ValueError sur une garde, DroitsIncomplets si
    l'utilisateur existe encore après, ou l'erreur du serveur. Irréversible
    : l'appelant a montré le plan et obtenu le oui."""
    if not UTILISATEUR_RX.match(nom or "") or not HOTE_RX.match(hote or ""):
        raise ValueError("utilisateur SQL invalide : %r@%r" % (nom, hote))
    if nom in UTILISATEURS_PROTEGES or (admin and nom == admin):
        raise ValueError("%s est un utilisateur SQL d'administration : il ne se supprime pas ici"
                         % nom)
    badge = utilisateur_du_badge(root)
    if badge and nom == badge:
        raise ValueError("%s est l'utilisateur SQL de l'instance (%s) : l'ETL et le cockpit "
                         "écrivent avec lui — il ne se supprime jamais" % (nom, BADGE_ENV))
    avant = show_grants(conn, nom, hote)
    if avant is None:
        return {"existait": False, "grants": []}
    ecrit = ecritures(avant, jokers_du_serveur(conn))
    if ecrit:
        raise ValueError("%s écrit (%s) : ce n'est pas un lecteur de profil, et quelque chose "
                         "s'en sert peut-être — rien n'est supprimé"
                         % (utilisateur_sql(nom, hote), " | ".join(ecrit)))
    _executer(conn, ordre_drop(nom, hote))
    if show_grants(conn, nom, hote) is not None:
        raise DroitsIncomplets("%s existe encore après DROP USER — à faire : relis-le "
                               "(.venv/bin/python -m core.base_core droits %s --hote %s)"
                               % (utilisateur_sql(nom, hote), nom, hote))
    return {"existait": True, "grants": avant}


def _utilisateur(conn, args, out, cfg, droits, var, meta):
    nom, hote = args.nom, args.hote
    cible = utilisateur_sql(nom, hote)
    # Le mode du serveur d'abord : chaque nom de schéma s'écrit et se relit
    # selon lui — échappé sous jokers, tel quel sous partial_revokes actif.
    jokers = jokers_du_serveur(conn)
    avant = show_grants(conn, nom, hote)
    existe = avant is not None
    if args.rotation and not existe:
        out.erreur("✗ %s n'existe pas : rien à faire tourner — à faire : relance sans "
                   "--rotation pour le créer" % cible)
        return 1
    # Le REVOKE retire ce que l'attendu ne liste pas. Qui écrit AUJOURD'HUI —
    # où que ce soit : un schéma métier, la base méta, un droit global — est
    # d'ordinaire l'utilisateur de l'ETL et du cockpit : il ne perd une
    # écriture que l'attendu (`--ecrit`) ne garde pas que sur demande
    # expresse, plan compris.
    retirees = ecritures_retirees(avant, droits, jokers) if existe else []
    if retirees and not getattr(args, "retire_ecriture", False):
        une = len(retirees) == 1
        out.erreur(
            "✗ %s écrit aujourd'hui (%s), et l'attendu ne garde pas %s : le REVOKE %s lui "
            "retirerait. Qui écrit est d'ordinaire l'utilisateur de l'ETL et du cockpit, qui "
            "tombent sans %s — à faire : pour un profil de lecture, un lecteur à part, %s "
            "(<nouveau> : un nom neuf) ; ne relance avec --retire-ecriture que si %s n'écrit pour "
            "personne (ni ETL, ni cockpit, ni badge d'un poste ou du déploiement)"
            % (cible, " | ".join(retirees), "cette écriture" if une else "ces écritures",
               "la" if une else "les", "elle" if une else "elles",
               _commande_lecteur(var, meta), nom))
        return 1
    etat, actuel = etat_utilisateur(conn, nom, hote, droits, var, args.root, avant=avant,
                                    rotation=args.rotation, jokers=jokers)
    if actuel:
        out.ajouter_secret(actuel)
    if not args.oui:
        return _plan_utilisateur(out, cfg, nom, hote, droits, var, etat)
    if etat["tables_absentes"]:
        # Rien ne s'écrit : le GRANT de la table échouerait après le CREATE USER.
        out.erreur("✗ %s n'existe%s pas : %s"
                   % (", ".join("%s.%s" % c for c in etat["tables_absentes"]),
                      "nt" if len(etat["tables_absentes"]) > 1 else "", _TABLE_ABSENTE))
        return 1

    url_posee = {}

    def poser_url(url):
        # Le mot de passe s'écrit TOUT DE SUITE : un utilisateur dont le mot
        # de passe n'aurait été gardé nulle part serait inutilisable.
        try:
            _config.ecrire_env(secret.racine(args.root), var, url)
        except Exception as e:  # noqa: BLE001
            raise DroitsIncomplets(
                "%s a reçu un mot de passe mais %s n'a pas pu être écrite dans .env (%s) — à "
                "faire : corrige l'écriture, puis relance avec --rotation"
                % (cible, var, type(e).__name__))
        url_posee["url"] = url
        out.dire("✓ %s enregistré dans .env (le mot de passe n'est pas affiché)" % var)

    fait = jouer_utilisateur(conn, cfg, nom, hote, droits, var, etat, dire=out.dire,
                             poser_url=poser_url, secret_tire=out.ajouter_secret)
    out.dire("droits relus (SHOW GRANTS FOR %s) :" % cible)
    for g in fait["relus"]:
        out.dire("  %s" % g)
    if fait["refus"]:
        for r in fait["refus"]:
            out.erreur("✗ %s" % r)
        return 1
    if fait["mdp_pose"] and hote == "%":
        # La preuve que l'URL écrite ouvre bien l'utilisateur, depuis ce poste.
        test = secret.tester_mysql(url_posee["url"])
        if test["etat"] == "echec":
            out.erreur("✗ %s enregistré, mais %s — à faire : %s"
                       % (var, test["detail"], test["a_faire"]))
            return 1
        out.dire("%s %s" % ("✓" if test["etat"] == "ok" else "·", test["detail"]))
    out.dire("%s %s ; droits relus : %s" % (var, "posé" if fait["mdp_pose"] else "inchangée",
                                             resume(fait["relus"], jokers)))
    return 0


def cmd_droits(args, out):
    nom = args.nom or ""
    if not UTILISATEUR_RX.match(nom) and nom not in UTILISATEURS_PROTEGES:
        out.erreur("✗ nom d'utilisateur invalide : %r" % nom)
        return 1
    if args.hote is not None and not HOTE_RX.match(args.hote):
        out.erreur("✗ hôte invalide : %r" % args.hote)
        return 1
    admin = _admin(args, out)
    if admin is None:
        return 1
    url, cfg = admin
    conn = _connecter(url, cfg, out)
    if conn is None:
        return 1
    try:
        # Les droits se relisent dans le mode du serveur : un `\_` est un
        # caractère du nom sous partial_revokes actif.
        jokers = jokers_du_serveur(conn)
        liste = [args.hote] if args.hote is not None else (hotes(conn, nom) or ["%"])
        lignes = []
        for h in liste:
            g = show_grants(conn, nom, h)
            lignes.append({"compte": utilisateur_sql(nom, h), "existe": g is not None,
                           "grants": g or [],
                           "resume": resume(g, jokers) if g is not None else None,
                           "hors": analyser(g, jokers)["hors"] if g is not None else []})
    finally:
        _fermer(conn)
    if args.json:
        out.dire(json.dumps({"utilisateur": nom, "partial_revokes": not jokers, "lignes": lignes},
                            ensure_ascii=False, indent=2))
    else:
        out.dire("le serveur : %s" % mode_lisible(jokers))
        for x in lignes:
            if not x["existe"]:
                out.dire("%s : l'utilisateur SQL n'existe pas" % x["compte"])
                continue
            out.dire("%s : %s" % (x["compte"], x["resume"]))
            for g in x["grants"]:
                out.dire("  %s" % g)
            for g in x["hors"]:
                out.dire("  ⚠ hors périmètre : %s" % g)
    return 0 if any(x["existe"] for x in lignes) else 1


def _droits_gardes(a, meta, exacte=True):
    """`(lit, tables)` : les droits relus du profil MOINS la base méta
    entière et ses tables sensibles, tels que `utilisateur` les reçoit
    (`--lit`, `--lit-table`). `lit` vaut None quand ils ne se disent pas
    ainsi : un droit d'écriture, un privilège hors norme, ou des droits
    globaux (`exacte=False`), derrière lesquels un schéma dont le profil a
    besoin peut n'avoir aucun droit à son nom — l'opérateur choisit."""
    autres = [(s, p) for s, p in sorted(a["schemas"].items()) if not _dans_la_meta(s, meta)]
    lit = None
    if exacte and all(_nature(p) == LECTURE for _, p in autres):
        lit = [s for s, _ in autres]
    return lit, ["%s.%s" % c for c in sorted(a["tables"]) if not _sensible(c, meta)]


def _commande_sans_meta(user, var, a, meta, exacte=True):
    """La commande `utilisateur` qui rend au profil ses droits relus MOINS la
    base méta entière et ses tables sensibles — en toutes lettres quand ils
    se disent en `--lit` et `--lit-table`, avec `<ses schémas>` à choisir
    sinon (`_droits_gardes`). Seulement pour un utilisateur qui ne fait que
    lire : celui qui écrit reçoit `_a_faire_lecteur`, jamais cette commande."""
    lit, tables = _droits_gardes(a, meta, exacte)
    if lit is None or not (lit or tables):
        droits = "--lit <ses schémas, sans %s>" % meta["base"]
    else:
        droits = " ".join(p for p in ("--lit %s" % ",".join(lit) if lit else "",
                                      "--lit-table %s" % ",".join(tables) if tables else "")
                          if p)
    return ".venv/bin/python -m core.base_core utilisateur %s %s --env %s" % (user, droits, var)


def _meta_lue(user, var, a, meta, exacte=True, repris=None):
    """Ce que le profil lit de la base méta sans devoir le lire → `(constat,
    à faire)`, ou None. Un droit sur le schéma entier donne tout (sous une
    base unique à préfixe, la base métier porte les tables méta : un droit
    sur elle les donne aussi) ; un droit sur une table sensible donne cette
    table. Le rapport de conformité, seul, reste permis : `GRANT SELECT` sur
    cette table. `exacte` : voir `_commande_sans_meta`. L'à faire réduit
    l'utilisateur du profil : `verifier_profil` ne le garde que pour un
    utilisateur qui ne fait que lire. Le constat se juge sur `a`, les droits
    relus ; la commande redit `repris` (`_droits_repris` : sous
    `partial_revokes` actif, un nom échappé y prend son nom simple), `a` à
    défaut."""
    repris = a if repris is None else repris
    entiere = [s for s in sorted(a["schemas"]) if _dans_la_meta(s, meta)]
    sensibles = [c for c in sorted(a["tables"]) if _sensible(c, meta)]
    if not entiere and not sensibles:
        return None
    base, prefixe = meta["base"], meta["prefixe"]
    dits = []
    if entiere:
        privs = frozenset().union(*(a["schemas"][s] for s in entiere))
        noms = ", ".join("`%s`" % s for s in entiere)
        en_plus = "" if privs == PRIVILEGES[LECTURE] else " (%s)" % ", ".join(sorted(privs))
        if prefixe:
            dits.append("lit toute la base %s%s, qui porte aussi les tables méta (préfixe %s) : %s"
                        % (noms, en_plus, prefixe, _CE_QUE_PORTE_LA_META))
        else:
            dits.append("lit toute la base méta %s%s : %s" % (noms, en_plus, _CE_QUE_PORTE_LA_META))
    if sensibles:
        dits.append("lit %s de la base méta : %s"
                    % ("une table sensible" if len(sensibles) == 1 else "des tables sensibles",
                       ", ".join("%s.%s" % c for c in sensibles)))
    if entiere and prefixe:
        # Ses autres schémas restent lus : la commande les redit.
        lit, _ = _droits_gardes(repris, meta, exacte)
        faire = ("ne lui donne que ses tables métier, une à une : .venv/bin/python -m "
                 "core.base_core utilisateur %s %s--lit-table %s.<table>,… --env %s (au lieu de "
                 "--lit %s) — ou sépare la base méta (meta_db à elle, meta_prefix vide : "
                 "docs/method/methode.md, § 7)"
                 % (user, ("--lit %s " % ",".join(lit) if lit
                           else "[--lit <ses autres schémas>] " if lit is None else ""),
                    entiere[0], var, entiere[0]))
    else:
        quoi = (["%s de --lit" % entiere[0]] if entiere else []) + (
            ["%s de --lit-table" % ("la table sensible" if len(sensibles) == 1
                                    else "les tables sensibles")] if sensibles else [])
        faire = ("retire %s : %s (GRANT, REVOKE, GRANT : son mot de passe ne change pas)"
                 % (" et ".join(quoi), _commande_sans_meta(user, var, repris, meta, exacte)))
    rapport = "%s.%sconformite_reports" % (base, prefixe)
    return " ; ".join(dits), (
        "%s ; pour les rapports de conformité, ne lui donne que GRANT SELECT ON `%s`.`%s"
        "conformite_reports` (--lit-table %s)" % (faire, base, prefixe, rapport))


def _ecrivain(user, badge, ecrit):
    """Le constat d'un profil dont l'utilisateur SQL écrit — celui du badge,
    ou un utilisateur qui écrit, où que ce soit (`ecritures` : un schéma
    métier, la base méta, un droit global) —, ou None."""
    if badge:
        return ("l'utilisateur SQL %s est celui de l'instance (%s) : il écrit, et un profil de "
                "lecture ne le partage pas" % (user, BADGE_ENV))
    if ecrit:
        return ("l'utilisateur SQL %s écrit (%s), et un profil de lecture ne le partage pas"
                % (user, " | ".join(ecrit)))
    return None


def _a_faire_lecteur(user, var, meta, badge):
    """La consigne d'un profil dont l'utilisateur SQL écrit : un lecteur à
    part — sa nouvelle URL reportée dans le déploiement, et prouvée en
    PRODUCTION (la preuve de ce poste ne voit pas le déploiement) —, jamais
    une réduction sur place : `utilisateur <user>` n'y vient qu'en dernier,
    une fois la nouvelle URL en service, et jamais pour le badge. Réduit
    avant, l'utilisateur couperait ce qui le sert encore — le badge, l'ETL
    et le cockpit toujours."""
    cible = _variable_de_lecteur(var)
    faire = ("crée-lui un lecteur à part : %s (<nouveau> : un nom neuf, jamais %s), puis reporte "
             "la nouvelle URL dans le déploiement (web et MCP), et prouve-le en production : sous "
             "un compte de ce profil, par le MCP (read_sql) ou la console SQL, SELECT "
             "CURRENT_USER() rend <nouveau>" % (_commande_lecteur(cible, meta), user))
    if cible != var:
        faire = ("donne-lui une variable à lui (son url_env dans .doctrine.json : %s), puis %s"
                 % (cible, faire))
    if badge:
        return "%s ; ne retire rien à %s : l'ETL et le cockpit en ont besoin" % (faire, user)
    return ("%s ; une fois la nouvelle URL en service : DROP USER %s s'il ne sert plus, sinon "
            ".venv/bin/python -m core.base_core utilisateur %s … --retire-ecriture"
            % (faire, user, user))


def _consigne_motif(user, var, a, meta, noms):
    """Sous jokers, la consigne d'un droit de schéma accordé sous un motif de
    LIKE (`noms` : ses schémas, déséchappés) : rejouer ses droits — la
    commande `utilisateur` ou la page Profils, qui accordent chaque schéma
    sous son nom échappé, puis retirent le seul motif par un REVOKE ciblé : la
    commande redit les droits relus, rien d'autre n'est en trop
    (`etat_utilisateur` → `revokes_noms`), et une base managée ne refuse
    pas ce REVOKE-là. Le nom échappé déjà accordé à côté du motif ne change
    rien : le GRANT ne fait rien de plus, le REVOKE ciblé retire le motif."""
    return ("rejoue ses droits, %s (GRANT, REVOKE du seul motif, GRANT : son mot de passe ne "
            "change pas) — chaque schéma s'y accorde sous son nom échappé (%s), et le REVOKE, "
            "ciblé, ne retire que le motif (une base managée ne le refuse pas, comme elle refuse "
            "le REVOKE global) ; ou, par un superadmin, « Modifier les sources » dans la page "
            "Profils du cockpit du poste (Administration › Profils)"
            % (_commande_sans_meta(user, var, a, meta),
               ", ".join("`%s`.*" % echapper_motif(n) for n in noms)))


def _droits_repris(a, jokers):
    """`a` (`analyser`) tel que la commande `utilisateur` le rejouerait :
    sous `partial_revokes` actif, chaque schéma accordé sous un nom échappé
    (`_un_nom_echappe` : une autre base) prend son nom simple — celui que la
    commande accorde, tel quel ; le nom échappé, lui, se retire. Sous
    jokers, `a` tel quel."""
    if jokers:
        return a
    schemas = {}
    for s, p in a["schemas"].items():
        n = _desechapper(s)
        n = n if _un_nom_echappe(s, jokers) and SCHEMA_RX.match(n) else s
        schemas[n] = schemas.get(n, frozenset()) | p
    return dict(a, schemas=schemas)


def _consigne_echappes(user, var, a, meta, noms):
    """La consigne d'un droit de schéma accordé sous un nom ÉCHAPPÉ, sous
    `partial_revokes` actif (`noms` : ses schémas, déséchappés ; `a` : ses
    droits repris, chaque nom échappé sous son nom simple —
    `_droits_repris`) : rejouer ses droits — la commande `utilisateur` ou la
    page Profils, qui accordent chaque schéma sous son nom tel quel, puis
    retirent le seul nom échappé par un REVOKE ciblé (`etat_utilisateur` →
    `revokes_noms`), qu'une base managée ne refuse pas."""
    simples = [n for n in noms if not _dans_la_meta(n, meta)] or noms
    return ("rejoue ses droits, %s (GRANT sous le nom tel quel, REVOKE du seul nom échappé, "
            "GRANT : son mot de passe ne change pas) — ce serveur lit un nom de base tel quel "
            "(partial_revokes actif) : chaque schéma s'y accorde sous son nom simple (%s), et le "
            "REVOKE, ciblé, ne retire que le nom échappé (une base managée ne le refuse pas, "
            "comme elle refuse le REVOKE global) ; ou, par un superadmin, « Modifier les "
            "sources » dans la page Profils du cockpit du poste (Administration › Profils), en y "
            "cochant %s"
            % (_commande_sans_meta(user, var, a, meta),
               ", ".join("`%s`.*" % n for n in simples), ", ".join(simples)))


def verifier_profil(nom, spec, root=None, valeurs=()):
    """Un profil de `.doctrine.json` mesuré sous SON badge → `{"profil",
    "url_env", "compte", "etat": ok|echec|non_mesure, "droits", "visibles",
    "schemas", "tables", "hors", "en_trop_visibles", "meta_sensible",
    "badge", "ecrit_meta", "partial_revokes", "detail", "a_faire", "note"}`
    (`compte` : l'utilisateur SQL, `user@hôte:port` ; `schemas` : ceux que
    ses droits nomment, entiers, lus dans le mode du serveur — `tables`,
    ses droits de table, `schéma.table` ; `partial_revokes` : le mode du
    serveur, lu sous la connexion du profil — `jokers_du_serveur` —, None
    s'il ne s'est pas mesuré).

    Échoue le profil qui voit plus que ses droits (globaux, `GRANT OPTION`,
    base visible hors de ses droits : le piège DigitalOcean — ou, sous
    jokers, un droit de schéma accordé sous un nom qui, lu comme motif de
    LIKE, couvre une autre base : `bases_sous_motif`, dit comme tel, sa
    consigne étant de rejouer ses droits, que `utilisateur` et la page
    Profils accordent sous leur nom échappé) ; sous `partial_revokes` actif,
    celui qui porte un droit de schéma accordé sous un nom ÉCHAPPÉ
    (`noms_echappes`) : ce serveur le lit tel quel, une autre base — le
    profil ne lit pas le schéma qu'il nomme —, sa consigne étant de rejouer
    ses droits, sous leur nom simple, le nom échappé retiré par un REVOKE
    ciblé (`_consigne_echappes`) ; et celui qui
    lit la base méta — le schéma entier, ou l'une de ses tables sensibles
    (`db_core.TABLES_META_SENSIBLES`, noms sous `meta_prefix`) : un profil de
    lecture qui lit `kpi_cache` lit toutes les cartes, hors visibilité, et
    celui qui lit `comptes` emporte les empreintes des mots de passe. Un
    droit de table sur une table non sensible (`conformite_reports`,
    `kpi_view`) est un droit comme un autre, affiché avec les schémas ; une
    base visible par ses seuls droits de table n'est pas en trop.
    `meta_sensible` nomme ce qui est lu à tort (`base.*`, `base.table`).

    Échoue aussi le profil dont l'utilisateur SQL ÉCRIT : celui du badge
    (`badge` : le même nom que l'utilisateur de `BI_DATABASE_URL`), ou un
    utilisateur qui détient un droit d'écriture, OÙ QUE CE SOIT
    (`ecritures` : un schéma métier, la base méta, une table, une colonne
    ou `*.*` ; `ecrit_meta` en garde la part sur la base méta). Sa consigne
    n'est JAMAIS de le réduire sur place : un lecteur à part, sa nouvelle
    URL reportée dans le déploiement et prouvée en production
    (`_a_faire_lecteur`) ; rien de retiré au badge ; à un autre utilisateur
    qui écrit, en dernier, une fois la nouvelle URL en service : `DROP
    USER`, ou `utilisateur <cet utilisateur> … --retire-ecriture`.

    `note` : ce qui se dit SANS échec. Sous jokers, un profil qui ne voit
    que ses droits, mais dont un droit de schéma porte encore un motif de
    LIKE qui ne couvre aucune autre base aujourd'hui (`noms_en_motif`),
    reste `ok` — un échec lui couperait ce qu'il lit à bon droit —, et
    `note` le dit, `a_faire` portant la consigne : rejouer ses droits — le
    nom échappé, puis le REVOKE ciblé du seul motif, qu'une base managée ne
    refuse pas (`_consigne_motif`). Sous `partial_revokes` actif, aucun
    motif, aucune note."""
    var = spec.get("url_env")
    r = {"profil": nom, "url_env": var, "compte": None, "etat": "echec", "droits": None,
         "visibles": [], "schemas": [], "tables": [], "hors": [], "en_trop_visibles": [],
         "meta_sensible": [], "badge": False, "ecrit_meta": [], "partial_revokes": None,
         "detail": None, "a_faire": None, "note": None}
    url, _ = secret.valeur(var, root)
    if not url:
        r["detail"] = "%s absente (ni l'environnement ni .env)" % var
        r["a_faire"] = ("crée son utilisateur SQL (.venv/bin/python -m core.base_core "
                        "utilisateur <nom> --lit … --env %s), ou le client enregistre l'URL (%s)"
                        % (var, secret.commande(var, root=root)))
        return r
    valeurs = [url] + secret.mdp_de_url(url) + list(valeurs)
    try:
        cfg = db_core.parse_any_url(url)
    except Exception:  # noqa: BLE001
        cfg = None
    if not cfg or not cfg.get("host"):
        r["detail"] = "%s n'est pas une URL MySQL lisible" % var
        r["a_faire"] = "repose-la : %s" % secret.commande(var, root=root)
        return r
    cfg["database"] = None
    r["compte"] = "%s@%s:%s" % (cfg.get("user"), cfg.get("host"), cfg.get("port"))
    user = cfg.get("user") or "<nom>"
    try:
        meta = _base_meta(root)
    except ValueError as e:
        r["detail"] = "la base méta ne se lit pas dans les réglages : %s" % e
        r["a_faire"] = "corrige .doctrine.json (meta_db, meta_prefix)"
        return r
    badge = utilisateur_du_badge(root)
    r["badge"] = bool(badge) and cfg.get("user") == badge
    try:
        conn = db_core.open_conn(cfg)
    except Exception as e:  # noqa: BLE001
        sans_pymysql = (isinstance(e, ImportError)
                        and (getattr(e, "name", "") or "").startswith("pymysql"))
        if sans_pymysql:
            raison, a_faire = "pymysql absent de cet interpréteur", "lance-le avec .venv/bin/python"
        else:
            raison, a_faire = secret.raison_mysql(e, valeurs)
            raison = "connexion refusée : %s" % raison
        if r["badge"]:
            # Le verdict ne dépend pas des droits relus : l'utilisateur du
            # badge écrit, quoi qu'il porte.
            r["detail"] = "%s ; %s" % (_ecrivain(user, True, ()), raison)
            r["a_faire"] = _a_faire_lecteur(user, var, meta, True)
            return r
        if sans_pymysql:
            r["etat"] = "non_mesure"
        r["detail"], r["a_faire"] = raison, a_faire
        return r
    try:
        # Le mode du serveur, sous la connexion du profil : ses droits se
        # relisent selon lui — sous partial_revokes actif, un `\_` est un
        # caractère du nom.
        jokers = jokers_du_serveur(conn)
        grants = [str(_premiere(x)) for x in _requete(conn, "SHOW GRANTS")]
        visibles = bases(conn)
    finally:
        _fermer(conn)
    r["partial_revokes"] = not jokers
    a = analyser(grants, jokers)
    # Un droit de table rend sa base visible (SHOW DATABASES) : elle est accordée.
    accordes = set(a["schemas"]) | {s for s, _ in a["tables"]}
    r["droits"] = resume(grants, jokers)
    r["visibles"] = [b for b in visibles if b not in TOUJOURS_VISIBLES]
    r["schemas"] = sorted(a["schemas"])
    r["tables"] = ["%s.%s" % c for c in sorted(a["tables"])]
    r["hors"] = a["hors"]
    r["en_trop_visibles"] = [b for b in r["visibles"] if b not in accordes]
    r["meta_sensible"] = (["%s.*" % s for s in sorted(a["schemas"]) if _dans_la_meta(s, meta)]
                          + ["%s.%s" % c for c in sorted(a["tables"]) if _sensible(c, meta)])
    r["ecrit_meta"] = ecritures_meta(grants, meta, jokers)
    # Toute écriture compte — un schéma métier aussi : qui écrit quelque part
    # reçoit un lecteur à part, jamais une réduction sur place.
    ecrivain = _ecrivain(user, r["badge"], ecritures(grants, jokers))
    problemes = [ecrivain] if ecrivain else []
    if a["hors"]:
        problemes.append("droits hors de ses schémas : %s" % " | ".join(a["hors"]))
    if r["en_trop_visibles"]:
        n = len(r["en_trop_visibles"])
        problemes.append("voit %s hors de ses droits (%s%s)"
                         % ("1 base" if n == 1 else "%d bases" % n,
                            ", ".join(r["en_trop_visibles"][:5]), ", …" if n > 5 else ""))
    # Sous jokers, une base visible qu'un de ses droits de schéma COUVRE,
    # accordé sous un motif de LIKE (`app_1`.* couvre `app21`) : pas le
    # piège DigitalOcean. Rejouer ses droits le retire : la commande
    # `utilisateur`, comme la page Profils, accorde chaque schéma sous son
    # nom échappé. Sous partial_revokes actif, aucun motif.
    sous_motif = bases_sous_motif(grants, r["en_trop_visibles"], jokers)
    motifs = sorted(set(sous_motif.values()))
    if sous_motif:
        problemes.append("%s : dans %s, le _ remplace n'importe quel caractère, et %s aussi "
                         "accès à %s"
                         % (", ".join("%s.*" % m for m in motifs),
                            "ce droit" if len(motifs) == 1 else "ces droits",
                            "il donne" if len(motifs) == 1 else "ils donnent",
                            ", ".join(sorted(sous_motif))))
    # Sous partial_revokes actif, un droit accordé sous un nom ÉCHAPPÉ
    # (accordé échappé sans égard au mode du serveur) : ce serveur le lit tel
    # quel, une autre base — le profil ne lit pas le schéma qu'il semble
    # nommer. Dit comme tel.
    echappes = noms_echappes(grants, jokers)
    if echappes:
        bruts = ["`%s`.*" % b for _, bs in sorted(echappes.items()) for b in bs]
        un = len(bruts) == 1
        problemes.append(
            "%s : %s sous un nom échappé, que ce serveur lit tel quel (partial_revokes actif) — "
            "%s une autre base, barre oblique comprise : %s ne se %s pas par %s"
            % (", ".join(bruts), "un droit de schéma accordé" if un
               else "des droits de schéma accordés", "il désigne" if un else "chacun désigne",
               ", ".join(sorted(echappes)), "lit" if len(echappes) == 1 else "lisent",
               "lui" if un else "eux"))
    piege = bool(a["hors"] or r["en_trop_visibles"])
    piege_do = bool(a["hors"] or [b for b in r["en_trop_visibles"] if b not in sous_motif])
    # Ce que la commande rejouerait : chaque nom échappé sous son nom simple.
    repris = _droits_repris(a, jokers)
    meta_lue = _meta_lue(user, var, a, meta, exacte=not piege, repris=repris)
    if meta_lue:
        problemes.append(meta_lue[0])
    if problemes:
        r["detail"] = " ; ".join(problemes)
        if motifs:
            if piege_do or meta_lue:
                # La commande de la consigne qui suit (le piège, la base méta)
                # rejoue ses droits : elle retire aussi le motif.
                reprise = ("le motif : la commande qui suit le retire — elle accorde chaque schéma "
                           "sous son nom échappé (%s)"
                           % ", ".join("`%s`.*" % echapper_motif(m) for m in motifs))
            else:
                reprise = "le motif : %s" % _consigne_motif(user, var, a, meta, motifs)
        elif echappes:
            if piege_do or meta_lue:
                # La commande qui suit rejoue ses droits sous leur nom simple :
                # elle retire aussi les noms échappés.
                reprise = ("les noms échappés : la commande qui suit les reprend — elle accorde "
                           "chaque schéma sous son nom tel quel (%s)"
                           % ", ".join("`%s`.*" % n for n in sorted(echappes)
                                       if not _dans_la_meta(n, meta)))
            else:
                reprise = "les noms échappés : %s" % _consigne_echappes(user, var, repris, meta,
                                                                        sorted(echappes))
        else:
            reprise = None
        if ecrivain:
            r["a_faire"] = _a_faire_lecteur(user, var, meta, r["badge"])
        elif meta_lue:
            # Une seule commande : celle de la base méta ramène aussi
            # l'utilisateur à ses droits (le REVOKE balaie tout).
            r["a_faire"] = ("le piège DigitalOcean — un utilisateur SQL créé par l'API ou la "
                            "console voit tout le cluster — et la base méta : "
                            if piege_do else "") + ("%s ; " % reprise if reprise else "") \
                + meta_lue[1]
        else:
            r["a_faire"] = " ; ".join(x for x in (reprise, (
                "le piège DigitalOcean — un utilisateur SQL créé par l'API ou la console voit "
                "tout le cluster : .venv/bin/python -m core.base_core utilisateur %s --lit <ses "
                "schémas> --env %s (GRANT, REVOKE, GRANT : son mot de passe ne change pas)"
                % (user, var)) if piege_do else None) if x)
        return r
    r["etat"] = "ok"
    r["detail"] = "%s ; ne voit que ses schémas%s" % (r["droits"],
                                                       " et ses tables" if a["tables"] else "")
    # Sous jokers, un motif qui ne couvre RIEN aujourd'hui (sinon : l'échec
    # plus haut) se juge, comme partout, par son nom tel qu'accordé — mais
    # sans échec : le profil ne lit que ses droits, et un échec lui couperait
    # ce qu'il lit. Sous partial_revokes actif, aucun motif : rien à noter.
    en_motif = noms_en_motif(grants, jokers)
    if en_motif:
        bruts = ["`%s`.*" % b for _, bs in sorted(en_motif.items()) for b in bs]
        un = len(bruts) == 1
        r["note"] = ("%s : dans %s, le _ remplace n'importe quel caractère. Aucune autre base "
                     "n'est concernée aujourd'hui, mais %s accès à une base créée plus tard avec "
                     "un nom presque identique"
                     % (", ".join(bruts), "ce droit" if un else "ces droits",
                        "il donnerait" if un else "ils donneraient"))
        r["a_faire"] = _consigne_motif(user, var, a, meta, sorted(en_motif))
    return r


def cmd_verifier(args, out):
    root = secret.racine(args.root)
    try:
        profils = _config.charger(root).get("profils") or {}
    except _config.ConfigError as e:
        out.erreur("✗ %s — à faire : corrige .doctrine.json" % e)
        return 1
    if not profils:
        out.erreur("✗ aucun profil dans .doctrine.json — à faire : déclare les profils (un "
                   "utilisateur SQL non nominatif chacun, son url_env)")
        return 1
    res = [verifier_profil(n, profils[n], root, out.secrets) for n in sorted(profils)]
    for r in res:
        for k in ("detail", "a_faire", "note"):
            r[k] = secret.caviarder(r[k], out.secrets) if r[k] else None
    if args.json:
        out.dire(json.dumps({"profils": res}, ensure_ascii=False, indent=2))
    else:
        marques = {"ok": "✓", "echec": "✗", "non_mesure": "·"}
        for r in res:
            # Une note ne fait pas échouer : la sortie reste 0, la consigne se dit.
            suite = ((" — sans échec : %s" % r["note"] if r["note"] else "")
                     + (" — à faire : %s" % r["a_faire"]
                        if r["a_faire"] and (r["etat"] != "ok" or r["note"]) else ""))
            out.dire("%s %s (%s%s) : %s%s" % (
                marques[r["etat"]], r["profil"], r["url_env"],
                ", %s" % r["compte"] if r["compte"] else "", r["detail"], suite))
    return 1 if any(r["etat"] == "echec" for r in res) else 0


def main(argv=None):
    p = cli_core.Analyseur(prog="core.base_core", description=USAGE, epilog=EPILOG,
                           formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd")

    def commun(sp, admin=True):
        sp.add_argument("--root", default=None, help="la racine de l'instance (son .env)")
        if admin:
            sp.add_argument("--admin", default=None, metavar="VAR",
                            help="la variable de l'URL d'administration (défaut : %s)" % ADMIN_ENV)

    s = sub.add_parser("schemas", help="créer les schémas de l'entrepôt")
    s.add_argument("noms", nargs="+", metavar="SCHEMA")
    s.add_argument("--oui", action="store_true", help="exécuter (sans : le plan seul)")
    commun(s)
    u = sub.add_parser("utilisateur", help="un utilisateur SQL par profil, ses droits relus")
    u.add_argument("nom")
    u.add_argument("--lit", default="", help="schémas en lecture (s1,s2)")
    u.add_argument("--ecrit", default="", help="schémas en écriture (s3,…)")
    u.add_argument("--lit-table", default="", dest="lit_table", metavar="SCHEMA.TABLE,…",
                   help="tables en lecture, une à une (ex. etl_meta.conformite_reports : le "
                        "rapport de conformité sans le reste de la base méta)")
    u.add_argument("--env", required=True, metavar="VAR",
                   help="la variable de .env qui reçoit l'URL")
    u.add_argument("--hote", default="%", help="l'hôte de l'utilisateur SQL (défaut : %%)")
    u.add_argument("--rotation", action="store_true", help="un nouveau mot de passe")
    u.add_argument("--retire-ecriture", action="store_true", dest="retire_ecriture",
                   help="retirer à un utilisateur une écriture qu'il a aujourd'hui et que "
                        "--ecrit ne garde pas, en sachant qu'il n'écrit pour personne (jamais "
                        "le badge)")
    u.add_argument("--oui", action="store_true", help="exécuter (sans : le plan seul)")
    commun(u)
    d = sub.add_parser("droits", help="SHOW GRANTS, lisible")
    d.add_argument("nom")
    d.add_argument("--hote", default=None, help="une seule ligne d'hôte (défaut : toutes)")
    d.add_argument("--json", action="store_true")
    commun(d)
    v = sub.add_parser("verifier", help="chaque profil avec sa connexion : droits et bases "
                                        "visibles")
    v.add_argument("--json", action="store_true")
    commun(v, admin=False)
    args = p.parse_args(argv)
    if not args.cmd:
        p.print_help()
        return 0
    out = _Sortie(secret.valeurs_secretes(args.root))
    try:
        # `--root` vaut pour tout ce qui lit la racine sans la recevoir — dont
        # l'autorité TLS du `.env` (`db_core.contexte_tls`).
        with db_core.dans_la_racine(args.root):
            return {"schemas": cmd_schemas, "utilisateur": cmd_utilisateur,
                    "droits": cmd_droits, "verifier": cmd_verifier}[args.cmd](args, out)
    except Exception as e:  # noqa: BLE001 — jamais une trace, jamais un secret
        out.erreur("base_core : erreur interne — %s: %s" % (type(e).__name__, e))
        return 2


if __name__ == "__main__":
    sys.exit(main())
