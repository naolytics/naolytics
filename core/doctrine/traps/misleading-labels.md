# Noms, statuts et flags qui mentent

**Famille :** `misleading-labels` · **Portée :** référentiels, statuts, énumérations, flags de cycle de vie, et vocabulaire des indicateurs publiés

## Le piège

Le nom d'une colonne, un libellé de statut ou une valeur d'énumération peuvent différer de ce qu'on croit mesurer : flag « actif » entretenu par un mécanisme mort ou hérité, codes non documentés, valeur par défaut lue comme une catégorie réelle, ligne auto-générée en tête d'un classement, même mot porté par deux calculs différents. Le sens se confirme par la mesure, l'examen du mécanisme qui alimente le champ et l'explication du métier. Un compte habilité, un abonné facturé et un utilisateur récent peuvent tous être dits « actifs » sans désigner la même population. La divergence déclenche l'enquête ; elle ne prouve ni l'obsolescence du champ ni la supériorité automatique de l'activité observée.

## Les symptômes

- deux colonnes censées dire la même chose (un état canonique et un flag) qui divergent sur une fraction des lignes
- des valeurs de statut non documentées présentes en base, ou une modalité écrasante qui est en réalité la valeur par défaut ou auto-générée
- le décompte d'« actifs » varie fortement selon la colonne choisie
- un « produit le plus vendu » présent sur la quasi-totalité des lignes

## Le test générique

> Les `{paramètres}` se lient aux tables et colonnes de l'instance dans
> sa doctrine locale ; le test devient exécutable à l'instanciation.

(1) Pour chaque colonne de statut d'un KPI : SELECT {statut}, count(*) FROM {table} GROUP BY 1 et comparer aux valeurs documentées avec leur sens métier ; une valeur inconnue bloque l'interprétation qui dépend de son sens ; (2) concordance : pour une paire censée redondante, investiguer une divergence > {seuil} % et consigner si les notions sont distinctes, si une source est défaillante ou laquelle fait foi dans le périmètre concerné ; (3) flag vs activité : SELECT count(*) FROM {entites} e WHERE e.{flag_actif} = 1 AND NOT EXISTS (SELECT 1 FROM {table_activite} a WHERE a.{entite_id} = e.{id} AND a.{date} >= NOW() - INTERVAL {fenetre}). Au-delà de {tolerance} %, demander ce que signifie le flag et vérifier son alimentation. Le remplacer uniquement après justification et validation métier ; sinon conserver des définitions distinctes avec des noms explicites ; (4) toute publication d'un ratio nomme son assiette (brut/net, HT/TTC).

## Dans d'autres secteurs

- SaaS : un flag « actif » hérité, dont la synchronisation avec la facturation est morte depuis des mois, diverge du vrai statut d'abonnement
- retail : l'article « sac de caisse » auto-ajouté par la caisse devient le produit le plus vendu
- logistique : le statut « en litige », ni livré ni perdu, disparaît des deux taux à la fois
