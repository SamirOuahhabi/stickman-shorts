"""timeline + captions config -> ASS file (chunked captions + opening title).

shortcut: chunk timing is proportional to characters, not word timestamps; use ElevenLabs
convert-with-timestamps (or Whisper) for word-exact captions if drift becomes visible.
"""
import functools
import platform
import re
import shutil
import subprocess

from .config import STYLE_DEFAULTS, CliError, norm_word, parse_cue, preset_file, q


BUNDLED_FONTS = {"Fredoka": dict(dir="fonts/fredoka", size=1.1)}  # caption font family -> its library folder (static files, read by libass through `fontsdir`, nothing is installed) and the size factor
# that gives it the capital-letter height of the default caption font at the same nominal size (libass sizes by line height: measured "HEH" at size 200, 123 px against 112 px)


def fonts_dir(family):
    """absolute folder of the bundled font `family`, or None for a font fontconfig provides"""
    from . import library
    return library.roots()[0] / BUNDLED_FONTS[family]["dir"] if family in BUNDLED_FONTS else None


def fscale(family):
    """the factor a caption, title or card size is multiplied by in the ASS file: 1 unless the family is bundled"""
    return BUNDLED_FONTS[family]["size"] if family in BUNDLED_FONTS else 1.0


def ff_escape(s):
    """`s` as a filter option value inside a filtergraph: the option level (backslash, quote, colon), then the graph level (backslash, quote, brackets, comma, semicolon)"""
    return re.sub(r"([\\'\[\],;])", r"\\\1", re.sub(r"([\\':])", r"\\\1", s))


def ass_filter(cfg, name):
    """the ffmpeg `ass` filter for subtitle file `name`: with `fontsdir` when the captions use a bundled font"""
    d = fonts_dir(style_of(cfg)["font"])
    return f"ass={name}" + (f":fontsdir={ff_escape(str(d))}" if d else "")


@functools.lru_cache(maxsize=None)
def font(family=STYLE_DEFAULTS["captions"]["font"]):
    """`family` if fontconfig has it, else whatever fontconfig substitutes, else a platform default. A bundled family is used as named (libass finds it in `fontsdir`)."""
    if family in BUNDLED_FONTS:
        return family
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
    words = tokens(text)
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


def tokens(text):
    """the caption words of a text: what `chunks` and the aligned chunking work on"""
    return [w for w in esc(text).replace("...", "…").split() if re.search(r"\w", w)]


def word_times(line, toks):
    """[(start_s, end_s)] of every caption word of an aligned line (SPEC 12.2). Same number of words as the alignment: the alignment's own times.
    Otherwise (display text with other words than the spoken text) the span from the first aligned start to the last aligned end is shared
    out over the caption words in proportion to their length in characters."""
    aw = line["words"]
    if len(toks) == len(aw):
        return [(w["s"], w["e"]) for w in aw]
    s0, e0 = aw[0]["s"], aw[-1]["e"]
    total, out, t = sum(len(w) for w in toks), [], aw[0]["s"]
    for w in toks:
        d = (e0 - s0) * len(w) / total
        out.append((t, t + d))
        t += d
    return out


def phrase_chunks(toks, max_words, max_chars, break_before):
    """lists of word indices: like `chunks` (a chunk also ends after , . ! ? …), but when a chunk is full the break moves back to the last word
    in `break_before` (conjunctions and prepositions) if the words after it still fit in the next chunk and what is left before it is not only such words,
    so lines break at phrase boundaries."""
    stop = {norm_word(w) for w in break_before}
    fits = lambda ws: len(ws) <= max_words and len(" ".join(toks[i] for i in ws)) <= max_chars
    out, cur = [], []
    for i, w in enumerate(toks):
        if cur and not fits(cur + [i]):
            cut = next((j for j in range(len(cur) - 1, 0, -1) if norm_word(toks[cur[j]]) in stop and any(norm_word(toks[k]) not in stop for k in cur[:j])), None)
            if cut is not None and fits(cur[cut:] + [i]):
                out.append(cur[:cut])
                cur = cur[cut:]
            else:
                out.append(cur)
                cur = []
        cur.append(i)
        if w[-1] in ".?!,…":
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def aligned_chunks(line, cap, break_before, end_s):
    """[(words, onsets, start_s, end_s)] of an aligned line: the caption words of each chunk (upper case when the style says so), the second each word
    is spoken, and the chunk's times. `end_s`: the end of the line's audio. A chunk starts when its first word does and ends where the next chunk starts; the last one at the end of the line."""
    toks = tokens(line.get("display") or line["text"])
    times, groups = word_times(line, toks), phrase_chunks(toks, cap["max_words"], cap["max_chars"], break_before)
    out = []
    for n, g in enumerate(groups):
        a = times[g[0]][0]
        b = times[groups[n + 1][0]][0] if n + 1 < len(groups) else max(end_s, times[g[-1]][1])
        out.append(([toks[i].upper() if cap["uppercase"] else toks[i] for i in g], [times[i][0] for i in g], a, max(b, a + 0.001)))
    return out


def timed_chunks(line, cap, fps, break_before=STYLE_DEFAULTS["captions"]["break_before"]):
    """[(text, start_s, end_s)] for one timeline line. With an alignment (`words`) a chunk starts when its first word does and ends where the next
    one starts (the last one at the end of the line); without, timing is proportional to characters as before."""
    s, e = line["start"] / fps, line["end"] / fps
    if line.get("words"):
        return [(" ".join(w), a, b) for w, _, a, b in aligned_chunks(line, cap, break_before, e)]
    cs = chunks(line.get("display") or line["text"], cap["max_words"], cap["max_chars"])
    total = sum(len(c) + 3 for c in cs)
    out, t = [], s
    for c in cs:
        d = (e - s) * (len(c) + 3) / total
        out.append((c.upper() if cap["uppercase"] else c, t, t + d))
        t += d
    return out


def emphasise(chunk, words, color, scale, base):
    """`chunk` with the words in `words` set in `color` (ASS colour) and `scale` percent of the size, then back to the line colour `base`"""
    pick, big = {norm_word(w) for w in words}, f"\\fscx{scale}\\fscy{scale}" if scale != 100 else ""
    back = "\\fscx100\\fscy100" if scale != 100 else ""
    return " ".join(f"{{\\c{color}{big}}}{t}{{\\c{base}{back}}}" if norm_word(t) in pick else t for t in chunk.split(" "))


def word_state(words, cur, pick, color, hcolor, ecolor, scale):
    """one chunk's text with word `cur` in the highlight colour and the words in `pick` (normalised) in the emphasis colour and size, the rest in `color`"""
    big, back = (f"\\fscx{scale}\\fscy{scale}", "\\fscx100\\fscy100") if scale != 100 else ("", "")
    out = []
    for i, w in enumerate(words):
        em = norm_word(w) in pick
        c = hcolor if i == cur else ecolor if em else None
        out.append(f"{{\\c{c or color}{big if em else ''}}}{w}{{\\c{color}{back if em else ''}}}" if c or em else w)
    return " ".join(out)


def subtitle_cues(cfg, tl):
    """[(start_s, end_s, text)] of every caption chunk, from the same timing as captions.ass; natural case, no styling (for .srt and .vtt)"""
    cap, sty = dict(cfg["captions"], uppercase=False), style_of(cfg)
    return [(a, b, c) for ln in tl["lines"] for c, a, b in timed_chunks(ln, cap, tl["fps"], sty["break_before"])]


def subtitle_time(sec, sep):
    ms = round(sec * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}{sep}{ms % 1000:03d}"


def srt(cues):
    return "".join(f"{i}\n{subtitle_time(a, ',')} --> {subtitle_time(b, ',')}\n{c}\n\n" for i, (a, b, c) in enumerate(cues, 1))


def vtt(cues):
    esc_ = lambda t: t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # WebVTT reads tags and entities in cue text
    return "WEBVTT\n\n" + "".join(f"{subtitle_time(a, '.')} --> {subtitle_time(b, '.')}\n{esc_(c)}\n\n" for a, b, c in cues)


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
    ks = k * fscale(fam)  # font sizes only; positions and outlines keep k
    ev = []
    for i, cd, a, e in windows:
        st, sp = cd["style"], styles[cd["style"]]
        y = round(H * anchors[st][cd.get("pos", sp["pos"])])
        txt = esc(cd.get("text", ""))
        t0, t1 = ts(a / fps), ts(e / fps)
        name = "Card" + st.capitalize()
        if st == "stamp":
            fs = fit(sp["size"] * ks, len(txt), W, 1.35 * fscale(fam))
            ev.append(f"Dialogue: 2,{t0},{t1},{name},,0,0,0,,{{\\an5\\q2\\fs{fs}\\pos({W // 2},{y})\\frz-4\\fscx135\\fscy135\\t(0,120,\\fscx100\\fscy100)\\fad(0,200)}}{txt}")
        elif st == "banner":
            fs = fit(sp["size"] * ks, len(txt), W, fscale(fam))
            bh = round(fs * 2)
            ev.append(f"Dialogue: 2,{t0},{t1},{name},,0,0,0,,{{\\an7\\p1\\1c&H000000&\\1a&H4D&\\move({-W},{y - bh // 2},0,{y - bh // 2},0,150)}}"
                      f"m 0 0 l {W} 0 l {W} {bh} l 0 {bh}")
            ev.append(f"Dialogue: 2,{t0},{t1},{name},,0,0,0,,{{\\an5\\q2\\fs{fs}\\move({-W // 2},{y},{W // 2},{y},0,150)}}{txt}")
        elif st == "corner":
            ev.append(f"Dialogue: 2,{t0},{t1},{name},,0,0,0,,{{\\an7\\q2\\pos({round(40 * k)},{y})}}{txt}")
        else:
            fs = fit(sp["size"] * ks, max(len(fmt_counter(cd, cd["from"])), len(fmt_counter(cd, cd["to"]))), W, fscale(fam))
            for f in range(a, e, 2):
                v, done = counter_value(cd, f, a, e, fps)
                col = ass_color(sp["down"] if cd["to"] < cd["from"] else sp["up"] if cd["to"] > cd["from"] else sp["fill"]) if done else ass_color(sp["fill"])
                ev.append(f"Dialogue: 2,{ts(f / fps)},{ts(min(f + 2, e) / fps)},{name},,0,0,0,,{{\\an5\\q2\\fs{fs}\\pos({W // 2},{y})\\c{col}}}{fmt_counter(cd, v)}")

    def fx(name, sp, align, bs=1, outline=0, outc="&H00000000"):  # BorderStyle 3 draws a box in the outline colour
        return (f"Style: {name},{font(fam)},{round(sp['size'] * ks)},{ass_color(sp['fill'])},&H00FFFFFF,{outc},&H64000000,1,0,0,0,100,100,1,0,"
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
    sty = (f"Style: Ids,{font(style_of(cfg)['font'])},{round(44 * k * fscale(style_of(cfg)['font']))},&H0060E0FF,&H00FFFFFF,&H99000000,&H64000000,1,0,0,0,100,100,0,0,3,{round(10 * k)},0,9,0,"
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
        chs = timed_chunks(ln, cap, fps, sty["break_before"])
        warn += [f"caption chunk \"{c}\" at {a:.1f}s is only {b - a:.2f}s long" for c, a, b in chs if b - a < 0.25]
        col = colors[ln["who"]]
        pop = "\\fscx86\\fscy86\\t(0,90,\\fscx100\\fscy100)" if style["pop"] else ""
        emph = (cfg["lines"][ln["index"] - 1].get("emphasis") or []) if cfg.get("lines") else []
        hi = (lambda t: emphasise(t, emph, ass_color(sty["emphasis_color"]), sty["emphasis_scale"], col)) if emph else (lambda t: t)
        if cap.get("word_highlight") and ln.get("words"):  # SPEC 12.4: one event per word state, the highlight moves at each word's onset
            ach = aligned_chunks(ln, cap, sty["break_before"], ln["end"] / fps)
            pick = {norm_word(w) for w in emph}
            args = (pick, col, ass_color(sty["highlight_color"]), ass_color(sty["emphasis_color"]), sty["emphasis_scale"])
            for ci, (words, ons, a, b) in enumerate(ach):
                for j in range(len(words)):
                    t0, t1 = (ons[j] if j else a), (ons[j + 1] if j + 1 < len(words) else b)
                    if t1 <= t0:
                        continue
                    cur = word_state(words, j, *args)
                    if style["mode"] == "karaoke":
                        page = range(ci - ci % 3, min(ci - ci % 3 + 3, len(ach)))
                        txt = " ".join(cur if k == ci else f"{{\\c&H00B0B0B0&}}{' '.join(ach[k][0])}" for k in page)
                        txt = f"{{\\c{col}}}" + txt
                    else:
                        txt = f"{{\\c{col}{pop if j == 0 else ''}}}{cur}"
                    ev.append(f"Dialogue: 0,{ts(t0)},{ts(t1)},Cap,,0,0,0,,{txt}")
        elif style["mode"] == "karaoke":
            for i, (c, a, b) in enumerate(chs):
                page = chs[i - i % 3: i - i % 3 + 3]
                txt = " ".join(f"{{\\c{col}}}{hi(pc)}" if pc == c and pa == a else f"{{\\c&H00B0B0B0&}}{pc}" for pc, pa, _ in page)
                ev.append(f"Dialogue: 0,{ts(a)},{ts(b)},Cap,,0,0,0,,{txt}")
        else:
            for c, a, b in chs:
                ev.append(f"Dialogue: 0,{ts(a)},{ts(b)},Cap,,0,0,0,,{{\\c{col}{pop}}}{hi(c)}")
    card_sty, card_ev = card_events(cfg, tl, windows) if cfg["cards"] else ([], [])
    ev += card_ev
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{fam},{round(style['size'] * k * fscale(sty['font']))},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,1,0,1,{round(style['outline'] * k)},{round(style['shadow'] * k)},2,{round(80 * k)},{round(80 * k)},{margin_v},1
Style: Title,{fam},{round(96 * k * fscale(sty['font']))},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,2,0,1,{round(8 * k)},{round(4 * k)},8,{round(60 * k)},{round(60 * k)},{round(190 * k)},1
{chr(10).join(card_sty)}{chr(10) if card_sty else ""}
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    return head + "\n".join(ev) + "\n", warn
