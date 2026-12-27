# Construire une démonstration

La démonstration n'est pas une étape de l'installation : celle-ci se fait
en ligne, sur les vraies données, et rien n'y tourne sur le poste. Une
démonstration se construit à part, quand on veut montrer le cockpit à une
entreprise qui n'a encore rien branché — une présentation, un essai avant
de décider. C'est le cockpit de l'entreprise tel qu'elle l'aurait : ses
onglets à l'image de son organisation, ses mots, ses outils, et dans
chaque onglet un premier tableau, avec des chiffres inventés à son échelle
et marqués comme tels. Elle tourne sur le poste sans rien brancher — une
base SQLite de démonstration que le châssis lit comme son MySQL —, dans un
dépôt qui ne sert qu'à elle : une instance en production ne repasse
jamais en démonstration, et un chiffre inventé ne côtoie jamais un vrai.

## 1. Comprendre l'activité

Avant de construire, tu comprends. Avec l'accord du client, tu lis ce qui
est public — son site, ce que l'entreprise publie d'elle-même —, puis tu
l'interroges sur ce qui te manque, avec les questions que tu juges
utiles, par petites séries. Tu ne lui demandes pas ce que tu viens de
lire : tu le lui fais confirmer d'une phrase.

Ce qu'il te faut pour construire, pas davantage :

- ce que fait l'entreprise, pour qui, et ce qui la fait vivre ;
- son organisation : ses unités — business units, directions, équipes —
  et le rôle qui dirige chacune ;
- son échelle, en ordres de grandeur ;
- ses outils — les logiciels où vit son activité — et les objets qu'ils
  portent ;
- les mots qu'elle emploie pour ces objets ;
- ce que sa direction et chaque responsable d'unité regardent, ou
  regarderaient s'ils le pouvaient.

Ce que tu déduis sans l'avoir entendu reste une hypothèse, et se marque
comme telle.

## 2. Ce qui n'entre jamais

Aucune donnée réelle : ni export, ni extrait, ni capture, même offerts
pour « faire réaliste ». Les chiffres sont inventés, à l'échelle dite ou
supposée, et chaque écran le dit. Rien de nominatif : ni client, ni
salarié, ni fournisseur réels — des identifiants ou des noms visiblement
fictifs.

## 3. Les données inventées — `demo/construire.py`

Le squelette en livre une version générique (une table d'activité sur
vingt-cinq mois) : tu la RÉÉCRIS pour cette entreprise. Lis d'abord
`demo/README.md` et le module d'exemple `bi/kpis/exemple.py`.

- Des tables qui imitent les objets de ses outils, nommées dans son
  vocabulaire, avec l'historique qu'il faut pour que les tableaux de ses
  unités aient un sens (vingt-cinq mois : « 12 mois » et sa comparaison pleins, plus
  le mois en cours), une saisonnalité
  plausible, des volumes à son échelle.
- Un tirage déterministe (une graine fixe) : les mêmes chiffres à chaque
  reconstruction.
- Tu peux y placer un piège plausible d'une famille générique — des
  comptes internes mêlés aux vrais, un mois partiel —, marqué comme
  exemple : c'est ce qui montre au client à quoi sert la doctrine.
- Le script réécrit garde la reconstruction EN PLACE du gabarit : dans
  une seule transaction, il remplace ses seules tables (`DROP` puis
  `CREATE`) et vide le cache des KPI ; les tables du châssis — le premier
  compte, l'historique, les notes — restent.
- Après une réécriture, relance `python3 demo/construire.py`. Ne supprime
  JAMAIS `demo/demo.sqlite` : il porte le premier compte que le client
  vient de créer, et l'effacer le lui ferait recréer. Le fichier est
  ignoré par git ; il ne se reconstruit de lui-même au démarrage que s'il
  manque.

## 4. Les onglets et leurs premiers tableaux

- Les entrées suivent l'organisation : une porte par unité, ses onglets
  par équipe ou par périmètre, jamais au nom d'une personne
  (`reference/premier-jet.md`, « La forme »).
- Dans chaque onglet, le premier tableau que tu construis seul, à la place
  de qui dirige l'unité (`reference/premier-jet.md`) : peu de cartes,
  celles qu'il ouvrirait le plus souvent.
- Un module par unité, `bi/kpis/<domaine>.py`, sur le modèle de
  `bi/kpis/exemple.py` : `KPIS`, `PLACEMENT`, `SOURCES` (les tables de
  démonstration qu'il lit, `main.<table>` ; elles deviendront des
  `dwh_<domaine>.<table>` sur l'entrepôt), `EXPLICATION`. L'explication
  dit que les chiffres sont inventés et que le tableau est un premier jet
  de l'agent, à revoir avec son responsable.
- Le SQL s'écrit en MySQL, comme sur l'entrepôt : la base de
  démonstration le traduit, avec les paramètres du contexte passés comme
  dans l'exemple (`%s`, `%(nom)s` ; un `%` littéral se double). Ses écarts
  connus sont dans la docstring de `core/demo_core.py` — la division
  entière (`x * 1.0 / y`), les `Decimal` (`float()`), le `GROUP BY`
  complet que le serveur managé exigera : écrits ainsi dès la
  démonstration, les KPI tournent tels quels sur l'entrepôt, à leurs tables
  près. `python3 -m core.demo_core requete "SELECT …"` essaie une requête ;
  chaque module se vérifie en servant ses cartes, pas en le relisant.
- `bi/registry.py` : les onglets (`TABS`), les modules (`MODULES`), et les
  PORTES — six au plus —, une par unité, chacune avec la question que se
  pose probablement qui la dirige, et la note de chaque onglet
  (`TAB_NOTES`) qui le dit premier jet. Ce sont des hypothèses, que
  l'entreprise confirme ou corrige en regardant.
- Le cockpit marque lui-même chaque carte « Exemple » et affiche
  « Démonstration · chiffres inventés » tant que `.doctrine.json` porte
  `"demo": true` ; `calibration.json` reste sans chiffre (`"kpis": []`) :
  un chiffre inventé ne se calibre pas.

## 5. La marque

Le nom est déjà posé dans `web/index.html`. Les couleurs de l'entreprise,
relevées avec son accord sur ce qu'elle publie, vont dans
`web/instance.css`, en jetons — tous, en clair et dans les deux blocs
sombres du gabarit (`:root:not([data-theme="light"])` sous la requête du
système, et `:root[data-theme="dark"]`) ; aucune couleur ailleurs. Le logo,
s'il est remis : `python3 -m core.marque_core poser <image>`. C'est une
marque provisoire.

## 6. Le premier jet de la doctrine

`docs/00-instance.md` reçoit ce que tu sais : le métier en dix lignes,
l'organisation dans sa section « L'organisation » (le titre exact,
`## L'organisation`, juste après le métier), la mission telle que tu la
comprends (marquée « hypothèse »), les mots entendus, les outils cités
(déclarés par le client), qui décide de quoi si tu l'as appris. Ce que tu
as déduit porte le mot « hypothèse » — le cockpit le montre « à
confirmer ». Là où tu ne sais rien, l'`[ADAPTER]` reste.

## 7. Démarrer et montrer

```bash
python3 -m core.installation_core environnement           # le .venv, Python 3.10 ou plus
.venv/bin/python -m bi.server                             # en arrière-plan ; 127.0.0.1:8000
curl -s localhost:8000/healthz
curl -s -o /dev/null -w '%{http_code}\n' localhost:8000/api/meta    # 401 : personne n'entre sans compte
.venv/bin/python -c 'from bi.registry import load_kpis; k, e, _ = load_kpis(); print(len(k), "KPI,", len(e), "erreur(s) de chargement")'
```

Le serveur répond, sa porte est fermée à qui n'a pas de compte, les KPI
se chargent sans erreur : la personne ouvre `http://localhost:8000`. Le
cockpit de démonstration demande lui aussi un compte : à la première
ouverture, l'écran « Créer le premier compte » — son email, un mot de
passe qu'elle choisit deux fois ; tu ne le vois ni ne le demandes. Puis tu
parcours le cockpit avec elle — chaque onglet et son premier tableau, ce
qui est inventé, ce qui est déjà vrai (la méthode, « Règles et cap »).
Ce premier compte vit dans le fichier de la démonstration — une
reconstruction le garde — : il ne vaut pas pour une installation, où le
premier compte se crée en ligne, par le lien d'ouverture.

Un commit de la démonstration : le crochet le juge. Rien n'est poussé.
