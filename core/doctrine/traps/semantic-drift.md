# Conventions implicites et dérive de sens

**Famille :** `semantic-drift` · **Portée :** transactions et mesures (montants, prix, quantités, dates) et référentiels/dimensions — toute série longue et toute analyse historique par dimension

## Le piège

Une valeur n'a pas de sens sans ses conventions, rarement documentées : taxe (TTC ou HT, parfois mélangés selon l'origine de la ligne), signe des avoirs et remboursements, devise et date du taux de conversion, fuseau de découpage des journées, et laquelle des dates candidates fait foi (événement, saisie, facturation, valeur). Pire, le sens dérive dans le temps : colonne recyclée pour un autre usage, règle de calcul refondue à une migration, référentiel modifié en place qui réécrit rétroactivement l'histoire — quand une entité change de segment, tout son passé change avec elle. Toute série qui traverse une bascule compare des grandeurs hétérogènes, et le point de rupture ressemble à s'y méprendre à un événement métier.

## Les symptômes

- une marche d'escalier dans une moyenne par ailleurs stable, qui coïncide avec un déploiement ou un changement de logiciel
- une réconciliation qui tombe juste avant une date et faux après, ou des montants négatifs jamais mentionnés dans les specs
- des écarts systématiques sur les lignes proches de minuit ou de fin de mois, qui bougent aux changements d'heure
- des chiffres historiques par segment qui changent d'une exécution à l'autre sans nouvelle donnée

## Le test générique

> Les `{paramètres}` se lient aux tables et colonnes de l'instance dans
> sa doctrine locale ; le test devient exécutable à l'instanciation.

(1) Suivi de rupture : SELECT {periode}, AVG({montant}) (ou la part de chaque modalité de {colonne}) FROM {table} GROUP BY 1 — échec si un saut > {seuil} % entre périodes adjacentes n'est pas expliqué et daté ; toute conversion (unité, devise, taxe) s'applique UNE fois dans la couche modélisée ; (2) cartographie type × signe : SELECT {type_ligne}, sign({montant}), count(*), sum({montant}) GROUP BY 1, 2 — échec si une combinaison non documentée pèse > {seuil} % du total ; (3) dates : documenter la colonne de date et le fuseau retenus par KPI, et comparer un total quotidien découpé en UTC vs en fuseau métier — écart > {seuil} % à expliquer ; (4) référentiels : snapshoter périodiquement {table_ref} et diff — échec si un attribut de dimension utilisé par un KPI historique change pour > {seuil} % des entités sans que le KPI soit historisé (SCD) ou documenté « à référentiel courant ».

## Dans d'autres secteurs

- e-commerce : la bascule TTC vers HT au changement de solution de facturation, et le pic de 23 h du Black Friday basculé au samedi en UTC
- groupe international : les factures en devises locales sommées sans conversion rendent les revenus incomparables
- santé : la réorganisation des pôles réattribue rétroactivement les séjours passés aux nouveaux services
