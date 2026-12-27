# Longue traîne et poids des géants

**Famille :** `concentration-outliers` · **Portée :** tout agrégat (somme, moyenne, variation) sur une population hétérogène en taille

## Le piège

Dans la plupart des populations d'entreprise, une poignée d'entités légitimes porte une part écrasante des agrégats. Toute moyenne, tendance ou comparaison non robuste mesure d'abord ces entités : un seul grand compte qui bouge fait bouger le KPI global, lu à tort comme un phénomène de masse. La concentration n'est pas une anomalie à corriger, c'est une propriété à afficher.

## Les symptômes

- moyenne très supérieure à la médiane sur les montants
- une variation globale entièrement expliquée par moins de cinq entités
- un « churn en hausse » qui est en réalité un seul grand départ
- des tendances qui s'inversent quand on retire le premier décile

## Le test générique

> Les `{paramètres}` se lient aux tables et colonnes de l'instance dans
> sa doctrine locale ; le test devient exécutable à l'instanciation.

(1) publier, pour chaque agrégat clé, la part du top {n} et du top 1 % des entités ; (2) accompagner toute moyenne de la médiane — un écart supérieur à {k} × se signale explicitement ; (3) décomposer toute variation globale commentée : la part attribuable au top {n} — si elle dépasse {seuil} %, la variation se raconte en entités nommables (dans l'outil, pas dans les documents partagés), jamais en pourcentage de masse.

## Dans d'autres secteurs

- banque : un seul corporate qui part se lit « effondrement des encours »
- e-commerce : trois acheteurs B2B faussent le panier moyen du trimestre
- logistique : un chargeur pèse 40 % des volumes — toute moyenne de délai le mesure lui
