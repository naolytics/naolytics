"""`.doctrine.json` — le seul fichier de réglage d'une instance.

    {"conn_factory": "bi.cache:_conn", "kpi_glob": "bi/kpis/",
     "freshness_source": "…", "meta_db": "…", "meta_prefix": "…", "control_plane": "https://…",
     "profils": {"standard": {"url_env": "BI_DB_STANDARD", "label": "…"}}}

Tout le châssis le lit ici, et nulle part ailleurs : la base des
métadonnées (`db_core`), la fabrique de connexion (le rejeu de calibration,
la télémétrie, le rapport mensuel, le socle web), le dossier des KPI (le
harnais), l'adresse du control plane (la synchro). Une clé inconnue s'ignore :
`local_markers`, que d'anciennes instances portent encore, en est une. Un
fichier ABSENT vaut les défauts — une instance sans `.doctrine.json`
fonctionne, elle ne parle simplement à personne ; un fichier présent mais
illisible est une erreur qui se dit (`ConfigError`),
parce qu'une virgule de trop ne doit pas désarmer la garantie en silence.

La clé de licence vit dans `.doctrine-licence` (`FICHIER_CLE`), à la
racine, VERSIONNÉE : une clé JWT signée par Naolytics, liée à cette
instance (`instance_id` au premier niveau du marqueur
`.doctrine-core.json`). Elle descend avec le dépôt chez quiconque le
clone, et ne sert nulle part ailleurs : elle est l'identifiant de
l'instance auprès du control plane, et le cockpit, le MCP et les calculs
d'une autre instance la refusent. Elle s'écrit par les moteurs (l'amorce,
la synchro, le cockpit, `licence_core recuperer`), jamais par une
conversation. Un jeton `dc1.` se lit encore dans la variable
`DOCTRINE_LICENCE_TOKEN` (le worker), sinon dans le `.env` de la racine.
`cles_locales` rend ces sources, `jeton` la meilleure clé valable d'entre
elles pour l'instance — jamais la clé valable d'une AUTRE instance —,
`cle_d_adoption` celle dont une instance sans `instance_id` au marqueur
adopte l'identifiant (le fichier et le `.env` de la racine avant
l'environnement du processus) : le core cesse de servir sans clé — la
vérification est celle de `sync.licence`, la décision celle du juge
(`licence_core.droit`). `dockerfile_copie_la_cle` dit si le Dockerfile
de l'instance la copie dans l'image (le nom, ou la forme tolérante
`.doctrine-licenc[e]` qui laisse l'image se construire sans elle) : la
mesure commune de `core.sync migrated` et du vérificateur.

Le `.env` est le seul coffre du poste — git-ignoré, droits 0600, écrit par
l'amorce ou par `python3 -m core.secret`, jamais par une conversation :
`lire_env`, `ecrire_env`, `retirer_env` et `charger_env` en sont les portes,
et aucune ne rend une valeur à l'écran — elles rendent des NOMS. Aucune
fonction de ce module n'imprime non plus une clé de licence : ses messages
nomment le fichier, jamais la valeur.

Stdlib uniquement : ce module descend avec le moteur de synchro et se
charge sur un clone nu, sans venv.
"""
import json
import os
import re
import tempfile
from pathlib import Path

FICHIER = ".doctrine.json"
# L'adresse du control plane est une constante du moteur : la même pour
# toutes les instances, pas un réglage à recopier. `control_plane` dans
# `.doctrine.json` ne sert qu'à viser un control plane de développement ;
# `null` désactive tout envoi (la synchro le dit : `unconfigured`).
CONTROL_PLANE = "https://hub.naolytics.ai"
TOKEN_ENV = "DOCTRINE_LICENCE_TOKEN"
# La clé de licence versionnée, à la racine de l'instance. Jamais listée
# dans `manifest.json` : elle est à l'instance, la descente n'y touche pas.
FICHIER_CLE = ".doctrine-licence"
# Sa forme TOLÉRANTE dans un `COPY` (`.doctrine-licenc[e]`) : un motif qui
# ne correspond à rien ne fait pas échouer un `COPY` qui a d'autres
# sources — l'image se construit avant que la clé soit versionnée.
MOTIF_CLE = FICHIER_CLE[:-1] + "[" + FICHIER_CLE[-1] + "]"
# Le marqueur du core, qui porte l'instance attendue (`instance_id`).
MARQUEUR = ".doctrine-core.json"
# Une clé fait quelques centaines d'octets : on ne lit pas plus loin.
_CLE_LECTURE_MAX = 8192
TIMEOUT_S = 15
DEFAUTS = {
    "meta_db": None,          # None : BI_META_DB en repli, sinon etl_meta (db_core)
    "meta_prefix": None,
    "conn_factory": None,
    "kpi_glob": "bi/kpis/",
    "freshness_source": None,
    "control_plane": CONTROL_PLANE,
    # Les PROFILS : un niveau de droits = un utilisateur SQL, dont l'URL vit
    # dans l'environnement (`url_env`). Le web et le MCP lisent la même liste.
    "profils": {},
    # La DÉMONSTRATION : l'instance tourne sur une base inventée (posée par
    # l'amorce, retirée quand l'entrepôt arrive). Seul un `true` JSON
    # l'allume : une chaîne « false » qui vaudrait vrai ferait taire la
    # santé d'une instance réelle.
    "demo": False,
    # Les ICÔNES de la barre : {clé d'onglet ou de porte : nom d'un
    # pictogramme du core} (core/web/core.js, ICONES_NAV — `tendance`,
    # `barres`, `equipe`, `portefeuille`…). Une entrée sans icône prend le
    # pictogramme neutre ; un nom inconnu aussi.
    "icones": {},
    # Le CALENDRIER de l'entreprise, que suit le sélecteur de période du
    # cockpit (`core/periode_core.py`) : `{"ouverture": "AAAA-MM", "exercice":
    # ["AAAA-MM", "AAAA-MM"], "exercices": [["AAAA-MM", "AAAA-MM"], …],
    # "cloture": 1..12, "defaut": raccourci}`, chaque clé facultative —
    # `cloture` donne la règle des exercices, `exercices` la surcharge avec
    # les dates de l'entreprise. None : l'année civile, sans ouverture.
    "calendrier": None,
    # Les VUES du châssis que l'instance éteint (`VUES`) : seul un `false`
    # JSON éteint. Rien ne s'allume par ici — le core sait quand une vue a
    # un sens (« Mon espace » sous un compte) ; l'instance peut seulement la
    # retirer de sa navigation.
    "vues": {},
    # L'exécutant du POSTE (`core.poste_core`) : les synchros qu'aucun
    # worker ne joint (un dossier du poste, une base qui filtre les
    # adresses), lancées par launchd ou systemd. `etapes` : [[nom, module,
    # délai en secondes]], chaque module lancé par `python -m`.
    "poste": {"etapes": [], "intervalle_s": 3600},
    # Le DÉPLOIEMENT (`core.deploy_core`) : la plateforme et l'application
    # visée — `{"plateforme": "digitalocean", "app_id": …}`, et pour une
    # création `nom`, `region`, `depot`, `branche`, `taille`, `domaine`.
    "deploiement": {},
    # Le RECALCUL DE FOND du web déployé : une valeur calculée par un autre
    # code (après une descente, un module retouché) s'y recalcule à la
    # lecture, une à la fois, pour les cartes légères (server_core,
    # `PERIME_DUREE_MAX_MS`). Seul un `false` JSON l'éteint, quand le
    # conteneur web n'a pas la mémoire du pré-calcul : la valeur se sert
    # alors marquée périmée jusqu'au passage du worker.
    "recalcul_de_fond": True,
}
ENV_FICHIER = ".env"
# Un nom de pictogramme : ce que le front accepte (core.js, NOM_ICONE).
_NOM_ICONE = re.compile(r"^[a-z0-9_-]{1,32}$")
# Les vues du châssis qu'une instance peut éteindre (`vues`). Toute autre
# clé s'ignore, `accueil`, `capot` et `installation` compris : elles ne
# nomment aucune vue.
VUES = ("doctrine", "espace")
# Les clés de `deploiement`, toutes des chaînes. `base_id` : le serveur de
# base de données que l'installation a créé chez l'hébergeur
# (`hebergeur_core base`) — son identifiant, jamais son adresse.
DEPLOIEMENT_CLES = ("plateforme", "app_id", "base_id", "nom", "region", "depot", "branche",
                    "taille", "domaine")
# Le délai d'une étape du poste qui n'en dit pas, et l'intervalle le plus
# court entre deux passages (un passage qui en chevauche un autre se
# marcherait dessus).
POSTE_DELAI_S = 600
POSTE_INTERVALLE_MIN_S = 300
_MODULE_PY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*$")


class ConfigError(Exception):
    """`.doctrine.json` présent mais illisible."""


def racine(depart=None):
    """Le dossier de l'instance : le premier, de `depart` (ou du répertoire
    courant) vers ses parents, qui contient `.doctrine.json` — sinon le
    dossier qui contient `core/` (ce fichier vit dans `core/sync/`), s'il
    porte un marqueur `.doctrine-core.json` ; sinon le répertoire courant.
    Une instance se reconnaît à ses fichiers, pas à un réglage de plus."""
    depart = Path(depart or os.getcwd()).resolve()
    for d in (depart, *depart.parents):
        if (d / FICHIER).is_file():
            return d
    ici = Path(__file__).resolve().parents[2]
    if (ici / FICHIER).is_file() or (ici / ".doctrine-core.json").is_file():
        return ici
    return depart


def base_meta_declaree(root):
    """Vrai si `.doctrine.json` déclare une base méta (`conn_factory`) hors
    démonstration — une instance dont le cockpit a des comptes à garder, et
    dont la base méta du poste est celle du déploiement. LE prédicat du
    harnais (`check_migration_pending`) et de `core.sync migrated` : deux
    copies divergeraient sur la seule question qui décide d'un blocage. Le
    JSON brut, sans normalisation : un fichier illisible vaut faux."""
    try:
        reglages = json.loads((Path(root) / FICHIER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (isinstance(reglages, dict) and bool(reglages.get("conn_factory"))
            and reglages.get("demo") is not True)


def charger(root=None):
    """Les réglages de l'instance : les défauts, recouverts par le fichier.
    Les clés inconnues sont ignorées (un fichier d'une version future se
    lit encore) ; une valeur du mauvais type reprend son défaut."""
    cfg = json.loads(json.dumps(DEFAUTS))
    f = Path(root if root is not None else racine()) / FICHIER
    if not f.is_file():
        return cfg
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001 — JSON cassé, encodage : on le dit
        raise ConfigError("%s illisible (%s: %s)" % (FICHIER, type(e).__name__, e))
    if not isinstance(data, dict):
        raise ConfigError("%s illisible : un objet JSON est attendu" % FICHIER)
    for k, v in data.items():
        if k not in cfg:
            continue
        if k in ("conn_factory", "freshness_source", "meta_db", "meta_prefix"):
            cfg[k] = v.strip() if isinstance(v, str) and v.strip() else None
        elif k == "profils":
            cfg[k] = _profils(v)
        elif k == "demo":
            cfg[k] = v is True
        elif k == "recalcul_de_fond":
            cfg[k] = v is not False
        elif k == "icones":
            cfg[k] = _icones(v)
        elif k == "calendrier":
            cfg[k] = _calendrier(v)
        elif k == "vues":
            cfg[k] = _vues(v)
        elif k == "poste":
            cfg[k] = _poste(v)
        elif k == "deploiement":
            cfg[k] = _deploiement(v)
        elif k == "control_plane":
            if v is None:
                cfg[k] = None                 # désactivé, explicitement
            elif isinstance(v, str) and v.strip():
                cfg[k] = v.strip()            # un control plane de développement
            # "" ou une valeur d'un autre type : le défaut du moteur reste
        elif isinstance(v, str):
            cfg[k] = v.strip()
    return cfg


def _profils(v):
    """`{nom: {"url_env": …, "label": …}}` — une entrée sans `url_env` est
    ignorée : un profil dont on ne sait pas ouvrir la connexion n'en est
    pas un."""
    out = {}
    if not isinstance(v, dict):
        return out
    for nom, spec in v.items():
        if not isinstance(nom, str) or not nom.strip() or not isinstance(spec, dict):
            continue
        url_env = str(spec.get("url_env") or "").strip()
        if not url_env:
            continue
        out[nom.strip()] = {"url_env": url_env, "label": str(spec.get("label") or nom).strip()}
    return out


def _icones(v):
    """`{clé: nom}` — une clé non vide (64 caractères au plus), un nom de
    pictogramme bien formé ; le reste est ignoré : une icône est un
    confort, une faute de frappe ne désarme rien."""
    out = {}
    if not isinstance(v, dict):
        return out
    for cle, nom in v.items():
        if not isinstance(cle, str) or not cle.strip() or len(cle.strip()) > 64:
            continue
        if not isinstance(nom, str) or not _NOM_ICONE.match(nom.strip()):
            continue
        out[cle.strip()] = nom.strip()
    return out


# Les clés que lit le moteur de la période ; leur validation fine (un mois
# AAAA-MM, un exercice ordonné, un raccourci connu) est la sienne
# (`periode_core.lire_calendrier`), qui DIT une valeur illisible au lieu de la
# taire — ce module se charge sur un clone nu et ne connaît pas les raccourcis.
_CLES_CALENDRIER = ("ouverture", "exercice", "exercices", "cloture", "defaut")


def _calendrier(v):
    """`{"ouverture", "exercice", "exercices", "cloture", "defaut"}` tels qu'écrits (les
    autres clés ignorées), ou None quand `calendrier` n'est pas un objet."""
    if not isinstance(v, dict):
        return None
    return {c: v[c] for c in _CLES_CALENDRIER if c in v}


def _vues(v):
    """`{nom: False}` des seules vues du châssis (`VUES`) qu'un `false` JSON
    éteint — un `"false"`, un `0` ou une clé inconnue ne valent rien : une
    vue éteinte par erreur se verrait moins qu'une faute de frappe."""
    if not isinstance(v, dict):
        return {}
    return {nom: False for nom in VUES if v.get(nom) is False}


def _entier(v, defaut):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return defaut
    return int(v)


def _poste(v):
    """`{"etapes": [[nom, module, délai_s]], "intervalle_s": n}` — une étape
    se lit aussi en objet (`{"nom", "module", "delai_s"}`). Une étape sans
    nom, ou dont le module n'est pas un chemin de module Python, est
    ignorée : `python -m` ne lancerait pas autre chose qu'un module, et
    l'exécutant ne lance jamais une commande arbitraire — ni un module hors
    de l'instance, refusé à chaque passage
    (`poste_core.module_de_l_instance`). Un délai absent ou
    illisible vaut `POSTE_DELAI_S` ; l'intervalle se borne par le bas à
    `POSTE_INTERVALLE_MIN_S`."""
    out = {"etapes": [], "intervalle_s": 3600}
    if not isinstance(v, dict):
        return out
    for e in v.get("etapes") or []:
        if isinstance(e, dict):
            e = [e.get("nom"), e.get("module"), e.get("delai_s")]
        if not isinstance(e, (list, tuple)) or len(e) < 2:
            continue
        nom, module = e[0], e[1]
        if not isinstance(nom, str) or not nom.strip() or not isinstance(module, str) \
                or not _MODULE_PY.match(module.strip()):
            continue
        delai = _entier(e[2] if len(e) > 2 else None, POSTE_DELAI_S)
        out["etapes"].append([nom.strip()[:80], module.strip(),
                              delai if delai > 0 else POSTE_DELAI_S])
    intervalle = _entier(v.get("intervalle_s"), 3600)
    out["intervalle_s"] = max(POSTE_INTERVALLE_MIN_S, intervalle)
    return out


def _deploiement(v):
    """Les seules clés connues (`DEPLOIEMENT_CLES`), en chaînes non vides —
    l'identifiant de l'application compris : un nombre n'en est pas un."""
    if not isinstance(v, dict):
        return {}
    return {k: v[k].strip() for k in DEPLOIEMENT_CLES
            if isinstance(v.get(k), str) and v[k].strip()}


def _racine_de(root):
    return Path(root if root is not None else racine())


def lire_cle_fichier(root=None):
    """Le contenu de `.doctrine-licence` à la racine `root` (celle de
    l'instance si None), un saut de ligne final retiré — ou None si le
    fichier est absent ou ne se lit pas. Le contenu n'est pas jugé ici : un
    fichier qui porte autre chose qu'exactement une clé (deux lignes, une
    ligne vide, un `dc1.`) se rend tel quel, et la vérification le dit
    illisible — un fichier abîmé ne se confond pas avec un fichier absent.
    Lecture bornée, jamais d'exception."""
    try:
        with open(str(_racine_de(root) / FICHIER_CLE), "rb") as f:
            brut = f.read(_CLE_LECTURE_MAX + 1)
    except Exception:  # noqa: BLE001 — absent, dossier illisible, cwd disparu
        return None
    texte = brut.decode("utf-8", errors="replace")
    # Une seule fin de ligne, `\n` ou `\r\n` (un poste Windows qui convertit).
    if texte.endswith("\r\n"):
        return texte[:-2]
    if texte.endswith("\n"):
        return texte[:-1]
    return texte


def ecrire_cle_fichier(root, cle):
    """Écrit la clé dans `.doctrine-licence` à la racine `root` : une seule
    ligne et son saut de ligne, ATOMIQUEMENT (un fichier temporaire voisin
    puis `os.replace` — un fichier versionné n'est jamais à moitié écrit),
    droits 0644 : il est commité, il n'a rien d'un coffre. `ValueError` sur
    une valeur qui n'est pas une clé d'une ligne (vide, blancs, saut de
    ligne, octet nul, plus de 4096 caractères) ; le message nomme le
    fichier, JAMAIS la valeur. La clé n'est pas vérifiée ici : l'appelant
    écrit une clé qu'il a jugée valable (`licence.valable`). Rend le
    chemin écrit."""
    if not isinstance(cle, str):
        raise ValueError("%s : une clé (chaîne) est attendue" % FICHIER_CLE)
    cle = cle.strip()
    if (not cle or len(cle) > 4096 or "\x00" in cle or any(c.isspace() for c in cle)
            or len(("x" + cle + "x").splitlines()) > 1):
        raise ValueError("%s : valeur refusée — une clé de licence tient sur une seule ligne, sans "
                         "espace" % FICHIER_CLE)
    f = _racine_de(root) / FICHIER_CLE
    fd, tmp = tempfile.mkstemp(prefix=FICHIER_CLE + ".", suffix=".tmp", dir=str(f.parent))
    try:
        os.chmod(tmp, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as h:
            h.write(cle + "\n")
            h.flush()
            os.fsync(h.fileno())
        os.replace(tmp, str(f))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    os.chmod(str(f), 0o644)
    return f


def instance_attendue(root=None):
    """L'instance que les clés doivent nommer : `instance_id` au PREMIER
    NIVEAU du marqueur `.doctrine-core.json`, ou None (absent, illisible,
    vide). Posé par l'amorçage, puis — s'il manque — par la synchro ou
    `licence_core` depuis une clé VÉRIFIÉE : jamais d'une donnée non
    signée. Absent, toute clé valable est acceptée ; posé, la clé d'une
    autre instance est ignorée. Jamais d'exception."""
    try:
        data = json.loads((_racine_de(root) / MARQUEUR).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — un marqueur absent ou abîmé ne nomme personne
        return None
    v = data.get("instance_id") if isinstance(data, dict) else None
    return v.strip() if isinstance(v, str) and v.strip() else None


def cles_locales(root=None):
    """Les clés du poste, `[(cle, source)]`, dans l'ordre où elles se
    présentent : `.doctrine-licence` (`"fichier"`, même vide ou abîmé —
    la vérification dira « illisible »), puis la variable
    `DOCTRINE_LICENCE_TOKEN` et le `.env` de `root` (`"environnement"`,
    non vides seulement, une valeur répétée une fois). La base méta n'est
    pas lue ici : ce module se charge sur un clone nu, sans pilote SQL —
    `licence_core` y ajoute la table `licence_cles`. Jamais d'exception."""
    out = []
    cle = lire_cle_fichier(root)
    if cle is not None:
        out.append((cle, "fichier"))
    for v in ((os.environ.get(TOKEN_ENV) or "").strip(),
              (lire_env(root).get(TOKEN_ENV) or "").strip()):
        if v and all(v != c for c, _ in out):
            out.append((v, "environnement"))
    return out


def _marqueur(root):
    try:
        data = json.loads((_racine_de(root) / MARQUEUR).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — absent ou abîmé : rien n'y est dit
        return {}
    return data if isinstance(data, dict) else {}


def cle_d_adoption(root=None, marqueur=None):
    """`(cle, info)` : la clé VALABLE (signée par Naolytics) dont l'instance
    adopte l'identifiant quand le marqueur n'en porte pas encore
    (`instance_id` absent au premier niveau) — `(None, None)` sans aucune.
    L'ordre dit à qui est la racine, pas quelle clé s'arrête le plus tard :
    d'abord une clé dont le `sub` est l'`instance_id` que nomme le bloc
    `licence` du marqueur ; puis `.doctrine-licence` ; puis le `.env` de la
    racine ; la variable `DOCTRINE_LICENCE_TOKEN` du processus EN
    DERNIER — un poste qui exporte la variable d'une autre instance (un
    diagnostic, un intégrateur qui suit plusieurs clients) ne lie pas
    celle-ci à l'autre. `marqueur` : le marqueur déjà lu (sinon relu).
    Jamais d'exception."""
    from . import licence
    try:
        m = marqueur if isinstance(marqueur, dict) else _marqueur(root)
        bloc = m.get("licence") if isinstance(m.get("licence"), dict) else {}
        indice = bloc.get("instance_id")
        sources = [(lire_cle_fichier(root), "fichier"),
                   ((lire_env(root).get(TOKEN_ENV) or "").strip() or None, "environnement"),
                   ((os.environ.get(TOKEN_ENV) or "").strip() or None, "environnement")]
        if isinstance(indice, str) and indice.strip():
            cle, info, _, _ = licence.meilleure(sources, indice.strip())
            if info is not None:
                return cle, info
        for cle, source in sources:
            cle, info, _, _ = licence.meilleure([(cle, source)])
            if info is not None:
                return cle, info
    except Exception:  # noqa: BLE001 — rien d'adopté plutôt qu'une adoption hasardeuse
        pass
    return None, None


def instance_visee(root=None):
    """L'instance dont les clés comptent ici : l'instance attendue
    (`instance_attendue`), sinon celle que la racine adopterait
    (`cle_d_adoption`), sinon None."""
    attendue = instance_attendue(root)
    if attendue:
        return attendue
    info = cle_d_adoption(root)[1]
    return info["instance_id"] if info else None


def jeton(root=None):
    """La clé de licence de l'instance `root` (la racine si None) : la
    MEILLEURE clé locale valable (`licence.meilleure` sur `cles_locales`)
    pour l'instance visée (`instance_visee` : l'attendue, sinon celle que la
    racine adopterait) — c'est elle qui part en `Bearer` vers le control
    plane. Jamais la clé VALABLE d'une autre instance : sans clé de
    l'instance, rien de valable ne part — le repli ne rend qu'une valeur
    ILLISIBLE (ou une clé lisible de l'instance visée qui ne vérifie pas
    ici), pour que son refus se dise encore (le control plane la refuse, et
    le refus se voit) ; None sans aucune. Le core qui sert ne la prend pas
    d'ici : le juge (`licence_core.droit`) refait le choix avec la base
    méta, et `licence_core.porteur` aussi pour les canaux montants."""
    from . import licence
    cles = cles_locales(root)
    visee = instance_visee(root)
    meilleure = licence.meilleure(cles, visee)[0]
    if meilleure:
        return meilleure
    for c, _ in cles:
        if not c or not c.strip():
            continue
        info = licence.lire(c)
        if info is None or (visee and info["instance_id"] == visee):
            return c.strip()
    return None


# ── l'image : le Dockerfile copie-t-il la clé ? ─────────────────────────────
#
# Le core déployé lit la clé dans son image : sans une instruction `COPY`
# qui nomme `.doctrine-licence` (ou sa forme tolérante), le cockpit et le
# MCP déployés refusent. LE prédicat de `core.sync migrated` (le
# franchissement de `SEUIL_LICENCE`) et du vérificateur (`core.verifier`, le
# contrôle `licence`) : deux lectures divergeraient sur la question qui
# décide d'un refus.

# Une option d'instruction (`--chown=…`, `--chmod=…`, `--link`, `--from=…`).
_OPTION_DOCKER = re.compile(r"^--\S*$")


def _instructions_dockerfile(texte):
    """Les instructions d'un Dockerfile, une par élément, comme Docker les
    lit : lignes vides et commentaires (`#` en tête de ligne, y compris au
    milieu d'une instruction continuée) retirés, suites (`\\` en fin de
    ligne) recollées."""
    out, courante = [], ""
    for ligne in texte.splitlines():
        s = ligne.strip()
        if not s or s.startswith("#"):
            continue
        if s.endswith("\\"):
            courante += s[:-1] + " "
            continue
        out.append(courante + s)
        courante = ""
    if courante.strip():
        out.append(courante.strip())
    return out


def _sources_copy(arguments):
    """Les SOURCES d'une instruction `COPY` (sans le mot `COPY`) : options
    `--…` de tête retirées, forme JSON (`["a", "b", "./"]`) ou forme shell
    (mots séparés par des blancs) — la forme JSON mal écrite se lit en
    forme shell, comme Docker la lit ; la dernière valeur est la
    destination, elle n'en fait pas partie."""
    mots = arguments.split()
    while mots and _OPTION_DOCKER.match(mots[0]):
        mots.pop(0)
    reste = " ".join(mots)
    args = None
    if reste.startswith("["):
        try:
            charge = json.loads(reste)
        except ValueError:
            charge = None
        if isinstance(charge, list) and all(isinstance(a, str) for a in charge):
            args = charge
    if args is None:
        args = mots
    return args[:-1]


def _nomme_la_cle(source):
    """Vrai si la source d'un `COPY` NOMME la clé de la racine : le nom même
    (`.doctrine-licence`, `./.doctrine-licence`), ou sa forme TOLÉRANTE —
    le nom dont des lettres sont écrites en classes d'un seul caractère
    (`.doctrine-licenc[e]`) : un motif qui ne correspond à rien ne fait pas
    échouer un `COPY` qui a d'autres sources, l'image se construit sans la
    clé (l'ETL du worker se déploie, le cockpit déployé dit la licence
    suspendue) et la copie dès qu'elle est versionnée. Un joker qui
    ramasserait la clé parmi d'autres fichiers (`*`, `.doctrine-*`) ne la
    nomme pas."""
    s = source[2:] if source.startswith("./") else source
    if s == FICHIER_CLE:
        return True
    return re.sub(r"\[([^\[\]\\!^*?])\]", r"\1", s) == FICHIER_CLE


def dockerfile_copie_la_cle(dockerfile):
    """Vrai si une instruction `COPY` du Dockerfile `dockerfile` (un chemin)
    nomme la clé de la racine — `.doctrine-licence`, `./.doctrine-licence`,
    ou la forme tolérante `.doctrine-licenc[e]` (`_nomme_la_cle`) — parmi
    ses SOURCES : forme shell ou JSON, options `--…` ignorées, suites de
    ligne recollées, commentaires écartés, `COPY` en majuscules ou non. Ni
    `deploy/.doctrine-licence`, ni `.doctrine-licence.bak`, ni une
    destination, ni un `RUN` qui la lit ne comptent. Un fichier absent ou
    illisible : faux. Jamais d'exception."""
    try:
        texte = Path(dockerfile).read_text(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 — absent, dossier, droits : l'image n'est pas prouvée
        return False
    for ins in _instructions_dockerfile(texte):
        mots = ins.split(None, 1)
        if len(mots) < 2 or mots[0].upper() != "COPY":
            continue
        if any(_nomme_la_cle(a) for a in _sources_copy(mots[1])):
            return True
    return False


# ── le .env : le coffre du poste ────────────────────────────────────────────
#
# Le format est celui d'un shell (`set -a; . ./.env`) et de python-dotenv :
# `NOM=valeur`, `export NOM=valeur`, guillemets simples ou doubles,
# commentaires `#`. On en lit le sous-ensemble utile. On écrit une valeur
# NUE chaque fois qu'elle peut l'être — tous les lecteurs la lisent alors
# pareil, `docker --env-file` compris, qui ne retire pas les guillemets —
# et entre guillemets seulement quand un shell la lirait autrement.

# Un nom qu'on ÉCRIT : des capitales, comme toute variable d'environnement
# du châssis. Borné, parce qu'il finit dans un message et dans un fichier.
# `\Z`, pas `$` : `$` accepte un saut de ligne final, qui écrirait une ligne.
_NOM_ENV = re.compile(r"^[A-Z][A-Z0-9_]{0,63}\Z")
# Une ligne qu'on LIT : tout identifiant de shell (un `.env` écrit à la main
# peut porter des minuscules ; on ne le refuse pas, on ne l'écrit pas).
_LIGNE_ENV = re.compile(r"^\s*(export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")
# Une valeur qui s'écrit sans guillemets : rien qu'un shell interprète
# dans une affectation (ni blanc, ni `$`, ni `#`, ni `~`, ni guillemet).
_VALEUR_NUE = re.compile(r"^[A-Za-z0-9_./:@%+=,?-]*$")


def _fichier_env(root):
    return Path(root if root is not None else racine()) / ENV_FICHIER


def _valeur_env(brut):
    """La valeur d'une ligne, guillemets retirés. Simples : littérale jusqu'au
    guillemet fermant. Doubles : `\\"`, `\\\\`, `\\$` et `\\``` déséchappés, comme
    le ferait un shell. Sans guillemets : coupée à un ` #` (commentaire de
    fin de ligne, comme en shell). Un guillemet jamais fermé : la valeur
    brute — on ne devine pas."""
    s = brut.strip()
    if s[:1] == "'":
        fin = s.find("'", 1)
        return s[1:fin] if fin != -1 else s
    if s[:1] == '"':
        out, i = [], 1
        while i < len(s):
            c = s[i]
            if c == "\\" and i + 1 < len(s) and s[i + 1] in '"\\$`':
                out.append(s[i + 1])
                i += 2
                continue
            if c == '"':
                return "".join(out)
            out.append(c)
            i += 1
        return s
    m = re.search(r"\s#", s)
    return (s[:m.start()] if m else s).strip()


def _format_env(valeur):
    """La valeur telle qu'on l'écrit : nue si aucun lecteur ne peut s'y
    tromper ; entre guillemets simples sinon ; entre guillemets doubles
    échappés si elle porte elle-même un guillemet simple."""
    if _VALEUR_NUE.match(valeur):
        return valeur
    if "'" not in valeur:
        return "'%s'" % valeur
    return '"%s"' % re.sub(r'(["\\$`])', r"\\\1", valeur)


def lire_env(root=None):
    """`{NOM: valeur}` du `.env` de `root` (la racine de l'instance si
    None). Absent, illisible ou difforme : `{}` ou ce qui s'en lit — jamais
    d'exception, un coffre abîmé ne doit pas empêcher le cockpit de
    démarrer. Une ligne vide ou commentée (`#`) est ignorée ; si un nom est
    répété, la dernière ligne gagne (comme en shell)."""
    try:
        texte = _fichier_env(root).read_text(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 — absent, dossier illisible, cwd disparu
        return {}
    out = {}
    for ligne in texte.lstrip("\ufeff").splitlines():
        if not ligne.strip() or ligne.lstrip().startswith("#"):
            continue
        m = _LIGNE_ENV.match(ligne)
        if m:
            out[m.group(2)] = _valeur_env(m.group(3))
    return out


def ecrire_env(root, nom, valeur):
    """Pose `nom=valeur` dans le `.env` de `root` : la ligne existante est
    remplacée (la première ; les suivantes du même nom sont retirées, pour
    qu'il n'y ait qu'une vérité), sinon la ligne est ajoutée ; le reste du
    fichier est gardé tel quel. Écriture ATOMIQUE (fichier temporaire
    voisin puis `os.replace` : un `.env` n'est jamais à moitié écrit) et
    droits 0600 (le fichier n'est lisible que de son propriétaire).

    `ValueError` sur un nom que `_NOM_ENV` refuse (une capitale en tête,
    puis capitales, chiffres et `_`, 64 au plus, et rien après — pas même
    un saut de ligne final) ou sur une valeur qui porte un saut de ligne
    (elle écrirait une seconde variable). Est saut de ligne tout ce que
    `str.splitlines()` coupe — pas seulement `\\n` et `\\r` : aussi `\\x0b`,
    `\\x0c`, `\\x1c`-`\\x1e`, `\\x85`, U+2028 et U+2029, qu'une valeur collée
    depuis un document riche peut porter. C'est ce découpage que `lire_env`
    et cette fonction appliquent au fichier : une telle valeur se relirait
    tronquée, et sa suite deviendrait une ligne à part — peut-être une
    autre variable. Le message d'erreur nomme la variable, JAMAIS la
    valeur — il finit dans une sortie d'outil, donc dans une conversation.
    Rend le chemin écrit."""
    if not isinstance(nom, str) or not _NOM_ENV.match(nom):
        raise ValueError("nom de variable refusé : %r — à faire : des capitales, chiffres "
                         "et _ (64 au plus), une lettre en tête" % (nom,))
    if not isinstance(valeur, str):
        raise ValueError("valeur de %s : une chaîne est attendue" % nom)
    # Encadrée de `x` : une valeur vide reste permise (`"".splitlines() ==
    # []`) et une coupure finale compte (`"a\n".splitlines() == ["a"]`).
    if "\x00" in valeur or len(("x" + valeur + "x").splitlines()) > 1:
        raise ValueError("valeur de %s refusée : elle contient un saut de ligne (ou un octet nul) "
                         "— à faire : une valeur sur une seule ligne" % nom)
    f = _fichier_env(root)
    if f.is_symlink():
        # Un `.env` qui renvoie ailleurs (un coffre hors du dépôt) : on
        # écrit dans le fichier visé, on ne remplace pas le lien.
        f = f.resolve()
    try:
        lignes = f.read_text(encoding="utf-8").lstrip("\ufeff").splitlines()
    except FileNotFoundError:
        lignes = []
    posee, out = False, []
    for ligne in lignes:
        m = _LIGNE_ENV.match(ligne)
        if m and m.group(2) == nom:
            if not posee:
                # `export ` gardé s'il y était : le fichier reste celui du poste.
                out.append("%s%s=%s" % (m.group(1) and "export " or "", nom,
                                        _format_env(valeur)))
                posee = True
            continue
        out.append(ligne)
    if not posee:
        out.append("%s=%s" % (nom, _format_env(valeur)))
    _remplacer_env(f, out)
    return f


def _remplacer_env(f, lignes):
    """Remplace le fichier `f` par `lignes` : un fichier temporaire voisin,
    écrit et synchronisé, puis `os.replace` — un `.env` n'est jamais à
    moitié écrit —, en 0600 avant comme après."""
    fd, tmp = tempfile.mkstemp(prefix=ENV_FICHIER + ".", suffix=".tmp", dir=str(f.parent))
    try:
        # mkstemp crée déjà en 0600 ; le chmod explicite ne dépend d'aucun
        # umask ni d'aucune plateforme.
        os.chmod(tmp, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as h:
            h.write("\n".join(lignes) + "\n")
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


def retirer_env(root, nom):
    """Retire `nom` du `.env` de `root` : chacune de ses lignes (`NOM=…` comme
    `export NOM=…`), le reste du fichier gardé tel quel — commentaires et
    lignes vides compris. Écriture ATOMIQUE et droits 0600, comme
    `ecrire_env` ; un `.env` qui renvoie ailleurs (un lien) est écrit à sa
    cible. Rend True si une ligne est partie, False sinon (fichier absent,
    ou nom absent : rien n'est écrit).

    Poser `""` laisserait `NOM=` — que `charger_env` saute, mais que
    `deploy_core` et `secret liste` liraient encore comme une variable
    déclarée : retirer un profil retire sa ligne. `ValueError` sur un nom
    que `_NOM_ENV` refuse, comme `ecrire_env` ; le message nomme la
    variable, JAMAIS une valeur. L'environnement du processus ne change pas : le serveur du
    poste se relance au changement de `.env` (`recharge_core`)."""
    if not isinstance(nom, str) or not _NOM_ENV.match(nom):
        raise ValueError("nom de variable refusé : %r — à faire : des capitales, chiffres "
                         "et _ (64 au plus), une lettre en tête" % (nom,))
    f = _fichier_env(root)
    if f.is_symlink():
        f = f.resolve()
    try:
        lignes = f.read_text(encoding="utf-8").lstrip("\ufeff").splitlines()
    except FileNotFoundError:
        return False
    garde = []
    for ligne in lignes:
        m = _LIGNE_ENV.match(ligne)
        if m and m.group(2) == nom:
            continue
        garde.append(ligne)
    if len(garde) == len(lignes):
        return False
    _remplacer_env(f, garde)
    return True


# Les NOMS que `charger_env` a posés dans l'environnement de ce processus
# depuis le fichier — jamais les valeurs. Le serveur du poste qui se relance
# seul (`recharge_core.env_enfant`) les retire de l'environnement de chaque
# enfant, quelle que soit leur valeur d'aujourd'hui : une valeur corrigée ou
# vidée dans `.env` depuis le démarrage est relue, l'ancienne ne passe pas.
VENUS_DU_FICHIER = set()


def charger_env(root=None):
    """Porte le `.env` de `root` dans `os.environ`, sans jamais écraser ce
    qui est déjà posé (`setdefault` : l'environnement explicite — le
    worker, un export du shell — gagne toujours sur le fichier). Une entrée
    vide est sautée : elle dit « pas encore posé », pas « vide exprès ».
    Rend la liste des NOMS effectivement posés, jamais les valeurs (et les
    retient dans `VENUS_DU_FICHIER`)."""
    poses = []
    for nom, valeur in lire_env(root).items():
        if valeur == "" or nom in os.environ:
            continue
        os.environ[nom] = valeur
        poses.append(nom)
    VENUS_DU_FICHIER.update(poses)
    return poses
