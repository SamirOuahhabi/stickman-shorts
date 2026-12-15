# stickman-shorts

Turn a topic into an animated 3D toon stickman dialogue video, as a Claude Code skill. Claude writes the script, ElevenLabs voices each line, Blender (EEVEE) renders a low-poly street with puffy cel-shaded stickmen, and ffmpeg grades, captions and mixes the result into an MP4 cut like a real short: wide shots, over-the-shoulder, close-ups, reactions. Vertical 9:16, horizontal 16:9 or square.

Two formats:
- **Dialogue**: 1 to 3 characters talk on screen (the reference is `examples/purse-debate`).
- **Narrated thought experiment** (v2): an off-screen narrator walks through a "In this town, …" / "In a world where …" / "You have X but …" scenario over a small town full of extras. A crowd of up to 30 townspeople cheers, shrugs, gathers or walks off, the sky moves from afternoon to dusk, buildings grow, and on-screen cards (`DAY 1` stamp, `YEAR 3` tag, a counter falling from 1,000 to 12) mark the passing of time. The reference is `examples/this-town`.

The companion skill [stickman-hooks](https://github.com/SamirOuahhabi/stickman-hooks) writes thought-experiment scripts and compiles them into an `episode.json` for this pipeline.

![demo](docs/demo.gif)

## Quick start

**A. Give `START.md` to Claude Code (the main path).**
Put [START.md](START.md) in an empty folder, open Claude Code there and say **start**. Claude installs the skill, checks your tools, asks a couple of choices ("Quick start" decides everything for you), shows the script and the voice cost for approval, then renders.

**B. Install the skill manually.**

```bash
git clone https://github.com/SamirOuahhabi/stickman-shorts ~/.claude/skills/stickman-shorts
```

Then ask Claude: "make a stickman short about ...".

## Requirements

- Blender 4.2 or newer (tested on 5.0.1)
- ffmpeg and ffprobe, ffmpeg built with libass
- Python 3.10+ (standard library only)
- Voices: the ElevenLabs connector in Claude, or your own recorded lines (one audio file per line)
- A GPU is recommended. Final quality renders about 0.36 s/frame at 1080x1920 on an RTX 3060, roughly 10 minutes per minute of video. `--draft` is about 4x faster.

Check your machine with `bin/stickman doctor`; it prints an install hint for anything missing.

## What you can customize

Everything lives in one `episode.json` ([full reference](docs/CONFIG.md)). Ask Claude for a change in plain words, or use `stickman set`.

| what | options |
|---|---|
| Characters (1 to 3; 0 to 3 with a narrator) | `red-coat-bun` Red coat, cream trim, hair bun; `olive-bomber-cap` Olive bomber jacket, cream cap; `teal-hoodie` Teal hoodie, charcoal pants; `mustard-jacket-beanie` Mustard jacket, cream beanie; `navy-coat-scarf` Navy coat, sand scarf; `plum-hoodie-ponytail` Plum hoodie, ponytail; `white-tee-headband` White tee, red headband, green shorts; `charcoal-suit-glasses` Charcoal jacket, glasses; `coral-tee-beret` Coral tee, cream beret, skirt; `trench-glasses` Tan trench coat, glasses (10 presets in all) |
| Look overrides | top (`hoodie` `coat` `jacket` `tee`), bottom (`pants` `shorts` `skirt`), hat (`none` `cap` `beanie` `headband` `beret`), hair (`none` `bun` `ponytail`), scarf, glasses, colours, build, height, face size |
| Format | `vertical` 1080x1920, `horizontal` 1920x1080, `square` 1080x1080 |
| Time of day | `afternoon`, `golden`, `dusk`, `overcast` |
| Landmarks (left and right, with a text label) | `hospital`, `civic`, `tower`, `school`, `shop`, `bank`, `factory` |
| Narrator (v2) | `narrator` with an ElevenLabs voice; lines use `who: "narrator"`; never drawn, voiced and captioned like any line; `lines[].focus` steers the b-roll camera |
| Crowd (v2) | `world.crowd`: 0 to 30 extras, `spread` `street`/`sidewalks`/`around`, `looks` `mixed` or preset ids. Beats: `cheer`, `shrug`, `nod`, `laugh`, `point`, `look`, `freeze`, `gather`, `scatter`, `return` |
| World beats (v2) | `{"world": {"time": "dusk"}}` crossfades the light and sky over a span of a line; street lamps glow at dusk |
| Cards (v2) | `cards`: `stamp`, `banner`, `corner`, `counter`. Mux-only: editing cards never needs a re-render |
| Beats: gestures | `raise_arm`, `point`, `shrug`, `hand_on_heart`, `cross_arms`, `wave`, `laugh`, `nod` |
| Beats: faces and props | `face` (`brow`, `eyes`, `smile`); a landmark that grows or shrinks as the argument escalates |
| Shots | automatic (`wide`, `two`, `ots`, `cu`, `react`, `landmark`, `landmark_wide`, `outro`, and for v2 `crowd` and `overhead`, the model-town view) or your own list |
| Caption styles | `pop`, `clean`, `karaoke` |
| Grades | `warm-film`, `clean`, `punchy` |
| Ambience | `park`, `street`, `none` |
| Music | any audio file you supply (ducked under dialogue); music is not generated |

## CLI reference

`bin/stickman <command> <episode-folder> [options]`. It never prompts. Exit code 0 ok, 1 runtime failure, 2 config error; every error ends with the command that fixes it.

| command | does |
|---|---|
| `new <dir>` | scaffold an episode (`--example`, `--title`, `--format`, `--cast id:Name:preset[:voice_id]`, `--time`, `--left`/`--right kind:LABEL`, `--captions`, `--grade`, `--ambience`, `--narrator`, `--narrator-voice ID`, `--crowd N`, `--force`); `--example` takes `purse-debate` or `this-town` |
| `presets [characters\|worlds\|styles] [--json]` | list preset ids and labels |
| `set <dir> path=value ...` | edit `episode.json` in place; validated, reverted on error |
| `lines <dir> [--changed] [--json]` | per-line status: `ok`, `missing` or `stale` audio, plus character counts |
| `fetch <dir> N=url-or-path ...` | download or copy the clip for line N and record its hash |
| `prep <dir>` | clips to `build/dialogue.wav` and `build/timeline.json` |
| `plan <dir>` | timeline to `build/scene.json` and `build/captions.ass`; prints the shot table and warnings |
| `stills <dir> [--draft]` | one still per shot and a contact sheet `build/sheet.png` |
| `render <dir> [--draft] [--frames A-B]` | render PNG frames (all, or a range) |
| `mux <dir> [--draft]` | frames and audio to `out/<slug>.mp4` (draft: `out/<slug>_draft.mp4`) |
| `thumb <dir> [--frame N]` | `out/<slug>_thumb.png` with the title |
| `strip <dir> --from A --to B [--every K]` | 12-frame motion strip of rendered frames |
| `all <dir> [--draft]` | prep, plan, render, mux |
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

Edit `my-short/episode.json` to add lines (the scaffold has 4 placeholder lines; `set` cannot append), beats and shots. Try the reference episodes with `$S new demo --example purse-debate` (dialogue) or `$S new town --example this-town` (narrated).

### Narrated shorts

```bash
$S new town --title "In This Town" --narrator --narrator-voice <voice_id> --crowd 14 --left bank:BANK --right factory:WORK
```

The scaffold has a narrator and two cast members; narrator lines alternate with cast lines in the placeholder script (`set` cannot append lines, so edit the file). Add crowd and world beats and cards by hand (see [docs/CONFIG.md](docs/CONFIG.md)); `stickman stills` then shows the overhead, crowd and landmark shots. Card edits need only `stickman mux`.

## Places and blocking (v3)

Episodes can leave the street. A **set** is a place from the asset library (`library/sets`: `street`, `teleporter_hall`, `airport_gate`, `plane_cabin`); **blocking** says who is where and doing what: `place` (a cut to a mark, or `null` to hide), `walk`, `pose` `sit`/`stand`, and `effect` (`teleport_scan`, `teleport_out`, `teleport_in`). Everything is optional: an episode without `world.sets`, `blocking` or set shots renders as before.

```json
"world": { "sets": { "london": { "use": "teleporter_hall", "params": { "backdrop": "civic", "label": "LONDON" } },
                     "gate":   { "use": "airport_gate" } } },
"blocking": [
  { "at": "line:2",     "place": { "zoe": "london.booth_front" } },
  { "at": "line:2+10%", "walk": { "zoe": "london.booth_inside" }, "dur": 1.4 },
  { "at": "line:2+45%", "effect": "teleport_out", "on": "zoe", "dur": 0.9 },
  { "at": "line:3",     "place": { "zoe": "gate.window" }, "effect": "teleport_in", "on": "zoe", "dur": 0.9 }
],
"shots": [ { "at": "line:2", "type": "set", "set": "london", "cam": "booth" },
           { "at": "line:3", "type": "set", "set": "gate" } ]
```

Library CLI (details in [docs/LIBRARY.md](docs/LIBRARY.md)):

```bash
$S library list [--kind set|prop|effect] [--tag t]   # what exists
$S library show teleporter_hall                      # params, marks, cams
$S library new set my_set [--label "..."] [--root DIR]   # scaffold a new asset
$S library preview my_set [--params '{...}'] [--cam name] [--out f.png]
$S library check                                     # validate every asset
```

The library grows with every video: a place or object the story needs and the library lacks becomes a new generic asset that later videos reuse, without touching the engine. Private assets can live outside the repo via `STICKMAN_LIBRARY_PATH`. Field rules: [docs/CONFIG.md](docs/CONFIG.md#v3-sets-and-blocking).

## How it works

```text
topic
  |  Claude writes the script        episode.json (+ script.md)
  v
script -> voices    ElevenLabs, one clip per line   audio/NN.mp3     (stickman fetch)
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

ElevenLabs voices cost about 1 credit per character with the default 2 takes per line; a 60 s dialogue (~900 characters) is roughly 900 to 1,100 credits. Claude shows an estimate and asks before spending anything. Everything else (Blender, ffmpeg) runs locally and is free.

## Development

```bash
python3 -m unittest discover -s tests
```

```text
SKILL.md                 Claude's workflow
START.md                 one-file bootstrap
SPEC.md                  technical spec
bin/stickman             CLI entry
stickman_shorts/         CLI: config, audio, captions, shots, plan, media
blender/engine.py        runs inside Blender: builds, animates and renders the scene
library/                 sets, props, effects (asset.json + build.py/effect.py)
presets/                 characters, worlds, styles
examples/purse-debate/   reference dialogue episode
examples/this-town/      reference narrated episode (narrator, crowd, cards, world beats)
docs/                    CONFIG.md, LIBRARY.md, ELEVENLABS.md, LESSONS.md
tests/                   unittest suites
```

See [SPEC.md](SPEC.md) for the design and file contracts, [docs/LESSONS.md](docs/LESSONS.md) before changing the engine.

## License

MIT, see [LICENSE](LICENSE).
