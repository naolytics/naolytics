"""Un secret posé sans passer par la conversation — le châssis (MANAGED par doctrine-core).

La ligne de commande, ses règles et ses sorties : `USAGE` et `EPILOG`.

Le trou que ce module bouche : pendant l'installation, l'agent a besoin
d'URL de base de données, de mots de passe, de jetons — et tout ce qui
passe par la conversation ou par la sortie d'un outil est recopié dans des
journaux que personne ne relit. La règle est donc mécanique : la valeur va
du CLIENT au `.env` (git-ignoré, droits 0600) sans jamais passer par
l'agent, et les outils ne rendent que des NOMS et des états — jamais la
valeur, pas même tronquée.

Le chemin ordinaire, celui de l'installation, demande le moins de console
possible au client :

- `preparer --outil NOM --nature …` (répétable) : l'agent nomme chaque
  outil du système d'information et sa façon d'y accéder ; ses variables
  s'écrivent, étiquetées et sans valeur, dans `.env.example` (la liste
  versionnée), puis chaque nom que `.env.example` déclare et que `.env`
  n'a pas encore y est posé VIDE (`config.ecrire_env`). Aucun catalogue de
  logiciels ici : une convention de noms par nature d'accès
  (`<OUTIL>_URL`, `<OUTIL>_TOKEN`, `<OUTIL>_EMAIL` et `<OUTIL>_PASSWORD`,
  `<OUTIL>_DOSSIER`, `<OUTIL>_ACCES`) ;
- `ouvrir` : complète `.env` de même, puis l'ouvre dans l'éditeur de texte
  du système (l'ouvreur est injectable) ; le client colle chaque valeur
  après le `=` et enregistre. La sortie ne nomme que les variables encore
  vides ;
- `liste` : relit sans rien montrer — « posé », « vide », « absent », et
  « à revoir » quand la ligne trahit une valeur abîmée par un éditeur
  (guillemets typographiques, espace insécable, `#` non cité, valeur
  d'exemple restée…), avec la raison, jamais la valeur ; une variable
  obsolète (`OBSOLETES`) se dit « à retirer » (`obsolete` en `--json`),
  jamais « à revoir ». Elle remet aussi `.env` en 0600 si un éditeur a
  élargi ses droits (`droits_resserres` en `--json` : les droits
  trouvés) ;
- `generer NOM` : un secret tiré au hasard (`secrets.token_urlsafe`) que
  personne n'a à connaître — la clé qui signe les jetons du MCP —, écrit
  dans `.env`, jamais affiché.

`poser` reste pour qui préfère la saisie masquée, ou un poste sans écran.
Son refus hors d'un terminal (`EPILOG`) est le seul comportement sûr :
`getpass` sans terminal lirait l'entrée standard en clair, et un agent qui
y pousserait la valeur l'aurait déjà dans sa conversation.

`etiquettes` lit les étiquettes de `.env.example` (`# [secret|config]
{worker|web|les deux|poste}`) pour les outils voisins — la vérification de
production et le déploiement : un seul parseur de la liste.

Le test suit l'écriture — le geste du client est de poser, et un poste
hors des sources de confiance du cluster ne doit pas l'empêcher de poser
une valeur juste :

- `mysql` (défaut quand la valeur commence par `mysql`) : une connexion
  par `db_core.open_conn` et `SELECT 1`. pymysql absent de l'interpréteur
  → « posé, connexion non testée » : le poste n'a pas encore son `.venv` ;
- `http` : l'adresse répond (HEAD, puis GET si HEAD est refusé), sans
  suivre de redirection ; seuls le schéma et l'hôte sont affichés, le
  chemin pouvant porter un jeton ;
- `aucun` (défaut sinon).

Ce module prête aussi aux outils voisins (`verifier`, `base_core`) ce qui
touche aux secrets : `valeur` (l'environnement, puis `.env`),
`caviarder`, qui retire d'un texte tout ce qui ressemble à un secret avant
qu'il ne soit imprimé — la clé de licence comprise : versionnée dans
`.doctrine-licence`, elle reste l'identifiant de l'instance auprès du
control plane —, et `commande`, la ligne à donner au client.

Stdlib uniquement à l'import (pymysql n'est chargé que par
`db_core.open_conn`), Python 3.9.
"""
import argparse
import getpass
import json
import os
import re
import secrets
import shlex
import shutil
import stat
import subprocess
import sys
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import unquote, urlsplit

from . import cli_core, db_core
from .sync import config as _config

USAGE = """\
Les secrets de l'instance, enregistrés dans .env sans passer par la
conversation.

  python3 -m core.secret preparer [--outil NOM [--nature base|api|identifiants|fichiers|autre]]… [--json]
  python3 -m core.secret ouvrir
  python3 -m core.secret liste [--json]
  python3 -m core.secret generer NOM [--longueur N] [--remplacer]
  .venv/bin/python -m core.secret poser NOM [--test mysql|http|aucun]
  .venv/bin/python -m core.secret tester NOM [--test mysql|http|aucun]
  options : [--root DIR]
"""

EPILOG = """\
poser demande la valeur sans l'afficher : hors d'un terminal, il refuse et
affiche la commande que le client tape lui-même. generer ne remplace une
valeur existante qu'avec --remplacer ; lancé par un agent, ce remplacement est
refusé : c'est au client de le faire, dans son terminal.

Sorties : 0 fait · 1 refus (pas de terminal, nom invalide, valeur vide,
connexion refusée — la valeur est alors enregistrée —, une ligne « à revoir »,
aucun éditeur sur ce poste) · 2 erreur interne.
"""

# Un nom de variable : des capitales, chiffres et _, 64 signes au plus. `\Z`
# et non `$`, qui laisse passer un « \n » final : le nom revient tel quel
# dans la commande à copier et dans `.env`, qu'il couperait en deux.
NOM_RX = re.compile(r"^[A-Z][A-Z0-9_]{0,63}\Z")
TESTS = ("mysql", "http", "aucun")
USER_AGENT = "doctrine-secret"
TIMEOUT_S = 15
EXEMPLE = ".env.example"
# Les variables que plus rien ne lit (les comptes sont la seule porte) : la
# Basic provisoire, l'interrupteur des comptes, les badges du MCP. `liste`
# les dit à retirer ; `completer_env` ne les repose jamais, même quand un
# ancien `.env.example` les déclare encore.
OBSOLETES = ("BI_AUTH_USER", "BI_AUTH_PASS", "DOCTRINE_COMPTES", "MCP_TOKENS")
OBSOLETE_RAISON = ("inutile depuis la 0.49.4 (le cockpit ne s'ouvre plus qu'avec un compte) : à "
                   "retirer")
# Les venvs d'une instance, dans l'ordre où on les cherche : `.venv` depuis
# l'installation par invitation, `venv` dans une instance plus ancienne.
VENVS = (".venv", "venv")
_LOCAUX = ("127.0.0.1", "localhost", "::1")

# Les noms de variables dont la valeur est un secret, pour `valeurs_secretes`
# — un mot entier du nom (`DB_PWD`, pas `ORACLE_HOME`) ; `PWD` seul est le
# répertoire courant du shell.
_NOM_SECRET = re.compile(r"(?:^|_)(?:TOKEN|JETON|PASS|PASSWD|PASSWORD|PWD|MDP|SECRET|KEY|CLE|URL|"
                         r"DSN|ACCES)(?:_|$)", re.I)
_NOMS_PUBLICS = {"PWD", "OLDPWD"}
# Une valeur plus courte ne se caviarde pas : `ok`, `1`, `main` seraient
# remplacés partout dans le texte, et le texte deviendrait illisible. Sauf
# une valeur DÉCLARÉE `[secret]` dans `.env.example` (un code d'accès, un
# PIN) : dès `_DECLARE_MIN` signes, caviardée comme un mot entier
# (`caviarder`), jamais au milieu d'un autre nombre.
_SECRET_MIN = 6
_DECLARE_MIN = 4
_JETON_MIN = 16
_URL_CREDS = re.compile(r"(?P<debut>\b[A-Za-z][A-Za-z0-9+.-]*://[^\s:/@'\"]*):[^\s'\"]*@")
_JETON_LICENCE = re.compile(r"\bdc1\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
# Les jetons d'un compte que le core émet (`gate.checks.JETONS_DU_CORE`) : la
# clé d'API, la session, le refresh OAuth (`dj1.`), le code d'activation
# (`dl1.`). Le harnais les juge à leur longueur exacte ; ici, la forme
# suffit — huit signes au moins, pour qu'un jeton tronqué reste caviardé.
_JETON_COMPTE = re.compile(r"(?<![A-Za-z0-9_-])(d[jl]1)\.[A-Za-z0-9_-]{8,}")
# Un JWT : trois segments base64url, l'en-tête JSON en tête (`eyJ…`) — la clé
# de licence (versionnée, mais l'identifiant de l'instance auprès du control
# plane), un jeton OAuth du MCP. Un `dc1.` n'a que deux segments après
# `eyJ` : il se caviarde avant, sous sa propre forme.
_JWT = re.compile(r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]*\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
_BEARER = re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+")
# Les jetons de l'hébergeur du squelette : `dop_v1_…` (collé par la
# personne), `doo_v1_…` et `dor_v1_…` (l'accès et le renouvellement d'une
# autorisation accordée dans le navigateur, `hebergeur_core`). Le préfixe
# reste lisible, le reste jamais.
_JETON_HEBERGEUR = re.compile(r"(?<![A-Za-z0-9_-])(do[opr]_v1)_[A-Za-z0-9]{16,}")

# Les erreurs MySQL qu'un client rencontre en posant une URL, et le geste
# qui les corrige. Le reste se dit avec le message du serveur, caviardé.
# base_core touche une base : sous le venv, son plan d'abord (sans --oui).
_ERREURS_MYSQL = {
    1044: ("accès refusé à la base de l'URL",
           "retire la base du chemin de l'URL, ou donne ses droits à l'utilisateur SQL "
           "(le plan d'abord, sans --oui : .venv/bin/python -m core.base_core utilisateur …)"),
    1045: ("utilisateur ou mot de passe refusé",
           "vérifie la valeur et relance la saisie"),
    1049: ("la base nommée dans l'URL n'existe pas",
           "corrige le chemin de l'URL, ou crée la base (le plan d'abord, sans --oui : "
           ".venv/bin/python -m core.base_core schemas …)"),
    2003: ("hôte injoignable",
           "vérifie l'hôte et le port ; sur une base managée, ajoute ce poste aux sources de "
           "confiance du cluster (.venv/bin/python -m core.hebergeur_core pare_feu en affiche le "
           "plan)"),
    2005: ("hôte inconnu", "vérifie l'hôte de l'URL"),
    2013: ("connexion perdue pendant l'ouverture",
           "ce poste est-il dans les sources de confiance du cluster ? (.venv/bin/python -m "
           "core.hebergeur_core pare_feu le dit)"),
    3159: ("le serveur exige une connexion chiffrée", "ajoute ?ssl-mode=REQUIRED à l'URL"),
}


# ── ce que les voisins empruntent ───────────────────────────────────────────

def racine(root=None):
    """La racine de l'instance : `root` s'il est donné, sinon celle que
    `config.racine` reconnaît (le dossier qui porte `.doctrine.json`)."""
    return Path(root if root is not None else _config.racine()).resolve()


def valeur(nom, root=None):
    """(valeur, source) — l'environnement du processus d'abord, puis le
    `.env` de la racine ; (None, None) si la variable est absente ou vide.
    L'ordre est celui de `config.charger_env` (`setdefault`) : un outil
    teste ce que les autres outils liront."""
    v = (os.environ.get(nom) or "").strip()
    if v:
        return v, "environnement"
    v = (_config.lire_env(racine(root)).get(nom) or "").strip()
    if v:
        return v, ".env"
    return None, None


def _nom_secret(nom):
    return nom.upper() not in _NOMS_PUBLICS and bool(_NOM_SECRET.search(nom))


def _secrete(nom, v):
    """Vrai si une valeur du `.env` est à cacher : son NOM dit un secret, ou
    elle en a la forme — une URL (qui porte souvent son mot de passe), une
    chaîne longue sans blanc (un jeton au nom inattendu). `BI_META_DB=
    etl_meta` ne l'est pas : caviarder un nom de schéma rendrait la sortie
    illisible sans rien protéger."""
    if not v or len(v) < _SECRET_MIN:
        return False
    return bool(_nom_secret(nom) or "://" in v
                or (len(v) >= _JETON_MIN and not any(c.isspace() for c in v)))


def valeurs_secretes(root=None):
    """Les valeurs à ne jamais imprimer, du `.env` et de l'environnement du
    processus — et, pour chaque URL, son mot de passe seul (un message
    d'erreur peut le citer hors de l'URL) —, et la clé de licence de
    `.doctrine-licence`. Les plus longues d'abord. Un nom que
    `.env.example` étiquette `[secret]` l'est quel que soit son nom ou sa
    forme (`<OUTIL>_ACCES` d'un `preparer --nature autre`, un code court dès
    4 signes) : l'étiquette est la déclaration, le nom n'est qu'un indice.
    Jamais d'exception : un fichier illisible ne désarme pas le caviardage,
    il en retire seulement une valeur."""
    vals = set()
    # La clé de licence est VERSIONNÉE — elle n'est pas un secret de
    # l'entreprise —, mais elle est l'identifiant de l'instance auprès du
    # control plane : elle ne s'imprime pas plus qu'un mot de passe. Sa
    # valeur exacte ici, sa forme (`eyJ…`) dans `caviarder` en second filet.
    try:
        cle = (_config.lire_cle_fichier(racine(root)) or "").strip()
    except Exception:  # noqa: BLE001 — racine introuvable, fichier illisible
        cle = ""
    if len(cle) >= _SECRET_MIN:
        vals.add(cle)
    try:
        env = _config.lire_env(racine(root))
    except Exception:  # noqa: BLE001 — un .env illisible ne doit pas désarmer le caviardage
        env = {}
    try:
        declares = {n for n, e in etiquettes(root).items() if e.get("nature") == "secret"}
    except Exception:  # noqa: BLE001 — un .env.example illisible : les indices seuls
        declares = set()
    for k, v in env.items():
        if _secrete(k, v) or (k in declares and v and len(v) >= _DECLARE_MIN):
            vals.add(v)
    # L'environnement du processus porte aussi des chemins, un PATH, des
    # réglages : seuls le NOM, ou une URL qui porte un mot de passe, y
    # désignent un secret.
    for k, v in os.environ.items():
        if v and len(v) >= _SECRET_MIN and (_nom_secret(k) or mdp_de_url(v)):
            vals.add(v)
    for v in list(vals):
        if "://" in v:
            vals.update(m for m in mdp_de_url(v) if len(m) >= 4)
    return sorted(vals, key=len, reverse=True)


def mdp_de_url(v):
    """Le mot de passe d'une URL, tel qu'écrit et décodé — ce qu'un message
    d'erreur peut citer hors de l'URL. [] sans mot de passe."""
    try:
        mdp = urlsplit(str(v or "")).password
    except ValueError:
        return []
    return sorted({m for m in (mdp, unquote(mdp or "")) if m}) if mdp else []


def caviarder(texte, valeurs=()):
    """Le texte sans secret : chaque valeur connue remplacée par `***`, puis
    ce qui en a la FORME même quand on ne la connaît pas — le mot de passe
    d'une URL (`mysql://<utilisateur>:***@…`), un ancien jeton de licence
    `dc1.…`, un jeton de compte `dj1.…` ou un code d'activation `dl1.…`,
    un en-tête `Bearer`/`Basic`, un JWT `eyJ…` (la clé de licence, un
    jeton OAuth du MCP : `eyJ***`), un jeton de l'hébergeur
    (`dop_v1_***`, `doo_v1_***`, `dor_v1_***`). Appliqué à tout ce qu'un
    outil imprime et qui vient d'ailleurs (sortie d'un sous-processus,
    message d'erreur).
    Une valeur courte (moins de `_SECRET_MIN` signes : un code déclaré
    `[secret]`) se remplace comme un mot entier — « 4821 » caviardé ne
    mange pas « 248213 » ni une date."""
    s = str(texte or "")
    # Les plus longues d'abord : une URL avant le mot de passe qu'elle contient.
    for v in sorted({str(v) for v in valeurs if v}, key=len, reverse=True):
        if len(v) >= _SECRET_MIN:
            s = s.replace(v, "***")
        elif len(v) >= _DECLARE_MIN:
            s = re.sub(r"(?<![0-9A-Za-z])%s(?![0-9A-Za-z])" % re.escape(v), "***", s)
    s = _URL_CREDS.sub(lambda m: m.group("debut") + ":***@", s)
    s = _JETON_LICENCE.sub("dc1.***", s)
    s = _JETON_COMPTE.sub(lambda m: m.group(1) + ".***", s)
    s = _BEARER.sub(lambda m: m.group(1) + " ***", s)
    s = _JWT.sub("eyJ***", s)
    s = _JETON_HEBERGEUR.sub(lambda m: m.group(1) + "_***", s)
    return s


def test_par_defaut(v):
    """`mysql` pour une URL MySQL, `aucun` sinon."""
    return "mysql" if str(v or "").strip().lower().startswith("mysql") else "aucun"


def _code_mysql(e):
    args = getattr(e, "args", ())
    return args[0] if args and isinstance(args[0], int) else None


def _pymysql_absent(e):
    return isinstance(e, ImportError) and (getattr(e, "name", "") or "").startswith("pymysql")


def qui_mysql(cfg):
    """`utilisateur@hôte:port/base` — ce qu'une URL désigne, sans son mot de passe."""
    return "%s@%s:%s/%s" % (cfg.get("user") or "?", cfg.get("host") or "?",
                            cfg.get("port") or "?", cfg.get("database") or "")


def raison_mysql(e, valeurs=()):
    """(raison, à faire) pour une exception de connexion MySQL — caviardées."""
    code = _code_mysql(e)
    if code in _ERREURS_MYSQL:
        raison, a_faire = _ERREURS_MYSQL[code]
        return "%s (%s)" % (raison, code), a_faire
    msg = e.args[1] if code is not None and len(getattr(e, "args", ())) > 1 else e
    return (caviarder("%s: %s" % (type(e).__name__, msg), valeurs),
            "vérifie la valeur, l'hôte et les sources de confiance du cluster")


def tester_mysql(v):
    """Une connexion et `SELECT 1` → `{"etat": "ok"|"echec"|"non_teste",
    "detail", "a_faire"}`. Jamais d'exception, jamais la valeur."""
    secrets_ = [v] + mdp_de_url(v)
    try:
        cfg = db_core.parse_any_url(v)
    except Exception:  # noqa: BLE001 — urlparse lève sur un port non numérique
        return {"etat": "echec", "detail": "URL MySQL illisible",
                "a_faire": "la forme attendue : mysql://<utilisateur>:<mot-de-passe>@<hote>:<port>/"
                           "?ssl-mode=REQUIRED"}
    if not cfg.get("host"):
        return {"etat": "echec", "detail": "URL MySQL sans hôte",
                "a_faire": "la forme attendue : mysql://<utilisateur>:<mot-de-passe>@<hote>:<port>/"
                           "?ssl-mode=REQUIRED"}
    qui = qui_mysql(cfg)
    try:
        conn = db_core.open_conn(cfg)
        try:
            cur = conn.cursor()
            try:
                cur.execute("SELECT 1")
                cur.fetchall()
            finally:
                cur.close()
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — tout échec de connexion se dit, sans trace
        if _pymysql_absent(e):
            return {"etat": "non_teste",
                    "detail": "connexion non testée : pymysql absent de cet interpréteur (%s)"
                              % qui,
                    "a_faire": "lance-le avec .venv/bin/python (python3 -m "
                               "core.installation_core environnement le crée)"}
        raison, a_faire = raison_mysql(e, secrets_)
        return {"etat": "echec", "detail": "connexion refusée (%s) : %s" % (qui, raison),
                "a_faire": a_faire}
    detail = "connexion vérifiée (%s)" % qui
    if not cfg.get("ssl_mode") and (cfg.get("host") or "") not in _LOCAUX:
        detail += " — sans ssl-mode : la connexion n'est pas chiffrée"
    return {"etat": "ok", "detail": detail, "a_faire": None}




class _SansRedirection(urllib.request.HTTPRedirectHandler):
    """Une 3xx est une réponse, pas une invitation : le test dit que
    l'adresse répond, il ne va pas voir ailleurs."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OUVREUR = urllib.request.build_opener(_SansRedirection())


def tester_http(v):
    """L'adresse répond → ok (tout statut sous 500, une 401 comprise : le
    serveur est là, le secret n'est pas jugé). Seuls le schéma et l'hôte
    s'affichent : le chemin d'un webhook porte souvent son jeton."""
    try:
        u = urlsplit(v)
        port = u.port
    except ValueError:
        return {"etat": "echec", "detail": "adresse illisible", "a_faire": "vérifie la valeur"}
    if u.scheme not in ("http", "https") or not u.hostname:
        return {"etat": "echec", "detail": "ce n'est pas une adresse http(s)",
                "a_faire": "--test aucun si la valeur n'est pas une adresse"}
    hote = u.hostname
    affiche = "%s://%s%s" % (u.scheme, hote, ":%d" % port if port else "")
    if u.scheme == "http" and hote not in _LOCAUX:
        return {"etat": "non_teste",
                "detail": "adresse en clair (%s) : non testée, le secret partirait en clair"
                          % affiche,
                "a_faire": "une adresse https://"}
    # L'identifiant éventuel de l'URL n'est pas envoyé : on teste l'hôte.
    netloc = hote if ":" not in hote else "[%s]" % hote
    if port:
        netloc += ":%d" % port
    cible = "%s://%s%s%s" % (u.scheme, netloc, u.path or "/", "?" + u.query if u.query else "")
    code = None
    for methode in ("HEAD", "GET"):
        req = urllib.request.Request(cible, method=methode, headers={"User-Agent": USER_AGENT})
        try:
            with _OUVREUR.open(req, timeout=TIMEOUT_S) as r:
                code = r.status
        except urllib.error.HTTPError as e:
            code = e.code
            e.close()
        except Exception as e:  # noqa: BLE001 — DNS, TLS, délai : l'adresse ne répond pas
            return {"etat": "echec",
                    "detail": "%s injoignable (%s)" % (affiche, caviarder(
                        getattr(e, "reason", None) or type(e).__name__, [v])),
                    "a_faire": "vérifie l'adresse et le réseau du poste"}
        if code not in (405, 501):
            break
    if code is not None and code < 500:
        return {"etat": "ok", "detail": "l'adresse répond (%s, HTTP %s)" % (affiche, code),
                "a_faire": None}
    return {"etat": "echec", "detail": "%s répond HTTP %s" % (affiche, code),
            "a_faire": "le service est en erreur : réessaie plus tard, ou vérifie l'adresse"}


def tester(v, test=None):
    """Le test demandé (ou celui par défaut) → `{"etat", "detail", "a_faire"}`."""
    test = test or test_par_defaut(v)
    if test == "mysql":
        return tester_mysql(v)
    if test == "http":
        return tester_http(v)
    return {"etat": "non_teste", "detail": "aucun test demandé", "a_faire": None}


# ── les commandes ───────────────────────────────────────────────────────────

def _terminal():
    """Vrai si l'entrée standard est un terminal — celui du client."""
    try:
        return bool(sys.stdin and sys.stdin.isatty())
    except Exception:  # noqa: BLE001 — entrée fermée, objet sans isatty
        return False


# Les variables qui trahissent un agent (ou une CI) dans l'environnement d'une
# commande : (nom, préfixe exigé de la valeur, ou None — toute valeur non vide).
# Un terminal ne suffit pas à dire « une personne » : un agent qui lance une
# commande dans un pseudo-terminal, ou le terminal intégré à son application,
# en a un — et il RELIT ce qui s'y imprime. Les six premières se voient dans
# l'environnement réel d'un agent ; les suivantes sont celles que d'autres
# agents en ligne de commande posent. `__CFBundleIdentifier` désigne
# l'application qui a ouvert le shell (macOS) : seule celle d'un agent compte.
# La liste n'est pas exhaustive : c'est une garde de plus, pas une preuve.
AGENTS = (("CLAUDECODE", None), ("CLAUDE_CODE_ENTRYPOINT", None),
          ("CLAUDE_CODE_SESSION_ID", None), ("CLAUDE_AGENT_SDK_VERSION", None),
          ("AI_AGENT", None), ("__CFBundleIdentifier", "com.anthropic."),
          ("CODEX_SANDBOX", None), ("CODEX_SANDBOX_NETWORK_DISABLED", None),
          ("CODEX_THREAD_ID", None), ("GEMINI_CLI", None), ("CURSOR_AGENT", None),
          ("CI", None))
# Une CI se dit `CI=true` ; `CI=false` (ou 0, non) la nie.
_NEGATIONS = ("0", "false", "non", "no")


def sous_agent(environ=None):
    """Le NOM de la variable qui trahit un agent (ou une CI) dans cet
    environnement, sinon "". Jamais sa valeur : elle peut porter un
    identifiant de session. La règle de qui l'appelle : sous un agent, il
    n'imprime pas un secret dans une sortie que l'agent relit, ou refuse un
    geste qui revient à une personne — chaque appelant dit les siens. La
    saisie masquée (`poser`) n'imprime rien : elle n'en dépend pas."""
    env = os.environ if environ is None else environ
    for nom, prefixe in AGENTS:
        v = str(env.get(nom) or "").strip()
        if not v or (nom == "CI" and v.lower() in _NEGATIONS):
            continue
        if prefixe is None or v.startswith(prefixe):
            return nom
    return ""


def commande(nom, test=None, root=None):
    """La commande exacte que le client tape dans son terminal, où qu'il
    l'ouvre. Un terminal neuf démarre dans le dossier personnel, et
    `-m core.secret` ne se trouve que depuis la racine de l'instance : la
    ligne commence donc par le `cd` vers la racine (`root`, sinon celle que
    `racine` reconnaît), échappée pour le shell — un chemin peut porter une
    espace. L'interpréteur est celui du venv de l'instance quand il existe
    (`VENVS`) : le seul qui ait pymysql, donc le seul qui VÉRIFIE une
    connexion MySQL ; `python3` sinon — le poste n'a pas encore de venv, la
    valeur se pose sans être testée. `nom` est déjà validé (`NOM_RX`) par
    l'appelant, `test` est l'un de `TESTS`."""
    try:
        r = racine(root)
    except OSError:  # le répertoire courant a disparu : la ligne sans `cd`
        r = None
    venvs = [v for v in VENVS if r is not None and (r / v / "bin" / "python").exists()]
    out = "%s -m core.secret poser %s" % ("%s/bin/python" % venvs[0] if venvs else "python3",
                                          nom)
    if test:
        out += " --test %s" % test
    return "cd %s && %s" % (shlex.quote(str(r)), out) if r is not None else out


def ignore_par_git(root, chemin):
    """Faux si `chemin` n'est PAS ignoré par git dans ce dépôt (un
    `git add -A` l'embarquerait) ; vrai sinon, ou hors git."""
    if not (Path(root) / ".git").exists():
        return True
    try:
        p = subprocess.run(["git", "check-ignore", "-q", chemin], cwd=str(root),
                           capture_output=True, text=True, timeout=30)
    except Exception:  # noqa: BLE001 — git absent : rien à dire
        return True
    return p.returncode == 0


def _env_ignore(root):
    """Faux si `.env` n'est PAS ignoré par git dans ce dépôt."""
    return ignore_par_git(root, _config.ENV_FICHIER)


def poser(nom, test=None, root=None, log=print, err=None):
    """La saisie, l'écriture, le test. Rend le code de sortie."""
    err = err or (lambda m: print(m, file=sys.stderr))
    if not NOM_RX.match(nom or ""):
        err("✗ nom invalide : %r — à faire : des capitales, chiffres et _ "
            "(ex. BI_DB_STANDARD)" % (nom,))
        return 1
    if not _terminal():
        err("✗ %s n'est pas enregistré : la saisie se fait dans le terminal du client, car la "
            "valeur ne passe jamais par la conversation.\n  à lancer par le client dans son "
            "terminal : %s"
            % (nom, commande(nom, test, root)))
        return 1
    root = racine(root)
    try:
        v = getpass.getpass("%s (rien ne s'affiche pendant la saisie ; colle la valeur, puis "
                            "Entrée) : " % nom)
    except (KeyboardInterrupt, EOFError):
        err("\n✗ saisie interrompue : rien n'a été enregistré")
        return 1
    v = (v or "").strip()
    if not v:
        err("✗ valeur vide : rien n'a été enregistré — à faire : relance et colle la valeur")
        return 1
    try:
        _config.ecrire_env(root, nom, v)
    except ValueError as e:
        err("✗ %s n'est pas enregistré : %s — à faire : une valeur sur une seule ligne"
            % (nom, caviarder(e, [v])))
        return 1
    res = tester(v, test)
    fichier = _config.ENV_FICHIER
    if res["etat"] == "ok":
        log("✓ %s enregistré dans %s ; %s" % (nom, fichier, res["detail"]))
    elif res["etat"] == "non_teste":
        log("✓ %s enregistré dans %s ; %s%s" % (nom, fichier, res["detail"],
                                          " — à faire : %s" % res["a_faire"]
                                          if res["a_faire"] else ""))
    else:
        log("✗ %s enregistré dans %s, mais %s — à faire : %s, puis relance : %s"
            % (nom, fichier, res["detail"], res["a_faire"], commande(nom, test, root)))
    if not _env_ignore(root):
        log("⚠ %s n'est pas ignoré par git — à faire : ajoute la ligne « .env » à "
            ".gitignore avant tout commit" % fichier)
    return 1 if res["etat"] == "echec" else 0


# ── la liste : `.env.example`, ses noms et leurs étiquettes ─────────────────
#
# `.env.example` est LA liste versionnée des variables, sans valeur. Sa
# grammaire, par blocs séparés d'une ligne vide : des lignes `#`, puis une ou
# plusieurs lignes `NOM=`. Une ligne `# [secret|config] {composant}` étiquette
# les noms qui la suivent dans le bloc, jusqu'à l'étiquette suivante ; une
# ligne `# ── Titre ──` ouvre une section. Ce parseur est le seul : la liste
# (`liste`), la préparation du `.env`, la vérification de production et le
# déploiement le partagent (`etiquettes`).

_ETIQUETTE = re.compile(r"^\s*#\s*\[(secret|config)\]\s*\{([^}]*)\}")
_SECTION = re.compile(r"^\s*#\s*──\s*(.*?)\s*─*\s*$")
COMPOSANTS = ("worker", "web", "les deux", "poste")


def _composant(brut):
    """`{worker}`, `{web}`, `{les deux}`, `{poste}` — et `{web, worker}`, qui
    dit « les deux ». Un composant inconnu : None — on ne devine pas où une
    variable se déploie."""
    mots = " ".join(str(brut or "").lower().replace(",", " ").split())
    if mots in COMPOSANTS:
        return mots
    if set(mots.split()) == {"web", "worker"}:
        return "les deux"
    return None


def _modele(root=None):
    """[{"nom", "nature", "ou", "section", "facultative"}] — chaque nom que
    `.env.example` déclare (lignes `NOM=…` hors commentaires), une fois, dans
    son ordre ; `nature`/`ou` : son étiquette (None sans étiquette lisible) ;
    `section` : le titre de la dernière ligne `# ── … ──` au-dessus ;
    `facultative` : le commentaire de son étiquette dit « facultative » (une
    variable qui peut rester vide, que ni la vérification de production ni
    l'assistant de déploiement n'attendent). [] sans fichier. Le modèle ne
    porte aucune valeur à lire : aucune n'en sort."""
    try:
        texte = (racine(root) / EXEMPLE).read_text(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 — absent ou illisible : rien de déclaré
        return []
    out, vus, section, etiquette, bloc = [], set(), None, None, ""
    for ligne in texte.lstrip("\ufeff").splitlines():
        if not ligne.strip():
            etiquette, bloc = None, ""             # un bloc finit à la ligne vide
            continue
        if ligne.lstrip().startswith("#"):
            s = _SECTION.match(ligne)
            if s:
                section, etiquette, bloc = s.group(1), None, ""
                continue
            e = _ETIQUETTE.match(ligne)
            if e:
                etiquette, bloc = (e.group(1), _composant(e.group(2))), ligne
            elif etiquette:
                bloc += "\n" + ligne
            continue
        m = _config._LIGNE_ENV.match(ligne)
        if m and m.group(2) not in vus:
            vus.add(m.group(2))
            out.append({"nom": m.group(2), "nature": etiquette[0] if etiquette else None,
                        "ou": etiquette[1] if etiquette else None, "section": section,
                        "facultative": bool(etiquette) and "facultati" in bloc.lower()})
    return out


def declarees(root=None):
    """Les NOMS que `.env.example` déclare, dans son ordre — [] sans
    fichier."""
    return [d["nom"] for d in _modele(root)]


def etiquettes(root=None):
    """`{NOM: {"nature": "secret"|"config", "ou": "worker"|"web"|"les deux"|
    "poste"}}` — les noms ÉTIQUETÉS de `.env.example`. Un nom sans étiquette
    lisible n'y est pas : rien ne se déploie, ni ne se chiffre, sur une
    supposition. `{poste}` ne quitte jamais le poste."""
    return {d["nom"]: {"nature": d["nature"], "ou": d["ou"]}
            for d in _modele(root) if d["nature"] and d["ou"]}


def facultatives(root=None):
    """Les noms ÉTIQUETÉS de `.env.example` que le commentaire de leur
    étiquette dit « facultative » (`DB_SSL_CA_PEM`), dans l'ordre : vides sur
    le poste, ni la vérification de production ni l'assistant de déploiement
    ne les attendent. Le même parseur que `etiquettes`."""
    return [d["nom"] for d in _modele(root) if d["nature"] and d["ou"] and d["facultative"]]


# ── les lignes du .env, jugées sans être montrées ───────────────────────────

# Ce qu'un éditeur de texte riche substitue à la frappe (TextEdit le fait par
# défaut) ou colle sans le montrer : la valeur relue n'est plus celle de
# l'outil, et rien ne le dit avant la première connexion refusée.
_TYPOGRAPHIQUES = "\u2018\u2019\u201a\u201b\u201c\u201d\u201e\u00ab\u00bb"
_INSECABLES = "\u00a0\u202f\u2007"
_INVISIBLES = "\u200b\u200c\u200d\u2060\ufeff\u200e\u200f"
_EXEMPLE_RX = re.compile(r"^<[^>]*>$")
DROITS = 0o600


def _lignes_env(root):
    """[(nom, brut)] des affectations du `.env`, dans l'ordre, doublons
    compris — `brut` est ce qui suit le `=`. Lu ici, jamais imprimé : ce
    sont les raisons qui sortent, pas les valeurs."""
    try:
        texte = _config._fichier_env(root).read_text(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 — absent ou illisible : rien à juger
        return []
    out = []
    for ligne in texte.lstrip("\ufeff").splitlines():
        if not ligne.strip() or ligne.lstrip().startswith("#"):
            continue
        m = _config._LIGNE_ENV.match(ligne)
        if m:
            out.append((m.group(2), m.group(3)))
    return out


def a_revoir(brut):
    """La raison pour laquelle une valeur du `.env`, telle qu'écrite, ne se
    relira pas comme le client l'a collée — ou None. La raison ne cite
    jamais la valeur."""
    s = (brut or "").strip()
    if not s:
        return None
    if any(c in s for c in _TYPOGRAPHIQUES):
        return ("guillemets typographiques (un éditeur les a substitués) : retape-les au "
                "clavier, ou retire-les")
    if any(c in s for c in _INSECABLES):
        return ("espace insécable dans la valeur : remplace-la par une espace ordinaire, ou "
                "retire-la")
    if any(c in s for c in _INVISIBLES):
        return "caractère invisible collé avec la valeur : efface la ligne et colle-la à nouveau"
    if s[0] in "'\"" and s.find(s[0], 1) == -1:
        return "guillemet ouvert jamais fermé : ferme-le en fin de valeur"
    if _EXEMPLE_RX.match(_config._valeur_env(s)):
        return "valeur d'exemple <…> restée : colle la vraie valeur à sa place"
    if s[0] not in "'\"":
        if re.search(r"\s#", s):
            return ("la suite après « # » est lue comme un commentaire : mets la valeur entre "
                    "apostrophes ('…')")
        if re.search(r"\s", s):
            return "une espace dans une valeur sans apostrophes : mets-la entre apostrophes ('…')"
    return None


def _resserrer(root):
    """Remet `.env` en 0600 si ses droits se sont élargis — un éditeur qui
    enregistre en recréant le fichier lui donne les droits par défaut du
    poste, lisibles des autres comptes. Rend les droits trouvés (0o644…)
    quand il a fallu les resserrer, None sinon."""
    try:
        f = _config._fichier_env(root).resolve()
        mode = stat.S_IMODE(f.stat().st_mode)
        if mode & 0o077:
            os.chmod(str(f), DROITS)
            return mode
    except Exception:  # noqa: BLE001 — absent, système sans droits POSIX : rien à resserrer
        pass
    return None


def _sans_affectation(root):
    """Les numéros des lignes du `.env` qui ne sont ni vides, ni un
    commentaire, ni une affectation `NOM=…` — le plus souvent une valeur
    collée seule sur sa ligne (un jeton `sk_…`, un hexadécimal) : rien ne
    la lit, et elle reste dans le fichier. Lues ici, jamais imprimées."""
    try:
        texte = _config._fichier_env(root).read_text(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 — absent ou illisible
        return []
    return [i for i, ligne in enumerate(texte.lstrip("﻿").splitlines(), 1)
            if ligne.strip() and not ligne.lstrip().startswith("#")
            and not _config._LIGNE_ENV.match(ligne)]


# Ce que `liste` dit d'une ligne qu'il désigne par son numéro : une valeur
# collée seule sur sa ligne ne se recopie JAMAIS — c'est peut-être un secret.
_COLLEE_SEULE = ("une valeur collée seule sur sa ligne ? colle-la après le = de sa variable, "
                 "puis efface cette ligne")


def _numero_de(root, nom):
    """Le numéro de la ligne du `.env` qui affecte `nom` (la dernière : celle
    qui gagne), ou None."""
    try:
        texte = _config._fichier_env(root).read_text(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 — absent ou illisible
        return None
    n = None
    for i, ligne in enumerate(texte.lstrip("\ufeff").splitlines(), 1):
        if ligne.lstrip().startswith("#"):
            continue
        m = _config._LIGNE_ENV.match(ligne)
        if m and m.group(2) == nom:
            n = i
    return n


def liste(root=None):
    """Les NOMS et leur état — jamais les valeurs : ceux du `.env`, « posé »,
    puis ceux que `.env.example` déclare sans qu'il leur donne de valeur,
    « absent » — une ligne vide d'un nom déclaré compte comme absente :
    `charger_env` la saute aussi (une variable obsolète sans valeur se dit
    « vide »).
    C'est ce qui dit, sur un nouveau poste, ce qui reste à recopier ;
    l'agent confronte ces absences à ce que le travail demande ici.

    « à revoir », avec sa `raison` : la ligne trahit une valeur abîmée
    (`a_revoir`), ou un nom posé deux fois (la dernière ligne gagne, la
    première trompe qui la corrige). Trois formes trahissent une valeur
    collée seule sur sa ligne, et ne s'affichent JAMAIS — sa ligne les
    désigne : un nom hors de la convention (`NOM_RX`), un nom que
    `.env.example` ne déclare pas et qui n'a pour valeur que des `=` (le
    remplissage d'un base32 en capitales : `JBSWY3DP…==`) ou rien, et une
    ligne qui n'affecte rien (un jeton sans `=`). Une variable `OBSOLETES`
    est « à retirer » (`obsolete`), jamais « à revoir »."""
    r = racine(root)
    env = _config.lire_env(r)
    decl = declarees(r)
    declares = set(decl)
    raisons, vus = {}, {}
    for nom, brut in _lignes_env(r):
        vus[nom] = vus.get(nom, 0) + 1
        raison = a_revoir(brut)
        if raison:
            raisons[nom] = raison
    for nom, n in vus.items():
        if n > 1:
            raisons.setdefault(nom, "nom présent %d fois : la dernière ligne compte, retire les "
                                    "autres" % n)
    out = []
    for k, v in env.items():
        if not NOM_RX.match(k):
            # Un « nom » hors de la convention (des minuscules, trop long) :
            # le plus souvent une valeur collée seule sur sa ligne, qu'un `=`
            # final (le remplissage d'un base64) fait lire comme une
            # affectation. Il ne s'affiche JAMAIS — c'est peut-être un
            # secret — : sa ligne seule.
            n = _numero_de(r, k)
            out.append({"nom": "(ligne %s)" % (n if n else "?"), "etat": "à revoir",
                        "raison": "nom illisible : une valeur collée sur sa propre ligne ? "
                                  "colle-la après le = de sa variable, puis efface cette "
                                  "ligne (un nom s'écrit en MAJUSCULES, chiffres et _)"})
            continue
        if k not in declares and k not in OBSOLETES and re.fullmatch(r"=*", (v or "").strip()):
            # Un nom en règle, mais que rien ne déclare et sans valeur : une
            # valeur en capitales et chiffres collée seule sur sa ligne s'y
            # lit tout aussi bien (son `=` final, ou son remplissage, en
            # fait une affectation). Sa ligne seule.
            n = _numero_de(r, k)
            out.append({"nom": "(ligne %s)" % (n if n else "?"), "etat": "à revoir",
                        "raison": "nom que %s ne déclare pas, sans valeur : %s — sinon retire "
                                  "la ligne, ou déclare la variable dans %s"
                                  % (EXEMPLE, _COLLEE_SEULE, EXEMPLE)})
            continue
        pose = bool((v or "").strip())
        if k in OBSOLETES:
            # Plus rien ne la lit : « à retirer » prime sur « à revoir » — on
            # ne fait pas corriger une valeur qu'il faut effacer.
            out.append({"nom": k, "etat": "posé" if pose else "vide", "obsolete": True})
            continue
        if k in raisons:
            out.append({"nom": k, "etat": "à revoir", "raison": raisons[k]})
            continue
        # Sans valeur, c'est un nom déclaré : les autres sont désignés plus haut.
        out.append({"nom": k, "etat": "posé" if pose else "absent"})
    out += [{"nom": "(ligne %d)" % n, "etat": "à revoir",
             "raison": "ligne qui n'affecte aucune variable (pas de NOM=) : %s" % _COLLEE_SEULE}
            for n in _sans_affectation(r)]
    # Un nom obsolète que seul le modèle déclare n'a rien à recopier.
    out += [{"nom": k, "etat": "absent"} for k in decl if k not in env and k not in OBSOLETES]
    return out


# ── le .env préparé : les outils d'abord, les clés vides, l'éditeur du poste ─
#
# Ce qu'on demande au client, et rien d'autre : nommer les outils de son
# système d'information, coller les valeurs dans un fichier que l'éditeur
# de son poste lui ouvre, enregistrer. L'agent déclare les outils
# (`preparer`), ouvre le fichier (`ouvrir`), relit (`liste`) — sans jamais
# lire une valeur.

# La nature d'accès d'un outil → ce qu'en dit l'en-tête de son bloc, et ses
# variables : (suffixe, étiquette, composant, ce que le client y colle). Une
# convention de noms, pas un catalogue : le core ne connaît aucun logiciel,
# il connaît des façons d'y accéder (celles des modèles de `etl/modeles/`).
NATURES = ("base", "api", "identifiants", "fichiers", "autre")
_NATURES = {
    "base": ("une base de données", [
        ("URL", "secret", "worker",
         "l'URL de connexion à sa base, en lecture seule (mysql://<…> ou postgresql://<…>)")]),
    "api": ("une API", [
        ("TOKEN", "secret", "worker",
         "la clé ou le jeton d'API, aux seuls droits de lecture")]),
    "identifiants": ("un compte, identifiant et mot de passe", [
        ("EMAIL", "secret", "worker",
         "l'identifiant d'un compte dédié à la lecture (souvent un e-mail)"),
        ("PASSWORD", "secret", "worker", "le mot de passe de ce compte")]),
    "fichiers": ("des fichiers exportés sur cet ordinateur", [
        ("DOSSIER", "config", "poste",
         "le dossier de cet ordinateur où arrivent ses exports (chemin complet)")]),
    "autre": ("un accès à préciser", [
        ("ACCES", "secret", "worker",
         "l'accès tel que l'outil le donne (adresse, clé, code) ; précisé avec son extracteur")]),
}
SECTION_OUTILS = "Les outils du système d'information"
_SECTION_OUTILS_RX = re.compile(r"^\s*#\s*──\s*" + re.escape(SECTION_OUTILS))
_ENTETE_SECTION_OUTILS = [
    "# ── %s (étape 3) ──────────────────────────" % SECTION_OUTILS,
    "# Un bloc par outil où vit l'activité, posé par `python3 -m core.secret",
    "# preparer --outil <nom> --nature base|api|identifiants|fichiers|autre` :",
    "# ses variables, étiquetées, sans valeur. Le client les remplit dans .env",
    "# (`python3 -m core.secret ouvrir`) ; l'extracteur de chaque source",
    "# (etl/sync_<source>.py, copié d'un modèle de etl/modeles/) les lit sous",
    "# ces noms.",
]
_ENTETE_EXEMPLE_NEUF = [
    "# Les variables de ce cockpit — la LISTE, jamais les valeurs. Le .env du",
    "# poste porte les mêmes noms, vides puis remplis par le client",
    "# (python3 -m core.secret ouvrir). Étiquettes : [secret] ou [config], puis",
    "# {web}, {worker} ou {les deux} (le composant qui la lit), ou {poste}",
    "# (jamais déployée).",
]
OUTIL_MAX = 60
# Un nom d'outil s'écrit dans un fichier versionné, en tête de son bloc : des
# lettres, des chiffres et la ponctuation d'un nom de logiciel — rien qui
# ferait de la ligne une étiquette (`[`, `{`), une section (`─`) ou une
# adresse (`@`).
_OUTIL_RX = re.compile(r"^[^\W_][\w .,'&()/+-]*$")
_SUFFIXE_MAX = max(len(c[0]) for _, cles in _NATURES.values() for c in cles) + 1


def _secret_dans(texte):
    """Le jugement du harnais (`gate.checks.secret_dans`) s'il est là, None
    sinon : `.env.example` est versionné, le crochet le relira de toute
    façon — mieux vaut refuser avant d'écrire."""
    try:
        from .gate import checks
        return checks.secret_dans(texte)
    except Exception:  # noqa: BLE001 — harnais absent ou cassé : le crochet jugera
        return None


def nom_outil(outil):
    """Le nom d'un outil tel qu'il s'écrit en tête de son bloc : une ligne,
    blancs repliés, `OUTIL_MAX` signes au plus. `ValueError` — qui dit quoi
    faire — sur un nom vide, trop long, porteur d'un signe hors d'un nom de
    logiciel, ou de ce que le harnais prendrait pour un secret : la liste
    est versionnée."""
    brut = str(outil or "")
    if any(unicodedata.category(c) in ("Cc", "Cf") for c in brut):
        raise ValueError("nom d'outil refusé : une seule ligne, sans caractère de contrôle")
    t = " ".join(brut.split())
    if not t:
        raise ValueError("nom d'outil vide — à faire : --outil \"<nom du logiciel>\"")
    if len(t) > OUTIL_MAX:
        raise ValueError("nom d'outil de %d signes, %d au plus — à faire : le nom court du "
                         "logiciel" % (len(t), OUTIL_MAX))
    if not _OUTIL_RX.match(t):
        raise ValueError("nom d'outil refusé : %r — à faire : des lettres, des chiffres, des "
                         "espaces et . , ' & ( ) / + - seulement" % (t,))
    if _secret_dans(t):
        raise ValueError("nom d'outil refusé : il ressemble à un secret — à faire : le nom du "
                         "logiciel, jamais une clé")
    return t


def prefixe(outil):
    """Le préfixe des variables d'un outil : son nom sans accents, en
    capitales, chaque suite de signes hors `[A-Z0-9]` réduite à `_` —
    « Gestion clients » → `GESTION_CLIENTS`. Un nom qui commence par un
    chiffre prend `OUTIL_` devant (une variable commence par une lettre).
    Borné pour que la plus longue de ses variables tienne en 64 signes.
    `ValueError` s'il n'en reste rien."""
    t = unicodedata.normalize("NFKD", str(outil or ""))
    t = "".join(c for c in t if not unicodedata.combining(c)).upper()
    t = re.sub(r"[^A-Z0-9]+", "_", t).strip("_")
    if not t:
        raise ValueError("nom d'outil sans lettre ni chiffre latins : %r — à faire : un nom "
                         "qui en porte" % (outil,))
    if not t[0].isalpha():
        t = "OUTIL_" + t
    return t[:64 - _SUFFIXE_MAX].rstrip("_")


def variables_outil(outil, natures=None):
    """[(NOM, étiquette, composant, texte)] — les variables d'un outil pour
    ses natures d'accès (`autre` sans nature dite), dans l'ordre des
    natures. `ValueError` sur une nature inconnue."""
    natures = list(dict.fromkeys(natures or ["autre"]))
    inconnues = [n for n in natures if n not in _NATURES]
    if inconnues:
        raise ValueError("nature inconnue : %s — à faire : %s" % (", ".join(inconnues),
                                                                "|".join(NATURES)))
    p = prefixe(outil)
    return [("%s_%s" % (p, s), et, ou, texte)
            for n in natures for s, et, ou, texte in _NATURES[n][1]]


def _inserer_dans_exemple(r, bloc):
    """Ajoute `bloc` (des lignes) à la section des outils de `.env.example`
    — créée en fin de fichier si elle manque, et le fichier avec elle —,
    après le dernier bloc de la section. Le reste du fichier ne bouge pas."""
    f = r / EXEMPLE
    try:
        lignes = f.read_text(encoding="utf-8").lstrip("\ufeff").splitlines()
    except FileNotFoundError:
        lignes = list(_ENTETE_EXEMPLE_NEUF)
    debut = next((i for i, l in enumerate(lignes) if _SECTION_OUTILS_RX.match(l)), None)
    if debut is None:
        while lignes and not lignes[-1].strip():
            lignes.pop()
        lignes += [""] + _ENTETE_SECTION_OUTILS
        debut = len(lignes) - len(_ENTETE_SECTION_OUTILS)
    fin = next((i for i in range(debut + 1, len(lignes)) if _SECTION.match(lignes[i])),
               len(lignes))
    while fin > debut + 1 and not lignes[fin - 1].strip():
        fin -= 1
    # Une ligne vide avant le bloc ; après, seulement si rien ne sépare déjà
    # le bloc de ce qui suit (la section suivante).
    apres = [""] if fin < len(lignes) and lignes[fin].strip() else []
    lignes[fin:fin] = [""] + list(bloc) + apres
    f.write_text("\n".join(lignes).rstrip("\n") + "\n", encoding="utf-8")


def declarer_outil(outil, natures=None, root=None):
    """Déclare dans `.env.example` les variables d'un outil : un bloc sous
    la section des outils — son nom et ses natures, puis chaque variable
    étiquetée, sans valeur. Idempotent : un nom déjà déclaré, où que ce
    soit, ne se redéclare pas. Rend {"outil", "prefixe", "natures",
    "declarees", "deja"} — des noms."""
    r = racine(root)
    nom = nom_outil(outil)
    natures = list(dict.fromkeys(natures or ["autre"]))
    variables = variables_outil(nom, natures)
    deja = set(declarees(r))
    nouvelles = [v for v in variables if v[0] not in deja]
    if nouvelles:
        bloc = ["# %s — %s" % (nom, ", ".join(_NATURES[n][0] for n in natures))]
        for var, etiquette, ou, texte in nouvelles:
            bloc += ["# [%s] {%s} — %s" % (etiquette, ou, texte), "%s=" % var]
        _inserer_dans_exemple(r, bloc)
    return {"outil": nom, "prefixe": prefixe(nom), "natures": natures,
            "declarees": [v[0] for v in nouvelles],
            "deja": [v[0] for v in variables if v[0] in deja]}


def completer_env(root=None):
    """Pose dans `.env` chaque nom que `.env.example` déclare et que `.env`
    n'a pas encore, VIDE (`config.ecrire_env` : atomique, 0600, le fichier
    créé s'il manque). Une ligne déjà là, même vide, ne bouge pas ; une
    valeur d'exemple `<…>` ne se recopie jamais — elle armerait ce qu'elle
    nomme. Rend les NOMS ajoutés."""
    r = racine(root)
    presents = set(_config.lire_env(r))
    ajoutees = []
    for nom in declarees(r):
        if nom in presents or not NOM_RX.match(nom) or nom in OBSOLETES:
            continue
        _config.ecrire_env(r, nom, "")
        presents.add(nom)
        ajoutees.append(nom)
    return ajoutees


def _vides(r):
    """(des outils, les autres) — les noms déclarés que `.env` laisse vides.
    Les premiers sont ceux que le client remplit à l'étape 3 ; les autres
    se posent au fil de l'installation (un outil du core, une étape plus
    loin) ou sont facultatifs."""
    env = _config.lire_env(r)
    outils, autres = [], []
    for d in _modele(r):
        if (env.get(d["nom"]) or "").strip() or d["nom"] in OBSOLETES:
            continue
        dans_outils = bool(d["section"] and d["section"].startswith(SECTION_OUTILS))
        (outils if dans_outils else autres).append(d["nom"])
    return outils, autres


def preparer(outils=(), root=None):
    """Déclare les outils (`[(nom, [natures])]`) dans `.env.example`, puis
    complète `.env`. Chaque outil est jugé AVANT la première écriture : un
    nom refusé n'en laisse aucun à moitié déclaré. Rend {"fichier",
    "outils", "ajoutees", "a_remplir", "ailleurs", "env_ignore"} — des
    noms, jamais une valeur."""
    r = racine(root)
    juges = []
    for nom, natures in outils:
        n = nom_outil(nom)
        variables_outil(n, natures)                # une nature inconnue lève ici
        juges.append((n, natures))
    rapports = [declarer_outil(n, natures, r) for n, natures in juges]
    ajoutees = completer_env(r)
    a_remplir, ailleurs = _vides(r)
    return {"fichier": _config.ENV_FICHIER, "outils": rapports, "ajoutees": ajoutees,
            "a_remplir": a_remplir, "ailleurs": ailleurs, "env_ignore": _env_ignore(r)}


def ouvreur_du_systeme(chemin, plateforme=None, environ=None):
    """(ouvert, libellé) — `chemin` ouvert dans l'éditeur de texte du
    système, sans attendre qu'il se ferme et sans rien lire : macOS
    `open -t` (l'éditeur de texte par défaut), Linux `xdg-open` — seulement
    avec un écran (DISPLAY ou WAYLAND_DISPLAY) —, Windows l'application
    associée. Jamais `$EDITOR` : un éditeur de terminal, lancé sous un
    agent, attendrait une frappe que personne ne fera. Le libellé dit
    l'éditeur, ou ce qui a empêché."""
    plateforme = plateforme or sys.platform
    environ = os.environ if environ is None else environ
    chemin = str(chemin)
    try:
        if plateforme == "darwin":
            p = subprocess.run(["open", "-t", chemin], capture_output=True, text=True,
                               timeout=30)
            if p.returncode != 0:
                return False, "open -t a refusé (%s)" % caviarder(
                    (p.stderr or p.stdout or "").strip()[:200])
            return True, "l'éditeur de texte du Mac (open -t)"
        if plateforme.startswith(("linux", "freebsd", "openbsd", "netbsd")):
            if not (environ.get("DISPLAY") or environ.get("WAYLAND_DISPLAY")):
                return False, "cet ordinateur n'a pas d'écran (ni DISPLAY ni WAYLAND_DISPLAY)"
            if not shutil.which("xdg-open"):
                return False, "xdg-open n'est pas installé sur cet ordinateur"
            subprocess.Popen(["xdg-open", chemin], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
            return True, "l'éditeur du bureau (xdg-open)"
        if plateforme.startswith(("win", "cygwin")):
            os.startfile(chemin)                   # l'application associée au fichier
            return True, "l'application associée aux fichiers texte"
    except Exception as e:  # noqa: BLE001 — l'éditeur n'a pas pu s'ouvrir : on le dit
        return False, type(e).__name__
    return False, "système non reconnu (%s)" % plateforme


def ouvrir(root=None, ouvreur=None, log=print, err=None):
    """Complète `.env` (`completer_env`) puis l'ouvre dans l'éditeur du
    poste (`ouvreur(chemin)` → (ouvert, libellé) ; `ouvreur_du_systeme`
    par défaut). N'imprime que des NOMS : ceux que le client remplit
    maintenant, ceux qui restent vides pour la suite. Refuse (1) si `.env`
    n'est pas ignoré par git — le client s'apprête à y coller ses secrets —,
    s'il n'y a rien à ouvrir, ou si aucun éditeur ne s'ouvre ici (la ligne
    de repli est donnée). Rend le code de sortie."""
    err = err or (lambda m: print(m, file=sys.stderr))
    r = racine(root)
    f = r / _config.ENV_FICHIER
    if not _env_ignore(r):
        err("✗ %s n'est pas ignoré par git : ce que le client y collerait pourrait partir "
            "dans un commit — rien n'a été ouvert ; à faire : ajoute la ligne « .env » à "
            ".gitignore, puis relance" % _config.ENV_FICHIER)
        return 1
    elargis = _resserrer(r)           # avant d'écrire : `ecrire_env` remet 0600 sans le dire
    ajoutees = completer_env(r)
    if not f.exists():
        err("✗ rien à ouvrir : %s ne déclare aucune variable et %s n'existe pas — à faire : "
            "python3 -m core.secret preparer --outil <nom> --nature <nature>"
            % (EXEMPLE, _config.ENV_FICHIER))
        return 1
    ouvert, libelle = (ouvreur or ouvreur_du_systeme)(f)
    a_remplir, ailleurs = _vides(r)
    if ajoutees:
        log("✓ %s complété : %d variable(s) ajoutée(s), vides — %s"
            % (_config.ENV_FICHIER, len(ajoutees), ", ".join(ajoutees)))
    if elargis is not None:
        log("⚠ %s était lisible par d'autres comptes du poste (droits %s) : remis à 0600"
            % (_config.ENV_FICHIER, format(elargis, "o")))
    if not ouvert:
        err("✗ %s ne s'est pas ouvert ici : %s — à faire : ouvre %s dans un éditeur de "
            "texte du poste ; ou, valeur par valeur, dans un terminal : %s"
            % (_config.ENV_FICHIER, libelle, f, commande("NOM", None, r)))
        return 1
    log("✓ %s ouvert dans %s : %s" % (_config.ENV_FICHIER, libelle, f))
    log("  à remplir maintenant (les outils du système d'information) : %s"
        % (", ".join(a_remplir) or "aucune"))
    if ailleurs:
        log("  vides pour plus tard (remplies pendant l'installation, ou facultatives) : %s"
            % ", ".join(ailleurs))
    log("  à faire : le client colle chaque valeur juste après le « = » (entre apostrophes si elle "
        "contient une espace ou un #), enregistre, ferme, puis le dit — la valeur ne passe jamais "
        "par la conversation ; ensuite : python3 -m core.secret liste")
    return 0


LONGUEUR = 48           # signes : 288 bits de hasard (6 bits par signe urlsafe)
LONGUEUR_MIN, LONGUEUR_MAX = 24, 256


def generer(nom, longueur=None, remplacer=False, root=None, log=print, err=None):
    """Tire un secret au hasard (`secrets.token_urlsafe`, `longueur` signes)
    et l'écrit dans `.env` sous `nom` — jamais affiché, ni ici ni ailleurs :
    personne n'a à le connaître (la clé qui signe les jetons du MCP). Une
    valeur déjà posée n'est remplacée qu'avec `remplacer` : tout ce qui la
    lit devra suivre (en production, la variable de l'application). Permis
    sous un agent : rien ne s'imprime — mais REMPLACER une valeur posée y est
    refusé (`sous_agent`) : l'ancienne ne se retrouve nulle part, et une
    injection dans un document lu détruirait une licence ou une URL de base
    sans un mot ; le client le fait dans son terminal. Rend le code de
    sortie."""
    err = err or (lambda m: print(m, file=sys.stderr))
    if not NOM_RX.match(nom or ""):
        err("✗ nom invalide : %r — à faire : des capitales, chiffres et _ (ex. "
            "MCP_OAUTH_SECRET)" % (nom,))
        return 1
    longueur = LONGUEUR if longueur is None else int(longueur)
    if not LONGUEUR_MIN <= longueur <= LONGUEUR_MAX:
        err("✗ --longueur %d hors des bornes — à faire : de %d à %d signes"
            % (longueur, LONGUEUR_MIN, LONGUEUR_MAX))
        return 1
    r = racine(root)
    deja = bool((_config.lire_env(r).get(nom) or "").strip())
    if deja and not remplacer:
        err("✗ %s existe déjà dans %s — rien n'a changé ; à faire : --remplacer pour en créer un "
            "autre (tout ce qui le lit devra suivre : en production, la variable de l'application)"
            % (nom, _config.ENV_FICHIER))
        return 1
    agent = sous_agent() if deja else ""
    if agent:
        err("✗ %s existe déjà : le remplacer détruit l'ancienne valeur, et la commande est lancée "
            "par un agent (%s) — rien n'a changé ; à faire : le client lance lui-même, dans son "
            "terminal, python3 -m core.secret generer %s --remplacer" % (nom, agent, nom))
        return 1
    _config.ecrire_env(r, nom, secrets.token_urlsafe(longueur)[:longueur])
    log("✓ %s %s au hasard (%d signes) et enregistré dans %s — jamais affiché"
        % (nom, "tiré à nouveau" if deja else "tiré", longueur, _config.ENV_FICHIER))
    if not _env_ignore(r):
        log("⚠ %s n'est pas ignoré par git — à faire : ajoute la ligne « .env » à "
            ".gitignore avant tout commit" % _config.ENV_FICHIER)
    return 0


class _Outil(argparse.Action):
    """`--outil NOM` ouvre un outil ; chaque `--nature` qui suit s'y range,
    jusqu'au `--outil` suivant : `--outil A --nature base --outil B
    --nature api --nature fichiers`."""

    def __call__(self, parser, namespace, valeur, option_string=None):
        outils = list(getattr(namespace, self.dest, None) or [])
        outils.append((valeur, []))
        setattr(namespace, self.dest, outils)


class _Nature(argparse.Action):
    def __call__(self, parser, namespace, valeur, option_string=None):
        outils = list(getattr(namespace, self.dest, None) or [])
        if not outils:
            parser.error("--nature suit un --outil : --outil <nom> --nature %s" % valeur)
        outils[-1][1].append(valeur)
        setattr(namespace, self.dest, outils)


def _dire_preparer(rapport):
    """La sortie de `preparer`, des noms seulement."""
    for o in rapport["outils"]:
        natures = ", ".join(o["natures"])
        if o["declarees"]:
            print("✓ %s (%s) : %d variable(s) déclarée(s) dans %s — %s"
                  % (o["outil"], natures, len(o["declarees"]), EXEMPLE,
                     ", ".join(o["declarees"])))
        if o["deja"]:
            print("· %s (%s) : déjà déclarée(s) — %s" % (o["outil"], natures,
                                                        ", ".join(o["deja"])))
    if rapport["ajoutees"]:
        print("✓ %s : %d variable(s) ajoutée(s), vides — %s"
              % (rapport["fichier"], len(rapport["ajoutees"]), ", ".join(rapport["ajoutees"])))
    elif not (rapport["outils"] or rapport["a_remplir"] or rapport["ailleurs"]):
        print("· %s ne déclare aucune variable : rien à préparer — à faire : python3 -m "
              "core.secret preparer --outil <nom> --nature <nature>" % EXEMPLE)
        return
    else:
        print("· %s : chaque variable déclarée y est déjà" % rapport["fichier"])
    print("  à remplir par le client (les outils du système d'information) : %s"
          % (", ".join(rapport["a_remplir"]) or "aucune"))
    if rapport["ailleurs"]:
        print("  vides pour plus tard (remplies pendant l'installation, ou facultatives) : %s"
              % ", ".join(rapport["ailleurs"]))
    print("  à faire : python3 -m core.secret ouvrir — %s s'ouvre dans l'éditeur de texte, le "
          "client y colle chaque valeur et enregistre" % rapport["fichier"])
    if not rapport["env_ignore"]:
        print("⚠ %s n'est pas ignoré par git — à faire : ajoute la ligne « .env » à "
              ".gitignore avant que le client n'y colle quoi que ce soit" % rapport["fichier"])


def _dire_liste(vars_, resserres):
    """La sortie de `liste` ; rend le code de sortie (1 si une ligne est à
    revoir)."""
    if resserres is not None:
        print("⚠ %s était lisible par d'autres comptes du poste (droits %s) : remis à 0600"
              % (_config.ENV_FICHIER, format(resserres, "o")))
    if not vars_:
        print("%s absent ou vide : aucune variable enregistrée" % _config.ENV_FICHIER)
        return 0
    largeur = max(len(x["nom"]) for x in vars_)
    absents = sum(1 for x in vars_ if x["etat"] == "absent")
    a_revoir_ = [x for x in vars_ if x["etat"] == "à revoir"]
    print("%s (%d variable(s) posée(s))%s :"
          % (_config.ENV_FICHIER, sum(1 for x in vars_ if x["etat"] == "posé"),
             " ; absent : déclaré par %s, sans valeur ici" % EXEMPLE if absents else ""))
    for x in vars_:
        print("  %s  %s%s%s" % (x["nom"].ljust(largeur), x["etat"],
                                " — %s" % x["raison"] if x.get("raison") else "",
                                " — %s" % OBSOLETE_RAISON if x.get("obsolete") else ""))
    if a_revoir_:
        print("✗ %d variable(s) à revoir : la raison est à côté du nom, la valeur ne s'affiche "
              "pas — à faire : le client corrige la ligne dans %s (python3 -m core.secret "
              "ouvrir), enregistre, puis relance liste" % (len(a_revoir_), _config.ENV_FICHIER))
        return 1
    return 0


def main(argv=None):
    p = cli_core.Analyseur(prog="core.secret", description=USAGE, epilog=EPILOG,
                           formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd")
    d = sub.add_parser("preparer", help="les outils du système d'information déclarés dans "
                                        ".env.example, puis .env complété de clés vides")
    d.add_argument("--outil", dest="outils", action=_Outil, default=[], metavar="NOM",
                   help="un outil du système d'information (répétable)")
    d.add_argument("--nature", dest="outils", action=_Nature, choices=NATURES,
                   help="sa façon d'y accéder, après son --outil (répétable ; autre par "
                        "défaut)")
    d.add_argument("--root", default=None)
    d.add_argument("--json", action="store_true")
    o = sub.add_parser("ouvrir", help=".env complété puis ouvert dans l'éditeur du poste ; "
                                      "seuls les noms s'affichent")
    o.add_argument("--root", default=None)
    b = sub.add_parser("liste", help="les noms du .env, et ceux que .env.example déclare "
                                     "sans valeur ici ; jamais les valeurs")
    b.add_argument("--root", default=None)
    b.add_argument("--json", action="store_true")
    g = sub.add_parser("generer", help="un secret tiré au hasard, enregistré dans .env, jamais "
                                       "affiché")
    g.add_argument("nom")
    g.add_argument("--longueur", type=int, default=None,
                   help="le nombre de signes (%d par défaut)" % LONGUEUR)
    g.add_argument("--remplacer", action="store_true",
                   help="remplacer une valeur déjà enregistrée")
    g.add_argument("--root", default=None)
    a = sub.add_parser("poser", help="demande la valeur sans l'afficher, l'enregistre dans .env, "
                                     "la teste")
    a.add_argument("nom")
    a.add_argument("--test", choices=TESTS, default=None)
    a.add_argument("--root", default=None)
    c = sub.add_parser("tester", help="le test seul, sur la valeur déjà enregistrée")
    c.add_argument("nom")
    c.add_argument("--test", choices=TESTS, default=None)
    c.add_argument("--root", default=None)
    args = p.parse_args(argv)
    if not args.cmd:
        p.print_help()
        return 0
    try:
        if args.cmd == "preparer":
            try:
                rapport = preparer(args.outils, args.root)
            except ValueError as e:
                print("✗ rien n'a été déclaré : %s" % e, file=sys.stderr)
                return 1
            if args.json:
                print(json.dumps(rapport, ensure_ascii=False, indent=2))
            else:
                _dire_preparer(rapport)
            return 0
        if args.cmd == "ouvrir":
            return ouvrir(args.root)
        if args.cmd == "generer":
            return generer(args.nom, args.longueur, args.remplacer, args.root)
        if args.cmd == "poser":
            return poser(args.nom, args.test, args.root)
        if args.cmd == "liste":
            resserres = _resserrer(racine(args.root))
            vars_ = liste(args.root)
            if args.json:
                print(json.dumps({"fichier": _config.ENV_FICHIER, "variables": vars_,
                                  "droits_resserres": format(resserres, "o")
                                  if resserres is not None else None},
                                 ensure_ascii=False, indent=2))
                return 1 if any(x["etat"] == "à revoir" for x in vars_) else 0
            return _dire_liste(vars_, resserres)
        # tester
        if not NOM_RX.match(args.nom or ""):
            print("✗ nom invalide : %r" % (args.nom,), file=sys.stderr)
            return 1
        v, source = valeur(args.nom, args.root)
        if v is None:
            print("✗ %s absent (ni l'environnement ni %s) — à faire : le client colle la "
                  "valeur dans %s (python3 -m core.secret ouvrir), ou la saisit dans son "
                  "terminal : %s" % (args.nom, _config.ENV_FICHIER, _config.ENV_FICHIER,
                                     commande(args.nom, args.test, args.root)),
                  file=sys.stderr)
            return 1
        res = tester(v, args.test)
        marque = {"ok": "✓", "non_teste": "·", "echec": "✗"}[res["etat"]]
        print("%s %s (lu dans %s) : %s%s" % (marque, args.nom, source, res["detail"],
                                             " — à faire : %s" % res["a_faire"]
                                             if res["a_faire"] else ""))
        return 1 if res["etat"] == "echec" else 0
    except Exception as e:  # noqa: BLE001 — jamais une trace, jamais une valeur
        print("secret : erreur interne — %s" % caviarder("%s: %s" % (type(e).__name__, e),
                                                        valeurs_secretes(args.root)),
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
