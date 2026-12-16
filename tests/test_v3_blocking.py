import json
import tempfile
import unittest
from pathlib import Path

from helpers import episode, synth_timeline, write_episode
from stickman_shorts import config, plan

SETS = dict(london=dict(use="teleporter_hall", params=dict(backdrop="civic", label="LONDON")), cabin=dict(use="plane_cabin"))
LINES = [dict(who="ann", text="One one one."), dict(who="bob", text="Two two two."), dict(who="ann", text="Three three."), dict(who="bob", text="Four four.")]


def ep(**over):
    return episode(**{"world": dict(sets=SETS), "lines": LINES, **over})


def errs(raw):
    return config.validate(raw)


def scene_for(raw, shots=None):
    raw = dict(raw, **({"shots": shots} if shots else {}))
    with tempfile.TemporaryDirectory() as d:
        cfg = config.resolve(write_episode(d, raw))
    lines, frames = synth_timeline([3, 3, 3, 3], [ln["who"] for ln in cfg["lines"]])
    env = {c["id"]: [0.0] * frames for c in cfg["cast"]}
    return plan.build_scene(cfg, dict(fps=24, frames=frames, duration=frames / 24, lines=lines, env=env))


class ValidationTests(unittest.TestCase):
    def has(self, raw, text):
        e = errs(raw)
        self.assertTrue(any(text in x for x in e), (text, e))

    def test_valid_episode(self):
        self.assertEqual(errs(ep(blocking=[dict(at="line:2", place=dict(ann="london.booth_front")),
                                           dict(at="line:2+10%", walk=dict(ann="london.booth_inside"), dur=1.4)])), [])

    def test_world_sets(self):
        self.has(episode(world=dict(sets=dict(x=dict(use="nope")))), "unknown library set")
        self.has(episode(world=dict(sets=dict(x=dict(use="teleporter_hall", params=dict(backdrop="moon"))))), "backdrop")
        self.has(episode(world=dict(sets=dict(x=dict(use="teleporter_hall", params=dict(zzz=1))))), "unknown param")
        self.has(episode(world=dict(sets=dict(street=dict(use="plane_cabin")))), "reserved")
        self.has(episode(world=dict(sets=dict(y=dict(use="street")))), "street cannot be used")

    def test_blocking_refs(self):
        self.has(ep(blocking=[dict(at="line:1", place=dict(ann="paris.x"))]), "unknown set")
        self.has(ep(blocking=[dict(at="line:1", place=dict(ann="london.nowhere"))]), "unknown mark")
        self.has(ep(blocking=[dict(at="line:1", place=dict(zed="london.entry_a"))]), "unknown cast id")
        self.has(ep(blocking=[dict(at="line:1", effect="nope", on="ann", dur=1)]), "unknown effect")
        self.has(ep(blocking=[dict(at="line:1", effect="teleport_out", on="ann")]), "dur")
        self.has(ep(blocking=[dict(at="line:1", effect="teleport_out", on="ann", dur=1, params=dict(color="red"))]), "colour")

    def test_walk_across_sets(self):
        self.has(ep(blocking=[dict(at="line:1", place=dict(ann="london.entry_a")), dict(at="line:2", walk=dict(ann="cabin.seat_aisle"), dur=2)]), "cannot cross sets")

    def test_hidden_character(self):
        base = dict(at="line:1", place=dict(ann=None))
        self.has(ep(blocking=[base, dict(at="line:2", walk=dict(ann="street.home"), dur=2)]), "hidden")
        self.has(ep(blocking=[base, dict(at="line:2", pose=dict(ann="sit"))]), "hidden")
        self.has(ep(blocking=[base, dict(at="line:2", effect="teleport_out", on="ann", dur=1)]), "hidden")
        self.assertEqual(errs(ep(blocking=[base, dict(at="line:2", effect="teleport_in", on="ann", dur=1)])), [])  # reveals

    def test_shots(self):
        self.has(ep(shots=[dict(at="line:1", type="set", set="paris")]), "unknown set")
        self.has(ep(shots=[dict(at="line:1", type="set", set="london", cam="nope")]), "unknown cam")
        self.has(ep(shots=[dict(at="line:1", type="set")]), "required for set shots")
        self.has(ep(shots=[dict(at="line:1", type="crowd", set="london")]), "street-only")
        self.has(ep(shots=[dict(at="line:1", type="cu", on="ann", cam="booth")]), "only valid on type set")

    def test_non_string_set_and_cam(self):
        self.has(ep(shots=[dict(at="line:1", type="set", set=["a"])]), "must be strings")
        self.has(ep(shots=[dict(at="line:1", type="set", set="london", cam=3)]), "must be strings")
        self.has(ep(shots=[dict(at="line:1", type="cu", on="ann", set=["a"])]), "must be strings")

    def test_focus(self):
        raw = ep(narrator=dict(name="N"), lines=[dict(who="narrator", text="Hello there.", focus="set:london.booth"), dict(who="ann", text="Hi.")])
        self.assertEqual(errs(raw), [])
        raw["lines"][0]["focus"] = "set:london.nope"
        self.has(raw, "unknown cam")

    def test_hides_flag(self):
        from stickman_shorts import library
        base = dict(id="x", kind="effect", version=1, label="l", tags=[], params={})
        self.assertEqual(library.validate_meta(dict(base, hides=True), "effect", "x"), [])
        self.assertTrue(library.validate_meta(dict(base, hides=True, reveals=True), "effect", "x"))


class PlanTests(unittest.TestCase):
    def test_v2_has_no_v3_keys(self):
        sc = scene_for(episode(lines=LINES))
        for k in ("sets", "blocking", "visibility"):
            self.assertNotIn(k, sc)
        self.assertTrue(all("set" not in s for s in sc["shots"]))

    def test_sets_blocking_and_shots(self):
        raw = ep(blocking=[dict(at="line:2", place=dict(ann="london.booth_front")),
                           dict(at="line:2+10%", walk=dict(ann="london.booth_inside"), dur=1.4),
                           dict(at="line:2+50%", effect="teleport_out", on="ann", dur=0.9),
                           dict(at="line:3", place=dict(bob="cabin.seat_window"), pose=dict(bob="sit")),
                           dict(at="line:4", place=dict(ann="street.home", bob="street.home"), pose=dict(bob="stand"))],
                 shots=[dict(at="line:2", type="set", set="london", cam="booth"), dict(at="line:2+80%", type="cu", on="ann"),
                        dict(at="line:3", type="set", set="cabin")])
        sc = scene_for(raw)
        self.assertEqual([s["id"] for s in sc["sets"]], ["street", "london", "cabin"])
        self.assertEqual([s["origin"] for s in sc["sets"]], [[0, 0, 0], [1000, 0, 0], [2000, 0, 0]])
        self.assertEqual(set(sc["sets"][0]["params"]), {"layout", "landmarks"})
        self.assertEqual(sc["sets"][1]["params"]["accent"], "#5fd3e6")  # defaults resolved
        b = sc["blocking"]
        self.assertEqual(b[0]["place"], {"ann": ["london", "booth_front"]})
        self.assertEqual(b[1]["end"] - b[1]["frame"], round(1.4 * 24))
        self.assertEqual((b[2]["effect"], b[2]["on"]), ("teleport_out", "ann"))
        self.assertTrue(all("set" in s for s in sc["shots"]))
        s0, s1, s2 = [s for s in sc["shots"] if s["start"] > 0][:3]
        self.assertEqual((s0["set"], s0["cam"]), ("london", "booth"))
        self.assertEqual((s1["type"], s1["set"], s1["cast"]), ("cu", "london", []))  # ann is hidden by teleport_out by then
        self.assertEqual(s2["set"], "cabin")
        self.assertIn([0, 1], sc["visibility"]["ann"])
        self.assertTrue(any(w for w in plan.audit(sc, dict(), dict(lines=[])) if "nobody is in set london" in w))

    def test_auto_cuts_to_the_new_set(self):
        raw = ep(blocking=[dict(at="line:2", place=dict(ann="london.booth_front")), dict(at="line:4", place=dict(ann="street.home"))])
        sc = scene_for(raw)
        sets = [(s["type"], s["set"]) for s in sc["shots"]]
        self.assertIn(("set", "london"), sets)
        self.assertIn(("set", "street"), sets)
        self.assertTrue(all("set" in s for s in sc["shots"]))
        self.assertNotIn("landmark", [s["type"] for s in sc["shots"] if s["set"] == "london"])

    def test_close_set_cuts_are_kept(self):
        # the london cut is truncated to 1 s by the next cut: shorter than min_len but longer than 0.6 s, so it stays
        raw = ep(blocking=[dict(at="line:2+10%", place=dict(ann="london.entry_a")), dict(at="line:2+45%", place=dict(ann="street.home"))])
        sc = scene_for(raw)
        london = [s for s in sc["shots"] if s["set"] == "london"]
        self.assertTrue(london and london[0]["type"] == "set", sc["shots"])
        self.assertTrue(all("_cut" not in s for s in sc["shots"]))

    def test_visibility_rules(self):
        raw = ep(blocking=[dict(at="line:2", place=dict(ann=None)), dict(at="line:3", place=dict(ann="london.booth_inside"), effect="teleport_in", on="ann", dur=1)])
        sc = scene_for(raw)
        self.assertEqual([v for _, v in sc["visibility"]["ann"]], [1, 0, 1])  # visible, hidden at the place, revealed at the effect's end

    def test_street_only_shot_in_set_is_an_error(self):
        raw = ep(blocking=[dict(at="line:2", place=dict(ann="london.booth_front", bob="london.booth_side"))],
                 shots=[dict(at="line:2+10%", type="overhead")])
        sc = scene_for(raw)  # overhead is a street shot of the street: fine
        self.assertEqual([s["set"] for s in sc["shots"] if s["type"] == "overhead"], ["street"])
        raw["shots"] = [dict(at="line:2+10%", type="landmark", on="ann", target="landmark.left")]
        with self.assertRaises(config.CliError):
            scene_for(raw)

    def test_table_has_set_column(self):
        sc = scene_for(ep(blocking=[dict(at="line:2", place=dict(ann="london.booth_front"))]))
        self.assertIn("set", plan.shot_table(sc).splitlines()[0])


if __name__ == "__main__":
    unittest.main()
