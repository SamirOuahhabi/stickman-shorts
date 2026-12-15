"""timeline + captions config -> ASS file (chunked captions + opening title).

shortcut: chunk timing is proportional to characters, not word timestamps; use ElevenLabs
convert-with-timestamps (or Whisper) for word-exact captions if drift becomes visible.
"""
import functools
import platform
import re
import shutil
import subprocess

from .config import STYLE_DEFAULTS, CliError, parse_cue, preset_file, q


@functools.lru_cache(maxsize=None)
def font(family=STYLE_DEFAULTS["captions"]["font"]):
    """`family` if fontconfig has it, else whatever fontconfig substitutes, else a platform default."""
    if shutil.which("fc-match"):
        r = subprocess.run(["fc-match", "-f", "%{family}", family], capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.split(",")[0].strip()
    return "Helvetica" if platform.system() == "Darwin" else family


def style_of(cfg):
    """The resolved style.captions block (defaults when a hand-built cfg has none)."""
    return (cfg.get("style") or STYLE_DEFAULTS)["captions"]


def esc(text):
    """ASS override-block characters in user text: braces would start a tag, a backslash an escape."""
    return text.replace("\\", "/").replace("{", "(").replace("}", ")")


def ts(sec):
    cs = int(round(sec * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def ass_color(hexc):
    h = hexc.lstrip("#")
    return f"&H00{h[4:6]}{h[2:4]}{h[0:2]}".upper().replace("&H", "&H", 1)


def chunks(text, max_words=4, max_chars=20):
    words = [w for w in esc(text).replace("...", "…").split() if re.search(r"\w", w)]
    out, cur = [], []
    for w in words:
        if cur and (len(cur) >= max_words or len(" ".join(cur + [w])) > max_chars):
            out.append(cur)
            cur = []
        cur.append(w)
        if w[-1] in ".?!,…":
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return [" ".join(c) for c in out]


def timed_chunks(line, cap, fps):
    """[(text, start_s, end_s)] for one timeline line."""
    s, e = line["start"] / fps, line["end"] / fps
    cs = chunks(line.get("display") or line["text"], cap["max_words"], cap["max_chars"])
    total = sum(len(c) + 3 for c in cs)
    out, t = [], s
    for c in cs:
        d = (e - s) * (len(c) + 3) / total
        out.append((c.upper() if cap["uppercase"] else c, t, t + d))
        t += d
    return out


CHAR_W = 0.58  # average glyph width / font size for the bold sans


def card_windows(cfg, tl):
    """[(card index, card, start frame, end frame)] with cues resolved on the timeline; overlapping non-corner cards are an error."""
    styles, fps, out = preset_file("styles")["cards"], tl["fps"], []
    for i, cd in enumerate(cfg["cards"]):
        a = max(0, parse_cue(cd["at"], tl["lines"], fps, (cfg.get("style") or STYLE_DEFAULTS)["shots"]["preroll"]))
        if a >= tl["frames"]:
            raise CliError(f"cards[{i}] starts after the end ({tl['frames'] / fps:.1f} s) -> stickman set {q(str(cfg['root']))} 'cards[{i}].at=<cue>'")
        out.append((i, cd, a, min(tl["frames"], a + max(2, round(cd.get("dur", styles[cd["style"]]["dur"]) * fps)))))
    for n, (i, c, a, e) in enumerate(out):
        for j, c2, a2, e2 in out[:n]:
            if "corner" not in (c["style"], c2["style"]) and a < e2 and a2 < e:
                raise CliError(f"cards[{i}] overlaps cards[{j}] in time (only a corner card may overlap another card) "
                               f"-> move one: stickman set {q(str(cfg['root']))} 'cards[{i}].at=<cue>'")
    return out


def counter_value(cd, frame, start, end, fps):
    """Counter number at `frame`: ease-out over the first 75 % of the card, then holds `to`."""
    t = min(1.0, (frame - start) / max(1.0, 0.75 * (end - start)))
    return cd["from"] + (cd["to"] - cd["from"]) * (1 - (1 - t) ** 3), t >= 1.0


def fmt_counter(cd, v):
    """'-$1,000.50 workers': sign before the prefix, never '-0.00'."""
    dec = cd.get("decimals", 0)
    r = round(v, dec)
    return ("-" if r < 0 else "") + esc(cd.get("prefix", "")) + f"{abs(r):,.{dec}f}" + esc(cd.get("suffix", ""))


def fit(size, chars, W, pop=1.0):
    """Font size that keeps `chars` glyphs inside 90 % of the width (cards never wrap)."""
    return round(min(size, 0.9 * W / (CHAR_W * max(chars, 1) * pop)))


def card_events(cfg, tl, windows):
    """(style lines, event lines) for the cards (mux-only, SPEC 9.4); all on Layer 2 above the captions."""
    W, H, fps = cfg["width"], cfg["height"], tl["fps"]
    k, styles = min(W, H) / 1080, preset_file("styles")["cards"]
    anchors, fam = style_of(cfg)["card_anchors"], style_of(cfg)["font"]  # card_anchors: fractions of H
    ev = []
    for i, cd, a, e in windows:
        st, sp = cd["style"], styles[cd["style"]]
        y = round(H * anchors[st][cd.get("pos", sp["pos"])])
        txt = esc(cd.get("text", ""))
        t0, t1 = ts(a / fps), ts(e / fps)
        name = "Card" + st.capitalize()
        if st == "stamp":
            fs = fit(sp["size"] * k, len(txt), W, 1.35)
            ev.append(f"Dialogue: 2,{t0},{t1},{name},,0,0,0,,{{\\an5\\q2\\fs{fs}\\pos({W // 2},{y})\\frz-4\\fscx135\\fscy135\\t(0,120,\\fscx100\\fscy100)\\fad(0,200)}}{txt}")
        elif st == "banner":
            fs = fit(sp["size"] * k, len(txt), W)
            bh = round(fs * 2)
            ev.append(f"Dialogue: 2,{t0},{t1},{name},,0,0,0,,{{\\an7\\p1\\1c&H000000&\\1a&H4D&\\move({-W},{y - bh // 2},0,{y - bh // 2},0,150)}}"
                      f"m 0 0 l {W} 0 l {W} {bh} l 0 {bh}")
            ev.append(f"Dialogue: 2,{t0},{t1},{name},,0,0,0,,{{\\an5\\q2\\fs{fs}\\move({-W // 2},{y},{W // 2},{y},0,150)}}{txt}")
        elif st == "corner":
            ev.append(f"Dialogue: 2,{t0},{t1},{name},,0,0,0,,{{\\an7\\q2\\pos({round(40 * k)},{y})}}{txt}")
        else:
            fs = fit(sp["size"] * k, max(len(fmt_counter(cd, cd["from"])), len(fmt_counter(cd, cd["to"]))), W)
            for f in range(a, e, 2):
                v, done = counter_value(cd, f, a, e, fps)
                col = ass_color(sp["down"] if cd["to"] < cd["from"] else sp["up"] if cd["to"] > cd["from"] else sp["fill"]) if done else ass_color(sp["fill"])
                ev.append(f"Dialogue: 2,{ts(f / fps)},{ts(min(f + 2, e) / fps)},{name},,0,0,0,,{{\\an5\\q2\\fs{fs}\\pos({W // 2},{y})\\c{col}}}{fmt_counter(cd, v)}")

    def fx(name, sp, align, bs=1, outline=0, outc="&H00000000"):  # BorderStyle 3 draws a box in the outline colour
        return (f"Style: {name},{font(fam)},{round(sp['size'] * k)},{ass_color(sp['fill'])},&H00FFFFFF,{outc},&H64000000,1,0,0,0,100,100,1,0,"
                f"{bs},{outline},0,{align},0,0,0,1")

    sty = [fx("CardStamp", styles["stamp"], 5, outline=round(styles["stamp"]["outline"] * k)),
           fx("CardBanner", styles["banner"], 5),
           fx("CardCorner", styles["corner"], 7, bs=3, outline=round(14 * k), outc="&H33000000"),
           fx("CardCounter", styles["counter"], 5, outline=round(styles["counter"]["outline"] * k))]
    return sty, ev


def id_overlay(cfg, tl):
    """(style line, event lines): current line id and timecode in the top-right corner, a new event every 0.1 s (animatic --ids)."""
    W, H, fps = cfg["width"], cfg["height"], tl["fps"]
    k = min(W, H) / 1080
    starts = [(ln["start"], cfg["lines"][i]["id"]) for i, ln in enumerate(tl["lines"])]
    sty = (f"Style: Ids,{font(style_of(cfg)['font'])},{round(44 * k)},&H0060E0FF,&H00FFFFFF,&H99000000,&H64000000,1,0,0,0,100,100,0,0,3,{round(10 * k)},0,9,0,"
           f"{round(30 * k)},{round(30 * k)},1")
    ev, n = [], 0
    for t in range(0, tl["frames"] * 10 // fps + 1):  # tenths of a second
        f = round(t * fps / 10)
        if f >= tl["frames"]:
            break
        cur = next((i for fr, i in reversed(starts) if fr <= f), "--")
        end = min(tl["frames"] / fps, (t + 1) / 10)
        ev.append(f"Dialogue: 3,{ts(t / 10)},{ts(end)},Ids,,0,0,0,,{cur}  {int(t // 600):02d}:{t // 10 % 60:02d}.{t % 10}")
    return sty, ev


def build(cfg, tl):
    """Return (ass_text, short_chunk_warnings)."""
    cap, fps = cfg["captions"], tl["fps"]
    style = preset_file("styles")["captions"][cap["style"]]
    W, H = cfg["width"], cfg["height"]
    k = min(W, H) / 1080  # style sizes are specified for a 1080 px short side
    sty = style_of(cfg)
    fam = font(sty["font"])
    margin_v = sty["margin_bottom"][cfg["format"]]
    colors = {cid: ass_color(c) for cid, c in cap["colors"].items()}
    ev, warn = [], []
    windows = card_windows(cfg, tl) if cfg["cards"] else []
    title_end = sty["title_dur"]
    first = min((a / fps for _, c, a, _ in windows if c["style"] != "corner"), default=None)
    if first is not None and first < title_end:  # a card in the title window: the title makes room for it
        title_end = first - 0.1
        warn.append(f"title ends at {max(title_end, 0):.1f}s because a card starts at {first:.1f}s" if title_end >= 0.8
                    else f"title skipped: a card starts at {first:.1f}s, too soon to show it -> move the card later with: stickman set {q(str(cfg['root']))} 'cards[N].at=<cue>'")
    if cap["title"] and title_end >= 0.8:
        words = (esc(cfg["title"]).upper() if sty["title_case"] == "upper" else esc(cfg["title"])).split()
        mid = (len(words) + 1) // 2 if sty["title_split"] else len(words)
        top, bot = " ".join(words[:mid]), " ".join(words[mid:])
        accent = f"{{\\c{ass_color(sty['title_accent'])}&}}" if sty["title_accent"] else ""
        txt = top + (f"\\N{accent}{bot}" if bot else "")
        ev.append(f"Dialogue: 1,{ts(0)},{ts(title_end)},Title,,0,0,0,,{{\\fad(150,300)}}{txt}")
    for ln in tl["lines"]:
        chs = timed_chunks(ln, cap, fps)
        warn += [f"caption chunk \"{c}\" at {a:.1f}s is only {b - a:.2f}s long" for c, a, b in chs if b - a < 0.25]
        col = colors[ln["who"]]
        pop = "\\fscx86\\fscy86\\t(0,90,\\fscx100\\fscy100)" if style["pop"] else ""
        if style["mode"] == "karaoke":
            for i, (c, a, b) in enumerate(chs):
                page = chs[i - i % 3: i - i % 3 + 3]
                txt = " ".join(f"{{\\c{col}}}{pc}" if pc == c and pa == a else f"{{\\c&H00B0B0B0&}}{pc}" for pc, pa, _ in page)
                ev.append(f"Dialogue: 0,{ts(a)},{ts(b)},Cap,,0,0,0,,{txt}")
        else:
            for c, a, b in chs:
                ev.append(f"Dialogue: 0,{ts(a)},{ts(b)},Cap,,0,0,0,,{{\\c{col}{pop}}}{c}")
    card_sty, card_ev = card_events(cfg, tl, windows) if cfg["cards"] else ([], [])
    ev += card_ev
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{fam},{round(style['size'] * k)},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,1,0,1,{round(style['outline'] * k)},{round(style['shadow'] * k)},2,{round(80 * k)},{round(80 * k)},{margin_v},1
Style: Title,{fam},{round(96 * k)},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,2,0,1,{round(8 * k)},{round(4 * k)},8,{round(60 * k)},{round(60 * k)},{round(190 * k)},1
{chr(10).join(card_sty)}{chr(10) if card_sty else ""}
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    return head + "\n".join(ev) + "\n", warn
