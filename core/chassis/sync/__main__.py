"""doctrine-sync — la CLI de la descente.

La ligne de commande, ses règles et ses sorties : `USAGE` et `EPILOG`.

Le déroulé de `sync`, dans l'ordre. Chaque arrêt le dit et rend son
statut (`status` en JSON) ; il n'applique rien du core, sauf une
exception levée après l'application (étapes 8 à 11 : `error`, sortie 2),
que `git status` montre — ou `git log`, passé le commit. Le marqueur
peut pourtant avoir appris quelque chose avant l'arrêt — l'instance
attendue, la licence, la dernière version connue, un hold posé ou
levé — : ce diff reste à committer par l'agent, avec son travail. Le
moteur ne commite lui-même que la clé (2 bis) et la descente (10).

  1. `.doctrine.json`, le dépôt git (hors git : `error`) ; l'instance
     attendue (`_poser_instance`) ; la licence jugée hors ligne.
     `control_plane` à null, ou aucune version installée au marqueur
     (`apply.py` depuis un clone du core) : `unconfigured`.
  2. `latest.json` (rien de publié : `no-release` ; injoignable :
     `unreachable`) et sa signature (refusée : `error`).
  2 bis. Sur `main` et hors `--dry-run`, la clé de licence courante
     (`_demander_cle`), commitée À PART quand elle change (`licence :
     clé valable jusqu'au …`) ; puis la licence rejugée sur la
     meilleure clé.
  3. La comparaison (convention 0.x, `semver`). Rien de plus récent :
     `up-to-date` (un hold périmé levé, le crochet vérifié).
  4. Hors de `main` : `off-trunk`, rien ne s'applique.
  5. Une licence suspendue — `expired`, `revoked` ou `unknown` : sans
     clé valable, elle l'est — ne descend pas : `outdated`, avec le
     geste. Sinon le bundle se télécharge sous la clé (refusé par le
     service : `outdated` ; injoignable : `unreachable`).
  6. L'empreinte et la signature du bundle (refusées : `error`), puis
     l'extraction.
  7. Des modifs locales ou des fichiers non suivis dans les managés :
     `held` ; l'agent committe ou écarte, et relance.
  8. La photo, l'application (interrompue : retour arrière exact,
     `error`), puis le rejeu de calibration si `calibration.json`
     porte des KPI : une dérive revient en arrière (`held`, le second
     hold) ; sans KPI, sans verdict, ou un rejeu que la licence refuse,
     la descente est appliquée « non vérifié », et le message dit
     pourquoi et, sauf sans KPI, le geste.
  9. Le crochet pre-commit, branché.
  10. Le commit `core <old> → <new>` : les fichiers touchés et le
     marqueur, rien d'autre de l'index ; jamais de push.
  11. Les sections Migration franchies, imprimées pour l'agent
     (`applied` ; ce qu'il en fait : `EPILOG`) ; personne n'attend
     personne — sauf une migration que le core déclare coupante
     (`gate/checks.MIGRATIONS_BLOQUANTES`) : tant que `migrated` la
     refuse (`refused`), rien ne se pousse, pas même le commit de la
     descente.

`--dry-run` s'arrête à l'application simulée (`dry-run`), sans rien
écrire ; `status` et `migrated` réussis rendent `ok`. La synchro n'est
jamais arrêtée par la licence — elle est le chemin par lequel une clé
renouvelée revient —, mais sous une licence suspendue le core de
l'instance ne sert plus (cockpit, MCP, calculs), et la sortie le dit
avec le geste.
"""
import argparse
import json
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .. import cli_core
from . import applier, bundle, config, guard, licence, migrations, semver

CHANGELOG_INSTANCE = "docs/method/CHANGELOG-core.md"
CALIBRATION = "calibration.json"
TRUNK = "main"
DOCKERFILE = "deploy/Dockerfile"

# Ce que porte le message du juge pour chaque statut qui arrête le core
# (`licence.message` : expirée, révoquée, sans clé valable) — et donc le
# refus du rejeu de calibration sous une licence suspendue
# (`calibration_core replay`, sortie 2 : `calibration_core.REFUS_LICENCE`
# puis le message du juge, sur stderr). L'une ou l'autre marque suffit : le
# moteur de synchro ne charge pas le module du rejeu, il lit sa sortie.
SUSPENDUS = "le cockpit, le MCP et les calculs sont suspendus"
MARQUES_REFUS_REJEU = (SUSPENDUS, "licence suspendue, rejeu non lancé")

# Le geste qui suit une licence qui n'est pas pleinement servie : la sortie
# le dit, l'agent le redit au client (CLAUDE.md § 4). La clé ne passe
# jamais par une conversation : elle revient par la synchro, ou un
# superadmin la colle dans le cockpit. Le texte ne dépend pas du modèle de
# licence : le message du juge dit ce qui a pris fin, le geste d'où la clé
# revient et qui voir quand elle ne revient pas.
GESTES_LICENCE = {
    "expiring": ("`python3 -m core.sync sync`, sur main, rapporte la clé renouvelée et la "
                 "commite ; si elle ne revient pas renouvelée, le client ouvre Administration › "
                 "Licence dans le cockpit, ou voit avec Naolytics, avant le dernier jour"),
    "expired": ("`python3 -m core.sync sync`, sur main, rapporte la clé renouvelée et la "
                "commite ; si elle ne revient pas renouvelée, le client ouvre le cockpit, dont "
                "l'écran de la licence dit quoi faire, ou contacte Naolytics ; un superadmin "
                "peut y coller la nouvelle clé"),
    "revoked": ("seule une nouvelle clé de Naolytics rétablit le cockpit, le MCP et les "
                "calculs : le client contacte Naolytics"),
    "unknown": ("un superadmin colle la clé de l'instance dans le cockpit (l'écran de la "
                "licence, ou Administration › Licence) — Naolytics la délivre —, ou `python3 -m "
                "core.licence_core recuperer` la redemande au control plane sous une ancienne "
                "clé de l'instance"),
}
# Le service (la période de mises à jour) refuse le bundle sans que la clé
# de l'instance soit en cause : elle sert jusqu'à son arrêt.
GESTE_SERVICE = ("la synchro suivante rapporte la clé renouvelée et descend le core ; si le "
                 "refus dure, le client voit avec Naolytics")


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Run:
    """L'état d'une exécution : ce qui sera imprimé (texte ou JSON) et ce
    qui sera écrit dans le marqueur. `cle` : ce qu'a donné la demande de la
    clé de licence (`_demander_cle`), None quand rien n'a été demandé ;
    `instance_id` : l'instance attendue du marqueur."""

    def __init__(self, cmd, root, dry_run):
        self.root = Path(root).resolve()
        self.dry_run = dry_run
        self.out = {"command": cmd, "status": None, "message": None,
                    "installed": None, "latest": None, "branch": None,
                    "actions": [], "held": None, "licence": None,
                    "verified": None, "migrations": [], "migration_pending": [],
                    "commit": None, "dry_run": dry_run, "instance_id": None, "cle": None}
        self.marker = applier.read_marker(self.root)
        self.out["installed"] = self.marker.get("core_version")
        self.out["held"] = (self.marker.get("sync") or {}).get("held")

    def save_marker(self):
        if not self.dry_run:
            applier.write_marker(self.root, self.marker)

    def finish(self, status, message, code=0):
        self.out["status"], self.out["message"] = status, message
        return code

    def hold(self, version, reason):
        self.marker.setdefault("sync", {})
        avant = self.marker["sync"].get("held") or {}
        # Le même hold, une fois de plus : `since` reste la première fois
        # (le gate affiche « depuis … », ce doit être l'âge réel du hold).
        since = avant.get("since") if (avant.get("version") == version
                                       and avant.get("reason") == reason) else None
        self.marker["sync"]["held"] = {"version": version, "reason": reason,
                                       "since": since or _now()}
        self.out["held"] = self.marker["sync"]["held"]
        self.save_marker()
        return self.finish("held", "core %s RETENU : %s" % (version, reason))

    def clear_hold(self):
        if (self.marker.get("sync") or {}).get("held"):
            self.marker["sync"]["held"] = None
            self.out["held"] = None
            self.save_marker()


# ── sync ────────────────────────────────────────────────────────────────────

def _attendue(run):
    """L'instance attendue : `instance_id` au premier niveau du marqueur de
    CETTE exécution (`config.instance_attendue` en relit le fichier, qu'un
    `--dry-run` n'écrit pas)."""
    v = run.marker.get("instance_id")
    return v.strip() if isinstance(v, str) and v.strip() else None


def _poser_instance(run, info=None):
    """Pose `instance_id` au premier niveau du marqueur s'il manque, depuis
    une clé VÉRIFIÉE — `info`, ou à défaut la clé d'adoption du poste
    (`config.cle_d_adoption`, qui dit l'ordre et pourquoi ; pour une
    instance qui n'a qu'un `dc1.`, l'`iid` de ce jeton vérifié). Jamais
    d'une donnée non signée (le bloc `licence` ne fait que désigner, une
    clé signée prouve), jamais par-dessus un identifiant posé, jamais dans
    un marqueur absent ou illisible (on n'en crée pas) : une liaison posée,
    aucun geste ne la déferait. Vrai s'il a été posé : une fois, puis plus
    jamais de diff."""
    if _attendue(run) or not run.marker:
        return False
    if info is None:
        info = config.cle_d_adoption(run.root, run.marker)[1]
    if not isinstance(info, dict):
        return False
    run.marker["instance_id"] = info["instance_id"]
    run.save_marker()
    return True


def _merge_licence(previous, fresh):
    """Le bloc licence à écrire : l'évaluation hors ligne de la meilleure
    clé (`fresh`), qui porte déjà la RÉVOCATION apprise quand on lui a
    passé l'enregistrement d'avant (le plancher et sa règle :
    `licence.evaluate`). Du bloc d'avant ne survit, en plus, que la vue du
    service (`service`, écrite par la télémétrie) : un statut ou un message
    que le serveur a dits ne s'y recopient pas (la règle de ce qui n'est
    pas signé : `licence`), et le juge ne lit du marqueur que la
    révocation."""
    if isinstance(previous, dict) and isinstance(previous.get("service"), dict):
        fresh["service"] = previous["service"]
    return fresh


_MEME = object()   # « l'enregistrement de révocation du marqueur, tel quel »


def _licence_hors_ligne(run, precedent=_MEME, ecrire=True):
    """Le bloc licence évalué HORS LIGNE sur les clés du poste
    (`.doctrine-licence`, `DOCTRINE_LICENCE_TOKEN`, `.env`) pour l'instance
    attendue, avec l'enregistrement de révocation du marqueur — ou
    `precedent` : celui que le control plane vient de dire (`revoked`) ;
    aucune réponse ne l'efface. Écrit dans le marqueur quand il dit du neuf
    (`applier.sans_date`) : inchangé, le bloc du marqueur reste, sa date
    aussi.
    Rend le bloc frais, qui commande le téléchargement et se dit dans la
    sortie."""
    avant = run.marker.get("licence")
    frais = _merge_licence(avant, licence.evaluate(
        config.cles_locales(run.root), instance_id=_attendue(run),
        precedent=avant if precedent is _MEME else precedent))
    if ecrire and applier.sans_date(frais) != applier.sans_date(avant):
        run.marker["licence"] = frais
        run.save_marker()
    run.out["licence"] = frais
    return frais


def _corps_cle(info):
    """Le corps du commit de la clé : à qui elle est, jusqu'à quand, qu'elle
    ne se retire pas — jamais la clé elle-même."""
    return ["Instance %s, niveau %s : %s, le core fonctionne jusqu'au %s inclus."
            % (info["instance_id"], info["tier"],
               licence.periode_dite(info["fin"], info.get("abonnement")),
               licence.dernier_jour(info).isoformat()),
            "La clé est l'identifiant de l'instance auprès du control plane, signé par "
            "Naolytics :",
            "versionnée, elle descend avec le dépôt et dans l'image déployée ; elle ne se "
            "retire pas.",
            "Demandée, vérifiée et commitée par la synchro (python3 -m core.sync sync)."]


def _revocation_apprise(run, revoque_le=None):
    """L'enregistrement de la révocation que le control plane vient de dire :
    son plancher couvre TOUTES les clés valables du poste — le fichier, la
    variable, le `.env` (la synchro n'a pas de base) —, et `revoque_le`,
    l'instant de la réponse, s'il est là ; il ne descend jamais sous celui
    du marqueur, et une révocation qui dure ne réécrit rien
    (`licence.revocation`)."""
    return licence.revocation(config.cles_locales(run.root), revoque_le=revoque_le,
                              precedent=run.marker.get("licence"), instance_id=_attendue(run))


def _demander_cle(run, control_plane):
    """2 bis. La clé de licence COURANTE, demandée au control plane (`POST
    /v1/licence`, la meilleure clé du poste en `Bearer` — expirée comprise :
    c'est elle qui se renouvelle). Sur `main` seulement et hors `--dry-run`
    — ailleurs, ni appel ni écriture : la clé de l'instance vit sur le
    tronc, et un appel peut, côté serveur, renouveler une période payée.
    Sans clé de l'instance à présenter, rien ne part : `sans_cle`.
    Rend `out["cle"]` — `{"etat": "renouvelee"|"a_jour"|"injoignable"|
    "refusee"|"revoquee"|"sans_cle", "jusqu_au" (le dernier jour servi),
    "commit", "detail"}` —, ou None quand rien n'a été demandé.

    Ce qui revient n'est cru qu'après vérification : la clé reçue s'écrit
    dans `.doctrine-licence` seulement si elle est VALABLE pour l'instance
    (signature, format JWT, instance attendue) et meilleure que celle du
    fichier — ou que celle du fichier est révoquée (`licence.remplace`) ;
    puis `instance_id` se pose au marqueur s'il manquait, la licence se
    réévalue, et un COMMIT DÉDIÉ (`licence : clé valable jusqu'au <dernier
    jour>` : le fichier et le marqueur, rien d'autre de l'index) la verse
    au dépôt (un commit manqué se dit en `commit_error`) — l'image déployée
    la porte au prochain push. La clé que le control plane confirme et que
    git n'a pas encore (posée par le cockpit du poste, ou `licence_core
    recuperer`) se commite de même. Un `revoked` s'enregistre au marqueur
    (`_revocation_apprise`) ; une autre réponse n'efface rien (la règle de
    ce qui n'est pas signé : `licence`). Injoignable, refusée : rien n'est
    écrit, la sortie le dit — la synchro n'échoue jamais pour sa clé, et un
    control plane qui ne connaît pas la route (404 ou 405) se lit
    « injoignable »."""
    if run.dry_run or guard.current_branch(run.root) != TRUNK:
        return None
    etat = {"etat": None, "jusqu_au": None, "commit": None, "detail": None}
    run.out["cle"] = etat
    cles = config.cles_locales(run.root)
    if not cles:
        etat.update(etat="sans_cle", detail="aucune clé sur cet ordinateur (%s, %s, %s) : rien à "
                                            "présenter au control plane"
                    % (config.FICHIER_CLE, config.TOKEN_ENV, config.ENV_FICHIER))
        return etat
    attendue = _attendue(run)
    _, avant, _, raison = licence.meilleure(cles, attendue)
    if avant is not None:
        etat["jusqu_au"] = licence.dernier_jour(avant).isoformat()
    porteur = config.jeton(run.root)
    if not porteur:
        # Des clés, mais aucune de l'instance qui puisse partir : la clé
        # valable d'une autre instance ne se présente jamais à sa place.
        etat.update(etat="sans_cle", detail="aucune clé de l'instance à présenter au control "
                                            "plane (%s)" % raison)
        return etat
    try:
        rep = bundle.fetch_licence(control_plane, porteur, config.TIMEOUT_S)
    except bundle.AccessDenied as e:
        if e.status != "revoked":
            # Un 401/403 qui ne dit pas `revoked` n'apprend rien.
            etat.update(etat="refusee", detail=e.error or "accès refusé (HTTP %s)" % e.http_status)
            return etat
        rep = {"status": "revoked", "revoque_le": getattr(e, "revoque_le", None)}
    except (bundle.NetworkError, ValueError) as e:
        etat.update(etat="injoignable", detail=str(e))
        return etat
    if rep.get("status") == "revoked":
        _licence_hors_ligne(run, precedent=_revocation_apprise(run, rep.get("revoque_le")))
        etat.update(etat="revoquee", jusqu_au=None, detail=licence.message("revoked"))
        return etat
    instance = attendue or (avant or {}).get("instance_id")
    cle = rep.get("cle")
    info, raison = licence.valable(cle, instance, formats=licence.FORMATS_PAR_SOURCE["fichier"])
    if info is None:
        # Le control plane a parlé sans dire `revoked` : la clé n'est pas crue,
        # rien ne s'efface.
        etat.update(etat="refusee", detail="clé reçue du control plane refusée : %s" % raison)
        return etat
    revocations = run.marker.get("licence")
    if not licence.remplace(info, None, revocations):
        # Une clé émise avant la révocation apprise ne la lève pas : elle ne
        # s'écrit pas (une clé révoquée ne prend jamais la place d'une autre).
        etat.update(etat="refusee", detail="clé reçue du control plane refusée : elle date d'avant "
                                           "la révocation, elle ne l'annule pas")
        return etat
    fichier = config.lire_cle_fichier(run.root)
    dans_fichier = (licence.valable(fichier, instance,
                                    formats=licence.FORMATS_PAR_SOURCE["fichier"])[0]
                    if fichier is not None else None)
    ecrite = licence.remplace(info, dans_fichier, revocations)
    if ecrite:
        config.ecrire_cle_fichier(run.root, cle.strip())
    retenue = info if ecrite else dans_fichier
    _poser_instance(run, retenue)
    _licence_hors_ligne(run)
    dernier = licence.dernier_jour(retenue).isoformat()
    etat.update(etat="renouvelee" if ecrite else "a_jour", jusqu_au=dernier,
                detail="clé valable jusqu'au %s" % dernier)
    # Le commit, si le FICHIER n'est pas celui de HEAD : une clé réécrite à
    # l'identique ne fait pas un commit de marqueur sous le sujet de la clé.
    if guard.hors_de_git(run.root, [config.FICHIER_CLE]):
        try:
            etat["commit"] = guard.commit(run.root, [config.FICHIER_CLE, applier.MARKER],
                                          "licence : clé valable jusqu'au %s" % dernier,
                                          _corps_cle(retenue))
        except Exception as e:  # noqa: BLE001 — écrite mais pas commitée : on le dit
            etat["commit_error"] = str(e)
    return etat


def _dit_la_licence(run, lic):
    """Ce que la sortie ajoute sur la licence : la clé commitée à part, une
    licence à renouveler ou suspendue avec son geste — l'agent le redit au
    client, la date d'arrêt et ce qui s'arrête."""
    morceaux = []
    cle = run.out.get("cle") or {}
    if cle.get("commit"):
        morceaux.append("clé de licence enregistrée dans %s et commitée à part (valable jusqu'au "
                        "%s, commit %s)" % (config.FICHIER_CLE, cle.get("jusqu_au"), cle["commit"]))
    st = (lic or {}).get("status")
    if st in licence.BLOQUANTS or st == "expiring":
        morceaux.append("licence %s : %s — à faire : %s"
                        % (st, lic.get("message") or licence.message(st), GESTES_LICENCE[st]))
    return "".join(" — " + m for m in morceaux)


def _indisponible(candidate, installed, lic):
    """Le message d'une descente que la licence de l'instance retient : le
    statut, le message du juge, le geste. Sans clé valable, les droits de
    téléchargement ne se vérifient même pas."""
    st = lic.get("status") or "unknown"
    pourquoi = ("droits de téléchargement non vérifiés" if st == "unknown"
                else "rien n'est téléchargé")
    return ("core %s disponible, installé %s — licence %s : %s — %s ; à faire : %s"
            % (candidate, installed, st, lic.get("message") or licence.message(st), pourquoi,
               GESTES_LICENCE.get(st, GESTES_LICENCE["unknown"])))


def _refus_du_service(candidate, installed, e, lic):
    """Le control plane refuse le bundle (401/403). `revoked` : la révocation
    est enregistrée et se dit comme telle. Un autre statut est la vue du
    SERVICE (la période de mises à jour) — une information : le core de
    l'instance sert selon sa clé, que ce refus ne restreint pas."""
    detail = (" : %s" % e.error) if e.error else ""
    if lic.get("status") == "revoked":
        return ("core %s disponible, installé %s — licence revoked (le control plane refuse le "
                "téléchargement%s) : %s — à faire : %s"
                % (candidate, installed, detail, lic.get("message"), GESTES_LICENCE["revoked"]))
    return ("core %s disponible, installé %s — le control plane refuse le téléchargement (licence "
            "%s côté service%s) : rien n'est téléchargé ; le core de l'instance fonctionne selon "
            "sa clé (licence %s : %s) — à faire : %s"
            % (candidate, installed, e.status, detail, lic.get("status"), lic.get("message"),
               GESTE_SERVICE))


def cmd_sync(run):
    cfg = config.charger(run.root)
    if not guard.is_git_repo(run.root):
        return run.finish("error", "%s n'est pas un repo git — la synchro se relit "
                          "et se committe, elle ne s'applique pas hors git" % run.root, 2)
    installed = run.marker.get("core_version")

    # 1. la licence, hors ligne, écrite dans le marqueur quand elle change :
    # inchangée, le bloc du marqueur reste, sa date aussi. L'instance
    # attendue se pose d'abord, une fois, depuis la meilleure clé vérifiée.
    _poser_instance(run)
    run.out["instance_id"] = _attendue(run)
    lic = _licence_hors_ligne(run)

    control_plane = cfg["control_plane"]
    if not control_plane:
        return run.finish("unconfigured", "control_plane vaut null dans %s — les envois "
                          "sont désactivés ; retire la clé pour retrouver l'adresse par "
                          "défaut du moteur ; rien n'a été fait" % config.FICHIER)
    try:
        bundle.check_url(control_plane)
    except ValueError as e:
        return run.finish("error", "%s (%s), état inchangé" % (e, config.FICHIER), 2)
    if not installed:
        return run.finish("unconfigured", "aucune version installée dans %s — "
                          "initialise l'instance avec apply.py depuis un clone du core"
                          % applier.MARKER)

    # 2. latest.json — injoignable n'est pas une erreur. Sa version n'entre
    # dans le marqueur qu'une fois lisible ET signée : latest.json est
    # public, ce qu'il dit n'est vrai que sous la clé du core.
    try:
        latest = bundle.fetch_latest(control_plane, config.TIMEOUT_S)
    except bundle.NoRelease:
        return run.finish("no-release", "aucune release publiée sur le control plane, "
                          "état inchangé")
    except bundle.NetworkError as e:
        return run.finish("unreachable", "synchro impossible (réseau : %s), état "
                          "inchangé" % e)
    candidate = str(latest["version"])
    try:
        semver.parse(candidate)
        semver.parse(installed)
    except ValueError as e:
        return run.finish("error", "version illisible : %s" % e, 2)
    if not bundle.verify_signature(latest):
        return run.finish("error", "latest.json REFUSÉ : signature de la release %s "
                          "invalide (kid %r) — rien n'est appliqué"
                          % (candidate, latest.get("kid")), 2)
    run.out["latest"] = candidate
    connue = run.marker.get("core_latest")
    if not (isinstance(connue, dict) and connue.get("version") == candidate):
        run.marker["core_latest"] = {"version": candidate, "checked_at": _now()}
        run.save_marker()

    # 2 bis. la clé de licence — après latest.json (un control plane
    # injoignable coûte un délai, pas deux), sur main, hors dry-run. Puis la
    # licence rejouée sur la meilleure clé : une clé reçue à l'instant
    # commande déjà le téléchargement de cette descente.
    _demander_cle(run, control_plane)
    run.out["instance_id"] = _attendue(run)
    lic = _licence_hors_ligne(run)

    # 3. comparer. Un hold qui porte une version désormais installée (ou
    # dépassée : appliquée par apply.py depuis un clone) n'a plus d'objet.
    if semver.compare(candidate, installed) <= 0:
        held = (run.marker.get("sync") or {}).get("held") or {}
        try:
            perime = bool(held) and semver.compare(held.get("version"), installed) <= 0
        except ValueError:
            perime = True
        if perime:
            run.clear_hold()
        guard.hooks_path(run.root)
        return run.finish("up-to-date", "core %s à jour (dernière : %s)%s"
                          % (installed, candidate, _dit_la_licence(run, lic)))

    # 4. la règle de branche. Le marqueur porte déjà latest et licence ; on
    # rappelle le geste et on s'arrête là.
    branch = guard.current_branch(run.root)
    run.out["branch"] = branch
    if branch != TRUNK:
        return run.finish("off-trunk", "branche %s : le core s'applique sur %s, "
                          "rebase-toi (docs/method/methode.md) — core %s "
                          "disponible, rien n'est appliqué ici%s"
                          % (branch or "inconnue", TRUNK, candidate, _dit_la_licence(run, lic)))

    # 5. la licence commande le téléchargement : la clé de l'instance, jugée
    # hors ligne.
    if lic["status"] not in licence.SERVIS:
        return run.finish("outdated", _indisponible(candidate, installed, lic))

    token = config.jeton(run.root)
    tmp = tempfile.mkdtemp(prefix="doctrine-sync-")
    try:
        tar = Path(tmp) / ("doctrine-core-%s.tar.gz" % candidate)
        try:
            bundle.download(control_plane, candidate, token, tar, config.TIMEOUT_S)
        except bundle.AccessDenied as e:
            # Seul un `revoked` s'enregistre — pour toutes les clés du
            # poste, et une révocation déjà enregistrée ne réécrit rien : un
            # refus qui dure ne fait pas un diff par descente. Un autre
            # statut est la vue du service, il ne touche pas au bloc.
            if e.status == "revoked":
                lic = _licence_hors_ligne(run, precedent=_revocation_apprise(
                    run, getattr(e, "revoque_le", None)))
            return run.finish("outdated", _refus_du_service(candidate, installed, e, lic))
        except bundle.NetworkError as e:
            return run.finish("unreachable", "synchro impossible (réseau : %s), "
                              "état inchangé" % e)

        # 6. hash + signature : le seul refus ferme du moteur.
        ok, reason = bundle.verify_bundle(tar, latest)
        if not ok:
            return run.finish("error", "bundle %s REFUSÉ : %s — rien n'est appliqué"
                              % (candidate, reason), 2)
        src_root = bundle.extract(tar, Path(tmp) / "x", candidate)

        # 7. TOUT ce qui est plus récent s'applique, majeure comprise. Le hold
        # d'avant l'application : le miroir écraserait des modifs locales ou des
        # fichiers non suivis dans les managés sans que git puisse les rendre.
        dirty = guard.dirty_managed(run.root, run.marker.get("managed"),
                                    run.marker.get("managed_dirs"))
        if dirty:
            return run.hold(candidate, "modifs locales ou fichiers non suivis sur des "
                            "fichiers managés (%s)" % ", ".join(dirty[:5]))

        return apply_and_verify(run, src_root, installed, candidate)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _calibration_a_des_kpis(root):
    """Vrai si `calibration.json` porte au moins un KPI : c'est la condition
    du rejeu. Sans KPI, il n'y a rien à vérifier — et ça se dit."""
    try:
        data = json.loads((Path(root) / CALIBRATION).read_text(encoding="utf-8"))
        return bool(isinstance(data, dict) and [k for k in data.get("kpis") or []
                                                 if isinstance(k, dict)])
    except Exception:  # noqa: BLE001 — absent ou illisible : pas de KPI à rejouer
        return False


def apply_and_verify(run, src_root, installed, candidate):
    """Étapes 8-11 : application (avec retour arrière exact si elle
    s'interrompt), rejeu de calibration, crochet, commit, rappel des
    migrations."""
    marker_before = json.loads(json.dumps(run.marker))
    touche = () if run.dry_run else applier.footprint(src_root, run.root)
    snap = {}
    try:
        # La photo d'avant : tout ce que l'application peut toucher, octet par
        # octet — c'est elle que le retour arrière réécrit.
        snap = applier.snapshot(run.root, touche)
        result = applier.apply_tree(src_root, run.root, dry_run=run.dry_run,
                                    version=candidate)
    except Exception as e:  # noqa: BLE001 — à moitié appliqué = pas appliqué du tout
        if not run.dry_run:
            guard.revert(run.root, list(snap), marker_before, snap)
            run.marker = applier.read_marker(run.root)
        return run.finish("error", "application de core %s interrompue (%s: %s) — "
                          "instance revenue à %s, rien n'est appliqué"
                          % (candidate, type(e).__name__, e, installed), 2)
    run.out["actions"] = [list(a) for a in result["actions"]]
    run.out["migrations"] = [{"version": v, "text": t} for v, t in result["migrations"]]
    touched = [p for v, p in result["actions"]
               if not v.startswith(("identique", "conservé", "écri", "retirerait", "ignoré"))]
    if run.dry_run:
        run.out["migration_pending"] = migrations.pending(
            result["migrations"], run.marker.get("migrations_done"))
        return run.finish("dry-run", "core %s → %s : %d action(s), rien n'est écrit"
                          % (installed, candidate, len(touched)))

    run.marker = applier.read_marker(run.root)
    run.marker.setdefault("sync", {})

    # 8. le rejeu de calibration — dès que `calibration.json` a des KPI.
    # Sous une licence suspendue il ne joue pas : il sort en 2 (jamais 1, qui
    # serait une dérive et défairait la descente) avec le message du juge.
    verified, suspendue = None, False
    if _calibration_a_des_kpis(run.root):
        rc, output = guard.run(guard.REPLAY, run.root)
        if rc == 1:
            guard.revert(run.root, touched, marker_before, snap)
            run.marker = applier.read_marker(run.root)
            run.out["guard_output"] = output
            run.out["actions"] = []
            return run.hold(candidate, "rejeu de calibration en échec — la mise à "
                            "jour changerait un chiffre ; instance revenue à %s"
                            % installed)
        verified = (rc == 0)
        if not verified:
            run.out["guard_output"] = output
            suspendue = rc == 2 and any(m in (output or "") for m in MARQUES_REFUS_REJEU)
    run.out["verified"] = verified
    run.marker["sync"]["verified"] = verified
    run.marker["sync"]["last_sync"] = _now()
    run.marker["sync"]["held"] = None
    run.out["held"] = None
    run.save_marker()
    if result["held"]:
        run.out["held_templates"] = result["held"]

    # 9. le crochet pre-commit, branché à chaque descente (idempotent).
    run.out["hook"] = guard.hooks_path(run.root)

    # 10. le commit — jamais de push.
    if run.out["command"] == "sync":
        try:
            run.out["commit"] = guard.commit(
                run.root, touched + [applier.MARKER], "core %s → %s" % (installed, candidate),
                ["%s %s" % (v, p) for v, p in result["actions"]])
        except Exception as e:  # noqa: BLE001 — appliqué mais pas commité : on le dit
            run.out["commit_error"] = str(e)

    # 11. les migrations du CHANGELOG franchies, pour l'agent, dans le message.
    pending = migrations.pending(result["migrations"], run.marker.get("migrations_done"))
    run.out["migration_pending"] = pending
    msg = "core %s → %s appliqué" % (installed, candidate)
    if verified is None:
        msg += " — non vérifié (%s sans KPI : rien à rejouer)" % CALIBRATION
    elif suspendue:
        # Le rejeu a refusé de jouer, il n'a rien dit des chiffres : la même
        # suspension des tableaux officiels, levée par un rejeu sous une clé.
        msg += (" — non vérifié : licence suspendue (le rejeu de calibration ne se lance pas tant "
                "que la licence de l'instance est suspendue) ; une fois une clé valable "
                "enregistrée, un rejeu sur la base de production (`.venv/bin/python -m "
                "core.calibration_core replay`) lève la suspension des tableaux officiels")
    elif verified is False:
        # Sans verdict sous ce core, ses tableaux officiels n'engagent pas :
        # le rappel du geste qui les rétablit.
        msg += (" — NON VÉRIFIÉ (rejeu de calibration sans verdict, DWH injoignable ?) ; un rejeu "
                "sur la base de production (`.venv/bin/python -m core.calibration_core replay`) "
                "lève la suspension des tableaux officiels")
    if result["held"]:
        msg += " — %d template(s) ont évolué, voir les .new" % len(result["held"])
    if pending:
        msg += (" — migrations à exécuter MAINTENANT, avant de pousser : %s (%s), "
                "puis `python3 -m core.sync migrated`" % (", ".join(pending), CHANGELOG_INSTANCE))
    return run.finish("applied", msg + _dit_la_licence(run, run.out.get("licence")))


# ── les autres commandes ────────────────────────────────────────────────────

# La migration qu'une confirmation n'affirme pas sans MESURE : depuis la
# 0.49.4, les comptes sont la seule porte du cockpit et du MCP, et le web
# déployé ne crée jamais le premier compte — pousser avant qu'un superadmin
# existe coupe tout accès. `migrated` qui franchit cette version lit donc les
# comptes de la base méta (la CLI des comptes, lancée DANS l'instance, avec
# son interpréteur et son `.env`) et refuse sans superadmin actif. Hors
# démonstration et seulement pour une instance qui a une base méta
# (`conn_factory`) : sans elle, aucun cockpit ne monte de comptes.
SEUIL_COMPTES = "0.49.4"
DELAI_COMPTES_S = 60
MODULE_ABSENT = "un module Python manque à l'interpréteur qui lit les comptes"


def _caviarder(root, texte):
    """La raison d'une mesure impossible, sans secret : c'est la dernière
    ligne d'erreur d'un sous-processus, qui peut citer un fragment de l'URL
    de la base méta. `secret.caviarder`, comme `verifier`, importé à la
    demande : s'il ne se charge pas, seul le mot de passe d'une URL se
    masque."""
    try:
        from .. import secret as _secret
        return _secret.caviarder(texte, _secret.valeurs_secretes(root))
    except Exception:  # noqa: BLE001 — sans le module : au moins l'URL
        import re
        return re.sub(r"(://[^:/@\s]*):[^@\s]*@", r"\1:***@", str(texte))


def _superadmins(root):
    """→ (nombre de superadmins qui peuvent entrer, None, nombre de comptes),
    ou (None, raison, None) quand les comptes ne se lisent pas. Jamais un
    email : des nombres. Le nombre de comptes dit au refus quelle porte
    reste : « Créer le premier compte » ne s'offre qu'à une base sans aucun
    compte."""
    import os
    import subprocess
    root = Path(root)
    # L'interpréteur de l'instance, qui a ses pilotes : `.venv`, ou `venv`
    # d'une instance plus ancienne (secret.VENVS, poste_core.python_de).
    python = sys.executable
    for nom in (".venv", "venv"):
        if (root / nom / "bin" / "python").exists():
            python = str(root / nom / "bin" / "python")
            break
    env = dict(os.environ)
    try:
        for k, v in config.lire_env(root).items():
            if v != "":
                env.setdefault(k, v)
    except Exception:  # noqa: BLE001 — .env illisible : l'environnement seul
        pass
    try:
        p = subprocess.run([python, "-m", "core.comptes_core", "--root", str(root), "--json",
                            "lister"], cwd=str(root), capture_output=True, text=True,
                           timeout=DELAI_COMPTES_S, env=env)
    except Exception as e:  # noqa: BLE001 — délai, interpréteur absent
        return None, type(e).__name__, None
    try:
        comptes = json.loads(p.stdout) if p.returncode == 0 else None
    except ValueError:
        comptes = None
    if not isinstance(comptes, list):
        derniere = [x for x in (p.stderr or "").splitlines() if x.strip()]
        if any("ModuleNotFoundError" in x for x in derniere):
            # Un pilote absent de cet interpréteur n'est pas une base qui ne
            # répond pas : la mesure est possible, d'ailleurs.
            return None, "%s (%s) — %s" % (MODULE_ABSENT,
                                          _caviarder(root, derniere[-1].strip())[:120],
                                          python), None
        return None, (_caviarder(root, derniere[-1].strip())[:200] if derniere
                      else "sortie %s" % p.returncode), None
    # `entre` : le critère même du refus de démarrer sur la plateforme
    # (`comptes_core.entre`, celui de `nombre_entrants`).
    return (sum(1 for c in comptes if isinstance(c, dict) and c.get("superadmin")
                and c.get("entre")), None, len(comptes))


# La seconde migration qui ne se confirme pas sans MESURE : depuis la 0.50.0,
# la clé de licence est versionnée et lue par le cockpit déployé — pousser la
# 0.50.0 sans elle arrête le cockpit et le MCP déployés. La descente vers la
# 0.50.0 est faite par l'ANCIEN moteur, qui ne connaît pas la clé : c'est le
# moteur neuf qui la demande, et `migrated` qui vérifie qu'elle est là. Pour
# TOUTE instance — démonstration et instance sans base méta comprises : le
# juge n'a pas d'interrupteur, la mesure non plus. Mesurée sur le poste
# (python3, sans base ni réseau), sur la FORME et non sur le statut : une
# clé expirée ou révoquée est le bon fichier, le juge du cockpit dira le
# reste.
SEUIL_LICENCE = "0.50.0"
RAISON_LICENCE = ("la clé de licence est désormais versionnée et lue par le cockpit déployé : "
                  "pousser la %s sans elle arrête le cockpit et le MCP déployés" % SEUIL_LICENCE)


def _mesure_cle(run):
    """`(manque, info)` : ce qui manque à la clé versionnée (None : rien) et
    la clé du fichier lue quand elle est valable — `.doctrine-licence`
    présent, une clé JWT VALABLE (signature, format, instance attendue —
    expirée acceptée : c'est le bon fichier), suivie par git (sinon le push
    ne la porte pas)."""
    cle = config.lire_cle_fichier(run.root)
    if cle is None:
        return "%s absent" % config.FICHIER_CLE, None
    info, raison = licence.valable(cle, _attendue(run),
                                   formats=licence.FORMATS_PAR_SOURCE["fichier"])
    if info is None:
        return "%s ne contient pas de clé valable pour cette instance (%s)" % (
            config.FICHIER_CLE, raison), None
    if not guard.tracked(run.root, [config.FICHIER_CLE]):
        return "%s n'est pas suivi par git" % config.FICHIER_CLE, info
    return None, info


def _recuperer_cle(run):
    """La clé que la mesure ne trouve pas, demandée d'abord — par le chemin
    de la synchro (`_demander_cle` : la clé courante du control plane,
    vérifiée, écrite dans `.doctrine-licence`, commitée à part ; une clé
    valable hors de git que le control plane confirme, commitée de même).
    Rend la phrase qui dit la tentative, pour le message."""
    if run.dry_run:
        return "rien n'est demandé au control plane sous --dry-run"
    branche = guard.current_branch(run.root)
    if branche != TRUNK:
        return "branche %s : la clé ne se demande que sur %s" % (branche or "inconnue", TRUNK)
    control_plane = config.charger(run.root)["control_plane"]
    if not control_plane:
        return "control_plane vaut null dans %s : aucune clé n'est demandée" % config.FICHIER
    try:
        bundle.check_url(control_plane)
    except ValueError as e:
        return str(e)
    etat = _demander_cle(run, control_plane) or {}
    dit = {"injoignable": "control plane injoignable", "refusee": "le control plane refuse",
           "revoquee": "licence révoquée par Naolytics",
           "sans_cle": "aucune clé sur cet ordinateur à présenter au control plane"}
    if etat.get("etat") in ("renouvelee", "a_jour"):
        quoi = ("clé récupérée du control plane" if etat["etat"] == "renouvelee"
                else "clé confirmée par le control plane")
        if etat.get("commit"):
            return "%s et commitée à part (valable jusqu'au %s, commit %s)" % (
                quoi, etat.get("jusqu_au"), etat["commit"])
        return "%s (valable jusqu'au %s)%s" % (
            quoi, etat.get("jusqu_au"),
            " — non commitée : %s" % etat["commit_error"] if etat.get("commit_error") else "")
    phrase = dit.get(etat.get("etat"), "récupération impossible")
    if etat.get("detail") and etat.get("etat") not in ("revoquee", "sans_cle"):
        phrase += " (%s)" % etat["detail"]
    return phrase


def _franchir_la_licence(run, sans_cle):
    """La mesure de la 0.50.0 → `(refus|None, note)`. La clé d'abord : si
    elle manque, `migrated` tente de la récupérer, et le dit. Puis l'image :
    si `deploy/Dockerfile` existe, une ligne `COPY` y nomme la clé. Seule
    échappatoire, `--sans-cle` — une instance révoquée, sans control plane,
    ou à qui Naolytics ne délivre pas de clé — confirme quand même et dit que
    le cockpit et le MCP déployés resteront arrêtés : elle ne débloque rien."""
    (manque_cle, info), tentative = _mesure_cle(run), None
    if manque_cle is not None:
        tentative = _recuperer_cle(run)
        manque_cle, info = _mesure_cle(run)
    if manque_cle is None:
        # La clé mesurée nomme l'instance : elle se pose au marqueur si elle
        # y manque — le marqueur que `migrated` écrit et que l'agent commite.
        _poser_instance(run, info)
    docker = run.root / DOCKERFILE
    manque_docker = (None if not docker.is_file() or config.dockerfile_copie_la_cle(docker)
                     else "%s ne copie pas %s dans l'image" % (DOCKERFILE, config.FICHIER_CLE))
    manques = [m for m in (manque_cle, manque_docker) if m]
    if not manques:
        return None, (" — clé de licence : %s" % tentative) if tentative else ""
    if tentative:
        manques[0] += " — récupération tentée : %s" % tentative
    if sans_cle:
        return None, (" — SANS clé de licence (--sans-cle) : %s ; le cockpit et le MCP déployés "
                      "resteront arrêtés tant qu'une clé valable n'est pas versionnée et copiée "
                      "dans l'image" % " ; ".join(manques))
    gestes = []
    if manque_cle is not None and manque_cle.endswith("n'est pas suivi par git"):
        # L'INDEX suffit à la mesure (`git ls-files`) : un commit, lui, est
        # refusé par le crochet tant que la 0.50.0 n'est pas confirmée — la
        # clé se commite avec le reste, une fois `migrated` passé.
        gestes.append("indexe la clé : `git add %s %s` (l'index suffit ; elle se commite avec "
                      "la migration, une fois la 0.50.0 confirmée)"
                      % (config.FICHIER_CLE, applier.MARKER))
    elif manque_cle is not None:
        gestes.append("sur %s, `python3 -m core.sync sync` (le moteur demande la clé au control "
                      "plane, l'écrit dans %s et la commite), ou `python3 -m core.licence_core "
                      "recuperer` puis le commit de %s et du marqueur ; sinon un superadmin colle "
                      "la clé dans le cockpit de cet ordinateur (l'écran de la licence, ou "
                      "Administration › Licence) — Naolytics la délivre"
                      % (TRUNK, config.FICHIER_CLE, config.FICHIER_CLE))
    if manque_docker:
        # Les deux formes se mesurent (`config.dockerfile_copie_la_cle`) : la
        # tolérante laisse l'image se construire tant que la clé manque.
        gestes.append("dans %s, ajoute `%s` aux sources de la ligne qui copie le marqueur (le "
                      "motif tolère l'absence du fichier : l'image se construit sans la clé), ou "
                      "une ligne `COPY %s ./` sous elle une fois le fichier présent"
                      % (DOCKERFILE, config.MOTIF_CLE, config.FICHIER_CLE))
    return ("migrations NON confirmées : %s — %s — à faire : %s ; puis relance "
            "`python3 -m core.sync migrated`, et seulement alors pousse (`--sans-cle` "
            "seulement quand Naolytics ne délivre pas de clé à cette instance : le client est "
            "prévenu que le cockpit et le MCP déployés resteront arrêtés)"
            % (" ; ".join(manques), RAISON_LICENCE, " ; ".join(gestes))), None


def cmd_migrated(run, version=None, compte_confirme=False, sans_cle=False):
    installed = run.marker.get("core_version")
    version = version or installed
    if not version:
        return run.finish("error", "aucune version installée dans %s, et aucune "
                          "version donnée" % applier.MARKER, 2)
    try:
        semver.parse(version)
    except ValueError as e:
        return run.finish("error", str(e), 2)
    done = [v for v in (run.marker.get("migrations_done") or []) if isinstance(v, str)]
    avant = migrations.plancher(done) or "0.0.0"
    # `--compte-confirme` ne remplace qu'une mesure IMPOSSIBLE (une base méta
    # que seule la plateforme joint) : une base qui répond et compte zéro
    # superadmin refuse, confirmation ou non — et un pilote absent de
    # l'interpréteur aussi : la base n'a pas été interrogée, elle peut très
    # bien répondre « zéro ».
    if (semver.compare(avant, SEUIL_COMPTES) < 0 <= semver.compare(version, SEUIL_COMPTES)
            and config.base_meta_declaree(run.root)):
        n, raison, total = _superadmins(run.root)
        if n is None and str(raison).startswith(MODULE_ABSENT):
            return run.finish(
                "refused", "migrations NON confirmées : les comptes de la base méta n'ont pas pu "
                           "être lus avec cet interpréteur (%s) — à faire : installe les "
                           "dépendances de l'instance dans son environnement (.venv ou venv : pip "
                           "install -r requirements.txt), puis relance `python3 -m core.sync "
                           "migrated` ; la base n'a pas été interrogée (`--compte-confirme` n'y "
                           "change rien)" % raison, 1)
        if n is None and not compte_confirme:
            return run.finish(
                "refused", "migrations NON confirmées : les comptes de la base méta n'ont pas pu "
                           "être lus d'ici (%s) — depuis la %s, pousser sans superadmin coupe tout "
                           "accès au cockpit déployé et au MCP — à faire : relance quand la base "
                           "méta répond ; si elle n'est accessible que depuis l'hébergeur, le "
                           "client confirme qu'un superadmin y existe, puis `python3 -m core.sync "
                           "migrated --compte-confirme`"
                % (raison, SEUIL_COMPTES), 1)
        if n == 0 and total:
            # Des comptes, mais aucun superadmin qui entre (en attente de son
            # lien, fermé, ou aucun n'a le rôle) : le cockpit ne propose pas
            # « Créer le premier compte » — il ne l'offre qu'à une base sans
            # aucun compte — et aucun superadmin n'y émet de lien. La sortie
            # est au terminal du client : `lien` n'imprime jamais un code à un
            # agent.
            return run.finish(
                "refused", "migrations NON confirmées : la base méta a %d compte(s) mais aucun "
                           "superadmin qui puisse se connecter (en attente de son lien "
                           "d'activation, fermé, ou aucun compte n'a le rôle) — « Créer le premier "
                           "compte » n'est proposé que si la base n'a aucun compte — à faire : le "
                           "client, dans son terminal, `.venv/bin/python -m core.comptes_core lien "
                           "--email <email du superadmin>` et suit le lien dans le cockpit local "
                           "(un compte fermé se rouvre d'abord : `activer --email <email>`), ou "
                           "donne le rôle à un compte qui se connecte déjà : `superadmin --email "
                           "<email>` ; puis relance `python3 -m core.sync migrated`, et seulement "
                           "alors pousse (`--compte-confirme` n'y change rien : la base a répondu)"
                           % total, 1)
        if n == 0:
            return run.finish(
                "refused", "migrations NON confirmées : la base méta n'a aucun superadmin actif — "
                           "depuis la %s, il faut un compte pour ouvrir le cockpit et le MCP, et "
                           "le web déployé ne crée jamais le premier compte — à faire : le client "
                           "crée le premier compte sur son ordinateur (le cockpit local, lancé "
                           "comme l'instance le lance — .venv/bin/python -m bi.server pour le "
                           "squelette, venv/bin/uvicorn bi.server:app --port <port> pour une "
                           "instance plus ancienne —, « Créer le premier compte »), puis un compte "
                           "pour chaque personne qui se connectait par la Basic ou un badge MCP ; "
                           "puis relance `python3 -m core.sync migrated`, et seulement alors "
                           "pousse (`--compte-confirme` n'y change rien : la base a répondu)"
                           % SEUIL_COMPTES, 1)
    note = ""
    if semver.compare(avant, SEUIL_LICENCE) < 0 <= semver.compare(version, SEUIL_LICENCE):
        refus, note = _franchir_la_licence(run, sans_cle)
        if refus:
            return run.finish("refused", refus, 1)
    run.out["instance_id"] = _attendue(run)
    if version not in done:
        done.append(version)
    run.marker["migrations_done"] = done
    run.save_marker()
    return run.finish("ok", "migrations confirmées jusqu'à %s (plancher : %s)%s"
                      % (version, migrations.plancher(done), note))


def _dernier_jour_du_bloc(bloc):
    """Le dernier jour servi d'un bloc licence (la veille de `arret`), ou None."""
    try:
        arret = datetime.strptime(bloc["arret"], "%Y-%m-%dT%H:%M:%SZ")
    except (KeyError, TypeError, ValueError):
        return None
    return (arret - timedelta(seconds=1)).date().isoformat()


def cmd_status(run):
    """Le marqueur, et la licence évaluée À L'INSTANT, hors ligne, sur les clés
    du poste (le marqueur n'en garde que la révocation et la vue du
    service) : un bloc écrit il y a des mois ne dit plus vrai. Rien
    n'est écrit."""
    m = run.marker
    run.out["latest"] = (m.get("core_latest") or {}).get("version")
    lic = _licence_hors_ligne(run, ecrire=False)
    run.out["instance_id"] = _attendue(run)
    run.out["marker"] = m
    if lic.get("expires"):
        dit = "%s · fin de période %s · dernier jour %s · source %s" % (
            lic.get("status"), lic["expires"], _dernier_jour_du_bloc(lic) or "?",
            lic.get("source") or "?")
    else:
        dit = "%s (%s)" % (lic.get("status") or "unknown", lic.get("message"))
    return run.finish("ok", "core %s · dernière connue %s · licence %s · %s" % (
        m.get("core_version") or "inconnue", run.out["latest"] or "inconnue", dit,
        ("RETENU %s (%s)" % (run.out["held"]["version"], run.out["held"]["reason"]))
        if run.out["held"] else "rien de retenu"))


# ── rendu ───────────────────────────────────────────────────────────────────

def _ligne_cle(cle):
    """La ligne de la demande de clé, quand elle a quelque chose à dire — une
    clé à jour et déjà versionnée ne fait pas de bruit."""
    if not isinstance(cle, dict) or not cle.get("etat"):
        return None
    if cle.get("commit_error"):
        return "  ⚠ clé de licence écrite dans %s mais non commitée : %s" % (
            config.FICHIER_CLE, cle["commit_error"])
    if cle.get("commit"):
        return ("  licence : clé commitée à part dans %s, valable jusqu'au %s — commit %s (pas "
                "poussé)" % (config.FICHIER_CLE, cle.get("jusqu_au"), cle["commit"]))
    dit = {"injoignable": "clé non vérifiée auprès du control plane",
           "refusee": "le control plane refuse",
           "revoquee": "révoquée par Naolytics, enregistrée au marqueur",
           "sans_cle": "aucune clé sur cet ordinateur à présenter au control plane",
           }.get(cle["etat"])
    if not dit:
        return None
    detail = cle.get("detail") if cle["etat"] in ("injoignable", "refusee") else None
    return "  licence : %s%s" % (dit, " (%s)" % detail if detail else "")


def render(out):
    lignes = ["doctrine-sync %s — %s%s" % (out["command"], out["status"],
                                           "  (DRY-RUN)" if out.get("dry_run") else "")]
    lignes.append("  " + (out.get("message") or ""))
    for verbe, dst in out.get("actions") or []:
        lignes.append("  %-38s %s" % (verbe, dst))
    for h in out.get("held_templates") or []:
        lignes.append("  ⚠ %s : %s" % (h["path"], h["reason"]))
    ligne_cle = _ligne_cle(out.get("cle"))
    if ligne_cle:
        lignes.append(ligne_cle)
    if out.get("commit"):
        lignes.append("  commit %s (pas poussé : exécute les migrations ci-dessous "
                      "s'il y en a, puis pousse main avec ton travail)" % out["commit"])
    if out.get("commit_error"):
        lignes.append("  ⚠ appliqué mais non commité : %s" % out["commit_error"])
    if out.get("status") == "ok" and out.get("marker") is not None:
        lignes.append(json.dumps(out["marker"], ensure_ascii=False, indent=2))
    bloc = migrations.render([(m["version"], m["text"]) for m in out.get("migrations") or []],
                             out.get("installed"), out.get("latest"))
    if bloc:
        lignes.append("")
        lignes.append(bloc)
    return "\n".join(lignes)


USAGE = """\
doctrine-sync : la descente du core.

  python3 -m core.sync sync|status [--root DIR] [--dry-run] [--json]
  python3 -m core.sync migrated [VERSION] [--compte-confirme] [--sans-cle]
        [--root DIR] [--dry-run] [--json]
"""

EPILOG = """\
Les migrations que sync affiche s'exécutent avant le push, puis se
confirment par migrated. migrated refuse une migration coupante non faite ;
son refus dit quoi faire. --sans-cle (Naolytics ne délivre pas de clé) ne se
lance que sur le oui explicite du client, prévenu que le cockpit et le MCP
déployés resteront arrêtés.

Sorties : 0 rien à faire, fait, ou retenu (un hold n'est pas une erreur) ·
1 migrated refusé · 2 erreur interne ou de configuration, en échec ouvert :
rien du core n'est appliqué, sauf une erreur après l'application, que
git status ou git log montre ; tu le dis dans ton compte rendu et tu n'es
pas bloqué. Avec --json, le JSON va toujours sur la sortie standard ;
sans, le rendu d'une sortie 2 va sur la sortie d'erreur.
"""


def main(argv=None):
    p = cli_core.Analyseur(prog="doctrine-sync", description=USAGE, epilog=EPILOG,
                           formatter_class=argparse.RawDescriptionHelpFormatter)
    common = cli_core.Analyseur(add_help=False)
    common.add_argument("--root", default=None, help="la racine de l'instance (défaut : le dossier "
                                                     "qui contient .doctrine.json)")
    common.add_argument("--dry-run", action="store_true")
    common.add_argument("--json", action="store_true")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("sync", parents=[common], help="descendre le core depuis le control plane")
    sub.add_parser("status", parents=[common], help="afficher le marqueur et la licence")
    mg = sub.add_parser("migrated", parents=[common],
                        help="confirmer les migrations (jusqu'à VERSION, défaut : l'installée)")
    mg.add_argument("version", nargs="?", default=None)
    mg.add_argument("--compte-confirme", action="store_true",
                    help="la base méta n'est pas accessible d'ici : le client confirme qu'un "
                         "superadmin y existe — sans effet quand la base répond")
    mg.add_argument("--sans-cle", action="store_true",
                    help="Naolytics ne délivre pas de clé à cette instance (révoquée, sans "
                         "control plane) : la migration de la clé se confirme quand même, et le "
                         "cockpit et le MCP déployés resteront arrêtés sans clé — ne débloque "
                         "rien")
    args = p.parse_args(argv)
    if not args.cmd:
        p.print_help()
        return 0
    run = Run(args.cmd, args.root or config.racine(), args.dry_run)
    try:
        if args.cmd == "sync":
            code = cmd_sync(run)
        elif args.cmd == "status":
            code = cmd_status(run)
        else:
            code = cmd_migrated(run, args.version, args.compte_confirme, args.sans_cle)
    except config.ConfigError as e:
        run.finish("error", "%s — corrige-le, état inchangé" % e)
        code = 2
    except Exception as e:  # noqa: BLE001 — erreur interne : échec OUVERT
        run.finish("error", "erreur interne — %s: %s" % (type(e).__name__, e))
        code = 2
    # Le JSON est un contrat (un script le lit sur stdout) ; le texte d'une
    # sortie 2 est pour un humain, sur stderr.
    if args.json:
        print(json.dumps(run.out, ensure_ascii=False, indent=2))
    else:
        print(render(run.out), file=sys.stdout if code != 2 else sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
