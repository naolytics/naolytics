"""Les migrations du core — les sections « ### Migration » du CHANGELOG.

Il n'y a pas de répertoire de migrations : chaque entrée du `CHANGELOG.md`
du core porte, s'il y a lieu, une section `### Migration` écrite pour un
agent — ce qui est remplacé, par quoi, où. Ce qui descend dans l'instance
(`docs/method/CHANGELOG-core.md`) est l'EXTRAIT de ces sections depuis le
plancher du manifeste (`migrations_plancher`), généré par `extraire` : le
CHANGELOG entier narre l'histoire du core et ne regarde pas une instance.
C'est ce même texte que `apply.py` et `sync` impriment entre l'ancienne
version et la nouvelle : la checklist n'existe qu'à un endroit, elle ne
peut pas diverger de la release.

Le marqueur retient un PLANCHER (`migrations_done`, dont seule la plus
haute version compte) : `migrated` sans argument confirme tout jusqu'à la
version installée. Stdlib uniquement, jamais d'exception sur un CHANGELOG
absent ou mal formé : une migration qu'on ne sait pas lire s'imprime vide,
elle ne bloque pas la descente.
"""
import re
from pathlib import Path

_ENTREE = re.compile(r"^## (\d+\.\d+\.\d+)")
_SECTION = "### "
_MIGRATION = "### migration"

EN_TETE = """# Migrations du core

Généré à chaque descente depuis le CHANGELOG du core : les sections
« Migration » des versions depuis %s, de la plus récente à la plus ancienne.
Après `python3 -m core.sync sync`, l'agent exécute celles qui séparent
l'ancienne version de la nouvelle, puis confirme : `python3 -m core.sync
migrated`. Ce fichier ne s'édite pas ici.
"""


def _semver(v):
    """Tuple comparable — LE parseur du paquet (`semver.parse`). Tolérant :
    une version illisible vaut (0, 0, 0), le côté sûr (toutes les
    migrations apparaissent)."""
    from .semver import parse
    try:
        return parse(v or "0.0.0")
    except ValueError:
        return (0, 0, 0)


def _sections(lignes):
    """[(version, corps)] des sections « ### Migration », dans l'ordre du
    fichier (de la plus récente à la plus ancienne)."""
    out, version, dedans, texte = [], None, False, []

    def clore():
        if version and texte:
            corps = "\n".join(texte).strip()
            if corps:
                out.append((version, corps))

    for l in lignes:
        m = _ENTREE.match(l)
        if m:
            clore()
            version, dedans, texte = m.group(1), False, []
            continue
        if l.startswith(_SECTION):
            dedans = l.lower().startswith(_MIGRATION)
            continue
        if dedans:
            texte.append(l)
    clore()
    return out


def read(changelog, ancienne, nouvelle):
    """[(version, texte)] des sections « ### Migration » du CHANGELOG pour
    ancienne < version <= nouvelle, de la plus ancienne à la plus récente
    (l'ordre dans lequel un agent les exécute). Liste vide si le fichier
    manque ou ne se lit pas."""
    try:
        lignes = Path(changelog).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    lo, hi = _semver(ancienne), _semver(nouvelle)
    out = [(v, t) for v, t in _sections(lignes) if lo < _semver(v) <= hi]
    return list(reversed(out))


def versions(changelog):
    """Les versions du CHANGELOG qui portent une section Migration, de la
    plus ancienne à la plus récente."""
    return [v for v, _ in read(changelog, None, "9999.9999.9999")]


def plancher(done):
    """La plus haute version confirmée de `migrations_done` (une liste dans
    le marqueur), ou None : tout ce qui est en dessous est fait."""
    vs = [v for v in (done or []) if isinstance(v, str) and v.strip()]
    return max(vs, key=_semver) if vs else None


def pending(migrations, done):
    """Les versions de `migrations` ([(version, texte)]) au-dessus du
    plancher — `migrated <v>` confirme tout ce qui précède `v`."""
    p = _semver(plancher(done))
    return [v for v, _ in migrations if _semver(v) > p]


def extraire(texte, depuis=None):
    """Le fichier qui descend dans l'instance : l'en-tête, puis les sections
    « Migration » des versions ≥ `depuis` (toutes si None), telles quelles.
    Idempotent : l'extrait d'un extrait est le même extrait — l'applier
    peut l'appliquer depuis un bundle (déjà extrait) comme depuis un clone."""
    seuil = _semver(depuis) if depuis else None
    blocs = []
    for v, corps in _sections(str(texte or "").splitlines()):
        if seuil is not None and _semver(v) < seuil:
            continue
        blocs.append("## %s\n\n### Migration\n\n%s\n" % (v, corps))
    return (EN_TETE % (depuis or "le début")) + "\n" + "\n".join(blocs)


def render(migrations, ancienne, nouvelle):
    """Le bloc imprimé pour l'agent. Chaîne vide s'il n'y a rien à faire."""
    if not migrations:
        return ""
    lignes = ["Migrations à appliquer dans l'instance (%s → %s) — pour l'agent :"
              % (ancienne or "?", nouvelle)]
    for v, texte in migrations:
        lignes.append("")
        lignes.append("  [%s]" % v)
        lignes.extend("    " + l for l in texte.splitlines())
    return "\n".join(lignes)
