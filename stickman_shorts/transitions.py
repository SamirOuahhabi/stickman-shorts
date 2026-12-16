"""Shot transitions and fades at mux time (SPEC 11.9). Nothing is rendered twice and no frame is added: for every window the frames that are already
there are blended by ffmpeg into `build/frames_tr/`, a copy of the frame sequence (symlinks, except the window frames, which are new PNGs) that
`media.mux` reads instead of `build/frames/` when it exists. A window is [cut - h1, cut + h2) around the first frame of the incoming shot: the
outgoing shot's last h1 frames play as rendered while the incoming shot's first frame is held, then the incoming shot's first h2 frames play as
rendered while the outgoing shot's last frame is held. The segment cache key does not see transitions."""
import os
import shutil

from . import camera, media
from .config import CliError


def _rgb(hexc):
    return [int(hexc[i:i + 2], 16) for i in (1, 3, 5)]


def blend_filter(spec, d):
    """the ffmpeg `blend` expression (planes G, B, R of gbrp; A = outgoing, B = incoming, N = frame in the window) of one transition of d frames"""
    p = f"((N+1)/{d + 1})"
    t = spec["type"]
    if t == "dissolve":
        return f"all_expr='A*(1-{p})+B*{p}'"
    if t == "wipe":  # hard edge; the incoming shot enters from `direction`
        edge = dict(left=f"lt(X,W*{p})", right=f"gt(X,W*(1-{p}))", up=f"lt(Y,H*{p})", down=f"gt(Y,H*(1-{p}))")[spec["direction"]]
        return f"all_expr='if({edge},B,A)'"
    r, g, b = _rgb(spec["color"])  # dip: out to the colour over the first half, in from it over the second
    return ":".join(f"c{i}_expr='if(lt({p},0.5),A*(1-2*{p})+{c}*2*{p},B*(2*{p}-1)+{c}*(2-2*{p}))'" for i, c in enumerate((g, b, r)))


def window_args(win, fps, src_pattern, out_pattern):
    """ffmpeg arguments (without the leading ffmpeg -v error -y) that write one window's frames; `src_pattern` and `out_pattern` use %04d"""
    f, h1, h2, spec, kind = win["frame"], win["h1"], win["h2"], win["spec"], win["kind"]
    d = h1 + h2
    clip = lambda start, n: ["-framerate", str(fps), "-start_number", str(start), "-t", f"{n / fps - 0.002:.6f}", "-i", src_pattern]
    out = ["-frames:v", str(d), "-pix_fmt", "rgb24", "-start_number", str(f - h1), out_pattern]
    if kind == "transition":
        graph = (f"[0:v]setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop={h2},format=gbrp[a];"
                 f"[1:v]setpts=PTS-STARTPTS,tpad=start_mode=clone:start={h1},format=gbrp[b];[a][b]blend={blend_filter(spec, d)}")
        return [*clip(f - h1, h1), *clip(f, h2), "-filter_complex", graph, *out]
    color = spec["color"].replace("#", "0x")
    fade = f"fade=t={'in' if kind == 'fade_in' else 'out'}:s=0:n={d}:color={color}"
    return [*clip(f, d), "-vf", fade, *out]


def bake(cfg, scene):
    """build `build/frames_tr/` for the scene's transitions and fades -> its path, or None when there are none (a stale one is removed) or a frame
    is missing or truncated (mux then reports them itself, with the render command)"""
    p = cfg["paths"]
    dst = p["build"] / "frames_tr"
    shutil.rmtree(dst, ignore_errors=True)
    wins = camera.windows(scene)
    n = scene["render"]["frames"]
    if not wins or media.missing_frames(cfg, n) or media.bad_frames(cfg, 0, n - 1):  # media.mux then names the missing or truncated frames and the render fix
        return None
    covered = {i for w in wins for i in range(w["frame"] - w["h1"], w["frame"] + w["h2"])}
    dst.mkdir(parents=True)
    for i in range(n):
        if i not in covered:
            os.symlink(os.path.relpath(media.frame_path(cfg, i), dst), dst / f"f_{i:04d}.png")
    for w in wins:
        media.ffmpeg(window_args(w, scene["render"]["fps"], str(p["frames"] / "f_%04d.png"), str(dst / "f_%04d.png")))
    gone = [i for i in range(n) if not (dst / f"f_{i:04d}.png").exists()]
    if gone:
        raise CliError(f"transitions: frames {gone[0]}-{gone[-1]} were not written -> check the transition durations in shots[], or run: stickman doctor", 1)
    return dst


def mux(cfg, tl, scene, draft, keys):
    """`media.mux` on the baked frame sequence when the scene has transitions or fades, else exactly `media.mux`. media.py names its frame input
    `frames/f_%04d.png`; for this one call that argument is pointed at `frames_tr/` (a one-line `frames_tr` choice inside media.mux would make
    this wrapper unnecessary)."""
    if not bake(cfg, scene):
        return media.mux(cfg, tl, draft=draft, keys=keys)
    real, hits = media.ffmpeg, []

    def swapped(args, cwd=None):
        args = [a.replace("frames/f_%04d.png", "frames_tr/f_%04d.png") if isinstance(a, str) else a for a in args]
        hits.append("frames_tr/f_%04d.png" in args)
        return real(args, cwd)

    media.ffmpeg = swapped
    try:
        mp4 = media.mux(cfg, tl, draft=draft, keys=keys)
    finally:
        media.ffmpeg = real
    if not any(hits):
        raise CliError("transitions: media.mux no longer reads frames/f_%04d.png, so the baked frames were not used -> update stickman_shorts/transitions.py", 1)
    return mp4
