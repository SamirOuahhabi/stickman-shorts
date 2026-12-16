"""Void: an abstract seamless stage (cyclorama). The floor runs to y = size / 2 - R, curves up through radius R and
becomes the back wall, which is far wider than any cam sees. Characters stand around the origin: `center`, `left`,
`right`, a row p1..p6 along X (1 m apart, y = 0) and a ring r1..r8 of radius 2 m facing the middle (r1 in front, then
clockwise seen from above). The floor shifts from floor_color to color along the curve and the wall brightens a little
towards the top, in thin strips with no visible line. Cams stay in front of the stage or above it."""
import math

def mix_hex(a, b, k):
    ca, cb = [int(a[i:i + 2], 16) for i in (1, 3, 5)], [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * k) for x, y in zip(ca, cb))


WIDTH = 60.0  # stage width, far beyond any frame
RING = 2.0


def build(ctx, root, params):
    obj, box = ctx.obj, ctx.box
    size, col, fcol = params["size"], params["color"], params["floor_color"]
    R = min(3.0, size * 0.25)
    ys, hw = size / 2 - R, 12.0  # floor ends (curve starts) at ys; wall height
    blend0, up = 4.0, 8.0  # the colour starts easing 4 m before the curve and is the wall colour 8 m up the wall
    vmax = blend0 + 2 * R + up

    def surface(bm):  # one closed slab: floor, quarter-circle curve, wall; extruded along X
        import bmesh
        pts = [(-40.0, 0.0), (ys, 0.0)] + [(ys + R * math.sin(a), R * (1 - math.cos(a))) for a in (math.pi / 2 * i / 24 for i in range(1, 25))]
        pts.append((ys + R, hw))
        poly = pts + [(ys + R + 0.3, hw), (ys + R + 0.3, -0.3), (-40.0, -0.3)]
        f = bm.faces.new([bm.verts.new((-WIDTH / 2, y, z)) for y, z in poly])
        geom = bmesh.ops.extrude_face_region(bm, geom=[f])["geom"]
        bmesh.ops.translate(bm, vec=(WIDTH, 0, 0), verts=[g for g in geom if isinstance(g, bmesh.types.BMVert)])

    # ONE toon material (two bands: shadow 0.66, lit 0.84; unlike ctx.env there is no brighter third band, so the curved part stays
    # one tone in the sun) whose colour is a smooth ramp over y + z, so floor, curve and wall are one seamless surface
    mat = ctx.toon("void", ctx.hexc(fcol), bands=(0.66, 0.84), cut=0.6)
    try:
        import bpy  # noqa: F401  (not available when the library is checked or tested without Blender)
    except ImportError:
        bpy = None
    if bpy is not None:
        nt = mat.node_tree
        mix = next(n for n in nt.nodes if n.bl_idname == "ShaderNodeMix")
        tc, sep = nt.nodes.new("ShaderNodeTexCoord"), nt.nodes.new("ShaderNodeSeparateXYZ")
        add, scale, off = (nt.nodes.new("ShaderNodeMath") for _ in range(3))
        add.operation, scale.operation, off.operation = "ADD", "MULTIPLY", "ADD"
        scale.inputs[1].default_value, off.inputs[1].default_value = 1 / vmax, (blend0 - ys) / vmax
        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.interpolation = "EASE"
        wall = ctx.hexc(mix_hex(col, "#ffffff", 0.05))
        ramp.color_ramp.elements[0].color = (*ctx.hexc(fcol), 1)
        ramp.color_ramp.elements[1].color = (*wall, 1)
        link = nt.links.new
        link(tc.outputs["Object"], sep.inputs[0])
        link(sep.outputs["Y"], add.inputs[0]); link(sep.outputs["Z"], add.inputs[1])
        link(add.outputs[0], scale.inputs[0]); link(scale.outputs[0], off.inputs[0]); link(off.outputs[0], ramp.inputs[0])
        link(ramp.outputs[0], next(i for i in mix.inputs if i.identifier == "B_Color"))
    parts = dict(backdrop=obj("backdrop", surface, mat, root, (0, 0, 0), smooth=False))
    lines = params["floor_lines"]
    ml = ctx.env(ctx.shade(fcol, -0.22))
    floor = parts["floor"] = ctx.empty("floor", root)  # holds the floor line or grid (empty when there is none)
    if lines == "line":
        obj("floor_line", box(WIDTH, 0.06, 0.006, 0), ml, floor, (0, ys - 1.0, 0), smooth=False)
    elif lines == "grid":
        ext = min(8, int(ys))
        for i in range(-8, 9):
            obj("grid_v", box(0.04, ext + 6, 0.006, 0), ml, floor, (i, (ext - 6) / 2, 0), smooth=False)
        for j in range(-6, ext + 1):
            obj("grid_h", box(16, 0.04, 0.006, 0), ml, floor, (0, j, 0), smooth=False)

    marks = dict(center=dict(pos=[0, 0, 0], facing_deg=0), left=dict(pos=[-1.0, 0, 0], facing_deg=20),
                 right=dict(pos=[1.0, 0, 0], facing_deg=-20))
    for k in range(6):
        marks[f"p{k + 1}"] = dict(pos=[round(k - 2.5, 2), 0, 0], facing_deg=0)
    for k in range(8):
        a = math.radians(45 * k)
        marks[f"r{k + 1}"] = dict(pos=[round(RING * math.sin(a), 3), round(-RING * math.cos(a), 3), 0], facing_deg=(45 * k + 180 + 179) % 360 - 179)
    cams = dict(wide=dict(pos=[0, -7.0, 1.7], look=[0, 0.5, 1.15], lens=24),
                mid=dict(pos=[0, -5.0, 1.5], look=[0, 0.5, 1.1], lens=32),
                close=dict(pos=[0, -3.5, 1.5], look=[0, 0.5, 1.4], lens=40),
                high=dict(pos=[0, -6.5, 4.4], look=[0, 0.5, 0.7], lens=28),
                left=dict(pos=[-3.5, -6.0, 1.6], look=[0, 0.5, 1.1], lens=28),
                right=dict(pos=[3.5, -6.0, 1.6], look=[0, 0.5, 1.1], lens=28),
                top=dict(pos=[0, -0.05, 12.0], look=[0, 0, 0], lens=28))
    cams["establish"] = cams["wide"]
    return dict(marks=marks, cams=cams, parts=parts)
