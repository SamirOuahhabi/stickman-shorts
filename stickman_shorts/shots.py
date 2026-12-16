"""Automatic shot planner. Pure functions, no I/O. Rules: SPEC section 6 ("Shot planner rules").

Frames are inclusive on both ends in the output ({start, end}); internally a shot is a dict
with start/end plus type, on, listener, target.
"""
import math
import random

from . import camera
from .config import NARRATOR, STREET_ONLY, STYLE_DEFAULTS, parse_cue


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


def words_to_span(b, lines, fps):
    """a beat timed by `words` [from, to] -> the same beat with the equivalent `span`: from the frame word `from` starts to the frame word `to` ends
    (no `to`: the line's end). `words` are the line's aligned words as absolute seconds on the timeline, so this is exact where a fraction worked out
    from the raw clip is not (prep trims the clip's leading silence)."""
    if "words" not in b:
        return b
    ln, k = lines[b["line"] - 1], b["words"]
    w, n = ln["words"], max(ln["end"] - ln["start"], 1)
    a = min(max(round(w[k[0] - 1]["s"] * fps) - ln["start"], 0), n - 1)
    e = min(max(round(w[k[1] - 1]["e"] * fps) - ln["start"], a + 1), n) if len(k) > 1 else n
    return {**{x: v for x, v in b.items() if x != "words"}, "span": [a / n, e / n]}


def scale_windows(lines, beats):
    """[(line_index, target, a, b)] frame windows of scale beats."""
    out = []
    for b in beats:
        if "target" in b:
            a, e = beat_frames(lines[b["line"] - 1], b.get("span", [0, 1]))
            out.append((b["line"], b["target"], a, e))
    return out


def _fix(shots, frames, min_len, outro_start, react_cap=None, cut_min=None):
    """Merge too-short shots into a neighbour, then merge identical neighbours; keep contiguity.

    A short shot normally joins its predecessor; after a react it joins the following shot instead (so the
    react stays short). A react that still overgrows `react_cap` frames is turned into a plain cu on the speaker.
    """
    i = 1
    while i < len(shots):
        s = shots[i]
        if s["type"] != "outro" and s["end"] - s["start"] + 1 < (cut_min if cut_min and s.get("_cut") else min_len):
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
        key = lambda x: (x["type"], x["on"], x["target"], x.get("set"), x.get("cam"))
        if key(p) == key(s):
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


def post_condition(shots, frames, min_len, outro_f, cut_min=None):
    assert shots[0]["start"] == 0 and shots[-1]["end"] == frames - 1, "shots must cover the whole timeline"
    for p, s in zip(shots, shots[1:]):
        assert s["start"] == p["end"] + 1, f"gap or overlap before {s['id']}"
    for s in shots:
        ln = s["end"] - s["start"] + 1
        if s["type"] == "outro":
            assert ln >= min(outro_f, frames - 1), f"{s['id']} too short"
        else:
            assert ln >= min(cut_min if cut_min and s.get("_cut") else min_len, frames // 3), f"{s['id']} is {ln} frames, below min_len {min_len}"  # tiny timelines may be shorter


def _finish(shots, frames, min_len, outro_f):
    for i, s in enumerate(shots):
        s.pop("_nar", None)
        s["id"] = f"S{i:02d}_{s['type']}"
    post_condition(shots, frames, min_len, outro_f)
    return shots


def _split_long(shots, max_len, cycle):
    """Narrator b-roll shots that grew past max_len (identical neighbours were merged) are cut again, cycling `cycle`."""
    key = lambda s: (s["type"], s["on"], s["target"])
    out = []
    for i, s in enumerate(shots):
        n = math.ceil((s["end"] - s["start"] + 1) / max_len)
        if not s.get("_nar") or s["type"] not in cycle or n < 2:
            out.append(s)
            continue
        nxt = shots[i + 1] if i + 1 < len(shots) else None
        seqs = [[cycle[(cycle.index(s["type"]) + off + j) % len(cycle)] for j in range(n)] for off in range(len(cycle))]
        seq = seqs[0] if not out else next((q for q in seqs if (q[0], None, None) != key(out[-1] if out else s) and not (nxt and (q[-1], None, None) == key(nxt))), seqs[0])
        L = s["end"] - s["start"] + 1
        edges = [s["start"] + round(L * j / n) for j in range(n + 1)]
        out += [dict(s, start=edges[j], end=edges[j + 1] - 1, type=t) for j, t in enumerate(seq)]
    for i in range(1, len(out)):  # splitting can leave a twin neighbour: move that b-roll shot to another cycle type
        s, nxt = out[i], out[i + 1] if i + 1 < len(out) else None
        if s.get("_nar") and s["type"] in cycle and len(cycle) > 1 and key(out[i - 1]) == key(s):
            opts = [cycle[(cycle.index(s["type"]) + d) % len(cycle)] for d in range(1, len(cycle))]
            s["type"] = next((t for t in opts if not (nxt and (t, None, None) == key(nxt))), opts[0])
    return out


def _narrator_opener(k, focus, xs, beats, crowd, rot, ptr, prev, rng):
    """(type, on, target) that opens narrator line k (SPEC 9.3). `rot` is the seeded rotation, `ptr` a one-item list."""
    no = k + 1
    fk = focus[k] if focus else None
    on_line = [b for b in beats if b.get("line") == no]
    if fk == "town":
        return ("overhead", None, None)
    if fk == "crowd":
        return ("crowd", None, None) if crowd else ("overhead", None, None)
    if isinstance(fk, str) and fk.startswith("set:"):  # the line opens on that set's cam (the ref rides in `target` until plan_sets)
        return ("set", None, fk[4:])
    if fk in xs:
        has_beat = any(b.get("who") == fk and ("gesture" in b or "face" in b) for b in on_line)
        return ("cu", fk, None) if has_beat or len(xs) < 2 else ("two", None, None)
    if fk:
        return ("landmark_wide", None, fk)
    if crowd and any("crowd" in b for b in on_line):
        return ("crowd", None, None)
    if any("world" in b for b in on_line):
        return (rng.choice(("overhead", "wide")), None, None)
    for _ in range(len(rot)):
        op = (rot[ptr[0] % len(rot)], None, None)
        ptr[0] += 1
        if op != prev:
            break
    return op


def plan_auto(lines, xs, beats, rules, fps, frames, focus=None, seed=0, crowd=False, style=None):
    """lines: timeline lines; xs: {cast id: x}; beats: raw beats; returns the shots list.

    Narrator lines (who == "narrator") are b-roll: `focus` (per-line list of hints or None), `seed` (rotation)
    and `crowd` (is there a crowd to show) decide their shots (SPEC 9.3). `style` is the resolved style.shots block."""
    style = style or STYLE_DEFAULTS["shots"]
    min_len, max_len = round(rules["min_len"] * fps), round(rules["max_len"] * fps)
    outro_f = round(rules["outro"] * fps)
    lead = round(style["preroll"] * fps)
    single = len(xs) < 2
    outro_start = max(frames - outro_f, 1) if style["outro"] else frames
    sc = 0
    first_cut = lines[0]["start"] + round(rules["establishing"] * fps)
    nar_first = lines[0]["who"] == NARRATOR and (not focus or focus[0] in (None, "town"))  # focus "town" is overhead anyway
    shots = [dict(_shot(0, max(first_cut, min_len) - 1, "overhead" if nar_first else style["opener"]), _nar=nar_first)]
    avail = [t for t in ("overhead", "wide") + (("crowd",) if crowd else ()) + (("two",) if len(xs) >= 2 else ()) if t in style["broll"]]
    cycle = [t for t in style["broll"] if t in avail]
    rng = random.Random(seed)
    rot, ptr = rng.sample(avail, len(avail)), [0]
    cuts = [max(first_cut, min_len)]
    for ln in lines[1:]:
        cuts.append(max(ln["start"] - lead, cuts[-1] + min_len))
    cuts.append(outro_start)
    for k, ln in enumerate(lines):
        a, b = cuts[k], cuts[k + 1]  # region [a, b) belongs to this line
        if b - a <= 0:
            continue
        who = ln["who"]
        spoken = max(1, min(b, ln["end"]) - max(a, ln["start"]))  # split by speech length; the trailing gap rides on the last segment
        n = max(1, min(math.ceil(spoken / max_len), (b - a) // min_len))
        edges = [a + round((b - a) * j / n) for j in range(n + 1)]
        if who == NARRATOR:
            prev = shots[-1]
            seq = [_narrator_opener(k, focus, xs, beats, crowd, rot, ptr, (prev["type"], prev["on"], prev["target"]), rng)]
            for _ in range(n - 1):
                t = seq[-1][0]
                seq.append((cycle[(cycle.index(t) + 1) % len(cycle)] if t in cycle else cycle[0], None, None))
            for j, (t, on, tgt) in enumerate(seq):
                if edges[j + 1] > edges[j]:
                    shots.append(dict(_shot(edges[j], edges[j + 1] - 1, t, on=on, listener=listener_of(on, xs) if t == "cu" else None, target=tgt), _nar=True))
            continue
        lis = listener_of(who, xs)
        open_two = not single and style["two_every"] > 0 and (k + 1) % style["two_every"] == 0 and spoken < max_len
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
                t = "two" if open_two else style["speaker_first"]
            elif rules["reactions"] and n >= 3 and j == n // 2 and lis:
                t = "react"
            else:
                t = style["speaker_first"] if types[-1] == "cu" else "cu"
            types.append(t)
        if "react" in types:  # reaction cutaways stay short; the next segment absorbs the rest
            j = types.index("react")
            edges[j + 1] = min(edges[j + 1], edges[j] + round(style["react_cap"] * fps))
        for j, t in enumerate(types):
            if edges[j + 1] > edges[j]:
                shots.append(_shot(edges[j], edges[j + 1] - 1, t, on=lis if t == "react" else (None if t == "two" else who),
                                   listener=who if t == "react" else (None if t == "two" else lis),
                                   lens=62 if single and t == "cu" and ((idx0 + j) // 2) % 2 else None))
    # rule 6: never two consecutive (type, on); alternate ots <-> cu
    for p, s in zip(shots, shots[1:]):
        if (p["type"], p["on"]) == (s["type"], s["on"]) and not s.get("_nar"):
            if single and s["type"] == "cu":  # one person: never ots (no listener); fall back to the full-body shot
                s.update(type="two", on=None, listener=None, lens=None)
            elif not single:
                s["type"] = {"ots": "cu", "cu": "ots"}.get(s["type"], s["type"])
    # rule 5: landmark beats
    by_line = {}
    for ln_i, tgt, a, e in scale_windows(lines, beats):
        by_line.setdefault((ln_i, tgt), [a, e])
        w = by_line[(ln_i, tgt)]
        w[0], w[1] = min(w[0], a), max(w[1], e)
    forced = set()
    for (ln_i, tgt), (a, e) in sorted(by_line.items()) if style["landmark_beats"] else ():
        ln = lines[ln_i - 1]
        first = next((s for s in shots if s["start"] >= cuts[ln_i - 1] and s["type"] != "wide"), None)
        if (ln_i - 1, tgt) in forced and first and first["start"] <= e and first["end"] >= a:
            first.update(type="landmark_wide", on=None, listener=None, target=tgt)
            continue
        a = max(a, e - max_len + 1)  # a very long beat only gets its closing max_len frames as the landmark shot
        e = min(max(e, a + min_len - 1), outro_start - 1)
        a = min(a, e - min_len + 1)  # near the outro: extend backwards so the shot keeps min_len
        a = max(a, shots[0]["end"] + 1)  # keep the establishing wide intact
        e = max(e, min(a + min_len - 1, outro_start - 1))  # a beat inside the establishing shot slides out of it
        if e < a:
            continue
        who = ln["who"]
        if who == NARRATOR:  # nobody talks on screen: no over-the-shoulder framing
            new = dict(_shot(a, e, "landmark_wide", target=tgt), _nar=True)
        else:
            new = _shot(a, e, "landmark", on=who, listener=listener_of(who, xs), target=tgt)
        shots = _overlay(shots, a, e, new)
        forced.add((ln_i, tgt))
    shots = [s for s in shots if s["start"] < outro_start]
    if shots[-1]["end"] >= outro_start:
        shots[-1]["end"] = outro_start - 1
    if style["outro"]:
        shots.append(_shot(outro_start, frames - 1, "outro"))
    shots = _split_long(_fix(shots, frames, min_len, outro_start, round(style["react_cap"] * fps) + 1), max_len, cycle)
    return _finish(shots, frames, min_len, outro_f)


def plan_explicit(spec, lines, xs, rules, fps, frames, style=None):
    """spec: list of {at, type, on, target, lens, fstop}. Adds the establishing wide at 0 unless given (style.shots.explicit_opener
    false: the first listed shot starts at 0 instead)."""
    style = style or STYLE_DEFAULTS["shots"]
    items = []
    for i, s in enumerate(spec):
        f = max(parse_cue(s["at"], lines, fps, style["preroll"]), 0)
        if f > frames - 1:
            raise ValueError(f"shots[{i}].at: cue {s['at']!r} is past the end of the video ({frames / fps:.1f} s)")
        items.append((f, s))
    items.sort(key=lambda x: x[0])
    if items[0][0] != 0:
        if style["explicit_opener"]:
            items.insert(0, (0, dict(type="wide")))
        else:
            items[0] = (0, items[0][1])
    shots = []
    for i, (start, s) in enumerate(items):
        end = (items[i + 1][0] - 1) if i + 1 < len(items) else frames - 1
        if end < start:
            raise ValueError(f"shots: two cues land on frame {start}; move one of them")
        on = s.get("on")
        shots.append(_shot(start, end, s["type"], on=on, listener=listener_of(on, xs) if on else None,
                           target=s.get("target"), lens=s.get("lens"), fstop=s.get("fstop")))
        shots[-1].update({k: s[k] for k in ("set", "cam", "push") if s.get(k) is not None})
        shots[-1].update({k: s[k] for k in camera.SHOT_FIELDS if k in s})  # raw camera fields: camera.resolve turns them into frames
    for i, s in enumerate(shots):
        s["id"] = f"S{i:02d}_{s['type']}"
    assert shots[0]["start"] == 0 and shots[-1]["end"] == frames - 1
    return shots


def _fallback_set(shots, i, tr, lines, a, s, warns):
    """-> (set id, how) for a shot with no named set and nobody visible to take it from"""
    if i and shots[i - 1].get("set"):
        return shots[i - 1]["set"], "previous shot"
    spk = next((ln["who"] for ln in lines or [] if ln["start"] <= a <= ln["end"] and ln["who"] in tr.ids), None)
    if spk and tr.set_at(spk, a) != "street":
        return tr.set_at(spk, a), "speaker"
    placed = next((tr.set_at(c, a) for c in tr.ids if tr.set_at(c, a) != "street"), None)
    if placed:
        return placed, "first placed character"
    if warns is not None:
        warns.append(f"{s['id']}: {s['type']} shot names no set and nobody is visible to take one from, so it falls back to the street -> name its set (`set`), or `on` a cast member")
    return "street", "street (nothing to take a set from)"


def plan_sets(shots, tr, auto, min_len, frames, outro_f, lines=None, warns=None):
    """SPEC 10.2: give every shot its set, cam and the cast framed (present in that set at its middle frame). `tr` is the
    config.Track. The auto planner also cuts to a `set` shot at every place into another set and turns street-only shots that
    land in another set into set shots; an explicit shot of a street-only type in another set is a ValueError. A shot that names no set and has nobody to
    take it from (`on` unset and no cast member visible) takes the set of the shot before it; the first shot takes the set of the line's speaker (`lines`),
    else of the first cast member that stands in a set; with none of these it is the street, and that goes to `warns`. `set_how` on the shot says which."""
    cut_min = max(1, round(min_len * 0.375))  # an inserted set cut wins over the shot it interrupts unless it would be shorter than ~0.6 s
    if auto and tr.arrivals:
        outro_start = shots[-1]["start"] if shots[-1]["type"] == "outro" else frames
        for f, st in sorted(set(tr.arrivals)):
            f = 0 if f < min_len else f  # a shorter establishing shot would break min_len
            b = min(f + min_len - 1, outro_start - 1)
            if b - f + 1 >= min_len:
                shots = _overlay(shots, f, b, dict(_shot(f, b, "set"), set=st, cam="establish", _cut=True))
        shots = _fix(shots, frames, min_len, outro_start, cut_min=cut_min)
    for i, s in enumerate(shots):
        a, mid = s["start"], (s["start"] + s["end"]) // 2
        if s["type"] == "set":
            if not s.get("set"):  # from a narrator focus "set:<id>[.<cam>]"
                s["set"], _, cam = s.pop("target").partition(".")
                s["target"], s["cam"] = None, cam or None
            s["cam"] = s.get("cam") or "establish"
            s["cast"] = tr.present(s["set"], mid)
            continue
        who = s["on"] or next((c for c in tr.ids if tr.visible_at(c, a)), None)
        here = {tr.set_at(c, a) for c in tr.ids if tr.visible_at(c, a)}
        if auto and s["type"] in STREET_ONLY and not s["on"]:  # street b-roll: follow the cast when none of them is in the street
            st = "street" if not here or "street" in here else tr.set_at(who, a)
        else:
            st = s.get("set") or (tr.set_at(who, a) if who and (s["type"] not in STREET_ONLY or s["type"] == "landmark") else None)
            if not st:
                st, s["set_how"] = _fallback_set(shots, i, tr, lines, a, s, warns)
        if s["type"] in STREET_ONLY and st != "street":
            if not auto:
                raise ValueError(f"{s['id']}: {s['type']} shots are street-only but {who} is in set {st} -> use type set with set \"{st}\", or move the cut")
            s.update(type="set", cam="establish", on=None, listener=None, target=None)
        s["set"] = st
        s["cast"] = tr.present(st, mid)
        if s["listener"] not in s["cast"]:
            s["listener"] = None
        if auto and s["type"] == "ots" and len(s["cast"]) < 2:  # nobody to look over
            s.update(type="cu")
    for i, s in enumerate(shots):
        s["id"] = f"S{i:02d}_{s['type']}"
    if auto:
        post_condition(shots, frames, min_len, outro_f, cut_min)
    for s in shots:
        s.pop("_cut", None)
    return shots
