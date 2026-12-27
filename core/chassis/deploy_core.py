"""L'assistant de déploiement — App Platform de DigitalOcean, la plateforme du squelette (MANAGED par doctrine-core).

La ligne de commande, ses règles et ses sorties : `USAGE` et `EPILOG`.

Le déploiement n'écrase aucun secret chiffré, n'oublie aucune variable et
ne pose jamais le web sans la règle d'entrée qui lui envoie le trafic :

- `plan` part de la spécification EN SERVICE (`GET /apps/{id}`) — ses
  secrets chiffrés (`EV[…]`) y restent tels quels — ou, sans application
  encore, de celle que `.doctrine.json` décrit (`deploiement` : `nom`,
  `region`, `depot`, `branche`, `taille`) ; y ajoute au NIVEAU DE L'APP les
  variables que `.env.example` étiquette pour les composants présents
  (`{worker}`, `{web}`, `{les deux}` ; jamais `{poste}`), leur valeur lue
  dans l'environnement puis le `.env` du poste ; avec `--web`, le service
  web (`/healthz`, port 8080) et la règle d'entrée `/ → web`
  (`ingress.rules`) ; puis demande à l'hébergeur de VALIDER la spécification
  et d'en dire le COÛT mensuel (`POST /apps/propose`) — rien n'est créé, et
  les valeurs lues sur le poste y partent remplacées par des valeurs
  éphémères (`sans_valeurs`) ;
- `appliquer` refait le même plan, exige que son empreinte soit celle de
  `--plan` (celle que `plan` imprime : dépôts, branches, composants, noms
  de variables, coût ; le `ask` de l'agent montre la ligne de commande,
  l'empreinte y lie le oui au plan lu), relit la spécification en service
  juste avant d'envoyer (une modification faite entre-temps dans la
  console arrête tout), puis l'envoie (`PUT /apps/{id}`, ou `POST /apps`
  à la création, dont l'identifiant s'écrit dans `.doctrine.json`) ;
- `suivre` suit le dernier déploiement jusqu'à `ACTIVE` (0) ou `ERROR` (1,
  avec les étapes en échec et la fin des journaux du composant fautif). Un
  déploiement annulé ou dépassé (une modification de la console, un push)
  n'arrête pas le suivi : il passe au plus récent, et le dit.

Une variable déjà posée au niveau de l'app est GARDÉE (sa valeur peut
avoir été posée dans la console) ; `--remplacer NOM` envoie celle du poste.
Une variable déclarée au niveau d'un composant y reste : elle l'emporte sur
l'app, et la poser aux deux endroits ferait deux vérités.

La délégation sur l'hébergement (`Contexte`) : un jeton collé dans `.env`
(`DO_API_TOKEN`, [secret] {poste}) s'il y est — le repli d'un poste où
l'autorisation n'est pas possible —, sinon l'autorisation que la personne a
accordée dans son navigateur (`hebergeur_core autoriser`), dont le jeton
d'accès vaut une heure et se renouvelle seul : `Api` le redemande à chaque
appel, et le fait refaire une fois quand l'hébergeur le refuse (401).

Ce que l'outil n'affiche jamais : une valeur. Le jeton ne quitte que
l'en-tête `Authorization` — aucune redirection n'est suivie (urllib
recopierait l'en-tête vers l'hôte de destination) ; les variables se disent
par leur NOM ; tout texte venu de l'hébergeur (un message d'erreur, un
journal) passe par `secret.caviarder` avec chaque valeur envoyée. La
spécification elle-même, qui porte les valeurs, ne s'imprime jamais, pas
même en `--json`.

Stdlib uniquement (urllib), Python 3.9. L'ouvreur HTTP est injectable : la
suite de tests ne touche jamais le réseau.
"""
import argparse
import copy
import json
import os
import re
import secrets as _secrets
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import cli_core, secret
from .sync import config as _config

USAGE = """\
Le déploiement sur App Platform : la spécification proposée, validée et
chiffrée par l'hébergeur, puis envoyée.

  python3 -m core.deploy_core plan [--web] [--remplacer NOM] [--root DIR] [--json]
  python3 -m core.deploy_core appliquer --plan EMPREINTE [--web] [--remplacer NOM]
        [--root DIR] [--json]
  python3 -m core.deploy_core suivre [--commit SHA] [--delai S] [--root DIR]
"""

EPILOG = """\
plan se lance sans le oui du client ; il affiche le coût mensuel et
l'empreinte du plan. appliquer ne se lance qu'après le oui du client sur ce
coût, avec cette empreinte (--plan).

La délégation sur l'hébergement : l'autorisation accordée dans le
navigateur (python3 -m core.hebergeur_core autoriser), ou un jeton collé
dans .env (DO_API_TOKEN), qui l'emporte tant qu'il y est.

Sorties : 0 fait · 1 refus (délégation absente, réglage manquant, refus de
l'hébergeur, déploiement en erreur, délai) · 2 erreur interne.
"""

API = "https://api.digitalocean.com/v2"
PLATEFORME = "digitalocean"
JETON_ENV = "DO_API_TOKEN"
USER_AGENT = "doctrine-deploy"
DELAI_HTTP_S = 60
# La taille d'instance par défaut : la plus petite du catalogue (relevé du
# 10/10/2026). Le coût exact se lit chez l'hébergeur au moment du plan
# (`app_cost`), jamais ici.
TAILLE = "apps-s-1vcpu-0.5gb"
REGION = "fra"
BRANCHE = "main"
DOCKERFILE = "deploy/Dockerfile"
WORKER = "worker"
WEB = "web"
WORKER_COMMANDE = "python -m etl.scheduler"
WEB_PORT = 8080
SANTE = "/healthz"
# Les variables qui ne se déploient jamais, même mal étiquetées : elles ne
# servent qu'au poste (l'administrateur du cluster, le jeton de l'hébergeur).
JAMAIS = ("DOCTRINE_ADMIN_DB_URL", JETON_ENV)
# Les variables que plus rien ne lit (les comptes sont la seule porte : plus
# de Basic provisoire, d'interrupteur des comptes ni de badge du MCP) — UNE
# liste, celle du coffre (`secret.OBSOLETES`), que `liste`, `preparer`, la
# vérification et cet assistant lisent tous. Elles ne s'envoient plus, même
# étiquetées, et celles qui restent au niveau de l'app se retirent
# (`OBSOLETES_RETIREES`), dites au client avant son oui.
OBSOLETES = secret.OBSOLETES
OBSOLETES_RETIREES = OBSOLETES
# La clé qui signe les jetons OAuth du MCP : sans elle, chaque redéploiement
# invalide les accès en cours (un connecteur qui se rafraîchit se reconnecte
# seul, les autres redemandent l'autorisation). Tirée ici si le poste ne l'a pas.
MCP_SECRET = "MCP_OAUTH_SECRET"
# Le suivi.
FINS = ("ACTIVE", "ERROR", "CANCELED", "SUPERSEDED")
DELAI_SUIVI_S = 1800
INTERVALLE_SUIVI_S = 15
LIGNES_JOURNAL = 40

_NOM_APP = re.compile(r"[^a-z0-9-]+")
_DEPOT = re.compile(r"github\.com[:/]+([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$")


class Refus(Exception):
    """Un refus dit : ce qui manque, et le geste qui le règle."""

    def __init__(self, quoi, a_faire=None):
        super().__init__(quoi)
        self.quoi = quoi
        self.a_faire = a_faire


# ── les étiquettes de .env.example ──────────────────────────────────────────

def etiquettes(root):
    """{NOM: {"nature": "secret"|"config", "ou": "worker"|"web"|"les deux"|
    "poste"}} — `secret.etiquettes`, le seul parseur de `.env.example`. Une
    variable sans étiquette ne se déploie pas, et rien ne l'attend."""
    return secret.etiquettes(root)


def variables(root, composants, reglages=None):
    """Les variables que les `composants` ({"worker", "web"}) lisent, dans
    l'ordre de `.env.example` : [{"nom", "nature", "facultative"}]. `{les
    deux}` vaut pour chacun ; `{poste}`, `JAMAIS` et `OBSOLETES` jamais.
    L'URL de chaque profil de `.doctrine.json` (`url_env`) vaut pour les
    deux — le web sert sous ces profils, le cycle du worker y recalcule les
    règles mesurées (`controles_core`) et les KPI validés
    (`references_core`), et y relance les tables calculées
    (`tables_calculees_core`) —, et `MCP_OAUTH_SECRET` pour le
    web, même si `.env.example` les oublie — sauf celle que `.env.example`
    étiquette `{poste}`."""
    composants = set(composants)
    facultatives = set(secret.facultatives(root))
    out, vus = [], set()
    tout = etiquettes(root)
    for nom, e in tout.items():
        ou = str(e.get("ou") or "")
        if nom in JAMAIS or nom in OBSOLETES or ou == "poste":
            continue
        if ou == "les deux" and composants or ou in composants:
            out.append({"nom": nom, "nature": e.get("nature") or "secret",
                        "facultative": nom in facultatives})
            vus.add(nom)
    if composants:
        if reglages is None:
            try:
                reglages = _config.charger(root)
            except _config.ConfigError:
                reglages = {}
        noms = [p.get("url_env") for p in (reglages.get("profils") or {}).values()]
        for nom in noms + ([MCP_SECRET] if WEB in composants else []):
            # Les mêmes exclusions que l'étiquette : un profil que le client
            # étiquette `{poste}` reste sur le poste — jamais déployé.
            if nom in JAMAIS or nom in OBSOLETES or str((tout.get(nom) or {}).get("ou")) == "poste":
                continue
            if nom and nom not in vus and secret.NOM_RX.match(nom):
                out.append({"nom": nom, "nature": "secret", "facultative": False})
                vus.add(nom)
    return out


# ── l'API de l'hébergeur ────────────────────────────────────────────────────

class _SansRedirection(urllib.request.HTTPRedirectHandler):
    """Aucune redirection suivie : urllib recopierait `Authorization` vers
    l'hôte de destination, quel qu'il soit."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OUVREUR = urllib.request.build_opener(_SansRedirection())


def _ouvrir(req, delai):
    return _OUVREUR.open(req, timeout=delai)


class Api:
    """`appel(méthode, chemin, corps)` → (statut, JSON) sur l'API de
    l'hébergeur. `ouvrir(requête, délai)` → une réponse (`status`, `read()`,
    gestionnaire de contexte) : l'ouvreur sans redirection par défaut, une
    doublure en test.

    `jeton` est fixe (celui que la personne a collé), ou rendu par `source`
    — `source(refuse=None)` → le jeton d'accès de l'autorisation, demandé à
    CHAQUE appel (il vaut une heure, un suivi dure plus) et refait une fois
    quand l'hébergeur le refuse : `source(refuse=<le jeton refusé>)`."""

    def __init__(self, jeton, base=None, ouvrir=None, delai=DELAI_HTTP_S, source=None):
        self.jeton = jeton
        self.base = (base or API).rstrip("/")
        self.ouvrir = ouvrir or _ouvrir
        self.delai = delai
        self.source = source

    def _lire(self, req):
        try:
            with self.ouvrir(req, self.delai) as r:
                return int(getattr(r, "status", None) or r.getcode()), r.read()
        except urllib.error.HTTPError as e:
            try:
                brut = e.read()
            finally:
                e.close()
            return e.code, brut
        except (urllib.error.URLError, OSError) as e:
            raise Refus("l'hébergeur ne répond pas (%s)"
                        % (getattr(e, "reason", None) or type(e).__name__),
                        "vérifie le réseau du poste, puis relance")

    def _envoyer(self, methode, chemin, corps, jeton):
        req = urllib.request.Request(
            self.base + chemin, method=methode,
            data=json.dumps(corps).encode("utf-8") if corps is not None else None,
            headers={"Authorization": "Bearer %s" % jeton,
                     "Content-Type": "application/json", "Accept": "application/json",
                     "User-Agent": USER_AGENT})
        statut, brut = self._lire(req)
        try:
            data = json.loads(brut.decode("utf-8")) if brut else {}
        except (ValueError, UnicodeDecodeError):
            data = {}
        return statut, data if isinstance(data, dict) else {}

    def appel(self, methode, chemin, corps=None):
        if self.source is None:
            return self._envoyer(methode, chemin, corps, self.jeton)
        self.jeton = self.source()
        statut, data = self._envoyer(methode, chemin, corps, self.jeton)
        if statut == 401:
            # Refusé avant sa fin annoncée (révoqué, horloge du poste) : un
            # seul renouvellement forcé, puis la réponse telle qu'elle vient.
            refuse, self.jeton = self.jeton, self.source(refuse=self.jeton)
            if self.jeton != refuse:
                statut, data = self._envoyer(methode, chemin, corps, self.jeton)
        return statut, data

    def texte(self, url):
        """Le texte d'une adresse SIGNÉE (un journal) — lue SANS le jeton :
        elle est hors de l'API, et sa signature suffit."""
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        statut, brut = self._lire(req)
        if statut >= 400:
            return ""
        return (brut or b"").decode("utf-8", errors="replace")


def _message(data):
    """Le message d'une réponse d'erreur de l'hébergeur (brut : à caviarder)."""
    if isinstance(data, dict):
        return str(data.get("message") or data.get("id") or "").strip()
    return ""


# ── le contexte : la racine, les réglages, le jeton ─────────────────────────

class Contexte:
    """Ce que les commandes lisent une fois : la racine, `.doctrine.json`,
    la délégation sur l'hébergement (`delegation` : "jeton" collé dans
    `.env`, "autorisation" accordée dans le navigateur, None avec une `api`
    fournie), les valeurs à caviarder."""

    def __init__(self, root=None, api=None, environ=None):
        self.root = secret.racine(root)
        try:
            self.reglages = _config.charger(self.root)
        except _config.ConfigError as e:
            raise Refus(str(e), "corrige .doctrine.json (un JSON valide)")
        self.deploiement = dict(self.reglages.get("deploiement") or {})
        plateforme = self.deploiement.get("plateforme") or PLATEFORME
        if plateforme != PLATEFORME:
            raise Refus("deploiement.plateforme vaut « %s » : l'assistant ne connaît que %s"
                        % (plateforme, PLATEFORME),
                        "déploie à la main (deploy/Dockerfile), ou retire la clé")
        self.a_cacher = set(secret.valeurs_secretes(self.root))
        self.delegation = None
        self.ouvre_les_bases = False
        if api is None:
            from . import hebergeur_core    # à l'appel : il importe ce module
            self.a_cacher.update(hebergeur_core.secrets_de(self.root))
            jeton, _ = secret.valeur(JETON_ENV, self.root)
            if jeton:
                self.delegation = "jeton"
                self.a_cacher.add(jeton)
                api = Api(jeton)
            elif hebergeur_core.lire(self.root):
                self.delegation = "autorisation"
                self.ouvre_les_bases = hebergeur_core.ouvre_encore_les_bases(self.root)

                def source(refuse=None):
                    j = hebergeur_core.jeton(self.root, refuse=refuse)
                    self.a_cacher.add(j)
                    return j
                api = Api(None, source=source)
            else:
                raise Refus("aucune délégation sur l'hébergement : ni autorisation accordée, "
                            "ni %s (environnement ou .env)" % JETON_ENV,
                            "%s ; à défaut, un jeton d'API créé chez l'hébergeur et collé dans "
                            ".env : %s" % (hebergeur_core.A_FAIRE_AUTORISER,
                                           secret.commande(JETON_ENV, "aucun", self.root)))
        self.api = api
        self.app_id = self.deploiement.get("app_id")

    def cacher(self, texte):
        return secret.caviarder(texte, sorted(self.a_cacher, key=len, reverse=True))

    def valeur(self, nom):
        v, _ = secret.valeur(nom, self.root)
        if v:
            self.a_cacher.add(v)
        return v

    def appel(self, methode, chemin, corps=None, attendu=(200,), introuvable=None):
        statut, data = self.api.appel(methode, chemin, corps)
        if statut not in attendu:
            msg = self.cacher(_message(data)) or "sans message"
            if statut in (401, 403) and self.delegation == "autorisation":
                if statut == 401:
                    raise Refus("l'hébergeur refuse l'autorisation (HTTP 401 : %s)" % msg,
                                "python3 -m core.hebergeur_core autoriser — la personne "
                                "l'accorde à nouveau dans son navigateur")
                raise Refus("l'autorisation ne couvre pas cette demande (HTTP 403 : %s)" % msg,
                            "python3 -m core.hebergeur_core etat dit les portées accordées ; "
                            "autoriser les redemande (--portees installation pour les bases)")
            if statut == 403 and chemin.startswith("/databases"):
                # Le jeton collé du repli ne porte que les applications : ce
                # refus-là ne se répare pas par « un jeton valide ».
                raise Refus("le jeton collé (%s) ne couvre pas les bases de données (HTTP "
                            "403 : %s)" % (JETON_ENV, msg),
                            "python3 -m core.hebergeur_core autoriser, puis la personne retire ce "
                            "jeton de .env — tant qu'il y est, c'est lui qui sert ; à défaut, elle "
                            "crée le serveur dans la console de l'hébergeur, met son adresse "
                            "d'administration dans .env et règle ses sources de confiance")
            if statut in (401, 403):
                raise Refus("l'hébergeur refuse le jeton (HTTP %s : %s)" % (statut, msg),
                            "un jeton valide, aux portées lire, créer et mettre à jour les "
                            "applications, dans .env (%s)" % JETON_ENV)
            if statut == 404:
                raise Refus("introuvable chez l'hébergeur : %s (HTTP 404 : %s)"
                            % (chemin.split("?")[0], msg),
                            introuvable or "vérifie deploiement.app_id dans .doctrine.json")
            raise Refus("l'hébergeur répond HTTP %s à %s %s : %s"
                        % (statut, methode, chemin.split("?")[0], msg),
                        "corrige ce que le message dit, puis relance le plan")
        return data


# ── la spécification ────────────────────────────────────────────────────────

def _slug(texte):
    return _NOM_APP.sub("-", str(texte or "").lower()).strip("-")[:32].strip("-")


def depot_git(root):
    """`organisation/depot` de la forge (`git remote get-url origin`), ou None."""
    try:
        p = subprocess.run(["git", "remote", "get-url", "origin"], cwd=str(root),
                           capture_output=True, text=True, timeout=15)
    except Exception:  # noqa: BLE001 — git absent, délai
        return None
    m = _DEPOT.search((p.stdout or "").strip()) if p.returncode == 0 else None
    return m.group(1) if m else None


def _composants(spec):
    return [c for cle in ("services", "workers", "jobs", "static_sites")
            for c in (spec.get(cle) or []) if isinstance(c, dict)]


def _noms(spec):
    return [c.get("name") for c in _composants(spec)]


def spec_neuve(ctx):
    """La spécification d'une application à créer (le worker seul ; le web
    s'y ajoute par `--web`), depuis `.doctrine.json` → `deploiement`."""
    d = ctx.deploiement
    depot = d.get("depot") or depot_git(ctx.root)
    if not depot:
        raise Refus("aucune application (deploiement.app_id) et aucun dépôt connu",
                    "pose \"deploiement\": {\"depot\": \"<organisation>/<dépôt>\"} dans "
                    ".doctrine.json (la forge que l'hébergeur lit), ou "
                    "{\"app_id\": …} pour une application qui existe")
    heure = ctx.valeur("SYNC_DAILY_HOUR_UTC") or "4"
    return {
        "name": d.get("nom") or _slug(ctx.root.name) or "doctrine-bi",
        "region": d.get("region") or REGION,
        "workers": [{
            "name": WORKER,
            "github": {"repo": depot, "branch": d.get("branche") or BRANCHE,
                       "deploy_on_push": True},
            "dockerfile_path": DOCKERFILE,
            "run_command": WORKER_COMMANDE,
            "instance_count": 1,
            "instance_size_slug": d.get("taille") or TAILLE,
            "envs": [{"key": "SYNC_DAILY_HOUR_UTC", "scope": "RUN_TIME", "value": heure}],
        }],
    }


def ajouter_web(spec, ctx):
    """Le service web (si l'application n'a aucun service) et la règle
    d'entrée qui lui envoie tout le domaine (si aucune ne le vise) → (web
    ajouté, entrée ajoutée). La forge, l'image et la taille sont celles du
    worker. Un service qui existe sous un autre nom est LE web : on ne lui
    en ajoute pas un second."""
    services = spec.setdefault("services", [])
    ajoute = not any(isinstance(s, dict) for s in services)
    if ajoute:
        modele = next((w for w in spec.get("workers") or [] if isinstance(w, dict)), {})
        github = copy.deepcopy(modele.get("github")) if modele.get("github") else None
        if not github:
            depot = ctx.deploiement.get("depot") or depot_git(ctx.root)
            if not depot:
                raise Refus("le web ne sait pas quel dépôt construire",
                            "pose deploiement.depot dans .doctrine.json")
            github = {"repo": depot, "branch": ctx.deploiement.get("branche") or BRANCHE,
                      "deploy_on_push": True}
        services.append({
            "name": WEB,
            "github": github,
            "dockerfile_path": modele.get("dockerfile_path") or DOCKERFILE,
            "http_port": WEB_PORT,
            "instance_count": 1,
            "instance_size_slug": ctx.deploiement.get("taille")
            or modele.get("instance_size_slug") or TAILLE,
            "health_check": {"http_path": SANTE},
        })
    cible = next(s.get("name") for s in services if isinstance(s, dict))
    regles = spec.setdefault("ingress", {}).setdefault("rules", [])
    entree = not any(((r or {}).get("component") or {}).get("name") == cible for r in regles)
    if entree:
        regles.append({"component": {"name": cible}, "match": {"path": {"prefix": "/"}}})
    return ajoute, entree


def composants_de(spec):
    """{"web", "worker"} selon ce que la spécification porte : un service
    est le web, un worker ou une tâche lit les variables du worker — quel
    que soit son nom."""
    out = set()
    if any(isinstance(c, dict) for c in spec.get("services") or []):
        out.add(WEB)
    if any(isinstance(c, dict) for cle in ("workers", "jobs") for c in spec.get(cle) or []):
        out.add(WORKER)
    return out


def _au_composant(spec):
    """{NOM: composant} des variables déclarées au niveau d'un composant."""
    out = {}
    for c in _composants(spec):
        for e in c.get("envs") or []:
            if isinstance(e, dict) and e.get("key"):
                out.setdefault(e["key"], c.get("name"))
    return out


def planifier(ctx, web=False, remplacer=(), tirer=False):
    """Le plan : la spécification à envoyer et ce qui change, par NOMS.

    `MCP_OAUTH_SECRET` absente du poste : `tirer` (le seul `appliquer`) la
    tire et l'écrit dans `.env` ; sans lui (`plan`, permis sans demande),
    rien ne s'écrit — une valeur éphémère, jamais gardée, sert à la seule
    validation de l'hébergeur.

    → {"app_id", "nom", "creation", "base", "spec", "composants",
       "web_ajoute", "entree_ajoutee", "domaine_ajoute", "variables": {
       "ajoutees", "remplacees", "gardees", "absentes", "facultatives",
       "au_composant", "retirees"}, "notes"}

    `base` est la spécification en service lue (None à la création) :
    `appliquer` la compare à une lecture fraîche avant d'envoyer."""
    notes = []
    app = None
    if ctx.app_id:
        app = ctx.appel("GET", "/apps/%s" % ctx.app_id).get("app") or {}
        base = app.get("spec") or {}
        if not base:
            raise Refus("l'application %s n'a pas de spécification lisible" % ctx.app_id,
                        "vérifie deploiement.app_id dans .doctrine.json")
        spec = copy.deepcopy(base)
    else:
        base = None
        spec = spec_neuve(ctx)
    web_ajoute = entree_ajoutee = False
    if web or WEB in composants_de(spec):
        # Le web en service garde son entrée : sans elle, il ne reçoit rien.
        web_ajoute, entree_ajoutee = ajouter_web(spec, ctx)
    noms = _noms(spec)
    composants = composants_de(spec)

    envs = [e for e in spec.get("envs") or [] if isinstance(e, dict)]
    presentes = {e.get("key") for e in envs}
    au_composant = _au_composant(spec)
    v = {"ajoutees": [], "remplacees": [], "gardees": [], "absentes": [], "facultatives": [],
         "au_composant": [], "retirees": []}
    for nom in OBSOLETES_RETIREES:
        if nom in presentes:
            envs = [e for e in envs if e.get("key") != nom]
            presentes.discard(nom)
            v["retirees"].append(nom)
    ephemere = None
    if WEB in composants and MCP_SECRET not in presentes and not ctx.valeur(MCP_SECRET):
        if tirer:
            _config.ecrire_env(ctx.root, MCP_SECRET, _secrets.token_urlsafe(48))
            notes.append("%s : créée et enregistrée dans .env du poste (jamais affichée) — le web "
                         "la reçoit au niveau de l'app" % MCP_SECRET)
        else:
            ephemere = _secrets.token_urlsafe(48)
            ctx.a_cacher.add(ephemere)
            notes.append("%s : absente du poste — appliquer la créera, l'enregistrera dans .env du "
                         "poste (jamais affichée) et l'enverra ; ce plan n'écrit rien" % MCP_SECRET)
    remplacer = set(remplacer or ())
    for var in variables(ctx.root, composants, ctx.reglages):
        nom = var["nom"]
        if nom in au_composant:
            v["au_composant"].append(nom)
            continue
        valeur = ctx.valeur(nom) or (ephemere if nom == MCP_SECRET else None)
        if nom in presentes and nom not in remplacer:
            v["gardees"].append(nom)
            continue
        if not valeur:
            (v["facultatives"] if var["facultative"] else v["absentes"]).append(nom)
            continue
        entree = {"key": nom, "value": valeur, "scope": "RUN_TIME",
                  "type": "SECRET" if var["nature"] == "secret" else "GENERAL"}
        if nom in presentes:
            envs = [entree if e.get("key") == nom else e for e in envs]
            v["remplacees"].append(nom)
        else:
            envs.append(entree)
            presentes.add(nom)
            v["ajoutees"].append(nom)
    inconnus = sorted(remplacer - set(v["remplacees"]))
    if inconnus:
        notes.append("--remplacer sans effet pour %s (absente de l'app, sans valeur sur le poste, "
                     "ou inconnue de ces composants)" % ", ".join(inconnus))
    spec["envs"] = envs

    domaine = ctx.deploiement.get("domaine")
    domaine_ajoute = False
    if domaine:
        domaines = spec.setdefault("domains", [])
        if not any((d or {}).get("domain") == domaine for d in domaines):
            domaines.append({"domain": domaine, "type": "PRIMARY"})
            domaine_ajoute = True
    if WEB in composants:
        notes.append("le cockpit ne s'ouvre qu'avec un compte : le premier se crée en ligne, une "
                     "fois le web actif, avec le lien d'ouverture (.venv/bin/python -m "
                     "core.comptes_core ouverture --url <adresse du cockpit>)")
    return {"app_id": ctx.app_id, "nom": spec.get("name"), "creation": base is None,
            "base": base, "spec": spec, "composants": noms, "a_web": WEB in composants,
            "web_ajoute": web_ajoute,
            "entree_ajoutee": entree_ajoutee, "domaine_ajoute": domaine_ajoute,
            "domaines": [d.get("domain") for d in spec.get("domains") or [] if isinstance(d, dict)],
            "adresse": (app or {}).get("default_ingress"), "variables": v, "notes": notes}


def proposer(ctx, plan):
    """`POST /apps/propose` : l'hébergeur valide la spécification et dit son
    coût — rien n'est créé. → {"cout", "cout_relevement", "avertissements"}."""
    corps = {"spec": plan["spec"]}
    if plan["app_id"]:
        corps["app_id"] = plan["app_id"]
    d = ctx.appel("POST", "/apps/propose", corps)
    avert = []
    if plan["creation"] and d.get("app_name_available") is False:
        raise Refus("le nom « %s » est déjà pris chez l'hébergeur" % plan["nom"],
                    "pose un autre deploiement.nom dans .doctrine.json")
    for cle in ("spec_warnings", "warnings"):
        for w in d.get(cle) or []:
            avert.append(ctx.cacher(w.get("message") if isinstance(w, dict) else w))
    return {"cout": d.get("app_cost"), "cout_relevement": d.get("app_tier_upgrade_cost"),
            "avertissements": avert}


# ── le rendu ────────────────────────────────────────────────────────────────

def _liste(noms):
    return ", ".join(noms) if noms else "aucune"


def _cout(c):
    if c is None:
        return "non dit par l'hébergeur"
    try:
        return "%.2f $ par mois" % float(c)
    except (TypeError, ValueError):
        return "%s" % c


def sources(spec):
    """Ce que l'hébergeur construira, composant par composant : le dépôt, la
    branche, et s'il redéploie à chaque push — le client le lit avant son
    oui (un `deploiement.depot` retouché changerait ce qui reçoit les
    secrets)."""
    out = []
    for genre in ("services", "workers", "jobs"):
        for c in (spec or {}).get(genre) or []:
            if not isinstance(c, dict):
                continue
            src = c.get("github") or c.get("gitlab") or c.get("git") or {}
            if not isinstance(src, dict):
                continue
            out.append({"composant": c.get("name"),
                        "depot": src.get("repo") or src.get("repo_clone_url"),
                        "branche": src.get("branch"),
                        "deploy_on_push": bool(src.get("deploy_on_push"))})
    return out


def resume(plan, prop):
    """Le plan en NOMS seulement — ce que le JSON et le texte rendent."""
    return {"app_id": plan["app_id"], "nom": plan["nom"], "creation": plan["creation"],
            "sources": sources(plan.get("spec")),
            "composants": plan["composants"], "a_web": plan["a_web"],
            "web_ajoute": plan["web_ajoute"],
            "entree_ajoutee": plan["entree_ajoutee"], "domaines": plan["domaines"],
            "domaine_ajoute": plan["domaine_ajoute"], "adresse": plan["adresse"],
            "variables": plan["variables"], "notes": plan["notes"],
            "cout_mensuel": (prop or {}).get("cout"),
            "avertissements": (prop or {}).get("avertissements") or []}


# Ce que l'empreinte d'un plan couvre : ce que le client lit et approuve —
# jamais les notes (elles disent ce que `plan` et `appliquer` font
# différemment, une variable tirée par exemple), jamais une valeur.
_EMPREINTE = ("app_id", "nom", "creation", "sources", "composants", "a_web", "web_ajoute",
              "entree_ajoutee", "domaines", "domaine_ajoute", "variables", "cout_mensuel")


def empreinte(r):
    """Douze caractères sur le résumé d'un plan (`resume`) : un dépôt, une
    branche, une variable ou un coût qui change entre le plan montré au
    client et `appliquer` change l'empreinte."""
    return douze({k: r.get(k) for k in _EMPREINTE})


def douze(objet):
    """Les douze caractères d'une empreinte : ce qu'un plan montre, sérialisé
    de façon stable. Un seul moteur pour tous les plans qu'un oui approuve
    (ici, et dans `hebergeur_core`)."""
    import hashlib
    brut = json.dumps(objet, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(brut.encode("utf-8")).hexdigest()[:12]


def rendre(r):
    v = r["variables"]
    lignes = ["application : %s (%s)" % (r["nom"], "à créer" if r["creation"]
                                         else r["app_id"])]
    comp = ["%s%s" % (n, " (ajouté)" if n == WEB and r["web_ajoute"] else "")
            for n in r["composants"]]
    lignes.append("  composants : %s" % ", ".join(comp))
    for src in r.get("sources") or []:
        lignes.append("  %s construit depuis %s, branche %s%s" % (
            src["composant"] or "?", src["depot"] or "?", src["branche"] or "?",
            " — redéployé à chaque push" if src["deploy_on_push"] else ""))
    if r["a_web"]:
        lignes.append("  entrée : / → le web%s" % (" (ajoutée)" if r["entree_ajoutee"] else ""))
    if r["domaines"]:
        lignes.append("  domaines : %s%s" % (", ".join(r["domaines"]),
                                            " (ajouté)" if r["domaine_ajoute"] else ""))
    if r["adresse"]:
        lignes.append("  adresse de l'application : %s" % r["adresse"])
    lignes.append("  variables de l'app, ajoutées : %s" % _liste(v["ajoutees"]))
    if v["remplacees"]:
        lignes.append("  remplacées par la valeur du poste : %s" % _liste(v["remplacees"]))
    lignes.append("  gardées (déjà en place ; --remplacer NOM pour envoyer celle du poste) : %s"
                  % _liste(v["gardees"]))
    if v["au_composant"]:
        lignes.append("  déclarées au niveau d'un composant, laissées là : %s"
                      % _liste(v["au_composant"]))
    if v["retirees"]:
        lignes.append("  retirées (inutiles depuis la 0.49.4 : le cockpit ne s'ouvre plus qu'avec "
                      "un compte) : %s" % _liste(v["retirees"]))
    if v["facultatives"]:
        lignes.append("  facultatives, vides sur le poste : %s" % _liste(v["facultatives"]))
    if v["absentes"]:
        lignes.append("  ⚠ ABSENTES du poste, non envoyées — le composant en aura besoin : %s"
                      % _liste(v["absentes"]))
    for n in r["notes"]:
        lignes.append("  · %s" % n)
    for a in r["avertissements"]:
        lignes.append("  ⚠ l'hébergeur : %s" % a)
    lignes.append("  coût de l'application après ce plan : %s" % _cout(r["cout_mensuel"]))
    return "\n".join(lignes)


# ── écrire l'identifiant dans .doctrine.json ────────────────────────────────

def poser_app_id(root, app_id):
    """`deploiement.app_id` dans `.doctrine.json` (`poser_deploiement`)."""
    poser_deploiement(root, app_id=app_id)


def poser_deploiement(root, **cles):
    """Des clés de `deploiement` (`app_id`, `base_id`) dans `.doctrine.json`,
    le reste du fichier gardé ; écriture atomique."""
    f = Path(root) / _config.FICHIER
    try:
        data = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
    except ValueError as e:
        raise Refus("%s illisible (%s)" % (_config.FICHIER, e), "corrige-le, puis relance")
    if not isinstance(data, dict):
        data = {}
    dep = data.get("deploiement") if isinstance(data.get("deploiement"), dict) else {}
    dep = dict(dep, plateforme=dep.get("plateforme") or PLATEFORME, **cles)
    data["deploiement"] = dep
    fd, tmp = tempfile.mkstemp(prefix=_config.FICHIER + ".", suffix=".tmp", dir=str(f.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as h:
            h.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        os.replace(tmp, str(f))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ── les commandes ───────────────────────────────────────────────────────────

def sans_valeurs(ctx, p):
    """Le plan tel que `plan` le fait valider : chaque valeur lue dans le
    `.env` du poste (ajoutée ou remplacée) devient une valeur éphémère, de
    même type. `plan` se lance sans le oui du client : les vraies valeurs ne
    partent chez l'hébergeur qu'avec `appliquer`, qui fait valider le plan
    réel avant de l'envoyer. Les valeurs gardées (déjà chiffrées par
    l'hébergeur) restent telles quelles."""
    lues = set(p["variables"]["ajoutees"]) | set(p["variables"]["remplacees"])
    q = dict(p)
    q["spec"] = copy.deepcopy(p["spec"])
    for e in q["spec"].get("envs") or []:
        if isinstance(e, dict) and e.get("key") in lues:
            e["value"] = _secrets.token_urlsafe(32)
            ctx.a_cacher.add(e["value"])
    return q


def plan(ctx, web=False, remplacer=(), tirer=False):
    p = planifier(ctx, web=web, remplacer=remplacer, tirer=tirer)
    return p, proposer(ctx, p if tirer else sans_valeurs(ctx, p))


def appliquer(ctx, web=False, remplacer=(), log=print, attendue=None):
    """Le plan, sa validation, son empreinte comparée à celle du plan que le
    client a approuvé (`attendue`), une relecture de la spécification en
    service (rien n'a bougé depuis), puis l'envoi → le résumé, plus
    `deploiement` ({"id", "phase"}) quand l'hébergeur l'annonce."""
    p, prop = plan(ctx, web=web, remplacer=remplacer, tirer=True)
    r = resume(p, prop)
    log(rendre(r))
    if not attendue:
        raise Refus("appliquer exige l'empreinte du plan que le client a approuvé : rien n'est "
                    "envoyé", "lance plan, montre-le au client, puis appliquer --plan <l'empreinte "
                              "qu'il affiche>")
    if empreinte(r) != attendue:
        raise Refus("le plan a changé depuis celui montré au client (empreinte %s, approuvée %s "
                    ": un dépôt, une branche, une variable ou le coût) — rien n'est envoyé"
                    % (empreinte(r), attendue),
                    "relance plan, montre-le au client, puis appliquer --plan <la nouvelle "
                    "empreinte>")
    if p["creation"]:
        d = ctx.appel("POST", "/apps", {"spec": p["spec"]}, attendu=(200, 201, 202))
        app = d.get("app") or {}
        if not app.get("id"):
            raise Refus("l'hébergeur n'a pas rendu l'identifiant de l'application créée",
                        "lis-le dans sa console, puis pose deploiement.app_id")
        poser_app_id(ctx.root, app["id"])
        ctx.app_id = app["id"]
        log("✓ application créée : %s — son identifiant est écrit dans %s (deploiement.app_id)"
            % (app["id"], _config.FICHIER))
    else:
        frais = (ctx.appel("GET", "/apps/%s" % p["app_id"]).get("app") or {}).get("spec")
        if frais != p["base"]:
            raise Refus("la spécification en service a changé pendant le plan (la console, un "
                        "autre poste) : rien n'est envoyé",
                        "relance plan, montre-le au client, puis appliquer")
        d = ctx.appel("PUT", "/apps/%s" % p["app_id"], {"spec": p["spec"]},
                      attendu=(200, 202))
        app = d.get("app") or {}
        log("✓ spécification envoyée à %s" % p["app_id"])
    dep = app.get("pending_deployment") or app.get("in_progress_deployment") or {}
    if dep.get("id"):
        log("  déploiement %s : %s" % (dep.get("id"), dep.get("phase") or "en attente"))
    log("  suivre : python3 -m core.deploy_core suivre")
    return dict(r, app_id=ctx.app_id, empreinte=empreinte(r),
                deploiement={"id": dep.get("id"), "phase": dep.get("phase")})


def _deploiements(ctx):
    """Les derniers déploiements de l'application, du plus récent au plus
    ancien (`created_at`, une date ISO : l'ordre du texte est celui du
    temps)."""
    d = ctx.appel("GET", "/apps/%s/deployments?page=1&per_page=10" % ctx.app_id)
    deps = [x for x in d.get("deployments") or [] if isinstance(x, dict) and x.get("id")]
    return sorted(deps, key=lambda x: str(x.get("created_at") or ""), reverse=True)


def _etapes_en_erreur(steps, parent=None, out=None):
    """[(étape de tête, composant, raison)] des étapes en `ERROR`."""
    out = [] if out is None else out
    for s in steps or []:
        if not isinstance(s, dict):
            continue
        tete = parent or s.get("name")
        if str(s.get("status") or "").upper() == "ERROR" and (s.get("component_name")
                                                              or not s.get("steps")):
            raison = s.get("reason") or {}
            out.append((tete, s.get("component_name"),
                        (raison.get("message") if isinstance(raison, dict) else raison) or ""))
        _etapes_en_erreur(s.get("steps"), tete, out)
    return out


def journaux(ctx, dep_id, composant, genre, lignes=LIGNES_JOURNAL):
    """Les dernières `lignes` du journal `genre` (BUILD, DEPLOY, RUN) d'un
    composant, caviardées — [] si l'hébergeur n'en rend pas."""
    try:
        d = ctx.appel("GET", "/apps/%s/deployments/%s/components/%s/logs?type=%s&follow=false"
                      % (ctx.app_id, dep_id, composant, genre))
    except Refus:
        return []
    urls = d.get("historic_urls") or []
    if not urls:
        return []
    texte = ctx.api.texte(urls[0])
    return [ctx.cacher(l) for l in texte.splitlines() if l.strip()][-lignes:]


def _adresse(ctx):
    """L'adresse par défaut que l'hébergeur donne à l'application
    (`default_ingress`), ou None — une application sans web n'en a pas. Au
    mieux : une lecture qui échoue ne fait pas échouer le suivi."""
    try:
        app = ctx.appel("GET", "/apps/%s" % ctx.app_id).get("app") or {}
    except Exception:  # noqa: BLE001 — le déploiement est actif : l'adresse est un confort
        return None
    adresse = app.get("default_ingress")
    return ctx.cacher(str(adresse)) if adresse else None


def suivre(ctx, commit=None, delai=DELAI_SUIVI_S, intervalle=INTERVALLE_SUIVI_S, log=print,
           dormir=time.sleep, horloge=time.monotonic):
    """Suit un déploiement jusqu'à sa fin → 0 (ACTIVE) ou 1."""
    if not ctx.app_id:
        raise Refus("aucune application à suivre (deploiement.app_id absent)",
                    "python3 -m core.deploy_core appliquer la crée et l'écrit")
    deps = _deploiements(ctx)
    if commit:
        deps = [x for x in deps if commit in str(x.get("cause") or "")] or deps
    if not deps:
        raise Refus("aucun déploiement pour cette application", "lance appliquer, ou pousse")
    dep = deps[0]
    log("suivi du déploiement %s — %s" % (dep["id"], ctx.cacher(dep.get("cause") or "")))
    debut, vue = horloge(), None
    while True:
        d = ctx.appel("GET", "/apps/%s/deployments/%s" % (ctx.app_id, dep["id"]))
        dep = d.get("deployment") or dep
        phase = str(dep.get("phase") or "UNKNOWN").upper()
        prog = dep.get("progress") or {}
        etat = "%s (%s/%s étapes)" % (phase, prog.get("success_steps", "?"),
                                      prog.get("total_steps", "?"))
        if etat != vue:
            log("%s  %s" % (time.strftime("%H:%M:%S"), etat))
            vue = etat
        if phase == "ACTIVE":
            log("✓ déploiement %s actif" % dep["id"])
            adresse = _adresse(ctx)
            if adresse:
                log("  adresse du cockpit : %s" % adresse)
            return 0
        if phase == "ERROR":
            log("✗ déploiement %s en erreur" % dep["id"])
            fautes = _etapes_en_erreur(prog.get("steps"))
            for tete, comp, raison in fautes:
                log("  - %s%s : %s" % (tete, " / %s" % comp if comp else "",
                                       ctx.cacher(raison) or "sans raison dite"))
            for tete, comp, _ in [f for f in fautes if f[1]][:2]:
                genre = "BUILD" if str(tete).lower().startswith("build") else "DEPLOY"
                fin = journaux(ctx, dep["id"], comp, genre)
                if fin:
                    log("  journal %s de %s (fin) :" % (genre.lower(), comp))
                    for l in fin:
                        log("    " + l)
            return 1
        if phase in ("CANCELED", "SUPERSEDED"):
            plus_recents = [x for x in _deploiements(ctx) if x["id"] != dep["id"]
                            and str(x.get("created_at") or "") > str(dep.get("created_at") or "")]
            if not plus_recents:
                log("✗ déploiement %s %s, et aucun plus récent"
                    % (dep["id"], "annulé" if phase == "CANCELED" else "dépassé"))
                return 1
            nouveau = plus_recents[0]
            log("  le déploiement %s est %s (une modification de la console, un push) : "
                "je suis le plus récent, %s — %s"
                % (dep["id"], "annulé" if phase == "CANCELED" else "dépassé", nouveau["id"],
                   ctx.cacher(nouveau.get("cause") or "")))
            dep, vue = nouveau, None
            continue
        if horloge() - debut > delai:
            log("✗ délai dépassé (%d s) : le déploiement %s continue chez l'hébergeur — "
                "relance suivre" % (delai, dep["id"]))
            return 1
        dormir(intervalle)


RAPPEL_DELEGATION = ("la délégation en service donne encore accès aux bases de l'équipe, et "
                     "l'accord vaut pour toute l'équipe : python3 -m core.hebergeur_core etat "
                     "compte ce qu'il couvre hors de cette instance, et dit comment le réduire")


def rappel_delegation(ctx):
    """La ligne que `plan` et `appliquer` ajoutent sous une autorisation
    qui porte encore les bases — c'est par eux que passe toute session qui
    touche à l'hébergement, et l'équipe a pu recevoir autre chose depuis
    l'installation. Lu sur le poste, sans appel. None sinon : un jeton
    collé (ses portées ne sont pas connues), une autorisation réduite."""
    if ctx.delegation == "autorisation" and ctx.ouvre_les_bases:
        return RAPPEL_DELEGATION
    return None


def main(argv=None, api=None, log=print, err=None):
    err = err or (lambda m: print(m, file=sys.stderr))
    p = cli_core.Analyseur(prog="core.deploy_core", description=USAGE, epilog=EPILOG,
                           formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd")
    for nom, aide in (("plan", "la spécification proposée, validée et chiffrée par "
                               "l'hébergeur ; rien n'est appliqué (les valeurs du poste n'y partent "
                               "pas : des valeurs éphémères les remplacent)"),
                      ("appliquer", "le même plan, puis l'envoi — après le oui du client")):
        a = sub.add_parser(nom, help=aide, description=aide)
        a.add_argument("--web", action="store_true",
                       help="ajoute le service web et son entrée (/ → web)")
        a.add_argument("--remplacer", action="append", default=[], metavar="NOM",
                       help="envoie la valeur du poste pour une variable déjà présente sur l'app")
        a.add_argument("--root", default=None)
        a.add_argument("--json", action="store_true")
        if nom == "appliquer":
            a.add_argument("--plan", default=None, metavar="EMPREINTE",
                           help="l'empreinte du plan que le client a approuvé (plan l'affiche)")
    s = sub.add_parser("suivre", help="suit le dernier déploiement jusqu'à ACTIVE ou ERROR")
    s.add_argument("--commit", default=None, help="le déploiement dont la cause porte ce commit")
    s.add_argument("--delai", type=int, default=DELAI_SUIVI_S, help="en secondes (1800)")
    s.add_argument("--root", default=None)
    args = p.parse_args(argv)
    if not args.cmd:
        p.print_help()
        return 0
    ctx = None
    try:
        ctx = Contexte(args.root, api=api)
        if args.cmd == "plan":
            pl, prop = plan(ctx, web=args.web, remplacer=args.remplacer)
            r = resume(pl, prop)
            e = empreinte(r)
            if args.json:
                log(json.dumps(dict(r, empreinte=e), ensure_ascii=False, indent=2))
            else:
                log(rendre(r))
                log("  empreinte du plan : %s" % e)
                log("\nrien n'est appliqué (la spécification est partie à l'hébergeur pour "
                    "validation, avec des valeurs éphémères à la place de celles du poste). "
                    "Avec le oui du client sur ce plan et ce "
                    "coût : python3 -m core.deploy_core appliquer --plan %s%s%s"
                    % (e, " --web" if args.web else "",
                       "".join(" --remplacer %s" % n for n in args.remplacer)))
                if rappel_delegation(ctx):
                    log("\n" + rappel_delegation(ctx))
            return 0
        if args.cmd == "appliquer":
            r = appliquer(ctx, web=args.web, remplacer=args.remplacer,
                          log=(lambda m: None) if args.json else log, attendue=args.plan)
            if args.json:
                log(json.dumps(r, ensure_ascii=False, indent=2))
            elif rappel_delegation(ctx):
                log("\n" + rappel_delegation(ctx))
            return 0
        return suivre(ctx, commit=args.commit, delai=args.delai, log=log)
    except Refus as e:
        cacher = ctx.cacher if ctx is not None else (lambda t: secret.caviarder(t, ()))
        err("✗ %s%s" % (cacher(e.quoi), " — à faire : %s" % cacher(e.a_faire)
                        if e.a_faire else ""))
        return 1
    except Exception as e:  # noqa: BLE001 — jamais une trace, jamais une valeur
        cacher = ctx.cacher if ctx is not None else (
            lambda t: secret.caviarder(t, secret.valeurs_secretes(args.root)))
        err("deploy_core : erreur interne — %s" % cacher("%s: %s" % (type(e).__name__, e)))
        return 2


if __name__ == "__main__":
    # Lancé par `python -m`, ce fichier est le module `__main__` ;
    # `hebergeur_core`, qui l'importe sous son nom, en charge une AUTRE copie,
    # avec une autre classe `Refus`. La commande passe par la copie importée :
    # un refus levé là-bas (une autorisation expirée) est rattrapé ici.
    from . import deploy_core as _importe
    sys.exit(_importe.main())
