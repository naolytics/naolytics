# Étape 4 — Premier tableau

Avec la personne qui installe · allume un tableau construit dans Claude,
converti au cockpit, puis en code.

## État à obtenir

Un premier tableau, construit dans Claude sur les vraies données et repris
avec la personne, est devenu un tableau du cockpit, puis du code : un
module par carte, dans le dépôt, qui rend le chiffre de sa carte. Le cockpit
en ligne l'affiche. Le carnet est clos.

C'est le chemin que chaque tableau suivra ensuite, et la personne le
parcourt une fois avec toi : on construit dans Claude, où tout se
discute et se reprend vite ; on convertit ce qui doit rester ; le code
le rend définitif. Un tableau dans Claude est un brouillon. Un tableau du
cockpit se partage : chacun y lit ses cartes sous ses droits. Un chiffre
n'engage qu'une fois confirmé par un chiffre connu
(`reference/consolider.md`).

## Ce que tu dois obtenir

- **Ce que la personne veut regarder en premier.** Tu ne le lui demandes
  pas à blanc : tu arrives avec un premier jet construit seul (règle 9),
  d'après ce que l'entrepôt porte et ce qu'elle t'a dit de son activité,
  et elle corrige ce qu'elle voit.
- **Le calendrier de l'entreprise**, avant la première carte qui suit la
  période : le premier mois d'activité, le mois qui clôt l'exercice.
  Demandé, jamais deviné : « L'exercice » d'un écran qui se trompe de
  clôture compare des périodes qui ne se comparent pas.
- **Son geste pour convertir** : c'est elle qui convertit — le bouton de
  l'artefact, ou sa demande dans la conversation —, après avoir relu le
  titre et les cartes. Tu ne convertis rien de ton propre chef.
- **Son oui avant de pousser** le code du tableau, qui redéploie le
  cockpit.
- **Sa demande pour repasser le tableau sur le code** (point 5) :
  recomposer le tableau sur les modules et retirer les KPI en SQL qu'ils
  remplacent sont des écritures sous son compte. Elle les demande ; tu ne
  les fais pas de ton propre chef.

## Ce que tu fais

1. **Le premier jet, en artefact.** Par le connecteur, sous le compte de
   la personne, tu lis ce que l'entrepôt porte (`schema`, `read_sql`) et
   tu éprouves chaque chiffre sous son profil (`kpi_sql_essayer`). Tu
   construis dans son Claude une page — un artefact — qui montre peu de
   cartes, trois à six, celles qui disent si l'activité va bien et où
   regarder ; chacune avec son titre, son chiffre, sa période, sa
   définition en une phrase, la requête qui l'a rendue, et sa limite :
   calculé, pas vérifié. Ce que cette page porte et ne porte pas, où elle
   vit, et son bouton « Convertir en tableau du cockpit » :
   `reference/premier-tableau.md`.
2. **L'itération.** La personne lit, et corrige ce qu'elle voit : une
   carte en trop, une qui manque, un mot, une exclusion. Chaque reprise
   se relit dans l'entrepôt et se remontre. Ce qu'elle t'apprend en
   corrigeant — une règle, un piège, le sens d'un mot — s'écrit dans la
   doctrine, en base, avec son oui, après lui avoir montré le texte exact
   (`doctrine_ecrire`, sous son compte, avec le `partage` qu'elle a
   choisi — « commune », elle est en vigueur aussitôt : elle décide tant
   qu'aucun groupe n'a de responsable) : la carte suit la règle, et son
   Claude la connaîtra pour toutes les questions suivantes. Tu t'arrêtes
   quand elle dit que le tableau lui sert, pas quand il te paraît complet.
3. **La conversion, par la personne.** Elle appuie sur le bouton de
   l'artefact — ou, s'il n'existe pas, te le demande dans la
   conversation. Chaque carte devient un KPI en SQL signé par son compte
   (`kpi_sql_proposer`), et le tableau se compose de ces cartes
   (`tableau_composer`) : il paraît aussitôt dans le cockpit en ligne,
   sous « Tableaux », personnel tant qu'elle ne le partage pas. Avant
   d'écrire, la page ou toi lui montrez la définition exacte de chaque
   carte — clé, titre, requête, forme, portée —, le titre du tableau et
   qui le lira : elle seule, ses cartes privées et son tableau personnel
   (`reference/premier-tableau.md`). Ces KPI sont proposés, non
   officiels : la conversion en code vient ensuite.
4. **Le code.** Pour chaque carte du tableau converti, un module KPI dans
   `bi/kpis/` (`reference/premier-jet.md` dit la forme) : sa requête
   relue comme un SELECT unique et sans effet, ses `SOURCES` (chaque
   table lue, sous-requêtes comprises), sa définition dans son
   `EXPLICATION`, qui dit encore « pas encore réconcilié ». L'onglet du
   tableau se déclare dans `bi/registry.py` (`TABS`, sa porte dans
   `PORTES`, le module dans `MODULES`) : nommé par ce qu'il couvre,
   jamais par une personne. C'est l'entrée de la direction — ce que
   l'entreprise regarde en premier ; les onglets des unités viennent avec
   l'organisation, quand le cockpit s'ouvre aux équipes
   (`reference/ouvrir-aux-equipes.md`). Chaque module se compare au
   chiffre de sa carte, sur la même période : un écart s'explique avant d'aller plus
   loin — un périmètre, un mois partiel —, et s'écrit par sa cause,
   jamais avec les chiffres. Ce que chaque profil verra se relit :
   `.venv/bin/python -m core.visibilite_core`. Puis un commit dédié et,
   avec son oui, le push : le cockpit se redéploie
   (`python3 -m core.deploy_core suivre`).
5. **Le tableau repasse sur le code.** Le déploiement actif, les cartes
   du dépôt remplacent les KPI en SQL du brouillon : à la demande de la
   personne, par le connecteur, le tableau se recompose sur les clés des
   modules (`tableau_composer`, son numéro), et chaque KPI en SQL que son
   module remplace se retire (`kpi_sql_retirer`). Un chiffre n'a plus
   qu'une définition, celle du dépôt.
6. **Le cockpit, vu par elle.** Elle ouvre le cockpit en ligne sous son
   compte : l'onglet du tableau, ses cartes, le panneau d'un chiffre — sa
   définition, sa provenance, sa limite de vérification. Tu ne le
   déclares pas servi sans qu'elle l'ait vu.
7. **Le carnet se ferme.** `terminer 4`, puis `clore` ; un commit du
   carnet clos, poussé. La compétence cède la place à `CLAUDE.md`, qui
   conduit le travail courant. Tu dis à la personne ce qui reste : les
   sources en attente et leurs demandes — elles restent ouvertes au
   carnet clos, le crochet de session les rappelle, et chacune se lève
   quand son accès arrive (`lever ID`) ; qu'aucun chiffre n'est encore
   calibré — chaque carte reste « calculé, pas vérifié », et tant
   qu'aucune calibration n'existe, une descente du core n'a aucun chiffre
   de référence à rejouer ; et ce qui se fait ensuite, à sa demande, sans
   calendrier — ouvrir le cockpit aux équipes, consolider les chiffres
   (`SKILL.md`, « Après l'installation »).

## Les pièges connus

- Un premier tableau demandé à blanc : sans rien sous les yeux, personne
  ne sait dire ce qu'il veut voir, et la session s'y perd. Le premier jet
  vient de toi.
- Un premier jet qui veut tout couvrir : douze cartes ne se relisent pas.
  Peu de cartes, justes, et la suite à l'usage.
- Un chiffre de l'artefact qui ne vient pas de l'entrepôt — recopié d'un
  document, d'un autre connecteur, ou arrondi « pour l'exemple » : il ne
  se recalculera pas, et le tableau converti dira autre chose. Tout
  chiffre montré a sa requête.
- Une carte n'est pas calibrée parce qu'elle est dans le cockpit : la
  mention « pas encore réconcilié » reste jusqu'à sa calibration
  (`reference/consolider.md`).
- Un `%` littéral dans `query` de `bi/db.py` s'écrit TOUJOURS `%%`, avec
  ou sans paramètres : un `DATE_FORMAT(jour, '%Y-%m')` écrit tel quel
  casse à l'exécution. Ailleurs (pymysql nu, l'ETL), `%%` seulement quand
  la requête a des paramètres.
- Un KPI en SQL ne suit la période que si sa requête porte `:debut` et
  `:fin` ; sinon elle porte sa fenêtre, que son titre dit. Le module qui
  le remplace suit la période du cockpit (`reference/premier-jet.md`).
- Chaque onglet appartient à une seule porte et porte au moins un KPI
  placé : sinon le registre l'écrit dans les erreurs de chargement — un
  onglet hors de toute porte serait invisible, et un onglet sans KPI
  vide. Relis ces erreurs après chaque changement du registre.
- Le tableau laissé sur ses KPI en SQL après le code : deux définitions
  du même chiffre vivent côte à côte, et la première qui change les
  sépare.
- Le style du core ne définit aucune couleur de base : un `instance.css`
  incomplet donne un cockpit illisible dans l'un des deux thèmes. La
  marque de l'entreprise se pose après l'installation
  (`reference/ouvrir-aux-equipes.md`).

## La preuve qui clôt

.venv/bin/python -m core.verifier --phase 4 --url <adresse> sort à 0 : le
registre se charge, chaque onglet affiche une carte calculée sur l'entrepôt,
le code du tableau est poussé ; la personne voit le tableau dans le
cockpit en ligne ; le carnet est clos.

```bash
.venv/bin/python -m core.visibilite_core                                  # ce que chaque profil verra
.venv/bin/python -m core.verifier --phase 4 --url https://<adresse du cockpit>   # onglets, pousse, cockpit en ligne
.venv/bin/python -m core.installation_core terminer 4 --url https://<adresse du cockpit> --preuve "Premier tableau « <titre> » : <n> cartes construites dans Claude, converties par la personne, puis en code (<n> modules) ; chiffres égaux à ceux de l'artefact, ou écart expliqué ; cockpit en ligne vu par la personne ; sources en attente : <liste>"
python3 -m core.installation_core clore
```

`onglets` charge le registre : aucune erreur de chargement, au moins un
onglet, et dans chaque onglet au moins une carte dont les `SOURCES` lisent
l'entrepôt — une carte qui ne les déclare pas ne compte pas. `pousse`
lit le dépôt du poste : rien de `bi/` n'attend un commit, et aucun commit
qui touche `bi/` ne manque à la forge — le registre du poste ne dit pas
ce que le cockpit en ligne sert. Puis un commit du carnet clos. Le
crochet de session ne dit plus rien d'un carnet clos, sauf ses attentes
encore ouvertes : il les rappelle jusqu'à ce qu'elles soient levées.
