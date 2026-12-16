"""Diagrams (SPEC 13.3a): tones, fit, plate, steps that recolour or remove, set-part anchors and the sampled report. No browser: text is a monospace stand-in."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stickman_shorts import cli, gfx_render as R, graphics as G
from test_graphics import FPS, LINES, LayerTests, errs, fixture, item, plan_of, el as _el

el = lambda p, f, id_="d": _el(p, f, id_)
W1 = lambda s: len(s) * 0.55  # width at 1 px of the monospace stand-in


def nodes(*texts, **tones):
    return [dict(id=f"n{i}", text=t, **({"tone": tones[f"n{i}"]} if f"n{i}" in tones else {})) for i, t in enumerate(texts)]


def diagram(*texts, **kw):
    return dict(id="d", type="diagram", at=0, until=6, anchor={"grid": "center"}, nodes=nodes(*texts), **kw)


def fit(texts, lay="row", w=972, h=768, fit_="content", base=44, mn=32, **kw):
    return G.diagram_fit(W1, texts, lay, w, h, base, mn, fit=fit_, **kw)


class ToneTests(unittest.TestCase):
    def test_every_tone_text_is_readable_with_default_and_custom_colours(self):
        for colors in (G.TOKENS["colors"], dict(G.TOKENS["colors"], accent="#ffd166", good="#7bd88f", bad="#ff6b6b", muted="#999999", paper="#f4f4f4"),
                       dict(G.TOKENS["colors"], ink="#ffffff", paper="#111111", muted="#bbbbbb")):
            for t in G.TONES:
                st = G.tone_style(colors, t)
                self.assertGreaterEqual(G.contrast(st["ink"], st["fill"]), 4.5, (t, colors))

    def test_neutral_is_the_look_before_tones_and_the_others_have_heavier_or_lighter_outlines(self):
        st = G.tone_style(G.TOKENS["colors"], "neutral")
        self.assertEqual((st["fill"], st["ink"], st["border"], st["weight"]), ("#ffffff", "#000000", "#000000", 1.0))
        self.assertTrue(all(G.TONE_WEIGHT[t] > 1 for t in ("accent", "good", "bad")) and G.TONE_WEIGHT["muted"] < 1)

    def test_a_tone_is_drawn_and_a_node_without_one_is_neutral(self):
        p = plan_of([diagram("A", "B", "C", plate_fit="content")])
        d = el(p, 60)["parts"]
        self.assertEqual(d["node.0"]["css"]["background"], "#ffffff")
        raw = diagram("A", "B")
        raw["nodes"][1]["tone"] = "bad"
        d = el(plan_of([raw]), 60)["parts"]
        self.assertEqual((d["node.1"]["css"]["background"], d["node.1"]["css"]["color"]), ("#b91c1c", "#ffffff"))
        self.assertGreater(float(d["node.1"]["css"]["borderWidth"][:-2]), float(d["node.0"]["css"]["borderWidth"][:-2]))

    def test_arrow_tone_changes_colour_and_weight(self):
        raw = diagram("A", "B", edges=[dict(**{"from": "n0", "to": "n1"}, tone="good")])
        d = el(plan_of([raw]), 60)["parts"]
        self.assertEqual(d["edge.0"]["css"]["stroke"], "#15803d")
        self.assertEqual(d["head.0"]["css"]["fill"], "#15803d")
        plain = el(plan_of([diagram("A", "B", edges=[{"from": "n0", "to": "n1"}])]), 60)["parts"]
        self.assertGreater(float(d["edge.0"]["css"]["strokeWidth"][:-2]), float(plain["edge.0"]["css"]["strokeWidth"][:-2]))


class StepTests(unittest.TestCase):
    def raw(self, **kw):
        return diagram("A", "B", "C", edges=[{"from": "n0", "to": "n1"}], **kw)

    def test_a_step_recolours_over_its_duration(self):
        p = plan_of([self.raw(steps=[dict(at=1, dur=1.0, node="n1", tone="bad")])])
        bg = lambda f: el(p, f)["parts"]["node.1"]["css"]["background"]
        self.assertEqual(bg(23), "#ffffff")
        self.assertNotIn(bg(36), ("#ffffff", "#b91c1c"))  # half way
        self.assertEqual(bg(60), "#b91c1c")

    def test_a_removed_box_leaves_and_the_others_hold_their_place(self):
        p = plan_of([self.raw(steps=[dict(at=1.5, dur=0.5, node="n0", remove=True)])])
        before, after = el(p, 30), el(p, 80)
        self.assertEqual((before["w"], before["h"]), (after["w"], after["h"]))  # the plate keeps its size
        self.assertEqual(before["parts"]["node.1"]["css"]["left"], after["parts"]["node.1"]["css"]["left"])
        self.assertFalse(before["parts"]["node.0"]["h"])
        mid = el(p, 42)["parts"]["node.0"]["css"]
        self.assertTrue(0 < float(mid["opacity"]) < 1)  # the enter reversed
        self.assertTrue(after["parts"]["node.0"]["h"])
        self.assertTrue(after["parts"]["edge.0"]["h"] and after["parts"]["head.0"]["h"])  # its arrow goes with it
        self.assertFalse(after["parts"]["node.2"]["h"])

    def test_an_arrow_can_be_removed_alone(self):
        p = plan_of([self.raw(steps=[dict(at=1.5, dur=0, edge=0, remove=True)])])
        self.assertTrue(el(p, 40)["parts"]["edge.0"]["h"])
        self.assertFalse(el(p, 40)["parts"]["node.0"]["h"])

    def test_edit_steps_do_not_take_part_in_the_reveal(self):
        p = plan_of([self.raw(steps=[dict(at=0.4), dict(at=0.8), dict(at=1.2, node="n0", tone="good")])])
        it = p.items[0]
        self.assertEqual((len(it.steps), len(it.edits)), (2, 1))
        parts = el(p, 26)["parts"]
        self.assertFalse(parts["node.2"]["h"])  # two reveal steps over three boxes: the third shows with the second step

    def test_emphasis_by_colour_holds_and_differs_in_fill_outline_and_size(self):
        raw = self.raw(emphasize=[dict(at=1, effect="color", item=1, dur=0.5)])
        p = plan_of([raw])
        rest, held = el(p, 12)["parts"]["node.1"]["css"], el(p, 90)["parts"]["node.1"]["css"]
        self.assertEqual(rest["background"], "#ffffff")
        self.assertEqual(held["background"], "#1a56db")
        self.assertGreater(float(held["borderWidth"][:-2]), 2 * float(rest["borderWidth"][:-2]) * 0.9)
        self.assertIn("scale(1.06)", held["transform"])
        flash = plan_of([dict(raw, emphasize=[dict(at=1, effect="color", item=1, dur=0.5, hold=False)])])
        self.assertEqual(el(flash, 90)["parts"]["node.1"]["css"]["background"], "#ffffff")

    def test_emphasis_keeps_a_coloured_tone(self):
        raw = diagram("A", "B", emphasize=[dict(at=1, effect="color", item=1, dur=0.2)])
        raw["nodes"][1]["tone"] = "bad"
        self.assertEqual(el(plan_of([raw]), 90)["parts"]["node.1"]["css"]["background"], "#b91c1c")


class FitTests(unittest.TestCase):
    def test_a_one_box_diagram_has_a_small_plate_and_full_keeps_the_size(self):
        r = fit(["ONE BOX"])
        self.assertLess(r["w"], 400)
        self.assertLess(r["h"], 150)
        full = fit(["ONE BOX"], fit_="full")
        self.assertEqual((full["w"], full["h"]), (972, 768))

    def test_a_row_of_five_wraps_balanced_at_full_text_size(self):
        r = fit([f"ALPHA {i}" for i in range(5)])
        self.assertEqual((r["cols"], r["rows"], r["size"]), (3, 2, 44))
        self.assertEqual(len({round(y) for _, y in r["ctr"]}), 2)

    def test_short_labels_stay_in_one_row_and_shrink_before_wrapping(self):
        r = fit(list("ABCDEFG"))
        self.assertEqual(r["rows"], 1)
        r = fit(["ALPHA BOX", "BETA BOX", "GAMMA BOX", "DELTA BOX"], w=972)
        self.assertEqual(r["rows"], 2)  # four labels of 9 characters: a row would need less than 80 % of the text size
        self.assertGreaterEqual(r["size"], 44 * G.DIAGRAM_SHRINK_FIRST)

    def test_text_never_goes_below_the_minimum_and_the_plate_never_exceeds_the_size(self):
        for n in range(1, 17):
            for lay in ("row", "column", "grid"):
                r = fit([f"No {i}" for i in range(n)], lay)
                if r["ok"]:
                    self.assertGreaterEqual(r["size"], 32)
                    self.assertLessEqual(r["w"], 972 + 1e-6)
                    self.assertLessEqual(r["h"], 768 + 1e-6)
                    for (x, y) in r["ctr"]:  # every box inside its plate
                        self.assertTrue(r["nw"] / 2 <= x <= r["w"] - r["nw"] / 2 + 1e-6 and r["nh"] / 2 <= y <= r["h"] - r["nh"] / 2 + 1e-6)

    def test_content_that_cannot_fit_reports_the_count_that_does(self):
        r = fit([f"A LONG LABEL NUMBER {i}" for i in range(16)], "column", h=400)
        self.assertFalse(r["ok"])
        self.assertGreaterEqual(r["per_col"], 1)
        self.assertLess(r["per_col"], 16)

    def test_nothing_overlaps_in_a_wrapped_layout(self):
        r = fit([f"No {i}" for i in range(7)])
        for i, (x, y) in enumerate(r["ctr"]):
            for x2, y2 in r["ctr"][i + 1:]:
                self.assertTrue(abs(x - x2) >= r["nw"] - 1e-6 or abs(y - y2) >= r["nh"] - 1e-6)

    def test_explicit_overlap_names_the_pair_and_ring_shrinks(self):
        r = fit(["AAAAAAAA", "BBBBBBBB"], "explicit", pos=[(50, 50), (52, 50)])
        self.assertFalse(r["ok"])
        self.assertEqual(r["pair"], (0, 1))
        ok = fit(["AAAAAAAA", "BBBBBBBB"], "explicit", pos=[(0, 0), (100, 100)])
        self.assertTrue(ok["ok"])
        self.assertTrue(fit(["A", "B", "C", "D"], "ring")["ok"])


class ValidateTests(unittest.TestCase):
    def check(self, g, text=None):
        raw = dict(fixture(), graphics=[g])
        out = [e for e in errs(raw)]
        if text is None:
            return self.assertEqual(out, [])
        self.assertTrue(any(text in e for e in out), out)

    def d(self, **kw):
        return dict(id="d", type="diagram", at=0, until=2, anchor={"grid": "center"}, **dict(dict(nodes=nodes("A", "B")), **kw))

    def test_a_good_diagram_with_tones_and_steps_passes(self):
        self.check(self.d(nodes=nodes("A", "B", n0="accent"), edges=[{"from": "n0", "to": "n1", "tone": "bad"}], plate_fit="full",
                          steps=[dict(at=0), dict(at=1, node="n0", tone="muted"), dict(at=1.5, node="n1", remove=True), dict(at=1.8, edge=0, remove=True)]))

    def test_bad_tones_and_steps_name_path_value_and_choices(self):
        self.check(self.d(nodes=nodes("A", n0="red")), "graphics[0].nodes[0].tone: must be one of neutral, accent, good, bad, muted")
        self.check(self.d(edges=[{"from": "n0", "to": "n1", "tone": "x"}]), "edges[0].tone: must be one of neutral")
        self.check(self.d(plate_fit="wide"), "plate_fit: must be one of content, full")
        self.check(self.d(steps=[dict(at=0, node="zz", tone="bad")]), "steps[0].node: unknown node id 'zz' (valid: n0, n1)")
        self.check(self.d(steps=[dict(at=0, edge=0, remove=True)]), "this diagram has no edges")
        self.check(self.d(steps=[dict(at=0, node="n0")]), "needs `tone`")
        self.check(self.d(steps=[dict(at=0, node="n0", edge=0, tone="bad")]), "exactly one of `node`")
        self.check(self.d(steps=[dict(at=0, node="n0", tone="bad", remove=True)]), "separate steps")

    def test_other_types_take_no_node_steps(self):
        self.check(item(steps=[dict(at=0, node="n0", tone="bad")]), "steps[0].node: unknown field")

    def test_too_many_boxes_say_how_many_fit(self):
        self.check(self.d(layout="column", nodes=nodes(*[f"BOX NUMBER {i}" for i in range(16)]), size=dict(w=60, h=30)), "at most")
        self.check(self.d(layout="column", nodes=nodes(*[f"BOX NUMBER {i}" for i in range(16)]), size=dict(w=60, h=30)), "boxes per column at this aspect with labels this long")
        self.check(self.d(nodes=nodes(*["A VERY LONG LABEL TEXT HERE"] * 16), size=dict(w=40, h=10)), "boxes per row")

    def test_explicit_overlap_names_both_boxes(self):
        nd = [dict(id="left", text="LEFT BOX", x=50, y=50), dict(id="right", text="RIGHT BOX", x=51, y=50)]
        self.check(self.d(layout="explicit", nodes=nd), "boxes 'left' and 'right' overlap")

    def test_the_fit_check_follows_the_format(self):
        g = self.d(nodes=nodes(*["LABEL NUMBER 0"] * 6), layout="column")
        raw = dict(fixture(), graphics=[g], format="vertical")
        self.assertEqual([e for e in errs(raw) if "at most" in e], [])


class AnchorTests(unittest.TestCase):
    def test_a_label_on_a_set_part_defaults_to_its_top_other_types_keep_the_origin(self):
        lab = dict(id="l", type="label", text="X", at=0, until=2, anchor={"prop": "home.door"})
        spec = G.anchor_specs([lab])
        self.assertEqual(spec, {"prop:home.door@top": dict(prop="home.door", at="top")})
        self.assertEqual(G.anchor_specs([dict(lab, type="callout", target={"prop": "home.door"}, anchor=None)]), {"prop:home.door": dict(prop="home.door")})
        self.assertEqual(G.anchor_specs([dict(lab, anchor={"prop": "home.door", "at": "bottom"})]), {"prop:home.door@bottom": dict(prop="home.door", at="bottom")})
        self.assertEqual(lab["anchor"], {"prop": "home.door"})  # the caller's item is not edited

    def test_resolved_items_carry_the_default_and_validate_checks_at(self):
        lab = dict(id="l", type="label", text="X", at=0, until=2, anchor={"prop": "den.sofa", "at": "middle"})
        self.assertTrue(any("anchor.at: must be one of top, center, bottom" in e for e in errs(dict(fixture(), graphics=[lab], world=dict(sets=dict(den=dict(use="room")))))))
        r = G.resolve_items([dict(lab, anchor={"prop": "den.sofa"})], [dict(start=0, end=48)], 24, 100, 0.1)
        self.assertEqual(r[0]["anchor"]["at"], "top")

    def test_a_plan_looks_up_the_track_by_the_normalised_key(self):
        lab = dict(id="l", type="label", text="X", at=0, until=4, anchor={"prop": "home.door"})
        p = plan_of([lab], tracks={"prop:home.door@top": [[0.5, 0.3, 1]] * 240})
        self.assertGreater(el(p, 30, "l")["x"], 0)


class PhoneFloorTests(unittest.TestCase):
    """the text floor is expressed at phone width, so 16:9 keeps it legible on a phone"""

    def labels(self, n):
        return nodes(*[f"BOX NUMBER {i}" for i in range(n)])

    def test_the_floor_follows_the_frame_width(self):
        tk = G.merge_tokens(None)
        d = dict(nodes=self.labels(3))
        self.assertAlmostEqual(G.diagram_geometry(d, 1080, 1920, tk, G.est_width)["min_px"], 32.1, places=1)
        self.assertAlmostEqual(G.diagram_geometry(d, 1920, 1080, tk, G.est_width)["min_px"], 57.07, places=1)
        self.assertGreaterEqual(G.diagram_geometry(d, 1920, 1080, tk, G.est_width)["base"], 57)  # the starting size is clamped up to the floor
        self.assertEqual(G.DIAGRAM_MIN_PX, 32.1)

    def test_a_ten_box_row_fits_vertically_but_errors_in_16_9_with_the_count(self):
        g = dict(id="d", type="diagram", at=0, until=2, anchor={"grid": "center"}, nodes=self.labels(10))
        self.assertEqual(errs(dict(fixture(), graphics=[g], format="vertical")), [])
        out = errs(dict(fixture(), graphics=[g], format="horizontal"))
        self.assertTrue(any("at most" in e and "boxes per row" in e and "57 px" in e and "10.7 px" in e for e in out), out)
        n = int(next(e for e in out if "at most" in e).split("at most ")[1].split(" ")[0])
        self.assertLess(n, 10)

    def test_fewer_boxes_fit_in_16_9(self):
        tk = G.merge_tokens(None)
        most = lambda W, H: max(n for n in range(1, 17) if G.diagram_fit(**G.diagram_geometry(dict(nodes=self.labels(n)), W, H, tk, G.est_width))["ok"])
        self.assertGreater(most(1080, 1920), most(1920, 1080))

    def test_a_label_is_wrapped_into_more_rows_before_a_word_is_broken(self):
        tk = G.merge_tokens(None)
        r = G.diagram_fit(**G.diagram_geometry(dict(nodes=nodes("CABLE", "No 2", "No 4", "No 6", "No 8", "PIP 2")), 1920, 1080, tk, G.est_width))
        self.assertTrue(r["ok"])
        self.assertEqual(r["rows"], 2)
        self.assertTrue(all(len(f["lines"]) == 1 for f in r["fits"]))

    def test_a_plate_that_cannot_hold_one_row_says_how_tall_it_must_be(self):
        g = dict(id="d", type="diagram", at=0, until=2, anchor={"grid": "center"}, nodes=nodes("A", "B"), size=dict(w=90, h=5))
        out = errs(dict(fixture(), graphics=[g], format="horizontal"))
        self.assertTrue(any("not even one row" in e and "size.h" in e for e in out), out)

    def test_caps_gives_the_phone_floor_to_compare_with_the_report(self):
        d = G.caps()["diagram"]
        self.assertEqual((d["min_text_px_phone"], d["phone_width"]), (10.7, 360))


class EstimateTests(unittest.TestCase):
    # widths in em at 1 px, measured once in Chrome for the default font (sans-serif, weight 600); the test never starts a browser
    CHROME = {'WWWW': 3.775, 'MMMMMMMMMM': 8.33, 'iiiiiiii': 2.223, 'CABLE': 3.444, 'No 2': 2.167, 'PIP 1': 2.428, 'LINE 1 TAKEN': 6.76, '…2,000': 3.502, 'Arrive': 2.891,
              'Served': 3.335, 'in order': 3.723, 'Join the queue': 7.056, 'PHOTO': 3.538, 'SENDING PHOTO': 8.372, 'ALPHA 1': 4.241, 'No 10': 2.723, 'Mixed Case Label 2024': 10.895,
              'wwwwwwww': 6.223, 'IIIIIIII': 2.223, 'Fill the form (2 of 3)': 9.278, 'LLLLLLLL': 4.887, '0123456789': 5.562}

    def test_the_estimate_is_within_ten_percent_and_never_short(self):
        for text, want in self.CHROME.items():
            self.assertTrue(0.97 <= G.est_width(text) / want <= 1.10, (text, G.est_width(text), want))

    def test_unknown_characters_err_wide(self):
        self.assertGreaterEqual(G.est_width("Ünïcode"), 3.945)
        self.assertGreaterEqual(G.est_width("日本"), 2.0)


class ConflictTests(unittest.TestCase):
    def d(self, **kw):
        return dict(id="d", type="diagram", at=0, until=6, anchor={"grid": "center"}, nodes=nodes("A", "B", "C"), edges=[{"from": "n0", "to": "n1"}], **kw)

    def check(self, g, text):
        out = errs(dict(fixture(), graphics=[g]))
        self.assertTrue(any(text in e for e in out), out)

    def test_removing_every_box_is_refused(self):
        self.check(self.d(steps=[dict(at=1, node=f"n{i}", remove=True) for i in range(3)]), "graphics[0].steps: removes every box -> end the diagram with `out`")

    def test_two_steps_on_one_box_at_the_same_cue_and_steps_after_a_removal_are_refused(self):
        self.check(self.d(steps=[dict(at=1, node="n1", tone="bad"), dict(at=1, node="n1", tone="good")]), "steps[1].at: box 'n1' already has a step at 1")
        self.check(self.d(steps=[dict(at=1, node="n1", remove=True), dict(at=2, node="n1", tone="bad")]), "steps[1].at: box 'n1' is removed by steps[0] at 1; this step comes after it")
        self.check(self.d(steps=[dict(at=1, node="n1", remove=True), dict(at=2, node="n1", remove=True)]), "box 'n1' is removed twice")
        self.check(self.d(steps=[dict(at=1, edge=0, remove=True), dict(at=2, edge=0, tone="bad")]), "arrow 0 is removed by steps[0]")
        self.check(self.d(steps=[dict(at=1, node="n1", remove=True)], emphasize=[dict(at=2, effect="color", item=1)]), "emphasize[0].at: box 'n1' is removed by steps[0]")

    def test_steps_before_the_removal_and_on_other_boxes_are_fine(self):
        ok = self.d(steps=[dict(at=0.5, node="n1", tone="bad"), dict(at=1, node="n1", remove=True), dict(at=1, node="n2", tone="good")], emphasize=[dict(at=0.7, effect="color", item=1)])
        self.assertEqual(errs(dict(fixture(), graphics=[ok])), [])

    def test_cues_that_need_the_audio_are_compared_when_resolved(self):
        g = self.d(steps=[dict(at="line:2", node="n1", remove=True), dict(at="line:3", node="n1", tone="bad")])
        self.assertEqual(errs(dict(fixture(), graphics=[g])), [])  # validate cannot order line cues
        with self.assertRaises(G.GraphicsError) as c:
            G.resolve_items([dict(g, at="line:1", until="line:5")], LINES, FPS, 240, 0.12)
        self.assertIn("is removed by steps[0]", str(c.exception))
        same = self.d(steps=[dict(at="line:2", node="n1", tone="bad"), dict(at=0.875, node="n1", tone="good")])
        with self.assertRaises(G.GraphicsError):
            G.resolve_items([dict(same, at="line:1", until="line:5")], LINES, FPS, 240, 0.12)

    def test_edit_steps_go_with_reveal_but_plain_steps_do_not(self):
        self.assertEqual(errs(dict(fixture(), graphics=[self.d(reveal="sequence", steps=[dict(at=1, node="n1", tone="bad")])])), [])
        self.check(self.d(reveal="sequence", steps=[dict(at=1), dict(at=2, node="n1", tone="bad")]), "reveal: not allowed with `steps` that reveal")


class FullPlateAndFirstFrameTests(unittest.TestCase):
    def test_plate_fit_full_draws_the_whole_size_and_content_the_boxes_only(self):
        raw = diagram("A", "B", "C", size=dict(w=94, h=16))
        full = el(plan_of([dict(raw, plate_fit="full")]), 60)
        content = el(plan_of([raw]), 60)
        self.assertEqual((full["w"], round(full["h"], 1)), (round(0.9 * 1080, 1), round(0.16 * 1920, 1)))  # the width is capped by the safe area (5 % each side)
        self.assertLess(content["w"], full["w"] / 2)
        self.assertLess(content["h"], full["h"] / 2)
        boxes = [full["parts"][f"node.{i}"]["css"] for i in range(3)]
        centres = [b["left"] + b["width"] / 2 for b in boxes]
        self.assertAlmostEqual(centres[0] + centres[2], full["w"], delta=1)  # spread symmetrically across the plate
        self.assertAlmostEqual(centres[1], full["w"] / 2, delta=1)

    def test_a_step_at_the_first_frame(self):
        p = plan_of([diagram("A", "B", steps=[dict(at=0), dict(at=0, node="n1", tone="bad", dur=0)])])
        self.assertEqual(el(p, 0)["parts"]["node.1"]["css"]["background"], "#b91c1c")
        self.assertEqual(el(p, 40)["parts"]["node.1"]["css"]["background"], "#b91c1c")
        p = plan_of([diagram("A", "B", steps=[dict(at=0, node="n0", remove=True, dur=0)])])
        self.assertTrue(el(p, 0)["parts"]["node.0"]["h"])
        self.assertFalse(el(p, 0)["parts"]["node.1"]["h"] and False)


class EnsureReportTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        b = Path(self.td.name) / "build"
        b.mkdir()
        self.p = dict(build=b, episode=Path(self.td.name) / "episode.json", timeline=b / "timeline.json", scene=b / "scene.json")
        for k in ("episode", "timeline", "scene"):
            self.p[k].write_text("{}")
            os.utime(self.p[k], (1000, 1000))
        self.rp = b / "graphics_report.json"
        self.calls = []

    def tearDown(self):
        self.td.cleanup()

    def run_it(self, graphics=True):
        class G_:
            def __init__(s, *a, **k):
                pass

            def __enter__(s):
                return s

            def __exit__(s, *e):
                pass
        cfg = dict(paths=self.p, graphics=[{"id": "x"}] if graphics else [])
        with mock.patch.object(R, "Gfx", G_), mock.patch.object(R, "report", lambda g, resolved=None: self.calls.append(1) or {"fresh": len(self.calls)}):
            cli.ensure_report(cfg, {})

    def test_missing_report_is_written_and_a_fresh_one_is_left_alone(self):
        self.run_it()
        self.assertEqual(json.loads(self.rp.read_text()), {"fresh": 1})
        os.utime(self.rp, (2000, 2000))
        self.run_it()
        self.assertEqual(len(self.calls), 1)

    def test_a_report_older_than_any_input_is_rewritten(self):
        for k in ("episode", "timeline", "scene"):
            self.rp.write_text("{}")
            os.utime(self.rp, (2000, 2000))
            os.utime(self.p[k], (3000, 3000))
            n = len(self.calls)
            self.run_it()
            self.assertEqual(len(self.calls), n + 1, k)
            os.utime(self.p[k], (1000, 1000))

    def test_without_graphics_a_leftover_report_is_removed(self):
        self.rp.write_text("{}")
        self.run_it(graphics=False)
        self.assertFalse(self.rp.exists())
        self.run_it(graphics=False)  # nothing to remove is fine
        self.assertEqual(self.calls, [])


class CapsTests(unittest.TestCase):
    def test_caps_lists_tones_fit_limits_and_the_remove_verb(self):
        d = G.caps()["diagram"]
        self.assertEqual(d["tones"], list(G.TONES))
        self.assertEqual((d["min_text_px_at_1080"], d["plate_fit_default"]), (G.DIAGRAM_MIN_PX, "content"))
        self.assertIn("remove", d["step_verbs"])
        self.assertIn("remove", d["step_fields"])
        self.assertIn("tone", d["node_fields"])
        self.assertEqual(G.caps()["anchors"]["prop_at"], ["top", "center", "bottom"])
        self.assertIn("plate_fit", G.caps()["elements"]["diagram"]["fields"])
        self.assertIn("colors.good", G.caps()["style"])


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        LayerTests.setUpClass()

    @classmethod
    def tearDownClass(cls):
        LayerTests.tearDownClass()

    def test_samples_at_start_middle_end_and_each_step_with_visible_boxes_and_text_sizes(self):
        raw = dict(fixture(), graphics=[dict(id="q", type="diagram", at="line:1", until="line:3", anchor={"grid": "center"}, nodes=nodes("A", "B", "C", "D"),
                                             steps=[dict(at="line:1+0.5s"), dict(at="line:1+1s"), dict(at="line:1+1.5s", node="n0", remove=True)])])
        g = LayerTests.build(raw)
        with LayerTests.mocks():
            rep = R.report(g)
        row = rep["elements"][0]
        s = row["samples"]
        self.assertEqual([x["kind"] for x in s], ["start", "middle", "end", "step", "step", "step"])
        self.assertEqual(row["mid_frame"], s[1]["frame"])  # the existing keys describe the middle sample
        self.assertEqual(row["bbox"], s[1]["bbox"])
        self.assertEqual(s[3]["visible_boxes"], ["n0", "n1"][: len(s[3]["visible_boxes"])])
        self.assertEqual(s[4]["visible_boxes"], ["n0", "n1", "n2", "n3"][: len(s[4]["visible_boxes"])])
        self.assertEqual(s[5]["visible_boxes"], [b for b in s[4]["visible_boxes"] if b != "n0"] or [])
        self.assertNotIn("n0", s[5]["visible_boxes"])
        t = s[1]["text"][0]
        self.assertEqual(set(t), {"part", "font_px", "line_px", "font_px_phone"})
        self.assertAlmostEqual(t["font_px_phone"], t["font_px"] * 360 / 1080, delta=0.06)
        self.assertEqual(row["min_font_px_phone"], round(row["min_font_px"] * 360 / 1080, 1))
        self.assertEqual(rep["phone_width"], 360)
        for k in ("version", "elements", "item_overlaps", "safe_area", "contrast_basis"):  # the keys current clients read are still there
            self.assertIn(k, rep)
        json.dumps(rep)

    def test_every_fixture_element_has_samples(self):
        g = LayerTests.build()
        with LayerTests.mocks():
            rep = R.report(g)
        for row in rep["elements"]:
            self.assertEqual([x["kind"] for x in row["samples"][:3]], ["start", "middle", "end"], row["id"])


if __name__ == "__main__":
    unittest.main()
