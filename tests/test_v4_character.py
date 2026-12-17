"""Character designs (SPEC 3): style.character, the bean face keys, hair_color, a cast of up to 6. No Blender."""
import json
import tempfile
import unittest

from helpers import episode, synth_timeline, write_episode
from stickman_shorts import caps, config, plan, segments

WHO = ["ann", "bob", "ann", "bob"]
EXTRA = dict(engine="e1", assets={}, blender="Blender 5.0.1")


def ep(**over):
    return episode(**{"lines": [dict(who=w, text="Some words here.") for w in WHO], **over})


def errs(raw):
    return config.validate(raw)


def scene_of(raw):
    with tempfile.TemporaryDirectory() as d:
        cfg = config.resolve(write_episode(d, raw))
    lines, frames = synth_timeline([10] * len(raw["lines"]), [ln["who"] for ln in raw["lines"]])
    env = {c["id"]: [0.0] * frames for c in cfg["cast"]}
    return plan.build_scene(cfg, dict(fps=24, frames=frames, duration=frames / 24, lines=lines, env=env)), cfg


def cast_of(n):
    return {f"c{i}": dict(name=f"C{i}") for i in range(n)}


class StyleCharacterTests(unittest.TestCase):
    def test_defaults_and_values(self):
        self.assertEqual(config.STYLE_DEFAULTS["character"], dict(design="classic", face="round", extras_mute=0.5))
        for d in ("classic", "bean"):
            self.assertEqual(errs(ep(style=dict(character=dict(design=d)))), [], d)
        for fc in config.CHARACTER_FACES:
            self.assertEqual(errs(ep(style=dict(character=dict(design="bean", face=fc)))), [], fc)
        self.assertTrue(any("must be one of round, dot, soft, pill" in e for e in errs(ep(style=dict(character=dict(face="oval"))))))
        self.assertEqual(errs(ep(style=dict(character=dict(extras_mute=0)))), [])
        self.assertEqual(errs(ep(style=dict(character=dict(extras_mute=1)))), [])

    def test_rejected_values(self):
        for bad in (dict(design="round"), dict(design=1), dict(extras_mute=1.5), dict(extras_mute=-0.1), dict(extras_mute="a"), dict(extras_mute=True),
                    dict(face="bean")):
            self.assertTrue(any(e.startswith("style.character.") for e in errs(ep(style=dict(character=bad)))), bad)
        self.assertTrue(any(e.startswith("style.character:") for e in errs(ep(style=dict(character="bean")))))

    def test_hair_and_skin_color_are_optional_look_fields(self):
        for k in config.OPTIONAL_LOOK:
            self.assertNotIn(k, config.DEFAULT_LOOK)  # classic scene.json must not gain a key
            look = lambda v: ep(cast=dict(ann=dict(look={k: v}), bob={}))
            self.assertEqual(errs(look("#332211")), [])
            self.assertEqual(errs(look(None)), [])
            self.assertTrue(any(f"look.{k}" in e for e in errs(look("brown"))))
            sc, _ = scene_of(ep(cast=dict(ann=dict(look={k: "#332211"}), bob={})))
            self.assertEqual(sc["cast"][0]["look"][k], "#332211")
            self.assertNotIn(k, scene_of(ep())[0]["cast"][0]["look"])  # only when set

    def test_classic_warns_about_bean_only_looks(self):
        raw = ep(cast=dict(ann=dict(look=dict(hair_color="#332211", skin_color="#8d5a3b")), bob={}))
        self.assertEqual(len(config.warnings(raw)), 2)
        self.assertEqual(config.warnings(dict(raw, style=dict(character=dict(design="bean")))), [])
        self.assertEqual(config.warnings(ep(cast=dict(ann=dict(look=dict(hair_color=None)), bob={}))), [])

    def test_bean_extras_get_skin_tones_classic_none(self):
        raw = ep(world=dict(crowd=dict(count=12, seed=3)))
        classic, _ = scene_of(raw)
        bean, _ = scene_of(dict(raw, style=dict(character=dict(design="bean"))))
        self.assertTrue(all("skin_color" not in m["look"] for m in classic["crowd"]))
        tones = {m["look"]["skin_color"] for m in bean["crowd"]}
        self.assertTrue(len(tones) > 1 and tones <= set(config.SKIN_TONES))
        self.assertEqual([m["look"]["top_color"] for m in classic["crowd"]], [m["look"]["top_color"] for m in bean["crowd"]])  # the rest of the draw is the same


class OptionalLookTests(unittest.TestCase):
    """the spiky hair, beard, headphones, open shirt and pattern: optional, validated, and nothing changes without them"""
    def look(self, **v):
        return ep(cast=dict(ann=dict(look=v), bob={}))

    def test_accepted_and_only_in_the_scene_when_set(self):
        full = dict(top="shirt", hair="spiky", beard="short", headphones="#4aa3df", undershirt="#d8402f", pattern="splash", pattern_colors=["#8f5bd6", "#f2d22e"])
        self.assertEqual(errs(self.look(**full)), [])
        self.assertEqual(errs(self.look(headphones=None, undershirt=None, pattern_colors=None)), [])
        got = scene_of(self.look(**full))[0]["cast"][0]["look"]
        self.assertEqual({k: got[k] for k in full}, full)
        worn = dict(full, beard="strap", headphones_on="ears")
        self.assertEqual(errs(self.look(**worn)), [])
        self.assertEqual(scene_of(self.look(**worn))[0]["cast"][0]["look"]["headphones_on"], "ears")
        self.assertFalse(set(config.EXTRA_LOOK) & (set(config.DEFAULT_LOOK) | set(scene_of(ep())[0]["cast"][0]["look"])))

    def test_rejected_values(self):
        for k, bad in (("beard", "long"), ("hair", "mohawk"), ("pattern", "dots"), ("headphones", "blue"), ("headphones", True), ("headphones_on", "head"), ("undershirt", "red"),
                       ("pattern_colors", []), ("pattern_colors", "#112233"), ("pattern_colors", ["#112233", "red"]), ("pattern_colors", ["#112233"] * 9)):
            self.assertTrue(any(f"look.{k}" in e for e in errs(self.look(**{k: bad}))), (k, bad))

    def test_classic_warns_about_a_beard(self):
        raw = self.look(beard="short")
        self.assertTrue(any("look.beard" in w for w in config.warnings(raw)))
        self.assertEqual(config.warnings(dict(raw, style=dict(character=dict(design="bean")))), [])
        self.assertEqual(config.warnings(self.look(beard="none", headphones="#4aa3df")), [])


class FaceKeyTests(unittest.TestCase):
    def face(self, **f):
        return ep(beats=[dict(line=1, who="ann", face=f)])

    def test_every_key_accepts_its_range_and_rejects_beyond(self):
        for k, (lo, hi) in config.BEAN_FACE_RANGES.items():
            for v in (lo, hi):
                self.assertEqual(errs(self.face(**{k: v})), [], (k, v))
            for v in (lo - 0.01, hi + 0.01, "x", True):
                self.assertTrue(any(f"face.{k}" in e for e in errs(self.face(**{k: v}))), (k, v))

    def test_unknown_key_is_still_an_error(self):
        self.assertTrue(any("face.gaze" in e and "unknown field" in e for e in errs(self.face(gaze=0.5))))
        self.assertTrue(any("beats[0].face" in e for e in errs(self.face())))

    def test_classic_warns_bean_does_not(self):
        raw = self.face(gaze_x=0.5, brow=0.2, mouth_open=0.3)
        w = config.warnings(raw)
        self.assertEqual(len(w), 2, w)
        self.assertTrue(all("ignored by the classic design" in x for x in w))
        self.assertEqual(errs(raw), [])  # never an error: one file can switch designs
        self.assertEqual(config.warnings(dict(raw, style=dict(character=dict(design="bean")))), [])
        self.assertEqual(config.warnings(self.face(brow=0.2, eyes=1.1, smile=0.3)), [])  # the old keys are fine on both

    def test_face_keys_reach_scene_json(self):
        sc, _ = scene_of(self.face(gaze_x=-1, lid_l=0.5))
        self.assertEqual((sc["faces"][0]["gaze_x"], sc["faces"][0]["lid_l"], sc["faces"][0]["brow"]), (-1, 0.5, 0.0))


class CastLimitTests(unittest.TestCase):
    def test_six_accepted_seven_rejected(self):
        self.assertEqual(errs(ep(cast=cast_of(6), lines=[dict(who="c0", text="Hi there.")])), [])
        e = errs(ep(cast=cast_of(7), lines=[dict(who="c0", text="Hi there.")]))
        self.assertTrue(any(x.startswith("cast:") and "1 to 6" in x for x in e), e)

    def test_default_placement_of_six_does_not_overlap(self):
        raw = ep(cast=cast_of(6), lines=[dict(who="c0", text="Hi there.")])
        sc, cfg = scene_of(raw)
        xs = sorted(c["x"] for c in sc["cast"])
        self.assertEqual(len(set(xs)), 6)
        self.assertAlmostEqual(sum(xs) / 6, 0.0, places=6)
        # bean is the wider design: shoulders 0.2 * build 1.2 + arm 0.07 each side, a swinging arm another 0.25 -> 0.9 m footprint
        self.assertTrue(all(b - a >= 1.2 - 1e-9 for a, b in zip(xs, xs[1:])), xs)
        self.assertEqual(len(set(cfg["captions"]["colors"].values())), 6)

    def test_narrator_allows_zero_to_six(self):
        raw = dict(title="t", narrator=dict(name="N"), cast=cast_of(6), lines=[dict(who="narrator", text="Hi there.")])
        self.assertEqual(errs(raw), [])


class SceneAndCacheTests(unittest.TestCase):
    def test_classic_scene_json_has_no_character_key(self):
        base, _ = scene_of(ep())
        self.assertNotIn("character", base.get("style", {}))
        explicit, _ = scene_of(ep(style=dict(character=dict(design="classic", extras_mute=0.9))))
        paths = lambda sc: dict(sc, render={k: v for k, v in sc["render"].items() if k not in ("frames_dir", "stills_dir", "blend")})  # temp dirs differ
        self.assertEqual(json.dumps(paths(explicit), sort_keys=True), json.dumps(paths(base), sort_keys=True))

    def test_bean_is_in_scene_json_and_changes_the_segment_key(self):
        base, _ = scene_of(ep())
        bean, _ = scene_of(ep(style=dict(character=dict(design="bean"))))
        self.assertEqual(bean["style"]["character"], dict(design="bean", face="round", extras_mute=0.5))
        self.assertNotEqual(segments.keys_of(base, EXTRA), segments.keys_of(bean, EXTRA))
        dot, _ = scene_of(ep(style=dict(character=dict(design="bean", face="dot"))))
        self.assertEqual(dot["style"]["character"]["face"], "dot")
        self.assertNotEqual(segments.keys_of(dot, EXTRA), segments.keys_of(bean, EXTRA))
        muted, _ = scene_of(ep(style=dict(character=dict(design="bean", extras_mute=0.2))))
        self.assertNotEqual(segments.keys_of(muted, EXTRA), segments.keys_of(bean, EXTRA))

    def test_schema2_classic_is_unchanged_too(self):
        raw = ep(engine=dict(schema=2, requires="4.0.0"), shots=[dict(at=0, type="wide")])
        sc, _ = scene_of(raw)
        self.assertNotIn("character", sc["style"])


class CapsTests(unittest.TestCase):
    def test_caps_lists_designs_and_face_keys(self):
        c = caps.build()
        self.assertEqual(c["character"], dict(designs=["classic", "bean"], max_cast=6))
        self.assertEqual(c["style"]["character.design"]["enum"], ["classic", "bean"])
        self.assertEqual(c["style"]["character.design"]["default"], "classic")
        self.assertEqual(c["style"]["character.face"]["enum"], ["round", "dot", "soft", "pill"])
        self.assertEqual(c["style"]["character.face"]["default"], "round")
        self.assertEqual(c["style"]["character.extras_mute"]["default"], 0.5)
        for k in config.BEAN_FACE_RANGES:
            self.assertEqual(c["face"][k]["designs"], ["bean"], k)
        for k in config.FACE_RANGES:
            self.assertEqual(c["face"][k]["designs"], ["classic", "bean"], k)
        self.assertIn("hair_color", c["presets"]["looks"]["colors"])
        self.assertIn("skin_color", c["presets"]["looks"]["colors"])
        self.assertEqual(c["presets"]["looks"]["skin_tones"], list(config.SKIN_TONES))


if __name__ == "__main__":
    unittest.main()
