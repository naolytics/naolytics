# Échecs silencieux : la copie et le calcul mentent sans erreur

**Famille :** `silent-failures` · **Portée :** ETL, connecteurs d'API, réplication de bases, exports d'outils tiers (CRM, SIRH, régies publicitaires), jointures et agrégats

## Le piège

Les pires pannes de données ne lèvent aucune erreur. Côté extraction : les API omettent par défaut les enregistrements annulés, supprimés ou sortis ; les exports et recherches plafonnent silencieusement ; une synchro incrémentale au watermark incomplet (ou fondée sur des identifiants supposés append-only alors que l'application supprime et réinsère) réplique faux sans bruit. Côté calcul : un filtre sur une valeur disparue rend zéro ligne, un manquant compté à zéro fait baisser un total — et une baisse a toujours l'air d'une bonne nouvelle. Ce qui rend ces pannes durables, c'est que le résultat reste d'un ordre de grandeur plausible : la seule défense est la confrontation à des références connues, et « absent de la copie » ne prouve jamais « absent de la source ».

## Les symptômes

- des totaux répliqués légèrement et systématiquement inférieurs à ceux de la source, ou des exports qui tombent pile sur un chiffre rond
- un total qui baisse au moment exact d'un changement de schéma, de nommage ou de tracking
- un segment entier à zéro sans aucun message d'erreur, ou une valeur de repli identique sur 100 % des lignes
- des enregistrements annulés ou sortis introuvables dans la copie alors que la source les connaît

## Le test générique

> Les `{paramètres}` se lient aux tables et colonnes de l'instance dans
> sa doctrine locale ; le test devient exécutable à l'instanciation.

(1) Réconciliation périodique copie vs source sur une valeur additive fine (montants au centime, comptages par jour) ; (2) pour chaque API : tester explicitement les enregistrements annulés/supprimés/sortis (les paramètres d'inclusion sont rarement le défaut) et sonder les plafonds en demandant N+1 lignes ; (3) pour tout incrémental : réconciliation périodique par tranche — SELECT {periode}, count(*), sum({colonne_numerique}) copie vs source, échec si un écart dépasse {tolerance} — complétée d'un sondage ciblé : échantillonner côté source des enregistrements modifiés, supprimés ou réinsérés depuis {fenetre} et vérifier que la copie reflète leur état ; tout écart récurrent sur un type de changement impose le rechargement complet de la table ou de la tranche concernée ; (4) constantes de calibration datées (un total annuel de référence, un effectif connu) reproduites à chaque build : assert |mesure - reference| < tolérance ; (5) manquant = NULL, jamais 0, avec une ligne « non chiffré » visible qui nomme les absents, et alerte sur toute colonne ou segment passant à 0 % de remplissage après une synchro.

## Dans d'autres secteurs

- e-commerce : une API de commandes qui omet les annulées par défaut gonfle le taux de service
- RH : un annuaire SIRH qui cache les salariés sortis rend tout historique d'effectif faux
- retail : un rayon disparu d'un total après le renommage d'un code interne, lu comme une économie
