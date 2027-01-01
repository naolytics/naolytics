#!/usr/bin/env python3
"""L'installation de Naolytics, depuis ce dossier.

    python3 naolytics/installer.py --nom "<l'entreprise>" --email "<l'adresse>"
                                   --licence-acceptee <version> [--dossier DIR]

    python3 naolytics/installer.py <code ou lien d'invitation> --email "<l'adresse>"
                                   --licence-acceptee <version> [--dossier DIR]

La première forme installe une entreprise que personne n'a invitée :
install.md, à côté, dit quoi obtenir d'elle avant. La seconde sert une
invitation, ou reprend une installation interrompue, sans redonner
l'adresse. Avant de lancer ce script, tout peut se lire : ce qui s'installe
est dans ce dossier. Il demande au serveur de Naolytics quelle version est
publiée, puis la clé de licence. Une fois l'instance installée, il lui
envoie ses premiers compteurs : core/chassis/telemetry_core.py dit lesquels.

Les étapes, dans cet ordre, chacune dite (`✓ …`) :

1. les prérequis : Python 3.9 ou plus, git ;
2. l'accord du client sur le contrat de licence (`accord` : LICENCE.md, dans
   la version que `--licence-acceptee` nomme), et son invitation, ou le nom
   de l'entreprise et l'adresse de la personne responsable de la licence
   (`qui`). Si la page de son invitation montre des conditions particulières,
   il les accepte aussi (`--conditions-acceptees <version>`) ;
3. le dossier de l'instance : le dossier courant s'il peut la recevoir
   (`inventaire` en écrit la règle) — ce qu'il contient d'autre y reste,
   hors du dépôt —, sinon un sous-dossier `<instance>-bi`. Jamais le
   dossier personnel, ni un dossier qui contient déjà une instance ;
4. la version (`verifier_copie`) : ce dossier est, au fichier près, le
   commit que le serveur de Naolytics annonce. Un refus jusqu'ici ne
   consomme pas l'invitation, et ne demande rien au serveur ;
5. la licence : sans invitation, le code d'installation (`demander`) ; puis
   son échange, ou celui de l'invitation, contre la clé de licence
   (`echanger`), lié à cet ordinateur : l'échanger de nouveau y rend la même
   clé. La clé est vérifiée avant toute écriture : signée par Naolytics, au
   nom de l'instance ;
6. l'installation (`amorcage.installer`, core/chassis/sync/amorcage.py) :
   le dépôt de l'entreprise, ses fichiers, le core, les réglages, deux
   commits ;
7. ce dossier, retiré s'il est dans celui de l'instance et que rien ne
   s'y perd (`retirer_copie`). L'instance a son propre dépôt, et ses
   mises à jour passent par la synchro ;
8. le résumé, pour l'agent.

Bibliothèque standard seule. Sur le réseau : https seulement (http sur la
machine elle-même, pour les tests), aucune redirection suivie.

Sorties : 0 installé · 1 refus, avec ce qu'il faut faire · 2 erreur interne.
"""
import sys

if sys.version_info < (3, 9):
    sys.stdout.write("✗ Python %d.%d est trop ancien pour l'installation — à faire : installe "
                     "Python 3.10 ou plus (avec l'accord du client), puis relance la même "
                     "commande\n" % sys.version_info[:2])
    sys.exit(1)

import argparse  # noqa: E402 — après le contrôle de version, exprès
import getpass  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import shlex  # noqa: E402
import shutil  # noqa: E402
import socket  # noqa: E402
import subprocess  # noqa: E402
import traceback  # noqa: E402
import urllib.error  # noqa: E402
import urllib.request  # noqa: E402
from pathlib import Path  # noqa: E402
from urllib.parse import urlsplit  # noqa: E402

RACINE = Path(__file__).resolve().parent
CHASSIS = RACINE / "core" / "chassis"
if not ((CHASSIS / "sync").is_dir() and (RACINE / "manifest.json").is_file()):
    sys.stdout.write("✗ ce script ne marche pas seul : il lui faut le dépôt entier — à faire : "
                     "clone d'abord le dépôt, comme le dit la page que tu suis\n")
    sys.exit(1)
# Le moteur que l'instance recevra est aussi celui qui l'installe. Rien ne
# s'écrit dans ce dossier, pas même du bytecode, et celui qui s'y trouverait
# ne se lit pas : ce qui s'exécute est ce qui se lit. (Le préfixe désigne un
# fichier : aucun bytecode ne peut être dessous.)
sys.dont_write_bytecode = True
sys.pycache_prefix = str(RACINE / "installer.py")
sys.path.insert(0, str(CHASSIS))
from sync import amorcage, applier, bundle, config, licence  # noqa: E402
sys.path.remove(str(CHASSIS))

USER_AGENT = "naolytics-installation"
TIMEOUT_S = 30
ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
CONTRAT = RACINE / "LICENCE.md"
SKILL = ".claude/skills/installation-doctrine/SKILL.md"
SIGNALER = ("signale-le à qui t'a envoyé l'invitation, ou à Naolytics "
            "(https://naolytics.ai/contact)")
# Un dossier qui contient plus d'éléments que cela n'est pas un dossier
# dédié : l'instance s'installe dans un sous-dossier.
ETRANGERS_MAX = 200
# Ce que le Finder et Python laissent dans un dossier : l'installation ne le
# copie pas, il ne compte pas comme une modification de cette copie.
RESIDUS = {".DS_Store", "__pycache__"}
_DEPOT = re.compile(r"https://[A-Za-z0-9.-]+(?:/[A-Za-z0-9._-]+)+")
_COMMIT = re.compile(r"[0-9a-f]{40}")
# Un serveur d'essai sur cet ordinateur : l'adresse entière. « http://localhost:x.exemple:80 »
# se découpe en « localhost », et se contacte ailleurs.
_SERVEUR_D_ESSAI = re.compile(r"https?://(127\.0\.0\.1|localhost|\[::1\])(:[0-9]+)?")


class Refus(Exception):
    """Un refus qui se dit : ce qui empêche, et ce qu'il faut faire. Ce que
    devient l'invitation (`_reste`) est ajouté par `main`, qui sait où l'on
    en est ; `suffixe=False` quand ce serait faux."""

    def __init__(self, quoi, a_faire, suffixe=True):
        super().__init__(quoi)
        self.quoi = quoi
        self.a_faire = a_faire
        self.suffixe = suffixe


def _dire(texte=""):
    """Une ligne pour l'agent. Ce que le serveur répond s'y cite : aucun signe
    de contrôle ne passe jusqu'au terminal."""
    print("".join(c if c.isprintable() or c == "\n" else " " for c in texte), flush=True)


def _dans_la_copie(d):
    """Vrai si `d` est ce dossier, ou un dossier dedans."""
    return any(amorcage.meme_dossier(p, RACINE) for p in [Path(d)] + list(Path(d).parents))


def _liste_courte(noms, n=6):
    noms = list(noms)
    return ", ".join(noms[:n]) + (", …" if len(noms) > n else "")


def _relance(etat, plus=""):
    """Comment reprendre : la même commande ; ou, une fois le code
    d'installation obtenu, la commande avec ce code. Relancée avec --nom et
    --email, elle demanderait une seconde licence."""
    if etat["code"]:
        return "relance avec %s à la place de --nom et --email%s" % (etat["code"], plus)
    return "relance la même commande%s" % plus


def _reste(etat):
    """Ce qui reste valable après un refus, à la fin de sa phrase."""
    if etat["consommee"]:
        return (" ; la licence est délivrée à cet ordinateur : pour reprendre l'installation, %s"
                % _relance(etat))
    if etat["code"]:
        return " ; puis %s" % _relance(etat)
    return " ; l'invitation reste valable" if etat["invitee"] else ""


# ── 1. les prérequis ────────────────────────────────────────────────────────

def prerequis():
    """Python (contrôlé en tête de fichier) et git qui RÉPOND — sur un Mac
    sans outils de développement, `/usr/bin/git` existe et échoue."""
    git = shutil.which("git")
    if not git:
        raise Refus("git n'est pas installé sur cet ordinateur", "installe git, puis relance")
    try:
        p = subprocess.run([git, "--version"], capture_output=True, text=True, timeout=60)
    except Exception:  # noqa: BLE001
        p = None
    if p is None or p.returncode != 0:
        raise Refus("git ne répond pas sur cet ordinateur (sur macOS : les outils de ligne de "
                    "commande manquent, xcode-select --install)", "installe git, puis relance")
    v = sys.version_info
    _dire("✓ Python %d.%d.%d, %s" % (v[0], v[1], v[2], p.stdout.strip()))
    if v < (3, 10):
        _dire("⚠ Python %d.%d suffit pour l'installation ; le serveur et le MCP demanderont "
              "Python 3.10 ou plus — tu le proposeras à l'étape 1, avec l'accord du client"
              % (v[0], v[1]))


# ── 2. l'accord du client, et qui s'installe ────────────────────────────────

def accord(acceptee):
    """La version du contrat de licence (LICENCE.md, dans cette copie), une
    fois établi que c'est celle que le client a acceptée. L'agent transmet
    l'accord du client, il ne le donne pas : sans lui, rien ne s'installe."""
    try:
        lue = re.search(r"^Version (\d+\.\d+)\b", CONTRAT.read_text(encoding="utf-8"),
                        re.MULTILINE)
    except (OSError, ValueError):
        lue = None
    if lue is None:
        raise Refus("le contrat de licence (%s) ne se lit pas" % CONTRAT, "clone de nouveau le "
                    "dépôt sous un autre nom, puis relance")
    version, acceptee = lue.group(1), str(acceptee or "").strip()
    if acceptee != version:
        raise Refus("il manque l'accord du client sur le contrat de licence, version %s%s"
                    % (version, " (il a accepté la version %s)" % acceptee if acceptee else ""),
                    "montre-lui %s et demande-lui s'il l'accepte, sans l'accepter à sa place ; "
                    "avec son accord, relance en ajoutant --licence-acceptee %s"
                    % (CONTRAT, version))
    _dire("✓ contrat de licence accepté par le client : version %s" % version)
    return version


def qui(args):
    """Le code de l'invitation, ou None : une entreprise que personne n'a
    invitée donne son nom et une adresse."""
    if args.invitation:
        if args.nom:
            raise Refus("une invitation nomme déjà l'entreprise", "relance sans --nom")
        code = canoniser(args.invitation)
        _dire("✓ code d'invitation reconnu")
        return code
    if not (args.nom and args.email):
        raise Refus("il manque le nom de l'entreprise, ou l'adresse e-mail de la personne "
                    "responsable de la licence", 'relance avec --nom "…" et --email "…", ou avec '
                    "le lien d'invitation si le client en a reçu un")
    return None


def canoniser(texte):
    """Le code `xxxx-xxxx-xxxx`, lu dans un lien `…/i/<code>` ou tel quel :
    minuscules, tout caractère hors alphabet retiré, regroupé par 4 — la forme
    du serveur. `Refus` s'il n'en reste pas 12."""
    brut = str(texte or "").strip()
    m = re.search(r"/i/([^/?#\s]+)", brut)
    lettres = "".join(c for c in (m.group(1) if m else brut).lower() if c in ALPHABET)
    if len(lettres) != 12:
        raise Refus("code illisible", "recopie en entier le lien d'invitation, ou le code "
                    "d'installation (xxxx-xxxx-xxxx), puis relance")
    return "-".join(lettres[i:i + 4] for i in range(0, 12, 4))


# ── 3. le dossier de l'instance ─────────────────────────────────────────────

# Un `.git` déjà là (une archive reçue, un dossier copié) n'est gardé que
# NU : ce qu'écrivent `git init` et le clone d'un dépôt vide, rien d'autre.
# Une liste de refus oublierait toujours une clé — un
# `remote.origin.pushurl` qui envoie le push ailleurs que l'`origin` dite au
# client, un `receivepack` qui s'exécute au premier push, un
# `core.fsmonitor` que `git add -A` lance — ; une liste blanche n'a rien à
# oublier. Tout le reste refuse le dossier, en le nommant.
_GIT_CONFIG_PERMISE = re.compile(
    r"^(core\.(repositoryformatversion|filemode|bare|logallrefupdates|ignorecase"
    r"|precomposeunicode|symlinks)|extensions\.(objectformat|refstorage)"
    r"|remote\.origin\.(url|fetch)|branch\..+\.(remote|merge))$")

# Les fichiers d'un `.git` qui font lire à git une AUTRE configuration
# (`commondir` : celle d'un autre dossier ; `config.worktree`) ou un autre
# dépôt (`gitdir`) — jamais dans ce que crée `git init`.
_GIT_FICHIERS_REFUSES = ("commondir", "config.worktree", "gitdir")

# Une `origin` par un transport qui lance une commande (`ext::…`, `fd::…`)
# ou qui se lirait comme une option : jamais celle d'une forge.
_URL_TRANSPORT = re.compile(r"^(-|[A-Za-z0-9+.-]+::)")


def _git_config_refusee(git_dir):
    """Ce que `git_dir` porte de plus qu'un dépôt nu ([] : rien à redire) :
    les fichiers qui renvoient ailleurs, les clés de `config` hors de
    `_GIT_CONFIG_PERMISE`, une `origin` à plusieurs adresses (le push
    partirait vers chacune) ou par un transport qui s'exécute. Le fichier
    se lit seul (`--file` ne suit aucune inclusion), avant toute commande
    git dans le dossier."""
    git_dir = Path(git_dir)
    refus = [n for n in _GIT_FICHIERS_REFUSES
             if (git_dir / n).exists() or (git_dir / n).is_symlink()]
    f = git_dir / "config"
    if f.is_symlink():
        return refus + ["config (un lien)"]
    if not f.exists():
        return refus
    try:
        p = subprocess.run(["git", "config", "--file", str(f), "--list", "-z"],
                           capture_output=True, encoding="utf-8", errors="replace", timeout=30)
    except Exception:  # noqa: BLE001 — git qui ne répond pas : on ne suppose rien
        return refus + ["config illisible"]
    if p.returncode != 0:
        return refus + ["config illisible"]
    cles, urls = set(), []
    for entree in p.stdout.split("\0"):
        if not entree.strip():
            continue
        nom, _, valeur = entree.partition("\n")
        nom = nom.strip().lower()
        if not _GIT_CONFIG_PERMISE.match(nom):
            cles.add(nom)
        elif nom == "remote.origin.url":
            urls.append(valeur.strip())
    refus += sorted(cles)
    if len(urls) > 1:
        refus.append("remote.origin.url (%d adresses)" % len(urls))
    if any(_URL_TRANSPORT.match(u) for u in urls):
        refus.append("remote.origin.url (un transport qui s'exécute)")
    return refus


def _sans_identifiants(url):
    """`url` sans ce qui précède `@` dans son hôte (un jeton ne s'affiche
    pas)."""
    try:
        u = urlsplit(url)
        if u.scheme and "@" in u.netloc:
            url = u._replace(netloc="***@" + u.netloc.rsplit("@", 1)[1]).geturl()
    except ValueError:
        return "(illisible)"
    return url


def _origine_git(git_dir):
    """L'adresse où partira le push d'`origin`, sans identifiants, ou
    None. Celle que git calcule (`remote get-url --push` : la configuration
    du poste comprise) — jamais seulement `remote.origin.url` ; on ne
    l'interroge qu'une fois le `.git` jugé nu (`_git_config_refusee`)."""
    git_dir = Path(git_dir)
    url = ""
    try:
        p = subprocess.run(["git", "-C", str(git_dir.parent), "-c", "core.fsmonitor=",
                            "remote", "get-url", "--push", "origin"],
                           capture_output=True, encoding="utf-8", errors="replace", timeout=30)
        url = (p.stdout or "").strip() if p.returncode == 0 else ""
        if not url:
            p = subprocess.run(["git", "config", "--file", str(git_dir / "config"),
                                "--get", "remote.origin.url"], capture_output=True,
                               encoding="utf-8", errors="replace", timeout=30)
            url = (p.stdout or "").strip() if p.returncode == 0 else ""
    except Exception:  # noqa: BLE001
        return None
    return _sans_identifiants(url) if url else None


def _git_sans_commit(d):
    """Vrai si `d/.git` est un dépôt git dont `d` est la racine et qui ne
    porte encore aucun commit — un `git init`, ou le clone d'un dépôt créé
    vide sur la forge. Un dépôt qui a déjà une histoire est celui d'un autre
    projet : l'instance n'y mêle pas la sienne."""
    try:
        p = subprocess.run(["git", "-C", str(d), "rev-parse", "--show-toplevel"],
                           capture_output=True, encoding="utf-8", errors="replace", timeout=30)
        if p.returncode != 0 or Path(p.stdout.strip()).resolve() != Path(d).resolve():
            return False
        # Le dépôt commun est bien `d/.git` — pas celui d'un autre dossier
        # qu'un `commondir` désignerait (refusé plus haut : ceinture et
        # bretelles).
        p = subprocess.run(["git", "-C", str(d), "rev-parse", "--git-common-dir"],
                           capture_output=True, encoding="utf-8", errors="replace", timeout=30)
        commun = Path(p.stdout.strip())
        if p.returncode != 0 or (Path(d) / commun if not commun.is_absolute()
                                 else commun).resolve() != (Path(d) / ".git").resolve():
            return False
        p = subprocess.run(["git", "-C", str(d), "rev-parse", "--verify", "-q", "HEAD"],
                           capture_output=True, encoding="utf-8", errors="replace", timeout=30)
        return p.returncode != 0
    except Exception:  # noqa: BLE001 — git qui ne répond pas : on ne suppose rien
        return False


def _dossier_du_poste(d):
    """Vrai pour le dossier personnel et chacun de ses parents : un dépôt y
    verrait tout l'ordinateur."""
    try:
        maison = Path.home().resolve()
        d = Path(d).resolve()
    except Exception:  # noqa: BLE001 — pas de dossier personnel lisible
        return False
    return d == maison or d in maison.parents


# Les dossiers personnels courants, juste sous le dossier personnel : on y
# dépose des fichiers APRÈS l'installation (un relevé, une pièce), que
# l'exclusion locale — celle de ce que le dossier contenait ce jour-là — ne
# couvre pas, et qu'un `git add -A` de l'agent emporterait. L'instance
# s'installe dans un sous-dossier.
DOSSIERS_PERSONNELS = frozenset({
    "desktop", "bureau", "documents", "downloads", "téléchargements", "telechargements",
    "pictures", "images", "movies", "vidéos", "videos", "music", "musique", "public",
})


def _dossier_personnel(d):
    """Vrai pour un dossier personnel courant (Bureau, Documents,
    Téléchargements…) posé directement sous le dossier personnel."""
    try:
        maison = Path.home().resolve()
        d = Path(d).resolve()
    except Exception:  # noqa: BLE001 — pas de dossier personnel lisible
        return False
    return d.parent == maison and d.name.lower() in DOSSIERS_PERSONNELS


def inventaire(d):
    """Ce que le dossier `d` contient, jugé pour y installer une instance :
    `{"etat", "collisions", "etrangers", "motif"}`.

    La règle, dans cet ordre :

    - `absent` : il n'existe pas (il sera créé) ;
    - `installe` : il contient déjà une instance (`.doctrine-core.json`) —
      la synchro la tient ;
    - `occupe`, avec son `motif` : ce n'est pas un dossier, ou c'est le
      dossier personnel ou l'un de ses parents, ou un dossier personnel
      courant juste dessous (`DOSSIERS_PERSONNELS` : Bureau, Documents…),
      ou il contient plus de `ETRANGERS_MAX` éléments (ce n'est plus un
      dossier dédié), ou son `.git` n'est pas nu : une clé de `config` hors
      de ce qu'écrivent `git init` et le clone d'un dépôt vide
      (`_GIT_CONFIG_PERMISE`), un fichier qui renvoie à une autre
      configuration (`commondir`…), une `origin` à plusieurs adresses ;
    - `occupe`, avec ses `collisions` : un élément de premier niveau a le
      nom d'un fichier ou d'un dossier de l'instance
      (`amorcage.premiers_niveaux`, `.env`, `.doctrine-licence`, sans égard
      à la casse : un disque de Mac ne la distingue pas) ; ou `.git` n'est
      pas un dépôt sans commit dont ce dossier est la racine ; ou `.claude/`
      a déjà des réglages de dépôt (`settings.json`) ou la compétence
      d'installation ;
    - sinon `vide` s'il ne reste que ce qui n'est à personne — `.DS_Store`,
      `.claude/` de Claude Code, un dépôt sans commit (son `origin` dite au
      client), cette copie de Naolytics —, ou `accueillant` : il contient
      d'autres éléments (`etrangers`), qui restent en place, HORS du dépôt
      (exclus localement, jamais committés).

    `vide` et `accueillant` reçoivent l'instance ; `occupe` la refuse
    (`--dossier`) ou l'envoie dans un sous-dossier (le dossier courant)."""
    d = Path(d)
    out = {"etat": "vide", "collisions": [], "etrangers": [], "motif": None}
    if not d.exists():
        return dict(out, etat="absent")
    if not d.is_dir():
        return dict(out, etat="occupe", motif="ce n'est pas un dossier")
    if (d / applier.MARKER).exists():
        return dict(out, etat="installe")
    if _dossier_du_poste(d):
        return dict(out, etat="occupe", motif="c'est le dossier personnel (ou l'un de ses "
                                              "parents) : un dépôt y verrait tout l'ordinateur")
    if _dossier_personnel(d):
        return dict(out, etat="occupe", motif="c'est un dossier personnel de cet ordinateur (%s) : "
                                              "un fichier ajouté plus tard pourrait partir dans un "
                                              "commit" % d.name)
    reserves = {n.lower() for n in amorcage.premiers_niveaux(RACINE)}
    reserves |= {config.ENV_FICHIER, config.FICHIER_CLE}
    for p in sorted(d.iterdir(), key=lambda x: x.name):
        n, bas = p.name, p.name.lower()
        if bas == ".ds_store" and p.is_file():
            continue
        if bas == ".claude":
            if p.is_dir() and not p.is_symlink() and not (p / "settings.json").exists() \
                    and not (p / "skills" / "installation-doctrine").exists():
                continue
            out["collisions"].append(n + "/")
        elif bas == ".git":
            refusees = _git_config_refusee(p) if p.is_dir() and not p.is_symlink() else []
            if refusees:
                return dict(out, etat="occupe", motif=(
                    "son dépôt git contient plus que ce que créent `git init` ou le clone d'un "
                    "dépôt vide (%s) — un dépôt existant n'est gardé que s'il est vide, sans rien "
                    "qui s'exécute ni qui envoie le push ailleurs" % _liste_courte(refusees)))
            if not (p.is_dir() and not p.is_symlink() and _git_sans_commit(d)):
                out["collisions"].append(n)
            else:
                origine = _origine_git(p)
                if origine:
                    out["origine"] = origine
        elif bas in reserves:
            out["collisions"].append(n)
        elif not amorcage.meme_dossier(p, RACINE):
            out["etrangers"].append(n)
    if out["collisions"]:
        return dict(out, etat="occupe")
    if len(out["etrangers"]) > ETRANGERS_MAX:
        return dict(out, etat="occupe", motif="plus de %d éléments : ce n'est pas un dossier "
                                              "dédié" % ETRANGERS_MAX)
    return dict(out, etat="accueillant" if out["etrangers"] else "vide")


def _gardes(inv):
    """Ce que la ligne « dossier de l'instance » dit des éléments déjà là —
    et de l'`origin` d'un dépôt sans commit gardé : c'est là que l'agent
    poussera, le client la voit."""
    dit = ""
    if inv["etrangers"]:
        dit = (" — %d élément(s) déjà présent(s), laissé(s) en place hors du dépôt : %s"
               % (len(inv["etrangers"]), _liste_courte(inv["etrangers"])))
    if inv.get("origine"):
        dit += " — dépôt git gardé, origin : %s" % inv["origine"]
    return dit


def _refuser_dossier(d, inv, apres_echange=False):
    """`Refus` pour un dossier qui ne reçoit pas l'instance."""
    if inv["etat"] == "installe":
        # Après l'échange, « relance la même commande » serait faux :
        # l'instance est là, c'est la synchro qui la tient.
        raise Refus("une instance est déjà installée ici (%s)" % d,
                    "python3 -m core.sync sync (la mise à jour passe par la synchro)",
                    suffixe=not apres_echange)
    if inv["etat"] == "occupe":
        if inv["collisions"]:
            raise Refus("le dossier %s contient déjà des éléments que l'installation doit créer "
                        "(%s)" % (d, _liste_courte(inv["collisions"])),
                        "choisis un dossier neuf (--dossier DIR)")
        raise Refus("le dossier %s ne peut pas recevoir l'instance : %s" % (d, inv["motif"]),
                    "choisis un dossier dédié (--dossier DIR)")


# ── 4. la version ───────────────────────────────────────────────────────────

def _git(*args):
    """Une commande git dans ce dossier : (réussie, sortie). Les fichiers
    ignorés le sont par le dépôt seul, pas par un réglage du poste."""
    try:
        p = subprocess.run(["git", "-C", str(RACINE), "-c", "core.fsmonitor=",
                            "-c", "core.excludesFile="] + list(args),
                           capture_output=True, encoding="utf-8", errors="replace", timeout=60)
    except Exception as e:  # noqa: BLE001 — git qui ne répond pas
        return False, str(e)
    return p.returncode == 0, p.stdout if p.returncode == 0 else p.stderr


def _ecarts():
    """Ce que ce dossier a de différent du commit cloné : les fichiers
    modifiés, retirés ou ajoutés, ceux que git ignore compris."""
    ok, sortie = _git("status", "--porcelain", "--untracked-files=all", "--ignored")
    if not ok:
        return ["git status : %s" % sortie.strip()[:200]]
    chemins = [ligne[3:].strip('"') for ligne in sortie.splitlines()]
    return [c for c in chemins if not RESIDUS & set(c.strip("/").split("/"))]


def _a_faire_reseau(e, defaut):
    """Ce qu'il faut faire d'une panne réseau. Un cas se reconnaît et se
    règle sur le poste : le Python de python.org livré sans ses
    certificats (toute connexion https échoue, le serveur n'y est pour
    rien)."""
    if "CERTIFICATE_VERIFY_FAILED" in str(e):
        return ("ce Python n'a pas ses certificats : sur macOS, lance « Install "
                "Certificates.command » (dossier Applications, Python 3.x), puis relance")
    return defaut


def verifier_copie(control_plane):
    """`latest.json`, une fois établi que ce dossier est la version qu'il
    annonce : un clone git, sur le commit publié, sans un fichier de
    différent. Git vérifie le contenu d'un commit par son empreinte, et
    l'empreinte attendue vient du serveur de Naolytics, en https : un dépôt
    qui aurait changé ailleurs n'a pas le même commit.

    La signature de la version se vérifie ensuite avec les clés de cette
    copie : les mises à jour de l'instance se vérifieront avec elles, une
    copie qui ne reconnaît pas celle-ci les refuserait toutes."""
    try:
        latest = bundle.fetch_latest(control_plane, timeout=TIMEOUT_S)
    except bundle.NoRelease:
        raise Refus("aucune version publiée sur %s" % control_plane,
                    "relance plus tard ; si cela dure, " + SIGNALER) from None
    except (bundle.NetworkError, bundle.AccessDenied) as e:
        raise Refus("le serveur de Naolytics est injoignable (%s)" % e,
                    _a_faire_reseau(e, "vérifie la connexion à internet, puis relance")) from None
    version, depot, commit = (str(latest.get(k) or "") for k in ("version", "depot", "commit"))
    if not _DEPOT.fullmatch(depot) or not _COMMIT.fullmatch(commit):
        raise Refus("le serveur de Naolytics n'annonce pas le commit de la version %s" % version,
                    SIGNALER)
    ici = shlex.quote(str(RACINE))
    cloner = ("git clone --no-checkout %s %s && git -C %s checkout --quiet %s"
              % (depot, ici, ici, commit))
    ok, sortie = _git("rev-parse", "--show-toplevel", "HEAD")
    lignes = sortie.splitlines()
    if not ok:
        raise Refus("git ne lit pas ce dossier (%s)" % " ".join(sortie.split())[:200],
                    "s'il n'est pas un clone git, renomme-le, puis : %s" % cloner)
    if len(lignes) != 2 or not amorcage.meme_dossier(lignes[0], RACINE):
        raise Refus("ce dossier n'est pas un clone git : rien ne dit que ses fichiers sont ceux "
                    "de la version %s" % version, "renomme-le, puis : %s" % cloner)
    if lignes[1] != commit:
        raise Refus("cette copie de Naolytics n'est pas la version %s" % version,
                    "git -C %s fetch --quiet && git -C %s checkout --quiet %s, puis relance"
                    % (ici, ici, commit))
    ecarts = _ecarts()
    if ecarts:
        raise Refus("cette copie de Naolytics a changé depuis son clone : %s"
                    % _liste_courte(ecarts), "renomme-la, puis : %s" % cloner)
    if not bundle.verify_signature(latest):
        raise Refus("la signature de la version %s n'est pas reconnue (clé %r)"
                    % (version, latest.get("kid")), "n'installe rien ; " + SIGNALER)
    _dire("✓ version %s : ce dossier est le commit publié, sans un fichier de différent (%s)"
          % (version, commit[:12]))
    return latest


# ── 5. la licence ───────────────────────────────────────────────────────────

POSTE_FICHIER = (".doctrine", "poste")
_SECRET = re.compile(r"^[0-9a-f]{32,128}$")


def secret_du_poste():
    """Un secret aléatoire propre à ce compte sur cet ordinateur, créé au
    premier usage dans `~/.doctrine/poste` (0600). Il ne bouge pas avec le
    réseau, contrairement au nom de machine d'un Mac, qui change d'un Wi-Fi à
    l'autre : une reprise après un changement de réseau retrouve la même
    licence. Illisible ou impossible à écrire : le nom de la machine, en
    repli."""
    try:
        f = Path.home().joinpath(*POSTE_FICHIER)
        if f.is_file():
            v = f.read_text(encoding="utf-8").strip()
            if _SECRET.match(v):
                return v
        f.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        v = hashlib.sha256(os.urandom(32)).hexdigest()
        tmp = f.with_name(f.name + ".tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as h:
            h.write(v + "\n")
        os.replace(str(tmp), str(f))
        return v
    except Exception:  # noqa: BLE001 — un HOME en lecture seule n'empêche pas d'installer
        try:
            return "machine:" + socket.gethostname()
        except Exception:  # noqa: BLE001
            return ""


def cle_de_poste(code):
    """La clé de cet ordinateur pour cette invitation : sha256 du code, du
    secret du poste (`secret_du_poste`) et de l'utilisateur. Le serveur n'en
    garde que l'empreinte ; elle ne dit rien de qui l'envoie, elle permet
    seulement à une reprise sur le MÊME ordinateur de retrouver la même
    licence."""
    try:
        utilisateur = getpass.getuser()
    except Exception:  # noqa: BLE001 — ni variable ni entrée de compte
        utilisateur = ""
    # Le préfixe ne change pas : une installation commencée avec un script
    # d'avant la 0.68.0 se reprend avec celui-ci.
    brut = "doctrine-amorce\n%s\n%s\n%s" % (code, secret_du_poste(), utilisateur)
    return hashlib.sha256(brut.encode("utf-8")).hexdigest()


def _poster(url, corps):
    """(statut HTTP, réponse JSON) d'un `POST`. Un refus du serveur est rendu
    avec son corps, pas levé : l'appelant sait ce que chacun veut dire.
    `bundle.NetworkError` si le serveur ne répond pas."""
    def lire(flux):
        try:
            data = json.loads(flux.read(1 << 16).decode("utf-8"))
        except Exception:  # noqa: BLE001 — une réponse sans JSON : rien à en lire
            data = None
        return data if isinstance(data, dict) else {}
    req = urllib.request.Request(url, data=json.dumps(corps).encode("utf-8"), method="POST",
                                 headers={"User-Agent": USER_AGENT, "Accept": "application/json",
                                          "Content-Type": "application/json"})
    try:
        with bundle._OPENER.open(req, timeout=TIMEOUT_S) as resp:
            return resp.status, lire(resp)
    except urllib.error.HTTPError as e:
        return e.code, lire(e)
    except Exception as e:  # noqa: BLE001 — DNS, connexion, TLS, délai
        raise bundle.NetworkError("%s : %s" % (type(e).__name__, e)) from None


def demander(control_plane, nom, email, etat):
    """Le code d'installation d'une entreprise que personne n'a invitée. Il se
    dit aussitôt : une installation interrompue se reprend avec lui, sans
    seconde demande."""
    try:
        statut, rep = _poster("%s/v1/installations" % control_plane,
                              {"nom": nom, "email": email})
    except bundle.NetworkError as e:
        raise Refus("le serveur de Naolytics n'a pas répondu (%s)" % e, _relance(etat)) from None
    erreur = str(rep.get("error") or "").strip()[:300]
    if statut != 201:
        raise Refus(erreur or "le serveur de Naolytics a refusé la demande (HTTP %d)" % statut,
                    {422: "corrige-le avec le client, puis relance",
                     429: "relance demain"}.get(statut, "relance dans quelques minutes"))
    try:
        etat["code"] = canoniser(rep.get("jeton"))
    except Refus:
        raise Refus("la réponse du serveur ne porte pas de code d'installation",
                    SIGNALER) from None
    _dire("✓ code d'installation : %s — garde-le jusqu'à la fin : si l'installation s'arrête, elle "
          "se reprend avec lui à la place de --nom et --email" % etat["code"])
    return etat["code"]


def echanger(control_plane, code, contrat, email, etat, conditions=None):
    """L'invitation contre la clé de licence. Rend la réponse du serveur,
    vérifiée, plus `cle` : la clé lue (`licence.lire`). La clé finit dans un
    fichier versionné, et l'identifiant nomme un dossier : rien ne s'écrit
    avant ce contrôle. L'invitation est consommée dès la réponse 200 : un
    refus après elle dit que la reprise sur cet ordinateur reste possible.
    `contrat` : la version du contrat de licence que le client a acceptée ;
    `email` : l'adresse de la personne responsable de la licence, ou None si
    Naolytics l'a déjà ; `conditions` : la version des conditions particulières
    qu'il a acceptées, quand la page de son invitation en montre. Naolytics les
    enregistre, avec la date."""
    reprend = "%s : sur cet ordinateur, l'échange reprend"
    corps = {"poste": cle_de_poste(code), "cle": "jwt", "licence_acceptee": contrat}
    if email:
        corps["email"] = email
    if conditions:
        corps["conditions_acceptees"] = conditions
    try:
        statut, inv = _poster("%s/v1/invitation/%s" % (control_plane, code), corps)
    except bundle.NetworkError as e:
        raise Refus("le serveur de Naolytics n'a pas répondu à l'échange (%s)" % e,
                    reprend % _relance(etat), suffixe=False) from None
    erreur = str(inv.get("error") or "").strip()[:300]
    if statut == 404:
        raise Refus("invitation inconnue sur %s" % control_plane,
                    "vérifie que le lien a été copié en entier, ou demande une nouvelle "
                    "invitation à qui te l'a envoyée")
    if statut == 410:
        raise Refus(erreur or "invitation expirée ou déjà utilisée",
                    "si l'installation a commencé sur cet ordinateur, elle continue dans le dépôt "
                    "créé : python3 -m core.installation_core etat ; sinon, demande une nouvelle "
                    "invitation", suffixe=False)
    if statut == 403:
        raise Refus(erreur or "l'instance de cette invitation est révoquée",
                    "demande une nouvelle invitation à qui te l'a envoyée")
    if statut == 422 and inv.get("conditions"):
        version = str(inv["conditions"]).strip()[:10]
        raise Refus("il manque l'accord du client sur les conditions particulières de son "
                    "invitation, version %s%s"
                    % (version, " (il a accepté la version %s)" % conditions if conditions else ""),
                    "montre-lui celles que la page de l'invitation affiche en entier, et "
                    "demande-lui s'il les accepte, sans les accepter à sa place ; avec son "
                    "accord, relance en ajoutant --conditions-acceptees %s" % version)
    if statut == 422:
        raise Refus(erreur or "le serveur de Naolytics refuse l'adresse e-mail",
                    'demande au client l\'adresse e-mail de la personne responsable de la '
                    'licence, puis relance avec --email "<cette adresse>"')
    if statut != 200:
        raise Refus("le serveur de Naolytics a refusé l'échange (HTTP %d%s)"
                    % (statut, " : " + erreur if erreur else ""),
                    reprend % _relance(etat, ", dans quelques minutes"), suffixe=False)
    etat["consommee"] = True
    iid = str(inv.get("instance_id") or "")
    if not licence.INSTANCE_ID_RE.fullmatch(iid):
        raise Refus("la réponse du serveur ne nomme pas l'instance", SIGNALER)
    cle, raison = licence.valable(inv.get("token"), iid,
                                  formats=licence.FORMATS_PAR_SOURCE["fichier"])
    if cle is None:
        raise Refus("la clé de licence reçue est refusée : %s" % raison,
                    "mets cet ordinateur à l'heure" if raison == licence.RAISON_HORLOGE
                    else "n'installe rien ; " + SIGNALER)
    inv.update(cle=cle, name=str(inv.get("name") or "").strip()[:200] or iid, contrat=contrat)
    _dire("✓ licence délivrée : %s (%s), %s"
          % (inv["name"], iid, licence.periode_dite(cle["fin"], cle.get("abonnement"))))
    return inv


# ── 7. cette copie ──────────────────────────────────────────────────────────

def retirer_copie(cible, cwd):
    """Retire ce dossier, qui ne sert plus une fois l'instance installée, et
    rend ce que le résumé en dit.

    Un travail fait ici — un fichier de différent, un commit, même défait,
    une mise de côté — n'est nulle part ailleurs : il reste. Sinon le
    dossier se retire, s'il est directement dans celui de l'instance
    (ailleurs, il est à la personne qui l'a cloné) et si le terminal n'est
    pas dedans."""
    ok, a_soi = _git("rev-list", "--all", "--reflog", "--not", "--remotes",
                     "--max-count=1")
    if not ok:
        return "gardée : git n'a pas pu la relire"
    if a_soi.strip() or _ecarts():
        return "gardée : elle contient des changements qui ne sont pas de Naolytics"
    inutile = "ne sert plus : elle peut être supprimée"
    if not amorcage.meme_dossier(RACINE.parent, cible) or _dans_la_copie(cwd):
        return inutile
    try:
        # Git écrit ses objets en lecture seule : Windows refuse de les
        # effacer tels quels.
        for p in RACINE.rglob("*"):
            if not p.is_symlink():
                os.chmod(str(p), 0o700)
        shutil.rmtree(str(RACINE))
    except OSError:
        return inutile
    return "retirée, elle ne sert plus"


# ── 8. le résumé ────────────────────────────────────────────────────────────

def resumer(res, cible, depuis, invitation, copie, cwd):
    """Ce que l'agent doit savoir, et la suite. Rend le code de sortie : 1 si
    le commit B n'a pas été accepté."""
    cle = invitation["cle"]
    _dire()
    _dire("Naolytics %s est installé dans %s." % (res["version"], cible))
    _dire("  source   : %s" % depuis)
    _dire("  licence  : %s, %s ; clé dans %s, versionnée, liée à cette instance — elle ne se "
          "retire pas" % (res["instance_id"],
                          licence.periode_dite(cle["fin"], cle.get("abonnement")),
                          config.FICHIER_CLE))
    for c in res["commits"]:
        _dire("  commit %s : %s %s" % (c["etape"], c["sha"], c["sujet"]))
    _dire("  carnet   : %s" % ("ouvert (installation.json)" if res["carnet"]["ouvert"]
                               else "non ouvert — voir l'avertissement ci-dessus"))
    _dire("  copie    : %s %s" % (RACINE, copie))
    if res["avertissements"]:
        _dire("  à lire   : %d avertissement(s) ci-dessus (⚠)" % len(res["avertissements"]))
    if not any(c["etape"] == "B" for c in res["commits"]):
        _dire("✗ le commit B n'est pas fait : le harnais l'a refusé — à faire : lis sa sortie "
              "ci-dessus, corrige dans %s, puis git commit ; rien n'a été forcé" % cible)
        return 1
    if not amorcage.meme_dossier(cible, cwd):
        _dire("Le dépôt n'est pas dans le dossier courant : pour que la compétence et le crochet "
              "de session se chargent d'eux-mêmes, relance Claude Code dans %s." % cible)
    _dire("Étape suivante pour l'agent : lis %s et conduis l'installation à partir de "
          "l'étape 1." % (cible / SKILL))
    return 0


# ── l'enchaînement ──────────────────────────────────────────────────────────

def serveur(adresse):
    """L'adresse du serveur de Naolytics : la sienne, ou un serveur d'essai sur
    cet ordinateur. Un autre recevrait le nom, l'adresse e-mail et la clé de
    licence, et pourrait retenir les mises à jour."""
    adresse = str(adresse or "").strip().rstrip("/")
    if adresse != config.CONTROL_PLANE and not _SERVEUR_D_ESSAI.fullmatch(adresse):
        raise Refus("%r n'est pas le serveur de Naolytics" % adresse,
                    "relance sans --control-plane ; si quelqu'un t'a donné cette adresse, dis-le "
                    "au client avant de continuer")
    return adresse


def installer(args, etat):
    control_plane = serveur(args.control_plane)
    prerequis()                                                     # 1
    contrat = accord(args.licence_acceptee)                         # 2
    code = qui(args)
    cwd = Path(os.getcwd()).resolve()                               # 3
    # Lancé depuis l'intérieur de cette copie, l'installation se fait à côté.
    depart = RACINE.parent if _dans_la_copie(cwd) else cwd
    if args.dossier:
        cible = Path(args.dossier).expanduser()
        cible = (cible if cible.is_absolute() else cwd / cible).resolve()
        if _dans_la_copie(cible):
            raise Refus("le dossier %s est dans la copie de Naolytics, qui ne sert qu'à installer"
                        % cible, "choisis un autre dossier (--dossier DIR)")
        inv = inventaire(cible)
        _refuser_dossier(cible, inv)
    else:
        cible, inv = depart, inventaire(depart)
        if inv["etat"] == "installe":
            _refuser_dossier(depart, inv)
        if inv["etat"] == "occupe":
            cible = None
            _dire("✓ %s ne peut pas recevoir l'instance (%s) : le dépôt sera créé dans un "
                  "sous-dossier nommé d'après l'instance"
                  % (depart, "il contient déjà " + _liste_courte(inv["collisions"])
                     if inv["collisions"] else inv["motif"]))
    if cible is not None:
        _dire("✓ dossier de l'instance : %s%s" % (cible, _gardes(inv)))
    latest = verifier_copie(control_plane)                          # 4
    code = code or demander(control_plane, args.nom, args.email, etat)              # 5
    invitation = echanger(control_plane, code, contrat, args.email, etat,
                          str(args.conditions_acceptees or "").strip()[:10] or None)
    if cible is None:
        cible = depart / ("%s-bi" % invitation["instance_id"])
        inv = inventaire(cible)
        _refuser_dossier(cible, inv, apres_echange=True)
        _dire("✓ dossier de l'instance : %s%s" % (cible, _gardes(inv)))
    etat["cible"] = cible                                           # 6
    depuis = "%s, commit %s" % (latest["depot"], latest["commit"][:12])
    res = amorcage.installer(RACINE, cible, latest["version"], invitation, control_plane,
                             log=_dire, depuis=depuis)
    copie = retirer_copie(cible, cwd)                               # 7
    return resumer(res, cible, depuis, invitation, copie, cwd)      # 8


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="installer.py",
        description="Installe Naolytics : vérifie cette copie, obtient la clé de licence, crée le "
                    "dépôt de l'entreprise.")
    p.add_argument("invitation", nargs="?", default=None,
                   help="le code d'invitation, ou le lien …/i/<code>")
    p.add_argument("--nom", default=None,
                   help="sans invitation : le nom de l'entreprise, ou de la BU autonome")
    p.add_argument("--email", default=None,
                   help="l'adresse e-mail de la personne responsable de la licence")
    p.add_argument("--licence-acceptee", default=None, metavar="VERSION",
                   help="la version du contrat de licence (LICENCE.md) que le client a acceptée")
    p.add_argument("--conditions-acceptees", default=None, metavar="VERSION",
                   help="avec une invitation dont la page montre des conditions particulières : "
                        "leur version, que le client a acceptée")
    p.add_argument("--dossier", default=None,
                   help="le dossier du dépôt (créé s'il manque ; ce qu'il contient déjà reste hors "
                        "du dépôt, et aucun de ces éléments ne doit avoir le nom d'un fichier de "
                        "l'instance)")
    p.add_argument("--control-plane", default=config.CONTROL_PLANE,
                   help="un serveur d'essai, sur cet ordinateur (sinon %s)" % config.CONTROL_PLANE)
    args = p.parse_args(argv)
    # `code` : celui que cette commande a demandé elle-même (`demander`).
    etat = {"invitee": bool(args.invitation), "code": None, "consommee": False, "cible": None}

    def reprise():
        # Une fois l'installation commencée, le dossier contient un dépôt à
        # moitié fait : la même commande y trouverait une instance ou un
        # dossier occupé. Un dossier neuf, lui, marche toujours — et sur cet
        # ordinateur, l'échange rend la même licence.
        if etat["cible"] is not None:
            return "%s : sur cet ordinateur, la licence est reprise" % _relance(
                etat, ", avec --dossier <un dossier neuf>")
        if etat["consommee"]:
            return "%s : sur cet ordinateur, l'échange reprend" % _relance(etat)
        return _relance(etat) + (_reste(etat) if etat["invitee"] else "")

    try:
        return installer(args, etat)
    except Refus as e:
        _dire("✗ %s — à faire : %s%s" % (e.quoi, e.a_faire, _reste(etat) if e.suffixe else ""))
        return 1
    except KeyboardInterrupt:
        _dire("✗ interrompu — à faire : %s" % reprise())
        return 1
    except Exception as e:  # noqa: BLE001 — le message d'abord, la trace pour qui la lira
        _dire("✗ erreur interne de l'installation (%s : %s) — à faire : %s ; si l'erreur revient, "
              "%s, avec ces lignes, sans le code d'installation"
              % (type(e).__name__, e, reprise(), SIGNALER))
        sys.stderr.write("".join(traceback.format_exc(limit=8)))
        return 2


if __name__ == "__main__":
    for _flux in (sys.stdout, sys.stderr):
        try:
            _flux.reconfigure(errors="replace")   # un terminal non UTF-8 ne casse rien
        except Exception:  # noqa: BLE001
            pass
    sys.exit(main())
