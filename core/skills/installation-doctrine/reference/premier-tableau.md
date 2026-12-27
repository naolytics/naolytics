# Le premier tableau : l'artefact, puis « Convertir »

Le premier tableau de l'instance se construit dans le Claude de la
personne, sur les données que son compte lit par le connecteur. C'est une
page — un artefact — qui se discute et se reprend vite. Quand elle sert,
la personne la convertit en tableau du cockpit ; le code vient ensuite
(étape 4). Cette page dit ce que l'artefact porte, où il vit, ce que fait
son bouton, et ce qu'il ne fait jamais.

## Ce que l'artefact porte

- **Un titre** qui dit ce que le tableau couvre, sans chiffre ni nom de
  personne : tout compte qui y voit une carte le lira, et il entre dans la
  preuve du carnet, qui est versionné.
- **Peu de cartes** — trois à six : celles qui disent si l'activité va
  bien et où regarder.
- **Pour chaque carte** : un titre sans chiffre ni nom de personne ; le
  chiffre, la série ou le classement ; sa période ; sa définition en une
  phrase — ce qu'elle compte et ne compte pas ; sa provenance — la
  requête exacte qui l'a rendue, lisible sur demande ; et sa limite :
  « calculé, pas vérifié », tant qu'aucun chiffre connu ne la confirme.
- **Sa requête est celle d'un KPI en SQL** : c'est ce qu'elle deviendra.
  Tu l'écris donc tout de suite dans cette forme — une lecture, SELECT ou
  WITH, une seule instruction, sans commentaire, chaque table qualifiée
  `schema.table`, des tables, jamais une vue (la lecture d'une vue ne se
  prouve sous aucun profil : ni un KPI en SQL ni une mesure de la doctrine
  vivante ne l'acceptent) —, et tu l'éprouves par `kpi_sql_essayer` sous
  le profil de la personne, avec la forme de la carte (`valeur`, `serie`,
  `barres`, `table`). Une carte qui doit suivre la période du cockpit
  porte `:debut` et `:fin` ; sinon son titre dit sa fenêtre.
- **Rien que l'entrepôt ne porte.** Un chiffre lu ailleurs — un document,
  un autre connecteur, la mémoire de quelqu'un — n'y figure pas : c'est
  une donnée manquante, dite comme telle. Aucun chiffre inventé, arrondi
  ou « d'exemple ».
- **Aucun secret, rien de nominatif hors de ce que le profil lit** : ni
  clé d'API, ni jeton, ni mot de passe, ni l'adresse du connecteur avec
  une clé ; pas d'adresse e-mail dans un titre ou une définition.

## Où il vit

Dans le Claude de la personne, privé : elle seule le lit. Il n'entre pas
dans le dépôt — ni son code, ni ses chiffres —, ne se rend jamais lisible
par un lien ouvert à qui le détient, et ne s'envoie par aucun outil. Il
porte les chiffres que SON profil lit : le montrer à quelqu'un d'autre,
c'est lui montrer ces chiffres. Ce qui se partage, c'est le tableau du
cockpit, où chacun lit sous son propre profil.

## Le bouton « Convertir en tableau du cockpit »

Le bouton est le geste de la personne : c'est elle qui convertit, pas toi.
Ce n'est pas une autre règle que celle de la conversation : rien ne
s'écrit, signé de son compte, qu'elle n'ait confirmé après avoir lu la
définition exacte de ce qui s'écrit. Ici, c'est la page qui la lui
montre, et son appui qui confirme.

Il existe quand ta session sait faire une page privée qui appelle, sous
le compte de qui la regarde, les outils d'un connecteur — une capacité de
ton outil d'artefact, que tu lis dans sa documentation au moment de t'en
servir, sans la supposer. La page déclare alors le connecteur de
l'instance, sous le nom que la personne lui a donné dans son Claude, et
les seuls outils qu'elle appelle. Pour convertir : `brief`,
`kpi_sql_proposer`, `tableau_composer`. Si elle relit aussi ses chiffres,
c'est par les outils de lecture (`kpi`, `kpi_sql_essayer`), déclarés de
même, toujours sous le compte de qui la regarde — donc sous son profil.
D'elle-même, une page ne fait que lire ; elle n'écrit que sur ce geste.
Une page qui appelle un connecteur ne se partage pas par un lien public :
c'est voulu.

Ce que le bouton fait, dans cet ordre :

1. **Il redit ce qui va s'écrire**, et attend la confirmation de la
   personne. Pour chaque carte, sa définition exacte : la clé, le titre,
   la requête — mot pour mot, c'est elle qui sera signée de son compte —,
   la forme, la portée. Pour le tableau : son titre, ses cartes dans
   l'ordre, sa portée. Et qui le lira : elle seule tant qu'elle ne le
   partage pas — ses cartes sont privées, le tableau personnel.
2. **`brief`, une fois** : c'est le verrou de séance des outils qui
   écrivent, et il vaut deux heures. La page l'appelle pour ouvrir sa
   séance ; la doctrine, elle, a été lue quand tu as construit les
   cartes — rien ne se convertit qui n'ait été construit sous un brief lu.
3. **Un `kpi_sql_proposer` par carte** : `cle` (un nom court en
   minuscules, sans accent), `titre`, `requete` — celle que la carte
   montre, mot pour mot —, `forme`, `description` (la définition),
   `unite`, et `portee` : `prive`. Le défaut de l'outil est `partage` —
   servi à tout compte qui prouve, sous son profil, lire la requête — ;
   la page ne s'y fie pas : elle passe `prive`, ce qu'elle a annoncé. Le
   KPI est signé par le compte de la personne, proposé, non officiel ; sa
   clé servie est `sql_<cle>`.
4. **Un `tableau_composer`** : `titre`, `cartes` — les clés `sql_<cle>`
   dans l'ordre de l'artefact —, et `portee` : `personnel`. Le partager
   est un autre geste, le sien, au cockpit ; ses cartes privées n'y sont
   servies à personne d'autre tant qu'un module du dépôt ne les remplace
   pas (étape 4) ou qu'elle ne les repropose pas en `partage`.
5. **Il dit ce qui s'est passé.** Chaque outil répond par un texte, et la
   page ne reconnaît que le succès : `kpi_sql_proposer` a réussi quand sa
   réponse commence par « KPI en SQL » et dit « enregistré »,
   `tableau_composer` quand elle commence par « Tableau n° » et dit
   « composé ». Toute autre réponse — « REFUS », « Refusé », « Erreur »,
   « Accès non identifié », une licence suspendue — est un refus : la page
   la montre telle quelle et s'arrête, sans rien réessayer d'elle-même.
   Après un succès, elle nomme le tableau composé, par son numéro, et
   désactive son bouton : rejouée, la conversion réécrirait chaque carte
   sous sa clé — l'historique garde l'ancienne version — et composerait
   un second tableau.

Ce que le bouton ne fait jamais : écrire au chargement de la page ou sans
ce geste ; écrire autre chose que ce que la page montre ; rendre un
tableau officiel (cela se gagne au cockpit, cartes validées) ; appeler un
outil qui n'est pas déclaré.

## Sans le bouton

Une session dont les artefacts n'appellent pas de connecteur, une
organisation qui exige une approbation à chaque appel d'outil, un appel
refusé : la conversion se fait dans la conversation, à la demande de la
personne. Tu lui montres les mêmes définitions exactes — chaque carte,
puis le tableau, et qui le lira —, elle confirme, et tu appelles toi-même
les mêmes outils, dans le même ordre, avec les mêmes portées, par le
connecteur, sous son compte. L'état obtenu est le même ; le dire fait
partie de l'étape — elle saura refaire le geste sans toi.

## Ce que la conversion ne fait pas

- **Elle ne vérifie rien.** Un KPI en SQL est proposé, non officiel, et
  une carte n'est pas vérifiée parce qu'elle est au cockpit : « calculé,
  pas vérifié » reste vrai jusqu'à ce qu'un chiffre connu la confirme
  (`reference/consolider.md`).
- **Elle n'écrit pas de code.** Le tableau converti vit en base, au compte
  de la personne. Le code — un module par carte, dans le dépôt — est ton
  travail de l'étape 4 : `reference/premier-jet.md` dit la forme d'un
  module, et chaque module se compare au chiffre de sa carte avant le
  commit.
- **Elle ne donne aucun droit.** Un tableau nomme des cartes ; chacun les
  lit sous son profil. Ce que quelqu'un lit se règle avec les sources
  (étape 3), jamais ici.

Les tableaux suivants prennent le même chemin, sans carnet : une personne
construit dans son Claude, puis convertit. L'agent de l'instance intègre au
dépôt le tableau d'une unité, dont les cartes vont dans son onglet
(`reference/integrer-un-artefact.md`). Les autres restent au compte de la
personne.
