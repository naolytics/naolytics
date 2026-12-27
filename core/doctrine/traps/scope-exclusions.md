# Le périmètre transactionnel non factorisé

**Famille :** `scope-exclusions` · **Portée :** transactions (factures, commandes, paiements, écritures, mouvements) et toute table à suppression logique

## Le piège

Les tables de transactions mêlent le flux réel et des lignes qui n'en sont pas : annulées, brouillons, régularisations, contre-passations, transferts internes, écritures d'ajustement générées par lots — et les suppressions logiques (flag « supprimé » que l'application filtre partout, silencieusement, sans que le schéma le dise). Chaque agrégat qui oublie une exclusion sur-compte ; chaque requête qui recopie les exclusions à la main finit par diverger des autres. La règle : une définition unique du périmètre standard, factorisée une fois, dans une table que tous les KPI lisent, et réconciliée périodiquement avec la comptabilité.

## Les symptômes

- les totaux du BI dépassent ceux de l'application ou de la comptabilité, et l'écart disparaît quand on ajoute un WHERE sur un flag
- des colonnes deleted_at / archived / is_deleted partiellement remplies mais absentes des requêtes KPI
- des paires de lignes qui s'annulent (même montant en positif et négatif à la même date), des catégories au libellé opaque qui pèsent lourd certains mois
- deux rapports censés identiques qui divergent

## Le test générique

> Les `{paramètres}` se lient aux tables et colonnes de l'instance dans
> sa doctrine locale ; le test devient exécutable à l'instanciation.

(1) Inventaire : lister les colonnes matchant (is_delet%, deleted%, archived%, cancelled%, disabled%) sur chaque table utilisée par un KPI — échec si un flag porte > 0 lignes marquées et n'est pas référencé par la requête ; (2) cartographie : SELECT {categorie_ou_type}, count(*), sum({montant}) FROM {transactions} GROUP BY 1 ORDER BY abs(sum({montant})) DESC — échec si une catégorie pesant > {seuil} % du total n'a pas de définition consignée (activité réelle vs écriture technique) ; (3) réconciliation : SUM({montant}) WHERE {perimetre_standard} AND {periode_close} reproduit le chiffre comptable à tolérance documentée près ; (4) lint : aucune requête ne réécrit les exclusions à la main.

## Dans d'autres secteurs

- e-commerce : commandes annulées et paniers soft-deleted gonflent le chiffre d'affaires de plusieurs points
- retail : les transferts inter-magasins comptés comme ventes gonflent le CA de chaque magasin
- santé : les actes annulés puis refacturés comptés deux fois dans l'activité
