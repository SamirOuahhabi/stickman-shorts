# stickman-shorts: technical spec

A video render pipeline (v2 adds narration, extras, cards and world changes, section 9): per-line ElevenLabs voice clips → a 3D toon stickman scene rendered by Blender EEVEE → graded MP4 with burned captions, ambience and optional music. Everything is driven by one `episode.json` per episode.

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
  __init__.py            __version__ = "4.0.0" (the engine version; schema 2 files say which they need, section 11)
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
examples/minimal/        a small example episode (two people, one library set, a walk); audio not committed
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
  "title": "Directions",
  "slug": "directions",
  "format": "vertical",
  "fps": 24,
  "seed": 3,
  "world": { "preset": "suburb", "time": "afternoon",
             "landmarks": { "left":  { "kind": "shop", "label": "SHOP" },
                            "right": { "kind": "school", "label": "SCHOOL" } } },
  "cast": {
    "ann": { "name": "Ann", "preset": "red-coat-bun", "look": { "scarf": "#f3d7c4" },
             "voice": { "voice_id": "<voice id>", "label": "<readable label>", "model": "eleven_v4" } },
    "bob": { "name": "Bob", "preset": "olive-bomber-cap",
             "voice": { "voice_id": "<voice id>", "label": "<readable label>", "model": "eleven_v4" } }
  },
  "lines": [
    { "who": "ann", "text": "[calm] Excuse me, where is the station?" },
    { "who": "bob", "text": "Straight ahead, then left.", "gap_after": 0.6 }
  ],
  "beats": [
    { "line": 2, "span": [0.35, 0.72], "gesture": "raise_arm", "who": "bob" },
    { "line": 2, "target": "landmark.right", "scale": [0.55, 1.9] },
    { "line": 2, "span": [0.1, 0.9], "face": { "brow": 0.5 }, "who": "ann" }
  ],
  "shots": "auto",
  "shot_rules": { "max_len": 5.0, "min_len": 1.6, "establishing": 1.6, "outro": 1.4, "reactions": true },
  "captions": { "style": "pop", "max_words": 4, "max_chars": 20, "uppercase": true, "title": true,
                "colors": { "ann": "#ffffff", "bob": "#ffe27a" } },
  "audio": { "lead": 0.6, "gap": 0.35, "tail": 1.2, "ambience": "park", "ambience_db": -34,
             "music": null, "music_db": -20, "duck": true, "lufs": -14 },
  "grade": { "preset": "warm-film" },
  "render": { "quality": "final", "samples": 24 },
  "style": { "shots": { "two_every": 0 }, "acting": { "listen_nod": 0 } }
}
```

Field rules:
- `format`: `vertical` = 1080×1920, `horizontal` = 1920×1080, `square` = 1080×1080.
- `lines[].who` must be a key of `cast`. Lines are 1-indexed everywhere a human types them (`beats[].line`, CLI args).
- `lines[].audio` is optional; default `audio/NN.mp3` (NN = 2-digit 1-based index). `lines[].gap_after` overrides `audio.gap` for that line (`pause_after` is the same, schema 2 spelling). `lines[].display` is the caption text when it should differ from the spoken `text`; `lines[].id` names the line in the animatic burn-in (section 11).
- Text inside `[...]` is a voice direction for ElevenLabs v3/v4: kept for TTS, stripped for captions.
- `cast`: 1 to 3 characters (0 to 3 when a `narrator` is set, section 9). Default positions: evenly spaced along X, 1.2 m apart, centred on x = 0, on the near sidewalk (y = 0). Each faces the centre of the group, turned `turn` degrees (default 30) toward the camera side (−Y). `cast.<id>.x`, `cast.<id>.turn` override. A character at the group centre faces straight at the camera. A single character always faces the camera: `facing_deg` is ±20° (+20 when x ≤ 0, else −20, i.e. turned toward screen centre) and `turn` is ignored. Ids like `x01` and `narrator` are reserved.
- `cast.<id>.look` overrides fields of the preset (section 3). `preset` is optional (defaults to the first preset); a cast entry may define a whole `look` inline.
- `beats`: each beat needs `line`; `span` is a fraction pair inside that line's duration (default `[0, 1]`). A beat has exactly one of the action keys `gesture` (needs `who`), `face` (needs `who`), `target` (+ `scale`), `crowd` or `world` (the last two are v2, section 9). The `target` action is `target` + `scale` (prop scale animated linearly from `scale[0]` to `scale[1]` across the span, holding the end value afterwards; before the first scale beat the prop holds the first beat's `scale[0]`). Valid gestures: `raise_arm`, `point`, `shrug`, `hand_on_heart`, `cross_arms`, `wave`, `laugh`, `nod`. Face fields: `brow` (−1 angry … 1 worried), `eyes` (0.6 squint … 1.4 wide), `smile` (−1 … 1).
- `shots`: `"auto"` or an explicit list of `{ "at": "<cue>", "type": "...", "on": "<cast id>", "target": "landmark.left|landmark.right", "lens": 50, "fstop": 2.8 }`. Cue syntax: `"line:3"` (cut `style.shots.preroll`, default 0.12 s, before line 3 starts), `"line:3+40%"` (40 % into line 3), `"line:3+1.5s"`, or a number of seconds. Explicit lists still get the establishing `wide` at 0 unless the first entry is at 0 (`style.shots.explicit_opener` false: the first entry then starts at 0 instead). `type` is one of the shot types in section 6 (including `crowd` and `overhead`). `on` is required for `ots`, `cu`, `react` and must be a cast id (never `narrator`).
- `render.quality`: `final` (configured samples, full res), `draft` (50 % res, 8 samples, no DOF).

### 2.1 `style` (optional)

Every behaviour the engine chooses by itself is a named parameter here. All keys are optional; the defaults below reproduce the engine's built-in behaviour exactly, so an episode without a `style` block renders as before. Groups are merged key by key (a partial `margin_bottom` or `card_anchors` keeps the other defaults). Unknown keys are validation errors naming the path.

| key | default | meaning |
|---|---|---|
| `shots.preroll` | `0.12` | seconds a cut or a bare `line:N` cue lands before the line starts (0 to 2) |
| `shots.opener` | `"wide"` | type of the auto planner's first shot (`wide`, `overhead`, `two`); its length is `shot_rules.establishing`. A narrator-first episode still opens on `overhead` |
| `shots.explicit_opener` | `true` | explicit `shots` list: add an establishing `wide` at 0 when the first entry is later |
| `shots.two_every` | `3` | every Nth line (when shorter than `max_len`) opens on `two`; `0` never |
| `shots.speaker_first` | `"ots"` | first shot type of a split speaker line and the partner of `cu` in the alternation (`ots` or `cu`) |
| `shots.react_cap` | `2.2` | seconds, longest a `react` shot may run |
| `shots.landmark_beats` | `true` | a scale beat on a landmark forces a `landmark` shot over its span |
| `shots.outro` | `true` | auto planner ends with an `outro` shot (length `shot_rules.outro`); false: the last shot runs to the end |
| `shots.broll` | `["crowd","wide","overhead","two"]` | types, in rotation order, the planner cycles for narrator b-roll (a subset; must include `wide` or `overhead`) |
| `captions.font` | `"Liberation Sans"` | caption, title and card font family (fontconfig substitutes when missing) |
| `captions.margin_bottom` | `{vertical: 600, horizontal: 150, square: 200}` | caption bottom margin in px at the output size, per format |
| `captions.title_dur` | `3.2` | seconds the opening title shows (cards still shorten it, see 9.1) |
| `captions.title_case` | `"upper"` | `upper` or `as-is` |
| `captions.title_split` | `true` | break the title into two lines at the middle word |
| `captions.title_accent` | `"#ffd040"` | colour of the title's second line, or `null` for none |
| `captions.card_anchors` | see 9.1 | card vertical anchors, fractions of the height, `card_anchors.<card style>.<top\|center\|bottom>` |
| `thumb.at` | `null` | cue (seconds or `line:N...`) of the thumbnail frame; `null` = the frame with the widest mouth in the first close-up. `stickman thumb --frame N` and `--at CUE` override it |
| `acting.talk_arms` | `1.0` | amount of the idle arm movement while the character talks (0 = arms still) |
| `acting.talk_body` | `1.0` | amount of the idle spine, head and hip movement while talking |
| `acting.listen_nod` | `1.0` | amount of the listener's idle nods |
| `acting.blink_interval` | `[2.4, 5.0]` | seconds between blinks, drawn uniformly; `null` = no blinking |
| `audio.duck_threshold` | `0.03` | sidechain threshold for music ducking (0 to 1) |
| `audio.duck_ratio` | `8` | sidechain compression ratio when music is ducked (1 to 20) |
| `audio.true_peak` | `-1.0` | loudnorm true-peak ceiling in dBTP (-9 to 0) |

Music level, ambience level, ducking on/off and the loudness target are `audio.music_db`, `audio.ambience_db`, `audio.duck`, `audio.lufs`. `scene.json` carries a `style.acting` object only for acting values that differ from the defaults.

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

There are 10 presets: `red-coat-bun`, `olive-bomber-cap`, `teal-hoodie`, `mustard-jacket-beanie`, `navy-coat-scarf`, `plum-hoodie-ponytail`, `white-tee-headband`, `charcoal-suit-glasses`, `coral-tee-beret`, `trench-glasses` (tan trench coat, glasses).

`presets/worlds.json`: `{ "suburb": { "times": { "afternoon": {...}, "golden": {...}, "dusk": {...}, "overcast": {...} }, "palette": {...} } }`. A time: `sun_energy`, `sun_elevation_deg`, `sun_azimuth_deg`, `sun_color`, `sky_bottom`, `sky_top`, `ambient` (RGB 0..1 grey level for world lighting). A palette: `lawn`, `walk`, `curb`, `road`, `road_line`, `edge_line`, `houses` (list), `roofs` (list), `trees` (list), `hedge`, `trunk`, `glass`, `trim`. A world also has `crowd_colors` (a muted list used for extras' clothes). Landmark kinds: `hospital` (white block, coloured band, square sign with the label), `civic` (steps, 6 columns, pediment, label on the entablature), `tower` (glass office tower, label on a roof sign), `school` (brick block, clock, label over the door), `shop` (low shopfront, awning, label sign), `bank` (columns, "$" pediment, label), `factory` (saw-tooth roof, chimney, label). Landmark `color` optional; defaults per kind (config.py `KIND_COLORS`): hospital `#3f78c8`, civic `#c3c6cf`, tower `#5d8fb8`, school `#b5654a`, shop `#e0a040`, bank `#d8c27a`, factory `#a65a48`. Footprints (w × d × h m, scale 1): hospital 12×8×10, civic 14×9×10.7, tower 9×9×30, school 14×8×7, shop 10×6×4, bank 12×8×9, factory 16×9×8 (height excludes the chimney).

`presets/styles.json` has three sections, `captions`, `cards` and `grades`. Caption styles: `pop` (bold, 74 px at 1080 wide, 7 px outline, scale-pop 86 % → 100 % over 90 ms), `clean` (no pop, 64 px, 4 px outline, soft shadow), `karaoke` (pages of up to 3 chunks, current chunk highlighted). Card styles (section 9.1): `stamp` (size 150, outline 10, fill `#ffd84a`), `banner` (size 64, fill white), `corner` (size 48, fill white), `counter` (size 170, outline 8, fill white, `up` `#6ee07a`, `down` `#ff5a4a`); each has `dur` (1.8 s, corner 3.5 s) and `pos` (`top`). Grades: `warm-film` (vignette PI/5, grain 2), `clean` (none), `punchy` (vignette PI/4, eq contrast 1.06 saturation 1.12, grain 2).

## 4. CLI (`bin/stickman <cmd> <episode_dir> [options]`)

| command | does |
|---|---|
| `new <dir> [--example minimal] [--title T] [--format vertical\|horizontal\|square] [--cast id:Name:preset[:voice_id] …] [--time afternoon\|golden\|dusk\|overcast] [--left kind:LABEL] [--right kind:LABEL] [--captions pop\|clean\|karaoke] [--grade warm-film\|clean\|punchy] [--ambience park\|street\|none] [--narrator] [--narrator-voice ID] [--crowd N]` | scaffold an episode folder. `--narrator` adds `narrator: {name: "Narrator"}` and, in the default template, makes every other line (1st, 3rd, …) a narrator line; `--narrator-voice ID` stores `narrator.voice {voice_id: ID, model: eleven_v4}` and implies `--narrator`; `--crowd N` (0 to 30) writes `world.crowd.count`; `--example` accepts any folder name in `examples/` (today `minimal`). Without flags: a minimal 2-character template with the defaults. Each flag writes the matching field, so a caller can turn its setup into one command. Never prompts. Refuses to overwrite an existing episode.json unless `--force` |
| `presets [characters\|worlds\|styles] [--json]` | list preset ids with their one-line labels (Claude uses this to build question options); worlds list times and landmark kinds, styles list caption, card and grade styles |
| `set <dir> <json-path>=<value> …` | edit episode.json fields in place, e.g. `cast.jake.look.hat=beanie`, `world.time=golden`, `world.crowd.count=12`, `lines[3].text="…"`; values parsed as JSON when valid, else strings; validates after writing and reverts on error |
| `lines <dir> [--changed]` | print a table: line no, who, voice label, voice_id, model, chars, status (`ok`, `missing`, `stale` when manifest sha ≠ current text+voice sha). `--changed` lists only missing/stale. `--json` prints the same as JSON for Claude to iterate |
| `fetch <dir> N=<url-or-path> …` | download (urllib) or copy each clip to `audio/NN.<ext>`, record sha + src in manifest. Refuses non-http(s) URLs other than local file paths. Validates with ffprobe that it is audio |
| `prep <dir>` | audio → `build/dialogue.wav` + `build/timeline.json` (section 5) |
| `plan <dir>` | config + timeline → `build/scene.json` (section 6) and `build/captions.ass`; prints the shot table (id, type, on, start s, length s) and audit warnings |
| `stills <dir> [--draft]` | runs plan if stale, renders one still per shot (frame at 60 % of the shot) to `build/stills/`, tiles `build/sheet.png` (≤ 6 columns, 270 px wide tiles) |
| `render <dir> [--draft] [--frames A-B] [--force] [--workers N]` | runs plan if stale, renders PNG frames to `build/frames/f_####.png` **by segment** (section 11.8): a segment whose cache key matches and whose frames are all present and complete is skipped, an interrupted one renders only its missing frames, a changed one is re-rendered; `--force` re-renders every segment, `--frames A-B` re-renders exactly that range, `--workers N` splits the frames to render over N Blender processes (default 1) |
| `mux <dir> [--draft]` | (also writes `build/render_manifest.json`, as `render` does, section 11.7) frames + dialogue + ambience + music → grade → captions → `out/<slug>.mp4` (`out/<slug>_draft.mp4` with `--draft`; section 7). `mux`/`thumb` compute every segment's current cache key and refuse (exit 1) when any record in `build/segments/` is missing, incomplete or has another key; with no records at all they refuse too, unless an older `build/frames/.scene_sha` marker matches the current scene.json exactly. They also refuse missing or truncated frames. Each refusal names the exact `stickman render` fix (section 11.8) |
| `caps [--json]` | every enum and capability an episode file can use, derived from the code's tables (section 11.2) |
| `graphics <dir> [--draft] [--force]` | the graphics layer (section 12): per-segment alpha video, `build/graphics_states.json`, `build/graphics_report.json` and a contact sheet over a checkerboard (`build/graphics_sheet.png`, `_phone.png`); needs Chrome or Chromium |
| `validate <dir> [--json]` | full config validation without audio; `--json`: `{"ok", "errors": [{path, message, fix}], "warnings": [...]}`; exit 0 ok, 2 errors (section 11.3) |
| `still <dir> --at CUE [--profile final\|draft\|animatic\|still] [--out PATH]` | exactly one frame at the cue to a PNG (default `out/<slug>_still_<frame>.png`, profile `still`); runs prep and plan when stale, leaves `scene.json` and rendered frames alone |
| `animatic <dir> [--ids] [--out PATH]` | one still per shot (plus one per 4 s of a long shot) at the `animatic` profile, held for its duration, with the full audio mix, captions and cards: `out/<slug>_animatic.mp4`; `--ids` burns the line id and timecode (section 11.4) |
| `resolve <dir>` | Blender without rendering: writes `build/resolved.json`, the projected geometry of every shot (section 11.5); `stills` and `render` write it as a by-product |
| `thumb <dir> [--frame N \| --at CUE]` | `out/<slug>_thumb.png`: a frame with the title burned large. The frame is `--frame`, else the cue `--at`, else `style.thumb.at`, else the frame with the widest open mouth inside the first `cu` shot |
| `strip <dir> --from A --to B [--every K]` | 12-frame motion strip of rendered frames to `build/strip_A_B.png` |
| `all <dir> [--draft]` | prep → plan → render → mux; the render step caches by segment like `render` (unchanged segments are skipped; `render --force` is the way to re-render everything) |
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
`start`/`end` are frames; `text` has `[...]` directions removed and whitespace collapsed. A line with a `display` text in episode.json also carries `"display"` (captions use it instead of `text`). Envelope values rounded to 3 decimals. If a clip is missing, `prep` fails listing every missing line.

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
  - `crowd` and `overhead`: section 9.3.
  - Single cast (one character): the engine adds a virtual listener 0.35 m to the side and 1.2 m toward the camera of the character, so `cu` frames the face from the front, not the profile. `ots` and `react` never occur for a single cast (nobody to look over / react).
- The engine must also accept `"pos"`, `"look"`, `"pos_end"` on a shot (world coords) and use them verbatim when present.

### Shot planner rules (`shots.py`, `shots == "auto"`)

Input: timeline lines, cast ids, beats, rules. Output: the shots list above.
1. `S00` (`style.shots.opener`, default `wide`) from frame 0 to `lines[0].start + establishing·fps`.
2. Each line starts a new shot `round(style.shots.preroll·fps)` (default 0.12 s) frames before its first frame (never before the previous cut + `min_len`).
3. A line longer than `max_len` is split into near-equal segments no shorter than `min_len`. Segment pattern: first `ots` on the speaker, then `cu` on the speaker (`style.shots.speaker_first` swaps the pair); if `reactions` and the line has ≥ 3 segments, the middle segment is `react` (on = listener, still the speaker talking, ≤ `style.shots.react_cap`, default 2.2 s).
4. Every `style.shots.two_every`-th line (default 3: index 3, 6, …) whose length < `max_len` opens on `two` instead of `ots`.
5. (`style.shots.landmark_beats`) A scale beat on a landmark during a line forces a `landmark` shot covering that beat's span (clamped to ≥ `min_len`), and the next line's first shot becomes `landmark_wide` if that landmark is still changing during it.
6. Never two consecutive shots with the same `(type, on)`: alternate `ots` ↔ `cu`. With a single cast member there is no `ots`/`react`: the pattern is `cu` ↔ `two` (every other `cu` uses lens 62) and a repeated `cu` becomes `two`.
7. (`style.shots.outro`) `outro` starts `outro` seconds before the last frame of the last line + tail.
8. Listener = the nearest other cast member to `on` by x.
9. Post-condition (assert in code + test): contiguous cover, every shot ≥ `min_len·fps` frames except the outro may be shorter only if the timeline itself is shorter.

### Audit (printed by `plan`, warnings only)
- A shot whose camera position (computed for types with known geometry, or explicit `pos`) lies inside a house/landmark footprint box (`plan.py` knows the world layout constants it shares with the engine through scene.json: `world.layout` with house boxes and landmark boxes, computed in plan, used verbatim by the engine).
- A gesture whose span overlaps the speaker's `cu` shot and is `raise_arm`/`wave` (hands may cross the face): warn so the human checks the still.
- Lines shorter than 1.0 s, captions chunks shorter than 0.25 s.

## 7. Mux (`media.py`)

Inputs: `build/frames/f_%04d.png`, `build/dialogue.wav`, optional music file, ambience preset.
- Ambience `park`: pink noise, highpass 200 Hz, lowpass 2.5 kHz, at `ambience_db`, plus a few synthetic bird chirps (short sine sweeps 2.5→4 kHz, 80 ms, random every 3–7 s, seeded) at ambience_db + 6. `street`: brown noise lowpass 800 Hz plus a slow tremolo. `none`.
- Music: `-stream_loop -1`, trimmed to the video length, at `music_db`, ducked under dialogue with `sidechaincompress` (`threshold` and `ratio` from `style.audio`) when `duck`, fade out over the last 1.5 s.
- Mix → `loudnorm=I=<lufs>:TP=<style.audio.true_peak, default -1.0>:LRA=11` → AAC 192k stereo.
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
- **World `suburb`**: street along X: near sidewalk (y −1.7 … 1.3) with joints every 2 m, curb, road (y 1.5 … 8.5; its top is at z 0, above the lawn top at z −0.03, or the lawn hides it) with dashed centre line and edge lines, far curb + sidewalk, houses across the road (y ≈ 14) and behind the camera (y ≈ −11.5) with gable roofs, trim, framed windows, doors, hedges, blob trees with outlines, one lamppost near the group (its bulb glows in v2 scenes, below). Landmarks at x = ±17 on the road centreline facing the group; each landmark is parented to an empty at its base so `props` scale it.
- Sky: gradient world for camera rays, flat `ambient` grey for lighting (Light Path → Is Camera Ray).
- Colour management `Standard`, no film transparency.
- Cameras: one camera per shot with a Track-To on a target empty, DOF focused on the target, timeline markers bind cameras to shot starts. `stills` mode renders frame `start + 0.6·(end − start)` per shot as `<id>.png`; `render` renders PNG frames.
- Save the .blend to `render.blend` before rendering so humans can open it.

**Determinism (audit for segmented rendering, section 11.8).** A frame is a pure function of (scene.json, global frame number): rendering any range, in any order, in any number of Blender processes gives visually identical frames; they are bit-identical except for rare edge pixels from GPU noise (measured: 2 of 670 frames, at most 3 pixels, PSNR above 67 dB). How this holds:
- Every Blender process rebuilds the whole scene and keys the animation for the **full timeline** (`animate`, `animate_crowd`, `animate_world`, props, visibility, effects, cameras), whatever range it renders; `render A-B` only narrows `frame_start`/`frame_end`. Nothing reads a previously rendered frame.
- Procedural noise: blinks use `random.Random(seed * 131 + character index)` (cast) and `random.Random(seed * 977 + extra index)` (extras: blinks and head turns). Each stream draws its schedule sequentially from time 0 up to `frames`, so the schedule inside any range does not depend on the range. The blink streams stay the same when the video gets longer or shorter (the schedule is only extended or cut at the end). The extras' head turns used to continue the blink stream, so a different video length shifted every turn: when the scene declares `segments` (section 11.8) the turns draw from their own stream `Random(seed * 977 + index + 100003)`; without `segments` the old shared stream is kept so existing episodes render as before (their single implicit segment has the frame count in its range, so its key covers this). Idle sway, breathing, the walk cycle and gestures are closed-form in `t = frame / fps` plus a per-character or per-extra phase (`2.1 * index`, `phase` in scene.json). Library builders use `ctx.rng = Random("<seed>:<set id>")` and `Random("<seed>:figure")` at build time (static geometry). `plan.py` uses `Random(seed)`, `Random("<crowd seed>:place|looks|<beat index>")` and the shot planner's seed; their results are written into scene.json. The global `random.seed(seed)` is never consumed. There is no handheld or camera shake.
- State that accumulates over time (an extra's idle clock stops while a `freeze` runs; a walk starts from where the previous move ended; a held gesture, the time of day) is replayed from frame 0 in every process, so it is the same in all of them. Segment keys record it explicitly as the entry state.
- Not a function of the frame only: EEVEE on the GPU. Measured on the 67.9 s episode at the draft profile (RTX 3060, Blender 5.0.1), a segment re-rendered in its own process was bit-identical in 668 of its 670 frames; in 2 frames 17 colour values (a few edge pixels) differed from the single-process render (PSNR 67.4 and 77.6 dB, SSIM 0.999999). Re-rendering the same range in a fresh process reproduced the first segment render exactly.

## 9. v2: narration, extras, cards, world changes

Goal: an off-screen narrator over a street with extras, on-screen cards, time passing and buildings that change size. Everything below is optional and additive: v1 episodes stay valid and render identically. The v2 keys appear in `scene.json` only when used (narrator, crowd, a crowd beat or a world beat); a v1 episode produces the same scene.json as before.

### 9.1 episode.json additions
```json
{
  "narrator": { "name": "Narrator", "voice": { "voice_id": "…", "label": "…", "model": "eleven_v4" } },
  "cast": { "mayor": { "name": "Mayor", "preset": "trench-glasses" } },
  "world": { "preset": "suburb", "time": "afternoon",
             "landmarks": { "left": { "kind": "bank", "label": "BANK" }, "right": { "kind": "factory", "label": "WORKS" } },
             "crowd": { "count": 14, "spread": "street", "looks": "mixed", "seed": 7 } },
  "lines": [
    { "who": "narrator", "text": "A small town, early morning.", "focus": "town" },
    { "who": "narrator", "text": "The market opens.", "focus": "mayor" },
    { "who": "mayor", "text": "[calm] Welcome, everyone." }
  ],
  "beats": [
    { "line": 2, "span": [0.2, 0.9], "crowd": "cheer", "share": 0.7 },
    { "line": 3, "span": [0.0, 1.0], "crowd": "scatter", "share": 0.5 },
    { "line": 3, "span": [0.0, 0.6], "crowd": "gather", "toward": "mayor" },
    { "line": 3, "crowd": "look", "toward": "mayor" },
    { "line": 3, "span": [0.0, 1.0], "world": { "time": "dusk" } }
  ],
  "cards": [
    { "at": "line:2", "text": "MARKET DAY", "style": "stamp" },
    { "at": "line:3", "text": "9 AM", "style": "corner", "dur": 4.0 },
    { "at": "line:3+20%", "style": "counter", "from": 1000, "to": 12, "suffix": " stalls", "dur": 2.5 }
  ]
}
```
Field rules:
- `narrator` (optional object): `name` (default "Narrator"), `voice` like a cast voice. When present, `lines[].who` may be `"narrator"`; `narrator` is reserved (not a cast key) and may be a key of `captions.colors`. The narrator is never drawn; its lines are voiced and captioned like any other.
- `cast`: 0 to 3 characters when `narrator` is present (1 to 3 without it). With 0 cast and 0 crowd, `plan` warns ("empty street"). Cast ids matching `x01`-style are reserved for extras.
- `lines[].focus` (optional, narrator lines only; a validation error otherwise): `"town"`, `"crowd"`, `"landmark.left"`, `"landmark.right"` or a cast id. Camera hint for the auto planner (9.3).
- `world.crowd`: `count` 0–30 (default 0), `spread` `street` (sidewalks + road, default) | `sidewalks` | `around` (a loose ring 3–7 m around the cast centre), `looks` `"mixed"` (default) | a preset id | a non-empty list of preset ids, `seed` (default episode seed + 1). `mixed` draws from the presets the cast does not use (all presets if that leaves none), with `build` 0.9–1.1 and `height` 0.92–1.06, top and bottom colours from the world's muted `crowd_colors` minus the cast's top colours, and no two adjacent extras with the same preset and colours. Extras therefore never reuse a protagonist's look.
- `world.landmarks.*.kind` gains `bank` and `factory` (section 3).
- Crowd beats: `{ "line", "span", "crowd": <action>, "share": 0–1, "toward": <cast id> }`. `share` (default 1) picks a seeded subset of the eligible extras (at least one when share > 0). `toward` must be a cast id; it is required for `point` and `look`, optional for `gather`, and not allowed on other beats (`share` and `toward` are rejected unless the beat has `crowd`). Actions:
  - `cheer` (both arms up, small bounces, smile), `shrug` (both forearms palms-up, shoulders lift), `nod`, `laugh`, `point` (arm aims at `toward`), `look` (members turn to face `toward` over a few frames and keep facing it until another turn; the beat is instantaneous in the plan: end = start),
  - `freeze` (the idle breathing clock stops for the span: "time stands still"),
  - `gather` (walk to ring points 1.6–3.5 m around `toward`, or around the cast centre when `toward` is absent; ring points ≥ 0.9 m apart, ≥ 1 m from the cast, never in the camera corridor), `scatter` (walk out to |x| ≥ 16.5, off screen; they stay gone until `return`), `return` (walk back to their home spots; only members that are away take part, so `share` applies to those).
  Movement uses a walk cycle and faces the direction of travel, then turns to `toward` (or the cast centre for `gather`, their original facing for `return`). The span is the walking time: the plan makes it at least distance / 2.2 m·s⁻¹ by moving the end later and warns when it had to (and again when it then runs past the last frame). A crowd beat with no crowd (`count` 0), or with nobody left to act (everyone gone, nobody away for `return`, share 0), is a plan warning, not an error.
- World beats: `{ "line", "span", "world": { "time": "<time preset>" } }` (the object must contain only `time`): lighting and sky crossfade over the span to that time of day, then hold. Several allowed (afternoon → golden → dusk).
- `beats[]` needs exactly one of `gesture`, `face`, `target`, `crowd`, `world`.
- `cards` (top-level list; mux-only, so editing cards never needs a re-render): `at` (cue, same syntax as shots), `text` (required except for `counter`), `style`, `dur` seconds (> 0; default 1.8, `corner` 3.5), `pos` `top|center|bottom` (default `top` for every style), and for `counter` only: `from`, `to` (required numbers), `prefix`, `suffix`, `decimals` (0–4, default 0). Vertical position is the card's anchor as a fraction of the frame height H (defaults; override with `style.captions.card_anchors`):

  | style | top (default) | center | bottom |
  |---|---|---|---|
  | `stamp` | 0.12 | 0.38 | 0.56 |
  | `banner` | 0.14 | 0.36 | 0.56 |
  | `corner` | 0.03 | 0.36 | 0.56 |
  | `counter` | 0.12 | 0.38 | 0.56 |

  Styles (sizes for a 1080 px short side, scaled by `min(W, H) / 1080`):
  - `stamp`: huge word(s) centred horizontally on the anchor, pops 135 % → 100 % in 120 ms with a −4° tilt, yellow `#ffd84a` fill, 10 px black outline, fades out over the last 200 ms. Size 150, shrunk so the text fits 90 % of the width.
  - `banner`: full-width black bar (70 % opacity, height 2 × the font size) centred on the anchor with white text, slides in from the left in 150 ms. Size 64, fitted.
  - `corner`: small tag with a dark box at the left edge (x = 40 px), anchor at its top; stays `dur`. Size 48, not fitted.
  - `counter`: big number centred on the anchor, counting `from` → `to` with an ease-out over the first 75 % of `dur`, then holds; thousands separators, sign before the prefix. White while counting; at the end red `#ff5a4a` when falling, green `#6ee07a` when rising. Size 170, outline 8, fitted to the longer of the `from` and `to` strings.
  Fitting uses 0.58 × font size per glyph (and 1.35× for the stamp pop) against 90 % of the width; cards never wrap. Cards sit in a top band so they stay out of the captions area (the captions occupy the lower part of the frame) and, at the default positions, off the faces of centred close-ups; `center` and `bottom` can cover faces and captions.
  Overlap rules: two cards overlapping in time is an error unless one is `corner` (checked by `set`/validation for numeric cues, and by `plan` for all cues, which exits 2). A card whose start is past the end of the video is an error at `plan`.
  Title interaction: the opening title shows 0 to `style.captions.title_dur` (default 3.2 s). If a non-corner card starts before the title ends, the title is shortened to end 0.1 s before it; if that leaves under 0.8 s, the title is skipped. Both cases print a `plan` warning. `corner` cards never affect the title.

### 9.2 scene.json additions (plan → engine)
```json
{
  "crowd": [ { "id": "x01", "x": 3.1, "y": 5.4, "facing_deg": -20.0, "phase": 0.37, "look": { …full look… } } ],
  "crowd_actions": [
    { "action": "cheer", "start": 300, "end": 420, "ramp": 8, "members": ["x01", "x04"] },
    { "action": "look", "start": 300, "end": 300, "members": ["x01"], "toward": [0.6, 0.0] },
    { "action": "gather", "start": 500, "end": 590, "members": ["x01", "x02"], "toward": [0.0, 0.0], "targets": { "x01": [1.8, 1.2], "x02": [-2.0, 2.4] } }
  ],
  "world_keys": [ { "start": 0, "end": 0, "time": { …resolved afternoon… } }, { "start": 900, "end": 1000, "time": { …resolved dusk… } } ],
  "narrator": { "name": "Narrator" }
}
```
- `toward` in `look`, `point` and `gather` actions is an `[x, y]` point (the cast member's x on y = 0, or the cast centre), not an id. `ramp` (8) appears on `cheer`, `shrug`, `nod`, `laugh`, `point`, `freeze`; movement actions have `targets` instead. A `look` has `end == start`.
- `crowd`, `crowd_actions` and `world_keys` are written when the episode has a narrator, a crowd, or any crowd/world beat (they can be empty lists); `narrator` only when set. A plain v1 episode has none of these keys.
- Crowd placement (plan, seeded, deterministic): min 1.0 m between extras, ≥ 1.5 m from any cast member, never in the camera corridor in front of the cast (y < 0.5 and |x − cast_centre| < 3.5), inside x ∈ [−10, 10], y ∈ [−1.6, 10.5] for `street` (road included), sidewalks (y −1.6…1.3 and 8.8…10.5) only for `sidewalks`. If they do not fit, fewer are placed and `plan` warns. Extras face roughly toward the cast centre ±40° (seeded). Extras are full characters (same builder as cast), with no lip-sync, idle breathing/sway, occasional head turns and blinks.
- Crowd animation (engine): movement is linear in position with an ease-in-out from wherever the member is at `start` to its target by `end`; legs and arms swing in a walk cycle (1.9 steps/s) and the body yaws toward travel, then to the arrival facing. Extras with |x| > 13.5 are scaled to 0 (they are inside the end landmarks or off screen), which is how `scatter` makes them vanish; `crowd` shots ignore them.
- `world_keys`: the first key is always the episode's time at frame 0. The engine keyframes sun energy/colour/angles, sky colours and ambient between a key's end and the next key's start (linear in RGB). Street lamp bulbs add a warm emission that rises as the ambient grey level falls below 0.4 (full strength at 0.25; `dusk` is 0.38, so faint). Lamp glow exists only in scenes with `world_keys`.
- `env` has no entry for the narrator; narrator lines appear in `lines` with `"who": "narrator"`. Captions colour them with `captions.colors.narrator` (default `#ffffff`).
- Audit adds: an extra whose home or `gather` target lies inside a house/landmark footprint; a `cu` on a cast member with an extra within 0.35 m of the camera-to-subject segment at the shot's middle frame.

### 9.3 Shot planner additions
- Narrator lines are "b-roll": nobody is talking on screen. Each narrator line opens on a shot chosen in this order:
  1. `focus: "town"` → `overhead`. `focus: "crowd"` → `crowd` (`overhead` if there is no crowd).
  2. `focus` = cast id → `cu` on that character if the line has a gesture/face beat for it or the cast has fewer than 2 members, else `two`.
  3. `focus` = `landmark.*` → `landmark_wide` with that target.
  4. No focus: a line with a crowd beat (and a crowd) → `crowd`; a line with a world beat → `overhead` or `wide` (seeded); otherwise a seeded rotation over the available types (`overhead`, `wide`, `crowd` if there is a crowd, `two` if cast ≥ 2), skipping the previous shot's type.
  Scale beats on a landmark still force a landmark shot (rule 5), which for a narrator line is `landmark_wide`.
- Long narrator lines split at `max_len` as in rule 3, cycling `crowd` → `wide` → `overhead` → `two` (those available) instead of ots/cu (no `react`).
- New shot types (engine defaults when lens/fstop/push are null):
  - `crowd`: plan writes `pos`, `look`, `pos_end`: the camera 9 m back (y − 9) and 4.5 m up, aimed at the centroid of the visible extras (|x| ≤ 13.5) at the shot's middle frame (the cast centre / y 3 if none), look height 0.9, lateral dolly 1.5 m, lens 30, f/8.
  - `overhead`: high three-quarter view down the middle of the street (about 10 m of it; landmarks out of frame), from (cast centre − 4, −6, 15) looking at (cast centre, 5, 0), slow push 2 m, lens 32, f/11 (the "model town" look).
- Rule 1 (establishing wide) still applies, but when line 1 is a narrator line with no focus (or `focus: "town"`), the opening shot is `overhead`, not `wide`.

### 9.4 Mux additions
- Cards are rendered as ASS events in `captions.ass` (styles `CardStamp`, `CardBanner`, `CardCorner`, `CardCounter`, all `Layer` 2 above captions; the banner's bar is a separate drawing event). Counter events are emitted every 2 frames with the interpolated value. Text is escaped like captions.
- Narrator captions use `captions.colors.narrator` (default `#ffffff`) and the same chunking. Other cast colours default to the first three of `#ffffff`, `#ffe27a`, `#9fe8ff` in cast order.
- Cards are mux-only: changing them must not change scene.json (so no re-render, and the segment keys stay green). `stickman mux` regenerates `captions.ass` through `plan`.

## 10. v3: the asset library (sets, props, effects) and story blocking

Goal: episodes are not limited to one street with a few people. Each episode can use any number of **sets** (places: a street, a teleporter hall, an airport gate, a plane cabin, a forum, a server room…), cast members move between them (cut to a new place, walk to a mark, sit), and **effects** show what the narration says (a teleport scan, a dissolve). Sets, props and effects live in a **library** that grows with every episode: an asset made for one video is reusable by any later video, and the engine never needs editing to add one.

Compatibility: everything is optional and additive. An episode with no `world.sets`, no `blocking` and no `set` on shots renders exactly as v2 (same scene.json, same pixels, within EEVEE noise).

### 10.1 Library layout and asset contract
```
library/
  sets/<id>/asset.json   sets/<id>/build.py      # a place
  props/<id>/asset.json  props/<id>/build.py     # an object, also usable inside sets (booth, plane, landmark_civic…)
  effects/<id>/asset.json effects/<id>/effect.py # an animation applied to a character or prop over a span
```
- `<id>`: slug `[a-z0-9][a-z0-9_]{0,47}`, unique across all kinds. Extra library roots may be added with the env var `STICKMAN_LIBRARY_PATH` (`:`-separated directories with the same layout; later roots cannot shadow an id that already exists, that is an error), so private assets can live outside the repo.
- `asset.json` (validated by `stickman library check` and by the test suite):
  ```json
  { "id": "teleporter_hall", "kind": "set", "version": 1,
    "label": "Teleporter hall: one booth, a city backdrop through the glass wall",
    "tags": ["sci-fi", "travel", "interior"],
    "params": { "backdrop": { "type": "enum", "values": ["civic", "tower", "none"], "default": "none", "doc": "landmark seen through the glass" },
                "label":    { "type": "str", "default": "", "doc": "text on the backdrop landmark" },
                "accent":   { "type": "color", "default": "#5fd3e6" } },
    "marks": { "booth_inside": "inside the booth, facing out", "booth_front": "1.6 m in front of the booth door, facing it", "booth_exit": "…", "booth_side": "…", "entry_a": "…", "entry_b": "…" },
    "cams":  { "establish": "wide three-quarter view of the hall", "booth": "front view of the booth door" },
    "street": false }
  ```
  `kind` is `set` | `prop` | `effect`. Effects may set `"reveals": true` or `"hides": true` (not both) to say they leave a hidden character visible, or a visible one hidden. Param `type`: `str`, `int`, `float` (optional `min`/`max`), `bool`, `color` (`#rrggbb`), `enum` (`values`). Every param has a `default`. `marks` and `cams` (sets only; props may declare `marks` too, e.g. a seat) are name → one-line description; the build must return exactly these names (the engine warns on a missing or extra one). A set must declare a cam named `establish`.
- `build.py` (sets and props): `def build(ctx, root, params) -> dict`. It creates geometry parented to `root` (an empty at the asset's origin; +Y is "into the scene", the camera usually looks from −Y; units are metres; ground at z = 0) and returns `{"marks": {name: {"pos": [x, y, z], "facing_deg": f}}, "cams": {name: {"pos": [x, y, z], "look": [x, y, z], "lens": mm}}, "parts": {name: blender_object}}`, all coordinates local to `root`. `parts` are optional named sub-objects that effects or scale beats may animate (e.g. `door`, `glow`). `facing_deg` follows the cast convention (0 = facing the camera at −Y, positive = turned toward +X).
- `effect.py`: `def apply(ctx, target, start, end, params)`; `target` is the character's root object dict (cast) or a prop/set part object; `start`/`end` are frames. It keyframes whatever it needs (visibility, scale, an added emissive object parented to the target, colour) and leaves the target as it should stay after `end` (e.g. `teleport_out` leaves the character hidden; `teleport_in` leaves it visible).
- `ctx` (built by the engine, the only API an asset may use besides `bpy`, `bmesh`, `math`, `random`, `mathutils`): `obj, empty, box, cylinder, prism, lathe, torus, ellipsoid, text` (the engine's geometry helpers, same signatures), `toon, flat, env, cloth, ink_flat` (materials), `hexc, shade`, `P` (the episode palette dict), `kf(ob, path, frame, value)`, `prop(id, parent, loc=(0,0,0), rot_deg=0, params={}) -> result dict` (build another library prop inside this asset), `figure(parent, loc, facing_deg, seed, pose="stand"|"sit") -> joints` (a static background stick figure with a seeded crowd look: passengers, a queue), `rng` (a `random.Random` seeded from the episode seed and the set id), `fps`, `warn(msg)`, `Vector`. Assets never read files, the network or the scene JSON.
- The street of v1/v2 becomes the library set `street` (houses, trees, lamps, road, the two end landmarks, the crowd lives here) and the seven landmark builders become props `landmark_<kind>` (`landmark_hospital` … `landmark_factory`, params `label`, `color`, `w`, `d`, `h`). The engine keeps only sky, sun, characters, cameras, crowd animation and the library loader. `street` takes the plan's layout dict as its params (`asset.json` declares one param `layout` of type `object`, the only place `object` is allowed) and declares `"street": true`; it alone supports the v2 street shot types and the crowd.

### 10.2 episode.json additions
```json
{
  "world": { "time": "afternoon", "landmarks": { … }, "crowd": { … },
             "sets": { "hall":  { "use": "teleporter_hall", "params": { "backdrop": "civic", "label": "NORTH" } },
                       "gate":  { "use": "airport_gate",    "params": { "board_rows": "GATE A  7H  BOARDING" } },
                       "cabin": { "use": "plane_cabin" } } },
  "blocking": [
    { "at": "line:2",      "place": { "ann": "gate.board" } },
    { "at": "line:2+10%",  "walk":  { "ann": "gate.window" }, "dur": 1.4 },
    { "at": "line:2+45%",  "effect": "teleport_out", "on": "ann", "dur": 0.9 },
    { "at": "line:2+60%",  "place": { "ann": "hall.booth_inside" }, "effect": "teleport_in", "on": "ann", "dur": 0.9 },
    { "at": "line:3+40%",  "place": { "bob": "gate.seat_1" }, "pose": { "bob": "sit" } },
    { "at": "line:4",      "place": { "ann": "street.home", "bob": "street.home" }, "pose": { "bob": "stand" } }
  ],
  "shots": [ { "at": "line:2", "type": "set", "set": "gate", "cam": "board" }, { "at": "line:3+40%", "type": "set", "set": "hall" }, … ]
}
```
- `world.sets`: id → `{ "use": <library set id>, "params": {…} }`. Set ids are slugs; `street` is reserved and always exists (it is the v2 street, built from `world.preset`/`landmarks`/`crowd` as before; `use` may not be `street` for another id). `params` are checked against the asset's declared params (unknown key, wrong type, enum value, colour, range → validation error naming the asset and param); missing params take their defaults.
- `blocking` (top-level list, optional): each entry has `at` (cue, same syntax as shots) and at least one of `place`, `walk`, `pose`, `effect`:
  - `place`: cast id → `"<set>.<mark>"`, `"street.home"` (the cast member's v2 spot) or `null` (hidden, off stage). Instant: meant to happen on a cut. The character takes the mark's position and facing.
  - `walk`: cast id → `"<set>.<mark>"` in the set the character is already in (another set is an error), over `dur` seconds (required with `walk`, > 0). Walk cycle as the crowd (§9.2), turning to the travel direction, then to the mark's facing over the last 0.3 s. `plan` warns when `dur` is shorter than distance / 1.8 m·s⁻¹.
  - `pose`: cast id → `stand` | `sit`. `sit` lowers the hip joints to 0.535 m (seat top at ~0.47 m, feet flat on the floor), thighs forward, shins down; gestures and faces still play. Applies from `at` (instant).
  - `effect` + `on` (cast id) + `dur` (> 0) + optional `params`: a library effect over `[at, at + dur]`.
  - Every cast member starts at `street.home`, standing, visible.
  - Visibility (one timeline per cast member, built by `plan`, applied by the engine as root-scale keys with CONSTANT interpolation; hidden = scale 0, visible = the character's height factor, also stored on the root as the custom property `base_scale` so effects can restore it):
    - `place` to a mark makes the character visible at `at`, unless the same entry also starts an effect with `"reveals": true` on them: then they stay hidden until the effect reveals them.
    - `place` to `null` hides them at `at`.
    - An effect whose asset.json has `"reveals": true` (e.g. `teleport_in`) hides the character just before its start (if visible) and they count as visible from its end; one with `"hides": true` (e.g. `teleport_out`) counts as hidden from its end. Inside an effect span the engine adds no scale keys of its own for that character: the effect owns the root `scale` channel there.
    - `walk`, `pose` or a non-revealing effect on a character that is hidden at that moment is a validation error. Entries are applied in cue order; two entries at the same frame apply in list order.
  Validation errors: unknown set or mark (marks come from asset.json), unknown cast id, `walk` across sets, a hidden character given `walk`/`pose`/`effect` (other than `teleport_in`-style effects which may reveal: an effect's asset.json may declare `"reveals": true`), unknown effect, `dur` missing.
- `shots[]` gains `set` (a set id) and `cam` (a cam name of that set), and the new type `set`:
  - `type: "set"`: the set's named camera (`cam`, default `establish`), static unless `push` is given (then a slow push of `push` metres toward the look point). Valid in any set including `street` (whose `establish` is the v2 `wide`).
  - Other types (`cu`, `ots`, `two`, `wide`, `react`) frame the cast members who are **in the shot's set at the shot's middle frame**, using their positions at that frame (a cast member mid-walk is framed where they are mid-shot; the camera does not follow). `set` on such a shot is optional: when absent it is the set of `on` (or of the first visible cast member) at the shot's start.
  - `landmark`, `landmark_wide`, `crowd`, `overhead` are street-only: a shot of these types whose set is not `street` is a validation error (explicit shots) or is replaced by `type: "set"` (auto planner).
- The auto shot planner (`shots: "auto"`): after planning as v2, every blocking entry with a `place` that moves a cast member into a different set inserts a cut at that cue to `type: "set"` of the new set (at least `min_len`), and every non-street shot type is resolved as above. An explicit shot list gives exact control of which set and cam each cut uses.
- A narrator line's `focus` also accepts `"set:<set id>"` or `"set:<set id>.<cam>"`: the line opens on a `type: "set"` shot of that set (cam default `establish`); set and cam are validated.
- Implementation notes: "uses sets" also holds when an explicit shot has `type: "set"`/`set`/`cam` or a line has a `set:` focus (then `sets` has only the street, `blocking` is empty). `push` is only valid on `type: "set"` shots. An unknown cam is a validation error (explicit `set` + `cam`). Mark distances are only known to the engine, so the "walk too short" warning (`dur` < distance / 1.8 m/s) is printed by the engine at render time (`WARN: blocking: …`), not by `plan`. A `pose` persists across `place` until the next `pose`. Cue order across lines and seconds needs the real timeline, so `validate`/`set` skip the order-dependent blocking checks (walk across sets, hidden character) when any blocking cue is numeric seconds; `plan` re-checks everything and exits 2. In the auto planner, street-only shot types without a subject follow the cast: when no visible cast member is in the street they become `set` shots of the first visible member's set; an inserted set cut is only dropped when it would run shorter than about 0.6 s.

### 10.3 scene.json additions (plan → engine)
```json
{ "sets": [ { "id": "street", "use": "street", "origin": [0, 0, 0], "params": { "layout": { … }, "landmarks": { … } } },
            { "id": "gate", "use": "airport_gate", "origin": [1000, 0, 0], "params": { … all params resolved … } } ],
  "blocking": [ { "frame": 150, "place": { "ann": ["gate", "board"] } },
                { "frame": 160, "walk": { "ann": ["gate", "window"] }, "end": 194 },
                { "frame": 190, "effect": "teleport_out", "on": "ann", "end": 212, "params": {} },
                { "frame": 300, "pose": { "bob": "sit" } } ],
  "shots": [ { "start": 150, "end": 200, "type": "set", "set": "gate", "cam": "board", … } ] }
```
- `sets` lists `street` first, then the episode sets in `world.sets` order; set k is placed at origin `[1000 * k, 0, 0]` (far enough that no camera sees another set; the sky and sun are shared, so every set has the episode's time of day). `sets`, `blocking` and the shot `set`/`cam` keys are written only when the episode uses `world.sets` or `blocking` (a v2 episode's scene.json is unchanged); when written, every shot has `set`. `plan` also writes `visibility` (`{cast id: [[frame, 0|1], …]}`, the CONSTANT scale keys outside effect spans, already resolved from the rules in §10.2) and, on each shot, `cast` (the cast ids framed: present in the shot's set at its middle frame); a `type: "set"` shot always carries `cam`.
- The engine resolves marks and cams from the build results (local → world by adding the origin), keyframes the cast's root location/rotation with CONSTANT interpolation for `place`, the walk with the crowd walk cycle, `pose` as a held pose layer, hidden as scale 0 (like scattered extras), and calls the effect's `apply`.

### 10.4 CLI
- `stickman library list [--kind set|prop|effect] [--tag t]`: id, kind, label, tags, one per line.
- `stickman library show <id>`: asset.json pretty-printed with params, marks and cams.
- `stickman library new <kind> <id> [--label "…"]`: scaffolds `library/<kind>s/<id>/asset.json` and `build.py`/`effect.py` from a commented template that builds a working placeholder (a floor and one mark for sets; a box for props; a scale pop for effects). Refuses to overwrite.
- `stickman library check`: validates every asset.json (schema above, unique ids, `establish` cam on sets, defaults valid for their types) and imports every build file (no Blender needed: the import must not touch `bpy` at module level). Exit 2 on any problem.
- `stickman library preview <id> [--params '{…}'] [--out file.png] [--cam name]`: renders a still (1080×1920, EEVEE, `afternoon`) of the asset alone: sets from each declared cam (one PNG per cam, `<id>__<cam>.png`, default into `./library-previews/`), with every mark drawn as a small cone pointing along its facing plus a stand-in stick figure on the first two marks; props from a three-quarter camera fitted to their bounding box; effects applied to a stand-in figure, 4 frames across the span tiled into one PNG. This is how an asset is checked before an episode uses it.

### 10.5 Growing the library (rules for anyone adding assets)
- Add an asset when a story needs a place or object the library lacks; build it generically (params for anything episode-specific: labels, colours, counts) so the next episode can reuse it. Never hard-code episode text in a build.
- Same look as the rest: toon/flat materials from `ctx`, the palette, chunky readable shapes, no textures or downloaded models; outlines like the street's (`outline=` on `ctx.obj`).
- Scale: characters are about 1.75 m tall; doors ≥ 2.1 m; seats 0.47 m high.
- Keep it cheap: a set should render a still in under ~10 s at final quality.
- Every new asset gets a preview checked by eye and passes `stickman library check`; the test suite runs `check` on the whole library.

## 11. Schema 2: the explicit contract (v4)

Goal: a program (not a person) can write the episode file, check it against the engine's own tables, and read back what the engine did. A file with no `engine` block is **schema 1** and behaves exactly as sections 2 to 10 say (v1, v2 and v3 scene.json and pixels are unchanged). The engine version is `stickman_shorts.__version__` (4.0.0).

### 11.1 The file
```json
{
  "engine": { "schema": 2, "requires": "4.0.0", "seed": 3 },
  "assets": { "street": 1, "teleporter_hall": 1 },
  "output": { "profiles": { "animatic": { "width": 540, "height": 960, "samples": 4 } } },
  "cast": { "ann": { "name": "Ann", "acting": { "talk_arms": 0.6, "blink_interval": [3, 6] } } },
  "lines": [ { "who": "ann", "text": "Twenty twenty six.", "display": "2026.", "pause_after": 0.8, "id": "open" } ],
  "shots": [ { "at": 0, "type": "wide" }, { "at": "line:1", "type": "cu", "on": "ann" } ]
}
```
- `engine.schema` must be `2` (this engine reads 1 and 2). `engine.requires` is the oldest engine version that can run the file (`4.0` or `4.0.0`); a newer requirement is a validation error that says to update the checkout. `engine.seed` is the episode seed (a top-level `seed` may stay only if equal). `assets`, `output` and `engine` exist only in schema 2 (in schema 1 they are errors with the fix).
- **Explicit shots**: `shots` must be a list. `"auto"` or a missing `shots` is an error with a fix hint (the list of shot types and an example). The planner is not used.
- **Inert acting**: `style.acting.talk_arms`, `talk_body` and `listen_nod` default to `0` (characters stand still unless the file asks); `blink_interval` stays `[2.4, 5.0]` (natural blinking is not taste). Any `style.acting` value in the file overrides. `scene.json` carries **all four** resolved `style.acting` values in schema 2 (schema 1 keeps writing only the ones that differ from section 2.1's defaults, so older scenes are unchanged).
- `cast.<id>.acting` (also schema 1): `{talk_arms, talk_body, listen_nod, blink_interval}` with the same rules as `style.acting`; overrides the style for that character. `scene.json` writes it as `cast[i].acting` (only the keys given, only when given); the engine merges style, then character.
- `lines[].display` (also schema 1): caption text instead of `text` (`"2026"` for the spoken `"twenty twenty six"`); chunked and styled like any caption. `lines[].pause_after` (also schema 1): seconds of silence after the line, overriding `audio.gap` for it (the same as `gap_after`; giving both is an error). The last line's silence is still `audio.tail`. `lines[].id` (also schema 1): a unique `[A-Za-z0-9][A-Za-z0-9_-]{0,31}` name; without it a line is `L01`, `L02`... by its 1-based order. `timeline.json` carries `display` on lines that have one.
- `assets`: asset id -> integer version. Every pin must name a library asset whose `version` equals it, else `assets.<id>: pinned version 2 but the library has version 3 of <id>`. `validate` warns about library assets the file uses (the street, `world.sets[].use`, `blocking[].effect`) that are not pinned.
- `output.profiles`: `final`, `draft`, `animatic`, `still`, each `{width, height, fps, samples, dof}` (all optional; even sizes >= 16). Defaults are derived from `format` and `render.samples`: `final` = format size, `render.samples` (24), dof on; `draft` = half size, 8 samples, no dof (what `--draft` and `render.quality: draft` always did); `animatic` = half size, 4 samples, no dof; `still` = `final`. Rules: a profile keeps the format's aspect ratio (captions and cards are laid out for it); `final` and `draft` `fps` must equal the episode `fps` (frames come from the audio timeline; `animatic` may differ, it only sets the video frame rate). `render` and `stills` use `final`, `--draft` uses `draft`; `still --profile` and `animatic` use the named profile without rewriting `scene.json`, so rendered frames stay valid.

### 11.2 `stickman caps [--json]`
Prints one JSON object built from the same tables the validator uses (no hand-kept list): `engine_version`, `schemas`, `episode_fields`, `schema2_fields`, `engine_fields`, `formats` (size), `output` (profile names, fields, per-format defaults), `shot_types` (each with `needs_on`, `needs_target`, `needs_set`, `street_only`), `shot_fields`, `cues` (syntax examples), `transitions` (`["cut"]`), `blocking` (kinds, fields, poses), `gestures`, `face` (key -> min, max), `crowd` (actions, spreads), `cards` (styles, positions, fields), `captions.styles`, `grades`, `ambience`, `focus` (kinds, plus `<cast id>` and `set:<set id>[.<cam>]`), `line_fields`, `acting` (keys, schema 2 defaults), `world` (presets with times, times, landmark kinds with colours), `style` (`"group.key"` -> `{type, default, enum?, min?, max?, min_exclusive?}`), `presets` (`characters` with label and look; `looks` with defaults, enums, colour keys, ranges) and `assets` (every library asset: `id`, `kind`, `version`, `label`, `tags`, `params` with `type`, `default`, `enum`, `min`, `max`, `doc`, `marks`, `cams`, `reveals`, `hides`, `street`). Without `--json` it prints a one-line-per-section overview. A test checks that every enum the validator accepts is listed.

### 11.3 `stickman validate <dir> [--json]`
Runs the whole config validation (`config.validate`: every rule of sections 2 to 11, library pins and params included) without audio. `--json` prints `{"ok": bool, "errors": [{"path", "message", "fix"}], "warnings": [{"path", "message", "fix"}]}`; `path` is the field path (`lines[3].who`), `fix` the text after the message's `->` or, when there is none, the generic edit command. Exit 0 when `ok`, else 2. An unreadable or non-JSON file is one error with `path` `(file)`. `lines` still validates as a side effect and prints the audio status; `validate` is the canonical check.

### 11.4 `still` and `animatic`
- `still <dir> --at CUE`: cue syntax of section 2 (`line:3+40%`, seconds...). One frame, the camera of the shot that holds it, rendered by the engine mode `frames` at the chosen profile. Past the end of the video is an error.
- `animatic <dir> [--ids]`: `animatic.segments` cuts every shot into holds: one hold per shot, and a long shot gets a new hold every 4 s (a last step under 1 s joins the previous). Each hold shows the frame at 60 % of its span (so a one-hold shot is exactly the `stills` frame); the holds tile the timeline, so their lengths sum to the video length. The stills are rendered at the `animatic` profile (engine mode `frames`), joined with ffmpeg's concat demuxer, and the video gets the same audio mix as `mux` (`audio.mix_args` with the two-pass loudnorm), the `captions.ass` plan wrote (captions, title, cards) and no grade. H.264 crf 24, `veryfast`. `--ids` appends to a copy (`build/animatic.ass`) an event every 0.1 s in the top-right corner: the current line id (the id of the line whose start is the latest at or before the frame; `--` before the first line) and the timecode `MM:SS.d`. Measured: a 68 s, 23-shot episode (25 stills at 540x960, 4 samples) takes about 21 s.

### 11.5 `resolve` and `resolved.json`
`resolve` runs the engine mode `resolve` (it builds the scene, evaluates the animation, renders nothing) and writes `build/resolved.json`; `stills` writes the same file as a by-product (`render` does not). Frame coordinates are normalized to the frame, origin top-left, y down; boxes are `[x0, y0, x1, y1]`, unclipped (values may leave 0..1).
```json
{ "version": 1, "fps": 24, "frames": 1629, "width": 1080, "height": 1920,
  "shots": [ { "id": "S03_cu", "type": "cu", "set": "hall", "on": "ann", "start": 279, "end": 317,
               "camera": { "location": [2000.43, 1.46, 1.43], "aim": [2000.0, 3.7, 1.35], "lens": 50.0 },
               "samples": [ { "frame": 279, "camera": { "location": [..], "aim": [..], "lens": 50.0 },
                              "cast": { "ann": { "set": "hall", "visible": true, "head_box": [0.26, 0.23, 0.74, 0.51],
                                                  "body_box": [0.2, 0.21, 0.84, 1.43], "on_screen": 0.65, "facing_yaw_deg": -11.0,
                                                  "gesture": null, "pose": "stand" } } } ] } ] }
```
- `samples`: every 6th frame counted from the shot's first frame, plus the shot's last frame. The shot-level `camera` is the camera at the first frame.
- `camera`: world position of the camera object, the aim point (the Track-To target the camera looks at) and the lens in mm, at that frame. A shot's camera may move (push, dolly), so each sample has its own.
- Per cast member (extras and the narrator are not listed; every cast id appears in every sample): `set` the set id the figure stands in (the nearest set origin); `visible` false when hidden by blocking (scale 0; the boxes are then `null`, `on_screen` 0, `facing_yaw_deg` null); `head_box` the projection of the head sphere's camera-aligned bounds (a square of the head radius around the head joint; hats are not included); `body_box` the projection of the whole figure (extreme points of every mesh: body, limbs, hat, hair); both are `null` when nothing is in front of the camera, and a box partly behind the camera is built from the points in front of it only; `on_screen` the fraction of `body_box`'s area inside the frame (0 to 1); `facing_yaw_deg` the angle between the character's facing and the direction to the camera, 0 = faces the camera, +90 = faces frame right, -90 = frame left, +-180 = back to the camera; `gesture` the name of the gesture beat active at that frame (the latest started if several) or `null`; `pose` `stand` or `sit`. A character in another set than the shot's is still listed (`set` tells), with `on_screen` 0 in practice.

### 11.6 Engine modes
`blender -b --factory-startup -P blender/engine.py -- <scene.json> frames <spec.json>` renders `spec.frames = [[frame, "out.png"], ...]` (each with the camera of the shot holding the frame; optional `width`, `height`, `samples`, `dof` override `render.*`); `... resolve [out.json]` writes the report of 11.5 (default `resolved.json` beside `stills_dir`; `stills` mode writes it too, `render` does not). Modes `stills`, `render` and `lineup` are as in section 8. `... digest A-B STEP OUT.json` (a development tool for `tests/fuzz_cache.py`) builds the scene, and for every STEP-th frame of A..B sets the frame (the timeline markers then select the camera, as in a render) and writes `{frame: {o, c, l, w, s, d}}` (sha1 hashes of: `o` the evaluated object matrices, text and shape keys of the objects shown; `c` the camera the markers select at that frame: matrix, lens, depth of field; `l` the lights; `w` the animated world and material node values; `s` the static content, per object its type, vertex count, two bounding-box corners and material base colours, a coarse check only: full static content is covered by the cache key through the engine, library and asset hashes; `d` all of them); it renders nothing.

### 11.7 `build/render_manifest.json`
Written by `render` (after the frames are checked) and `mux`; the last writer wins and `stage` says which. `scene_sha256` and `build/scene.json` are the source of truth for the resolved style (acting) and profile values: the other hashes only say which inputs produced it. Fields: `stage` (`render` or `mux`), `frames` (`"all"`, or `"A-B"` for `render --frames A-B`, which is a partial render), `engine_files_sha256` (`blender/*.py`), `blender_python`, `library_sha256` (asset id -> sha256 over the asset folder's files, sorted relative path and bytes, for every listed asset), `episode_sha256`, `timeline_sha256`, `presets_sha256`, `created` (UTC), `engine` (`version`, and `commit` and `dirty` when the engine folder is a git checkout, else `null`), `blender`, `ffmpeg` (first line of each tool's version output, `"unknown"` when missing), `gpu` (`nvidia-smi` name, else `"unknown"`), `assets` (`[{id, version}]` for the street, its two landmark props, every `world.sets[].use` and every `blocking[].effect`; props a set's builder places are included when `build.py` names them as a literal `ctx.prop("id"` call, or as `landmark_<backdrop>` through a `backdrop` param; ids built any other way are missed), `inputs` (`audio`: episode-relative clip path -> sha256 for every line; `music`: `{file, sha256}` or `null`; `ambience`: `{preset, file: null}` (synthetic); `fonts`: `[{family, resolved, file, sha256}]` for the caption/card font fontconfig picked), `scene_sha256` (of `build/scene.json`) and `profile` (`name`, `width`, `height`, `fps`, `samples`, `dof`). When the episode has `graphics`, also a `graphics` block (section 12.5): Chrome version, template hashes, font and image sha256 with licence.

### 11.8 Segments: cached, resumable, parallel rendering (long videos)
Goal: a 4 to 20 minute video is rendered in pieces that are cached, re-rendered independently, resumable after a crash, and together identical to one full render (the determinism paragraph of section 8 says why).

**episode.json.** Optional top-level `segments: [{"id": "s01", "at": 0}, {"id": "s02", "at": "line:8"}, ...]`, valid in schema 1 and schema 2 (it controls caching only, with one exception: in a scene with extras, declaring `segments` for the first time changes the timing of their head turns, because turns then draw from their own random stream (section 8); after that, which segments you choose, and moving their boundaries, do not change the picture beyond the GPU edge-pixel noise measured in section 8). `at` is a cue (section 2). The first segment starts at 0, each ends where the next starts, the last ends at the last frame. `id`: unique slug `[a-z0-9][a-z0-9_-]{0,31}` (it names `build/segments/<id>.json`). Errors: not a non-empty list, unknown field, bad or duplicate id, first `at` not `0`, cues not in time order (checked by `validate` when no cue is in seconds, else by `plan`), a cue past the last frame (`plan`). Without `segments` (any schema) there is one implicit segment `all` over the whole video.

**scene.json.** When `segments` is declared, `plan` writes `"segments": [{"id", "start", "end", "entry_state"}]` (frame range inclusive, resolved). Without it the key is absent and scene.json is byte-identical to before. `entry_state` is a record for cache keys and debugging; the engine ignores it (it computes the same things from the full timeline):
- `frame`: the segment's first frame; `cast.<id>`: `set`, `visible`, `pose`, `position` (`mark`: the last `place`/`walk` target as `<set>.<mark>`, `street.home` before any; `from` the previous mark while a walk is in progress; `x` for `street.home`), `facing_deg` (for `street.home`; any other mark sets its own facing), `gesture` (the gesture beat active at that frame, else `null`);
- `time_of_day`: the active `world_keys` entry's time (`from`: the previous one's while it blends), `props`: scale of every prop target, `crowd`: every extra's position, `crowd_freezes`: the `[start, end]` spans of `freeze` actions before the frame (the extras' idle clocks stopped during them), `shot`: `{id, type, set, cam}` of the shot holding the frame;
- `shot_mids`: for every shot shown in the segment whose middle frame lies outside it, the same state at that middle frame (shot framing is computed there).

**Cache key.** `sha256` of the canonical JSON (sorted keys) of:
1. *global*: scene.json `version`, `seed`, `world` (preset, time, palette, landmarks, layout), `cast` (looks, acting), `sets`, `style`, `crowd` (the extras and their homes) and `render.{width, height, fps, samples, dof}` (not the frame count or directories, and not `narrator` or `render.quality`: the engine never reads them);
2. the segment's `[start, end]` and its `entry_state`;
3. every timed entry overlapping `[start - 2 s, end + 2 s]` (2 s = anticipation, settle, easing and the engine's +-10 frame talk window): `shots`, `blocking` (frame to end), `gestures`, `faces`; `world_keys` (plus the first one after the window: the sky is keyed at transitions and Blender interpolates up to the next key); per `props` target and per `visibility` cast id the keys inside that window plus the last key before it (props also the first key after: their scale ramps linearly); `env` (the per-frame speech levels) for that window plus 10 frames;
4. **history that the window cannot see**: every `crowd_actions` entry that starts at or before the window's end (an extra's walk start, its yaw after `look`/`gather`/`return`, and the idle clock that stops during `freeze` all accumulate from frame 0, so any earlier change to an extra's action, members or target changes every later key); the frames of `blocking` `place`/`pose` cuts that fall inside a `freeze` span (a cut adds a keyed frame and the freeze clock counts keyed frames); and, for every shot shown in the segment whose middle frame lies outside the window (set shots and crowd shots are framed from where everybody stands at the middle frame), the `blocking` entries within 2 s of that middle frame and every crowd action up to it;
5. the engine inputs: sha256 over `blender/*.py` (names and bytes), over `stickman_shorts/library.py` (the index `library_rt` imports into Blender), over `presets/*.json` (the engine reads `characters.json` and `worlds.json`), over the label font file the engine loads (`BOLD` in `engine.py`), over every library asset folder the episode uses (`manifest.asset_ids`, the same hash as `render_manifest.json`; props built under a dynamic id are missed, as there), and the first line of `blender --version`.
Edits to anything else (a line elsewhere, a gesture three segments away, captions, cards, audio) leave the key unchanged. Changing the profile, seed, a look, the world or an engine input changes every key. Limit: the window is time based; a cause more than 2 s outside a segment reaches it only through items 4 and the entry state. `tests/fuzz_cache.py` (a development tool, not in the default suite, needs Blender) checks this claim against the engine: engine mode `digest A-B STEP OUT.json` (section 11.6) hashes the evaluated state that determines pixels at sampled frames without rendering, and the fuzzer applies seeded random edits of every edit type to a fixture episode (`tests/fixtures/fuzz`) and asserts that every segment whose key did not change has identical digests.

**Records.** `build/segments/<id>.json` (written through a temp file and `os.replace`): `{"key", "frames": [a, b], "complete": bool, "rendered_at"}`; frames stay in `build/frames/f_####.png`. `render` writes the record with `complete: false` before it starts a new or changed segment (a resumed segment, or a `--frames` range with the current key, keeps its record until the end of the run) and `true` once every frame of the range passes the integrity check (PNG signature and final IEND chunk), also for segments finished by other workers when one worker fails. Records of segments that no longer exist are removed.

**`render` decision per segment** (`segments.decide`, a pure function): no record, a different key or `--force` -> delete its frames and render all of them; same key -> render only the frames that are missing or truncated (`resuming`: crash recovery); same key, nothing missing, record incomplete (killed after the last frame) -> `finalize`: mark complete after the integrity check; same key, nothing missing, complete -> `up to date, skipped`. The frames to render of all segments are merged into contiguous ranges; each range is one Blender process (`render A-B`), so neighbouring dirty segments share one process. `--frames A-B` renders exactly that range (its segments are keyed as above) and deletes nothing outside it: a segment it covers only in part stays incomplete until all its frames are present with the current key (the next plain `render` finishes it), except that a segment with no record or another key has all its frames deleted first, as they are stale. `--workers N` cuts the ranges into pieces of about total/N frames and runs at most N Blender processes at once (`blender.<k>.log` each; only the first writes `scene.blend`: the others set `STICKMAN_NO_BLEND=1`). After rendering, frames that fail the integrity check are deleted and rendered once more; if some remain, or a worker fails, the exit is 1, the error shows the free disk space (a full disk truncates PNGs) and the affected segments stay incomplete.

**One render per episode.** `render` holds an exclusive non-blocking `flock` on `build/.render.lock`; a second `render` of the same episode exits 1 saying so. On Linux the engine arms `PR_SET_PDEATHSIG` (SIGKILL) at its start, when the CLI passes its pid in `STICKMAN_PARENT_PID` (and exits if that parent is already gone), so a killed `stickman` leaves no Blender behind that could overwrite frames a later render records as good.

**Staleness at mux and thumb.** `mux` and `thumb` always compute every segment's current key. With records in `build/segments/` they refuse (exit 1, with the `stickman render` command) when any segment's record is missing, incomplete or has another key. With no records they refuse too, unless an older `build/frames/.scene_sha` marker matches the current scene.json exactly.

**Render-time budget** (draft and final profile of the 67.9 s, 1629 frame, 23 shot episode with 12 extras and 4 sets, 1080x1920, RTX 3060 12 GB, Blender 5.0.1, one Blender process; measured by `stickman render`, so it includes starting Blender and building the scene):
| profile | workers | measured, 1629 frames (67.9 s) | s/frame | peak GPU memory (desktop idle 1.6 GB) | scaled to 6 min 16:9 (8640 frames) |
|---|---|---|---|---|---|
| draft (540x960, 8 samples, no dof) | 1 | 200 s | 0.123 | 2.6 GB | 18 min |
| draft | 2 | 143 s | 0.088 | 3.7 GB | 13 min |
| final (1080x1920, 24 samples, dof) | 1 | 589 s | 0.362 | 3.8 GB | 52 min |
| final | 2 | 419 s | 0.257 | 4.1 GB | 37 min |

The first four columns are measured (one run each, `render --force`, segments s01 to s03 rendered as one merged range per process, no other GPU load; run-to-run spread is about 10 to 15 %: another draft run took 230 s). The last column is scaled: 1920x1080 has the same pixel count as 1080x1920, so the final cost per frame is taken as equal (not measured at 16:9); the scene of the benchmark has 12 extras and 4 sets, a plainer street is somewhat cheaper. `--workers 2` was 1.4 times faster at both profiles and used about 1 GB more GPU memory per extra process; the default stays 1 (the gain depends on CPU cores and GPU, and the GPU is already 94 % busy at final) and `--workers 2` is the recommended setting on a 12 GB card. Starting Blender and building the scene costs a few seconds per process (a one-frame render took 8.5 s in all). Per-segment re-renders cost the same per frame, so a one-minute edit of a 6 minute video re-renders in about 9 min at final (1 worker). Budget for 20 minutes at final: about 2.9 h with 1 worker.

## 12. Graphics: titles, labels, charts and diagrams over (or instead of) the picture

An optional layer of 2D elements drawn by a headless Chrome from local HTML/CSS/SVG templates, composited by `mux`. An episode without `graphics` and without a `style.graphics` block is processed exactly as before (same scene.json, captions and final mux command; the browser is never looked for).

### 12.1 The `graphics` list

A top-level list of items. Validation is in house style (`path: message -> fix`), unknown fields are errors. Common fields:

| field | meaning |
|---|---|
| `id` | unique slug |
| `type` | one of the 17 element types below |
| `at`, `until` | cues of section 2 (the shared `config.parse_cue`). `until` is the first frame where the item is gone: it is shown for `at <= frame < until`; the `out` verb ends at `until`, the `in` verb starts at `at` |
| `anchor` | where it sits: `{"grid": <cell>, "x", "y", "pivot"}` (cells `top`, `bottom`, `left`, `right`, `center`, `upper_third`, `lower_third`, `top_left`, `top_right`, `bottom_left`, `bottom_right`; `x`, `y` offsets in percent of the frame width and height) or a 3D anchor (12.2). Vector elements (`arrow`, `line`, `bracket`) take `from` and `to` anchors instead; `callout` takes `anchor` (the box) and `target` (the point it points at) |
| `mode` | `overlay` (default) over the picture, or `board`: a full-frame colour (`style.graphics.colors.board`) replaces the picture and the element sits on it |
| `in`, `out` | `{"verb", "dur", "ease"}`; verbs `cut`, `fade`, `scale`, `draw_on`, `type_on` (`type_on` only on text; `draw_on` reveals shapes and strokes left to right or along the path). Defaults: `fade`, `style.graphics.dur_in` and `dur_out`, `style.graphics.ease` |
| `steps` | `[{"at", "dur", "ease", "value"}]`: reveal in steps. Items (words of a text, bars, points, nodes, events) are split into the steps in chunks, step i showing items ceil(i n / N) to ceil((i+1) n / N) - 1; `reveal: "together" or "sequence"` sets how the in-clock reveals them when there are no steps. A counter step carries a `value` to count to |
| `emphasize` | `[{"at", "dur", "effect": "pulse" or "underline" or "color", "amount", "hold"}]` |
| `move` | `[{"at", "to": <anchor>, "dur", "ease"}]`: glides from where the previous entry left it |
| `transform` | `[{"at", "dur", "ease", "scale", "rotate", "opacity"}]` |
| `size` | `{"w", "h"}` in percent of the frame (charts, diagrams, images, boxes, circles, timelines) |
| `style` | per-item override of the item-safe `style.graphics` tokens (12.6) |
| `plate` | `true`, `false` or `"auto"`: the item's own plate setting (beats the token). `auto` lays the text out without a plate, measures its worst-case contrast over the rendered 3D frames (12.5) and adds the standard plate when that is below `style.graphics.plate_contrast` (default 4.5); with no 3D frames yet it stays plateless. Only types with a plate (`title`, `chapter`, `lower_third`, `label`, `callout`, `counter`, `bar_chart`, `line_chart`, `diagram`, `timeline`) have one to add |
| `template`, `params` | use another library template, and its parameters (docs/LIBRARY.md) |

Element types and their content fields (`stickman caps --json` lists them with every field):

| type | content |
|---|---|
| `title` | `text`, `sub` |
| `chapter` | `number`, `text`, `sub` |
| `lower_third` | `text`, `sub` |
| `label` | `text` |
| `callout` | `text`, `target` (a point: grid or 3D); a leader line and dot run to it |
| `arrow`, `line` | `from`, `to` |
| `box`, `circle` | optional `text` and `size` |
| `bracket` | `from`, `to`, `text`, `side` (the side of the from-to direction, as walked, on which the tip and the text lie: `left` or `right`), `depth` |
| `highlight` | `text` under a marker band; the template parameter `strength` (default 0.45) is the band's opacity, the text is drawn above the band |
| `image` | `src` (a path inside the episode folder or the library), `licence` (required), `alt` |
| `counter` | `count`: `{"from", "to", "dur", "ease", "at", "format": {"decimals", "thousands", "prefix", "suffix"}}`, `text` |
| `bar_chart`, `line_chart` | `data`: `[{"label", "value"}]`, `max` (and `min` for lines), `format`, `value_labels` |
| `diagram` | `nodes`: `[{"id", "text", "x", "y"}]`, `edges`: `[{"from", "to", "text"}]`, `layout`: `row`, `column`, `grid`, `ring` or `explicit` (x, y in percent of the box) |
| `timeline` | `events`: `[{"label", "pos", "text"}]` along one horizontal line (`pos` 0 to 10) |

Text fits its box: the size shrinks from the token size down to `style.graphics.min_size` of it, then wraps at word boundaries (a word wider than the box breaks between characters), then, if still too tall, shrinks below the minimum; nothing is placed outside `style.graphics.safe_area` (percent per side; elements are clamped into it).

### 12.2 3D anchors

`{"cast": "<id>", "part": "head" | "hand_left" | "hand_right", "dx", "dy", "pivot", "offscreen"}` or `{"prop": "<set>.<part>", ...}` (a part name the set's `build.py` returns; `dx`, `dy` in percent of the frame). Blender exports the projected screen position of every anchor the episode uses, per frame, `[x, y, visible]` in frame fractions, to `build/anchors.json`, through one engine function (`export_anchors`). The engine calls it in whatever mode it runs when the env var `STICKMAN_ANCHORS` names a spec file, and does nothing otherwise; the CLI sets it for the `resolve` mode only, which renders no frame. The file is keyed by the scene.json hash, the anchor list and the engine inputs, so it is rebuilt only when the 3D scene changes. Between frames positions interpolate linearly. Off-screen policy (`offscreen`, per anchor or `style.graphics.offscreen`): `hide` (default) removes the element while the anchor is off screen or behind the camera; `hold` keeps it at the last position where the anchor was on screen (after a cut it can then sit next to someone else). Before the anchor was first seen there is nothing to show.

### 12.3 State and draw

Python computes the complete state of every element at every frame (`gfx_plan.py`: cues, easing, steps, anchors, text fitting with widths measured in Chrome and cached per Chrome version and font files); the page (`graphics_page.html`) only runs `draw(state)`. It has no timers, no animation frames and no CSS transitions, so a frame depends on its state alone. A state is `{frame, boards, els}`; an element carries `x, y, w, h`, `o` (opacity), `sx, sy, rot`, `vars` (CSS variables), `css` and `parts` (per template part: text `t` and hidden rest `r`, `css`, attributes `a`, hidden flag `h`). Text reaches the page only as `textContent`; the episode file never becomes markup. All states are written to `build/graphics_states.json` (`items`, and `states` keyed by frame for every frame that shows something).

### 12.4 Rendering and caching

Per render segment (section 11.8) one lossless alpha video (`build/graphics/<segment>_<W>x<H>.mov`, qtrle with alpha) is made by screenshotting the page. Only frames that show something are drawn; identical consecutive states reuse the previous picture and empty frames share one transparent picture. A segment's key is the sha256 of: the items overlapping it (with resolved cues and merged tokens), the templates they use (file sha256), the anchor positions over the segment, the output size and fps, the Chrome version, the graphics code, and the font and image files. Nothing of the 3D scene is in it and nothing of the graphics is in the 3D segment keys: a graphics-only edit re-renders no 3D frame, and a 3D edit changes a graphics key only through the anchor positions. `stickman render` builds the layers after the frames; `mux` builds a missing one. Draft and final sizes have their own files.

Browser: `STICKMAN_CHROME` (a name on PATH or a path), else `style.graphics.browser`, else the first of `google-chrome`, `chromium`, `chromium-browser`, `chrome` on PATH. A named browser that cannot be found is an error (no fallback). `validate`, `plan` and `resolve` need no browser: they check structure, cues, anchors and that every image and font file exists inside the episode folder or the library, and `validate` prints one warning (not an error) when graphics are used and no browser is found. The error ("graphics need Google Chrome or Chromium and none was found", exit 2) comes at the start of `graphics`, `render` (without `--frames`), `stills`, `still`, `animatic` and `mux` when the episode has graphics. Nothing looks for a browser when it has none. Text widths are measured in Chrome at layout time (at render), not at validation, and cached; the layer key depends on the inputs of the layout, not on measured sizes.

Chrome runs headless, driven over the DevTools pipe (file descriptors 3 and 4), with a throwaway profile under `build/graphics/chrome-profile`, and these flags: `--headless=new --remote-debugging-pipe --disable-gpu --hide-scrollbars --force-device-scale-factor=1 --force-color-profile=srgb --font-render-hinting=none --disable-lcd-text --no-first-run --no-default-browser-check --mute-audio --host-resolver-rules="MAP * ~NOTFOUND" --proxy-server=http://127.0.0.1:1 --proxy-bypass-list=<-loopback> --disable-background-networking --disable-component-update --disable-sync --disable-extensions --disable-default-apps --metrics-recording-only --disable-features=Translate,MediaRouter,OptimizationHints,AutofillServerCommunication`. `--no-sandbox` is added only when running as root or when `STICKMAN_CHROME_NO_SANDBOX` is set.

What keeps the page off the network, in three independent layers (each alone was measured to stop connections from the page to a listening port on 127.0.0.1, over http and https, through `fetch`, `<img>` and `<link>`; with all three off the page connects; the test `test_the_page_cannot_reach_a_listening_local_port` repeats it): (1) every request goes to a proxy on the closed local port 1, and `<-loopback>` in the bypass list removes Chrome's implicit bypass for loopback and IP addresses, so even an address given as digits has nowhere to go; (2) `--host-resolver-rules="MAP * ~NOTFOUND"` makes every host name fail to resolve; (3) the page carries a `Content-Security-Policy` of `default-src 'none'` plus `data:` for images and fonts and inline script and style, and no `connect-src`. The page is loaded from a `file:` URL; templates, fonts and images are inlined as text or data URLs. Image and font paths must resolve inside the episode folder or the library.

Trust: a graphics template found through `STICKMAN_LIBRARY_PATH` or any other extra library path is trusted code. Its `template.html` is inlined into the page without sanitising (so it can run script and style in the page), the same trust level as a `build.py` or `effect.py` in any library asset, which Blender runs. The network layers above limit what a template can send out; they are not a sandbox for hostile templates. Use templates from sources you trust. Episode text is different: it reaches the page only as `textContent` and JSON, never as markup.

Cleanup: Chrome exits when the pipe closes, and the CLI also closes it on normal exit, on errors and on SIGTERM, so a killed CLI leaves no browser behind. If Chrome crashes or is killed while a segment is drawn, the command stops with one error line (exit 1: "the browser stopped while drawing the graphics of segment s2 ... run the command again"), the segment is written to a temporary file that is deleted, its record is not updated (so no later run takes it for a cached layer), and no process is left. The pipe transport needs POSIX file descriptors: Linux and macOS only, not Windows.

### 12.5 Compositing, report and manifest

Order in `mux`: the 3D frames, then the grade, then the graphics layer (`overlay=format=auto`), then the captions (`style.graphics.captions_on_top`, default `true`; `false` puts captions under the graphics). A `board` item replaces the picture. `animatic`, `stills` and `still` include the graphics at their size. `render_manifest.json` gains a `graphics` block, only when the episode has graphics: `chrome.version`, `templates` (id -> version, sha256, licence), `code_sha256`, `fonts` and `images` (file, sha256, licence), `flags`, `items`.

`build/graphics_report.json` holds measurements only (no pass or fail), `version` 2. Per element: the smallest text size in px and as a share of the frame height; `text_inside_safe_area` and `strokes_inside_safe_area` (text boxes, from the measured line widths, are kept apart from strokes, leader lines and plates, so an arrow passing outside does not mark its label as outside; `safe_area_overflow_px` gives both); `contrast`: the worst case over the text's own glyph boxes, measured at the item's first fully shown frame (after its `in` verb, steps and count), its middle and its last fully shown frame: the 5th-percentile per-pixel WCAG ratio between the text colour (`muted` for `sub` text and edge labels, else `ink`) and what lies behind it, which is the plate or board colour where the item has one, the marker colour blended over the 3D frame for a highlight, else the 3D frame itself (from `build/frames`, before grade, captions and other graphics); `contrast.basis` states this in the file, `contrast.samples` lists the frames, and when the 3D frames are needed and not rendered `contrast.ratio` is `null` with a `reason`; `contrast_plate`: the ink-on-plate ratio for plated text, a separate field; `plate` (`setting` and whether one is `drawn`); `face_overlaps` with each character's face box from `resolved.json` at the middle frame (not for board items, which hide the picture); `caption_overlap`: over the frames where a caption is on screen (events of style `Cap` in `build/captions.ass`), the band the caption occupies (bottom centre, above the style's `MarginV`, as high as the font size times an estimated line count at 0.7 em per capital, plus the outline) and the largest share of the item's box inside it. Report-wide: `item_overlaps`: every pair of items shown at the same frame with their boxes intersecting (vector items by their strokes' box), at the frame of the largest intersection: `overlap_px2` and `share_of_smaller`. `stickman render`, `mux` and `graphics` print a warning naming every item whose worst-case contrast ends below 3.0.

### 12.6 Style tokens (`style.graphics`)

`font` (`family`, `files`: `[{file, weight, style, licence, source}]`), `weights`, `sizes` (`title`, `label`, `body`, `number`, in px at 1080), `colors` (`ink`, `paper`, `accent`, `muted`, `board`), `stroke`, `radius`, `shadow` (a halo in the paper colour around text that has no plate; applies to every text element including `highlight`, per item too), `plate` (`true`, `false` or `"auto"`), `plate_contrast` (the `auto` threshold, 4.5), `ease`, `dur_in`, `dur_out`, `dur_step`, `min_size` (share of the size text may shrink to), `safe_area`, `offscreen`, `captions_on_top`, `browser`. `safe_area`, `captions_on_top` and `browser` are episode-wide; the others can be overridden per item with `style`. The defaults are plain: black on white plates, no shadow. The layer key hashes only tokens that can change a pixel: not `captions_on_top` (mux order), `browser` or `plate_contrast` (its outcome, the resolved plate, is in the key), so flipping them re-renders no layer.

### 12.7 CLI

`stickman graphics <dir> [--draft] [--force]` builds the layer, `build/graphics_states.json`, `build/graphics_report.json`, a contact sheet over a checkerboard (`build/graphics_sheet.png`) and the same with frames scaled to 360 px wide (`build/graphics_sheet_phone.png`). Each cell shows the item at its first fully shown frame (after its `in` verb, steps, count and transforms, before its `out` verb), not at its `at` frame, where a fade is transparent and a wipe is clipped: the sheet shows what the viewer reads. `stickman caps --json` has a `graphics` section: elements and their fields, modes, verbs, eases, anchors, tokens, templates.

Measured (fixture episode, 1080x1920): about 63 ms per drawn frame (235 frames in 14.8 s); the layer is 19.1 MB (6.5 MB at 540x960, 44 ms per frame). Limits: horizontal timelines only; text fitting needs Chrome (widths are cached, there is no estimate).
