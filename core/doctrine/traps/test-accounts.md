# Comptes de test et enregistrements internes

**Famille :** `test-accounts` · **Portée :** entités (clients, comptes, utilisateurs) — et par ricochet toutes les tables de faits qui les référencent

## Le piège

Toute base de production contient des entités qui ne représentent aucun client réel : comptes de test, démos, comptes créés par les équipes internes, comptes techniques. Les plus piégeux portent le même statut « actif » que les vrais clients et traversent tous les filtres standards ; non exclus, ils gonflent les effectifs, polluent les cohortes et déforment moyennes et classements. L'exclusion doit être factorisée en un périmètre unique (liste canonique d'identifiants + flag), réutilisé partout — jamais recopiée à la main dans chaque requête, sous peine de divergence silencieuse.

## Les symptômes

- entité au nom improbable (« test », « demo », caractères répétés) ou à email du domaine interne dans un top volume ou montant
- compte « actif » sans facturation ni usage réaliste, ou pics d'activité corrélés aux déploiements plutôt qu'au métier
- écart inexpliqué entre le comptage BI et le chiffre que le métier connaît par cœur
- montants aberrants concentrés sur une poignée d'identifiants

## Le test générique

> Les `{paramètres}` se lient aux tables et colonnes de l'instance dans
> sa doctrine locale ; le test devient exécutable à l'instanciation.

Maintenir une liste canonique d'exclusion ({table_exclusions} : id + motif). Trois contrôles : (1) SELECT count(*) FROM {table_de_faits} f JOIN {table_exclusions} e ON f.{entite_id} = e.id → doit rendre 0 dans toute table que lisent les KPI ; (2) détection des nouveaux : SELECT count(*) FROM {table_entites} WHERE {predicat_actif} AND ({predicats_detection}) AND {id} NOT IN (SELECT id FROM {table_exclusions}) → 0, sinon qualifier et lister — {predicats_detection} se paramètre par domaine : email du domaine interne et motifs de nom (regex portable) quand ils existent, mais aussi créateur ou compte interne à l'origine de l'enregistrement, environnement ou canal de création, plages d'identifiants réservées ; un domaine sans détecteur applicable le consigne explicitement au catalogue d'exclusions ; (3) lint : tout agrégat passe par la définition du périmètre factorisée une fois, dans une table que tous les KPI lisent, jamais par une liste d'ids en dur.

## Dans d'autres secteurs

- e-commerce : les commandes de test de la passerelle de paiement, rejouées chaque nuit, gonflent le nombre de commandes quotidiennes
- santé : les patients fictifs créés pour former le personnel entrent dans les statistiques d'admissions
- banque : les comptes techniques de compensation et les comptes de recette du support inclus dans l'encours moyen
