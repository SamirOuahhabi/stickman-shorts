"""Clips -> dialogue.wav + timeline.json; ambience; final audio mix filters."""
import array
import hashlib
import json
import math
import random
import re
import subprocess
import wave
from pathlib import Path

from .config import STYLE_DEFAULTS, CliError, NARRATOR, q

SR = 24000
TRIM = ("silenceremove=start_periods=1:start_threshold=-45dB,areverse,"
        "silenceremove=start_periods=1:start_threshold=-45dB,areverse")
AUDIO_EXTS = (".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac")
ALIGN_SLACK = 0.1  # seconds an aligned word may end after the clip file does (aligners round)


def strip_directions(text):
    return re.sub(r"\s+", " ", re.sub(r"\[[^\]]*\]", "", text)).strip()


def voice_of(cfg, who):
    """Voice dict of a cast member or the narrator ({} when none is set)."""
    if who == NARRATOR:
        return (cfg["narrator"] or {}).get("voice") or {}
    return next(c["voice"] for c in cfg["cast"] if c["id"] == who) or {}


def line_sha(cfg, ln):
    voice = voice_of(cfg, ln["who"])
    return hashlib.sha1((ln["text"] + voice.get("voice_id", "")).encode("utf-8")).hexdigest()


def load_manifest(cfg):
    p = cfg["paths"]["manifest"]
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def line_audio(cfg, ln):
    """Path of the clip for a line (explicit `audio`, else audio/NN.<any known ext>), or None."""
    if ln["audio"]:
        p = Path(ln["audio"])
        p = p if p.is_absolute() else cfg["root"] / p
        return p if p.exists() else None
    for ext in AUDIO_EXTS:
        p = cfg["paths"]["audio"] / f"{ln['index']:02d}{ext}"
        if p.exists():
            return p
    return None


def line_status(cfg):
    """[(line, status)] with status ok / missing / stale."""
    man, out = load_manifest(cfg), []
    for ln in cfg["lines"]:
        if line_audio(cfg, ln) is None:
            st = "missing"
        elif man.get(f"{ln['index']:02d}", {}).get("sha", line_sha(cfg, ln)) != line_sha(cfg, ln):
            st = "stale"
        else:
            st = "ok"
        out.append((ln, st))
    return out


def require_audio(cfg):
    missing = [str(ln["index"]) for ln, st in line_status(cfg) if st == "missing"]
    if missing:
        raise CliError(f"missing audio for lines {', '.join(missing)} -> run: stickman lines {q(str(cfg['root']))} --changed"
                       f"  (then: stickman fetch {q(str(cfg['root']))} N=<url-or-path> ...)")


def _run(cmd):
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode:
        tail = "\n".join(r.stderr.decode(errors="replace").splitlines()[-20:])
        raise CliError(f"{cmd[0]} failed:\n{tail}", 1)
    return r.stdout


def decode(path):
    raw = _run(["ffmpeg", "-v", "error", "-i", str(path), "-af", TRIM, "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"])
    pcm = array.array("h")
    pcm.frombytes(raw)
    if not pcm:
        raise CliError(f"{path}: clip is silent or empty -> re-generate it, then: stickman fetch <dir> N=<new clip>")
    return pcm


def gained(pcm, db):
    """`pcm` scaled by `db` decibels, rounded and clipped to 16 bit (lines[].gain)"""
    k = 10 ** (db / 20)
    return array.array("h", (max(-32768, min(32767, round(s * k))) for s in pcm))


def aligned_words(path, alignment, t0, dur, where):
    """lines[].alignment ({w, s, e} seconds relative to the clip file) -> [{w, s, e}] in seconds on the timeline (SPEC 12.2). prep trims leading
    silence, so the offset it removed is measured (clip decoded with and without the first silenceremove) and subtracted. `t0`: where the trimmed
    clip starts on the timeline, `dur`: its length. A word past the end of the clip file is an error."""
    base = ["ffmpeg", "-v", "error", "-i", str(path)]
    tail = ["-ac", "1", "-ar", str(SR), "-f", "s16le", "-"]
    full = len(_run(base + tail)) / 2 / SR
    lead = max(0.0, full - len(_run(base + ["-af", TRIM.split(",")[0]] + tail)) / 2 / SR)
    for j, a in enumerate(alignment):
        if a["e"] > full + ALIGN_SLACK:
            raise CliError(f"{where}.alignment[{j}].e: word ends at {a['e']} s but the clip is {full:.2f} s long -> fix the alignment (times are seconds from the start of the clip file)")
    cut = lambda x: round(t0 + min(max(0.0, x - lead), dur), 4)
    return [dict(w=a["w"], s=cut(a["s"]), e=cut(a["e"])) for a in alignment]


def smooth(xs, a_attack=0.6, a_release=0.3):
    out, y = [], 0.0
    for x in xs:
        y += (a_attack if x > y else a_release) * (x - y)
        out.append(y)
    return out


def prep(cfg):
    """Build dialogue.wav and timeline.json; returns the timeline dict."""
    require_audio(cfg)
    a, fps = cfg["audio"], cfg["fps"]
    spf = SR // fps
    track = array.array("h", [0] * int(a["lead"] * SR))
    lines, rms_per_line = [], []
    for ln in cfg["lines"]:
        pcm = decode(line_audio(cfg, ln))
        start = len(track)
        track.extend(gained(pcm, ln["gain"]) if ln.get("gain") else pcm)  # the speech envelope below is measured before the gain
        rms = [math.sqrt(sum(s * s for s in pcm[i:i + spf]) / spf) for i in range(0, len(pcm), spf)]
        peak = sorted(rms)[int(len(rms) * 0.95)] or 1.0
        rms_per_line.append([round(min(1.0, r / peak), 3) for r in rms])
        words = aligned_words(line_audio(cfg, ln), ln["alignment"], start / SR, len(pcm) / SR, f"lines[{ln['index'] - 1}]") if ln.get("alignment") else None
        lines.append(dict(index=ln["index"], who=ln["who"], text=strip_directions(ln["text"]),
                          start=start // spf, end=(start + len(pcm)) // spf, **({"display": ln["display"]} if ln.get("display") else {}),
                          **({"words": words} if words else {})))
        gap = a["gap"] if ln["gap_after"] is None else ln["gap_after"]
        track.extend([0] * int(gap * SR))
    # the last line gets `tail` instead of a gap
    last_gap = a["gap"] if cfg["lines"][-1]["gap_after"] is None else cfg["lines"][-1]["gap_after"]
    track.extend([0] * max(0, int((a["tail"] - last_gap) * SR)))
    total = len(track) // spf
    env = {}
    for c in cfg["cast"]:
        e = [0.0] * total
        for ln, r in zip(lines, rms_per_line):
            if ln["who"] == c["id"]:
                for i, v in enumerate(r):
                    if ln["start"] + i < total:
                        e[ln["start"] + i] = v
        env[c["id"]] = [round(v, 3) for v in smooth(e)]
    assert all(0 <= ln["start"] < ln["end"] <= total for ln in lines)
    cfg["paths"]["build"].mkdir(parents=True, exist_ok=True)
    with wave.open(str(cfg["paths"]["wav"]), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(track.tobytes())
    tl = dict(fps=fps, frames=total, duration=round(total / fps, 2), lines=lines, env=env)
    cfg["paths"]["timeline"].write_text(json.dumps(tl), encoding="utf-8")
    return tl


def chirps_wav(path, seconds, seed):
    """Sparse synthetic bird chirps (2.5 -> 4 kHz sine sweeps, 80 ms, every 3-7 s) as a mono 24 kHz wav."""
    rng = random.Random(seed)
    buf = array.array("h", [0] * int(seconds * SR))
    t = rng.uniform(1, 3)
    n = int(0.08 * SR)
    while int((t + 0.1) * SR) < len(buf):
        base, ph = int(t * SR), 0.0
        for i in range(n):
            ph += 2 * math.pi * (2500 + 1500 * i / n) / SR
            buf[base + i] = int(30000 * math.sin(math.pi * i / n) * math.sin(ph))
        t += rng.uniform(3, 7)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(buf.tobytes())


def loudnorm_extra(m):
    """Second-pass loudnorm options from a first-pass measurement (None = first pass, measure only)."""
    if m is None:
        return ":print_format=json"
    return (f":measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}"
            f":measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")


def limiter(m, true_peak):
    """The peak limiter after the second loudnorm pass, whose linear mode does not limit peaks (a loud effect went 1.4 dB over); nothing on the first pass.
    `makeup_db` is what the limiter takes off this mix, measured by measure_loudness: 0 for an ordinary mix."""
    if m is None:
        return ""
    # shortcut: a sample-peak limiter 1.6 dB under the true-peak limit (inter-sample and AAC overshoot measured 1.1 dB); use a true-peak limiter if a file still exceeds it
    return f"volume={m.get('makeup_db', 0)}dB,alimiter=limit={10 ** ((true_peak - 1.6) / 20):.4f}:level=false:attack=1:release=50,"


def measure_loudness(cfg, duration):
    """The values the final mix needs: a first loudnorm pass over the mix (single-pass loudnorm misses -14 by ~1 LU), then the loudness the limited mix
    really has, as `makeup_db`, the gain that brings it back to the target (0 to 3 dB)."""
    m = loudness_pass(*mix_args(cfg, duration, base=0))
    ins, chains = mix_args(cfg, duration, base=0, measured=m)
    got = loudness_pass(ins, [*chains, "[aout]loudnorm=print_format=json[chk]"], "[chk]")
    return dict(m, makeup_db=round(min(max(cfg["audio"]["lufs"] - float(got["input_i"]), 0), 3), 2))


def loudness_pass(ins, chains, label="[aout]"):
    """run a mix graph that ends in a measuring loudnorm -> the values it prints"""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", *ins, "-filter_complex", ";".join(chains), "-map", label, "-f", "null", "-"],
                       capture_output=True, text=True)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr, re.S)
    if r.returncode or not m:
        raise CliError("loudness measurement failed:\n" + "\n".join(r.stderr.splitlines()[-20:]), 1)
    return json.loads(m.group(0))


def mix_args(cfg, duration, base, measured=None):
    """(input args, filter_complex chains) producing [aout]; the first audio input is ffmpeg input number `base`."""
    a, sty = cfg["audio"], (cfg.get("style") or STYLE_DEFAULTS)["audio"]
    ins, chains, mix = stems_args(cfg, duration, base)
    chains.append("".join(mix) + f"amix=inputs={len(mix)}:normalize=0:duration=longest,"
                  f"loudnorm=I={a['lufs']}:TP={sty['true_peak']}:LRA=11{loudnorm_extra(measured)},aformat=channel_layouts=stereo:sample_rates=48000,"
                  f"{limiter(measured, sty['true_peak'])}"
                  f"atrim=duration={duration:.3f}[aout]")
    return ins, chains


def stems_args(cfg, duration, base):
    """(input args, filter chains, stem labels) of the mix before amix and loudnorm. The first label is the dialogue, the rest are everything else
    (ambience, music, sfx, beds); `mix_args` joins them, the audio report (soundtrack.report) measures them apart."""
    a, sty = cfg["audio"], (cfg.get("style") or STYLE_DEFAULTS)["audio"]
    legacy = a["music"] if isinstance(a["music"], str) else None  # one file for the whole video; a list is the cue form (soundtrack.py)
    ins = ["-i", str(cfg["paths"]["wav"])]
    chains, mix = [], []
    d_label = "[dlg]"
    chains.append(f"[{base}:a]anull[dlg]")
    mix.append(d_label)
    n = base + 1
    if a["ambience"] == "park":
        chirp = cfg["paths"]["build"] / "chirps.wav"
        chirps_wav(chirp, duration, cfg["seed"])
        ins += ["-f", "lavfi", "-t", f"{duration:.3f}", "-i", "anoisesrc=color=pink:sample_rate=24000:amplitude=1:seed=%d" % cfg["seed"],
                "-i", str(chirp)]
        chains.append(f"[{n}:a]highpass=f=200,lowpass=f=2500,volume={a['ambience_db']}dB[amb]")
        chains.append(f"[{n + 1}:a]volume={a['ambience_db'] + 6}dB[brd]")
        mix += ["[amb]", "[brd]"]
        n += 2
    elif a["ambience"] == "street":
        ins += ["-f", "lavfi", "-t", f"{duration:.3f}", "-i", "anoisesrc=color=brown:sample_rate=24000:amplitude=1:seed=%d" % cfg["seed"]]
        chains.append(f"[{n}:a]lowpass=f=800,tremolo=f=0.25:d=0.4,volume={a['ambience_db']}dB[amb]")
        mix.append("[amb]")
        n += 1
    from . import soundtrack  # imports this module
    if legacy:
        mp = Path(legacy)
        mp = mp if mp.is_absolute() else cfg["root"] / mp
        if not mp.exists():
            raise CliError(f"audio.music: {mp} not found -> run: stickman set {q(str(cfg['root']))} audio.music=null")
        ins += ["-stream_loop", "-1", "-i", str(mp)]
        m = f"[{n}:a]atrim=duration={duration:.3f},volume={a['music_db']}dB,afade=t=out:st={max(0, duration - 1.5):.3f}:d=1.5"
        if a["duck"]:  # a computed gain envelope (SPEC 12.1), not a compressor: the mix is bit-reproducible
            tl, env = soundtrack.load_timeline(cfg), cfg["paths"]["build"] / "duck_music.wav"
            env.parent.mkdir(parents=True, exist_ok=True)
            soundtrack.f32_wav(env, soundtrack.duck_envelope([(ln["start"] / tl["fps"], ln["end"] / tl["fps"]) for ln in tl["lines"]], duration,
                                                             sty["duck_depth"], sty["duck_attack"], sty["duck_release"]), soundtrack.ENV_RATE)
            ins += ["-i", str(env)]
            chains.append(m + f",aresample={soundtrack.RATE},{soundtrack.stereo(soundtrack.probe(mp)[1])}[mus0]")
            chains.append(f"[{n + 1}:a]aresample={soundtrack.RATE},pan=stereo|c0=c0|c1=c0[env]")
            chains.append("[mus0][env]amultiply[mus]")
            n += 1
        else:
            chains.append(m + "[mus]")
        mix.append("[mus]")
        n += 1
    if soundtrack.in_use(cfg):
        mix = soundtrack.add_cues(cfg, duration, ins, chains, mix, n)
    return ins, chains, mix
