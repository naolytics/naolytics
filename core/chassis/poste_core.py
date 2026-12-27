"""L'exécutant du POSTE — les synchros que le worker ne peut pas faire (MANAGED par doctrine-core).

La ligne de commande, ses règles et ses sorties : `USAGE` et `EPILOG`.

Certaines sources ne se joignent que du poste : un dossier où quelqu'un
dépose des exports, une base dont l'hébergeur filtre les adresses (sans
adresse de sortie dédiée pour le worker). Leurs synchros tournent donc ICI,
à intervalle régulier, par une tâche planifiée de l'utilisateur — launchd
sur macOS, `systemd --user` sous Linux ; elles écrivent les répliques
brutes de l'entrepôt, et le worker les modélise à son passage suivant (la
couche modélisée ne tourne qu'au worker : deux rechargements simultanés se
marcheraient dessus). Le poste éteint, la synchro vieillit — et la
fraîcheur du cockpit le montre : chaque synchro écrit son `run_log`.

Les étapes se DÉCLARENT dans `.doctrine.json`, jamais dans ce module :

    "poste": {"etapes": [["synchro des exports", "etl.sync_exports", 600]],
              "intervalle_s": 3600}

— un nom, un module lancé par `python -m` dans la racine, un délai en
secondes. Une variable que seules ces synchros lisent porte `{poste}` dans
`.env.example` : elle ne se déploie jamais.

Un passage : chaque étape dans son sous-processus, avec son délai,
l'environnement du processus complété par le `.env` (lu sans rien
afficher) ; la fin de sa sortie passe par `secret.caviarder` avant d'aller
au journal. Le journal tourne au-delà de 5 Mo. L'étiquette de la tâche et
le journal se DÉRIVENT de l'instance (son identifiant, sinon le nom de sa
racine) : deux instances sur un poste ont deux tâches.

La licence ne passe pas par ici : ces synchros sont le code du client, qui
écrit ses données dans son entrepôt — elles tournent sous une licence
suspendue comme sous une licence valable (seul le core qui sert s'arrête).

Les commandes du système (`launchctl`, `systemctl`) passent par un
exécutant injectable — les tests n'en lancent aucune.

Stdlib uniquement, Python 3.9.
"""
import argparse
import importlib.machinery
import json
import os
import plistlib
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from . import cli_core, deploy_core, secret
from .sync import config as _config

USAGE = """\
Les synchros de cet ordinateur : les sources que lui seul peut joindre.

  .venv/bin/python -m core.poste_core passage|installer|desinstaller [--root DIR]
  .venv/bin/python -m core.poste_core etat [--root DIR] [--json]
"""

EPILOG = """\
installer crée une tâche planifiée sur l'ordinateur du client : demande son
accord d'abord.

Sorties : 0 fait · 1 refus ou au moins une étape en échec · 2 erreur
interne.
"""

MARQUEUR = ".doctrine-core.json"
JOURNAL_MAX = 5 * 1024 * 1024
LIGNES_SORTIE = 12
LIGNES_ETAT = 15
_SLUG = re.compile(r"[^a-z0-9-]+")


def _executer(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=60, **kw)


# ── ce qui se dérive de l'instance ──────────────────────────────────────────

def slug(root):
    """Le nom court de l'instance : son identifiant (marqueur
    `.doctrine-core.json` — `instance_id` au premier niveau, sinon celui du
    bloc `licence` : la même valeur aux deux places, donc la même tâche
    planifiée), sinon le nom de sa racine — en minuscules, chiffres et
    tirets."""
    root = Path(root)
    iid = None
    try:
        m = json.loads((root / MARQUEUR).read_text(encoding="utf-8"))
        if isinstance(m, dict):
            bloc = m.get("licence") if isinstance(m.get("licence"), dict) else {}
            iid = next((v for v in (m.get("instance_id"), bloc.get("instance_id"))
                        if isinstance(v, str) and v.strip()), None)
    except Exception:  # noqa: BLE001 — pas de marqueur : le nom de la racine
        iid = None
    brut = iid if isinstance(iid, str) and iid.strip() else root.resolve().name
    return _SLUG.sub("-", brut.lower()).strip("-")[:48].strip("-") or "instance"


def etiquette(root):
    """L'étiquette de la tâche (launchd) et le nom de ses unités (systemd)."""
    return "doctrine.%s.poste" % slug(root)


def nom_unite(root):
    return "doctrine-%s-poste" % slug(root)


def journal(root, plateforme=None, maison=None):
    """Le journal de la tâche : `~/Library/Logs` sur macOS, le dossier d'état
    de l'utilisateur ailleurs (`XDG_STATE_HOME`, sinon `~/.local/state`)."""
    plateforme = plateforme or sys.platform
    maison = Path(maison) if maison is not None else Path.home()
    if plateforme == "darwin":
        return maison / "Library" / "Logs" / ("doctrine-%s-poste.log" % slug(root))
    etat = os.environ.get("XDG_STATE_HOME")
    base = Path(etat) if etat else maison / ".local" / "state"
    return base / "doctrine" / ("%s-poste.log" % slug(root))


def python_de(root):
    """L'interpréteur que la tâche lance : celui du `.venv` de l'instance
    (les synchros ont besoin de ses pilotes), sinon celui-ci."""
    for v in (".venv", "venv"):
        p = Path(root) / v / "bin" / "python"
        if p.exists():
            return str(p)
    return sys.executable


def reglages(root):
    """`{"etapes": [[nom, module, délai]], "intervalle_s": n}` de `.doctrine.json`."""
    return _config.charger(root).get("poste") or {"etapes": [], "intervalle_s": 3600}


# ── le passage ──────────────────────────────────────────────────────────────

def environnement(root, environ=None):
    """L'environnement d'une étape : celui du processus, complété par le
    `.env` (ce qui est posé gagne, une entrée vide ne pose rien) — MOINS ce
    qu'aucune étape n'a à tenir : le jeton de l'hébergeur et l'URL
    d'administration du cluster (`deploy_core.JAMAIS`), qu'une étape
    d'export n'a pas à hériter."""
    env = dict(os.environ if environ is None else environ)
    for k, v in _config.lire_env(root).items():
        if v != "":
            env.setdefault(k, v)
    for nom in deploy_core.JAMAIS:
        env.pop(nom, None)
    env.setdefault("PYTHONUNBUFFERED", "1")
    return env


def tourner_journal(chemin, limite=JOURNAL_MAX):
    """Au-delà de `limite` octets, le journal devient `<nom>.1` (l'ancien
    `.1` est remplacé) : la tâche écrit des années sans remplir le disque."""
    try:
        if Path(chemin).stat().st_size > limite:
            os.replace(str(chemin), str(chemin) + ".1")
            return True
    except OSError:
        pass
    return False


def _dire(log, msg):
    log("[%s] %s" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg))


def _sert_avant_tout_chemin(nom):
    """Vrai si l'interpréteur sert le module `nom` avant de lire un seul
    chemin — intégré (`sys`) ou gelé (`os`, `site`… depuis Python 3.11) :
    un fichier de même nom sous la racine n'est jamais celui qui tourne."""
    if nom in sys.builtin_module_names:
        return True
    try:
        return importlib.machinery.FrozenImporter.find_spec(nom) is not None
    except Exception:  # noqa: BLE001 — un importeur qui lève : prudence, refusé
        return True


def module_de_l_instance(root, module):
    """Vrai si `module` (un chemin pointé) est un module de l'instance que
    `python -m`, lancé à sa racine, exécutera bien : un FICHIER sous la
    racine (`etl/sync_x.py`, ou un paquet `etl/sync_x/__init__.py`) dont
    chaque niveau de paquet est un paquet RÉGULIER de l'instance (son
    `__init__.py`). La tâche relit `.doctrine.json` à chaque passage, sans
    nouvelle confirmation : une étape vers un module de la bibliothèque
    standard ou d'un paquet installé ne se lance jamais.

    Pourquoi le paquet régulier : un dossier sans `__init__.py` est un
    paquet d'espace de noms, et un paquet régulier du même nom plus loin
    sur le chemin l'emporte. La racine étant le premier chemin de `python
    -m`, un paquet régulier (ou un module) qui s'y trouve est celui qui
    s'exécute — sauf un module que l'interpréteur sert avant tout chemin
    (`_sert_avant_tout_chemin`), refusé."""
    root = Path(root).resolve()
    if not isinstance(module, str) or not _config._MODULE_PY.match(module):
        return False
    parties = module.split(".")
    if _sert_avant_tout_chemin(parties[0]):
        return False

    def dans_la_racine(chemin):
        try:
            # Résolu : un lien symbolique qui sortirait de la racine ne compte pas.
            return chemin.is_file() and chemin.resolve().is_relative_to(root)
        except OSError:
            return False
    if not all(dans_la_racine(root.joinpath(*parties[:i], "__init__.py"))
               for i in range(1, len(parties))):
        return False
    base = root.joinpath(*parties)
    return dans_la_racine(base.with_suffix(".py")) or dans_la_racine(base / "__init__.py")


def passage(root, etapes=None, executer=None, log=None, python=None):
    """Chaque étape dans son sous-processus → le nombre d'étapes en échec.
    Une étape dont le module n'est pas un fichier de l'instance
    (`module_de_l_instance`) est refusée — comptée en échec, dite au journal."""
    root = Path(root).resolve()
    log = log or (lambda m: print(m, flush=True))
    executer = executer or subprocess.run
    etapes = reglages(root)["etapes"] if etapes is None else etapes
    if not etapes:
        _dire(log, "aucune étape déclarée (.doctrine.json → poste.etapes) : rien à faire")
        return 0
    env = environnement(root)
    a_cacher = secret.valeurs_secretes(root)
    python = python or sys.executable
    echecs = 0
    for nom, module, delai in etapes:
        debut = datetime.now()
        if not module_de_l_instance(root, module):
            echecs += 1
            _dire(log, "%s : refusée — %s n'est pas un module de l'instance (un fichier sous "
                       "sa racine, etl/… par exemple, dans un paquet régulier : un __init__.py "
                       "à chaque niveau) — à faire : corriger poste.etapes dans .doctrine.json, "
                       "ou poser le __init__.py qui manque" % (nom, module))
            continue
        try:
            r = executer([python, "-m", module], cwd=str(root), env=env, capture_output=True,
                         text=True, timeout=delai)
            sortie = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()
            for ligne in sortie[-LIGNES_SORTIE:]:
                log("    " + secret.caviarder(ligne, a_cacher))
            etat = "ok" if r.returncode == 0 else "code %s" % r.returncode
        except subprocess.TimeoutExpired:
            etat = "délai dépassé (%d s)" % delai
        except Exception as e:  # noqa: BLE001 — interpréteur introuvable…
            etat = "erreur (%s)" % secret.caviarder("%s: %s" % (type(e).__name__, e), a_cacher)
        if etat != "ok":
            echecs += 1
        _dire(log, "%s : %s en %ds" % (nom, etat, (datetime.now() - debut).seconds))
    return echecs


# ── la tâche planifiée ──────────────────────────────────────────────────────

def plist(root, python, journal_, intervalle_s):
    """Le plist launchd, par `plistlib` : un chemin qui porte `&`, `<` ou une
    espace s'y écrit échappé."""
    root = str(Path(root).resolve())
    return plistlib.dumps({
        "Label": etiquette(root),
        "ProgramArguments": [str(python), "-m", "core.poste_core", "passage"],
        "WorkingDirectory": root,
        "StartInterval": int(intervalle_s),
        "RunAtLoad": True,
        "StandardOutPath": str(journal_),
        "StandardErrorPath": str(journal_),
        "EnvironmentVariables": {"PYTHONUNBUFFERED": "1"},
    })


def _guillemets(chemin):
    """Un argument d'`ExecStart` : entre guillemets, `\\` et `"` échappés."""
    return '"%s"' % str(chemin).replace("\\", "\\\\").replace('"', '\\"')


def _systemd(texte):
    """Un chemin dans une unité systemd : `%` y introduit un spécificateur
    (`%h`, `%u`…) — il s'écrit `%%`. Un caractère de contrôle (un retour à la
    ligne ajouterait une directive) est refusé."""
    texte = str(texte)
    if any(ord(c) < 32 or ord(c) == 127 for c in texte):
        raise ValueError("chemin illisible pour systemd (un caractère de contrôle) : %r — à "
                         "faire : une racine d'instance sans retour à la ligne ni tabulation"
                         % texte)
    return texte.replace("%", "%%")


def unites_systemd(root, python, journal_, intervalle_s):
    """(service, timer) de `systemd --user` : le service lance un passage,
    le timer le relance `intervalle_s` secondes après le précédent (et une
    minute après le démarrage de la session). Les chemins s'y écrivent
    échappés (`_systemd`)."""
    root = Path(root).resolve()
    service = ("[Unit]\nDescription=Naolytics — les synchros du poste (%s)\n\n"
               "[Service]\nType=oneshot\nWorkingDirectory=%s\n"
               "Environment=PYTHONUNBUFFERED=1\n"
               "ExecStart=%s -m core.poste_core passage\n"
               "StandardOutput=append:%s\nStandardError=append:%s\n"
               % (slug(root), _systemd(root), _systemd(_guillemets(python)), _systemd(journal_),
                  _systemd(journal_)))
    timer = ("[Unit]\nDescription=Naolytics — les synchros du poste (%s), à intervalle\n\n"
             "[Timer]\nOnStartupSec=60\nOnUnitActiveSec=%ds\nUnit=%s.service\n\n"
             "[Install]\nWantedBy=timers.target\n" % (slug(root), int(intervalle_s),
                                                      nom_unite(root)))
    return service, timer


def _chemins(root, plateforme, maison):
    maison = Path(maison) if maison is not None else Path.home()
    if plateforme == "darwin":
        return {"plist": maison / "Library" / "LaunchAgents" / (etiquette(root) + ".plist")}
    base = maison / ".config" / "systemd" / "user"
    return {"service": base / (nom_unite(root) + ".service"),
            "timer": base / (nom_unite(root) + ".timer")}


def _uid():
    return os.getuid() if hasattr(os, "getuid") else 0


def _sortie(r):
    return ((getattr(r, "stderr", "") or "") + (getattr(r, "stdout", "") or "")).strip()


def installer(root, executer=None, plateforme=None, maison=None, log=print, err=None):
    """Pose et charge la tâche → 0, ou 1 avec ce qui manque."""
    root = Path(root).resolve()
    err = err or (lambda m: print(m, file=sys.stderr))
    executer = executer or _executer
    plateforme = plateforme or sys.platform
    r = reglages(root)
    if not r["etapes"]:
        err("✗ aucune étape à planifier — à faire : déclare-les dans .doctrine.json, "
            "\"poste\": {\"etapes\": [[\"<nom>\", \"etl.<module>\", 600]]}")
        return 1
    python = python_de(root)
    j = journal(root, plateforme, maison)
    j.parent.mkdir(parents=True, exist_ok=True)
    chemins = _chemins(root, plateforme, maison)
    if plateforme == "darwin":
        f = chemins["plist"]
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(plist(root, python, j, r["intervalle_s"]))
        domaine = "gui/%d" % _uid()
        executer(["launchctl", "bootout", domaine, str(f)])
        res = executer(["launchctl", "bootstrap", domaine, str(f)])
        if res.returncode != 0:
            err("✗ launchctl bootstrap a refusé la tâche : %s — à faire : relis %s, puis "
                "relance" % (secret.caviarder(_sortie(res)) or res.returncode, f))
            return 1
    elif plateforme.startswith("linux"):
        service, timer = unites_systemd(root, python, j, r["intervalle_s"])
        chemins["service"].parent.mkdir(parents=True, exist_ok=True)
        chemins["service"].write_text(service, encoding="utf-8")
        chemins["timer"].write_text(timer, encoding="utf-8")
        for cmd in (["systemctl", "--user", "daemon-reload"],
                    ["systemctl", "--user", "enable", "--now", nom_unite(root) + ".timer"]):
            res = executer(cmd)
            if res.returncode != 0:
                err("✗ %s : %s" % (" ".join(cmd), secret.caviarder(_sortie(res))
                                    or res.returncode))
                return 1
        log("  la tâche tourne tant que la session est ouverte ; pour qu'elle tourne sans : "
            "loginctl enable-linger $USER")
    else:
        err("✗ ni launchd ni systemd sur cette plateforme (%s) — à faire : une tâche "
            "planifiée qui lance, toutes les %d s, dans %s : %s -m core.poste_core passage"
            % (plateforme, r["intervalle_s"], root, python))
        return 1
    log("✓ tâche %s chargée : un passage maintenant, puis toutes les %d s ; %d étape(s) ; "
        "journal : %s" % (etiquette(root), r["intervalle_s"], len(r["etapes"]), j))
    return 0


def desinstaller(root, executer=None, plateforme=None, maison=None, log=print):
    """Décharge et retire la tâche → 0 (déjà absente compris)."""
    root = Path(root).resolve()
    executer = executer or _executer
    plateforme = plateforme or sys.platform
    chemins = _chemins(root, plateforme, maison)
    if plateforme == "darwin":
        executer(["launchctl", "bootout", "gui/%d" % _uid(), str(chemins["plist"])])
    elif plateforme.startswith("linux"):
        executer(["systemctl", "--user", "disable", "--now", nom_unite(root) + ".timer"])
    retires = 0
    for f in chemins.values():
        if f.exists():
            f.unlink()
            retires += 1
    if plateforme.startswith("linux"):
        executer(["systemctl", "--user", "daemon-reload"])
    log("✓ tâche %s %s" % (etiquette(root), "retirée" if retires else "absente : rien à retirer"))
    return 0


def etat(root, executer=None, plateforme=None, maison=None):
    """{"etiquette", "installee", "chargee", "journal", "etapes", "intervalle_s",
    "dernieres_lignes"} — les lignes du journal caviardées."""
    root = Path(root).resolve()
    executer = executer or _executer
    plateforme = plateforme or sys.platform
    chemins = _chemins(root, plateforme, maison)
    installee = all(f.exists() for f in chemins.values())
    chargee = None
    if plateforme == "darwin":
        r = executer(["launchctl", "print", "gui/%d/%s" % (_uid(), etiquette(root))])
        chargee = r.returncode == 0
    elif plateforme.startswith("linux"):
        r = executer(["systemctl", "--user", "is-active", nom_unite(root) + ".timer"])
        chargee = r.returncode == 0
    j = journal(root, plateforme, maison)
    try:
        lignes = j.read_text(encoding="utf-8", errors="replace").splitlines()[-LIGNES_ETAT:]
    except OSError:
        lignes = []
    a_cacher = secret.valeurs_secretes(root)
    r = reglages(root)
    return {"etiquette": etiquette(root), "installee": installee, "chargee": chargee,
            "journal": str(j), "etapes": [e[0] for e in r["etapes"]],
            "intervalle_s": r["intervalle_s"],
            "dernieres_lignes": [secret.caviarder(l, a_cacher) for l in lignes]}


def main(argv=None, executer=None, log=print, err=None):
    err = err or (lambda m: print(m, file=sys.stderr))
    p = cli_core.Analyseur(prog="core.poste_core", description=USAGE, epilog=EPILOG,
                           formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd")
    for nom, aide in (("passage", "un passage : chaque étape déclarée, dans l'ordre"),
                      ("installer", "crée et charge la tâche planifiée (launchd, systemd)"),
                      ("desinstaller", "décharge et retire la tâche"),
                      ("etat", "la tâche, ses étapes, la fin de son journal")):
        a = sub.add_parser(nom, help=aide)
        a.add_argument("--root", default=None)
        if nom == "etat":
            a.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    if not args.cmd:
        p.print_help()
        return 0
    try:
        root = secret.racine(args.root)
        if args.cmd == "passage":
            j = journal(root)
            tourner_journal(j)
            return 1 if passage(root, log=log) else 0
        if args.cmd == "installer":
            return installer(root, executer=executer, log=log, err=err)
        if args.cmd == "desinstaller":
            return desinstaller(root, executer=executer, log=log)
        e = etat(root, executer=executer)
        if args.json:
            log(json.dumps(e, ensure_ascii=False, indent=2))
            return 0
        log("tâche %s : %s%s" % (e["etiquette"], "installée" if e["installee"] else
                                 "non installée",
                                 "" if e["chargee"] is None else
                                 (", chargée" if e["chargee"] else ", NON chargée")))
        log("  étapes (toutes les %d s) : %s" % (e["intervalle_s"],
                                                 ", ".join(e["etapes"]) or "aucune"))
        log("  journal : %s" % e["journal"])
        for l in e["dernieres_lignes"]:
            log("    " + l)
        return 0
    except _config.ConfigError as e:
        err("✗ %s — à faire : corrige .doctrine.json (un JSON valide)" % e)
        return 1
    except Exception as e:  # noqa: BLE001 — jamais une trace, jamais une valeur
        err("poste_core : erreur interne — %s" % secret.caviarder(
            "%s: %s" % (type(e).__name__, e), secret.valeurs_secretes(args.root)))
        return 2


if __name__ == "__main__":
    sys.exit(main())
