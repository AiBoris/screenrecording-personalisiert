"""
The avatar step, without API keys. The two full-screen clips (intro and close)
are rendered by Claude through the HeyGen connector (credits, only after the
user's yes); this script never calls HeyGen. It shows what has to be rendered
and files the finished clips where final_join.py expects them. Free.

  python pipeline/avatar_clip.py <lead>
      list the two clips: the voice slice each is lip-synced to
      (out/<lead>/voice/<section>.mp3 from preview_cut.py), its length, size
      and an estimate of the credits, and whether the clip is missing,
      outdated (the voice changed since) or current.

  python pipeline/avatar_clip.py <lead> <section> <file-or-https-url> [--video-id ID]
      take one finished clip (a local file or HeyGen's download URL), store it
      as out/<lead>/avatar/<section>.mp4 and record in avatar/state.json which
      voice slice it was rendered from.

<section> is intro or close.
"""

import hashlib
import json
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from lead import MAX_SECTION_SECONDS, ROOT, config, load_script, paths  # noqa: E402

# HeyGen list prices in credits per minute at 720p/1080p (11.12.2026).
RATES = {"heygen-avatar-6": 40, "heygen-avatar-6-turbo": 20}
ASPECT_RATIO, RESOLUTION = "16:9", "1080p"


def sha1(path):
    return hashlib.sha1(path.read_bytes()).hexdigest()


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except ValueError:
        sys.exit(f"[ERROR] {path} is not a readable media file")


def load_state(path):
    return json.loads(path.read_text()) if path.exists() else {"sections": {}}


def clips(name):
    return [s for s in load_script(name) if s["kind"] != "moment"]


def voice_slice(name, sid):
    mp3 = paths(name)["base"] / "voice" / f"{sid}.mp3"
    if not mp3.exists():
        sys.exit(f"[ERROR] {mp3.relative_to(ROOT)} missing - run preview_cut.py first")
    return mp3


def status(sid, mp3, avatar_dir, state):
    entry = state["sections"].get(sid, {})
    clip = avatar_dir / f"{sid}.mp4"
    if not (clip.exists() and entry.get("done")):
        return "fehlt"
    return "aktuell" if entry.get("audio_sha1") == sha1(mp3) else "veraltet"


def show(name):
    cfg = config()["avatar"]
    aid = cfg.get("id") or ""
    if not aid or "YOUR_" in aid:
        sys.exit("[ERROR] Set avatar.id in config.json first")
    engine = cfg.get("engine", "heygen-avatar-6")
    rate = RATES.get(engine)
    p = paths(name)
    state = load_state(p["avatar"] / "state.json")
    print(f"Avatar für {name}: Look {aid} ({cfg.get('name', '?')}), Engine {engine}, "
          f"{ASPECT_RATIO}, {RESOLUTION}"
          + (f", Hintergrund {cfg['background']}" if cfg.get("background") else "") + "\n")
    todo = 0.0
    for sec in clips(name):
        sid = sec["id"]
        mp3 = voice_slice(name, sid)
        secs = duration(mp3)
        st = status(sid, mp3, p["avatar"], state)
        line = (f"  {sid:6s} {st:9s} {secs:5.1f}s  {mp3.relative_to(ROOT)}  "
                f"{mp3.stat().st_size} Bytes  Titel {name}-{sid}")
        if secs > MAX_SECTION_SECONDS:
            line += f"  <-- über HeyGens {MAX_SECTION_SECONDS:.0f}-s-Grenze"
        if st != "aktuell":
            todo += secs
        print(line)
    if todo:
        cost = (f"ca. {todo / 60 * rate:.0f} Credits bei {rate} Credits/min"
                if rate else "Credit-Satz für diese Engine nicht hinterlegt")
        print(f"\nNoch zu rendern: {todo:.0f}s HeyGen-Video ({cost}) - vorher fragen. "
              "Nichts gerendert.")
    else:
        print("\nBeide Clips aktuell.")


def take(name, sid, source, video_id):
    if sid not in [s["id"] for s in clips(name)]:
        sys.exit("[ERROR] section must be intro or close")
    p = paths(name)
    mp3 = voice_slice(name, sid)
    p["avatar"].mkdir(parents=True, exist_ok=True)
    clip = p["avatar"] / f"{sid}.mp4"
    tmp = clip.with_suffix(".part")
    if source.startswith("https://"):
        req = urllib.request.Request(source, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=600) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f)
    elif source.startswith("http://"):
        sys.exit("[ERROR] only https URLs are downloaded")
    else:
        src = Path(source).expanduser()
        if not src.is_file():
            sys.exit(f"[ERROR] {source} not found")
        shutil.copyfile(src, tmp)
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                            "-show_entries", "stream=width,height", "-of", "csv=p=0",
                            str(tmp)], capture_output=True, text=True).stdout.strip()
    if not probe:
        tmp.unlink()
        sys.exit("[ERROR] that is not a video - the URL may have expired")
    tmp.replace(clip)
    clip_len, voice_len = duration(clip), duration(mp3)
    state_path = p["avatar"] / "state.json"
    state = load_state(state_path)
    state["sections"][sid] = {"audio_sha1": sha1(mp3), "video_id": video_id,
                              "engine": config()["avatar"].get("engine"), "done": True}
    state_path.write_text(json.dumps(state, indent=2))
    note = ""
    if abs(clip_len - voice_len) > 1.0:
        note = (f"  <-- Clip {clip_len:.1f}s, Stimme {voice_len:.1f}s: "
                "passt nicht zusammen, prüfen")
    print(f"[OK] {sid}: {clip.relative_to(ROOT)}  {probe.replace(',', 'x')}, "
          f"{clip_len:.1f}s{note}")


def main():
    video_id = None
    argv = sys.argv[1:]
    if "--video-id" in argv:
        i = argv.index("--video-id")
        video_id = argv[i + 1]
        del argv[i:i + 2]
    if len(argv) == 1:
        show(argv[0])
    elif len(argv) == 3:
        take(*argv, video_id)
    else:
        sys.exit("usage: python pipeline/avatar_clip.py <lead> "
                 "[<section> <file-or-https-url> [--video-id ID]]")


if __name__ == "__main__":
    main()
