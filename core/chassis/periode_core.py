"""La période — les bornes que choisit le sélecteur du cockpit, côté serveur —
le châssis (MANAGED par doctrine-core).

Une carte suit la période choisie en haut de son onglet, selon l'un de deux
mécanismes — et un seul :

- une carte MENSUELLE porte TOUS ses mois (`"periode": True` et `mois` dans
  sa charge, alignés sur `labels`, les valeurs des séries ou les lignes) : le
  navigateur la DÉCOUPE, sans serveur. Son module la déclare
  `"periode": "mensuel"` dans `KPIS`, pour que le cockpit pose le bouton ;
- toute autre carte est PÉRIODIQUE (`@periode_core.periodique`) : elle se
  CALCULE pour des bornes (`ctx["periode"]` = (début, fin), mois AAAA-MM
  inclus). Sans bornes, elle rend sa valeur CANONIQUE — celle que le cache,
  l'historique, les couloirs et les calibrations lisent : le dernier mois
  plein, le mois en cours pour un solde, ou ce que déclare `canonique=` — et
  elle y joint ses VARIANTES, une par raccourci du sélecteur
  (`variantes["début:fin"]`) : changer de période est immédiat. Une autre
  période (« Choisir les mois », une carte lourde sans variantes) se demande au
  socle : `GET /api/periode/kpi/{clé}?debut=…&fin=…`.

Pourquoi deux mécanismes : une série de mois se découpe sans recalcul — elle
porte déjà ses mois —, alors qu'un chiffre de période (un total, un ratio,
un solde) ne se déduit pas d'une valeur mensuelle affichée : il se recalcule
sur ses bornes, avec ses règles.

Les règles de calcul, les mêmes partout (docs/method/methode.md, § 9) :

- un FLUX se somme sur les mois de la période ; un RATIO se calcule sur les
  sommes, jamais en moyenne de ratios ;
- un SOLDE se lit à la FIN de la période (`periodique(solde=True)`) —
  aujourd'hui quand elle court encore ;
- une LISTE se borne aux dates de la période (`jours`) ;
- la comparaison (la pastille ±%) se fait avec la période PRÉCÉDENTE de
  même longueur (`precedente`, `evolution`) ;
- un mois sans réel prend la prévision quand le chiffre en a une, marquée
  dans `prevus` ; sinon il n'entre pas, et la carte le dit (`portee`,
  `sans_reel`) ;
- la valeur canonique ne change pas : une carte rendue périodique garde le
  chiffre qu'elle montrait, sinon le rejeu de calibration retiendrait la
  version.

Le calendrier de l'entreprise — son ouverture (le début de son activité,
ou de l'activité que le cockpit suit), son exercice — se déclare dans
`.doctrine.json`, clé `calendrier` (lu ici, jamais en dur) :

    "calendrier": {"ouverture": "AAAA-MM", "exercice": ["AAAA-MM", "AAAA-MM"],
                   "exercices": [["AAAA-MM", "AAAA-MM"], …],
                   "cloture": 12, "defaut": "12m"}

Tout est facultatif. Sans ouverture, pas de raccourci « Depuis le début
de l'activité » (une ouverture de plus de dix ans : « 10 dernières
années », `MAX_MOIS`) ; sans exercice ni mois de clôture, pas de raccourci
« L'exercice » (il vaudrait l'année en cours). L'exercice dépend de
l'entreprise : `cloture` donne la RÈGLE (des exercices de douze mois clos
ce mois-là) ; `exercices` la SURCHARGE, exercice par exercice, avec des
dates quelconques — un premier exercice long ou court, une clôture qui
change, un exercice de transition —, et `exercice` en déclare un seul (le
premier, d'ordinaire). Un mois couvert par un exercice déclaré a cet
exercice ; un autre suit la règle, sans jamais empiéter sur un exercice
déclaré : la règle s'arrête où il commence et reprend où il finit.
`defaut` est le raccourci qu'un lecteur trouve en arrivant. Une valeur
illisible se DIT (une fois, au journal du processus) et reprend son défaut :
une virgule de trop ne fait pas tomber les cartes.

Les bornes de l'API sont des mois AAAA-MM INCLUS ; en SQL, la fin est
EXCLUSIVE (`jours`). Une période dépasse au plus `MAX_MOIS` mois.

Ce module ne connaît aucun KPI ni aucun mot métier. STDLIB uniquement,
Python 3.9.
"""
import functools
import json
import re
import sys
from datetime import date, timedelta

from . import db_core

# Les raccourcis du sélecteur, dans l'ordre de sa liste. « Choisir les mois »
# appartient au navigateur seul : ses bornes ne se précalculent pas.
PRESETS = [("mois", "Dernier mois"), ("3m", "3 mois"), ("6m", "6 mois"), ("12m", "12 mois"),
           ("annee", "Année en cours"), ("exercice", "L'exercice"),
           ("ouverture", "Depuis le début de l'activité"), ("prochains", "3 prochains mois")]
NOMS = tuple(nom for nom, _ in PRESETS)
# Le raccourci d'un lecteur qui arrive, quand le calendrier n'en déclare pas :
# douze mois se lisent d'un coup d'œil, et une carte mensuelle y garde sa forme.
DEFAUT = "12m"
# Au-delà de dix ans, une période n'est plus une question de pilotage : c'est
# une requête qui fait tourner l'entrepôt.
MAX_MOIS = 120
# La fenêtre qu'une période peut couvrir : dix ans avant le mois en cours
# (plus loin si l'ouverture ou l'exercice déclarés sont plus anciens), deux
# ans après. Au-delà, des bornes ne posent plus une question de pilotage :
# elles fabriquent des calculs et des clés de mémo toutes différentes
# (« 0001-01 », « 9999-12 ») — la route de période les refuse.
FUTUR_MAX_MOIS = 24
# Un premier exercice peut durer jusqu'à vingt-quatre mois ; au-delà, c'est
# une faute de frappe.
EXERCICE_MAX_MOIS = 24
# `\Z`, pas `$` : en Python, `$` accepte un saut de ligne final — « 2026-01\n »
# passerait pour un mois, et irait tel quel en paramètre SQL.
MOIS_RX = re.compile(r"^\d{4}-(0[1-9]|1[0-2])\Z")

_MOIS = ["", "janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.",
         "nov.", "déc."]
_DITS = set()


def _dire(message):
    """Une erreur de déclaration, au journal du processus — une fois : une
    page rechargée ne le remplit pas."""
    if message not in _DITS:
        _DITS.add(message)
        print("[periode_core] %s" % message, file=sys.stderr, flush=True)


# ── L'arithmétique des mois ─────────────────────────────────────────────────

def est_mois(m):
    return isinstance(m, str) and bool(MOIS_RX.match(m))


def plus(mois, n):
    """Le mois `n` mois après `mois` (`n` négatif : avant)."""
    a, m = (int(x) for x in str(mois).split("-"))
    x = a * 12 + (m - 1) + n
    return "%04d-%02d" % (x // 12, x % 12 + 1)


def mois_entre(debut, fin):
    """Les mois de `debut` à `fin` inclus (600 au plus : une boucle bornée)."""
    out, m = [], debut
    while m <= fin and len(out) < 600:
        out.append(m)
        m = plus(m, 1)
    return out


def longueur(debut, fin):
    return len(mois_entre(debut, fin))


def precedente(debut, fin):
    """La période de même longueur juste avant — celle de la comparaison."""
    n = longueur(debut, fin)
    return plus(debut, -n), plus(fin, -n)


def valider_bornes(debut, fin, limites=None):
    """→ (début, fin), ou ValueError : deux mois AAAA-MM, le début avant la
    fin, `MAX_MOIS` mois au plus — et, avec `limites` (premier mois, dernier
    mois : `fenetre`), dans cette fenêtre."""
    if not (est_mois(debut) and est_mois(fin)) or debut > fin or longueur(debut, fin) > MAX_MOIS:
        raise ValueError("période invalide — à faire : deux mois AAAA-MM, le début avant la fin, "
                         "%d mois au plus" % MAX_MOIS)
    if limites and (debut < limites[0] or fin > limites[1]):
        raise ValueError("période indisponible — à faire : choisir des mois entre %s et %s"
                         % (limites[0], limites[1]))
    return debut, fin


def jours(debut, fin, cutoff_excl=None):
    """Le premier jour de la période et le lendemain de son dernier jour
    (« AAAA-MM-JJ », fin EXCLUSIVE : `jour >= %(debut)s AND jour < %(fin)s`),
    bornés au cutoff — un jour qui n'est pas encore plein n'entre pas."""
    a = debut + "-01"
    b = plus(fin, 1) + "-01"
    if cutoff_excl and b > cutoff_excl:
        b = cutoff_excl
    return a, b


def evolution(x, avant, decimales=1):
    """La variation en % de `avant` à `x` (la pastille ±%), ou None quand
    elle ne se lit pas (rien avant, une base nulle)."""
    try:
        if x is None or avant is None or float(avant) == 0:
            return None
        return round((float(x) - float(avant)) * 100.0 / abs(float(avant)), decimales)
    except (TypeError, ValueError):
        return None


# ── Les textes ──────────────────────────────────────────────────────────────

def libelle_mois(m):
    """« sept. 2026 »."""
    a, mm = m.split("-")
    return "%s %s" % (_MOIS[int(mm)], a)


def date_dite(v):
    """« 2026-12-25 06:00 » tel qu'une personne le lit : « 25 déc. 2026 à
    06:00 » ; sans heure, « 25 déc. 2026 ». Un texte d'une autre forme
    revient tel quel."""
    t = str(v or "")
    try:
        j = date.fromisoformat(t[:10])
    except ValueError:
        return t
    return "%s %s%s" % ("1er" if j.day == 1 else j.day, libelle_mois(j.isoformat()[:7]),
                        " à " + t[11:16] if len(t) >= 16 else "")


def _court(m):
    """« sept. 26 »."""
    return "%s %s" % (_MOIS[int(m[5:])], m[2:4])


def libelle(debut, fin):
    """« sept. 2026 », ou « oct. 25 → sept. 26 (12 mois) »."""
    if debut == fin:
        return libelle_mois(debut)
    return "%s → %s (%d mois)" % (_court(debut), _court(fin), longueur(debut, fin))


def calcul_rate(e, debut, fin):
    """Ce qu'une carte dit d'une période dont le calcul a levé : quoi faire,
    et la classe de l'erreur — jamais son message, qui va au journal."""
    return ("ce chiffre n'a pas pu être calculé sur %s — à faire : cliquer sur son titre, puis sur "
            "« Recalculer » ; si cela ne suffit pas, prévenir la personne qui maintient "
            "l'installation (%s)" % (libelle(debut, fin), type(e).__name__))


def portee(debut, fin, pris, prevus=()):
    """Ce que la carte a lu : « sept. 2026 », « oct. 25 → sept. 26 (12 mois) »,
    ou « 9 mois de … » quand des mois manquent au milieu — puis le nombre de
    mois prévus (`prevus` : des mois sans réel, lus dans une prévision) et
    celui des mois de la période sans réel ni prévision."""
    pris = sorted(set(pris or ()) | set(prevus or ()))
    if not pris:
        return libelle(debut, fin)
    base = (libelle(pris[0], pris[-1]) if len(pris) == longueur(pris[0], pris[-1])
            else "%d mois de %s" % (len(pris), libelle(debut, fin)))
    n_prevus = len(set(prevus or ()))
    if n_prevus:
        base += " · dont %d mois prévu%s" % (n_prevus, "s" if n_prevus > 1 else "")
    n = longueur(debut, fin) - len(pris)
    return base + (" · %d mois de la période sans chiffre réel" % n if n > 0 else "")


def couverture(mois, debut, fin):
    """Les mois de (début, fin) qu'une charge MENSUELLE sert, quand ils ne
    couvrent pas toute la période : « mois disponibles : janv. 25 → déc. 25,
    12 sur 36 », « aucun mois disponible… » — "" quand elle la couvre de bout
    en bout.
    Ils se comptent de son premier mois porté à son dernier : un mois sans
    ligne entre les deux est un mois sans événement, pas un mois qui manque
    — la règle du cockpit (`periodeCouverture`, core.js : sa note sous un
    rendu, le TOTAL du type `mensuel`), un seul nombre pour la même charge.
    Le core propose lui-même des périodes plus longues qu'une charge
    (« Depuis le début de l'activité », « Choisir les mois », une année en
    partie à venir) : sans ce compte, la somme de ses mois passerait pour
    celle de toute la période."""
    servis = sorted({m for m in (mois or ()) if est_mois(m) and debut <= m <= fin})
    if not servis:
        return "aucun mois disponible : la carte n'en a aucun sur cette période"
    n, portes = longueur(debut, fin), longueur(servis[0], servis[-1])
    if portes >= n:
        return ""
    plage = (_court(servis[0]) if servis[0] == servis[-1]
             else "%s → %s" % (_court(servis[0]), _court(servis[-1])))
    return "mois disponibles : %s, %d sur %d" % (plage, portes, n)


def manque(ctx, debut, fin, pris):
    """La phrase qui dit les mois de la période sans données (« 2 mois de la
    période sans chiffre réel ») — ou ""."""
    n = longueur(debut, fin) - len(pris)
    if n <= 0:
        return ""
    if n == 1:
        return "1 mois de la période sans chiffre réel"
    return "%d mois de la période sans chiffre réel" % n


def sans_reel(ctx, debut, fin, quoi):
    """La phrase d'une carte qui n'a aucun mois plein sur la période — une
    réponse (`{"error": …}`), pas une panne."""
    return ("%s se calculent sur des mois complets, et la période %s n'en a pas encore (dernier "
            "mois complet : %s)" % (quoi[:1].upper() + quoi[1:], libelle(debut, fin),
                                    libelle_mois(_contexte(ctx)[0])))


# ── Le contexte et les mois réels ───────────────────────────────────────────

def _contexte(ctx):
    """(dernier mois plein, mois en cours) — ou ValueError : sans eux, aucune
    borne ne se calcule."""
    dernier = (ctx or {}).get("last_full_month")
    courant = (ctx or {}).get("current_month")
    if not (est_mois(dernier) and est_mois(courant)):
        raise ValueError("contexte : last_full_month et current_month (AAAA-MM) manquent — à "
                         "faire : get_ctx doit les porter (le gabarit bi/db.py les pose)")
    return dernier, courant


def reels(ctx, debut, fin, disponibles=None):
    """Les mois PLEINS de la période (au plus le dernier mois plein), parmi
    `disponibles` s'il est donné : les mois où la source a des données (un
    ensemble de « AAAA-MM »), ou son PREMIER mois de données (« AAAA-MM »),
    et alors ceux qui le suivent. Un mois que la source a entamé (ouverte le
    10) en est : ses jours sont du réel, la carte les somme — seule la
    comparaison (`comparable`) exige des mois PLEINS de données. Une autre
    chaîne lève : un `in` sur une chaîne en comparerait les morceaux, et la
    carte sommerait un mois au lieu de trois, sans rien dire."""
    dernier = _contexte(ctx)[0]
    ms = [m for m in mois_entre(debut, fin) if m <= dernier]
    if disponibles is None:
        return ms
    if isinstance(disponibles, str):
        if not est_mois(disponibles):
            raise ValueError("reels : disponibles attend un ensemble de mois, ou le premier mois "
                             "de données (AAAA-MM) — reçu %r" % disponibles)
        return [m for m in ms if m >= disponibles]
    dispo = set(disponibles)
    return [m for m in ms if m in dispo]


def futurs(ctx, debut, fin):
    """Les mois de la période après le dernier mois plein (le mois en cours
    compris) : sans réel."""
    dernier = _contexte(ctx)[0]
    return [m for m in mois_entre(debut, fin) if m > dernier]


def mois_courbe(ctx, debut, fin, disponibles, jusqua=None):
    """Les mois d'une petite courbe : ceux de la période quand elle en a trois
    ou plus, sinon les douze derniers mois disponibles jusqu'à sa fin
    (`jusqua` : la borne des mois disponibles, le dernier mois plein par
    défaut)."""
    borne = jusqua or _contexte(ctx)[0]
    pris = [m for m in mois_entre(debut, fin) if m <= borne and m in disponibles]
    if len(pris) >= 3:
        return pris
    return sorted(m for m in disponibles if m <= min(fin, borne))[-12:]


def memo(ctx, cle, fabrique):
    """`fabrique()`, lue UNE fois par calcul périodique : la valeur canonique
    et ses variantes partagent un carnet (`ctx["_memo"]`), et une lecture de
    tous les mois ne se refait pas pour chaque raccourci. Hors d'une
    enveloppe, elle se calcule à chaque appel."""
    carnet = (ctx or {}).get("_memo")
    if carnet is None:
        return fabrique()
    if cle not in carnet:
        carnet[cle] = fabrique()
    return carnet[cle]


# ── Le calendrier de l'entreprise ───────────────────────────────────────────

def _json_court(v):
    """Une valeur lue dans `.doctrine.json`, dite au journal : du JSON, borné
    à soixante caractères — jamais une ligne de journal sans fin."""
    try:
        t = json.dumps(v, ensure_ascii=False)
    except (TypeError, ValueError):
        t = type(v).__name__
    return t if len(t) <= 60 else t[:59] + "…"


def _un_exercice(ex):
    """[début, fin] si `ex` est un exercice lisible — deux mois AAAA-MM, le
    début avant la fin, `EXERCICE_MAX_MOIS` mois au plus —, sinon None."""
    if (isinstance(ex, (list, tuple)) and len(ex) == 2 and est_mois(ex[0]) and est_mois(ex[1])
            and ex[0] <= ex[1] and longueur(ex[0], ex[1]) <= EXERCICE_MAX_MOIS):
        return [ex[0], ex[1]]
    return None


def lire_calendrier(brut):
    """La déclaration `calendrier` de `.doctrine.json`, validée →
    `{"ouverture", "exercice", "exercices", "cloture", "defaut"}` (None pour
    ce qui n'est pas déclaré, ou illisible — et alors dit, une fois ;
    `exercices` : la liste des exercices déclarés, triée, sans
    chevauchement, `exercice` compris)."""
    cal = {"ouverture": None, "exercice": None, "exercices": [], "cloture": None, "defaut": None}
    if brut is None:
        return cal
    if not isinstance(brut, dict):
        _dire("calendrier illisible — à faire : un objet {\"ouverture\", \"exercice\", "
              "\"exercices\", \"cloture\", \"defaut\"} dans .doctrine.json ; les raccourcis "
              "prennent l'année civile")
        return cal
    o = brut.get("ouverture")
    if o is not None:
        if est_mois(o):
            cal["ouverture"] = o
        else:
            _dire("calendrier : ouverture illisible — à faire : un mois AAAA-MM (le premier mois "
                  "d'activité), ou null")
    ex = brut.get("exercice")
    if ex is not None:
        if _un_exercice(ex):
            cal["exercice"] = _un_exercice(ex)
        else:
            _dire("calendrier : exercice illisible — à faire : [\"AAAA-MM\", \"AAAA-MM\"], le "
                  "début avant la fin, %d mois au plus, ou null" % EXERCICE_MAX_MOIS)
    declares = []
    liste = brut.get("exercices")
    if liste is not None:
        if isinstance(liste, (list, tuple)):
            for e in liste:
                lu = _un_exercice(e)
                if lu:
                    declares.append(lu)
                else:
                    _dire("calendrier : exercices — %s illisible, ignoré — à faire : "
                          "[\"AAAA-MM\", \"AAAA-MM\"], le début avant la fin, %d mois au plus"
                          % (_json_court(e), EXERCICE_MAX_MOIS))
        else:
            _dire("calendrier : exercices illisible — à faire : une liste d'exercices "
                  "[[\"AAAA-MM\", \"AAAA-MM\"], …], ou null")
    if cal["exercice"] and cal["exercice"] not in declares:
        declares.append(cal["exercice"])
    # Triés par début ; un exercice qui en chevauche un autre déjà retenu est
    # une faute de frappe : le premier (par son début) l'emporte, et c'est dit.
    for e in sorted(declares):
        if cal["exercices"] and e[0] <= cal["exercices"][-1][1]:
            _dire("calendrier : exercices — %s → %s chevauche %s → %s, ignoré — à faire : des "
                  "exercices qui se suivent sans se recouvrir"
                  % (e[0], e[1], cal["exercices"][-1][0], cal["exercices"][-1][1]))
            continue
        cal["exercices"].append(e)
    c = brut.get("cloture")
    if c is not None:
        if isinstance(c, int) and not isinstance(c, bool) and 1 <= c <= 12:
            cal["cloture"] = c
        else:
            _dire("calendrier : cloture illisible — à faire : le numéro du mois qui clôt "
                  "l'exercice (1 à 12), ou null")
    d = brut.get("defaut")
    if d is not None:
        if d in NOMS:
            cal["defaut"] = d
        else:
            _dire("calendrier : defaut illisible — à faire : l'un de %s, ou null" % ", ".join(NOMS))
    return cal


def calendrier(root=None):
    """Le calendrier de l'instance, lu dans `.doctrine.json` (clé
    `calendrier`, relu quand le fichier change) →
    `{"ouverture": "AAAA-MM"|None, "exercice": ["AAAA-MM", "AAAA-MM"]|None,
    "exercices": [["AAAA-MM", "AAAA-MM"], …], "cloture": 1..12|None,
    "defaut": nom|None}`. Un fichier illisible se dit et vaut un calendrier
    vide : l'année civile, sans ouverture."""
    try:
        brut = db_core.reglages(root).get("calendrier")
    except Exception as e:  # noqa: BLE001 — une virgule de trop ne fait pas tomber les cartes
        _dire("calendrier : .doctrine.json illisible (%s) — à faire : corrige le fichier ; "
              "les raccourcis prennent l'année civile" % type(e).__name__)
        brut = None
    return lire_calendrier(brut)


def exercices_declares(cal=None):
    """Les exercices que l'instance déclare, triés par début : `exercices`
    (déjà validés et sans chevauchement par `lire_calendrier`) et
    `exercice` — un calendrier écrit à la main, sans `exercices`, garde le
    sens qu'il avait. Un `exercice` qui chevauche un exercice de la liste
    s'efface devant elle."""
    cal = cal or {}
    liste = [list(e) for e in (cal.get("exercices") or [])]
    ex = cal.get("exercice")
    if ex and list(ex) not in liste and not any(e[0] <= ex[1] and ex[0] <= e[1] for e in liste):
        liste.append(list(ex))
    return sorted(liste)


def exercice_de(mois, cal=None):
    """L'exercice qui contient `mois`, → (début, fin), ou None quand le
    calendrier n'en dit rien.

    Un exercice DÉCLARÉ qui couvre `mois` (`exercices`, `exercice`) l'emporte
    — ses dates sont celles de l'entreprise, quelles qu'elles soient. Sinon la
    RÈGLE : les douze mois qui finissent au premier mois de clôture ≥ `mois`
    (`cloture` ; sans elle, le mois qui clôt l'exercice déclaré le plus
    proche avant `mois` — après, s'il n'y en a aucun avant), bornés pour ne
    jamais empiéter sur un exercice déclaré : la règle commence le mois qui
    suit le dernier déclaré avant `mois` et s'arrête le mois qui précède le
    premier déclaré après. Une clôture qui change (déclarée par l'exercice
    de transition, ou par `cloture`) donne ainsi un exercice court là où il
    le faut, sans le déclarer."""
    cal = cal or {}
    declares = exercices_declares(cal)
    for d, f in declares:
        if d <= mois <= f:
            return d, f
    avant = [e for e in declares if e[1] < mois]
    apres = [e for e in declares if e[0] > mois]
    proche = avant[-1] if avant else (apres[0] if apres else None)
    cloture = cal.get("cloture") or (int(proche[1][5:]) if proche else None)
    if not cloture:
        return None
    fin = "%s-%02d" % (mois[:4], cloture)
    if fin < mois:
        fin = "%04d-%02d" % (int(mois[:4]) + 1, cloture)
    debut = plus(fin, -11)
    if avant and debut <= avant[-1][1]:
        debut = plus(avant[-1][1], 1)
    if apres and fin >= apres[0][0]:
        fin = plus(apres[0][0], -1)
    return debut, fin


# ── Les raccourcis et les bornes ────────────────────────────────────────────

def presets(ctx, cal=None):
    """{nom: (début, fin)} des raccourcis du sélecteur, dans l'ordre de
    `PRESETS` — les mêmes que le navigateur (il les lit dans `/api/meta`,
    `periodes`). « ouverture » n'existe qu'avec une ouverture déclarée, au
    plus `FUTUR_MAX_MOIS` mois après le mois en cours (au-delà, hors de la
    fenêtre que la route accepte : c'est dit au journal), « exercice »
    qu'avec un exercice ou un mois de clôture. Chaque raccourci tient dans
    `fenetre`.

    Aucun raccourci ne dépasse `MAX_MOIS` mois : une ouverture plus ancienne
    donne les `MAX_MOIS` derniers mois (`ouverture_bornee`, que le libellé
    dit). Sinon le sélecteur proposerait des bornes que sa propre route et
    le MCP refusent (`valider_bornes`), et chaque carte précalculerait, à
    chaque passage, une variante sur vingt ans d'entrepôt."""
    dernier, courant = _contexte(ctx)
    cal = cal if cal is not None else calendrier()
    out = {
        "mois": (dernier, dernier),
        "3m": (plus(dernier, -2), dernier),
        "6m": (plus(dernier, -5), dernier),
        "12m": (plus(dernier, -11), dernier),
        "prochains": (courant, plus(courant, 2)),
    }
    if cal.get("ouverture"):
        o = cal["ouverture"]
        if o > plus(courant, FUTUR_MAX_MOIS):
            # Au-delà de la fenêtre (`fenetre` : deux ans devant) — une faute de
            # frappe (2062 pour 2026), le plus souvent : le raccourci serait
            # refusé par la route qui le sert. Il ne se propose pas, et c'est dit.
            _dire("calendrier : ouverture %s à plus de %d mois du mois en cours — à faire : "
                  "le premier mois d'activité (AAAA-MM) ; « Depuis le début de l'activité » ne "
                  "se propose pas" % (o, FUTUR_MAX_MOIS))
        else:
            fin = max(o, dernier)
            out["ouverture"] = (max(o, plus(fin, -(MAX_MOIS - 1))), fin)
    out["annee"] = ("%s-01" % courant[:4], "%s-12" % courant[:4])
    ex = exercice_de(courant, cal)
    if ex:
        out["exercice"] = tuple(ex)
    return out


# Le libellé du raccourci « ouverture » quand l'activité a commencé il y a
# plus de `MAX_MOIS` mois : il montre les dix dernières années, et le dit.
LIBELLE_OUVERTURE_BORNEE = "%d dernières années" % (MAX_MOIS // 12)


def raccourci_defaut(p, cal=None):
    """Le nom du raccourci qu'un lecteur trouve en arrivant, parmi les
    raccourcis `p` (`presets`) : celui que déclare le calendrier (`defaut`),
    sinon `DEFAUT`, sinon le dernier mois."""
    cal = cal or {}
    if cal.get("defaut") in p:
        return cal["defaut"]
    return DEFAUT if DEFAUT in p else "mois"


def contexte_du_jour(aujourdhui=None):
    """Les deux mois que lisent `presets` et `fenetre` —
    `{"last_full_month", "current_month"}` —, tirés de la date du jour par la
    règle du gabarit (`bi/db.py`, `get_ctx`) : la veille est le dernier jour
    plein ; son mois est le mois en cours ; le dernier mois PLEIN est celui
    qui le précède — le sien quand la veille finissait le mois. Pour qui n'a
    pas de contexte : le MCP, un `get_ctx` sans mois. À l'heure du processus,
    pas au fuseau de l'instance : la nuit du changement de mois, les deux
    peuvent différer de quelques heures."""
    veille = (aujourdhui or date.today()) - timedelta(days=1)
    courant = "%04d-%02d" % (veille.year, veille.month)
    plein = (veille + timedelta(days=1)).day == 1
    return {"last_full_month": courant if plein else plus(courant, -1),
            "current_month": courant}


def avec_mois(ctx):
    """`ctx` s'il porte ses deux mois, sinon `ctx` complété par
    `contexte_du_jour()` — jamais modifié en place."""
    try:
        _contexte(ctx)
        return ctx
    except ValueError:
        return dict(ctx or {}, **contexte_du_jour())


def bornes_defaut(ctx=None, cal=None):
    """(début, fin) du raccourci par défaut (`raccourci_defaut`) — les bornes
    CANONIQUES d'un KPI en SQL qui suit la période : sa valeur sans période
    (le cache, une page sans période, l'essai, la preuve) est celle que
    le lecteur trouve en arrivant. Un `ctx` sans mois prend ceux du jour
    (`contexte_du_jour`)."""
    ctx = avec_mois(ctx)
    cal = cal if cal is not None else calendrier()
    p = presets(ctx, cal)
    return tuple(p[raccourci_defaut(p, cal)])


def ouverture_bornee(p, cal):
    """Vrai si le raccourci « ouverture » de `p` (`presets`) commence après
    l'ouverture déclarée : l'activité a plus de `MAX_MOIS` mois."""
    b = (p or {}).get("ouverture")
    return bool(b and (cal or {}).get("ouverture") and b[0] > cal["ouverture"])


def fenetre(ctx, cal=None):
    """(premier mois, dernier mois) qu'une période demandée peut couvrir :
    `MAX_MOIS` mois avant le mois en cours — ou l'ouverture, ou le début de
    l'exercice déclaré, s'ils sont plus anciens —, `FUTUR_MAX_MOIS` après.
    ValueError sans contexte (comme `presets`)."""
    courant = _contexte(ctx)[1]
    cal = cal if cal is not None else calendrier()
    bas = [plus(courant, -MAX_MOIS)]
    if cal.get("ouverture"):
        bas.append(cal["ouverture"])
    declares = exercices_declares(cal)
    if declares:
        bas.append(declares[0][0])
    return min(bas), plus(courant, FUTUR_MAX_MOIS)


def comparable(ctx, debut, fin, disponibles):
    """La période PRÉCÉDENTE de (début, fin) est-elle entièrement couverte
    par des données ? → (début, fin) de la précédente, ou None. Une
    comparaison (la pastille ±%) ne se lit que contre une période pleine :
    contre une année à moitié remplie, la hausse affichée serait fausse.
    `disponibles` : les mois PLEINS où la source a des données (un ensemble
    de « AAAA-MM »), ou son PREMIER mois PLEIN de données (« AAAA-MM ») —
    une source ouverte le 10 n'a pas un mois plein, et son premier mois plein
    est le suivant : une précédente qui comprend un mois à moitié lu n'est
    pas couverte, la pastille serait gonflée. Un mois de la précédente qui
    manque, ou qui n'est pas plein (après le dernier mois plein), et elle
    n'est pas comparable."""
    avant = precedente(debut, fin)
    dernier = _contexte(ctx)[0]
    mois = mois_entre(*avant)
    if any(m > dernier for m in mois):
        return None
    if isinstance(disponibles, str):
        return avant if est_mois(disponibles) and disponibles <= avant[0] else None
    dispo = set(disponibles or ())
    return avant if all(m in dispo for m in mois) else None


def canon(ctx, solde=False):
    """Les bornes de la valeur canonique : le dernier mois plein — le mois en
    cours pour un solde (aujourd'hui)."""
    dernier, courant = _contexte(ctx)
    m = courant if solde else dernier
    return (m, m)


def bornes(ctx, solde=False):
    """Les bornes de ce calcul : celles de `ctx["periode"]`, sinon les
    canoniques."""
    p = (ctx or {}).get("periode")
    return tuple(p) if p else canon(ctx, solde)


def periodique(calcul=None, solde=False, raccourcis=True, canonique=None):
    """Le calcul d'une carte rendu PÉRIODIQUE : `calcul(ctx)` lit ses bornes
    par `bornes(ctx)`.

        @periode_core.periodique
        def ca(ctx):
            debut, fin = periode_core.bornes(ctx)
            ...

    Appelé sans bornes (le cache du core, l'historique, la calibration), il
    rend la valeur canonique et y joint `periode: "serveur"`, `bornes` et
    `variantes` — le même calcul pour chaque raccourci du sélecteur, les
    bornes déjà vues sautées, un carnet partagé (`memo`). Appelé avec bornes
    (une variante, la route de période), il rend ce seul calcul, marqué de
    ses bornes.

    `solde=True` : un solde se lit à la fin de la période — sa valeur
    canonique est celle du mois en cours. `raccourcis=False` : une carte
    LOURDE ne précalcule pas ses variantes — le navigateur les demande à la
    route, qui les garde dix minutes. `canonique(ctx)` → (début, fin) : les
    bornes de la valeur canonique quand ce n'est ni le dernier mois plein ni
    aujourd'hui (une projection : les trois prochains mois).

    Une `error` de la valeur canonique voyage à part (`erreur_periode`) : le
    cockpit n'appelle pas le rendu d'une carte en erreur, et elle ne
    suivrait plus la période — son rendu la dit pour les bornes
    canoniques seulement. Une variante qui lève devient `{"error": …}`
    (`calcul_rate`) : elle ne casse pas la carte."""
    if calcul is None:
        return lambda f: periodique(f, solde=solde, raccourcis=raccourcis, canonique=canonique)

    # Chaque charge rendue par le calcul est COPIÉE avant d'être annotée :
    # un calcul qui rend un dict partagé (une constante `{"error": …}` du
    # module) le verrait altéré pour la vie du processus, et le même objet
    # rangé en valeur canonique ET en variante ferait une charge circulaire
    # (ni cache ni route ne la sérialiseraient).
    @functools.wraps(calcul)
    def enveloppe(ctx):
        if (ctx or {}).get("periode"):
            out = calcul(ctx)
            if isinstance(out, dict):
                out = dict(out)
                out.setdefault("periode", "serveur")
                out["bornes"] = list(ctx["periode"])
            return out
        b0 = tuple(canonique(ctx)) if canonique else canon(ctx, solde)
        carnet = {}
        out = calcul(dict(ctx, periode=b0, _memo=carnet))
        if not isinstance(out, dict):
            return out
        out = dict(out)
        out["periode"], out["bornes"] = "serveur", list(b0)
        if "error" in out:
            out["erreur_periode"] = out.pop("error")
        variantes, vus = {}, {b0}
        for _nom, b in (presets(ctx).items() if raccourcis else ()):
            if b in vus:
                continue
            vus.add(b)
            try:
                v = calcul(dict(ctx, periode=b, _memo=carnet))
            except Exception as e:  # noqa: BLE001 — une variante en panne ne casse pas la carte
                v = {"error": calcul_rate(e, *b)}
            if isinstance(v, dict):
                v = dict(v)
                v["periode"], v["bornes"] = "serveur", list(b)
            variantes["%s:%s" % b] = v
        out["variantes"] = variantes
        return out

    enveloppe.periodique = True
    enveloppe.solde = solde
    enveloppe.raccourcis = raccourcis
    enveloppe.canonique = canonique
    return enveloppe


# ── Ce que lisent le socle, le MCP et le rejeu ──────────────────────────────

def mode(kpi):
    """Comment une carte suit la période : "serveur" (son calcul est
    `periodique`), "mensuel" (déclarée `"periode": "mensuel"` : sa charge
    porte ses mois, le navigateur la découpe), ou None."""
    if not isinstance(kpi, dict):
        return None
    if getattr(kpi.get("compute"), "periodique", False):
        return "serveur"
    return "mensuel" if kpi.get("periode") == "mensuel" else None


def calculer_sur(kpi, ctx, debut, fin):
    """La charge d'une carte périodique pour (début, fin) — un seul calcul,
    sans variantes. ValueError : des bornes invalides, ou une carte qui ne se
    calcule pas par période."""
    debut, fin = valider_bornes(debut, fin)
    if mode(kpi) != "serveur":
        raise ValueError("%s ne se calcule pas par période — à faire : "
                         "periode_core.periodique sur son calcul" % (kpi or {}).get("key"))
    return kpi["compute"](dict(ctx, periode=(debut, fin)))


def valeur_sur(kpi, ctx, params):
    """Le NOMBRE d'une carte périodique à date figée — le crochet de
    calibration (`bi/kpis/__init__.py:MESURES`) : `params` vaut `{"month":
    "AAAA-MM"}` ou `{"debut", "fin"}`. La définition rejouée est celle de la
    carte, pas une copie. ValueError sans valeur numérique."""
    params = params or {}
    if params.get("month"):
        debut = fin = params["month"]
    else:
        debut, fin = params.get("debut"), params.get("fin")
    data = calculer_sur(kpi, ctx, debut, fin)
    v = data.get("value") if isinstance(data, dict) else None
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError("%s : aucune valeur numérique sur %s — %s"
                         % (kpi.get("key"), libelle(debut, fin),
                            (data or {}).get("error") if isinstance(data, dict) else type(data).__name__))
    return float(v)


def sans_variantes(data):
    """La charge sans ses variantes : ce qu'un lecteur de la valeur canonique
    reçoit (le MCP, qui tronque — des variantes noieraient la valeur)."""
    if not isinstance(data, dict) or "variantes" not in data:
        return data
    return {k: v for k, v in data.items() if k != "variantes"}


def _indices(mois, debut, fin):
    return [i for i, m in enumerate(mois) if not m or (isinstance(m, str) and debut <= m <= fin)]


def _tete_de_ligne(cellule):
    """Ce à quoi se reconnaît une ligne TOTAL, lu de sa première cellule — le
    miroir de `teteDeLigne` (core.js) : la chaîne qu'elle est, ou la cellule
    en HTML déclaré qu'elle est devenue (`{"html": …}` : son `text`, sinon
    son HTML). Un lien (`{"text": …, "href": …}`) n'en est jamais une."""
    if isinstance(cellule, dict):
        if cellule.get("html") is None:
            return ""
        return str(cellule["text"] if cellule.get("text") is not None else cellule["html"])
    return "" if cellule is None else str(cellule)


def decouper(data, debut, fin):
    """Une charge MENSUELLE réduite aux mois de (début, fin) — le miroir de la
    découpe du navigateur (`periodeDecouper`, core.js), clé pour clé :
    `labels`, `mois`, `infobulles`, les `values` de premier niveau (un
    camembert : ses valeurs suivent ses libellés), la `tete` d'un graphique
    (ses `valeurs` et `contre`, un nombre par point), `rows` (un tableau dont
    `mois` suit les lignes ; une ligne sans mois reste, sauf une ligne TOTAL
    quand des mois sont retirés ou que la période commence avant le premier
    mois de la charge), les `values`/`etats`/`infobulles` des séries, les
    `valeurs` d'un tableau mensuel, et `prevus` — une liste de mois bornée à
    la période, ou un booléen par point (la convention des graphiques,
    `indicesPrevus`) découpé comme les points. Une autre charge revient
    telle quelle."""
    if not isinstance(data, dict) or data.get("periode") is not True \
            or not isinstance(data.get("mois"), list):
        return data
    idx = _indices(data["mois"], debut, fin)
    # Une ligne TOTAL sans mois (précalculée sur TOUS les mois) ne survit pas à
    # une découpe qui retire des mois, ni à une période qui commence avant le
    # premier mois de la charge (« Depuis le début de l'activité »,
    # « Choisir les mois ») : elle mentirait sur la période — elle ne somme que
    # les mois portés.
    rows = data.get("rows")
    premier = min((m for m in data["mois"] if isinstance(m, str) and m), default=None)
    if isinstance(rows, list) and (any(m and i not in idx for i, m in enumerate(data["mois"]))
                                   or (premier and debut < premier)):
        idx = [i for i in idx if data["mois"][i] or not (
            i < len(rows) and isinstance(rows[i], (list, tuple)) and rows[i]
            and re.match(r"\s*TOTAL\b", _tete_de_ligne(rows[i][0]), re.I))]

    def pick(a):
        return [a[i] for i in idx if i < len(a)] if isinstance(a, list) else a
    out = dict(data)
    for cle in ("labels", "mois", "infobulles", "values", "rows"):
        if cle in out:
            out[cle] = pick(out[cle])
    if isinstance(out.get("tete"), dict):
        out["tete"] = dict(out["tete"], **{c: pick(out["tete"][c]) for c in ("valeurs", "contre")
                                           if c in out["tete"]})
    if isinstance(out.get("series"), list):
        out["series"] = [dict(s, **{c: pick(s[c]) for c in ("values", "etats", "infobulles")
                                    if isinstance(s, dict) and c in s})
                         if isinstance(s, dict) else s for s in out["series"]]
    if isinstance(out.get("valeurs"), dict):
        out["valeurs"] = {k: pick(v) for k, v in out["valeurs"].items()}
    if isinstance(out.get("prevus"), list):
        # Un booléen par point se découpe comme les points ; le filtrer comme
        # une liste de mois le viderait, et les mois prévus passeraient pour
        # du réel.
        if any(isinstance(m, bool) for m in out["prevus"]):
            out["prevus"] = pick(out["prevus"])
        else:
            out["prevus"] = [m for m in out["prevus"] if isinstance(m, str) and debut <= m <= fin]
    return out


def choisir(data, debut, fin):
    """La charge à montrer pour (début, fin), tirée d'une charge en cache —
    sans calcul : la valeur canonique (sans ses variantes) si ce sont ses
    bornes, la variante « début:fin », ou la découpe d'une carte mensuelle.
    None : ces bornes ne sont pas précalculées (la route de période les
    calcule), ou la carte ne suit pas la période."""
    if not isinstance(data, dict):
        return None
    if data.get("periode") == "serveur":
        if list(data.get("bornes") or []) == [debut, fin]:
            out = sans_variantes(data)
            if "erreur_periode" in out and "error" not in out:
                out = dict(out)
                out["error"] = out.pop("erreur_periode")
            return out
        v = (data.get("variantes") or {}).get("%s:%s" % (debut, fin))
        return dict(v) if isinstance(v, dict) else None
    if data.get("periode") is True and isinstance(data.get("mois"), list):
        return decouper(data, debut, fin)
    return None


def pour_meta(ctx, root=None):
    """Le bloc `periodes` de `/api/meta` — le calendrier du sélecteur, pour
    que le navigateur et le serveur aient les mêmes bornes, au mois près :
    `{"presets": {nom: [d, f]}, "libelles": {nom: libellé}, "ordre": [noms],
    "defaut": nom, "ouverture", "exercice": [d, f]|None, "canon": [d, f],
    "max_mois", "fenetre": [premier mois, dernier mois]}`."""
    cal = calendrier(root)
    p = presets(ctx, cal)
    defaut = raccourci_defaut(p, cal)
    ex = p.get("exercice")
    libelles = dict(PRESETS)
    if ouverture_bornee(p, cal):
        libelles["ouverture"] = LIBELLE_OUVERTURE_BORNEE
    return {
        "presets": {nom: list(b) for nom, b in p.items()},
        "libelles": libelles,
        "ordre": list(p),
        "defaut": defaut,
        "ouverture": cal.get("ouverture"),
        "exercice": list(ex) if ex else None,
        "canon": list(canon(ctx)),
        "max_mois": MAX_MOIS,
        "fenetre": list(fenetre(ctx, cal)),
    }
