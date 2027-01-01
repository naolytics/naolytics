"""Le registre des KPI de {{ENTREPRISE}} — des DÉCLARATIONS, aucune logique.

La logique vit dans `core/registry_core.py` (managé) : il charge les
modules, applique le placement que chaque module déclare (`PLACEMENT`), et
VÉRIFIE que la déclaration et le code disent la même chose — une clé sans
placement, un onglet sans carte, un onglet qu'aucune entrée ne cite (il
serait invisible, sans erreur) sortent en `load_errors`, affichés au
cockpit. Ce fichier ne porte que la navigation.

- `TABS` : les onglets, `(clé, libellé)`, dans l'ordre de la navigation —
  ou `(clé, libellé, question)` quand un onglet a sa PROPRE question :
  l'en-tête de sa page la montre à la place de celle de sa porte (une porte
  qui mène à plusieurs onglets ne fait plus répéter la même à chacun).
- `MODULES` : les modules KPI, en noms pointés — on ajoute, on ne réordonne
  pas.
- `PORTES` : les entrées de premier niveau, à l'image de l'organisation
  — une par unité (business unit, direction), ses onglets par équipe ou par
  périmètre, jamais au nom d'une personne —, `(clé, libellé, question,
  [onglets])` ; six au plus, regroupées
  au-delà. La question est celle de qui dirige l'unité ; une question de la
  direction, mot pour mot, va à l'onglet de l'unité qu'elle concerne. Un
  cinquième élément, facultatif, range la porte sous un titre du menu
  (« Pilotage », « Activités ») : six portes par titre, quatre titres au plus.
- `OUTILS` : ce qui décrit l'instrument (fiabilité des données, santé de
  la synchro) plutôt que l'activité ; rangés dans le menu du compte.
- `VARIANTES`, `COULOIRS`, `TAB_NOTES` : facultatifs. Un couloir borne la
  valeur attendue d'un KPI (`{"min", "max", "source"}`) — une calibration
  datée, jamais une intuition.

Ce que l'agent change : à l'étape 2 de l'installation, l'onglet, le module
et la porte d'exemple ci-dessous sortent (`TABS`, `MODULES`, `PORTES`
vides) — ils lisent la démonstration, et le cockpit naît en ligne, sur
l'entrepôt ; à l'étape 4, l'onglet du premier tableau, ses modules et sa
porte ; après l'installation, quand le cockpit s'ouvre aux équipes, une
porte par unité de l'organisation. L'onglet et la question ci-dessous sont
un exemple générique.
"""
from core import registry_core

TABS = [
    ("activite", "L'activité"),
]

MODULES = [
    "bi.kpis.exemple",
]

PORTES = [
    ("activite", "L'activité", "Comment évolue l'activité, mois après mois ?", ["activite"]),
]

OUTILS = []

VARIANTES = []

COULOIRS = {}

TAB_NOTES = {}


def charger():
    """→ `(kpis, erreurs, notes, portes, outils)`, le quintuplet du châssis."""
    return registry_core.charger(MODULES, tabs=TABS, portes=PORTES, outils=OUTILS,
                                 tab_notes=TAB_NOTES)


def load_kpis():
    """→ `(kpis, erreurs, notes)` : la forme que le MCP (`core/mcp_core.py`),
    le serveur et le pré-calcul consomment."""
    kpis, erreurs, notes, _, _ = charger()
    return kpis, erreurs, notes
