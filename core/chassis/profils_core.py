"""Les profils de droits, gérés depuis le cockpit — le châssis (MANAGED par doctrine-core).

La ligne de commande, ses règles et ses sorties : `USAGE` et `EPILOG`.

Un PROFIL est une entrée de `.doctrine.json` (`profils.<nom> = {url_env,
label}`) et un utilisateur SQL en LECTURE, non nominatif, dont l'URL
vit dans la variable `url_env`. Les GRANT sont la seule frontière de la
donnée : aucun profil ne vit en base, et ce module n'en invente pas. Il
tient ensemble trois gestes — déclarer le profil, créer son lecteur
(`base_core utilisateur`), poser son URL — pour que la page
« Administration › Profils » les fasse sur le poste, avec les mêmes
gardes, et les montre partout ailleurs.

Ce qu'un geste suppose, et pourquoi :

- **le poste**, jamais la plateforme : l'URL d'administration du cluster
  (`DOCTRINE_ADMIN_DB_URL`) n'existe que là, et `.doctrine.json` y est le
  fichier versionné — sur la plateforme, il est copié dans l'image et
  l'écrire n'y laisserait rien. Le socle juge le poste (`PORT` absent ET
  `_requete_du_poste`) ; ce module ne fait que ce qu'on lui demande ;
- **deux temps contre le TOCTOU** : `planifier` lit l'état (SHOW GRANTS,
  la variable, la déclaration), rend le PLAN — les ordres masqués, ce qui
  change, le cluster nommé — et son EMPREINTE, sans rien écrire ;
  `appliquer` relit tout, refuse si l'empreinte a changé, puis exécute.
  Entre les deux, la personne a vu le plan et re-saisi son mot de passe ;
- **les gardes de `base_core`, et plus** : un nom `^[a-z][a-z0-9_]{0,15}$`
  (16 signes : la colonne `profile` du journal du MCP), immuable ensuite ;
  la variable DÉRIVÉE (`BI_DB_<NOM>`), jamais saisie — `ecrire_env`
  remplacerait n'importe quel nom valide, `PORT` compris ; l'utilisateur
  SQL dérivé aussi (`lecteur_<nom>`), hôte `%` imposé, mot de passe tiré
  par `base_core.mot_de_passe()` ; jamais un utilisateur d'administration,
  ni celui du badge, de l'URL d'administration ou d'un autre profil ;
  jamais l'homonyme du cluster d'administration quand l'URL du profil vise
  un AUTRE serveur (hôte:port) — un nom ne désigne un utilisateur que sur
  son serveur ;
  jamais la base méta entière ni une de ses tables sensibles — garde
  appliquée MÊME pour un profil pas encore déclaré ; seulement des sources
  que le BADGE voit (jamais `SHOW DATABASES` sous l'administrateur montré
  à la page : il voit tout le cluster, d'autres instances comprises) ; un
  schéma entier accordé dans le MODE DU SERVEUR, lu à chaque plan
  (`base_core.jokers_du_serveur`, qui en dit le pourquoi ; jamais
  supposé) : sous son nom échappé quand le serveur lit des jokers, tel
  quel quand il est littéral ; un nom qui couvrirait la base méta ou un
  schéma du serveur ne se donne jamais entier (`_couvre_protege`,
  `garder_jokers`) ; jamais d'écriture accordée, jamais de rotation,
  jamais une écriture retirée en silence ;
- **les fichiers à la fin, et atomiques** : `.env` puis `.doctrine.json`,
  sous un verrou de fichier, après les ordres SQL et leur relecture — le
  serveur du poste se relance quand ils changent (`recharge_core`), et une
  relance au milieu d'un GRANT laisserait un utilisateur à moitié réglé.
  `.doctrine.json` se relit et se valide avant de remplacer l'ancien (un
  fichier cassé ferait disparaître TOUS les profils), le reste du fichier
  gardé, `indent=2` ; `.env` passe par `config.ecrire_env` /
  `config.retirer_env` (0600). Un mot de passe tiré s'écrit dans `.env`
  même quand la suite échoue : un utilisateur dont le mot de passe n'est
  gardé nulle part serait perdu ; le geste se rejoue (`reprise`) ;
- **rien qui sorte sans caviardage** (`secret.caviarder`) : ni URL, ni mot
  de passe, ni message d'un serveur MySQL qui citerait `user@host` ;
- **rien qui se taise** : une panne du cluster pendant un plan est un refus
  (502, « rien n'a été fait ») ; un fichier qui ne s'écrit pas APRÈS un ordre
  joué dit ce que le cluster a déjà reçu et ce qui reste (500) ; les
  consignes de `base_core` (à l'agent, au tutoiement) ne remontent pas à la
  page : leur constat seul, leur texte au journal du serveur (`detail`).

En DÉMONSTRATION, un profil n'est qu'un nom et un libellé : tous lisent la
même base inventée (`demo_core.visibilite`), il n'y a ni utilisateur SQL
ni variable à poser — déclarer, renommer, retirer la déclaration ; les
« sources » sont sans objet.

Renommer ne change que le LIBELLÉ : la clé est référencée par les comptes
(`comptes.profil`) et les KPI en SQL (`kpi_sql.profil`, en ajout seul).
Supprimer refuse tant qu'un compte y est rattaché, et pour le dernier
profil (le MCP ne monterait plus, le premier compte n'aurait plus de
profil) ; il fait `DROP USER` (`base_core.supprimer_utilisateur`), retire
la ligne de `.env` et la déclaration — la variable reste sur l'application
déployée, et les KPI en SQL écrits sous ce profil ne se calculeront plus :
le plan le dit.

Stdlib uniquement à l'import (pymysql chargé à la connexion, par
`base_core`), Python 3.9.
"""
import argparse
import contextlib
import hashlib
import json
import os
import re
import sys
import tempfile
import threading
import time
import unicodedata
from pathlib import Path

from . import base_core, cli_core, db_core, secret
from .sync import config as _config

USAGE = """\
Les profils de droits déclarés dans .doctrine.json.

  python3 -m core.profils_core [--root DIR] lister [--json]
  python3 -m core.profils_core [--root DIR] libelle NOM "Le libellé"
"""

EPILOG = """\
Cette commande ne crée pas de profil, ne change pas ses sources et ne le
supprime pas : cela se fait dans le cockpit de l'ordinateur de l'installation
(Administration › Profils), avec l'accord du client. À l'installation, un
profil se crée aussi par base_core utilisateur et sa déclaration dans
.doctrine.json.

Sorties : 0 fait · 1 refus · 2 erreur interne.
"""

NOM_RX = re.compile(r"^[a-z][a-z0-9_]{0,15}\Z")
LIBELLE_MAX = 80
# Ce qu'un libellé ne porte jamais : il se rend dans « Comptes » et la page
# du premier compte — partout échappé, et refusé ici aussi.
_LIBELLE_INTERDITS = frozenset('<>"\'`')
PREFIXE_VARIABLE = "BI_DB_"
PREFIXE_UTILISATEUR = "lecteur_"
HOTE = "%"
GESTES = ("creer", "modifier", "supprimer")
# Les sources cochées qu'un plan accepte au plus (schémas et tables).
SOURCES_MAX = 400
PREUVE_TTL_S = 300
# Le verrou des écritures de réglages : un fichier du dossier d'état local
# (`.doctrine/`, ignoré par git, que le MCP tient déjà), jamais surveillé
# par `recharge_core`.
VERROU = (".doctrine", "verrou-reglages")
VERROU_DELAI_S = 10
# Ce qu'un plan lit d'abord sur le cluster : le mode du serveur
# (`base_core.jokers_du_serveur`), dont les noms de schéma dépendent.
MODE = "@@partial_revokes"
# Les variables qu'un profil ne prend ni ne retire jamais, quel que soit ce
# que `.doctrine.json` déclare.
_VARIABLES_INTERDITES = frozenset({base_core.BADGE_ENV, base_core.ADMIN_ENV, _config.TOKEN_ENV,
                                   "MCP_OAUTH_SECRET", "DO_API_TOKEN", "PORT", "BI_META_DB",
                                   "BI_META_PREFIX"})
_VERROU_PROCESSUS = threading.Lock()


class Refus(Exception):
    """Un geste refusé : `statut` HTTP et un message « <constat> — à faire :
    <geste> », déjà caviardé, que la page affiche tel quel. `detail` : le
    texte complet d'un refus venu du serveur MySQL ou de `base_core` (ses
    consignes à l'agent comprises), caviardé — pour le journal du serveur,
    jamais pour la page."""

    def __init__(self, statut, message, detail=None):
        super().__init__(message)
        self.statut = int(statut)
        self.message = str(message)
        self.detail = detail


def _constat(phrase):
    """Le CONSTAT d'une phrase de `base_core` (« … — à faire : … ») : ses
    consignes s'adressent à l'agent, au tutoiement, une commande à la main —
    la page du cockpit ne garde que ce qui s'est passé, et dit elle-même
    quoi faire."""
    return str(phrase).split(" — à faire :", 1)[0].strip()


# ── les noms ────────────────────────────────────────────────────────────────

def valider_nom(nom):
    """Le nom (la clé) d'un profil : `^[a-z][a-z0-9_]{0,15}$`. Refus 400."""
    n = nom.strip() if isinstance(nom, str) else ""
    if not NOM_RX.match(n):
        raise Refus(400, "profils : nom invalide — à faire : des minuscules, des chiffres et _, "
                         "16 signes au plus, une lettre d'abord (ex. finance, direction)")
    return n


def valider_libelle(label, nom=None):
    """Le libellé : sans blancs autour, 80 signes au plus, ni caractère de
    contrôle ni `<>"'``, ni caractère de format invisible (catégorie
    Unicode `Cf` : espaces sans chasse, marques et isolats bidirectionnels)
    — deux libellés qui ne diffèrent que par lui se liraient pareil. Vide :
    le nom du profil (`nom`), comme `.doctrine.json` le lit déjà. Refus
    400."""
    texte = label.strip() if isinstance(label, str) else ("" if label is None else None)
    if texte is None:
        raise Refus(400, "profils : libellé invalide — à faire : un texte")
    if len(texte) > LIBELLE_MAX:
        raise Refus(400, "profils : libellé trop long — à faire : %d signes au plus"
                         % LIBELLE_MAX)
    if any(c in _LIBELLE_INTERDITS or ord(c) < 32 or 127 <= ord(c) < 160
           or unicodedata.category(c) == "Cf" for c in texte):
        raise Refus(400, "profils : libellé refusé — à faire : du texte sur une ligne, sans "
                         "< > \" ' ni `, ni caractère invisible")
    return texte or (nom or "")


def _forme_libelle(texte):
    """Ce qui distingue deux libellés à l'œil : ni la casse, ni les blancs,
    ni la forme de compatibilité d'un caractère (NFKC : la pleine chasse,
    les lettres mathématiques, les ligatures se lisent comme leur lettre —
    AVANT la casse : `𝐋` ne se replie pas, `L` oui),
    ni un caractère de format invisible (`Cf`, qu'un libellé déjà
    enregistré peut porter). Les lettres d'un AUTRE alphabet qui
    ressemblent aux latines (le е cyrillique) restent distinctes : NFKC ne
    les rapproche pas."""
    t = unicodedata.normalize("NFKC", str(texte))
    t = "".join(c for c in t if unicodedata.category(c) != "Cf")
    return " ".join(t.split()).casefold()


def garder_libelle_libre(declares, label, nom):
    """Un libellé que porte déjà un AUTRE profil (le sien, ou sa clé quand il
    n'en a pas) → Refus 409 : les listes de profils (« Comptes », la page
    du premier compte) n'écrivent que le libellé, et deux profils sous le
    même nom ne se distinguent plus — on inviterait quelqu'un sous le
    mauvais."""
    forme = _forme_libelle(label)
    for autre, spec in sorted((declares or {}).items()):
        if autre != nom and _forme_libelle((spec or {}).get("label") or autre) == forme:
            raise Refus(409, "profils : libellé déjà pris par le profil %s — à faire : un autre "
                             "libellé" % autre)


def variable_de(nom):
    """`finance` → `BI_DB_FINANCE` : la variable d'un profil créé ici."""
    return PREFIXE_VARIABLE + nom.upper()


def utilisateur_de(nom):
    """`finance` → `lecteur_finance` : son utilisateur SQL, non nominatif."""
    return PREFIXE_UTILISATEUR + nom


# ── les capacités du poste ──────────────────────────────────────────────────

def en_demo(root):
    try:
        return db_core.reglages(root).get("demo") is True
    except ValueError:
        return False


def admin_posee(root):
    """L'URL d'administration du cluster est-elle lisible ici (l'environnement,
    puis `.env`) ? Un booléen : jamais la valeur."""
    return bool(secret.valeur(base_core.ADMIN_ENV, root)[0])


def recharge(environ=None):
    """Ce serveur se relancera-t-il seul après une écriture de `.env` ou de
    `.doctrine.json` ? Vrai pour l'enfant du superviseur du poste
    (`recharge_core`), hors plateforme et sans `BI_SANS_RECHARGE`."""
    from . import recharge_core
    e = os.environ if environ is None else environ
    return bool(e.get(recharge_core.ENFANT_ENV) and not e.get("PORT")
                and not e.get(recharge_core.SANS_RECHARGE_ENV))


def fichiers_du_poste(root):
    """{fichier: (date, taille)} de `.env` et `.doctrine.json`, tels que la
    relance du poste les voit (`recharge_core.empreinte`) : si cette
    signature change pendant un geste — même un geste qui ÉCHOUE après une
    écriture —, le cockpit redémarre."""
    out = {}
    for nom in (_config.ENV_FICHIER, _config.FICHIER):
        try:
            st = (Path(root) / nom).stat()
        except OSError:
            continue
        out[nom] = (st.st_mtime_ns, st.st_size)
    return out


# ── les réglages : lire sans fermer les yeux, écrire sans rien casser ──────

def _reglages(root):
    """`.doctrine.json` normalisé ; un fichier illisible REFUSE (409) : on
    n'écrit rien par-dessus un fichier qu'on ne sait pas lire."""
    try:
        return _config.charger(root)
    except _config.ConfigError as e:
        raise Refus(409, "profils : %s — à faire : demander à votre IA de le corriger, puis "
                         "recharger la page" % e)


def _declares(root):
    return dict(_reglages(root).get("profils") or {})


@contextlib.contextmanager
def verrou_reglages(root, delai=VERROU_DELAI_S):
    """Le verrou des écritures de `.env` et `.doctrine.json` par ce module :
    un fil à la fois dans ce processus, et, entre processus (la page et la
    CLI), un `flock` sur `.doctrine/verrou-reglages`. Sans `fcntl` (hors
    POSIX) ou sans dossier inscriptible : le verrou du processus seul.
    Pris au-delà de `delai` secondes : Refus 409."""
    if not _VERROU_PROCESSUS.acquire(timeout=delai):
        raise Refus(409, "profils : les réglages sont déjà en cours de modification — à faire : "
                         "réessayer dans un instant")
    fd = None
    try:
        try:
            dossier = Path(root) / VERROU[0]
            dossier.mkdir(exist_ok=True)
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
                            raise Refus(409, "profils : un autre outil modifie les réglages — à "
                                             "faire : réessayer dans un instant")
                        time.sleep(0.05)
        yield
    finally:
        if fd is not None:
            try:
                os.close(fd)            # ferme et libère le flock
            except OSError:
                pass
        _VERROU_PROCESSUS.release()


def _fichier_reglages(root):
    f = Path(root) / _config.FICHIER
    return f.resolve() if f.is_symlink() else f


def modifier_reglages(root, changer, attendu):
    """Réécrit `.doctrine.json` : `changer(data)` modifie le JSON BRUT (le
    reste du fichier gardé tel quel), `attendu(profils)` juge les profils
    normalisés de la version neuve (vrai : c'est ce qu'on voulait). Le
    texte neuf se relit et se valide AVANT de remplacer l'ancien : un
    objet JSON, les autres clés inchangées, et `attendu` vrai — sinon rien
    ne s'écrit (Refus 500). Écriture atomique (`mkstemp` + `fsync` +
    `os.replace`), les droits du fichier gardés, `indent=2`. À appeler sous
    `verrou_reglages`."""
    f = _fichier_reglages(root)
    try:
        brut = f.read_text(encoding="utf-8") if f.is_file() else "{}"
        data = json.loads(brut)
    except (OSError, ValueError) as e:
        raise Refus(409, "profils : %s illisible (%s) — à faire : demander à votre IA de le "
                         "corriger, puis recharger la page" % (_config.FICHIER, type(e).__name__))
    if not isinstance(data, dict):
        raise Refus(409, "profils : %s n'est pas un objet JSON — à faire : demander à votre IA "
                         "de le corriger"
                         % _config.FICHIER)
    avant = json.loads(json.dumps(data))
    changer(data)
    texte = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    relu = json.loads(texte)
    autres = {k: v for k, v in relu.items() if k != "profils"}
    if (not isinstance(relu, dict) or autres != {k: v for k, v in avant.items() if k != "profils"}
            or not attendu(_config._profils(relu.get("profils")))):
        raise Refus(500, "profils : la nouvelle version de %s n'est pas celle attendue, rien n'est "
                         "enregistré — à faire : le signaler à votre IA" % _config.FICHIER)
    try:
        mode = f.stat().st_mode & 0o777 if f.exists() else 0o644
    except OSError:
        mode = 0o644
    fd, tmp = tempfile.mkstemp(prefix=_config.FICHIER + ".", suffix=".tmp", dir=str(f.parent))
    try:
        os.chmod(tmp, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as h:
            h.write(texte)
            h.flush()
            os.fsync(h.fileno())
        os.replace(tmp, str(f))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _profils_bruts(data):
    v = data.get("profils")
    if not isinstance(v, dict):
        v = {}
        data["profils"] = v
    return v


def _cle_brute(profils, nom):
    """La clé telle que le fichier l'écrit (`_profils` en ôte les blancs)."""
    return next((k for k in profils if isinstance(k, str) and k.strip() == nom), nom)


def declarer(root, nom, url_env, label):
    """`profils.<nom> = {url_env, label}` dans `.doctrine.json`."""
    def changer(data):
        _profils_bruts(data)[nom] = {"url_env": url_env, "label": label}
    modifier_reglages(root, changer, lambda p: p.get(nom) == {"url_env": url_env, "label": label})


def retirer_declaration(root, nom):
    def changer(data):
        p = _profils_bruts(data)
        p.pop(_cle_brute(p, nom), None)
    modifier_reglages(root, changer, lambda p: nom not in p)


def poser_libelle(root, nom, label):
    """Le LIBELLÉ seul : la clé ne change jamais."""
    def changer(data):
        p = _profils_bruts(data)
        cle = _cle_brute(p, nom)
        spec = p.get(cle) if isinstance(p.get(cle), dict) else {}
        p[cle] = dict(spec, label=label)
    modifier_reglages(root, changer, lambda p: (p.get(nom) or {}).get("label") == label)


# ── les sources : ce que le badge voit, moins la base méta ──────────────────

def univers_du_badge(conn_factory, dialect=None):
    """`{schéma: [tables]}` que la connexion du BADGE voit
    (`information_schema.tables`, schémas système exclus ; `main` en
    sqlite), noms dans leur casse réelle — un GRANT de table la respecte
    sur un serveur sensible à la casse. La connexion de la fabrique est
    partagée : lue, jamais fermée. Jamais `SHOW DATABASES` sous
    l'administrateur : il voit tout le cluster."""
    from . import visibilite_core
    originaux = {}
    visibilite_core.tables_de(conn_factory(), dialect, originaux)
    out = {}
    for s, t in originaux.values():
        out.setdefault(s, set()).add(t)
    return {s: sorted(ts) for s, ts in out.items()}


def base_meta(root):
    try:
        return base_core._base_meta(root)
    except ValueError as e:
        raise Refus(409, "profils : les réglages ne disent pas quelle est la base du cockpit (%s) "
                         "— à faire : corriger %s" % (e, _config.FICHIER))


def jokers_du_badge(conn_factory):
    """Le mode du serveur que le BADGE voit (`base_core.jokers_du_serveur`
    sous sa connexion — partagée : lue, jamais fermée), pour que la page
    sache quel schéma se coche entier (`sources_proposees`). Un plan, lui,
    relit le mode sur le cluster d'administration, celui qui reçoit les
    GRANT."""
    return base_core.jokers_du_serveur(conn_factory())


def _couvre_protege(schema, meta, jokers):
    """Sous jokers (`partial_revokes` inactif), le nom qu'un GRANT de SCHÉMA
    (`schema`.*) accordé TEL QUEL donnerait aussi, à tort : MySQL y lit le
    nom comme un motif de LIKE, où `_` vaut n'importe quel caractère —
    `e_l_meta` couvre la base méta `etl_meta`, `mysq_` et `m_sql` couvrent
    `mysql` (dont `mysql.user`, les empreintes des mots de passe du
    cluster), `s_s` couvre `sys`. → `("meta", nom)`, `("serveur", nom)`
    pour un schéma de `base_core.RESERVES`, ou None. Une défense en
    profondeur : sous jokers, ce module et la commande `base_core
    utilisateur` accordent tous deux le nom échappé, qui ne couvre que lui ;
    mais un tel nom, accordé un jour tel quel (à la main, ou par un plan
    qui ignorait le mode du serveur), donnerait la base méta ou celle
    du serveur — il ne se donne donc jamais entier, ses tables une à une.
    Sous `partial_revokes` actif, None : un nom de base y est littéral
    (`base_core._motif_couvre`), il ne couvre que lui — accordé tel quel,
    ce qui est la règle ; la base méta elle-même et les schémas du serveur
    se refusent en amont."""
    if base_core._motif_couvre(schema, meta["base"], jokers):
        return "meta", meta["base"]
    for nom in sorted(base_core.RESERVES):
        if base_core._motif_couvre(schema, nom, jokers):
            return "serveur", nom
    return None


def _sources_du_badge(univers, meta):
    """`[(schéma, [tables], base_méta)]` : l'univers du badge, moins les
    schémas du serveur et les noms qu'un GRANT ne porte pas (`SCHEMA_RX`,
    `TABLE_RX`), moins les tables sensibles de la base méta — ce qui vaut
    dans les deux modes du serveur."""
    out = []
    for schema in sorted(univers or {}):
        if not base_core.SCHEMA_RX.match(schema) or schema in base_core.RESERVES:
            continue
        meta_ici = base_core._dans_la_meta(schema, meta)
        tables = [t for t in sorted(univers[schema]) if base_core.TABLE_RX.match(t)
                  and not (meta_ici and base_core._sensible((schema, t), meta))]
        out.append((schema, tables, meta_ici))
    return out


def sources_proposees(univers, meta, jokers):
    """Ce qu'un profil peut recevoir → `[{"schema", "entier", "tables"}]`,
    par schéma : l'univers du badge, moins les schémas du serveur et les
    noms qu'un GRANT ne porte pas (`SCHEMA_RX`, `TABLE_RX`), moins la base
    méta ENTIÈRE (`entier` faux : ses tables non sensibles seulement, une à
    une — sous une base unique à préfixe, la base métier porte les tables
    méta) et ses tables sensibles. Sous jokers (`jokers` : le mode du
    serveur, `jokers_du_badge`), un schéma dont le nom couvrirait aussi la
    base méta ou un schéma du serveur (`_couvre_protege`) ne se propose pas
    entier non plus — la case serait refusée par `garder_jokers` — : ses
    tables, une à une. Sous `partial_revokes` actif, il se propose entier :
    son nom, littéral, ne couvre que lui.

    Un schéma qui ne se donne pas entier dit pourquoi, pour que la page ne
    l'invente pas : `"bloque": "meta"` (la base méta elle-même), sous
    jokers `"joker_meta"` ou `"serveur"`, avec `"couvre"` : le nom qu'il
    couvre (la base méta, ou `mysql`, `sys`…)."""
    out = []
    for schema, tables, meta_ici in _sources_du_badge(univers, meta):
        couvert = None if meta_ici else _couvre_protege(schema, meta, jokers)
        entier = not meta_ici and couvert is None
        if not (tables or entier):
            continue
        source = {"schema": schema, "entier": entier, "tables": tables}
        if meta_ici:
            source["bloque"] = "meta"
        elif couvert is not None:
            source.update(bloque="joker_meta" if couvert[0] == "meta" else "serveur",
                          couvre=couvert[1])
        out.append(source)
    return out


def lire_sources(sources):
    """`{"schemas": [...], "tables": ["s.t" | [s, t], …]}` → `(schémas,
    tables)` validés par `base_core` (un identifiant SQL ne se passe pas en
    paramètre lié : il se VALIDE), dédoublés, bornés (`SOURCES_MAX`). Une
    table d'un schéma déjà coché en entier est redondante : ôtée. Refus 400."""
    if sources is None:
        return [], []
    if not isinstance(sources, dict):
        raise Refus(400, "profils : sources illisibles — à faire : {\"schemas\": […], "
                         "\"tables\": [\"schéma.table\", …]}")
    brut_s = sources.get("schemas") or []
    brut_t = sources.get("tables") or []
    if not isinstance(brut_s, list) or not isinstance(brut_t, list):
        raise Refus(400, "profils : sources illisibles — à faire : des listes")
    if len(brut_s) + len(brut_t) > SOURCES_MAX:
        raise Refus(400, "profils : trop de sources cochées — à faire : %d au plus (un schéma "
                         "entier plutôt que ses tables une à une)" % SOURCES_MAX)
    textes = []
    for t in brut_t:
        if isinstance(t, (list, tuple)) and len(t) == 2 and all(isinstance(x, str) for x in t):
            t = "%s.%s" % tuple(t)
        textes.append(t)
    if not all(isinstance(x, str) and "," not in x for x in list(brut_s) + textes):
        raise Refus(400, "profils : sources illisibles — à faire : des noms, « schéma » ou "
                         "« schéma.table »")
    try:
        schemas = base_core.valider_schemas(brut_s)
        tables = base_core.liste_tables(",".join(textes))
    except ValueError as e:
        raise Refus(400, "profils : %s — à faire : cocher des sources de la liste" % e)
    return schemas, [c for c in tables if c[0] not in schemas]


def garder_sources(schemas, tables, univers, meta):
    """Les gardes des sources d'un profil de LECTURE qui valent dans les deux
    modes du serveur, AVANT toute connexion : jamais la base méta entière,
    jamais une table sensible — que le profil soit déclaré ou non (la garde
    de `base_core` ne joue que pour une variable déjà déclarée) —, et rien
    que le badge ne voie (`univers` : `univers_du_badge`). Refus 400. La
    garde des jokers, qui dépend du mode du serveur, se joue une fois ce
    mode lu : `garder_jokers`."""
    for s in schemas:
        if base_core._dans_la_meta(s, meta):
            raise Refus(400, "profils : %s est la base du cockpit (comptes, accès, journaux, cache "
                             "des KPI) : un profil de lecture ne la lit jamais en entier — à "
                             "faire : décocher « tout le schéma », puis cocher une à une ses "
                             "tables non sensibles" % s)
    sensibles = ["%s.%s" % c for c in tables if base_core._sensible(c, meta)]
    if sensibles:
        raise Refus(400, "profils : %s %s de la base du cockpit, qu'un profil de lecture ne lit "
                         "jamais — à faire : %s" % (
                             ", ".join(sensibles),
                             "est une table sensible" if len(sensibles) == 1
                             else "sont des tables sensibles",
                             "la décocher" if len(sensibles) == 1 else "les décocher"))
    offert = {schema: tables_ for schema, tables_, _ in _sources_du_badge(univers, meta)}
    hors = [s for s in schemas if s not in offert]
    hors += ["%s.%s" % c for c in tables if c[0] not in offert or c[1] not in offert[c[0]]]
    if hors:
        noms = ", ".join(hors[:5]) + (" …" if len(hors) > 5 else "")
        raise Refus(400, "profils : ce cockpit n'a pas accès à %s — à faire : cocher "
                         "des sources de la liste (recharger la page si elle a changé)" % noms)


def garder_jokers(schemas, meta, jokers):
    """La garde d'un schéma coché ENTIER, dans le mode du serveur (`jokers` :
    `base_core.jokers_du_serveur`, lu sur le cluster d'administration qui
    recevra le GRANT). Refus 400 : sous jokers (`partial_revokes`
    inactif), un schéma dont le nom couvre la base méta ou un schéma du
    serveur (`_couvre_protege`, qui en dit le pourquoi et les exemples) ;
    sous `partial_revokes` actif, rien : le nom est littéral."""
    for s in schemas:
        couvert = _couvre_protege(s, meta, jokers)
        if couvert is not None and couvert[0] == "meta":
            raise Refus(400, "profils : dans un droit SQL sur tout un schéma, le _ remplace "
                             "n'importe quel caractère : %s couvrirait aussi la base du cockpit "
                             "%s, qu'un profil de lecture ne lit jamais en entier — à faire : "
                             "décocher « tout le schéma » de %s, puis cocher ses tables une à une"
                             % (s, meta["base"], s))
        if couvert is not None:
            raise Refus(400, "profils : dans un droit SQL sur tout un schéma, le _ remplace "
                             "n'importe quel caractère : %s couvrirait aussi le schéma du serveur "
                             "%s, qu'un profil de lecture ne lit jamais — à faire : décocher "
                             "« tout le schéma » de %s, puis cocher ses tables une à une"
                             % (s, couvert[1], s))


def droits_de(schemas, tables):
    return base_core.attendu(lit=schemas, tables=tables)


def _et(noms):
    return noms[0] if len(noms) == 1 else "%s et %s" % (", ".join(noms[:-1]), noms[-1])


def ce_qui_se_lit(droits):
    """« le schéma dwh_ventes et la table etl_meta.conformite_reports » —
    l'attendu, dit pour une personne."""
    schemas = [s for s in droits if not isinstance(s, tuple)]
    tables = ["%s.%s" % c for c in droits if isinstance(c, tuple)]
    parts = []
    if schemas:
        parts.append(("le schéma %s" if len(schemas) == 1 else "les schémas %s") % _et(schemas))
    if tables:
        parts.append(("la table %s" if len(tables) == 1 else "les tables %s") % _et(tables))
    return " et ".join(parts) or "rien"


# ── ce que chaque profil lit, prouvé sous sa connexion ──────────────────────

class Preuves:
    """La preuve de chaque profil (`base_core.verifier_profil` : sa connexion,
    SHOW GRANTS, SHOW DATABASES), gardée `ttl` secondes par (profil,
    variable, URL) : une connexion au cluster par profil et par page serait
    un déni de service. `invalider()` après un geste."""

    def __init__(self, ttl=PREUVE_TTL_S, horloge=None):
        self.ttl = ttl
        self._horloge = horloge or time.monotonic
        self._cache = {}
        self._verrou = threading.Lock()

    def invalider(self):
        with self._verrou:
            self._cache.clear()

    def de(self, nom, spec, root):
        url = secret.valeur(spec.get("url_env") or "", root)[0] if spec.get("url_env") else None
        cle = (nom, spec.get("url_env"), hashlib.sha256((url or "").encode()).hexdigest())
        now = self._horloge()
        with self._verrou:
            vu = self._cache.get(cle)
        if vu and now - vu[0] < self.ttl:
            return vu[1]
        r = preuve(nom, spec, root)
        with self._verrou:
            self._cache[cle] = (now, r)
        return r


def preuve(nom, spec, root):
    """`{"etat": ok|echec|non_mesure, "droits", "lit": {"schemas",
    "tables"}, "utilisateur", "detail", "a_faire", "note"}` — caviardé.
    `a_faire` s'adresse à l'agent de l'instance (la page le dit ainsi) ;
    `note` : ce qu'une preuve « ok » dit sans échouer (un droit de schéma
    encore accordé sous un motif de LIKE qui ne couvre rien —
    `base_core.verifier_profil`), sa consigne dans `a_faire`."""
    valeurs = secret.valeurs_secretes(root)
    try:
        r = base_core.verifier_profil(nom, spec, root, valeurs)
    except Exception as e:  # noqa: BLE001 — une preuve qui lève ne prouve rien
        return {"etat": "non_mesure", "droits": None, "lit": {"schemas": [], "tables": []},
                "utilisateur": None, "detail": "la vérification n'a pas abouti",
                "a_faire": "trouve la cause de cette erreur : %s" % secret.caviarder(
                    "%s: %s" % (type(e).__name__, e), valeurs), "note": None}
    utilisateur = (r.get("compte") or "").split("@", 1)[0] or None
    out = {"etat": r["etat"], "droits": r.get("droits"),
           "lit": {"schemas": list(r.get("schemas") or []), "tables": list(r.get("tables") or [])},
           "utilisateur": utilisateur}
    for k in ("detail", "a_faire", "note"):
        out[k] = secret.caviarder(r.get(k), valeurs) if r.get(k) else None
    return out


# ── le plan ─────────────────────────────────────────────────────────────────

class _Prepare:
    """Ce que `_preparer` a lu : le plan PUBLIC (`plan`, rendu tel quel), et ce
    qui sert à l'exécuter (la connexion d'administration, l'état SQL, les
    secrets à caviarder) — jamais rendu."""

    def __init__(self, plan):
        self.plan = plan
        self.conn = None
        self.admin = None
        self.etat = None
        self.secrets = []
        self.droits = {}
        self.utilisateur = None
        self.variable = None
        self.drop = False
        self.retirer_variable = False

    def fermer(self):
        if self.conn is not None:
            base_core._fermer(self.conn)
            self.conn = None


def _empreinte(fond):
    texte = json.dumps(fond, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(texte.encode("utf-8")).hexdigest()[:20]


def _utilisateur_de_url(url):
    try:
        return db_core.parse_any_url(url).get("user") or None
    except Exception:  # noqa: BLE001 — une URL illisible ne désigne personne
        return None


def _serveur_de_url(url):
    """(hôte, port) qu'une URL MySQL désigne — l'hôte en minuscules, 3306 par
    défaut —, ou None quand elle n'en nomme pas de lisible."""
    try:
        cfg = db_core.parse_any_url(url)
        hote = str(cfg.get("host") or "").lower()
        return (hote, int(cfg.get("port") or 3306)) if hote else None
    except Exception:  # noqa: BLE001 — un port non numérique
        return None


def _serveur_lisible(serveur):
    if not serveur:
        return "un serveur illisible"
    hote, port = serveur
    return "%s:%d" % ("[%s]" % hote if ":" in hote else hote, port)


def _autre_serveur(url, cfg_admin):
    """L'URL d'un profil vise-t-elle un AUTRE serveur que l'URL
    d'administration ? → (serveur du profil, serveur d'administration),
    lisibles — ou None : le même serveur. Un utilisateur SQL se reconnaît à
    son NOM : sur un autre serveur, son homonyme du cluster
    d'administration est un AUTRE utilisateur — régler ses droits, le
    reprendre ou le
    supprimer toucherait quelqu'un d'autre. Une URL dont le serveur ne se
    lit pas ne désigne pas le cluster d'administration."""
    ici = _serveur_de_url(url)
    admin = (str(cfg_admin.get("host") or "").lower(), int(cfg_admin.get("port") or 3306))
    if ici == admin:
        return None
    return _serveur_lisible(ici), _serveur_lisible(admin)


def _texte_du_serveur(e):
    """Ce qu'une erreur du serveur MySQL dit, pour un message : « son message
    (son code) » ; une autre exception, sa seule classe (son texte peut
    porter n'importe quoi)."""
    code = base_core._code(e)
    if code is not None:
        return "%s (%s)" % (e.args[1] if len(e.args) > 1 else "erreur", code)
    return type(e).__name__


def _lire(quoi, secrets_, fn, *args, **kw):
    """Une LECTURE du cluster pendant un plan (SHOW GRANTS, les bases, les
    lignes d'hôte) : une panne — connexion perdue, droit refusé — devient un
    Refus 502 caviardé, qui dit que rien n'est fait : ce n'est pas la base
    méta qui manque, et le geste se refait tel quel."""
    try:
        return fn(*args, **kw)
    except Refus:
        raise
    except Exception as e:  # noqa: BLE001
        raise Refus(502, secret.caviarder(
            "profils : la base de données ne répond pas (lecture de %s) : %s ; rien n'a été fait — "
            "à faire : réessayer dans un instant ; si cela dure, le signaler à votre IA"
            % (quoi, _texte_du_serveur(e)), secrets_))


def _utilisateurs_des_profils(declares, root, sauf=None):
    """{utilisateur SQL: [profils]} que désignent les URL des profils
    déclarés (hors `sauf`) sur ce poste."""
    out = {}
    for nom, spec in declares.items():
        if nom == sauf:
            continue
        url = secret.valeur(spec.get("url_env") or "", root)[0] if spec.get("url_env") else None
        u = _utilisateur_de_url(url) if url else None
        if u:
            out.setdefault(u, []).append(nom)
    return out


def _admin(root, secrets_):
    """(url, cfg) de l'URL d'administration, ou Refus 409."""
    url = secret.valeur(base_core.ADMIN_ENV, root)[0]
    if not url:
        raise Refus(409, "profils : l'adresse d'administration de la base de données (%s) n'est "
                         "pas enregistrée sur cet ordinateur — à faire : demander à votre IA "
                         "où la coller (dans votre terminal, jamais dans la conversation), puis "
                         "recharger la page"
                         % base_core.ADMIN_ENV)
    secrets_.append(url)
    secrets_.extend(secret.mdp_de_url(url))
    try:
        cfg = db_core.parse_any_url(url) if url.lower().startswith(base_core.SCHEMA_URL) else None
    except Exception:  # noqa: BLE001 — port non numérique
        cfg = None
    if not cfg or not cfg.get("host"):
        raise Refus(409, "profils : %s n'est pas une URL MySQL lisible — à faire : demander à "
                         "votre IA de la remplacer" % base_core.ADMIN_ENV)
    return url, cfg


def _connecter(url, cfg, secrets_, ouvrir):
    try:
        return (ouvrir or base_core.ouvrir_admin)(url)
    except Exception as e:  # noqa: BLE001
        if isinstance(e, ImportError):
            raise Refus(503, "profils : pymysql manque à ce serveur — à faire : le lancer avec "
                             ".venv/bin/python")
        raison, _ = secret.raison_mysql(e, secrets_)
        raise Refus(502, secret.caviarder(
            "profils : connexion d'administration refusée (%s) : %s — à faire : vérifier "
            "l'adresse d'administration et les sources de confiance de la base de données (votre "
            "IA), puis réessayer" % (secret.qui_mysql(cfg), raison), secrets_))


def _garder_utilisateur(user, cfg_admin, root, declares, sauf=None, ecrire=False):
    """Les gardes de l'utilisateur SQL d'un profil : un nom valide, jamais un
    utilisateur d'administration ni celui de l'URL d'administration, jamais
    celui du badge, jamais celui d'un autre profil."""
    if not user or not base_core.UTILISATEUR_RX.match(user):
        raise Refus(409, "profils : ce cockpit ne sait pas régler l'utilisateur SQL %r — à faire : "
                         "le demander à votre IA (base_core)" % (user,))
    if user in base_core.UTILISATEURS_PROTEGES or (cfg_admin and user == cfg_admin.get("user")):
        raise Refus(409, "profils : %s est un utilisateur SQL d'administration, ses droits ne se "
                         "règlent pas ici — à faire : demander à votre IA un utilisateur SQL "
                         "de lecture pour ce profil" % user)
    badge = base_core.utilisateur_du_badge(root)
    if badge and user == badge:
        raise Refus(409, "profils : %s est l'utilisateur SQL de l'instance (%s), qui écrit pour "
                         "l'ETL et le cockpit : un profil ne peut pas s'en servir, et ses droits "
                         "n'ont pas changé — à faire : demander à votre IA un utilisateur SQL "
                         "de lecture pour ce profil"
                         % (user, base_core.BADGE_ENV))
    autres = _utilisateurs_des_profils(declares, root, sauf=sauf).get(user)
    if autres and ecrire:
        raise Refus(409, "profils : l'utilisateur SQL %s sert aussi au profil %s : changer ses "
                         "droits changerait aussi les siens — à faire : demander à votre IA un "
                         "utilisateur SQL pour chaque profil" % (user, ", ".join(sorted(autres))))
    return autres or []


def _lisible(phrase):
    """Une phrase de `base_core.ecarts`, pour une personne : sans les
    backticks du SQL, sans « (hors de l'attendu) »."""
    return phrase.replace("`", "").replace(" (hors de l'attendu)", "")


def _ecarts_lisibles(avant, droits, jokers):
    ec = base_core.ecarts(avant or [], droits, jokers)
    return {"ajoute": [_lisible(x) for x in ec["manque"]],
            "retire": [_lisible(x) for x in ec["en_trop"]]}


def _a_reporter(geste, nom, var, label=None):
    """Ce qui reste à reporter en production après un geste du poste — dit
    pour qu'on le transmette à l'agent de l'instance, sans commande à taper."""
    fichier = ("versionner %s (commit, puis push) : le déploiement lit les profils dans "
               "l'image" % _config.FICHIER)
    if geste == "creer":
        return [fichier, "ajouter %s aux variables de l'application en ligne (votre IA, avec "
                         "votre accord) : sans elle, les comptes de ce profil n'y voient rien"
                         % var]
    if geste == "supprimer":
        out = [fichier]
        if var:
            out.append("retirer %s des variables de l'application en ligne au prochain "
                       "déploiement : elle y reste tant que personne ne la retire" % var)
        return out
    if geste == "libelle":
        return [fichier]
    if geste == "modifier":
        # Rien à reporter : le cluster est le même. Mais le cockpit déployé et
        # son MCP gardent leur mesure des droits, et la page sa preuve, cinq
        # minutes (`visibilite_core.TTL_S`, `PREUVE_TTL_S`) — seuls ceux de ce
        # poste sont oubliés ici.
        return ["rien à reporter : la base de données est la même ; le cockpit en ligne et l'accès "
                "de Claude suivent seuls, en 5 minutes au plus ; sur cet ordinateur, c'est fait"]
    return []


def _preparer(root, demande, *, comptes=(), univers=None, kpis_sql=(), ouvrir=None):
    """Lit tout ce que le geste suppose et rend un `_Prepare` (connexion
    d'administration OUVERTE quand il en faut une : l'appelant la ferme).
    Lève Refus. Rien ne s'écrit."""
    if not isinstance(demande, dict):
        raise Refus(400, "profils : demande illisible — à faire : un objet JSON")
    geste = demande.get("geste")
    if geste not in GESTES:
        raise Refus(400, "profils : action inconnue — à faire : creer, modifier ou supprimer")
    nom = valider_nom(demande.get("nom"))
    declares = _declares(root)
    demo = en_demo(root)
    secrets_ = list(secret.valeurs_secretes(root))
    if geste == "creer":
        return _preparer_creation(root, demande, nom, declares, demo, secrets_, univers, ouvrir)
    if nom not in declares:
        raise Refus(404, "profils : %s n'est pas déclaré dans %s — à faire : recharger la page"
                         % (nom, _config.FICHIER))
    if geste == "modifier":
        return _preparer_modification(root, demande, nom, declares, demo, secrets_, univers,
                                      ouvrir)
    return _preparer_suppression(root, nom, declares, demo, secrets_, comptes, kpis_sql, ouvrir)


def _preparer_creation(root, demande, nom, declares, demo, secrets_, univers, ouvrir):
    if nom in declares:
        raise Refus(409, "profils : %s existe déjà — à faire : modifier ses sources, ou choisir "
                         "un autre nom" % nom)
    label = valider_libelle(demande.get("label"), nom)
    garder_libelle_libre(declares, label, nom)
    var = variable_de(nom)
    pris = sorted(n for n, p in declares.items() if p.get("url_env") == var)
    if pris:
        raise Refus(409, "profils : %s est déjà la variable du profil %s — à faire : choisir un "
                         "autre nom" % (var, ", ".join(pris)))
    declaration = {"url_env": var, "label": label}
    schemas, tables = lire_sources(demande.get("sources"))
    if demo:
        if schemas or tables:
            raise Refus(400, "profils : en démonstration, un profil n'a pas de sources, car tous "
                             "lisent la même base inventée — à faire : créer le profil sans "
                             "sources ; vous les choisirez quand vos données seront là")
        plan = {"geste": "creer", "nom": nom, "label": label, "demo": True,
                "variable": var, "utilisateur": None, "cluster": None,
                "resume": "Déclarer le profil « %s » (%s). En démonstration, un profil n'est "
                          "qu'un nom et un libellé : tous lisent la même base inventée, sans "
                          "utilisateur SQL ni variable." % (label, nom),
                "ecarts": {"ajoute": [], "retire": []}, "ordres": [],
                "fichiers": ["%s : profils.%s = %s"
                             % (_config.FICHIER, nom, json.dumps(declaration, ensure_ascii=False))],
                "avertissements": [], "a_reporter": _a_reporter("creer", nom, None)[:1],
                "rien_a_faire": False, "confirmer_nom": False}
        prep = _Prepare(plan)
        plan["empreinte"] = _empreinte({"geste": "creer", "demo": True, "nom": nom,
                                        "declaration": declaration})
        return prep
    meta = base_meta(root)
    garder_sources(schemas, tables, univers or {}, meta)
    if not schemas and not tables:
        raise Refus(400, "profils : aucune source cochée — à faire : cocher ce que ce profil lit "
                         "(un schéma entier, ou des tables)")
    user = utilisateur_de(nom)
    url_admin, cfg = _admin(root, secrets_)
    _garder_utilisateur(user, cfg, root, declares, ecrire=True)
    actuel = secret.valeur(var, root)[0]
    if actuel:
        secrets_.append(actuel)
        secrets_.extend(secret.mdp_de_url(actuel))
        porte = _utilisateur_de_url(actuel)
        if porte != user:
            raise Refus(409, "profils : %s est déjà définie sur cet ordinateur, pour un autre "
                             "utilisateur SQL (%s) — à faire : choisir un autre nom, ou faire "
                             "retirer cette variable par votre IA"
                        % (var, porte or "illisible"))
        # La reprise se juge sur le nom ET le serveur : un `lecteur_<nom>` du
        # cluster d'administration n'est pas celui qu'une URL vers un autre
        # serveur désigne — son mot de passe n'est pas connu ici.
        ailleurs = _autre_serveur(actuel, cfg)
        if ailleurs:
            raise Refus(409, "profils : %s est déjà définie sur cet ordinateur, pour %s sur un "
                             "autre serveur (%s) que l'adresse d'administration (%s) : "
                             "l'utilisateur du même nom sur ce serveur n'est pas le sien — à "
                             "faire : choisir un autre nom, ou faire retirer cette variable par "
                             "votre IA"
                             % (var, user, ailleurs[0], ailleurs[1]))
    droits = droits_de(schemas, tables)
    prep = _Prepare(None)
    prep.secrets = secrets_
    conn = _connecter(url_admin, cfg, secrets_, ouvrir)
    prep.conn = conn
    try:
        # Le mode du serveur d'abord (`partial_revokes`) : les noms de schéma
        # s'écrivent et se relisent selon lui — jamais supposé.
        jokers = _lire(MODE, secrets_, base_core.jokers_du_serveur, conn)
        garder_jokers(schemas, meta, jokers)
        avant = _lire(user, secrets_, base_core.show_grants, conn, user, HOTE)
        if avant is not None and not actuel:
            raise Refus(409, "profils : l'utilisateur SQL %s existe déjà sur ce serveur (une autre "
                             "instance, ou un essai d'avant), et son mot de passe n'est pas connu "
                             "ici — à faire : choisir un autre nom ; s'il est à cette instance, "
                             "votre IA peut le reprendre, avec votre accord, en changeant son "
                             "mot de passe" % user)
        _refuser_ecrivain(user, avant, jokers)
        etat, _ = _lire(user, secrets_, base_core.etat_utilisateur, conn, user, HOTE, droits, var,
                        root, avant=avant, jokers=jokers)
        _refuser_etat(user, etat)
        plan = _plan_sql("creer", nom, label, var, user, cfg, droits, etat)
        _dire_calculees(plan, schemas, tables, univers)
        plan["fichiers"] = [
            ("%s : %s = %s   (le mot de passe n'est jamais affiché)"
             % (_config.ENV_FICHIER, var, base_core.url_utilisateur(cfg, user)))
            if etat["poser_mdp"] else ("%s : %s inchangée (l'utilisateur garde son mot de passe)"
                                       % (_config.ENV_FICHIER, var)),
            "%s : profils.%s = %s" % (_config.FICHIER, nom,
                                      json.dumps(declaration, ensure_ascii=False))]
        plan["a_reporter"] = _a_reporter("creer", nom, var)
        if avant is not None:
            plan["avertissements"].insert(0, "reprise : %s existe déjà et %s le désigne — il garde "
                                             "son mot de passe" % (user, var))
    except BaseException:
        prep.fermer()
        raise
    prep.plan = plan
    prep.admin = cfg
    prep.etat = etat
    prep.droits = droits
    prep.utilisateur = user
    prep.variable = var
    plan["empreinte"] = _empreinte({"geste": "creer", "nom": nom, "declaration": declaration,
                                    "fond": _fond(plan, etat, actuel)})
    return prep


def _preparer_modification(root, demande, nom, declares, demo, secrets_, univers, ouvrir):
    if demo:
        raise Refus(409, "profils : en démonstration, un profil n'a pas de sources, car tous "
                         "lisent la même base inventée — à faire : rien ; vous les choisirez quand "
                         "vos données seront là")
    spec = declares[nom]
    var = spec.get("url_env") or ""
    if var in _VARIABLES_INTERDITES or not secret.NOM_RX.match(var):
        raise Refus(409, "profils : %s est déclaré avec %s, qui n'est pas la variable d'un profil "
                         "de lecture — à faire : demander à votre IA de lui donner sa variable "
                         "et son utilisateur SQL" % (nom, var or "une variable vide"))
    actuel = secret.valeur(var, root)[0]
    if not actuel:
        raise Refus(409, "profils : %s n'est pas définie sur cet ordinateur, qui ne connaît donc "
                         "pas l'utilisateur SQL du profil %s — à faire : demander à votre IA "
                         "de la définir, puis recharger la page" % (var, nom))
    secrets_.append(actuel)
    secrets_.extend(secret.mdp_de_url(actuel))
    user = _utilisateur_de_url(actuel)
    meta = base_meta(root)
    schemas, tables = lire_sources(demande.get("sources"))
    garder_sources(schemas, tables, univers or {}, meta)
    if not schemas and not tables:
        raise Refus(400, "profils : aucune source cochée — à faire : cocher ce que ce profil lit ; "
                         "un profil qui ne lit plus rien se supprime")
    url_admin, cfg = _admin(root, secrets_)
    _garder_utilisateur(user, cfg, root, declares, sauf=nom, ecrire=True)
    ailleurs = _autre_serveur(actuel, cfg)
    if ailleurs:
        raise Refus(409, "profils : %s désigne l'utilisateur SQL %s sur un autre serveur (%s) que "
                         "l'URL d'administration (%s) : ici, l'utilisateur du même nom est à "
                         "quelqu'un d'autre — à faire : demander à votre IA de définir l'URL "
                         "d'administration du serveur de ce profil, puis recharger la page"
                         % (var, user, ailleurs[0], ailleurs[1]))
    label = (declares[nom].get("label") or nom)
    droits = droits_de(schemas, tables)
    prep = _Prepare(None)
    prep.secrets = secrets_
    prep.conn = _connecter(url_admin, cfg, secrets_, ouvrir)
    try:
        jokers = _lire(MODE, secrets_, base_core.jokers_du_serveur, prep.conn)
        garder_jokers(schemas, meta, jokers)
        avant = _lire(user, secrets_, base_core.show_grants, prep.conn, user, HOTE)
        if avant is None:
            raise Refus(409, "profils : l'utilisateur SQL %s n'existe pas sur ce serveur — à "
                             "faire : demander à votre IA de le recréer (il aura un nouveau "
                             "mot de passe, à reporter au déploiement)" % user)
        _refuser_ecrivain(user, avant, jokers)
        etat, _ = _lire(user, secrets_, base_core.etat_utilisateur, prep.conn, user, HOTE, droits,
                        var, root, avant=avant, jokers=jokers)
        _refuser_etat(user, etat)
        plan = _plan_sql("modifier", nom, label, var, user, cfg, droits, etat)
        plan["fichiers"] = []
        plan["a_reporter"] = [] if etat["conforme"] else _a_reporter("modifier", nom, var)
        if etat["conforme"]:
            plan["rien_a_faire"] = True
            plan["resume"] = ("Le profil « %s » lit déjà exactement ces sources : rien à "
                              "appliquer." % label)
        else:
            _dire_calculees(plan, schemas, tables, univers)
    except BaseException:
        prep.fermer()
        raise
    prep.plan = plan
    prep.admin = cfg
    prep.etat = etat
    prep.droits = droits
    prep.utilisateur = user
    prep.variable = var
    plan["empreinte"] = _empreinte({"geste": "modifier", "nom": nom,
                                    "fond": _fond(plan, etat, actuel)})
    return prep


def kpis_sql_partages(kpis_sql, nom):
    """Le nombre de KPI en SQL PARTAGÉS écrits sous le profil `nom` (leur
    `profil`, celui de l'auteur à l'écriture) : `kpis_sql` de `GET
    /api/profils`, et l'avertissement d'une suppression. Les privés ne se
    comptent jamais : un superadmin ne lit pas le privé d'un autre compte
    (`GET /api/kpisql` le lui cache), et ce nombre ne le lui apprend pas."""
    return sum(1 for d in kpis_sql or ()
               if d.get("profil") == nom and d.get("portee") != "prive")


def _preparer_suppression(root, nom, declares, demo, secrets_, comptes, kpis_sql, ouvrir):
    spec = declares[nom]
    label = spec.get("label") or nom
    rattaches = sorted(str(c.get("email") or c.get("id")) for c in comptes or ()
                       if c.get("profil") == nom)
    if rattaches:
        raise Refus(409, "profils : %d compte%s rattaché%s à %s (%s) — à faire : %s un autre "
                         "profil (onglet Comptes), puis supprimer" % (
                             len(rattaches), "s y sont" if len(rattaches) > 1 else " y est",
                             "s" if len(rattaches) > 1 else "", nom,
                             ", ".join(rattaches[:5]) + (" …" if len(rattaches) > 5 else ""),
                             "leur donner" if len(rattaches) > 1 else "lui donner"))
    if len(declares) <= 1:
        raise Refus(409, "profils : %s est le dernier profil : sans lui, aucun compte ne pourrait "
                         "être créé et l'accès de Claude s'arrêterait — à faire : en créer un "
                         "autre d'abord"
                         % nom)
    n_sql = kpis_sql_partages(kpis_sql, nom)
    avertissements = []
    if n_sql:
        avertissements.append("%d KPI en SQL écrit%s avec ce profil ne se calculer%s plus : un KPI "
                              "en SQL garde le profil que son auteur avait en l'écrivant"
                              % (n_sql, "s" if n_sql > 1 else "", "ont" if n_sql > 1 else "a"))
    # Les PRIVÉS ne se comptent pas — un superadmin ne lit pas le privé d'un
    # autre, ni son nombre — : la phrase se dit toujours, sans chiffre.
    avertissements.append("les KPI en SQL privés et les tables calculées écrits avec ce profil, "
                          "s'il y en a, ne se calculeront plus non plus ; leur nombre reste "
                          "confidentiel")
    prep = _Prepare(None)
    prep.secrets = secrets_
    fichiers = ["%s : profils.%s retiré" % (_config.FICHIER, nom)]
    ordres = []
    var = spec.get("url_env") or ""
    if demo:
        plan = {"geste": "supprimer", "nom": nom, "label": label, "demo": True, "variable": None,
                "utilisateur": None, "cluster": None,
                "resume": "Retirer la déclaration du profil « %s » (%s). En démonstration, il "
                          "n'a ni utilisateur SQL ni variable." % (label, nom),
                "ecarts": {"ajoute": [], "retire": []}, "ordres": [], "fichiers": fichiers,
                "avertissements": avertissements,
                "a_reporter": _a_reporter("supprimer", nom, None),
                "rien_a_faire": False, "confirmer_nom": True}
        prep.plan = plan
        plan["empreinte"] = _empreinte({"geste": "supprimer", "demo": True, "nom": nom,
                                        "spec": spec, "n_sql": n_sql})
        return prep
    if var in _VARIABLES_INTERDITES or not secret.NOM_RX.match(var):
        raise Refus(409, "profils : %s est déclaré avec %s, qui n'est pas la variable d'un profil "
                         "de lecture — à faire : demander à votre IA de le corriger avant de "
                         "le supprimer"
                         % (nom, var or "une variable vide"))
    partage_var = sorted(n for n, p in declares.items() if n != nom and p.get("url_env") == var)
    actuel = secret.valeur(var, root)[0]
    user = None
    if actuel:
        secrets_.append(actuel)
        secrets_.extend(secret.mdp_de_url(actuel))
        user = _utilisateur_de_url(actuel)
    url_admin, cfg = _admin(root, secrets_)
    # Une URL vers un autre serveur : son utilisateur n'est PAS l'homonyme du
    # cluster d'administration — aucun DROP USER, et sa ligne de `.env` reste
    # (le seul endroit où son mot de passe est gardé).
    ailleurs = _autre_serveur(actuel, cfg) if user else None
    dans_env = var in _config.lire_env(root)
    autres = []
    if user and not ailleurs:
        autres = _garder_utilisateur(user, cfg, root, declares, sauf=nom)
    prep.conn = (_connecter(url_admin, cfg, secrets_, ouvrir)
                 if user and not autres and not ailleurs else None)
    avant = None
    jokers = None
    try:
        if prep.conn is not None:
            jokers = _lire(MODE, secrets_, base_core.jokers_du_serveur, prep.conn)
            avant = _lire(user, secrets_, base_core.show_grants, prep.conn, user, HOTE)
            if avant is not None:
                _refuser_ecrivain(user, avant, jokers)
                prep.drop = True
                ordres.append(base_core.ordre_drop(user, HOTE))
                hotes = [h for h in (_lire(user, secrets_, base_core.hotes, prep.conn, user) or [])
                         if h != HOTE]
                if hotes:
                    avertissements.append("les autres lignes d'hôte de %s (%s) restent : ce "
                                          "cockpit ne règle que '%%'" % (user, ", ".join(hotes)))
            else:
                avertissements.append("l'utilisateur SQL %s n'existe plus sur le serveur : rien à "
                                      "y supprimer" % user)
        elif ailleurs:
            avertissements.append("%s désigne %s sur un autre serveur (%s) que l'URL "
                                  "d'administration (%s) : ni cet utilisateur SQL ni %s ne sont "
                                  "touchés — à retirer sur ce serveur-là (votre IA)"
                                  % (var, user, ailleurs[0], ailleurs[1],
                                     ("la ligne de %s" % _config.ENV_FICHIER) if dans_env
                                     else "la variable"))
        elif autres:
            avertissements.append("l'utilisateur SQL %s sert aussi au profil %s : il reste, avec "
                                  "ses droits" % (user, ", ".join(sorted(autres))))
        elif not actuel:
            avertissements.append("%s n'est pas définie sur cet ordinateur : l'utilisateur SQL du "
                                  "profil n'y est pas connu, rien n'est supprimé sur le serveur"
                                  % var)
        else:
            avertissements.append("%s n'est pas une URL MySQL lisible : son utilisateur SQL n'est "
                                  "pas connu, rien n'est supprimé sur le serveur" % var)
    except BaseException:
        prep.fermer()
        raise
    # La ligne de `.env` part avec le profil — jamais une variable qu'un autre
    # profil déclare encore, ni celle qui vise un autre serveur (gardée
    # exprès) ; une valeur posée ailleurs que dans `.env` (l'environnement du
    # processus) ne se retire pas d'ici. Sur le poste, la ligne de `.env` est
    # AUSSI dans l'environnement (`config.charger_env`) : ce n'est pas « posée
    # hors de `.env` ».
    prep.retirer_variable = bool(dans_env and not partage_var and not ailleurs)
    if prep.retirer_variable:
        fichiers.insert(0, "%s : %s retirée" % (_config.ENV_FICHIER, var))
    elif partage_var:
        avertissements.append("%s sert aussi au profil %s : elle reste dans %s"
                              % (var, ", ".join(partage_var), _config.ENV_FICHIER))
    elif os.environ.get(var) and not dans_env and not ailleurs:
        avertissements.append("%s est définie ailleurs que dans %s (l'environnement du serveur) : "
                              "à retirer là où elle est définie" % (var, _config.ENV_FICHIER))
    apres = _recreation_apres(root, nom, declares, cfg, var, actuel if not prep.retirer_variable
                              else None, dans_env and not prep.retirer_variable)
    avertissements.append("Irréversible : %s ; %s"
                          % ("DROP USER est définitif" if prep.drop else
                             "la déclaration retirée peut être recréée à la main", apres))
    quoi = ("son utilisateur SQL %s (DROP USER), " % user) if prep.drop else ""
    plan = {"geste": "supprimer", "nom": nom, "label": label, "demo": False, "variable": var,
            "utilisateur": user,
            "cluster": secret.qui_mysql(cfg) if prep.conn is not None else None,
            "resume": "Supprimer le profil « %s » (%s) : %s%sla déclaration dans %s."
                      % (label, nom, quoi, ("la ligne %s de %s, " % (var, _config.ENV_FICHIER))
                         if prep.retirer_variable else "", _config.FICHIER),
            "ecarts": {"ajoute": [],
                       "retire": [base_core.resume(avant, jokers)] if avant else []},
            "ordres": ordres, "fichiers": fichiers, "avertissements": avertissements,
            "a_reporter": _a_reporter("supprimer", nom, var if actuel or dans_env else None),
            "rien_a_faire": False, "confirmer_nom": True}
    plan = _caviarder_plan(plan, secrets_)
    prep.plan = plan
    prep.admin = cfg
    prep.utilisateur = user
    prep.variable = var
    plan["empreinte"] = _empreinte({"geste": "supprimer", "nom": nom, "spec": spec, "avant": avant,
                                    "drop": prep.drop, "retirer": prep.retirer_variable,
                                    "ordres": ordres, "n_sql": n_sql,
                                    "cluster": plan["cluster"],
                                    "serveur": _serveur_de_url(actuel) if actuel else None})
    return prep


def _recreation_apres(root, nom, declares, cfg, var, reste, reste_dans_env):
    """Ce que fera la RECRÉATION de `nom` une fois ce profil supprimé, pour
    la phrase « Irréversible » du plan : les gardes de `_preparer_creation`,
    dans leur ordre, sur ce qui restera. `var` : la variable qu'il déclare
    aujourd'hui ; `reste` : sa valeur si elle reste posée après la
    suppression (None sinon), `reste_dans_env` : sa ligne de `.env` reste.
    Jamais « un nouveau mot de passe » quand la création refusera."""
    var2, user2 = variable_de(nom), utilisateur_de(nom)
    restants = {n: p for n, p in declares.items() if n != nom}
    pris = sorted(n for n, p in restants.items() if p.get("url_env") == var2)
    if pris:
        return ("recréer ce profil sera refusé tant que %s est la variable du profil %s (votre "
                "IA)" % (var2, ", ".join(pris)))
    sert = sorted(_utilisateurs_des_profils(restants, root).get(user2) or [])
    if sert:
        return ("recréer ce profil sera refusé tant que l'utilisateur SQL %s sert au profil %s "
                "(votre IA)" % (user2, ", ".join(sert)))
    if var2 == var:
        if reste and (_utilisateur_de_url(reste) != user2 or _autre_serveur(reste, cfg)):
            # Elle désigne un autre utilisateur, ou vise un autre serveur : 409.
            return ("%s reste%s : recréer ce profil demandera d'abord de régler cette variable "
                    "(votre IA)" % (var, (" dans %s" % _config.ENV_FICHIER) if reste_dans_env
                                       else ""))
        return "recréer ce profil lui donnera un nouveau mot de passe"
    # Déclaré sur une autre variable que la sienne : la recréation prend
    # BI_DB_<NOM> ; l'ancienne, si elle reste, n'y entre pas.
    if secret.valeur(var2, root)[0]:
        return ("recréer ce profil partira de %s, déjà définie sur cet ordinateur (votre IA la "
                "vérifie d'abord)" % var2)
    return ("recréer ce profil lui donnera un nouveau mot de passe, dans %s%s" % (
        var2, (" (%s, sa variable d'aujourd'hui, reste%s)"
               % (var, (" dans %s" % _config.ENV_FICHIER) if reste_dans_env else ""))
        if reste else ""))


def _refuser_ecrivain(user, avant, jokers):
    """Un utilisateur qui ÉCRIT, où que ce soit, n'est pas un lecteur de
    profil : ce cockpit ne lui retire rien et ne le supprime pas. Ses
    écritures se disent dans le mode du serveur (`jokers`)."""
    ecrit = base_core.ecritures(avant, jokers) if avant else []
    if ecrit:
        raise Refus(409, "profils : l'utilisateur SQL %s a le droit d'écrire (%s) : un profil ne "
                         "fait que lire, et l'ETL ou le cockpit s'en servent peut-être ; rien n'a "
                         "changé — à faire : demander à votre IA un utilisateur SQL de lecture "
                         "pour ce profil"
                         % (user, " | ".join(ecrit)))


def _refuser_etat(user, etat):
    if etat["autres"]:
        raise Refus(409, "profils : l'utilisateur SQL %s a d'autres lignes d'hôte (%s) — ce "
                         "cockpit ne règle que '%%' — à faire : demander à votre IA de les "
                         "régler une à une"
                         % (user, ", ".join(etat["autres"])))
    if etat["tables_absentes"]:
        noms = ", ".join("%s.%s" % c for c in etat["tables_absentes"])
        raise Refus(409, "profils : %s n'existe%s pas (encore) — MySQL refuse un droit sur une "
                         "table absente — à faire : la décocher, ou attendre qu'elle existe"
                         % (noms, "nt" if len(etat["tables_absentes"]) > 1 else ""))
    if etat["retire_ecriture"]:
        raise Refus(409, "profils : l'utilisateur SQL %s perdrait un droit d'écriture (%s) : rien "
                         "n'a changé — à faire : voir avec votre IA" % (user, " | ".join(
                             etat["retire_ecriture"])))


def _dire_calculees(plan, schemas, tables, univers):
    """Un droit sur une table calculée (`tables_calculees_core`) se rejuge à la
    synchronisation suivante : le plan dit ce qui peut arriver."""
    from .visibilite_core import PREFIXE_CALCULEE
    lues = ["%s.%s" % (s, t) for s in schemas for t in (univers or {}).get(s, ())]
    lues += ["%s.%s" % tuple(c) for c in tables]
    lues = sorted(x for x in lues
                  if re.match(r"dwh_[^.]*\." + PREFIXE_CALCULEE, x, re.IGNORECASE))
    if lues:
        plan["avertissements"].append(
            "ce profil lira %s%s, que l'installation calcule. Une table calculée qui lui montre "
            "plus que ses autres droits sera retirée pour tout le monde à la prochaine "
            "synchronisation, avec les cartes qui la lisent. Un superadmin pourra l'autoriser dans "
            "« Demandes »." % (", ".join(lues[:5]), "" if len(lues) <= 5 else " …"))


def _plan_sql(geste, nom, label, var, user, cfg, droits, etat):
    """Le plan d'un geste qui joue des GRANT : résumé lisible, ce qui change,
    les ordres masqués (les noms de schéma dans le mode du serveur que
    l'état a lu — échappés sous jokers, tels quels sous `partial_revokes`
    actif —, tels qu'ils seront joués), le cluster nommé."""
    cible = base_core.utilisateur_sql(user, HOTE)
    ordres = []
    if etat["poser_mdp"]:
        ordres.append(base_core.ordre_mot_de_passe(user, HOTE, "", False)[1])
    # Ceux que `jouer_utilisateur` jouera : le REVOKE ciblé du seul nom à
    # reprendre (le motif sous jokers, le nom échappé sous partial_revokes
    # actif) quand rien d'autre n'est en trop, le global sinon.
    ordres.extend(base_core.ordres_a_jouer(user, HOTE, droits, etat))
    ordres.append("SHOW GRANTS FOR %s   -- attendu : USAGE ; %s"
                  % (cible, base_core._attendu_lisible(droits)))
    lit = ce_qui_se_lit(droits)
    if geste == "creer":
        resume = ("Créer le profil « %s » (%s) : %s, qui lira %s — rien d'autre, en lecture "
                  "seule. Son URL va dans %s sous %s ; sa déclaration dans %s."
                  % (label, nom, ("un utilisateur SQL neuf, %s" % user) if etat["poser_mdp"]
                     else ("l'utilisateur SQL %s, repris" % user), lit,
                     _config.ENV_FICHIER, var, _config.FICHIER))
    else:
        resume = ("Modifier les sources du profil « %s » (%s) : %s lira %s. Ses droits sont "
                  "réécrits (GRANT, REVOKE, GRANT) ; son mot de passe et ses fichiers ne changent "
                  "pas." % (label, nom, user, lit))
    avertissements = []
    # Sous jokers, un droit attendu accordé sous un motif (`etat["en_motif"]`)
    # se rejoue échappé, qu'il couvre déjà une autre base du serveur
    # (`motifs`, jamais nommée à la page) ou non : sans quoi « rien à faire »
    # le garderait. Sous partial_revokes actif, aucun motif.
    en_motif = etat.get("en_motif") or []
    couvrant = [s for s in en_motif if s in (etat.get("motifs") or ())]
    a_venir = [s for s in en_motif if s not in couvrant]
    for noms, quoi in ((couvrant, "couvre aussi une autre base du serveur"),
                       (a_venir, "donnerait aussi toute base de même forme créée sur le serveur")):
        if noms:
            avertissements.append(
                "aujourd'hui, %s lit %s avec un droit où le _ remplace n'importe quel caractère, "
                "et qui %s : ce plan %s"
                % (user, ", ".join(noms), quoi, "le réécrit avec son nom exact"
                   if len(noms) == 1 else "les réécrit avec leur nom exact"))
    # Sous partial_revokes actif, un droit attendu accordé sous un nom échappé
    # (`etat["echappes"]`, accordé échappé sans égard au mode du serveur)
    # désigne une autre base : le plan accorde le nom tel quel, puis retire
    # le nom échappé.
    echappes = etat.get("echappes") or []
    if echappes:
        un = len(echappes) == 1
        avertissements.append(
            "aujourd'hui, %s ne lit pas %s : %s lui %s accordé%s sous un nom échappé, que ce "
            "serveur lit tel quel (une autre base, barre oblique comprise) — ce plan %s sous %s "
            "nom tel quel, puis retire le nom échappé"
            % (user, ", ".join(echappes), "il" if un else "ils", "est" if un else "sont",
               "" if un else "s", "l'accorde" if un else "les accorde", "son" if un else "leur"))
    if etat["absents"]:
        avertissements.append("schéma(s) absent(s) du serveur : %s" % ", ".join(etat["absents"]))
    if geste == "modifier" and etat["en_trop"]:
        avertissements.append("ce que ce plan ne garde pas sera retiré (REVOKE) : les comptes de "
                              "ce profil perdront les cartes qui en dépendent, tout de suite sur "
                              "cet ordinateur, en 5 minutes au plus sur le cockpit en ligne")
    return {"geste": geste, "nom": nom, "label": label, "demo": False, "variable": var,
            "utilisateur": user, "cluster": secret.qui_mysql(cfg), "resume": resume,
            "ecarts": _ecarts_lisibles(etat["avant"], droits, etat["jokers"]), "ordres": ordres,
            "fichiers": [], "avertissements": avertissements, "a_reporter": [],
            "rien_a_faire": False, "confirmer_nom": False,
            "aujourd_hui": (base_core.resume(etat["avant"], etat["jokers"]) if etat["existe"]
                            else None)}


def _fond(plan, etat, actuel=None):
    """Ce qui fait le plan, pour son empreinte : un détail qui change entre
    l'affichage et l'exécution — un droit relu, une ligne d'hôte, la
    variable, le cluster, le serveur que l'URL du profil désigne, les
    ordres (et le mode du serveur, `partial_revokes`, qui les écrit) —
    change l'empreinte."""
    return {"plan": {k: plan.get(k) for k in ("geste", "nom", "label", "variable", "utilisateur",
                                              "cluster", "ordres", "ecarts", "rien_a_faire")},
            "avant": etat["avant"], "poser_mdp": etat["poser_mdp"], "conforme": etat["conforme"],
            "autres": etat["autres"], "var": etat["var"],
            "serveur": _serveur_de_url(actuel) if actuel else None}


def _caviarder_plan(plan, secrets_):
    """Chaque texte du plan (ou du résultat) passé au caviardage — sauf
    l'empreinte, un condensé que rien ne peut contenir."""
    def c(v):
        if isinstance(v, str):
            return secret.caviarder(v, secrets_)
        if isinstance(v, list):
            return [c(x) for x in v]
        if isinstance(v, dict):
            return {k: (x if k == "empreinte" else c(x)) for k, x in v.items()}
        return v
    return c(plan)


def planifier(root, demande, *, comptes=(), univers=None, kpis_sql=(), ouvrir=None):
    """Le PLAN d'un geste (`{"geste": creer|modifier|supprimer, "nom",
    "label"?, "sources"?: {"schemas", "tables"}}`), sans rien écrire →
    `{"geste", "nom", "label", "demo", "variable", "utilisateur", "cluster",
    "resume", "ecarts": {"ajoute", "retire"}, "ordres" (mots de passe
    `***`), "fichiers", "avertissements", "a_reporter", "rien_a_faire",
    "confirmer_nom", "empreinte"}`, caviardé. `comptes` : les comptes de
    l'instance (`comptes_core.lister`), `univers` : ce que le badge voit
    (`univers_du_badge`), `kpis_sql` : les définitions courantes des KPI en
    SQL, `ouvrir` : l'ouvreur de la connexion d'administration (défaut
    `base_core.ouvrir_admin`). Lève Refus."""
    prep = _preparer(root, demande, comptes=comptes, univers=univers, kpis_sql=kpis_sql,
                     ouvrir=ouvrir)
    prep.fermer()
    return _caviarder_plan(prep.plan, prep.secrets)


# ── l'exécution ─────────────────────────────────────────────────────────────

def appliquer(root, demande, empreinte, *, comptes=(), univers=None, kpis_sql=(), ouvrir=None,
              tester=None):
    """Re-planifie `demande`, exige la MÊME empreinte (sinon Refus 409, avec
    le plan neuf : `Refus.plan`), puis exécute — les ordres SQL et leur
    relecture d'abord, les fichiers à la fin (`.env`, puis
    `.doctrine.json`, sous `verrou_reglages`). → `{"geste", "nom", "fait":
    [lignes], "relu", "fichiers": [écrits], "redemarrage": bool,
    "a_reporter", "avertissements"}`, caviardé. `tester(url)` éprouve
    l'URL d'un utilisateur neuf (`secret.tester_mysql`). Lève Refus."""
    prep = _preparer(root, demande, comptes=comptes, univers=univers, kpis_sql=kpis_sql,
                     ouvrir=ouvrir)
    try:
        if prep.plan["empreinte"] != empreinte:
            refus = Refus(409, "profils : le plan a changé depuis son affichage (un droit, une "
                               "variable ou la déclaration) : rien n'a été fait — à faire : relire "
                               "le nouveau plan, puis confirmer de nouveau")
            refus.plan = _caviarder_plan(prep.plan, prep.secrets)
            raise refus
        if prep.plan.get("rien_a_faire"):
            raise Refus(409, "profils : rien à appliquer — ces sources sont déjà celles du profil "
                             "— à faire : rien")
        geste = prep.plan["geste"]
        if geste == "creer":
            r = _executer_creation(root, prep, tester)
        elif geste == "modifier":
            r = _executer_modification(prep)
        else:
            r = _executer_suppression(root, prep)
    finally:
        prep.fermer()
    r.update(geste=prep.plan["geste"], nom=prep.plan["nom"],
             a_reporter=prep.plan["a_reporter"], avertissements=prep.plan["avertissements"])
    return _caviarder_plan(r, prep.secrets)


def _refus_du_serveur(e, prep, quoi):
    """Une erreur du serveur MySQL (ou une garde de `base_core`) pendant
    l'exécution → Refus 502, caviardé. La page ne lit que le CONSTAT — les
    consignes de `base_core` s'adressent à l'agent, au tutoiement, avec une
    commande à taper — et une seule consigne, la sienne ; le texte complet
    va au journal du serveur (`detail`)."""
    if isinstance(e, Refus):
        return e
    if isinstance(e, (base_core.DroitsIncomplets, ValueError)):
        texte, complet = _constat(e), str(e)
    else:
        texte = complet = _texte_du_serveur(e)
    return Refus(502, secret.caviarder(
        "profils : %s — le serveur a refusé : %s — à faire : recharger la page, qui montre l'état "
        "réel, puis le signaler à votre IA" % (quoi, texte), prep.secrets),
        detail=secret.caviarder("%s — %s" % (quoi, complet), prep.secrets))


def _refus_relu(refus, prep):
    """Les écarts que la relecture de SHOW GRANTS a trouvés
    (`jouer_utilisateur` → `refus`) → Refus 502 : leurs constats, une seule
    consigne au vouvoiement ; le texte complet au journal du serveur."""
    return Refus(502, secret.caviarder(
        "profils : %s — à faire : recharger la page, qui montre l'état réel, puis le signaler à "
        "votre IA" % " ; ".join(_constat(x) for x in refus), prep.secrets),
        detail=secret.caviarder(" ; ".join(refus), prep.secrets))


def _cause(e):
    """Pourquoi un fichier ne s'écrit pas, en quelques mots : le constat d'un
    Refus, la raison d'une erreur du système (sans son chemin), sinon la
    classe."""
    if isinstance(e, Refus):
        texte = _constat(e.message)
        return texte[len("profils : "):] if texte.startswith("profils : ") else texte
    if isinstance(e, OSError) and e.strerror:
        return "%s : %s" % (type(e).__name__, e.strerror)
    return type(e).__name__


def _refus_des_fichiers(e, prep, sql_fait, reste):
    """Une écriture de `.env` ou `.doctrine.json` qui échoue → Refus 500,
    caviardé, qui dit ce que le cluster a DÉJÀ reçu (`sql_fait` : DROP USER,
    CREATE USER… — irréversibles, le geste ne se « défait » pas) et ce qui
    reste à faire (`reste`). Jamais une erreur muette après un ordre joué."""
    fait = (("la base de données a déjà reçu %s" % sql_fait) if sql_fait
            else "rien n'a changé dans la base de données")
    return Refus(500, secret.caviarder(
        "profils : %s, mais les fichiers de cet ordinateur n'ont pas pu être écrits (%s) — il "
        "reste : %s — à faire : recharger la page, qui montre l'état réel, puis le signaler à "
        "votre IA"
        % (fait, _cause(e), " ; ".join(reste) or "rien"), prep.secrets),
        detail=secret.caviarder("%s — %s: %s" % (sql_fait or "aucun ordre SQL", type(e).__name__,
                                                  e), prep.secrets))


def _executer_creation(root, prep, tester):
    plan = prep.plan
    nom, var, label = plan["nom"], plan["variable"], plan["label"]
    if plan.get("demo"):
        try:
            with verrou_reglages(root):
                declarer(root, nom, var, label)
        except Refus:
            raise
        except Exception as e:  # noqa: BLE001
            raise _refus_des_fichiers(e, prep, None, ["déclarer profils.%s dans %s"
                                                      % (nom, _config.FICHIER)])
        return {"fait": ["%s : profils.%s déclaré" % (_config.FICHIER, nom)], "relu": None,
                "fichiers": [_config.FICHIER], "redemarrage": True}
    fait, url = [], {}

    def poser_url(u):
        url["u"] = u                    # écrite À LA FIN, ou dans garder_url
        prep.secrets.append(u)
        prep.secrets.extend(secret.mdp_de_url(u))

    ecrits = []

    def garder_url():
        """Un mot de passe tiré ne se perd pas : la suite a échoué, mais
        l'URL se garde — le geste se rejoue (`reprise`). → vrai si plus rien
        n'attend (écrite, ou rien à écrire)."""
        if not url.get("u"):
            return True
        try:
            with verrou_reglages(root):
                _config.ecrire_env(root, var, url["u"])
            del url["u"]
            ecrits.append(_config.ENV_FICHIER)
            return True
        except Exception:  # noqa: BLE001 — l'erreur d'origine reste celle qu'on dit
            return False

    try:
        try:
            res = base_core.jouer_utilisateur(prep.conn, prep.admin, prep.utilisateur, HOTE,
                                              prep.droits, var, prep.etat, dire=fait.append,
                                              poser_url=poser_url,
                                              secret_tire=prep.secrets.append)
        except Exception as e:  # noqa: BLE001
            raise _refus_du_serveur(e, prep, "la création de %s" % prep.utilisateur)
        if res["refus"]:
            raise _refus_relu(res["refus"], prep)
        if url.get("u") and tester is not None:
            test = tester(url["u"])
            if test.get("etat") == "echec":
                raise Refus(502, secret.caviarder(
                    "profils : %s a reçu ses droits, mais il n'arrive pas à se connecter depuis "
                    "cet ordinateur (%s) : son URL est gardée dans %s, le profil n'est pas créé — "
                    "à faire : demander à votre IA de vérifier les sources de confiance de "
                    "la base de données, puis recréer le profil (il sera repris)"
                    % (prep.utilisateur, test.get("detail"), _config.ENV_FICHIER), prep.secrets),
                    detail=secret.caviarder("%s — %s" % (test.get("detail"), test.get("a_faire")),
                                            prep.secrets))
        elif tester is not None:
            # Une reprise : l'utilisateur garde son mot de passe, que la
            # variable du poste porte — encore faut-il qu'elle l'ouvre ; sinon
            # le profil serait déclaré sur une connexion morte.
            actuel = secret.valeur(var, root)[0]
            test = tester(actuel) if actuel else {"etat": "echec", "detail": "%s absente" % var}
            if test.get("etat") == "echec":
                raise Refus(502, secret.caviarder(
                    "profils : %s a reçu ses droits, mais %s ne permet pas de se connecter depuis "
                    "cet ordinateur (%s) : le profil n'est pas créé — à faire : demander à votre "
                    "IA de changer son mot de passe, puis recréer le profil"
                    % (prep.utilisateur, var, test.get("detail")), prep.secrets))
        try:
            with verrou_reglages(root):
                if url.get("u"):
                    _config.ecrire_env(root, var, url["u"])
                    del url["u"]
                    ecrits.append(_config.ENV_FICHIER)
                    fait.append("✓ %s enregistrée dans %s (le mot de passe n'est pas affiché)"
                                % (var, _config.ENV_FICHIER))
                declarer(root, nom, var, label)
                ecrits.append(_config.FICHIER)
                fait.append("✓ %s : profils.%s déclaré" % (_config.FICHIER, nom))
        except Exception as e:  # noqa: BLE001
            cible = base_core.utilisateur_sql(prep.utilisateur, HOTE)
            sql_fait = ("CREATE USER %s et ses droits" % cible if res["mdp_pose"]
                        else None if prep.etat["conforme"]
                        else "les droits de %s (GRANT, REVOKE, GRANT)" % cible)
            reste = []
            if not garder_url():
                reste.append("son mot de passe n'a pas été gardé : demander à votre IA de le "
                             "changer et de définir %s" % var)
            reste.append("déclarer profils.%s dans %s (recréer le profil le reprendra)"
                         % (nom, _config.FICHIER))
            raise _refus_des_fichiers(e, prep, sql_fait, reste)
    finally:
        garder_url()
    return {"fait": fait, "relu": base_core.resume(res["relus"], prep.etat["jokers"]),
            "fichiers": ecrits, "redemarrage": bool(ecrits)}


def _executer_modification(prep):
    fait = []
    try:
        res = base_core.jouer_utilisateur(prep.conn, prep.admin, prep.utilisateur, HOTE,
                                          prep.droits, prep.variable, prep.etat, dire=fait.append)
    except Exception as e:  # noqa: BLE001
        raise _refus_du_serveur(e, prep, "les droits de %s" % prep.utilisateur)
    if res["refus"]:
        raise _refus_relu(res["refus"], prep)
    return {"fait": fait, "relu": base_core.resume(res["relus"], prep.etat["jokers"]),
            "fichiers": [], "redemarrage": False}


def _executer_suppression(root, prep):
    plan, fait, ecrits = prep.plan, [], []
    if prep.drop:
        try:
            base_core.supprimer_utilisateur(prep.conn, prep.utilisateur, HOTE, root,
                                            admin=(prep.admin or {}).get("user"))
        except Exception as e:  # noqa: BLE001
            raise _refus_du_serveur(e, prep, "la suppression de %s" % prep.utilisateur)
        fait.append("✓ %s" % base_core.ordre_drop(prep.utilisateur, HOTE))
    env_fait = not prep.retirer_variable
    try:
        with verrou_reglages(root):
            if prep.retirer_variable and _config.retirer_env(root, prep.variable):
                ecrits.append(_config.ENV_FICHIER)
                fait.append("✓ %s retirée de %s" % (prep.variable, _config.ENV_FICHIER))
            env_fait = True
            retirer_declaration(root, plan["nom"])
            ecrits.append(_config.FICHIER)
            fait.append("✓ %s : profils.%s retiré" % (_config.FICHIER, plan["nom"]))
    except Exception as e:  # noqa: BLE001
        if isinstance(e, Refus) and not prep.drop and not ecrits:
            raise                       # rien n'a bougé : le refus tel quel
        reste = ([] if env_fait else ["retirer %s de %s" % (prep.variable, _config.ENV_FICHIER)])
        reste.append("retirer profils.%s de %s" % (plan["nom"], _config.FICHIER))
        raise _refus_des_fichiers(
            e, prep, base_core.ordre_drop(prep.utilisateur, HOTE) if prep.drop else None, reste)
    return {"fait": fait, "relu": None, "fichiers": ecrits, "redemarrage": True}


def renommer(root, nom, label):
    """Le LIBELLÉ d'un profil déclaré → `{"nom", "label", "change",
    "a_reporter"}` ; un libellé identique n'écrit rien (`change` faux).
    Refus 400 (libellé), 404 (non déclaré), 409 (libellé d'un autre
    profil)."""
    nom = valider_nom(nom)
    label = valider_libelle(label, nom)
    with verrou_reglages(root):
        declares = _declares(root)
        if nom not in declares:
            raise Refus(404, "profils : %s n'est pas déclaré dans %s — à faire : recharger la page"
                             % (nom, _config.FICHIER))
        garder_libelle_libre(declares, label, nom)
        change = (declares[nom].get("label") or nom) != label
        if change:
            poser_libelle(root, nom, label)
    return {"nom": nom, "label": label, "change": change,
            "a_reporter": _a_reporter("libelle", nom, None) if change else []}


# ── la CLI ──────────────────────────────────────────────────────────────────

def main(argv=None):
    p = cli_core.Analyseur(prog="core.profils_core", description=USAGE, epilog=EPILOG,
                           formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--root", default=None, help="la racine de l'instance")
    sub = p.add_subparsers(dest="cmd")
    li = sub.add_parser("lister", help="les profils déclarés, leur variable définie ou non")
    li.add_argument("--json", action="store_true")
    lb = sub.add_parser("libelle", help="changer le libellé d'un profil (la clé ne change pas)")
    lb.add_argument("nom")
    lb.add_argument("label")
    args = p.parse_args(argv)
    if not args.cmd:
        p.print_help()
        return 0
    root = secret.racine(args.root)
    try:
        if args.cmd == "lister":
            declares = _declares(root)
            lignes = [{"nom": n, "label": s.get("label") or n, "url_env": s.get("url_env"),
                       "url_posee": bool(secret.valeur(s.get("url_env") or "", root)[0])}
                      for n, s in sorted(declares.items())]
            if args.json:
                print(json.dumps({"profils": lignes, "demo": en_demo(root)}, ensure_ascii=False,
                                 indent=2))
            else:
                for x in lignes:
                    print("%s — %s (%s : %s)" % (x["nom"], x["label"], x["url_env"],
                                                 "posée" if x["url_posee"] else "absente"))
                if not lignes:
                    print("aucun profil déclaré dans %s" % _config.FICHIER)
            return 0
        r = renommer(root, args.nom, args.label)
        print("✓ %s : « %s » — à reporter : %s" % (r["nom"], r["label"], " ; ".join(
            r["a_reporter"])))
        return 0
    except Refus as e:
        print("✗ %s" % e.message, file=sys.stderr)
        return 1
    except Exception as e:  # noqa: BLE001 — jamais une trace, jamais un secret
        print("profils_core : erreur interne — %s: %s" % (
            type(e).__name__, secret.caviarder(str(e), secret.valeurs_secretes(root))),
            file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
