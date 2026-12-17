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
| `room` | set | parametric closed interior: size, colours, window, door, `picture` (`day`, `night`, `none`: the home dressing's wall picture), dressing `empty`, `home`, `office`, `classroom`, `shop`, `waiting` | `center`, `left`, `right`, `door`, `window`, `board`, per-dressing seats (see below) | `wide`, `left`, `right`, `door`, `window`, `high`, `sofa`, `desk_1`, `desk_2`, `board`, `rows`, `shelves`, `counter`, `seats`, `display` (+ `establish`) | `width`, `depth`, `height`, `wall_color`, `floor_color`, `trim_color`, `accent`, `window`, `door`, `door_open`, `dressing`, `label` |
| `presenter_desk` | set | a presenter's desk with a monitor facing the camera, a calm room with shelves, an optional gear emblem on the wall behind | `seat` (pose `sit`), `stand`, `guest` | `wide`, `medium`, `close`, `side`, `screen` (+ `establish`) | `wall_color`, `trim_color`, `floor_color`, `desk_color`, `accent`, `wall_emblem` (`none`, `gear`) |
| `void` | set | abstract seamless stage: floor curving into the back wall | `center`, `left`, `right`, `p1`..`p6`, `r1`..`r8` | `wide`, `mid`, `close`, `high`, `left`, `right`, `top` (+ `establish`) | `color`, `floor_color`, `floor_lines`, `size` |
| `landmark_hospital`, `_civic`, `_tower`, `_school`, `_shop`, `_bank`, `_factory` | prop | the seven street landmarks | none | none | `label`, `color`, `w`, `d`, `h` (civic also `columns`, `symbol`) |
| `teleport_booth` | prop | capsule with an open front, glowing rings, plinth | `inside`, `front` | none | `accent`, `body` |
| `airliner` | prop | chunky passenger jet, ~30 m, nose towards -Y | none | none | `livery`, `stripe` |
| `departure_board` | prop | dark flight board on two posts, header and text rows | none | none | `title`, `rows`, `highlight` |
| `seat_row` | prop | N connected seats, `airport` or `airliner` style, facing the camera | `seat_1` to `seat_6` | none | `seats`, `style`, `color` |
| `teleport_scan` | effect | glowing ring sweeps down the figure; stays visible | | | `color` |
| `teleport_out` | effect | scan, then a bright column shoots up; the figure ends hidden (`hides`) | | | `color` |
| `teleport_in` | effect | a bright column thins away revealing the figure; ends visible (`reveals`) | | | `color` |

## `room` and `void`

`room`: a closed interior: floor x -W/2..W/2 from y = D out to y = -14, back wall at y = D, side walls at x = +-W/2 and a ceiling at z = H, all running on to y = -14. Cams stand inside at eye height (1.5 m) on the open side (y < 0), so no pixel shows world sky or outside ground (a geometry test checks the frustum of every cam, size and aspect; the exceptions are a window pane or an open door). The ceiling casts no shadow, so the shared sun still lights the room. Params: `width` 5..10 (6), `depth` 4.5..9 (5), `height` 2.5..4 (2.8), `wall_color`, `floor_color`, `trim_color`, `accent` (sofa, rug, chairs, waiting seats, counter front), `window` and `door` (`none|left|back|right`, default none), `door_open`, `dressing`, `label` (shop sign text, default `OPEN`; waiting-room number display, default `12`). Windows and doors open onto a pale flat daylight card: sets receive neither the time of day nor any light of their own, so the view out does not change with `world.time`. A classroom takes a window or door on the right wall only: `left` or `back` is a validation error (the board takes the left wall, the teacher's desk the back wall).

Nothing ever stands in anything. Furniture goes in first; the window and door are then slid along their walls to a free stretch (and made narrower, down to 0.8 m, when the room is tight); then the loose decor (lamp, plant) and the marks `center`, `left`, `right` and the queue, each on the nearest free floor spot; `door` and `window` stand just inside their openings. The test suite checks this on the recorded geometry for every dressing, a grid of sizes and every door and window wall: a standing character (0.3 m radius, 1.8 m tall) or a seated one on any listed mark touches no furniture, wall, door or frame, and no two listed marks are closer than 0.5 m. A dressing that cannot be laid out at the smallest sizes declares a larger minimum in asset.json `needs` (below): the classroom needs `depth` 6.

Cams are built once per set (an asset has no per-aspect cam definitions): `wide` (lens 16, up to 46 for deep rooms) is pitched down so the crown line sits in the top fifth of the frame and the floor group in the middle. The engine adapts the two establishing cams, `establish` and `wide`, to the aspect and to the cast standing in the set (a fit step, `fit_set_cam` in blender/engine.py, described in CONFIG.md, "Set cameras and aspects"): any set gets it, with nothing declared in asset.json; an asset author only has to give marks and cams that exist. A cam named `establish` or `wide` is the one fitted, so keep those two as whole-set views and put close views in other cams. Which marks and cams exist depends on the dressing and on `window`/`door`. asset.json declares this in an optional `when` block: `"when": {"marks": {"sofa_1": {"dressing": ["home"]}}, "cams": {"door": {"door": ["left", "back", "right"]}}}`. Keys are `marks` and `cams`; each name must be declared in `marks`/`cams`; each condition maps a declared param to the list of values for which the name exists (all params of a name must match; params not set take their default). A name without an entry always exists. `library.listed(info, "marks"|"cams", params)` gives the names that exist for a set's params and `library.hidden_note(info, key, name)` the reason a hidden one is missing; `validate_meta` rejects a malformed block. The build still returns every name (a hidden mark sits at `center`). A second optional block, `"needs": {"dressing": {"classroom": {"depth": 6}}}`, maps an enum param to `{value: {numeric param: minimum}}`: with that value the numeric param must be at least the minimum (`resolve_params` reports `room.depth: 5.0: out of range for dressing = classroom (needs at least 6.0)`; `validate_meta` checks the shape). Standing marks: `center`, `left`, `right` (kept out of the line between a furniture group and its cam), `door`, `window`, `board`. Parts for effects and cams (exported by the build; not yet declared in asset.json): `door`, `window_1`, `board`, `sofa`, `desk_1`, `desk_2`, `screen_1`, `screen_2`, `counter`, `shelves`, `display`, `seats`, `rows` where the dressing has them; the void exports `backdrop` and `floor`. Seats are 0.46 m high, the sit marks sit on the hip point, and the figure's legs may dangle.

| dressing | contents | marks | cams |
|---|---|---|---|
| `empty` | bare room | `center`, `left`, `right`, `door`, `window` | `wide`, `left`, `right`, `door`, `window`, `high` |
| `home` | sofa, low table, rug, lamp, picture | `sofa_1`..`sofa_3` (seated, facing the camera) | `sofa` |
| `office` | two desks turned 35 degrees toward the open side, whiteboard, plant | `desk_1.seat`, `desk_2.seat`, `desk_1.visit`, `desk_2.visit`, `board` | `desk_1`, `desk_2`, `board` |
| `classroom` | 2 rows of 3 desks, turned three-quarter toward a board on the left wall, teacher's desk at the back right | `row1.seat_1`..`row2.seat_3`, `teacher.seat`, `board` | `rows`, `board`; `wide` looks from the right; `depth` at least 6; `door` and `window` only `none` or `right` |
| `shop` | counter along Y with a till, shelves, sign | `counter.staff`, `counter.customer` (facing each other, three-quarter), `queue_1`..`queue_4` (a line leaving the customer toward the left) | `counter`, `shelves` (a wall shot: the queue is not in it) |
| `waiting` | row of 4 seats, reception desk, wall clock, number display | `seat_1`..`seat_4`, `counter.staff` (standing), `counter.customer`, `queue_1`..`queue_4` (along the desk side, clear of the seats) | `seats`, `counter`, `display` (`seats` and `display` are wall shots from the front left: the customer and the queue stand between them and the wall, so they are not shown) |

```json
"world": { "sets": { "office": { "use": "room", "params": { "dressing": "office", "window": "left", "door": "back" } } } },
"blocking": [ { "at": "line:1", "place": { "ann": "office.door" } },
              { "at": "line:2", "walk": { "ann": "office.desk_1.visit" }, "dur": 1.6 },
              { "at": "line:3", "place": { "bob": "office.desk_1.seat" }, "pose": { "bob": "sit" } } ]
```

`void`: the floor runs to the curve, rises through a radius of `size`/4 (at most 3 m) and becomes the back wall, which is far wider than any cam sees. Params: `color` (wall), `floor_color` (the curve blends the two), `floor_lines` (`none` default, `line` across the stage, `grid` of 1 m), `size` 8..30 (16, front-to-back wall distance). Floor, curve and wall are one surface with a smooth colour ramp, no seam. Marks: `center`, `left`, `right`, the row `p1`..`p6` (1 m apart along X), the ring `r1`..`r8` (radius 2 m, `r1` in front of the middle, clockwise seen from above, all facing the middle). Cams: `wide` (the row), `mid`, `close`, `high`, `left`, `right`, `top` (straight down from 12 m, +Y up in the image).

```json
"world": { "sets": { "stage": { "use": "void", "params": { "color": "#6f86b8", "floor_lines": "grid" } } } },
"blocking": [ { "at": "line:1", "place": { "ann": "stage.r1", "bob": "stage.r5" } } ],
"shots": [ { "at": 0, "type": "set", "set": "stage", "cam": "top" } ]
```

## Workflow

```
stickman library new set teleporter_hall --label "Teleporter hall: ..."   # placeholder that already builds
# edit library/sets/teleporter_hall/{asset.json,build.py}
stickman library preview teleporter_hall                 # ./library-previews/teleporter_hall__<cam>.png, look at them
stickman library preview landmark_civic --params '{"label":"NORTH"}'
stickman library check                                   # schema + imports, no Blender; exit 2 on a problem
stickman library list [--kind set|prop|effect|graphic|preset] [--tag t]   /   stickman library show <id>
```

Preview draws marks as pink cones along their facing, with stand-in figures on the first two marks (sets); props get a three-quarter camera fitted to their bounding box; effects are applied to a stand-in figure and tiled over 4 frames. `--out file.png` picks the file (sets need `--cam` when they have several cams).

`stickman library new <kind> <id> --root DIR` scaffolds into another library root instead (channel-private assets: keep DIR on `STICKMAN_LIBRARY_PATH` so `check`, `list` and the engine see it). The id must still be unique across all roots.

## asset.json

`id`, `kind`, `version`, `label`, `tags`, `params`, and for sets/props `marks` (name -> description); sets also `cams` (must include `establish`) and `street` (true only for the v1/v2 street). Effects may set `"reveals": true` (leaves a hidden character visible) or `"hides": true` (leaves a visible one hidden), not both. Sets may list `parts` (name -> description): the objects a camera can frame or follow as `<set id>.<part>`; when a set lists them, a shot may name only those. `when` (`{"marks"|"cams"|"parts": {name: {param: [values]}}}`) says an entry exists only for those param values: validation then rejects it for other params and says why (`"sofa_1" exists only with dressing = home`). `needs` (`{enum param: {value: {numeric param: minimum, or enum param: [allowed values]}}}`) narrows other params for one value, e.g. a classroom needs `depth` 6 and a door on the right wall or none. `stickman caps --json` reports `when` and `needs` with each asset.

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
