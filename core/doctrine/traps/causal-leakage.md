# Causalité inverse et fuites de variables

**Famille :** `causal-leakage` · **Portée :** analyses prédictives, scores de risque, études churn/conversion, features de modèles, recommandations d'action

## Le piège

Mesurer un « signal prédictif » après l'issue étudiée peut fabriquer des lifts spectaculaires qui s'effondrent dès qu'on censure le signal avant l'issue. Variante côté variable : croiser une population avec un score dont la définition contient déjà la variable étudiée produit une tautologie déguisée en découverte. Enfin, une corrélation (« plus de X va avec plus de Y ») ne démontre ni un effet causal ni son ampleur. Elle ne constitue pas non plus, à elle seule, une borne haute de l'opportunité. Une action exploratoire reste possible sous hypothèse explicite, dans un mandat adapté à ses conséquences ; l'effet annoncé exige un protocole d'identification et ses limites.

## Les symptômes

- des lifts spectaculaires, de plusieurs multiples, qui ne survivent pas à une mesure antérieure à l'issue
- un recouvrement « massif » entre un score et le phénomène qu'un de ses propres critères définit
- des signaux corrélés entre eux qui n'apportent rien une fois empilés
- une recommandation d'action tirée d'une simple pente observée

## Le test générique

> Les `{paramètres}` se lient aux tables et colonnes de l'instance dans
> sa doctrine locale ; le test devient exécutable à l'instanciation.

Pour tout lien signal → issue : définir la date réelle de disponibilité de chaque variable à la décision, puis recalculer le lift avec le signal censuré à ({date_issue} - {fenetre_morte}), en tenant compte du délai d'enregistrement mesuré (voir recording-lag). Échec si le calcul utilise une information future ; une dégradation du lift impose de revoir la conclusion. Avant tout croisement population × score, lire la définition du score et identifier les critères contenant déjà la variable étudiée. Qualifier le résultat : association, hypothèse à tester ou estimation causale soutenue par un protocole explicite (test contrôlé ou autre méthode dont les hypothèses sont justifiées). Aucun gain ni plafond de gain ne se déduit d'une seule corrélation. Si une expérimentation est proposée, préciser objectif, limites, mesure du résultat et autorité qui l'autorise.

## Dans d'autres secteurs

- SaaS : la baisse d'usage « prédictive » du churn, mesurée en réalité après la décision de partir
- banque : un score de défaut croisé avec les impayés qui entrent dans sa propre définition
- e-commerce : la corrélation panier moyen / nombre d'articles lue comme un rendement garanti du cross-sell
