# episode.json reference

One `episode.json` per episode drives everything. Only `title`, `cast` and `lines` are required (`cast` may be empty `{}` when a `narrator` is set). Unknown fields are rejected, and every error names the field path (`lines[3].who: unknown cast id "jak"`) and exits with code 2.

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
| `narrator` | object | none | off-screen narrator, see [narrator](#narrator) |
| `cast` | object | required | 1 to 3 characters (0 to 3 with a `narrator`) |
| `lines` | list | required | non-empty |
| `beats` | list | `[]` | gestures, faces, landmark scaling, crowd actions, time-of-day changes |
| `cards` | list | `[]` | on-screen cards, see [cards](#cards) |
| `blocking` | list | `[]` | v3: who is where, walking, sitting, effects; see [v3](#v3-sets-and-blocking) |
| `shots` | `"auto"` or list | `"auto"` | |
| `shot_rules` | object | see below | only used when `shots` is `"auto"` |
| `captions` | object | see below | |
| `audio` | object | see below | |
| `grade` | object | `{"preset": "warm-film"}` | |
| `render` | object | see below | |
| `segments` | list | one implicit segment | long videos: `[{"id": "s01", "at": 0}, {"id": "s02", "at": "line:8"}]`, see [segments](#segments) |
| `style` | object | see [style](#style) | taste parameters of the engine's own choices; every default equals the built-in behaviour |
| `engine`, `assets`, `output` | objects | none | schema 2 only, see [Schema 2](#schema-2-the-explicit-contract) |

## world

| field | type | default | allowed |
|---|---|---|---|
| `preset` | string | `suburb` | `suburb` (the only world) |
| `time` | string | `afternoon` | `afternoon`, `golden`, `dusk`, `overcast` |
| `landmarks` | object | left `hospital:"H"`, right `civic:"STATE"` | keys `left` and `right` only; each is a landmark |
| `palette` | object | the world's palette | override any key below |
| `crowd` | object | none (no extras) | see [world.crowd](#worldcrowd) |
| `sets` | object | none | v3: extra places from the library, see [v3](#v3-sets-and-blocking) |

Landmarks sit at the two ends of the street. Giving only `left` keeps the default `right`.

| landmark field | type | default | allowed |
|---|---|---|---|
| `kind` | string | required if the side is given | `hospital`, `civic`, `tower`, `school`, `shop`, `bank`, `factory` |
| `label` | string | `""` | text on the sign (not length-checked; the sign has a fixed size, so long text may not fit) |
| `color` | `#rrggbb` | per kind: hospital `#3f78c8`, civic `#c3c6cf`, tower `#5d8fb8`, school `#b5654a`, shop `#e0a040`, bank `#d8c27a`, factory `#a65a48` | |

`palette` keys (values `#rrggbb`; `houses`, `roofs`, `trees` take a list of them): `lawn`, `walk`, `curb`, `road`, `road_line`, `edge_line`, `houses`, `roofs`, `trees`, `hedge`, `trunk`, `glass`, `trim`.

`bank` has columns and a "$" pediment; `factory` has a saw-tooth roof and a chimney.

### world.crowd

Extras: full characters standing and walking around the street. They have no lip-sync; they breathe, sway, turn their heads and blink. Setting `count` above 0 turns the crowd on.

| field | type | default | allowed |
|---|---|---|---|
| `count` | int | `0` | 0 to 30 |
| `spread` | string | `street` | `street` (sidewalks and road), `sidewalks`, `around` (a loose ring 3 to 7 m around the cast) |
| `looks` | string or list | `mixed` | `mixed` (random presets with muted colours, never the cast's presets or top colours, no two neighbours alike), a preset id, or a non-empty list of preset ids (used in turn) |
| `seed` | int | episode `seed` + 1 | same crowd for the same seed |

Extras keep 1 m from each other and 1.5 m from the cast, stay out of the camera corridor in front of the cast, and face roughly toward the cast. If they do not all fit, `plan` warns and places fewer. Ids `x01`, `x02`, … are used internally, so a cast id like that is rejected.

## narrator

An off-screen voice. It is never drawn.

| field | type | default | allowed |
|---|---|---|---|
| `name` | string | `Narrator` | display name |
| `voice` | object | none | `{voice_id, label, model}`, same as a [cast voice](#voice) |

With a `narrator`, `lines[].who` may be `"narrator"` (a reserved id: not a cast key). Narrator lines are voiced, fetched and captioned like any line; the camera treats them as b-roll (see [lines[].focus](#lines) and [shot planning](#shot-types)). `stickman new <dir> --narrator [--narrator-voice ID]` adds the block.

## cast

An object of `<id>: {...}`. The id (lowercase is safest: it appears in `set` paths and in `lines[].who`) is any key except `narrator` and `x01`-style ids. Order matters: characters stand left to right in the order listed. Without a `narrator` the cast has 1 to 3 characters; with one, 0 to 3.

| field | type | default | allowed |
|---|---|---|---|
| `name` | string | the id, title-cased | display name |
| `preset` | string | `red-coat-bun` (the first preset) | any id from `stickman presets characters` |
| `look` | object | `{}` | overrides on top of the preset, see below |
| `voice` | object | none | `{voice_id, label, model}` |
| `x` | number | evenly spaced 1.2 m apart, centred on 0 | metres along the street |
| `turn` | number | `30` | degrees each character turns from facing the group toward the camera |

A character at the group's centre (for example the middle of three) faces straight ahead. `turn` is ignored for them. A single character always faces the camera, turned 20 degrees toward screen centre (`turn` is ignored), and close-ups frame them from the front as if a listener stood in front of the camera. A single cast never gets `ots` or `react` shots: the planner alternates `cu` and `two`.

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
| `who` | string | required | a key of `cast`, or `narrator` when a `narrator` is set |
| `text` | string | required | must contain spoken words, not only `[directions]` |
| `gap_after` | number | `audio.gap` | seconds of silence after this line, >= 0 |
| `pause_after` | number | `audio.gap` | same as `gap_after` (schema 2 name); not both |
| `display` | string | `text` | caption text when it should differ from what is spoken (`"2026"` for "twenty twenty six"); needs words |
| `id` | string | `L01`, `L02`... | unique name `[A-Za-z0-9][A-Za-z0-9_-]{0,31}`; shown by `stickman animatic --ids` |
| `audio` | string | `audio/NN.<ext>` (NN = 2-digit line number) | path relative to the episode folder; no `..`, not absolute |
| `focus` | string | none | narrator lines only. What the camera opens on: `town` (overhead), `crowd`, `landmark.left`, `landmark.right`, `set:<set id>[.<cam>]` (v3), or a cast id (close-up if that character has a gesture or face beat on the line or is the only cast member, else a two-shot). Unset: the planner rotates through overhead, wide, crowd (if any) and two-shot, with a crowd or world beat on the line steering it |

Text in square brackets is a voice direction (`[exasperated]`, `[pause]`): sent to the voice model, stripped from captions. Clips can be `.mp3 .wav .m4a .ogg .flac .aac`.

## beats

Each beat targets one line (`line`, 1-based) and does exactly one of `gesture`, `face`, `target`, `crowd` or `world`: a gesture, a face change, scaling a landmark, a crowd action, or a time-of-day change.

| field | type | default | notes |
|---|---|---|---|
| `line` | int | required | 1 to the number of lines |
| `span` | `[from, to]` | `[0, 1]` | fractions of that line's duration, `0 <= from < to <= 1` |
| `gesture` | string | | `raise_arm`, `point`, `shrug`, `hand_on_heart`, `cross_arms`, `wave`, `laugh`, `nod`. Needs `who` |
| `face` | object | | `{brow, eyes, smile}`, at least one. Needs `who` |
| `target` | string | | `landmark.left` or `landmark.right`. Needs `scale` |
| `scale` | `[from, to]` | | two positive numbers. Scale is animated linearly across the span, then holds the end value. Before the first scale beat the landmark holds that beat's `from` |
| `who` | string | | a cast id (required for `gesture` and `face`) |
| `crowd` | string | | a crowd action, see [crowd beats](#crowd-beats) |
| `share` | number | `1` | crowd beats only, 0 to 1 |
| `toward` | string | | crowd beats only, a cast id |
| `world` | object | | `{"time": <time>}`, see [world beats](#world-beats) |

`face` fields: `brow` -1 (angry) to 1 (worried), `eyes` 0.6 (squint) to 1.4 (wide), `smile` -1 to 1. Omitted fields default to `brow` 0, `eyes` 1, `smile` 0 for the span. Gestures blend in and out over 12 frames, faces over 8.

`raise_arm` and `wave` during the speaker's own close-up make `plan` print a warning (the hand may cross the face).

```json
{ "line": 4, "span": [0.35, 0.72], "gesture": "raise_arm", "who": "jake" },
{ "line": 4, "target": "landmark.right", "scale": [0.55, 1.9] },
{ "line": 5, "face": { "smile": 0.4 }, "who": "ellie" }
```

### Crowd beats

Need `world.crowd.count` > 0 (otherwise `plan` warns and ignores the beat).

| action | what the extras do |
|---|---|
| `cheer` | both arms up, small bounces, smiling |
| `shrug` | both forearms palms-up, shoulders up |
| `nod` | two nods |
| `laugh` | head back, quick bounces |
| `point` | an arm aims at `toward` (required) |
| `look` | turn to face `toward` (required) and keep facing it until a later `look` or move. Instantaneous: `span` is ignored apart from its start |
| `freeze` | idle breathing stops for the span ("time stands still") |
| `gather` | walk to a ring 1.6 to 3.5 m around `toward` (default: the cast centre) |
| `scatter` | walk off screen (to \|x\| 16.5 or more) and stay gone until a `return` |
| `return` | walk back to their starting spots (only those who are away) |

`share` (default 1) picks a seeded subset of the extras: `0.5` is half. `toward` is a cast id and is rejected on non-crowd beats. Walking actions take as long as the walk needs at 2.2 m/s: if the `span` is shorter, `plan` extends it and warns, so give walking beats most of a line (`span` `[0, 1]`). `plan` also warns when nobody can act (everyone already gone, nobody away for a `return`, `share` 0).

```json
{ "line": 2, "span": [0.3, 0.9], "crowd": "cheer", "share": 0.7 },
{ "line": 7, "span": [0.0, 1.0], "crowd": "scatter", "share": 0.5 },
{ "line": 8, "span": [0.3, 1.0], "crowd": "gather", "toward": "mayor", "share": 0.8 },
{ "line": 9, "crowd": "look", "toward": "mayor" }
```

### World beats

`{ "line": 4, "span": [0, 1], "world": { "time": "golden" } }`: over the span the sun, sky and ambient light crossfade from the current time of day to `time` (`afternoon`, `golden`, `dusk`, `overcast`), then hold. The object may only contain `time`. Chain several for afternoon, golden, dusk. Street lamps start to glow as the light gets dim (faintly at `dusk`).

## cards

On-screen text: a stamp word, a banner, a corner tag, a counter running from one number to another. Cards are drawn at mux time (they live in `build/captions.ass`, not in the scene), so **editing cards needs only `stickman mux`, no re-render**.

| field | type | default | notes |
|---|---|---|---|
| `at` | cue | required | when the card appears; same [cue syntax](#cue-syntax) as shots. A cue before 0 clamps to 0; past the end of the video is an error at `plan` |
| `style` | string | required | `stamp`, `banner`, `corner`, `counter` |
| `text` | string | required (not for `counter`) | the words |
| `dur` | number | `1.8`; `corner` `3.5` | seconds on screen, > 0 |
| `pos` | string | `top` (every style) | `top`, `center`, `bottom` |
| `from`, `to` | number | required for `counter` | start and end values; only on `counter` |
| `prefix`, `suffix` | string | `""` | around the number, e.g. `"$"`, `" workers"`; only on `counter` |
| `decimals` | int | `0` | 0 to 4; only on `counter` |

| style | look |
|---|---|
| `stamp` | huge yellow (`#ffd84a`) word with a black outline, pops from 135 % to 100 % with a slight tilt, fades out at the end. Size 150 |
| `banner` | full-width black bar (70 % opaque) with white text that slides in from the left. Size 64 |
| `corner` | small tag at the top-left corner (white text on a dark box). Size 48. May overlap another card |
| `counter` | big number counting from `from` to `to` (eases out over the first 75 % of `dur`, then holds), with thousands separators. Turns red when it ends lower than it started, green when higher. Size 170 |

Vertical position (fraction of the frame height, at `top` / `center` / `bottom`; override with [`style.captions.card_anchors`](#style)): `stamp` 12 % / 38 % / 56 %, `banner` 14 % / 36 % / 56 %, `corner` 3 % / 36 % / 56 %, `counter` 12 % / 38 % / 56 %. The defaults are a top band, clear of the captions (lower part of the frame) and of the faces in centred close-ups; `center` and `bottom` can cover both. Sizes are fitted so the text never wraps: stamp, banner and counter text shrinks to fit 90 % of the width (a very long stamp text becomes small).

Rules:
- Two cards may not overlap in time unless one is a `corner`. `stickman set`/validation reports this for numeric cues, and `plan` for every cue (exit 2, with the card numbers).
- The opening title (`captions.title`, 0 to `style.captions.title_dur`, default 3.2 s) gives way to a card: if a non-`corner` card starts before the title ends, the title is cut short to end 0.1 s before it, and skipped when that leaves under 0.8 s. `plan` prints a warning either way. A `corner` card never affects the title.

```json
{ "at": "line:2", "text": "MARKET DAY", "style": "stamp" },
{ "at": "line:5", "text": "9 AM", "style": "corner", "dur": 4.0 },
{ "at": "line:7+10%", "style": "counter", "from": 1000, "to": 12, "suffix": " stalls", "dur": 3.0 }
```

## shots

`"auto"` (default) lets the planner cut the video. Or give an explicit list of shots, each `{at, type, on, target, lens, fstop}`.

| field | type | notes |
|---|---|---|
| `at` | cue | required, when the shot starts (see below) |
| `type` | string | required, one of the shot types |
| `on` | cast id | required for `ots`, `cu`, `react`; if given on any type it must be a valid cast id (not `narrator`) |
| `target` | string | `landmark.left` or `landmark.right`; required for `landmark` and `landmark_wide` |
| `lens` | number > 0 | focal length in mm, overrides the type's default |
| `fstop` | number > 0 | aperture, overrides the type's default |
| `set`, `cam`, `push` | v3: see [v3](#v3-sets-and-blocking); `type` may also be `set` |

### Cue syntax

| cue | meaning |
|---|---|
| `"line:3"` | `style.shots.preroll` (default 0.12 s) before line 3 starts |
| `"line:3+40%"` | 40 % into line 3 |
| `"line:3+1.5s"` | 1.5 s after line 3 starts |
| `12.5` | 12.5 seconds from the start (a plain number) |

Anything else is rejected. Line numbers are 1-based. Explicit shots are sorted by time and each runs until the next one starts. An establishing `wide` shot is added at 0 unless one of your shots lands on frame 0 (`style.shots.explicit_opener`: false starts your first shot at 0 instead). Two cues on the same frame, or a cue past the end of the video, is an error.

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
| `crowd` | | from 9 m back and 4.5 m up, aimed at the centre of the visible extras at the middle of the shot, slow sideways dolly (30 mm, f/8). `plan` writes the position |
| `overhead` | | high three-quarter view down the middle of the street (landmarks are out of frame; use `landmark_wide` for them), slow push in: the "model town" look (32 mm, f/11) |

The listener is the nearest other cast member to `on` by `x`. The landmark type works best with `on` set to the speaker. `crowd` and `overhead` need no cast and are what the auto planner uses for narrator (b-roll) lines: it opens with `overhead` when the first line is a narrator line, and long narrator lines are cut again every `max_len` seconds through `crowd`, `wide`, `overhead`, `two`.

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
| `title` | bool | `true` | opening title card, first `style.captions.title_dur` seconds (default 3.2) |
| `colors` | object | first three cast members: `#ffffff`, `#ffe27a`, `#9fe8ff`; `narrator` `#ffffff` | `{cast id: #rrggbb}`; ids must be in `cast`, or be `narrator` when a `narrator` is set |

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
| `lufs` | number | `-14` | loudness target (true peak: `style.audio.true_peak`, default -1 dB) |

Audio-only changes need just `stickman mux`, and so do caption, grade and [card](#cards) changes.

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

## style

Optional. Every choice the engine makes by itself is a named parameter here; each default reproduces the built-in behaviour, so a file without `style` renders exactly as before. Keys are validated like every other block: an unknown key is an error with its path and the valid names. Groups merge key by key.

| key | type | default | notes |
|---|---|---|---|
| `shots.preroll` | number | `0.12` | seconds a cut or a bare `line:N` cue lands before the line starts; 0 to 2. Also used by card, blocking and thumbnail cues |
| `shots.opener` | string | `wide` | first shot of the auto planner: `wide`, `overhead`, `two` (length: `shot_rules.establishing`) |
| `shots.explicit_opener` | bool | `true` | explicit `shots`: insert an establishing `wide` at 0 when the first entry starts later; false: the first entry starts at 0 |
| `shots.two_every` | int | `3` | every Nth line (shorter than `max_len`) opens on `two`; `0` never |
| `shots.speaker_first` | string | `ots` | `ots` or `cu`: the first shot type of a split line, alternating with the other |
| `shots.react_cap` | number | `2.2` | seconds, longest `react` cutaway; > 0 |
| `shots.landmark_beats` | bool | `true` | scale beats on a landmark force a `landmark` shot |
| `shots.outro` | bool | `true` | auto planner ends with an `outro` shot (`shot_rules.outro` seconds) |
| `shots.broll` | list | `["crowd","wide","overhead","two"]` | narrator b-roll types in rotation order; distinct subset of those four, must include `wide` or `overhead` |
| `captions.font` | string | `Liberation Sans` | font family for captions, title and cards |
| `captions.margin_bottom` | object | `{"vertical": 600, "horizontal": 150, "square": 200}` | caption bottom margin in px, per format |
| `captions.title_dur` | number | `3.2` | seconds the opening title shows, >= 0 |
| `captions.title_case` | string | `upper` | `upper` or `as-is` |
| `captions.title_split` | bool | `true` | two lines, split at the middle word |
| `captions.title_accent` | `#rrggbb` or null | `#ffd040` | colour of the second title line; null = none |
| `captions.card_anchors` | object | see [cards](#cards) | `{card style: {top, center, bottom}}`, fractions of the height, 0 to 1 |
| `thumb.at` | cue or null | `null` | thumbnail frame; null = widest mouth in the first `cu`. `stickman thumb --frame N` / `--at CUE` override |
| `acting.talk_arms` | number >= 0 | `1.0` | idle arm movement while talking (0 = still) |
| `acting.talk_body` | number >= 0 | `1.0` | idle spine, head and hip movement while talking |
| `acting.listen_nod` | number >= 0 | `1.0` | the listener's idle nods |
| `acting.blink_interval` | `[min, max]` or null | `[2.4, 5.0]` | seconds between blinks; null = none |
| `audio.duck_threshold` | number | `0.03` | music ducking sidechain threshold, 0 to 1 |
| `audio.duck_ratio` | number | `8` | music ducking ratio, 1 to 20 |
| `audio.true_peak` | number | `-1.0` | loudness true-peak ceiling in dBTP, -9 to 0 |

Gestures and face beats are explicit cues and are not affected by `acting`. Acting changes need a render; caption, card, thumbnail and audio keys need only `stickman mux` (or `thumb`).

```json
"style": { "shots": { "two_every": 0, "preroll": 0 }, "acting": { "talk_arms": 0, "listen_nod": 0 }, "captions": { "title_case": "as-is" } }
```

## graphics

Optional list of 2D elements drawn by headless Chrome over (or, in `board` mode, instead of) the picture. Full contract: SPEC.md section 12. Needs Google Chrome or Chromium (`STICKMAN_CHROME`, `style.graphics.browser`, or a browser on PATH); nothing is looked for when the episode has no `graphics`. Linux and macOS only.

Every item: `id`, `type`, `at`, `until` (cues as in `shots`; `until` is the first frame where it is gone), plus optional `anchor`, `mode` (`overlay`, `board`), `in`, `out` (`{verb, dur, ease}`; verbs `cut`, `fade`, `scale`, `draw_on`, `type_on`), `steps`, `reveal` (`together`, `sequence`), `emphasize` (`pulse`, `underline`, `color`), `move`, `transform`, `size`, `style`, `template`, `params`. Unknown fields are errors.

| type | content fields |
|---|---|
| `title`, `lower_third` | `text`, `sub` |
| `chapter` | `number`, `text`, `sub` |
| `label`, `highlight` | `text` |
| `callout` | `text`, `target` |
| `arrow`, `line` | `from`, `to` (anchors instead of `anchor`) |
| `bracket` | `from`, `to`, `text`, `side` (`left` or `right` of the from-to direction), `depth` |
| `box`, `circle` | optional `text`; `size` |
| `image` | `src` (inside the episode folder or the library), `licence`, `alt`; `size` |
| `counter` | `count` (`from`, `to`, `dur`, `ease`, `at`, `format`), `text` |
| `bar_chart`, `line_chart` | `data` (`label`, `value`), `max`, `format`, `value_labels`; `size` |
| `diagram` | `nodes`, `edges`, `layout` (`row`, `column`, `grid`, `ring`, `explicit`); `size` |
| `timeline` | `events` (`label`, `pos` 0 to 10, `text`); `size` |

Anchors: `{"grid": "top"|"bottom"|"left"|"right"|"center"|"upper_third"|"lower_third"|"top_left"|"top_right"|"bottom_left"|"bottom_right", "x", "y", "pivot"}` (offsets in percent of the frame), or 3D: `{"cast": "ann", "part": "head"|"hand_left"|"hand_right", "dx", "dy", "offscreen": "hold"|"hide"}`, `{"prop": "<set>.<part>"}`. `hide` (default) removes the element while the anchor is off screen, `hold` keeps it where the anchor was last on screen.

`style.graphics` tokens (all optional; defaults are plain): `font` (`family`, `files` of `{file, weight, style, licence, source}`), `weights`, `sizes` (`title`, `label`, `body`, `number`), `colors` (`ink`, `paper`, `accent`, `muted`, `board`), `stroke`, `radius`, `shadow`, `plate`, `ease` (`linear`, `in_quad`, `out_quad`, `in_out_quad`, `in_cubic`, `out_cubic`, `in_out_cubic`, `out_back`), `dur_in`, `dur_out`, `dur_step`, `min_size`, `safe_area`, `offscreen`, `captions_on_top` (default `true`: captions above the graphics), `browser`. `safe_area`, `captions_on_top` and `browser` are episode-wide.

`plate`: `true`, `false` or `"auto"`, per item or as a `style.graphics` token. `auto` adds the standard plate (types that have one) only when the text's worst-case contrast over the rendered 3D frames is below `style.graphics.plate_contrast` (default 4.5); until the frames exist it stays plateless. `style.shadow` (also per item, also on `highlight`) draws a paper-coloured halo around text without a plate. A highlight's band opacity is its `strength` param (default 0.45; `"params": {"strength": 0.8}`). `render`, `mux` and `graphics` warn about every item whose worst-case contrast ends below 3.0; `build/graphics_report.json` has the measurements (contrast over the glyph boxes, item overlaps, caption overlap, text and stroke safe-area, SPEC 12.5). `stickman graphics` shows each item at its first fully shown frame (after its `in` verb), not at `at`. `validate` needs no browser (it only warns); the browser is needed from `graphics`, `render`, `stills`, `animatic` and `mux` on.

Environment: `STICKMAN_CHROME` (browser name or path, wins over `style.graphics.browser`), `STICKMAN_CHROME_NO_SANDBOX` (adds `--no-sandbox`; also added automatically when running as root).

```json
{
  "style": { "graphics": { "colors": { "accent": "#c2410c", "board": "#0f172a" }, "sizes": { "title": 80 } } },
  "graphics": [
    { "id": "name", "type": "label", "text": "Ann", "at": "line:2", "until": "line:3",
      "anchor": { "cast": "ann", "part": "head", "dy": -3 }, "in": { "verb": "type_on", "dur": 0.4 } },
    { "id": "waits", "type": "bar_chart", "data": [{ "label": "Mon", "value": 12 }, { "label": "Tue", "value": 18 }],
      "format": { "suffix": " min" }, "at": "line:4", "until": "line:4+3s", "anchor": { "grid": "lower_third" },
      "size": { "w": 80, "h": 22 }, "steps": [{ "at": "line:4+0.5s" }, { "at": "line:4+1.2s" }] },
    { "id": "recap", "type": "title", "text": "Recap", "mode": "board", "at": "line:5+2.8s", "until": "line:5+4.2s",
      "anchor": { "grid": "center" } }
  ]
}
```

A complete episode using every element is `tests/fixtures/graphics/episode.json`.

## Fixed behaviour (not parameters yet)

These choices are built in and have no `style` key:
- the auto planner always has a first (establishing) shot; only its type and length are parameters;
- with a single cast member the auto planner alternates `cu` and `two` (every other `cu` at lens 62);
- an auto-planned episode whose first line is a narrator line opens on `overhead`;
- music ducking attack (20 ms) and release (300 ms);
- size, outline and margin of the opening title and of the thumbnail title.

## Schema 2: the explicit contract

A file with an `engine` block is **schema 2**: written by a program, checked against `stickman caps --json`, and free of the engine's own taste. Files without it are schema 1 and render exactly as before. `stickman validate <dir> --json` returns `{"ok", "errors": [{path, message, fix}], "warnings"}` (exit 2 on errors); full rules in SPEC section 11.

```json
{
  "engine": { "schema": 2, "requires": "4.0.0", "seed": 3 },
  "assets": { "street": 1 },
  "output": { "profiles": { "animatic": { "width": 540, "height": 960, "fps": 24, "samples": 4, "dof": false } } },
  "cast": { "ann": { "name": "Ann", "acting": { "talk_arms": 0.6, "blink_interval": [3, 6] } } },
  "lines": [ { "who": "ann", "text": "Twenty twenty six.", "display": "2026.", "pause_after": 0.8, "id": "open" } ],
  "shots": [ { "at": 0, "type": "wide" }, { "at": "line:1", "type": "cu", "on": "ann" } ]
}
```

| field | rule |
|---|---|
| `engine.schema` | `2` |
| `engine.requires` | optional minimum engine version (`4.0.0`); a newer one is an error telling you to update the checkout |
| `engine.seed` | optional integer, replaces the top-level `seed` (both may be present only if equal) |
| `shots` | must be an explicit list; `"auto"` or missing is an error |
| `style.acting.talk_arms`, `talk_body`, `listen_nod` | default `0` (still); `blink_interval` stays `[2.4, 5.0]`. Set a value to switch the idle acting on |
| `cast.<id>.acting` | `{talk_arms, talk_body, listen_nod, blink_interval}` for one character (also allowed in schema 1) |
| `assets` | `{asset id: version}`; an id the library lacks or a version that differs is an error naming both versions; unpinned library assets the file uses are `validate` warnings |
| `output.profiles` | `final`, `draft`, `animatic`, `still`, each `{width, height, fps, samples, dof}`. Defaults: `final` format size and `render.samples`, dof on; `draft` half size, 8 samples, no dof; `animatic` half size, 4 samples, no dof; `still` as `final`. Sizes are even and keep the format's aspect; `final`/`draft` `fps` must equal `fps`. `render --draft` uses `draft` |

Related commands: `stickman caps [--json]` (everything the file may contain), `stickman still <dir> --at CUE [--profile P] [--out PNG]`, `stickman animatic <dir> [--ids] [--out MP4]`, `stickman resolve <dir>` (writes `build/resolved.json`: camera and head/body boxes per shot, SPEC 11.5) and `build/render_manifest.json` (written by `render` and `mux`: engine commit, tool versions, GPU, asset versions, input hashes).

## segments

For videos of several minutes. Each entry starts a segment at a cue; the first must be `0`, ids are unique slugs (`[a-z0-9][a-z0-9_-]{0,31}`), cues must be in time order, and each segment ends where the next starts. `stickman render` caches every segment by a hash of what can change its frames: edit a line or a blocking entry and only the segments near it are rendered again; a render that was interrupted resumes with the missing frames; `--force` renders everything. Adding `segments` to an existing episode that has extras changes their head-turn timing once (they draw from their own random stream); after that, the segments you choose do not change the picture beyond the GPU edge-pixel noise that SPEC section 8 measures, so cut them where the story pauses (every 30 to 60 seconds is a good size). Valid in schema 1 and 2. Without it the whole video is one segment. Details: SPEC section 11.8.

## Editing with `set`

```bash
stickman set <episode> world.time=golden cast.jake.look.hat=beanie
```

- Each argument is `path=value`. The value is parsed as JSON if valid, otherwise it is kept as a string: `world.time=golden`, `cast.ellie.look.glasses=true`, `cast.ann.look.top_color=#ff8800`, `'lines[0].text="Hi"'`. Quote the whole argument in the shell when the value contains quotes or spaces.
- Paths use dots for objects and `[n]` for lists. List indexes are **0-based**: `lines[0].text` is line 1.
- Alias: `line:N.` is **1-based** and expands to `lines[N-1].`, so `'line:4.text="..."'` is `lines[3].text`.
- All assignments are applied together, the result is validated, and nothing is written if validation fails.
- `set` can create `world`, `narrator`, `captions`, `audio`, `grade`, `render`, `shot_rules`, `engine`, `assets`, `output` (and `output.profiles.<name>`), `world.palette`, `world.landmarks`, `world.landmarks.left|right`, `world.crowd`, `narrator.voice`, `style` and its groups, `captions.colors`, and `cast.<id>.look|voice|acting`. Any other missing parent is treated as a typo and rejected.
- It cannot append to a list (`lines[8]` past the end fails); edit the file to add lines or beats, or replace a whole list: `'beats=[{"line":1,"gesture":"wave","who":"ann"}]'`.

## v3: sets and blocking

Optional and additive: an episode with none of the fields below renders as before. Assets and their marks/cams are listed in [LIBRARY.md](LIBRARY.md) (`stickman library show <id>`).

```json
{
  "world": { "sets": { "gate": { "use": "airport_gate", "params": { "board_rows": "GATE A  7H  BOARDING|GATE B  9H  ON TIME" } },
                       "cabin": { "use": "plane_cabin" } } },
  "blocking": [
    { "at": "line:1",     "place": { "ann": "gate.board", "bob": "gate.seat_1" } },   // cut: both appear at their marks
    { "at": "line:1",     "pose": { "bob": "sit" } },
    { "at": "line:2",     "walk": { "ann": "gate.window" }, "dur": 2.0 },             // walk: same set, needs dur
    { "at": "line:3",     "effect": "teleport_scan", "on": "ann", "dur": 1.2 },       // effect on a visible character
    { "at": "line:3+60%", "place": { "ann": "gate.seat_2" }, "pose": { "ann": "sit" } }
  ],
  "shots": [ { "at": "line:1", "type": "set", "set": "gate", "cam": "establish" },
             { "at": "line:2", "type": "set", "set": "gate", "cam": "board", "push": 0.5 } ]
}
```
(The `//` comments are for reading; JSON has none.)

**`world.sets`**: set id -> `{ "use": <library set id>, "params": {...} }`. Ids are slugs. `street` is reserved: it always exists (the v2 street built from `world.landmarks`/`crowd`) and cannot be redefined. `params` are checked against the asset's `asset.json` (unknown key, wrong type, bad enum, colour or range is an error naming asset and param); missing ones take defaults.

**`blocking`**: top-level list. Each entry has `at` (cue, same syntax as shots) and at least one of `place`, `walk`, `pose`, `effect`. Every cast member starts at `street.home`, standing, visible.

| key | value | rule |
|---|---|---|
| `place` | cast id -> `"<set>.<mark>"`, `"street.home"` or `null` | instant, meant for a cut. Takes the mark's position and facing. A mark makes the character visible; `null` hides them |
| `walk` | cast id -> `"<set>.<mark>"` | needs `dur` > 0 (seconds). Same set as the character's current one (use `place` to change set). Turns to the travel direction, then to the mark's facing over the last 0.3 s. The engine warns at render time if `dur` < distance / 1.8 m/s |
| `pose` | cast id -> `stand` or `sit` | instant; persists across `place` until the next `pose` |
| `effect` | library effect id | needs `on` (cast id) and `dur` > 0, optional `params`. Runs over `[at, at + dur]` |

- `dur` and `on` are only valid with `walk` / `effect`. `walk` and `effect` in one entry is an error: the entry has one `dur`, so use two entries.
- Visibility: an effect with `"reveals": true` (`teleport_in`) hides the character just before it starts and counts them visible from its end; if the same entry also `place`s them, they stay hidden until then. An effect with `"hides": true` (`teleport_out`) counts them hidden from its end. `walk`, `pose` or any non-revealing effect on a hidden character is an error, so a `walk` after a `teleport_in` must start after the effect ends.
- Effects on one character must not overlap. Entries apply in cue order; same frame, list order.
- Errors name the entry: unknown set, mark, cast id or effect; walk across sets; hidden character; missing `dur`. When any blocking cue is plain seconds, `validate`/`set` skip the order-dependent checks and `plan` re-checks them (exit 2).

**Shots.** `shots[]` gains `set`, `cam` and `push`, and the type `set`:

| field / type | rule |
|---|---|
| `type: "set"` | the set's named `cam` (default `establish`), static; `push` (metres, `set` shots only) adds a slow push toward the look point. Valid in any set; the street's `establish` is the v2 `wide` |
| `set`, `cam` | a set id and one of its cams; an unknown cam is an error |
| `cu`, `ots`, `two`, `wide`, `react` | frame the cast members who are in the shot's set at the shot's middle frame (a walker is framed where they are mid-shot; the camera does not follow). `set` is optional: default is the set of `on`, or of the first visible cast member, at the shot's start |
| `landmark`, `landmark_wide`, `crowd`, `overhead` | street only: another set is an error (explicit shots) or becomes a `set` shot (auto planner) |

With `shots: "auto"`, each `place` that moves someone into a different set inserts a cut to that set's `type: "set"` shot (dropped only if shorter than about 0.6 s). Explicit shot lists work better for set-heavy episodes.

**Narrator focus.** `lines[].focus` also accepts `"set:<set id>"` or `"set:<set id>.<cam>"`: the line opens on a `type: "set"` shot (cam default `establish`). Set and cam are validated.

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
  "title": "Three Voices",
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

### Narrator, crowd, cards and a world beat

```json
{
  "title": "Market Morning",
  "seed": 7,
  "world": {
    "time": "afternoon",
    "landmarks": { "left": { "kind": "shop", "label": "SHOP" }, "right": { "kind": "school", "label": "SCHOOL" } },
    "crowd": { "count": 14, "spread": "street", "looks": "mixed" }
  },
  "narrator": { "name": "Narrator", "voice": { "voice_id": "<voice id>", "model": "eleven_v4" } },
  "cast": {
    "mayor": { "name": "Mayor", "preset": "trench-glasses" },
    "nurse": { "name": "Nurse", "preset": "teal-hoodie" }
  },
  "lines": [
    { "who": "narrator", "text": "The market opens at nine.", "focus": "town" },
    { "who": "narrator", "text": "Everyone is already in the street.", "focus": "crowd" },
    { "who": "mayor", "text": "[calm] Welcome, everyone." },
    { "who": "narrator", "text": "By noon the light has turned." }
  ],
  "beats": [
    { "line": 2, "span": [0.3, 0.9], "crowd": "cheer", "share": 0.7 },
    { "line": 3, "span": [0.0, 0.5], "gesture": "hand_on_heart", "who": "mayor" },
    { "line": 4, "span": [0.0, 1.0], "world": { "time": "golden" } }
  ],
  "cards": [
    { "at": "line:2", "text": "9 AM", "style": "stamp" },
    { "at": "line:4+10%", "style": "counter", "from": 0, "to": 12, "suffix": " stalls", "dur": 3.0 }
  ],
  "captions": { "colors": { "mayor": "#ffe27a", "nurse": "#9fe8ff", "narrator": "#ffffff" } }
}
```
