# Faits en cours et états non terminaux

**Famille :** `in-flight-records` · **Portée :** toute table transactionnelle à machine d'états (commandes, dossiers, paiements, sinistres, tickets)

## Le piège

Tout processus a des enregistrements en vol : en attente, en litige, en transit, brouillon validé mais non exécuté. Les compter comme aboutis gonfle le présent ; les ignorer creuse artificiellement le passé récent ; et le bord droit de toute série est structurellement provisoire tant que les états ne sont pas terminaux. Chaque KPI doit dire quels états il compte, et depuis quand une période peut être considérée comme stable.

## Les symptômes

- les chiffres du mois dernier qui continuent de bouger pendant des semaines
- un taux d'aboutissement récent « en chute » qui remonte tout seul avec le temps
- le même rapport lancé le 1er et le 15 qui ne donne pas les mêmes valeurs passées

## Le test générique

> Les `{paramètres}` se lient aux tables et colonnes de l'instance dans
> sa doctrine locale ; le test devient exécutable à l'instanciation.

(1) chaque KPI transactionnel déclare la liste des états qu'il compte, en distinguant terminaux et en vol ; un indicateur de stock en attente compte légitimement les états en vol ; (2) mesurer le délai de stabilisation — depuis combien de temps une période doit être close pour que sa valeur ne bouge plus de plus de {tolerance} % — le publier, et marquer « provisoire » toute période plus récente ; (3) surveiller les états non terminaux anciens (> {seuil} jours) et qualifier leur cause avec le métier. Ils restent des faits à compter dans le stock ou le délai d'attente, sans devenir des opérations abouties ni être exclus automatiquement.

## Dans d'autres secteurs

- assurance : les sinistres ouverts comptés comme réglés dans la charge
- e-commerce : les commandes en attente de paiement dans le chiffre du jour
- banque : les virements en cours de compensation comptés deux fois ou zéro fois selon la table
