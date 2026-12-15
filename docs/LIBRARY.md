# Asset library

Places (sets), objects (props) and animations (effects) live in `library/`, not in the engine. Adding one never needs an engine edit. Full spec: SPEC.md section 10.

```
library/sets/<id>/{asset.json, build.py}      a place (the street, a hall, a cabin...)
library/props/<id>/{asset.json, build.py}     an object, usable on its own or inside sets (landmark_civic...)
library/effects/<id>/{asset.json, effect.py}  an animation over a span (teleport_out...)
```

Ids are slugs (`[a-z0-9][a-z0-9_]{0,47}`), unique across kinds. Private assets can live outside the repo: set `STICKMAN_LIBRARY_PATH=/a:/b` (same layout in each directory). An id that already exists in an earlier root is an error, never a shadow.

## Workflow

```
stickman library new set teleporter_hall --label "Teleporter hall: ..."   # placeholder that already builds
# edit library/sets/teleporter_hall/{asset.json,build.py}
stickman library preview teleporter_hall                 # ./library-previews/teleporter_hall__<cam>.png, look at them
stickman library preview landmark_civic --params '{"label":"LONDON"}'
stickman library check                                   # schema + imports, no Blender; exit 2 on a problem
stickman library list [--kind set|prop|effect] [--tag t]   /   stickman library show <id>
```

Preview draws marks as pink cones along their facing, with stand-in figures on the first two marks (sets); props get a three-quarter camera fitted to their bounding box; effects are applied to a stand-in figure and tiled over 4 frames. `--out file.png` picks the file (sets need `--cam` when they have several cams).

`stickman library new <kind> <id> --root DIR` scaffolds into another library root instead (channel-private assets: keep DIR on `STICKMAN_LIBRARY_PATH` so `check`, `list` and the engine see it). The id must still be unique across all roots.

## asset.json

`id`, `kind`, `version`, `label`, `tags`, `params`, and for sets/props `marks` (name -> description); sets also `cams` (must include `establish`) and `street` (true only for the v1/v2 street). Effects may set `"reveals": true`. `made_for` is free text.

Param types: `str`, `int`, `float` (optional `min`/`max`), `bool`, `color` (`#rrggbb`), `enum` (`values`); every param has a `default`. `object` exists only for the `street` set (it receives the plan's world layout).

## build.py / effect.py

```python
def build(ctx, root, params):   # sets and props
    ctx.obj("floor", ctx.box(12, 10, 0.1, -0.1), ctx.env(ctx.P["walk"]), root, loc=(0, 4, 0), smooth=False)
    return dict(marks={"spot": dict(pos=[0, 2, 0], facing_deg=0)},
                cams={"establish": dict(pos=[0, -6, 2.4], look=[0, 2, 1.1], lens=32)},
                parts={})        # named objects effects may animate

def apply(ctx, target, start, end, params):   # effects; leave the target as it should stay after `end`
```

- `root` is an empty at the asset's origin. +Y is into the scene, the camera looks from -Y, metres, ground at z = 0. Marks, cams and parts are local to `root`; `facing_deg` 0 faces the camera, positive turns toward +X. The names returned must equal the ones in asset.json (the engine warns otherwise).
- `params` arrive resolved: defaults filled in, values checked against asset.json.
- Use only `ctx` (plus `math`, `random`, `mathutils`, and `bpy`/`bmesh` inside functions): the module is imported without Blender by `library check`, so no `import bpy` at module level. Never read files or the network.

`ctx`: `obj, empty, box, cylinder, prism, lathe, torus, ellipsoid, text` (geometry, same signatures as the engine), `toon, flat, env, cloth, ink_flat` (materials), `hexc, shade`, `P` (palette dict), `kf(ob, path, frame, value)`, `has(id)` (does a library asset with this id exist), `prop(id, parent, loc=(0,0,0), rot_deg=0, params={})` (build another prop inside this asset; returns its result dict with `root`), `figure(parent, loc, facing_deg, seed, pose="stand"|"sit")` (static background stick figure, returns its joints), `rng` (seeded from the episode seed and the set id), `fps`, `warn(msg)`, `Vector`.

## House rules

Same look as the street: `env`/`toon` materials, palette colours, chunky shapes, outlines via `outline=` on `ctx.obj`. Characters are ~1.75 m, doors >= 2.1 m, seats 0.47 m. Put anything episode-specific (text, colours, counts) in params. Keep a still under ~10 s.
