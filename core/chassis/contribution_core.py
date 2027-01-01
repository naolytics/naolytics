"""La contribution mensuelle, vue de l'instance — le châssis (MANAGED par
doctrine-core).

Une licence convenue par écrit avec l'éditeur peut se régler par une
contribution mensuelle, dont le montant se choisit au cockpit. Ce que la clé en
dit — le jour de la prochaine question, et si un montant se reconduit — se lit
sur place (`sync.licence.etat_contribution`, dans le verdict du juge) ; ce
module n'est que le RELAIS des gestes du dirigeant vers le control plane, sous
la clé de licence de l'instance (`telemetry_core.transport`) :

- `etat()` : `GET /v1/contribution` → si la licence est à la contribution, si
  le choix est ouvert (`ouverte`), le jour de la prochaine question (`demande`)
  et si elle est posée (`a_choisir`, au jour UTC de ce serveur : le navigateur
  ne compte aucun jour), la fin de la période et le dernier jour servi sans
  réponse, le montant reconduit (son statut, la date connue du prochain
  prélèvement, l'arrêt prévu, la hausse qui attend son payeur :
  `a_confirmer`), le jour où un nouveau montant commencerait à se prélever
  quand le mois en cours est déjà payé (`premier_prelevement` ; None : dès le
  paiement), le dernier règlement, les conditions que l'entreprise a
  acceptées, et la phrase qui annonce la suite avant la première question
  (`annonce`) : ces deux textes sont ceux de l'éditeur, rien d'eux n'est ici ;
- `choisir(centimes)` : `POST /v1/contribution {"montant"}` → `reglee` (zéro :
  la période a avancé), `a_payer` (l'adresse de la page de paiement —
  `abonnement_core.PAGE_DE_PAIEMENT`, et rien d'autre : le premier montant, ou
  une hausse, que le payeur confirme), ou `modifiee` (le même montant, ou un
  plus bas, au prochain prélèvement).

Le montant part en centimes entiers, hors taxes : celui que la personne a relu
à l'écran avant de confirmer, jamais un texte à interpréter. Rien ne se
substitue à un montant absent (`montant_lu`) : vide n'est pas zéro.

Chacun rend `(statut, corps)` comme `abonnement_core` : le statut HTTP du
control plane, ou `"desactive"` / `"injoignable"` — jamais une exception ; un
succès projeté sur sa forme (`"illisible"` quand il ne s'y lit pas), un refus
réduit à ses champs nommés (`parrainage_core.refus`).

Ce n'est pas le juge : rien ici ne décide si le core sert, et rien de ce que le
control plane répond ne rétablit l'instance — seule une clé signée le peut.
C'est un geste du dirigeant, au cockpit : ses routes ne répondent qu'à un
superadmin, en SESSION de navigateur — ni une clé d'API, ni un agent ne le
font. LIMITE CONNUE : la clé de licence est versionnée dans le dépôt, et le
control plane ne voit qu'elle. Un appel direct, hors du cockpit, peut donc
déclarer zéro, baisser ou arrêter un montant ; il ne peut jamais l'augmenter :
une hausse ne vaut qu'une fois confirmée par le payeur, sur la page de
paiement. Stdlib pur."""
from datetime import date, timedelta

from . import abonnement_core, parrainage_core, telemetry_core
from .sync import licence

# Le plus grand montant mensuel que le control plane accepte, en centimes : une
# garde contre la faute de frappe (un zéro de trop), pas un prix.
MONTANT_MAX = 10000000
REPONSES = ("reglee", "a_payer", "modifiee")
LABEL = "contribution"
# Les conditions acceptées se relisent en entier : une borne, pas un résumé.
_CONDITIONS_MAX = 20000
_ANNONCE_MAX = 600


def montant_lu(montant):
    """Le montant d'une requête du cockpit, en centimes entiers — ou
    `ValueError`, qui dit quoi corriger. Absent, vide, un texte, un nombre à
    virgule : refusés — vide n'est pas zéro, et rien ne s'arrondit."""
    if montant is None or montant == "":
        raise ValueError("aucun montant reçu — à faire : écrire un montant, ou choisir de ne rien "
                         "verser")
    if isinstance(montant, bool) or not isinstance(montant, int):
        raise ValueError("le montant attendu est un nombre entier de centimes — à faire : "
                         "recharger la page, puis recommencer")
    if not 0 <= montant <= MONTANT_MAX:
        raise ValueError("le montant va de 0 à %d € par mois — à faire : corriger le montant"
                         % (MONTANT_MAX // 100))
    return montant


def _abonnement(a):
    """Le montant reconduit, projeté. Sous une clé échue, le control plane tait
    les montants (`null`) et garde le statut et les dates."""
    if not isinstance(a, dict) or a.get("statut") not in abonnement_core.STATUTS:
        return None
    return {"statut": a["statut"], "montant": abonnement_core._entier(a.get("montant")),
            "devise": abonnement_core._texte(a.get("devise"), 3) or "EUR",
            "a_confirmer": abonnement_core._entier(a.get("a_confirmer")),
            "prochain_prelevement": abonnement_core._jour(a.get("prochain_prelevement")),
            "arret_prevu": abonnement_core._jour(a.get("arret_prevu"))}


def _conditions(c):
    """Les conditions que l'entreprise a acceptées, ou None."""
    if not isinstance(c, dict) or not isinstance(c.get("texte"), str):
        return None
    return {"version": abonnement_core._texte(c.get("version"), 16),
            "acceptees_le": abonnement_core._texte(c.get("acceptees_le")),
            "texte": c["texte"][:_CONDITIONS_MAX]}


def _veille(instant):
    """Le dernier jour servi d'un arrêt (`AAAA-MM-JJ…`, 00:00 UTC), ou None."""
    try:
        return (date.fromisoformat(str(instant)[:10]) - timedelta(days=1)).isoformat()
    except (TypeError, ValueError, OverflowError):
        return None


def projeter_etat(corps, jour=None):
    """La réponse de `GET /v1/contribution`, sur sa forme, lue au jour `jour`
    (AAAA-MM-JJ ; par défaut aujourd'hui, en UTC)."""
    corps = corps if isinstance(corps, dict) else {}
    jour = jour or licence.instant().date().isoformat()
    a_la_contribution = corps.get("modele") == "chapeau"
    ouverte = a_la_contribution and corps.get("ouverte") is not False
    demande, fin = abonnement_core._jour(corps.get("demande")), abonnement_core._jour(corps.get("fin"))
    return {"a_la_contribution": a_la_contribution, "ouverte": ouverte,
            "annonce": abonnement_core._texte(corps.get("annonce"), _ANNONCE_MAX),
            "demande": demande, "a_choisir": ouverte and demande is not None and demande <= jour,
            "fin": fin, "passee": fin is not None and fin < jour,
            "dernier_jour": _veille(corps.get("arret")),
            "paiement_en_ligne": corps.get("paiement_en_ligne") is True,
            "minimum_en_ligne": abonnement_core._entier(corps.get("minimum_en_ligne")),
            "montant_max": MONTANT_MAX,
            "abonnement": _abonnement(corps.get("abonnement")),
            "premier_prelevement": abonnement_core._jour(corps.get("premier_prelevement")),
            "derniere": abonnement_core._derniere(corps.get("derniere")),
            "conditions": _conditions(corps.get("conditions"))}


def projeter_reponse(corps):
    """La réponse de `POST /v1/contribution`, sur sa forme — ou None quand elle
    ne se lit pas : un statut inconnu, une adresse qui n'est pas celle d'une
    page de paiement."""
    corps = corps if isinstance(corps, dict) else {}
    statut = corps.get("statut")
    if statut not in REPONSES:
        return None
    if statut == "a_payer":
        url = abonnement_core._url_de_paiement(corps.get("url"))
        return None if url is None else {
            "statut": statut, "url": url,
            "premier_prelevement": abonnement_core._jour(corps.get("premier_prelevement"))}
    out = {"statut": statut, "montant": abonnement_core._entier(corps.get("montant"))}
    if statut == "reglee":
        out.update(fin=abonnement_core._jour(corps.get("fin")),
                   dernier_jour=_veille(corps.get("arret")))
    return out


def etat(root=None, conn_factory=None, meta_db=None, dialect=None, log=None):
    """`GET /v1/contribution` → `(statut, corps)` ; un 200 projeté
    (`projeter_etat`), un refus réduit à ses champs nommés."""
    statut, corps = telemetry_core.requete_json(
        "GET", "/v1/contribution",
        cfg=abonnement_core._cfg(root, conn_factory, meta_db, dialect), log=log, label=LABEL)
    if statut == 200:
        return statut, projeter_etat(corps)
    return statut, parrainage_core.refus(corps)


def choisir(centimes, root=None, conn_factory=None, meta_db=None, dialect=None, log=None):
    """`POST /v1/contribution {"montant": <centimes>}` → `(statut, corps)`. Un
    200 se projette (`projeter_reponse`) ; illisible : `("illisible", None)` —
    rien ne s'ouvre."""
    statut, corps = telemetry_core.requete_json(
        "POST", "/v1/contribution", {"montant": centimes},
        cfg=abonnement_core._cfg(root, conn_factory, meta_db, dialect), log=log, label=LABEL)
    if statut == 200:
        lu = projeter_reponse(corps)
        return ("illisible", None) if lu is None else (statut, lu)
    return statut, parrainage_core.refus(corps)
