"""Shared helpers for the pipeline plus a small script checker.

Usage:
    python pipeline/lead.py <lead>

Prints every section of out/<lead>/script.json with word count, estimated
speaking time and (for moments) the moment length and word budget, and flags
sections that will not fit.

Other scripts import from here: ROOT, LEADS, OUT, MAX_SECTION_SECONDS,
config, parse_time, find_recording, recording_path, load_moments, lead_file,
paths, load_script, words, estimate_seconds, label.
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LEADS = ROOT / "leads"
OUT = ROOT / "out"

MAX_SECTION_SECONDS = 65.0
DEFAULT_WPS = 2.6
VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}


def _fail(msg):
    sys.exit("[ERROR] " + msg)


def _is_set(value):
    """Config values count as unset when empty or still a YOUR_ placeholder."""
    if value is None:
        return False
    text = str(value).strip()
    return bool(text) and not text.startswith("YOUR_")


def config():
    """Read config.json fresh on every call."""
    cfg_file = ROOT / "config.json"
    if not cfg_file.is_file():
        _fail("config.json not found in %s. Create it from the template." % ROOT)
    try:
        data = json.loads(cfg_file.read_text(encoding="utf-8"))
    except ValueError as exc:
        _fail("config.json is not valid JSON (%s). Fix the file." % exc)
    if not isinstance(data, dict):
        _fail("config.json must contain a JSON object.")
    return data


def _section(cfg, key):
    value = cfg.get(key)
    return value if isinstance(value, dict) else {}


# ---------------------------------------------------------------- time parsing

_NUM = re.compile(r"^\d+(\.\d+)?$")
_INT = re.compile(r"^\d+$")


def parse_time(s):
    """Parse 'm:ss', 'm:ss.s', 'h:mm:ss' or plain seconds into float seconds."""
    if isinstance(s, (int, float)) and not isinstance(s, bool):
        if s < 0:
            raise ValueError("negative time: %r" % s)
        return float(s)
    text = str(s).strip()
    if not text:
        raise ValueError("empty time")
    parts = text.split(":")
    if len(parts) > 3:
        raise ValueError("invalid time: %r" % s)
    # all leading fields are whole numbers, the last may carry decimals
    for p in parts[:-1]:
        if not _INT.match(p):
            raise ValueError("invalid time: %r" % s)
    if not _NUM.match(parts[-1]):
        raise ValueError("invalid time: %r" % s)
    if len(parts) == 1:
        return float(parts[0])
    secs = float(parts[-1])
    if secs >= 60:
        raise ValueError("seconds must be below 60: %r" % s)
    if len(parts) == 2:
        return int(parts[0]) * 60 + secs
    minutes = int(parts[1])
    if minutes >= 60:
        raise ValueError("minutes must be below 60: %r" % s)
    return int(parts[0]) * 3600 + minutes * 60 + secs


def fmt_time(sec):
    """Human friendly m:ss / m:ss.ss label."""
    sec = max(0.0, float(sec))
    minutes = int(sec // 60)
    rest = sec - minutes * 60
    if abs(rest - round(rest)) < 1e-6:
        whole = int(round(rest))
        if whole == 60:
            minutes, whole = minutes + 1, 0
        return "%d:%02d" % (minutes, whole)
    return "%d:%05.2f" % (minutes, rest)


# ---------------------------------------------------------------- recording

def _videos_in_aufnahme():
    aufnahme = ROOT / "aufnahme"
    if not aufnahme.is_dir():
        return []
    return sorted(p for p in aufnahme.iterdir()
                  if p.is_file() and not p.name.startswith(".")
                  and p.suffix.lower() in VIDEO_SUFFIXES)


def find_recording():
    """Configured recording if it exists, else the only video in aufnahme/, else None."""
    aufnahme_cfg = _section(config(), "aufnahme")
    configured = aufnahme_cfg.get("recording")
    if _is_set(configured):
        candidate = Path(str(configured)).expanduser()
        if not candidate.is_absolute():
            candidate = ROOT / candidate
        if candidate.is_file():
            return candidate
    found = _videos_in_aufnahme()
    if len(found) == 1:
        return found[0]
    return None


def recording_path():
    rec = find_recording()
    if rec is not None:
        return rec
    found = _videos_in_aufnahme()
    if len(found) > 1:
        _fail("Several videos in aufnahme/ (%s). Name the one to use in config.json "
              "under aufnahme.recording." % ", ".join(p.name for p in found))
    _fail("No screen recording found. Put the recording (.mp4/.mov/.m4v/.webm/.mkv) "
          "into aufnahme/ or set aufnahme.recording in config.json.")


# ---------------------------------------------------------------- moments

def _moments_file():
    aufnahme_cfg = _section(config(), "aufnahme")
    rel = aufnahme_cfg.get("moments")
    if not _is_set(rel):
        rel = "aufnahme/moments.md"
    p = Path(str(rel)).expanduser()
    return p if p.is_absolute() else ROOT / p


def load_moments():
    """Parse the moments table: {number: {number, name, start, end, length}}."""
    mfile = _moments_file()
    if not mfile.is_file():
        _fail("Moments file %s not found. Create it with a table "
              "'| # | Moment | Start | End |'." % mfile)
    result = {}
    for lineno, raw in enumerate(mfile.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 4 or not _INT.match(cells[0]):
            continue
        num = int(cells[0])
        name, start_s, end_s = cells[1], cells[2], cells[3]
        try:
            start = parse_time(start_s)
            end = parse_time(end_s)
        except ValueError:
            _fail("%s line %d: invalid time (%r / %r). Use m:ss, m:ss.s, h:mm:ss "
                  "or seconds." % (mfile.name, lineno, start_s, end_s))
        if end <= start:
            _fail("%s line %d: moment %d ends (%s) before or at its start (%s). "
                  "Fix the times." % (mfile.name, lineno, num, end_s, start_s))
        if num in result:
            _fail("%s line %d: moment number %d appears twice. Number the "
                  "moments uniquely." % (mfile.name, lineno, num))
        result[num] = {"number": num, "name": name, "start": start,
                       "end": end, "length": end - start}
    if not result:
        _fail("%s has no valid moment rows. Add rows like '| 1 | Dashboard | 0:12 | 0:31 |'."
              % mfile)
    return result


# ---------------------------------------------------------------- leads and paths

def lead_file(name):
    hits = []
    if LEADS.is_dir():
        hits = [p for p in LEADS.iterdir()
                if p.is_file() and not p.name.startswith(".") and p.stem == name]
    if not hits:
        _fail("No lead file leads/%s.* found. Create one file per recipient in leads/." % name)
    if len(hits) > 1:
        _fail("Several lead files for %r (%s). Keep exactly one."
              % (name, ", ".join(sorted(p.name for p in hits))))
    return hits[0]


def paths(name, stub=False):
    lead_file(name)
    base = OUT / name
    work = base / "stub" if stub else base
    return {
        "base": base,
        "script": base / "script.json",
        "work": work,
        "audio": work / "audio",
        "avatar": work / "avatar",
        "parts": work / "parts",
        "tmp": work / "tmp",
        "final": work / ("final-stub.mp4" if stub else "final.mp4"),
    }


# ---------------------------------------------------------------- script

def _moment_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and _INT.match(value.strip()):
        return int(value.strip())
    return None


def website_moment(name):
    """The recipient's own website as a moment: out/<lead>/website/website.mp4,
    made by website.py. Behaves like a moment of the recording, with its own source."""
    clip = OUT / name / "website" / "website.mp4"
    if not clip.is_file():
        _fail("script.json uses 'website' but %s is missing. Run "
              "pipeline/website.py %s <url> first." % (clip, name))
    import subprocess
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(clip)], capture_output=True, text=True)
    try:
        length = float(out.stdout.strip())
    except ValueError:
        _fail("Cannot read the length of %s." % clip)
    return {"number": None, "name": "Webseite des Empfängers", "start": 0.0,
            "end": length, "length": round(length, 3), "source": str(clip)}


def load_script(name):
    script_file = paths(name)["script"]
    if not script_file.is_file():
        _fail("%s not found. Write the script for %s first." % (script_file, name))
    try:
        data = json.loads(script_file.read_text(encoding="utf-8"))
    except ValueError as exc:
        _fail("%s is not valid JSON (%s)." % (script_file, exc))
    raw = data.get("sections") if isinstance(data, dict) else None
    if not isinstance(raw, list) or not raw:
        _fail("%s needs a non-empty 'sections' list." % script_file)

    moments = None
    out, seen = [], set()
    for idx, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            _fail("script.json section %d is not an object." % idx)
        text = str(item.get("text") or "").strip()
        ref = item.get("moment")
        if ref in ("intro", "close"):
            sec = {"id": ref, "kind": ref, "moment": None, "text": text}
        elif ref == "website":
            sec = {"id": "web", "kind": "moment", "moment": website_moment(name),
                   "text": text}
        else:
            num = _moment_number(ref)
            if num is None:
                _fail("script.json section %d: unknown moment %r (use 'intro', "
                      "'close', 'website' or a moment number)." % (idx, ref))
            if moments is None:
                moments = load_moments()
            if num not in moments:
                _fail("script.json section %d: moment %d is not in the moments table."
                      % (idx, num))
            sec = {"id": "m%d" % num, "kind": "moment", "moment": moments[num],
                   "text": text}
        if not text:
            _fail("script.json section %d (%s) has no text." % (idx, sec["id"]))
        if sec["id"] in seen:
            _fail("script.json: section %s appears twice." % sec["id"])
        seen.add(sec["id"])
        out.append(sec)
    if out[0]["kind"] != "intro":
        _fail("script.json: the first section must be 'intro'.")
    if out[-1]["kind"] != "close":
        _fail("script.json: the last section must be 'close'.")
    return out


def words(text):
    return len(str(text).split())


def _wps():
    try:
        value = float(_section(config(), "script").get("words_per_second", DEFAULT_WPS))
    except (TypeError, ValueError):
        value = DEFAULT_WPS
    return value if value > 0 else DEFAULT_WPS


def estimate_seconds(text):
    return words(text) / _wps()


def label(sec):
    if sec.get("kind") == "moment" and sec.get("moment"):
        return "%s %s" % (sec["id"], sec["moment"]["name"])
    return sec["id"]


# ---------------------------------------------------------------- CLI


# ---------------------------------------------------------------- grundtext

GRUNDTEXT_KEYS = {"intro": "intro", "einstieg": "intro", "website": "web", "webseite": "web",
                  "close": "close", "outro": "close", "schluss": "close"}


def grundtext_file():
    return ROOT / "aufnahme" / "grundtext.md"


def load_grundtext():
    """aufnahme/grundtext.md -> {section id: text}. Headings: '## intro', '## website',
    '## 1' (moment number, optionally '## 1 Name'), '## close'. Lines starting with '>' and
    the text before the first heading are notes and ignored. None if the file is missing."""
    f = grundtext_file()
    if not f.is_file():
        return None
    out, key, buf = {}, None, []

    def flush():
        if key is not None:
            text = " ".join(l.strip() for l in buf if l.strip() and not l.lstrip().startswith(">"))
            if text:
                out[key] = text

    for line in f.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            flush()
            head = line[3:].strip().split()[0].lower().rstrip(":.") if line[3:].strip() else ""
            key = GRUNDTEXT_KEYS.get(head) or ("m%d" % int(head) if head.isdigit() else None)
            buf = []
        elif key is not None:
            buf.append(line)
    flush()
    return out


def kept_share(base, text):
    """Share of the base text's words that are still in the script text, in order."""
    import difflib
    a = re.findall(r"\w+", re.sub(r"\[[^\]]*\]", " ", base.lower()))
    b = re.findall(r"\w+", text.lower())
    if not a:
        return 1.0
    m = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return sum(bl.size for bl in m.get_matching_blocks()) / float(len(a))


def _main(argv):
    if len(argv) != 1:
        sys.exit("Usage: python pipeline/lead.py <lead>")
    name = argv[0]
    sections = load_script(name)
    wps = _wps()
    problems = 0
    total = 0.0
    base = load_grundtext()
    if base is None:
        print("! no aufnahme/grundtext.md - write the base text first (see SKILL.md, grundtext)\n")
        problems += 1
    for sec in sections:
        n = words(sec["text"])
        est = estimate_seconds(sec["text"])
        line = "%-28s %4d words  ~%5.1fs" % (label(sec), n, est)
        notes = []
        if sec["kind"] == "moment":
            mlen = sec["moment"]["length"]
            line += "  | moment %5.1fs, budget %d words" % (mlen, int(mlen * wps))
            total += max(est, mlen)
            if est > mlen:
                problems += 1
                notes.append("! longer than the moment by %.1fs - last frame will be held"
                             % (est - mlen))
        else:
            total += est
            if est > MAX_SECTION_SECONDS:
                problems += 1
                notes.append("! longer than %.0fs - avatar clip too long, shorten the text"
                             % MAX_SECTION_SECONDS)
        if "[" in sec["text"] or "]" in sec["text"]:
            problems += 1
            notes.append("! a [marker] from the base text is still in the text")
        if base is not None:
            if sec["id"] in base:
                share = kept_share(base[sec["id"]], sec["text"])
                line += "  | base %3d%%" % round(share * 100)
                if share < 0.6:
                    problems += 1
                    notes.append("! only %d%% of the base text kept - personalise the marked "
                                 "places, keep the rest" % round(share * 100))
            else:
                notes.append("(no base text for this section)")
        print(line)
        for note in notes:
            print("  " + note)
        print("  " + sec["text"])
        print()
    print("Total: ~%.1fs (%s)" % (total, fmt_time(round(total))))
    if problems:
        print("[WARN] %d problem(s) found, see '!' above." % problems)
    else:
        print("[OK] script fits.")


if __name__ == "__main__":
    _main(sys.argv[1:])
