"""timeline + captions config -> ASS file (chunked captions + opening title).

shortcut: chunk timing is proportional to characters, not word timestamps; use ElevenLabs
convert-with-timestamps (or Whisper) for word-exact captions if drift becomes visible.
"""
import functools
import platform
import re
import shutil
import subprocess

from .config import preset_file

TITLE_ACCENT = "&H0040D0FF&"  # ASS is BGR: warm orange-yellow


@functools.lru_cache(maxsize=1)
def font():
    """Liberation Sans if fontconfig has it, else whatever fontconfig substitutes, else a platform default."""
    if shutil.which("fc-match"):
        r = subprocess.run(["fc-match", "-f", "%{family}", "Liberation Sans"], capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.split(",")[0].strip()
    return "Helvetica" if platform.system() == "Darwin" else "Liberation Sans"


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
    cs = chunks(line["text"], cap["max_words"], cap["max_chars"])
    total = sum(len(c) + 3 for c in cs)
    out, t = [], s
    for c in cs:
        d = (e - s) * (len(c) + 3) / total
        out.append((c.upper() if cap["uppercase"] else c, t, t + d))
        t += d
    return out


def build(cfg, tl):
    """Return (ass_text, short_chunk_warnings)."""
    cap, fps = cfg["captions"], tl["fps"]
    style = preset_file("styles")["captions"][cap["style"]]
    W, H = cfg["width"], cfg["height"]
    k = min(W, H) / 1080  # style sizes are specified for a 1080 px short side
    margin_v = {"vertical": 600, "horizontal": 150, "square": 200}[cfg["format"]]
    colors = {cid: ass_color(c) for cid, c in cap["colors"].items()}
    ev, warn = [], []
    if cap["title"]:
        words = esc(cfg["title"]).upper().split()
        mid = (len(words) + 1) // 2
        top, bot = " ".join(words[:mid]), " ".join(words[mid:])
        txt = top + (f"\\N{{\\c{TITLE_ACCENT}}}{bot}" if bot else "")
        ev.append(f"Dialogue: 1,{ts(0)},{ts(3.2)},Title,,0,0,0,,{{\\fad(150,300)}}{txt}")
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
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font()},{round(style['size'] * k)},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,1,0,1,{round(style['outline'] * k)},{round(style['shadow'] * k)},2,{round(80 * k)},{round(80 * k)},{margin_v},1
Style: Title,{font()},{round(96 * k)},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,2,0,1,{round(8 * k)},{round(4 * k)},8,{round(60 * k)},{round(60 * k)},{round(190 * k)},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    return head + "\n".join(ev) + "\n", warn
