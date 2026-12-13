"""
Overview of all recipients in this project: where each one stands and what the open steps
would cost. Free, no API calls.

  .venv/bin/python pipeline/uebersicht.py            status table + totals
  .venv/bin/python pipeline/uebersicht.py --skripte  also writes out/_uebersicht-skripte.md,
                                                     every script in one file for one approval

Status per recipient: Skript (script.json), Stimme (sections still to voice), Schnitt (cut
preview), Avatar (intro/close clips), Fertig (final.mp4). The totals give the characters still
to voice (ElevenLabs, 1 credit per character on most plans; ask for the exact price with
estimate_only) and the avatar seconds still to render with the HeyGen list rate.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lead  # noqa: E402
from avatar_clip import RATES  # noqa: E402

AVATAR_PAD = 0.6   # seconds a voice slice is usually longer than the estimate (breath, gap)


def leads():
    return sorted(p.stem for p in lead.LEADS.glob("*")
                  if p.is_file() and not p.name.startswith("."))


def voice_status(sec, audio_dir, vid):
    side = audio_dir / ("%s.json" % sec["id"])
    if not ((audio_dir / ("%s.mp3" % sec["id"])).is_file() and side.is_file()):
        return "fehlt"
    meta = json.loads(side.read_text(encoding="utf-8"))
    if meta.get("text") != sec["text"] or meta.get("voice") != vid:
        return "veraltet"
    return "aktuell"


def load_sections(name):
    """load_script without stopping the whole overview on one broken script."""
    if not lead.paths(name)["script"].is_file():
        return None, "kein Skript"
    try:
        return lead.load_script(name), None
    except SystemExit as exc:
        return None, str(exc).replace("[ERROR] ", "")[:60]


def main(argv):
    write_scripts = "--skripte" in argv
    cfg = lead.config()
    vid = (cfg.get("voice") or {}).get("id") or ""
    engine = (cfg.get("avatar") or {}).get("engine", "heygen-avatar-6")
    rate = RATES.get(engine)
    names = leads()
    if not names:
        lead._fail("No recipients in leads/.")

    rows, chars_todo, avatar_todo = [], 0, 0.0
    md = ["# Alle Skripte zur Freigabe\n"]
    for name in names:
        sections, problem = load_sections(name)
        p = lead.paths(name)
        if sections is None:
            rows.append((name, problem, "-", "-", "-", "-"))
            continue
        todo = [s for s in sections if voice_status(s, p["audio"], vid) != "aktuell"]
        chars = sum(len(s["text"]) for s in todo)
        chars_todo += chars
        stimme = "aktuell" if not todo else "%d offen (%d Zeichen)" % (len(todo), chars)
        cut = p["base"] / "preview" / "C-continuous-cut.mp4"
        schnitt = "ja" if cut.is_file() else "nein"
        state_file = p["avatar"] / "state.json"
        state = json.loads(state_file.read_text()) if state_file.is_file() else {"sections": {}}
        missing = []
        for s in sections:
            if s["kind"] == "moment":
                continue
            if not state["sections"].get(s["id"], {}).get("done"):
                missing.append(s)
                avatar_todo += lead.estimate_seconds(s["text"]) + AVATAR_PAD
        avatar = "fertig" if not missing else "%d offen" % len(missing)
        fertig = "ja" if p["final"].is_file() else "nein"
        rows.append((name, "ok", stimme, schnitt, avatar, fertig))
        if write_scripts:
            md.append("## %s\n" % name)
            for s in sections:
                md.append("**%s**  \n%s\n" % (lead.label(s), s["text"]))

    head = ("Empfänger", "Skript", "Stimme", "Schnitt", "Avatar", "Fertig")
    widths = [max(len(str(r[i])) for r in rows + [head]) for i in range(len(head))]
    for r in [head] + rows:
        print("  ".join(str(c).ljust(widths[i]) for i, c in enumerate(r)))

    print("\n%d Empfänger. Noch offen:" % len(names))
    print("  Stimme: %d Zeichen (ElevenLabs; genauen Preis mit estimate_only abfragen)" % chars_todo)
    if rate:
        print("  Avatar: ca. %.0f s HeyGen-Video, ca. %.0f Credits bei %d Credits/min (%s)"
              % (avatar_todo, avatar_todo / 60 * rate, rate, engine))
    else:
        print("  Avatar: ca. %.0f s HeyGen-Video (kein Satz für Engine %s hinterlegt)"
              % (avatar_todo, engine))
    print("Nichts erzeugt. Vor jedem Lauf fragen.")
    if write_scripts:
        target = lead.OUT / "_uebersicht-skripte.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(md), encoding="utf-8")
        print("[OK] %s" % target)


if __name__ == "__main__":
    main(sys.argv[1:])
