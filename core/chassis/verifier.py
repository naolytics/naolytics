"""La vérification d'une instance en une commande — le châssis (MANAGED par doctrine-core).

La ligne de commande, ses règles et ses sorties : `USAGE` et `EPILOG`.

« L'installation est faite » n'est pas une affirmation : une étape du
carnet se clôt sur une preuve, et une preuve relue d'une sortie de
terminal à l'autre finit en « ça avait l'air bon ». Ici chaque contrôle
est une MESURE, rendue sous une forme fixe :

    {"cle", "etat": "ok" | "echec" | "non_mesure", "detail", "a_faire"}

`non_mesure` n'est pas un succès déguisé : il dit que la mesure ne
s'applique pas encore (aucun KPI de calibration, démonstration) — un
`echec`, lui, refuse la clôture de l'étape (`installation_core.terminer`)
et la sortie de la commande.

Les contrôles, et l'étape du carnet qui les exige :

    1 amorce           licence, version, crochet, harnais, env_non_suivi,
                       env_prepare
    2 mise en ligne    forge, workflow, profils, demo,
                       variables_web, premier_compte, en_ligne, connecteur
    3 sources          cycle, droits, doctrine_vivante, donnee_lue
    4 premier tableau  onglets, pousse, en_ligne

`connecteur` et `donnee_lue` lisent le journal des agents (`mcp_log`), dans
l'instance : un `brief` appelé sous un compte (étape 2), puis un outil qui
lit l'entrepôt (étape 3) — « Claude est branché » et « une donnée a été lue
dans Claude » se mesurent, ils ne se déclarent pas. `pousse` lit le dépôt
du poste : rien de `bi/` n'attend un commit, aucun commit n'attend un push.

`en_ligne` exige `--url` : il lit, sans compte ni clé, ce que le cockpit
servi à cette adresse dit de son premier compte (`/api/premier-compte`,
une route publique) — il répond, et un compte existe. `meta` s'y ajoute
quand `--cle-env` nomme une clé d'API de compte : `/api/meta`, que seul un
compte lit.

Ce que l'installation ne mesure plus, et qui se fait après elle, à
l'usage : la calibration (`calibration_reelle`) et le cadre sans
`[ADAPTER]` (`instance_md`), que la vérification complète (sans
`--phase`) joue comme avant ; l'organisation écrite (`organisation`), qui
se demande par `--equipes`, avant le premier compte d'une équipe ; la
recette (`recette`), qui se demande par `--recette`.

`organisation` et `onglets` ne jugent pas la vérification complète d'eux-
mêmes : une instance installée avant eux n'a ni la section
« L'organisation » ni l'obligation d'une carte sourcée par onglet, et sa
vérification ne change pas. `organisation` s'y ajoute sur demande
(`--equipes`) ; `onglets` reste de l'étape 4. `droits` ne joue qu'à
l'étape 3 et avec `--production`.

`organisation` lit la section « L'organisation » du cadre : en vigueur en
base, ou encore dans `docs/00-instance.md` — présente, écrite, sans
`[ADAPTER]`. `onglets` charge le registre de
l'instance (`bi/registry.py`) : la démonstration éteinte, aucune erreur de
chargement, au moins un onglet, et chaque onglet de `TABS` porte au moins
une carte dont les `SOURCES` déclarées lisent l'entrepôt — aucune dans
`main`, le schéma de la démonstration. `droits` rejoue
`core.base_core verifier` dans l'instance : chaque profil, sous son
utilisateur SQL, ne lit que ses schémas.

`doctrine_vivante` lit les FICHIERS, jamais la base : la doctrine — le
cadre, le vocabulaire, les pièges, les décisions — s'écrit en base dès que
le premier compte existe (étape 2), signée par un compte ; ce que les
fichiers portent encore — le cadre écrit avant ce compte, et ce qu'une
instance installée sous un parcours plus ancien a laissé dans
`docs/00-instance.md` et `docs/00-journal.md` — passe en base par
l'import, qui n'y laisse qu'un pointeur
(`.venv/bin/python -m core.doctrine_core importer`).
Tant qu'une section écrite porte du contenu à importer ou que le journal
garde une ligne, deux vérités coexistent : échec. Une section encore à
remplir (`[ADAPTER]`) n'est pas un contenu : elle ne compte pas ici. Et la console SQL de
l'instance doit rappeler les pièges en base : un fichier de `bi/` (lu
récursivement) APPELLE `server_core.console_sql`, ou `analyse_console` dans
une console d'avant elle (`APPELS_CONSOLE`) — lu dans son arbre
syntaxique, un nom dans une chaîne ne compte pas. Sans cet appel, un
`bi/server.py` présent échoue (il se tient pour la console : le squelette
l'y pose), et une console ailleurs dans `bi/` aussi — reconnue à sa route
(`/api/sql/query`) ou au linter qu'elle consulte (`check`,
`doctrine.check`, un import de `check`) : elle perdrait les pièges
importés. Un fichier de `bi/` qui ne se lit pas : échec (la console ne se
mesure pas). `bi/` absent, ou ni `bi/server.py` ni console ailleurs : la
console n'est pas mesurée, ce n'est pas un échec. Non mesuré en
démonstration, dont la base n'est pas gardée.

`licence` rend le verdict du juge (`licence_core.droit`, sur la clé du
poste et du dépôt — sans la base méta) et mesure la clé que le core
DÉPLOYÉ lira : `.doctrine-licence` porte la clé valable de l'instance, est
suivi par git, et `deploy/Dockerfile`, s'il existe, le copie dans l'image.
Une licence qui sert (`ok`, ou `expiring` pendant la grâce) mais une clé
versionnée qui manque à l'un de ces trois : échec — le poste servirait, le
déploiement s'arrêterait.

Ce que la mesure ne fait jamais : imprimer un secret. Les URL de base et
la clé d'API qui ouvre `/api/meta` restent dans `.env` ; la clé de licence,
versionnée, n'en est pas moins l'identifiant de l'instance auprès du
control plane, et ne s'imprime pas davantage ; tout texte qui vient
d'ailleurs (la sortie du harnais, du rejeu, du cycle, une erreur réseau)
passe par `secret.caviarder` avant d'être rendu. Les
modules du châssis se lancent avec l'interpréteur courant
(`sys.executable`), dans la racine de l'instance, sous un délai, et avec
l'environnement du `.env` en complément de celui du processus (ce que
lira le worker).

Stdlib uniquement, Python 3.9.
"""
import argparse
import ast
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from . import calibration_core, cli_core, deploy_core, licence_core, secret
from .sync import applier, config as _config, guard, licence

USAGE = """\
La vérification d'une instance, contrôle par contrôle.

  python3 -m core.verifier --phase N [--url https://<adresse> [--cle-env VAR]]
        [--root DIR] [--json]
  .venv/bin/python -m core.verifier [--production] [--equipes] [--recette]
        [--url https://<adresse> [--cle-env VAR]] [--root DIR] [--json]
"""

EPILOG = """\
Sans --phase : la vérification complète d'une instance installée, sans la
recette (--recette l'ajoute) ni l'organisation écrite (--equipes
l'ajoute : avant le premier compte d'une équipe) ; ceux de la mise en
production (demo, variables_web, premier_compte, droits) seulement avec
--production. --url donne l'adresse du cockpit en ligne : sous --phase, les
étapes 2 et 4 y lisent, sans clé, que le cockpit répond et que son premier
compte existe (en_ligne) ; avec --cle-env, le contrôle meta s'y ajoute.
--cle-env nomme la variable d'une clé d'API de compte (dj1.…) ; une autre
valeur ne part pas, et la clé ne part que vers le poste local ou le domaine que
.doctrine.json déclare (deploiement.domaine) — sans lui, vers le poste
local seulement. Les contrôles s'exécutent sous l'interpréteur qui lance
la commande : ceux des étapes 2, 3 et 4 touchent la base et demandent le
.venv.

Sorties : 0 aucun échec · 1 au moins un échec, suivi de ce qui manque · 2
erreur interne.
"""

OK, ECHEC, NON_MESURE = "ok", "echec", "non_mesure"

ORDRE = ("licence", "version", "crochet", "harnais", "env_non_suivi", "env_prepare",
         "profils", "organisation", "forge", "workflow", "instance_md", "calibration",
         "calibration_reelle", "cycle", "droits", "onglets", "doctrine_vivante", "demo",
         "variables_web", "premier_compte", "en_ligne", "connecteur", "donnee_lue", "pousse",
         "meta", "recette")
PHASES = {
    1: ("licence", "version", "crochet", "harnais", "env_non_suivi", "env_prepare"),
    # La mise en ligne : la forge, puis ce que le web déployé lit, puis le
    # premier compte — mesuré deux fois, dans la base méta (un superadmin qui
    # entre) et à l'adresse servie (le cockpit le dit, sans clé).
    2: ("forge", "workflow", "profils", "demo", "variables_web", "premier_compte",
        "en_ligne", "connecteur"),
    # Les sources : le cycle, les droits de chaque profil, la doctrine en base,
    # et une donnée lue dans Claude — au journal du MCP, pas sur parole.
    3: ("cycle", "droits", "doctrine_vivante", "donnee_lue"),
    # Le premier tableau : du code sur l'entrepôt, commité et poussé, et le
    # cockpit en ligne qui répond.
    4: ("onglets", "pousse", "en_ligne"),
}
# Les étapes dont la preuve se lit à l'adresse servie : `en_ligne` toujours,
# `meta` en plus quand une clé d'API de compte est nommée (`--cle-env`).
EN_LIGNE = (2, 4)
# La vérification complète (la commande sans --phase) : tout sauf la recette
# et l'organisation écrite, qui se demandent (`--recette`, `--equipes`), et
# sauf ce qui ne juge que son étape.
# `env_prepare` est de l'étape 1 SEULEMENT : un poste dont le `.env` n'est pas
# préparé n'a pas à échouer sa vérification complète pour un confort de
# l'installation ; `organisation` et `onglets` ne jugent pas une instance
# installée avant eux — elle se vérifie comme avant ; `droits` et `en_ligne`
# sont des étapes 3 et 2, comme
# `connecteur`, `donnee_lue` et `pousse` sont de l'installation.
COMPLETS = tuple(c for c in ORDRE
                 if c not in ("env_prepare", "organisation", "onglets", "demo", "variables_web",
                              "premier_compte", "droits", "en_ligne", "connecteur", "donnee_lue",
                              "pousse", "meta", "recette"))
# Ce que la mise en production ajoute (`--production`).
PRODUCTION = ("demo", "variables_web", "premier_compte", "droits")

INSTANCE_MD = "docs/00-instance.md"
JOURNAL_MD = "docs/00-journal.md"
IMPORTER = ".venv/bin/python -m core.doctrine_core importer [--compte <email>]"
BI = "bi"
# Le serveur de l'instance : présent, il se tient pour la console SQL (le
# squelette l'y pose) — sans l'appel du core nulle part dans `bi/`, c'est un
# échec, jamais « non mesuré ».
SERVEUR = "bi/server.py"
# Ce qui fait d'un autre fichier de `bi/` la console SQL : la route que lit
# le front (`core/web/core.js`), ou le linter de l'instance qu'elle consulte
# (`check` : un appel, `doctrine.check`, un import).
ROUTE_CONSOLE = "/api/sql/query"
LINTER = "check"
# Les appels du core qui rendent à la console les pièges en base : la console entière, ou
# l'analyse seule, dans une console posée avant elle.
APPELS_CONSOLE = ("console_sql", "analyse_console")
MIGRATION_CONSOLE = ("dans la console SQL de bi/, la route /api/sql/query rend `await "
                     "server_core.console_sql(request, _lecteur, doctrine.check)` (la Migration "
                     "0.63.0, docs/method/CHANGELOG-core.md)")
WORKFLOW = ".github/workflows/doctrine-gate.yml"
ANALYSES = "docs/analyses"
ADAPTER = "[ADAPTER]"
# La section du cadre qui dit l'organisation : les unités de l'entreprise et
# le rôle qui dirige chacune — les onglets du cockpit la suivent.
SECTION_ORGANISATION = "L'organisation"
_TITRE_ORGANISATION = re.compile(r"^##[ \t]+L['’]organisation[ \t]*$", re.M)
_TITRE_SUIVANT = re.compile(r"^##[ \t]", re.M)
# Le schéma de la démonstration : une carte qui y lit porte un chiffre inventé.
SCHEMA_DEMO = "main"
USER_AGENT = "doctrine-verifier"
META_CLES = ("sante", "licence", "calibration", "rapports")

DELAI_GIT_S = 30
DELAI_HARNAIS_S = 180
# Le rejeu et le cycle calculent des KPI sur l'entrepôt : le délai est celui
# que la synchro accorde au rejeu (`guard.GUARD_TIMEOUT_S`).
DELAI_CALCUL_S = getattr(guard, "GUARD_TIMEOUT_S", 900)
DELAI_HTTP_S = 15
DELAI_REGISTRE_S = 120
_LOCAUX = ("127.0.0.1", "localhost", "::1")
# La forme exacte d'un jeton de compte (`comptes_core.emettre_jeton`) : `dj1.`
# et 43 signes base64url.
_CLE_API = re.compile(r"dj1\.[A-Za-z0-9_-]{43}")
# Un nom d'hôte seul, ce que porte `deploiement.domaine` : des étiquettes
# séparées par des points, un point final admis — ni schéma, ni port, ni
# chemin, ni identifiants.
_NOM_HOTE = re.compile(r"(?:[^\W_](?:[\w-]*[^\W_])?\.)*[^\W_](?:[\w-]*[^\W_])?\.?")


# ── le contexte d'une vérification ──────────────────────────────────────────

class _Contexte:
    """Ce que plusieurs contrôles lisent, lu une fois : les réglages, le
    marqueur, le `.env`, l'environnement des sous-processus, les valeurs à
    caviarder."""

    def __init__(self, root, url=None, production=False, cle_env=None):
        self.root = Path(root).resolve()
        self.url = url
        self.production = bool(production)
        self.cle_env = cle_env
        self._reglages = None
        self._env = None
        self.secrets = secret.valeurs_secretes(self.root)

    def reglages(self):
        """`config.charger` — lève `config.ConfigError` sur un fichier illisible."""
        if self._reglages is None:
            self._reglages = _config.charger(self.root)
        return self._reglages

    def demo(self):
        return self.reglages().get("demo") is True

    def env(self):
        """L'environnement des sous-processus : celui du processus, complété
        par le `.env` de l'instance, comme le fait `config.charger_env` (ce
        qui est posé gagne, une entrée vide ne pose rien)."""
        if self._env is None:
            env = dict(os.environ)
            try:
                for k, v in _config.lire_env(self.root).items():
                    if v != "":
                        env.setdefault(k, v)
            except Exception:  # noqa: BLE001 — .env illisible : l'environnement seul
                pass
            env.setdefault("PYTHONDONTWRITEBYTECODE", "1")
            self._env = env
        return self._env

    def lancer(self, args, delai):
        """(code, sortie, erreurs) d'un module du châssis lancé DANS l'instance."""
        p = subprocess.run([sys.executable] + list(args), cwd=str(self.root),
                           capture_output=True, text=True, timeout=delai, env=self.env())
        return p.returncode, p.stdout, p.stderr

    def git(self, args):
        """(code, sortie) d'une commande git dans l'instance ; (None, raison)
        si git ne se lance pas."""
        try:
            p = subprocess.run(["git"] + list(args), cwd=str(self.root), capture_output=True,
                               text=True, errors="replace", timeout=DELAI_GIT_S)
        except Exception as e:  # noqa: BLE001 — git absent, délai
            return None, "%s: %s" % (type(e).__name__, e)
        return p.returncode, (p.stdout if p.returncode == 0 else p.stderr).strip()

    def depot(self):
        return guard.is_git_repo(self.root)


def _r(cle, etat, detail, a_faire=None):
    return {"cle": cle, "etat": etat, "detail": detail, "a_faire": a_faire}


def _derniere_ligne(texte):
    lignes = [x.strip() for x in (texte or "").splitlines() if x.strip()]
    return lignes[-1] if lignes else ""


_MODULE_ABSENT = re.compile(r"No module named '([A-Za-z0-9_.]+)'")


def _module_absent(texte, ctx):
    """Le conseil quand un sous-processus meurt faute d'un module : le
    châssis est stdlib, les KPI et l'ETL de l'instance ne le sont pas. Le
    `.venv` de l'instance les porte ; sans lui, c'est une dépendance à
    installer — ou un module de l'instance qui manque encore."""
    m = _MODULE_ABSENT.search(texte or "")
    if not m:
        return ""
    nom = m.group(1)
    venv = ctx.root / ".venv"
    # `sys.prefix`, pas `sys.executable` : le python d'un venv est un lien
    # vers celui du système, résolu il ne dit plus d'où il vient.
    if (venv / "bin" / "python").exists() and Path(sys.prefix).resolve() != venv.resolve():
        return " ; le module « %s » manque à cet interpréteur : relance avec " \
               ".venv/bin/python -m core.verifier" % nom
    return (" ; le module « %s » manque : une dépendance de requirements.txt (python3 -m "
            "core.installation_core environnement), ou un module de l'instance pas encore "
            "écrit" % nom)


def _pas_un_depot(cle):
    return _r(cle, ECHEC, "la racine n'est pas un dépôt git",
              "l'instance vit dans un dépôt git : l'amorce le crée (git init -b main)")


# ── les contrôles ───────────────────────────────────────────────────────────

# Le geste d'une licence qui ne sert pas, ou d'une clé versionnée qui
# manque : la clé courante de l'instance, demandée au control plane, ou la
# nouvelle clé collée par un superadmin. Jamais une variable à poser, jamais
# la main sur la clé. Le texte ne dépend pas du modèle de licence
# (`sync/__main__.GESTES_LICENCE`).
A_FAIRE_LICENCE = ("python3 -m core.licence_core recuperer — la clé courante de l'instance —, "
                   "puis commite .doctrine-licence (et le marqueur s'il le dit) ; sinon un "
                   "superadmin colle la nouvelle clé reçue de Naolytics dans le cockpit (l'écran "
                   "de la licence, ou Administration › Licence)")


def _cle_versionnee(ctx):
    """Ce qui manque pour que le core DÉPLOYÉ lise la clé — `(constat,
    geste)` —, ou `(None, None)` : `.doctrine-licence` porte une clé valable
    de l'instance attendue (expirée comprise : le verdict dit le reste), le
    fichier est suivi par git (le dépôt, donc l'image, l'emporte), et
    `deploy/Dockerfile`, s'il existe, le copie."""
    fichier = _config.FICHIER_CLE
    cle = _config.lire_cle_fichier(ctx.root)
    if cle is None:
        return ("aucune clé dans %s : le cockpit, le MCP et les calculs déployés n'en auront pas"
                % fichier, A_FAIRE_LICENCE)
    info, raison = licence.valable(cle, _config.instance_attendue(ctx.root),
                                   formats=licence.FORMATS_PAR_SOURCE["fichier"])
    if info is None:
        return ("%s ne contient pas de clé valable pour cette instance (%s)" % (fichier, raison),
                A_FAIRE_LICENCE)
    if not ctx.depot():
        return ("la racine n'est pas un dépôt git : %s n'y est pas versionné" % fichier,
                "l'instance vit dans un dépôt git : l'amorce le crée (git init -b main)")
    code, sortie = ctx.git(["ls-files", "--error-unmatch", fichier])
    if code is None:
        return "git ne répond pas (%s)" % sortie, "installe git, puis relance"
    if code != 0:
        return ("%s n'est pas suivi par git : le dépôt, donc le déploiement, ne l'a pas" % fichier,
                "git add %s, puis commit — la clé est versionnée : elle descend avec le dépôt et "
                "entre dans l'image" % fichier)
    # L'image : la lecture du Dockerfile est celle de `core.sync migrated`
    # (`sync.config.dockerfile_copie_la_cle`) — une instruction COPY qui
    # nomme la clé parmi ses sources, ce qui la met dans l'image du web et
    # du worker ; un Dockerfile illisible ne la prouve pas.
    dockerfile = ctx.root / deploy_core.DOCKERFILE
    if dockerfile.is_file() and not _config.dockerfile_copie_la_cle(dockerfile):
        return ("%s ne copie pas %s : l'image n'aura pas la clé, et le cockpit et le MCP "
                "déployés s'arrêteront" % (deploy_core.DOCKERFILE, fichier),
                "ajoute à %s, sous la ligne COPY du marqueur, une ligne à part : COPY %s ./ "
                "(la Migration 0.50.0, docs/method/CHANGELOG-core.md)"
                % (deploy_core.DOCKERFILE, fichier))
    return None, None


def _c_licence(ctx):
    marqueur = applier.read_marker(ctx.root)
    if not marqueur:
        return _r("licence", ECHEC, "aucun marqueur %s : le core n'est pas installé ici"
                  % applier.MARKER,
                  "installe le core (les commandes de la page du lien d'invitation), puis "
                  "python3 -m core.sync sync")
    # LE juge, à l'instant de la mesure : `maintenant` le tient hors du
    # cache du processus — une mesure se refait, elle ne relit pas un
    # verdict gardé trente secondes (une clé posée à l'instant compte).
    d = licence_core.droit(root=ctx.root, maintenant=licence.instant())
    if d.get("bloque"):
        return _r("licence", ECHEC, "licence %s — %s" % (d.get("statut"), d.get("message")),
                  A_FAIRE_LICENCE)
    sert = "%s (statut %s, instance %s, source %s)" % (
        d.get("message"), d.get("statut"), d.get("instance_id") or "?", d.get("source") or "?")
    manque, geste = _cle_versionnee(ctx)
    if manque:
        return _r("licence", ECHEC, "%s ; mais %s" % (sert, manque), geste)
    return _r("licence", OK, sert)


def _c_version(ctx):
    marqueur = applier.read_marker(ctx.root)
    v = marqueur.get("core_version")
    if not v:
        return _r("version", ECHEC, "aucune version du core posée dans %s" % applier.MARKER,
                  "installe le core (les commandes de la page du lien d'invitation)")
    sync = marqueur.get("sync") if isinstance(marqueur.get("sync"), dict) else {}
    retenu = sync.get("held") if isinstance(sync.get("held"), dict) else None
    if retenu:
        return _r("version", ECHEC, "core %s ; la descente de %s est RETENUE : %s"
                  % (v, retenu.get("version") or "?", retenu.get("reason") or "?"),
                  "lis python3 -m core.sync status, lève la cause, puis python3 -m core.sync sync")
    latest = marqueur.get("core_latest") if isinstance(marqueur.get("core_latest"), dict) else {}
    derniere = latest.get("version")
    return _r("version", OK, "core %s%s, rien de retenu"
              % (v, " (dernière connue %s)" % derniere if derniere and derniere != v else ""))


def _c_crochet(ctx):
    if not ctx.depot():
        return _pas_un_depot("crochet")
    code, sortie = ctx.git(["config", "--get", "core.hooksPath"])
    valeur = sortie if code == 0 else ""
    a_faire = ("python3 -m core.sync sync le branche ; à la main : git config core.hooksPath "
               "%s && chmod +x %s/pre-commit" % (guard.HOOKS_DIR, guard.HOOKS_DIR))
    if valeur != guard.HOOKS_DIR:
        return _r("crochet", ECHEC, "%s, pas %s : aucun commit n'est contrôlé sur cet ordinateur"
                  % ("core.hooksPath vaut « %s »" % valeur if valeur
                     else "core.hooksPath n'est pas défini", guard.HOOKS_DIR), a_faire)
    hook = ctx.root / guard.HOOKS_DIR / "pre-commit"
    if not hook.is_file():
        return _r("crochet", ECHEC, "%s/pre-commit absent" % guard.HOOKS_DIR, a_faire)
    if not os.access(str(hook), os.X_OK):
        return _r("crochet", ECHEC, "%s/pre-commit n'est pas exécutable : git l'ignore sans "
                  "rien dire" % guard.HOOKS_DIR, a_faire)
    return _r("crochet", OK, "core.hooksPath = %s, pre-commit exécutable" % guard.HOOKS_DIR)


def _c_harnais(ctx):
    if not ctx.depot():
        return _pas_un_depot("harnais")
    a_faire = "lance python3 -m core.gate check et suis chaque « À faire »"
    try:
        code, sortie, erreurs = ctx.lancer(
            ["-m", "core.gate", "check", "--json", "--root", str(ctx.root)], DELAI_HARNAIS_S)
    except subprocess.TimeoutExpired:
        return _r("harnais", ECHEC, "le harnais n'a pas répondu en %d s" % DELAI_HARNAIS_S, a_faire)
    try:
        rapport = json.loads(sortie)
    except ValueError:
        rapport = None
    if code == 0 and isinstance(rapport, dict):
        avert = sum(1 for f in rapport.get("findings") or [] if f.get("level") == "warning")
        return _r("harnais", OK, "aucun refus (%d avertissement(s), base %s)"
                  % (avert, rapport.get("base") or "?"))
    if code == 1 and isinstance(rapport, dict):
        refus = [f for f in rapport.get("findings") or [] if f.get("level") == "block"]
        lignes = ["%s — %s" % (f.get("path") or "?", f.get("message") or "?") for f in refus[:5]]
        if len(refus) > 5:
            lignes.append("… et %d autre(s)" % (len(refus) - 5))
        todo = refus[0].get("todo") if refus and refus[0].get("todo") else None
        return _r("harnais", ECHEC, "%d refus : %s" % (len(refus), " ; ".join(lignes)),
                  todo and "%s (%s)" % (todo, a_faire) or a_faire)
    return _r("harnais", ECHEC, "le harnais ne tourne pas (sortie %s) : %s"
              % (code, _derniere_ligne(erreurs) or _derniere_ligne(sortie) or "sans message"),
              a_faire + _module_absent(erreurs, ctx))


def _fichiers_env(noms):
    """Les fichiers d'environnement parmi des chemins suivis — ceux que le
    harnais refuse : `.env`, `.env.*`, hors `*.example`."""
    out = []
    for n in noms:
        base = n.rsplit("/", 1)[-1]
        if (base == ".env" or base.startswith(".env.")) and not base.endswith(".example"):
            out.append(n)
    return out


def _c_env_non_suivi(ctx):
    if not ctx.depot():
        return _pas_un_depot("env_non_suivi")
    code, sortie = ctx.git(["ls-files", "--error-unmatch", _config.ENV_FICHIER])
    if code is None:
        return _r("env_non_suivi", ECHEC, "git ne répond pas (%s)" % sortie,
                  "installe git, puis relance")
    suivis = [_config.ENV_FICHIER] if code == 0 else []
    # `-z` : sans lui, git écrit un nom accentué entre guillemets, en octal.
    code_tous, tous = ctx.git(["ls-files", "-z"])
    if code_tous == 0:
        suivis = sorted(set(suivis) | set(_fichiers_env(tous.split("\0"))))
    if suivis:
        return _r("env_non_suivi", ECHEC,
                  "suivi(s) par git : %s — ses secrets sont dans l'historique" % ", ".join(suivis),
                  "git rm --cached %s, vérifie que .gitignore les couvre, commit ; puis change "
                  "chaque secret qu'ils contenaient (l'historique les garde)" % " ".join(suivis))
    if (ctx.root / _config.ENV_FICHIER).exists():
        code_ign, _ = ctx.git(["check-ignore", "-q", _config.ENV_FICHIER])
        if code_ign == 1:
            return _r("env_non_suivi", ECHEC,
                      "%s n'est pas suivi mais n'est pas ignoré : un git add -A l'embarquerait"
                      % _config.ENV_FICHIER, "ajoute la ligne « .env » à .gitignore")
    return _r("env_non_suivi", OK, "%s hors de git" % _config.ENV_FICHIER)


def _c_env_prepare(ctx):
    """Chaque nom que `.env.example` déclare est posé dans le `.env` du
    poste — vide s'il le faut : c'est le fichier que le client remplit dans
    son éditeur (`core.secret ouvrir`), et un nom absent n'y attend
    personne. Seuls les NOMS du `.env` se lisent, jamais une valeur."""
    declares = secret.declarees(ctx.root)
    if not declares:
        return _r("env_prepare", NON_MESURE, "pas de %s : la liste des variables n'est pas "
                  "déclarée" % secret.EXEMPLE)
    presents = set(_config.lire_env(ctx.root))
    # Un nom obsolète qu'un ancien modèle déclare encore n'est pas attendu :
    # `preparer` ne le pose jamais.
    manquent = [n for n in declares if n not in presents and n not in secret.OBSOLETES]
    if manquent:
        return _r("env_prepare", ECHEC, "absente(s) du %s de cet ordinateur : %s"
                  % (_config.ENV_FICHIER, ", ".join(manquent)),
                  "python3 -m core.secret preparer les ajoute, vides, sans toucher à une valeur ; "
                  "puis python3 -m core.secret ouvrir, pour que le client les remplisse")
    return _r("env_prepare", OK, "%d variable(s) déclarée(s), toutes dans %s"
              % (len(declares), _config.ENV_FICHIER))


def _reglages_illisibles(cle, e):
    return _r(cle, ECHEC, str(e), "corrige .doctrine.json (un JSON valide)")


def _c_profils(ctx):
    try:
        profils = ctx.reglages().get("profils") or {}
    except _config.ConfigError as e:
        return _reglages_illisibles("profils", e)
    if profils:
        return _r("profils", OK, "%d profil(s) : %s" % (len(profils), ", ".join(sorted(profils))))
    return _r("profils", ECHEC, "aucun profil dans .doctrine.json",
              "déclare au moins un profil (un niveau de droits, un utilisateur SQL non "
              "nominatif) : \"profils\": {\"<nom>\": {\"url_env\": \"BI_DB_<NOM>\", "
              "\"label\": \"…\"}}")


def _sans_identifiants(url):
    """L'adresse d'un dépôt distant sans ce qui précède `@` (un jeton y vit parfois)."""
    try:
        u = urlsplit(url)
        if u.scheme and u.hostname:
            return _adresse(u)
    except ValueError:
        return "?"
    return url.rpartition("@")[2] if "@" in url else url


def _adresse(u):
    """`u` (`urlsplit`) refaite de son schéma, de son hôte, de son port et de
    son chemin. `ValueError` si le port n'est pas un nombre."""
    hote = "[%s]" % u.hostname if ":" in u.hostname else u.hostname
    return "%s://%s%s%s" % (u.scheme, hote, ":%d" % u.port if u.port else "", u.path)


def _lire_adresse(url):
    """(schéma, hôte, adresse à contacter), ou trois textes vides. C'est l'hôte
    jugé qui se contacte, jamais le texte reçu : « http://[::1].exemple » se
    découpe en « ::1 », et se contacterait ailleurs."""
    try:
        u = urlsplit(url or "")
        if u.scheme in ("http", "https") and u.hostname:
            return u.scheme, u.hostname, _adresse(u).rstrip("/")
    except ValueError:
        pass
    return "", "", ""


def _c_forge(ctx):
    if not ctx.depot():
        return _pas_un_depot("forge")
    code, sortie = ctx.git(["remote", "get-url", "origin"])
    if code == 0 and sortie:
        return _r("forge", OK, "origin : %s" % caviarder(_sans_identifiants(sortie), ctx))
    return _r("forge", ECHEC, "aucun dépôt distant « origin »",
              "crée le dépôt dans la forge de l'entreprise, puis git remote add origin <adresse> "
              "&& git push -u origin main")


def _c_workflow(ctx):
    if (ctx.root / WORKFLOW).is_file():
        return _r("workflow", OK, "%s présent" % WORKFLOW)
    return _r("workflow", ECHEC, "%s absent : les push ne sont pas contrôlés en CI" % WORKFLOW,
              "python3 -m core.sync sync l'ajoute (fichier du core), puis commit et push")


def _c_instance_md(ctx):
    f = ctx.root / INSTANCE_MD
    try:
        n = f.read_text(encoding="utf-8").count(ADAPTER)
    except OSError:
        return _r("instance_md", ECHEC, "%s absent" % INSTANCE_MD,
                  "python3 -m core.sync sync l'instancie depuis son gabarit")
    if n == 0:
        return _r("instance_md", OK, "aucun %s dans %s" % (ADAPTER, INSTANCE_MD))
    # « hypothèse » nomme ce qu'on a déduit ou supposé ; ce que personne ne
    # sait n'en est pas une : l'écrire en hypothèse, c'est inventer (loi 6).
    # Sans réponse, le marqueur reste, et ce contrôle avec lui : la section
    # se montre « à remplir », ce qu'elle est.
    return _r("instance_md", ECHEC, "%d %s restent dans %s" % (n, ADAPTER, INSTANCE_MD),
              "écris en base (genre cadre, au titre de la section) chaque section marquée %s : ce "
              "qui est su, avec sa nature et sa provenance ; ce que tu as déduit, « hypothèse », "
              "daté ; ce que personne ne sait, demande-le au rôle qui en décide — sans réponse, le "
              "%s reste, jamais une hypothèse que personne n'a formulée ; puis %s --oui remplace "
              "dans le fichier chaque section déjà en base par un renvoi — là où le fichier dit un "
              "autre texte que la base, il s'arrête et dit quoi faire"
              % (ADAPTER, ADAPTER, IMPORTER))



def _section_organisation(texte):
    """Le corps de la section « L'organisation », jusqu'au titre suivant de
    même rang — ou None si le cadre ne la porte pas."""
    m = _TITRE_ORGANISATION.search(texte)
    if not m:
        return None
    suite = texte[m.end():]
    fin = _TITRE_SUIVANT.search(suite)
    return suite[:fin.start()] if fin else suite


def _organisation_en_base(ctx):
    """(vrai, None) quand la base porte, en vigueur, la section
    « L'organisation » du cadre — son ancre, `doctrine_core.ancre_de_section`,
    une entrée de genre cadre : une autre, écrite là avant la réserve de
    `cadre/`, ne la porte pas ; (faux, raison) sinon. Mesuré par la CLI de
    la doctrine, lancée DANS l'instance (sa fabrique de connexion, sa base
    méta) ; rien de son texte n'entre dans le détail."""
    dc = _doctrine_core()
    ancre = dc.ancre_de_section(SECTION_ORGANISATION)
    try:
        code, sortie, erreurs = ctx.lancer(
            ["-m", "core.doctrine_core", "--root", str(ctx.root), "--json", "lire", "--ancre",
             ancre], DELAI_HTTP_S * 4)
    except subprocess.TimeoutExpired:
        return False, "la base méta n'a pas répondu en %d s" % (DELAI_HTTP_S * 4)
    try:
        lu = json.loads(sortie) if code == 0 else None
    except ValueError:
        lu = None
    if not isinstance(lu, dict):
        return False, ("la base méta n'a pas pu être lue (sortie %s) : %s%s"
                       % (code, _derniere_ligne(erreurs) or "sans message",
                          _module_absent(erreurs, ctx)))
    entrees = lu.get("entrees")
    if not any(isinstance(e, dict) and e.get("genre") == dc.CADRE
               for e in (entrees if isinstance(entrees, list) else ())):
        return False, "aucune section du cadre en vigueur sur %s" % ancre
    return True, None


def _c_organisation(ctx):
    """L'organisation est écrite dans le cadre : la section « L'organisation »,
    en vigueur EN BASE (genre cadre) — ou encore dans `docs/00-instance.md`,
    présente, remplie, sans `[ADAPTER]`, tant que l'import ne l'a pas
    passée. C'est
    elle que suivent les onglets, quand le cockpit s'ouvre aux équipes,
    après l'installation. Son contenu ne se juge pas ici : des rôles,
    jamais un nom, c'est la relecture de l'agent."""
    dc = _doctrine_core()
    a_faire = ("écris en base la section « %s » du cadre (genre cadre, ancre %s) : les unités "
               "de l'entreprise — business units, directions, équipes — et le rôle qui dirige "
               "chacune, jamais un nom ; les onglets du cockpit la suivent"
               % (SECTION_ORGANISATION, dc.ancre_de_section(SECTION_ORGANISATION)))
    try:
        corps = _section_organisation((ctx.root / INSTANCE_MD).read_text(encoding="utf-8"))
    except OSError:
        corps = None
    lignes = [x for x in (corps or "").splitlines() if x.strip()]
    if lignes and ADAPTER not in (corps or "") and not all(dc.est_pointeur(x) for x in lignes):
        return _r("organisation", OK, "la section « %s » est écrite dans %s (%d ligne(s))"
                  % (SECTION_ORGANISATION, INSTANCE_MD, len(lignes)))
    # Absente du fichier, à remplir, ou passée (son pointeur) : la base le dit.
    en_base, raison = _organisation_en_base(ctx)
    if en_base:
        return _r("organisation", OK, "la section « %s » est en base" % SECTION_ORGANISATION)
    if corps is None:
        au_fichier = "aucune section « %s » dans %s" % (SECTION_ORGANISATION, INSTANCE_MD)
    elif ADAPTER in corps:
        au_fichier = ("la section « %s » de %s contient encore %d %s"
                      % (SECTION_ORGANISATION, INSTANCE_MD, corps.count(ADAPTER), ADAPTER))
    elif not lignes:
        au_fichier = "la section « %s » de %s est vide" % (SECTION_ORGANISATION, INSTANCE_MD)
    else:
        au_fichier = ("la section « %s » de %s renvoie à la base"
                      % (SECTION_ORGANISATION, INSTANCE_MD))
    return _r("organisation", ECHEC, "%s ; en base : %s" % (au_fichier, raison), a_faire)


def _doctrine_core():
    """Le moteur de la doctrine, chargé à l'appel : deux contrôles le lisent
    (`organisation`, `doctrine_vivante`)."""
    from . import doctrine_core
    return doctrine_core


def _pluriel(n, mot):
    return "%d %s%s" % (n, mot, "s" if n > 1 else "")


def _appelle_la_fusion(arbre):
    """Vrai si l'arbre porte un APPEL à l'un de `APPELS_CONSOLE`
    (`server_core.console_sql(…)`, ou le nom seul) : un nom dans une chaîne,
    un commentaire ou une docstring n'appelle rien, un nom qu'on n'appelle
    pas non plus."""
    for n in ast.walk(arbre):
        if isinstance(n, ast.Call):
            f = n.func
            nom = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) \
                else None
            if nom in APPELS_CONSOLE:
                return True
    return False


def _definit_le_linter(arbre):
    """Vrai si le module DÉFINIT `check` à son premier niveau : c'est le
    linter (`bi/doctrine.py`), pas une console qui le consulte."""
    return any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == LINTER
               for n in getattr(arbre, "body", ()))


def _sert_la_console(arbre):
    """Vrai si l'arbre sert la console SQL : il déclare la route que lit le
    front (`/api/sql/query`), ou il consulte le linter de l'instance — un
    appel `check(…)`, l'attribut `doctrine.check`, un import de `check`
    (`from bi.doctrine import check`). Le linter lui-même (le module qui
    définit `check`) ne se consulte pas : ses propres appels ne font pas une
    console."""
    linter = _definit_le_linter(arbre)
    for n in ast.walk(arbre):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) \
                and n.value.rstrip("/") == ROUTE_CONSOLE:
            return True
        if linter:
            continue
        if isinstance(n, ast.Attribute) and n.attr == LINTER \
                and isinstance(n.value, ast.Name) and n.value.id == "doctrine":
            return True
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == LINTER:
            return True
        if isinstance(n, ast.ImportFrom) and any(a.name == LINTER for a in n.names):
            return True
    return False


def _console(ctx):
    """→ (état, ce qui est dit, à faire) de la console SQL de l'instance —
    TOUS les fichiers de `bi/`, sous-dossiers compris (`bi/**/*.py`), lus
    dans leur arbre syntaxique, jamais exécutés :

    - `ok` : un fichier APPELLE `server_core.console_sql`, ou
      `analyse_console` (`APPELS_CONSOLE`) ;
    - `echec` : sinon, un `bi/server.py` présent (il se tient pour la
      console : le squelette l'y pose), ou un fichier qui sert la console
      ailleurs (`_sert_la_console` : la route `/api/sql/query`, le linter
      consulté) — l'import lui ôterait les pièges en base ; ou un fichier
      ne se lit pas, et la console ne se mesure pas (il pourrait en être
      une) ;
    - `non_mesure` : `bi/` absent, ou ni `bi/server.py` ni console ailleurs
      dans `bi/` — rien à mesurer, ce n'est pas un échec."""
    dossier = ctx.root / BI
    if not dossier.is_dir():
        return NON_MESURE, "bi/ absent", None
    serveur = ctx.root / SERVEUR
    consoles, illisibles = [], []
    serveur_nu = False              # bi/server.py présent, sans console reconnue
    for f in sorted(dossier.rglob("*.py")):
        rel = f.relative_to(ctx.root).as_posix()
        try:
            arbre = ast.parse(f.read_text(encoding="utf-8"), filename=rel)
        except (OSError, UnicodeDecodeError, SyntaxError, ValueError, RecursionError,
                MemoryError) as e:
            illisibles.append("%s (%s)" % (rel, type(e).__name__))
            continue
        if _appelle_la_fusion(arbre):
            return OK, None, None
        if _sert_la_console(arbre):
            consoles.append(rel)
        elif f == serveur:
            serveur_nu = True
    fautes = []
    if serveur_nu:
        fautes.append("%s n'appelle pas server_core.console_sql : c'est lui, quand il existe, la "
                      "console SQL de l'instance, et elle n'afficherait plus les pièges en base"
                      % SERVEUR)
    if consoles:
        fautes.append("%s sert la console SQL sans appeler server_core.console_sql : elle "
                      "n'afficherait plus les pièges en base" % ", ".join(consoles))
    if fautes:
        return ECHEC, " ; ".join(fautes), MIGRATION_CONSOLE
    if illisibles:
        return (ECHEC, "%s est illisible : la console SQL n'a pas pu être vérifiée"
                % ", ".join(illisibles),
                "corrige ce fichier, ou relance le vérificateur avec l'interpréteur de "
                "l'instance (.venv/bin/python -m core.verifier)")
    return (NON_MESURE, "aucune console dans bi/ (ni %s, ni la route %s, ni un appel au linter : "
            "check, doctrine.check)" % (SERVEUR, ROUTE_CONSOLE), None)


def _c_doctrine_vivante(ctx):
    """La doctrine a quitté les fichiers : ce que l'import déplacerait encore
    (`doctrine_core.plan_import`, qui lit les fichiers et n'écrit rien) est
    vide — aucune section (le cadre, le vocabulaire, les pièges) ne porte de
    contenu hors [ADAPTER], pointeur et pièges gardés (cités par une
    détection), le journal n'a plus de ligne réelle. Un refus du plan se
    nomme — sauf un domaine introuvable quand « Qui décide de quoi » ne
    garde que son pointeur : l'import le lit en base. Et la console SQL
    rappelle les pièges
    en base (`_console` : un fichier de `bi/` appelle `console_sql` ; sans
    lui, un `bi/server.py` présent échoue) : sans elle, les pièges
    importés disparaîtraient de la console. Ni `bi/server.py` ni console
    ailleurs dans `bi/` : elle n'est pas mesurée, et le contrôle se juge sur
    le reste (le détail le dit)."""
    try:
        demo = ctx.demo()
    except _config.ConfigError as e:
        return _reglages_illisibles("doctrine_vivante", e)
    if demo:
        return _r("doctrine_vivante", NON_MESURE,
                  "démonstration : la base de démonstration n'est pas gardée — la doctrine (cadre, "
                  "vocabulaire, pièges, décisions) passe en base dès que l'entrepôt est en service "
                  "et que le premier compte existe (étape 2)")
    etat_console, console, a_faire_console = _console(ctx)
    plan = _doctrine_core().plan_import(ctx.root)
    entrees = plan.get("entrees") or []
    if not entrees and etat_console != ECHEC:
        gardes = len(plan.get("gardes") or [])
        reste = ""
        if gardes == 1:
            reste = " ; 1 piège reste dans le fichier : une détection de bi/doctrine.py le cite"
        elif gardes:
            reste = (" ; %d pièges restent dans le fichier : des détections de bi/doctrine.py "
                     "les citent" % gardes)
        if etat_console == NON_MESURE:
            reste += " ; console SQL non vérifiée : %s" % console
        # Un linter qui lit ses pièges ailleurs : l'écart se dit ici aussi.
        if _doctrine_core().NOTE_LINTER_AILLEURS in (plan.get("notes") or ()):
            reste += (" ; bi/doctrine.py lit ses pièges dans un autre fichier : ils restent hors "
                      "de la base (un écart à CLAUDE.md, § 3)")
        return _r("doctrine_vivante", OK,
                  "rien à importer des fichiers : aucune section de %s n'a de contenu hors %s et "
                  "renvoi, %s n'a plus de ligne%s"
                  % (INSTANCE_MD, ADAPTER, JOURNAL_MD, reste))
    if not entrees:
        return _r("doctrine_vivante", ECHEC, console, a_faire_console)
    par_section = {}
    for e in entrees:
        if e.get("section") != "journal":
            titre = e.get("section_titre") or "?"
            par_section[titre] = par_section.get(titre, 0) + 1
    ou = []
    if par_section:
        ou.append("%s (%s)" % (INSTANCE_MD, ", ".join(
            "%s : %d" % (titre, n) for titre, n in par_section.items())))
    if plan.get("journal"):
        ou.append("%s (%s)" % (JOURNAL_MD, _pluriel(plan["journal"], "ligne")))
    detail = "la doctrine est encore dans les fichiers : %s à importer — %s" % (
        _pluriel(len(entrees), "entrée"), " ; ".join(ou))
    # « Qui décide de quoi » passée en base : le plan lu ici, sans la base,
    # n'y trouve plus le domaine d'une ligne du journal — l'import, lui, le
    # lit en base. Ce refus-là ne se dit pas ici : son plan le jugera.
    qui_en_base = any(s.get("role") == "qui_decide" and s.get("etat") == "en_base"
                      for s in _doctrine_core().sections(ctx.root))
    refus = [x.get("ancre") or "?" for x in plan.get("erreurs") or []
             if not (qui_en_base and str(x.get("erreur") or "").startswith("domaine :"))]
    # Des entrées qu'une règle automatique a réglées (co-décidée, précision
    # écartée…) : --oui exige --relu, une fois relues avec le client.
    n_relire = sum(1 for e in entrees if e.get("a_relire"))
    oui = "--oui" if not n_relire else (
        "--oui --relu <l'empreinte que le plan affiche>, une fois %s" % (
            "relue avec le client l'entrée que le plan marque ↳" if n_relire == 1
            else "relues avec le client les %d entrées que le plan marque ↳" % n_relire))
    if refus:
        a_faire = ("%s (le plan, rien n'est enregistré) : corrige d'abord dans le fichier %s qu'il "
                   "refuse (%s%s), puis la même commande avec %s"
                   % (IMPORTER, "l'entrée" if len(refus) == 1 else "les %d entrées" % len(refus),
                      ", ".join(refus[:3]), ", …" if len(refus) > 3 else "", oui))
    else:
        a_faire = ("%s (le plan, rien n'est enregistré), puis la même commande avec %s"
                   % (IMPORTER, oui))
    if etat_console == ECHEC:
        # La console d'abord : importée avant, elle perdrait les pièges.
        detail, a_faire = console + " ; " + detail, a_faire_console + " ; puis " + a_faire
    return _r("doctrine_vivante", ECHEC, detail, a_faire)


def _kpis_calibration(ctx):
    """(liste des KPI, erreur) de `calibration.json` — erreur None si lisible."""
    try:
        return calibration_core.load(ctx.root)["kpis"], None
    except FileNotFoundError:
        return None, "absent"
    except Exception as e:  # noqa: BLE001 — JSON cassé
        return None, "illisible (%s: %s)" % (type(e).__name__, e)


def _c_calibration(ctx):
    kpis, erreur = _kpis_calibration(ctx)
    fichier = calibration_core.CONFIG_FILE
    if erreur == "absent":
        return _r("calibration", NON_MESURE, "%s absent : rien à rejouer" % fichier)
    if erreur:
        return _r("calibration", ECHEC, "%s %s" % (fichier, erreur), "corrige %s" % fichier)
    if not kpis:
        return _r("calibration", NON_MESURE, "aucun KPI dans %s : rien à rejouer" % fichier)
    a_faire = "lance python3 -m core.calibration_core replay et lis chaque ligne"
    try:
        code, sortie, erreurs = ctx.lancer(
            ["-m", "core.calibration_core", "replay", "--json", "--root", str(ctx.root)],
            DELAI_CALCUL_S)
    except subprocess.TimeoutExpired:
        return _r("calibration", ECHEC, "le rejeu n'a pas répondu en %d s" % DELAI_CALCUL_S,
                  a_faire)
    try:
        res = json.loads(sortie)
    except ValueError:
        res = None
    if code == 0:
        return _r("calibration", OK, "rejeu à 0 : %d KPI réconcilié(s)"
                  % (res.get("ok", len(kpis)) if isinstance(res, dict) else len(kpis)))
    if isinstance(res, dict):
        fautifs = [it for it in res.get("items") or [] if it.get("status") != "ok"]
        lignes = ["%s %s (%s)" % (it.get("key") or "?", it.get("status") or "?",
                                  _derniere_ligne(it.get("message")) or "sans message")
                  for it in fautifs[:5]]
        if res.get("message"):
            lignes.append(res["message"])
        detail = "rejeu %s (sortie %s) : %s" % (res.get("status") or "?", code,
                                                 " ; ".join(lignes) or "sans détail")
        if code == 1:
            a_faire = ("un chiffre a dérivé : cherche l'erreur d'abord dans la requête (un "
                       "périmètre oublié, un mois partiel, des comptes de test) ; si l'activité a "
                       "vraiment changé, mesure à nouveau, change la date et note la décision")
        else:
            a_faire = ("un KPI n'a pas pu être rejoué : hook de calcul ou entrepôt injoignable "
                       "— " + a_faire)
        return _r("calibration", ECHEC, detail, a_faire + _module_absent(erreurs + sortie, ctx))
    return _r("calibration", ECHEC, "le rejeu ne tourne pas (sortie %s) : %s"
              % (code, _derniere_ligne(erreurs) or "sans message"),
              a_faire + _module_absent(erreurs, ctx))


def _reelle(kpi):
    """Une entrée de calibration qui n'est pas le gabarit : la note du
    gabarit dit « EXEMPLE à remplacer ». La règle cherche le mot dans toute
    la note, casse ignorée : une vraie entrée dont la note dit « par
    exemple » n'est pas réelle non plus — une telle note se reformule."""
    return "exemple" not in str(kpi.get("note") or "").lower()


def _c_calibration_reelle(ctx):
    kpis, erreur = _kpis_calibration(ctx)
    fichier = calibration_core.CONFIG_FILE
    if erreur:
        return _r("calibration_reelle", ECHEC, "%s %s" % (fichier, erreur),
                  "écris %s : trois à cinq chiffres réconciliés par deux chemins" % fichier)
    reels = [k for k in kpis if _reelle(k)]
    if reels:
        return _r("calibration_reelle", OK, "%d chiffre(s) de référence dans %s"
                  % (len(reels), fichier))
    return _r("calibration_reelle", ECHEC,
              "aucun chiffre réconcilié dans %s%s" % (fichier, " (seul l'exemple du gabarit)"
                                                      if kpis else ""),
              "réconcilie trois à cinq chiffres avec la finance (deux chemins, une période, une "
              "tolérance) et écris-les dans %s" % fichier)


def _c_cycle(ctx):
    try:
        demo = ctx.demo()
    except _config.ConfigError as e:
        return _reglages_illisibles("cycle", e)
    if demo:
        return _r("cycle", NON_MESURE, "démonstration : aucune source n'est branchée")
    a_faire = "lance python3 -m core.cycle --json et lis chaque étape"
    try:
        code, sortie, erreurs = ctx.lancer(
            ["-m", "core.cycle", "--json", "--root", str(ctx.root)], DELAI_CALCUL_S)
    except subprocess.TimeoutExpired:
        return _r("cycle", ECHEC, "le cycle n'a pas répondu en %d s" % DELAI_CALCUL_S, a_faire)
    try:
        res = json.loads(sortie)
    except ValueError:
        res = None
    if not isinstance(res, dict):
        return _r("cycle", ECHEC, "le cycle ne rend pas de compte rendu (sortie %s) : %s"
                  % (code, _derniere_ligne(erreurs) or "sans message"),
                  a_faire + _module_absent(erreurs, ctx))
    erreurs_cycle = res.get("erreurs") or []
    sante = res.get("sante")
    if not erreurs_cycle and sante == "ok":
        return _fraicheur(ctx, res)
    manques = []
    if sante != "ok":
        manques.append("santé %s" % sante)
    manques.extend(erreurs_cycle[:5])
    if sante == "non mesurée":
        a_faire = ("déclare conn_factory dans .doctrine.json (la connexion à la base méta) "
                   "et fais tourner le worker : la santé se mesure dans run_log")
    elif sante in ("alert", "unknown"):
        a_faire = ("la synchro ne tourne pas, ou pas assez souvent : fais tourner le worker "
                   "(python -m etl.scheduler) et lis run_log")
    return _r("cycle", ECHEC, " ; ".join(str(m) for m in manques),
              a_faire + _module_absent(" ".join(str(m) for m in erreurs_cycle), ctx))


def _fraicheur(ctx, res):
    """Le cycle sans erreur et la santé `ok` — ce qui ne suffit pas : la
    santé ne compte pas une table absente (le worker n'est peut-être jamais
    passé) et ne mesure rien sans source critique. La preuve de l'étape 3
    est « la fraîcheur de la source critique est mesurée » : il faut donc
    `freshness_source` déclaré ET une synchro réussie de cette source dans
    `run_log` (`fraicheur_h` du cycle)."""
    try:
        source = str(ctx.reglages().get("freshness_source") or "").strip()
    except _config.ConfigError as e:
        return _reglages_illisibles("cycle", e)
    if not source:
        return _r("cycle", ECHEC, "freshness_source absent de .doctrine.json : la fraîcheur "
                  "de la source critique n'est pas mesurée",
                  "déclare freshness_source dans .doctrine.json (le nom de la source critique "
                  "tel qu'il s'écrit dans run_log.source)")
    fraicheur = res.get("fraicheur_h")
    if not isinstance(fraicheur, (int, float)) or isinstance(fraicheur, bool):
        return _r("cycle", ECHEC, "aucune synchro réussie de « %s » dans run_log : fraîcheur "
                  "non mesurée" % caviarder(source, ctx),
                  "fais tourner le worker une fois : .venv/bin/python -m etl.scheduler --once, "
                  "puis relance")
    return _r("cycle", OK, "santé ok · fraîcheur de « %s » : %s h · calibration %s · "
              "télémétrie %s" % (caviarder(source, ctx), fraicheur, res.get("calibration"),
                                 res.get("telemetrie")))



# Le registre de l'instance, chargé DANS l'instance (son interpréteur, sa
# racine, son `.env`) : ses onglets, ses erreurs de chargement, et pour
# chaque carte son onglet et ses sources — rien d'autre ne sort.
_REGISTRE = (
    "import json\n"
    "from bi import registry as r\n"
    "k, e, _ = r.load_kpis()\n"
    "print(json.dumps({'onglets': [t[0] for t in getattr(r, 'TABS', ())],\n"
    "                  'erreurs': [str(x) for x in e],\n"
    "                  'cartes': [{'onglet': c.get('tab'),\n"
    "                              'sources': [str(x) for x in c.get('sources') or ()]}\n"
    "                             for c in k]}))\n")


def _lit_l_entrepot(source):
    """Une source déclarée qui n'est ni la démonstration (`main`), ni une
    table de la base méta (`meta:<table>`), ni une déclaration difforme
    (`!difforme`)."""
    if source.strip().startswith("meta:"):
        return False
    schema = source.split(".", 1)[0].strip()
    return bool(schema) and schema != SCHEMA_DEMO and not schema.startswith("!")


def _c_onglets(ctx):
    """Le premier tableau est du code, sur l'entrepôt (étape 4) : la
    démonstration éteinte, le registre chargé sans erreur, au moins un
    onglet, et pour chaque onglet de `TABS` au moins une carte dont les
    `SOURCES` déclarées lisent l'entrepôt. Une carte sans `SOURCES` ne
    compte pas : ce qu'elle lit ne se sait pas, et la visibilité non plus."""
    try:
        demo = ctx.demo()
    except _config.ConfigError as e:
        return _reglages_illisibles("onglets", e)
    if demo:
        return _r("onglets", ECHEC, "\"demo\": true dans .doctrine.json : les onglets montrent des "
                                    "chiffres inventés",
                  "passe \"demo\" à false (l'entrepôt est en service depuis l'étape 2), puis écris "
                  "les cartes du premier tableau sur l'entrepôt")
    a_faire = ("charge le registre : .venv/bin/python -c 'from bi.registry import load_kpis; "
               "print(load_kpis()[1])', et lis chaque erreur")
    try:
        code, sortie, erreurs = ctx.lancer(["-c", _REGISTRE], DELAI_REGISTRE_S)
    except subprocess.TimeoutExpired:
        return _r("onglets", ECHEC, "le registre ne s'est pas chargé en %d s" % DELAI_REGISTRE_S,
                  a_faire)
    try:
        res = json.loads(_derniere_ligne(sortie)) if code == 0 else None
    except ValueError:
        res = None
    if not isinstance(res, dict):
        return _r("onglets", ECHEC, "le registre ne se charge pas (sortie %s) : %s"
                  % (code, _derniere_ligne(erreurs) or "sans message"),
                  a_faire + _module_absent(erreurs, ctx))
    fautes = [str(x) for x in res.get("erreurs") or []]
    if fautes:
        return _r("onglets", ECHEC, "%d erreur(s) de chargement du registre : %s"
                  % (len(fautes), " ; ".join(fautes[:3])),
                  "corrige chaque erreur (bi/registry.py, bi/kpis/) : le cockpit les montre aux "
                  "superadmins")
    onglets = [str(o) for o in res.get("onglets") or []]
    if not onglets:
        return _r("onglets", ECHEC, "aucun onglet dans bi/registry.py (TABS)",
                  "déclare l'onglet du premier tableau dans TABS et sa porte dans PORTES, et "
                  "place-y ses cartes : un module KPI par carte")
    servis = set()
    for c in res.get("cartes") or []:
        sources = [x for x in (c.get("sources") or []) if isinstance(x, str)]
        if sources and all(_lit_l_entrepot(x) for x in sources):
            servis.add(c.get("onglet"))
    vides = [o for o in onglets if o not in servis]
    if vides:
        return _r("onglets", ECHEC, "%d onglet(s) sans carte qui lit l'entrepôt : %s"
                  % (len(vides), ", ".join(vides[:8]) + (" …" if len(vides) > 8 else "")),
                  "pour chacun, des modules KPI placés dans l'onglet, qui déclarent leurs "
                  "SOURCES (schema.table de l'entrepôt) — ou retire l'onglet du registre")
    return _r("onglets", OK, "%d onglet(s), chacun avec au moins une carte qui lit l'entrepôt"
              % len(onglets))


def _c_demo(ctx):
    try:
        demo = ctx.demo()
    except _config.ConfigError as e:
        return _reglages_illisibles("demo", e)
    if demo:
        return _r("demo", ECHEC, "\"demo\": true dans .doctrine.json : les chiffres sont inventés",
                  "l'entrepôt est en service dès l'étape 2 : passe \"demo\" à false et \"meta_db\" "
                  "au nom de la base méta de l'entrepôt, et retire du registre les modules de "
                  "démonstration")
    return _r("demo", OK, "hors démonstration")


def _c_variables_web(ctx):
    """Les variables que le web lit (`{web}` et `{les deux}` de
    `.env.example`, l'URL de chaque profil, `MCP_OAUTH_SECRET` :
    `deploy_core.variables`) ont une valeur sur ce poste — l'environnement,
    puis le `.env` : c'est de là que l'assistant de déploiement les envoie.
    Une variable marquée facultative peut rester vide ; une variable de
    `secret.OBSOLETES` n'est jamais attendue. Jamais une valeur dans le
    détail : des noms."""
    if not (ctx.root / secret.EXEMPLE).is_file():
        return _r("variables_web", NON_MESURE, "pas de %s : la liste des variables du web "
                  "n'est pas déclarée" % secret.EXEMPLE)
    try:
        reglages = ctx.reglages()
    except _config.ConfigError as e:
        return _reglages_illisibles("variables_web", e)
    attendues = [v for v in deploy_core.variables(ctx.root, {deploy_core.WEB}, reglages)
                 if not v["facultative"]]
    manquent = [v["nom"] for v in attendues if not secret.valeur(v["nom"], ctx.root)[0]]
    if manquent:
        a_faire = ["le client complète .env (une valeur par nom, dans son éditeur ou par "
                   "python3 -m core.secret poser NOM)"]
        if deploy_core.MCP_SECRET in manquent:
            a_faire.append("%s se crée sans s'afficher : python3 -m core.secret generer %s"
                           % (deploy_core.MCP_SECRET, deploy_core.MCP_SECRET))
        return _r("variables_web", ECHEC, "manquent sur cet ordinateur : %s" % ", ".join(manquent),
                  " ; ".join(a_faire))
    return _r("variables_web", OK, "%d variable(s) du web remplie(s) sur cet ordinateur"
              % len(attendues))


def _c_premier_compte(ctx):
    """La base méta porte au moins un superadmin actif, qui entre — sans
    lui, personne n'ouvre les comptes des autres ni n'émet un lien (la même
    mesure que le refus de démarrer du web déployé, lue sur `lister` :
    `entre`, le critère de `comptes_core.nombre_entrants`, ouvert et un mot
    de passe haché). Le premier compte, la personne le crée elle-même sur le
    cockpit en ligne, par le lien d'ouverture (`comptes_core ouverture`).
    Mesuré par la CLI des comptes, lancée DANS l'instance (sa fabrique de
    connexion, sa base méta) ; rien de nominatif dans le détail : des
    nombres."""
    a_faire = ("le cockpit en ligne, puis le lien d'ouverture : .venv/bin/python -m "
               "core.comptes_core ouverture --url https://<adresse du cockpit> — la page "
               "s'ouvre dans le navigateur de la personne, qui y crée le premier compte")
    try:
        code, sortie, erreurs = ctx.lancer(
            ["-m", "core.comptes_core", "--root", str(ctx.root), "--json", "lister"], DELAI_HTTP_S * 4)
    except subprocess.TimeoutExpired:
        return _r("premier_compte", ECHEC, "la base méta n'a pas répondu en %d s"
                  % (DELAI_HTTP_S * 4), "vérifie la base méta (conn_factory de .doctrine.json)")
    try:
        comptes = json.loads(sortie) if code == 0 else None
    except ValueError:
        comptes = None
    if not isinstance(comptes, list):
        return _r("premier_compte", ECHEC, "les comptes n'ont pas pu être lus (sortie %s) : %s"
                  % (code, _derniere_ligne(erreurs) or "sans message"),
                  "la base méta doit répondre (conn_factory de .doctrine.json, BI_DATABASE_URL)"
                  + _module_absent(erreurs, ctx))
    # `entre` : le critère même du refus de démarrer sur la plateforme
    # (`comptes_core.entre`, celui de `nombre_entrants`).
    supers = [c for c in comptes if isinstance(c, dict) and c.get("superadmin") and c.get("entre")]
    if not supers and comptes:
        # Des comptes sans superadmin qui entre : le lien d'ouverture ne
        # vaut que pour une base sans aucun compte — la sortie est au
        # terminal du client (`lien` n'imprime jamais un code à un agent).
        a_faire = ("le client, dans son terminal : .venv/bin/python -m core.comptes_core lien "
                   "--email <email du superadmin> --url https://<adresse du cockpit>, lien suivi "
                   "dans son navigateur (un compte fermé se rouvre d'abord : activer --email "
                   "<email>) — ou superadmin --email <un compte qui se connecte déjà>")
    if not supers:
        # « Actif » ne suffit pas : un superadmin ouvert qui attend son lien
        # n'entre pas — `lister` le montre ouvert, « en attente d'activation ».
        return _r("premier_compte", ECHEC, "aucun superadmin ne peut se connecter (compte ouvert, "
                                           "mot de passe choisi) : %d compte(s) dans la base méta"
                                           % len(comptes), a_faire)
    return _r("premier_compte", OK, "%d compte(s), dont %d superadmin(s) pouvant se connecter"
              % (len(comptes), len(supers)))


class _SansRedirection(urllib.request.HTTPRedirectHandler):
    """Aucune redirection suivie : urllib recopierait `Authorization` vers
    l'hôte de destination, quel qu'il soit (même règle que `sync.bundle`)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OUVREUR = urllib.request.build_opener(_SansRedirection())


def _c_meta(ctx):
    """`/api/meta` du cockpit servi à `ctx.url`. Les comptes sont la seule
    porte du cockpit : la clé d'API que `--cle-env` nomme part dans
    `Authorization: Bearer`, jamais ailleurs, et seulement si la valeur a
    la forme d'un jeton de compte (`_CLE_API`) et que l'hôte est le poste
    local (`_LOCAUX`) ou `deploiement.domaine` de `.doctrine.json`. Sans
    domaine déclaré, seul le poste local la reçoit : vers tout autre hôte,
    le contrôle échoue sans rien envoyer, pas même la requête ; de même
    quand `deploiement.domaine` n'est pas un nom d'hôte seul (`_NOM_HOTE` :
    une URL, un port, un chemin), et le refus dit de l'y écrire seul. Sans
    `--cle-env`, l'adresse n'est pas bornée : rien de secret ne part. Un
    `cle_env` hors de `secret.NOM_RX` est refusé avant toute lecture, quel
    que soit l'appelant : il reviendrait tel quel dans la commande à
    copier."""
    schema, hote, base = _lire_adresse(ctx.url)
    affiche = caviarder(_sans_identifiants(ctx.url or ""), ctx)
    if not hote:
        return _r("meta", ECHEC, "adresse illisible : %s" % affiche,
                  "--url https://<domaine du cockpit>")
    if schema != "https" and hote not in _LOCAUX:
        return _r("meta", ECHEC, "%s n'est pas en https : le cockpit doit l'être" % affiche,
                  "mets le cockpit en https, puis --url https://…")
    en_tetes = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    nature = None
    if ctx.cle_env:
        if not isinstance(ctx.cle_env, str) or not secret.NOM_RX.match(ctx.cle_env):
            return _r("meta", ECHEC, "--cle-env attend un nom de variable (des capitales, "
                      "chiffres et _) : rien n'est lu ni envoyé",
                      "--cle-env <VAR>, la variable qui contient la clé d'API de compte (ex. "
                      "DOCTRINE_CLE_API)")
        v = secret.valeur(ctx.cle_env, ctx.root)[0]
        if not v:
            return _r("meta", ECHEC, "%s absente (ni l'environnement ni .env)" % ctx.cle_env,
                      "le client enregistre la clé d'API : %s"
                      % secret.commande(ctx.cle_env, "aucun", ctx.root))
        if not _CLE_API.fullmatch(v):
            return _r("meta", ECHEC, "%s ne contient pas une clé d'API de compte : rien n'est "
                                     "envoyé" % ctx.cle_env,
                      "--cle-env nomme la variable d'une clé créée dans « Mon compte › Clés "
                      "d'API » : le client l'enregistre (%s), puis --cle-env <VAR>"
                      % secret.commande("<VAR>", "aucun", ctx.root))
        try:
            domaine = (ctx.reglages().get("deploiement") or {}).get("domaine") or ""
        except _config.ConfigError as e:
            return _reglages_illisibles("meta", e)
        if hote not in _LOCAUX and not domaine:
            return _r("meta", ECHEC, "%s n'est pas une adresse locale et .doctrine.json ne déclare "
                      "pas le domaine du cockpit (deploiement.domaine) : la clé n'y est pas "
                      "envoyée" % affiche,
                      "déclare le domaine du cockpit dans .doctrine.json, \"domaine\": "
                      "\"<domaine>\" sous \"deploiement\", puis --url https://<domaine>")
        if hote not in _LOCAUX and not _NOM_HOTE.fullmatch(domaine):
            return _r("meta", ECHEC, "deploiement.domaine (« %s ») n'est pas un nom d'hôte : la "
                                     "clé n'est envoyée qu'à une adresse locale"
                                     % _sans_identifiants(domaine),
                      "écris dans deploiement.domaine de .doctrine.json le nom d'hôte du cockpit, "
                      "seul (bi.exemple.fr : sans https://, port ni chemin), puis --url "
                      "https://<ce nom d'hôte>")
        if hote not in _LOCAUX and hote.rstrip(".") != domaine.lower().rstrip("."):
            return _r("meta", ECHEC, "%s n'est pas le domaine du cockpit (deploiement.domaine : "
                      "%s) : la clé n'y est pas envoyée" % (affiche, domaine),
                      "--url https://%s" % domaine)
        en_tetes["Authorization"] = "Bearer %s" % v
        nature = "clé %s" % ctx.cle_env
    try:
        with _OUVREUR.open(urllib.request.Request(base + "/api/meta", headers=en_tetes),
                           timeout=DELAI_HTTP_S) as r:
            corps = r.read(4 * 1024 * 1024)
            code = r.status
    except urllib.error.HTTPError as e:
        code = e.code
        defi = str((e.headers or {}).get("WWW-Authenticate") or "") if hasattr(e, "headers") else ""
        e.close()
        if code == 401 and defi.lower().startswith("basic"):
            # Le 401 vient d'une porte Basic encore armée par un bi/server.py
            # non migré : une clé d'API n'y passerait pas non plus.
            return _r("meta", ECHEC, "%s/api/meta répond 401 avec une porte Basic : bi/server.py "
                      "n'est pas migré" % affiche.rstrip("/"),
                      "reporte l'item « bi/server.py » de la Migration 0.49.4 (retirer la porte "
                      "Basic), redéploie, puis relance avec --cle-env <VAR>")
        if code in (401, 403):
            return _r("meta", ECHEC, "%s/api/meta répond %s%s" % (
                affiche.rstrip("/"), code, " (avec la %s)" % nature if nature else ""),
                "le cockpit demande un compte : crée une clé d'API (menu du compte → Mon compte → "
                "Clés d'API), le client l'enregistre (%s), puis --cle-env <VAR>"
                % secret.commande("<VAR>", "aucun", ctx.root))
        if 300 <= code < 400:
            return _r("meta", ECHEC, "%s/api/meta redirige (%s)" % (affiche.rstrip("/"), code),
                      "donne l'adresse finale du cockpit (https, sans redirection)")
        return _r("meta", ECHEC, "%s/api/meta répond %s" % (affiche.rstrip("/"), code),
                  "lis les journaux du service web")
    except Exception as e:  # noqa: BLE001 — DNS, TLS, délai
        return _r("meta", ECHEC, "%s injoignable (%s)" % (
            affiche, caviarder(getattr(e, "reason", None) or type(e).__name__, ctx)),
            "vérifie l'adresse, le DNS et que le service tourne")
    try:
        meta = json.loads(corps.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        meta = None
    if not isinstance(meta, dict):
        return _r("meta", ECHEC, "%s/api/meta ne rend pas de JSON (HTTP %s)"
                  % (affiche.rstrip("/"), code), "l'adresse est-elle celle du cockpit ?")
    manquent = [k for k in META_CLES if k not in meta]
    if manquent:
        return _r("meta", ECHEC, "/api/meta ne donne pas %s" % ", ".join(manquent),
                  "le cockpit en ligne est trop ancien ou incomplet : python3 -m core.sync sync, "
                  "puis redéploie")
    if ctx.production and meta.get("demo") is True:
        return _r("meta", ECHEC, "le cockpit en ligne est en démonstration",
                  "déploie une version où \"demo\" vaut false")
    sante = (meta.get("sante") or {}).get("level") if isinstance(meta.get("sante"), dict) else None
    lic = (meta.get("licence") or {}).get("status") if isinstance(meta.get("licence"), dict) \
        else None
    cal = (meta.get("calibration") or {}).get("level") \
        if isinstance(meta.get("calibration"), dict) else None
    return _r("meta", OK, "%s/api/meta répond : santé %s · licence %s · calibration %s · "
              "rapports %s" % (affiche.rstrip("/"), sante or "?", lic or "?", cal or "?",
                               "oui" if meta.get("rapports") else "non"))


# La commande de `droits` : `base_core` ne déclare `--root` que sur ses
# sous-commandes — placé avant le verbe, argparse le refuse (sortie 2). La
# racine suit, dernier argument.
ARGV_DROITS = ("-m", "core.base_core", "verifier", "--json", "--root")


def _c_droits(ctx):
    """Chaque profil, sous son utilisateur SQL, ne lit que ses schémas — le
    juge est `core.base_core verifier`, rejoué DANS l'instance : il relit
    SHOW GRANTS et les bases visibles sous l'URL de chaque profil. Rien de
    nominatif ni de secret dans le détail : des noms de profils, et ce que
    le juge en dit, caviardé."""
    try:
        demo = ctx.demo()
    except _config.ConfigError as e:
        return _reglages_illisibles("droits", e)
    if demo:
        return _r("droits", NON_MESURE, "démonstration : aucun profil ne lit l'entrepôt")
    a_faire = "lance .venv/bin/python -m core.base_core verifier et lis chaque ligne"
    try:
        code, sortie, erreurs = ctx.lancer(list(ARGV_DROITS) + [str(ctx.root)], DELAI_HTTP_S * 8)
    except subprocess.TimeoutExpired:
        return _r("droits", ECHEC, "la base n'a pas répondu en %d s" % (DELAI_HTTP_S * 8), a_faire)
    try:
        res = json.loads(sortie)
    except ValueError:
        res = None
    profils = res.get("profils") if isinstance(res, dict) else None
    if not isinstance(profils, list) or not profils:
        return _r("droits", ECHEC, "les droits n'ont pas pu être relus (sortie %s) : %s"
                  % (code, _derniere_ligne(erreurs) or _derniere_ligne(sortie) or "sans message"),
                  a_faire + _module_absent(erreurs, ctx))
    fautifs = [p for p in profils if isinstance(p, dict) and p.get("etat") != "ok"]
    if fautifs:
        lignes = ["%s : %s" % (p.get("profil") or "?", p.get("detail") or p.get("etat") or "?")
                  for p in fautifs[:4]]
        todo = next((p.get("a_faire") for p in fautifs if p.get("a_faire")), None)
        return _r("droits", ECHEC, "%d profil(s) à revoir sur %d — %s"
                  % (len(fautifs), len(profils), " ; ".join(lignes)), todo or a_faire)
    return _r("droits", OK, "%d profil(s), chacun ne lit que ses schémas : %s"
              % (len(profils), ", ".join(str(p.get("profil")) for p in profils)))


def _c_en_ligne(ctx):
    """Le cockpit est servi à `ctx.url`, et son premier compte existe — lu
    sans compte ni clé sur `/api/premier-compte`, une route publique du
    socle : `aucun_compte` faux. Rien de secret ne part : l'adresse n'est
    donc pas bornée au domaine déclaré. Sans adresse, un échec : l'étape se
    prouve en ligne."""
    if not ctx.url:
        return _r("en_ligne", ECHEC, "aucune adresse donnée : l'étape se vérifie sur le cockpit en "
                                     "ligne",
            "--url https://<adresse du cockpit> (celle que python3 -m core.deploy_core suivre "
            "affiche)")
    schema, hote, base = _lire_adresse(ctx.url)
    affiche = caviarder(_sans_identifiants(ctx.url), ctx)
    if not hote:
        return _r("en_ligne", ECHEC, "adresse illisible : %s" % affiche,
                  "--url https://<adresse du cockpit>")
    if schema != "https" and hote not in _LOCAUX:
        return _r("en_ligne", ECHEC, "%s n'est pas en https : le cockpit doit l'être" % affiche,
                  "mets le cockpit en https, puis --url https://…")
    en_tetes = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    try:
        with _OUVREUR.open(urllib.request.Request(base + "/api/premier-compte",
                                                  headers=en_tetes),
                           timeout=DELAI_HTTP_S) as r:
            corps = r.read(64 * 1024)
            code = r.status
    except urllib.error.HTTPError as e:
        code = e.code
        e.close()
        if 300 <= code < 400:
            return _r("en_ligne", ECHEC, "%s redirige (%s)" % (affiche.rstrip("/"), code),
                      "donne l'adresse finale du cockpit (https, sans redirection)")
        return _r("en_ligne", ECHEC, "%s/api/premier-compte répond %s" % (affiche.rstrip("/"), code),
                  "l'adresse est-elle celle du cockpit ? lis python3 -m core.deploy_core suivre "
                  "et les journaux du service web")
    except Exception as e:  # noqa: BLE001 — DNS, TLS, délai
        return _r("en_ligne", ECHEC, "%s injoignable (%s)" % (
            affiche, caviarder(getattr(e, "reason", None) or type(e).__name__, ctx)),
            "vérifie l'adresse et que le service web tourne (python3 -m core.deploy_core suivre)")
    try:
        etat = json.loads(corps.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        etat = None
    if not isinstance(etat, dict) or "aucun_compte" not in etat:
        return _r("en_ligne", ECHEC, "%s ne répond pas comme un cockpit (HTTP %s)"
                  % (affiche.rstrip("/"), code), "l'adresse est-elle celle du cockpit ?")
    if etat.get("aucun_compte") is None:
        return _r("en_ligne", ECHEC, "le cockpit répond, mais n'arrive pas à lire sa base méta",
                  "lis les journaux du service web : BI_DATABASE_URL de l'application, et le "
                  "pare-feu de la base, qui doit laisser passer l'application")
    if etat.get("aucun_compte"):
        return _r("en_ligne", ECHEC, "le cockpit répond à %s, et n'a encore aucun compte"
                  % affiche.rstrip("/"),
                  ".venv/bin/python -m core.comptes_core ouverture --url %s — la page s'ouvre "
                  "dans le navigateur de la personne, qui y crée le premier compte"
                  % affiche.rstrip("/"))
    return _r("en_ligne", OK, "le cockpit répond à %s, son premier compte existe"
              % affiche.rstrip("/"))


# L'usage du MCP, lu DANS l'instance (son interpréteur, sa base méta) dans
# le journal des agents (`mcp_log`) : les appels RÉUSSIS des trente derniers
# jours, sous un COMPTE (`token_ref` « compte:<id> »), par outil — un appel
# refusé ou en erreur (son `warnings` le dit) ne prouve rien. Des noms
# d'outils et des nombres : rien d'autre ne sort. Le journal naît à son
# premier appel : absent, personne n'a appelé.
_USAGE_MCP = (
    "import json\n"
    "from datetime import datetime, timedelta\n"
    "from core import db_core\n"
    "r = db_core.racine()\n"
    "cf = db_core.conn_factory(r)\n"
    "d = db_core.dialecte(cf)\n"
    "t = db_core.meta_table('mcp_log', dialect=d, meta_db=db_core.reglages(r).get('meta_db'))\n"
    "p = db_core.ph(d)\n"
    "q = ('SELECT `tool` AS outil, COUNT(*) AS n FROM ' + t + ' WHERE `called_at` >= ' + p\n"
    "     + ' AND `token_ref` LIKE ' + p + ' AND (`warnings` IS NULL OR (`warnings` NOT LIKE '\n"
    "     + p + ' AND `warnings` NOT LIKE ' + p + ')) GROUP BY `tool`')\n"
    "depuis = (datetime.now() - timedelta(days=30)).strftime('%Y-%m-%d %H:%M:%S')\n"
    "try:\n"
    "    lignes = db_core.executer(cf, q, (depuis, 'compte:%', 'refus%', 'erreur%'), fetch='all')\n"
    "except Exception as e:\n"
    "    if not db_core.table_absente(e):\n"
    "        raise\n"
    "    lignes = []\n"
    "print(json.dumps({str(l['outil']): int(l['n']) for l in lignes}))\n")
# Ce qui prouve que le connecteur a LU des données de l'entrepôt.
OUTILS_DE_LECTURE = ("read_sql", "schema", "kpi_sql_essayer", "kpi")
_A_FAIRE_CONNECTEUR = (
    "la personne ajoute le connecteur dans son Claude — l'adresse se copie dans le cockpit en "
    "ligne, « Mon compte › Claude › Connecter Claude » — et l'autorise avec son compte ; si son "
    "organisation Claude doit d'abord l'autoriser, c'est une attente à noter au carnet (python3 -m "
    "core.installation_core attendre --qui \"l'administrateur de l'organisation Claude\" --quoi "
    "\"autoriser le connecteur du cockpit\"), et l'étape reste ouverte")


def _usage_mcp(ctx, cle):
    """→ ({outil: appels réussis sous un compte}, None), ou (None, le
    résultat à rendre) quand le journal ne se lit pas : démonstration (non
    mesuré), base muette ou lecture refusée (échec — une étape ne se clôt
    pas sur un appel que rien n'a vu)."""
    try:
        demo = ctx.demo()
    except _config.ConfigError as e:
        return None, _reglages_illisibles(cle, e)
    if demo:
        return None, _r(cle, NON_MESURE, "démonstration : le journal du MCP n'y est pas tenu")
    try:
        code, sortie, erreurs = ctx.lancer(["-c", _USAGE_MCP], DELAI_HTTP_S * 4)
    except subprocess.TimeoutExpired:
        return None, _r(cle, ECHEC, "la base méta n'a pas répondu en %d s" % (DELAI_HTTP_S * 4),
                        "vérifie la base méta (conn_factory de .doctrine.json)")
    try:
        outils = json.loads(_derniere_ligne(sortie)) if code == 0 else None
    except ValueError:
        outils = None
    if not isinstance(outils, dict):
        return None, _r(cle, ECHEC, "le journal du MCP n'a pas pu être lu (sortie %s) : %s"
                        % (code, _derniere_ligne(erreurs) or "sans message"),
                        "la base méta doit répondre (conn_factory de .doctrine.json, "
                        "BI_DATABASE_URL)" + _module_absent(erreurs, ctx))
    propres = {}
    for k, v in outils.items():
        try:
            propres[str(k)] = int(v or 0)
        except (TypeError, ValueError):
            continue
    return propres, None


def _c_connecteur(ctx):
    """Claude est branché (étape 2) : le journal du MCP porte au moins un
    `brief` rendu à un COMPTE — la preuve « le brief répond par le
    connecteur » se mesure, elle ne se déclare pas."""
    outils, refus = _usage_mcp(ctx, "connecteur")
    if refus is not None:
        return refus
    briefs = outils.get("brief", 0)
    if briefs:
        return _r("connecteur", OK, "le connecteur marche : %d brief(s) donné(s) à un compte"
                  % briefs)
    return _r("connecteur", ECHEC, "aucun brief au journal du MCP : aucun Claude n'a encore lu "
              "l'instance par le connecteur, sous un compte", _A_FAIRE_CONNECTEUR)


def _c_donnee_lue(ctx):
    """Une donnée de l'entrepôt a été lue dans Claude (étape 3) : le journal
    du MCP porte au moins un appel réussi, sous un compte, d'un outil qui lit
    l'entrepôt (`OUTILS_DE_LECTURE`)."""
    outils, refus = _usage_mcp(ctx, "donnee_lue")
    if refus is not None:
        return refus
    lus = [(o, outils[o]) for o in OUTILS_DE_LECTURE if outils.get(o)]
    if lus:
        return _r("donnee_lue", OK, "l'entrepôt a été lu par le connecteur : %s"
                  % ", ".join("%s × %d" % on for on in lus))
    return _r("donnee_lue", ECHEC, "aucune lecture réussie de l'entrepôt au journal du MCP (%s)"
              % ", ".join(OUTILS_DE_LECTURE),
              "la personne pose dans Claude, par le connecteur, une question sur une source "
              "arrivée ; sans connecteur encore : " + _A_FAIRE_CONNECTEUR)


def _c_pousse(ctx):
    """Le code du tableau est dans la forge (étape 4) : rien de `bi/` n'attend
    un commit, et aucun commit qui touche `bi/` ne manque à la branche amont
    — un commit du seul carnet, que `terminer` vient d'écrire, ne retient
    pas l'étape. Mesuré sur le dépôt du poste, sans réseau : la référence
    amont est celle du dernier push. Le déploiement, lui, se suit
    (`deploy_core suivre`)."""
    if not ctx.depot():
        return _pas_un_depot("pousse")
    code, sortie = ctx.git(["status", "--porcelain", "--", BI])
    if code is None:
        return _r("pousse", ECHEC, "git ne répond pas (%s)" % sortie, "installe git, puis relance")
    en_cours = [l[3:].strip() for l in (sortie or "").splitlines() if l.strip()]
    if code == 0 and en_cours:
        return _r("pousse", ECHEC, "%d fichier(s) de %s/ pas encore commité(s) : %s"
                  % (len(en_cours), BI, ", ".join(en_cours[:5]) + (" …" if len(en_cours) > 5
                                                                   else "")),
                  "commite le code du tableau (un commit dédié), puis pousse avec le oui du "
                  "client")
    code, sortie = ctx.git(["rev-list", "--count", "@{upstream}..HEAD", "--", BI])
    if code != 0:
        return _r("pousse", ECHEC, "la branche n'a pas de branche amont : rien ne dit ce qui "
                  "est poussé", "git push -u origin main, avec le oui du client")
    try:
        n = int((sortie or "0").strip())
    except ValueError:
        n = -1
    if n != 0:
        return _r("pousse", ECHEC, "%s commit(s) de %s/ pas encore poussé(s) : le cockpit en ligne "
                                   "ne les a pas" % (n if n > 0 else "des", BI),
                  "git push, avec le oui du client, puis python3 -m core.deploy_core suivre")
    return _r("pousse", OK, "rien de %s/ n'attend un commit, et tout est poussé" % BI)


def _c_recette(ctx):
    d = ctx.root / ANALYSES
    trouves = sorted(p.name for p in d.glob("*.md") if "recette" in p.name.lower()) \
        if d.is_dir() else []
    if trouves:
        return _r("recette", OK, "recette datée : %s" % ", ".join(trouves))
    return _r("recette", ECHEC, "aucun %s/*recette*.md" % ANALYSES,
              "écris la recette datée dans %s (AAAA-MM-JJ-recette.md), sans rien de nominatif"
              % ANALYSES)


_CONTROLES = {
    "licence": _c_licence, "version": _c_version, "crochet": _c_crochet,
    "harnais": _c_harnais, "env_non_suivi": _c_env_non_suivi, "env_prepare": _c_env_prepare,
    "profils": _c_profils, "organisation": _c_organisation, "forge": _c_forge,
    "workflow": _c_workflow,
    "instance_md": _c_instance_md, "calibration": _c_calibration,
    "calibration_reelle": _c_calibration_reelle, "cycle": _c_cycle, "droits": _c_droits,
    "onglets": _c_onglets, "doctrine_vivante": _c_doctrine_vivante, "demo": _c_demo,
    "variables_web": _c_variables_web, "premier_compte": _c_premier_compte,
    "en_ligne": _c_en_ligne, "connecteur": _c_connecteur, "donnee_lue": _c_donnee_lue,
    "pousse": _c_pousse, "meta": _c_meta, "recette": _c_recette,
}


def caviarder(texte, ctx):
    return secret.caviarder(texte, ctx.secrets)


def _jouer(ctx, cles):
    out = []
    for cle in cles:
        try:
            r = _CONTROLES[cle](ctx)
        except Exception as e:  # noqa: BLE001 — un contrôle qui casse ne dit pas « ok »
            r = _r(cle, ECHEC, "le contrôle n'a pas pu s'exécuter (%s: %s)" % (type(e).__name__, e),
                   "relance ; si l'erreur persiste, remonte-la au core, avec le oui de "
                   "la personne (python3 -m core.remontee --nature demande …)")
        r["detail"] = caviarder(r["detail"], ctx)
        r["a_faire"] = caviarder(r["a_faire"], ctx) if r["a_faire"] else None
        out.append(r)
    return out


# ── l'API ───────────────────────────────────────────────────────────────────

def controles(root, url=None, production=False, cle_env=None, sans=(), recette=False,
              equipes=False):
    """La vérification complète d'une instance installée — `COMPLETS` :
    tout sauf la recette, `env_prepare` et ce qui ne juge que son étape ;
    `demo`, `variables_web`, `premier_compte` et `droits` avec
    `production`, `meta` avec `url`, l'organisation écrite avec `equipes`
    (avant le premier compte d'une équipe : les onglets la suivent), la
    recette avec `recette` ; moins les contrôles de `sans`. `cle_env` est le
    nom de la variable qui porte la clé d'API (`secret.NOM_RX`) : `meta`
    refuse tout autre."""
    ctx = _Contexte(root, url=url, production=production, cle_env=cle_env)
    cles = [c for c in COMPLETS if c not in sans]
    if production:
        cles += list(PRODUCTION)
    if url:
        cles.append("meta")
    if equipes:
        cles.append("organisation")
    if recette:
        cles.append("recette")
    return _jouer(ctx, cles)


def controles_phase(n, root, url=None, cle_env=None):
    """Les contrôles mesurables de l'étape `n` du carnet ; [] pour une étape
    qui n'en a pas (hors 1 à 4 : un carnet dont tout est fait). Les étapes
    qui se prouvent en ligne (`EN_LIGNE`) lisent l'adresse servie : sans
    clé (`en_ligne`), et par `/api/meta` en plus quand `cle_env` nomme une
    clé d'API de compte."""
    try:
        n = int(n)
    except (TypeError, ValueError):
        return []
    if n not in PHASES:
        return []
    cles = list(PHASES[n])
    if n in EN_LIGNE and url and cle_env:
        cles.append("meta")
    return _jouer(_Contexte(root, url=url, production=n in EN_LIGNE, cle_env=cle_env), cles)


def echecs(resultats):
    """Les contrôles en échec, dans l'ordre."""
    return [r for r in resultats if r["etat"] == ECHEC]


# ── la commande ─────────────────────────────────────────────────────────────

_MARQUES = {OK: "✓", ECHEC: "✗", NON_MESURE: "·"}


def rendre(resultats, titre):
    lignes = [titre]
    for r in resultats:
        if r["etat"] == NON_MESURE:
            lignes.append("%s %s — non mesuré : %s" % (_MARQUES[r["etat"]], r["cle"], r["detail"]))
        else:
            lignes.append("%s %s — %s" % (_MARQUES[r["etat"]], r["cle"], r["detail"]))
    manque = echecs(resultats)
    lignes.append("")
    if manque:
        lignes.append("%d échec(s). Ce qui manque :" % len(manque))
        for r in manque:
            lignes.append("  - %s : à faire : %s" % (r["cle"], r["a_faire"] or r["detail"]))
    else:
        n_nm = sum(1 for r in resultats if r["etat"] == NON_MESURE)
        lignes.append("✓ aucun échec (%d contrôle(s), dont %d non mesuré(s))."
                      % (len(resultats), n_nm))
    return "\n".join(lignes)


def main(argv=None):
    p = cli_core.Analyseur(prog="core.verifier", description=USAGE, epilog=EPILOG,
                           formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--root", default=None, help="la racine de l'instance")
    p.add_argument("--url", default=None, help="l'adresse du cockpit en ligne (contrôle meta)")
    p.add_argument("--production", action="store_true",
                   help="la vérification de mise en production (demo doit être faux)")
    p.add_argument("--phase", type=int, choices=sorted(PHASES), default=None,
                   metavar="N", help="les seuls contrôles de cette étape du carnet (1 à %d)"
                   % max(PHASES))
    p.add_argument("--equipes", action="store_true",
                   help="ajoute l'organisation écrite (le cadre, en base ou dans "
                        "docs/00-instance.md) à la vérification complète : avant le premier "
                        "compte d'une équipe")
    p.add_argument("--recette", action="store_true",
                   help="ajoute la recette datée (docs/analyses/) à la vérification complète")
    p.add_argument("--cle-env", default=None,
                   help="la variable (environnement ou .env) qui contient une clé d'API de compte, "
                        "pour /api/meta")
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    try:
        if args.cle_env and not secret.NOM_RX.match(args.cle_env):
            print("verifier : --cle-env attend un nom de variable (ex. DOCTRINE_CLE_API)",
                  file=sys.stderr)
            return 2
        root = Path(args.root or _config.racine()).resolve()
        if not root.is_dir():
            print("verifier : racine introuvable : %s" % root, file=sys.stderr)
            return 2
        if args.phase is not None:
            res = controles_phase(args.phase, root, url=args.url, cle_env=args.cle_env)
            titre = "doctrine — vérification de l'étape %d (%s)" % (args.phase, root)
        else:
            res = controles(root, url=args.url, production=args.production,
                            cle_env=args.cle_env, recette=args.recette, equipes=args.equipes)
            titre = "doctrine — vérification%s (%s)" % (
                " de mise en production" if args.production else "", root)
    except Exception as e:  # noqa: BLE001 — jamais une trace, jamais un secret
        print("verifier : erreur interne — %s" % secret.caviarder(
            "%s: %s" % (type(e).__name__, e), secret.valeurs_secretes(args.root)), file=sys.stderr)
        return 2
    manque = echecs(res)
    if args.json:
        url = secret.caviarder(_sans_identifiants(args.url), ()) if args.url else None
        print(json.dumps({"root": str(root), "phase": args.phase,
                          "production": bool(args.production or args.phase in EN_LIGNE),
                          "url": url, "controles": res, "echecs": len(manque)},
                         ensure_ascii=False, indent=2))
    else:
        print(rendre(res, titre))
    return 1 if manque else 0


if __name__ == "__main__":
    sys.exit(main())
