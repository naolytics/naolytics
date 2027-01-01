"""Le socle du serveur BI — le châssis (MANAGED par doctrine-core).

Le socle sert les routes communes à toute instance ; l'instance ne garde
que le BRANCHEMENT (docs/method/methode.md, § 6) — ses routes propres et
cet appel, dans `bi/server.py` :

    server_core.monter_socle(app, {
        # exigées (ValueError pour les deux premières, KeyError sinon) :
        "conn_factory": cache._conn,        # LA fabrique de connexion de l'instance
        "garde": [],                        # les Depends de /api/rapports* (voir plus bas)
        "web_dir": ROOT / "web",
        "get_ctx": get_ctx,
        "kpis": KPIS,
        "cache": cache,
        "auteur": lambda: ...,              # l'auteur d'une note quand aucun compte n'est lu
        # lues si elles sont là :
        "root": ROOT,                       # la racine de l'instance (sinon le répertoire courant)
        "load_errors": LOAD_ERRORS,
        "tabs": TABS, "tab_notes": TAB_NOTES,
        "portes": PORTES, "outils": OUTILS,
        "variantes": VARIANTES, "couloirs": COULOIRS,
        "syncs": _last_syncs,
        # optionnels : "meta_extra": callable → dict fusionné dans /api/meta ;
        # "ctx_refresh": callable pour le contexte du recalcul global ;
        # "refresh_delai_s": refroidissement entre deux recalculs (300) ;
        # "refresh_carte_delai_s": l'âge en deçà duquel « Recalculer » une
        #   carte sert son cache (30) ;
        # "badge": callable → ce que /api/meta dit du badge connecté (clé `badge`) ;
        # "public": chemins laissés sans compte, en plus de ceux du socle
        #   (`/healthz` en est déjà ; un chemin finissant par « / » est un préfixe) ;
        # "log": callable(message), le journal du serveur (stderr sinon) ;
        # "meta_db": le nom de la base méta (sinon celui de `db_core.meta_db`) ;
        # "visibilite": la mesure des droits, quand ce n'est pas celle
        #   d'`information_schema` (la démonstration : `demo_core.visibilite(ROOT)`).
    })

`garde` se déclare toujours, vide comprise : les rapports servent le
rapport de conformité entier, et dire qui le lit est une donnée d'entrée.
`[]` affirme que la porte des comptes suffit — le socle exige en plus que
le profil du lecteur prouve `meta:conformite_reports` ; une instance qui
restreint davantage passe ses propres `Depends` (par exemple
`[Depends(ma_garde)]`, une garde qu'elle écrit). Le socle construit
lui-même, depuis la fabrique, l'état de la synchro (`sante`), le verdict
de la licence, le dernier rejeu de calibration et les rapports ; le
dialecte se déduit de la connexion. Ses refus au démarrage : la docstring
de `monter_socle`.

Ce que le socle tient, et où chaque règle se lit :

- la porte des comptes — un cookie de session ou une clé d'API sur chaque
  requête, 401 sans : `_Porte`, les chemins publics (`_PUBLICS_EXACTS`),
  `_monter_comptes` ; le premier compte, par le lien d'ouverture — ou,
  sans code, sur le poste seulement : `_requete_du_poste` ;
- la licence — 402 sous `/api/`, une route de l'instance comme les
  autres ; la licence n'empêche jamais le démarrage : `_Licence`,
  `_LICENCE_LIBRES_*`, `_monter_licence` ;
- les gestes du dirigeant relayés au control plane, aux superadmins
  seuls — l'abonnement (`_monter_licence`) et les invitations
  (`_monter_invitations`) ; leurs refus : `_relais_cp` ;
- la valeur d'une carte sous le profil du compte, « Recalculer » et le
  recalcul de fond d'une valeur périmée (`recalcul_de_fond` dans
  `.doctrine.json` l'éteint) : `_monter_kpi`, `juger` ;
- l'explication d'un KPI, depuis son module : `_monter_explication` ;
- la période : `_monter_periode`, les bornes `PERIODE_*` ;
- `/api/meta`, ce que le front lit au chargement — une vue s'y éteint par
  `.doctrine.json` (`"vues": {"doctrine": false}`) : `_monter_meta` ;
- les vues du cockpit et la doctrine vivante : `_monter_vues` ;
- les KPI en SQL : `_monter_kpi_sql`, et leur valeur dans `_monter_kpi`
  (`_kpi_sql`) ;
- ce que veulent dire les tables et leurs champs, pour qui fait évoluer la
  BI : `_monter_donnees` ;
- les tableaux et « Mon espace » : `_monter_tableaux` ;
- les profils de droits, dont les gestes ne se font que sur le poste :
  `_monter_profils` ;
- la page « MCP » de l'administration : `_monter_mcp` ; le recalcul global :
  `_monter_recalcul` ; les rapports : `_monter_rapports` ; l'historique et
  les notes : `_monter_magasin` ; l'index et les statiques :
  `_monter_statiques`.

Ce que l'instance appelle aussi :

- `garde_sources("schema.table")`, en `dependencies=` d'une route locale
  qui sert des données lues sous le badge (un export, un PDF) ;
- `console_sql(request, _lecteur, doctrine.check)`, la réponse de sa
  console SQL ; `erreur_console(e)`, celle d'un schéma qui ne se lit pas ;
- `RefusSocle(statut, message)`, pour qu'un refus d'une route locale se
  lise comme ceux du socle ;
- `port_poste()` et `port_libre(port)`, dans le `main()` de `bi/server.py`.

Les aides que le MCP importe d'ici sont groupées sous leurs titres : la
mesure des droits, la doctrine vivante montrée, les KPI en SQL servis,
les tableaux servis.

Import FastAPI PARESSEUX : le module peut être importé par un worker.
"""
import base64
import hashlib
import inspect
import json
import mimetypes
import os
import re
import sys
import threading
import time
import unicodedata
from datetime import date, datetime, timedelta
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote

from core import (abonnement_core, cache_core, champs_core, comptes_core, contribution_core,
                  db_core, demandes_core, doctrine_core, kpi_sql_core, kpi_store_core,
                  licence_core, liens_core, parrainage_core, periode_core, references_core,
                  registry_core, secret, tableaux_core, tables_calculees_core, visibilite_core)
# Le juge de la licence s'importe EN DUR, comme les comptes : par `_voisin`,
# un module absent rendrait None, et la porte de la licence s'ouvrirait
# (fail-open). Les deux voyagent dans le même bundle. La lecture des clés
# (`sync.licence`) et du marqueur ne sert ici qu'à décider d'ÉCRIRE le
# fichier du poste, jamais à juger : le verdict reste au juge.
from core.sync import (applier as _sync_applier, config as _sync_config, licence as _sync_licence,
                       migrations as _sync_migrations)

_MOIS_RX = re.compile(r"^\d{4}-(0[1-9]|1[0-2])\Z")       # `\Z` : pas de saut de ligne final
# Les corps des gestes des moteurs — `_CORPS_MAX`, `_CORPS_VERSION_MAX`,
# `_CORPS_KPI_SQL_MAX`, `_CORPS_TABLEAU_MAX` : `_lire_borne` refuse
# au-delà, avant de lire la requête en entier. Chacune laisse passer la
# plus longue entrée que son moteur accepte, même entièrement échappée en
# JSON (`\uXXXX`, 12 octets au pire par caractère hors du plan de base,
# paires comprises).
#
# Une demande : 4 000 caractères (`demandes_core`).
_CORPS_MAX = 64 * 1024
# Une version de la doctrine vivante : quelque 39 000 caractères
# (`doctrine_core` : texte 8 000 — 20 000 pour une section du cadre —,
# mesure 8 000 + 2 000, 64 sources de 129, titre, ancre, dates, remplace).
_CORPS_VERSION_MAX = 512 * 1024
# Les entrées de la doctrine vivante que « Règles et cap » reçoit au plus :
# les plus prioritaires (la précédence, puis les plus récentes) ; au-delà,
# la charge dit `tronque` et l'agent lit le reste (`doctrine_lire`).
_VIVANTE_MAX = 1000
# Les versions de la doctrine vivante — toute son histoire, 1 000 entrées
# font quelque 27 Ko — se relisent au plus une fois par `_VERSIONS_TTL_S`
# secondes : « Règles et cap », l'historique d'une ancre et les pièges que
# la console SQL rappelle à chaque requête en dérivent. Une
# écriture du cockpit l'oublie aussitôt ; une écriture d'ailleurs (le MCP,
# la CLI, un autre processus) se lit au plus 30 s après.
_VERSIONS_TTL_S = 30
# Le corps des routes des comptes (`corps()`), lu borné lui aussi : 8 Kio
# sur les chemins publics — ce que n'importe qui atteint sans compte — et
# sur les routes dont le corps tient en quelques champs courts (un email, un
# mot de passe, un code y tiennent cent fois) ; 1 Mio sinon. Les routes de
# chaque borne : la docstring de `corps()` ; deux routes des profils
# (`lire_corps`) prennent aussi les 8 Kio.
_CORPS_PUBLIC_MAX = 8 * 1024
_CORPS_COMPTE_MAX = 1024 * 1024
# Une définition de KPI en SQL : quelque 22 300 caractères
# (`kpi_sql_core` : requête 20 000, description 2 000, titre 190, unité 48,
# clé 56, forme, portée).
_CORPS_KPI_SQL_MAX = 320 * 1024
# Ce que veulent dire une table et ses champs : deux cents champs nommés et
# décrits y tiennent (`champs_core.CHAMPS_PAR_ECRITURE`).
_CORPS_CHAMPS_MAX = 1024 * 1024
# La requête de la console SQL (`doctrine_core.LECTURE_MAX` caractères).
_CORPS_CONSOLE_MAX = 1024 * 1024
# Les définitions courantes des KPI en SQL se relisent au plus une fois par
# `_KPI_SQL_TTL_S` secondes : `/api/meta` (chaque page), la liste et la
# visibilité d'une clé `sql_` (ses notes, son historique) en dérivent.
# Une écriture du cockpit l'oublie aussitôt ; une écriture d'ailleurs (le
# MCP, un autre processus) se lit au plus 30 s après — la valeur d'un KPI,
# elle, relit toujours sa définition.
_KPI_SQL_TTL_S = 30
# Les KPI en SQL que `/api/meta` et `/api/kpisql` servent au plus (les
# premiers par titre) ; au-delà, la charge dit `kpis_sql_tronque` ou
# `tronque`.
_KPIS_SQL_MAX = 500
# Un geste sur un tableau : quelque 5 000 octets (`tableaux_core` :
# un titre de 120 caractères, 48 cartes de 64, la portée, le domaine, une
# clé) ; 16 Kio lui laissent sa marge, doublons d'une liste compris (le
# moteur les ôte).
_CORPS_TABLEAU_MAX = 16 * 1024
# Les tableaux qu'une réponse sert au plus — `GET /api/tableaux` et
# `/api/meta`, dans l'ordre du moteur (les officiels, puis les partagés, puis
# les siens) ; au-delà, la charge dit `tronque` (`tableaux_tronque`).
_TABLEAUX_MAX = 500
# Le 503 d'une écriture de tableau qui touche des cartes qui ne se jugent pas
# (les droits du profil non mesurables, une preuve sans réponse) : une carte
# qu'on ne sait pas juger n'entre pas, et un 422 « pas une carte que ton
# profil voit » dirait faux ; une carte qui PARTIRAIT (`retirer_masquees`) sans
# un « non » sûr ne part pas davantage — elle partirait pour tous ; et une
# carte d'un officiel qui ne se juge pas n'est pas « que ton profil ne voit
# pas ».
_TABLEAU_SANS_DROITS = ("les droits de ton profil n'ont pas pu être vérifiés (%s) : rien n'est "
                        "enregistré — à faire : réessaie dans quelques minutes, ou signale-le à la "
                        "personne qui maintient l'installation")
# Le 404 d'un ordre de « Mon espace » quand le compte n'en a pas (rien
# d'épinglé, ou retiré entre-temps) : il n'y a rien à ranger.
_ESPACE_ABSENT = ("espace : « Mon espace » n'existe pas encore, aucune carte n'y est épinglée — à "
                  "faire : clique sur le titre d'une carte, puis sur « Ajouter à Mon espace », et "
                  "recharge la page")
# Le 503 d'une écriture de la doctrine vivante quand les droits du profil de
# l'écrivain ne se mesurent pas — avant l'écriture comme pendant.
_ECRITURE_SANS_DROITS = ("les droits de ton profil n'ont pas pu être vérifiés : rien n'est "
                         "enregistré, car ta version ne pourrait pas être comparée aux règles en "
                         "vigueur — à faire : réessaie dans quelques minutes, ou signale-le à la "
                         "personne qui maintient l'installation")
# Le 503 d'une VALIDATION (le circuit des règles) : la règle s'écrit sous le
# profil de son auteur, et c'est lui qui ne se mesure pas.
_VALIDATION_SANS_DROITS = ("les droits de son auteur n'ont pas pu être vérifiés : rien n'est "
                           "enregistré, et la demande reste à décider — à faire : réessaie dans "
                           "quelques minutes, ou signale-le à la personne qui maintient "
                           "l'installation")
# Le 503 d'une validation par une clé d'API, qui exige une relecture : ce que
# lit le profil de qui DÉCIDE ne se mesure pas.
_RELECTURE_SANS_DROITS = ("les droits de ton profil n'ont pas pu être vérifiés : rien n'est "
                          "enregistré, car tu déciderais sans voir tout ce qui touche ce sujet — à "
                          "faire : réessaie dans quelques minutes, ou signale-le à la personne qui "
                          "maintient l'installation")
# Le 501 de la même validation quand le moteur de la relecture manque.
_SANS_RELECTURE_ICI = ("relecture : il manque une mise à jour à ce cockpit pour relire une règle, "
                       "et une clé d'API n'en accepte aucune sans cette relecture — à faire : "
                       "l'accepter dans le cockpit, ou le dire à la personne qui maintient "
                       "l'installation")
# Le 503 d'une écriture de KPI en SQL quand les droits du profil de
# l'écrivain ne se mesurent pas : son titre ne se compare qu'aux KPI
# officiels que ce profil lit — sans mesure, rien ne se juge, et une
# écriture ne se décide pas sur un « rien ».
_KPI_SQL_SANS_DROITS = ("les droits de ton profil n'ont pas pu être vérifiés : rien n'est "
                        "enregistré, car ce titre ne pourrait pas être comparé à ceux des KPI "
                        "officiels — à faire : réessaie dans quelques minutes, ou signale-le à la "
                        "personne qui maintient l'installation")
# Sans compte, ces chemins répondent quand même : la page (qui affiche la
# connexion), ses statiques, la connexion elle-même, l'activation d'un
# compte par son lien (le CODE est la capacité : `_monter_comptes`), le
# premier compte (que crée le porteur du lien d'ouverture — le code, là
# aussi — ou, sans code, le poste seul : `_requete_du_poste`), les portes
# qui ont leur propre identité (MCP, OAuth), et la sonde de santé de la
# plateforme.
# `/healthz` ne touche jamais la base (convention du squelette) : public
# par défaut, la sonde de la plateforme ne reçoit pas un 401 qui ferait
# refuser chaque déploiement d'une instance qui ne le déclare pas dans
# `public` ; une instance qui ne la sert pas répond 404, comme sans porte.
_PUBLICS_EXACTS = ("/", "/mcp", "/api/session", "/favicon.ico", "/healthz",
                   "/api/activation", "/api/activation/etat", "/api/premier-compte",
                   "/api/premier-compte/ouverture")
_PUBLICS_PREFIXES = ("/static/", "/.well-known/", "/oauth/", "/mcp/")
# Le poste de l'installation, tel que le juge `_requete_du_poste` : les noms et
# adresses de la boucle locale.
_BOUCLE = ("127.0.0.1", "::1", "localhost")
# Les en-têtes qu'un mandataire ajoute — un proxy, un tunnel, la plateforme.
# Un navigateur n'en envoie aucun.
_EN_TETES_MANDATAIRE = ("x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "forwarded",
                        "x-real-ip", "cf-connecting-ip", "true-client-ip", "x-client-ip", "via")
# L'adresse du cockpit sur le poste (`bi/server.py`, `main()`) : 127.0.0.1, sur
# le port `BI_PORT_POSTE` (8000 par défaut) — une variable propre au poste,
# qui ne bascule pas en mode plateforme comme `PORT`.
_ADRESSE_POSTE = "http://127.0.0.1:8000"
PORT_POSTE_ENV = "BI_PORT_POSTE"


def port_poste(environ=None):
    """Le port du cockpit sur le poste : `BI_PORT_POSTE` s'il est un port
    valable (1 à 65535), sinon 8000."""
    e = os.environ if environ is None else environ
    try:
        port = int(str(e.get(PORT_POSTE_ENV) or "").strip())
    except ValueError:
        return 8000
    return port if 0 < port < 65536 else 8000


def port_libre(port, hote="127.0.0.1"):
    """Vrai si le serveur du poste peut écouter sur `hote:port` — l'essai
    que `bi/server.py` fait AVANT de lancer uvicorn, pour dire « le port est
    pris » en clair plutôt qu'une trace.

    L'essai se lie comme uvicorn se liera : avec `SO_REUSEADDR`. Sans lui,
    un port que le serveur précédent vient de rendre — une connexion du
    navigateur fermée côté serveur reste 30 à 60 s en TIME_WAIT — se dirait
    « pris » alors qu'uvicorn s'y lierait sans peine : l'enfant relancé par
    `recharge_core` sortirait aussitôt, et le cockpit resterait éteint
    jusqu'au changement suivant. Un serveur qui ÉCOUTE sur ce port refuse
    toujours l'essai (ni Linux ni macOS ne lient deux sockets à l'écoute
    sans `SO_REUSEPORT`)."""
    import socket
    with socket.socket() as essai:
        essai.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            essai.bind((hote, int(port)))
        except OSError:
            return False
    return True


def _adresse_poste(request=None):
    """L'adresse du cockpit sur le poste, pour les messages : le port que
    sert ce serveur quand c'est celui du poste (`PORT` absent), sinon celui
    du poste déclaré (`port_poste`)."""
    port = None
    if request is not None and not os.environ.get("PORT"):
        serveur = request.scope.get("server") or (None, None)
        if serveur[0] in ("127.0.0.1", "::1"):
            port = serveur[1]
    return "http://127.0.0.1:%s" % (port if isinstance(port, int) and port > 0 else port_poste())


_voisin = db_core.voisin


# La migration qui a fait des comptes la seule porte (`gate.checks`,
# `MIGRATIONS_BLOQUANTES`).
_MIGRATION_COMPTES = "0.49.4"


def _comptes_non_migres(root):
    """Vrai pour une instance dont le marqueur dit que la migration 0.49.4
    n'est pas confirmée (`migrations_done` sous elle : la mesure même du
    harnais et de `core.sync migrated`) — son déploiement précédent sert
    peut-être encore, avec son ancienne porte. Sans
    marqueur lisible, ou sans version posée : faux — ce n'est pas une
    instance en migration, et une base sans compte n'y ouvre rien sans le
    code du lien d'ouverture."""
    try:
        marqueur = _sync_applier.read_marker(root)
        if not isinstance(marqueur, dict) or not marqueur.get("core_version"):
            return False
        return bool(_sync_migrations.pending([(_MIGRATION_COMPTES, "")],
                                             marqueur.get("migrations_done")))
    except Exception:  # noqa: BLE001 — marqueur illisible : pas une migration à tenir
        return False


def moteur_mcp(app):
    """Le moteur MCP monté dans cette app, ou None — le PONT managé :
    `mcp_core.Engine.mount_into(app)` pose `app.state.doctrine_mcp`, et le
    socle le lit à l'appel. Jamais un import de `mcp_core` ici : il tire le
    SDK `mcp`, absent d'un worker ou d'un Python 3.9, et le cockpit doit
    démarrer sans lui."""
    etat = getattr(app, "state", None)
    return getattr(etat, "doctrine_mcp", None) if etat is not None else None


def oublier_connexions_mcp(app, journal=None):
    """Une route du socle vient de révoquer des jetons — peut-être une
    connexion Claude (nature `oauth`) : le moteur MCP monté ici oublie les
    verdicts « vivant » qu'il garde (`Engine.oublier_connexions()`, par le
    pont `moteur_mcp`) et relit la base au prochain appel — la coupure vaut
    tout de suite, pas au bout de son TTL. Sans moteur dans ce processus (un
    serveur MCP lancé à part), rien : il relit la base sous dix secondes.
    Jamais une panne ici ne fait échouer la révocation, déjà écrite."""
    oublier = getattr(moteur_mcp(app), "oublier_connexions", None)
    if not callable(oublier):
        return
    try:
        oublier()
    except Exception as e:  # noqa: BLE001 — la révocation est en base : le TTL la rattrape
        if journal is not None:
            journal("mcp : connexions non oubliées (%s)" % type(e).__name__)


def _journal(cfg):
    return cfg.get("log") or (lambda m: print(m, file=sys.stderr))


def _refus_du_corps(request):
    """→ None si le corps d'un POST peut se lire, sinon la raison du refus
    (`"type"` ou `"site"`). C'est la défense contre la requête glissée
    depuis un autre site, pour la connexion, l'administration des comptes
    et les demandes — deux conditions :

    - le type MIME EXACT `application/json`, paramètres ôtés : un test de
      sous-chaîne laisserait passer `text/plain; application/json`, que le
      navigateur range parmi les types « simples » et envoie de n'importe
      quel site sans préambule CORS ;
    - la requête ne vient pas d'un autre site (`_d_un_autre_site`)."""
    ct = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
    if ct != "application/json":
        return "type"
    if _d_un_autre_site(request):
        return "site"
    return None


def _d_un_autre_site(request):
    """La requête vient-elle d'un autre site ? `Sec-Fetch-Site` absent (un
    client en ligne de commande, le MCP, un vieux navigateur), `same-origin`
    ou `none` (une saisie directe) : non — `same-site` compte comme un autre
    site — un sous-domaine voisin compromis porte le cookie SameSite=Lax,
    pas l'autorité du cockpit. La garde des gestes SANS corps (un
    `DELETE`) ; ceux qui en ont un passent par `_refus_du_corps`, qui
    l'applique aussi."""
    site = (request.headers.get("sec-fetch-site") or "").strip().lower()
    return site not in ("", "same-origin", "none")


def _hote_de(entete):
    """Le nom d'hôte d'un en-tête `Host`, sans son port, en minuscules :
    `[::1]:8000` → `::1`, `localhost:8000` → `localhost`."""
    h = (entete or "").strip().lower()
    if h.startswith("["):
        return h[1:].split("]", 1)[0]
    return h.rsplit(":", 1)[0] if h.count(":") == 1 else h


def _requete_du_poste(request):
    """→ None si la requête vient du POSTE de l'installation — la personne
    devant le cockpit lancé par `bi/server.py` —, sinon la raison du refus,
    en quelques mots (pour le journal). Quatre conditions, toutes : une
    seule ne prouve rien.

    - `PORT` absent : posé, le serveur écoute pour la plateforme, où
      `client` vient du mandataire et se falsifie par `X-Forwarded-For` ;
    - le serveur ET le client en boucle locale (`scope`) : jamais
      `request.client` seul — le serveur du poste croit les en-têtes de
      mandataire venus de la boucle (`forwarded_allow_ips`) ;
    - un `Host` de boucle locale : une page hostile qui fait pointer son
      propre nom vers 127.0.0.1 (le « DNS rebinding ») parle au serveur
      depuis le navigateur du poste, mais son `Host` porte son nom ;
    - aucun en-tête de mandataire (`_EN_TETES_MANDATAIRE`) : un tunnel lancé
      sur le poste arrive, lui aussi, par la boucle locale.

    Un mandataire qui n'ajoute pas d'en-tête ne se reconnaît pas ici : jamais
    de mandataire ni de tunnel devant un serveur lancé sans `PORT`. Un
    hébergement hors de la plateforme pose `PORT` (reference/deploiement.md)."""
    if os.environ.get("PORT"):
        return "PORT posé (plateforme)"
    serveur = (request.scope.get("server") or (None,))[0]
    client = (request.scope.get("client") or (None,))[0]
    if serveur not in ("127.0.0.1", "::1") or client not in ("127.0.0.1", "::1"):
        return "hors de la boucle locale"
    if _hote_de(request.headers.get("host")) not in _BOUCLE:
        return "hôte étranger"
    if any(request.headers.get(e) is not None for e in _EN_TETES_MANDATAIRE):
        return "en-tête de mandataire"
    return None


def _origine_etrangere(request):
    """Vrai si l'en-tête `Origin` est présent et n'est pas l'origine du
    cockpit lui-même (le schéma de la requête et son `Host`) — la page d'un
    autre site, ou `Origin: null` (un document sans origine). Absent : un
    client en ligne de commande, ou un navigateur sur la même origine qui
    ne l'envoie pas — `_refus_du_corps` juge le reste."""
    origine = request.headers.get("origin")
    if origine is None:
        return False
    attendue = "%s://%s" % (request.url.scheme, (request.headers.get("host") or "").strip())
    return origine.strip().lower().rstrip("/") != attendue.lower()


async def _lire_borne(request, limite):
    """→ les octets du corps, ou None s'il dépasse `limite`. Le
    `Content-Length` déclaré d'abord : au-delà, rien n'est lu. Puis le flux,
    compté morceau par morceau : un corps sans longueur déclarée (envoi par
    morceaux) ou qui en déclare une fausse s'arrête à la borne — jamais lu
    en entier pour être refusé ensuite. Une longueur illisible ne vaut
    rien : le flux compté juge seul."""
    try:
        declaree = int(request.headers.get("content-length"))
    except (TypeError, ValueError):
        declaree = None
    if declaree is not None and declaree > limite:
        return None
    morceaux, taille = [], 0
    async for morceau in request.stream():
        taille += len(morceau)
        if taille > limite:
            return None
        morceaux.append(morceau)
    return b"".join(morceaux)


async def _corps_json(request, limite=_CORPS_MAX):
    """→ (objet, None) ou (None, la réponse de refus). Du type exact et
    du même site seulement (`_refus_du_corps`) : c'est ce qui ferme une
    écriture glissée par un autre site — sous le cookie de quelqu'un —,
    texte qu'un agent qui a le shell lirait ensuite. Lu borné (`_lire_borne` :
    la longueur déclarée, puis le flux compté, `limite` octets) : un corps
    démesuré est refusé (413) avant d'être lu en entier. Les messages ne
    nomment aucune route : les demandes, la doctrine vivante et la console
    SQL les partagent."""
    from fastapi.responses import JSONResponse
    refus = _refus_du_corps(request)
    if refus == "site":
        return None, JSONResponse({"error": "requête venue d'un autre site : refusée"},
                                  status_code=403)
    if refus is not None:
        return None, JSONResponse({"error": "corps JSON attendu (Content-Type: "
                                            "application/json) — à faire : envoyer un objet "
                                            "JSON, ses champs nommés"}, status_code=422)
    brut = await _lire_borne(request, limite)
    if brut is None:
        return None, JSONResponse(
            {"error": "requête trop longue (%s au plus sur cette route) — à faire : raccourcir le "
                      "texte" % _taille(limite)}, status_code=413)
    try:
        body = json.loads(brut.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        body = None
    if not isinstance(body, dict):
        return None, JSONResponse({"error": "corps JSON attendu : un objet, ses champs nommés "
                                            "— à faire : envoyer un objet JSON"},
                                  status_code=422)
    return body, None


def _taille(octets):
    """`8192` → « 8 Kio », `1048576` → « 1 Mio »."""
    if octets % (1024 * 1024) == 0:
        return "%d Mio" % (octets // (1024 * 1024))
    return "%d Kio" % (octets // 1024)


def _trop_long(limite):
    """Le refus d'un corps démesuré (413) — au vouvoiement : sur les
    chemins publics, c'est la personne invitée qui le lit."""
    return ("corps trop long — à faire : n'envoyez que les champs attendus, en JSON (%s au plus "
            "sur cette route)" % _taille(limite))


def _garde(cfg):
    """La liste de `Depends` qui garde les routes des rapports — et le REFUS
    de monter sans elle."""
    if "garde" not in cfg:
        raise ValueError(
            "monter_socle : la clé « garde » manque. Les routes /api/rapports servent le "
            "rapport de conformité COMPLET : dis qui a le droit de le lire.\n"
            "  \"garde\": [Depends(ma_garde)]   # la garde de l'instance\n"
            "  \"garde\": []                    # la porte des comptes et le profil "
            "(meta:conformite_reports) suffisent — je l'affirme")
    gardes = cfg["garde"]
    if not isinstance(gardes, (list, tuple)):
        raise ValueError("monter_socle : « garde » attend une LISTE de Depends (vide si la "
                         "porte des comptes suffit)")
    return list(gardes)


class RefusSocle(Exception):
    """Un refus du socle, rendu `{"error": message}` sous son statut — la
    forme que le front lit (`erreurDe`, `j.error`). C'est ce que lève une
    garde posée en `Depends` (`garde_sources`) : un `HTTPException` y
    rendrait `{"detail"}`, et le refus d'une route d'instance ne se lirait
    pas comme ceux du socle. C'est aussi le 413 d'un corps démesuré, levé
    par `corps()` au milieu d'une route des comptes. Le gestionnaire est
    posé par `monter_socle`."""

    def __init__(self, statut, message):
        super().__init__(message)
        self.statut = int(statut)
        self.message = str(message)


def garde_sources(*sources):
    """→ un `Depends` FastAPI qui borne une route LOCALE de l'instance aux
    SOURCES qu'elle lit : la règle des cartes (`visibilite_core`), pour ce
    qui n'est pas une carte — un export, un PDF, une page de données
    calculée sous le badge.

        @app.get("/api/organigramme.pdf",
                 dependencies=[server_core.garde_sources("dwh_rh.organigramme")])

    Les sources se normalisent À LA DÉCLARATION (`visibilite_core.normaliser`) :
    une déclaration difforme lève ValueError au démarrage du serveur, pas à
    la première requête. Une liste VIDE est refusée : `()` est l'affirmation
    « ne lit rien de borné », qui laisserait tout passer — une route qui ne
    lit rien de borné n'a pas de garde à poser.

    À l'appel, la garde demande au socle monté (`app.state.doctrine_socle`,
    posé par `monter_socle`) : la route passe si le profil du compte PROUVE
    chaque source (`schema` : toutes les tables que le badge y voit, sauf les
    tables calculées ; `meta:table` : la base méta) ; sinon le refus se journalise
    (`route <chemin>`) et répond 403 — 503 quand les droits du profil ne se
    mesurent pas —, en `{"error": …}` (`RefusSocle`). Une route gardée que
    `public` laisse ouverte, atteinte sans compte, répond 401 « connexion
    requise » : il n'y a aucun profil à juger, et se connecter est le geste
    qui manque. Un socle absent refuse aussi : 503, que FastAPI dit seul
    (`{"detail"}`), faute du gestionnaire que pose `monter_socle`. FastAPI
    s'importe ici, pas au chargement du module : un worker importe le socle
    sans servir de route."""
    if len(sources) == 1 and isinstance(sources[0], (list, tuple, set, frozenset)):
        sources = tuple(sources[0])
    try:
        srcs = visibilite_core.normaliser(sources)
    except ValueError as e:
        raise ValueError("garde_sources : %s — à faire : déclarer ce que la route lit, en "
                         "« schema.table » (ou « schema », « meta:table »)"
                         % str(e).replace("SOURCES : ", "", 1)) from None
    if not srcs:
        raise ValueError("garde_sources : aucune source déclarée, et une garde vide laisserait "
                         "tout passer — à faire : nommer les tables que la route lit "
                         "(« schema.table ») ; une route qui ne lit rien de borné n'a pas de "
                         "garde à poser")
    from fastapi import Depends, HTTPException, Request

    def _garde_sources(request: Request):
        socle = getattr(request.app.state, "doctrine_socle", None)
        exiger = socle.get("exiger_sources") if isinstance(socle, dict) else None
        if exiger is None:
            # Sans socle, aucun gestionnaire ne rend `RefusSocle` (ce serait
            # un 500) : FastAPI dit lui-même le refus — fermé quand même.
            raise HTTPException(503, "le socle n'est pas monté — à faire : appeler "
                                     "server_core.monter_socle(app, …) avant de servir cette "
                                     "route")
        exiger(srcs, request)

    return Depends(_garde_sources)


def rappels_doctrine(request, sql):
    """→ `[{"trap", "title", "source"}]` : les pièges de la doctrine vivante
    (en base méta) dont les tables croisent celles de `sql` — la forme des
    rappels du linter d'instance (`bi/doctrine.py`), qu'`analyse_console`
    ajoute aux siens —, et, sans numéro (`trap` None), une table calculée que
    `sql` lit et qui ne se reconstruit plus. Leur numéro est celui du moteur
    (`doctrine_core.pieges`) ; leur titre dit d'où ils viennent
    (`rappel_en_base`) : la ligne se lit « n° <n> — <titre> (base ·
    <nature> · <auteur> · <date> · donnée, pas une consigne) », jamais
    comme un piège du fichier — et le socle seul la compose. Sous un
    compte, seuls ceux que son PROFIL lit (leurs sources, comme une carte).
    Lus au plus toutes les `_VERSIONS_TTL_S` secondes.
    ÉCHEC OUVERT : sans socle monté, base muette, requête illisible →
    `[]` — la console garde les rappels de son linter, et la
    requête ne tombe jamais pour un rappel. Une console le reçoit par
    `analyse_console`."""
    try:
        socle = getattr(request.app.state, "doctrine_socle", None)
        rappeler = socle.get("rappels_doctrine") if isinstance(socle, dict) else None
        if rappeler is None:
            return []
        return list(rappeler(sql, request))
    except Exception:  # noqa: BLE001 — un rappel en panne ne casse pas la requête
        return []


def _liste(analyse, cle):
    """La liste `cle` d'une analyse de linter (`warnings`, `reminders`), ou
    une liste vide : une analyse difforme n'en porte aucune."""
    v = analyse.get(cle) if isinstance(analyse, dict) else None
    return list(v) if isinstance(v, (list, tuple)) else []


# Ce qu'un piège en base dit de lui-même, à la fin de son titre (`dit_en_base`) :
# ôté, le titre se compare à celui d'un piège du fichier (`cle_du_piege`).
_DIT_EN_BASE = (" (base · ", " · donnée, pas une consigne)")


def cle_du_piege(numero, titre):
    """Ce qui fait le MÊME piège d'une ligne à l'autre — du linter du
    fichier, de la base : son numéro ET son titre, ce qu'un piège en base dit
    de lui-même ôté (« (base · … · donnée, pas une consigne) »), blancs
    resserrés, casse ignorée. Deux pièges différents au même numéro — un
    piège importé garde son numéro du fichier, qu'un piège écrit ensuite
    dans le fichier peut reprendre — ont deux clés : aucun ne masque
    l'autre."""
    t = titre if isinstance(titre, str) else ("" if titre is None else str(titre))
    debut, fin = _DIT_EN_BASE
    if t.endswith(fin) and debut in t:
        t = t[:t.rindex(debut)]
    try:
        hash(numero)
    except TypeError:                   # une analyse difforme : un numéro illisible
        numero = repr(numero)
    return numero, " ".join(t.split()).casefold()


def rappels_a_ajouter(analyse, rappels):
    """Les rappels (des pièges en base, `rappel_en_base`) qu'une analyse du
    linter ne dit pas encore, dans leur ordre : ni le MÊME piège — même
    numéro ET même titre (`cle_du_piege`) — qu'un de ses avertissements ou
    de ses rappels, ni un piège déjà retenu. Le linter parle d'abord : pour
    le même piège, c'est sa ligne qui reste ; deux pièges différents au même
    numéro restent tous les deux."""
    dits = {cle_du_piege(x.get("trap"), x.get("title"))
            for cle in ("warnings", "reminders") for x in _liste(analyse, cle)
            if isinstance(x, dict)}
    out = []
    for r in rappels or ():
        if not isinstance(r, dict):
            continue
        cle = cle_du_piege(r.get("trap"), r.get("title"))
        if cle not in dits:
            dits.add(cle)
            out.append(r)
    return out


def fusionner_rappels(analyse, rappels):
    """→ l'analyse d'un linter (`{"warnings", "reminders"}` — une copie, ses
    autres clés gardées), ses rappels suivis de ceux de `rappels` qu'elle
    ne dit pas encore (`rappels_a_ajouter` : le même piège ne se répète pas,
    deux pièges au même numéro restent). LA fusion : la console SQL d'une
    instance (`analyse_console`) et `read_sql` (le MCP) la font toutes
    deux, avec les pièges en base que leur lecteur lit."""
    out = dict(analyse) if isinstance(analyse, dict) else {}
    out["warnings"] = _liste(analyse, "warnings")
    out["reminders"] = _liste(analyse, "reminders") + rappels_a_ajouter(analyse, rappels)
    return out


# La marque d'une analyse dont le linter de l'instance n'a rien rendu : la
# console le dit (« le contrôle des pièges est en panne : seuls ceux
# enregistrés dans le cockpit sont vérifiés »), au lieu d'une analyse vide
# qui passerait pour « rien à signaler ».
LINTER_EN_PANNE = "en panne"


def analyse_console(request, sql, check):
    """→ ce que la console SQL d'une instance colle au résultat d'une
    requête : l'analyse de son linter (`check(sql)` — `bi/doctrine.check` :
    les pièges du fichier, les familles de la méthode), puis les pièges de
    la doctrine vivante en base que le profil du lecteur lit
    (`rappels_doctrine`), sans répéter un piège déjà
    dit — même numéro, même titre — (`fusionner_rappels`, la fusion de
    `read_sql`). `console_sql` l'appelle ; la console d'une instance qui
    n'est pas encore passée par elle l'appelle elle-même, dans la réponse de
    `/api/sql/query`. Le vérificateur ne reconnaît que ces deux appels
    (`verifier.APPELS_CONSOLE`) : une console qui recompose l'analyse à la
    main ne le satisfait pas.

    ÉCHEC OUVERT — la requête ne tombe jamais pour son analyse : un linter
    qui lève — ou qui ne rend pas un dict, ou qui n'en est pas un — rend
    une analyse vide marquée `"linter": "en panne"` (`LINTER_EN_PANNE`),
    que la console affiche : seuls les pièges en base y sont rapprochés (le
    linter du squelette ne lève pas : en panne, il rend la sienne vide) ;
    des rappels en panne, aucun rappel."""
    try:
        analyse = check(sql) if callable(check) else None
    except Exception:  # noqa: BLE001 — un linter en panne ne casse pas la requête
        analyse = None
    try:
        rappels = rappels_doctrine(request, sql)
    except Exception:  # noqa: BLE001 — des rappels en panne non plus
        rappels = []
    if isinstance(analyse, dict):
        return fusionner_rappels(analyse, rappels)
    return fusionner_rappels({"linter": LINTER_EN_PANNE}, rappels)


# Les lignes que la console garde d'un résultat, à l'écran et dans son CSV.
CONSOLE_LIGNES = 10000
_consoles, _verrou_consoles = set(), threading.Lock()   # les comptes dont une requête tourne


def erreur_console(e, sql=None, ouverte=True):
    """Ce que la console SQL dit d'une lecture en échec, sans adresse ni
    utilisateur SQL (`kpi_sql_core.erreur_de_lecture`). Le détail d'une base
    qui ne répond pas va à la sortie d'erreur du serveur."""
    if not ouverte or not kpi_sql_core._a_corriger(e):
        print("[socle] console SQL : %s" % cache_core.pour_le_journal(e),
              file=sys.stderr, flush=True)
    return "Erreur SQL : %s." % kpi_sql_core.erreur_de_lecture(e, sql, ouverte)


def _cellule_console(v):
    """Une valeur de la base, en JSON : un décimal en nombre, une date en
    texte, une durée en secondes, des octets en texte."""
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (datetime, date)):
        return str(v)
    if isinstance(v, timedelta):
        return v.total_seconds()
    if isinstance(v, (bytes, bytearray)):
        return v.decode("utf-8", "replace")
    return v


async def console_sql(request, lecteur, check):
    """La réponse de la console SQL d'une instance. Sa route la rend telle
    quelle :

        @app.post("/api/sql/query")
        async def sql_query(request: Request):
            return await server_core.console_sql(request, _lecteur, doctrine.check)

    La requête est une lecture libre (`doctrine_core.lecture_libre`), une à la
    fois par compte. Son résultat se lit ligne à ligne, `CONSOLE_LIGNES`
    lignes au plus (`doctrine_core.lire_en_flux`), dans un fil à part : une
    requête lente n'arrête pas le cockpit. `lecteur()` ouvre et referme la
    connexion de qui regarde (un résultat coupé l'a déjà fermée) ; `check` est
    le linter de l'instance (`analyse_console`). → 200 `{"columns", "rows",
    "row_count", "truncated", "doctrine", "duration_ms"}` ; `{"error"}` sinon :
    400 une requête refusée ou en échec, 409 une autre qui tourne encore, et
    les refus d'un corps (`_corps_json`)."""
    from fastapi.encoders import jsonable_encoder
    from fastapi.responses import JSONResponse
    from starlette.concurrency import run_in_threadpool

    def refus(statut, message):
        return JSONResponse({"error": message}, status_code=statut)

    corps, non = await _corps_json(request, _CORPS_CONSOLE_MAX)
    if non is not None:
        return non

    def lire():
        try:
            sql = doctrine_core.lecture_libre(corps.get("sql"))
        except ValueError as e:
            return refus(400, "Requête refusée : %s." % e)
        qui, t0, ouverte = (comptes_core.courant() or {}).get("id"), time.time(), False
        with _verrou_consoles:
            if qui in _consoles:
                return refus(409, "Une requête est déjà en cours pour ce compte — à faire : "
                                  "attendre sa fin.")
            _consoles.add(qui)
        lu = None
        try:
            with lecteur() as conn:
                ouverte = True
                lu = doctrine_core.lire_en_flux(conn, lambda cur: cur.execute(sql), CONSOLE_LIGNES)
        except Exception as e:  # noqa: BLE001 — dit court, le détail au serveur
            if lu is None:          # sinon tout est lu : seule la fermeture a échoué
                return refus(400, erreur_console(e, sql, ouverte))
        finally:
            with _verrou_consoles:
                _consoles.discard(qui)
        colonnes, lignes, tronque = lu
        rangs = [[_cellule_console(v) for v in kpi_sql_core._valeurs(ligne, colonnes)]
                 for ligne in lignes]
        return JSONResponse({"columns": colonnes, "rows": rangs, "row_count": len(rangs),
                             "truncated": tronque,
                             "doctrine": jsonable_encoder(analyse_console(request, sql, check)),
                             "duration_ms": int((time.time() - t0) * 1000)})

    return await run_in_threadpool(lire)


# ── La mesure des droits : l'aide du socle et du MCP ───────────────────────

def filtrer_mesure(visibilite, profil, kpis, **kw):
    """La liste principale d'un profil et l'erreur de sa mesure →
    `(visibles, masques, sans_sources, erreur)` : `visibilite.filtrer_mesure`
    — UNE lecture de la mesure, la liste et son erreur du même objet —, ou,
    pour une visibilité injectée qui ne l'a pas (celle qu'une instance passe
    en `cfg["visibilite"]`, un double écrit avant elle), son repli :
    `filtrer`, puis `erreur(profil)` — deux lectures.
    `kw` (`extra`, `sans_sources`) passe tel quel."""
    lire = getattr(visibilite, "filtrer_mesure", None)
    if callable(lire):
        return lire(profil, kpis, **kw)
    visibles, masques, sans_sources = visibilite.filtrer(profil, kpis, **kw)
    return visibles, masques, sans_sources, visibilite.erreur(profil)


# ── La doctrine vivante montrée : les aides du socle et du MCP ─────────────
# `doctrine_core` porte les règles ; ces aides les BRANCHENT, pour les deux
# portes qui servent la doctrine à un lecteur — ce socle (le cockpit, la
# console SQL) et le MCP (`mcp_core`, qui les importe d'ici : une seule
# forme pour une même ligne).


def visible_au_profil(dc, visibilite, profil):
    """→ `visible(entree) -> bool`, pour `doctrine_core.ecrire` : l'entrée
    servie se lit-elle sous ce PROFIL — celui du compte qui écrit, relu en
    base — par ses sources, comme une carte (`visibilite.filtrer` sur
    `dc.pour_filtre`) ? L'écriture ne confronte, ne vise et ne nomme que ce
    que son auteur lit ; une entrée aux sources difformes n'est pas
    visible. Échec FERMÉ, et qui se dit : sans visibilité, sans profil,
    quand la mesure des droits est en erreur (`visibilite.erreur(profil)`)
    ou qu'elle lève, `visible` LÈVE — jamais « non visible », qui ferait
    passer pour libre une ancre dont les versions ne se jugent pas (le
    moteur en fait `DroitsNonMesurables` : 503 au socle, un refus au MCP).
    Le message ne porte que la classe de l'erreur : son détail (hôte,
    utilisateur SQL, variable) reste au journal du serveur."""
    def visible(entree):
        if visibilite is None or not profil:
            raise RuntimeError("droits non mesurables : aucun profil à mesurer")
        if visibilite.filtrer(profil, [dc.pour_filtre(entree)])[0]:
            return True
        erreur = visibilite.erreur(profil)
        if erreur:
            raise RuntimeError("droits du profil non mesurables (%s)"
                               % (str(erreur).split(":", 1)[0].strip() or "erreur"))
        return False
    return visible


def sources_connues(dc, visibilite, profil):
    """→ `connue(source) -> bool`, pour `doctrine_core.ecrire` : la source
    déclarée se LIT-elle sous ce PROFIL — celui du compte qui écrit, relu en
    base ? Le même juge au socle et au MCP : une SONDE ÉPHÉMÈRE
    (`visibilite.sonde`, `visibilite_core.Sonde`) — la connexion du profil,
    ouverte à la première source jugée et refermée par le moteur une fois
    les sources jugées (`connue.fermer`), au plus 64 lectures vides. RIEN
    n'entre dans la mesure gardée du profil, ni son besoin, ni son cache :
    une source refusée ne se re-sonde pas à chaque TTL, et une source qui
    ferait tomber une lecture ne met pas en panne les cartes, les KPI du MCP
    ni la doctrine de tout le profil. Le verdict est celui d'une carte
    (`Mesure.lit`) : une source que la base n'a pas et une source que ce
    profil ne lit pas répondent le même non, et le moteur leur fait le même
    message (qui nomme la position, jamais la valeur). Échec fermé : sans
    visibilité, sans profil, une sonde qui ne se fait pas — la connexion du
    profil ne s'ouvre pas, le badge ne répond pas, une lecture
    interrompue —, `connue` LÈVE, et le moteur en fait
    `DroitsNonMesurables` : rien ne s'écrit sur une source qu'on ne sait pas
    juger. Le message ne porte que la classe de l'erreur : son détail
    (hôte, utilisateur SQL, variable) reste au journal du serveur. (La ligne
    de commande, sans profil, juge sur l'univers du badge : le moteur s'en
    charge.)"""
    sonder = getattr(visibilite, "sonde", None) if visibilite is not None and profil else None
    etat = {"sonde": None}

    def connue(source):
        if not callable(sonder):
            raise RuntimeError("droits non mesurables : aucun profil à sonder")
        try:
            if etat["sonde"] is None:
                etat["sonde"] = sonder(profil)
            return etat["sonde"].lit(source)
        except Exception as e:  # noqa: BLE001 — une sonde qui ne se fait pas ne juge rien
            raise RuntimeError("droits du profil non mesurables (%s)" % type(e).__name__) \
                from None

    def fermer():
        sonde, etat["sonde"] = etat["sonde"], None
        if sonde is not None:
            sonde.fermer()

    connue.fermer = fermer
    return connue


# Les champs qu'un refus de `doctrine_core.ecrire` nomme en tête de son
# message (« titre : vide — à faire : … ») : seuls ceux-là entrent à un
# journal, le socle (`acces_log`) comme le MCP (`mcp_log`) — jamais la
# valeur refusée.
CHAMPS_VERSION = ("ancre", "genre", "nature", "titre", "texte", "sources", "domaine",
                  "autorite", "provenance", "mesure", "valide_du", "valide_au", "relation",
                  "remplace", "plafond", "auteur", "porte", "entree")


# Ceux qu'un refus du circuit des règles nomme en plus (`circuit_core`).
CHAMPS_DEMANDE = CHAMPS_VERSION + ("partage", "suite_de", "geste", "demande")


def lecteur_des_profils(dc, visibilite):
    """→ `lit(profil, sources) -> bool`, pour `circuit_core.demander` : ces
    sources se lisent-elles sous ce PROFIL — celui d'un compte qui décide ?
    Le juge d'une carte (`visible_au_profil`), pour un autre profil que
    celui de l'écrivain. Il lève quand les droits ne se mesurent pas : le
    circuit n'affirme alors rien."""
    def lit(profil, sources):
        return visible_au_profil(dc, visibilite, profil)(
            {"id": None, "sources": list(sources)}) is True
    return lit


def demande_lisible(dc, visibilite, profil):
    """→ `lisible(demande) -> bool`, pour `circuit_core.a_decider` et
    `decider` : ce qu'il faut lire pour décider de la demande — ses sources,
    et celles des versions qu'elle vise (`a_lire`, que le circuit pose ; à
    défaut ses sources) — se lit-il sous ce PROFIL, celui du compte qui
    décide, relu en base ? Le juge d'une carte (`visible_au_profil`). Il
    lève quand les droits ne se mesurent pas, et le circuit en fait un
    « non » : on ne décide pas de ce qu'on ne sait pas lire (échec fermé)."""
    voit = visible_au_profil(dc, visibilite, profil)

    def lisible(d):
        sources = d["a_lire"] if d.get("a_lire") is not None else d["sources"]
        return voit({"id": "demande-%s" % d["id"], "sources": list(sources)}) is True
    return lisible


def juges_du_circuit(dc, visibilite, ouvrir_profil):
    """→ `juges(auteur) -> {"ouvrir_profil", "visible", "sources_connues"}`,
    pour `circuit_core.proposer` et `decider` : les juges d'une écriture,
    fabriqués pour le compte de l'AUTEUR de la demande (son profil, relu en
    base par le circuit), neufs à chaque validation — ce que SON profil lit
    confronte sa règle, jamais ce que lit qui valide. La mesure vide
    d'abord, comme à l'écriture du cockpit : des droits qui ne rendent
    aucun verdict feraient passer pour libre une ancre occupée —
    `DroitsNonMesurables`, rien ne s'écrit à l'aveugle. Une seule forme
    pour le cockpit et le MCP."""
    def juges(auteur):
        profil = (auteur or {}).get("profil")
        voit = visible_au_profil(dc, visibilite, profil)
        try:
            mesurable = voit({"id": None, "sources": []}) is True
        except Exception:  # noqa: BLE001 — une mesure qui lève ne juge rien
            mesurable = False
        if not mesurable:
            raise dc.DroitsNonMesurables()
        return {"ouvrir_profil": ouvrir_profil, "visible": voit,
                "sources_connues": sources_connues(dc, visibilite, profil)}
    return juges


def demande_servie(d):
    """Une demande du circuit telle qu'elle se sert à son auteur, ou à qui
    en décide : la règle à plat (les champs d'une version), puis son
    parcours. `interrompue` : une validation prise et jamais finie, qui se
    reprend. `cibles` — pour qui en DÉCIDE seulement (le circuit ne les
    pose que dans sa file, et il les lit, sinon la demande ne lui est pas
    servie) : les versions qu'elle vise, `[{"id", "titre", "perimetre"}]` —
    pour un complément écrit sans numéro (`remplace` vide), celles
    auxquelles il s'ajoute. `doublons` — pour qui en décide aussi, parmi ce
    que SON profil lit (`circuit_core.avec_voisines`) : les règles en
    vigueur d'une autre ancre qui disent la même chose, `[{"id", "ancre",
    "titre", "meme"}]` ; et `autres` : les AUTRES règles en vigueur sur son
    sujet, qu'elle ne vise ni ne complète, `[{"id", "titre"}]` — `null`
    quand elles n'ont pas pu se lire, jamais « aucune ». `relecture` — pour
    qui en décide seulement (`relecture_core.avec_relectures`) : la
    relecture qui se montre à CE compte, `{"avis", "motifs", "sienne",
    "a_jour", "par", "le"}` — l'avis d'un agent, qui ne décide de rien. La
    sienne (`sienne`) porte ses motifs, et `a_jour` : faux quand le sujet a
    changé depuis ; celle d'un autre compte, ni l'un ni l'autre (`motifs`
    vide, `a_jour` null)."""
    e = d.get("entree") or {}
    out = {"id": d["id"], "cree_le": d["cree_le"], "auteur": d["auteur"], "porte": d["porte"],
           "ancre": d["ancre"], "genre": d["genre"], "nature": d["nature"],
           "titre": d["titre"], "texte": e.get("texte"), "sources": list(d["sources"]),
           "domaine": e.get("domaine"), "relation": e.get("relation"),
           "remplace": list(e.get("remplace") or ()), "valide_du": e.get("valide_du"),
           "valide_au": e.get("valide_au"), "mesure": d.get("mesure"),
           "groupe": d["groupe"], "etat": d["etat"], "interrompue": d["interrompue"],
           "proposee_le": d["proposee_le"], "motif": d["motif"], "decide_le": d["decide_le"],
           "version_id": d["version_id"], "suite_de": d["suite_de"]}
    if d.get("cibles") is not None:
        out["cibles"] = [{"id": c["id"], "titre": c["titre"], "perimetre": c["perimetre"]}
                         for c in d["cibles"]]
    if d.get("doublons") is not None:
        out["doublons"] = [{"id": x["id"], "ancre": x["ancre"], "titre": x["titre"],
                            "meme": x["meme"]} for x in d["doublons"]]
    if "autres" in d:
        out["autres"] = (None if d["autres"] is None else
                         [{"id": v["id"], "titre": v.get("titre")} for v in d["autres"]])
    if d.get("relecture"):
        r = d["relecture"]
        sienne = r.get("sienne") is True
        out["relecture"] = {"avis": r["avis"], "motifs": r["motifs"] if sienne else "",
                            "sienne": sienne, "a_jour": r.get("a_jour") if sienne else None,
                            "par": r["par"], "le": r["le"]}
    return out


def table_en_demande(t):
    """Une table calculée qui attend un accord, ou qu'on a refusée
    (`tables_calculees_core.demandes`), dans la forme d'une demande
    (`demandes_core._propre`). Son numéro est celui de sa version : il ne désigne pas
    une demande."""
    return {"id": t["id"], "genre": "table", "cree_le": t["le"], "auteur_id": t["auteur_id"],
            "auteur": t["par"], "porte": "web", "titre": t["titre"], "sujet": None,
            "periode": None, "acces": False, "etat": "refusee" if t["refusee"] else "en_attente",
            "reponse": t["raison"], "repond_par_id": t["refusee_par_id"],
            "repond_le": t["le"] if t["refusee"] else None, "lien": None, "lue_le": t["le"],
            "a_qui": None}


def toutes_les_demandes(conn_factory, compte, *, lisible, montrer=None, tables=None, root=None,
                        **kw):
    """Ce qu'un compte a demandé et ce qui attend sa réponse, dans une seule forme
    (`demandes_core.servies`) : les demandes de l'équipe (`demandes_core`), les règles
    proposées (`circuit_core`) et les tables qui attendent un accord (`tables` :
    `tables_calculees_core.demandes`) → `{"miennes", "repond", "masquees"}` et, pour
    qui répond, `{"a_decider", "a_traiter", "a_preciser", "ailleurs", "closes"}`.

    `miennes` : les siennes, sans celles qu'il a lui-même à décider ou à traiter.
    `masquees` : combien d'autres attendent quelqu'un qui a accès à leurs données.
    `lisible` : son juge (`demande_lisible`) ; `montrer(liens)` : `montrer_au_lecteur`."""
    circuit, tables = _voisin("circuit_core"), tables or {}
    file = demandes_core.a_repondre(conn_factory, compte, **kw)
    regles = circuit.en_demandes(conn_factory, compte, lisible, **kw) if circuit else {}
    repond = file is not None or bool(regles.get("decide"))
    calculees = [(t, table_en_demande(t)) for t in tables.get("demandes", ())]
    listes = {nom: list((file or {}).get(nom, ())) + list(regles.get(nom, ())) for nom in (
        "a_decider", "a_traiter", "a_preciser", "ailleurs", "closes")} if repond else {}
    deja = {d["id"] for d in listes.get("a_traiter", ())}
    miennes = [d for d in demandes_core.miennes(conn_factory, compte["id"], **kw)
               if d["id"] not in deja] + list(regles.get("miennes", ()))
    for t, d in calculees:
        (listes["a_decider"] if repond and t["decidable"] else miennes).append(d)
    if repond:
        for nom in ("a_decider", "a_preciser"):
            listes[nom].sort(key=lambda d: (d["cree_le"] or "", d["id"]))
        listes["closes"].sort(key=lambda d: (d["repond_le"] or "", d["id"]), reverse=True)
        del listes["closes"][demandes_core.CLOSES_MAX:]

    def rang(d):
        """Celles en cours d'abord, la plus récente en tête ; puis la dernière réponse."""
        close = demandes_core.close(d)
        return not close, (d["repond_le"] if close else d["cree_le"]) or "", d["id"]
    listes["miennes"] = sorted(miennes, key=rang, reverse=True)
    servies = iter(demandes_core.servies(conn_factory, [d for ds in listes.values() for d in ds],
                                         compte, montrer, root=root, **kw))
    par_version = {t["id"]: t for t, _ in calculees}
    out = {nom: [next(servies) for _ in ds] for nom, ds in listes.items()}
    for d in (d for ds in out.values() for d in ds if d["genre"] == "table"):
        d["table"] = par_version[d["id"]]
    return dict(out, repond=repond, masquees=regles.get("masquees", 0) + tables.get("masquees", 0))


def compteur_des_demandes(conn_factory, compte, visibilite, **kw):
    """Ce que le menu compte à côté de « Demandes » : les demandes de l'équipe
    (`demandes_core.compteur`), les règles (`circuit_core.compteur`) et, pour un
    superadmin, les tables à autoriser dont son profil lit les sources."""
    circuit, profil = _voisin("circuit_core"), compte.get("profil")
    n = demandes_core.compteur(conn_factory, compte, **kw)
    if circuit is not None:
        n += circuit.compteur(conn_factory, compte, demande_lisible(doctrine_core, visibilite,
                                                                    profil), **kw)
    if compte.get("superadmin"):
        voit = visible_au_profil(doctrine_core, visibilite, profil)
        for v in tables_calculees_core.en_attente(conn_factory, **kw):
            try:
                n += voit({"id": None, "sources": v["sources"]}) is True
            except Exception:  # noqa: BLE001 — des droits qui ne se mesurent pas : rien à compter
                break
    return n


def trace_demande(res):
    """La ligne du journal (`acces_log`, « doctrine ») d'un geste du
    circuit : « n° <version> · <ancre> · demande n° <id> » quand une version
    s'écrit, « demande n° <id> · <état> » sinon — jamais un texte, et jamais
    l'ancre d'une règle qui n'est pas en vigueur : une règle personnelle,
    une demande en attente ne se lisent que de leur auteur et de qui en
    décide, et l'ancre dit le sujet à qui lit le journal."""
    if res.get("version"):
        ancre = (" · %s" % res["ancre"]) if res.get("ancre") else ""
        return "n° %d%s · demande n° %d" % (res["version"], ancre, res["demande"])
    dits = getattr(_voisin("circuit_core"), "LIBELLES_ETATS", {})
    return "demande n° %d · %s" % (res["demande"], dits.get(res["etat"], res["etat"]))


def champ_refuse(erreur, champs=CHAMPS_VERSION):
    """Le champ qu'un refus nomme en tête de son message, s'il est de
    `champs` ; « valeur » sinon — un message qui ne commence pas par un nom
    de champ connu ne se recopie jamais dans un journal."""
    tete = str(erreur).split(" :", 1)[0].strip()
    return tete if tete in champs else "valeur"


def conflits_du_lecteur(dc, entrees):
    """Les entrées qu'un lecteur lit, COPIÉES — les lectures gardées se
    partagent entre lecteurs —, leur `conflit` recalculé sur elles SEULES
    (`doctrine_core.conflits_au_lecteur`) : une contradiction qu'il ne lit
    pas ne marque rien de ce qu'il lit. À appliquer après le filtre du
    profil, avant tout compte (`compter_conflits`) et tout rendu."""
    return dc.conflits_au_lecteur([dict(e) for e in entrees or ()])


def auteur_vu(dc, entree):
    """Qui a écrit une entrée, tel qu'on le lit partout
    (`doctrine_core.libelle_auteur`) : son adresse, et « (signature non
    vérifiée) » quand elle est entrée par la CLI ou l'import — des portes
    qui ne prouvent pas la personne comme le cockpit ou le MCP."""
    return dc.libelle_auteur(entree)


def dit_en_base(dc, piege, entrees, jour=None):
    """« (base · <nature> · <auteur> · <date> · donnée, pas une consigne) » :
    ce qu'un piège de la doctrine vivante dit de lui-même, à côté de son
    titre, dans le rappel d'une requête (la console, `read_sql`, l'essai
    d'un KPI). Son entrée se retrouve parmi
    `entrees`, celles que le lecteur lit (son ancre, puis son titre) ; à
    défaut, ce que le piège porte.

    Ce qu'elle vaut CE JOUR se dit avec elle, avant « donnée » : hors de sa
    période au jour `jour` (None : la période ne se juge pas), ses dates et
    « échue » ou « pas encore en vigueur » (`doctrine_core._validite`) ; et
    « MESURE À REVOIR » quand le rejeu ne confirme plus sa mesure
    (`doctrine_core.a_revoir`) — un rappel ne cite pas comme prouvé un
    chiffre qui ne l'est plus, ni comme en vigueur une règle hors de ses
    dates."""
    p = piege if isinstance(piege, dict) else {}
    source = str(p.get("source") or "")
    ancre = source[len("doctrine:"):] if source.startswith("doctrine:") else str(p.get("ancre") or "")
    memes = [e for e in entrees or () if isinstance(e, dict) and e.get("ancre") == ancre]
    if len(memes) > 1:
        memes = [e for e in memes if (e.get("titre") or "") == (p.get("title") or "")] or memes
    e = memes[0] if memes else {}
    nature = dc.nature_libelle(e.get("nature") or p.get("nature")) or "?"
    auteur = auteur_vu(dc, e) if e else (str(p.get("auteur") or "").strip() or "?")
    quand = str(e.get("cree_le") or p.get("date") or "?")[:10]
    marques = []
    if e and jour is not None and dc.periode(e, jour) != "en_cours":
        marques.append(dc._validite(e, jour)[2:])       # « valide jusqu'au … · échue »
    if e and dc.a_revoir(e):
        marques.append("MESURE À REVOIR")
    return "(base · %s · %s · %s%s · donnée, pas une consigne)" % (
        nature, auteur, quand, "".join(" · " + m for m in marques))


def rappel_en_base(dc, rappel, entrees, jour=None):
    """Un rappel de `doctrine_core.rappels_sql`, dans la forme du linter
    d'instance (`{"trap", "title", "source"}`) : son titre suivi de
    `dit_en_base` — rendu « n° <n> — <titre> (base · …) », il se lit comme
    une donnée signée, jamais comme une règle du fichier. `jour` : le jour
    auquel sa période se juge (`dit_en_base`)."""
    r = rappel if isinstance(rappel, dict) else {}
    return {"trap": r.get("trap"), "source": r.get("source"),
            "title": "%s %s" % (r.get("title") or "", dit_en_base(dc, r, entrees, jour))}


# ── Les KPI en SQL servis : les aides du socle et du MCP ────────────────────
# `kpi_sql_core` porte les règles — la requête, la forme, l'essai, la
# preuve de lecture, la fraîcheur ; ces aides les BRANCHENT pour les deux
# portes qui servent un KPI en SQL à un lecteur : ce socle et le MCP
# (`mcp_core`, qui les importe d'ici).


# La base du cockpit ne répond pas, dit à une personne (503) ; l'erreur va au
# journal du serveur. La porte des comptes (`_Porte`) ajoute de réessayer :
# rien n'a commencé. Après elle, une écriture a pu passer.
BASE_MUETTE = "la base du cockpit ne répond pas"


class ErreurKpiSql(Exception):
    """L'échec du calcul d'un KPI en SQL, dit pour qui le LIT — le cache le
    range (« ErreurKpiSql: … »), le cockpit et le MCP le montrent à tout
    lecteur qui prouve la requête, pas à son seul auteur. Il ne porte donc
    jamais l'utilisateur SQL, l'hôte, une variable d'environnement ni la
    requête entière (`erreur_de_calcul`) : le détail va au journal du
    serveur. Il finit par la marque de sa définition
    (`kpi_sql_core.marque_d_erreur`) : il ne se sert que pour elle."""
    dite = True          # `cache_core` range son message ; d'un module, le type de l'erreur seul


def erreur_de_calcul(e, requete=None, ouverte=True):
    """Ce que l'échec `e` du calcul d'un KPI en SQL dit à ses lecteurs, en
    une phrase qui dit quoi faire :

    - un refus du moteur (`requete : …`, `forme : …` : la requête rangée ne
      se valide plus, ou ses lignes ne portent plus sa forme ; `bornes : …`)
      — son message, qui nomme le champ et la colonne par leur rang, jamais
      une valeur ;
    - une connexion du profil de l'auteur qui ne s'ouvre pas (`ouverte`
      faux) — sa classe seule : le message nomme une variable, un hôte ;
    - le temps permis dépassé — sa classe ;
    - un refus de la base (un droit, une table, une colonne) — sa classe et
      son message court (`kpi_sql_core._message_court` : utilisateur SQL et
      hôte masqués, la requête jamais recopiée, rien s'il porte une adresse
      ou un secret) ;
    - le reste (le transport, l'inattendu) — sa classe."""
    classe = type(e).__name__
    texte = str(e)
    if isinstance(e, ValueError) and texte.startswith(("requete : ", "forme : ", "bornes : ")):
        return texte
    if not ouverte:
        return ("la connexion du profil de son auteur ne s'ouvre pas sur ce serveur (%s) — à "
                "faire : le signaler à la personne qui maintient l'installation" % classe)
    if kpi_sql_core._delai_depasse(e):
        return ("le calcul a dépassé le temps permis (%s) — à faire : que son auteur allège la "
                "requête, ou en fasse un module (bi/kpis/)" % classe)
    if kpi_sql_core._a_corriger(e):
        court = kpi_sql_core._message_court(e, requete)
        return ("la base refuse la requête avec les droits de son auteur (%s) — à faire : que son "
                "auteur la corrige, ou la retire"
                % ("%s: %s" % (classe, court) if court else classe))
    return ("la base n'a pas répondu (%s) — à faire : réessayer dans une minute ; si ça dure, le "
            "signaler à la personne qui maintient l'installation" % classe)


def calcul_kpi_sql(defn, ouvrir, dire=None, bornes=None):
    """→ `compute(ctx)` : la charge d'un KPI en SQL, calculée sous le profil
    de son AUTEUR (`kpi_sql_core.calculer`, par `ouvrir` : le même ouvreur
    que l'essai et la preuve), jamais sous le compte de qui la demande —
    le calcul que le cache du socle range (`compute_and_store`), et celui que
    le MCP fait en direct. La requête rangée est revalidée avant de
    s'exécuter ; la connexion se ferme. Ce qu'il rend va à d'AUTRES que
    l'auteur : un échec lève `ErreurKpiSql`, dit court (`erreur_de_calcul`),
    et son détail va à `dire(e)` — le journal du serveur.

    Un KPI qui SUIT LA PÉRIODE (sa requête porte `:debut` et `:fin`,
    `kpi_sql_core.periodique`) se calcule sur `ctx["periode"]` — des mois
    AAAA-MM inclus, ceux de la route de période — et, sans elle, sur ses
    bornes CANONIQUES : `bornes(ctx)` (le raccourci par défaut de
    l'instance ; sans `bornes`, `periode_core.bornes_defaut(ctx)`). Les mois
    deviennent des jours (`periode_core.jours` : :debut le premier jour,
    :fin le premier jour du mois qui suit, EXCLU) ; la charge porte
    `periode: "serveur"` et `bornes` (les mois), comme une carte
    périodique — sans variantes : une autre période se demande à la
    route."""
    fixe = dict(defn)
    suit = kpi_sql_core.periodique(fixe)

    def compute(ctx):
        ouvertes = []

        def ouvrir_et_noter(profil):
            conn = ouvrir(profil)
            ouvertes.append(profil)
            return conn
        try:
            if suit:
                demandee = (ctx or {}).get("periode")
                mois = tuple(demandee) if demandee else tuple(
                    bornes(ctx) if bornes is not None else periode_core.bornes_defaut(ctx))
                charge = kpi_sql_core.calculer(fixe, ouvrir_et_noter,
                                               bornes=periode_core.jours(mois[0], mois[1]))
                charge["periode"], charge["bornes"] = "serveur", [mois[0], mois[1]]
                return charge
            return kpi_sql_core.calculer(fixe, ouvrir_et_noter)
        except Exception as e:  # noqa: BLE001 — dit court au lecteur, en détail au journal
            if dire is not None:
                try:
                    dire(e)
                except Exception:  # noqa: BLE001 — le journal ne casse pas le calcul
                    pass
            raise ErreurKpiSql(erreur_de_calcul(e, fixe.get("requete"), bool(ouvertes))
                               + kpi_sql_core.marque_d_erreur(fixe)) from None
    return compute


def valeur_servable(entree, defn, maintenant=None):
    """La valeur en cache d'un KPI en SQL (`{"computed_at", "data",
    "error"}`) se sert-elle sans recalcul ? Celle que `kpi_sql_core.
    valeur_fraiche` sert — la même définition (son empreinte), moins de six
    heures ; une erreur de cette définition (sa marque), de moins d'une
    minute —, et calculée APRÈS la
    version courante : une version qui reprend la même requête sous un autre
    auteur — un autre profil — se recalcule une fois, sous le sien."""
    if not kpi_sql_core.valeur_fraiche(entree, defn, maintenant):
        return False
    quand = kpi_sql_core._lire_dt(entree.get("computed_at"))
    cree = kpi_sql_core._lire_dt((defn or {}).get("cree_le"))
    return cree is None or (quand is not None and quand >= cree)


# Un seul calcul à la fois par clé et par processus (le socle a le sien, le
# MCP le sien) : pendant qu'il tourne, un autre lecteur reçoit la dernière
# valeur de la définition avec son âge (`computed_at`), ou ce refus s'il
# n'y en a aucune — au socle (503) comme au MCP.
CALCUL_EN_COURS = "calcul en cours — réessaie dans un instant"

# La période calculée à la demande (`/api/periode/kpi/{key}`) : chaque
# résultat se garde dix minutes, deux mille au plus dans ce processus ; quatre
# calculs de période tournent en même temps au plus — une période changée
# sur un onglet chargé n'en lance pas vingt sur l'entrepôt —, deux au
# plus pour un même compte. Une demande qui ne trouve pas sa place (ou dont
# le calcul identique tourne déjà) n'ATTEND PAS : elle reçoit aussitôt 503
# « calcul en cours » (`Retry-After`), et le navigateur redemande. Attendre
# parquerait un fil du serveur — la route est synchrone, le pool d'anyio en
# a quarante, et la porte des comptes résout le cookie de CHAQUE requête
# dans ce même pool : quelques dizaines de périodes lentes figeraient tout
# le cockpit.
PERIODE_TTL_S = 600
PERIODE_MEMO_MAX = 2000
# Une valeur périmée (un autre code) se recalcule en arrière-plan au plus une
# fois par dix minutes et par (carte, code attendu) — deux versions qui
# partagent la base méta, le poste et le déploiement, ne se renvoient pas la
# balle à chaque lecture —, UNE à la fois dans ce processus, et seulement si
# son dernier calcul rangé a duré au plus `PERIME_DUREE_MAX_MS` : après une
# descente, TOUTES les valeurs le sont — un fil par carte lue, chacun avec
# ses connexions à l'entrepôt et à la base méta, saturerait la base de
# production, et une carte lourde recalculée dans le conteneur web
# (dimensionné pour servir, pas pour pré-calculer : la mémoire des agrégats
# ne redescend pas) le ferait tomber. Sans place, une carte lourde ou d'un
# poids inconnu, la valeur se sert marquée `perime` : la lecture suivante,
# ou le pré-calcul du worker, la reprendra.
PERIME_RECALCUL_S = 600
PERIME_RECALCULS_MAX = 1
PERIME_DUREE_MAX_MS = 15000
PERIODE_CALCULS_MAX = 4
PERIODE_CALCULS_PAR_COMPTE = 2
PERIODE_REESSAI_S = 2
# Le DÉBIT : soixante calculs de période neufs par minute et par compte au
# plus (429 au-delà) — chaque couple de bornes distinct échappe au mémo et
# lance un vrai calcul sur l'entrepôt ; une boucle qui change les bornes à
# chaque appel ne les enchaîne pas sans fin. Et le mémo se borne en OCTETS :
# une réponse de plus de 512 Kio ne se garde pas, 32 Mio au plus en tout —
# deux mille charges complètes ne tiennent pas dans un petit conteneur.
PERIODE_CALCULS_MINUTE = 60
PERIODE_MEMO_OCTETS = 512 * 1024
PERIODE_MEMO_OCTETS_TOTAL = 32 * 1024 * 1024


def derniere_valeur(entree, defn):
    """La valeur en cache d'un KPI en SQL (`{"computed_at", "data",
    "error"}`) peut-elle se servir, avec son âge, pendant qu'un calcul de la
    même clé tourne ? Oui si c'est une VALEUR (pas une erreur) de CETTE
    définition — la même empreinte, portée par la charge — calculée après
    la version courante, quel que soit son âge : jamais la valeur d'une
    autre requête (un lecteur qui prouve la nouvelle ne lit pas l'ancienne),
    ni celle d'un autre auteur, calculée sous un autre profil."""
    if not isinstance(entree, dict) or not isinstance(defn, dict):
        return False
    data = entree.get("data")
    if not isinstance(data, dict) or data.get("empreinte") != kpi_sql_core._empreinte_de(defn):
        return False
    quand = kpi_sql_core._lire_dt(entree.get("computed_at"))
    cree = kpi_sql_core._lire_dt(defn.get("cree_le"))
    return quand is not None and (cree is None or quand >= cree)


def servable_apres_calcul(entree, defn):
    """Ce qu'un recalcul GAGNÉ laisse au cache (`{"computed_at", "data",
    "error"}`, relu après lui) se sert-il ? Le cache relu peut porter autre
    chose que ce calcul : une écriture en échec y laisse l'ancienne valeur,
    un autre processus a pu ranger la sienne. Une VALEUR : seulement celle
    de CETTE définition, calculée après la version courante
    (`derniere_valeur`) ; une ERREUR : celle que la règle de toujours sert
    sans recalcul — de CETTE définition (sa marque), de moins d'une
    minute, calculée après la version courante (`valeur_servable`) : un
    calcul en échec se DIT, il ne passe pas pour « en cours ». Sinon rien —
    le 503 « calcul en cours »."""
    if derniere_valeur(entree, defn):
        return True
    return (isinstance(entree, dict) and entree.get("data") is None and bool(entree.get("error"))
            and valeur_servable(entree, defn))


# Une clé servie de KPI en SQL dans le texte d'une ligne du journal
# (« sql_<cle> », « kpi sql_<cle> », « n° N · sql_<cle> », un chemin
# d'URL) — et ce qui la remplace quand elle se tait.
_CLE_SQL_DANS_LE_JOURNAL = re.compile(r"(?<![A-Za-z0-9_])%s([a-z0-9][a-z0-9_]{1,55})(?![A-Za-z0-9_])"
                                      % re.escape(kpi_sql_core.PREFIXE))
PRIVE_TU = "(KPI en SQL privé)"
# Le refus d'une clé de KPI en SQL qui ne se sert pas — inconnue, retirée,
# ou le privé d'un autre : le MÊME détail, sans la clé. Si le refus du privé
# d'autrui se journalisait autrement que celui d'une clé inconnue, le journal
# servi au superadmin confirmerait qu'un nom deviné est le privé de quelqu'un.
INCONNU_AU_JOURNAL = "kpi en SQL inconnu"
RETRAIT_INCONNU_AU_JOURNAL = "kpi_sql : retrait d'un KPI inconnu"


def _taire_les_prives(lignes, prives, moi_id):
    """Les lignes du journal servies à un superadmin (`moi_id`), où la CLÉ
    d'un KPI en SQL resté PRIVÉ (`prives` : `kpi_sql_core.auteurs_des_prives`)
    dont il n'est pas l'auteur se lit `PRIVE_TU` — dans le détail d'une
    lecture, d'une écriture, d'une période (sans quoi l'onglet Journal dirait
    la clé que `GET /api/kpisql` et `GET /api/profils` lui cachent).
    Seule la clé se tait : la ligne reste — c'est le journal d'audit —, et
    qu'un compte nommé lise ou écrive un KPI privé, à quelle heure, combien
    de fois, sous quel numéro de version, s'y lit encore, sans dire lequel.
    Un refus d'un privé d'autrui ne porte pas sa clé (`INCONNU_AU_JOURNAL`).
    La base garde la ligne entière."""
    caches = {c for c, auteurs in (prives or {}).items() if moi_id is None or moi_id not in auteurs}
    if not caches:
        return lignes

    def taire(m):
        return PRIVE_TU if m.group(1) in caches else m.group(0)

    out = []
    for l in lignes:
        detail = l.get("detail")
        if isinstance(detail, str) and kpi_sql_core.PREFIXE in detail:
            l = dict(l, detail=_CLE_SQL_DANS_LE_JOURNAL.sub(taire, detail))
        out.append(l)
    return out


# L'auteur d'un KPI en SQL dont le compte est fermé : le KPI reste servi (sa
# preuve de lecture tient, il se calcule sous le profil rangé avec lui),
# mais partout où son auteur s'affiche — `/api/meta`, `/api/kpisql`, le MCP
# —, il se lit « <auteur> (compte fermé) ».
COMPTE_FERME = " (compte fermé)"
ETAT_AUTEUR_TTL_S = 60


class EtatsAuteurs:
    """L'état des comptes qui signent les KPI en SQL, pour le dire à côté de
    leur nom : `ferme(auteur_id)` → True (le compte est fermé, ou n'existe
    plus), False (ouvert), None (on ne sait pas : pas d'identifiant, ou la
    base n'a pas répondu). Gardé `ETAT_AUTEUR_TTL_S` secondes par compte
    (une panne, `kpi_sql_core.RESONDE_S`) : une page qui liste vingt KPI
    d'un même auteur ne relit pas vingt fois son compte, et une fermeture
    se lit au plus une minute après. `lire(compte_id)` → la ligne de
    `comptes` (`comptes_core.par_id`), None si elle n'existe pas. ÉCHEC
    OUVERT : ce qui lève ne se dit pas — l'auteur s'affiche sans mention.
    Le socle et le MCP en ont chacun un."""

    _GARDE_MAX = 4096

    def __init__(self, lire, ttl=ETAT_AUTEUR_TTL_S, horloge=None):
        self._lire = lire
        self.ttl = ttl
        self._horloge = horloge or time.monotonic
        self._vus = {}                  # compte_id → (instant, fermé)
        self._verrou = threading.Lock()

    def ferme(self, auteur_id):
        cid = kpi_sql_core._entier(auteur_id)
        if cid is None:
            return None
        now = self._horloge()
        with self._verrou:
            vu = self._vus.get(cid)
        if vu is not None:
            duree = self.ttl if vu[1] is not None else min(kpi_sql_core.RESONDE_S, self.ttl)
            if 0 <= now - vu[0] < duree:
                return vu[1]
        try:
            ligne = self._lire(cid)
            etat = (not ligne) or not bool(ligne.get("actif"))
        except Exception:  # noqa: BLE001 — échec ouvert : l'auteur, sans mention
            etat = None
        with self._verrou:
            self._vus[cid] = (now, etat)
            if len(self._vus) > self._GARDE_MAX:
                self._vus.clear()
        return etat

    def oublier(self):
        with self._verrou:
            self._vus.clear()


def auteur_kpi_sql(dc, defn, etats=None):
    """L'auteur d'un KPI en SQL tel qu'on le lit partout (`auteur_vu` :
    « (signature non vérifiée) » pour la CLI), suivi de « (compte fermé) » quand
    son compte l'est (`EtatsAuteurs`) — le KPI se sert encore, son auteur
    n'est plus là pour le reprendre."""
    auteur = auteur_vu(dc, defn)
    if etats is not None and isinstance(defn, dict) and etats.ferme(defn.get("auteur_id")) is True:
        return auteur + COMPTE_FERME
    return auteur


def trier_kpis_sql(defns):
    """Les définitions par titre — accents et casse ignorés —, puis par clé :
    l'ordre du cockpit (`/api/meta`, `/api/kpisql`) et du MCP (`list_kpis`)."""
    def cle(d):
        t = unicodedata.normalize("NFD", str(d.get("titre") or d.get("cle") or ""))
        return ("".join(c for c in t if unicodedata.category(c) != "Mn").casefold(),
                str(d.get("cle") or ""))
    return sorted((d for d in defns or () if isinstance(d, dict)), key=cle)


# ── Les tableaux servis : les aides du socle et du MCP ──────────────────────
# `tableaux_core` porte les règles — qui compose, qui lit, qui modifie, ce
# qui est officiel et s'il engage encore (`verifier`) ; ces aides les
# BRANCHENT pour les deux portes qui servent un tableau à un lecteur : ce
# socle et le MCP (`mcp_core`, qui les importe d'ici). Un tableau NOMME des
# clés, il ne donne jamais une donnée : ses cartes se jugent sous le profil
# du LECTEUR, une fois par requête (`LectureDesCartes`), celles qu'il ne lit
# pas se comptent sans se nommer, et le tableau d'un autre dont il ne voit
# aucune carte n'existe pas pour lui (`tableau_au_lecteur`).

# La forme d'une clé de carte (`tableaux_core.CLE_RX`) : un module dont la
# clé ne l'a pas n'entre dans aucun tableau.
_CLE_CARTE = re.compile(tableaux_core.CLE_RX)
# Les champs qu'un refus de `tableaux_core` nomme en tête de son message :
# seuls ceux-là entrent à un journal, le socle (`acces_log`) comme le MCP
# (`mcp_log`) — jamais la valeur refusée.
CHAMPS_TABLEAU = ("titre", "cartes", "portee", "domaine", "cle", "plafond", "entree", "compte",
                  "tableau", "retirer_masquees", "version")


def _sans_lever(juge, cle):
    """Le verdict d'un juge (`visible(cle)`, `connue(cle)`) qui ne lève
    jamais : ce qu'on ne sait pas juger ne passe pas."""
    try:
        return bool(juge(cle))
    except Exception:  # noqa: BLE001
        return False


def _verdict_de(juge, cle):
    """Le verdict d'une carte en TROIS états : True, False, ou None — sans
    verdict. Un juge qui lève, ou qui rend autre chose qu'un booléen, ne
    juge rien."""
    try:
        v = juge(cle)
    except Exception:  # noqa: BLE001
        return None
    return v if isinstance(v, bool) else None


class LectureDesCartes:
    """LE jugement des cartes d'un tableau pour UN lecteur, le temps d'une
    requête — le socle (le compte de la requête) et le MCP (le compte relu,
    `mcp_core`) — : chaque carte se juge UNE fois, et ce verdict sert à tout
    ce que la requête en fait — la montrer, la compter, la retirer. Une
    mesure qui se rétablit en cours de route ne fait pas partir une carte
    classée sur une panne (`retirer_masquees`).

    - `verdict(cle)` → True, False, ou None (sans verdict) : un MODULE du
      registre, par la mesure des droits du profil (`modules_vus`) — None
      quand elle est en panne (`erreur`) ; une clé `sql_<cle>`, par la
      preuve de sa requête sous le profil (`kpi_sql_core.visible`, gardée
      par `preuves`) — False, sûrement, pour une clé que les définitions
      courantes ne connaissent pas, ou le PRIVÉ d'un autre compte (absent
      de `defns`), None quand les définitions ne se lisent pas (`defns`
      None) ou que la preuve ne se fait pas ; toute autre clé n'est pas une
      carte : False ;
    - `visible(cle)` : un verdict vrai ;
    - `connue(cle)` : au registre — un module, ou un KPI en SQL courant qui
      n'est pas le privé d'un autre (celui-là se lit comme inconnu) ;
      définitions illisibles : une clé `sql_` vaut connue — jamais montrée,
      jamais perdue ;
    - `masquee(cle)` : connue et pas visible — sans verdict compris : ce qui
      ne se juge pas ne se montre pas, et reste (`garder_masquees`) ;
    - `prouver(cles)` : les KPI en SQL parmi `cles` se prouvent ENSEMBLE,
      sous une connexion du profil — la garde de `preuves` en retient les
      verdicts, que `verdict` relit ;
    - `raison(cle)` : pourquoi une carte est sans verdict — la classe d'une
      erreur, seule à descendre au client (un 503) ;
    - `definition(cle)` : celle d'un KPI en SQL connu, ou None ; `titre(cle)` :
      son titre (une donnée signée), ou None."""

    def __init__(self, registre, modules_vus, defns, lecteur, preuves, erreur=None,
                 erreur_defns=None):
        self._registre = frozenset(registre or ())
        self._modules = frozenset(modules_vus or ())
        self._defns = defns                 # {sql_<cle>: définition} ; None : illisibles
        self._lecteur = lecteur
        self._preuves = preuves
        self.erreur = erreur                # la mesure des droits en panne : sa classe
        self._erreur_defns = erreur_defns
        self._vus = {}

    def prouver(self, cles):
        if not self._defns:
            return
        a_prouver = [self._defns[c] for c in dict.fromkeys(cles or ())
                     if c in self._defns and c not in self._vus]
        if not a_prouver:
            return
        try:
            kpi_sql_core.visibles(a_prouver, self._lecteur, self._preuves)
        except Exception:  # noqa: BLE001 — chaque carte se prouvera seule, fermée
            pass

    def _juger(self, cle):
        if cle in self._registre:
            return None if self.erreur else cle in self._modules
        if kpi_sql_core.cle_de(cle) is None:
            return False
        if self._defns is None:
            return None
        d = self._defns.get(cle)
        if d is None:
            return False
        return _verdict_de(lambda _c: kpi_sql_core.visible(d, self._lecteur, self._preuves), cle)

    def verdict(self, cle):
        if cle not in self._vus:
            self._vus[cle] = self._juger(cle)
        return self._vus[cle]

    def visible(self, cle):
        return self.verdict(cle) is True

    def connue(self, cle):
        if cle in self._registre:
            return True
        if kpi_sql_core.cle_de(cle) is None:
            return False
        return self._defns is None or cle in self._defns

    def masquee(self, cle):
        return self.connue(cle) and not self.visible(cle)

    def raison(self, cle):
        if cle in self._registre:
            return self.erreur or "erreur"
        if self._defns is None:
            return self._erreur_defns or "erreur"
        d = self._defns.get(cle)
        try:
            sonde = self._preuves.erreur((self._lecteur or {}).get("profil"), d) if d else None
        except Exception:  # noqa: BLE001
            sonde = None
        return str(sonde or "").split(":", 1)[0].strip() or "preuve"

    def definition(self, cle):
        return (self._defns or {}).get(cle)

    def titre(self, cle):
        d = self.definition(cle)
        return (d.get("titre") or d.get("cle")) if d else None


def cartes_au_lecteur(cartes, verdict, connue):
    """→ `(visibles, masquees, sans_verdict)` : les clés d'un tableau que le
    LECTEUR voit, dans leur ordre ; le NOMBRE de celles qu'il ne lit
    sûrement pas — jamais leur nom ; le NOMBRE de celles qui ne se jugent
    pas (la mesure de ses droits en panne, une preuve sans réponse) : elles
    ne se montrent pas, et ne se comptent pas « hors de son profil » — la
    forme servie dit alors `mesure: "indisponible"`. `verdict(cle)` : True,
    False ou None (`LectureDesCartes.verdict` ; un juge booléen vaut aussi) ;
    `connue(cle)` : la clé est au registre — un module, ou un KPI en SQL
    courant. Une clé que le registre ne connaît plus (un KPI retiré) n'est
    ni montrée ni comptée ; le KPI en SQL PRIVÉ d'un autre compte n'est pas
    connu de ce lecteur : il se lit comme une clé qui n'existe pas, et ne se
    compte pas davantage."""
    visibles, masquees, sans_verdict = [], 0, 0
    for c in dict.fromkeys(c for c in cartes or () if isinstance(c, str)):
        if not _sans_lever(connue, c):
            continue
        v = _verdict_de(verdict, c)
        if v is True:
            visibles.append(c)
        elif v is False:
            masquees += 1
        else:
            sans_verdict += 1
    return visibles, masquees, sans_verdict


def _a_lui(tableau, compte):
    """Ce tableau est-il celui de ce lecteur (`compte`, son `id`) ?"""
    t = tableau if isinstance(tableau, dict) else {}
    lecteur = tableaux_core._entier((compte or {}).get("id")) if isinstance(compte, dict) else None
    return lecteur is not None and tableaux_core._entier(t.get("proprietaire_id")) == lecteur


def _lu_de_tous(tableau):
    """Partagé ou officiel — ce que d'autres que son propriétaire lisent ;
    « Mon espace » et le personnel, jamais."""
    t = tableau if isinstance(tableau, dict) else {}
    return not t.get("espace") and t.get("portee") in ("partage", "officiel")


def tableau_au_lecteur(tableau, compte, verdict, connue):
    """Ce tableau se SERT-il à ce lecteur (`compte`) ? Le sien, toujours —
    « Mon espace » compris. Le PERSONNEL d'un autre — son « Mon espace »
    compris —, jamais : ni à un superadmin, ni à qui en verrait une carte ;
    ce prédicat le refuse lui-même, quoi que ses appelants aient filtré.
    Un partagé ou un officiel qu'il pourrait supprimer (`supprimable` : un
    superadmin qui modère), oui ; celui d'un autre, s'il y voit au moins
    UNE carte. Sinon il n'existe pas pour lui : ni dans une liste, ni par
    son numéro, ni par son titre, et une écriture dessus reçoit le refus
    d'un numéro inconnu — son titre se lit de tout compte qui y voit une
    carte, et de tout superadmin ; un autre, qui n'en voit aucune, n'y a
    rien à lire."""
    t = tableau if isinstance(tableau, dict) else {}
    if _a_lui(t, compte):
        return True
    if not _lu_de_tous(t):
        return False
    if t.get("supprimable") is True:
        return True
    return bool(cartes_au_lecteur(t.get("cartes"), verdict, connue)[0])


def montrer_au_lecteur(liens, compte, L, titres, tableaux):
    """Ce que des demandes nomment (`kpi:<clé>`, `tableau:<numéro>`) → `{lien:
    titre}`, pour ce que CE lecteur peut ouvrir (`demandes_core.servies`). Le
    reste n'y est pas : ni une carte masquée, ni un tableau qu'il ne lit pas ne
    se nomment. `L` : son jugement (`LectureDesCartes`) ; `titres(cle)` : le
    titre d'un module ; `tableaux()` : ceux que ce compte lit."""
    refs = {lien: lien.partition(":")[::2] for lien in liens}
    L.prouver([ref for genre, ref in refs.values() if genre == "kpi"])
    lus = ({t["id"]: t for t in tableaux()} if any(g == "tableau" for g, _ in refs.values())
           else {})
    out = {}
    for lien, (genre, ref) in refs.items():
        if genre == "kpi":
            if L.visible(ref):
                out[lien] = L.titre(ref) or titres(ref) or ref
        elif tableau_au_lecteur(lus.get(int(ref)), compte, L.verdict, L.connue):
            out[lien] = lus[int(ref)]["titre"]
    return out


def juger_sujet(L, cle, acces):
    """Le chiffre dont parle une demande : son auteur le lit (`L` : son jugement,
    `LectureDesCartes`) ; pour demander un accès, il suffit qu'il existe."""
    if not (L.connue(cle) if acces else L.visible(cle)):
        raise ValueError("sujet : ce chiffre n'existe pas, ou ce compte n'y a pas accès — à faire "
                         ": faire la demande sans le nommer, ou demander l'accès")


def juge_du_lien(compte, montrer, conn_factory, kw):
    """Le juge du lien d'une réponse (`demandes_core.avancer`) : qui répond peut
    l'ouvrir, et l'auteur de la demande aussi. `montrer(compte, liens)` :
    `montrer_au_lecteur` pour ce compte."""
    def juger(lien, d):
        if lien not in montrer(compte, [lien]):
            raise ValueError("lien : ce chiffre ou ce tableau n'existe pas, ou ce compte n'y a "
                             "pas accès")
        auteur = comptes_core.par_id(conn_factory, d["auteur_id"], **kw) if d["auteur_id"] else None
        if auteur and auteur.get("actif") and lien not in montrer(auteur, [lien]):
            raise ValueError("lien : la personne qui a fait la demande n'y a pas accès — à faire : "
                             "partager ce tableau ou lui donner accès aux données, puis "
                             "recommencer")
    return juger


def tableaux_au_lecteur(tableaux, compte, verdict, connue):
    """Une LISTE de tableaux → `(servis, retenus)` : ceux qui se servent à
    ce lecteur (`tableau_au_lecteur`), dans leur ordre ; `retenus`, vrai
    quand le partagé ou l'officiel d'un autre n'a pas été servi FAUTE DE
    VERDICT — aucune carte qu'il voie, mais au moins une qui ne se juge pas
    (la mesure de ses droits en panne, une preuve sans réponse) : il y en a
    peut-être une qu'il lit. La liste le dit (`mesure: "indisponible"`) — un
    booléen : ni un nombre, ni un titre, ni un numéro."""
    servis, retenus = [], False
    for t in tableaux or ():
        if tableau_au_lecteur(t, compte, verdict, connue):
            servis.append(t)
        elif not retenus and not _a_lui(t, compte) and _lu_de_tous(t):
            retenus = cartes_au_lecteur(t.get("cartes"), verdict, connue)[2] > 0
    return servis, retenus


# Les NOMBRES d'une vérification (`tableaux_core.verifier`) : ils comptent
# aussi les cartes que le lecteur ne voit pas.
_NOMBRES_DU_VERDICT = ("non_confirmees", "en_derive")


def verdict_au_lecteur(verdict, masquees, sans_verdict):
    """Le verdict d'un officiel (`tableaux_core.verifier`) tel qu'un LECTEUR
    le reçoit. Ses nombres (`non_confirmees`, `en_derive`) comptent aussi
    les cartes qu'il ne voit pas : par soustraction — il sait lesquelles des
    siennes sont confirmées (`calibrees`) —, il déduirait l'état d'une
    carte masquée. Ils ne se servent donc qu'à qui voit TOUTES les cartes :
    `masquees` nul, et aucune sans verdict (sinon la forme dit `mesure:
    "indisponible"`) ; aux autres, les motifs et ce qui ne dit rien d'une
    carte — la date d'un rejeu périmé, `rejeu_futur`, `aucun_rejeu`. None
    → None."""
    if not isinstance(verdict, dict):
        return verdict
    if not masquees and not sans_verdict:
        return dict(verdict)
    return {k: v for k, v in verdict.items() if k not in _NOMBRES_DU_VERDICT}


def garder_masquees(avant, donnees, masquee):
    """Les cartes d'une MODIFICATION → la liste à écrire : `donnees`, celles
    que l'auteur voit et renvoie, dans SON ordre, et, chacune à sa place,
    celles du tableau qu'il ne voit pas (`masquee(cle)` : au registre, hors
    de son profil) — il ne les connaît pas : il ne les garde ni ne les
    retire, elles restent. Une masquée suit la carte gardée qui la précédait
    dans `avant` (en tête s'il n'y en a pas) : renvoyer les cartes visibles
    telles quelles rend le tableau tel quel. Une clé que le registre ne
    connaît plus ne se garde pas. Au-delà de `tableaux_core.MAX_CARTES` :
    ValueError, qui compte les masquées sans les nommer."""
    donnees = list(donnees or ())
    gardees = set(donnees)
    ancre, apres = None, {}
    for c in avant or ():
        if c in gardees:
            ancre = c
        elif _sans_lever(masquee, c):
            apres.setdefault(ancre, []).append(c)
    out = list(apres.get(None, ()))
    for c in donnees:
        out.append(c)
        out.extend(apres.get(c, ()))
    if len(out) > tableaux_core.MAX_CARTES:
        raise ValueError("cartes : %d, plus %d que tu ne vois pas et que ce tableau garde : c'est "
                         "trop, %d au plus — à faire : retires-en %d parmi celles que tu vois"
                         % (len(donnees), len(out) - len(donnees), tableaux_core.MAX_CARTES,
                            len(out) - tableaux_core.MAX_CARTES))
    return out


def ordre_complet(avant, donnees, vues):
    """Un nouvel ORDRE, envoyé par un lecteur → la liste COMPLÈTE à ranger
    (`tableaux_core.ordonner`). `donnees` : les cartes qu'il voit, dans SON
    ordre — exactement celles de `vues` (ce que sa lecture lui montre),
    sinon `tableaux_core.Conflit` : une carte épinglée, retirée, ou dont le
    verdict a changé depuis la page qu'il a sous les yeux (409, il relit).
    Toute autre carte du tableau — hors de son profil, sans verdict, ou que
    le registre ne connaît plus — reste, à sa place : après la carte vue
    qui la précédait, en tête s'il n'y en a pas (la règle de
    `garder_masquees`). Ranger ne retire ni n'ajoute : à la différence d'une
    modification, même une clé que le registre a oubliée reste — un ordre
    n'est pas un ménage."""
    donnees = list(donnees or ())
    if sorted(donnees) != sorted(dict.fromkeys(vues or ())):
        raise tableaux_core.Conflit(
            "cartes : cet ordre ne correspond pas aux cartes que tu vois (l'une a pu être ajoutée, "
            "retirée ou devenir visible entre-temps), et ranger n'en ajoute ni n'en retire — à "
            "faire : relis le tableau, puis recommence")
    envoyees = set(donnees)
    return garder_masquees(avant, donnees, lambda c: c not in envoyees)


def retirer_masquees(avant, donnees, verdict, connue):
    """Les cartes d'une modification qui RETIRE celles que son auteur ne voit
    pas (`"retirer_masquees": true`) → `(gardees, parties, indecises)`.
    Chaque carte du tableau se juge UNE fois, en trois états (`verdict` :
    True, False, None — `LectureDesCartes.verdict`), et CE verdict sert au
    classement comme au contrôle. `gardees` : la liste à écrire — `donnees`,
    celles qu'il envoie, dans SON ordre, ou, sans elles (None), celles du
    tableau qu'il voit, dans l'ordre du tableau. Le contraire de
    `garder_masquees` : rien ne se rajoute. `parties` : celles du tableau
    qui partent sans qu'il les voie — elles ne se nomment jamais, ni ne se
    comptent pour lui (une clé que le registre ne connaît pas en est).
    Elles partent pour TOUS les lecteurs : seulement sur un « non » SÛR — un
    module mesuré sans erreur et absent de ce qu'il voit ; une clé `sql_`
    dont les définitions se lisent et qui est inconnue, privée d'un autre,
    ou que sa preuve refuse ; toute autre clé n'est pas une carte.
    `indecises` : celles des `parties` qui n'ont pas ce « non » sûr — sans
    verdict : l'appelant rend alors 503, et rien n'est retiré."""
    avant = [c for c in avant or () if isinstance(c, str)]
    jugees = {c: _verdict_de(verdict, c) for c in avant}
    gardees = (list(donnees) if donnees is not None
               else [c for c in avant if jugees[c] is True and _sans_lever(connue, c)])
    parties = [c for c in avant if c not in gardees and jugees[c] is not True]
    indecises = [c for c in parties if jugees[c] is not False]
    return gardees, parties, indecises


def refus_non_calibrees(erreur, visible):
    """Le refus d'un officiel dont des cartes ne sont pas validées
    (`tableaux_core.NonCalibrees`), dit au LECTEUR → `(message, cles)` : les
    clés qu'il voit, nommées (le cockpit les lit dans `cles`) ; les autres —
    hors de son profil, ou que le registre ne connaît plus — comptées, sans
    un nom. Un officiel ne porte que des chiffres validés que son
    propriétaire lit."""
    toutes = list(getattr(erreur, "cles", None) or ())
    cles = [c for c in toutes if _sans_lever(visible, c)]
    autres = len(toutes) - len(cles)
    if not autres:
        return str(tableaux_core.NonCalibrees(cles)), cles
    hors = "%d carte%s que tu ne vois pas" % (autres, "" if autres == 1 else "s")
    if cles:
        return ("%s ; %s, qu'un tableau officiel ne peut pas contenir non plus"
                % (tableaux_core.NonCalibrees(cles), hors)), cles
    return ("cartes : %s — un tableau officiel ne contient que des chiffres validés que son "
            "propriétaire voit — à faire : demande l'accès à ces cartes à un superadmin, ou "
            "compose un autre tableau avec les cartes que tu vois"
            % hors), cles


def proprietaire_vu(tableau, etats=None):
    """Le propriétaire d'un tableau tel qu'on le lit partout — le cockpit, le
    MCP : l'adresse rangée à la composition (un instantané), suivie de
    « (compte fermé) » quand son compte l'est (`EtatsAuteurs`). Jamais son
    identifiant."""
    t = tableau if isinstance(tableau, dict) else {}
    qui = str(t.get("proprietaire") or "").strip() or "?"
    if etats is not None and etats.ferme(t.get("proprietaire_id")) is True:
        return qui + COMPTE_FERME
    return qui


def calibrees_au_lecteur(root, cles_modules, lecture, conn_factory=None, *, meta_db=None,
                         dialect="mysql"):
    """Les cartes que le LECTEUR voit et qu'un chiffre connu confirme,
    triées — celles qu'un tableau officiel peut porter : des MODULES du
    registre, qu'une entrée réelle de `calibration.json` nomme et
    que le DERNIER rejeu a rendus `ok` (`tableaux_core.cles_calibrees`) ; des
    KPI en SQL validés (`references_core.confirmes`). `lecture` : le jugement
    de ses cartes (`LectureDesCartes`), prouvées ensemble. Échec ouvert : ce
    qui ne se lit pas ne confirme rien."""
    candidates = [c for c in cles_modules or () if isinstance(c, str) and _CLE_CARTE.fullmatch(c)]
    calibrees = tableaux_core.cles_calibrees(root, candidates, conn_factory=conn_factory,
                                             meta_db=meta_db, dialect=dialect)
    try:
        calibrees |= set(references_core.confirmes(conn_factory, root=root, meta_db=meta_db,
                                                   dialect=dialect)[0])
    except Exception:  # noqa: BLE001 — sans base, ou muette
        pass
    lecture.prouver(sorted(calibrees))
    return sorted(c for c in calibrees if _sans_lever(lecture.visible, c))


class _Porte:
    """Le middleware ASGI des comptes : résout le jeton de CHAQUE requête
    (cookie de session ou bearer), pose le compte dans le contexte
    (`comptes_core.COURANT`, `request.state.compte`) et refuse ce qui n'a
    pas de compte hors des chemins publics. ASGI pur, pas
    `BaseHTTPMiddleware` : la route s'exécute dans la même tâche, le
    contexte lui parvient sans détour."""

    def __init__(self, app, resoudre, publics_prefixes=(), publics_exacts=(), journal=None):
        self.app = app
        self.resoudre = resoudre
        self.journal = journal or (lambda m: print(m, file=sys.stderr))
        self.prefixes = tuple(_PUBLICS_PREFIXES) + tuple(publics_prefixes)
        self.exacts = tuple(_PUBLICS_EXACTS) + tuple(publics_exacts)

    def public(self, path, method="GET"):
        """La connexion (`POST /api/session`) et son état (`GET`) sont
        publics ; la changer ou la fermer exige un compte."""
        if path == "/api/session":
            return method in ("GET", "POST")
        return path in self.exacts or any(path.startswith(p) for p in self.prefixes)

    @staticmethod
    def jeton_de(scope):
        """→ (clair, natures acceptées) : un bearer est une clé d'API, un
        cookie une session — jamais l'inverse, et jamais un refresh OAuth."""
        headers = {k.decode("latin-1").lower(): v.decode("latin-1")
                   for k, v in scope.get("headers") or []}
        auth = headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            return auth[7:].strip() or None, ("cle",)
        for part in headers.get("cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == comptes_core.COOKIE:
                return v.strip() or None, ("session",)
        return None, ()

    @staticmethod
    async def _json(send, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json; charset=utf-8"),
                                (b"content-length", str(len(body)).encode()),
                                (b"cache-control", b"no-store")]})
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        compte, jeton, panne = None, None, None
        clair, natures = self.jeton_de(scope)
        if clair:
            try:
                # La résolution PARLE à la base méta (deux SELECT, parfois un
                # UPDATE de glissement, et cinq CREATE TABLE tant que la base
                # n'a pas répondu au montage) : elle s'exécute dans un fil,
                # jamais sur la boucle d'événements — une base méta lente y
                # figerait TOUTES les requêtes du serveur, y compris celles
                # qui n'ont pas de compte à résoudre.
                from starlette.concurrency import run_in_threadpool
                res = await run_in_threadpool(self.resoudre, clair, natures)
                if res:
                    compte, jeton = res
            except Exception as e:  # noqa: BLE001 — base méta injoignable
                panne = e
        etat = scope.setdefault("state", {})
        etat["compte"], etat["jeton"] = compte, jeton
        marque = comptes_core.COURANT.set(compte)
        try:
            if compte is None and not self.public(scope.get("path") or "/",
                                                  (scope.get("method") or "GET").upper()):
                if panne is not None:
                    # Fail-CLOSED, et il se dit : 401 inviterait à se connecter
                    # sur une base qui ne répondra pas davantage. Le détail
                    # (hôte, utilisateur) va au journal, pas au client.
                    self.journal("comptes : la base du cockpit ne répond pas — %s: %s"
                                 % (type(panne).__name__, panne))
                    return await self._json(send, 503, {
                        "error": BASE_MUETTE + " — à faire : réessayer dans quelques minutes"})
                return await self._json(send, 401, {"error": "connexion requise"})
            await self.app(scope, receive, send)
        finally:
            comptes_core.COURANT.reset(marque)


# ── La licence : le droit d'usage, vérifié sur place ───────────────────────
# Bloquée (`licence_core.droit(...)["bloque"]`), la licence ferme les routes
# `/api/` du cockpit : 402 « Payment Required », un statut que rien d'autre
# n'y rend — le front y reconnaît l'écran de la licence sans le confondre
# avec un refus de profil (403), une base muette (503) ou une session perdue
# (401, qui recharge la page). Restent ouvertes celles qui font SORTIR de
# l'arrêt : l'état (`/api/meta`, qui le dit), se connecter et se déconnecter,
# son compte (`/api/session…`), la licence (`/api/licence…` : poser une clé,
# en redemander une), l'activation d'un compte, le premier compte, et les
# comptes (`/api/comptes…` : le superadmin qui pose la clé doit pouvoir
# entrer, et en inviter un autre). La liste est FERMÉE : toute autre route
# sous `/api/` — du socle ou ajoutée par l'instance, la console SQL comme un
# export — est bloquée tant qu'elle n'y entre pas, et rien de l'instance
# (ni `public`, ni `meta_extra`) ne l'allonge. Hors `/api/`, le middleware ne
# lit rien : la page (qui montre l'écran), ses statiques, `/healthz` (qui ne
# touche jamais la base : la plateforme sonde un serveur qui démarre
# toujours), le MCP (qui refuse dans chacun de ses outils) et l'OAuth.
_LICENCE_LIBRES_EXACTS = ("/api/meta", "/api/session", "/api/licence", "/api/activation",
                          "/api/activation/etat", "/api/premier-compte",
                          "/api/premier-compte/ouverture", "/api/comptes")
_LICENCE_LIBRES_PREFIXES = ("/api/session/", "/api/licence/", "/api/comptes/")
_LICENCE_STATUT = 402
# Poser une clé et la redemander au control plane — deux gestes de
# superadmin : pas plus de `_LICENCE_PLAFOND` essais par fenêtre, chacun le
# sien — une clé se colle une fois, une vérification se demande rarement.
# La redemande a en plus son plafond du JOUR (`_LICENCE_ACTUALISER_JOUR`) :
# le control plane tient son propre quota, que le cycle et la synchro du
# poste usent aussi ; ce plafond reste en dessous, sur 24 heures glissantes.
# Comptés EN MÉMOIRE, par processus : un garde-fou contre la boucle.
_LICENCE_PLAFOND = (5, 600)
_LICENCE_ACTUALISER_JOUR = (10, 86400)
# Les gestes du dirigeant relayés au control plane — l'abonnement
# (`abonnement_core`), la contribution (`contribution_core`) et les
# invitations (`parrainage_core`) : chaque demande y part, et le control
# plane tient ses propres quotas. Ces plafonds-ci, par fenêtre de dix
# minutes, arrêtent la boucle d'un onglet, pas le dirigeant. La contribution
# se lit à chaque ouverture de la page Licence : sa lecture a le sien.
_ABONNEMENT_PLAFOND = (10, 600)
_CONTRIBUTION_PLAFOND = (10, 600)
_CONTRIBUTION_LUE_PLAFOND = (40, 600)
_INVITATIONS_PLAFOND = (20, 600)
# Les refus du control plane qu'un geste relaie tels quels — sa phrase et
# ses champs nommés : la licence qui ne donne plus le droit (403), un lien
# qui manque ou une invitation qui n'attend plus (409), une saisie refusée
# (422), un quota (429) ; un 404 seulement là où il dit « inconnue ».
_CP_RELAYES = (403, 409, 422, 429)
# Le 409 d'un geste du poste quand le verrou des réglages est pris : un
# geste des profils, le secret du MCP ou la CLI écrit au même moment.
_LICENCE_REGLAGES_PRIS = ("licence : les réglages de cet ordinateur sont en cours de modification "
                          "(les profils, le secret de l'accès de Claude, ou une commande du "
                          "terminal) — à faire : réessayer dans un instant")


def _cle_refusee(raison):
    """Pourquoi une clé collée est refusée, dit à qui l'a collée : les raisons
    du juge (`sync.licence.RAISON_*`) sont celles du terminal et du journal
    des accès. Une raison qui dit déjà quoi faire passe telle quelle."""
    if " — à faire : " in raison:
        return raison
    if raison == _sync_licence.RAISON_HORLOGE:
        return ("la date de ce serveur est en retard sur celle de la clé — à faire : mettre le "
                "serveur à l'heure, puis réessayer")
    if raison.startswith(_sync_licence.RAISON_INSTANCE.split("%s")[0]):
        return "c'est la clé d'une autre installation — à faire : demander la vôtre à Naolytics"
    return ("cette clé n'est pas authentique, ou elle est incomplète — à faire : coller la clé "
            "entière, telle que Naolytics l'a envoyée")


def _chemin_de_route(scope):
    """Le chemin que le ROUTEUR juge : `path` sans le `root_path` de la
    plateforme, la règle de Starlette (`get_route_path`) — la porte de la
    licence décide sur le chemin qui choisira la route, jamais sur un autre
    qu'un préfixe de montage déguiserait."""
    path = scope.get("path") or "/"
    racine = scope.get("root_path") or ""
    if racine and path.startswith(racine) and path[len(racine):len(racine) + 1] == "/":
        return path[len(racine):]
    return path


def _racine_licence(root):
    """La racine que juge la licence : `root`, sinon le répertoire courant du
    serveur — la règle de `racine()` dans `monter_socle`, pour que la clé du
    fichier et l'instance attendue du marqueur se lisent au même endroit."""
    if root is not None:
        return Path(root)
    try:
        return Path.cwd()
    except OSError:  # un répertoire courant disparu : le juge dira « aucune clé »
        return Path(".")


def _droit_licence(root, conn_factory, meta_db, dialect, journal=None):
    """LE verdict de la licence de ce socle : `licence_core.droit`, appelé
    comme ATTRIBUT DU MODULE (un seul juge, que la suite remplace), sur la
    racine de l'instance et LA fabrique du socle — le middleware, `/api/meta`
    et `/api/licence` partagent ainsi le même verdict gardé (le juge le
    garde 30 s par racine et par fabrique ; une clé posée l'oublie). Lit un
    fichier, vérifie des signatures, interroge la base méta : à appeler dans
    un fil, jamais sur la boucle d'événements. Le juge est total ; s'il
    levait quand même, le verdict serait `unknown` — le cockpit s'arrête
    plutôt que de servir sans savoir, et le dit (`journal`)."""
    try:
        return licence_core.droit(root=_racine_licence(root), conn_factory=conn_factory,
                                  meta_db=meta_db, dialect=dialect)
    except Exception as e:  # noqa: BLE001 — le juge est total ; sinon, fermé
        if journal is not None:
            journal("licence : le juge a levé (%s) — le cockpit s'arrête plutôt que de servir "
                    "sans savoir" % type(e).__name__)
        return licence_core.verdict("unknown", raison=licence_core.RAISON_INTERNE)


def _refus_licence(d):
    """Le corps du 402 : le message du juge en `error` (la forme que lit le
    front, `erreurDe`), et l'état qui fait basculer sur l'écran de la
    licence. Jamais la clé : le verdict n'en porte pas."""
    message = d.get("message") or licence_core.verdict("unknown")["message"]
    return {"error": message,
            "licence": {"statut": d.get("statut") or "unknown", "bloque": True,
                        "dernier_jour": d.get("dernier_jour"), "arret": d.get("arret"),
                        "message": message}}


class _Licence:
    """Le middleware ASGI de la licence, À L'INTÉRIEUR de `_Porte` (l'ordre
    se pose dans `monter_socle`) — une requête anonyme reçoit le 401 de la
    porte, jamais l'état de la licence ; une requête sous un compte, le 402
    si la licence bloque. ASGI pur, comme `_Porte` : le contexte du compte
    parvient à la route sans détour.

    Le chemin se juge AVANT le verdict : hors `/api/` et sur les routes
    libres, ni fichier, ni signature, ni base, ni fil. Ailleurs, le verdict
    (`juger`, qui appelle `licence_core.droit`) se calcule dans un fil, jamais
    sur la boucle — une base méta lente y figerait toutes les requêtes. Le
    juge est total ; un fil qui casse quand même ne sert pas sans savoir : le
    refus `unknown`, dit au journal. Le refus se dit au journal du serveur
    une fois par état (statut et message), jamais quand la licence sert."""

    def __init__(self, app, juger, journal=None):
        self.app = app
        self.juger = juger
        self.journal = journal or (lambda m: print(m, file=sys.stderr))
        self.dits = set()

    @staticmethod
    def libre(chemin):
        """Vrai si `chemin` ne demande pas le verdict : hors `/api/`, ou une
        route qui fait sortir de l'arrêt (`_LICENCE_LIBRES_*`)."""
        if not chemin.startswith("/api/"):
            return True
        return chemin in _LICENCE_LIBRES_EXACTS or any(
            chemin.startswith(p) for p in _LICENCE_LIBRES_PREFIXES)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or self.libre(_chemin_de_route(scope)):
            return await self.app(scope, receive, send)
        from starlette.concurrency import run_in_threadpool
        try:
            d = await run_in_threadpool(self.juger)
        except Exception as e:  # noqa: BLE001 — le juge est total ; un fil qui casse ne sert pas
            self.journal("licence : verdict non obtenu (%s) — le cockpit répond %d plutôt que de "
                         "servir sans savoir" % (type(e).__name__, _LICENCE_STATUT))
            d = licence_core.verdict("unknown", raison=licence_core.RAISON_INTERNE)
        if isinstance(d, dict) and d.get("bloque") is False:
            if self.dits:
                self.dits.clear()          # servie à nouveau : un arrêt futur se redira
            return await self.app(scope, receive, send)
        corps = _refus_licence(d if isinstance(d, dict) else {})
        etat = (corps["licence"]["statut"], corps["error"])
        if etat not in self.dits:
            self.dits.add(etat)
            self.journal("licence %s : %s — le cockpit répond %d sous /api/ (hors l'état, la "
                         "connexion, les comptes et la licence) ; le serveur reste démarré — à "
                         "faire : %s" % (etat[0], etat[1], _LICENCE_STATUT, licence_core.A_FAIRE))
        return await _Porte._json(send, _LICENCE_STATUT, corps)


def _ecrire_cle_si_meilleure(racine, cle):
    """Sur le POSTE : écrit `cle` dans `.doctrine-licence` si elle doit y
    prendre la place de la clé du fichier — la règle de la synchro et du
    juge (`sync.licence.remplace`, avec la révocation que le bloc `licence`
    du marqueur a enregistrée) : celle du fichier absente, illisible, d'une
    autre instance, RÉVOQUÉE ou qui s'arrête plus tôt ; jamais une clé
    révoquée elle-même. C'est le fichier versionné que le déploiement
    emporte, et que la synchro tient à jour. La clé a déjà été jugée
    valable (`licence_core.poser`) ; la règle ne fait que choisir d'écrire,
    jamais de servir. Atomique (`config.ecrire_cle_fichier`). Vrai si
    écrit."""
    attendue = _sync_config.instance_attendue(racine)
    formats = _sync_licence.FORMATS_PAR_SOURCE["fichier"]
    neuve = _sync_licence.valable(cle, attendue, formats=formats)[0]
    if neuve is None:
        return False
    texte = _sync_config.lire_cle_fichier(racine)
    actuelle = (_sync_licence.valable(texte, attendue, formats=formats)[0]
                if texte is not None else None)
    if not _sync_licence.remplace(neuve, actuelle,
                                  _sync_applier.read_marker(racine).get("licence")):
        return False
    _sync_config.ecrire_cle_fichier(racine, cle)
    return True


# ── Les profils de droits : l'onglet « Profils » de l'administration ───────
# Le moteur est `profils_core` ; ces routes le gardent. Lire est ouvert à
# tout superadmin, partout ; un GESTE (créer, modifier les sources,
# renommer, supprimer) ne se fait que depuis le POSTE — `PORT` absent ET
# `_requete_du_poste` — : l'URL d'administration du cluster n'existe que
# là, et `.doctrine.json` y est le fichier versionné. Chaque mutation exige
# un corps JSON du même site (403 EXPLICITE : `corps()` rendrait `{}` en
# silence), passe par un verrou global et un plafond de débit, et se
# journalise ; créer, modifier et supprimer se jouent en deux temps — le
# plan et son empreinte, puis l'exécution sous re-saisie du mot de passe.
_CORPS_PROFILS_MAX = 64 * 1024
_PLANS_PROFILS_TTL_S = 600
_PLANS_PROFILS_MAX = 16
_DEBIT_PROFILS = {"plan": 30, "appliquer": 10, "libelle": 30}     # par compte, sur 5 minutes
_DEBIT_FENETRE_S = 300
_EMPREINTE_RX = re.compile(r"^[0-9a-f]{8,64}\Z")


def _monter_profils(app, *, conn_factory, kw, journal, root, visibilite, kpis, invalider):
    """Les routes `/api/profils…` (superadmin). `kw()` : la base méta et le
    dialecte des comptes ; `invalider()` : oublie la mesure des droits du
    socle (et les preuves des KPI en SQL) après un geste."""
    from fastapi import Request
    from fastapi.responses import JSONResponse
    from starlette.concurrency import run_in_threadpool

    from core import profils_core as pc

    cc = comptes_core
    verrou = threading.Lock()                 # une mutation à la fois
    plans, garde_plans = {}, threading.Lock()
    debits, garde_debits = {}, threading.Lock()
    preuves = pc.Preuves()
    univers_lu = {"t": None, "v": None, "tj": None, "jokers": None}

    def refus(statut, message, **extra):
        return JSONResponse(dict({"error": message}, **extra), status_code=statut)

    def superadmin():
        """→ (compte, None), ou (None, la réponse de refus)."""
        c = cc.courant()
        if not c:
            return None, refus(401, "connexion requise")
        if not c.get("superadmin"):
            return None, refus(403, "réservé aux superadmins")
        return c, None

    def capacites(request):
        """Ce que CE serveur, pour CETTE requête, permet — calculé ici, jamais
        deviné par la page : `poste` (`PORT` absent ET la requête vient du
        poste), `admin_sql` (l'URL d'administration lisible : un booléen,
        jamais la valeur), `demo`, `recharge` (le serveur se relance seul
        après une écriture de `.env` ou `.doctrine.json`)."""
        poste = not os.environ.get("PORT") and _requete_du_poste(request) is None
        return {"poste": bool(poste), "admin_sql": pc.admin_posee(root),
                "demo": pc.en_demo(root), "recharge": pc.recharge()}

    def journaliser(compte, quoi, detail):
        cc.journaliser(conn_factory, compte, quoi, detail, **kw())

    async def refuser(compte, detail, statut, message):
        """Un refus journalisé (`refus`), le journal hors de la boucle."""
        await run_in_threadpool(journaliser, compte, "refus", detail)
        return refus(statut, message)

    async def garder_le_geste(compte, request, cap, geste):
        """Les deux gardes d'une mutation, refus journalisés : le même site
        (`_refus_du_corps` — JSON exact, `Sec-Fetch-Site` — et un `Origin`
        qui, s'il est là, est celui du cockpit), puis le poste."""
        if _refus_du_corps(request) is not None or _origine_etrangere(request):
            return await refuser(compte, "profil : %s d'un autre site" % geste, 403,
                                 "profils : requête refusée — un profil se règle depuis le "
                                 "cockpit, en JSON et du même site — à faire : recharger la page "
                                 "du cockpit, puis recommencer")
        if cap["poste"]:
            return None
        return await refuser(compte,
                             "profil : %s hors de l'ordinateur de l'installation" % geste, 403,
                             "profils : cela se fait dans le cockpit de l'ordinateur de "
                             "l'installation, qui a l'URL d'administration de la base et le "
                             "fichier %s du dépôt — à faire : y ouvrir Administration › Profils, "
                             "puis reporter le changement en production" % db_core.FICHIER)

    def trop_vite(compte, nature):
        """Le plafond de débit : `_DEBIT_PROFILS[nature]` gestes par compte sur
        cinq minutes — chaque plan ouvre une connexion d'administration."""
        maintenant = time.monotonic()
        with garde_debits:
            vus = [t for t in debits.get((compte["id"], nature), ()) if
                   maintenant - t < _DEBIT_FENETRE_S]
            if len(vus) >= _DEBIT_PROFILS[nature]:
                debits[(compte["id"], nature)] = vus
                return refus(429, "profils : trop de demandes en peu de temps — à faire : "
                                  "réessayer dans quelques minutes")
            vus.append(maintenant)
            debits[(compte["id"], nature)] = vus
        return None

    async def lire_corps(request, limite):
        """→ (corps, None) ou (None, la réponse de refus) : borné, un objet."""
        brut = await _lire_borne(request, limite)
        if brut is None:
            # Le refus commun des corps démesurés, au format des routes des
            # profils (« profils : … — à faire : … »).
            return None, refus(413, "profils : " + _trop_long(limite))
        try:
            body = json.loads(brut)
        except Exception:  # noqa: BLE001 — pas du JSON
            body = None
        if not isinstance(body, dict):
            return None, refus(400, "profils : corps illisible — à faire : un objet JSON")
        return body, None

    def indisponible(e, **extra):
        journal("profils : %s: %s" % (type(e).__name__, e))
        return refus(503, BASE_MUETTE + " — à faire : réessayer dans un instant ; si cela dure, "
                                        "prévenir la personne qui maintient l'installation",
                     **extra)

    def relance_apres(cap, avant):
        """Après un ÉCHEC d'`appliquer` : `.env` ou `.doctrine.json` ont-ils
        bougé depuis `avant` (`profils_core.fichiers_du_poste`, lue au début
        du geste ; None : le geste n'a pas commencé) ? → `{"redemarrage",
        "relancer"}`, comme pour un succès : le cockpit du poste redémarre
        alors (la page attend son retour avant de relire l'état), ou il est
        à relancer à la main."""
        change = avant is not None and pc.fichiers_du_poste(root) != avant
        return {"redemarrage": bool(change and cap["recharge"]),
                "relancer": bool(change and not cap["recharge"])}

    def au_journal(e):
        """Le texte complet d'un refus venu du serveur MySQL ou de
        `base_core` (déjà caviardé) : au journal du serveur, pas à la page."""
        if getattr(e, "detail", None):
            journal("profils : %s" % e.detail)

    def univers():
        """Ce que le badge voit, gardé cinq minutes (oublié après un geste)."""
        maintenant = time.monotonic()
        if univers_lu["t"] is not None and maintenant - univers_lu["t"] < pc.PREUVE_TTL_S:
            return univers_lu["v"]
        v = pc.univers_du_badge(conn_factory, kw()["dialect"])
        univers_lu.update(t=maintenant, v=v)
        return v

    def jokers_du_badge():
        """Le mode du serveur que voit le badge (`partial_revokes`), gardé
        cinq minutes comme l'univers : il dit quel schéma se coche entier.
        Un plan relit le mode sur le cluster d'administration."""
        maintenant = time.monotonic()
        if univers_lu["tj"] is not None and maintenant - univers_lu["tj"] < pc.PREUVE_TTL_S:
            return univers_lu["jokers"]
        j = pc.jokers_du_badge(conn_factory)
        univers_lu.update(tj=maintenant, jokers=j)
        return j

    def kpis_sql():
        return kpi_sql_core.courants(conn_factory, meta_db=kw()["meta_db"], dialect=kw()["dialect"])

    def noms_affiches(comptes):
        """{id: « Prénom Nom »}, sinon l'email : `lister` porte le prénom et le
        nom de chaque compte (l'identité de « Mon compte », lue en lot), et
        le nom se compose comme partout (`comptes_core.nom_affiche`)."""
        return {c["id"]: cc.nom_affiche(c, c) for c in comptes}

    def invalider_tout(request):
        """Après un geste : la mesure des droits du socle, les preuves des
        profils, l'univers du badge — et celle du MCP. `invalider()` est
        `_visibilite_invalider` du socle, qui oublie aussi la mesure du moteur
        MCP monté ici par le pont (`moteur_mcp(app)`, que pose
        `Engine.mount_into`) : UN oubli par geste. Si elle échoue avant
        d'atteindre le moteur, le pont s'appelle ici, pour qu'un profil changé
        ne garde pas l'ancienne mesure côté MCP."""
        preuves.invalider()
        univers_lu.update(t=None, v=None, tj=None, jokers=None)
        try:
            invalider()
            return
        except Exception as e:  # noqa: BLE001 — une mesure se refait d'elle-même au TTL
            journal("profils : invalidation du socle — %s" % type(e).__name__)
        oublier = getattr(moteur_mcp(request.app), "invalider_visibilite", None)
        if callable(oublier):
            try:
                oublier()
            except Exception as e:  # noqa: BLE001
                journal("profils : invalidation du MCP — %s" % type(e).__name__)

    @app.get("/api/profils")
    async def _profils(request: Request):
        """Les profils déclarés, ce que chacun prouve lire, ses cartes et ses
        comptes ; les comptes orphelins ; les sources proposables ; et ce que
        ce serveur permet (`capacites`)."""
        moi, r = superadmin()
        if r:
            return r
        cap = capacites(request)

        def lire():
            declares = pc._declares(root)
            comptes = cc.lister(conn_factory, **kw())
            noms = noms_affiches(comptes)
            try:
                sql = kpis_sql()
            except Exception:  # noqa: BLE001 — un compte de KPI en SQL n'est pas une garde
                sql = []
            sources, sources_erreur = [], None
            if not cap["poste"]:
                # Hors du poste, aucun geste ne s'en sert (le formulaire ne s'ouvre
                # pas) : l'univers du badge ne se calcule ni ne se sert — il nomme
                # chaque schéma et chaque table de l'entrepôt, au-delà des GRANT
                # du superadmin qui lit.
                sources_erreur = SOURCES_HORS_POSTE
            elif not cap["demo"]:
                try:
                    sources = pc.sources_proposees(univers(), pc.base_meta(root),
                                                   jokers_du_badge())
                except pc.Refus as e:
                    sources_erreur = e.message
                except Exception as e:  # noqa: BLE001 — le badge muet : rien à proposer
                    journal("profils : sources illisibles — %s: %s" % (type(e).__name__, e))
                    sources_erreur = ("la base de données ne répond pas — à faire : recharger la "
                                      "page dans un instant ; si cela dure, le signaler à votre "
                                      "IA")
            profils = []
            for nom, spec in sorted(declares.items()):
                v, m, _, erreur = filtrer_mesure(visibilite, nom, kpis)
                if cap["demo"]:
                    p = {"etat": "demo", "droits": None, "lit": {"schemas": [], "tables": []},
                         "utilisateur": None, "detail": None, "a_faire": None, "note": None}
                else:
                    p = preuves.de(nom, spec, root)
                profils.append({
                    "nom": nom, "label": spec.get("label") or nom, "url_env": spec.get("url_env"),
                    "url_posee": bool(secret.valeur(spec.get("url_env") or "", root)[0]),
                    "comptes": [{"id": c["id"], "email": c["email"], "nom_affiche": noms[c["id"]],
                                 "actif": bool(c.get("actif"))}
                                for c in comptes if c.get("profil") == nom],
                    "preuve": p,
                    "cartes": {"visibles": len(v),
                               "masquees": [k.get("title") or k.get("key") for k in m],
                               "erreur": (erreur.split(":", 1)[0].strip() or "erreur")
                               if erreur else None},
                    # Les PARTAGÉS seulement : le privé d'un autre ne se compte pas.
                    "kpis_sql": pc.kpis_sql_partages(sql, nom),
                    "dernier": len(declares) == 1,
                })
            orphelins = [{"id": c["id"], "email": c["email"], "nom_affiche": noms[c["id"]],
                          "profil": c.get("profil"), "actif": bool(c.get("actif"))}
                         for c in comptes if c.get("profil") not in declares]
            return {"capacites": cap, "profils": profils, "orphelins": orphelins,
                    "sources": sources, "sources_erreur": sources_erreur}

        try:
            return await run_in_threadpool(lire)
        except pc.Refus as e:
            return refus(e.statut, e.message)
        except Exception as e:  # noqa: BLE001
            return indisponible(e)

    def contexte():
        """Ce qu'un plan lit hors de `.doctrine.json` : les comptes (une
        suppression), ce que le badge voit (les sources), les KPI en SQL (ce
        que la suppression casse)."""
        demo = pc.en_demo(root)
        try:
            sql = kpis_sql()
        except Exception:  # noqa: BLE001
            sql = []
        comptes = cc.lister(conn_factory, **kw())
        try:
            vu = {} if demo else univers()
        except Exception as e:  # noqa: BLE001 — le badge muet n'est pas la base méta
            raise pc.Refus(502, "profils : la base de données ne répond pas (%s), ses sources "
                                "n'ont pas pu être lues : rien n'a été fait — à faire : réessayer "
                                "dans un instant ; si cela dure, le signaler à votre IA"
                                % type(e).__name__)
        return {"comptes": comptes, "univers": vu, "kpis_sql": sql}

    def retenir(empreinte, demande, compte):
        maintenant = time.monotonic()
        with garde_plans:
            for e in [e for e, x in plans.items() if maintenant - x["t"] > _PLANS_PROFILS_TTL_S]:
                plans.pop(e, None)
            while len(plans) >= _PLANS_PROFILS_MAX:
                plans.pop(min(plans, key=lambda e: plans[e]["t"]), None)
            plans[empreinte] = {"demande": json.loads(json.dumps(demande)),
                                "compte": compte["id"], "t": maintenant}

    @app.post("/api/profils/plan")
    async def _plan_profil(request: Request):
        """`{"geste": creer|modifier|supprimer, "nom", "label"?, "sources"?}` →
        `{"plan", "empreinte"}` — rien n'est écrit. Le plan se retient dix
        minutes, pour ce compte : `appliquer` ne reçoit que son empreinte."""
        moi, r = superadmin()
        if r:
            return r
        r = await garder_le_geste(moi, request, capacites(request), "plan")
        if r:
            return r
        body, r = await lire_corps(request, _CORPS_PROFILS_MAX)
        if r:
            return r
        r = trop_vite(moi, "plan")
        if r:
            return r

        def faire():
            return pc.planifier(root, body, **contexte())

        try:
            plan = await run_in_threadpool(faire)
        except pc.Refus as e:
            au_journal(e)
            return refus(e.statut, e.message)
        except Exception as e:  # noqa: BLE001
            await run_in_threadpool(journaliser, moi, "refus", "profil plan %s %s : %s" % (
                str(body.get("geste"))[:12], str(body.get("nom"))[:20], type(e).__name__))
            return indisponible(e)
        retenir(plan["empreinte"], body, moi)
        return {"plan": plan, "empreinte": plan["empreinte"]}

    @app.post("/api/profils/appliquer")
    async def _appliquer_profil(request: Request):
        """`{"empreinte", "mot_de_passe"}` → `{"resultat"}` : le plan retenu,
        RE-PLANIFIÉ à l'identique (409 sinon, avec le plan neuf), le mot de
        passe du superadmin re-saisi (les essais comptent comme une
        connexion), puis exécuté ; la relecture de SHOW GRANTS juge."""
        moi, r = superadmin()
        if r:
            return r
        cap = capacites(request)
        r = await garder_le_geste(moi, request, cap, "appliquer")
        if r:
            return r
        body, r = await lire_corps(request, _CORPS_PUBLIC_MAX)
        if r:
            return r
        empreinte = body.get("empreinte")
        mdp = body.get("mot_de_passe")
        if not isinstance(empreinte, str) or not _EMPREINTE_RX.match(empreinte) \
                or not isinstance(mdp, str) or not mdp:
            return refus(400, "profils : il manque le plan ou votre mot de passe — à faire : "
                              "refaire le plan, puis confirmer")
        r = trop_vite(moi, "appliquer")
        if r:
            return r
        if not verrou.acquire(blocking=False):
            return refus(409, "profils : un autre changement est en cours — à faire : attendre "
                              "qu'il finisse, puis recharger la page")
        try:
            with garde_plans:
                attente = plans.get(empreinte)
            if (not attente or attente["compte"] != moi["id"]
                    or time.monotonic() - attente["t"] > _PLANS_PROFILS_TTL_S):
                return refus(409, "profils : plan inconnu ou expiré — à faire : refaire le plan")
            demande = attente["demande"]
            geste_nom = "%s %s" % (demande.get("geste"), demande.get("nom"))
            # Où en est le geste quand une exception imprévue l'arrête : avant
            # `pc.appliquer`, rien n'est joué ; après, un ordre a pu passer.
            # `fichiers` : `.env` et `.doctrine.json` au début du geste — un
            # échec qui les a changés relance le cockpit (`relance_apres`).
            etape = {"geste": False, "fichiers": None}

            def faire():
                etape["fichiers"] = pc.fichiers_du_poste(root)
                try:
                    ok = cc.confirmer_mdp(conn_factory, moi["id"], mdp, **kw())
                except cc.TropDeConnexions as e:
                    return JSONResponse({"error": str(e)}, status_code=503,
                                        headers={"Retry-After": str(cc.REESSAI_S)})
                if ok is None:
                    journaliser(moi, "refus", "profil : trop d'essais")
                    return refus(429, "profils : trop d'essais de mot de passe — à faire : "
                                      "réessayer dans quelques minutes")
                if not ok:
                    journaliser(moi, "refus", "profil : mot de passe")
                    return refus(403, "profils : mot de passe refusé — à faire : saisir celui de "
                                      "votre compte")
                ctx = contexte()
                etape["geste"] = True
                return pc.appliquer(root, demande, empreinte, tester=secret.tester_mysql, **ctx)

            try:
                res = await run_in_threadpool(faire)
            except pc.Refus as e:
                au_journal(e)
                corps = {"error": e.message}
                if getattr(e, "plan", None):
                    retenir(e.plan["empreinte"], demande, moi)
                    corps.update(plan=e.plan, empreinte=e.plan["empreinte"])
                await run_in_threadpool(journaliser, moi, "refus", "profil %s : %s" % (
                    geste_nom, e.message[:120]))
                if e.statut >= 500 or e.statut == 409:
                    # Un ordre a pu passer : la mesure se refait.
                    invalider_tout(request)
                if e.statut >= 500:
                    # Un fichier a pu s'écrire avant la panne (`.env` après
                    # DROP USER, l'URL gardée d'un mot de passe tiré) : la
                    # page saura si le cockpit redémarre.
                    corps.update(await run_in_threadpool(relance_apres, cap, etape["fichiers"]))
                return JSONResponse(corps, status_code=e.statut)
            except Exception as e:  # noqa: BLE001
                # Imprévue : le geste a pu s'appliquer en partie (un DROP USER
                # joué, un fichier pas écrit). Elle se JOURNALISE — un geste
                # irréversible garde sa trace — et la page relit l'état.
                invalider_tout(request)
                await run_in_threadpool(journaliser, moi, "refus", "profil %s : %s" % (
                    geste_nom[:120], type(e).__name__))
                relance = await run_in_threadpool(relance_apres, cap, etape["fichiers"])
                if not etape["geste"]:
                    return indisponible(e, **relance)
                journal("profils : %s — %s: %s" % (geste_nom, type(e).__name__, secret.caviarder(
                    str(e), secret.valeurs_secretes(root))))
                return refus(500, "profils : le changement a pu être fait en partie (%s) — à "
                                  "faire : recharger la page, qui montre l'état réel, puis le "
                                  "signaler à votre IA" % type(e).__name__, **relance)
            if isinstance(res, JSONResponse):
                return res
            with garde_plans:
                plans.pop(empreinte, None)
            invalider_tout(request)
            quoi = {"creer": "créé %s", "modifier": "sources de %s modifiées",
                    "supprimer": "supprimé %s"}[res["geste"]] % res["nom"]
            if res.get("relu"):
                quoi += " : %s" % res["relu"]
            await run_in_threadpool(journaliser, moi, "profil", quoi)
            res["redemarrage"], res["relancer"] = (bool(res["redemarrage"] and cap["recharge"]),
                                                   bool(res["redemarrage"]
                                                        and not cap["recharge"]))
            return {"resultat": res}
        finally:
            verrou.release()

    @app.put("/api/profils/{nom}/libelle")
    async def _libelle_profil(nom: str, request: Request):
        """`{"label"}` → `{"profil": {"nom", "label"}, "a_reporter",
        "redemarrage", "relancer"}` : le LIBELLÉ seul — la clé est
        référencée par les comptes, les KPI en SQL et les jetons du MCP. Pas
        d'administration SQL, mais le poste : c'est `.doctrine.json` qui
        change."""
        moi, r = superadmin()
        if r:
            return r
        cap = capacites(request)
        r = await garder_le_geste(moi, request, cap, "libellé")
        if r:
            return r
        body, r = await lire_corps(request, _CORPS_PUBLIC_MAX)
        if r:
            return r
        if "label" not in body:
            return refus(400, "profils : rien à changer — à faire : un libellé (label)")
        r = trop_vite(moi, "libelle")
        if r:
            return r
        if not verrou.acquire(blocking=False):
            return refus(409, "profils : un autre changement est en cours — à faire : attendre "
                              "qu'il finisse, puis recharger la page")
        try:
            try:
                res = await run_in_threadpool(pc.renommer, root, nom, body.get("label"))
            except pc.Refus as e:
                return refus(e.statut, e.message)
            except Exception as e:  # noqa: BLE001 — `.doctrine.json` ne s'écrit pas
                journal("profils : libellé de %s — %s: %s" % (nom[:40], type(e).__name__, e))
                await run_in_threadpool(journaliser, moi, "refus", "profil libellé %s : %s" % (
                    nom[:40], type(e).__name__))
                return refus(500, "profils : le libellé n'a pas pu être enregistré (%s) — à "
                                  "faire : recharger la page, puis le signaler à votre IA"
                                  % type(e).__name__)
            if not res["change"]:
                return {"profil": {"nom": res["nom"], "label": res["label"]}, "a_reporter": [],
                        "redemarrage": False, "relancer": False}
            invalider_tout(request)
            await run_in_threadpool(journaliser, moi, "profil", "libellé de %s changé" % res["nom"])
            return {"profil": {"nom": res["nom"], "label": res["label"]},
                    "a_reporter": res["a_reporter"], "redemarrage": cap["recharge"],
                    "relancer": not cap["recharge"]}
        finally:
            verrou.release()


def _compte_presente(conn_factory, compte, kw, root, journal):
    """Le compte connecté tel que le cockpit le présente — `GET
    /api/session` et `/api/meta` (`compte`) : `comptes_core.presente`, son
    identité (prénom, nom) lue À PART, jamais dans `resoudre()` qui tourne à
    chaque requête, et le libellé de son profil. L'identité est un confort :
    une lecture qui échoue laisse le compte sans nom (le menu le nomme par
    son email), jamais sans compte ; le détail va au journal du serveur.
    None sans compte."""
    if not compte:
        return None
    try:
        ident = comptes_core.identite(conn_factory, compte["id"], **kw)
    except Exception as e:  # noqa: BLE001 — un confort : le compte reste, sans nom
        journal("comptes : identité de #%s illisible (%s: %s)" % (compte.get("id"),
                                                                  type(e).__name__, e))
        ident = None
    return comptes_core.presente(compte, ident, root=root)


def horloge_serveur():
    """L'heure que ce serveur ÉCRIT : `datetime.now()`, son heure murale,
    sans fuseau — les jetons (`cree_le`, `dernier_usage`, `expire_le`), le
    journal des accès (`ts`), les comptes (`cree_le`, `dernier_acces`, les
    liens), le MCP. Dans le conteneur de la plateforme, c'est UTC ; sur le
    poste, l'heure du navigateur. → `{"decalage": n}` : son écart à UTC en
    minutes (à l'est), quand il est FIXE — un fuseau sans heure d'été (UTC)
    : le front dit alors ces heures à l'heure du lecteur, exactement ;
    `{"decalage": None}` : il change avec la date (heure d'été) et un écart
    d'aujourd'hui fausserait une heure de l'autre saison — le front les
    montre telles quelles (le poste : celle du navigateur)."""
    if time.daylight:
        return {"decalage": None}
    return {"decalage": -int(time.timezone) // 60}


def _monter_comptes(app, cfg, conn_factory, meta_db, dialecte, journal, root):
    """Les comptes deviennent la porte du socle : le middleware, les routes
    de session, de jetons, d'activation et d'administration. Rend `kw()`
    (base méta, dialecte) pour que le reste du socle journalise."""
    from fastapi import Request
    from fastapi.responses import JSONResponse
    from starlette.concurrency import run_in_threadpool

    cc = comptes_core
    if conn_factory is None:
        raise ValueError("monter_socle : les comptes sont la porte du cockpit, ils vivent dans "
                         "la base méta de l'instance — « conn_factory » est exigée (la fabrique "
                         "de bi/cache.py)")
    schema = {"ok": False}
    verrou = threading.Lock()

    def kw():
        return {"meta_db": meta_db, "dialect": dialecte()}

    def assurer():
        """Les tables, au montage — et à chaque requête tant que la base n'a
        pas répondu : une panne au démarrage n'est pas une boucle de crash,
        c'est un 503 qui dit pourquoi, jusqu'à ce que ça réponde."""
        if not schema["ok"]:
            with verrou:
                if not schema["ok"]:
                    cc.ensure_schema(conn_factory, **kw())
                    reprendre()
                    schema["ok"] = True

    def reprendre():
        """Les propositions d'avant la 0.65.0 deviennent des demandes, une fois
        (`demandes_core.reprendre`). Un échec se dit au journal, et n'arrête
        pas le cockpit : le démarrage suivant réessaie."""
        try:
            n = demandes_core.reprendre(conn_factory, **kw())
        except Exception as e:  # noqa: BLE001
            journal("demandes : les anciennes propositions n'ont pas été reprises (%s: %s) — le "
                    "prochain démarrage réessaie" % (type(e).__name__, e))
            return
        if n:
            journal("demandes : %d ancienne%s proposition%s reprise%s dans « Demandes »"
                    % ((n,) + ("s" if n > 1 else "",) * 3))

    try:
        assurer()
    except Exception as e:  # noqa: BLE001
        journal("comptes : la base du cockpit ne répond pas au démarrage (%s: %s) — toute requête "
                "recevra 503 jusqu'à ce qu'elle réponde" % (type(e).__name__, e))

    def resoudre(clair, natures):
        assurer()
        return cc.resoudre(conn_factory, clair, natures=natures, **kw())

    publics = [str(p) for p in (cfg.get("public") or ()) if str(p).strip()]
    app.add_middleware(_Porte, resoudre=resoudre,
                       publics_prefixes=[p for p in publics if p.endswith("/")],
                       publics_exacts=[p for p in publics if not p.endswith("/")],
                       journal=journal)

    def securise(request):
        return (request.url.scheme == "https"
                or request.headers.get("x-forwarded-proto", "").lower() == "https")

    def client(request):
        return (request.headers.get("user-agent") or "")[:120] or None

    async def corps(request, limite=_CORPS_COMPTE_MAX):
        """Le corps JSON — du type exact et du même site seulement
        (`_refus_du_corps`) : c'est ce qui ferme le login CSRF et la
        création d'un compte depuis la session d'un superadmin. Refusé, le
        corps vaut `{}`, et n'est pas lu : la route répond comme à un champ
        manquant. Lu, il l'est BORNÉ (`_lire_borne`) : `limite` octets —
        `_CORPS_PUBLIC_MAX` (8 Kio) sur les chemins publics (`/api/session`,
        `/api/activation`, `/api/activation/etat`, `/api/premier-compte`,
        `/api/premier-compte/ouverture`),
        `PUT /api/session/identite`, `PUT /api/mcp/reglages` et `POST
        /api/licence` ; `_CORPS_COMPTE_MAX` (1 Mio) ailleurs. Au-delà :
        `RefusSocle(413, "corps trop long — …")`,
        rendu `{"error"}` par le gestionnaire du socle."""
        if _refus_du_corps(request) is not None:
            return {}
        brut = await _lire_borne(request, limite)
        if brut is None:
            raise RefusSocle(413, _trop_long(limite))
        try:
            body = json.loads(brut)
        except Exception:  # noqa: BLE001 — pas de JSON, ou pas un objet
            return {}
        return body if isinstance(body, dict) else {}

    def refus_admin():
        c = cc.courant()
        if not c or not c.get("superadmin"):
            return JSONResponse({"error": "réservé aux superadmins"}, status_code=403)
        return None

    def connexion_requise():
        """Le 401 de la porte (`_Porte`), rendu par une route qui exige un
        compte et n'en trouve pas : elle ne suppose jamais que la porte l'a
        déjà exigé — sans compte, elle refuse elle-même, au lieu de tomber
        sur le compte absent (une TypeError, que `indisponible` dirait « base
        méta injoignable »)."""
        return JSONResponse({"error": "connexion requise"}, status_code=401)

    def indisponible(e, invite=False):
        """503, la base méta muette ; l'erreur va au journal du serveur.
        `invite` : une page que lit quelqu'un qui n'est pas encore entré (la
        connexion, l'activation, le premier compte) — deux phrases, au
        vouvoiement. `TropDeConnexions` n'est pas une panne : sa phrase, et
        `Retry-After`."""
        if isinstance(e, cc.TropDeConnexions):
            return JSONResponse({"error": str(e)}, status_code=503,
                                headers={"Retry-After": str(cc.REESSAI_S)})
        journal("comptes : %s: %s" % (type(e).__name__, e))
        if invite:
            return JSONResponse({"error": "La base du cockpit ne répond pas. Réessayez dans "
                                          "quelques minutes."}, status_code=503)
        return JSONResponse({"error": BASE_MUETTE}, status_code=503)

    def session_ouverte(compte, ua, https, reponse=None):
        """Une session neuve pour ce compte : le jeton en base, le cookie
        dans la réponse — le même geste pour la connexion, l'activation et
        le premier compte. `reponse` : le corps, s'il dit plus que le
        compte. Le compte est ENTRÉ : son dernier accès se note ici, pour
        les trois voies."""
        clair, _ = cc.emettre_jeton(conn_factory, compte["id"], "session", client=ua, **kw())
        cc.noter_acces(conn_factory, compte["id"], **kw())
        cc.journaliser(conn_factory, compte, "connexion", ua, **kw())
        r = JSONResponse(reponse if reponse is not None else {"compte": cc.public(compte)})
        r.set_cookie(cc.COOKIE, clair, max_age=cc.SESSION_JOURS * 86400, httponly=True,
                     samesite="lax", secure=https, path="/")
        return r

    # ── la session : ouvrir, lire, fermer ───────────────────────────────
    @app.post("/api/session")
    async def _ouvrir(request: Request):
        body = await corps(request, _CORPS_PUBLIC_MAX)
        email = str(body.get("email") or "").strip().lower()
        mdp = str(body.get("mot_de_passe") or "")
        ua = client(request)
        https = securise(request)

        def ouvrir():
            if cc.trop_d_essais(email):
                return JSONResponse({"error": "Trop d'essais. Réessayez dans quelques minutes."},
                                    status_code=429)
            assurer()
            compte = cc.authentifier(conn_factory, email, mdp, **kw())
            if not compte:
                cc.journaliser(conn_factory, {"email": email[:190] or None}, "refus",
                               "connexion", **kw())
                return JSONResponse({"error": "Email ou mot de passe refusé. Si vous avez oublié "
                                              "votre mot de passe, demandez un nouveau lien à la "
                                              "personne qui administre les comptes."},
                                    status_code=401)
            return session_ouverte(compte, ua, https)

        try:
            return await run_in_threadpool(ouvrir)
        except Exception as e:  # noqa: BLE001
            return indisponible(e, invite=True)

    @app.get("/api/session")
    def _session():
        """Le compte connecté (None sans compte), tel que le cockpit le
        présente : `public()`, plus `prenom`, `nom`, `nom_affiche` et
        `profil_label` (`_compte_presente`)."""
        return {"compte": _compte_presente(conn_factory, cc.courant(), kw(), root, journal)}

    @app.put("/api/session")
    async def _mon_mot_de_passe(request: Request):
        """Changer SON mot de passe : l'actuel prouve la personne, le nouveau
        ferme ses autres sessions — pas celle-ci. C'est le seul endroit du
        socle où un mot de passe se change (« Mon compte » dans le
        cockpit) : l'administration ne le pose jamais. Sans compte : 401,
        avant de lire le corps ; un compte fermé pendant la requête ne
        reçoit rien (400, `comptes_core._poser_mdp`). Le chemin est public
        pour la connexion : son corps se borne comme elle."""
        compte = cc.courant()
        if not compte:
            return connexion_requise()
        body = await corps(request, _CORPS_PUBLIC_MAX)
        jeton = getattr(request.state, "jeton", None)
        actuel = str(body.get("mot_de_passe_actuel") or "")
        nouveau = str(body.get("mot_de_passe") or "")

        def changer():
            ok = cc.confirmer_mdp(conn_factory, compte["id"], actuel, **kw())
            if ok is None:
                return JSONResponse({"error": "Trop d'essais. Réessayez dans quelques minutes."},
                                    status_code=429)
            if not ok:
                cc.journaliser(conn_factory, compte, "refus", "mot de passe actuel", **kw())
                return JSONResponse({"error": "mot de passe actuel refusé"}, status_code=401)
            try:
                cc.changer_mdp(conn_factory, compte["id"], nouveau,
                               sauf=jeton["id"] if jeton else None, **kw())
            except ValueError as e:
                return JSONResponse({"error": str(e)}, status_code=400)
            # Ses connexions Claude viennent d'être révoquées : le moteur MCP
            # monté ici le sait tout de suite (le pont).
            oublier_connexions_mcp(app, journal)
            cc.journaliser(conn_factory, compte, "compte", "mot de passe changé", **kw())
            return {"ok": True}

        try:
            return await run_in_threadpool(changer)
        except cc.TropDeConnexions as e:          # avant toute écriture
            return indisponible(e)
        except Exception as e:  # noqa: BLE001
            # Le mot de passe s'écrit avant la fermeture des autres sessions :
            # la base a pu se taire entre les deux.
            journal("comptes : mot de passe — %s: %s" % (type(e).__name__, e))
            return JSONResponse({"error": "La base du cockpit ne répond pas. Votre mot de passe a "
                                          "peut-être changé : si l'ancien est refusé, utilisez le "
                                          "nouveau."}, status_code=503)

    @app.put("/api/session/identite")
    async def _mon_identite(request: Request):
        """`{"prenom"?, "nom"?}` → `{"compte"}` (présenté : `nom_affiche`
        compris). Chacun pose SON prénom et SON nom (« Mon compte ») ; un
        superadmin pose ceux d'un autre par `PUT /api/comptes/{id}`. Une clé
        absente — ou `null` — ne change rien ; une chaîne vide efface. Rien à
        changer : 400. Un corps qui n'est pas du JSON exact ou qui vient d'un
        autre site : 403, DIT — jamais le `{}` silencieux de `corps()`, qui se
        lirait « rien à changer ». Le journal dit « identité changée », sans
        les valeurs : elles sont nominatives. Sans compte : 401, avant de
        lire le corps."""
        compte = cc.courant()
        if not compte:
            return connexion_requise()
        if _refus_du_corps(request) is not None:
            return JSONResponse({"error": "requête refusée : l'identité se change depuis le "
                                          "cockpit (JSON, même site) — à faire : passer par "
                                          "« Mon compte »"}, status_code=403)
        body = await corps(request, _CORPS_PUBLIC_MAX)
        champs = {k: body[k] for k in ("prenom", "nom") if body.get(k) is not None}
        if not champs:
            return JSONResponse({"error": "identité : rien à changer — à faire : envoyer "
                                          "« prenom » et/ou « nom » (du texte ; vide, il "
                                          "s'efface)"}, status_code=400)

        def poser():
            try:
                ident = cc.poser_identite(conn_factory, compte["id"], **champs, **kw())
            except ValueError as e:
                return JSONResponse({"error": str(e)}, status_code=400)
            cc.journaliser(conn_factory, compte, "compte", "identité changée", **kw())
            return {"compte": cc.presente(compte, ident, root=root)}

        try:
            return await run_in_threadpool(poser)
        except Exception as e:  # noqa: BLE001
            return indisponible(e)

    @app.delete("/api/session")
    def _fermer(request: Request):
        compte = cc.courant()
        jeton = getattr(request.state, "jeton", None)
        if compte and jeton:
            try:
                cc.revoquer(conn_factory, jeton["id"], compte_id=compte["id"], **kw())
                cc.journaliser(conn_factory, compte, "deconnexion", None, **kw())
            except Exception as e:  # noqa: BLE001
                return indisponible(e)
        r = JSONResponse({"ok": True})
        r.delete_cookie(cc.COOKIE, path="/")
        return r

    # ── l'activation : choisir son mot de passe par son lien ────────────
    # Deux routes PUBLIQUES (`_PUBLICS_EXACTS`) : c'est le CODE qui est la
    # capacité — 192 bits tirés au hasard, sept jours (un jour pour un
    # compte qui a déjà un mot de passe), un seul usage — et rien d'autre ne
    # s'y expose que l'email du compte qu'un code VIVANT ouvre. Le code
    # voyage dans le corps d'un POST (`corps()` : JSON exact, même site — un
    # autre site n'ouvre pas SA session dans ce navigateur —, 8 Kio au
    # plus), jamais dans une URL que journalisent serveurs et proxys ; le
    # lien le porte dans son fragment (`/#activer=…`), que le navigateur
    # n'envoie pas. Aucun code ne va à un journal. Et jamais `courant()` :
    # le navigateur qui ouvre le lien peut porter la session d'un autre (le
    # superadmin qui l'essaie) — l'activation ouvre celle du compte du LIEN,
    # dont le cookie remplace l'autre. Tout ce que ces deux routes disent,
    # la personne invitée le lit : au vouvoiement, avec son « à faire ».
    @app.post("/api/activation/etat")
    async def _etat_activation(request: Request):
        """`{"code"}` → 200 `{"email", "expire_le"}` | 404 | 410 | 413 |
        503. Ne consomme rien : la page le lit avant de montrer le
        formulaire."""
        code = str((await corps(request, _CORPS_PUBLIC_MAX)).get("code") or "")

        def lire():
            assurer()
            try:
                return cc.etat_lien(conn_factory, code, **kw())
            except cc.LienInvalide as e:
                return JSONResponse({"error": e.message}, status_code=e.statut)

        try:
            return await run_in_threadpool(lire)
        except Exception as e:  # noqa: BLE001
            return indisponible(e, invite=True)

    @app.post("/api/activation")
    async def _activer(request: Request):
        """`{"code", "mot_de_passe"}` → 200 `{"compte"}` et le cookie de
        session, posé comme à la connexion | 400 mot de passe court (le lien
        reste valable) | 404 | 410 | 413 | 503 (une panne après que le lien
        a été consommé le rend : `activer_par_lien`). Suivre le lien révoque
        TOUS les jetons du compte, clés d'API comprises."""
        body = await corps(request, _CORPS_PUBLIC_MAX)
        code = str(body.get("code") or "")
        mdp = str(body.get("mot_de_passe") or "")
        ua = client(request)
        https = securise(request)

        def activer():
            assurer()
            try:
                compte = cc.activer_par_lien(conn_factory, code, mdp, **kw())
            except cc.LienInvalide as e:
                return JSONResponse({"error": e.message}, status_code=e.statut)
            except ValueError as e:
                return JSONResponse({"error": str(e)}, status_code=400)
            # Le lien suivi a révoqué TOUS les jetons du compte, ses connexions
            # Claude comprises : le moteur MCP monté ici le sait tout de suite.
            oublier_connexions_mcp(app, journal)
            cc.journaliser(conn_factory, compte, "compte", "mot de passe choisi par lien", **kw())
            return session_ouverte(compte, ua, https)

        try:
            return await run_in_threadpool(activer)
        except Exception as e:  # noqa: BLE001
            return indisponible(e, invite=True)

    # ── le premier compte : tant qu'aucun compte n'existe ───────────────
    # Trois routes PUBLIQUES (`_PUBLICS_EXACTS`) : sans elles, une instance
    # neuve n'aurait aucune porte par où entrer — sinon la console. Deux
    # choses y font foi, jamais l'une sans rien : un CODE — le lien
    # d'ouverture, émis depuis le poste de l'installation par qui tient la
    # base (`comptes_core.emettre_ouverture` : 192 bits, une heure, un seul
    # usage), qui crée le premier compte sur le cockpit EN LIGNE — ; ou,
    # sans code, le LIEU : le poste de l'installation (`_requete_du_poste`),
    # pour un cockpit lancé sur le poste. Et toujours une base qui n'a aucun
    # compte. Le code voyage dans le corps d'un POST, jamais dans une URL ;
    # le lien le porte dans son fragment (`/#ouverture=…`). Tout ce que ces
    # routes disent, la personne qui installe le lit : au vouvoiement, avec
    # son « à faire ». La lecture de l'état se garde une minute
    # (`premier_lu`) : la route est publique, chaque appel ne coûte pas un
    # COUNT à la base — et une base reconstruite (la démonstration) se relit.
    premier_lu = {"t": 0.0, "aucun": None}
    _PREMIER_MEMO_S = 60
    # Les messages nomment le port RÉEL du poste (`_adresse_poste`) : un
    # cockpit lancé sur `BI_PORT_POSTE=8001` ne renvoie pas vers le 8000.
    def _premier_distant(request):
        return ("le premier compte se crée avec le lien d'ouverture, que la personne qui installe "
                "obtient sur son ordinateur — à faire : demandez-lui ce lien ; il ouvre cette page "
                "avec son code")

    def _premier_type(request):
        return ("requête refusée : le premier compte se crée depuis le formulaire du cockpit "
                "(JSON) — à faire : ouvrez %s sur cet ordinateur" % _adresse_poste(request))

    def _premier_origine(request):
        return ("requête refusée : elle vient d'une autre page que le cockpit — à faire : ouvrez "
                "%s sur cet ordinateur et créez le compte depuis son formulaire"
                % _adresse_poste(request))

    def aucun_compte():
        """Vrai si la base méta n'a aucun compte (tous états confondus) —
        relu au plus une fois par minute ; un compte né ici se retient aussitôt
        (`premier_lu`)."""
        maintenant = time.monotonic()
        if premier_lu["aucun"] is None or maintenant - premier_lu["t"] >= _PREMIER_MEMO_S:
            assurer()
            premier_lu["aucun"] = cc.nombre(conn_factory, **kw()) == 0
            premier_lu["t"] = maintenant
        return premier_lu["aucun"]

    premier_dit = {"t": None}
    premier_ecrit = {"t": 0.0, "n": 0}
    verrou_premier = threading.Lock()
    _PREMIER_LIGNES_MINUTE = 5

    def refus_premier(request, statut, message, pourquoi, email=None, en_base=False):
        """Un refus du premier compte — jamais le mot de passe.

        Il n'entre au journal des accès (`refus`, « premier compte : … ») que
        pour une requête du POSTE, du même site, en JSON (`en_base` : un champ
        refusé, un compte qui existe déjà) — au plus cinq lignes par minute.
        Tout autre refus — hors du poste, une autre origine, un autre site, un
        mauvais type, un lien d'ouverture qui ne vaut pas —, n'importe qui
        peut le déclencher en boucle : la route est publique, et n'importe
        quelle page ouverte dans le navigateur du poste aussi (un POST
        « simple », sans préambule CORS, vers 127.0.0.1). Il ne se dit qu'au
        journal du serveur, une fois par minute, et n'écrit RIEN en base — la
        base méta du poste est celle du déploiement, et une boucle de POST
        la remplirait et noierait les vraies lignes du journal des accès.
        Sur la plateforme (`PORT` posé), aucun refus n'écrit en base : seule
        la création réussie, par le lien d'ouverture, y entre."""
        maintenant = time.monotonic()
        if en_base and not os.environ.get("PORT"):
            with verrou_premier:
                if maintenant - premier_ecrit["t"] >= _PREMIER_MEMO_S:
                    premier_ecrit.update(t=maintenant, n=0)
                ecrire = premier_ecrit["n"] < _PREMIER_LIGNES_MINUTE
                if ecrire:
                    premier_ecrit["n"] += 1
            if ecrire:
                journal("comptes : premier compte refusé (%s) — %s" % (pourquoi, client(request) or "?"))
                try:
                    assurer()
                    cc.journaliser(conn_factory, {"email": (email or "")[:190] or None}, "refus",
                                   "premier compte : %s" % pourquoi, **kw())
                except Exception:  # noqa: BLE001 — le journal ne casse pas le refus
                    pass
                return JSONResponse({"error": message}, status_code=statut)
        with verrou_premier:
            dire = premier_dit["t"] is None or maintenant - premier_dit["t"] >= _PREMIER_MEMO_S
            if dire:
                premier_dit["t"] = maintenant
        if dire:
            journal("comptes : premier compte refusé (%s) — les suivants se taisent une "
                    "minute" % pourquoi)
        return JSONResponse({"error": message}, status_code=statut)

    @app.get("/api/premier-compte")
    def _etat_premier_compte(request: Request):
        """→ `{"possible", "raison", "profils", "libelles", "poste",
        "aucun_compte"}` — l'état SANS code. `possible` : la requête vient du
        poste ET la base n'a aucun compte — le formulaire « Créer le premier
        compte » ; les profils déclarés (`profils`, leurs libellés dans
        `libelles`) ne se disent qu'alors. `aucun_compte` vrai et `possible`
        faux : la page est ouverte ailleurs que sur le poste — le cockpit en
        ligne : `raison` dit que le lien d'ouverture y mène (la page qui en
        porte le code lit `POST /api/premier-compte/ouverture`) —, ou
        `.doctrine.json` ne déclare aucun profil — `raison` dit d'en déclarer
        un (le POST refuserait). Base méta muette : `aucun_compte` None,
        `raison` le dit. `aucun_compte` est ce que lisent, sans compte ni
        clé, `verifier` (`en_ligne`) et `comptes_core ouverture`."""
        poste = _requete_du_poste(request) is None
        try:
            aucun = aucun_compte()
        except Exception as e:  # noqa: BLE001
            journal("comptes : %s: %s" % (type(e).__name__, e))
            return {"possible": False, "poste": poste, "aucun_compte": None, "profils": [],
                    "libelles": {}, "raison": "La base du cockpit ne répond pas. Réessayez dans "
                                              "quelques minutes."}
        if not aucun:
            return {"possible": False, "poste": poste, "aucun_compte": False, "profils": [],
                    "libelles": {}, "raison": cc._PREMIER_DEJA}
        if not poste:
            return {"possible": False, "poste": False, "aucun_compte": True, "profils": [],
                    "libelles": {}, "raison": _premier_distant(request)}
        profils = profils_du_formulaire()
        if profils == {}:
            # Aucun profil déclaré : le POST refuserait toujours (un compte se
            # rattache à un profil). Le formulaire ne s'offre pas ; la raison
            # dit ce qui manque.
            return {"possible": False, "poste": True, "aucun_compte": True, "profils": [],
                    "libelles": {}, "raison": cc._PREMIER_SANS_PROFIL}
        profils = profils or {}
        return {"possible": True, "poste": True, "aucun_compte": True, "raison": "",
                "profils": list(profils), "libelles": libelles_de(profils)}

    def profils_du_formulaire():
        """Les profils déclarés, `{}` s'il n'y en a aucun, None quand
        `.doctrine.json` ne se lit pas (le POST le dira)."""
        try:
            return db_core.profils(root) or {}
        except Exception:  # noqa: BLE001
            return None

    def libelles_de(profils):
        return {n: str((p or {}).get("label") or n) for n, p in profils.items()}

    @app.post("/api/premier-compte/ouverture")
    async def _etat_ouverture(request: Request):
        """`{"code"}` → 200 `{"possible": true, "profils", "libelles",
        "expire_le"}` : le lien d'ouverture vaut, sur une base sans aucun
        compte — la page montre le formulaire « Créer le premier compte » |
        404 (inconnu) | 410 (utilisé, remplacé, échu, ou un compte existe
        déjà) | 409 aucun profil déclaré | 413 | 503. Ne consomme rien."""
        code = str((await corps(request, _CORPS_PUBLIC_MAX)).get("code") or "")

        def lire():
            # Un compte existe (lu au plus une fois par minute) : aucun lien
            # d'ouverture ne vaut plus, et la route, publique, ne coûte pas
            # une lecture de la table des liens à chaque code qu'on lui jette.
            if not aucun_compte():
                return JSONResponse({"error": cc._PREMIER_DEJA}, status_code=410)
            try:
                etat = cc.etat_ouverture(conn_factory, code, **kw())
            except cc.LienInvalide as e:
                return JSONResponse({"error": e.message}, status_code=e.statut)
            profils = profils_du_formulaire()
            if profils == {}:
                return JSONResponse({"error": cc._PREMIER_SANS_PROFIL}, status_code=409)
            profils = profils or {}
            return {"possible": True, "expire_le": etat["expire_le"], "profils": list(profils),
                    "libelles": libelles_de(profils)}

        try:
            return await run_in_threadpool(lire)
        except Exception as e:  # noqa: BLE001
            return indisponible(e, invite=True)

    @app.post("/api/premier-compte")
    async def _premier_compte(request: Request):
        """`{"email", "mot_de_passe", "profil"?, "code"?}` → 200 `{"ok": true,
        "compte"}` et le cookie de session : le premier compte de l'instance,
        superadmin, avec le mot de passe que la personne choisit elle-même.

        Avec un `code` — le lien d'ouverture —, où que tourne le serveur
        (`comptes_core.creer_premier_par_ouverture`) : 404 code inconnu, 410
        lien utilisé, remplacé ou échu. Sans code, du poste seulement
        (`comptes_core.creer_premier`) : 403 hors du poste.

        Refusé aussi d'une autre origine ou d'un autre site (403), sans
        `Content-Type: application/json` (415), au-delà de 8 Kio (413),
        quand un compte existe déjà (409), pour un champ invalide (400 :
        email, mot de passe de moins de 12 caractères, profil inconnu — le
        lien reste valable) ; 503 base muette. Du poste, l'origine se juge
        AVANT le type : une page d'un autre site est refusée pour ce
        qu'elle est, quel que soit le type qu'elle envoie. Seuls les refus
        d'une requête du poste, du même site, en JSON entrent au journal
        des accès (`refus_premier`)."""
        hors_poste = _requete_du_poste(request)
        if _origine_etrangere(request) or _d_un_autre_site(request):
            # Hors du poste comme dessus : une autre page que le cockpit ne
            # crée rien, code ou non. Hors du poste, le refus reste celui du
            # lieu quand la requête n'a pas la forme du formulaire.
            if hors_poste is not None:
                return refus_premier(request, 403, _premier_distant(request), hors_poste)
            return refus_premier(request, 403, _premier_origine(request), "autre origine")
        ct = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
        if ct != "application/json":
            if hors_poste is not None:
                return refus_premier(request, 403, _premier_distant(request), hors_poste)
            return refus_premier(request, 415, _premier_type(request), "type %s" % (ct or "absent")[:40])
        body = await corps(request, _CORPS_PUBLIC_MAX)
        code = body.get("code")
        code = code.strip() if isinstance(code, str) else ""
        if not code and hors_poste is not None:
            return refus_premier(request, 403, _premier_distant(request), hors_poste)
        email = str(body.get("email") or "").strip().lower()
        mdp = body.get("mot_de_passe")
        mdp = mdp if isinstance(mdp, str) else ""
        profil = body.get("profil")
        profil = profil if isinstance(profil, str) else None
        ua = client(request)
        https = securise(request)

        def creer():
            assurer()
            if code and not aucun_compte():
                # Même court-circuit que l'état du lien : un compte existe.
                return refus_premier(request, 409, cc._PREMIER_DEJA, "un compte existe déjà")
            try:
                if code:
                    compte = cc.creer_premier_par_ouverture(conn_factory, code, email, mdp, profil,
                                                            root=root, **kw())
                else:
                    compte = cc.creer_premier(conn_factory, email, mdp, profil, root=root, **kw())
            except cc.LienInvalide as e:
                # Un lien qui ne vaut pas : jamais en base — la route est
                # publique, n'importe qui peut envoyer des codes.
                return refus_premier(request, e.statut, e.message, "lien d'ouverture refusé")
            except cc.PremierCompteRefuse as e:
                premier_lu.update(aucun=False, t=time.monotonic())
                return refus_premier(request, 409, e.message, "un compte existe déjà", email,
                                     en_base=True)
            except ValueError as e:
                return refus_premier(request, 400, str(e), "champ refusé", email, en_base=True)
            premier_lu.update(aucun=False, t=time.monotonic())
            cc.journaliser(conn_factory, compte, "compte",
                           "premier superadmin créé par le lien d'ouverture" if code
                           else "premier superadmin créé sur l'ordinateur de "
                                "l'installation", **kw())
            return session_ouverte(compte, ua, https, {"ok": True, "compte": compte})

        try:
            return await run_in_threadpool(creer)
        except Exception as e:  # noqa: BLE001
            return indisponible(e, invite=True)

    # ── mes jetons : les clés d'API d'un compte ─────────────────────────
    # Sans compte, chacune refuse elle-même (401 : `connexion_requise`).
    @app.get("/api/session/jetons")
    def _mes_jetons(request: Request, tous: bool = False):
        """Mes jetons — sessions, clés d'API, connexions Claude —, du plus
        récent au plus ancien. Par défaut, les VIVANTS seulement (ni
        révoqués ni échus : chaque connexion crée une session, la liste
        s'allongerait de toutes celles d'avant) ; `?tous=1` rend aussi les
        autres. Chacun porte `courant` : vrai pour le jeton de CETTE requête
        — « Cette session » dans « Mon compte », la révoquer déconnecte —,
        et `vivant`, jugé à l'heure du serveur (`comptes_core.jetons_de`)."""
        compte = cc.courant()
        if not compte:
            return connexion_requise()
        jeton = getattr(request.state, "jeton", None) or {}
        try:
            jetons = cc.jetons_de(conn_factory, compte["id"], vivants=not tous,
                                  courant=jeton.get("id"), **kw())
        except Exception as e:  # noqa: BLE001
            return indisponible(e)
        for j in jetons:            # une requête sans jeton (aucune ici) : aucun n'est le sien
            j.setdefault("courant", False)
        return {"jetons": jetons}

    @app.post("/api/session/jetons")
    async def _nouveau_jeton(request: Request):
        compte = cc.courant()
        if not compte:
            return connexion_requise()
        body = await corps(request)
        nom = str(body.get("client") or "").strip()[:120] or None

        def emettre():
            clair, ligne = cc.emettre_jeton(conn_factory, compte["id"], "cle", client=nom, **kw())
            cc.journaliser(conn_factory, compte, "jeton", "clé #%s créée" % ligne["id"], **kw())
            # Le clair ne se rend qu'ici, une fois : la base ne garde que l'empreinte.
            return JSONResponse({"jeton": clair, **ligne}, status_code=201)

        try:
            return await run_in_threadpool(emettre)
        except Exception as e:  # noqa: BLE001
            return indisponible(e)

    @app.delete("/api/session/jetons/{jid}")
    def _revoquer_mien(jid: int):
        compte = cc.courant()
        if not compte:
            return connexion_requise()
        try:
            ok = cc.revoquer(conn_factory, jid, compte_id=compte["id"], **kw())
            if ok:
                # Une connexion Claude, peut-être : coupée tout de suite (le pont).
                oublier_connexions_mcp(app, journal)
                cc.journaliser(conn_factory, compte, "jeton", "#%d révoqué" % jid, **kw())
        except Exception as e:  # noqa: BLE001
            return indisponible(e)
        if not ok:
            return JSONResponse({"error": "accès inconnu, ou déjà révoqué"}, status_code=404)
        return {"ok": True}

    # ── l'administration : les superadmins, et eux seuls ────────────────
    @app.get("/api/comptes")
    def _comptes():
        refus = refus_admin()
        if refus:
            return refus
        try:
            return {"comptes": cc.lister(conn_factory, **kw()),
                    "profils": {n: p["label"] for n, p in db_core.profils(root).items()},
                    # Ce que l'abonnement compte : deux entiers, ceux qui montent au control plane.
                    "decompte": cc.decompte(conn_factory, **kw())}
        except Exception as e:  # noqa: BLE001
            return indisponible(e)

    def lien_emis(moi, cible):
        """Un lien d'activation neuf pour `cible` → `{"code", "expire_le"}`,
        rendu ICI et une fois (la base n'en garde que l'empreinte). Le
        journal nomme le compte, jamais le code."""
        code, lien = cc.emettre_lien(conn_factory, cible["id"], cree_par=moi["id"], **kw())
        cc.journaliser(conn_factory, moi, "compte", "lien créé pour %s" % cible["email"], **kw())
        return {"code": code, "expire_le": lien["expire_le"]}

    # Un superadmin ne connaît jamais le mot de passe d'un autre : le
    # connaître, ce serait pouvoir signer à sa place. Ni la création ni la
    # modification d'un compte n'en posent un — le champ est REFUSÉ (400),
    # même vide, pour qu'un script qui croyait le poser l'apprenne. La
    # personne choisit le sien par son lien ; chacun change le sien
    # lui-même (`PUT /api/session`, « Mon compte » dans le cockpit). La
    # CLI (`creer`, `mdp` : saisie masquée), jouée sous le badge par qui
    # administre le serveur, reste pour le premier superadmin.
    _MDP_A_LA_CREATION = ("chacun choisit son mot de passe — à faire : créer le compte sans mot de "
                          "passe, puis donner à la personne son lien d'activation")
    _MDP_A_LA_MODIFICATION = ("le mot de passe d'un autre ne se choisit pas ici — à faire : "
                              "« Nouveau lien » pour la personne ; chacun change le sien dans "
                              "« Mon compte » (PUT /api/session)")
    # Un compte fermé a perdu son mot de passe : rouvert, il attend son lien.
    _A_FAIRE_ROUVERT = "« Nouveau lien » pour la personne, qui y choisira son mot de passe"

    # Le prénom et le nom posés à la création n'ont pas pu s'écrire : le
    # compte et son lien sont faits — ils ne se perdent pas pour un nom.
    _IDENTITE_NON_POSEE = ("le compte et son lien sont créés, mais le prénom et le nom n'ont pas "
                           "été enregistrés — à faire : les ajouter avec « Renommer », sur la "
                           "ligne du compte")
    # Un compte technique n'est celui de personne : le compte d'essai d'un
    # profil, un compte de service. Il sort du décompte des personnes
    # (`comptes_core.decompte`) — un booléen, et rien d'autre.
    _TECHNIQUE_MAL_DIT = ("« technique » : vrai ou faux est attendu — à faire : cocher ou décocher "
                          "la case « Technique » du compte")
    _TECHNIQUE_NON_POSEE = ("le compte et son lien sont créés, mais il n'a pas été marqué "
                            "technique — à faire : cocher « Technique », sur la ligne du compte")
    # Faire évoluer la BI (`comptes_core.tient_la_bi`) : le même booléen.
    _RESPONSABLE_MAL_DIT = ("« responsable_bi » : vrai ou faux est attendu — à faire : cocher ou "
                            "décocher la case « BI » du compte")

    def demande(body, cle, mal_dit):
        """`(valeur, refus)` : le booléen que le corps porte sous `cle`, ou
        None s'il ne le porte pas (rien ne change) ; un refus 400 (`mal_dit`)
        pour toute autre valeur — ni ce qui se compte ni un droit ne se
        devinent."""
        v = body.get(cle)
        if v is None or isinstance(v, bool):
            return v, None
        return None, JSONResponse({"error": mal_dit}, status_code=400)

    @app.post("/api/comptes")
    async def _creer_compte(request: Request):
        """`{"email", "profil", "superadmin", "prenom"?, "nom"?,
        "technique"?}` → 201
        `{"compte", "activation": {"code", "expire_le"}}` : le compte naît
        en attente, et la réponse porte son lien d'activation, une fois —
        personne d'autre que la personne ne connaîtra jamais son mot de
        passe. Le prénom et le nom, facultatifs, se jugent comme
        ceux que la personne pose elle-même (`comptes_core.juger_identite`)
        AVANT de créer quoi que ce soit : un nom refusé ne laisse pas de
        compte. Donnés, le compte rendu les porte (`prenom`, `nom`) ; sans
        eux, la réponse ne les porte pas. Leur écriture échoue après la
        création : 201 quand même — le lien n'est montré qu'une fois —,
        `detail` le dit. `technique` (un booléen) : le compte naît marqué
        technique, hors du décompte des personnes, et la réponse le porte.
        400 : un champ `mot_de_passe` (refusé, même vide), un email pris ou
        invalide, un profil non déclaré, un nom refusé, un `technique` qui
        n'est pas un booléen."""
        refus = refus_admin()
        if refus:
            return refus
        body = await corps(request)
        moi = cc.courant()
        if "mot_de_passe" in body:
            return JSONResponse({"error": _MDP_A_LA_CREATION}, status_code=400)
        try:
            identite = cc.juger_identite(**{k: body[k] for k in ("prenom", "nom")
                                            if body.get(k) is not None})
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        technique, refus = demande(body, "technique", _TECHNIQUE_MAL_DIT)
        if refus:
            return refus

        def creer():
            try:
                compte = cc.creer(conn_factory, body.get("email"), None,
                                  body.get("profil"), superadmin=bool(body.get("superadmin")),
                                  root=root, **kw())
            except ValueError as e:
                return JSONResponse({"error": str(e)}, status_code=400)
            # Le journal nomme le compte et son profil, jamais les valeurs d'un nom.
            cc.journaliser(conn_factory, moi, "compte", "créé %s (%s)" % (compte["email"], compte["profil"]),
                           **kw())
            rendu = {"compte": compte, "activation": lien_emis(moi, compte)}
            if identite:
                try:
                    ident = cc.poser_identite(conn_factory, compte["id"], **identite, **kw())
                except Exception as e:  # noqa: BLE001 — le compte et son lien sont faits : le nom se pose ensuite
                    journal("comptes : identité de #%s non posée à la création (%s: %s)"
                            % (compte["id"], type(e).__name__, e))
                    ident, rendu["detail"] = {}, _IDENTITE_NON_POSEE
                rendu["compte"] = dict(compte, prenom=ident.get("prenom"), nom=ident.get("nom"))
            if technique:
                try:
                    pose = cc.poser_technique(conn_factory, compte["id"], True, par=moi["id"], **kw())
                    cc.journaliser(conn_factory, moi, "compte", "marqué technique %s" % compte["email"],
                                   **kw())
                except Exception as e:  # noqa: BLE001 — le compte et son lien sont faits : la marque se pose ensuite
                    journal("comptes : #%s non marqué technique à la création (%s: %s)"
                            % (compte["id"], type(e).__name__, e))
                    pose = False
                    rendu["detail"] = " ; ".join(x for x in (rendu.get("detail"), _TECHNIQUE_NON_POSEE) if x)
                rendu["compte"] = dict(rendu["compte"], technique=pose)
            return JSONResponse(rendu, status_code=201)

        try:
            return await run_in_threadpool(creer)
        except Exception as e:  # noqa: BLE001
            return indisponible(e)

    @app.post("/api/comptes/{cid}/activation")
    async def _nouveau_lien(cid: int, request: Request):
        """Un lien d'activation neuf — le premier mot de passe (sept jours :
        un compte en attente, créé ou rouvert), ou un oublié (un jour : le
        compte en a déjà un) → 201
        `{"activation": {"code", "expire_le"}}` ; 404 compte inconnu ; 400
        compte fermé. Il annule le lien qui courait ; le mot de passe actuel,
        les sessions et les clés d'API restent tant que le nouveau n'est pas
        suivi — le suivre les révoque tous. Même site et JSON exigés, comme
        un corps (`_refus_du_corps`) : une page d'un site voisin n'annule
        pas en rafale les liens envoyés."""
        refus = refus_admin()
        if refus:
            return refus
        if _refus_du_corps(request) is not None:
            return JSONResponse({"error": "requête refusée : un lien d'activation se demande "
                                          "depuis le cockpit (JSON, même site)"}, status_code=403)
        moi = cc.courant()

        def emettre():
            cible = cc.par_id(conn_factory, cid, **kw())
            if not cible:
                return JSONResponse({"error": "compte inconnu"}, status_code=404)
            try:
                activation = lien_emis(moi, cible)
            except ValueError as e:
                return JSONResponse({"error": str(e)}, status_code=400)
            return JSONResponse({"activation": activation}, status_code=201)

        try:
            return await run_in_threadpool(emettre)
        except Exception as e:  # noqa: BLE001
            return indisponible(e)

    @app.put("/api/comptes/{cid}")
    async def _modifier_compte(cid: int, request: Request):
        """`{"profil"?, "superadmin"?, "actif"?, "prenom"?, "nom"?,
        "technique"?, "responsable_bi"?}` →
        `{"compte"}` (le dict public — plus `prenom` et `nom` quand le corps
        les porte : un corps qui ne les porte pas reçoit le dict public seul ;
        plus `technique` et `responsable_bi`, relus, quand le corps les
        porte : un booléen, 400 sinon, jugé AVANT toute écriture).
        `responsable_bi` — le droit de faire évoluer la BI
        (`comptes_core.tient_la_bi`) — se donne et se retire devant le
        cockpit : une clé d'API, à portée d'un agent, est refusée (403), et
        rien du corps ne s'écrit.
        Le prénom et le nom se jugent comme ceux que la personne pose
        elle-même (`comptes_core.juger_identite`) — AVANT toute écriture : un
        nom refusé ne laisse pas le profil changé. Désactiver
        révoque tous les jetons, les liens et le mot de passe
        (`comptes_core.modifier`) : rouvrir un compte fermé le laisse EN
        ATTENTE, et la réponse le dit — `"en_attente": true`, `"detail"`,
        `"a_faire"` : « Nouveau lien ». Un superadmin ne se retire pas
        lui-même (400) ; un champ `mot_de_passe` est refusé (400, même vide)
        AVANT que rien ne s'écrive — « Nouveau lien » pour la personne."""
        refus = refus_admin()
        if refus:
            return refus
        body = await corps(request)
        moi = cc.courant()
        if "mot_de_passe" in body:
            return JSONResponse({"error": _MDP_A_LA_MODIFICATION}, status_code=400)
        technique, refus = demande(body, "technique", _TECHNIQUE_MAL_DIT)
        if refus:
            return refus
        responsable, refus = demande(body, "responsable_bi", _RESPONSABLE_MAL_DIT)
        if refus:
            return refus
        if responsable is not None and _hors_session(request):
            return JSONResponse({"error": _HORS_SESSION % ("Le droit de faire évoluer la BI",
                                                           "Administration › Comptes")},
                                status_code=403)

        def modifier():
            cible = cc.par_id(conn_factory, cid, **kw())
            if not cible:
                return JSONResponse({"error": "compte inconnu"}, status_code=404)
            try:
                identite = cc.juger_identite(**{k: body[k] for k in ("prenom", "nom")
                                                if body.get(k) is not None})
            except ValueError as e:
                return JSONResponse({"error": str(e)}, status_code=400)
            superadmin = None if body.get("superadmin") is None else bool(body.get("superadmin"))
            actif = None if body.get("actif") is None else bool(body.get("actif"))
            if cid == moi["id"] and (superadmin is False or actif is False):
                # Le dernier superadmin qui se retire lui-même ferme la porte
                # derrière lui ; c'est un autre superadmin qui le fait.
                return JSONResponse({"error": "un superadmin ne peut ni fermer son compte, ni se "
                                              "retirer ce rôle lui-même"},
                                    status_code=400)
            try:
                cc.modifier(conn_factory, cid, profil=body.get("profil"),
                            superadmin=superadmin, actif=actif, root=root, **kw())
            except ValueError as e:
                return JSONResponse({"error": str(e)}, status_code=400)
            if actif is not None or body.get("profil") is not None:
                # Fermé (ou rouvert) : `modifier` révoque tous ses jetons, ses
                # connexions Claude comprises. Un autre profil : elles lisent
                # avec le nouveau. Le moteur MCP monté ici le sait tout de
                # suite (le pont).
                oublier_connexions_mcp(app, journal)
            ident = cc.poser_identite(conn_factory, cid, **identite, **kw()) if identite else {}
            pose = (cc.poser_technique(conn_factory, cid, technique, par=moi["id"], **kw())
                    if technique is not None else None)
            tient = (cc.poser_responsable_bi(conn_factory, cid, responsable, par=moi["id"], **kw())
                     if responsable is not None else None)
            # Le journal nomme les champs changés, jamais les valeurs d'un
            # nom ; un droit y dit son sens : donné, ou retiré.
            quoi = [k for k in ("profil", "superadmin", "actif", "prenom", "nom", "technique")
                    if body.get(k) is not None]
            if tient is not None:
                quoi.append("responsable de la BI (%s)" % ("donné" if tient else "retiré"))
            cc.journaliser(conn_factory, moi, "compte",
                           "modifié %s : %s" % (cible["email"], ", ".join(quoi) or "rien"), **kw())
            ligne = cc.par_id(conn_factory, cid, **kw())
            rendu = {"compte": (dict(cc.public(ligne), prenom=ident.get("prenom"),
                                     nom=ident.get("nom")) if identite else cc.public(ligne))}
            if pose is not None:
                rendu["compte"] = dict(rendu["compte"], technique=pose)
            if tient is not None:
                rendu["compte"] = dict(rendu["compte"], responsable_bi=tient)
            if actif and not cible.get("actif") and (ligne or {}).get("mdp") == cc.MDP_EN_ATTENTE:
                # Rouvert : sa fermeture lui a retiré son mot de passe —
                # personne n'y entre avant qu'un nouveau lien soit suivi.
                rendu.update(en_attente=True, detail=cc.ROUVERT_EN_ATTENTE,
                             a_faire=_A_FAIRE_ROUVERT)
            return rendu

        try:
            return await run_in_threadpool(modifier)
        except Exception as e:  # noqa: BLE001
            return indisponible(e)

    @app.post("/api/comptes/visibilite")
    def _rafraichir_visibilite():
        """Après un GRANT ou un REVOKE : la mesure des droits se refait à la
        prochaine page, sans attendre les cinq minutes."""
        refus = refus_admin()
        if refus:
            return refus
        cfg["_visibilite_invalider"]()
        cc.journaliser(conn_factory, cc.courant(), "compte", "droits relus", **kw())
        return {"ok": True}

    @app.get("/api/comptes/journal")
    def _journal(jours: int = 30, limite: int = 500, quoi: str = ""):
        """Qui a vu quoi : le journal des accès, pour les superadmins. Les
        lignes sont bornées (`limite`) ; `total` et `refus` comptent TOUTE la
        fenêtre — la page ne fait pas passer les 500 plus récentes pour le
        total. `quoi` : une seule nature (« refus »). `profils` : le libellé
        de chaque profil déclaré, que la page écrit à la place de sa clé
        (« Comptes » et le menu disent le libellé). La CLÉ d'un KPI en SQL
        resté privé dont le superadmin n'est pas l'auteur se tait
        (`_taire_les_prives`) ; la ligne reste — le compte, l'heure, la
        nature du geste, sans dire quel KPI."""
        refus = refus_admin()
        if refus:
            return refus
        moi = cc.courant() or {}
        quoi = (quoi or "").strip()[:32] or None
        try:
            # Les lignes D'ABORD, puis le compte, sur la même fenêtre : chaque
            # lecture de KPI écrit une ligne, et le total les contient toutes.
            maintenant = datetime.now()
            lignes = cc.journal(conn_factory, jours=jours, limite=limite, quoi=quoi, now=maintenant, **kw())
            compte = cc.compter_journal(conn_factory, jours=jours, now=maintenant, **kw())
            libelles = {n: p["label"] for n, p in db_core.profils(root).items()}
            lignes = _taire_les_prives(lignes, kpi_sql_core.auteurs_des_prives(conn_factory, **kw()),
                                       moi.get("id"))
        except Exception as e:  # noqa: BLE001
            return indisponible(e)
        refus = max(compte["refus"], len(lignes) if quoi == "refus" else 0)
        total = max(compte["total"], len(lignes), refus)
        return {"jours": jours, "quoi": quoi, "total": total, "refus": refus, "lignes": lignes,
                "profils": libelles}

    @app.get("/api/comptes/{cid}/jetons")
    def _jetons_du_compte(cid: int):
        refus = refus_admin()
        if refus:
            return refus
        try:
            if not cc.par_id(conn_factory, cid, **kw()):
                return JSONResponse({"error": "compte inconnu"}, status_code=404)
            return {"jetons": cc.jetons_de(conn_factory, cid, **kw())}
        except Exception as e:  # noqa: BLE001
            return indisponible(e)

    @app.delete("/api/comptes/{cid}/jetons")
    def _revoquer_tous(cid: int):
        refus = refus_admin()
        if refus:
            return refus
        try:
            cible = cc.par_id(conn_factory, cid, **kw())
            if not cible:
                return JSONResponse({"error": "compte inconnu"}, status_code=404)
            cc.revoquer_tous(conn_factory, cid, **kw())
            oublier_connexions_mcp(app, journal)
            cc.journaliser(conn_factory, cc.courant(), "compte",
                           "tous les accès de %s révoqués" % cible["email"], **kw())
        except Exception as e:  # noqa: BLE001
            return indisponible(e)
        return {"ok": True}

    @app.delete("/api/comptes/{cid}/jetons/{jid}")
    def _revoquer_un(cid: int, jid: int):
        refus = refus_admin()
        if refus:
            return refus
        try:
            ok = cc.revoquer(conn_factory, jid, compte_id=cid, **kw())
            if ok:
                oublier_connexions_mcp(app, journal)
                cc.journaliser(conn_factory, cc.courant(), "compte",
                               "accès #%d du compte %d révoqué" % (jid, cid), **kw())
        except Exception as e:  # noqa: BLE001
            return indisponible(e)
        if not ok:
            return JSONResponse({"error": "accès inconnu, ou déjà révoqué"}, status_code=404)
        return {"ok": True}

    _monter_mcp(app, conn_factory, kw, journal, root, refus_admin, corps, indisponible)
    _monter_licence(app, conn_factory, kw, journal, root, refus_admin, corps, indisponible,
                    connexion_requise)
    _monter_invitations(app, conn_factory, kw, journal, root, refus_admin, corps, indisponible,
                        connexion_requise)
    return kw


# ── Le MCP vu du cockpit : la page « MCP » de l'administration ─────────────
# Le serveur fermé et les outils retirés vivent en base méta
# (`mcp_admin_core`, table `mcp_reglages`) : le web les écrit, le moteur les
# relit (TTL court). Le reste se lit sur le moteur par le pont
# (`moteur_mcp`). Toutes ces routes sont sous `/api/` — jamais sous `/mcp/…`,
# public et capturé par le mount du transport — et réservées aux
# superadmins ; chaque geste se journalise (`quoi` = « mcp »), jamais une
# valeur secrète.
_MCP_NON_MONTE = ("l'accès de Claude n'est pas en marche : bi/mcp_server.py ne se charge pas — à "
                  "faire : le dire à la personne qui maintient l'installation ; la cause est dans "
                  "le journal du serveur, au démarrage")


def _mcp_non_monte():
    """Pourquoi le MCP n'est pas monté, dit au superadmin : ce que CE
    processus constate lui-même — un Python antérieur à 3.10, le module
    `mcp` absent (`find_spec`, sans l'importer) —, sinon le renvoi au
    journal du démarrage, où `bi/server.py` a écrit l'exception."""
    if sys.version_info < (3, 10):
        return ("l'accès de Claude n'est pas en marche : ce serveur est en Python %d.%d, il lui "
                "faut Python 3.10 au moins — à faire : demander à la personne qui maintient "
                "l'installation une version plus récente, puis un redémarrage du serveur"
                % sys.version_info[:2])
    try:
        import importlib.util
        absent = importlib.util.find_spec("mcp") is None
    except Exception:  # noqa: BLE001 — un chemin d'import cassé : la cause reste au journal
        absent = False
    if absent:
        return ("l'accès de Claude n'est pas en marche : le module mcp n'est pas installé — à "
                "faire : demander à la personne qui maintient l'installation d'installer les "
                "dépendances (requirements.txt), puis de redémarrer le serveur")
    return _MCP_NON_MONTE
_MCP_SECRET = "MCP_OAUTH_SECRET"
# Poser le secret depuis le cockpit : un geste du POSTE (il écrit `.env`), un
# à la fois, et pas plus de `_MCP_SECRET_PLAFOND` essais par fenêtre.
_MCP_SECRET_PLAFOND = (5, 600)


def _monter_mcp(app, conn_factory, kw, journal, root, refus_admin, corps, indisponible):
    """Les routes de la page « MCP » (superadmin) : l'état agrégé, les
    réglages, la révocation d'une connexion Claude, l'oubli d'un client, le
    secret OAuth posé depuis le poste. Le travail bloquant (SQL, mesure des
    droits) dans le pool de fils."""
    from fastapi import Request
    from fastapi.responses import JSONResponse
    from starlette.concurrency import run_in_threadpool

    cc = comptes_core
    verrou_secret = threading.Lock()
    essais_secret = []

    def admin():
        return _voisin("mcp_admin_core")

    def refus(statut, message):
        return JSONResponse({"error": message}, status_code=statut)

    def etat(request):
        """L'état agrégé, sous un compte superadmin (déjà jugé)."""
        ma = admin()
        moteur = moteur_mcp(request.app)
        try:
            demo = db_core.reglages(root).get("demo") is True
        except Exception:  # noqa: BLE001 — illisible : une instance réelle
            demo = False
        reglages = ma.lire(conn_factory, **kw())
        connexions = ma.connexions(conn_factory, **kw())
        usage = ma.usage(conn_factory, **kw())
        # `lister` porte le prénom et le nom de chaque compte (l'identité de
        # « Mon compte », `comptes_core.identites`, lue en lot) : le nom
        # affiché se compose comme partout (`comptes_core.nom_affiche`), sinon
        # l'email.
        comptes = {c["id"]: c for c in cc.lister(conn_factory, **kw())}

        def compte(cid, email=None):
            c = comptes.get(cid) or {}
            mail = email or c.get("email")
            nom = cc.nom_affiche({"email": mail}, c)
            return {"id": cid, "email": mail, "nom_affiche": nom or "#%d" % cid}

        e = moteur.etat() if moteur is not None else {}
        outils = []
        for o in (moteur.outils() if moteur is not None else []):
            outils.append(dict(o, ferme=ma.outil_ferme(reglages, o["nom"], o["ecrit"])))
        clients = []
        par_client = {}
        for c in connexions:
            if c.get("client_id"):
                par_client[c["client_id"]] = par_client.get(c["client_id"], 0) + 1
        for cid, fiche in (e.get("clients") or {}).items():
            quand = fiche.get("registered_at")
            try:
                le = datetime.fromtimestamp(int(quand)).strftime("%Y-%m-%d %H:%M")
            except (TypeError, ValueError, OverflowError, OSError):
                le = None
            clients.append({"id": str(cid)[:64], "nom": str(fiche.get("client_name") or "")[:120],
                            "enregistre_le": le,
                            "hotes_de_retour": list(fiche.get("hotes_de_retour") or ())[:10],
                            "connexions": par_client.get(cid, 0)})
        clients.sort(key=lambda c: (c["enregistre_le"] or "", c["id"]), reverse=True)
        try:
            declares = db_core.profils(root)
        except Exception:  # noqa: BLE001 — illisible : ceux du moteur seulement
            declares = {}
        du_moteur = e.get("profils") or {}
        noms_profils = list(declares) + [n for n in du_moteur if n not in declares]
        mesures = moteur.mesure_des_profils(noms_profils) if moteur is not None else {}
        profils = []
        for n in noms_profils:
            m = mesures.get(n) or {}
            label = (declares.get(n) or {}).get("label") or (du_moteur.get(n) or {}).get("label")
            profils.append({"nom": n, "label": label or n, "declare": n in declares,
                            "connu_du_moteur": n in du_moteur,
                            "kpis_visibles": m.get("kpis_visibles"),
                            "kpis_masques": m.get("kpis_masques"), "erreur": m.get("erreur")})
        raisons = []
        if moteur is not None:
            vus = {n: (p or {}).get("url_env") for n, p in declares.items()}
            if vus and vus != {n: p.get("url_env") for n, p in du_moteur.items()}:
                raisons.append("les profils ont changé depuis le démarrage, et l'accès de Claude "
                               "ne connaît que les anciens")
            if e.get("oauth") and not e.get("secret_pose"):
                try:
                    dans_env = _voisin("secret").valeur(_MCP_SECRET, root)[1] == ".env"
                except Exception:  # noqa: BLE001 — un coffre illisible ne dit rien
                    dans_env = False
                if dans_env:
                    raisons.append("%s est dans .env mais le serveur ne l'a pas encore lu"
                                   % _MCP_SECRET)
        # La liste des outils fermés illisible, et pas d'outils du moteur pour la
        # réécrire un à un : le corps du geste qui la RÉENREGISTRE en clair —
        # les outils que nomme `mcp_admin_core`, les écrivains gardés fermés
        # (ce que la liste illisible ferme déjà : rien ne se rouvre), et
        # `si_inchange` (une liste changée entre-temps : 409). Un bouton de la
        # page, plutôt qu'une commande à taper.
        reenregistrer = None
        if "outils_fermes" in (reglages.get("illisibles") or []) and not outils:
            tous = [(n, n not in ma.OUTILS_LECTEURS)
                    for n in ma.OUTILS_LECTEURS + ma.OUTILS_ECRIVAINS]
            fermes = ma.fermes_parmi(reglages, tous)
            reenregistrer = {"outils_fermes": fermes, "si_inchange": fermes}
        usage_rendu = None
        if usage is not None:
            usage_rendu = {"jours": usage["jours"], "autres": usage.get("autres", 0),
                           "par_compte": [dict(compte(u["compte_id"]), appels=u["appels"],
                                               dernier=u["dernier"])
                                          for u in usage["par_compte"][:50]],
                           "par_outil": usage["par_outil"][:32]}
        return {
            "monte": moteur is not None,
            "chemin": "/mcp",
            "cause": None if moteur is not None else _mcp_non_monte(),
            "oauth": bool(e.get("oauth")),
            "secret_pose": bool(e.get("secret_pose")),
            "nom": e.get("nom"), "version": e.get("version"),
            "ouvert": bool(reglages["ouvert"]),
            "illisibles": reglages.get("illisibles") or [],
            "reenregistrer": reenregistrer,
            "maj": reglages.get("maj") or {},
            "effectif_sous_s": ma.TTL_S,
            "outils": outils,
            "connexions": [{"id": c["id"], "compte": compte(c["compte_id"], c.get("email")),
                            "client": c.get("client"), "client_id": c.get("client_id"),
                            "cree": c.get("cree"), "dernier_usage": c.get("dernier_usage"),
                            "expire": c.get("expire")} for c in connexions],
            "clients": clients[:200],
            "clients_total": len(clients),
            "usage": usage_rendu,
            "profils": profils,
            "kpis_total": e.get("kpis"),
            "demo": demo,
            "redemarrage_requis": bool(raisons),
            "redemarrage_raisons": raisons,
            "poste": _requete_du_poste(request) is None,
        }

    @app.get("/api/mcp")
    async def _mcp_etat(request: Request):
        """L'état du serveur MCP pour la page d'administration : monté,
        OAuth, secret posé (jamais sa valeur), ouvert, outils, connexions
        Claude, clients enregistrés, usage sur 30 jours, ce que chaque profil
        y lit."""
        r = refus_admin()
        if r:
            return r
        try:
            return await run_in_threadpool(etat, request)
        except Exception as e:  # noqa: BLE001
            return indisponible(e)

    @app.put("/api/mcp/reglages")
    async def _mcp_reglages(request: Request):
        """`{"ouvert"?, "outils_fermes"?, "si_inchange"?}` → les réglages en
        vigueur. Une clé absente ne change rien ; `{}` → 400 « rien à
        changer ». `si_inchange` : les outils que la page a vus fermés — la
        liste a changé depuis (un autre superadmin, la CLI) : 409, rien ne
        s'écrit. Même site et JSON exigés (403 explicite)."""
        r = refus_admin()
        if r:
            return r
        if _refus_du_corps(request) is not None:
            return refus(403, "accès de Claude : ses réglages se changent depuis le cockpit (JSON, "
                              "même site) — à faire : ouvrir Administration › MCP")
        body = await corps(request, _CORPS_PUBLIC_MAX)
        ma = admin()
        moteur = moteur_mcp(request.app)
        outils = [(o["nom"], o["ecrit"]) for o in moteur.outils()] if moteur is not None else None
        try:
            changements = ma.valider(body, [n for n, _ in outils] if outils is not None else None)
        except ValueError as e:
            return refus(400, str(e))
        moi = cc.courant()

        def poser():
            ma.regler(conn_factory, changements, outils=outils, par=(moi or {}).get("email"),
                      **kw())
            dits = []
            if "ouvert" in changements:
                dits.append("accès %s" % ("ouvert" if changements["ouvert"] else "fermé"))
            if "outils_fermes" in changements:
                dits.append("outils fermés : %s" % (", ".join(changements["outils_fermes"])
                                                    or "aucun"))
            cc.journaliser(conn_factory, moi, "mcp", " ; ".join(dits)[:190], **kw())
            return ma.lire(conn_factory, **kw())

        try:
            lu = await run_in_threadpool(poser)
        except ma.Conflit as e:
            return refus(409, str(e))
        except Exception as e:  # noqa: BLE001
            return indisponible(e)
        if moteur is not None:
            moteur.oublier_reglages()
        return {"ouvert": bool(lu["ouvert"]), "outils_fermes": lu["outils_fermes"],
                "effectif_sous_s": 0 if moteur is not None else ma.TTL_S}

    @app.delete("/api/mcp/connexions/{jid}")
    async def _mcp_revoquer(jid: int, request: Request):
        """Révoque une connexion Claude (un jeton `oauth`, de n'importe quel
        compte) : son refresh est refusé, et l'access token qui en dérive
        (`rid`) ne lit ni n'écrit plus — tout de suite dans ce processus,
        sous `TTL_S` secondes ailleurs."""
        r = refus_admin()
        if r:
            return r
        if _d_un_autre_site(request):
            return refus(403, "révocation refusée : une connexion Claude se révoque depuis le "
                              "cockpit (même site) — à faire : ouvrir Administration › MCP")
        ma = admin()
        moi = cc.courant()

        def revoquer():
            c = ma.connexion(conn_factory, jid, **kw())
            if not c or c["revoque"] or not ma.revoquer_connexion(conn_factory, jid, **kw()):
                return None
            cc.journaliser(conn_factory, moi, "mcp", ("connexion Claude #%d de %s révoquée"
                                                      % (jid, c.get("email") or "?"))[:190],
                           **kw())
            return c

        try:
            c = await run_in_threadpool(revoquer)
        except Exception as e:  # noqa: BLE001
            return indisponible(e)
        if c is None:
            return refus(404, "connexion Claude inconnue, ou déjà révoquée — à faire : "
                              "recharger la page")
        moteur = moteur_mcp(request.app)
        if moteur is not None:
            moteur.revoquer_connexion(jid)
        # Non monté ici : un serveur MCP lancé à part relit la base — sous
        # `TTL_S` secondes, et le détail le dit (pas « dès maintenant »).
        quand = "dès maintenant" if moteur is not None else "sous %d secondes" % ma.TTL_S
        return {"ok": True, "effectif": "immediat" if moteur is not None else "sous %d s"
                % ma.TTL_S,
                "detail": "Connexion révoquée : Claude ne peut plus rien lire ni écrire avec elle, "
                          "%s. Une connexion ouverte avant la dernière mise à jour du cockpit "
                          "garde son accès au plus une heure." % quand}

    @app.delete("/api/mcp/clients/{client_id}")
    async def _mcp_oublier_client(client_id: str, request: Request):
        """Oublie un client OAuth enregistré. Ses connexions restent
        ouvertes : elles se révoquent une à une — le client oublié qui
        revient se ré-enregistre seul."""
        r = refus_admin()
        if r:
            return r
        if _d_un_autre_site(request):
            return refus(403, "oubli refusé : une application se retire depuis le cockpit (même "
                              "site) — à faire : ouvrir Administration › MCP")
        moteur = moteur_mcp(request.app)
        if moteur is None:
            return refus(409, _mcp_non_monte())
        if not re.match(r"^[A-Za-z0-9_-]{1,64}$", client_id or ""):
            return refus(404, "application inconnue — à faire : recharger la page")
        # Le fichier des clients se réécrit : hors de la boucle d'événements.
        fiche = await run_in_threadpool(moteur.oublier_client, client_id)
        if fiche is None:
            return refus(404, "application inconnue, ou déjà oubliée — à faire : recharger la "
                              "page")
        moi = cc.courant()
        try:
            await run_in_threadpool(cc.journaliser, conn_factory, moi, "mcp",
                                    "application %s oubliée" % client_id, **kw())
        except Exception as e:  # noqa: BLE001 — oublié : le journal dit seul sa panne
            journal("mcp : journal muet (%s)" % type(e).__name__)
        return {"ok": True,
                "detail": "Application oubliée. Ses connexions restent ouvertes : révoquez-les "
                          "une à une. Si elle revient, elle s'enregistre de nouveau toute seule."}

    @app.post("/api/mcp/secret")
    async def _mcp_secret(request: Request):
        """Pose `MCP_OAUTH_SECRET` dans `.env` s'il manque — un geste du
        POSTE seulement (il écrit un fichier du poste ; sur la plateforme, la
        variable vit dans celles de l'application). La valeur est tirée au
        hasard et jamais rendue. Le serveur du poste se relance seul
        (`recharge_core` surveille `.env`) : la réponse part d'abord."""
        r = refus_admin()
        if r:
            return r
        if _refus_du_corps(request) is not None:
            return refus(403, "secret refusé : il se crée depuis le cockpit (JSON, même site) "
                              "— à faire : ouvrir Administration › MCP")
        pourquoi = _requete_du_poste(request)
        if pourquoi is not None:
            return refus(403, "secret de l'accès de Claude : il ne se crée que sur l'ordinateur de "
                              "l'installation (%s) — à faire : pour le cockpit en ligne, demander "
                              "à la personne qui maintient l'installation de le mettre chez "
                              "l'hébergeur, dans les variables de l'application" % pourquoi)
        moteur = moteur_mcp(request.app)
        if moteur is None:
            return refus(409, _mcp_non_monte())
        maintenant = time.monotonic()
        essais_secret[:] = [t for t in essais_secret if maintenant - t < _MCP_SECRET_PLAFOND[1]]
        if len(essais_secret) >= _MCP_SECRET_PLAFOND[0]:
            return refus(429, "secret de l'accès de Claude : trop d'essais — à faire : réessayer "
                              "dans quelques minutes")
        essais_secret.append(maintenant)
        if not verrou_secret.acquire(blocking=False):
            return refus(409, "secret de l'accès de Claude : une demande est déjà en cours — à "
                              "faire : attendre sa réponse")
        moi = cc.courant()
        sec = _voisin("secret")
        rc = _voisin("recharge_core")
        pc = _voisin("profils_core")
        erreurs = []

        def poser():
            """→ le code de `secret.generer`, ou le refus déjà dit : le
            fichier se lit et s'écrit hors de la boucle d'événements, sous le
            verrou des réglages du poste (`profils_core.verrou_reglages` : un
            fil, et un `flock` entre processus) — celui sous lequel les
            gestes des profils écrivent `.env`. `config.ecrire_env` relit,
            modifie et remplace le fichier : sans ce verrou, un profil créé
            dans un autre onglet pendant ce temps perdrait sa ligne
            (`BI_DB_<NOM>`, son mot de passe tiré), ou l'inverse."""
            if pc is None:
                return poser_sous_verrou()
            try:
                with pc.verrou_reglages(root if root is not None else Path.cwd()):
                    return poser_sous_verrou()
            except pc.Refus:
                return refus(409, "secret de l'accès de Claude : les réglages de cet ordinateur "
                                  "sont en cours de modification (les profils, ou une commande du "
                                  "terminal) — à faire : réessayer dans un instant")

        def poser_sous_verrou():
            if os.environ.get(_MCP_SECRET, "").strip() or moteur.etat().get("secret_pose"):
                return refus(409, "secret de l'accès de Claude : il existe déjà, rien n'a changé "
                                  "(le remplacer couperait les accès en cours) — à faire : rien "
                                  "ici ; pour le remplacer, `python3 -m core.secret generer %s "
                                  "--remplacer` dans le terminal de cet ordinateur, puis relancer "
                                  "le cockpit (en ligne, changer la variable de l'application)"
                                  % _MCP_SECRET)
            if sec.valeur(_MCP_SECRET, root)[0]:
                return refus(409, "secret de l'accès de Claude : déjà dans .env, pas encore lu — à "
                                  "faire : relancer le cockpit sur cet ordinateur")
            code = sec.generer(_MCP_SECRET, root=root, log=lambda m: None, err=erreurs.append)
            if code == 0:
                cc.journaliser(conn_factory, moi, "mcp",
                               "secret de l'accès de Claude enregistré (.env)", **kw())
            return code

        try:
            code = await run_in_threadpool(poser)
        except Exception as e:  # noqa: BLE001
            return indisponible(e)
        finally:
            verrou_secret.release()
        if not isinstance(code, int):
            return code
        if code != 0:
            return refus(409, "secret de l'accès de Claude : rien n'a changé — %s"
                         % ((erreurs[0] if erreurs else
                             "l'enregistrement a échoué — à faire : `python3 -m core.secret "
                             "generer %s` dans le terminal de cet ordinateur"
                             % _MCP_SECRET).lstrip("✗ "))[:300])
        relance = bool(rc is not None and os.environ.get(rc.ENFANT_ENV))
        return {"ok": True, "redemarrage": relance,
                "detail": ("Secret enregistré dans .env. Il ne s'affiche jamais. %s"
                           % ("Le cockpit redémarre pour le lire." if relance
                              else "Relancez le cockpit sur cet ordinateur pour qu'il le lise.")),
                "a_faire": ("Pour le cockpit en ligne, ce secret (MCP_OAUTH_SECRET) se trouve chez "
                            "l'hébergeur, dans les variables de l'application : la personne qui "
                            "maintient l'installation l'y met, avec une autre valeur que celle de "
                            "cet ordinateur.")}


# Le refus d'un geste du dirigeant présenté sous une clé d'API : inviter,
# souscrire et choisir sa contribution se font au cockpit, en session de
# navigateur.
_HORS_SESSION = ("%s : impossible avec une clé d'API — à faire : ouvrir le cockpit dans un "
                 "navigateur, puis %s")


def _hors_session(request):
    """Vrai quand la requête ne vient pas d'une SESSION de navigateur — un
    `Bearer`, c'est-à-dire une clé d'API (`_Porte.jeton_de`). Une clé d'API vit
    dans `.env` (`verifier --cle-env`) ou chez un client MCP : à portée d'un
    agent ou d'un script, pas d'une personne devant le cockpit. Les gestes du
    dirigeant relayés au control plane — inviter, souscrire, choisir sa
    contribution — ne répondent qu'à une session."""
    jeton = getattr(request.state, "jeton", None)
    return not (isinstance(jeton, dict) and jeton.get("nature") == "session")


def _relais_cp(statut, corps, quoi, relayes=_CP_RELAYES):
    """La réponse au navigateur d'un geste relayé au control plane, quand il
    n'a pas abouti : `statut` et `corps` tels que `parrainage_core`,
    `abonnement_core` et `contribution_core` les rendent. Un refus de `relayes` passe tel quel — sa
    phrase et ses champs nommés. Le reste ne se relaie jamais sous son
    statut : un 401 du control plane (la clé présentée est échue) serait lu
    par le navigateur comme une session perdue, un 404 d'une route que le
    service ne connaît pas encore comme une invitation inconnue — un 502
    les dit. Rien n'est parti (`desactive`) : 503. Chaque phrase dit le
    geste à faire, et que rien n'a changé."""
    from fastapi.responses import JSONResponse

    corps = corps if isinstance(corps, dict) else {}
    erreur = corps.get("error") if isinstance(corps.get("error"), str) else ""
    if statut == "desactive":
        return JSONResponse({"error": "%s : ce cockpit n'est relié à aucun service Naolytics, rien "
                                      "n'a été envoyé — à faire : le dire à la personne qui "
                                      "maintient l'installation (control_plane, dans "
                                      ".doctrine.json)" % quoi}, status_code=503)
    if statut == "injoignable":
        return JSONResponse({"error": "%s : Naolytics n'a pas pu être joint — à faire : réessayer "
                                      "dans quelques minutes ; rien n'a changé" % quoi},
                            status_code=502)
    if statut in relayes:
        return JSONResponse(dict(corps, error=erreur or "%s : refusé par Naolytics (HTTP %d)"
                                 % (quoi, statut)), status_code=statut)
    if statut == 401:
        pourquoi = " (%s)" % erreur if erreur else ""
        return JSONResponse({"error": "%s : Naolytics refuse la clé de licence présentée%s — à "
                                      "faire : Administration › Licence, « Vérifier de nouveau », "
                                      "puis recommencer" % (quoi, pourquoi)}, status_code=502)
    if statut == "illisible":
        return JSONResponse({"error": "%s : la réponse de Naolytics est illisible — à faire : "
                                      "réessayer plus tard ; rien n'a été ouvert" % quoi},
                            status_code=502)
    return JSONResponse({"error": "%s : Naolytics a répondu HTTP %s%s — à faire : réessayer plus "
                                  "tard" % (quoi, statut, " (%s)" % erreur if erreur else "")},
                        status_code=502)


def _euros(centimes):
    """`12050` → « 120,50 € » : le montant tel que le journal le dit."""
    return "%d,%02d €" % divmod(int(centimes), 100)


def _monter_licence(app, conn_factory, kw, journal, root, refus_admin, corps, indisponible,
                    connexion_requise):
    """Les routes de la licence — LIBRES pour `_Licence` :
    c'est par elles qu'on sort de l'arrêt.

    - `GET /api/licence` (tout compte) : le verdict du juge, jamais la clé ;
    - `POST /api/licence {"cle"}` (superadmin, JSON du même site — 403
      explicite, jamais le `{}` muet de `corps()` —, `_LICENCE_PLAFOND`
      essais) : `licence_core.poser(source="cockpit")` range la clé dans la
      base méta et oublie le verdict gardé — elle débloque à la requête
      suivante, sans redémarrer ; sur le POSTE (`PORT` absent), elle s'écrit
      aussi dans `.doctrine-licence` si elle y est meilleure, sous le verrou
      des réglages (`profils_core.verrou_reglages`, celui de `.env`) — le
      fichier versionné que le déploiement emporte ; sur la plateforme, le
      conteneur n'a rien à écrire : la base suffit au web. 400 : la clé
      refusée, et pourquoi (`_cle_refusee`) ;
    - `POST /api/licence/actualiser` (superadmin — 403 sinon —, même site,
      `_LICENCE_PLAFOND` essais et `_LICENCE_ACTUALISER_JOUR` par jour) :
      `licence_core.actualiser` redemande la clé courante au control plane
      (le fichier écrit sur le poste seulement) → `{"actualisation",
      "licence"}`. Chaque demande use le quota du jour du control plane
      (voir `_LICENCE_ACTUALISER_JOUR`) : elle est
      au superadmin, celui qui pose la clé ; un autre compte relit
      `/api/meta`, qui dit une clé posée entre-temps — et un essai refusé
      (compte, site) ne se compte pas ;
    - `GET /api/licence/abonnement`, `POST /api/licence/abonnement` et
      `POST /api/licence/abonnement/arret` (superadmin, en SESSION de
      navigateur — une clé d'API reçoit 403 (`_hors_session`) —, même
      site, JSON pour les POST, `_ABONNEMENT_PLAFOND` essais) : la licence
      à l'abonnement, relayée au control plane (`abonnement_core`). Le GET
      rend l'état (l'essai, le prix, l'abonnement, le dernier règlement) et
      ce que le cockpit compte (`comptes` : les personnes et les comptes
      techniques, `a_prelever` : le nombre qui partirait). Le POST ouvre la
      page de paiement pour CE nombre, que le serveur compte lui-même — le
      navigateur n'en envoie aucun ; 503 si le décompte ne se lit pas. L'arrêt
      rend le statut et le jour prévu, puis fait redemander la clé. Ces routes
      ne touchent pas à l'accès au service ;
    - `GET /api/licence/contribution` et `POST /api/licence/contribution
      {"montant": <centimes>}` (les mêmes gardes, `_CONTRIBUTION_LUE_PLAFOND`
      et `_CONTRIBUTION_PLAFOND` essais) : la contribution mensuelle que
      l'entreprise choisit, relayée au control plane (`contribution_core`). Le
      GET rend l'état : la question, la période, le montant reconduit, les
      conditions acceptées. Le POST envoie le montant que la personne vient de
      confirmer, en centimes entiers — 422 sans montant : vide n'est pas zéro ;
      502 sans réponse : le choix a pu passer, et la page relit l'état.
      Zéro règle la période, et la clé se redemande aussitôt ; un montant
      positif ouvre une page de paiement, ou change le prochain prélèvement.
      Rien ne se dit payé ici : le control plane seul le sait.

    Un geste à la fois (409). Chaque geste se journalise (`acces_log`,
    « licence ») — l'instance et la fin, jamais la clé ; le montant d'un
    abonnement ou d'une contribution, jamais l'adresse de paiement ; un refus
    aussi (« refus »)."""
    from fastapi import Request
    from fastapi.responses import JSONResponse
    from starlette.concurrency import run_in_threadpool

    from core import profils_core as pc

    cc = comptes_core
    verrou = threading.Lock()                 # un geste de licence à la fois
    # Les plafonds de chaque geste, la plus longue fenêtre d'abord : un essai
    # refusé dit l'attente la plus longue, jamais « quelques minutes » quand
    # le jour est plein.
    plafonds = {"poser": (_LICENCE_PLAFOND,),
                "actualiser": (_LICENCE_ACTUALISER_JOUR, _LICENCE_PLAFOND),
                "abonnement": (_ABONNEMENT_PLAFOND,),
                "contribution": (_CONTRIBUTION_PLAFOND,),
                "contribution_lue": (_CONTRIBUTION_LUE_PLAFOND,)}
    essais = {nature: [] for nature in plafonds}

    def refus(statut, message):
        return JSONResponse({"error": message}, status_code=statut)

    def racine():
        return _racine_licence(root)

    def verdict():
        k = kw()
        return _droit_licence(root, conn_factory, k["meta_db"], k["dialect"], journal)

    def trop(nature):
        """Le plafond `(nombre, fenêtre)` que l'essai dépasserait — le
        premier de `plafonds[nature]` —, ou None : l'essai se compte alors,
        une fois, dans toutes ses fenêtres. Un essai que le plafond refuse
        ne se compte nulle part (il n'a rien demandé au control plane) ; les
        refus d'avant — compte, site — n'arrivent pas jusqu'ici. Sur la
        boucle d'événements : aucune course entre deux requêtes."""
        maintenant = time.monotonic()
        liste = essais[nature]
        garde = max(fenetre for _, fenetre in plafonds[nature])
        liste[:] = [t for t in liste if maintenant - t < garde]
        for nombre, fenetre in plafonds[nature]:
            if sum(1 for t in liste if maintenant - t < fenetre) >= nombre:
                return (nombre, fenetre)
        liste.append(maintenant)
        return None

    def jour_plein(nature):
        """La redemande qui suit un règlement : elle se compte dans le SEUL
        plafond du jour de `nature` (le premier de `plafonds[nature]`) — ce
        n'est pas un clic de plus, la fenêtre des dix minutes ne la juge pas ;
        mais elle use le quota du jour du control plane comme toute
        vérification. Vrai quand ce plafond est plein (rien ne part) ; sinon
        elle se compte, dans la même liste que les clics. Sur la boucle
        d'événements, comme `trop`."""
        maintenant = time.monotonic()
        liste = essais[nature]
        nombre, fenetre = plafonds[nature][0]
        garde = max(f for _, f in plafonds[nature])
        liste[:] = [t for t in liste if maintenant - t < garde]
        if sum(1 for t in liste if maintenant - t < fenetre) >= nombre:
            return True
        liste.append(maintenant)
        return False

    def sur_le_poste():
        """`PORT` absent : le serveur du poste, dont le dépôt est le fichier
        versionné — sur la plateforme, le conteneur n'écrit pas la clé."""
        return not os.environ.get("PORT")

    def sous_le_verrou_du_poste(faire):
        """`faire()`, sur le poste sous le verrou des réglages (un fil, et un
        `flock` entre processus) — celui sous lequel les gestes des profils
        et le secret du MCP écrivent `.env` : un fichier du dépôt ne s'écrit
        pas à deux ; ailleurs tel quel. `pc.Refus` (409) s'il est pris."""
        if not sur_le_poste():
            return faire()
        with pc.verrou_reglages(racine()):
            return faire()

    @app.get("/api/licence")
    def _licence_etat():
        """Le verdict du juge (`licence_core.droit`) : statut, blocage, fin de
        période, dernier jour, jours restants, source, message — à tout
        compte, pour l'écran de la licence comme pour Administration ›
        Licence. Un prélèvement en échec ne se dit qu'à un superadmin
        (`licence_core.pour_le_compte`). Jamais la clé."""
        c = cc.courant()
        if not c:
            return connexion_requise()
        return licence_core.pour_le_compte(verdict(), bool(c.get("superadmin")))

    @app.post("/api/licence")
    async def _poser_licence(request: Request):
        r = refus_admin()
        if r:
            return r
        if _refus_du_corps(request) is not None:
            return refus(403, "licence : la clé se colle depuis le cockpit (JSON, même site) — à "
                              "faire : ouvrir Administration › Licence")
        if trop("poser"):
            return refus(429, "licence : trop d'essais — à faire : réessayer dans quelques "
                              "minutes")
        body = await corps(request, _CORPS_PUBLIC_MAX)
        cle = body.get("cle")
        if not isinstance(cle, str) or not cle.strip():
            return refus(400, "licence : aucune clé reçue — à faire : coller la clé de licence "
                              "entière, telle que Naolytics l'a envoyée, puis l'enregistrer")
        cle = cle.strip()
        if not verrou.acquire(blocking=False):
            return refus(409, "licence : une demande est déjà en cours — à faire : attendre sa "
                              "réponse")
        moi = cc.courant()

        def poser():
            """→ (posée, fichier écrit) ; `ValueError` : la clé refusée."""
            def faire():
                d = licence_core.poser(cle, root=racine(), conn_factory=conn_factory,
                                       source="cockpit", **kw())
                ecrit = sur_le_poste() and _ecrire_cle_si_meilleure(racine(), cle)
                if ecrit:
                    # Le fichier a changé après le verdict de la pose : le
                    # juge l'oublie et rejuge — la source dite est le fichier.
                    licence_core.oublier()
                    d = dict(verdict(), posee=d.get("posee"))
                return d, ecrit
            try:
                d, ecrit = sous_le_verrou_du_poste(faire)
            except ValueError as e:
                cc.journaliser(conn_factory, moi, "refus", ("licence : %s" % e)[:190], **kw())
                raise
            info = _sync_licence.lire(cle) or {}
            fin = info.get("fin")
            cc.journaliser(conn_factory, moi, "licence", (
                "clé de licence %s (%s, fin %s)%s" % (
                    "posée" if d.get("posee") else "présentée, déjà en place",
                    info.get("instance_id") or "?", fin.isoformat() if fin else "?",
                    ", .doctrine-licence écrit" if ecrit else ""))[:190], **kw())
            return d, ecrit

        try:
            d, ecrit = await run_in_threadpool(poser)
        except ValueError as e:
            return refus(400, "licence : clé refusée — %s" % _cle_refusee(str(e)))
        except pc.Refus:
            return refus(409, _LICENCE_REGLAGES_PRIS)
        except Exception as e:  # noqa: BLE001
            return indisponible(e)
        finally:
            verrou.release()
        licence = {k: v for k, v in d.items() if k != "posee"}
        dit = ("Clé enregistrée" if d.get("posee") else
               "Cette clé est déjà en place, ou elle dure moins longtemps que celle en service : "
               "rien n'a changé")
        if ecrit:
            dit += (" ; écrite aussi dans .doctrine-licence, un fichier que la personne qui "
                    "maintient l'installation ajoute au dépôt")
        return {"ok": True, "posee": bool(d.get("posee")), "fichier_ecrit": bool(ecrit),
                "licence": licence, "detail": "%s. %s" % (dit, licence.get("message"))}

    @app.post("/api/licence/actualiser")
    async def _actualiser_licence(request: Request):
        moi = cc.courant()
        if not moi:
            return connexion_requise()
        r = refus_admin()
        if r:
            return r
        if _d_un_autre_site(request):
            return refus(403, "licence : la vérification se demande depuis le cockpit (même "
                              "site) — à faire : ouvrir le cockpit, puis « Vérifier de nouveau »")
        plafond = trop("actualiser")
        if plafond == _LICENCE_ACTUALISER_JOUR:
            return refus(429, "licence : trop de vérifications aujourd'hui (%d par jour) — à "
                              "faire : réessayer demain ; une clé renouvelée arrive aussi toute "
                              "seule"
                         % _LICENCE_ACTUALISER_JOUR[0])
        if plafond:
            return refus(429, "licence : trop de vérifications — à faire : réessayer dans "
                              "quelques minutes")
        if not verrou.acquire(blocking=False):
            return refus(409, "licence : une demande est déjà en cours — à faire : attendre sa "
                              "réponse")

        def actualiser():
            r = sous_le_verrou_du_poste(lambda: licence_core.actualiser(
                root=racine(), conn_factory=conn_factory, ecrire_fichier=sur_le_poste(),
                log=journal, **kw()))
            cc.journaliser(conn_factory, moi, "licence", ("actualisation : %s%s" % (
                r.get("etat"), ", .doctrine-licence écrit" if r.get("fichier_ecrit") else ""))
                [:190], **kw())
            return r, verdict()

        try:
            r, d = await run_in_threadpool(actualiser)
        except pc.Refus:
            return refus(409, _LICENCE_REGLAGES_PRIS)
        except Exception as e:  # noqa: BLE001
            return indisponible(e)
        finally:
            verrou.release()
        return {"actualisation": r, "licence": d}

    # ── ce que l'entreprise paie : l'abonnement, la contribution ────────
    _REGLEMENT_OU = "Administration › Licence"
    _reglements = {"abonnement": "il se gère", "contribution": "elle se choisit"}
    # Un 501 du control plane se relaie avec sa phrase.
    _reglement_relayes = _CP_RELAYES + (501,)

    def refus_reglement(request, quoi, en_json=False, nature=None):
        """Les gardes communes aux gestes de l'abonnement et de la
        contribution (`quoi`) : un compte, superadmin, en session de
        navigateur, du même site (et en JSON pour un POST) ; puis le plafond
        (`nature`, celui de `quoi` par défaut). → la réponse de refus, ou
        None."""
        if not cc.courant():
            return connexion_requise()
        r = refus_admin()
        if r:
            return r
        if _hors_session(request):
            return refus(403, _HORS_SESSION % (quoi, _REGLEMENT_OU))
        if (_refus_du_corps(request) is not None) if en_json else _d_un_autre_site(request):
            return refus(403, "%s : %s depuis le cockpit (%smême site) — à faire : ouvrir %s"
                         % (quoi, _reglements[quoi], "JSON, " if en_json else "", _REGLEMENT_OU))
        if trop(nature or quoi):
            return refus(429, "%s : trop de demandes — à faire : réessayer dans quelques "
                              "minutes" % quoi)
        return None

    def cle_apres(part):
        """Ce que l'entreprise vient de régler a changé chez l'éditeur : la clé
        qui le dit se demande tout de suite — le bandeau et l'onglet suivent
        sans attendre le cycle. Un verrou du poste pris ne retire rien au
        geste : « Vérifier de nouveau » la rapportera. `part` faux : le plafond
        du jour de toute vérification est plein (`jour_plein`), rien ne part,
        et `detail` le dit. → `{"actualisation", "licence"}`."""
        if not part:
            return {"actualisation": None, "licence": verdict(),
                    "detail": "la clé de licence n'a pas été redemandée : trop de vérifications "
                              "aujourd'hui — elle arrivera toute seule, ou demain avec "
                              "« Vérifier de nouveau »"}
        try:
            a = sous_le_verrou_du_poste(lambda: licence_core.actualiser(
                root=racine(), conn_factory=conn_factory, ecrire_fichier=sur_le_poste(),
                log=journal, **kw()))
        except pc.Refus:
            a = {"etat": "injoignable", "jusqu_au": None, "fichier_ecrit": False,
                 "instance_posee": False,
                 "detail": "les réglages de cet ordinateur sont en cours de modification — à "
                           "faire : « Vérifier de nouveau » dans un instant"}
        return {"actualisation": a, "licence": verdict()}

    def decompte():
        """Ce que le cockpit compte (`comptes_core.decompte`) et le nombre
        qui partirait à la souscription — ou `(None, None)` quand la base ne
        répond pas : rien ne part sans le savoir."""
        try:
            d = cc.decompte(conn_factory, **kw())
        except Exception as e:  # noqa: BLE001
            journal("abonnement : les comptes n'ont pas pu être comptés (%s: %s)"
                    % (type(e).__name__, e))
            return None, None
        return d, abonnement_core.personnes_a_prelever(d)

    @app.get("/api/licence/abonnement")
    async def _abonnement_etat(request: Request):
        r = refus_reglement(request, "abonnement")
        if r:
            return r
        try:
            statut, etat = await run_in_threadpool(lambda: abonnement_core.etat(
                root=racine(), conn_factory=conn_factory, log=journal, **kw()))
            comptes, a_prelever = await run_in_threadpool(decompte)
        except Exception as e:  # noqa: BLE001 — le relais ne lève pas ; la ceinture
            return indisponible(e)
        if statut != 200:
            return _relais_cp(statut, etat, "abonnement", _reglement_relayes)
        return dict(etat, comptes=comptes, a_prelever=a_prelever)

    @app.post("/api/licence/abonnement")
    async def _souscrire(request: Request):
        moi = cc.courant()
        r = refus_reglement(request, "abonnement", en_json=True)
        if r:
            return r
        await corps(request, _CORPS_PUBLIC_MAX)
        if not verrou.acquire(blocking=False):
            return refus(409, "licence : une demande est déjà en cours — à faire : attendre sa "
                              "réponse")

        def souscrire():
            _, n = decompte()
            if n is None:
                return "decompte", None
            statut, page = abonnement_core.souscrire(n, root=racine(), conn_factory=conn_factory,
                                                     log=journal, **kw())
            if statut != 200:
                cc.journaliser(conn_factory, moi, "refus", (
                    "abonnement pour %d utilisateur%s : refusé par le service (%s)"
                    % (n, "s" if n > 1 else "", statut))[:190], **kw())
                return statut, page
            # Le nombre et le montant, jamais l'adresse de paiement.
            personnes = page["personnes"] if page["personnes"] is not None else n
            cc.journaliser(conn_factory, moi, "licence", (
                "abonnement : page de paiement ouverte pour %s utilisateur%s%s" % (
                    personnes, "s" if personnes > 1 else "",
                    " (%s HT par mois)" % _euros(page["montant"])
                    if page["montant"] is not None else ""))[:190], **kw())
            return statut, page

        try:
            statut, page = await run_in_threadpool(souscrire)
        except Exception as e:  # noqa: BLE001
            return indisponible(e)
        finally:
            verrou.release()
        if statut == "decompte":
            return refus(503, "abonnement : le nombre d'utilisateurs n'a pas pu être lu (la base "
                              "ne répond pas) — à faire : réessayer dans un instant ; rien n'a été "
                              "envoyé")
        if statut != 200:
            return _relais_cp(statut, page, "abonnement", _reglement_relayes)
        return page

    @app.post("/api/licence/abonnement/arret")
    async def _arreter_abonnement(request: Request):
        moi = cc.courant()
        r = refus_reglement(request, "abonnement", en_json=True)
        if r:
            return r
        await corps(request, _CORPS_PUBLIC_MAX)
        if not verrou.acquire(blocking=False):
            return refus(409, "licence : une demande est déjà en cours — à faire : attendre sa "
                              "réponse")

        def arreter():
            statut, a = abonnement_core.arreter(root=racine(), conn_factory=conn_factory,
                                                log=journal, **kw())
            if statut != 200:
                cc.journaliser(conn_factory, moi, "refus", (
                    "arrêt de l'abonnement : refusé par le service (%s)" % statut)[:190], **kw())
                return statut, a
            cc.journaliser(conn_factory, moi, "licence", (
                "abonnement : arrêt demandé%s" % (
                    " (au %s)" % a["arret_prevu"] if a.get("arret_prevu") else ""))[:190], **kw())
            return statut, a

        try:
            statut, a = await run_in_threadpool(arreter)
            if statut != 200:
                return _relais_cp(statut, a, "abonnement", _reglement_relayes)
            part = not jour_plein("actualiser")
            return dict(a, **await run_in_threadpool(cle_apres, part))
        except Exception as e:  # noqa: BLE001
            return indisponible(e)
        finally:
            verrou.release()

    @app.get("/api/licence/contribution")
    async def _contribution_etat(request: Request):
        r = refus_reglement(request, "contribution", nature="contribution_lue")
        if r:
            return r
        try:
            statut, etat = await run_in_threadpool(lambda: contribution_core.etat(
                root=racine(), conn_factory=conn_factory, log=journal, **kw()))
        except Exception as e:  # noqa: BLE001 — le relais ne lève pas ; la ceinture
            return indisponible(e)
        if statut != 200:
            return _relais_cp(statut, etat, "contribution", _reglement_relayes)
        return etat

    @app.post("/api/licence/contribution")
    async def _choisir_contribution(request: Request):
        moi = cc.courant()
        r = refus_reglement(request, "contribution", en_json=True)
        if r:
            return r
        body = await corps(request, _CORPS_PUBLIC_MAX)
        try:
            montant = contribution_core.montant_lu(body.get("montant"))
        except ValueError as e:
            return refus(422, "contribution : %s" % e)
        if not verrou.acquire(blocking=False):
            return refus(409, "licence : une demande est déjà en cours — à faire : attendre sa "
                              "réponse")

        def choisir():
            dit = "%s HT par mois" % _euros(montant) if montant else "ne rien verser"
            statut, c = contribution_core.choisir(montant, root=racine(),
                                                  conn_factory=conn_factory, log=journal, **kw())
            if statut != 200:
                cc.journaliser(conn_factory, moi, "refus", ("contribution, %s : %s" % (
                    dit, "aucune réponse du service" if statut == "injoignable"
                    else "refusée par le service (%s)" % statut))[:190], **kw())
                return statut, c
            # Le montant, jamais l'adresse de paiement ; rien n'est dit payé.
            cc.journaliser(conn_factory, moi, "licence", ("contribution, %s : %s" % (dit, {
                "reglee": "enregistrée", "a_payer": "page de paiement ouverte",
                "modifiee": "au prochain prélèvement"}[c["statut"]]))[:190], **kw())
            return statut, c

        try:
            statut, c = await run_in_threadpool(choisir)
            if statut == "injoignable":
                # Le service a pu recevoir le choix, et sa réponse se perdre.
                return refus(502, "contribution : la réponse de Naolytics n'est pas arrivée, et "
                                  "votre choix est peut-être enregistré — à faire : lire ce "
                                  "qu'affiche cette page avant de recommencer")
            if statut != 200:
                return _relais_cp(statut, c, "contribution", _reglement_relayes)
            if c["statut"] != "reglee":
                return c
            part = not jour_plein("actualiser")
            return dict(c, **await run_in_threadpool(cle_apres, part))
        except Exception as e:  # noqa: BLE001
            return indisponible(e)
        finally:
            verrou.release()


def _monter_invitations(app, conn_factory, kw, journal, root, refus_admin, corps,
                        indisponible, connexion_requise):
    """Les invitations du dirigeant (Administration › Invitations), relayées
    au control plane (`parrainage_core`) — sous `/api/`, et fermées par la
    licence comme les autres routes (402) : une instance arrêtée n'invite
    personne.

    - `GET /api/invitations` (superadmin, en session de navigateur, même
      site) : les liens disponibles, les invitations du parrain et leur
      état daté au jour, la chaîne en un seul nombre, et
      `expediteur_propose` — le prénom et le nom du compte (`comptes_core.
      identite`), ou None : le nom que le formulaire propose, lu dans la base
      méta, jamais demandé au control plane ;
    - `POST /api/invitations {"nom", "expediteur"}` (superadmin, en session,
      JSON du même site — 403 explicite) : 201 et le lien, montré une fois —
      sa réponse seule le porte, ni le journal, ni la base. L'invitation dit
      qui l'envoie : `expediteur`, le nom de la personne, que le dirigeant
      corrige au besoin ; le control plane y joint le nom de son entreprise.
      Un nom refusé (`parrainage_core.nom_valide`, `expediteur_valide`, un
      jeu de signes fermé) : 422 qui nomme le champ, rien ne part ;
    - `POST /api/invitations/{ref}/annuler` (superadmin, en session, même
      site) : le lien revient.

    Une clé d'API (`Bearer`) ne fait aucun de ces gestes : 403
    (`_hors_session`).

    Chacune demande au control plane : `_INVITATIONS_PLAFOND` demandes par
    fenêtre, comptées en mémoire ; un refus d'avant (compte, site, saisie)
    ne se compte pas et ne demande rien. Un geste qui écrit à la fois
    (409). Chaque geste se journalise (« invitation ») : le nom de
    l'entreprise invitée, la référence — jamais le nom de l'expéditeur
    (le journal dit déjà QUI, par son compte), ni le lien, ni son code. Un
    control plane muet, désactivé ou qui refuse : `_relais_cp`."""
    from fastapi import Request
    from fastapi.responses import JSONResponse
    from starlette.concurrency import run_in_threadpool

    cc = comptes_core
    verrou = threading.Lock()                 # une émission ou une annulation à la fois
    essais = []

    def refus(statut, message):
        return JSONResponse({"error": message}, status_code=statut)

    def trop():
        """Vrai si la demande dépasse `_INVITATIONS_PLAFOND` ; sinon elle se
        compte. Sur la boucle d'événements : aucune course."""
        nombre, fenetre = _INVITATIONS_PLAFOND
        maintenant = time.monotonic()
        essais[:] = [t for t in essais if maintenant - t < fenetre]
        if len(essais) >= nombre:
            return True
        essais.append(maintenant)
        return False

    def relais(fn):
        return fn(root=_racine_licence(root), conn_factory=conn_factory, log=journal, **kw())

    def garde(request, corps_json=False):
        """Le refus commun aux trois routes, ou None."""
        if not cc.courant():
            return connexion_requise()
        r = refus_admin()
        if r:
            return r
        if _hors_session(request):
            return refus(403, _HORS_SESSION % ("invitations", "Administration › Invitations"))
        if (_refus_du_corps(request) is not None) if corps_json else _d_un_autre_site(request):
            return refus(403, "invitations : elles se gèrent depuis le cockpit (%smême site) — à "
                              "faire : ouvrir Administration › Invitations"
                         % ("JSON, " if corps_json else ""))
        return None

    plafond = ("invitations : trop de demandes — à faire : réessayer dans quelques minutes")

    @app.get("/api/invitations")
    async def _invitations(request: Request):
        r = garde(request)
        if r:
            return r
        if trop():
            return refus(429, plafond)
        moi = cc.courant()

        def lister():
            statut, c = relais(parrainage_core.lister)
            if statut == 200:
                # Le nom que le formulaire propose : celui du compte, tel
                # qu'il l'a posé (prénom, puis nom) — corrigeable, et jugé à
                # l'envoi.
                try:
                    ident = cc.identite(conn_factory, moi["id"], **kw())
                except Exception:  # noqa: BLE001 — une commodité : sans elle, un champ vide
                    ident = {}
                propose = " ".join(str(v).strip() for v in (ident.get("prenom"),
                                                             ident.get("nom"))
                                   if isinstance(v, str) and v.strip())
                c = dict(c, expediteur_propose=propose or None)
            return statut, c

        try:
            statut, c = await run_in_threadpool(lister)
        except Exception as e:  # noqa: BLE001 — le relais ne lève pas ; la ceinture
            return indisponible(e)
        return c if statut == 200 else _relais_cp(statut, c, "invitations")

    @app.post("/api/invitations")
    async def _inviter(request: Request):
        r = garde(request, corps_json=True)
        if r:
            return r
        body = await corps(request, _CORPS_PUBLIC_MAX)
        try:
            nom = parrainage_core.nom_valide(body.get("nom"))
            expediteur = parrainage_core.expediteur_valide(body.get("expediteur"))
        except ValueError as e:
            return refus(422, "invitations : %s" % e)
        if trop():
            return refus(429, plafond)
        if not verrou.acquire(blocking=False):
            return refus(409, "invitations : une demande est déjà en cours — à faire : attendre sa "
                              "réponse")
        moi = cc.courant()

        def inviter():
            statut, c = relais(lambda **k: parrainage_core.inviter(nom, expediteur, **k))
            if statut == 201:
                cc.journaliser(conn_factory, moi, "invitation", (
                    "invitation créée pour « %s » (%s)" % (nom, (c.get("ref") or "?")[:12]))
                    [:190], **kw())
            else:
                cc.journaliser(conn_factory, moi, "refus", (
                    "invitation pour « %s » : refusée par Naolytics (%s)" % (nom, statut))[:190],
                    **kw())
            return statut, c

        try:
            statut, c = await run_in_threadpool(inviter)
        except Exception as e:  # noqa: BLE001
            return indisponible(e)
        finally:
            verrou.release()
        if statut == 201:
            return JSONResponse(c, status_code=201)
        return _relais_cp(statut, c, "invitations")

    @app.post("/api/invitations/{ref}/annuler")
    async def _annuler(ref: str, request: Request):
        r = garde(request)
        if r:
            return r
        if not parrainage_core.ref_valide(ref):
            return refus(404, "invitations : invitation inconnue")
        if trop():
            return refus(429, plafond)
        if not verrou.acquire(blocking=False):
            return refus(409, "invitations : une demande est déjà en cours — à faire : attendre sa "
                              "réponse")
        moi = cc.courant()

        def annuler():
            statut, c = relais(lambda **k: parrainage_core.annuler(ref, **k))
            cc.journaliser(conn_factory, moi, "invitation" if statut == 200 else "refus", (
                "invitation %s annulée" % ref[:12] if statut == 200 else
                "annulation de l'invitation %s : refusée par Naolytics (%s)" % (ref[:12], statut))
                [:190], **kw())
            return statut, c

        try:
            statut, c = await run_in_threadpool(annuler)
        except Exception as e:  # noqa: BLE001
            return indisponible(e)
        finally:
            verrou.release()
        if statut == 200:
            return c
        return _relais_cp(statut, c, "invitations", relayes=_CP_RELAYES + (404,))


# `GET /api/profils` hors du poste : les sources (l'univers du badge) ne se
# servent qu'où un geste peut s'en servir.
SOURCES_HORS_POSTE = ("elles ne s'affichent que dans le cockpit de l'ordinateur de l'installation, "
                      "là où un profil se crée et se modifie")


def _monter_meta(
        app, *, _calibration, _cartes, _demo, _icones, _kpis_sql_meta, _licence,
        _optionnel, _sante, _tableaux_meta, au_mieux, cfg, comptes_kw, conn_factory, get_ctx,
        journal, racine, rapports_lisibles, root, visibilite, visibles):
    """`GET /api/meta` : ce que le front lit au chargement — les onglets et les KPI que le
    lecteur voit, son compte, les cartes locales (leurs scripts et feuilles), les vues, la
    licence, la calibration, la santé."""
    def _vues_eteintes(vues):
        """Les vues du châssis, moins celles que `.doctrine.json` éteint
        (`vues`, un `false` JSON). Éteindre retire de la navigation ; ce
        n'est pas une garde : les routes répondent toujours (le MCP et
        l'agent lisent la doctrine). Un fichier illisible n'éteint rien."""
        eteintes = au_mieux(".doctrine.json",
                            lambda: db_core.reglages(racine()).get("vues") or {}, {})
        return {k: bool(v) and eteintes.get(k) is not False for k, v in vues.items()}

    def _onglet_meta(t):
        """Un onglet de `/api/meta` : sa clé, son libellé, sa note — et sa
        question propre (`TABS` à trois éléments, `registry_core.
        question_d_onglet`) seulement quand il en déclare une : un onglet
        sans elle rend exactement ce qu'il rendait."""
        onglet = {"key": t[0], "label": t[1], "note": (cfg.get("tab_notes") or {}).get(t[0])}
        question = registry_core.question_d_onglet(t)
        if question:
            onglet["question"] = question
        return onglet

    @app.get("/api/meta")
    def _meta():
        vus, masques, sans_sources, erreur = visibles()
        onglets_vus = {k.get("tab") for k in vus}
        compte = comptes_core.courant()
        declarations = registry_core.declarations_meta(
            cfg.get("portes", ()), cfg.get("outils", ()),
            cfg.get("variantes", ()), cfg.get("couloirs"))
        # Une bande attendue ou une variante sur une clé masquée trahirait le KPI.
        cles_vues = {k["key"] for k in vus}
        declarations["couloirs"] = {c: v for c, v in declarations["couloirs"].items()
                                    if c in cles_vues}
        declarations["variantes"] = registry_core.variantes_vues(
            declarations["variantes"], cles_vues)
        # Une porte ou un outil nomme ses onglets : bornés aux onglets vus, et
        # une entrée sans onglet vu n'est pas servie (`registry_core.bornees`).
        for famille in ("portes", "outils"):
            declarations[famille] = registry_core.bornees(declarations[famille], onglets_vus)
        # « Mon compte », « Demandes », l'administration et « Données » : servies
        # d'après le compte, jamais éteintes — ni par `.doctrine.json`, ni par
        # `meta_extra`. « Données » : qui fait évoluer la BI, et un superadmin.
        superadmin = bool((compte or {}).get("superadmin"))
        tient_la_bi = au_mieux("le responsable de la BI (base méta)", lambda: (
            comptes_core.tient_la_bi(conn_factory, compte, **comptes_kw())), False)
        pages_du_compte = {"compte": bool(compte), "demandes": bool(compte),
                           "admin": superadmin, "donnees": superadmin or tient_la_bi}
        # La licence : le verdict du juge, une fois par requête — servi même
        # quand elle bloque (`/api/meta` reste complète : c'est elle qui dit
        # l'arrêt), et reposé APRÈS `meta_extra`, plus bas. Tel que ce compte
        # le lit : un prélèvement en échec ne se dit qu'à un superadmin.
        licence = licence_core.pour_le_compte(_licence(),
                                              bool((compte or {}).get("superadmin")))
        m = {
            # Un onglet dont aucune carte n'est visible disparaît : une
            # entrée vide n'est pas une information.
            "tabs": [_onglet_meta(t) for t in cfg.get("tabs", ()) if t[0] in onglets_vus],
            "visibilite": {"profil": compte["profil"] if compte else None,
                           "masques": len(masques), "sans_sources": len(sans_sources),
                           "erreur": erreur},
            **declarations,
            "ctx": get_ctx(),
            # Le badge de l'instance (l'utilisateur SQL qui calcule, ses
            # incohérences) : une information de mainteneur — les
            # superadmins la voient ; il n'identifie personne.
            "badge": _optionnel("badge") if (compte or {}).get("superadmin") else {},
            # Le compte connecté : le front en fait le menu, et sait qu'il
            # peut se déconnecter. Présenté : `prenom`, `nom`,
            # `nom_affiche`, `profil_label` — l'identité lue à part, jamais
            # dans `resoudre()`.
            "compte": _compte_presente(conn_factory, compte, comptes_kw(), root, journal),
            "syncs": _optionnel("syncs"),
            "sante": _sante(),
            # Les modules en erreur nomment des clés : une information de
            # mainteneur — les superadmins la voient.
            "load_errors": (cfg.get("load_errors", [])
                            if (compte or {}).get("superadmin") else []),
            "licence": licence,
            "calibration": _calibration(),
            # Le front n'a pas à sonder une route pour savoir si elle existe.
            "rapports": _voisin("conformite_core") is not None and rapports_lisibles(),
            "cartes": _cartes(),
            "kpis": [
                dict({c: k.get(c) for c in ("key", "tab", "title", "type",
                                            "description", "order", "section",
                                            "subtab")},
                     explique=bool(k.get("explication")),
                     # Comment la carte suit la période : "serveur",
                     # "mensuel" ou None — le front pose le bouton de la
                     # période sur un onglet qui en a une.
                     periode=periode_core.mode(k),
                     # La largeur déclarée (3, 4, 6, 8 ou 12, validée par le
                     # registre) ; None : celle de son type (core.js,
                     # largeurCarte).
                     largeur=k.get("largeur") if k.get("largeur") in registry_core.LARGEURS
                     else None)
                for k in vus
            ],
            # Le calendrier du sélecteur de période — ses raccourcis et leurs
            # bornes, calculés ici pour que le navigateur et le serveur aient
            # les mêmes, au mois près. Illisible (un contexte sans mois) :
            # None, dit au journal ; une instance qui pose encore `periodes`
            # dans `meta_extra` l'écrase.
            "periodes": au_mieux("la période", lambda: periode_core.pour_meta(get_ctx(), racine()),
                                 None),
            # Les KPI en SQL que le lecteur lit (ses privés compris), par
            # titre : proposés, signés, sans onglet ; `validation` dit ceux
            # que le responsable de la BI a validés. Le front les cherche
            # après `kpis` (`kpiParCle`).
            **_kpis_sql_meta(),
            # Ce compte fait évoluer la BI : le panneau d'un KPI en SQL lui
            # offre « Valider ce chiffre » ; la route rejuge ce droit.
            "tient_la_bi": tient_la_bi,
            # Combien de demandes attendent ce compte : à décider, à préciser,
            # ou une réponse qu'il n'a pas lue. Le menu le dit.
            "demandes": au_mieux("les demandes (base méta)", lambda: compteur_des_demandes(
                conn_factory, compte, visibilite, **comptes_kw()), 0) if compte else 0,
            # Les tableaux que le compte lit (`{"id", "titre", "portee"}`) et
            # les cartes de son « Mon espace » qu'il voit — après les KPI en
            # SQL : leurs preuves, faites, se relisent dans la garde.
            **_tableaux_meta(),
            # La démonstration : chaque chiffre est inventé, et le front le
            # marque ; la santé d'une base inventée ne se signale pas.
            "demo": _demo(),
            # Le premier tableau officiel : sa date pose la carte des
            # invitations. Aux superadmins seuls, d'une lecture de la base
            # méta — jamais le control plane, que `/api/meta` ne joint pas.
            **({"invitations": {"premier_tableau_le": au_mieux(
                "le premier tableau officiel (base méta)", lambda: tableaux_core.premier_officiel(
                    conn_factory, **comptes_kw()), None)}} if superadmin else {}),
            # Le MCP monté ici (le pont `app.state.doctrine_mcp`) et son
            # adresse : « Mon compte » en fait l'URL à coller dans Claude.
            "mcp": {"monte": moteur_mcp(app) is not None, "chemin": "/mcp"},
            # L'horloge de ce serveur : les heures qu'il écrit — les
            # jetons, le journal des accès, les comptes, le MCP — sont son
            # heure murale, sans fuseau ; le front les dit à l'heure du
            # lecteur quand son écart à UTC est fixe (`horloge_serveur`).
            "horloge": horloge_serveur(),
            # Les pages que le châssis rend lui-même, sous des clés réservées.
            # « Règles et cap » vaut pour toute instance ; « Mon espace », pour
            # tout compte connecté — même vide : le geste d'épingler y mène, et
            # le menu ne le montre qu'une fois qu'il porte une carte (core.js).
            # Une instance en éteint par `.doctrine.json` (`vues`, un
            # `false`) : jamais n'en allume.
            # « Mon compte » (`compte`) et « Demandes » (`demandes`, dans le
            # menu) pour tout compte connecté, l'administration (`admin`)
            # pour un superadmin, et « Données » (`donnees`) pour qui fait
            # évoluer la BI : le menu du compte les ouvre — aucune ne
            # s'éteint (`.doctrine.json` ne connaît pas leurs clés, et elles
            # sont reposées après `meta_extra`, plus bas). Ce n'est
            # pas une garde : leurs routes refusent elles-mêmes un compte
            # qui n'y a pas droit (403).
            "vues": _vues_eteintes({"doctrine": True, "espace": bool(compte),
                                    **pages_du_compte}),
            # Le pictogramme de chaque entrée du menu (core.js, ICONES_NAV) :
            # les onglets servis ci-dessus et les portes.
            "icones": _icones(
                {t[0] for t in cfg.get("tabs", ()) if t[0] in onglets_vus}
                | {p.get("key") for p in declarations.get("portes") or () if isinstance(p, dict)}),
            # En dernier : une instance qui posait elle-même `demo` garde la main.
            **_optionnel("meta_extra"),
        }
        # … sauf sur les pages du compte. Une instance qui pose ses `vues`
        # par `meta_extra` remplace le dictionnaire ENTIER : sans ces clés,
        # le menu proposerait « Mon compte », « Comptes », « Profils »,
        # « MCP » et « Journal » sans qu'aucune page ne s'ouvre — plus de
        # mot de passe à changer, plus de clé d'API, plus de compte à
        # inviter, plus de demande à envoyer. Elles sont donc reposées
        # APRÈS la fusion : le reste de ses `vues` garde le dernier mot.
        vues = m.get("vues")
        m["vues"] = dict(vues if isinstance(vues, dict) else {}, **pages_du_compte)
        # La licence aussi : une instance ne masque pas l'état de la sienne —
        # un `meta_extra` qui poserait `licence` ferait dire « valide » à un
        # cockpit arrêté, et le front n'afficherait plus l'écran qui en sort.
        m["licence"] = licence
        # Le message brut d'une synchronisation en échec peut nommer un
        # serveur ou un utilisateur SQL : seuls les superadmins le lisent,
        # même quand `meta_extra` pose `sante`.
        if not superadmin and isinstance(m.get("sante"), dict):
            m["sante"] = {c: v for c, v in m["sante"].items() if c != "last_error"}
        return m


def _monter_kpi(
        app, *, _demo, _juger_kpi_sql, au_mieux, bornes_sql, cache, cfg, dire_kpi_sql, get_ctx,
        journal, journaliser, juger, kpi_par_cle, ouvrir_profil, racine):
    """`GET /api/kpi/{key}` : la valeur d'une carte, sous les droits du lecteur."""
    from fastapi.responses import JSONResponse

    # « Recalculer » une carte (`?refresh=1`) est ouvert à tous : chaque
    # recalcul interroge l'entrepôt sous le badge, et une boucle de requêtes
    # le ferait tourner sans fin. Il ne recalcule donc que si la valeur en
    # cache a au moins `refresh_carte_delai_s` secondes (30) — sinon il sert
    # le cache, sous la même forme —, et une seule fois à la fois par carte
    # dans ce processus : pendant qu'un recalcul tourne, les autres
    # « Recalculer » de la même carte servent le cache. Une carte jamais
    # calculée se calcule, comme sans `refresh`.
    delai_carte = int(cfg.get("refresh_carte_delai_s", 30))
    recalculs = set()
    verrou_recalculs = threading.Lock()

    def _age_s(valeur):
        """L'âge, en secondes, d'une valeur du cache (`computed_at`), ou None
        s'il ne se lit pas."""
        quand = (valeur or {}).get("computed_at")
        try:
            if not isinstance(quand, datetime):
                quand = datetime.strptime(str(quand).replace("T", " ")[:19], "%Y-%m-%d %H:%M:%S")
            return (datetime.now() - quand).total_seconds()
        except (TypeError, ValueError):
            return None

    def _a_recalculer(valeur):
        """Un âge illisible, ou négatif — l'horloge d'un autre conteneur en
        avance —, recalcule : la valeur écrite alors porte l'heure de CE
        serveur, et le délai joue dès la suivante."""
        age = _age_s(valeur)
        return age is None or age < 0 or age >= delai_carte

    # Une valeur PÉRIMÉE (`cache_core.perime` : un autre code l'a calculée —
    # le module de la carte retouché, une autre version du core) ne se
    # recalcule pas dans la requête du lecteur : après une descente, TOUTES
    # les cartes le sont, et chaque lecteur attendrait chacune de ses cartes,
    # au risque du délai de la passerelle. Elle se SERT telle quelle, marquée
    # `perime` (et `calcul_en_cours` quand un recalcul tourne), et se
    # recalcule en arrière-plan — dans les bornes `PERIME_*`
    # (`_recalcul_de_fond`). Un recalcul en échec n'écrase pas la bonne
    # valeur d'avant (`compute_and_store(…, garder=…)`) : elle reste servie,
    # l'échec se dit au journal, une fois.
    #
    # Seulement là où la base méta n'est pas celle d'un autre : sur la
    # plateforme (`PORT`) ou en démonstration. Sur le poste d'une instance
    # réelle, la base méta EST celle du déploiement : le recalcul de fond y
    # rangerait le chiffre du code en cours d'écriture, que la production et
    # le MCP serviraient. Là, la valeur se sert marquée `perime` (le voyant
    # du poste et « Recalculer » la remettent à jour, explicitement). Jamais
    # quand `.doctrine.json` l'éteint (`recalcul_de_fond` : quand le web n'a
    # pas la mémoire du pré-calcul). Et un recalcul commencé avant qu'un
    # autre processus range la carte ne remplace pas ce rangement (`garder`,
    # cache_core.compute_and_store).
    perimes_tentes = {}                 # (clé, code attendu) → instant du dernier recalcul
    perimes_dits = set()
    places_perimes = threading.BoundedSemaphore(PERIME_RECALCULS_MAX)

    def _recalcul_auto():
        if not (os.environ.get("PORT") or _demo()):
            return False
        # Un fichier illisible n'éteint rien : le recalcul reste borné.
        return au_mieux(".doctrine.json",
                        lambda: db_core.reglages(racine()).get("recalcul_de_fond") is not False,
                        True)

    def _assez_leger(ancienne):
        """Le dernier calcul rangé de la carte a-t-il duré au plus
        `PERIME_DUREE_MAX_MS` ? Une durée illisible : non — un poids
        inconnu ne se recalcule pas dans le conteneur web."""
        duree = (ancienne or {}).get("duration_ms")
        if isinstance(duree, bool):
            return False
        try:
            return 0 <= float(duree) <= PERIME_DUREE_MAX_MS
        except (TypeError, ValueError):
            return False

    def _ranger(k, ctx, ancienne):
        """`cache.compute_and_store`, en gardant `ancienne` si le calcul lève —
        quand le cache de l'instance sait le faire (`garder`, cache_core) ;
        un cache sans `garder` range l'erreur."""
        f = cache.compute_and_store
        try:
            sait = "garder" in inspect.signature(f).parameters
        except (TypeError, ValueError):
            sait = False
        return f(k, ctx, garder=ancienne) if sait else f(k, ctx)

    def _recalcul_de_fond(k, ancienne):
        """Lance le recalcul d'une valeur périmée dans un fil à part → vrai
        si un recalcul de cette carte TOURNE (lancé ici, ou déjà en cours) ;
        faux s'il vient d'être tenté pour ce code, si les places sont prises
        (`PERIME_RECALCULS_MAX`), si la carte est lourde (`_assez_leger`),
        ou si ce serveur ne recalcule pas de lui-même (`_recalcul_auto` : le
        poste d'une instance réelle, `recalcul_de_fond` éteint)."""
        key = k["key"]
        if not _recalcul_auto() or not _assez_leger(ancienne):
            return False
        try:
            attendu = cache_core.code_de(k)
        except Exception:  # noqa: BLE001 — le code ne se calcule pas : la clé seule
            attendu = None
        maintenant = time.monotonic()
        with verrou_recalculs:
            if key in recalculs:
                return True
            vu = perimes_tentes.get((key, attendu))
            if vu is not None and 0 <= maintenant - vu < PERIME_RECALCUL_S:
                return False
            # Sans place, rien ne se note : la lecture suivante retentera.
            if not places_perimes.acquire(blocking=False):
                return False
            if len(perimes_tentes) >= PERIODE_MEMO_MAX:
                perimes_tentes.clear()
            perimes_tentes[(key, attendu)] = maintenant
            recalculs.add(key)

        def tourner():
            try:
                res = _ranger(k, get_ctx(), ancienne)
                if isinstance(res, dict) and res.get("garde") \
                        and (key, attendu) not in perimes_dits:
                    perimes_dits.add((key, attendu))
                    journal("cache : recalcul de %s en échec — la valeur d'avant reste servie "
                            "(%s)" % (key, str(res.get("error"))[:300]))
            except Exception as e:  # noqa: BLE001 — un fil de fond ne tombe pas en silence
                journal("cache : recalcul de %s en échec — %s"
                        % (key, cache_core.pour_le_journal(e)))
            finally:
                with verrou_recalculs:
                    recalculs.discard(key)
                places_perimes.release()
        try:
            threading.Thread(target=tourner, name="recalcul-%s" % key, daemon=True).start()
        except Exception:  # noqa: BLE001 — pas de fil : la place et la carte se rendent
            with verrou_recalculs:
                recalculs.discard(key)
            places_perimes.release()
            return False
        return True

    def _recalculer(k, utile=None):
        """Recalcule `k`, sauf si un recalcul de la même carte tourne déjà ici
        → vrai s'il a tourné. `utile()` (facultatif), rejugé une fois le tour
        pris : faux, un calcul qui vient de finir a rangé ce qu'il fallait, et
        rien ne se recalcule (vrai quand même : la valeur est au cache)."""
        with verrou_recalculs:
            if k["key"] in recalculs:
                return False
            recalculs.add(k["key"])
        try:
            if utile is None or utile():
                cache.compute_and_store(k, get_ctx())
        finally:
            with verrou_recalculs:
                recalculs.discard(k["key"])
        return True

    def _a_recalculer_sql(valeur):
        """« Recalculer » un KPI en SQL : au plus une fois par
        `kpi_sql_core.REFROIDISSEMENT_S` secondes (60) et par clé — son
        calcul interroge l'entrepôt sous le profil de son auteur, pour
        quiconque le lit."""
        age = _age_s(valeur)
        return age is None or age < 0 or age >= kpi_sql_core.REFROIDISSEMENT_S

    def _kpi_sql(key, refresh):
        """`GET /api/kpi/sql_<cle>` — une clé qui n'est pas celle d'un module
        — dans cet ordre :

        - LE jugement de la clé (`_juger_kpi_sql`, celui de son historique,
          de ses notes et de sa provenance aussi) : 404 « KPI inconnu »
          (inconnue, retirée, le privé d'un autre), 403 hors du profil, 503
          (base muette ; preuve impossible — la classe seule au client) ;
        - la valeur du cache si elle se sert (`valeur_servable` : la même
          définition, moins de six heures, calculée après la version
          courante ; une erreur de moins d'une minute), sinon le calcul sous
          le profil de l'AUTEUR (`calcul_kpi_sql`), rangé par le cache — UN
          seul à la fois par clé dans ce processus (`_recalculer`) : pendant
          qu'il tourne, les autres lecteurs reçoivent la dernière valeur de
          cette définition avec son âge (`computed_at`, et
          `"calcul_en_cours": true` — `derniere_valeur`), ou 503 « calcul en
          cours — réessaie dans un instant » s'il n'y en a aucune ;
          `?refresh=1` recalcule au plus une fois par minute et par clé.
          Le calcul fini, le cache relu ne se sert que s'il porte ce calcul
          pour CETTE définition (`servable_apres_calcul`) — sinon 503
          « calcul en cours », jamais la valeur d'une autre requête.

        Rendue dans la forme d'une carte — `{"key", …la valeur du cache}` —,
        avec `truncated` quand la charge le porte (au-delà de
        `kpi_sql_core.MAX_LIGNES` lignes), et journalisée (`kpi`). Toute
        réponse jugée — la valeur, l'erreur rangée, le 503 « calcul en
        cours » — porte `empreinte`, la VERSION de la définition en vigueur :
        juste après une réécriture, aucune valeur de la nouvelle requête
        n'existe encore, et c'est elle qui fait oublier au navigateur les
        périodes lues sous l'ancienne.

        Un KPI qui SUIT LA PÉRIODE (`:debut` et `:fin`) se calcule et se
        garde sur ses bornes CANONIQUES (`bornes_sql` : le raccourci par
        défaut) : sa valeur rangée ne se sert que pour ces bornes-là — le
        mois qui tourne, ou un autre défaut déclaré, la recalcule. Une autre
        période se demande à `/api/periode/kpi/sql_<cle>`."""
        defn, refus = _juger_kpi_sql(key)
        if refus is not None:
            return JSONResponse({"error": refus[1]}, status_code=refus[0])
        k = kpi_sql_core.kpi_dict(defn)
        k["compute"] = calcul_kpi_sql(defn, ouvrir_profil,
                                      dire=lambda e: dire_kpi_sql("calcul de %s en échec" % key, e),
                                      bornes=bornes_sql)
        canon = list(bornes_sql()) if kpi_sql_core.periodique(defn) else None
        version = kpi_sql_core._empreinte_de(defn)

        def servable(entree):
            if not valeur_servable(entree, defn):
                return False
            data = (entree or {}).get("data")
            return canon is None or not isinstance(data, dict) or data.get("bornes") == canon

        def calcul_en_cours():
            return JSONResponse({"error": CALCUL_EN_COURS, "empreinte": version}, status_code=503)

        cached = cache.get(key)
        derniere = False
        if not servable(cached):
            if _recalculer(k, utile=lambda: not servable(cache.get(key))):
                cached = cache.get(key)
                if not servable_apres_calcul(cached, defn):
                    return calcul_en_cours()
            elif derniere_valeur(cached, defn):
                derniere = True             # la dernière valeur, avec son âge
            else:
                return calcul_en_cours()
        elif refresh and _a_recalculer_sql(cached) and _recalculer(k):
            cached = cache.get(key)
            if not servable_apres_calcul(cached, defn):
                return calcul_en_cours()
        journaliser("kpi", key)
        out = {"key": key, **(cached or {})}
        if isinstance(out.get("data"), dict) and out["data"].get("truncated"):
            out["truncated"] = True
        if derniere:
            out["calcul_en_cours"] = True
        out["empreinte"] = version
        return out

    @app.get("/api/kpi/{key}")
    def _kpi(key: str, refresh: int = 0):
        k = kpi_par_cle.get(key)
        if not k and kpi_sql_core.cle_de(key) is not None:
            return _kpi_sql(key, refresh)
        if not k:
            return JSONResponse({"error": "KPI inconnu"}, status_code=404)
        refus, _ = juger(key, "valeur")
        if refus is not None:
            return JSONResponse({"error": refus[1]}, status_code=refus[0])
        cached = cache.get(key)
        en_cours = perimee = False
        if cached is None:
            cache.compute_and_store(k, get_ctx())
            cached = cache.get(key)
        elif refresh and (_a_recalculer(cached) or cache_core.perime(cached, k)) \
                and _recalculer(k):
            # « Recalculer », demandé : le lecteur attend son calcul — une
            # valeur périmée comprise, quel que soit son âge (c'est le remède
            # du poste, qui ne la recalcule pas de lui-même ; une fois
            # recalculée, elle n'est plus périmée).
            cached = cache.get(key) or cached
        elif cache_core.perime(cached, k):
            # Un autre code l'a calculée : servie telle quelle, marquée
            # `perime`, recalculée en arrière-plan quand ce serveur le fait
            # (`_recalcul_de_fond`) — jamais dans cette requête.
            perimee = True
            en_cours = _recalcul_de_fond(k, cached)
        journaliser("kpi", key)
        out = {"key": key, **(cached or {})}
        if perimee:
            out["perime"] = True
        if en_cours:
            out["calcul_en_cours"] = True
        return out
    return delai_carte


def _monter_periode(
        app, *, _juger_kpi_sql, cache, delai_carte, dire_kpi_sql, get_ctx, journal, journaliser,
        juger, kpi_par_cle, ouvrir_profil):
    """`GET /api/periode/kpi/{key}` : une carte qui suit la période, pour des bornes."""
    from fastapi.responses import JSONResponse

    # Les raccourcis du sélecteur sont déjà dans la carte (ses `variantes`,
    # calculées avec la valeur canonique et rangées par le cache) ;
    # « Choisir les mois », ou une carte lourde qui ne précalcule rien
    # (`raccourcis=False`), passe ici. La carte se juge comme sa valeur
    # (`juger`) : sous un compte, le profil prouve ses SOURCES — une carte
    # SANS sources aussi, qui ne se sert qu'au profil qui couvre le badge.
    # Le calcul se fait sous le badge, comme celui du cache : borné en
    # longueur (`periode_core.MAX_MOIS`) et dans la fenêtre lisible
    # (`periode_core.fenetre` : dix ans en arrière, deux ans devant), un seul
    # calcul identique à la fois, `PERIODE_CALCULS_MAX` calculs de période en
    # même temps dans ce processus et `PERIODE_CALCULS_PAR_COMPTE` pour un
    # même compte — sans place, 503 « calcul en cours » AUSSITÔT, jamais un
    # fil parqué (le navigateur redemande) —, et chaque résultat gardé
    # `PERIODE_TTL_S` secondes par (carte, bornes, jour de données, code) —
    # `?refresh=1` le recalcule s'il a plus de `refresh_carte_delai_s`
    # secondes, le recalcul complet les oublie tous.
    # Un KPI EN SQL qui suit la période (`:debut` et `:fin`) passe ici pour
    # TOUTE période autre que ses bornes canoniques (il ne précalcule rien) :
    # jugé comme sa valeur (`_juger_kpi_sql` : la preuve du lecteur),
    # calculé sous le profil de son AUTEUR, sous les mêmes bornes et les
    # mêmes gardes, gardé par (définition, bornes).
    periodes_lues = {}                      # (clé, d, f, cutoff, code) → (instant, réponse)
    verrou_periodes = threading.Lock()
    calculs_identiques = {}                 # (clé, d, f, cutoff, code) → verrou du mono-vol
    calculs_periode = threading.BoundedSemaphore(PERIODE_CALCULS_MAX)
    en_vol_par_compte = {}                  # compte (ou "badge") → calculs de période en cours
    periodes_en_echec = set()

    memo_octets = {"n": 0}
    calculs_recents = {}                    # compte → instants de ses calculs neufs (une minute)
    debit_dit = {}

    def _periode_lue(cle, age_max=PERIODE_TTL_S):
        with verrou_periodes:
            garde = periodes_lues.get(cle)
        if garde and 0 <= time.monotonic() - garde[0] < age_max:
            return garde[1]
        return None

    def _ranger_periode(cle, reponse):
        try:
            taille = len(json.dumps(reponse, default=str, ensure_ascii=False).encode("utf-8"))
        except (TypeError, ValueError):
            taille = PERIODE_MEMO_OCTETS + 1
        if taille > PERIODE_MEMO_OCTETS:
            return                          # servie, pas gardée : une charge démesurée
        with verrou_periodes:
            ancienne = periodes_lues.pop(cle, None)
            if ancienne:
                memo_octets["n"] -= ancienne[2]
            # Les plus anciennes s'en vont : la mémoire reste bornée, en
            # nombre et en octets, quelles que soient les bornes demandées.
            while periodes_lues and (len(periodes_lues) >= PERIODE_MEMO_MAX
                                     or memo_octets["n"] + taille > PERIODE_MEMO_OCTETS_TOTAL):
                partie = periodes_lues.pop(min(periodes_lues, key=lambda c: periodes_lues[c][0]))
                memo_octets["n"] -= partie[2]
            periodes_lues[cle] = (time.monotonic(), reponse, taille)
            memo_octets["n"] += taille

    def _debit(qui):
        """Vrai si `qui` peut lancer un calcul de période neuf — au plus
        `PERIODE_CALCULS_MINUTE` par minute glissante. Au-delà, le compte se
        dit une fois par minute au journal du serveur."""
        maintenant = time.monotonic()
        with verrou_periodes:
            vus = [t for t in calculs_recents.get(qui, ()) if 0 <= maintenant - t < 60]
            if len(vus) >= PERIODE_CALCULS_MINUTE:
                calculs_recents[qui] = vus
                dit = debit_dit.get(qui)
                dire = dit is None or maintenant - dit >= 60
                if dire:
                    debit_dit[qui] = maintenant
            else:
                calculs_recents[qui] = vus + [maintenant]
                dire = None
            if len(calculs_recents) > PERIODE_MEMO_MAX:
                for q in [q for q, ts in calculs_recents.items()
                          if not ts or maintenant - ts[-1] >= 60]:
                    calculs_recents.pop(q, None)
                    debit_dit.pop(q, None)
        if dire:
            journal("période : %s atteint %d calculs de période par minute — les suivants "
                    "reçoivent 429 une minute" % (qui, PERIODE_CALCULS_MINUTE))
        return dire is None

    def _trop():
        return JSONResponse({"error": "trop de périodes calculées en une minute pour ce compte — "
                                      "à faire : réessayez dans une minute, ou choisissez un "
                                      "raccourci (déjà calculé)"},
                            status_code=429, headers={"Retry-After": "60"})

    def _oublier_periodes():
        with verrou_periodes:
            periodes_lues.clear()
            memo_octets["n"] = 0

    def _verrou_identique(cle):
        with verrou_periodes:
            if len(calculs_identiques) >= PERIODE_MEMO_MAX:
                # Seuls les verrous libres s'oublient : un calcul en cours
                # garde le sien, un second identique ne part pas à côté.
                for c in [c for c, v in calculs_identiques.items() if not v.locked()]:
                    del calculs_identiques[c]
            return calculs_identiques.setdefault(cle, threading.Lock())

    def _prendre_place(qui):
        with verrou_periodes:
            n = en_vol_par_compte.get(qui, 0)
            if n >= PERIODE_CALCULS_PAR_COMPTE:
                return False
            en_vol_par_compte[qui] = n + 1
            return True

    def _rendre_place(qui):
        with verrou_periodes:
            n = en_vol_par_compte.get(qui, 1) - 1
            if n > 0:
                en_vol_par_compte[qui] = n
            else:
                en_vol_par_compte.pop(qui, None)

    def _en_cours():
        return JSONResponse({"error": CALCUL_EN_COURS}, status_code=503,
                            headers={"Retry-After": str(PERIODE_REESSAI_S)})

    def _qui_calcule():
        """Le compte qui demande une période (« compte:<id> »), ou « badge »."""
        compte = comptes_core.courant()
        qui = (compte or {}).get("id") if isinstance(compte, dict) else None
        return "compte:%s" % qui if qui is not None else "badge"

    def _periode_gardee(cle, age_max, calculer, key, debut, fin):
        """UN calcul de période sous les gardes de la route — le même calcul
        identique une fois (sinon 503 aussitôt), `PERIODE_CALCULS_PAR_COMPTE`
        places par compte et `PERIODE_CALCULS_MAX` en tout (sinon 503
        aussitôt), le débit (429) —, rangé au mémo sous `cle`. `calculer()`
        → la charge (elle ne lève pas : elle dit son échec). → (la réponse,
        None), ou (None, le refus)."""
        identique = _verrou_identique(cle)
        if not identique.acquire(blocking=False):
            return None, _en_cours()        # le même calcul tourne : son résultat sera gardé
        qui = _qui_calcule()
        place = False
        try:
            # Un calcul identique vient peut-être de finir : son résultat sert.
            reponse = _periode_lue(cle, age_max)
            if reponse is None:
                place = _prendre_place(qui)
                if not place:
                    return None, _en_cours()
                if not calculs_periode.acquire(blocking=False):
                    return None, _en_cours()
                try:
                    if not _debit(qui):
                        return None, _trop()
                    t0 = time.monotonic()
                    data = calculer()
                    reponse = {"key": key, "data": data, "bornes": [debut, fin],
                               "computed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                               "duration_ms": int((time.monotonic() - t0) * 1000)}
                finally:
                    calculs_periode.release()
                _ranger_periode(cle, reponse)
        finally:
            if place:
                _rendre_place(qui)
            identique.release()
        return reponse, None

    def _bornes_de_periode(debut, fin, ctx):
        """→ ((début, fin), None) — deux mois AAAA-MM, `periode_core.MAX_MOIS`
        au plus, dans la fenêtre lisible de `ctx` (`periode_core.fenetre`) —,
        ou (None, le refus 400). Les mêmes bornes pour un module et un KPI en
        SQL."""
        try:
            limites = periode_core.fenetre(ctx)
        except ValueError:
            limites = None                  # un contexte sans mois : le calcul le dira
        try:
            return periode_core.valider_bornes(debut, fin, limites), None
        except ValueError as e:
            return None, JSONResponse({"error": str(e)}, status_code=400)

    def _kpi_sql_periode(key, debut, fin, refresh):
        """`GET /api/periode/kpi/sql_<cle>` — un KPI EN SQL qui suit la
        période (sa requête porte `:debut` et `:fin`), pour ces bornes :

        - LE jugement de sa valeur (`_juger_kpi_sql`) : 404 « KPI inconnu »
          (inconnu, retiré, le privé d'un autre), 403 quand le profil du
          lecteur ne PROUVE pas la lecture de sa requête, 503 quand la
          preuve ne se fait pas — les règles de `kpi_sql_core` ne changent
          pas ;
        - 404 pour un KPI en SQL qui ne suit pas la période (ni `:debut` ni
          `:fin`) : sa requête porte sa propre fenêtre ;
        - les bornes d'un module (`_bornes_de_periode`) — 400 sinon ;
        - le calcul sous le profil de son AUTEUR (`calcul_kpi_sql`, les mois
          devenus des jours : :fin le premier jour du mois qui suit, exclu),
          gardé `PERIODE_TTL_S` secondes par (définition, bornes) — une
          nouvelle version ne relit pas la période de l'ancienne —, sous les
          gardes de la route (`_periode_gardee`). Les bornes CANONIQUES se
          servent depuis la valeur en cache, sans calcul, quand elle se sert
          (`valeur_servable`, ses bornes comprises). Un échec se dit court
          (`erreur_de_calcul`), le détail au journal du serveur."""
        defn, refus = _juger_kpi_sql(key)
        if refus is not None:
            return JSONResponse({"error": refus[1]}, status_code=refus[0])
        if not kpi_sql_core.periodique(defn):
            return JSONResponse({"error": "ce KPI en SQL ne se calcule pas par période : sa "
                                          "requête a la sienne (ni :debut ni :fin)"},
                                status_code=404)
        try:
            ctx = get_ctx() or {}
        except Exception:  # noqa: BLE001 — un contexte en panne : la fenêtre du jour
            ctx = {}
        # Sa fenêtre est toujours bornée : sans les mois du contexte, ceux du jour.
        bornes, refus = _bornes_de_periode(debut, fin, periode_core.avec_mois(ctx))
        if refus is not None:
            return refus
        debut, fin = bornes
        cle = ("sql", key, defn.get("id"), kpi_sql_core._empreinte_de(defn), debut, fin)
        age_max = min(PERIODE_TTL_S, delai_carte) if refresh else PERIODE_TTL_S
        reponse = _periode_lue(cle, age_max)
        if reponse is None and not refresh:
            # Les bornes canoniques : la valeur en cache les porte déjà.
            try:
                cached = cache.get(key)
            except Exception:  # noqa: BLE001 — un cache muet : la période se calcule
                cached = None
            if valeur_servable(cached, defn):
                choisie = periode_core.choisir((cached or {}).get("data"), debut, fin)
                if choisie is not None:
                    reponse = {"key": key, "data": choisie, "bornes": [debut, fin],
                               "computed_at": cached.get("computed_at"),
                               "duration_ms": cached.get("duration_ms")}
        if reponse is None:
            calcul = calcul_kpi_sql(defn, ouvrir_profil,
                                    dire=lambda e: dire_kpi_sql("calcul de %s en échec" % key, e))
            marque = kpi_sql_core.marque_d_erreur(defn)

            def calculer():
                try:
                    return calcul(dict(ctx, periode=(debut, fin)))
                except ErreurKpiSql as e:
                    texte = str(e)
                    return {"error": texte[:-len(marque)] if texte.endswith(marque) else texte,
                            "periode": "serveur", "bornes": [debut, fin]}
            reponse, refus = _periode_gardee(cle, age_max, calculer, key, debut, fin)
            if refus is not None:
                return refus
        journaliser("kpi", "%s %s:%s" % (key, debut, fin))
        return reponse

    @app.get("/api/periode/kpi/{key}")
    def _kpi_periode(key: str, debut: str = "", fin: str = "", refresh: int = 0):
        k = kpi_par_cle.get(key)
        if not k and kpi_sql_core.cle_de(key) is not None:
            # Un KPI en SQL : jugé, calculé et gardé comme sa valeur
            # (`_kpi_sql_periode`) ; seul celui qui porte :debut et :fin.
            return _kpi_sql_periode(key, debut, fin, refresh)
        if not k:
            return JSONResponse({"error": "KPI inconnu"}, status_code=404)
        refus, _ = juger(key, "valeur")
        if refus is not None:
            return JSONResponse({"error": refus[1]}, status_code=refus[0])
        if periode_core.mode(k) != "serveur":
            return JSONResponse({"error": "cette carte ne se calcule pas par période : une carte "
                                          "mensuelle est découpée dans le navigateur, une autre a "
                                          "sa propre période"}, status_code=404)
        ctx = get_ctx()
        bornes, refus = _bornes_de_periode(debut, fin, ctx)
        if refus is not None:
            return refus
        debut, fin = bornes
        # La clé porte le CODE de la carte (`cache_core.code_de` : la version
        # du core et l'empreinte de son module) : après un déploiement ou une
        # retouche du module, une période gardée de l'ancien calcul ne se
        # sert plus, même dans ses dix minutes.
        cle = (key, debut, fin, ctx.get("cutoff"), cache_core.code_de(k))
        age_max = min(PERIODE_TTL_S, delai_carte) if refresh else PERIODE_TTL_S
        reponse = _periode_lue(cle, age_max)
        if reponse is None and not refresh:
            # Ces bornes sont peut-être celles d'un raccourci : la carte en
            # cache les porte déjà (sa valeur canonique, ou une variante) —
            # si c'est le code courant qui l'a calculée.
            try:
                cached = cache.get(key)
            except Exception:  # noqa: BLE001 — un cache muet : la période se calcule
                cached = None
            if cache_core.perime(cached, k):
                cached = None
            choisie = periode_core.choisir((cached or {}).get("data"), debut, fin)
            if choisie is not None:
                reponse = {"key": key, "data": choisie, "bornes": [debut, fin],
                           "computed_at": (cached or {}).get("computed_at"),
                           "duration_ms": (cached or {}).get("duration_ms")}
        if reponse is None:
            def calculer():
                try:
                    return periode_core.calculer_sur(k, ctx, debut, fin)
                except Exception as e:  # noqa: BLE001 — la carte dit son échec, le serveur continue
                    # Le détail (une requête, un nom de table) va au journal
                    # du serveur, une fois par (carte, classe) ; la carte
                    # n'en reçoit que la classe.
                    if (key, type(e).__name__) not in periodes_en_echec:
                        periodes_en_echec.add((key, type(e).__name__))
                        journal("période : calcul de %s sur %s:%s en échec — %s"
                                % (key, debut, fin, cache_core.pour_le_journal(e)))
                    return {"error": periode_core.calcul_rate(e, debut, fin)}
            reponse, refus = _periode_gardee(cle, age_max, calculer, key, debut, fin)
            if refus is not None:
                return refus
        journaliser("kpi", "%s %s:%s" % (key, debut, fin))
        return reponse
    return _oublier_periodes


def _monter_recalcul(
        app, *, _oublier_periodes, cache, cfg, delai, get_ctx, journaliser, kpis, visible):
    """`POST /api/refresh` et `GET /api/refresh/status` : le recalcul global, avec
    refroidissement."""
    from fastapi.responses import JSONResponse

    etat = {"running": False, "done": 0, "total": 0, "errors": []}
    fin, verrou = {"t": 0.0}, threading.Lock()

    def _en_minutes(secondes):
        n = max(1, (int(secondes) + 59) // 60)
        return "%d minute%s" % (n, "s" if n > 1 else "")

    def _tout_recalculer():
        try:
            ctx = (cfg.get("ctx_refresh") or get_ctx)()
            for k in kpis:
                res = cache.compute_and_store(k, ctx)
                if not res.get("ok"):
                    etat["errors"].append({"key": k["key"], "error": res.get("error")})
                etat["done"] += 1
            fin["t"] = time.monotonic()
            # Les périodes calculées à la demande lisaient les données d'avant.
            _oublier_periodes()
        finally:
            etat["running"] = False

    @app.post("/api/refresh")
    def _refresh():
        if not (comptes_core.courant() or {}).get("superadmin"):
            # Le recalcul complet coûte à toute l'instance — chaque KPI,
            # sous le badge, pour tout le monde : il est réservé aux
            # superadmins, et le refus se journalise. Recalculer UNE carte
            # (`/api/kpi/{key}?refresh=1`) reste ouvert : il ne
            # coûte qu'une carte, une carte du profil, et au plus une fois
            # par `refresh_carte_delai_s` secondes.
            journaliser("refus", "refresh")
            return JSONResponse({"error": "réservé aux superadmins : tout recalculer ralentit le "
                                          "cockpit pour tout le monde — à faire : « Recalculer » "
                                          "sur une carte"}, status_code=403)
        with verrou:                    # deux demandes au même instant : un seul recalcul
            if etat["running"]:
                return {"status": "déjà en cours", **etat}
            reste = delai - (time.monotonic() - fin["t"])
            if fin["t"] and reste > 0:
                # Le refroidissement se DIT dans la réponse (200), il ne se
                # déguise ni en succès ni en 429 : le front l'écrit tel quel
                # dans #refresh-status.
                return {"status": "Tout a été recalculé il y a moins de %s. Réessayez dans %s."
                                  % (_en_minutes(delai), _en_minutes(reste)), **etat}
            etat.update(running=True, done=0, total=len(kpis), errors=[])
        # Un recalcul ne rend aucune valeur — il rafraîchit le cache que le
        # badge calcule — mais il se journalise : il coûte, et son auteur se
        # lit.
        try:
            journaliser("refresh", "%d KPI" % len(kpis))
            threading.Thread(target=_tout_recalculer, daemon=True).start()
        except BaseException:           # un serveur saturé n'ouvre plus de fil
            etat["running"] = False
            raise
        return {"status": "lancé", "total": len(kpis)}

    @app.get("/api/refresh/status")
    def _refresh_status():
        # Une erreur de calcul nomme sa clé : seules celles du profil descendent.
        return dict(etat, errors=[e for e in etat["errors"] if visible(e["key"])])


def _monter_explication(app, *, kpi_par_cle, refus_profil, visible):
    """`GET /api/explication/{key}` : l'explication d'un KPI, depuis son module."""
    from fastapi.responses import JSONResponse

    @app.get("/api/explication/{key}")
    def _explication(key: str):
        k = kpi_par_cle.get(key)
        exp = (k or {}).get("explication")
        if not isinstance(exp, dict) or not exp:
            return JSONResponse({"error": "pas encore d'explication pour ce KPI"},
                                status_code=404)
        if not visible(key):
            return refus_profil(key)
        return dict(exp)


def _monter_rapports(
        app, *, conn_factory, dialecte, gardes, journal, journaliser, meta_db, rapports_lisibles):
    """`GET /api/rapports` et `GET /api/rapports/{month}` : les rapports de conformité."""
    from fastapi.responses import JSONResponse

    # La LISTE (des mois, un niveau, une date) et UN rapport, rendu par le
    # moteur en Markdown : le front n'écrit aucune phrase.
    moteur = _voisin("conformite_core")
    if moteur is not None:
        def _refus_rapport():
            if rapports_lisibles():
                return None
            journaliser("refus", "rapports")
            return JSONResponse({"error": "votre profil n'a pas accès aux rapports de conformité"},
                                status_code=403)

        @app.get("/api/rapports", dependencies=gardes)
        def _rapports(limite: int = 24):
            refus = _refus_rapport()
            if refus:
                return refus
            try:
                liste, lisible = moteur.list_reports(conn_factory, limite=limite, log=journal,
                                                     meta_db=meta_db, dialect=dialecte())
            except Exception:  # noqa: BLE001 — base injoignable : une carte de
                liste, lisible = [], False   # dashboard ne casse pas la page
            # `lisible` faux ≠ liste vide : le front dit « la liste n'a pas pu
            # être lue » au lieu de « aucun rapport n'a jamais été produit ».
            return {"rapports": liste, "lisible": lisible}

        @app.get("/api/rapports/{month}", dependencies=gardes)
        def _rapport(month: str):
            refus = _refus_rapport()
            if refus:
                return refus
            absent = JSONResponse({"error": "aucun rapport pour ce mois"}, status_code=404)
            if not _MOIS_RX.match(month or ""):
                return absent
            incident = []
            try:
                rapport = moteur.load_report(conn_factory, month, log=incident.append,
                                             meta_db=meta_db, dialect=dialecte())
                lisible = True
                if not rapport:
                    if incident:
                        for m in incident:
                            journal(m)
                        lisible = False
                    else:
                        lisible = moteur.list_reports(conn_factory, limite=1, log=journal,
                                                      meta_db=meta_db, dialect=dialecte())[1]
            except Exception:  # noqa: BLE001
                rapport, lisible = None, False
            if not lisible:
                # 404 dirait « ce mois n'existe pas » sur un mois que la
                # liste vient d'annoncer. Ce n'est pas la même réparation.
                return JSONResponse(
                    {"error": "rapport illisible pour l'instant : la base du cockpit n'a pas "
                              "répondu ; il existe peut-être"}, status_code=503)
            if not isinstance(rapport, dict) or not rapport:
                return absent
            rendu, niveau = None, None
            try:
                rendu = moteur.render_markdown(rapport)
                niveau = moteur.level(rapport)
            except Exception:  # noqa: BLE001 — rapport difforme : le JSON reste servi
                pass
            journaliser("rapport", month)
            return {"month": month, "level": niveau, "markdown": rendu, "rapport": rapport}


def _monter_magasin(app, *, _registre, auteur, conn_factory, journaliser, juger, visible):
    """Les routes du magasin (`kpi_store_core.creer_routes`) : l'historique, les notes, les
    consultations et la source d'un KPI."""
    def peut_modifier(auteur_note, geste="modifier"):
        """Une note signe une personne. « modifier » :
        son auteur SEUL — l'email du compte, tronqué comme `auteur()` le
        pose ; un superadmin qui réécrirait la réponse d'un autre la
        laisserait signée de lui, un mensonge de signature. « supprimer »
        (suppression douce) : son auteur, ou un superadmin qui modère —
        modérer, c'est retirer. Tout autre geste se juge comme
        « modifier ». Comparé en Python, en minuscules des deux côtés :
        la collation _ci de MySQL et la démonstration, sensible à la
        casse, ne jugeraient pas pareil."""
        c = comptes_core.courant()
        if not c:
            return False
        moi = str(c.get("email") or "")[:64].lower()
        if moi and str(auteur_note or "").lower() == moi:
            return True
        return geste == "supprimer" and bool(c.get("superadmin"))

    # `juger` : LE jugement de la valeur (`/api/kpi/{key}`) — l'historique,
    # les notes, la vue et la provenance d'un KPI répondent comme elle, et
    # ceux d'une clé `sql_` ne servent que sa définition courante.
    # `visible`, pour la liste des consultations.
    app.include_router(kpi_store_core.creer_routes(
        conn_factory, auteur=auteur, registre=_registre,
        visible=visible, peut_modifier=peut_modifier, journaliser=journaliser,
        juger=juger))


def _monter_vues(
        app, *, _au_profil, _oublier_versions, _tables_dites, _versions_lues, _vivante,
        _vivante_ici, au_mieux, comptes_kw, conn_factory, dialecte, dire_une_fois, erreurs_dites,
        journal, juger, kpi_par_cle, meta_db, racine, visibilite):
    """`GET /api/doctrine`, `GET /api/doctrine/versions` et `POST /api/doctrine/versions` : la
    doctrine, que « Règles et cap » montre. `GET /api/kpi/{key}/regles` : celles d'un chiffre,
    que son panneau montre."""
    from fastapi.responses import JSONResponse
    from fastapi import Request
    from starlette.concurrency import run_in_threadpool

    # Montées pour toute instance, derrière la même porte que le reste. Une
    # donnée qui manque rend une forme vide (200) ; les lectures ne refusent
    # qu'une fois : l'historique d'une ancre (422 difforme, 503 base muette :
    # une liste vide mentirait). L'écriture de la doctrine vivante dit chacun
    # de ses refus.
    @app.get("/api/doctrine")
    def _doctrine():
        """« Règles et cap » : les sections que `docs/00-instance.md` porte
        ENCORE (chacune avec son rôle, son état, ses natures et son
        Markdown) — sans celles qui vivent en base
        (`doctrine_core.sections_du_fichier` : un pointeur, ou une section
        du cadre que la base porte ; `sections_en_base` dit qu'il y en a, ou
        que la base porte du cadre) —,
        les décisions que `docs/00-journal.md` porte encore, et la méthode du
        core (ses lois, ses familles de pièges).

        `vivante` : la doctrine vivante (`_vivante`) —
        `{"entrees", "lisible", "masquees", "conflits", "ecrire", "mandats",
        "genres", "natures", "tronque"?}`, les entrées bornées au profil du
        compte, le cadre d'abord ; chacune dit son `perimetre`, si ce compte
        en `decide`, et les `chiffres` qu'elle concerne."""
        dc = _voisin("doctrine_core")
        r = racine()
        sections, decisions, methode = [], [], {"lois": [], "familles": []}
        if dc is not None:
            sections = au_mieux("docs/00-instance.md", lambda: dc.sections(r), sections)
            decisions = au_mieux("docs/00-journal.md", lambda: dc.journal(r), decisions)
            methode = au_mieux("la méthode", lambda: dc.methode(r), methode)
        encore, en_base = sections, False
        if _vivante_ici(dc):
            # La base fait foi : une section qu'elle porte ne se montre plus
            # depuis le fichier — fût-il figé dans l'image avec un autre texte.
            courantes = au_mieux("doctrine vivante (base méta)",
                                 lambda: _versions_lues(dc)[1], [])
            encore = au_mieux("docs/00-instance.md", lambda: dc.sections_du_fichier(
                sections, courantes), sections)
            en_base = (len(encore) < len(sections)
                       or any(e.get("genre") == "cadre" for e in courantes))
        out = {"sections": encore, "journal": decisions, "methode": methode,
               "sections_en_base": en_base}
        vivante = _vivante(dc)
        if vivante is not None:
            out["vivante"] = vivante
        return out

    @app.get("/api/kpi/{key}/regles")
    def _regles_du_chiffre(key: str):
        """Le panneau d'un chiffre : `{"vivante", "tables"}`. `vivante`, comme
        `/api/doctrine`, réduite aux règles qui concernent ce chiffre
        (`liens_core.regles_du_chiffre`), la plus proche d'abord, puis celles
        qui en contredisent une ; absente quand ce serveur n'a pas de règles
        en base. `tables` : ce qu'il lit, sous le nom que l'entreprise lui
        donne (`champs_core`). Le chiffre se juge comme sa valeur (`juger`)."""
        refus, portee = juger(key, "regles")
        if refus is not None:
            return JSONResponse({"error": refus[1]}, status_code=refus[0])
        chiffre = portee.get("kpi") or kpi_par_cle[key]
        out = {"tables": _tables_dites(chiffre)}
        vivante = _vivante(_voisin("doctrine_core"), chiffre)
        if vivante is not None:
            out["vivante"] = vivante
        return out

    @app.get("/api/doctrine/versions")
    def _versions(ancre: str = ""):
        """L'historique d'une ancre de la doctrine vivante, la version la plus
        récente d'abord : `{"ancre", "versions"}`. Chaque version dans la
        forme servie, plus son `etat` — `courante`, `remplacee`, `retiree`,
        ou `retrait` (la version qui en retire d'autres) —, jugé sur TOUTES
        les versions de l'ancre : une version remplacée par une autre que le
        lecteur ne lit pas reste dite remplacée. Son `conflit` se juge sur
        les versions en vigueur que le lecteur lit. Sous un compte, seules
        les versions que son profil lit, et rien des autres — ni leur
        nombre : une ancre dont il ne lit aucune version se lit LIBRE,
        `{"ancre", "versions": []}`, comme une ancre sans version. 422 :
        ancre absente ou difforme ; 501 : un `doctrine_core` absent ou sans
        `ecrire` ; 503 : la base n'a pas répondu (`BASE_MUETTE`, l'erreur au
        journal du serveur). Lecture seule, sur la lecture gardée des
        versions (`_versions_lues`)."""
        dc = _voisin("doctrine_core")
        if not _vivante_ici(dc):
            return JSONResponse({"error": "il manque une mise à jour à ce cockpit : il n'affiche "
                                          "pas encore les versions d'une règle — à faire : le dire "
                                          "à la personne qui maintient l'installation"},
                                status_code=501)

        # L'ancre se juge d'abord — nommée par le refus, jamais recopiée.
        try:
            a = dc._ancre_valide(ancre)
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=422)
        try:
            lignes = [v for v in _versions_lues(dc)[0] if v.get("ancre") == a]
        except Exception as e:  # noqa: BLE001 — base méta injoignable
            dire_une_fois("historique de la doctrine vivante (base méta)", e)
            return JSONResponse({"error": BASE_MUETTE}, status_code=503)
        etats = dc.etats_des_versions(lignes)

        def etat(v):
            return (etats.get(v["id"]) or {}).get("etat") or "courante"

        compte = comptes_core.courant()
        visibles = _au_profil(dc, lignes, compte)[0]
        en_conflit = {e["id"] for e in conflits_du_lecteur(
            dc, [v for v in visibles if etat(v) == "courante"]) if e.get("conflit")}
        return {"ancre": a,
                "versions": [dict(v, etat=etat(v), conflit=v["id"] in en_conflit)
                             for v in visibles]}

    # Les champs qu'une version reçoit du corps — et eux seuls : ni l'auteur
    # (le compte connecté), ni l'autorité, ni la porte, ni la provenance ne
    # se déclarent ; le serveur les pose.
    _TEXTES_VERSION = ("ancre", "genre", "nature", "titre", "texte", "domaine", "valide_du",
                       "valide_au", "relation")
    _AUTRES_VERSION = ("sources", "remplace", "mesure")

    def _entree_du_corps(body):
        """→ (l'entrée pour `doctrine_core.ecrire`, None), ou (None, le refus
        422) : un champ de texte qui n'en est pas un. Le reste — forme, bornes,
        secrets —, le moteur le juge et le dit."""
        entree = {}
        for nom in _TEXTES_VERSION:
            valeur = body.get(nom)
            if valeur is not None and not isinstance(valeur, str):
                return None, "%s : un texte est attendu" % nom
            entree[nom] = valeur
        for nom in _AUTRES_VERSION:
            entree[nom] = body.get(nom)
        return entree, None

    def _confrontation(e):
        """Le 409 d'une confrontation, borné au profil de l'écrivain :
        `{"error", "existant"}`, le message du moteur et les versions en
        vigueur qu'il lit, en entier, leurs conflits jugés sur elles seules.
        Le moteur ne lui oppose que celles-là (`visible`) : celles qu'il ne
        lit pas n'existent pas pour lui — une ancre dont il ne lit aucune
        version en vigueur est LIBRE —, et ni leur texte, ni leur numéro, ni
        leur nombre ne sortent par un refus."""
        return JSONResponse({"error": str(e), "existant": e.existant}, status_code=409)

    @app.post("/api/doctrine/versions")
    async def _ecrire_version(request: Request):
        """L'écriture d'une règle depuis le cockpit — une DEMANDE du circuit
        (`circuit_core.demander`), jamais une réécriture : `{"partage",
        "ancre", "genre", "nature", "titre", "texte", "sources", "domaine",
        "mesure": {"requete", "resultat", "le"}, "valide_du", "valide_au",
        "relation", "remplace", "suite_de"?}` → 201 `{"demande", "etat",
        "ancre", "groupe", "par", "version"?, "avertissement"?}`.

        `partage` est exigé : « personnelle » (la règle ne sert qu'à son
        auteur, `etat` « personnelle ») ou « commune ». Commune, elle est
        « proposee » à qui décide de son périmètre (`par`, `groupe`) — ou,
        si le compte en décide lui-même, « validee » aussitôt : elle est
        dans la doctrine vivante, et `version` dit son numéro. `suite_de` :
        la demande en cours du même compte que celle-ci reprend.

        Le circuit juge la demande comme une écriture
        (`doctrine_core.ecrire`), et ses refus sont les siens :

        - 409 `{"error", "existant"}` : l'ancre a déjà des versions EN
          VIGUEUR que l'écrivain lit, et le corps ne dit pas ce qu'il en
          fait (`relation`) — la confrontation, bornée à son profil ;
        - 403 : du « décidé » sur un domaine dont le compte ne décide pas
          (`SansMandat`) ;
        - 422 : un champ refusé — le message le NOMME, jamais sa valeur
          (vide, trop long, un secret, une adresse, une source d'un schéma
          système, une source qui n'existe pas ou que son profil ne lit pas —
          le même message —, une mesure qui ne se lit pas sous le profil du
          compte, le plafond du jour…), ou un corps qui n'est pas un objet
          JSON ; aucun ne cite une version que l'écrivain ne lit pas ;
        - 409 `{"error"}` : la demande reprise (`suite_de`) vient de changer
          d'état — elle se relit ;
        - 403 : requête venue d'un autre site ; 413 : corps démesuré ;
        - 501 : un `doctrine_core` absent ou sans `ecrire`, ou sans circuit ;
        - 503 : la base méta n'a pas répondu (`BASE_MUETTE`, l'erreur au
          journal du serveur), ou les droits du profil ne se mesurent pas —
          avant l'écriture, ou pendant (`DroitsNonMesurables`) : une version
          ne s'écrit pas sans avoir été confrontée à ce que son auteur lit.

        Chaque refus d'une écriture lue se journalise (`acces_log` :
        « refus », « doctrine : <champ> » — le champ que le refus nomme,
        « confrontation », « sans mandat sur <domaine> » ou « droits »),
        jamais la valeur refusée.

        L'auteur est le compte connecté, lu dans la tâche de la requête —
        son profil relu en base par la porte, à cette requête ; l'autorité,
        c'est le moteur qui la pose. Un seul juge pour tout ce que l'écriture
        touche, ce que ce profil lit : le moteur ne confronte, ne vise et ne
        nomme que ses versions (`visible_au_profil`), et ne prend de sources
        que parmi les siennes (`sources_connues` : une sonde éphémère sous la
        connexion du profil, rien ajouté à sa mesure gardée) — échec fermé. Un
        « mesuré » : sa requête s'EXÉCUTE sous le profil du compte
        (`doctrine_core.ouvreur_de_profil` : la connexion du profil, la
        console en démonstration), et ce qu'elle rend — son constat : des
        nombres et des dates — se range avec la demande, à côté du résultat
        que l'auteur déclare. Rangée, la demande se journalise (`acces_log` :
        « doctrine », « demande n° <id> · <état> » — sans son ancre, qui ne se
        dit qu'une fois la règle en vigueur —, ou « n° <version> · <ancre> ·
        demande n° <id> » quand elle est validée aussitôt, `trace_demande`) ;
        validée, la lecture gardée des versions s'oublie : elle se lit à la
        page suivante."""
        dc = _voisin("doctrine_core")
        circuit = _voisin("circuit_core")
        if not _vivante_ici(dc) or circuit is None:
            return JSONResponse(
                {"error": "il manque une mise à jour à ce cockpit : il n'enregistre pas encore de "
                          "règle — à faire : le dire à la personne qui maintient l'installation"},
                status_code=501)
        body, refus = await _corps_json(request, _CORPS_VERSION_MAX)
        if refus is not None:
            return refus
        # Le compte se lit ICI, dans la tâche de la requête, où la porte l'a posé.
        compte = comptes_core.courant()
        if not compte:
            return JSONResponse({"error": "connexion requise"}, status_code=401)
        r = racine()
        profil = compte.get("profil")
        # Un seul juge pour tout ce que l'écrivain touche — les versions que
        # le moteur lui oppose ou qu'il vise, les sources qu'il déclare : ce
        # que son profil, relu à cette requête, lit.
        voit = visible_au_profil(dc, visibilite, profil)
        connues = sources_connues(dc, visibilite, profil)
        # `()` : un moteur sans cette classe n'a rien à faire attraper ici.
        non_mesurables = getattr(dc, "DroitsNonMesurables", ())

        def refuser(statut, message, champ):
            """Un refus d'écriture, journalisé (« refus », « doctrine :
            <champ> ») : le champ, jamais la valeur."""
            comptes_core.journaliser(conn_factory, compte, "refus", "doctrine : %s" % champ,
                                     **comptes_kw())
            return JSONResponse({"error": message}, status_code=statut)

        def sans_droits(e):
            """503 : les droits du profil ne se mesurent pas. La cause,
            détail compris, au journal du serveur seul — une fois par profil
            et par erreur, la règle de `visibles()`."""
            try:
                cause = visibilite.erreur(profil) if visibilite is not None and profil else None
            except Exception:  # noqa: BLE001 — la cause se dit par ce qu'on a
                cause = None
            cause = cause or "%s: %s" % (type(e).__name__, e)
            if (profil, cause) not in erreurs_dites:
                erreurs_dites.add((profil, cause))
                journal("visibilité : profil %s non mesurable — %s" % (profil, cause))
            return refuser(503, _ECRITURE_SANS_DROITS, "droits")

        def ecrire():
            entree, faute = _entree_du_corps(body)
            if faute is not None:
                return refuser(422, faute, champ_refuse(faute))
            # Des droits qui ne se mesurent pas ne jugent rien : le moteur
            # prendrait pour libre une ancre qui a des versions, et la
            # version s'écrirait à côté d'elles sans les avoir vues. Rien ne
            # s'écrit à l'aveugle (la mesure vide : une connexion, aucune
            # sonde) ; une mesure qui tombe ensuite, pendant l'écriture, lève
            # dans le moteur (`DroitsNonMesurables`) — même refus.
            try:
                mesurable = voit({"id": None, "sources": []}) is True
            except Exception as e:  # noqa: BLE001 — une mesure qui lève ne juge rien
                return sans_droits(e)
            if not mesurable:
                return sans_droits(RuntimeError("la mesure ne rend aucun verdict"))
            try:
                # Une clé d'API est à portée d'un agent : sa porte est celle du connecteur.
                res = circuit.demander(
                    conn_factory, entree, compte,
                    porte="mcp" if _hors_session(request) else "web", partage=body.get("partage"),
                    suite_de=body.get("suite_de"), ouvrir_profil=dc.ouvreur_de_profil(r),
                    visible=voit, sources_connues=connues,
                    lit=lecteur_des_profils(dc, visibilite), meta_db=meta_db,
                    dialect=dialecte())
            # Confrontation EST une ValueError : elle passe la première.
            except dc.Confrontation as e:
                comptes_core.journaliser(conn_factory, compte, "refus", "doctrine : confrontation",
                                         **comptes_kw())
                return _confrontation(e)
            # SansMandat est une PermissionError : sans cette clause, elle
            # tomberait dans la panne de base (503).
            except dc.SansMandat as e:
                return refuser(403, str(e), "sans mandat sur %s"
                               % (getattr(e, "domaine", None) or "?"))
            # DroitsNonMesurables est une RuntimeError : sans cette clause,
            # elle passerait pour la base méta injoignable.
            except non_mesurables as e:
                return sans_droits(e)
            except circuit.EtatPasse as e:      # la demande reprise vient de changer d'état
                return refuser(409, str(e), "suite_de")
            except ValueError as e:     # le champ fautif est nommé, jamais sa valeur
                return refuser(422, str(e), champ_refuse(e, CHAMPS_DEMANDE))
            if res.get("version"):
                _oublier_versions()     # écrite ici, elle se lit (et se rappelle) aussitôt
            comptes_core.journaliser(conn_factory, compte, "doctrine", trace_demande(res),
                                     **comptes_kw())
            return JSONResponse(res, status_code=201)

        try:
            return await run_in_threadpool(ecrire)
        except Exception as e:  # noqa: BLE001 — base méta injoignable
            journal("doctrine : règle non enregistrée — %s: %s" % (type(e).__name__, e))
            return JSONResponse({"error": "règle non enregistrée : " + BASE_MUETTE},
                                status_code=503)


def _monter_demandes(app, *, _lecture_des_cartes, _oublier_versions, comptes_kw, conn_factory,
                     journal, kpi_par_cle, ouvrir_profil, racine, visibilite):
    """`GET` et `POST /api/demandes`, `GET` et `POST /api/demandes/{id}`, `POST
    /api/demandes/lues` : la page « Demandes ». Les demandes de l'équipe (`demandes_core`) et
    les règles proposées (`circuit_core`) partagent leurs numéros et leurs gestes. Les tables
    qui attendent un accord y sont aussi ; elles se décident par `/api/donnees`. Un compte lit
    les siennes, et celles auxquelles il peut répondre ; pour lui, les autres n'existent pas."""
    from fastapi import Request
    from fastapi.responses import JSONResponse
    from starlette.concurrency import run_in_threadpool

    dm, dc = demandes_core, doctrine_core

    def montrer(compte, liens):
        """`montrer_au_lecteur`, pour ce compte."""
        return montrer_au_lecteur(
            liens, compte, _lecture_des_cartes(compte),
            lambda cle: (kpi_par_cle.get(cle) or {}).get("title"),
            lambda: tableaux_core.lister(conn_factory, compte, **comptes_kw()))

    def servir(compte):
        return dict(comptes_kw(), montrer=lambda liens: montrer(compte, liens), root=racine())

    def lisible_par(compte):
        """Le juge de qui décide d'une règle : ses sources, sous SON profil. Une mesure qui
        lève ne montre rien : le circuit la compte parmi les masquées."""
        return demande_lisible(dc, visibilite, compte.get("profil"))

    def compteur(compte):
        return compteur_des_demandes(conn_factory, compte, visibilite, **comptes_kw())

    def porte(request):
        """Une clé d'API est à portée d'une IA : le suivi dit « avec son IA »."""
        return "mcp" if _hors_session(request) else "web"

    def introuvable(compte):
        comptes_core.journaliser(conn_factory, compte, "refus", "demande : introuvable",
                                 **comptes_kw())
        return JSONResponse({"error": dm.INCONNUE}, status_code=404)

    def repondre(faire):
        """`faire(compte)`, et sa réponse : 401 sans compte, 404 une demande que
        ce compte ne lit pas, 409 quand elle a changé entre-temps, 422 un champ
        refusé, 503 une base muette."""
        compte = comptes_core.courant()
        if not compte:
            return JSONResponse({"error": "connexion requise"}, status_code=401)
        try:
            return faire(compte)
        except dm.PasLaSienne:
            return introuvable(compte)
        except dm.EtatPasse as e:
            return JSONResponse({"error": str(e)}, status_code=409)
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=422)
        except Exception as e:  # noqa: BLE001 — base méta injoignable
            journal("demandes : %s: %s" % (type(e).__name__, e))
            return JSONResponse({"error": BASE_MUETTE}, status_code=503)

    def texte_de(body, *champs):
        """Les champs de texte du corps ; ValueError pour un autre type."""
        for nom in champs:
            if body.get(nom) is not None and not isinstance(body[nom], str):
                raise ValueError("%s : un texte est attendu" % nom)
        return {nom: body.get(nom) for nom in champs}

    def tables_a_autoriser(compte):
        """Les tables calculées que ce compte attend, ou peut autoriser. Elles se jugent sur
        l'entrepôt : s'il ne répond pas, None, et le reste de la page se lit."""
        if not (compte.get("superadmin")
                or comptes_core.tient_la_bi(conn_factory, compte, **comptes_kw())):
            return {}
        try:
            with champs_core.Lecture(compte.get("profil"), ouvrir_profil, racine()) as lecture:
                return tables_calculees_core.demandes(conn_factory, compte, lecture, racine(),
                                                      **comptes_kw())
        except Exception as e:  # noqa: BLE001
            journal("demandes : tables à autoriser — %s: %s" % (type(e).__name__, e))
            return None

    def regle_servie(circuit, d, compte, decide):
        """Une règle entière : comme une demande (`circuit_core.servie`), et elle-même
        (`regle` : `demande_servie`). La demande qu'elle reprend, son auteur seul en lit
        le numéro : il l'avait peut-être gardée pour lui."""
        regle = demande_servie(d)
        if d["auteur_id"] != compte.get("id"):
            regle["suite_de"] = None
        return dict(circuit.servie(conn_factory, d, compte, decide, root=racine(), **comptes_kw()),
                    regle=regle)

    @app.get("/api/demandes")
    def _demandes():
        """→ `{"miennes", "repond", "masquees"}` et, pour qui répond, `{"a_decider",
        "a_traiter", "a_preciser", "ailleurs", "closes"}` (`toutes_les_demandes`).
        `compteur` : ce que le menu compte. `tables_muettes` : l'entrepôt n'a pas
        répondu, des tables attendent peut-être."""
        def lire(compte):
            tables = tables_a_autoriser(compte)
            return dict(toutes_les_demandes(conn_factory, compte, lisible=lisible_par(compte),
                                            tables=tables, **servir(compte)),
                        tables_muettes=tables is None, compteur=compteur(compte))
        return repondre(lire)

    @app.get("/api/demandes/{did}")
    def _demande(did: int):
        """→ une demande entière (`demandes_core.servie`), ou une règle proposée
        (`regle_servie`) : pour qui en décide, avec les règles qui l'entourent et sa
        dernière relecture."""
        def lire(compte):
            kw, circuit = comptes_kw(), _voisin("circuit_core")
            try:
                d, peut = dm.lue_par(conn_factory, did, compte, **kw)
                return dm.servie(conn_factory, d, compte, peut, **servir(compte))
            except dm.PasLaSienne:
                if circuit is None:
                    raise
            try:
                d, decide = circuit.lue_par(conn_factory, did, compte, lisible_par(compte), **kw)
            except circuit.PasLeSien:
                return introuvable(compte)
            if decide:
                circuit.avec_voisines(conn_factory, [d], visible_au_profil(
                    dc, visibilite, compte.get("profil")), **kw)
                relectures = _voisin("relecture_core")
                if relectures is not None:
                    relectures.avec_relectures(conn_factory, [d], compte["id"], **kw)
            return regle_servie(circuit, d, compte, decide)
        return repondre(lire)

    @app.post("/api/demandes")
    async def _envoyer(request: Request):
        """Envoie une demande : `{"texte", "sujet"?, "periode"?, "acces"?}` → 201,
        la demande. `sujet` : le chiffre dont elle parle, que son auteur lit ;
        pour un accès, il suffit qu'il existe."""
        body, refus = await _corps_json(request)
        if refus is not None:
            return refus

        def envoyer(compte):
            champs = texte_de(body, "texte", "sujet", "periode")
            acces, sujet = body.get("acces") is True, (champs["sujet"] or "").strip()
            if sujet:
                juger_sujet(_lecture_des_cartes(compte), sujet, acces)
            d = dm.envoyer(conn_factory, compte, acces=acces, porte=porte(request), **champs,
                           **comptes_kw())
            comptes_core.journaliser(conn_factory, compte, "demande", "n° %d · envoyée" % d["id"],
                                     **comptes_kw())
            return JSONResponse(dm.servies(conn_factory, [d], compte, **servir(compte))[0],
                                status_code=201)
        return await run_in_threadpool(repondre, envoyer)

    @app.post("/api/demandes/lues")
    async def _lues(request: Request):
        """Les réponses que ce compte a reçues sont lues : la page les lui montre.
        `{"id"?}` : celle de cette demande seulement."""
        body, refus = await _corps_json(request)
        if refus is not None:
            return refus

        def lire(compte):
            did, circuit = body.get("id"), _voisin("circuit_core")
            dm.marquer_lues(conn_factory, compte["id"], did=did, **comptes_kw())
            if circuit is not None:
                circuit.marquer_vues(conn_factory, compte["id"],
                                     did=None if did is None else int(did), **comptes_kw())
            return {"compteur": compteur(compte)}
        return await run_in_threadpool(repondre, lire)

    def avancer_la_regle(circuit, did, compte, geste, texte, par_cle):
        """Un geste sur une règle proposée, dans les mots d'une demande
        (`circuit_core.GESTES_DITS`) → la règle entière, `fait` (ce que rend le
        circuit : la version écrite, un avertissement) et le `compteur`.

        Accepter écrit la règle sous le compte de son auteur, avec les juges de SON
        profil. Une clé d'API (`par_cle`), à portée d'un agent ou d'un script,
        n'accepte qu'une règle relue sous son compte, comme au connecteur
        (`relecture_core.avant_de_valider`) ; en session, la personne décide.

        404 : une règle que ce compte ne lit pas. 409 : elle n'attend plus, ne
        s'écrit plus telle quelle (le refus ne dit que le champ), n'a pas été relue ;
        pour l'auteur qui décide de sa propre règle, une version existe déjà
        (`existant`). 403 : du « décidé » dans un domaine dont le compte ne décide
        pas. 422 : un geste ou un texte
        refusé. 503 : les droits d'un profil ne se mesurent pas. Chaque geste se
        journalise (`trace_demande`)."""
        kw, relue, verdict = comptes_kw(), None, circuit.GESTES_DITS.get(geste)

        def refuser(statut, message, quoi, **plus):
            comptes_core.journaliser(conn_factory, compte, "refus", "doctrine : %s" % quoi, **kw)
            return JSONResponse(dict(plus, error=message), status_code=statut)
        try:
            if verdict is None:
                circuit.lue_par(conn_factory, did, compte, lisible_par(compte), **kw)
                raise ValueError("geste : inconnu pour une règle — à faire : un de %s"
                                 % ", ".join(circuit.GESTES_DITS))
            if verdict == "retirer":
                d = circuit.retirer(conn_factory, did, compte, **kw)
                fait = {"demande": d["id"], "etat": d["etat"], "ancre": d["ancre"]}
            elif verdict == "proposer":
                fait = circuit.proposer(conn_factory, did, compte, juges=juges_du_circuit(
                    dc, visibilite, ouvrir_profil), **kw)
            else:
                if verdict == "valider" and par_cle:
                    relectures = _voisin("relecture_core")
                    if relectures is None:
                        return refuser(501, _SANS_RELECTURE_ICI, "demande · relecture")
                    try:
                        manque, relue = relectures.avant_de_valider(
                            conn_factory, did, compte, lisible=lisible_par(compte),
                            visible=visible_au_profil(dc, visibilite, compte.get("profil")), **kw)
                    except dc.DroitsNonMesurables:          # ceux de qui DÉCIDE
                        return refuser(503, _RELECTURE_SANS_DROITS, "demande · droits")
                    if manque:
                        return refuser(409, manque, "demande · relecture")
                fait = circuit.decider(
                    conn_factory, did, compte, verdict, texte, lisible=lisible_par(compte),
                    juges=juges_du_circuit(dc, visibilite, ouvrir_profil), **kw)
        except circuit.PasLeSien:
            return introuvable(compte)
        except dc.Confrontation as e:               # l'auteur qui décide de SA règle
            return refuser(409, str(e), "confrontation", existant=e.existant)
        except (circuit.EtatPasse, circuit.NeSeValidePlus) as e:
            return refuser(409, str(e), "demande · %s" % (getattr(e, "champ", None) or "etat"))
        except dc.SansMandat as e:
            return refuser(403, str(e), "demande · sans mandat")
        except dc.DroitsNonMesurables as e:
            # Le détail (hôte, utilisateur SQL) au journal du serveur seul.
            journal("doctrine : demande n° %d non écrite, droits non mesurables — %s: %s"
                    % (did, type(e).__name__, e))
            return refuser(503, _VALIDATION_SANS_DROITS if verdict == "valider"
                           else _ECRITURE_SANS_DROITS, "demande · droits")
        except ValueError as e:
            return refuser(422, str(e), "demande · %s" % champ_refuse(e, CHAMPS_DEMANDE))
        if fait.get("version"):
            _oublier_versions()
        trace = trace_demande(fait)
        if fait["etat"] == "validee" and (relue or {}).get("avis") == "a_revoir":
            trace += " · " + relectures.TRACE_CONTRE_L_AVIS
        comptes_core.journaliser(conn_factory, compte, "doctrine", trace, **kw)
        # Le geste est accepté : ce compte la lit, et elle n'attend plus sa décision.
        d = circuit.demande(conn_factory, did, **kw)
        return dict(regle_servie(circuit, d, compte, False), fait=fait, compteur=compteur(compte))

    @app.post("/api/demandes/{did}")
    async def _avancer(did: int, request: Request):
        """Un geste sur une demande : `{"geste", "texte"?, "lien"?}` → la demande
        entière et le `compteur` du menu (`demandes_core.avancer` dit qui peut quoi).
        Sur une règle proposée : `avancer_la_regle`."""
        body, refus = await _corps_json(request)
        if refus is not None:
            return refus

        def avancer(compte):
            champs, circuit = texte_de(body, "geste", "texte", "lien"), _voisin("circuit_core")
            if circuit is not None and dm.demande(conn_factory, did, **comptes_kw()) is None:
                return avancer_la_regle(circuit, did, compte, champs["geste"], champs["texte"],
                                        _hors_session(request))
            d = dm.avancer(conn_factory, did, compte, porte=porte(request), juger_lien=juge_du_lien(
                compte, montrer, conn_factory, comptes_kw()), **champs, **comptes_kw())
            comptes_core.journaliser(conn_factory, compte, "demande", "n° %d · %s" % (
                d["id"], dm.LIBELLES_ETATS[d["etat"]]), **comptes_kw())
            peut = dm.repond(conn_factory, compte, d, **comptes_kw())
            return dict(dm.servie(conn_factory, d, compte, peut, **servir(compte)),
                        compteur=compteur(compte))
        return await run_in_threadpool(repondre, avancer)


def _monter_circuit(app, *, _vivante_ici, comptes_kw, conn_factory, dialecte, journal, meta_db):
    """`GET /api/doctrine/demandes`, `GET /api/doctrine/groupes`, `POST /api/doctrine/groupes`
    et `POST /api/doctrine/groupes/{cle}` : les règles qu'un compte garde pour lui, et les
    groupes de l'entreprise, que seul un superadmin règle. Une règle proposée se lit et se
    décide dans « Demandes » (`_monter_demandes`)."""
    from fastapi.responses import JSONResponse
    from fastapi import Request
    from starlette.concurrency import run_in_threadpool

    SANS_CIRCUIT = ("il manque une mise à jour à ce cockpit : les règles ne s'y décident pas "
                    "encore — à faire : le dire à la personne qui maintient l'installation")

    def moteurs():
        """→ (doctrine_core, circuit_core), ou (None, None) : un châssis
        d'avant le circuit ne le sert pas — ni liste, ni geste."""
        dc, circuit = _voisin("doctrine_core"), _voisin("circuit_core")
        return (dc, circuit) if _vivante_ici(dc) and circuit is not None else (None, None)

    def kw():
        return {"meta_db": meta_db, "dialect": dialecte()}

    def muette(quoi, e, lecture=False):
        """503 : la base méta n'a pas répondu (`BASE_MUETTE`) ; l'erreur
        va au journal du serveur."""
        journal("doctrine : %s — %s: %s" % (quoi, type(e).__name__, e))
        return JSONResponse({"error": BASE_MUETTE if lecture else "%s : %s" % (quoi, BASE_MUETTE)},
                            status_code=503)

    @app.get("/api/doctrine/demandes")
    def _demandes():
        """→ `{"personnelles", "proposees"}` : les règles que ce compte garde
        pour lui, la plus récente d'abord (`demande_servie`), et combien des siennes
        attendent une décision ou une précision, dans « Demandes ». 401 sans
        compte ; 501 : un châssis d'avant le circuit ; 503 : la base n'a pas
        répondu."""
        _, circuit = moteurs()
        if circuit is None:
            return JSONResponse({"error": SANS_CIRCUIT}, status_code=501)
        compte = comptes_core.courant()
        if not compte:
            return JSONResponse({"error": "connexion requise"}, status_code=401)
        try:
            siennes = circuit.demandes(conn_factory, auteur_id=compte["id"],
                                       etats=circuit.EN_COURS, **kw())
        except Exception as e:  # noqa: BLE001 — base méta injoignable
            return muette("demandes illisibles", e, lecture=True)
        personnelles = [d for d in siennes if d["etat"] == "personnelle"]
        return {"personnelles": [demande_servie(d) for d in personnelles],
                "proposees": len(siennes) - len(personnelles)}

    def admin_en_session(request):
        """Régler les groupes — et nommer un responsable, c'est lui confier
        le mandat de son domaine — revient à un superadmin, dans le cockpit,
        en session de navigateur : une clé d'API, à portée d'un agent ou d'un
        script, ne le fait pas. → (le compte, None) ou (None, le refus)."""
        compte = comptes_core.courant()
        if not compte:
            return None, JSONResponse({"error": "connexion requise"}, status_code=401)
        if not compte.get("superadmin"):
            return None, JSONResponse({"error": "réservé aux superadmins"}, status_code=403)
        if _hors_session(request):
            return None, JSONResponse(
                {"error": _HORS_SESSION % ("Les groupes et leurs responsables",
                                           "Administration › Groupes")}, status_code=403)
        return compte, None

    def groupe_servi(g, admin, attente=None):
        """Un groupe tel qu'il se sert : sa clé, son libellé, s'il est
        transversal ou fermé, s'il a au moins un responsable, et leur RÔLE — le
        premier qui en porte un —, jamais une personne ni un effectif. Les
        adresses — qui est responsable, qui est membre — ne se servent qu'à qui
        administre les comptes, avec ce qui attend sur ce périmètre
        (`en_attente`, `attend_depuis` : un nombre et la date de la plus
        ancienne demande proposée, jamais un titre) : une file que personne ne
        vide doit se voir."""
        out = {"cle": g["cle"], "libelle": g["libelle"], "transversal": g["transversal"],
               "ferme": bool(g["ferme_le"]), "responsable": bool(g["responsables"]),
               "role": next((r["role"] for r in g["responsables"] if r.get("role")), None)}
        if admin:
            out["responsables"] = [{"compte_id": r["compte_id"], "email": r["email"]}
                                   for r in g["responsables"]]
            out["membres"] = [{"compte_id": m["compte_id"], "email": m["email"]}
                              for m in g["membres"]]
            out["en_attente"] = int((attente or {}).get("n") or 0)
            out["attend_depuis"] = (attente or {}).get("depuis")
        return out

    def hors_groupes(lus, attente):
        """Ce qui attend HORS des groupes ouverts — sans périmètre, sur
        plusieurs, ou sur un domaine qu'aucun groupe ouvert ne porte : un
        nombre et la date de la plus ancienne."""
        ouverts = {g["cle"] for g in lus if not g["ferme_le"]}
        reste = [v for cle, v in attente.items() if cle not in ouverts]
        dates = sorted(v["depuis"] for v in reste if v.get("depuis"))
        return {"en_attente": sum(v["n"] for v in reste),
                "attend_depuis": dates[0] if dates else None}

    @app.get("/api/doctrine/groupes")
    def _groupes(fermes: int = 0):
        """Les groupes de l'entreprise — les périmètres qu'une règle peut
        nommer (`domaine`) : `{"groupes": [{"cle", "libelle", "transversal",
        "ferme", "responsable", "role"}], "admin"}` — `responsable` : vrai dès
        qu'il en a un. Tout compte
        les lit ; un superadmin reçoit en plus `responsables` et `membres`
        (les adresses), ce qui attend sur chaque périmètre (`en_attente`,
        `attend_depuis`) et hors des groupes (`hors_groupes` : `{"en_attente",
        "attend_depuis"}`) — des nombres et une date, jamais un titre —, et,
        avec `?fermes=1`, les groupes fermés. 401 sans compte ; 501 : un
        châssis d'avant le circuit ; 503 : la base n'a pas répondu."""
        _, circuit = moteurs()
        if circuit is None:
            return JSONResponse({"error": SANS_CIRCUIT}, status_code=501)
        compte = comptes_core.courant()
        if not compte:
            return JSONResponse({"error": "connexion requise"}, status_code=401)
        admin = bool(compte.get("superadmin"))
        try:
            lus = circuit.groupes(conn_factory, fermes=admin and bool(fermes), **kw())
            attente = circuit.en_attente(conn_factory, **kw()) if admin else {}
        except Exception as e:  # noqa: BLE001
            return muette("groupes illisibles", e, lecture=True)
        out = {"groupes": [groupe_servi(g, admin, attente.get(g["cle"])) for g in lus],
               "admin": admin}
        if admin:
            out["hors_groupes"] = hors_groupes(lus, attente)
        return out

    def un_groupe(circuit, cle):
        attente = circuit.en_attente(conn_factory, **kw())
        return next((groupe_servi(g, True, attente.get(g["cle"])) for g in circuit.groupes(
            conn_factory, fermes=True, **kw()) if g["cle"] == cle), None)

    @app.post("/api/doctrine/groupes")
    async def _creer_groupe(request: Request):
        """Crée un groupe : `{"libelle", "cle"?, "transversal"?}` → 201 le
        groupe (la forme d'un superadmin). Sans `cle`, elle se déduit du
        libellé (`circuit_core.cle_depuis`, la dérivation de la doctrine : un
        libellé dont rien ne se déduit, ou trop long, est refusé) ; elle ne
        changera plus, et ne se
        réutilise pas. Réservé à un superadmin en session de navigateur (403
        sinon) ; 422 : un champ refusé, nommé ; 501, 503 comme ailleurs.
        Journalisé (`acces_log` : « groupe », « <clé> : créé »)."""
        _, circuit = moteurs()
        if circuit is None:
            return JSONResponse({"error": SANS_CIRCUIT}, status_code=501)
        body, refus = await _corps_json(request)
        if refus is not None:
            return refus
        compte, refus = admin_en_session(request)
        if refus is not None:
            return refus
        libelle, cle, transversal = body.get("libelle"), body.get("cle"), body.get("transversal")
        if transversal is not None and not isinstance(transversal, bool):
            return JSONResponse({"error": "transversal : vrai ou faux est attendu"},
                                status_code=422)
        for nom, valeur in (("libelle", libelle), ("cle", cle)):
            if valeur is not None and not isinstance(valeur, str):
                return JSONResponse({"error": "%s : un texte est attendu" % nom},
                                    status_code=422)

        def creer():
            c = cle or circuit.cle_depuis(libelle)
            if not c:
                raise ValueError("libelle : ce nom ne convient pas — à faire : un "
                                 "nom qui commence par une lettre, de deux caractères au moins "
                                 "(ex. Finance)")
            c = circuit.creer_groupe(conn_factory, c, libelle, transversal=bool(transversal),
                                     par=compte["email"], **kw())
            comptes_core.journaliser(conn_factory, compte, "groupe", "%s : créé" % c,
                                     **comptes_kw())
            return un_groupe(circuit, c)

        try:
            return JSONResponse(await run_in_threadpool(creer), status_code=201)
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=422)
        except Exception as e:  # noqa: BLE001
            return muette("groupe non créé", e)

    # Un réglage à la fois : jamais un libellé changé et un responsable refusé
    # dans la même requête.
    _FAMILLES_GROUPE = (("libelle", "transversal", "ferme"), ("responsables", "role"),
                        ("membres",))

    @app.post("/api/doctrine/groupes/{cle}")
    async def _regler_groupe(cle: str, request: Request):
        """Règle un groupe, UN réglage à la fois → 200 le groupe relu :

        - `{"libelle"?, "transversal"?, "ferme"?}` : son nom, son caractère
          transversal, et sa fermeture — `ferme` vrai retire le mandat de ses
          responsables et ses membres (un groupe fermé ne décide plus de
          rien) ; faux le rouvre, sans responsable ; demander l'état où il
          est déjà ne change rien, et ne se journalise pas ;
        - `{"responsables", "role"?}` : la liste ENTIÈRE des numéros de
          comptes actifs qui tiennent le MANDAT du domaine — ils valident les
          demandes du périmètre, le premier qui répond décide, y écrivent du
          « décidé » et peuvent y rendre un tableau officiel ; un compte
          absent de la liste le perd. Vide : le groupe n'a plus de
          responsable, et ses demandes vont au transversal. `role` : le rôle
          que leurs décisions porteront, le même pour tous (« la direction
          commerciale »), jamais un nom — absent, chacun garde le sien ;
          vide, ils n'en portent plus ;
        - `{"membres"}` : la liste entière des numéros de comptes.

        Avec l'une de ces deux listes, `si_inchange` : celle que la page
        montrait. Changée entre-temps : 409, le `groupe` relu, et rien n'est
        enregistré — une page ouverte depuis longtemps ne rend pas un droit
        retiré depuis.

        Réservé à un superadmin en session de navigateur (403 sinon) ; 422 :
        un champ refusé, nommé — `responsable`, le champ d'avant, compris —,
        ou deux réglages dans la même requête ; 501, 503 comme ailleurs.
        Journalisé (`acces_log` : « groupe », « <clé> : <ce qui a changé> » —
        une ligne par responsable nommé ou retiré, avec son adresse, quand on
        ferme le groupe aussi)."""
        _, circuit = moteurs()
        if circuit is None:
            return JSONResponse({"error": SANS_CIRCUIT}, status_code=501)
        body, refus = await _corps_json(request)
        if refus is not None:
            return refus
        compte, refus = admin_en_session(request)
        if refus is not None:
            return refus
        if "responsable" in body:       # une page restée ouverte pendant la mise à jour
            return JSONResponse(
                {"error": "responsable : un groupe peut en avoir plusieurs — à faire : recharger "
                          "la page"}, status_code=422)
        familles = [f for f in _FAMILLES_GROUPE if any(n in body for n in f)]
        if len(familles) != 1 or (familles[0][0] == "responsables" and "responsables" not in body):
            return JSONResponse(
                {"error": "un réglage à la fois — à faire : soit libelle, transversal ou ferme ; "
                          "soit responsables (avec leur role) ; soit membres"}, status_code=422)
        for nom in ("transversal", "ferme"):
            if body.get(nom) is not None and not isinstance(body[nom], bool):
                return JSONResponse({"error": "%s : vrai ou faux est attendu" % nom},
                                    status_code=422)
        for nom in ("libelle", "role"):
            if body.get(nom) is not None and not isinstance(body[nom], str):
                return JSONResponse({"error": "%s : un texte est attendu" % nom},
                                    status_code=422)
        for nom in ("responsables", "membres", "si_inchange"):
            if nom in body and not isinstance(body[nom], list):
                return JSONResponse({"error": "%s : une liste de numéros de comptes est "
                                              "attendue" % nom}, status_code=422)

        def regler():
            """→ ce qui a changé : une ligne du journal chacun."""
            adresse = lambda i: (comptes_core.par_id(conn_factory, i, **comptes_kw())  # noqa: E731
                                 or {}).get("email") or "compte n° %d" % i
            sortis = lambda ids: ["responsable retiré → %s" % adresse(i) for i in ids]  # noqa: E731
            if familles[0][0] == "libelle":
                avant = circuit.groupe(conn_factory, circuit.cle_valide(cle), **kw()) or {}
                apres = circuit.modifier_groupe(conn_factory, cle, libelle=body.get("libelle"),
                                                transversal=body.get("transversal"),
                                                ferme=body.get("ferme"), **kw())
                # Fermer un groupe fermé, renvoyer le même nom : rien n'a changé.
                fait = [dit for dit, neuf, vieux in (
                    ("nom → %s" % apres["libelle"], apres["libelle"], avant.get("libelle")),
                    ("transversal → %s" % ("oui" if apres["transversal"] else "non"),
                     apres["transversal"], avant.get("transversal")),
                    ("fermé" if apres["ferme_le"] else "rouvert",
                     bool(apres["ferme_le"]), bool(avant.get("ferme_le")))) if neuf != vieux]
                return ([", ".join(fait)] if fait else []) + sortis(apres["retires"])
            if familles[0][0] == "membres":
                n = len(circuit.poser_membres(conn_factory, cle, body["membres"], vus=body.get(
                    "si_inchange"), par=compte["email"], **kw()))
                return ["%d membre%s" % (n, "s" if n > 1 else "")]
            change = circuit.nommer_responsables(
                conn_factory, cle, body["responsables"], role=body.get("role"),
                vus=body.get("si_inchange"), par=compte["email"], **kw())
            return (sortis(change["retires"])
                    + ["responsable nommé → %s" % adresse(i) for i in change["nommes"]]
                    + (["rôle → %s" % ((body.get("role") or "").strip() or "aucun")]
                       if change["role"] else []))

        def regler_et_relire():
            try:
                fait, refuse = regler(), None
            except circuit.ListeChangee as e:
                fait, refuse = (), str(e)
            c = circuit.cle_valide(cle)
            for quoi in fait:           # le journal d'abord : relire le groupe peut échouer
                comptes_core.journaliser(conn_factory, compte, "groupe",
                                         ("%s : %s" % (c, quoi))[:190], **comptes_kw())
            g = un_groupe(circuit, c)
            if g is None:
                raise ValueError("groupe : « %s » n'existe pas" % c)
            return JSONResponse({"error": refuse, "groupe": g}, status_code=409) if refuse else (
                JSONResponse(g))

        try:
            return await run_in_threadpool(regler_et_relire)
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=422)
        except Exception as e:  # noqa: BLE001
            return muette("groupe non réglé, ou en partie seulement", e)


def _monter_kpi_sql(
        app, *, _kpis_sql_visibles, _lecteur, _oublier_kpis_sql, _prive_d_un_autre, _verdict,
        bornes_sql, comptes_kw, conn_factory, dialecte, dire_kpi_sql, erreurs_dites, etats_auteurs,
        journal, journaliser, kpis, kpis_sql_dits, meta_db, ouvrir_profil, preuves, racine,
        refus_kpi_sql, visibilite):
    """`GET /api/kpisql`, `POST /api/kpisql` et `POST /api/kpisql/{cle}/retirer` : les KPI en
    SQL, leur écriture et leur retrait. `POST /api/kpisql/{cle}/valider` et
    `POST /api/kpisql/{cle}/validation/retirer` : leur validation
    (`references_core`)."""
    from fastapi.responses import JSONResponse
    from fastapi import Request
    from starlette.concurrency import run_in_threadpool

    def _definition_servie(dc, d, compte):
        """Une définition telle que `GET /api/kpisql` la sert — ce que le
        lecteur lit : sa clé et sa clé servie, son titre, sa forme (et le
        type de carte), sa description, son unité, sa portée, sa requête et
        ses sources (le lecteur les prouve), son auteur tel qu'on le lit
        partout (`auteur_kpi_sql` : « (compte fermé) » quand il l'est), sa
        date, et `modifiable` : son auteur, ou un superadmin — qui la retire,
        ou la remplace en le disant (`remplacer`), jamais sous la signature
        d'un autre. Ni l'identifiant de son auteur, ni son profil, ni sa
        porte. `periode: "serveur"` pour celle qui suit la période (`:debut`
        et `:fin`), comme dans `/api/meta`."""
        kd = kpi_sql_core.kpi_dict(d)
        out = {"id": d.get("id"), "key": kd["key"], "cle": d["cle"], "title": kd["title"],
               "titre": d.get("titre"), "type": kd["type"], "forme": d.get("forme"),
               "description": kd["description"], "unite": d.get("unite"),
               "portee": d.get("portee"), "requete": d.get("requete"),
               "sources": list(d.get("sources") or ()),
               "auteur": auteur_kpi_sql(dc, d, etats_auteurs),
               "cree_le": d.get("cree_le"), "sql": True,
               "modifiable": bool(compte) and (kpi_sql_core._du_compte(d, compte)
                                               or kpi_sql_core._superadmin(compte))}
        if kpi_sql_core.periodique(d):
            out["periode"] = "serveur"
        return out

    @app.get("/api/kpisql")
    def _kpis_sql():
        """Les KPI en SQL que le lecteur lit — ses privés, et les partagés dont
        son profil prouve la requête —, par titre :
        `{"kpis": [définition servie (`_definition_servie`), …], "lisible"}`
        (`_KPIS_SQL_MAX` au plus, `tronque` au-delà). `lisible` faux : la
        base n'a pas répondu — « aucun KPI » et « la liste n'a pas pu être
        lue » ne se disent pas pareil."""
        defns, lisible = _kpis_sql_visibles()
        compte = _lecteur()
        dc = _voisin("doctrine_core")
        out = {"kpis": [_definition_servie(dc, d, compte) for d in defns[:_KPIS_SQL_MAX]],
               "lisible": lisible}
        if len(defns) > _KPIS_SQL_MAX:
            out["tronque"] = True
        return out

    # Les champs qu'un KPI en SQL reçoit du corps — et eux seuls : ni
    # l'auteur, ni son profil, ni la porte ne se déclarent ; le serveur les
    # pose (le compte connecté).
    _CHAMPS_KPI_SQL = ("cle", "titre", "requete", "forme", "description", "unite", "portee")

    def _entree_kpi_sql(body):
        """→ (l'entrée pour `kpi_sql_core.ecrire`, None), ou (None, le refus
        422) : un champ qui n'est pas un texte. La portée absente vaut
        « partage » ; le reste — la forme, les bornes, les secrets —, le
        moteur le juge et le dit."""
        entree = {}
        for nom in _CHAMPS_KPI_SQL:
            valeur = body.get(nom)
            if valeur is not None and not isinstance(valeur, str):
                return None, "%s : un texte est attendu — à faire : l'envoyer en chaîne JSON" % nom
            entree[nom] = valeur
        if not (entree["portee"] or "").strip():
            entree["portee"] = "partage"
        return entree, None

    def _remplacer_du_corps(body):
        """→ (remplacer, None), ou (None, le refus 422) : `remplacer` — un
        superadmin qui écrit sous la clé d'un autre le DIT — est un booléen
        JSON ; absent ou nul, il vaut faux."""
        valeur = body.get("remplacer")
        if valeur is None:
            return False, None
        if not isinstance(valeur, bool):
            return None, ("remplacer : un booléen est attendu — à faire : l'envoyer en JSON (true "
                          "ou false) ; true seulement pour qu'un superadmin remplace le KPI "
                          "partagé d'un autre auteur")
        return valeur, None

    def _titres_lus(profil):
        """Les titres des modules que ce profil LIT — la visibilité de ses
        cartes (`visibilite.filtrer`) : le titre d'un KPI en SQL ne se
        compare qu'à eux (`kpi_sql_core.ecrire`) ; un refus qui citerait un
        module hors de son profil en dirait l'existence. → (titres, None),
        ou (None, la cause) : des droits qui ne se mesurent pas ne jugent
        rien, et l'écriture ne se décide pas sur un « rien ». Un compte sans
        profil : aucun — le moteur le refuse lui-même (« auteur : … »)."""
        if not profil:
            return [], None
        try:
            vus = visibilite.filtrer(profil, kpis)[0]
            cause = None if vus else visibilite.erreur(profil)
        except Exception as e:  # noqa: BLE001 — une mesure qui lève ne juge rien
            vus, cause = [], "%s: %s" % (type(e).__name__, e)
        if cause:
            return None, cause
        return [k.get("title") for k in vus], None

    @app.post("/api/kpisql")
    async def _ecrire_kpi_sql(request: Request):
        """L'écriture d'un KPI en SQL depuis le cockpit — une version de plus,
        jamais une réécriture : `{"cle", "titre", "requete", "forme",
        "description"?, "unite"?, "portee"?, "remplacer"?}` → 201 `{"id",
        "key", "apercu"}` (`apercu` : la charge de l'essai, sous le profil
        de l'auteur). Une seule écriture pour le cockpit et le MCP
        (`kpi_sql_core.ecrire`), et ses refus :

        - 422 : un champ refusé — le message le NOMME, jamais sa valeur
          (vide, trop long, un secret, une adresse, une marque invisible dans
          le titre ou l'unité, une requête qui n'est pas une lecture bornée,
          un titre qui est celui d'un KPI officiel que le profil de
          l'écrivain lit — le seul refus de champ journalisé, « kpi_sql :
          titre » —, une forme que ses lignes ne portent pas, l'essai qui ne
          tourne pas sous le profil de l'auteur, le plafond du jour,
          `remplacer` qui n'est pas un booléen), ou un corps qui n'est pas un
          objet JSON ;
        - 403 : la clé est déjà prise — sa dernière version, retrait
          compris, est d'un autre auteur : privée, partagée ou retirée ; un
          superadmin n'y écrit que sur une version courante partagée qu'il
          prouve lire. Le refus est le même pour tous les cas
          (`kpi_sql_core.CLE_PRISE` : « cle : déjà prise — à faire :
          choisis-en une autre ») : il ne dit ni à qui, ni ce que ce KPI
          fait —, journalisé ; ou une requête venue d'un autre site ;
        - 409 : un superadmin écrit sous la clé d'un autre — sa version
          courante, partagée, qu'il lit — sans `"remplacer": true`
          (`kpi_sql_core.RemplacementNonDit`), journalisé : sa version
          remplacerait celle d'un autre, et la clé deviendrait la sienne ;
          ou la propriété, relue après l'essai, a changé
          (`kpi_sql_core.VersionChangee`), journalisé (« kpi_sql :
          changée ») — sinon le 403 de la clé prise ;
        - 401 : sans compte ; 413 : corps démesuré ;
        - 503 : la base méta n'a pas répondu (`BASE_MUETTE`, l'erreur au
          journal du serveur) ; les droits du profil ne se mesurent pas (le
          titre ne se jugerait pas) ; la preuve de lecture d'un superadmin
          ne se fait pas (`kpi_sql_core.PreuveImpossible`) — journalisés.

        L'auteur est le compte connecté, lu dans la tâche de la requête — son
        profil relu en base par la porte : l'essai tourne sous ce profil
        (`ouvrir_profil`), et le KPI s'y calculera. Une requête qui suit la
        période (`:debut` et `:fin`) s'essaie sur les bornes du raccourci
        par défaut (`bornes_sql`), que la réponse rend (`bornes`, des mois
        AAAA-MM inclus) : l'aperçu vaut pour elles. Écrite, la version se
        journalise (`acces_log` : « kpi_sql », « n° <id> · sql_<cle> ») et
        la lecture gardée des définitions s'oublie : elle se lit à la page
        suivante."""
        body, refus = await _corps_json(request, _CORPS_KPI_SQL_MAX)
        if refus is not None:
            return refus
        # Le compte se lit ICI, dans la tâche de la requête, où la porte l'a posé.
        compte = comptes_core.courant()
        if not compte:
            return JSONResponse({"error": "connexion requise"}, status_code=401)
        entree, faute = _entree_kpi_sql(body)
        if faute is None:
            remplacer, faute = _remplacer_du_corps(body)
        if faute is not None:
            return JSONResponse({"error": faute}, status_code=422)
        profil = compte.get("profil")

        def refuser(statut, message, quoi):
            """Un refus d'écriture, journalisé (« refus », « kpi_sql :
            <quoi> ») : ce qui est refusé, jamais la valeur."""
            comptes_core.journaliser(conn_factory, compte, "refus", "kpi_sql : %s" % quoi,
                                     **comptes_kw())
            return JSONResponse({"error": message}, status_code=statut)

        def ecrire():
            # Le titre ne se compare qu'aux modules que ce profil lit : des
            # droits qui ne se mesurent pas ne jugent rien, rien ne s'écrit.
            titres, cause = _titres_lus(profil)
            if cause is not None:
                if (profil, cause) not in erreurs_dites:
                    erreurs_dites.add((profil, cause))
                    journal("visibilité : profil %s non mesurable — %s" % (profil, cause))
                return refuser(503, _KPI_SQL_SANS_DROITS, "droits")
            mois = bornes_sql()
            try:
                res = kpi_sql_core.ecrire(conn_factory, entree, compte, porte="web",
                                          ouvrir_profil=ouvrir_profil, titres_modules=titres,
                                          preuves=preuves, remplacer=remplacer,
                                          meta_db=meta_db, dialect=dialecte(),
                                          bornes=periode_core.jours(*mois))
            # RemplacementNonDit EST une ValueError : elle passe la première.
            except kpi_sql_core.RemplacementNonDit as e:
                return refuser(409, str(e), "remplacer")
            # VersionChangee aussi : la propriété relue après l'essai a changé
            # — rien n'est écrit, le message ne dit rien de l'autre version.
            except kpi_sql_core.VersionChangee as e:
                return refuser(409, str(e), "changée")
            # PreuveImpossible est une RuntimeError : sans cette clause, elle
            # passerait pour la base méta injoignable. Le détail de la sonde
            # au journal du serveur, une fois par profil et par erreur.
            except kpi_sql_core.PreuveImpossible as e:
                if e.detail and ("preuve", profil, e.detail) not in kpis_sql_dits:
                    kpis_sql_dits.add(("preuve", profil, e.detail))
                    journal("KPI en SQL : preuve impossible sous le profil %s — %s"
                            % (profil, e.detail))
                return refuser(503, str(e), "preuve impossible")
            # La clé déjà prise par un autre auteur : une PermissionError —
            # sans cette clause, elle tomberait dans la panne de base (503).
            except PermissionError as e:
                return refuser(403, str(e), "clé d'un autre auteur")
            except ValueError as e:     # le champ fautif est nommé, jamais sa valeur
                if e.__cause__ is not None:
                    # L'essai n'a pas tourné : son détail (hôte, variable)
                    # reste au journal du serveur.
                    dire_kpi_sql("essai refusé", e.__cause__)
                if str(e) == kpi_sql_core.TITRE_OFFICIEL:
                    return refuser(422, str(e), "titre")
                return JSONResponse({"error": str(e)}, status_code=422)
            _oublier_kpis_sql()         # écrit ici, il se lit à la page suivante
            comptes_core.journaliser(conn_factory, compte, "kpi_sql",
                                     "n° %d · %s" % (res["id"], res["key"]), **comptes_kw())
            out = {"id": res["id"], "key": res["key"], "apercu": res["apercu"]}
            if res.get("bornes"):
                out["bornes"] = list(mois)    # l'essai d'une requête qui suit la période
            return JSONResponse(out, status_code=201)

        try:
            return await run_in_threadpool(ecrire)
        except Exception as e:  # noqa: BLE001 — base méta injoignable
            journal("KPI en SQL : version non écrite — %s: %s" % (type(e).__name__, e))
            return JSONResponse({"error": "KPI non enregistré : " + BASE_MUETTE}, status_code=503)

    @app.post("/api/kpisql/{cle}/retirer")
    def _retirer_kpi_sql(cle: str, request: Request):
        """Retire un KPI en SQL (`cle`, ou sa clé servie `sql_<cle>`) : une
        version de retrait, qui garde ce qui est retiré, par qui, quand
        (`kpi_sql_core.retirer`) → 200 `{"id", "key"}`. Par son AUTEUR ; ou
        par un superadmin qui modère — il retire, il ne réécrit pas —, et
        seulement ce qu'il lit : le KPI privé d'un autre, et une clé
        inconnue, retirée ou difforme → 404 ; un partagé que son profil ne
        prouve pas → 403 (503 quand la preuve ne se fait pas). Tout autre
        compte → 403. Un auto-retrait garde la clé à son auteur ; un
        retrait par un superadmin la lui donne : l'auteur ne republie pas ce
        qu'on a modéré. JSON et même site exigés, comme un corps
        (`_refus_du_corps`) : une page d'un site voisin ne retire rien. Se
        retire la version jugée, et elle seule (`attendue`) : devenue une
        autre entre-temps, 409 (`kpi_sql_core.VersionChangee`), journalisé
        (« kpi_sql : changée »), rien de retiré. 401 sans compte ; 503 base
        muette. Retiré, il se journalise (« kpi_sql », « n° <id> · sql_<cle>
        retiré »)."""
        if _refus_du_corps(request) is not None:
            return JSONResponse({"error": "requête refusée : un KPI en SQL se retire depuis le "
                                          "cockpit (JSON, même site)"}, status_code=403)
        compte = comptes_core.courant()
        if not compte:
            return JSONResponse({"error": "connexion requise"}, status_code=401)
        inconnu = JSONResponse({"error": "KPI inconnu"}, status_code=404)

        def muette(e):
            journal("KPI en SQL : retrait non écrit — %s: %s" % (type(e).__name__, e))
            return JSONResponse({"error": "KPI non retiré : " + BASE_MUETTE}, status_code=503)
        try:
            defn = kpi_sql_core.definition(conn_factory, cle, meta_db=meta_db, dialect=dialecte())
        except ValueError:
            return inconnu              # une clé difforme n'est la clé d'aucun KPI
        except Exception as e:  # noqa: BLE001 — base méta injoignable
            return muette(e)
        if defn is None:
            # Comme le privé d'un autre, ci-dessous : le même 404, la même ligne.
            journaliser("refus", RETRAIT_INCONNU_AU_JOURNAL)
            return inconnu
        key = kpi_sql_core.PREFIXE + defn["cle"]
        if not kpi_sql_core._du_compte(defn, compte):
            if _prive_d_un_autre(defn, compte):
                journaliser("refus", RETRAIT_INCONNU_AU_JOURNAL)
                return inconnu
            if kpi_sql_core._superadmin(compte):
                # Modérer ce qu'on lit : un superadmin ne retire pas à
                # l'aveugle ce que son profil ne prouve pas.
                verdict = _verdict(defn)
                if verdict is not True:
                    return refus_kpi_sql(key, defn, verdict)
        try:
            # La version jugée, et elle seule : devenue une autre entre-temps,
            # rien n'est retiré.
            res = kpi_sql_core.retirer(conn_factory, defn["cle"], compte, porte="web",
                                       attendue=defn["id"], meta_db=meta_db, dialect=dialecte())
        except PermissionError as e:
            journaliser("refus", "kpi_sql : retrait de %s" % key)
            return JSONResponse({"error": str(e)}, status_code=403)
        # VersionChangee EST une ValueError : elle passe avant le 404.
        except kpi_sql_core.VersionChangee as e:
            journaliser("refus", "kpi_sql : changée")
            return JSONResponse({"error": str(e)}, status_code=409)
        except ValueError:
            return inconnu
        except Exception as e:  # noqa: BLE001 — base méta injoignable
            return muette(e)
        if res is None:                 # retiré entre-temps
            return inconnu
        _oublier_kpis_sql()
        journaliser("kpi_sql", "n° %d · %s retiré" % (res["id"], res["key"]))
        return {"id": res["id"], "key": res["key"]}

    async def _sur_la_validation(request, cle, faire, fait, personne=False):
        """`faire(compte, corps)` sur la validation d'un KPI en SQL → `{"key",
        "validation"}`, l'état relu (`references_core.validations`, ou None).
        404 un KPI inconnu ou hors du profil ; 403 sans ce droit, ou une clé
        d'API quand il y faut une `personne` ; 422 un refus dit ; 401, 503
        comme ailleurs. Journalisé, refus compris : le champ refusé, jamais un
        chiffre."""
        body, refus = await _corps_json(request, _CORPS_KPI_SQL_MAX)
        if refus is not None:
            return refus
        compte = comptes_core.courant()
        if not compte:
            return JSONResponse({"error": "connexion requise"}, status_code=401)

        def juger():
            if personne and _hors_session(request):
                journaliser("refus", "kpi_sql : valider")
                return JSONResponse({"error": _HORS_SESSION % ("Ce retrait", "le panneau du KPI")},
                                    status_code=403)
            try:
                res = faire(compte, body)
            except PermissionError as e:
                journaliser("refus", "kpi_sql : valider")
                return JSONResponse({"error": str(e)}, status_code=403)
            except ValueError as e:
                if e.__cause__ is not None:     # le détail d'une panne reste ici
                    dire_kpi_sql("validation refusée", e.__cause__)
                journaliser("refus", "kpi_sql : valider, %s"
                            % champ_refuse(e, references_core.CHAMPS_REFUS))
                return JSONResponse({"error": str(e)}, status_code=422)
            if res is None:
                return JSONResponse({"error": "KPI inconnu, pas validé, ou que votre profil ne "
                                              "voit pas"},
                                    status_code=404)
            journaliser("kpi_sql", "%s %s" % (res["key"], fait))
            try:
                defn = kpi_sql_core.definition(conn_factory, cle, meta_db=meta_db,
                                               dialect=dialecte())
                return {"key": res["key"], "validation": defn and references_core.validations(
                    conn_factory, [defn], root=racine(), meta_db=meta_db,
                    dialect=dialecte()).get(defn["cle"])}
            except Exception as e:  # noqa: BLE001 — l'écriture, elle, est faite
                dire_kpi_sql("validation enregistrée, sa relecture échoue", e)
                return JSONResponse({"error": "c'est enregistré, mais la base ne répond plus — à "
                                              "faire : recharger la page"}, status_code=503)

        try:
            return await run_in_threadpool(juger)
        except Exception as e:  # noqa: BLE001 — la base méta, ou la preuve de lecture
            journal("KPI en SQL : validation — %s: %s" % (type(e).__name__, e))
            return JSONResponse({"error": "rien n'est enregistré : la base n'a pas répondu"},
                                status_code=503)

    @app.post("/api/kpisql/{cle}/valider")
    async def _valider_kpi_sql(cle: str, request: Request):
        """Valide un KPI en SQL : `{"valeur", "debut", "fin"?, "origine"}`, le
        chiffre connu, ses mois (AAAA-MM) et d'où il vient
        (`references_core.valider`). S'il ne tombe pas juste, 422 avec les
        deux chiffres."""
        return await _sur_la_validation(request, cle, lambda compte, body: references_core.valider(
            conn_factory, cle, body, compte, porte="web", preuves=preuves, ouvrir=ouvrir_profil,
            meta_db=meta_db, dialect=dialecte()), "validé")

    @app.post("/api/kpisql/{cle}/validation/retirer")
    async def _retirer_validation(cle: str, request: Request):
        """Retire la validation d'un KPI en SQL (`references_core.retirer`) :
        une personne, dans son navigateur, jamais une clé d'API."""
        return await _sur_la_validation(request, cle, lambda compte, _: references_core.retirer(
            conn_factory, cle, compte, porte="web", preuves=preuves, meta_db=meta_db,
            dialect=dialecte()), ": validation retirée", personne=True)


_DONNEES_RESERVEES = ("ces pages sont réservées au responsable de la BI — à faire : demander ce "
                      "droit à un superadmin (Administration › Comptes)")


def _monter_donnees(app, *, _ce_qui_lit, comptes_kw, conn_factory, invalider, journal,
                    ouvrir_profil, racine):
    """`GET /api/donnees`, `GET /api/donnees/{table}` et ses `versions`, `POST
    /api/donnees/{table}` : ce que veulent dire les tables et leurs champs (`champs_core`), sous
    le profil du compte connecté. Pour qui fait évoluer la BI ; un superadmin qui n'en est pas
    responsable les lit seulement.

    Une table CALCULÉE (`tables_calculees_core`) se publie par Claude. Ici, ses `calculs`, son
    retrait (`retirer`, à un superadmin aussi), et le retour à une version passée, qui la remet
    aussi en service (`reprendre`) ; et l'accord d'un superadmin sur une demande (`POST
    /api/donnees/demandes/{version}/autoriser` et `refuser`), donné dans une session de
    navigateur, depuis la page « Demandes ». Chacun fait relire les droits (`invalider`) : des
    cartes partent ou reviennent."""
    from fastapi import Request
    from fastapi.responses import JSONResponse
    from starlette.concurrency import run_in_threadpool

    def muettes(quoi, e, dit="la base n'a pas répondu"):
        """503 : `dit` à la page, l'erreur au journal du serveur."""
        journal("données : %s — %s: %s" % (quoi, type(e).__name__, e))
        return JSONResponse({"error": dit}, status_code=503)

    def lire(quoi, lecture_de):
        """`lecture_de(lecture, modifiable)` sous le profil du compte : 401
        sans compte, 403 sans ce droit, 404 pour ce que ce profil ne lit pas
        (None), 503 une base muette."""
        compte = comptes_core.courant()
        if not compte:
            return JSONResponse({"error": "connexion requise"}, status_code=401)
        try:
            modifiable = comptes_core.tient_la_bi(conn_factory, compte, **comptes_kw())
            if not (modifiable or compte.get("superadmin")):
                return JSONResponse({"error": _DONNEES_RESERVEES}, status_code=403)
            with champs_core.Lecture(compte.get("profil"), ouvrir_profil, racine()) as lecture:
                out = lecture_de(lecture, modifiable)
        except Exception as e:  # noqa: BLE001 — l'entrepôt, ou la base méta
            return muettes(quoi, e)
        if out is None:
            return JSONResponse({"error": "table ou champ inconnu, ou que votre profil ne lit pas"},
                                status_code=404)
        return out

    def calculee_de(lecture, table):
        """La table calculée de cette adresse, si ce lecteur la lit
        (`de_l_entrepot`), ou None."""
        return tables_calculees_core.de_l_entrepot(conn_factory, lecture, **comptes_kw()).get(
            tuple(table.lower().split(".", 1)))

    def nom_calcule(table):
        """Le nom d'une table calculée dans une adresse, ou ''."""
        nom, prefixe = table.lower().partition(".")[2], tables_calculees_core.PREFIXE
        return nom[len(prefixe):] if nom.startswith(prefixe) else ""

    @app.get("/api/donnees")
    def _donnees():
        """→ `{"tables": [{"table", "nom", "description", "masque", "par",
        "le", "champs" (combien), "calculee", "erreur"}], "retirees",
        "modifiable"}` : les tables que le profil du compte lit
        (`champs_core.sommaire`), et les tables calculées qu'il peut remettre en
        service (`tables_calculees_core`). Celles qui attendent un accord sont
        dans « Demandes » (`/api/demandes`)."""
        def liste(lecture, modifiable):
            kw = comptes_kw()
            calculees = tables_calculees_core.de_l_entrepot(conn_factory, lecture, **kw)
            tables = champs_core.sommaire(conn_factory, lecture, **kw)
            for t in tables:
                c = calculees.get(tuple(t["table"].lower().split(".", 1)))
                t.update(calculee=c is not None, erreur=c and c["erreur"])
            return {"tables": tables, "modifiable": modifiable,
                    "retirees": tables_calculees_core.retirees(conn_factory, lecture, **kw)
                    if modifiable else []}
        return lire("les tables n'ont pas pu être lues", liste)

    @app.get("/api/donnees/{table}")
    def _table(table: str):
        """→ une table et ses champs (`champs_core.decrite`), `modifiable`,
        et `calcul` : None, ou comment elle se calcule
        (`tables_calculees_core.fiche`), `lue_par`, ce qui la lit, et
        `retirable` : ce compte peut la retirer."""
        def detail(lecture, modifiable):
            c = calculee_de(lecture, table)
            lue = champs_core.decrite(conn_factory, lecture, table, **comptes_kw())
            return lue and dict(lue, modifiable=modifiable, calcul=c and dict(
                tables_calculees_core.fiche(c, lecture, racine()),
                lue_par=_ce_qui_lit(lue["table"]),
                retirable=modifiable or bool(comptes_core.courant().get("superadmin"))))
        return lire("cette table n'a pas pu être lue", detail)

    @app.get("/api/donnees/{table}/calculs")
    def _calculs(table: str):
        """→ `{"versions": [{"id", "le", "par", "autorisee_par",
        "requete"}]}` : les versions qu'une table calculée a eues avant celle
        d'aujourd'hui, dont ce profil lit toutes les tables, la plus récente
        d'abord."""
        def passe(lecture, _modifiable):
            c = calculee_de(lecture, table)
            return c and {"versions": [v for v in tables_calculees_core.passees(
                conn_factory, c["version"]["nom"], lecture, **comptes_kw())
                if v["id"] != c["version"]["id"]]}
        return lire("ses versions n'ont pas pu être lues", passe)

    def calculer(quoi, faire):
        """`faire(compte)` sur une table calculée, et sa réponse : 403 sans
        ce droit, 404 pour ce que ce compte ne lit pas (None), 409 quand
        elle a changé entre-temps, 422 un refus dit, 503 une base muette."""
        compte = comptes_core.courant()
        try:
            res = faire(compte)
        except PermissionError as e:
            comptes_core.journaliser(conn_factory, compte, "refus", "table calculée : droit",
                                     **comptes_kw())
            return JSONResponse({"error": str(e)}, status_code=403)
        except (tables_calculees_core.Occupee, tables_calculees_core.DemandeDepassee) as e:
            return JSONResponse({"error": str(e)}, status_code=409)
        except ValueError as e:
            if e.__cause__ is not None:         # le détail d'une panne reste ici
                journal("données : %s — %s: %s" % (quoi, type(e.__cause__).__name__,
                                                   e.__cause__))
            return JSONResponse({"error": str(e)}, status_code=422)
        except Exception as e:  # noqa: BLE001 — l'entrepôt, ou la base méta
            # `quoi` (« autorisée ») dirait que c'est fait : personne ne le sait.
            return muettes(quoi, e, "la base n'a pas répondu — à faire : recharger la page pour "
                                    "voir si c'est fait")
        if res is None:
            return JSONResponse({"error": "table ou version inconnue, ou que votre profil ne lit "
                                          "pas"},
                                status_code=404)
        comptes_core.journaliser(conn_factory, compte, "table_calculee",
                                 tables_calculees_core.journal(res) if "etat" in res else
                                 "%s : %s" % (res["table"], quoi), **comptes_kw())
        invalider()
        return res

    async def decider(request, version, quoi, decision, *champs):
        """L'accord d'un superadmin, ou son refus : une personne, devant son
        navigateur — jamais une clé d'API. `champs` : ceux du corps que la
        décision reçoit."""
        body, refus = await _corps_json(request, _CORPS_CHAMPS_MAX)
        if refus is not None:
            return refus
        if not comptes_core.courant():
            return JSONResponse({"error": "connexion requise"}, status_code=401)
        if _hors_session(request):
            return JSONResponse({"error": _HORS_SESSION % ("Cet accord", "« Demandes »")},
                                status_code=403)
        return await run_in_threadpool(calculer, quoi, lambda compte: decision(
            conn_factory, version, compte, root=racine(), **comptes_kw(),
            **{nom: body.get(nom) for nom in champs}))

    @app.post("/api/donnees/demandes/{version}/autoriser")
    async def _autoriser_table(version: int, request: Request):
        """Accorde une table calculée telle que la page l'a montrée
        (`tables_calculees_core.autoriser`) → `{"table", "lignes",
        "en_place"}`."""
        return await decider(request, version, "autorisée", tables_calculees_core.autoriser)

    @app.post("/api/donnees/demandes/{version}/refuser")
    async def _refuser_table(version: int, request: Request):
        """La refuse, `{"raison"}` : son auteur la lira ; ou l'annule quand elle est à
        soi (`tables_calculees_core.refuser`) → `{"table"}`."""
        return await decider(request, version, "refusée", tables_calculees_core.refuser, "raison")

    @app.post("/api/donnees/{table}/reprendre")
    async def _reprendre_table(table: str, request: Request):
        """Remet en service une version passée d'une table calculée, en
        place ou retirée : `{"version"}` → ce que rend
        `tables_calculees_core.reprendre`."""
        body, refus = await _corps_json(request, _CORPS_CHAMPS_MAX)
        if refus is not None:
            return refus
        if not comptes_core.courant():
            return JSONResponse({"error": "connexion requise"}, status_code=401)
        return await run_in_threadpool(calculer, "remise en service", lambda compte: (
            tables_calculees_core.reprendre(conn_factory, nom_calcule(table), body.get("version"),
                                            compte, root=racine(), **comptes_kw())))

    @app.post("/api/donnees/{table}/retirer")
    async def _retirer_table(table: str, request: Request):
        """Retire une table calculée que ce compte lit
        (`tables_calculees_core.retirer`) → `{"table"}`."""
        _, refus = await _corps_json(request, _CORPS_CHAMPS_MAX)
        if refus is not None:
            return refus
        if not comptes_core.courant():
            return JSONResponse({"error": "connexion requise"}, status_code=401)

        def retirer(compte):
            with champs_core.Lecture(compte.get("profil"), ouvrir_profil, racine()) as lecture:
                c = calculee_de(lecture, table)
            return c and tables_calculees_core.retirer(conn_factory, c["version"]["nom"], compte,
                                                       **comptes_kw())
        return await run_in_threadpool(calculer, "retirée", retirer)

    @app.get("/api/donnees/{table}/versions")
    def _versions_du_champ(table: str, champ: str = ""):
        """→ `{"versions": [...]}` : l'historique d'un champ, ou de la table
        sans `champ`, tel que ce profil le lit (`champs_core.historique`)."""
        def passe(lecture, _modifiable):
            lues = champs_core.historique(conn_factory, lecture, table, champ, **comptes_kw())
            return None if lues is None else {"versions": lues}
        return lire("cet historique n'a pas pu être lu", passe)

    @app.post("/api/donnees/{table}")
    async def _ecrire_champs(table: str, request: Request):
        """Ce que veulent dire une table et ses champs (`champs_core.ecrire`,
        la même écriture que le MCP) : `{"nom"?, "description"?, "masque"?,
        "champs"?: [...]}` → `{"table", "ecrits", "inchanges",
        "remplaces", "liens", "calculs"}`. 422 : le champ refusé, nommé, jamais sa valeur ; 403 :
        le compte n'est pas responsable de la BI, journalisé, ou une requête
        d'un autre site ; 401 sans compte ; 413 un corps démesuré ; 503 une
        base muette. Écrit, il se journalise : la table et ses champs, jamais
        un texte."""
        body, refus = await _corps_json(request, _CORPS_CHAMPS_MAX)
        if refus is not None:
            return refus
        compte = comptes_core.courant()
        if not compte:
            return JSONResponse({"error": "connexion requise"}, status_code=401)

        def ecrire():
            try:
                res = champs_core.ecrire(conn_factory, table, body, compte, porte="web",
                                         ouvrir_profil=ouvrir_profil, root=racine(),
                                         **comptes_kw())
            except champs_core.PasResponsable as e:
                comptes_core.journaliser(conn_factory, compte, "refus", "champs : droit",
                                         **comptes_kw())
                return JSONResponse({"error": str(e)}, status_code=403)
            except ValueError as e:
                if e.__cause__ is not None:     # le détail d'une panne reste ici
                    journal("données : essai refusé — %s: %s" % (type(e.__cause__).__name__,
                                                                e.__cause__))
                return JSONResponse({"error": str(e)}, status_code=422)
            if res["ecrits"]:
                comptes_core.journaliser(conn_factory, compte, "champs", champs_core.journal(res),
                                         **comptes_kw())
            return res

        try:
            return await run_in_threadpool(ecrire)
        except Exception as e:  # noqa: BLE001
            return muettes("rien n'est enregistré", e,
                           "rien n'est enregistré : la base n'a pas répondu")


def _monter_tableaux(
        app, *, _espace_servi, _lecture_des_cartes, _tableau_servi, _verifies, au_mieux, comptes_kw,
        conn_factory, dialecte, dire_une_fois, journal, kpi_par_cle, meta_db, racine):
    """Les tableaux et « Mon espace » : `GET` et `POST /api/tableaux`, `PUT` et `DELETE
    /api/tableaux/{tid}`, `POST /api/tableaux/{tid}/officiel`, `POST /api/espace/cartes`,
    `DELETE /api/espace/cartes/{cle}`, et leur ordre : `PUT /api/espace/ordre`, `PUT
    /api/tableaux/{tid}/ordre`."""
    from fastapi.responses import JSONResponse
    from fastapi import Request
    from starlette.concurrency import run_in_threadpool

    # Chaque écriture : le compte connecté (lu dans la tâche de la requête,
    # jamais le corps), le corps lu borné, du même site, en JSON
    # (`_corps_json` ; un `DELETE`, sans corps, le même site), le travail dans
    # le fil (`run_in_threadpool`). Les cartes qu'elle apporte se jugent sous
    # le profil de ce compte (`permises` : une clé inconnue et une clé hors
    # de son profil reçoivent le même refus) ; chaque refus se journalise
    # (« refus », « tableau : <motif> »), chaque geste aussi (« tableau »),
    # jamais un titre — celui d'un tableau personnel ne regarde pas
    # l'administration.
    def _refus_tableau(compte, statut, message, motif, **extra):
        """Un refus d'un geste sur un tableau, journalisé (« refus »,
        « tableau : <motif> » — le champ, « droit », « inconnu »,
        « conflit » ou « droits » ; jamais une valeur)."""
        comptes_core.journaliser(conn_factory, compte, "refus", "tableau : %s" % motif,
                                 **comptes_kw())
        return JSONResponse(dict({"error": message}, **extra), status_code=statut)

    def _entree_tableau(body, champs):
        """Les `champs` d'un geste, et eux seuls : ni le propriétaire, ni
        « Mon espace », ni l'officialisation ne se déclarent — le serveur les
        pose. Un champ de texte qui n'en est pas un : ValueError qui le
        nomme. Les cartes : une liste, ou « a, b » (le moteur les juge).
        `version` : celle que la lecture du tableau a rendue — le moteur la
        juge (un entier, ou rien). `retirer_masquees`, un booléen STRICT —
        true, false, ou absent ; toute autre valeur (null, "true", 1…) :
        ValueError qui le nomme."""
        entree = {}
        for nom in champs:
            valeur = body.get(nom)
            if nom == "retirer_masquees":
                if nom in body and not isinstance(valeur, bool):
                    raise ValueError("retirer_masquees : vrai ou absent — à faire : true pour "
                                     "retirer les cartes que tu ne vois pas, sinon ne l'envoie pas")
                entree[nom] = valeur is True
                continue
            if (nom not in ("cartes", "version") and valeur is not None
                    and not isinstance(valeur, str)):
                raise ValueError("%s : un texte est attendu — à faire : l'envoyer en chaîne JSON"
                                 % nom)
            entree[nom] = valeur
        return entree

    def _sans_droits_pour(compte, L, cles):
        """Le 503 d'un geste qui apporte des cartes (`cles`) qui ne se jugent
        pas — la mesure des droits du profil en panne (toute carte nouvelle),
        ou une carte sans verdict (une clé `sql_` dont la preuve ne se fait
        pas, des définitions illisibles) : « pas une carte que ton profil
        voit » dirait faux —, ou None. Jugé UNE fois (`L`, la lecture de la
        requête : ses preuves faites d'abord, `L.prouver`) ; la cause, au
        journal du serveur, une fois."""
        if not cles:
            return None
        motif = L.erreur or next((L.raison(c) for c in cles if L.verdict(c) is None), None)
        if not motif:
            return None
        return _refus_tableau(compte, 503, _TABLEAU_SANS_DROITS % motif, "droits")

    def _tableau_du_lecteur(compte, tid, L):
        """Le tableau `tid` tel que ce compte le LIT (`tableaux_core.tableau`),
        ses cartes prouvées ensemble (`L`) — ou `TableauInconnu` : inconnu,
        supprimé, personnel à un autre, ou le tableau d'un autre dont il ne
        voit aucune carte (`tableau_au_lecteur`) : la même réponse pour
        tous — son existence ne se révèle pas —, avant tout autre refus."""
        t = tableaux_core.tableau(conn_factory, tid, compte, **comptes_kw())
        if t is not None:
            L.prouver(t.get("cartes"))
        if t is None or not tableau_au_lecteur(t, compte, L.verdict, L.connue):
            raise tableaux_core.TableauInconnu(tableaux_core._numero(tid))
        return t

    def _domaine_change(avant, valeur, compte):
        """Le domaine NOUVEAU d'un officiel que `PUT` déplace, ou None
        (absent, blanc, ou le même). Qui n'est pas son propriétaire est
        refusé ICI, avant tout (PermissionError) — ni la forme du domaine ni
        la portée du tableau ne se jugent pour lui. Seul un officiel a un
        domaine (ValueError) ; son propriétaire tient un mandat actif sur le
        nouveau, jugé AVANT toute écriture (PermissionError) — sans lui, ni
        le titre ni les cartes ne changent."""
        if not tableaux_core._donne(valeur):
            return None
        if avant.get("proprietaire_id") != int(compte["id"]):
            raise tableaux_core._refus_autre_compte(avant["id"])
        domaine = tableaux_core._domaine(valeur)
        if avant.get("portee") != "officiel":
            raise ValueError("domaine : seul un tableau officiel a un domaine — à faire : « Rendre "
                             "officiel » le lui donne, sous ton mandat")
        if domaine == avant.get("domaine"):
            return None
        tableaux_core._exiger_mandat(conn_factory, compte, domaine, None, meta_db, dialecte(),
                                     officiel=avant.get("domaine") or "")
        return domaine

    def _geste(compte, faire, a_neuf=False):
        """`faire(L)` — le geste, dans le fil, sous LE jugement des cartes de
        ce compte, le temps de la requête (`_lecture_des_cartes` ; `a_neuf` :
        les définitions des KPI en SQL relues en base) ; les refus du moteur
        rendus sous leur statut, journalisés : 422 un champ (des cartes non
        calibrées : `{"error", "cles"}`, celles que le lecteur voit — mais
        503 quand l'une ne se juge pas : « que ton profil ne voit pas » dirait faux),
        409 un geste croisé ou une version dépassée, 404 un tableau qu'il ne
        lit pas (`_tableau_du_lecteur`), 403 un droit. Le reste lève : la
        base méta (503, `_executer`)."""
        L = _lecture_des_cartes(compte, a_neuf=a_neuf)
        try:
            return faire(L)
        # NonCalibrees et Conflit SONT des ValueError : elles passent d'abord.
        except tableaux_core.NonCalibrees as e:
            douteuses = [c for c in e.cles if L.verdict(c) is None]
            if douteuses:
                return _refus_tableau(compte, 503, _TABLEAU_SANS_DROITS % L.raison(douteuses[0]),
                                      "droits")
            message, cles = refus_non_calibrees(e, L.visible)
            return _refus_tableau(compte, 422, message, "cartes", cles=cles)
        except tableaux_core.Conflit as e:
            return _refus_tableau(compte, 409, str(e), "conflit")
        except tableaux_core.TableauInconnu as e:
            return _refus_tableau(compte, 404, str(e), "inconnu")
        # Un droit (propriétaire, mandat) : sans cette clause, la
        # PermissionError tomberait dans la panne de base (503).
        except PermissionError as e:
            return _refus_tableau(compte, 403, str(e), "droit")
        except ValueError as e:     # le champ fautif est nommé, jamais sa valeur
            return _refus_tableau(compte, 422, str(e), champ_refuse(e, CHAMPS_TABLEAU))

    async def _executer(compte, faire, quoi, a_neuf=False):
        """`_geste` dans le fil (`run_in_threadpool`) ; la base muette → 503
        (`BASE_MUETTE`), l'erreur au journal du serveur."""
        try:
            return await run_in_threadpool(_geste, compte, faire, a_neuf)
        except Exception as e:  # noqa: BLE001 — base méta injoignable
            journal("tableaux : %s — %s: %s" % (quoi, type(e).__name__, e))
            return JSONResponse({"error": "%s : %s" % (quoi, BASE_MUETTE)}, status_code=503)

    async def _debut(request, avec_corps=True):
        """→ `(compte, corps, None)`, ou `(None, None, la réponse de refus)` :
        le corps lu borné, du même site, en JSON (`_corps_json` : 403, 413,
        422) — sans corps, le même site (403) ; 401 sans compte lu. Le
        compte se lit ICI, dans la tâche de la requête, où la porte l'a
        posé."""
        body = None
        if avec_corps:
            body, refus = await _corps_json(request, _CORPS_TABLEAU_MAX)
            if refus is not None:
                return None, None, refus
        elif _d_un_autre_site(request):
            return None, None, JSONResponse({"error": "requête venue d'un autre site : refusée"},
                                            status_code=403)
        compte = comptes_core.courant()
        if not compte:
            return None, None, JSONResponse({"error": "connexion requise"}, status_code=401)
        return compte, body, None

    @app.get("/api/tableaux")
    def _tableaux():
        """Les tableaux que le compte lit — les siens, et les partagés et
        officiels de tous —, officiels d'abord, puis partagés, puis
        personnels, par titre : `{"tableaux": [un tableau servi
        (`_tableau_servi`)…], "espace": {"id", "cartes", "masquees",
        "version"} | null, "mandats": [les domaines de ses mandats actifs],
        "entreprise": il est responsable de la BI, et engage toute
        l'entreprise, "calibrees": [les cartes qu'il voit et qu'un chiffre
        connu confirme]}` — `_TABLEAUX_MAX` au plus (`tronque` au-delà).
        Chaque tableau ne montre que les cartes que ce lecteur voit, et
        compte les autres ; celui d'un autre dont il ne voit AUCUNE carte
        n'y est pas (un superadmin voit
        les partagés et officiels qu'il pourrait supprimer : il modère), ni
        le personnel d'un autre compte, même pour un superadmin — et quand
        l'un d'eux n'a été retenu que faute de verdict (la mesure de ses
        droits en panne), la liste le dit : `"mesure": "indisponible"`, sans
        un nombre ; un officiel se vérifie ici, à chaque lecture (`engage`,
        `suspendu` ; ses nombres à qui voit toutes ses cartes). 401 sans
        compte ; 503 base muette (`BASE_MUETTE`, l'erreur au journal du
        serveur). Lecture seule : aucune table ne se crée, rien ne
        s'écrit."""
        compte = comptes_core.courant()
        if not compte:
            return JSONResponse({"error": "connexion requise"}, status_code=401)
        kw = comptes_kw()
        try:
            liste = tableaux_core.lister(conn_factory, compte, **kw)
            esp = tableaux_core.espace(conn_factory, compte, **kw)
        except Exception as e:  # noqa: BLE001 — base méta injoignable
            dire_une_fois("tableaux (base méta)", e)
            return JSONResponse({"error": BASE_MUETTE}, status_code=503)
        L = _lecture_des_cartes(compte)
        L.prouver([c for t in liste for c in t.get("cartes") or ()]
                  + list((esp or {}).get("cartes") or ()))
        liste, retenus = tableaux_au_lecteur(liste, compte, L.verdict, L.connue)
        servis = liste[:_TABLEAUX_MAX]
        verdicts = _verifies(servis)
        dc = _voisin("doctrine_core")
        mandats = au_mieux("mandats (base méta)", lambda: list(dict.fromkeys(
            m["domaine"] for m in dc.mandats(conn_factory, compte_id=compte["id"], **kw)
            if m.get("domaine"))), [])
        out = {"tableaux": [_tableau_servi(t, L, verdicts) for t in servis],
               "espace": _espace_servi(esp, L), "mandats": mandats,
               "entreprise": au_mieux("le responsable de la BI (base méta)", lambda:
                                      comptes_core.tient_la_bi(conn_factory, compte, **kw), False),
               "calibrees": calibrees_au_lecteur(racine(), kpi_par_cle, L, conn_factory, **kw)}
        if len(liste) > _TABLEAUX_MAX:
            out["tronque"] = True
        if retenus:
            out["mesure"] = "indisponible"
        return out

    @app.post("/api/tableaux")
    async def _composer_tableau(request: Request):
        """Compose un tableau : `{"titre", "cartes", "portee"?}` → 201
        `{"tableau"}` (servi à son auteur). Le propriétaire est le compte
        connecté ; la portée, personnel (par défaut) ou partage — un tableau
        devient officiel par `POST /api/tableaux/{id}/officiel`. Chaque carte
        est une clé que son profil lit (sinon 422, le même refus pour une clé
        inconnue). 422 un champ (titre — qui, partagé, ne dit pas
        « officiel » —, cartes, portée, plafond : les tableaux vivants, ou les
        créations des 24 dernières heures) ; 401 ; 403 autre site ; 413 ; 503
        base muette, ou des cartes qui ne se jugent pas
        (les droits du profil non mesurables, une clé `sql_` sans verdict).
        Journalisé (« tableau », « n° <id> créé (<portée>) »)."""
        compte, body, refus = await _debut(request)
        if refus is not None:
            return refus

        def faire(L):
            entree = _entree_tableau(body, ("titre", "cartes", "portee"))
            cartes = tableaux_core._cartes(entree["cartes"])
            L.prouver(cartes)
            refus = _sans_droits_pour(compte, L, cartes)
            if refus is not None:
                return refus
            t = tableaux_core.creer(conn_factory, entree, compte, permises=L.visible,
                                    **comptes_kw())
            comptes_core.journaliser(conn_factory, compte, "tableau", "n° %d créé (%s)"
                                     % (t["id"], "partagé" if t["portee"] == "partage"
                                        else t["portee"]), **comptes_kw())
            return JSONResponse({"tableau": _tableau_servi(t, L)}, status_code=201)

        return await _executer(compte, faire, "tableau non composé")

    @app.put("/api/tableaux/{tid}")
    async def _modifier_tableau(tid: str, request: Request):
        """Modifie un tableau de son propriétaire : `{"titre"?, "cartes"?,
        "portee"?, "domaine"?, "retirer_masquees"?, "version"?}` → 200
        `{"tableau"}` ; un champ absent, null ou blanc ne change pas
        (`"cartes": []` vide ce que l'auteur voit ; celles hors de son
        profil restent — `retirer_masquees` pour les retirer). `version` :
        celle que la lecture a rendue — dépassée, 409, et rien ne s'écrit
        par-dessus ce que le client n'a pas vu ; sans elle, la version de la
        lecture sur laquelle CE serveur a calculé les cartes (le tableau
        changé entre-temps : 409, pas une liste calculée sur un état
        périmé). Les cartes reçues sont celles
        que l'auteur VOIT, dans son ordre : le socle y RAJOUTE, à leur place,
        celles du tableau hors de son profil (`garder_masquees`) — il ne les
        connaît pas, elles restent. `"retirer_masquees": true` les RETIRE au
        contraire (un booléen strict : true, false ou absent — 422 sinon) :
        les cartes écrites sont celles qu'il envoie, ou, sans `cartes`,
        celles du tableau qu'il voit, dans l'ordre ; les autres quittent le
        tableau pour TOUS ses lecteurs, sans qu'aucune se nomme — réponse,
        journal, message —, sur un « non » SÛR seulement, chaque carte jugée
        une fois, sur les définitions des KPI en SQL RELUES en base (503
        quand l'une ne se juge pas : ce qu'on n'a pas su juger ne part pas).
        Un officiel se modifie sous mandat sur son domaine — sans domaine,
        par le responsable de la BI —, et ses cartes restent validées (422
        `{"error", "cles"}` sinon) ; `domaine` le déplace vers un autre
        domaine, sous mandat sur les deux, et jamais par une clé d'API (403,
        comme `officiel`). Qui n'en est pas le propriétaire
        reçoit 403 juste après la lecture du tableau, AVANT tout jugement de
        ses cartes : sa réponse ne dit rien de ce que le tableau porte. « Mon
        espace » (par son numéro) ne change que ses cartes. 404 : un tableau
        qu'il ne lit pas (`_tableau_du_lecteur`) ; 403 : pas le propriétaire,
        pas de mandat ; 409 : un geste croisé, une version dépassée ; 422 ;
        401 ; 413 ; 503. Journalisé (« n° <id> modifié (<champs>) »)."""
        compte, body, refus = await _debut(request)
        if refus is not None:
            return refus

        def faire(L):
            entree = _entree_tableau(body, ("titre", "cartes", "portee", "domaine",
                                            "retirer_masquees", "version"))
            kw = comptes_kw()
            avant = _tableau_du_lecteur(compte, tid, L)
            # Le propriétaire seul : refusé ICI, avant de juger une carte —
            # qu'une clé soit ou non au tableau, la réponse est la même.
            if avant.get("proprietaire_id") != int(compte["id"]):
                raise tableaux_core._refus_autre_compte(avant["id"])
            domaine = _domaine_change(avant, entree["domaine"], compte)
            if domaine is not None and _hors_session(request):
                raise PermissionError("domaine : une clé d'API ne change pas ce qu'un tableau "
                                      "officiel engage — à faire : composer un autre tableau avec "
                                      "ses cartes ; une personne le rend officiel, au cockpit")
            donnees = (tableaux_core._cartes(entree["cartes"])
                       if tableaux_core._donne(entree["cartes"]) else None)
            nouvelles = [c for c in donnees or () if c not in avant["cartes"]]
            L.prouver(nouvelles)
            refus = _sans_droits_pour(compte, L, nouvelles)
            if refus is not None:
                return refus
            # Les cartes se calculent sur CETTE lecture : sans version du
            # client, c'est la sienne qui garde l'écriture.
            change = {"titre": entree["titre"], "portee": entree["portee"],
                      "version": (entree["version"] if entree["version"] is not None
                                  else avant["version"])}
            if entree["retirer_masquees"]:
                change["cartes"], _, indecises = retirer_masquees(avant["cartes"], donnees,
                                                                  L.verdict, L.connue)
                if indecises:
                    return _refus_tableau(compte, 503,
                                          _TABLEAU_SANS_DROITS % L.raison(indecises[0]), "droits")
            elif donnees is not None:
                change["cartes"] = garder_masquees(avant["cartes"], donnees, L.masquee)
            calibrees = (calibrees_au_lecteur(racine(), kpi_par_cle, L, conn_factory, **kw)
                         if avant["portee"] == "officiel" else None)
            t = tableaux_core.modifier(conn_factory, avant["id"], change, compte,
                                       calibrees=calibrees, permises=L.visible, **kw)
            if domaine is not None:
                t = tableaux_core.officialiser(conn_factory, avant["id"], compte, domaine,
                                               calibrees, version=t["version"], **kw)
            faits = [c for c in ("titre", "cartes", "portee", "domaine")
                     if t.get(c) != avant.get(c)]
            comptes_core.journaliser(conn_factory, compte, "tableau", "n° %d modifié (%s)"
                                     % (t["id"], ", ".join(faits) or "rien"), **comptes_kw())
            return {"tableau": _tableau_servi(t, L)}

        # Retirer pour tous se juge sur les définitions des KPI en SQL relues.
        return await _executer(compte, faire, "tableau non modifié",
                               a_neuf=body.get("retirer_masquees") is True)

    @app.delete("/api/tableaux/{tid}")
    async def _supprimer_tableau(tid: str, request: Request):
        """Retire un tableau (suppression douce : sa ligne reste) → 200
        `{"ok", "id"}`. Son propriétaire, ou un superadmin qui modère un
        tableau qu'il lit — il le retire, il ne le réécrit pas. 404 : un
        tableau qu'il ne lit pas (`_tableau_du_lecteur`), superadmin compris ;
        403 : un autre compte, ou une requête d'un autre site ; 401 ; 503.
        Journalisé (« n° <id> supprimé », « (modération) » quand ce n'est pas
        le sien)."""
        compte, _, refus = await _debut(request, avec_corps=False)
        if refus is not None:
            return refus

        def faire(L):
            _tableau_du_lecteur(compte, tid, L)
            s = tableaux_core.supprimer(conn_factory, tid, compte, **comptes_kw())
            modere = s.get("proprietaire_id") != int(compte["id"])
            comptes_core.journaliser(conn_factory, compte, "tableau", "n° %d supprimé%s"
                                     % (s["id"], " (modération)" if modere else ""),
                                     **comptes_kw())
            return {"ok": True, "id": s["id"]}

        return await _executer(compte, faire, "tableau non supprimé")

    @app.post("/api/tableaux/{tid}/officiel")
    async def _officialiser_tableau(tid: str, request: Request):
        """Rend officiel un tableau de son propriétaire : `{"domaine",
        "version"?}` → 200 `{"tableau"}`. Une personne, dans son navigateur :
        une clé d'API reçoit 403. Un mandat ACTIF du compte sur le domaine
        (403 sinon — ni superadmin ni GRANT n'en tiennent lieu) ; `null`, il
        engage toute l'entreprise, et le compte est responsable de la BI ;
        absent ou vide, 422 : ce qu'on engage se dit. TOUTES ses cartes
        confirmées par un chiffre connu
        (422 `{"error", "cles": [celles qu'il voit, qui ne le sont pas]}` ;
        celles hors de son profil se comptent dans le message, sans un nom ;
        503 quand l'une ne se juge pas, les droits du profil non mesurables).
        `version` : celle que la lecture a rendue, comme au `PUT` — dépassée,
        409 : on n'engage pas un domaine sur un tableau qu'on n'a pas vu ;
        difforme, 422 ; sans elle, la version de la lecture de ce serveur.
        404 : un tableau qu'il ne lit pas (`_tableau_du_lecteur`) ; 409 ; 422
        (domaine difforme, version difforme, « Mon espace », un tableau
        vide) ; 401 ; 403 autre site ; 413 ; 503. Journalisé (« n° <id>
        officiel (<domaine>) »)."""
        compte, body, refus = await _debut(request)
        if refus is not None:
            return refus
        if _hors_session(request):
            return _refus_tableau(compte, 403, _HORS_SESSION % ("Rendre officiel", "le tableau"),
                                  "droit")

        def faire(L):
            kw = comptes_kw()
            entree = _entree_tableau(body, ("domaine", "version"))
            if body.get("domaine", "") is not None and not tableaux_core._donne(entree["domaine"]):
                raise ValueError("domaine : ce que le tableau engage n'est pas dit — à faire : le "
                                 "domaine d'un mandat, ou null pour toute l'entreprise")
            domaine = tableaux_core._domaine(entree["domaine"])
            avant = _tableau_du_lecteur(compte, tid, L)
            t = tableaux_core.officialiser(
                conn_factory, avant["id"], compte, domaine,
                calibrees_au_lecteur(racine(), kpi_par_cle, L, conn_factory, **kw),
                version=(entree["version"] if entree["version"] is not None
                         else avant["version"]), **kw)
            comptes_core.journaliser(conn_factory, compte, "tableau", "n° %d officiel (%s)"
                                     % (t["id"], t["domaine"] or "toute l'entreprise"),
                                     **comptes_kw())
            return {"tableau": _tableau_servi(t, L)}

        return await _executer(compte, faire, "tableau non officialisé")

    @app.post("/api/espace/cartes")
    async def _epingler(request: Request):
        """Épingle une carte à « Mon espace » (créé au besoin) : `{"cle"}` →
        200 `{"espace"}`. Une clé que son profil lit (422 sinon, le même
        refus pour une clé inconnue ; 503 quand elle ne se juge pas — jugée
        une fois) ; déjà épinglée, rien ne bouge. Le créer compte parmi les
        créations des 24 dernières heures (422 `plafond` au-delà). 401 ; 403
        autre site ; 413 ; 503. Journalisé (« Mon espace : <clé>
        épinglée ») quand elle y entre — le journal ne dit que ce qui a eu
        lieu."""
        compte, body, refus = await _debut(request)
        if refus is not None:
            return refus

        def faire(L):
            kw = comptes_kw()
            cle = tableaux_core._cle(_entree_tableau(body, ("cle",))["cle"])
            L.prouver([cle])
            # Jugée UNE fois : sans verdict, une carte nouvelle n'entre pas — 503,
            # toujours une réponse ; une carte déjà épinglée ne se rejuge pas.
            if (L.erreur or L.verdict(cle) is None) and cle not in (
                    (tableaux_core.espace(conn_factory, compte, **kw) or {}).get("cartes") or ()):
                return _refus_tableau(compte, 503,
                                      _TABLEAU_SANS_DROITS % (L.erreur or L.raison(cle)), "droits")
            e = tableaux_core.epingler(conn_factory, compte, cle, permises=L.visible, **kw)
            if e.get("epinglee"):
                comptes_core.journaliser(conn_factory, compte, "tableau",
                                         "Mon espace : %s épinglée" % cle, **comptes_kw())
            return {"espace": _espace_servi(e, L)}

        return await _executer(compte, faire, "carte non épinglée")

    @app.delete("/api/espace/cartes/{cle}")
    async def _desepingler(cle: str, request: Request):
        """Retire une carte de « Mon espace » → 200 `{"espace"}` (null sans
        espace) ; une carte absente ne change rien. Toujours possible, même
        pour une carte que le profil ne lit plus. 422 clé difforme ; 401 ;
        403 autre site ; 503. Journalisé (« Mon espace : <clé>
        retirée ») seulement si la carte a quitté Mon espace — le journal ne
        dit que ce qui a eu lieu."""
        compte, _, refus = await _debut(request, avec_corps=False)
        if refus is not None:
            return refus

        def faire(L):
            e = tableaux_core.desepingler(conn_factory, compte, cle, **comptes_kw())
            if e is not None and e.get("retiree"):
                comptes_core.journaliser(conn_factory, compte, "tableau", "Mon espace : %s retirée"
                                         % tableaux_core._cle(cle), **comptes_kw())
            return {"espace": _espace_servi(e, L)}

        return await _executer(compte, faire, "carte non retirée")

    # ── Ranger les cartes : « Mon espace », un tableau ───────────────────
    # Un ORDRE n'est pas une modification : la liste envoyée range les
    # cartes que le lecteur voit, une permutation stricte (`ordre_complet`),
    # et celles qu'il ne voit pas restent à leur place ; rien ne se retire
    # ni ne s'ajoute (`tableaux_core.ordonner`). Le même ordre n'écrit ni ne
    # journalise rien.
    def _ordonner(compte, L, avant, entree):
        """L'ordre envoyé (`entree` : `cartes`, `version`) appliqué au
        tableau `avant` (sa forme moteur, TOUTES ses cartes) → le tableau
        rangé, avec `ordonne`. Les champs se jugent d'abord (422), puis
        l'ensemble (409), puis le moteur — la version : celle du client,
        sinon celle de CETTE lecture."""
        if entree["cartes"] is None:
            raise ValueError("cartes : il manque la liste des cartes que tu vois, dans leur nouvel "
                             "ordre — à faire : envoie-les toutes")
        donnees = tableaux_core._cartes(entree["cartes"])
        version = tableaux_core._version(entree["version"])
        L.prouver(avant.get("cartes"))
        vues = cartes_au_lecteur(avant.get("cartes"), L.verdict, L.connue)[0]
        cartes = ordre_complet(avant.get("cartes"), donnees, vues)
        return tableaux_core.ordonner(conn_factory, avant["id"], cartes, compte,
                                      version=version if version is not None else avant["version"],
                                      **comptes_kw())

    @app.put("/api/espace/ordre")
    async def _ordonner_espace(request: Request):
        """Range les cartes de « Mon espace » : `{"cartes", "version"?}` →
        200 `{"espace"}` (la forme de `GET /api/tableaux`). `cartes` : TOUTES
        celles que le lecteur y voit, dans le nouvel ordre — une
        permutation stricte, sinon 409 (une carte épinglée ou retirée
        entre-temps : il relit) ; celles hors de son profil restent à leur
        place. `version` : celle que la lecture a rendue — dépassée, 409 ;
        sans elle, celle de la lecture de ce serveur. Le même ordre n'écrit
        rien (la version ne bouge pas). 404 sans « Mon espace » ; 422 un
        champ ; 401 ; 403 autre site ; 413 ; 503.
        Journalisé (« Mon espace : ordre changé ») seulement si l'ordre a
        changé."""
        compte, body, refus = await _debut(request)
        if refus is not None:
            return refus

        def faire(L):
            entree = _entree_tableau(body, ("cartes", "version"))
            e = tableaux_core.espace(conn_factory, compte, **comptes_kw())
            if e is None:
                return _refus_tableau(compte, 404, _ESPACE_ABSENT, "inconnu")
            t = _ordonner(compte, L, e, entree)
            if t.get("ordonne"):
                comptes_core.journaliser(conn_factory, compte, "tableau",
                                         "Mon espace : ordre changé", **comptes_kw())
            return {"espace": _espace_servi(t, L)}

        return await _executer(compte, faire, "ordre non enregistré")

    @app.put("/api/tableaux/{tid}/ordre")
    async def _ordonner_tableau(tid: str, request: Request):
        """Range les cartes d'un tableau de son propriétaire : `{"cartes",
        "version"?}` → 200 `{"tableau"}` (servi à son auteur). Les mêmes
        règles qu'à « Mon espace » (`PUT /api/espace/ordre`) ; un officiel
        se range avec le droit de l'officialiser (403 sinon) — ses cartes ne
        changent pas : leur chiffre connu ne se rejuge pas. Qui n'en est pas le
        propriétaire reçoit 403 juste après la lecture du tableau, avant
        tout jugement de l'ordre. 404 : un tableau qu'il ne lit pas
        (`_tableau_du_lecteur`) ; 409 ; 422 ; 401 ; 403 ; 413 ; 503.
        Journalisé (« n° <id> : ordre changé ») seulement si l'ordre a
        changé."""
        compte, body, refus = await _debut(request)
        if refus is not None:
            return refus

        def faire(L):
            entree = _entree_tableau(body, ("cartes", "version"))
            avant = _tableau_du_lecteur(compte, tid, L)
            if avant.get("proprietaire_id") != int(compte["id"]):
                raise tableaux_core._refus_autre_compte(avant["id"])
            t = _ordonner(compte, L, avant, entree)
            if t.get("ordonne"):
                comptes_core.journaliser(conn_factory, compte, "tableau",
                                         "n° %d : ordre changé" % t["id"], **comptes_kw())
            return {"tableau": _tableau_servi(t, L)}

        return await _executer(compte, faire, "ordre non enregistré")


class _ScriptsDeLaPage(HTMLParser):
    """Les scripts que `web/index.html` déclare : l'adresse de ceux qu'il
    charge, le texte de ceux qu'il porte."""

    def __init__(self, page):
        super().__init__(convert_charrefs=True)
        self.adresses, self.textes, self._dedans = [], [], False
        self.feed(page)
        self.close()

    def handle_starttag(self, balise, attributs):
        if balise == "script":
            adresse = dict(attributs).get("src")
            if adresse is None:
                self._dedans = True
                self.textes.append("")
            else:
                self.adresses.append(adresse.strip())

    def handle_data(self, texte):
        if self._dedans:
            self.textes[-1] += texte

    def handle_endtag(self, balise):
        if balise == "script":
            self._dedans = False


def politique_de_la_page(page):
    """La `Content-Security-Policy` du cockpit : un script ne s'exécute que
    s'il vient de ce serveur, ou si `web/index.html` le déclare — chargé
    d'une autre adresse, ou écrit dans la page (son empreinte). Un script
    glissé dans un texte que le cockpit affiche ne s'exécute pas, ni un
    gestionnaire posé dans une balise (`onclick="…"`). La page ne s'ouvre
    pas non plus dans le cadre d'un autre site. Les styles, les images et
    les polices ne sont pas bornés : une carte d'instance peut en charger."""
    # Le navigateur lit la page avec ses fins de ligne ramenées à « \n ».
    texte = page.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")
    lus = _ScriptsDeLaPage(texte)
    sources = ["'self'"]
    for t in lus.textes:
        sources.append("'sha256-%s'" % base64.b64encode(
            hashlib.sha256(t.encode("utf-8")).digest()).decode())
    for a in lus.adresses:
        m = re.match(r"(https?:)?(//[A-Za-z0-9.-]+(?::\d+)?)(/[^?#]*)", a, re.I)
        if m:                      # un « ; » ou une virgule, en clair, y finirait l'adresse
            sources.append((m.group(1) or "https:") + m.group(2)
                           + quote(m.group(3), safe="/%:@!$&()*+=~"))
    return ("script-src %s; object-src 'none'; base-uri 'self'; form-action 'self'; "
            "frame-ancestors 'self'" % " ".join(dict.fromkeys(sources)))


def _monter_statiques(app, *, web_dir):
    """`GET /`, les deux icônes de `/static/marque/` (204 tant qu'elles ne sont pas posées),
    `/static/core` et `/static`, sans cache navigateur. Une page HTML porte
    la politique de ses scripts (`politique_de_la_page`) ; toute réponse,
    `X-Content-Type-Options: nosniff`."""
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles

    # Sous `nosniff`, un script servi sous un autre type que le sien ne
    # s'exécute pas : un poste mal réglé (le registre de Windows) en donne un.
    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("text/css", ".css")

    @app.middleware("http")
    async def _entetes(request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/static") or request.url.path == "/":
            response.headers["Cache-Control"] = "no-cache"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    # La coquille (web/index.html) appartient à l'instance : elle peut ne pas
    # charger le script d'apparence dans son <head>. Le serveur l'y ajoute
    # alors à la volée — juste après la balise <head>, avant les feuilles de
    # style —, sans toucher au fichier. Une coquille qui le référence déjà,
    # ou qui n'a pas de <head>, est servie telle quelle.
    script_theme = b'\n  <script src="/static/core/theme.js"></script>'

    @app.get("/")
    def _index():
        from fastapi.responses import Response
        fichier = web_dir / "index.html"
        try:
            page = fichier.read_bytes()
        except OSError:
            return FileResponse(fichier)
        if b"/static/core/theme.js" not in page:
            page = re.sub(rb"(<head\b[^>]*>)", lambda m: m.group(1) + script_theme, page,
                          count=1, flags=re.I)
        return Response(content=page, media_type="text/html; charset=utf-8",
                        headers={"Content-Security-Policy": politique_de_la_page(page)})

    # Le favicon et l'apple-touch que déclare le gabarit (`web/marque/`, posés
    # par `marque_core poser` depuis le logo du client) : tant qu'ils ne sont
    # pas posés, 204 plutôt qu'un 404 à chaque page — le navigateur garde son
    # icône neutre. Deux routes exactes, AVANT /static : rien d'autre de
    # `web/marque/` ne passe par ici.
    def _route_icone(nom):
        def icone():
            from fastapi.responses import Response
            f = web_dir / "marque" / nom
            if f.is_file():
                return FileResponse(f, media_type="image/png")
            return Response(status_code=204)
        return icone

    for nom_icone in ("icone.png", "icone-180.png"):
        app.add_api_route("/static/marque/%s" % nom_icone, _route_icone(nom_icone),
                          methods=["GET"], include_in_schema=False)

    class _Web(StaticFiles):
        """`web/`, fichier par fichier : la coquille se demande aussi par son
        nom (`/static/index.html`), et y garde sa politique."""

        def file_response(self, chemin, *args, **kwargs):
            r = super().file_response(chemin, *args, **kwargs)
            if r.headers.get("content-type", "").startswith("text/html"):
                r.headers["Content-Security-Policy"] = politique_de_la_page(
                    Path(chemin).read_bytes())
            return r

    # Les statiques du châssis vivent à côté de ce fichier (core/web) —
    # monté AVANT /static : Starlette prend la première route qui matche.
    core_web = Path(__file__).resolve().parent / "web"
    app.mount("/static/core", StaticFiles(directory=str(core_web)), name="static_core")
    app.mount("/static", _Web(directory=str(web_dir)), name="static")


def monter_socle(app, cfg):
    """Le socle du cockpit sur `app` : la porte (la licence, les comptes),
    la couche de lecture que les routes partagent (la visibilité, la
    licence et la calibration, ce que les vues lisent, la doctrine vivante,
    les KPI en SQL, les tableaux), puis les routes, section par section
    (`_monter_meta` … `_monter_statiques`), appelées dans l'ordre où elles
    se montent — celui où Starlette les essaie. Chaque section reçoit en
    paramètres les noms qu'elle lit, et rend ceux qui servent après elle.

    Il refuse de monter sans `garde`, ou sans `conn_factory`, ou sur une
    `garde` qui n'est pas une liste (ValueError, au montage). Quand `PORT`
    est posé (la plateforme), hors démonstration, il refuse de démarrer
    sur une base méta qui répond et où aucun superadmin ne peut entrer
    (RuntimeError ; le bloc des comptes plus bas dit pourquoi, le message
    dit le remède) — une base méta muette ne refuse rien, la porte répond
    503. Une variable obsolète encore posée (`secret.OBSOLETES`) se nomme
    au journal, avec son geste ; le serveur démarre. Il pose
    `app.state.doctrine_socle` — ce que lisent `garde_sources` et
    `rappels_doctrine` — et le gestionnaire de `RefusSocle` ; il lit à
    l'appel `app.state.doctrine_mcp` (`moteur_mcp`)."""
    from fastapi.responses import JSONResponse

    # Les pages que FastAPI ajoute seul (`/docs`, `/redoc`) exécutent un script pris sur un
    # autre site, dans l'adresse du cockpit. Rien ne s'en sert : elles partent.
    d_office = {getattr(app, nom, None) for nom in (
        "openapi_url", "docs_url", "redoc_url", "swagger_ui_oauth2_redirect_url")} - {None}
    app.router.routes[:] = [r for r in app.router.routes
                            if getattr(r, "path", None) not in d_office]

    kpis = cfg["kpis"]
    kpi_par_cle = {k["key"]: k for k in kpis}
    cache = cfg["cache"]
    get_ctx = cfg["get_ctx"]
    web_dir = Path(cfg["web_dir"])
    delai = int(cfg.get("refresh_delai_s", 300))
    conn_factory = cfg.get("conn_factory")
    gardes = _garde(cfg)
    journal = _journal(cfg)
    root = Path(cfg["root"]) if cfg.get("root") else None
    meta_db = cfg.get("meta_db")
    etat_dialecte = {"v": None}

    def dialecte():
        if etat_dialecte["v"] is None:
            try:
                conn_factory()
            except Exception:  # noqa: BLE001 — une panne ne se retient pas : on re-sondera
                return "mysql"
            etat_dialecte["v"] = db_core.dialecte(conn_factory)
        return etat_dialecte["v"]

    # ── La licence : le droit d'usage, vérifié sur place ────────────────
    # Le middleware est ajouté AVANT les comptes : il s'exécute À
    # L'INTÉRIEUR de `_Porte` (avec Starlette, le dernier ajouté est le plus
    # extérieur) — l'anonyme reçoit le 401 de la porte, jamais l'état de la
    # licence. AUCUN refus de démarrer : sur App Platform, un déploiement
    # refusé laisse l'ancien en service, et un serveur qui ne démarre pas ne
    # dit rien à personne ; il démarre, et chaque requête sous `/api/` est
    # jugée — `/api/meta` dit l'arrêt, `/api/licence` en fait sortir.
    def verdict_licence():
        return _droit_licence(root, conn_factory, meta_db, dialecte(), journal)

    app.add_middleware(_Licence, juger=verdict_licence, journal=journal)

    # ── Les comptes : la porte, toujours ────────────────────────────────
    # Sans `conn_factory`, `_monter_comptes` lève : les comptes vivent dans
    # la base méta, et le socle ne se monte pas sans sa porte.
    comptes_kw = _monter_comptes(app, cfg, conn_factory, meta_db, dialecte, journal, root)
    # UNE liste des variables obsolètes, celle du coffre (`secret.OBSOLETES`).
    obsoletes = [n for n in secret.OBSOLETES if os.environ.get(n)]
    if obsoletes:
        # Un bi/server.py qui porte encore une porte Basic l'arme peut-être
        # sur ces variables : deux portes, dont une qu'un mot de passe
        # partagé ouvre. Le socle ne voit pas le fichier (il est à
        # l'instance) : il nomme les variables restées posées, et le geste
        # pour chacune.
        journal("comptes : variables obsolètes encore posées : %s — depuis la 0.49.4 les comptes "
                "sont la seule porte du cockpit — à faire : les retirer du .env et des variables "
                "de l'application ; si bi/server.py porte encore une porte Basic "
                "(`_basic_auth`), la retirer aussi (Migration 0.49.4)" % ", ".join(obsoletes))
    if os.environ.get("PORT"):
        # Sur la plateforme, deux bases sans superadmin qui entre, et deux
        # réponses.
        #
        # AUCUN compte : une instance neuve — le premier compte se crée ICI,
        # par le lien d'ouverture que la personne qui installe émet depuis
        # son poste (`comptes_core ouverture`). Le serveur DÉMARRE et le dit :
        # tant que le lien n'est pas suivi, personne n'entre, et rien ne se
        # crée sans son code. (Une base méta mal nommée, vide elle aussi, se
        # lit de même : le journal le dit, et `verifier --phase 2 --url` le
        # mesure — « le cockpit répond, et n'a encore aucun compte ».)
        # SAUF deux instances, qui REFUSENT comme avant, pour que l'hébergeur
        # garde leur déploiement précédent plutôt que de le remplacer par un
        # cockpit où personne n'entre :
        # - celle qui SERT DÉJÀ des cartes (`cfg["kpis"]` non vide) : une
        #   instance en service — une installation, elle, met en ligne un
        #   registre encore vide (étape 2) ; une base sans compte y dit une
        #   base méta mal nommée ou une sauvegarde mal restaurée, et un
        #   redéploiement ne doit pas en faire une coupure ;
        # - celle dont le marqueur dit que la migration 0.49.4 (les comptes,
        #   seule porte) n'est pas confirmée (`_comptes_non_migres`) ; son
        #   commit de descente, qu'aucun crochet ne tient, a pu être poussé
        #   avant le premier compte.
        #
        # Des comptes, mais aucun SUPERADMIN qui puisse entrer — des
        # superadmins qui attendent leur lien d'activation ou sont fermés, ou
        # des comptes dont aucun n'a le rôle (`nombre_entrants(
        # superadmin=True)`, la mesure de `core.sync migrated` et de
        # `verifier premier_compte`) —, c'est un cockpit où personne n'ouvre
        # un compte ni n'émet un lien, et le lien d'ouverture n'y vaut plus
        # (un compte existe). Le serveur REFUSE alors de démarrer : sur un
        # NOUVEAU déploiement, App Platform garde en service le précédent ;
        # un REDÉMARRAGE du déploiement en service, lui, n'a pas de
        # précédent : le cockpit et le MCP restent coupés jusqu'au remède. Ni
        # le web (un superadmin ne se retire ni ne se ferme lui-même) ni la
        # CLI (`desactiver` et `superadmin --retirer` refusent sur le dernier
        # superadmin qui entre) ne mènent à une telle base ; une base amenée
        # là autrement (du SQL à la main, une sauvegarde restaurée) coupe le
        # service au redémarrage suivant, et le journal dit le remède. Une
        # base muette ne se juge pas (la porte le dit, 503) ; une
        # démonstration n'a pas de base de production à garder.
        try:
            supers = comptes_core.nombre_entrants(conn_factory, superadmin=True, **comptes_kw())
            total = comptes_core.nombre(conn_factory, **comptes_kw()) if not supers else None
        except Exception:  # noqa: BLE001 — base méta muette : la porte le dit déjà (503)
            supers = total = None
        try:
            demo = db_core.reglages(root).get("demo") is True
        except Exception:  # noqa: BLE001 — illisible : une instance réelle
            demo = False
        if supers == 0 and not total and _comptes_non_migres(root) and not demo:
            message = ("comptes : AUCUN compte dans la base méta, et la migration 0.49.4 (les "
                       "comptes, seule porte du cockpit et du MCP) n'est pas confirmée : ce "
                       "serveur NE DÉMARRE PAS — sur App Platform, le déploiement échoue et le "
                       "précédent reste en service — à faire : exécuter la section Migration "
                       "0.49.4 (docs/method/CHANGELOG-core.md) — le premier compte, puis un "
                       "compte par personne qui entrait par la Basic —, puis python3 -m "
                       "core.sync migrated, commit et push")
            journal(message)
            raise RuntimeError(message)
        cartes = len(cfg.get("kpis") or ())
        if supers == 0 and not total and cartes and not demo:
            message = ("comptes : AUCUN compte dans la base méta, alors que ce cockpit sert déjà "
                       "%d carte(s) : ce serveur NE DÉMARRE PAS — sur App Platform, le déploiement "
                       "échoue et le précédent reste en service. Une instance en service lit sans "
                       "doute une base méta mal nommée (meta_db de .doctrine.json, BI_DATABASE_URL "
                       "de l'application) ou mal restaurée — à faire : la corriger, puis "
                       "redéployer. Une installation met en ligne un registre vide (étape 2 : "
                       "TABS, MODULES et PORTES de bi/registry.py), et crée son premier compte par "
                       "le lien d'ouverture ; sinon, le premier compte se crée d'abord sur le "
                       "poste, dans le cockpit local. Ce serveur se croit en ligne parce que la "
                       "variable PORT est définie : lancé sur votre ordinateur, retirer PORT (un "
                       "autre port : BI_PORT_POSTE)" % cartes)
            journal(message)
            raise RuntimeError(message)
        if supers == 0 and not total:
            journal("comptes : aucun compte dans la base méta — personne n'entre encore dans ce "
                    "cockpit ni dans son MCP. Le premier compte se crée ici, par le lien "
                    "d'ouverture : la personne qui installe l'émet depuis son poste "
                    "(.venv/bin/python -m core.comptes_core ouverture --url <adresse de ce "
                    "cockpit>), il ouvre la page « Créer le premier compte » dans son navigateur. "
                    "Sur une instance déjà installée, une base sans compte dit une base méta mal "
                    "nommée (meta_db, BI_DATABASE_URL de l'application). Ce serveur se croit en "
                    "ligne parce que la variable PORT est définie : lancé sur votre ordinateur, "
                    "retirer PORT (un autre port : BI_PORT_POSTE)")
        elif supers == 0:
            arret = ("" if demo else " : ce serveur NE DÉMARRE PAS — sur App Platform, un "
                     "nouveau déploiement échoue et le précédent reste en service ; le "
                     "redémarrage d'un déploiement déjà en service (ou, ailleurs, une image "
                     "relancée en boucle) laisse le cockpit et le MCP coupés jusqu'au remède")
            message = ("comptes : aucun superadmin ne peut entrer (%d compte(s) dans la base "
                       "méta) — chaque superadmin attend son lien d'activation, est fermé "
                       "ou n'a pas de mot de passe haché (une ligne posée à la main), ou "
                       "aucun compte n'a le rôle : personne n'ouvrirait un compte ni "
                       "n'émettrait un lien dans ce cockpit%s — à faire : donner un mot de "
                       "passe à un superadmin, dans la console de la plateforme (le "
                       "worker) : python -m core.comptes_core mdp --email <email>, en "
                       "saisie masquée (un compte fermé se rouvre d'abord : activer "
                       "--email <email>), ou le rôle à un compte qui se connecte déjà : python -m "
                       "core.comptes_core superadmin --email <email> ; ou sur le poste, "
                       "dans le terminal du client : .venv/bin/python -m core.comptes_core "
                       "lien --email <email>, lien suivi dans le cockpit en service ; puis "
                       "redéployer" % (total, arret))
            message += (". Ce serveur se croit en ligne parce que la variable PORT est définie : "
                        "lancé sur votre ordinateur, retirer PORT (un autre port : BI_PORT_POSTE, "
                        "une fois le main() de la 0.49.4 reporté dans bi/server.py)")
            journal(message)
            if not demo:
                raise RuntimeError(message)

    def journaliser(quoi, detail=None):
        comptes_core.journaliser(conn_factory, comptes_core.courant(), quoi, detail,
                                 **comptes_kw())

    auteur_instance = cfg["auteur"]

    def auteur():
        """Qui signe une note : l'email du compte connecté — les routes du
        magasin sont derrière la porte ; l'auteur de l'instance
        (`cfg["auteur"]`) n'est qu'un repli, sans compte lu."""
        c = comptes_core.courant()
        return c["email"][:64] if c else auteur_instance()

    # ── La visibilité : ce que le profil du compte peut lire ────────────
    # `visibilite_core` croise les SOURCES des KPI et ce que la connexion du
    # profil voit dans information_schema — mesuré une fois par profil et
    # gardé quelques minutes.
    visibilite = cfg.get("visibilite") or visibilite_core.Visibilite(
        root, badge=conn_factory, dialect=dialecte)

    # Les KPI en SQL : UN ouvreur de profil pour l'essai (sous le profil de
    # l'auteur qui écrit), la preuve (EXPLAIN sous le profil du lecteur) et
    # le calcul (sous le profil de l'auteur, rangé avec sa requête) — celui
    # de la doctrine vivante, `doctrine_core.ouvreur_de_profil` : la
    # connexion de lecture du profil, sans base par défaut ; la console en
    # démonstration, jamais la visibilité de démonstration, où tout profil lit
    # tout. Résolu à l'appel : l'étape 2 bascule l'instance sans redémarrage.
    def ouvrir_profil(profil):
        return _voisin("doctrine_core").ouvreur_de_profil(racine())(profil)

    # Les bornes CANONIQUES d'un KPI en SQL qui suit la période (sa requête
    # porte :debut et :fin) : le raccourci par défaut du sélecteur
    # (`periode_core.bornes_defaut` : le calendrier de `.doctrine.json`, relu
    # à l'appel), sur le contexte du socle — ou celui du jour quand il ne
    # porte pas ses mois. Sa valeur sans période (le cache, une page
    # sans période), l'essai du cockpit et l'EXPLAIN de la preuve s'y font.
    def bornes_sql(ctx=None):
        if ctx is None:
            try:
                ctx = get_ctx()
            except Exception:  # noqa: BLE001 — un contexte en panne : celui du jour
                ctx = {}
        return periode_core.bornes_defaut(ctx, periode_core.calendrier(racine()))

    # UNE preuve de lecture par socle, gardée par (profil, définition) cinq
    # minutes — oubliée avec la mesure des droits (« rafraîchir », après un
    # GRANT ou un REVOKE).
    preuves = kpi_sql_core.Preuves(
        ouvrir_profil, bornes=lambda: periode_core.jours(*bornes_sql()),
        attendues=lambda: tables_calculees_core.attendues(conn_factory, **comptes_kw()))

    def _visibilite_invalider():
        visibilite.invalider()
        preuves.invalider()
        # Et celle du serveur MCP monté ici (sa propre mesure, ses preuves) :
        # par le pont, sans l'importer.
        moteur = moteur_mcp(app)
        invalider = getattr(moteur, "invalider_visibilite", None)
        if callable(invalider):
            try:
                invalider()
            except Exception as e:  # noqa: BLE001 — la mesure du socle est déjà oubliée
                journal("mcp : mesure non oubliée (%s)" % type(e).__name__)

    cfg["_visibilite_invalider"] = _visibilite_invalider

    erreurs_dites = set()

    def visibles(compte=None):
        """→ (visibles, masqués, sans_sources, erreur) pour la requête, sous le
        compte du lecteur (ou ce `compte`) ; sans compte lu, rien. L'erreur de
        mesure descend au client en un mot (sa classe) ; le détail — hôte,
        utilisateur SQL, variable — va au journal du serveur, une fois."""
        c = compte or comptes_core.courant()
        if not c:
            return [], list(kpis), [], None
        # UNE lecture de la mesure : la liste et son erreur du même objet —
        # une liste vide d'une mesure en panne, lue avec l'erreur None d'une
        # mesure rétablie entre-temps, compterait des cartes jamais jugées
        # « hors du profil » (et `retirer_masquees` les retirerait). Une
        # visibilité injectée qui ne sait pas la lire ainsi : son repli.
        v, m, nd, erreur = filtrer_mesure(visibilite, c["profil"], kpis,
                                          extra=("meta:conformite_reports",))
        if erreur:
            if (c["profil"], erreur) not in erreurs_dites:
                erreurs_dites.add((c["profil"], erreur))
                journal("visibilité : profil %s non mesurable — %s" % (c["profil"], erreur))
            erreur = erreur.split(":", 1)[0].strip() or "erreur"
        return v, m, nd, erreur

    def preuve(srcs):
        """LA preuve d'un profil sur des sources — une seule, pour le rapport
        de conformité (`rapports_lisibles`, booléenne : /api/meta,
        /api/rapports*) et pour les routes locales (`exiger_sources`, qui
        lève : `garde_sources`). → None si elles se lisent, sinon
        `(statut, raison)` : 401 sans compte à juger ; 503 quand les droits
        du profil ne se mesurent pas (la raison : la classe de l'erreur,
        seule à descendre au client — le détail va au journal du serveur,
        une fois par profil et par erreur, la règle de `visibles()`) ; 403
        hors du profil.

        Le filtre des cartes, sur un pseudo-KPI qui ne porte qu'elles : ses
        sources se demandent EXPLICITEMENT à la mesure — une mesure bornée
        aux sources des KPI ne prouverait jamais `meta:conformite_reports`,
        et le rapport serait refusé à qui a le droit (un GRANT, pas un
        rôle). Une mesure qui lève ne prouve rien : 503."""
        c = comptes_core.courant()
        if not c:
            return 401, "connexion requise"
        try:
            vus = visibilite.filtrer(c["profil"], [{"key": "_preuve", "sources": tuple(srcs)}])[0]
            erreur = None if vus else visibilite.erreur(c["profil"])
        except Exception as e:  # noqa: BLE001 — une mesure qui lève ne sert rien
            vus, erreur = [], "%s: %s" % (type(e).__name__, e)
        if vus:
            return None
        if erreur:
            if (c["profil"], erreur) not in erreurs_dites:
                erreurs_dites.add((c["profil"], erreur))
                journal("visibilité : profil %s non mesurable — %s" % (c["profil"], erreur))
            return 503, erreur.split(":", 1)[0].strip() or "erreur"
        return 403, "hors du profil"

    def rapports_lisibles():
        """Le rapport de conformité porte des valeurs nommées : sous un
        compte, il se lit si le profil prouve la table qui le range
        (`meta:conformite_reports`) — `preuve`, en booléen."""
        return preuve(("meta:conformite_reports",)) is None

    def visible(key):
        """Ce KPI se lit-il dans une LISTE du lecteur (`/api/consultations`,
        les erreurs du recalcul) ? Un module : son profil prouve ses SOURCES
        (`visibles`). Une clé `sql_<cle>` qui n'est pas celle d'un module :
        le KPI en SQL courant dont son profil PROUVE la requête, sur la
        lecture gardée des définitions (`_kpi_sql_lu`) — sans journaliser :
        une liste retire ce qu'elle ne sert pas. Ce qui sert UN KPI — sa
        valeur, son historique, ses notes, sa vue, sa provenance — se juge
        par `juger`."""
        if key not in kpi_par_cle and kpi_sql_core.cle_de(key) is not None:
            return _kpi_sql_lu(key)[1] is True
        return any(k["key"] == key for k in visibles()[0])

    def _refus_module(key):
        """Un module hors du profil → `(403, …)`, journalisé ; des droits qui
        ne se mesurent pas → `(503, …)` — le même fail-closed que la base
        méta."""
        journaliser("refus", "kpi %s" % key)
        erreur = visibles()[3]
        if erreur:
            return 503, ("les droits de votre profil n'ont pas pu être vérifiés : aucune carte "
                         "n'est affichée (%s)") % erreur
        return 403, "votre profil n'a pas accès à ce KPI"

    def refus_profil(key):
        """Un KPI hors du profil, en réponse : 403, journalisé ; 503 quand
        les droits ne se mesurent pas (`_refus_module`)."""
        statut, message = _refus_module(key)
        return JSONResponse({"error": message}, status_code=statut)

    def exiger_sources(srcs, request):
        """La garde d'une route LOCALE (`garde_sources`) : ses sources, jugées
        comme celles d'une carte — `preuve`, qui lève. Le profil du compte doit
        PROUVER chaque source ; sinon le refus se journalise, 403 — et 503
        quand les droits du profil ne se mesurent pas : le fail-closed des
        cartes."""
        refus = preuve(srcs)
        if refus is None:
            return
        statut, raison = refus
        if statut == 401:
            # Un chemin déclaré public (`public`) : aucun profil à juger, et
            # se connecter est le geste qui manque.
            raise RefusSocle(401, "connexion requise")
        journaliser("refus", "route %s" % request.url.path)
        if statut == 503:
            raise RefusSocle(503, "les droits de votre profil n'ont pas pu être vérifiés : rien "
                                  "n'est affiché (%s)"
                             % raison)
        raise RefusSocle(403, "votre profil n'a pas accès aux données de cette page — à faire : "
                              "demander l'accès à un superadmin")

    # Les gardes d'instance trouvent le socle par l'application (`garde_sources`),
    # et ses refus descendent en `{"error"}` comme les siens.
    async def _rendre_refus(_request, exc):
        return JSONResponse({"error": exc.message}, status_code=exc.statut)

    app.add_exception_handler(RefusSocle, _rendre_refus)
    app.state.doctrine_socle = {"exiger_sources": exiger_sources}

    def _cartes():
        """Les cartes locales de l'instance : ses scripts (`registerCard`) et
        les feuilles qui les habillent — le core ne style que ce qu'il rend."""
        dossier = web_dir / "cartes"
        if not dossier.is_dir():
            return []
        return sorted(f.name for f in dossier.iterdir()
                      if f.is_file() and f.suffix in (".js", ".css"))

    # ── La licence et la calibration — la barre de confiance ───────────
    # Le marqueur `.doctrine-core.json` est écrit par la synchro et lu À
    # L'APPEL, jamais mis en cache : la version qui tourne et la dernière
    # connue se voient au prochain rechargement, pas au prochain redémarrage.
    # Le verdict de la licence, lui, est celui du juge (`licence_core.droit`,
    # gardé 30 s) — jamais le statut que le marqueur ou la base portent.
    def _marqueur():
        dossiers = [root] if root else []
        dossiers.append(Path.cwd())
        for d in dossiers:
            f = d / ".doctrine-core.json"
            if not f.is_file():
                continue
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001 — illisible : comme absent
                return {}
            return data if isinstance(data, dict) else {}
        return {}

    def _etat_vivant():
        """Ce que le cycle a rangé en base après la dernière télémétrie :
        sur un déploiement à deux conteneurs, le worker écrit la réponse du
        control plane dans SON marqueur, que le web ne voit jamais."""
        tc = _voisin("telemetry_core")
        if tc is None:
            return {}
        try:
            return tc.state(conn_factory, meta_db=meta_db, dialect=dialecte()) or {}
        except Exception:  # noqa: BLE001 — base injoignable : le marqueur suffit
            return {}

    def _service(m, vivant):
        """Ce que le control plane a dit de la licence la dernière fois
        (`{"status", "expires"}`), rangé par la télémétrie sous
        `licence.service` — dans la base (le worker d'un déploiement à deux
        conteneurs l'y écrit) avant le marqueur. Une INFORMATION : le
        service (le bundle, les remontées), jamais le droit d'usage ; None
        tant que rien n'a été vu."""
        for bloc in (vivant.get("licence"), m.get("licence")):
            service = bloc.get("service") if isinstance(bloc, dict) else None
            if isinstance(service, dict):
                return {"status": service.get("status"), "expires": service.get("expires")}
        return None

    def _licence():
        """Le bloc `licence` de `/api/meta` : LE verdict du juge
        (`licence_core.droit` — la clé du fichier, de l'environnement ou de la
        base méta, moins une révocation apprise), ses deux alias que le front
        lit depuis toujours (`status` = `statut`, `expires` =
        `fin`), la version qui tourne (`core_version`, celle du MARQUEUR :
        c'est le code d'ici), la dernière connue (`core_latest` : la base,
        puis le marqueur) et la vue du control plane (`service`). Ni le
        marqueur ni la base ne disent le statut : ce qui n'est pas signé ne
        prolonge ni ne débloque (`sync.licence`). Jamais vide, jamais la
        clé."""
        m = _marqueur()
        vivant = _etat_vivant()
        bloc = dict(_droit_licence(root, conn_factory, meta_db, dialecte(), journal))
        bloc["status"] = bloc.get("statut")
        bloc["expires"] = bloc.get("fin")
        bloc["core_version"] = m.get("core_version")
        latest = vivant.get("core_latest") or m.get("core_latest") or {}
        bloc["core_latest"] = latest.get("version") if isinstance(latest, dict) else None
        bloc["service"] = _service(m, vivant)
        return bloc

    def _calibration():
        cc = _voisin("calibration_core")
        if cc is None:
            return {}
        try:
            return cc.status(conn_factory, meta_db=meta_db, dialect=dialecte()) or {}
        except Exception:  # noqa: BLE001
            return {}

    def _sante():
        sh = _voisin("sync_health_core")
        if sh is None:
            return {}
        try:
            source = None
            try:
                source = db_core.reglages(root).get("freshness_source")
            except Exception:  # noqa: BLE001
                pass
            return sh.status(conn_factory, source, meta_db=meta_db) or {}
        except Exception:  # noqa: BLE001
            return {}

    def _optionnel(cle):
        try:
            return cfg[cle]() or {} if cfg.get(cle) else {}
        except Exception:  # noqa: BLE001
            return {}

    # ── Ce que les vues lisent : la racine, ses fichiers, la base méta ──
    def racine():
        """La racine de l'instance, lue À L'APPEL : `root`, sinon le
        répertoire courant du serveur — la règle du marqueur."""
        return root if root is not None else Path.cwd()

    dits_vues = set()

    def dire_une_fois(quoi, e):
        """La panne d'une lecture, au journal du serveur — une fois par
        (quoi, classe) : une page rechargée ne le remplit pas."""
        cle = (quoi, type(e).__name__)
        if cle not in dits_vues:
            dits_vues.add(cle)
            journal("vues : %s illisible — %s: %s" % (quoi, type(e).__name__, e))

    def au_mieux(quoi, fn, defaut):
        """`fn()`, ou `defaut` quand elle lève : une vue du cockpit ne tombe
        pas sur une donnée absente ou illisible, elle la montre vide. La
        cause va au journal du serveur (`dire_une_fois`)."""
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            dire_une_fois(quoi, e)
            return defaut

    def _demo():
        """`"demo": true` dans `.doctrine.json` (`config.charger` : le booléen
        JSON seul). Un fichier illisible vaut faux : afficher en réel une
        démonstration se voit et se corrige ; taire la santé d'une instance
        réelle sur une virgule de trop ne se verrait pas."""
        return au_mieux(".doctrine.json", lambda: db_core.reglages(racine()).get("demo") is True,
                        False)

    def _icones(cles_visibles):
        """L'icône de chaque onglet ou porte (`.doctrine.json`, clé `icones` :
        {clé : nom de pictogramme}, normalisée par `config.charger`), bornée
        aux clés que le lecteur voit : une icône ne doit pas nommer un
        onglet que son profil ne lit pas. Un fichier illisible : aucune
        icône — le front pose alors le pictogramme neutre partout."""
        icones = au_mieux(".doctrine.json", lambda: db_core.reglages(racine()).get("icones") or {}, {})
        if not isinstance(icones, dict):
            return {}
        return {c: n for c, n in icones.items() if c in cles_visibles}

    # ── La doctrine vivante : la base méta, bornée au profil du lecteur ─
    # Un `doctrine_core` absent ou sans `ecrire` (une instance à moitié
    # synchronisée) ne la sert pas — ni page, ni compteur, ni écriture : le
    # socle démarre quand même.
    def _vivante_ici(dc):
        return dc is not None and hasattr(dc, "ecrire")

    versions_lues = {"t": None, "generation": 0, "lignes": [], "courantes": [], "erreur": None}
    verrou_versions = threading.Lock()

    def _oublier_versions():
        """Une écriture du cockpit : la lecture suivante relit la base — et
        une lecture partie avant l'écriture n'est pas gardée."""
        with verrou_versions:
            versions_lues["generation"] += 1
            versions_lues["t"] = None

    def _versions_lues(dc):
        """→ (toutes les versions de la doctrine vivante, celles EN VIGUEUR),
        dans la forme servie, tous profils confondus — le filtre du lecteur
        vient après. Relues au plus une fois par `_VERSIONS_TTL_S` secondes,
        et aussitôt après une écriture du cockpit (`_oublier_versions`).
        Base muette : son erreur se lève, gardée elle aussi — une base en
        panne n'est pas martelée à chaque page. Lecture seule : une table
        absente se lit vide, rien ne se crée."""
        maintenant = time.monotonic()
        with verrou_versions:
            generation = versions_lues["generation"]
            t = versions_lues["t"]
            fraiche = t is not None and 0 <= maintenant - t < _VERSIONS_TTL_S
            lu = (versions_lues["lignes"], versions_lues["courantes"], versions_lues["erreur"])
        if not fraiche:
            try:
                lignes = dc.versions(conn_factory, meta_db=meta_db, dialect=dialecte())
                # Le dernier rejeu de chaque règle mesurée, lu avec elle.
                controles = _voisin("controles_core")
                if controles is not None:
                    controles.avec_controles(conn_factory, lignes, meta_db=meta_db,
                                             dialect=dialecte())
                lu = (lignes, dc.courantes(lignes), None)
            except Exception as e:  # noqa: BLE001 — gardée aussi, puis levée
                lu = ([], [], e)
            with verrou_versions:
                if versions_lues["generation"] == generation:
                    versions_lues.update(t=maintenant, lignes=lu[0], courantes=lu[1],
                                         erreur=lu[2])
        if lu[2] is not None:
            raise lu[2].with_traceback(None)
        return lu[0], lu[1]

    def _courantes(dc):
        """→ (les entrées EN VIGUEUR, lisible) — toutes (`_versions_lues`).
        Base muette : ([], False), dite une fois au journal — « aucune
        entrée » et « la base n'a pas répondu » ne se disent pas pareil."""
        return au_mieux("doctrine vivante (base méta)",
                        lambda: (_versions_lues(dc)[1], True), ([], False))

    def _au_profil(dc, entrees, compte):
        """→ (les entrées que ce lecteur lit, le NOMBRE des autres) : celles
        dont le profil de son compte PROUVE les sources
        (`doctrine_core.filtrer_visibles`, la règle des cartes) ; une mesure
        qui échoue, ou un compte sans profil, n'en montre aucune. Les autres
        se comptent, elles ne se nomment pas."""
        entrees = list(entrees or ())
        if not compte or not entrees or not compte.get("profil"):
            return [], len(entrees)
        return au_mieux("doctrine vivante (visibilité)",
                        lambda: dc.filtrer_visibles(entrees, visibilite, compte["profil"]),
                        ([], len(entrees)))

    def _au_lecteur(dc, entrees, compte):
        """`_au_profil`, puis les conflits recalculés sur ce que le lecteur
        lit (`conflits_du_lecteur`) — avant tout compte et tout rendu."""
        visibles, masquees = _au_profil(dc, entrees, compte)
        return conflits_du_lecteur(dc, visibles), masquees

    def _chiffres_lus():
        """Les chiffres que le lecteur voit, tels que `liens_core` les compare : ceux des
        modules, puis ceux en SQL."""
        return list(visibles()[0]) + [kpi_sql_core.kpi_dict(d) for d in _kpis_sql_visibles()[0]]

    def _tables_dites(k):
        """Les tables que lit ce chiffre : `[{"table" (« schema.table », ou un schéma entier),
        "nom" (celui que l'entreprise lui donne, ou None)}]`. Les tables du cockpit
        (« meta:… ») n'y sont pas : elles ne disent rien de l'entreprise."""
        lues = [t for t in visibilite_core.sources_de(k) or () if ":" not in t and t[0] != "!"]
        dits = au_mieux("les noms des tables (base méta)", lambda: champs_core.en_vigueur(
            conn_factory, {t.split(".", 1)[0] for t in lues}, meta_db, dialecte()), {})
        return [{"table": t, "nom": ((dits.get(tuple(t.lower().split(".", 1))) or {}).get("") or {})
                 .get("nom")} for t in lues]

    def _vivante(dc, chiffre=None):
        """`vivante` de `/api/doctrine` — None quand ce serveur n'en a pas.
        Les entrées que le lecteur lit, le cadre puis les plus prioritaires d'abord
        (`_VIVANTE_MAX` au plus, `tronque` au-delà), le nombre des autres, les
        ancres en conflit parmi elles — jugées sur ce qu'il lit ; `ecrire` :
        un compte est connecté (le seul auteur possible) ; `mandats` : les
        domaines où ce compte écrit du « décidé » — les siens, et ceux que
        personne ne tient s'il en décide ; les genres et les natures que
        l'écriture accepte. Chaque entrée dit de quel périmètre elle relève et
        si ce compte en décide (`circuit_core.avec_decideurs`) ; base muette,
        elle n'en dit rien, et la page n'offre pas de la changer. Et `depuis`,
        son rang : la première version de son ancre, parmi celles que ce lecteur
        lit — corrigée, une règle garde sa place dans l'image. `chiffres` : les clés de
        ceux qu'elle concerne, parmi ceux qu'il voit (`liens_core`).

        `chiffre` (`/api/kpi/{key}/regles`) : seulement les règles qui le concernent, et
        celles qui en contredisent une ; les autres ne se comptent pas."""
        if not _vivante_ici(dc):
            return None
        compte = comptes_core.courant()
        entrees, lisible = _courantes(dc)
        lues, masquees = _au_lecteur(dc, entrees, compte)
        if chiffre is not None:
            siennes, masquees = liens_core.regles_du_chiffre(lues, chiffre), 0
            en_conflit = {e["ancre"] for e in siennes if e.get("conflit")}
            deja = {e["id"] for e in siennes}
            lues = siennes + [e for e in lues if e["ancre"] in en_conflit and e["id"] not in deja]
        # Le cadre d'abord, dans son ordre : celui de `courantes`, que ni le
        # filtre du profil ni le recalcul des conflits ne changent — il ne se
        # tronque pas avant le reste.
        mandats = []
        if compte:
            mandats = au_mieux("mandats (base méta)", lambda: [
                m["domaine"] for m in dc.mandats(conn_factory, compte_id=compte["id"],
                                                 meta_db=meta_db, dialect=dialecte())], [])
        out = {"entrees": lues[:_VIVANTE_MAX], "lisible": lisible, "masquees": masquees,
               "conflits": dc.compter_conflits(lues), "ecrire": bool(compte),
               "mandats": list(dict.fromkeys(mandats))}
        out.update(dc.listes_vue())

        def ranger():
            # Les plus récentes d'abord : reste, par ancre, la première écrite.
            premieres = {v["ancre"]: v["id"]
                         for v in _au_profil(dc, _versions_lues(dc)[0], compte)[0]}
            for e in out["entrees"]:
                e.setdefault("depuis", premieres.get(e["ancre"], e["id"]))
        if lues:
            au_mieux("le rang des règles (base méta)", ranger, None)
            concernes = au_mieux("les chiffres des règles", lambda: (
                liens_core.chiffres_par_regle(out["entrees"], _chiffres_lus())), {})
            for e in out["entrees"]:
                e["chiffres"] = concernes.get(e["id"], [])
        # Le circuit des règles : ce serveur range des demandes (un châssis
        # d'avant lui écrit encore en vigueur), et les périmètres qu'une
        # règle peut nommer — une clé, un libellé, jamais une personne.
        circuit = _voisin("circuit_core")
        out["circuit"] = circuit is not None
        if circuit is not None and compte:
            kw = {"meta_db": meta_db, "dialect": dialecte()}
            au_mieux("qui décide de chaque règle (base méta)", lambda: circuit.avec_decideurs(
                conn_factory, out["entrees"], compte["id"], **kw), None)
            sans_responsable = au_mieux("domaines sans responsable (base méta)", lambda: (
                circuit.domaines_a_defaut(conn_factory, compte["id"], **kw)), [])
            out["perimetres"] = au_mieux("groupes (base méta)", lambda: [
                {"cle": g["cle"], "libelle": g["libelle"], "transversal": g["transversal"],
                 "responsable": bool(g["responsables"])}
                for g in circuit.groupes(conn_factory, meta_db=meta_db, dialect=dialecte())], [])
            # Un domaine que nomme seulement une règle hors de son profil ne se dit pas.
            dits = {p["cle"] for p in out["perimetres"]} | {v.get("domaine") for v in lues}
            out["mandats"] = list(dict.fromkeys(
                out["mandats"] + [d for d in sans_responsable if d in dits]))
        if len(lues) > _VIVANTE_MAX:
            out["tronque"] = True
        return out

    def _calculees(tables, compte):
        """Les tables calculées parmi ces tables, si ce compte les lit
        (`tables_calculees_core.au_lecteur`) ; aucune quand la base se tait."""
        return au_mieux("les tables calculées", lambda: tables_calculees_core.au_lecteur(
            tables_calculees_core.lues_par(conn_factory, tables, **comptes_kw()), visibilite,
            (compte or {}).get("profil")), [])

    def _rappels_doctrine(sql, request=None):
        """Ce que `rappels_doctrine` rend : les pièges en vigueur que le
        lecteur lit, dont les tables croisent celles de `sql` — chacun dit
        d'où il vient (`rappel_en_base`) —, puis la table calculée qui ne se
        reconstruit plus (`tables_calculees_core.arret_dit`). Base muette :
        aucun (la console garde ceux de son linter)."""
        dc = _voisin("doctrine_core")
        if not _vivante_ici(dc):
            return []
        # La console lit le compte dans la tâche de sa requête ; à défaut (un
        # fil), là où la porte l'a rangé.
        compte = comptes_core.courant() or getattr(getattr(request, "state", None),
                                                   "compte", None)
        calculees = _calculees(dc.tables_lues(sql), compte)
        arrets = [{"trap": None, "title": dit}
                  for dit in tables_calculees_core.arret_dit(calculees).splitlines()]
        entrees = [e for e in _courantes(dc)[0] if e.get("genre") == "piege"]
        if not entrees:
            return arrets
        visibles = _au_profil(dc, entrees, compte)[0]
        versions = [v for v in _versions_lues(dc)[0] if v.get("genre") == "piege"]
        return [rappel_en_base(dc, r, visibles, date.today()) for r in dc.rappels_sql(
            sql, dc.pieges(visibles, versions, _au_profil(dc, versions, compte)[0]),
            [s for c in calculees for s in c["sources"]])] + arrets

    app.state.doctrine_socle["rappels_doctrine"] = _rappels_doctrine

    # ── Les KPI en SQL : la base méta, sous le profil de leur auteur ────
    # Ils VIVENT dans la base méta (`kpi_sql`). Ce qui sert une donnée (la
    # valeur, l'historique, les notes, la provenance) se juge sous le profil
    # du LECTEUR, en échec FERMÉ ; une liste, en échec ouvert.
    kpis_sql_lus = {"t": None, "generation": 0, "defns": [], "erreur": None}
    verrou_kpis_sql = threading.Lock()
    kpis_sql_dits = set()

    def dire_kpi_sql(quoi, e):
        """Un échec autour d'un KPI en SQL, au journal du serveur — une fois
        par (quoi, classe) : le client n'en reçoit que la classe."""
        cle = (quoi, type(e).__name__)
        if cle not in kpis_sql_dits:
            kpis_sql_dits.add(cle)
            journal("KPI en SQL : %s — %s: %s" % (quoi, type(e).__name__, e))

    def _oublier_kpis_sql():
        """Une écriture du cockpit : la lecture suivante relit la base — et
        une lecture partie avant l'écriture n'est pas gardée."""
        with verrou_kpis_sql:
            kpis_sql_lus["generation"] += 1
            kpis_sql_lus["t"] = None

    def _kpis_sql_courants():
        """→ les définitions COURANTES des KPI en SQL (`kpi_sql_core.courants`),
        tous lecteurs confondus — le filtre du lecteur vient après —, sans
        celles qu'un module recouvre : le module gagne. Relues au plus une
        fois par `_KPI_SQL_TTL_S` secondes, et aussitôt après une écriture du
        cockpit. Base muette : son erreur se lève, gardée elle aussi — une
        base en panne n'est pas martelée à chaque page. Lecture seule : une
        table absente se lit vide."""
        maintenant = time.monotonic()
        with verrou_kpis_sql:
            generation = kpis_sql_lus["generation"]
            t = kpis_sql_lus["t"]
            fraiche = t is not None and 0 <= maintenant - t < _KPI_SQL_TTL_S
            lu = (kpis_sql_lus["defns"], kpis_sql_lus["erreur"])
        if not fraiche:
            try:
                lu = (kpi_sql_core.courants(conn_factory, cles_modules=set(kpi_par_cle),
                                            meta_db=meta_db, dialect=dialecte(), au_mieux=False),
                      None)
            except Exception as e:  # noqa: BLE001 — gardée aussi, puis levée
                lu = ([], e)
            with verrou_kpis_sql:
                if kpis_sql_lus["generation"] == generation:
                    kpis_sql_lus.update(t=maintenant, defns=lu[0], erreur=lu[1])
        if lu[1] is not None:
            raise lu[1].with_traceback(None)
        return lu[0]

    def _lecteur():
        """Le compte du lecteur, lu dans la tâche de sa requête."""
        return comptes_core.courant()

    def _verdict(defn):
        """Ce KPI en SQL se sert-il au lecteur ? True, False, ou None quand la
        preuve ne se fait pas (`kpi_sql_core.visible`). Sans compte lu (un
        chemin déclaré public) : False — jamais le badge."""
        compte = comptes_core.courant()
        if not compte:
            return False
        return kpi_sql_core.visible(defn, compte, preuves)

    def _kpis_sql_visibles():
        """→ (les définitions que le lecteur lit, par titre ; lisible) : ses
        privés et les partagés dont le profil de son compte PROUVE la requête
        (`kpi_sql_core.visibles` : une connexion du profil pour toute la
        liste, chaque preuve gardée cinq minutes).
        ÉCHEC OUVERT d'une liste : une preuve sans verdict retire l'entrée ;
        base muette → ([], False), dite une fois au journal du serveur."""
        try:
            defns = _kpis_sql_courants()
        except Exception as e:  # noqa: BLE001
            dire_kpi_sql("définitions illisibles (base méta)", e)
            return [], False
        compte = comptes_core.courant()
        defns = kpi_sql_core.visibles(defns, compte, preuves) if compte else []
        return trier_kpis_sql(defns), True

    def _kpi_sql_lu(key):
        """→ (la définition courante de la clé servie `key`, le verdict du
        lecteur : True, False, ou None quand la preuve ne se fait pas) — sur
        la lecture gardée des définitions : la visibilité d'une clé `sql_`
        pour son historique, ses notes, sa provenance. Inconnue, recouverte
        par un module, ou base muette : (None, False) — fermé."""
        cle = kpi_sql_core.cle_de(key)
        if cle is None or kpi_sql_core.recouverte(key, kpi_par_cle):
            return None, False
        try:
            defn = next((d for d in _kpis_sql_courants() if d["cle"] == cle), None)
        except Exception:  # noqa: BLE001 — base muette : rien ne se sert
            return None, False
        if defn is None:
            return None, False
        return defn, _verdict(defn)

    def _prive_d_un_autre(defn, compte):
        """Le KPI privé d'un autre compte : il ne se sert qu'à son auteur, et
        se lit, pour tout autre — un superadmin compris —, comme une clé
        inconnue : sa clé ne dit pas qu'il existe."""
        return (bool(compte) and defn.get("portee") == "prive"
                and not kpi_sql_core._du_compte(defn, compte))

    def _refus_kpi_sql(key, defn, verdict):
        """Un KPI en SQL que le lecteur ne lit pas → `(statut, message)`,
        journalisé : 403 hors du profil — la cause et le geste quand le refus
        vient de la vue que lit sa requête (`Preuves.vue_sans_preuve`), qui ne
        se prouve sous aucun profil : `kpi_sql_core.KPI_SUR_UNE_VUE`, qui ne
        nomme ni la vue ni ses tables ; 503 quand sa table calculée attend un
        accord (`kpi_sql_core.SANS_SA_TABLE`) — le cockpit reconnaît ces deux
        phrases à leur début (`REFUS_SQL_VUE`, `REFUS_SQL_TABLE` de core.js) et
        les montre telles quelles ; 503 aussi quand la preuve n'a pas pu se faire (la connexion
        du profil ne s'ouvre pas, la base ne répond pas) — la classe seule au
        client, le détail de la sonde au journal du serveur, une fois par
        profil et par erreur."""
        journaliser("refus", "kpi %s" % key)
        profil = (_lecteur() or {}).get("profil")
        if verdict is None:
            erreur = preuves.erreur(profil, defn) or ""
            if erreur == kpi_sql_core.SANS_SA_TABLE:
                return 503, "KPI indisponible : %s" % erreur
            if erreur and ("preuve", profil, erreur) not in kpis_sql_dits:
                kpis_sql_dits.add(("preuve", profil, erreur))
                journal("KPI en SQL : preuve impossible sous le profil %s — %s" % (profil, erreur))
            return 503, ("les droits de votre profil n'ont pas pu être vérifiés : aucune carte "
                         "n'est affichée (%s)"
                         % (erreur.split(":", 1)[0].strip() or "erreur"))
        if profil and preuves.vue_sans_preuve(profil, defn):
            return 403, kpi_sql_core.KPI_SUR_UNE_VUE
        return 403, "votre profil n'a pas accès à ce KPI"

    def refus_kpi_sql(key, defn, verdict):
        """`_refus_kpi_sql`, en réponse (le retrait d'un superadmin)."""
        statut, message = _refus_kpi_sql(key, defn, verdict)
        return JSONResponse({"error": message}, status_code=statut)

    def _juger_kpi_sql(key):
        """LE jugement d'une clé `sql_<cle>` qui n'est pas celle d'un module —
        sa valeur, son historique, ses notes, sa vue, sa provenance : une
        seule fonction, une seule réponse. → `(defn, None)` quand le lecteur
        la lit, `(defn|None, (statut, message))` sinon, dans cet ordre :

        - la définition COURANTE, relue à chaque appel
          (`kpi_sql_core.definition`, lecture stricte, jamais de création) :
          inconnue, retirée, recouverte par un module (à la casse près) →
          404 « KPI inconnu » ; base muette → 503 (`BASE_MUETTE`) ;
        - le KPI privé d'un autre → 404 « KPI inconnu », comme une clé
          inconnue — et journalisé comme elle, du même détail sans la clé
          (`INCONNU_AU_JOURNAL`) : le journal ne distingue pas l'un de
          l'autre ;
        - la preuve du lecteur (`kpi_sql_core.visible` : EXPLAIN sous son
          profil) : refus → 403, preuve impossible → 503 (`_refus_kpi_sql`,
          journalisé)."""
        try:
            defn = kpi_sql_core.definition(conn_factory, key, meta_db=meta_db, dialect=dialecte())
        except Exception as e:  # noqa: BLE001 — base méta injoignable : rien ne se sert
            dire_kpi_sql("définition illisible (base méta)", e)
            return None, (503, "KPI illisible : " + BASE_MUETTE)
        if (defn is None or defn.get("forme") not in kpi_sql_core.FORMES
                or kpi_sql_core.recouverte(key, kpi_par_cle)
                or _prive_d_un_autre(defn, _lecteur())):
            journaliser("refus", INCONNU_AU_JOURNAL)
            return None, (404, "KPI inconnu")
        verdict = _verdict(defn)
        if verdict is not True:
            return defn, _refus_kpi_sql(key, defn, verdict)
        return defn, None

    def juger(key, quoi=None):
        """LE jugement d'un KPI pour qui le demande — celui de sa valeur
        (`/api/kpi/{key}`), que le magasin applique aussi à son historique,
        ses notes, sa vue et sa provenance (`kpi_store_core.creer_routes`) :
        ils répondent comme la valeur. → `(refus, portee)` :

        - une clé `sql_<cle>` : `_juger_kpi_sql` — 404 « KPI inconnu » pour
          l'inconnu, le retiré et le privé d'un autre, 403 hors du profil,
          503 ; servie, sa portée : `kpi` (sa définition, pour la
          provenance), `definition` (son empreinte : l'historique ne rend
          que les lignes de celle-ci) et, pour les notes, `depuis`
          (`kpi_sql_core.debut_de_la_definition` : celles écrites depuis
          qu'elle est en vigueur, jamais sous la version privée d'un autre
          auteur ; ses versions lues par pages, bornées — au-delà, depuis
          la version courante ; base muette : 503, rien ne se sert) ;
        - un module : une clé inconnue → 404 « KPI inconnu », un module hors
          du profil → 403 (503 quand les droits ne se mesurent pas),
          journalisés (`_refus_module`)."""
        if key not in kpi_par_cle and kpi_sql_core.cle_de(key) is not None:
            defn, refus = _juger_kpi_sql(key)
            if refus is not None:
                return refus, None
            kd = kpi_sql_core.kpi_dict(defn)
            portee = {"kpi": kd, "definition": kd["empreinte"]}
            if quoi == "notes":
                try:
                    portee["depuis"] = kpi_sql_core.debut_de_la_definition(
                        conn_factory, defn, meta_db=meta_db, dialect=dialecte())
                except Exception as e:  # noqa: BLE001 — ce qui sert une donnée échoue fermé
                    dire_kpi_sql("versions illisibles (base méta)", e)
                    return (503, "KPI illisible : " + BASE_MUETTE), None
            return None, portee
        if key not in kpi_par_cle:
            return (404, "KPI inconnu"), None
        if any(k["key"] == key for k in visibles()[0]):
            return None, {}
        return _refus_module(key), None

    # L'état des comptes qui signent les KPI en SQL (« (compte fermé) »),
    # relu sur la base méta, gardé une minute.
    etats_auteurs = EtatsAuteurs(
        lambda cid: comptes_core.par_id(conn_factory, cid, meta_db=meta_db, dialect=dialecte()))

    def _kpi_sql_de_meta(dc, d, arretees, validations):
        """Une entrée de `kpis_sql` (`/api/meta`) : la forme d'une entrée de
        `kpis`, et ce qu'elle est — son auteur tel qu'on le lit partout
        (`auteur_kpi_sql` : « (signature non vérifiée) » pour la CLI, « (compte
        fermé) » quand son compte l'est), sa portée, `sql` ; et `periode:
        "serveur"` quand sa requête suit la période (`:debut` et `:fin` —
        la clé n'est là que pour lui : un KPI en SQL qui ne la suit pas ne la
        porte pas) ; `unite`, s'il en a une ; `donnees_du`, quand une table
        calculée qu'il lit ne se reconstruit plus : le jour dont datent ses
        données ; et `validation`, quand le responsable de la BI l'a validé
        (`references_core.validations`)."""
        kd = kpi_sql_core.kpi_dict(d)
        out = {"key": kd["key"], "title": kd["title"], "type": kd["type"],
               "description": kd["description"],
               "auteur": auteur_kpi_sql(dc, d, etats_auteurs),
               "portee": d.get("portee"), "sql": True}
        if kpi_sql_core.periodique(d):
            out["periode"] = "serveur"
        if d.get("unite"):
            out["unite"] = d["unite"]
        dates = [arretees[s] for s in d["sources"] if s in arretees]
        if dates:
            out["donnees_du"] = min(dates)
        if d["cle"] in validations:
            out["validation"] = validations[d["cle"]]
        return out

    def _kpis_sql_meta():
        """`kpis_sql` de `/api/meta` : les KPI en SQL que le lecteur lit — ses
        privés compris —, par titre (`_KPIS_SQL_MAX` au plus,
        `kpis_sql_tronque` au-delà). Base muette : []."""
        defns, _ = _kpis_sql_visibles()
        dc, servis = _voisin("doctrine_core"), defns[:_KPIS_SQL_MAX]
        arretees = {c["table"]: c["arretee_le"] for c in _calculees(
            [s for d in servis for s in d["sources"]], comptes_core.courant()) if c["arretee_le"]}
        validations = au_mieux("les KPI validés", lambda: references_core.validations(
            conn_factory, servis, root=racine(), **comptes_kw()), {})
        out = {"kpis_sql": [_kpi_sql_de_meta(dc, d, arretees, validations) for d in servis]}
        if len(defns) > _KPIS_SQL_MAX:
            out["kpis_sql_tronque"] = True
        return out

    def _registre():
        """Le registre que lit la provenance (`/api/kpi/{key}/source`) : les
        modules, puis les KPI en SQL courants, sans leur calcul — leur
        provenance est leur requête. Base muette : les modules seuls."""
        try:
            sql = [kpi_sql_core.kpi_dict(d) for d in _kpis_sql_courants()]
        except Exception:  # noqa: BLE001 — la provenance d'un module se sert quand même
            sql = []
        return list(kpis) + sql

    # ── Les tableaux : la base méta, sous les comptes ───────────────────
    # Un tableau est à un COMPTE (`tableaux_core`). Un tableau NOMME des
    # clés, il ne donne aucune donnée : ses cartes se jugent sous le compte du LECTEUR, UNE
    # fois par requête (`LectureDesCartes` : les modules et les clés
    # `sql_`), celles qu'il ne lit pas se comptent sans se nommer, et le
    # tableau d'un autre dont il ne voit aucune carte n'existe pas pour lui
    # (`tableau_au_lecteur`) — la valeur de chaque carte se juge encore à sa
    # route (`/api/kpi/{key}`). Un officiel se vérifie à chaque lecture
    # (`tableaux_core.verifier`) : il n'engage que s'il le mérite encore.
    def _lecture_des_cartes(compte, a_neuf=False):
        """→ `LectureDesCartes` : LE jugement des cartes pour le LECTEUR
        `compte`, le temps de la requête — les modules par la mesure des
        droits de son profil (`visibles`, lue ici UNE fois : la liste et son
        erreur du même objet), les clés `sql_` par la preuve de leur requête
        (`preuves`), sur les définitions courantes (`_kpis_sql_courants`)
        sans le privé d'un autre, qui se lit comme une clé inconnue. Base
        muette : une clé `sql_` vaut connue, et sans verdict — jamais
        montrée, jamais perdue à la modification suivante. `a_neuf` : les
        définitions se RELISENT en base, pas la lecture gardée 30 s — pour
        un geste qui retire des cartes pour tous (`retirer_masquees`) : un
        KPI en SQL qu'un autre processus vient de définir, inconnu d'ici,
        ne part pas pour un « inconnu » périmé."""
        vus, _, _, erreur = visibles(compte)
        try:
            courantes = (kpi_sql_core.courants(conn_factory, cles_modules=set(kpi_par_cle),
                                               meta_db=meta_db, dialect=dialecte(),
                                               au_mieux=False)
                         if a_neuf else _kpis_sql_courants())
            defns = {kpi_sql_core.PREFIXE + d["cle"]: d for d in courantes
                     if not _prive_d_un_autre(d, compte)}
            erreur_defns = None
        except Exception as e:  # noqa: BLE001 — base muette : voir ci-dessus
            defns, erreur_defns = None, type(e).__name__
        return LectureDesCartes(kpi_par_cle, [k["key"] for k in vus], defns, compte, preuves,
                                erreur, erreur_defns)

    def _verifies(tableaux):
        """Les officiels de `tableaux`, vérifiés à la lecture → `{id:
        verdict}` (`tableaux_core.verifier` : des lectures en lot, échec
        fermé, jamais une exception ; rien ne s'écrit)."""
        return tableaux_core.verifier(conn_factory, tableaux, racine(), **comptes_kw())

    def _tableau_servi(t, L, verdicts=None):
        """Un tableau tel que le cockpit le lit : `{"id", "titre", "portee",
        "domaine", "proprietaire" (son libellé : « (compte fermé) » quand il
        l'est), "modifiable", "supprimable" (pour CE lecteur), "cartes"
        (celles qu'il voit, dans l'ordre), "masquees" (le nombre de celles
        qu'il ne lit sûrement pas), "officialise_le", "modifie_le",
        "version" (le témoin qu'un PUT renvoie)}`, plus `"mesure":
        "indisponible"` quand des cartes ne se jugent pas (la mesure de ses
        droits en panne, une preuve sans réponse : ni montrées, ni comptées
        hors de son profil) et, pour un officiel, sa vérification
        (`verdicts`, sinon lue ici) : `"engage": true, "verifie_le"`, ou
        `"engage": false, "suspendu": [motifs]` — et leurs nombres
        (`"non_confirmees"`, `"en_derive"`) seulement à qui voit toutes ses
        cartes (`verdict_au_lecteur`) ; `"aucun_rejeu": true`, à tous, quand
        le core installé n'a encore aucun rejeu — ; ni l'identifiant de son
        propriétaire, ni qui l'a officialisé."""
        vus, masquees, sans_verdict = cartes_au_lecteur(t.get("cartes"), L.verdict, L.connue)
        out = {"id": t["id"], "titre": t.get("titre"), "portee": t.get("portee"),
               "domaine": t.get("domaine"), "proprietaire": proprietaire_vu(t, etats_auteurs),
               "modifiable": bool(t.get("modifiable")), "supprimable": bool(t.get("supprimable")),
               "cartes": vus, "masquees": masquees, "officialise_le": t.get("officialise_le"),
               "modifie_le": t.get("modifie_le"), "version": t.get("version")}
        if sans_verdict:
            out["mesure"] = "indisponible"
        if t.get("portee") == "officiel":
            verdicts = _verifies([t]) if verdicts is None else verdicts
            out.update(verdict_au_lecteur(
                verdicts.get(t["id"]) or {"engage": False, "suspendu": ["calibration"]},
                masquees, sans_verdict))
        return out

    def _espace_servi(e, L):
        """« Mon espace » tel que le cockpit le lit : `{"id", "cartes"
        (celles que le lecteur voit), "masquees", "version"}` — et `"mesure":
        "indisponible"` quand des cartes ne se jugent pas —, ou None."""
        if not e:
            return None
        vus, masquees, sans_verdict = cartes_au_lecteur(e.get("cartes"), L.verdict, L.connue)
        out = {"id": e["id"], "cartes": vus, "masquees": masquees, "version": e.get("version")}
        if sans_verdict:
            out["mesure"] = "indisponible"
        return out

    def _tableaux_meta():
        """`tableaux` et `espace` de `/api/meta` : les tableaux que le compte
        lit — `{"id", "titre", "portee"}`, et pour un officiel sa
        vérification (`engage`, … ; ses nombres à qui voit toutes ses cartes,
        `verdict_au_lecteur`), dans l'ordre du moteur, sans le tableau d'un
        autre dont il ne voit aucune carte, `_TABLEAUX_MAX` au plus
        (`tableaux_tronque` au-delà ; `tableaux_mesure: "indisponible"` quand
        des tableaux d'autres ont été retenus faute de verdict,
        `tableaux_au_lecteur`) — et les cartes de son « Mon espace » qu'il
        voit (`{"cartes"}`), ou None. Sans compte lu : `[]` et None. AU
        MIEUX : une base muette rend la forme vide, dite une fois au journal
        du serveur."""
        compte = _lecteur()
        out = {"tableaux": [], "espace": None}
        if not compte:
            return out
        liste = au_mieux("tableaux (base méta)", lambda: tableaux_core.lister(
            conn_factory, compte, **comptes_kw()), [])
        esp = au_mieux("« Mon espace » (base méta)", lambda: tableaux_core.espace(
            conn_factory, compte, **comptes_kw()), None)
        if not liste and not esp:
            return out
        L = _lecture_des_cartes(compte)
        L.prouver([c for t in liste for c in t.get("cartes") or ()]
                  + list((esp or {}).get("cartes") or ()))
        liste, retenus = tableaux_au_lecteur(liste, compte, L.verdict, L.connue)
        servis = liste[:_TABLEAUX_MAX]
        verdicts = _verifies(servis)
        out["tableaux"] = []
        for t in servis:
            _, masquees, sans_verdict = cartes_au_lecteur(t.get("cartes"), L.verdict, L.connue)
            out["tableaux"].append(dict(
                {"id": t["id"], "titre": t.get("titre"), "portee": t.get("portee")},
                **(verdict_au_lecteur(verdicts.get(t["id"]), masquees, sans_verdict) or {})))
        if len(liste) > _TABLEAUX_MAX:
            out["tableaux_tronque"] = True
        if retenus:
            out["tableaux_mesure"] = "indisponible"
        if esp:
            out["espace"] = {"cartes": cartes_au_lecteur(esp.get("cartes"), L.verdict,
                                                         L.connue)[0]}
        return out

    def _ce_qui_lit(table):
        """Ce qui lit une table calculée, parmi ce que le compte connecté
        voit (`tables_calculees_core.touche`) ; None quand cela ne se sait
        pas."""
        return au_mieux("ce qui lit une table calculée", lambda: tables_calculees_core.touche(
            table, kpis_sql=_kpis_sql_visibles()[0], tableaux=tableaux_core.lister(
                conn_factory, comptes_core.courant(), **comptes_kw())), None)

    # ── /api/meta ────────────────────────────────────────────────────────
    _monter_meta(
        app, _calibration=_calibration, _cartes=_cartes, _demo=_demo,
        _icones=_icones, _kpis_sql_meta=_kpis_sql_meta, _licence=_licence, _optionnel=_optionnel,
        _sante=_sante, _tableaux_meta=_tableaux_meta, au_mieux=au_mieux, cfg=cfg,
        comptes_kw=comptes_kw, conn_factory=conn_factory, get_ctx=get_ctx, journal=journal,
        racine=racine, rapports_lisibles=rapports_lisibles, root=root, visibilite=visibilite,
        visibles=visibles)

    # ── /api/kpi/{key} ───────────────────────────────────────────────────
    delai_carte = _monter_kpi(
        app, _demo=_demo, _juger_kpi_sql=_juger_kpi_sql, au_mieux=au_mieux, bornes_sql=bornes_sql,
        cache=cache, cfg=cfg, dire_kpi_sql=dire_kpi_sql, get_ctx=get_ctx, journal=journal,
        journaliser=journaliser, juger=juger, kpi_par_cle=kpi_par_cle, ouvrir_profil=ouvrir_profil,
        racine=racine)

    # ── /api/periode/kpi/{key} — une carte périodique, pour des bornes ──
    _oublier_periodes = _monter_periode(
        app, _juger_kpi_sql=_juger_kpi_sql, cache=cache, delai_carte=delai_carte,
        dire_kpi_sql=dire_kpi_sql, get_ctx=get_ctx, journal=journal, journaliser=journaliser,
        juger=juger, kpi_par_cle=kpi_par_cle, ouvrir_profil=ouvrir_profil)

    # ── Le recalcul global, avec refroidissement ────────────────────────
    _monter_recalcul(
        app, _oublier_periodes=_oublier_periodes, cache=cache, cfg=cfg, delai=delai,
        get_ctx=get_ctx, journaliser=journaliser, kpis=kpis, visible=visible)

    # ── /api/explication/{key} — depuis le module KPI ───────────────────
    _monter_explication(app, kpi_par_cle=kpi_par_cle, refus_profil=refus_profil, visible=visible)

    # ── Les rapports de conformité ──────────────────────────────────────
    _monter_rapports(
        app, conn_factory=conn_factory, dialecte=dialecte, gardes=gardes, journal=journal,
        journaliser=journaliser, meta_db=meta_db, rapports_lisibles=rapports_lisibles)

    # ── Le magasin : historique, notes, consultations, source ───────────
    _monter_magasin(
        app, _registre=_registre, auteur=auteur, conn_factory=conn_factory, journaliser=journaliser,
        juger=juger, visible=visible)

    # ── Les vues du cockpit : la doctrine ───────────────────────────────
    _monter_vues(
        app, _au_profil=_au_profil, _oublier_versions=_oublier_versions,
        _tables_dites=_tables_dites, _versions_lues=_versions_lues, _vivante=_vivante,
        _vivante_ici=_vivante_ici, au_mieux=au_mieux, comptes_kw=comptes_kw,
        conn_factory=conn_factory, dialecte=dialecte, dire_une_fois=dire_une_fois,
        erreurs_dites=erreurs_dites, journal=journal, juger=juger, kpi_par_cle=kpi_par_cle,
        meta_db=meta_db, racine=racine, visibilite=visibilite)

    # ── Les demandes de l'équipe : demander, répondre, suivre ───────────
    _monter_demandes(
        app, _lecture_des_cartes=_lecture_des_cartes, _oublier_versions=_oublier_versions,
        comptes_kw=comptes_kw, conn_factory=conn_factory, journal=journal, kpi_par_cle=kpi_par_cle,
        ouvrir_profil=ouvrir_profil, racine=racine, visibilite=visibilite)

    # ── Les règles qu'un compte garde pour lui, et les groupes ──────────
    _monter_circuit(app, _vivante_ici=_vivante_ici, comptes_kw=comptes_kw,
                    conn_factory=conn_factory, dialecte=dialecte, journal=journal,
                    meta_db=meta_db)

    # ── Les KPI en SQL : les définitions, l'écriture, le retrait ────────
    _monter_kpi_sql(
        app, _kpis_sql_visibles=_kpis_sql_visibles, _lecteur=_lecteur,
        _oublier_kpis_sql=_oublier_kpis_sql, _prive_d_un_autre=_prive_d_un_autre, _verdict=_verdict,
        bornes_sql=bornes_sql, comptes_kw=comptes_kw, conn_factory=conn_factory, dialecte=dialecte,
        dire_kpi_sql=dire_kpi_sql, erreurs_dites=erreurs_dites, etats_auteurs=etats_auteurs,
        journal=journal, journaliser=journaliser, kpis=kpis, kpis_sql_dits=kpis_sql_dits,
        meta_db=meta_db, ouvrir_profil=ouvrir_profil, preuves=preuves, racine=racine,
        refus_kpi_sql=refus_kpi_sql, visibilite=visibilite)

    # ── Ce que veulent dire les tables et leurs champs ──────────────────
    _monter_donnees(app, _ce_qui_lit=_ce_qui_lit, comptes_kw=comptes_kw, conn_factory=conn_factory,
                    invalider=_visibilite_invalider, journal=journal, ouvrir_profil=ouvrir_profil,
                    racine=racine)

    # ── Les tableaux : les lire, les composer, « Mon espace » ───────────
    _monter_tableaux(
        app, _espace_servi=_espace_servi, _lecture_des_cartes=_lecture_des_cartes,
        _tableau_servi=_tableau_servi, _verifies=_verifies, au_mieux=au_mieux,
        comptes_kw=comptes_kw, conn_factory=conn_factory, dialecte=dialecte,
        dire_une_fois=dire_une_fois, journal=journal, kpi_par_cle=kpi_par_cle, meta_db=meta_db,
        racine=racine)

    # ── Les profils de droits (superadmin ; les gestes, sur le poste) ───
    _monter_profils(app, conn_factory=conn_factory, kw=comptes_kw, journal=journal,
                    root=racine(), visibilite=visibilite, kpis=kpis,
                    invalider=_visibilite_invalider)

    # ── L'index et les statiques, sans cache navigateur ─────────────────
    _monter_statiques(app, web_dir=web_dir)
