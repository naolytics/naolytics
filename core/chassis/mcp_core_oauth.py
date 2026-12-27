"""OAuth 2.1 pour le serveur MCP — le châssis (MANAGED par doctrine-core).

Implémente la spécification d'autorisation du protocole MCP, en stdlib :
- Protected Resource Metadata (RFC 9728) : le serveur MCP se déclare
  ressource protégée et pointe son serveur d'autorisation ;
- Authorization Server Metadata (RFC 8414) : la découverte des endpoints ;
- Dynamic Client Registration (RFC 7591) : un client MCP (Claude, un IDE…)
  s'enregistre seul, sans intervention d'administrateur ;
- Authorization Code + PKCE S256 obligatoire (OAuth 2.1), refresh tokens.

L'IDENTITÉ ne change pas de source : au moment d'autoriser, la personne
se présente dans une page d'autorisation par son COMPTE du cockpit —
email et mot de passe, `comptes_core`. Il n'y en a pas d'autre : ni badge
(`MCP_TOKENS`), ni accès sans compte ; un serveur sans base méta
n'autorise personne, et le dit. L'OAuth est une COUCHE DE TRANSPORT
au-dessus de l'identité existante, pas une identité parallèle. Les GRANTS
SQL du profil restent la seule frontière de la donnée
(docs/method/methode.md, § 4).

Jetons émis : l'access token est un JWT HS256 d'une heure, signé par
`MCP_OAUTH_SECRET` (variable du déploiement ; absente, un secret est tiré
au démarrage et les access tokens ne survivent pas à un redémarrage — un
client qui rafraîchit en obtient un neuf, le refresh vivant en base ; un
client qui ne rafraîchit pas se reconnecte : poser la variable en
production). Le refresh token d'un COMPTE est un jeton opaque
de `comptes_core` (nature `oauth`, 90 jours glissants), rangé haché dans
la base méta et RÉVOCABLE — par la personne (« mes jetons ») ou par un
superadmin : une connexion Claude se ferme en une requête, l'access token
avec elle (il porte `rid`, l'identifiant de ce jeton, que le moteur
relit). Le compte se relit à chaque émission : un code échangé après la
fermeture de son compte ne rend rien (`CompteFerme`), un refresh non plus.
Un jeton sans compte — un access token sans `cid`, ou un refresh
JWT, le format des anciens badges — ne vaut rien : le refresh reçoit
`invalid_grant` et son « à faire ». Clients enregistrés : persistés dans
`.doctrine/oauth.json` à la racine de l'instance (`state_file` de la
config) — perdus au redéploiement d'un disque éphémère, les clients se
ré-enregistrent alors d'eux-mêmes (RFC 7591). Ces endpoints sont publics :
le corps d'une requête est borné (`CORPS_MAX`, 413 au-delà), le nombre des
clients enregistrés aussi (`CLIENTS_MAX`).
"""
import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlencode

ACCESS_TTL_S = 3600
CODE_TTL_S = 300
# Une base méta muette : le token endpoint répond 503 `temporarily_unavailable`
# avec ce `Retry-After` (secondes) — jamais `invalid_grant`, qui ferait jeter
# au client un refresh encore valable.
REESSAI_S = 5
# Le corps d'une requête OAuth — un enregistrement de client, le formulaire
# d'autorisation, un échange de jeton — tient en quelques centaines
# d'octets. Au-delà de 16 Kio, ce n'est plus un client : c'est un corps qui
# veut occuper la mémoire du serveur. 413, et il n'est pas lu plus loin.
CORPS_MAX = 16 * 1024
# Un client s'enregistre sans compte. Leur nombre se borne, et la longueur
# de leurs adresses de retour : une rafale d'enregistrements ne remplit ni la
# mémoire, ni le fichier. La borne vaut pour ceux qui n'ont jamais servi, et
# à part pour les autres (`_faire_place`).
CLIENTS_MAX = 500
RETOURS_SIGNES_MAX = 2000
# Une adresse de retour, telle que le navigateur la lira. Rien n'y passe qui
# ferait lire un hôte ici et un autre au navigateur : ni « @ » avant l'hôte, ni
# « \ », ni blanc, ni signe hors de l'ASCII, ni fragment.
_RETOUR_RX = re.compile(r"(https?)://([a-z0-9.-]+|\[::1\])(?::[0-9]{1,5})?"
                        r"(?:[/?][!\"$-\[\]-~]*)?", re.A | re.I)
_BOUCLE_LOCALE = ("localhost", "127.0.0.1", "[::1]")
# Ce que la page d'autorisation permet au navigateur : ses styles en ligne, et
# rien d'autre — ni script, ni image, ni cadre qui la poserait sous un autre
# site. Pas de `form-action` : Chrome l'applique aussi à la redirection qui
# suit le formulaire, celle qui rend son code au client.
_ENTETES_PAGE = [
    (b"content-type", b"text/html; charset=utf-8"),
    (b"cache-control", b"no-store"),
    (b"content-security-policy", b"default-src 'none'; style-src 'unsafe-inline'; "
                                 b"base-uri 'none'; frame-ancestors 'none'"),
    (b"x-frame-options", b"DENY"),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer")]


def hote_de_retour(u):
    """L'hôte où le navigateur portera le code d'autorisation, ou None :
    cette adresse de retour ne se prend pas. `https://` partout ; `http://`
    seulement vers la boucle locale (RFC 8252) — un code ne part pas en
    clair."""
    m = _RETOUR_RX.fullmatch(u) if isinstance(u, str) else None
    if m is None:
        return None
    hote = m.group(2).lower()
    return None if m.group(1).lower() == "http" and hote not in _BOUCLE_LOCALE else hote


def _nom_de_client(v):
    """Le nom qu'un client se donne, sans les signes qui ne se voient pas :
    un signe qui retourne le sens du texte ferait lire à l'envers l'adresse
    que la page montre après lui."""
    return "".join(c for c in str(v or "") if c.isprintable()).strip()[:120]


class CorpsTropLong(Exception):
    """Le corps d'une requête dépasse `CORPS_MAX` : l'endpoint répond 413."""


class MotDePasseNonVerifie(Exception):
    """Le mot de passe n'a pas été vérifié : trop de connexions à la fois
    (`comptes.authentifier` la lève). La page affiche sa phrase."""


class CompteFerme(Exception):
    """Le compte d'un code n'entre plus — fermé, en attente de son mot de
    passe, ou disparu —, relu à l'émission (`comptes.emettre` la lève) :
    rien ne s'émet, l'échange répond 400 `invalid_grant`, et le code reste
    consommé — un code obtenu avant la fermeture n'ouvre rien après."""


async def _dans_un_fil(fn, *args):
    """Le travail BLOQUANT (scrypt, SQL des comptes) hors de la boucle
    d'événements : une page d'autorisation et un rafraîchissement de jeton
    ne figent pas le serveur MCP, qui sert des requêtes à côté."""
    try:
        import anyio.to_thread as fils
    except ImportError:                       # noqa: F401 — pas d'anyio : asyncio suffit
        import asyncio
        return await asyncio.get_running_loop().run_in_executor(None, lambda: fn(*args))
    return await fils.run_sync(fn, *args)


def _b64url(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=")


def _b64url_decode(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def jwt_encode(payload, secret):
    h = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    p = _b64url(json.dumps(payload, separators=(",", ":")).encode())
    sig = hmac.new(secret.encode(), h + b"." + p, hashlib.sha256).digest()
    return (h + b"." + p + b"." + _b64url(sig)).decode()


def jwt_decode(token, secret):
    """Le payload si la signature ET l'expiration tiennent, sinon None."""
    try:
        h, p, s = token.split(".")
        expected = hmac.new(secret.encode(),
                            ("%s.%s" % (h, p)).encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(_b64url(expected).decode(), s):
            return None
        payload = json.loads(_b64url_decode(p))
        if payload.get("exp", 0) < time.time():
            return None
        return payload
    except Exception:  # noqa: BLE001 — un jeton illisible est un jeton invalide
        return None


class OAuthProvider:
    """Resource server + serveur d'autorisation intégré, en une app ASGI."""

    def __init__(self, config, comptes=None):
        self.cfg = config or {}
        # Les comptes — la seule identité : un objet avec
        # `authentifier(email, mdp)` -> {who, profile, compte_id} | None — et
        # LÈVE `MotDePasseNonVerifie` quand elle n'a pas pu juger,
        # `emettre(who, client_id, client_name)` -> (refresh opaque, id du
        # jeton) — l'id devient le `rid` de l'access token — | None (rien
        # d'émis : 503), et LÈVE `CompteFerme` quand le compte, relu, n'entre
        # plus (400 `invalid_grant`),
        # `resoudre(refresh, client_id)` -> who (avec `rid`) | None — et LÈVE quand
        # la base ne répond pas (le refresh est invérifiable, pas mort : 503).
        # None : le serveur n'a pas de base méta, personne ne s'y identifie.
        self.comptes = comptes
        pose = os.environ.get("MCP_OAUTH_SECRET", "").strip()
        # Posé, ou tiré pour ce processus : la page « MCP » du cockpit le dit
        # (`secret_pose`), sans jamais rendre la valeur — tiré, chaque
        # redémarrage invalide les access tokens émis.
        self.secret_pose = bool(pose)
        self.secret = pose or secrets.token_urlsafe(32)
        self.state_file = str(self.cfg.get("state_file") or ".doctrine/oauth.json")
        self._codes = {}
        self._guard = threading.Lock()
        self._clients = self._load_clients()

    # ── persistance légère des clients enregistrés ──────────────────────
    def _load_clients(self):
        try:
            with open(self.state_file, encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except Exception:  # noqa: BLE001
            return {}

    def _save_clients(self):
        """Réécrit le fichier des clients — sous `_guard`, chez l'appelant.
        Atomique (un voisin temporaire, puis `os.replace`) : un client oublié
        depuis le cockpit (`oublier_client`) ne laisse jamais un fichier à
        moitié écrit, que le démarrage suivant lirait vide."""
        tmp = None
        try:
            dossier = os.path.dirname(self.state_file) or "."
            os.makedirs(dossier, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".oauth.", suffix=".tmp", dir=dossier)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self._clients, f)
            os.replace(tmp, self.state_file)
            tmp = None
        except Exception:  # noqa: BLE001 — la persistance est un confort
            pass
        finally:
            if tmp is not None:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    # ── les clients, vus du cockpit (page « MCP », superadmin) ──────────
    def clients(self):
        """Une COPIE des clients enregistrés, prise sous le verrou :
        `{client_id: {"client_name", "registered_at", "redirect_uris",
        "hotes_de_retour"}}` — les hôtes où chacun se fait renvoyer, ce qui
        ne ment pas quand son nom est libre ; une adresse que l'autorisation
        refuse n'en dit aucun (`hote_de_retour`)."""
        with self._guard:
            copie = {cid: dict(c) for cid, c in self._clients.items() if isinstance(c, dict)}
        for c in copie.values():
            c["hotes_de_retour"] = sorted({h[:120] for h in map(
                hote_de_retour, c.get("redirect_uris") or ()) if h})
        return copie

    def oublier_client(self, client_id):
        """Retire un client enregistré (et ses codes en cours) → la fiche
        retirée, ou None s'il est inconnu. Oublier un client ne ferme PAS
        ses connexions : le rafraîchissement d'un jeton ne relit pas cette
        liste — elles se révoquent une à une (le jeton `oauth`). Le client
        oublié qui revient se ré-enregistre seul (RFC 7591)."""
        with self._guard:
            fiche = self._clients.pop(client_id, None)
            if fiche is None:
                return None
            for code in [c for c, d in self._codes.items() if d.get("client_id") == client_id]:
                self._codes.pop(code, None)
            self._save_clients()
        return dict(fiche) if isinstance(fiche, dict) else {}

    # ── URLs de base (derrière un proxy : les en-têtes X-Forwarded) ─────
    @staticmethod
    def _base_url(scope):
        headers = {k.lower(): v for k, v in scope.get("headers") or []}
        proto = (headers.get(b"x-forwarded-proto") or b"").decode() \
            or ("https" if scope.get("scheme") == "https" else "http")
        host = (headers.get(b"x-forwarded-host") or headers.get(b"host")
                or b"localhost").decode()
        return "%s://%s" % (proto, host)

    def resource_metadata_url(self, scope):
        return self._base_url(scope) + "/.well-known/oauth-protected-resource"

    # ── validation d'un access token (appelée par le moteur MCP) ────────
    def validate_access_token(self, token):
        """Les claims d'un access token vivant émis à un COMPTE (`cid`) ;
        None sinon (un jeton sans `cid` compris)."""
        claims = jwt_decode(token or "", self.secret)
        if claims and claims.get("typ") == "access" and isinstance(claims.get("cid"), int) \
                and not isinstance(claims.get("cid"), bool):
            return claims
        return None

    # ── l'app ASGI : metadata, register, authorize, token ───────────────
    def asgi_app(self):
        provider = self

        async def app(scope, receive, send):
            if scope["type"] != "http":
                return
            path = scope.get("path", "")
            method = scope.get("method", "GET").upper()
            if path.startswith("/.well-known/oauth-protected-resource"):
                return await provider._send_json(send, 200,
                                                 provider._prm(scope))
            if path.startswith("/.well-known/oauth-authorization-server"):
                return await provider._send_json(send, 200,
                                                 provider._asm(scope))
            try:
                if path == "/oauth/register" and method == "POST":
                    return await provider._register(scope, receive, send)
                if path == "/oauth/authorize" and method == "GET":
                    return await provider._authorize_page(scope, send)
                if path == "/oauth/authorize" and method == "POST":
                    return await provider._authorize_submit(scope, receive, send)
                if path == "/oauth/token" and method == "POST":
                    return await provider._token(scope, receive, send)
            except CorpsTropLong:
                # Levée par `_read_body`, le premier geste de ces endpoints :
                # rien n'est encore parti vers le client.
                return await provider._send_json(send, 413, {
                    "error": "invalid_request",
                    "error_description": "corps de requête trop long (%d octets au plus) — à "
                                         "faire : n'envoyer que les champs du protocole"
                                         % CORPS_MAX})
            await provider._send_json(send, 404, {"error": "not_found"})

        return app

    def _prm(self, scope):
        base = self._base_url(scope)
        return {
            "resource": base + "/mcp",
            "authorization_servers": [base],
            "bearer_methods_supported": ["header"],
            "resource_name": self.cfg.get("resource_name", "BI MCP"),
        }

    def _asm(self, scope):
        base = self._base_url(scope)
        return {
            "issuer": base,
            "authorization_endpoint": base + "/oauth/authorize",
            "token_endpoint": base + "/oauth/token",
            "registration_endpoint": base + "/oauth/register",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"],
            "scopes_supported": ["mcp"],
        }

    # ── RFC 7591 : un client s'enregistre seul ──────────────────────────
    async def _register(self, scope, receive, send):
        body = await self._read_body(scope, receive)
        try:
            req = json.loads(body.decode("utf-8") or "{}")
        except ValueError:
            req = None
        if not isinstance(req, dict):
            return await self._send_json(send, 400,
                                         {"error": "invalid_client_metadata"})
        uris = req.get("redirect_uris")
        if not isinstance(uris, list) or not uris \
                or any(hote_de_retour(u) is None for u in uris) \
                or sum(map(len, uris)) > RETOURS_SIGNES_MAX:
            return await self._send_json(send, 400, {
                "error": "invalid_redirect_uri",
                "error_description": "redirect_uris absentes ou invalides"})
        client_id = secrets.token_urlsafe(16)
        with self._guard:
            self._faire_place()
            self._clients[client_id] = {
                "redirect_uris": uris,
                "client_name": _nom_de_client(req.get("client_name")),
                "registered_at": int(time.time()),
                "a_servi": False,
            }
            self._save_clients()
        return await self._send_json(send, 201, {
            "client_id": client_id,
            "redirect_uris": uris,
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
        })

    def _faire_place(self):
        """Sous `_guard`, chez l'appelant : de quoi enregistrer un client de
        plus. Au-delà de `CLIENTS_MAX`, les plus anciens s'oublient. Ceux
        qui ont déjà obtenu une autorisation se comptent à part (`a_servi` ;
        une fiche qui ne le dit pas compte avec eux) : une rafale ne les
        chasse pas, et ils ne chassent pas celui qui attend la sienne. Un
        client oublié se ré-enregistre, et ses connexions restent
        (`oublier_client`)."""
        groupes = {True: [], False: []}
        for client_id, c in self._clients.items():
            c = c if isinstance(c, dict) else {"a_servi": False}
            quand = c.get("registered_at")
            groupes[bool(c.get("a_servi", True))].append(
                (quand if isinstance(quand, int) else 0, client_id))
        for groupe in groupes.values():
            groupe.sort(key=lambda fiche: fiche[0])
            for _, client_id in groupe[:max(0, len(groupe) - CLIENTS_MAX + 1)]:
                del self._clients[client_id]

    # ── /oauth/authorize : la page du compte, puis le code ──────────────
    _REQUIRED_AUTHZ = ("client_id", "redirect_uri", "state",
                       "code_challenge")

    def _authz_params(self, scope):
        q = parse_qs((scope.get("query_string") or b"").decode("utf-8"))
        return {k: (q.get(k) or [""])[0] for k in
                ("response_type", "client_id", "redirect_uri", "state",
                 "code_challenge", "code_challenge_method", "resource",
                 "scope")}

    def _check_authz(self, p):
        client = self._clients.get(p.get("client_id"))
        if not client:
            return "client inconnu — le client doit se (ré)enregistrer"
        if p.get("redirect_uri") not in client["redirect_uris"]:
            return "redirect_uri non enregistrée pour ce client"
        if hote_de_retour(p["redirect_uri"]) is None:
            # Rejugée ici : une fiche relue ne se croit pas sur parole.
            return "redirect_uri invalide — le client doit se (ré)enregistrer"
        if p.get("response_type", "code") != "code":
            return "seul response_type=code est accepté"
        if not p.get("code_challenge") \
                or p.get("code_challenge_method", "S256") != "S256":
            return "PKCE S256 obligatoire (OAuth 2.1)"
        return None

    async def _authorize_page(self, scope, send, error=""):
        p = self._authz_params(scope)
        pb = self._check_authz(p)
        if pb:
            return await self._send_json(send, 400,
                                         {"error": "invalid_request",
                                          "error_description": pb})
        client = self._clients.get(p["client_id"]) or {}
        # Le nom est libre à l'enregistrement ; l'hôte de retour, lui, ne ment
        # pas : la page dit où elle renvoie, à part du nom.
        name = html.escape(_nom_de_client(client.get("client_name")) or "Une application")
        hote = hote_de_retour(p["redirect_uri"])
        hote = "cet ordinateur (%s)" % hote if hote in _BOUCLE_LOCALE else hote
        hidden = "".join(
            '<input type="hidden" name="%s" value="%s">'
            % (k, html.escape(v or "", quote=True)) for k, v in p.items())
        err = ('<p style="color:#b00">%s</p>' % html.escape(error)) \
            if error else ""
        champ = ("style=\"width:100%;padding:.5rem;margin-top:.4rem;"
                 "box-sizing:border-box\"")
        if self._par_compte():
            # La personne est un compte du cockpit : son email et son mot de
            # passe — il n'y a pas d'autre identité.
            corps = ("<p><b>%s</b> demande l'accès à votre BI. Connectez-vous avec votre compte du "
                     "cockpit : cette page vous renverra ensuite vers <b>%s</b>.</p>"
                     "%s<form method=post>%s<input name=email type=email "
                     "autocomplete=username %s placeholder=\"email\" autofocus><input "
                     "name=mot_de_passe type=password autocomplete=current-password %s "
                     "placeholder=\"mot de passe\"><button style=\"margin-top:.8rem;padding:.5rem "
                     "1.2rem\">Autoriser</button></form><p "
                     "style=\"color:#777;font-size:.85rem\">Votre mot de passe n'est jamais "
                     "transmis à l'application. Vous pouvez couper cet accès à tout moment dans "
                     "« Mon compte », au cockpit.</p>"
                     % (name, html.escape(hote), err, hidden, champ, champ))
        else:
            corps = ("<p><b>%s</b> demande l'accès.</p>%s<p>Ce serveur n'a pas accès aux comptes "
                     "du cockpit : personne ne peut s'y connecter. À faire : demandez à la "
                     "personne qui maintient l'installation de relier l'accès de Claude à la base "
                     "du cockpit (<code>log_conn_factory</code>).</p>" % (name, err))
        page = ("<!doctype html><meta charset=utf-8>"
                "<title>Autorisation BI</title>"
                "<body style=\"font-family:system-ui;max-width:26rem;"
                "margin:8vh auto;padding:0 1rem;overflow-wrap:anywhere\">"
                "<h2>Autoriser l'accès à votre BI</h2>%s</body>" % corps)
        await send({"type": "http.response.start", "status": 200,
                    "headers": list(_ENTETES_PAGE)})
        await send({"type": "http.response.body", "body": page.encode()})

    async def _authorize_submit(self, scope, receive, send):
        body = await self._read_body(scope, receive)
        form = {k: v[0] for k, v in
                parse_qs(body.decode("utf-8")).items()}
        pb = self._check_authz(form)
        if pb:
            return await self._send_json(send, 400,
                                         {"error": "invalid_request",
                                          "error_description": pb})
        who, erreur = await _dans_un_fil(self._identifier, form)
        if not who:
            scope2 = dict(scope)
            scope2["query_string"] = urlencode(
                {k: form.get(k, "") for k in
                 ("response_type", "client_id", "redirect_uri", "state",
                  "code_challenge", "code_challenge_method", "resource",
                  "scope")}).encode()
            return await self._authorize_page(scope2, send, error=erreur)
        code = secrets.token_urlsafe(24)
        client = self._clients.get(form["client_id"]) or {}
        with self._guard:
            # Les codes échus partent : la table ne grossit pas.
            maintenant = time.time()
            for c in [c for c, d in self._codes.items() if d["exp"] < maintenant]:
                self._codes.pop(c, None)
            self._codes[code] = {
                "client_id": form["client_id"],
                "redirect_uri": form["redirect_uri"],
                "code_challenge": form["code_challenge"],
                "who": dict(who), "client_name": client.get("client_name") or "",
                "exp": time.time() + CODE_TTL_S,
            }
            if client.get("a_servi") is False:
                client["a_servi"] = True
                self._save_clients()
        sep = "&" if "?" in form["redirect_uri"] else "?"
        target = form["redirect_uri"] + sep + urlencode(
            {"code": code, "state": form.get("state", "")})
        await send({"type": "http.response.start", "status": 302,
                    "headers": [(b"location", target.encode("latin-1")),
                                (b"cache-control", b"no-store"),
                                (b"referrer-policy", b"no-referrer")]})
        await send({"type": "http.response.body", "body": b""})

    def _par_compte(self):
        return self.comptes is not None

    def _identifier(self, form):
        """→ (who, erreur). Le compte, par son email et son mot de passe —
        le message ne dit pas lequel des deux manque. Sans base méta,
        personne."""
        if not self._par_compte():
            return None, ("Ce serveur n'a pas accès aux comptes du cockpit : personne ne peut s'y "
                          "connecter. Dites-le à la personne qui maintient l'installation.")
        email = (form.get("email") or "").strip()
        mdp = form.get("mot_de_passe") or ""
        try:
            who = self.comptes.authentifier(email, mdp) if email else None
        except MotDePasseNonVerifie as e:
            return None, str(e)
        return who, ("Email ou mot de passe refusé, ou trop d'essais. Réessayez dans quelques "
                     "minutes. Si vous avez oublié votre mot de passe, demandez un nouveau lien à "
                     "la personne qui administre les comptes.")

    # ── /oauth/token : code -> jetons, refresh -> jetons ────────────────
    async def _token(self, scope, receive, send):
        body = await self._read_body(scope, receive)
        form = {k: v[0] for k, v in parse_qs(body.decode("utf-8")).items()}
        grant = form.get("grant_type", "")
        if grant == "authorization_code":
            code = form.get("code", "")
            with self._guard:
                # Le pop rend le code à usage unique : de deux échanges
                # concurrents, un seul le trouve.
                data = self._codes.pop(code, None)
            if not data or data["exp"] < time.time():
                return await self._send_json(send, 400,
                                             {"error": "invalid_grant"})
            if form.get("client_id") != data["client_id"] or \
                    form.get("redirect_uri", data["redirect_uri"]) \
                    != data["redirect_uri"]:
                return await self._send_json(send, 400,
                                             {"error": "invalid_grant"})
            verifier = form.get("code_verifier", "")
            digest = _b64url(hashlib.sha256(verifier.encode()).digest())
            if not hmac.compare_digest(digest.decode(),
                                       data["code_challenge"]):
                return await self._send_json(
                    send, 400, {"error": "invalid_grant",
                                "error_description": "PKCE : vérification "
                                                     "échouée"})
            try:
                jetons = await _dans_un_fil(
                    self._issue, data["who"], data["client_id"], data.get("client_name"))
            except CompteFerme:
                # Le compte, relu à l'émission, n'entre plus : rien d'émis, et
                # le code ne revient pas.
                return await self._send_json(send, 400, {
                    "error": "invalid_grant",
                    "error_description": "ce compte ne peut plus se connecter (fermé, ou sans mot "
                                         "de passe choisi) — à faire : faire rouvrir le compte par "
                                         "un superadmin (« Comptes », au cockpit), choisir son mot "
                                         "de passe avec le lien d'activation, puis reconnecter le "
                                         "connecteur"})
            if jetons is None:
                self._rendre_code(code, data)
                return await self._send_json(send, 503, {
                    "error": "temporarily_unavailable",
                    "error_description": "la base méta n'a pas pu créer le jeton — à faire : "
                                         "réessayer l'échange avec ce même code dans quelques "
                                         "instants (il reste valable jusqu'à son échéance)"},
                    retry_after=REESSAI_S)
            return await self._send_json(send, 200, jetons)
        if grant == "refresh_token":
            refresh = form.get("refresh_token", "")
            client_id = form.get("client_id", "")
            if refresh.startswith("dj1.") and self._par_compte():
                # Le refresh d'un compte : un jeton opaque, résolu dans la
                # base méta — révoqué, il ne rend plus rien, et l'access
                # token qui en dérive (`rid`) est refusé aussitôt par le
                # moteur. Il glisse ; on le rend tel quel.
                # Lié au client qui l'a obtenu : volé, il ne se rejoue pas
                # d'ailleurs.
                # La base méta muette : le refresh ne se juge pas — 503
                # `temporarily_unavailable`, que le client réessaie en gardant
                # son jeton. `invalid_grant` dit un refresh MORT (inconnu,
                # révoqué, d'un autre client) : le client le jette, et la
                # personne devrait reconnecter Claude à la main.
                try:
                    who = await _dans_un_fil(self.comptes.resoudre, refresh, client_id)
                except Exception:  # noqa: BLE001 — base muette : invérifiable, pas révoqué
                    return await self._send_json(send, 503, {
                        "error": "temporarily_unavailable",
                        "error_description": "la base méta n'a pas répondu — à faire : réessayer "
                                             "dans quelques instants (ce jeton reste valable)"},
                        retry_after=REESSAI_S)
                if not who:
                    return await self._send_json(send, 400,
                                                 {"error": "invalid_grant"})
                jetons = await _dans_un_fil(self._issue, who, client_id, None, refresh)
                if jetons is None:
                    # Rien d'émis : le 503 du grant code, jamais un `200 null`.
                    return await self._send_json(send, 503, {
                        "error": "temporarily_unavailable",
                        "error_description": "le jeton n'a pas pu être créé — à faire : réessayer "
                                             "dans quelques instants (ce jeton reste valable)"},
                        retry_after=REESSAI_S)
                return await self._send_json(send, 200, jetons)
            claims = jwt_decode(refresh, self.secret)
            if claims and claims.get("typ") == "refresh":
                # Un refresh JWT : le format des badges, qui n'identifient
                # personne.
                return await self._send_json(send, 400, {
                    "error": "invalid_grant",
                    "error_description": "ancien jeton : il faut maintenant un compte (0.49.4) — à "
                                         "faire : reconnecter le connecteur avec l'email et le mot "
                                         "de passe de ton compte"})
            return await self._send_json(send, 400, {"error": "invalid_grant"})
        return await self._send_json(send, 400,
                                     {"error": "unsupported_grant_type"})

    def _rendre_code(self, code, data):
        """Remet dans la table un code dont l'émission a échoué (le 503) :
        tel qu'il était, son échéance d'origine jamais prolongée. Le code
        d'un client oublié entre-temps (`oublier_client`) ne revient pas."""
        with self._guard:
            if data["client_id"] in self._clients:
                self._codes.setdefault(code, data)

    def _issue(self, who, client_id, client_name=None, refresh=None):
        """L'access token (JWT, une heure, qui porte le compte : `cid`) et le
        refresh token, opaque et révocable (`comptes_core`, nature `oauth`),
        lié au client qui l'a obtenu. None si le refresh ne s'émet pas (la
        base méta muette) : aucun jeton sans compte.

        L'access token porte aussi `rid` : l'identifiant du jeton `oauth` dont
        il dérive (rendu par `comptes.emettre`, ou par `comptes.resoudre` dans
        `who`). Le moteur refuse un `rid` révoqué à chaque appel : révoquer une
        connexion Claude ferme aussi l'access token déjà émis, sans attendre
        son heure. Un refresh neuf dont l'id ne se relit pas n'émet donc rien
        (None) ; un compte qui n'entre plus, relu par `comptes.emettre`, non
        plus (`CompteFerme`, qui remonte à l'appelant). Avec `refresh`, rien
        ne se relit ici : `who` vient de `comptes.resoudre` (le compte actif,
        le `rid` posé) ; un `who` qui ne porte pas de `rid` — un appel
        direct, jamais le token endpoint — donne un access token sans `rid`,
        qui vit jusqu'à son `exp`."""
        if who.get("compte_id") is None or self.comptes is None:
            return None
        rid = who.get("rid")
        if refresh is None:
            emis = self.comptes.emettre(who, client_id, client_name)
            # `(clair, id du jeton)`, ou None.
            refresh, rid = emis if isinstance(emis, tuple) else (None, None)
            if refresh is None or not isinstance(rid, int) or isinstance(rid, bool):
                return None
        now = int(time.time())
        claims = {"typ": "access", "sub": who["who"], "profile": who["profile"],
                  "cid": int(who["compte_id"]), "iat": now, "exp": now + ACCESS_TTL_S,
                  "jti": secrets.token_urlsafe(8)}
        if isinstance(rid, int) and not isinstance(rid, bool):
            claims["rid"] = rid
        access = jwt_encode(claims, self.secret)
        return {"access_token": access, "token_type": "Bearer",
                "expires_in": ACCESS_TTL_S, "refresh_token": refresh,
                "scope": "mcp"}

    # ── plomberie ASGI ──────────────────────────────────────────────────
    @staticmethod
    async def _read_body(scope, receive):
        """Le corps de la requête, `CORPS_MAX` octets au plus — sinon
        `CorpsTropLong` : AVANT toute lecture quand `Content-Length`
        l'annonce, et dès que le flux ASGI le dépasse sinon (un corps envoyé
        par morceaux, ou qui ment sur sa longueur, ne passe pas mieux). Un
        `Content-Length` illisible ne décide rien : le compte des octets
        tranche."""
        headers = {k.lower(): v for k, v in scope.get("headers") or []}
        try:
            annonce = int(headers.get(b"content-length") or b"")
        except ValueError:
            annonce = None
        if annonce is not None and annonce > CORPS_MAX:
            raise CorpsTropLong()
        morceaux, total = [], 0
        while True:
            msg = await receive()
            morceau = msg.get("body", b"")
            total += len(morceau)
            if total > CORPS_MAX:
                raise CorpsTropLong()
            morceaux.append(morceau)
            if not msg.get("more_body"):
                return b"".join(morceaux)

    @staticmethod
    async def _send_json(send, status, payload, retry_after=None):
        raw = json.dumps(payload, ensure_ascii=False).encode()
        entetes = [(b"content-type", b"application/json"), (b"cache-control", b"no-store")]
        if retry_after is not None:
            entetes.append((b"retry-after", str(int(retry_after)).encode()))
        await send({"type": "http.response.start", "status": status,
                    "headers": entetes})
        await send({"type": "http.response.body", "body": raw})
