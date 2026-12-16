"""Dev tool, not part of the default suite (needs Blender): resolves the camera fixture (`tests/fixtures/camera`: every move type, handheld, roll,
six framed shots) and asserts what SPEC 11.9 promises, from `resolved.json`: each move's start/end camera differs as documented, a follow keeps the
subject's head where it is, a move never changes frame 1 of its shot, and every `frame` shot meets its share, headroom and x targets within 5 %.
Exits 1 listing every failed check.

    python3 tests/camera_check.py --work DIR
"""
import argparse
import copy
import json
import math
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from helpers import make_clip  # noqa: E402

FIXTURE = HERE / "fixtures" / "camera" / "episode.json"
STICKMAN = HERE.parent / "bin" / "stickman"
FAILS = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        FAILS.append(what)


def resolve(work, name, raw):
    root = work / name
    (root / "audio").mkdir(parents=True, exist_ok=True)
    (root / "episode.json").write_text(json.dumps(raw), encoding="utf-8")
    for i in range(1, len(raw["lines"]) + 1):
        if not (root / "audio" / f"{i:02d}.wav").exists():
            make_clip(root / "audio" / f"{i:02d}.wav", tone=2.0, lead=0.3, tail=0.3, freq=200 + 20 * i)
    r = subprocess.run([sys.executable, str(STICKMAN), "resolve", str(root)], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"resolve failed:\n{r.stdout}\n{r.stderr}")
    return {s["id"]: s for s in json.loads((root / "build" / "resolved.json").read_text())["shots"]}, json.loads((root / "build" / "scene.json").read_text())


def cam(s, which):
    return s["poses"][which]["camera"]


def dist(a, b):
    return math.dist(a, b)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    work = Path(ap.parse_args().work)
    raw = json.loads(FIXTURE.read_text())
    shots, scene = resolve(work, "cam", raw)
    by_move = {s["move"]: s for s in shots.values() if s["move"]}
    assert set(by_move) == {"push", "pull", "pan", "tilt", "orbit", "dolly", "follow"}, set(by_move)
    near = lambda a, b, rel=0.01: abs(a - b) <= rel * abs(b)

    s = by_move["push"]
    d0, d1 = (dist(cam(s, k)["location"], cam(s, k)["aim"]) for k in ("start", "end"))
    check(near(d0 - d1, 1.5), f"push: camera {d0 - d1:.3f} m closer to the aim (asked 1.5)")
    s = by_move["pull"]
    d0, d1 = (dist(cam(s, k)["location"], cam(s, k)["aim"]) for k in ("start", "end"))
    check(near(d1 - d0, 1.0), f"pull: camera {d1 - d0:.3f} m further (asked 1.0)")
    s = by_move["pan"]
    yaw = abs(cam(s, "end")["rotation_deg"][2] - cam(s, "start")["rotation_deg"][2])
    check(near(yaw, 12), f"pan: yaw changed {yaw:.3f} deg (asked 12)")
    check(dist(cam(s, "start")["location"], cam(s, "end")["location"]) < 1e-3, "pan: the camera does not travel")
    s = by_move["tilt"]
    pitch = cam(s, "end")["rotation_deg"][0] - cam(s, "start")["rotation_deg"][0]
    check(near(pitch, 5), f"tilt: pitch changed {pitch:.3f} deg (asked 5)")
    s = by_move["orbit"]
    ax, ay = (scene["cast"][0]["x"], 0.0)  # ann stands at her home mark for the whole shot
    az = lambda k: math.degrees(math.atan2(cam(s, k)["location"][1] - ay, cam(s, k)["location"][0] - ax))
    check(near(abs(az("end") - az("start")), 40), f"orbit: camera moved {abs(az('end') - az('start')):.3f} deg around ann (asked 40)")
    check(near(dist(cam(s, "start")["location"][:2], (ax, ay)), dist(cam(s, "end")["location"][:2], (ax, ay))), "orbit: distance to ann kept")
    s = by_move["dolly"]
    check(near(dist(cam(s, "start")["location"], cam(s, "end")["location"]), 0.8), "dolly: the camera travelled 0.8 m")
    s = by_move["follow"]
    hb = [r["cast"]["ann"]["head_box"] for r in s["samples"]]
    cx, cy = [(b[0] + b[2]) / 2 for b in hb], [(b[1] + b[3]) / 2 for b in hb]
    check(max(cx) - min(cx) <= 0.02 and max(cy) - min(cy) <= 0.02, f"follow: ann's head stays within {max(max(cx) - min(cx), max(cy) - min(cy)):.4f} of the frame (<= 0.02) over {len(hb)} samples")
    check(dist(cam(s, "start")["location"], cam(s, "end")["location"]) > 2.0, "follow: the camera travelled with her")
    hh = next(x for x in shots.values() if x["handheld"])
    check(abs(hh["composition"]["horizon_deg"]) < 0.5, "handheld: horizon within 0.5 deg")

    # a move never changes frame 1 (follow excepted: it is the framing at the middle frame)
    plain = copy.deepcopy(raw)
    for sh in plain["shots"]:
        sh.pop("move", None)
    base, _ = resolve(work, "plain", plain)
    for sid, s in shots.items():
        if s["move"] and s["move"] != "follow":
            a, b = cam(s, "start"), cam(base[sid], "start")
            check(dist(a["location"], b["location"]) < 2e-3 and max(abs(p - q) for p, q in zip(a["rotation_deg"], b["rotation_deg"])) < 0.05, f"{sid} {s['move']}: frame 1 equals the static framing")

    for sid, s in shots.items():
        fr = s["framing"]
        if fr and "measured" in fr and "targets" in fr:
            t, m, e, mg = fr["targets"], fr["measured"], fr["effective"], fr["margin"]
            check(fr["solved"], f"{sid}: solved")
            check(abs(m["share"] - t["share"]) <= 0.05 * t["share"], f"{sid}: share target {t['share']} measured {m['share']}")
            check(abs(m["headroom"] - t["headroom"]) <= 0.05 * t["headroom"], f"{sid}: headroom target {t['headroom']} measured {m['headroom']}")
            check(abs(m["x"] - e["x"]) <= 0.05 * e["x"], f"{sid}: x asked {t['x']}, effective {e['x']}, measured {m['x']}")
            x0, y0, x1, _ = m["box"]
            check(x0 >= mg - 1e-3 and x1 <= 1 - mg + 1e-3 and y0 >= mg - 1e-3, f"{sid}: framed region {m['box']} inside the frame with margin {mg}")
            check(bool(fr["relaxed"]) == bool(e["changed"]), f"{sid}: relaxations recorded ({fr['relaxed']})")
    # the speaker's face box agrees with the engine's own head_box (when uncut), and face_in_frame is false when the head crosses a frame edge
    seen = [0, 0]
    for sid, s in shots.items():
        sp = s["speaker"]
        if not sp or not sp["face_box"] or s["move"] or s["handheld"]:
            continue
        mid = s["poses"]["middle"]["frame"]
        hb = min(s["samples"], key=lambda r: abs(r["frame"] - mid))["cast"][sp["id"]]["head_box"]
        if hb is None:
            continue
        cut = hb[0] < 0 or hb[1] < 0 or hb[2] > 1 or hb[3] > 1
        fw = sp["face_box"][2] - sp["face_box"][0]
        if cut:
            seen[1] += 1
            check(not sp["face_in_frame"], f"{sid}: head box {hb} crosses the frame, face_in_frame is {sp['face_in_frame']}")
        else:
            seen[0] += 1
            check(abs(fw - (hb[2] - hb[0])) <= 0.15 * (hb[2] - hb[0]), f"{sid}: {sp['id']} face box width {fw:.4f} vs head_box width {hb[2] - hb[0]:.4f}")
    check(seen[0] >= 3 and seen[1] >= 1, f"speaker checks ran on {seen[0]} uncut and {seen[1]} cut heads")
    n = sum(1 for s in shots.values() if (s["framing"] or {}).get("targets") and (s["framing"] or {}).get("measured"))
    check(n == 6, f"six framed shots measured ({n})")
    print(f"\n{len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
