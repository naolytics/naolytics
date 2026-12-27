# La démonstration

La démonstration n'est pas une étape de l'installation : celle-ci se fait
en ligne, sur les vraies données, et rien n'y tourne sur le poste. Une
démonstration se construit à part, pour montrer le cockpit à une
entreprise qui n'a encore rien branché. Le cockpit lit alors une base de
démonstration : `demo/demo.sqlite`, construite par `demo/construire.py`
(`.doctrine.json` : `"demo": true`, `"meta_db": "main"`) — dans le
vocabulaire de l'entreprise, à son échelle, avec les questions que sa
direction se pose.

Une instance neuve naît avec ces réglages (`"demo": true`), sans que rien
ne se serve : la mise en ligne (étape 2 de l'installation) les remplace
dès que l'entrepôt existe.

## La règle

- **Tout y est inventé, et le reste.** Aucune donnée réelle n'entre ici,
  même partielle, même « pour que ce soit plus parlant » : pas un export,
  pas un nom de client, pas un chiffre recopié d'un document. Une valeur
  plausible se construit ; elle ne se prélève pas.
- **Rien n'est présenté comme vrai.** Le cockpit marque chaque carte
  « Exemple » et la barre dit « Démonstration · chiffres inventés ». Un
  chiffre de démonstration ne se cite pas hors du cockpit.
- **La base ne se versionne pas** (`demo/*.sqlite` est ignoré par git) :
  elle se reconstruit, à l'identique, par `python3 demo/construire.py`.
  Le script, lui, se versionne — il est la définition de la démonstration.
- **La démonstration disparaît quand l'entrepôt existe** (étape 2 de
  l'installation) : `.doctrine.json` passe à `"demo": false` avec la base
  méta de l'entrepôt, l'onglet et le module d'exemple sortent du registre
  (`TABS`, `MODULES`, `PORTES` de `bi/registry.py`, vides), et ce dossier
  peut être supprimé. Le premier onglet vient du premier tableau
  (étape 4), dont les KPI désignent les vraies tables. Un chiffre inventé
  ne côtoie jamais un vrai : une instance en service ne repasse pas en
  démonstration.

## Ce que l'agent en fait

Pour une démonstration, après l'échange sur l'activité de l'entreprise, il
réécrit `demo/construire.py` : les tables que les questions du cockpit
demandent, des valeurs à l'échelle de l'entreprise, ses saisons, ses mots.
Il garde
ce que le script garantit (déterminisme, reconstruction atomique en place,
clé primaire sur chaque table, dates `AAAA-MM-JJ` dans des colonnes
`DATE`), puis relance le script et le serveur.

Le SQL des KPI s'écrit en MySQL, celui de l'entrepôt : la base de
démonstration le traduit (`core/demo_core.py`, qui liste les écarts
connus — la division entière, les `Decimal`, `ONLY_FULL_GROUP_BY`).
`python3 -m core.demo_core requete "SELECT …"` essaie une requête ;
`python3 -m core.demo_core etat` dit ce que la base contient.
