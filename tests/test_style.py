"""Unit A1: the optional top-level `style` block (validation, defaults, and each parameter's effect on the plan/captions/mux strings)."""
import copy
import array
import json
import tempfile
import unittest
from pathlib import Path

from helpers import episode, make_tone, narrated, synth_timeline, write_episode
from stickman_shorts import audio, captions, config, media, plan, shots as shotmod
from stickman_shorts.config import STYLE_DEFAULTS, CliError

SIX = [dict(who=w, text="Some words here.") for w in ("ann", "bob", "ann", "bob", "ann", "bob")]


def errs(style):
    return config.validate_style(style)


def resolve(raw):
    with tempfile.TemporaryDirectory() as d:
        return config.resolve(write_episode(d, raw))


def build(raw, durs=(3,) * 6, draft=False):
    """(scene, cfg, tl) from synthetic timing (no audio)."""
    cfg = resolve(raw)
    lines, frames = synth_timeline(list(durs)[:len(cfg["lines"])], [ln["who"] for ln in cfg["lines"]])
    tl = dict(fps=24, frames=frames, duration=frames / 24, lines=lines, env={c["id"]: [0.0] * frames for c in cfg["cast"]})
    return plan.build_scene(cfg, tl, draft, []), cfg, tl


def shot_list(raw, durs=(3,) * 6):
    return build(raw, durs)[0]["shots"]


def types(raw, durs=(3,) * 6):
    return [s["type"] for s in shot_list(raw, durs)]


def ep(style=None, **over):
    raw = episode(**{"lines": SIX, **over})
    if style is not None:
        raw["style"] = style
    return raw


class ValidationTests(unittest.TestCase):
    def has(self, style, *texts):
        e = errs(style)
        self.assertTrue(e and all(any(t in x for x in e) for t in texts), (style, texts, e))

    def test_absent_empty_and_defaults_valid(self):
        for st in (None, {}, STYLE_DEFAULTS, {g: {} for g in STYLE_DEFAULTS}):
            self.assertEqual(errs(st), [])

    def test_validate_wires_style_in(self):
        self.assertTrue(any(x.startswith("style.shots.opener") for x in config.validate(ep(dict(shots=dict(opener="x"))))))

    def test_not_objects(self):
        self.has("x", "style: must be an object")
        self.has(dict(shots=3), "style.shots: must be an object")

    def test_unknown_keys_list_valid_names(self):
        self.has(dict(zzz={}), "style.zzz", "unknown field", "shots", "captions", "thumb", "acting", "audio")
        self.has(dict(shots=dict(nope=1)), "style.shots.nope", "unknown field", "preroll", "broll")
        self.has(dict(acting=dict(nope=1)), "style.acting.nope", "talk_arms")

    def test_shots_params(self):
        bad = dict(preroll=-0.1, opener="narrow", explicit_opener="yes", two_every=1.5, speaker_first="wide", react_cap=0, landmark_beats=1,
                   outro="no")
        for k, v in bad.items():
            self.has(dict(shots={k: v}), f"style.shots.{k}")
        for k, v in dict(preroll=2.5, two_every=-1, react_cap="2").items():
            self.has(dict(shots={k: v}), f"style.shots.{k}")
        self.has(dict(shots=dict(two_every=True)), "style.shots.two_every")  # bool is not an int
        self.has(dict(shots=dict(preroll=True)), "style.shots.preroll")

    def test_shots_boundaries_ok(self):
        for st in (dict(preroll=0), dict(preroll=2), dict(two_every=0), dict(react_cap=0.01), dict(opener="two"), dict(opener="overhead"),
                   dict(speaker_first="cu"), dict(outro=False), dict(explicit_opener=False), dict(landmark_beats=False)):
            self.assertEqual(errs(dict(shots=st)), [], st)

    def test_broll(self):
        for bad in ([], ["crowd"], ["crowd", "two"], ["wide", "wide"], ["wide", "zoom"], "wide", ["wide", 1]):
            self.has(dict(shots=dict(broll=bad)), "style.shots.broll")
        for ok in (["wide"], ["overhead"], ["two", "overhead"], ["crowd", "two", "wide", "overhead"]):
            self.assertEqual(errs(dict(shots=dict(broll=ok))), [], ok)

    def test_captions_params(self):
        for k, v in dict(font="", title_dur=-1, title_case="lower", title_split="yes", title_accent="red", margin_bottom=5, card_anchors=[]).items():
            self.has(dict(captions={k: v}), f"style.captions.{k}")
        self.has(dict(captions=dict(font="   ")), "style.captions.font")
        self.has(dict(captions=dict(title_accent="#fff")), "style.captions.title_accent")
        self.has(dict(captions=dict(margin_bottom=dict(tall=1))), "style.captions.margin_bottom.tall", "unknown format")
        self.has(dict(captions=dict(margin_bottom=dict(vertical=-1))), "style.captions.margin_bottom.vertical")
        self.has(dict(captions=dict(card_anchors=dict(blob={}))), "style.captions.card_anchors.blob")
        self.has(dict(captions=dict(card_anchors=dict(stamp=dict(middle=0.5)))), "style.captions.card_anchors.stamp.middle")
        self.has(dict(captions=dict(card_anchors=dict(stamp=dict(top=1.5)))), "style.captions.card_anchors.stamp.top")

    def test_captions_ok_and_null_accent(self):
        for st in (dict(title_accent=None), dict(title_accent="#00ff00"), dict(title_case="as-is"), dict(title_dur=0),
                   dict(margin_bottom=dict(square=0)), dict(card_anchors=dict(stamp=dict(top=0, bottom=1)))):
            self.assertEqual(errs(dict(captions=st)), [], st)

    def test_thumb(self):
        self.assertEqual(errs(dict(thumb=dict(at=None))), [])
        for ok in ("line:2", "line:2+50%", 3.5):
            self.assertEqual(errs(dict(thumb=dict(at=ok))), [], ok)
        for bad in ("soon", "line:0", "line:9999", [1], True):
            self.has(dict(thumb=dict(at=bad)), "style.thumb.at")

    def test_acting(self):
        for k in ("talk_arms", "talk_body", "listen_nod"):
            self.has(dict(acting={k: -0.5}), f"style.acting.{k}")
            self.has(dict(acting={k: "1"}), f"style.acting.{k}")
            self.has(dict(acting={k: None}), f"style.acting.{k}")  # null is not allowed for amounts, 0 disables
            self.assertEqual(errs(dict(acting={k: 0})), [])
            self.assertEqual(errs(dict(acting={k: 2.5})), [])
        for bad in ([1], [0, 2], [5, 2], [1, "2"], "x", [1, 2, 3], 3):
            self.has(dict(acting=dict(blink_interval=bad)), "style.acting.blink_interval")
        for ok in (None, [1, 1], [0.5, 9]):
            self.assertEqual(errs(dict(acting=dict(blink_interval=ok))), [], ok)

    def test_audio(self):
        for k, bad, ok in (("duck_threshold", (0, -1, 1.5, "x"), (0.001, 1)), ("duck_ratio", (0.5, 21, "x"), (1, 20)),
                           ("true_peak", (-9.5, 0.5, "x", None), (-9, 0, -1.5))):
            for b in bad:
                self.has(dict(audio={k: b}), f"style.audio.{k}")
            for o in ok:
                self.assertEqual(errs(dict(audio={k: o})), [], (k, o))

    def test_multiple_errors_reported_together(self):
        e = errs(dict(shots=dict(opener="x", preroll=-1), audio=dict(true_peak=5), bogus={}))
        self.assertEqual(len(e), 4, e)


class MergeTests(unittest.TestCase):
    def test_no_style_equals_defaults(self):
        self.assertEqual(resolve(episode())["style"], STYLE_DEFAULTS)

    def test_partial_group_merges_key_by_key(self):
        st = resolve(episode(style=dict(shots=dict(opener="two"), captions=dict(margin_bottom=dict(vertical=700)))))["style"]
        self.assertEqual(st["shots"], dict(STYLE_DEFAULTS["shots"], opener="two"))
        self.assertEqual(st["captions"]["margin_bottom"], dict(STYLE_DEFAULTS["captions"]["margin_bottom"], vertical=700))
        self.assertEqual(st["captions"]["font"], STYLE_DEFAULTS["captions"]["font"])
        self.assertEqual(st["audio"], STYLE_DEFAULTS["audio"])

    def test_null_overrides(self):
        st = resolve(episode(style=dict(captions=dict(title_accent=None), acting=dict(blink_interval=None))))["style"]
        self.assertIsNone(st["captions"]["title_accent"])
        self.assertIsNone(st["acting"]["blink_interval"])
        self.assertIsNone(st["thumb"]["at"])

    def test_resolve_does_not_mutate_defaults(self):
        before = copy.deepcopy(STYLE_DEFAULTS)
        resolve(episode(style=dict(shots=dict(broll=["wide"]), captions=dict(margin_bottom=dict(vertical=1)))))
        self.assertEqual(STYLE_DEFAULTS, before)

    def test_invalid_style_rejected_by_resolve(self):
        with self.assertRaises(CliError) as cm:
            resolve(episode(style=dict(shots=dict(opener="x"))))
        self.assertIn("style.shots.opener", str(cm.exception))


class DefaultsEquivalenceTests(unittest.TestCase):
    def scene(self, **kw):
        sc = build(ep(**kw), (3, 4, 3, 5, 3, 4))[0]
        sc["render"].pop("frames_dir"), sc["render"].pop("stills_dir"), sc["render"].pop("blend")
        return sc

    def test_missing_empty_and_spelled_out_style_give_the_same_scene(self):
        a = self.scene()
        self.assertEqual(a, self.scene(style={}))
        self.assertEqual(a, self.scene(style=copy.deepcopy(STYLE_DEFAULTS)))
        self.assertNotIn("style", a)

    def test_same_with_narrator_crowd_and_sets(self):
        raw = narrated()
        base = build(raw, (3, 4, 3, 5))[0]["shots"]
        self.assertEqual(base, build(dict(raw, style=copy.deepcopy(STYLE_DEFAULTS)), (3, 4, 3, 5))[0]["shots"])


class ShotStyleTests(unittest.TestCase):
    def test_opener(self):
        self.assertEqual(types(ep())[0], "wide")
        for o in ("wide", "overhead", "two"):
            self.assertEqual(types(ep(dict(shots=dict(opener=o)))) [0], o)

    def test_two_every(self):
        self.assertEqual(types(ep()).count("two"), 2)  # 3rd and 6th speaker-line openers
        self.assertNotIn("two", types(ep(dict(shots=dict(two_every=0)))))
        self.assertEqual(types(ep(dict(shots=dict(two_every=2)))).count("two"), 3)

    def test_two_every_0_with_two_opener_only_opener_is_two(self):
        self.assertEqual(types(ep(dict(shots=dict(two_every=0, opener="two")))).count("two"), 1)

    def test_speaker_first(self):
        d = types(ep())
        self.assertIn("ots", d)
        cu = types(ep(dict(shots=dict(speaker_first="cu"))))
        self.assertNotIn("ots", cu)
        self.assertEqual(cu[1], "cu")

    def test_react_cap(self):
        raw = lambda cap: ep(dict(shots=dict(react_cap=cap)))
        durs = (14, 3, 3, 3, 3, 3)
        react = lambda cap: [s for s in shot_list(raw(cap), durs) if s["type"] == "react"]
        for cap in (1.7, 2.2):
            r = react(cap)
            self.assertTrue(r, cap)
            self.assertTrue(all(s["end"] - s["start"] + 1 <= round(cap * 24) + 1 for s in r), (cap, r))
        self.assertLess(react(1.7)[0]["end"] - react(1.7)[0]["start"], react(2.2)[0]["end"] - react(2.2)[0]["start"])

    def test_react_cap_below_min_len_drops_reactions(self):
        # documents current behaviour: a cap shorter than shot_rules.min_len (1.6 s) leaves no room for a reaction shot
        self.assertNotIn("react", types(ep(dict(shots=dict(react_cap=0.5))), (14, 3, 3, 3, 3, 3)))

    def test_landmark_beats(self):
        beats = [dict(line=2, span=[0.2, 0.8], target="landmark.left", scale=[0.5, 1.8])]
        base = ep(beats=beats)
        self.assertTrue({"landmark", "landmark_wide"} & set(types(base)))
        off = ep(dict(shots=dict(landmark_beats=False)), beats=beats)
        self.assertFalse({"landmark", "landmark_wide"} & set(types(off)))

    def test_outro(self):
        on, off = shot_list(ep()), shot_list(ep(dict(shots=dict(outro=False))))
        self.assertEqual(on[-1]["type"], "outro")
        self.assertNotIn("outro", [s["type"] for s in off])
        for sh in (on, off):
            self.assertEqual(sh[0]["start"], 0)
            self.assertTrue(all(b["start"] == a["end"] + 1 for a, b in zip(sh, sh[1:])))
        sc, _, tl = build(ep(dict(shots=dict(outro=False))))
        self.assertEqual(sc["shots"][-1]["end"], tl["frames"] - 1)

    def test_outro_false_with_v3_sets(self):
        sets = dict(london=dict(use="teleporter_hall", params=dict(backdrop="civic", label="LONDON")))
        for outro in (True, False):
            for blk_at in ("line:2", "line:6"):  # an arrival mid-episode and one inside the last line
                raw = ep(dict(shots=dict(outro=outro)), world=dict(sets=sets),
                         blocking=[dict(at=blk_at, place=dict(ann="london.booth_front")), dict(at="line:6+60%", place=dict(ann="street.home"))])
                sc, _, tl = build(raw)
                sh = sc["shots"]
                self.assertEqual(sh[-1]["end"], tl["frames"] - 1)
                self.assertEqual(sh[-1]["type"] == "outro", outro, (outro, blk_at, sh[-1]))
                self.assertTrue(all(b["start"] == a["end"] + 1 for a, b in zip(sh, sh[1:])))
                self.assertTrue(all("set" in s for s in sh))
                self.assertIn(("set", "london"), [(s["type"], s["set"]) for s in sh])

    def test_broll_order_for_narrator_lines(self):
        raw = lambda br: narrated(lines=[dict(who="narrator", text="a b c"), dict(who="ann", text="Hi.")], **(dict(style=dict(shots=dict(broll=br))) if br else {}))
        def seq(br):
            sh = [s for s in shot_list(raw(br), (30, 3)) if s["type"] in ("wide", "overhead", "two", "crowd")]
            return [s["type"] for s in sh[1:]]  # skip the opener
        for br in (["wide", "overhead"], ["two", "overhead", "wide"], ["crowd", "two", "wide", "overhead"]):
            s = seq(br)
            self.assertTrue(set(s) <= set(br), (br, s))
            self.assertGreaterEqual(len(s), 3)
            for a, b in zip(s, s[1:]):  # consecutive b-roll shots follow the configured cycle
                self.assertEqual(b, br[(br.index(a) + 1) % len(br)], (br, s))

    def test_broll_excludes_unlisted_types_without_crowd_or_pair(self):
        # no crowd in this episode: a crowd entry in broll is simply unavailable
        raw = episode(lines=[dict(who="ann", text="x"), dict(who="bob", text="y")], style=dict(shots=dict(broll=["crowd", "wide", "overhead"])))
        self.assertNotIn("crowd", types(raw, (3, 3)))

    def test_broll_single_type_with_long_narrator_line(self):
        raw = narrated(lines=[dict(who="narrator", text="a b c"), dict(who="ann", text="Hi.")], style=dict(shots=dict(broll=["wide"])))
        sh = shot_list(raw, (30, 3))
        self.assertTrue(sh)

    def test_preroll_shifts_line_cuts(self):
        def cut_of_line3(pre):
            sc, _, tl = build(ep(dict(shots=dict(preroll=pre))))
            line3 = tl["lines"][2]["start"]
            return line3 - min(s["start"] for s in sc["shots"] if line3 - 40 < s["start"] <= line3)
        self.assertEqual(cut_of_line3(0.12), round(0.12 * 24))
        self.assertEqual(cut_of_line3(0.5), 12)
        self.assertEqual(cut_of_line3(0), 0)

    def test_preroll_shifts_explicit_cues(self):
        for pre in (0, 0.12, 0.5):
            raw = ep(dict(shots=dict(preroll=pre)), shots=[dict(at="line:3", type="cu", on="ann")])
            sc, _, tl = build(raw)
            self.assertEqual(sc["shots"][1]["start"], tl["lines"][2]["start"] - round(pre * 24))

    def test_explicit_opener(self):
        spec = [dict(at="line:2", type="cu", on="bob")]
        sc, _, _ = build(ep(shots=spec))
        self.assertEqual([s["type"] for s in sc["shots"]][:2], ["wide", "cu"])
        sc, _, tl = build(ep(dict(shots=dict(explicit_opener=False)), shots=spec))
        self.assertEqual((sc["shots"][0]["type"], sc["shots"][0]["start"]), ("cu", 0))
        self.assertEqual(len(sc["shots"]), 1)
        self.assertEqual(sc["shots"][-1]["end"], tl["frames"] - 1)

    def test_explicit_opener_false_keeps_a_shot_given_at_zero(self):
        spec = [dict(at=0, type="two"), dict(at="line:2", type="cu", on="bob")]
        for flag in (True, False):
            self.assertEqual([s["type"] for s in shot_list(ep(dict(shots=dict(explicit_opener=flag)), shots=spec))], ["two", "cu"])

    def test_explicit_opener_does_not_affect_auto(self):
        self.assertEqual(types(ep(dict(shots=dict(explicit_opener=False)))), types(ep()))


class PrerollCardTests(unittest.TestCase):
    def test_card_times_follow_preroll(self):
        for pre in (0, 0.12, 0.5):
            raw = ep(dict(shots=dict(preroll=pre)), cards=[dict(at="line:3", text="X", style="stamp")])
            _, cfg, tl = build(raw)
            (_, _, a, _), = captions.card_windows(cfg, tl)
            self.assertEqual(a, tl["lines"][2]["start"] - round(pre * 24))

    def test_card_cue_with_offset_ignores_preroll(self):
        _, cfg, tl = build(ep(dict(shots=dict(preroll=0.5)), cards=[dict(at="line:3+0.5s", text="X", style="stamp")]))
        self.assertEqual(captions.card_windows(cfg, tl)[0][2], tl["lines"][2]["start"] + 12)

    def test_blocking_cues_follow_preroll(self):
        sets = dict(london=dict(use="teleporter_hall", params=dict(backdrop="civic", label="L")))
        frames = {}
        for pre in (0, 0.5):
            raw = ep(dict(shots=dict(preroll=pre)), world=dict(sets=sets), blocking=[dict(at="line:3", place=dict(ann="london.booth_front"))])
            sc, _, tl = build(raw)
            frames[pre] = (sc["blocking"][0]["frame"], tl["lines"][2]["start"])
        self.assertEqual(frames[0][0], frames[0][1])
        self.assertEqual(frames[0.5][0], frames[0.5][1] - 12)


class CaptionStyleTests(unittest.TestCase):
    def ass(self, style=None, fmt="vertical", **over):
        raw = ep(style, **over)
        raw["format"] = fmt
        sc, cfg, tl = build(raw)
        return captions.build(cfg, tl)[0]

    def style_line(self, ass, name):
        return next(x for x in ass.splitlines() if x.startswith(f"Style: {name},")).split(",")

    def title_event(self, ass):
        return next((x for x in ass.splitlines() if ",Title,," in x and x.startswith("Dialogue")), None)

    def test_default_output_values(self):
        a = self.ass()
        self.assertEqual(self.style_line(a, "Cap")[-2], "600")
        t = self.title_event(a)
        self.assertIn("0:00:03.20", t)
        self.assertIn("TEST\\N{\\c&H0040D0FF&}EP", t)

    def test_margin_per_format(self):
        for fmt, dflt in (("vertical", 600), ("horizontal", 150), ("square", 200)):
            self.assertEqual(self.style_line(self.ass(fmt=fmt), "Cap")[-2], str(dflt), fmt)
            custom = self.ass(dict(captions=dict(margin_bottom={fmt: 321})), fmt=fmt)
            self.assertEqual(self.style_line(custom, "Cap")[-2], "321", fmt)
        # other formats keep their default
        self.assertEqual(self.style_line(self.ass(dict(captions=dict(margin_bottom=dict(square=321))), fmt="vertical"), "Cap")[-2], "600")

    def test_title_duration(self):
        self.assertIn("0:00:05.50", self.title_event(self.ass(dict(captions=dict(title_dur=5.5)))))
        self.assertIsNone(self.title_event(self.ass(dict(captions=dict(title_dur=0.5)))))  # under 0.8 s: no title

    def test_title_case(self):
        self.assertIn("TEST", self.title_event(self.ass()))
        t = self.title_event(self.ass(dict(captions=dict(title_case="as-is"))))
        self.assertIn("Test", t)
        self.assertNotIn("TEST", t)

    def test_title_split_and_accent(self):
        raw = dict(title="Four word long title")
        t = self.title_event(self.ass(**raw))
        self.assertTrue(t.endswith("FOUR WORD\\N{\\c&H0040D0FF&}LONG TITLE"), t)
        t = self.title_event(self.ass(dict(captions=dict(title_split=False)), **raw))
        self.assertTrue(t.endswith("FOUR WORD LONG TITLE"), t)
        t = self.title_event(self.ass(dict(captions=dict(title_accent=None)), **raw))
        self.assertTrue(t.endswith("FOUR WORD\\NLONG TITLE"), t)
        t = self.title_event(self.ass(dict(captions=dict(title_accent="#00ff00")), **raw))
        self.assertIn("\\N{\\c&H00FF00&}LONG", t.replace("&H0000FF00&", "&H00FF00&"))

    def test_font_reaches_styles(self):
        captions.font.cache_clear()
        self.addCleanup(captions.font.cache_clear)
        a = self.ass(dict(captions=dict(font="Zzz Not Installed Font")), cards=[dict(at="line:2", text="X", style="stamp")])
        fams = {self.style_line(a, n)[1] for n in ("Cap", "Title", "CardStamp")}
        self.assertEqual(len(fams), 1)
        self.assertEqual(self.style_line(self.ass(), "Cap")[1], captions.font(STYLE_DEFAULTS["captions"]["font"]))

    def test_card_anchors(self):
        cards = [dict(at="line:2", text="X", style="stamp", pos="bottom")]
        h = 1920
        self.assertIn(f"\\pos(540,{round(h * 0.56)})", self.ass(cards=cards))
        a = self.ass(dict(captions=dict(card_anchors=dict(stamp=dict(bottom=0.9)))), cards=cards)
        self.assertIn(f"\\pos(540,{round(h * 0.9)})", a)

    def test_title_accent_and_card_window_interplay(self):
        a = self.ass(dict(captions=dict(title_dur=5)), cards=[dict(at=2.0, text="X", style="stamp")])
        self.assertIn("0:00:01.90", self.title_event(a))


class ThumbCueTests(unittest.TestCase):
    """media.thumb resolves the frame before checking it was rendered; the 'not rendered' error names the frame."""

    def frame_for(self, style=None, frame=None, at=None):
        sc, cfg, tl = build(ep(style))
        with self.assertRaises(CliError) as cm:
            media.thumb(cfg, sc, frame, at)
        m = __import__("re").search(r"--frames (\d+)-", str(cm.exception))
        self.assertTrue(m, str(cm.exception))
        return int(m.group(1)), tl

    def test_auto_when_nothing_set(self):
        f, tl = self.frame_for()
        self.assertGreaterEqual(f, 0)

    def test_style_cue(self):
        f, tl = self.frame_for(dict(thumb=dict(at="line:3")))
        self.assertEqual(f, tl["lines"][2]["start"] - 3)

    def test_at_beats_style(self):
        f, tl = self.frame_for(dict(thumb=dict(at="line:3")), at="line:2")
        self.assertEqual(f, tl["lines"][1]["start"] - 3)

    def test_frame_beats_at_and_style(self):
        f, _ = self.frame_for(dict(thumb=dict(at="line:3")), frame=17, at="line:2")
        self.assertEqual(f, 17)

    def test_style_preroll_applies(self):
        f, tl = self.frame_for(dict(thumb=dict(at="line:3"), shots=dict(preroll=0.5)))
        self.assertEqual(f, tl["lines"][2]["start"] - 12)

    def test_cue_with_offset_and_seconds(self):
        f, tl = self.frame_for(dict(thumb=dict(at="line:2+50%")))
        a = tl["lines"][1]
        self.assertEqual(f, a["start"] + round(0.5 * (a["end"] - a["start"])))
        self.assertEqual(self.frame_for(at=2)[0], 48)

    def test_negative_cue_clamps_to_zero(self):
        self.assertEqual(self.frame_for(dict(thumb=dict(at="line:1"), shots=dict(preroll=2)))[0], 0)

    def test_past_the_end_and_bad_cue(self):
        sc, cfg, tl = build(ep())
        for at, text in ((9999, "past the end"), ("junk", "thumb cue"), ("line:99", "thumb cue")):
            with self.assertRaises(CliError) as cm:
                media.thumb(cfg, sc, None, at)
            self.assertIn(text, str(cm.exception))


class ActingSceneTests(unittest.TestCase):
    def acting(self, **acting):
        return build(ep(dict(acting=acting)))[0].get("style")

    def test_absent_when_default(self):
        self.assertIsNone(self.acting())
        self.assertIsNone(self.acting(talk_arms=1.0, talk_body=1, listen_nod=1.0, blink_interval=[2.4, 5.0]))

    def test_only_non_defaults_emitted(self):
        self.assertEqual(self.acting(talk_arms=0.5), dict(acting=dict(talk_arms=0.5)))
        self.assertEqual(self.acting(talk_arms=0, listen_nod=1.5), dict(acting=dict(talk_arms=0, listen_nod=1.5)))

    def test_blink_interval(self):
        self.assertEqual(self.acting(blink_interval=None), dict(acting=dict(blink_interval=None)))
        self.assertEqual(self.acting(blink_interval=[1, 2]), dict(acting=dict(blink_interval=[1, 2])))

    def test_scene_json_is_serialisable(self):
        json.dumps(build(ep(dict(acting=dict(blink_interval=None, talk_body=0.3))))[0])


class AudioStyleTests(unittest.TestCase):
    def chains(self, style=None, **aud):
        with tempfile.TemporaryDirectory() as d:
            music = Path(d) / "m.wav"
            make_tone(music, 1)
            raw = episode(audio=dict(ambience="none", music=str(music), **aud))
            if style is not None:
                raw["style"] = style
            cfg = config.resolve(write_episode(Path(d) / "ep", raw))
            cfg["paths"]["build"].mkdir()  # the duck envelope follows the lines of the timeline
            cfg["paths"]["timeline"].write_text(json.dumps(dict(fps=24, frames=240, lines=[dict(start=14, end=100)])))
            out = "\n".join(audio.mix_args(cfg, 10.0, 0)[1])
            env = cfg["paths"]["build"] / "duck_music.wav"
            if env.is_file():  # float samples after the "data" chunk header
                b = env.read_bytes()
                self.env_min = min(array.array("f", b[b.index(b"data") + 8:]))
            return out

    def test_duck_depth_reaches_the_single_file_envelope(self):
        for db in (6, 12):
            self.chains(dict(audio=dict(duck_depth=db)))
            self.assertAlmostEqual(self.env_min, 10 ** (-db / 20), places=3)

    def test_defaults_in_filter(self):
        c = self.chains()
        self.assertIn("amultiply", c)  # SPEC 12.1: the duck is a computed gain envelope (the sidechain compressor was not reproducible)
        self.assertNotIn("sidechaincompress", c)
        self.assertIn("loudnorm=I=-14:TP=-1.0:", c)

    def test_custom_values_in_filter(self):
        c = self.chains(dict(audio=dict(duck_depth=6, true_peak=-2.5)))
        self.assertIn("amultiply", c)
        self.assertIn("TP=-2.5:", c)

    def test_no_duck_means_no_sidechain_but_true_peak_still_applies(self):
        c = self.chains(dict(audio=dict(true_peak=-3)), duck=False)
        self.assertNotIn("amultiply", c)
        self.assertIn("TP=-3:", c)

    def test_true_peak_applies_without_music(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = config.resolve(write_episode(d, episode(audio=dict(ambience="none"), style=dict(audio=dict(true_peak=-4)))))
            self.assertIn("TP=-4:", "\n".join(audio.mix_args(cfg, 5.0, 0)[1]))


class CliSetStyleTests(unittest.TestCase):
    def run_set(self, *assign):
        from helpers import cli
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        root = write_episode(Path(d.name) / "ep", episode())
        r = cli("set", root, *assign)
        return r, json.loads((root / "episode.json").read_text())

    def test_set_creates_style_groups(self):
        r, raw = self.run_set("style.shots.opener=overhead", "style.thumb.at=line:2", "style.captions.title_accent=null", "style.shots.broll=[\"wide\"]")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(raw["style"], dict(shots=dict(opener="overhead", broll=["wide"]), thumb=dict(at="line:2"), captions=dict(title_accent=None)))

    def test_set_nested_margin_and_anchors(self):
        r, raw = self.run_set("style.captions.margin_bottom.vertical=700", "style.captions.card_anchors.stamp.top=0.2")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(raw["style"]["captions"]["margin_bottom"], dict(vertical=700))
        self.assertEqual(raw["style"]["captions"]["card_anchors"], dict(stamp=dict(top=0.2)))

    def test_set_invalid_value_is_rejected(self):
        r, raw = self.run_set("style.shots.opener=sideways")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("style.shots.opener", r.stderr + r.stdout)
        self.assertNotIn("style", raw)

    def test_set_unknown_group_is_rejected(self):
        r, raw = self.run_set("style.bogus.x=1")
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("style", raw)


if __name__ == "__main__":
    unittest.main()
