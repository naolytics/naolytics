# Les familles universelles de pièges

Le catalogue générique : chaque famille existe dans presque tout entrepôt
de données d'entreprise. Une famille = un énoncé, des symptômes, un test
paramétrable, des exemples multi-secteurs. Le pendant local, chaque
instance le garde dans sa doctrine vivante (ses pièges datés, ses vraies
tables) — voir `docs/method/methode.md`, « la remontée ».

**Une famille guide l'enquête ; elle ne fixe pas le sens du métier.** Un
symptôme ouvre une question, pas une conclusion automatique. L'agent mesure,
confronte les résultats aux explications du métier, puis formalise la règle
locale avec sa provenance, son périmètre, sa période de validité et ses limites.
Les seuils, dates de référence et exclusions des tests sont des paramètres à
justifier localement. Une divergence peut révéler deux notions légitimes plutôt
qu'une donnée fausse. Les exemples illustrent des cas, jamais des définitions
universelles.

Le protocole de capitalisation (`docs/method/methode.md`, § 3) s'applique
à cette enquête comme aux découvertes positives et aux décisions. Le salarié
explique le métier ; l'agent rédige et propose la connaissance réutilisable.
Le catalogue des pièges est une partie de cette connaissance, pas son format
unique.

| Famille | Fichier |
|---|---|
| Comptes de test et enregistrements internes | [`test-accounts.md`](test-accounts.md) |
| Périodes partielles et fenêtres non comparables | [`partial-periods.md`](partial-periods.md) |
| Le périmètre transactionnel non factorisé | [`scope-exclusions.md`](scope-exclusions.md) |
| Noms, statuts et flags qui mentent | [`misleading-labels.md`](misleading-labels.md) |
| Le remplissage se mesure avant la confiance | [`unmeasured-fill.md`](unmeasured-fill.md) |
| Une entité réelle, plusieurs enregistrements | [`entity-resolution.md`](entity-resolution.md) |
| Le fait et sa trace divergent dans le temps | [`recording-lag.md`](recording-lag.md) |
| Couverture des sources, migrations et déversements | [`coverage-and-backfill.md`](coverage-and-backfill.md) |
| Les mêmes faits comptés plusieurs fois | [`double-counting.md`](double-counting.md) |
| Dénominateurs explicites et effets de composition | [`ratio-discipline.md`](ratio-discipline.md) |
| Conventions implicites et dérive de sens | [`semantic-drift.md`](semantic-drift.md) |
| Échecs silencieux : la copie et le calcul mentent sans erreur | [`silent-failures.md`](silent-failures.md) |
| Causalité inverse et fuites de variables | [`causal-leakage.md`](causal-leakage.md) |
| La frontière d'observabilité | [`observability-boundary.md`](observability-boundary.md) |
| Dénominateurs minuscules et bruit statistique | [`small-denominators.md`](small-denominators.md) |
| Longue traîne et poids des géants | [`concentration-outliers.md`](concentration-outliers.md) |
| Saisonnalité et effets calendaires | [`seasonality.md`](seasonality.md) |
| Biais du survivant et durées censurées | [`survivorship-censoring.md`](survivorship-censoring.md) |
| Faits en cours et états non terminaux | [`in-flight-records.md`](in-flight-records.md) |
