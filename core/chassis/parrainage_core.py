"""Les invitations d'un dirigeant, vues de l'instance — le châssis (MANAGED
par doctrine-core).

Chaque instance installée dispose de liens pour inviter d'autres
entreprises à installer Naolytics. Son dirigeant les émet depuis le
cockpit (Administration › Invitations) ; le control plane les tient — les
liens disponibles, chaque invitation et son état, la chaîne —, et ce module
n'en est que le relais. Rien n'est gardé ici : ni la liste, ni le lien, que
la réponse à l'émission porte une seule fois.

Trois gestes, sous la clé de licence de l'instance (`telemetry_core.
transport` : la meilleure clé valable, base méta comprise — le control plane
exige une clé dont l'arrêt n'est pas passé) :

- `lister()` : `GET /v1/invitations` → les liens (`liens`,
  `liberes_par_installation`, `disponibles`), les émissions du jour, la
  chaîne, le nom de l'instance tel que ses invitations le citent
  (`entreprise`), et les invitations du parrain, les plus récentes
  d'abord ;
- `inviter(nom, expediteur)` : `POST /v1/invitations` → le lien et la phrase
  à coller, une fois ;
- `annuler(ref)` : `POST /v1/invitations/<ref>/annuler` → les liens
  disponibles.

Chacun rend `(statut, corps)` : le statut HTTP du control plane, ou
`"desactive"` / `"injoignable"` (`telemetry_core.requete_json`) — jamais une
exception. Un corps de succès est PROJETÉ sur sa forme : ce qui n'y est pas
ne passe pas. C'est ce qui tient, de ce côté, la règle de la chaîne :
l'instance apprend le nom qu'elle a elle-même écrit pour chacune de ses
invitations, leur état daté au jour, et UN nombre — les entreprises
installées à la suite des siennes, toutes branches confondues —, jamais le
nom d'une entreprise qu'elle n'a pas invitée, ni un compte par invité. Un
refus garde sa phrase et ses champs nommés (`CHAMPS_REFUS`) ; le socle en
fait la réponse au navigateur.

L'invitation dit QUI l'envoie : le nom de la personne — celui de son compte,
qu'elle corrige au besoin — et celui de son entreprise, que le control plane
lit sur la ligne de l'instance et ne cite que s'il passe la même règle
(sinon `entreprise` vaut None, et la page ne la nomme pas). Le cockpit dit
au dirigeant, avant qu'il n'émette, ce qui paraîtra. Le nom de l'entreprise
invitée et celui de l'expéditeur finissent dans la page que lit l'AGENT de
l'entreprise invitée, et le premier dans les fichiers de son dépôt : ils ne
passent qu'en jeu de signes fermé (`nom_valide`, `expediteur_valide`) — des
lettres, des chiffres, une ponctuation de raison sociale ; ni URL, ni
commande, ni balise, ni le nom de Naolytics (`MARQUES`). Le control plane
efface le nom de l'expéditeur au premier échange de l'invitation, à son
annulation, à la révocation du parrain, et à la première purge qui suit son
échéance — il purge à son démarrage et à chaque `GET /v1/invitations`.

Ce sont des gestes du dirigeant, au cockpit : ses routes ne répondent qu'à
un superadmin, en SESSION de navigateur — une clé d'API ne les fait pas. La
garde est sur les routes, pas ici : le choix du dirigeant passe aussi quand
son agent a lancé le serveur du poste. Le control plane borne les émissions.
Stdlib pur."""
import re
import unicodedata

from . import telemetry_core

# Le nom d'une entreprise invitée, tel que le control plane le borne : de
# deux à quatre-vingts signes, dont une lettre ou un chiffre au moins.
NOM_MIN = 2
NOM_MAX = 80
# Le nom de la personne qui invite — le même jeu de signes, soixante signes au
# plus (`invitations.expediteur_valide` au control plane).
EXPEDITEUR_MAX = 60
# Les signes d'un nom, hors lettres et chiffres : la ponctuation d'une raison
# sociale, et rien qui fasse une URL, une commande ou une balise (ni `:`, ni
# `/`, ni `@`, ni `$`, ni `|`, ni `<`, `>`, ni guillemet, ni accent grave).
# L'espace est la seule espace : une autre (insécable…) s'y ramène.
PONCTUATION_NOM = " .,&'’()+-"
# La référence d'une invitation : l'empreinte que le control plane rend
# (64 hexadécimaux) — un identifiant, pas une capacité : le lien ne s'en
# déduit pas.
REF_RE = re.compile(r"[0-9a-f]{64}")
ETATS = ("envoyee", "ouverte", "en_cours", "installee", "interrompue", "expiree", "annulee")
# Ce qu'un refus du control plane garde en passant : sa phrase, et les champs
# qui disent quoi faire (les liens qui restent, l'état d'une invitation, le
# statut de la licence).
CHAMPS_REFUS = ("error", "disponibles", "etat", "status")
_ENTIERS = ("liens", "liberes_par_installation", "disponibles", "emissions_du_jour",
            "emissions_max_jour", "chaine")
_DATES = ("emise_le", "ouverte_le", "acceptee_le", "installee_le", "annulee_le", "expire_le")
LABEL = "invitations"


# Des lettres qui ne s'affichent pas (catégorie Lo, « remplissage » hangûl) :
# un nom qui en porte se lit autrement qu'il ne s'écrit. La même liste que le
# control plane (`invitations.INVISIBLES`).
INVISIBLES = frozenset("\u115f\u1160\u3164\uffa0")
# Des lettres (catégorie Lo) qui se lisent `|`, `!` ou `/` ; les lettres
# modificatrices (Lm, comme `ː` ou `ꓽ`, qui se lisent `:`) sont refusées en
# bloc. La même liste que le control plane (`invitations.SOSIES`).
SOSIES = frozenset("\u01c0\u01c1\u01c2\u01c3\u141f")
# Ce qu'aucun nom d'une invitation ne peut porter : le nom du produit, et
# celui qu'il portait avant. Une invitation qui dirait venir de « Naolytics »
# ou de « l'équipe Naolytics » usurperait l'émetteur même de la page. Cherché
# sur la forme APLATIE (`_aplati`), où « Nao lytics » le rejoint
# (`invitations.MARQUES`).
MARQUES = ("naolytics", "doctrine")
# Des lettres d'autres écritures — et `0`, `1`, `4`, `5`, `l` — qui se lisent
# comme celles des `MARQUES`, ramenées avant la recherche (« Νaolytics », nu
# grec ; « Naοlytics », omicron ; « ɴᴀᴏʟʏᴛɪᴄꜱ » ; « Na0lytics »). La même
# table que le control plane (`invitations.CONFONDUES`).
CONFONDUES = str.maketrans({
    "\u0501": "d", "\u1d05": "d", "\ua4d3": "d", "\u13a0": "d",
    "\u03bf": "o", "\u043e": "o", "\u0585": "o", "\u1d0f": "o", "\ua4f3": "o", "\u13be": "o",
    "0": "o",
    "\u0441": "c", "\u03c3": "c", "\u1d04": "c", "\ua4da": "c", "\u13df": "c",
    "\u0442": "t", "\u03c4": "t", "\u1d1b": "t", "\ua4d4": "t", "\u13a2": "t",
    "\u0433": "r", "\u0280": "r", "\ua4e3": "r", "\u13a1": "r",
    "\u0131": "i", "\u026a": "i", "\u0456": "i", "\u03b9": "i", "\u04cf": "i", "\ua4f2": "i",
    "l": "i", "1": "i",
    "\u029f": "i", "\u0142": "i", "\ua4e1": "i", "\u13de": "i",
    "\u0430": "a", "\u03b1": "a", "\u1d00": "a", "\ua4ee": "a", "\u13aa": "a", "4": "a",
    "\u0443": "y", "\u03c5": "y", "\u028f": "y", "\u04af": "y", "\ua4ec": "y", "\u13bd": "y",
    "\u0455": "s", "\u057f": "s", "\ua731": "s", "\ua4e2": "s", "\u13da": "s", "5": "s",
    "\u0274": "n", "\u03bd": "n", "\u0578": "n", "\ua4e0": "n",
    "\u0435": "e", "\u03b5": "e", "\u04bd": "e", "\u1d07": "e", "\ua4f0": "e", "\u13ac": "e",
})


def _lettre_ou_chiffre(c):
    """Une lettre (catégorie Unicode L*, hors modificatrices Lm, `INVISIBLES`
    et `SOSIES`) ou un chiffre décimal (Nd) — pas `isalnum`, qui laisse passer
    `²` ou `Ⅻ`."""
    cat = unicodedata.category(c)
    return c not in INVISIBLES and c not in SOSIES and ((cat[0] == "L" and cat != "Lm")
                                                        or cat == "Nd")


def _aplati(texte):
    """La forme sur laquelle `MARQUES` se cherche : décomposée (NFKD), sans
    accents ni casse, les `CONFONDUES` ramenées, les seules lettres —
    « Ｎａｏｌｙｔｉｃｓ », « N.a.o-lytics », « Naolytïcs », « Naοlytics » et
    « L'équipe NAOLYTICS » s'y rejoignent."""
    texte = "".join(c for c in unicodedata.normalize("NFKD", texte)
                    if unicodedata.category(c) != "Mn")
    return "".join(c for c in texte.casefold().translate(CONFONDUES) if c.isalpha())


# Les marques sous la même forme : `l` s'y lit `i`, comme dans tout nom jugé.
_MARQUES_APLATIES = tuple(_aplati(m) for m in MARQUES)


def _signes_fermes(texte, quoi, borne):
    """La règle commune aux deux noms d'une invitation → le texte normalisé,
    ou `ValueError` qui dit quoi corriger, en nommant `quoi`. Celle du
    control plane (`invitations._raison`), au signe près.

    Sans ses blancs de bord, en NFKC (« Acme² » devient « Acme2 », une pleine
    chasse sa forme simple), chaque espace du texte (insécable comprise)
    ramenée à une espace simple — puis un jeu de signes FERMÉ : des lettres
    (hors modificatrices et `SOSIES`) et des chiffres décimaux (Unicode), et
    `PONCTUATION_NOM`. De `NOM_MIN` à `borne` signes, dont une lettre ou un
    chiffre, et aucune des `MARQUES` sur sa forme aplatie (`_aplati`). Le
    texte finit dans la page que lit l'agent d'une AUTRE entreprise : rien
    qui y fasse une consigne exécutable (une URL, une commande, une balise)
    ne passe — un saut de ligne non plus —, ni rien qui la dise venir de
    Naolytics."""
    if not isinstance(texte, str) or not texte.strip():
        raise ValueError("%s est attendu" % quoi)
    texte = unicodedata.normalize("NFKC", texte.strip())
    texte = " ".join(p for p in "".join(" " if unicodedata.category(c) == "Zs" else c
                                        for c in texte).split(" ") if p)
    if not NOM_MIN <= len(texte) <= borne:
        raise ValueError("%s : de %d à %d caractères" % (quoi, NOM_MIN, borne))
    if any(not (c in PONCTUATION_NOM or _lettre_ou_chiffre(c)) for c in texte):
        raise ValueError("%s : des lettres, des chiffres, des espaces et « . , & ' ’ ( ) + - » "
                         "seulement — il s'affiche dans la page que lit l'agent de l'entreprise "
                         "invitée" % quoi)
    if not any(_lettre_ou_chiffre(c) for c in texte):
        raise ValueError("%s : une lettre ou un chiffre au moins" % quoi)
    if any(m in _aplati(texte) for m in _MARQUES_APLATIES):
        raise ValueError("%s : le nom de Naolytics ne peut pas y figurer" % quoi)
    return texte


def nom_valide(nom):
    """Le nom de l'entreprise invitée → le nom, ou `ValueError` qui dit quoi
    corriger (`_signes_fermes`, `NOM_MAX` signes au plus)."""
    return _signes_fermes(nom, "le nom de l'entreprise invitée", NOM_MAX)


def expediteur_valide(expediteur):
    """Le nom de la personne qui invite → le nom, ou `ValueError` qui dit quoi
    corriger : la règle du nom de l'entreprise (`_signes_fermes`),
    `EXPEDITEUR_MAX` signes au plus. Il paraît, avec celui de son
    entreprise, dans la page que lit l'agent de l'entreprise invitée."""
    return _signes_fermes(expediteur, "votre nom", EXPEDITEUR_MAX)


def ref_valide(ref):
    return isinstance(ref, str) and REF_RE.fullmatch(ref) is not None


def _entier(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def _texte(v, borne=300):
    return v[:borne] if isinstance(v, str) else None


_JOUR_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _jour(v):
    """Une date du control plane, au JOUR (`AAAA-MM-JJ`) : il ne date pas plus
    finement ce qu'il dit d'une autre entreprise. Une forme plus fine
    (`…T…Z`) se coupe au jour ; autre chose ne passe pas."""
    return v[:10] if isinstance(v, str) and _JOUR_RE.match(v) else None


def refus(corps):
    """Ce qu'un refus du control plane garde : `CHAMPS_REFUS`, rien d'autre."""
    corps = corps if isinstance(corps, dict) else {}
    return {k: corps[k] for k in CHAMPS_REFUS if k in corps}


def _invitation(i):
    """Une invitation du parrain, projetée — ou None si elle ne se lit pas.
    Son nom peut être purgé (`null`) : une invitation annulée, ou expirée
    depuis longtemps, ne garde pas le nom d'une entreprise qui n'a rien
    demandé. Aucun compte par invité : la chaîne ne se dit qu'en total."""
    if not isinstance(i, dict) or not ref_valide(i.get("ref")):
        return None
    out = {"ref": i["ref"], "nom": _texte(i.get("nom"), NOM_MAX),
           "etat": i.get("etat") if i.get("etat") in ETATS else None}
    for k in _DATES:
        out[k] = _jour(i.get(k))
    return out


def projeter_liste(corps):
    """La réponse de `GET /v1/invitations`, sur sa forme : les entiers, le
    nom de l'instance tel que ses invitations le citent (`entreprise`, une
    chaîne bornée ; None, la page ne la nomme pas), et les invitations
    projetées une à une (une ligne illisible tombe). `entreprise` passe tel
    que le control plane le rend, comme `nom` : c'est lui qui décide de ce
    que la page cite, et le formulaire dit exactement cela — un cockpit qui
    le refuserait (une table Unicode plus ancienne) dirait au dirigeant que
    son entreprise ne sera pas nommée alors qu'elle le serait."""
    corps = corps if isinstance(corps, dict) else {}
    out = {k: _entier(corps.get(k)) for k in _ENTIERS}
    out["entreprise"] = (_texte(corps.get("entreprise"), NOM_MAX) or "").strip() or None
    lignes = corps.get("invitations") if isinstance(corps.get("invitations"), list) else []
    out["invitations"] = [x for x in (_invitation(i) for i in lignes) if x is not None]
    return out


def projeter_emise(corps):
    """La réponse de `POST /v1/invitations` : le lien, la phrase, une fois."""
    corps = corps if isinstance(corps, dict) else {}
    out = {k: _texte(corps.get(k), 600) for k in ("ref", "nom", "code", "url",
                                                   "commande_app", "commande_terminal")}
    out["expire_le"] = _jour(corps.get("expire_le"))
    out["disponibles"] = _entier(corps.get("disponibles"))
    return out


def _cfg(root, conn_factory, meta_db, dialect):
    return telemetry_core.transport(root, conn_factory=conn_factory, meta_db=meta_db,
                                    dialect=dialect)


def lister(root=None, conn_factory=None, meta_db=None, dialect=None, log=None):
    """`GET /v1/invitations` → `(statut, corps)` ; un 200 projeté
    (`projeter_liste`), un refus réduit à `refus()`."""
    statut, corps = telemetry_core.requete_json(
        "GET", "/v1/invitations", cfg=_cfg(root, conn_factory, meta_db, dialect), log=log,
        label=LABEL)
    if statut == 200:
        return statut, projeter_liste(corps)
    return statut, refus(corps)


def inviter(nom, expediteur, root=None, conn_factory=None, meta_db=None, dialect=None,
            log=None):
    """`POST /v1/invitations {"nom", "expediteur"}` → `(statut, corps)` ; les
    deux noms sont d'abord validés (`nom_valide`, `expediteur_valide`, qui
    lèvent `ValueError` : rien ne part). Un 201 porte le lien
    (`projeter_emise`) — à montrer une fois, jamais à journaliser."""
    nom = nom_valide(nom)
    expediteur = expediteur_valide(expediteur)
    statut, corps = telemetry_core.requete_json(
        "POST", "/v1/invitations", {"nom": nom, "expediteur": expediteur},
        cfg=_cfg(root, conn_factory, meta_db, dialect), log=log, label=LABEL)
    if statut == 201:
        return statut, projeter_emise(corps)
    return statut, refus(corps)


def annuler(ref, root=None, conn_factory=None, meta_db=None, dialect=None, log=None):
    """`POST /v1/invitations/<ref>/annuler` → `(statut, corps)` ; une
    référence qui n'a pas sa forme lève `ValueError` (rien ne part)."""
    if not ref_valide(ref):
        raise ValueError("référence d'invitation illisible")
    statut, corps = telemetry_core.requete_json(
        "POST", "/v1/invitations/%s/annuler" % ref, {},
        cfg=_cfg(root, conn_factory, meta_db, dialect), log=log, label=LABEL)
    if statut == 200:
        corps = corps if isinstance(corps, dict) else {}
        return statut, {"ok": corps.get("ok") is True, "ref": ref,
                        "disponibles": _entier(corps.get("disponibles"))}
    return statut, refus(corps)
