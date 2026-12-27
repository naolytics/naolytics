# Le fait et sa trace divergent dans le temps

**Famille :** `recording-lag` · **Portée :** événements et cycle de vie — tout indicateur daté : churn, résiliations, clôtures, changements de statut, transactions saisies a posteriori

## Le piège

La date enregistrée peut différer de la date du phénomène étudié : la clôture administrative suit l'arrêt d'usage, la saisie arrive en retard, certains enregistrements sont antidatés ou post-datés. Dater un phénomène sur une autre étape de son cycle décale le signal et peut rendre les périodes récentes faussement bonnes. La date de référence dépend de la question métier : dernière activité, fin contractuelle, fin de facturation et traitement administratif décrivent des événements distincts. Le métier confirme la notion visée ; l'agent documente la date retenue, sa source et, si elle est inférée, son statut de proxy. La dernière activité ne démontre pas à elle seule une résiliation.

## Les symptômes

- amélioration apparente systématique des périodes récentes, révisée à la hausse à chaque rafraîchissement
- distribution du délai date_du_fait → date_de_saisie à longue queue, ou qui dérive dans le temps
- sorties concentrées par vagues de « ménage » administratif par lots
- le taux d'attrition remonte rétroactivement à chaque recalcul

## Le test générique

> Les `{paramètres}` se lient aux tables et colonnes de l'instance dans
> sa doctrine locale ; le test devient exécutable à l'instanciation.

Définir {phenomene}, {date_fait} et {date_saisie} avec le métier avant de mesurer le lag. Utiliser une date observée du phénomène lorsqu'elle existe ; sinon documenter le proxy et ses limites, sans le renommer en événement certain. Mesurer par mois de fait : SELECT {mois_du_fait}, percentile_cont(0.5) WITHIN GROUP (ORDER BY {date_saisie} - {date_fait}), percentile_cont(0.9) WITHIN GROUP (ORDER BY {date_saisie} - {date_fait}) FROM {table} GROUP BY 1. Échec si le KPI substitue une date à une autre sans convention explicite ou ignore un retard matériel supérieur à {seuil}. Publier le bord droit avec une zone provisoire adaptée au lag mesuré ; le p90 est un repère à justifier selon le niveau de complétude attendu, pas une garantie. Examiner les dates futures ({date_fait} > {date_saisie} + {seuil}) : elles peuvent être des événements planifiés légitimes ou une anomalie.

## Dans d'autres secteurs

- assurance : les sinistres déclarés des mois après le fait — les triangles de développement existent précisément pour ça
- santé : le codage des séjours en retard fait « chuter » l'activité récente
- télécoms : les résiliations traitées par lots trimestriels, comptées à la date de traitement alors que le KPI vise leur date d'effet contractuelle
