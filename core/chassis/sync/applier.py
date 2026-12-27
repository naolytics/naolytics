"""L'applier — le contrat de fusion (les trois classes) mécanisé.

`apply_tree(src_root, target)` prend un arbre du core (le clone du repo,
ou un bundle extrait) et l'applique à une instance :

- **managed** : écrasé à l'identique. Un répertoire managé est un MIROIR —
  ce qui n'existe plus dans le core est retiré de l'instance (le bytecode
  local, `__pycache__`, n'est pas un intrus). Un fichier qui ÉTAIT managé
  et ne l'est plus (lu dans l'ancien marqueur) est retiré aussi : le
  laisser ferait vivre deux copies dont une morte, et c'est la morte qu'on
  éditerait. Un fichier LOCAL qui DEVIENT managé (il existe, il n'était pas
  dans l'ancien marqueur, son contenu diffère) est d'abord copié en
  `<fichier>.avant-core` : l'instance récupère ce qu'elle avait écrit, et
  la section Migration dit où le reporter ;
- **templates** : posés UNE fois, jamais fusionnés. Absent → instancié (à
  adapter) ; présent → conservé. Quand le core fait évoluer un template
  (son empreinte dans le marqueur n'est plus celle du core), le nouveau est
  déposé en `<fichier>.new` et la section Migration dit quoi reporter ;
- **local** : tout le reste, jamais touché.

Puis il écrit `.doctrine-core.json` en FUSIONNANT avec l'existant : les
clés que d'autres moteurs y déposent (`licence`, `core_latest`, `sync`,
`migrations_done`) survivent à l'apply — le marqueur est un état partagé,
pas la propriété de l'applier. Et il lit les sections « ### Migration »
du `CHANGELOG.md` de l'arbre entre l'ancienne version et la nouvelle
(`migrations.py`) pour que l'appelant les imprime à l'agent. L'entrée du
manifeste qui porte `"transform": "migrations"` n'est pas copiée telle
quelle : c'est l'EXTRAIT des sections Migration depuis le plancher
(`migrations_plancher`) qui est écrit — le même résultat depuis le dépôt du
core (CHANGELOG entier) ou depuis un bundle (déjà extrait au build) ; plus
court depuis le dépôt public, dont le CHANGELOG commence avec lui.

Ce que l'applier REFUSE (ValueError, rien n'est écrit) : un chemin du
manifeste qui sort de l'instance (absolu, `..`, `.` comme répertoire
miroir) ; un répertoire managé absent de l'arbre source (un miroir
« vide » viderait l'instance) ; un lien symbolique sur un chemin qu'il
touche (`_refuser_les_liens`). Les entrées suspectes de l'ANCIEN marqueur
sont ignorées et dites, pas exécutées.

`dry_run=True` calcule tout sans rien écrire ; les verbes passent au
conditionnel — une action dite au passé est une action faite.

`footprint`/`snapshot`/`restore` : l'empreinte d'une application (tout ce
qu'elle peut toucher), sa photo octet par octet AVANT, et le retour à
cette photo — ce que la synchro utilise pour revenir en arrière
exactement. Stdlib uniquement.
"""
import hashlib
import json
import os
import shutil
import stat
import tempfile
from datetime import date
from pathlib import Path, PureWindowsPath

MARKER = ".doctrine-core.json"
CHANGELOG = "CHANGELOG.md"
AVANT_CORE = ".avant-core"
# Ce que le miroir ignore, à la source comme à l'arrivée : ce que Python et
# le Finder laissent dans un dossier n'appartient à personne, et le retirer à
# chaque synchro ne serait que du bruit.
_IGNORED_DIRS = {"__pycache__", ".DS_Store"}

# Les verbes au conditionnel du dry-run, par préfixe.
_CONDITIONNEL = (
    ("créé", "créerait"),
    ("mis à jour", "mettrait à jour"),
    ("retiré", "retirerait"),
    ("instancié", "instancierait"),
    ("sauvegardé", "sauvegarderait"),
    ("nouveau template déposé en .new", "déposerait le nouveau template en .new"),
    ("écrit", "écrirait"),
)


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def read_marker(target):
    """Le marqueur existant, ou {} — un marqueur absent ou corrompu n'est
    jamais une erreur (les clés absentes se lisent « inconnues »)."""
    f = Path(target) / MARKER
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def write_marker(target, data):
    """Écrit le marqueur : un fichier temporaire voisin, écrit et synchronisé,
    puis `os.replace` — le juge, le harnais et les moteurs qui le relisent ne
    voient jamais un marqueur à moitié écrit. Une écriture qui échoue laisse
    celui d'avant intact, et lève. Le mode du fichier se garde (0644 pour un
    marqueur neuf)."""
    f = Path(target) / MARKER
    try:
        mode = stat.S_IMODE(f.stat().st_mode)
    except OSError:
        mode = 0o644
    fd, tmp = tempfile.mkstemp(prefix=MARKER + ".", suffix=".tmp", dir=str(f.parent))
    try:
        os.chmod(tmp, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as h:
            h.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
            h.flush()
            os.fsync(h.fileno())
        os.replace(tmp, str(f))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def sans_date(bloc):
    """Ce qu'un bloc du marqueur (`licence`, `core_latest`) DIT, sans la date
    de sa vérification : une vérification qui ne change rien ne réécrit pas
    le marqueur — sa date seule ferait, à chaque descente ou à chaque envoi
    de la télémétrie, un diff à committer. La règle de la synchro et de la
    télémétrie : ni `checked_at`, ni celui de la vue du service
    (`service.checked_at`). Pendant la grâce, le message compte les jours
    qui restent avant l'arrêt : il change chaque jour sans que la licence
    change, il ne compte pas non plus (le dernier jour, lui, est dans
    `arret`)."""
    if not isinstance(bloc, dict):
        return bloc
    out = {k: v for k, v in bloc.items()
           if k != "checked_at" and not (k == "message" and bloc.get("status") == "expiring")}
    if isinstance(out.get("service"), dict):
        out["service"] = sans_date(out["service"])
    return out


def read_manifest(src_root):
    return json.loads((Path(src_root) / "manifest.json").read_text(encoding="utf-8"))


def _rel(path, base):
    return str(Path(path).relative_to(base)).replace("\\", "/")


def _ignore(path, base):
    return bool(_IGNORED_DIRS & set(Path(path).relative_to(base).parts))


def safe_rel(rel, what="chemin"):
    """Un chemin RELATIF à l'instance, normalisé (`a/b`), ou ValueError :
    absolu (posix ou lecteur Windows), `..`, vide, `.`, octet nul. C'est
    la frontière entre « appliquer un arbre » et « écrire n'importe où »."""
    s = str(rel or "").strip().replace("\\", "/")
    if not s or "\x00" in s:
        raise ValueError("%s vide ou invalide : %r" % (what, rel))
    if s.startswith("/") or PureWindowsPath(s).drive or PureWindowsPath(s).root:
        raise ValueError("%s absolu refusé : %r" % (what, rel))
    parts = [p for p in s.split("/") if p not in ("", ".")]
    if not parts or ".." in parts:
        raise ValueError("%s hors de l'instance refusé : %r" % (what, rel))
    return "/".join(parts)


def template_paths(manifest):
    """Tout ce qu'un template peut toucher : le fichier et son `.new`."""
    out = []
    for item in manifest.get("templates", []):
        dst = safe_rel(item["dst"], "template.dst")
        out += [dst, dst + ".new"]
    return out


def footprint(src_root, target):
    """Les chemins (relatifs à `target`) qu'`apply_tree` peut écrire ou
    retirer : les managés (et leur `.avant-core`), tout le contenu des
    répertoires miroirs (côté core ET côté instance), les templates et
    leur `.new`, les ex-managés de l'ancien marqueur. Triés, sans doublon."""
    src_root, target = Path(src_root), Path(target)
    manifest = read_manifest(src_root)
    out = set()
    for item in manifest.get("managed", []):
        dst = safe_rel(item["dst"], "managed.dst")
        out.update((dst, dst + AVANT_CORE))
    for item in manifest.get("managed_dirs", []):
        dst_rel = safe_rel(item["dst"], "managed_dirs.dst")
        src_dir = src_root / safe_rel(item["src"], "managed_dirs.src")
        if src_dir.is_dir():
            for src in src_dir.rglob("*"):
                if src.is_file() and not _ignore(src, src_dir):
                    out.add("%s/%s" % (dst_rel, _rel(src, src_dir)))
        dst_dir = target / dst_rel
        if dst_dir.is_dir():
            for present in dst_dir.rglob("*"):
                if present.is_file() and not _ignore(present, dst_dir):
                    out.add(_rel(present, target))
    out.update(template_paths(manifest))
    anciens = read_marker(target).get("managed")
    for rel in (anciens if isinstance(anciens, list) else []):
        try:
            out.add(safe_rel(rel, "marqueur.managed"))
        except ValueError:
            continue
    return sorted(out)


def _refuser_les_liens(target, rels):
    """Un lien symbolique sur l'un des chemins mènerait l'écriture, ou le
    retrait, vers un fichier hors de l'instance : ValueError."""
    chemins = set()
    for rel in rels:
        parts = rel.split("/")
        chemins.update("/".join(parts[:i + 1]) for i in range(len(parts)))
    liens = sorted(c for c in chemins if (Path(target) / c).is_symlink())
    if liens:
        raise ValueError("%s : un lien symbolique, la mise à jour écrirait hors du dépôt — à "
                         "faire : le remplacer par un vrai fichier ou un vrai dossier"
                         % ", ".join(liens[:5]))


def snapshot(target, rels):
    """`{rel: octets}` pour ce qui existe, `{rel: None}` pour ce qui n'existe
    pas — la photo exacte d'avant. ValueError si un lien symbolique est sur un
    chemin : `restore` écrirait par lui."""
    _refuser_les_liens(target, rels)
    target = Path(target)
    out = {}
    for rel in rels:
        f = target / rel
        out[rel] = f.read_bytes() if f.is_file() else None
    return out


def restore(target, snap):
    """Ramène chaque chemin de la photo à son état d'alors : réécrit les
    octets, supprime ce qui n'existait pas (et les répertoires vidés pour
    l'occasion). Meilleur effort, sans exception."""
    target = Path(target)
    for rel, data in snap.items():
        f = target / rel
        try:
            if data is None:
                if f.is_file():
                    f.unlink()
                d = f.parent
                while d != target and d.is_dir() and not any(d.iterdir()):
                    d.rmdir()
                    d = d.parent
            else:
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(data)
        except OSError:
            pass


def _contenu(src, transform, manifest):
    """Les octets à poser pour une entrée managée : le fichier tel quel, ou
    l'extrait des migrations depuis le plancher du manifeste."""
    data = src.read_bytes()
    if transform == "migrations":
        from . import migrations
        return migrations.extraire(data.decode("utf-8", "replace"),
                                   manifest.get("migrations_plancher")).encode("utf-8")
    if transform:
        raise ValueError("transformation inconnue dans le manifeste : %r" % (transform,))
    return data


def apply_tree(src_root, target, *, dry_run=False, version=None):
    """Applique l'arbre `src_root` (VERSION + manifest.json + fichiers) à
    l'instance `target`. Retourne un dict :
    `actions` [(verbe, chemin)], `managed`, `managed_dirs`, `templates`
    (chemin → {sha256}), `held` [{path, reason}] (les `.new` déposés),
    `migrations` [(version, texte)], `version`, `previous` (la version
    d'avant, ou None), `marker` (le marqueur tel qu'écrit ou qu'il serait
    écrit). ValueError AVANT toute écriture sur un manifeste qui sort de
    l'instance, un répertoire managé absent de l'arbre ou un lien
    symbolique sur le chemin."""
    src_root, target = Path(src_root), Path(target)
    manifest = read_manifest(src_root)
    if version is None:
        vf = src_root / "VERSION"
        version = vf.read_text(encoding="utf-8").strip() if vf.is_file() else None
    plan = _check_manifest(manifest, src_root)
    _refuser_les_liens(target, footprint(src_root, target))

    actions, managed, managed_dirs, held = [], [], [], []
    existing = read_marker(target)
    previous = existing.get("core_version")
    templates = dict(existing.get("templates") or {})
    deja_manages = set(existing.get("managed") or []) if isinstance(existing.get("managed"), list) else set()

    def dire(verbe, rel):
        if dry_run:
            for passe, cond in _CONDITIONNEL:
                if verbe.startswith(passe):
                    verbe = cond + verbe[len(passe):]
                    break
        actions.append((verbe, rel))

    def ecrire(dst, data):
        if not dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)

    def copier_manage(data, dst, rel, sauvegarde=False):
        managed.append(rel)
        if dst.exists() and dst.read_bytes() == data:
            dire("identique", rel)
            return
        if dst.exists() and sauvegarde and rel not in deja_manages and previous:
            # Un fichier local qui devient managé : l'instance l'avait
            # écrit, elle doit pouvoir le relire — la copie reste à côté.
            dire("sauvegardé en %s (fichier local devenu managé)" % AVANT_CORE,
                 rel + AVANT_CORE)
            ecrire(dst.parent / (dst.name + AVANT_CORE), dst.read_bytes())
        dire("mis à jour" if dst.exists() else "créé", rel)
        ecrire(dst, data)

    for src_rel, dst_rel, transform in plan["managed"]:
        copier_manage(_contenu(src_root / src_rel, transform, manifest),
                      target / dst_rel, dst_rel, sauvegarde=True)

    for src_rel, dst_rel in plan["managed_dirs"]:
        src_dir = src_root / src_rel
        managed_dirs.append(dst_rel)
        attendus = set()
        for src in sorted(src_dir.rglob("*")):
            if not src.is_file() or _ignore(src, src_dir):
                continue
            rel = "%s/%s" % (dst_rel, _rel(src, src_dir))
            attendus.add(rel)
            copier_manage(src.read_bytes(), target / rel, rel)
        dst_dir = target / dst_rel
        if dst_dir.exists():
            for present in sorted(dst_dir.rglob("*")):
                if not present.is_file() or _ignore(present, dst_dir):
                    continue
                rel = _rel(present, target)
                if rel not in attendus:
                    dire("retiré (n'existe plus dans le core)", rel)
                    if not dry_run:
                        present.unlink()

    template_dsts = set()
    for src_rel, dst_rel in plan["templates"]:
        template_dsts.add(dst_rel)
        _apply_template(src_root / src_rel, target, dst_rel, templates, dire, held, dry_run)
    for rel in list(templates):
        if rel not in template_dsts:
            templates.pop(rel)   # un ex-template appartient à l'instance : on cesse de le suivre

    # Les ex-managés : ce que l'ancien marqueur listait et que ce core ne
    # gère plus. Un chemin devenu template n'est pas retiré — il vient
    # d'être instancié ou conservé, et c'est désormais à l'instance. Un
    # chemin qui sort de l'instance n'est PAS suivi : le marqueur est un
    # fichier ordinaire du repo, n'importe quel commit peut y écrire.
    for rel in sorted(deja_manages):
        try:
            rel = safe_rel(rel, "marqueur.managed")
        except ValueError:
            dire("ignoré (chemin hors de l'instance dans l'ancien marqueur)", str(rel))
            continue
        vieux = target / rel
        if rel not in managed and rel not in template_dsts and vieux.is_file():
            dire("retiré (plus managé par le core)", rel)
            if not dry_run:
                vieux.unlink()

    # Le marqueur : l'existant + nos clés — jamais l'inverse.
    marker = dict(existing)
    marker.update({
        "core_version": version,
        "applied": date.today().isoformat(),
        "managed": managed,
        "managed_dirs": managed_dirs,
        "templates": templates,
    })
    if not dry_run:
        write_marker(target, marker)
    dire("écrit", "%s (core_version=%s, %d managés)" % (MARKER, version, len(managed)))

    from . import migrations
    migs = migrations.read(src_root / CHANGELOG, previous, version)
    return {"actions": actions, "managed": managed, "managed_dirs": managed_dirs,
            "templates": templates, "held": held, "migrations": migs,
            "version": version, "previous": previous, "marker": marker}


def _check_manifest(manifest, src_root):
    """Le plan validé : chaque entrée avec ses chemins sûrs. Tout refus
    arrive ici, avant la première écriture."""
    plan = {"managed": [], "managed_dirs": [], "templates": []}
    for item in manifest.get("managed", []):
        transform = item.get("transform")
        if transform not in (None, "migrations"):
            raise ValueError("transformation inconnue dans le manifeste : %r" % (transform,))
        plan["managed"].append((safe_rel(item["src"], "managed.src"),
                                safe_rel(item["dst"], "managed.dst"), transform))
    for item in manifest.get("managed_dirs", []):
        src_rel = safe_rel(item["src"], "managed_dirs.src")
        dst_rel = safe_rel(item["dst"], "managed_dirs.dst")
        if not (src_root / src_rel).is_dir():
            raise ValueError("répertoire managé absent de l'arbre du core : %s (bundle "
                             "tronqué ou manifeste en avance) — rien n'est appliqué"
                             % src_rel)
        plan["managed_dirs"].append((src_rel, dst_rel))
    for item in manifest.get("templates", []):
        plan["templates"].append((safe_rel(item["src"], "template.src"),
                                  safe_rel(item["dst"], "template.dst")))
    return plan


def _apply_template(src, target, dst_rel, templates, dire, held, dry_run):
    """Posé une fois, jamais fusionné. `templates[dst]` retient l'empreinte
    du template du core au moment où l'instance l'a reçu : tant qu'elle ne
    change pas, le fichier de l'instance est conservé sans un mot ; quand
    le core le fait évoluer, le nouveau est déposé en `.new`."""
    dst = target / dst_rel
    new_data = src.read_bytes()
    entry = {"sha256": _sha256(new_data)}
    if not dst.exists():
        dire("instancié (à adapter)", dst_rel)
        templates[dst_rel] = entry
        if not dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
        return
    if dst.read_bytes() == new_data:
        dire("identique", dst_rel)
        templates[dst_rel] = entry
        return
    connu = (templates.get(dst_rel) or {}).get("sha256")
    if connu == entry["sha256"]:
        dire("conservé (template inchangé dans le core)", dst_rel)
        return
    new_path = dst_rel + ".new"
    new_file = target / new_path
    templates[dst_rel] = entry
    if new_file.is_file() and new_file.read_bytes() == new_data:
        dire("conservé (nouveau template déjà en .new)", dst_rel)
    else:
        dire("nouveau template déposé en .new", new_path)
        if not dry_run:
            new_file.write_bytes(new_data)
    held.append({"path": dst_rel,
                 "reason": "le core a fait évoluer ce template : le fichier de l'instance "
                           "est intact, le nouveau est en %s — reporte ce que la section "
                           "Migration indique, puis supprime le .new" % new_path})
