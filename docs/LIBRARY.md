# Asset library

Places (sets), objects (props) and animations (effects) live in `library/`, not in the engine. Adding one never needs an engine edit. Full spec: SPEC.md section 10.

```
library/sets/<id>/{asset.json, build.py}      a place (the street, a hall, a cabin...)
library/props/<id>/{asset.json, build.py}     an object, usable on its own or inside sets (landmark_civic...)
library/effects/<id>/{asset.json, effect.py}  an animation over a span (teleport_out...)
```

Ids are slugs (`[a-z0-9][a-z0-9_]{0,47}`), unique across kinds. Private assets can live outside the repo: set `STICKMAN_LIBRARY_PATH=/a:/b` (same layout in each directory). An id that already exists in an earlier root is an error, never a shadow.

## Current assets

`stickman library list` is the source of truth; `stickman library show <id>` prints everything below.

| id | kind | what it is | marks | cams | key params |
|---|---|---|---|---|---|
| `street` | set | the v1/v2 street: lawns, road, houses, trees, lamps, end landmarks, crowd. The only set with the v2 street shot types | `left`, `centre`, `right` | `establish` | `layout`, `landmarks` (filled by the plan) |
| `teleporter_hall` | set | sci-fi terminal, one booth at the back, glass wall with a city landmark behind | `booth_inside`, `booth_front`, `booth_exit`, `booth_side`, `entry_a`, `entry_b` | `establish`, `booth`, `side` | `backdrop` (enum, default `none`), `label`, `accent`, `sign` |
| `airport_gate` | set | window wall with a parked airliner, rows of seats, a departure board | `window`, `seat_1`, `seat_2`, `board` | `establish`, `board`, `window` | `board_title`, `board_rows` (`\|`-separated), `highlight`, `passengers`, `livery`, `gate` |
| `plane_cabin` | set | open cutaway airliner interior, 2+2 seats, windows on the +X wall | `seat_aisle`, `seat_window` | `establish`, `window` | `rows`, `passengers` |
| `landmark_hospital`, `_civic`, `_tower`, `_school`, `_shop`, `_bank`, `_factory` | prop | the seven street landmarks | none | none | `label`, `color`, `w`, `d`, `h` (civic also `columns`, `symbol`) |
| `teleport_booth` | prop | capsule with an open front, glowing rings, plinth | `inside`, `front` | none | `accent`, `body` |
| `airliner` | prop | chunky passenger jet, ~30 m, nose towards -Y | none | none | `livery`, `stripe` |
| `departure_board` | prop | dark flight board on two posts, header and text rows | none | none | `title`, `rows`, `highlight` |
| `seat_row` | prop | N connected seats, `airport` or `airliner` style, facing the camera | `seat_1` to `seat_6` | none | `seats`, `style`, `color` |
| `teleport_scan` | effect | glowing ring sweeps down the figure; stays visible | | | `color` |
| `teleport_out` | effect | scan, then a bright column shoots up; the figure ends hidden (`hides`) | | | `color` |
| `teleport_in` | effect | a bright column thins away revealing the figure; ends visible (`reveals`) | | | `color` |

## Workflow

```
stickman library new set teleporter_hall --label "Teleporter hall: ..."   # placeholder that already builds
# edit library/sets/teleporter_hall/{asset.json,build.py}
stickman library preview teleporter_hall                 # ./library-previews/teleporter_hall__<cam>.png, look at them
stickman library preview landmark_civic --params '{"label":"NORTH"}'
stickman library check                                   # schema + imports, no Blender; exit 2 on a problem
stickman library list [--kind set|prop|effect] [--tag t]   /   stickman library show <id>
```

Preview draws marks as pink cones along their facing, with stand-in figures on the first two marks (sets); props get a three-quarter camera fitted to their bounding box; effects are applied to a stand-in figure and tiled over 4 frames. `--out file.png` picks the file (sets need `--cam` when they have several cams).

`stickman library new <kind> <id> --root DIR` scaffolds into another library root instead (channel-private assets: keep DIR on `STICKMAN_LIBRARY_PATH` so `check`, `list` and the engine see it). The id must still be unique across all roots.

## asset.json

`id`, `kind`, `version`, `label`, `tags`, `params`, and for sets/props `marks` (name -> description); sets also `cams` (must include `establish`) and `street` (true only for the v1/v2 street). Effects may set `"reveals": true` (leaves a hidden character visible) or `"hides": true` (leaves a visible one hidden), not both.

Param types: `str`, `int`, `float` (optional `min`/`max`), `bool`, `color` (`#rrggbb`), `enum` (`values`); every param has a `default`. `object` exists only for the `street` set (it receives the plan's world layout).

## build.py / effect.py

```python
def build(ctx, root, params):   # sets and props
    ctx.obj("floor", ctx.box(12, 10, 0.1, -0.1), ctx.env(ctx.P["walk"]), root, loc=(0, 4, 0), smooth=False)
    return dict(marks={"spot": dict(pos=[0, 2, 0], facing_deg=0)},
                cams={"establish": dict(pos=[0, -6, 2.4], look=[0, 2, 1.1], lens=32)},
                parts={})        # named objects effects may animate, and camera subjects

def apply(ctx, target, start, end, params):   # effects; leave the target as it should stay after `end`
```

- `root` is an empty at the asset's origin. +Y is into the scene, the camera looks from -Y, metres, ground at z = 0. Marks, cams and parts are local to `root`; `facing_deg` 0 faces the camera, positive turns toward +X. The names returned must equal the ones in asset.json (the engine warns otherwise). Parts are also camera subjects: a shot's `frame.subjects` or `move.subject` may be `"<set id>.<part>"`. A prop built inside a set is addressable only when the set re-exports it in its own `parts`. List the parts in asset.json as `"parts": {name: one-line description}` (`<n>` in a name stands for a number, e.g. `lamp_head_<n>`): `stickman library show <set>` prints them, and `validate` rejects an unknown part of a set that lists its parts (a set that lists none is not checked: the engine warns and keeps the static framing).
- `params` arrive resolved: defaults filled in, values checked against asset.json.
- Use only `ctx` (plus `math`, `random`, `mathutils`, and `bpy`/`bmesh` inside functions): the module is imported without Blender by `library check`, so no `import bpy` at module level. Never read files or the network.

`ctx`: `obj, empty, box, cylinder, prism, lathe, torus, ellipsoid, text` (geometry, same signatures as the engine), `toon, flat, env, cloth, ink_flat` (materials), `hexc, shade`, `P` (palette dict), `kf(ob, path, frame, value)`, `has(id)` (does a library asset with this id exist), `prop(id, parent, loc=(0,0,0), rot_deg=0, params={})` (build another prop inside this asset; returns its result dict with `root`), `figure(parent, loc, facing_deg, seed, pose="stand"|"sit")` (static background stick figure in the episode's `style.character.design`, muted like the other extras; a seated bean sits with its hips at 0.59 m on a 0.47 m seat, a classic figure at 0.535 m; returns its joints), `rng` (seeded from the episode seed and the set id), `fps`, `warn(msg)`, `Vector`.

## House rules

Same look as the street: `env`/`toon` materials, palette colours, chunky shapes, outlines via `outline=` on `ctx.obj`. Characters are ~1.75 m, doors >= 2.1 m, seats 0.47 m. Put anything episode-specific (text, colours, counts) in params. Keep a still under ~10 s.

## Graphics templates

`library/graphics/<id>/{asset.json, template.html}` (kind `graphic`, listed by `stickman library list --kind graphic`). One template per element type (`gfx_title`, `gfx_arrow`, ...; SPEC.md section 13); an item uses `gfx_<type>` unless it names another with `template`.

`asset.json`: `id`, `kind: "graphic"`, `element` (the type it draws), `version`, `label`, `tags`, `licence` (required: it goes into `render_manifest.json`), `params` (same types as other assets).

`template.html` is one file: a `<style>` block and the markup, local only (no remote fonts, scripts or images; the page has no network). It contains no logic and no animation: Python computes every state and the page only applies it.
- A part Python drives has `data-part="<name>"` (its text, CSS and attributes are set per frame). Parts that repeat (bars, nodes, edges, labels) are prototypes: `data-proto="<name>"`; the page clones one as `<name>.0`, `<name>.1`, ... as the state needs them.
- Style only through the CSS variables the page sets: `--ink`, `--paper`, `--accent`, `--muted`, `--stroke`, `--radius`, `--shadow`, `--text-shadow`, `--plate-bg`, `--font`, and one `--p-<param>` per template param (underscores become dashes). No fixed colours or sizes that a token should decide.
- Params `pad`, `align` and `uppercase` are read by the Python layout of the text elements; any other param is only available as `--p-<name>`.
- Never put episode text into the template; it arrives as `textContent` of parts. Images arrive as `@name` attribute values resolved to data URLs by the page.

Trust: a graphics template found through `STICKMAN_LIBRARY_PATH` (or any extra library path) is trusted code. `template.html` is inlined into the page unsanitised, so it can run script and style there, at the same trust level as a `build.py` or `effect.py` in any library asset (which Blender runs). The page is kept off the network (closed proxy, no name resolution, a Content-Security-Policy; SPEC section 13.4) and only episode text is escaped; that limits what a template can send out but is not a sandbox. Install only templates you trust. Because of the Content-Security-Policy a template can use inline `<style>`, inline SVG, and `data:` images and fonts, and nothing else.

Highlight: its `strength` param (default 0.45) is the opacity of the marker band; the text is drawn above the band. Text elements take `plate: true|false|"auto"` (and `style.shadow` for a paper-coloured halo on text without a plate); how the contrast is measured is in SPEC section 13.5.

Test a template with `stickman graphics <episode>`: the contact sheet and `build/graphics_report.json` show it at 1080 and at 360 px wide. `stickman library check` validates `asset.json` and that `template.html` exists.

## Growing the library

Any video can add assets; each one stays generic so later videos can reuse it.

- Add an asset when a story needs a place or object the library lacks. Build it generically: params for anything episode-specific (labels, colours, counts). Never hard-code episode text in a build.
- Same look as the rest: toon/flat materials from `ctx`, the palette, chunky readable shapes, no textures or downloaded models, outlines like the street's.
- Scale: characters ~1.75 m, doors >= 2.1 m, seats 0.47 m high.
- Keep it cheap: a set should render a still in under ~10 s at final quality.
- Every new asset gets a preview checked by eye (every cam) and passes `stickman library check`. The test suite runs `check` on the whole library.
