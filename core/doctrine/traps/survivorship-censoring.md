# Biais du survivant et durées censurées

**Famille :** `survivorship-censoring` · **Portée :** toute analyse de durée, de rétention, de survie ou de comparaison historique

## Le piège

Conclure sur l'historique en n'observant que les entités encore présentes biaise tout : les partis ont disparu des référentiels ou des filtres « actifs », et ce qu'ils auraient dit manque. Le piège jumeau : toute durée encore ouverte — client toujours actif, ticket non résolu, machine jamais tombée en panne — traitée comme une durée complète sous-estime la réalité ; une durée en cours est censurée, pas terminée.

## Les symptômes

- une « ancienneté moyenne des clients » calculée sur les seuls clients actuels
- une durée moyenne de traitement qui exclut les dossiers encore ouverts
- des taux de rétention mécaniquement meilleurs sur les cohortes récentes
- des conclusions « nos clients aiment X » tirées d'une base dont les mécontents sont sortis

## Le test générique

> Les `{paramètres}` se lient aux tables et colonnes de l'instance dans
> sa doctrine locale ; le test devient exécutable à l'instanciation.

(1) toute analyse historique déclare son périmètre : entités présentes ET sorties — les sorties se reconstruisent depuis les tables de faits, jamais depuis un référentiel filtré sur l'actif ; (2) toute durée moyenne sépare les durées closes des durées en cours, ou utilise une méthode qui traite la censure — publier les deux populations et leurs effectifs ; (3) contre-question de recette : « ce chiffre changerait-il si on incluait ceux qui sont partis ? » — si la réponse est oui et que ce n'est pas mesuré, le chiffre ne se publie pas.

## Dans d'autres secteurs

- RH : l'ancienneté moyenne calculée sur l'effectif présent ignore tous les départs rapides
- assurance : la sinistralité mesurée sur les contrats encore en portefeuille
- industrie : le temps moyen avant panne calculé sur les machines qui n'ont jamais cassé
