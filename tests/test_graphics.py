"""Graphics layer (SPEC section 13): validation, easing, anchors, states at exact frames, text fitting, cache keys, manifest and report. Everything runs without a
browser except the last class, which is skipped when no Chrome or Chromium is found."""
import contextlib
import hashlib
import json
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from helpers import FIXTURES, episode, make_frames, synth_timeline
from stickman_shorts import config, gfx_plan as P, gfx_render as R, graphics as G, library, plan, segments

FIX = FIXTURES / "graphics"
LINES = [dict(start=24 * i, end=24 * i + 20) for i in range(5)]
FPS = 24


def mono(strings, weight, family):
    """a monospace stand-in for the browser: every character is 0.55 em wide (widths at 100 px)"""
    return [len(s) * 55.0 for s in strings]


def fixture():
    return json.loads((FIX / "episode.json").read_text(encoding="utf-8"))


def item(**kw):
    return dict(dict(id="t", type="title", text="Hello", at=0, until=4, anchor={"grid": "center"}), **kw)


def plan_of(items, tracks=None, tokens=None, W=1080, H=1920, frames=240):
    items = G.resolve_items(items, LINES, FPS, frames, 0.12)
    idx = G.scan_templates()
    its = []
    for r in items:
        tid = f"gfx_{r['type']}"
        its.append(P.Item(r, tokens, tid, library.resolve_params(idx[tid]["meta"], r.get("params"))[0]))
    return P.Plan(its, P.Ctx(W, H, FPS, frames, G.merge_tokens(tokens), mono, tracks))


def el(p, f, id_="t"):
    return next(e for e in p.state(f)["els"] if e["id"] == id_)


def errs(raw):
    with mock.patch.object(R, "find_browser", return_value="/x/chrome"):
        return G.validate(raw)


class ValidationTests(unittest.TestCase):
    def with_items(self, *gl, **over):
        return dict(fixture(), graphics=list(gl), **over)

    def has(self, raw, text):
        e = errs(raw)
        self.assertTrue(any(text in x for x in e), (text, e))

    def test_fixture_covers_everything_and_is_valid(self):
        self.assertEqual(errs(fixture()), [])
        gl = fixture()["graphics"]
        self.assertEqual({g["type"] for g in gl}, set(G.ELEMENTS))
        self.assertTrue(set(G.VERBS_IN) <= {g[k]["verb"] for g in gl for k in ("in", "out") if k in g} | {"cut"})
        self.assertEqual({g.get("mode", "overlay") for g in gl}, set(G.MODES))
        self.assertTrue(any("grid" in g.get("anchor", {}) for g in gl) and any("cast" in g.get("anchor", {}) for g in gl))

    def test_unknown_field_and_required_fields_name_the_path(self):
        self.has(self.with_items(item(colour="x")), "graphics[0].colour: unknown field")
        self.has(self.with_items(dict(id="t", type="title", text="x", at=0)), "graphics[0].until")
        self.has(self.with_items(dict(id="t", type="nope", at=0, until=1)), "graphics[0].type")
        self.has(self.with_items(item(), item()), "used twice")
        self.has(self.with_items(item(at="soon")), "graphics[0].at")

    def test_a_word_cue_is_judged_against_the_lines_alignment(self):
        raw = self.with_items(item(at="line:1@word:2", until=30, steps=[dict(at="line:1@word:1+0.2s")]))
        raw["lines"] = [dict(ln) for ln in raw["lines"]]
        raw["lines"][0]["alignment"] = [dict(w="a", s=0.0, e=0.2), dict(w="b", s=0.3, e=0.5)]
        self.assertEqual([e for e in errs(raw) if "bad cue" in e], [])
        raw["graphics"][0]["at"] = "line:1@word:3"
        self.has(raw, "graphics[0].at: bad cue 'line:1@word:3': line 1 has 2 aligned words")
        raw["graphics"][0]["at"] = "line:2@word:1"
        self.has(raw, "line 2 has no alignment")

    def test_cues_use_the_shared_parser(self):
        for cue in config.CUE_SYNTAXES:
            cue = float(cue) if cue[0].isdigit() else cue
            got = [e for e in errs(self.with_items(item(at=cue, until=30))) if "graphics[0].at" in e]
            if "@word" in str(cue):  # a word cue needs the line's alignment, which this fixture has not: the shared parser says so
                self.assertIn("has no alignment", got[0], cue)
            else:
                self.assertEqual(got, [], cue)
        r = G.resolve_items([item(at="line:3+1.5s", until="line:3+3s")], LINES, FPS, 400, 0.12)[0]
        self.assertEqual((r["at"], r["until"]), (config.parse_cue("line:3+1.5s", LINES, FPS, 0.12), config.parse_cue("line:3+3s", LINES, FPS, 0.12)))
        with self.assertRaises(G.GraphicsError):
            G.resolve_items([item(at=3, until=2)], LINES, FPS, 400, 0.12)
        with self.assertRaises(G.GraphicsError):
            G.resolve_items([item(at=99)], LINES, FPS, 100, 0.12)

    def test_content_per_element(self):
        arrow = dict(id="a", type="arrow", at=0, until=1)
        cases = [(dict(arrow, **{"from": {"grid": "top"}}), "to"), (dict(id="c", type="callout", text="x", at=0, until=1), "target"),
                 (dict(id="i", type="image", src="queue.png", at=0, until=1), "licence"), (dict(id="n", type="counter", at=0, until=1), "count"),
                 (dict(id="b", type="bar_chart", data=[], at=0, until=1), "data"), (dict(id="l", type="line_chart", data=[{"label": "a", "value": "x"}], at=0, until=1), "value"),
                 (dict(id="d", type="diagram", nodes=[{"id": "a", "text": "A"}], edges=[{"from": "a", "to": "z"}], at=0, until=1), "edges[0]"),
                 (dict(id="m", type="timeline", events=[{"label": "a"}], at=0, until=1), "pos"), (dict(id="x", type="title", at=0, until=1), "text")]
        for g, field in cases:
            self.has(self.with_items(g), field)

    def test_verbs_effects_and_modes(self):
        self.has(self.with_items(item(**{"in": {"verb": "wobble"}})), "graphics[0].in.verb")
        self.has(self.with_items(item(emphasize=[{"at": 1, "effect": "shake"}])), "effect")
        self.has(self.with_items(item(mode="wall")), "graphics[0].mode")

    def test_anchors(self):
        self.has(self.with_items(item(anchor={"grid": "top", "cast": "ann", "part": "head"})), "graphics[0].anchor")
        self.has(self.with_items(item(anchor={"cast": "zed", "part": "head"})), "zed")
        self.has(self.with_items(item(anchor={"cast": "ann", "part": "knee"})), "graphics[0].anchor.part")
        self.has(self.with_items(item(anchor={"grid": "middle"})), "graphics[0].anchor.grid")
        self.has(self.with_items(item(anchor={"cast": "ann", "part": "head", "offscreen": "fade"})), "offscreen")
        self.assertEqual(errs(self.with_items(item(anchor={"cast": "ann", "part": "head", "offscreen": "hide", "dy": -4}))), [])
        self.assertEqual(errs(self.with_items(item(anchor={"cast": "ann", "part": "head_top"}))), [])

    def test_a_set_part_anchor_must_exist_for_the_sets_params(self):
        room = lambda dressing: {"world": {"sets": {"den": {"use": "room", "params": {"dressing": dressing}}}}}
        self.assertEqual(errs(self.with_items(item(anchor={"prop": "den.sofa"}), **room("home"))), [])
        self.has(self.with_items(item(anchor={"prop": "den.sofa"}), **room("office")), "exists only with dressing = home")
        self.has(self.with_items(item(anchor={"prop": "den.nope"}), **room("home")), "set den has no part 'nope'")

    def test_all_runs_mux_without_the_mux_only_flag(self):
        from stickman_shorts import cli
        a = cli.build_parser().parse_args(["all", "x"])
        mp4 = mock.Mock()
        mp4.stat.return_value.st_size = 1
        with mock.patch.multiple(cli, ensure_prep=mock.DEFAULT, ensure_plan=mock.DEFAULT, render_lock=mock.MagicMock(), build_graphics=mock.Mock(return_value=(None, True)),
                                 current_keys=mock.DEFAULT, out=mock.DEFAULT), \
                mock.patch.object(cli.config, "resolve"), mock.patch.object(cli.gfx_render, "require_browser"), mock.patch.object(cli.transitions, "bake", return_value=None), \
                mock.patch.object(cli.manifest, "write"), mock.patch.object(cli.media, "mux", return_value=mp4) as mux:
            cli.cmd_mux(a)
        self.assertTrue(mux.call_args.kwargs["report"])

    def test_style_tokens(self):
        for tokens, text in (({"colors": {"ink": "red"}}, "style.graphics.colors.ink"), ({"sizes": {"huge": 3}}, "style.graphics.sizes.huge"),
                             ({"bogus": 1}, "style.graphics.bogus"), ({"ease": "wiggle"}, "style.graphics.ease"), ({"font": {"files": [{"file": "f.ttf"}]}}, "licence")):
            self.has(dict(fixture(), style={"graphics": tokens}), text)
        self.has(self.with_items(item(style={"safe_area": {"top": 1}})), "graphics[0].style")  # global only

    def test_image_paths_stay_inside_the_episode_or_library(self):
        for bad in ("../x.png", "/etc/passwd"):
            self.has(self.with_items(dict(id="i", type="image", src=bad, licence="own", at=0, until=1)), "graphics[0].src")

    def test_validation_needs_no_browser_it_only_warns(self):
        raw = fixture()
        with mock.patch.object(R, "find_browser", return_value=None):
            self.assertEqual(G.validate(raw), [])  # structure only: no error without a browser
            self.assertEqual(config.validate(raw), [])
            w = config.warnings(raw)
            self.assertEqual(len([x for x in w if x.startswith("graphics:")]), 1)
            self.assertIn("STICKMAN_CHROME", w[0])
            raw.pop("graphics")
            self.assertEqual(config.warnings(raw), [])  # not looked for when unused
        with mock.patch.object(R, "find_browser", return_value="/x/chrome"):
            self.assertEqual(config.warnings(fixture()), [])

    def test_the_browser_error_comes_at_render_time(self):
        cfg = dict(graphics=[item()], style={})
        with mock.patch.object(R, "find_browser", return_value=None):
            with self.assertRaises(config.CliError) as e:
                R.require_browser(cfg)
            self.assertIn("none was found", str(e.exception))
            self.assertIsNone(R.require_browser(dict(graphics=[], style={})))  # no graphics: no lookup, no error

    def test_plate_field_and_tokens(self):
        for v in (True, False, "auto"):
            self.assertEqual(errs(self.with_items(item(plate=v))), [])
        self.has(self.with_items(item(plate="sometimes")), "graphics[0].plate")
        self.has(dict(fixture(), style={"graphics": {"plate": "maybe"}}), "style.graphics.plate")
        self.has(dict(fixture(), style={"graphics": {"plate_contrast": 40}}), "style.graphics.plate_contrast")
        self.assertEqual(errs(self.with_items(item(style={"shadow": True, "plate": "auto"}))), [])

    def test_browser_lookup_order(self):
        names = {"chromium": "/bin/chromium", "mine": "/bin/mine"}
        with mock.patch("shutil.which", side_effect=names.get):
            self.assertEqual(R.find_browser(None, {}), "/bin/chromium")
            self.assertEqual(R.find_browser("mine", {}), "mine")
            self.assertEqual(R.find_browser("mine", {"STICKMAN_CHROME": "chromium"}), "chromium")  # the environment wins over the config
            self.assertIsNone(R.find_browser("absent", {}))  # a named browser that is missing is an error, not a fallback

    def test_config_validation_reaches_graphics_and_the_style_group(self):
        self.assertTrue(any(e.startswith("graphics[0].nope") for e in config.validate(episode(graphics=[item(nope=1)]))))
        self.assertTrue(any(e.startswith("style.graphics.bogus") for e in config.validate(episode(style={"graphics": {"bogus": 1}}))))
        self.assertEqual([e for e in config.validate(episode()) if "graphics" in e], [])

    def test_templates_are_all_there(self):
        self.assertEqual(G.template_errors(), [])
        self.assertEqual({v["meta"]["element"] for v in G.scan_templates().values()}, set(G.ELEMENTS))

    def test_caps_lists_the_graphics_vocabulary(self):
        c = G.caps()
        self.assertEqual(set(c["elements"]), set(G.ELEMENTS))
        self.assertEqual(c["modes"], list(G.MODES))
        self.assertTrue({"fade", "scale", "draw_on", "type_on", "cut"} <= set(c["verbs"]["in"]))
        self.assertIn("head", c["anchors"]["cast_parts"])
        self.assertEqual(c["anchors"]["offscreen"], ["hold", "hide"])
        self.assertIn("colors.accent", c["style"])


class MathTests(unittest.TestCase):
    def test_easing_endpoints_and_shape(self):
        for name in G.EASES:
            self.assertAlmostEqual(G.ease(name, 0), 0, places=9)
            self.assertAlmostEqual(G.ease(name, 1), 1, places=9)
        self.assertEqual(G.ease("linear", 0.25), 0.25)
        self.assertEqual(G.ease("in_quad", 0.5), 0.25)
        self.assertEqual(G.ease("out_quad", 0.5), 0.75)
        self.assertAlmostEqual(G.ease("in_out_cubic", 0.5), 0.5)
        self.assertAlmostEqual(G.ease("out_cubic", 0.5), 0.875)
        self.assertGreater(max(G.ease("out_back", u / 100) for u in range(101)), 1.0)
        self.assertEqual((G.ease("linear", -1), G.ease("linear", 2)), (0, 1))
        with self.assertRaises(ValueError):
            G.ease("nope", 0.5)

    def test_chain_runs_each_entry_from_the_previous_target(self):
        ents = [dict(at=10, dur=1, ease="linear", to=10.0), dict(at=60, dur=1, ease="linear", to=0.0)]
        self.assertEqual(G.chain(5, 0.0, ents, FPS, "linear"), 0.0)
        self.assertAlmostEqual(G.chain(22, 0.0, ents, FPS, "linear"), 5.0)
        self.assertEqual(G.chain(40, 0.0, ents, FPS, "linear"), 10.0)
        self.assertAlmostEqual(G.chain(72, 0.0, ents, FPS, "linear"), 5.0)
        self.assertEqual(G.chain(3, [1, 2], [dict(at=0, dur=0, to=[3, 4])], FPS, "linear"), [3, 4])

    def test_number_format_and_contrast(self):
        self.assertEqual(G.number(1234567.891, dict(decimals=1, thousands=",", prefix="$", suffix=" k")), "$1,234,567.9 k")
        self.assertEqual(G.number(-5, None), "-5")
        self.assertEqual(G.number(0.5, dict(decimals=2)), "0.50")
        self.assertEqual(G.contrast("#000000", "#ffffff"), 21.0)
        self.assertEqual(G.contrast("#777777", "#777777"), 1.0)
        self.assertAlmostEqual(G.contrast("#767676", "#ffffff"), 4.54, places=2)

    def test_fit_text_shrinks_then_wraps_and_never_overflows(self):
        w = lambda s: len(s) * 0.5
        r = G.fit_text(w, "hello", 100, 60, 400)
        self.assertEqual((r["size"], r["lines"], r["shrunk"], r["wrapped"]), (100, ["hello"], False, False))
        r = G.fit_text(w, "hello world", 100, 60, 400)  # 550 px at 100: shrinks, still one line
        self.assertEqual(r["lines"], ["hello world"])
        self.assertTrue(r["shrunk"] and 60 <= r["size"] < 100 and r["w"] <= 400 + 1e-6)
        r = G.fit_text(w, "hello brave new world", 100, 60, 400)  # not even at the minimum: wraps there
        self.assertEqual(r["size"], 60)
        self.assertTrue(r["wrapped"] and all(len(x) * 0.5 * 60 <= 400 for x in r["lines"]))
        r = G.fit_text(w, "a" * 40, 100, 60, 300)  # one long word breaks between characters
        self.assertTrue(len(r["lines"]) > 1 and r["w"] <= 300 + 1e-6)
        r = G.fit_text(w, "hello brave new world again and again", 100, 60, 300, max_h=150)  # too tall: shrinks below the minimum
        self.assertLessEqual(r["h"], 150)
        self.assertLess(r["size"], 60)
        self.assertEqual(G.fit_text(w, "a\nbb", 50, 20, 400)["lines"], ["a", "bb"])  # explicit breaks stay

    def test_track_policy_and_interpolation(self):
        s = [[0.1, 0.1, 1], [0.2, 0.2, 1], [None, None, 0], [1.4, 0.5, 0], None, [0.5, 0.5, 1]]
        hold, hide = G.Track(s, "hold"), G.Track(s, "hide")
        self.assertEqual(hold.at(1), (0.2, 0.2, True))
        self.assertEqual(hold.at(2), (0.2, 0.2, False))  # behind the camera: the last position, flagged not visible
        self.assertEqual(hold.at(3), (0.2, 0.2, False))  # off screen: held
        self.assertEqual(hold.at(4), (0.2, 0.2, False))
        self.assertEqual(hide.at(3), (None, None, False))
        self.assertEqual(hide.at(5), (0.5, 0.5, True))
        x, y, v = hold.at(0.5)
        self.assertAlmostEqual(x, 0.15)
        self.assertTrue(v)
        self.assertEqual(hold.at(99)[:2], (0.5, 0.5))  # clamped to the sampled range
        self.assertEqual(G.Track([None, [0.3, 0.3, 1]], "hold").at(0), (None, None, False))  # nothing seen yet: nothing to hold

    def test_anchor_specs_collects_every_3d_anchor(self):
        specs = G.anchor_specs(fixture()["graphics"])
        for k in ("cast:ann:head", "cast:ann:hand_right", "cast:bob:head"):
            self.assertIn(k, specs)
        self.assertEqual(G.anchor_specs([item()]), {})


class StateTests(unittest.TestCase):
    CUT = {"in": {"verb": "cut"}, "out": {"verb": "cut"}}

    def test_fade_in_midpoint_and_the_until_frame(self):
        p = plan_of([item(**{"in": {"verb": "fade", "dur": 0.5, "ease": "linear"}, "out": {"verb": "cut"}})])
        self.assertEqual(el(p, 0)["o"], 0.0)
        self.assertAlmostEqual(el(p, 6)["o"], 0.5)  # 0.5 s = 12 frames
        self.assertEqual(el(p, 12)["o"], 1.0)
        self.assertEqual(el(p, 95)["o"], 1.0)
        self.assertEqual(p.state(96)["els"], [])  # `until` (4 s) is the first frame without it
        self.assertEqual(p.visible_frames(), list(range(0, 96)))

    def test_out_verb_ends_at_until(self):
        p = plan_of([item(**{"in": {"verb": "cut"}, "out": {"verb": "fade", "dur": 1, "ease": "linear"}})])
        self.assertEqual(el(p, 72)["o"], 1.0)
        self.assertAlmostEqual(el(p, 84)["o"], 0.5)
        self.assertLess(el(p, 95)["o"], 0.1)

    def test_scale_in(self):
        p = plan_of([item(**{"in": {"verb": "scale", "dur": 0.5, "ease": "linear"}})])
        self.assertLess(el(p, 0)["sx"], el(p, 6)["sx"])
        self.assertLess(el(p, 6)["sx"], el(p, 12)["sx"])
        self.assertEqual(el(p, 12)["sx"], 1.0)

    def test_type_on_splits_typed_and_rest(self):
        p = plan_of([item(text="abcdefghij", **{"in": {"verb": "type_on", "dur": 1, "ease": "linear"}})])
        t = el(p, 12)["parts"]["text"]
        self.assertEqual((t["t"], t["r"]), ("abcde", "fghij"))  # the rest is laid out but hidden, so the box does not move
        self.assertEqual(el(p, 24)["parts"]["text"]["t"], "abcdefghij")
        self.assertEqual(el(p, 0)["parts"]["text"]["t"], "")

    def test_draw_on_arrow(self):
        a = dict(id="a", type="arrow", at=0, until=4, **{"from": {"grid": "top_left"}, "to": {"grid": "bottom_right"}, "in": {"verb": "draw_on", "dur": 1, "ease": "linear"}})
        p = plan_of([a])
        off = lambda f: el(p, f, "a")["parts"]["line"]["a"]["stroke-dashoffset"]  # pathLength 1: the offset is the share still undrawn
        self.assertEqual([off(0), off(6), off(12), off(24)], [1.0, 0.75, 0.5, 0.0])
        self.assertTrue(el(p, 6, "a")["parts"]["head"]["h"])  # the head appears once the shaft is done
        self.assertFalse(el(p, 30, "a")["parts"]["head"]["h"])

    def test_counter_value_follows_the_ease_and_steps(self):
        c = dict(id="c", type="counter", at=0, until=6, count={"from": 0, "to": 100, "dur": 1, "ease": "linear"}, anchor={"grid": "center"},
                 steps=[{"at": 3, "dur": 1, "value": 200, "ease": "linear"}])
        p = plan_of([c])
        n = lambda f: el(p, f, "c")["value"]
        self.assertEqual([n(0), n(12), n(24), n(48)], [0, 50, 100, 100])
        self.assertEqual((n(72 + 12), n(72 + 24), n(130)), (150, 200, 200))
        self.assertIn("150", json.dumps(el(p, 84, "c")["parts"]))

    def test_steps_reveal_chart_bars_in_order(self):
        d = [dict(label=c, value=v) for c, v in (("a", 10), ("b", 20), ("c", 30))]
        b = dict(id="b", type="bar_chart", data=d, at=0, until=6, anchor={"grid": "center"}, steps=[{"at": 1, "dur": 0.5}, {"at": 2, "dur": 0.5}, {"at": 3, "dur": 0.5}], **self.CUT)
        p = plan_of([b])
        height = lambda f, i: el(p, f, "b")["parts"][f"bar.{i}"]["css"]["height"]
        grown = lambda f: [height(f, i) > 0 for i in range(3)]
        self.assertEqual(grown(0), [False] * 3)
        self.assertEqual(grown(24 + 14), [True, False, False])
        self.assertEqual(grown(48 + 14), [True, True, False])
        self.assertEqual(grown(24 * 5), [True] * 3)
        self.assertAlmostEqual(height(24 * 5, 2) / height(24 * 5, 0), 3.0, places=2)  # heights follow the values

    def test_word_steps_on_text(self):
        steps = [{"at": s, "dur": 0} for s in (1, 2, 3)]
        p = plan_of([item(text="one two three", steps=steps, **self.CUT)])
        t = lambda f: el(p, f)["parts"]["text"]["t"]
        self.assertEqual([t(0), t(24), t(48), t(72)], ["", "one", "one two", "one two three"])

    def test_fewer_steps_than_items_reveal_in_chunks(self):
        n = [dict(id=c, text=c.upper()) for c in "abcd"]
        g = dict(id="g", type="diagram", nodes=n, at=0, until=6, anchor={"grid": "center"}, steps=[{"at": 1, "dur": 0}, {"at": 3, "dur": 0}], **self.CUT)
        p = plan_of([g])
        shown = lambda f: [not el(p, f, "g")["parts"][f"node.{i}"]["h"] for i in range(4)]
        self.assertEqual(shown(30), [True, True, False, False])
        self.assertEqual(shown(80), [True] * 4)

    def test_move_between_grid_anchors_and_emphasis(self):
        p = plan_of([item(anchor={"grid": "left"}, until=6, **self.CUT, move=[{"at": 1, "to": {"grid": "right"}, "dur": 1, "ease": "linear"}],
                          emphasize=[{"at": 3, "effect": "pulse", "dur": 1, "amount": 0.2}])])
        x = lambda f: el(p, f)["x"]
        self.assertEqual(x(0), x(24))
        self.assertLess(x(24), x(36))
        self.assertLess(x(36), x(48))
        self.assertAlmostEqual(x(36) - x(24), x(48) - x(36), delta=0.01)  # linear
        self.assertEqual(x(48), x(100))
        self.assertGreater(el(p, 72 + 12)["sx"], 1.0)
        self.assertEqual(el(p, 72 + 30)["sx"], 1.0)

    def test_transform_and_colour_emphasis(self):
        p = plan_of([item(until=6, **self.CUT, transform=[{"at": 1, "dur": 1, "ease": "linear", "scale": 2.0, "rotate": 90}],
                          emphasize=[{"at": 3, "effect": "color", "dur": 0.5, "hold": True}])])
        self.assertEqual(el(p, 0)["vars"]["--ink"], G.TOKENS["colors"]["ink"])
        self.assertEqual(el(p, 130)["vars"]["--ink"], G.TOKENS["colors"]["accent"])
        self.assertAlmostEqual(el(p, 36)["sx"], 1.5)
        self.assertAlmostEqual(el(p, 36)["rot"], 45.0)

    def test_3d_anchor_follows_and_the_offscreen_policy(self):
        tr = {"cast:ann:head": [[0.2 + 0.01 * f, 0.5, 1 if f < 10 else 0] for f in range(240)]}
        a = {"cast": "ann", "part": "head"}
        mid = lambda p, f: el(p, f)["x"] + el(p, f)["w"] / 2
        p = plan_of([item(anchor=dict(a, offscreen="hold"), **self.CUT)], tracks=dict(tr))
        self.assertAlmostEqual(mid(p, 5), 0.25 * 1080, delta=1.0)
        self.assertAlmostEqual(mid(p, 9), 0.29 * 1080, delta=1.0)
        self.assertAlmostEqual(mid(p, 50), mid(p, 9), delta=1.0)  # hold: stays where it was last seen
        p = plan_of([item(anchor=a, **self.CUT)], tracks=dict(tr))  # the default is hide
        self.assertEqual(len(p.state(5)["els"]), 1)
        self.assertEqual(p.state(50)["els"], [])  # hide: gone while the anchor is off screen
        with self.assertRaises(G.GraphicsError):
            plan_of([item(anchor=a)]).state(0)

    def test_boxes_stay_in_the_safe_area(self):
        p = plan_of([item(text="a very long headline " * 6, anchor={"grid": "left"}, **self.CUT)])
        x0, y0, x1, y1 = p.cx.safe
        b = el(p, 10)["bbox"]
        self.assertTrue(x0 - 0.01 <= b[0] and b[2] <= x1 + 0.01 and y0 - 0.01 <= b[1] and b[3] <= y1 + 0.01)
        edge = {"cast:ann:head": [[0.995, 0.01, 1]] * 240}
        b = el(plan_of([item(anchor={"cast": "ann", "part": "head"}, **self.CUT)], tracks=edge), 10)["bbox"]
        self.assertTrue(b[2] <= x1 + 0.01 and b[1] >= y0 - 0.01)

    def test_board_mode(self):
        p = plan_of([item(mode="board", style={"colors": {"board": "#102030"}}, **self.CUT)])
        b = p.state(24)["boards"]
        self.assertEqual((b[0]["color"], b[0]["o"]), ("#102030", 1.0))
        self.assertEqual(plan_of([item()]).state(24)["boards"], [])

    def test_diagram_layouts_stay_inside_their_box(self):
        n = [dict(id=c, text=c.upper()) for c in "abcde"]
        for lay in G.LAYOUTS:
            nodes = [dict(x, x=10 + 20 * i, y=20 + 10 * i) for i, x in enumerate(n)] if lay == "explicit" else n
            g = dict(id="g", type="diagram", nodes=nodes, edges=[{"from": "a", "to": "b"}], layout=lay, at=0, until=4, anchor={"grid": "center"}, **self.CUT)
            s = el(plan_of([g]), 20, "g")
            for i in range(5):
                c = s["parts"][f"node.{i}"]["css"]
                self.assertTrue(-0.01 <= c["left"] and c["left"] + c["width"] <= s["w"] + 0.01 and -0.01 <= c["top"] and c["top"] + c["height"] <= s["h"] + 0.01, (lay, i))

    def test_edges_stop_at_the_node_borders(self):
        g = dict(id="g", type="diagram", nodes=[dict(id="a", text="A"), dict(id="b", text="B")], edges=[{"from": "a", "to": "b"}], at=0, until=4, anchor={"grid": "center"}, **self.CUT)
        s = el(plan_of([g]), 20, "g")["parts"]
        na, nb, e = s["node.0"]["css"], s["node.1"]["css"], s["edge.0"]["a"]
        self.assertGreaterEqual(e["x1"], na["left"] + na["width"] - 0.01)
        self.assertLessEqual(e["x2"], nb["left"] + 0.01)

    def test_states_are_pure_functions_of_the_frame(self):
        a, b = plan_of([item()]), plan_of([item()])
        self.assertEqual(json.dumps(a.state(30), sort_keys=True), json.dumps(b.state(30), sort_keys=True))
        self.assertEqual(json.dumps(a.state(30), sort_keys=True), json.dumps(a.state(30), sort_keys=True))
        self.assertEqual(sorted(a.dump(), key=int), [str(f) for f in a.visible_frames()])

    def test_every_fixture_element_lays_out_at_both_sizes(self):
        raw = fixture()["graphics"]
        tracks = {k: [[0.5, 0.4, 1]] * 400 for k in G.anchor_specs(raw)}
        items = [dict(g, at=0, until=3, **self.CUT) for g in raw if g["type"] != "image"]
        for g in items:
            for k in ("steps", "move", "transform", "emphasize"):
                g.pop(k, None)
            if g["type"] == "counter":
                g["count"].pop("at", None)
        for W, H in ((1080, 1920), (540, 960)):
            p = plan_of(items, tracks=tracks, tokens=fixture()["style"]["graphics"], W=W, H=H, frames=400)
            for f in (0, 12, 36, 71):
                p.state(f)
            self.assertEqual({e["type"] for e in p.state(60)["els"]}, set(G.ELEMENTS) - {"image"})


class LayerTests(unittest.TestCase):
    """cache keys, manifest and report on the fixture episode, with the browser faked out"""

    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        cls.root = Path(cls.td.name) / "ep"
        shutil.copytree(FIX, cls.root)
        cls.lines, cls.frames = synth_timeline([2.0] * 5, ["ann", "bob", "ann", "bob", "ann"], tail=6.0)
        cls.base = cls.keys(cls.build())

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    @classmethod
    def build(cls, raw=None, chrome="Chrome 1", size=None):
        (cls.root / "episode.json").write_text(json.dumps(raw or fixture()), encoding="utf-8")
        cfg = config.resolve(cls.root)
        env = {c["id"]: [0.0] * cls.frames for c in cfg["cast"]}
        scene = plan.build_scene(cfg, dict(fps=24, frames=cls.frames, duration=cls.frames / 24, lines=cls.lines, env=env))
        cls.scene, cls.cfg = scene, cfg
        anchors = {k: [[0.5, 0.5, 1]] * cls.frames for k in G.anchor_specs(cfg["graphics"])}
        with cls.mocks(chrome):
            return R.Gfx(cfg, scene, size, anchors=anchors)

    @staticmethod
    @contextlib.contextmanager
    def mocks(chrome="Chrome 1"):
        """no browser: a fixed Chrome version and monospace text widths"""
        with mock.patch.object(R, "find_browser", return_value="/x/chrome"), mock.patch.object(R, "browser_version", return_value=chrome), \
                mock.patch.object(R.Measurer, "__call__", lambda self, s, w, f: mono(s, w, f)), mock.patch.object(R.Measurer, "save", lambda self: None):
            yield

    @staticmethod
    def keys(g):
        return {s["id"]: g.layer_key(s) for s in g.seg_list()}

    @staticmethod
    def edit(fn):
        raw = fixture()
        fn(raw)
        return raw

    def test_keys_are_stable_and_per_segment(self):
        self.assertEqual(self.keys(self.build()), self.base)
        self.assertEqual(set(self.base), {"s1", "s2"})
        self.assertEqual(len(set(self.base.values())), 2)

    def test_keys_change_with_content_only_where_the_item_shows(self):
        k = self.keys(self.build(self.edit(lambda r: r["graphics"][0].update(text="Another title"))))  # the title shows in s1 only
        self.assertNotEqual(k["s1"], self.base["s1"])
        self.assertEqual(k["s2"], self.base["s2"])
        k = self.keys(self.build(self.edit(lambda r: next(g for g in r["graphics"] if g["id"] == "bars")["data"][0].update(value=99))))  # s2 only
        self.assertEqual(k["s1"], self.base["s1"])
        self.assertNotEqual(k["s2"], self.base["s2"])

    def test_keys_change_with_style_template_chrome_and_size(self):
        every = lambda k: all(k[s] != self.base[s] for s in self.base)
        self.assertTrue(every(self.keys(self.build(self.edit(lambda r: r["style"]["graphics"].update(stroke=9))))))
        self.assertTrue(every(self.keys(self.build(chrome="Chrome 2"))))
        self.assertTrue(every(self.keys(self.build(size=(540, 960)))))
        with mock.patch.object(G, "template_sha", return_value="changed"):
            self.assertNotEqual(self.keys(self.build())["s1"], self.base["s1"])

    def test_keys_ignore_unrelated_edits(self):
        self.assertEqual(self.keys(self.build(self.edit(lambda r: r.update(title="Another episode title")))), self.base)
        self.assertEqual(self.keys(self.build(self.edit(lambda r: r["cast"]["ann"].update(name="Anna")))), self.base)

    def test_graphics_never_touch_the_3d_keys(self):
        extra = dict(engine="e1", assets={"street": "a1"}, blender="Blender 5.0.1")
        a = self.build()
        before = segments.keys_of(self.scene, extra)
        b = self.build(self.edit(lambda r: (r["graphics"][0].update(text="Edited"), r["graphics"].pop(), r["style"]["graphics"].update(stroke=7))))
        self.assertEqual(segments.keys_of(self.scene, extra), before)
        self.assertNotIn("graphics", json.dumps(self.scene))
        self.assertNotEqual(self.keys(a), self.keys(b))

    def test_no_graphics_leaves_the_scene_alone(self):
        raw = fixture()
        raw.pop("graphics")
        raw["style"].pop("graphics")
        self.build()
        with_graphics = json.dumps(self.scene, sort_keys=True)
        cfg = config.resolve(self.root)  # the episode as last written (with graphics) ...
        self.assertTrue(cfg["graphics"])
        (self.root / "episode.json").write_text(json.dumps(raw), encoding="utf-8")
        cfg = config.resolve(self.root)  # ... and without
        self.assertEqual(cfg["graphics"], [])
        env = {c["id"]: [0.0] * self.frames for c in cfg["cast"]}
        scene = plan.build_scene(cfg, dict(fps=24, frames=self.frames, duration=self.frames / 24, lines=self.lines, env=env))
        self.assertEqual(json.dumps(scene, sort_keys=True), with_graphics)  # graphics are not part of the scene

    def test_manifest_block_fields(self):
        self.build()
        with mock.patch.object(R, "browser_version", return_value="Chrome 1"), mock.patch.object(R, "find_browser", return_value="/x/chrome"):
            m = R.manifest_block(self.cfg, self.scene)
        self.assertEqual(m["chrome"], dict(version="Chrome 1"))
        self.assertEqual(set(m["templates"]), {f"gfx_{t}" for t in G.ELEMENTS})
        for v in m["templates"].values():
            self.assertTrue(len(v["sha256"]) == 64 and v["licence"])
        img = m["images"][0]
        self.assertEqual((img["id"], img["file"], img["sha256"]), ("ticket", "queue.png", hashlib.sha256((self.root / "queue.png").read_bytes()).hexdigest()))
        self.assertIn("CC0", img["licence"])
        self.assertEqual(m["items"], len(fixture()["graphics"]))
        self.assertTrue(any("remote-debugging-pipe" in f for f in m["flags"]) and any("host-resolver-rules" in f for f in m["flags"]))
        self.assertEqual(len(m["code_sha256"]), 64)

    def make3d(self, g):
        """3D frames to measure against: a flat mid-blue picture for every frame"""
        make_frames(g.cfg["paths"]["frames"], self.frames, "108x192")

    def test_report_fields(self):
        g = self.build()
        self.make3d(g)
        with self.mocks():
            rep = R.report(g)
        rows = {r["id"]: r for r in rep["elements"]}
        self.assertEqual(set(rows), {x["id"] for x in fixture()["graphics"]})
        t = rows["title"]
        self.assertEqual((rep["width"], rep["height"]), (1080, 1920))
        self.assertTrue(t["text_inside_safe_area"] and t["strokes_inside_safe_area"] and t["text"])
        self.assertAlmostEqual(t["min_font_share_of_height"], t["min_font_px"] / 1920, places=3)
        self.assertEqual(t["contrast"]["against"], "plate")
        self.assertGreaterEqual(t["contrast"]["ratio"], 4.5)
        self.assertEqual(t["contrast_plate"], t["contrast"]["ratio"])  # the plate-versus-ink figure stays a separate field
        self.assertIn("5th-percentile", rep["contrast_basis"])
        self.assertEqual(len(t["contrast"]["samples"]), 3)
        self.assertNotIn("min_font_px", rows["point"])  # an arrow has no text
        self.assertIsNone(rows["point"]["text_inside_safe_area"])
        self.assertEqual(set(rows["title"]["caption_overlap"]), {"frames_with_caption", "frames_overlapping", "max_share_of_box", "at_frame", "source"})

    def test_contrast_is_measured_over_the_glyph_boxes_against_the_frame(self):
        g = self.build()
        self.make3d(g)  # the flat picture is #3070b0: black ink on it is about 4.2 : 1
        it = next(i for i in g.plan.items if i.id == "rule_text")  # a highlight: the accent marker at 0.45 over the picture
        back = R.Backdrop(g.cfg, *g.size)
        with self.mocks():
            r = R.item_contrast(g.plan, it, back, 24)
        self.assertEqual(r["against"], "marker over frame")
        self.assertTrue(0 < r["ratio"] < 4.5, r)
        self.assertEqual({s["frame"] for s in r["samples"]}, set(R.sample_frames(it, 24)))
        flat = R.ratio_of(R._lum([0, 0, 0]), R._lum([48, 112, 176]))
        lab = next(i for i in g.plan.items if i.id == "front")  # a callout on a plate: the picture does not matter
        with self.mocks():
            self.assertEqual(R.item_contrast(g.plan, lab, back, 24)["ratio"], round(G.contrast("#000000", "#ffffff"), 2))
        self.assertTrue(flat < 4.5)

    def test_contrast_is_null_with_a_reason_when_the_3d_frames_are_missing(self):
        g = self.build()
        shutil.rmtree(g.cfg["paths"]["frames"], ignore_errors=True)
        with self.mocks():
            r = R.item_contrast(g.plan, next(i for i in g.plan.items if i.id == "rule_text"), R.Backdrop(g.cfg, *g.size), 24)
            plated = R.item_contrast(g.plan, next(i for i in g.plan.items if i.id == "title"), R.Backdrop(g.cfg, *g.size), 24)
        self.assertIsNone(r["ratio"])
        self.assertIn("no 3D frame", r["reason"])
        self.assertIsNotNone(plated["ratio"])  # a plate needs no picture

    def test_text_rects_follow_the_measured_widths(self):
        g = self.build()
        it = next(i for i in g.plan.items if i.id == "title")
        f = R.full_frame(it, 24)
        st = next(e for e in g.plan.state(f)["els"] if e["id"] == "title")
        with self.mocks():
            rects = dict(R.text_rects(g.plan, it, st))
        self.assertEqual(set(rects), {"text", "sub"})
        w = rects["text"][2] - rects["text"][0]
        size = float(st["parts"]["text"]["css"]["fontSize"][:-2])
        self.assertAlmostEqual(w, len(fixture()["graphics"][0]["text"]) * 0.55 * size, delta=0.5)  # 0.55 em per character in the stand-in
        self.assertTrue(st["x"] <= rects["text"][0] and rects["text"][2] <= st["x"] + st["w"])

    def test_report_safe_area_splits_text_from_strokes(self):
        raw = self.edit(lambda r: r.update(graphics=[dict(id="a", type="arrow", at=0.5, until=2, **{"from": {"grid": "top_left"}, "to": {"grid": "bottom_right", "x": 12}})]))
        g = self.build(raw)
        with self.mocks():
            row = R.report(g)["elements"][0]
        self.assertFalse(row["strokes_inside_safe_area"])  # the end point is outside the safe area ...
        self.assertGreater(row["safe_area_overflow_px"]["strokes"], 0)
        self.assertIsNone(row["text_inside_safe_area"])  # ... and an arrow has no text to be outside it

    def test_item_overlaps_and_caption_overlap(self):
        a = dict(id="a", type="label", text="One", at=1, until=3, anchor={"grid": "center"}, **{"in": {"verb": "cut"}, "out": {"verb": "cut"}})
        b = dict(a, id="b", text="Two", anchor={"grid": "center", "x": 1})
        c = dict(a, id="c", text="Three", anchor={"grid": "bottom"}, at=1, until=3)  # near the bottom: inside the caption band? (band is 600 px above the bottom)
        d = dict(a, id="d", text="Four", anchor={"grid": "center"}, at=5, until=6)
        raw = self.edit(lambda r: r.update(graphics=[a, b, c, d]))
        g = self.build(raw)
        band = ["Style: Cap,Liberation Sans,74,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,1,0,1,7,3,2,80,80,600,1",
                "Dialogue: 0,0:00:01.00,0:00:02.00,Cap,,0,0,0,,{\\c&H00FFFFFF}A CAPTION", "Dialogue: 0,0:00:05.00,0:00:05.50,Cap,,0,0,0,,{\\c&H00FFFFFF}ANOTHER ONE"]
        ass = g.cfg["paths"]["build"] / "captions.ass"
        ass.parent.mkdir(parents=True, exist_ok=True)
        ass.write_text("[Script Info]\nPlayResX: 1080\nPlayResY: 1920\n\n[V4+ Styles]\n" + band[0] + "\n\n[Events]\n" + "\n".join(band[1:]) + "\n", encoding="utf-8")
        with self.mocks():
            rep = R.report(g)
        pairs = {tuple(p["items"]): p for p in rep["item_overlaps"]}
        self.assertEqual(set(pairs), {("a", "b")})  # c is far from both, d is shown at another time
        self.assertGreater(pairs[("a", "b")]["share_of_smaller"], 0.9)
        self.assertEqual(pairs[("a", "b")]["overlap_px2"] > 0, True)
        rows = {r["id"]: r["caption_overlap"] for r in rep["elements"]}
        self.assertEqual(rows["a"]["frames_with_caption"], 24)  # the caption shows from frame 24 to 47, all inside a's span
        self.assertEqual(rows["d"]["frames_with_caption"], 12)
        self.assertEqual(rows["c"]["frames_overlapping"], 0)
        band_top = 1920 - 600 - 1 * 74 * 1.2 - 7
        self.assertEqual(R.caption_band(g.cfg, g.scene, g.size)[0], (24, 47, [80.0, band_top, 1000.0, 1920 - 600 + 7]))

    def test_report_without_a_caption_file_has_no_caption_overlap(self):
        g = self.build()
        (g.cfg["paths"]["build"] / "captions.ass").unlink(missing_ok=True)
        with self.mocks():
            row = R.report(g)["elements"][0]
        self.assertEqual((row["caption_overlap"]["frames_with_caption"], row["caption_overlap"]["source"]), (0, None))

    def test_contrast_warnings_name_items_below_three(self):
        rep = dict(elements=[dict(id="x", type="highlight", contrast=dict(ratio=1.6, samples=[dict(frame=3, ratio=1.6)])), dict(id="y", type="title", contrast=dict(ratio=2.0, samples=[dict(frame=9, ratio=2.0)])),
                             dict(id="z", type="label", contrast=dict(ratio=7.0, samples=[])), dict(id="n", type="arrow")])
        w = R.contrast_warnings(rep)
        self.assertEqual([x.split(":")[0] for x in w], ["graphics x", "graphics y"])
        self.assertIn("shadow", w[0])  # a highlight has no plate to ask for
        self.assertIn("plate", w[1])

    def test_auto_plate_decides_from_the_contrast_over_the_3d_frames(self):
        lab = dict(id="a", type="label", text="Over the picture", at=1, until=3, anchor={"grid": "center"}, **{"in": {"verb": "cut"}, "out": {"verb": "cut"}})
        raw = lambda **kw: self.edit(lambda r: r.update(graphics=[dict(lab, **kw)], style={"graphics": r["style"]["graphics"]}))
        g = self.build(raw(plate="auto"))
        self.make3d(g)  # #3070b0 under black text is about 4.2 : 1, below the 4.5 default
        with self.mocks():
            auto = R.Gfx.__new__(R.Gfx)
            auto.__dict__.update(g.__dict__)
            decided = R.resolve_auto_plates(auto)
        it = g.plan.items[0]
        self.assertTrue(it.auto_plate and it.tk["plate"] is True)  # below the threshold: plated, and laid out again with padding
        self.assertLess(decided["a"], 4.5)
        self.assertGreater(g.plan.state(30)["els"][0]["w"], 0)
        g = self.build(self.edit(lambda r: r.update(graphics=[dict(lab, plate="auto")], style={"graphics": dict(r["style"]["graphics"], plate_contrast=3.0)})))
        self.make3d(g)
        with self.mocks():
            R.resolve_auto_plates(g)
        self.assertFalse(g.plan.items[0].tk["plate"])  # the threshold is a token: 4.2 clears 3.0, no plate
        shutil.rmtree(g.cfg["paths"]["frames"], ignore_errors=True)
        g = self.build(raw(plate="auto"))
        with self.mocks():
            R.resolve_auto_plates(g)
        self.assertFalse(g.plan.items[0].tk["plate"])  # no 3D frames yet: it stays plateless
        for v, want in ((True, True), (False, False)):
            self.assertEqual(self.build(raw(plate=v)).plan.items[0].tk["plate"], want)

    def test_keys_ignore_mux_only_tokens_and_follow_the_resolved_plate(self):
        for edit in (lambda r: r["style"]["graphics"].update(captions_on_top=False), lambda r: r["style"]["graphics"].update(browser="chromium"),
                     lambda r: r["style"]["graphics"].update(plate_contrast=7.0)):
            self.assertEqual(self.keys(self.build(self.edit(edit))), self.base)
        self.assertNotEqual(self.keys(self.build(self.edit(lambda r: r["style"]["graphics"].update(plate=False)))), self.base)
        self.assertNotEqual(self.keys(self.build(self.edit(lambda r: r["style"]["graphics"].update(shadow=False)))), self.base)

    def test_report_face_overlap_uses_resolved_boxes(self):
        g = self.build()
        self.make3d(g)
        with self.mocks(), mock.patch.object(R, "boxes_from_resolved", return_value=dict(ann=[0, 0, 1, 1])):
            rep = R.report(g, None, dict(shots=[]))
        row = next(r for r in rep["elements"] if r["id"] == "title")
        self.assertEqual(row["face_overlaps"][0]["cast"], "ann")
        self.assertGreater(row["face_overlaps"][0]["share_of_face"], 0)
        self.assertNotIn("face_overlaps", next(r for r in rep["elements"] if r["id"] == "recap"))  # a board hides the picture: no faces to overlap

    def test_a_missing_image_file_is_an_error_at_resolve_time(self):
        raw = fixture()
        next(g for g in raw["graphics"] if g["type"] == "image")["src"] = "nope.png"
        (self.root / "episode.json").write_text(json.dumps(raw), encoding="utf-8")
        with self.assertRaises(config.CliError) as e:
            config.resolve(self.root)
        self.assertIn("graphics[11].src", str(e.exception))
        self.assertIn("nope.png", str(e.exception))
        self.assertEqual(G.file_errors(fixture(), self.root), [])
        font = dict(fixture(), style={"graphics": {"font": {"files": [{"file": "missing.ttf", "licence": "OFL-1.1"}]}}})
        self.assertIn("style.graphics.font.files[0].file", G.file_errors(font, self.root)[0])

    def test_sheet_and_report_sample_each_item_when_it_is_fully_shown(self):
        g = self.build()
        for it in g.plan.items:
            f = R.full_frame(it, 24)
            self.assertTrue(it.at <= f < it.until, it.id)
            self.assertGreaterEqual(f, min(it.at + round(it.vin["dur"] * 24), it.until - 1 - round(it.vout["dur"] * 24)), it.id)  # after the in verb (unless the item is shorter), so the sheet shows what the viewer reads
            self.assertTrue(set(R.sample_frames(it, 24)) <= set(range(it.at, it.until)))
        title = next(i for i in g.plan.items if i.id == "title")
        self.assertEqual(g.plan.state(R.full_frame(title, 24))["els"][0]["o"], 1.0)
        self.assertLess(g.plan.state(title.at)["els"][0]["o"] if g.plan.state(title.at)["els"] else 0, 1.0 + 1e-9)
        bars = next(i for i in g.plan.items if i.id == "bars")
        self.assertGreaterEqual(R.full_frame(bars, 24), max(s["at"] for s in bars.steps) if bars.until - 1 - round(bars.vout["dur"] * 24) > max(s["at"] for s in bars.steps) else 0)  # after the last step

    def test_a_browser_that_dies_mid_segment_leaves_no_layer_behind(self):
        g = self.build()
        png = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black@0:s=8x8,format=rgba", "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True, check=True).stdout

        class Dead:
            n = 0

            def draw(self, st):
                self.n += 1
                if self.n > 3:
                    raise RuntimeError("the browser closed the pipe")

            def screenshot(self):
                return png

            def close(self):
                pass
        g._b = Dead()
        seg = g.seg_list()[0]
        mov, rec = g.layer_files(seg)
        for p in (mov, rec):
            p.unlink(missing_ok=True)
        with self.assertRaises(config.CliError) as e:
            g.render_segment(seg, "k")
        self.assertIn("browser stopped", str(e.exception))
        self.assertEqual(len(str(e.exception).splitlines()), 1)
        self.assertFalse(mov.exists() or rec.exists() or mov.with_suffix(".tmp.mov").exists())  # nothing a later run could take for a cached layer
        self.assertIsNone(g._b)

    def test_states_dump_lists_items_and_frames(self):
        g = self.build()
        d = R.states_dump(g)
        self.assertEqual([i["id"] for i in d["items"]], [x["id"] for x in fixture()["graphics"]])
        self.assertEqual(sorted(d["states"], key=int), [str(f) for f in g.plan.visible_frames()])
        self.assertEqual(d["chrome"], "Chrome 1")


@unittest.skipUnless(R.find_browser(None), "no Chrome or Chromium on this machine")
class BrowserTests(unittest.TestCase):
    def test_three_title_frames_are_transparent_outside_the_plate_and_repeat(self):
        raw = episode(graphics=[item(at=0, until=2, text="Queue", **{"in": {"verb": "cut"}, "out": {"verb": "cut"}})])
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "ep"
            root.mkdir()
            (root / "episode.json").write_text(json.dumps(raw), encoding="utf-8")
            cfg = config.resolve(root)
            lines = [dict(index=1, who="ann", text="x", start=2, end=40), dict(index=2, who="bob", text="y", start=44, end=58)]
            env = {c["id"]: [0.0] * 60 for c in cfg["cast"]}
            scene = plan.build_scene(cfg, dict(fps=24, frames=60, duration=2.5, lines=lines, env=env))
            runs = []
            for _ in range(2):
                with R.Gfx(cfg, scene, (270, 480), anchors={}) as g:
                    runs.append([g.png_frame(f) for f in (0, 5, 11)])
                    box = el(g.plan, 0)["bbox"]
            self.assertEqual([hashlib.sha256(p).hexdigest() for p in runs[0]], [hashlib.sha256(p).hexdigest() for p in runs[1]])
            self.assertEqual(len({hashlib.sha256(p).hexdigest() for p in runs[0]}), 1)  # a static title: the same picture three times
            self.assertTrue(box[2] - box[0] < 270 and box[3] - box[1] < 480)
            self.assertEqual(runs[0][0][:8], b"\x89PNG\r\n\x1a\n")
            self.assertAlpha(runs[0][0], box)

    def test_the_page_cannot_reach_a_listening_local_port(self):
        """a page that tries http and https to 127.0.0.1 (IP literals: no name to resolve) reaches nothing, each of the three layers on its own: closed proxy, resolver rule, CSP"""
        hits, socks = [], []
        for _ in range(2):
            sk = socket.socket()
            sk.bind(("127.0.0.1", 0))
            sk.listen(5)
            sk.settimeout(0.2)
            socks.append(sk)

        def serve(sk):
            while sk.fileno() != -1:
                try:
                    c, _ = sk.accept()
                    hits.append(1)
                    c.close()
                except (OSError, TimeoutError):
                    pass
        for sk in socks:
            threading.Thread(target=serve, args=(sk,), daemon=True).start()
        urls = [f"http://127.0.0.1:{socks[0].getsockname()[1]}/a", f"https://127.0.0.1:{socks[1].getsockname()[1]}/b"]
        csp = Path(R.PAGE).read_text(encoding="utf-8").split("\n")[2]
        self.assertIn("Content-Security-Policy", csp)
        probe = lambda c: ("<!doctype html><meta charset=utf-8>" + c + "<body><script>window.out=[];function go(){for(const x of " + json.dumps(urls) + "){fetch(x).catch(e=>out.push(1));"
                           "const i=new Image();i.src=x;document.body.appendChild(i);const l=document.createElement('link');l.rel='stylesheet';l.href=x;document.head.appendChild(l);}}</script></body>")
        full = list(R.FLAGS)
        self.assertTrue(any(f.startswith("--proxy-server=") for f in full) and "--proxy-bypass-list=<-loopback>" in full)  # the implicit loopback bypass is removed
        layers = {"all": (csp, full), "proxy": ("", [f for f in full if not f.startswith("--host-resolver")]), "resolver": ("", [f for f in full if not f.startswith("--proxy")]),
                  "csp": (csp, [f for f in full if not f.startswith(("--proxy", "--host-resolver"))]), "none": ("", [f for f in full if not f.startswith(("--proxy", "--host-resolver"))])}
        try:
            with tempfile.TemporaryDirectory() as d:
                for name, (c, flags) in layers.items():
                    hits.clear()
                    with mock.patch.object(R, "FLAGS", flags):
                        b = R.Browser(R.find_browser(None), Path(d) / name, (100, 100), probe(c))
                        try:
                            b.eval("go()")
                            time.sleep(1.2)
                        finally:
                            b.close()
                    if name == "none":
                        self.assertGreater(len(hits), 0, "control: with every layer off the page does connect")
                    else:
                        self.assertEqual(len(hits), 0, name)
        finally:
            for sk in socks:
                sk.close()

    def assertAlpha(self, png, box):
        """decode the PNG with ffmpeg to raw rgba and check one pixel outside the plate is transparent and one inside is opaque"""
        import subprocess
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", "pipe:0", "-f", "rawvideo", "-pix_fmt", "rgba", "pipe:1"], input=png, capture_output=True, check=True).stdout
        px = lambda x, y: raw[(int(y) * 270 + int(x)) * 4:(int(y) * 270 + int(x)) * 4 + 4]
        self.assertEqual(px(2, 2)[3], 0)
        self.assertEqual(px((box[0] + box[2]) / 2, box[1] + 2)[3], 255)


if __name__ == "__main__":
    unittest.main()
