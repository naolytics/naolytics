# Les mêmes faits comptés plusieurs fois

**Famille :** `double-counting` · **Portée :** toutes les requêtes multi-tables (faits joints aux paiements, livraisons, versions, historiques) et tous les tableaux de synthèse agrégeant plusieurs indicateurs

## Le piège

Trois mécanismes produisent le même mensonge. Le mécanisme SQL : joindre deux tables de grains différents démultiplie les lignes — une facture jointe à ses trois paiements pèse trois fois dans la somme, et le résultat reste plausible, juste trop grand ; les relations 1-N cachées (versions, tentatives, historiques de statut) sont les pires car le gonflement est partiel. Le mécanisme indicateur : deux chiffres construits séparément mesurent la même réalité — listes d'alerte qui se recouvrent, « risque annualisé » qui n'est que la baisse constatée multipliée, projeté additionné à du constaté, écart d'une année reconduit sur la suivante quand le choc qui le creusait, résorbé, pèse déjà sur le niveau courant — et leur addition raconte deux ou trois fois la même perte à un décideur. Le mécanisme ingestion : le même fait inséré plusieurs fois par la chaîne de collecte — relance de webhook, livraison at-least-once, batch ETL rejoué — crée des doublons exacts que la source ne connaît pas.

## Les symptômes

- un total qui augmente quand on ajoute une jointure censée n'apporter qu'un attribut, ou count(*) != count(DISTINCT {cle}) après jointure
- l'usage réflexe de DISTINCT ou GROUP BY « pour nettoyer » sans comprendre pourquoi
- la somme de plusieurs « pertes » dépasse la perte totale possible
- un rapport suspicieusement rond (exactement ×2, ×12) entre deux indicateurs présentés côte à côte

## Le test générique

> Les `{paramètres}` se lient aux tables et colonnes de l'instance dans
> sa doctrine locale ; le test devient exécutable à l'instanciation.

(1) Pour chaque requête KPI multi-tables : assert count(*) = count(DISTINCT {cle_grain}) sur le résultat, et comparer l'agrégat après jointure au même agrégat calculé sur la table de faits seule (écart < tolérance) ; (2) pour toute paire d'indicateurs susceptibles d'être additionnés : SELECT count(*) FROM {pop_A} JOIN {pop_B} USING ({entite_id}) — publier soit l'union dédupliquée, soit chaque chiffre accompagné de son recouvrement ; (3) interdire structurellement l'addition « constaté + projeté » dans un même total, et vérifier qu'un indicateur « en risque » exclut ce qui est déjà compté comme perdu ; une projection d'une année sur l'autre se décompose en effet restant des flux datés passés et flux à venir sous une hypothèse écrite — celle qui reconduit un écart annuel sans cette décomposition est refusée ; (4) après chaque synchro, unicité de la clé naturelle par table de faits — SELECT {cle_naturelle}, count(*) FROM {table_de_faits} GROUP BY 1 HAVING count(*) > 1 → 0 ligne, sinon dédupliquer dans la couche modélisée ET corriger le connecteur

## Dans d'autres secteurs

- e-commerce : la commande jointe à ses colis multi-envois compte double dans le CA par transporteur
- banque : un encours à risque compté dans deux systèmes d'alerte puis sommé dans la synthèse
- santé : le séjour joint à ses actes multiplie les journées d'hospitalisation dans le taux d'occupation
