"""Audio timeline (SPEC 12): music cues, sfx and beds as ffmpeg filter chains, and build/audio_report.json (measurements of the mix)."""
import array
import json
import math
import os
import re
import struct
import subprocess
import sys
from operator import mul

from . import audio
from .config import STYLE_DEFAULTS, CliError, parse_cue, q, segment_ranges

RATE = 48000  # every cue stem is stereo float at this rate before the mix
ENV_RATE = 1000  # duck envelopes are control signals at this rate (upsampled by ffmpeg)
METER_RATE = 16000  # the report measures stems at this rate (stereo float, read window by window)


def in_use(cfg):
    """does the episode use the timeline fields (music cues, sfx, beds)? Otherwise the mix graph is the single-file one, unchanged."""
    a = cfg["audio"]
    return bool((isinstance(a["music"], list) and a["music"]) or a["sfx"] or a["beds"])


def style(cfg):
    return (cfg.get("style") or STYLE_DEFAULTS)["audio"]


def probe(path):
    """(duration s, channels) of an audio file"""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=channels:format=duration", "-of", "json", str(path)],
                       capture_output=True, text=True)
    try:
        d = json.loads(r.stdout)
        return float(d["format"]["duration"]), int(d["streams"][0]["channels"])
    except (ValueError, KeyError, IndexError):
        raise CliError(f"{path}: ffprobe cannot read an audio stream from it -> use a wav, mp3, m4a, ogg or flac file")


def load_timeline(cfg):
    try:
        return json.loads(cfg["paths"]["timeline"].read_text(encoding="utf-8"))
    except OSError:
        raise CliError(f"{cfg['paths']['timeline']} not found: ducking and cues need the timeline -> run: stickman prep {q(str(cfg['root']))}")


def resolve_cues(cfg, tl, duration):
    """The cue lists with times resolved on the timeline: {music, sfx, beds}, each entry a dict with source ("audio.sfx[1]"), file, path, start and end
    (seconds, on the video frame grid), frame numbers and the fields with their defaults. Raises CliError for what only the timeline can show
    (a cue after the end, until before at, fades longer than the cue, offset past the end of the file)."""
    a, fps = cfg["audio"], tl["fps"]
    pre = (cfg.get("style") or STYLE_DEFAULTS)["shots"]["preroll"]

    def when(v, src):
        try:
            return max(parse_cue(v, tl["lines"], fps, pre), 0) / fps
        except (ValueError, TypeError, IndexError) as e:
            raise CliError(f"{src}: bad cue {v!r}: {e}")

    def base(kind, i, c, src, at, end):
        if at >= duration:
            raise CliError(f"{src}.at: starts at {at:.2f} s, after the end of the video ({duration:.2f} s) -> use an earlier cue")
        if end <= at:
            raise CliError(f"{src}.until: ends at {end:.2f} s, not after its start ({at:.2f} s) -> use a later cue")
        e = dict(kind=kind, index=i, source=src, file=c.get("file"), start=at, end=min(end, duration))
        e["path"] = cfg["root"] / c["file"] if c.get("file") else None
        return e

    def fades(e, c, src):
        e["fade_in"], e["fade_out"] = c.get("fade_in", 0), c.get("fade_out", 0)
        if e["fade_in"] + e["fade_out"] > e["end"] - e["start"] + 1e-9:
            raise CliError(f"{src}: fade_in + fade_out ({e['fade_in'] + e['fade_out']} s) is longer than the cue ({e['end'] - e['start']:.2f} s) -> shorten the fades")

    out = dict(music=[], sfx=[], beds=[])
    for i, c in enumerate(a["music"] if isinstance(a["music"], list) else []):
        src = f"audio.music[{i}]"
        at = when(c["at"], f"{src}.at")
        flen, ch = probe(cfg["root"] / c["file"])
        off = c.get("offset", 0)
        if off >= flen:
            raise CliError(f"{src}.offset: {off} s is past the end of {c['file']} ({flen:.2f} s) -> use a smaller offset")
        loop = c.get("loop", False)
        end = when(c["until"], f"{src}.until") if "until" in c else duration
        if not loop:
            end = min(end, at + flen - off)  # the file ends: the rest of the cue is silent
        e = base("music", i, c, src, at, end)
        e.update(offset=off, loop=loop, channels=ch, file_len=flen, gain=c.get("gain", a["music_db"]), duck=c.get("duck", style(cfg)["duck_depth"] if a["duck"] else 0))
        fades(e, c, src)
        out["music"].append(e)
    for i, c in enumerate(a["sfx"]):
        src = f"audio.sfx[{i}]"
        at = when(c["at"], f"{src}.at")
        flen, ch = probe(cfg["root"] / c["file"])
        off = c.get("offset", 0)
        if off >= flen:
            raise CliError(f"{src}.offset: {off} s is past the end of {c['file']} ({flen:.2f} s) -> use a smaller offset")
        e = base("sfx", i, c, src, at, at + flen - off)  # end: the file's length after the offset (before the onset trim)
        e.update(offset=off, channels=ch, gain=c.get("gain", 0), pan=c.get("pan", 0))
        out["sfx"].append(e)
    for i, c in enumerate(a["beds"]):
        src = f"audio.beds[{i}]"
        if "segment" in c:
            seg = next((s for s in segment_ranges(cfg["segments"], tl["lines"], fps, tl["frames"], pre) if s[0] == c["segment"]), None)
            at, end = seg[1] / fps, (seg[2] + 1) / fps
        else:
            at = when(c["at"], f"{src}.at") if "at" in c else 0.0
            end = when(c["until"], f"{src}.until") if "until" in c else duration
        e = base("bed", i, c, src, at, end)
        e.update(ambience=c.get("ambience"), gain=c.get("gain", a["ambience_db"]), loop=True)
        if c.get("file"):
            e["file_len"], e["channels"] = probe(e["path"])
        fades(e, c, src)
        out["beds"].append(e)
    for k in out.values():
        for e in k:
            e.update(start_frame=round(e["start"] * fps), end_frame=round(e["end"] * fps))
    return out


def check(cfg, tl=None):
    """CliError for a cue that cannot work, before anything is rendered (ffprobe only). Without a timeline: offsets past the end of a file.
    With one: everything resolve_cues checks (a cue past the end, until before at, fades longer than the cue)."""
    if tl:
        resolve_cues(cfg, tl, tl["frames"] / tl["fps"])
        return
    for key in ("music", "sfx"):
        for i, c in enumerate(cfg["audio"][key] if isinstance(cfg["audio"][key], list) else []):
            flen = probe(cfg["root"] / c["file"])[0]
            if c.get("offset", 0) >= flen:
                raise CliError(f"audio.{key}[{i}].offset: {c['offset']} s is past the end of {c['file']} ({flen:.2f} s) -> use a smaller offset")


def f32_wav(path, samples, rate):
    """mono 32-bit float wav (the stdlib wave module cannot write float)"""
    if sys.byteorder == "big":
        samples = array.array("f", samples)
        samples.byteswap()
    data = samples.tobytes()
    path.write_bytes(b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 3, 1, rate, rate * 4, 4, 32)
                     + b"data" + struct.pack("<I", len(data)) + data)


def duck_gain(t, t0, t1, g, attack, release):
    """music gain (linear) at time t for a line spoken from t0 to t1: ramps to g over `attack` s ending at t0, holds, returns over `release` s after t1"""
    if t < t0 - attack or t > t1 + release:
        return 1.0
    if t < t0:
        return 1 - (1 - g) * (t - (t0 - attack)) / attack
    return g if t <= t1 else g + (1 - g) * (t - t1) / release


def duck_envelope(windows, length, depth_db, attack, release):
    """samples (ENV_RATE) of the music gain for a cue `length` s long: -depth_db under every dialogue window (t0, t1) in cue time, 1.0 elsewhere,
    the lowest value where windows overlap. Exact and repeatable, unlike a compressor: the depth is the parameter."""
    g = 10 ** (-depth_db / 20)
    n = int(math.ceil((length + 1) * ENV_RATE))
    env = array.array("f", [1.0]) * n
    for t0, t1 in windows:
        for i in range(max(0, int((t0 - attack) * ENV_RATE) - 1), min(n, int((t1 + release) * ENV_RATE) + 2)):
            env[i] = min(env[i], duck_gain(i / ENV_RATE, t0, t1, g, attack, release))
    return env


def stereo(ch):
    return "pan=stereo|c0=c0|c1=c0" if ch == 1 else "aformat=channel_layouts=stereo"


def add_cues(cfg, duration, ins, chains, mix, n):
    """Append the inputs and chains of the music cues, sfx and beds to a mix graph; `mix` holds the stems so far (dialogue, ambience: mono), `n` the next
    input number. Returns the new stem list: every stem stereo at 48 kHz, none ending before the video does (amix would rescale the others)."""
    tl, a, sty = load_timeline(cfg), cfg["audio"], style(cfg)
    cues = resolve_cues(cfg, tl, duration)
    fps = tl["fps"]
    pad = f"apad=whole_dur={duration:.3f}"
    out = []
    for i, label in enumerate(mix):  # the single-file stems are mono: centre them at the same level
        chains.append(f"{label}pan=stereo|c0=c0|c1=c0,aresample={RATE}[st{i}]")
        out.append(f"[st{i}]")
    build = cfg["paths"]["build"]
    build.mkdir(parents=True, exist_ok=True)
    nin = [n]

    def add_in(*args):
        ins.extend(args)
        nin[0] += 1
        return nin[0] - 1

    def fade(e, chain):
        """the cue's fades (seconds), applied to the filter text of a stem that is already cut to the cue length"""
        L = e["end"] - e["start"]
        if e.get("fade_in"):
            chain += f",afade=t=in:st=0:d={e['fade_in']}"
        if e.get("fade_out"):
            chain += f",afade=t=out:st={L - e['fade_out']:.6f}:d={e['fade_out']}"
        return chain

    def place(tag, e, chain, env=None):
        label = f"[{tag}]"
        if env is not None:
            chains.append(chain + f"[{tag}m]")
            chains.append(f"[{tag}m][{env}]amultiply,{delay(e)}[{tag}]")
        else:
            chains.append(chain + f",{delay(e)}[{tag}]")
        out.append(label)

    def delay(e):
        d = round(e["start"] * RATE)
        return (f"adelay={d}S|{d}S," if d else "") + pad

    for e in cues["music"]:
        k = add_in("-i", str(e["path"]))
        L = e["end"] - e["start"]
        chain = f"[{k}:a]aresample={RATE},atrim=start={e['offset']:.6f},asetpts=PTS-STARTPTS"
        if e["loop"]:
            chain += f",aloop=loop=-1:size={int(math.ceil((e['file_len'] - e['offset']) * RATE)) + 4800}"  # +0.1 s: aloop stops at the end of the input anyway
        chain = fade(e, chain + f",atrim=duration={L:.6f},{stereo(e['channels'])}") + f",volume={e['gain']}dB"
        env = None
        if e["duck"] > 0:
            wins = [(ln["start"] / fps - e["start"], ln["end"] / fps - e["start"]) for ln in tl["lines"]]
            f32_wav(build / f"duck_{e['index']}.wav", duck_envelope(wins, L, e["duck"], sty["duck_attack"], sty["duck_release"]), ENV_RATE)
            ek = add_in("-i", str(build / f"duck_{e['index']}.wav"))
            chains.append(f"[{ek}:a]aresample={RATE},pan=stereo|c0=c0|c1=c0[mce{e['index']}]")
            env = f"mce{e['index']}"
        place(f"mc{e['index']}", e, chain, env)
    for e in cues["sfx"]:
        k = add_in("-i", str(e["path"]))
        chain = f"[{k}:a]aresample={RATE},atrim=start={e['offset']:.6f},asetpts=PTS-STARTPTS"
        if sty["onset_threshold"] is not None:  # the audible onset, not the file's first sample, lands on the cue
            chain += f",silenceremove=start_periods=1:start_threshold={sty['onset_threshold']}dB"
        theta = (e["pan"] + 1) * math.pi / 4  # equal power, 0 dB at the centre
        gl, gr = math.sqrt(2) * math.cos(theta), math.sqrt(2) * math.sin(theta)
        chain += f",aformat=channel_layouts=mono,volume={e['gain']}dB,pan=stereo|c0={gl:.6f}*c0|c1={gr:.6f}*c0"
        place(f"sf{e['index']}", e, chain)
    for e in cues["beds"]:
        L = e["end"] - e["start"]
        tag = f"bd{e['index']}"
        if e["path"]:
            k = add_in("-i", str(e["path"]))
            chain = (f"[{k}:a]aresample={RATE},aloop=loop=-1:size={int(math.ceil(e['file_len'] * RATE)) + 4800},atrim=duration={L:.6f},"
                     f"{stereo(e['channels'])}")
        else:
            seed = cfg["seed"]
            if e["ambience"] == "park":
                chirp = build / f"chirps_bed{e['index']}.wav"
                audio.chirps_wav(chirp, L, seed)
                k = add_in("-f", "lavfi", "-t", f"{L:.3f}", "-i", f"anoisesrc=color=pink:sample_rate=24000:amplitude=1:seed={seed}")
                k2 = add_in("-i", str(chirp))
                chains.append(f"[{k}:a]highpass=f=200,lowpass=f=2500,volume={e['gain']}dB[{tag}a]")
                chains.append(f"[{k2}:a]volume={e['gain'] + 6}dB[{tag}b]")
                chain = f"[{tag}a][{tag}b]amix=inputs=2:normalize=0:duration=longest,atrim=duration={L:.6f},pan=stereo|c0=c0|c1=c0,aresample={RATE}"
            else:
                k = add_in("-f", "lavfi", "-t", f"{L:.3f}", "-i", f"anoisesrc=color=brown:sample_rate=24000:amplitude=1:seed={seed}")
                chain = (f"[{k}:a]lowpass=f=800,tremolo=f=0.25:d=0.4,volume={e['gain']}dB,atrim=duration={L:.6f},"
                         f"pan=stereo|c0=c0|c1=c0,aresample={RATE}")
        place(tag, e, fade(e, chain) + (f",volume={e['gain']}dB" if e["path"] else ""))  # the built-in beds carry the gain in their own chains
    return out


# ---------------------------------------------------------------- audio_report.json

def _run(cmd, what):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise CliError(f"audio report ({what}) failed:\n" + "\n".join(r.stderr.splitlines()[-20:]), 1)
    return r.stderr


def measure_file(path):
    """(integrated LUFS, true peak dBTP, longest run of digital silence {start_s, end_s, seconds} or None) of an audio file"""
    err = _run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128=peak=true:framelog=quiet,silencedetect=n=0.00002:d=0.01",
                "-f", "null", "-"], "loudness")
    num = lambda pat: (lambda m: None if not m or m.group(1) == "-inf" else float(m.group(1)))(re.search(pat, err))
    lufs = num(r"Integrated loudness:\s+I:\s+(-?[\d.]+|-inf) LUFS")
    peak = num(r"True peak:\s+Peak:\s+(-?[\d.]+|-inf) dBFS")
    runs, start = [], None
    for m in re.finditer(r"silence_start: (-?[\d.e+-]+)|silence_end: ([\d.e+-]+) \| silence_duration: ([\d.e+-]+)", err):
        if m.group(1) is not None:
            start = max(float(m.group(1)), 0.0)
        else:
            runs.append((float(m.group(2)) - float(m.group(3)), float(m.group(2))))
            start = None
    if start is not None:  # silent to the end of the file
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)], capture_output=True, text=True)
        runs.append((start, float(r.stdout.strip())))
    best = max(runs, key=lambda r: r[1] - r[0], default=None)
    return lufs, peak, (dict(start_s=round(best[0], 3), end_s=round(best[1], 3), seconds=round(best[1] - best[0], 3)) if best else None)


def window_db(path, t0, t1):
    """10 log10 of the mean total power (left plus right) of a stereo float file at METER_RATE between t0 and t1 seconds; None when silent or empty"""
    a = array.array("f")
    i0, i1 = round(t0 * METER_RATE), round(t1 * METER_RATE)
    with open(path, "rb") as f:
        f.seek(i0 * 8)
        a.fromfile(f, min(max(i1 - i0, 0) * 2, (path.stat().st_size - i0 * 8) // 4))
    if not len(a):
        return None
    p = sum(map(mul, a, a)) / (len(a) // 2)
    return round(10 * math.log10(p), 2) if p > 0 else None


def render_mix(cfg, duration, measured, path):
    """the final mix (second loudnorm pass with `measured`, as mux muxes it) as a 48 kHz stereo wav"""
    ains, chains = audio.mix_args(cfg, duration, base=0, measured=measured)
    _run(["ffmpeg", "-hide_banner", "-nostats", "-y", *ains, "-filter_complex", ";".join(chains), "-map", "[aout]", "-c:a", "pcm_s16le",
          "-t", f"{duration:.3f}", str(path)], "mix")
    return path


def report(cfg, tl, duration, measured):
    """measurements of the mix as a dict (SPEC 12.3): mix level, every cue's time, per line the masking measure"""
    fps, a, build = tl["fps"], cfg["audio"], cfg["paths"]["build"]
    mixwav, dlg_raw, oth_raw = build / "report_mix.wav", build / "report_dialogue.raw", build / "report_others.raw"
    try:
        render_mix(cfg, duration, measured, mixwav)
        lufs, peak, silence = measure_file(mixwav)
        sins, schains, stems = audio.stems_args(cfg, duration, 0)
        meter = f"aresample={METER_RATE},aformat=sample_fmts=flt:channel_layouts=stereo"
        schains.append(f"{stems[0]}{meter}[dm]")
        maps = ["-map", "[dm]", "-f", "f32le", str(dlg_raw)]
        if len(stems) > 1:
            schains.append("".join(stems[1:]) + (f"amix=inputs={len(stems) - 1}:normalize=0:duration=longest," if len(stems) > 2 else "anull,") + f"atrim=duration={duration:.3f},{meter}[om]")
            maps += ["-map", "[om]", "-f", "f32le", str(oth_raw)]
        _run(["ffmpeg", "-hide_banner", "-nostats", "-y", *sins, "-filter_complex", ";".join(schains), *maps], "stems")
        lines = []
        for ln in tl["lines"]:
            t0, t1 = ln["start"] / fps, ln["end"] / fps
            d = window_db(dlg_raw, t0, t1)
            o = window_db(oth_raw, t0, t1) if len(stems) > 1 else None
            lines.append(dict(index=ln["index"], id=cfg["lines"][ln["index"] - 1]["id"], who=ln["who"], start_s=round(t0, 3), end_s=round(t1, 3),
                              dialogue_db=d, others_db=o, masking_db=None if d is None or o is None else round(d - o, 2)))
    finally:
        for p in (mixwav, dlg_raw, oth_raw):
            p.unlink(missing_ok=True)
    whole = dict(start=0.0, end=duration, start_frame=0, end_frame=tl["frames"])  # the single-file music and the ambience run the whole video
    cues = [dict(whole, kind="music", source="audio.music", file=a["music"])] if isinstance(a["music"], str) and a["music"] else []
    cues += [dict(whole, kind="bed", source="audio.ambience", file=f"ambience:{a['ambience']}")] if a["ambience"] != "none" else []
    res = resolve_cues(cfg, tl, duration) if in_use(cfg) else dict(music=[], sfx=[], beds=[])
    cues += [dict(e, file=e["file"] or f"ambience:{e['ambience']}") for e in res["music"] + res["sfx"] + res["beds"]]
    return dict(fps=fps, duration_s=round(duration, 3),
                mix=dict(integrated_lufs=lufs, true_peak_dbtp=peak, longest_digital_silence=silence),
                cues=[dict(kind=c["kind"], source=c["source"], file=c["file"], start_s=round(c["start"], 3), end_s=round(c["end"], 3),
                           start_frame=c["start_frame"], end_frame=c["end_frame"]) for c in cues],
                lines=lines)


def write_report(cfg, tl, duration, measured):
    p = cfg["paths"]["build"] / "audio_report.json"
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(report(cfg, tl, duration, measured), indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, p)  # never a half-written report
    return p
