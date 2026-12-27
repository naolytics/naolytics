"""L'analyseur des commandes du core : une option s'écrit en entier.

Les droits de Claude (`.claude/settings.json`) se lisent sur le texte de la
commande : ce qu'ils lisent est ce qui s'exécute.
"""
import argparse


class Analyseur(argparse.ArgumentParser):
    """`argparse.ArgumentParser`, sans abréviation. Les sous-commandes la
    reprennent : `add_subparsers` crée les siennes de la même classe."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)
