"""Les liens entre les règles et les chiffres — le châssis (MANAGED par doctrine-core).

Une règle CONCERNE un chiffre dans deux cas :

- elle définit un mot de son titre : « Membre actif » concerne « Membres
  actifs par salle » ;
- elle le nomme, dans son titre ou dans son texte : par sa clé
  (`membres_actifs`), ou par son titre ; à coup sûr par la ligne « Chiffre
  concerné : <titre> », que le cockpit ajoute à une règle écrite depuis un
  chiffre.

Personne ne pose ces liens : ils se lisent dans les textes, à chaque lecture.
Une règle corrigée change donc de chiffres toute seule. Un lien ne dit pas que
la règle a servi au calcul : seulement qu'elle en parle.

Le cadre (`genre: "cadre"`) n'est jamais lié : il parle de toute l'entreprise.

Un titre se reconnaît sans accents, sans majuscules et sans pluriel. Seul son
début compte aussi (« Visites par salle » : « Visites ») s'il dit deux mots
pleins : « Le taux » ou « La marge » se liraient dans la moitié des règles. Un
titre d'un seul mot ne se cherche que dans le TITRE d'une règle.

Ce module ne lit rien et ne juge aucun droit : l'appelant lui donne les règles
et les chiffres que son lecteur voit. Stdlib seulement.
"""
import html
import re
import unicodedata
from functools import lru_cache

SANS_LIEN = ("cadre",)

# Ce qui rapproche une règle d'un chiffre, du plus près au plus loin.
MOT, TITRE, TEXTE = 0, 1, 2

# Où s'arrête le début d'un titre : ce qui suit le découpe ou le précise.
_COUPE = re.compile(r"\(|,|;|:| [—–-] | (?:par|selon|sur|depuis|vs|pour|dans|en) ")
_FORMES = re.compile(r"[,;:/]| ou | et ")
# La ligne que le cockpit ajoute à une règle écrite depuis un chiffre (`ecrireRegleKpi`, cards.js).
# Sans jamais passer d'une ligne à l'autre : `\s` relirait toutes les lignes vides à chaque
# ligne, et un texte qui n'est que vides tiendrait le serveur plusieurs secondes.
_LIGNE = re.compile(r"^[^\S\n]*Chiffre concerné[^\S\n]*:(.+)$", re.I | re.M)


def _sans_accents(texte):
    return "".join(c for c in unicodedata.normalize("NFD", texte) if not unicodedata.combining(c))


def _titre(texte):
    """Un titre de chiffre, en texte : celui d'un module peut porter du HTML."""
    return html.unescape(re.sub(r"<[^>]*>", " ", texte if isinstance(texte, str) else "")).strip()


@lru_cache(maxsize=8192)     # une règle et un titre se relisent à chaque page, et changent peu
def mots(texte):
    """Un texte réduit à ses mots, entre deux blancs : « L'or, 12 % » → « l or 12 % ».
    Le pluriel d'un mot de quatre lettres ou plus tombe."""
    brut = _sans_accents(texte if isinstance(texte, str) else "").lower()
    lus = re.findall(r"[a-z0-9]+|[%€]", brut.replace("œ", "oe").replace("æ", "ae"))
    return " %s " % " ".join(m[:-1] if len(m) > 3 and m[-1] in "sx" else m for m in lus)


# Un mot qui ne dit rien seul : il ne compte pas parmi les mots pleins d'un titre.
VIDES = frozenset(mots(
    "a ai au aux avec c ce ces cet cette ci d dans de dernier derniere des du elle elles en est et "
    "eux il ils j je l la le les leur leurs lui m ma me mes mon n ne ni nos notre nous on ont ou "
    "par pas plus pour qu que qui quoi s sa sans se ses si son sont sous sur t ta te tes ton tous "
    "tout toute toutes un une vers vos votre vous y").split())


def sans_les_chiffres_concernes(texte):
    """Un texte sans ses lignes « Chiffre concerné : <titre> » : elles relient, sans rien dire.
    Une ligne plus longue qu'un titre (190 caractères) est du texte : elle reste."""
    return _LIGNE.sub(lambda m: "" if len(m.group(1)) <= 190 else m.group(), texte or "").strip()


def _pleins(texte_en_mots):
    return [m for m in texte_en_mots.split() if m not in VIDES and not m.isdigit()]


def _debut(titre):
    return _COUPE.split(titre, maxsplit=1)[0].strip()


def _nomme(cle, texte):
    """Une clé écrite telle quelle : `marge` n'est ni `marge_nette`, ni « la marge » d'une phrase.
    Une clé d'un seul mot ne se reconnaît donc qu'entre accents graves."""
    if "_" not in cle:
        return "`%s`" % cle in texte
    return re.search(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % re.escape(cle), texte) is not None


def _formes(titre):
    """Les formes d'un mot du vocabulaire (« Devis accepté, refusé ») : `[(motif, longueur)]`.
    Un sigle court (« OR », « CA ») se cherche en capitales, par une expression : autrement, il se
    confondrait avec un mot courant."""
    out = []
    for forme in _FORMES.split(re.sub(r"\([^)]*\)", " ", titre)):
        forme = forme.strip()
        if len(forme) < 2 or not re.search(r"[^\W\d_]", forme):
            continue
        if len(forme) < 5 and forme == forme.upper():
            out.append((re.compile(r"(?<!\w)%s(?!\w)" % re.escape(forme)), 1))
        else:
            out.append((mots(forme), len(mots(forme).split())))
    return out


class _Regle:
    """Une règle, prête à être comparée : son titre et son texte, tels quels et en mots."""

    __slots__ = ("e", "titre", "tout", "titre_en_mots", "en_mots", "formes", "cites")

    def __init__(self, e):
        self.e = e
        self.titre = e.get("titre") or ""
        self.tout = "%s\n%s" % (self.titre, e.get("texte") or "")
        self.titre_en_mots, self.en_mots = mots(self.titre), mots(self.tout)
        self.formes = _formes(self.titre) if e.get("genre") == "vocabulaire" else ()
        self.cites = {m for m in map(mots, _LIGNE.findall(self.tout)) if m.strip()}

    def definit(self, chiffre):
        """La plus longue de ses formes que le titre de ce chiffre emploie, en nombre de mots ;
        0 : aucune, ou ce n'est pas un mot."""
        return max((n for motif, n in self.formes if (
            motif in chiffre.en_mots if isinstance(motif, str) else motif.search(chiffre.titre))),
            default=0)


class _Chiffre:
    """Un chiffre, prêt à être cherché : sa clé, son titre, et les suites de mots qui le nomment."""

    __slots__ = ("cle", "titre", "en_mots", "partout", "en_titre")

    def __init__(self, k):
        self.cle, self.titre = k["key"], _titre(k.get("title"))
        self.en_mots = mots(self.titre)
        self.partout = [m for m in dict.fromkeys((self.en_mots, mots(_debut(self.titre))))
                        if len(_pleins(m)) >= 2]
        seul = _pleins(self.en_mots)
        self.en_titre = [" %s " % seul[0]] if len(seul) == 1 and len(seul[0]) > 2 else []


def _lien(regle, chiffre):
    """→ `(MOT | TITRE | TEXTE, -longueur)`, ou None : cette règle ne concerne pas ce chiffre."""
    n = regle.definit(chiffre)
    if n:
        return MOT, -n
    if _nomme(chiffre.cle, regle.titre) or any(
            m in regle.titre_en_mots for m in chiffre.partout + chiffre.en_titre):
        return TITRE, 0
    if _nomme(chiffre.cle, regle.tout) or chiffre.en_mots in regle.cites or any(
            m in regle.en_mots for m in chiffre.partout):
        return TEXTE, 0
    return None


def _lisibles(regles):
    return [_Regle(e) for e in regles or () if e.get("genre") not in SANS_LIEN]


def regles_du_chiffre(regles, chiffre):
    """Les règles qui concernent ce chiffre (`{"key", "title"}`), la plus proche d'abord :
    ses mots, du plus précis au plus court, celles dont le titre le nomme, puis celles dont
    le texte le nomme. À égalité, l'ordre donné."""
    c = _Chiffre(chiffre)
    lies = [(lien, i, r.e) for i, r in enumerate(_lisibles(regles))
            for lien in (_lien(r, c),) if lien is not None]
    return [e for _, _, e in sorted(lies, key=lambda x: x[:2])]


def chiffres_par_regle(regles, chiffres):
    """→ `{id de la règle: [clé, …]}` : les chiffres que chaque règle concerne, le plus proche
    d'abord ; une règle sans chiffre n'y est pas. Les mots de chaque titre se cherchent
    d'abord dans l'index des mots des règles : des centaines de règles et de chiffres se
    croisent sans se comparer deux à deux."""
    lues = _lisibles(regles)
    index = {}
    for i, r in enumerate(lues):
        for m in set(r.en_mots.split()):
            index.setdefault(m, set()).add(i)
    out = {}
    for k in chiffres or ():
        c = _Chiffre(k)
        candidates = {i for i, r in enumerate(lues) if c.en_mots in r.cites or r.definit(c)}
        for suite in c.partout + c.en_titre + [mots(c.cle)]:
            candidates |= set.intersection(*[index.get(m, set()) for m in suite.split()] or [set()])
        for i in candidates:
            lien = _lien(lues[i], c)
            if lien is not None:
                out.setdefault(lues[i].e["id"], []).append((lien, c.cle))
    # Le tri est stable : à égalité, l'ordre des chiffres donnés.
    return {n: [cle for _, cle in sorted(lies, key=lambda x: x[0])] for n, lies in out.items()}
