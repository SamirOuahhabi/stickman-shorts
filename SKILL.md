---
name: stickman-shorts
description: "Operate the stickman-shorts engine: take a story or scene file (an episode.json, or a script from the user or another agent), voice each line with ElevenLabs or supplied audio, render the 3D toon stickman scene in Blender and deliver a captioned MP4. Use when the user hands over a story/scene file or asks to build, render, adjust or re-render a stickman video, or says /stickman-shorts or 'start' with START.md."
---

# Stickman Shorts: operator manual

The engine turns an `episode.json` (cast, lines, beats, shots, blocking, style) plus one audio clip per line into a rendered MP4: 3D toon stickmen in Blender (EEVEE), captions, ambience and a graded finish through ffmpeg. This file says how to operate it. It does not decide what the story is: the story, script, shots and style choices come from the user or another agent, and the engine executes them.

`SKILL_DIR` is the folder this file is in. The CLI is `$SKILL_DIR/bin/stickman`; call it with its absolute path. It never asks questions. Reference files, read when needed: `SPEC.md` (exact field meanings), `docs/CONFIG.md` (every `episode.json` field), `docs/LIBRARY.md` (asset authoring), `docs/ELEVENLABS.md` (voice calls), `docs/LESSONS.md` (engineering notes, read before changing the engine).

Rules of operation:
- **Execute what the file says.** Do not rewrite the user's lines, cast or shots. If something looks wrong, report it and say which field would change it.
- **Spend only after approval.** Voice credits are charged per call: show the estimate and get an OK first. Renders start after the stills have been checked.
- **Look at your output.** Open every contact sheet and strip with Read before saying it is good.

## 0. Preflight (first run on a machine, ~10 s)

1. `$SKILL_DIR/bin/stickman doctor`. For each failed check, show the user the install hint it prints and ask before running anything. Blender 4.2+ and ffmpeg with libass are required.
2. ElevenLabs: check that the connector's tools exist (names ending in `creative_list_voices` and `creative_generate_speech`, loaded or deferred). If they don't, tell the user to add the ElevenLabs connector to Claude (Settings, Connectors) and start a new chat, or use the fallback: the user supplies one audio file per line (`stickman fetch` takes local paths).

## 1. Get the episode

The input is an `episode.json` inside an episode folder, or a story/script to be put into one.
- Existing folder: `stickman lines <episode>` validates the whole config and lists each line's audio status (`ok`, `missing`, `stale`).
- Neutral scaffold: `stickman new <cwd>/<slug> --title "..." [--format vertical|horizontal|square] --cast id:Name:preset[:voice_id] ... [--left kind:LABEL --right kind:LABEL] [--time ...] [--captions ...] [--grade ...] [--ambience ...] [--narrator --narrator-voice ID --crowd N]` (`stickman presets` lists preset ids; `--example minimal` copies the small example). Then put the given lines and beats into `episode.json` (edit the file, or `stickman set`). `set` paths are JSON paths: `lines[0]` is line 1; the alias `line:1.text=...` uses human numbering; always quote text values.
- Voices belong to the file: `cast.<id>.voice` and `narrator.voice` hold `voice_id`, `label`, `model`. The voice is part of each line's fingerprint, so it must be stored before any audio is fetched; changing it later marks every line of that character stale. If the file has no voice for a speaker, ask the user which to use, or list candidates as `docs/ELEVENLABS.md` describes.

Fields and options: `docs/CONFIG.md`. Parameters that change how the engine behaves by itself (shot-planner rules, caption font and margins, title card, card positions, acting amounts, ducking, thumbnail frame) live in the optional `style` block with documented defaults; set them only when the file or the user asks.

## 2. Voice the lines

1. Show the user the lines to voice (speaker, text, direction tags as written) and the credit estimate: call `creative_generate_speech` with `estimate_only: true` for one line to get the rate, then scale by characters (`stickman lines <episode> --json` gives counts). Get one OK for all lines.
2. `creative_create_flow` once (name = title); pass its `flow_id` to every call.
3. For each line from `stickman lines <episode> --changed --json`: `creative_generate_speech` with the line's exact text (tags included), the speaker's `voice_id`, `model_id` `eleven_v4`. Pass `generations_count` explicitly (1 unless told otherwise; the tool defaults to 2 and charges for each). Fire all calls in one message. **Never repeat a call to retry**: it charges again.
4. `creative_get_generations` (at most 4 ids per call) returns `full_res_url`s; use the first take of each line unless the user picked another.
5. `stickman fetch <episode> 1=<url> 2=<url> ...` copies or downloads each clip and records a hash, so later text edits mark only the changed lines stale.

Capability note: with `eleven_v4`, direction tags in square brackets inside the text are interpreted by the model (for example `[laughs]`, `[whispers]`, `[pause]`, `[sighs]`, `[excited]`) and are stripped from captions automatically. Details and gotchas: `docs/ELEVENLABS.md`.

## 3. Build, look, fix

1. `stickman stills <episode>`: runs prep and plan, renders one still per shot (~0.5 s each) and tiles `build/sheet.png`. Open the sheet with Read. Mechanical checks:
   - every speaker's face is visible in their `ots`/`cu` shots;
   - no camera inside a wall, hedge or landmark (blank or flat-colour stills); `plan` prints audit warnings: report each one, resolve or knowingly accept it;
   - landmark labels legible, gestures not covering faces, headroom in close-ups, caption area not covering faces.
   Fix with `stickman set` (shot rules, `cast.<id>.turn`, beats, `style`) or an explicit `shots` list, then re-run stills. After 3 rounds with a problem left, show the sheet to the user and ask whether to proceed.
2. `stickman render <episode>` in the background (final quality ~0.3 to 0.6 s per frame on a mid GPU; `--draft` is about 4 times faster). Don't poll; you are notified.
3. Check motion around gestures and cuts: `stickman strip <episode> --from A --to B`. Re-render only a broken range with `--frames A-B`.
4. `stickman mux <episode>` writes `out/<slug>.mp4` (graded, captioned, ambience, loudness-normalised; a draft render muxes to `out/<slug>_draft.mp4`). `mux` refuses frames rendered from an older scene: after any look, world or shot change, render again first.
5. `stickman thumb <episode>` writes `out/<slug>_thumb.png` from the frame given by `--frame N`, `--at <cue>` or `style.thumb.at`; without one it picks the loudest frame of the first close-up.
6. Deliver the MP4 (and thumbnail) with SendUserFile when the tool exists, otherwise give the path. Summarise: title, length, voices used, credits spent.

`stickman all <episode> [--draft]` runs prep, plan, render and mux. `stills`, `render`, `mux` and `all` run any stale earlier step themselves.

### Camera work (explicit shots)

Fields and rules: `docs/CONFIG.md` (Camera), `stickman caps --json` (`camera`, `shot_rules`, `style.frame`), SPEC.md 11.9.

- Move: add `"move": {"type": "push", "amount": 1.2}` to a shot (types `push pull pan tilt orbit dolly follow`; `amount` is metres for push, pull and dolly, degrees for pan, tilt and orbit; `follow` takes none; optional `ease`, `from`, `to`, `subject`). Shake: `"handheld": {"amount": 0.3}`. Roll: `"roll": 4`.
- Transition into a shot: `"transition": {"type": "dissolve", "dur": 0.5}` (`dip` takes `color`, `wipe` takes `direction`); `"fade_in": 0.5` on the first shot, `"fade_out": 0.5` on the last. They show only in `mux` output (`build/frames_tr/`), never in stills or `render`.
- Framed shot: `"frame": {"subjects": ["ann"], "size": "medium", "side": "left"}` (optional `headroom`, `lead`, `lens`, `angle`, `from`, `subject_share`). A prop part is `"<set id>.<part>"`.
- Read the result in `build/resolved.json` (`stickman resolve <episode>`; `stills` also writes it), per shot: `poses.start|middle|end.camera` (location, rotation_deg, aim, lens) and `subject_box`; `composition` (`subject_area_share`, `subject_height_share`, `thirds.rows/cols/min`, `horizon_deg`, `pitch_deg`); `speaker` (`face_in_frame`, `face_unoccluded`); `cast_boxes`; `framing` (`targets`, `measured`, `nudge`, `distance`, `fallback`, `floor`); top-level `warnings`. Each warning names the shot; the frame was not solved when `framing.solved` is false.
- Opt-in rules in `shot_rules`: `subject_floor`, `level_horizon`, `extras_radius`, `separation`, `crowd_mute`.

## 4. Changes

| Change | Run |
|---|---|
| time of day | `stickman set <ep> world.time=golden`, stills, render, mux |
| a look (hat, glasses, colours) | `stickman set <ep> cast.<id>.look.hat=beanie`, stills, render, mux |
| character design | `stickman set <ep> style.character.design=bean` (`classic` is the default; the choice applies to the whole cast and the extras, and switching needs stills, render, mux). `style.character.face` (bean; `round` default, `dot`, `soft`, `pill`: friendlier faces that also look at the other speaker and blink more) picks the face style. `style.character.extras_mute` (bean) sets how grey the extras are. On `bean` a `face` beat also takes `gaze_x`, `gaze_y` (-1 to 1), `brow_l`, `brow_r`, `tilt_l`, `tilt_r`, `lid`, `lid_l`, `lid_r`, `mouth_open`, `mouth_round`, `mouth_smile`, `mouth_skew`, `shut`, `shut_l`, `shut_r`, `happy` (closed eyes: wink, happy arcs) next to `brow`, `eyes`, `smile`; the classic design ignores them (`validate` warns). The look fields `hair_color` and `skin_color` colour bean hair, head and hands. `stickman resolve` lists camera clamps in `warnings` and marks `occluded` cast. Up to 6 cast members. Ranges: `stickman caps --json` |
| format | `stickman set <ep> format=horizontal`, stills (framing changes: check them), render, mux |
| line text | `stickman set <ep> 'line:3.text="..."'`, `stickman lines <ep> --changed`, re-voice only that line (needs the user's OK for credits), then stills, render, mux |
| card text or timing | edit `cards[N]`, mux only |
| music | file path from the user, `stickman set <ep> audio.music=/abs/path.mp3`, mux only (music is not generated) |
| captions style | `captions.style` is `pop`, `clean` or `karaoke`, mux only |
| a style parameter | `stickman set <ep> style.shots.two_every=0` (see `docs/CONFIG.md`); shot and acting changes need stills then render; caption, card, thumbnail and audio changes need mux only |

Mux-only changes (captions, cards, grade, music, ambience, audio style) take seconds; look, world, shot and acting changes need a render; line text changes need new voice (credits).

## 5. Narrator, crowd, cards (optional blocks)

- `narrator` (never drawn; lines use `who: "narrator"`), `world.crowd` (0 to 30 extras), crowd and world `beats`, `cards` and `lines[].focus` are described in `docs/CONFIG.md`. Edit `episode.json` directly (`set` cannot append to a list).
- Crowd actions: `cheer`, `shrug`, `nod`, `laugh`, `point`/`look` (need `toward: <cast id>`), `freeze`, `gather`, `scatter`, `return`, each with a `share` (0 to 1) and a `span`; walking actions need most of a line (`span` `[0, 1]`) or `plan` extends them and warns. World beats `{"world": {"time": "dusk"}}` crossfade the light.
- Cards are mux-only: editing a card needs `stickman mux`, no re-render. Two non-corner cards may not overlap; a card inside the opening title window shortens or removes the title (`plan` says when).
- Stills-sheet checks for these blocks: a crowd member standing in front of a close-up (`plan` warns; re-seed with `world.crowd.seed`), nobody inside a house or landmark, `crowd` shots showing people, a lone character facing the camera. Cards do not show in stills: check them in a draft mux (`render --draft`, then `mux --draft`).

## 6. Sets, blocking and library assets

Field rules: `docs/CONFIG.md` (sets and blocking). Asset authoring: `docs/LIBRARY.md`.

1. **Sets.** `stickman library list --kind set`, then `stickman library show <id>` for params, marks and cams. Declare them in `world.sets` (`{"hall": {"use": "teleporter_hall", "params": {...}}}`; indoor scenes: `room` with `dressing` home, office, classroom, shop or waiting (a closed room, depth at least 4.5 m (6 m for the classroom); the set cams are fixed and tuned for 9:16, so in 16:9 give the shot a `lens` or use a furniture cam such as `sofa`, `desk_1`, `rows`, `shelves`, `counter`, `seats`, `display`; marks and cams of a dressing are listed by `library show`); abstract explainers: `void`; several ids may use the same set with different params).
2. **Blocking.** `place` (a cut to a mark, or `null` to hide), `walk` (with `dur`), `pose`, `effect` (with `on` and `dur`), each at a cue. Shots in a set use `type: "set"` with `set` and `cam`, or `cu`/`two`/`ots` that frame whoever is in the shot's set. Narrator lines can open on a place with `focus: "set:<id>[.<cam>]"`.
3. **Missing asset.** `stickman library new set <id> --label "..."` (or `prop`, `effect`), then write its `build.py` generically: params for anything that varies per episode (text, colours, counts); nothing specific to one episode. `stickman library preview <id>`, open every cam PNG with Read, then `stickman library check`.
4. **Stills before render.** `stickman plan` (read its warnings), `stickman stills`, look at every shot: characters in the right set, facing the right way, not hidden when they should be seen.

Blocking pitfalls (mechanics):
- Effects on the same character must not overlap (validation error).
- A character counts as visible only from the end of a revealing effect (`teleport_in`); a `walk`, `pose` or other effect on them cannot start before that.
- Pick the mark that faces the way the next shot needs, especially at the end of a walk (in `teleporter_hall`, `booth_exit` faces away from the booth, `booth_front` faces it).
- A `walk` stays inside one set (use `place` to change sets) and needs `dur` of at least distance / 1.8 m/s; the engine prints `WARN: blocking: ...` at render time otherwise.
- Cast members start at `street.home`; `place` them (or `null` to hide them) before the first set shot that should not show the street.

## 6b. Graphics (optional block)

Field rules: `docs/CONFIG.md` (graphics). Template authoring: `docs/LIBRARY.md`. Needs Chrome or Chromium (`STICKMAN_CHROME=/path` or `style.graphics.browser` if it is not on PATH); Linux and macOS.

- Top-level `graphics` list: `id`, `type`, `at`, `until`, `anchor` (grid cell or `{cast, part}` / `{prop}`), `mode` (`overlay`, `board`), `in`/`out` verbs (`cut`, `fade`, `scale`, `draw_on`, `type_on`), `steps`, `emphasize`, `move`, `transform`, `style`. Types: `stickman caps --json` (`graphics`).
- `style.graphics`: tokens (font, colors, sizes, stroke, radius, shadow, plate, ease, durations, safe_area, offscreen, captions_on_top).
- `stickman graphics <dir> [--draft]`: layer, `build/graphics_states.json`, `build/graphics_report.json`, contact sheets `build/graphics_sheet.png` and `build/graphics_sheet_phone.png`. Look at the sheets and the report.
- Item fields also: `plate` (`true`, `false`, `"auto"`); style tokens `plate_contrast`, `shadow`; highlight param `strength`. The report has `contrast`, `item_overlaps`, `caption_overlap`, `text_inside_safe_area`, `strokes_inside_safe_area`; render prints a warning for contrast below 3.0.
- `stickman render` and `mux` build the layer; a graphics-only edit re-renders no 3D frame.

## 7. When something breaks

- Read the CLI's last lines: every error ends with the fix command.
- Blender errors: `build/blender.log`. The engine targets Blender 4.2 to 5.x; API differences that already bit are in `docs/LESSONS.md`.
- A visual problem (rim width, shadow bands, outline hulls, cameras in houses, faces hidden by turns or arms, file size): `docs/LESSONS.md`.
- Never edit the user's audio files; re-fetch instead.

## 8. Sound cues, word timing, subtitles and the audio report

All of this is mux-only: edit, then `stickman mux <ep>` (no render). Sound files go in the episode folder; paths in the file are relative to it, and `stickman validate <ep>` names a missing one. Field reference: `docs/CONFIG.md` (audio, lines, captions), `stickman caps --json` (`audio`, `captions`, `cues`, `style`).

| To do | Edit |
|---|---|
| music for the whole video | `stickman set <ep> audio.music=sound/theme.wav` (single file, ducked by `audio.duck`) |
| music cues | `stickman set <ep> 'audio.music=[{"file":"sound/theme.wav","at":0,"until":"line:6","offset":12.5,"fade_in":1,"fade_out":2,"loop":true,"gain":-18,"duck":10}]'`; several cues may overlap (a crossfade is two fades) |
| a sound effect | `stickman set <ep> 'audio.sfx=[{"file":"sound/door.wav","at":"line:3+0.5s","gain":-6,"pan":-0.4}]'` (`pan` -1 left to 1 right, `offset` seconds into the file) |
| an ambience or room-tone bed | `stickman set <ep> 'audio.beds=[{"ambience":"street","gain":-30},{"file":"sound/room.wav","at":"line:2","until":"line:5"}]'`; `ambience` is `park` or `street`; `segment` replaces `at`/`until` when the episode declares `segments`; set `audio.ambience=none` to use beds alone |
| a line louder or quieter | `stickman set <ep> 'line:3.gain=-3'` (dB) |
| silence after a line | `stickman set <ep> 'line:3.pause_after=1.2'` (seconds; changes the timeline, so it needs `render` again) |
| loudness target and ceiling | `audio.lufs`, `style.audio.true_peak` |
| word times for a line | `stickman set <ep> 'line:3.alignment=[{"w":"Hello","s":0.4,"e":0.8},...]'`: seconds relative to the line's audio file, from the voice service's alignment output. `stickman prep <ep>` fails when a word ends past the clip |
| cue on a spoken word | `"line:3@word:5"` (5th aligned word, counting from 1) or `"line:3@word:5+0.2s"`, anywhere a cue is accepted (shots, cards, blocking, segments, thumb, `still --at`, audio cues) |
| word-by-word highlight | `stickman set <ep> captions.word_highlight=true` (lines with an `alignment`; colour `style.captions.highlight_color`); off, the words inside a chunk appear together |
| highlight words | `stickman set <ep> 'line:3.emphasis=["never"]'`; colour and size: `style.captions.emphasis_color`, `emphasis_scale` |
| caption text different from speech | `lines[].display`; with an alignment of another word count the span is shared over the display words by length |
| subtitle files | `stickman captions <ep> --srt --vtt` writes `out/<slug>.srt` and `out/<slug>.vtt` (no flag = both) |

Reading `build/audio_report.json` (written by every `mux`; measurements, no verdicts):
- `mix.integrated_lufs`, `mix.true_peak_dbtp`: the final mix (compare with `audio.lufs` and `style.audio.true_peak`). `mix.longest_digital_silence`: `{start_s, end_s, seconds}` of the longest run of at least 10 ms below 0.00002 of full scale (about -94 dBFS, in practice exact zeros), `null` when there is none.
- `cues[]`: `kind` (`music`, `sfx`, `bed`), `source` (the field path, e.g. `audio.sfx[0]`), `file`, `start_s`, `end_s`, `start_frame`, `end_frame`: where each cue landed on the video.
- `lines[]`: per dialogue line `dialogue_db`, `others_db` (music, sfx, beds and ambience together) and `masking_db` = `dialogue_db - others_db`; small or negative numbers are the lines the other sounds cover. `null` where there is nothing else playing.
- Every sound file's sha256 is in `build/render_manifest.json` under `inputs` (`music`, `sfx`, `beds`).
