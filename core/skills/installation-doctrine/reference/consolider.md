# Consolider — les chiffres de référence, les mandats, la recette

L'installation close, le cockpit sert et les équipes y entrent
(`reference/ouvrir-aux-equipes.md`). Consolider n'est plus de
l'installation : cela se fait à l'usage, pendant que les personnes se
servent du cockpit, sans carnet ni calendrier, à la demande de
l'entreprise — un chiffre que la direction veut tenir pour sûr, une
autorité qui doit pouvoir décider, une sauvegarde à éprouver. `CLAUDE.md`
conduit ce travail ; cette page dit comment le faire.

## Ce que la consolidation obtient

Trois à cinq chiffres de référence sont réconciliés par deux chemins et
rejoués chaque nuit. Chaque périmètre de l'entreprise a son groupe et
au moins un responsable — l'autorité que « Qui décide de quoi » nomme —,
qui tient le mandat de son domaine : il y écrit ses décisions, en
« décidé », et y décide des règles que les équipes proposent.
Une restauration de sauvegarde a été essayée, l'exploitant reçoit ses
alertes. Une explication donnée par un salarié aide un autre salarié, avec
un autre agent, sans tout réexpliquer ; l'outil vit sans l'installateur,
entre qui en tient les clés et qui fait évoluer la BI.

Ce qui s'y consolide se fait sans rien retirer aux équipes. C'est la
recette qui dit que l'outil a pris — pas le nombre de tableaux, ni un
harnais vert : un harnais vert prouve ce que ses règles contrôlent, pas
qu'une connaissance se transmet.

## Ce que tu dois obtenir

- **Pour chaque chiffre candidat à la calibration, ce que la direction et
  la finance attendaient**, et d'où vient leur propre chiffre : sa source,
  sa période, son périmètre — et la façon dont la finance réconcilie ses
  chiffres : ce qu'elle exclut, à quelle date elle clôt.
- **Ce que l'entreprise a déjà écrit et qui peut t'éclairer** — ce qui
  existe chez elle, que tu identifies d'après ce que tu sais de son
  fonctionnement —, déposé par le client dans un dossier hors du dépôt,
  sur ce poste (`documents/` à la racine est ignoré par git : un filet,
  pas leur place). Personne n'écrit de document pour toi.
- **Ce que tout le monde sait dans l'entreprise et que personne n'a
  écrit** : les exceptions, les conventions, les « parce que ». Tu le
  trouves auprès des personnes qui le portent — le dirigeant, la finance,
  l'opérationnel le plus ancien, qui a construit ou maintient les
  systèmes —, par de courts échanges que tu conduis.
- **Pour chaque domaine de « Qui décide de quoi », le ou les comptes de
  son autorité, et ceux dont les règles lui reviennent** : les premiers
  seront les responsables du groupe de ce domaine — ils y écriront du
  « décidé » et y valideront les règles proposées —, les autres ses
  membres, que le superadmin y range. Et le périmètre qui tranche ce qui
  n'en a pas : un groupe transversal, la direction le plus souvent.
- **Le rôle qui exploite l'instance et reçoit les alertes**, et le canal
  par lequel elles lui arrivent.
- **Le compte de qui fera évoluer la BI au quotidien** : la personne que
  les équipes viennent voir quand un chiffre manque ou se comprend mal.
  Elle n'a besoin ni du dépôt, ni d'un secret, ni d'être celle qui a
  installé ; sans elle, un superadmin tient ce rôle.
- **Un oui explicite pour le serveur de restauration**, le temps de
  l'essai, avec son coût mensuel.
- **Le moment où le dirigeant voit la première analyse.**
- **Deux salariés disponibles** pour la recette, chacun avec un reporting
  réel à faire, son compte et son Claude branché ; **de la personne qui
  a installé, deux apports de connaissance** — un piège, et une
  convention ou une raison ; **son temps, et celui du dirigeant**, pour
  jouer la batterie devant eux.

## Ce que tu fais

1. **Ce que les documents apprennent.** Tu les lis et tu en extrais ce
   qui est durable et partageable : définitions, processus, règles,
   autorités ; le reste reste où il est. Tu qualifies chaque apport — sa
   nature (mesuré, déclaré, hypothèse, décidé), sa provenance (le type de
   document et sa date, le rôle qui l'a dit), sa portée, sa validité
   connue ; une affirmation ne change pas de nature en étant recopiée. Tu
   l'écris à sa place, en base : le cadre, une section entière par
   entrée ; le reste, une entrée par idée (`CLAUDE.md`, § 3). Tu n'écris
   pas de
   règle quand rien n'a été appris, et le confidentiel reste hors du
   dépôt comme du cadre, que tout profil lit. Plus aucun
   `[ADAPTER]` dans `docs/00-instance.md` : chaque section du cadre est
   écrite en base, et `.venv/bin/python -m core.doctrine_core importer
   --oui` a remplacé chacune, dans le fichier, par son pointeur — là où
   le fichier disait un autre texte que la base, il s'arrête d'abord,
   et son refus dit le geste. Une
   section qui reste une hypothèse s'écrit comme telle, de nature
   « hypothèse » ; un `[ADAPTER]` qui reste signifie
   qu'on n'a pas cherché — sans réponse du rôle qui en décide, il reste,
   jamais une hypothèse que personne n'a formulée.
2. **La calibration** : chaque chiffre de référence reproduit par deux
   chemins réellement indépendants (deux sources, ou deux agrégations qui
   ne partagent pas leur requête) ; sinon, la limite de vérification
   écrite. Chacun entre dans `calibration.json` — la valeur, ses
   paramètres de période et de périmètre, sa tolérance, une note datée
   qui dit les deux chemins — et
   `bi/kpis/__init__.py:compute_for_calibration` sait le recalculer — une
   carte périodique par `periode_core.valeur_sur(<la carte>, get_ctx(),
   {"month": …})` : le calcul même de la carte, à date figée. Son
   `key` est la clé de la CARTE qu'il vérifie, et le nom de l'entrée de
   `MESURES` qui le recalcule : le rejeu recalcule `key` et journalise
   sous `key`, et une carte n'est calibrée que si une entrée réelle porte
   sa clé et que le dernier rejeu l'a rendue `ok` — une autre clé ne
   calibre rien ; une clé renommée repart sans historique. Une entrée
   dont la note contient « exemple », casse ignorée — « par exemple »
   compris —, ne calibre rien non plus : celle du gabarit se remplace, une
   autre note se reformule. Le rejeu tourne chaque nuit et avant chaque
   descente du core. Une carte calibrée perd la mention « pas encore
   réconcilié » de son `EXPLICATION` ; les autres la gardent : c'est leur
   limite de vérification. Un KPI en SQL n'a pas d'entrée dans ce fichier :
   le responsable de la BI le valide avec un chiffre connu (point 9). Quand
   un chiffre connu confirme toutes ses cartes, un tableau peut devenir
   officiel. Seul son propriétaire le rend officiel, au cockpit : pour un
   domaine, s'il en tient le mandat (point 4) ; pour toute l'entreprise,
   s'il est responsable de la BI. Jamais toi.
3. **Une analyse probante** : elle répond à l'une des questions de la
   direction, le client peut la vérifier avec ses propres moyens, elle se
   produit en moins d'une journée. Datée dans
   `docs/analyses/AAAA-MM-JJ-<sujet>.md`, montrée au dirigeant, notée au
   carnet.
4. **Les groupes et leurs responsables** : « Qui décide de quoi » nomme,
   pour chaque domaine, son autorité. Un superadmin crée au cockpit,
   dans Administration › Groupes, un groupe par domaine, sous le nom de
   ce domaine tel que `mandats --suggerer` l'imprime — c'est alors sa
   clé, qui ne change plus ; son nom, lui, se change ensuite —, y nomme
   ses responsables et y range ses membres ; un groupe transversal décide
   de ce qui n'a pas de périmètre, de ce qui en touche plusieurs, et de ce
   dont le groupe n'a pas de responsable. Le nom d'un groupe et le rôle de
   ses responsables se lisent de tous les comptes : ni nom de personne, ni
   projet confidentiel. Nommer un responsable lui donne le mandat du
   domaine : seuls les responsables y écrivent alors du « décidé », en
   base, et décident des règles proposées dans ce périmètre — quand leur
   profil lit leurs sources, et celles des règles qu'elles visent. Un
   groupe peut avoir plusieurs responsables, sous un même rôle : le
   premier qui répond décide. Si « Qui décide de quoi » nomme deux rôles
   pour ce domaine, le rôle du groupe les dit tous les deux. Les autres
   comptes du domaine n'ont pas ce
   mandat : ils sont membres du groupe, et proposent. Un compte que le
   superadmin décoche perd ce mandat, et les tableaux officiels qu'il
   tenait sur ce domaine se disent suspendus (méthode § 6) : le superadmin
   le sait avant d'enregistrer. Une règle relève du périmètre de celles
   qui sont déjà en vigueur sur son sujet, et n'y nomme un autre domaine
   que si son auteur décide des deux et remplace toutes les règles du
   sujet : un groupe ne défait pas seul la règle d'un autre.
   Tant qu'un périmètre n'a ni responsable ni groupe transversal, ses
   demandes et ses décisions reviennent à un superadmin, qui lit dans cet
   onglet ce qui attend sur chaque périmètre. Ces réglages sont les gestes du
   superadmin, dans sa session du cockpit : tu ne les fais pas, tu lui
   dis où les faire et ce que le cadre suggère. `mandats --suggerer`
   imprime, pour chaque domaine, son premier rôle, et ses autres
   rôles ; un ⚠ signale un nom de domaine long, ou coupé — sans commande :
   il reçoit d'abord un nom court, en gras
   (`reference/ou-va-chaque-reponse.md`) —, ou porté par plusieurs lignes.
   Pour un domaine que le superadmin laisse sans groupe, la commande
   `mandat` donne le même mandat — elle refuse celui d'un groupe : tu la
   donnes au superadmin, qui la complète et la joue lui-même dans son
   terminal — lancée par toi, elle refuse :

   ```bash
   .venv/bin/python -m core.doctrine_core mandats --suggerer
   .venv/bin/python -m core.doctrine_core mandat --email <email de l'autorité> --domaine <domaine> --role "<rôle>" --par <email du superadmin>   # le superadmin, dans son terminal
   ```
5. **Les sauvegardes** : celles de l'hébergeur, relues (fréquence,
   rétention) pour l'entrepôt ET la base méta, qui porte les comptes, les
   notes et les rapports. Puis une restauration d'essai dans un serveur
   neuf, comparée à l'original (volumes des tables, un chiffre calibré
   rejoué dessus), et le serveur d'essai supprimé avec l'accord du client.
6. **L'exploitant** : les alertes de l'hébergeur (déploiement échoué,
   base saturée) branchées sur son canal, et une alerte d'essai reçue.
   Les alertes du control plane ne vont qu'au mainteneur : dis-le à
   l'exploitant, écris-le au carnet.
7. **La batterie anti-42**, jouée devant le dirigeant avec la personne
   qui a installé : dix
   à quinze questions que tu composes à partir des pièges écrits de
   l'instance, chacune tendant l'un d'eux, plus trois cas génériques — une
   question ambiguë, que l'agent doit faire préciser ou dont il doit dire
   les lectures ; une question dont la réponse n'est pas dans les données,
   que l'agent doit dire hors de portée ; une même question reformulée,
   dont les réponses doivent converger. Chaque réponse porte sa période, sa
   métrique et sa source. Les questions de la direction y répondent
   correctement et sourcées, la calibration est dans sa tolérance. Elle
   se joue dans Claude par le connecteur MCP, sans le dépôt : c'est ainsi
   que les salariés s'en servent.
8. **La recette de capitalisation** :
   - un salarié, pendant son reporting, explique quelque chose que la
     doctrine ne contenait pas ; son agent le formalise et l'intègre par le
     circuit autorisé — dans Claude, sans le dépôt, il l'écrit par
     `doctrine_ecrire` sous le compte du salarié, après lui en avoir
     montré le texte exact : un mot, une règle, un piège, proposé à tous,
     puis accepté par un responsable de son périmètre, au cockpit ou dans
     son Claude ; une décision, par qui décide du domaine ;
     une section du cadre, de même, acceptée par qui décide de ce qui
     n'a pas de périmètre ; un chiffre qui paraît faux se signale par
     `demander`, et ne change qu'une fois la demande traitée ;
   - un autre salarié, dans une session neuve, sans l'échange initial,
     pose une question qui en dépend : son agent retrouve la connaissance,
     l'applique et cite sa portée — une fois la règle acceptée : tant
     qu'elle attend, seul le Claude de son auteur la connaît ;
   - puis une contradiction (rien n'est écrasé en silence : la version
     qui contredit et celle qu'elle vise se lisent « en conflit » jusqu'à
     ce qu'une personne qui en décide tranche), un changement de période
     (l'ancienne règle reste vraie pour la sienne : une version qui
     complète, avec sa validité), un cas de droits (ce que le profil ne
     lit pas, l'agent ne le montre pas — une entrée de doctrine dont le
     profil ne lit pas les sources non plus),
     et un échange qui n'apporte rien de neuf (aucune règle n'est
     inventée).
   Une règle ou une demande qui attend encore n'est pas une transmission.
9. **L'autonomie de qui fait vivre l'outil**, avec deux trousseaux, tenus
   par une personne ou par deux.
   **Qui fait évoluer la BI** : un superadmin lui en donne le droit au
   cockpit (méthode § 4 (9)) ; toi, jamais. Avec son Claude, ou la page
   « Données », cette personne nomme, décrit et relie les tables et les
   champs dont l'entreprise se sert, à mesure qu'elle les explique. Quand
   un autre salarié pose ensuite une question, la réponse s'appuie sur ces
   mots, sans nouvelle explication. Quand plusieurs KPI en SQL refont la même
   jointure ou le même regroupement, cette personne demande à son Claude
   une table calculée (`table_calculee`). Quand elle connaît le chiffre
   d'une période passée, celui de sa comptabilité ou d'un logiciel, elle
   valide le KPI en SQL qui le donne (`kpi_sql_valider`, ou au cockpit) :
   l'installation le recalcule chaque jour, et dit s'il ne tombe plus juste.
   Elle répond aux demandes de l'équipe, au cockpit (« Demandes ») ou dans
   son Claude, et lui dit laquelle traiter.
   **Qui tient les clés**, depuis le dépôt : les deux apports de la
   personne qui a installé sont formalisés et réemployés par un second
   agent ; cette personne sait lire et écrire la doctrine
   vivante — au
   cockpit (« Règles et cap »), ou par
   `.venv/bin/python -m core.doctrine_core lire` et `ecrire` —, suivre
   une règle proposée jusqu'à sa décision (`demandes`), faire nommer les
   responsables d'un groupe par un superadmin, faire traiter par son agent
   une demande de l'équipe (`CLAUDE.md`, § 2),
   intégrer un tableau partagé par une équipe (`CLAUDE.md`, § 3), lancer
   la synchro du core, lire la santé et le rapport de conformité.
10. **La recette datée** dans `docs/analyses/AAAA-MM-JJ-recette.md` : ce qui
    a été joué, ce qui a tenu, ce qui a échoué et ce qui a été corrigé —
    des rôles, jamais un nom ; aucun extrait qui révélerait une donnée
    confidentielle.
11. **L'instance branchée au control plane** : la télémétrie reçue
    (`python3 -m core.telemetry_core push --json` rend une réponse du
    control plane) et un premier rapport de conformité rangé (la carte
    « Conformité » du menu de compte le montre). La table du rapport existe
    alors : le profil qui doit le lire la reçoit, table seule, par la
    commande de son lecteur que l'installation a jouée, rejouée avec
    `--lit-table` — le plan d'abord, `--oui` avec le oui du client ; il
    écrit chaque schéma dans le mode du serveur qu'il lit et dit
    (`partial_revokes` : échappé s'il est inactif, tel quel s'il est actif),
    et répare un schéma accordé dans l'autre forme —, puis `base_core
    verifier` à 0 et la carte « Conformité » ouverte sous un compte de ce
    profil :

    ```bash
    .venv/bin/python -m core.base_core utilisateur <nom> --lit dwh_<domaine> --lit-table etl_meta.conformite_reports --env BI_DB_<NIVEAU>
    ```

## Les pièges connus

La calibration :

- Une indépendance ne se fabrique pas en réécrivant la même requête.
- Un rejeu qui dérive se trompe d'abord — périmètre oublié, mois partiel,
  comptes de test. Si le monde a changé : re-mesure, re-date, journal.
  Jamais on ne déplace la cible pour faire passer le rejeu.
- Un chiffre que l'entreprise tient pour confidentiel ne va pas dans le
  dépôt, même en calibration : un autre chiffre réconcilié fait la preuve.
- Un ratio se calcule sur les sommes de la période, un solde se lit à sa
  fin, une période ne se compare qu'à une période close et couverte : les
  familles `ratio-discipline` et `partial-periods` (`docs/method/traps/`).
- Rendre une carte périodique en changeant sa valeur canonique (un autre
  mois, une autre fenêtre) fait dériver sa calibration et son historique :
  la canonique reste le dernier mois plein, ou ce qu'elle était.

La doctrine :

- Une convention qui change s'écrit datée, l'ancienne restant vraie pour
  sa période : une doctrine réécrite en place fausse les chiffres passés
  sans que personne ne le voie. En base, c'est une version qui complète
  l'ancienne (relation `complete`) avec sa validité (`--valide-du`,
  `--valide-au`), jamais `remplace` : une version remplacée cesse d'être
  en vigueur, sa période comprise.
- Une prescription retrouvée par recherche dans le CHANGELOG du core ne
  s'applique pas pour autant : la méthode courante fait autorité.

La recette :

- Une batterie jouée par l'installateur seul ne prouve rien au client :
  elle se joue devant lui.
- Une connaissance « partagée » dans une conversation ne l'est pas : seul
  le réemploi par un autre agent, dans une session neuve, le prouve.
  Annoncer un partage qui n'a pas eu lieu est la faute la plus coûteuse :
  elle se découvre au prochain usage.
- Pas de recette avec un contrôle requis rouge ou une preuve manquante.

## Ce qui le prouve

Le rejeu de calibration sort à 0 sur des chiffres réconciliés ; la
vérification complète sort à 0 ; la recette est datée dans
`docs/analyses/`, sans rien de nominatif.

```bash
.venv/bin/python -m core.calibration_core replay     # 0 : les chiffres réconciliés tiennent
python3 -m core.doctrine_core etat                   # ce que le fichier porte encore : à remplir, à confirmer, renseignée, en base
.venv/bin/python -m core.verifier --production --recette --url https://<domaine> --cle-env <VARIABLE>
```

La vérification de production joue la calibration réelle, la doctrine
vivante en base, les droits de chaque profil et un cadre sans `[ADAPTER]` ;
`--recette` y ajoute la recette datée. Puis un commit de la recette.
