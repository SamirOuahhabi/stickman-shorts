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
| `cast` | object | required | 1 to 6 characters (0 to 6 with a `narrator`) |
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

An object of `<id>: {...}`. The id (lowercase is safest: it appears in `set` paths and in `lines[].who`) is any key except `narrator` and `x01`-style ids. Order matters: characters stand left to right in the order listed. Without a `narrator` the cast has 1 to 6 characters; with one, 0 to 6. Default positions are 1.2 m apart, so six characters stand 6 m wide in either design. The `wide`, `two` and `outro` shots back off to keep the cast in frame, but never through the set: the engine ray-tests from the aim point toward the wanted camera position and stops 0.5 m short of the first wall or prop (people are see-through), never closer than the 3-person framing; the lens then widens to keep the group in frame (an explicit `lens` on the shot is kept). `resolve` lists such a clamp in the shot's `warnings`.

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
| `top` | string | `hoodie` | `hoodie`, `coat`, `jacket`, `tee`, `shirt` (short-sleeved, worn open over the `undershirt`) |
| `top_color` | `#rrggbb` | `#d9503f` | |
| `accent` | `#rrggbb` or null | null = lighter tint of `top_color` | cuffs, hem, trim |
| `bottom` | string | `pants` | `pants`, `shorts`, `skirt` |
| `bottom_color` | `#rrggbb` | `#2c3346` | |
| `shoes` | `#rrggbb` | `#f1ede6` | |
| `hat` | string | `none` | `none`, `cap`, `beanie`, `headband`, `beret` |
| `hat_color` | `#rrggbb` | `#f1e9d6` | classic: keep it light, dark hats vanish against the black head. On `bean`, while it is still this default, the hat is drawn dark slate (`#3d4a5c`) on light skin (lightness above 0.45) and stays cream on dark skin, so it always contrasts with the head; set a colour to override |
| `hair` | string | `none` | `none`, `bun`, `ponytail`, `spiky` (short tufts swept up; a hat other than `headband` covers them) |
| `scarf` | `#rrggbb` or null | null | null = no scarf |
| `glasses` | bool | `false` | |
| `build` | number | `1.0` | 0.85 to 1.2 (body width) |
| `height` | number | `1.0` | 0.9 to 1.1 |
| `face_scale` | number | `1.45` | 1.0 to 1.8 (feature size; 1.45 reads on phones). On `bean` it scales the eyes, brows and mouth around their designed size (1.45 = as designed) |
| `skin_color` | `#rrggbb` or null | not set | `bean` only: colour of the head and hands (unset = a light warm tone). Extras keep a muted version of their own: with `world.crowd.looks: mixed` the planner gives each extra one of six plain tones (`stickman caps --json`: `presets.looks.skin_tones`) from its own seeded stream. Like `hair_color` it is not in the defaults, so classic scene files do not change |
| `hair_color` | `#rrggbb` or null | not set | `bean` only (the classic head is black, its hair too): colour of `bun`, `ponytail`, `spiky` and the hair cap; unset = dark brown. Not part of the defaults, so classic scene files are unchanged |
| `beard` | string | not set | `bean` only: `none`, `short` (beard and moustache), `strap` (a thin chin strap along the jaw, no moustache); coloured `hair_color` mixed 30 % toward the skin |
| `headphones` | `#rrggbb` or null | not set | headphones in this accent colour |
| `headphones_on` | string | not set | `neck` (resting round it; leave `scarf` unset), `ears` (worn, the band over the hair; leave `hat` at `none`). Unset = `neck` |
| `undershirt` | `#rrggbb` or null | not set | `top: shirt` only: the tee under it (unset = cream) |
| `pattern` | string | not set | `none`, `splash`: paint marks over `top_color`, on any top |
| `pattern_colors` | list or null | not set | 1 to 8 `#rrggbb` for the pattern (unset = purple, yellow, lime, pink, teal) |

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
| `gain` | number | none | dB applied to this line's clip in `dialogue.wav`, -60 to 24 |
| `alignment` | list | none | `[{"w": "Hello", "s": 0.4, "e": 0.78}, ...]`: words with start and end in seconds, relative to the line's audio file (before `prep` trims its leading silence). Starts in order, `e >= s`, words may not overlap by more than 0.05 s, none may end more than 0.1 s past the clip. Enables `line:N@word:K` cues and word-timed captions, see [word timing](#word-timing-and-captions) |
| `emphasis` | list | none | words of the caption text (`display`, else `text`) to set in `style.captions.emphasis_color` / `emphasis_scale`; words not in the line are errors |
| `id` | string | `L01`, `L02`... | unique name `[A-Za-z0-9][A-Za-z0-9_-]{0,31}`; shown by `stickman animatic --ids` |
| `audio` | string | `audio/NN.<ext>` (NN = 2-digit line number) | path relative to the episode folder; no `..`, not absolute |
| `focus` | string | none | narrator lines only. What the camera opens on: `town` (overhead), `crowd`, `landmark.left`, `landmark.right`, `set:<set id>[.<cam>]` (v3), or a cast id (close-up if that character has a gesture or face beat on the line or is the only cast member, else a two-shot). Unset: the planner rotates through overhead, wide, crowd (if any) and two-shot, with a crowd or world beat on the line steering it |

Text in square brackets is a voice direction (`[exasperated]`, `[pause]`): sent to the voice model, stripped from captions. Clips can be `.mp3 .wav .m4a .ogg .flac .aac`.

## beats

Each beat targets one line (`line`, 1-based) and does exactly one of `gesture`, `face`, `target`, `crowd` or `world`: a gesture, a face change, scaling a landmark, a crowd action, or a time-of-day change.

| field | type | default | notes |
|---|---|---|---|
| `line` | int | required | 1 to the number of lines |
| `words` | `[from]` or `[from, to]` | none | instead of `span`: the beat runs from the start of the line's word `from` to the end of word `to` (no `to`: the end of the line); word numbers count from 1 and the line needs an `alignment`. Exact to the frame, where a fraction worked out from the audio file is not (the leading silence is trimmed) |
| `span` | `[from, to]` | `[0, 1]` | fractions of that line's duration, `0 <= from < to <= 1` |
| `gesture` | string | | `raise_arm`, `point`, `shrug`, `hand_on_heart`, `cross_arms`, `wave`, `laugh`, `nod`. Needs `who` |
| `face` | object | | `{brow, eyes, smile}` and, for the `bean` design, the keys below; at least one. Needs `who` |
| `target` | string | | `landmark.left` or `landmark.right`. Needs `scale` |
| `scale` | `[from, to]` | | two positive numbers. Scale is animated linearly across the span, then holds the end value. Before the first scale beat the landmark holds that beat's `from` |
| `who` | string | | a cast id (required for `gesture` and `face`) |
| `crowd` | string | | a crowd action, see [crowd beats](#crowd-beats) |
| `share` | number | `1` | crowd beats only, 0 to 1 |
| `toward` | string | | crowd beats only, a cast id |
| `world` | object | | `{"time": <time>}`, see [world beats](#world-beats) |

`face` fields: `brow` -1 (angry) to 1 (worried), `eyes` 0.6 (squint) to 1.4 (wide), `smile` -1 to 1. Omitted fields default to `brow` 0, `eyes` 1, `smile` 0 for the span. Gestures blend in and out over 12 frames, faces over 8. A face holds after its span until the character's next `face` beat, and the last one holds to the end of the video (a `gaze_x`/`gaze_y` too); to go back to rest, add a neutral `face` beat. Cast members do not blink in the last second.

Bean-only `face` keys (`l` / `r` are the character's own left and right; all optional, neutral default 0; ranges in `stickman caps --json` under `face`): `gaze_x`, `gaze_y` -1 to 1 (pupils: + is screen right / up), `brow_l`, `brow_r` -1 (lowered) to 1 (raised) per side, `tilt_l`, `tilt_r` -1 to 1 (+ lowers the inner end: angry; - raises it: sad), `lid` 0 to 1 and `lid_l`, `lid_r` 0 to 1 (upper lids, 1 = shut), `mouth_open` 0 to 1 (added to the lip sync, which follows the audio envelope), `mouth_round` 0 to 1 (an "O"), `mouth_smile` -1 to 1 (added to `smile`), `mouth_skew` -1 to 1 (one-sided), `shut`, `shut_l`, `shut_r` 0 to 1 (the eyes turn into one clean line: both, or one for a wink; a blink is the same shape), `happy` 0 to 1 (the shut-eye line curves from a relaxed sag (0) to a happy upward arc (1); the `laugh` gesture drives `shut` and `happy` to 1 on its own). The classic `brow`, `eyes` and `smile` also move the bean face (`brow` tilts and raises both brows, `eyes` > 1 widens, < 1 narrows the lids). On the classic design the bean keys are accepted and ignored: `stickman validate` warns, never errors, so one file can switch design.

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
| `move`, `handheld`, `roll`, `transition`, `fade_in`, `fade_out`, `frame` | camera work: see [camera](#camera-moves-transitions-framing) |

### Cue syntax

| cue | meaning |
|---|---|
| `"line:3"` | `style.shots.preroll` (default 0.12 s) before line 3 starts |
| `"line:3+40%"` | 40 % into line 3 |
| `"line:3+1.5s"` | 1.5 s after line 3 starts |
| `"line:3@word:5"` | the start of the 5th word of line 3's `alignment` (words count from 1); an error when line 3 has no alignment |
| `"line:3@word:5+0.2s"` | 0.2 s after that word starts |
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

## Camera: moves, transitions, framing

Optional fields of an explicit shot. Full definitions: SPEC.md section 11.9.

| field | form | notes |
|---|---|---|
| `move.type` | `push`, `pull`, `pan`, `tilt`, `orbit`, `dolly`, `follow` | |
| `move.amount` | number | push/pull/dolly: metres (push and pull > 0, dolly signed); pan/tilt/orbit: degrees (signed). Required, except for `follow` (not allowed) |
| `move.ease` | `linear`, `in`, `out`, `in_out` | default `in_out` |
| `move.from`, `move.to` | seconds into the shot, or `"40%"` | default the whole shot |
| `move.subject` | cast id, `<set id>.<part>`, `landmark.left`, `landmark.right` | `follow` and `orbit` only; default the shot's `on` |
| `handheld.amount` | 0 to 5 | degrees of shake (0.3 is perceptible); required |
| `handheld.frequency` | 0.05 to 8 | Hz, default `style.handheld.frequency` |
| `roll` | -45 to 45 | degrees; 0 = level horizon |
| `transition` | `"dissolve"` or `{type, dur, color, direction}` | `type` `cut`, `dissolve`, `dip` (`color`), `wipe` (`direction`: `left`, `right`, `up`, `down`); `dur` seconds, default `style.transition.dur`. Not on the first shot |
| `fade_in`, `fade_out` | seconds, or `{dur, color}` | first shot / last shot only |
| `frame.subjects` | list of subjects | default `[on]`, else the whole cast |
| `frame.size` | `wide`, `medium`, `close`, `extreme_close` | required |
| `frame.subject_share`, `headroom` | 0.02 to 1 / 0 to 0.6 | shares of the frame height; defaults from `style.frame`. The region's top edge is at `headroom` and its bottom edge at `headroom + subject_share`, which is all that decides vertical placement: for a `wide` shot with the feet on the lower-third line use `headroom = 0.667 - subject_share` (share 0.4, headroom 0.267) |
| `frame.lead` | 0 to 0.4 | frame width of extra room in the direction the subject faces or walks |
| `frame.side` | `left`, `center`, `right` | where the subject sits |
| `frame.lens` | mm | default from `style.frame.lens[size]` |
| `frame.angle` | `eye`, `low`, `high` | camera height relative to the head |
| `frame.from` | `"facing"` or a cam name of the shot's set | the line the camera sits on; an unknown cam name is a validation error |

`style.frame` (`share`, `region`, `headroom`, `lens` per size; `side`, `angle`, `nudge`, `distance`, `facing_limit`, and `margin`: the share of the frame the framed region keeps clear on the left, right and top, default 0.04; a `side` or share that conflicts is relaxed and listed in `resolved.json` `framing.relaxed`), `style.transition` (`dur` 0.5, `color` `#000000`, `direction` `left`) and `style.handheld` (`frequency` 0.8, `position` 0.01, `ramp` 0.5) hold the defaults; `stickman caps --json` lists them with their values.

```json
{ "at": "line:3", "type": "cu", "on": "ann", "move": { "type": "push", "amount": 1.2, "ease": "out", "to": "70%" }, "handheld": { "amount": 0.3 } }
{ "at": "line:4", "type": "wide", "transition": { "type": "dip", "dur": 0.6, "color": "#101030" }, "move": { "type": "orbit", "amount": 40, "subject": "ann" } }
{ "at": "line:5", "type": "two", "frame": { "subjects": ["ann"], "size": "medium", "side": "left", "lead": 0.08, "angle": "low" } }
{ "at": 0, "type": "wide", "fade_in": 0.5, "frame": { "subjects": ["street.lamp_head_0"], "size": "close", "subject_share": 0.3 } }
```

## shot_rules

The first five keys are used only with `shots: "auto"`; the last five are camera rules that apply to every shot list.

| field | type | default | notes |
|---|---|---|---|
| `max_len` | number | `5.0` | seconds; longer lines are split into several shots. > 0 |
| `min_len` | number | `1.6` | shortest shot in seconds. > 0 and <= `max_len` |
| `establishing` | number | `1.6` | seconds of opening wide shot after the lead-in. >= 0 |
| `outro` | number | `1.4` | seconds the closing outro shot lasts. >= 0.1 |
| `reactions` | bool | `true` | allow a listener cutaway in the middle of long (3+ shot) lines |
| `subject_floor` | number 0 to 1 | `0` | camera rule, any shot list: tighten a shot whose subject share is below `floor x style.frame.share[size]` (0 = off) |
| `level_horizon` | bool | `false` | camera rule: force roll 0 (ignores `roll` and the handheld roll) |
| `extras_radius` | number 0 to 12 | `0` | camera rule: metres the extras keep from every cast member's home spot (0 = the built-in 1.5 m) |
| `separation` | number 0 to 1 | `0` | camera rule: shallower depth of field on shots with a subject (needs `render.dof`) |
| `crowd_mute` | number 0 to 1 | `0` | camera rule: desaturate and darken the extras' clothes |

## captions

| field | type | default | allowed |
|---|---|---|---|
| `style` | string | `pop` | `pop`, `clean`, `karaoke` |
| `max_words` | int | `4` | >= 1, words per chunk |
| `max_chars` | int | `20` | >= 1, characters per chunk |
| `word_highlight` | bool | `false` | move a highlight from word to word at each aligned onset (lines with an `alignment`), see [Word timing and captions](#word-timing-and-captions) |
| `uppercase` | bool | `true` | |
| `title` | bool | `true` | opening title card, first `style.captions.title_dur` seconds (default 3.2) |
| `colors` | object | first three cast members: `#ffffff`, `#ffe27a`, `#9fe8ff`; `narrator` `#ffffff` | `{cast id: #rrggbb}`; ids must be in `cast`, or be `narrator` when a `narrator` is set |

| style | look |
|---|---|
| `pop` | bold chunks that pop in (86 % to 100 % over 90 ms), size 74, outline 7 |
| `clean` | smaller chunks, no pop, soft shadow, size 64 |
| `karaoke` | three-chunk pages, the current chunk highlighted, size 64 |

Chunk timing is proportional to characters, so it can drift a few hundred ms on 4-word chunks, unless the line has an `alignment`.

### Word timing and captions

With `lines[].alignment` (see [lines](#lines)) a line's chunks start when their first word is spoken (within one frame) and end where the next chunk starts; the last chunk ends with the line's audio. Chunks still obey `max_words` / `max_chars` and end after `, . ! ? …`; when a chunk is full, the break moves back before the last word of `style.captions.break_before` (conjunctions and prepositions, listed in the table below) if the rest still fits. Lines without an alignment are chunked and timed as before.

`display` text with other words than the spoken text: if it has as many words as the alignment, each display word takes the time of the aligned word at the same position; otherwise the span from the first aligned start to the last aligned end is divided over the display words in proportion to their length in characters (so `"2026"` for "twenty twenty six" shows from the start of "twenty" to the end of "six").

Without `captions.word_highlight` the inner words of a chunk appear together at the chunk start. With `"captions": {"word_highlight": true}` (default false, the output is then unchanged) the chunk stays on screen and a highlight in `style.captions.highlight_color` (`#ffd84a`) moves to each word at its aligned onset (within one frame); it needs an alignment, works with `display` text (proportional onsets as above) and keeps `emphasis` words in their own colour.

`lines[].emphasis` highlights words of the line; the colour and size come from `style.captions.emphasis_color` (`#ffd84a`) and `emphasis_scale` (percent of the size, `100` = colour only).

In `.vtt`, `&`, `<` and `>` in cue text are escaped (`&amp;` `&lt;` `&gt;`); `.srt` text is written as is.

`stickman captions <ep> [--srt [FILE]] [--vtt [FILE]]` writes `.srt` / `.vtt` files (default `out/<slug>.srt`, `out/<slug>.vtt`, both when no flag) with one cue per caption chunk, the same times as `captions.ass`, in natural case.

## audio

| field | type | default | allowed |
|---|---|---|---|
| `lead` | number | `0.6` | seconds of silence before the first line, >= 0 |
| `gap` | number | `0.35` | seconds between lines, >= 0 (per line: `gap_after`) |
| `tail` | number | `1.2` | seconds after the last line, >= 0 |
| `ambience` | string | `park` | `park` (noise and bird chirps), `street` (low rumble), `none` |
| `ambience_db` | number | `-34` | level of the ambience bed |
| `music` | string, list or null | `null` | a file path (absolute or relative to the episode folder, checked at `mux`) for music under the whole video, or a list of [music cues](#music-cues) |
| `music_db` | number | `-20` | level of the single-file music; default `gain` of a music cue |
| `duck` | bool | `true` | duck music under dialogue (single file and cues alike: a gain envelope, `style.audio.duck_depth` dB with a 20 ms attack and 300 ms release by default; the default depth `style.audio.duck_depth`, false = 0) |
| `lufs` | number | `-14` | loudness target (true peak: `style.audio.true_peak`, default -1 dB) |
| `sfx` | list | `[]` | [sound effect cues](#sfx-cues) |
| `beds` | list | `[]` | [ambience and room-tone beds](#beds) |

Audio-only changes need just `stickman mux`, and so do caption, grade and [card](#cards) changes. `mux` also writes `build/audio_report.json` (see below).

All sound files in cues are paths relative to the episode folder (no `..`, not absolute) and must exist: a missing file is a validation error with its path. Cue times (`at`, `until`) are [cues](#cue-syntax): seconds, `line:N...`, `line:N@word:K`. Using any of the three lists switches the mix to the cue graph; without them the mix is the single-file one, unchanged.

### Music cues

`audio.music` as a list of objects:

| field | type | default | notes |
|---|---|---|---|
| `file` | string | required | |
| `at` | cue | required | where the music starts |
| `until` | cue | end of the video | must be later than `at` |
| `offset` | number | `0` | seconds into the file where the music starts, >= 0 |
| `fade_in`, `fade_out` | number | `0` | seconds, >= 0; together not longer than the cue. Overlapping cues with opposite fades make a crossfade |
| `loop` | bool | `false` | repeat from `offset` to the end of the file until `until`; without it the cue ends with the file |
| `gain` | number | `audio.music_db` | dB, -120 to 24 |
| `duck` | number | `style.audio.duck_depth` (10) if `audio.duck` else 0 | dB the music drops under every dialogue line; 0 = none; 0 to 60 |

### SFX cues

`audio.sfx`: `file`, `at` (required), `gain` (dB, default 0), `pan` (-1 left to 1 right, default 0; equal power, 0 dB at the centre), `offset` (seconds into the file, default 0). The audible onset lands on the cue frame: leading silence below `style.audio.onset_threshold` (default -50 dB, `null` = keep) is trimmed.

### Beds

`audio.beds`: `file` or `ambience` (`park` or `street`: the built-in beds; exactly one), `at` (default 0) and `until` (default end), or `segment` (a declared segment id; not with `at`/`until`), `gain` (dB, default `audio.ambience_db`), `fade_in`, `fade_out`. A file bed loops to its length. The top-level `audio.ambience` is still a bed over the whole video: set it to `none` to use `beds` alone.

### Audio report

`build/audio_report.json`, written by `mux`, measurements only: `mix.integrated_lufs`, `mix.true_peak_dbtp` and `mix.longest_digital_silence` (`{start_s, end_s, seconds}` or null; the longest stretch of at least 10 ms below 0.00002 of full scale, about -94 dBFS) of the final mix; `cues` (`kind`, `source` such as `audio.sfx[0]`, `file`, `start_s`, `end_s`, `start_frame`, `end_frame`); `lines` (`index`, `id`, `who`, `start_s`, `end_s`, `dialogue_db`, `others_db`, `masking_db` = dialogue minus everything else, in dB over the line).

```json
"audio": {
  "ambience": "none", "lufs": -16,
  "music": [{ "file": "sound/theme.wav", "at": 0, "loop": true, "fade_in": 1, "fade_out": 2, "gain": -18, "duck": 10 }],
  "sfx": [{ "file": "sound/door.wav", "at": "line:3@word:2", "pan": -0.4, "gain": -6 }],
  "beds": [{ "ambience": "street", "at": 0, "gain": -30, "fade_in": 0.5 }]
}
```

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
| `character.design` | string | `classic` | `classic` or `bean`: the body and face design of every cast member and extra (see [character designs](#character-designs)) |
| `character.face` | string | `round` | `bean` only (`classic` ignores it): the face style of every cast member and extra: `round` (the original white eyes with pupils), `dot`, `soft` or `pill` (see [character designs](#character-designs)) |
| `character.extras_mute` | number | `0.5` | `bean` only: how far the extras' colours are pulled toward grey (0 = unchanged, 1 = grey), so the cast stands out; extras also get simple dot eyes |
| `audio.duck_threshold` | number | `0.03` | unused since the duck became a gain envelope; accepted for old episodes, 0 to 1 |
| `audio.duck_ratio` | number | `8` | unused, see `duck_threshold`; 1 to 20 |
| `audio.true_peak` | number | `-1.0` | loudness true-peak ceiling in dBTP, -9 to 0 |
| `audio.duck_depth` | number | `10` | dB a music cue without its own `duck` drops under dialogue, 0 to 60 |
| `audio.duck_attack` | number | `0.02` | seconds the cue ducking takes to reach full depth (ends at the line start), 0 to 2 |
| `audio.duck_release` | number | `0.3` | seconds it takes to come back after the line, 0 to 5 |
| `audio.onset_threshold` | number or null | `-50` | dB below which the start of an sfx file counts as silence and is trimmed, -90 to -10; null = no trim |
| `captions.emphasis_color` | `#rrggbb` | `#ffd84a` | colour of `lines[].emphasis` words |
| `captions.emphasis_scale` | number | `100` | size of emphasis words in percent, 50 to 200 |
| `captions.highlight_color` | `#rrggbb` | `#ffd84a` | colour of the current word with `captions.word_highlight` |
| `captions.break_before` | list | conjunctions and prepositions (see SPEC 12.4) | words a caption chunk may break before on aligned lines |

Gestures and face beats are explicit cues and are not affected by `acting`. Acting changes need a render; caption, card, thumbnail and audio keys need only `stickman mux` (or `thumb`).

### Character designs

`style.character.design` is part of the scene (`scene.json` carries `style.character` only when it is not `classic`) and of every segment's cache key. `classic` is the original thin figure with a black head and a small cream face. `bean` is a 1.68 m figure with a head about a third of its height, a capsule torso in the outfit colour, short limbs, light mitten hands and a large ink face with pupils, brows and a shaped mouth. Both designs take the same presets, looks, gestures, poses, seats and shots; the framing of close-ups and over-the-shoulder shots follows the head size. Switching the design needs stills and a render.

`style.character.face` (`bean` only, part of the scene and of every segment's cache key like `design`; `classic` ignores it) picks the face drawn on the head. `round` is the default and the original face. The others rest in a smile (a mouth about 1.4 times as wide, with corners that follow the expression), have brows that travel further, smaller blush, and sit a little higher on the head. They take every `face` key above: where a key has no meaning for a style (a pupil gaze on a solid eye) the whole eye shifts instead. `dot`: solid ink ovals with a glint, no white; a blink squashes them to a line, `happy` makes upward arcs, worried tilts them, angry cuts the top flat. `soft`: white eyes with a thick upper lash line only, the upper lid covering the top fifth at rest and a large pupil on the lower lid; the lids do the acting (wide for surprise, half for `lid` 0.5, pressed for an angry brow). `pill`: tall rounded ink pills with a glint, stretched for surprise, tilted and cut for worry and anger. Only on these three styles the engine also acts on its own, with no episode input: while a character talks or listens with another within 6 m, the eyes turn toward that character (a seeded glance away every few seconds; a `face` beat with `gaze_x` / `gaze_y` wins), a blink goes with each glance and now and then with the start of a line, and the brows and lids twitch on stressed syllables of the audio envelope. `round` is unchanged by all of it. Close-ups and over-the-shoulder shots are placed from the head size: an `ots` swings the camera out to the side until the foreground (listener's) head covers at most 30 % of the frame width (bean; classic 45 %, never reached), and a `cu` turns toward the front until no other cast member's head is in the frame.

```json
"style": { "shots": { "two_every": 0, "preroll": 0 }, "acting": { "talk_arms": 0, "listen_nod": 0 }, "captions": { "title_case": "as-is" } }
```

## graphics

Optional list of 2D elements drawn by headless Chrome over (or, in `board` mode, instead of) the picture. Full contract: SPEC.md section 13. Needs Google Chrome or Chromium (`STICKMAN_CHROME`, `style.graphics.browser`, or a browser on PATH); nothing is looked for when the episode has no `graphics`. Linux and macOS only.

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
| `diagram` | `nodes` (`id`, `text`, `tone`, `x`, `y`), `edges` (`from`, `to`, `text`, `tone`), `layout` (`row`, `column`, `grid`, `ring`, `explicit`), `plate_fit` (`content` default, `full`); `size` is the largest box it may take |
| `timeline` | `events` (`label`, `pos` 0 to 10, `text`); `size` |

Diagram details (SPEC 13.3a). `tone`: `neutral`, `accent`, `good`, `bad`, `muted` (colours from `style.graphics.colors`, text at least 4.5:1, a heavier outline for the coloured tones). Steps with `node` or `edge` change a box or arrow instead of revealing: `{"at": "line:3", "node": "b", "tone": "bad"}`, `{"at": "line:4", "node": "a", "remove": true}` (the rest holds its place). `emphasize` with `color` holds by default. Boxes wrap to more rows and shrink to fit; text never goes below 10.7 px on a 360 px wide phone preview (32 px at 1080 wide, 57 px at 1920 wide; fewer boxes fit in 16:9), and `validate` (an estimate; the layout measures) says how many boxes fit ("at most N boxes per row ..."). The plate follows the boxes (`"plate_fit": "full"` keeps the whole `size`). `caps --json` lists the limits under `graphics.diagram`.

Anchors: `{"grid": "top"|"bottom"|"left"|"right"|"center"|"upper_third"|"lower_third"|"top_left"|"top_right"|"bottom_left"|"bottom_right", "x", "y", "pivot"}` (offsets in percent of the frame), or 3D: `{"cast": "ann", "part": "head"|"head_top"|"hand_left"|"hand_right", "dx", "dy", "offscreen": "hold"|"hide"}`, `{"prop": "<set>.<part>", "at": "top"|"center"|"bottom"}` (`at`: where on the part's bounding box; default `top` for a label so it sits above the part, else the part's origin, its foot). `head` is the middle of the head and `head_top` its crown: pin a name label to `head_top` so it clears the face on any character design. A `prop` part must be one the set has for its params when the set lists its parts (`stickman library show <set>`). Graphics do not fade with a shot's `fade_out` or a transition: end an element before the fade. `hide` (default) removes the element while the anchor is off screen, `hold` keeps it where the anchor was last on screen.

`style.graphics` tokens (all optional; defaults are plain): `look` (`"clean"`, the default, or `"sticker"`: cream boxes with an ink outline, a hard shadow, a slight tilt and a rounded bundled font (Fredoka), outlined text where there is no box, an accent box that is tilted further and larger; captions use the bundled font too unless `style.captions.font` is set; the look's colours, sizes and font are defaults under your own tokens; SPEC 13.6a; `caps --json` lists `graphics.looks`), `font` (`family`, `files` of `{file, weight, style, licence, source}`), `weights`, `sizes` (`title`, `label`, `body`, `number`), `colors` (`ink`, `paper`, `accent`, `muted`, `good`, `bad`, `pill`, `light`, `board`), `stroke`, `radius`, `shadow`, `plate`, `ease` (`linear`, `in_quad`, `out_quad`, `in_out_quad`, `in_cubic`, `out_cubic`, `in_out_cubic`, `out_back`), `dur_in`, `dur_out`, `dur_step`, `min_size`, `safe_area`, `offscreen`, `captions_on_top` (default `true`: captions above the graphics), `browser`. `look`, `safe_area`, `captions_on_top` and `browser` are episode-wide.

`plate`: `true`, `false` or `"auto"`, per item or as a `style.graphics` token. `auto` adds the standard plate (types that have one) only when the text's worst-case contrast over the rendered 3D frames is below `style.graphics.plate_contrast` (default 4.5); until the frames exist it stays plateless. `style.shadow` (also per item, also on `highlight`) draws a paper-coloured halo around text without a plate. A highlight's band opacity is its `strength` param (default 0.45; `"params": {"strength": 0.8}`). `render`, `mux` and `graphics` warn about every item whose worst-case contrast ends below 3.0; `build/graphics_report.json` has the measurements (contrast over the glyph boxes, item overlaps, caption overlap, text and stroke safe-area, SPEC 13.5). `stickman graphics` shows each item at its first fully shown frame (after its `in` verb), not at `at`. `validate` needs no browser (it only warns); the browser is needed from `graphics`, `render`, `stills`, `animatic` and `mux` on.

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

Related commands: `stickman caps [--json]` (everything the file may contain), `stickman still <dir> --at CUE [--profile P] [--out PNG]`, `stickman animatic <dir> [--ids] [--out MP4]`, `stickman resolve <dir>` (writes `build/resolved.json`: camera, `warnings` and head/body boxes per shot, SPEC 11.5) and `build/render_manifest.json` (written by `render` and `mux`: engine commit, tool versions, GPU, asset versions, input hashes).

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

Optional and additive: an episode with none of the fields below renders as before. Assets and their marks/cams are listed in [LIBRARY.md](LIBRARY.md) (`stickman library show <id>`). Sets today: `presenter_desk`, `street`, `teleporter_hall`, `airport_gate`, `plane_cabin`, `room` (closed interior, dressings `empty`, `home`, `office`, `classroom`, `shop`, `waiting`; cams include `rows`, `shelves`, `display`; `depth` from 4.5, classroom from 6), `void`. **Set cameras and aspects.** A set cam is built once (the `room` `wide` for a portrait frame), but the two cams that establish a set, `establish` and `wide`, are *fitted to the cast* when a shot uses them (`type: set`, or a typed `wide` / `two` / `outro` whose own framing would stand behind a wall of the set): the cast present in the set at the start, middle and end of the shot must be inside the frame with a 4 % margin, left and right. A cam that already holds them is left exactly as built (no change to any shot whose cast is in frame); otherwise it pans, then backs off as far as the set lets it (never within 0.6 m of a wall or prop), then widens its lens (down to 14 mm; a shot `lens` is kept, and only the camera moves). When the cast then stands smaller than a floor it tightens (a longer lens, up to 85 mm; the camera moves in instead when the shot fixes the lens): a figure's box (feet to crown, 0.35 m either side, seat and legs for a seated figure) is **0.20 of the frame height in 9:16** and **0.10 in 16:9** (16:9 only acts below that, so existing wides keep their size). `resolved.json` `framing.fit` says what it did (`share_before`, `share_after`, `back_m`, `lens`, `met_floor`), and when the set leaves no position that holds the whole cast it keeps the cam as built, lists `uncovered` and adds a warning: a mark that a cam cannot cover is declared there, never silent. Furniture cams (`sofa`, `desk_1`, `board`...) are not fitted: they frame their furniture. The library test resolves a figure on every mark of every set and room dressing for `establish` and `wide`, in both aspects, and holds the measured figure to 0.18 of the frame height (9:16) and 0.09 (16:9). A typed shot with no cast to fit (nobody in the set) uses the cam as built.

```json
{
  "world": { "sets": { "gate": { "use": "airport_gate", "params": { "board_rows": "GATE A  7H  BOARDING|GATE B  9H  ON TIME" } },
                       "cabin": { "use": "plane_cabin" } } },
  "blocking": [
    { "at": "line:1",     "place": { "ann": "gate.board", "bob": "gate.seat_1" } },   // cut: both appear at their marks
    { "at": "line:1",     "pose": { "bob": "sit" } },
    { "at": "line:2",     "walk": { "ann": "gate.window" }, "dur": 2.0 },             // walk: same set, dur optional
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
| `walk` | cast id -> `"<set>.<mark>"` | optional `dur` > 0 (seconds); without it the walk takes distance / natural speed (bean 0.9 m/s, classic 1.5 m/s at height 1.0, scaled by `look.height`) rounded to frames, and is squeezed (with a warning) to arrive at the next `place`/`walk` of that character if that comes first. Same set as the character's current one (use `place` to change set). Turns to the travel direction, then to the mark's facing over the last 0.3 s. The legs follow the distance walked: every step is the same length, the feet start and end together, and a planted foot does not slide. A seated character told to `stand` and `walk` rises first: the rise takes the first 0.6 s of the walk's time (at most 40 % of it); a walk without `dur` takes the rise on top. **Speed limit:** the fastest average speed the legs manage is bean 1.6 m/s, classic 2.6 m/s (height 1.0; `stickman caps --json` `blocking.walk_speed`). A walk with a `dur` that needs more is still drawn, but the steps blur: `resolve`, `stills` and `render` warn `blocking[N].walk.<id>: walks D m in Ts = V m/s, faster than the ... legs manage -> raise dur to X s or more` (also in `resolved.json` `warnings`), and `validate` repeats the warnings of the last such run (build/walks.json; the distance between marks is only known to Blender) |
| `pose` | cast id -> `stand` or `sit` | instant (a cut); persists across `place` until the next `pose`. Exceptions: a `stand` that is followed by that character's `walk`, and a `sit` that follows their `walk`, take 0.6 s; the sit waits for the walk to end |
| `effect` | library effect id | needs `on` (cast id) and `dur` > 0, optional `params`. Runs over `[at, at + dur]` |

- `dur` is optional with `walk`, required with `effect`; `dur` and `on` are only valid with `walk` / `effect`. `walk` and `effect` in one entry is an error: the entry has one `dur`, so use two entries.
- Visibility: an effect with `"reveals": true` (`teleport_in`) hides the character just before it starts and counts them visible from its end; if the same entry also `place`s them, they stay hidden until then. An effect with `"hides": true` (`teleport_out`) counts them hidden from its end. `walk`, `pose` or any non-revealing effect on a hidden character is an error, so a `walk` after a `teleport_in` must start after the effect ends.
- Opening picture: an entry at exactly `line:1` that has `place` (to marks, none `null`) or `pose` and no `walk` or `effect`, where no other entry's `effect` acts on that cast at the same cue and no earlier entry in the list hides or walks them there, lands on frame 0, so the cast stands in place through the lead-in instead of popping in. An entry before it (an earlier explicit cue) keeps the order: then the cue stays at line 1's start minus `shots.preroll`.
- Effects on one character must not overlap. Entries apply in cue order; same frame, list order.
- Errors name the entry: unknown set, mark, cast id or effect; walk across sets; hidden character; missing `dur` (effects). When any blocking cue is plain seconds, `validate`/`set` skip the order-dependent checks and `plan` re-checks them (exit 2).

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

### Music cues, sound effects, beds and word timing

Two lines, the first with a word alignment. A looping music cue ducked under both lines, a door sound on the third word of line 1, a street bed for the whole video, and a caption emphasis. Sound files live in the episode folder.

```json
{
  "title": "Door",
  "cast": { "ann": { "preset": "teal-hoodie" }, "bob": { "preset": "olive-bomber-cap" } },
  "lines": [
    { "who": "ann", "text": "Did you hear that, Bob?", "gain": -2, "emphasis": ["hear"],
      "alignment": [ { "w": "Did", "s": 0.10, "e": 0.25 }, { "w": "you", "s": 0.27, "e": 0.40 }, { "w": "hear", "s": 0.42, "e": 0.70 },
                     { "w": "that,", "s": 0.72, "e": 0.98 }, { "w": "Bob?", "s": 1.10, "e": 1.45 } ] },
    { "who": "bob", "text": "Only the wind.", "pause_after": 0.8 }
  ],
  "shots": [ { "at": 0, "type": "wide" }, { "at": "line:1@word:3", "type": "cu", "on": "ann" } ],
  "audio": {
    "ambience": "none", "lufs": -16,
    "music": [ { "file": "sound/theme.wav", "at": 0, "loop": true, "fade_in": 1, "fade_out": 2, "gain": -18, "duck": 10 } ],
    "sfx": [ { "file": "sound/door.wav", "at": "line:1@word:3+0.1s", "pan": -0.4, "gain": -6 } ],
    "beds": [ { "ambience": "street", "gain": -30 } ]
  }
}
```
