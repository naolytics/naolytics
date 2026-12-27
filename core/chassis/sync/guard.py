"""Le garde local — ce qui empêche une synchro de faire du mal.

Quatre gardes, dans l'ordre où `sync` les consulte :

0. **la branche** (`current_branch`) : le core ne s'applique JAMAIS sur
   une branche — la descente cible `main`, les branches la reçoivent par
   rebase. Hors de `main`, `sync` rapporte et rappelle le geste, il
   n'écrit rien d'autre que le marqueur ;
1. **l'état git** (`dirty_managed`) : des modifications non commitées sur
   des fichiers managés — ou un fichier NON SUIVI posé dans un répertoire
   managé, que le miroir retirerait sans que git puisse le rendre —
   signalent qu'un humain est en train d'y toucher (à tort — mais on ne
   lui écrase pas son travail sous les doigts). La synchro se RETIENT et
   le dit ;
2. **le rejeu** (`run`) : le rejeu de calibration tourne APRÈS
   l'application, dès que `calibration.json` porte des KPI. `0` = les
   chiffres du client n'ont pas bougé ; `2` = le DWH est injoignable, on
   ne peut pas savoir (la synchro s'applique quand même, marquée « non
   vérifiée ») ; `1` = DÉRIVE : la mise à jour a changé un KPI. C'est le
   seul cas où l'on revient en arrière. Un `1` qui vient d'un interpréteur
   qui n'a pas pu DÉMARRER la commande (module introuvable, trace
   d'import) n'est pas un verdict : il vaut `2` ;
3. **le retour arrière** (`revert`) : la photo d'avant (`applier.snapshot`)
   est réécrite octet par octet, le marqueur est restauré ; ce que la photo
   ne couvre pas revient par `git checkout` (suivi) ou disparaît (créé).
   L'instance revient exactement à l'état d'avant — la vérité mécanique,
   pas une promesse.

Et ce que ce module contient d'autre de git : `add` + `commit` de CHEMINS
NOMMÉS (jamais de push) — le commit de la descente comme celui de la clé
de licence n'emportent que ce que le moteur a écrit, jamais ce que l'agent
a indexé à côté —, et le crochet `core/hooks/pre-commit` que `hooks_path`
branche (`git config core.hooksPath core/hooks`, idempotent) : le
pre-check du harnais tourne avant chaque commit sans que personne n'ait à
l'installer.
"""
import os
import stat
import subprocess
import sys
from pathlib import Path

GUARD_TIMEOUT_S = 900  # un rejeu qui dépasse 15 min n'est pas un garde
HOOKS_DIR = "core/hooks"
REPLAY = ["-m", "core.calibration_core", "replay"]
# L'adresse des commits du moteur quand le poste n'a pas d'identité : à notre
# domaine, pour que personne d'autre ne la porte.
COURRIEL = "noreply@naolytics.ai"


def _git(root, args, check=True, timeout=120):
    p = subprocess.run(["git"] + list(args), cwd=str(root), capture_output=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    if check and p.returncode != 0:
        raise RuntimeError("git %s : %s" % (args[0], p.stderr.strip()[:300]))
    return p.stdout


def is_git_repo(root):
    return (Path(root) / ".git").exists()


def current_branch(root):
    """Le nom de la branche courante (`git rev-parse --abbrev-ref HEAD`),
    `HEAD` si détachée, None si git ne sait pas dire (repo sans commit,
    git absent). L'appelant traite « ne sait pas » comme « pas main » :
    ne pas appliquer est toujours le côté sûr."""
    try:
        name = _git(root, ["rev-parse", "--abbrev-ref", "HEAD"]).strip()
    except Exception:  # noqa: BLE001
        return None
    return name or None


_IGNORED_DIRS = {"__pycache__", ".DS_Store"}   # les mêmes que dans l'applier


def dirty_managed(root, managed, managed_dirs):
    """Les fichiers managés (liste + préfixes de répertoires) qui portent
    des modifications non commitées (index ou worktree), ET les fichiers
    non suivis sous un préfixe managé (`??`) — le miroir les retirerait et
    `git checkout` ne saurait pas les rendre. Le bytecode (`__pycache__`)
    n'est pas un brouillon. Liste vide si git est indisponible — un garde
    qui ne sait pas ne bloque pas."""
    try:
        out = _git(root, ["status", "--porcelain", "--untracked-files=all"])
    except Exception:  # noqa: BLE001
        return []
    prefixes = tuple(d.rstrip("/") + "/" for d in (managed_dirs or []))
    managed = set(managed or [])
    dirty = []
    for line in out.splitlines():
        if len(line) < 4:
            continue
        path = line[3:].strip().strip('"')
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        if _IGNORED_DIRS & set(path.split("/")):
            continue
        if path in managed or path.startswith(prefixes):
            dirty.append(path)
    return sorted(dirty)


# Ce qu'imprime un interpréteur qui n'a pas pu lancer la commande : le
# verdict n'a jamais été rendu. `calibration_core.main` n'échappe aucune
# trace (il rend 2) — une trace vient donc d'AVANT lui.
_CRASH_MARKS = ("No module named", "Traceback (most recent call last)",
                "can't open file", "SyntaxError:")


def run(argv, root, timeout=GUARD_TIMEOUT_S):
    """Exécute la commande de garde (une liste d'arguments, lancée avec
    l'interpréteur courant) dans `root`. Retourne (code, sortie). Une
    commande introuvable, qui expire, ou dont l'interpréteur n'a pas pu
    charger le module (sortie 1 sans verdict) vaut 2 (« on ne sait pas ») :
    l'absence de garde n'est pas une dérive."""
    try:
        p = subprocess.run([sys.executable] + list(argv), cwd=str(root),
                           capture_output=True, text=True, timeout=timeout)
        out = (p.stdout or "") + (p.stderr or "")
        rc = p.returncode
        if rc == 1 and any(m in out for m in _CRASH_MARKS):
            rc = 2
            out = "garde : la commande n'a pas donné de résultat (elle n'a pas démarré)\n" + out
        return rc, out[-4000:]
    except subprocess.TimeoutExpired:
        return 2, "garde : délai dépassé (%s s)" % timeout
    except Exception as e:  # noqa: BLE001 — exécutable absent, commande illisible
        return 2, "garde : impossible d'exécuter la commande (%s: %s)" % (type(e).__name__, e)


def tracked(root, paths):
    """Le sous-ensemble de `paths` suivi par git."""
    if not paths:
        return []
    try:
        out = _git(root, ["ls-files", "-z", "--"] + list(paths))
    except Exception:  # noqa: BLE001
        return []
    return [p for p in out.split("\0") if p]


def revert(root, touched, marker_before, snapshot=None):
    """Ramène l'instance à l'état d'avant l'application : la photo
    (`applier.snapshot`, si donnée) est réécrite telle quelle ; pour le
    reste de `touched`, les fichiers suivis reviennent à HEAD et les non
    suivis créés disparaissent ; le marqueur est réécrit tel qu'il était.
    Meilleur effort, sans exception."""
    from . import applier
    snapshot = snapshot or {}
    if snapshot:
        applier.restore(root, snapshot)
    touched = sorted(set(touched) - set(snapshot))
    suivis = set(tracked(root, touched))
    if suivis:
        try:
            _git(root, ["checkout", "--"] + sorted(suivis))
        except Exception:  # noqa: BLE001
            pass
    for rel in touched:
        if rel in suivis:
            continue
        f = Path(root) / rel
        try:
            if f.is_file():
                f.unlink()
            d = f.parent
            while d != Path(root) and d.is_dir() and not any(d.iterdir()):
                d.rmdir()
                d = d.parent
        except OSError:
            pass
    try:
        if marker_before:
            applier.write_marker(root, marker_before)
        else:
            (Path(root) / applier.MARKER).unlink()
    except Exception:  # noqa: BLE001
        pass


def hooks_path(root):
    """Branche les crochets du core (`git config core.hooksPath core/hooks`)
    et rend le pre-commit exécutable — un bundle extrait ne porte pas les
    modes. Idempotent, silencieux, jamais d'exception : vrai si le crochet
    est en place. Sans `core/hooks/`, rien n'est fait (un core antérieur)."""
    d = Path(root) / HOOKS_DIR
    hook = d / "pre-commit"
    if not hook.is_file():
        return False
    try:
        mode = hook.stat().st_mode
        if not mode & stat.S_IXUSR:
            os.chmod(hook, mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        if _git(root, ["config", "--get", "core.hooksPath"], check=False).strip() != HOOKS_DIR:
            _git(root, ["config", "core.hooksPath", HOOKS_DIR])
        return True
    except Exception:  # noqa: BLE001 — git absent, dépôt en lecture seule : le harnais CI reste
        return False


def hors_de_git(root, paths):
    """Ceux de `paths` dont la copie de travail n'est pas celle de HEAD :
    modifiés (index ou copie de travail), non suivis, ou présents sous une
    règle d'exclusion (`--ignored` : un `.gitignore` global ne cache pas un
    fichier que le core exige versionné). Liste vide si git ne sait pas
    dire — l'appelant n'en déduit qu'un commit de moins."""
    if not paths:
        return []
    try:
        out = _git(root, ["status", "--porcelain", "--untracked-files=all", "--ignored", "--"]
                   + list(paths))
    except Exception:  # noqa: BLE001
        return []
    vus = set()
    for line in out.splitlines():
        if len(line) < 4:
            continue
        path = line[3:].strip().strip('"')
        vus.add(path.split(" -> ", 1)[1] if " -> " in path else path)
    return sorted(p for p in paths if p in vus)


def commit(root, paths, subject, body_lines):
    """`git add` des chemins (ceux qui existent ou sont suivis) puis un
    commit de CES CHEMINS SEULS (`git commit --only -- <chemins>`) : ce que
    l'agent a indexé à côté — un travail en cours, une moitié de geste —
    reste indexé, hors du commit ; il n'a pas à partir sous le sujet d'un
    moteur, dans un commit que personne n'a relu pour lui. Retourne le sha
    court, ou None s'il n'y avait rien à committer. Le commit du moteur
    saute le pre-commit (`--no-verify`) : le harnais juge le travail de
    l'agent, pas le miroir du core ni la clé que le control plane a
    signée."""
    paths = sorted(set(paths))
    to_add = [p for p in paths if (Path(root) / p).exists()]
    gone = [p for p in paths if not (Path(root) / p).exists()]
    if to_add:
        # `-f` : ce que la descente écrit, le core l'exige versionné — même
        # sous une règle d'exclusion du poste (un `.gitignore` global qui
        # écarte `.claude/` ferait échouer `git add` et revenir la descente
        # en arrière, alors que la compétence d'installation y descend).
        _git(root, ["add", "-f", "--"] + to_add)
    if gone:
        # Les fichiers retirés par le miroir : `git add` d'un chemin absent
        # échoue, `git rm --cached` les sort de l'index sans bruit.
        _git(root, ["rm", "--cached", "--quiet", "--ignore-unmatch", "--"] + gone, check=False)
    if not paths:
        return None
    # Ce qui change parmi CES chemins — ajouts, modifications, retraits. Sans
    # détection de renommage : un renommé ne se dirait que sous son nouveau
    # nom, et son retrait resterait indexé, hors du commit. Un chemin absent
    # qui n'a jamais été suivi n'y figure pas : `--only` le refuserait.
    nommes = [p for p in _git(root, ["diff", "--cached", "--name-only", "--no-renames", "--"]
                              + paths).splitlines() if p.strip()]
    if not nommes:
        return None
    msg = subject + "\n\n" + "\n".join(body_lines) + "\n"
    # L'identité de l'opérateur si le repo en a une (c'est SON commit à
    # relire) ; sinon une identité de moteur plutôt qu'un refus de git.
    identity = []
    if not _git(root, ["config", "user.email"], check=False).strip():
        identity = ["-c", "user.name=doctrine-sync",
                    "-c", "user.email=" + COURRIEL]
    _git(root, identity + ["commit", "--quiet", "--no-verify", "--only", "-m", msg, "--"]
         + nommes)
    return _git(root, ["rev-parse", "--short", "HEAD"]).strip()
