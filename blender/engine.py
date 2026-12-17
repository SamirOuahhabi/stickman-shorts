"""stickman-shorts engine: builds, animates and renders a 3D toon stickman dialogue scene from scene.json.

usage: blender -b --factory-startup -P blender/engine.py -- <abs scene.json> <stills|render|lineup|frames|resolve> [A-B | spec.json | out.json]
  stills : one PNG per shot (frame start + 0.6 * (end - start)) as <shot id>.png in render.stills_dir
  render : PNG frames f_####.png in render.frames_dir (optional frame range A-B)
  lineup : look-dev; ignores shots, puts the whole cast side by side on the sidewalk, writes lineup.png
  frames : renders chosen frames: spec.json = {"frames": [[frame, "out.png"], ...], optional width, height, samples, dof overriding render.*}
  resolve: no rendering; writes the resolved-geometry report (SPEC 11.5) to out.json (default: resolved.json next to stills_dir)
  stills writes that report too, as a by-product (render does not).
v2 (all optional): crowd + crowd_actions (extras built with build_character), world_keys (time-of-day keys),
  bank/factory landmarks, crowd/overhead shots. The narrator is never built.
Places (the street, landmarks) are library assets built through blender/library_rt.py: see docs/LIBRARY.md.
Axes: Z up, characters are built facing -Y, the street runs along X. No numpy, no external assets.
"""
import os, sys

if os.environ.get("STICKMAN_PARENT_PID") and sys.platform == "linux":  # die with the CLI, so a killed render leaves no Blender writing frames
    try:
        import ctypes
        # PDEATHSIG is tied to the parent thread that spawned this process, which stays alive for the whole subprocess.run call
        if ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, 9) == 0 and os.getppid() == 1:  # PR_SET_PDEATHSIG, SIGKILL
            os._exit(1)  # orphaned before the call. Not compared with the CLI's pid: a launcher script may sit between the two
    except (OSError, AttributeError, ValueError):
        pass
elif os.environ.get("STICKMAN_PARENT_PID") and sys.platform == "darwin":  # no PDEATHSIG here: look for the CLI once a second
    import threading, time

    def die_with_parent(pid=int(os.environ["STICKMAN_PARENT_PID"])):
        while True:
            try:
                os.kill(pid, 0)
            except (ProcessLookupError, PermissionError):  # gone, or its pid now belongs to another user
                os._exit(1)
            time.sleep(1)
    threading.Thread(target=die_with_parent, daemon=True).start()

import bpy, bmesh, json, math, os, random, re, sys, traceback
from types import SimpleNamespace
from bpy_extras import anim_utils
from mathutils import Euler, Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import library_rt  # noqa: E402
from stickman_shorts import acting, camera, library, walk as gait  # noqa: E402  (pure python: held faces, the framing tables and the walking gait; library_rt put the repo on the path)


def warn(msg):
    print("WARN:", msg)


# ---------------------------------------------------------------- colours and materials
def hexc(h):
    """hex string (or an RGB list, taken as already linear) -> linear RGB tuple"""
    if not isinstance(h, str):
        return tuple(h[:3])
    h = h.lstrip("#")
    srgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in srgb)


def shade(h, k):
    """mix a hex colour toward white (k > 0) or black (k < 0)"""
    h = h.lstrip("#")
    rgb = [int(h[i:i + 2], 16) for i in (0, 2, 4)]
    tgt = 255 if k > 0 else 0
    return "#%02x%02x%02x" % tuple(round(c + (tgt - c) * abs(k)) for c in rgb)


def sock(sockets, ident):
    return next(s for s in sockets if s.identifier == ident)


def toon(name, color, bands=(0.62, 1.0), cut=0.3, rim=0.0, rim_w=0.7, paint=None):
    """Emission of (lit band x colour): constant ramp over Shader-to-RGB of a white diffuse, plus an optional
    cream crescent on the upper-left silhouette (view space). paint(node tree) -> colour output: a pattern in place of the flat colour."""
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    N_ = nt.nodes.new
    out, dif, s2r, bw, ramp = (N_("ShaderNodeOutputMaterial"), N_("ShaderNodeBsdfDiffuse"), N_("ShaderNodeShaderToRGB"),
                               N_("ShaderNodeRGBToBW"), N_("ShaderNodeValToRGB"))
    ramp.color_ramp.interpolation = "CONSTANT"
    els = ramp.color_ramp.elements
    els[0].position, els[0].color = 0.0, (bands[0],) * 3 + (1,)
    els[1].position, els[1].color = cut, (bands[1],) * 3 + (1,)
    if len(bands) == 3:
        els.new(cut * 2.2).color = (bands[2],) * 3 + (1,)
    mul = N_("ShaderNodeMix")
    mul.data_type, mul.blend_type = "RGBA", "MULTIPLY"
    sock(mul.inputs, "Factor_Float").default_value = 1.0
    sock(mul.inputs, "B_Color").default_value = (*color, 1)
    if paint:
        nt.links.new(paint(nt), sock(mul.inputs, "B_Color"))
    em = N_("ShaderNodeEmission")
    L_ = nt.links.new
    L_(dif.outputs[0], s2r.inputs[0]); L_(s2r.outputs[0], bw.inputs[0]); L_(bw.outputs[0], ramp.inputs[0])
    L_(ramp.outputs[0], sock(mul.inputs, "A_Color"))
    col_out = sock(mul.outputs, "Result_Color")
    if rim:
        geo = N_("ShaderNodeNewGeometry")
        dot = N_("ShaderNodeVectorMath"); dot.operation = "DOT_PRODUCT"
        L_(geo.outputs["Normal"], dot.inputs[0]); L_(geo.outputs["Incoming"], dot.inputs[1])
        fr = N_("ShaderNodeMath"); fr.operation = "LESS_THAN"; fr.inputs[1].default_value = 1 - rim_w
        L_(dot.outputs["Value"], fr.inputs[0])
        vt = N_("ShaderNodeVectorTransform")
        vt.vector_type, vt.convert_from, vt.convert_to = "NORMAL", "WORLD", "CAMERA"
        L_(geo.outputs["Normal"], vt.inputs[0])
        d2 = N_("ShaderNodeVectorMath"); d2.operation = "DOT_PRODUCT"
        d2.inputs[1].default_value = Vector((-0.55, 0.8, 0.0)).normalized()
        L_(vt.outputs[0], d2.inputs[0])
        side = N_("ShaderNodeMath"); side.operation = "GREATER_THAN"; side.inputs[1].default_value = 0.3
        L_(d2.outputs["Value"], side.inputs[0])
        k = N_("ShaderNodeMath"); k.operation = "MULTIPLY"
        L_(fr.outputs[0], k.inputs[0]); L_(side.outputs[0], k.inputs[1])
        k2 = N_("ShaderNodeMath"); k2.operation = "MULTIPLY"; k2.inputs[1].default_value = rim
        L_(k.outputs[0], k2.inputs[0])
        mix = N_("ShaderNodeMix"); mix.data_type = "RGBA"
        sock(mix.inputs, "B_Color").default_value = (*hexc("#f6e7c6"), 1)
        L_(k2.outputs[0], sock(mix.inputs, "Factor_Float")); L_(col_out, sock(mix.inputs, "A_Color"))
        col_out = sock(mix.outputs, "Result_Color")
    L_(col_out, em.inputs["Color"]); L_(em.outputs[0], out.inputs[0])
    return m


def flat(name, color):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    em, out = nt.nodes.new("ShaderNodeEmission"), nt.nodes.new("ShaderNodeOutputMaterial")
    em.inputs["Color"].default_value = (*color, 1)
    nt.links.new(em.outputs[0], out.inputs[0])
    return m


_CACHE = {}


def cached(kind, hexs, make):
    if (kind, hexs) not in _CACHE:
        _CACHE[(kind, hexs)] = make()
    return _CACHE[(kind, hexs)]


def cloth(h):
    return cached("cloth", h, lambda: toon("cloth" + h, hexc(h), bands=(0.7, 1.0), cut=1.0, rim=0.45, rim_w=0.74))


def splash(base, colors, seed=0):
    """paint for toon(): loose brush marks of the palette `colors` on `base`, in object space (they stay on the cloth as the figure moves).
    Two layers of noise-bent Voronoi cells, stretched along different directions; each cell that is painted takes one palette colour."""
    def paint(nt):
        N_, L_ = nt.nodes.new, nt.links.new
        tc = N_("ShaderNodeTexCoord")
        out = None
        for k, (turn, stretch, scale, size) in enumerate((((0.3, 0.5, 0.7), (1.0, 1.0, 0.42), 10.0, 0.44), ((0.9, 0.2, -0.8), (1.0, 1.0, 0.36), 13.0, 0.40))):
            noise = N_("ShaderNodeTexNoise")
            noise.inputs["Scale"].default_value, noise.inputs["Detail"].default_value = 16.0, 1.0
            bend = N_("ShaderNodeVectorMath"); bend.operation = "MULTIPLY_ADD"
            bend.inputs[1].default_value, bend.inputs[2].default_value = (0.09,) * 3, (seed * 1.7 + k * 5.3, seed * 2.9, k * 3.1)
            add = N_("ShaderNodeVectorMath"); add.operation = "ADD"
            mp = N_("ShaderNodeMapping")
            mp.inputs["Rotation"].default_value, mp.inputs["Scale"].default_value = turn, stretch
            vor = N_("ShaderNodeTexVoronoi")
            vor.inputs["Scale"].default_value = scale
            L_(tc.outputs["Object"], noise.inputs["Vector"]); L_(noise.outputs["Color"], bend.inputs[0])
            L_(tc.outputs["Object"], add.inputs[0]); L_(bend.outputs[0], add.inputs[1])
            L_(add.outputs[0], mp.inputs["Vector"]); L_(mp.outputs[0], vor.inputs["Vector"])
            sep = N_("ShaderNodeSeparateColor"); L_(vor.outputs["Color"], sep.inputs[0])
            ramp = N_("ShaderNodeValToRGB"); ramp.color_ramp.interpolation = "CONSTANT"
            els = ramp.color_ramp.elements
            while len(els) < len(colors):
                els.new(0.5)
            while len(els) > max(1, len(colors)):
                els.remove(els[-1])
            for i, c in enumerate(colors):
                els[i].position = i / len(colors)
            for i, c in enumerate(colors):
                els[i].color = (*hexc(c), 1)
            L_(sep.outputs[0], ramp.inputs[0])
            near = N_("ShaderNodeMath"); near.operation = "LESS_THAN"; near.inputs[1].default_value = size
            L_(vor.outputs["Distance"], near.inputs[0])
            some = N_("ShaderNodeMath"); some.operation = "LESS_THAN"; some.inputs[1].default_value = 0.72  # the other cells stay bare cloth
            L_(sep.outputs[1], some.inputs[0])
            both = N_("ShaderNodeMath"); both.operation = "MULTIPLY"
            L_(near.outputs[0], both.inputs[0]); L_(some.outputs[0], both.inputs[1])
            mix = N_("ShaderNodeMix"); mix.data_type = "RGBA"
            if out is None:
                sock(mix.inputs, "A_Color").default_value = (*hexc(base), 1)
            else:
                L_(out, sock(mix.inputs, "A_Color"))
            L_(both.outputs[0], sock(mix.inputs, "Factor_Float")); L_(ramp.outputs[0], sock(mix.inputs, "B_Color"))
            out = sock(mix.outputs, "Result_Color")
        return out
    return paint


def top_cloth(o, seed=0):
    """the material of the top: plain cloth, or cloth with the look's pattern (seed: another stretch of it, so the sleeves do not mirror)"""
    h = o["top_color"]
    if o["pattern"] != "splash":
        return cloth(h)
    cols = tuple(o["pattern_colors"] or SPLASH_COLORS)
    return cached("splash", (h, cols, seed), lambda: toon("splash" + h, hexc(h), bands=(0.7, 1.0), cut=1.0, rim=0.45, rim_w=0.74, paint=splash(h, cols, seed)))


def env(h):
    return cached("env", h, lambda: toon("env" + h, hexc(h), bands=(0.66, 0.84, 1.0), cut=0.6))


def ink_flat(h):
    return cached("flat", h, lambda: flat("flat" + h, hexc(h)))


OUTLINE = INK = FACE = None


def init_materials():
    global OUTLINE, INK, FACE
    OUTLINE = flat("outline", hexc("#020203"))
    OUTLINE.use_backface_culling = True
    INK = toon("ink", hexc("#020203"), rim=1.0, rim_w=0.7)
    FACE = flat("face_ink", hexc("#fbf3e4"))


# ---------------------------------------------------------------- geometry
COL = None


def obj(name, build, mats, parent=None, loc=(0, 0, 0), rot=(0, 0, 0), scale=(1, 1, 1), outline=0.0, smooth=True):
    bm = bmesh.new()
    build(bm)
    if smooth:
        for f in bm.faces:
            f.smooth = True
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me); bm.free()
    for m in (mats if isinstance(mats, (list, tuple)) else [mats]):
        me.materials.append(m)
    ob = bpy.data.objects.new(name, me)
    COL.objects.link(ob)
    ob.parent = parent
    ob.location, ob.rotation_euler, ob.scale = loc, rot, scale
    if outline:  # inverted hull: black emission material offset onto the flipped shell, backface culled
        me.materials.append(OUTLINE)
        sd = ob.modifiers.new("hull", "SOLIDIFY")
        sd.thickness, sd.offset, sd.use_flip_normals, sd.use_rim = outline, 1.0, True, False
        sd.material_offset = len(me.materials) - 1
    return ob


def empty(name, parent=None, loc=(0, 0, 0), rot=(0, 0, 0)):
    ob = bpy.data.objects.new(name, None)
    ob.empty_display_size = 0.05
    COL.objects.link(ob)
    ob.parent, ob.location, ob.rotation_euler = parent, loc, rot
    return ob


def capsule(length, r, hang=True):
    def b(bm):
        bmesh.ops.create_uvsphere(bm, u_segments=20, v_segments=12, radius=r)
        for v in bm.verts:
            v.co.z += length / 2 if v.co.z > 1e-6 else -length / 2 if v.co.z < -1e-6 else 0
            if hang:
                v.co.z -= length / 2
    return b


def ellipsoid(sx, sy, sz, seg=24):
    def b(bm):
        bmesh.ops.create_uvsphere(bm, u_segments=seg, v_segments=seg // 2, radius=1, matrix=Matrix.Diagonal((sx, sy, sz, 1)))
    return b


def catmull(pts, n=5):
    out = []
    P = [pts[0]] + pts + [pts[-1]]
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = (Vector(P[j]) for j in (i - 1, i, i + 1, i + 2))
        for k in range(n):
            t = k / n
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t + (-p0 + 3 * p1 - 3 * p2 + p3) * t ** 3))
    out.append(Vector(pts[-1]))
    return out


def lathe(profile, seg=40, sy=1.0, n=5):
    """profile: [(radius, z)] bottom -> top; radius ~0 makes a pole. n=1 keeps the points as given (no smoothing)."""
    def b(bm):
        rings = []
        for r, z in catmull(profile, n):
            if r < 1e-5:
                rings.append([bm.verts.new((0, 0, z))])
            else:
                rings.append([bm.verts.new((r * math.cos(2 * math.pi * i / seg), sy * r * math.sin(2 * math.pi * i / seg), z)) for i in range(seg)])
        for a, c in zip(rings, rings[1:]):
            for i in range(seg):
                j = (i + 1) % seg
                if len(a) == 1:
                    bm.faces.new((a[0], c[i], c[j]))
                elif len(c) == 1:
                    bm.faces.new((a[i], a[j], c[0]))
                else:
                    bm.faces.new((a[i], a[j], c[j], c[i]))
    return b


def torus(R, r, seg=32, sides=10, axis="Y"):
    """axis Y: ring in the XZ plane (normal Y); axis Z: horizontal ring"""
    def b(bm):
        rings = []
        for i in range(seg):
            a = 2 * math.pi * i / seg
            ring = []
            for j in range(sides):
                c = 2 * math.pi * j / sides
                x, z = (R + r * math.cos(c)) * math.cos(a), (R + r * math.cos(c)) * math.sin(a)
                y = r * math.sin(c)
                ring.append(bm.verts.new((x, y, z) if axis == "Y" else (x, z, y)))
            rings.append(ring)
        for i in range(seg):
            for j in range(sides):
                a, c = rings[i], rings[(i + 1) % seg]
                bm.faces.new((a[j], a[(j + 1) % sides], c[(j + 1) % sides], c[j]))
    return b


def box(w, d, h, z0=0.0, bevel=0.0):
    def b(bm):
        bmesh.ops.create_cube(bm, size=1, matrix=Matrix.Translation((0, 0, z0 + h / 2)) @ Matrix.Diagonal((w, d, h, 1)))
        if bevel:
            bmesh.ops.bevel(bm, geom=bm.edges[:], offset=bevel, segments=3, affect="EDGES", profile=0.5)
    return b


def cylinder(r, h, seg=24, z0=0.0):
    def b(bm):
        bmesh.ops.create_cone(bm, cap_ends=True, segments=seg, radius1=r, radius2=r, depth=h, matrix=Matrix.Translation((0, 0, z0 + h / 2)))
    return b


def prism(w, d, h, z0=0.0):
    """gable roof: triangle in XZ, extruded along Y"""
    def b(bm):
        v = [bm.verts.new(p) for p in ((-w / 2, -d / 2, z0), (w / 2, -d / 2, z0), (0, -d / 2, z0 + h),
                                       (-w / 2, d / 2, z0), (w / 2, d / 2, z0), (0, d / 2, z0 + h))]
        for f in ((0, 1, 2), (5, 4, 3), (0, 3, 4, 1), (1, 4, 5, 2), (2, 5, 3, 0)):
            bm.faces.new([v[i] for i in f])
    return b


BOLD = library.label_font()


def text(name, body, size, mat, parent=None, loc=(0, 0, 0), maxw=None, extrude=0.04):
    """label facing -Y (readable from the front of a landmark); size shrinks so the text fits maxw"""
    if maxw:
        size = min(size, maxw / (0.72 * max(1, len(body))))
    cu = bpy.data.curves.new(name, "FONT")
    cu.body, cu.size, cu.extrude = body, size, extrude
    cu.align_x, cu.align_y = "CENTER", "CENTER"
    if BOLD:
        cu.font = bpy.data.fonts.load(str(BOLD), check_existing=True)
    ob = bpy.data.objects.new(name, cu)
    ob.data.materials.append(mat)
    COL.objects.link(ob)
    ob.parent, ob.location, ob.rotation_euler = parent, loc, (math.pi / 2, 0, 0)
    return ob


# ---------------------------------------------------------------- look resolution
DEFAULT_LOOK = dict(top="hoodie", top_color="#d9503f", accent=None, bottom="pants", bottom_color="#2c3346", shoes="#f1ede6",
                    hat="none", hat_color="#f1e9d6", hair="none", scarf=None, glasses=False, build=1.0, height=1.0, face_scale=1.45,
                    beard="none", headphones=None, headphones_on="neck", undershirt="#f1ede6", pattern="none", pattern_colors=None,
                    hair_color=None, skin_color=None)  # hair_color, skin_color: bean only (the classic head is ink); None = the design's own
SPLASH_COLORS = ("#8f5bd6", "#f2d22e", "#a6d83a", "#f06fae", "#2fb5b0")  # pattern_colors not set: purple, yellow, lime, pink, teal
CHOICES = dict(top=("hoodie", "coat", "jacket", "tee", "shirt"), bottom=("pants", "shorts", "skirt"),
               hat=("none", "cap", "beanie", "headband", "beret"), hair=("none", "bun", "ponytail", "spiky"),
               beard=("none", "short", "strap"), headphones_on=("neck", "ears"), pattern=("none", "splash"))
COLOR_KEYS = ("top_color", "accent", "bottom_color", "shoes", "hat_color", "scarf", "hair_color", "skin_color", "headphones", "undershirt")
RANGES = dict(build=(0.85, 1.2), height=(0.9, 1.1), face_scale=(1.0, 1.8))


def resolve_look(cid, look):
    o = dict(DEFAULT_LOOK)
    for k, v in (look or {}).items():
        if k in o:
            o[k] = v
        else:
            warn(f"{cid}: unknown look field {k!r} ignored")
    for k, opts in CHOICES.items():
        if o[k] not in opts:
            warn(f"{cid}: unknown {k} {o[k]!r}, using {DEFAULT_LOOK[k]!r}")
            o[k] = DEFAULT_LOOK[k]
    for k in COLOR_KEYS:
        if o[k] is not None and not (isinstance(o[k], str) and re.fullmatch(r"#?[0-9a-fA-F]{6}", o[k])):
            warn(f"{cid}: bad colour {k}={o[k]!r}, using default")
            o[k] = DEFAULT_LOOK[k]
    for k, (lo, hi) in RANGES.items():
        try:
            o[k] = min(hi, max(lo, float(o[k])))
        except (TypeError, ValueError):
            warn(f"{cid}: bad {k}={o[k]!r}, using default")
            o[k] = DEFAULT_LOOK[k]
    o["glasses"] = bool(o["glasses"])
    o["undershirt"] = o["undershirt"] or DEFAULT_LOOK["undershirt"]
    pc = o["pattern_colors"]
    if pc is not None and not (isinstance(pc, (list, tuple)) and 1 <= len(pc) <= 8 and all(isinstance(c, str) and re.fullmatch(r"#?[0-9a-fA-F]{6}", c) for c in pc)):
        warn(f"{cid}: bad pattern_colors {pc!r}, using the default palette")
        o["pattern_colors"] = None
    o["accent"] = o["accent"] or shade(o["top_color"], 0.5)
    return o


# ---------------------------------------------------------------- character
HEAD_R, TORSO, UARM, FARM, THIGH, SHIN = 0.212, 0.46, 0.30, 0.27, 0.43, 0.43
HIP_H = THIGH + SHIN + 0.075
HEAD_Z = TORSO + 0.15  # head centre above the spine pivot (no neck: head sits on the hood)
HAND_REACH = FARM + 0.02  # elbow to hand centre


def on_head(az, el, rr=HEAD_R + 0.0015):
    d = Vector((math.sin(math.radians(az)) * math.cos(math.radians(el)), -math.cos(math.radians(az)) * math.cos(math.radians(el)),
                math.sin(math.radians(el))))
    return d * rr, d.to_track_quat("-Y", "Z").to_euler()


def dome_profile(R, z0, sz=1.0, steps=10):
    """closed dome over the head from z0 up (bottom -> top), radius R about the head centre, vertical stretch sz"""
    a0 = math.asin(z0 / R)
    pts = [(0.0, z0 * sz)]
    for i in range(steps):
        a = a0 + (math.pi / 2 - a0) * i / steps
        pts.append((R * math.cos(a), R * sz * math.sin(a)))
    pts.append((0.0, R * sz))
    return pts


def build_hat(name, o, head):
    hat, hc = o["hat"], cloth(o["hat_color"])
    if hat == "cap":
        R = HEAD_R + 0.012
        obj(name + "_cap", lathe(dome_profile(R, 0.045, 1.0, 12), n=1), hc, head, rot=(0.12, 0, 0), outline=0.006)
        obj(name + "_brim", ellipsoid(0.12, 0.13, 0.014), cloth(shade(o["hat_color"], -0.2)), head, (0, -0.2, 0.07), (-0.2, 0, 0), outline=0.004)
        obj(name + "_btn", ellipsoid(0.014, 0.014, 0.01, 12), cloth(shade(o["hat_color"], -0.25)), head, (0, 0.0, R + 0.0))
    elif hat == "beanie":
        R, z0, sz = HEAD_R + 0.016, 0.095, 1.12
        obj(name + "_beanie", lathe(dome_profile(R, z0, sz, 12), n=1), hc, head, outline=0.006)
        rr = math.sqrt(R * R - z0 * z0)
        obj(name + "_cuff", torus(rr + 0.004, 0.027, sides=10, axis="Z"), cloth(shade(o["hat_color"], 0.3)), head, (0, 0, z0 + 0.012),
            scale=(1, 1, 1.15), outline=0.005)
        obj(name + "_pom", ellipsoid(0.05, 0.05, 0.05, 16), cloth(shade(o["hat_color"], 0.3)), head, (0, 0.01, R * sz + 0.03), outline=0.004)
    elif hat == "headband":
        z0 = 0.09
        rr = math.sqrt((HEAD_R + 0.004) ** 2 - z0 * z0)
        obj(name + "_band", torus(rr + 0.004, 0.016, sides=8, axis="Z"), hc, head, (0, 0, z0), scale=(1, 1, 1.9), outline=0.004)
    elif hat == "beret":
        obj(name + "_beret", ellipsoid(0.255, 0.245, 0.085, 32), hc, head, (0.03, 0.0, 0.15), (0.1, 0.2, 0), outline=0.006)
        obj(name + "_stalk", capsule(0.03, 0.012, hang=False), hc, head, (0.07, 0.0, 0.225), outline=0.003)


def build_hair(name, o, head):
    acc = cloth(o["accent"])
    if o["hair"] == "bun":
        obj(name + "_bun", ellipsoid(0.085, 0.085, 0.085, 32), INK, head, (0, 0.1, 0.2), outline=0.005)
        obj(name + "_tie", torus(0.055, 0.014, axis="Y"), acc, head, (0, 0.075, 0.18), (-0.9, 0, 0), outline=0.004)
    elif o["hair"] == "ponytail":
        obj(name + "_tail", lathe([(0, -0.32), (0.02, -0.29), (0.045, -0.2), (0.05, -0.1), (0.035, -0.02), (0, 0.01)]), INK, head,
            (0, 0.215, 0.04), (0.45, 0, 0), outline=0.005)
        obj(name + "_tie", torus(0.034, 0.012, axis="Z"), acc, head, (0, 0.215, 0.04), (0.45, 0, 0), outline=0.004)
    elif o["hair"] == "spiky" and o["hat"] in ("none", "headband"):  # a hat covers it
        obj(name + "_spikes", spikes(SPIKY), INK, head, outline=0.005)


def spikes(tufts, sides=7, rings=6):
    """chunky bent tufts as one mesh. tufts: [(azimuth, elevation, length, radius, lean)]: degrees on the classic head (azimuth 0 = the face, + = the figure's
    left), metres, and lean = (x, y, z) added to the outward direction; the tips curl further the same way"""
    def b(bm):
        for az, el, ln, r, lean in tufts:
            n = on_head(az, el, 1.0)[0]
            d = (n + Vector(lean)).normalized()
            base, curl = n * (HEAD_R * 0.97) - d * r * 0.5, Vector(lean) * ln * 0.45
            u = d.cross(Vector((0, 1, 0.01))).normalized()
            v = d.cross(u)
            prev = None
            for i in range(rings):
                t = i / rings
                c, rr = base + d * ((ln + r * 0.5) * t) + curl * t * t, r * (1 - t ** 2.0) ** 0.85
                ring = [bm.verts.new(c + (u * math.cos(a) + v * math.sin(a)) * rr) for a in (2 * math.pi * k / sides for k in range(sides))]
                for k in range(sides if prev else 0):
                    bm.faces.new((prev[k], prev[(k + 1) % sides], ring[(k + 1) % sides], ring[k]))
                prev = ring
            tip = bm.verts.new(base + d * (ln + r * 0.5) + curl)
            for k in range(sides):
                bm.faces.new((prev[k], prev[(k + 1) % sides], tip))
    return b


SPIKY = [  # short messy hair swept up and a little to the figure's left: the front row, the crown, the sides and the back
    (-50, 40, 0.036, 0.055, (-0.2, 0.0, 0.5)), (-30, 46, 0.06, 0.057, (0.1, -0.15, 0.6)), (-10, 47, 0.072, 0.059, (0.35, -0.2, 0.6)),
    (10, 47, 0.078, 0.059, (0.5, -0.2, 0.6)), (30, 45, 0.067, 0.057, (0.6, -0.15, 0.5)), (50, 39, 0.047, 0.053, (0.6, 0.0, 0.4)),
    (-70, 62, 0.036, 0.064, (-0.1, 0.0, 0.4)), (-20, 68, 0.06, 0.068, (0.25, 0.0, 0.4)), (45, 66, 0.057, 0.066, (0.5, 0.0, 0.4)), (180, 80, 0.042, 0.07, (0.3, 0.1, 0.3)),
    (-80, 22, 0.021, 0.048, (-0.1, 0.1, 0.8)), (80, 22, 0.024, 0.048, (0.1, 0.1, 0.8)), (-94, 44, 0.03, 0.057, (-0.1, 0.1, 0.5)), (92, 44, 0.033, 0.057, (0.25, 0.1, 0.5)),
    (-140, 44, 0.033, 0.063, (-0.1, 0.2, 0.4)), (180, 42, 0.033, 0.064, (0.1, 0.2, 0.4)), (140, 44, 0.036, 0.063, (0.2, 0.2, 0.4)),
    (-150, 14, 0.024, 0.055, (0, 0.1, 0.3)), (180, 10, 0.024, 0.057, (0, 0.1, 0.3)), (150, 14, 0.024, 0.055, (0, 0.1, 0.3))]


def build_glasses(name, head, fs):
    g = ink_flat("#fbf3e4")
    rr = HEAD_R + 0.005
    for k in (-1, 1):
        p, r = on_head(k * 15.5, -1.0, rr)
        obj(name + "_lens", torus(0.034, 0.0028, seg=28, sides=6), g, head, p, r)
    p, r = on_head(0, 0.5, rr)
    obj(name + "_bridge", torus(0.012, 0.0024, seg=12, sides=5), g, head, p, r)
    for k in (-1, 1):  # temples running back over the ears
        obj(name + "_temple", capsule(0.1, 0.0024, hang=False), g, head, (k * 0.2, -0.065, 0.0), (math.pi / 2, 0, 0))


def tube(pts, r, sides=8, n=5):
    """a round tube through the points (smoothed), open ends"""
    def b(bm):
        P_ = catmull([Vector(p) for p in pts], n)
        prev = u = None
        for i, p in enumerate(P_):
            t = (P_[min(i + 1, len(P_) - 1)] - P_[max(i - 1, 0)]).normalized()
            u = (u - t * u.dot(t) if u else t.orthogonal()).normalized()  # carried along the tube, so it never twists
            v = t.cross(u)
            ring = [bm.verts.new(p + (u * math.cos(a) + v * math.sin(a)) * r) for a in (2 * math.pi * k / sides for k in range(sides))]
            for k in range(sides if prev else 0):
                bm.faces.new((prev[k], prev[(k + 1) % sides], ring[(k + 1) % sides], ring[k]))
            prev = ring
        bm.faces.new(prev)
    return b


def build_shirt(cid, o, spine, R, sy, b, z0, z1, k, ol):
    """the open button shirt over the undershirt-coloured body: a shell round the torso R(z) (depth ratio sy, width b) from z0 to z1, open down the
    front and widening to a V at the top, with rolled front edges and two collar points. k scales the details (1 = the classic torso)."""
    mat = top_cloth(o)
    trim = cloth(shade(o["top_color"], 0.16))
    gap = lambda z: 0.20 + 0.34 * max(0.0, (z - z0) / (z1 - z0) - 0.45) / 0.55  # half opening (radians from the front)

    def at(a, z, lift):
        r = R(z) + lift
        return Vector((b * r * math.sin(a), -sy * r * math.cos(a), z))

    def shell(bm):
        nz, na = 16, 40
        rows = []
        for i in range(nz + 1):
            z = z0 + (z1 - z0) * i / nz
            g = gap(z)
            rows.append([bm.verts.new(at(g + (2 * math.pi - 2 * g) * j / na, z, 0.012 * k)) for j in range(na + 1)])
        for p, q in zip(rows, rows[1:]):
            for j in range(na):
                bm.faces.new((p[j], p[j + 1], q[j + 1], q[j]))
    obj(cid + "_shirt", shell, mat, spine, outline=ol)
    zt = z0 + (z1 - z0) * 0.93
    for s in (-1, 1):
        obj(cid + "_placket", tube([at(s * gap(z), z, 0.013 * k) for z in (z0 + (z1 - z0) * i / 8 for i in range(9))], 0.0075 * k), trim, spine, outline=ol * 0.7)

        def flap(bm, s=s):  # a pointed collar wing lying on the chest: corners (angle, height), mapped onto the torso
            A, B, C, D = (0.46, zt), (1.2, zt), (0.86, zt - 0.09 * k), (0.30, zt - 0.145 * k)
            g = []
            for i in range(7):
                u = i / 6
                l, r = [A[m] + (D[m] - A[m]) * u for m in (0, 1)], [B[m] + (C[m] - B[m]) * u for m in (0, 1)]
                g.append([bm.verts.new(at(s * (l[0] + (r[0] - l[0]) * j / 6), l[1] + (r[1] - l[1]) * j / 6, (0.024 + 0.006 * u) * k)) for j in range(7)])
            for p, q in zip(g, g[1:]):
                for j in range(6):
                    bm.faces.new((p[j], p[j + 1], q[j + 1], q[j]))
        w = obj(cid + "_lapel", flap, mat, spine, outline=ol * 0.8)
        if sum(p.normal.y * p.area for p in w.data.polygons) > 0:  # an open sheet: make it face the front, or its outline hull covers it
            w.data.flip_normals()


def build_headphones(cid, o, spine, x, y, z, r, back, up, ol):
    """over-ear headphones resting round the neck: the cups hang at (+-x, y, z) on the chest (radius r), turned in toward the chin, the band runs round the
    back of the neck (back: its y there, up: its height)"""
    dark, mid, acc = cloth("#252a36"), cloth("#3b4356"), cloth(o["headphones"])
    for s in (-1, 1):
        g = empty(cid + "_cup", spine, (s * x, y, z), (0.12, 0.10 * s, -0.38 * s))
        obj(cid + "_cupshell", ellipsoid(r, r * 0.62, r * 1.12), dark, g, outline=ol)
        obj(cid + "_cupring", torus(r * 0.97, r * 0.07, axis="Y"), acc, g, (0, r * 0.1, 0), scale=(1, 1, 1.12), outline=ol * 0.4)
        obj(cid + "_cushion", torus(r * 0.56, r * 0.2, axis="Y"), acc, g, (0, -r * 0.52, 0), scale=(1, 1, 1.12), outline=ol * 0.6)
        obj(cid + "_driver", ellipsoid(r * 0.52, r * 0.12, r * 0.58), dark, g, (0, -r * 0.54, 0))
    half = [(x * 1.02, y + r * 0.35, z + r * 0.7), (x * 1.22, y * 0.55, (z + r + up) / 2), (x * 1.22, back * 0.35, up), (x * 0.7, back * 0.9, up)]
    obj(cid + "_phoneband", tube(half + [(0, back, up)] + [(-px, py, pz) for px, py, pz in reversed(half)], r * 0.2, 10), mid, spine, outline=ol * 0.8)


def build_worn_headphones(cid, o, head, rx, rz, r, crown, ol):
    """the same headphones worn: a cup over each ear (head half width rx, cup radius r), turned a little to the front so the outer face shows, and the band
    over the top of the head at height `crown` (the head's centre is 0)"""
    dark, mid, acc = cloth("#252a36"), cloth("#3b4356"), cloth(o["headphones"])
    for s in (-1, 1):
        g = empty(cid + "_earcup", head, (s * (rx + r * 0.2), 0, -0.05 * rz), (0, 0, s * (math.pi / 2 - 0.5)))  # -y is the outer side
        obj(cid + "_cushion", torus(r * 0.72, r * 0.26, axis="Y"), acc, g, (0, r * 0.12, 0), scale=(1, 1, 1.12), outline=ol * 0.7)
        obj(cid + "_cupshell", ellipsoid(r * 0.94, r * 0.52, r * 1.06), dark, g, (0, -r * 0.2, 0), outline=ol)
        obj(cid + "_cupring", torus(r * 0.56, r * 0.1, axis="Y"), acc, g, (0, -r * 0.6, 0), scale=(1, 1, 1.12), outline=ol * 0.4)
    side, low = rx + r * 0.34, 0.12 * rz  # the band leaves the cups here
    arc = [(side * math.cos(a), 0.0, low + (crown - low) * math.sin(a)) for a in (math.pi * k / 12 for k in range(13))]
    obj(cid + "_phoneband", tube(arc, r * 0.2, 10), mid, head, outline=ol * 0.8)


def build_character(cid, o, pos, facing, extra=False):
    if CHAR["design"] == "bean":
        return build_bean(cid, o, pos, facing, extra)
    j = {}
    b, fs = o["build"], o["face_scale"]
    h = o["height"]
    j["root"] = root = empty(cid, loc=pos, rot=(0, 0, math.radians(facing)))
    root.scale = (h, h, h)
    root["base_scale"] = h  # effects restore this after the engine hid the figure (scale 0)
    j["hips"] = hips = empty(cid + "_hips", root, (0, 0, HIP_H))
    j["spine"] = spine = empty(cid + "_spine", hips, (0, 0, 0.0))
    top, acc, bot = top_cloth(o), cloth(o["accent"]), cloth(o["bottom_color"])
    topn, botn = o["top"], o["bottom"]
    shirt = topn == "shirt"
    ln = TORSO + 0.02
    prof = [(0, -0.035), (0.15, -0.034), (0.167, 0.0), (0.165, ln * 0.45), (0.168, ln - 0.16),
            (0.155, ln - 0.06), (0.11, ln - 0.01), (0.06, ln + 0.015), (0, ln + 0.02)]
    obj(cid + "_body", lathe(prof, sy=0.74), cloth(o["undershirt"]) if shirt else top, spine, scale=(b, 1, 1), outline=0.007)
    if shirt:
        def girth(z):  # the body's radius at height z
            z = max(z, 0.0)
            (r0, a), (r1, c) = next(((p, q) for p, q in zip(prof[2:], prof[3:]) if z <= q[1]), (prof[-2], prof[-1]))
            return r0 + (r1 - r0) * (z - a) / (c - a)
        build_shirt(cid, o, spine, girth, 0.74, b, -0.06, ln - 0.03, 1.0, 0.007)
    if not shirt:
        obj(cid + "_hem", torus(0.166, 0.022, sides=8, axis="Z"), acc, spine, (0, 0, -0.01), scale=(b, 0.75, 1), outline=0.005)
    if topn == "coat":
        obj(cid + "_tail", lathe([(0, -0.42), (0.2, -0.41), (0.215, -0.37), (0.19, -0.15), (0.168, 0.02), (0.15, 0.1), (0, 0.105)], sy=0.74),
            top, hips, scale=(b, 1, 1), outline=0.007)
        for i in range(3):
            obj(cid + "_btn", ellipsoid(0.013, 0.008, 0.013, 12), acc, spine, (0.03, -0.126, 0.34 - i * 0.13))
    elif botn == "skirt":
        obj(cid + "_skirt", lathe([(0, -0.3), (0.245, -0.3), (0.25, -0.285), (0.2, -0.15), (0.165, -0.02), (0.155, 0.05), (0, 0.06)], sy=0.8),
            bot, hips, scale=(b, 1, 1), outline=0.007)
        obj(cid + "_skirthem", torus(0.249, 0.014, sides=8, axis="Z"), acc, hips, (0, 0, -0.29), scale=(b, 0.8, 1), outline=0.004)
    else:
        obj(cid + "_seat", lathe([(0, -0.13), (0.13, -0.125), (0.145, -0.08), (0.15, 0.02), (0, 0.03)], sy=0.74), bot, hips,
            scale=(b, 1, 1), outline=0.006)
    if topn == "hoodie":
        obj(cid + "_hood", torus(0.125, 0.048, axis="Z"), top, spine, (0, 0.05, TORSO - 0.03), (0.35, 0, 0), (b * 0.95, 0.9, 1), outline=0.006)
        for k in (-1, 1):
            obj(cid + "_str", capsule(0.12, 0.006), ink_flat("#f6f2ff"), spine, (k * 0.04, -0.125, TORSO - 0.08), (-0.1, 0, 0))
    else:
        obj(cid + "_collar", torus(0.125, 0.034, axis="Z"), cloth(o["undershirt"]) if shirt else top, spine, (0, 0.02, TORSO - 0.035), (0.15, 0, 0), (b * 0.95, 0.82, 1), outline=0.005)
    if topn == "jacket":
        obj(cid + "_zip", box(0.018, 0.01, TORSO * 0.85), acc, spine, (0, -0.124, 0.02))
    if o["scarf"]:
        sc = cloth(o["scarf"])
        obj(cid + "_scarf", torus(0.15, 0.05, axis="Z"), sc, spine, (0, 0.0, TORSO - 0.06), (0.1, 0, 0), (b, 0.8, 1), outline=0.006)
        obj(cid + "_scarftail", box(0.06, 0.03, 0.17, -0.085, bevel=0.012), sc, spine, (0.095 * b, -0.132, TORSO - 0.085), (0.12, 0.22, 0.0), outline=0.005)

    if o["headphones"] and o["headphones_on"] == "neck":
        build_headphones(cid, o, spine, 0.132 * b, -0.14, TORSO - 0.08, 0.056, 0.165, TORSO + 0.01, 0.006)

    j["head"] = head = empty(cid + "_head", spine, (0, 0, HEAD_Z))
    obj(cid + "_skull", ellipsoid(HEAD_R, HEAD_R, HEAD_R, 48), INK, head, outline=0.006)
    j["eyes"] = []
    for k in (-1, 1):
        p, r = on_head(k * 15.5, -1.0)
        j["eyes"].append(obj(cid + "_eye", ellipsoid(0.0062 * fs, 0.002, 0.0105 * fs, 16), FACE, head, p, r))
    p, r = on_head(0, -15.5)
    j["mouth"] = obj(cid + "_mouth", torus(0.0115 * fs, 0.0021 * fs, sides=6), FACE, head, p, r)
    j["brows"] = []  # (object, side) hidden (scale 0) until a face beat asks for them
    for k in (-1, 1):
        p, r = on_head(k * 15.5, 10.5)
        j["brows"].append((obj(cid + "_brow", capsule(0.02 * fs / 1.45, 0.0024 * fs / 1.45, hang=False), FACE, head, p, r), k))
    j["fs"] = fs
    if o["glasses"]:
        build_glasses(cid, head, fs)
    if o["headphones"] and o["headphones_on"] == "ears":
        build_worn_headphones(cid, o, head, HEAD_R, HEAD_R, 0.07, HEAD_R + 0.014, 0.006)
    build_hair(cid, o, head)
    if o["hat"] != "none":
        build_hat(cid, o, head)

    for side, sx in (("R", -1), ("L", 1)):
        sh = empty(f"{cid}_sh{side}", spine, (sx * 0.15 * b, 0, TORSO - 0.07))
        tee = topn in ("tee", "shirt")
        if tee:  # short sleeve over bare black arms (the shirt's is longer and looser)
            obj(cid + "_uarm", capsule(UARM, 0.04), INK, sh)
            obj(cid + "_sleeve", capsule(0.2, 0.056) if shirt else capsule(0.13, 0.049), top_cloth(o, sx) if shirt else top, sh, outline=0.006)
        else:
            obj(cid + "_uarm", capsule(UARM, 0.043), top, sh, outline=0.006)
        el = empty(f"{cid}_el{side}", sh, (0, 0, -UARM))
        if tee:
            obj(cid + "_farm", capsule(FARM - 0.03, 0.037), INK, el)
        else:
            obj(cid + "_farm", capsule(FARM - 0.03, 0.039), top, el, outline=0.006)
            obj(cid + "_cuff", torus(0.04, 0.012, sides=8, axis="Z"), acc, el, (0, 0, -FARM + 0.03), outline=0.004)
        obj(cid + "_hand", ellipsoid(0.034, 0.045, 0.05), INK, el, (0, -0.006, -FARM - 0.02), outline=0.004)
        obj(cid + "_thumb", capsule(0.035, 0.014), INK, el, (-sx * 0.022, -0.03, -FARM), (0.6, -sx * 0.5, 0), outline=0.003)
        th = empty(f"{cid}_th{side}", hips, (sx * 0.085, 0, -0.03))
        kn = empty(f"{cid}_kn{side}", th, (0, 0, -THIGH))
        if botn == "pants":
            obj(cid + "_thigh", capsule(THIGH, 0.048), bot, th, outline=0.006)
            obj(cid + "_shin", capsule(SHIN - 0.02, 0.044), bot, kn, outline=0.006)
        else:  # bare black legs; shorts add a short leg tube, the skirt covers the thigh tops
            obj(cid + "_thigh", capsule(THIGH, 0.043), INK, th)
            obj(cid + "_shin", capsule(SHIN - 0.02, 0.04), INK, kn)
            if botn == "shorts":
                obj(cid + "_shortleg", capsule(0.2, 0.062), bot, th, outline=0.006)
                obj(cid + "_shorthem", torus(0.062, 0.012, sides=8, axis="Z"), acc, th, (0, 0, -0.2), outline=0.004)
        obj(cid + "_shoe", box(0.1, 0.2, 0.075, bevel=0.03), cloth(o["shoes"]), kn, (0, -0.045, -SHIN - 0.03 - 0.0375), outline=0.005)
        obj(cid + "_sole", box(0.104, 0.205, 0.02, bevel=0.008), cloth("#e8e4dc"), kn, (0, -0.045, -SHIN - 0.075))
        j[side] = dict(sh=sh, el=el, th=th, kn=kn, base=Vector((sx * 0.15 * b, 0, TORSO - 0.07)), sx=sx)
        th.rotation_euler = (0.06 * -sx, -0.05 * -sx, 0)
        kn.rotation_euler = (0.04, 0, 0)
    j["d"] = CLASSIC
    return j


# ---------------------------------------------------------------- character design "bean" (style.character.design)
CHAR = dict(design="classic", face="round", extras_mute=0.5)  # scene["style"]["character"], filled in run()
# metres at height 1.0. Hand targets of the arm gestures are in limb-length units (bean_arm_pose), so the arms can be changed here alone.
BEAN = dict(head=(0.33, 0.305, 0.295), head_col="#fbe9d2", extra_head="#ddd2c3", hat_dark="#3d4a5c", head_shade=0.95, head_outline=0.012, outline=0.011,
            head_seat=0.88, neck=-0.04, hat_lift=0.1, torso_len=0.56, torso_r=0.225, torso_sy=0.84, below=0.12, sh_w=0.2, sh_drop=0.14, hip_w=0.105,
            uarm=0.30, farm=0.30, arm_r=0.07, thigh=0.27, shin=0.27, leg_r=0.085, ankle=0.07, hand=(0.062, 0.07, 0.076),
            foot=(0.17, 0.27, 0.11), hair_color="#5b3424", sit_hip=0.59, sit_drop=0.12,
            bob=(0.0, 0.0),  # walk: extra hip bob and drop (m) on top of the hips following the legs
            sole=0.0055,  # the shoe outline hangs this far below the ankle (tuned so the lowest shoe point stays within 1.5 cm of the ground over a walk)
            ots_edge=0.3,  # the most of the frame width the over-the-shoulder foreground head may cover (classic: None, no swing: its framing stays as it always was)
            cu_clear=True)  # a close-up swings round to the front until no neighbour's head is in frame (classic: never, its framing stays as it always was)
BEAN_FACE = dict(el=-0.18, sep=0.34, ew=0.17, eh=0.225, ot=0.022, pr=0.125, hl=0.03, brow=(0.12, 0.07, 0.065), mouth=(0.43, 0.20, 0.052, 0.16),
                 white="#ffffff", pupil="#17141a", stroke="#17141a", tongue="#e8735f", blush="#f3a79c", smile0=0.15,
                 face="round", bg=1.0, btg=1.0, bu=0.45, sg=1.0, tsh=0.0, shw=0.95, shy=0.2, lm=2.4, gk=1.25, xe=None, bpos=None)
# style.character.face: what each new face overrides in BEAN_FACE. bg, btg, bu: brow gain, tilt gain, travel; sg: mouth smile per unit of msm; tsh: the tongue follows the smile
# curve; shw, shy, lm: the shut-eye line's width, height and thickness; gk: glasses lens size; xe: an extra's eye (w, h); bpos: blush (x, y, w, h)
# gsx, gsy: the gaze shift as a share of the eye's width and height (soft: the pupil moves, dot and pill: the whole eye); lid0: soft's lid at rest, py0: its pupil's rest height (share of eh), lash: its lash thickness
FACE_STYLES = dict(
    dot=dict(face="dot", el=-0.10, sep=0.31, ew=0.088, eh=0.17, ot=0.02, hl=0.02, brow=(0.11, 0.06, 0.075), bg=1.6, btg=1.6, bu=1.0, gsx=0.7, gsy=0.3,
             mouth=(0.42, 0.30, 0.06, 0.22), smile0=0.75, sg=1.2, tsh=1.0, shw=1.45, shy=0.0, lm=2.4, gk=1.6, xe=(0.06, 0.1), bpos=(0.44, -0.2, 0.07, 0.035)),
    pill=dict(face="pill", el=-0.10, sep=0.38, ew=0.09, eh=0.165, ot=0.02, hl=0.02, brow=(0.12, 0.06, 0.07), bg=1.6, btg=1.6, bu=1.0, gsx=0.7, gsy=0.25,
              mouth=(0.42, 0.30, 0.06, 0.22), smile0=0.75, sg=1.2, tsh=1.0, shw=1.45, shy=0.0, lm=2.4, gk=1.5, xe=(0.06, 0.1), bpos=(0.5, -0.2, 0.07, 0.035)),
    soft=dict(face="soft", el=-0.11, sep=0.33, ew=0.145, eh=0.19, ot=0.02, pr=0.13, hl=0.02, brow=(0.12, 0.06, 0.06), bg=1.6, btg=1.6, bu=0.8, gsx=0.45, gsy=0.3,
              mouth=(0.42, 0.30, 0.06, 0.22), smile0=0.75, sg=1.2, tsh=1.0, shw=1.0, shy=0.2, lm=2.4, gk=1.25, xe=(0.055, 0.09), bpos=(0.5, -0.22, 0.08, 0.04),
              lid0=0.2, py0=-0.25, lash=0.03))
FACE_NEW = dict(gaze_x=0.0, gaze_y=0.0, brow_l=0.0, brow_r=0.0, tilt_l=0.0, tilt_r=0.0, lid=0.0, lid_l=0.0, lid_r=0.0,
                mouth_open=0.0, mouth_round=0.0, mouth_smile=0.0, mouth_skew=0.0, shut=0.0, shut_l=0.0, shut_r=0.0, happy=0.0)  # face beat keys only the bean face has, with their neutral values


def bean_design(P=BEAN):
    rx, ry, rz = P["head"]
    hip_h = P["ankle"] + P["sole"] + P["thigh"] * math.cos(0.06) + P["shin"] * math.cos(0.02)  # standing: the legs' rest angles (animate) put the soles on z = 0
    head_z = P["torso_len"] + P["neck"] + rz * P["head_seat"]  # hips -> head centre
    return SimpleNamespace(name="bean", hip_h=hip_h, head_z=head_z, head_rx=rx, head_rz=rz, uarm=P["uarm"], reach=P["farm"], sit_hip=P["sit_hip"],
                           ka=(P["uarm"] + P["farm"]) / 0.59, thigh=P["thigh"], shin=P["shin"], ankle=P["ankle"], sole=P["sole"], kd=rz / HEAD_R, lk=(THIGH + SHIN) / (P["thigh"] + P["shin"]), bob=P["bob"],
                           top=hip_h + head_z + rz, T=P["torso_len"], chest=P["torso_r"] * P["torso_sy"], sh_drop=P["sh_drop"], sit_drop=P["sit_drop"],
                           ots_edge=P["ots_edge"], cu_clear=P["cu_clear"])


def luma(h):
    """0..1 lightness of a #rrggbb"""
    h = h.lstrip("#")
    return sum(w * int(h[i:i + 2], 16) for w, i in ((0.3, 0), (0.59, 2), (0.11, 4))) / 255


def mute(h, k):
    """crowd extras: pull a colour toward a mid grey of its own lightness by k (0 = unchanged)"""
    h = h.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    y = 0.3 * r + 0.59 * g + 0.11 * b
    y += (160 - y) * 0.3
    return "#%02x%02x%02x" % tuple(round(c + (y - c) * k) for c in (r, g, b))


def skin(h, shade_=0.95):
    """light toon for heads and hands. The outline hull shadows what it wraps, so the shadow band is what shows: keep it near 1"""
    return cached("skin", h, lambda: toon("skin" + h, hexc(h), bands=(shade_, 1.0), cut=0.55))


# face: strips laid on the head ellipsoid, each of fixed topology so every feature is one mesh with shape keys
def face_point(R3, el0):
    """-> hp(u, v, layer): head-space point at azimuth u and elevation v (radians) above the eye line el0, pushed `layer` steps off the surface"""
    rx, ry, rz = R3
    eps = 0.004 * rz

    def hp(u, v, layer):
        el = el0 + v
        d = Vector((math.sin(u) * math.cos(el), -math.cos(u) * math.cos(el), math.sin(el)))
        return d * (1 / math.sqrt((d.x / rx) ** 2 + (d.y / ry) ** 2 + (d.z / rz) ** 2) + layer * eps)
    return hp


N_STROKE = 20


def cosx(w, n=N_STROKE):
    return [-w * math.cos(math.pi * i / n) for i in range(n + 1)]


def ellipse(cx, cy, w, h, p=2.0, n=N_STROKE):
    w = max(w, 1e-6)  # a collapsed shape key keeps its topology
    f = lambda x: h * max(0.0, 1 - abs(x / w) ** p) ** (1 / p)
    xs = cosx(w, n)
    return [(cx + x, cy + f(x)) for x in xs], [(cx + x, cy - f(x)) for x in xs]


def stroke(cx, cy, w, th, f, up=0.0, dn=0.0):
    """ribbon along y = f(t), t in -1..1 (x = w t), thickness th, rounded ends; up/dn bulge it open (mouths)"""
    top, bot = [], []
    for i in range(N_STROKE + 1):
        t = -math.cos(math.pi * i / N_STROKE)
        e, a = th / 2 * math.sqrt(max(0.0, 1 - t ** 6)), math.sqrt(max(0.0, 1 - t * t))
        top.append((cx + w * t, cy + f(t) + e + up * a))
        bot.append((cx + w * t, cy + f(t) - e - dn * a))
    return top, bot


def eye_shapes(cx, k, ew, eh, lid, lb, slant, ot, px, py, pr):
    """-> (outline, white, pupil) strips of one eye: an ellipse cut by an upper lid line (lid, slant) and a lower lid (lb); the pupil is a disc
    at (px, py) clipped to that opening"""
    def opening(x, grow=0.0):
        a = (eh + grow) * math.sqrt(max(0.0, 1 - (x / (ew + grow)) ** 2))
        t = max(-a, min(a, eh * (1 - 2 * lid) + slant * k * x + grow))
        b = min(a, max(-a, -eh * (1 - 2 * lb) + 0.5 * lb * eh * (1 - (x / ew) ** 2) - grow))
        return (t, b) if t > b else ((t + b) / 2,) * 2

    def pup(x):
        a = math.sqrt(max(0.0, pr * pr - (x - px) ** 2))
        t, b = opening(x) if abs(x) < ew else (0.0, 0.0)
        t2, b2 = min(py + a, t), max(py - a, b)
        return (t2, b2) if t2 > b2 else (min(max(py, b), t),) * 2

    def strip(xs, f):
        tb = [f(x) for x in xs]
        return [(cx + x, v[0]) for x, v in zip(xs, tb)], [(cx + x, v[1]) for x, v in zip(xs, tb)]
    return strip(cosx(ew + ot), lambda x: opening(x, ot)), strip(cosx(ew), opening), strip([px + x for x in cosx(pr)], pup)


def face_strip(name, parent, mat, hp, layer, gen, keys, fk, ny=6):
    """a filled strip between the upper and lower curve of gen(**params) -> (top, bottom), laid on the head. keys: {channel: (params, unit)} adds
    a shape key per channel, the strip at those params; its value is (channel value) / unit, so channels are in the units of the params.
    {channel: [(params, level), ...]} (levels rising) adds a chain of keys, each relative to the one before: the strip passes exactly through the
    shapes at those levels and is linear between them (a lid is not linear in its closing).
    fk[channel] collects (key block, 1 / unit, lo, hi) for fkey(): value = (clamp(c, lo, hi) - lo) / (hi - lo), or c / unit when lo is None."""
    pts = lambda **p: [hp(a[0] + (c[0] - a[0]) * i / ny, a[1] + (c[1] - a[1]) * i / ny, layer) for a, c in zip(*gen(**p)) for i in range(ny + 1)]
    base = pts()

    def b(bm):
        vs = [bm.verts.new(p) for p in base]
        for c in range(len(vs) // (ny + 1) - 1):
            for i in range(ny):
                bm.faces.new((vs[c * (ny + 1) + i], vs[c * (ny + 1) + i + 1], vs[(c + 1) * (ny + 1) + i + 1], vs[(c + 1) * (ny + 1) + i]))
    ob = obj(name, b, mat, parent)
    if keys:
        ob.shape_key_add(name="Basis")
        for ch, spec in keys.items():
            chain = isinstance(spec, list)
            prev, lo = ob.data.shape_keys.key_blocks[0], 0.0
            for params, unit in (spec if chain else [spec]):
                kb = ob.shape_key_add(name=f"{ch}{unit}", from_mix=False)
                kb.slider_min, kb.slider_max = -3.0, 3.0
                for v, p in zip(kb.data, pts(**params)):
                    v.co = p
                if chain:
                    kb.relative_key = prev
                    fk.setdefault(ch, []).append((kb, 1.0 / (unit - lo), lo, unit))
                    prev, lo = kb, unit
                else:
                    fk.setdefault(ch, []).append((kb, 1.0 / unit, None, None))
    return ob


def blob(cx, k, w, h, pill, lid=0.0, lb=0.0, slant=0.0, tilt=0.0, dx=0.0, dy=0.0, hs=0.0):
    """a solid eye of the dot (an upright oval) or pill (flat sides, round caps) face: half-width w, half-height h, cut by an upper lid line
    (lid, slant) and a lower lid (lb) like eye_shapes, sheared by tilt (+ lowers the inner end), shifted by (dx, dy), squashed flat by hs"""
    fl, tb = (h - w if pill else 0.0), []
    xs = cosx(w)
    for x in xs:
        a = fl + (h - fl) * math.sqrt(max(0.0, 1 - (x / w) ** 2))
        t, b = max(-a, min(a, h * (1 - 2 * lid) + slant * k * x)), min(a, max(-a, -h * (1 - 2 * lb)))
        t, b = (t, b) if t > b else ((t + b) / 2,) * 2
        sh = tilt * k * x + dy
        tb.append(((t + sh) * (1 - hs), (b + sh) * (1 - hs)))
    return [(cx + dx + x, v[0]) for x, v in zip(xs, tb)], [(cx + dx + x, v[1]) for x, v in zip(xs, tb)]


def new_eye(cid, skull, hp, F, fk, k, cx, s_, L0):
    """one eye (the strips and their channels, as the round face has them) of the dot, pill and soft faces. dot, pill: a solid ink shape with a glint; gaze
    shifts the whole eye, `bt` (the brow tilt) tilts it. soft: a white eye with its upper lid covering the top fifth at rest, a big pupil on the lower lid
    and one thick lash line; a wide eye (`sz`) lifts the lid"""
    ink, white = ink_flat(F.pupil), ink_flat("#ffffff")
    gsx, gsy = F.gsx * F.ew, F.gsy * F.eh
    sz = {"sz" + s_: (dict(s=1.4), 0.4)}
    if F.face != "soft":
        def gen(lid=0.0, lb=0.0, slant=0.0, tilt=0.0, gx=0.0, gy=0.0, s=1.0, hs=0.0):
            return blob(cx, k, F.ew * (1 + (s - 1) * 0.3), F.eh * (1 + (s - 1) * 1.1), F.face == "pill", lid, lb, slant, tilt, gx * gsx, gy * gsy, hs)
        face_strip(f"{cid}_eye", skull, ink, hp, L0 + 1, gen,
                   {"lid" + s_: [(dict(lid=l), l) for l in (0.25, 0.5, 0.75, 1.0)], "lb" + s_: [(dict(lb=l), l) for l in (0.5, 1.0)], "sl" + s_: (dict(slant=1.0), 1.0),
                    "sh" + s_: (dict(hs=1.0), 1.0), "bt" + s_: (dict(tilt=0.9), 0.5), "gx": (dict(gx=1.0), 1.0), "gy": (dict(gy=1.0), 1.0), **sz}, fk)

        def hl(lid=0.0, gx=0.0, gy=0.0, hs=0.0):  # the glint goes out when the lid covers it
            r = F.hl * max(0.0, 1 - lid / 0.35)
            return tuple([(x, y * (1 - hs)) for x, y in side] for side in ellipse(cx + gx * gsx + 0.34 * F.ew, gy * gsy + 0.4 * F.eh, r, r))
    else:
        def gen(which, lid=0.0, lb=0.0, slant=0.0, gx=0.0, gy=0.0, s=1.0, wide=0.0, hs=0.0):
            ew, eh = F.ew * s, F.eh * s
            lid = F.lid0 * (1 - wide) + (1 - F.lid0) * lid
            o_, w_, p_ = eye_shapes(cx, k, ew, eh, lid, lb, slant, 0.0, gx * gsx, F.py0 * eh + gy * gsy, F.pr)
            res = (w_, p_, ([(x, y + F.lash) for x, y in w_[0]], [(x, y - F.lash * 0.3) for x, y in w_[0]]))[which]
            return tuple([(x, y * (1 - hs)) for x, y in side] for side in res)
        keys = {"lid" + s_: [(dict(lid=l), l) for l in (0.25, 0.5, 0.75, 1.0)], "lb" + s_: [(dict(lb=l), l) for l in (0.5, 1.0)], "sl" + s_: (dict(slant=1.0), 1.0),
                "sh" + s_: (dict(hs=1.0), 1.0), "sz" + s_: (dict(s=1.2, wide=1.0), 0.4)}
        for which, nm, mat, layer, extra in ((0, "eyew", white, L0 + 1, {}), (1, "pupil", ink, L0 + 2, dict(gx=(dict(gx=1.0), 1.0), gy=(dict(gy=1.0), 1.0))), (2, "lash", ink, L0 + 3, {})):
            face_strip(f"{cid}_{nm}", skull, mat, hp, layer, lambda which=which, **p: gen(which, **p), {**keys, **extra}, fk)

        def hl(lid=0.0, gx=0.0, gy=0.0, hs=0.0):
            r, py = F.hl * max(0.0, 1 - lid / 0.35), F.py0 * F.eh + gy * gsy
            return tuple([(x, y * (1 - hs)) for x, y in side] for side in ellipse(cx + gx * gsx + 0.3 * F.pr, py + 0.35 * F.pr, r, r))
    face_strip(f"{cid}_hl", skull, white, hp, L0 + 4, hl,
               {"hl" + s_: (dict(lid=0.35), 0.35), "gx": (dict(gx=1.0), 1.0), "gy": (dict(gy=1.0), 1.0), "sh" + s_: (dict(hs=1.0), 1.0)}, fk)


def build_bean_face(cid, skull, R3, F, fk, extra):
    """eyes, brows, mouth (and blush) on the head. Channels (fk): per side S in R, L: lidS, lbS, slS (upper lid slant), szS (eye size), brS, btS
    (brow raise, tilt), hlS; shared: gx, gy (pupils), msm, msk, mop, mrd, mto (mouth smile, skew, open, round, tongue); extras: blink, msm."""
    F = SimpleNamespace(**F)
    hp = face_point(R3, F.el)
    ink, L0 = ink_flat(F.stroke), 1
    S = lambda k: "R" if k < 0 else "L"
    if not extra:
        for k in (-1, 1):
            bx, by_, bw, bh = F.bpos or (F.sep + F.ew * 0.75, -F.eh * 1.2, F.ew * 0.55, F.eh * 0.24)
            face_strip(f"{cid}_blush", skull, ink_flat(F.blush), hp, L0, lambda k=k: ellipse(k * bx, by_, bw, bh), {}, fk)
    for k in (-1, 1):
        cx, s_ = k * F.sep, S(k)
        if extra:  # a dot that closes to a slit in a blink
            face_strip(f"{cid}_eye", skull, ink_flat(F.pupil), hp, L0 + 1, lambda h=1.0, cx=cx: ellipse(cx, 0, (F.xe or (F.ew * 0.4, 0))[0], (F.xe[1] if F.xe else F.eh * 0.45) * h),
                       {"blink": (dict(h=0.12), 1.0)}, fk)
            continue
        if F.face != "round":
            new_eye(cid, skull, hp, F, fk, k, cx, s_, L0)
        else:
            base = eye_shapes(cx, k, F.ew, F.eh, 0, 0, 0, F.ot, 0, 0, F.pr)
            for which, nm, mat, layer in ((0, "eyeo", ink, L0), (1, "eyew", ink_flat(F.white), L0 + 1), (2, "pupil", ink_flat(F.pupil), L0 + 2)):
                def gen(lid=0.0, lb=0.0, slant=0.0, gx=0.0, gy=0.0, s=1.0, hs=0.0, which=which, cx=cx, k=k):
                    ew, eh = F.ew * s, F.eh * s
                    o_, w_, p_ = eye_shapes(cx, k, ew, eh, lid, lb, slant, F.ot, gx * (ew - F.pr), gy * (eh - F.pr), F.pr)
                    if which == 0:  # the outline keeps its thickness around the white: its y follows the white's change, its x the eye size
                        res = tuple([(cx + (a[0] - cx) * s, a[1] + (c[1] - b[1])) for a, b, c in zip(base[0][i], base[1][i], w_[i])] for i in (0, 1))
                    else:
                        res = (o_, w_, p_)[which]
                    return tuple([(x, y * (1 - hs)) for x, y in side] for side in res)  # hs 1: flat, no area (the eye is shut: the line `eyec` shows instead)
                keys = {"lid" + s_: [(dict(lid=l), l) for l in (0.25, 0.5, 0.75, 1.0)], "lb" + s_: [(dict(lb=l), l) for l in (0.5, 1.0)],
                        "sl" + s_: (dict(slant=1.0), 1.0), "sz" + s_: (dict(s=1.4), 0.4), "sh" + s_: (dict(hs=1.0), 1.0)}
                if which == 2:
                    keys.update(gx=(dict(gx=1.0), 1.0), gy=(dict(gy=1.0), 1.0))
                face_strip(f"{cid}_{nm}", skull, mat, hp, layer, gen, keys, fk)

            def hl(lid=0.0, gx=0.0, gy=0.0, hs=0.0, cx=cx):  # the catch light goes out when the lid covers it
                px, py, r = gx * (F.ew - F.pr), gy * (F.eh - F.pr), F.hl * max(0.0, 1 - lid / 0.35)
                return tuple([(x, y * (1 - hs)) for x, y in side] for side in ellipse(cx + px - F.pr * 0.36, py + F.pr * 0.36, r, r))
            face_strip(f"{cid}_hl", skull, ink_flat("#ffffff"), hp, L0 + 3, hl,
                       {"hl" + s_: (dict(lid=0.35), 0.35), "gx": (dict(gx=1.0), 1.0), "gy": (dict(gy=1.0), 1.0), "sh" + s_: (dict(hs=1.0), 1.0)}, fk)

        def shut(th=0.0, arc=0.0, cx=cx):  # a shut eye: one clean line, sagging (relaxed, a blink) or arched (-> `happy`)
            return stroke(cx, -F.eh * F.shy, F.ew * F.shw, th * F.ot * F.lm, lambda t: arc * F.eh * 0.55 * (1 - t * t))
        face_strip(f"{cid}_eyec", skull, ink, hp, L0 + 3, shut, {"sh" + s_: (dict(th=1.0), 1.0), "ar" + s_: (dict(arc=1.0), 1.0)}, fk)
        bl, bt, by = F.brow

        def brow(up=0.0, tilt=0.0, arch=0.0, cx=cx, k=k):
            return stroke(cx + k * bl * 0.08, F.eh + by + up * F.eh * F.bu, bl, bt, lambda t: tilt * bl * k * t + arch * bl * (1 - t * t))
        face_strip(f"{cid}_brow", skull, ink, hp, L0 + 4, brow, {"br" + s_: (dict(up=F.bg, arch=0.35 * F.bg), 1.0), "bt" + s_: (dict(tilt=0.5 * F.btg), 0.5)}, fk)
    md, mw, mt, mh = F.mouth

    def mouth(w=1.0, smile=F.smile0, open=0.0, up=0.0, skew=0.0):
        W, dep = mw * w * (0.45 if extra else 1.0), open * mh
        return stroke(skew * W * 0.2, -md, W, mt, lambda t: W * (0.5 * smile * (t * t - 0.4) + 0.3 * skew * t), up=dep * up, dn=dep)
    keys = {"msm": (dict(smile=F.smile0 + F.sg), 1.0)}
    if not extra:
        keys.update(msk=(dict(skew=1.0), 1.0), mop=(dict(open=1.0, up=0.2), 1.0), mrd=(dict(w=0.42, open=0.85, up=1.0), 1.0))
    face_strip(f"{cid}_mouth", skull, ink, hp, L0 + 1, mouth, keys, fk, 8)
    if not extra:
        def tongue(open=0.0, smile=F.smile0):  # the smile curve drops the middle of the mouth
            dep = open * mh
            return ellipse(0, -md - dep * 0.68 - F.tsh * mw * 0.2 * smile, mw * 0.5, dep * 0.27)
        face_strip(f"{cid}_tongue", skull, ink_flat(F.tongue), hp, L0 + 2, tongue,
                   {"mto": (dict(open=1.0), 1.0), **({"msm": (dict(smile=F.smile0 + F.sg), 1.0)} if F.tsh else {})}, fk)


def blend(h1, h2, k):
    """h1 mixed toward h2 by k, as #rrggbb"""
    a, c = ([int(h.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)] for h in (h1, h2))
    return "#%02x%02x%02x" % tuple(round(p + (q - p) * k) for p, q in zip(a, c))


def build_beard(cid, skull, R3, F, mat, extra):
    """a short beard and moustache: patches on the head under the mouth's layer, from the sideburns along the jaw to under the chin, leaving skin round the mouth"""
    hp = face_point(R3, F.el)
    md, mw = F.mouth[0], F.mouth[1] * (0.45 if extra else 1.0)
    lip = max(mw, 0.2)  # half width of the bare skin round the mouth
    side = 1.75  # where the sideburns end, just past the head's outline from the front

    def edge(u):  # the beard's upper edge at azimuth u
        a = abs(u)
        if a < lip + 0.1:  # under the lower lip
            return -md - 0.15 + 0.15 * (a / (lip + 0.1)) ** 4
        t = min(1.0, (a - lip - 0.1) / (side - lip - 0.1))
        return -md + (md + 0.42) * t ** 2.4

    def jaw(**_):
        us = [side * (i / 30 - 1) for i in range(61)]
        return [(u, edge(u)) for u in us], [(u, -1.2 + 0.4 * max(0.0, abs(u) / side - 0.8) / 0.2) for u in us]
    face_strip(f"{cid}_beard", skull, mat, hp, 0.45, jaw, {}, {}, 16)

    def tache(**_):
        w = lip + 0.15
        thick = lambda t: 0.034 * (1 - 0.75 * abs(t) ** 4)
        ts = [i / 12 - 1 for i in range(25)]
        mid = lambda t: -md + 0.115 - 0.115 * abs(t) ** 2.5
        return [(w * t, mid(t) + thick(t) - 0.012 * math.exp(-(t / 0.12) ** 2)) for t in ts], [(w * t, mid(t) - thick(t)) for t in ts]
    face_strip(f"{cid}_tache", skull, mat, hp, 0.5, tache, {}, {}, 4)


def build_strap(cid, skull, R3, F, mat, extra):
    """a chin-strap beard: a thin line along the jaw from sideburn to sideburn, no moustache. Laid out as seen from the front: t turns round the face from the chin
    (0) up each side, a is the angle away from the face's middle (pi / 2 = the head's outline; the strap runs on past it, under the jaw)"""
    hp, nt, na = face_point(R3, 0.0), 56, 10

    def b(bm):
        rows = []
        for i in range(nt + 1):
            t = 1.85 * (2 * i / nt - 1)
            a0 = 0.76 + 0.32 * min(1.0, abs(t) / 1.5) ** 1.3  # deeper at the chin, where the head curves away under it
            row = []
            for k in range(na + 1):
                a = a0 + (1.95 - a0) * k / na
                x, y, z = math.sin(a) * math.sin(t), math.cos(a), -math.sin(a) * math.cos(t)
                row.append(bm.verts.new(hp(math.atan2(x, y), math.asin(z), 1.2)))
            rows.append(row)
        for p, q in zip(rows, rows[1:]):
            for k in range(na):
                bm.faces.new((p[k], p[k + 1], q[k + 1], q[k]))
    obj(cid + "_beard", b, mat, skull)


def build_bean(cid, o, pos, facing, extra=False):
    """the bean design: capsule torso in the outfit colour, big ellipsoid head with a shape-keyed face, short sturdy limbs, light mitten hands.
    Same joints as the classic character (plus the ankles `ft` and the neck pivot `head`), so animate() drives both."""
    P = SimpleNamespace(**BEAN)
    o = dict(o)
    mm = CHAR["extras_mute"] if extra else 0.0
    if o["hat_color"] == DEFAULT_LOOK["hat_color"]:  # no hat colour chosen: one that contrasts with the skin (light skin: dark slate, dark skin: the cream default)
        o["hat_color"] = P.hat_dark if luma(o["skin_color"] or P.head_col) > 0.45 else o["hat_color"]
    if mm:
        for k in COLOR_KEYS:
            if o[k]:
                o[k] = mute(o[k], mm)
    hair_col = o["hair_color"] or P.hair_color
    if mm and o["pattern"] != "none":
        o["pattern_colors"] = [mute(c, mm) for c in o["pattern_colors"] or SPLASH_COLORS]
    if mm:
        hair_col = mute(hair_col, mm * 0.7)
    b, h, ol = o["build"], o["height"], P.outline
    d = bean_design()
    j = {}
    j["root"] = root = empty(cid, loc=pos, rot=(0, 0, math.radians(facing)))
    root.scale = (h, h, h)
    root["base_scale"] = h
    root["char_top"] = d.top + 0.2  # effects size themselves from this (metres at height 1.0; the classic figure uses 1.95)
    j["hips"] = hips = empty(cid + "_hips", root, (0, 0, d.hip_h))
    j["spine"] = spine = empty(cid + "_spine", hips)
    top, acc, bot = top_cloth(o), cloth(o["accent"]), cloth(o["bottom_color"])
    topn, botn = o["top"], o["bottom"]
    shirt = topn == "shirt"
    T, tr, sy = P.torso_len, P.torso_r, P.torso_sy
    kr = tr / 0.167  # the classic outfit pieces, rescaled to this torso
    z0, z1 = -P.below, T + 0.03
    obj(cid + "_body", capsule(z1 - z0 - 2 * tr, tr, hang=False), cloth(o["undershirt"]) if shirt else top, spine, (0, 0, (z0 + z1) / 2), scale=(b, sy, 1), outline=ol)
    zb = z0 + tr  # where the capsule's bottom cap starts: the belt sits there, the cap below it is the trousers
    cap = [(0.0, z0)] + [(tr * 1.004 * math.cos(math.radians(a)), zb + tr * 1.004 * math.sin(math.radians(a))) for a in range(-80, 1, 10)]
    obj(cid + "_seat", lathe(cap, n=1), bot, spine, scale=(b, sy, 1))
    if shirt:
        build_shirt(cid, o, spine, lambda z: math.sqrt(max(1e-6, tr * tr - max(0.0, z - (z1 - tr)) ** 2)), sy, b, zb - 0.06, T - 0.015, kr, ol)
    else:
        obj(cid + "_hem", torus(tr * 0.995, 0.022, sides=8, axis="Z"), acc, spine, (0, 0, zb), scale=(b, sy + 0.01, 1), outline=0.004)
    if topn == "coat":
        obj(cid + "_tail", lathe([(0, -0.42 * 0.62), (0.2 * kr, -0.41 * 0.62), (0.215 * kr, -0.37 * 0.62), (0.19 * kr, -0.15 * 0.62), (0.168 * kr, 0.02), (0.15 * kr, 0.1), (0, 0.105)], sy=sy),
            top, hips, scale=(b, 1, 1), outline=ol)
        for i in range(3):
            obj(cid + "_btn", ellipsoid(0.018, 0.011, 0.018, 12), acc, spine, (0.045, -tr * sy - 0.004, 0.44 - i * 0.15))
    elif botn == "skirt":
        sk = [(0, -0.3), (0.245, -0.3), (0.25, -0.285), (0.2, -0.15), (0.165, -0.02), (0.155, 0.05), (0, 0.06)]
        obj(cid + "_skirt", lathe([(r * kr, z * 0.7) for r, z in sk], sy=sy), bot, hips, scale=(b, 1, 1), outline=ol)
        obj(cid + "_skirthem", torus(0.249 * kr, 0.018, sides=8, axis="Z"), acc, hips, (0, 0, -0.29 * 0.7), scale=(b, sy, 1), outline=ol * 0.7)
    if topn == "hoodie":
        obj(cid + "_hood", torus(0.125 * kr, 0.048 * kr, axis="Z"), top, spine, (0, 0.05 * kr, T - 0.03), (0.35, 0, 0), (b * 0.95, 0.9, 1), outline=ol * 0.8)
        for k in (-1, 1):
            obj(cid + "_str", capsule(0.14, 0.008), ink_flat("#f6f2ff"), spine, (k * 0.05, -tr * sy - 0.002, T - 0.12), (-0.1, 0, 0))
    else:
        obj(cid + "_collar", torus(0.125 * kr, 0.04 * kr, axis="Z"), cloth(o["undershirt"]) if shirt else top, spine, (0, 0.02, T - 0.035), (0.15, 0, 0), (b * 0.95, 0.82, 1), outline=ol * 0.8)
    if topn == "jacket":
        obj(cid + "_zip", box(0.024, 0.01, T * 0.8), acc, spine, (0, -tr * sy - 0.002, 0.04))
    if o["scarf"]:
        sc, ns = cloth(o["scarf"]), max(tr * 0.75, 0.085)
        obj(cid + "_scarf", torus(ns, ns * 0.42, axis="Z"), sc, spine, (0, 0.0, T - 0.02), (0.1, 0, 0), (b, 0.85, 1), outline=ol)
        obj(cid + "_scarftail", box(0.07, 0.035, 0.2, -0.2, bevel=0.012), sc, spine, (ns * 0.6, -ns * 0.95, T - 0.02), (0.12, 0.22, 0.0), outline=ol * 0.8)

    if o["headphones"] and o["headphones_on"] == "neck":
        build_headphones(cid, o, spine, 0.19 * b, -tr * sy - 0.015, T - 0.13, 0.08, 0.2, T - 0.03, ol * 0.8)

    rx, ry, rz = P.head
    j["head"] = neck = empty(cid + "_head", spine, (0, 0, T + P.neck))  # the head pivots at the neck
    sk = empty(cid + "_skull", neck, (0, 0, rz * P.head_seat))
    head_col = o["skin_color"] or (P.extra_head if mm else P.head_col)
    obj(cid + "_headball", ellipsoid(rx, ry, rz, 48), skin(head_col, P.head_shade), sk, outline=P.head_outline)
    fk = j["fk"] = {}
    j["fl"] = {}
    q = o["face_scale"] / DEFAULT_LOOK["face_scale"]  # face_scale resizes the features (1.0 at its default)
    B = dict(BEAN_FACE, **FACE_STYLES.get(CHAR.get("face"), {}))  # style.character.face
    F = dict(B, ew=B["ew"] * q, eh=B["eh"] * q, pr=B["pr"] * q, hl=B["hl"] * q,
             brow=tuple(v * q for v in B["brow"]), mouth=tuple(v * q for v in B["mouth"]))
    build_bean_face(cid, sk, P.head, F, fk, extra)
    if o["beard"] != "none":
        (build_strap if o["beard"] == "strap" else build_beard)(cid, sk, P.head, SimpleNamespace(**F), skin(blend(hair_col, head_col, 0.3), P.head_shade), extra)
    if o["headphones"] and o["headphones_on"] == "ears":
        build_worn_headphones(cid, o, sk, rx, rz, 0.105, rz * (1.05 + P.hat_lift) + 0.02, ol * 0.8)
    if o["glasses"]:
        g = SimpleNamespace(**F)
        r, hp = max(g.ew, g.eh) * g.gk * rx, face_point(P.head, g.el)
        for k in (-1, 1):
            p = hp(k * g.sep, 0, 9)
            obj(cid + "_lens", torus(r, 0.02 * rx, seg=28, sides=6), INK, sk, p, p.normalized().to_track_quat("-Y", "Z").to_euler())
        obj(cid + "_bridge", box(max(0.01, 2 * (g.sep * rx - r)), 0.012 * rx, 0.03 * rx), INK, sk, hp(0, 0, 9) - Vector((0, 0, 0.015 * rx)))
    # the classic hats and hair are modelled for HEAD_R: scale them onto this head, a little higher (room for the brows)
    anchor = empty(cid + "_hat", sk, (0, 0, P.hat_lift * rz))
    anchor.scale = (rx / HEAD_R, ry / HEAD_R, rz / HEAD_R)
    if o["hair"] != "none":  # a coloured cap tilted back, plus the classic bun / ponytail shapes
        hm = cloth(hair_col)
        obj(cid + "_hair", lathe(dome_profile(HEAD_R * 1.045, HEAD_R * 0.2, 1.0, 12), n=1), hm, anchor, rot=(-0.52, 0, 0), outline=0.007)
        if o["hair"] == "spiky":
            if o["hat"] in ("none", "headband"):  # a hat covers the tufts
                obj(cid + "_spikes", spikes(SPIKY), hm, anchor, outline=0.007)
        elif o["hair"] == "bun":
            obj(cid + "_bun", ellipsoid(0.085, 0.085, 0.085, 32), hm, anchor, (0, 0.11, 0.205), outline=0.007)
        else:
            obj(cid + "_tail", lathe([(0, -0.32), (0.02, -0.29), (0.045, -0.2), (0.05, -0.1), (0.035, -0.02), (0, 0.01)]), hm, anchor,
                (0, 0.215, 0.04), (0.45, 0, 0), outline=0.007)
    if o["hat"] != "none":
        build_hat(cid, o, anchor)
        if o["hat"] == "beanie":  # a light head shows the dome's hull rim under the cuff: lower the cuff over it
            bpy.data.objects[cid + "_cuff"].location.z -= 0.012

    hand_col = head_col  # hands follow the head
    hmat, hx, hy, hz = skin(hand_col), *P.hand
    kh = hz / 0.05
    tee = topn in ("tee", "shirt")
    for side, sx in (("R", -1), ("L", 1)):
        base = Vector((sx * P.sh_w * b, 0, T - P.sh_drop))
        sh = empty(f"{cid}_sh{side}", spine, base)
        if tee:  # short sleeve over bare arms
            obj(cid + "_uarm", capsule(P.uarm, P.arm_r), hmat, sh, outline=ol)
            obj(cid + "_sleeve", capsule(0.19, P.arm_r + 0.018) if shirt else capsule(0.13, P.arm_r + 0.012), top_cloth(o, sx) if shirt else top, sh, outline=ol)
        else:
            obj(cid + "_uarm", capsule(P.uarm, P.arm_r), top, sh, outline=ol)
        el = empty(f"{cid}_el{side}", sh, (0, 0, -P.uarm))
        obj(cid + "_farm", capsule(P.farm - hz * 0.6, P.arm_r * 0.94), hmat if tee else top, el, outline=ol)
        if not tee:
            obj(cid + "_cuff", torus(P.arm_r * 0.95, 0.014, sides=8, axis="Z"), acc, el, (0, 0, -P.farm + hz * 0.6 + 0.03), outline=ol * 0.4)
        obj(cid + "_hand", ellipsoid(hx, hy, hz), hmat, el, (0, -0.006, -P.farm), outline=ol * 0.8)
        obj(cid + "_thumb", capsule(0.035 * kh, 0.016 * kh), hmat, el, (-sx * hx * 0.65, -hy * 0.67, -P.farm + 0.02 * kh), (0.6, -sx * 0.5, 0), outline=ol * 0.6)
        th = empty(f"{cid}_th{side}", hips, (sx * P.hip_w, 0, 0))
        kn = empty(f"{cid}_kn{side}", th, (0, 0, -P.thigh))
        bare = botn != "pants"  # shorts and skirt: skin legs (shorts add a short leg tube)
        lm = hmat if bare else bot
        obj(cid + "_thigh", capsule(P.thigh, P.leg_r), lm, th, outline=ol)
        obj(cid + "_shin", capsule(P.shin - max(0.0, P.leg_r - P.ankle + 0.005), P.leg_r * 0.94), lm, kn, outline=ol)
        if botn == "shorts":
            obj(cid + "_shortleg", capsule(0.14, P.leg_r + 0.014), bot, th, outline=ol)
            obj(cid + "_shorthem", torus(P.leg_r + 0.014, 0.014, sides=8, axis="Z"), acc, th, (0, 0, -0.14), outline=ol * 0.4)
        ft = empty(f"{cid}_ft{side}", kn, (0, 0, -P.shin))
        fw, fl, fh = P.foot
        obj(cid + "_shoe", ellipsoid(fw / 2, fl / 2, fh / 2), cloth(o["shoes"]), ft, (0, -fl * 0.22, -P.ankle + fh / 2), outline=ol * 0.8)
        j[side] = dict(sh=sh, el=el, th=th, kn=kn, ft=ft, base=base, sx=sx)
        th.rotation_euler = (0.06 * -sx, -0.05 * -sx, 0)
        kn.rotation_euler = (0.04, 0, 0)
        ft.rotation_euler = (-(0.06 * -sx + 0.04), 0, 0)  # the sole stays level
    j["skull"] = sk  # the head centre (j["head"] pivots at the neck)
    j["eyes"], j["mouth"], j["brows"], j["fs"], j["bean"], j["d"] = [], None, [], o["face_scale"], True, d
    return j


# ---------------------------------------------------------------- world
PALETTE = dict(lawn="#8cc068", walk="#e8dcc4", curb="#d6d1c7", road="#7d8796", road_line="#f2cb3c", edge_line="#f4f4f0",
               houses=["#f2c6b4", "#f6e3a7", "#bfe0d0"], roofs=["#a85a4a", "#6d7690"], trees=["#6fae4f", "#7dba58"],
               hedge="#5e9b48", trunk="#8a6448", glass="#a9d4f0", trim="#fbfaf6")
TIME = dict(sun_energy=3.2, sun_elevation_deg=42, sun_azimuth_deg=-35, sun_color="#ffffff", sky_bottom="#eaf1f2", sky_top="#79b4e6",
            ambient=(0.45, 0.47, 0.52))
LM_DEFAULT = {}  # end-landmark footprints: owned by library/sets/street/build.py, copied here in run()
P = dict(PALETTE)
WORLD = {}  # handles for world_keys animation (sun, sky nodes, lamp bulb), filled by setup_world
WORLD_KEYS = []


def bulb_material():
    """lamp bulb: the usual env toon plus a warm emission whose strength world_keys animates (v2 only)"""
    if "bulb" not in WORLD:
        m = toon("bulb", hexc("#fff3c4"), bands=(0.66, 0.84, 1.0), cut=0.6)
        nt = m.node_tree
        em = next(n for n in nt.nodes if n.bl_idname == "ShaderNodeEmission")
        out = next(n for n in nt.nodes if n.bl_idname == "ShaderNodeOutputMaterial")
        add, glow = nt.nodes.new("ShaderNodeAddShader"), nt.nodes.new("ShaderNodeEmission")
        glow.inputs["Color"].default_value = (1.0, 0.8, 0.4, 1)
        glow.inputs["Strength"].default_value = 0.0
        nt.links.new(em.outputs[0], add.inputs[0]); nt.links.new(glow.outputs[0], add.inputs[1]); nt.links.new(add.outputs[0], out.inputs[0])
        WORLD["bulb"] = glow.inputs["Strength"]
    return bpy.data.materials["bulb"]


def grey3(a):
    return (a,) * 3 if isinstance(a, (int, float)) else tuple(a[:3])


def setup_world(world):
    """palette, sun and sky (shared by every set). The places themselves come from the library."""
    global P
    P.clear()
    P.update(PALETTE)
    P.update(world.get("palette") or {})
    tm = dict(TIME)
    tm.update(world.get("time") or {})
    # lighting, sky: gradient for camera rays, flat ambient grey for light
    sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
    COL.objects.link(sun)
    WORLD["sun"] = sun
    sun.data.energy, sun.data.angle = tm["sun_energy"], math.radians(3)
    sun.data.color = hexc(tm["sun_color"])
    sun.rotation_euler = (math.radians(90 - tm["sun_elevation_deg"]), 0, math.radians(tm["sun_azimuth_deg"]))
    w = bpy.data.worlds.new("sky")
    bpy.context.scene.world = w
    w.use_nodes = True
    wn = w.node_tree
    wn.nodes.remove(wn.nodes["Background"])
    tc, sep, wr = wn.nodes.new("ShaderNodeTexCoord"), wn.nodes.new("ShaderNodeSeparateXYZ"), wn.nodes.new("ShaderNodeValToRGB")
    wr.color_ramp.elements[0].position, wr.color_ramp.elements[0].color = 0.0, (*hexc(tm["sky_bottom"]), 1)
    wr.color_ramp.elements[1].position, wr.color_ramp.elements[1].color = 0.45, (*hexc(tm["sky_top"]), 1)
    wn.links.new(tc.outputs["Generated"], sep.inputs[0]); wn.links.new(sep.outputs["Z"], wr.inputs[0])
    amb_v = grey3(tm["ambient"])
    lp, amb, sky, ms = (wn.nodes.new("ShaderNodeLightPath"), wn.nodes.new("ShaderNodeBackground"),
                        wn.nodes.new("ShaderNodeBackground"), wn.nodes.new("ShaderNodeMixShader"))
    amb.inputs[0].default_value = (*amb_v, 1)
    wn.links.new(wr.outputs[0], sky.inputs[0])
    WORLD["ramp"], WORLD["amb"] = wr, amb
    wn.links.new(lp.outputs["Is Camera Ray"], ms.inputs[0]); wn.links.new(amb.outputs[0], ms.inputs[1]); wn.links.new(sky.outputs[0], ms.inputs[2])
    wn.links.new(ms.outputs[0], wn.nodes["World Output"].inputs[0])


# ---------------------------------------------------------------- asset library (SPEC 10.1)
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIT_HIP = 0.535  # hip joint height when seated: feet flat on the floor, seat top at ~0.47 m
CLASSIC = SimpleNamespace(name="classic", hip_h=HIP_H, head_z=HEAD_Z, head_rx=HEAD_R, head_rz=HEAD_R, uarm=UARM, reach=HAND_REACH, sit_hip=SIT_HIP,
                          ka=1.0, kd=1.0, lk=1.0, bob=(0.02, 0.03), top=1.95, sit_drop=0.0, sole=0.0, thigh=THIGH, shin=SHIN,
                          ots_edge=None, cu_clear=False)  # the per-design numbers the engine reads from j["d"]


def sit_legs(d):
    """(thigh, shin) euler of a seated figure: thighs forward, shins down (bean: the thighs tip down a little, the pelvis rests on the seat)"""
    a = math.pi / 2 - d.sit_drop
    return (-a, 0, 0), (a, 0, 0)


def make_lib(seed, fps, world):
    """the library loader whose ctx is the only API an asset may use (besides bpy/bmesh/math/random/mathutils)"""
    chars = json.load(open(os.path.join(REPO, "presets", "characters.json")))
    worlds = json.load(open(os.path.join(REPO, "presets", "worlds.json")))
    colors = (worlds.get(world.get("preset")) or worlds["suburb"])["crowd_colors"]
    figs = [0]

    def make_ctx(lib, set_id):
        def prop(aid, parent=None, loc=(0, 0, 0), rot_deg=0, params=None):
            lib.assets[aid]  # KeyError for an unknown id, before anything is created
            return lib.build(ctx, aid, empty(aid, parent, loc, (0, 0, math.radians(rot_deg))), params or {})

        def figure(parent, loc, facing_deg, seed, pose="stand"):
            """static background stick figure: seeded preset + crowd colours, 'stand' or 'sit' (hips at SIT_HIP, thighs forward)"""
            rr = random.Random(f"{seed}:figure")
            look = dict(chars[rr.choice(sorted(chars))]["look"], build=round(rr.uniform(0.9, 1.1), 2), height=round(rr.uniform(0.92, 1.06), 2),
                        top_color=rr.choice(colors), bottom_color=rr.choice(colors), accent=None)
            figs[0] += 1
            cid = f"{set_id}_fig{figs[0]}"
            j = build_character(cid, resolve_look(cid, look), Vector(loc), facing_deg, extra=True)
            j["root"].parent = parent
            if pose == "sit":
                j["hips"].location.z = j["d"].sit_hip
                for side in "RL":
                    j[side]["th"].rotation_euler, j[side]["kn"].rotation_euler = sit_legs(j["d"])
                    if "ft" in j[side]:
                        j[side]["ft"].rotation_euler = (0, 0, 0)
            return j

        ctx = SimpleNamespace(
            obj=obj, empty=empty, box=box, cylinder=cylinder, prism=prism, lathe=lathe, torus=torus, ellipsoid=ellipsoid, text=text,
            toon=toon, flat=flat, env=env, cloth=cloth, ink_flat=ink_flat, hexc=hexc, shade=shade, P=P, kf=kf, prop=prop, has=lambda aid: aid in lib.assets, figure=figure,
            rng=random.Random(f"{seed}:{set_id}"), fps=fps, warn=warn, Vector=Vector)
        return ctx

    return library_rt.Library(make_ctx, warn)


def build_asset(lib, set_id, asset_id, origin, params):
    """build a library set at `origin`; returns its result (marks, cams, parts, root), still local to the root"""
    return lib.build(lib.make_ctx(lib, set_id), asset_id, empty(set_id, None, origin), params)


# ---------------------------------------------------------------- animation
def kf(ob, path, f, val):
    setattr(ob, path, val)
    ob.keyframe_insert(path, frame=f)


def kf_const(ob, path, f, val):
    """a key whose value is held until the next key (a cut): CONSTANT interpolation (the new-key preference is ignored by keyframe_insert)"""
    kf(ob, path, f, val)
    ad = ob.animation_data
    fcs = ad.action.fcurves if hasattr(ad.action, "fcurves") else anim_utils.action_get_channelbag_for_slot(ad.action, ad.action_slot).fcurves  # Blender 5 slots
    for fc in fcs:
        if fc.data_path == path:
            for kp in fc.keyframe_points:
                if kp.co[0] == f:
                    kp.interpolation = "CONSTANT"


def clamp(v, lo=0.0, hi=1.0):
    return max(lo, min(hi, v))


def blend_in(f, a, b, ramp):
    return clamp(min((f - a) / max(ramp, 1), (b - f) / max(ramp, 1)))


def lerp3(a, b, w):
    return tuple(x + (y - x) * w for x, y in zip(a, b))


def solve_arm(S, T, pole, l1=UARM, l2=HAND_REACH):
    """two-bone IK in spine space -> (shoulder euler, elbow euler); upper arm/forearm hang along -Z, rotations XYZ"""
    d = T - S
    dist = clamp(d.length, abs(l1 - l2) + 0.01, l1 + l2 - 0.005)
    u = d.normalized()
    Tc = S + u * dist
    a = (l1 * l1 - l2 * l2 + dist * dist) / (2 * dist)
    hgt = math.sqrt(max(l1 * l1 - a * a, 0.0))
    p = pole - u * pole.dot(u)
    p = p.normalized() if p.length > 1e-6 else Vector((0, 0, -1))
    E = S + u * a + p * hgt
    v1, v2 = (E - S).normalized(), (Tc - E).normalized()
    sh = (math.asin(clamp(v1.y, -1, 1)), math.atan2(-v1.x, -v1.z), 0.0)
    loc = Euler(sh, "XYZ").to_matrix().inverted() @ v2
    el = (math.asin(clamp(loc.y, -1, 1)), math.atan2(-loc.x, -loc.z), 0.0)
    return sh, el


ARM_GESTURES = ("raise_arm", "point", "hand_on_heart", "wave", "shrug", "cross_arms")


def arm_pose(kind, side, j, t, point_dir):
    """target (shoulder euler, elbow euler, shoulder lift) for one arm, or None if that arm is not used.
    Targets are written for the right arm (outward = -x) and mirrored for the left."""
    sx = j[side]["sx"]
    S = j[side]["base"]
    V = lambda x, y, z: Vector((x * -sx, y, z))  # right-arm coordinates -> this side
    if j["d"].name != "classic":
        return bean_arm_pose(kind, side, j, t, point_dir)
    if kind == "raise_arm" and side == "R":
        T, pole, lift = V(-0.47, -0.08, 0.80), V(-0.2, 0.6, -1), 0.0  # high to the side, clear of the head
    elif kind == "wave" and side == "R":
        T, pole, lift = V(-0.36 + 0.07 * math.sin(2 * math.pi * 2.6 * t), -0.12, 0.74), V(-0.6, 0.3, -1), 0.0
    elif kind == "hand_on_heart" and side == "R":
        T, pole, lift = V(0.03, -0.158, 0.27), V(-0.5, 0.2, -1), 0.0
    elif kind == "point" and side == "R":
        T, pole, lift = S + point_dir * 0.56, V(-0.4, 0.3, -1), 0.0
    elif kind == "shrug":
        T, pole, lift = V(-0.36, -0.30, 0.33), V(-1, 0.3, -0.7), 0.035
    elif kind == "cheer":  # both arms up, a little pumping
        T, pole, lift = V(-0.36 + 0.05 * math.sin(t * 9 + (side == "L")), -0.06, 0.84), V(-0.3, 0.6, -1), 0.0
    elif kind == "cross_arms":
        T, pole, lift = (V(0.13, -0.16, 0.21), V(-0.4, -0.5, -0.8), 0.0) if side == "R" else (V(0.13, -0.25, 0.28), V(-0.4, -0.6, -0.8), 0.0)
    else:
        return None
    sh, el = solve_arm(S, T, pole)
    return sh, el, lift


BEAN_ARMS = dict(  # kind -> (hand target, elbow pole, shoulder lift); right-arm coordinates (outward = -x), mirrored for the left
    raise_arm=("sh", (-0.50, -0.10, 0.85), (-0.2, 0.6, -1), 0.04),  # in limb lengths from the shoulder
    wave=("sh", (-0.36, -0.22, 0.62), (-0.6, 0.3, -1), 0.0),
    shrug=("sh", (-0.34, -0.42, -0.10), (-1, 0.3, -0.7), 0.06),
    cheer=("sh", (-0.34, -0.10, 0.80), (-0.3, 0.6, -1), 0.04),
    hand_on_heart=("chest", (0.10, -0.06, 0.62), (-0.5, 0.2, -1), 0.0),  # chest: x in half shoulder widths (+ across), y in limb lengths off the chest, z in torso lengths
    cross_arms_R=("chest", (0.60, -0.10, 0.52), (-0.4, -0.5, -0.8), 0.0),
    cross_arms_L=("chest", (0.60, -0.30, 0.64), (-0.4, -0.6, -0.8), 0.0))


def bean_arm_pose(kind, side, j, t, point_dir):
    """bean arms: hand targets in limb-length units (so they follow the arm length and are never clamped short) or on the chest surface"""
    d, sx, S = j["d"], j[side]["sx"], j[side]["base"]
    A = d.uarm + d.reach
    V = lambda x, y, z: Vector((x * -sx, y, z))
    if kind == "point":
        if side != "R":
            return None
        sp, T, pole, lift = "sh", point_dir * 0.97, V(-0.4, 0.3, -1), 0.0
    else:
        key = kind + "_" + side if kind == "cross_arms" else kind
        if key not in BEAN_ARMS or (kind in ("raise_arm", "wave", "hand_on_heart") and side != "R"):
            return None
        sp, T, pole, lift = BEAN_ARMS[key][0], Vector(BEAN_ARMS[key][1]), V(*BEAN_ARMS[key][2]), BEAN_ARMS[key][3]
        if kind == "wave":
            T = Vector((T.x + 0.12 * math.sin(2 * math.pi * 2.6 * t), T.y, T.z))
        elif kind == "cheer":
            T = Vector((T.x + 0.09 * math.sin(t * 9 + (side == "L")), T.y, T.z))
        if sp == "sh":
            T = V(*T)
    if sp == "chest":  # the hand just off the chest: x across (1 = the opposite shoulder), y in front of the surface, z up the torso
        T = Vector((-sx * T.x * abs(S.x), -d.chest - 0.06 + T.y * A, T.z * d.T))
    else:
        T = S + T * A
    sh, el = solve_arm(S, T, pole, d.uarm, d.reach)
    return sh, el, lift


def fkey(j, ch, f, v):
    """key one face channel of a bean (j["fk"]) only where its value changes: a held value costs no keys"""
    v = round(v, 4) + 0.0
    last = j["fl"].get(ch)
    if last is not None and last[0] == v:
        last[1] = f
        return
    for fr, val in ([(last[1], last[0])] if last is not None and last[1] > last[2] else []) + [(f, v)]:  # close the hold, then the change
        for kb, m, lo, hi in j["fk"][ch]:
            kb.value = val * m if lo is None else (min(max(val, lo), hi) - lo) * m
            kb.keyframe_insert("value", frame=fr)
    j["fl"][ch] = [v, f, f]


def bean_face(j, f, brow, eyes, smile, mouth_e, closed, fx):
    """the classic face controls (brow, eyes, smile, mouth opening from the audio envelope, blink) and the bean-only keys (fx) -> shape key channels.
    A blink, `shut` and a laugh turn each eye into one line (sh: the eye collapses, the line grows; ar: its arc, a sag when relaxed, an arch when happy)"""
    qs = []
    for S, s in (("R", "r"), ("L", "l")):
        sh = clamp(max(float(closed), fx["shut"], fx["shut_" + s]))
        k = 1 - sh  # the other eye shape channels fade out as the eye shuts, so a shut eye has no area left
        lid = clamp(max(0.0, 1.0 - eyes) + fx["lid"] + fx["lid_" + s]) * k
        qs.append((1 - lid) * k)
        fkey(j, "lid" + S, f, lid)
        fkey(j, "hl" + S, f, min(lid, 0.35))
        fkey(j, "lb" + S, f, 0.2 * max(0.0, smile) * (1 - lid) * k)  # a smile pushes the lower lids up
        fkey(j, "sl" + S, f, -0.7 * brow * k)
        fkey(j, "sz" + S, f, clamp(eyes - 1.0, 0.0, 0.4) * k)
        fkey(j, "sh" + S, f, sh)
        fkey(j, "ar" + S, f, -0.5 + 1.5 * fx["happy"])
        fkey(j, "br" + S, f, 0.4 * brow + 1.5 * (eyes - 1.0) + fx["brow_" + s])
        fkey(j, "bt" + S, f, 0.5 * (fx["tilt_" + s] - brow))  # radians: a worried brow (> 0) lifts its inner end
    q = sum(qs) / 2
    fkey(j, "gx", f, fx["gaze_x"] * q ** 0.5)  # the pupils stay inside a narrowed opening
    fkey(j, "gy", f, fx["gaze_y"] * (q if fx["gaze_y"] < 0 else q * q))
    r = clamp(fx["mouth_round"])
    o = clamp(0.9 * mouth_e + fx["mouth_open"])
    m = clamp(0.85 * smile + fx["mouth_smile"], -1.15, 1.0)
    if CHAR.get("face", "round") != "round" and m < 0:
        m = max(2.4 * m, -1.3)  # the new faces rest in a smile: a frown needs a longer way
    fkey(j, "msm", f, m)
    fkey(j, "msk", f, fx["mouth_skew"])
    fkey(j, "mop", f, o * (1 - r))
    fkey(j, "mrd", f, r)
    fkey(j, "mto", f, clamp((o - 0.5) * 2) * (1 - r))


ACTING = dict(talk_arms=1.0, talk_body=1.0, listen_nod=1.0, blink_interval=[2.4, 5.0])  # mirrors STYLE_DEFAULTS["acting"] in config.py


def animate(chars, frames, N, FPS, seed, scene, cast=None):
    order = list(chars)
    base_amt = {**ACTING, **(scene.get("style") or {}).get("acting", {})}  # schema 1 scene.json carries only the values that differ; schema 2 all
    for ci, cid in enumerate(order):
        c = chars[cid]
        j = c["j"]
        d = j["d"]
        act_amt = {**base_amt, **c.get("acting", {})}  # cast.<id>.acting overrides
        arms_amt, body_amt, nod_amt, blink_gap = act_amt["talk_arms"], act_amt["talk_body"], act_amt["listen_nod"], act_amt["blink_interval"]
        envv = scene.get("env", {}).get(cid) or []
        gests = [g for g in scene.get("gestures", []) if g.get("who") == cid]
        faces = acting.held_faces(scene.get("faces", []), cid)
        rnd = random.Random(seed * 131 + ci)
        blinks, t = set(), rnd.uniform(1, 3)
        while blink_gap and t * FPS < N:
            blinks.update(int(t * FPS) + k for k in range(-1, 3)); t += rnd.uniform(*blink_gap)
        ph = 2.1 * ci
        others = [o for k, o in chars.items() if k != cid]
        lively = bool(j.get("bean")) and CHAR.get("face", "round") != "round"  # the new faces only (round keeps its look): eye line, more blinks, stressed syllables
        if lively:
            gl, gr_ = [], random.Random(seed * 977 + ci)  # glances away: (start, end, side) in frames, from a stream of their own
            t = gr_.uniform(1.5, 4.0)
            while t * FPS < N:
                d_ = gr_.uniform(0.35, 0.8)
                gl.append((int(t * FPS), int((t + d_) * FPS), gr_.choice((-1, 1))))
                t += d_ + gr_.uniform(2.5, 6.0)
            starts = [ln["start"] for ln in scene.get("lines", []) if ln.get("who") == cid and gr_.random() < 0.5]  # now and then a line starts with a blink
            for f0 in starts + [g[0] for g in gl]:  # ... and so does a glance
                blinks.update(f0 + k for k in range(-1, 3))
        blinks = {b for b in blinks if b < acting.blink_end(N, FPS)}
        fs = j["fs"]
        trk, poses = (cast["ms"].get(cid), cast["poses"].get(cid, [])) if cast else (None, [])

        def ev(f):
            return envv[f] if f < len(envv) else 0.0

        def eye_line(f):
            """-> (gaze_x, gaze_y): toward the nearest other character within 6 m (none: the lens), a glance away now and then"""
            def at(oid, o):
                m = cast["ms"].get(oid) if cast else None
                return (m.pos(f), m.yaw(f)) if m else (o["pos"], o["facing"])
            me, yaw = at(cid, c)
            near = [(dv.length, dv) for dv in ((at(k, o)[0] - me).to_2d().to_3d() for k, o in chars.items() if k != cid) if dv.length < 6.0]
            if not near:
                return 0.0, 0.0
            dv = Matrix.Rotation(-math.radians(yaw), 3, "Z") @ min(near, key=lambda n: n[0])[1]  # in the character's frame: -Y ahead, +X its left on screen when it faces us
            ang = math.atan2(dv.x, -dv.y)
            gx = clamp(ang / math.radians(40), -1.0, 1.0) if abs(ang) < math.radians(110) else 0.0
            g = max([clamp(min((f - a) / 3, (b - f) / 3)) for a, b, _ in gl if a - 3 <= f <= b + 3] or [0.0])
            side = next((sd for a, b, sd in gl if a - 3 <= f <= b + 3), 1)
            return gx + g * (-0.6 * side - gx * 0.5), 0.3 * g

        for f in frames:
            t, e = f / FPS, ev(f)
            lo, hi = max(0, f - 10), min(max(N, 1), f + 10)
            talk = min(1.0, 1.8 * sum(ev(i) for i in range(lo, hi)) / max(1, hi - lo))
            lis = 1 - talk
            tb, ta = talk * body_amt, talk * arms_amt  # idle acting while talking (0 = still)
            g1 = math.sin(t * 2.1 + ph) * 0.6 + math.sin(t * 3.3 + 2 * ph) * 0.4
            g2 = math.sin(t * 1.6 + 0.7 + ph) * 0.6 + math.sin(t * 4.0 + ph) * 0.4
            act = {}
            for g in gests:
                w = blend_in(f, g["start"], g["end"], g.get("ramp", 12))
                if w > 0:
                    act[g["gesture"]] = (w, (f - g["start"]) / max(1, g["end"] - g["start"]))
            hip_z = d.hip_h + 0.008 * math.sin(t * 1.7 + ph) - 0.012 * tb * abs(math.sin(t * 4.5 + ph))
            spine = [0.04 + tb * (0.05 + 0.04 * g1) + 0.015 * math.sin(t * 0.9 + ph), 0.02 * math.sin(t * 0.7 + ph), tb * 0.06 * g2]
            nod = nod_amt * lis * 0.14 * max(0, math.sin(t * 0.8 + ph)) ** 10
            head = [-0.04 + nod + tb * 0.07 * math.sin(t * 3.0 + ph), 0.06 * math.sin(t * 0.6 + ph) + lis * 0.05,
                    0.08 * math.sin(t * 0.5 + 2 * ph) + tb * 0.06 * g1]
            # arms: -X rotation swings forward, +Y takes the right arm outward
            ra = (-(0.1 + ta * (0.55 + 0.25 * g1)), 0.14 + ta * (0.25 + 0.1 * g2), 0.0)
            rf = (-(0.12 + ta * (1.05 + 0.35 * g2)), 0.0, 0.0)
            la = (-(0.06 + ta * 0.3 * max(0, g2)), -(0.12 + ta * 0.12 * max(0, g1)), 0.0)
            lf = (-(0.15 + ta * 0.8 * max(0, -g1)), 0.0, 0.0)
            lift = 0.0
            mouth_e, smile_add, laugh_w = e, 0.0, 0.0
            if "nod" in act:
                w, u = act["nod"]
                head[0] += 0.24 * w * (0.5 - 0.5 * math.cos(4 * math.pi * u))
            if "laugh" in act:
                w, _ = act["laugh"]
                bounce = abs(math.sin(t * 13))
                head[0] += -0.3 * w - 0.08 * w * bounce
                spine[0] += -0.05 * w + 0.03 * w * bounce
                hip_z += 0.02 * w * bounce
                mouth_e = max(e, w * (0.4 + 0.35 * bounce))
                smile_add, laugh_w = 0.9 * w, w
            for kind in ARM_GESTURES:
                if kind not in act:
                    continue
                w, u = act[kind]
                pd = Vector((0, -1, 0.1))
                if kind == "point" and others:
                    tgt = min(others, key=lambda o: abs(o["pos"].x - c["pos"].x))
                    S_w = c["pos"] + Vector((0, 0, (d.hip_h + j["R"]["base"].z) * c["look"]["height"]))
                    dv = tgt["head"] - S_w
                    dv.z *= 0.5
                    dv = Matrix.Rotation(-math.radians(c["facing"]), 3, "Z") @ dv
                    pd = dv.normalized()
                for side in ("R", "L"):
                    pose = arm_pose(kind, side, j, t, pd)
                    if not pose:
                        continue
                    sh, el, lf_ = pose
                    if side == "R":
                        ra, rf = lerp3(ra, sh, w), lerp3(rf, el, w)
                    else:
                        la, lf = lerp3(la, sh, w), lerp3(lf, el, w)
                    lift = max(lift, lf_ * w)
                if kind == "shrug":
                    head[2] += 0.1 * w * math.sin(t * 1.5)
                    head[1] += 0.1 * w
            # face
            brow, eyes, smile = 0.0, 1.0, 0.0
            for fe in faces:
                w = blend_in(f, fe["start"], fe["end"], fe.get("ramp", 8))
                brow += w * (fe.get("brow", 0.0) - brow)
                eyes += w * (fe.get("eyes", 1.0) - eyes)
                smile += w * (fe.get("smile", 0.0) - smile)
            smile = clamp(smile + smile_add, -1, 1)
            fx = dict(FACE_NEW)  # the face keys only the bean face has (the classic face ignores them)
            for fe in faces:
                w = blend_in(f, fe["start"], fe["end"], fe.get("ramp", 8))
                for k, v0 in FACE_NEW.items():
                    fx[k] += w * (fe.get(k, v0) - fx[k])
            if lively:  # an explicit gaze in a face beat wins; the rest: the eye line, and a brow and lid twitch on a stressed syllable
                wg = max([blend_in(f, fe["start"], fe["end"], fe.get("ramp", 8)) for fe in faces if "gaze_x" in fe or "gaze_y" in fe] or [0.0])
                ax, ay = eye_line(f)
                fx["gaze_x"] += (1 - wg) * ax
                fx["gaze_y"] += (1 - wg) * ay
                st = clamp((e - sum(ev(i) for i in range(max(0, f - 10), f)) / max(1, min(f, 10))) * 2.5) if e > 0.05 else 0.0
                fx["brow_l"] += 0.35 * st
                fx["brow_r"] += 0.35 * st
                fx["lid"] += 0.05 * st
            if trk or poses:  # SPEC 10: blocking drives where the cast stands, walks and sits
                sw = 1.0 if cast_pose(poses, f) == "sit" else 0.0  # how seated: a rise or a sit next to a walk takes a moment, any other pose change is a cut
                for f0, f1, to in (cast.get("trans") or {}).get(cid, []):
                    if f0 <= f < f1:
                        sw = ease((f - f0) / (f1 - f0)) if to == "sit" else 1 - ease((f - f0) / (f1 - f0))
                if sw >= 1.0:  # seated: thighs forward, shins down; sway may sink the hips but never lift them off the seat
                    hip_z = d.sit_hip + min(0.0, hip_z - d.hip_h)
                    th_r, kn_r = sit_legs(d)
                    for side in ("R", "L"):
                        kf(j[side]["th"], "rotation_euler", f, th_r); kf(j[side]["kn"], "rotation_euler", f, kn_r)
                        if "ft" in j[side]:
                            kf(j[side]["ft"], "rotation_euler", f, (0, 0, 0))
                else:
                    hip_z, ra, rf, la, lf = walk_cycle(j, f, FPS, trk, hip_z, spine, ra, rf, la, lf, sw)
            if trk:
                put = kf_const if f in cast["before_cut"] else kf
                pos = trk.pos(f)
                put(j["root"], "location", f, (pos.x, pos.y, pos.z))
                put(j["root"], "rotation_euler", f, (0, 0, math.radians(trk.yaw(f))))
            kf(j["hips"], "location", f, (0, 0, hip_z))
            kf(j["spine"], "rotation_euler", f, tuple(spine))
            kf(j["head"], "rotation_euler", f, tuple(head))
            kf(j["R"]["sh"], "rotation_euler", f, ra); kf(j["R"]["el"], "rotation_euler", f, rf)
            kf(j["L"]["sh"], "rotation_euler", f, la); kf(j["L"]["el"], "rotation_euler", f, lf)
            for side in ("R", "L"):
                kf(j[side]["sh"], "location", f, j[side]["base"] + Vector((0, 0, lift)))
            bl = 0.12 if f in blinks or f + 1 in blinks else 1.0
            if j.get("bean"):
                if laugh_w:  # a laugh shuts the eyes into happy arcs
                    fx = dict(fx, shut=max(fx["shut"], laugh_w), happy=max(fx["happy"], laugh_w))
                bean_face(j, f, brow, eyes, smile, mouth_e, bl < 1.0, fx)
                continue
            kf(j["mouth"], "scale", f, ((1 - 0.15 * mouth_e) * (1 + 0.45 * smile), 1, (0.14 + 1.05 * mouth_e) * (1 - 0.25 * smile)))
            for ob in j["eyes"]:
                kf(ob, "scale", f, (1 + 0.3 * (eyes - 1), 1, eyes * bl))
            vis = clamp(max(abs(brow) * 4, (eyes - 1.0) * 4))
            for ob, k in j["brows"]:
                p, r = on_head(k * 15.5, 10.5 + 7 * (eyes - 1.0) + 2 * brow)
                kf(ob, "location", f, p)
                kf(ob, "scale", f, (vis,) * 3)
                # capsule axis Z is laid horizontal by a Y turn; worried (brow > 0) tilts the outer ends down
                rr = Euler(r, "XYZ").to_matrix() @ Euler((0, k * (math.pi / 2 + brow * 0.45), 0), "XYZ").to_matrix()
                kf(ob, "rotation_euler", f, rr.to_euler())


# ---------------------------------------------------------------- v2: crowd, world keys
def ease(u):
    return clamp(u) ** 2 * (3 - 2 * clamp(u))


def yaw_to(src, dst):
    """facing_deg (rotation about Z of a -Y built character) that looks from src toward dst"""
    return math.degrees(math.atan2(dst.x - src.x, -(dst.y - src.y)))


def unwrap(a, b):
    return a + (b - a + 180) % 360 - 180


class Member:
    """one extra: where it is (pos), which way it faces (yaw) and its gestures at any frame, from crowd_actions"""

    def __init__(self, c, j, look, idx):
        self.id, self.j, self.look, self.idx = c["id"], j, look, idx
        self.home = Vector((c["x"], c["y"]))
        self.facing, self.phase = c.get("facing_deg", 0.0), c.get("phase", 0.0)
        self.moves, self.turns, self.gests, self.freezes = [], [], [], []  # moves/turns: (f0, f1, from, to), time-ordered

    def _at(self, segs, f, rest, lerp):
        v = rest
        for f0, f1, a, b in segs:
            if f < f0:
                break
            v = b if f >= f1 else lerp(a, b, ease((f - f0) / (f1 - f0)))
        return v

    def pos(self, f):
        return self._at(self.moves, f, self.home, lambda a, b, u: a + (b - a) * u)

    def yaw(self, f):
        return self._at(self.turns, f, self.facing, lambda a, b, u: a + (b - a) * u)

    def turn(self, f0, f1, target):
        self.turns.append((f0, f1, self.yaw(f0), unwrap(self.yaw(f0), target)))
        self.turns.sort(key=lambda s: s[0])

    def walking(self, f, FPS):
        """the walk under way at frame f (the last move started, as pos does), or None when the feet are at rest:
        (unit direction of travel, steps, step length m, metres walked so far, speed m/s, the way the feet are lined up in degrees); the legs follow the
        distance walked, not the clock. The feet turn to the way of travel over 16 frames and to the final facing over the last 14, slower than the
        body does, so a planted foot pivots by under 2 cm a frame in a quarter turn"""
        seg = None
        for k in self.moves:
            if k[0] > f:
                break
            seg = k
        if seg is None or not seg[0] < f < seg[1] or seg[1] - seg[0] < 3 or (seg[3] - seg[2]).length < gait.MIN_DIST:
            return None
        f0, f1, a, b = seg
        dist, u = (b - a).length, (f - f0) / (f1 - f0)
        n, step = gait.gait(self.j["d"].name, self.look["height"], dist, dist / ((f1 - f0) / FPS))
        y0 = self.yaw(f0)
        yd = unwrap(y0, yaw_to(a, b))
        t1, t2 = min(16, (f1 - f0) // 2), min(14, (f1 - f0) // 2)
        lined = y0 + (yd - y0) * ease((f - f0) / t1) + (unwrap(yd, self.yaw(f1)) - yd) * ease((f - f1 + t2) / t2)
        return (b - a) / dist, n, step, dist * ease(u), dist / ((f1 - f0) / FPS) * 6 * u * (1 - u), lined


def cast_pose(poses, f):
    """'stand' or 'sit' at frame f from [(frame, pose)] (time-ordered)"""
    return ([p for t, p in poses if t <= f] or ["stand"])[-1]


WALKS = []  # one entry per walk (entry index, distance, time, speed, limits), for the speed warnings and build/walks.json


def plan_cast(chars, blocking, marks, FPS):
    """scene.json blocking -> {ms: {cast id: Member}, poses: {id: [(frame, pose)]}, before_cut: frames whose key must hold (the frame before a place),
    trans: {id: [(start, end, 'sit'|'stand')]} the rises and sits next to a walk};
    only cast members named by a place/walk/pose get entries. Marks are world (pos, facing_deg); street.home is the member's own spot.
    A walk without `end` takes distance / natural speed. A seated character told to stand and walk rises first (the walk's own time, or before it),
    and a `sit` after a walk waits for the walk to end; both are animated, other pose changes are cuts."""
    ct = dict(ms={}, poses={}, before_cut=set(), trans={})
    rise = round(gait.RISE * FPS)
    ents = sorted(blocking, key=lambda b: b["frame"])
    ev = {}  # cast id -> its place/walk/pose events in time order (on one frame: a stand, then the walk, then a sit)
    for b in ents:
        for kind in ("place", "walk", "pose"):
            for cid, x in (b.get(kind) or {}).items():
                ev.setdefault(cid, []).append((b["frame"], {"place": 0, "walk": 2}.get(kind) if kind != "pose" else (1 if x == "stand" else 3), kind, b))
    rise_from, sit_after, moved_at, moved = {}, {}, {}, set()  # (id, entry) -> frame of the stand before the walk / the sit after it; id -> frames of its moves
    for cid, l in ev.items():
        l.sort(key=lambda e: e[:2])
        cur = "stand"
        moved_at[cid] = [e[0] for e in l if e[2] != "pose"]
        for i, (fe, _, kind, b) in enumerate(l):
            if kind == "pose":
                to = b["pose"][cid]
                if to == "stand" and cur == "sit" and i + 1 < len(l) and l[i + 1][2] == "walk":
                    rise_from[cid, id(l[i + 1][3])] = fe
                elif to == "sit" and cur == "stand" and i and l[i - 1][2] == "walk":
                    sit_after[cid, id(l[i - 1][3])] = (b, fe)
                cur = to
    later = {}  # (id, pose entry) -> the frame its sit is delayed to
    for b in ents:
        f = b["frame"]
        for kind in ("place", "walk"):
            for cid, ref in (b.get(kind) or {}).items():
                c = chars.get(cid)
                if c is None:
                    warn(f"blocking: unknown cast id {cid!r}, skipped")
                    continue
                if cid not in ct["ms"]:
                    m = ct["ms"][cid] = Member(dict(id=cid, x=c["pos"].x, y=c["pos"].y, facing_deg=c["facing"]), c["j"], c["look"], len(ct["ms"]))
                    m.home = Vector(c["pos"])
                m = ct["ms"][cid]
                if ref is None:  # hidden: stays where it is
                    continue
                dst = (c["pos"], c["facing"]) if ref == ["street", "home"] else marks.get(ref[0], {}).get(ref[1])
                if dst is None:
                    warn(f"blocking: unknown mark {'.'.join(ref)}, {cid} not moved")
                    continue
                dst, face = Vector(dst[0]), dst[1]
                p0 = m.pos(f)
                if kind == "place":
                    m.moves.append((f, f, p0, dst))
                    m.turn(f, f, face)
                    ct["before_cut"].add(f - 1)
                    continue
                dist, e = (dst - p0).length, b.get("end")
                design, hgt = c["d"].name, c["look"]["height"]
                path = f"blocking[{b['i']}].walk.{cid}" if "i" in b else f"blocking.walk.{cid}"
                fm = f  # the frame the body starts to move: after the rise of a seated character
                if (cid, id(b)) in rise_from:
                    fp = rise_from[cid, id(b)]
                    r = rise if e is None else min(rise, round(0.4 * (e - fp)))
                    if r >= 2:
                        ct["trans"].setdefault(cid, []).append((fp, fp + r, "stand"))
                        moved.add((cid, fp))
                        fm = max(f, fp + r)
                if e is None:
                    nat = max(round(dist / gait.natural(design, hgt) * FPS), 6) if dist >= gait.MIN_DIST else round(0.5 * FPS)
                    e = fm + nat
                    nxt = min((x for x in moved_at[cid] if x > f), default=None)
                    if nxt is not None and nxt < e:  # the next move of this character comes first: the walk is squeezed to arrive by then
                        e = max(nxt, fm + 6)
                        cam_warn(f"{path}: no dur, and the next place or walk of {cid} is {(nxt - f) / FPS:.1f}s later but {dist:.1f} m take {(nat + fm - f) / FPS:.1f}s at the natural pace "
                             f"-> the walk is squeezed to {(e - f) / FPS:.1f}s; set dur, or move the next cue")
                m.moves.append((fm, e, p0, dst))
                m.moves.sort(key=lambda k: k[0])
                g = f
                if dist > 0.05:
                    m.turn(f, f + 8, yaw_to(p0, dst))
                    g = f + 8
                g = min(max(g, e - round(0.3 * FPS)), e - 1)  # the mark's facing is applied over the last 0.3 s, even for a walk of no distance
                m.turn(g, e, face)
                if dist >= gait.MIN_DIST:
                    secs = (e - fm) / FPS
                    w = dict(path=path, cid=cid, to=".".join(ref), dist=round(dist, 2), secs=round(secs, 2), speed=round(dist / secs, 2), limit=round(gait.limit(design, hgt), 2),
                             natural=round(gait.natural(design, hgt), 2), design=design, auto=b.get("end") is None)
                    WALKS.append(w)
                    if dist / secs > gait.limit(design, hgt) + 1e-6:
                        w["warning"] = gait.slow_msg(path, dist, secs, design, hgt, (fm - f) / FPS)
                        cam_warn(w["warning"])
                if (cid, id(b)) in sit_after:  # a sit that follows this walk waits for it, then takes its moment
                    bs, fs = sit_after[cid, id(b)]
                    ct["trans"].setdefault(cid, []).append((max(fs, e), max(fs, e) + rise, "sit"))
                    later[cid, id(bs)] = max(fs, e)
    for b in ents:
        f = b["frame"]
        for cid, pz in (b.get("pose") or {}).items():
            ct["poses"].setdefault(cid, []).append((later.get((cid, id(b)), f), pz))
            if (cid, id(b)) not in later and (cid, f) not in moved:  # a rise or a sit next to a walk is not a cut
                ct["before_cut"].add(f - 1)
    for l in ct["poses"].values():
        l.sort(key=lambda t: t[0])
    return ct


def gait_frames(ct, crowd, N):
    """frames inside a walk, a rise or a sit: keyed one by one, so the planted feet are not bent by the interpolation between every second key"""
    out = {f for m in list(ct["ms"].values()) + list(crowd.values()) for f0, f1, a, b in m.moves if f1 - f0 >= 3 and (b - a).length >= gait.MIN_DIST for f in range(f0, f1 + 2)}
    out.update(f for l in ct["trans"].values() for f0, f1, _ in l for f in range(f0, f1 + 2))
    return {f for f in out if 0 <= f < N}


def plan_crowd(built, actions, chars):
    """built: [(scene crowd entry, joints, look)] -> {id: Member} with movement, turns, gestures and freezes resolved from crowd_actions (in start order)"""
    xs = [c["pos"].x for c in chars.values()]
    centre = Vector((sum(xs) / len(xs) if xs else 0.0, 0.0))

    def where(t):
        if isinstance(t, str) and t in chars:
            return Vector((chars[t]["pos"].x, chars[t]["pos"].y))
        return Vector((t[0], t[1])) if isinstance(t, (list, tuple)) and len(t) >= 2 else None

    ms = {}
    for i, (c, j, look) in enumerate(built):
        ms[c["id"]] = Member(c, j, look, i)
    for a in sorted(actions, key=lambda a: a.get("start", 0)):
        kind, s, e = a.get("action"), a.get("start", 0), a.get("end", a.get("start", 0))
        tw = where(a.get("toward"))
        for cid in a.get("members", []):
            m = ms.get(cid)
            if m is None:
                warn(f"crowd action {kind!r}: unknown member {cid!r}")
                continue
            if kind in ("gather", "scatter", "return"):
                tgt = where((a.get("targets") or {}).get(cid))
                if tgt is None and kind == "return":
                    tgt = m.home
                if tgt is None:
                    warn(f"crowd action {kind!r}: no target for {cid}, skipped")
                    continue
                p0 = m.pos(s)
                m.moves.append((s, max(e, s + 1), p0, tgt))
                if (tgt - p0).length > 0.05:
                    m.turn(s, s + 8, yaw_to(p0, tgt))
                    end_face = yaw_to(tgt, tw or centre) if kind == "gather" or tw else (m.facing if kind == "return" else None)
                    if end_face is not None:
                        m.turn(e, e + 10, end_face)
            elif kind == "look":
                if tw is None:
                    warn(f"crowd action 'look': needs toward, skipped for {cid}")
                    continue
                m.turn(s, s + max(a.get("ramp", 8), 6), yaw_to(m.pos(s), tw))
            elif kind == "freeze":
                m.freezes.append((s, e))
            elif kind in ("cheer", "shrug", "nod", "laugh", "point"):
                m.gests.append((kind, s, e, a.get("ramp", 8), tw))
            else:
                warn(f"unknown crowd action {kind!r} ignored")
    return ms


STANCE = 0.55  # a planted foot stays down while the hips travel this many steps either side of where it landed


def foot_at(sig, n, par):
    """a foot of a walk of n equal steps with the hips `sig` steps along it -> (its place along the walk in steps, lift 0..1). par 1 plants on the
    odd steps and steps off first, par 0 on the even ones; both start together, and the foot that did not plant last closes up on it"""
    plants = [0] + [k for k in range(1, n + 1) if k % 2 == par] + ([n] if n % 2 != par else [])
    for i in range(len(plants) - 1):
        p, q = plants[i], plants[i + 1]
        lift = 0.0 if i == 0 and par else p + STANCE
        land = n if q == n and n % 2 != par else q - STANCE
        if sig < lift:
            return p, 0.0
        if sig < land:
            t = (sig - lift) / (land - lift)
            return p + (q - p) * t * t * (3 - 2 * t), 4 * t * (1 - t)
    return plants[-1], 0.0


def leg_rest(j):
    """{side: ankle from the hip joint at the rest angles} (cached on j)"""
    if "legrest" not in j:
        d = j["d"]
        j["legrest"] = {s: Euler((-0.06 * j[s]["sx"], 0.05 * j[s]["sx"], 0)).to_matrix() @ (Vector((0, 0, -d.thigh)) + Matrix.Rotation(0.04, 3, "X") @ Vector((0, 0, -d.shin)))
                        for s in ("R", "L")}
    return j["legrest"]


def leg_ik(t, T, S):
    """thigh euler (x, y) and knee angle that put the ankle at `t` from the hip joint, for legs of length T and S whose knee bends about X"""
    if t.length > (T + S) * 0.9995:  # out of reach: the foot is dragged (the speed warning tells the author)
        t = t * ((T + S) * 0.9995 / t.length)
    kx = math.acos(max(-1.0, min(1.0, (t.length_squared - T * T - S * S) / (2 * T * S))))
    rx = math.atan2(-math.hypot(t.x, t.z), t.y) - math.atan2(-T - S * math.cos(kx), S * math.sin(kx))
    return (rx + math.pi) % (2 * math.pi) - math.pi, math.atan2(-t.x, -t.z), kx


def walk_cycle(j, f, FPS, m, hip_z, spine, ra, rf, la, lf, sw=0.0):
    """the legs and the walk's share of the body at frame f. `m` is the Member that moves it (None, or no walk under way: standing, legs at rest).
    A walk is driven by the distance walked: every foot lands on its mark on the floor and stays there until it lifts (two-bone IK), the hips sink
    as far as the stride needs, arms and lean follow the legs. `sw` blends toward the seated legs (standing up, sitting down).
    Keys the legs, bends `spine` (a list) in place, returns the new hip_z, ra, rf, la, lf."""
    d = j["d"]
    g = m.walking(f, FPS) if m else None
    rest = leg_rest(j)
    gl, legs, swing = 0.0, {}, dict(R=0.0, L=0.0)
    if g:
        dirv, n, step, s, v, lined = g
        h = m.look["height"]
        yaw, lined = math.radians(m.yaw(f)), math.radians(lined)
        sig, step_l = s / step, step / h
        clr = min(0.09, 0.12 * step_l)
        gl = clamp(v / gait.natural(d.name, h)) ** 0.7
        spine[0] += 0.08 * gl
        spine[2] += 0.04 * gl * math.sin(math.pi * sig)
        feet, top = {}, d.hip_h
        for side, par in (("R", 1), ("L", 0)):
            x, lift = foot_at(sig, n, par)
            thj = j[side]["th"].location
            hx, hy = thj.x + rest[side].x, thj.y + rest[side].y  # the ankle from the hips at rest, rotated with the way the feet are lined up
            k = (x * step - s) / h
            wx, wy = dirv.x * k + hx * math.cos(lined) - hy * math.sin(lined), dirv.y * k + hx * math.sin(lined) + hy * math.cos(lined)  # from the hips, in the world, at the character's scale
            t = Vector((math.cos(yaw) * wx + math.sin(yaw) * wy - thj.x, -math.sin(yaw) * wx + math.cos(yaw) * wy - thj.y, 0.0))
            fd = d.hip_h + thj.z + rest[side].z  # the ankle's height above the floor at rest
            top = min(top, fd + clr * lift - thj.z + math.sqrt(max(rest[side].length_squared - t.x * t.x - t.y * t.y, 0.0)))  # the hips no higher than this foot allows
            feet[side] = (t, fd + clr * lift - thj.z)
            swing[side] = 0.45 * gl * clamp(-t.y + rest[side].y, -STANCE * step_l, STANCE * step_l) / (STANCE * step_l)  # arm back when its own-side leg is forward
        hip_out = top + min(hip_z - d.hip_h, 0.0)
        for side in ("R", "L"):
            t, zf = feet[side]
            t.z = zf - hip_out
            rx, ry, kx = leg_ik(t, d.thigh, d.shin)
            r0 = (-0.06 * j[side]["sx"], 0.05 * j[side]["sx"])
            ft = (Matrix.Rotation(-(rx + kx), 3, "X") @ Matrix.Rotation(-(ry - r0[1]), 3, "Y")).to_euler() if "ft" in j[side] else None  # the sole stays level
            legs[side] = ((rx, ry, 0), kx, tuple(ft) if ft else None)
        hip_z = hip_out
    else:
        drop = []  # bean: how far below the hips each foot's sole hangs
        for side in ("R", "L"):
            th_rest = (-0.06 * j[side]["sx"], 0.05 * j[side]["sx"], 0)
            tx, kx = th_rest[0], 0.04
            legs[side] = (th_rest, kx, (-(tx + kx), 0, 0) if "ft" in j[side] else None)
            if "ft" in j[side]:
                drop.append(d.thigh * math.cos(tx) + d.shin * math.cos(tx + kx) + d.ankle + d.sole)
        if drop:  # the lower foot stays on the ground: the hips follow the legs
            hip_z += max(drop) - d.hip_h
    if sw > 0:
        th_r, kn_r = sit_legs(d)
        hip_z += (d.sit_hip + min(0.0, hip_z - d.hip_h) - hip_z) * sw
    for side in ("R", "L"):
        th, kx, ft = legs[side]
        if sw > 0:
            th, kx = lerp3(th, th_r, sw), lerp3((kx, 0, 0), kn_r, sw)[0]
            ft = lerp3(ft, (0, 0, 0), sw) if ft else None
        kf(j[side]["th"], "rotation_euler", f, th)
        kf(j[side]["kn"], "rotation_euler", f, (kx, 0, 0))
        if ft:
            kf(j[side]["ft"], "rotation_euler", f, ft)
        if side == "R":
            ra = (ra[0] + swing[side], ra[1], ra[2] if sw else 0.0); rf = (rf[0] - 0.25 * gl, rf[1] if sw else 0.0, rf[2] if sw else 0.0)
        else:
            la = (la[0] + swing[side], la[1], la[2] if sw else 0.0); lf = (lf[0] - 0.25 * gl, lf[1] if sw else 0.0, lf[2] if sw else 0.0)
    return hip_z, ra, rf, la, lf


def animate_crowd(ms, frames, N, FPS, seed, split_turns=False):
    """split_turns (scenes with `segments`): head turns draw from their own stream, so the video length does not shift them (SPEC 8, determinism);
    without it they continue the blink stream, as before"""
    for m in ms.values():
        j, ph = m.j, 2 * math.pi * m.phase
        rnd = random.Random(seed * 977 + m.idx)
        blinks, t = set(), rnd.uniform(1, 4)
        while t * FPS < N:
            blinks.update(int(t * FPS) + k for k in range(-1, 3)); t += rnd.uniform(2.4, 5.0)
        trn = random.Random(seed * 977 + m.idx + 100003) if split_turns else rnd
        turns, t = [], trn.uniform(1.5, 5)  # occasional head turns: (clock frame, length, yaw)
        while t * FPS < N:
            turns.append((int(t * FPS), trn.randint(18, 40), trn.choice((-1, 1)) * trn.uniform(0.35, 0.7))); t += trn.uniform(3, 8)
        moves = bool(m.moves)
        hide = moves and any(abs(p.x) > OFFSCREEN_X for _, _, a, b in m.moves for p in (a, b))
        smiles = any(g[0] in ("laugh", "cheer") for g in m.gests)
        lifts = any(g[0] == "shrug" for g in m.gests)
        h = j["root"].scale.x
        d = j["d"]
        for ob, _ in j["brows"]:
            ob.scale = (0, 0, 0)
        if not j.get("bean"):
            j["mouth"].scale = (1, 1, 0.14)
        closed = lambda f: f in blinks or f + 1 in blinks
        frozen = 0.0  # frames of idle clock held so far
        for f in frames:
            if any(a <= f <= b for a, b in m.freezes):
                frozen += 2 if f - 2 >= 0 else 0  # the idle clock stops while frozen
            fc = f - frozen
            t = fc / FPS
            g1 = math.sin(t * 2.1 + ph) * 0.6 + math.sin(t * 3.3 + 2 * ph) * 0.4
            g2 = math.sin(t * 1.6 + 0.7 + ph) * 0.6 + math.sin(t * 4.0 + ph) * 0.4
            hip_z = d.hip_h + 0.008 * math.sin(t * 1.7 + ph)
            spine = [0.04 + 0.015 * math.sin(t * 0.9 + ph), 0.02 * math.sin(t * 0.7 + ph), 0.0]
            head = [-0.04 + 0.03 * g2, 0.06 * math.sin(t * 0.6 + ph) + sum(
                y * blend_in(fc, a, a + n, 6) for a, n, y in turns if a - 1 <= fc <= a + n + 1), 0.08 * math.sin(t * 0.5 + 2 * ph)]
            ra, rf = (-0.1 + 0.02 * g1, 0.14, 0.0), (-0.12, 0.0, 0.0)
            la, lf = (-0.06, -0.12, 0.0), (-0.15, 0.0, 0.0)
            lift, smile = 0.0, 0.0
            yaw = m.yaw(f)
            for kind, gs, ge, ramp, tw in m.gests:
                w = blend_in(f, gs, ge, ramp)
                if w <= 0:
                    continue
                u = (f - gs) / max(1, ge - gs)
                if kind == "nod":
                    head[0] += 0.24 * w * (0.5 - 0.5 * math.cos(4 * math.pi * u))
                    continue
                if kind == "laugh":
                    bounce = abs(math.sin(t * 13 + ph))
                    head[0] += -0.3 * w - 0.08 * w * bounce
                    spine[0] += -0.05 * w + 0.03 * w * bounce
                    hip_z += 0.02 * w * bounce
                    smile += 0.9 * w
                    continue
                pd = Vector((0, -1, 0.1))
                if kind == "point" and tw is not None:
                    p = m.pos(f)
                    dv = Vector((tw.x - p.x, tw.y - p.y, 0.2))
                    dv = Matrix.Rotation(-math.radians(yaw), 3, "Z") @ dv
                    pd = dv.normalized()
                if kind == "cheer":
                    hip_z += 0.07 * w * abs(math.sin(t * 8 + ph)); smile += 0.8 * w
                for side in ("R", "L"):
                    pose = arm_pose(kind, side, j, t, pd)
                    if not pose:
                        continue
                    sh, el, lf_ = pose
                    if side == "R":
                        ra, rf = lerp3(ra, sh, w), lerp3(rf, el, w)
                    else:
                        la, lf = lerp3(la, sh, w), lerp3(lf, el, w)
                    lift = max(lift, lf_ * w)
                if kind == "shrug":
                    head[1] += 0.1 * w
            pos = m.pos(f)
            kf(j["root"], "location", f, (pos.x, pos.y, 0.0))
            kf(j["root"], "rotation_euler", f, (0, 0, math.radians(yaw)))
            if hide:
                s_ = 0.0 if abs(pos.x) > OFFSCREEN_X else h
                kf(j["root"], "scale", f, (s_, s_, s_))
            if moves:
                hip_z, ra, rf, la, lf = walk_cycle(j, f, FPS, m, hip_z, spine, ra, rf, la, lf)
            kf(j["hips"], "location", f, (0, 0, hip_z))
            kf(j["spine"], "rotation_euler", f, tuple(spine))
            kf(j["head"], "rotation_euler", f, tuple(head))
            kf(j["R"]["sh"], "rotation_euler", f, ra); kf(j["R"]["el"], "rotation_euler", f, rf)
            kf(j["L"]["sh"], "rotation_euler", f, la); kf(j["L"]["el"], "rotation_euler", f, lf)
            if lifts:
                for side in ("R", "L"):
                    kf(j[side]["sh"], "location", f, j[side]["base"] + Vector((0, 0, lift)))
            if j.get("bean"):  # extras: dot eyes that close, a mouth that smiles (held values cost no keys)
                fkey(j, "blink", f, 1.0 if closed(f) else 0.0)
                fkey(j, "msm", f, clamp(smile, -1, 1) if smiles else 0.0)
                continue
            if smiles:
                sm = clamp(smile, -1, 1)
                kf(j["mouth"], "scale", f, (1.0 * (1 + 0.45 * sm), 1, 0.14 * (1 - 0.25 * sm) + 0.35 * sm))
            if f == 0 or closed(f) or closed(f - 2) or closed(f + 2):  # key only around blinks
                for ob in j["eyes"]:
                    kf(ob, "scale", f, (1, 1, 0.12 if closed(f) else 1.0))


OFFSCREEN_X = 13.5  # extras beyond this |x| are inside the end landmarks / off screen: scaled to 0


def world_state(tm):
    t = dict(TIME)
    t.update(tm or {})
    return dict(energy=float(t["sun_energy"]), elev=float(t["sun_elevation_deg"]), azim=float(t["sun_azimuth_deg"]),
                sun=hexc(t["sun_color"]), bottom=hexc(t["sky_bottom"]), top=hexc(t["sky_top"]), amb=grey3(t["ambient"]))


def mix_state(a, b, w):
    return {k: (a[k] + (b[k] - a[k]) * w if isinstance(a[k], float) else lerp3(a[k], b[k], w)) for k in a}


def animate_world(keys, N):
    """keyframe sun, sky and ambient through world_keys (linear between a key's end and the next key's start);
    lamp bulbs glow when ambient < 0.4"""
    S = [(k.get("start", 0), k.get("end", k.get("start", 0)), world_state(k.get("time"))) for k in sorted(keys, key=lambda k: k.get("start", 0))]

    def at(f):
        cur = S[0][2]
        for i in range(1, len(S)):
            s, e, st = S[i]
            if f < s:
                break
            cur = st if f >= e else mix_state(S[i - 1][2], st, (f - s) / (e - s))
        return cur

    fs = {0, N - 1}
    for i, (s, e, _) in enumerate(S):
        fs |= {s, e}
        if i:
            fs |= set(range(s, e, 2))
    ramp, amb, sun = WORLD["ramp"], WORLD["amb"], WORLD["sun"]
    for f in sorted(x for x in fs if 0 <= x < max(N, 1)):
        st = at(f)
        kf(sun.data, "energy", f, st["energy"])
        kf(sun.data, "color", f, st["sun"])
        kf(sun, "rotation_euler", f, (math.radians(90 - st["elev"]), 0, math.radians(st["azim"])))
        kf(ramp.color_ramp.elements[0], "color", f, (*st["bottom"], 1))
        kf(ramp.color_ramp.elements[1], "color", f, (*st["top"], 1))
        kf(amb.inputs[0], "default_value", f, (*st["amb"], 1))
        if "bulb" in WORLD:
            kf(WORLD["bulb"], "default_value", f, 6.0 * clamp((0.4 - sum(st["amb"]) / 3) / 0.15))


def prop_keys(prop, N):
    """expand [[frame, scale], ...] to linear-interpolated keys: hold before the first key and after the last"""
    ks = sorted(prop["keys"])
    out = [(ks[0][0], ks[0][1])]
    for (f0, s0), (f1, s1) in zip(ks, ks[1:]):
        if s1 != s0:
            out += [(f, s0 + (s1 - s0) * (f - f0) / (f1 - f0)) for f in range(f0 + 2, f1, 2)]
        out.append((f1, s1))
    return out


# ---------------------------------------------------------------- cameras
SHOT_DEFAULTS = dict(wide=(32, 8.0), two=(40, 5.6), ots=(42, 2.8), cu=(50, 2.2), react=(50, 2.2),
                     landmark=(30, 8.0), landmark_wide=(28, 8.0), outro=(34, 5.6), crowd=(30, 8.0), overhead=(32, 11.0))


def toward(a, b, d):
    return a + (b - a).normalized() * d


def make_camera(name, start, end, p0, look, lens, p1, fstop, dof):
    c = bpy.data.objects.new(name, bpy.data.cameras.new(name))
    COL.objects.link(c)
    c.data.lens, c.data.clip_start, c.data.clip_end = lens, 0.05, 400
    tgt = empty(name + "_tgt", loc=look)
    tc = c.constraints.new("TRACK_TO")
    tc.target, tc.track_axis, tc.up_axis = tgt, "TRACK_NEGATIVE_Z", "UP_Y"
    c.data.dof.use_dof = bool(dof)
    c.data.dof.focus_object, c.data.dof.aperture_fstop = tgt, fstop
    kf(c, "location", start, Vector(p0))
    kf(c, "location", max(end, start + 1), Vector(p1))
    m = bpy.context.scene.timeline_markers.new(name, frame=start)
    m.camera = c
    return c


CLAMPED = {}  # shot id -> messages: limits the framing ran into (camera held back by the set, lens widened); resolve reports them


def is_figure(ob):
    """a cast member, extra or set figure (their meshes never block a camera)"""
    while ob is not None:
        if ob.get("base_scale") is not None:
            return True
        ob = ob.parent
    return False


def first_hit(a, b, update=True):
    """distance from a toward b to the first surface of the set or world (figures are see-through), None when the way is clear"""
    d = b - a
    if d.length < 1e-6:
        return None
    L, d = d.length, d.normalized()
    if update:
        bpy.context.view_layer.update()
    dg, o = bpy.context.evaluated_depsgraph_get(), a.copy()
    for _ in range(200):
        ok, loc, _n, _i, ob, _m = bpy.context.scene.ray_cast(dg, o, d, distance=L - (o - a).length)
        if not ok:
            return None
        if not is_figure(ob):
            return (loc - a).length
        o = loc + d * 0.02
    return None


def shot_geometry(sh, chars, layout, aspect, crowd=None):
    """-> (pos0, look, pos1, lens, fstop). Default framings per SPEC section 6."""
    typ = sh.get("type") or "two"
    if typ not in SHOT_DEFAULTS:
        warn(f"shot {sh.get('id')}: unknown type {typ!r}, using 'two'")
        typ = "two"
    lens0, f0 = SHOT_DEFAULTS[typ]
    lens, fstop = sh.get("lens") or lens0, sh.get("fstop") or f0
    cl = list(chars.values()) or [dict(pos=Vector((0, 0, 0)), head=Vector((0, 0, 1.5)), d=CLASSIC)]  # narrator-only scenes may have no cast
    me_c = chars.get(sh.get("on")) or cl[0]
    li_c = chars.get(sh.get("listener"))
    if li_c is None:
        oth = [c for c in cl if c is not me_c]
        li_c = min(oth, key=lambda c: abs(c["pos"].x - me_c["pos"].x)) if oth else None
    me = me_c["head"]
    kd = me_c["d"].kd  # the head's size relative to the classic one: close framings keep the same share of the frame
    # alone: a virtual listener in front (camera side), so cu frames the face, not the profile
    other = li_c["head"] if li_c else me + Vector((0.35, -1.2, 0))
    xs = [c["pos"].x for c in cl]
    cx, span = sum(xs) / len(xs), max(xs) - min(xs)
    sens = 36.0 if aspect >= 1 else 36.0 * aspect
    hfov_t = sens / 2 / lens  # tan(half horizontal fov)

    def dist(base):  # keep wide groups (3 people) in frame
        return max(base, (span + 1.1) / (2 * hfov_t))

    yo = Vector((0, sum(c["pos"].y for c in cl) / len(cl), 0)) if sh.get("set") and typ in ("wide", "two", "outro") else Vector((0, 0, 0))  # set_shot_geometry's depth shift

    def held(at, aim, want, base):
        """retreat distance for a camera at at(retreat) looking at aim: `want`, unless a wall of the set is in the way (then the nearest clear
        distance, never under `base`); the lens widens to keep the group in frame. -> retreat"""
        nonlocal lens
        base = max(base, (2.4 * 1.1 + 1.1) / (2 * hfov_t))  # up to 3 people (spacing 1.2 m) keep their framing as it always was: only a bigger cast is held back
        if want <= base + 1e-9:
            return want
        got = want
        for dz in (0.0, 0.3 - aim.z):  # at the head's height, and low (hedges and walls that stand below the camera but fill the bottom of a wide frame)
            a, b = aim + yo + Vector((0, 0, dz)), at(want) + yo + Vector((0, 0, dz))
            h = first_hit(a, b)
            if h is not None and h - 0.5 < (b - a).length:
                q = a + (b - a).normalized() * max(0.0, h - 0.5)
                got = min(got, max(base, -(q.y - yo.y)))
        if got >= want:
            return want
        msg = f"{typ}: camera held at {got:.1f} m instead of {want:.1f} m (the set is behind it)"
        if not sh.get("lens"):
            lens = max(14.0, min(lens, sens * got / (span + 2.5)))  # 2.5: the camera sits off to the side of the group, so more width than dist() allows
            msg += f", lens widened to {lens:.0f} mm to keep the cast in frame"
        CLAMPED.setdefault(sh.get("id"), []).append(msg)
        warn(f"shot {sh.get('id')}: {msg}")
        return got

    def x01(p, lk, pt):  # where a world point lands across a camera at p aimed at lk (0 = left edge, 1 = right edge) and its depth
        fw = (lk - p).normalized()
        rt = fw.cross(Vector((0, 0, 1))).normalized()
        v = pt - p
        dep = max(v.dot(fw), 1e-3)
        return 0.5 + 0.5 * v.dot(rt) / dep / hfov_t, dep

    push, p1 = sh.get("push"), None
    if typ == "wide":
        p0, look, dpush = Vector((cx - 4.5, -7.5, 2.3)), Vector((cx + 0.4, 0.5, 1.2)), 2.0
        p0.y = -held(lambda d: Vector((cx - 4.5, -d, 2.3)), look, dist(7.5), 7.5)
    elif typ in ("two", "outro"):
        d, hh = (4.6, 1.25) if typ == "two" else (5.5, 1.6)
        look = Vector((cx, 0.4, 1.12))
        p0 = Vector((cx + 0.15, -held(lambda r_: Vector((cx + 0.15, -r_, hh)), look, dist(d), d), hh))
        dpush = 0.3 if typ == "two" else -2.2
    elif typ == "ots":
        look, dpush = me + Vector((0, 0, -0.12 * kd)), 0.12
        back = toward(other, me, -0.62 * (li_c or me_c)["d"].kd ** 2)  # behind the listener's bigger head: clear of it
        ots_cam = lambda s_: back + Vector((0, -0.42 * kd * s_, 0.05))
        if li_c is not None and li_c["d"].ots_edge:  # swing out to the side until the foreground head covers no more of the frame than the design allows
            s_ = 1.0
            while s_ < 3.0:
                xl, dl = x01(ots_cam(s_), look, other)
                xm, _ = x01(ots_cam(s_), look, me)
                hw = 0.5 * li_c["d"].head_rx / (dl * hfov_t)
                if (xl + hw if xl < xm else 1 - (xl - hw)) <= li_c["d"].ots_edge:
                    break
                s_ += 0.1
        else:
            s_ = 1.0
        p0 = ots_cam(s_)
    elif typ in ("cu", "react"):
        look, dpush = me + Vector((0, 0, -0.2 * kd)), 0.12
        t_ = 1.55 * kd
        cu_cam = lambda t: toward(me, other, t) + Vector((0, -0.75 * kd, -0.12 * kd))
        R_, ph0 = math.hypot(t_, 0.75 * kd), math.atan2(t_, 0.75 * kd)
        # only the subject's head: swing round to the front, keeping the distance, until no neighbour's head reaches into the frame
        swing = lambda ph: (toward(me, other, R_ * math.sin(ph)) + Vector((0, -R_ * math.cos(ph), -0.12 * kd))) if ph < ph0 else cu_cam(t_)
        ph = ph0
        while ph > 0 and me_c["d"].cu_clear:
            seen = False
            for c in cl:
                if c is not me_c:
                    xc, dc = x01(swing(ph), look, c["head"])
                    hw = 0.5 * c["d"].head_rx / (dc * hfov_t)
                    seen = seen or (xc - hw < 1.04 and xc + hw > -0.04 and dc > 0.2)
            if not seen:
                break
            ph = max(0.0, ph - 0.05)
        p0 = swing(ph)
    elif typ == "crowd":  # 9 m back, 4.5 m up, on the centroid of the visible extras at the middle frame, lateral dolly
        mid = (sh["start"] + sh["end"]) // 2
        pts = [p for p in (m.pos(mid) for m in (crowd or {}).values()) if abs(p.x) < OFFSCREEN_X]
        casts = [Vector((c["pos"].x, c["pos"].y)) for c in chars.values()]
        allp = pts + casts
        cen = sum(allp, Vector((0, 0))) / len(allp) if allp else Vector((cx, 4.0))
        if casts:  # pull the aim toward the cast so it sits in the lower part of the frame
            cc = sum(casts, Vector((0, 0))) / len(casts)
            cen = cen * 0.7 + cc * 0.3
        lat = 1.5 if push is None else push
        p0, look = Vector((cen.x - lat / 2, cen.y - 9.0, 4.5)), Vector((cen.x, cen.y, 1.0))
        fw = Vector((look.x - p0.x, look.y - p0.y, 0)).normalized()
        rt = Vector((fw.y, -fw.x, 0))
        for c in chars.values():  # a cast member is fully in frame (>= 8 % margin over the dolly) or clearly out
            d = Vector((c["pos"].x - p0.x, c["pos"].y - p0.y, 0))
            depth = d.dot(fw)
            if depth < 0.5:
                continue
            hw = 0.4 / (depth * hfov_t)
            x0, x1 = d.dot(rt) / (depth * hfov_t), (d.dot(rt) - lat) / (depth * hfov_t)
            lo, hi = min(x0, x1) - hw, max(x0, x1) + hw
            if lo > 1.08 or hi < -1.08 or (lo >= -0.92 and hi <= 0.92):
                continue
            # shift the camera sideways to the nearest of: fully in, clearly out
            ctr, half = (lo + hi) / 2, (hi - lo) / 2
            if max(abs(lo), abs(hi)) < 1.6 and half < 0.92:
                sft = (ctr - max(-(0.92 - half), min(0.92 - half, ctr))) * depth * hfov_t
            else:
                sft = (lo - 1.1 if ctr > 0 else hi + 1.1) * depth * hfov_t
            p0, look = p0 + rt * sft, look + rt * sft
        p1 = p0 + Vector((lat, 0, 0))
    elif typ == "overhead":  # model-town view of the whole street
        p0, look, dpush = Vector((cx - 4.0, -6.0, 15.0)), Vector((cx, 5.0, 0.0)), 2.0
    else:  # landmark, landmark_wide
        side = (sh.get("target") or "landmark.right").split(".")[-1]
        lm = dict(LM_DEFAULT.get(side, LM_DEFAULT["right"]))
        lm.update((layout.get("landmarks") or {}).get(side) or {})
        if typ == "landmark":
            base = (li_c or me_c)["pos"]
            sg = 1 if lm["x"] > base.x else -1
            p0 = base + Vector((-sg * 0.95, -0.75, 0.55))
            hd = Vector((lm["x"] - p0.x, lm["y"] - p0.y, 0)).normalized() * 8
            look, dpush = p0 + hd + Vector((0, 0, 3.0)), 0.25
        else:
            sg = 1 if lm["x"] > cx else -1
            p0, look, dpush = Vector((cx - sg * 3.2, -3.4, 1.0)), Vector((cx + sg * 6.0, 3.2, 3.0)), 0.3
    p1 = p1 if p1 is not None else toward(p0, look, dpush if push is None else push)
    if sh.get("pos"):  # explicit world coords are used verbatim
        p0 = Vector(sh["pos"])
        look = Vector(sh["look"]) if sh.get("look") else look
        p1 = Vector(sh["pos_end"]) if sh.get("pos_end") else p0
    elif sh.get("look"):
        look = Vector(sh["look"])
    return p0, look, p1, lens, fstop


def set_shot_geometry(sh, chars, ct, cams, layout, aspect, crowd):
    """SPEC 10.2 shots of a library set: type set = the set's cam (static, or a push toward the look point); other types frame the
    cast listed in sh["cast"] where they stand at the middle frame (the camera does not follow a walk)."""
    st, mid = sh["set"], (sh["start"] + sh["end"]) // 2
    fch = {}
    for cid in sh.get("cast", []):
        if cid in chars:
            m, c = ct["ms"].get(cid), chars[cid]
            pos = Vector(m.pos(mid)) if m else c["pos"]
            z = c["d"].sit_hip if cast_pose(ct["poses"].get(cid, []), mid) == "sit" else c["d"].hip_h
            sit = cast_pose(ct["poses"].get(cid, []), mid) == "sit"
            rb, h = REST[cid], c["look"]["height"]
            fch[cid] = dict(c, pos=pos, head=pos + Vector((0, 0, (z + c["d"].head_z) * h)), yaw=m.yaw(mid) if m else c["facing"], sit=sit,
                            crown=h * (rb["hi"].z - (rb["hips_z"] - c["d"].sit_hip if sit else 0.0)))  # facing and the top of the figure (hat or hair included) at the middle frame
            fch[cid]["span"] = [Vector(m.pos(f)) if m else pos for f in (sh["start"], mid, sh["end"])]
    want = sh.get("cam") or "establish"
    cam = cams.get(st, {}).get(want)
    if cam is None and (sh["type"] == "set" or not fch and sh["type"] not in ("crowd", "overhead", "landmark", "landmark_wide")):
        if sh["type"] == "set":
            warn(f"shot {sh.get('id')}: set {st} has no cam {want!r}, using establish")
        cam = cams.get(st, {}).get("establish")
    if sh["type"] == "set" or cam is not None and not fch and sh["type"] not in ("crowd", "overhead", "landmark", "landmark_wide"):
        p0, look, lens = Vector(cam["pos"]), Vector(cam["look"]), sh.get("lens") or cam["lens"]
        if fch and (want if want in cams.get(st, {}) else "establish") in FIT_CAMS and not sh.get("pos"):  # an establishing cam keeps the cast in frame in any aspect
            p0, look, lens = fit_set_cam(sh, fch, p0, look, lens, aspect)
        p1 = toward(p0, look, sh["push"]) if sh.get("push") else p0
        return p0, look, p1, lens, sh.get("fstop") or 8.0
    p0, look, p1, lens, fstop = shot_geometry(sh, fch, layout, aspect, crowd if st == "street" else None)
    if fch and sh["type"] in ("wide", "two", "outro"):  # the v2 framings assume the group stands at y = 0: follow the group's depth
        dy = sum(c["pos"].y for c in fch.values()) / len(fch)
        p0, look, p1 = (v + Vector((0, dy, 0)) for v in (p0, look, p1))
    if st != "street" and fch and not sh.get("pos") and not sh.get("frame") and sh["type"] in ("wide", "two", "outro") and cam is not None:
        bpy.context.view_layer.update()  # the typed framings stand 5 to 8 m off to one side: in a closed set that can be outside a wall, with the cast hidden behind it
        if any((h := first_hit(p0, c["head"], update=False)) is not None and h < (c["head"] - p0).length - 0.3 for c in fch.values()):
            cam_warn(f"shot {sh['id']}: {sh['type']}: the camera stood outside the set (a wall between it and the cast); using the set's establish cam, fitted to the cast")
            CAM_INFO[sh["id"]] = dict(CAM_INFO.get(sh["id"], {}), fallback="set cam: the typed framing stood behind a wall of the set")
            p0, look, lens = fit_set_cam(sh, fch, Vector(cam["pos"]), Vector(cam["look"]), sh.get("lens") or cam["lens"], aspect)
            return p0, look, toward(p0, look, sh["push"]) if sh.get("push") else p0, lens, fstop
    if st != "street" and fch and not sh.get("pos") and not sh.get("frame") and sh["type"] in FACE_LIMIT:  # a street shot keeps its framing as it always was; a `frame` shot is solved later
        was = (p0, look)
        p0, look, lens = face_side(sh, fch, p0, look, lens, aspect)
        if (p0, look) != was:
            p1 = toward(p0, look, sh["push"] if sh.get("push") is not None else dict(two=0.3).get(sh["type"], 0.12))
    return p0, look, p1, lens, fstop


# ---------------------------------------------------------------- typed shots and set cams in a library set: the face side and the aspect (SPEC 10.2, 11.9)
FACE_LIMIT = dict(cu=45.0, react=45.0, ots=60.0, two=100.0)  # degrees a typed shot's camera may sit round from the front of the face (two: of the worst face)
CU_HEADROOM = 0.08  # share of the frame a set cu / react keeps above the crown (hat or hair included)
FIT_CAMS = ("establish", "wide")  # the set cams that are reframed so the cast present stays in frame
FIT_FLOOR = dict(vertical=0.20, horizontal=0.10)  # the figures' height as a share of the frame a fitted set cam tightens to when the set lets it
FIT_MARGIN = (0.04, 0.03)  # share of the frame kept clear left/right and top/bottom of the cast
TWO_FLOOR = 0.30  # a vertical `two` stacks the pair in depth until the figures stand at least this tall in the frame, when the room allows it
TWO_FACE = 75.0  # ... and neither face is turned further than this from the camera
LENS_MIN, LENS_TIGHT = 14.0, 85.0  # the widest lens a fitted cam is widened to, the longest it is tightened to


def face_off(c, q, pos=None):
    """degrees between the way figure `c` faces at the middle frame and the direction from it to the point q"""
    f, v = Vector((math.sin(math.radians(c["yaw"])), -math.cos(math.radians(c["yaw"])))), xy(q) - xy(pos if pos is not None else c["pos"])
    return 0.0 if v.length < 1e-6 else math.degrees(math.acos(max(-1.0, min(1.0, f.dot(v.normalized())))))


def cam_spot(q, pivot, aims):
    """-> (camera position, factor) for the spot q round `pivot`, pulled in toward the pivot (factor < 1) until the view to every aim point is clear of the set
    and the camera is not in a wall or prop; None when no such spot exists (never nearer than 0.9 m)"""
    R = (xy(q) - xy(pivot)).length
    for k in (1.0, 0.85, 0.7, 0.55):
        if R * k < 0.9:
            break
        c = Vector((pivot.x + (q.x - pivot.x) * k, pivot.y + (q.y - pivot.y) * k, q.z))
        blocked = any((h := first_hit(c, a, update=False)) is not None and h < (a - c).length - 0.05 for a in aims)
        inside = any(first_hit(c, c + d * 0.25, update=False) is not None for d in (Vector((1, 0, 0)), Vector((-1, 0, 0)), Vector((0, 1, 0)), Vector((0, -1, 0)), Vector((0, 0, 1))))
        if not blocked and not inside:
            return c, k
    return None


def turn_camera(subs, pivot, p0, limit, rmin=0.0, others=()):
    """the camera spot nearest p0, round `pivot` at p0's distance (at least `rmin`), from which no face of `subs` is turned further than `limit` degrees and no
    figure of `others` stands within 0.55 m of the camera; (p0, 1.0, None) when p0 is already such a spot. -> (position, distance factor, problem text or None)"""
    worst = lambda q: max(face_off(c, q) for c in subs)
    crowded = lambda q: any((xy(q) - xy(o["pos"])).length < 0.55 for o in others)
    a0, R0 = math.atan2(p0.y - pivot.y, p0.x - pivot.x), (xy(p0) - xy(pivot)).length
    if worst(p0) <= limit and R0 >= 0.9 * rmin and not crowded(p0):
        return p0, 1.0, None
    R = max(R0, rmin)
    aims = [c["head"] for c in subs] + [c["head"] - Vector((0, 0, 0.45)) for c in subs]
    bpy.context.view_layer.update()
    for k in range(0, 37):
        for sg in ((1,) if k == 0 else (1, -1)):
            a = a0 + sg * math.radians(5 * k)
            q = Vector((pivot.x + R * math.cos(a), pivot.y + R * math.sin(a), p0.z))
            if worst(q) <= limit * 0.9 and not crowded(q) and (spot := cam_spot(q, pivot, aims)):  # a margin: land well inside the limit, not on it
                return spot[0], spot[1], None
    return p0, 1.0, f"no camera position within {limit:.0f} degrees of the front of the face is clear of the set and of the other figures"


def two_depth(sh, fch, p0, look, lens, aspect):
    """A `two` in a vertical frame cannot hold two figures large side by side: the width is a little over half the height. The camera is turned round the pair
    (toward the line between them, so one stands in front of the other, over-the-shoulder-like but with both faces turned to the lens) to the smallest angle
    from the old camera at which the pair stands TWO_FLOOR tall in the frame (or the largest it can be), neither face turned more than TWO_FACE from the lens
    and the camera clear of the set. A pair that already reads is left as it is. -> (p0, look, lens) or None when nothing better exists"""
    subs = list(fch.values())
    pts = [q for c in subs for q in box_corners(Vector((c["pos"].x - 0.35, c["pos"].y - 0.3, 0.0)), Vector((c["pos"].x + 0.35, c["pos"].y + 0.3, c["crown"])))]
    worst = lambda q: max(face_off(c, q) for c in subs)
    b = box_in(p0, look, lens, pts, aspect)
    mx, my = FIT_MARGIN
    if b and b[0] >= mx and b[2] <= 1 - mx and b[3] - b[1] >= TWO_FLOOR and worst(p0) <= TWO_FACE:
        return None
    fr = camera.STYLE_CAMERA["frame"]
    ln, want, head = sh.get("lens") or SHOT_DEFAULTS["two"][0], fr["share"]["wide"], fr["headroom"]["wide"]
    C = Vector((sum(c["pos"].x for c in subs) / len(subs), sum(c["pos"].y for c in subs) / len(subs), 0.0))
    zh, aims = sum(c["head"].z for c in subs) / len(subs), [c["head"] for c in subs] + [c["head"] - Vector((0, 0, 0.45)) for c in subs]
    az0 = math.degrees(math.atan2(p0.x - C.x, -(p0.y - C.y)))
    bpy.context.view_layer.update()
    best = None
    for k in range(0, 33):
        for dz in ((0.0,) if k == 0 else (1.0, -1.0)):
            az = az0 + dz * 5 * k
            u = Vector((math.sin(math.radians(az)), -math.cos(math.radians(az)), 0.0))
            sol, eff, _rel = fit_solve(pts, C, zh, u, 0.0, 0.0, ln, aspect, want, head, 0.5, mx)
            if not sol or not 0.6 <= sol["D"] <= 40 or worst(sol["P"]) > TWO_FACE:
                continue
            spot = cam_spot(sol["P"], C, aims)
            if not spot or spot[1] < 1.0:
                continue
            key = (min(eff["share"], want * 0.97), -k)  # the first angle that reaches the wanted share; else the largest share
            if best is None or key > best[0]:
                best = (key, sol, eff, az, worst(sol["P"]))
        if best and best[0][0] >= want * 0.97:
            break
    if best is None:
        cam_warn(f"shot {sh['id']}: two: no camera position in the vertical frame keeps both faces within {TWO_FACE:.0f} degrees and clear of the set; left as built")
        return None
    _, sol, eff, az, wf = best
    if b and eff["share"] < (b[3] - b[1]) * 1.1 and worst(p0) <= TWO_FACE:  # no better than the camera it has: keep that one, say why it stays small
        relaxed = f"the room leaves no angle that holds both figures larger than {b[3] - b[1]:.2f} of the frame height with both faces turned to the camera"
        CAM_INFO[sh["id"]] = dict(CAM_INFO.get(sh["id"], {}), depth=dict(acted=False, share=round(b[3] - b[1], 4), floor=TWO_FLOOR, relaxed=relaxed))
        cam_warn(f"shot {sh['id']}: two: {relaxed}")
        return None
    info = dict(acted=True, azimuth_deg=round(az, 1), share=round(eff["share"], 4), floor=TWO_FLOOR, worst_face_deg=round(wf, 1), floor_met=eff["share"] >= TWO_FLOOR - 1e-3,
                reason="vertical frame: the pair is stacked in depth so both stand tall in the narrow frame")
    if not info["floor_met"]:
        info["relaxed"] = f"share {want:.2f} -> {eff['share']:.2f}: the room leaves no angle that holds both figures larger with both faces turned to the camera"
        cam_warn(f"shot {sh['id']}: two: {info['relaxed']}")
    CAM_INFO[sh["id"]] = dict(CAM_INFO.get(sh["id"], {}), depth=info)
    return sol["P"], sol["A"], ln


def face_side(sh, fch, p0, look, lens, aspect):
    """cu / react / ots / two in a library set: the camera sits where the subject's face reads, never outside a wall or in furniture (the figure's facing and
    the set's walls are known only here); a set cu / react also frames the whole head. Moves nothing that already reads. -> (p0, look, lens)"""
    typ, info = sh["type"], {}
    if typ == "two" and aspect < 1 and len(fch) >= 2:
        got = two_depth(sh, fch, p0, look, lens, aspect)
        if got:
            return got
    on = fch.get(sh.get("on")) or next(iter(fch.values()))
    subs, pivot = ([on], on["head"]) if typ != "two" else (list(fch.values()), sum((c["head"] for c in fch.values()), Vector((0, 0, 0))) / len(fch))
    close = typ in ("cu", "react")  # the legacy close-up stands 1.7 head-radii-scaled metres off along the line to the listener: on the listener when they are close, 0.8 m from the subject when they stand behind
    q, k, why = turn_camera(subs, pivot, p0, FACE_LIMIT[typ], math.hypot(1.55, 0.75) * on["d"].kd if close else 0.0, [c for c in fch.values() if c is not on] if close else ())
    if q is not p0:
        info["face"] = dict(acted=True, from_deg=round(max(face_off(c, p0) for c in subs), 1), to_deg=round(max(face_off(c, q) for c in subs), 1),
                            distance_m=[round((xy(p0) - xy(pivot)).length, 2), round((xy(q) - xy(pivot)).length, 2)])
        p0 = q
        if k < 1.0 and not sh.get("lens"):
            lens *= k  # nearer to the subject: the lens narrows with it, the size stays
            info["face"]["pulled_in"] = round(k, 2)
    if why:
        info["face"] = dict(acted=False, problem=why)
        if typ != "two":
            cam_warn(f"shot {sh['id']}: {why}")
    if typ in ("cu", "react"):  # the crown (hat or hair) inside the frame with CU_HEADROOM above it
        top, z0 = Vector((on["pos"].x, on["pos"].y, on["crown"])), look.z
        for _ in range(4):  # raise the aim until the crown projects CU_HEADROOM below the top edge (exact projection, a few rounds)
            v = project(p0, look_basis(p0, look), lens, aspect, top)
            if v is None or abs(v[1] - CU_HEADROOM) < 2e-3 or v[1] > CU_HEADROOM and look.z <= z0:
                break
            look = Vector((look.x, look.y, look.z + (CU_HEADROOM - v[1]) * v[2] * sensor(aspect)[1] / lens))
        if look.z > z0 + 1e-6:
            info["head"] = dict(acted=True, aim_raised_m=round(look.z - z0, 3))
    if info:
        CAM_INFO[sh["id"]] = info
    return p0, look, lens


def box_in(P, A, lens, pts, aspect):
    """(x0, y0, x1, y1) of world points `pts` seen from P aiming at A (frame coordinates, y down); None when one is behind the camera"""
    basis, uv = look_basis(P, A), None
    uv = [project(P, basis, lens, aspect, q) for q in pts]
    if any(v is None for v in uv):
        return None
    return min(v[0] for v in uv), min(v[1] for v in uv), max(v[0] for v in uv), max(v[1] for v in uv)


def recentre(P, A, lens, pts, aspect, vertical):
    """pan (and, with `vertical`, tilt) the aim until the box of `pts` is centred; -> (aim, box) or (A, None)"""
    sw, shh = sensor(aspect)
    for _ in range(6):
        b = box_in(P, A, lens, pts, aspect)
        if b is None:
            return A, None
        r, u, f = look_basis(P, A)
        dep = max(sum((q - P).dot(f) for q in pts) / len(pts), 0.1)
        dx, dy = (b[0] + b[2]) / 2 - 0.5, (0.5 - (b[1] + b[3]) / 2) if vertical else 0.0
        if abs(dx) < 1e-3 and abs(dy) < 1e-3:
            break
        A = A + r * (dx * dep * sw / lens) + u * (dy * dep * shh / lens)
    return A, box_in(P, A, lens, pts, aspect)


def fit_set_cam(sh, fch, p0, look, lens, aspect):
    """An establishing set cam (establish, wide) is built for one aspect and one cast spot; the cast present at the start, middle and end of the shot are the
    subjects that must be in it. When one is out of frame the camera pans, backs off (as far as the set lets it) and then widens its lens until the cast is
    inside with FIT_MARGIN; when the cast stands smaller than FIT_FLOOR it moves in until it does not (or the cast would leave the frame). A cam that
    already holds the cast is left as it is. What could not be done goes to resolved.json framing.fit and the warnings. -> (p0, look, lens)"""
    vert = aspect < 1
    floor = FIT_FLOOR["vertical" if vert else "horizontal"]
    fw = Vector((look.x - p0.x, look.y - p0.y, 0.0)).normalized()
    rt = fw.cross(Vector((0, 0, 1)))
    pts = [Vector((p.x, p.y, z)) + rt * k for c in fch.values() for p in c["span"] for z in (0.0, c["crown"]) for k in (-0.35, 0.35)]
    pts += [Vector((p.x, p.y, 0.0)) + Vector((math.sin(math.radians(c["yaw"])), -math.cos(math.radians(c["yaw"])), 0.0)) * 0.6 + rt * k
            for c in fch.values() if c["sit"] for p in c["span"] for k in (-0.2, 0.2)]  # a seated figure's feet stretch out in front of it
    mx, my = FIT_MARGIN
    inside = lambda b, m=(mx, my): b is not None and b[0] >= m[0] and b[2] <= 1 - m[0] and b[1] >= m[1] and b[3] <= 1 - m[1]
    bpy.context.view_layer.update()
    b0 = box_in(p0, look, lens, pts, aspect)
    share0 = round(b0[3] - b0[1], 4) if b0 else 0.0
    held = inside(b0, (0.0, 0.0))  # a cam that holds the cast inside its frame edges is left as built, even with less than the margin to spare
    if held and share0 >= floor:
        return p0, look, lens
    free = lambda t: abs(t) < 1e-9 or (first_hit(p0, p0 - fw * t, update=False) or 1e9) > abs(t) + 0.6  # t metres back (forward when negative): nothing within 0.6 m of the way

    def attempt(t, ln):
        P = p0 - fw * t
        A, b = recentre(P, look, ln, pts, aspect, False)
        if b is not None and not inside(b):  # still out: tilt as well (the legacy pitch is kept whenever it holds the cast)
            A, b = recentre(P, A, ln, pts, aspect, True)
        return P, A, b

    got = None
    if not held:  # back off first, then widen the lens
        ts = [0.25 * i for i in range(0, 49) if free(0.25 * i)]
        lns = [lens] if sh.get("lens") else [lens] + [x for x in (28, 24, 20, 17, LENS_MIN) if x < lens]
        for ln in lns:
            got = next(((P, A, b, t, ln) for t in ts for P, A, b in [attempt(t, ln)] if inside(b)), None)
            if got:
                break
    else:
        got = (p0, look, b0, 0.0, lens)
    if got and got[2][3] - got[2][1] < floor:  # inside but small: tighten (a longer lens; the camera moves in instead when the shot fixes the lens) while the cast stays inside
        best, P0, t0, ln0 = got, got[0], got[3], got[4]
        for i in range(0, 40):
            if sh.get("lens"):
                t, ln = t0 - 0.1 * (i + 1), ln0
                if not free(t) or min((xy(p0 - fw * t) - xy(q)).length for q in pts) < 1.5:
                    break
            else:
                t, ln = t0, min(LENS_TIGHT, ln0 * floor * 1.01 / max(got[2][3] - got[2][1], 1e-3) * 0.95 ** i)
            P, A, bb = attempt(t, ln)
            if inside(bb) and bb[3] - bb[1] > best[2][3] - best[2][1]:
                best = (P, A, bb, t, ln)
                if bb[3] - bb[1] >= floor:
                    break
            elif not sh.get("lens") and inside(bb):
                break
        got = best
    info = dict(acted=True, share_before=share0, floor=floor)
    if got is None or not inside(got[2]):
        out = [c for c in fch if (b := box_in(p0, look, lens, [Vector((c_.x, c_.y, z)) for c_ in fch[c]["span"] for z in (0.0, fch[c]["crown"])], aspect)) is None or not inside(b)]
        info.update(acted=False, uncovered=out or sorted(fch), problem="the set leaves no camera position that holds the whole cast")
        CAM_INFO[sh["id"]] = dict(CAM_INFO.get(sh["id"], {}), fit=info)
        cam_warn(f"shot {sh['id']}: {sh.get('cam') or 'establish'} cam cannot hold {', '.join(info['uncovered'])} in frame in this aspect; left as built")
        return p0, look, lens
    P, A, b, t, ln = got
    info.update(back_m=round(t, 2), lens=round(ln, 1), share_after=round(b[3] - b[1], 4), met_floor=b[3] - b[1] >= floor - 1e-3)
    if not info["met_floor"]:
        info["problem"] = "the cast cannot be held larger in this set" if b[3] - b[1] < floor else None
    CAM_INFO[sh["id"]] = dict(CAM_INFO.get(sh["id"], {}), fit=info)
    return P, A, ln


# ---------------------------------------------------------------- camera moves, framing by intent, composition (SPEC 11.9)
# Sizes come from the built objects (rest-pose bounds measured on the characters right after they are built, the head empty, the parts of the sets),
# never from the body constants, so every figure size and every set works.
CAM_INFO, CAM_WARN, REST, SET_PARTS = {}, [], {}, {}  # shot id -> what the solver did; warnings for resolved.json; cast id -> rest bounds; set id -> {part: object}
SIZE_OF_TYPE = dict(wide="wide", two="wide", outro="wide", ots="medium", cu="close", react="close")  # mirror of stickman_shorts/camera.py: the size a typed shot is measured against
EASES = {"linear": lambda u: u, "in": lambda u: u * u, "out": lambda u: 1 - (1 - u) ** 2, "in_out": ease}


def cam_warn(msg):
    warn(msg)
    CAM_WARN.append(msg)


def rest_bounds(chars):
    """measure every character at rest, before any animation: local (root space, unscaled) bounds of all its meshes, the head centre and radius, the hip joint
    height. Run once, right after the characters are built."""
    bpy.context.view_layer.update()
    for cid, c in chars.items():
        j = c["j"]
        inv = j["root"].matrix_world.inverted()
        pts = [inv @ (o.matrix_world @ k) for o in j["root"].children_recursive if o.type == "MESH" for k in hull_points(o)]
        REST[cid] = dict(lo=Vector(tuple(min(p[i] for p in pts) for i in range(3))), hi=Vector(tuple(max(p[i] for p in pts) for i in range(3))),
                         head=inv @ j["head"].matrix_world.translation, head_r=head_radius(j["head"], inv), hips_z=j["hips"].location.z, pts=pts)


def xy(p):
    return Vector((p[0], p[1]))


def head_radius(head, inv):
    """half the height of the head volume, from the head empty's own mesh children (root space, unscaled). The skull is the child that is centred on the head
    joint (a hat, hair or glasses sit off-centre; eyes, brows and the mouth are small), the largest such by volume; with no centred child, the largest child."""
    c0, best = inv @ head.matrix_world.translation, None
    for o in head.children:
        pts = [inv @ (o.matrix_world @ k) for k in hull_points(o)] if o.type == "MESH" else []
        if not pts:
            continue
        lo, hi = (Vector(tuple(f(p[i] for p in pts) for i in range(3))) for f in (min, max))
        size = hi - lo
        key = ((lo + hi) / 2 - c0).length <= 0.15 * max(size), size.x * size.y * size.z
        if best is None or key > best[0]:
            best = key, size.z / 2
    return best[1] if best else 0.0


def subtree(ob):
    return [ob] + list(ob.children_recursive)


def box_corners(lo, hi):
    return [Vector((x, y, z)) for x in (lo.x, hi.x) for y in (lo.y, hi.y) for z in (lo.z, hi.z)]


def subject_of(ref, chars, ct, mid, region):
    """a framing subject at frame `mid` -> dict(ref, corners (the framed region's box, world), top, head, chest, own (object names), facing (xy), pos) or None.
    A cast id: the rest-pose box of the figure at its place and facing at `mid`, cut to its top `region` share. `<set id>.<part>` / `landmark.<side>`: the
    evaluated bounds of the part and everything under it."""
    if ref in chars:
        c, m = chars[ref], ct["ms"].get(ref)
        if c["j"]["root"].matrix_world.to_scale().x < 1e-3:
            return None
        p, yaw, h, rb = (m.pos(mid) if m else c["pos"]), (m.yaw(mid) if m else c["facing"]), c["look"]["height"], REST[ref]
        M = Matrix.Translation(Vector((p[0], p[1], 0.0))) @ Matrix.Rotation(math.radians(yaw), 4, "Z") @ Matrix.Diagonal((h, h, h, 1))
        lo, hi, head = rb["lo"].copy(), rb["hi"].copy(), rb["head"].copy()
        if cast_pose(ct["poses"].get(ref, []), mid) == "sit":
            hi.z -= rb["hips_z"] - SIT_HIP
            head.z -= rb["hips_z"] - SIT_HIP
        zs = rb["hi"].z - region * (rb["hi"].z - lo.z)  # the slab's width comes from the rest-pose hull points inside it (head and shoulders, not the hips)
        sl = [q for q in rb["pts"] if q.z >= zs - 1e-6] or rb["pts"]
        flo, fhi = Vector((min(q.x for q in sl), min(q.y for q in sl), hi.z - region * (hi.z - lo.z))), Vector((max(q.x for q in sl), max(q.y for q in sl), hi.z))
        fx = M.to_3x3() @ Vector((0, -1, 0))
        return dict(ref=ref, corners=[M @ q for q in box_corners(flo, fhi)], top=(M @ Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, hi.z))).z, head=M @ head,
                    chest=M @ Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z + 0.72 * (hi.z - lo.z))), own={o.name for o in subtree(c["j"]["root"])},
                    facing=Vector((fx.x, fx.y)), pos=Vector((p[0], p[1], 0.0)))
    st, _, part = ref.partition(".")
    if st == "landmark":
        st, part = "street", "landmark_" + part
    ob = SET_PARTS.get(st, {}).get(part)
    if ob is None:
        return None
    pts = [o.matrix_world @ k for o in subtree(ob) if o.type == "MESH" for k in hull_points(o)]
    if not pts:
        return None
    lo, hi = Vector(tuple(min(p[i] for p in pts) for i in range(3))), Vector(tuple(max(p[i] for p in pts) for i in range(3)))
    mid_xy = ((lo.x + hi.x) / 2, (lo.y + hi.y) / 2)
    return dict(ref=ref, corners=box_corners(lo, hi), top=hi.z, head=Vector((*mid_xy, hi.z)), chest=Vector((*mid_xy, (lo.z + hi.z) / 2)),
                own={o.name for o in subtree(ob)}, facing=Vector((0, -1)), pos=Vector((*mid_xy, 0.0)))


def look_basis(P, A):
    """(right, up, forward) of a level camera (no roll) at P aiming at A"""
    f = (A - P).normalized()
    r = f.cross(Vector((0, 0, 1)))
    r = r.normalized() if r.length > 1e-6 else Vector((1, 0, 0))
    return r, r.cross(f), f


def sensor(aspect):
    sw = 36.0 if aspect >= 1 else 36.0 * aspect  # sensor fit auto: 36 mm along the longer side
    return sw, sw / aspect


def project(P, basis, lens, aspect, q):
    """world point -> (x, y down, depth), frame coordinates 0..1 as project_box reports them; None behind the camera"""
    r, u, f = basis
    d = q - P
    z = d.dot(f)
    if z < 1e-4:
        return None
    sw, sh = sensor(aspect)
    return 0.5 + d.dot(r) / z * lens / sw, 0.5 - d.dot(u) / z * lens / sh, z


def solve_camera(pts, C, zh, u, angle, lift, lens, aspect, share_t, headroom, xt):
    """camera on the horizontal line from C along u at the solved distance, at the head height `zh` plus the elevation `angle` and `lift`, aimed so the
    projection of the corner points `pts` has height share_t, top edge at `headroom` and centre x at xt. Fixed-point iteration on the exact projection
    (no small-angle formulas) -> dict(P, A, D, share, headroom, x, width) or None when it does not settle."""
    sw, sh = sensor(aspect)
    zs = [q.z for q in pts]
    A = Vector((sum(q.x for q in pts) / len(pts), sum(q.y for q in pts) / len(pts), (max(zs) + min(zs)) / 2))
    D = max((max(zs) - min(zs)) * lens / (sh * share_t), 0.05)
    for _ in range(60):
        P = Vector((C.x + u.x * D, C.y + u.y * D, zh + D * math.tan(math.radians(angle)) + lift))
        basis = look_basis(P, A)
        uv = [project(P, basis, lens, aspect, q) for q in pts]
        if any(v is None for v in uv):
            D *= 1.3
            continue
        x0, x1, y0, y1 = min(v[0] for v in uv), max(v[0] for v in uv), min(v[1] for v in uv), max(v[1] for v in uv)
        sh_now, xc = y1 - y0, (x0 + x1) / 2
        if abs(sh_now / share_t - 1) < 2e-4 and abs(y0 - headroom) < 2e-4 and abs(xc - xt) < 2e-4:
            return dict(P=P, A=A, D=D, share=sh_now, headroom=y0, x=xc, width=x1 - x0)
        depth = sum(v[2] for v in uv) / len(uv)
        A = A + basis[0] * ((xc - xt) * depth * sw / lens) + basis[1] * ((headroom - y0) * depth * sh / lens)
        D *= sh_now / share_t
    return None


def ray_blocked(scn, dg, P, target, own):
    """True when something that is not part of the subject lies between P and target"""
    d = target - P
    L = d.length
    hit = scn.ray_cast(dg, P, d / L, distance=max(L - 0.02, 0.01))
    return bool(hit[0]) and hit[4].name not in own


def fit_solve(pts, C, zh, u, ang, lift, lens, aspect, share, headroom, xt, mg):
    """solve_camera, then keep the framed region inside the frame with margin `mg` (frame shares) on the left, right and top: first shift the subject toward
    the centre, then, when the region is wider than the frame less both margins, lower the share. -> (solution or None, effective {share, headroom, x,
    changed: [names]}, [what was relaxed, as text])"""
    eff = dict(share=share, headroom=max(headroom, mg), x=xt)
    sol = solve_camera(pts, C, zh, u, ang, lift, lens, aspect, eff["share"], eff["headroom"], eff["x"])
    for _ in range(6):
        if not sol:
            break
        w = sol["width"]
        if w > 1 - 2 * mg:
            new = dict(eff, share=eff["share"] * (1 - 2 * mg) / w * 0.995, x=0.5)
        else:
            new = dict(eff, x=min(max(eff["x"], mg + w / 2 + 1e-3), 1 - mg - w / 2 - 1e-3))
        if abs(new["x"] - eff["x"]) < 1e-4 and abs(new["share"] - eff["share"]) < 1e-5:
            break
        eff = new
        sol = solve_camera(pts, C, zh, u, ang, lift, lens, aspect, eff["share"], eff["headroom"], eff["x"])
    asked = dict(share=share, headroom=headroom, x=xt)
    eff["changed"] = [k for k in asked if abs(eff[k] - asked[k]) > 1e-3]
    return sol, eff, [f"{k} {asked[k]:.3f} -> {eff[k]:.3f}" for k in eff["changed"]]


def in_geometry(scn, dg, P, own):
    """True when the camera position touches geometry that is not the subject: something within 0.25 m to the sides or above"""
    for d in (Vector((1, 0, 0)), Vector((-1, 0, 0)), Vector((0, 1, 0)), Vector((0, -1, 0)), Vector((0, 0, 1))):
        hit = scn.ray_cast(dg, P, d, distance=0.25)
        if hit[0] and hit[4].name not in own:
            return True
    return False


def frame_solve(sh, fr, style, base, chars, ct, cams, aspect, scn, rules):
    """SPEC 11.9 framing by intent: -> (p0, look, lens, info). `base` is the shot's static framing (the fallback)."""
    mid = (sh["start"] + sh["end"]) // 2
    scn.frame_set(mid)
    size = fr["size"]
    share_t, headroom = fr.get("subject_share", style["share"][size]), fr.get("headroom", style["headroom"][size])
    lens = fr.get("lens") or sh.get("lens") or style["lens"][size]
    info = dict(size=size, lens=lens, subjects=fr["subjects"], solved=False, warnings=[])
    floor = rules.get("subject_floor", 0)
    if floor and share_t < floor * style["share"][size]:
        info["floor"] = dict(acted=True, from_share=share_t, to_share=round(floor * style["share"][size], 4))
        share_t = floor * style["share"][size]
    info["targets"] = dict(share=share_t, headroom=headroom, x=None)
    subs = [s for s in (subject_of(r, chars, ct, mid, style["region"][size]) for r in fr["subjects"]) if s]
    fail = lambda why: (cam_warn(f"shot {sh['id']}: frame not solved ({why}); falling back"), info.update(warnings=info["warnings"] + [why]))
    if len(subs) < len(fr["subjects"]):
        fail("a subject is hidden or unknown at the middle frame")
        return None, info
    pts = [q for s in subs for q in s["corners"]]
    C = Vector((sum(s["pos"].x for s in subs) / len(subs), sum(s["pos"].y for s in subs) / len(subs), 0.0))
    zh = sum(s["head"].z for s in subs) / len(subs)
    frm = fr.get("from", "facing")
    cam = cams.get(sh.get("set", "street"), {}).get(frm) if frm != "facing" else None
    if cam is not None:
        u, lim = Vector((cam["pos"].x - C.x, cam["pos"].y - C.y, 0.0)).normalized(), 180.0
    else:
        if frm != "facing":
            cam_warn(f"shot {sh['id']}: frame.from {frm!r} is not a cam of set {sh.get('set', 'street')}, using the facing")
        fv = sum((s["facing"] for s in subs), Vector((0, 0)))
        fv = fv.normalized() if fv.length > 0.3 else Vector((0, -1))
        u, lim = Vector((fv.x, fv.y, 0.0)), style["facing_limit"]
    az0 = math.degrees(math.atan2(u.x, -u.y))
    az0 = max(-lim, min(lim, az0))
    ng = style["nudge"]
    dirv = subs[0]["facing"]
    m = ct["ms"].get(subs[0]["ref"]) if len(subs) == 1 else None
    if m and (xy(m.pos(sh["end"])) - xy(m.pos(sh["start"]))).length > 0.3:
        dirv = xy(m.pos(sh["end"])) - xy(m.pos(sh["start"]))  # walking: the way it travels, not the way it faces
    dg = bpy.context.evaluated_depsgraph_get()
    own = set().union(*(s["own"] for s in subs))
    tried, best, why = [], None, dict(unsolved=0, blocked=0, inside=0)
    yaws = [0.0] + [k * ng["step"] * sg for k in range(1, int(ng["yaw"] // ng["step"]) + 1) for sg in (1, -1)]
    for lift in (0.0, ng["lift"] / 2, ng["lift"]):
        for dy in yaws:
            az = math.radians(az0 + dy)
            uu = Vector((math.sin(az), -math.cos(az), 0.0))
            right_h = (-uu).cross(Vector((0, 0, 1)))  # the camera looks along -uu: its right is (-uu) x Z
            dn = Vector((dirv.x, dirv.y, 0.0)).normalized() if dirv.length > 1e-6 else dirv
            sgn = 0.0 if dirv.length < 1e-6 or abs(dn.dot(right_h)) < 0.2 else (1.0 if dn.dot(right_h) > 0 else -1.0)  # +1: faces or walks toward frame right
            xt = style["side"][fr.get("side", "center")] - fr.get("lead", 0.0) * sgn
            info["targets"]["x"] = xt
            ang = style["angle"][fr.get("angle", "eye")]
            sol, eff, rel = fit_solve(pts, C, zh, uu, ang, lift, lens, aspect, share_t, headroom, xt, style.get("margin", 0.04))
            if sol and not style["distance"]["min"] <= sol["D"] <= style["distance"]["max"]:
                sol = None
            tried.append((dy, lift, bool(sol)))
            if not sol:
                why["unsolved"] += 1
                continue
            best = best or (sol, dy, lift)
            blocked = any(ray_blocked(scn, dg, sol["P"], t, own) for s in subs for t in (s["head"], s["chest"]))
            inside = in_geometry(scn, dg, sol["P"], own)
            why["blocked"] += blocked
            why["inside"] += inside and not blocked
            if not blocked and not inside:
                if rel:
                    cam_warn(f"shot {sh['id']}: kept the framed region inside the frame (margin {style['margin']}): " + "; ".join(rel))
                info.update(effective=eff, relaxed=rel, relaxed_share="share" in eff["changed"], margin=style.get("margin", 0.04), solved=True, tried=dict(why, candidates=len(tried)), nudge=dict(yaw=round(dy, 2), lift=round(lift, 3)), distance=round(sol["D"], 3), azimuth_deg=round(az0 + dy, 2))
                return (sol["P"], sol["A"], lens), info
    info["tried"] = dict(why, candidates=len(tried))
    fail("no clear view within the nudge limits" if best else "the distance limits or the lens cannot meet the share and headroom")
    return None, info


def nearest_cam(sh, cams, P):
    c = cams.get(sh.get("set", "street"), {})
    return min(c.values(), key=lambda k: (k["pos"] - P).length) if c else None


def share_of(subs, P, A, lens, aspect):
    """projected height share of the subjects' region boxes seen from P aiming at A"""
    basis = look_basis(P, A)
    uv = [project(P, basis, lens, aspect, q) for s in subs for q in s["corners"]]
    uv = [v for v in uv if v]
    return max(v[1] for v in uv) - min(v[1] for v in uv) if uv else 0.0


def shot_camera(sh, geo, chars, ct, cams, aspect, scn, scene):
    """-> (p0, look, p1, lens, fstop): the shot's geometry with the `frame` solve (or the subject floor on a typed shot) applied and shot_rules.separation
    on the f-stop. Shots that use none of these come back untouched."""
    p0, look, p1, lens, fstop = geo
    st = scene.get("style") or {}
    rules, fs, fr = st.get("rules") or {}, st.get("frame"), sh.get("frame")
    info = None
    if fr:
        sol, info = frame_solve(sh, fr, fr["style"], geo, chars, ct, cams, aspect, scn, rules)
        if sol:
            p0, look, lens = sol
            p1 = p0
        else:
            cam = nearest_cam(sh, cams, p0)
            if cam is not None and sh.get("type") != "set":
                p0, look, lens, p1 = cam["pos"], cam["look"], sh.get("lens") or cam["lens"], cam["pos"]
                info["fallback"] = "set cam"
            else:
                info["fallback"] = "static framing"
    elif rules.get("subject_floor") and sh.get("type") in SIZE_OF_TYPE and (sh.get("on") or sh.get("cast") or chars):
        mid = (sh["start"] + sh["end"]) // 2
        scn.frame_set(mid)
        size = SIZE_OF_TYPE[sh["type"]]
        subs = [s for s in (subject_of(r, chars, ct, mid, fs["region"][size]) for r in ([sh["on"]] if sh.get("on") else sh.get("cast") or list(chars))) if s]
        want = rules["subject_floor"] * fs["share"][size]
        now = share_of(subs, p0, look, lens, aspect) if subs else want
        info = dict(size=size, floor=dict(acted=False, floor_share=round(want, 4), share=round(now, 4)))
        if now < want:  # tighten: walk the camera toward the aim point until the share reaches the floor (never nearer than the distance minimum)
            kmax = max(0.0, (look - p0).length - fs["distance"]["min"])
            lo, hi = 0.0, kmax
            if share_of(subs, toward(p0, look, hi), look, lens, aspect) >= want:
                for _ in range(30):
                    k = (lo + hi) / 2
                    lo, hi = (lo, k) if share_of(subs, toward(p0, look, k), look, lens, aspect) >= want else (k, hi)
            else:
                cam_warn(f"shot {sh['id']}: the subject floor cannot be met above the minimum camera distance")
            shift = toward(p0, look, hi) - p0
            info["floor"].update(acted=True, share_after=round(share_of(subs, p0 + shift, look, lens, aspect), 4), moved_m=round(shift.length, 3))
            p0, p1 = p0 + shift, p1 + shift
    sep = rules.get("separation", 0.0)
    if sep and (fr or sh.get("on")):  # shallower depth of field, focused where the camera aims (the subject)
        fstop = max(1.2, fstop * (1 - 0.75 * sep))
    if info:
        CAM_INFO[sh["id"]] = dict(CAM_INFO.get(sh["id"], {}), **info)
    return p0, look, p1, lens, fstop


def set_linear(ob):
    ad = ob.animation_data
    if ad and ad.action:
        for fc in (ad.action.fcurves if hasattr(ad.action, "fcurves") else anim_utils.action_get_channelbag_for_slot(ad.action, ad.action_slot).fcurves):
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"


def shake(ph, t, freq):
    """smooth deterministic handheld noise at time t (s): six channels (yaw, pitch, roll, right, up, forward) each within -1..1, three sines with the seeded phases `ph`"""
    w = ((0.6, 1.0), (0.3, 1.9), (0.1, 3.1))
    return [sum(a * math.sin(2 * math.pi * freq * m * t + p) for (a, m), p in zip(w, ph[i])) for i in range(6)]


def animate_camera(sh, p0, look, p1, chars, ct, FPS, seed, scene):
    """SPEC 11.9 moves, handheld and roll: key the shot's camera (and its aim empty) on every frame, replacing the Track To constraint. Frame 1 is the static framing."""
    mv, hh = sh.get("move"), sh.get("handheld")
    st = scene.get("style") or {}
    roll = 0.0 if (st.get("rules") or {}).get("level_horizon") else sh.get("roll", 0.0)
    if not (mv or hh or roll):
        return
    cam, tgt = bpy.data.objects[sh["id"]], bpy.data.objects[sh["id"] + "_tgt"]
    for c in list(cam.constraints):
        cam.constraints.remove(c)
    for ob in (cam, tgt):
        ob.animation_data_clear()
    cam.rotation_mode = "QUATERNION"
    a, b, mid = sh["start"], sh["end"], (sh["start"] + sh["end"]) // 2

    def where(ref):
        """frame -> xy of the move's subject: a cast member along its blocking, a part where it stands at the middle frame"""
        if ref in chars:
            m = ct["ms"].get(ref)
            return (lambda f: xy(m.pos(f))) if m else (lambda f, p=xy(chars[ref]["pos"]): p)
        s = subject_of(ref, chars, ct, mid, 1.0) if ref else None
        return None if s is None else (lambda f, p=xy(s["pos"]): p)

    subj = None
    bpy.context.scene.frame_set(mid)  # a part subject is measured where it stands at the middle frame
    if mv and mv["type"] in ("follow", "orbit"):
        ref = mv.get("subject") or sh.get("on") or next(iter(sh.get("cast") or chars), None)
        subj = where(ref)
        if subj is None:
            cam_warn(f"shot {sh['id']}: move {mv['type']} has no usable subject ({ref!r}), the camera stays static")
            mv = None
    hp = None
    if mv and mv["type"] == "follow" and ref in chars:  # follow the head itself (walk bob included), so it keeps its place in the frame
        hp = {}
        for f in sorted({mid, *range(mv["start"], mv["end"] + 1)}):
            bpy.context.scene.frame_set(f)
            hp[f] = chars[ref]["j"]["head"].matrix_world.translation.copy()
    rr = random.Random(f"{seed}:{a}:handheld")
    phases = [[rr.uniform(0, 2 * math.pi) for _ in range(3)] for _ in range(6)]
    q_prev, ease_fn = None, EASES[mv["ease"]] if mv else None
    for f in range(a, b + 1):
        u = (f - a) / max(b - a, 1)
        P = p0 + (p1 - p0) * ease(u) if not mv else p0.copy()  # the default push of a typed shot, as keyed today (a move replaces it)
        A = look.copy()
        if mv:
            k = ease_fn(clamp((f - mv["start"]) / max(mv["end"] - mv["start"], 1)))
            d = look - p0
            r, up, fwd = look_basis(p0, look)
            t = mv["type"]
            if t in ("push", "pull"):
                P = p0 + fwd * (min(mv["amount"], d.length - 0.3) * k * (1 if t == "push" else -1))  # never through the aim point
            elif t == "dolly":
                P = p0 + Vector((r.x, r.y, 0)).normalized() * mv["amount"] * k
                A = look + (P - p0)
            elif t == "pan":
                d = Matrix.Rotation(math.radians(-mv["amount"] * k), 3, "Z") @ d
                A = p0 + d
            elif t == "tilt":
                d = Matrix.Rotation(math.radians(mv["amount"] * k), 3, r) @ d
                A = p0 + d
            elif t == "orbit":
                S = Vector((*subj(mid), 0.0))
                Rz = Matrix.Rotation(math.radians(mv["amount"] * k), 3, "Z")
                P, A = S + Rz @ (p0 - S), S + Rz @ (look - S)
            else:  # follow
                fk = clamp(f, mv["start"], mv["end"])
                disp = hp[fk] - hp[mid] if hp else Vector((*(subj(fk) - subj(mid)), 0.0))  # the static framing is the one at the middle frame: the subject keeps the screen place it has there
                P, A = p0 + disp, look + disp
        base_A = A.copy()
        rl = roll
        if hh:
            v = shake(phases, (f - a) / FPS, hh["frequency"])
            g = hh["amount"] * (ease((f - a) / FPS / hh["ramp"]) if hh["ramp"] > 0 else 1.0)  # degrees, faded in over its ramp
            r, up, fwd = look_basis(P, A)
            d = A - P
            d = Matrix.Rotation(math.radians(v[0] * g), 3, "Z") @ (Matrix.Rotation(math.radians(v[1] * g), 3, r) @ d)
            A = P + d
            rl = 0.0 if (st.get("rules") or {}).get("level_horizon") else rl + v[2] * g * 0.5
            pm = hh["position"] * g
            P = P + r * (v[3] * pm) + up * (v[4] * pm) + fwd * (v[5] * pm)
        q = (A - P).to_track_quat("-Z", "Y") @ Euler((0, 0, math.radians(rl))).to_quaternion()
        if q_prev is not None and q.dot(q_prev) < 0:
            q.negate()
        q_prev = q
        kf(cam, "location", f, P)
        kf(cam, "rotation_quaternion", f, q)
        kf(tgt, "location", f, base_A)
    set_linear(cam)
    set_linear(tgt)


HULLS = {}


def hull_of(ob):
    """hull_points cached per object (the mesh does not change)"""
    if ob.name not in HULLS:
        HULLS[ob.name] = hull_points(ob)
    return HULLS[ob.name]


def ref_points(ref, chars):
    """world hull points of a subject at the current frame (the whole figure as posed, or the part and everything under it); None when hidden or unknown"""
    if ref in chars:
        root = chars[ref]["j"]["root"]
        if root.matrix_world.to_scale().x < 1e-3:
            return None
        return [o.matrix_world @ k for o in root.children_recursive if o.type == "MESH" for k in hull_of(o)]
    st, _, part = ref.partition(".")
    ob = SET_PARTS.get("street" if st == "landmark" else st, {}).get("landmark_" + part if st == "landmark" else part)
    return [o.matrix_world @ k for o in subtree(ob) if o.type == "MESH" for k in hull_of(o)] if ob is not None else None


def union_area(rects):
    xs = sorted({r[0] for r in rects} | {r[2] for r in rects})
    area = 0.0
    for x0, x1 in zip(xs, xs[1:]):
        end = None
        for y0, y1 in sorted((r[1], r[3]) for r in rects if r[0] <= x0 and r[2] >= x1):
            if end is None or y0 > end:
                area, end = area + (x1 - x0) * (y1 - y0), y1
            elif y1 > end:
                area, end = area + (x1 - x0) * (y1 - end), y1
    return area


def thirds(rects):
    """share of each horizontal band (top to bottom) and each vertical band (left to right) of the frame covered by the union of `rects`, and the smallest of the six"""
    def cover(x0, y0, x1, y1):
        cl = [[max(r[0], x0), max(r[1], y0), min(r[2], x1), min(r[3], y1)] for r in rects]
        return round(union_area([c for c in cl if c[2] > c[0] and c[3] > c[1]]) / ((x1 - x0) * (y1 - y0)), 4)
    rows, cols = [cover(0, i / 3, 1, (i + 1) / 3) for i in range(3)], [cover(i / 3, 0, (i + 1) / 3, 1) for i in range(3)]
    return dict(rows=rows, cols=cols, min=min(rows + cols))


def shot_subjects(sh, chars):
    """what a shot is about: its frame subjects, else `on`, else the cast framed in it"""
    if sh.get("frame"):
        return sh["frame"]["subjects"]
    return [sh["on"]] if sh.get("on") else [c for c in (sh.get("cast") or list(chars)) if c in chars]


def pose_row(scn, f, cam, tgt, refs, chars):
    scn.frame_set(f)
    mw = cam.matrix_world
    boxes = [b for ref in refs if (pts := ref_points(ref, chars)) and (b := project_box(scn, cam, pts)[0])]
    sbox = [round(v, 4) for v in (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))] if boxes else None
    return dict(frame=f, camera=dict(location=[round(v, 3) for v in mw.translation], rotation_deg=[round(math.degrees(v), 2) for v in mw.to_euler()],
                                     aim=[round(v, 3) for v in tgt.matrix_world.translation], lens=round(cam.data.lens, 2)), subject_box=sbox)


def shot_report(scene, scn, sh, chars, ct, sets):
    """the camera-work part of a shot's resolved.json entry (SPEC 11.9): the pose and the subject box at the start, middle and end frame, composition
    numbers at the middle frame, the speaker's face, every visible character's box, and what the framing solver did"""
    cam, tgt = bpy.data.objects[sh["id"]], bpy.data.objects[sh["id"] + "_tgt"]
    refs = shot_subjects(sh, chars)
    a, b = sh["start"], sh["end"]
    mid = (a + b) // 2
    poses = {n: pose_row(scn, f, cam, tgt, refs, chars) for n, f in (("start", a), ("middle", mid), ("end", b))}
    scn.frame_set(mid)
    m3 = cam.matrix_world.to_3x3()
    right, up, fwd = m3.col[0].normalized(), m3.col[1].normalized(), -m3.col[2].normalized()
    sbox = poses["middle"]["subject_box"]
    clip = lambda bx: [max(0.0, bx[0]), max(0.0, bx[1]), min(1.0, bx[2]), min(1.0, bx[3])]
    cbox = clip(sbox) if sbox else None
    cast_boxes, rects = {}, []
    for cid in chars:
        pts = ref_points(cid, chars)
        bx = project_box(scn, cam, pts)[0] if pts else None
        if bx:
            cast_boxes[cid] = bx
            rects.append(clip(bx))
    st = sh.get("set", "street")
    for name in SET_PARTS.get(st, {}):
        pts = ref_points(f"{st}.{name}", chars)
        bx = project_box(scn, cam, pts)[0] if pts else None
        if bx:
            rects.append(clip(bx))
    rects = [r for r in rects if r[2] > r[0] and r[3] > r[1]]
    comp = dict(subject_area_share=round((cbox[2] - cbox[0]) * (cbox[3] - cbox[1]), 4) if cbox and cbox[2] > cbox[0] and cbox[3] > cbox[1] else 0.0,
                subject_height_share=round(max(0.0, cbox[3] - cbox[1]), 4) if cbox else 0.0, thirds=thirds(rects),
                horizon_deg=round(math.degrees(math.asin(max(-1.0, min(1.0, right.z)))), 3), pitch_deg=round(math.degrees(math.asin(max(-1.0, min(1.0, fwd.z)))), 2))
    who = next((ln["who"] for ln in scene.get("lines", []) if ln["start"] <= mid <= ln["end"]), None)
    if who in chars and min(sets, key=lambda s: abs(chars[who]["j"]["root"].matrix_world.translation.x - s["origin"][0]))["id"] != st:
        who = None  # speaking in another set: not in this shot
    spk = None
    if who in chars:
        root = chars[who]["j"]["root"]
        jw, sc_ = chars[who]["j"], root.matrix_world.to_scale().x
        # a design with a skull joint (bean) has its head joint at the neck: the head volume is centred on the skull and sized by the design
        hc, hx, hz = (jw["skull"].matrix_world.translation, jw["d"].head_rx * sc_, jw["d"].head_rz * sc_) if "skull" in jw else (jw["head"].matrix_world.translation,) + (REST[who]["head_r"] * sc_,) * 2
        visible = sc_ > 1e-3
        hb = project_box(scn, cam, [hc + right * x * hx + up * y * hz for x in (-1, 1) for y in (-1, 1)])[0] if visible else None
        own = {o.name for o in subtree(root)}
        spk = dict(id=who, face_box=hb, face_in_frame=bool(hb and hb[0] >= 0 and hb[1] >= 0 and hb[2] <= 1 and hb[3] <= 1),
                   face_unoccluded=bool(visible and not ray_blocked(scn, bpy.context.evaluated_depsgraph_get(), cam.matrix_world.translation, hc, own)))
    elif who:
        spk = dict(id=who, face_box=None, face_in_frame=False, face_unoccluded=False)
    info = CAM_INFO.get(sh["id"])
    if info and sh.get("frame") and info.get("targets"):  # measured through Blender's own projection of the framed regions, not the solver's
        size = info["size"]
        subs = [s for s in (subject_of(r, chars, ct, mid, sh["frame"]["style"]["region"][size]) for r in sh["frame"]["subjects"]) if s]
        mb = project_box(scn, cam, [q for s in subs for q in s["corners"]])[0] if subs else None
        if mb:
            info = dict(info, measured=dict(share=round(mb[3] - mb[1], 4), headroom=round(mb[1], 4), x=round((mb[0] + mb[2]) / 2, 4), box=[round(v, 4) for v in mb]))
    return dict(move=(sh.get("move") or {}).get("type"), handheld=sh.get("handheld"), roll=sh.get("roll", 0.0), poses=poses, composition=comp, speaker=spk,
                cast_boxes=cast_boxes, framing=info)


# ---------------------------------------------------------------- resolved geometry (SPEC 11.5)
def project_box(scn, cam, pts):
    """world points -> ([x0, y0, x1, y1] box in frame coords (origin top-left, y down; None when nothing is in front of the camera),
    fraction of its area inside the frame). Points behind the camera are dropped: a box partly behind it is built from the rest."""
    from bpy_extras.object_utils import world_to_camera_view
    uv = [world_to_camera_view(scn, cam, p) for p in pts]
    uv = [(u.x, 1.0 - u.y) for u in uv if u.z > 0.01]
    if not uv:
        return None, 0.0
    x0, x1, y0, y1 = min(u[0] for u in uv), max(u[0] for u in uv), min(u[1] for u in uv), max(u[1] for u in uv)
    area = (x1 - x0) * (y1 - y0)
    ix = max(0.0, min(x1, 1.0) - max(x0, 0.0)) * max(0.0, min(y1, 1.0) - max(y0, 0.0))
    return [round(v, 4) for v in (x0, y0, x1, y1)], round(ix / area if area > 1e-12 else float(0 <= x0 <= 1 and 0 <= y0 <= 1), 4)


HULL_DIRS = [Vector(d) for d in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))] + \
            [Vector((x, y, z)) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]


def hull_points(ob):
    """<= 14 local vertices (the extreme one along each axis and cube diagonal): a tight stand-in for the mesh when projecting boxes"""
    vs = [v.co.copy() for v in ob.data.vertices]
    return [max(vs, key=lambda v: v.dot(d)) for d in HULL_DIRS] if vs else []


def resolve_report(scene, scn, chars, ct, sets, shots, every=6):
    """Per shot and sampled frame (every `every`th from the shot start, plus the last): camera, and per cast member its set, visibility,
    projected head and body boxes (frame coords 0..1, origin top-left), on-screen fraction, yaw to the camera (0 = faces it, + = turned
    toward frame right), active gesture and pose."""
    R = scene["render"]
    meshes = {cid: [(o, hull_points(o)) for o in c["j"]["root"].children_recursive if o.type == "MESH"] for cid, c in chars.items()}
    sph = [Vector((math.sin(a) * math.cos(b), math.sin(a) * math.sin(b), math.cos(a))) for a in (0.3, 0.7, 1.1, 1.57, 2.04, 2.44, 2.84) for b in [i * math.pi / 6 for i in range(12)]]
    balls = {cid: next(((o, [Vector((v.x * o.dimensions.x / 2 / o.scale.x, v.y * o.dimensions.y / 2 / o.scale.y, v.z * o.dimensions.z / 2 / o.scale.z)) for v in sph])
                        for o, _ in ms if o.name == cid + "_headball"), None) for cid, ms in meshes.items()}  # bean: points on the head ball itself (hats excluded)
    out = dict(version=1, fps=R.get("fps", 24), frames=R.get("frames", 1), width=R.get("width"), height=R.get("height"), shots=[])
    for sh in shots:
        cam, tgt = bpy.data.objects[sh["id"]], bpy.data.objects[sh["id"] + "_tgt"]
        rows = []
        for f in sorted(set(range(sh["start"], sh["end"] + 1, every)) | {sh["end"]}):
            scn.frame_set(f)
            m3 = cam.matrix_world.to_3x3()
            right, up, fwd = m3.col[0].normalized(), m3.col[1].normalized(), -m3.col[2].normalized()
            rh, fh = Vector((right.x, right.y, 0)), Vector((fwd.x, fwd.y, 0))
            rh, fh = (rh.normalized(), fh.normalized()) if rh.length > 1e-6 and fh.length > 1e-6 else (Vector((1, 0, 0)), Vector((0, 1, 0)))
            cast_rows = {}
            for cid, c in chars.items():
                j = c["j"]
                root = j["root"]
                pos = root.matrix_world.translation
                row = dict(set=min(sets, key=lambda st: abs(pos.x - st["origin"][0]))["id"], visible=root.matrix_world.to_scale().x > 1e-3,
                           head_box=None, body_box=None, on_screen=0.0, facing_yaw_deg=None, occluded=False,
                           gesture=next((g["gesture"] for g in sorted(scene.get("gestures", []), key=lambda g: -g["start"])
                                         if g.get("who") == cid and g["start"] <= f <= g["end"]), None),
                           pose=cast_pose(ct["poses"].get(cid, []), f))
                row["present"] = row["set"] == sh.get("set", "street")  # false: standing in another set than the shot's (only `occluded` means geometry in the way)
                if row["visible"]:
                    sc_, dd = root.matrix_world.to_scale().x, j["d"]
                    hc, hx, hz = j["skull"].matrix_world.translation if "skull" in j else j["head"].matrix_world.translation, dd.head_rx * sc_, dd.head_rz * sc_
                    hit = first_hit(cam.matrix_world.translation, hc, update=False) if row["present"] else None  # a wall or prop between the camera and the head
                    if hit is not None and hit < (hc - cam.matrix_world.translation).length - hz:
                        row["visible"], row["occluded"] = False, True
                        cast_rows[cid] = row
                        continue
                    row["head_box"], _ = project_box(scn, cam, [balls[cid][0].matrix_world @ k for k in balls[cid][1]] if balls[cid] else
                                                     [hc + right * a * hx + up * b * hz for a in (-1, 1) for b in (-1, 1)])
                    pts = [o.matrix_world @ k for o, hull in meshes[cid] for k in hull]
                    row["body_box"], row["on_screen"] = project_box(scn, cam, pts)
                    face = root.matrix_world.to_3x3() @ Vector((0, -1, 0))  # characters are built facing -Y
                    row["facing_yaw_deg"] = round(math.degrees(math.atan2(face.dot(rh), -face.dot(fh))), 1)
                cast_rows[cid] = row
            rows.append(dict(frame=f, camera=dict(location=[round(v, 3) for v in cam.matrix_world.translation], aim=[round(v, 3) for v in tgt.matrix_world.translation],
                                                  lens=round(cam.data.lens, 2)), cast=cast_rows))
        out["shots"].append(dict(id=sh["id"], type=sh["type"], set=sh.get("set", "street"), set_how=sh.get("set_how", "named, or from its subject"), on=sh.get("on"), start=sh["start"], end=sh["end"],
                                 camera=rows[0]["camera"], warnings=CLAMPED.get(sh["id"], []), samples=rows, **shot_report(scene, scn, sh, chars, ct, sets)))
    out["warnings"] = CAM_WARN
    return out


# ---------------------------------------------------------------- 3D anchors for the graphics layer (SPEC 13.6)
def export_anchors(scn, chars, built_sets, shots, N):
    """Only when STICKMAN_ANCHORS names a spec {out, stamp, anchors: {key: {cast, part} | {prop}}}: write, for every frame, the projected screen position of each anchor
    {key: [[x, y, visible] | null per frame]} (x, y in 0..1 from the top left of the frame; visible 0 when off screen; x and y null when behind the camera; the whole row is
    null for a hidden character). Positions come from the built scene objects: the middle of a character's head (`head_top`: its crown), the farthest mesh below an elbow joint (the hand), a set part."""
    path = os.environ.get("STICKMAN_ANCHORS")
    if not path:
        return
    from bpy_extras.object_utils import world_to_camera_view
    spec = json.load(open(path))
    getters = {}
    for key, a in spec["anchors"].items():
        if "cast" in a and a["cast"] in chars:
            j = chars[a["cast"]]["j"]
            off = Vector((0, 0, 0))
            if a["part"] in ("head", "head_top"):
                ob = j.get("skull", j["head"])  # the middle of the head volume (a bean's head joint is at the neck)
                if a["part"] == "head_top":  # the crown: a label pinned here clears the face on any design (a bean head is far larger than a classic one)
                    off = Vector((0, 0, j["d"].head_rz))
            else:
                kids = [c for c in j["L" if a["part"] == "hand_left" else "R"]["el"].children if c.type == "MESH"]
                ob = max(kids, key=lambda c: c.location.length) if kids else None
            getters[key] = (ob, j["root"], off, None)
        elif "prop" in a:
            sid, _, name = a["prop"].partition(".")
            ob = (built_sets.get(sid) or {}).get("parts", {}).get(name)
            getters[key] = (ob, None, Vector((0, 0, 0)), a.get("at")) if ob is not None else None
        else:
            getters[key] = None
    for key, g in list(getters.items()):
        if g is None or g[0] is None:
            warn(f"anchor {key} not found in the built scene")
            getters[key] = None
    rows = {k: ([] if g else None) for k, g in getters.items()}
    for f in range(N):
        scn.frame_set(f)
        sh = next((s for s in shots if s["start"] <= f <= s["end"]), shots[-1])
        cam = bpy.data.objects[sh["id"]]
        for key, g in getters.items():
            if g is None:
                continue
            ob, root, off, at = g
            if root is not None and root.matrix_world.to_scale().x < 1e-3:
                rows[key].append(None)
                continue
            where = ob.matrix_world.translation + (off * root.matrix_world.to_scale().z if root is not None else off)
            if at:  # a set part: the top, centre or bottom of the world bounding box of the part and everything under it (its origin is at its foot)
                pts = [m.matrix_world @ Vector(c) for m in [ob, *ob.children_recursive] if m.type == "MESH" for c in m.bound_box]
                if pts:
                    lo, hi = Vector(map(min, zip(*pts))), Vector(map(max, zip(*pts)))
                    where = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, {"top": hi.z, "bottom": lo.z, "center": (lo.z + hi.z) / 2}[at]))
            uv = world_to_camera_view(scn, cam, where)
            if uv.z <= 0.01:
                rows[key].append([None, None, 0])
                continue
            x, y = uv.x, 1.0 - uv.y
            rows[key].append([round(x, 4), round(y, 4), int(0.0 <= x <= 1.0 and 0.0 <= y <= 1.0)])
    with open(spec["out"], "w") as fh:
        json.dump(dict(version=1, stamp=spec.get("stamp"), fps=scn.render.fps, frames=N, width=scn.render.resolution_x, height=scn.render.resolution_y, anchors=rows), fh, separators=(",", ":"))


# ---------------------------------------------------------------- main
def pick_engine(scn):
    ids = [i.identifier for i in scn.render.bl_rna.properties["engine"].enum_items]
    scn.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in ids else "BLENDER_EEVEE"


def digest_frames(scn, shots, a, b, step, dest, extra=()):
    """mode `digest` (SPEC 11.6): for every `step`-th frame of a..b write sha1 hashes of the evaluated state that decides the pixels, without
    rendering: o = object matrices, visibility, text and shape keys, c = the shot's camera (matrix, lens, dof), l = lights, w = animated
    world and material node values, s = static content (per object: type, vertex count, bounding box, materials with their base colours),
    d = all of them. The camera is the one the timeline markers select at that frame, as in a real render. `extra`: more frames to digest. tests/fuzz_cache.py compares them to check the segment cache keys."""
    import hashlib
    r4 = lambda v: [round(x, 4) + 0.0 for x in v]  # + 0.0: -0.0 and 0.0 are the same pixel
    sha = lambda x: hashlib.sha1(json.dumps(x, sort_keys=True).encode()).hexdigest()[:16]
    anim = [d for d in list(bpy.data.worlds) + list(bpy.data.materials) if d.node_tree and d.node_tree.animation_data]
    out = {}
    stat = {}  # name -> static entry
    for ob in sorted(scn.objects, key=lambda o: o.name):
        if ob.type == "CAMERA" or ob.name.endswith("_tgt"):
            continue
        mats = []
        for sl in ob.material_slots:
            m = sl.material
            cols = [r4(n.inputs["Base Color"].default_value) for n in m.node_tree.nodes if "Base Color" in n.inputs and not n.inputs["Base Color"].is_linked] if m and m.node_tree else []
            mats.append([m.name if m else None, r4(m.diffuse_color) if m else None, cols])
        stat[ob.name] = ([ob.name, ob.type, len(ob.data.vertices) if ob.type == "MESH" else None, [r4(v) for v in list(ob.bound_box)[::7]], mats])
    for f in sorted(set(range(a, b + 1, step)) | {x for x in extra if a <= x <= b}):
        scn.frame_set(f)
        dg = bpy.context.evaluated_depsgraph_get()
        cam = scn.camera  # chosen by the timeline markers at frame_set, as in a render
        objs, lights = [], []
        for ob in sorted(scn.objects, key=lambda o: o.name):
            if ob.type == "CAMERA" or ob.name.endswith("_tgt"):  # cameras and their aim empties are named by shot id, which shifts when a shot is added: only the active one counts, below
                continue
            if ob.hide_render:  # not in the picture: an effect's objects that are hidden here do not count
                continue
            ev = ob.evaluated_get(dg)
            if max(abs(ev.matrix_world[i][j]) for i in range(3) for j in range(3)) < 1e-5:  # scaled to nothing (an effect between its runs): not in the picture
                continue
            ent = [ob.name, [r4(row) for row in ev.matrix_world]]
            if ob.type == "FONT":
                ent.append(ob.data.body)
            if ob.type == "MESH" and ob.data.shape_keys:
                ent.append([round(k.value, 4) + 0.0 for k in ob.data.shape_keys.key_blocks])
            if ob.type == "LIGHT":
                lights.append([ob.name, round(ob.data.energy, 4), r4(ob.data.color), [r4(row) for row in ev.matrix_world]])
            objs.append(ent)
        ec = cam.evaluated_get(dg)
        tgt = cam.data.dof.focus_object
        camd = [[r4(row) for row in ec.matrix_world], round(cam.data.lens, 4), bool(cam.data.dof.use_dof), round(cam.data.dof.aperture_fstop, 4),
                [r4(row) for row in tgt.evaluated_get(dg).matrix_world] if tgt else None]
        world = []
        for d in anim:
            for node in d.node_tree.nodes:
                for inp in node.inputs:
                    v = getattr(inp, "default_value", None)
                    if v is not None:
                        world.append([d.name, node.name, inp.identifier, round(v, 4) if isinstance(v, float) else r4(v) if hasattr(v, "__len__") else v])
                if node.type == "VALTORGB":
                    world.append([d.name, node.name, [[round(e.position, 4), r4(e.color)] for e in node.color_ramp.elements]])
        parts = dict(o=sha(objs), c=sha(camd), l=sha(lights), w=sha(world), s=sha([stat[e[0]] for e in objs]))
        out[str(f)] = dict(parts, d=sha(parts))
        if os.environ.get("STICKMAN_DIGEST_OBJECTS"):  # debugging a difference: which objects moved
            out[str(f)]["objects"] = {e[0]: [sha(e), e[1:]] for e in objs}
    with open(dest, "w") as fh:
        json.dump({k: v["d"] for k, v in out.items()}, fh)
    with open(dest + ".parts", "w") as fh:
        json.dump(out, fh)


def run():
    global COL
    argv = sys.argv[sys.argv.index("--") + 1:]
    if len(argv) < 2 or argv[1] not in ("stills", "render", "lineup", "frames", "resolve", "digest"):
        raise SystemExit("usage: -- <scene.json> <stills|render|lineup|frames|resolve|digest> [A-B | spec.json | out.json | A-B STEP out.json [F,F,...]]")
    scene = json.load(open(argv[0]))
    mode = argv[1]
    rng = tuple(int(x) for x in argv[2].split("-")) if len(argv) > 2 and mode == "render" else None
    spec = json.load(open(argv[2])) if mode == "frames" else {}
    R = dict(scene["render"], **{k: spec[k] for k in ("width", "height", "samples", "dof") if k in spec})
    FPS, N = R.get("fps", 24), R.get("frames", 1)
    seed = scene.get("seed", 0)
    random.seed(seed)
    CHAR.update((scene.get("style") or {}).get("character") or {})

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scn = bpy.context.scene
    COL = scn.collection
    init_materials()
    WORLD_KEYS[:] = scene.get("world_keys") or []
    world = scene.get("world") or {}
    setup_world(world)
    lib = make_lib(seed, FPS, world)
    layout = world.get("layout") or {}
    sets = scene.get("sets") or [dict(id="street", use="street", origin=[0, 0, 0], params=dict(layout=layout, landmarks=world.get("landmarks") or {}))]
    built_sets = {st["id"]: build_asset(lib, st["id"], st["use"], tuple(st["origin"]), st["params"]) for st in sets[:1 if mode == "lineup" else None]}
    street = built_sets["street"]
    SET_PARTS.update({k: v.get("parts") or {} for k, v in built_sets.items()})  # named parts, for camera subjects
    marks = {st["id"]: {n: (Vector(m["pos"]) + Vector(st["origin"]), m.get("facing_deg", 0.0)) for n, m in built_sets[st["id"]]["marks"].items()} for st in sets if st["id"] in built_sets}
    cams = {st["id"]: {n: dict(pos=Vector(c["pos"]) + Vector(st["origin"]), look=Vector(c["look"]) + Vector(st["origin"]), lens=c.get("lens", 32))
                       for n, c in built_sets[st["id"]]["cams"].items()} for st in sets if st["id"] in built_sets}
    LM_DEFAULT.update(lib.module("street").LM_DEFAULT)
    roots = {k[len("landmark_"):]: ob for k, ob in street["parts"].items() if k.startswith("landmark_")}
    if WORLD_KEYS:  # lamp heads get the glowing bulb material
        for k, ob in street["parts"].items():
            if k.startswith("lamp_head_"):
                ob.data.materials[0] = bulb_material()

    cast = scene.get("cast", [])
    if mode == "lineup":
        R = dict(R, width=2400, height=900)
        n = len(cast)
        cast = [dict(c, x=(i - (n - 1) / 2) * 1.15, facing_deg=20.0) for i, c in enumerate(cast)]
    chars = {}
    for c in cast:
        look = resolve_look(c["id"], c.get("look"))
        pos = Vector((c.get("x", 0.0), 0.0, 0.0))
        j = build_character(c["id"], look, pos, c.get("facing_deg", 0.0))
        chars[c["id"]] = dict(j=j, look=look, pos=pos, facing=c.get("facing_deg", 0.0), acting=c.get("acting") or {}, d=j["d"],
                              head=pos + Vector((0, 0, (j["d"].hip_h + j["d"].head_z) * look["height"])))

    rest_bounds(chars)  # the cast's own measures at rest, before any animation (camera framing)
    built = []  # crowd extras: same builder as the cast, no lip-sync
    for c in ([] if mode == "lineup" else scene.get("crowd", [])):
        look = resolve_look(c["id"], c.get("look"))
        built.append((c, build_character(c["id"], look, Vector((c["x"], c["y"], 0.0)), c.get("facing_deg", 0.0), extra=True), look))
    crowd = plan_crowd(built, scene.get("crowd_actions", []), chars)

    pick_engine(scn)
    scn.eevee.taa_render_samples = int(R.get("samples", 24))
    scn.view_settings.view_transform = "Standard"
    scn.render.resolution_x, scn.render.resolution_y, scn.render.resolution_percentage = R.get("width", 1080), R.get("height", 1920), 100
    scn.render.fps, scn.render.fps_base = FPS, 1.0
    scn.frame_start, scn.frame_end = 0, max(N - 1, 0)
    scn.render.image_settings.file_format = "PNG"
    scn.render.image_settings.color_mode = "RGB"  # no alpha: ~25% smaller frames, nothing is transparent
    scn.render.image_settings.color_depth = "8"
    scn.render.film_transparent = False
    scn.render.use_persistent_data = True
    aspect = R.get("width", 1080) / R.get("height", 1920)

    if mode == "lineup":
        animate(chars, [0], N, FPS, seed, dict(env={}))
        xs = [c["pos"].x for c in chars.values()]
        span = max(xs) - min(xs) + 1.6
        p = Vector((0, -(span / (2 * (18 / 28))), 1.1))
        make_camera("lineup", 0, 1, p, Vector((0, 0, 0.95)), 28, p, 8.0, False)
        scn.camera = bpy.data.objects["lineup"]
        shots = [dict(id="lineup", start=0, end=0)]
    else:
        ct = plan_cast(chars, scene.get("blocking", []), marks, FPS)
        walks_dest = os.path.join(os.path.dirname(R["stills_dir"]), "walks.json")  # what `validate` repeats of the speed warnings (it has no marks to measure)
        os.makedirs(os.path.dirname(walks_dest), exist_ok=True)
        with open(f"{walks_dest}.{os.getpid()}", "w") as fh:  # one file per process, renamed into place: parallel render workers write the same content
            json.dump(dict(walks=WALKS), fh, indent=1)
        os.replace(f"{walks_dest}.{os.getpid()}", walks_dest)
        cuts = {f + d for b in scene.get("blocking", []) if "place" in b or "pose" in b for f in [b["frame"]] for d in (-1, 0)}  # keys either side of an instant change
        frames = sorted(set(range(0, N, 2)) | {N - 1} | {f for f in cuts if 0 <= f < N} | gait_frames(ct, crowd, N))
        animate(chars, frames, N, FPS, seed, scene, ct)
        animate_crowd(crowd, frames, N, FPS, seed, bool(scene.get("segments")))
        if WORLD_KEYS:
            animate_world(WORLD_KEYS, N)
        for pr in scene.get("props", []):
            root = roots.get((pr.get("target") or "").split(".")[-1])
            if root is None or not pr.get("keys"):
                warn(f"prop target {pr.get('target')!r} not found, skipped")
                continue
            for f, s in prop_keys(pr, N):
                kf(root, "scale", f, (s, s, s))
        for cid, ks in (scene.get("visibility") or {}).items():  # hidden = scale 0, held (CONSTANT); effects own the channel inside their spans
            if cid in chars:
                for f, v in ks:
                    h = chars[cid]["look"]["height"] * v
                    kf_const(chars[cid]["j"]["root"], "scale", f, (h, h, h))
        ectx = lib.make_ctx(lib, "effects")
        for b in scene.get("blocking", []):  # after the scale keys above: an effect keys scale itself
            if "effect" in b and b.get("on") in chars:
                try:
                    lib.apply_effect(ectx, b["effect"], chars[b["on"]]["j"], b["frame"], b["end"], b.get("params"))
                except KeyError:
                    warn(f"blocking: unknown effect {b['effect']!r}, skipped")
        shots = scene["shots"]
        for i, sh in enumerate(shots):
            if sh.get("set"):
                p0, look, p1, lens, fstop = set_shot_geometry(sh, chars, ct, cams, layout, aspect, crowd)
            else:
                p0, look, p1, lens, fstop = shot_geometry(sh, chars, layout, aspect, crowd)
            p0, look, p1, lens, fstop = shot_camera(sh, (p0, look, p1, lens, fstop), chars, ct, cams, aspect, scn, scene)
            make_camera(sh["id"], sh["start"], sh["end"], p0, look, lens, p1, fstop, R.get("dof", True))
            animate_camera(sh, p0, look, p1, chars, ct, FPS, seed, scene)
        scn.camera = bpy.data.objects[shots[0]["id"]]

    if mode == "digest":
        a, b = (int(x) for x in argv[2].split("-"))
        digest_frames(scn, shots, a, min(b, N - 1), int(argv[3]), argv[4], [int(x) for x in argv[5].split(",")] if len(argv) > 5 else ())
        return
    if R.get("blend") and not os.environ.get("STICKMAN_NO_BLEND"):  # parallel render workers set this: only one process writes the .blend
        os.makedirs(os.path.dirname(R["blend"]), exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=R["blend"])
    export_anchors(scn, chars, built_sets, shots, N)
    if mode in ("stills", "resolve"):
        dest = argv[2] if mode == "resolve" and len(argv) > 2 else os.path.join(os.path.dirname(R["stills_dir"]), "resolved.json")
        with open(dest, "w") as fh:
            json.dump(resolve_report(scene, scn, chars, ct, sets, shots), fh, separators=(",", ":"))
    if mode == "resolve":
        return
    if mode == "frames":  # the shot whose range holds the frame supplies the camera
        for f, path in spec["frames"]:
            sh = next((s for s in shots if s["start"] <= f <= s["end"]), shots[-1])
            scn.frame_set(f)
            scn.camera = bpy.data.objects[sh["id"]]
            scn.render.filepath = path
            bpy.ops.render.render(write_still=True)
        return
    if mode in ("stills", "lineup"):
        os.makedirs(R["stills_dir"], exist_ok=True)
        for sh in shots:
            f = sh["start"] + int(0.6 * (sh["end"] - sh["start"]))
            scn.frame_set(f)
            scn.camera = bpy.data.objects[sh["id"]]
            scn.render.filepath = os.path.join(R["stills_dir"], sh["id"] + ".png")
            bpy.ops.render.render(write_still=True)
    else:
        os.makedirs(R["frames_dir"], exist_ok=True)
        scn.render.filepath = os.path.join(R["frames_dir"], "f_")
        if rng:
            scn.frame_start, scn.frame_end = rng[0], min(rng[1], N - 1)
        bpy.ops.render.render(animation=True)


if __name__ == "__main__":
    try:
        run()
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        sys.exit(1)
