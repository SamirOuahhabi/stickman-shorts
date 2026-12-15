import json
import math
import random
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import REPO, build_v2, cli, make_clip, narrated, synth_timeline
from stickman_shorts import config, plan

LOOK = set(config.DEFAULT_LOOK)
FIXTURE = REPO / "tests" / "fixtures" / "purse_scene_v1.json"


def crowd_episode(seed, rng):
    ncast = rng.randint(0, 3)
    cast = {f"c{i}": dict(name=f"C{i}", preset="teal-hoodie") for i in range(ncast)}
    for c in cast.values():
        if rng.random() < 0.3:
            c["x"] = round(rng.uniform(-4, 4), 1)
    spread = rng.choice(["street", "sidewalks", "around"])
    n = rng.randint(1, 20 if spread != "street" else 30)
    return narrated(seed=seed, cast=cast, world=dict(crowd=dict(count=n, spread=spread)),
                    lines=[dict(who="narrator", text="Some words here.")] * 3), spread, n


class V1UnchangedTests(unittest.TestCase):
    def test_purse_debate_scene_json_is_byte_identical(self):
        root = REPO / "examples" / "purse-debate"
        cfg = config.resolve(root)
        who = [ln["who"] for ln in cfg["lines"]]
        lines, frames = synth_timeline([4.1, 5.3, 3.2, 6.8, 4.4, 5.0, 3.9, 2.6], who)
        env = {c["id"]: [round((i % 7) / 7, 3) for i in range(frames)] for c in cfg["cast"]}
        sc = plan.build_scene(cfg, dict(fps=24, frames=frames, duration=frames / 24, lines=lines, env=env))
        sc["render"] = {k: v.replace(str(root), "<root>") if isinstance(v, str) else v for k, v in sc["render"].items()}
        self.assertEqual(json.dumps(sc, sort_keys=True), FIXTURE.read_text())
        for k in ("crowd", "crowd_actions", "world_keys", "narrator"):
            self.assertNotIn(k, sc)


class CrowdPlacementTests(unittest.TestCase):
    def test_invariants_over_many_seeds(self):
        for seed in range(60):
            rng = random.Random(seed)
            raw, spread, n = crowd_episode(seed, rng)
            sc, cfg, tl, warns = build_v2(raw, durs=(3, 3, 3))
            crowd, cast = sc["crowd"], sc["cast"]
            cx = sum(c["x"] for c in cast) / len(cast) if cast else 0.0
            if spread != "around":
                self.assertEqual(len(crowd), n, (seed, warns))
            self.assertEqual(len({m["id"] for m in crowd}), len(crowd))
            for i, m in enumerate(crowd):
                tag = (seed, spread, m["id"])
                self.assertEqual(set(m["look"]), LOOK)
                self.assertTrue(-10 <= m["x"] <= 10 and -1.6 <= m["y"] <= 10.5, tag)
                self.assertFalse(m["y"] < 0.5 and abs(m["x"] - cx) < 3.5, tag)
                for c in cast:
                    self.assertGreaterEqual(math.hypot(m["x"] - c["x"], m["y"]), 1.5, tag)
                for o in crowd[:i]:
                    self.assertGreaterEqual(math.hypot(m["x"] - o["x"], m["y"] - o["y"]), 1.0, tag)
                if spread == "sidewalks":
                    self.assertTrue(-1.6 <= m["y"] <= 1.3 or 8.8 <= m["y"] <= 10.5, tag)
                if spread == "around":
                    self.assertTrue(3 - 0.01 <= math.hypot(m["x"] - cx, m["y"]) <= 7 + 0.01, tag)
                # faces the cast centre within 40 degrees
                want = math.degrees(math.atan2(cx - m["x"], m["y"]))
                self.assertLessEqual(abs((m["facing_deg"] - want + 180) % 360 - 180), 40.1, tag)
                self.assertTrue(0.9 <= m["look"]["build"] <= 1.1 and 0.92 <= m["look"]["height"] <= 1.06)
            for a, b in zip(crowd, crowd[1:]):
                self.assertNotEqual(a["look"], b["look"])

    def test_deterministic_and_seeded(self):
        raw = narrated()
        a = build_v2(raw)[0]["crowd"]
        self.assertEqual(a, build_v2(narrated())[0]["crowd"])
        self.assertNotEqual(a, build_v2(narrated(world=dict(crowd=dict(count=14, seed=99))))[0]["crowd"])
        self.assertNotEqual(a, build_v2(narrated(seed=8))[0]["crowd"])  # default crowd seed follows the episode seed

    def test_looks_option(self):
        sc = build_v2(narrated(world=dict(crowd=dict(count=6, looks="red-coat-bun"))))[0]
        self.assertTrue(all(m["look"]["top"] == "coat" and m["look"]["top_color"] == "#d9503f" for m in sc["crowd"]))
        sc = build_v2(narrated(world=dict(crowd=dict(count=6, looks=["red-coat-bun", "teal-hoodie"]))))[0]
        self.assertEqual([m["look"]["top"] for m in sc["crowd"]], ["coat", "hoodie"] * 3)

    def test_overfull_area_warns(self):
        sc, _, _, warns = build_v2(narrated(world=dict(crowd=dict(count=30, spread="around")), cast={}, lines=[dict(who="narrator", text="Hi there.")]), durs=(3,))
        if len(sc["crowd"]) < 30:
            self.assertTrue(any("extras fit" in w for w in warns))

    def test_empty_street_warning(self):
        sc, _, _, warns = build_v2(narrated(cast={}, world=dict(crowd=dict(count=0)), lines=[dict(who="narrator", text="Hi there.")]), durs=(3,))
        self.assertTrue(any("empty street" in w for w in warns))
        self.assertEqual((sc["cast"], sc["crowd"]), ([], []))
        self.assertEqual(sc["shots"][0]["type"], "overhead")


def beats_scene(beats, count=14, durs=(2, 2, 2, 2), **over):
    return build_v2(narrated(beats=beats, world=dict(crowd=dict(count=count)), **over), durs=durs)


class MovementTests(unittest.TestCase):
    def test_gather_ring_spacing_and_distance(self):
        for seed in range(25):
            sc, cfg, tl, warns = beats_scene([dict(line=2, span=[0, 1], crowd="gather", toward="bob")], count=random.Random(seed).randint(3, 20),
                                             seed=seed, durs=(2, 9, 2, 2))
            (act,) = sc["crowd_actions"]
            ctr = [c["x"] for c in sc["cast"] if c["id"] == "bob"][0]
            self.assertEqual(act["toward"], [ctr, 0.0])
            pts = list(act["targets"].values())
            self.assertEqual(sorted(act["targets"]), act["members"])
            for i, p in enumerate(pts):
                self.assertGreaterEqual(math.hypot(p[0] - ctr, p[1]), 1.6 - 0.01, seed)
                self.assertTrue(math.hypot(p[0] - ctr, p[1]) <= 3.5 + 0.01 or any("widened" in w for w in warns), seed)
                for q in pts[:i]:
                    self.assertGreaterEqual(math.hypot(p[0] - q[0], p[1] - q[1]), 0.9 - 1e-9, seed)
                for c in sc["cast"]:
                    self.assertGreaterEqual(math.hypot(p[0] - c["x"], p[1]), 1.0 - 1e-9)

    def test_gather_without_toward_uses_cast_centre(self):
        sc, *_ = beats_scene([dict(line=2, span=[0, 1], crowd="gather")], durs=(2, 9, 2, 2))
        self.assertEqual(sc["crowd_actions"][0]["toward"], [0.0, 0.0])
        sc, *_ = beats_scene([dict(line=2, span=[0, 1], crowd="gather")], durs=(2, 9, 2, 2), cast={}, lines=[dict(who="narrator", text="Hi there.")] * 4)
        self.assertEqual(sc["crowd_actions"][0]["toward"], [0.0, 0.0])

    def test_scatter_off_screen_share_and_return_home(self):
        sc, cfg, tl, warns = beats_scene([dict(line=2, span=[0, 1], crowd="scatter", share=0.5), dict(line=4, span=[0, 1], crowd="return")],
                                         durs=(2, 12, 2, 12))
        sa, ra = sc["crowd_actions"]
        home = {m["id"]: [m["x"], m["y"]] for m in sc["crowd"]}
        self.assertEqual(len(sa["members"]), 7)
        for m, t in sa["targets"].items():
            self.assertGreater(abs(t[0]), 16)
            self.assertEqual(t[1], home[m][1])  # y kept
        self.assertEqual((ra["action"], ra["members"]), ("return", sa["members"]))  # only those who left walk back
        for m, t in ra["targets"].items():
            self.assertEqual(t, home[m])
        self.assertNotIn("ramp", sa)

    def test_return_with_nobody_away_warns(self):
        sc, _, _, warns = beats_scene([dict(line=2, crowd="return")])
        self.assertEqual(sc["crowd_actions"], [])
        self.assertTrue(any("nobody" in w for w in warns))

    def test_scattered_members_do_not_cheer(self):
        sc, *_ = beats_scene([dict(line=2, span=[0, 1], crowd="scatter"), dict(line=4, span=[0, 1], crowd="cheer")], durs=(2, 12, 2, 4))
        self.assertEqual([a["action"] for a in sc["crowd_actions"]], ["scatter"])  # all left: nobody remains to cheer (warned)

    def test_span_extended_at_walking_speed(self):
        sc, cfg, tl, warns = beats_scene([dict(line=2, span=[0, 0.1], crowd="scatter")], durs=(2, 3, 2, 2))
        act = sc["crowd_actions"][0]
        ln = tl["lines"][1]
        crowd = {m["id"]: m for m in sc["crowd"]}
        far = max(math.hypot(t[0] - crowd[m]["x"], t[1] - crowd[m]["y"]) for m, t in act["targets"].items())
        self.assertGreaterEqual(act["end"] - act["start"], math.ceil(far / plan.WALK_SPEED * 24))
        self.assertGreater(act["end"], ln["start"] + round(0.1 * (ln["end"] - ln["start"])))
        self.assertTrue(any("span extended" in w and "2.2 m/s" in w for w in warns), warns)

    def test_long_enough_span_not_extended(self):
        sc, cfg, tl, warns = beats_scene([dict(line=2, span=[0, 1], crowd="scatter")], durs=(2, 30, 2, 2))
        ln = tl["lines"][1]
        self.assertEqual((sc["crowd_actions"][0]["start"], sc["crowd_actions"][0]["end"]), (ln["start"], ln["end"]))
        self.assertFalse(any("span extended" in w for w in warns))

    def test_simple_actions_and_look(self):
        sc, cfg, tl, _ = beats_scene([dict(line=2, span=[0.2, 0.8], crowd="cheer", share=0.3), dict(line=3, crowd="look", toward="ann"),
                                      dict(line=3, crowd="freeze"), dict(line=4, crowd="point", toward="bob", share=1)])
        cheer, look, freeze, point = sc["crowd_actions"]
        self.assertEqual((cheer["ramp"], len(cheer["members"])), (8, round(0.3 * 14)))
        self.assertEqual((look["start"], look["end"]), (tl["lines"][2]["start"], tl["lines"][2]["start"]))
        self.assertEqual(look["toward"], [-0.6, 0.0])
        self.assertEqual(point["toward"], [0.6, 0.0])
        self.assertNotIn("targets", cheer)
        self.assertEqual(len(freeze["members"]), 14)

    def test_beat_without_crowd_warns(self):
        sc, _, _, warns = beats_scene([dict(line=2, crowd="cheer")], count=0)
        self.assertEqual(sc["crowd_actions"], [])
        self.assertTrue(any("no crowd" in w for w in warns))

    def test_deterministic(self):
        b = [dict(line=2, span=[0, 1], crowd="scatter", share=0.4), dict(line=3, crowd="gather", toward="ann", share=0.6)]
        a, c = beats_scene(b)[0], beats_scene(b)[0]
        a.pop("render"), c.pop("render")  # paths differ per temp dir
        self.assertEqual(json.dumps(a), json.dumps(c))

    def test_positions_follow_actions(self):
        sc, *_ = beats_scene([dict(line=2, span=[0, 1], crowd="scatter")], durs=(2, 12, 2, 2))
        act = sc["crowd_actions"][0]
        home = {m["id"]: (m["x"], m["y"]) for m in sc["crowd"]}
        self.assertEqual(plan.crowd_positions(sc["crowd"], sc["crowd_actions"], act["start"]), home)
        end = plan.crowd_positions(sc["crowd"], sc["crowd_actions"], act["end"])
        self.assertTrue(all(abs(p[0]) > 16 for p in end.values()))


class WorldKeyTests(unittest.TestCase):
    def test_first_key_is_episode_time(self):
        for t in ("afternoon", "dusk", "overcast"):
            sc, cfg, tl, _ = build_v2(narrated(world=dict(time=t, crowd=dict(count=2)), beats=[dict(line=3, span=[0.0, 1.0], world=dict(time="golden"))]))
            wk = sc["world_keys"]
            self.assertEqual((wk[0]["start"], wk[0]["end"]), (0, 0))
            self.assertEqual(wk[0]["time"], config.preset_file("worlds")["suburb"]["times"][t])
            ln = tl["lines"][2]
            self.assertEqual((wk[1]["start"], wk[1]["end"]), (ln["start"], ln["end"]))
            self.assertEqual(wk[1]["time"], config.preset_file("worlds")["suburb"]["times"]["golden"])

    def test_several_beats_sorted(self):
        sc, *_ = build_v2(narrated(beats=[dict(line=4, world=dict(time="dusk")), dict(line=2, world=dict(time="golden"))]))
        self.assertEqual([k["time"]["sun_elevation_deg"] for k in sc["world_keys"]], [42, 14, 6])

    def test_world_beat_without_crowd_still_v2(self):
        sc, *_ = build_v2(narrated(world=dict(crowd=dict(count=0)), beats=[dict(line=2, world=dict(time="dusk"))]))
        self.assertEqual((sc["crowd"], len(sc["world_keys"])), ([], 2))


class CrowdShotTests(unittest.TestCase):
    def test_crowd_shot_has_pos_and_look(self):
        sc, *_ = build_v2(narrated(lines=[dict(who="narrator", text="Hi there.", focus="crowd")] * 4), durs=(4, 4, 4, 4))
        shots = [s for s in sc["shots"] if s["type"] == "crowd"]
        self.assertTrue(shots)
        for s in shots:
            self.assertEqual(len(s["pos"]), 3)
            self.assertEqual(s["pos"][2], 4.5)  # 4.5 m up
            self.assertLessEqual(s["pos"][1], s["look"][1] - 9 + 1e-6)  # at least 9 m back; further when a cast member stands in front
            self.assertEqual(s["pos_end"][0], s["pos"][0] + 1.5)
            crowd_x = [m["x"] for m in sc["crowd"]]
            self.assertTrue(min(crowd_x) <= s["look"][0] <= max(crowd_x))


class ExampleTests(unittest.TestCase):
    def test_this_town_validates_and_plans(self):
        src = REPO / "examples" / "this-town"
        self.assertEqual(config.validate(json.loads((src / "episode.json").read_text())), [])
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "t"
            shutil.copytree(src, root)
            lines = json.loads(cli("lines", root, "--json").stdout)
            self.assertEqual(len(lines), 9)
            self.assertEqual(lines[0]["who"], "narrator")
            clips = []
            for i, d in enumerate([3, 5, 3, 4.5, 4, 5, 5.5, 4, 2.2]):
                make_clip(Path(td) / f"c{i}.wav", tone=d)
                clips.append(f"{i + 1}={Path(td) / f'c{i}.wav'}")
            self.assertEqual(cli("fetch", root, *clips).returncode, 0)
            r = cli("plan", root)
            self.assertEqual(r.returncode, 0, r.stderr)
            sc = json.loads((root / "build" / "scene.json").read_text())
            self.assertEqual(len(sc["crowd"]), 14)
            self.assertEqual({a["action"] for a in sc["crowd_actions"]}, {"cheer", "shrug", "scatter", "return", "gather", "look"})
            self.assertEqual(len(sc["world_keys"]), 3)
            ass = (root / "build" / "captions.ass").read_text()
            for st in ("CardStamp", "CardCorner", "CardCounter"):
                self.assertIn(f"Style: {st},", ass)
            self.assertIn("12 workers", ass)
            self.assertEqual(sc["shots"][0]["type"], "overhead")


if __name__ == "__main__":
    unittest.main()


class SingleCastAndLooksTests(unittest.TestCase):
    def test_facing_by_cast_size(self):
        one = build_v2(narrated(cast=dict(gus=dict(preset="mustard-jacket-beanie")), lines=[dict(who="gus", text="Hi there.")]), durs=(3,))[0]
        self.assertEqual(one["cast"][0]["facing_deg"], 20.0)  # toward the camera (-Y), turned toward screen centre
        right = build_v2(narrated(cast=dict(gus=dict(x=2.0)), lines=[dict(who="gus", text="Hi there.")]), durs=(3,))[0]
        self.assertEqual(right["cast"][0]["facing_deg"], -20.0)
        two = build_v2(narrated())[0]
        self.assertEqual([c["facing_deg"] for c in two["cast"]], [60.0, -60.0])
        three = build_v2(narrated(cast=dict(a={}, b={}, c={}), lines=[dict(who="a", text="Hi there.")]), durs=(3,))[0]
        self.assertEqual([c["facing_deg"] for c in three["cast"]], [60.0, 0.0, -60.0])

    def test_extras_do_not_copy_cast(self):
        for seed in range(20):
            raw = narrated(seed=seed, cast=dict(gus=dict(preset="mustard-jacket-beanie")), world=dict(crowd=dict(count=25)),
                           lines=[dict(who="gus", text="Hi there.")])
            sc = build_v2(raw, durs=(3,))[0]
            cast_top = sc["cast"][0]["look"]["top_color"]
            for m in sc["crowd"]:
                self.assertNotEqual(m["look"]["top_color"], cast_top)
                self.assertFalse(m["look"]["top"] == "jacket" and m["look"]["hat"] == "beanie", seed)
            self.assertTrue(config.preset_file("worlds")["suburb"]["crowd_colors"])
