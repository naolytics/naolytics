# Saisonnalité et effets calendaires

**Famille :** `seasonality` · **Portée :** toute série temporelle commentée en tendance

## Le piège

Sur une activité saisonnière, une variation d'une période à la précédente mêle saison et évolution de l'activité : le creux d'août, le pic de décembre et la rentrée peuvent être lus à tort comme des crises ou des records. La comparaison de référence est l'homologue à calendrier comparable, lorsque l'historique le permet. Une comparaison séquentielle reste utile au pilotage si elle décrit le changement observé sans l'attribuer abusivement à une tendance, ou si une correction saisonnière justifiée permet cette interprétation.

## Les symptômes

- un « effondrement » commenté chaque été et un « record » chaque fin d'année
- des commentaires de tendance qui alternent panique et euphorie au rythme du calendrier
- la comparaison séquentielle et la comparaison homologue qui racontent des histoires opposées

## Le test générique

> Les `{paramètres}` se lient aux tables et colonnes de l'instance dans
> sa doctrine locale ; le test devient exécutable à l'instanciation.

(1) pour tout KPI commenté, examiner la saisonnalité avec un historique suffisant, le calendrier métier et, si pertinent, l'autocorrélation aux lags attendus. Si elle est marquée, la comparaison publiée par défaut devient l'homologue ; (2) un commentaire séquentiel sur une série saisonnière présente l'homologue, une correction justifiée ou, si ces références sont indisponibles, la limite empêchant d'isoler la tendance ; (3) les effets calendaires (nombre de jours d'activité de la période) sont neutralisés ou explicitement mentionnés — voir aussi partial-periods sur les fenêtres comparables.

## Dans d'autres secteurs

- tourisme : la « chute » de septembre est la fin de la saison, pas une crise
- retail : décembre comparé à novembre « explose » tous les ans
- énergie : la consommation « s'effondre » chaque printemps
