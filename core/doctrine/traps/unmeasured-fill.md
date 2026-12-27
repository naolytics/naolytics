# Le remplissage se mesure avant la confiance

**Famille :** `unmeasured-fill` · **Portée :** toutes les colonnes — champs saisis à la main, propriétés d'API, clés étrangères optionnelles, attributs de segmentation (canal, origine, catégorie)

## Le piège

Une colonne déclarée dans un schéma n'est pas une colonne peuplée : remplie à 12 %, remplie seulement depuis une refonte, ou remplie d'une valeur par défaut qui ressemble à une vraie donnée (0, chaîne vide, date sentinelle en 1970). Le remplissage a une histoire — vide, puis texte libre à dix graphies, puis énumération propre — et se mesure sur la population CONCERNÉE et PAR PÉRIODE, faute de quoi on écarte le meilleur champ disponible ou on segmente sur du bruit. Les agrégats avalent tout sans broncher : un 0 par défaut écrase une moyenne, une date sentinelle crée une cohorte fantôme, un NULL exclu par un WHERE ou un JOIN fait fondre un dénominateur en silence.

## Les symptômes

- deux colonnes de sens voisin avec un remplissage d'écart ×10, ou une clé étrangère qui rétrécit fortement la population jointe sans raison métier
- un pic d'entités « créées » à une date sentinelle (1970, 1900) ou des moyennes tirées par des zéros suspects
- des segments qui apparaissent ou disparaissent à une date de refonte, la même valeur métier sous plusieurs graphies
- un champ rempli à 100 % mais dominé par une seule valeur non informative

## Le test générique

> Les `{paramètres}` se lient aux tables et colonnes de l'instance dans
> sa doctrine locale ; le test devient exécutable à l'instanciation.

Avant tout usage analytique : SELECT {periode}, count(*), count({colonne}) AS remplis, count(DISTINCT {colonne}) AS valeurs, sum(CASE WHEN {colonne} IN ({valeurs_sentinelles}) THEN 1 ELSE 0 END) AS sentinelles FROM {table} WHERE {population_concernee} GROUP BY 1 — échec si le taux de remplissage réel (hors NULL et sentinelles) est < {seuil} % sur la période visée sans traitement documenté des manquants, ou si une sentinelle entre dans un agrégat (min de date, moyenne de montant). Trancher entre deux colonnes candidates par leur remplissage mesuré, jamais par leur nom ; toute segmentation passe par une table de normalisation et se borne aux époques fiables ; avant de fonder un calcul sur une clé étrangère, mesurer sa part de remplissage et l'écart avec la méthode alternative.

## Dans d'autres secteurs

- SaaS : le champ « source d'acquisition » rempli à 15 % fait conclure que 85 % du trafic est « direct »
- logistique : les poids à 0 kg par défaut effondrent le poids moyen par expédition et les coûts estimés
- retail : les dates de naissance au 01/01/1900 créent un segment senior fantôme dans l'analyse par âge
