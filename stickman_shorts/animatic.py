"""Animatic (SPEC 11.4): one still per shot (plus one per 4 s step of a long shot) held for its duration, with the real mix, captions and cards."""
from . import audio, captions
from .media import ffmpeg

STEP_S = 4.0  # a shot longer than this gets another still every STEP_S seconds
MIN_TAIL_S = 1.0  # a last step shorter than this joins the previous one


def segments(shots, fps):
    """[{still, start, end}]: hold frames start..end-1 on the still rendered at frame `still` (the 60 % point of the segment, as `stills` does).
    The holds tile the shots, so their lengths sum to the video length."""
    step, tail = round(STEP_S * fps), round(MIN_TAIL_S * fps)
    out = []
    for sh in shots:
        a, e = sh["start"], sh["end"] + 1
        cuts = list(range(a, e, step))
        if len(cuts) > 1 and e - cuts[-1] < tail:
            cuts.pop()
        for x, y in zip(cuts, cuts[1:] + [e]):
            out.append(dict(still=x + int(0.6 * (y - 1 - x)), start=x, end=y))
    return out


def concat_list(segs, fps, names):
    """ffmpeg concat-demuxer text; the last file is repeated because its duration line is otherwise ignored"""
    lines = []
    for sg, name in zip(segs, names):
        lines += [f"file '{name}'", f"duration {(sg['end'] - sg['start']) / fps:.6f}"]
    return "\n".join(lines + [f"file '{names[-1]}'"]) + "\n"


def assemble(cfg, tl, segs, names, out, ids=False, layer=None, captions_on_top=True):
    """stills (names, relative to build/) -> mp4 with the full audio mix, captions and cards exactly as mux builds them. `layer`: the graphics layer's
    concat list (relative to build/, at the animatic size), overlaid on the held stills so the graphics animate over them (SPEC 13.7)"""
    p, prof = cfg["paths"], cfg["profiles"]["animatic"]
    (p["build"] / "animatic.txt").write_text(concat_list(segs, tl["fps"], names), encoding="utf-8")
    ass = p["ass"].read_text(encoding="utf-8")
    if ids:
        sty, ev = captions.id_overlay(cfg, tl)
        head, _, rest = ass.partition("\n[Events]\n")
        ass = head.rstrip("\n") + "\n" + sty + "\n\n[Events]\n" + rest.rstrip("\n") + "\n" + "\n".join(ev) + "\n"
    (p["build"] / "animatic.ass").write_text(ass, encoding="utf-8")
    dur = tl["frames"] / tl["fps"]
    ains, chains = audio.mix_args(cfg, dur, base=2 if layer else 1, measured=audio.measure_loudness(cfg, dur))
    if layer:
        from .gfx_render import video_graph
        chains = [*chains, video_graph([f"fps={prof['fps']}"], captions.ass_filter(cfg, "animatic.ass"), captions_on_top)]
    p["out"].mkdir(parents=True, exist_ok=True)
    ffmpeg(["-f", "concat", "-safe", "0", "-i", "animatic.txt", *(["-f", "concat", "-safe", "0", "-i", layer] if layer else []), *ains, "-filter_complex", ";".join(chains),
            *([] if layer else ["-vf", f"fps={prof['fps']},{captions.ass_filter(cfg, 'animatic.ass')}"]), "-map", "[vout]" if layer else "0:v", "-map", "[aout]",
            "-c:v", "libx264", "-crf", "24", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            "-c:a", "aac", "-b:a", "160k", "-t", f"{dur:.3f}", str(out)], cwd=p["build"])
    return out
