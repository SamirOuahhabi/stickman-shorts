# stickman-shorts: technical spec

A dialogue short pipeline: per-line ElevenLabs voice clips → a 3D toon stickman scene rendered by Blender EEVEE → graded MP4 with burned captions, ambience and optional music. Everything is driven by one `episode.json` per episode.

Hard constraints:
- **Python 3.10+, stdlib only.** No numpy, no pip installs. Blender's bundled Python runs `blender/engine.py` (also no numpy).
- **External tools:** `blender` (4.2+, tested on 5.0.1), `ffmpeg` and `ffprobe` with libass.
- Linux and macOS first. Use `pathlib` everywhere and never shell out through a shell string (use `subprocess.run([...])`).
- Deterministic: the same episode and seed give the same frames.

## 1. Layout

```
SKILL.md                 Claude workflow (written separately, not by the code units)
README.md                human quickstart
SPEC.md                  this file
bin/stickman             executable entry: `#!/usr/bin/env python3`, adds repo root to sys.path, calls stickman_shorts.cli.main()
stickman_shorts/
  __init__.py            __version__ = "0.1.0"
  cli.py                 argparse subcommands (section 4)
  config.py              load episode.json, merge presets + defaults, validate, resolve paths
  audio.py               decode/trim/concat clips, envelopes, timeline, ambience + final mix
  captions.py            ASS caption + title generation
  shots.py               automatic shot planner (pure functions, no I/O)
  plan.py                builds build/scene.json from config + timeline + shots + beats
  media.py               ffmpeg helpers: contact sheet, motion strip, mux/grade, thumbnail
blender/engine.py        runs inside Blender: builds + animates the scene from scene.json, renders
presets/characters.json  outfit library
presets/worlds.json      set palettes and time-of-day lighting
presets/styles.json      caption styles and grades
examples/purse-debate/   the reference episode (episode.json, script.md); audio not committed
tests/                   unittest suites (stdlib), fixtures generated with ffmpeg
docs/                    CONFIG.md, LESSONS.md, ELEVENLABS.md
```

An episode folder (anywhere on disk):
```
<episode>/episode.json
<episode>/audio/01.mp3 …        one clip per line (see `fetch`)
<episode>/audio/manifest.json   {"01": {"sha": "<sha1 of line text+voice_id>", "src": "<url or path>"}}
<episode>/build/…               everything generated (timeline.json, dialogue.wav, scene.json, captions.ass, frames/, stills/, sheet.png)
<episode>/out/<slug>.mp4        deliverables (+ <slug>_thumb.png)
```

## 2. episode.json (user-facing; every field except `title`, `cast`, `lines` is optional)

```json
{
  "title": "Who Holds the Purse?",
  "slug": "purse-debate",
  "format": "vertical",
  "fps": 24,
  "seed": 3,
  "world": { "preset": "suburb", "time": "afternoon",
             "landmarks": { "left":  { "kind": "hospital", "label": "H" },
                            "right": { "kind": "civic", "label": "STATE" } } },
  "cast": {
    "ellie": { "name": "Ellie", "preset": "red-coat-bun", "look": { "scarf": "#f3d7c4" },
               "voice": { "voice_id": "k3aBLZ4CYlclaAsNbEhg", "label": "Lucy (British, young)", "model": "eleven_v4" } },
    "jake":  { "name": "Jake", "preset": "olive-bomber-cap",
               "voice": { "voice_id": "bIHbv24MWmeRgasZH58o", "label": "Will (American, young)", "model": "eleven_v4" } }
  },
  "lines": [
    { "who": "ellie", "text": "[exasperated] Honestly, Jake, I don't get it." },
    { "who": "jake",  "text": "It's not radical.", "gap_after": 0.6 }
  ],
  "beats": [
    { "line": 4, "span": [0.35, 0.72], "gesture": "raise_arm", "who": "jake" },
    { "line": 4, "target": "landmark.right", "scale": [0.55, 1.9] },
    { "line": 5, "span": [0.1, 0.9], "target": "landmark.right", "scale": [1.9, 0.75] },
    { "line": 5, "span": [0.0, 1.0], "face": { "brow": 0.5 }, "who": "ellie" }
  ],
  "shots": "auto",
  "shot_rules": { "max_len": 5.0, "min_len": 1.6, "establishing": 1.6, "outro": 1.4, "reactions": true },
  "captions": { "style": "pop", "max_words": 4, "max_chars": 20, "uppercase": true, "title": true,
                "colors": { "ellie": "#ffffff", "jake": "#ffe27a" } },
  "audio": { "lead": 0.6, "gap": 0.35, "tail": 1.2, "ambience": "park", "ambience_db": -34,
             "music": null, "music_db": -20, "duck": true, "lufs": -14 },
  "grade": { "preset": "warm-film" },
  "render": { "quality": "final", "samples": 24 }
}
```

Field rules:
- `format`: `vertical` = 1080×1920, `horizontal` = 1920×1080, `square` = 1080×1080.
- `lines[].who` must be a key of `cast`. Lines are 1-indexed everywhere a human types them (`beats[].line`, CLI args).
- `lines[].audio` is optional; default `audio/NN.mp3` (NN = 2-digit 1-based index). `lines[].gap_after` overrides `audio.gap` for that line.
- Text inside `[...]` is a voice direction for ElevenLabs v3/v4: kept for TTS, stripped for captions.
- `cast`: 1 to 3 characters. Default positions: evenly spaced along X, 1.2 m apart, centred on x = 0, on the near sidewalk (y = 0). Each faces the centre of the group, turned `turn` degrees (default 30) toward the camera side (−Y). `cast.<id>.x`, `cast.<id>.turn` override.
- `cast.<id>.look` overrides fields of the preset (section 3). `preset` is optional (defaults to the first preset); a cast entry may define a whole `look` inline.
- `beats`: each beat needs `line`; `span` is a fraction pair inside that line's duration (default `[0, 1]`). A beat has exactly one action key: `gesture` (needs `who`), `face` (needs `who`), or `target` + `scale` (prop scale animated linearly from `scale[0]` to `scale[1]` across the span, holding the end value afterwards; before the first scale beat the prop holds the first beat's `scale[0]`). Valid gestures: `raise_arm`, `point`, `shrug`, `hand_on_heart`, `cross_arms`, `wave`, `laugh`, `nod`. Face fields: `brow` (−1 angry … 1 worried), `eyes` (0.6 squint … 1.4 wide), `smile` (−1 … 1).
- `shots`: `"auto"` or an explicit list of `{ "at": "<cue>", "type": "...", "on": "<cast id>", "target": "landmark.left|landmark.right", "lens": 50, "fstop": 2.8 }`. Cue syntax: `"line:3"` (cut 0.12 s before line 3 starts), `"line:3+40%"` (40 % into line 3), `"line:3+1.5s"`, or a number of seconds. Explicit lists still get the establishing shot at 0 unless the first entry is at 0.
- `render.quality`: `final` (configured samples, full res), `draft` (50 % res, 8 samples, no DOF).

Validation errors name the field path (`lines[3].who: unknown cast id "jak"`) and the CLI exits 2.

## 3. Presets

`presets/characters.json`: `{ "<preset id>": { "label": "...", "look": {...} } }`. A look:

| field | values | default |
|---|---|---|
| `top` | `hoodie`, `coat`, `jacket`, `tee` | `hoodie` |
| `top_color`, `accent` | hex | `#d9503f`, lighter tint of top |
| `bottom` | `pants`, `shorts`, `skirt` | `pants` |
| `bottom_color`, `shoes` | hex | `#2c3346`, `#f1ede6` |
| `hat` | `none`, `cap`, `beanie`, `headband`, `beret` | `none` |
| `hat_color` | hex (keep light: dark hats vanish against the black head) | `#f1e9d6` |
| `hair` | `none`, `bun`, `ponytail` | `none` |
| `scarf` | hex or null | null |
| `glasses` | bool (thin cream line frames on the face) | false |
| `build` | 0.85 … 1.2 (body width) | 1.0 |
| `height` | 0.9 … 1.1 (uniform scale) | 1.0 |
| `face_scale` | 1.0 … 1.8 (feature size; 1.45 reads on phones) | 1.45 |

Ship at least 8 presets with our own names, e.g. `red-coat-bun`, `olive-bomber-cap`, `teal-hoodie`, `mustard-jacket-beanie`, `navy-coat-scarf`, `plum-hoodie-ponytail`, `white-tee-headband`, `charcoal-suit-glasses`. Do not make a blue hoodie preset.

`presets/worlds.json`: `{ "suburb": { "times": { "afternoon": {...}, "golden": {...}, "dusk": {...}, "overcast": {...} }, "palette": {...} } }`. A time: `sun_energy`, `sun_elevation_deg`, `sun_azimuth_deg`, `sun_color`, `sky_bottom`, `sky_top`, `ambient` (RGB 0..1 grey level for world lighting). A palette: `lawn`, `walk`, `curb`, `road`, `road_line`, `edge_line`, `houses` (list), `roofs` (list), `trees` (list), `hedge`, `trunk`, `glass`, `trim`. Landmark kinds: `hospital` (white block, coloured band, square sign with the label), `civic` (steps, 6 columns, pediment, label on the entablature), `tower` (glass office tower, label on a roof sign), `school` (brick block, clock, label over the door), `shop` (low shopfront, awning, label sign). Landmark `color` optional.

`presets/styles.json`: caption styles `pop` (bold, 74 px at 1080 wide, 7 px outline, scale-pop 86 % → 100 % over 90 ms), `clean` (no pop, 64 px, 4 px outline, soft shadow), `karaoke` (pages of up to 3 chunks, current chunk highlighted). Grades: `warm-film` (vignette PI/5, grain 2), `clean` (none), `punchy` (vignette PI/4, eq contrast 1.06 saturation 1.12, grain 2).

## 4. CLI (`bin/stickman <cmd> <episode_dir> [options]`)

| command | does |
|---|---|
| `new <dir> [--example purse-debate] [--title T] [--format vertical\|horizontal\|square] [--cast id:Name:preset[:voice_id] …] [--time afternoon\|golden\|dusk\|overcast] [--left kind:LABEL] [--right kind:LABEL] [--captions pop\|clean\|karaoke] [--grade warm-film\|clean\|punchy] [--ambience park\|street\|none]` | scaffold an episode folder. Without flags: a minimal 2-character template with the defaults. Each flag writes the matching field, so Claude can turn the user's setup answers into one command. Never prompts. Refuses to overwrite an existing episode.json unless `--force` |
| `presets [characters\|worlds\|styles] [--json]` | list preset ids with their one-line labels (Claude uses this to build question options) |
| `set <dir> <json-path>=<value> …` | edit episode.json fields in place, e.g. `cast.jake.look.hat=beanie`, `world.time=golden`, `lines[3].text="…"`; values parsed as JSON when valid, else strings; validates after writing and reverts on error |
| `lines <dir> [--changed]` | print a table: line no, who, voice label, voice_id, model, chars, status (`ok`, `missing`, `stale` when manifest sha ≠ current text+voice sha). `--changed` lists only missing/stale. `--json` prints the same as JSON for Claude to iterate |
| `fetch <dir> N=<url-or-path> …` | download (urllib) or copy each clip to `audio/NN.<ext>`, record sha + src in manifest. Refuses non-http(s) URLs other than local file paths. Validates with ffprobe that it is audio |
| `prep <dir>` | audio → `build/dialogue.wav` + `build/timeline.json` (section 5) |
| `plan <dir>` | config + timeline → `build/scene.json` (section 6) and `build/captions.ass`; prints the shot table (id, type, on, start s, length s) and audit warnings |
| `stills <dir> [--draft]` | runs plan if stale, renders one still per shot (frame at 60 % of the shot) to `build/stills/`, tiles `build/sheet.png` (≤ 6 columns, 270 px wide tiles) |
| `render <dir> [--draft] [--frames A-B]` | runs plan if stale, renders PNG frames to `build/frames/f_####.png` (only the range if given) |
| `mux <dir> [--draft]` | frames + dialogue + ambience + music → grade → captions → `out/<slug>.mp4` (`out/<slug>_draft.mp4` with `--draft`; section 7). `render` writes `build/frames/.scene_sha`; `mux`/`thumb` refuse frames whose marker differs from the current scene.json, and refuse missing or truncated frames, each with the exact `stickman render` fix |
| `thumb <dir> [--frame N]` | `out/<slug>_thumb.png`: a frame (default: the frame with the widest open mouth inside the first `cu` shot) with the title burned large |
| `strip <dir> --from A --to B [--every K]` | 12-frame motion strip of rendered frames to `build/strip_A_B.png` |
| `all <dir> [--draft]` | prep → plan → render → mux |
| `doctor` | checks blender/ffmpeg/ffprobe/libass versions and EEVEE headless render (64×64 test) |

Fool-proofing rules for the CLI:
- The CLI never prompts; Claude asks the user (AskUserQuestion) and passes flags.
- `stills`, `render`, `mux`, `all` run every stale upstream step themselves (prep, plan), so the user can call any of them first.
- Every error message ends with the exact command or edit that fixes it (e.g. `missing audio for lines 3, 5 → run: stickman lines <dir> --changed`).
- `doctor` prints one line per check with ✓/✗ and, for ✗, the install hint for the detected OS (apt/dnf/pacman/brew/winget) without running it.

Exit codes: 0 ok, 1 runtime failure (print the failing tool's last 20 log lines), 2 config/validation error. Blender output goes to `build/blender.log`.

"Stale" = any input file newer than the output. Keep this simple (mtime compare).

## 5. timeline.json (`audio.py`)

Each clip: decode with ffmpeg to mono s16le 24 kHz, trimming leading/trailing silence (`silenceremove` at −45 dB, `areverse` twice). Concatenate with `lead` silence first, `gap` (or `gap_after`) between lines, `tail` after the last. Write `build/dialogue.wav` (mono 24 kHz 16-bit).

Per-frame RMS per line, normalised by that line's 95th-percentile RMS, clipped to 0..1. Per-speaker envelope over the whole timeline (0 where that speaker is silent), smoothed with a one-pole filter: attack coefficient 0.6, release 0.3 per frame.

```json
{ "fps": 24, "frames": 1745, "duration": 72.7,
  "lines": [ { "index": 1, "who": "ellie", "text": "Honestly, Jake, …", "start": 14, "end": 274 } ],
  "env": { "ellie": [0.0, 0.12, …], "jake": [ … ] } }
```
`start`/`end` are frames; `text` has `[...]` directions removed and whitespace collapsed. Envelope values rounded to 3 decimals. If a clip is missing, `prep` fails listing every missing line.

## 6. scene.json (`plan.py` → `blender/engine.py`): the contract between the two halves

```json
{
  "version": 1,
  "seed": 3,
  "render": { "width": 1080, "height": 1920, "fps": 24, "frames": 1745, "samples": 24, "dof": true,
              "frames_dir": "/abs/build/frames", "stills_dir": "/abs/build/stills", "blend": "/abs/build/scene.blend" },
  "world": { "preset": "suburb", "time": { …resolved time fields… }, "palette": { …resolved… },
             "landmarks": { "left": { "kind": "hospital", "label": "H", "color": "#3f78c8" }, "right": { … } } },
  "cast": [ { "id": "ellie", "name": "Ellie", "x": -0.6, "facing_deg": 60.0, "look": { …fully resolved look, every field present… } } ],
  "env": { "ellie": [ … ], "jake": [ … ] },
  "lines": [ …same as timeline… ],
  "gestures": [ { "who": "jake", "gesture": "raise_arm", "start": 820, "end": 960, "ramp": 12 } ],
  "faces":    [ { "who": "ellie", "start": 1067, "end": 1234, "brow": 0.5, "eyes": 1.0, "smile": 0.0, "ramp": 8 } ],
  "props":    [ { "target": "landmark.right", "keys": [[0, 0.55], [681, 0.55], [1059, 1.9], [1087, 1.9], [1224, 0.75]] } ],
  "shots": [ { "id": "S00_wide", "type": "wide", "start": 0, "end": 52, "on": null, "listener": null, "target": null,
               "lens": null, "fstop": null, "push": null } ]
}
```
- `world.layout` is generated by `plan.py` (seeded) and built verbatim by the engine, so the camera audit and the render agree:
  ```json
  { "houses": [ { "x": -12.1, "y": 14.2, "w": 5.8, "d": 5.0, "h": 5.4, "front": -1, "wall": "#f2c6b4", "roof": "#a85a4a" } ],
    "trees":  [ { "x": -9.2, "y": 10.6, "s": 0.95, "color": "#6fae4f" } ],
    "lamps":  [ { "x": -2.1, "y": 1.0 } ],
    "landmarks": { "left": { "x": -17, "y": 5.0, "w": 12, "d": 8, "h": 10 }, "right": { "x": 17, "y": 5.0, "w": 14, "d": 9, "h": 10.7 } } }
  ```
  `front` −1 means the facade faces −Y (houses across the road), +1 faces +Y (houses behind the camera). House footprints are axis-aligned `x ± w/2`, `y ± d/2`, `0 … h`. Landmark `w`/`d` are the building's local width/depth (its facade is width); landmarks are turned 90° to face the group, so their world footprint is `x ± d/2`, `y ± w/2`. Landmark boxes are at scale 1; the audit multiplies by the max scale in `props`.
- `facing_deg`: rotation about Z of a character built facing −Y. Facing +X is 90°, facing −X is −90°; the turn toward −Y is applied already (e.g. 90 − 30 = 60 for a left character).
- Shots are contiguous: `shots[0].start == 0`, `shots[i+1].start == shots[i].end + 1`, last `end == frames − 1`.
- Shot types and what the engine does when `lens`/`fstop`/`push` are null:
  - `wide`: establishing from the near lawn, whole group plus houses, lens 32, f/8, slow dolly in.
  - `two`: both (or all) characters full-body, lens 40, f/5.6, gentle dolly.
  - `ots`: over the shoulder of `listener` onto `on`, lens 42, f/2.8, push 0.12 m.
  - `cu`: close-up of `on` from in front at 3/4, chest-up with headroom, lens 50, f/2.2, push 0.12 m.
  - `react`: same framing as `cu` on the listener.
  - `landmark`: low angle near `listener`'s shoulder looking up past `on` to `target`, lens 30, f/8.
  - `landmark_wide`: wide low view of the group with `target` filling the background, lens 28, f/8.
  - `outro`: two-shot pulling back 2.2 m, lens 34.
- The engine must also accept `"pos"`, `"look"`, `"pos_end"` on a shot (world coords) and use them verbatim when present.

### Shot planner rules (`shots.py`, `shots == "auto"`)

Input: timeline lines, cast ids, beats, rules. Output: the shots list above.
1. `S00 wide` from frame 0 to `lines[0].start + establishing·fps`.
2. Each line starts a new shot `round(0.12·fps)` frames before its first frame (never before the previous cut + `min_len`).
3. A line longer than `max_len` is split into near-equal segments no shorter than `min_len`. Segment pattern: first `ots` on the speaker, then `cu` on the speaker; if `reactions` and the line has ≥ 3 segments, the middle segment is `react` (on = listener, still the speaker talking, ≤ 2.2 s).
4. Every 3rd line (index 3, 6, …) whose length < `max_len` opens on `two` instead of `ots`.
5. A scale beat on a landmark during a line forces a `landmark` shot covering that beat's span (clamped to ≥ `min_len`), and the next line's first shot becomes `landmark_wide` if that landmark is still changing during it.
6. Never two consecutive shots with the same `(type, on)`: alternate `ots` ↔ `cu`.
7. `outro` starts `outro` seconds before the last frame of the last line + tail.
8. Listener = the nearest other cast member to `on` by x.
9. Post-condition (assert in code + test): contiguous cover, every shot ≥ `min_len·fps` frames except the outro may be shorter only if the timeline itself is shorter.

### Audit (printed by `plan`, warnings only)
- A shot whose camera position (computed for types with known geometry, or explicit `pos`) lies inside a house/landmark footprint box (`plan.py` knows the world layout constants it shares with the engine through scene.json: `world.layout` with house boxes and landmark boxes, computed in plan, used verbatim by the engine).
- A gesture whose span overlaps the speaker's `cu` shot and is `raise_arm`/`wave` (hands may cross the face): warn so the human checks the still.
- Lines shorter than 1.0 s, captions chunks shorter than 0.25 s.

## 7. Mux (`media.py`)

Inputs: `build/frames/f_%04d.png`, `build/dialogue.wav`, optional music file, ambience preset.
- Ambience `park`: pink noise, highpass 200 Hz, lowpass 2.5 kHz, at `ambience_db`, plus a few synthetic bird chirps (short sine sweeps 2.5→4 kHz, 80 ms, random every 3–7 s, seeded) at ambience_db + 6. `street`: brown noise lowpass 800 Hz plus a slow tremolo. `none`.
- Music: `-stream_loop -1`, trimmed to the video length, at `music_db`, ducked under dialogue with `sidechaincompress` when `duck`, fade out over the last 1.5 s.
- Mix → `loudnorm=I=<lufs>:TP=-1.0:LRA=11` → AAC 192k stereo.
- Video: `vignette=angle=<a>`, optional `eq`, `noise=alls=<g>:allf=t`, then `ass=build/captions.ass` (escape the path for the filter), libx264 `-crf 21 -preset slow -tune animation -pix_fmt yuv420p -movflags +faststart`. Expect ~10 MB per minute at 1080×1920; grain above 3 balloons the file.
- If `build/frames` has fewer frames than the timeline, refuse and say which range is missing.

## 8. Engine (`blender/engine.py`)

Run as `blender -b --factory-startup -P blender/engine.py -- <scene.json> <stills|render> [A-B]`. Must work on Blender 4.2 → 5.x:
- Engine id: pick `BLENDER_EEVEE_NEXT` if present in the enum, else `BLENDER_EEVEE`.
- Never use `action.fcurves` (removed in 5.0): animate with `keyframe_insert` only. Bool properties interpolate: pin the old value on the frame before a switch.
- `ShaderNodeMix` sockets are addressed by identifier (`Factor_Float`, `A_Color`, `B_Color`, `Result_Color`).
- Set `scene.render.use_persistent_data = True` for animation renders.

Look (all built in code, no external assets):
- **Toon material**: emission of (constant colour-ramp over Shader-to-RGB of a white diffuse) × colour. Characters 2 bands (0.70 / 1.0, cut at 1.0), environment 3 bands (0.66 / 0.84 / 1.0, cuts 0.6 and 1.32). The cuts must sit above the world ambient level or cast shadows disappear.
- **Rim crescent**: view-space mask `dot(N, I) < 1 − w` AND `dot(N_view, normalize(−0.55, 0.8, 0)) > 0.3`. Heads/hands (ink #020203): w 0.7, cream #f6e7c6 at full strength. Cloth: w 0.74, strength 0.45.
- **Outlines**: inverted hull via Solidify (offset 1, flip normals, no rim, material offset to a black emission material with backface culling). 0.006–0.007 m on characters, 0.02–0.03 m on buildings.
- **Character** (built facing −Y, Z up, joints as empties, rigid meshes parented): hip height 0.935, torso 0.46 (lathe body, 74 % depth), head radius 0.212 sitting on the hood (no neck), upper arm 0.30, forearm 0.27, thigh 0.43, shin 0.43, mitten hands with a thumb, cuffs and hem in `accent`, shoes with light soles. Coat adds a flared tail on the hips; hoodie adds a hood ring and drawstrings; jacket adds a zip; tee shows black forearms. Hair/hats/scarf/glasses per look.
- **Face**: tiny cream ellipsoid eyes at ±15.5° azimuth, −1° elevation; mouth = cream torus at −15.5°; brows (when `face.brow` ≠ 0 or `eyes` > 1.15) as small capsules at +10.5° elevation tilted by brow. Features scaled by `face_scale`.
- **Animation** (keyframe every 2nd frame): mouth Z scale = 0.14 + 1.05·env (X 1 − 0.15·env); talk level = windowed mean of env (±10 frames) × 1.8 clipped; idle breathing and sway on a continuous clock with a per-character phase; speaking adds torso lean, head bob, right-arm gesturing, left arm secondary; listeners get occasional nods; blinks every 2.4–5 s (seeded). Gestures blend in/out over `ramp` frames on top. `raise_arm` raises the right arm high to the side (not across the face). `point` aims the right forearm at the nearest other character. `shrug` lifts both forearms palms-up with shoulders. `hand_on_heart` puts the right hand on the chest. `cross_arms` folds both forearms across the torso. `wave` oscillates the raised right forearm. `laugh` tips the head back with quick small bounces. `nod` adds two nods.
- **World `suburb`**: street along X: near sidewalk (y −1.7 … 1.3) with joints every 2 m, curb, road (y 1.5 … 8.5) with dashed centre line and edge lines, far curb + sidewalk, houses across the road (y ≈ 14) and behind the camera (y ≈ −11.5) with gable roofs, trim, framed windows, doors, hedges, blob trees with outlines, one lamppost near the group. Landmarks at x = ±17 on the road centreline facing the group; each landmark is parented to an empty at its base so `props` scale it.
- Sky: gradient world for camera rays, flat `ambient` grey for lighting (Light Path → Is Camera Ray).
- Colour management `Standard`, no film transparency.
- Cameras: one camera per shot with a Track-To on a target empty, DOF focused on the target, timeline markers bind cameras to shot starts. `stills` mode renders frame `start + 0.6·(end − start)` per shot as `<id>.png`; `render` renders PNG frames.
- Save the .blend to `render.blend` before rendering so humans can open it.
