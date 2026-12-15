---
name: stickman-shorts
description: "Make animated 3D stickman dialogue videos (Shorts/Reels/TikTok or 16:9) from a topic: Claude writes the script, voices each character with ElevenLabs, renders a toon stickman scene in Blender and delivers a captioned MP4. Use when the user asks for a stickman video/short, an animated two-character conversation or debate with voiceover, or says /stickman-shorts or 'start' with START.md."
---

# Stickman Shorts

Topic in, finished video out: a 3D toon stickman conversation (black sphere heads with a cream rim light, tiny line-art faces, puffy cel-shaded clothes) on a low-poly street, voiced by ElevenLabs, cut like a real short (wide, over-the-shoulder, close-ups, reactions), with pop captions, ambience and a graded finish.

`SKILL_DIR` is the folder this file is in. The CLI is `$SKILL_DIR/bin/stickman`; call it with its absolute path. It never asks questions: **you** ask the user (AskUserQuestion) and pass their answers as flags. Read `SPEC.md` only when you need a field's exact meaning; `docs/LESSONS.md` before changing the engine; `docs/ELEVENLABS.md` before the first voice call of a session.

Principles:
- **One click to a video.** The user can accept every default. Never ask more than two rounds of setup questions; everything else is changeable later in one sentence.
- **Look before you spend.** Credits are spent only after the user approves the script and the estimate. Renders start only after the stills look right to you.
- **Look at your output.** Open every contact sheet and strip with Read before saying it's good.

## 0. Preflight (first run on a machine, ~10 s)

1. `$SKILL_DIR/bin/stickman doctor`. For each ✗, show the user the install hint it prints and ask (AskUserQuestion: "Install it for me" / "I'll install it") before running anything. Blender 4.2+ and ffmpeg with libass are required.
2. ElevenLabs: check that the ElevenLabs connector's tools exist (names ending in `creative_list_voices` and `creative_generate_speech`, loaded or deferred). If they don't, tell the user to add the ElevenLabs connector to Claude (Settings → Connectors) and start a new chat, or offer the fallback: they record or supply their own audio files per line (`stickman fetch` takes local paths).

## 1. Intake (one question round; two only if they customize)

Get the **topic** from their message. If there is none, ask for it in one plain sentence and wait.

Then call AskUserQuestion once with this question:
- Header "Setup", question "How do you want to set up this video?"
  - **Quick start (Recommended)**: "I pick everything: 2 characters, vertical 9:16, ~60 s, voices matched to the characters, sunny street."
  - **Customize**: "Choose format, length, character looks and voices first (one more set of questions)."

On **Quick start** go straight to step 2 with the defaults below.

On **Customize**, run `stickman presets characters --json` and call AskUserQuestion once with these four questions (option lists from the presets; the built-in "Other" lets them type their own):
1. "Format" — Vertical 9:16 (Recommended) · Horizontal 16:9 · Square 1:1.
2. "Length" — ~45 s · ~60 s (Recommended) · ~90 s.
3. "Looks" — 2–3 preset pairs that fit the topic, each as "Name A in <preset label> + Name B in <preset label>". Other = they describe outfits; map the description onto look fields (top, colours, hat, hair, scarf, glasses, build) and say what you mapped.
4. "Voices" — "Match voices to the characters for me (Recommended)" · "Let me hear options first". For "hear options": shortlist 2–3 voices per character with `creative_list_voices`, download each result's free `preview_url` (curl, to the scratchpad) and send the clips with SendUserFile (or list the URLs), then ask one AskUserQuestion per character to pick. Previews cost nothing; never generate custom samples before the cost approval in step 3.

Defaults (Quick start, or anything not asked): vertical, ~60 s (8–10 lines), two characters with contrasting presets, `world.time` afternoon, captions `pop`, grade `warm-film`, ambience `park`, landmarks chosen to fit the topic (`hospital`, `civic`, `tower`, `school`, `shop`, `bank`, `factory` with a 1–6 letter label) or none-relevant defaults `civic:TOWN` / `shop:CAFE`. (`bank` and `factory` also exist, mostly for thought-experiment shorts.)

Everything else (time of day, landmarks, caption style, grade, music, a third character) is a later one-line change — mention that once in your summary, don't ask now.

## 2. Script

Write `<episode>/script.md` and the lines in `episode.json`. Rules:
- **A conversation people finish.** Hook in the first line (a question or a provocation), a real turn in the middle, a closing button (joke, twist, or warm callback). 8–10 lines for 60 s at ~150 words/min; no line over ~30 words; vary line lengths.
- **Two characters, two real positions.** When the topic is contested, give each side its strongest honest argument and let neither be a strawman; the ending doesn't declare a winner unless the user asked for one. Keep it civil and specific.
- **Write for the ear**: contractions, short sentences, names used sparingly, an accent's idioms only lightly ("rather", "y'know").
- **Direction tags** (ElevenLabs v3/v4) in square brackets, at most two per line: `[exasperated]`, `[dry]`, `[amused]`, `[laughs]`, `[chuckles]`, `[sincere]`, `[warmly]`, `[pause]`, `[thoughtful]`, `[emphatic]`, `[whispers]`. They're stripped from captions automatically.
- **Picture the beats.** Add 1–3 `beats`: a landmark that grows or shrinks as an argument escalates or deflates (a visual metaphor), one or two gestures on key words (`raise_arm`, `point`, `shrug`, `hand_on_heart`, `cross_arms`, `wave`, `laugh`, `nod`), and a `face` beat for a strong reaction (`brow`, `eyes`, `smile`).

**Pick the voices before creating the episode** (unless the user already picked them in step 1): one `creative_list_voices` call per character, filtered as `docs/ELEVENLABS.md` says (language, accent, gender, age, `use_cases: ["conversational"]`); choose the most natural match. The voice is part of each line's fingerprint, so it must be stored before any audio is fetched; changing it later marks every line of that character for re-voicing.

Create the episode in one command, voices included (4th `--cast` field), e.g.:
`stickman new <cwd>/<slug> --title "…" --format vertical --cast ellie:Ellie:red-coat-bun:k3aBLZ4CYlclaAsNbEhg jake:Jake:olive-bomber-cap:bIHbv24MWmeRgasZH58o --left hospital:H --right civic:STATE`
(other flags: `--time`, `--captions`, `--grade`, `--ambience`, and for narrated shorts `--narrator`, `--narrator-voice ID`, `--crowd N`, see "Narrated shorts")
then store each voice's readable label: `stickman set <ep> 'cast.ellie.voice.label="Lucy (British, young)"'`. Write the lines and beats into `<episode>/episode.json` (edit the file, or `stickman set`). `set` paths are JSON paths, so `lines[0]` is line 1; the alias `line:1.text=…` uses human numbering. Validate with `stickman lines <episode>`: it checks the whole config and shows what needs voicing. (`plan` needs the audio, so it comes after step 3.)

## 3. Approve, then voice

Show the user the script (speaker: line, as plain text, direction tags visible), the voice picked for each character with one reason, and the credit estimate: call `creative_generate_speech` with `estimate_only: true` for one line to get the rate, then scale by characters (`stickman lines <episode> --json` gives the counts). Ask once with AskUserQuestion: "Voice it (~N credits)" (Recommended) · "Change the script first". One OK covers every line.

Then voice it (details and gotchas in `docs/ELEVENLABS.md`):
1. `creative_create_flow` once (name = title), and pass its `flow_id` to every call.
2. For each line from `stickman lines <episode> --changed --json`: `creative_generate_speech` with the line's exact text (tags included), the character's `voice_id`, `model_id` `eleven_v4`. Leave `generations_count` at its default. Fire them all in one message. **Never repeat a call to retry**: it charges again.
3. `creative_get_generations` (≤ 4 ids per call) to collect `full_res_url`s; use the first take of each line unless the user picked another.
4. `stickman fetch <episode> 1=<url> 2=<url> …` (it records a hash, so later script edits only re-voice the lines that changed).

## 4. Build, look, fix

1. `stickman stills <episode>`: it runs prep and plan, renders one still per shot (~0.5 s each) and tiles `build/sheet.png`. Open the sheet with Read. Check, and fix before rendering:
   - every speaker's face is visible in their `ots`/`cu` shots; nobody is a back-of-head-only silhouette in a two-shot;
   - no camera inside a wall, hedge or landmark (blank or flat-colour stills); `plan` also prints audit warnings: resolve each or knowingly accept it;
   - landmark beats read (the label is legible when it matters); gestures don't cover faces;
   - headroom in close-ups, captions area (lower third) not covering faces.
   Fix with `stickman set` (shot rules, `cast.<id>.turn`, beats) or an explicit `shots` list for a stubborn moment, then re-run stills. At most 3 rounds: if something still looks wrong, show the user the sheet and ask whether to proceed.
2. `stickman render <episode>` in the background (final quality ≈ 0.3–0.6 s/frame on a mid GPU: ~10 min per minute of video; `--draft` is ~4× faster for a motion check). Don't poll; you'll be notified.
3. Check motion around gestures and cuts: `stickman strip <episode> --from A --to B`. Re-render only a broken range with `--frames A-B`.
4. `stickman mux <episode>` → `out/<slug>.mp4` (graded, captioned, ambience, −14 LUFS; a draft render muxes to `out/<slug>_draft.mp4`). `mux` refuses frames rendered from an older scene: after any look/world/shot change, render again first. `stickman thumb <episode>` → thumbnail.
5. Send the MP4 (and thumbnail) to the user with SendUserFile when the tool exists; otherwise give the path. Summarize: title, length, voices used, credits spent, what's adjustable.

## 4b. Narrated shorts (thought experiments)

Use this instead of a dialogue when the topic is a scenario ("In this town, everyone gets paid the same", "You have X but…"): an off-screen narrator tells it over a town full of extras. Steps 0 to 4 apply as above; differences:

- **Script.** Mostly narrator lines (`who: "narrator"`), at most 1 to 3 cast members who get a line or two. Hook in line 1, escalate day by day or year by year, end on a question or twist, not a verdict. Reference: `examples/this-town/` (`script.md` and `episode.json`). The companion skill **stickman-hooks** (https://github.com/SamirOuahhabi/stickman-hooks) generates these scripts and compiles them into `episode.json`; if the user has it, let it produce the episode, then continue at step 3.
- **Narrator voice.** `creative_list_voices` with `use_cases: ["narration"]` (other filters as in `docs/ELEVENLABS.md`), pick a calm, clear voice that contrasts with the cast voices. Then `stickman new <cwd>/<slug> --title "…" --narrator --narrator-voice <voice_id> --crowd 14 --cast mayor:Mayor:trench-glasses:<voice_id> …` and store the label: `stickman set <ep> 'narrator.voice.label="Will (American, young)"'`. The scaffold's cast defaults to Ellie and Jake when `--cast` is omitted; rename or replace it. `--crowd N` is 0 to 30; 12 to 16 reads as a busy town.
- **Beats** (edit `episode.json`; `set` cannot append): crowd actions `cheer`, `shrug`, `nod`, `laugh`, `point`/`look` (need `toward: <cast id>`), `freeze`, `gather` (optional `toward`), `scatter`, `return`, each with a `share` (0 to 1) and a `span`; walking actions need most of a line (`span` `[0, 1]`) or `plan` extends them and warns. World beats `{"world": {"time": "dusk"}}` crossfade the light (afternoon, golden, dusk). Landmark `scale` beats still work. Optional `lines[].focus` (`town`, `crowd`, `landmark.left|right`, a cast id) steers the camera on narrator lines.
- **Cards** (`cards`): `stamp` ("DAY 1"), `banner`, `corner` ("YEAR 3", may overlap another card) and `counter` (`from`, `to`, `prefix`, `suffix`). They are **mux-only**: to add, reword or retime a card, edit `episode.json` and run `stickman mux`; no re-render. Two non-corner cards may not overlap, and a card in the first 3.2 s shortens or removes the opening title.
- **Stills-sheet checks** (in addition to step 4): the crowd does not block the protagonist in `cu`/`two` shots (`plan` warns about an extra in front of a close-up: re-seed with `world.crowd.seed`), nobody stands inside a house or landmark, `overhead` shots read as a model town (a high view down the middle of the street with the crowd readable; landmarks are framed by `landmark_wide`, not by overhead), `crowd` shots show people and not an empty road, a single character faces the camera. Cards do not show in stills; check them in a draft mux (`render --draft`, then `mux --draft`) and make sure none covers a face or collides with captions.

## 4c. Places and action (v3, optional)

Use for stories that go beyond the street: a teleporter hall, an airport, a cabin, a forum. Skip it for plain dialogues and town thought experiments. Field rules: `docs/CONFIG.md` (v3), asset authoring: `docs/LIBRARY.md`.

1. **List the places** the story visits, and what each character does there (walk, sit, vanish, appear).
2. **Pick sets.** `stickman library list --kind set`, then `stickman library show <id>` for params, marks and cams. Declare them in `world.sets` (`{"london": {"use": "teleporter_hall", "params": {...}}}`; several ids may use the same set with different params).
3. **No set fits?** `stickman library new set <id> --label "..."`, then build it generically (params for anything episode-specific: text, colours, counts; never hard-code episode text). `stickman library preview <id>` and open every cam PNG with Read; `stickman library check`. The same goes for a missing prop or effect. New assets stay in the library for later videos. Follow the house rules in `docs/LIBRARY.md`.
4. **Write `blocking`** (`place`, `walk` with `dur`, `pose`, `effect` with `on` and `dur`) and, for set-heavy episodes, an **explicit `shots` list** (`type: "set"` with `set` and `cam`, or `cu`/`two`/`ots` that frame whoever is in the shot's set). The auto planner handles sets (it cuts to the new set at each `place` into another set), but explicit lists give better results. Narrator lines can open on a place with `focus: "set:<id>[.<cam>]"`.
5. **Stills before render.** `stickman plan` (read its warnings), then `stickman stills` and look at every shot: characters are in the right set, facing the right way, not hidden when they should be seen.

Pitfalls:
- Effects on the same character must not overlap (validation error).
- A character counts as visible only from the end of a `teleport_in`; a `walk`, `pose` or other effect on them cannot start before that.
- Pick the mark that faces the way the next shot needs, especially at the end of a walk: in `teleporter_hall`, `booth_exit` faces away from the booth, `booth_front` faces it.
- A `walk` stays inside one set (use `place` to change sets) and needs `dur` of at least distance / 1.8 m/s; the engine prints `WARN: blocking: ...` at render time otherwise.
- Cast members start at `street.home`; `place` them (or `null` to hide them) before the first set shot that should not show the street.

## 5. Changes the user may ask for

| They say | Do |
|---|---|
| "make it golden hour / dusk / overcast" | `stickman set <ep> world.time=golden`, stills, render, mux |
| "Jake should wear a beanie", "give her glasses" | `stickman set <ep> cast.jake.look.hat=beanie` / `cast.ellie.look.glasses=true` |
| "horizontal version" | `stickman set <ep> format=horizontal`, stills (framing changes: check them), render, mux |
| "change line 3" | `stickman set <ep> 'line:3.text="…"'` (always quote text values), `stickman lines <ep> --changed`, re-voice only that line (needs their OK for the credits), then stills → render → mux |
| "change a card's text or timing" | edit `cards[N]` (`stickman set <ep> 'cards[0].text="DAY 2"'`), mux only |
| "add music" | ask for a file path (royalty-free; we don't generate music), `stickman set <ep> audio.music=/abs/path.mp3`, mux only |
| "captions smaller / different style" | `captions.style` = `pop`/`clean`/`karaoke`, mux only |
| "a third character" | add to `cast` + lines, voice the new lines, full rebuild |
| "make another one" | new topic → step 1 (their earlier setup answers are good defaults: offer "Same setup as last time" as the recommended option) |

Mux-only changes (captions, cards, grade, music, ambience) take seconds; look/world/shot changes need stills → render (minutes); script changes need new voice (credits).

## 6. When something breaks

- Read the CLI's last lines: every error ends with the fix command.
- Blender errors: `build/blender.log`. The engine targets Blender 4.2–5.x; API differences that already bit us are in `docs/LESSONS.md`.
- Visual problem not covered above: check `docs/LESSONS.md` (rim width, shadow bands, outline hulls, cameras in houses, faces hidden by turns or arms, file size).
- Never edit the user's audio files; re-fetch instead.
