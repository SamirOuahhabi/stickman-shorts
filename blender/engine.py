"""stickman-shorts engine: builds, animates and renders a 3D toon stickman dialogue scene from scene.json.

usage: blender -b --factory-startup -P blender/engine.py -- <abs scene.json> <stills|render|lineup> [A-B]
  stills : one PNG per shot (frame start + 0.6 * (end - start)) as <shot id>.png in render.stills_dir
  render : PNG frames f_####.png in render.frames_dir (optional frame range A-B)
  lineup : look-dev; ignores shots, puts the whole cast side by side on the sidewalk, writes lineup.png
Axes: Z up, characters are built facing -Y, the street runs along X. No numpy, no external assets.
"""
import bpy, bmesh, json, math, os, random, re, sys, traceback
from mathutils import Euler, Matrix, Vector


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


def toon(name, color, bands=(0.62, 1.0), cut=0.3, rim=0.0, rim_w=0.7):
    """Emission of (lit band x colour): constant ramp over Shader-to-RGB of a white diffuse, plus an optional
    cream crescent on the upper-left silhouette (view space)."""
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


BOLD = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"


def text(name, body, size, mat, parent=None, loc=(0, 0, 0), maxw=None, extrude=0.04):
    """label facing -Y (readable from the front of a landmark); size shrinks so the text fits maxw"""
    if maxw:
        size = min(size, maxw / (0.72 * max(1, len(body))))
    cu = bpy.data.curves.new(name, "FONT")
    cu.body, cu.size, cu.extrude = body, size, extrude
    cu.align_x, cu.align_y = "CENTER", "CENTER"
    if os.path.exists(BOLD):
        cu.font = bpy.data.fonts.load(BOLD, check_existing=True)
    ob = bpy.data.objects.new(name, cu)
    ob.data.materials.append(mat)
    COL.objects.link(ob)
    ob.parent, ob.location, ob.rotation_euler = parent, loc, (math.pi / 2, 0, 0)
    return ob


# ---------------------------------------------------------------- look resolution
DEFAULT_LOOK = dict(top="hoodie", top_color="#d9503f", accent=None, bottom="pants", bottom_color="#2c3346", shoes="#f1ede6",
                    hat="none", hat_color="#f1e9d6", hair="none", scarf=None, glasses=False, build=1.0, height=1.0, face_scale=1.45)
CHOICES = dict(top=("hoodie", "coat", "jacket", "tee"), bottom=("pants", "shorts", "skirt"),
               hat=("none", "cap", "beanie", "headband", "beret"), hair=("none", "bun", "ponytail"))
COLOR_KEYS = ("top_color", "accent", "bottom_color", "shoes", "hat_color", "scarf")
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


def build_character(cid, o, pos, facing):
    j = {}
    b, fs = o["build"], o["face_scale"]
    h = o["height"]
    j["root"] = root = empty(cid, loc=pos, rot=(0, 0, math.radians(facing)))
    root.scale = (h, h, h)
    j["hips"] = hips = empty(cid + "_hips", root, (0, 0, HIP_H))
    j["spine"] = spine = empty(cid + "_spine", hips, (0, 0, 0.0))
    top, acc, bot = cloth(o["top_color"]), cloth(o["accent"]), cloth(o["bottom_color"])
    topn, botn = o["top"], o["bottom"]
    ln = TORSO + 0.02
    obj(cid + "_body", lathe([(0, -0.035), (0.15, -0.034), (0.167, 0.0), (0.165, ln * 0.45), (0.168, ln - 0.16),
                              (0.155, ln - 0.06), (0.11, ln - 0.01), (0.06, ln + 0.015), (0, ln + 0.02)], sy=0.74),
        top, spine, scale=(b, 1, 1), outline=0.007)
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
        obj(cid + "_collar", torus(0.125, 0.034, axis="Z"), top, spine, (0, 0.02, TORSO - 0.035), (0.15, 0, 0), (b * 0.95, 0.82, 1), outline=0.005)
    if topn == "jacket":
        obj(cid + "_zip", box(0.018, 0.01, TORSO * 0.85), acc, spine, (0, -0.124, 0.02))
    if o["scarf"]:
        sc = cloth(o["scarf"])
        obj(cid + "_scarf", torus(0.15, 0.05, axis="Z"), sc, spine, (0, 0.0, TORSO - 0.06), (0.1, 0, 0), (b, 0.8, 1), outline=0.006)
        obj(cid + "_scarftail", box(0.06, 0.03, 0.17, -0.085, bevel=0.012), sc, spine, (0.095 * b, -0.132, TORSO - 0.085), (0.12, 0.22, 0.0), outline=0.005)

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
    build_hair(cid, o, head)
    if o["hat"] != "none":
        build_hat(cid, o, head)

    for side, sx in (("R", -1), ("L", 1)):
        sh = empty(f"{cid}_sh{side}", spine, (sx * 0.15 * b, 0, TORSO - 0.07))
        tee = topn == "tee"
        if tee:  # short sleeve over bare black arms
            obj(cid + "_uarm", capsule(UARM, 0.04), INK, sh)
            obj(cid + "_sleeve", capsule(0.13, 0.049), top, sh, outline=0.006)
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
    return j


# ---------------------------------------------------------------- world
PALETTE = dict(lawn="#8cc068", walk="#e8dcc4", curb="#d6d1c7", road="#7d8796", road_line="#f2cb3c", edge_line="#f4f4f0",
               houses=["#f2c6b4", "#f6e3a7", "#bfe0d0"], roofs=["#a85a4a", "#6d7690"], trees=["#6fae4f", "#7dba58"],
               hedge="#5e9b48", trunk="#8a6448", glass="#a9d4f0", trim="#fbfaf6")
TIME = dict(sun_energy=3.2, sun_elevation_deg=42, sun_azimuth_deg=-35, sun_color="#ffffff", sky_bottom="#eaf1f2", sky_top="#79b4e6",
            ambient=(0.45, 0.47, 0.52))
LM_DEFAULT = dict(left=dict(x=-17, y=5.0, w=12, d=8, h=10), right=dict(x=17, y=5.0, w=14, d=9, h=10.7))
LM_COLOR = dict(hospital="#3f78c8", civic="#c3c6cf", tower="#5d8fb8", school="#b6634a", shop="#e0a14a")
P = dict(PALETTE)


def build_house(h):
    g = empty("house", loc=(h["x"], h["y"], 0), rot=(0, 0, 0 if h.get("front", -1) < 0 else math.pi))
    w, d, ht = h["w"], h["d"], h["h"]
    obj("hbody", box(w, d, ht), env(h.get("wall", P["houses"][0])), g, smooth=False, outline=0.02)
    obj("trim", box(w + 0.1, d + 0.1, 0.18, ht), env(P["trim"]), g, smooth=False)
    obj("roof", prism(w + 0.6, d + 0.6, 2.2, ht + 0.16), env(h.get("roof", P["roofs"][0])), g, smooth=False, outline=0.02)
    rows = (1.4, ht * 0.66)
    for wx in (-w / 4, w / 4):
        for wz in rows:
            if wz == rows[0] and wx > 0:
                obj("door", box(0.9, 0.06, 2.0), env("#6e5a7e"), g, (wx, -d / 2 - 0.02, 0), smooth=False)
                continue
            obj("wframe", box(1.15, 0.05, 1.25), env(P["trim"]), g, (wx, -d / 2 - 0.02, wz - 0.1), smooth=False)
            obj("glass", box(0.95, 0.06, 1.05), env(P["glass"]), g, (wx, -d / 2 - 0.03, wz), smooth=False)
    obj("hedge", box(w - 1.2, 0.8, 0.8, bevel=0.3), env(P["hedge"]), g, (0, -d / 2 - 1.2, 0), outline=0.02)


def build_tree(t, rnd):
    s = t.get("s", 1.0)
    g = empty("tree", loc=(t["x"], t["y"], 0))
    obj("trunk", cylinder(0.13 * s, 2.2 * s, 10), env(P["trunk"]), g, smooth=False)

    def blob(bm):
        bmesh.ops.create_icosphere(bm, subdivisions=3, radius=1.2 * s)
        for v in bm.verts:
            v.co *= 1 + rnd.uniform(-0.06, 0.06)
    c = t.get("color", P["trees"][0])
    obj("crown", blob, env(c), g, (0, 0, 2.6 * s), outline=0.02)
    obj("crown2", blob, env(shade(c, 0.12)), g, (0.7 * s, 0.3, 2.1 * s), scale=(0.65, 0.65, 0.65), outline=0.02)


def build_lamp(lp):
    g = empty("lamp", loc=(lp["x"], lp["y"], 0))
    obj("pole", cylinder(0.05, 3.6, 12), env("#3b3f4a"), g, outline=0.01)
    obj("lhead", ellipsoid(0.2, 0.2, 0.14), env("#fff3c4"), g, (0, 0, 3.7), outline=0.01)


def lm_text(name, label, size, maxw, color, parent, loc):
    return text(name, label, size, ink_flat(color), parent, loc, maxw=maxw)


def lm_hospital(g, w, d, h, color, label):
    e = lambda c: env(c)
    obj("body", box(w, d, h), e("#f2efe8"), g, smooth=False, outline=0.03)
    obj("band", box(w + 0.1, d + 0.1, 0.07 * h, 0.36 * h), e(color), g, smooth=False)
    obj("roofslab", box(w + 0.4, d + 0.4, 0.04 * h, h), e("#dcd8cf"), g, smooth=False)
    s = min(0.2 * w, 0.26 * h)
    obj("sign", box(s, 0.3, s, 0.667 * h), e(color), g, (0, -d / 2 - 0.1, 0), smooth=False, outline=0.02)
    lm_text("label", label, 0.83 * s, 0.86 * s, "#ffffff", g, (0, -d / 2 - 0.3, 0.667 * h + s / 2))
    for z in (0.13 * h, 0.52 * h):
        for x in (-0.35, -0.183, 0.183, 0.35):
            obj("win", box(0.108 * w, 0.06, 0.16 * h), e(P["glass"]), g, (x * w, -d / 2 - 0.03, z), smooth=False)
    obj("door", box(0.2 * w, 0.06, min(0.2 * w, 0.27 * h)), e(P["glass"]), g, (0, -d / 2 - 0.03, 0), smooth=False)


def lm_civic(g, w, d, h, color, label):
    e = lambda c: env(c)
    stone, dark = e(color), e(shade(color, -0.25))
    st = 0.033 * h
    for i, (sw, sd) in enumerate(((1.0, 1.0), (0.93, 0.933), (0.857, 0.867))):
        obj("step", box(w * sw, d * sd, st, i * st), stone, g, smooth=False, outline=0.02)
    z0, ch = 3 * st, 0.58 * h
    obj("cella", box(0.75 * w, 0.667 * d, ch, z0), dark, g, (0, 0.09 * d, 0), smooth=False, outline=0.02)
    for cx in (-0.357, -0.214, -0.071, 0.071, 0.214, 0.357):
        obj("col", cylinder(0.027 * w, ch, 16, z0), e("#eceef2"), g, (cx * w, -0.356 * d, 0), outline=0.02)
    eh = 0.103 * h
    obj("entab", box(0.857 * w, 0.867 * d, eh, z0 + ch), stone, g, smooth=False, outline=0.02)
    obj("ped", prism(0.886 * w, 0.889 * d, 0.224 * h, z0 + ch + eh), dark, g, smooth=False, outline=0.02)
    lm_text("label", label, 0.77 * eh, 0.78 * w, "#2a2d38", g, (0, -0.44 * d, z0 + ch + eh / 2))


def lm_tower(g, w, d, h, color, label):
    e = lambda c: env(c)
    obj("body", box(w, d, h), e(color), g, smooth=False, outline=0.03)
    light = e(shade(color, 0.35))
    for i in range(1, min(14, int(h / 1.4))):
        obj("floor", box(w + 0.08, d + 0.08, 0.1, i * h / min(14, int(h / 1.4))), light, g, smooth=False)
    for i in range(1, 7):
        obj("mull", box(0.12, 0.06, h), light, g, (-w / 2 + i * w / 7, -d / 2 - 0.03, 0), smooth=False)
    obj("crown", box(0.8 * w, 0.8 * d, 0.06 * h, h), e(shade(color, -0.2)), g, smooth=False, outline=0.02)
    sh = max(1.4, 0.14 * h)
    z = h + 0.06 * h + 0.5
    for x in (-0.38 * w, 0.38 * w):
        obj("post", box(0.2, 0.2, 0.5), e("#3b3f4a"), g, (x, -0.3 * d, h + 0.06 * h), smooth=False)
    obj("board", box(0.9 * w, 0.25, sh, z), e("#20242e"), g, (0, -0.3 * d, 0), smooth=False, outline=0.02)
    lm_text("label", label, 0.72 * sh, 0.84 * w, "#f6f2e8", g, (0, -0.3 * d - 0.2, z + sh / 2))


def lm_school(g, w, d, h, color, label):
    e = lambda c: env(c)
    obj("body", box(w, d, h), e(color), g, smooth=False, outline=0.03)
    obj("cornice", box(w + 0.3, d + 0.3, 0.05 * h, h), e("#e8e2d4"), g, smooth=False)
    bw, bd = 0.38 * w, 1.0
    yf = -d / 2 - bd
    obj("bay", box(bw, bd + 0.3, 1.12 * h), e(shade(color, 0.12)), g, (0, -d / 2 - bd / 2 + 0.15, 0), smooth=False, outline=0.025)
    obj("gable", prism(bw + 0.4, bd + 0.5, 0.16 * h, 1.12 * h), e("#8f94a3"), g, (0, -d / 2 - bd / 2 + 0.15, 0), smooth=False, outline=0.02)
    obj("door", box(0.14 * w, 0.08, 0.26 * h), e("#6e5a7e"), g, (0, yf - 0.03, 0), smooth=False)
    obj("banner", box(0.34 * w, 0.1, 0.11 * h, 0.4 * h), e("#f1ede6"), g, (0, yf - 0.05, 0), smooth=False)
    lm_text("label", label, 0.09 * h, 0.31 * w, "#2a2d38", g, (0, yf - 0.16, 0.455 * h))
    r = 0.075 * h
    obj("clock", cylinder(r, 0.08, 28, -0.04), e("#ffffff"), g, (0, yf - 0.05, 0.84 * h), (math.pi / 2, 0, 0), outline=0.015)
    obj("hand1", box(0.04, 0.03, 0.8 * r, 0.0), e("#20242e"), g, (0, yf - 0.1, 0.84 * h), smooth=False)
    obj("hand2", box(0.7 * r, 0.03, 0.04), e("#20242e"), g, (0.3 * r, yf - 0.1, 0.84 * h), smooth=False)
    for z in (0.12 * h, 0.55 * h):
        for x in (-0.41, -0.29, 0.29, 0.41):
            obj("wframe", box(0.085 * w, 0.05, 0.2 * h), e("#f1ede6"), g, (x * w, -d / 2 - 0.02, z - 0.01 * h), smooth=False)
            obj("glass", box(0.07 * w, 0.06, 0.18 * h), e(P["glass"]), g, (x * w, -d / 2 - 0.03, z), smooth=False)


def lm_shop(g, w, d, h, color, label):
    e = lambda c: env(c)
    obj("body", box(w, d, h), e(color), g, smooth=False, outline=0.03)
    obj("signband", box(w + 0.1, 0.25, 0.26 * h, 0.72 * h), e("#2a2d38"), g, (0, -d / 2 - 0.1, 0), smooth=False, outline=0.02)
    lm_text("label", label, 0.19 * h, 0.9 * w, "#f6f2e8", g, (0, -d / 2 - 0.26, 0.85 * h))
    n = 8
    aw = shade(color, -0.3)
    for i in range(n):
        obj("awn", box(w * 1.02 / n, 1.5, 0.08), e("#f6f2e8" if i % 2 else aw), g, (-w * 0.51 + (i + 0.5) * w * 1.02 / n, -d / 2 - 0.7, 0.58 * h),
            (-0.3, 0, 0), smooth=False, outline=0.012)
    obj("window", box(0.58 * w, 0.06, 0.32 * h), e(P["glass"]), g, (-0.14 * w, -d / 2 - 0.03, 0.12 * h), smooth=False)
    obj("door", box(0.15 * w, 0.06, 0.42 * h), e("#6e5a7e"), g, (0.34 * w, -d / 2 - 0.03, 0), smooth=False)


LANDMARKS = dict(hospital=lm_hospital, civic=lm_civic, tower=lm_tower, school=lm_school, shop=lm_shop)


def build_world(world):
    global P
    P = dict(PALETTE)
    P.update(world.get("palette") or {})
    tm = dict(TIME)
    tm.update(world.get("time") or {})
    layout = world.get("layout") or {}
    rnd = random.Random(7)
    big = lambda n, c, w, d, h, z0, loc: obj(n, box(w, d, h, z0), env(P[c] if c in P else c), loc=loc, smooth=False)
    big("lawn", "lawn", 200, 200, 0.1, -0.13, (0, 0, 0))
    big("walk_near", "walk", 60, 3.0, 0.15, -0.15, (0, -0.2, 0))
    for x in range(-30, 31, 2):
        big("joint", shade(P["walk"], -0.1), 0.03, 3.0, 0.005, 0.0, (x, -0.2, 0))
    big("curb", "curb", 60, 0.25, 0.17, -0.15, (0, 1.42, 0))
    big("road", "road", 60, 7.0, 0.1, -0.2, (0, 5.0, 0))
    for x in range(-29, 30, 3):
        big("dash", "road_line", 1.6, 0.16, 0.01, -0.1, (x, 5.0, 0))
    for y in (1.75, 8.25):
        big("edge", "edge_line", 60, 0.1, 0.01, -0.1, (0, y, 0))
    big("curb_far", "curb", 60, 0.25, 0.17, -0.15, (0, 8.6, 0))
    big("walk_far", "walk", 60, 2.4, 0.15, -0.15, (0, 9.9, 0))
    for h in layout.get("houses", []):
        build_house(h)
    for t in layout.get("trees", []):
        build_tree(t, rnd)
    for lp in layout.get("lamps", []):
        build_lamp(lp)
    roots = {}
    for side, lm in (world.get("landmarks") or {}).items():
        if side not in ("left", "right") or not lm:
            continue
        box_ = dict(LM_DEFAULT[side])
        box_.update((layout.get("landmarks") or {}).get(side) or {})
        kind = lm.get("kind")
        if kind not in LANDMARKS:
            warn(f"unknown landmark kind {kind!r} on {side}, skipped")
            continue
        # +X end landmark faces -X, -X end faces +X; local front is -Y
        g = empty("landmark_" + side, loc=(box_["x"], box_["y"], 0), rot=(0, 0, -math.pi / 2 if box_["x"] > 0 else math.pi / 2))
        LANDMARKS[kind](g, box_["w"], box_["d"], box_["h"], lm.get("color") or LM_COLOR[kind], str(lm.get("label") or ""))
        roots[side] = g
    # lighting, sky: gradient for camera rays, flat ambient grey for light
    sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
    COL.objects.link(sun)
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
    amb_v = tm["ambient"]
    amb_v = (amb_v,) * 3 if isinstance(amb_v, (int, float)) else tuple(amb_v[:3])
    lp, amb, sky, ms = (wn.nodes.new("ShaderNodeLightPath"), wn.nodes.new("ShaderNodeBackground"),
                        wn.nodes.new("ShaderNodeBackground"), wn.nodes.new("ShaderNodeMixShader"))
    amb.inputs[0].default_value = (*amb_v, 1)
    wn.links.new(wr.outputs[0], sky.inputs[0])
    wn.links.new(lp.outputs["Is Camera Ray"], ms.inputs[0]); wn.links.new(amb.outputs[0], ms.inputs[1]); wn.links.new(sky.outputs[0], ms.inputs[2])
    wn.links.new(ms.outputs[0], wn.nodes["World Output"].inputs[0])
    return roots, layout


# ---------------------------------------------------------------- animation
def kf(ob, path, f, val):
    setattr(ob, path, val)
    ob.keyframe_insert(path, frame=f)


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
    elif kind == "cross_arms":
        T, pole, lift = (V(0.13, -0.16, 0.21), V(-0.4, -0.5, -0.8), 0.0) if side == "R" else (V(0.13, -0.25, 0.28), V(-0.4, -0.6, -0.8), 0.0)
    else:
        return None
    sh, el = solve_arm(S, T, pole)
    return sh, el, lift


def animate(chars, frames, N, FPS, seed, scene):
    order = list(chars)
    for ci, cid in enumerate(order):
        c = chars[cid]
        j = c["j"]
        envv = scene["env"].get(cid) or []
        gests = [g for g in scene.get("gestures", []) if g.get("who") == cid]
        faces = [g for g in scene.get("faces", []) if g.get("who") == cid]
        rnd = random.Random(seed * 131 + ci)
        blinks, t = set(), rnd.uniform(1, 3)
        while t * FPS < N:
            blinks.update(int(t * FPS) + k for k in range(-1, 3)); t += rnd.uniform(2.4, 5.0)
        ph = 2.1 * ci
        others = [o for k, o in chars.items() if k != cid]
        fs = j["fs"]

        def ev(f):
            return envv[f] if f < len(envv) else 0.0

        for f in frames:
            t, e = f / FPS, ev(f)
            lo, hi = max(0, f - 10), min(max(N, 1), f + 10)
            talk = min(1.0, 1.8 * sum(ev(i) for i in range(lo, hi)) / max(1, hi - lo))
            lis = 1 - talk
            g1 = math.sin(t * 2.1 + ph) * 0.6 + math.sin(t * 3.3 + 2 * ph) * 0.4
            g2 = math.sin(t * 1.6 + 0.7 + ph) * 0.6 + math.sin(t * 4.0 + ph) * 0.4
            act = {}
            for g in gests:
                w = blend_in(f, g["start"], g["end"], g.get("ramp", 12))
                if w > 0:
                    act[g["gesture"]] = (w, (f - g["start"]) / max(1, g["end"] - g["start"]))
            hip_z = HIP_H + 0.008 * math.sin(t * 1.7 + ph) - 0.012 * talk * abs(math.sin(t * 4.5 + ph))
            spine = [0.04 + talk * (0.05 + 0.04 * g1) + 0.015 * math.sin(t * 0.9 + ph), 0.02 * math.sin(t * 0.7 + ph), talk * 0.06 * g2]
            nod = lis * 0.14 * max(0, math.sin(t * 0.8 + ph)) ** 10
            head = [-0.04 + nod + talk * 0.07 * math.sin(t * 3.0 + ph), 0.06 * math.sin(t * 0.6 + ph) + lis * 0.05,
                    0.08 * math.sin(t * 0.5 + 2 * ph) + talk * 0.06 * g1]
            # arms: -X rotation swings forward, +Y takes the right arm outward
            ra = (-(0.1 + talk * (0.55 + 0.25 * g1)), 0.14 + talk * (0.25 + 0.1 * g2), 0.0)
            rf = (-(0.12 + talk * (1.05 + 0.35 * g2)), 0.0, 0.0)
            la = (-(0.06 + talk * 0.3 * max(0, g2)), -(0.12 + talk * 0.12 * max(0, g1)), 0.0)
            lf = (-(0.15 + talk * 0.8 * max(0, -g1)), 0.0, 0.0)
            lift = 0.0
            mouth_e, smile_add = e, 0.0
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
                smile_add = 0.9 * w
            for kind in ARM_GESTURES:
                if kind not in act:
                    continue
                w, u = act[kind]
                pd = Vector((0, -1, 0.1))
                if kind == "point" and others:
                    tgt = min(others, key=lambda o: abs(o["pos"].x - c["pos"].x))
                    S_w = c["pos"] + Vector((0, 0, (HIP_H + j["R"]["base"].z) * c["look"]["height"]))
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
            kf(j["hips"], "location", f, (0, 0, hip_z))
            kf(j["spine"], "rotation_euler", f, tuple(spine))
            kf(j["head"], "rotation_euler", f, tuple(head))
            kf(j["R"]["sh"], "rotation_euler", f, ra); kf(j["R"]["el"], "rotation_euler", f, rf)
            kf(j["L"]["sh"], "rotation_euler", f, la); kf(j["L"]["el"], "rotation_euler", f, lf)
            for side in ("R", "L"):
                kf(j[side]["sh"], "location", f, j[side]["base"] + Vector((0, 0, lift)))
            kf(j["mouth"], "scale", f, ((1 - 0.15 * mouth_e) * (1 + 0.45 * smile), 1, (0.14 + 1.05 * mouth_e) * (1 - 0.25 * smile)))
            bl = 0.12 if f in blinks or f + 1 in blinks else 1.0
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
                     landmark=(30, 8.0), landmark_wide=(28, 8.0), outro=(34, 5.6))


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


def shot_geometry(sh, chars, layout, aspect):
    """-> (pos0, look, pos1, lens, fstop). Default framings per SPEC section 6."""
    typ = sh.get("type") or "two"
    if typ not in SHOT_DEFAULTS:
        warn(f"shot {sh.get('id')}: unknown type {typ!r}, using 'two'")
        typ = "two"
    lens0, f0 = SHOT_DEFAULTS[typ]
    lens, fstop = sh.get("lens") or lens0, sh.get("fstop") or f0
    cl = list(chars.values())
    me_c = chars.get(sh.get("on")) or cl[0]
    li_c = chars.get(sh.get("listener"))
    if li_c is None:
        oth = [c for c in cl if c is not me_c]
        li_c = min(oth, key=lambda c: abs(c["pos"].x - me_c["pos"].x)) if oth else None
    me = me_c["head"]
    other = li_c["head"] if li_c else me + Vector((1.2, 0, 0))
    xs = [c["pos"].x for c in cl]
    cx, span = sum(xs) / len(xs), max(xs) - min(xs)
    sens = 36.0 if aspect >= 1 else 36.0 * aspect
    hfov_t = sens / 2 / lens  # tan(half horizontal fov)

    def dist(base):  # keep wide groups (3 people) in frame
        return max(base, (span + 1.1) / (2 * hfov_t))

    push = sh.get("push")
    if typ == "wide":
        p0, look, dpush = Vector((cx - 4.5, -7.5, 2.3)), Vector((cx + 0.4, 0.5, 1.2)), 2.0
        p0.y = -max(7.5, dist(7.5))
    elif typ in ("two", "outro"):
        d, hh = (4.6, 1.25) if typ == "two" else (5.5, 1.6)
        p0, look = Vector((cx + 0.15, -dist(d), hh)), Vector((cx, 0.4, 1.12))
        dpush = 0.3 if typ == "two" else -2.2
    elif typ == "ots":
        p0 = toward(other, me, -0.62) + Vector((0, -0.42, 0.05))
        look, dpush = me + Vector((0, 0, -0.12)), 0.12
    elif typ in ("cu", "react"):
        p0 = toward(me, other, 1.55) + Vector((0, -0.75, -0.12))
        look, dpush = me + Vector((0, 0, -0.2)), 0.12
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
    p1 = toward(p0, look, dpush if push is None else push)
    if sh.get("pos"):  # explicit world coords are used verbatim
        p0 = Vector(sh["pos"])
        look = Vector(sh["look"]) if sh.get("look") else look
        p1 = Vector(sh["pos_end"]) if sh.get("pos_end") else p0
    elif sh.get("look"):
        look = Vector(sh["look"])
    return p0, look, p1, lens, fstop


# ---------------------------------------------------------------- main
def pick_engine(scn):
    ids = [i.identifier for i in scn.render.bl_rna.properties["engine"].enum_items]
    scn.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in ids else "BLENDER_EEVEE"


def run():
    global COL
    argv = sys.argv[sys.argv.index("--") + 1:]
    if len(argv) < 2 or argv[1] not in ("stills", "render", "lineup"):
        raise SystemExit("usage: -- <scene.json> <stills|render|lineup> [A-B]")
    scene = json.load(open(argv[0]))
    mode = argv[1]
    rng = tuple(int(x) for x in argv[2].split("-")) if len(argv) > 2 else None
    R = scene["render"]
    FPS, N = R.get("fps", 24), R.get("frames", 1)
    seed = scene.get("seed", 0)
    random.seed(seed)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scn = bpy.context.scene
    COL = scn.collection
    init_materials()
    roots, layout = build_world(scene.get("world") or {})

    cast = scene["cast"]
    if mode == "lineup":
        R = dict(R, width=2400, height=900)
        n = len(cast)
        cast = [dict(c, x=(i - (n - 1) / 2) * 1.15, facing_deg=20.0) for i, c in enumerate(cast)]
    chars = {}
    for c in cast:
        look = resolve_look(c["id"], c.get("look"))
        pos = Vector((c.get("x", 0.0), 0.0, 0.0))
        j = build_character(c["id"], look, pos, c.get("facing_deg", 0.0))
        chars[c["id"]] = dict(j=j, look=look, pos=pos, facing=c.get("facing_deg", 0.0),
                              head=pos + Vector((0, 0, (HIP_H + HEAD_Z) * look["height"])))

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
        frames = sorted(set(range(0, N, 2)) | {N - 1})
        animate(chars, frames, N, FPS, seed, scene)
        for pr in scene.get("props", []):
            root = roots.get((pr.get("target") or "").split(".")[-1])
            if root is None or not pr.get("keys"):
                warn(f"prop target {pr.get('target')!r} not found, skipped")
                continue
            for f, s in prop_keys(pr, N):
                kf(root, "scale", f, (s, s, s))
        shots = scene["shots"]
        for i, sh in enumerate(shots):
            p0, look, p1, lens, fstop = shot_geometry(sh, chars, layout, aspect)
            make_camera(sh["id"], sh["start"], sh["end"], p0, look, lens, p1, fstop, R.get("dof", True))
        scn.camera = bpy.data.objects[shots[0]["id"]]

    if R.get("blend"):
        os.makedirs(os.path.dirname(R["blend"]), exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=R["blend"])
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
