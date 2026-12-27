"""Les contrôles du harnais. Chaque contrôle rend des constats :

    {"level": "block" | "warning" | "info", "rule": ..., "path": ...,
     "message": ..., "todo": ...}

Un refus doit ENSEIGNER : `message` dit le pourquoi, `todo` le geste correct.
Ce qui BLOQUE est volontairement étroit et sans faux positif plausible : un
secret (la clé de licence de CETTE instance, dans `.doctrine-licence` à la
racine, est le seul jeton toléré, et nulle part ailleurs), un fichier
d'environnement, un module KPI qui ne se parse plus, la clé de licence
retirée ou remplacée par autre chose que la clé de l'instance
(`licence-cle` ; une clé que le commit ne touche pas conseille, même si
elle ne se vérifie pas sur ce poste), une migration qui coupe le service
si on pousse avant elle (`MIGRATIONS_BLOQUANTES`).
Tout le reste conseille. Le contexte (`ctx`) : `root`, `base`, `mode`,
`changed` [(statut, chemin)], `kpi_glob` (le dossier des KPI, lu dans
`.doctrine.json`), `added_lines(chemin)`, `contenu(chemin)` (le texte du
fichier TEL QU'IL EST JUGÉ : l'index en --staged, le commit de tête en CI,
le disque sinon — None s'il ne se lit pas), et, facultatif,
`contenu_base(chemin)` (le texte dans la BASE du jugement ; à défaut, git le
lit à la merge-base de `base`).
"""
import ast
import json
import re
from pathlib import Path

from ..sync import config as _config, licence as _licence, semver as _semver

# ── Les secrets et les fichiers d'environnement ─────────────────────────────
# UN catalogue : le crochet (`check_secrets`, ligne à ligne) et ce qui entre
# par un formulaire du core (`doctrine_core.controler_texte`, le carnet
# d'`installation_core`) jugent avec les mêmes motifs — un motif ajouté ici
# l'est partout, et rien ne se redéclare ailleurs. Le caviardage de ce qui
# s'imprime (`secret.caviarder`) n'est pas un jugement : il masque les mêmes
# jetons par leur forme seule, tronqués compris — `tests/test_secret.py`
# échoue pour un jeton ajouté ici qu'il ne masquerait pas.

# Les jetons que le core émet lui-même, à leur longueur EXACTE : la forme que
# la documentation écrit (`dj1.…`, `dc1.<payload>.<signature>`), un préfixe
# seul, une longueur fausse n'en sont pas.
# - `dc1.` : la licence du control plane — le payload JSON en base64url
#   (`eyJ…`), un point, la signature Ed25519 (64 octets : 86 signes) ;
# - `dj1.` + `token_urlsafe(32)` : 43 signes — la clé d'API, la session de
#   navigateur, le refresh OAuth d'un compte (`comptes_core.emettre_jeton`) ;
# - `dl1.` + `token_urlsafe(24)` : 32 signes — le code d'activation
#   (`comptes_core.emettre_lien`) ;
# - un JWT : trois segments base64url, l'en-tête JSON en tête (`eyJ…`), une
#   signature de 43 signes au moins (HS256, la plus courte) — l'access token
#   de l'OAuth du MCP comme celui de n'importe quel service, et la clé de
#   licence (EdDSA : 86 signes de signature). Ce catalogue ne connaît pas les
#   chemins : une clé de licence collée dans un texte de doctrine, le carnet
#   ou un nom d'outil se refuse comme tout jeton. Sa SEULE place tolérée —
#   `.doctrine-licence` à la racine, la clé vérifiée de cette instance — est
#   une exception de `check_secrets`, et d'aucun autre lecteur du catalogue.
# Chaque motif ne CAPTURE que le préfixe ; le corps se vérifie en regard
# avant, ni précédé ni suivi d'un autre signe base64url. Le marqueur factice
# juge ce qui est capturé : il ne blanchit donc jamais un jeton — le hasard
# du base64 y écrit parfois `xxx`, et un jeton ne se documente pas en entier.
JETONS_DU_CORE = (
    (re.compile(r"(?<![A-Za-z0-9_-])dc1\."
                r"(?=eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]{86}(?![A-Za-z0-9_-]))"),
     "jeton de licence"),
    (re.compile(r"(?<![A-Za-z0-9_-])dj1\.(?=[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-]))"),
     "clé ou jeton de compte"),
    (re.compile(r"(?<![A-Za-z0-9_-])dl1\.(?=[A-Za-z0-9_-]{32}(?![A-Za-z0-9_-]))"),
     "code d'activation"),
    (re.compile(r"(?<![A-Za-z0-9_-])eyJ"
                r"(?=[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]{43})"),
     "jeton JWT"),
)

# Dans l'ordre où un constat se nomme : la forme la plus précise d'abord (un
# jeton derrière `token =` se dit jeton, une URL derrière `password =` URL).
SECRET_PATTERNS = (
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "clé privée"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "clé AWS"),
) + JETONS_DU_CORE + (
    # Les jetons de l'hébergeur du squelette : celui que la personne colle
    # (`dop_v1_…`), l'accès et le renouvellement d'une autorisation accordée
    # dans le navigateur (`doo_v1_…`, `dor_v1_…`, `hebergeur_core`) — la forme
    # que `secret.caviarder` masque.
    (re.compile(r"(?<![A-Za-z0-9_-])do[opr]_v1_[A-Za-z0-9]{16,}"), "jeton de l'hébergeur"),
    # Une URL qui porte un mot de passe, de TOUT schéma (`https`, `sftp`,
    # `redis`, `postgresql+psycopg`…), l'utilisateur éventuellement vide. Le
    # mot de passe s'écrit comme dans une URL valide (RFC 3986) : ni `/`, ni
    # accolade, un `%` suivi de deux chiffres hexadécimaux — un gabarit de
    # code (`%s`, `{mdp}`, `${MDP}`) n'en est pas un ; quatre signes au moins.
    (re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://[^\s:/@'\"]*:"
                r"(?:[^\s/@'\"{}%]|%[0-9a-f]{2}){4,}@"),
     "URL de connexion avec mot de passe"),
    (re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key|token)\b"
                r"\s*[:=]\s*['\"][^'\"]{8,}['\"]"), "identifiant en clair"),
    # `CRM_TOKEN = "…"`, et `"password": "…"` en JSON. Une valeur d'un seul
    # tenant, qui n'est pas elle-même le nom d'une variable ou d'un champ.
    (re.compile(r"(?i)(?:\b|_)(password|passwd|secret|api[_-]?key|token)['\"]?"
                r"\s*[:=]\s*['\"](?![a-z]+(?:_[a-z]+)+['\"])[^'\"\s()\[\]{}]{8,}['\"]"),
     "identifiant en clair"),
)
# Les mots qui désarment le contrôle sur UNE valeur — ce que le motif
# capture. Ils existent pour la documentation et les gabarits — et pour rien
# d'autre. Pour une FIXTURE de test, préfère une forme que le motif ne peut
# pas atteindre (un jeton construit à l'exécution, une valeur de moins de
# huit caractères) : renommer la donnée pour tomber dans cette liste, c'est
# éteindre un contrôle en changeant l'étiquette. Un jeton du core ne se
# blanchit pas du tout (il ne capture que son préfixe) : il se construit à
# l'exécution, ou il n'entre pas.
_FAUX_POSITIFS = re.compile(
    r"(?i)(example|exemple|placeholder|<[^>]+>|xxx+|\*{3,}|changeme|factice)")


def secret_dans(texte):
    """Le nom de la première forme du catalogue (`SECRET_PATTERNS`, dans son
    ordre) dont une occurrence n'est pas marquée factice dans `texte` — ou
    None. Chaque occurrence est jugée : un exemple factice ne couvre pas le
    vrai secret qui le suit. C'est LE jugement des secrets : le crochet
    l'applique à chaque ligne ajoutée, `doctrine_core.controler_texte` au
    texte entier."""
    for rx, nom in SECRET_PATTERNS:
        for m in rx.finditer(texte or ""):
            # Le motif « factice » s'applique à CE QUI EST CAPTURÉ (la
            # valeur, l'URL), pas à la ligne entière : un `<doc>` en
            # commentaire ne blanchit pas un mot de passe à côté.
            if not _FAUX_POSITIFS.search(m.group(0)):
                return nom
    return None


_NOMS_JETONS = frozenset(nom for _, nom in JETONS_DU_CORE)
_TODO_SECRET = ("les secrets vivent dans le .env (git-ignoré) ou les variables du "
                "déploiement, jamais dans le repo. Faux positif ? Marque la valeur comme "
                "factice (« exemple ») et le harnais l'ignorera.")
# Un jeton ne se marque pas factice : le todo ne le propose pas.
_TODO_JETON = ("un jeton du core (clé ou session dj1., code d'activation dl1., licence "
               "dc1., JWT) ne se commite jamais : retire-le ; déjà poussé, tiens-le pour "
               "exposé et fais-le remplacer (révoquer la clé dans « Mon compte › Clés "
               "d'API », créer un nouveau lien, redemander la licence). La seule exception "
               "est la clé de licence de cette instance, dans .doctrine-licence à la racine, "
               "où les moteurs l'écrivent — jamais ailleurs. Une fixture de test le "
               "construit à l'exécution : la marque « exemple » n'excuse pas un jeton.")
# Une ligne de `.doctrine-licence` qui n'est pas LA clé de l'instance.
_TODO_CLE_LICENCE = ("ce fichier ne contient que la clé de licence de CETTE instance (instance_id "
                     "du marqueur), signée par Naolytics, seule sur sa ligne — ni la clé d'une "
                     "autre instance, ni un dc1., ni un autre jeton. Elle ne s'écrit jamais à la "
                     "main : python3 -m core.licence_core recuperer la demande au control plane, "
                     "l'écrit et ajoute instance_id au marqueur (python3 -m core.sync sync fait de "
                     "même et commite) ; ou remets la version du dépôt (git checkout HEAD -- "
                     ".doctrine-licence). Un jeton étranger déjà poussé est à considérer comme "
                     "exposé : préviens Naolytics.")

# La clé de licence vérifiée : la seule valeur en forme de jeton qui entre
# dans le dépôt — à la racine, sous ce nom exact (`sub/.doctrine-licence`
# n'en est pas). Elle est l'identifiant de l'instance auprès du control
# plane et ne sert nulle part ailleurs : les moteurs l'écrivent (l'amorce,
# la synchro, le cockpit du poste, `licence_core recuperer`), elle se
# versionne pour que tout clone de l'instance — et son image déployée — la
# porte.
_FICHIER_CLE = _config.FICHIER_CLE
_RAISON_LIGNE = "le fichier contient autre chose qu'une clé seule sur une ligne"
_RAISON_SANS_INSTANCE = "le marqueur ne nomme pas l'instance (instance_id absent)"


def _cle_de_l_instance(cle, attendue):
    """`(info, None)` si `cle` est EXACTEMENT une clé de licence JWT valable
    pour l'instance `attendue` — signée par Naolytics (`sync.licence`), de
    cette instance, émise avant l'horloge du poste ; EXPIRÉE comprise :
    une période impayée n'empêche pas l'instance de commiter son propre
    code, et la clé ne se retire pas —, sinon `(None, raison)`. Sans
    instance attendue, rien n'est toléré : rien ne dirait que la clé est
    celle de CETTE instance, et la clé d'une autre est l'identifiant d'un
    autre client (l'amorce, la synchro et `recuperer` posent `instance_id`
    avec la clé). Jamais d'exception."""
    if not isinstance(cle, str) or not cle or any(c.isspace() for c in cle):
        return None, _RAISON_LIGNE
    if not attendue:
        return None, _RAISON_SANS_INSTANCE
    return _licence.valable(cle, attendue, formats=_licence.FORMATS_PAR_SOURCE["fichier"])


def _une_ligne(texte):
    """Le texte d'un fichier d'une ligne, sa fin de ligne (`\\n`, ou `\\r\\n`
    d'un poste Windows) retirée — la lecture de `config.lire_cle_fichier`."""
    if texte.endswith("\r\n"):
        return texte[:-2]
    if texte.endswith("\n") or texte.endswith("\r"):
        return texte[:-1]
    return texte


def _instance_jugee(ctx):
    """L'instance que la clé doit nommer : `instance_id` au premier niveau du
    marqueur TEL QU'IL EST JUGÉ (l'index en --staged, le commit de tête en
    CI) — celui qui part avec la clé, pas un marqueur du poste resté hors de
    l'index —, le disque à défaut. None s'il manque ou ne se lit pas."""
    data = None
    lire = ctx.get("contenu")
    if lire is not None:
        try:
            texte = lire(".doctrine-core.json")
            if texte is not None:
                data = json.loads(texte)
                data = data if isinstance(data, dict) else {}
        except Exception:  # noqa: BLE001 — illisible : aucune instance nommée
            data = {}
    if data is None:
        data = _lire_marqueur(ctx["root"]) or {}
    v = data.get("instance_id")
    return v.strip() if isinstance(v, str) and v.strip() else None


def check_secrets(ctx):
    out = []
    attendue = None
    for st, path in ctx["changed"]:
        if st == "D":
            continue
        cle_fichier = path == _FICHIER_CLE
        if cle_fichier and attendue is None:
            attendue = _instance_jugee(ctx) or ""
        for line in ctx["added_lines"](path):
            raison = None
            if cle_fichier:
                info, raison = _cle_de_l_instance(_une_ligne(line), attendue)
                if info is not None:
                    continue             # LA clé de cette instance, à sa place
            nom = secret_dans(line)
            if not nom:
                continue
            # Un constat par ligne au plus ; dans le fichier de la clé, il dit
            # pourquoi la ligne n'est pas LA clé, et le geste propre au fichier.
            message = "un secret semble entrer dans le repo (%s)" % nom
            if cle_fichier:
                message += " — ce n'est pas la clé de licence de cette instance : %s" % raison
                todo = _TODO_CLE_LICENCE
            else:
                todo = _TODO_JETON if nom in _NOMS_JETONS else _TODO_SECRET
            out.append({"level": "block", "rule": "secret", "path": path,
                        "message": message, "todo": todo})
    return out


# ── La clé de licence, jugée sur l'ÉTAT ─────────────────────────────────────
# Le diff ne suffit pas : un renommage (`git mv .doctrine-licence ailleurs`)
# n'y laisse que le NOUVEAU chemin (`gitdiff._parse_name_status`), et une clé
# remplacée par une autre ne s'y lit qu'en ligne ajoutée. La règle compare
# donc ce qui est jugé (l'index, le commit de tête, le disque) à la BASE
# (HEAD, le sommet d'avant la poussée) : un fichier qui y était et n'y est
# plus est un retrait, quel qu'en soit le chemin ; un fichier présent porte
# la clé de l'instance ou rien.

def _contenu_base(ctx, path):
    """Le texte de `path` dans la BASE du jugement — la merge-base de `base`
    et de HEAD : HEAD en --staged, le sommet d'avant la poussée en CI (où
    le commit jugé est celui qui est extrait), le point de départ à la
    main —, ou None (absent, pas de dépôt, git muet : on ne juge pas ce
    qu'on ne lit pas)."""
    lire = ctx.get("contenu_base")
    try:
        if lire is not None:
            return lire(path)
        base = ctx.get("base")
        if not base:
            return None
        from . import gitdiff   # paresseux : le catalogue des secrets se charge sans git
        return gitdiff.content_at(ctx["root"], gitdiff.merge_base(ctx["root"], base), path)
    except Exception:  # noqa: BLE001 — échec OUVERT
        return None


def _contenu_juge(ctx, path):
    """Le texte de `path` tel qu'il est jugé (`contenu`), le disque à défaut ;
    None s'il est absent. Une autre erreur de lecture lève : l'appelant
    échoue ouvert."""
    lire = ctx.get("contenu")
    if lire is not None:
        return lire(path)
    try:
        return (Path(ctx["root"]) / path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


def check_licence_cle(ctx):
    """La clé de licence est versionnée (`.doctrine-licence`) et le core qui
    sert — le cockpit, le MCP, les calculs du déploiement — la lit : la
    retirer, la déplacer ou la remplacer par autre chose que la clé de CETTE
    instance arrête le core déployé au prochain push. Deux refus, sur
    l'état : le fichier était dans la base et n'est plus dans ce qui est
    jugé ; le fichier jugé n'est pas exactement une clé JWT valable de
    l'instance (`_cle_de_l_instance` — expirée comprise) ET il n'est pas
    celui de la base. Le fichier INCHANGÉ qui ne se vérifie pas sur ce
    poste — son horloge en retard sur le `nbf` d'une clé émise ailleurs, un
    `kid` qu'une rotation a retiré, un marqueur sans `instance_id` — n'est
    qu'un avertissement : le commit ne le touche pas, et le harnais ne
    bloque jamais le code du client (ETL, KPI, scripts, que la licence ne
    touche pas) pour un fichier que le commit ne change pas. « Inchangé »
    se juge au texte exact de la base (HEAD en --staged, le sommet d'avant
    la poussée en CI) ; une base qui ne se lit pas ne prouve rien, et le
    fichier se juge alors comme s'il entrait. Muet sans clé ni avant ni
    après ; échoue OUVERT sur une lecture impossible. Le code et les
    données de l'instance ne sont jamais en cause : seul le fichier de la
    clé l'est."""
    try:
        texte = _contenu_juge(ctx, _FICHIER_CLE)
    except Exception:  # noqa: BLE001 — illisible : on ne refuse pas ce qu'on n'a pas lu
        return []
    base = ctx.get("base") or "HEAD"
    if texte is None:
        if _contenu_base(ctx, _FICHIER_CLE) is None:
            return []
        return [{
            "level": "block", "rule": "licence-cle", "path": _FICHIER_CLE,
            "message": "la clé de licence ne se retire pas : %s est dans la base (%s) et n'est "
                       "plus dans ce qui est jugé (supprimé, renommé ou déplacé) — sans elle, le "
                       "cockpit, le MCP et les calculs du core déployé s'arrêtent ; le code et "
                       "les données de l'instance ne sont pas en cause" % (_FICHIER_CLE, base),
            "todo": "remets le fichier tel qu'il était, à la racine et sous ce nom : git "
                    "checkout %s -- %s. La clé est l'identifiant de l'instance auprès du "
                    "control plane : elle se renouvelle (python3 -m core.sync sync), elle ne "
                    "se retire, ne se déplace ni ne se modifie jamais — même à la demande."
                    % (base, _FICHIER_CLE),
        }]
    info, raison = _cle_de_l_instance(_une_ligne(texte), _instance_jugee(ctx))
    if info is not None:
        return []
    # La base ne se lit qu'ici : une clé valable n'a rien à prouver.
    if _contenu_base(ctx, _FICHIER_CLE) == texte:
        return [{
            "level": "warning", "rule": "licence-cle", "path": _FICHIER_CLE,
            "message": "%s n'est pas valable sur cet ordinateur (%s) ; il est inchangé depuis la "
                       "base (%s) — ce commit ne le touche pas, le harnais le dit sans le refuser. "
                       "Là où la clé n'est pas valable, le core arrête le cockpit, le MCP et les "
                       "calculs ; le code et les données de l'instance ne sont pas en cause"
                       % (_FICHIER_CLE, raison, base),
            "todo": "n'écris pas le fichier à la main : python3 -m core.sync sync rapporte la clé "
                    "courante de l'instance, ajoute instance_id au marqueur et commite (python3 -m "
                    "core.licence_core recuperer la demande et l'écrit de même). Si la raison "
                    "tient à l'ordinateur, ou quand Naolytics ne délivre pas de clé, dis-le au "
                    "client tel quel ; ne touche jamais à la clé, à sa vérification ni à "
                    "l'horloge. Le retirer, le déplacer ou y mettre autre chose que la clé de "
                    "l'instance est refusé.",
        }]
    return [{
        "level": "block", "rule": "licence-cle", "path": _FICHIER_CLE,
        "message": "%s ne contient pas la clé de licence de cette instance (%s) : le core déployé "
                   "la refuserait, et le cockpit, le MCP et les calculs s'arrêteraient ; le code "
                   "et les données de l'instance ne sont pas en cause" % (_FICHIER_CLE, raison),
        "todo": _TODO_CLE_LICENCE,
    }]


# Les copies qu'un éditeur laisse à côté du `.env` qu'on vient de compléter
# (`secret ouvrir` l'ouvre dans l'éditeur du poste) : la sauvegarde d'emacs
# ou de vim (`.env~`), le verrou et l'autosauvegarde d'emacs (`.#.env`,
# `#.env#`). Elles portent les mêmes valeurs, et un .gitignore d'instance
# peut ne pas les couvrir.
_COPIES_ENV = {".env~", ".#.env", "#.env#"}


def check_env_files(ctx):
    out = []
    for st, path in ctx["changed"]:
        if st == "D":
            continue
        name = Path(path).name
        if name == ".env" or name in _COPIES_ENV \
                or (name.startswith(".env.") and not name.endswith(".example")):
            out.append({
                "level": "block", "rule": "env-file", "path": path,
                "message": "un fichier d'environnement entre dans le repo",
                "todo": "le .env contient des accès personnels, il ne se partage pas : "
                        "`git rm --cached %s` puis vérifie le .gitignore." % path,
            })
    return out


# ── Un module KPI qui ne se parse plus ──────────────────────────────────────

def check_kpi_syntax(ctx):
    """Un module KPI cassé casse le dashboard de tout le monde : le seul
    contrôle de code qui bloque, et il ne juge que la syntaxe."""
    prefix = (ctx.get("kpi_glob") or "bi/kpis/").rstrip("/") + "/"
    lire = ctx.get("contenu") or (
        lambda p: (Path(ctx["root"]) / p).read_text(encoding="utf-8"))
    out = []
    for st, path in ctx["changed"]:
        if st == "D" or not path.startswith(prefix) or not path.endswith(".py"):
            continue
        try:
            source = lire(path)
            if source is None:
                continue
            compile(source, path, "exec")
        except SyntaxError as e:
            out.append({
                "level": "block", "rule": "kpi-syntax", "path": path,
                "message": "le module ne se parse pas (SyntaxError ligne %s)" % e.lineno,
                "todo": "corrige la syntaxe — un module KPI cassé casse le "
                        "dashboard de tout le monde.",
            })
        except (OSError, ValueError):
            continue
    return out


# ── Un module KPI sans SOURCES ──────────────────────────────────────────────
# La visibilité d'un KPI se déduit des droits SQL du profil sur ce qu'il
# LIT (`visibilite_core`) : un module qui ne déclare pas `SOURCES` n'est
# pas jugeable, et ses cartes se masquent à tout profil qui ne couvre pas
# le badge — les comptes sont la porte de toute instance.
# Un conseil, pas un refus : le commit d'un module en cours d'écriture ne se
# bloque pas, mais ses cartes restent invisibles à ces profils tant qu'il ne
# déclare rien.

_LECTURE_SQL = re.compile(r"\b(?:FROM|JOIN)\s+`?([A-Za-z0-9_$]+)`?\.`?([A-Za-z0-9_$]+)`?", re.I)


def _sources_du_module(source):
    """→ (déclarée, valeur, erreur) : `SOURCES` est-elle affectée au niveau
    du module, avec quelle valeur littérale (None si elle ne se lit pas
    statiquement), et quelle erreur si elle ne se normalise pas."""
    try:
        arbre = ast.parse(source)
    except (SyntaxError, ValueError):
        return True, None, None     # la syntaxe est jugée ailleurs
    for noeud in arbre.body:
        cibles, valeur = [], None
        if isinstance(noeud, ast.Assign):
            cibles, valeur = noeud.targets, noeud.value
        elif isinstance(noeud, ast.AnnAssign):
            cibles, valeur = [noeud.target], noeud.value
        elif isinstance(noeud, ast.AugAssign):
            cibles = [noeud.target]
        if not any(isinstance(c, ast.Name) and c.id == "SOURCES" for c in cibles):
            continue
        try:
            litteral = ast.literal_eval(valeur) if valeur is not None else None
        except (ValueError, TypeError, SyntaxError):
            return True, None, None  # calculée : on ne la juge pas ici
        from .. import visibilite_core
        try:
            if isinstance(litteral, dict):
                valeur = {k: visibilite_core.normaliser(v) for k, v in litteral.items()}
            else:
                valeur = visibilite_core.normaliser(litteral)
        except ValueError as e:
            return True, None, str(e)
        return True, valeur, None
    return False, None, None


def _lectures_sql(source):
    """Les `schema.table` qualifiés que les chaînes du module lisent
    (`FROM`/`JOIN`), en minuscules — ce que SOURCES doit couvrir."""
    try:
        arbre = ast.parse(source)
    except (SyntaxError, ValueError):
        return set()
    out = set()
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.Constant) and isinstance(noeud.value, str):
            for schema, table in _LECTURE_SQL.findall(noeud.value):
                out.add((schema.lower(), table.lower()))
    return out


def _couvert(schema, table, declarees, root):
    """Une lecture `schema.table` est couverte par `schema`, `schema.table`,
    ou `meta:table` quand le schéma est la base méta de l'instance."""
    meta = "etl_meta"
    try:
        from .. import db_core
        meta = db_core.meta_db(root) if root else meta
    except Exception:  # noqa: BLE001
        pass
    for d in declarees:
        if d in (schema, "%s.%s" % (schema, table)):
            return True
        if d.startswith("meta:") and schema == meta.lower() and table.endswith(d[5:]):
            return True
    return False


def check_kpi_sources(ctx):
    prefix = (ctx.get("kpi_glob") or "bi/kpis/").rstrip("/") + "/"
    lire = ctx.get("contenu") or (
        lambda p: (Path(ctx["root"]) / p).read_text(encoding="utf-8"))
    out = []
    for st, path in ctx["changed"]:
        if (st == "D" or not path.startswith(prefix) or not path.endswith(".py")
                or path.rsplit("/", 1)[-1].startswith("_")):
            continue
        try:
            source = lire(path)
        except (OSError, ValueError):
            continue
        if source is None or "KPIS" not in source:
            continue
        from ..visibilite_core import PREFIXE_CALCULEE
        calculees = sorted("%s.%s" % (s, t) for s, t in _lectures_sql(source)
                           if s.startswith("dwh_") and t.startswith(PREFIXE_CALCULEE))
        if calculees:
            out.append({
                "level": "warning", "rule": "kpi-sources", "path": path,
                "message": "ce module lit %s : une table %s… est calculée depuis le cockpit, elle "
                           "peut changer ou être retirée sans passer par le dépôt"
                           % (", ".join(calculees[:6]), PREFIXE_CALCULEE),
                "todo": "lis les tables de l'ETL dont elle vient ; si le calcul est lourd, "
                        "construis-le dans l'ETL, sous un autre préfixe.",
            })
        declaree, valeur, erreur = _sources_du_module(source)
        if not declaree:
            out.append({
                "level": "warning", "rule": "kpi-sources", "path": path,
                "message": "ce module KPI ne déclare pas SOURCES : impossible de savoir quels "
                           "profils ont accès à ses cartes — seul un profil qui lit tout ce que "
                           "lit l'instance les voit",
                "todo": "déclare ce que le module lit — SOURCES = (\"dwh_ventes\", "
                        "\"dwh_clients.commandes\") ou {clé: (...)} — et la visibilité se déduit "
                        "des droits SQL du profil (docs/method/methode.md, § 4).",
            })
            continue
        if erreur:
            out.append({
                "level": "warning", "rule": "kpi-sources", "path": path,
                "message": "SOURCES est illisible (%s) : les KPI de ce module ne seront montrés à "
                           "PERSONNE" % erreur,
                "todo": "une source est « schema », « schema.table » ou « meta:table » ; "
                        "corrige la déclaration (.venv/bin/python -m core.visibilite_core --sans-base).",
            })
            continue
        if valeur is None:
            continue           # calculée : on ne sait pas la lire ici
        declarees = set()
        for v in (valeur.values() if isinstance(valeur, dict) else [valeur]):
            declarees.update(v or ())
        non_couvertes = sorted("%s.%s" % (s, t) for s, t in _lectures_sql(source)
                               if not _couvert(s, t, declarees, ctx.get("root")))
        if non_couvertes:
            out.append({
                "level": "warning", "rule": "kpi-sources", "path": path,
                "message": "ce module lit %s sans le déclarer dans SOURCES"
                           % ", ".join(non_couvertes[:6]),
                "todo": "ajoute ces sources à SOURCES (ou « meta:table » pour la base "
                        "méta) : une lecture non déclarée est montrée sans contrôle des droits.",
            })
    return out


# ── Les fichiers managés par le core ────────────────────────────────────────
# La source de vérité est écrite par la synchro dans `.doctrine-core.json` :
# {"managed": [fichiers], "managed_dirs": [préfixes]}. Le générique ne
# s'édite JAMAIS dans une instance — mais on avertit sans bloquer : la
# vérité mécanique est l'écrasement au prochain sync, le rôle du harnais
# est d'enseigner le geste avant la perte.

def _lire_marqueur(root):
    """Le dict du marqueur, ou None s'il manque ou ne se lit pas."""
    marker = Path(root) / ".doctrine-core.json"
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — absent ou illisible : on n'en juge pas
        return None
    return data if isinstance(data, dict) else None


def check_core_managed(ctx):
    data = _lire_marqueur(ctx["root"])
    if data is None:
        return []
    fichiers = set(data.get("managed") or [])
    prefixes = tuple(p.rstrip("/") + "/" for p in data.get("managed_dirs") or [])
    version = data.get("core_version", "?")
    touches = [path for st, path in ctx["changed"]
               if path in fichiers or path.startswith(prefixes)]
    if not touches:
        return []
    # La descente légitime : la synchro réécrit toujours `.doctrine-core.json`
    # dans le même mouvement — un diff qui le porte est une mise à jour du
    # core, pas une dérive. Une seule ligne d'info au lieu de N alertes.
    if any(path == ".doctrine-core.json" for st, path in ctx["changed"]):
        return [{
            "level": "info", "rule": "core-managed", "path": ".doctrine-core.json",
            "message": "descente de core détectée (version %s) : %d fichier(s) "
                       "managé(s) mis à jour avec le marqueur" % (version, len(touches)),
            "todo": "exécute les sections Migration affichées par la synchro, "
                    "puis python3 -m core.sync migrated.",
        }]
    return [{
        "level": "warning", "rule": "core-managed", "path": path,
        "message": "ce fichier appartient au core (managed, version %s) "
                   "— ta modification sera ÉCRASÉE à la prochaine synchro" % version,
        "todo": "le générique ne s'édite jamais dans une instance : propose "
                "l'amélioration au core, avec le oui de la personne (python3 -m "
                "core.remontee --nature demande) ; ce qui est propre à cette instance "
                "va dans ses propres fichiers.",
    } for path in touches]


# ── Les couleurs en dur ──────────────────────────────────────────────────────

COULEUR_RE = re.compile(r"(?<![\w&#])#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})\b"
                        r"|\brgba?\(|\bhsla?\(")

# Le front managé ne vit pas au même endroit des deux côtés du miroir :
# `web/` et `core/web/` DANS une instance, `core/chassis/web/` dans le dépôt
# du core. Ne filtrer que sur le premier laisserait le front du CHÂSSIS —
# celui qui redescend dans TOUTES les instances — hors du contrôle.
_FRONTS = ("web/", "core/web/", "core/chassis/web/")


def check_couleurs_en_dur(ctx):
    """Une couleur ne s'écrit qu'en jeton : jetons()/serie(i) en JS,
    var(--…) en CSS, les valeurs dans web/instance.css seulement."""
    out = []
    for st, path in ctx["changed"]:
        if (st == "D" or not path.startswith(_FRONTS) or path.endswith("instance.css")
                or not path.endswith((".js", ".css", ".html"))):
            continue
        try:
            lignes = ctx["added_lines"](path)
        except Exception:  # noqa: BLE001
            continue
        touches = [l for l in lignes
                   if COULEUR_RE.search(l) and not l.lstrip().startswith(("//", "/*", "*"))]
        if touches:
            out.append({
                "level": "warning", "rule": "couleur-en-dur", "path": path,
                "message": "%d ligne(s) ajoutée(s) contiennent une couleur en dur (ex. %s)"
                           % (len(touches), touches[0].strip()[:60]),
                "todo": "une couleur ne s'écrit qu'en jeton : jetons()/serie(i) en JS, var(--…) en "
                        "CSS ; les valeurs sont dans web/instance.css seulement "
                        "(docs/method/methode.md, « le front »).",
            })
    return out


# ── Le marqueur et les versions du core ──────────────────────────────────────
# Les deux contrôles qui suivent lisent `.doctrine-core.json` (écrit par la
# synchro) : toute clé absente se lit comme « inconnue », un marqueur
# illisible n'est pas un constat. La règle 0.x — un changement de mineure
# est une majeure — est celle de la synchro (`semver.is_major_bump`).

_VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)(?:\.(\d+))?(?:[-+].*)?$")
# Les statuts du bloc `licence` du marqueur sous lesquels le core cesse de
# servir (`sync.licence.BLOQUANTS`), et `lapsed`, qu'un marqueur peut encore
# porter et qui se lit `expired`.
_LICENCE_SUSPENDUE = tuple(_licence.BLOQUANTS) + ("lapsed",)
_ENTREE_CHANGELOG = re.compile(r"^##\s+v?(\d+\.\d+(?:\.\d+)?)\b")


def _version(text):
    """`"0.31.0"` → `(0, 31, 0)` ; None si ce n'est pas une version."""
    m = _VERSION_RE.match(str(text or "").strip())
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))


def _versions_avec_migration(changelog):
    """Les versions du CHANGELOG-core qui portent une section
    `### Migration` non vide — la même lecture que la synchro, sans
    l'importer. Fichier absent ou illisible : liste vide."""
    try:
        lignes = Path(changelog).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out, version, dedans, corps = [], None, False, []

    def clore():
        if version and "".join(corps).strip() and version not in out:
            out.append(version)

    for l in lignes:
        m = _ENTREE_CHANGELOG.match(l)
        if m:
            clore()
            version, dedans, corps = m.group(1), False, []
            continue
        if l.startswith("### "):
            if dedans:
                clore()
                corps = []
            dedans = l.lower().startswith("### migration")
            continue
        if dedans:
            corps.append(l)
    clore()
    return out


def _quand_licence(licence):
    """La date que dit le bloc `licence` : la fin de la période payée et
    l'instant d'arrêt (le jour seul), ce que le bloc en porte."""
    fin = licence.get("expires") if isinstance(licence.get("expires"), str) else None
    arret = licence.get("arret") if isinstance(licence.get("arret"), str) else None
    if fin and arret:
        return "fin de période %s, arrêt le %s" % (fin, arret[:10])
    if fin:
        return "fin de période %s" % fin
    return "date inconnue"


def _rappel_abonnement(licence):
    """`[constat]` quand l'abonnement de l'instance est à rappeler — l'essai
    terminé sans abonnement, un prélèvement en échec
    (`sync/licence.rappel_abonnement`, sur le bloc `licence` du marqueur) —,
    `[]` sinon. Une INFORMATION, à chaque commit : rien ne s'arrête, l'agent
    propose seulement. Le bloc date de la dernière synchro : le geste dit
    comment le relire."""
    try:
        r = _licence.rappel_abonnement(_licence.etat_abonnement(licence.get("abonnement")))
    except Exception:  # noqa: BLE001 — un rappel qui ne se calcule pas se tait
        return []
    if r is None:
        return []
    return [{
        "level": "info", "rule": "abonnement", "path": ".doctrine-core.json",
        "message": "Abonnement : %s" % r["message"],
        "todo": "%s. S'il vient de l'être, python3 -m core.sync sync relit la clé de "
                "l'instance." % r["todo"],
    }]


def check_core_outdated(ctx):
    """La licence arrête le core qui SERT — le cockpit, le MCP, les calculs
    planifiés —, jamais le code ni les données de l'instance : sans clé
    valable (expirée, révoquée, absente ou étrangère), le harnais le DIT,
    au niveau d'un avertissement. Il ne refuse pas le commit : refuser
    bloquerait l'ETL, les KPI et les scripts du client, que la licence ne
    touche pas. Le statut est celui du bloc `licence` du marqueur (le
    dernier contrôle de la synchro) ; un `lapsed` se lit `expired`. Et une
    majeure disponible porte des coutures que l'agent fait. Sous une licence
    qui sert, l'abonnement à rappeler se dit en plus (règle `abonnement`,
    `_rappel_abonnement`) : une information, jamais un refus."""
    data = _lire_marqueur(ctx["root"])
    if data is None:
        return []
    licence = data.get("licence") if isinstance(data.get("licence"), dict) else {}
    installee = data.get("core_version")
    derniere = (data.get("core_latest") or {}).get("version")
    status = licence.get("status")
    ti, tc = _version(installee), _version(derniere)
    if status in _LICENCE_SUSPENDUE:
        statut = "expired" if status == "lapsed" else status
        version = "core %s installé" % (installee or "inconnu")
        if ti and tc and tc > ti:
            version += ", core %s disponible" % derniere
        return [{
            "level": "warning", "rule": "core-outdated", "path": ".doctrine-core.json",
            "message": "Licence suspendue : licence %s (%s) — %s ; sans clé valable, le core "
                       "arrête le cockpit, le MCP et les calculs ; le code de l'instance (ETL, "
                       "KPI, scripts) et ses données ne s'arrêtent pas"
                       % (statut, _quand_licence(licence), version),
            "todo": "la clé revient par la synchro : python3 -m core.sync sync demande la clé "
                    "courante de l'instance au control plane et la commite ; si elle ne revient "
                    "pas, un superadmin colle la nouvelle clé reçue de Naolytics dans le cockpit "
                    "(l'écran de la licence, ou Administration › Licence). Dis-le au client tel "
                    "quel ; ne touche jamais à la clé, à sa vérification ni à l'horloge. Ses "
                    "données, ses fichiers et sa doctrine restent lisibles et exportables.",
        }]
    rappel = _rappel_abonnement(licence)
    # Seul le NUMÉRO dit ici une majeure : le core installé ne connaît que
    # les versions qu'il porte, pas les coutures d'une version à venir. Une
    # migration coupante sous un numéro de correctif se tient
    # après la descente, par le refus `migration-pending`
    # (`MIGRATIONS_BLOQUANTES`).
    if ti and tc and _semver.is_major_bump(ti, tc):
        nature = "une MAJEURE au sens du core (en 0.x, un changement de mineure)"
        return [{
            "level": "info", "rule": "core-outdated", "path": ".doctrine-core.json",
            "message": "core %s disponible, installé %s — %s : elle demande des adaptations dans "
                       "l'instance, et c'est l'agent qui les fait, avant de pousser"
                       % (derniere, installee, nature),
            "todo": "sur main : python3 -m core.sync sync (elle descend et affiche ses sections "
                    "« Migration », aussi dans docs/method/CHANGELOG-core.md), exécute-les, puis "
                    "python3 -m core.sync migrated — puis pousse.",
        }] + rappel
    return rappel


# Les migrations qu'AUCUN commit ne doit précéder : leur oubli coupe le
# service au prochain déploiement, et rien d'autre ne le rattrape. Tant
# qu'une d'elles n'est pas confirmée (`core.sync migrated`, qui MESURE ce
# qu'elle exige), le crochet refuse — pour les instances que dit son
# prédicat (`concerne(root)`), avec SA raison et SON geste :
# - la 0.49.4 fait des comptes la seule porte du cockpit et du MCP : pousser
#   avant que le premier compte existe (sur le poste) laisse le déploiement
#   sans personne pour entrer — une instance qui a une base méta
#   (`conn_factory`), hors démonstration (`config.base_meta_declaree`, le
#   prédicat que partage `migrated`) ;
# - la 0.50.0 versionne la clé de licence que le core déployé vérifie
#   avant de servir : pousser avant que `.doctrine-licence` existe, suivi et
#   copié dans l'image arrête le cockpit et le MCP déployés — TOUTE instance,
#   démonstration et instance sans base méta comprises (le juge n'a aucun
#   interrupteur, la démonstration est jugée comme les autres).
def _toute_instance(root):
    """Le prédicat d'une migration qui concerne toutes les instances."""
    return True


_A_FAIRE_COMPTES = (
    "exécute la section Migration 0.49.4 (docs/method/CHANGELOG-core.md) : le client crée le "
    "premier compte sur son ordinateur (le cockpit local, lancé comme l'instance le lance — "
    ".venv/bin/python -m bi.server pour le squelette, venv/bin/uvicorn bi.server:app --port <port> "
    "pour une instance plus ancienne —, « Créer le premier compte », proposé seulement quand la "
    "base n'a aucun compte ; des comptes déjà là, mais aucun superadmin qui puisse se connecter : "
    "au terminal du client, .venv/bin/python -m core.comptes_core lien --email <email>, lien suivi "
    "dans le cockpit local, ou superadmin --email <un compte qui se connecte> — migrated le dit), "
    "puis un compte pour chaque personne qui se connectait par la Basic ou un badge MCP ; puis "
    "python3 -m core.sync migrated, qui vérifie qu'un superadmin peut se connecter, et seulement "
    "alors commit et push.")
_A_FAIRE_CLE = (
    "exécute la section Migration 0.50.0 (docs/method/CHANGELOG-core.md) AVANT de pousser : "
    "python3 -m core.sync sync une seconde fois — le moteur 0.50.0 demande la clé de cette "
    "instance au control plane, l'écrit dans .doctrine-licence et la commite lui-même (ou "
    "python3 -m core.licence_core recuperer, puis git add .doctrine-licence "
    ".doctrine-core.json) ; deploy/Dockerfile copie la clé (.doctrine-licenc[e] ajouté aux "
    "sources de la ligne COPY du marqueur, comme le squelette — un motif : sans clé, l'image "
    "se construit encore —, ou une ligne COPY .doctrine-licence ./ sous elle, une fois le "
    "fichier présent) ; puis python3 -m core.sync migrated, qui vérifie la clé, et "
    "seulement alors commit et push. Sans clé délivrée par Naolytics, migrated --sans-cle "
    "confirme quand même et le dit au client : le cockpit et le MCP déployés resteront "
    "arrêtés.")

MIGRATIONS_BLOQUANTES = {
    (0, 49, 4): {
        "raison": "il faut désormais un compte pour ouvrir le cockpit et le MCP : pousser avant "
                  "que le premier compte existe coupe tout accès au déploiement",
        "a_faire": _A_FAIRE_COMPTES,
        "concerne": _config.base_meta_declaree,
    },
    (0, 50, 0): {
        "raison": "la clé de licence est désormais versionnée et lue par le cockpit déployé : "
                  "pousser la 0.50.0 sans elle arrête le cockpit et le MCP déployés",
        "a_faire": _A_FAIRE_CLE,
        "concerne": _toute_instance,
    },
}


def _bloque(t, root):
    """Vrai si la migration `t` est de `MIGRATIONS_BLOQUANTES` et concerne
    l'instance `root` (son prédicat) ; un prédicat qui casse ne bloque pas
    (échec OUVERT)."""
    m = MIGRATIONS_BLOQUANTES.get(t)
    if m is None:
        return False
    try:
        return bool(m["concerne"](root))
    except Exception:  # noqa: BLE001
        return False


def check_migration_pending(ctx):
    """Une descente qui change la version sans que l'agent ait exécuté les
    sections « Migration » laisse l'instance à moitié cousue — et rien ne
    le dit. Deux signaux : une descente RETENUE (`sync.held`) et des
    migrations lues dans le CHANGELOG-core entre le plancher confirmé
    (`migrations_done`) et la version installée. Une migration de
    `MIGRATIONS_BLOQUANTES` en attente REFUSE le commit des instances que
    dit son prédicat (`concerne`) — la plus ancienne d'abord, avec sa
    raison et son geste."""
    data = _lire_marqueur(ctx["root"])
    if data is None:
        return []
    held = (data.get("sync") or {}).get("held")
    if held:
        held = held if isinstance(held, dict) else {}
        return [{
            "level": "info", "rule": "migration-pending", "path": ".doctrine-core.json",
            "message": "descente du core retenue : version %s — %s%s"
                       % (held.get("version") or "?",
                          held.get("reason") or "raison non précisée",
                          " (depuis %s)" % held["since"] if held.get("since") else ""),
            "todo": "règle la cause ci-dessus (modifs locales à committer ou à "
                    "écarter, dérive de calibration à comprendre) puis "
                    "python3 -m core.sync sync — ses sections « Migration » "
                    "(docs/method/CHANGELOG-core.md) sont à exécuter avant de "
                    "pousser, puis python3 -m core.sync migrated.",
        }]
    installee = _version(data.get("core_version"))
    if installee is None:
        return []
    faites = [t for t in (_version(v) for v in data.get("migrations_done") or []) if t]
    plancher = max(faites) if faites else (0, 0, 0)
    changelog = Path(ctx["root"]) / "docs" / "method" / "CHANGELOG-core.md"
    en_attente = sorted(
        (t, v) for v in _versions_avec_migration(changelog)
        for t in [_version(v)] if t and plancher < t <= installee)
    if not en_attente:
        return []
    noms = [v for _, v in en_attente]
    bloquantes = [(t, v) for t, v in en_attente if _bloque(t, ctx["root"])]
    if bloquantes:
        t, v = bloquantes[0]
        m = MIGRATIONS_BLOQUANTES[t]
        return [{
            "level": "block", "rule": "migration-pending",
            "path": "docs/method/CHANGELOG-core.md",
            "message": "migration %s non confirmée — %s" % (v, m["raison"]),
            "todo": m["a_faire"],
        }]
    return [{
        "level": "warning", "rule": "migration-pending",
        "path": "docs/method/CHANGELOG-core.md",
        "message": "migrations du core non confirmées : %s — la version %s est installée, mais "
                   "rien ne dit que ses adaptations ont été faites dans l'instance"
                   % (", ".join(noms), data.get("core_version")),
        "todo": "exécute les sections Migration du CHANGELOG-core pour ces "
                "versions, puis python3 -m core.sync migrated (sans argument : "
                "tout est confirmé jusqu'à la version installée).",
    }]


# ── L'orchestration ─────────────────────────────────────────────────────────

BUILTINS = (check_env_files, check_secrets, check_licence_cle, check_kpi_syntax,
            check_kpi_sources, check_core_managed, check_couleurs_en_dur, check_core_outdated,
            check_migration_pending)


def run_all(ctx):
    findings = []
    for fn in BUILTINS:
        findings.extend(fn(ctx))
    return findings
