"""`stickman caps`: every enum and capability an episode file can use, read from the same tables the validator uses (SPEC 11.2)."""
from . import __version__, camera, config as C, graphics, library, walk
from .config import preset_file

# value types STYLE_DEFAULTS cannot show (its default is None or a list); everything else is read from the default
STYLE_TYPES = {("thumb", "at"): "cue|null", ("captions", "title_accent"): "color|null", ("acting", "blink_interval"): "[min, max] seconds|null",
               ("shots", "broll"): "list of shot types"}


def _type(v):
    return {bool: "bool", int: "int", float: "float", str: "str", list: "list", dict: "object"}.get(type(v), "null")


def style_params():
    """{"group.key": {type, default, enum, min, max, min_exclusive}} from STYLE_DEFAULTS, STYLE_ENUMS and STYLE_RANGES"""
    out = {}
    for g, params in C.STYLE_DEFAULTS.items():
        for k, d in params.items():
            e = dict(type=STYLE_TYPES.get((g, k)) or _type(d), default=d)
            if (g, k) in C.STYLE_ENUMS:
                e["enum"] = list(C.STYLE_ENUMS[g, k])
            if (g, k) == ("shots", "broll"):
                e["enum"] = list(C.BROLL_TYPES)
            if (g, k) in C.STYLE_RANGES:
                lo, hi, strict = C.STYLE_RANGES[g, k]
                e.update(min=lo, max=hi, min_exclusive=strict)
            out[f"{g}.{k}"] = e
    return out


def asset_entry(info):
    m = info["meta"]
    params = {}
    for name, spec in m.get("params", {}).items():
        p = {k: v for k, v in spec.items() if k != "values"}
        if "values" in spec:
            p["enum"] = spec["values"]
        params[name] = p
    return dict(id=info["id"], kind=info["kind"], version=m["version"], label=m["label"], tags=m.get("tags", []), params=params,
                marks=m.get("marks", {}), cams=m.get("cams", {}), parts=m.get("parts", {}), **{k: m[k] for k in ("reveals", "hides", "street", "when", "needs") if k in m})


def build():
    chars, worlds, styles = preset_file("characters"), preset_file("worlds"), preset_file("styles")
    shot_types = [dict(type=t, needs_on=t in C.SHOT_NEEDS_ON, needs_target=t in C.SHOT_NEEDS_TARGET, needs_set=t == "set", street_only=t in C.STREET_ONLY)
                  for t in C.SHOT_TYPES]
    return dict(
        engine_version=__version__, schemas=list(C.SCHEMAS), episode_fields=list(C.TOP_KEYS), schema2_fields=list(C.SCHEMA2_KEYS), engine_fields=list(C.ENGINE_KEYS),
        formats={k: dict(width=w, height=h) for k, (w, h) in C.FORMATS.items()},
        output=dict(profiles=list(C.PROFILES), fields=C.PROFILE_FIELDS, defaults={k: C.default_profiles(k, 24, DEFAULT_SAMPLES) for k in C.FORMATS}),
        shot_types=shot_types, shot_fields=list(C.KEYS["shot"]), beat_fields=list(C.KEYS["beat"]),
        cues=list(C.CUE_SYNTAXES), transitions=list(C.TRANSITIONS),
        camera=dict(moves={t: dict(unit=camera.MOVE_UNITS[t], amount=list(camera.MOVE_LIMITS[t]) if t in camera.MOVE_LIMITS else None) for t in camera.MOVE_TYPES}, eases=list(camera.EASES),
                    default_ease=camera.DEFAULT_EASE, move_fields=list(camera.MOVE_KEYS), handheld_fields=list(camera.HANDHELD_KEYS),
                    transition_fields=list(camera.TRANSITION_KEYS), wipe_directions=list(camera.WIPE_DIRECTIONS), fade_fields=list(camera.FADE_KEYS),
                    frame=dict(sizes=list(camera.FRAME_SIZES), sides=list(camera.FRAME_SIDES), angles=list(camera.FRAME_ANGLES), fields=list(camera.FRAME_KEYS)),
                    shot_fields=list(camera.SHOT_FIELDS), subject_forms=["<cast id>", "<set id>.<part>", "landmark.left", "landmark.right"]),
        shot_rules={k: dict(type=_type(v), default=v, **({"min": camera.SHOT_RULE_RANGES[k][0], "max": camera.SHOT_RULE_RANGES[k][1]} if k in camera.SHOT_RULE_RANGES else {}))
                    for k, v in C.DEFAULTS["shot_rules"].items()},
        blocking=dict(kinds=list(C.BLOCK_KINDS), fields=list(C.BLOCK_KEYS), poses=list(C.POSES), walk_dur="optional (default distance / natural speed); required with effect",
                      walk_speed={d: dict(natural=round(walk.natural(d), 2), max=round(walk.limit(d), 2), unit="m/s at character height 1.0, average over the walk") for d in C.CHARACTER_DESIGNS}),
        gestures=list(C.GESTURES),
        face={**{k: dict(min=lo, max=hi, designs=list(C.CHARACTER_DESIGNS)) for k, (lo, hi) in C.FACE_RANGES.items()},
              **{k: dict(min=lo, max=hi, designs=["bean"]) for k, (lo, hi) in C.BEAN_FACE_RANGES.items()}},
        character=dict(designs=list(C.CHARACTER_DESIGNS), max_cast=C.MAX_CAST),
        crowd=dict(actions=list(C.CROWD_ACTIONS), spreads=list(C.CROWD_SPREADS)),
        cards=dict(styles=list(C.CARD_STYLES), positions=list(C.CARD_POSITIONS), fields=list(C.KEYS["card"])),
        captions=dict(styles=list(styles["captions"]), line_fields=["display", "alignment", "emphasis"], subtitles=["srt", "vtt"],
                      style=[f"captions.{k}" for k in ("emphasis_color", "emphasis_scale", "highlight_color", "break_before")], fields=["word_highlight"]),
        audio=dict(fields=list(C.DEFAULTS["audio"]), music_cue_fields=list(C.MUSIC_KEYS), sfx_fields=list(C.SFX_KEYS), bed_fields=list(C.BED_KEYS),
                   bed_ambience=list(C.BED_AMBIENCE), pan=dict(min=-1, max=1), line_fields=["gain", "pause_after", "gap_after"],
                   alignment_fields=list(C.ALIGN_KEYS), report="build/audio_report.json",
                   style=[f"audio.{k}" for k in ("duck_depth", "duck_attack", "duck_release", "onset_threshold", "true_peak")]),
        grades=list(styles["grades"]), ambience=list(C.AMBIENCE),
        focus=dict(kinds=list(C.FOCUS_KINDS), cast="<cast id>", set="set:<set id>[.<cam>]"),
        line_fields=list(C.KEYS["line"]), acting=dict(keys=list(C.ACTING_KEYS), schema2_defaults=C.SCHEMA2_STYLE["acting"]),
        world=dict(presets={k: dict(label=v["label"], times=list(v["times"])) for k, v in worlds.items()}, times=list(C.TIMES),
                   landmark_kinds=dict(C.KIND_COLORS)),
        style=style_params(), graphics=graphics.caps(),
        presets=dict(characters={k: dict(label=v["label"], look=v["look"]) for k, v in chars.items()},
                     looks=dict(defaults=C.DEFAULT_LOOK, enums={k: list(v) for k, v in C.LOOK_ENUMS.items()}, colors=list(C.LOOK_COLORS), optional=[*C.OPTIONAL_LOOK, *C.EXTRA_LOOK], skin_tones=list(C.SKIN_TONES),
                                ranges={k: dict(min=lo, max=hi) for k, (lo, hi) in C.LOOK_RANGES.items()})),
        assets=[asset_entry(i) for i in sorted(library.scan()[0].values(), key=lambda i: (i["kind"], i["id"]))],
    )


DEFAULT_SAMPLES = C.DEFAULTS["render"]["samples"]


def text(data):
    """short human overview: one line per section"""
    lines = []
    for k, v in data.items():
        if isinstance(v, list):
            names = [x.get("id") or x.get("type") if isinstance(x, dict) else x for x in v]
            lines.append(f"{k}: {', '.join(map(str, names))}")
        elif isinstance(v, dict):
            lines.append(f"{k}: {', '.join(map(str, v))}")
        else:
            lines.append(f"{k}: {v}")
    return "\n".join(lines) + "\n(full detail: stickman caps --json)"
