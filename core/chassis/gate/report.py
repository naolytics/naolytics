"""La sortie du harnais : enseigner d'abord, juger ensuite."""
import json

_ICONES = {"block": "⛔", "warning": "⚠", "info": "·"}
_ORDRE = {"block": 0, "warning": 1, "info": 2}


def render(findings, base, mode):
    lignes = ["doctrine-gate — base %s · %s" % (base, mode)]
    if not findings:
        lignes.append("✓ rien à signaler : la doctrine est respectée.")
        return "\n".join(lignes)
    tri = sorted(findings, key=lambda f: (_ORDRE.get(f["level"], 3), f.get("path") or ""))
    for f in tri:
        lignes.append("%s %s — %s" % (_ICONES.get(f["level"], "·"),
                                      f.get("path", "?"), f["message"]))
        if f.get("todo"):
            lignes.append("     À faire : %s" % f["todo"])
    refus = sum(1 for f in findings if f["level"] == "block")
    avert = sum(1 for f in findings if f["level"] == "warning")
    lignes.append("")
    if refus:
        lignes.append("⛔ %d refus. Chaque ligne ci-dessus dit quoi faire." % refus)
    else:
        lignes.append("✓ aucun refus (%d avertissement(s))." % avert)
    return "\n".join(lignes)


def to_json(findings, base, mode):
    return json.dumps({
        "base": base, "mode": mode,
        "blocks": sum(1 for f in findings if f["level"] == "block"),
        "findings": findings,
    }, ensure_ascii=False, indent=2)
