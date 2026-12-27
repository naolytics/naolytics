"""La marque de l'instance : le logo et les icônes du cockpit, depuis UNE image.

    python3 -m core.marque_core poser CHEMIN_IMAGE

Le client donne son logo (un PNG, un JPEG, un SVG…) ; le cockpit en tire :

  web/marque/logo.png       le logo, dans la barre et sur l'écran de connexion
  web/marque/icone.png      l'icône de l'onglet du navigateur, 96 × 96
  web/marque/icone-180.png  l'icône de l'écran d'accueil d'un téléphone, 180 × 180

Le gabarit `web/index.html` les déclare déjà (favicon, apple-touch-icon). Si
la coquille porte encore le monogramme du gabarit (`<span class="logo">`), il
devient `<img class="logo" src="/static/marque/logo.png">` : le logo apparaît
au prochain rechargement, sans rien éditer à la main. Une coquille qui porte
autre chose (un logo à elle) n'est pas touchée — la commande le dit.

Le redimensionnement passe par `sips`, l'outil d'images livré avec macOS :
l'image tient dans le carré (rapport gardé), puis le carré se complète. Sans
`sips` (Linux, Windows), les trois fichiers sont des COPIES de l'image, sans
redimensionnement : le navigateur les met à l'échelle, et la commande dit
comment les refaire au carré. Jamais Pillow : le châssis reste stdlib, et un
module de plus à installer pour trois icônes serait un geste de console de
plus — l'inverse du but.

L'exécutant des commandes est INJECTABLE (`executer`) : les tests ne lancent
jamais `sips`.
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import cli_core
from .sync import config as _config

DOSSIER = Path("web") / "marque"
LOGO = "logo.png"
ICONES = (("icone.png", 96), ("icone-180.png", 180))
# Le monogramme du gabarit : la seule forme que la commande remplace.
_MONOGRAMME = re.compile(r'<span class="logo"[^>]*>[^<]*</span>')
_IMG_LOGO = '<img class="logo" src="/static/marque/logo.png" alt="" aria-hidden="true">'


def _executer(argv):
    """Lance `argv` ; → (code, sortie d'erreur). Jamais de shell."""
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)
    return r.returncode, (r.stderr or "").strip()


def sips_disponible():
    return sys.platform == "darwin" and shutil.which("sips") is not None


def _sips_logo(source, cible, executer):
    return executer(["sips", "-s", "format", "png", str(source), "--out", str(cible)])


def _sips_icone(source, cible, cote, executer):
    """L'image tient dans un carré de `cote` (rapport gardé, -Z), puis le
    carré se complète (-p) : une icône ne se déforme pas."""
    code, err = executer(["sips", "-s", "format", "png", "-Z", str(cote), str(source), "--out", str(cible)])
    if code:
        return code, err
    return executer(["sips", "-p", str(cote), str(cote), str(cible), "--out", str(cible)])


def adopter_logo(index):
    """Remplace le monogramme du gabarit par l'image du logo dans
    `index` (web/index.html). → 'pose' | 'deja' | 'absent' (rien de
    reconnu : la coquille porte autre chose) | 'illisible'."""
    try:
        html = index.read_text(encoding="utf-8")
    except OSError:
        return "illisible"
    if "/static/marque/logo.png" in html:
        return "deja"
    trouves = _MONOGRAMME.findall(html)
    if len(trouves) != 1:
        return "absent"
    index.write_text(_MONOGRAMME.sub(_IMG_LOGO, html, count=1), encoding="utf-8")
    return "pose"


# Les signatures des images qu'un navigateur lit : ce qui part sous
# /static/ (public, sans compte) et dans l'image du déploiement doit en être
# une — jamais un `.env`, une clé, un relevé, quelle que soit son extension.
_SIGNATURES = ((b"\x89PNG\r\n\x1a\n", "PNG"), (b"\xff\xd8\xff", "JPEG"),
               (b"GIF87a", "GIF"), (b"GIF89a", "GIF"))


def nature_image(source):
    """« PNG », « JPEG », « GIF », « WebP » ou « SVG » d'après les premiers
    octets de `source` — un SVG sans script —, sinon None."""
    try:
        with open(str(source), "rb") as f:
            tete = f.read(4096)
    except OSError:
        return None
    for sig, nom in _SIGNATURES:
        if tete.startswith(sig):
            return nom
    if tete[:4] == b"RIFF" and tete[8:12] == b"WEBP":
        return "WebP"
    texte = tete.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if (texte.startswith(b"<svg") or (texte.startswith(b"<?xml") and b"<svg" in texte)) \
            and b"<script" not in texte and b"javascript:" not in texte:
        return "SVG"
    return None


def poser(source, root=None, executer=None, sips=None, dire=print):
    """Pose le logo et les deux icônes depuis `source`. → 0 si tout est posé
    (redimensionné ou copié), 1 sinon. `sips` : None = détecter."""
    executer = executer or _executer
    racine = Path(root) if root is not None else _config.racine()
    source = Path(source).expanduser()
    if not source.is_file():
        dire("introuvable : %s — donnez le chemin d'une image (PNG, JPEG, SVG…)" % source)
        return 1
    if source.name.startswith(".") or nature_image(source) is None:
        # Tout ce qui est posé ici se sert sous /static/, sans compte : un
        # fichier qui n'est pas une image (un .env, une clé) n'y va jamais.
        dire("refusé : %s n'est pas une image (PNG, JPEG, GIF, WebP, ou SVG sans script) — rien "
             "n'a changé" % source.name)
        return 1
    avec_sips = sips_disponible() if sips is None else bool(sips)
    if not avec_sips and nature_image(source) == "SVG":
        # Copié sans conversion, un SVG se servirait sous un nom en .png, en
        # image/png : les navigateurs ne reconnaissent pas un SVG à son
        # contenu — logo et favicon cassés.
        dire("refusé : %s est un SVG, et cet ordinateur ne sait pas le convertir (sips absent) — "
             "donnez un PNG ou un JPEG exporté depuis le SVG ; rien n'a changé" % source.name)
        return 1
    dossier = racine / DOSSIER
    dossier.mkdir(parents=True, exist_ok=True)
    if avec_sips:
        code, err = _sips_logo(source, dossier / LOGO, executer)
        for nom, cote in ICONES:
            if code:
                break
            code, err = _sips_icone(source, dossier / nom, cote, executer)
        if code:
            dire("sips a refusé l'image (%s) — essayez un PNG ou un JPEG." % (err or "code %d" % code))
            return 1
        dire("posé : %s, %s (96 × 96), %s (180 × 180)" % (
            DOSSIER / LOGO, DOSSIER / ICONES[0][0], DOSSIER / ICONES[1][0]))
    else:
        for nom in (LOGO,) + tuple(n for n, _ in ICONES):
            shutil.copyfile(str(source), str(dossier / nom))
        dire("copié sans redimensionner (sips n'est pas là) : %s, %s, %s" % (
            DOSSIER / LOGO, DOSSIER / ICONES[0][0], DOSSIER / ICONES[1][0]))
        dire("  le navigateur les met à l'échelle ; pour des icônes au carré, refaites-les "
             "en 96 × 96 et 180 × 180 (PNG) sous les mêmes noms.")
        if nature_image(source) != "PNG":
            dire("  l'image n'est pas un PNG : elle garde son format (JPEG, GIF, WebP) sous un nom "
                 "en .png — les navigateurs la reconnaissent, une conversion en PNG reste plus sûre.")
    etat = adopter_logo(racine / "web" / "index.html")
    if etat == "pose":
        dire("web/index.html : le logo remplace le monogramme (rechargez le cockpit).")
    elif etat == "absent":
        dire("web/index.html : la marque n'est pas le monogramme du gabarit — laissée telle quelle ; "
             "pour le logo, mettez %s dans .brand." % _IMG_LOGO)
    elif etat == "illisible":
        dire("web/index.html introuvable : le logo est enregistré, la page n'a pas changé.")
    for ligne in coquille_a_completer(racine):
        dire(ligne)
    return 0


def coquille_a_completer(racine):
    """Ce qu'une coquille doit encore recevoir pour que les icônes posées
    servent : les deux `<link>` du gabarit (sans eux, le navigateur ne
    demande ni le favicon ni l'icône d'accueil), et le retrait de la règle
    `.brand .logo` d'`instance.css` (elle peint l'accent derrière l'image).
    → des lignes à dire, [] si rien ne manque."""
    out = []
    try:
        html = (Path(racine) / "web" / "index.html").read_text(encoding="utf-8")
    except OSError:
        return out
    if "/static/marque/" + ICONES[0][0] not in html:
        out.append("web/index.html ne déclare pas les icônes : ajoutez dans son <head> <link "
                   "rel=\"icon\" type=\"image/png\" href=\"/static/marque/%s\"> et <link "
                   "rel=\"apple-touch-icon\" href=\"/static/marque/%s\"> — sans eux, l'icône ne "
                   "s'affiche pas." % (ICONES[0][0], ICONES[1][0]))
    try:
        css = (Path(racine) / "web" / "instance.css").read_text(encoding="utf-8")
    except OSError:
        css = ""
    if re.search(r"\.brand\s+\.logo\b", css):
        out.append("web/instance.css contient encore une règle `.brand .logo` (le monogramme "
                   "d'avant) : retirez-la — elle met une couleur derrière l'image du logo.")
    return out


def main(argv=None):
    p = cli_core.Analyseur(prog="python3 -m core.marque_core",
                           description="La marque du cockpit : le logo et les icônes, depuis une image.")
    sp = p.add_subparsers(dest="cmd", required=True)
    a = sp.add_parser("poser", help="crée web/marque/logo.png, icone.png et icone-180.png depuis "
                                    "une image")
    a.add_argument("image", help="le chemin de l'image (PNG, JPEG, SVG…)")
    args = p.parse_args(argv)
    if args.cmd == "poser":
        return poser(args.image)
    return 2


if __name__ == "__main__":
    sys.exit(main())
