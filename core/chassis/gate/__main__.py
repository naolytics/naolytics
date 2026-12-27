"""doctrine-gate — le harnais.

La ligne de commande, ses règles et ses sorties : `USAGE` et `EPILOG`.
"""
import argparse
import sys
from pathlib import Path

from . import checks, gitdiff, report

from .. import cli_core
from ..sync import config

USAGE = """\
doctrine-gate, le harnais : un diff jugé contre la doctrine.

  python3 -m core.gate check [--staged | --base REF [--head REF]] [--root DIR] [--json]

  --staged      l'index contre HEAD : le crochet pre-commit
  --head REF    base...head : le gate de la CI, le contenu d'un push
  (ni l'un ni l'autre) la base contre le worktree : un contrôle à la main
"""

EPILOG = """\
Sorties : 0 rien de bloquant · 1 refus · 2 erreur interne. La CI et le
crochet traitent le 2 en échec ouvert : un harnais cassé se signale, il ne
bloque personne — c'est sa doctrine, pas une tolérance.
"""


def main(argv=None):
    p = cli_core.Analyseur(prog="doctrine-gate", description=USAGE, epilog=EPILOG,
                           formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd")
    c = sub.add_parser("check", help="contrôler un diff contre la doctrine")
    c.add_argument("--staged", action="store_true", help="l'index contre HEAD (pre-commit)")
    c.add_argument("--base", default=None, help="réf de comparaison (défaut : origin/main)")
    c.add_argument("--head", default=None, help="réf de tête (CI) ; absent = worktree")
    c.add_argument("--root", default=None, help="la racine de l'instance")
    c.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    if args.cmd != "check":
        p.print_help()
        return 0
    try:
        root = Path(args.root or config.racine()).resolve()
        try:
            kpi_glob = config.charger(root)["kpi_glob"]
        except config.ConfigError as e:
            print("doctrine-gate : %s — les contrôles KPI lisent le défaut" % e, file=sys.stderr)
            kpi_glob = config.DEFAUTS["kpi_glob"]
        # Le CONTENU jugé est celui du moment : l'index en --staged (ce qui
        # entre dans le commit, ni plus ni moins), le commit de tête en CI,
        # le disque sinon. Lire le disque en --staged jugeait un fichier qui
        # n'est pas celui du commit — dans les deux sens.
        def du_disque(path):
            try:
                return (root / path).read_text(encoding="utf-8")
            except (OSError, ValueError):
                return None

        if args.staged:
            base, mode = gitdiff.head_or_empty(root), "staged"
            changed = gitdiff.staged_files(root)
            added = lambda path: gitdiff.staged_added_lines(root, path)  # noqa: E731
            contenu = lambda path: gitdiff.content_at(root, "", path)  # noqa: E731
        else:
            base = gitdiff.resolve_base(root, args.base)
            mode = ("push %s...%s" % (base, args.head)) if args.head else "worktree"
            changed = gitdiff.changed_files(root, base, args.head)
            added = lambda path: gitdiff.added_lines(root, base, path, args.head)  # noqa: E731
            contenu = ((lambda path: gitdiff.content_at(root, args.head, path))
                       if args.head else du_disque)
        ctx = {"root": root, "base": base, "mode": mode, "changed": changed,
               "kpi_glob": kpi_glob, "added_lines": added, "contenu": contenu}
        findings = checks.run_all(ctx)
        print(report.to_json(findings, base, mode) if args.json
              else report.render(findings, base, mode))
        return 1 if any(f["level"] == "block" for f in findings) else 0
    except Exception as e:  # noqa: BLE001 — erreur interne ≠ refus : échec OUVERT
        print("doctrine-gate : erreur interne — %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
