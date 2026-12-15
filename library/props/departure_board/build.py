"""Flight information board: dark panel hung between two posts (bottom edge at 2.0 m so a person fits under it),
a header row and up to 5 rows; each row's cells (separated by two spaces) get their own columns. Text faces -Y."""

ROW_H, HEAD_H, W = 0.4, 0.55, 4.6


def build(ctx, root, params):
    obj, e, box, txt = ctx.obj, ctx.env, ctx.box, ctx.text
    rows = [r for r in params["rows"].split("|") if r.strip()][:5] or [""]
    h = HEAD_H + ROW_H * len(rows) + 0.15
    z0 = 2.0
    top = z0 + h
    for x in (-W / 2 + 0.2, W / 2 - 0.2):
        obj("post", box(0.14, 0.14, top, 0), e("#4a4f5c"), root, (x, 0.12, 0), smooth=False, outline=0.015)
    obj("panel", box(W, 0.12, h, z0, bevel=0.03), e("#1b2230"), root, smooth=False, outline=0.02)
    obj("headbar", box(W - 0.2, 0.02, HEAD_H - 0.08, top - HEAD_H - 0.02), e("#2f4a73"), root, (0, -0.065, 0), smooth=False)
    y = -0.09
    txt("title", params["title"], 0.34, ctx.ink_flat("#e8f3ff"), root, (0, y, top - HEAD_H / 2 - 0.02), maxw=W - 0.5, extrude=0.02)
    for i, row in enumerate(rows):
        z = top - HEAD_H - 0.08 - ROW_H * (i + 0.5)
        color = "#ffb020" if i == params["highlight"] else "#d7e3f5"
        cells = [c.strip() for c in row.split("  ") if c.strip()]
        k = len(cells)
        wts = (0.4, 0.2, 0.4) if k == 3 else (1 / max(k, 1),) * k
        x = -W / 2 + 0.2
        span = W - 0.4
        for c, wt in zip(cells, wts):
            txt("cell", c, 0.24, ctx.ink_flat(color), root, (x + span * wt / 2, y, z), maxw=span * wt - 0.1, extrude=0.02)
            x += span * wt
    return dict(marks={}, cams={}, parts={})
