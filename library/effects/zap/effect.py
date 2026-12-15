"""Zap: describe me  (placeholder effect: a scale pop; edit me, then: stickman library preview zap)

Contract (docs/LIBRARY.md): apply(ctx, target, start, end, params) keyframes whatever it needs over frames
[start, end] and leaves the target as it should stay after `end`. `target` is a cast member's joint dict (use
target["root"]) or a prop/set part object."""


def apply(ctx, target, start, end, params):
    ob = target["root"] if isinstance(target, dict) else target
    s = ob.scale.x
    mid = (start + end) // 2
    ctx.kf(ob, "scale", start, (s, s, s))
    ctx.kf(ob, "scale", mid, (s * params["pop"],) * 3)
    ctx.kf(ob, "scale", end, (s, s, s))
