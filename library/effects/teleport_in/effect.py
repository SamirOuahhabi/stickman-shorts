"""Teleport in: [start, end]. A bright column grows around the (still hidden) spot, the figure appears inside it at
50% (root scale 0 -> b), then the column thins away revealing the figure while a ring sweeps feet to head.
Leaves the figure visible at exactly its base scale.
Channels keyed: the effect OWNS the target root scale inside [start, end]: one key on every frame, 0 until the show
frame, base_scale from it through end. The engine hides the target before this effect and places (location) it at
or before start. Also keys the ring and column objects this effect creates."""

def root_of(target):
    return target["root"] if isinstance(target, dict) else target


def base_scale(ob):
    """the figure's own uniform scale (its height factor): the engine stores it as root["base_scale"]; falls back to
    the current scale (which can be 0 while hidden), then 1.0"""
    return float(ob.get("base_scale") or ob.scale.x or 1.0)


def marker(ctx, root, name, builder, color):
    """glowing object NOT parented to the figure (a child would vanish with the figure's scale 0); a Copy Location
    constraint with offset makes it follow the figure's root, its own location.z is the height above the feet"""
    ob = ctx.obj(name, builder, ctx.ink_flat(color), None)
    con = ob.constraints.new("COPY_LOCATION")
    con.target, con.use_offset = root, True
    return ob


def apply(ctx, target, start, end, params):
    root = root_of(target)
    b = base_scale(root)
    top = float(root.get("char_top") or 1.95)  # the figure's height at scale 1 (set by the engine for the bean design)
    col, bright = params["color"], ctx.shade(params["color"], 0.75)
    ring = marker(ctx, root, "in_ring", ctx.torus(0.5, 0.03, 40, 8, axis="Z"), col)
    beam = marker(ctx, root, "in_column", ctx.cylinder(0.55, 2.0, 32), bright)
    start, end = round(start), round(end)
    n = max(end - start, 1)
    show = start + max(round(0.5 * n), 1)
    for f in range(start, end + 1):
        s = b if f >= show else 0.0
        ctx.kf(root, "scale", f, (s, s, s))
    for f in range(start - 1, end + 2):
        t = (f - start) / n
        if t < 0 or t > 1.0:
            k = z = 0.0
        elif t < 0.5:
            k = min(t / 0.15, 1.0)  # column grows
            z = min(t / 0.3, 1.0)
        else:
            k = 1.0 - (t - 0.5) / 0.5  # thins away
            z = 1.0
        ctx.kf(beam, "scale", f, (k * b, k * b, z * b))
        up = max((t - 0.5) / 0.5, 0.0)
        ctx.kf(ring, "location", f, (0, 0, top * up * b))
        ctx.kf(ring, "scale", f, ((b,) * 3) if 0.5 < t < 1.0 else (0, 0, 0))
