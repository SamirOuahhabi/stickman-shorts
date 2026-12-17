import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import FIXTURES, REPO

ENGINE = REPO / "blender" / "engine.py"
OK = shutil.which("blender") and shutil.which("ffmpeg")


def prepare(td, fixture="scene_min.json"):
    sc = json.loads((FIXTURES / fixture).read_text())
    td = Path(td)
    sc["render"].update(frames_dir=str(td / "frames"), stills_dir=str(td / "stills"), blend=str(td / "scene.blend"))
    p = td / "scene.json"
    p.write_text(json.dumps(sc))
    return p, sc


def run_engine(scene, *mode):
    r = subprocess.run(["blender", "-b", "--factory-startup", "-P", str(ENGINE), "--", str(scene), *mode],
                       capture_output=True, text=True, timeout=300)
    return r


def pixel_variance(png):
    """Mean luma standard deviation via ffmpeg signalstats-free route: use astats-free `signalstats` YMAX-YMIN spread."""
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(png), "-vf", "signalstats,metadata=print:file=-", "-f", "null", "-"],
                       capture_output=True, text=True)
    m = {k: float(v) for k, v in re.findall(r"lavfi\.signalstats\.(YMIN|YMAX)=([\d.]+)", r.stdout)}
    return m["YMAX"] - m["YMIN"]


@unittest.skipUnless(OK, "blender/ffmpeg not on PATH")
class BlenderSmoke(unittest.TestCase):
    def test_stills_one_per_shot_nonblank(self):
        with tempfile.TemporaryDirectory() as td:
            scene, sc = prepare(td)
            r = run_engine(scene, "stills")
            self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
            for s in sc["shots"]:
                png = Path(td) / "stills" / f"{s['id']}.png"
                self.assertTrue(png.exists(), s["id"])
                self.assertGreater(png.stat().st_size, 20_000, s["id"])
                self.assertGreater(pixel_variance(png), 40, f"{s['id']} looks blank")
            self.assertEqual(len(list((Path(td) / "stills").glob("*.png"))), len(sc["shots"]))
            self.assertTrue((Path(td) / "scene.blend").exists())

    def test_optional_looks_build_in_both_designs(self):
        look = dict(top="shirt", top_color="#262a33", undershirt="#d8402f", pattern="splash", pattern_colors=["#8f5bd6", "#f2d22e"], hair="spiky", hair_color="#3a2a22", beard="short", skin_color="#f0bd95", headphones="#4aa3df")
        worn = dict(look, beard="strap", headphones_on="ears")
        for design, beard, look in (("classic", False, look), ("bean", True, look), ("classic", False, worn), ("bean", True, worn)):
            with tempfile.TemporaryDirectory() as td:
                scene, sc = prepare(td)
                sc["cast"][0]["look"] = look
                sc["style"] = dict(character=dict(design=design))
                sc["render"]["samples"] = 1
                scene.write_text(json.dumps(sc))
                r = run_engine(scene, "resolve", str(Path(td) / "r.json"))
                self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
                self.assertNotIn("WARN: " + sc["cast"][0]["id"], r.stdout)
                names = subprocess.run(["blender", "-b", str(Path(td) / "scene.blend"), "--python-expr", "import bpy; print('NAMES', [o.name for o in bpy.data.objects])"],
                                       capture_output=True, text=True, timeout=300).stdout
                cid = sc["cast"][0]["id"]
                for part in ("spikes", "shirt", "placket", "lapel", "cupshell", "phoneband"):
                    self.assertIn(f"{cid}_{part}", names, design)
                self.assertEqual(f"{cid}_beard" in names, beard, design)
                self.assertEqual(f"{cid}_earcup" in names, "headphones_on" in look, design)  # worn, not round the neck

    def test_render_range_writes_exact_frames(self):
        with tempfile.TemporaryDirectory() as td:
            scene, sc = prepare(td)
            sc["render"]["samples"] = 1
            scene.write_text(json.dumps(sc))
            r = run_engine(scene, "render", "0-3")
            self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
            names = sorted(p.name for p in (Path(td) / "frames").glob("*.png"))
            self.assertEqual(names, [f"f_{i:04d}.png" for i in range(4)])

    def test_bad_scene_fails_nonzero(self):
        with tempfile.TemporaryDirectory() as td:
            r = run_engine(Path(td) / "nope.json", "stills")
            self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
