"""Word timing (SPEC 12.2 to 12.4): alignment, the line:N@word:K cue, aligned captions, emphasis, srt/vtt, and the mux-only guarantee."""
import json
import re
import shutil
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from helpers import build_v2, cli, episode, make_clip, narrated, write_episode
from stickman_shorts import audio, captions, config, segments

HAVE_FF = shutil.which("ffmpeg") is not None
EXTRA = dict(engine="e", library_py="l", presets="p", font=None, assets={}, blender="b")  # engine inputs of a segment key, fixed
TEXT = "Hello there, my dear Bob and Ann."
# relative to the clip file: make_clip(lead=0.4) puts the speech at 0.4 s
ALIGN = [dict(w=w, s=round(0.4 + 0.2 * i, 3), e=round(0.4 + 0.2 * i + 0.15, 3)) for i, w in enumerate(["Hello", "there,", "my", "dear", "Bob", "and", "Ann."])]


def legacy_cue(cue, lines, fps, preroll=0.12):
    """the cue parser as it was before word cues (SPEC 2), kept here to prove the old forms resolve to the same frames"""
    if isinstance(cue, (int, float)):
        return round(cue * fps)
    m = re.fullmatch(r"line:(\d+)(?:\+(\d+(?:\.\d+)?)(%|s))?", cue)
    ln = lines[int(m.group(1)) - 1]
    if not m.group(2):
        return ln["start"] - round(preroll * fps)
    amt = float(m.group(2))
    return ln["start"] + (round(amt / 100 * (ln["end"] - ln["start"])) if m.group(3) == "%" else round(amt * fps))


def seconds(h, m, s):
    return int(h) * 3600 + int(m) * 60 + float(s)


class CueTests(unittest.TestCase):
    LINES = [dict(start=14, end=274, words=[dict(w="a", s=0.75, e=1.0), dict(w="b", s=1.25, e=1.5)]), dict(start=300, end=400)]

    def test_word_cue_resolves_to_the_aligned_time(self):
        for fps in (24, 30):
            self.assertEqual(config.parse_cue("line:1@word:1", self.LINES, fps), round(0.75 * fps))
            self.assertEqual(config.parse_cue("line:1@word:2", self.LINES, fps), round(1.25 * fps))
            self.assertEqual(config.parse_cue("line:1@word:2+0.2s", self.LINES, fps), round(1.45 * fps))

    def test_a_beat_timed_by_words_gets_the_exact_frames(self):
        from stickman_shorts import shots
        for fps in (24, 30):
            for words, want in (([1], (round(0.75 * fps), 274)), ([2], (round(1.25 * fps), 274)), ([1, 1], (round(0.75 * fps), round(1.0 * fps))),
                                ([1, 2], (round(0.75 * fps), round(1.5 * fps)))):
                b = shots.words_to_span(dict(line=1, words=words, gesture="shrug", who="ann"), self.LINES, fps)
                self.assertNotIn("words", b)
                self.assertEqual(shots.beat_frames(self.LINES[0], b["span"]), want, (fps, words))
        same = dict(line=1, span=[0.2, 0.4], gesture="shrug", who="ann")
        self.assertIs(shots.words_to_span(same, self.LINES, 24), same)

    def test_beat_words_are_validated_against_the_alignment(self):
        raw = lambda **b: episode(lines=[dict(who="ann", text=TEXT, alignment=ALIGN), dict(who="bob", text="Hi.")],
                                  beats=[dict(dict(line=1, gesture="shrug", who="ann"), **b)])
        self.assertEqual(config.validate(raw(words=[2, 4])), [])
        self.assertEqual(config.validate(raw(words=[7])), [])
        for b, text in ((dict(words=[2, 4], span=[0, 0.5]), "give span or words, not both"), (dict(words=[4, 2]), "from <= to"), (dict(words=[0]), "counted from 1"),
                        (dict(words=[8]), "there is no word 8"), (dict(words=[1], line=2), "line 2 has no alignment"), (dict(words="2"), "must be [from]")):
            got = config.validate(raw(**b))
            self.assertTrue(len(got) == 1 and "beats[0].words" in got[0] and text in got[0], (b, got))
        for line in ("x", None, 9):  # a wrong line is one error about the line, not a traceback
            got = config.validate(raw(words=[1], line=line))
            self.assertTrue(got and all("beats[0].words" not in e for e in got), (line, got))

    def test_word_cue_errors(self):
        for cue, text in (("line:2@word:1", "line 2 has no alignment"), ("line:1@word:3", "line 1 has 2 aligned words, there is no word 3"),
                          ("line:1@word:0", "no word 0"), ("line:3@word:1", "line 3 does not exist"), ("line:1@word:x", "use \"line:N\"")):
            with self.assertRaises((ValueError, IndexError)) as cm:
                config.parse_cue(cue, self.LINES, 24)
            self.assertIn(text, str(cm.exception))

    def test_old_forms_unchanged(self):
        for fps in (24, 30, 25):
            for cue in (0, 12.5, 3, "line:1", "line:2", "line:1+40%", "line:2+100%", "line:1+1.5s", "line:2+0s", "line:2+0.25s"):
                self.assertEqual(config.parse_cue(cue, self.LINES, fps), legacy_cue(cue, self.LINES, fps), (cue, fps))
        self.assertEqual(config.parse_cue("line:1", self.LINES, 24), 14 - round(0.12 * 24))
        self.assertEqual(config.parse_cue("line:2+40%", self.LINES, 24), 300 + 40)

    def test_validation_checks_the_alignment_of_that_line(self):
        raw = lambda **kw: episode(lines=[dict(who="ann", text=TEXT, alignment=ALIGN), dict(who="bob", text="Hi.")], **kw)
        ok = lambda e: self.assertEqual(config.validate(e), [])
        ok(raw(shots=[dict(at="line:1@word:3", type="wide"), dict(at="line:1@word:5+0.2s", type="cu", on="ann")]))
        ok(raw(cards=[dict(at="line:1@word:7", style="stamp", text="X")]))
        ok(raw(blocking=[dict(at="line:1@word:2", pose=dict(ann="sit"))]))
        ok(raw(segments=[dict(id="a", at=0), dict(id="b", at="line:1@word:4")]))
        ok(raw(style=dict(thumb=dict(at="line:1@word:2"))))
        ok(raw(audio=dict(sfx=[dict(file="s.wav", at="line:1@word:2")])))
        for e, path, text in ((raw(shots=[dict(at="line:2@word:1", type="wide")]), "shots[0].at", "line 2 has no alignment"),
                              (raw(shots=[dict(at="line:1@word:9", type="wide")]), "shots[0].at", "line 1 has 7 aligned words"),
                              (raw(cards=[dict(at="line:2@word:1", style="stamp", text="X")]), "cards[0].at", "no alignment"),
                              (raw(blocking=[dict(at="line:2@word:1", pose=dict(ann="sit"))]), "blocking[0].at", "no alignment"),
                              (raw(segments=[dict(id="a", at=0), dict(id="b", at="line:2@word:1")]), "segments[1].at", "no alignment"),
                              (raw(audio=dict(music=[dict(file="m.wav", at="line:2@word:2")])), "audio.music[0].at", "no alignment")):
            errs = config.validate(e)
            self.assertTrue(any(x.startswith(path) and text in x for x in errs), (path, errs))


@unittest.skipUnless(HAVE_FF, "ffmpeg missing")
class AlignedTimelineTests(unittest.TestCase):
    """prep and captions on real clips, at 24 and 30 fps"""

    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        cls.base = Path(cls.td.name).resolve()

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def episode(self, fps, **over):
        root = self.base / f"ep{fps}_{len(list(self.base.iterdir()))}"
        (root / "audio").mkdir(parents=True)
        make_clip(root / "audio/01.wav", tone=1.8, lead=0.4, tail=0.4)
        make_clip(root / "audio/02.wav", tone=1.0, lead=0.3, tail=0.2, freq=330)
        raw = episode(fps=fps, captions=dict(max_words=1, uppercase=False), lines=[dict(who="ann", text=TEXT, alignment=ALIGN), dict(who="bob", text="Hi there.")], **over)
        write_episode(root, raw)
        cfg = config.resolve(root)
        return cfg, audio.prep(cfg)

    def test_timeline_words_are_trimmed_and_absolute(self):
        for fps in (24, 30):
            cfg, tl = self.episode(fps)
            ln = tl["lines"][0]
            self.assertNotIn("words", tl["lines"][1])
            self.assertEqual([w["w"] for w in ln["words"]], [a["w"] for a in ALIGN])
            for w, a in zip(ln["words"], ALIGN):  # the 0.4 s of leading silence prep trims is subtracted: the first word starts with the line
                self.assertAlmostEqual(w["s"], ln["start"] / fps + (a["s"] - 0.4), delta=1 / fps)
                self.assertAlmostEqual(w["e"] - w["s"], a["e"] - a["s"], delta=0.01)
            self.assertAlmostEqual(ln["words"][0]["s"], ln["start"] / fps, delta=1 / fps)
            self.assertEqual(config.parse_cue("line:1@word:3", tl["lines"], fps), round(ln["words"][2]["s"] * fps))
            self.assertEqual(config.parse_cue("line:1@word:3+0.2s", tl["lines"], fps), round((ln["words"][2]["s"] + 0.2) * fps))
            with self.assertRaises(ValueError):
                config.parse_cue("line:2@word:1", tl["lines"], fps)

    def test_alignment_past_the_clip_is_an_error(self):
        root = self.base / "toolong"
        (root / "audio").mkdir(parents=True)
        make_clip(root / "audio/01.wav", tone=0.5, lead=0.1, tail=0.1)
        make_clip(root / "audio/02.wav", tone=0.5, lead=0.1, tail=0.1)
        write_episode(root, episode(lines=[dict(who="ann", text="Hi there.", alignment=[dict(w="Hi", s=0.1, e=0.3), dict(w="there", s=0.4, e=2.5)]),
                                           dict(who="bob", text="Yes.")]))
        with self.assertRaises(config.CliError) as cm:
            audio.prep(config.resolve(root))
        self.assertIn("lines[0].alignment[1].e: word ends at 2.5 s but the clip is 0.70 s long", str(cm.exception))

    def test_caption_word_onsets_follow_the_alignment(self):
        for fps in (24, 30):
            cfg, tl = self.episode(fps)
            ass, _ = captions.build(cfg, tl)
            ev = re.findall(r"Dialogue: 0,(\d+):(\d+):([\d.]+),(\d+):(\d+):([\d.]+),Cap,,0,0,0,,(.*)", ass)
            starts = [seconds(*e[:3]) for e in ev]
            ends = [seconds(*e[3:6]) for e in ev]
            words = tl["lines"][0]["words"]
            self.assertEqual(len(ev), len(words) + 2)  # one chunk per word, then the two words of line 2
            for st, w in zip(starts, words):
                self.assertLessEqual(abs(st - w["s"]) * fps, 1, (fps, st, w))
            self.assertEqual([e[6].rsplit("}", 1)[-1] for e in ev[:7]], ["Hello", "there,", "my", "dear", "Bob", "and", "Ann."])
            # a chunk stays until the next word starts; the last chunk of the line until the audio of the line ends
            self.assertAlmostEqual(ends[0], starts[1], delta=0.011)
            self.assertAlmostEqual(ends[6], tl["lines"][0]["end"] / fps, delta=1 / fps)

    def test_word_highlight_moves_at_each_onset(self):
        hl = captions.ass_color(config.STYLE_DEFAULTS["captions"]["highlight_color"])
        for fps in (24, 30):
            cfg, tl = self.episode(fps)
            cfg["captions"]["max_words"], cfg["captions"]["max_chars"] = 4, 40
            off, _ = captions.build(cfg, tl)
            cfg["captions"]["word_highlight"] = True
            ass, _ = captions.build(cfg, tl)
            self.assertNotEqual(ass, off)
            ev = re.findall(r"Dialogue: 0,(\d+):(\d+):([\d.]+),(\d+):(\d+):([\d.]+),Cap,,0,0,0,,(.*)", ass)
            words = tl["lines"][0]["words"]
            seen = []  # (start, highlighted word) of the events of line 1
            for e in ev:
                m = re.findall(r"\{\\c" + hl + r"\}([^{]+)\{", e[6])
                if m and seconds(*e[:3]) < tl["lines"][0]["end"] / fps:
                    seen.append((seconds(*e[:3]), m[0]))
            self.assertEqual([w for _, w in seen], [t for t in ["Hello", "there,", "my", "dear", "Bob", "and", "Ann."]])
            for (st, _), w in zip(seen, words):
                self.assertLessEqual(abs(st - w["s"]) * fps, 1, (fps, st, w))
            self.assertEqual(ev[0][6].count("Hello") + ev[0][6].count("there,"), 2)  # the chunk stays on screen, only the highlight moves
        cfg["captions"]["word_highlight"] = False
        self.assertEqual(captions.build(cfg, tl)[0], off)  # off = the same file as without the option

    def test_word_highlight_with_display_and_emphasis(self):
        cfg, tl = self.episode(24)
        cfg["captions"]["word_highlight"] = True
        cfg["captions"]["max_words"], cfg["captions"]["max_chars"] = 8, 60
        cfg["lines"][0]["emphasis"] = ["Bob"]
        ass, _ = captions.build(cfg, tl)
        em = captions.ass_color(config.STYLE_DEFAULTS["captions"]["emphasis_color"])
        self.assertIn(f"{{\\c{em}}}Bob", ass)  # emphasised, not the current word
        tl["lines"][0]["display"] = "Hello, dear Bob and Ann"  # other words than spoken: onsets spread in proportion
        ass2, _ = captions.build(cfg, tl)
        self.assertGreater(len(re.findall(r"Cap,,0,0,0,,", ass2)), 4)

    def test_without_alignment_captions_keep_the_proportional_timing(self):
        cfg, tl = self.episode(24)
        for ln in tl["lines"]:
            ln.pop("words", None)
        ass, _ = captions.build(cfg, tl)
        first = re.search(r"Dialogue: 0,([^,]*),", ass).group(1)
        self.assertEqual(first, captions.ts(tl["lines"][0]["start"] / 24))  # chunks fill the line from its first frame
        lens = [len(w) + 3 for w in TEXT.split()]  # the old rule: a chunk takes the share of the line that its characters (+ 3) have
        ln = tl["lines"][0]
        self.assertAlmostEqual(captions.timed_chunks(ln, dict(max_words=1, max_chars=20, uppercase=False), 24)[1][1],
                               ln["start"] / 24 + (ln["end"] - ln["start"]) / 24 * lens[0] / sum(lens))

    def test_display_with_other_words_shares_the_span_in_proportion(self):
        line = dict(start=0, end=240, text="twenty twenty six", display="2026 is here now",
                    words=[dict(w="twenty", s=1.0, e=1.4), dict(w="twenty", s=1.5, e=1.9), dict(w="six", s=2.0, e=4.0)])
        t = captions.word_times(line, captions.tokens(line["display"]))
        self.assertEqual(t[0][0], 1.0)
        self.assertAlmostEqual(t[-1][1], 4.0)
        self.assertTrue(all(abs(a[1] - b[0]) < 1e-9 for a, b in zip(t, t[1:])))  # contiguous
        self.assertAlmostEqual(t[0][1] - t[0][0], 3.0 * 4 / 13)  # "2026" is 4 of the 13 characters
        cap = dict(max_words=4, max_chars=30, uppercase=False)
        got = captions.timed_chunks(line, cap, 24)
        self.assertEqual([(c, a) for c, a, _ in got], [("2026 is here now", 1.0)])
        same = dict(line, display="twenty twenty 6")  # same number of words as the alignment: its own times
        self.assertEqual(captions.word_times(same, captions.tokens(same["display"])), [(1.0, 1.4), (1.5, 1.9), (2.0, 4.0)])

    def test_phrase_boundaries(self):
        toks = "we walked to the shop and then bought bread".split()
        bb = config.STYLE_DEFAULTS["captions"]["break_before"]
        phrases = lambda t, mw, mc, b: [" ".join(t[i] for i in g) for g in captions.phrase_chunks(t, mw, mc, b)]
        self.assertEqual(phrases(toks, 4, 20, bb), ["we walked", "to the shop", "and then bought", "bread"])
        # the greedy chunking that lines without an alignment keep, and the same words with an empty break list
        self.assertEqual(captions.chunks(" ".join(toks), 4, 20), ["we walked to the", "shop and then bought", "bread"])
        self.assertEqual(phrases(toks, 4, 20, []), ["we walked to the", "shop and then bought", "bread"])
        punct = "Well, we walked home. Then we ate.".split()
        self.assertEqual(phrases(punct, 5, 30, bb), ["Well,", "we walked home.", "Then we ate."])
        for mw, mc in ((2, 12), (3, 15), (5, 40)):  # the limits always hold
            self.assertTrue(all(len(g) <= mw and sum(len(toks[i]) + 1 for i in g) - 1 <= mc for g in captions.phrase_chunks(toks, mw, mc, bb)), (mw, mc))

    def test_emphasis(self):
        cfg, tl = self.episode(24)
        plain, _ = captions.build(cfg, tl)
        cfg["lines"][0]["emphasis"] = ["bob", "Ann"]
        ass, _ = captions.build(cfg, tl)
        col = captions.ass_color(config.STYLE_DEFAULTS["captions"]["emphasis_color"])
        self.assertEqual(ass.count(f"{{\\c{col}}}Bob{{\\c"), 1)
        self.assertIn(f"{{\\c{col}}}Ann.{{\\c", ass)
        self.assertNotEqual(ass, plain)
        cfg["style"] = dict(config.STYLE_DEFAULTS, captions=dict(config.STYLE_DEFAULTS["captions"], emphasis_color="#00ff00", emphasis_scale=130))
        ass, _ = captions.build(cfg, tl)
        self.assertIn("{\\c&H0000FF00\\fscx130\\fscy130}Bob{\\c", ass)
        self.assertIn("\\fscx100\\fscy100}", ass)
        cfg["lines"][0]["emphasis"] = None
        cfg["style"] = None
        self.assertEqual(captions.build(cfg, tl)[0], plain)  # inert without emphasis

    def test_vtt_escapes_markup_srt_does_not(self):
        cues = [(0.0, 1.0, "Tom & Jerry <b> > 3")]
        self.assertIn("Tom &amp; Jerry &lt;b&gt; &gt; 3", captions.vtt(cues))
        self.assertIn("Tom & Jerry <b> > 3", captions.srt(cues))

    def test_srt_and_vtt_export(self):
        cfg, tl = self.episode(24)
        root = cfg["root"]
        r = cli("captions", root, "--srt", "--vtt")
        self.assertEqual(r.returncode, 0, r.stderr)
        cues = captions.subtitle_cues(cfg, tl)
        self.assertEqual(len(cues), 9)
        srt = (root / "out" / f"{cfg['slug']}.srt").read_text()
        blocks = [b.split("\n") for b in srt.strip().split("\n\n")]
        self.assertEqual(len(blocks), len(cues))
        sec = lambda t: seconds(*re.split(r"[:,.]", t)[:2], "%s.%s" % tuple(re.split(r"[:,.]", t)[2:]))
        for i, (b, (a, e, text)) in enumerate(zip(blocks, cues), 1):
            self.assertEqual(b[0], str(i))
            s0, s1 = b[1].split(" --> ")
            self.assertAlmostEqual(sec(s0), a, delta=0.001)
            self.assertAlmostEqual(sec(s1), e, delta=0.001)
            self.assertEqual(b[2], text)
        self.assertEqual([b[2] for b in blocks[:3]], ["Hello", "there,", "my"])  # natural case, no styling
        vtt = (root / "out" / f"{cfg['slug']}.vtt").read_text()
        self.assertTrue(vtt.startswith("WEBVTT\n\n"))
        vb = [b.split("\n") for b in vtt[len("WEBVTT\n\n"):].strip().split("\n\n")]
        self.assertEqual([b[0].replace(".", ",") for b in vb], [b[1] for b in blocks])
        self.assertEqual([b[1] for b in vb], [b[2] for b in blocks])
        # the caption onsets in captions.ass are the same times
        ass, _ = captions.build(cfg, tl)
        self.assertEqual(re.findall(r"Dialogue: 0,([^,]*),", ass), [captions.ts(a) for a, _, _ in cues])
        # one flag writes one file, an explicit path is honoured, no flag writes both
        dest = self.base / "x"
        self.assertEqual(cli("captions", root, "--srt", dest / "a.srt").returncode, 0)
        self.assertTrue((dest / "a.srt").exists() and not (dest / "a.vtt").exists())
        (root / "out" / f"{cfg['slug']}.vtt").unlink()
        self.assertEqual(cli("captions", root).returncode, 0)
        self.assertTrue((root / "out" / f"{cfg['slug']}.vtt").exists())


class MuxOnlyTests(unittest.TestCase):
    """audio and caption edits never change a segment's render key (SPEC 11.8): they are composited at mux time"""

    def keys(self, raw, words=False):
        scene, cfg, tl, _ = build_v2(raw)
        if words:
            for ln in tl["lines"]:
                ln["words"] = [dict(w="x", s=ln["start"] / 24 + 0.1, e=ln["start"] / 24 + 0.2)]
            scene["lines"] = tl["lines"]
        return segments.keys_of(scene, EXTRA)

    @mock.patch.object(config, "sound_file_errors", lambda raw, root: [])  # the sound files named below do not exist
    def test_audio_and_caption_edits_leave_the_keys(self):
        base = narrated(segments=[dict(id="a", at=0), dict(id="b", at="line:3")])
        want = self.keys(base)
        edits = [
            dict(audio=dict(music=[dict(file="m.wav", at="line:2", loop=True, duck=6)], sfx=[dict(file="s.wav", at=2)], beds=[dict(ambience="park")])),
            dict(audio=dict(music="m.wav", ambience="street", ambience_db=-20, lufs=-16)),
            dict(captions=dict(style="karaoke", max_words=2, uppercase=False)),
            dict(style=dict(captions=dict(emphasis_color="#00ff00", emphasis_scale=120, break_before=["and"]), audio=dict(duck_depth=3, onset_threshold=-40, true_peak=-2))),
            dict(lines=[dict(ln, gain=-4, display="Some words!", emphasis=["words"], alignment=[dict(w="Some", s=0.1, e=0.3), dict(w="words", s=0.4, e=0.8)])
                        for ln in base["lines"]]),
        ]
        for e in edits:
            self.assertEqual(self.keys(dict(base, **e)), want, list(e))
        self.assertEqual(self.keys(base, words=True), want)  # words on the timeline lines (scene.json carries them) are not part of a key


@unittest.skipUnless(HAVE_FF, "ffmpeg missing")
class TimelineFilesTests(unittest.TestCase):
    def test_word_cue_in_a_shot_and_validate_cli(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve() / "ep"
            (root / "audio").mkdir(parents=True)
            make_clip(root / "audio/01.wav", tone=1.8)
            make_clip(root / "audio/02.wav", tone=1.0)
            write_episode(root, episode(shots=[dict(at=0, type="wide"), dict(at="line:1@word:4", type="cu", on="ann")],
                                        lines=[dict(who="ann", text=TEXT, alignment=ALIGN), dict(who="bob", text="Hi.")]))
            for c in ("prep", "plan"):
                self.assertEqual(cli(c, root).returncode, 0)
            tl = json.loads((root / "build/timeline.json").read_text())
            scene = json.loads((root / "build/scene.json").read_text())
            cut = next(s for s in scene["shots"] if s["type"] == "cu")
            self.assertEqual(cut["start"], round(tl["lines"][0]["words"][3]["s"] * 24))
            self.assertEqual(scene["lines"][0]["words"], tl["lines"][0]["words"])
            bad = episode(shots=[dict(at="line:2@word:1", type="wide")], lines=[dict(who="ann", text=TEXT, alignment=ALIGN), dict(who="bob", text="Hi.")])
            (root / "episode.json").write_text(json.dumps(bad))
            r = cli("validate", root, "--json")
            self.assertEqual(r.returncode, 2)
            err = json.loads(r.stdout)["errors"][0]
            self.assertEqual(err["path"], "shots[0].at")
            self.assertIn("line 2 has no alignment", err["message"])


if __name__ == "__main__":
    unittest.main()
