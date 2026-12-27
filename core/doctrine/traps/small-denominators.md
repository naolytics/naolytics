# Dénominateurs minuscules et bruit statistique

**Famille :** `small-denominators` · **Portée :** tout ratio, classement, alerte ou comparaison segmentée

## Le piège

Un taux calculé sur une population de quelques unités domine mécaniquement tout classement : la loi des petits nombres fabrique les extrêmes, et le « meilleur » comme le « pire » segment sont presque toujours les plus petits. Sans effectif minimal ni notion de bruit attendu, les classements et alertes mesurent la taille des dénominateurs, pas la performance.

## Les symptômes

- 100 % de conversion sur deux prospects en tête d'un classement
- les extrêmes d'un palmarès systématiquement occupés par les plus petits segments
- des alertes de taux qui sautent d'un extrême à l'autre d'une période sur l'autre sans cause métier

## Le test générique

> Les `{paramètres}` se lient aux tables et colonnes de l'instance dans
> sa doctrine locale ; le test devient exécutable à l'instanciation.

(1) tout taux publié porte son dénominateur à côté de sa valeur ; (2) tout classement filtre à n >= {effectif_min}, les exclus listés à part avec la mention « effectif insuffisant » plutôt que retirés en silence ; (3) toute alerte sur variation de taux exige n >= {effectif_min} ET une variation supérieure au bruit attendu à cet effectif (ordre de grandeur 1/√n) — sinon elle ne se déclenche pas.

## Dans d'autres secteurs

- SaaS : le « segment qui convertit le mieux » compte deux comptes
- santé : le service au « meilleur taux de satisfaction » a rendu trois questionnaires
- retail : le magasin « en explosion » vient d'ouvrir et part de dix tickets
