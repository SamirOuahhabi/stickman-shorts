"""Teleport out: [start, end]. First 45%: a scan ring sweeps head to feet. Then a bright column swells around the
figure, the figure is hidden behind it (root scale -> 0 at 65%) and the column shoots up and thins away. The figure
stays hidden after end.
Channels keyed: the effect OWNS the target root scale inside [start, end]: one key on every frame, b until the hide
frame, 0 from it through end, plus end+1 = 0 (the engine's own keys must come after that or agree). The engine
places (location) the target at or before start. Also keys the ring and column objects this effect creates."""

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
    ring = marker(ctx, root, "out_ring", ctx.torus(0.5, 0.03, 40, 8, axis="Z"), col)
    beam = marker(ctx, root, "out_column", ctx.cylinder(0.55, 2.0, 32), bright)
    start, end = round(start), round(end)
    n = max(end - start, 1)
    hide = start + max(round(0.65 * n), 1)
    for f in range(start, end + 2):
        s = b if f < hide else 0.0
        ctx.kf(root, "scale", f, (s, s, s))
    for f in range(start - 1, end + 2):
        t = (f - start) / n
        s_ring = b if 0 <= t <= 0.45 else 0.0
        ctx.kf(ring, "location", f, (0, 0, (top - top * min(t / 0.45, 1.0)) * b))
        ctx.kf(ring, "scale", f, (s_ring,) * 3)
        if t < 0.45 or t > 1.0:
            k = z = 0.0
        elif t < 0.65:
            k = min((t - 0.45) / 0.1, 1.0)  # swells to full width
            z = 1.0
        else:
            k = 1.0 - (t - 0.65) / 0.35  # thins away while stretching up
            z = 1.0 + 0.8 * (t - 0.65) / 0.35
        ctx.kf(beam, "scale", f, (k * b, k * b, z * b))
