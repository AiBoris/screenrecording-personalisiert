"""
Which project (= which screen recording) fits a recipient's industry. Free, local.

  .venv/bin/python pipeline/projekte.py              list all sibling projects with their industries
  .venv/bin/python pipeline/projekte.py "Friseur"    the project(s) whose config.json -> branchen
                                                     matches, best first

Every project sits next to this one (same parent folder) and lists its industries in
config.json -> "branchen": ["Friseur", "Coiffeur", "Salon"]. Matching ignores case and also
counts partial words ("Friseursalon" matches "Friseur").
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lead  # noqa: E402

VIDEO_EXT = (".mp4", ".mov", ".m4v", ".webm", ".mkv")


def projects():
    found = []
    for cfg_file in sorted(lead.ROOT.parent.glob("*/config.json")):
        try:
            cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if "aufnahme" not in cfg and "avatar" not in cfg:
            continue
        folder = cfg_file.parent
        leads_dir = folder / "leads"
        n = len([p for p in leads_dir.glob("*") if p.is_file() and not p.name.startswith(".")]) \
            if leads_dir.is_dir() else 0
        rec = any(p.suffix.lower() in VIDEO_EXT
                  for p in (folder / "aufnahme").glob("*")) if (folder / "aufnahme").is_dir() else False
        found.append({"name": folder.name, "branchen": cfg.get("branchen") or [],
                      "leads": n, "aufnahme": rec})
    return found


def score(query, branchen):
    q = query.lower().strip()
    best = 0
    for b in branchen:
        b = str(b).lower().strip()
        if not b:
            continue
        if q == b:
            best = max(best, 3)
        elif b in q or q in b:
            best = max(best, 2)
        elif set(q.split()) & set(b.split()):
            best = max(best, 1)
    return best


def main(argv):
    found = projects()
    if not found:
        lead._fail("No projects found next to %s." % lead.ROOT)
    if not argv:
        for p in found:
            print("%-24s %-40s %3d Empfänger  %s" % (
                p["name"], ", ".join(p["branchen"]) or "(keine branchen)", p["leads"],
                "Aufnahme da" if p["aufnahme"] else "keine Aufnahme"))
        return
    query = " ".join(argv)
    hits = sorted(((score(query, p["branchen"]), p) for p in found), key=lambda x: -x[0])
    hits = [(s, p) for s, p in hits if s > 0]
    if not hits:
        print("Kein Projekt für '%s'. Vorhanden: %s" % (
            query, "; ".join("%s (%s)" % (p["name"], ", ".join(p["branchen"]) or "-")
                             for p in found)))
        sys.exit(1)
    for s, p in hits:
        print("%s  (%s)%s" % (p["name"], ", ".join(p["branchen"]),
                              "" if p["aufnahme"] else "  - noch keine Aufnahme"))


if __name__ == "__main__":
    main(sys.argv[1:])
