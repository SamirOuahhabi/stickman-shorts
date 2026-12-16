"""ffmpeg helpers: contact sheet, motion strip, mux/grade, thumbnail."""
import hashlib
import json
import subprocess

from . import audio, captions, segments, soundtrack
from .config import STYLE_DEFAULTS, CliError, parse_cue, preset_file, q


def ffmpeg(args, cwd=None):
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", *args], capture_output=True, cwd=cwd)
    if r.returncode:
        tail = "\n".join(r.stderr.decode(errors="replace").splitlines()[-20:])
        raise CliError(f"ffmpeg failed:\n{tail}\n-> check the input files, then re-run the command (or run: stickman doctor)", 1)


def scene_sha(cfg):
    return hashlib.sha1(cfg["paths"]["scene"].read_bytes()).hexdigest()


def marker_path(cfg):
    return cfg["paths"]["frames"] / ".scene_sha"


def check_frames(cfg, what="mux", keys=None):
    """Refuse frames that were rendered from another scene (edited episode, or draft vs final). `keys` {segment id: current cache key}
    (SPEC 11.8) is compared with build/segments/*.json; with no records only an older `.scene_sha` marker that matches the scene exactly passes. Without `keys` the marker alone decides (warning when absent)."""
    d = segments.records_dir(cfg)
    if keys is not None and d.is_dir() and any(d.glob("*.json")):
        stale = segments.stale_ids(keys, {sid: segments.load_record(d, sid) for sid in keys})
        if stale:
            raise CliError(f"cannot {what}: segment(s) {', '.join(stale)} are stale or incomplete (the episode changed, or another profile was rendered) -> run: stickman render {q(str(cfg['root']))}"
                           f"  (for a draft video: stickman render {q(str(cfg['root']))} --draft, then stickman mux {q(str(cfg['root']))} --draft)", 1)
        return
    if keys is not None:  # keys can be computed but nothing records which scene these frames come from: only an older marker that matches exactly is trusted
        m = marker_path(cfg)
        if not (m.exists() and json.loads(m.read_text()).get("sha") == scene_sha(cfg)):
            raise CliError(f"cannot {what}: no render record for these frames (build/segments is missing: they were not made by this render, or were made for another scene) "
                           f"-> run: stickman render {q(str(cfg['root']))}  (for a draft video: stickman render {q(str(cfg['root']))} --draft)", 1)
        return
    m = marker_path(cfg)
    if not m.exists():
        print(f"warning: {cfg['paths']['frames']} has no render marker (not made by stickman render); assuming the frames match", flush=True)
        return
    if json.loads(m.read_text()).get("sha") != scene_sha(cfg):
        raise CliError(f"cannot {what}: frames are stale (or draft: rendered from a different scene.json) -> run: stickman render {q(str(cfg['root']))}"
                       f"  (for a draft video: stickman render {q(str(cfg['root']))} --draft, then stickman mux {q(str(cfg['root']))} --draft)", 1)


def frame_path(cfg, n):
    return cfg["paths"]["frames"] / f"f_{n:04d}.png"


def missing_frames(cfg, frames):
    miss = [n for n in range(frames) if not frame_path(cfg, n).exists()]
    if not miss:
        return ""
    return f"frames {miss[0]}-{miss[-1]} ({len(miss)} missing)" if len(miss) > 1 else f"frame {miss[0]}"


def bad_frames(cfg, lo, hi):
    """Frame numbers in lo..hi that exist but are not complete PNGs (truncated renders make image2 stop silently)."""
    bad = []
    for n in range(lo, hi + 1):
        f = frame_path(cfg, n)
        try:
            size = f.stat().st_size
            with open(f, "rb") as fh:
                head = fh.read(8)
                fh.seek(max(size - 12, 0))
                tail = fh.read()
        except OSError:
            bad.append(n)
            continue
        if size < 67 or head != b"\x89PNG\r\n\x1a\n" or tail[4:8] != b"IEND":  # signature + final IEND chunk
            bad.append(n)
    return bad


def frame_ranges(nums):
    """[3, 4, 5, 9] -> ['3-5', '9-9']"""
    out = []
    for n in nums:
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return [f"{a}-{b}" for a, b in out]


def contact_sheet(cfg):
    pngs = sorted(cfg["paths"]["stills"].glob("*.png"))
    if not pngs:
        raise CliError(f"no stills in {cfg['paths']['stills']} -> run: stickman stills {q(str(cfg['root']))}", 1)
    sheet = cfg["paths"]["sheet"]
    if len(pngs) == 1:
        ffmpeg(["-i", pngs[0].name, "-vf", "scale=270:-2", "-frames:v", "1", "../" + sheet.name], cwd=cfg["paths"]["stills"])
        return
    cols = min(6, len(pngs))
    th = h_of(cfg)
    inputs = [x for p in pngs for x in ("-i", p.name)]  # relative to cwd: a '%' in the episode path would be read as a pattern
    scaled = "".join(f"[{i}:v]scale=270:{th}[s{i}];" for i in range(len(pngs)))
    ffmpeg([*inputs, "-filter_complex", scaled + "".join(f"[s{i}]" for i in range(len(pngs))) +
            f"xstack=inputs={len(pngs)}:layout=" + "|".join(f"{(i % cols) * 270}_{(i // cols) * th}" for i in range(len(pngs))),
            "-frames:v", "1", "../" + sheet.name], cwd=cfg["paths"]["stills"])


def h_of(cfg):
    return round(270 * cfg["height"] / cfg["width"] / 2) * 2


def strip(cfg, a, b, every=None):
    every = every or max(1, (b - a) // 11)
    miss = [n for n in range(a, b + 1, every) if not frame_path(cfg, n).exists()]
    if miss:
        raise CliError(f"frame {miss[0]} (and {len(miss) - 1} more) not rendered -> run: stickman render {q(str(cfg['root']))} --frames {a}-{b}", 1)
    name = f"strip_{a}_{b}.png"
    ffmpeg(["-start_number", str(a), "-i", "frames/f_%04d.png", "-vf",
            f"select='not(mod(n,{every}))*lte(n,{b - a})',scale=270:-2,tile=6x2", "-frames:v", "1", name], cwd=cfg["paths"]["build"])
    return cfg["paths"]["build"] / name


def mux(cfg, tl, draft=False, keys=None, report=True, frames="frames", layer=None, captions_on_top=True):
    """`layer`: the graphics layer's concat list (path relative to build/, SPEC 13.7); it is overlaid after the grade and under the captions (above them when not `captions_on_top`)"""
    p = cfg["paths"]
    gap = missing_frames(cfg, tl["frames"])
    if gap:
        raise CliError(f"cannot mux: {gap} not rendered -> run: stickman render {q(str(cfg['root']))}" + (" --draft" if draft else ""), 1)
    bad = bad_frames(cfg, 0, tl["frames"] - 1)
    if bad:
        raise CliError(f"bad frames: {', '.join(map(str, bad[:20]))}{' ...' if len(bad) > 20 else ''} (truncated or not PNG) -> run: "
                       + " ; ".join(f"stickman render {q(str(cfg['root']))}{' --draft' if draft else ''} --frames {r}" for r in frame_ranges(bad)), 1)
    check_frames(cfg, "mux", keys)
    grade = preset_file("styles")["grades"][cfg["grade"]["preset"]]
    vf = []
    if grade["vignette"]:
        vf.append(f"vignette=angle={grade['vignette']}")
    if grade["eq"]:
        vf.append(f"eq={grade['eq']}")
    if grade["grain"]:
        vf.append(f"noise=alls={grade['grain']}:allf=t")
    ass = captions.ass_filter(cfg, "captions.ass")  # relative: ffmpeg runs inside build/, so no path escaping is needed
    if not layer:
        vf.append(ass)
    dur = tl["frames"] / tl["fps"]
    measured = audio.measure_loudness(cfg, dur)
    ains, chains = audio.mix_args(cfg, dur, base=2 if layer else 1, measured=measured)
    if layer:  # the graphics layer is input 1: the picture chain moves into the filter graph (grade, layer, captions)
        from .gfx_render import video_graph
        chains = [*chains, video_graph(vf, ass, captions_on_top)]
    p["out"].mkdir(parents=True, exist_ok=True)
    mp4 = p["out"] / f"{cfg['slug']}_draft.mp4" if draft else p["mp4"]
    ffmpeg(["-framerate", str(tl["fps"]), "-start_number", "0", "-i", f"{frames}/f_%04d.png", *(["-f", "concat", "-safe", "0", "-i", layer] if layer else []), *ains,
            "-filter_complex", ";".join(chains), *([] if layer else ["-vf", ",".join(vf)]), "-map", "[vout]" if layer else "0:v", "-map", "[aout]",
            "-c:v", "libx264", "-crf", "21", "-preset", "slow", "-tune", "animation", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", "-c:a", "aac", "-b:a", "192k", "-t", f"{dur:.3f}", str(mp4)], cwd=p["build"])
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=duration", "-of", "csv=p=0", str(mp4)],
                       capture_output=True, text=True)
    try:
        vdur = float(r.stdout.strip().split()[0])
    except (ValueError, IndexError):
        vdur = 0.0
    if abs(vdur - dur) > 0.2:
        mp4.unlink(missing_ok=True)
        raise CliError(f"video stream is {vdur:.1f} s but the timeline is {dur:.1f} s (frames stopped decoding early); output removed "
                       f"-> run: stickman render {q(str(cfg['root']))} --frames 0-{tl['frames'] - 1}  then: stickman mux {q(str(cfg['root']))}", 1)
    try:  # (`report`: False = --no-report) the video is done: a report that cannot be measured is a warning, not a failed mux
        if report:
            soundtrack.write_report(cfg, tl, dur, measured)
    except (CliError, OSError, ValueError) as e:
        print(f"warning: build/audio_report.json not written: {e}", flush=True)
    return mp4


def thumb(cfg, scene, frame=None, at=None, keys=None, render=None):
    """Thumbnail from `frame`, else from cue `at`, else style.thumb.at, else the loudest frame of the first close-up (the widest mouth). A frame that is not
    in build/frames is made by `render(frame, png path)` (one frame into build/thumb_frame.png, the frames folder untouched) when given; without it that is an error."""
    p = cfg["paths"]
    at = at if at is not None else (cfg.get("style") or STYLE_DEFAULTS)["thumb"]["at"]
    if frame is None and at is not None:
        try:
            frame = max(parse_cue(at, scene["lines"], scene["render"]["fps"], (cfg.get("style") or STYLE_DEFAULTS)["shots"]["preroll"]), 0)
        except (ValueError, TypeError, IndexError) as e:
            raise CliError(f"thumb cue {at!r}: {e}")
        if frame >= scene["render"]["frames"]:
            raise CliError(f"thumb cue {at!r} is past the end of the video -> use a cue inside it, e.g. --at line:1")
    if frame is None:
        cu = next((s for s in scene["shots"] if s["type"] == "cu"), None)
        if cu:
            env, lo, hi = scene["env"][cu["on"]], cu["start"], cu["end"]
        elif scene["cast"]:
            env, lo, hi = scene["env"][scene["cast"][0]["id"]], 0, scene["render"]["frames"] - 1
        else:  # narrator-only episode: nobody talks on screen
            env, lo, hi = None, scene["shots"][0]["start"], scene["shots"][0]["end"]
        frame = (lo + hi) // 2 if env is None else max(range(lo, hi + 1), key=lambda i: env[i])
    src = "frames/" + frame_path(cfg, frame).name
    if frame_path(cfg, frame).exists():
        check_frames(cfg, "thumb", keys)
    elif render is None:
        raise CliError(f"{frame_path(cfg, frame)} not rendered -> run: stickman render {q(str(cfg['root']))} --frames {frame}-{frame}", 1)
    else:  # animatic stage: nothing is rendered yet, so the thumbnail frame is rendered alone
        src = "thumb_frame.png"
        (p["build"] / src).unlink(missing_ok=True)
        render(frame, p["build"] / src)
        if not (p["build"] / src).exists():
            raise CliError(f"no frame was written for the thumbnail -> see {p['log']}, then re-run: stickman thumb {q(str(cfg['root']))} --frame {frame}", 1)
    W, H = cfg["width"], cfg["height"]
    k = min(W, H) / 1080
    sty = captions.style_of(cfg)
    fam = captions.font(sty["font"])
    title = captions.esc(cfg["title"])
    words = (title.upper() if sty["title_case"] == "upper" else title).split()
    mid = (len(words) + 1) // 2 if sty["title_split"] else len(words)
    txt = " ".join(words[:mid]) + ("\\N" + " ".join(words[mid:]) if sty["title_split"] else "")
    ass = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {W}\nPlayResY: {H}\nWrapStyle: 0\n\n[V4+ Styles]\n"
           "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
           f"Style: T,{fam},{round(150 * k * captions.fscale(sty['font']))},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,2,0,1,{round(12 * k)},{round(5 * k)},8,60,60,{round(170 * k)},1\n\n"
           "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
           f"Dialogue: 0,0:00:00.00,0:00:05.00,T,,0,0,0,,{txt}\n")
    p["build"].mkdir(parents=True, exist_ok=True)
    (p["build"] / "thumb.ass").write_text(ass, encoding="utf-8")
    p["out"].mkdir(parents=True, exist_ok=True)
    out = p["out"] / f"{cfg['slug']}_thumb.png"
    ffmpeg(["-i", src, "-vf", f"scale={W}:{H},{captions.ass_filter(cfg, 'thumb.ass')}", "-frames:v", "1", "../out/" + out.name], cwd=p["build"])
    return out, frame
