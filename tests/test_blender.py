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
