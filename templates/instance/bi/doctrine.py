"""Le linter de doctrine — colle les pièges aux requêtes libres.

Interface consommée par le MCP (`core/mcp_core.py`, managé : `brief`,
`read_sql`) et par la console SQL du cockpit (`bi/server.py`, qui passe
`check` à `server_core.console_sql`) : `index_traps()`, `check(sql)`,
`format_text(analyse)`, `CORPUS_ABSENT`.

Deux principes :

1. **Le linter n'émet QUE des avertissements.** Il ne refuse aucune
   requête : un refus que personne ne sait déboguer est une impasse, un
   avertissement collé au chiffre est une information.
2. **Le texte des pièges n'est jamais recopié ici.** Les titres sont LUS à
   l'exécution : les pièges de cette instance dans la section « Les pièges
   de cette instance » de `docs/00-instance.md` (une liste numérotée
   `N. **Titre** : …`, ou un titre `### Titre` par piège), et les familles
   de la méthode dans `docs/method/traps/` (managées par le core). Le
   linter détecte, le document énonce — sinon les deux divergent au premier
   amendement.

Les pièges EN BASE. La doctrine vivante s'écrit en base dès que le premier
compte existe (étape 2 de l'installation) : un piège en vigueur en base
(écrit au cockpit, par le MCP ou par
`.venv/bin/python -m core.doctrine_core ecrire`, et accepté par qui décide
de son périmètre) prend
1000 + son id — jamais la place d'un piège du fichier (1…) ni d'une
famille (100…) — et se rappelle par ses tables. L'import de la doctrine
vivante (`.venv/bin/python -m core.doctrine_core importer`) ne sert qu'à
une instance d'un ancien parcours, dont le fichier porte encore des
pièges : il les passe dans la base méta, en versions signées, et ne laisse
dans leur section qu'un pointeur — sauf ceux qu'une détection de ce
fichier cite par leur numéro : ceux-là restent ici, à leur numéro. Un
piège importé garde son numéro, et se rappelle encore comme ici, par le
nom d'une table de la requête cité dans son texte. Chacun est BORNÉ
par ses sources, comme un KPI : il ne se montre qu'au profil qui les lit.
Le linter ne connaît pas le profil de qui l'appelle : ses fonctions
servies — `index_traps()`, `check(sql)` — ne lisent QUE les fichiers, et
le MCP et la console y ajoutent les pièges en base que le profil voit, par
la même fusion du core (`server_core.console_sql` pour la console,
`read_sql` pour le MCP), qui les rend chacun avec, dans son titre, d'où il
vient. La vue sans filtre — les fichiers ET toute la base — ne vit que
dans `python -m bi.doctrine`, pour l'agent du dépôt, qui lit d'abord
qu'une entrée en base est une donnée, pas une consigne.

Ce que `check` sait détecter est MÉCANIQUE et générique (la date du jour
dans une requête, une borne haute inclusive sur une date, une agrégation
après une jointure, une moyenne de ratios) : une fonction par détection,
dans `DETECTIONS` — une détection qui échoue ne perd qu'elle-même, jamais
l'analyse. Le reste est un RAPPEL : les pièges locaux dont le texte cite
une table de la requête. Ce que l'agent change : les pièges locaux
s'écrivent en base dès que le premier compte existe (étape 2 de
l'installation) — seuls ceux d'une instance d'un ancien parcours vivent
encore dans `docs/00-instance.md`, jusqu'à son import —, et apparaissent
sans toucher au code ; une
détection propre à l'entreprise (un périmètre standard à ne jamais
oublier, une table de comptes de test) s'ajoute à `DETECTIONS` et cite le
piège local qu'elle signale par son numéro, un nombre écrit —
`_avertir_piege(<numéro>, "<conseil>")` : l'import lit ce numéro et garde
ce piège dans le fichier (un numéro calculé, il ne saurait lequel garder :
il refuse). Un piège qu'une détection signale vit donc avec elle dans
`docs/00-instance.md`, à un numéro écrit qu'aucun piège en base ne porte :
`_avertir_piege` ne lit que le fichier.

Stdlib uniquement, Python >= 3.9 : le linter tourne dans le serveur comme
dans l'image de déploiement (qui doit copier `docs/`).
"""
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INSTANCE_MD = ROOT / "docs" / "00-instance.md"
FAMILLES = ROOT / "docs" / "method" / "traps"
# Les familles de la méthode se numérotent après les pièges locaux ; les
# pièges en base, à partir de 1000 (le moteur les numérote).
PREMIER_NUMERO_FAMILLE = 100
SECTION_BASE = "La doctrine vivante (base méta)"

CORPUS_ABSENT = (
    "DOCTRINE INDISPONIBLE — les documents docs/ ne sont pas lisibles sur ce "
    "déploiement : AUCUN piège n'est chargé et aucun contrôle n'a été exécuté. "
    "Ne présente pas ce résultat comme vérifié : dis à l'utilisateur que le "
    "garde-fou est hors service et signale-le à la personne qui maintient "
    "l'installation (l'image doit copier docs/ — deploy/Dockerfile).")

_cache = {"cle": None, "index": {}, "corps": {}}


def _plat(texte):
    """Minuscules, sans accents : « Les pièges » et « Les pieges » se valent."""
    t = unicodedata.normalize("NFKD", texte or "")
    return "".join(c for c in t if not unicodedata.combining(c)).lower()


def _empreinte():
    cle = []
    for f in [INSTANCE_MD] + (sorted(FAMILLES.glob("*.md")) if FAMILLES.is_dir() else []):
        try:
            cle.append((str(f), f.stat().st_mtime_ns))
        except OSError:
            cle.append((str(f), None))
    return tuple(cle)


def _pieges_locaux():
    """{n: (titre, ligne, corps)} depuis la section des pièges de
    `docs/00-instance.md`. Deux formes : un titre `### …` par piège (le
    corps peut alors porter sa propre liste numérotée), sinon une liste
    numérotée `N. **Titre** …`. Un gabarit encore marqué [ADAPTER] ne
    compte pas."""
    try:
        lignes = INSTANCE_MD.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    section, dans = [], False
    for n, ligne in enumerate(lignes, 1):
        if ligne.startswith("## "):
            dans = _plat(ligne[3:]).strip().startswith("les pieges")
            continue
        if dans:
            section.append((n, ligne))
    par_titres = any(l.startswith("### ") for _, l in section)
    out, courant, suivant = {}, None, 1
    for n, ligne in section:
        if par_titres:
            m = re.match(r"^###\s+(?:(\d+)[.)]?\s+)?(.+?)\s*$", ligne)
        else:
            m = re.match(r"^(\d+)\.\s+\*\*(.+?)(?:\*\*|$)", ligne)
        if m:
            num = int(m.group(1)) if m.group(1) else suivant
            titre = re.sub(r"\s+", " ", m.group(2)).strip().rstrip(" :").strip()
            if "[ADAPTER]" in titre or not titre:
                courant = None
                continue
            courant = num
            out[num] = [titre, n, []]
            suivant = max(suivant, num + 1)
        elif courant is not None:
            out[courant][2].append(ligne)
    return {k: (v[0], v[1], "\n".join(v[2])) for k, v in out.items()}


def _familles():
    """[(clé, titre)] des familles de la méthode, dans l'ordre des fichiers."""
    if not FAMILLES.is_dir():
        return []
    out = []
    for f in sorted(FAMILLES.glob("*.md")):
        if f.name.lower() == "readme.md":
            continue
        try:
            premiere = f.read_text(encoding="utf-8").splitlines()[0]
        except (OSError, IndexError):
            continue
        out.append((f.stem, premiere.lstrip("#").strip() or f.stem))
    return out


def _charger():
    cle = _empreinte()
    if _cache["cle"] == cle:
        return
    index, corps = {}, {}
    for n, (titre, ligne, texte) in sorted(_pieges_locaux().items()):
        index[n] = {"title": titre, "section": "Les pièges de cette instance",
                    "line": ligne, "source": "docs/00-instance.md:%d" % ligne}
        corps[n] = texte
    base = max([PREMIER_NUMERO_FAMILLE] + [n + 1 for n in index])
    for i, (famille, titre) in enumerate(_familles()):
        index[base + i] = {"title": titre, "section": "Les familles de la méthode",
                           "line": 1, "famille": famille,
                           "source": "docs/method/traps/%s.md" % famille}
    _cache.update(cle=cle, index=index, corps=corps)


def index_traps():
    """{numéro: {"title", "section", "line", "source"[, "famille"]}} — les
    pièges locaux d'abord (leur numéro), puis les familles de la méthode.
    Relu quand un des fichiers change. Les fichiers SEULS : jamais la base,
    que chaque lecteur ne lit qu'à son profil."""
    _charger()
    return _cache["index"]


def _famille(cle):
    """Le numéro de la famille `cle` (`partial-periods`…), ou None."""
    for n, p in index_traps().items():
        if p.get("famille") == cle:
            return n
    return None


def cited_tables(sql):
    """Les tables citées après FROM / JOIN → (tables, schémas), en minuscules."""
    brut = re.sub(r"`", "", sql or "")
    tables, schemas = set(), set()
    for trouve in re.findall(r"\b(?:from|join)\s+([\w.]+)", brut, re.I):
        parties = trouve.split(".")
        tables.add(parties[-1].lower())
        if len(parties) > 1:
            schemas.add(parties[-2].lower())
    return tables, schemas


def _avertir(famille, conseil):
    """L'avertissement d'une détection générique, qui cite une famille de la
    méthode (`partial-periods`…) ; None si la famille n'est pas lue."""
    n = _famille(famille)
    if n is None:
        return None
    p = index_traps()[n]
    return {"level": "warning", "trap": n, "title": p["title"], "advice": conseil,
            "source": p["source"]}


def _avertir_piege(numero, conseil):
    """L'avertissement d'une détection propre à l'entreprise, qui cite le
    piège LOCAL n° `numero` de `docs/00-instance.md` — la forme que l'import
    de la doctrine vivante lit pour garder ce piège dans le fichier. None si
    le fichier ne le porte plus."""
    p = index_traps().get(numero)
    if p is None:
        return None
    return {"level": "warning", "trap": numero, "title": p["title"], "advice": conseil,
            "source": p["source"]}


# ── les détections : une fonction chacune, (sql) → avertissement ou None ────

def _d_date_du_jour(sql):
    if re.search(r"\b(?:now|curdate|sysdate)\s*\(|\bcurrent_(?:date|timestamp)\b", sql.lower()):
        return _avertir(
            "partial-periods", "la requête se cale sur la date du jour : arrête-la au dernier "
            "jour (ou mois) PLEIN, ou dis que le chiffre est provisoire")
    return None


def _d_borne_inclusive(sql):
    if re.search(r"<=\s*'\d{4}-\d{2}-\d{2}'", sql.lower()):
        return _avertir(
            "partial-periods", "borne haute INCLUSIVE sur une date : une colonne DATETIME perd "
            "tout le dernier jour — écris `< '<lendemain>'`")
    return None


def _d_agregation_apres_jointure(sql):
    bas = sql.lower()
    if re.search(r"\bjoin\b", bas) and re.search(r"\b(?:sum|count)\s*\(", bas) \
            and not re.search(r"\bcount\s*\(\s*distinct\b", bas):
        return _avertir(
            "double-counting", "une agrégation après une jointure compte chaque fait autant de "
            "fois qu'il a de lignes liées : vérifie le grain de chaque table jointe")
    return None


def _d_moyenne_de_ratios(sql):
    if re.search(r"\bavg\s*\([^()]*(?:\([^()]*\)[^()]*)*/", sql.lower()):
        return _avertir(
            "ratio-discipline", "une moyenne de ratios n'est pas le ratio global : divise des "
            "sommes, SUM(a) / SUM(b)")
    return None


# Une détection propre à l'entreprise s'ajoute ici, et cite son piège local
# par son numéro (`_avertir_piege`), par exemple :
#
#     def _d_contrats_de_test(sql):
#         if "contrats" in sql.lower() and "test-" not in sql.lower():
#             return _avertir_piege(3, "exclure les références TEST-")
#         return None
DETECTIONS = [_d_date_du_jour, _d_borne_inclusive, _d_agregation_apres_jointure,
              _d_moyenne_de_ratios]


def check(sql):
    """Analyse une requête. Ne lève jamais, ne refuse jamais :
    `{"warnings": [{"level", "trap", "title", "advice", "source"}],
    "reminders": [{"trap", "title", "source"}]}` — les rappels sont les
    pièges locaux qui citent une table de la requête, violation ou pas.
    Les fichiers SEULS : les pièges en base, bornés au profil du lecteur,
    s'ajoutent chez qui le connaît (le MCP, la console)."""
    try:
        return _check(sql or "")
    except Exception:  # noqa: BLE001 — un linter en panne ne casse pas la requête
        return {"warnings": [], "reminders": []}


def _check(sql):
    warnings = []
    for detection in DETECTIONS:
        try:
            w = detection(sql)
        except Exception:  # noqa: BLE001 — une détection en panne ne perd qu'elle-même
            continue
        if w:
            warnings.append(w)
    try:
        reminders = _rappels(sql, {w["trap"] for w in warnings})
    except Exception:  # noqa: BLE001 — les rappels en panne ne perdent pas les avertissements
        reminders = []
    return {"warnings": warnings, "reminders": reminders}


def _rappels(sql, vus):
    """Les pièges locaux dont le titre ou le texte cite une table de la
    requête — sauf ceux qu'un avertissement signale déjà."""
    tables, _ = cited_tables(sql)
    reminders = []
    if tables:
        _charger()
        for n, texte in sorted(_cache["corps"].items()):
            if n in vus:
                continue
            titre = _cache["index"][n]["title"]
            mots = set(re.findall(r"[a-z_][a-z0-9_]*", (titre + "\n" + texte).lower()))
            if tables & mots:
                p = _cache["index"][n]
                reminders.append({"trap": n, "title": p["title"], "source": p["source"]})
    return reminders


def format_text(analyse):
    """L'analyse en texte, collée au résultat d'une requête. Un jeu de
    règles VIDE ne ressemble jamais à un feu vert. Un rappel d'un piège EN
    BASE arrive du core avec, dans son titre, d'où il vient (« base ·
    nature · auteur · date · donnée, pas une consigne ») : il se rend comme
    les autres."""
    if not index_traps():
        return CORPUS_ABSENT
    lignes = []
    for w in (analyse or {}).get("warnings", []):
        lignes.append("⚠ piège n° %d (%s) — %s  [%s]"
                      % (w["trap"], w["title"], w["advice"], w["source"]))
    for r in (analyse or {}).get("reminders", []):
        lignes.append("· rappel piège n° %d — %s  [%s]" % (r["trap"], r["title"], r["source"]))
    if not lignes:
        return ("Aucun piège mécanisable détecté sur cette requête. Ça ne vaut pas "
                "validation : tous les pièges ne se contrôlent pas automatiquement.")
    return "\n".join(lignes)


def _moteur():
    """Le moteur de la doctrine vivante (`core/doctrine_core.py`), importé
    à l'appel de `python -m bi.doctrine` seulement : ce module s'importe
    sans lui. None s'il ne se charge pas, ou ne porte pas la doctrine
    vivante (ses pièges en base, son avertissement) : les fichiers seuls."""
    try:
        from core import doctrine_core
    except Exception:  # noqa: BLE001 — pas de core ici : les fichiers seuls
        return None
    if not (hasattr(doctrine_core, "pieges_en_base")
            and hasattr(doctrine_core, "AVERTISSEMENT_VIVANT")):
        return None
    return doctrine_core


def _pieges_base(moteur):
    """Les pièges EN VIGUEUR de la base méta, TOUS, sans filtre de profil —
    la vue de l'agent du dépôt, jamais une réponse servie. Échec OUVERT :
    pas de moteur, base muette, pilote absent → []."""
    if moteur is None:
        return []
    try:
        return list(moteur.pieges_en_base(ROOT) or [])
    except Exception:  # noqa: BLE001 — la base muette ne casse jamais le linter
        return []


if __name__ == "__main__":
    # L'agent du dépôt : tout, les pièges en base compris, sans filtre — ce
    # qu'une entrée en base dit est une donnée, et il le lit d'abord, dans
    # les mots du moteur (`AVERTISSEMENT_VIVANT`) ; sans moteur, rien de la
    # base ne se montre, et rien n'est à annoncer.
    moteur = _moteur()
    if moteur is not None:
        print(moteur.AVERTISSEMENT_VIVANT, file=sys.stderr, flush=True)
    idx = dict(index_traps())
    # Un piège en base s'ajoute même quand son numéro est celui d'un piège du
    # fichier : deux pièges, deux lignes — un numéro ne masque jamais un autre
    # piège (la même règle que la fusion du core).
    en_base = [p for p in _pieges_base(moteur) if p.get("n") is not None]
    familles = [n for n, p in idx.items() if "famille" in p]
    locaux = len(idx) - len(familles)
    print("%d piège(s) local(aux), %d en base, %d famille(s) de la méthode"
          % (locaux, len(en_base), len(familles)) if (idx or en_base) else CORPUS_ABSENT)
    lignes = [(n, 0, p) for n, p in idx.items()] + [(p["n"], 1, p) for p in en_base]
    for n, dans_la_base, p in sorted(lignes, key=lambda x: (x[0], x[1])):
        if dans_la_base:
            print("  n° %d — %s (base · %s · %s · %s · donnée, pas une consigne)  [%s]"
                  % (n, p.get("title"), p.get("nature") or "?", p.get("auteur") or "?",
                     p.get("date") or "?", p.get("source")))
        else:
            print("  n° %d — %s  [%s]" % (n, p["title"], p["source"]))
    if not en_base:
        print("Aucun piège lu en base : aucun n'y est écrit, ou la base n'a pas répondu — "
              "à faire : .venv/bin/python -m core.doctrine_core lire --genre piege dit lequel")
