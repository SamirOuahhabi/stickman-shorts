import unittest

from helpers import random_timeline, synth_timeline
from stickman_shorts import shots

RULES = dict(max_len=5.0, min_len=1.6, establishing=1.6, outro=1.4, reactions=True)
FPS = 24


# (type, on) identity also includes landmark target: back-to-back landmark shots on different landmarks are different views
def check(tc, lines, frames, xs, beats, rules=RULES, tag="", react_cap=True):
    s = shots.plan_auto(lines, xs, beats, rules, FPS, frames)
    minl = round(rules["min_len"] * FPS)
    tc.assertEqual(s[0]["start"], 0, tag)
    tc.assertEqual(s[-1]["end"], frames - 1, tag)
    for p, q in zip(s, s[1:]):
        tc.assertEqual(q["start"], p["end"] + 1, tag)
        tc.assertNotEqual((p["type"], p["on"], p["target"]), (q["type"], q["on"], q["target"]), f"{tag} identical consecutive {p['id']} {q['id']}")
    for x in s[:-1]:
        tc.assertGreaterEqual(x["end"] - x["start"] + 1, minl, f"{tag} {x['id']}")
    tc.assertEqual(s[0]["type"], "wide", tag)
    tc.assertEqual(s[-1]["type"], "outro", tag)
    for x in s:
        if x["type"] == "react":
            if react_cap:
                tc.assertLessEqual(x["end"] - x["start"] + 1, round(2.2 * FPS) + 1, tag)  # round(52.8)=53 frames = 2.208 s: 1-frame slack
            tc.assertIn(x["on"], xs)
            tc.assertNotEqual(x["on"], x["listener"], tag)
    return s


class ShotTests(unittest.TestCase):
    def test_basic_two_cast(self):
        lines, frames = synth_timeline([3, 4, 2], ["a", "b", "a"])
        s = check(self, lines, frames, {"a": -0.6, "b": 0.6}, [])
        self.assertEqual(s[0]["end"] + 1, lines[0]["start"] + round(1.6 * FPS))

    def test_speaker_cut_before_line(self):
        lines, frames = synth_timeline([3, 3, 3, 3], ["a", "b", "a", "b"])
        s = check(self, lines, frames, {"a": -0.6, "b": 0.6}, [])
        starts = {x["start"] for x in s}
        for ln in lines[1:]:
            self.assertIn(ln["start"] - round(0.12 * FPS), starts)

    def test_third_line_opens_two(self):
        lines, frames = synth_timeline([3, 3, 3, 3], ["a", "b", "a", "b"])
        s = check(self, lines, frames, {"a": -0.6, "b": 0.6}, [])
        cut = lines[2]["start"] - round(0.12 * FPS)
        self.assertEqual(next(x for x in s if x["start"] == cut)["type"], "two")

    def test_long_line_split_with_react(self):
        lines, frames = synth_timeline([16, 2], ["a", "b"])
        s = check(self, lines, frames, {"a": -0.6, "b": 0.6}, [])
        reacts = [x for x in s if x["type"] == "react"]
        self.assertTrue(reacts)
        self.assertEqual(reacts[0]["on"], "b")

    def test_landmark_shot_for_scale_beat(self):
        lines, frames = synth_timeline([4, 4, 4], ["a", "b", "a"])
        beats = [dict(line=2, span=[0.2, 0.8], target="landmark.right", scale=[0.5, 1.9])]
        s = check(self, lines, frames, {"a": -0.6, "b": 0.6}, beats)
        self.assertTrue(any(x["type"] == "landmark" and x["target"] == "landmark.right" for x in s))

    def test_single_cast(self):
        lines, frames = synth_timeline([3, 6, 2], ["a"] * 3)
        s = check(self, lines, frames, {"a": 0.0}, [])
        self.assertFalse([x for x in s if x["type"] in ("ots", "react")])

    def test_explicit_shots(self):
        lines, frames = synth_timeline([3, 3], ["a", "b"])
        s = shots.plan_explicit([dict(at="line:2", type="cu", on="b")], lines, {"a": -0.6, "b": 0.6}, RULES, FPS, frames)
        self.assertEqual([x["type"] for x in s], ["wide", "cu"])
        self.assertEqual(s[1]["listener"], "a")

    def test_fuzz(self):
        for seed in range(300):
            lines, frames, xs, beats = random_timeline(seed)
            if frames < 240:  # < 10 s: no room for wide + cuts + outro, merging is expected
                continue
            tag = f"seed={seed}"
            try:
                s = check(self, lines, frames, xs, beats, tag=tag, react_cap=False)
            except AssertionError as e:
                raise AssertionError(f"{tag}: {e}") from e
            lo, hi = lines[0]["start"] + round(1.6 * FPS), frames - round(1.4 * FPS)
            if any(lo <= a and e + round(1.6 * FPS) < hi for _, _, a, e in shots.scale_windows(lines, beats)):  # beat not swallowed by wide/outro
                self.assertTrue(any(x["type"] in ("landmark", "landmark_wide") for x in s), f"{tag}: no landmark shot for scale beat")

    # BUG: a scale beat near the end (window closer than min_len to the outro) gets its landmark shot clamped to
    # outro_start-1, ends up < min_len and shots._fix silently merges it away: no landmark shot at all (seed 92:
    # beat on line 10 at frames 797-810, outro at 824). SPEC rule 5 wants a landmark shot (>= min_len).
    def test_landmark_beat_near_outro(self):
        lines, frames, xs, beats = random_timeline(92)
        s = shots.plan_auto(lines, xs, beats, RULES, FPS, frames)
        self.assertTrue(any(x["type"] == "landmark" for x in s))

    # BUG: shots._fix merges a too-short shot into its *predecessor*; when a landmark overlay trims the cu
    # that follows a react, the react grows past 2.2 s (seed 33: S06_react is 70 frames = 2.9 s). SPEC rule 3: react <= 2.2 s.
    def test_react_cap_survives_landmark_overlay(self):
        lines, frames, xs, beats = random_timeline(33)
        check(self, lines, frames, xs, beats)

    def test_fuzz_react_cap(self):  # same bug over the whole fuzz set
        for seed in range(300):
            lines, frames, xs, beats = random_timeline(seed)
            if frames >= 240:
                check(self, lines, frames, xs, beats, tag=f"seed={seed}")

    def test_fuzz_speaker_cut(self):
        """When the speaker changes, a cut lands 0..0.12 s before the line starts (unless min_len constrains it)."""
        bad, checked = [], 0
        for seed in range(300):
            lines, frames, xs, beats = random_timeline(seed)
            if beats or len(xs) < 2:
                continue
            s = shots.plan_auto(lines, xs, beats, RULES, FPS, frames)
            starts = [x["start"] for x in s]
            for p, ln in zip(lines, lines[1:]):
                if p["who"] == ln["who"] or ln["start"] - 3 + round(1.6 * FPS) > frames - round(1.4 * FPS) or ln["start"] - 3 - p["start"] < 2 * round(1.6 * FPS):
                    continue  # same speaker merges; or previous line too short to guarantee room
                checked += 1
                if not any(ln["start"] - 3 <= t <= ln["start"] for t in starts):
                    bad.append((seed, ln["index"]))
        self.assertGreater(checked, 100)
        self.assertEqual(bad, [])


    def test_single_cast_respects_max_len(self):
        lines, frames = synth_timeline([20, 14, 3], ["a"] * 3)
        s = check(self, lines, frames, {"a": 0.0}, [])
        self.assertTrue({"cu", "two"} <= {x["type"] for x in s})
        for x in s[1:-1]:
            self.assertLessEqual(x["end"] - x["start"] + 1, round(5.0 * FPS) + round(0.4 * FPS) + 2, x["id"])  # max_len + trailing gap slack

    def test_explicit_cue_past_end(self):
        lines, frames = synth_timeline([3, 3], ["a", "b"])
        with self.assertRaises(ValueError) as cm:
            shots.plan_explicit([dict(at=999, type="wide")], lines, {"a": 0.0, "b": 1.0}, RULES, FPS, frames)
        self.assertIn("past the end", str(cm.exception))



if __name__ == "__main__":
    unittest.main()
