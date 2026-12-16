"""Shared test helpers (stdlib only; fixtures are generated with ffmpeg)."""
import json
import random
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
STICKMAN = REPO / "bin" / "stickman"
FIXTURES = Path(__file__).resolve().parent / "fixtures"


def cli(*args):
    """Run bin/stickman; returns CompletedProcess with text stdout/stderr."""
    return subprocess.run([sys.executable, str(STICKMAN), *map(str, args)], capture_output=True, text=True)


def ff(*args):
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r


def make_clip(path, tone=1.5, lead=0.4, tail=0.4, freq=220):
    """wav/mp3 clip: `lead` s silence + sine of `tone` s + `tail` s silence."""
    sil = lambda d: ["-f", "lavfi", "-t", str(d), "-i", "anullsrc=r=24000:cl=mono"]
    ff(*sil(max(lead, 0.001)), "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={tone}:sample_rate=24000", *sil(max(tail, 0.001)),
       "-filter_complex", "[0:a][1:a][2:a]concat=n=3:v=0:a=1[o]", "-map", "[o]", str(path))


def make_frames(dirpath, n, size="64x112"):
    dirpath.mkdir(parents=True, exist_ok=True)
    ff("-f", "lavfi", "-i", f"color=c=0x3070b0:s={size}:r=24", "-frames:v", n, "-start_number", "0", str(dirpath / "f_%04d.png"))


def episode(**over):
    raw = dict(title="Test Ep", cast=dict(ann=dict(name="Ann", preset="teal-hoodie"), bob=dict(name="Bob", preset="olive-bomber-cap")),
               lines=[dict(who="ann", text="[calm] Hello there, Bob."), dict(who="bob", text="Hi Ann, how are you today?")])
    raw.update(over)
    return raw


def write_episode(root, raw):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    (root / "episode.json").write_text(json.dumps(raw), encoding="utf-8")
    return root


def synth_timeline(durs, who, fps=24, lead=0.6, gap=0.35, tail=1.2):
    """Timeline lines (frames) from line durations in seconds."""
    t, lines = round(lead * fps), []
    for i, (d, w) in enumerate(zip(durs, who)):
        n = max(2, round(d * fps))
        lines.append(dict(index=i + 1, who=w, text="x", start=t, end=t + n))
        t += n + round(gap * fps)
    return lines, t - round(gap * fps) + round(tail * fps)


def random_timeline(seed):
    rng = random.Random(seed)
    ncast = rng.randint(1, 3)
    ids = ["a", "b", "c"][:ncast]
    n = rng.randint(2, 12)
    durs = [rng.choice([rng.uniform(1.2, 3), rng.uniform(3, 14)]) for _ in range(n)]
    who = [rng.choice(ids) for _ in range(n)]
    lines, frames = synth_timeline(durs, who)
    xs = {c: round((i - (ncast - 1) / 2) * 1.2, 3) for i, c in enumerate(ids)}
    beats = []
    if rng.random() < 0.5:
        for _ in range(rng.randint(1, 3)):
            li = rng.randint(1, n)
            a = rng.uniform(0, 0.6)
            beats.append(dict(line=li, span=[a, a + rng.uniform(0.2, 0.4)], target=rng.choice(["landmark.left", "landmark.right"]), scale=[0.5, 1.8]))
    return lines, frames, xs, beats


def narrated(**over):
    """Valid v2 episode: narrator + two cast + crowd of 14; lines alternate narrator / ann / narrator / bob."""
    raw = dict(title="Town", narrator=dict(name="Narrator"), world=dict(crowd=dict(count=14)),
               cast=dict(ann=dict(name="Ann", preset="teal-hoodie"), bob=dict(name="Bob", preset="olive-bomber-cap")),
               lines=[dict(who=w, text="Some words here.") for w in ("narrator", "ann", "narrator", "bob")])
    raw.update(over)
    return raw


def build_v2(raw, durs=(3, 4, 3, 5), draft=False):
    """(scene, cfg, tl, warnings) from synthetic timing; no audio needed."""
    import tempfile
    from stickman_shorts import config, plan
    with tempfile.TemporaryDirectory() as td:
        cfg = config.resolve(td, raw)
    lines, frames = synth_timeline(list(durs)[:len(raw["lines"])], [ln["who"] for ln in raw["lines"]])
    tl = dict(fps=24, frames=frames, duration=frames / 24, lines=lines, env={c: [0.0] * frames for c in raw.get("cast", {})})
    warns = []
    return plan.build_scene(cfg, tl, draft, warns), cfg, tl, warns


def record_frames(root, draft=False):
    """segment records (SPEC 11.8) for fabricated frames, as `stickman render` would leave them: every segment complete under its current key"""
    from stickman_shorts import config, plan, segments
    cfg = config.resolve(root)
    tl = json.loads(cfg["paths"]["timeline"].read_text())
    scene = plan.build_scene(cfg, tl, draft)
    keys = segments.keys_of(scene, segments.engine_inputs(cfg))
    for s in segments.of(scene):
        segments.write_record(segments.records_dir(cfg), s, keys[s["id"]], True)


def make_click(path, lead=0.1, dur=0.03, tail=0.3, freq=1000):
    """24 kHz mono wav: `lead` s of silence, a `dur` s tone burst (the audible onset), `tail` s of silence."""
    sil = lambda d: ["-f", "lavfi", "-t", str(d), "-i", "anullsrc=r=24000:cl=mono"]
    ff(*sil(lead), "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={dur}:sample_rate=24000", *sil(tail),
       "-filter_complex", "[0:a][1:a][2:a]concat=n=3:v=0:a=1,volume=0.8[o]", "-map", "[o]", str(path))


def make_tone(path, secs, freq=110, rate=44100, channels=2):
    """music stand-in: a sine of `secs` seconds"""
    ff("-f", "lavfi", "-i", f"sine=frequency={freq}:duration={secs}:sample_rate={rate}", "-af", "volume=7", "-ac", str(channels), str(path))


def read_pcm(path, rate=48000):
    """(samples per channel as array('f') list) of a file decoded to float stereo at `rate`: [left, right]"""
    import array
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "2", "-ar", str(rate), "-f", "f32le", "-"], capture_output=True)
    assert r.returncode == 0, r.stderr
    a = array.array("f")
    a.frombytes(r.stdout)
    return [a[0::2], a[1::2]]


def rms_db(samples, t0, t1, rate=48000):
    """RMS level in dB of samples[t0*rate:t1*rate]"""
    import math
    seg = samples[int(t0 * rate):int(t1 * rate)]
    return 10 * math.log10(sum(x * x for x in seg) / len(seg) + 1e-20)
