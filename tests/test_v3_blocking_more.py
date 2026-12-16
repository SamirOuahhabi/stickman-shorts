import shutil
import tempfile
import unittest

from helpers import episode, synth_timeline, write_episode
from stickman_shorts import config, library, plan

SETS = dict(london=dict(use="teleporter_hall", params=dict(backdrop="civic", label="LONDON")),
            gate=dict(use="airport_gate"), cabin=dict(use="plane_cabin"), nyc=dict(use="teleporter_hall"))
SETMAP = {"street": "street", **{k: v["use"] for k, v in SETS.items()}}
LINES = [dict(who="ann", text="One one one."), dict(who="bob", text="Two two two."), dict(who="ann", text="Three three."), dict(who="bob", text="Four four.")]
TL, FRAMES = synth_timeline([3, 3, 3, 3], ["ann", "bob", "ann", "bob"])  # line starts 14, 94, 174, 254; each 72 frames long
IDX = library.scan()[0]


def ep(**over):
    return episode(**{"world": dict(sets=SETS), "lines": LINES, **over})


def errs(raw):
    return config.validate(raw)


def track(blk, strict=True):
    return config.blocking_track(blk, ["ann", "bob"], SETMAP, IDX, TL, 24, strict=strict)


def scene_for(raw):
    with tempfile.TemporaryDirectory() as d:
        cfg = config.resolve(write_episode(d, raw))
    lines, frames = synth_timeline([3, 3, 3, 3], [ln["who"] for ln in cfg["lines"]])
    env = {c["id"]: [0.0] * frames for c in cfg["cast"]}
    return plan.build_scene(cfg, dict(fps=24, frames=frames, duration=frames / 24, lines=lines, env=env))


class Base(unittest.TestCase):
    def has(self, raw, text):
        e = errs(raw)
        self.assertTrue(any(text in x for x in e), (text, e))

    def tr_err(self, blk, text):
        e = track(blk)[1]
        self.assertTrue(any(text in x for x in e), (text, e))


class OpeningPictureTests(Base):
    def frames(self, blk):
        tr, e = track(blk)
        self.assertEqual(e, [])
        return [x["frame"] for x in tr.entries]

    def test_place_and_pose_at_line_1_land_on_frame_0(self):
        self.assertEqual(self.frames([dict(at="line:1", place=dict(ann="london.booth_front")), dict(at="line:1", pose=dict(ann="sit"))]), [0, 0])
        tr, _ = track([dict(at="line:1", place=dict(ann="london.booth_front"))])
        self.assertTrue(tr.visible_at("ann", 0))
        self.assertEqual(tr.set_at("ann", 0), "london")

    def test_what_keeps_its_cue(self):
        start = TL[0]["start"] - 3  # line 1 minus the default preroll
        self.assertEqual(self.frames([dict(at="line:1", place=dict(ann=None))]), [start])  # a hide
        self.assertEqual(self.frames([dict(at="line:1", walk=dict(ann="street.home"), dur=1)]), [start])
        self.assertEqual(self.frames([dict(at="line:1+10%", place=dict(ann="london.booth_front"))])[0] > start, True)  # not a bare line:1
        self.assertEqual(self.frames([dict(at="line:1", place=dict(ann="london.booth_inside"), effect="teleport_in", on="ann", dur=1)]), [start, start])
        arrive = [dict(at="line:1", place=dict(ann="london.booth_inside")), dict(at="line:1", effect="teleport_in", on="ann", dur=1)]
        self.assertEqual(self.frames(arrive), [start, start])  # the effect in its own entry: nobody stands in the booth before they teleport in
        swap = [dict(at="line:1", place=dict(ann=None)), dict(at="line:1", place=dict(ann="london.booth_front"))]
        self.assertEqual(self.frames(swap), [start, start])  # same cue: list order holds, the later place wins
        self.assertTrue(track(swap)[0].visible_at("ann", start + 5))
        self.assertEqual(self.frames([dict(at="line:1", place=dict(bob="london.booth_side")), *arrive]), [0, start, start])  # the others still open the picture
        self.assertEqual(self.frames([dict(at=0, place=dict(ann=None)), dict(at="line:1", place=dict(ann="london.booth_front"))]), [0, start])  # an earlier explicit state at 0 stays first
        self.assertEqual(self.frames([dict(at=0.3, place=dict(ann=None)), dict(at="line:1", place=dict(ann="london.booth_front"))]), [7, start])  # earlier explicit state


class VisibilityTests(Base):
    def test_place_null_hides_and_place_mark_reveals(self):
        tr, e = track([dict(at=100, place=dict(ann=None)), dict(at=200, place=dict(ann="london.entry_a"))])
        self.assertEqual(e, [])
        self.assertEqual(tr.scale_keys("ann"), [[0, 1], [round(100 * 24), 0], [round(200 * 24), 1]])
        self.assertEqual(tr.scale_keys("bob"), [])

    def test_place_with_reveals_effect_stays_hidden_until_effect_ends(self):
        tr, e = track([dict(at="line:1", place=dict(ann=None)),
                       dict(at="line:2", place=dict(ann="london.booth_inside"), effect="teleport_in", on="ann", dur=1)])
        self.assertEqual(e, [])
        f = TL[1]["start"] - 3
        end = f + 24
        self.assertFalse(tr.visible_at("ann", f + 1))
        self.assertFalse(tr.visible_at("ann", end - 1))
        self.assertTrue(tr.visible_at("ann", end))
        self.assertEqual(tr.set_at("ann", f + 1), "london")
        self.assertEqual([v for _, v in tr.scale_keys("ann")], [1, 0, 1])  # hidden at the place, shown at the effect end

    def test_reveals_effect_on_visible_character_shows_at_end(self):
        tr, e = track([dict(at=10, effect="teleport_in", on="ann", dur=1)])
        self.assertEqual(e, [])
        self.assertFalse(tr.visible_at("ann", 240 + 23))
        self.assertTrue(tr.visible_at("ann", 240 + 24))

    def test_reveals_effect_hides_one_frame_before_start(self):
        tr, _ = track([dict(at=10, effect="teleport_in", on="ann", dur=1)])
        self.assertFalse(tr.visible_at("ann", 10 * 24 - 1))
        self.assertTrue(tr.visible_at("ann", 10 * 24 - 2))

    def test_hides_effect_leaves_hidden(self):
        tr, e = track([dict(at=10, effect="teleport_out", on="ann", dur=1)])
        self.assertEqual(e, [])
        self.assertTrue(tr.visible_at("ann", 240 + 23))
        self.assertFalse(tr.visible_at("ann", 240 + 24))
        self.assertFalse(tr.visible_at("ann", 5000))

    def test_non_revealing_effect_visible_character_ok(self):
        self.assertEqual(track([dict(at=10, effect="teleport_scan", on="ann", dur=1)])[1], [])

    def test_hidden_character_errors(self):
        hid = dict(at=5, place=dict(ann=None))
        self.tr_err([hid, dict(at=6, walk=dict(ann="street.home"), dur=1)], "hidden")
        self.tr_err([hid, dict(at=6, pose=dict(ann="sit"))], "hidden")
        self.tr_err([hid, dict(at=6, effect="teleport_scan", on="ann", dur=1)], "hidden")
        self.tr_err([dict(at=5, effect="teleport_out", on="ann", dur=1), dict(at=8, pose=dict(ann="sit"))], "hidden")

    def test_overlapping_effects_error(self):
        self.tr_err([dict(at=10, effect="teleport_scan", on="ann", dur=2), dict(at=11, effect="teleport_scan", on="ann", dur=2)], "overlaps")

    def test_adjacent_and_other_character_effects_ok(self):
        self.assertEqual(track([dict(at=10, effect="teleport_scan", on="ann", dur=1), dict(at=11, effect="teleport_scan", on="ann", dur=1),
                                dict(at=10, effect="teleport_scan", on="bob", dur=1)])[1], [])

    def test_same_frame_entries_apply_in_list_order(self):
        tr, e = track([dict(at=5, place=dict(ann=None)), dict(at=5, place=dict(ann="london.entry_a"))])
        self.assertEqual(e, [])
        self.assertTrue(tr.visible_at("ann", 5 * 24))
        tr, e = track([dict(at=5, place=dict(ann="london.entry_a")), dict(at=5, place=dict(ann=None))])
        self.assertFalse(tr.visible_at("ann", 5 * 24))
        # a pose after a hide on the same frame is an error, before the hide it is fine
        self.assertEqual(track([dict(at=5, pose=dict(ann="sit")), dict(at=5, place=dict(ann=None))])[1], [])
        self.tr_err([dict(at=5, place=dict(ann=None)), dict(at=5, pose=dict(ann="sit"))], "hidden")

    def test_entries_out_of_list_order_are_replayed_in_cue_order(self):
        # the hide is listed first but cued later: the pose at 5 s is legal
        self.assertEqual(track([dict(at=9, place=dict(ann=None)), dict(at=5, pose=dict(ann="sit"))])[1], [])
        self.tr_err([dict(at=5, pose=dict(ann="sit")), dict(at=2, place=dict(ann=None))], "hidden")


class CueTests(Base):
    def frames(self, blk):
        return [e["frame"] for e in track(blk)[0].entries]

    def test_cue_forms(self):
        l2 = TL[1]
        self.assertEqual(self.frames([dict(at="line:2", pose=dict(ann="sit"))]), [l2["start"] - round(0.12 * 24)])
        self.assertEqual(self.frames([dict(at="line:2+50%", pose=dict(ann="sit"))]), [l2["start"] + round(0.5 * (l2["end"] - l2["start"]))])
        self.assertEqual(self.frames([dict(at="line:2+1s", pose=dict(ann="sit"))]), [l2["start"] + 24])
        self.assertEqual(self.frames([dict(at=2.5, pose=dict(ann="sit"))]), [60])

    def test_bad_cues(self):
        for at in ("line:9", "line:0", "later", "line:2+x%", None, True):
            self.assertTrue(any("bad cue" in x for x in track([dict(at=at, pose=dict(ann="sit"))])[1]), at)

    def test_negative_seconds_clamp_to_zero(self):
        self.assertEqual(self.frames([dict(at=-3, pose=dict(ann="sit"))]), [0])

    def test_entries_sorted_by_cue_not_list_order(self):
        fr = self.frames([dict(at="line:3", pose=dict(ann="sit")), dict(at="line:1", pose=dict(ann="stand"))])
        self.assertEqual(fr, sorted(fr))
        tr = track([dict(at="line:3", pose=dict(ann="sit")), dict(at="line:1", pose=dict(ann="stand"))])[0]
        self.assertEqual(tr.pose_at("ann", TL[2]["start"] + 5), "sit")
        self.assertEqual(tr.pose_at("ann", TL[0]["start"] + 5), "stand")

    def test_non_strict_validation_catches_bad_cue_via_validate(self):
        self.has(ep(blocking=[dict(at="line:9", pose=dict(ann="sit"))]), "bad cue")

    def test_mixed_numeric_and_line_cues_validate(self):
        self.assertEqual(errs(ep(blocking=[dict(at=1.0, place=dict(ann=None)), dict(at="line:2", place=dict(ann="london.entry_a"))])), [])


class WalkTests(Base):
    def test_walk_same_set_ok(self):
        self.assertEqual(track([dict(at=1, place=dict(ann="london.entry_a")), dict(at=2, walk=dict(ann="london.booth_front"), dur=2)])[1], [])

    def test_walk_across_sets_errors(self):
        self.tr_err([dict(at=1, place=dict(ann="london.entry_a")), dict(at=2, walk=dict(ann="nyc.entry_a"), dur=2)], "cannot cross sets")
        self.tr_err([dict(at=2, walk=dict(ann="london.entry_a"), dur=2)], "cannot cross sets")  # from the street

    def test_walk_on_street_home(self):
        self.assertEqual(track([dict(at=2, walk=dict(ann="street.home"), dur=2)])[1], [])

    def test_walk_dur(self):
        w = lambda **k: [dict(at=1, walk=dict(ann="street.home"), **k)]
        self.assertEqual(track(w())[1], [])  # optional: the engine picks the time from the distance
        self.assertNotIn("end", track(w())[0].entries[0])
        self.tr_err(w(dur=0), "dur")
        self.tr_err(w(dur=-1), "dur")
        self.tr_err(w(dur="2"), "dur")

    def test_walk_end_frame(self):
        tr, _ = track(w := [dict(at=1, walk=dict(ann="street.home"), dur=1.5)])
        self.assertEqual(tr.entries[0]["end"] - tr.entries[0]["frame"], 36)

    def test_walk_and_effect_in_one_entry_rejected(self):
        self.tr_err([dict(at=1, walk=dict(ann="street.home"), effect="teleport_scan", on="ann", dur=1)], "two entries")

    def test_dur_without_walk_or_effect(self):
        self.tr_err([dict(at=1, pose=dict(ann="sit"), dur=1)], "only valid")


class PoseTests(Base):
    def test_pose_persists_across_place(self):
        tr, e = track([dict(at=1, pose=dict(ann="sit")), dict(at=2, place=dict(ann="london.entry_a")), dict(at=3, place=dict(ann="street.home"))])
        self.assertEqual(e, [])
        for f in (24, 60, 100):
            self.assertEqual(tr.pose_at("ann", f), "sit")
        tr, _ = track([dict(at=1, pose=dict(ann="sit")), dict(at=2, place=dict(ann="london.entry_a")), dict(at=3, pose=dict(ann="stand"))])
        self.assertEqual(tr.pose_at("ann", 100), "stand")
        self.assertEqual(tr.pose_at("bob", 100), "stand")

    def test_pose_value_and_cast_validation(self):
        self.tr_err([dict(at=1, pose=dict(ann="lie"))], "stand or sit")
        self.tr_err([dict(at=1, pose=dict(zed="sit"))], "unknown cast id")


class ParamsTests(Base):
    def test_param_errors(self):
        mk = lambda **p: episode(world=dict(sets=dict(x=dict(use="teleporter_hall", params=p))))
        self.has(mk(zzz=1), "unknown param")
        self.has(mk(backdrop="moon"), "backdrop")
        self.has(mk(label=5), "label")
        self.has(mk(accent="red"), "accent")
        self.assertEqual(errs(mk(backdrop="tower", label="NYC", accent="#112233")), [])

    def test_error_path_names_the_set(self):
        e = errs(episode(world=dict(sets=dict(x=dict(use="teleporter_hall", params=dict(backdrop="moon"))))))
        self.assertTrue(all(x.startswith("world.sets.x.params") for x in e if "backdrop" in x), e)

    def test_bad_shapes(self):
        self.has(episode(world=dict(sets=dict(x=dict(use="teleporter_hall", params=[])))), "must be an object")
        self.has(episode(world=dict(sets=dict(x="teleporter_hall"))), "must be an object")
        self.has(episode(world=dict(sets=dict(x=dict(use="teleporter_hall", extra=1)))), "unknown field")
        self.has(episode(world=dict(sets=dict(Bad_Id=dict(use="plane_cabin")))), "slug")
        self.has(episode(world=dict(sets=dict(x=dict(use="teleport_out")))), "unknown library set")  # an effect is not a set

    def test_effect_params_checked(self):
        self.has(ep(blocking=[dict(at=1, effect="teleport_scan", on="ann", dur=1, params=dict(nope=1))]), "unknown param")

    def test_defaults_resolved_in_scene(self):
        sc = scene_for(ep(blocking=[dict(at="line:2", place=dict(ann="gate.seat_1"))]))
        self.assertEqual([s["id"] for s in sc["sets"]], ["street", "london", "gate", "cabin", "nyc"])
        self.assertEqual([s["origin"][0] for s in sc["sets"]], [0, 1000, 2000, 3000, 4000])
        self.assertEqual(sc["sets"][1]["params"]["label"], "LONDON")
        self.assertEqual(sc["sets"][4]["params"]["accent"], "#5fd3e6")


class ShotValidationTests(Base):
    def test_street_only_types_in_non_street_set(self):
        for t in ("landmark", "landmark_wide", "crowd", "overhead"):
            self.has(ep(shots=[dict(at="line:1", type=t, set="london")]), "street-only")

    def test_street_only_type_on_street_set_ok(self):
        self.assertEqual(errs(ep(shots=[dict(at="line:1", type="overhead", set="street")])), [])

    def test_unknown_cam_and_set(self):
        self.has(ep(shots=[dict(at="line:1", type="set", set="gate", cam="booth")]), "unknown cam")
        self.has(ep(shots=[dict(at="line:1", type="set", set="nowhere")]), "unknown set")
        self.assertEqual(errs(ep(shots=[dict(at="line:1", type="set", set="gate", cam="board")])), [])
        self.assertEqual(errs(ep(shots=[dict(at="line:1", type="set", set="street")])), [])

    def test_push_only_on_set(self):
        self.assertEqual(errs(ep(shots=[dict(at="line:1", type="set", set="gate", push=0.5)])), [])
        self.has(ep(shots=[dict(at="line:1", type="cu", on="ann", push=0.5)]), "only valid on type set")
        self.has(ep(shots=[dict(at="line:1", type="set", set="gate", push="far")]), "must be a number")

    def test_set_shot_requires_set(self):
        self.has(ep(shots=[dict(at="line:1", type="set")]), "required for set shots")

    def test_explicit_set_shot_without_world_sets(self):
        # uses_sets is also true when only a shot carries set: only the street exists
        raw = episode(shots=[dict(at="line:1", type="set", set="street")])
        self.assertEqual(errs(raw), [])
        self.has(episode(shots=[dict(at="line:1", type="set", set="london")]), "unknown set")


class ShotPlanTests(Base):
    def shots(self, raw):
        return [s for s in scene_for(raw)["shots"]]

    def test_set_resolution_from_on_and_first_visible(self):
        blk = [dict(at=1, place=dict(ann="london.entry_a"))]
        raw = ep(blocking=blk, shots=[dict(at=3, type="cu", on="ann"), dict(at=3.2, type="cu", on="bob"), dict(at=4, type="two")])
        sc = scene_for(raw)
        by = {s["start"]: s for s in sc["shots"]}
        cus = [s for s in sc["shots"] if s["type"] == "cu"]
        self.assertEqual([s["set"] for s in cus], ["london", "street"])
        two = [s for s in sc["shots"] if s["type"] == "two"][0]
        self.assertEqual(two["set"], "london")  # first visible cast member (ann) is in london
        self.assertEqual(two["cast"], ["ann"])

    def test_first_visible_skips_hidden(self):
        raw = ep(blocking=[dict(at=1, place=dict(ann=None, bob="gate.seat_1"))], shots=[dict(at=3, type="two")])
        cu = [s for s in scene_for(raw)["shots"] if s["type"] == "two"][0]
        self.assertEqual((cu["set"], cu["cast"]), ("gate", ["bob"]))

    def test_cast_is_membership_at_mid_frame(self):
        # ann walks nowhere; bob joins london at 4 s. Shot 3-5 s has mid 4 s.
        raw = ep(blocking=[dict(at=1, place=dict(ann="london.entry_a")), dict(at=4.0, place=dict(bob="london.entry_b"))],
                 shots=[dict(at=3, type="two", set="london"), dict(at=3.0 + 0.1, type="set", set="london")])
        sc = scene_for(raw)
        two = [s for s in sc["shots"] if s["type"] == "two"][0]
        mid = (two["start"] + two["end"]) // 2
        want = ["ann"] + (["bob"] if mid >= 96 else [])
        self.assertEqual(two["cast"], want)

    def test_set_shot_carries_cam_and_cast(self):
        raw = ep(blocking=[dict(at=1, place=dict(ann="london.entry_a"))], shots=[dict(at=2, type="set", set="london"), dict(at=4, type="set", set="gate", cam="window")])
        s = [s for s in scene_for(raw)["shots"] if s["type"] == "set"]
        self.assertEqual((s[0]["cam"], s[0]["cast"]), ("establish", ["ann"]))
        self.assertEqual((s[1]["cam"], s[1]["cast"]), ("window", []))

    def test_push_is_carried(self):
        raw = ep(shots=[dict(at=2, type="set", set="gate", push=0.6)])
        s = [s for s in scene_for(raw)["shots"] if s["type"] == "set"][0]
        self.assertEqual(s.get("push"), 0.6)

    def test_explicit_street_only_in_set_raises(self):
        raw = ep(blocking=[dict(at=1, place=dict(ann="london.entry_a", bob="london.entry_b"))],
                 shots=[dict(at=3, type="landmark", on="ann", target="landmark.left")])
        with self.assertRaises(config.CliError):
            scene_for(raw)

    def test_every_shot_has_set_and_cast_when_v3(self):
        sc = scene_for(ep(blocking=[dict(at="line:2", place=dict(ann="london.entry_a"))]))
        self.assertTrue(all("set" in s and "cast" in s for s in sc["shots"]))
        self.assertTrue(all(s.get("cam") for s in sc["shots"] if s["type"] == "set"))


class AutoPlannerTests(Base):
    def test_set_shot_inserted_at_place_into_another_set(self):
        sc = scene_for(ep(blocking=[dict(at="line:2", place=dict(ann="gate.seat_1"))]))
        f = TL[1]["start"] - round(0.12 * 24)
        hit = [s for s in sc["shots"] if s["type"] == "set" and s["set"] == "gate"]
        self.assertTrue(hit)
        self.assertEqual(hit[0]["start"], f)
        self.assertEqual(hit[0]["cam"], "establish")
        self.assertGreaterEqual(hit[0]["end"] - hit[0]["start"] + 1, 1)

    def test_no_set_shot_for_place_within_same_set(self):
        sc = scene_for(ep(blocking=[dict(at="line:2", place=dict(ann="london.entry_a")), dict(at="line:3", place=dict(ann="london.entry_b"))]))
        arrivals = [s for s in sc["shots"] if s["type"] == "set" and s["start"] >= TL[2]["start"] - 3 and s["start"] <= TL[2]["start"]]
        self.assertEqual(arrivals, [])

    def test_street_only_shots_replaced_off_street(self):
        # everything is in london for the rest of the episode: any landmark/crowd/overhead shot must be gone
        sc = scene_for(ep(blocking=[dict(at=0, place=dict(ann="london.entry_a", bob="london.entry_b"))],
                          world=dict(sets=SETS, crowd=dict(count=5))))
        for s in sc["shots"]:
            if s["set"] != "street":
                self.assertNotIn(s["type"], ("landmark", "landmark_wide", "crowd", "overhead"), s)

    def test_ots_becomes_cu_when_alone(self):
        raw = ep(blocking=[dict(at=0, place=dict(ann="london.entry_a"))])
        sc = scene_for(raw)
        for s in sc["shots"]:
            if s["type"] == "ots":
                self.assertGreaterEqual(len(s["cast"]), 2, s)

    def test_ots_stays_when_both_present(self):
        sc = scene_for(ep(blocking=[dict(at=0, place=dict(ann="london.entry_a", bob="london.entry_b"))]))
        for s in sc["shots"]:
            if s["type"] in ("ots", "two"):
                self.assertEqual(sorted(s["cast"]), ["ann", "bob"])


class FocusTests(Base):
    def nar(self, focus, who="narrator"):
        return ep(narrator=dict(name="N"), lines=[dict(who=who, text="Hello there.", focus=focus), dict(who="ann", text="Hi.")])

    def test_valid_focus(self):
        for f in ("set:london", "set:london.booth", "set:gate.board", "set:street"):
            self.assertEqual(errs(self.nar(f)), [], f)

    def test_invalid_focus(self):
        self.has(self.nar("set:paris"), "unknown set")
        self.has(self.nar("set:london.nope"), "unknown cam")
        self.has(self.nar("set:gate.booth"), "unknown cam")

    def test_focus_rejected_on_cast_line(self):
        self.has(self.nar("set:london", who="ann"), "only narrator lines")

    def test_focus_without_world_sets_only_street(self):
        raw = episode(narrator=dict(name="N"), lines=[dict(who="narrator", text="Hello there.", focus="set:street.establish"), dict(who="ann", text="Hi.")])
        self.assertEqual(errs(raw), [])
        raw["lines"][0]["focus"] = "set:london"
        self.has(raw, "unknown set")

    def test_focus_plans_set_shot(self):
        sc = scene_for(ep(narrator=dict(name="N"), lines=[dict(who="narrator", text="One one one.", focus="set:gate.board")] + LINES[1:]))
        first = [s for s in sc["shots"] if s["type"] == "set"][0]
        self.assertEqual((first["type"], first["set"], first["cam"]), ("set", "gate", "board"))

    def test_focus_default_cam_is_establish(self):
        sc = scene_for(ep(narrator=dict(name="N"), lines=[dict(who="narrator", text="One one one.", focus="set:cabin")] + LINES[1:]))
        first = [s for s in sc["shots"] if s["type"] == "set"][0]
        self.assertEqual((first["set"], first["cam"]), ("cabin", "establish"))


class CompatTests(Base):
    def test_v2_episode_has_no_v3_keys(self):
        sc = scene_for(episode(lines=LINES))
        for k in ("sets", "blocking", "visibility"):
            self.assertNotIn(k, sc)
        for s in sc["shots"]:
            for k in ("set", "cam", "cast"):
                self.assertNotIn(k, s)

    def test_empty_blocking_list_is_still_v2(self):
        sc = scene_for(episode(lines=LINES, blocking=[]))
        self.assertNotIn("sets", sc)

    def test_fixture_scene_v2_has_no_v3_keys(self):
        import json
        from helpers import FIXTURES
        sc = json.loads((FIXTURES / "scene_v2.json").read_text())
        for k in ("sets", "blocking", "visibility"):
            self.assertNotIn(k, sc)

    def test_validate_blocking_shape(self):
        self.has(ep(blocking="x"), "must be a list")
        self.has(ep(blocking=[dict(at=1)]), "at least one")
        self.has(ep(blocking=[dict(at=1, place=dict(ann=None), bogus=1)]), "unknown field")
        self.has(ep(blocking=[dict(at=1, place=dict(ann="london"))]), "<set>.<mark>")
        self.has(ep(blocking=[dict(at=1, effect="teleport_out", dur=1)]), "on")


@unittest.skipUnless(shutil.which("blender"), "blender not installed")
class BlenderSmoke(unittest.TestCase):
    def test_blender_present(self):
        self.assertTrue(shutil.which("blender"))


if __name__ == "__main__":
    unittest.main()
