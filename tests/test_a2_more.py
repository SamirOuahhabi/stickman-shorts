"""Unit A2 extra coverage: version/seed/engine edge cases, profiles, pins, display, pause_after, ids, animatic segments, caps, validate --json, manifest."""
import json
import random
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import cli, episode, make_clip, write_episode
from stickman_shorts import __version__, animatic, caps, captions, config, manifest

SHOTS = [dict(at=0, type="wide"), dict(at="line:1", type="cu", on="ann")]
FPS = 24


def s2(**over):
    raw = episode(engine=dict(schema=2, requires="4.0.0", seed=7), shots=SHOTS)
    raw.update(over)
    return raw


def eng(**e):
    return s2(engine=dict(schema=2, **e))


def errs_of(raw, frag):
    return [e for e in config.validate(raw) if frag in e]


class VersionTests(unittest.TestCase):
    def test_parse_version(self):
        self.assertEqual(config.parse_version("4.0"), (4, 0, 0))
        self.assertEqual(config.parse_version("4.0.0"), (4, 0, 0))
        self.assertEqual(config.parse_version("4.1.2"), (4, 1, 2))
        for bad in ("", "4", "4.", "v4.0", "4.0.0.1", "4.x", " 4.0", None, 4, 4.0, ["4.0"]):
            self.assertIsNone(config.parse_version(bad), bad)

    # BUG: config.py:87 VERSION uses `$`, which also matches before a trailing newline, so "4.0\n" parses as 4.0.0 (use \Z)
    def test_parse_version_rejects_trailing_newline(self):
        self.assertIsNone(config.parse_version("4.0\n"))

    def test_requires_compare(self):
        self.assertEqual(config.validate(eng(requires="4.0")), [])
        self.assertEqual(config.validate(eng(requires="4.0.0")), [])
        self.assertEqual(config.validate(eng(requires="3.9.9")), [])
        self.assertEqual(config.validate(eng(requires="0.0")), [])
        self.assertTrue(errs_of(eng(requires="4.1.0"), "needs engine 4.1.0"))
        self.assertTrue(errs_of(eng(requires="4.0.1"), "needs engine"))
        self.assertTrue(errs_of(eng(requires="10.0"), "needs engine"))  # numeric, not lexical, compare

    def test_requires_malformed_or_non_string(self):
        for bad in ("four", "4", "4.0.0.0", "", None, 4, 4.0, True, ["4.0.0"], {}):
            self.assertTrue(errs_of(eng(requires=bad), "engine.requires"), bad)

    def test_requires_is_optional(self):
        self.assertEqual(config.validate(s2(engine=dict(schema=2))), [])


class EngineBlockTests(unittest.TestCase):
    def test_seed_conflict_and_equality(self):
        self.assertTrue(errs_of(s2(seed=8), "seed: differs"))
        self.assertEqual(config.validate(s2(seed=7)), [])
        self.assertTrue(errs_of(eng(seed=True), "engine.seed"))
        self.assertTrue(errs_of(eng(seed=1.5), "engine.seed"))

    def test_seed_default_without_either(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = config.resolve(write_episode(d, s2(engine=dict(schema=2))))
            self.assertEqual(cfg["seed"], config.DEFAULTS["seed"])

    def test_engine_schema_variants(self):
        for bad in (3, "2", None, 1, 2.5, True):
            self.assertTrue(errs_of(s2(engine=dict(schema=bad)), "engine.schema"), bad)
        self.assertTrue(errs_of(s2(engine=dict(requires="4.0.0")), "engine.schema"))  # missing schema
        self.assertTrue(errs_of(s2(engine={}), "engine.schema"))

    def test_engine_not_an_object(self):
        for bad in (2, "2", [], None):
            e = config.validate(s2(engine=bad))
            self.assertTrue(any(x.startswith("engine:") for x in e), bad)

    def test_schema2_only_keys_rejected_in_schema1(self):
        for raw in (episode(assets={"street": 1}), episode(output=dict(profiles={}))):
            self.assertTrue(any("needs schema 2" in e and "->" in e for e in config.validate(raw)))


class ShotsRequiredTests(unittest.TestCase):
    def test_empty_list_is_an_error(self):
        self.assertTrue(config.validate(s2(shots=[])))

    def test_shots_dict_or_string_is_an_error(self):
        for bad in (dict(at=0, type="wide"), "manual", 5):
            self.assertTrue(errs_of(s2(shots=bad), "shots"), bad)

    def test_other_shot_and_cue_errors_still_reported(self):
        shots = [dict(at=0, type="wide"), dict(at="line:9x", type="cu", on="ann"), dict(at=3, type="cu")]
        e = config.validate(s2(shots=shots))
        self.assertTrue(any(x.startswith("shots[1].at") for x in e), e)
        self.assertTrue(any(x.startswith("shots[2].on") for x in e), e)

    def test_blocking_order_errors_still_reported_in_schema2(self):
        b = [dict(at="line:2", place=dict(ann=dict(x=1))), dict(at="line:1", place=dict(ann=dict(x=2)))]
        self.assertEqual(config.validate(s2(blocking=b)), config.validate(episode(blocking=b, shots=SHOTS)))

    def test_shots_missing_error_is_single_and_has_fix(self):
        raw = s2()
        del raw["shots"]
        e = config.validate(raw)
        self.assertEqual(len(e), 1)
        self.assertIn("->", e[0])


class ProfileTests(unittest.TestCase):
    def prof(self, raw_extra=None, **profiles):
        raw = s2(output=dict(profiles=profiles))
        raw.update(raw_extra or {})
        return config.validate(raw)

    def test_odd_sizes(self):
        self.assertTrue(self.prof(draft=dict(width=541, height=960)))
        self.assertTrue(self.prof(draft=dict(width=540, height=961)))
        self.assertTrue(self.prof(draft=dict(width=540.0, height=960)))
        self.assertTrue(self.prof(draft=dict(width=True, height=960)))
        self.assertTrue(self.prof(draft=dict(width="540", height=960)))

    def test_wrong_aspect(self):
        e = self.prof(final=dict(width=1080, height=1080))
        self.assertTrue(any("aspect" in x and "vertical" in x for x in e), e)
        self.assertEqual(self.prof(dict(format="square"), final=dict(width=1080, height=1080)), [])
        self.assertTrue(self.prof(dict(format="horizontal"), final=dict(width=1080, height=1920)))

    def test_only_one_dimension_given_breaks_aspect(self):
        self.assertTrue(self.prof(animatic=dict(width=300)))

    def test_fps_rules(self):
        self.assertTrue(self.prof(draft=dict(fps=30)))
        self.assertTrue(self.prof(final=dict(fps=30)))
        self.assertEqual(self.prof(dict(fps=30), final=dict(fps=30), draft=dict(fps=30)), [])
        # animatic / still may differ from the episode fps
        self.assertEqual(self.prof(animatic=dict(fps=12), still=dict(fps=30)), [])
        for bad in (11, 61, 7, 13, 0, -24, 24.0, "24"):
            self.assertTrue(self.prof(animatic=dict(fps=bad)), bad)

    def test_unknown_profile_and_field(self):
        self.assertTrue(any("unknown profile" in e for e in self.prof(fancy={})))
        self.assertTrue(any("unknown field" in e for e in self.prof(final=dict(crf=18))))
        self.assertTrue(self.prof(final=5))
        e = config.validate(s2(output=dict(profiles=[])))
        self.assertTrue(e)
        self.assertTrue(config.validate(s2(output=dict(other=1))))
        self.assertTrue(config.validate(s2(output=5)))

    def test_samples(self):
        for bad in (0, -1, 1.5, True, "8", None):
            self.assertTrue(self.prof(final=dict(samples=bad)), bad)
        self.assertEqual(self.prof(final=dict(samples=1)), [])

    def test_dof_must_be_bool(self):
        for bad in (0, 1, "yes", None):
            self.assertTrue(self.prof(still=dict(dof=bad)), bad)

    def test_partial_profile_merges_with_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            raw = s2(output=dict(profiles=dict(draft=dict(samples=3))), render=dict(samples=12))
            cfg = config.resolve(write_episode(d, raw))
        self.assertEqual(cfg["profiles"]["draft"], dict(width=540, height=960, fps=24, samples=3, dof=False))
        self.assertEqual(cfg["profiles"]["final"]["samples"], 12)
        self.assertEqual(cfg["profiles"]["still"]["samples"], 12)

    def test_default_profile_maths_all_formats(self):
        for fmt, (w, h) in config.FORMATS.items():
            p = config.default_profiles(fmt, 30, 20)
            self.assertEqual(p["final"], dict(width=w, height=h, fps=30, samples=20, dof=True))
            self.assertEqual(p["still"], p["final"])
            for n, s in (("draft", 8), ("animatic", 4)):
                self.assertEqual(p[n], dict(width=w // 2, height=h // 2, fps=30, samples=s, dof=False), (fmt, n))
            for pr in p.values():
                self.assertEqual((pr["width"] * h, pr["height"] * w), (pr["height"] * w, pr["width"] * h))
                self.assertEqual(pr["width"] % 2 + pr["height"] % 2, 0)

    def test_resolved_defaults_match_for_each_format_in_both_schemas(self):
        for fmt in config.FORMATS:
            for raw in (episode(format=fmt), s2(format=fmt)):
                with tempfile.TemporaryDirectory() as d:
                    cfg = config.resolve(write_episode(d, raw))
                self.assertEqual(cfg["profiles"], config.default_profiles(fmt, 24, config.DEFAULTS["render"]["samples"]), fmt)


class PinTests(unittest.TestCase):
    def test_unknown_id_and_bad_values(self):
        self.assertTrue(errs_of(s2(assets={"nope_zz": 1}), "unknown library asset"))
        for bad in (0, -1, "1", 1.0, True, None):
            self.assertTrue(errs_of(s2(assets={"street": bad}), "assets.street"), bad)
        self.assertTrue(config.validate(s2(assets=[])))

    def test_mismatch_names_both_versions_and_asset(self):
        e = errs_of(s2(assets={"street": 7}), "assets.street")[0]
        self.assertIn("pinned version 7", e)
        self.assertIn("library has version", e)
        self.assertIn("street", e)

    def test_pin_of_unused_asset_is_ok_and_not_warned(self):
        idx = [a for a in caps.build()["assets"] if a["id"] != "street"]
        self.assertTrue(idx)
        a = idx[0]
        raw = s2(assets={"street": 1, "landmark_hospital": 1, "landmark_civic": 1, a["id"]: a["version"]})
        self.assertEqual(config.validate(raw), [])
        self.assertEqual(config.warnings(raw), [])

    def test_used_but_unpinned_warns_per_asset(self):
        w = config.warnings(s2(assets={}))
        self.assertTrue(any(x.startswith("assets.street") and "->" in x for x in w), w)

    def test_numeric_cue_blocking_warning_absent_for_schema1(self):
        self.assertEqual(config.warnings(episode()), [])
        self.assertEqual(config.warnings("nonsense"), [])


class DisplayTests(unittest.TestCase):
    CAP = dict(max_words=4, max_chars=20, uppercase=False)

    def chunks(self, **ln):
        line = dict(index=1, who="ann", text="x", start=0, end=48, **ln)
        return [c for c, _, _ in captions.timed_chunks(line, self.CAP, FPS)]

    def test_display_wins_and_text_is_fallback(self):
        line = dict(index=1, who="ann", text="spoken words", start=0, end=48, display="shown")
        self.assertEqual([c for c, _, _ in captions.timed_chunks(line, self.CAP, FPS)], ["shown"])

    def test_empty_display_falls_back_to_text_at_caption_level(self):
        line = dict(index=1, who="ann", text="spoken words", start=0, end=48, display="")
        self.assertEqual([c for c, _, _ in captions.timed_chunks(line, self.CAP, FPS)], ["spoken words"])

    def test_empty_or_blank_display_rejected_by_validator(self):
        for bad in ("", "   ", "...", 5, None, ["a"]):
            lines = [dict(who="ann", text="Hello there.", display=bad), dict(who="bob", text="Hi.")]
            self.assertTrue(errs_of(episode(lines=lines), "lines[0].display"), bad)

    def test_display_chunks_cover_all_words_and_time_span(self):
        line = dict(index=1, who="ann", text="x", start=24, end=96, display="one two three four five six seven")
        ch = captions.timed_chunks(line, self.CAP, FPS)
        self.assertEqual(" ".join(c for c, _, _ in ch).split(), line["display"].split())
        self.assertAlmostEqual(ch[0][1], 1.0)
        self.assertAlmostEqual(ch[-1][2], 4.0)

    def test_direction_tags_are_not_stripped_from_display(self):
        # pin: display is shown verbatim (only `text` has [direction] stripping in audio.prep)
        self.assertEqual(self.chunks(display="[calm] hi"), ["[calm] hi"])

    def test_resolve_keeps_display_and_none_when_absent(self):
        lines = [dict(who="ann", text="Hello there.", display="Hi!"), dict(who="bob", text="Hi.")]
        with tempfile.TemporaryDirectory() as d:
            cfg = config.resolve(write_episode(d, episode(lines=lines)))
        self.assertEqual([ln["display"] for ln in cfg["lines"]], ["Hi!", None])


class PauseTests(unittest.TestCase):
    def test_pause_after_negative_and_non_number(self):
        for bad in (-0.1, "1", None, True, [1]):
            lines = [dict(who="ann", text="Hello there.", pause_after=bad), dict(who="bob", text="Hi.")]
            self.assertTrue(errs_of(episode(lines=lines), "lines[0].pause_after"), bad)

    def test_pause_after_zero_ok_and_both_fields_conflict(self):
        ok = [dict(who="ann", text="Hello there.", pause_after=0), dict(who="bob", text="Hi.")]
        self.assertEqual(config.validate(episode(lines=ok)), [])
        both = [dict(who="ann", text="Hello there.", pause_after=1, gap_after=1), dict(who="bob", text="Hi.")]
        self.assertTrue(errs_of(episode(lines=both), "gap_after says the same"))

    def test_gap_after_alone_still_works(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = config.resolve(write_episode(d, episode(lines=[dict(who="ann", text="Hello there.", gap_after=0.7), dict(who="bob", text="Hi.")])))
        self.assertEqual(cfg["lines"][0]["gap_after"], 0.7)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg missing")
    def test_pause_after_shifts_next_start_and_last_line_extends_total(self):
        def run(p1, p2):
            with tempfile.TemporaryDirectory() as td:
                lines = [dict(who="ann", text="Hello there.", pause_after=p1), dict(who="bob", text="Hi.", pause_after=p2)]
                root = write_episode(Path(td) / "ep", episode(lines=lines, audio=dict(ambience="none")))
                (root / "audio").mkdir()
                make_clip(root / "audio/01.wav", tone=1.0)
                make_clip(root / "audio/02.wav", tone=1.0)
                self.assertEqual(cli("prep", root).returncode, 0)
                return json.loads((root / "build/timeline.json").read_text())
        a, b = run(0.5, 0.5), run(2.0, 0.5)
        self.assertAlmostEqual(((b["lines"][1]["start"] - b["lines"][0]["end"]) - (a["lines"][1]["start"] - a["lines"][0]["end"])) / FPS, 1.5, delta=1 / FPS)
        c = run(0.5, 5.0)
        self.assertGreaterEqual((c["frames"] - c["lines"][1]["end"]) / FPS, 4.9)
        self.assertEqual(a["lines"][1]["start"], c["lines"][1]["start"])


class LineIdTests(unittest.TestCase):
    def lines(self, *ids):
        return [dict(who="ann" if i % 2 == 0 else "bob", text="Hello there.", **({"id": x} if x is not None else {})) for i, x in enumerate(ids)]

    def test_defaults_are_L01_and_stable_under_explicit_ids(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = config.resolve(write_episode(d, episode(lines=self.lines(None, "open", None))))
        self.assertEqual([ln["id"] for ln in cfg["lines"]], ["L01", "open", "L03"])

    def test_duplicate_and_bad_ids(self):
        self.assertTrue(errs_of(episode(lines=self.lines("a", "a")), "lines[1].id"))
        for bad in (5, None, "", "a b", "-x", "x" * 33, ["a"]):
            lines = self.lines("ok", "ok2")
            lines[1]["id"] = bad
            self.assertTrue(errs_of(episode(lines=lines), "lines[1].id"), bad)
        self.assertEqual(config.validate(episode(lines=self.lines("a", "B_2-x", "x" * 32))), [])

    def test_explicit_id_colliding_with_a_default_id(self):
        # an explicit "L02" on line 1 and the default id of line 2 are both "L02": a validation error
        self.assertTrue(errs_of(episode(lines=self.lines("L02", None)), "lines[1].id"))

    def test_id_overlay_uses_ids_and_dashes_before_first_line(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = config.resolve(write_episode(d, episode(lines=self.lines("open", None))))
        tl = dict(fps=FPS, frames=96, lines=[dict(start=24, end=48), dict(start=60, end=90)])
        sty, ev = captions.id_overlay(cfg, tl)
        self.assertTrue(sty.startswith("Style: Ids,"))
        self.assertTrue(ev[0].startswith("Dialogue: 3,0:00:00.00,") and ",Ids,,0,0,0,,--  " in ev[0])
        joined = "\n".join(ev)
        self.assertIn(",open  ", joined)
        self.assertIn(",L02  ", joined)
        self.assertNotIn("Ids,,0,0,0,,L01", joined)
        self.assertEqual(len(ev), 40)  # 4 s of 0.1 s events


def tiles(segs, shots):
    """holds tile [first start .. last end+1) with no gap or overlap"""
    return all(a["end"] == b["start"] for a, b in zip(segs, segs[1:])) and segs[0]["start"] == shots[0]["start"] and segs[-1]["end"] == shots[-1]["end"] + 1


class SegmentTests(unittest.TestCase):
    def shot_list(self, *secs):
        out, t = [], 0
        for s in secs:
            n = round(s * FPS)
            out.append(dict(start=t, end=t + n - 1))
            t += n
        return out

    def lens(self, secs):
        sh = self.shot_list(*secs)
        return [(s["end"] - s["start"]) / FPS for s in animatic.segments(sh, FPS)]

    def test_exact_multiples_and_short_shots(self):
        self.assertEqual(self.lens([4]), [4.0])
        self.assertEqual(self.lens([8]), [4.0, 4.0])
        self.assertEqual(self.lens([2, 1, 0.5]), [2.0, 1.0, 0.5])
        self.assertEqual(self.lens([4.5]), [4.5])  # tail 0.5 s merged

    def test_tail_boundaries(self):
        self.assertEqual(self.lens([8.5]), [4.0, 4.5])
        self.assertEqual(self.lens([9.0]), [4.0, 4.0, 1.0])  # tail exactly 1 s kept
        self.assertEqual(self.lens([8.96]), [4.0, 119 / 24])
        self.assertEqual(self.lens([12.5]), [4.0, 4.0, 4.5])

    def test_still_frame_lies_within_segment(self):
        for sg in animatic.segments(self.shot_list(0.1, 3, 8.5, 20), FPS):
            self.assertTrue(sg["start"] <= sg["still"] < sg["end"], sg)

    def test_single_frame_shot(self):
        segs = animatic.segments([dict(start=5, end=5)], FPS)
        self.assertEqual(segs, [dict(still=5, start=5, end=6)])

    def test_empty(self):
        self.assertEqual(animatic.segments([], FPS), [])

    def test_random_shot_lists_tile_exactly(self):
        rng = random.Random(4242)
        for _ in range(300):
            fps = rng.choice([12, 24, 30, 60])
            sh, t = [], rng.randint(0, 30)
            first = t
            for _ in range(rng.randint(1, 8)):
                n = rng.randint(1, 40 * fps)
                sh.append(dict(start=t, end=t + n - 1))
                t += n
            segs = animatic.segments(sh, fps)
            self.assertTrue(tiles(segs, sh), sh)
            self.assertEqual(sum(s["end"] - s["start"] for s in segs), t - first)
            for s in segs:
                self.assertTrue(s["start"] <= s["still"] < s["end"])
            long_ones = [s for s in segs if (s["end"] - s["start"]) > round(4 * fps) * 2]
            self.assertEqual(long_ones, [])  # no hold exceeds step + merged tail
            # every non-final hold of a shot is a full step
            for sh_ in sh:
                inner = [s for s in segs if sh_["start"] <= s["start"] <= sh_["end"]]
                for s in inner[:-1]:
                    self.assertEqual(s["end"] - s["start"], round(4 * fps))

    def test_concat_list_repeats_last_file_and_sums_durations(self):
        segs = animatic.segments(self.shot_list(2, 8.5), FPS)
        names = [f"s{i}.png" for i in range(len(segs))]
        txt = animatic.concat_list(segs, FPS, names)
        lines = txt.splitlines()
        self.assertEqual(lines[-1], f"file '{names[-1]}'")
        self.assertAlmostEqual(sum(float(x.split()[1]) for x in lines if x.startswith("duration")), 10.5, places=4)


class CapsTests(unittest.TestCase):
    def test_json_serialisable_and_stable(self):
        a, b = caps.build(), caps.build()
        self.assertEqual(json.dumps(a), json.dumps(b))  # same key order, same content
        self.assertEqual(json.loads(json.dumps(a)), a)
        self.assertEqual(a["engine_version"], __version__)

    def test_cli_output_identical_across_calls(self):
        self.assertEqual(cli("caps", "--json").stdout, cli("caps", "--json").stdout)

    def test_style_entries_have_type_default_and_enums(self):
        st = caps.build()["style"]
        for key, e in st.items():
            self.assertIn("type", e, key)
            self.assertIn("default", e, key)
            self.assertIsInstance(e["type"], str, key)
        for (g, k), vals in config.STYLE_ENUMS.items():
            self.assertEqual(st[f"{g}.{k}"]["enum"], list(vals))
        self.assertEqual(st["acting.blink_interval"]["default"], config.STYLE_DEFAULTS["acting"]["blink_interval"])

    def test_every_style_enum_value_is_accepted_by_validator(self):
        for (g, k), vals in config.STYLE_ENUMS.items():
            for v in vals:
                self.assertEqual([e for e in config.validate(episode(style={g: {k: v}})) if e.startswith(f"style.{g}.{k}")], [], (g, k, v))
            self.assertTrue([e for e in config.validate(episode(style={g: {k: "zzz-not-valid"}})) if f"style.{g}.{k}" in e], (g, k))

    def test_output_profile_fields_are_listed_and_accepted(self):
        out = caps.build()["output"]
        self.assertEqual(out["profiles"], ["final", "draft", "animatic", "still"])
        self.assertEqual(set(out["fields"]), set(config.PROFILE_FIELDS))
        for fmt, defaults in out["defaults"].items():
            self.assertEqual(set(defaults), set(out["profiles"]))
            for name, pr in defaults.items():
                self.assertEqual(set(pr), set(out["fields"]))
                raw = s2(format=fmt, output=dict(profiles={name: pr}))
                self.assertEqual(config.validate(raw), [], (fmt, name))

    def test_assets_have_params_and_version(self):
        for a in caps.build()["assets"]:
            for f in ("id", "kind", "version", "label", "params"):
                self.assertIn(f, a)
            self.assertIsInstance(a["params"], dict)
            self.assertIsInstance(a["version"], int)

    def test_assets_sorted(self):
        a = caps.build()["assets"]
        self.assertEqual([(x["kind"], x["id"]) for x in a], sorted((x["kind"], x["id"]) for x in a))


class ValidateJsonTests(unittest.TestCase):
    def run_validate(self, raw=None, text=None):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        if text is not None:
            Path(d, "episode.json").write_text(text, encoding="utf-8")
        else:
            write_episode(d, raw)
        r = cli("validate", d, "--json")
        return r, json.loads(r.stdout)

    def test_bad_json_file(self):
        for txt in ("{not json", "", "[1,2]"):
            r, data = self.run_validate(text=txt)
            self.assertEqual(r.returncode, 2, txt)
            self.assertFalse(data["ok"])
            self.assertTrue(data["errors"][0]["fix"])
            self.assertEqual(data["warnings"], [])

    def test_multiple_errors_and_fix_always_nonempty(self):
        raw = s2(engine=dict(schema=2, requires="99.0"), seed=1, assets={"nope_zz": 1},
                 lines=[dict(who="zed", text="Hello there.", display=" "), dict(who="bob", text="Hi.", pause_after=-1)],
                 output=dict(profiles=dict(final=dict(width=1001))))
        r, data = self.run_validate(raw)
        self.assertEqual(r.returncode, 2)
        self.assertFalse(data["ok"])
        self.assertGreaterEqual(len(data["errors"]), 6)
        for e in data["errors"] + data["warnings"]:
            self.assertEqual(set(e), {"path", "message", "fix"})
            self.assertTrue(isinstance(e["fix"], str) and e["fix"].strip(), e)
            self.assertTrue(e["path"] and e["message"], e)

    def test_ok_with_warnings(self):
        r, data = self.run_validate(s2())
        self.assertEqual(r.returncode, 0)
        self.assertTrue(data["ok"])
        self.assertEqual(data["errors"], [])
        self.assertTrue(data["warnings"])
        self.assertTrue(all(w["fix"].strip() for w in data["warnings"]))

    def test_schema1_ok_no_warnings(self):
        r, data = self.run_validate(episode())
        self.assertEqual((r.returncode, data), (0, dict(ok=True, errors=[], warnings=[])))

    def test_stdout_is_pure_json(self):
        r, _ = self.run_validate(episode(lines=[]))
        self.assertEqual(r.stdout.strip()[0], "{")


class ManifestTests(unittest.TestCase):
    def test_sha256_of_temp_file(self):
        import hashlib
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "f.bin"
            data = b"abc" * 1_000_000  # spans several read blocks
            p.write_bytes(data)
            self.assertEqual(manifest.sha256(p), hashlib.sha256(data).hexdigest())
            p.write_bytes(b"")
            self.assertEqual(manifest.sha256(p), hashlib.sha256(b"").hexdigest())

    def test_git_state_none_outside_a_checkout(self):
        with tempfile.TemporaryDirectory() as d:
            old = manifest.REPO
            manifest.REPO = Path(d)
            try:
                self.assertIsNone(manifest.git_state())
            finally:
                manifest.REPO = old

    def test_first_line_unknown_for_missing_tool_or_failure(self):
        self.assertEqual(manifest.first_line(["definitely-not-a-tool-zz"]), "unknown")
        self.assertEqual(manifest.first_line(["false"]), "unknown")
        self.assertEqual(manifest.first_line(["printf", "a\\nb\\n"]), "a")
        self.assertEqual(manifest.first_line(["true"]), "unknown")

    def test_font_file_without_fc_match_falls_back(self):
        fam, path = manifest.font_file("Definitely Not A Font Zz")
        self.assertIsInstance(fam, str)
        self.assertTrue(path is None or isinstance(path, str))

    def test_asset_ids_unique_and_start_with_street(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = config.resolve(write_episode(d, s2()))
        ids = manifest.asset_ids(cfg)
        self.assertEqual(ids[0], "street")
        self.assertEqual(len(ids), len(set(ids)))

    def test_build_fields_with_non_git_repo(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = config.resolve(write_episode(Path(d) / "ep", s2(lines=[dict(who="ann", text="Hello there."), dict(who="bob", text="Hi.")])))
            (cfg["root"] / "audio").mkdir()
            (cfg["root"] / "audio/01.wav").write_bytes(b"RIFFfake")
            cfg["lines"][0]["audio"] = "audio/01.wav"
            cfg["paths"]["build"].mkdir(parents=True, exist_ok=True)
            cfg["paths"]["scene"].write_text("{}", encoding="utf-8")
            old = manifest.REPO
            manifest.REPO = Path(d) / "nogit"
            try:
                m = manifest.build(cfg, dict(render=dict(quality="final")), "render")
            finally:
                manifest.REPO = old
            import hashlib
            self.assertEqual(m["engine"], dict(version=__version__, commit=None, dirty=None))
            self.assertEqual(m["stage"], "render")
            self.assertEqual(m["scene_sha256"], hashlib.sha256(b"{}").hexdigest())
            self.assertEqual(m["inputs"]["audio"], {"audio/01.wav": hashlib.sha256(b"RIFFfake").hexdigest()})
            self.assertEqual(m["profile"]["name"], "final")
            self.assertEqual(m["profile"]["width"], 1080)
            self.assertIn(dict(id="street", version=1), m["assets"])
            json.dumps(m)

class DefaultLineIdTests(unittest.TestCase):
    def test_explicit_id_colliding_with_a_default_id_is_an_error(self):
        lines = [dict(who="ann", text="Hello there.", id="L02"), dict(who="bob", text="Hi.")]
        errs = config.validate(episode(lines=lines))
        self.assertEqual(len(errs), 1, errs)
        self.assertIn("L02", errs[0])
        self.assertIn("line 1", errs[0])
        self.assertTrue(errs[0].startswith("lines[1]"), errs[0])
        ok = [dict(who="ann", text="Hello there.", id="L03"), dict(who="bob", text="Hi.")]
        self.assertEqual(config.validate(episode(lines=ok)), [])


if __name__ == "__main__":
    unittest.main()
