# Dénominateurs explicites et effets de composition

**Famille :** `ratio-discipline` · **Portée :** tous les KPI en ratio : conversion, churn, marge, absentéisme, taux d'occupation, entonnoirs, comparaisons entre canaux, segments ou périodes

## Le piège

La plupart des taux faux le sont par le dénominateur : population hors périmètre laissée dans le diviseur, moyenne par unité lue comme un pourcentage (d'où des « taux » à plus de 100 %), total et détail calculés sur deux assiettes, dénominateur comportemental (clics, refus, réponses) qui s'effondre et fabrique une fausse amélioration. L'autre moitié le sont par le mix : quand la population est hétérogène, un agrégat brut mesure d'abord la composition (paradoxe de Simpson) — un taux global bouge sans qu'aucun taux individuel n'ait changé, un canal paraît meilleur parce qu'il recrute plus grand, un classement entier s'inverse une fois standardisé. Un ratio publié sans dénominateur nommé ni contrôle de mix finira toujours comparé à un autre qui n'a ni le même dénominateur ni le même mix.

## Les symptômes

- un « taux » supérieur à 100 %, ou un KPI de tête qui ne se réconcilie pas avec son tableau de détail
- un taux qui varie de plusieurs fois selon la population retenue au dénominateur
- un classement qui change quand on stratifie par taille ou segment
- des conclusions « X protège » ou « X aggrave » qui disparaissent à taille ou mix égal

## Le test générique

> Les `{paramètres}` se lient aux tables et colonnes de l'instance dans
> sa doctrine locale ; le test devient exécutable à l'instanciation.

(1) Chaque ratio publié documente (numérateur, dénominateur, assiette, périmètre) et assert |total - Σ détail| < ε entre le KPI de tête et ses déclinaisons ; (2) préférer le dénominateur STRUCTUREL (population exposée : inscrits, admissions, distributions) à tout dénominateur comportemental qui peut s'effondrer sans que le réel change ; (3) pour toute comparaison entre groupes ou dans le temps : taux_standardise = Σ poids_commun × taux_segment (pondération sur l'assiette du dénominateur) et décomposition écart_total = effet_mix + effet_taux — ne publier la version brute que si le classement survit à la standardisation, sinon c'est la colonne standardisée qui arbitre.

## Dans d'autres secteurs

- santé : la mortalité comparée entre hôpitaux sans ajustement du case-mix
- e-commerce : la conversion calculée sur les sessions vs sur les visiteurs uniques — deux chiffres justes et incompatibles
- SaaS : un churn « par canal » qui mesure en réalité la taille des comptes recrutés par chaque canal
