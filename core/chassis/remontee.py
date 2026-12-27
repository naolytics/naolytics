"""La remontée — l'unique canal de l'instance vers le core (MANAGED par doctrine-core).

La ligne de commande, ses règles et ses sorties : `USAGE` et `EPILOG`.

Deux natures, une seule boîte de réception chez le mainteneur :

- un **piège** : une famille générique découverte ici, abstraite de ses
  noms locaux — elle protégera toutes les instances ;
- une **demande** : ce qui manque au core (le besoin, ce qui manque
  exactement, la preuve, le coût). L'agent l'envoie et continue avec un
  contournement local ; l'amélioration redescend par release.

Le mainteneur tranche et écrit lui-même le fichier du core : aucune
instance n'a de droit d'écriture sur son dépôt, le control plane non plus.
Le canal est celui de la télémétrie (`telemetry_core.transport`) : la clé
de licence en `Bearer` — la meilleure clé VALABLE de l'instance, celle du
poste ou celle que le juge du processus a lue en base méta, jamais la clé
d'une autre instance ; le control plane refuse une clé échue sur ses
canaux d'écriture. Aucun secret nouveau chez le client.

Le texte qui monte est GÉNÉRIQUE : ni le nom de la société, ni rien qui la
désigne — la trace nommée reste dans la doctrine de l'instance. Rien ici ne
cherche ces noms : c'est l'agent qui relit le titre, le texte et la source
avant l'envoi (`CLAUDE.md`, § 2). Ce module contrôle la nature et les bornes
de taille.

Chassis pur : stdlib uniquement.
"""
import argparse
import json
import sys
from pathlib import Path

from . import cli_core, db_core

USAGE = """\
La remontée : un piège générique ou une demande, envoyé au mainteneur du
core.

  python3 -m core.remontee --nature piege|demande --titre "…" (--fichier texte.md | --texte "…")
        [--source "…"] [--root DIR] [--json]
"""

EPILOG = """\
Avant l'envoi, relis le titre, le texte et la source : aucun contrôle
automatique n'y cherche le nom de la société ni ce qui la désigne, et ce que
le mainteneur en reprend dans le core devient public.

Tu montres au client le titre, le texte et la source exacts, et tu ne lances
la remontée qu'avec son oui.

Sorties : 0 transmise · 2 erreur (fichier illisible, control plane
injoignable, appel invalide).
"""

CANDIDATE_PATH = "/v1/candidate"
NATURES = ("piege", "demande")

# Bornes du corps envoyé. Refusées et non tronquées : un texte coupé en
# silence à la limite peut perdre la phrase qui en portait le sens.
TITRE_MAX = 200
TEXTE_MAX = 64 * 1024

_voisin = db_core.voisin


def _telemetry():
    mod = _voisin("telemetry_core")
    if mod is None or not hasattr(mod, "post_json"):
        return None
    return mod


# ── l'envoi ─────────────────────────────────────────────────────────────────

def envoyer(root, nature, titre, texte_md, source=None, log=None, cfg=None):
    """Fait monter une remontée : `POST /v1/candidate` `{"nature", "titre",
    "texte_md", "source"}`, sous le jeton d'instance.

    Rend le dict de la réponse (`{"id", "statut"}`) ou None — voisin absent,
    réseau, refus HTTP. Ne lève que sur un appel invalide.
    """
    log = log or (lambda m: print(m, file=sys.stderr))
    if nature not in NATURES:
        raise ValueError("nature : %s attendu" % " | ".join(NATURES))
    titre = str(titre or "").strip()
    texte_md = str(texte_md or "").strip()
    source = str(source).strip() if source else None
    if not titre:
        raise ValueError("il manque le titre de la remontée")
    if not texte_md:
        raise ValueError("il manque le texte de la remontée")
    if len(titre) > TITRE_MAX:
        raise ValueError(f"titre trop long ({len(titre)} > {TITRE_MAX} caractères)")
    if len(texte_md.encode("utf-8")) > TEXTE_MAX:
        raise ValueError(f"texte trop long (> {TEXTE_MAX} octets) — une remontée tient "
                         "en une page ; découpe-la")
    mod = _telemetry()
    if mod is None:
        log("  remontée : moteur de télémétrie absent, non transmise")
        return None
    try:
        return mod.post_json(CANDIDATE_PATH,
                             {"nature": nature, "titre": titre, "texte_md": texte_md,
                              "source": source},
                             cfg if cfg is not None else mod.transport(root),
                             log=log, label="remontée")
    except Exception as e:  # noqa: BLE001
        log(f"  remontée : envoi impossible ({type(e).__name__}: {e})")
        return None


# ── CLI ─────────────────────────────────────────────────────────────────────

def main(argv=None):
    p = cli_core.Analyseur(prog="core.remontee", description=USAGE, epilog=EPILOG,
                           formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--nature", required=True, choices=NATURES)
    p.add_argument("--titre", required=True)
    p.add_argument("--fichier", default=None, help="le fichier Markdown du texte")
    p.add_argument("--texte", default=None, help="le texte Markdown, en ligne")
    p.add_argument("--source", default=None,
                   help="d'où ça vient (référence libre, générique elle aussi)")
    p.add_argument("--root", default=None)
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    log = lambda m: print(m, file=sys.stderr)  # noqa: E731
    try:
        root = Path(args.root or db_core.racine()).resolve()
        if not root.is_dir():
            raise FileNotFoundError(f"racine introuvable : {root}")
        if bool(args.fichier) == bool(args.texte):
            raise ValueError("donne --fichier OU --texte")
        texte = (Path(args.fichier).read_text(encoding="utf-8") if args.fichier
                 else args.texte)
        reponse = envoyer(root, args.nature, args.titre, texte, source=args.source, log=log)
    except Exception as e:  # noqa: BLE001 — jamais une trace à l'exploitant
        print(f"remontée : erreur — {e}", file=sys.stderr)
        return 2
    if reponse is None:
        print("remontée : non transmise — la raison est sur les lignes ci-dessus "
              "(réseau, refus HTTP, corps non sérialisable)", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(reponse, ensure_ascii=False, indent=2))
    else:
        print(f"remontée transmise ({args.nature}) : {args.titre}"
              + (f" (n° {reponse['id']})" if reponse.get("id") is not None else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
