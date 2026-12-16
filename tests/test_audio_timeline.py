"""Audio timeline (SPEC 12.1, 12.3): validation of the new fields, the unchanged single-file mix, loudness, sfx onset, ducking, pause_after, the report."""
import array
import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

from helpers import FIXTURES, cli, episode, make_click, make_clip, make_frames, make_tone, read_pcm, record_frames, rms_db, write_episode
from stickman_shorts import audio, config, soundtrack

HAVE_FF = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
ALIGN = [dict(w="Hello", s=0.4, e=0.8), dict(w="there,", s=0.9, e=1.3), dict(w="Bob.", s=1.4, e=1.8)]


def errs(**over):
    return config.validate(episode(**over))


class SoundValidationTests(unittest.TestCase):
    def has(self, e, text):
        self.assertTrue(any(text in x for x in e), (text, e))

    def test_accepted(self):
        self.assertEqual(errs(audio=dict(
            music=[dict(file="m.wav", at=0, until="line:2", offset=1.5, fade_in=0.5, fade_out=1, loop=True, gain=-18, duck=9), dict(file="n.wav", at="line:2+1s")],
            sfx=[dict(file="s.wav", at="line:1@word:2+0.1s", gain=-3, pan=-0.5, offset=0.1)],
            beds=[dict(file="b.wav", gain=-30, fade_in=1), dict(ambience="park", at=1, until=3), dict(ambience="street", segment="s2")]),
            segments=[dict(id="s1", at=0), dict(id="s2", at="line:2")],
            lines=[dict(who="ann", text="Hello there, Bob.", gain=-3, alignment=ALIGN, emphasis=["Bob"]), dict(who="bob", text="Hi.", display="Hi!", emphasis=["hi"])]), [])
        self.assertEqual(errs(audio=dict(music="m.wav")), [])  # the single-file form stays

    def test_music_cues(self):
        bad = lambda cue, text: self.has(errs(audio=dict(music=[cue])), text)
        bad(dict(file="m.wav"), "audio.music[0].at: required")
        bad(dict(at=0), "audio.music[0].file: must be a relative path")
        bad(dict(file="/abs/m.wav", at=0), "audio.music[0].file: must be a relative path")
        bad(dict(file="../m.wav", at=0), "audio.music[0].file")
        bad(dict(file="m.wav", at=0, speed=2), "audio.music[0].speed: unknown field")
        bad(dict(file="m.wav", at=0, loop="yes"), "audio.music[0].loop: must be true or false")
        bad(dict(file="m.wav", at=0, duck=-1), "audio.music[0].duck")
        bad(dict(file="m.wav", at=0, fade_in=-1), "audio.music[0].fade_in")
        bad(dict(file="m.wav", at=0, offset="x"), "audio.music[0].offset")
        bad(dict(file="m.wav", at="soon"), "audio.music[0].at: bad cue")
        bad(dict(file="m.wav", at=3, until=2), "audio.music[0].until: must be later than at")
        bad(dict(file="m.wav", at=-1), "audio.music[0].at: must be >= 0")
        self.has(errs(audio=dict(music=3)), "audio.music: must be null, one file name, or a list of cues")
        self.has(errs(audio=dict(music=["m.wav"])), "audio.music[0]: must be an object")

    def test_sfx_cues(self):
        bad = lambda cue, text: self.has(errs(audio=dict(sfx=[cue])), text)
        bad(dict(file="s.wav", at=1, pan=1.5), "audio.sfx[0].pan")
        bad(dict(file="s.wav", at=1, gain="loud"), "audio.sfx[0].gain")
        bad(dict(file="s.wav", at=1, loop=True), "audio.sfx[0].loop: unknown field")
        bad(dict(file="s.wav"), "audio.sfx[0].at: required")
        self.has(errs(audio=dict(sfx={})), "audio.sfx: must be a list")

    def test_beds(self):
        bad = lambda cue, text, **kw: self.has(errs(audio=dict(beds=[cue]), **kw), text)
        bad(dict(gain=-30), "audio.beds[0]: needs exactly one of file or ambience")
        bad(dict(file="b.wav", ambience="park"), "needs exactly one of file or ambience")
        bad(dict(ambience="none"), "audio.beds[0].ambience: must be one of park, street")
        bad(dict(ambience="park", segment="s9"), "audio.beds[0].segment: unknown segment 's9'")
        bad(dict(ambience="park", segment="s1", at=1), "audio.beds[0].segment: replaces at and until", segments=[dict(id="s1", at=0)])

    def test_line_fields(self):
        bad = lambda text, **ln: self.has(errs(lines=[dict(who="ann", text="Hello there, Bob.", **ln)]), text)
        bad("lines[0].gain: must be a number of dB", gain="x")
        bad("lines[0].gain", gain=99)
        bad("lines[0].alignment: must be a non-empty list", alignment=[])
        bad("lines[0].alignment[0]: must be an object with exactly w, s, e", alignment=[dict(w="a", s=0)])
        bad("lines[0].alignment[1].s: starts at 0.1, before the previous word", alignment=[dict(w="a", s=0.5, e=0.6), dict(w="b", s=0.1, e=0.2)])
        bad("lines[0].alignment[0].e: ends", alignment=[dict(w="a", s=0.5, e=0.2)])
        bad("lines[0].alignment[1].s", alignment=[dict(w="a", s=0.0, e=0.9), dict(w="b", s=0.5, e=1.0)])  # overlaps by more than the tolerance
        bad("lines[0].alignment[0].w", alignment=[dict(w="", s=0.0, e=0.1)])
        bad("lines[0].emphasis[0]: \"Zed\" is not a word of the caption text", emphasis=["Zed"])
        bad("lines[0].emphasis: must be a non-empty list", emphasis="Bob")
        self.assertEqual(errs(lines=[dict(who="ann", text="Hello there, Bob.", alignment=[dict(w="a", s=0.0, e=0.5), dict(w="b", s=0.52, e=1.0)])]), [])  # inside the tolerance

    def test_style_fields(self):
        self.assertEqual(config.validate(episode(style=dict(captions=dict(emphasis_color="#ff0000", emphasis_scale=120, break_before=["and"]),
                                                            audio=dict(duck_depth=6, duck_attack=0.05, duck_release=0.5, onset_threshold=None)))), [])
        self.has(config.validate(episode(style=dict(captions=dict(emphasis_color="red")))), "style.captions.emphasis_color")
        self.has(config.validate(episode(style=dict(captions=dict(emphasis_scale=500)))), "style.captions.emphasis_scale")
        self.has(config.validate(episode(style=dict(captions=dict(break_before="and")))), "style.captions.break_before")
        self.has(config.validate(episode(style=dict(audio=dict(duck_depth=-3)))), "style.audio.duck_depth")
        self.has(config.validate(episode(style=dict(audio=dict(onset_threshold=-5)))), "style.audio.onset_threshold")

    def test_missing_files_are_errors_with_the_path(self):
        with tempfile.TemporaryDirectory() as td:
            raw = episode(audio=dict(music=[dict(file="sound/m.wav", at=0)], sfx=[dict(file="s.wav", at=1)], beds=[dict(file="b.wav")]))
            root = write_episode(Path(td) / "ep", raw)
            with self.assertRaises(config.CliError) as cm:
                config.resolve(root)
            msg = str(cm.exception)
            self.assertIn("audio.music[0].file: sound/m.wav not found", msg)
            self.assertIn("audio.sfx[0].file: s.wav not found", msg)
            self.assertIn("audio.beds[0].file: b.wav not found", msg)
            r = cli("validate", root, "--json")
            self.assertEqual(r.returncode, 2)
            self.assertIn("audio.beds[0].file", [e["path"] for e in json.loads(r.stdout)["errors"]])
            (root / "sound").mkdir()
            for f in ("sound/m.wav", "s.wav", "b.wav"):
                make_tone(root / f, 1)
            self.assertEqual(cli("validate", root).returncode, 0)

    def test_caps_lists_the_new_fields(self):
        caps = json.loads(cli("caps", "--json").stdout)
        self.assertIn("line:3@word:5+0.2s", caps["cues"])
        self.assertEqual(caps["audio"]["music_cue_fields"], list(config.MUSIC_KEYS))
        self.assertEqual(caps["audio"]["sfx_fields"], list(config.SFX_KEYS))
        self.assertEqual(caps["audio"]["bed_ambience"], ["park", "street"])
        self.assertEqual(caps["captions"]["subtitles"], ["srt", "vtt"])
        self.assertTrue({"gain", "alignment", "emphasis"} <= set(caps["line_fields"]))
        for k in ("captions.emphasis_color", "captions.break_before", "audio.duck_depth", "audio.onset_threshold"):
            self.assertIn(k, caps["style"])


@unittest.skipUnless(HAVE_FF, "ffmpeg/ffprobe missing")
class LegacyMixTests(unittest.TestCase):
    """audio.music as one file, ambience and duck: the same filter graphs as before the audio timeline existed (fixture captured from the v4 commit).
    Only the graphs with music and duck on were regenerated: the sidechain compressor there was replaced by the gain envelope (SPEC 12.1), because
    its output differed on every run. Duck off, and no music, are the original strings."""

    def test_single_file_graphs_unchanged(self):
        want = json.loads((FIXTURES / "legacy_mix_graphs.json").read_text())
        with tempfile.TemporaryDirectory() as td:
            td = Path(td).resolve()
            root = write_episode(td / "ep", episode())
            (td / "ep" / "build").mkdir()
            (td / "ep" / "build" / "timeline.json").write_text(json.dumps(dict(fps=24, frames=168, lines=[dict(start=14, end=60), dict(start=70, end=120)])))
            make_tone(td / "music.wav", 1)
            for amb in ("park", "street", "none"):
                for music in (None, str(td / "music.wav")):
                    for duck in (True, False):
                        cfg = config.resolve(root, episode(audio=dict(ambience=amb, music=music, duck=duck)))
                        got = [[x.replace(str(td), "OUT") for x in part] for part in audio.mix_args(cfg, 7.0, base=1, measured=None)]
                        self.assertEqual(got, want[f"{amb}-{bool(music)}-{duck}"], (amb, music, duck))
                        self.assertFalse(soundtrack.in_use(cfg))


@unittest.skipUnless(HAVE_FF, "ffmpeg/ffprobe missing")
class DuckReproducibleTests(unittest.TestCase):
    def test_single_file_music_with_duck_is_bit_reproducible(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve() / "ep"
            (root / "audio").mkdir(parents=True)
            make_clip(root / "audio/01.wav", tone=1.5, freq=220)
            make_clip(root / "audio/02.wav", tone=1.5, freq=330)
            make_tone(Path(td) / "music.wav", 3)
            write_episode(root, episode(audio=dict(ambience="park", music=str(Path(td) / "music.wav"), duck=True)))
            cfg = config.resolve(root)
            tl = audio.prep(cfg)
            dur = tl["frames"] / tl["fps"]
            hashes = set()
            for _ in range(3):
                ains, chains = audio.mix_args(cfg, dur, 0, measured=audio.measure_loudness(cfg, dur))
                r = subprocess.run(["ffmpeg", "-v", "error", *ains, "-filter_complex", ";".join(chains), "-map", "[aout]", "-f", "s16le", "-"], capture_output=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                hashes.add(hashlib.sha256(r.stdout).hexdigest())
            self.assertEqual(len(hashes), 1)


class Fixture(unittest.TestCase):
    """an episode folder with two 1.5 s lines (ann, bob), a looping music file, a click and a bed file; `build(**audio)` -> (cfg, timeline)"""
    fps = 24

    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        cls.root = Path(cls.td.name).resolve() / "ep"
        (cls.root / "audio").mkdir(parents=True)
        make_clip(cls.root / "audio/01.wav", tone=1.5, freq=220)
        make_clip(cls.root / "audio/02.wav", tone=1.5, freq=330)
        make_tone(cls.root / "music.wav", 3, 110)
        make_tone(cls.root / "bed.wav", 2, 600, channels=1)
        make_click(cls.root / "click.wav")

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def build(self, style=None, lines=None, **aud):
        raw = episode(fps=self.fps, audio=dict(ambience="none", **aud), **({"style": style} if style else {}))
        if lines:
            raw["lines"] = lines
        write_episode(self.root, raw)
        cfg = config.resolve(self.root)
        return cfg, audio.prep(cfg)

    def mix(self, cfg, tl):
        dur = tl["frames"] / tl["fps"]
        wav = cfg["paths"]["build"] / "t_mix.wav"
        soundtrack.render_mix(cfg, dur, audio.measure_loudness(cfg, dur), wav)
        return wav, dur

    def stem(self, cfg, tl, index):
        """the samples [left, right] of stem number `index` of the mix (0 = dialogue, 1.. = the rest in graph order), before loudnorm"""
        ins, chains, stems = audio.stems_args(cfg, tl["frames"] / tl["fps"], 0)
        chains = chains + [f"{s}anullsink" for i, s in enumerate(stems) if i != index]
        r = subprocess.run(["ffmpeg", "-v", "error", *ins, "-filter_complex", ";".join(chains), "-map", stems[index], "-ac", "2", "-ar", "48000", "-f", "f32le", "-"],
                           capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        a = array.array("f")
        a.frombytes(r.stdout)
        return [a[0::2], a[1::2]]


@unittest.skipUnless(HAVE_FF, "ffmpeg/ffprobe missing")
class TimelineMixTests(Fixture):
    def test_fixture_mix_hits_the_loudness_target_and_ceiling(self):
        for lufs, tp in ((-14, -1.0), (-18, -2.0)):
            cfg, tl = self.build(style=dict(audio=dict(true_peak=tp)), lufs=lufs,
                                 music=[dict(file="music.wav", at=0, loop=True, fade_in=0.5, fade_out=1, gain=-16, duck=10)],
                                 sfx=[dict(file="click.wav", at="line:2+2s", pan=-0.3, gain=-3)], beds=[dict(file="bed.wav", gain=-30), dict(ambience="park", at=1, gain=-34)])
            wav, dur = self.mix(cfg, tl)
            i, peak, _ = soundtrack.measure_file(wav)
            self.assertAlmostEqual(i, lufs, delta=0.5)
            self.assertLessEqual(peak, tp + 0.05)
            self.assertAlmostEqual(dur, tl["frames"] / tl["fps"])

    def test_a_loud_effect_stays_under_the_ceiling_and_the_mix_on_target(self):
        cfg, tl = self.build(sfx=[dict(file="click.wav", at=f"line:2+{t}s", gain=12) for t in (0.5, 1, 1.5)])
        dur = tl["frames"] / tl["fps"]
        m = audio.measure_loudness(cfg, dur)
        self.assertGreater(m["makeup_db"], 0.1)  # the limiter works here, and what it takes off is given back
        i, peak, _ = soundtrack.measure_file(self.mix(cfg, tl)[0])
        self.assertAlmostEqual(i, -14, delta=0.5)
        self.assertLessEqual(peak, -0.95)

    def test_sfx_onset_lands_on_the_cue_frame(self):
        cfg, tl = self.build(sfx=[dict(file="click.wav", at=4.4, gain=-6)])  # the click file has 0.1 s of silence before the tone
        cue = config.parse_cue(4.4, tl["lines"], tl["fps"])
        wav, _ = self.mix(cfg, tl)
        left = read_pcm(wav)[0]
        onset = next(i for i in range(int(4.0 * 48000), len(left)) if abs(left[i]) > 0.01) / 48000
        self.assertLessEqual(abs(onset * tl["fps"] - cue), 1, (onset * tl["fps"], cue))
        # and every other onset path: a line cue with an offset into the file, a stereo file, the offset field
        cfg, tl = self.build(sfx=[dict(file="click.wav", at="line:2+2.3s", offset=0.05)])
        cue = config.parse_cue("line:2+2.3s", tl["lines"], tl["fps"])
        wav, _ = self.mix(cfg, tl)
        left = read_pcm(wav)[0]
        onset = next(i for i in range(int(tl["lines"][1]["end"] / tl["fps"] * 48000) + 4800, len(left)) if abs(left[i]) > 0.01) / 48000
        self.assertLessEqual(abs(onset * tl["fps"] - cue), 1)

    def test_sfx_pan(self):
        for pan, loud, quiet in ((-1, 0, 1), (1, 1, 0)):
            cfg, tl = self.build(sfx=[dict(file="click.wav", at=4.0, pan=pan)])
            s = self.stem(cfg, tl, 1)
            self.assertGreater(max(map(abs, s[loud])), 0.1)
            self.assertLess(max(map(abs, s[quiet])), 1e-6)
        cfg, tl = self.build(sfx=[dict(file="click.wav", at=4.0, pan=0)])
        s = self.stem(cfg, tl, 1)
        self.assertAlmostEqual(max(map(abs, s[0])), max(map(abs, s[1])), delta=1e-4)  # centre: both channels, 0 dB each

    def test_a_cue_ending_early_does_not_change_the_other_stems(self):
        cfg, tl = self.build(music=[dict(file="music.wav", at=0, loop=True, duck=0, gain=-20)], sfx=[dict(file="click.wav", at=4.0)])
        wav, _ = self.mix(cfg, tl)
        l = read_pcm(wav)[0]
        self.assertAlmostEqual(rms_db(l, 0.1, 0.5), rms_db(l, 4.5, 5.0), delta=0.3)  # amix must not rescale the music once the click has ended

    def test_duck_depth_lowers_music_under_a_line_only(self):
        levels = {}
        for depth in (0, 12):
            cfg, tl = self.build(music=[dict(file="music.wav", at=0, loop=True, gain=-12, duck=depth)])
            levels[depth] = self.stem(cfg, tl, 1)[0]
        a, b = tl["lines"][0], tl["lines"][1]
        under = (a["start"] / self.fps + 0.15, a["end"] / self.fps - 0.15)
        outside = (0.05, a["start"] / self.fps - 0.1)  # before the first line
        after = (b["end"] / self.fps + 0.5, tl["frames"] / self.fps - 0.05)  # after the release
        for d in (0, 12):
            self.assertAlmostEqual(rms_db(levels[d], *outside), rms_db(levels[0], *outside), delta=0.1)
            self.assertAlmostEqual(rms_db(levels[d], *after), rms_db(levels[0], *outside), delta=0.1)
        self.assertAlmostEqual(rms_db(levels[0], *under) - rms_db(levels[12], *under), 12, delta=0.3)
        self.assertAlmostEqual(rms_db(levels[0], b["start"] / self.fps + 0.15, b["end"] / self.fps - 0.15) - rms_db(levels[12], b["start"] / self.fps + 0.15, b["end"] / self.fps - 0.15), 12, delta=0.3)
        # the gap between the lines is shorter than the release: the music has not fully come back
        gap = (a["end"] / self.fps + 0.05, b["start"] / self.fps - 0.05)
        self.assertLess(rms_db(levels[12], *gap) - rms_db(levels[0], *gap), -1.5)
        # style.audio.duck_depth is the default depth of a cue without duck, and audio.duck false turns it off
        cfg, tl = self.build(style=dict(audio=dict(duck_depth=6)), music=[dict(file="music.wav", at=0, loop=True, gain=-12)])
        s = self.stem(cfg, tl, 1)[0]
        self.assertAlmostEqual(rms_db(levels[0], *under) - rms_db(s, *under), 6, delta=0.3)
        cfg, tl = self.build(duck=False, music=[dict(file="music.wav", at=0, loop=True, gain=-12)])
        self.assertAlmostEqual(rms_db(self.stem(cfg, tl, 1)[0], *under), rms_db(levels[0], *under), delta=0.1)

    def test_music_cue_offset_fades_until_and_loop(self):
        two = self.root / "two.wav"  # 1 s of 300 Hz, then 1 s of 900 Hz
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=f=300:d=1:sample_rate=44100", "-f", "lavfi", "-i", "sine=f=900:d=1:sample_rate=44100",
                        "-filter_complex", "[0:a][1:a]concat=n=2:v=0:a=1,volume=7", str(two)], check=True)
        cfg, tl = self.build(music=[dict(file="two.wav", at=1, until=4, offset=1, loop=True, fade_in=0.5, fade_out=0.5, gain=0, duck=0)])
        s = self.stem(cfg, tl, 1)[0]
        hz = lambda t: sum(1 for x, y in zip(s[int(t * 48000):int((t + 0.1) * 48000)], s[int(t * 48000) + 1:]) if x < 0 <= y) * 10
        self.assertLess(max(map(abs, s[:int(0.98 * 48000)])), 1e-6)  # silent before at
        self.assertAlmostEqual(hz(1.8), 900, delta=40)  # the loop starts at offset: only the 900 Hz half repeats
        self.assertAlmostEqual(hz(3.2), 900, delta=40)  # after one pass of the file part
        self.assertLess(max(map(abs, s[int(4.02 * 48000):])), 1e-6)  # silent after until
        self.assertLess(max(map(abs, s[int(1.0 * 48000):int(1.05 * 48000)])), 0.2)  # fade in
        self.assertGreater(max(map(abs, s[int(2.4 * 48000):int(2.6 * 48000)])), 0.85)
        self.assertLess(max(map(abs, s[int(3.95 * 48000):int(4.0 * 48000)])), 0.2)  # fade out
        # without loop the cue ends where the file does
        cfg, tl = self.build(music=[dict(file="two.wav", at=1, offset=1, gain=0, duck=0)])
        s = self.stem(cfg, tl, 1)[0]
        self.assertGreater(max(map(abs, s[int(1.5 * 48000):int(1.9 * 48000)])), 0.85)
        self.assertLess(max(map(abs, s[int(2.05 * 48000):])), 1e-6)

    def test_bed_loops_to_length_between_its_cues(self):
        cfg, tl = self.build(beds=[dict(file="bed.wav", at=1, until=4.5, gain=-6, fade_in=0.2)], music=None)  # bed.wav is 2 s: it must loop
        s = self.stem(cfg, tl, 1)[0]
        self.assertLess(max(map(abs, s[:int(0.99 * 48000)])), 1e-6)
        self.assertGreater(rms_db(s, 3.0, 4.4), rms_db(s, 0.2, 0.9) + 60)  # looped past its own 2 s
        self.assertLess(max(map(abs, s[int(4.52 * 48000):])), 1e-6)
        cfg, tl = self.build(beds=[dict(ambience="street", at=1, until=3, gain=-20)])
        s = self.stem(cfg, tl, 1)[0]
        self.assertGreater(rms_db(s, 1.5, 2.5), -60)
        self.assertLess(max(map(abs, s[int(3.05 * 48000):])), 1e-6)

    def test_bed_by_segment(self):
        raw = episode(fps=24, audio=dict(ambience="none", beds=[dict(ambience="street", segment="b", gain=-20)]),
                      segments=[dict(id="a", at=0), dict(id="b", at="line:2")])
        write_episode(self.root, raw)
        cfg = config.resolve(self.root)
        tl = audio.prep(cfg)
        e = soundtrack.resolve_cues(cfg, tl, tl["frames"] / 24)["beds"][0]
        self.assertEqual(e["start_frame"], tl["lines"][1]["start"] - round(0.12 * 24))
        self.assertEqual(e["end_frame"], tl["frames"])

    def test_cue_errors_name_the_field(self):
        for aud, text in ((dict(sfx=[dict(file="click.wav", at=60)]), "audio.sfx[0].at: starts at 60.00 s, after the end of the video"),
                          (dict(music=[dict(file="music.wav", at=0, offset=9)]), "audio.music[0].offset: 9 s is past the end of music.wav"),
                          (dict(music=[dict(file="music.wav", at=0, until=1, fade_in=0.8, fade_out=0.8)]), "fade_in + fade_out"),
                          (dict(music=[dict(file="music.wav", at="line:1", until="line:1")]), "audio.music[0].until: ends at")):
            cfg, tl = self.build(**aud)
            with self.assertRaises(config.CliError) as cm:
                soundtrack.resolve_cues(cfg, tl, tl["frames"] / 24)
            self.assertIn(text, str(cm.exception))

    def test_pause_after_and_gain(self):
        _, base = self.build()
        cfg, tl = self.build(lines=[dict(who="ann", text="Hello there, Bob.", pause_after=1.35, gain=-6), dict(who="bob", text="Hi Ann, how are you today?")])
        self.assertAlmostEqual(tl["lines"][1]["start"] - base["lines"][1]["start"], self.fps * 1.0, delta=1)  # 1.35 s instead of the 0.35 s gap
        self.assertEqual(tl["frames"] - base["frames"], tl["lines"][1]["start"] - base["lines"][1]["start"])
        self.assertEqual(tl["lines"][0]["start"], base["lines"][0]["start"])
        with wave.open(str(cfg["paths"]["wav"])) as w:
            pcm = array.array("h")
            pcm.frombytes(w.readframes(w.getnframes()))
        first, second = pcm[:tl["lines"][0]["end"] * 1000], pcm[tl["lines"][1]["start"] * 1000:]
        self.assertAlmostEqual(max(first) / max(second), 0.5, delta=0.03)  # -6 dB on line 1 only (both clips are sines of the same level)


@unittest.skipUnless(HAVE_FF, "ffmpeg/ffprobe missing")
class Fps30(TimelineMixTests):
    fps = 30


@unittest.skipUnless(HAVE_FF, "ffmpeg/ffprobe missing")
class ReportTests(Fixture):
    def mux(self, **aud):
        cfg, tl = self.build(**aud)
        shutil.rmtree(cfg["paths"]["build"] / "frames", ignore_errors=True)
        for c in ("plan",):
            self.assertEqual(cli(c, self.root).returncode, 0)
        make_frames(cfg["paths"]["build"] / "frames", tl["frames"])
        record_frames(self.root)
        r = cli("mux", self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads((cfg["paths"]["build"] / "audio_report.json").read_text()), tl

    def test_report_fields_and_values(self):
        rep, tl = self.mux(music=[dict(file="music.wav", at=0, loop=True, gain=-14, duck=10)], sfx=[dict(file="click.wav", at=4.0)],
                           beds=[dict(file="bed.wav", at=1, until=3, gain=-30)])
        self.assertEqual(set(rep), {"fps", "duration_s", "mix", "cues", "lines"})
        self.assertAlmostEqual(rep["duration_s"], tl["frames"] / 24, places=2)
        self.assertAlmostEqual(rep["mix"]["integrated_lufs"], -14, delta=0.5)
        self.assertLessEqual(rep["mix"]["true_peak_dbtp"], -0.9)
        cues = {c["source"]: c for c in rep["cues"]}
        self.assertEqual(set(cues), {"audio.music[0]", "audio.sfx[0]", "audio.beds[0]"})
        self.assertEqual((cues["audio.sfx[0]"]["start_s"], cues["audio.sfx[0]"]["start_frame"]), (4.0, 96))
        self.assertEqual((cues["audio.beds[0]"]["start_frame"], cues["audio.beds[0]"]["end_frame"]), (24, 72))
        self.assertEqual(cues["audio.music[0]"]["end_frame"], tl["frames"])
        self.assertEqual(cues["audio.beds[0]"]["file"], "bed.wav")
        self.assertEqual([ln["index"] for ln in rep["lines"]], [1, 2])
        for ln, t in zip(rep["lines"], tl["lines"]):
            self.assertEqual((ln["id"], ln["who"]), (f"L{ln['index']:02d}", t["who"]))
            self.assertAlmostEqual(ln["start_s"], t["start"] / 24, places=2)
            self.assertAlmostEqual(ln["masking_db"], ln["dialogue_db"] - ln["others_db"], places=1)
            self.assertTrue(5 < ln["masking_db"] < 40, ln)
        self.assertGreater(rep["lines"][0]["others_db"], -60)
        man = json.loads((self.root / "build/render_manifest.json").read_text())["inputs"]
        sha = lambda f: hashlib.sha256((self.root / f).read_bytes()).hexdigest()
        self.assertEqual(man["music"], [dict(file="music.wav", sha256=sha("music.wav"))])
        self.assertEqual(man["sfx"], [dict(file="click.wav", sha256=sha("click.wav"))])
        self.assertEqual(man["beds"], [dict(file="bed.wav", sha256=sha("bed.wav"))])

    def test_report_without_timeline_fields(self):
        rep, tl = self.mux()  # dialogue only: nothing else to mask it, digital silence in the tail
        self.assertTrue(all(ln["others_db"] is None and ln["masking_db"] is None for ln in rep["lines"]))
        self.assertEqual(rep["cues"], [])
        self.assertAlmostEqual(rep["mix"]["longest_digital_silence"]["seconds"], 1.2, delta=0.15)
        self.assertAlmostEqual(rep["mix"]["integrated_lufs"], -14, delta=0.5)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAVE_FF, "ffmpeg/ffprobe missing")
class EarlyCueErrorTests(Fixture):
    """cue errors surface at the earliest command that can know them, never after the render"""
    CASES = ((dict(sfx=[dict(file="click.wav", at=60)]), "audio.sfx[0].at: starts at 60.00 s, after the end of the video", True),
             (dict(music=[dict(file="music.wav", at=0, offset=9)]), "audio.music[0].offset: 9 s is past the end of music.wav", False),
             (dict(music=[dict(file="music.wav", at=0, until=1, fade_in=0.8, fade_out=0.8)]), "fade_in + fade_out", True),
             (dict(music=[dict(file="music.wav", at="line:1", until="line:1")]), "audio.music[0].until: ends at", True))

    def test_validate_prep_and_plan_report_them(self):
        for aud, text, needs_timeline in self.CASES:
            cfg, tl = self.build(**aud)  # prep wrote a timeline newer than the episode: validate knows the durations
            r = cli("validate", self.root)
            self.assertEqual(r.returncode, 2, (text, r.stdout))
            self.assertIn(text.split(":")[0], r.stdout, text)
            for c in ("prep", "plan"):
                r = cli(c, self.root)
                self.assertNotEqual(r.returncode, 0, (c, text))
                self.assertIn(text, r.stdout + r.stderr, (c, text))
            cfg["paths"]["timeline"].unlink()  # before any prep: only what needs no audio duration is known
            r = cli("validate", self.root)
            self.assertEqual(r.returncode, 0 if needs_timeline else 2, (text, r.stdout))

    def test_valid_cues_pass_everywhere(self):
        self.build(music=[dict(file="music.wav", at=0, loop=True, fade_in=0.5, fade_out=0.5)], sfx=[dict(file="click.wav", at="line:2")])
        self.assertEqual(cli("validate", self.root).returncode, 0)
        self.assertEqual(cli("prep", self.root).returncode, 0)


class SoundWarningTests(unittest.TestCase):
    def test_alignment_and_text_word_counts(self):
        al = [dict(w="Hello", s=0.0, e=0.3), dict(w="there", s=0.3, e=0.6)]
        raw = episode(lines=[dict(who="ann", text="Hello there, Bob.", alignment=al), dict(who="bob", text="Hello there.", alignment=al)])
        w = config.sound_warnings(raw)
        self.assertEqual(len(w), 1)
        self.assertIn("lines[0].alignment: 2 aligned words but the spoken text has 3", w[0])

    def test_thumb_word_cue_needs_an_alignment(self):
        raw = episode(style=dict(thumb=dict(at="line:1@word:1")))
        self.assertTrue(any(e.startswith("style.thumb.at") and "line 1 has no alignment" in e for e in config.validate(raw)))
        raw["lines"][0]["alignment"] = [dict(w="Hello", s=0.0, e=0.3)]
        self.assertEqual([e for e in config.validate(raw) if "thumb" in e], [])


class FileResolveTests(unittest.TestCase):
    def test_symlink_out_of_the_episode_folder_is_an_error(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td).resolve()
            make_tone(td / "outside.wav", 1)
            root = td / "ep"
            root.mkdir()
            (root / "link.wav").symlink_to(td / "outside.wav")
            (root / "ok.wav").write_bytes((td / "outside.wav").read_bytes())
            self.assertEqual(config.sound_file_errors(episode(audio=dict(music="link.wav")), root), [])  # the single-file form keeps its old rules
            for aud, text in ((dict(sfx=[dict(file="link.wav", at=0)]), "audio.sfx[0].file: link.wav resolves outside the episode folder"),):
                raw = episode(audio=aud)
                self.assertEqual(config.validate(raw), [])
                self.assertIn(text, "\n".join(config.sound_file_errors(raw, root)))
            self.assertEqual(config.sound_file_errors(episode(audio=dict(sfx=[dict(file="ok.wav", at=0)], music="ok.wav")), root), [])
            self.assertEqual(config.sound_file_errors(episode(audio=dict(music=str(td / "outside.wav"))), root), [])  # absolute legacy paths stay allowed


@unittest.skipUnless(HAVE_FF, "ffmpeg/ffprobe missing")
class ReportFailureTests(Fixture):
    def test_failing_report_is_a_warning_and_the_video_stays(self):
        from unittest import mock
        from stickman_shorts import media
        cfg, tl = self.build()
        make_frames(cfg["paths"]["build"] / "frames", tl["frames"])
        self.assertEqual(cli("plan", self.root).returncode, 0)
        record_frames(self.root)
        cfg = config.resolve(self.root)
        with mock.patch.object(soundtrack, "report", side_effect=config.CliError("boom")):
            mp4 = media.mux(cfg, tl)
        self.assertTrue(Path(mp4).stat().st_size > 0)
        self.assertFalse(list(cfg["paths"]["build"].glob("audio_report.json.tmp")))
