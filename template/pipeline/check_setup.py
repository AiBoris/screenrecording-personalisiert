"""Check whether the project is ready to produce videos.

Usage:
    python pipeline/check_setup.py

Checks tools, config.json (name, avatar, voice), optional word timestamps
(whisper-cli + model), the screen recording, the moments table and the lead
files. Exits with an error count when something is missing.
"""

import shutil
import subprocess
import sys
from pathlib import Path

import lead

WHISPER_MODELS = ("ggml-large-v3.bin", "ggml-medium.bin", "ggml-small.bin")
WHISPER_DIR = Path.home() / ".cache" / "hyperframes" / "whisper" / "models"


class Report(object):
    def __init__(self):
        self.errors = 0

    def group(self, title):
        print("\n" + title)

    def ok(self, text):
        print("  ✓ " + text)

    def bad(self, text):
        self.errors += 1
        print("  ✗ " + text)

    def hint(self, text):
        print("  ! " + text)


def _set(value):
    return lead._is_set(value)


def _catch(func):
    """Call a lead helper that may sys.exit; return (value, error message)."""
    try:
        return func(), None
    except SystemExit as exc:
        msg = str(exc.code) if exc.code is not None else "failed"
        return None, msg.replace("[ERROR] ", "")


def _duration(path):
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        return float(proc.stdout.decode().strip().splitlines()[0])
    except (IndexError, ValueError):
        return None


def main():
    r = Report()
    cfg, err = _catch(lead.config)
    if err:
        sys.exit("[ERROR] " + err)

    r.group("Tools")
    have_probe = False
    for tool in ("ffmpeg", "ffprobe"):
        if shutil.which(tool):
            r.ok("%s found" % tool)
            have_probe = have_probe or tool == "ffprobe"
        else:
            r.bad("%s not on PATH - install ffmpeg (e.g. 'brew install ffmpeg')" % tool)

    r.group("Name")
    name = cfg.get("your_name")
    if _set(name):
        r.ok("your_name: %s" % name)
    else:
        r.bad("your_name is not set in config.json")

    r.group("Avatar")
    avatar = cfg.get("avatar") if isinstance(cfg.get("avatar"), dict) else {}
    if _set(avatar.get("id")):
        engine = avatar.get("engine") if _set(avatar.get("engine")) else "heygen-avatar-6"
        shown = avatar.get("name") if _set(avatar.get("name")) else "(no name)"
        r.ok("avatar.id %s - %s, engine %s" % (avatar.get("id"), shown, engine))
    else:
        r.bad("avatar.id is not set in config.json")
    r.hint("The avatar ID is checked via the HeyGen connector; no API key needed.")

    r.group("Voice")
    voice = cfg.get("voice") if isinstance(cfg.get("voice"), dict) else {}
    if _set(voice.get("id")):
        model = voice.get("model") if _set(voice.get("model")) else "(default model)"
        r.ok("voice.id %s - model %s" % (voice.get("id"), model))
    else:
        r.bad("voice.id is not set in config.json")
    r.hint("The voice ID is checked via the ElevenLabs connector; no API key needed.")

    r.group("Word timestamps")
    if shutil.which("whisper-cli"):
        r.ok("whisper-cli found")
    else:
        r.hint("whisper-cli not on PATH - word timestamps are not available locally")
    models = [m for m in WHISPER_MODELS if (WHISPER_DIR / m).is_file()]
    if models:
        r.ok("whisper model: %s" % models[0])
    else:
        r.hint("no whisper model (%s) in %s" % (", ".join(WHISPER_MODELS), WHISPER_DIR))

    r.group("Recording")
    rec, err = _catch(lead.recording_path)
    if err:
        r.bad(err)
    else:
        length = _duration(rec) if have_probe else None
        if length is None:
            r.bad("%s found, but its length cannot be read" % rec.name)
        else:
            r.ok("%s (%s)" % (rec.relative_to(lead.ROOT) if lead.ROOT in rec.parents
                              else rec, lead.fmt_time(round(length, 2))))

    r.group("Moments")
    moments, err = _catch(lead.load_moments)
    if err:
        r.bad(err)
    else:
        r.ok("%d moment(s) in the moments table" % len(moments))
        if rec is not None and have_probe:
            length = _duration(rec)
            for m in moments.values():
                if length is not None and m["end"] > length + 0.05:
                    r.bad("moment %d ends at %s, after the end of the recording"
                          % (m["number"], lead.fmt_time(m["end"])))

    r.group("Grundtext")
    base = lead.load_grundtext()
    if base is None:
        r.bad("aufnahme/grundtext.md is missing - run 'grundtext' (once per recording)")
    else:
        missing = [k for k in ("intro", "close") if k not in base]
        if missing:
            r.bad("grundtext.md has no section %s" % " / ".join(missing))
        else:
            r.ok("grundtext.md: %s" % ", ".join(sorted(base)))

    r.group("Leads")
    leads = []
    if lead.LEADS.is_dir():
        leads = sorted(p.stem for p in lead.LEADS.iterdir()
                       if p.is_file() and not p.name.startswith("."))
    if leads:
        r.ok("%d lead file(s): %s" % (len(leads), ", ".join(leads)))
    else:
        r.bad("no lead files in leads/ - add one file per recipient")

    print()
    if r.errors:
        sys.exit("[ERROR] %d problem(s) found. Fix the points marked ✗ above." % r.errors)
    print("[OK] All set. Run a lead with: /screenrecording-personalisiert <lead>")


if __name__ == "__main__":
    main()
