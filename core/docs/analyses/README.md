# docs/analyses/ — les photos datées (dossier managé par doctrine-core)

> **Ce fichier appartient à doctrine-core** et se synchronise à l'identique dans chaque
> instance : il ne s'édite jamais ici. **Son voisinage, lui, est local** — les analyses de
> cette instance lui appartiennent et ne se partagent avec aucune autre.

Ce dossier accueille les **rendus** : audits, diagnostics, notes d'arbitrage, bilans. Ils
décrivent l'état du monde à une date. Ce n'est pas de la doctrine.

## Pourquoi ce dossier existe

La **loi n° 3** distingue la connaissance durable, qualifiée — la doctrine
vivante de l'instance (son cadre, ses définitions, règles, pièges,
décisions), dans la base méta, en versions signées — de l'état du monde. Une
convention change par décision ; une connaissance empirique peut être
infirmée. La loi ajoute qu'une photo, un chiffre daté, n'est tolérée **que
datée et marquée comme telle**. Ce dossier est l'endroit qui donne à cette
tolérance une adresse, au lieu de la laisser contaminer la doctrine.

Sans lui, il se passe toujours la même chose : un audit livre un chiffre juste, quelqu'un le
range dans le document de métier parce que c'est là qu'on trouve les définitions, et six mois
plus tard une valeur périmée fait autorité sans que personne ne sache qu'elle était une photo.

| Emplacement | Nature | Durée de vie |
|---|---|---|
| La doctrine vivante (en base : cadre, vocabulaire, règles, pièges, décisions) | la connaissance durable, avec sa nature et ses conditions | jusqu'à révision explicite, décision nouvelle ou invalidation documentée — en base, une version qui la remplace ou la retire ; l'historique la garde |
| Les calibrations | des constantes **rejouables**, chacune avec sa requête | elles se re-mesurent et se re-datent |
| **`docs/analyses/`** | **une photo, à une date** | elle périme toute seule |

## Les quatre règles

1. **Un chiffre d'ici ne fait pas autorité.** S'il compte encore dans six mois, il doit devenir
   une **constante de calibration**, avec sa requête de rejeu. Tant qu'il reste ici, il ne
   contraint personne — et surtout pas l'agent.
2. **Une connaissance découverte ici rejoint sa référence canonique.** L'agent
   formalise aussi les raisons, définitions et exceptions sans erreur préalable,
   suivant `docs/method/methode.md` (§ 3). Une erreur réutilisable devient un
   **piège** de la doctrine vivante, en base, avec les tables qu'il touche :
   le brief le nomme, la recherche le trouve, et une requête qui lit ces
   tables le rappelle (une hypothèse, non) ; seul un piège que cite une
   détection de `bi/doctrine.py` reste dans `docs/00-instance.md`, que le
   linter lit.
   Une connaissance positive rejoint sa définition ou sa règle. Un linter
   ne prouve pas à lui seul le réemploi du savoir métier. La source, la
   nature, la portée et la validité suivent la connaissance lors de ce
   transfert ; une hypothèse ne devient pas un fait par copie. Une leçon
   qui reste seulement dans une analyse sera réapprise au prochain usage.
3. **Une décision prise ici rejoint les décisions de la doctrine vivante**,
   avec son autorité, sa provenance et sa date d'effet : en « décidé »,
   écrite par l'autorité sous le mandat de son domaine ; depuis le dépôt,
   en « déclaré », l'autorité nommée par son rôle. Une recommandation de
   l'analyse n'est pas une décision ; une décision déjà prise n'a pas à être
   redemandée, mais sa trace doit rejoindre la référence commune.
4. **Un fichier d'analyse ne se met pas à jour.** On en écrit un nouveau, daté. L'ancien reste :
   il dit ce qu'on croyait savoir ce jour-là, et c'est précisément sa valeur. Corriger une
   analyse passée efface la trace d'une erreur dont la doctrine a peut-être hérité.

## La forme

`AAAA-MM-JJ-sujet.md`. Le fichier porte **en tête** : sa date, son périmètre, ses sources, et
un rappel qu'il est une photo. Un chiffre sans période est un bug, pas une réponse.

Quand une analyse corrige une croyance antérieure — y compris une croyance que son propre
auteur a posée —, **elle le dit explicitement**. Un document qui tait sa correction induit son
prochain lecteur exactement comme son auteur a été induit.

## Ce que le dossier n'est pas

Ni un journal de bord (il n'est pas chronologique par nature), ni un entrepôt (les séries
vivent dans le DWH, pas dans des tableaux Markdown), ni un espace de brouillon. Une analyse qui
n'a pas été relue ne s'y range pas : elle reste hors du repo.
