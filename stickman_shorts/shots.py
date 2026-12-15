"""Automatic shot planner. Pure functions, no I/O. Rules: SPEC section 6 ("Shot planner rules").

Frames are inclusive on both ends in the output ({start, end}); internally a shot is a dict
with start/end plus type, on, listener, target.
"""
import math

from .config import parse_cue


def listener_of(on, xs):
    """Nearest other cast member to `on` by x (None for a single-person cast)."""
    others = [c for c in xs if c != on]
    return min(others, key=lambda c: abs(xs[c] - xs[on])) if others else None


def _shot(start, end, type_, on=None, listener=None, target=None, lens=None, fstop=None):
    return dict(start=start, end=end, type=type_, on=on, listener=listener, target=target, lens=lens, fstop=fstop, push=None)


def beat_frames(line, span):
    n = line["end"] - line["start"]
    a = line["start"] + round(span[0] * n)
    return a, max(a + 1, line["start"] + round(span[1] * n))


def scale_windows(lines, beats):
    """[(line_index, target, a, b)] frame windows of scale beats."""
    out = []
    for b in beats:
        if "target" in b:
            a, e = beat_frames(lines[b["line"] - 1], b.get("span", [0, 1]))
            out.append((b["line"], b["target"], a, e))
    return out


def _fix(shots, frames, min_len, outro_start, react_cap=None):
    """Merge too-short shots into a neighbour, then merge identical neighbours; keep contiguity.

    A short shot normally joins its predecessor; after a react it joins the following shot instead (so the
    react stays short). A react that still overgrows `react_cap` frames is turned into a plain cu on the speaker.
    """
    i = 1
    while i < len(shots):
        s = shots[i]
        if s["type"] != "outro" and s["end"] - s["start"] + 1 < min_len:
            nxt = shots[i + 1] if i + 1 < len(shots) else None
            if shots[i - 1]["type"] == "react" and nxt and nxt["type"] not in ("outro", "react"):
                nxt["start"] = s["start"]
            else:
                shots[i - 1]["end"] = s["end"]
            del shots[i]
        else:
            i += 1
    for s in shots:
        if react_cap and s["type"] == "react" and s["end"] - s["start"] + 1 > react_cap:
            s.update(type="cu", on=s["listener"], listener=s["on"])
    out = [shots[0]]
    for s in shots[1:]:
        p = out[-1]
        if (p["type"], p["on"], p["target"]) == (s["type"], s["on"], s["target"]):
            p["end"] = s["end"]
        else:
            out.append(s)
    return out


def _overlay(shots, a, b, new):
    out = []
    for s in shots:
        if s["end"] < a or s["start"] > b:
            out.append(s)
            continue
        if s["start"] < a:
            out.append(dict(s, end=a - 1))
        if s["end"] > b:
            out.append(dict(s, start=b + 1))
    out.append(new)
    return sorted(out, key=lambda s: s["start"])


def post_condition(shots, frames, min_len, outro_f):
    assert shots[0]["start"] == 0 and shots[-1]["end"] == frames - 1, "shots must cover the whole timeline"
    for p, s in zip(shots, shots[1:]):
        assert s["start"] == p["end"] + 1, f"gap or overlap before {s['id']}"
    for s in shots:
        ln = s["end"] - s["start"] + 1
        if s["type"] == "outro":
            assert ln >= min(outro_f, frames - 1), f"{s['id']} too short"
        else:
            assert ln >= min(min_len, frames // 3), f"{s['id']} is {ln} frames, below min_len {min_len}"  # tiny timelines may be shorter


def _finish(shots, frames, min_len, outro_f):
    for i, s in enumerate(shots):
        s["id"] = f"S{i:02d}_{s['type']}"
    post_condition(shots, frames, min_len, outro_f)
    return shots


def plan_auto(lines, xs, beats, rules, fps, frames):
    """lines: timeline lines; xs: {cast id: x}; beats: raw beats; returns the shots list."""
    min_len, max_len = round(rules["min_len"] * fps), round(rules["max_len"] * fps)
    outro_f = round(rules["outro"] * fps)
    lead = round(0.12 * fps)
    single = len(xs) < 2
    outro_start = max(frames - outro_f, 1)
    sc = 0
    first_cut = lines[0]["start"] + round(rules["establishing"] * fps)
    shots = [_shot(0, max(first_cut, min_len) - 1, "wide")]
    cuts = [max(first_cut, min_len)]
    for ln in lines[1:]:
        cuts.append(max(ln["start"] - lead, cuts[-1] + min_len))
    cuts.append(outro_start)
    for k, ln in enumerate(lines):
        a, b = cuts[k], cuts[k + 1]  # region [a, b) belongs to this line
        if b - a <= 0:
            continue
        who, lis = ln["who"], listener_of(ln["who"], xs)
        spoken = max(1, min(b, ln["end"]) - max(a, ln["start"]))  # split by speech length; the trailing gap rides on the last segment
        n = max(1, min(math.ceil(spoken / max_len), (b - a) // min_len))
        edges = [a + round((b - a) * j / n) for j in range(n + 1)]
        open_two = not single and (k + 1) % 3 == 0 and spoken < max_len
        types, idx0 = [], sc
        for j in range(n):
            if single:  # one person: alternate close-up and full-body so no shot outlives max_len
                t = ("cu", "two")[sc % 2]
                sc += 1
                types.append(t)
                continue
            if j == n - 1 and n > 1:
                t = "cu"
            elif j == 0:
                t = "two" if open_two else "ots"
            elif rules["reactions"] and n >= 3 and j == n // 2 and lis:
                t = "react"
            else:
                t = "ots" if types[-1] == "cu" else "cu"
            types.append(t)
        if "react" in types:  # reaction cutaways stay short; the next segment absorbs the rest
            j = types.index("react")
            edges[j + 1] = min(edges[j + 1], edges[j] + round(2.2 * fps))
        for j, t in enumerate(types):
            if edges[j + 1] > edges[j]:
                shots.append(_shot(edges[j], edges[j + 1] - 1, t, on=lis if t == "react" else (None if t == "two" else who),
                                   listener=who if t == "react" else (None if t == "two" else lis),
                                   lens=62 if single and t == "cu" and ((idx0 + j) // 2) % 2 else None))
    # rule 6: never two consecutive (type, on); alternate ots <-> cu
    for p, s in zip(shots, shots[1:]):
        if (p["type"], p["on"]) == (s["type"], s["on"]):
            s["type"] = {"ots": "cu", "cu": "ots"}.get(s["type"], s["type"])
    # rule 5: landmark beats
    by_line = {}
    for ln_i, tgt, a, e in scale_windows(lines, beats):
        by_line.setdefault((ln_i, tgt), [a, e])
        w = by_line[(ln_i, tgt)]
        w[0], w[1] = min(w[0], a), max(w[1], e)
    forced = set()
    for (ln_i, tgt), (a, e) in sorted(by_line.items()):
        ln = lines[ln_i - 1]
        first = next((s for s in shots if s["start"] >= cuts[ln_i - 1] and s["type"] != "wide"), None)
        if (ln_i - 1, tgt) in forced and first and first["start"] <= e and first["end"] >= a:
            first.update(type="landmark_wide", on=None, listener=None, target=tgt)
            continue
        a = max(a, e - max_len + 1)  # a very long beat only gets its closing max_len frames as the landmark shot
        e = min(max(e, a + min_len - 1), outro_start - 1)
        a = min(a, e - min_len + 1)  # near the outro: extend backwards so the shot keeps min_len
        a = max(a, shots[0]["end"] + 1)  # keep the establishing wide intact
        who = ln["who"]
        shots = _overlay(shots, a, e, _shot(a, e, "landmark", on=who, listener=listener_of(who, xs), target=tgt))
        forced.add((ln_i, tgt))
    shots = [s for s in shots if s["start"] < outro_start]
    if shots[-1]["end"] >= outro_start:
        shots[-1]["end"] = outro_start - 1
    shots.append(_shot(outro_start, frames - 1, "outro"))
    return _finish(_fix(shots, frames, min_len, outro_start, round(2.2 * fps) + 1), frames, min_len, outro_f)


def plan_explicit(spec, lines, xs, rules, fps, frames):
    """spec: list of {at, type, on, target, lens, fstop}. Adds the establishing wide at 0 unless given."""
    items = []
    for i, s in enumerate(spec):
        f = max(parse_cue(s["at"], lines, fps), 0)
        if f > frames - 1:
            raise ValueError(f"shots[{i}].at: cue {s['at']!r} is past the end of the video ({frames / fps:.1f} s)")
        items.append((f, s))
    items.sort(key=lambda x: x[0])
    if items[0][0] != 0:
        items.insert(0, (0, dict(type="wide")))
    shots = []
    for i, (start, s) in enumerate(items):
        end = (items[i + 1][0] - 1) if i + 1 < len(items) else frames - 1
        if end < start:
            raise ValueError(f"shots: two cues land on frame {start}; move one of them")
        on = s.get("on")
        shots.append(_shot(start, end, s["type"], on=on, listener=listener_of(on, xs) if on else None,
                           target=s.get("target"), lens=s.get("lens"), fstop=s.get("fstop")))
    for i, s in enumerate(shots):
        s["id"] = f"S{i:02d}_{s['type']}"
    assert shots[0]["start"] == 0 and shots[-1]["end"] == frames - 1
    return shots
