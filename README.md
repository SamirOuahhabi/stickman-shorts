# stickman-shorts

A render engine for animated 3D toon stickman videos, packaged as a Claude Code skill. It takes a scene file (`episode.json`: cast, lines, beats, shots, blocking, style) and one audio clip per line, and produces a captioned MP4. ElevenLabs can voice each line, Blender (EEVEE) renders puffy cel-shaded stickmen on a low-poly street or in library sets, and ffmpeg grades, captions and mixes the result. Vertical 9:16, horizontal 16:9 or square.

The engine executes what the file says. It has defaults for everything it decides by itself (shot planning, caption layout, acting), and each of them is a named parameter in the optional `style` block. What to write and how it should feel is up to whoever supplies the file.

What a file can contain:
- **On-screen cast**: 1 to 6 characters who talk, gesture and react, in one of two designs (`style.character.design`: `classic` or `bean`).
- **Narration, extras, cards, world changes** (v2): an off-screen narrator, a crowd of up to 30 extras that acts on cue (cheer, gather, scatter, ...), light changes from afternoon to dusk, and on-screen cards (stamp, banner, corner tag, counting number).
- **Places and blocking** (v3): sets from the asset library, characters placed, walking, sitting and effects at cues.

![demo](docs/demo.gif)

## Quick start

**A. Give `START.md` to Claude Code (the main path).**
Put [START.md](START.md) in an empty folder, open Claude Code there and say **start**. Claude installs the skill and checks your tools, then waits for a story or scene file. It shows the voice cost for approval before spending credits, then renders.

**B. Install the skill manually.**

```bash
git clone https://github.com/SamirOuahhabi/stickman-shorts ~/.claude/skills/stickman-shorts
```

Then hand Claude a scene file or story and ask it to build the video.

## Requirements

- Blender 4.2 or newer (tested on 5.0.1)
- ffmpeg and ffprobe, ffmpeg built with libass
- Python 3.10+ (standard library only)
- Voices: the ElevenLabs connector in Claude, or your own recorded lines (one audio file per line)
- Optional, only for episodes with `graphics`: Google Chrome or Chromium (on PATH, or `STICKMAN_CHROME`); Linux or macOS
- A GPU is recommended. Final quality renders about 0.36 s/frame at 1080x1920 on an RTX 3060, roughly 10 minutes per minute of video. `--draft` is about 4x faster.

Check your machine with `bin/stickman doctor`; it prints an install hint for anything missing.

## What you can customize

Everything lives in one `episode.json` ([full reference](docs/CONFIG.md)). Edit the file, or use `stickman set`.

| what | options |
|---|---|
| Characters (1 to 6; 0 to 6 with a narrator) | `red-coat-bun` Red coat, cream trim, hair bun; `olive-bomber-cap` Olive bomber jacket, cream cap; `teal-hoodie` Teal hoodie, charcoal pants; `mustard-jacket-beanie` Mustard jacket, cream beanie; `navy-coat-scarf` Navy coat, sand scarf; `plum-hoodie-ponytail` Plum hoodie, ponytail; `white-tee-headband` White tee, red headband, green shorts; `charcoal-suit-glasses` Charcoal jacket, glasses; `coral-tee-beret` Coral tee, cream beret, skirt; `trench-glasses` Tan trench coat, glasses (10 presets in all) |
| Look overrides | top (`hoodie` `coat` `jacket` `tee`), bottom (`pants` `shorts` `skirt`), hat (`none` `cap` `beanie` `headband` `beret`), hair (`none` `bun` `ponytail`), scarf, glasses, colours, build, height, face size |
| Format | `vertical` 1080x1920, `horizontal` 1920x1080, `square` 1080x1080 |
| Graphics (optional) | 17 elements: `title` `chapter` `lower_third` `label` `callout` `arrow` `line` `box` `circle` `bracket` `highlight` `image` `counter` `bar_chart` `line_chart` `diagram` `timeline`; anchored to a grid cell or to a character or prop in 3D; overlay or full-frame board; verbs `cut` `fade` `scale` `draw_on` `type_on`; style tokens in `style.graphics` |
| Time of day | `afternoon`, `golden`, `dusk`, `overcast` |
| Landmarks (left and right, with a text label) | `hospital`, `civic`, `tower`, `school`, `shop`, `bank`, `factory` |
| Narrator (v2) | `narrator` with an ElevenLabs voice; lines use `who: "narrator"`; never drawn, voiced and captioned like any line; `lines[].focus` steers the b-roll camera |
| Crowd (v2) | `world.crowd`: 0 to 30 extras, `spread` `street`/`sidewalks`/`around`, `looks` `mixed` or preset ids. Beats: `cheer`, `shrug`, `nod`, `laugh`, `point`, `look`, `freeze`, `gather`, `scatter`, `return` |
| World beats (v2) | `{"world": {"time": "dusk"}}` crossfades the light and sky over a span of a line; street lamps glow at dusk |
| Cards (v2) | `cards`: `stamp`, `banner`, `corner`, `counter`. Mux-only: editing cards never needs a re-render |
| Beats: gestures | `raise_arm`, `point`, `shrug`, `hand_on_heart`, `cross_arms`, `wave`, `laugh`, `nod` |
| Beats: faces and props | `face` (`brow`, `eyes`, `smile`, plus gaze, per-side brows, lids and mouth shape on the `bean` design); a landmark that grows or shrinks over a span of a line |
| Style (`style` block) | shot planner rules, caption font and margins, title card, card anchors, thumbnail frame, idle acting amounts, blink interval, ducking; defaults reproduce the built-in behaviour |
| Shots | automatic (`wide`, `two`, `ots`, `cu`, `react`, `landmark`, `landmark_wide`, `outro`, and for v2 `crowd` and `overhead`, the model-town view) or your own list |
| Caption styles | `pop`, `clean`, `karaoke` |
| Grades | `warm-film`, `clean`, `punchy` |
| Ambience | `park`, `street`, `none` |
| Music | any audio file you supply (ducked under dialogue); music is not generated |

## CLI reference

`bin/stickman <command> <episode-folder> [options]`. It never prompts. Exit code 0 ok, 1 runtime failure, 2 config error; every error ends with the command that fixes it.

| command | does |
|---|---|
| `new <dir>` | scaffold an episode (`--example`, `--title`, `--format`, `--cast id:Name:preset[:voice_id]`, `--time`, `--left`/`--right kind:LABEL`, `--captions`, `--grade`, `--ambience`, `--narrator`, `--narrator-voice ID`, `--crowd N`, `--force`); `--example` takes `minimal` |
| `presets [characters\|worlds\|styles] [--json]` | list preset ids and labels |
| `set <dir> path=value ...` | edit `episode.json` in place; validated, reverted on error |
| `caps [--json]` | every enum, capability and library asset an episode file can use |
| `validate <dir> [--json]` | check `episode.json` without audio; `--json`: `{ok, errors: [{path, message, fix}], warnings}`; exit 2 on errors |
| `lines <dir> [--changed] [--json]` | per-line status: `ok`, `missing` or `stale` audio, plus character counts |
| `fetch <dir> N=url-or-path ...` | download or copy the clip for line N and record its hash |
| `prep <dir>` | clips to `build/dialogue.wav` and `build/timeline.json` |
| `plan <dir>` | timeline to `build/scene.json` and `build/captions.ass`; prints the shot table and warnings |
| `stills <dir> [--draft]` | one still per shot and a contact sheet `build/sheet.png` |
| `render <dir> [--draft] [--frames A-B] [--force] [--workers N]` | render PNG frames by segment: unchanged segments are skipped, an interrupted render resumes, `--workers N` uses N Blender processes (see `segments` in [CONFIG](docs/CONFIG.md)) |
| `mux <dir> [--draft] [--no-report]` | frames and audio to `out/<slug>.mp4` (draft: `out/<slug>_draft.mp4`); `--no-report` skips `build/audio_report.json` |
| `still <dir> --at CUE [--profile P] [--out PNG]` | exactly one frame at a cue |
| `animatic <dir> [--ids] [--out MP4]` | one still per shot held for its duration, with audio, captions and cards (`out/<slug>_animatic.mp4`); `--ids` burns line id and timecode |
| `graphics <dir> [--draft] [--force]` | render the 2D graphics layer (titles, labels, charts, diagrams; needs Chrome) with a contact sheet and a measurement report |
| `resolve <dir>` | `build/resolved.json`: camera and projected head/body boxes per shot, no rendering |
| `thumb <dir> [--frame N \| --at CUE]` | `out/<slug>_thumb.png` with the title (frame from `--frame`, `--at`, `style.thumb.at`, else the widest mouth in the first close-up; a frame that is not rendered yet is rendered alone, so a thumbnail mockup needs no `render`) |
| `strip <dir> --from A --to B [--every K]` | 12-frame motion strip of rendered frames |
| `all <dir> [--draft]` | prep, plan, render, mux (the render step skips unchanged segments, like `render`) |
| `doctor` | check Python, ffmpeg, libass, Blender and a headless EEVEE render |

`stills`, `render`, `mux` and `all` run any stale earlier step themselves.

### Manual workflow (no Claude)

Without the ElevenLabs connector, record one audio file per line yourself.

```bash
S=~/.claude/skills/stickman-shorts/bin/stickman     # or ./bin/stickman in a clone
$S doctor
$S new my-short --title "Tea or Coffee" --cast ellie:Ellie:red-coat-bun jake:Jake:olive-bomber-cap
$S set my-short 'line:1.text="Tea. Obviously."' 'line:2.text="Obviously coffee."'
$S lines my-short                                   # shows which lines need audio
$S fetch my-short 1=~/rec/line1.m4a 2=~/rec/line2.m4a
$S stills my-short                                  # look at my-short/build/sheet.png
$S render my-short --draft && $S mux my-short --draft
$S render my-short && $S mux my-short               # final: my-short/out/my-short.mp4
```

Edit `my-short/episode.json` to add lines (the scaffold has 4 placeholder lines; `set` cannot append), beats and shots. Try the small example with `$S new demo --example minimal`.

### Narrator, crowd and cards

```bash
$S new town --title "Town" --narrator --narrator-voice <voice_id> --crowd 14 --left bank:BANK --right factory:WORK
```

The scaffold has a narrator and two cast members; narrator lines alternate with cast lines in the placeholder script (`set` cannot append lines, so edit the file). Add crowd and world beats and cards by hand (see [docs/CONFIG.md](docs/CONFIG.md)); `stickman stills` then shows the overhead, crowd and landmark shots. Card edits need only `stickman mux`.

## Places and blocking (v3)

Episodes can leave the street. A **set** is a place from the asset library (`library/sets`: `street`, `teleporter_hall`, `airport_gate`, `plane_cabin`, `room` (a parametric closed interior with walls, floor and ceiling: home, office, classroom, shop, waiting room; cams `wide`, `left`, `right`, `door`, `window`, `high` and per dressing `sofa`, `desk_1`, `desk_2`, `board`, `rows`, `shelves`, `counter`, `seats`, `display`; depth from 4.5 m, classroom from 6 m), `void` (an abstract stage for explainers), `presenter_desk` (a presenter's desk with shelves and an optional wall emblem)); **blocking** says who is where and doing what: `place` (a cut to a mark, or `null` to hide), `walk`, `pose` `sit`/`stand`, and `effect` (`teleport_scan`, `teleport_out`, `teleport_in`). Everything is optional: an episode without `world.sets`, `blocking` or set shots renders as before.

```json
"world": { "sets": { "gate": { "use": "airport_gate", "params": { "board_rows": "GATE A  7H  BOARDING|GATE B  9H  ON TIME" } } } },
"blocking": [
  { "at": "line:1",     "place": { "ann": "gate.board", "bob": "gate.seat_1" }, "pose": { "bob": "sit" } },
  { "at": "line:2",     "walk": { "ann": "gate.window" }, "dur": 2.0 },
  { "at": "line:3",     "effect": "teleport_scan", "on": "ann", "dur": 1.2 }
],
"shots": [ { "at": "line:1", "type": "set", "set": "gate", "cam": "establish" },
           { "at": "line:2", "type": "set", "set": "gate", "cam": "board" } ]
```

Library CLI (details in [docs/LIBRARY.md](docs/LIBRARY.md)):

```bash
$S library list [--kind set|prop|effect|graphic|preset] [--tag t]   # what exists
$S library show teleporter_hall                      # params, marks, cams
$S library new set my_set [--label "..."] [--root DIR]   # scaffold a new asset
$S library preview my_set [--params '{...}'] [--cam name] [--out f.png]
$S library check                                     # validate every asset
```

A place or object the library lacks can be added as a new generic asset that later videos reuse, without touching the engine. Private assets can live outside the repo via `STICKMAN_LIBRARY_PATH`. Field rules: [docs/CONFIG.md](docs/CONFIG.md#v3-sets-and-blocking).

## How it works

```text
scene file                          episode.json
  v
voices      ElevenLabs, one clip per line   audio/NN.mp3     (stickman fetch)
  v
prep     trim silence, join clips, lip-sync envelopes   build/dialogue.wav, timeline.json
  v
plan     shots, gestures, faces, landmark scaling, captions   build/scene.json, captions.ass
  v
stills   one frame per shot, contact sheet   build/sheet.png   (look, fix, repeat)
  v
render   Blender EEVEE, PNG frames   build/frames/
  v
mux      ffmpeg: grade + burned captions + ambience/music, -14 LUFS   out/<slug>.mp4
```

Per-line voice clips give exact timing and let a script edit re-voice only the lines that changed. Frames rendered from an older scene are refused at `mux`; render again after any look, world or shot change. Cards are the exception: they live in `captions.ass`, not in the scene, so changing them needs only `mux`.

## Costs

ElevenLabs voices cost about 0.5 credits per character per take; a 60 s dialogue (~900 characters) is roughly 450 to 550 credits with one take per line. Claude shows an estimate and asks before spending anything. Everything else (Blender, ffmpeg) runs locally and is free.

## Development

```bash
python3 -m unittest discover -s tests
```

```text
SKILL.md                 operator manual for Claude
START.md                 one-file bootstrap
SPEC.md                  technical spec
bin/stickman             CLI entry
stickman_shorts/         CLI: config, audio, captions, shots, plan, media
blender/engine.py        runs inside Blender: builds, animates and renders the scene
library/                 sets, props, effects (asset.json + build.py/effect.py)
presets/                 characters, worlds, styles
examples/minimal/        small example episode (two people, one set, a walk)
docs/                    CONFIG.md, LIBRARY.md, ELEVENLABS.md, LESSONS.md
tests/                   unittest suites
```

See [SPEC.md](SPEC.md) for the design and file contracts, [docs/LESSONS.md](docs/LESSONS.md) before changing the engine.

## License

MIT, see [LICENSE](LICENSE). The bundled Fredoka font is under the SIL Open Font License 1.1, see [NOTICE.md](NOTICE.md).
