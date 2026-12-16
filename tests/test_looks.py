"""Graphics looks (SPEC 13.6a): the `look` token, the clean look unchanged, the sticker palette, footprints and the width table for the bundled font. No browser."""
import json
import re
import unittest

import tempfile
from pathlib import Path

from helpers import REPO, episode, write_episode
from stickman_shorts import captions, config, graphics as G, library
from test_graphics import FPS, errs, fixture, item, plan_of, el

ST = {"look": "sticker"}
# widths at 1 px of strings in Fredoka 600, recorded from Chrome (SPEC 13.6a: the estimate is checked against them, no browser here)
RECORDED = {"CABLE": 3.12609375, "No 2": 2.06, "BOX 1": 2.619, "LINE 1 TAKEN": 6.0275, "ANN'S PHOTO": 6.288, "Join the queue": 6.6203, "first in, first out": 7.0744, "Wait 6 min": 4.7037,
            "Served": 3.1420, "Bob, next in line": 7.1413, "SENDING ANN'S PHOTO": 10.6425, "12 min": 2.8091, "people served": 6.3331}


def diag(**kw):
    nodes = [dict(id="a", text="One"), dict(id="b", text="Two"), dict(id="c", text="Three", tone="accent")]
    return dict(id="d", type="diagram", at=0, until=96, anchor={"grid": "center"}, nodes=nodes, edges=[dict(**{"from": "a", "to": "b"})], **kw)


class LookToken(unittest.TestCase):
    def test_validation_names_path_value_and_choices(self):
        raw = dict(fixture(), style={"graphics": {"look": "neon"}})
        self.assertTrue(any("style.graphics.look: must be one of clean, sticker" in e for e in errs(raw)), errs(raw))
        self.assertEqual(errs(dict(fixture(), style={"graphics": {"look": "sticker"}})), [])
        raw = dict(fixture())
        raw["graphics"] = [dict(raw["graphics"][0], style={"look": "sticker"})]
        self.assertTrue(any("graphics[0].style.look: unknown field" in e for e in errs(raw)), errs(raw))

    def test_caps_lists_the_looks_and_the_colours_they_need(self):
        c = G.caps()
        self.assertEqual(c["looks"], ["clean", "sticker"])
        self.assertEqual(c["style"]["look"]["default"], "clean")
        self.assertIn("colors.pill", c["style"])
        self.assertIn("Fredoka", c["diagram"]["estimate"]["by_font"])

    def test_sticker_defaults_sit_under_the_episodes_own_tokens(self):
        tk = G.merge_tokens({"look": "sticker", "colors": {"accent": "#112233"}})
        self.assertEqual((tk["colors"]["accent"], tk["colors"]["paper"], tk["stroke"], tk["radius"]), ("#112233", "#fff6dc", 8, 36))
        self.assertEqual([f["weight"] for f in tk["font"]["files"]], [600, 700])
        self.assertEqual(G.merge_tokens({"look": "sticker", "font": {"family": "Georgia"}})["font"]["files"], [])  # another family does not inherit Fredoka's files
        self.assertEqual(G.merge_tokens({}), dict(G.merge_tokens({"look": "clean"}), look="clean"))
        self.assertEqual(G.merge_tokens({"look": "clean"})["font"], G.TOKENS["font"])

    def test_the_bundled_font_is_in_the_library_with_its_licence(self):
        d = REPO / "library" / "fonts" / "fredoka"
        self.assertTrue((d / "Fredoka-VF.ttf").is_file() and "SIL OPEN FONT LICENSE Version 1.1" in (d / "OFL.txt").read_text())
        notice = (REPO / "NOTICE.md").read_text()
        self.assertTrue("Fredoka" in notice and "SIL Open Font License" in notice and "The Fredoka Project Authors" in notice)
        for f in G.merge_tokens(ST)["font"]["files"]:
            self.assertTrue(any((r / f["file"]).is_file() for r in library.roots()), f)
            self.assertTrue(f["licence"] and f["source"].startswith("https://github.com/google/fonts/"))


class CaptionFont(unittest.TestCase):
    def cfg(self, style=None):
        with tempfile.TemporaryDirectory() as td:
            raw = episode(style=style) if style else episode()
            return config.resolve(write_episode(Path(td) / "ep", raw))

    def test_sticker_captions_use_the_bundled_font_unless_the_episode_names_one(self):
        self.assertEqual(self.cfg()["style"]["captions"]["font"], "Liberation Sans")
        self.assertEqual(self.cfg({"graphics": {"look": "clean"}})["style"]["captions"]["font"], "Liberation Sans")
        self.assertEqual(self.cfg({"graphics": {"look": "sticker"}})["style"]["captions"]["font"], "Fredoka")
        self.assertEqual(self.cfg({"graphics": {"look": "sticker"}, "captions": {"font": "DejaVu Sans"}})["style"]["captions"]["font"], "DejaVu Sans")

    def test_the_bundled_font_is_scaled_to_the_default_fonts_capital_height_and_others_are_not(self):
        self.assertEqual((captions.fscale("Fredoka"), captions.fscale("Liberation Sans")), (1.1, 1.0))

    def test_the_ass_filter_gets_fontsdir_only_for_the_bundled_font(self):
        self.assertEqual(captions.ass_filter(self.cfg(), "captions.ass"), "ass=captions.ass")
        f = captions.ass_filter(self.cfg({"graphics": {"look": "sticker"}}), "captions.ass")
        self.assertTrue(f.startswith("ass=captions.ass:fontsdir=") and f.endswith("fonts/fredoka"), f)
        self.assertEqual(captions.font("Fredoka"), "Fredoka")  # not replaced by what fontconfig substitutes
        self.assertTrue((captions.fonts_dir("Fredoka") / "Fredoka-Bold.ttf").is_file())
        self.assertEqual(captions.ff_escape("/a b/c:d'e,f"), "/a b/c\\\\:d\\\\\\'e\\,f")


class CleanIsUnchanged(unittest.TestCase):
    def test_states_and_css_are_identical_with_the_key_absent_and_with_clean(self):
        base = fixture()
        items = [dict(g, anchor=g.get("anchor") or None) for g in base["graphics"]]
        items = [{k: v for k, v in g.items() if v is not None} for g in items if g["type"] != "image"]
        tracks = {k: [[0.5, 0.5, 1]] * 240 for k in G.anchor_specs(items)}
        a = plan_of(items, tracks=tracks, tokens=base["style"]["graphics"], frames=240)
        b = plan_of(items, tracks=tracks, tokens=dict(base["style"]["graphics"], look="clean"), frames=240)
        sa, sb = a.dump(), b.dump()
        self.assertTrue(sa)
        self.assertEqual(json.dumps(sa, sort_keys=True), json.dumps(sb, sort_keys=True))
        self.assertFalse(any("look" in e for s in sa.values() for e in s["els"]))  # nothing a clean page could read differently

    def test_the_default_estimate_is_not_changed_by_the_font_tables(self):
        self.assertEqual(G.est_for(G.merge_tokens({}))("CABLE"), G.est_width("CABLE"))


class StickerPalette(unittest.TestCase):
    def test_every_text_and_fill_pair_is_readable(self):
        c = G.merge_tokens(ST)["colors"]
        pairs = [(c["ink"], c["paper"]), (c["ink"], c["accent"]), (c["light"], c["pill"]), (c["ink"], G.mix(c["paper"], c["muted"], 0.35))]
        for t in G.TONES:
            st = G.tone_style(c, t, "sticker")
            pairs.append((st["ink"], st["fill"]))
        for fg, bg in pairs:
            self.assertGreaterEqual(G.contrast(fg, bg), 4.5, (fg, bg))

    def test_tones_have_the_ink_outline_and_muted_is_thinner(self):
        c = G.merge_tokens(ST)["colors"]
        for t in ("neutral", "accent", "good", "bad"):
            self.assertEqual((G.tone_style(c, t, "sticker")["border"], G.tone_style(c, t, "sticker")["weight"]), (c["ink"], 1.0))
        self.assertLess(G.tone_style(c, "muted", "sticker")["weight"], 1.0)
        self.assertEqual(G.tone_style(c, "neutral", "sticker")["fill"], "#fff6dc")


class Footprints(unittest.TestCase):
    def test_estimate_for_the_bundled_font_holds_against_chrome(self):
        est = G.est_for(G.merge_tokens(ST))
        for text, want in RECORDED.items():
            self.assertTrue(0.97 <= est(text) / want <= 1.12, (text, est(text), want))
        self.assertGreater(G.est_width("W", G.EST_BY_FONT["Fredoka"]), G.est_width("i", G.EST_BY_FONT["Fredoka"]) * 3)

    def test_a_label_is_a_pill_with_a_tilt_and_a_bbox_that_holds_it(self):
        p = plan_of([item(id="t", type="label", text="Name")], tokens=ST)
        e = el(p, 40)
        self.assertEqual(e["look"], "sticker")
        self.assertNotEqual(e["rot"], 0)
        self.assertEqual(e["vars"]["--radius"], "999px")
        self.assertEqual(e["vars"]["--plate-bg"], "#208479")
        x0, y0, x1, y1 = e["bbox"]
        self.assertTrue(x0 < e["x"] and y0 < e["y"] and x1 - 8 > e["x"] + e["w"] and y1 - 10 > e["y"] + e["h"], (e["bbox"], e["x"], e["y"], e["w"], e["h"]))  # tilt widens it, the shadow adds 8 and 10
        self.assertEqual(el(plan_of([item(id="t", type="label", text="Name")], tokens=ST), 40)["rot"], e["rot"])  # the same on every render
        self.assertTrue(e["vars"]["--pl-shadow"].startswith("8.0px 10.0px 0 #141414"), e["vars"]["--pl-shadow"])

    def test_the_outline_colour_never_equals_the_fill(self):
        t = item(id="t", type="title", text="Recap", style={"colors": {"ink": "#ffffff", "paper": "#0f172a"}})
        self.assertEqual(el(plan_of([t], tokens=ST), 40)["vars"]["--oc"], "#0f172a")  # ink equals the light fill: the outline takes the paper colour
        self.assertEqual(el(plan_of([item(id="t", type="title", text="Recap")], tokens=ST), 40)["vars"]["--oc"], "#141414")

    def test_boxes_alternate_tilt_and_the_accent_box_is_turned_and_larger(self):
        d = el(plan_of([diag()], tokens=ST), 80, "d")["parts"]
        rot = lambda i: float(re.search(r"rotate\((-?[\d.]+)deg", d[f"node.{i}"]["css"]["transform"]).group(1))
        sc = lambda i: float(re.search(r"scale\(([\d.]+)\)", d[f"node.{i}"]["css"]["transform"]).group(1))
        self.assertEqual((rot(0), rot(1)), (-2.0, 2.0))
        self.assertEqual((rot(2), sc(2), sc(0)), (-4.0, 1.12, 1.0))
        self.assertEqual(d["node.2"]["css"]["background"], "#ffc94a")

    def test_no_plate_and_boxes_are_in_their_final_places_while_the_diagram_builds(self):
        raw = diag(steps=[dict(at=24), dict(at=48), dict(at=72)])
        p = plan_of([raw], tokens=ST)
        e0, e1 = el(p, 10, "d"), el(p, 100, "d")
        self.assertEqual(e0["vars"]["--plate-bg"], "transparent")
        self.assertEqual(e0["vars"]["--pl-bw"], "0px")
        pos = lambda e: [(e["parts"][f"node.{i}"]["css"]["left"], e["parts"][f"node.{i}"]["css"]["top"]) for i in range(3)]
        self.assertEqual(pos(e0), pos(e1))
        self.assertTrue(all(e0["parts"][f"node.{i}"]["h"] for i in range(3)))

    def test_pop_scale_goes_from_small_to_over_to_one(self):
        p = plan_of([diag()], tokens=ST)
        it = p.items[0]
        self.assertEqual((P_pop(it, 0), P_pop(it, 0.6), P_pop(it, 1)), (0.8, 1.05, 1.0))

    def test_diagram_footprint_includes_tilt_growth_and_shadow(self):
        tk = G.merge_tokens(ST)
        foot = G.sticker_foot(tk, 1.0, diag())
        w, h = foot(200, 80, 0)  # a plain box: scale 1, 2 degrees, shadow 8 and 10
        self.assertGreater(w, 200 + 8)
        self.assertGreater(h, 80 + 10)
        w2, h2 = foot(200, 80, 2)  # the accent box: 4 degrees and 12 % larger
        self.assertGreater(w2, 200 * 1.12 + 8)
        self.assertGreater(h2, 80 * 1.12 + 10)

    def test_the_footprint_is_what_a_row_needs(self):
        wf = lambda s: len(s) * 0.55
        kw = G.diagram_geometry(diag(), 1080, 1920, G.merge_tokens(ST), wf)
        r = G.diagram_fit(**kw)
        self.assertTrue(r["ok"])
        clean = G.diagram_fit(**G.diagram_geometry(diag(), 1080, 1920, G.merge_tokens({}), wf))
        fw = kw["foot"](r["nw"], r["nh"], 2)[0]
        self.assertGreater(fw, r["nw"] * 1.12)
        xs = sorted(c[0] for c in r["ctr"])
        self.assertTrue(all(b - a >= r["nw"] for a, b in zip(xs, xs[1:])))
        self.assertTrue(clean["ok"])

    def test_the_footprint_sets_the_plate_size_and_a_column_counts_each_boxs_own(self):
        wf = lambda s: len(s) * 0.55
        tk = G.merge_tokens(ST)
        g = diag(layout="column")
        r = G.diagram_fit(**G.diagram_geometry(g, 1080, 1920, tk, wf))
        foot = G.sticker_foot(tk, 1.0, g)
        self.assertGreaterEqual(r["h"], sum(foot(r["nw"], r["nh"], i)[1] for i in range(3)))


def P_pop(it, p):
    from stickman_shorts import gfx_plan as P
    return round(P.pop_scale(it, p), 4)


if __name__ == "__main__":
    unittest.main()
