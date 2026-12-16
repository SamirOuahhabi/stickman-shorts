"""The walking gait: how long a step is, how many there are, and how fast a design can walk. Shared by the engine (blender/engine.py,
which animates the legs from it) and by the validators, so the two agree. Pure python (the engine imports it inside Blender).

The legs are driven by the distance walked, not by time: a walk of D metres is `n` equal steps of D / n, the feet start and end together,
and a planted foot stays where it landed until it lifts. Speeds are averages over the walk (the body eases in and out, so the peak is
1.5 times the average); lengths are metres at character height 1.0 and scale with `look.height`."""
import math

LEG = dict(classic=0.86, bean=0.54)  # thigh + shin in metres; tests/test_walk.py checks the table against the engine's leg numbers
STEP = 0.78  # natural step length as a share of the leg
CADENCE = 2.2  # natural steps per second
CADENCE_MAX = 3.0  # fastest average steps per second that still reads as a walk
STRIDE_MAX = 1.3  # longest step as a share of the natural one
STRIDE_MIN = 0.6  # shortest step as a share of the natural one (slow walks shuffle)
MIN_DIST = 0.15  # shorter walks glide with the feet at rest
RISE = 0.6  # seconds a seated character takes to stand up (and to sit down) next to a walk


def leg(design):
    return LEG.get(design, LEG["classic"])


def natural(design, height=1.0):
    """m/s: the speed a walk without `dur` takes"""
    return STEP * leg(design) * height * CADENCE


def limit(design, height=1.0):
    """m/s: the fastest average speed the legs manage: the longest step at the highest cadence. Faster still animates (the feet stay planted)
    but the steps come too quickly to read as a walk"""
    return STEP * STRIDE_MAX * leg(design) * height * CADENCE_MAX


def gait(design, height, dist, speed):
    """(n, step): number of steps and step length (m) of a walk of `dist` metres at average `speed` m/s; n >= 1"""
    s_nat = STEP * leg(design) * height
    want = s_nat * min(max(math.sqrt(speed / natural(design, height)), STRIDE_MIN), STRIDE_MAX)
    n = max(1, round(dist / want))
    return n, dist / n


def min_dur(design, height, dist):
    """seconds: the shortest walk of `dist` metres inside the speed limit"""
    return dist / limit(design, height)


def slow_msg(path, dist, secs, design, height, rise=0.0):
    """the warning for a walk of `dist` m in `secs` s (the walking part; `rise` s of standing up come before it) faster than the legs manage"""
    v, top = dist / secs, limit(design, height)
    need = min_dur(design, height, dist) + rise
    return (f"{path}: walks {dist:.1f} m in {secs:.1f}s = {v:.1f} m/s, faster than the {design} legs manage ({top:.1f} m/s; the natural pace is "
            f"{natural(design, height):.1f}) so the steps blur -> raise dur to {math.ceil(need * 10) / 10:.1f}s or more, or drop dur for the natural {dist / natural(design, height) + rise:.1f}s")
