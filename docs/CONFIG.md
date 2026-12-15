# episode.json reference

One `episode.json` per episode drives everything. Only `title`, `cast` and `lines` are required. Unknown fields are rejected, and every error names the field path (`lines[3].who: unknown cast id "jak"`) and exits with code 2.

Edit the file by hand or with `stickman set` (see [Editing with `set`](#editing-with-set)). `stickman new` scaffolds one; `stickman lines <dir>` validates the whole file.

Defaults and ranges below come from `stickman_shorts/config.py` and `presets/*.json`. List the preset ids with `stickman presets` (or `--json`).

## Top level

| field | type | default | allowed |
|---|---|---|---|
| `title` | string | required | non-empty. Shown as the opening title card and on the thumbnail |
| `slug` | string | slugified `title` | `[a-z0-9][a-z0-9_-]{0,63}`. Names `out/<slug>.mp4` |
| `format` | string | `vertical` | `vertical` 1080x1920, `horizontal` 1920x1080, `square` 1080x1080 |
| `fps` | int | `24` | 12 to 60 and a divisor of 24000 (12, 15, 16, 20, 24, 25, 30, 32, 40, 48, 50, 60) |
| `seed` | int | `3` | any int. Same episode + seed gives the same street layout and frames |
| `world` | object | see below | |
| `cast` | object | required | 1 to 3 characters |
| `lines` | list | required | non-empty |
| `beats` | list | `[]` | gestures, faces, landmark scaling |
| `shots` | `"auto"` or list | `"auto"` | |
| `shot_rules` | object | see below | only used when `shots` is `"auto"` |
| `captions` | object | see below | |
| `audio` | object | see below | |
| `grade` | object | `{"preset": "warm-film"}` | |
| `render` | object | see below | |

## world

| field | type | default | allowed |
|---|---|---|---|
| `preset` | string | `suburb` | `suburb` (the only world) |
| `time` | string | `afternoon` | `afternoon`, `golden`, `dusk`, `overcast` |
| `landmarks` | object | left `hospital:"H"`, right `civic:"STATE"` | keys `left` and `right` only; each is a landmark |
| `palette` | object | the world's palette | override any key below |

Landmarks sit at the two ends of the street. Giving only `left` keeps the default `right`.

| landmark field | type | default | allowed |
|---|---|---|---|
| `kind` | string | required if the side is given | `hospital`, `civic`, `tower`, `school`, `shop` |
| `label` | string | `""` | text on the sign (not length-checked; short labels read best) |
| `color` | `#rrggbb` | per kind: hospital `#3f78c8`, civic `#c3c6cf`, tower `#5d8fb8`, school `#b5654a`, shop `#e0a040` | |

`palette` keys (values `#rrggbb`; `houses`, `roofs`, `trees` take a list of them): `lawn`, `walk`, `curb`, `road`, `road_line`, `edge_line`, `houses`, `roofs`, `trees`, `hedge`, `trunk`, `glass`, `trim`.

## cast

An object of `<id>: {...}`. The id (lowercase is safest: it appears in `set` paths and in `lines[].who`) is any key. Order matters: characters stand left to right in the order listed.

| field | type | default | allowed |
|---|---|---|---|
| `name` | string | the id, title-cased | display name |
| `preset` | string | `red-coat-bun` (the first preset) | any id from `stickman presets characters` |
| `look` | object | `{}` | overrides on top of the preset, see below |
| `voice` | object | none | `{voice_id, label, model}` |
| `x` | number | evenly spaced 1.2 m apart, centred on 0 | metres along the street |
| `turn` | number | `30` | degrees each character turns from facing the group toward the camera |

A character at the group's centre (for example the middle of three) faces straight ahead. `turn` is ignored for them.

### look

Resolved in this order: built-in defaults, then the preset's `look`, then `cast.<id>.look`.

| field | type | default | allowed |
|---|---|---|---|
| `top` | string | `hoodie` | `hoodie`, `coat`, `jacket`, `tee` |
| `top_color` | `#rrggbb` | `#d9503f` | |
| `accent` | `#rrggbb` or null | null = lighter tint of `top_color` | cuffs, hem, trim |
| `bottom` | string | `pants` | `pants`, `shorts`, `skirt` |
| `bottom_color` | `#rrggbb` | `#2c3346` | |
| `shoes` | `#rrggbb` | `#f1ede6` | |
| `hat` | string | `none` | `none`, `cap`, `beanie`, `headband`, `beret` |
| `hat_color` | `#rrggbb` | `#f1e9d6` | keep it light: dark hats vanish against the black head |
| `hair` | string | `none` | `none`, `bun`, `ponytail` |
| `scarf` | `#rrggbb` or null | null | null = no scarf |
| `glasses` | bool | `false` | |
| `build` | number | `1.0` | 0.85 to 1.2 (body width) |
| `height` | number | `1.0` | 0.9 to 1.1 |
| `face_scale` | number | `1.45` | 1.0 to 1.8 (feature size; 1.45 reads on phones) |

### voice

| field | type | notes |
|---|---|---|
| `voice_id` | string, required | ElevenLabs voice id. Part of each line's fingerprint (sha1 of text + `voice_id`): changing it marks that character's lines `stale` |
| `label` | string | human-readable name, shown by `stickman lines` |
| `model` | string | not validated or used by the CLI; recorded for the voicing step (`eleven_v4`) |

## lines

A non-empty list. Lines are 1-numbered when you refer to them (`beats[].line`, cues, `fetch N=`), but the list itself is 0-indexed in `set` paths.

| field | type | default | allowed |
|---|---|---|---|
| `who` | string | required | a key of `cast` |
| `text` | string | required | must contain spoken words, not only `[directions]` |
| `gap_after` | number | `audio.gap` | seconds of silence after this line, >= 0 |
| `audio` | string | `audio/NN.<ext>` (NN = 2-digit line number) | path relative to the episode folder; no `..`, not absolute |

Text in square brackets is a voice direction (`[exasperated]`, `[pause]`): sent to the voice model, stripped from captions. Clips can be `.mp3 .wav .m4a .ogg .flac .aac`.

## beats

Each beat targets one line (`line`, 1-based) and does exactly one of: a gesture, a face change, or scaling a landmark.

| field | type | default | notes |
|---|---|---|---|
| `line` | int | required | 1 to the number of lines |
| `span` | `[from, to]` | `[0, 1]` | fractions of that line's duration, `0 <= from < to <= 1` |
| `gesture` | string | | `raise_arm`, `point`, `shrug`, `hand_on_heart`, `cross_arms`, `wave`, `laugh`, `nod`. Needs `who` |
| `face` | object | | `{brow, eyes, smile}`, at least one. Needs `who` |
| `target` | string | | `landmark.left` or `landmark.right`. Needs `scale` |
| `scale` | `[from, to]` | | two positive numbers. Scale is animated linearly across the span, then holds the end value. Before the first scale beat the landmark holds that beat's `from` |
| `who` | string | | a cast id (required for `gesture` and `face`) |

`face` fields: `brow` -1 (angry) to 1 (worried), `eyes` 0.6 (squint) to 1.4 (wide), `smile` -1 to 1. Omitted fields default to `brow` 0, `eyes` 1, `smile` 0 for the span. Gestures blend in and out over 12 frames, faces over 8.

`raise_arm` and `wave` during the speaker's own close-up make `plan` print a warning (the hand may cross the face).

```json
{ "line": 4, "span": [0.35, 0.72], "gesture": "raise_arm", "who": "jake" },
{ "line": 4, "target": "landmark.right", "scale": [0.55, 1.9] },
{ "line": 5, "face": { "smile": 0.4 }, "who": "ellie" }
```

## shots

`"auto"` (default) lets the planner cut the video. Or give an explicit list of shots, each `{at, type, on, target, lens, fstop}`.

| field | type | notes |
|---|---|---|
| `at` | cue | required, when the shot starts (see below) |
| `type` | string | required, one of the shot types |
| `on` | cast id | required for `ots`, `cu`, `react`; if given on any type it must be a valid cast id |
| `target` | string | `landmark.left` or `landmark.right`; required for `landmark` and `landmark_wide` |
| `lens` | number > 0 | focal length in mm, overrides the type's default |
| `fstop` | number > 0 | aperture, overrides the type's default |

### Cue syntax

| cue | meaning |
|---|---|
| `"line:3"` | 0.12 s before line 3 starts |
| `"line:3+40%"` | 40 % into line 3 |
| `"line:3+1.5s"` | 1.5 s after line 3 starts |
| `12.5` | 12.5 seconds from the start (a plain number) |

Anything else is rejected. Line numbers are 1-based. Explicit shots are sorted by time and each runs until the next one starts. An establishing `wide` shot is added at 0 unless one of your shots lands on frame 0. Two cues on the same frame, or a cue past the end of the video, is an error.

### Shot types

| type | needs | framing (default lens / f-stop) |
|---|---|---|
| `wide` | | establishing from the near lawn, whole group plus houses, slow dolly in (32 mm, f/8) |
| `two` | | whole group full-body, gentle dolly (40 mm, f/5.6) |
| `ots` | `on` | over the shoulder of the listener onto `on` (42 mm, f/2.8) |
| `cu` | `on` | chest-up close-up of `on` (50 mm, f/2.2) |
| `react` | `on` | same framing as `cu`, on the listener |
| `landmark` | `target` (and `on`) | low angle near the listener's shoulder, looking up past `on` at the landmark (30 mm, f/8) |
| `landmark_wide` | `target` | wide low view of the group with the landmark filling the background (28 mm, f/8) |
| `outro` | | two-shot pulling back (34 mm) |

The listener is the nearest other cast member to `on` by `x`. The landmark type works best with `on` set to the speaker.

## shot_rules

Used only with `shots: "auto"`.

| field | type | default | notes |
|---|---|---|---|
| `max_len` | number | `5.0` | seconds; longer lines are split into several shots. > 0 |
| `min_len` | number | `1.6` | shortest shot in seconds. > 0 and <= `max_len` |
| `establishing` | number | `1.6` | seconds of opening wide shot after the lead-in. >= 0 |
| `outro` | number | `1.4` | seconds the closing outro shot lasts. >= 0.1 |
| `reactions` | bool | `true` | allow a listener cutaway in the middle of long (3+ shot) lines |

## captions

| field | type | default | allowed |
|---|---|---|---|
| `style` | string | `pop` | `pop`, `clean`, `karaoke` |
| `max_words` | int | `4` | >= 1, words per chunk |
| `max_chars` | int | `20` | >= 1, characters per chunk |
| `uppercase` | bool | `true` | |
| `title` | bool | `true` | opening title card, first 3.2 s |
| `colors` | object | first three cast members: `#ffffff`, `#ffe27a`, `#9fe8ff` | `{cast id: #rrggbb}`; ids must be in `cast` |

| style | look |
|---|---|
| `pop` | bold chunks that pop in (86 % to 100 % over 90 ms), size 74, outline 7 |
| `clean` | smaller chunks, no pop, soft shadow, size 64 |
| `karaoke` | three-chunk pages, the current chunk highlighted, size 64 |

Chunk timing is proportional to characters, so it can drift a few hundred ms on 4-word chunks.

## audio

| field | type | default | allowed |
|---|---|---|---|
| `lead` | number | `0.6` | seconds of silence before the first line, >= 0 |
| `gap` | number | `0.35` | seconds between lines, >= 0 (per line: `gap_after`) |
| `tail` | number | `1.2` | seconds after the last line, >= 0 |
| `ambience` | string | `park` | `park` (noise and bird chirps), `street` (low rumble), `none` |
| `ambience_db` | number | `-34` | level of the ambience bed |
| `music` | string or null | `null` | audio file path, absolute or relative to the episode folder; checked at `mux` |
| `music_db` | number | `-20` | |
| `duck` | bool | `true` | duck music under dialogue |
| `lufs` | number | `-14` | loudness target (true peak -1 dB) |

Audio-only changes need just `stickman mux`.

## grade

| field | type | default | allowed |
|---|---|---|---|
| `preset` | string | `warm-film` | `warm-film` (soft vignette, fine grain), `clean` (none), `punchy` (stronger vignette, contrast 1.06, saturation 1.12) |

## render

| field | type | default | allowed |
|---|---|---|---|
| `quality` | string | `final` | `final`, `draft` |
| `samples` | int | `24` | >= 1 (EEVEE samples at `final`) |

`draft` renders at half resolution, 8 samples, no depth of field. The `--draft` flag on `stills`, `render`, `mux`, `all` does the same for one run without editing the file, and `mux --draft` writes `out/<slug>_draft.mp4`.

## Editing with `set`

```bash
stickman set <episode> world.time=golden cast.jake.look.hat=beanie
```

- Each argument is `path=value`. The value is parsed as JSON if valid, otherwise it is kept as a string: `world.time=golden`, `cast.ellie.look.glasses=true`, `cast.ann.look.top_color=#ff8800`, `'lines[0].text="Hi"'`. Quote the whole argument in the shell when the value contains quotes or spaces.
- Paths use dots for objects and `[n]` for lists. List indexes are **0-based**: `lines[0].text` is line 1.
- Alias: `line:N.` is **1-based** and expands to `lines[N-1].`, so `'line:4.text="..."'` is `lines[3].text`.
- All assignments are applied together, the result is validated, and nothing is written if validation fails.
- `set` can create `world`, `captions`, `audio`, `grade`, `render`, `shot_rules`, `world.palette`, `world.landmarks`, `world.landmarks.left|right`, `captions.colors`, and `cast.<id>.look|voice`. Any other missing parent is treated as a typo and rejected.
- It cannot append to a list (`lines[8]` past the end fails); edit the file to add lines or beats, or replace a whole list: `'beats=[{"line":1,"gesture":"wave","who":"ann"}]'`.

## Examples

### Minimal

```json
{
  "title": "Tea or Coffee",
  "cast": {
    "ellie": { "preset": "red-coat-bun" },
    "jake": { "preset": "olive-bomber-cap" }
  },
  "lines": [
    { "who": "ellie", "text": "[dry] Tea. Obviously." },
    { "who": "jake", "text": "Obviously coffee." }
  ]
}
```

Vertical, 24 fps, afternoon, hospital on the left and civic "STATE" on the right, pop captions, warm-film grade, park ambience.

### Customized, three characters, horizontal

```json
{
  "title": "Three Way Debate",
  "format": "horizontal",
  "world": {
    "time": "dusk",
    "landmarks": {
      "left": { "kind": "school", "label": "SCHOOL" },
      "right": { "kind": "tower", "label": "TWR" }
    }
  },
  "cast": {
    "ann": { "name": "Ann", "preset": "teal-hoodie", "look": { "glasses": true } },
    "bob": { "name": "Bob", "preset": "navy-coat-scarf", "look": { "hat": "beanie" } },
    "cy":  { "name": "Cy",  "preset": "coral-tee-beret", "look": { "build": 0.9 } }
  },
  "lines": [
    { "who": "ann", "text": "[amused] So who pays for the school?" },
    { "who": "bob", "text": "Not the tower, apparently.", "gap_after": 0.6 },
    { "who": "cy",  "text": "[sincere] Everyone, a little." }
  ],
  "beats": [
    { "line": 2, "target": "landmark.right", "scale": [1, 1.6] },
    { "line": 3, "gesture": "hand_on_heart", "who": "cy" }
  ],
  "captions": { "style": "karaoke", "colors": { "ann": "#ffffff", "bob": "#ffe27a", "cy": "#9fe8ff" } },
  "audio": { "ambience": "street", "music": "music/bed.mp3", "music_db": -22 },
  "grade": { "preset": "punchy" }
}
```

### Explicit shot override

```json
{
  "shots": [
    { "at": "line:1", "type": "ots", "on": "ellie" },
    { "at": "line:2", "type": "cu", "on": "jake", "lens": 60 },
    { "at": "line:3+40%", "type": "landmark", "on": "ellie", "target": "landmark.right" },
    { "at": 9, "type": "outro" }
  ]
}
```

No `wide` is listed at frame 0, so an establishing wide is inserted. Check the result with `stickman stills <episode>`.
