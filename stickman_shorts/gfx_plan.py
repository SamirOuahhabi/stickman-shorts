"""Graphics layer, part 2: layout of every element and its state at every frame (SPEC 13.3).
`Plan.state(frame)` is everything the page needs to draw that frame: positions in output pixels, opacity, scale, draw-on progress, visible steps,
counter values, typed characters. Pure Python: text is measured through `measure(strings, weight, family) -> widths at 100 px` (a browser, or a stand-in)."""
import copy
import math
import re
import zlib

from . import graphics as G
from .graphics import clamp, ease, lerp

HAS_PLATE = ("title", "chapter", "lower_third", "label", "callout", "counter", "bar_chart", "line_chart", "diagram", "timeline")
LH = 1.15  # line height, a multiple of the font size
R = lambda v: round(v, 2)


class Item:
    """one resolved graphics item: spec, merged tokens, template parameters, normalised anchors, and (after `layout`) its static geometry"""

    def __init__(self, raw, tokens, template, params):
        raw = self.raw = G.norm_anchors(copy.deepcopy(raw))
        self.id, self.type, self.at, self.until = raw["id"], raw["type"], raw["at"], raw["until"]
        self.tk = G.merge_tokens(tokens, raw.get("style"))
        if "plate" in raw:  # the item's own `plate` beats the style token
            self.tk["plate"] = raw["plate"]
        self.auto_plate = self.tk["plate"] == "auto"  # decided after layout from the measured contrast (gfx_render.resolve_auto_plates); off until then
        if self.auto_plate:
            self.tk["plate"] = False
        self.look = self.tk["look"]
        if self.look != "clean":  # the sticker look: a box is the element's own sticker, so `plate` is a per-item choice and its default comes from the look
            self.auto_plate = False
            self.tk["plate"] = raw["plate"] if isinstance(raw.get("plate"), bool) else self.type in G.LOOKS[self.look]["plate"]
        self.tpl, self.params = template, params
        self.mode = raw.get("mode", "overlay")
        self.steps, self.emph, self.moves, self.trans = (raw.get(k, []) for k in ("steps", "emphasize", "move", "transform"))
        self.edits = [e for e in self.steps if "node" in e or "edge" in e]  # a diagram step that recolours or removes a box or arrow does not reveal anything
        self.steps = [e for e in self.steps if "node" not in e and "edge" not in e]
        self.reveal = raw.get("reveal", "together")
        d = self.tk
        self.vin = {**dict(verb="fade", dur=d["dur_in"], ease=d["ease"]), **raw.get("in", {})}
        self.vout = {**dict(verb="fade", dur=d["dur_out"], ease=d["ease"]), **raw.get("out", {})}
        self.L = None


# ---------------------------------------------------------------- looks (SPEC 13.1): everything below is inert for the clean look
def metrics(it):
    return G.LOOKS[it.look]["metrics"]


def tilt(it):
    """degrees an element is turned in a look that tilts: the look's size per type, the sign from a hash of the id (the same on every render)"""
    mag = metrics(it).get("tilts", {}).get(it.type, 0.0) if it.look != "clean" else 0.0
    return mag * (1 if zlib.crc32(it.id.encode()) & 1 else -1)


def plate_drawn(it):
    return bool(it.tk["plate"] and it.type in HAS_PLATE)


def boxed(it):
    """does the element draw a sticker box (outline and hard shadow)"""
    return it.look != "clean" and (plate_drawn(it) or it.type == "image" or (it.type == "highlight" and bool(it.raw.get("text"))))


def outline_px(it, cx):
    """how far the ink outline of a stroke reaches beyond it (0 in the clean look)"""
    return metrics(it)["outline"] * it.tk["stroke"] * cx.k if it.look != "clean" else 0.0


def halo(it, cx, roles):
    """the room text without a box leaves for its ink outline: half of the widest outline of its roles"""
    if it.look == "clean":
        return 0.0
    ts = metrics(it)["text_stroke"]
    return max(ts["number"] if r == "number" else ts["title"] if r == "title" else ts["other"] for r in roles) / 2 * cx.k


def foot_rect(it, cx, bx, by, w, h, sx=1.0, sy=1.0, rot=0.0):
    """the box [x0, y0, x1, y1] an element covers on the picture: its rectangle scaled and turned about its centre, plus a sticker's outline ring and hard shadow"""
    m, k = metrics(it), cx.k
    th = math.radians(abs(rot))
    fw, fh = w * sx * math.cos(th) + h * sy * math.sin(th), w * sx * math.sin(th) + h * sy * math.cos(th)
    ring = it.tk["stroke"] * k if it.type == "image" else outline_px(it, cx) if it.type in ("box", "circle") else 0.0
    mx, my = bx + w / 2, by + h / 2
    x0, y0, x1, y1 = mx - fw / 2 - ring, my - fh / 2 - ring, mx + fw / 2 + ring, my + fh / 2 + ring
    if boxed(it):
        x1, y1 = x1 + m["shadow"][0] * k, y1 + m["shadow"][1] * k
    return [x0, y0, x1, y1]


def text_color(it, name):
    """the colour of text part `name`: ink (muted for a sub line and edge labels) in the clean look; in the sticker look ink on a cream or sunflower box, light with an ink outline otherwise"""
    c = it.tk["colors"]
    if it.look == "clean":
        return c["muted"] if name == "sub" or name.startswith("elab") else c["ink"]
    if it.type == "label" and plate_drawn(it):
        return c["light"]
    if boxed(it) or it.type in ("diagram", "bar_chart", "line_chart", "timeline"):
        return c["ink"] if not name.startswith("elab") else c["light"]
    return c["accent"] if name == "num" and it.type in ("counter", "chapter") else c["light"]


def plate_fill(it):
    """the colour of the box behind the text: the paper colour, the pill colour for a pill"""
    c = it.tk["colors"]
    return c["pill"] if it.look != "clean" and it.type in metrics(it)["pill"] else c["paper"]


def outline_color(it):
    """the colour of every ink outline of the sticker look: `ink`, unless that is too close (under 3:1) to what it outlines (text fills, the box fill), then `paper`, else whichever of the two
    contrasts more. A per-item ink equal to the fill can never make the outline vanish."""
    c = it.tk["colors"]
    fills = [plate_fill(it)] if plate_drawn(it) else [c["accent"]] if it.type == "highlight" else [c["light"], c["accent"]]
    worst = lambda col: min(G.contrast(col, f) for f in fills)
    for col in (c["ink"], c["paper"]):
        if worst(col) >= 3:
            return col
    return max((c["ink"], c["paper"]), key=worst)


def pop_scale(it, p):
    """the sticker's pop: scale lo -> hi -> 1 over the build progress p (0..1); the exit runs it backwards"""
    lo, hi = metrics(it)["pop"]
    return lerp(lo, hi, p / 0.6) if p < 0.6 else lerp(hi, 1.0, (p - 0.6) / 0.4)


class Ctx:
    def __init__(self, W, H, fps, frames, tokens, measure, tracks=None, images=None):
        self.W, self.H, self.fps, self.frames = W, H, fps, frames
        self.k = min(W, H) / 1080
        s = tokens["safe_area"]
        self.safe = (W * s["left"] / 100, H * s["top"] / 100, W * (1 - s["right"] / 100), H * (1 - s["bottom"] / 100))
        self.measure, self.tracks, self.images, self._w, self._tr = measure, tracks or {}, images or {}, {}, {}

    def width(self, tk, weight):
        """f(string) -> width of the string at 1 px in the item's font"""
        fam = G.css_family(tk["font"]["family"])

        def w(s):
            key = (fam, weight, s)
            if key not in self._w:
                self._w[key] = self.measure([s], weight, fam)[0] / 100
            return self._w[key]
        return w

    def track(self, a, tk):
        pol = a.get("offscreen", tk["offscreen"])
        key = (G.anchor_key(a), pol)
        if key[0] not in self.tracks:
            raise G.GraphicsError(f"no projected positions for the 3D anchor {key[0]} -> run: stickman resolve <dir> (graphics need build/anchors.json)")
        if key not in self._tr:
            self._tr[key] = G.Track(self.tracks[key[0]], pol)
        return self._tr[key]


# ---------------------------------------------------------------- anchors -> points
def point(cx, tk, a, f):
    """-> (x px, y px, (pivot x, pivot y), visible) of anchor dict `a` at frame f"""
    if "grid" in a:
        fx, fy, px, py = G.GRID[a["grid"]]
        x0, y0, x1, y1 = cx.safe
        piv = a.get("pivot") or (px, py)
        return x0 + fx * (x1 - x0) + a.get("x", 0) * cx.W / 100, y0 + fy * (y1 - y0) + a.get("y", 0) * cx.H / 100, tuple(piv), True
    x, y, vis = cx.track(a, tk).at(f)
    piv = tuple(a.get("pivot") or G.DEFAULT_PIVOT_3D)
    if x is None:
        return None, None, piv, False
    return x * cx.W + a.get("dx", 0) * cx.W / 100, y * cx.H + a.get("dy", 0) * cx.H / 100, piv, vis or a.get("offscreen", tk["offscreen"]) == "hold"  # hold keeps showing it


def anchor_at(cx, it, f):
    """the element's anchor after its `move` entries: each moves from where the previous one left it (3D anchors keep tracking while it moves)"""
    def ev(k):
        if k == 0:
            return point(cx, it.tk, it.raw.get("anchor") or dict(grid="center"), f)
        m = it.moves[k - 1]
        prev = ev(k - 1)
        if f < m["at"]:
            return prev
        cur = point(cx, it.tk, m["to"], f)
        d = m.get("dur", 0.0) * cx.fps
        e = 1.0 if d <= 0 else ease(m.get("ease") or it.tk["ease"], (f - m["at"]) / d)
        if prev[0] is None or cur[0] is None:
            return cur if e >= 0.5 else prev
        return (lerp(prev[0], cur[0], e), lerp(prev[1], cur[1], e), (lerp(prev[2][0], cur[2][0], e), lerp(prev[2][1], cur[2][1], e)), prev[3] and cur[3] if e < 1 else cur[3])
    return ev(len(it.moves))


# ---------------------------------------------------------------- per-frame animation values
def verb_vals(verb, p):
    """(opacity, scale, draw-on progress, typed share) of a verb at eased progress p (1 = shown)"""
    if verb == "fade":
        return p, 1.0, 1.0, 1.0
    if verb == "scale":
        return min(1.0, p * 2), 0.6 + 0.4 * p, 1.0, 1.0
    if verb == "draw_on":
        return 1.0, 1.0, p, 1.0
    if verb == "type_on":
        return 1.0, 1.0, 1.0, p
    return 1.0, 1.0, 1.0, 1.0


class Anim:
    pass


def animate(it, cx, f):
    """the in/out/emphasis/transform values of an item at frame f, or None when it is not shown (it.at <= f < it.until)"""
    if not it.at <= f < it.until:
        return None
    a, fps, tk = Anim(), cx.fps, it.tk
    din, dout = it.vin["dur"] * fps, it.vout["dur"] * fps
    a.pin = 1.0 if din <= 0 else ease(it.vin["ease"], (f - it.at) / din)
    a.pout = 0.0 if dout <= 0 else ease(it.vout["ease"], (f - (it.until - dout)) / dout)
    oi, si, di, ti = verb_vals(it.vin["verb"], a.pin)
    oo, so, do, to = verb_vals(it.vout["verb"], 1 - a.pout)
    a.o, a.s, a.d, a.ty = oi * oo, si * so, min(di, do), min(ti, to)
    a.d_in, a.d_out = di, do
    a.clock = a.pin if not it.steps else None  # build clock of multi-item elements
    tr = lambda key, base: G.chain(f, base, [{"at": e["at"], "dur": e.get("dur", 0), "ease": e.get("ease"), "to": e[key]} for e in it.trans if key in e], fps, tk["ease"])
    a.o *= tr("opacity", 1.0)
    a.s *= tr("scale", 1.0)
    a.rot = tr("rotate", 0.0)
    a.pulse, a.color, a.underline = {}, {}, 0.0
    for e in it.emph:
        d = max(e.get("dur", 0.6) * fps, 1e-6)
        u = (f - e["at"]) / d
        hold = e.get("hold", it.type == "diagram" and e["effect"] == "color")  # a box emphasised by colour stays so (hold: false for a flash)
        if u < 0 or (u > 1 and not (hold and e["effect"] != "pulse")):
            continue
        u = min(u, 1.0)
        env = math.sin(math.pi * u) if e["effect"] == "pulse" else (1.0 if hold and u >= 0.2 else min(u / 0.2, (1 - u) / 0.2, 1.0))
        j = e.get("item")
        if e["effect"] == "pulse":
            a.pulse[j] = max(a.pulse.get(j, 0.0), env * e.get("amount", 0.12))
        elif e["effect"] == "color":
            a.color[j] = max(a.color.get(j, 0.0), env)
        else:
            a.underline = max(a.underline, env)
    return a


def item_progress(it, cx, f, a, n):
    """build progress 0..1 of each of n items: by `steps` (step i reveals items ceil(i*n/N) to ceil((i+1)*n/N) - 1, each over the step's duration),
    else by the in-clock (together: all at once; sequence: one after another)"""
    out = []
    if it.steps:
        N = len(it.steps)
        for j in range(n):
            i = max(i for i in range(N) if math.ceil(i * n / N) <= j)
            s = it.steps[i]
            d = (s.get("dur", it.tk["dur_step"])) * cx.fps
            out.append(0.0 if f < s["at"] else (1.0 if d <= 0 else ease(s.get("ease") or it.tk["ease"], (f - s["at"]) / d)))
    else:
        c = a.clock
        out = [c] * n if it.reveal == "together" else [ease("out_cubic", clamp(c * n - j)) for j in range(n)]
    return [min(p, a.d_out) for p in out]


# ---------------------------------------------------------------- text blocks
def text_block(it, cx, specs, max_w=None, pad=0.5, gap=0.25, plate=True, max_h=None, ref=None, outl=True):
    """lay out text parts [(name, text, role)] stacked and centred: shrink to the minimum size, then wrap, never wider than the safe area.
    -> dict(parts=[dict(name, role, lines, size, weight, w, h, y)], padx, pady, w, h) in px at the output size"""
    tk, k = it.tk, cx.k
    sw = cx.safe[2] - cx.safe[0]
    s0 = tk["sizes"][ref or specs[0][2]] * k
    if plate:
        kx, ky = (1.0, 1.0) if it.look == "clean" else (1.25, 0.75)  # a sticker's text sits further from its outline sideways than above and below
        padx, pady = pad * s0 * kx, pad * s0 * 0.7 * ky
    else:
        padx = pady = halo(it, cx, [r for _, _, r in specs]) if outl else 0.0
    avail = min(max_w or sw, sw) - 2 * padx
    mh = (max_h or (cx.safe[3] - cx.safe[1])) - 2 * pady
    parts = []
    for name, text, role in specs:
        size, weight = tk["sizes"][role] * k, tk["weights"][role]
        r = G.fit_text(cx.width(tk, weight), text, size, size * tk["min_size"], avail, mh, LH)
        parts.append(dict(r, name=name, role=role, weight=weight, text="\n".join(r["lines"])))
    y = pady
    for p in parts:
        p["y"] = y
        y += p["h"] + gap * s0
    h = y - gap * s0 + pady
    return dict(parts=parts, padx=padx, pady=pady, w=max(p["w"] for p in parts) + 2 * padx, h=h, overflow=any(p["overflow"] for p in parts), gap=gap * s0)


def visible_chars(parts, it, a, wp):
    """characters shown of the concatenated part texts: type-on share and revealed words (wp = progress of each word, or None)"""
    full = "\n".join(p["text"] for p in parts)
    n = len(full)
    if a.ty < 1:
        n = min(n, int(n * a.ty))
    if wp is not None:
        ends = [m.end() for m in re.finditer(r"\S+", full)]
        shown = sum(1 for v in wp if v > 0)
        n = min(n, ends[shown - 1] if shown else 0)
    return n


def text_parts(parts, nchars, tb, align="center"):
    """state parts of a text block with `nchars` characters visible (the rest is laid out invisibly so the typed text never jumps)"""
    out, used = {}, 0
    for p in parts:
        t = p["text"]
        shown = max(0, min(len(t), nchars - used))
        used += len(t) + 1
        css = dict(left=R(tb["padx"]), top=R(p["y"]), width=R(tb["w"] - 2 * tb["padx"]), height=R(p["h"]), fontSize=f"{p['size']}px",
                   fontWeight=str(p["weight"]), lineHeight=str(LH), textAlign=align)
        out[p["name"]] = dict(t=t[:shown], r=t[shown:], css=css)
    return out


def words_of(specs_text):
    return len(re.findall(r"\S+", specs_text))


# ---------------------------------------------------------------- geometry helpers
def box_size(it, cx, default=None, square=False):
    sz = it.raw.get("size") or {}
    dw, dh = default or G.DEFAULT_SIZE.get(it.type, (40, 12))
    w = sz.get("w", dw) * cx.W / 100
    h = (w if square and "h" not in sz else sz.get("h", dh) * cx.H / 100)
    sw, sh = cx.safe[2] - cx.safe[0], cx.safe[3] - cx.safe[1]
    return min(w, sw), min(h, sh)


def clip_to_rect(cx_, cy_, w, h, tx, ty):
    """point where the segment from the rectangle's centre to (tx, ty) leaves the rectangle (centre cx_, cy_; size w x h)"""
    dx, dy = tx - cx_, ty - cy_
    if abs(dx) < 1e-9 and abs(dy) < 1e-9:
        return cx_, cy_
    t = min((w / 2) / abs(dx) if dx else 1e18, (h / 2) / abs(dy) if dy else 1e18)
    return cx_ + dx * t, cy_ + dy * t


def kfmt(it):
    return it.raw.get("format") or {}


def px(v):
    return f"{R(v)}px"


# ---------------------------------------------------------------- layouts and drawing per element
def lay_text(it, cx):
    r = it.raw
    t = it.type
    uc = it.params.get("uppercase")
    up = (lambda s: s.upper()) if uc else (lambda s: s)
    if t == "title":
        specs = [("text", up(r["text"]), "title")] + ([("sub", r["sub"], "body")] if r.get("sub") else [])
    elif t == "chapter":
        specs = ([("num", r["number"], "number")] if r.get("number") else []) + [("text", up(r["text"]), "title")] + ([("sub", r["sub"], "body")] if r.get("sub") else [])
    elif t == "lower_third":
        specs = [("text", up(r["text"]), "label")] + ([("sub", r["sub"], "body")] if r.get("sub") else [])
    elif t == "callout":
        specs = [("text", up(r["text"]), "label")]
    else:
        specs = [("text", up(r["text"]), "label")]
    sz = r.get("size") or {}
    tb = text_block(it, cx, specs, max_w=sz["w"] * cx.W / 100 if "w" in sz else None, pad=it.params.get("pad", 0.5), plate=it.tk["plate"])
    return dict(tb=tb, w=tb["w"], h=tb["h"], align=it.params.get("align", "center"), words=words_of(" ".join(s[1] for s in specs)))


def draw_text(it, cx, f, a, x, y, vis):
    L, tb = it.L, it.L["tb"]
    wp = item_progress(it, cx, f, a, L["words"]) if it.steps else None
    n = visible_chars(tb["parts"], it, a, wp)
    parts = text_parts(tb["parts"], n, tb, L["align"])
    p0 = tb["parts"][0 if it.type != "chapter" or len(tb["parts"]) == 1 else (1 if tb["parts"][0]["name"] == "num" else 0)]
    if p0["name"] == "text" and a.underline > 0:
        ux = tb["padx"] + (tb["w"] - 2 * tb["padx"] - p0["w"]) / (2 if L["align"] == "center" else 1e9)
        uh = max(2.0, it.tk["stroke"] * cx.k * 0.7)
        parts["underline"] = dict(css=dict(left=R(ux), top=R(p0["y"] + p0["h"] - uh - p0["size"] * 0.04), width=R(p0["w"] * a.underline), height=R(uh)))
    if it.look == "clean":
        parts["bar"] = dict(css=dict(left=0, top=0, width=px(max(2.0, it.tk["stroke"] * cx.k)), height=px(tb["h"])))
    else:  # inside the box's outline
        bw = it.tk["stroke"] * cx.k
        parts["bar"] = dict(css=dict(left=R(bw), top=R(bw), width=px(bw * 1.5), height=px(tb["h"] - 2 * bw)))
    root_css = {} if a.d >= 1 else dict(clipPath=f"inset(0 {R(100 * (1 - a.d))}% 0 0)")
    return dict(parts=parts, css=root_css)


def lay_callout(it, cx):
    return lay_text(it, cx)


def lay_box(it, cx):
    w, h = box_size(it, cx, square=it.type == "circle")
    L = dict(w=w, h=h, words=0)
    if it.raw.get("text"):
        L["tb"] = text_block(it, cx, [("text", it.raw["text"], "label")], max_w=w * 0.9, plate=False, max_h=h * 0.8)
        L["words"] = words_of(it.raw["text"])
    return L


def draw_shape(it, cx, f, a, x, y, vis):
    L, tk, k = it.L, it.tk, cx.k
    sw = tk["stroke"] * k
    w, h = L["w"], L["h"]
    parts = {}
    if it.type == "box":
        parts["shape"] = dict(a=dict(x=R(sw / 2), y=R(sw / 2), width=R(w - sw), height=R(h - sw), rx=R(tk["radius"] * k), pathLength="1", **{"stroke-dasharray": "1", "stroke-dashoffset": R(1 - a.d)}))
    else:
        parts["shape"] = dict(a=dict(cx=R(w / 2), cy=R(h / 2), rx=R((w - sw) / 2), ry=R((h - sw) / 2), pathLength="1", **{"stroke-dasharray": "1", "stroke-dashoffset": R(1 - a.d)}))
    if "tb" in L:
        tb = L["tb"]
        wp = item_progress(it, cx, f, a, L["words"]) if it.steps else None
        tb2 = dict(tb, padx=0.0)
        parts.update(text_parts(tb["parts"], visible_chars(tb["parts"], it, a, wp), dict(tb2, w=w * 0.9), "center"))
        for p in parts.values():
            if "css" in p and "fontSize" in p["css"]:
                p["css"]["left"] = R(w * 0.05)
                p["css"]["top"] = R((h - tb["h"]) / 2 + float(p["css"]["top"]))
        if a.underline > 0:
            p0 = tb["parts"][0]
            uh = max(2.0, sw * 0.7)
            parts["underline"] = dict(css=dict(left=R((w - p0["w"]) / 2), top=R((h - tb["h"]) / 2 + p0["y"] + p0["h"] - uh), width=R(p0["w"] * a.underline), height=R(uh)))
    return dict(parts=parts, css={})


def lay_highlight(it, cx):
    r = it.raw
    if r.get("text"):
        sz = r.get("size") or {}
        tb = text_block(it, cx, [("text", r["text"], "label")], max_w=sz["w"] * cx.W / 100 if "w" in sz else None, plate=False, outl=False)
        s = tb["parts"][0]["size"]
        kx, ky = (1.0, 1.0) if it.look == "clean" else (1.8, 1.6)  # a sticker patch has room for its outline
        return dict(tb=tb, w=tb["w"] + 0.5 * s * kx, h=tb["h"] + 0.2 * s * ky, words=words_of(r["text"]), dx=0.25 * s * kx, dy=0.1 * s * ky)
    w, h = box_size(it, cx)
    return dict(w=w, h=h, words=0, dx=0.0, dy=0.0)


def draw_highlight(it, cx, f, a, x, y, vis):
    L = it.L
    parts = {"mark": dict(css=dict(left=0, top=0, width=px(L["w"] * a.d), height=px(L["h"])))}
    if "tb" in L:
        tb = L["tb"]
        wp = item_progress(it, cx, f, a, L["words"]) if it.steps else None
        tp = text_parts(tb["parts"], visible_chars(tb["parts"], it, a, wp), dict(tb, padx=L["dx"]), "center")
        tp["text"]["css"]["top"] = R(L["dy"])
        parts.update(tp)
        if a.underline > 0:
            p0 = tb["parts"][0]
            uh = max(2.0, it.tk["stroke"] * cx.k * 0.7)
            parts["underline"] = dict(css=dict(left=R(L["dx"] + (tb["w"] - p0["w"]) / 2), top=R(L["dy"] + p0["h"] - uh), width=R(p0["w"] * a.underline), height=R(uh)))
    return dict(parts=parts, css={})


def lay_image(it, cx):
    r = it.raw
    dims = cx.images.get(it.id)
    sz = r.get("size") or {}
    w, h = box_size(it, cx)
    if dims and "h" not in sz:
        h = min(w * dims[1] / dims[0], cx.safe[3] - cx.safe[1])
        w = h * dims[0] / dims[1] if h < w * dims[1] / dims[0] else w
    return dict(w=w, h=h, words=0)


def draw_image(it, cx, f, a, x, y, vis):
    return dict(parts={"img": dict(a={"src": f"@img:{it.id}", "alt": it.raw.get("alt", "")})}, css={} if a.d >= 1 else dict(clipPath=f"inset(0 {R(100 * (1 - a.d))}% 0 0)"))


def lay_counter(it, cx):
    r = it.raw
    c = r["count"]
    fmt = c.get("format")
    vals = [c["from"], c["to"]] + [s["value"] for s in it.steps] + [t["value"] for t in it.trans if "value" in t]
    longest = max((G.number(v, fmt) for v in vals), key=len)
    widest = max((G.number(v, fmt) for v in vals), key=lambda s: cx.width(it.tk, it.tk["weights"]["number"])(s))
    specs = [("num", widest, "number")] + ([("text", r["text"], "body")] if r.get("text") else [])
    tb = text_block(it, cx, specs, pad=it.params.get("pad", 0.5), plate=it.tk["plate"])
    return dict(tb=tb, w=tb["w"], h=tb["h"], words=0, longest=longest, fmt=fmt)


def counter_value(it, cx, f):
    c = it.raw["count"]
    ent = [dict(at=c.get("at", it.at), dur=c.get("dur", 1.2), ease=c.get("ease"), to=c["to"])]
    ent += [dict(at=s["at"], dur=s.get("dur", it.tk["dur_step"]), ease=s.get("ease"), to=s["value"]) for s in it.steps]
    ent += [dict(at=t["at"], dur=t.get("dur", 0), ease=t.get("ease"), to=t["value"]) for t in it.trans if "value" in t]
    return G.chain(f, c["from"], ent, cx.fps, it.tk["ease"])


def draw_counter(it, cx, f, a, x, y, vis):
    L, tb = it.L, it.L["tb"]
    v = counter_value(it, cx, f)
    parts = text_parts(tb["parts"], 10 ** 6, tb, "center")
    shown = G.number(v, L["fmt"])
    nchars = len(shown)
    if a.ty < 1:
        nchars = int(nchars * a.ty)
    parts["num"]["t"], parts["num"]["r"] = shown[:nchars], ""
    parts["num"]["value"] = v
    if a.underline > 0:
        p0 = tb["parts"][0]
        uh = max(2.0, it.tk["stroke"] * cx.k * 0.7)
        parts["underline"] = dict(css=dict(left=R(tb["padx"] + (tb["w"] - 2 * tb["padx"] - p0["w"]) / 2), top=R(p0["y"] + p0["h"] - uh), width=R(p0["w"] * a.underline), height=R(uh)))
    return dict(parts=parts, css={} if a.d >= 1 else dict(clipPath=f"inset(0 {R(100 * (1 - a.d))}% 0 0)"), value=v)


# ---- charts
def chart_geometry(it, cx, n, label_texts):
    """plate box, plot area and fitted label size shared by the bars/points of a chart"""
    tk, k = it.tk, cx.k
    w, h = box_size(it, cx)
    s_lab = tk["sizes"]["body"] * k * 0.85
    pad = 0.5 * s_lab
    slot = (w - 2 * pad) / n
    wf = cx.width(tk, tk["weights"]["body"])
    fits = [G.fit_text(wf, t, s_lab, s_lab * tk["min_size"], slot * 0.94, 2 * s_lab * LH + 1, LH) for t in label_texts]
    size = min(f_["size"] for f_ in fits)
    fits = [G.fit_text(wf, t, size, size, slot * 0.94, None, LH) for t in label_texts]
    lab_h = max(f_["h"] for f_ in fits)
    s_val = tk["sizes"]["body"] * k
    val_h = s_val * LH if it.raw.get("value_labels", True) else 0.0
    base = h - pad - lab_h - 0.3 * size
    return dict(w=w, h=h, pad=pad, slot=slot, fits=fits, lab_size=size, lab_h=lab_h, base=base, top=pad + val_h + 0.2 * s_val, s_val=s_val, val_h=val_h, words=0)


def lay_bar_chart(it, cx):
    d = it.raw["data"]
    L = chart_geometry(it, cx, len(d), [r["label"] for r in d])
    vals = [r["value"] for r in d] + [v for t in it.trans for v in t.get("values", [])]
    L["vmax"] = it.raw.get("max") or max(max(vals), 1e-9)
    L["bw"] = L["slot"] * 0.62
    L["n"] = len(d)
    return L


def values_at(it, cx, f):
    base = [r["value"] for r in it.raw["data"]]
    return G.chain(f, base, [dict(at=t["at"], dur=t.get("dur", 0), ease=t.get("ease"), to=t["values"]) for t in it.trans if "values" in t], cx.fps, it.tk["ease"])


def label_parts(L, i, x_center, p):
    fi = L["fits"][i]
    return dict(t="\n".join(fi["lines"]), css=dict(left=R(x_center - L["slot"] / 2), top=R(L["base"] + 0.3 * L["lab_size"]), width=R(L["slot"]), height=R(fi["h"]),
                                                    fontSize=f"{L['lab_size']}px", lineHeight=str(LH), opacity=R(p), textAlign="center"))


def draw_bar_chart(it, cx, f, a, x, y, vis):
    L, tk = it.L, it.tk
    n = L["n"]
    P = item_progress(it, cx, f, a, n)
    vals = values_at(it, cx, f)
    parts = {"axis": dict(a=dict(x1=R(L["pad"] * 0.5), x2=R(L["w"] - L["pad"] * 0.5), y1=R(L["base"]), y2=R(L["base"])), css=dict(opacity=R(a.d_in)))}
    maxh = L["base"] - L["top"]
    for i in range(n):
        p, xc = P[i], L["pad"] + L["slot"] * (i + 0.5)
        hh = maxh * clamp(vals[i] / L["vmax"]) * p
        pulse = a.pulse.get(i, 0.0)
        c = a.color.get(i, 0.0)
        parts[f"bar.{i}"] = dict(css=dict(left=R(xc - L["bw"] / 2), top=R(L["base"] - hh), width=R(L["bw"]), height=R(max(hh, 0)), background=G.mix(tk["colors"]["accent"], tk["colors"]["ink"], c),
                                          transform=f"scaleX({R(1 + pulse)})" if pulse else "none"), h=hh < 0.5)
        parts[f"lab.{i}"] = label_parts(L, i, xc, p)
        if L["val_h"]:
            parts[f"val.{i}"] = dict(t=G.number(vals[i] * p, kfmt(it)), css=dict(left=R(xc - L["slot"] / 2), top=R(L["base"] - hh - L["s_val"] * LH - 0.2 * L["s_val"]), width=R(L["slot"]), height=R(L["s_val"] * LH),
                                                                         fontSize=f"{L['s_val']}px", fontWeight=str(tk["weights"]["number"]), lineHeight=str(LH), opacity=R(p), textAlign="center"), h=p <= 0)
    return dict(parts=parts, css={})


def lay_line_chart(it, cx):
    d = it.raw["data"]
    L = chart_geometry(it, cx, len(d), [r["label"] for r in d])
    vals = [r["value"] for r in d] + [v for t in it.trans for v in t.get("values", [])]
    L["vmax"], L["vmin"] = it.raw.get("max", max(vals)), it.raw.get("min", min(0, min(vals)))
    if L["vmax"] <= L["vmin"]:
        L["vmax"] = L["vmin"] + 1
    L["n"] = len(d)
    return L


def draw_line_chart(it, cx, f, a, x, y, vis):
    L, tk, k = it.L, it.tk, cx.k
    n = L["n"]
    vals = values_at(it, cx, f)
    P = item_progress(it, cx, f, a, n)
    if it.steps:
        s = sum(P[1:])
    else:
        s = clamp(a.clock if a.clock is not None else 1.0) * (n - 1)
        s = min(s, (n - 1) * a.d_out)
    ptx = lambda i: L["pad"] + L["slot"] * (i + 0.5)
    pty = lambda v: L["base"] - (L["base"] - L["top"]) * clamp((v - L["vmin"]) / (L["vmax"] - L["vmin"]))
    pts = [(ptx(i), pty(vals[i])) for i in range(n)]
    path = [pts[0]]
    for i in range(1, n):
        if s >= i:
            path.append(pts[i])
        else:
            if s > i - 1:
                path.append((lerp(pts[i - 1][0], pts[i][0], s - i + 1), lerp(pts[i - 1][1], pts[i][1], s - i + 1)))
            break
    parts = {"axis": dict(a=dict(x1=R(L["pad"] * 0.5), x2=R(L["w"] - L["pad"] * 0.5), y1=R(L["base"]), y2=R(L["base"])), css=dict(opacity=R(a.d_in))),
             "path": dict(a=dict(d="M " + " L ".join(f"{R(px_)} {R(py_)}" for px_, py_ in path)), h=len(path) < 2)}
    r = max(3.0, tk["stroke"] * k * 0.9)
    for i in range(n):
        vis_i = clamp(s - i + 1) if i else clamp(max(s, P[0] if it.steps else a.pin) * 4)
        c = a.color.get(i, 0.0)
        pulse = a.pulse.get(i, 0.0)
        parts[f"dot.{i}"] = dict(a=dict(cx=R(pts[i][0]), cy=R(pts[i][1]), r=R(r * (1 + pulse * 2)), fill=G.mix(tk["colors"]["accent"], tk["colors"]["ink"], c)), css=dict(opacity=R(vis_i)), h=vis_i <= 0)
        parts[f"lab.{i}"] = label_parts(L, i, ptx(i), vis_i)
        if L["val_h"]:
            parts[f"val.{i}"] = dict(t=G.number(vals[i], kfmt(it)), css=dict(left=R(ptx(i) - L["slot"] / 2), top=R(pts[i][1] - r - L["s_val"] * LH - 0.1 * L["s_val"]), width=R(L["slot"]), height=R(L["s_val"] * LH),
                                                                          fontSize=f"{L['s_val']}px", fontWeight=str(tk["weights"]["number"]), lineHeight=str(LH), opacity=R(vis_i), textAlign="center"), h=vis_i <= 0)
    return dict(parts=parts, css={})


# ---- diagram and timeline
def lay_diagram(it, cx):
    tk = it.tk
    kw = G.diagram_geometry(it.raw, cx.W, cx.H, tk, cx.width(tk, tk["weights"]["label"]))
    r = G.diagram_fit(**kw, lh=LH)
    if not r["ok"]:
        raise G.GraphicsError(f"graphics {it.id}: {G.diagram_message(it.raw, r)}")
    ids = {nd["id"]: i for i, nd in enumerate(it.raw["nodes"])}
    nev, eev = {}, {}
    for e in it.edits:  # the steps that recolour or remove, per box and per arrow (sorted by cue)
        (nev.setdefault(ids[e["node"]], []) if "node" in e else eev.setdefault(e["edge"], [])).append(e)
    return dict(w=r["w"], h=r["h"], nw=r["nw"], nh=r["nh"], size=r["size"], fits=r["fits"], ctr=r["ctr"], ids=ids, n=len(ids), words=0, edge_size=r["size"] * 0.7, cols=r["cols"], rows=r["rows"], nev=nev, eev=eev)


def edit_state(it, cx, base, events, f):
    """(tone style, removal progress 0..1) of a box or arrow at frame f: the base tone changed by the steps that recolour it (blended over the step's duration), and the step that removes it"""
    colors, tk = it.tk["colors"], it.tk
    cur, name, rem = G.tone_style(colors, base), base, 0.0
    for e in events:
        if f < e["at"]:
            break
        d = e.get("dur", tk["dur_step"]) * cx.fps
        p = 1.0 if d <= 0 else ease(e.get("ease") or tk["ease"], (f - e["at"]) / d)
        if e.get("remove"):
            rem = max(rem, p)
        else:
            new = G.tone_style(colors, e["tone"])
            cur = dict(fill=G.mix(cur["fill"], new["fill"], p), ink=G.mix(cur["ink"], new["ink"], p), border=G.mix(cur["border"], new["border"], p), weight=lerp(cur["weight"], new["weight"], p))
            if p >= 0.5:
                name = e["tone"]
    return dict(cur, name=name), rem


def draw_diagram(it, cx, f, a, x, y, vis):
    L, tk, k = it.L, it.tk, cx.k
    n = L["n"]
    P = item_progress(it, cx, f, a, n)
    sk = it.look != "clean"
    m = metrics(it)
    sw = tk["stroke"] * k * (m["node_stroke"] if sk else 0.7)
    parts = {}
    nodes, edges = it.raw["nodes"], it.raw.get("edges") or []
    for i, (cxn, cyn) in enumerate(L["ctr"]):
        t, rem = edit_state(it, cx, nodes[i].get("tone", "neutral"), L["nev"].get(i, []), f)
        tname = t["name"]
        P[i] *= 1 - rem  # a removed box leaves the way it came: faded and shrunk, its place stays empty (the others hold position)
        p = P[i]
        pulse = a.pulse.get(i, 0.0)
        c = a.color.get(i, 0.0)
        if c:  # emphasis: a plain box takes the accent tone, a coloured one keeps its tone; either way the outline gets heavier and the box grows
            tgt = G.tone_style(tk["colors"], "accent") if t["name"] in ("neutral", "muted") else t
            t = dict(fill=G.mix(t["fill"], tgt["fill"], c), ink=G.mix(t["ink"], tgt["ink"], c), border=G.mix(t["border"], tgt["border"], c), weight=lerp(t["weight"], tgt["weight"], c) * (1 + 0.5 * c))
        sc = (0.85 + 0.15 * p) * (1 + pulse) * (1 + 0.06 * c)
        fi = L["fits"][i]
        ncss = dict(left=R(cxn - L["nw"] / 2), top=R(cyn - L["nh"] / 2), width=R(L["nw"]), height=R(L["nh"]), fontSize=f"{L['size']}px", fontWeight=str(tk["weights"]["label"]),
                    lineHeight=str(LH), opacity=R(p), transform=f"scale({R(sc)})" if sc != 1 else "none", borderColor=t["border"], background=t["fill"], color=t["ink"],
                    borderWidth=px(sw * t["weight"]))
        if sk:  # a sticker: tilted (alternating), the accent box turned further and larger, popping in
            acc = max(c, 1.0 if tname == "accent" else 0.0)
            turn = lerp(m["tilt"] * (-1 if i % 2 == 0 else 1), m["accent_tilt"], acc)
            sc = pop_scale(it, p) * lerp(1.0, m["accent_scale"], acc) * (1 + pulse)
            ncss.update(opacity=R(min(1.0, p * 3)), transform=f"rotate({R(turn + (1 - p) * -6 * (-1 if i % 2 == 0 else 1))}deg) scale({R(sc)})",
                        boxShadow=f"{R(m['shadow'][0] * k)}px {R(m['shadow'][1] * k)}px 0 {t['border']}")
        parts[f"node.{i}"] = dict(t="\n".join(fi["lines"]), css=ncss, h=p <= 0)
    for j, e in enumerate(edges):
        ia, ib = L["ids"][e["from"]], L["ids"][e["to"]]
        (ax, ay), (bx, by) = L["ctr"][ia], L["ctr"][ib]
        te, rem = edit_state(it, cx, e.get("tone", "neutral"), L["eev"].get(j, []), f)
        p = min(P[ia], P[ib]) * (1 - rem)
        col = tk["colors"]["ink"] if te["name"] == "neutral" else tk["colors"]["muted"] if te["name"] == "muted" else tk["colors"][te["name"]]
        if sk and te["name"] == "neutral":
            col = tk["colors"]["light"]  # a light arrow with an ink outline, like the captions
        sw_e = sw * te["weight"] * (0.75 if sk else 1.0)
        gap = sw_e * 1.5 if not sk else sw_e * 0.5 + m["shadow"][0] * k
        grow = 1.0 if not sk else 1.08
        x1, y1 = clip_to_rect(ax, ay, L["nw"] * grow + gap, L["nh"] * grow + gap, bx, by)
        x2, y2 = clip_to_rect(bx, by, L["nw"] * grow + gap, L["nh"] * grow + gap, ax, ay)
        ln = math.hypot(x2 - x1, y2 - y1)
        hl = min(sw_e * 3.4, ln * 0.4)
        ux, uy = ((x2 - x1) / ln, (y2 - y1) / ln) if ln > 1e-6 else (1.0, 0.0)
        ex, ey = x2 - ux * hl * 0.8, y2 - uy * hl * 0.8  # the shaft ends inside the arrow head so the two meet
        parts[f"edge.{j}"] = dict(a=dict(x1=R(x1), y1=R(y1), x2=R(x1 + (ex - x1) * p), y2=R(y1 + (ey - y1) * p)), css=dict(stroke=col, strokeWidth=px(sw_e)), h=p <= 0 or ln < 2)
        hx, hy = x1 + (x2 - x1) * p, y1 + (y2 - y1) * p
        parts[f"head.{j}"] = dict(a=dict(points=f"{R(hx)},{R(hy)} {R(hx - ux * hl - uy * hl * 0.5)},{R(hy - uy * hl + ux * hl * 0.5)} {R(hx - ux * hl + uy * hl * 0.5)},{R(hy - uy * hl - ux * hl * 0.5)}"),
                                  css=dict(fill=col), h=p < 0.98 or ln < 2)
        if e.get("text"):
            parts[f"elab.{j}"] = dict(t=e["text"], css=dict(left=R((x1 + x2) / 2), top=R((y1 + y2) / 2), fontSize=f"{L['edge_size']}px", opacity=R(p)), h=p <= 0.5)
    return dict(parts=parts, css={})


def lay_timeline(it, cx):
    tk, k = it.tk, cx.k
    w, h = box_size(it, cx)
    ev = it.raw["events"]
    n = len(ev)
    s = tk["sizes"]["body"] * k * 0.9
    pad = max(0.12 * w, 1.0 * s)
    if all("pos" in e for e in ev):
        lo, hi = min(e["pos"] for e in ev), max(e["pos"] for e in ev)
        xs = [pad + (e["pos"] - lo) / (hi - lo if hi > lo else 1) * (w - 2 * pad) for e in ev]
    else:
        xs = [pad + i * (w - 2 * pad) / (n - 1) for i in range(n)]
    order = sorted(range(n), key=lambda i: xs[i])
    gaps = [xs[b] - xs[a] for a, b in zip(order, order[1:])]
    maxw = max(min(2 * (min(gaps) if gaps else w), w * 0.4) * 0.92, 2 * s)
    wf = cx.width(tk, tk["weights"]["body"])
    texts = [e["label"] + (("\n" + e["text"]) if e.get("text") else "") for e in ev]
    fits = [G.fit_text(wf, t, s, s * tk["min_size"], maxw, h / 2 - 1.5 * s, LH) for t in texts]
    size = min(f_["size"] for f_ in fits)
    fits = [G.fit_text(wf, t, size, size, maxw, None, LH) for t in texts]
    return dict(w=w, h=h, xs=xs, fits=fits, size=size, maxw=maxw, n=n, words=0, axis_y=h / 2, pad=pad, order=order)


def draw_timeline(it, cx, f, a, x, y, vis):
    L, tk, k = it.L, it.tk, cx.k
    n = L["n"]
    P = item_progress(it, cx, f, a, n)
    sw = tk["stroke"] * k * (0.7 if it.look == "clean" else metrics(it)["node_stroke"])
    ay = L["axis_y"]
    parts = {"axis": dict(a=dict(x1=R(L["pad"] * 0.5), y1=R(ay), x2=R(L["pad"] * 0.5 + (L["w"] - L["pad"]) * a.d_in), y2=R(ay)))}
    rank = {i: r for r, i in enumerate(L["order"])}
    r = sw * 2.0
    for i in range(n):
        p, up = P[i], rank[i] % 2 == 0
        c, pulse = a.color.get(i, 0.0), a.pulse.get(i, 0.0)
        xi = L["xs"][i]
        fi = L["fits"][i]
        stem = 1.1 * L["size"]
        ty = ay - stem - fi["h"] if up else ay + stem
        parts[f"dot.{i}"] = dict(a=dict(cx=R(xi), cy=R(ay), r=R(r * p * (1 + pulse * 2)), fill=G.mix(tk["colors"]["accent"], tk["colors"]["ink"], c)), h=p <= 0)
        parts[f"stem.{i}"] = dict(a=dict(x1=R(xi), y1=R(ay), x2=R(xi), y2=R(ay + (ty + (fi["h"] if up else 0) - ay) * p)), h=p <= 0)
        parts[f"ev.{i}"] = dict(t="\n".join(fi["lines"]), css=dict(left=R(xi - L["maxw"] / 2), top=R(ty), width=R(L["maxw"]), height=R(fi["h"]), fontSize=f"{L['size']}px", lineHeight=str(LH), opacity=R(p),
                                                                    textAlign="center", color=G.mix(tk["colors"]["ink"], tk["colors"]["accent"], c)), h=p <= 0)
    return dict(parts=parts, css={})


# ---- vector elements: arrow, line, bracket; the callout's leader line
def vec_points(it, cx, f, keys):
    pts = []
    for k_ in keys:
        x, y, _, vis = point(cx, it.tk, it.raw[k_], f)
        if x is None or not vis:
            return None
        pts.append((x, y))
    return pts


def draw_vector(it, cx, f, a, pts):
    tk, k = it.tk, cx.k
    sw = tk["stroke"] * k
    ow = outline_px(it, cx)
    (x1, y1), (x2, y2) = pts[:2]
    ln = math.hypot(x2 - x1, y2 - y1)
    ux, uy = ((x2 - x1) / ln, (y2 - y1) / ln) if ln > 1e-6 else (1.0, 0.0)
    if it.type == "line":
        return dict(parts={"line": dict(a=dict(x1=R(x1), y1=R(y1), x2=R(x2), y2=R(y2), pathLength="1", **{"stroke-dasharray": "1", "stroke-dashoffset": R(1 - a.d)}))}, css={}, bbox=bb(pts, sw + ow))
    if it.type == "arrow":
        hl = min(sw * 3.4, ln * 0.5)
        ex, ey = x2 - ux * hl * 0.8, y2 - uy * hl * 0.8
        hx, hy = x2, y2
        parts = {"line": dict(a=dict(x1=R(x1), y1=R(y1), x2=R(ex), y2=R(ey), pathLength="1", **{"stroke-dasharray": "1", "stroke-dashoffset": R(1 - a.d)})),
                 "head": dict(a=dict(points=f"{R(hx)},{R(hy)} {R(hx - ux * hl - uy * hl * 0.5)},{R(hy - uy * hl + ux * hl * 0.5)} {R(hx - ux * hl + uy * hl * 0.5)},{R(hy - uy * hl - ux * hl * 0.5)}"), h=a.d < 0.97)}
        return dict(parts=parts, css={}, bbox=bb(pts, sw * 2 + ow))
    depth = it.raw.get("depth", 12) / 100 * ln
    side = 1 if it.raw.get("side", "left") == "left" else -1
    nx, ny = uy * side, -ux * side  # the side the bracket opens to is where its tip points away from
    rr = min(depth * 0.5, ln * 0.12)

    def loc(u, v):
        return (x1 + ux * u + nx * v, y1 + uy * u + ny * v)
    seq = [("M", [loc(0, 0)]), ("Q", [loc(0, depth / 2), loc(ln / 4, depth / 2)]), ("L", [loc(ln / 2 - rr, depth / 2)]), ("Q", [loc(ln / 2, depth / 2), loc(ln / 2, depth)]),
           ("Q", [loc(ln / 2, depth / 2), loc(ln / 2 + rr, depth / 2)]), ("L", [loc(3 * ln / 4, depth / 2)]), ("Q", [loc(ln, depth / 2), loc(ln, 0)])]
    d = " ".join(c + " " + " ".join(f"{R(px_)} {R(py_)}" for px_, py_ in ps) for c, ps in seq)
    parts = {"path": dict(a=dict(d=d, pathLength="1", **{"stroke-dasharray": "1", "stroke-dashoffset": R(1 - a.d)}))}
    box = bb(pts + [loc(ln / 2, depth)], sw + ow)
    L = it.L
    if "tb" in L:
        tb = L["tb"]
        tipx, tipy = loc(ln / 2, depth)
        gap = 0.4 * tb["parts"][0]["size"]
        cxl = tipx + nx * (gap + abs(nx) * tb["w"] / 2 + abs(ny) * 0.0) + 0
        cyl = tipy + ny * (gap + abs(ny) * tb["h"] / 2)
        cxl = tipx + nx * (gap + abs(nx) * tb["w"] / 2)
        wp = item_progress(it, cx, f, a, L["words"]) if it.steps else None
        tp = text_parts(tb["parts"], visible_chars(tb["parts"], it, a, wp), dict(tb, padx=0.0), "center")
        for p in tp.values():
            p["css"]["left"] = R(cxl - tb["w"] / 2)
            p["css"]["top"] = R(cyl - tb["h"] / 2 + float(p["css"]["top"]))
            p["css"]["opacity"] = R(a.d)
        parts.update(tp)
        box = bb([(box[0], box[1]), (box[2], box[3]), (cxl - tb["w"] / 2, cyl - tb["h"] / 2), (cxl + tb["w"] / 2, cyl + tb["h"] / 2)], 0)
    return dict(parts=parts, css={}, bbox=box)


def bb(pts, pad):
    return [R(min(p[0] for p in pts) - pad), R(min(p[1] for p in pts) - pad), R(max(p[0] for p in pts) + pad), R(max(p[1] for p in pts) + pad)]


def lay_bracket(it, cx):
    if not it.raw.get("text"):
        return dict(words=0)
    sz = it.raw.get("size") or {}
    tb = text_block(it, cx, [("text", it.raw["text"], "label")], max_w=(sz["w"] * cx.W / 100 if "w" in sz else cx.W * 0.5), plate=False)
    return dict(tb=tb, words=words_of(it.raw["text"]))


LAYOUT = dict(title=lay_text, chapter=lay_text, lower_third=lay_text, label=lay_text, callout=lay_callout, box=lay_box, circle=lay_box, highlight=lay_highlight, image=lay_image,
              counter=lay_counter, bar_chart=lay_bar_chart, line_chart=lay_line_chart, diagram=lay_diagram, timeline=lay_timeline, bracket=lay_bracket, arrow=lambda it, cx: dict(words=0),
              line=lambda it, cx: dict(words=0))
DRAW = dict(title=draw_text, chapter=draw_text, lower_third=draw_text, label=draw_text, callout=draw_text, box=draw_shape, circle=draw_shape, highlight=draw_highlight, image=draw_image,
            counter=draw_counter, bar_chart=draw_bar_chart, line_chart=draw_line_chart, diagram=draw_diagram, timeline=draw_timeline)


# ---------------------------------------------------------------- the plan
class Plan:
    """every item laid out for one output size; `state(f)` is what is drawn at frame f"""

    def __init__(self, items, cx):
        self.items, self.cx = items, cx
        for it in items:
            it.L = LAYOUT[it.type](it, cx)

    def relayout(self, it):
        it.L = LAYOUT[it.type](it, self.cx)

    def active(self, f):
        return [it for it in self.items if it.at <= f < it.until]

    def visible_frames(self):
        return sorted({f for it in self.items for f in range(it.at, min(it.until, self.cx.frames))})

    def vars(self, it, ink=None):
        tk, k = it.tk, self.cx.k
        c = tk["colors"]
        v = {"--ink": ink or c["ink"], "--paper": c["paper"], "--accent": c["accent"], "--muted": c["muted"], "--stroke": px(tk["stroke"] * k), "--radius": px(tk["radius"] * k),
             "--shadow": f"0 {R(4 * k)}px {R(14 * k)}px rgba(0,0,0,.35)" if tk["shadow"] else "none",
             "--text-shadow": f"0 0 {R(6 * k)}px {c['paper']}, 0 0 {R(2 * k)}px {c['paper']}" if tk["shadow"] and not (tk["plate"] and it.type in HAS_PLATE) else "none",  # text without a plate gets a halo in the paper colour,
             "--plate-bg": c["paper"] if tk["plate"] and it.type in HAS_PLATE else "transparent",
             "--font": G.css_family(tk["font"]["family"])}
        if it.look != "clean":
            m, ts = metrics(it), metrics(it)["text_stroke"]
            drawn = plate_drawn(it) or boxed(it)
            oc = outline_color(it)
            v.update({"--ink": c["ink"], "--oc": oc, "--light": c["light"], "--pill": c["pill"], "--bw": px(tk["stroke"] * k), "--ow": px(outline_px(it, self.cx)), "--text-shadow": "none",
                      "--plate-bg": plate_fill(it) if plate_drawn(it) else "transparent", "--pl-bw": px(tk["stroke"] * k) if drawn else "0px",
                      "--pl-shadow": f"{R(m['shadow'][0] * k)}px {R(m['shadow'][1] * k)}px 0 {oc}" if drawn else "none",
                      "--radius": "999px" if it.type in m["pill"] else px(tk["radius"] * k),
                      "--ts": px(ts["other"] * k), "--ts-num": px(ts["number"] * k), "--ts-title": px(ts["title"] * k),
                      "--mark-op": "1" if it.raw.get("text") else str(it.params.get("strength", 0.45)),
                      "--on": "0" if boxed(it) else "1", "--of": (c["light"] if it.type == "label" else c["ink"]) if boxed(it) else c["light"], "--of-num": c["ink"] if boxed(it) else c["accent"]})
        for name, val in it.params.items():
            v[f"--p-{name.replace('_', '-')}"] = str(val).lower() if isinstance(val, bool) else str(val)
        return v

    def state(self, f):
        """{"boards": [...], "els": [...]}: the full state of every element shown at frame f (the dict the page draws with draw(state))"""
        cx = self.cx
        boards, els = [], []
        for it in self.items:
            a = animate(it, cx, f)
            if a is None:
                continue
            st = self.item_state(it, cx, f, a)
            if st is None:
                continue
            if it.mode == "board":
                boards.append(dict(id=it.id, color=it.tk["colors"]["board"], o=R(clamp(a.o))))  # fade and scale fade the board with the content, the other verbs cut it in
            els.append(st)
        return dict(frame=f, boards=boards, els=els)

    def item_state(self, it, cx, f, a):
        L = it.L
        ink = G.mix(it.tk["colors"]["ink"], it.tk["colors"]["accent"], a.color.get(None, 0.0)) if a.color.get(None) else None
        base = dict(id=it.id, tpl=it.tpl, type=it.type, o=R(clamp(a.o)), sx=R(a.s * (1 + a.pulse.get(None, 0.0))), sy=R(a.s * (1 + a.pulse.get(None, 0.0))), rot=R(a.rot), vars=self.vars(it, ink))
        if it.look != "clean":
            base["look"] = it.look
        if it.type in ("arrow", "line", "bracket"):
            pts = vec_points(it, cx, f, ("from", "to"))
            if pts is None:
                return None
            r = draw_vector(it, cx, f, a, pts)
            return dict(base, x=0, y=0, w=cx.W, h=cx.H, parts=r["parts"], css=r["css"], bbox=r["bbox"], sx=1, sy=1)
        x, y, piv, vis = anchor_at(cx, it, f)
        if x is None or not vis:
            return None
        w, h = L["w"], L["h"]
        x0, y0, x1, y1 = cx.safe
        bx, by = x - piv[0] * w, y - piv[1] * h
        if it.look == "clean":
            bx, by = (clamp(bx, x0, max(x0, x1 - w)), clamp(by, y0, max(y0, y1 - h)))
            foot = [bx, by, bx + w, by + h]
        else:  # the tilted, outlined, shadowed footprint stays inside the safe area, not just the rectangle
            turn = tilt(it)
            base["rot"] = R(a.rot + turn)
            fx0, fy0, fx1, fy1 = foot_rect(it, cx, 0, 0, w, h, 1.0, 1.0, turn)
            bx, by = (clamp(bx, x0 - fx0, max(x0 - fx0, x1 - fx1)), clamp(by, y0 - fy0, max(y0 - fy0, y1 - fy1)))
            foot = foot_rect(it, cx, bx, by, w, h, base["sx"], base["sy"], a.rot + turn)
        r = DRAW[it.type](it, cx, f, a, bx, by, vis)
        st = dict(base, x=R(bx), y=R(by), w=R(w), h=R(h), parts=r["parts"], css=r["css"], bbox=[R(v) for v in foot])
        if "value" in r:
            st["value"] = r["value"]
        if it.type == "callout":
            ttx, tty, _, tvis = point(cx, it.tk, it.raw["target"], f)
            if ttx is None or not tvis:
                return None
            sx_, sy_ = clip_to_rect(bx + w / 2, by + h / 2, w, h, ttx, tty)
            sw = it.tk["stroke"] * cx.k
            ln = math.hypot(ttx - sx_, tty - sy_)
            r_dot = sw * 1.6
            ex, ey = (ttx - (ttx - sx_) / ln * r_dot * 0.5, tty - (tty - sy_) / ln * r_dot * 0.5) if ln > 1e-6 else (ttx, tty)
            st["parts"]["leader"] = dict(a=dict(x1=R(sx_ - bx), y1=R(sy_ - by), x2=R(sx_ - bx + (ex - sx_) * a.d), y2=R(sy_ - by + (ey - sy_) * a.d)), h=ln < 1)
            st["parts"]["dot"] = dict(a=dict(cx=R(ttx - bx), cy=R(tty - by), r=R(r_dot)), h=a.d < 0.97)
            st["bbox"] = bb([(bx, by), (bx + w, by + h), (ttx, tty)], sw) if it.look == "clean" else bb([(st["bbox"][0], st["bbox"][1]), (st["bbox"][2], st["bbox"][3]), (ttx, tty)], sw + outline_px(it, cx))
        return st

    def dump(self):
        """JSON-able states of every frame where something is shown (build/graphics_states.json)"""
        return {str(f): self.state(f) for f in self.visible_frames()}
