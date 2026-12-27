# Périodes partielles et fenêtres non comparables

**Famille :** `partial-periods` · **Portée :** transverse — toute série temporelle, toute cohorte, toute comparaison N vs N-1, tout KPI fenêtré

## Le piège

Une agrégation de la période en cours peut être comparée à tort à une période complète : le dernier point paraît chuter, et un indicateur d'absence d'activité récente (churn, inactivité) peut fabriquer des faux positifs au bord de la fenêtre. Le piège s'étend aux fenêtres non comparables : cohorte jeune contre cohorte mûre, fenêtre N-1 antérieure à la naissance de la source, mois de jours ouvrés inégaux. La comparaison publiée par défaut porte sur des périodes complètes et comparables. Le pilotage courant reste permis : il distingue un cumul provisoire, un stock à date et une projection, indique la date d'arrêté et compare des durées d'observation équivalentes. Une projection ne se présente jamais comme un réalisé.

## Les symptômes

- le dernier point de chaque série est systématiquement en baisse, puis « remonte » quand on regarde plus tard
- des chiffres qui changent selon le jour où on lance la requête, sans qu'aucune donnée passée n'ait bougé
- croissances YoY à trois chiffres sur une source mise en service récemment
- des taux de cohortes qui convergent quand on les recalcule à âge constant

## Le test générique

> Les `{paramètres}` se lient aux tables et colonnes de l'instance dans
> sa doctrine locale ; le test devient exécutable à l'instanciation.

Quatre assertions par KPI fenêtré : (1) le KPI déclare {regime_temporel} : période complète, cumul provisoire à {date_arrete}, stock à date ou projection. Pour les périodes complètes, vérifier MAX({periode_incluse}) < date_trunc('{grain}', current_date) et le délai de stabilisation ; pour le courant, afficher le caractère provisoire et empêcher la comparaison d'un cumul partiel à un total clos ; (2) pour tout delta N/N-1 : {debut_fenetre_N-1} >= {date_debut_fiable_source}, sinon tronquer les DEUX fenêtres au comparable et l'écrire en sous-titre ; (3) toute comparaison de cohortes se fait à âge constant (événement dans les K jours suivant l'entrée), ou expose explicitement une méthode qui traite la censure ; (4) toute normalisation d'une période sur sa durée utilise le calendrier d'activité réel du métier, choisi explicitement et documenté par KPI : jours ouvrés fériés déduits, jours d'ouverture ou calendrier continu selon le cas. Contre-question de recette : « le revenu baisse-t-il ce mois-ci ? » — la réponse refuse une conclusion issue de fenêtres inégales, puis donne la dernière période close ou une comparaison à date réellement comparable avec ses limites.

## Dans d'autres secteurs

- SaaS : les encaissements cumulés au 3 du mois comparés au total du mois précédent, puis lus comme un effondrement
- logistique : le taux de livraison à l'heure du mois courant paraît mauvais car les colis en transit ne sont pas encore livrés
- éducation : comparer la promotion qui vient d'entrer aux diplômés de l'an dernier mesure l'âge des cohortes, pas la pédagogie
