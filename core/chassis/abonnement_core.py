"""La licence à l'abonnement, vue de l'instance — le châssis (MANAGED par
doctrine-core).

À l'abonnement, la licence se paie par utilisateur et par mois, après un
essai gratuit, sans carte. À la fin de l'essai, la licence demande de
souscrire pour continuer (`core/LICENCE.md`) : le cockpit le dit (un
bandeau, Administration › Licence), et l'agent le rappelle. Le logiciel, lui,
ne se coupe pas. Le prix n'est pas écrit dans le core : il vient du control
plane. Ce que la clé en dit — l'essai, le statut du prélèvement, le prix —
se lit sur place (`sync.licence.etat_abonnement`, dans le verdict du juge) ;
ce module n'est que le RELAIS des gestes du dirigeant vers le control plane,
sous la clé de licence de l'instance (`telemetry_core.transport`) :

- `etat()` : `GET /v1/abonnement` → si la licence est à l'abonnement, la
  fin de l'essai, le prix par utilisateur, si le paiement en ligne est ouvert,
  où écrire quand l'abonnement se prépare avec l'éditeur (`contact`),
  l'abonnement (son statut, le nombre d'utilisateurs prélevé, le montant,
  l'arrêt prévu, et le jour du premier prélèvement tant que l'essai court) et
  le dernier règlement ;
- `souscrire(personnes)` : `POST /v1/abonnement {"personnes"}` → la page de
  paiement (`a_payer` : son adresse — `PAGE_DE_PAIEMENT`, et rien
  d'autre —, le nombre d'utilisateurs, le montant, et le jour du
  premier prélèvement quand l'essai court encore) ;
- `arreter()` : `POST /v1/abonnement/arret` → le statut, et le jour de
  l'arrêt quand le mois payé va à son terme.

Ce qui se compte : les PERSONNES (`comptes_core.decompte`) — les comptes
ouverts dont la personne a choisi son mot de passe, hors comptes
techniques. Le nombre part d'ici à la souscription ; ensuite le control
plane le suit par la télémétrie, deux entiers par jour, sans nom ni
e-mail. Le prix n'est écrit nulle part ici : il vient du control plane.

Chacun rend `(statut, corps)` comme `parrainage_core` : le statut HTTP
du control plane, ou `"desactive"` / `"injoignable"` — jamais une exception ;
un succès projeté sur sa forme (`"illisible"` quand il ne s'y lit pas), un
refus réduit à ses champs nommés (`parrainage_core.refus`).

Ce n'est pas le juge : rien ici ne décide si le core sert. Ce sont des
gestes du dirigeant, au cockpit : ses routes ne répondent qu'à un
superadmin, en SESSION de navigateur — une clé d'API ne les fait pas, et un
agent propose l'abonnement sans jamais le souscrire. Ce qui coûte de
l'argent se confirme sur la page de paiement, par le payeur. Stdlib pur."""
import re

from . import parrainage_core, telemetry_core

# Le statut de l'abonnement chez le control plane : la page de paiement
# ouverte, le prélèvement en cours, en échec, arrêté.
STATUTS = ("en_attente", "actif", "en_echec", "arrete")
# Le plus grand nombre d'utilisateurs que le control plane accepte.
PERSONNES_MAX = 10000
LABEL = "abonnement"

_JOUR = re.compile(r"\d{4}-\d{2}-\d{2}")

# La page de paiement, et sa FORME seule : la page de l'éditeur, en https,
# sur un nom de domaine (ni adresse IP, ni port, ni identifiants), au plus
# cinq segments de chemin, et UNE transaction du prestataire
# (`?_ptxn=txn_…`) : c'est son script, sur cette page, qui ouvre le
# paiement, et le payeur qui le confirme. L'adresse elle-même n'est écrite
# nulle part dans le core : elle vit au control plane, qui la rend sous la
# clé de licence, en https, sans redirection suivie (`telemetry_core`) —
# elle change de domaine sans qu'aucune instance n'ait à être mise à jour.
# Tout ce qui n'a pas cette forme (une requête de plus, un fragment, une
# autre page) ne s'ouvre pas, et le cockpit dit à la personne sur quel site
# elle s'ouvre. La même règle au navigateur (core.js, `PAGE_DE_PAIEMENT`).
PAGE_DE_PAIEMENT = re.compile(r"https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}"
                              r"(?:/[A-Za-z0-9_~-][A-Za-z0-9._~-]{0,100}){0,5}/?"
                              r"\?_ptxn=txn_[a-z0-9]{1,64}")


# La page où l'éditeur se joint, et sa FORME seule : en https, sur un nom de
# domaine, sans requête ni fragment. La même règle au navigateur (core.js,
# `PAGE_DE_CONTACT`).
PAGE_DE_CONTACT = re.compile(r"https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}"
                             r"(?:/[A-Za-z0-9_~-][A-Za-z0-9._~-]{0,100}){0,5}/?")


def _entier(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def _texte(v, borne=40):
    return v[:borne] if isinstance(v, str) else None


def _url_de_paiement(url):
    """L'adresse de la page de paiement, si elle en a la forme
    (`PAGE_DE_PAIEMENT`, en entier) ; autre chose ne s'ouvre pas."""
    return url if isinstance(url, str) and len(url) <= 2048 \
        and PAGE_DE_PAIEMENT.fullmatch(url) else None


def _derniere(d):
    """Le dernier règlement, projeté — son montant `null` sous une clé échue."""
    if not isinstance(d, dict):
        return None
    out = {"montant": _entier(d.get("montant")), "reglee_le": _texte(d.get("reglee_le")),
           "mois": _texte(d.get("mois"), 7)}
    return out if any(v is not None for v in out.values()) else None


def personnes_a_prelever(decompte):
    """Le nombre d'utilisateurs qui part à la souscription : les personnes
    du décompte (`comptes_core.decompte`), jamais moins d'une — un cockpit
    a au moins son dirigeant —, jamais plus de `PERSONNES_MAX`. None quand
    le décompte ne se lit pas : rien ne part sans le savoir."""
    n = decompte.get("personnes") if isinstance(decompte, dict) else None
    if not isinstance(n, int) or isinstance(n, bool) or n < 0:
        return None
    return min(max(n, 1), PERSONNES_MAX)


def _jour(v):
    """`AAAA-MM-JJ`, ou None."""
    return v if isinstance(v, str) and _JOUR.fullmatch(v) else None


def _abonnement(a):
    """L'abonnement, projeté. Sous une clé échue, le control plane tait les
    nombres (`null`) et garde le statut : la projection le suit."""
    if not isinstance(a, dict) or a.get("statut") not in STATUTS:
        return None
    return {"statut": a["statut"], "personnes": _entier(a.get("personnes")),
            "montant": _entier(a.get("montant")), "devise": _texte(a.get("devise"), 3) or "EUR",
            "arret_prevu": _jour(a.get("arret_prevu")),
            "premier_prelevement": _jour(a.get("premier_prelevement"))}


def projeter_etat(corps):
    """La réponse de `GET /v1/abonnement`, sur sa forme."""
    corps = corps if isinstance(corps, dict) else {}
    contact = corps.get("contact")
    return {"a_l_abonnement": corps.get("modele") == "abonnement",
            "essai_fin": _jour(corps.get("essai_fin")),
            "prix": _entier(corps.get("prix")),
            "devise": _texte(corps.get("devise"), 3) or "EUR",
            "paiement_en_ligne": corps.get("paiement_en_ligne") is True,
            "contact": contact if isinstance(contact, str)
            and PAGE_DE_CONTACT.fullmatch(contact) else None,
            "abonnement": _abonnement(corps.get("abonnement")),
            "derniere": _derniere(corps.get("derniere"))}


def projeter_page(corps):
    """La réponse de `POST /v1/abonnement`, sur sa forme — ou None quand elle
    ne se lit pas : un statut autre que `a_payer`, une adresse qui n'est pas
    celle d'une page de paiement (`PAGE_DE_PAIEMENT`)."""
    corps = corps if isinstance(corps, dict) else {}
    url = _url_de_paiement(corps.get("url"))
    if corps.get("statut") != "a_payer" or url is None:
        return None
    return {"statut": "a_payer", "url": url, "personnes": _entier(corps.get("personnes")),
            "montant": _entier(corps.get("montant")),
            "premier_prelevement": _jour(corps.get("premier_prelevement"))}


def projeter_arret(corps):
    """La réponse de `POST /v1/abonnement/arret`, sur sa forme — ou None."""
    corps = corps if isinstance(corps, dict) else {}
    if corps.get("statut") not in STATUTS:
        return None
    return {"statut": corps["statut"], "arret_prevu": _jour(corps.get("arret_prevu"))}


def _cfg(root, conn_factory, meta_db, dialect):
    return telemetry_core.transport(root, conn_factory=conn_factory, meta_db=meta_db,
                                    dialect=dialect)


def etat(root=None, conn_factory=None, meta_db=None, dialect=None, log=None):
    """`GET /v1/abonnement` → `(statut, corps)` ; un 200 projeté
    (`projeter_etat`), un refus réduit à ses champs nommés."""
    statut, corps = telemetry_core.requete_json(
        "GET", "/v1/abonnement", cfg=_cfg(root, conn_factory, meta_db, dialect), log=log,
        label=LABEL)
    if statut == 200:
        return statut, projeter_etat(corps)
    return statut, parrainage_core.refus(corps)


def souscrire(personnes, root=None, conn_factory=None, meta_db=None, dialect=None, log=None):
    """`POST /v1/abonnement {"personnes": n}` → `(statut, corps)`. Un 200 se
    projette (`projeter_page`) ; une réponse qui ne se lit pas devient
    `("illisible", None)` — le socle le dit, rien ne s'ouvre."""
    statut, corps = telemetry_core.requete_json(
        "POST", "/v1/abonnement", {"personnes": int(personnes)},
        cfg=_cfg(root, conn_factory, meta_db, dialect), log=log, label=LABEL)
    if statut == 200:
        lu = projeter_page(corps)
        return ("illisible", None) if lu is None else (statut, lu)
    return statut, parrainage_core.refus(corps)


def arreter(root=None, conn_factory=None, meta_db=None, dialect=None, log=None):
    """`POST /v1/abonnement/arret` → `(statut, corps)`. Un 200 se projette
    (`projeter_arret`) ; illisible : `("illisible", None)`."""
    statut, corps = telemetry_core.requete_json(
        "POST", "/v1/abonnement/arret", {}, cfg=_cfg(root, conn_factory, meta_db, dialect),
        log=log, label=LABEL)
    if statut == 200:
        lu = projeter_arret(corps)
        return ("illisible", None) if lu is None else (statut, lu)
    return statut, parrainage_core.refus(corps)
