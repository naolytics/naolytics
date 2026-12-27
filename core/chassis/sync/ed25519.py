"""Vérification de signatures Ed25519 en PUR Python (RFC 8032, § 5.1).

Pourquoi réécrire ce qui existe dans `cryptography` : le châssis descend
dans des instances qui n'ont ni venv ni droit d'installer un paquet dans
le runner CI — et une vérification de signature qui exige `pip install`
ne vérifie rien le jour où l'installation échoue. La VÉRIFICATION seule
est implémentée : l'instance ne signe jamais rien, elle ne fait que
contrôler ce que le control plane lui envoie. Signer vit côté control
plane et outil de release, avec `cryptography`.

Ce code n'a aucune ambition de performance ni de résistance aux attaques
par canal auxiliaire : il ne manipule aucun secret (clé publique, message
public, signature publique). Une vérification prend quelques millisecondes
en Python pur — négligeable pour une synchro quotidienne.

Validé dans le repo core sur les vecteurs officiels de la RFC 8032 § 7.1
et par croisement avec `cryptography` (tests/test_ed25519.py).
"""
import hashlib

# ── les constantes de la courbe (RFC 8032 § 5.1) ────────────────────────────

P = 2 ** 255 - 19                                     # le corps premier
L = 2 ** 252 + 27742317777372353535851937790883648493  # l'ordre du sous-groupe
D = (-121665 * pow(121666, P - 2, P)) % P             # d = -121665/121666
I = pow(2, (P - 1) // 4, P)                           # sqrt(-1) mod p

# Le point de base B en coordonnées affines (x, y) — y = 4/5, x pair.
_BY = (4 * pow(5, P - 2, P)) % P


def _recover_x(y, sign):
    """x tel que x² = (y² − 1)/(d·y² + 1), de parité `sign` ; None si le
    point n'est pas sur la courbe (§ 5.1.3)."""
    if y >= P:
        return None
    u = (y * y - 1) % P
    v = (D * y * y + 1) % P
    # x = (u/v)^((p+3)/8) via l'identité x = u·v³·(u·v⁷)^((p−5)/8)
    x = (u * pow(v, 3, P) * pow(u * pow(v, 7, P), (P - 5) // 8, P)) % P
    vx2 = (v * x * x) % P
    if vx2 == u:
        pass
    elif vx2 == (-u) % P:
        x = (x * I) % P
    else:
        return None
    if x == 0 and sign == 1:
        return None
    if (x & 1) != sign:
        x = P - x
    return x


_BX = _recover_x(_BY, 0)
# Coordonnées étendues (X, Y, Z, T) avec x = X/Z, y = Y/Z, x·y = T/Z.
_B = (_BX, _BY, 1, (_BX * _BY) % P)
_IDENTITY = (0, 1, 1, 0)


def _add(p, q):
    """Addition de points, formules « add-2008-hwcd-3 » (complètes sur la
    courbe tordue d'Edwards a = −1) — pas de cas particulier à traiter."""
    x1, y1, z1, t1 = p
    x2, y2, z2, t2 = q
    a = ((y1 - x1) * (y2 - x2)) % P
    b = ((y1 + x1) * (y2 + x2)) % P
    c = (2 * t1 * t2 * D) % P
    d = (2 * z1 * z2) % P
    e, f, g, h = b - a, d - c, d + c, b + a
    return ((e * f) % P, (g * h) % P, (f * g) % P, (e * h) % P)


def _mul(s, p):
    """[s]P par doublement-addition — s est public, aucun besoin de temps
    constant."""
    acc = _IDENTITY
    while s > 0:
        if s & 1:
            acc = _add(acc, p)
        p = _add(p, p)
        s >>= 1
    return acc


def _decode_point(b):
    """Décode 32 octets little-endian (y + bit de signe de x) en coordonnées
    étendues ; None si invalide."""
    if len(b) != 32:
        return None
    y = int.from_bytes(b, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _recover_x(y, sign)
    if x is None:
        return None
    return (x, y, 1, (x * y) % P)


def _equal(p, q):
    """Égalité projective : X1·Z2 == X2·Z1 et Y1·Z2 == Y2·Z1."""
    x1, y1, z1, _ = p
    x2, y2, z2, _ = q
    return ((x1 * z2 - x2 * z1) % P == 0) and ((y1 * z2 - y2 * z1) % P == 0)


def verify(pubkey_bytes, message_bytes, signature_bytes):
    """Vrai si `signature_bytes` (64 octets) signe `message_bytes` sous la clé
    publique `pubkey_bytes` (32 octets). Jamais d'exception : toute entrée
    malformée vaut « signature invalide » — c'est la réponse sûre.

    Contrôles de la RFC 8032 § 5.1.7 : S < L (rejet des signatures
    malléables), R et A décodables, puis l'équation [S]B = R + [k]A avec
    k = SHA-512(R ‖ A ‖ M) mod L — la forme non cofactorisée, celle que
    `cryptography`/libsodium appliquent en pratique.
    """
    try:
        if not isinstance(pubkey_bytes, (bytes, bytearray)) or len(pubkey_bytes) != 32:
            return False
        if not isinstance(signature_bytes, (bytes, bytearray)) or len(signature_bytes) != 64:
            return False
        if not isinstance(message_bytes, (bytes, bytearray)):
            return False
        pubkey_bytes = bytes(pubkey_bytes)
        signature_bytes = bytes(signature_bytes)
        r_bytes, s_bytes = signature_bytes[:32], signature_bytes[32:]
        s = int.from_bytes(s_bytes, "little")
        if s >= L:
            return False
        a = _decode_point(pubkey_bytes)
        r = _decode_point(r_bytes)
        if a is None or r is None:
            return False
        h = hashlib.sha512(r_bytes + pubkey_bytes + bytes(message_bytes)).digest()
        k = int.from_bytes(h, "little") % L
        return _equal(_mul(s, _B), _add(r, _mul(k, a)))
    except Exception:  # noqa: BLE001 — une entrée exotique ne vaut jamais « valide »
        return False
