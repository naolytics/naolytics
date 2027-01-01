"""Le carnet d'installation — le châssis (MANAGED par doctrine-core).

La ligne de commande, ses règles et ses sorties : `USAGE` et `EPILOG`.

Le trou que ce moteur bouche : une installation tient en une session, mais
elle peut s'interrompre, changer de poste ou de personne, et attendre un
tiers (l'accès à une source). Sans état écrit, la session suivante repart
de la conversation — qui n'existe plus — et l'installation se perd entre
deux attentes.

Le principe : un CARNET, `installation.json` à la racine de l'instance,
versionné (il se partage entre sessions et entre personnes, comme le reste
de la connaissance). Il dit, pour chacune des quatre étapes (`PHASES`), si
elle est à venir, en cours ou faite — avec sa date et la preuve qui l'a
close —, ce qu'on attend et de qui, et ce qui s'est passé (le journal).
`PHASES` est la source unique des étapes : leur état à obtenir et leur
preuve sont lus tels quels par `etat`, la reprise et la compétence
d'installation, jamais recopiés. Aucune étape ne porte de repère de temps :
ce qui suit l'installation — ouvrir aux équipes, consolider — est de
l'usage, hors du carnet. Une source dont l'accès n'est pas arrivé ne
retient pas la clôture : son ATTENTE reste ouverte au carnet clos, la
reprise de chaque session la rappelle, et elle se lève le jour où l'accès
arrive — un carnet clos n'enterre rien.

Le parcours a compté huit étapes (le format 1 du carnet), puis six (le
format 2) ; un carnet de ces formats se relit dans les quatre
(`_migrer_v1`, `_migrer_v2`), sans geste, et s'écrit ainsi au geste
suivant — la migration notée au journal.

Ce que le carnet ne porte pas : des noms de personnes (des rôles : « DSI »,
« la direction financière » — une adresse e-mail est refusée), des secrets
(refusés avec les motifs du harnais), des réponses métier (elles vont à
leur place dans `docs/`). Ce qui en monte au control plane : des compteurs
(`telemetrie`), jamais un texte.

Une étape ne se clôt pas sur parole : `terminer` lance les contrôles
mesurables de l'étape (`core.verifier`, `controles_phase`) ; un échec
refuse, sauf `--forcer`, qui l'écrit dans la preuve. Chaque geste pousse la
télémétrie au mieux (jamais d'exception, jamais plus de 15 s), sauf
`--sans-envoi`. `reprise`, lancé par le crochet SessionStart, ne touche ni
le réseau ni la base : il lit le carnet et le résume, ou se tait — et dit
d'abord, en une ligne, une licence suspendue ou à renouveler (le juge, sur
le fichier de la clé et l'environnement), pour que l'agent le sache avant
de travailler.

Stdlib uniquement, Python 3.9 : ce module tourne sur le Python du poste,
avant qu'un environnement n'existe.
"""
import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

from . import cli_core, db_core

USAGE = """\
Le carnet d'installation (installation.json) : les quatre étapes, leurs
preuves, les attentes et le journal.

  python3 -m core.installation_core COMMANDE [--root DIR] [--json]
  etat [--sans-mesure] · reprise · poste · environnement
  ouvrir [--note "…"] [--forcer] · commencer N · terminer N --preuve "…"
        [--url URL] [--cle-env VAR] [--forcer]
  attendre --qui "<rôle>" --quoi "…" [--phase N] · lever ID
  noter "…" [--phase N] · clore
  chaque commande qui écrit : [--sans-envoi]
"""

EPILOG = """\
terminer 2, 3 et 4 lance des contrôles qui touchent la base, sous
l'interpréteur qui le lance : .venv/bin/python. terminer --forcer ne sert
qu'au contrôle qui ne peut pas passer, pour une raison que la preuve écrit.

Sorties : 0 fait · 1 refus (ce qui manque est dit) · 2 erreur interne ;
reprise sort toujours 0.
"""

FICHIER = "installation.json"
MARQUEUR = ".doctrine-core.json"
# Une instance installée sans carnet (`_deja_installee`) n'en a pas, et n'en
# aura jamais : la dire installée plutôt que d'envoyer l'agent l'ouvrir.
DEJA_INSTALLEE = ("instance déjà installée : aucune installation à conduire ici — CLAUDE.md "
                  "conduit le travail courant")
VERSION = 3
SEUIL_BLOCAGE_J = 5
ENVOI_DELAI_S = 15        # la télémétrie ne retient jamais un geste plus longtemps
_HTTP_DELAI_S = 10        # …et son appel HTTP rend la main avant : rien ne reste en vol
COMPETENCE = ".claude/skills/installation-doctrine/SKILL.md"

ETATS = ("a_venir", "en_cours", "faite")
QUI_MAX, QUOI_MAX, TEXTE_MAX = 80, 300, 500

PHASES = [
    {
        "n": 1,
        "cle": "amorce",
        "titre": "Amorce",
        "avec": "la personne qui installe",
        "allume": "le dépôt de l'instance sur le poste, sa licence, le carnet",
        "etat": ("Naolytics est installé dans un dépôt git local, avec la licence de "
                 "l'instance. Le harnais juge chaque commit. Le poste a ce que la suite "
                 "demande : git, un Python 3.10 ou plus, l'environnement du serveur. Le "
                 "carnet d'installation est ouvert. Rien ne tourne sur le poste : ni "
                 "démonstration, ni cockpit local, ni compte — la suite se passe en ligne."),
        "preuve": ("Licence valide et version installée ; aucun refus du harnais ; le .env du "
                   "poste porte chaque variable déclarée ; l'environnement du serveur est "
                   "créé."),
    },
    {
        "n": 2,
        "cle": "ligne",
        "titre": "Mise en ligne",
        "avec": "la personne qui installe",
        "allume": "l'entrepôt, le cockpit et le MCP en ligne, le premier compte, Claude branché",
        "etat": ("L'hébergement est au nom de l'entreprise, et le dépôt dans sa forge. "
                 "L'entrepôt MySQL existe, dédié, avec un utilisateur SQL par usage. Le "
                 "cockpit, le MCP et le worker sont en ligne. La personne a créé le premier "
                 "compte sur le cockpit en ligne, par le lien d'ouverture, et son Claude y est "
                 "branché par le connecteur."),
        "preuve": (".venv/bin/python -m core.verifier --phase 2 --url <adresse> sort à 0 ; "
                   "dans Claude, par le seul connecteur, le brief de l'instance répond sous le "
                   "compte de la personne."),
    },
    {
        "n": 3,
        "cle": "sources",
        "titre": "Sources et droits",
        "avec": "la personne qui installe, les rôles qui ouvrent les accès",
        "allume": "les vraies données dans l'entrepôt, ce que chaque profil en lit",
        "etat": ("Tous les outils du système d'information sont déclarés, en une fois. Chacun "
                 "est répliqué dans l'entrepôt à fréquence fixe, sa santé mesurée, ou attendu "
                 "au carnet — l'accès à créer, et le rôle qui l'ouvre. Pour chaque source "
                 "répliquée, ce que chaque profil lit est décidé avec la personne, posé et "
                 "relu sur la base. Ce que les données montrent est écrit dans la doctrine, "
                 "en base."),
        "preuve": ("Le cycle sort sans erreur, la santé est « ok », la fraîcheur de la source "
                   "critique est mesurée ; les droits relus (SHOW GRANTS) sont ceux de chaque "
                   "profil ; la personne qui tient le registre des traitements sait quelles "
                   "données personnelles contient chaque source ; dans Claude, par le connecteur, "
                   "une question reçoit un chiffre lu dans l'entrepôt, dit calculé, pas vérifié."),
    },
    {
        "n": 4,
        "cle": "tableau",
        "titre": "Premier tableau",
        "avec": "la personne qui installe",
        "allume": "un tableau construit dans Claude, converti au cockpit, puis en code",
        "etat": ("Un premier tableau, construit dans Claude sur les vraies données et repris avec "
                 "la personne, est devenu un tableau du cockpit, puis du code : un module par "
                 "carte, dans le dépôt, qui rend le chiffre de sa carte. Le cockpit en ligne "
                 "l'affiche. Le carnet est clos."),
        "preuve": (".venv/bin/python -m core.verifier --phase 4 --url <adresse> sort à 0 : le "
                   "registre se charge, chaque onglet affiche une carte calculée sur l'entrepôt, "
                   "le code du tableau est poussé ; la personne voit le tableau dans le cockpit "
                   "en ligne ; le carnet est clos."),
    },
]
TOTAL = len(PHASES)

# Le parcours en huit étapes (format 1 du carnet), relu dans les six du
# format 2 : ce que chacune des six en REPRENAIT. Une étape migrée est faite
# quand toutes celles qu'elle reprend l'étaient.
TOTAL_V1 = 8
REPREND = {1: (1,), 2: (2,), 3: (3,), 4: (4, 6), 5: (5, 7), 6: (6, 7, 8)}
# Une attente va à l'étape qui fait ce qu'elle attendait.
ATTENTE_V1 = {1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6, 7: 5, 8: 6}

# Le parcours en six étapes (format 2) — amorce, cadrage, socle technique,
# sources et premiers tableaux, ouverture aux équipes, consolidation —, relu
# dans les quatre d'aujourd'hui. La mise en ligne reprend le socle (la forge,
# l'entrepôt) et l'ouverture (le cockpit et le MCP servis, les comptes) ; les
# sources, l'ancienne 4 ; le premier tableau, l'ancienne 4 (un tableau par
# onglet, sur l'entrepôt) et l'ouverture (le cockpit qui le sert). Le cadrage
# et la consolidation ne sont plus des étapes : ce qu'ils portaient se fait à
# l'usage, après l'installation.
TOTAL_V2 = 6
REPREND_V2 = {1: (1,), 2: (3, 5), 3: (4,), 4: (4, 5)}
# Une attente du parcours en six va à l'étape qui fait ce qu'elle attendait :
# celles du cadrage et de l'ouverture (un accès à l'hébergement, le domaine) à
# la mise en ligne, celles de la consolidation à la dernière étape.
ATTENTE_V2 = {1: 1, 2: 2, 3: 2, 4: 3, 5: 2, 6: 4}
# Le nombre d'étapes de chaque format, par son numéro.
_NOMBRES = {1: "huit", 2: "six"}

# Le poste : ce qui fait tourner le serveur et le MCP (Python ≥ 3.10 ; l'amorce,
# elle, se contente de 3.9). Les noms essayés, et les dossiers où un Python
# installé à côté de celui du système se trouve sans être sur le PATH.
PYTHON_MIN = (3, 10)
PYTHON_EPROUVE = (3, 13)          # au-delà : accepté, mais après un Python éprouvé
PYTHONS = ("python3.13", "python3.12", "python3.11", "python3.10", "python3")
DOSSIERS_PYTHON = ("/opt/homebrew/bin", "/usr/local/bin")

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
_CONTROLE = re.compile(r"[\x00-\x1f\x7f]")


class CarnetIllisible(ValueError):
    """`installation.json` présent mais illisible (un conflit de fusion, une
    édition à la main) : aucun geste ne l'écrase — il se répare d'abord."""


# ── outillage ───────────────────────────────────────────────────────────────

_voisin = db_core.voisin


def _stderr(message):
    print(message, file=sys.stderr)


def _maintenant():
    return datetime.now(timezone.utc)


def _instant(now):
    """Un instant CONSCIENT de son fuseau, en UTC : ce que les gestes
    comparent. Un `now` naïf (injecté par un test) est pris pour de l'UTC."""
    now = now or _maintenant()
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def _iso(dt):
    return _instant(dt).strftime("%Y-%m-%dT%H:%M:%SZ")


def _lire_iso(valeur):
    """`2026-09-26T14:02:00Z` → datetime UTC, ou None : un horodatage abîmé
    à la main ne fait pas tomber le résumé, il se lit « inconnu »."""
    if not isinstance(valeur, str) or not valeur.strip():
        return None
    s = valeur.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        return _instant(datetime.fromisoformat(s))
    except (ValueError, OverflowError):   # 0001-01-01T00:00:00+01:00 sort de l'UTC
        return None


def _jours(depuis, now):
    """Jours pleins (24 h) écoulés depuis `depuis` — 0 si inconnu ou futur."""
    dt = _lire_iso(depuis)
    if dt is None:
        return 0
    return max(0, int((_instant(now) - dt).total_seconds() // 86400))


def _date(valeur):
    """JJ/MM/AAAA, à l'heure du poste (ce que lit la personne) — « ? » si
    l'horodatage ne se lit pas."""
    dt = _lire_iso(valeur)
    return dt.astimezone().strftime("%d/%m/%Y") if dt else "?"


def _racine(root):
    return Path(root).resolve() if root else Path(db_core.racine())


def _phase(n):
    """Le numéro d'étape, validé : un entier de 1 à `TOTAL` (« 3 » se lit 3 ;
    2.5 ne se tronque pas en 2, un booléen n'est pas un numéro)."""
    v = None
    if not isinstance(n, bool):
        try:
            v = int(n)
        except (TypeError, ValueError):
            v = None
        if isinstance(n, float) and n != v:
            v = None
    if v is None or not 1 <= v <= TOTAL:
        raise ValueError("étape inconnue : %r — à faire : un numéro de 1 à %d" % (n, TOTAL))
    return v


def _secret(texte):
    """Le nom du secret que le harnais verrait dans `texte`, ou None. LE
    jugement du crochet (`gate.checks.secret_dans` : chaque occurrence,
    jetons jamais blanchis) : le carnet est versionné, un secret refusé ici
    n'a pas à être retiré d'un commit plus tard. Aucun repli sur ses motifs
    (`SECRET_PATTERNS`) : le harnais descend dans le même miroir que ce
    module — sans lui, ou sans `secret_dans`, None."""
    juger = getattr(_voisin("gate.checks"), "secret_dans", None)
    return juger(texte) if juger is not None else None


def _texte(valeur, champ, maximum):
    """Un texte du carnet : une ligne, borné, sans adresse e-mail ni secret.
    Le carnet se lit dans un terminal, dans le cockpit et dans le dépôt : ce
    qui n'y tient pas en une ligne a sa place ailleurs (`docs/`)."""
    t = valeur.strip() if isinstance(valeur, str) else ""
    if not t:
        raise ValueError("%s : vide — à faire : une phrase qui dit le fait" % champ)
    if len(t) > maximum:
        raise ValueError("%s : %d caractères, %d au plus — à faire : resserrer ; le détail "
                         "a sa place dans docs/" % (champ, len(t), maximum))
    if _CONTROLE.search(t):
        raise ValueError("%s : une seule ligne, sans saut de ligne ni tabulation — à faire : "
                         "resserrer en une phrase" % champ)
    if _EMAIL.search(t):
        raise ValueError("%s : une adresse e-mail désigne une personne, et le carnet est dans le "
                         "dépôt — à faire : écrire un rôle (« DSI », « direction financière »)"
                         % champ)
    nom = _secret(t)
    if nom:
        raise ValueError("%s : ce texte semble contenir un secret (%s) — à faire : le mettre dans "
                         ".env, où le client le colle (python3 -m core.secret ouvrir) ; le carnet "
                         "dit seulement qu'il est enregistré" % (champ, nom))
    return t


# ── le fichier ──────────────────────────────────────────────────────────────

def _neuf(now):
    iso = _iso(now)
    phases = {str(p["n"]): {"etat": "a_venir"} for p in PHASES}
    phases["1"] = {"etat": "en_cours", "depuis": iso}
    return {"version": VERSION, "ouverte_le": iso, "close_le": None, "phases": phases,
            "attentes": [], "journal": [], "dernier_progres": iso}


def _normaliser(data):
    """Le carnet tel que les gestes le supposent : les quatre étapes présentes
    avec un état connu, des listes où il en faut — un carnet du parcours en
    huit étapes ou en six relu dans les quatre (`_migrer_v1`, `_migrer_v2`).
    Une clé inconnue (une version future) est gardée telle quelle."""
    if not isinstance(data, dict):
        raise CarnetIllisible("%s illisible : un objet JSON est attendu" % FICHIER)
    # La note de migration naît de la relecture, jamais du fichier : elle
    # entre au journal sans passer par `_texte`.
    data.pop(_A_NOTER, None)
    for cle in ("attentes", "journal"):
        brut = data.get(cle)
        data[cle] = [x for x in brut if isinstance(x, dict)] if isinstance(brut, list) else []
    origine = _format(data)
    if origine:
        try:
            if origine == 1:
                _migrer_v1(data)
            _migrer_v2(data, origine)
        except Exception as e:  # noqa: BLE001 — un ancien carnet édité à la main
            raise CarnetIllisible(
                "%s illisible : son ancien format est illisible (%s) — à faire : le réparer avant "
                "toute autre chose" % (FICHIER, type(e).__name__)) from None
    phases = data.get("phases") if isinstance(data.get("phases"), dict) else {}
    propres = {}
    for p in PHASES:
        e = phases.get(str(p["n"]))
        e = dict(e) if isinstance(e, dict) else {}
        if e.get("etat") not in ETATS:
            e["etat"] = "a_venir"
        propres[str(p["n"])] = e
    data["phases"] = propres
    data.setdefault("version", VERSION)
    data.setdefault("close_le", None)
    if not data.get("dernier_progres"):
        data["dernier_progres"] = data.get("ouverte_le")
    return data


# ── les parcours en huit et en six étapes, relus dans les quatre ────────────

# La note de migration, en attente du premier geste qui écrit (`_muter`) :
# relire un carnet n'écrit rien, et ne date rien. Jamais écrite telle quelle.
_A_NOTER = "_migration_a_noter"


def _format(data):
    """Le format d'où vient ce carnet — 1 (le parcours en huit étapes), 2 (en
    six) —, ou None pour celui d'aujourd'hui. `version` le dit ; sans version
    (un carnet édité à la main), la plus haute étape écrite : au-delà de la
    sixième, le parcours en huit ; au-delà de la quatrième, celui en six."""
    version = data.get("version")
    if version is None:
        phases = data.get("phases") if isinstance(data.get("phases"), dict) else {}
        if any(str(n) in phases for n in range(TOTAL_V2 + 1, TOTAL_V1 + 1)):
            return 1
        if any(str(n) in phases for n in range(TOTAL + 1, TOTAL_V2 + 1)):
            return 2
        return None
    for v in (1, 2):
        if (type(version) is int and version == v) or version == str(v):
            return v
    return None


def _uniques(valeurs):
    vus = []
    for v in valeurs:
        if v not in vus:
            vus.append(v)
    return vus


def _faite_de(numeros, reprises, parcours):
    """L'étape faite que deviennent des étapes faites d'un ancien parcours
    (`parcours` : « huit », « six ») : commencée au plus tôt, close au plus
    tard, leurs preuves citées, leurs mesures réunies, forcée si l'une
    l'était."""
    debuts = [e.get("depuis") for e in reprises if _lire_iso(e.get("depuis"))]
    fins = [e.get("le") for e in reprises if _lire_iso(e.get("le"))]
    preuves = [(v, e.get("preuve").strip()) for v, e in zip(numeros, reprises)
               if isinstance(e.get("preuve"), str) and e.get("preuve").strip()]
    if len(numeros) == 1:
        preuve = preuves[0][1] if preuves else None
    else:
        noms = [str(v) for v in numeros]
        preuve = "Reprend les étapes %s du parcours en %s étapes%s" % (
            ", ".join(noms[:-1]) + " et " + noms[-1], parcours,
            " — " + " ; ".join("%d : %s" % vp for vp in preuves) if preuves else "")
    bilans = [e.get("mesure") for e in reprises if isinstance(e.get("mesure"), dict)]
    mesure = None
    if bilans:
        mesure = {k: _uniques([c for b in bilans
                               for c in (b.get(k) if isinstance(b.get(k), list) else [])
                               if isinstance(c, str)])
                  for k in ("ok", "echec", "non_mesure")}
    return {"etat": "faite", "depuis": min(debuts, key=_lire_iso) if debuts else None,
            "le": max(fins, key=_lire_iso) if fins else None, "preuve": preuve,
            "mesure": mesure, "forcee": any(bool(e.get("forcee")) for e in reprises)}


def _anciennes(data, total):
    """Les `total` étapes d'un ancien parcours, telles que le fichier les
    porte : un état connu chacune, « à venir » sinon."""
    brutes = data.get("phases") if isinstance(data.get("phases"), dict) else {}
    anciennes = {}
    for v in range(1, total + 1):
        e = brutes.get(str(v))
        e = dict(e) if isinstance(e, dict) else {}
        if e.get("etat") not in ETATS:
            e["etat"] = "a_venir"
        anciennes[str(v)] = e
    return anciennes


def _relire(data, anciennes, reprend, parcours):
    """Les étapes de `reprend` (leurs numéros, dans l'ordre), relues depuis
    les `anciennes` → (phases, courante). Une étape est faite quand toutes
    celles qu'elle reprend l'étaient (`_faite_de`). La première qui ne l'est
    pas passe en cours — depuis le début de ce qui y était en cours, sinon
    la fin de ce qui y était fait, sinon le dernier progrès ; les suivantes
    sont à venir, sauf celles dont tout était fait."""
    phases, courante = {}, None
    for n in sorted(reprend):
        reprises = [anciennes[str(v)] for v in reprend[n]]
        if all(e["etat"] == "faite" for e in reprises):
            phases[str(n)] = _faite_de(reprend[n], reprises, parcours)
        elif courante is None:
            courante = n
            en_cours = [e.get("depuis") for e in reprises
                        if e["etat"] == "en_cours" and _lire_iso(e.get("depuis"))]
            fins = [e.get("le") for e in reprises
                    if e["etat"] == "faite" and _lire_iso(e.get("le"))]
            if en_cours:
                depuis = min(en_cours, key=_lire_iso)
            elif fins:
                depuis = max(fins, key=_lire_iso)
            else:
                depuis = data.get("dernier_progres") or data.get("ouverte_le")
            phases[str(n)] = {"etat": "en_cours", "depuis": depuis}
        else:
            phases[str(n)] = {"etat": "a_venir"}
    return phases, courante


def _deplacer_attentes(data, table):
    """Chaque attente va à l'étape qui fait ce qu'elle attendait (`table` :
    l'ancienne étape → la nouvelle ; None hors de la table)."""
    for a in data["attentes"]:
        if a.get("phase") is not None:
            a["phase"] = table.get(_entier(a.get("phase")))


def _migrer_v1(data):
    """Le carnet du parcours en huit étapes, relu dans les six du format 2
    (`REPREND`, `ATTENTE_V1`) — l'étape intermédiaire : `_migrer_v2` le
    relit ensuite dans les quatre. L'état d'origine reste lisible
    (`phases_v1`)."""
    anciennes = _anciennes(data, TOTAL_V1)
    data["phases"], _ = _relire(data, anciennes, REPREND, _NOMBRES[1])
    _deplacer_attentes(data, ATTENTE_V1)
    data["phases_v1"] = anciennes


def _migrer_v2(data, origine=2):
    """Le carnet du parcours en six étapes, relu dans les quatre
    (`REPREND_V2`). `origine` : le format du FICHIER (1 quand il vient du
    parcours en huit, déjà relu dans les six par `_migrer_v1`).

    Une étape est faite quand toutes celles qu'elle reprend l'étaient
    (`_relire`). Le cadrage et la consolidation ne sont repris par aucune :
    faits ou non, ils ne retiennent rien — ce qu'ils portaient se fait après
    l'installation. Une attente va à l'étape qui fait ce qu'elle attendait
    (`ATTENTE_V2`). Le journal garde son ancienne numérotation : la note de
    migration le dit, au premier geste qui écrit (`_A_NOTER`). L'état des
    six étapes reste lisible (`phases_v2`). `etat` et la reprise disent la
    migration tant que l'étape courante est celle où elle a eu lieu
    (`migre_etape`)."""
    anciennes = _anciennes(data, TOTAL_V2)
    phases, courante = _relire(data, anciennes, REPREND_V2, _NOMBRES[2])
    _deplacer_attentes(data, ATTENTE_V2)
    faites = [p["n"] for p in PHASES if phases[str(p["n"])]["etat"] == "faite"]
    data["phases_v2"] = anciennes
    data["phases"] = phases
    data["version"] = VERSION
    data["migre_de"] = origine
    data["migre_etape"] = courante
    data[_A_NOTER] = (
        "Carnet passé du parcours en %s étapes au parcours en quatre : %s ; %s. Le journal qui "
        "précède garde l'ancienne numérotation." % (
            _NOMBRES[origine],
            "étapes faites : %s" % ", ".join(str(n) for n in faites) if faites
            else "aucune étape faite",
            "étape courante : %d — %s" % (courante, PHASES[courante - 1]["titre"])
            if courante else "toutes les étapes sont faites"))


def lire(root):
    """Le carnet de l'instance, ou None s'il n'y en a pas. Présent mais
    illisible : `CarnetIllisible` — un carnet abîmé (un conflit de fusion
    laisse ses chevrons dans le JSON) se répare, il ne s'écrase pas."""
    f = Path(root) / FICHIER
    if not f.exists():
        return None
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001 — JSON cassé, encodage, dossier à la place
        raise CarnetIllisible(
            "%s illisible (%s: %s) — à faire : le réparer (un conflit de fusion ? git diff %s) "
            "avant toute autre chose" % (FICHIER, type(e).__name__, e, FICHIER)) from None
    return _normaliser(data)


def _ecrire(root, carnet):
    """Écriture ATOMIQUE : un fichier temporaire dans le même dossier, puis
    `os.replace`. Un geste interrompu laisse l'ancien carnet entier, jamais
    un carnet à moitié écrit — c'est le fichier qu'une autre session relira."""
    f = Path(root) / FICHIER
    texte = json.dumps(carnet, ensure_ascii=False, indent=2) + "\n"
    fd, tmp = tempfile.mkstemp(prefix=".installation.", suffix=".tmp", dir=str(f.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as h:
            h.write(texte)
            h.flush()
            os.fsync(h.fileno())
        try:
            mode = stat.S_IMODE(os.stat(str(f)).st_mode)
        except OSError:
            mode = 0o644      # un fichier versionné, lisible comme les autres
        os.chmod(tmp, mode)
        os.replace(tmp, str(f))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _deja_installee(root):
    """Vrai pour une instance installée sans carnet : le marqueur porte
    une `core_version` et `.doctrine.json` n'a pas de clé `demo` — ou
    n'existe pas. Toute installation par invitation écrit cette clé (vraie
    à l'amorce, fausse dès que l'entrepôt sert, à l'étape 2) : son absence
    dit une installation qui n'est pas passée par l'invitation, et qui n'a
    donc pas de carnet. Un fichier illisible ne tranche rien : faux."""
    try:
        marqueur = json.loads((Path(root) / MARQUEUR).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — absent ou illisible : pas une instance installée
        return False
    if not isinstance(marqueur, dict) or not marqueur.get("core_version"):
        return False
    reglages = Path(root) / db_core.FICHIER
    if not reglages.exists():
        return True
    try:
        data = json.loads(reglages.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return False
    return isinstance(data, dict) and "demo" not in data


def _exiger(root):
    carnet = lire(root)
    if carnet is None:
        if _deja_installee(root):
            raise ValueError(DEJA_INSTALLEE)
        raise ValueError("aucun carnet d'installation dans %s — à faire : python3 -m "
                         "core.installation_core ouvrir" % root)
    return carnet


def _pas_clos(carnet):
    if carnet.get("close_le"):
        raise ValueError("le carnet est clos depuis le %s : l'installation est terminée, "
                         "plus rien ne s'y ouvre ni ne s'y clôt" % _date(carnet["close_le"]))


def _noter(carnet, now, texte, phase=None):
    carnet["journal"].append({"le": _iso(now), "phase": phase, "texte": texte})


def _courante(carnet):
    """La plus petite étape en cours, sinon la plus petite à venir ;
    `TOTAL + 1` quand toutes sont faites (deux étapes en cours à la fois :
    la courante est celle qui retient le plus tôt)."""
    ph = carnet["phases"]
    for etat in ("en_cours", "a_venir"):
        for p in PHASES:
            if ph[str(p["n"])]["etat"] == etat:
                return p["n"]
    return TOTAL + 1


def _ouvertes(carnet):
    return [a for a in carnet["attentes"] if not a.get("levee_le")]


def _entier(v):
    """Un numéro d'attente tel qu'on l'a écrit — ou relu d'un carnet édité à
    la main (« 3 » pour 3) ; 0 s'il ne se lit pas."""
    try:
        return int(v)
    except (TypeError, ValueError, OverflowError):
        return 0


def _muter(root, geste, now, envoyer, log, progres=True):
    """Le patron de chaque geste : relire (jamais un état gardé en mémoire —
    une autre session a pu écrire), appliquer, dater le progrès, écrire
    atomiquement, puis pousser les compteurs au mieux. `geste` rend False
    quand il n'y a rien à écrire."""
    now = _instant(now)
    carnet = _exiger(root)
    # Un carnet migré à la lecture : sa note entre au journal avec le
    # premier geste qui l'écrit — avant lui, à l'instant de ce geste.
    note = carnet.pop(_A_NOTER, None)
    avant = len(carnet["journal"])
    if geste(carnet, now) is False:
        return carnet
    if note:
        carnet["journal"].insert(avant, {"le": _iso(now), "phase": None, "texte": note})
    if progres:
        carnet["dernier_progres"] = _iso(now)
    _ecrire(root, carnet)
    if envoyer:
        _pousser(root, log)
    return carnet


# ── la télémétrie, au mieux ─────────────────────────────────────────────────

def _pousser(root, log=None):
    """`telemetry_core.envoyer`, dans un fil borné : un control plane muet,
    un DNS qui ne répond pas, une base méta lente ne retiennent jamais le
    geste plus de `ENVOI_DELAI_S`. La fabrique de connexion de l'instance
    est prise si elle se charge : sans elle, le paquet porterait des
    compteurs de calibration à zéro qui masqueraient ceux du worker jusqu'au
    cycle suivant. Rend « envoyée » ou « non envoyée » ; ne lève jamais."""
    log = log or _stderr
    tc = _voisin("telemetry_core")
    if tc is None:
        log("  télémétrie : moteur absent de ce core, rien envoyé")
        return "non envoyée"
    resultat = {}

    def envoi():
        try:
            with db_core.dans_la_racine(root):
                try:
                    cf = db_core.conn_factory(root)
                except Exception:  # noqa: BLE001 — fabrique introuvable : le paquet sans base
                    cf = None
                dialect = db_core.dialecte(cf) if cf is not None else "mysql"
                _, reponse, _ = tc.envoyer(root, cf, dialect=dialect, log=log,
                                           timeout_s=_HTTP_DELAI_S)
            resultat["reponse"] = reponse
        except Exception as e:  # noqa: BLE001
            resultat["erreur"] = "%s: %s" % (type(e).__name__, e)

    fil = threading.Thread(target=envoi, name="doctrine-telemetrie", daemon=True)
    fil.start()
    fil.join(ENVOI_DELAI_S)
    if fil.is_alive():
        log("  télémétrie : pas de réponse en %d s, rien n'est bloqué : les compteurs repartiront "
            "à la prochaine commande" % ENVOI_DELAI_S)
        return "non envoyée"
    if "erreur" in resultat:
        log("  télémétrie : non envoyée (%s)" % resultat["erreur"])
        return "non envoyée"
    return "envoyée" if resultat.get("reponse") else "non envoyée"


# ── la mesure ───────────────────────────────────────────────────────────────

def mesurer(n, root, url=None, cle_env=None):
    """Les contrôles mesurables de l'étape `n` (`verifier.controles_phase`),
    normalisés `[{"cle", "etat": ok|echec|non_mesure, "detail", "a_faire"}]`
    — ou None quand le vérificateur n'est pas dans ce core : rien n'a été
    mesuré, et l'appelant le dit plutôt que d'en conclure « ok »."""
    v = _voisin("verifier")
    fn = getattr(v, "controles_phase", None)
    if fn is None:
        return None
    try:
        kw = {}
        if url:
            kw["url"] = url
        if cle_env:
            # la variable du .env qui porte une clé d'API du cockpit : le
            # contrôle `meta` passe la porte des comptes (étapes 2 et 4)
            kw["cle_env"] = cle_env
        brut = fn(n, Path(root), **kw)
    except Exception as e:  # noqa: BLE001 — un contrôle qui plante ne mesure rien
        return [{"cle": "verifier", "etat": "non_mesure",
                 "detail": "les contrôles ont échoué (%s: %s)" % (type(e).__name__, e),
                 "a_faire": "python3 -m core.verifier --phase %d" % n}]
    out = []
    for c in brut or []:
        if not isinstance(c, dict):
            continue
        etat = c.get("etat") if c.get("etat") in ("ok", "echec", "non_mesure") else "non_mesure"
        out.append({"cle": str(c.get("cle") or "?"), "etat": etat,
                    "detail": str(c.get("detail") or ""), "a_faire": str(c.get("a_faire") or "")})
    return out


def _bilan(controles):
    """`{"ok": [...], "echec": [...], "non_mesure": [...]}` : les clés, pour
    le carnet — le détail se relit en relançant la mesure."""
    out = {"ok": [], "echec": [], "non_mesure": []}
    for c in controles or []:
        out[c["etat"]].append(c["cle"])
    return out


# ── les gestes ──────────────────────────────────────────────────────────────

def ouvrir(root, notes=(), now=None, envoyer=True, log=None, forcer=False):
    """Ouvre le carnet : l'étape 1 en cours, les autres à venir, les notes
    au journal (l'amorce y consigne le contrat accepté, la licence
    délivrée, la version et d'où elle vient, le dépôt créé). Déjà ouvert :
    rendu tel quel, les notes ajoutées — un carnet ne se rouvre pas à neuf.

    Sur une instance déjà installée (`_deja_installee`), refus sans
    `forcer` : un carnet ouvert là, versionné puis déployé, ferait du
    cockpit de production une installation en cours (l'accueil, la
    pastille, la télémétrie de l'étape 1, l'alerte de blocage au bout de
    cinq jours). `forcer` sert au carnet perdu en cours d'installation."""
    root = _racine(root)
    if not root.is_dir():
        raise ValueError("%s n'est pas un dossier — à faire : --root vers la racine de "
                         "l'instance" % root)
    now = _instant(now)
    textes = [_texte(n, "note", TEXTE_MAX) for n in notes or ()]
    if lire(root) is None and not forcer and _deja_installee(root):
        raise ValueError("instance déjà installée : un carnet ne s'ouvre ici qu'avec --forcer "
                         "(carnet perdu en cours d'installation) — sinon CLAUDE.md conduit le "
                         "travail courant")
    if lire(root) is None:
        carnet = _neuf(now)
        for t in textes or ["Carnet d'installation ouvert"]:
            _noter(carnet, now, t, 1)
        _ecrire(root, carnet)
        if envoyer:
            _pousser(root, log)
        return carnet

    def geste(carnet, now):
        if not textes:
            return False
        for t in textes:
            _noter(carnet, now, t, _courante(carnet) if _courante(carnet) <= TOTAL else None)
    return _muter(root, geste, now, envoyer, log)


def commencer(root, n, now=None, envoyer=True, log=None):
    """Met l'étape `n` en cours. Déjà en cours : rien à écrire. Déjà faite :
    refus — une étape close ne se rouvre pas en silence."""
    n = _phase(n)
    root = _racine(root)

    def geste(carnet, now):
        _pas_clos(carnet)
        e = carnet["phases"][str(n)]
        if e["etat"] == "faite":
            raise ValueError("l'étape %d (%s) est faite depuis le %s — elle ne se rouvre pas"
                             % (n, PHASES[n - 1]["titre"], _date(e.get("le"))))
        if e["etat"] == "en_cours":
            return False
        carnet["phases"][str(n)] = {"etat": "en_cours", "depuis": _iso(now)}
        _noter(carnet, now, "Étape %d commencée : %s" % (n, PHASES[n - 1]["titre"]), n)
    return _muter(root, geste, now, envoyer, log)


def terminer(root, n, preuve, forcer=False, now=None, envoyer=True, log=None, url=None,
             cle_env=None):
    """Clôt l'étape `n` sur sa preuve (un texte, ≤ 500 caractères). Les
    contrôles mesurables de l'étape jouent d'abord : un « echec » refuse
    (ValueError qui liste ce qui manque et quoi faire), sauf `forcer`, qui
    écrit le forçage dans la preuve — un forçage se relit, il ne se cache
    pas. Sans vérificateur, la mesure est « non mesurée » et le carnet le
    dit. L'étape suivante passe en cours si elle était à venir.

    `url` et `cle_env` vont aux contrôles des étapes 2 et 4. `cle_env`
    est un nom de variable, une chaîne de `secret.NOM_RX` ; toute autre
    valeur (une autre chaîne, un autre type) est refusée avant toute
    mesure, d'une ValueError : il revient tel quel dans la commande que le
    contrôle `meta` donne à copier quand la variable manque."""
    n = _phase(n)
    root = _racine(root)
    texte = _texte(preuve, "preuve", TEXTE_MAX)
    if cle_env:
        from .secret import NOM_RX
        if not isinstance(cle_env, str) or not NOM_RX.fullmatch(cle_env):
            raise ValueError("--cle-env attend un nom de variable (ex. DOCTRINE_CLE_API)")
    # Refuser AVANT de mesurer : la mesure lance des sous-processus, elle ne
    # se paie pas pour une étape déjà faite ou un carnet clos.
    avant = _exiger(root)
    _pas_clos(avant)
    if avant["phases"][str(n)]["etat"] == "faite":
        raise ValueError("l'étape %d (%s) est déjà faite depuis le %s"
                         % (n, PHASES[n - 1]["titre"], _date(avant["phases"][str(n)].get("le"))))
    controles = mesurer(n, root, url=url, cle_env=cle_env)
    bilan = _bilan(controles) if controles is not None else None
    echecs = [c for c in controles or [] if c["etat"] == "echec"]
    if echecs and not forcer:
        lignes = ["l'étape %d (%s) n'est pas terminée, des contrôles échouent :"
                  % (n, PHASES[n - 1]["titre"])]
        for c in echecs:
            lignes.append("  ✗ %s : %s%s" % (c["cle"], c["detail"] or "échec",
                                             " — à faire : " + c["a_faire"] if c["a_faire"]
                                             else ""))
        lignes.append("à faire : corriger ces points, puis relancer ; ou --forcer, qui l'écrit "
                      "dans la preuve")
        raise ValueError("\n".join(lignes))
    if echecs:
        texte = "%s [forcé malgré : %s]" % (texte, ", ".join(c["cle"] for c in echecs))
    if bilan is None:
        mesure = "non mesurée (core.verifier absent de ce core)"
    else:
        mesure = "%d ok, %d en échec, %d non mesuré(s)" % (
            len(bilan["ok"]), len(bilan["echec"]), len(bilan["non_mesure"]))

    def geste(carnet, now):
        _pas_clos(carnet)
        e = carnet["phases"][str(n)]
        if e["etat"] == "faite":
            raise ValueError("l'étape %d vient d'être close par une autre session, le %s"
                             % (n, _date(e.get("le"))))
        iso = _iso(now)
        carnet["phases"][str(n)] = {"etat": "faite", "depuis": e.get("depuis") or iso,
                                    "le": iso, "preuve": texte, "mesure": bilan,
                                    "forcee": bool(echecs)}
        _noter(carnet, now, "Étape %d faite : %s — mesure : %s" % (n, texte, mesure), n)
        suivante = carnet["phases"].get(str(n + 1))
        if suivante is not None and suivante["etat"] == "a_venir":
            carnet["phases"][str(n + 1)] = {"etat": "en_cours", "depuis": iso}
            _noter(carnet, now, "Étape %d commencée : %s" % (n + 1, PHASES[n]["titre"]), n + 1)
    return _muter(root, geste, now, envoyer, log)


def attendre(root, qui, quoi, phase=None, now=None, envoyer=True, log=None):
    """Consigne une attente : de qui (un rôle, ≤ 80), quoi (≤ 300), pour
    quelle étape (la courante par défaut). Une attente n'est pas un progrès :
    `dernier_progres` ne bouge pas — c'est ce qui fait voir une installation
    bloquée derrière une demande d'accès restée sans réponse. Un carnet clos
    en reçoit encore : une source découverte après l'installation attend
    son accès comme les autres."""
    root = _racine(root)
    qui = _texte(qui, "qui", QUI_MAX)
    quoi = _texte(quoi, "quoi", QUOI_MAX)
    phase = _phase(phase) if phase is not None else None

    def geste(carnet, now):
        p = phase
        if p is None and _courante(carnet) <= TOTAL and not carnet.get("close_le"):
            p = _courante(carnet)
        ident = max([_entier(a.get("id")) for a in carnet["attentes"]] + [0]) + 1
        carnet["attentes"].append({"id": ident, "qui": qui, "quoi": quoi, "phase": p,
                                   "depuis": _iso(now), "levee_le": None})
        _noter(carnet, now, "En attente (n° %d) : %s — %s" % (ident, qui, quoi), p)
    return _muter(root, geste, now, envoyer, log, progres=False)


def lever(root, attente_id, now=None, envoyer=True, log=None):
    """Lève l'attente `attente_id` : ce qu'on attendait est arrivé (c'est un
    progrès). Sur un carnet clos aussi : l'accès d'une source arrive souvent
    après l'installation."""
    root = _racine(root)
    try:
        ident = int(attente_id)
    except (TypeError, ValueError):
        raise ValueError("attente inconnue : %r — à faire : son numéro (python3 -m "
                         "core.installation_core etat)" % (attente_id,)) from None

    def geste(carnet, now):
        for a in carnet["attentes"]:
            if _entier(a.get("id")) == ident:
                if a.get("levee_le"):
                    raise ValueError("l'attente n° %d est déjà levée depuis le %s"
                                     % (ident, _date(a["levee_le"])))
                a["levee_le"] = _iso(now)
                _noter(carnet, now, "Attente n° %d levée : %s — %s"
                       % (ident, a.get("qui"), a.get("quoi")), a.get("phase"))
                return True
        raise ValueError("attente inconnue : n° %d — à faire : son numéro (python3 -m "
                         "core.installation_core etat)" % ident)
    return _muter(root, geste, now, envoyer, log)


def noter(root, texte, phase=None, now=None, envoyer=True, log=None):
    """Une ligne au journal (≤ 500), rattachée à l'étape courante par défaut.
    Un carnet clos accepte encore une note : ce qui arrive après
    l'installation se consigne aussi."""
    root = _racine(root)
    t = _texte(texte, "note", TEXTE_MAX)
    phase = _phase(phase) if phase is not None else None

    def geste(carnet, now):
        p = phase
        if p is None and _courante(carnet) <= TOTAL and not carnet.get("close_le"):
            p = _courante(carnet)
        _noter(carnet, now, t, p)
    return _muter(root, geste, now, envoyer, log)


def clore(root, now=None, envoyer=True, log=None):
    """Clôt le carnet : exige la dernière étape (le premier tableau) faite.
    Déjà clos : rendu tel quel. Les attentes encore ouvertes — des sources
    dont l'accès n'est pas arrivé — ne retiennent pas la clôture et ne
    s'effacent pas : elles restent au carnet, la reprise les rappelle
    (`_reprise_carnet`), `lever` les lève."""
    root = _racine(root)

    def geste(carnet, now):
        if carnet.get("close_le"):
            return False
        derniere = carnet["phases"][str(TOTAL)]
        if derniere["etat"] != "faite":
            raise ValueError("l'étape %d (%s) n'est pas faite — à faire : python3 -m "
                             "core.installation_core terminer %d --preuve \"…\""
                             % (TOTAL, PHASES[-1]["titre"], TOTAL))
        restantes = [str(p["n"]) for p in PHASES if carnet["phases"][str(p["n"])]["etat"]
                     != "faite"]
        carnet["close_le"] = _iso(now)
        ouvertes = len(_ouvertes(carnet))
        _noter(carnet, now, "Carnet clos : l'installation est terminée"
               + (" (étapes non faites : %s)" % ", ".join(restantes) if restantes else "")
               + (" ; %d attente(s) restent ouvertes" % ouvertes if ouvertes else ""),
               None)
    return _muter(root, geste, now, envoyer, log)


# ── les lectures ────────────────────────────────────────────────────────────

def _resume_vide():
    return {"ouverte": False, "close": False, "ouverte_le": None, "close_le": None,
            "phase_courante": None, "total": TOTAL, "titre": None, "depuis": None,
            "jours_sans_progres": None, "bloquee": False, "faites": 0, "attentes": [],
            "migre_de": None, "rattrapage": None,
            "phases": [dict(p, statut="a_venir", depuis=None, faite_le=None,
                            preuve_donnee=None, mesure=None, forcee=False, courante=False)
                       for p in PHASES]}


def _resumer(carnet, now):
    courante = _courante(carnet)
    phases = []
    for p in PHASES:
        e = carnet["phases"][str(p["n"])]
        # `etat` et `preuve` de PHASES disent l'état à OBTENIR et la preuve
        # ATTENDUE : l'avancement se range sous d'autres clés, sans les écraser.
        phases.append(dict(p, statut=e["etat"], depuis=e.get("depuis"), faite_le=e.get("le"),
                           preuve_donnee=e.get("preuve"), mesure=e.get("mesure"),
                           forcee=bool(e.get("forcee")), courante=p["n"] == courante))
    close = bool(carnet.get("close_le"))
    jours = _jours(carnet.get("dernier_progres"), now)
    en_cours = carnet["phases"].get(str(courante), {}) if courante <= TOTAL else {}
    return {
        "ouverte": True, "close": close,
        "ouverte_le": carnet.get("ouverte_le"), "close_le": carnet.get("close_le"),
        "phase_courante": courante, "total": TOTAL,
        "titre": PHASES[courante - 1]["titre"] if courante <= TOTAL else None,
        "depuis": en_cours.get("depuis") if en_cours.get("etat") == "en_cours" else None,
        "jours_sans_progres": jours,
        "bloquee": (not close) and jours >= SEUIL_BLOCAGE_J,
        "faites": sum(1 for e in carnet["phases"].values() if e["etat"] == "faite"),
        "attentes": [dict(a, jours=_jours(a.get("depuis"), now)) for a in _ouvertes(carnet)],
        # Le format d'où vient le carnet (1 : le parcours en huit étapes ; 2 :
        # en six), ou None.
        "migre_de": carnet.get("migre_de") if carnet.get("migre_de") in _NOMBRES else None,
        # L'étape où se dit la migration : celle qui était courante quand le
        # carnet a été relu dans les quatre, tant qu'elle l'est.
        "rattrapage": courante if (carnet.get("migre_de") in _NOMBRES and not close
                                   and carnet.get("migre_etape") == courante) else None,
        "phases": phases,
    }


def resume(root, now=None):
    """Où en est l'installation :

        {"ouverte", "close", "ouverte_le", "close_le", "phase_courante" (1 à
         TOTAL, TOTAL + 1 quand tout est fait), "total", "titre", "depuis",
         "jours_sans_progres", "bloquee", "faites", "migre_de" (1 pour un
         carnet du parcours en huit étapes, 2 pour celui en six, sinon
         None), "rattrapage" (l'étape qui était courante à la migration,
         tant qu'elle l'est, sinon None),
         "attentes": [{"id", "qui", "quoi", "phase", "depuis", "levee_le", "jours"}],
         "phases": [PHASES + {"statut": a_venir|en_cours|faite, "depuis",
                              "faite_le", "preuve_donnee", "mesure", "forcee",
                              "courante"}]}

    `mesure` : `{"ok", "echec", "non_mesure"}` (les clés des contrôles au
    moment de la clôture), ou None — étape pas faite, ou close sans
    vérificateur.

    Sans carnet : la même forme, `ouverte` faux. Carnet illisible :
    `CarnetIllisible`."""
    root = _racine(root)
    carnet = lire(root)
    if carnet is None:
        return _resume_vide()
    return _resumer(carnet, _instant(now))


def journal(root, limite=50):
    """Les `limite` dernières lignes du journal, plus récentes d'abord."""
    carnet = lire(_racine(root))
    if carnet is None:
        return []
    return list(reversed(carnet["journal"]))[:max(0, int(limite))]


def telemetrie(root, now=None):
    """Ce qui monte au control plane : `{"phase", "faites", "attentes",
    "jours_sans_progres", "close", "total"}` — des entiers et un booléen,
    jamais un texte (ni le titre d'une étape, ni une attente, ni une
    preuve). `total`, le nombre d'étapes du parcours : le control plane ne le
    suppose pas. None sans carnet ; un carnet illisible compte comme
    absent."""
    try:
        carnet = lire(Path(root))
    except CarnetIllisible:
        return None
    if carnet is None:
        return None
    r = _resumer(carnet, _instant(now))
    return {"phase": int(r["phase_courante"]), "faites": int(r["faites"]),
            "attentes": len(r["attentes"]), "jours_sans_progres": int(r["jours_sans_progres"]),
            "close": bool(r["close"]), "total": TOTAL}


def reprise(root=None, now=None):
    """Les lignes que le crochet SessionStart affiche à l'agent : la ligne
    de la licence quand elle est suspendue ou à renouveler (`_ligne_licence`),
    puis — s'il y a un carnet ouvert — cinq à dix lignes : l'étape courante,
    son état à obtenir, sa preuve, les attentes, les jours sans progrès, et
    la compétence qui conduit la suite. Un carnet clos se tait, sauf s'il
    garde des attentes ouvertes : elles se rappellent, avec le geste
    (`_lignes_reprise_close`). Rien du tout sinon. Ni réseau, ni base, ni
    sous-processus : des lectures de fichiers. Ne lève jamais."""
    try:
        root = _racine(root)
    except Exception as e:  # noqa: BLE001 — un crochet de session ne plante pas une session
        return ["Installation de Naolytics : le carnet n'a pas pu être résumé (%s: %s) — "
                "python3 -m core.installation_core etat le relira." % (type(e).__name__, e)]
    return _ligne_licence(root) + _reprise_carnet(root, now)


# La ligne de la licence, pour l'agent : le message du juge (« Licence
# expirée depuis le … », « Licence à renouveler : … »), puis ce qu'il en
# fait — le dire au client tel quel ; la reprise passe par une clé.
_LICENCE_SUSPENDUE = ("%s — à faire : dis-le au client tel quel, sans contournement ; pour "
                      "reprendre, il faut une nouvelle clé de licence, qu'un superadmin colle sur "
                      "l'écran de la licence du cockpit.")
_LICENCE_A_RENOUVELER = ("%s — à faire : dis-le au client ; python3 -m core.sync sync, sur main, "
                         "récupère la clé renouvelée ; si elle ne l'est pas, le client voit avec "
                         "Naolytics avant le dernier jour.")
# Quand la période attend un choix de l'entreprise, il se fait au cockpit, par
# un superadmin : l'agent l'y envoie, et ne s'en occupe pas.
_LICENCE_AU_COCKPIT = ("%s — à faire : dis-le au client tel quel, sans contournement ; un "
                       "superadmin ouvre le cockpit, et la page de la licence lui dit quoi faire.")
# À l'abonnement, une clé en fin de période se renouvelle à la synchro. Et le
# rappel de l'abonnement
# (`sync/licence.rappel_abonnement`) n'arrête rien : l'agent propose.
_CLE_A_RELIRE = ("%s — à faire : python3 -m core.sync sync ; la clé d'un abonnement se renouvelle "
                 "toute seule à la synchro. Si elle n'arrive pas, dis-le au client.")
_ABONNEMENT_A_RAPPELER = ("%s — à faire : %s. S'il vient de l'être, python3 -m core.sync sync "
                          "relit la clé.")


def _phrase(message):
    m = str(message or "licence suspendue")
    return m[:1].upper() + m[1:]


def _ligne_licence(root):
    """`[ligne]` quand la licence est suspendue ou en grâce, ou quand son
    abonnement est à rappeler (l'essai terminé sans abonnement, un
    prélèvement en échec : un rappel, rien ne s'arrête) ; `[]` sinon — et
    sur une racine qui n'est pas (encore) une instance (pas de marqueur :
    pas de core installé à juger). Le verdict est celui du juge
    (`licence_core.droit`), sur `.doctrine-licence` et l'environnement :
    sans base, sans réseau. Un juge absent ou cassé se tait — la reprise
    n'est pas une porte, le cockpit et le MCP le sont. Ne lève jamais."""
    try:
        if not (Path(root) / MARQUEUR).is_file():
            return []
        juge = _voisin("licence_core")
        if juge is None:
            return []
        d = juge.droit(root=root)
        if d.get("contribution") and not d.get("revoquee") and d.get("statut") != "ok":
            return [_LICENCE_AU_COCKPIT % _phrase(d.get("message"))]
        if d.get("bloque"):
            return [_LICENCE_SUSPENDUE % _phrase(d.get("message"))]
        if d.get("statut") == "expiring":
            return [(_CLE_A_RELIRE if d.get("abonnement") else _LICENCE_A_RENOUVELER)
                    % _phrase(d.get("message"))]
        rappel = juge.licence.rappel_abonnement(d.get("abonnement"))
        if rappel:
            return [_ABONNEMENT_A_RAPPELER % (_phrase(rappel["message"]), rappel["todo"])]
    except Exception:  # noqa: BLE001 — un crochet de session ne plante pas une session
        pass
    return []


def _reprise_carnet(root, now):
    try:
        try:
            carnet = lire(root)
        except CarnetIllisible as e:
            return ["Installation de Naolytics : %s" % e,
                    "Conduis l'installation avec la compétence installation-doctrine (%s)."
                    % COMPETENCE]
        if carnet is None:
            return []
        r = _resumer(carnet, _instant(now))
        if carnet.get("close_le"):
            return _lignes_reprise_close(r)
        return _lignes_reprise(r)
    except Exception as e:  # noqa: BLE001 — un crochet de session ne plante pas une session
        return ["Installation de Naolytics : le carnet n'a pas pu être résumé (%s: %s) — "
                "python3 -m core.installation_core etat le relira." % (type(e).__name__, e)]


RATTRAPAGE = ("Ce carnet vient du parcours en %s étapes : il en compte maintenant quatre, et ce "
              "qui était fait le reste. Avant la preuve de cette étape, lis sa page. Ce que "
              "l'ancien parcours a laissé (une démonstration, un cockpit sur le poste) s'arrête "
              "quand le cockpit en ligne marche. Une doctrine encore dans les fichiers passe en "
              "base avant l'ouverture des comptes des équipes (la compétence, « Reprendre »).")


def _rattrapage(r):
    """La ligne qui dit la migration, à l'étape où elle a eu lieu."""
    return RATTRAPAGE % _NOMBRES.get(r.get("migre_de"), "six")


# Ce que dit la reprise d'un carnet CLOS qui garde des attentes : rien de
# l'installation, seulement ce qui est encore attendu, et le geste.
QUAND_L_ACCES_ARRIVE = ("Quand ce qui est attendu arrive : pour une source, suis la page de "
                        "l'étape 3 de la compétence installation-doctrine (%s, « Après "
                        "l'installation »), puis python3 -m core.installation_core lever ID."
                        % COMPETENCE)
# Ce que dit la reprise quand la migration a laissé toutes les étapes faites :
# ce que l'ancien parcours faisait encore ne s'arrête pas avec le carnet.
APRES_MIGRATION = ("Ce carnet vient du parcours en %s étapes : ce qu'il faisait encore — "
                   "l'ouverture aux équipes, la consolidation, la recette — continue après la "
                   "clôture, sans carnet (la compétence, « Après l'installation ») ; dis-le au "
                   "client avant de clore. Une doctrine encore dans les fichiers passe en base "
                   "avant l'ouverture des comptes des équipes : .venv/bin/python -m core.verifier "
                   "le contrôle (doctrine_vivante). Les attentes du carnet restent ouvertes après "
                   "sa clôture.")


def _lignes_attentes(attentes, limite=3):
    lignes = []
    for a in attentes[:limite]:
        lignes.append("En attente (n° %s) : %s — %s, depuis %d j."
                      % (a.get("id"), a.get("qui"), a.get("quoi"), a["jours"]))
    if len(attentes) > limite:
        lignes.append("… et %d autre(s) attente(s) : python3 -m core.installation_core etat."
                      % (len(attentes) - limite))
    return lignes


def _lignes_reprise_close(r):
    """Un carnet clos se tait — sauf s'il garde des attentes ouvertes : des
    sources dont l'accès n'est pas arrivé pendant l'installation. Elles se
    rappellent à chaque session, jusqu'à ce qu'elles soient levées."""
    attentes = r["attentes"]
    if not attentes:
        return []
    return (["Installation de Naolytics close le %s ; %d attente(s) restent ouvertes au carnet "
             "(%s)." % (_date(r["close_le"]), len(attentes), FICHIER)]
            + _lignes_attentes(attentes) + [QUAND_L_ACCES_ARRIVE])


def _lignes_reprise(r):
    lignes = ["Installation de Naolytics en cours (carnet %s, ouvert le %s) : %d étape(s) "
              "sur %d faite(s)." % (FICHIER, _date(r["ouverte_le"]), r["faites"], TOTAL)]
    n = r["phase_courante"]
    if n > TOTAL:
        lignes.append("Toutes les étapes sont faites ; le carnet n'est pas clos — à faire : "
                      "python3 -m core.installation_core clore.")
        if r.get("migre_de") in _NOMBRES:
            lignes.append(APRES_MIGRATION % _NOMBRES[r["migre_de"]])
    else:
        p = r["phases"][n - 1]
        quand = ("en cours depuis le %s" % _date(p["depuis"]) if p["statut"] == "en_cours"
                 else "à commencer")
        lignes.append("Étape %d sur %d : %s, %s." % (n, TOTAL, p["titre"], quand))
        aussi = [q for q in r["phases"] if q["statut"] == "en_cours" and q["n"] != n]
        if aussi:
            lignes.append("Aussi en cours : %s."
                          % ", ".join("%d (%s)" % (q["n"], q["titre"]) for q in aussi))
        lignes.append("État à obtenir : %s" % p["etat"])
        lignes.append("Preuve attendue : %s" % p["preuve"])
        if r.get("rattrapage") == n:
            lignes.append(_rattrapage(r))
    lignes.extend(_lignes_attentes(r["attentes"], limite=2))
    j = r["jours_sans_progres"]
    if r["bloquee"]:
        lignes.append("Aucun progrès depuis %d jours : l'installation est bloquée (seuil : %d "
                      "jours)." % (j, SEUIL_BLOCAGE_J))
    else:
        lignes.append("Dernier progrès il y a %d jour(s)." % j)
    lignes.append("Conduis l'installation avec la compétence installation-doctrine (%s)."
                  % COMPETENCE)
    return lignes


# ── le poste et l'environnement ─────────────────────────────────────────────

def _lancer(cmd, delai, cwd=None):
    """(code, sortie) d'une commande — code None si elle ne se lance pas ou
    dépasse son délai. Jamais d'exception."""
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=delai)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        return None, "délai de %d s dépassé" % delai
    except Exception as e:  # noqa: BLE001 — introuvable, non exécutable
        return None, "%s: %s" % (type(e).__name__, e)


def _version_python(exe):
    """La version d'un interpréteur, DEMANDÉE à l'interpréteur lui-même : un
    nom (`python3.11`) peut mentir, un lien peut viser ailleurs."""
    code, sortie = _lancer([exe, "-c", "import sys; print('%d.%d.%d' % sys.version_info[:3])"],
                           20)
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", sortie or "") if code == 0 else None
    return tuple(int(x) for x in m.groups()) if m else None


def pythons():
    """Les interpréteurs Python trouvés — sur le PATH et dans les dossiers
    d'installation usuels —, chacun avec sa version, du préféré au moins
    bon : d'abord les versions éprouvées (≥ 3.10, ≤ 3.13), la plus haute en
    tête ; puis les plus récentes ; puis les trop anciennes."""
    vus, trouves = set(), []
    for nom in PYTHONS:
        chemins = [shutil.which(nom)] + [os.path.join(d, nom) for d in DOSSIERS_PYTHON]
        for c in chemins:
            if not c or not os.path.isfile(c) or not os.access(c, os.X_OK):
                continue
            reel = os.path.realpath(c)
            if reel in vus:
                continue
            vus.add(reel)
            v = _version_python(c)
            if v is not None:
                trouves.append({"chemin": c, "version": "%d.%d.%d" % v, "_v": v})

    def rang(t):
        v = t["_v"]
        return (v[:2] >= PYTHON_MIN, v[:2] <= PYTHON_EPROUVE, v)
    trouves.sort(key=rang, reverse=True)
    return [{"chemin": t["chemin"], "version": t["version"],
             "suffisant": t["_v"][:2] >= PYTHON_MIN} for t in trouves]


def _outil(nom):
    chemin = shutil.which(nom)
    if not chemin:
        return {"ok": False, "chemin": None, "version": None}
    code, sortie = _lancer([chemin, "--version"], 20)
    m = re.search(r"\d+\.\d+(?:\.\d+)?", sortie or "") if code == 0 else None
    return {"ok": code == 0, "chemin": chemin, "version": m.group(0) if m else None}


def poste(root=None):
    """Ce que le poste a pour la suite de l'installation : git, un Python ≥
    3.10 (le serveur et le MCP le demandent), `gh` (la forge, GitHub, à
    l'étape 2), l'accès au control plane (`GET /healthz`). Rend le constat et
    ce qui manque ; n'installe rien — installer se fait avec l'accord du
    client."""
    root = _racine(root)
    out = {"git": _outil("git"), "gh": _outil("gh"), "manque": [], "conseille": []}
    trouves = pythons()
    retenu = next((t for t in trouves if t["suffisant"]), None)
    out["python"] = {"ok": retenu is not None, "retenu": retenu, "trouves": trouves}
    if not out["git"]["ok"]:
        out["manque"].append("git — à faire : l'installer, avec l'accord du client")
    if retenu is None:
        out["manque"].append("Python 3.10 ou plus — à faire : installer Python 3.10 ou plus, "
                             "avec l'accord du client")
    if not out["gh"]["ok"]:
        out["conseille"].append("gh — il ouvre le dépôt dans la forge, GitHub (étape 2) ; à "
                                "installer avec l'accord du client")
    out["control_plane"] = _control_plane(root)
    if out["control_plane"]["ok"] is False:
        out["conseille"].append("control plane %s — %s"
                                % (out["control_plane"]["adresse"],
                                   out["control_plane"]["detail"]))
    return out


def _control_plane(root):
    tc = _voisin("telemetry_core")
    if tc is None:
        return {"ok": None, "adresse": None, "detail": "non vérifié (moteur absent)"}
    cfg = dict(tc.transport(root))
    adresse = cfg.get("control_plane")
    if not adresse:
        return {"ok": None, "adresse": None,
                "detail": "désactivé (control_plane: null dans .doctrine.json)"}
    cfg["timeout_s"] = 5
    bruit = []
    data, statut = tc.get_json("/healthz", cfg, log=bruit.append, label="control plane")
    if statut == 200 and isinstance(data, dict):
        return {"ok": True, "adresse": adresse, "detail": "joignable"}
    if statut is not None:
        return {"ok": False, "adresse": adresse,
                "detail": "répond HTTP %s — à faire : réessayer plus tard ; si ça dure, le "
                          "signaler à Naolytics" % statut}
    return {"ok": False, "adresse": adresse,
            "detail": "injoignable — à faire : vérifier l'accès réseau du poste (proxy, "
                      "pare-feu) vers cette adresse"}


def _python_de(venv):
    for rel in ("bin/python", "Scripts/python.exe"):
        c = venv / rel
        if c.is_file():
            return c
    return None


def environnement(root=None, log=None):
    """`.venv` avec le meilleur Python ≥ 3.10 trouvé, et `requirements.txt`
    installé dedans. Un `.venv` déjà là est gardé s'il est assez récent
    (l'installation se rejoue sans rien casser) ; trop ancien, il est
    signalé, jamais supprimé. Rend `{"python", "version", "cree",
    "requirements"}` ; refuse (ValueError) sans Python ≥ 3.10."""
    log = log or print
    root = _racine(root)
    venv = root / ".venv"
    py = _python_de(venv)
    cree = False
    if py is not None:
        v = _version_python(str(py))
        if v is None or v[:2] < PYTHON_MIN:
            raise ValueError(".venv existe avec un Python %s — à faire : le supprimer (rm -rf "
                             ".venv) puis relancer, pour le recréer avec Python 3.10 ou plus"
                             % ("%d.%d.%d" % v if v else "illisible"))
        source = None
    else:
        retenu = next((t for t in pythons() if t["suffisant"]), None)
        if retenu is None:
            raise ValueError("aucun Python 3.10 ou plus sur ce poste — à faire : installer "
                             "Python 3.10 ou plus, avec l'accord du client")
        source = retenu["chemin"]
        code, sortie = _lancer([source, "-m", "venv", str(venv)], 600, cwd=str(root))
        py = _python_de(venv)
        if code != 0 or py is None:
            raise ValueError("création de .venv avec %s en échec (%s) — à faire : lire le "
                             "message, corriger, relancer" % (source, _fin(sortie)))
        cree = True
        v = _version_python(str(py))
    log("Interpréteur retenu : %s (Python %s%s)"
        % (py, "%d.%d.%d" % v if v else "?", ", créé depuis %s" % source if source else
           ", .venv existant"))
    req = root / "requirements.txt"
    if req.is_file():
        code, sortie = _lancer([str(py), "-m", "pip", "install", "--disable-pip-version-check",
                                "-q", "-r", str(req)], 1800, cwd=str(root))
        if code != 0:
            raise ValueError("pip install -r requirements.txt en échec (%s) — à faire : lire "
                             "le message (accès à PyPI ? version épinglée introuvable ?), "
                             "corriger, relancer" % _fin(sortie))
        log("Dépendances installées depuis requirements.txt")
    else:
        log("Pas de requirements.txt à la racine : rien à installer")
    return {"python": str(py), "version": "%d.%d.%d" % v if v else None, "cree": cree,
            "requirements": req.is_file()}


def _fin(sortie, n=6):
    """Les dernières lignes d'une sortie : ce qui dit pourquoi, sans le
    reste."""
    lignes = [l for l in (sortie or "").strip().splitlines() if l.strip()]
    return " | ".join(lignes[-n:]) or "aucun message"


# ── CLI ─────────────────────────────────────────────────────────────────────

_ICONES = {"ok": "✓", "echec": "✗", "non_mesure": "·"}


def _lignes_mesure(n, controles):
    if controles is None:
        return ["Ce que dit la mesure (étape %d) : non mesurée — core.verifier absent de ce "
                "core." % n]
    if not controles:
        return ["Ce que dit la mesure (étape %d) : aucun contrôle mesurable." % n]
    out = ["Ce que dit la mesure (étape %d) :" % n]
    for c in controles:
        detail = c["detail"] or ("non mesuré" if c["etat"] == "non_mesure" else c["etat"])
        out.append("  %s %s — %s%s" % (_ICONES[c["etat"]], c["cle"], detail,
                                       " — à faire : " + c["a_faire"]
                                       if c["etat"] == "echec" and c["a_faire"] else ""))
    return out


def _lisible_etat(r, controles, avec_mesure):
    if r["close"]:
        out = ["Installation close le %s : %d étape(s) sur %d faite(s)."
               % (_date(r["close_le"]), r["faites"], TOTAL)]
        if r["attentes"]:
            out.append("Encore en attente (%d), après la clôture :" % len(r["attentes"]))
            for a in r["attentes"]:
                out.append("  n° %s · %s — %s, depuis %d j" % (
                    a.get("id"), a.get("qui"), a.get("quoi"), a["jours"]))
            out.append(QUAND_L_ACCES_ARRIVE)
        return out
    out = ["Installation de Naolytics — carnet ouvert le %s · %d étape(s) sur %d faite(s)"
           % (_date(r["ouverte_le"]), r["faites"], TOTAL)]
    n = r["phase_courante"]
    if n > TOTAL:
        out.append("Toutes les étapes sont faites — à faire : python3 -m "
                   "core.installation_core clore")
        if r.get("migre_de") in _NOMBRES:
            out.append("  " + APRES_MIGRATION % _NOMBRES[r["migre_de"]])
    else:
        p = r["phases"][n - 1]
        out.append("Étape courante : %d sur %d — %s, %s" % (
            n, TOTAL, p["titre"],
            "en cours depuis le %s" % _date(p["depuis"]) if p["statut"] == "en_cours"
            else "à commencer"))
        out.append("  Avec : %s" % p["avec"])
        out.append("  Allume : %s" % p["allume"])
        out.append("  État à obtenir : %s" % p["etat"])
        out.append("  Preuve attendue : %s" % p["preuve"])
        if r.get("rattrapage") == n:
            out.append("  " + _rattrapage(r))
        aussi = [q for q in r["phases"] if q["statut"] == "en_cours" and q["n"] != n]
        for q in aussi:
            out.append("Aussi en cours : %d — %s, depuis le %s" % (q["n"], q["titre"],
                                                                   _date(q["depuis"])))
    if r["attentes"]:
        out.append("En attente (%d) :" % len(r["attentes"]))
        for a in r["attentes"]:
            out.append("  n° %s · %s — %s%s, depuis %d j" % (
                a.get("id"), a.get("qui"), a.get("quoi"),
                " (étape %s)" % a["phase"] if a.get("phase") else "", a["jours"]))
    else:
        out.append("En attente : rien.")
    if r["bloquee"]:
        out.append("Aucun progrès depuis %d jours : l'installation est bloquée (seuil : %d "
                   "jours)." % (r["jours_sans_progres"], SEUIL_BLOCAGE_J))
    else:
        out.append("Dernier progrès il y a %d jour(s)." % r["jours_sans_progres"])
    if avec_mesure and n <= TOTAL:
        out.extend(_lignes_mesure(n, controles))
    out.append("Les étapes :")
    for p in r["phases"]:
        if p["statut"] == "faite":
            quoi = "faite le %s%s" % (_date(p["faite_le"]), " (forcée)" if p["forcee"] else "")
        elif p["statut"] == "en_cours":
            quoi = "en cours"
        else:
            quoi = "à venir"
        out.append("  %d %s — %s" % (p["n"], p["titre"], quoi))
    return out


def _lisible_geste(cmd, args, r):
    if cmd == "ouvrir":
        return "Carnet ouvert le %s ; étape courante : %d — %s." % (
            _date(r["ouverte_le"]), r["phase_courante"], r["titre"] or "toutes faites")
    if cmd == "commencer":
        return "Étape %d en cours : %s." % (args.n, PHASES[args.n - 1]["titre"])
    if cmd == "terminer":
        p = r["phases"][args.n - 1]
        suite = ("étape courante : %d — %s" % (r["phase_courante"], r["titre"])
                 if r["phase_courante"] <= TOTAL else "toutes les étapes sont faites")
        m = p["mesure"]
        mesure = ("Mesure : non mesurée (core.verifier absent de ce core)." if m is None else
                  "Mesure : %d ok, %d en échec, %d non mesuré(s)%s." % (
                      len(m["ok"]), len(m["echec"]), len(m["non_mesure"]),
                      " (%s)" % ", ".join(m["non_mesure"]) if m["non_mesure"] else ""))
        return "Étape %d faite le %s%s ; %s.\n%s" % (
            args.n, _date(p["faite_le"]), " (forcée)" if p["forcee"] else "", suite, mesure)
    if cmd == "attendre":
        a = r["attentes"][-1] if r["attentes"] else {}
        return "Attente n° %s consignée : %s — %s." % (a.get("id"), a.get("qui"), a.get("quoi"))
    if cmd == "lever":
        return "Attente n° %d levée." % args.id
    if cmd == "noter":
        return "Noté au carnet."
    if cmd == "clore":
        n = len(r["attentes"])
        return "Carnet clos le %s.%s" % (_date(r["close_le"]), (
            " %d attente(s) restent ouvertes : la reprise de chaque session les rappelle, "
            "lever ID les lève." % n) if n else "")
    return ""


def _lisible_poste(p):
    out = []
    g = p["git"]
    out.append("✓ git %s (%s)" % (g["version"] or "?", g["chemin"]) if g["ok"]
               else "✗ git absent — à faire : l'installer, avec l'accord du client")
    py = p["python"]
    if py["ok"]:
        autres = [t["version"] for t in py["trouves"] if t is not py["retenu"]]
        out.append("✓ Python %s (%s)%s" % (py["retenu"]["version"], py["retenu"]["chemin"],
                                           " ; aussi : %s" % ", ".join(autres) if autres else ""))
    else:
        vus = ", ".join(t["version"] for t in py["trouves"]) or "aucun"
        out.append("✗ Python 3.10 ou plus introuvable (trouvés : %s) — à faire : installer "
                   "Python 3.10 ou plus, avec l'accord du client" % vus)
    h = p["gh"]
    out.append("✓ gh %s (%s)" % (h["version"] or "?", h["chemin"]) if h["ok"]
               else "⚠ gh absent — il ouvre le dépôt dans la forge, GitHub (étape 2) ; à "
                    "installer avec l'accord du client")
    c = p["control_plane"]
    if c["ok"] is True:
        out.append("✓ control plane %s joignable" % c["adresse"])
    elif c["ok"] is False:
        out.append("⚠ control plane %s : %s" % (c["adresse"], c["detail"]))
    else:
        out.append("· control plane : %s" % c["detail"])
    if p["manque"]:
        out.append("Manque : %s." % " ; ".join(m.split(" — ")[0] for m in p["manque"]))
    return out


def main(argv=None):
    commun = cli_core.Analyseur(add_help=False)
    # SUPPRESS : `--root`/`--json` se donnent avant OU après la commande, sans
    # que la valeur par défaut du second n'efface celle du premier.
    commun.add_argument("--root", default=argparse.SUPPRESS)
    commun.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    envoi = cli_core.Analyseur(add_help=False)
    envoi.add_argument("--sans-envoi", action="store_true",
                       help="ne pas pousser les compteurs au control plane")
    p = cli_core.Analyseur(prog="core.installation_core", description=USAGE, epilog=EPILOG,
                           formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--root", default=None)
    p.add_argument("--json", action="store_true")
    sub = p.add_subparsers(dest="cmd")
    e = sub.add_parser("etat", parents=[commun], help="où en est l'installation, et la mesure")
    e.add_argument("--sans-mesure", action="store_true", help="sans lancer les contrôles")
    sub.add_parser("reprise", parents=[commun], help="le résumé du crochet SessionStart")
    o = sub.add_parser("ouvrir", parents=[commun, envoi], help="ouvrir le carnet")
    o.add_argument("--note", action="append", default=[], help="une ligne au journal")
    o.add_argument("--forcer", action="store_true",
                   help="ouvrir sur une instance déjà installée (carnet perdu en cours "
                        "d'installation)")
    c = sub.add_parser("commencer", parents=[commun, envoi], help="mettre une étape en cours")
    c.add_argument("n", type=int)
    t = sub.add_parser("terminer", parents=[commun, envoi], help="clore une étape sur sa preuve")
    t.add_argument("n", type=int)
    t.add_argument("--preuve", required=True)
    t.add_argument("--forcer", action="store_true",
                   help="clore malgré un contrôle en échec (écrit dans la preuve)")
    t.add_argument("--url", default=None, help="l'adresse servie (contrôles des étapes 2 et 4)")
    t.add_argument("--cle-env", default=None,
                   help="la variable du .env qui porte une clé d'API du cockpit (étapes 2 et 4)")
    a = sub.add_parser("attendre", parents=[commun, envoi], help="consigner une attente")
    a.add_argument("--qui", required=True, help="un rôle, jamais un nom de personne")
    a.add_argument("--quoi", required=True)
    a.add_argument("--phase", type=int, default=None)
    lv = sub.add_parser("lever", parents=[commun, envoi], help="lever une attente")
    lv.add_argument("id", type=int)
    n = sub.add_parser("noter", parents=[commun, envoi], help="une ligne au journal")
    n.add_argument("texte")
    n.add_argument("--phase", type=int, default=None)
    sub.add_parser("clore", parents=[commun, envoi],
                   help="clore le carnet (dernière étape faite)")
    sub.add_parser("poste", parents=[commun], help="ce que le poste a, et ce qui manque")
    sub.add_parser("environnement", parents=[commun],
                   help="créer .venv (Python ≥ 3.10) et y installer requirements.txt")
    args = p.parse_args(argv)
    if not args.cmd:
        p.print_help()
        return 0
    if args.cmd == "reprise":
        for ligne in reprise(args.root):
            print(ligne)
        return 0
    try:
        root = _racine(args.root)
        return _commande(args, root)
    except ValueError as ex:
        print("installation : %s" % ex, file=sys.stderr)
        return 1
    except Exception as ex:  # noqa: BLE001
        print("installation : erreur interne — %s: %s" % (type(ex).__name__, ex),
              file=sys.stderr)
        return 2


def _commande(args, root):
    cmd = args.cmd
    if cmd == "etat":
        carnet = lire(root)
        if carnet is None and _deja_installee(root):
            # Pas un refus : la réponse est « rien à conduire ici », et
            # l'agent ne doit pas y lire une invitation à ouvrir un carnet.
            print(json.dumps({"deja_installee": True, "detail": DEJA_INSTALLEE},
                             ensure_ascii=False, indent=2) if args.json else DEJA_INSTALLEE)
            return 0
        if carnet is None:
            raise ValueError("aucun carnet d'installation dans %s — à faire : python3 -m "
                             "core.installation_core ouvrir" % root)
        r = _resumer(carnet, _instant(None))
        n = r["phase_courante"]
        avec_mesure = not args.sans_mesure and not r["close"] and n <= TOTAL
        controles = mesurer(n, root) if avec_mesure else None
        if args.json:
            print(json.dumps(dict(r, mesure=controles, journal=journal(root, 20)),
                             ensure_ascii=False, indent=2))
        else:
            print("\n".join(_lisible_etat(r, controles, avec_mesure)))
        return 0
    if cmd == "poste":
        constat = poste(root)
        print(json.dumps(constat, ensure_ascii=False, indent=2) if args.json
              else "\n".join(_lisible_poste(constat)))
        return 1 if constat["manque"] else 0
    if cmd == "environnement":
        res = environnement(root, log=(lambda m: None) if args.json else print)
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    kw = {"envoyer": not args.sans_envoi}
    if cmd == "ouvrir":
        ouvrir(root, notes=args.note, forcer=args.forcer, **kw)
    elif cmd == "commencer":
        commencer(root, args.n, **kw)
    elif cmd == "terminer":
        terminer(root, args.n, args.preuve, forcer=args.forcer, url=args.url,
                 cle_env=args.cle_env, **kw)
    elif cmd == "attendre":
        attendre(root, args.qui, args.quoi, phase=args.phase, **kw)
    elif cmd == "lever":
        lever(root, args.id, **kw)
    elif cmd == "noter":
        noter(root, args.texte, phase=args.phase, **kw)
    elif cmd == "clore":
        clore(root, **kw)
    r = resume(root)
    print(json.dumps(r, ensure_ascii=False, indent=2) if args.json
          else _lisible_geste(cmd, args, r))
    return 0


if __name__ == "__main__":
    sys.exit(main())
