# Lessons learned

Each of these cost a render to discover. Don't re-learn them.

## Look

- **Flat 2D reads as cheap.** The first version (orthographic camera, Workbench, black line figures on a white card) worked but looked like a whiteboard doodle. What made the jump: real 3D volume (puffy lathe bodies, sphere heads), toon banding, thin outlines, a lit world with shadows, and *cutting* between camera angles.
- **Rim crescent width.** The cream crescent is a mask `dot(N, I) < 1 − w`. At w = 0.26 it covered a third of the head and read as a helmet. w = 0.7 on heads (with a side test `dot(N_view, upper-left) > 0.3`) gives a thin moon-edge. Cloth uses w 0.74 at 45 % strength, or you get glossy streaks.
- **Shadows vanish when the band cut sits below ambient.** Toon bands come from a ramp over Shader-to-RGB of a white diffuse. Shadowed surfaces still receive world ambient (~0.45); with cuts at 0.16/0.35 the shadow landed in the top band and the ground had no shadows. Cuts at 0.6 / 1.32 (environment) and 1.0 (characters) fixed it. If you change `ambient` or the sun energy, re-check the cuts.
- **Separate sky from lighting.** The world shader shows a gradient to camera rays and a flat grey to everything else (Light Path → Is Camera Ray). Otherwise the blue sky tints every shadow.
- **Outlines = inverted hull** (Solidify: offset 1, flip normals, no rim, material offset to a backface-culled black). Lathe profiles must run bottom → top or the normals flip and the hull shows as a black blob.
- **Dark hats disappear** against the black head. Keep hats light (cream, mustard, white).
- **Face features at reference scale are too small for phones.** 1.45× reads at 1080 px wide without becoming cartoonish.
- **Colour management `Standard`**, emission shaders, no Filmic/AgX: the hex you type is the colour you get.

## Staging and cameras

- **Profiles read as backs.** Two characters facing each other exactly along the street look like two black discs from the front camera. Turning each 30° toward the camera side keeps them facing each other and shows the faces.
- **Cameras inside houses** render a flat wall for the whole shot. A wide shot at y −7.5 sat inside the near row of houses (y −9.3 … −4.3). The layout now keeps the near row at y ≈ −11.5 and `plan` audits every camera against house and landmark footprints.
- **Close-ups need headroom.** Aim 0.2 m below the head centre, at 1.55 m with a 50 mm lens; 1.15 m at 60 mm cropped the skull.
- **Put the metaphor behind the speaker.** The street ends in two landmarks; each over-the-shoulder shot looks down the street toward the far end, so each speaker is framed by "their" building. Scaling a landmark on a beat (the STATE building towering during "budgets grow, agencies grow…") is the strongest visual in the piece, for one line of config.
- **Gestures can kill a shot.** A "point up" arm swung across Jake's face for 5 seconds; pointing back over his shoulder hid the arm behind his body. Raising the arm high to the side reads in every angle. `plan` warns when a raise/wave overlaps the speaker's close-up.
- **Cut every 3–5 s, pre-roll 0.12 s.** Cutting a hair before the first word feels natural; a reaction shot in the middle of long lines keeps 15 s monologues alive.

## Audio and captions

- **One TTS call per line** beats one call for the whole dialogue: exact per-line timing for free, cheap partial re-voicing, and each line can have its own direction tags. Trim each clip's silence before joining (−45 dB), then insert your own gaps (0.35 s reads as a natural turn).
- **Lip sync from loudness** (per-frame RMS, normalised per line, fast attack / slower release) is convincing on tiny stickman mouths. Phoneme visemes aren't worth it at this scale.
- **Proportional caption timing** (by characters per chunk) drifts at most a few hundred ms on 4-word chunks. Good enough; word timestamps are the upgrade path.
- **Never leave dead silence**: a quiet ambience bed under the dialogue makes it feel like a place.
- **Loudness −14 LUFS** for Shorts/YouTube, true peak −1.

## Encoding and speed

- **Grain balloons files.** Temporal noise at strength 4 with CRF 17 made a 72 s video 433 MB. Strength 2, CRF 21, `-tune animation` → 10 MB with no visible loss.
- **Stills first.** One still per shot renders in ~0.5 s each; a full render is ~10 min per minute of video. Iterate on the sheet, then render once, then fix ranges with `--frames A-B`.
- **EEVEE runs headless** on Linux with a GPU (`blender -b`); use `use_persistent_data` for animations.

## Blender API (4.2 → 5.x)

- Render engine id is `BLENDER_EEVEE_NEXT` in 4.2–4.4 and `BLENDER_EEVEE` again in 5.0: pick whichever the enum has.
- `action.fcurves` is gone in 5.0 (layered actions). Animate with `keyframe_insert` only; don't touch fcurves to set interpolation.
- Boolean properties interpolate between keys: to switch visibility at frame F, also key the old value at F − 1.
- `ShaderNodeMix` has duplicate socket names per data type: address sockets by identifier (`Factor_Float`, `A_Color`, `B_Color`, `Result_Color`).
- No numpy in Blender's or the system Python on some installs: keep everything stdlib.
