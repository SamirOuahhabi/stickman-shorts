import random
import unittest

from helpers import synth_timeline
from stickman_shorts import shots as S

RULES = dict(max_len=5.0, min_len=1.6, establishing=1.6, outro=1.4, reactions=True)
FOCUS = [None, None, None, "town", "crowd", "landmark.left", "landmark.right"]
TYPES = {"wide", "two", "ots", "cu", "react", "landmark", "landmark_wide", "outro", "crowd", "overhead"}


def fuzz(seed):
    """Random narrated timeline: line durations >= 2 s so every line owns its cut exactly (cut = start - 3 frames)."""
    rng = random.Random(seed)
    ids = ["a", "b", "c"][:rng.randint(0, 3)]
    n = rng.randint(2, 10)
    who = [rng.choice(["narrator"] * 3 + ids) for _ in range(n)]
    if rng.random() < 0.5:
        who[0] = "narrator"
    who = [w if w == "narrator" or ids else "narrator" for w in who]
    lines, frames = synth_timeline([rng.choice([rng.uniform(2, 4), rng.uniform(4, 14)]) for _ in range(n)], who)
    xs = {c: round((i - (len(ids) - 1) / 2) * 1.2, 3) for i, c in enumerate(ids)}
    crowd = rng.random() < 0.7
    focus = [rng.choice(FOCUS + ids) if w == "narrator" else None for w in who]
    if who[0] == "narrator" and rng.random() < 0.5:
        focus[0] = None
    beats = []
    for _ in range(rng.randint(0, 5)):
        li, a = rng.randint(1, n), rng.uniform(0, 0.5)
        kind = rng.choice(["crowd", "world", "gesture", "scale"])
        b = dict(line=li, span=[a, a + rng.uniform(0.2, 0.5)])
        if kind == "crowd":
            b["crowd"] = "cheer"
        elif kind == "world":
            b["world"] = dict(time="dusk")
        elif kind == "gesture" and ids:
            b.update(gesture="nod", who=rng.choice(ids))
        elif kind == "scale":
            b.update(target=rng.choice(["landmark.left", "landmark.right"]), scale=[0.5, 1.8])
        else:
            continue
        beats.append(b)
    return lines, frames, xs, beats, focus, crowd


def regions(lines, frames, fps=24):
    cuts = [None] + [ln["start"] - round(0.12 * fps) for ln in lines[1:]]
    cuts[0] = lines[0]["start"] + round(RULES["establishing"] * fps)
    return cuts + [max(frames - round(RULES["outro"] * fps), 1)]


class NarratorShotFuzz(unittest.TestCase):
    def plan(self, seed):
        lines, frames, xs, beats, focus, crowd = fuzz(seed)
        shots = S.plan_auto(lines, xs, beats, RULES, 24, frames, focus=focus, seed=seed, crowd=crowd)
        return shots, lines, frames, xs, beats, focus, crowd

    def test_fuzz_invariants(self):
        for seed in range(300):
            shots, lines, frames, xs, beats, focus, crowd = self.plan(seed)
            tag = f"seed {seed}"
            # contiguity (the planner also asserts it)
            self.assertEqual((shots[0]["start"], shots[-1]["end"]), (0, frames - 1), tag)
            for p, s in zip(shots, shots[1:]):
                self.assertEqual(s["start"], p["end"] + 1, tag)
                self.assertNotEqual((p["type"], p["on"], p["target"]), (s["type"], s["on"], s["target"]), tag)  # no identical neighbours
            self.assertTrue({s["type"] for s in shots} <= TYPES, tag)
            self.assertEqual(shots[-1]["type"], "outro", tag)
            self.assertFalse(any("_nar" in s for s in shots), tag)
            if not crowd:
                self.assertNotIn("crowd", {s["type"] for s in shots}, tag)
            if not xs:  # nobody to film
                self.assertFalse({s["type"] for s in shots} & {"cu", "ots", "react", "landmark"}, tag)
            if lines[0]["who"] == "narrator" and not focus[0]:  # first-shot rule
                self.assertEqual(shots[0]["type"], "overhead", tag)
            cuts = regions(lines, frames)
            for k, ln in enumerate(lines):
                if ln["who"] != "narrator":
                    continue
                for s in shots:
                    if cuts[k] <= s["start"] < cuts[k + 1]:
                        if s["type"] in ("cu", "ots", "react", "landmark"):
                            self.assertEqual((s["type"], s["on"]), ("cu", focus[k]), f"{tag} line {k + 1}")
                            self.assertIn(focus[k], xs, tag)

    def test_deterministic(self):
        for seed in range(30):
            a, b = self.plan(seed)[0], self.plan(seed)[0]
            self.assertEqual(a, b)

    def test_focus_choices(self):
        lines, frames = synth_timeline([3, 3, 3, 3, 3, 3], ["narrator"] * 6)
        xs = {"a": -0.6, "b": 0.6}
        focus = ["town", "crowd", "landmark.right", "a", "b", None]
        beats = [dict(line=5, span=[0, 1], gesture="nod", who="b")]
        sh = S.plan_auto(lines, xs, beats, RULES, 24, frames, focus=focus, seed=1, crowd=True)
        cuts = regions(lines, frames)
        by = {k: [(s["type"], s["on"], s["target"]) for s in sh if s["start"] <= cuts[k] <= s["end"]] for k in range(6)}
        self.assertIn(("overhead", None, None), by[0])
        self.assertIn(("crowd", None, None), by[1])
        self.assertIn(("landmark_wide", None, "landmark.right"), by[2])
        self.assertIn(("two", None, None), by[3])  # focus a, no beat for a, cast of 2 -> two
        self.assertIn(("cu", "b", None), by[4])  # focus b with a nod beat -> cu
        single = S.plan_auto(lines, {"a": 0.0}, [], RULES, 24, frames, focus=["a"] * 6, seed=1, crowd=False)
        self.assertIn("cu", {s["type"] for s in single})

    def test_crowd_and_world_beats_steer_unfocused_lines(self):
        lines, frames = synth_timeline([3, 3, 3, 3], ["narrator"] * 4)
        beats = [dict(line=2, span=[0, 1], crowd="cheer"), dict(line=3, span=[0, 1], world=dict(time="dusk"))]
        sh = S.plan_auto(lines, {"a": 0.0}, beats, RULES, 24, frames, seed=3, crowd=True)
        at = lambda k: next(s for s in sh if s["start"] <= lines[k]["start"] <= s["end"])
        self.assertEqual(at(1)["type"], "crowd")
        self.assertIn(at(2)["type"], ("overhead", "wide"))

    def test_long_narrator_line_cycles_without_ots_cu_react(self):
        lines, frames = synth_timeline([20], ["narrator"])
        sh = S.plan_auto(lines, {"a": -0.6, "b": 0.6}, [], RULES, 24, frames, seed=2, crowd=True)
        mid = [s["type"] for s in sh[1:-1]]
        self.assertGreaterEqual(len(mid), 4)
        self.assertTrue(set(mid) <= {"crowd", "wide", "overhead", "two"}, mid)
        self.assertTrue(all(a != b for a, b in zip(mid, mid[1:])))

    def test_scale_beat_on_narrator_line_keeps_landmark_rule(self):
        lines, frames = synth_timeline([3, 6, 3], ["narrator"] * 3)
        beats = [dict(line=2, span=[0.2, 0.8], target="landmark.left", scale=[0.5, 1.9])]
        sh = S.plan_auto(lines, {"a": 0.0}, beats, RULES, 24, frames, seed=1, crowd=False)
        lm = [s for s in sh if s["target"] == "landmark.left"]
        self.assertTrue(lm and all(s["type"] == "landmark_wide" and s["on"] is None for s in lm))

    def test_cast_lines_between_narrator_lines_unchanged_style(self):
        lines, frames = synth_timeline([3, 3, 3, 3], ["narrator", "a", "b", "narrator"])
        sh = S.plan_auto(lines, {"a": -0.6, "b": 0.6}, [], RULES, 24, frames, focus=[None] * 4, seed=1, crowd=True)
        types = {s["type"] for s in sh if lines[1]["start"] - 3 <= s["start"] < lines[3]["start"] - 3}
        self.assertTrue(types & {"ots", "cu", "two"})


if __name__ == "__main__":
    unittest.main()


class SingleCastAndSplitTests(unittest.TestCase):
    def test_single_cast_never_ots_or_react(self):
        for seed in range(150):
            rng = random.Random(seed)
            n = rng.randint(2, 9)
            who = [rng.choice(["a", "a", "narrator"]) for _ in range(n)]
            lines, frames = synth_timeline([rng.uniform(2, 14) for _ in range(n)], who)
            sh = S.plan_auto(lines, {"a": 0.0}, [], RULES, 24, frames, focus=[None] * n, seed=seed, crowd=bool(seed % 2))
            self.assertFalse({s["type"] for s in sh} & {"ots", "react"}, seed)
            for p, s in zip(sh, sh[1:]):
                self.assertNotEqual((p["type"], p["on"], p["target"]), (s["type"], s["on"], s["target"]))

    def test_merged_narrator_shots_split_at_max_len(self):
        lines, frames = synth_timeline([3, 3, 3, 3], ["narrator"] * 4)
        beats = [dict(line=k, span=[0, 1], crowd="cheer") for k in (1, 2, 3, 4)]  # four crowd lines in a row merge
        sh = S.plan_auto(lines, {"a": 0.0}, beats, RULES, 24, frames, seed=1, crowd=True)
        for p, s in zip(sh, sh[1:]):
            self.assertNotEqual((p["type"], p["on"], p["target"]), (s["type"], s["on"], s["target"]))
            self.assertEqual(s["start"], p["end"] + 1)
        for s in sh[:-1]:
            self.assertLessEqual(s["end"] - s["start"] + 1, round(RULES["max_len"] * 24) + 1, s)

    def test_fuzz_narrator_shots_within_max_len(self):
        for seed in range(200):
            lines, frames, xs, beats, focus, crowd = fuzz(seed)
            sh = S.plan_auto(lines, xs, beats, RULES, 24, frames, focus=focus, seed=seed, crowd=crowd)
            for p, s in zip(sh, sh[1:]):
                self.assertNotEqual((p["type"], p["on"], p["target"]), (s["type"], s["on"], s["target"]), seed)
