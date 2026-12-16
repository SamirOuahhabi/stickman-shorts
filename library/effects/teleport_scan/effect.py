"""Teleport scan: a glowing horizontal ring sweeps down the figure from head to feet over [start, end].
Channels keyed: only on the ring object that this effect creates (location.z every frame, scale to show/hide it).
The target itself is never keyed, so the figure stays visible and other keys on it are untouched."""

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
    ring = marker(ctx, root, "scan_ring", ctx.torus(0.5, 0.03, 40, 8, axis="Z"), params["color"])
    start, end = round(start), round(end)
    n = max(end - start, 1)
    for f in range(start, end + 1):
        t = (f - start) / n
        ctx.kf(ring, "location", f, (0, 0, (top - top * t) * b))
        ctx.kf(ring, "scale", f, (b, b, b))
    ctx.kf(ring, "scale", end + 1, (0, 0, 0))  # gone after the span
    ctx.kf(ring, "scale", start - 1, (0, 0, 0))  # and hidden before it
