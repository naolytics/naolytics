"""L'hébergement délégué par un clic — DigitalOcean (MANAGED par doctrine-core).

La ligne de commande, ses règles et ses sorties : `USAGE` et `EPILOG`.

Ce que ce module retire à la personne qui installe : le jeton d'API créé à
la main puis collé dans `.env`, le serveur de base de données créé dans la
console, son adresse d'administration recopiée, son pare-feu réglé à la
main. Il lui reste ce qui l'identifie et ce qui engage : ouvrir le compte,
accorder l'autorisation sur la page de l'hébergeur, dire oui à chaque coût.

**L'autorisation** (`autoriser`) suit le parcours que l'hébergeur documente
pour une application installée sur un poste — OAuth 2.1, code
d'autorisation et PKCE (RFC 7636, RFC 8252) :

- ce poste s'inscrit chez l'hébergeur comme client PUBLIC (`/register`,
  RFC 7591) : il n'a pas de secret et n'en reçoit pas. Chaque autorisation
  inscrit le sien, avec l'adresse de retour exacte qu'elle écoute ; celui
  de l'autorisation précédente est supprimé ensuite, et celui d'une
  autorisation qui n'aboutit pas l'est aussitôt ;
- la page de l'hébergeur s'ouvre dans le navigateur de la personne, qui
  s'y connecte et accorde elle-même ; ce qui est demandé lui est dit
  avant que la page ne s'ouvre (`autoriser` l'imprime) — rien n'est
  affirmé de ce que cette page montre ;
- le retour arrive sur la boucle locale (`127.0.0.1`, un port libre), où
  ce processus l'attend : `state` comparé en temps constant, puis le code
  échangé contre un jeton avec le vérificateur PKCE que lui seul connaît.
  Un retour sans le bon `state` ne clôt pas l'attente : il est ignoré ;
- le jeton d'accès vaut une heure ; le jeton de renouvellement, à usage
  unique, le refait (`jeton`) sous un verrou — deux commandes lancées
  ensemble ne se le prennent pas.

Rien ne passe par le mainteneur ni par le control plane : l'échange se
fait entre le poste et l'hébergeur. L'accès est rangé dans
`.doctrine/hebergeur.json` (0600), un dossier que git ignore et que l'image
n'embarque pas — `autoriser` refuse si git ne l'ignore pas. Il ne s'affiche
jamais : ni un jeton, ni le code du retour (le journal du petit serveur
local est muet, son chemin le porterait). L'adresse d'autorisation, elle,
ne porte ni jeton ni mot de passe — le vérificateur reste dans ce
processus — et ne sert que sur ce poste, le temps de cette demande : elle
s'imprime avec `--imprimer`, pour un poste dont le navigateur ne s'ouvre
pas seul.

**Deux jeux de portées** (`PORTEES`) : `installation` — lire, créer et
mettre à jour les applications et les bases, lire l'accès d'administration
d'une base — et `applications`, qui suffit la mise en ligne faite. Une
nouvelle autorisation remplace la précédente : c'est ainsi que la
délégation se réduit, dans une équipe qui porte autre chose que
l'installation — `etat` le compte chez l'hébergeur : les applications et
les serveurs de base que l'accord couvre hors de l'instance.

**Quelle délégation sert** (`deploy_core.Contexte`) : un jeton collé dans
`.env` (`DO_API_TOKEN`) d'abord — c'est le repli d'un poste où
l'autorisation n'est pas possible, et il l'emporte tant qu'il y est —,
sinon l'autorisation rangée ici.

**Le serveur de base de données** (`base`, `creer`, `rattacher`,
`suivre`) : `base` rend un plan par NOMS (moteur, version, taille, région),
validé contre ce que l'hébergeur propose ce jour-là, sans rien créer ;
`creer` le crée après le oui du client — l'empreinte du plan lie son oui à
ce qu'il a lu. Le prix ne se lit pas par l'API de l'hébergeur : l'agent le
lit sur sa page de tarifs au moment de le dire. Un serveur qui EXISTE déjà
ne se recrée pas : celui que porte l'adresse d'administration déjà posée,
ou celui qui porte le nom du plan (une création dont la réponse s'est
perdue), se rattache (`rattacher --id`) — `base` le dit et `creer` refuse.
Un plan de création nomme les autres serveurs du même moteur que la
délégation voit, et son empreinte les porte : un serveur apparu depuis le
plan montré la change. `suivre --nom NOM` attend que le serveur réponde,
puis pose son adresse d'administration dans `.env`
(`DOCTRINE_ADMIN_DB_URL`) sans l'afficher : la commande NOMME le serveur,
et refuse si celui que `deploiement.base_id` désigne en porte un autre —
ce fichier s'écrit à la main.

**Le pare-feu** (`pare_feu`, `regler`) n'admet que ce dont la base a
besoin : l'application (`deploiement.app_id`), et ce poste tant que
l'installation s'y fait. `pare_feu` rend le plan et son empreinte ;
`regler` l'applique après le oui du client, puis relit. L'adresse du poste
est celle que le SERVEUR voit — lue par une connexion d'administration,
jamais demandée à un service tiers. Les règles déjà posées sont gardées ;
rien ne se retire sans `--retirer`. Un serveur sans aucune règle n'est
restreint par rien : un plan qui le laisserait ainsi est un refus, jamais
un « rien à changer ».

**Ce qui engage a son verbe** : `base` et `pare_feu` lisent, `creer`,
`rattacher`, `suivre` et `regler` écrivent. Les règles de permission d'une
instance (`.claude/settings.json`) portent sur un préfixe de commande :
elles demandent toujours l'accord pour les seconds, `autoriser` et
`revoquer` compris, et refusent à l'agent la lecture de l'accès rangé.

Stdlib uniquement à l'import (pymysql chargé par `db_core.open_conn` pour
la seule lecture de l'adresse du poste), Python 3.9. L'ouvreur HTTP, le
navigateur et la sonde sont injectables : la suite ne touche ni le réseau
ni un navigateur.
"""
import argparse
import base64
import contextlib
import hashlib
import hmac
import html
import http.server
import ipaddress
import json
import os
import re
import secrets as _secrets
import signal
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import cli_core, deploy_core, secret
from .sync import config as _config

USAGE = """\
L'hébergement, délégué par une autorisation dans le navigateur ; puis le
serveur de base de données et son pare-feu.

  python3 -m core.hebergeur_core autoriser [--portees installation|applications]
        [--delai S] [--imprimer]
  python3 -m core.hebergeur_core etat [--json]
  python3 -m core.hebergeur_core revoquer
  python3 -m core.hebergeur_core base [--nom NOM] [--region R] [--taille T] [--json]
  python3 -m core.hebergeur_core creer --plan EMPREINTE [--nom NOM] [--region R] [--taille T]
  python3 -m core.hebergeur_core rattacher --id ID
  python3 -m core.hebergeur_core suivre --nom NOM [--delai S] [--remplacer]
  .venv/bin/python -m core.hebergeur_core pare_feu [--ip ADRESSE] [--retirer VALEUR]
  .venv/bin/python -m core.hebergeur_core regler --plan EMPREINTE [--ip ADRESSE]
        [--retirer VALEUR]
  options : [--root DIR]
"""

EPILOG = """\
autoriser ouvre la page de l'hébergeur dans le navigateur du poste et
attend que la personne y accorde l'accès (--delai, 300 s) : lance-la avec
ce délai. Aucun jeton ne s'affiche ; l'accès reste sur le poste et se
renouvelle seul. revoquer le retire, chez l'hébergeur et sur le poste.
etat compte ce que l'accord couvre hors de cette instance.

base affiche le plan du serveur et son empreinte, sans rien créer ; creer
le crée, après le oui du client sur cette ressource payante et son prix lu
chez l'hébergeur. Un serveur qui existe déjà ne se recrée pas : rattacher
l'inscrit. suivre, qui le nomme, attend qu'il réponde, puis enregistre son
adresse d'administration dans .env sans l'afficher. pare_feu affiche son plan
et son empreinte ; regler l'applique après le oui du client, et relit.

Sorties : 0 fait · 1 refus (autorisation absente ou non accordée, délai,
refus de l'hébergeur) · 2 erreur interne.
"""

PLATEFORME = "digitalocean"
EMETTEUR = "https://cloud.digitalocean.com"
CHEMIN_AUTORISER = "/v1/oauth/authorize"
CHEMIN_JETON = "/v1/oauth/token"
CHEMIN_INSCRIRE = "/v1/oauth/register"
RETOUR = "/callback"
# La page de fin : le retour y renvoie aussitôt, pour que ni la barre
# d'adresse ni l'historique du navigateur ne gardent le code.
FIN = "/fin"
GRACE_S = 3
BOUCLE = "127.0.0.1"
# Le nom que la page de l'hébergeur montre à la personne avant son accord.
NOM_CLIENT = "Naolytics"
USER_AGENT = "doctrine-hebergeur"
DELAI_HTTP_S = 30
TAILLE_MAX = 1 << 20
# Les portées, telles que l'hébergeur les nomme. Une portée d'écriture
# exige ses lectures : elles se demandent avec elle.
_LECTURES = ("actions:read", "regions:read", "sizes:read")
_APPLICATIONS = ("app:read", "app:create", "app:update")
_BASES = ("database:read", "database:create", "database:update", "database:view_credentials")
PORTEES = {"installation": _LECTURES + _APPLICATIONS + _BASES,
           "applications": _LECTURES + _APPLICATIONS}
PORTEES_DEFAUT = "installation"
# L'accès rangé, et le verrou de son renouvellement (`.doctrine/`, ignoré
# par git, hors de l'image).
FICHIER = (".doctrine", "hebergeur.json")
VERROU = (".doctrine", "verrou-hebergeur")
VERROU_DELAI_S = 60
# Un jeton d'accès se refait un peu avant sa fin : une commande qui met un
# instant à joindre l'hébergeur ne part pas avec un jeton qui expire en route.
MARGE_S = 120
DELAI_AUTORISATION_S = 300
DELAI_MIN_S, DELAI_MAX_S = 30, 1800
# Le serveur de base de données.
MOTEUR = "mysql"
NOEUDS = 1
# La plus petite taille que l'hébergeur propose pour un nœud (relevé du
# 24/12/2026) ; `base` la valide contre ses options du jour.
TAILLE_BASE = "db-s-1vcpu-1gb"
ADMIN_ENV = "DOCTRINE_ADMIN_DB_URL"
DELAI_SUIVI_S = 900
INTERVALLE_SUIVI_S = 10
EN_LIGNE = "online"
_NOM_BASE = re.compile(r"^[a-z][a-z0-9-]{1,61}[a-z0-9]\Z")
# L'identifiant d'un serveur entre dans le chemin d'un appel : sa forme se
# juge avant (`.doctrine.json` est un fichier que tout le monde écrit).
_ID_BASE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,63}\Z")
PAR_PAGE = 200
_EMPREINTE = ("creation", "nom", "moteur", "version", "region", "taille", "noeuds",
              "autres")


# Le refus de l'assistant de déploiement : ce qui manque, et le geste qui le
# règle. UNE classe pour les deux modules — `deploy_core.Contexte` en lève
# ici, et ce module en lève dans les siens.
Refus = deploy_core.Refus

A_FAIRE_AUTORISER = ("python3 -m core.hebergeur_core autoriser — la personne accorde l'accès "
                     "dans son navigateur")
# La réduction : le geste qui ramène l'autorisation aux seules
# applications. Les portées de l'hébergeur ne se limitent pas à une
# ressource — celles des bases valent pour TOUTES les bases de l'équipe
# autorisée ; `etat` compte ce qu'elles couvrent hors de l'instance.
REDUIRE = "python3 -m core.hebergeur_core autoriser --portees applications"


# ── l'accès rangé sur le poste ──────────────────────────────────────────────

def chemin(root=None):
    return secret.racine(root) / FICHIER[0] / FICHIER[1]


def lire(root=None):
    """L'autorisation rangée ({"emetteur", "client_id", "inscription",
    "acces", "renouvellement", "expire", "portees", "equipe",
    "autorise_le"}), ou None — absente, illisible, ou d'un autre émetteur.
    Jamais d'exception : un fichier abîmé se lit comme une autorisation
    absente, et `autoriser` le refait."""
    try:
        d = json.loads(chemin(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or d.get("emetteur") != EMETTEUR or not d.get("client_id"):
        return None
    return d


def secrets_de(root=None):
    """Les valeurs de l'autorisation à ne jamais imprimer."""
    d = lire(root) or {}
    return [str(d[k]) for k in ("acces", "renouvellement", "inscription") if d.get(k)]


def _ecrire(root, data):
    """Écriture ATOMIQUE, en 0600 : un jeton de renouvellement est à usage
    unique — un fichier à moitié écrit perdrait l'autorisation."""
    f = chemin(root)
    f.parent.mkdir(mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=FICHIER[1] + ".", suffix=".tmp", dir=str(f.parent))
    try:
        os.chmod(tmp, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as h:
            h.write(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
            h.flush()
            os.fsync(h.fileno())
        os.replace(tmp, str(f))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    os.chmod(str(f), 0o600)


def _effacer(root):
    try:
        chemin(root).unlink()
        return True
    except FileNotFoundError:
        return False


def _ignore_par_git(root):
    """Faux si git VERSIONNERAIT l'accès rangé ; vrai sinon, ou hors git."""
    return secret.ignore_par_git(secret.racine(root), "/".join(FICHIER))


_VERROU_PROCESSUS = threading.Lock()


@contextlib.contextmanager
def _verrou(root, delai=None):
    """Un renouvellement à la fois : un fil dans ce processus et, entre
    processus, un `flock` sur `.doctrine/verrou-hebergeur`. Sans `fcntl`
    (hors POSIX) ou sans dossier inscriptible : le verrou du processus
    seul."""
    delai = VERROU_DELAI_S if delai is None else delai
    if not _VERROU_PROCESSUS.acquire(timeout=delai):
        raise Refus("un autre renouvellement de l'autorisation est en cours",
                    "relance dans un instant")
    fd = None
    try:
        try:
            dossier = secret.racine(root) / VERROU[0]
            dossier.mkdir(mode=0o700, exist_ok=True)
            fd = os.open(str(dossier / VERROU[1]), os.O_RDWR | os.O_CREAT, 0o600)
        except OSError:
            fd = None
        if fd is not None:
            try:
                import fcntl
            except ImportError:  # hors POSIX : le verrou du processus seul
                fcntl = None
            if fcntl is not None:
                fin = time.monotonic() + delai
                while True:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except OSError:
                        if time.monotonic() > fin:
                            raise Refus("une autre commande renouvelle l'autorisation",
                                        "relance dans un instant")
                        time.sleep(0.05)
        yield
    finally:
        if fd is not None:
            try:
                os.close(fd)            # ferme et libère le flock
            except OSError:
                pass
        _VERROU_PROCESSUS.release()


# ── le serveur d'autorisation de l'hébergeur ────────────────────────────────

def _emetteur(methode, chemin_, ouvrir=None, forme=None, corps=None, porteur=None):
    """→ (statut, JSON) d'un appel au serveur d'autorisation. `forme` part
    en formulaire, `corps` en JSON ; `porteur` dans `Authorization`. Aucune
    redirection n'est suivie (l'ouvreur de `deploy_core`) : un jeton ne part
    que vers l'hôte nommé ici."""
    entetes = {"Accept": "application/json", "User-Agent": USER_AGENT}
    data = None
    if forme is not None:
        data = urllib.parse.urlencode(forme).encode("ascii")
        entetes["Content-Type"] = "application/x-www-form-urlencoded"
    elif corps is not None:
        data = json.dumps(corps).encode("utf-8")
        entetes["Content-Type"] = "application/json"
    if porteur:
        entetes["Authorization"] = "Bearer %s" % porteur
    req = urllib.request.Request(EMETTEUR + chemin_, data=data, method=methode, headers=entetes)
    try:
        with (ouvrir or deploy_core._ouvrir)(req, DELAI_HTTP_S) as r:
            statut, brut = int(getattr(r, "status", None) or r.getcode()), r.read(TAILLE_MAX)
    except urllib.error.HTTPError as e:
        try:
            brut = e.read(TAILLE_MAX)
        finally:
            e.close()
        statut = e.code
    except (urllib.error.URLError, OSError) as e:
        raise Refus("l'hébergeur ne répond pas (%s)"
                    % (getattr(e, "reason", None) or type(e).__name__),
                    "vérifie le réseau du poste, puis relance")
    try:
        d = json.loads(brut.decode("utf-8")) if brut else {}
    except (ValueError, UnicodeDecodeError):
        d = {}
    return statut, d if isinstance(d, dict) else {}


def _raison(statut, d, a_cacher=()):
    """Ce que le serveur d'autorisation dit d'un refus, caviardé."""
    code = str(d.get("error") or d.get("id") or "").strip()
    detail = str(d.get("error_description") or d.get("message") or "").strip()
    texte = " : ".join(x for x in (code, detail) if x) or "sans message"
    return "HTTP %s, %s" % (statut, secret.caviarder(texte, a_cacher)[:300])


def _inscrire(retour, ouvrir=None):
    """Inscrit ce poste comme client public → (client_id, jeton
    d'inscription). Le jeton d'inscription sert à SUPPRIMER le client, donc
    ses accès : il se range avec eux."""
    statut, d = _emetteur("POST", CHEMIN_INSCRIRE, ouvrir, corps={
        "client_name": NOM_CLIENT, "redirect_uris": [retour],
        "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"]})
    if statut not in (200, 201) or not d.get("client_id"):
        raise Refus("l'hébergeur n'inscrit pas ce poste (%s)" % _raison(statut, d),
                    "relance ; à défaut, un jeton d'API collé dans .env (DO_API_TOKEN)")
    return str(d["client_id"]), str(d.get("registration_access_token") or "")


def _desinscrire(client_id, inscription, ouvrir=None):
    """Supprime le client chez l'hébergeur, avec ses jetons et ses accords
    → (fait, raison). L'adresse se construit ici : le jeton d'inscription ne
    part jamais vers une adresse lue dans un fichier."""
    if not client_id or not inscription:
        return False, "aucun jeton d'inscription rangé"
    try:
        statut, d = _emetteur("DELETE", "%s/%s" % (CHEMIN_INSCRIRE,
                                                   urllib.parse.quote(str(client_id), safe="")),
                              ouvrir, porteur=inscription)
    except Refus as e:
        return False, e.quoi
    if statut in (200, 204, 404):
        return True, ""
    return False, _raison(statut, d, (inscription,))


def _jetons(statut, d, ancien=None, horloge=time.time):
    """Les champs à ranger, depuis une réponse de `/token`."""
    acces = str(d.get("access_token") or "")
    if statut != 200 or not acces:
        return None
    try:
        duree = float(d.get("expires_in") or 0)
    except (TypeError, ValueError):
        duree = 0
    info = d.get("info") if isinstance(d.get("info"), dict) else {}
    out = {"acces": acces,
           # Le serveur fait tourner le jeton de renouvellement ; s'il n'en
           # rend pas, celui qu'on vient de présenter reste le bon.
           "renouvellement": str(d.get("refresh_token") or (ancien or {}).get("renouvellement")
                                 or ""),
           "expire": int(horloge() + duree) if duree > 0 else 0,
           "portees": str(d.get("scope") or (ancien or {}).get("portees") or "")}
    equipe = str(info.get("team_name") or (ancien or {}).get("equipe") or "").strip()
    if equipe:
        out["equipe"] = equipe
    return out


def jeton(root=None, refuse=None, ouvrir=None, horloge=time.time):
    """Le jeton d'accès de l'autorisation rangée, renouvelé s'il arrive à sa
    fin — ou si l'hébergeur vient de le refuser (`refuse` : le jeton
    refusé ; un autre processus l'a peut-être déjà refait, et c'est alors
    le sien qui est rendu). `Refus` sans autorisation, ou si elle ne se
    renouvelle plus."""
    with _verrou(root):
        s = lire(root)
        if not s or not (s.get("acces") or s.get("renouvellement")):
            raise Refus("aucune autorisation de l'hébergeur sur ce poste", A_FAIRE_AUTORISER)
        acces = str(s.get("acces") or "")
        expire = float(s.get("expire") or 0)
        frais = bool(acces) and acces != refuse and (not expire or expire - horloge() > MARGE_S)
        if frais:
            return acces
        if not s.get("renouvellement"):
            raise Refus("l'autorisation de l'hébergeur a expiré", A_FAIRE_AUTORISER)
        statut, d = _emetteur("POST", CHEMIN_JETON, ouvrir, forme={
            "grant_type": "refresh_token", "refresh_token": s["renouvellement"],
            "client_id": s["client_id"]})
        neufs = _jetons(statut, d, ancien=s, horloge=horloge)
        if not neufs and (statut >= 500 or statut == 429):
            # Une panne de son côté n'est pas une autorisation perdue.
            raise Refus("l'hébergeur ne renouvelle pas l'autorisation pour l'instant (%s)"
                        % _raison(statut, d, secrets_de(root)),
                        "relance dans un instant ; si cela dure, %s" % A_FAIRE_AUTORISER)
        if not neufs:
            raise Refus("l'autorisation de l'hébergeur ne se renouvelle plus (%s)"
                        % _raison(statut, d, secrets_de(root)), A_FAIRE_AUTORISER)
        s.update(neufs)
        _ecrire(root, s)
        return s["acces"]


# ── l'autorisation dans le navigateur ───────────────────────────────────────

_PAGE = """<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="referrer" content="no-referrer">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%(nom)s — %(titre)s</title>
<style>body{font:16px/1.5 system-ui,sans-serif;color:#1c1c1c;background:#fafafa;margin:0}
main{max-width:34rem;margin:18vh auto;padding:0 1.5rem}h1{font-size:1.35rem;margin:0 0 .75rem}
p{margin:0 0 .75rem}</style></head>
<body><main><h1>%(titre)s</h1><p>%(texte)s</p></main></body></html>
"""
_PAGES = {
    "recu": ("Accord reçu",
             "Votre accord est bien enregistré. Vous pouvez fermer cet onglet et revenir à votre "
             "conversation : l'installation continue."),
    "refuse": ("Autorisation non accordée",
               "L'hébergeur n'a pas accordé l'accès (%s). Rien n'a été enregistré : vous "
               "pouvez fermer cet onglet."),
    "inconnu": ("Demande inconnue",
                "Cette page ne correspond à aucune demande en cours sur cet ordinateur. Vous "
                "pouvez fermer cet onglet."),
}


def _page(genre, detail=""):
    titre, texte = _PAGES[genre]
    if "%s" in texte:
        texte = texte % html.escape(detail or "sans raison dite")
    return (_PAGE % {"nom": NOM_CLIENT, "titre": titre, "texte": texte}).encode("utf-8")


class _Retour(http.server.BaseHTTPRequestHandler):
    """Le retour de l'hébergeur sur la boucle locale. Le résultat se pose
    sur le serveur (`resultat`), une seule fois ; la réponse renvoie à la
    page de fin (`FIN`), dont l'adresse ne porte rien."""

    server_version = "retour"
    sys_version = ""
    timeout = 5                 # une connexion qui ne dit rien ne bloque pas l'attente

    def log_message(self, *args):   # noqa: D401 — muet : le chemin porte le code
        return

    def _rendre(self, statut, corps):
        self.send_response(statut)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(corps)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(corps)

    def _conclure(self, resultat):
        if self.server.resultat is None:
            self.server.resultat = resultat
        self.send_response(303)
        self.send_header("Location", FIN)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()

    def do_GET(self):   # noqa: N802 — le nom qu'attend http.server
        u = urllib.parse.urlsplit(self.path)
        if u.path == FIN:
            r = self.server.resultat
            if r is None:
                self._rendre(404, _page("inconnu"))
            elif r.get("erreur"):
                self._rendre(200, _page("refuse", r["erreur"]))
            else:
                self._rendre(200, _page("recu"))
            self.server.page_servie = r is not None
            return
        if u.path != RETOUR:
            self._rendre(404, _page("inconnu"))
            return
        q = urllib.parse.parse_qs(u.query, keep_blank_values=True)

        def un(cle):
            return (q.get(cle) or [""])[0]

        if not hmac.compare_digest(un("state").encode("utf-8"),
                                   self.server.state.encode("utf-8")):
            # Pas la réponse à NOTRE demande : ignorée, l'attente continue.
            self._rendre(400, _page("inconnu"))
            return
        if un("error"):
            self._conclure({"erreur": " : ".join(
                x for x in (un("error"), un("error_description")) if x)[:200]})
        elif not un("code"):
            self._conclure({"erreur": "aucun code rendu"})
        else:
            self._conclure({"code": un("code")})


def _pkce():
    """(vérificateur, défi S256) — 43 signes sans réserve, RFC 7636 § 4.1."""
    verificateur = _secrets.token_urlsafe(32)
    defi = base64.urlsafe_b64encode(
        hashlib.sha256(verificateur.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    return verificateur, defi


def _navigateur(adresse):
    from . import comptes_core
    return comptes_core.navigateur_du_systeme(adresse)


def _plateforme(root):
    """Les réglages `deploiement` de l'instance ; `Refus` sous un autre
    hébergeur que celui que ce module connaît."""
    try:
        reglages = _config.charger(secret.racine(root))
    except _config.ConfigError as e:
        raise Refus(str(e), "corrige .doctrine.json (un JSON valide)")
    dep = dict(reglages.get("deploiement") or {})
    plateforme = dep.get("plateforme") or PLATEFORME
    if plateforme != PLATEFORME:
        raise Refus("deploiement.plateforme vaut « %s » : ce module ne connaît que %s"
                    % (plateforme, PLATEFORME),
                    "l'accès à cet hébergeur se règle avec son équipe technique")
    return dep


def autoriser(root=None, portees=PORTEES_DEFAUT, delai=DELAI_AUTORISATION_S, imprimer=False,
              ouvrir=None, navigateur=None, log=None, horloge=time.monotonic):
    """L'autorisation de bout en bout → la session rangée (sans ses
    secrets : `{"equipe", "portees", "manquantes"}`)."""
    log = log or (lambda m: print(m, flush=True))
    root = secret.racine(root)
    _plateforme(root)
    if portees not in PORTEES:
        raise Refus("portées inconnues : %s" % portees, "l'une de : %s" % ", ".join(PORTEES))
    if not _ignore_par_git(root):
        raise Refus("%s n'est pas ignoré par git : l'accès à l'hébergement pourrait partir "
                    "dans un commit — rien n'a été demandé" % "/".join(FICHIER),
                    "ajoute la ligne « %s/ » à .gitignore, puis relance" % FICHIER[0])
    delai = max(DELAI_MIN_S, min(DELAI_MAX_S, int(delai)))
    demandees = PORTEES[portees]
    ancien = lire(root)
    colle, _ = secret.valeur(deploy_core.JETON_ENV, root)

    # À fils : un navigateur ouvre parfois une connexion d'avance, qui ne dit
    # rien — elle ne doit pas retenir la vraie requête.
    serveur = http.server.ThreadingHTTPServer((BOUCLE, 0), _Retour)
    serveur.daemon_threads = True
    serveur.timeout = 0.5
    serveur.state = _secrets.token_urlsafe(32)
    serveur.resultat = None
    serveur.page_servie = False
    client_id = inscription = ""
    abouti = False
    try:
        retour = "http://%s:%d%s" % (BOUCLE, serveur.server_address[1], RETOUR)
        client_id, inscription = _inscrire(retour, ouvrir)
        verificateur, defi = _pkce()
        adresse = EMETTEUR + CHEMIN_AUTORISER + "?" + urllib.parse.urlencode({
            "client_id": client_id, "redirect_uri": retour, "response_type": "code",
            "state": serveur.state, "code_challenge": defi, "code_challenge_method": "S256",
            "scope": " ".join(demandees)})
        # L'étendue se dit AVANT que la page ne s'ouvre : c'est ce que la
        # personne accorde.
        log("ce que la page de l'hébergeur va demander à la personne : %s"
            % ", ".join(demandees))
        log("  cet accord ne se limite pas à cette instance : il vaut pour toutes les "
            "applications%s de l'équipe pour laquelle elle l'accorde"
            % (" et toutes les bases de données" if _ouvre_les_bases(demandees) else ""))
        if imprimer:
            log("la page d'autorisation de l'hébergeur, à ouvrir dans un navigateur de CET "
                "ordinateur (elle ne contient ni jeton ni mot de passe, et ne sert qu'ici) :\n  %s"
                % adresse)
        else:
            ouvert, libelle = (navigateur or _navigateur)(adresse)
            if not ouvert:
                raise Refus("la page d'autorisation ne s'est pas ouverte ici : %s" % libelle,
                            "relance avec --imprimer, et la personne ouvre l'adresse affichée dans "
                            "un navigateur de cet ordinateur")
            log("la page d'autorisation de l'hébergeur est ouverte dans %s" % libelle)
        log("  la personne s'y connecte et accorde l'accès elle-même ; j'attends son retour, "
            "%d s au plus" % delai)
        fin = horloge() + delai
        while serveur.resultat is None and horloge() < fin:
            serveur.handle_request()
        r = serveur.resultat
        # La page de fin : le navigateur y vient aussitôt ; quelques secondes
        # au plus, un onglet fermé entre-temps ne retient rien.
        grace = horloge() + GRACE_S
        while r is not None and not serveur.page_servie and horloge() < grace:
            serveur.handle_request()
        if r is None:
            raise Refus("aucun retour de l'hébergeur en %d s : l'accès n'a pas été accordé"
                        % delai, "relance autoriser quand la personne est devant son "
                        "navigateur (--delai S pour lui laisser plus de temps)")
        if r.get("erreur"):
            raise Refus("l'hébergeur n'a pas accordé l'accès (%s)"
                        % secret.caviarder(r["erreur"]),
                        "si la personne a refusé, rien n'est à faire ; sinon relance autoriser")
        statut, d = _emetteur("POST", CHEMIN_JETON, ouvrir, forme={
            "grant_type": "authorization_code", "code": r["code"], "client_id": client_id,
            "code_verifier": verificateur, "redirect_uri": retour})
        neufs = _jetons(statut, d, horloge=time.time)
        if not neufs:
            raise Refus("l'hébergeur n'a pas rendu d'accès (%s)"
                        % _raison(statut, d, (r["code"], verificateur)), "relance autoriser")
        session = dict(neufs, emetteur=EMETTEUR, client_id=client_id, inscription=inscription,
                       jeu=portees,
                       autorise_le=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        with _verrou(root):
            _ecrire(root, session)
        abouti = True
    finally:
        serveur.server_close()
        if not abouti and client_id:
            _desinscrire(client_id, inscription, ouvrir)   # aucun client orphelin
    reste = ""
    if ancien and ancien.get("client_id") != client_id:
        retiree, raison = _desinscrire(ancien.get("client_id"), ancien.get("inscription"),
                                       ouvrir)
        reste = "" if retiree else (raison or "sans raison dite")
    accordees = session["portees"].split()
    manquantes = [p for p in demandees if accordees and p not in accordees]
    log("✓ hébergement autorisé%s" % (" — équipe « %s »" % session["equipe"]
                                      if session.get("equipe") else ""))
    log("  portées accordées : %s" % (", ".join(accordees) or "celles que la page a montrées"))
    if manquantes:
        log("  ⚠ non accordées : %s — ce qui en a besoin sera refusé"
            % ", ".join(manquantes))
    if _ouvre_les_bases(accordees or demandees):
        log("  elle permet de créer une base et de lire un accès d'administration, pour toutes les "
            "bases de l'équipe ; un second accord la limite aux applications : %s" % REDUIRE)
    log("  l'accès reste sur ce poste (%s, ni versionné ni déployé), se renouvelle seul, et "
        "n'est passé par aucune conversation" % "/".join(FICHIER))
    if reste:
        # Le poste ne garde plus rien de l'ancienne ; chez l'hébergeur, son
        # accord vit encore — c'est lui qu'une réduction devait retirer.
        log("  ⚠ l'autorisation précédente n'a pas pu être retirée chez l'hébergeur (%s) — à "
            "faire : la personne la retire sur la page des applications autorisées de son "
            "compte, chez l'hébergeur" % secret.caviarder(reste, secrets_de(root)))
    if colle:
        log("  ⚠ un jeton collé est aussi présent (DO_API_TOKEN) : c'est lui qui sert tant "
            "qu'il y est — retire sa valeur de .env pour passer par cette autorisation")
    log("  la retirer : python3 -m core.hebergeur_core revoquer")
    return {"equipe": session.get("equipe"), "portees": accordees, "manquantes": manquantes}


def _ouvre_les_bases(portees):
    """Vrai si ces portées touchent aux bases de données."""
    return any(str(p).startswith("database:") for p in portees or ())


def ouvre_encore_les_bases(root=None):
    """Vrai si l'autorisation RANGÉE sur ce poste porte la création d'une
    base et la lecture d'un accès d'administration — ses portées accordées,
    à défaut le jeu demandé (dans le doute, large). Lu sur le poste, sans
    appel : `etat` le dit, et `deploy_core` le rappelle à chaque plan."""
    s = lire(secret.racine(root)) or {}
    return bool(s) and _ouvre_les_bases(
        str(s.get("portees") or "").split()
        or PORTEES.get(str(s.get("jeu") or PORTEES_DEFAUT), ()))


def revoquer(root=None, ouvrir=None, log=print):
    """Retire l'autorisation chez l'hébergeur (le client inscrit, donc ses
    jetons et ses accords), puis sur le poste → 0, ou 1 si l'hébergeur ne
    l'a pas confirmé."""
    root = secret.racine(root)
    s = lire(root)
    if not s:
        _effacer(root)
        log("aucune autorisation de l'hébergeur sur ce poste : rien à retirer")
        return 0
    fait, raison = _desinscrire(s.get("client_id"), s.get("inscription"), ouvrir)
    with _verrou(root):
        _effacer(root)
    if fait:
        log("✓ autorisation retirée, chez l'hébergeur et sur ce poste")
        return 0
    log("⚠ autorisation retirée de ce poste ; l'hébergeur n'a pas confirmé son retrait (%s) "
        "— à faire : la personne la retire sur la page des applications autorisées de son "
        "compte, chez l'hébergeur" % secret.caviarder(raison, secrets_de(root)))
    return 1


def _hors_de_l_instance(ctx, bases):
    """Ce que l'autorisation couvre HORS de cette instance, compté chez
    l'hébergeur → {"applications": n, "bases": m}. Les applications autres
    que `deploiement.app_id` ; les serveurs de base autres que celui de
    l'instance — l'inscrit (`deploiement.base_id`), à défaut celui que
    porte l'adresse d'administration posée. `bases` faux (les portées
    n'ouvrent pas les bases, rien ne s'y lit) : "bases" vaut None. Un
    compte, jamais un nom."""
    vues, page = set(), 1
    while page <= 10:
        lot = [a for a in ctx.appel("GET", "/apps?page=%d&per_page=%d" % (page, PAR_PAGE)
                                    ).get("apps") or [] if isinstance(a, dict)]
        avant = len(vues)
        vues.update(str(a.get("id") or "") for a in lot)
        if len(lot) < PAR_PAGE or len(vues) == avant:
            break
        page += 1
    out = {"applications": len(vues - {"", str(ctx.app_id or "")}), "bases": None}
    if bases:
        serveurs = _serveurs(ctx)
        sien = _base_id(ctx)
        if not sien:
            admin, _ = secret.valeur(ADMIN_ENV, ctx.root)
            if admin:
                ctx.a_cacher.add(admin)
                hote = _hote(admin)
                sien = next((x["id"] for x in serveurs if hote and hote in x["hotes"]), None)
        out["bases"] = len([x for x in serveurs if x["id"] != sien])
    return out


def etat(root=None, api=None):
    """Quelle délégation sert, et si l'hébergeur y répond → un dict sans
    secret : {"delegation": "jeton"|"autorisation"|None, "equipe",
    "portees", "ouvre_les_bases", "hors_instance", "autorise_le", "repond",
    "raison"}. `ouvre_les_bases` : l'autorisation rangée porte encore la
    création d'une base et la lecture d'un accès d'administration — ses
    portées accordées, ou à défaut le jeu demandé ; un jeton collé ne dit
    pas les siennes. `hors_instance` : ce que l'autorisation EN SERVICE
    couvre hors de cette instance, compté (`_hors_de_l_instance`) ; None
    sous un jeton collé, sans délégation, ou quand le compte ne se fait
    pas — il ne se devine pas."""
    root = secret.racine(root)
    s = lire(root) or {}
    colle, _ = secret.valeur(deploy_core.JETON_ENV, root)
    portees = str(s.get("portees") or "").split()
    out = {"delegation": "jeton" if colle else ("autorisation" if s else None),
           "autorisation_rangee": bool(s), "equipe": s.get("equipe"),
           "portees": portees,
           "ouvre_les_bases": ouvre_encore_les_bases(root),
           "hors_instance": None, "autorise_le": s.get("autorise_le"),
           "repond": None, "raison": None}
    if not out["delegation"] and api is None:
        return out
    try:
        ctx = deploy_core.Contexte(root, api=api)
        ctx.appel("GET", "/apps?page=1&per_page=1")
        out["repond"] = True
    except Refus as e:
        out["repond"], out["raison"] = False, e.quoi
        return out
    if out["delegation"] == "autorisation":
        try:
            out["hors_instance"] = _hors_de_l_instance(ctx, out["ouvre_les_bases"])
        except Refus:
            pass                    # un compte qui ne se fait pas reste None
    return out


def _dire_hors(h, ouvre):
    """La ligne de `etat` sur ce que l'accord couvre hors de l'instance."""
    morceaux = [m % n for m, n in (("%d application(s)", h.get("applications")),
                                   ("%d serveur(s) de base", h.get("bases"))) if n]
    if morceaux:
        return ("  %shors de cette instance, l'accord couvre aussi %s de cette équipe%s"
                % ("⚠ " if ouvre else "", " et ".join(morceaux),
                   " : la commande ci-dessus le limite aux applications"
                   if ouvre else ""))
    return ("  hors de cette instance, l'accord ne couvre aujourd'hui aucune autre application%s "
            "de cette équipe" % (" ni aucun autre serveur de base"
                                 if h.get("bases") is not None else ""))


def _dire_etat(e, log):
    if e["delegation"] == "jeton":
        log("délégation en service : le jeton collé dans .env (DO_API_TOKEN)%s"
            % (" — l'autorisation enregistrée ne sert pas tant qu'il y est"
               if e["autorisation_rangee"] else ""))
    elif e["delegation"] == "autorisation":
        log("délégation en service : l'autorisation accordée dans le navigateur%s%s"
            % (" — équipe « %s »" % e["equipe"] if e["equipe"] else "",
               ", le %s" % e["autorise_le"][:10] if e["autorise_le"] else ""))
        log("  portées : %s" % (", ".join(e["portees"]) or "non dites"))
    else:
        log("aucune délégation sur l'hébergement — à faire : %s" % A_FAIRE_AUTORISER)
        return 1
    if e["autorisation_rangee"] and e["ouvre_les_bases"]:
        # Dit même sous un jeton collé : l'accord vit chez l'hébergeur tant
        # qu'il n'est ni réduit ni retiré.
        log("  l'autorisation permet de créer une base et de lire un accès d'administration, pour "
            "toutes les bases de l'équipe ; un second accord la limite aux applications : %s"
            % REDUIRE)
    if e["delegation"] == "autorisation" and e["repond"]:
        h = e.get("hors_instance")
        log(_dire_hors(h, e["ouvre_les_bases"]) if h is not None else
            "  ce que l'accord couvre hors de cette instance n'a pas pu être compté")
    if e["repond"]:
        log("  vérifiée : l'hébergeur répond")
        return 0
    log("  ✗ l'hébergeur ne l'accepte pas : %s" % e["raison"])
    return 1


# ── le serveur de base de données ───────────────────────────────────────────

def _region_base(ctx, proposees):
    """La région du serveur : le centre de données de la région de
    l'application (`deploiement.region`), si le moteur y est proposé."""
    region_app = ctx.deploiement.get("region") or deploy_core.REGION
    for r in ctx.appel("GET", "/apps/regions").get("regions") or []:
        if isinstance(r, dict) and r.get("slug") == region_app:
            for centre in r.get("data_centers") or []:
                if centre in proposees:
                    return centre
    raise Refus("aucun centre de données de la région « %s » ne propose %s"
                % (region_app, MOTEUR),
                "précise --region parmi : %s" % ", ".join(proposees))


def _version(versions):
    def cle(v):
        return tuple(int(x) if x.isdigit() else 0 for x in str(v).split("."))
    return str(max(versions, key=cle))


def _base_id(ctx):
    """`deploiement.base_id`, jugé à sa forme (il entre dans le chemin d'un
    appel) → l'identifiant, ou None."""
    base_id = str(ctx.deploiement.get("base_id") or "").strip()
    if not base_id:
        return None
    if not _ID_BASE.match(base_id):
        raise Refus("deploiement.base_id n'a pas la forme d'un identifiant de serveur",
                    "corrige-le dans .doctrine.json : il se lit dans la console de l'hébergeur")
    return base_id


def _hote(url):
    try:
        return (urllib.parse.urlsplit(str(url)).hostname or "").strip().lower()
    except ValueError:
        return ""


def _hotes(base):
    return {str(c["host"]).strip().lower()
            for c in (base.get("connection"), base.get("private_connection"))
            if isinstance(c, dict) and c.get("host")}


def _serveurs(ctx):
    """Les serveurs de base que la délégation voit → [{"id", "nom",
    "moteur", "hotes"}]. Leurs accès entrent dans le caviardage ; rien
    d'autre que ces quatre champs n'en sort."""
    vus, page = {}, 1
    while page <= 10:
        lot = [b for b in ctx.appel("GET", "/databases?page=%d&per_page=%d" % (page, PAR_PAGE)
                                    ).get("databases") or [] if isinstance(b, dict)]
        neufs = 0
        for b in lot:
            _cacher_acces(ctx, b)
            bid = str(b.get("id") or "")
            if not bid or bid in vus:
                continue
            neufs += 1
            vus[bid] = {"id": bid, "nom": str(b.get("name") or ""),
                        "moteur": str(b.get("engine") or ""), "hotes": _hotes(b)}
        if len(lot) < PAR_PAGE or not neufs:
            break
        page += 1
    return list(vus.values())


def _plan_existant(ctx, base_id, candidat=None):
    """Le plan d'un serveur qui existe : inscrit (`base_id`), ou seulement
    trouvé chez l'hébergeur (`candidat` : "adresse" ou "nom")."""
    b = ctx.appel("GET", "/databases/%s" % base_id,
                  introuvable="vérifie deploiement.base_id dans .doctrine.json"
                  ).get("database") or {}
    _cacher_acces(ctx, b)
    return {"creation": False, "base_id": None if candidat else base_id,
            "candidat": base_id if candidat else None, "par": candidat,
            "nom": b.get("name"), "moteur": b.get("engine"), "version": b.get("version"),
            "region": b.get("region"), "taille": b.get("size"),
            "noeuds": b.get("num_nodes"), "etat": b.get("status")}


def base_plan(ctx, nom=None, region=None, taille=None):
    """Le plan du serveur, par NOMS. Rien n'est créé.

    Un serveur qui existe déjà se dit, il ne se recrée pas : celui qui est
    inscrit (`deploiement.base_id`) ; à défaut celui que porte l'adresse
    d'administration déjà posée dans `.env` ; à défaut celui qui porte le
    nom du plan (une création dont la réponse s'est perdue). Sinon, le
    serveur à créer, validé contre les options du jour de l'hébergeur."""
    base_id = _base_id(ctx)
    if base_id:
        return _plan_existant(ctx, base_id)
    if not nom:
        socle = deploy_core._slug(ctx.deploiement.get("nom") or ctx.root.name)[:28].strip("-") or "bi"
        nom = "%s-db" % (socle if socle[:1].isalpha() else "bi-" + socle)
    if not _NOM_BASE.match(nom):
        raise Refus("le nom « %s » ne convient pas à un serveur de base" % nom,
                    "--nom : 3 à 63 signes, minuscules, chiffres et tirets, une lettre en tête")
    serveurs = _serveurs(ctx)
    admin, _ = secret.valeur(ADMIN_ENV, ctx.root)
    if admin:
        ctx.a_cacher.add(admin)
        hote = _hote(admin)
        siens = [x for x in serveurs if hote and hote in x["hotes"]]
        if not siens:
            if serveurs and not any(x["hotes"] for x in serveurs):
                # Des serveurs sont vus, aucun avec son adresse : la délégation
                # ne la lit pas — ce n'est pas une preuve que le serveur manque.
                raise Refus("%s contient déjà une adresse d'administration, et l'hébergeur ne "
                            "donne à cette délégation l'adresse d'aucun des serveurs qu'elle "
                            "voit : rien n'est proposé à la création" % ADMIN_ENV,
                            "python3 -m core.hebergeur_core etat dit les portées accordées "
                            "— celle qui montre l'accès d'une base y manque peut-être ; "
                            "python3 -m core.hebergeur_core autoriser la redemande")
            raise Refus("%s contient déjà une adresse d'administration, qui n'est celle d'aucun "
                        "serveur que voit cette délégation : rien n'est proposé à la création"
                        % ADMIN_ENV,
                        "un serveur existe sans doute déjà, dans une autre équipe — python3 "
                        "-m core.hebergeur_core etat dit laquelle est autorisée ; pour un "
                        "serveur neuf, la personne retire d'abord cette adresse de .env, et "
                        "le plan nomme alors les serveurs qui existent")
        return _plan_existant(ctx, siens[0]["id"], candidat="adresse")
    homonymes = [x for x in serveurs if x["nom"] == nom]
    if homonymes:
        return _plan_existant(ctx, homonymes[0]["id"], candidat="nom")
    opts = (ctx.appel("GET", "/databases/options").get("options") or {}).get(MOTEUR) or {}
    regions = [str(r) for r in opts.get("regions") or []]
    versions = [str(v) for v in opts.get("versions") or []]
    tailles = [str(t) for l in opts.get("layouts") or [] if isinstance(l, dict)
               and l.get("num_nodes") == NOEUDS for t in l.get("sizes") or []]
    if not (regions and versions and tailles):
        raise Refus("l'hébergeur ne dit pas ce qu'il propose pour %s" % MOTEUR,
                    "relance ; à défaut, la personne crée le serveur dans sa console")
    region = region or _region_base(ctx, regions)
    if region not in regions:
        raise Refus("la région « %s » ne propose pas %s" % (region, MOTEUR),
                    "l'une de : %s" % ", ".join(regions))
    taille = taille or TAILLE_BASE
    if taille not in tailles:
        raise Refus("la taille « %s » n'est pas proposée pour un nœud" % taille,
                    "précise --taille parmi : %s" % ", ".join(tailles[:12]))
    # Les autres serveurs du même moteur, dits au client avant son oui — et
    # portés par l'empreinte : un serveur apparu depuis le plan la change.
    autres = sorted(({"id": x["id"], "nom": x["nom"]} for x in serveurs
                     if x["moteur"] == MOTEUR), key=lambda x: x["id"])
    return {"creation": True, "base_id": None, "candidat": None, "par": None, "nom": nom,
            "moteur": MOTEUR, "version": _version(versions), "region": region,
            "taille": taille, "noeuds": NOEUDS, "etat": None, "autres": autres}


def empreinte(plan):
    """Douze caractères sur ce que le client approuve : un nom, une taille
    ou une région qui change entre le plan montré et la création change
    l'empreinte."""
    return deploy_core.douze({k: plan.get(k) for k in _EMPREINTE})


_RATTACHER = "python3 -m core.hebergeur_core rattacher --id %s"
_SUIVRE = "python3 -m core.hebergeur_core suivre --nom %s"


def _dire_base(p):
    ou = "à créer" if p["creation"] else (p["base_id"] or "%s, pas encore inscrit" % p["candidat"])
    lignes = ["serveur de base de données : %s (%s)" % (p["nom"], ou),
              "  %s %s, %s nœud(s), taille %s, région %s"
              % (p["moteur"], p["version"], p["noeuds"], p["taille"], p["region"])]
    if not p["creation"]:
        lignes.append("  état chez l'hébergeur : %s" % (p["etat"] or "non dit"))
    if p["par"] == "adresse":
        lignes.append("  c'est le serveur de l'adresse d'administration déjà présente dans .env ; "
                      "il n'est pas encore inscrit dans %s" % _config.FICHIER)
    elif p["par"] == "nom":
        lignes.append("  un serveur de ce nom existe déjà chez l'hébergeur : s'il est celui de "
                      "cette instance (une création dont la réponse s'est perdue), il se "
                      "rattache ; sinon --nom en choisit un autre")
    autres = p.get("autres") or []
    if p["creation"] and autres:
        lignes.append("  ⚠ l'équipe autorisée a déjà %d serveur(s) %s : %s%s — si l'un "
                      "d'eux est celui de cette instance, il se rattache (rattacher --id) "
                      "au lieu d'en créer un second"
                      % (len(autres), p["moteur"],
                         ", ".join("%s (%s)" % (a["nom"] or "sans nom", a["id"])
                                   for a in autres[:8]), "…" if len(autres) > 8 else ""))
    return "\n".join(lignes)


def base_creer(ctx, plan, attendue, log=print):
    """Crée le serveur du plan, après son empreinte → l'identifiant, écrit
    dans `.doctrine.json` (`deploiement.base_id`). Jamais un second : un
    serveur inscrit, ou trouvé chez l'hébergeur, est un refus."""
    if plan["candidat"]:
        raise Refus("un serveur existe déjà chez l'hébergeur (%s) : rien n'est créé"
                    % plan["candidat"], _RATTACHER % plan["candidat"])
    if not plan["creation"]:
        raise Refus("le serveur de base existe déjà (%s) : rien n'est créé" % plan["base_id"],
                    _SUIVRE % (plan["nom"] or "<son nom>"))
    if empreinte(plan) != attendue:
        raise Refus("le plan a changé depuis celui montré au client (empreinte %s, approuvée "
                    "%s) — rien n'est créé" % (empreinte(plan), attendue),
                    "relance base, montre le plan au client, puis creer --plan <la nouvelle "
                    "empreinte>")
    # Relu À SON NOM : sans lui, un nom choisi (--nom) ne se retrouverait pas,
    # et le plan suivant proposerait d'en créer un second.
    relire = "python3 -m core.hebergeur_core base --nom %s" % plan["nom"]
    try:
        d = ctx.appel("POST", "/databases", {
            "name": plan["nom"], "engine": plan["moteur"], "version": plan["version"],
            "region": plan["region"], "size": plan["taille"], "num_nodes": plan["noeuds"]},
            attendu=(200, 201, 202))
    except Refus as e:
        # Une réponse perdue n'est pas une création manquée : `base` relit
        # ce qui existe chez l'hébergeur avant toute autre création.
        raise Refus(e.quoi, "relance %s : un serveur créé malgré tout s'y lit, et se "
                            "rattache%s"
                    % (relire, " — sinon : %s" % e.a_faire if e.a_faire else ""))
    base = d.get("database") or {}
    _cacher_acces(ctx, base)
    if not base.get("id"):
        raise Refus("l'hébergeur n'a pas rendu l'identifiant du serveur créé",
                    "%s le retrouve à son nom, et il se rattache" % relire)
    deploy_core.poser_deploiement(ctx.root, base_id=str(base["id"]))
    ctx.deploiement["base_id"] = str(base["id"])
    log("✓ serveur de base créé : %s — son identifiant est écrit dans %s (deploiement.base_id)"
        % (base["id"], _config.FICHIER))
    log("  il met quelques minutes à répondre : %s" % (_SUIVRE % plan["nom"]))
    return str(base["id"])


def rattacher(ctx, base_id, log=print):
    """Inscrit un serveur qui existe déjà (`deploiement.base_id`) : rien ne
    se crée. Refuse un autre moteur, un autre serveur que celui déjà
    inscrit, et un serveur qui n'est pas celui de l'adresse d'administration
    posée."""
    base_id = str(base_id or "").strip()
    if not _ID_BASE.match(base_id):
        raise Refus("« %s » n'a pas la forme d'un identifiant de serveur" % base_id[:80],
                    "python3 -m core.hebergeur_core base nomme le serveur à rattacher")
    inscrit = _base_id(ctx)
    if inscrit and inscrit != base_id:
        raise Refus("un autre serveur est déjà inscrit (deploiement.base_id) : rien n'est "
                    "changé", "si l'instance change bien de serveur, la personne retire "
                    "d'abord cette clé de .doctrine.json")
    b = ctx.appel("GET", "/databases/%s" % base_id,
                  introuvable="python3 -m core.hebergeur_core base nomme le serveur à rattacher"
                  ).get("database") or {}
    _cacher_acces(ctx, b)
    if str(b.get("engine") or "") != MOTEUR:
        raise Refus("ce serveur n'est pas un serveur %s (%s) : rien n'est inscrit"
                    % (MOTEUR, b.get("engine") or "moteur non dit"),
                    "python3 -m core.hebergeur_core base nomme le serveur à rattacher")
    admin, _ = secret.valeur(ADMIN_ENV, ctx.root)
    if admin:
        ctx.a_cacher.add(admin)
        hotes = _hotes(b)
        if hotes and _hote(admin) not in hotes:
            raise Refus("%s contient l'adresse d'un autre serveur que celui-ci : rien n'est "
                        "inscrit" % ADMIN_ENV,
                        "python3 -m core.hebergeur_core base nomme le serveur de cette adresse")
    if inscrit != base_id:
        deploy_core.poser_deploiement(ctx.root, base_id=base_id)
        ctx.deploiement["base_id"] = base_id
    log("✓ serveur de base rattaché : %s (%s) — inscrit dans %s (deploiement.base_id) ; rien "
        "n'a été créé" % (b.get("name") or "sans nom", base_id, _config.FICHIER))
    log("  la suite : %s" % (_SUIVRE % (b.get("name") or "<son nom>")))
    return 0


def _cacher_acces(ctx, base):
    """Tout ce qu'une réponse de l'hébergeur porte d'accès à la base entre
    dans le caviardage, avant qu'une ligne ne s'imprime."""
    for cle in ("connection", "private_connection", "standby_connection",
                "standby_private_connection", "ui_connection"):
        c = base.get(cle) if isinstance(base, dict) else None
        if isinstance(c, dict):
            for v in (c.get("uri"), c.get("password")):
                if v:
                    ctx.a_cacher.add(str(v))
    for u in (base.get("users") or []) if isinstance(base, dict) else []:
        if isinstance(u, dict) and u.get("password"):
            ctx.a_cacher.add(str(u["password"]))


def base_suivre(ctx, nom=None, delai=DELAI_SUIVI_S, remplacer=False,
                intervalle=INTERVALLE_SUIVI_S, log=print, dormir=time.sleep,
                horloge=time.monotonic):
    """Attend que le serveur NOMMÉ réponde, puis pose son adresse
    d'administration dans `.env` sans l'afficher → 0, ou 1 au délai.

    La commande nomme le serveur (`nom` : son nom chez l'hébergeur), et
    refuse si celui que `deploiement.base_id` désigne en porte un autre :
    la personne qui approuve la commande y lit sur quel serveur la suite
    agira — `deploiement.base_id`, lui, s'écrit à la main dans un fichier.
    Une adresse déjà posée, d'un AUTRE serveur, ne se remplace qu'avec
    `remplacer`."""
    base_id = _base_id(ctx)
    if not base_id:
        raise Refus("aucun serveur de base à suivre (deploiement.base_id absent)",
                    "python3 -m core.hebergeur_core base")
    debut, vu = horloge(), None
    while True:
        base = ctx.appel("GET", "/databases/%s" % base_id,
                         introuvable="vérifie deploiement.base_id dans .doctrine.json"
                         ).get("database") or {}
        _cacher_acces(ctx, base)
        statut = str(base.get("status") or "inconnu").lower()
        vrai = str(base.get("name") or "")
        if vu is None:
            # Avant toute attente et toute écriture : le serveur que
            # `.doctrine.json` désigne est-il celui que la commande nomme.
            if not nom or str(nom) != vrai:
                raise Refus("le serveur inscrit (deploiement.base_id) s'appelle « %s »%s : "
                            "rien n'a été écrit"
                            % (vrai or "sans nom", ", pas « %s »" % str(nom)[:80] if nom else ""),
                            "python3 -m core.hebergeur_core base le nomme ; s'il est bien "
                            "celui de l'instance : %s" % (_SUIVRE % (vrai or "<son nom>")))
            log("serveur de base : %s (%s)" % (vrai, base_id))
        if statut != vu:
            log("%s  %s" % (time.strftime("%H:%M:%S"), statut))
            vu = statut
        if statut == EN_LIGNE:
            break
        if horloge() - debut > delai:
            log("✗ délai dépassé (%d s) : le serveur se prépare encore chez l'hébergeur — "
                "relance suivre" % delai)
            return 1
        dormir(intervalle)
    uri = str((base.get("connection") or {}).get("uri") or "")
    if not uri.lower().startswith("mysql") or not secret.mdp_de_url(uri):
        raise Refus("l'hébergeur ne rend pas l'accès d'administration du serveur (la portée "
                    "qui le montre n'est pas accordée)",
                    "python3 -m core.hebergeur_core autoriser ; à défaut, la personne le "
                    "relève dans la console de l'hébergeur et le colle dans .env (%s)"
                    % ADMIN_ENV)
    if not secret._env_ignore(ctx.root):
        raise Refus(".env n'est pas ignoré par git : l'accès d'administration pourrait partir "
                    "dans un commit — rien n'a été écrit",
                    "ajoute la ligne « .env » à .gitignore, puis relance")
    posee, _ = secret.valeur(ADMIN_ENV, ctx.root)
    if posee:
        ctx.a_cacher.add(posee)
    if posee and posee != uri and not remplacer:
        raise Refus("%s contient déjà une autre adresse : rien n'a été écrit" % ADMIN_ENV,
                    "si le serveur %s est bien celui de l'instance : %s --remplacer"
                    % (vrai, _SUIVRE % vrai))
    if posee != uri:
        _config.ecrire_env(ctx.root, ADMIN_ENV, uri)
    log("✓ le serveur %s répond ; son adresse d'administration est %s dans .env (%s), jamais "
        "affichée ni déployée" % (vrai, "déjà" if posee == uri else "posée", ADMIN_ENV))
    log("  la tester : .venv/bin/python -m core.secret tester %s" % ADMIN_ENV)
    log("  puis son pare-feu : .venv/bin/python -m core.hebergeur_core pare_feu")
    return 0


# ── le pare-feu du serveur ──────────────────────────────────────────────────

def adresse_du_poste(root):
    """→ (adresse, raison) : l'adresse de ce poste telle que le SERVEUR de
    base la voit, lue par une connexion d'administration — jamais demandée
    à un service tiers. (None, raison) quand elle ne se lit pas."""
    from . import db_core
    url, _ = secret.valeur(ADMIN_ENV, root)
    if not url:
        return None, "%s absente de .env" % ADMIN_ENV
    try:
        conn = db_core.open_conn(db_core.parse_any_url(url), read_timeout=20)
    except Exception as e:  # noqa: BLE001 — pilote absent, serveur fermé à ce poste
        return None, "la connexion d'administration n'aboutit pas (%s)" % type(e).__name__
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT SUBSTRING_INDEX(USER(), '@', -1) AS hote")
            ligne = cur.fetchone() or {}
    except Exception as e:  # noqa: BLE001
        return None, "le serveur ne dit pas d'où ce poste lui parle (%s)" % type(e).__name__
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass
    hote = str((ligne.get("hote") if isinstance(ligne, dict) else ligne[0]) or "").strip()
    try:
        adresse = ipaddress.ip_address(hote)
    except ValueError:
        return None, "le serveur voit ce poste sous un nom, pas une adresse"
    if adresse.version != 4:
        return None, "le serveur voit ce poste en IPv6, que ce pare-feu n'admet pas"
    if not _d_un_poste(adresse):
        return None, "le serveur voit ce poste sous une adresse locale"
    return str(adresse), ""


def _d_un_poste(adresse):
    """Une adresse que ce pare-feu peut admettre pour un poste : IPv4, et
    ni « toutes les adresses », ni la boucle locale, ni un groupe."""
    return adresse.version == 4 and not (adresse.is_unspecified or adresse.is_loopback
                                         or adresse.is_multicast or adresse.is_link_local)


def _regle(r):
    return {"type": str(r.get("type") or ""), "value": str(r.get("value") or "")}


def pare_feu_plan(ctx, ip=None, retirer=(), sonde=None):
    """Le plan du pare-feu : les règles en service gardées, l'application
    et ce poste ajoutés s'ils n'y sont pas, `retirer` ôté. Rien n'est
    envoyé."""
    base_id = _base_id(ctx)
    if not base_id:
        raise Refus("aucun serveur de base déclaré (deploiement.base_id absent)",
                    "python3 -m core.hebergeur_core base")
    notes = []
    if ip:
        try:
            adresse = ipaddress.ip_address(str(ip).strip())
        except ValueError:
            raise Refus("« %s » n'est pas une adresse IP" % ip, "--ip <adresse IPv4 du poste>")
        if adresse.version != 4:
            raise Refus("ce pare-feu n'admet pas d'adresse IPv6 (%s)" % adresse,
                        "--ip <adresse IPv4 du poste>")
        if not _d_un_poste(adresse):
            raise Refus("« %s » n'est pas l'adresse d'un poste" % adresse,
                        "--ip <l'adresse IPv4 sous laquelle ce poste sort sur Internet>")
        ip = str(adresse)
    en_service = [_regle(r) for r in ctx.appel(
        "GET", "/databases/%s/firewall" % base_id,
        introuvable="vérifie deploiement.base_id dans .doctrine.json").get("rules") or []
        if isinstance(r, dict)]
    if not ip:
        ip, raison = (sonde or adresse_du_poste)(ctx.root)
        if not ip:
            notes.append("l'adresse de ce poste n'a pas pu être lue (%s) : elle n'est pas ajoutée "
                         "— --ip ADRESSE pour la donner" % raison)
    voulues = []
    if ctx.app_id:
        voulues.append({"type": "app", "value": str(ctx.app_id)})
    else:
        notes.append("aucune application encore (deploiement.app_id) : relance pare_feu "
                     "une fois le déploiement appliqué, pour qu'elle joigne la base")
    if ip:
        voulues.append({"type": "ip_addr", "value": ip})
    retirer = {str(v).strip() for v in retirer or () if str(v).strip()}
    gardees = [r for r in en_service if r["value"] not in retirer]
    retirees = [r for r in en_service if r["value"] in retirer]
    inconnues = sorted(retirer - {r["value"] for r in en_service})
    if inconnues:
        notes.append("--retirer sans effet pour %s (aucune règle n'a cette valeur)"
                     % ", ".join(inconnues))
    ajoutees = [r for r in voulues if r not in gardees and r["value"] not in retirer]
    autres = [r["value"] for r in gardees if r["type"] == "ip_addr" and r["value"] != ip]
    if autres:
        # Une adresse qui a changé laisse l'ancienne admise : elle se montre.
        notes.append("d'autres adresses restent admises (%s) : --retirer VALEUR pour celles "
                     "qui ne sont plus un poste de l'entreprise" % ", ".join(autres))
    return {"base_id": base_id, "ouvert": not en_service, "gardees": gardees,
            "ajoutees": ajoutees, "retirees": retirees, "regles": gardees + ajoutees,
            "notes": notes}


def empreinte_pare_feu(plan):
    """Douze caractères sur ce que le client approuve : le serveur, et les
    règles qui resteront en service. Une adresse de poste qui change, une
    règle apparue entre le plan montré et son application changent
    l'empreinte."""
    return deploy_core.douze({"base": plan["base_id"],
                              "regles": sorted((r["type"], r["value"])
                                               for r in plan["regles"])})


_GENRES = {"app": "l'application", "ip_addr": "l'adresse", "droplet": "la machine",
           "k8s": "la grappe", "tag": "l'étiquette"}


def _dire_regle(r):
    return "%s %s" % (_GENRES.get(r["type"], r["type"]), r["value"])


def _dire_pare_feu(p):
    lignes = ["pare-feu du serveur de base %s" % p["base_id"]]
    if p["ouvert"]:
        lignes.append("  aujourd'hui : aucune règle — rien ne restreint qui peut tenter de "
                      "s'y connecter")
    lignes.append("  gardées : %s" % (", ".join(_dire_regle(r) for r in p["gardees"]) or "aucune"))
    lignes.append("  ajoutées : %s" % (", ".join(_dire_regle(r) for r in p["ajoutees"])
                                       or "aucune"))
    if p["retirees"]:
        lignes.append("  retirées : %s" % ", ".join(_dire_regle(r) for r in p["retirees"]))
    if p["ouvert"] and p["regles"]:
        lignes.append("  ⚠ une fois ces règles en place, seul ce qu'elles autorisent joint le "
                      "serveur : tout autre client connecté aujourd'hui (un autre ordinateur, un "
                      "autre outil) sera coupé")
    for n in p["notes"]:
        lignes.append("  · %s" % n)
    return "\n".join(lignes)


def _refus_sans_regle(plan):
    """Le plan ne laisse AUCUNE règle en service : jamais un « rien à
    changer », jamais un envoi."""
    if plan["ouvert"]:
        return Refus("le serveur reste sans règle de pare-feu — rien ne restreint qui peut "
                     "tenter de s'y connecter —, et ce plan n'en ajoute aucune",
                     "donne l'adresse de ce poste (--ip ADRESSE) ; l'application s'ajoute "
                     "une fois le déploiement appliqué")
    return Refus("ce plan viderait le pare-feu : sans règle, rien ne restreint qui peut "
                 "tenter de se connecter au serveur — rien n'est envoyé",
                 "garde au moins l'application ou ce poste (--ip ADRESSE)")


def pare_feu_appliquer(ctx, plan, attendue, log=print):
    """Envoie les règles du plan, après son empreinte, puis les RELIT : le
    juge est l'état final."""
    if not plan["regles"]:
        raise _refus_sans_regle(plan)
    if empreinte_pare_feu(plan) != attendue:
        raise Refus("le plan du pare-feu a changé depuis celui montré au client (empreinte "
                    "%s, approuvée %s) — rien n'est envoyé"
                    % (empreinte_pare_feu(plan), attendue),
                    "relance pare_feu, montre le plan au client, puis regler --plan <la "
                    "nouvelle empreinte>")
    if not plan["ajoutees"] and not plan["retirees"]:
        log("rien à changer : le pare-feu admet déjà ce que le plan demande")
        return 0
    chemin_ = "/databases/%s/firewall" % plan["base_id"]
    ctx.appel("PUT", chemin_, {"rules": plan["regles"]}, attendu=(200, 202, 204))
    relues = [_regle(r) for r in ctx.appel("GET", chemin_).get("rules") or []
              if isinstance(r, dict)]
    manquent = [r for r in plan["regles"] if r not in relues]
    en_trop = [r for r in relues if r not in plan["regles"]]
    if manquent or en_trop:
        raise Refus("le pare-feu relu n'est pas celui du plan (manquent : %s ; en trop : %s)"
                    % (", ".join(_dire_regle(r) for r in manquent) or "rien",
                       ", ".join(_dire_regle(r) for r in en_trop) or "rien"),
                    "relance pare_feu, et regarde la console de l'hébergeur")
    log("✓ pare-feu en place et vérifié : %s" % ", ".join(_dire_regle(r) for r in relues))
    return 0


# ── la ligne de commande ────────────────────────────────────────────────────

@contextlib.contextmanager
def _arret_propre():
    """Une commande coupée pendant l'attente (le délai d'exécution d'un
    agent) défait ce qu'elle avait commencé : le signal devient un refus,
    et `autoriser` retire le client qu'il venait d'inscrire."""
    def arret(signum, frame):
        raise Refus("la commande a été arrêtée avant le retour de l'hébergeur",
                    "relance autoriser avec un délai d'exécution qui couvre l'attente")
    try:
        ancien = signal.signal(signal.SIGTERM, arret)
    except (ValueError, OSError, AttributeError):    # hors du fil principal
        yield
        return
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, ancien)


def main(argv=None, api=None, log=None, err=None, ouvrir=None, navigateur=None, sonde=None):
    log = log or (lambda m: print(m, flush=True))
    err = err or (lambda m: print(m, file=sys.stderr, flush=True))
    p = cli_core.Analyseur(prog="core.hebergeur_core", description=USAGE, epilog=EPILOG,
                           formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd")
    a = sub.add_parser("autoriser", help="la personne accorde l'accès dans son navigateur")
    a.add_argument("--portees", default=PORTEES_DEFAUT, choices=sorted(PORTEES),
                   help="installation (applications et bases) ou applications seules")
    a.add_argument("--delai", type=int, default=DELAI_AUTORISATION_S,
                   help="l'attente du retour, en secondes (300)")
    a.add_argument("--imprimer", action="store_true",
                   help="affiche l'adresse de la page au lieu d'ouvrir le navigateur")
    e = sub.add_parser("etat", help="quelle délégation sert, et si l'hébergeur y répond")
    e.add_argument("--json", action="store_true")
    r = sub.add_parser("revoquer", help="retire l'autorisation, chez l'hébergeur et ici")
    b = sub.add_parser("base", help="le plan du serveur de base, sans rien créer")
    b.add_argument("--json", action="store_true")
    c = sub.add_parser("creer", help="crée le serveur du plan que le client a approuvé")
    c.add_argument("--plan", required=True, metavar="EMPREINTE",
                   help="l'empreinte du plan que le client a approuvé")
    for x in (b, c):
        x.add_argument("--nom", default=None)
        x.add_argument("--region", default=None, help="un centre de données (fra1, ams3…)")
        x.add_argument("--taille", default=None,
                       help="une taille de l'hébergeur (%s)" % TAILLE_BASE)
    t = sub.add_parser("rattacher", help="inscrit un serveur qui existe déjà, sans rien créer")
    t.add_argument("--id", required=True, metavar="ID",
                   help="l'identifiant du serveur, tel que base le donne")
    s = sub.add_parser("suivre", help="attend le serveur, puis enregistre son adresse dans .env")
    s.add_argument("--nom", required=True, metavar="NOM",
                   help="le nom du serveur chez l'hébergeur, tel que base le donne")
    s.add_argument("--delai", type=int, default=DELAI_SUIVI_S, help="en secondes (900)")
    s.add_argument("--remplacer", action="store_true",
                   help="remplace une adresse d'administration déjà présente dans .env, celle "
                        "d'un autre serveur")
    f = sub.add_parser("pare_feu", help="le plan du pare-feu, sans rien envoyer")
    g = sub.add_parser("regler", help="applique le plan du pare-feu que le client a approuvé")
    g.add_argument("--plan", required=True, metavar="EMPREINTE",
                   help="l'empreinte du plan que le client a approuvé")
    for x in (f, g):
        x.add_argument("--ip", default=None, metavar="ADRESSE",
                       help="l'adresse de ce poste, quand elle n'est pas trouvée toute seule")
        x.add_argument("--retirer", action="append", default=[], metavar="VALEUR",
                       help="retire la règle de cette valeur (répétable)")
    for x in (a, e, r, b, c, t, s, f, g):
        x.add_argument("--root", default=None)
    args = p.parse_args(argv)
    if not args.cmd:
        p.print_help()
        return 0
    ctx = None

    def cacher(texte):
        if ctx is not None:
            return ctx.cacher(texte)
        return secret.caviarder(texte, list(secret.valeurs_secretes(args.root))
                                + secrets_de(args.root))

    try:
        if args.cmd == "autoriser":
            with _arret_propre():
                autoriser(args.root, portees=args.portees, delai=args.delai,
                          imprimer=args.imprimer, ouvrir=ouvrir, navigateur=navigateur,
                          log=log)
            return 0
        if args.cmd == "revoquer":
            return revoquer(args.root, ouvrir=ouvrir, log=log)
        if args.cmd == "etat":
            e_ = etat(args.root, api=api)
            if args.json:
                log(json.dumps(e_, ensure_ascii=False, indent=2))
                return 0 if e_["repond"] else 1
            return _dire_etat(e_, log)
        ctx = deploy_core.Contexte(args.root, api=api)
        if args.cmd in ("base", "creer"):
            plan = base_plan(ctx, nom=args.nom, region=args.region, taille=args.taille)
            if args.cmd == "creer":
                log(_dire_base(plan))
                base_creer(ctx, plan, args.plan, log=log)
                return 0
            if args.json:
                log(json.dumps(dict(plan, empreinte=empreinte(plan)), ensure_ascii=False,
                               indent=2))
                return 0
            log(_dire_base(plan))
            if plan["candidat"]:
                log("\nrien n'est créé, et rien n'est à créer. Avec le oui du client : %s"
                    % (_RATTACHER % plan["candidat"]))
                return 0
            if not plan["creation"]:
                log("  il existe déjà : rien à créer — %s" % (_SUIVRE % plan["nom"]))
                return 0
            log("  prix : celui que l'hébergeur affiche pour cette taille — son API ne le "
                "dit pas ; lis-le sur sa page de tarifs et dis-le au client avant son oui")
            log("  empreinte du plan : %s" % empreinte(plan))
            log("\nrien n'est créé. Avec le oui du client sur cette ressource et son prix : "
                "python3 -m core.hebergeur_core creer --plan %s%s"
                % (empreinte(plan), "".join(
                    " --%s %s" % (k, v) for k, v in (("nom", args.nom), ("region", args.region),
                                                     ("taille", args.taille)) if v)))
            return 0
        if args.cmd == "rattacher":
            return rattacher(ctx, args.id, log=log)
        if args.cmd == "suivre":
            return base_suivre(ctx, nom=args.nom, delai=args.delai, remplacer=args.remplacer,
                               log=log)
        plan = pare_feu_plan(ctx, ip=args.ip, retirer=args.retirer, sonde=sonde)
        log(_dire_pare_feu(plan))
        if args.cmd == "regler":
            return pare_feu_appliquer(ctx, plan, args.plan, log=log)
        if not plan["regles"]:
            raise _refus_sans_regle(plan)
        if plan["ajoutees"] or plan["retirees"]:
            log("  empreinte du plan : %s" % empreinte_pare_feu(plan))
            log("\nrien n'est envoyé. Avec le oui du client : .venv/bin/python -m "
                "core.hebergeur_core regler --plan %s%s%s"
                % (empreinte_pare_feu(plan), " --ip %s" % args.ip if args.ip else "",
                   "".join(" --retirer %s" % v for v in args.retirer)))
        else:
            log("  rien à changer")
        return 0
    except Refus as x:
        err("✗ %s%s" % (cacher(x.quoi), " — à faire : %s" % cacher(x.a_faire)
                        if x.a_faire else ""))
        return 1
    except Exception as x:  # noqa: BLE001 — jamais une trace, jamais une valeur
        err("hebergeur_core : erreur interne — %s" % cacher("%s: %s" % (type(x).__name__, x)))
        return 2


if __name__ == "__main__":
    # Lancé par `python -m`, ce fichier est le module `__main__` ;
    # `deploy_core`, qui l'importe sous son nom, en chargerait une seconde
    # copie. La commande passe par la copie importée : un seul module, un
    # seul verrou.
    from . import hebergeur_core as _importe
    sys.exit(_importe.main())
