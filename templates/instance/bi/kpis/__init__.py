"""Le point d'entrée de CALIBRATION — `compute_for_calibration(key, params)`.

Le châssis (`core/calibration_core.py`, managé) rejoue chaque nuit les
chiffres de `calibration.json` et compare à la tolérance ; il ne sait rien
de ce dépôt. Il résout la chaîne `"compute"` de `calibration.json`
(`"bi.kpis:compute_for_calibration"`) et attend un NOMBRE par clé.

Trois règles rendent le rejeu honnête :

1. **Les définitions ne sont pas recopiées ici.** Chaque mesure appelle la
   fonction du module KPI qui porte la définition : si la définition
   change, le rejeu le voit — c'est le changement qu'on veut détecter.
   Une carte qui suit la période (`@periode_core.periodique`) se rejoue
   par `periode_core.valeur_sur(<la carte>, get_ctx(), params)` : le
   calcul de la CARTE elle-même, sur les bornes de la calibration.
2. **Tout est borné à DATE FIGÉE** (`{"month": "AAAA-MM"}`,
   `{"debut": "AAAA-MM", "fin": "AAAA-MM"}`), jamais au cutoff courant :
   une fenêtre glissante ferait « dériver » un chiffre qui n'a pas bougé.
3. **Un nombre, jamais un payload.**

En démonstration, `calibration.json` ne porte AUCUN chiffre (`"kpis": []`) :
des valeurs inventées ne se réconcilient avec rien. Une instance neuve
n'en porte pas davantage : la calibration vient après l'installation.
L'agent inscrit alors ici les mesures réconciliées par deux chemins
indépendants, et leur valeur attendue dans `calibration.json` avec sa date
et sa tolérance.
"""
from bi.db import get_ctx
from bi.kpis import exemple
from core import periode_core

# clé de calibration.json → fonction(params) → nombre. ADAPTER après
# l'installation, à la calibration.
MESURES = {
    "activite_mois": lambda params: periode_core.valeur_sur(exemple.KPI_ACTIVITE, get_ctx(), params),
}


def compute_for_calibration(key, params):
    """Le nombre que rejoue `calibration.json` pour `key`. Une clé inconnue
    lève : une calibration qui ne sait plus se calculer n'est plus un test."""
    fn = MESURES.get(key)
    if fn is None:
        raise KeyError("mesure de calibration inconnue : %s (déclarées : %s)"
                       % (key, ", ".join(sorted(MESURES)) or "aucune"))
    return float(fn(params or {}))
