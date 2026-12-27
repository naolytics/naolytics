# La preuve par le MCP

Ce qu'elle prouve : un salarié, dans Claude, sans le code source ni le
dépôt, obtient la réponse de SON entreprise — le chiffre, sa définition,
la règle qui s'applique — sous les droits de son compte. C'est ce que
l'installation livre ; le reste en est le moyen.

## Brancher

- Le connecteur : `https://<adresse du cockpit>/mcp`, ajouté comme
  connecteur personnalisé dans Claude (l'app ou claude.ai), tel que l'aide
  de Claude le dit le jour où tu l'écris. L'adresse exacte se copie dans
  le cockpit en ligne (« Mon compte › Claude › Connecter Claude ») —
  jamais une adresse du poste : Claude ne joint pas 127.0.0.1.
- La connexion : la page d'autorisation du cockpit demande l'email et le
  mot de passe du compte ; rien d'autre.
- Par le seul connecteur : aucun fichier joint, et rien de lu dans le
  dépôt pour répondre. Pendant l'installation, la personne peut poser sa
  question dans la session où tu installes, pourvu que la réponse vienne
  du connecteur ; pour un salarié, c'est une conversation neuve, sans
  dépôt. Claude ne lit l'entreprise que par le connecteur.

## La question

Pendant l'installation, c'est la personne qui installe qui la pose : à
l'étape 2, le brief de l'instance ; à l'étape 3, une question sur la
première source arrivée. Ensuite, une question qu'un responsable d'unité
se pose sur son onglet — ou une des questions de la direction, écrites mot
pour mot. Tu la choisis avec la personne ; c'est elle qui la pose, dans
ses mots, avec son compte. La recette rejoue la preuve sur les questions
de la direction (`reference/consolider.md`).

## Ce que la réponse porte

- le chiffre — identique à celui du cockpit quand une carte le porte ; à
  l'étape 3, aucune carte n'existe encore : il vient de l'entrepôt, lu
  par `read_sql` ;
- sa période et sa fraîcheur ;
- sa source : le KPI, la table ;
- sa limite de vérification : avant sa calibration, le MCP dit
  qu'aucune ne le confirme, et Claude le présente comme calculé, pas
  comme vérifié ;
- la règle de la doctrine qui s'applique — une définition, un piège, une
  décision datée ;
- ce que les données ne disent pas, écrit comme tel.

Puis une question hors des droits du profil du compte : Claude ne voit
pas la donnée, et le dit.

## Illustration

Ce qu'une réponse porte, pas une question à poser : la tienne vient de
la direction de l'entreprise.

<!-- illustration -->
> **Question** — le directeur général, dans Claude : « Combien de clients
> avons-nous perdus en août, et pourquoi le CRM dit-il autre chose ? »
>
> **Réponse** — « 14 clients résiliés en août 2026 (mois clos). Source :
> le KPI `resiliations_mois`, table `dwh_ventes.abonnements`, calculé le
> 01/09/2026 à 04:10 — calculé, pas encore vérifié : aucune calibration ne
> le confirme. Le CRM en compte 17 : il garde 3 comptes internes,
> exclus par la règle « Comptes de test », décidée par la direction
> financière le 12/06/2026. Hors de portée : le motif des résiliations
> n'est pas saisi dans les données. »
<!-- /illustration -->

Rien n'a demandé le code : Claude a lu la doctrine (`brief`), le KPI
(`kpi`) et, au besoin, l'entrepôt (`read_sql`), par le MCP, sous le
profil du compte. Tu notes au carnet que la question a été posée et que
la réponse est venue par le connecteur — jamais la réponse : le carnet
est versionné, et un chiffre n'entre pas au dépôt. Quand une carte porte
ce chiffre, un écart avec le cockpit se corrige avant de clore, et se
note par sa cause.
