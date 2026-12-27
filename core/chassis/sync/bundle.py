"""Le bundle de release : téléchargement, hash, signature, extraction SÛRE.

Un bundle est `doctrine-core-<version>.tar.gz`, racine interne
`doctrine-core-<version>/`, contenant `VERSION`, `manifest.json`, `core/`
et `templates/`. Le control plane publie `latest.json` (public) qui porte
la version, le sha256 du tar.gz et la signature Ed25519 du message
`version + "\\n" + sha256 + "\\n" + released`. La signature couvre donc le
contenu du bundle par son hash : vérifier = recalculer le hash, puis
vérifier la signature sous une clé de `licence.CORE_PUBKEYS`.

Pourquoi une extraction manuelle et pas `tarfile.extractall` : un tar est
une liste d'ordres d'écriture. Un chemin absolu, un `..`, un lien
symbolique vers `/etc` ou un membre hors de la racine attendue — chacun
de ces cas écrit hors du répertoire prévu. Le bundle est signé, mais la
signature dit « le core l'a publié », pas « l'outil de release est sans
bug » : on refuse tout membre qui n'est pas un fichier ou un dossier
ordinaire sous `doctrine-core-<version>/`.

Un troisième appel, `fetch_licence` (`POST /v1/licence`), demande au
control plane la clé de licence COURANTE de l'instance, sous les mêmes
règles : https hors hôte local, aucune redirection, `Bearer` posé à la
main, délai et corps bornés. La clé reçue n'est jamais crue sur parole :
l'appelant la vérifie (`licence.valable`) avant de l'écrire.

Deux familles d'erreurs, distinguées pour que la CLI réponde juste :
`NetworkError` (injoignable, timeout, 5xx : « état inchangé », sortie 0)
et `AccessDenied` (401/403 : la licence, avec le statut que le serveur
renvoie — une information, que seul un `revoked` rend restrictive).
"""
import hashlib
import json
import tarfile
import urllib.error
import urllib.request
from pathlib import Path

USER_AGENT = "doctrine-sync"
ROOT_PREFIX = "doctrine-core-"
# La borne du control plane (50 Mo) : un bundle du core pèse quelques
# centaines de Ko ; au-delà, ce n'est pas un bundle — on cesse de lire
# plutôt que de remplir le disque du runner.
MAX_BUNDLE_BYTES = 50 * 1024 * 1024


class NetworkError(Exception):
    """Control plane injoignable (DNS, connexion, timeout, réponse 5xx…)."""


class NoRelease(NetworkError):
    """`latest.json` répond 404 : le control plane vit mais n'a encore rien
    publié. Un `NetworkError` pour qui ne distingue pas ; la CLI, elle,
    le dit avec ses mots."""


def check_url(control_plane):
    """`ValueError` si l'URL du control plane n'est pas en `https://` — le
    jeton de licence part en `Authorization: Bearer`, il ne voyage pas en
    clair. Seule exception : l'hôte local (les tests, un control plane de
    développement sur le poste)."""
    from urllib.parse import urlsplit
    u = urlsplit(str(control_plane or ""))
    if u.scheme == "https":
        return
    if u.scheme == "http" and (u.hostname or "") in ("127.0.0.1", "localhost", "::1"):
        return
    raise ValueError("control_plane doit être une URL https:// (reçu %r) — le jeton de licence ne "
                     "s'envoie pas en clair" % (control_plane,))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Aucune redirection suivie : urllib recopierait `Authorization` vers
    l'hôte de destination, quel qu'il soit. Le control plane répond
    directement ; une 3xx est traitée comme un refus réseau."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect())


class AccessDenied(Exception):
    """401/403 du control plane : la licence ne donne pas droit au bundle."""

    def __init__(self, http_status, status=None, error=None, revoque_le=None):
        super().__init__(error or "accès refusé (%s)" % http_status)
        self.http_status = http_status
        self.status = status or "expired"   # ce que le marqueur prendra
        self.error = error
        # L'instant (horloge du control plane) où un refus `revoked` a été
        # lu : toute clé émise avant est d'avant la révocation. Un entier, ou
        # None — une valeur d'une autre forme ne se garde pas (elle ne
        # pourrait que restreindre, mais un plancher illisible ne se compare
        # à rien).
        self.revoque_le = (revoque_le if isinstance(revoque_le, int)
                           and not isinstance(revoque_le, bool) else None)


def _open(url, timeout, token=None, data=None):
    """La réponse de `url` — un `GET`, ou un `POST` JSON quand `data` (des
    octets) est donné. Les erreurs suivent le contrat du module."""
    headers = {"User-Agent": USER_AGENT}
    if token:
        headers["Authorization"] = "Bearer %s" % token
    if data is not None:
        headers["Content-Type"] = "application/json"
        headers["Accept"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="POST" if data is not None else "GET")
    try:
        return _OPENER.open(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            body = {}
            try:
                body = json.loads(e.read().decode("utf-8"))
            except Exception:  # noqa: BLE001 — un 401 sans JSON reste un 401
                body = {}
            if not isinstance(body, dict):
                body = {}
            raise AccessDenied(e.code, status=body.get("status"),
                               error=body.get("error"),
                               revoque_le=body.get("revoque_le")) from None
        if 300 <= e.code < 400:
            raise NetworkError("redirection refusée (HTTP %s sur %s) — le control plane "
                               "doit répondre directement" % (e.code, url)) from None
        if e.code == 404 and url.endswith("/latest.json"):
            raise NoRelease("aucune release publiée sur %s" % url) from None
        raise NetworkError("HTTP %s sur %s" % (e.code, url)) from None
    except Exception as e:  # noqa: BLE001 — URLError, socket, ssl, timeout…
        raise NetworkError("%s : %s" % (type(e).__name__, e)) from None


def _read(resp, n):
    """Une lecture du corps sous le même contrat que l'ouverture : un délai
    dépassé ou une connexion coupée PENDANT le corps est un `NetworkError`
    (état inchangé, sortie 0), pas une erreur interne."""
    try:
        return resp.read(n)
    except Exception as e:  # noqa: BLE001 — timeout, IncompleteRead, reset…
        raise NetworkError("lecture interrompue (%s : %s)" % (type(e).__name__, e)) from None


def fetch_latest(control_plane, timeout=15):
    """`GET {control_plane}/latest.json` → dict. `NetworkError` sinon
    (`NoRelease`, sa sous-classe, sur 404)."""
    url = control_plane.rstrip("/") + "/latest.json"
    with _open(url, timeout) as resp:
        raw = _read(resp, 1 << 20)  # un latest.json fait quelques centaines d'octets
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception:  # noqa: BLE001
        raise NetworkError("latest.json illisible") from None
    if not isinstance(data, dict) or not data.get("version"):
        raise NetworkError("latest.json sans version")
    return data


# Une réponse de licence fait quelques centaines d'octets (la clé, son
# instance, ses dates) : au-delà, ce n'en est pas une.
MAX_LICENCE_BYTES = 1 << 16


def fetch_licence(control_plane, token, timeout=15):
    """`POST {control_plane}/v1/licence` avec la clé `token` en `Bearer` →
    la réponse (dict : `cle`, `instance_id`, `tier`, `fin`, `arret`,
    `status`). Le corps envoyé est vide (`{}`) : le control plane identifie
    l'instance par la clé présentée, rien d'autre. `ValueError` si l'adresse
    n'est pas en https (hors hôte local : la clé ne voyage pas en clair) ;
    `AccessDenied` sur 401/403 (dont `status == "revoked"`) ; `NetworkError`
    sinon — un control plane qui ne connaît pas la route (404 ou 405) se lit
    « injoignable ». Le message d'une erreur ne porte jamais la clé."""
    check_url(control_plane)
    url = control_plane.rstrip("/") + "/v1/licence"
    with _open(url, timeout, token=token, data=b"{}") as resp:
        raw = _read(resp, MAX_LICENCE_BYTES + 1)
    if len(raw) > MAX_LICENCE_BYTES:
        raise NetworkError("réponse de licence trop volumineuse (> %d octets)"
                           % MAX_LICENCE_BYTES)
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception:  # noqa: BLE001
        raise NetworkError("réponse de licence illisible") from None
    if not isinstance(data, dict):
        raise NetworkError("réponse de licence illisible")
    return data


def download(control_plane, version, token, dest, timeout=15):
    """`GET /v1/bundle/{version}` avec le jeton → écrit `dest`, retourne le
    chemin. `AccessDenied` sur 401/403, `NetworkError` sinon."""
    url = "%s/v1/bundle/%s" % (control_plane.rstrip("/"), version)
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    with _open(url, timeout, token=token) as resp, open(dest, "wb") as f:
        while True:
            chunk = _read(resp, 1 << 16)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_BUNDLE_BYTES:
                raise NetworkError("bundle %s trop volumineux (> %d octets)"
                                   % (version, MAX_BUNDLE_BYTES))
            f.write(chunk)
    return dest


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def signed_message(version, sha256, released):
    """Les octets signés par le control plane — EXACTEMENT ceux-là."""
    return ("%s\n%s\n%s" % (version, sha256, released)).encode("utf-8")


def verify_signature(latest, pubkeys=None):
    """Vrai si `latest.signature` (base64) signe le message construit depuis
    `latest` sous la clé `latest.kid`."""
    import base64
    from . import ed25519, licence
    keys = licence.CORE_PUBKEYS if pubkeys is None else pubkeys
    try:
        pub = bytes.fromhex(keys[latest.get("kid")])
        sig = base64.b64decode(latest.get("signature") or "")
    except Exception:  # noqa: BLE001 — kid inconnu, hex ou base64 invalides
        return False
    msg = signed_message(latest.get("version"), latest.get("sha256"),
                         latest.get("released"))
    return ed25519.verify(pub, msg, sig)


def verify_bundle(tar_path, latest, pubkeys=None):
    """(ok, raison). Hash d'abord (le plus fréquent : téléchargement
    tronqué), signature ensuite."""
    actual = sha256_file(tar_path)
    if actual != str(latest.get("sha256") or "").lower():
        return False, "sha256 du bundle différent de latest.json (%s… ≠ %s…)" % (
            actual[:12], str(latest.get("sha256") or "?")[:12])
    if not verify_signature(latest, pubkeys):
        return False, "signature de la release invalide (kid %r)" % latest.get("kid")
    return True, "hash et signature vérifiés"


def _member_ok(member, root):
    """Un membre acceptable : fichier ou dossier ordinaire, chemin relatif
    sans `..`, sous `root/`."""
    name = member.name
    if not (member.isfile() or member.isdir()):
        return False  # liens, périphériques, fifos : jamais
    if name.startswith("/") or name.startswith("\\") or "\x00" in name:
        return False
    parts = name.split("/")
    if any(p in ("..", "") for p in parts[:-1]) or parts[-1] == "..":
        return False
    if parts[0] != root:
        return False
    return True


def extract(tar_path, dest_dir, version=None):
    """Extrait le bundle sous `dest_dir` et retourne le chemin de sa racine
    `doctrine-core-<version>/`. Refuse (ValueError) tout membre dangereux
    — le bundle entier, pas seulement le membre : un tar qui contient un
    lien symbolique n'est pas un bundle du core."""
    dest_dir = Path(dest_dir)
    with tarfile.open(tar_path, "r:gz") as tar:
        members = tar.getmembers()
        if not members:
            raise ValueError("bundle vide")
        if version:
            root = ROOT_PREFIX + str(version)
        else:
            root = members[0].name.split("/")[0]
            if not root.startswith(ROOT_PREFIX):
                raise ValueError("racine inattendue dans le bundle : %r" % root)
        total = 0
        for m in members:
            if not _member_ok(m, root):
                raise ValueError("membre refusé dans le bundle : %r" % m.name)
            total += max(0, int(m.size or 0))
            if total > MAX_BUNDLE_BYTES:
                raise ValueError("bundle trop volumineux une fois extrait (> %d octets)"
                                 % MAX_BUNDLE_BYTES)
        for m in members:
            target = dest_dir / m.name
            # Ceinture et bretelles : le chemin résolu reste sous dest_dir.
            if dest_dir.resolve() not in target.resolve().parents and target.resolve() != dest_dir.resolve():
                raise ValueError("membre hors du répertoire cible : %r" % m.name)
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            src = tar.extractfile(m)
            with open(target, "wb") as f:
                while True:
                    chunk = src.read(1 << 16)
                    if not chunk:
                        break
                    f.write(chunk)
    root_dir = dest_dir / root
    if not (root_dir / "manifest.json").is_file():
        raise ValueError("bundle sans manifest.json sous %s/" % root)
    return root_dir


def version_of(src_root):
    """La version d'un arbre extrait : `VERSION`, sinon le nom de la racine."""
    f = Path(src_root) / "VERSION"
    if f.is_file():
        v = f.read_text(encoding="utf-8").strip()
        if v:
            return v
    name = Path(src_root).name
    return name[len(ROOT_PREFIX):] if name.startswith(ROOT_PREFIX) else None
