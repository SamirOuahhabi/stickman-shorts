"""Acting rules the engine plays and the segment cache keys must see (pure python, imported inside Blender)."""


def held_faces(faces, who):
    """the face entries of `who` in time order, each held until their next one has ramped in and the last one to the end of the video, instead of
    dropping to the resting face in between"""
    out = sorted((dict(g) for g in faces if g.get("who") == who), key=lambda g: g["start"])
    for a, b in zip(out, out[1:]):
        if b["start"] >= a["end"]:
            a["end"] = b["start"] + b.get("ramp", 8)
    if out:
        out[-1]["end"] = max(out[-1]["end"], 10 ** 9)
    return out


def blink_end(frames, fps):
    """first frame from which no cast member blinks: the last second, so that the video cannot end on shut eyes"""
    return frames - fps
