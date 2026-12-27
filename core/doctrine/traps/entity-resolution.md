# Une entité réelle, plusieurs enregistrements

**Famille :** `entity-resolution` · **Portée :** entités (clients, comptes, patients, fournisseurs) et toutes les analyses de cycle de vie : churn, acquisition, cohortes, fréquence, LTV

## Le piège

Le même acteur réel existe souvent sous plusieurs identifiants : compte recréé au lieu de réactivé, doublons de saisie, fiches CRM multiples, fusions jamais faites. Chaque succession fabrique un faux churn ET une fausse acquisition — la valeur est transférée, pas perdue — et chaque doublon compte la même valeur plusieurs fois dans tout KPI par entité. Le lien de filiation (previous_id, merged_into, parent_id) n'est rempli que partiellement ; le reste se retrouve par les clés fonctionnelles (email, téléphone, identifiant légal). L'unité d'analyse est l'entité résolue, jamais l'enregistrement, et la déduplication vit dans la couche modélisée — pas dans chaque requête.

## Les symptômes

- churn et acquisition anormalement élevés, symétriques et corrélés dans le temps
- des clés fonctionnelles (email, téléphone, identifiant légal) partagées par plusieurs identifiants
- une colonne de filiation présente dans le schéma mais absente des requêtes, remplie partiellement
- des « nouveaux » clients au comportement de clients mûrs, dont l'activité démarre exactement quand un ancien s'arrête

## Le test générique

> Les `{paramètres}` se lient aux tables et colonnes de l'instance dans
> sa doctrine locale ; le test devient exécutable à l'instanciation.

(1) Doublons : SELECT {cle_fonctionnelle_normalisee}, count(DISTINCT {id}) FROM {table_entites} GROUP BY 1 HAVING count(DISTINCT {id}) > 1 — la clé est NORMALISÉE avant comparaison (minuscules, espaces et ponctuation retirés, canonicalisation documentée pour les noms, ex. phonétique) ; ce comptage exact est une BORNE BASSE du taux de doublons : tout rapprochement flou (distance d'édition, règles métier) vit dans la couche modélisée avec son taux de faux positifs mesuré — échec si le taux de clés multi-identifiants dépasse {seuil} % sans déduplication dans la couche modélisée ; (2) successions : SELECT count(*) FROM {churn_calcule} c JOIN {liens_succession} s ON c.{entite_id} = s.{ancien_id} → doit rendre 0 (aucun prédécesseur remplacé compté comme perdu) ; (3) pour tout agrégat par entité : comparer count(DISTINCT {enregistrement}) et count(DISTINCT {entite_resolue}) — un écart significatif impose la déduplication explicite avant publication. Mesurer aussi le taux de remplissage du champ de filiation officiel avant de s'y fier seul.

## Dans d'autres secteurs

- télécoms : la résiliation-réabonnement comptée à la fois en churn et en conquête
- santé : le même patient enregistré sous deux orthographes double son parcours de soins dans la file active
- e-commerce : l'achat en invité puis la création de compte, comptés comme deux clients — et les cartes de fidélité multiples d'un même foyer
