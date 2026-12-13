"""Simple assembly of one lead's video, plus a free structural test.

Usage:
    python pipeline/composite.py <lead>          # real audio + avatar clips
    python pipeline/composite.py <lead> --stub   # sine tones + test pattern, no credits

Builds one part per script section in out/<lead>/parts (stub: out/<lead>/stub/parts)
and joins them without re-encoding into final.mp4 (stub: final-stub.mp4).

Also exports output_size(), probe_duration(path) and run(cmd, what) for other scripts.
"""

import shutil
import subprocess
import sys

import lead

AUDIO_RATE = 48000


def _fail(msg):
    sys.exit("[ERROR] " + msg)


def output_size():
    """(width, height, fps) from config.output with defaults 1920x1080@30."""
    out = lead.config().get("output")
    out = out if isinstance(out, dict) else {}

    def num(key, default, cast):
        try:
            value = cast(out.get(key, default))
        except (TypeError, ValueError):
            return default
        return value if value > 0 else default

    return num("width", 1920, int), num("height", 1080, int), num("fps", 30, int)


def run(cmd, what):
    """Run a command; abort with `what` and the tail of stderr on failure."""
    try:
        proc = subprocess.run([str(c) for c in cmd], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE)
    except FileNotFoundError:
        _fail("%s: %s is not installed or not on PATH." % (what, cmd[0]))
    if proc.returncode != 0:
        tail = proc.stderr.decode("utf-8", "replace").strip().splitlines()[-12:]
        _fail("%s failed:\n%s" % (what, "\n".join(tail)))
    return proc


def probe_duration(path):
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        value = float(proc.stdout.decode().strip().splitlines()[0])
    except (IndexError, ValueError):
        _fail("Cannot read the duration of %s. Is it a valid media file?" % path)
    return value


def require_tools():
    missing = [t for t in ("ffmpeg", "ffprobe") if shutil.which(t) is None]
    if missing:
        _fail("%s not found on PATH. Install ffmpeg (e.g. 'brew install ffmpeg')."
              % " and ".join(missing))


def video_codec_args(fps):
    """Identical encoding settings for every part so they can be stream-copied."""
    return ["-c:v", "libx264", "-preset", "medium", "-crf", "20",
            "-pix_fmt", "yuv420p", "-r", str(fps),
            "-video_track_timescale", str(fps * 1000)]


def audio_codec_args():
    return ["-c:a", "aac", "-b:a", "192k", "-ar", str(AUDIO_RATE), "-ac", "2"]


def fill_filter(w, h):
    """Scale to cover the frame and crop the centre."""
    return ("scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,setsar=1"
            % (w, h, w, h))


def fit_filter(w, h):
    """Scale to fit inside the frame, black bars instead of distortion."""
    return ("scale=%d:%d:force_original_aspect_ratio=decrease,"
            "pad=%d:%d:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1" % (w, h, w, h))


def concat_copy(files, target, list_file, what):
    list_file.parent.mkdir(parents=True, exist_ok=True)
    lines = ["file '%s'" % str(f).replace("'", "'\\''") for f in files]
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", list_file,
         "-c", "copy", "-movflags", "+faststart", target], what)


# ---------------------------------------------------------------- stub inputs

def make_stub_inputs(sections, p, w, h, fps):
    p["audio"].mkdir(parents=True, exist_ok=True)
    p["avatar"].mkdir(parents=True, exist_ok=True)
    for sec in sections:
        dur = max(1.0, lead.estimate_seconds(sec["text"]))
        run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
             "-i", "sine=frequency=440:sample_rate=%d:duration=%.3f" % (AUDIO_RATE, dur),
             "-ac", "2", "-c:a", "libmp3lame", "-b:a", "128k",
             p["audio"] / ("%s.mp3" % sec["id"])],
            "Creating stub tone for %s" % sec["id"])
        if sec["kind"] != "moment":
            run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                 "-i", "testsrc2=size=%dx%d:rate=%d:duration=%.3f" % (w, h, fps, dur),
                 "-c:v", "libx264", "-pix_fmt", "yuv420p",
                 p["avatar"] / ("%s.mp4" % sec["id"])],
                "Creating stub avatar clip for %s" % sec["id"])
    print("[OK] stub inputs in %s" % p["work"])


# ---------------------------------------------------------------- parts

def build_avatar_part(sec, p, w, h, fps, target):
    clip = p["avatar"] / ("%s.mp4" % sec["id"])
    audio = p["audio"] / ("%s.mp3" % sec["id"])
    a_len = probe_duration(audio)
    c_len = probe_duration(clip)
    hold = max(0.0, a_len - c_len)
    vf = "[0:v]%s,fps=%d,tpad=stop_mode=clone:stop_duration=%.3f,format=yuv420p[v]" % (
        fill_filter(w, h), fps, hold + 1.0)
    af = "[1:a]aresample=%d,apad[a]" % AUDIO_RATE
    run(["ffmpeg", "-y", "-v", "error", "-i", clip, "-i", audio,
         "-filter_complex", vf + ";" + af, "-map", "[v]", "-map", "[a]",
         "-t", "%.3f" % a_len] + video_codec_args(fps) + audio_codec_args() + [target],
        "Building part %s" % sec["id"])
    note = "  (clip %.1fs shorter, last frame held)" % hold if hold > 1.0 / fps else ""
    return a_len, note


def build_moment_part(sec, p, rec, w, h, fps, target):
    m = sec["moment"]
    audio = p["audio"] / ("%s.mp3" % sec["id"])
    a_len = probe_duration(audio)
    length = max(m["length"], a_len)
    hold = max(0.0, a_len - m["length"])
    vf = "[0:v]fps=%d,%s,tpad=stop_mode=clone:stop_duration=%.3f,format=yuv420p[v]" % (
        fps, fit_filter(w, h), hold + 1.0)
    af = "[1:a]aresample=%d,apad[a]" % AUDIO_RATE
    run(["ffmpeg", "-y", "-v", "error",
         "-ss", "%.3f" % m["start"], "-t", "%.3f" % m["length"], "-i", m.get("source") or rec,
         "-i", audio, "-filter_complex", vf + ";" + af, "-map", "[v]", "-map", "[a]",
         "-t", "%.3f" % length] + video_codec_args(fps) + audio_codec_args() + [target],
        "Building part %s" % sec["id"])
    note = ("  (voice %.1fs longer than the moment, last frame held)" % hold
            if hold > 1.0 / fps else "")
    return length, note


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    flags = {a for a in argv if a.startswith("--")}
    unknown = flags - {"--stub"}
    if len(args) != 1 or unknown:
        sys.exit("Usage: python pipeline/composite.py <lead> [--stub]")
    name, stub = args[0], "--stub" in flags

    require_tools()
    sections = lead.load_script(name)
    p = lead.paths(name, stub=stub)
    w, h, fps = output_size()
    rec = lead.recording_path()
    rec_len = probe_duration(rec)

    for sec in sections:
        if (sec["kind"] == "moment" and not sec["moment"].get("source")
                and sec["moment"]["end"] > rec_len + 0.05):
            _fail("Moment %s ends at %.2fs but the recording is only %.2fs long. "
                  "Fix aufnahme/moments.md." % (lead.label(sec), sec["moment"]["end"], rec_len))

    if stub:
        make_stub_inputs(sections, p, w, h, fps)

    missing = []
    for sec in sections:
        missing.append(p["audio"] / ("%s.mp3" % sec["id"]))
        if sec["kind"] != "moment":
            missing.append(p["avatar"] / ("%s.mp4" % sec["id"]))
    missing = [m for m in missing if not m.is_file()]
    if missing:
        _fail("Missing inputs:\n  %s\nCreate the voice files and avatar clips first "
              "(or run with --stub for a free test)." % "\n  ".join(str(m) for m in missing))

    p["parts"].mkdir(parents=True, exist_ok=True)
    p["tmp"].mkdir(parents=True, exist_ok=True)
    part_files = []
    total = 0.0
    for i, sec in enumerate(sections, 1):
        target = p["parts"] / ("%02d-%s.mp4" % (i, sec["id"]))
        if sec["kind"] == "moment":
            dur, note = build_moment_part(sec, p, rec, w, h, fps, target)
        else:
            dur, note = build_avatar_part(sec, p, w, h, fps, target)
        total += dur
        part_files.append(target)
        print("%-28s %6.2fs%s" % (lead.label(sec), dur, note))

    concat_copy(part_files, p["final"], p["tmp"] / "concat.txt", "Joining the parts")
    length = probe_duration(p["final"])
    print("[OK] %s %.2fs" % (p["final"], length))


if __name__ == "__main__":
    main(sys.argv[1:])
