"""L'amorçage — la première installation d'une instance.

Qui l'appelle : `installer.py`, à la racine du dépôt public de Naolytics,
une fois sa copie vérifiée et l'invitation échangée contre la clé de
licence. Une amorce d'avant la 0.68.0, déjà téléchargée, l'appelle aussi,
depuis une archive signée. `apply.py --squelette` en reprend une partie.

`installer` enchaîne dix étapes, dans cet ordre et pour ces raisons :

1. le dépôt git (`main`) — tout ce qui suit se relit et se committe. Ce
   que le dossier contenait déjà (des notes, des documents : `inventaire`
   d'`installer.py` l'a admis) est exclu localement (`.git/info/exclude`)
   et reste hors du dépôt, la copie de Naolytics comprise ;
2. `.gitignore` et `README.md` du squelette, puis le commit A « Le dépôt
   de <nom> » avec ces deux fichiers seulement : `.env` est ignoré AVANT
   que quoi que ce soit d'autre existe dans l'index, et un `git add -A`
   ultérieur ne peut plus l'emporter. La clé de licence (`poser_licence`)
   n'y entre pas : elle entre au commit B, que le harnais juge ;
3. le squelette (`poser_squelette`), posé UNE fois : il appartient
   ensuite à l'instance — la synchro ne le lit pas (ni managé ni
   template : une instance existante ne reçoit jamais de `.new` sur ses
   fichiers locaux) ;
4. le core (`applier.apply_tree`), exactement comme la synchro ; puis
   `.env`, le coffre du poste, naît avec les noms de `.env.example`, vides
   (`preparer_env`) ;
5. les réglages de la démonstration (`adapter_reglages`) :
   `.doctrine.json` en démonstration et `calibration.json` sans KPI — la
   démonstration n'a aucun chiffre réconcilié, un rejeu sur ses chiffres
   inventés ne prouverait rien ;
6. le marqueur : `instance_id` au premier niveau (l'instance de
   l'invitation : celle que les clés doivent nommer, et que le harnais lie
   à `.doctrine-licence`), la licence évaluée hors ligne sur les clés du
   poste, la dernière version connue, et `migrations_done = [version]` —
   une instance neuve n'a rien à migrer, le harnais ne doit pas lui lister
   dix versions d'histoire ;
7. le crochet pre-commit (`guard.hooks_path`) ;
8. le carnet d'installation (`python -m core.installation_core ouvrir`,
   dans un sous-processus : c'est le moteur de l'instance qui l'écrit, pas
   une copie de sa logique ici) — son échec se signale, il n'arrête rien ;
9. le commit B, AVEC le crochet (`_commit_b`) : le harnais juge ce
   premier commit, et c'est la preuve qu'il est branché ; un refus est
   rapporté avec sa sortie et rien n'est forcé — l'agent corrige, puis
   committe ;
10. le compte rendu, pour `installer.py` et pour l'agent.

Stdlib uniquement (Python ≥ 3.9), imports internes relatifs : ce module
s'importe sous le nom `sync` (le dépôt public, celui du core) comme sous
`core.sync` (l'instance, où il descend avec le moteur et ne sert plus).
"""
import html
import json
import os
import re
import stat
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import applier, config, guard, licence

# L'identité des commits de l'amorce quand le poste n'en a pas.
IDENTITE = ["-c", "user.name=Naolytics (amorce)", "-c", "user.email=" + guard.COURRIEL]
# Les fichiers texte où `{{ENTREPRISE}}` et `{{INSTANCE}}` se remplacent :
# ces extensions, et tout fichier sans extension (`Dockerfile`, `.gitignore`).
EXTENSIONS_TEXTE = {".py", ".md", ".html", ".js", ".css", ".json", ".yaml", ".yml",
                    ".txt", ".toml", ".example"}
NOMS_TEXTE = {".gitignore", ".dockerignore"}
# Ce qui ne se pose jamais depuis le squelette, même s'il traîne dans un
# clone : un résidu d'exécution, une base locale, un coffre.
_JAMAIS_DIRS = {"__pycache__", ".pytest_cache", ".git"}
_JAMAIS_SUFFIXES = (".pyc", ".pyo", ".sqlite", ".db")
_JAMAIS_NOMS = {".DS_Store"}
# Ce qui peut se trouver dans le dossier AVANT l'installation et ne doit
# jamais entrer dans l'historique : le script d'une amorce d'avant la 0.68.0,
# et les réglages locaux de Claude Code (propres à une personne). Ignorés
# dans `.git/info/exclude` — local au dépôt, jamais versionné.
EXCLUS_LOCAUX = ("/naolytics-amorce.py", "/doctrine-amorce.py", "/.claude/settings.local.json")
# Ce que l'installation écrit ensuite au premier niveau du dossier, sur le
# poste : le carnet, le venv du serveur (`.venv`, `venv` d'une instance plus
# ancienne). Avec le manifeste et le squelette, c'est ce que l'instance
# pose (`premiers_niveaux`).
POSES_SUR_LE_POSTE = ("installation.json", ".venv", "venv")
# Ce que l'amorce elle-même laisse, ou que Claude Code crée : ni à l'instance
# ni étranger (comparé sans égard à la casse). La clé de licence en est :
# relevée « étrangère », elle serait exclue localement et retirée du commit
# B — jamais versionnée, et sans un mot.
_A_L_AMORCE = {".git", ".gitignore", ".env", ".claude", ".ds_store", "naolytics-amorce.py",
               "doctrine-amorce.py", config.FICHIER_CLE}
_ID = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,62}$")
CARNET_TIMEOUT_S = 120
COMMIT_TIMEOUT_S = 600
# L'en-tête du `.env` : la première chose que le client lit quand l'étape 1
# lui ouvre le fichier dans son éditeur (`python3 -m core.secret ouvrir`).
ENTETE_ENV = (
    "# Vos mots de passe et vos clés. Ce fichier reste sur cet ordinateur : il\n"
    "# n'entre pas dans le dépôt, et l'agent ne le lit pas.\n"
    "# Une ligne par valeur, NOM=valeur. Collez chaque valeur juste après le\n"
    "# « = », entre apostrophes si elle contient un espace ou un #. Enregistrez,\n"
    "# fermez, puis dites-le à l'agent : il vérifie sans rien afficher\n"
    "# (python3 -m core.secret liste). Laissez vide ce qu'il ne vous a pas\n"
    "# demandé : l'installation le remplira.\n")


def _maintenant():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _git(cible, args, check=True, timeout=120, identite=(), crochets=None):
    """Une commande git de l'amorçage. Ni `core.fsmonitor` ni crochet ne
    s'y exécute, quoi que porte le `.git` (un dépôt gardé est jugé nu par
    l'amorce ; ceci en est la ceinture) — sauf `crochets`, le dossier de
    crochets que le commit B doit passer (le harnais du core)."""
    neutre = ["-c", "core.fsmonitor=",
              "-c", "core.hooksPath=%s" % (crochets or os.devnull)]
    p = subprocess.run(["git"] + neutre + list(identite) + list(args), cwd=str(cible),
                       capture_output=True, encoding="utf-8", errors="replace",
                       timeout=timeout)
    if check and p.returncode != 0:
        raise RuntimeError("git %s : %s" % (args[0], (p.stderr or p.stdout).strip()[:400]))
    return p


def _identite(cible):
    """L'identité du poste si elle existe (ce sont SES commits), sinon
    celle de l'amorce plutôt qu'un refus de git."""
    if _git(cible, ["config", "user.email"], check=False).stdout.strip():
        return []
    return list(IDENTITE)


# ── le squelette ────────────────────────────────────────────────────────────

def _est_texte(rel):
    nom = rel.rsplit("/", 1)[-1]
    suffixe = Path(nom).suffix.lower()
    return nom in NOMS_TEXTE or suffixe in EXTENSIONS_TEXTE or suffixe == ""


def _echapper(valeur, suffixe):
    """La valeur telle qu'elle doit s'écrire dans ce type de fichier : un
    nom d'entreprise porte parfois une esperluette ou une apostrophe, et
    un `index.html` ou un `settings.json` cassé par un nom propre serait un
    défaut de l'amorce, pas de l'entreprise."""
    if suffixe == ".html":
        return html.escape(valeur, quote=True)
    if suffixe in (".json", ".toml", ".yaml", ".yml"):
        return json.dumps(valeur, ensure_ascii=False)[1:-1]
    if suffixe in (".py", ".js"):
        return json.dumps(valeur, ensure_ascii=False)[1:-1].replace("'", "\\'")
    return valeur


def _remplacer(data, rel, remplacements):
    """Les octets du fichier, remplacements appliqués en UNE passe (un nom
    qui contiendrait `{{INSTANCE}}` ne se remplace pas deux fois). Un
    fichier qui n'est pas de l'UTF-8 est posé tel quel."""
    if not remplacements or not _est_texte(rel):
        return data
    try:
        texte = data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    suffixe = Path(rel.rsplit("/", 1)[-1]).suffix.lower()
    motif = re.compile("|".join(re.escape(k) for k in sorted(remplacements, key=len,
                                                              reverse=True)))
    return motif.sub(lambda m: _echapper(str(remplacements[m.group(0)]), suffixe),
                     texte).encode("utf-8")


def _jamais(rel):
    """Vrai pour ce qui ne se pose jamais : résidus, bases locales, tout
    `.env` (`.env.example`, lui, est un modèle — il se pose), et une clé de
    licence : celle d'une instance ne vaut que pour elle — oubliée dans le
    squelette d'un clone, elle n'entre jamais dans une autre."""
    parts = rel.split("/")
    nom = parts[-1]
    if _JAMAIS_DIRS & set(parts[:-1]) or nom in _JAMAIS_NOMS or nom == config.FICHIER_CLE:
        return True
    if nom.endswith(_JAMAIS_SUFFIXES):
        return True
    return nom == config.ENV_FICHIER or (nom.startswith(config.ENV_FICHIER + ".")
                                         and not nom.endswith(".example"))


def _source_squelette(src_root):
    """Le dossier du squelette dans l'arbre du core, ou None si le manifeste
    n'en déclare pas (un core antérieur). `ValueError` si le manifeste le
    déclare et qu'il manque : un manifeste en avance sur son arbre."""
    rel = applier.read_manifest(src_root).get("squelette")
    if not rel:
        return None
    base = Path(src_root) / applier.safe_rel(rel, "squelette")
    if not base.is_dir():
        raise ValueError("squelette absent de l'arbre du core : %s — à faire : repars d'un "
                         "arbre complet (le manifeste le nomme, il ne l'a pas)" % rel)
    return base


def _fichiers_squelette(base):
    """[(chemin relatif, source)] triés — les liens ne se suivent pas."""
    out = []
    for p in sorted(base.rglob("*")):
        if p.is_symlink() or not p.is_file():
            continue
        rel = p.relative_to(base).as_posix()
        if not _jamais(rel):
            out.append((rel, p))
    return out


def _poser(src, dst, rel, remplacements):
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(_remplacer(src.read_bytes(), rel, remplacements))
    if src.stat().st_mode & stat.S_IXUSR:
        os.chmod(str(dst), 0o755)


def poser_squelette(src_root, cible, remplacements, dry_run=False):
    """Pose le squelette d'instance (`manifest["squelette"]`) dans `cible` :
    les fichiers ABSENTS seulement — un fichier présent est à l'instance —,
    remplacements appliqués aux fichiers texte, jamais un `.env`. Rend
    [(verbe, chemin)] ; `dry_run` dit ce qui serait posé sans rien écrire.
    Sans clé `squelette` dans le manifeste : rien, `[]`."""
    base = _source_squelette(src_root)
    if base is None:
        return []
    cible = Path(cible)
    actions = []
    for rel, src in _fichiers_squelette(base):
        dst = cible / rel
        if dst.exists() or dst.is_symlink():
            actions.append(("conservé (déjà présent)", rel))
            continue
        actions.append(("poserait" if dry_run else "posé", rel))
        if not dry_run:
            _poser(src, dst, rel, remplacements)
    return actions


def _poser_gitignore(base, cible, remplacements):
    """Le `.gitignore` du squelette, en gardant les lignes déjà présentes
    (celle de l'amorce, `.env`, au minimum) ; `.env` y est quoi qu'il
    arrive — c'est la seule ligne dont dépend la confidentialité des
    secrets du poste. La clé de licence n'en dépend pas : versionnée, elle
    n'y est jamais ignorée (`_versionnes_par_le_core`)."""
    f = cible / ".gitignore"
    avant = f.read_text(encoding="utf-8").splitlines() if f.is_file() else []
    src = (base / ".gitignore") if base is not None else None
    lignes = []
    if src is not None and src.is_file():
        lignes = _remplacer(src.read_bytes(), ".gitignore",
                            remplacements).decode("utf-8", "replace").splitlines()
    connues = {l.strip() for l in lignes}
    lignes += [l for l in avant if l.strip() and l.strip() not in connues]
    if not {".env", "/.env"} & {l.strip() for l in lignes}:
        lignes.append(".env")
    texte = "\n".join(lignes).strip("\n") + "\n"
    if not f.is_file() or f.read_text(encoding="utf-8") != texte:
        f.write_text(texte, encoding="utf-8")


def premiers_niveaux(src_root):
    """Les noms de premier niveau que l'instance pose : ceux du manifeste
    (managés, templates, dossiers managés), ceux du squelette, et ce que
    l'installation écrit ensuite sur le poste (`POSES_SUR_LE_POSTE`)."""
    noms = set(POSES_SUR_LE_POSTE)
    m = applier.read_manifest(src_root)
    for cle in ("managed", "templates", "managed_dirs"):
        for e in m.get(cle) or []:
            dst = str((e or {}).get("dst") or "").strip("/") if isinstance(e, dict) else ""
            if dst:
                noms.add(dst.split("/")[0])
    try:
        base = _source_squelette(src_root)
    except ValueError:
        base = None
    if base is not None:
        noms.update(rel.split("/")[0] for rel, _ in _fichiers_squelette(base))
    return noms


def meme_dossier(a, b):
    """Vrai si `a` et `b` désignent le même dossier, quelle que soit la façon
    de l'écrire (un lien, la casse d'un disque de Mac). Jamais d'exception."""
    try:
        return os.path.samefile(str(a), str(b))
    except OSError:
        return False


def etrangers(cible, reserves):
    """Ce que le dossier porte et qui n'est ni à l'instance (`reserves`) ni
    à l'amorce : des notes, des documents, les réglages Claude Code d'une
    personne (`.claude/…` hors des réglages du dépôt et de la compétence).
    Des chemins relatifs, triés — laissés en place, hors du dépôt."""
    cible = Path(cible)
    reserves = {r.lower() for r in reserves} | {applier.MARKER.lower()}
    out = []
    for p in sorted(cible.iterdir(), key=lambda x: x.name):
        bas = p.name.lower()
        if bas not in reserves and bas not in _A_L_AMORCE:
            out.append(p.name)
    claude = cible / ".claude"
    if claude.is_dir() and not claude.is_symlink():
        for p in sorted(claude.iterdir(), key=lambda x: x.name):
            if p.name in ("settings.json", "settings.local.json"):
                continue
            if p.name == "skills" and p.is_dir() and not p.is_symlink():
                out += [".claude/skills/" + q.name for q in sorted(p.iterdir(),
                                                                  key=lambda x: x.name)
                        if q.name != "installation-doctrine"]
                continue
            out.append(".claude/" + p.name)
    return out


def _motif_exclusion(chemin):
    """La ligne de `.git/info/exclude` qui désigne `chemin` (relatif à la
    racine) et lui seul : ancrée par `/`, ses signes de motif échappés
    (`*`, `?`, `[`, `\\`) et ses blancs de fin protégés. None pour un nom
    qu'une ligne ne peut pas porter (un saut de ligne) : `_commit_b` le
    retire de l'index quoi qu'il arrive."""
    if "\n" in chemin or "\r" in chemin:
        return None
    motif = re.sub(r"([\\*?\[])", r"\\\1", chemin)
    fin = len(motif) - len(motif.rstrip(" "))
    if fin:
        motif = motif.rstrip(" ") + "\\ " * fin
    return "/" + motif


def _exclure_localement(cible, etrangers_=()):
    """Ajoute EXCLUS_LOCAUX — et ce que le dossier contenait déjà
    (`etrangers_`) — à `.git/info/exclude` (le fichier d'exclusion du dépôt
    local, jamais versionné) : `git status` reste propre et un `git add -A`
    ne les prend pas. Idempotent, meilleur effort."""
    try:
        chemin = _git(cible, ["rev-parse", "--git-path", "info/exclude"]).stdout.strip()
        f = Path(cible) / chemin
        f.parent.mkdir(parents=True, exist_ok=True)
        avant = f.read_text(encoding="utf-8") if f.is_file() else ""
        deja = set(avant.splitlines())
        ajout = ""
        manque = [e for e in EXCLUS_LOCAUX if e not in deja]
        if manque:
            ajout += "# posé par l'installation de Naolytics\n" + "\n".join(manque) + "\n"
        motifs = [m for m in (_motif_exclusion(e) for e in etrangers_)
                  if m and m not in deja]
        if motifs:
            ajout += ("# présents avant l'installation : laissés en place, hors du dépôt\n"
                      + "\n".join(motifs) + "\n")
        if ajout:
            sep = "" if not avant or avant.endswith("\n") else "\n"
            f.write_text(avant + sep + ajout, encoding="utf-8")
    except Exception:  # noqa: BLE001 — un dépôt exotique : le .gitignore reste
        pass


def preparer_env(cible):
    """Pose dans le `.env` de `cible` chaque nom que `.env.example` déclare
    et que `.env` n'a pas encore, VIDE (`config.ecrire_env` : atomique,
    0600) — jamais la valeur d'exemple, jamais une ligne existante touchée.
    Un `.env` absent naît avec l'en-tête qui dit au client comment le
    remplir (`ENTETE_ENV`). C'est ce que l'étape 1 lui ouvre. Rend les NOMS
    posés."""
    try:
        texte = (Path(cible) / ".env.example").read_text(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 — pas de liste : rien à préparer
        return []
    presents = set(config.lire_env(cible))
    noms = []
    for ligne in texte.lstrip("\ufeff").splitlines():
        if ligne.lstrip().startswith("#"):
            continue
        m = config._LIGNE_ENV.match(ligne)
        if m and config._NOM_ENV.match(m.group(2)) and m.group(2) not in presents:
            presents.add(m.group(2))
            noms.append(m.group(2))
    f = Path(cible) / config.ENV_FICHIER
    if noms and not (f.exists() or f.is_symlink()):
        config._remplacer_env(f, ENTETE_ENV.splitlines())
    for nom in noms:
        config.ecrire_env(cible, nom, "")
    return noms


# ── les réglages de la démonstration ────────────────────────────────────────

def _lire_json(f):
    data = json.loads(f.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("%s : un objet JSON est attendu" % f.name)
    return data


def _ecrire_json(f, data):
    f.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def adapter_reglages(cible, invitation, control_plane):
    """`.doctrine.json` en démonstration — `demo`, la base `main` de la
    SQLite, un control plane de développement s'il en vient un —, la clé `_`
    et le reste du template gardés ; `calibration.json` sans KPI. Rend la
    liste des fichiers écrits."""
    cible = Path(cible)
    ecrits = []
    f = cible / config.FICHIER
    data = _lire_json(f) if f.is_file() else {}
    data["demo"] = True
    data["meta_db"] = "main"          # la base de la SQLite de démonstration
    cp = str(control_plane or "").strip().rstrip("/")
    if cp and cp != config.CONTROL_PLANE.rstrip("/"):
        data["control_plane"] = cp    # un control plane de développement
    _ecrire_json(f, data)
    ecrits.append(config.FICHIER)
    c = cible / "calibration.json"
    if c.is_file():
        cal = _lire_json(c)
        cal["kpis"] = []
        _ecrire_json(c, cal)
        ecrits.append("calibration.json")
    return ecrits


# ── le carnet et les commits ────────────────────────────────────────────────

def _ouvrir_carnet(cible, notes, timeout=CARNET_TIMEOUT_S):
    """Le carnet ouvert par le moteur de l'instance, `notes` à son journal.
    {"ouvert", "sortie", "absent"} ; jamais d'exception — son absence (un
    core sans `installation_core`) n'empêche pas d'installer."""
    argv = [sys.executable or "python3", "-m", "core.installation_core", "ouvrir",
            "--root", str(cible)]
    for n in notes:
        argv += ["--note", n]
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    try:
        p = subprocess.run(argv, cwd=str(cible), capture_output=True, text=True,
                           errors="replace", timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return {"ouvert": False, "absent": False,
                "sortie": "délai dépassé (%s s)" % timeout}
    except Exception as e:  # noqa: BLE001 — interpréteur introuvable
        return {"ouvert": False, "absent": False, "sortie": "%s: %s" % (type(e).__name__, e)}
    sortie = ((p.stdout or "") + (p.stderr or "")).strip()[-2000:]
    absent = p.returncode != 0 and "No module named" in sortie and "installation_core" in sortie
    return {"ouvert": p.returncode == 0, "absent": absent, "sortie": sortie}


def le_depot_de(nom):
    """« Le dépôt de Globex », « Le dépôt d'Équipée » : l'élision devant une
    voyelle (le h reste de côté — muet ou aspiré, on ne peut pas le savoir)."""
    nom = str(nom or "").strip()
    voyelles = "aeiouyàâäéèêëîïôöùûüœæAEIOUYÀÂÄÉÈÊËÎÏÔÖÙÛÜŒÆ"
    return "Le dépôt d'%s" % nom if nom[:1] and nom[0] in voyelles else "Le dépôt de %s" % nom


def _commit_a(cible, nom, identite):
    """Le commit A : `.gitignore` et `README.md`, rien d'autre. Sans
    crochet — celui du core n'est pas encore là, et ceux du poste ne jugent
    pas deux fichiers que l'amorce vient d'écrire."""
    chemins = [p for p in (".gitignore", "README.md") if (cible / p).is_file()]
    _git(cible, ["add", "--"] + chemins)
    if not _git(cible, ["diff", "--cached", "--name-only", "--"] + chemins).stdout.strip():
        return None
    # « Sans crochet » vraiment : `--no-verify` saute pre-commit et
    # commit-msg, pas prepare-commit-msg ni post-commit — ceux d'un `.git`
    # gardé (une archive reçue) s'exécuteraient. `_git` ne donne aucun
    # dossier de crochets.
    _git(cible, ["commit", "--quiet", "--no-verify", "-m", le_depot_de(nom),
                 "--"] + chemins, identite=identite)
    return _git(cible, ["rev-parse", "--short", "HEAD"]).stdout.strip()


def _versionnes_par_le_core(cible):
    """Les chemins que le core exige versionnés : les managés inscrits au
    marqueur, le marqueur lui-même, `.claude/settings.json` (le crochet de
    session et les permissions du dépôt) et la clé de licence
    (`.doctrine-licence` : le cockpit déployé la lit dans l'image, et tout
    clone du dépôt la porte)."""
    marqueur = applier.read_marker(cible)
    chemins = [str(m) for m in (marqueur.get("managed") or []) if isinstance(m, str)]
    chemins += [applier.MARKER, ".claude/settings.json", config.FICHIER_CLE]
    out = []
    for c in chemins:
        try:
            out.append(applier.safe_rel(c))
        except ValueError:
            continue
    return sorted(set(out))


def _commit_b(cible, sujet, corps, identite, etrangers_=()):
    """Le commit B, crochet compris. (sha, None) s'il passe, (None, sortie)
    si le crochet (ou git) le refuse — l'index reste tel quel. Ce que le
    dossier contenait déjà (`etrangers_`) n'y entre jamais : exclu
    localement, et retiré de l'index si une règle du poste l'y remettait."""
    _git(cible, ["add", "-A"])
    # Ce que le core versionne, même si une règle du poste l'ignore (un
    # `.gitignore` global qui exclut `.claude/`, par exemple) : les managés
    # du marqueur — la compétence d'installation en est — et les réglages
    # Claude Code du dépôt. `-f` sur ces chemins-là seulement : le reste
    # garde les règles du dépôt.
    forces = [p for p in _versionnes_par_le_core(cible) if (cible / p).is_file()]
    if forces:
        _git(cible, ["add", "-f", "--"] + forces)
    if etrangers_:
        _git(cible, ["rm", "-r", "--cached", "--quiet", "--ignore-unmatch", "--"]
             + [":(literal)%s" % e for e in etrangers_])
    indexe = _git(cible, ["diff", "--cached", "--name-only", "-z"]).stdout.split("\0")
    if config.ENV_FICHIER in indexe:
        # Impossible avec le .gitignore posé à l'étape 2 ; si un poste le
        # contredit (une règle `!.env` ailleurs), le coffre ne part pas.
        _git(cible, ["rm", "--cached", "--quiet", "--", config.ENV_FICHIER])
    # Les crochets du core, nommés : jamais ceux d'un `.git` gardé, même si
    # le branchement de l'étape 7 n'a pas pris.
    p = _git(cible, ["commit", "--quiet", "-m", sujet + "\n\n" + corps], check=False,
             timeout=COMMIT_TIMEOUT_S, identite=identite, crochets=guard.HOOKS_DIR)
    if p.returncode != 0:
        return None, ((p.stdout or "") + (p.stderr or "")).strip()[-4000:]
    return _git(cible, ["rev-parse", "--short", "HEAD"]).stdout.strip(), None


# ── la licence ──────────────────────────────────────────────────────────────

def poser_licence(cible, iid, jeton):
    """Pose la licence que porte l'invitation là où elle vit. Rend `(etat,
    detail)`, `etat` parmi :

    - `fichier` : la clé JWT, VALABLE pour l'instance `iid` (signée par
      Naolytics, de l'instance, émise avant l'horloge du poste —
      `licence.valable`), écrite dans `.doctrine-licence` (une ligne,
      atomique, 0644) ;
    - `deja` : le fichier porte déjà une clé valable qui va au moins aussi
      loin (une amorce d'avant la 0.68.0 l'y pose elle-même) : il reste tel
      quel ;
    - `env` : l'ancien jeton `dc1.`, dans `.env` comme avant — un `.env`
      qui porte déjà `DOCTRINE_LICENCE_TOKEN` est laissé tel quel ; jamais
      dans le fichier versionné ;
    - `refusee` : une clé qui n'est pas valable n'est écrite nulle part
      (`detail` : la raison) — le marqueur dira « aucune clé valable », et
      la synchro ou le cockpit poseront la bonne ;
    - `absente` : l'invitation n'en porte pas.

    La valeur n'entre jamais dans `detail`."""
    if not jeton:
        return "absente", None
    if jeton.startswith(licence.PREFIX + "."):
        if not (config.lire_env(cible).get(config.TOKEN_ENV) or "").strip():
            config.ecrire_env(cible, config.TOKEN_ENV, jeton)
        return "env", None
    formats = licence.FORMATS_PAR_SOURCE["fichier"]
    neuve, raison = licence.valable(jeton, iid, formats=formats)
    if neuve is None:
        return "refusee", raison
    posee, _ = licence.valable(config.lire_cle_fichier(cible), iid, formats=formats)
    # La règle du fichier, partout la même (`licence.remplace`) ; à l'amorce,
    # aucune révocation n'est encore apprise.
    if not licence.remplace(neuve, posee):
        return "deja", None
    config.ecrire_cle_fichier(cible, jeton)
    return "fichier", None


# ── l'installation ──────────────────────────────────────────────────────────

def installer(src_root, cible, version, invitation, control_plane, log=print, depuis=None):
    """La première installation de l'instance `invitation["instance_id"]`
    dans `cible`, depuis l'arbre du core `src_root`, déjà vérifié. `depuis`
    dit d'où il vient (l'adresse du dépôt public et le commit) : l'historique
    et le carnet le gardent ; sans lui, une archive signée. Rend {"cible",
    "version", "instance_id", "actions", "commits", "carnet",
    "avertissements"}. `ValueError`/`RuntimeError` sur ce qui empêche
    d'installer (une instance déjà là, un git qui refuse) ; un carnet qui ne
    s'ouvre pas ou un harnais qui refuse le commit B sont des avertissements
    rendus, pas des exceptions."""
    src_root, cible = Path(src_root), Path(cible).resolve()
    iid = str(invitation.get("instance_id") or "")
    if not _ID.match(iid):
        raise ValueError("identifiant d'instance illisible dans l'invitation : %r" % (iid,))
    nom = str(invitation.get("name") or "").strip() or iid
    jeton = str(invitation.get("token") or "").strip()
    if (cible / applier.MARKER).exists():
        raise ValueError("une instance est déjà installée dans %s — à faire : python3 -m "
                         "core.sync sync" % cible)
    actions, commits, avertissements = [], [], []
    provenance = ("Version %s installée depuis %s" % (version, depuis) if depuis
                  else "Version %s vérifiée par empreinte et signature" % version)
    # Ce que le dossier contenait avant nous, relevé AVANT d'y poser quoi que
    # ce soit : tout ce qui n'est ni à l'instance ni à l'installation.
    cible.mkdir(parents=True, exist_ok=True)
    gardes = etrangers(cible, premiers_niveaux(src_root))
    # La copie de Naolytics d'où l'on installe, quand elle est dans ce
    # dossier : hors du dépôt elle aussi. `installer.py` la retire ensuite.
    copie = [n for n in gardes if meme_dossier(cible / n, src_root)]
    gardes = [n for n in gardes if n not in copie]

    def fait(msg):
        log("✓ " + msg)

    def avertir(msg):
        avertissements.append(msg)
        log("⚠ " + msg)

    # 1. Le dépôt.
    if not guard.is_git_repo(cible):
        if _git(cible, ["init", "-q", "-b", "main"], check=False).returncode != 0:
            _git(cible, ["init", "-q"])                     # git < 2.28
            _git(cible, ["symbolic-ref", "HEAD", "refs/heads/main"])
        fait("dépôt git créé (branche main)")
    elif _git(cible, ["rev-parse", "--verify", "-q", "HEAD"], check=False).returncode != 0:
        # Un dépôt sans commit (`git init`, un clone vide de la forge) : sa
        # branche, pas encore née, devient `main` — celle que la synchro tient.
        _git(cible, ["symbolic-ref", "HEAD", "refs/heads/main"])
        fait("dépôt git existant gardé (sans commit : branche main)")
    else:
        fait("dépôt git existant gardé")
    _exclure_localement(cible, copie + gardes)
    if gardes:
        fait("%d élément(s) déjà présent(s), laissé(s) en place hors du dépôt : %s"
             % (len(gardes), ", ".join(gardes[:10]) + (", …" if len(gardes) > 10 else "")))
    identite = _identite(cible)

    # 2. `.gitignore`, `README.md`, la licence, puis le commit A.
    remplacements = {"{{ENTREPRISE}}": nom, "{{INSTANCE}}": iid}
    try:
        base = _source_squelette(src_root)
    except ValueError as e:
        base = None
        avertir(str(e))
    _poser_gitignore(base, cible, remplacements)
    etape2 = {".gitignore"}
    if base is not None and (base / "README.md").is_file() and not (cible / "README.md").exists():
        _poser(base / "README.md", cible / "README.md", "README.md", remplacements)
        etape2.add("README.md")
    pose, raison = poser_licence(cible, iid, jeton)
    if pose in ("fichier", "deja"):
        fait("clé de licence dans %s (versionnée, liée à l'instance %s)"
             % (config.FICHIER_CLE, iid))
    elif pose == "env":
        fait("licence (ancien jeton) dans %s, qui n'est pas versionné — la synchro enregistrera la "
             "clé dans %s" % (config.ENV_FICHIER, config.FICHIER_CLE))
    elif pose == "refusee":
        avertir("la clé de licence de l'invitation n'est pas enregistrée : %s — à faire : "
                "signale-le à qui t'a envoyé l'invitation ; la clé que Naolytics délivre se colle "
                "ensuite dans le cockpit (Administration › Licence)" % raison)
    sha = _commit_a(cible, nom, identite)
    if sha:
        commits.append({"etape": "A", "sha": sha, "sujet": le_depot_de(nom)})
        fait("commit A %s : %s (.gitignore, README.md)" % (sha, le_depot_de(nom)))

    # 3. Le squelette.
    if base is not None:
        # `.gitignore` et `README.md` viennent d'être posés (étape 2) : ils
        # sont du squelette, pas des fichiers « déjà présents ».
        posees = [("posé" if r in etape2 else v, r)
                  for v, r in poser_squelette(src_root, cible, remplacements)]
        actions += [("%s (squelette)" % v, r) for v, r in posees]
        # Pas `gardes` : ce nom porte ce que le dossier contenait déjà, que
        # le commit B doit tenir dehors.
        conserves = [r for v, r in posees if v.startswith("conservé")]
        fait("squelette installé : %d fichier(s)" % (len(posees) - len(conserves)))
        if conserves:
            avertir("squelette : %d fichier(s) déjà présent(s), gardé(s) tels quels : %s"
                    % (len(conserves), ", ".join(conserves[:10])))

    # 4. Le core.
    res = applier.apply_tree(src_root, cible, version=version)
    actions += res["actions"]
    fait("core %s installé : %d fichier(s) managé(s), %d template(s)"
         % (version, len(res["managed"]), len(res["templates"])))
    for h in res["held"]:
        avertir("%s : %s" % (h["path"], h["reason"]))
    env = preparer_env(cible)
    if env:
        fait("%s : %d variable(s) de .env.example ajoutée(s), vides — l'étape 1 les fait "
             "remplir au client" % (config.ENV_FICHIER, len(env)))

    # 5. Les réglages de la démonstration.
    ecrits = adapter_reglages(cible, invitation, control_plane)
    fait("réglages de démonstration : %s" % ", ".join(ecrits))

    # 6. Le marqueur : l'instance attendue d'abord — le bloc `licence` se
    # juge sur elle, et le harnais du commit B y lie `.doctrine-licence`.
    # Elle vient de l'invitation, dont `installer.py` a vérifié que la clé la
    # nomme ; le bloc, lui, se lit sur les clés du POSTE (le fichier,
    # l'environnement, `.env`) : ce que le juge du core lira, pas ce que
    # l'invitation promettait.
    marqueur = applier.read_marker(cible)
    marqueur["instance_id"] = iid
    marqueur["licence"] = licence.evaluate(config.cles_locales(cible), instance_id=iid)
    marqueur["core_latest"] = {"version": version, "checked_at": _maintenant()}
    marqueur["migrations_done"] = [version]
    applier.write_marker(cible, marqueur)
    lic = marqueur["licence"]
    if lic.get("status") in licence.SERVIS:
        fait("licence %s (%s, %s)"
             % (lic.get("status"), lic.get("instance_id"),
                licence.periode_dite(lic.get("expires"), lic.get("abonnement"))))
    else:
        avertir("licence %s — %s" % (lic.get("status"), lic.get("message")))

    # 7. Le crochet.
    if guard.hooks_path(cible):
        fait("crochet pre-commit branché (core/hooks)")
    else:
        avertir("crochet pre-commit non branché — à faire : git config core.hooksPath "
                "core/hooks")

    # 8. Le carnet.
    contrat = invitation.get("contrat")
    carnet = _ouvrir_carnet(cible, (
        ["Contrat de licence accepté par le client : version %s (core/LICENCE.md)" % contrat]
        if contrat else []) + ["Licence délivrée", provenance,
                               "Dépôt créé, core et squelette installés"])
    if carnet["ouvert"]:
        fait("carnet d'installation ouvert (installation.json)")
    elif carnet["absent"]:
        avertir("carnet d'installation non ouvert : cette version ne contient pas "
                "core.installation_core")
    else:
        avertir("carnet d'installation non ouvert — à faire : python3 -m "
                "core.installation_core ouvrir\n%s" % carnet["sortie"])

    # 9. Le commit B, jugé par le harnais.
    sujet = ("doctrine-core %s → %s : le core, le squelette et la compétence "
             "d'installation" % (version, iid))
    if (cible / config.FICHIER_CLE).is_file():
        ou = ("La clé de licence est dans %s, versionnée, liée à l'instance %s ; .env, le "
              "coffre du poste, ne l'est pas." % (config.FICHIER_CLE, iid))
    else:
        ou = "Le coffre du poste (.env) n'est pas versionné."
    sha, refus = _commit_b(cible, sujet, "%s.\n%s" % (provenance, ou), identite,
                           copie + gardes)
    if sha:
        commits.append({"etape": "B", "sha": sha, "sujet": sujet})
        fait("commit B %s : %s (accepté par le harnais)" % (sha, sujet))
    else:
        avertir("le commit B n'est pas fait : le harnais (ou git) l'a refusé — à faire : "
                "lis la sortie ci-dessous, corrige, puis git commit ; rien n'a été "
                "forcé\n%s" % refus)

    # 10. Le compte rendu.
    return {"cible": str(cible), "version": version, "instance_id": iid,
            "actions": actions, "commits": commits, "carnet": carnet,
            "avertissements": avertissements, "etrangers": gardes, "env": env}
