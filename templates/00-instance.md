# Cette instance — ce que le core ne peut pas savoir

> Posé une fois par doctrine-core, puis à toi : le core ne le réécrit
> jamais. `CLAUDE.md` (managé) dit COMMENT travailler ; la doctrine de
> l'instance dit AVEC QUOI, et elle vit dans la base méta, en versions
> signées par un compte : le cadre — le métier, le cap, les sources, qui
> décide de quoi —, le vocabulaire, les règles, les pièges, les décisions
> (`CLAUDE.md`, § 3).
>
> Ce fichier n'en porte que ce qui n'y est pas encore passé : le cadre
> que l'installation écrit avant le premier compte de l'instance. Chaque
> section encore à écrire porte un marqueur entre crochets (« ADAPTER »).
> Avant ce compte, remplace-le ici par ce qui est su — rien de nominatif,
> rien de confidentiel : le cadre, ici comme en base, se lit de tous les
> profils, et ce qui est confidentiel vit dans l'entrepôt, derrière ses
> GRANTS ; dès que ce compte existe, la section s'écrit en base, plus
> ici. L'import
> (`.venv/bin/python -m core.doctrine_core importer`) passe en base une
> section écrite ici et n'en laisse que le titre et un pointeur ; passée,
> elle se modifie en base. Le serveur MCP sert ce fichier aux agents avec
> `CLAUDE.md`, puis la base. Le vocabulaire et les pièges n'ont jamais à
> s'écrire ici — sauf un piège que cite une détection de `bi/doctrine.py`,
> qui reste sous le pointeur de sa section, à son numéro écrit.

## Le métier en dix lignes

[ADAPTER] Ce que fait l'entreprise, pour qui, ce qu'elle vend, ce qui la
fait vivre, ce qu'un dirigeant regarde en premier.

## La mission, les valeurs, la stratégie

[ADAPTER] Ce qui distingue cette entreprise d'une autre du même secteur.
La mission : pourquoi elle existe, pour qui. Les valeurs : celles qui
départagent deux options qui se valent, avec un exemple de ce qu'elles
font préférer. La stratégie : les priorités en vigueur — ce qu'elle
développe, ce qu'elle protège, ce qu'elle arrête —, chacune avec sa date
d'effet et l'autorité qui l'a décidée (un rôle, jamais un nom de
personne). Une priorité qui change se date ici, et sa décision se trace
dans la doctrine vivante, en base ; l'ancienne reste vraie pour sa
période. Ce qui est confidentiel reste dans l'entrepôt, derrière ses
GRANTS : le cadre, ici comme en base, ne porte que ce que tout porteur
de badge peut lire.

## Le vocabulaire

> Vit en base depuis le premier compte : `.venv/bin/python -m core.doctrine_core lire --genre vocabulaire`

## Les sources et l'entrepôt

[ADAPTER] Une ligne par source : ce qu'elle contient, son schéma dans le
DWH (`raw_<source>` pour une réplique, `dwh_<domaine>` pour une couche
modélisée), sa fréquence de synchronisation, son propriétaire métier. Puis
les tables de référence à connaître, et ce qu'on ne trouve PAS dans
l'entrepôt — ce qu'on ne peut donc pas mesurer.

## Qui décide de quoi

[ADAPTER] Par domaine (finance, commerce, opérations, RH…) : l'autorité —
un rôle, jamais un nom de personne — qui tranche une définition ou une
contradiction. Une décision déjà prise ne se redemande pas ; elle se
trace dans la doctrine vivante, en base.

## Les pièges de cette instance

> Vit en base depuis le premier compte : `.venv/bin/python -m core.doctrine_core lire --genre piege`
