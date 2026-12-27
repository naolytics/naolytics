# Couverture des sources, migrations et déversements

**Famille :** `coverage-and-backfill` · **Portée :** toutes les tables répliquées ou historisées : sources d'événements, entités anciennes, référentiels provisionnés en masse, colonnes ajoutées en cours de vie

## Le piège

Chaque source a une date de naissance, des trous (intégration coupée, capteur en panne, tâche planifiée morte) et souvent des événements de reprise : migration qui crée des milliers d'enregistrements le même jour avec la date de création écrasée, backfill estampillé d'un bloc, historique coupé en deux systèmes aux conventions différentes. Le mois du déversement ressemble à un pic d'activité, la cohorte d'import est un monstre artificiel à l'ancienneté fausse, et le trou de collecte ressemble à un effondrement du métier. Conclure avant la date de naissance d'une source, c'est mesurer son absence, pas le phénomène.

## Les symptômes

- un jour ou un mois qui porte plusieurs fois le volume normal, des créations concentrées sur un à trois jours
- un « effondrement » ou une « explosion » qui coïncide exactement avec une mise en service, une migration ou une panne
- ancienneté moyenne incohérente avec l'histoire connue de l'entreprise, ou des plages d'identifiants qui sautent
- des ruptures de remplissage de colonnes à une même date sur plusieurs tables

## Le test générique

> Les `{paramètres}` se lient aux tables et colonnes de l'instance dans
> sa doctrine locale ; le test devient exécutable à l'instanciation.

Tenir un catalogue par source : {date_debut_fiable, trous_connus, evenements_de_reprise, bascules}. Contrôle systématique avant analyse : SELECT {periode}, count(*) FROM {source} GROUP BY 1 ORDER BY 1 — échec si un pic > {k} × la BASE ATTENDUE ou un creux < {seuil} % de celle-ci n'est pas documenté, la base attendue étant la médiane des périodes HOMOLOGUES (même période des {n} années précédentes, ou médiane glissante à saisonnalité comparable) dès que la source a une saisonnalité connue, la médiane simple sinon. Les analyses de cohortes excluent ou re-datent les populations importées (via la date d'origine quand elle est récupérable) ; toute fenêtre qui commence avant {date_debut_fiable} est refusée ou tronquée explicitement.

## Dans d'autres secteurs

- banque : le portefeuille repris lors d'une fusion rend tous les clients « clients depuis » le jour de la bascule
- retail : les compteurs de passage en panne un trimestre — fréquentation « en chute » alors que les ventes tiennent
- SaaS : l'import initial dans un CRM date tous les contacts du jour du branchement, créant une cohorte monstrueuse
