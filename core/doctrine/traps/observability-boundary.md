# La frontière d'observabilité

**Famille :** `observability-boundary` · **Portée :** analyses concurrence et marché, attribution marketing, tout indicateur composé coût/revenu (CAC, ROI, payback) et toute promesse de nouveau KPI

## Le piège

Les livres d'une organisation s'arrêtent à sa frontière : un client parti chez un concurrent et un client qui a simplement cessé d'acheter laissent exactement la même trace — rien. Aucune requête ne tranchera jamais entre ces issues ; seul le terrain le peut. De même, un indicateur dont l'instrumentation amont n'existe pas (canal jamais écrit à la création, coûts jamais saisis, tracking jamais posé) est impossible PAR CONSTRUCTION — pas « pas encore calculé ». Le devoir du BI est de refuser le ratio, de le dire avant qu'on ne le promette, et de nommer l'action qui débloquerait la mesure.

## Les symptômes

- une question qui exige de distinguer deux issues laissant la même trace dans les données
- un indicateur promis dont la donnée amont est vide partout où on la cherche
- une méthode de départage qui rend le même taux dans toutes les populations (aucune puissance discriminante)
- des répartitions importées d'un outil externe impossibles à réconcilier avec la base interne

## Le test générique

> Les `{paramètres}` se lient aux tables et colonnes de l'instance dans
> sa doctrine locale ; le test devient exécutable à l'instanciation.

Avant de promettre un indicateur : tracer sa chaîne de construction jusqu'à chaque donnée amont et mesurer le remplissage de CHAQUE maillon sur la population concernée (SELECT count({maillon_amont}) FROM {table} WHERE {population}) — si un maillon est vide ou inexistant, publier « impossible par construction » accompagné de l'action de déblocage (écrire le canal d'origine à la création du lead ou du compte, fournir un fichier de coûts mensuels), jamais un proxy déguisé en mesure. Pour toute méthode de départage entre issues : vérifier sa puissance sur un groupe témoin — si elle rend le même taux partout, elle ne mesure rien.

## Dans d'autres secteurs

- retail : la part des clients perdus « partis à la concurrence », invérifiable depuis les seules ventes
- SaaS : un ROI par campagne promis alors qu'aucun paramètre de tracking n'est posé de bout en bout
- logistique : un « effet marché » affirmé sans référentiel sectoriel externe pour comparer
