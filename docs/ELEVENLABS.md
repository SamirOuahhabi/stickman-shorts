# Voicing with the ElevenLabs connector

The skill uses the ElevenLabs connector's creative tools (names end in `creative_list_voices`, `creative_create_flow`, `creative_generate_speech`, `creative_get_generations`). Load them in one ToolSearch call if they're deferred.

## Picking voices

`creative_list_voices` with filters beats free-text search:
- always pass `languages: ["en"]` (or the script's language);
- `accent` (e.g. `british`, `american`, `australian`, `irish`), `gender`, `age: "young" | "middle_aged" | "old"`;
- `use_cases: ["conversational"]` for dialogue, `["characters_animation"]` for broader characters;
- `page_size: 8` keeps results readable.

Voice descriptions carry a use case (for example conversational, narration, characters/animation); filter on it to match the role. Premade voices (`category: premade`) are available to every account. A voice id must come from the tool or the user, never from memory, with one exception: the ids stored in an episode's `episode.json` were picked that way and can be reused.

Example voices (ids as returned by the tool):
| character | voice | id |
|---|---|---|
| young British woman | Lucy – Natural Conversation | `k3aBLZ4CYlclaAsNbEhg` |
| young American man | Will – Relaxed Optimist (premade) | `bIHbv24MWmeRgasZH58o` |

## Generating

1. `creative_create_flow` once per episode; pass its `flow_id` to every speech call so all takes sit together on the user's canvas.
2. One `creative_generate_speech` per line, all in one message: `prompt` = the line text with its `[direction]` tags, `voice_id`, `model_id: "eleven_v4"` (supports inline direction tags), `flow_id`. Always pass `generations_count` explicitly: the tool defaults to 2 and charges for every take. Use 1 unless the user or the calling workflow asks for more.
3. The call returns at once; the speech view tracks progress. Don't poll `creative_get_flow_run_status`.
4. `creative_get_generations` with up to 4 generation ids per call returns `full_res_url` (MP3). Use the URL without the `response-content-disposition` part if the full one fails to download.
5. `stickman fetch <episode> 1=<url> 2=<url> …`.

**Never call `creative_generate_speech` again to retry a line**: every call is a new charge. If a take is bad, tell the user and let them decide; the speech view also lets them generate another take themselves.

## Cost

Measured: about 0.5 credits per character per take with `eleven_v4`, so a 60 s dialogue (~900 characters) costs about 450–550 credits with 1 take per line, twice that with the tool's default of 2. Get the current rate with `estimate_only: true` on one line before asking the user to approve.

## Direction tags the model accepts

`eleven_v4` reads tags in square brackets in the text, for example `[exasperated]`, `[dry]`, `[amused]`, `[laughs]`, `[chuckles]`, `[sincere]`, `[warmly]`, `[pause]`, `[thoughtful]`, `[emphatic]`, `[whispers]`. The tag colours the words that follow it. The engine strips tags from captions.

## No connector?

The user can record or source the lines themselves: one audio file per line, any format ffmpeg reads, then `stickman fetch <episode> 1=/path/line1.m4a …`. Everything after that is identical.

## Previewing voices for free
`creative_list_voices` results normally include a `preview_url` (a short stock MP3 of that voice). Downloading and playing it costs nothing. If a result has no `preview_url`, list the voice names and descriptions and let the user choose from those; never call `creative_generate_speech` just to audition a voice before the cost approval.
