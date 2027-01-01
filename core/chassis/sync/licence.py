"""La clé de licence côté instance — lue et vérifiée SUR PLACE, sans réseau, sans erreur.

Ce module ne décide de rien : il LIT, VÉRIFIE et CLASSE les clés. Le
seul juge est `licence_core.droit` ; la docstring du module
`licence_core` dit ce que la licence arrête et ce qu'elle laisse au
client.

La clé est un JWT standard en sérialisation compacte JWS
(`b64url(en-tête).b64url(charge).b64url(signature)`), émis par le
control plane et signé Ed25519 (`"alg": "EdDSA"`). Elle dit QUI (`sub`,
l'identifiant d'instance), QUEL niveau (`tier`), le dernier jour PAYÉ
(`fin`) et l'instant d'ARRÊT (`exp` = 00:00 UTC du jour `fin + 31` : le
core sert jusqu'au jour `fin + 30` inclus, la grâce d'un mois). La
signature porte sur les octets ASCII `en-tête.charge` TELS QUE REÇUS —
jamais re-sérialisés : deux bibliothèques JSON ne produisent pas les
mêmes octets, et une signature qui dépend de l'ordre des clés casse au
premier changement de version. Le format `dc1.<charge>.<signature>` se
lit encore, depuis l'environnement (et le `.env`) seulement
(`FORMATS_PAR_SOURCE`), sous la même règle d'arrêt.

La clé d'une instance à l'ABONNEMENT dit en plus où il en est
(`abonnement` : le jour où l'essai gratuit se termine, le statut du
prélèvement, le prix par utilisateur). Le cockpit et l'agent en tirent un
RAPPEL (`etat_abonnement`) — jamais un arrêt : l'arrêt est l'`exp`, et lui
seul. Une clé sans cette revendication, ou dont elle ne se lit pas, reste
la clé qu'elle était.

Tout ce qui n'est pas signé (une réponse du control plane, le marqueur, la
base) peut seulement RESTREINDRE — une révocation apprise —, jamais
prolonger ni débloquer : seule une clé signée prolonge, et seule une clé
signée émise APRÈS une révocation la lève. Une révocation est un
PLANCHER (`revoque_cle_iat`) : toute clé émise au plus tard à cet instant
est révoquée, la meilleure clé se choisit parmi les autres (`retenir`),
et aucune réponse ne l'efface — seul un plancher plus haut le remplace.
D'où des fonctions qui répondent toujours et ne lèvent jamais : une clé
malformée vaut « illisible », une révocation sans plancher lisible ne
retire qu'un `dc1.` (`revoquee`).

`CORE_PUBKEYS` : les clés publiques du control plane, par identifiant
(`kid`). Elles descendent avec ce fichier — une rotation de clé est une
release du core comme une autre, et la clé précédente reste listée le
temps que toutes les instances aient synchronisé. La CI charge ce fichier
PAR CHEMIN pour les lire : les imports des modules voisins restent dans
les fonctions. Stdlib uniquement.
"""
import base64
import json
import re
from datetime import date, datetime, time, timedelta, timezone

# kid → clé publique Ed25519 (hex). Clé PUBLIQUE : elle peut vivre ici.
CORE_PUBKEYS = {
    "cp-2026": "a5d019674b4bb32d8a94e4e94291cba31f7e858af1b517bc70444334e2077611",
}

PREFIX = "dc1"
ALG = "EdDSA"
ISS = "doctrine-core"
# La grâce : le core sert encore `GRACE_JOURS` jours après la fin de la
# période payée ; la fenêtre `expiring` couvre les `AVANT_ARRET_JOURS`
# derniers jours avant l'arrêt — ensemble, les jours `fin+1` … `fin+30`.
GRACE_JOURS = 30
AVANT_ARRET_JOURS = 30
# Une horloge locale antérieure à l'émission de plus d'un jour rend la clé
# non valable : un jour de marge pour les fuseaux et les horloges qui
# dérivent, pas davantage.
TOLERANCE_NBF_S = 86400
# Une clé fait quelques centaines d'octets ; au-delà, ce n'en est pas une.
LONGUEUR_MAX = 4096
# Le dernier instant représentable, à la seconde (les instants d'une clé
# sont des secondes epoch) : la borne d'un arrêt qui déborderait — un arrêt
# borné, jamais une exception ni une clé dite illisible.
ARRET_MAX = datetime(9999, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
# L'identifiant d'instance : la règle du control plane (`INSTANCE_ID_RE`),
# appliquée en entier (`fullmatch`).
INSTANCE_ID_RE = re.compile(r"[a-z0-9][a-z0-9_.-]{0,62}")
# Les statuts sous lesquels le core sert ; les autres l'arrêtent.
SERVIS = ("ok", "expiring")
BLOQUANTS = ("expired", "revoked", "unknown")
# Les formats qu'une source peut porter : un `dc1.` ne se lit que de
# l'environnement (et du `.env`) ; le fichier versionné et la base ne
# portent qu'une clé JWT. Une source non nommée (un appel direct) accepte
# les deux.
FORMATS_PAR_SOURCE = {"environnement": ("jwt", "dc1"), "fichier": ("jwt",), "base": ("jwt",)}

# L'abonnement, tel que la clé le dit (`statut`) et tel que le cockpit et
# l'agent le lisent (`etat`) : l'essai court, il est terminé et rien n'est
# souscrit, l'abonnement est en cours, son dernier prélèvement a échoué.
# Seuls les deux états de `ETATS_A_RAPPELER` se rappellent — aucun n'arrête.
STATUTS_ABONNEMENT = ("aucun", "actif", "en_echec")
ETATS_ABONNEMENT = ("essai", "a_souscrire", "actif", "en_echec")
ETATS_A_RAPPELER = ("a_souscrire", "en_echec")
# Un prix par utilisateur au-delà n'en est pas un (centimes, hors taxes).
PRIX_MAX = 10000000
# La contribution mensuelle d'une licence particulière, telle que la clé la dit
# (`demande`, `statut`) et telle que le cockpit la lit (`etat`) : la question
# viendra à son jour, elle est posée, un montant se reconduit, ou son dernier
# prélèvement a échoué. Aucun de ces états n'arrête rien : l'arrêt est celui
# de la clé.
ETATS_CONTRIBUTION = ("a_venir", "a_choisir", "actif", "en_echec")

# Les raisons d'une clé non valable — les mêmes mots dans le refus du
# cockpit, le verdict du juge et le message du marqueur.
RAISON_ABSENTE = "aucune clé enregistrée"
RAISON_ILLISIBLE = "clé de licence illisible"
RAISON_SIGNATURE = "signature de la clé invalide (signataire inconnu)"
RAISON_INSTANCE = "clé d'une autre instance (%s)"
RAISON_HORLOGE = "horloge du poste antérieure à l'émission de la clé"

_SEGMENT = re.compile(r"[A-Za-z0-9_-]+")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
# Une vérification coûte quelques millisecondes en Python pur, et le juge
# la refait à chaque expiration de son cache : le résultat d'une même clé
# sous une même clé publique ne change pas, il se garde (borné).
_VERIFIEES = {}
_VERIFIEES_MAX = 128


# ── lecture ─────────────────────────────────────────────────────────────────

def _b64url(segment):
    """Les octets d'un segment base64url SANS `=` ; `ValueError` sur tout
    autre caractère — `urlsafe_b64decode` en ignorerait certains en
    silence, et deux lectures d'un même texte doivent rendre les mêmes
    octets."""
    if not isinstance(segment, str) or not _SEGMENT.fullmatch(segment):
        raise ValueError("segment base64url invalide")
    return base64.urlsafe_b64decode((segment + "=" * (-len(segment) % 4)).encode("ascii"))


def _sans_doublon(paires):
    """Un objet JSON dont une clé est répétée n'est pas lisible : deux
    lecteurs ne retiendraient pas la même valeur."""
    out = {}
    for k, v in paires:
        if k in out:
            raise ValueError("clé JSON répétée")
        out[k] = v
    return out


def _objet(octets):
    """L'objet JSON d'un segment, ou None."""
    try:
        data = json.loads(octets.decode("utf-8"), object_pairs_hook=_sans_doublon)
    except Exception:  # noqa: BLE001 — UTF-8 ou JSON invalides : illisible
        return None
    return data if isinstance(data, dict) else None


def _segments(cle):
    """`(format, [segments])` d'une clé bien découpée, ou None."""
    if not isinstance(cle, str):
        return None
    cle = cle.strip()
    if not cle or len(cle) > LONGUEUR_MAX:
        return None
    parts = cle.split(".")
    if len(parts) != 3:
        return None
    if parts[0] == PREFIX:
        return "dc1", parts
    return "jwt", parts


def _split(token):
    """(octets de la charge, octets de la signature) d'un jeton `dc1.`, ou
    None s'il est malformé."""
    seg = _segments(token)
    if seg is None or seg[0] != "dc1":
        return None
    try:
        return _b64url(seg[1][1]), _b64url(seg[1][2])
    except Exception:  # noqa: BLE001 — base64 invalide = jeton malformé
        return None


def parse(token):
    """La charge BRUTE de la clé (dict) — celle d'un `dc1.`, ou les
    revendications d'un JWT —, ou None si elle est malformée. Ne vérifie
    ni la signature ni les champs : `lire` normalise, `verify` vérifie."""
    seg = _segments(token)
    if seg is None:
        return None
    try:
        octets = _b64url(seg[1][1])
    except Exception:  # noqa: BLE001
        return None
    return _objet(octets)


def _entier(v):
    """Un entier JSON, jamais un booléen (`True` est un `int` en Python)."""
    return isinstance(v, int) and not isinstance(v, bool)


def _date_iso(v):
    """`AAAA-MM-JJ` exactement → date, sinon None — la forme seule : selon la
    version de Python, `fromisoformat` lit aussi une semaine (`2027-W11-1`)."""
    if not isinstance(v, str) or not _DATE.fullmatch(v):
        return None
    try:
        return date.fromisoformat(v)
    except ValueError:
        return None


def _instant(s):
    """Secondes epoch → datetime UTC, ou None hors de l'intervalle lisible.
    Par l'arithmétique des dates et non `fromtimestamp`, qui dépend de la
    plateforme (sa borne n'est pas la même partout) : un même jeton se lit
    pareil sur chaque poste, jusqu'à `ARRET_MAX` compris."""
    try:
        return _EPOCH + timedelta(seconds=s)
    except (OverflowError, OSError, ValueError, TypeError):
        return None


def _minuit(d):
    return datetime.combine(d, time(0), tzinfo=timezone.utc)


def _instance_conforme(v):
    return isinstance(v, str) and INSTANCE_ID_RE.fullmatch(v) is not None


def _abonnement(v):
    """La revendication `abonnement` d'une clé, normalisée — `{"essai"
    (date, ou None : l'essai n'a pas commencé), "statut"
    (`STATUTS_ABONNEMENT`), "prix" (centimes hors taxes par utilisateur et
    par mois, ou None)}` —, ou None : la clé n'en porte pas, ou elle ne se
    lit pas. Jamais d'exception."""
    if not isinstance(v, dict) or v.get("statut") not in STATUTS_ABONNEMENT:
        return None
    essai = v.get("essai")
    jour = _date_iso(essai)
    if essai is not None and jour is None:
        return None
    prix = v.get("prix")
    return {"essai": jour, "statut": v["statut"],
            "prix": prix if _entier(prix) and 0 < prix <= PRIX_MAX else None}


def etat_abonnement(abonnement, maintenant=None):
    """Où en est l'abonnement à l'instant `maintenant` — `{"etat"
    (`ETATS_ABONNEMENT`), "statut", "essai_fin" (AAAA-MM-JJ, ou None),
    "jours_essai" (les jours d'essai qui restent, ou None hors de l'essai),
    "jours_depuis" (les jours écoulés depuis la fin de l'essai quand rien
    n'est souscrit — 0 le jour où il se termine —, ou None),
    "prix" (centimes, ou None)}` —, ou None sans abonnement. `abonnement` :
    la revendication normalisée d'une clé (`lire(...)["abonnement"]`), ou sa
    forme écrite (`{"statut", "essai_fin", "prix"}` : le bloc du marqueur,
    un verdict gardé).

    L'essai se termine le jour `essai` : ce jour-là, et ensuite, il n'y a
    plus d'essai — `a_souscrire` tant que rien n'est souscrit. Le jour se
    lit en UTC, comme l'arrêt. Un essai sans date n'a pas commencé : `essai`,
    sans décompte. Jamais d'exception."""
    try:
        if not isinstance(abonnement, dict) or abonnement.get("statut") not in STATUTS_ABONNEMENT:
            return None
        statut = abonnement["statut"]
        essai = abonnement.get("essai", abonnement.get("essai_fin"))
        if isinstance(essai, datetime):
            essai = essai.date()
        if not isinstance(essai, date):
            essai = _date_iso(essai)
        prix = abonnement.get("prix")
        prix = prix if _entier(prix) and 0 < prix <= PRIX_MAX else None
        jours = depuis = None
        if statut != "aucun":
            etat = statut
        elif essai is None:
            etat = "essai"
        else:
            reste = (essai - _maintenant(maintenant).date()).days
            etat = "essai" if reste > 0 else "a_souscrire"
            jours = reste if reste > 0 else None
            depuis = -reste if reste <= 0 else None
        return {"etat": etat, "statut": statut,
                "essai_fin": essai.isoformat() if essai is not None else None,
                "jours_essai": jours, "jours_depuis": depuis, "prix": prix}
    except Exception:  # noqa: BLE001 — un rappel qui ne se calcule pas se tait
        return None


def _contribution(v):
    """La revendication `contribution` d'une clé, normalisée — `{"demande"
    (date, ou None : aucune question à venir), "statut"
    (`STATUTS_ABONNEMENT`)}` —, ou None : la clé n'en porte pas, ou elle ne
    se lit pas. Jamais un montant : la clé est versionnée dans le dépôt.
    Jamais d'exception."""
    if not isinstance(v, dict) or v.get("statut") not in STATUTS_ABONNEMENT:
        return None
    demande = v.get("demande")
    jour = _date_iso(demande)
    if demande is not None and jour is None:
        return None
    return {"demande": jour, "statut": v["statut"]}


def etat_contribution(contribution, maintenant=None):
    """Où en est la contribution à l'instant `maintenant` — `{"etat"
    (`ETATS_CONTRIBUTION`), "statut", "demande" (AAAA-MM-JJ, le jour de la
    question, ou None)}` —, ou None sans contribution. `contribution` : la
    revendication normalisée d'une clé, ou sa forme écrite (un verdict
    gardé). La question se pose le jour `demande`, lu en UTC comme l'arrêt ;
    sans date et sans prélèvement, rien n'est demandé. Jamais d'exception."""
    try:
        if not isinstance(contribution, dict) \
                or contribution.get("statut") not in STATUTS_ABONNEMENT:
            return None
        statut, demande = contribution["statut"], contribution.get("demande")
        if isinstance(demande, datetime):
            demande = demande.date()
        if not isinstance(demande, date):
            demande = _date_iso(demande)
        if statut != "aucun":
            etat = statut
        elif demande is not None and demande <= _maintenant(maintenant).date():
            etat = "a_choisir"
        else:
            etat = "a_venir"
        return {"etat": etat, "statut": statut,
                "demande": demande.isoformat() if demande is not None else None}
    except Exception:  # noqa: BLE001 — une question qui ne se calcule pas se tait
        return None


def prix_en_euros(centimes):
    """« 12 € » ou « 12,50 € » d'un prix en centimes (None → None)."""
    if not _entier(centimes) or centimes < 0:
        return None
    entiers, reste = divmod(centimes, 100)
    return "%d €" % entiers if not reste else "%d,%02d €" % (entiers, reste)


def arret_de(fin):
    """L'instant d'ARRÊT d'une période payée jusqu'au jour `fin` (date ou
    `AAAA-MM-JJ`) : 00:00:00 UTC du jour `fin + GRACE_JOURS + 1` — le core
    sert jusqu'au jour `fin + GRACE_JOURS` inclus. Une fin si proche de la
    dernière date représentable que l'arrêt déborderait donne `ARRET_MAX` :
    un arrêt borné, jamais une exception. None si `fin` ne se lit pas."""
    if isinstance(fin, datetime):
        fin = fin.date()
    if not isinstance(fin, date):
        fin = _date_iso(fin)
    if fin is None:
        return None
    try:
        return _minuit(fin + timedelta(days=GRACE_JOURS + 1))
    except OverflowError:
        return ARRET_MAX


def _lire_jwt(parts):
    try:
        entete, charge = _b64url(parts[0]), _b64url(parts[1])
        if len(_b64url(parts[2])) != 64:
            return None
    except Exception:  # noqa: BLE001
        return None
    h, p = _objet(entete), _objet(charge)
    if h is None or p is None:
        return None
    # `alg` EXACTEMENT EdDSA : ni `none`, ni HS256 (qui se « vérifierait »
    # avec la clé publique prise pour un secret), ni une casse voisine.
    if h.get("alg") != ALG or ("typ" in h and h.get("typ") != "JWT"):
        return None
    # `crit` nomme des extensions que le lecteur DOIT comprendre (RFC 7515
    # § 4.1.11) : on n'en comprend aucune.
    if "crit" in h or not isinstance(h.get("kid"), str) or not h["kid"]:
        return None
    if p.get("iss") != ISS or not _instance_conforme(p.get("sub")):
        return None
    if not all(_entier(p.get(k)) for k in ("exp", "iat", "nbf")):
        return None
    fin = _date_iso(p.get("fin"))
    if fin is None or not isinstance(p.get("tier"), str):
        return None
    arret, iat, nbf = _instant(p["exp"]), _instant(p["iat"]), _instant(p["nbf"])
    if arret is None or iat is None or nbf is None:
        return None
    info = {"format": "jwt", "instance_id": p["sub"], "tier": p["tier"], "fin": fin,
            "arret": arret, "iat": iat, "nbf": nbf,
            "jti": p.get("jti") if isinstance(p.get("jti"), str) else None,
            "kid": h["kid"]}
    # L'abonnement, quand la clé en est une : absent de toute autre clé.
    abonnement = _abonnement(p.get("abonnement"))
    if abonnement is not None:
        info["abonnement"] = abonnement
    contribution = _contribution(p.get("contribution"))
    if contribution is not None:
        info["contribution"] = contribution
    return info


def _lire_dc1(token):
    p = parse(token)
    if p is None or _split(token) is None:
        return None
    if not _instance_conforme(p.get("iid")) or not isinstance(p.get("tier"), str):
        return None
    if not isinstance(p.get("kid"), str) or not p["kid"]:
        return None
    fin, emis = _date_iso(p.get("exp")), _date_iso(p.get("iat"))
    if fin is None or emis is None:
        return None
    arret = arret_de(fin)
    if arret is None:
        return None
    return {"format": "dc1", "instance_id": p["iid"], "tier": p["tier"], "fin": fin,
            "arret": arret, "iat": _minuit(emis), "nbf": None, "jti": None, "kid": p["kid"]}


def lire(cle):
    """La forme normalisée d'une clé, SANS vérifier sa signature :
    `{"format": "jwt"|"dc1", "instance_id", "tier", "fin" (date), "arret"
    (datetime UTC), "iat" (datetime UTC), "nbf" (datetime UTC|None),
    "jti", "kid"}` — plus `"abonnement"` (`_abonnement`) ou
    `"contribution"` (`_contribution`) quand la clé en porte — ou None si
    elle est illisible (découpage, base64url, en-tête, `alg`, `typ`, `kid`,
    `iss`, `sub`, dates). Jamais d'exception."""
    try:
        seg = _segments(cle)
        if seg is None:
            return None
        return _lire_dc1(cle) if seg[0] == "dc1" else _lire_jwt(seg[1])
    except Exception:  # noqa: BLE001 — une entrée exotique est illisible, jamais une erreur
        return None


# ── vérification ────────────────────────────────────────────────────────────

def verify(cle, pubkeys=None):
    """Vrai si la clé (JWT ou `dc1.`) est lisible et que sa signature est
    valide sous la clé publique de son `kid` dans `pubkeys` (défaut :
    `CORE_PUBKEYS`). Jamais d'exception."""
    try:
        info = lire(cle)
        if info is None:
            return False
        keys = CORE_PUBKEYS if pubkeys is None else pubkeys
        hexkey = keys.get(info["kid"]) if isinstance(keys, dict) else None
        if not isinstance(hexkey, str) or not hexkey:
            return False
        memo = (cle.strip(), hexkey)
        if memo in _VERIFIEES:
            return _VERIFIEES[memo]
        pub = bytes.fromhex(hexkey)
        parts = cle.strip().split(".")
        if info["format"] == "dc1":
            message, signature = _split(cle)
        else:
            message, signature = (parts[0] + "." + parts[1]).encode("ascii"), _b64url(parts[2])
        from . import ed25519
        ok = ed25519.verify(pub, message, signature)
        if len(_VERIFIEES) >= _VERIFIEES_MAX:
            _VERIFIEES.clear()
        _VERIFIEES[memo] = ok
        return ok
    except Exception:  # noqa: BLE001 — hex invalide, entrée exotique : jamais valide
        return False


def _maintenant(m=None):
    """L'instant de référence, en UTC : maintenant si None ; une date vaut
    son 00:00 UTC ; un datetime naïf est lu en UTC."""
    if m is None:
        return datetime.now(timezone.utc)
    if isinstance(m, datetime):
        return m.replace(tzinfo=timezone.utc) if m.tzinfo is None else m.astimezone(timezone.utc)
    if isinstance(m, date):
        return _minuit(m)
    d = _date_iso(str(m)[:10])
    return _minuit(d) if d else datetime.now(timezone.utc)


def instant(m=None):
    """L'instant de référence d'un jugement, en UTC aware (maintenant si
    None ; une date vaut son 00:00 UTC ; un datetime naïf se lit en UTC) —
    celui que les fonctions de ce module appliquent, pour qu'un appelant
    juge toutes ses clés au même instant."""
    return _maintenant(m)


def valable(cle, instance_id=None, pubkeys=None, maintenant=None, formats=None):
    """`(info, None)` pour une clé VALABLE — lisible, d'un format permis
    (`formats`, tous si None), signée par Naolytics, de l'instance attendue
    (`instance_id`, toute instance si None), et dont l'émission n'est pas
    dans le futur de l'horloge du poste (`nbf` moins `TOLERANCE_NBF_S`) —,
    sinon `(None, raison)`, la raison dans les mots du refus. Une clé
    EXPIRÉE est valable : elle donne `expired`, pas `unknown`. Jamais
    d'exception."""
    try:
        info = lire(cle)
        if info is None or (formats is not None and info["format"] not in formats):
            return None, RAISON_ILLISIBLE
        if not verify(cle, pubkeys):
            return None, RAISON_SIGNATURE
        if instance_id and info["instance_id"] != instance_id:
            return None, RAISON_INSTANCE % info["instance_id"]
        nbf = info["nbf"]
        if nbf is not None and _maintenant(maintenant) < nbf - timedelta(seconds=TOLERANCE_NBF_S):
            return None, RAISON_HORLOGE
        return info, None
    except Exception:  # noqa: BLE001
        return None, RAISON_ILLISIBLE


def rang(info):
    """L'ordre des clés valables : l'arrêt le plus tardif, puis un JWT
    avant un `dc1.`, puis l'émission la plus récente."""
    return (info["arret"], info["format"] == "jwt", info["iat"])


def _valables(cles, instance_id=None, pubkeys=None, maintenant=None):
    """`([(cle, info, source)], raison)` : les clés VALABLES de `cles` (une
    liste de `(cle, source)`, ou de clés seules), dans leur ordre, et la
    raison de la première qui ne l'est pas (None si toutes le sont). Le
    format permis dépend de la source (`FORMATS_PAR_SOURCE`)."""
    out, raison = [], None
    for element in cles or ():
        cle, source = (element, None) if isinstance(element, str) else tuple(element)[:2]
        if cle is None:
            continue
        formats = FORMATS_PAR_SOURCE.get(source) if source is not None else None
        info, pourquoi = valable(cle, instance_id, pubkeys, maintenant, formats)
        if info is None:
            raison = raison or pourquoi
            continue
        out.append((cle.strip(), info, source))
    return out, raison


def _la_meilleure(valides):
    """La valable de plus grand `rang` parmi `[(cle, info, source)]` — à
    égalité, la première listée —, ou None."""
    gagnant = None
    for v in valides:
        if gagnant is None or rang(v[1]) > rang(gagnant[1]):
            gagnant = v
    return gagnant


def meilleure(cles, instance_id=None, pubkeys=None, maintenant=None):
    """`(cle, info, source, None)` : parmi `cles` — une liste de `(cle,
    source)` —, la VALABLE de plus grand `rang` (à égalité, la première
    listée) ; `(None, None, None, raison)` si aucune ne l'est, la raison de
    la première clé présente, ou `RAISON_ABSENTE`. Le format permis dépend
    de la source (`FORMATS_PAR_SOURCE`). Ne tient compte d'aucune
    révocation : c'est la clé qui IDENTIFIE l'instance (le `Bearer`) ; la
    clé qui SERT se choisit par `retenir`. Jamais d'exception."""
    try:
        valides, raison = _valables(cles, instance_id, pubkeys, maintenant)
        gagnant = _la_meilleure(valides)
        if gagnant is not None:
            return gagnant[0], gagnant[1], gagnant[2], None
        return None, None, None, raison or RAISON_ABSENTE
    except Exception:  # noqa: BLE001
        return None, None, None, RAISON_ILLISIBLE


def retenir(cles, instance_id=None, pubkeys=None, maintenant=None, revocations=None):
    """`(cle, info, source, raison, revoquee)` : la clé qui DÉCIDE du statut.
    Parmi les clés valables de `cles`, la meilleure (`rang`) que
    n'atteint aucune des `revocations` (un enregistrement, ou une liste :
    le bloc `licence` du marqueur, celui d'`instance_state`) — une clé
    révoquée ne revient jamais par son arrêt plus tardif : un client révoqué
    puis rétabli sur une période plus courte sert sous la clé neuve, pas
    sous l'ancienne, plus longue. Si TOUTES les clés valables sont
    révoquées : la meilleure d'entre elles, `revoquee` vrai (le statut est
    `revoked`, la clé reste dite). Aucune valable : `(None, None, None,
    raison, False)`. Jamais d'exception."""
    try:
        valides, raison = _valables(cles, instance_id, pubkeys, maintenant)
        recs = _enregistrements(revocations)
        vivantes = [v for v in valides if not any(revoquee(r, v[1]) for r in recs)]
        gagnant = _la_meilleure(vivantes)
        if gagnant is not None:
            return gagnant[0], gagnant[1], gagnant[2], None, False
        gagnant = _la_meilleure(valides)
        if gagnant is not None:
            return gagnant[0], gagnant[1], gagnant[2], None, True
        return None, None, None, raison or RAISON_ABSENTE, False
    except Exception:  # noqa: BLE001
        return None, None, None, RAISON_ILLISIBLE, False


def remplace(info, autre, revocations=None):
    """Vrai si la clé `info` doit prendre la place de la clé `autre` là où
    une seule se range (le fichier, la base) : `autre` absente ou RÉVOQUÉE,
    ou d'un `rang` plus petit — jamais une clé révoquée elle-même. Sans
    cette règle, une clé ancienne et révoquée d'arrêt plus tardif garderait
    la place de la clé neuve qui lève la révocation. Jamais d'exception."""
    try:
        recs = _enregistrements(revocations)
        if not isinstance(info, dict) or any(revoquee(r, info) for r in recs):
            return False
        if not isinstance(autre, dict) or any(revoquee(r, autre) for r in recs):
            return True
        return rang(info) > rang(autre)
    except Exception:  # noqa: BLE001
        return False


# ── statuts, messages ───────────────────────────────────────────────────────

def statut(info, maintenant=None):
    """`ok` jusqu'au jour `fin` inclus (avant `arret − AVANT_ARRET_JOURS`),
    `expiring` pendant la grâce (jusqu'à `arret` exclu), `expired` ensuite ;
    `unknown` sans clé lisible. La révocation n'est pas dans la clé : le
    juge l'ajoute (`revoquee`)."""
    try:
        arret = info["arret"]
        now = _maintenant(maintenant)
        if now < arret - timedelta(days=AVANT_ARRET_JOURS):
            return "ok"
        if now < arret:
            return "expiring"
        return "expired"
    except Exception:  # noqa: BLE001
        return "unknown"


def iso(instant):
    """`AAAA-MM-JJTHH:MM:SSZ` d'un datetime UTC (None → None)."""
    if instant is None:
        return None
    return _maintenant(instant).strftime("%Y-%m-%dT%H:%M:%SZ")


def dernier_jour(info):
    """Le dernier jour servi : la veille de l'arrêt (`arret − 1 s`)."""
    return (info["arret"] - timedelta(seconds=1)).date()


def jours_restants(info, maintenant=None):
    """Les jours ENTIERS avant l'arrêt — 0 le dernier jour, négatif après."""
    return (info["arret"] - _maintenant(maintenant)) // timedelta(days=1)


def message_abonnement(etat):
    """La phrase d'un état d'abonnement (`etat_abonnement`), ou None sans
    abonnement : jamais une « période payée » — pendant l'essai, rien ne
    l'est —, ni une « licence valide » quand le contrat demande de payer pour
    continuer. Un rappel : rien, ici, n'annonce un arrêt."""
    if not isinstance(etat, dict):
        return None
    fin, prix = etat.get("essai_fin"), prix_en_euros(etat.get("prix"))
    tarif = (" (%s HT par utilisateur et par mois)" % prix) if prix else ""
    if etat.get("etat") == "essai":
        if not fin:
            return "licence valide : essai gratuit"
        return "licence valide : essai gratuit jusqu'au %s" % fin
    if etat.get("etat") == "a_souscrire" and prix is None:
        # Sans prix dans la clé, l'abonnement se prépare avec l'éditeur : la
        # page Licence dit comment.
        return ("essai gratuit terminé le %s ; pour continuer, un superadmin trouve la marche à "
                "suivre dans le cockpit (Administration › Licence)" % fin)
    if etat.get("etat") == "a_souscrire":
        return ("abonnement à souscrire : l'essai gratuit a pris fin le %s ; pour continuer, "
                "un superadmin souscrit l'abonnement%s dans le cockpit (Administration › "
                "Licence)" % (fin, tarif))
    if etat.get("etat") == "en_echec":
        return ("paiement à mettre à jour : le dernier prélèvement de l'abonnement a échoué ; un "
                "superadmin met à jour le moyen de paiement dans le cockpit (Administration › "
                "Licence)")
    return "licence valide : abonnement en cours%s" % tarif


def periode_dite(fin, abonnement=None, maintenant=None):
    """Ce que couvre une clé qui sert, en quelques mots : « valable jusqu'au
    AAAA-MM-JJ » — jamais « payée » — ou, quand la clé est celle d'un
    abonnement, où il en est. `fin` : la fin de période (date ou AAAA-MM-JJ) ;
    `abonnement` : ce que lit `etat_abonnement` (la revendication d'une clé,
    le bloc du marqueur). Pour une ligne de journal, un commit, un résumé —
    jamais un jugement."""
    etat = etat_abonnement(abonnement, maintenant)
    if etat is None:
        return "valable jusqu'au %s" % (fin.isoformat() if isinstance(fin, date) else fin)
    if etat["etat"] == "essai":
        return ("essai gratuit jusqu'au %s" % etat["essai_fin"] if etat["essai_fin"]
                else "essai gratuit")
    if etat["etat"] == "a_souscrire":
        return "essai gratuit terminé le %s%s" % (
            etat["essai_fin"], "" if etat["prix"] is None else ", abonnement à souscrire")
    if etat["etat"] == "en_echec":
        return "abonnement en cours, dernier prélèvement en échec"
    return "abonnement en cours"


def rappel_abonnement(etat):
    """Ce que l'agent rappelle à l'utilisateur quand l'abonnement est à
    rappeler (`ETATS_A_RAPPELER`) — `{"message", "todo"}`, comme un constat
    du harnais —, ou None : un essai en cours, un abonnement actif, une
    licence sans abonnement ne rappellent rien. `etat` : `etat_abonnement`.

    Le même rappel partout où l'agent modifie : après une écriture par le
    MCP (`licence_core.rappel_mcp`), à chaque commit (le harnais, règle
    `abonnement`), à la reprise d'une session. Jamais un refus : ce qui
    vient d'être fait reste fait, et l'agent propose seulement."""
    if not isinstance(etat, dict) or etat.get("etat") not in ETATS_A_RAPPELER:
        return None
    if etat["etat"] == "en_echec":
        return {"message": "le dernier prélèvement de l'abonnement a échoué",
                "todo": "dis-le à l'utilisateur : un superadmin met le moyen de paiement à jour "
                        "dans le cockpit (Administration › Licence) ; ne refuse ni ne retarde "
                        "rien pour cela"}
    prix = prix_en_euros(etat.get("prix"))
    if prix is None:
        # L'abonnement se prépare avec l'éditeur : rien ne se souscrit d'ici.
        return {"message": "l'essai gratuit a pris fin le %s" % etat.get("essai_fin"),
                "todo": "dis-le à l'utilisateur : pour continuer, un superadmin trouve la marche à "
                        "suivre dans le cockpit (Administration › Licence) ; tu ne souscris rien "
                        "toi-même, et tu ne refuses ni ne retardes rien pour cela"}
    return {"message": "l'essai gratuit a pris fin le %s et l'abonnement n'est pas souscrit (%s HT "
                       "par utilisateur et par mois)" % (etat.get("essai_fin"), prix),
            "todo": "dis à l'utilisateur que la licence demande de souscrire l'abonnement pour "
                    "continuer : un superadmin le fait dans le cockpit (Administration › "
                    "Licence) ; tu ne le souscris jamais toi-même, et tu ne refuses ni ne "
                    "retardes rien pour cela"}


def _jours_dits(n):
    return "%d jour%s" % (n, "s" if n > 1 else "")


def message(st, info=None, raison=None, maintenant=None):
    """Le message d'un statut, dans les mots que reprennent le cockpit, le
    MCP, les CLI et le marqueur. Jamais la clé, ni le nom du logiciel : tout
    compte lit ces phrases, et seul un superadmin lit ce nom. Une clé
    d'abonnement dit où il en est (`message_abonnement`) plutôt que sa
    période."""
    if st == "revoked":
        return ("licence révoquée : le cockpit, le MCP et les calculs sont suspendus ; vos "
                "données restent accessibles")
    if st in ("ok", "expiring", "expired") and isinstance(info, dict):
        abonnement = etat_abonnement(info.get("abonnement"), maintenant)
        if st == "ok" and abonnement is not None:
            return message_abonnement(abonnement)
        if st == "ok":
            return "licence valide jusqu'au %s" % info["fin"].isoformat()
        if st == "expiring" and abonnement is not None:
            return ("licence à renouveler : sa clé a pris fin le %s sans se renouveler ; le "
                    "cockpit, le MCP et les calculs s'arrêtent après le %s (%s)"
                    % (info["fin"].isoformat(), dernier_jour(info).isoformat(),
                       _jours_dits(jours_restants(info, maintenant))))
        if st == "expiring":
            return ("licence à renouveler : sa période a pris fin le %s ; le cockpit, le MCP et "
                    "les calculs s'arrêtent après le %s (%s)"
                    % (info["fin"].isoformat(), dernier_jour(info).isoformat(),
                       _jours_dits(jours_restants(info, maintenant))))
        return ("licence expirée depuis le %s : le cockpit, le MCP et les calculs sont suspendus "
                "tant qu'une nouvelle clé de licence n'est pas enregistrée ; vos données restent "
                "accessibles" % info["arret"].date().isoformat())
    return ("aucune clé de licence valable pour cette instance (%s) : le cockpit, le MCP et les "
            "calculs sont suspendus tant qu'une clé valable n'est pas enregistrée ; vos données "
            "restent accessibles" % (raison or RAISON_ABSENTE))


# ── la révocation (apprise du control plane, jamais signée) ─────────────────

def _epoch(instant):
    return int(instant.timestamp())


def _enregistrements(precedent):
    """Les enregistrements d'un `precedent` — un bloc, une liste de blocs, ou
    None —, les seuls dictionnaires."""
    if isinstance(precedent, dict):
        return [precedent]
    if isinstance(precedent, (list, tuple)):
        return [r for r in precedent if isinstance(r, dict)]
    return []


def plancher(precedent):
    """Le plancher de révocation le plus haut (`revoque_cle_iat`, secondes
    epoch) d'un enregistrement ou d'une liste d'enregistrements, quel que
    soit leur statut — une révocation levée par une clé neuve garde son
    plancher : il retient les clés d'avant —, ou None."""
    bornes = [r["revoque_cle_iat"] for r in _enregistrements(precedent)
              if _entier(r.get("revoque_cle_iat"))]
    return max(bornes) if bornes else None


def restreint(enregistrement):
    """Vrai si l'enregistrement porte une révocation, appliquée ou levée :
    un plancher, ou un `revoked` sans plancher."""
    return isinstance(enregistrement, dict) and (
        _entier(enregistrement.get("revoque_cle_iat"))
        or enregistrement.get("status") == "revoked")


def _iat_valable(cle, instance_id, pubkeys):
    """L'`iat` epoch d'une clé SIGNÉE par Naolytics et de l'instance attendue
    (toute instance si None), ou None — l'horloge n'y compte pas : une clé
    d'émission future pour ce poste n'en a pas moins été émise avant la
    révocation, et le plancher doit la retenir."""
    info = lire(cle)
    if info is None or not verify(cle, pubkeys):
        return None
    if instance_id and info["instance_id"] != instance_id:
        return None
    return _epoch(info["iat"])


def revocation(cle=None, maintenant=None, revoque_le=None, precedent=None, instance_id=None,
               pubkeys=None):
    """L'enregistrement d'une révocation apprise du control plane :
    `{"status": "revoked", "revoque_cle_iat": <plancher>, "checked_at"}`.
    Jamais la clé elle-même.

    Le plancher : le PLUS GRAND de `revoque_le` (l'instant de la réponse
    qui dit `revoked`, à l'horloge du control plane — il n'émet jamais de
    clé pour une instance révoquée : toute clé d'`iat` inférieur est
    d'avant) et de l'`iat` de TOUTES les clés valables de l'instance que
    l'enregistreur connaît (`cle` : une clé, ou une liste de clés ou de
    `(cle, source)` — le fichier, l'environnement, la base méta quand il
    l'a, la clé présentée). Une clé plus récente rangée en base, que le
    `Bearer` n'était pas, est donc révoquée elle aussi. `revoque_le` ne
    compte que s'il n'est pas dans le futur de l'horloge du poste (au-delà
    de `TOLERANCE_NBF_S`) : une valeur absurde ne condamne pas d'avance les
    clés à venir.

    `precedent` (un bloc ou une liste) : la révocation déjà apprise. Son
    plancher ne descend jamais ; quand une révocation EN COURS (`revoked`)
    porte déjà le plus haut et couvre toutes les clés connues, il reste TEL
    QUEL — une révocation qui dure ne réécrit rien, alors que chaque
    réponse porte un `revoque_le` nouveau. Une révocation levée depuis (un
    plancher sous un autre statut) se rapprend en entier. Sans clé lisible
    ni `revoque_le` ni plancher : un enregistrement sans borne, qui ne
    retire qu'un `dc1.` (`revoquee`)."""
    rec = {"status": "revoked"}
    try:
        elements = cle if isinstance(cle, (list, tuple)) else [cle]
        iats = []
        for element in elements:
            c = element if isinstance(element, str) or element is None else tuple(element)[0]
            if c:
                iat = _iat_valable(c, instance_id, pubkeys)
                if iat is not None:
                    iats.append(iat)
        avant = plancher(precedent)
        en_cours = plancher([r for r in _enregistrements(precedent)
                             if r.get("status") == "revoked"])
        if en_cours is not None and en_cours == avant and (not iats or avant >= max(iats)):
            borne = avant
        else:
            candidats = list(iats) + ([avant] if avant is not None else [])
            limite = _epoch(datetime.now(timezone.utc)) + TOLERANCE_NBF_S
            if _entier(revoque_le) and 0 < revoque_le <= limite:
                candidats.append(revoque_le)
            borne = max(candidats) if candidats else None
        if borne is not None:
            rec["revoque_cle_iat"] = borne
    except Exception:  # noqa: BLE001 — l'enregistrement reste, sans borne : il ne retire qu'un `dc1.`
        rec.pop("revoque_cle_iat", None)
    rec["checked_at"] = iso(_maintenant(maintenant))
    return rec


def revoquee(enregistrement, info):
    """Vrai si l'enregistrement (le bloc `licence` du marqueur, ou celui
    d'`instance_state`) révoque la clé `info` : elle a été émise au plus
    tard à son plancher (`revoque_cle_iat`). Une clé émise APRÈS — un
    renouvellement, qui lève la révocation côté serveur — n'est pas
    atteinte ; le plancher, lui, reste, quel que soit le statut du bloc :
    une révocation levée retient toujours les clés d'avant. Sans plancher
    lisible, un `revoked` ne s'applique qu'à un `dc1.`. Un enregistrement
    ne fait que retirer des clés."""
    try:
        if not isinstance(enregistrement, dict) or not isinstance(info, dict):
            return False
        borne = enregistrement.get("revoque_cle_iat")
        if _entier(borne):
            return _epoch(info["iat"]) <= borne
        if enregistrement.get("status") != "revoked":
            return False
        return info.get("format") == "dc1"
    except Exception:  # noqa: BLE001 — exotique : rien n'est retiré
        return False


# ── le bloc du marqueur ─────────────────────────────────────────────────────

def evaluate(cles, today=None, pubkeys=None, now=None, instance_id=None, source=None,
             precedent=None):
    """Le bloc `licence` du marqueur `.doctrine-core.json`, calculé hors
    ligne : `{"instance_id", "tier", "expires" (la fin de période,
    AAAA-MM-JJ), "arret" (AAAA-MM-JJTHH:MM:SSZ), "status", "format",
    "source", "checked_at", "message"}` — plus, quand la clé est celle d'un
    abonnement, `"abonnement": {"statut", "essai_fin", "prix"}` : ce que la
    clé en dit, sans rien qui dépende de l'heure (l'état se juge à la
    lecture, `etat_abonnement`) — et `revoque_cle_iat` dès qu'une
    révocation a été apprise : `precedent` (le bloc précédent du marqueur,
    ou une liste de blocs — le marqueur, `instance_state` —, dont seule la
    révocation compte (`revoquee`)) en donne le plancher le plus haut,
    qui reste dans le bloc une fois levé.

    `cles` : une clé (str ou None, de source `source`) ou une liste de
    `(cle, source)`, dont la meilleure clé non révoquée est retenue
    (`retenir`) — toutes révoquées : `revoked` ; `instance_id` : l'instance
    attendue. Le statut se juge à `today` (une date) ou à `now` (défaut :
    maintenant), qui date aussi `checked_at`. Sans clé valable : `unknown`,
    avec la raison dans le message. Jamais d'exception, jamais la clé."""
    try:
        instant = _maintenant(today if today is not None else now)
        checked = iso(_maintenant(now))
    except Exception:  # noqa: BLE001
        instant = checked = None
    bloc = {"instance_id": instance_id or None, "tier": None, "expires": None, "arret": None,
            "status": "unknown", "format": None, "source": None, "checked_at": checked,
            "message": None}
    try:
        if instant is None:
            instant = datetime.now(timezone.utc)
            bloc["checked_at"] = iso(instant)
        candidats = list(cles) if isinstance(cles, (list, tuple)) else [(cles, source)]
        recs = _enregistrements(precedent)
        borne = plancher(recs)
        if borne is not None:
            bloc["revoque_cle_iat"] = borne
        _, info, src, raison, rev = retenir(candidats, instance_id, pubkeys, instant, recs)
        if info is None:
            bloc["message"] = message("unknown", raison=raison)
            return bloc
        st = "revoked" if rev else statut(info, instant)
        bloc.update({"instance_id": info["instance_id"], "tier": info["tier"],
                     "expires": info["fin"].isoformat(), "arret": iso(info["arret"]),
                     "status": st, "format": info["format"], "source": src,
                     "message": message(st, info, None, instant)})
        abonnement = etat_abonnement(info.get("abonnement"), instant)
        if abonnement is not None:
            bloc["abonnement"] = {k: abonnement[k] for k in ("statut", "essai_fin", "prix")}
        return bloc
    except Exception:  # noqa: BLE001 — le bloc dit « inconnu », il ne casse pas la synchro
        bloc["status"] = "unknown"
        bloc["message"] = message("unknown", raison=RAISON_ILLISIBLE)
        return bloc
