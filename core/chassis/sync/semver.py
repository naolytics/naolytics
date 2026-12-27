"""Comparaison de versions du core — la convention 0.x du châssis.

Semver classique dit « avant 1.0, tout peut casser ». Le core est en 0.x
pour longtemps et ses instances sont des clients : on applique donc la
règle sérieuse dès maintenant, à un cran de décalage — **un changement de
MINEURE en 0.x est une MAJEURE** (0.9 → 0.10 exige des coutures
d'instance, 0.10.0 → 0.10.1 se pose sans rien demander). C'est ce que
`is_major_bump` encode. La synchro ne s'en sert pas pour RETENIR quoi que
ce soit (politique `auto` : tout descend, et l'agent fait les coutures) ;
c'est le harnais (`core-outdated`) qui le consulte pour dire qu'une majeure
attend ses coutures. Le reste du paquet ne compare jamais des tuples à la
main.
"""
import re

# Le suffixe (pré-version, métadonnées de build) est BORNÉ : `latest.json`
# est public et sa `version` finit dans le marqueur, les messages du gate
# et un titre de commit — pas de place pour un espace, un `/` ou 1 Mo.
_RE = re.compile(r"^v?(\d+)\.(\d+)(?:\.(\d+))?(?:[-+][0-9A-Za-z.+-]{1,40})?$")


def parse(text):
    """`"0.10.1"` → `(0, 10, 1)`. Tolère `v` en tête, une composante de
    correctif absente (`0.10` → `(0, 10, 0)`) et un suffixe de pré-version
    (`-rc1`, ignoré : le core ne publie pas de pré-versions aux instances ;
    au plus 40 caractères `[0-9A-Za-z.+-]`). `ValueError` si ce n'est pas
    une version."""
    m = _RE.match(str(text or "").strip())
    if not m:
        raise ValueError("version illisible : %r" % (text,))
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))


def compare(a, b):
    """−1 si a < b, 0 si égales, 1 si a > b (chaînes ou tuples)."""
    ta = a if isinstance(a, tuple) else parse(a)
    tb = b if isinstance(b, tuple) else parse(b)
    return (ta > tb) - (ta < tb)


def is_major_bump(installed, candidate):
    """Vrai si passer de `installed` à `candidate` est une MAJEURE au sens
    du core : la majeure change, ou — convention 0.x — la mineure change
    alors que la majeure installée est 0. Faux si `candidate` n'est pas
    plus récente (rien à faire n'est jamais une majeure)."""
    ti = installed if isinstance(installed, tuple) else parse(installed)
    tc = candidate if isinstance(candidate, tuple) else parse(candidate)
    if tc <= ti:
        return False
    if tc[0] != ti[0]:
        return True
    return ti[0] == 0 and tc[1] != ti[1]
