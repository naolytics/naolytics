"""Collecte du diff git : fichiers changés, lignes ajoutées.

Trois modes :
  - staged (`--staged`)  : l'INDEX contre HEAD — le crochet pre-commit juge
    exactement ce qui va entrer dans le commit, ni plus (le worktree non
    indexé n'y est pas) ni moins ;
  - commits (head=REF)   : `git diff BASE...REF` — le contenu d'un push, en
    sémantique merge-base. Le mode CI ;
  - worktree (défaut)    : tout ce qui diffère de la base ET tout ce qui VA
    partir — modifications non committées, index, fichiers non suivis.

Sémantique merge-base partout : un repo en retard sur main ne doit jamais
voir les nouveautés de main comme « ses » suppressions.
"""
import subprocess
from pathlib import Path

# L'arbre vide de git : la base d'un premier commit, quand HEAD n'existe pas.
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
# Le diff de git lui-même : l'outil de comparaison que le poste a réglé
# (`diff.external`, `textconv`) n'a pas de lignes `+`, et rien ne serait jugé.
_DIFF = ["diff", "--no-ext-diff", "--no-textconv", "--no-color"]


def _run(args, cwd):
    """La sortie d'une commande git. Un octet qui n'est pas de l'UTF-8 (un
    export de tableur) se remplace : il ne fait pas tomber le jugement, qui
    laisserait passer le commit entier. Un chemin se lit au signe près."""
    p = subprocess.run(["git", "--literal-pathspecs"] + args, cwd=str(cwd),
                       capture_output=True, timeout=60)
    if p.returncode != 0:
        raise RuntimeError("git %s : %s" % (
            args[0], p.stderr.decode("utf-8", "replace").strip()[:200]))
    return p.stdout.decode("utf-8", "replace")


def resolve_base(cwd, base):
    """La base de comparaison : celle demandée, sinon la première qui existe."""
    candidats = [base] if base else ["origin/main", "main", "origin/master", "master"]
    for cand in candidats:
        p = subprocess.run(["git", "rev-parse", "--verify", "--quiet", cand],
                           cwd=str(cwd), capture_output=True, text=True)
        if p.returncode == 0:
            return cand
    raise RuntimeError("base introuvable (%s) — précise --base" % ", ".join(candidats))


def head_or_empty(cwd):
    """`HEAD` s'il existe, sinon l'arbre vide (premier commit du dépôt)."""
    p = subprocess.run(["git", "rev-parse", "--verify", "--quiet", "HEAD"],
                       cwd=str(cwd), capture_output=True, text=True)
    return "HEAD" if p.returncode == 0 else EMPTY_TREE


def merge_base(cwd, base):
    p = subprocess.run(["git", "merge-base", base, "HEAD"], cwd=str(cwd),
                       capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 and p.stdout.strip() else base


def content_at(cwd, ref, path):
    """Le contenu du fichier tel qu'il est DANS `ref` (`""` = l'index, une
    réf = un commit), ses fins de ligne rendues comme une lecture du disque —
    None s'il n'y est pas."""
    try:
        return _run(["show", "--no-textconv", "%s:%s" % (ref, path)],
                    cwd).replace("\r\n", "\n").replace("\r", "\n")
    except Exception:  # noqa: BLE001 — absent du ref : rien à compiler
        return None


def _parse_name_status(out):
    """{chemin: statut} de `--name-status -z` — des chemins tels quels : sans
    `-z`, git écrirait `données/.env` entre guillemets et en octal."""
    champs, files = iter(out.split("\0")), {}
    for statut in champs:
        chemin = next(champs, "")
        if statut[:1] in ("R", "C"):
            chemin = next(champs, "")        # renommage : le NOUVEAU chemin
        if chemin:
            files[chemin] = statut[:1]
    return files


def _ajoutees(out):
    """Les lignes ajoutées d'un diff `-U0` : celles qui suivent son premier
    `@@`, coupées comme git les coupe (à la fin de ligne, et rien d'autre)."""
    return [l[1:].rstrip("\r") for l in out.partition("\n@@")[2].split("\n")
            if l.startswith("+")]


def changed_files(cwd, base, head=None):
    """[(status, chemin)] — status A/M/D/R…"""
    if head:
        files = _parse_name_status(
            _run(_DIFF + ["--name-status", "-z", "-M", "%s...%s" % (base, head)], cwd))
    else:
        mb = merge_base(cwd, base)
        files = _parse_name_status(
            _run(_DIFF + ["--name-status", "-z", "-M", mb], cwd))
        # L'index et les fichiers non suivis : `git diff <commit>` ne les voit
        # pas tous — le porcelain, si.
        entrees = iter(_run(["status", "--porcelain", "-z", "--untracked-files=all"],
                            cwd).split("\0"))
        for entree in entrees:
            if len(entree) < 4:
                continue
            xy, path = entree[:2], entree[3:]
            if "R" in xy or "C" in xy:
                next(entrees, None)          # l'ancien chemin, écrit à la suite
            if path in files:
                continue
            if xy == "??":
                files[path] = "A"
            else:
                st = xy[0] if xy[0] not in (" ", "?") else xy[1]
                files[path] = "A" if st == "A" else (st if st.strip() else "M")
    return [(st, path) for path, st in sorted(files.items())]


def staged_files(cwd):
    """[(status, chemin)] de l'index contre HEAD — ce que le commit contiendra."""
    out = _run(_DIFF + ["--cached", "--name-status", "-z", "-M", head_or_empty(cwd)], cwd)
    return [(st, path) for path, st in sorted(_parse_name_status(out).items())]


def staged_added_lines(cwd, path):
    """Les lignes ajoutées (+) de ce fichier dans l'index."""
    try:
        return _ajoutees(_run(_DIFF + ["--cached", "-U0", head_or_empty(cwd), "--", path], cwd))
    except RuntimeError:
        return []


def _diff_range(base, head):
    return ["%s...%s" % (base, head)] if head else [base]


def added_lines(cwd, base, path, head=None):
    """Les lignes ajoutées (+) de ce fichier. Pour un fichier neuf (index ou
    non suivi) que le diff ne voit pas : tout son contenu est « ajouté »."""
    rng = _diff_range(base, head) if head else [merge_base(cwd, base)]
    try:
        lignes = _ajoutees(_run(_DIFF + ["-U0"] + rng + ["--", path], cwd))
    except RuntimeError:
        lignes = []
    if lignes or head:
        return lignes
    f = Path(cwd) / path
    if f.is_file():
        try:
            return f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []
    return []
